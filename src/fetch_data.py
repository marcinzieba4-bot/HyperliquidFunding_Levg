"""Download every historical series the backtest needs into ../data/.

Sources (all public, no API key):
  * Hyperliquid ETH perp hourly funding      api.hyperliquid.xyz  (type=fundingHistory)
  * ETH/USDT hourly OHLC (Binance spot)      data-api.binance.vision
  * Lido stETH staking APY (daily)           yields.llama.fi/chart/<lido pool>
  * Pendle Boros HL-ETH implied (mark) APR   api-boros.pendle.finance/apis/v1/indicators
  * Compound III USDC borrow APR (daily)     on-chain, archive eth_call via Tenderly public gateway
        - Ethereum cUSDCv3   0xc3d688B66703497DAA19211EEdff47f25384cdc3
        - Arbitrum cUSDCv3   0x9c4ec768c28520B50860ea7a15bd7213a9fF58bf
      borrowAPR = getBorrowRate(getUtilization()) * seconds_per_year / 1e18

Usage:  python src/fetch_data.py                   (everything -> data/*.csv)
        python src/fetch_data.py --boros-only      (only the Boros series)
        python src/fetch_data.py --compound-only   (only the Compound rates)
        python src/fetch_data.py --minute          (1-minute ETH prices for backtest_minute.py)
"""
from __future__ import annotations

import time
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
import requests

DATA = Path(__file__).resolve().parent.parent / "data"
DATA.mkdir(exist_ok=True)

START = datetime(2023, 5, 1, tzinfo=timezone.utc)
SECONDS_PER_YEAR = 31_536_000

S = requests.Session()


def _post(url, payload, tries=6):
    for i in range(tries):
        try:
            r = S.post(url, json=payload, timeout=60)
            if r.status_code == 200:
                return r.json()
            print("  http", r.status_code, r.text[:120])
        except requests.RequestException as e:  # pragma: no cover - network
            print("  err", e)
        time.sleep(2 ** i)
    raise RuntimeError(f"POST {url} failed")


# --------------------------------------------------------------------------- HL
def fetch_hl_funding(coin="ETH") -> pd.DataFrame:
    url = "https://api.hyperliquid.xyz/info"
    t = int(START.timestamp() * 1000)
    now = int(time.time() * 1000)
    rows = []
    while t < now:
        batch = _post(url, {"type": "fundingHistory", "coin": coin, "startTime": t})
        if not batch:
            break
        rows += batch
        last = batch[-1]["time"]
        if last <= t:
            break
        t = last + 1
        time.sleep(0.2)
    df = pd.DataFrame(rows)
    df["time"] = pd.to_datetime(df["time"], unit="ms", utc=True).dt.floor("h")
    df["funding"] = df["fundingRate"].astype(float)  # per hour, + => longs pay shorts
    df = df.drop_duplicates("time").set_index("time")[["funding"]]
    print(f"HL funding: {len(df)} hours {df.index[0]} .. {df.index[-1]}")
    return df


# ---------------------------------------------------------------------- Binance
def fetch_eth_ohlc() -> pd.DataFrame:
    url = "https://data-api.binance.vision/api/v3/klines"
    t = int(START.timestamp() * 1000)
    rows = []
    while True:
        r = S.get(url, params={"symbol": "ETHUSDT", "interval": "1h", "startTime": t, "limit": 1000}, timeout=60)
        r.raise_for_status()
        k = r.json()
        if not k:
            break
        rows += k
        if len(k) < 1000:
            break
        t = k[-1][0] + 1
        time.sleep(0.1)
    df = pd.DataFrame(rows).iloc[:, :5]
    df.columns = ["time", "open", "high", "low", "close"]
    df["time"] = pd.to_datetime(df["time"], unit="ms", utc=True)
    df = df.set_index("time").astype(float)
    print(f"ETH OHLC: {len(df)} hours {df.index[0]} .. {df.index[-1]}")
    return df


