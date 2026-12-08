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


def fetch_comet_rates(rpc: RPC, comet: str, label: str) -> pd.DataFrame:
    latest = int(rpc.call({"jsonrpc": "2.0", "id": 1, "method": "eth_blockNumber", "params": []})["result"], 16)
    # build a block<->time map from a coarse grid, then aim one sample at 00:00 UTC each day
    grid = np.linspace(1, latest, 240).astype(int)
    ts = np.array(_block_ts(rpc, grid), dtype=float)
    days = pd.date_range(START, datetime.now(timezone.utc), freq="D")
    targets = np.interp([d.timestamp() for d in days], ts, grid).astype(int)
    util = _rpc_batch(rpc, [("eth_call", [{"to": comet, "data": SEL_UTIL}, hex(b)]) for b in targets])
    rows = []
    calls_b, idx = [], []
    for d, b, u in zip(days, targets, util):
        if not u or u == "0x":  # market not deployed yet at that block
            continue
        uh = u[2:].rjust(64, "0")
        calls_b.append(("eth_call", [{"to": comet, "data": SEL_BORROW_RATE + uh}, hex(b)]))
        idx.append((d, b, int(u, 16) / 1e18))
    br = _rpc_batch(rpc, calls_b)
    for (d, b, u), rb in zip(idx, br):
        if not rb or rb == "0x":
            continue
        rows.append({
            "time": d.floor("D"),
            "block": b,
            "utilization": u,
            "borrow_apr": int(rb, 16) * SECONDS_PER_YEAR / 1e18,
        })
    df = pd.DataFrame(rows).drop_duplicates("time").set_index("time")
    print(f"Compound {label}: {len(df)} days {df.index[0]} .. {df.index[-1]}, "
          f"borrow APR mean {df.borrow_apr.mean():.2%}")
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
