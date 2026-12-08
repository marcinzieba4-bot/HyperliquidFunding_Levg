"""1-minute backtest of the same delta-neutral carry, built to answer one question:
with ~10-minute USDC transfers between Compound and Hyperliquid and near-continuous
rebalancing, how much leverage can the structure carry?

Differences vs the hourly engine (backtest.py):
  * 1-minute ETH bars (Binance archive); liquidations checked on every minute's high/low.
  * Transfers really are in flight: USDC leaves one venue at decision time and lands on the
    other `lag_min` minutes later. While in flight it protects neither leg.
        ETH up   -> borrow USDC on Compound now, it reaches HL margin lag_min later
        ETH down -> withdraw USDC from HL now ($1 fee), it repays Compound debt lag_min later
  * "Transfer-first" rebalancing: on every +-band move the equity is re-split between the
    venues. The position is traded only when total leverage drifts: shrink as soon as notional
    is > resize_down above target (risk-reducing, instant), grow back only when it is
    > resize_up below target AND no transfer is in flight.
  * Optional instant de-leverage (no transfer needed, executes at the minute close):
        Compound LTV > em_ltv  -> sell wstETH, repay USDC, buy back the same ETH on HL
        HL leverage  > em_lev  -> buy back short down to target, sell the same wstETH, repay
    Both are single on-chain / on-exchange actions, so they are not subject to the lag.
  * Defaults are Arbitrum: Compound cUSDCv3 wstETH (borrow CF 80%, liquidation CF 85%,
    10% penalty), Arbitrum USDC borrow rates, cheap L2 gas.
"""
from __future__ import annotations

from dataclasses import dataclass, asdict
from pathlib import Path

import numpy as np
import pandas as pd
from numba import njit

DATA = Path(__file__).resolve().parent.parent / "data"
MIN_PER_YEAR = 525_600.0


def load_minute(chain: str = "arbitrum") -> pd.DataFrame:
    px = pd.read_parquet(DATA / "eth_usdt_1m.parquet").astype("float64")
    fu = pd.read_csv(DATA / "hl_eth_funding_hourly.csv", index_col=0, parse_dates=True).funding
    li = pd.read_csv(DATA / "lido_steth_apy_daily.csv", index_col=0, parse_dates=True).steth_apy_pct / 100
    cp = pd.read_csv(DATA / f"compound_usdc_{chain}_daily.csv", index_col=0, parse_dates=True).borrow_apr
    start = max(px.index[0], fu.index[0], cp.index[0])
    end = min(px.index[-1], fu.index[-1])
    df = px.loc[start:end].copy()
    # funding is paid once per hour: put that hour's rate on the hh:00 minute, 0 elsewhere
    f = fu.reindex(pd.date_range(fu.index[0], fu.index[-1], freq="h")).ffill()
    df["fund"] = 0.0
    on_hour = df.index.minute == 0
    df.loc[on_hour, "fund"] = f.reindex(df.index[on_hour]).fillna(0.0).to_numpy()
    df["stake_apy"] = li.reindex(df.index, method="ffill")
    df["borrow_apr"] = cp.reindex(df.index, method="ffill")
    df = df.dropna()
    df["stake_m"] = np.log1p(df.stake_apy) / MIN_PER_YEAR
    df["borr_m"] = df.borrow_apr / MIN_PER_YEAR
    return df


