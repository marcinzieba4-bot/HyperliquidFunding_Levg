"""Do Binance 1-minute wicks reach the lending protocols' oracle?

Reads every Chainlink ETH/USD update (Arbitrum proxy 0x639F…a612, the feed behind the
Compound/Aave wstETH CAPO oracles on Arbitrum) during the three worst crash windows of the
sample and compares it with Binance 1-minute lows/highs.

    python src/check_oracle_wicks.py      -> results/oracle_vs_binance.csv (+ printout)
"""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from fetch_data import RPC, _rpc_batch

ROOT = Path(__file__).resolve().parent.parent
FEED = "0x639Fe6ab55C921f74e7fac1ee960C0B6293ba612"  # ETH/USD proxy, Arbitrum
WINDOWS = {
    "2024-08-05 yen-carry crash": ("2024-08-04 23:30", "2024-08-05 03:00"),
    "2025-02-03 tariff crash": ("2025-02-03 01:00", "2025-02-03 03:30"),
    "2025-10-10 liquidation cascade": ("2025-10-10 20:30", "2025-10-10 23:30"),
}


def block_at(rpc: RPC, ts: int, lo: int = 1, hi: int | None = None) -> int:
    """Last block with timestamp <= ts (binary search)."""
    if hi is None:
        hi = int(rpc.call({"jsonrpc": "2.0", "id": 1, "method": "eth_blockNumber", "params": []})["result"], 16)
    while hi - lo > 1:
        mid = (lo + hi) // 2
        b = rpc.call({"jsonrpc": "2.0", "id": 1, "method": "eth_getBlockByNumber", "params": [hex(mid), False]})
        if int(b["result"]["timestamp"], 16) <= ts:
            lo = mid
        else:
            hi = mid
    return lo


def latest_round(rpc: RPC, block: int) -> int:
    r = rpc.call({"jsonrpc": "2.0", "id": 1, "method": "eth_call",
                  "params": [{"to": FEED, "data": "0xfeaf968c"}, hex(block)]})["result"]
    return int(r[2:66], 16)


def rounds(rpc: RPC, r0: int, r1: int) -> pd.DataFrame:
    calls = [("eth_call", [{"to": FEED, "data": "0x9a6fc8f5" + hex(r)[2:].rjust(64, "0")}, "latest"])
             for r in range(r0, r1 + 1)]
    out = []
    for res in _rpc_batch(rpc, calls):
        if not res or res == "0x":
            continue
        w = [res[2 + 64 * k: 2 + 64 * (k + 1)] for k in range(5)]
        ans = int(w[1], 16)
        if ans >= 2 ** 255:
            ans -= 2 ** 256
        out.append({"time": pd.Timestamp(int(w[3], 16), unit="s", tz="UTC"), "chainlink": ans / 1e8})
    return pd.DataFrame(out).drop_duplicates("time").set_index("time").sort_index()


def main():
    rpc = RPC(["https://arbitrum.gateway.tenderly.co", "https://arbitrum-one.public.blastapi.io"], chunk=10)
    px = pd.read_parquet(ROOT / "data" / "eth_usdt_1m.parquet")
    rows, frames = [], []
    for name, (a, b) in WINDOWS.items():
        ta, tb = pd.Timestamp(a, tz="UTC"), pd.Timestamp(b, tz="UTC")
        ba = block_at(rpc, int(ta.timestamp()))
        bb = block_at(rpc, int(tb.timestamp()), lo=ba)
        cl = rounds(rpc, latest_round(rpc, ba), latest_round(rpc, bb))
        bn = px.loc[ta:tb]
        ref = bn.close.iloc[0]
        # Chainlink as a step function on a 1-minute grid (value in force at any time in the minute)
        grid = cl.reindex(cl.index.union(bn.index)).ffill().loc[ta:tb]
        cl_min = grid.chainlink.resample("1min").min().reindex(bn.index).ffill()
        cl_max = grid.chainlink.resample("1min").max().reindex(bn.index).ffill()
        f = pd.DataFrame({"binance_low": bn.low, "binance_high": bn.high, "chainlink_min": cl_min,
                          "chainlink_max": cl_max})
        f["window"] = name
        frames.append(f)
        worst = {}
        for w in (1, 5, 10, 30):
            worst[f"binance_drop_{w}m"] = (bn.low.rolling(w).min() / bn.close.shift(w) - 1).min()
            worst[f"chainlink_drop_{w}m"] = (cl_min.rolling(w).min() / cl_min.shift(w) - 1).min()
            worst[f"binance_rise_{w}m"] = (bn.high.rolling(w).max() / bn.close.shift(w) - 1).max()
            worst[f"chainlink_rise_{w}m"] = (cl_max.rolling(w).max() / cl_max.shift(w) - 1).max()
        rows.append({"window": name, "updates": len(cl), "ref_price": ref,
                     "binance_min": bn.low.min(), "chainlink_min": cl.chainlink.min(),
                     "binance_max": bn.high.max(), "chainlink_max": cl.chainlink.max(), **worst})
    summ = pd.DataFrame(rows)
    pd.concat(frames).to_csv(ROOT / "results" / "oracle_vs_binance_1m.csv")
    summ.to_csv(ROOT / "results" / "oracle_vs_binance_summary.csv", index=False)
    with pd.option_context("display.width", 250, "display.max_columns", 40):
        print(summ.T)


if __name__ == "__main__":
    main()
