"""v2 minute engine: lending venue choice, intra-minute 'unwind the loop' valve, realistic
oracle path, reinvest vs take-profit. Answers: which lender, how much leverage, is 25%/yr doable?

What is new vs backtest_minute.py
----------------------------------
* Lending venue liquidation rules
    absorb  (Compound III): all collateral seized, (1-liq_factor) of it lost, position gone
    partial (Aave v3)     : liquidator repays close_factor (50%) of debt (100% if HF<0.95),
                            seizes repaid x (1+bonus) of collateral -> only a slice is lost
    full    (Morpho Blue) : debt repaid in full, seizes debt x LIF; loss = (LIF-1) x debt
    to-LT   (Fluid)       : repays just enough to bring LTV back to LT, 2.5% penalty on that slice
  Only the looped part of the position is leveraged: the first wstETH you post is yours. A
  liquidation still sells *your* collateral, which is why the rule above matters.
* Instant 'unwind the loop' valve, intra-minute (stop-style). It needs no transfer:
    lending side: when the oracle price falls to where LTV = em_ltv, a bot sells wstETH and
      repays (flash-loan style, one tx) down to LTV em_to_ltv, and buys back the same ETH on
      HL; executed `slip` worse than the trigger price.
    HL side: a reduce-only stop on HL's mark price buys back short down to em_to_lev
      leverage when leverage hits em_lev; the same ETH of wstETH is sold and the debt repaid.
  If the price gaps past the liquidation level before the trigger fills, the liquidation wins.
* Price path: liquidation/valve checks use 'oracle-like' extremes. The candle body (open..close)
  is kept, and only k_dn / k_up of the wick beyond it. Calibrated on every Chainlink ETH/USD
  update in the Aug-2024, Feb-2025 and Oct-2025 crashes, Chainlink kept ~0-15% of Binance's
  down-wicks and ~30-75% of its up-wicks (results/oracle_vs_binance_summary.csv). HL's mark is
  a median of a multi-exchange oracle, its own book and CEX perps, so a Binance-only wick
  cannot liquidate either. k=1 reproduces raw Binance (stress case).
* Transfers: Circle CCTP fast transfers (~8 s Arbitrum<->HyperCore, ~$0.2) -> default lag 1 min.
* reinvest=False: every 30 days profit above the starting capital is withdrawn and kept aside.
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
import pandas as pd
from numba import njit

DATA = Path(__file__).resolve().parent.parent / "data"
MIN_PER_YEAR = 525_600.0

# lending venues: wstETH collateral, USDC debt. Risk params read on-chain 2026-12-08 unless noted.
VENUES = {
    "compound_arb": dict(rates="compound_usdc_arbitrum_daily.csv", max_ltv=0.80, lt=0.85, bonus=0.10,
                         mode=0, close_factor=1.0, note="Compound III cUSDCv3 Arbitrum"),
    "compound_eth": dict(rates="compound_usdc_ethereum_daily.csv", max_ltv=0.82, lt=0.86, bonus=0.09,
                         mode=0, close_factor=1.0, note="Compound III cUSDCv3 Ethereum"),
    "aave_arb": dict(rates="aave_usdc_arbitrum_daily.csv", max_ltv=0.75, lt=0.79, bonus=0.072,
                     mode=1, close_factor=0.5, note="Aave v3 Arbitrum"),
    "aave_eth": dict(rates="aave_usdc_ethereum_daily.csv", max_ltv=0.79, lt=0.82, bonus=0.06,
                     mode=1, close_factor=0.5, note="Aave v3 Ethereum Core"),
    # Morpho Blue wstETH/USDC LLTV 86%: no separate max LTV, LIF = 1/(0.3*0.86+0.7) = 1.0438,
    # liquidators may repay any amount -> modelled as the whole debt (worst case)
    "morpho_eth": dict(rates="morpho_wsteth_usdc_ethereum_daily.csv", max_ltv=0.86, lt=0.86, bonus=0.0438,
                       mode=2, close_factor=1.0, note="Morpho Blue Ethereum wstETH/USDC 86%"),
    "morpho_base": dict(rates="morpho_wsteth_usdc_base_daily.csv", max_ltv=0.86, lt=0.86, bonus=0.0438,
                        mode=2, close_factor=1.0, note="Morpho Blue Base wstETH/USDC 86%"),
    "morpho_arb": dict(rates="morpho_wsteth_usdc_arbitrum_daily.csv", max_ltv=0.86, lt=0.86, bonus=0.0438,
                       mode=2, close_factor=1.0, note="Morpho Blue Arbitrum wstETH/USDC 86%"),
    # HyperLend (HyperEVM, Aave fork): collateral is UETH (bridged ETH) -> no staking yield
    "hyperlend": dict(rates="hyperlend_usdc_daily.csv", max_ltv=0.65, lt=0.755, bonus=0.15,
                      mode=1, close_factor=0.5, stake=False, note="HyperLend UETH/USDC (no staking)"),
    # Fluid wstETH/USDC vault: liquidates only what brings the position back to LT, 2.5% penalty.
    # No public rate history -> used only in the liquidation-mechanics stress (with another venue's rates).
    "fluid_eth": dict(rates="compound_usdc_ethereum_daily.csv", max_ltv=0.82, lt=0.88, bonus=0.025,
                      mode=3, close_factor=1.0, note="Fluid vault (mechanics only; rates borrowed)"),
}


def add_venue(key, rates_csv, max_ltv, lt, bonus, mode, close_factor=1.0, note=""):
    VENUES[key] = dict(rates=rates_csv, max_ltv=max_ltv, lt=lt, bonus=bonus, mode=mode,
                       close_factor=close_factor, note=note)


_PX = None


def load(venue: str, start: str | None = None) -> pd.DataFrame:
    global _PX
    if _PX is None:
        _PX = pd.read_parquet(DATA / "eth_usdt_1m.parquet").astype("float64")
    px = _PX
    fu = pd.read_csv(DATA / "hl_eth_funding_hourly.csv", index_col=0, parse_dates=True).funding
    li = pd.read_csv(DATA / "lido_steth_apy_daily.csv", index_col=0, parse_dates=True).steth_apy_pct / 100
    br = pd.read_csv(DATA / VENUES[venue]["rates"], index_col=0, parse_dates=True).borrow_apr
    s = max(px.index[0], fu.index[0], br.index[0], pd.Timestamp(start, tz="UTC") if start else px.index[0])
    e = min(px.index[-1], fu.index[-1])
    df = px.loc[s:e].copy()
    f = fu.reindex(pd.date_range(fu.index[0], fu.index[-1], freq="h")).ffill()
    df["fund"] = 0.0
    on = df.index.minute == 0
    df.loc[on, "fund"] = f.reindex(df.index[on]).fillna(0.0).to_numpy()
    df["stake_apy"] = li.reindex(df.index, method="ffill")
    df["borrow_apr"] = br.reindex(df.index, method="ffill")
    df = df.dropna()
    df["stake_m"] = np.log1p(df.stake_apy) / MIN_PER_YEAR * (1.0 if VENUES[venue].get("stake", True) else 0.0)
    df["borr_m"] = df.borrow_apr / MIN_PER_YEAR
    return df


@dataclass
class VParams:
    venue: str = "compound_arb"
    ltv: float = 0.70
    hl_lev: float = 5.0
    band: float = 0.02
    lag_min: int = 1               # CCTP fast transfer
    resize_down: float = 0.03
    resize_up: float = 0.10
    max_days: float = 30.0
    valve: bool = True
    em_frac: float = 0.5           # valve fires halfway from target to liquidation
    em_to_ltv: float | None = None # unwind loop down to this LTV (default: target - 0.15)
    em_to_lev: float | None = None # HL leverage after valve (default: target)
    slip: float = 0.01             # price moves 1% further before the valve fills (both legs fill there)
    valve_impact_bps: float = 50.0 # extra cost on valve trades: DEX impact selling wstETH in a crash
    k_dn: float = 0.25             # share of Binance down-wick the oracle sees
    k_up: float = 0.5              # share of Binance up-wick
    hl_mmr: float = 0.02
    hl_liq_loss: float = 1.0       # share of the margin left at liquidation that is lost
    capital: float = 100_000.0
    reinvest: bool = True
    swap_bps: float = 5.0
    perp_bps: float = 4.5
    gas_to_hl: float = 0.3         # borrow + CCTP fee
    gas_to_comp: float = 0.5       # CCTP withdrawal + repay
    gas_trade: float = 0.3
    min_transfer: float = 0.002
    label: str = ""


@njit(cache=True)
def _sim(o, h, l, c, fund, stake_m, borr_m,
         capital, L, x, band, lag, rs_down, rs_up, max_min,
         valve, em_ltv, em_to_ltv, em_lev, em_to_lev, slip, vimp, kdn, kup,
         max_ltv, lt, mode, bonus, close_factor, mmr, hl_liq_loss,
         swap, perp, gas_hl, gas_c, gas_trade, min_tr, reinvest, rec_every):
    T = c.shape[0]
    K = 64
    p_hl_amt = np.zeros(K); p_hl_t = np.zeros(K, np.int64); n_hl = 0
    p_c_amt = np.zeros(K); p_c_t = np.zeros(K, np.int64); n_c = 0
    denom = (1.0 - L) + 1.0 / x
    sw = swap / 1e4; pf = perp / 1e4

    P = c[0]
    cost0 = capital / denom * (sw + pf) + gas_trade + gas_hl
    N = (capital - cost0) / denom
    q = N / P; D = L * N; M = N / x; n = q
    P_ref = P; i_ref = 0; i_pay = 0
    withdrawn = 0.0
    a_f = 0.0; a_s = 0.0; a_b = 0.0; a_cost = cost0; a_liq = 0.0
    n_lc = 0; n_lh = 0; n_tr = 0; n_rs = 0; n_vl = 0; n_vh = 0
    mx_ltv = 0.0; mx_lev = 0.0
    rec = np.zeros(((T // rec_every) + 2, 16)); r = 0
    ruined = False
    # trade log: minute index, kind, USD amount, ETH price, LTV after, HL leverage after
    #   1 open  2 resize up  3 resize down  4 USDC lending->HL  5 USDC HL->lending  6 valve: unwind loop
    #   7 valve: HL stop  8 lending liquidation  9 HL liquidation  10 rebuild  11 take profit  12 re-hedge
    EV = T // 4 + 64
    ev_t = np.zeros(EV, np.int64); ev_k = np.zeros(EV, np.int64); ev_v = np.zeros((EV, 4)); ne = 0
    ev_t[0] = 0; ev_k[0] = 1; ev_v[0, 0] = q * P; ev_v[0, 1] = P; ev_v[0, 2] = L; ev_v[0, 3] = x; ne = 1

    for i in range(1, T):
        Pp = c[i - 1]; P = c[i]; op = o[i]
        bmin = min(op, P); bmax = max(op, P)
        lo = bmin - kdn * (bmin - l[i])
        hi = bmax + kup * (h[i] - bmax)
        rebuild = False
        rehedge = False
        # path order inside the minute: green candle -> low first, red candle -> high first
        for ph in range(2):
            down = (ph == 0) == (P >= op)
            if down:
                # ---------------- lending leg: valve, then liquidation, at the oracle low
                if q > 0.0 and D > 0.0:
                    P_liq = D / (q * lt)
                    if valve:
                        P_tr = D / (q * em_ltv)
                        if lo <= P_tr:
                            Pe = min(P_tr, op) * (1.0 - slip)
                            if Pe > P_liq:
                                s = (D - em_to_ltv * q * Pe) / (1.0 - em_to_ltv)
                                if s > q * Pe:
                                    s = q * Pe
                                if s > 0.0:
                                    q -= s / Pe
                                    D -= s * (1.0 - sw)
                                    dn = min(s / Pe, n)
                                    M += -dn * (Pe - Pp) - dn * Pe * pf   # buy back at Pe, realise
                                    n -= dn
                                    a_cost += s * (sw + pf + vimp) + gas_trade
                                    D += s * vimp
                                    n_vl += 1
                                    if ne < EV:
                                        ev_t[ne] = i; ev_k[ne] = 6; ev_v[ne, 0] = s; ev_v[ne, 1] = Pe
                                        ev_v[ne, 2] = D / (q * Pe) if q > 0.0 else 0.0
                                        ev_v[ne, 3] = n * Pe / M if M > 0.0 else 0.0
                                        ne += 1
                                    P_liq = D / (q * lt) if q > 0.0 else 0.0
                    lw = D / (q * lo) if q > 0.0 else 0.0
                    if lw > mx_ltv:
                        mx_ltv = lw
                    a_liq0 = a_liq
                    if q > 0.0 and lw >= lt:
                        n_lc += 1
                        if mode == 0:            # Compound absorb: everything goes
                            a_liq += bonus * q * P_liq
                            D = D - (1.0 - bonus) * q * P_liq
                            q = 0.0
                            rebuild = True
                        elif mode == 3:          # Fluid: only enough to get back to LT, at the oracle low
                            rep = (D - lt * q * lo) / (1.0 - lt * (1.0 + bonus))
                            if rep > D:
                                rep = D
                            seize = rep * (1.0 + bonus) / lo
                            if seize > q:
                                seize = q
                            a_liq += seize * lo - rep
                            q -= seize
                            D -= rep
                            rehedge = True
                        else:
                            hf = lt / lw
                            rep = D if (mode == 2 or hf < 0.95) else close_factor * D
                            seize = rep * (1.0 + bonus) / P_liq
                            if seize > q:
                                seize = q
                            a_liq += seize * P_liq - rep
                            q -= seize
                            D -= rep
                            rehedge = True
                    if lw >= lt and ne < EV:          # a lending liquidation happened in this step
                        ev_t[ne] = i; ev_k[ne] = 8; ev_v[ne, 0] = a_liq - a_liq0; ev_v[ne, 1] = lo
                        ev_v[ne, 2] = D / (q * lo) if q > 0.0 else 0.0
                        ev_v[ne, 3] = n * lo / M if M > 0.0 else 0.0
                        ne += 1
            else:
                # ---------------- HL leg: valve (reduce-only stop on mark), then liquidation
                if n > 0.0:
                    if valve:
                        P_th = (M + n * Pp) / (n * (1.0 + 1.0 / em_lev))
                        if hi >= P_th:
                            Pe = max(P_th, op) * (1.0 + slip)
                            P_hl = (M + n * Pp) / (n * (1.0 + mmr))
                            if Pe < P_hl:
                                eq_e = M - n * (Pe - Pp)
                                n_new = em_to_lev * eq_e / Pe
                                if n_new < n:
                                    dn = n - n_new
                                    M += -dn * (Pe - Pp) - dn * Pe * pf
                                    n = n_new
                                    sq = min(dn, q)
                                    q -= sq
                                    D -= sq * Pe * (1.0 - sw)
                                    a_cost += dn * Pe * (sw + pf + vimp) + gas_trade
                                    D += dn * Pe * vimp
                                    n_vh += 1
                                    if ne < EV:
                                        ev_t[ne] = i; ev_k[ne] = 7; ev_v[ne, 0] = dn * Pe; ev_v[ne, 1] = Pe
                                        ev_v[ne, 2] = D / (q * Pe) if q > 0.0 else 0.0
                                        ev_v[ne, 3] = n * Pe / M if M > 0.0 else 0.0
                                        ne += 1
                    ew = M - n * (hi - Pp)
                    lv = n * hi / ew if ew > 0.0 else 1e9
                    if lv > mx_lev:
                        mx_lev = lv
                    if ew <= mmr * n * hi:
                        P_l = (M + n * Pp) / (n * (1.0 + mmr))
                        rem = M - n * (P_l - Pp)
                        a_liq += hl_liq_loss * max(rem, 0.0)
                        M = (1.0 - hl_liq_loss) * max(rem, 0.0) + n * Pp - n * Pp  # position closed
                        n = 0.0
                        n_lh += 1
                        if ne < EV:
                            ev_t[ne] = i; ev_k[ne] = 9; ev_v[ne, 0] = hl_liq_loss * max(rem, 0.0); ev_v[ne, 1] = P_l
                            ev_v[ne, 2] = D / (q * P_l) if q > 0.0 else 0.0; ev_v[ne, 3] = 0.0
                            ne += 1
                        rebuild = True
        # ---------------- marks to close, funding, accruals
        if n > 0.0:
            M += -n * (P - Pp)
            if fund[i] != 0.0:
                fp = n * P * fund[i]
                M += fp; a_f += fp
        g = np.exp(stake_m[i])
        a_s += q * P * (g - 1.0); q *= g
        if D > 0.0:
            it = D * (np.exp(borr_m[i]) - 1.0)
            D += it; a_b += it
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
        pend = 0.0
        for j in range(n_hl):
            pend += p_hl_amt[j]
        for j in range(n_c):
            pend += p_c_amt[j]
        V = q * P
        E = V - D + M + pend
        if E <= 0.0:
            ruined = True
            break

        if rebuild:        # after a full liquidation: re-establish at the close (re-funding ~1 min)
            Nn = E / denom
            c1 = (abs(Nn / P - q) * P * sw + abs(Nn / P - n) * P * pf) + gas_trade + gas_hl + gas_c
            a_cost += c1
            Nn = (E - c1) / denom
            q = Nn / P; D = L * Nn; M = Nn / x; n = q
            n_hl = 0; n_c = 0
            P_ref = P; i_ref = i
            if ne < EV:
                ev_t[ne] = i; ev_k[ne] = 10; ev_v[ne, 0] = q * P; ev_v[ne, 1] = P; ev_v[ne, 2] = L; ev_v[ne, 3] = x
                ne += 1
            continue
        if rehedge and abs(n - q) > 0.0:   # partial liquidation shrank the long: cut the short
            dn = abs(n - q)
            M -= dn * P * pf
            a_cost += dn * P * pf
            n = q
            if ne < EV:
                ev_t[ne] = i; ev_k[ne] = 12; ev_v[ne, 0] = dn * P; ev_v[ne, 1] = P
                ev_v[ne, 2] = D / (q * P) if q > 0.0 else 0.0; ev_v[ne, 3] = n * P / M if M > 0.0 else 0.0
                ne += 1

        # ---------------- take profit (no reinvest)
        if (not reinvest) and (i - i_pay) >= 43200:
            i_pay = i
            surplus = E - capital
            if surplus > 0.0:
                M -= surplus
                withdrawn += surplus
                E -= surplus
                if ne < EV:
                    ev_t[ne] = i; ev_k[ne] = 11; ev_v[ne, 0] = surplus; ev_v[ne, 1] = P
                    ev_v[ne, 2] = D / (q * P) if q > 0.0 else 0.0; ev_v[ne, 3] = n * P / M if M > 0.0 else 0.0
                    ne += 1
                P_ref = P * 10.0   # force a re-split below

        # ---------------- regular rebalance
        drift = abs(q - n) / q if q > 0 else 0.0
        if abs(P / P_ref - 1.0) >= band or (i - i_ref) >= max_min or drift > 0.02:
            Nt = E / denom
            dev = V / Nt - 1.0 if q > 0.0 else -1.0
            if dev > rs_down or (dev < -rs_up and n_hl == 0 and n_c == 0) or drift > 0.02:
                dq = Nt / P - q
                tc = abs(dq) * P * sw
                q += dq
                D += dq * P + tc
                pc = abs(q - n) * P * pf
                n = q
                M -= pc
                a_cost += tc + pc + gas_trade
                n_rs += 1
                V = q * P
                if ne < EV:
                    ev_t[ne] = i; ev_k[ne] = 2 if dq > 0.0 else 3; ev_v[ne, 0] = abs(dq) * P; ev_v[ne, 1] = P
                    ev_v[ne, 2] = D / V if V > 0.0 else 0.0; ev_v[ne, 3] = n * P / M if M > 0.0 else 0.0
                    ne += 1
            E = V - D + M + pend
            Mt = E * (1.0 / x) / denom
            pend_hl = 0.0
            for j in range(n_hl):
                pend_hl += p_hl_amt[j]
            need = Mt - (M + pend_hl)
            if need > min_tr * E:
                room = max_ltv * 0.98 * V - D
                amt = need if need < room else room
                if amt > 0.0 and n_hl < K:
                    D += amt
                    p_hl_amt[n_hl] = amt - gas_hl; p_hl_t[n_hl] = i + lag; n_hl += 1
                    a_cost += gas_hl; n_tr += 1
                    if ne < EV:
                        ev_t[ne] = i; ev_k[ne] = 4; ev_v[ne, 0] = amt; ev_v[ne, 1] = P
                        ev_v[ne, 2] = D / V if V > 0.0 else 0.0; ev_v[ne, 3] = n * P / (M + pend_hl + amt) if M > 0.0 else 0.0
                        ne += 1
            elif need < -min_tr * E and n_c < K:
                amt = -need
                M -= amt
                p_c_amt[n_c] = amt - gas_c; p_c_t[n_c] = i + lag; n_c += 1
                a_cost += gas_c; n_tr += 1
                if ne < EV:
                    ev_t[ne] = i; ev_k[ne] = 5; ev_v[ne, 0] = amt; ev_v[ne, 1] = P
                    ev_v[ne, 2] = (D - amt) / V if V > 0.0 else 0.0; ev_v[ne, 3] = n * P / M if M > 0.0 else 0.0
                    ne += 1
            P_ref = P; i_ref = i

        if i % rec_every == 0:
            V = q * P
            pend = 0.0     # again: a transfer started this minute is in flight, not lost
            for j in range(n_hl):
                pend += p_hl_amt[j]
            for j in range(n_c):
                pend += p_c_amt[j]
            rec[r, 0] = i
            rec[r, 1] = V - D + M + pend + withdrawn
            rec[r, 2] = D / V if V > 0 else 0.0
            rec[r, 3] = n * P / M if M > 0 else 0.0
            rec[r, 4] = a_cost
            rec[r, 5] = withdrawn
            rec[r, 6] = a_f; rec[r, 7] = a_s; rec[r, 8] = a_b; rec[r, 9] = a_liq
            rec[r, 10] = q; rec[r, 11] = D; rec[r, 12] = M + pend; rec[r, 13] = n; rec[r, 14] = P; rec[r, 15] = P_ref
            r += 1

    V = q * P
    exit_cost = V * (sw + pf) + gas_c + gas_trade
    a_cost += exit_cost
    E_end = V - D + M - exit_cost + withdrawn
    for j in range(n_hl):
        E_end += p_hl_amt[j]
    for j in range(n_c):
        E_end += p_c_amt[j]
    if ruined:
        E_end = withdrawn
    st = np.array([E_end, a_f, a_s, -a_b, -a_cost, -a_liq, n_lc, n_lh, n_tr, n_rs, n_vl, n_vh,
                   mx_ltv, mx_lev, 1.0 if ruined else 0.0, withdrawn])
    # final mark (last minute) so the book's state is exact at the end of the data
    rec[r, 0] = T - 1; rec[r, 1] = E_end; rec[r, 2] = D / V if V > 0 else 0.0; rec[r, 3] = n * P / M if M > 0 else 0.0
    rec[r, 4] = a_cost; rec[r, 5] = withdrawn; rec[r, 6] = a_f; rec[r, 7] = a_s; rec[r, 8] = a_b; rec[r, 9] = a_liq
    rec[r, 10] = q; rec[r, 11] = D; rec[r, 12] = M; rec[r, 13] = n; rec[r, 14] = P; rec[r, 15] = P_ref
    r += 1
    return st, rec[:r], ev_t[:ne], ev_k[:ne], ev_v[:ne]


EVENT_NAMES = {1: "open", 2: "resize up", 3: "resize down", 4: "USDC lending->HL", 5: "USDC HL->lending",
               6: "valve: unwind loop", 7: "valve: HL stop", 8: "lending liquidation", 9: "HL liquidation",
               10: "rebuild", 11: "take profit", 12: "re-hedge"}


def run(df: pd.DataFrame, p: VParams) -> dict:
    v = VENUES[p.venue]
    lt = v["lt"]
    L, x = p.ltv, p.hl_lev
    em_ltv = L + p.em_frac * (lt - L)
    em_to_ltv = p.em_to_ltv if p.em_to_ltv is not None else max(L - 0.15, 0.0)
    m_t = 1 / x
    em_lev = 1 / (m_t - p.em_frac * (m_t - p.hl_mmr))
    em_to_lev = p.em_to_lev if p.em_to_lev is not None else x
    st, rec, ev_t, ev_k, ev_v = _sim(
        df.open.to_numpy(), df.high.to_numpy(), df.low.to_numpy(), df.close.to_numpy(),
        df.fund.to_numpy(), df.stake_m.to_numpy(), df.borr_m.to_numpy(),
        p.capital, L, x, p.band, p.lag_min, p.resize_down, p.resize_up, int(p.max_days * 1440),
        p.valve, em_ltv, em_to_ltv, em_lev, em_to_lev, p.slip, p.valve_impact_bps / 1e4, p.k_dn, p.k_up,
        min(v["max_ltv"], 0.999), lt, v["mode"], v["bonus"], v["close_factor"], p.hl_mmr, p.hl_liq_loss,
        p.swap_bps, p.perp_bps, p.gas_to_hl, p.gas_to_comp, p.gas_trade, p.min_transfer,
        p.reinvest, 1440)
    keys = ["equity_end", "funding", "staking", "borrow", "costs", "liq_loss", "liq_lending", "liq_hl",
            "transfers", "resizes", "valve_lending", "valve_hl", "max_ltv_seen", "max_hl_lev_seen",
            "ruined", "withdrawn"]
    s = dict(zip(keys, st))
    idx = df.index[rec[:, 0].astype(int)]
    hist = pd.DataFrame(rec[:, 1:], index=idx, columns=["wealth", "ltv", "hl_lev", "costs", "withdrawn", "funding",
                                                       "staking", "borrow", "liq_loss", "q_wsteth_eth", "debt",
                                                       "hl_margin", "short_eth", "eth", "p_ref"])
    hist = hist[~hist.index.duplicated(keep="last")]
    yrs = (df.index[-1] - df.index[0]).total_seconds() / (365 * 86400)
    w = hist.wealth
    lw = s["max_ltv_seen"]; lv = s["max_hl_lev_seen"]
    out = dict(
        label=p.label, venue=p.venue, ltv=L, hl_lev=x, total_lev=1 / ((1 - L) + 1 / x), band=p.band,
        valve=p.valve, reinvest=p.reinvest, k_dn=p.k_dn, k_up=p.k_up, lag_min=p.lag_min,
        cagr=(s["equity_end"] / p.capital) ** (1 / yrs) - 1 if s["equity_end"] > 0 else -1.0,
        max_dd=(w / w.cummax() - 1).min(),
        liq_lending=int(s["liq_lending"]), liq_hl=int(s["liq_hl"]), ruined=bool(s["ruined"]),
        valve_per_year=(s["valve_lending"] + s["valve_hl"]) / yrs,
        transfers_per_year=s["transfers"] / yrs,
        max_ltv_seen=lw, max_hl_lev_seen=min(lv, 999.0),
        cushion_lending=lt / lw - 1 if lw > 0 else 1.0,
        cushion_hl=(1 / lv - p.hl_mmr) / (1 + p.hl_mmr) if lv < 1 / p.hl_mmr else 0.0,
        years=yrs,
    )
    for k in ("funding", "staking", "borrow", "costs", "liq_loss"):
        out[f"{k}_apr"] = s[k] / p.capital / yrs
    # what is left: valve slippage, buying high / selling low inside crashes, residual delta
    out["slippage_other_apr"] = ((s["equity_end"] - p.capital) / p.capital / yrs
                                 - sum(out[f"{k}_apr"] for k in ("funding", "staking", "borrow", "costs", "liq_loss")))
    trades = pd.DataFrame({"time": df.index[ev_t], "kind": pd.Series(ev_k).map(EVENT_NAMES).to_numpy(),
                           "usd": ev_v[:, 0], "eth_price": ev_v[:, 1], "ltv_after": ev_v[:, 2],
                           "hl_lev_after": ev_v[:, 3]})
    return dict(metrics=out, hist=hist, params=p, trades=trades)