@dataclass
class MParams:
    ltv: float = 0.60
    hl_lev: float = 3.0
    band: float = 0.02            # re-split equity every +-band ETH move
    lag_min: int = 10             # transfer time between venues, minutes
    resize_down: float = 0.03     # shrink both legs when notional > target by 3%
    resize_up: float = 0.10       # grow both legs when notional < target by 10% (no transfer in flight)
    max_days: float = 30.0
    emergency: bool = False       # instant de-leverage valve
    em_buffer: float = 0.5        # trigger at target + em_buffer x (liquidation - target)
    capital: float = 100_000.0
    borrow_cf: float = 0.80       # Arbitrum cUSDCv3 wstETH
    liq_cf: float = 0.85
    liq_factor: float = 0.90
    hl_mmr: float = 0.02
    swap_bps: float = 5.0
    perp_bps: float = 4.5
    gas_to_hl: float = 0.3        # borrow + bridge deposit on Arbitrum
    gas_to_comp: float = 1.3      # HL $1 withdrawal fee + repay gas
    gas_trade: float = 0.3
    min_transfer: float = 0.002   # ignore transfers below 0.2% of equity
    label: str = ""


@njit(cache=True)
def _sim(h, l, c, fund, stake_m, borr_m,
         capital, L, x, band, lag, rs_down, rs_up, max_min, emergency, em_buffer,
         borrow_cf, liq_cf, liq_factor, mmr, swap, perp, gas_hl, gas_c, gas_trade, min_tr,
         rec_every):
    T = c.shape[0]
    K = 64
    p_hl_amt = np.zeros(K); p_hl_t = np.zeros(K, np.int64); n_hl = 0
    p_c_amt = np.zeros(K); p_c_t = np.zeros(K, np.int64); n_c = 0
    denom = (1.0 - L) + 1.0 / x
    em_ltv = L + em_buffer * (liq_cf - L)
    # HL liquidation leverage ~ 1/mmr; emergency at target + em_buffer x (gap in margin terms)
    em_lev = 1.0 / (1.0 / x - em_buffer * (1.0 / x - mmr))

    P = c[0]
    N = capital / denom
    cost0 = N * (swap + perp) / 1e4 + gas_trade + gas_hl
    N = (capital - cost0) / denom
    q = N / P; D = L * N; M = N / x; n = q
    P_ref = P; i_ref = 0
    acc_f = 0.0; acc_s = 0.0; acc_b = 0.0; acc_px = 0.0; acc_cost = cost0; acc_liq = 0.0
    n_liq_c = 0; n_liq_h = 0; n_tr = 0; n_resize = 0; n_em = 0
    max_ltv = 0.0; max_lev = 0.0
    nrec = T // rec_every + 2
    rec = np.zeros((nrec, 6)); r = 0
    ruined = False

    for i in range(1, T):
        Pp = c[i - 1]; P = c[i]; hi = h[i]; lo = l[i]
        forced = False
        # ---------- intrabar liquidation checks
        if q > 0.0 and D > 0.0:
            lw = D / (q * lo)
            if lw > max_ltv:
                max_ltv = lw
            if lw >= liq_cf:
                P_liq = D / (q * liq_cf)
                acc_px += q * (P_liq - Pp)
                acc_liq += (1.0 - liq_factor) * q * P_liq
                D = D - liq_factor * q * P_liq       # negative D = USDC left supplied on Compound
                q = 0.0
                n_liq_c += 1
                forced = True
        if n > 0.0:
            ew = M - n * (hi - Pp)
            lv = n * hi / ew if ew > 0 else 1e9
            if lv > max_lev:
                max_lev = lv
            if ew <= mmr * n * hi:
                P_liq = (M + n * Pp) / (n * (1.0 + mmr))
                acc_px += -n * (P_liq - Pp)
                rem = M - n * (P_liq - Pp)
                if rem > 0:
                    acc_liq += rem
                M = 0.0; n = 0.0
                n_liq_h += 1
                forced = True
        # ---------- marks, funding, accruals
        if q > 0.0:
            acc_px += q * (P - Pp)
        if n > 0.0:
            d = -n * (P - Pp)
            M += d; acc_px += d
            if fund[i] != 0.0:
                fp = n * P * fund[i]
                M += fp; acc_f += fp
        g = np.exp(stake_m[i])
        acc_s += q * P * (g - 1.0); q *= g
        if D > 0.0:
            it = D * (np.exp(borr_m[i]) - 1.0)
            D += it; acc_b += it
        # ---------- arrivals
        j = 0
        while j < n_hl:
            if p_hl_t[j] <= i:
                M += p_hl_amt[j]
                p_hl_amt[j] = p_hl_amt[n_hl - 1]; p_hl_t[j] = p_hl_t[n_hl - 1]; n_hl -= 1
            else:
                j += 1
        j = 0
        while j < n_c:
            if p_c_t[j] <= i:
                D -= p_c_amt[j]
                p_c_amt[j] = p_c_amt[n_c - 1]; p_c_t[j] = p_c_t[n_c - 1]; n_c -= 1
            else:
                j += 1
        pend_hl = 0.0
        for j in range(n_hl):
            pend_hl += p_hl_amt[j]
        pend_c = 0.0
        for j in range(n_c):
            pend_c += p_c_amt[j]
        V = q * P
        E = V - D + M + pend_hl + pend_c
        if E <= 0.0:
            ruined = True
            rec[r, 0] = i; rec[r, 1] = E; r += 1
            break

        # ---------- after a liquidation: rebuild at the close (optimistic: instant re-funding)
        if forced:
            Nn = E / denom
            c1 = (abs(Nn / P - q) * P * swap + abs(Nn / P - n) * P * perp) / 1e4 + gas_trade + gas_hl + gas_c
            acc_cost += c1
            E -= c1
            Nn = E / denom
            q = Nn / P; D = L * Nn; M = Nn / x; n = q
            n_hl = 0; n_c = 0
            P_ref = P; i_ref = i
            continue

        # ---------- instant de-leverage valve (no transfer needed)
        if emergency:
            if V > 0.0 and D / V > em_ltv:
                s = (D - L * V) / (1.0 - L)           # USD of wstETH to sell -> LTV back to target
                if s > V:
                    s = V
                q -= s / P
                D -= s * (1.0 - swap / 1e4)
                dn = min(s / P, n)
                n -= dn
                M -= dn * P * perp / 1e4
                cc = s * (swap + perp) / 1e4 + gas_trade
                acc_cost += cc
                n_em += 1
                V = q * P
            if M > 0.0 and n * P / M > em_lev:
                n_new = x * M / P
                dn = n - n_new
                n = n_new
                M -= dn * P * perp / 1e4
                sq = min(dn, q)
                q -= sq
                D -= sq * P * (1.0 - swap / 1e4)
                acc_cost += dn * P * (swap + perp) / 1e4 + gas_trade
                n_em += 1
                V = q * P

        # ---------- regular rebalance: re-split equity (transfer), resize only if drifted
        drift = abs(q - n) / q if q > 0 else 0.0
        if abs(P / P_ref - 1.0) >= band or (i - i_ref) >= max_min or drift > 0.02:
            E = V - D + M + pend_hl + pend_c
            Nt = E / denom
            dev = V / Nt - 1.0 if q > 0.0 else -1.0
            grow_ok = n_hl == 0 and n_c == 0
            if dev > rs_down or (dev < -rs_up and grow_ok) or drift > 0.02:
                dq = Nt / P - q
                tc = abs(dq) * P * swap / 1e4
                q += dq
                D += dq * P + tc                     # buy with borrowed USDC / sell and repay
                pc = abs(q - n) * P * perp / 1e4
                n = q
                M -= pc
                acc_cost += tc + pc + gas_trade
                n_resize += 1
                V = q * P
            E = V - D + M + pend_hl + pend_c
            Mt = E * (1.0 / x) / denom
            need = Mt - (M + pend_hl)
            if need > min_tr * E:
                room = borrow_cf * 0.98 * V - D
                amt = need if need < room else room
                if amt > 0.0 and n_hl < K:
                    D += amt
                    p_hl_amt[n_hl] = amt - gas_hl; p_hl_t[n_hl] = i + lag; n_hl += 1
                    acc_cost += gas_hl
                    n_tr += 1
            elif need < -min_tr * E and n_c < K:
                amt = -need
                M -= amt
                p_c_amt[n_c] = amt - gas_c; p_c_t[n_c] = i + lag; n_c += 1
                acc_cost += gas_c
                n_tr += 1
            P_ref = P; i_ref = i

        if i % rec_every == 0:
            V = q * P
            rec[r, 0] = i
            rec[r, 1] = V - D + M + pend_hl + pend_c
            rec[r, 2] = D / V if V > 0 else 0.0
            rec[r, 3] = n * P / M if M > 0 else 0.0
            rec[r, 4] = acc_cost
            rec[r, 5] = acc_f
            r += 1

    # exit
    V = q * P
    exit_cost = (V * (swap + perp)) / 1e4 + gas_c + gas_trade
    acc_cost += exit_cost
    E_end = V - D + M - exit_cost
    for j in range(n_hl):
        E_end += p_hl_amt[j]
    for j in range(n_c):
        E_end += p_c_amt[j]
    if ruined:
        E_end = 0.0
    stats = np.array([E_end, acc_f, acc_s, -acc_b, acc_px, -acc_cost, -acc_liq,
                      n_liq_c, n_liq_h, n_tr, n_resize, n_em, max_ltv, max_lev, 1.0 if ruined else 0.0])
    return stats, rec[:r]


