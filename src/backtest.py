"""Hourly backtest of a delta-neutral ETH carry trade.

  LONG  leg : Compound III (cUSDCv3) - wstETH collateral, borrow USDC, buy more wstETH (loop)
  SHORT leg : Hyperliquid ETH perp short (receives funding when funding > 0)
  OPTIONAL  : fix the HL funding on Pendle Boros (short YU = receive fixed, pay HL floating)

Income  = wstETH staking yield on the long + HL funding on the short - USDC borrow interest
Risk    = Compound liquidation on ETH dumps, HL liquidation on ETH pumps; both are prevented by
          moving USDC between the two venues (borrow more -> HL margin when ETH rises,
          withdraw HL profit -> repay debt when ETH falls).

All amounts in USD. One bar = 1 hour. Liquidations are checked against the bar's high/low
before any rebalance can react; a rebalance triggered at bar t executes at bar t + lag_h.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
from pathlib import Path

import numpy as np
import pandas as pd

DATA = Path(__file__).resolve().parent.parent / "data"
H_PER_YEAR = 8760.0


# ----------------------------------------------------------------------------- data
def load_market(chain: str = "ethereum") -> pd.DataFrame:
    px = pd.read_csv(DATA / "eth_usdt_1h.csv", index_col=0, parse_dates=True)
    fu = pd.read_csv(DATA / "hl_eth_funding_hourly.csv", index_col=0, parse_dates=True)
    li = pd.read_csv(DATA / "lido_steth_apy_daily.csv", index_col=0, parse_dates=True)
    cp = pd.read_csv(DATA / f"compound_usdc_{chain}_daily.csv", index_col=0, parse_dates=True)

    start = max(px.index[0], fu.index[0], cp.index[0])
    idx = pd.date_range(start, px.index[-1], freq="h")
    df = px.reindex(idx).ffill()
    df["funding"] = fu.funding.reindex(idx).ffill()          # per-hour rate, + => shorts receive
    df["stake_apy"] = li.steth_apy_pct.reindex(idx, method="ffill") / 100
    df["borrow_apr"] = cp.borrow_apr.reindex(idx, method="ffill")
    df = df.dropna()
    df["stake_h"] = np.log1p(df.stake_apy) / H_PER_YEAR     # continuous hourly growth of wstETH
    df["borrow_h"] = df.borrow_apr / H_PER_YEAR
    return df


def load_boros() -> pd.DataFrame:
    b = pd.read_csv(DATA / "boros_hl_eth_mark_apr_daily.csv", parse_dates=["time", "maturity"])
    return b


# --------------------------------------------------------------------------- params
@dataclass
class Params:
    ltv: float = 0.60           # target Compound LTV  (USDC debt / wstETH collateral value)
    hl_lev: float = 3.0         # target HL leverage   (short notional / HL account equity)
    band: float = 0.08          # rebalance when ETH moved +-band since last rebalance
    max_days: float = 30        # ...or at least every max_days (staking/funding drift)
    lag_h: int = 1              # hours from trigger to execution (monitoring + transfer latency)
    capital: float = 100_000.0
    # Compound III cUSDCv3 (Ethereum) wstETH parameters, read on-chain 2026-12-08
    borrow_cf: float = 0.82
    liq_cf: float = 0.86
    liq_factor: float = 0.91    # absorb credits 91% of collateral value -> 9% penalty
    # Hyperliquid ETH: max 25x -> maintenance margin 2%
    hl_mmr: float = 0.02
    # costs
    swap_bps: float = 5.0       # wstETH <-> USDC (DEX aggregator, incl. slippage)
    perp_bps: float = 4.5       # HL taker fee (base tier)
    transfer_bps: float = 1.0   # bridge / CCTP fee on USDC moved between venues
    fixed_cost: float = 15.0    # gas + HL $1 withdrawal per rebalance
    # Boros fixed funding
    boros_frac: float = 0.0     # fraction of the short whose funding is fixed on Boros
    boros_min_days: float = 20  # roll into the nearest maturity at least this far out
    boros_spread: float = 0.003 # APR given up crossing the Boros book (bid vs mark)
    boros_settle_fee: float = 0.001  # APR on notional
    boros_taker: float = 0.0005      # x years-to-maturity x notional, paid at entry
    boros_margin: float = 0.03  # capital parked as Boros margin, fraction of Boros notional
    boros_rule: str = "always"  # "always" lock every month | "rich": lock only if fixed > trailing-30d funding
    # regime filter: de-lever the Compound loop when carry is negative
    adaptive: bool = False
    adaptive_window_h: int = 24 * 7
    adaptive_low_ltv: float = 0.0
    label: str = ""


# ------------------------------------------------------------------------ simulator
def run(df: pd.DataFrame, p: Params, boros: pd.DataFrame | None = None) -> dict:
    o = df  # alias
    close = o.close.to_numpy(); high = o.high.to_numpy(); low = o.low.to_numpy()
    fund = o.funding.to_numpy(); stake = o.stake_h.to_numpy(); borr = o.borrow_h.to_numpy()
    times = o.index
    T = len(o)

    # trailing carry for the adaptive variant (funding + staking - borrow), APR
    carry = (pd.Series(fund * H_PER_YEAR + o.stake_apy.to_numpy() - o.borrow_apr.to_numpy(), index=times)
             .rolling(p.adaptive_window_h, min_periods=24).mean().to_numpy())

    # Boros lookup: for each day, list of (maturity, mark_apr)
    boros_by_day = {}
    if boros is not None and p.boros_frac > 0:
        for d, g in boros.groupby(boros.time.dt.floor("D")):
            boros_by_day[d] = list(zip(g.maturity, g.mark_apr))

    acc = dict(funding=0.0, boros=0.0, staking=0.0, borrow=0.0, price=0.0, costs=0.0, liq_loss=0.0)
    ev = dict(rebal=0, liq_compound=0, liq_hl=0, boros_rolls=0)

    def target_ltv(t):
        if p.adaptive and not np.isnan(carry[t]) and carry[t] < 0:
            return p.adaptive_low_ltv
        return p.ltv

    def allocate(E, P, L):
        bf = p.boros_frac * p.boros_margin
        N = E / ((1 - L) + 1 / p.hl_lev + bf)
        return N / P, L * N, N / p.hl_lev, bf * N  # q, D, M, B

    # ---- initial positions
    P = close[0]
    L0 = target_ltv(0)
    q, D, M, B = allocate(p.capital, P, L0)
    cost = (q * P * (p.swap_bps + p.perp_bps) + (M + B) * p.transfer_bps) / 1e4 + p.fixed_cost
    q, D, M, B = allocate(p.capital - cost, P, L0)
    n = q
    acc["costs"] += cost
    P_ref, t_ref = P, 0
    pending = None
    bor = None  # active Boros swap: dict(n_eth, fixed, maturity)

    rec_t, rec = [], []
    max_ltv, max_lev = 0.0, 0.0

    for t in range(1, T):
        Pp, P, hi, lo = close[t - 1], close[t], high[t], low[t]
        forced = False

        # ---- 1. intrabar liquidation checks (state from previous bar)
        if q > 0 and D > 0:
            ltv_worst = D / (q * lo)
            max_ltv = max(max_ltv, ltv_worst)
            if ltv_worst >= p.liq_cf:
                P_liq = D / (q * p.liq_cf)
                acc["price"] += q * (P_liq - Pp)
                credit = p.liq_factor * q * P_liq - D           # absorb: all collateral seized
                acc["liq_loss"] += (1 - p.liq_factor) * q * P_liq
                M += credit                                     # leftover USDC (sent to HL later)
                q, D = 0.0, 0.0
                ev["liq_compound"] += 1
                forced = True
        if n > 0:
            eq_worst = M - n * (hi - Pp)
            lev_worst = n * hi / max(eq_worst, 1e-9)
            max_lev = max(max_lev, lev_worst if eq_worst > 0 else np.inf)
            if eq_worst <= p.hl_mmr * n * hi:
                P_liq = (M + n * Pp) / (n * (1 + p.hl_mmr))
                acc["price"] += -n * (P_liq - Pp)
                acc["liq_loss"] += max(M - n * (P_liq - Pp), 0.0)  # remaining margin assumed lost
                M, n = 0.0, 0.0
                ev["liq_hl"] += 1
                forced = True

        # ---- 2. hourly accruals
        if q > 0:
            acc["price"] += q * (P - Pp)
        if n > 0:
            acc["price"] += -n * (P - Pp)
            M += -n * (P - Pp)
            f_pay = n * P * fund[t]
            M += f_pay
            acc["funding"] += f_pay
        if bor is not None:
            pay = bor["n_eth"] * P * ((bor["fixed"] - p.boros_settle_fee) / H_PER_YEAR - fund[t])
            B += pay
            acc["boros"] += pay
        g = q * P * (np.exp(stake[t]) - 1)
        q *= np.exp(stake[t])
        acc["staking"] += g
        i = D * (np.exp(borr[t]) - 1)
        D += i
        acc["borrow"] -= i

        # ---- 3. Boros roll
        if p.boros_frac > 0 and boros_by_day and (bor is None or times[t] >= bor["maturity"]):
            day = times[t].floor("D")
            opts = [(m, r) for m, r in boros_by_day.get(day, []) if (m - times[t]).days >= p.boros_min_days]
            if opts:
                m, r = min(opts, key=lambda x: x[0])
                trailing = fund[max(0, t - 720):t].mean() * H_PER_YEAR if t > 24 else -np.inf
                if p.boros_rule == "rich" and r - p.boros_spread <= trailing:
                    bor = dict(n_eth=0.0, fixed=0.0, maturity=m)  # stay floating until next maturity
                else:
                    yrs = (m - times[t]).total_seconds() / (365 * 86400)
                    n_b = p.boros_frac * n
                    c = n_b * P * p.boros_taker * yrs
                    B -= c
                    acc["costs"] += c
                    bor = dict(n_eth=n_b, fixed=r - p.boros_spread, maturity=m)
                    ev["boros_rolls"] += 1
            elif bor is not None:
                bor = None  # no market listed: run floating until one appears

        # ---- 4. rebalance trigger
        V = q * P
        E = V - D + M + B
        L_t = target_ltv(t)
        ltv_now = D / V if V > 0 else 0.0
        drift = abs(q - n) / max(q, 1e-9) if q > 0 else 1.0
        trig = (forced or abs(P / P_ref - 1) >= p.band or (t - t_ref) >= p.max_days * 24
                or drift > 0.03 or (p.adaptive and abs(ltv_now - L_t) > 0.1))
        if trig and pending is None:
            pending = t + (0 if forced else p.lag_h)
        if pending is not None and t >= pending:
            q2, D2, M2, B2 = allocate(E, P, L_t)
            cost = ((abs(q2 - q) * P * p.swap_bps + abs(q2 - n) * P * p.perp_bps
                     + (abs(M2 - M) + abs(B2 - B)) * p.transfer_bps) / 1e4 + p.fixed_cost)
            q, D, M, B = allocate(E - cost, P, L_t)
            n = q
            acc["costs"] += cost
            ev["rebal"] += 1
            P_ref, t_ref, pending = P, t, None

        if t % 24 == 0 or t == T - 1:
            V = q * P
            rec_t.append(times[t])
            rec.append((V - D + M + B, D / V if V else 0.0, n * P / M if M > 0 else 0.0, P,
                        acc["funding"], acc["boros"], acc["staking"], acc["borrow"], acc["costs"],
                        acc["liq_loss"]))

    # exit costs (unwind everything)
    exit_cost = (q * P * (p.swap_bps + p.perp_bps) + M * p.transfer_bps) / 1e4 + p.fixed_cost
    acc["costs"] += exit_cost
    hist = pd.DataFrame(rec, index=pd.DatetimeIndex(rec_t),
                        columns=["equity", "ltv", "hl_lev", "eth", "funding", "boros", "staking",
                                 "borrow", "costs", "liq_loss"])
    hist.iloc[-1, hist.columns.get_loc("equity")] -= exit_cost
    hist.iloc[-1, hist.columns.get_loc("costs")] = acc["costs"]
    return dict(params=p, hist=hist, acc=acc, events=ev, max_ltv=max_ltv, max_lev=max_lev)


# -------------------------------------------------------------------------- metrics
def metrics(res: dict) -> dict:
    h, p = res["hist"], res["params"]
    yrs = (h.index[-1] - h.index[0]).total_seconds() / (365 * 86400)
    e0, e1 = p.capital, h.equity.iloc[-1]
    r = h.equity.pct_change().dropna()
    dd = (h.equity / h.equity.cummax() - 1).min()
    a = res["acc"]
    out = dict(
        label=p.label, ltv=p.ltv, hl_lev=p.hl_lev, band=p.band, lag_h=p.lag_h,
        boros_frac=p.boros_frac, adaptive=p.adaptive,
        years=round(yrs, 2),
        cagr=(e1 / e0) ** (1 / yrs) - 1 if e1 > 0 else -1.0,
        vol=r.std() * np.sqrt(365),
        max_dd=dd,
        sharpe=(r.mean() * 365) / (r.std() * np.sqrt(365)) if r.std() > 0 else np.nan,
        rebalances=res["events"]["rebal"],
        liq_compound=res["events"]["liq_compound"],
        liq_hl=res["events"]["liq_hl"],
        max_ltv_seen=res["max_ltv"],
        max_hl_lev_seen=res["max_lev"],
        gross_notional_x=1 / ((1 - p.ltv) + 1 / p.hl_lev + p.boros_frac * p.boros_margin),
    )
    for k in ("funding", "boros", "staking", "borrow", "costs", "liq_loss"):
        out[f"{k}_apr"] = (a[k] if k not in ("costs", "liq_loss") else -a[k]) / e0 / yrs
    return out


def yearly(res: dict) -> pd.Series:
    eq = res["hist"].equity
    y = eq.groupby(eq.index.year).last()
    first = pd.Series([res["params"].capital], index=[eq.index[0].year - 1])
    y = pd.concat([first, y])
    out = y.pct_change().dropna()
    # annualise partial first/last years
    spans = {}
    for yr in out.index:
        s = max(pd.Timestamp(f"{yr}-01-01", tz="UTC"), eq.index[0])
        e = min(pd.Timestamp(f"{yr}-12-31 23:00", tz="UTC"), eq.index[-1])
        spans[yr] = (e - s).total_seconds() / (365 * 86400)
    return pd.DataFrame({"return": out, "years": pd.Series(spans)})