def fetch_eth_1m() -> pd.DataFrame:
    """1-minute ETH/USDT OHLC from Binance's public archive (monthly + daily zip files).
    Large (~1.9M rows), so it is written to data/eth_usdt_1m.parquet and not committed."""
    import io
    import zipfile

    base = "https://data.binance.vision/data/spot"
    frames = []
    now = datetime.now(timezone.utc)
    months = pd.date_range(START, now, freq="MS")
    def grab(url):
        r = S.get(url, timeout=120)
        if r.status_code != 200:
            return None
        z = zipfile.ZipFile(io.BytesIO(r.content))
        d = pd.read_csv(z.open(z.namelist()[0]), header=None, usecols=[0, 1, 2, 3, 4])
        d.columns = ["time", "open", "high", "low", "close"]
        return d
    for m in months:
        d = grab(f"{base}/monthly/klines/ETHUSDT/1m/ETHUSDT-1m-{m:%Y-%m}.zip")
        if d is None:  # current month: monthly file not published yet -> daily files
            for day in pd.date_range(m, now - pd.Timedelta(days=1), freq="D"):
                dd = grab(f"{base}/daily/klines/ETHUSDT/1m/ETHUSDT-1m-{day:%Y-%m-%d}.zip")
                if dd is not None:
                    frames.append(dd)
        else:
            frames.append(d)
    df = pd.concat(frames)
    # Binance switched its spot archive to microsecond timestamps in 2025
    df["time"] = pd.to_datetime(np.where(df.time > 1e14, df.time // 1000, df.time), unit="ms", utc=True)
    df = df.drop_duplicates("time").set_index("time").sort_index().astype("float32")
    print(f"ETH 1m: {len(df)} rows {df.index[0]} .. {df.index[-1]}")
    return df


# -------------------------------------------------------------------------- Lido
def fetch_lido_apy() -> pd.DataFrame:
    pool = "747c1d2a-c668-4682-b9f9-296708a3dd90"  # DefiLlama: lido / STETH / Ethereum
    d = S.get(f"https://yields.llama.fi/chart/{pool}", timeout=60).json()["data"]
    df = pd.DataFrame(d)
    df["time"] = pd.to_datetime(df["timestamp"], utc=True).dt.floor("D")
    df = df.drop_duplicates("time").set_index("time")[["apy"]].rename(columns={"apy": "steth_apy_pct"})
    print(f"Lido APY: {len(df)} days")
    return df


# ---------------------------------------------------------------------- Compound
SEL_UTIL = "0x7eb71131"         # getUtilization()
SEL_BORROW_RATE = "0x9fa83b5a"  # getBorrowRate(uint256)


class RPC:
    """Round-robin over several free archive endpoints; on a rate limit, back off and move on."""

    def __init__(self, urls, chunk=10):
        self.urls, self.chunk, self.i = urls, chunk, 0

    def call(self, payload, tries=30):
        for k in range(tries):
            url = self.urls[self.i % len(self.urls)]
            try:
                r = S.post(url, json=payload, timeout=60)
                if r.status_code == 200:
                    res = r.json()
                    if isinstance(res, list) and all("result" in x for x in res):
                        return res
                    if isinstance(res, dict) and "result" in res:
                        return res
            except requests.RequestException:
                pass
            self.i += 1
            time.sleep(min(30, 0.5 * (k + 1)))
        raise RuntimeError("all RPCs failed")


def _rpc_batch(rpc: RPC, calls):
    out = []
    for i in range(0, len(calls), rpc.chunk):
        part = calls[i:i + rpc.chunk]
        payload = [{"jsonrpc": "2.0", "id": j, "method": m, "params": p} for j, (m, p) in enumerate(part)]
        res = sorted(rpc.call(payload), key=lambda x: x["id"])
        out += [x.get("result") for x in res]
        rpc.i += 1
        time.sleep(0.4)
    return out


def _block_ts(rpc, blocks):
    res = _rpc_batch(rpc, [("eth_getBlockByNumber", [hex(b), False]) for b in blocks])
    return [int(r["timestamp"], 16) if r else None for r in res]


SAMPLE_HOURS = (3, 9, 15, 21)   # rates are averaged over 4 reads a day. A single 00:00 read is biased:
                                 # Aave Ethereum USDC jumps to ~14% for a few blocks at midnight UTC.


def _daily_blocks(rpc: RPC, hour: int = 0):
    """One block per day at ~hour:00 UTC, from a coarse block<->time grid."""
    latest = int(rpc.call({"jsonrpc": "2.0", "id": 1, "method": "eth_blockNumber", "params": []})["result"], 16)
    grid = np.linspace(1, latest, 240).astype(int)
    ts = np.array(_block_ts(rpc, grid), dtype=float)
    days = pd.date_range(START, datetime.now(timezone.utc) - pd.Timedelta(hours=22), freq="D")
    return days, np.interp([(d + pd.Timedelta(hours=hour)).timestamp() for d in days], ts, grid).astype(int)


def _avg_over_day(rpc: RPC, read_one, label: str) -> pd.DataFrame:
    """read_one(days, blocks) -> list of (day, block, rate | None); averages SAMPLE_HOURS reads per day."""
    rows = []
    for hr in SAMPLE_HOURS:
        days, targets = _daily_blocks(rpc, hr)
        rows += [r for r in read_one(days, targets) if r[2] is not None]
    df = pd.DataFrame(rows, columns=["time", "block", "borrow_apr"])
    df = df[df.borrow_apr > 0].groupby("time").agg(block=("block", "min"), borrow_apr=("borrow_apr", "mean"),
                                                   n_reads=("borrow_apr", "size"))
    print(f"{label}: {len(df)} days {df.index[0]} .. {df.index[-1]}, borrow APR mean {df.borrow_apr.mean():.2%}")
    return df


def fetch_aave_rates(rpc: RPC, pool: str, asset: str, label: str) -> pd.DataFrame:
    """Aave v3 (and forks): Pool.getReserveData(asset) word 4 = currentVariableBorrowRate (ray, APR)."""
    data = "0x35ea6a75" + asset[2:].lower().rjust(64, "0")

    def read_one(days, targets):
        res = _rpc_batch(rpc, [("eth_call", [{"to": pool, "data": data}, hex(b)]) for b in targets])
        return [(d.floor("D"), b, int(r[2 + 64 * 4: 2 + 64 * 5], 16) / 1e27 if r and len(r) >= 2 + 64 * 5 else None)
                for d, b, r in zip(days, targets, res)]
    return _avg_over_day(rpc, read_one, f"Aave {label}")


def fetch_comet_rates(rpc: RPC, comet: str, label: str) -> pd.DataFrame:
    def read_one(days, targets):
        util = _rpc_batch(rpc, [("eth_call", [{"to": comet, "data": SEL_UTIL}, hex(b)]) for b in targets])
        idx = [(d, b, u) for d, b, u in zip(days, targets, util) if u and u != "0x"]  # skip pre-deployment
        br = _rpc_batch(rpc, [("eth_call", [{"to": comet, "data": SEL_BORROW_RATE + u[2:].rjust(64, "0")}, hex(b)])
                              for d, b, u in idx])
        return [(d.floor("D"), b, int(rb, 16) * SECONDS_PER_YEAR / 1e18 if rb and rb != "0x" else None)
                for (d, b, u), rb in zip(idx, br)]
    return _avg_over_day(rpc, read_one, f"Compound {label}")


# --------------------------------------------------------------- Morpho / HyperLend (public APIs)
MORPHO_WSTETH_USDC = {  # LLTV 86%, AdaptiveCurveIRM
    "ethereum": (1, "0xb323495f7e4148be5643a4ea4a8221eef163e4bccfdedc2a6f4696baacbc86cc"),
    "base": (8453, "0x13c42741a359ac4a8aa8287d2be109dcf28344484f91185f9a79bd5a805a55ae"),
    "arbitrum": (42161, "0x33e0c8ab132390822b07e5dc95033cf250c963153320b7ffca73220664da2ea0"),
}


def fetch_morpho_rates(chain: str) -> pd.DataFrame:
    """Morpho Blue daily borrow APY (API) -> continuously-compounded APR."""
    cid, mid = MORPHO_WSTETH_USDC[chain]
    now = int(time.time())
    q = ("query($id:String!,$c:Int!,$s:Int!,$e:Int!){marketById(marketId:$id,chainId:$c){historicalState"
         "{borrowApy(options:{startTimestamp:$s,endTimestamp:$e,interval:DAY}){x y}}}}")
    r = S.post("https://api.morpho.org/graphql", timeout=60,
               json={"query": q, "variables": {"id": mid, "c": cid, "s": now - 4 * 365 * 86400, "e": now}}).json()
    pts = r["data"]["marketById"]["historicalState"]["borrowApy"]
    df = pd.DataFrame([(pd.Timestamp(p["x"], unit="s", tz="UTC").floor("D"), np.log1p(p["y"]))
                       for p in pts if p["y"] is not None], columns=["time", "borrow_apr"])
    df = df.drop_duplicates("time", keep="last").set_index("time").sort_index()
    print(f"Morpho {chain}: {len(df)} days {df.index[0]} .. {df.index[-1]}, mean {df.borrow_apr.mean():.2%}")
    return df


def fetch_hyperlend_rates() -> pd.DataFrame:
    tok = "0xb88339CB7199b77E23DB6E890353E22632Ba630f"   # USDC on HyperEVM
    h = S.get(f"https://api.hyperlend.finance/data/interestRateHistory?chain=hyperEvm&token={tok}", timeout=60).json()
    df = pd.DataFrame([(pd.Timestamp(x["timestamp"], unit="ms", tz="UTC").floor("D"),
                        int(x[tok]["currentVariableBorrowRate"]) / 1e27) for x in h], columns=["time", "borrow_apr"])
    df = df.groupby("time").mean()
    print(f"HyperLend: {len(df)} days {df.index[0]} .. {df.index[-1]}, mean {df.borrow_apr.mean():.2%}")
    return df


# ------------------------------------------------------------------------- Boros
# Pendle Boros: fixed-vs-floating swaps on Hyperliquid ETH funding (ETH-collateral markets).
# /v1/markets lists at most 100 matured markets, so the ids are pinned here.
BOROS_HL_ETH = {
    7: "31OCT2025", 15: "28NOV2025", 20: "26DEC2025", 31: "30JAN2026", 45: "27FEB2026",
    41: "27MAR2026", 87: "24APR2026", 113: "29MAY2026", 74: "26JUN2026", 155: "31JUL2026",
    169: "28AUG2026", 102: "25SEP2026", 196: "30OCT2026", 209: "27NOV2026", 128: "25DEC2026",
    247: "29JAN2027",
}


def fetch_boros() -> pd.DataFrame:
    base = "https://api-boros.pendle.finance/apis/v1/indicators"
    rows = []
    for mid, mat in BOROS_HL_ETH.items():
        d = S.get(base, params={"marketId": mid, "timeFrame": "1d", "select": "mr"}, timeout=60).json()
        maturity = pd.Timestamp(datetime.strptime(mat, "%d%b%Y"), tz="UTC") + pd.Timedelta(hours=8)
        for x in d.get("results", []):
            if x.get("mr") is not None:
                rows.append({"time": pd.Timestamp(x["ts"], unit="s", tz="UTC"), "market_id": mid,
                             "maturity": maturity, "mark_apr": x["mr"]})
        time.sleep(0.3)
    df = pd.DataFrame(rows).sort_values(["time", "maturity"])
    print(f"Boros HL-ETH: {len(df)} market-days, {df.time.min()} .. {df.time.max()}")
    return df


def main():
    import sys
    if "--minute" in sys.argv:
        fetch_eth_1m().to_parquet(DATA / "eth_usdt_1m.parquet")
        return
    if "--aave" in sys.argv:
        eth = RPC(["https://mainnet.gateway.tenderly.co", "https://eth-mainnet.public.blastapi.io"])
        arb = RPC(["https://arbitrum.gateway.tenderly.co", "https://arbitrum-one.public.blastapi.io"])
        fetch_aave_rates(arb, "0x794a61358D6845594F94dc1DB02A252b5b4814aD",
                         "0xaf88d065e77c8cC2239327C5EDb3A432268e5831", "arbitrum USDC").to_csv(
            DATA / "aave_usdc_arbitrum_daily.csv")
        fetch_aave_rates(eth, "0x87870Bca3F3fD6335C3F4ce8392D69350B4fA4E2",
                         "0xA0b86991c6218b36c1d19D4a2e9Eb0cE3606eB48", "ethereum USDC").to_csv(
            DATA / "aave_usdc_ethereum_daily.csv")
        return
    if "--morpho" in sys.argv:
        for ch in MORPHO_WSTETH_USDC:
            fetch_morpho_rates(ch).to_csv(DATA / f"morpho_wsteth_usdc_{ch}_daily.csv")
        fetch_hyperlend_rates().to_csv(DATA / "hyperlend_usdc_daily.csv")
        return
    if "--boros-only" in sys.argv:
        fetch_boros().to_csv(DATA / "boros_hl_eth_mark_apr_daily.csv", index=False)
        return
    if "--compound-only" not in sys.argv:
        fetch_hl_funding().to_csv(DATA / "hl_eth_funding_hourly.csv")
        fetch_eth_ohlc().to_csv(DATA / "eth_usdt_1h.csv")
        fetch_lido_apy().to_csv(DATA / "lido_steth_apy_daily.csv")
        fetch_boros().to_csv(DATA / "boros_hl_eth_mark_apr_daily.csv", index=False)
    eth = RPC(["https://mainnet.gateway.tenderly.co", "https://eth-mainnet.public.blastapi.io",
               "https://rpc.mevblocker.io"])
    arb = RPC(["https://arbitrum.gateway.tenderly.co", "https://arbitrum-one.public.blastapi.io",
               "https://arb1.arbitrum.io/rpc"])
    fetch_comet_rates(eth, "0xc3d688B66703497DAA19211EEdff47f25384cdc3",
                      "ethereum").to_csv(DATA / "compound_usdc_ethereum_daily.csv")
    fetch_comet_rates(arb, "0x9c4ec768c28520B50860ea7a15bd7213a9fF58bf",
                      "arbitrum").to_csv(DATA / "compound_usdc_arbitrum_daily.csv")


if __name__ == "__main__":
    main()