def run(df: pd.DataFrame, p: MParams) -> dict:
    stats, rec = _sim(
        df.high.to_numpy(), df.low.to_numpy(), df.close.to_numpy(), df.fund.to_numpy(),
        df.stake_m.to_numpy(), df.borr_m.to_numpy(),
        p.capital, p.ltv, p.hl_lev, p.band, p.lag_min, p.resize_down, p.resize_up, int(p.max_days * 1440),
        p.emergency, p.em_buffer, p.borrow_cf, p.liq_cf, p.liq_factor, p.hl_mmr,
        p.swap_bps, p.perp_bps, p.gas_to_hl, p.gas_to_comp, p.gas_trade, p.min_transfer, 1440)
    idx = df.index[rec[:, 0].astype(int)]
    hist = pd.DataFrame(rec[:, 1:], index=idx, columns=["equity", "ltv", "hl_lev", "costs", "funding"])
    keys = ["equity_end", "funding", "staking", "borrow", "price", "costs", "liq_loss", "liq_compound",
            "liq_hl", "transfers", "resizes", "emergency_delevs", "max_ltv_seen", "max_hl_lev_seen", "ruined"]
    s = dict(zip(keys, stats))
    yrs = (df.index[-1] - df.index[0]).total_seconds() / (365 * 86400)
    e = hist.equity
    r = e.pct_change().dropna()
    out = dict(
        label=p.label, ltv=p.ltv, hl_lev=p.hl_lev, band=p.band, lag_min=p.lag_min,
        emergency=p.emergency, capital=p.capital,
        total_lev=1 / ((1 - p.ltv) + 1 / p.hl_lev),
        cagr=(s["equity_end"] / p.capital) ** (1 / yrs) - 1 if s["equity_end"] > 0 else -1.0,
        max_dd=(e / e.cummax() - 1).min() if not s["ruined"] else -1.0,
        vol=r.std() * np.sqrt(365),
        liq_compound=int(s["liq_compound"]), liq_hl=int(s["liq_hl"]), ruined=bool(s["ruined"]),
        transfers_per_year=s["transfers"] / yrs, resizes_per_year=s["resizes"] / yrs,
        emergency_per_year=s["emergency_delevs"] / yrs,
        max_ltv_seen=s["max_ltv_seen"], max_hl_lev_seen=min(s["max_hl_lev_seen"], 999.0),
    )
    for k in ("funding", "staking", "borrow", "costs", "liq_loss"):
        out[f"{k}_apr"] = s[k] / p.capital / yrs
    return dict(metrics=out, hist=hist, params=p)
