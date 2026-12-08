"""Which lender, how much leverage, is 25%/yr doable, reinvest or take profit? (v2 minute engine)

    python src/fetch_data.py --minute          # once: 1-minute ETH prices
    python src/fetch_data.py --aave            # Aave v3 USDC borrow rates (archive RPC)
    python src/fetch_data.py --morpho          # Morpho Blue wstETH/USDC + HyperLend (APIs)
    python src/run_venues.py                   # writes results/venues/*
"""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from backtest_venues import DATA, VENUES, VParams, load, run  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "results" / "venues"
OUT.mkdir(parents=True, exist_ok=True)

SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
INK, INK2, GRID, AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 10, "axes.edgecolor": AXIS, "axes.labelcolor": INK2,
    "xtick.color": INK2, "ytick.color": INK2, "axes.grid": True, "grid.color": GRID,
    "grid.linewidth": 0.6, "axes.spines.top": False, "axes.spines.right": False,
    "legend.frameon": False, "savefig.dpi": 160, "lines.linewidth": 2,
    "axes.titlecolor": INK, "axes.titlesize": 12, "axes.titleweight": "bold",
})

MAIN = ["compound_arb", "compound_eth", "aave_arb", "aave_eth", "morpho_eth"]
SHORT = ["morpho_base", "morpho_arb", "hyperlend"]
NAMES = {"compound_arb": "Compound Arbitrum", "compound_eth": "Compound Ethereum", "aave_arb": "Aave Arbitrum",
         "aave_eth": "Aave Ethereum", "morpho_eth": "Morpho Ethereum", "morpho_base": "Morpho Base",
         "morpho_arb": "Morpho Arbitrum", "hyperlend": "HyperLend (UETH)", "fluid_eth": "Fluid Ethereum"}
START_2024 = "2024-01-05"          # first day Morpho Ethereum wstETH/USDC has a rate history
LTVS = [0.50, 0.55, 0.60, 0.65, 0.70, 0.75, 0.78, 0.80, 0.82]
XS = [3.0, 5.0, 8.0, 10.0]
TARGET = 0.25


def P(venue: str, L: float, x: float, **kw) -> VParams:
    """Defaults found best on Compound Arbitrum: valve fires 65% of the way to liquidation and
    unwinds the loop back to the target LTV (one tx, no transfer)."""
    base = dict(venue=venue, ltv=L, hl_lev=x, em_frac=0.65, em_to_ltv=L)
    base.update(kw)
    return VParams(**base)


def last12(hist: pd.DataFrame) -> float:
    w = hist.wealth
    t0 = w.index[-1] - pd.Timedelta(days=365)
    return w.iloc[-1] / w.loc[:t0].iloc[-1] - 1 if (w.index[0] <= t0) else np.nan


def yearly(hist: pd.DataFrame) -> pd.Series:
    w = hist.wealth
    ye = w.groupby(w.index.year).last()
    first = w.iloc[0]
    prev = pd.concat([pd.Series([first], index=[ye.index[0] - 1]), ye]).shift(1).dropna()
    return ye / prev.reindex(ye.index) - 1


def go(df: pd.DataFrame, p: VParams, stress: bool = True) -> dict:
    r = run(df, p)
    m = dict(r["metrics"])
    m["ret_last12m"] = last12(r["hist"])
    if stress:   # same config, oracle twice as wick-sensitive: liquidation-free here too?
        s = run(df, replace(p, k_dn=0.5, k_up=1.0))["metrics"]
        m["stress_liqs"] = s["liq_lending"] + s["liq_hl"]
        m["stress_cagr"] = s["cagr"]
    m["robust"] = (m["liq_lending"] + m["liq_hl"] == 0 and min(m["cushion_lending"], m["cushion_hl"]) >= 0.03
                   and m.get("stress_liqs", 0) == 0)
    m["_hist"] = r["hist"]
    return m


PCT = {"cagr", "max_dd", "ret_last12m", "funding_apr", "staking_apr", "borrow_apr", "costs_apr", "liq_loss_apr",
       "slippage_other_apr", "cushion_lending", "cushion_hl", "stress_cagr", "cagr_or_equiv", "y2023", "y2024",
       "y2025", "y2026", "fund", "stake", "borrow"}


def md(d: pd.DataFrame) -> str:
    d = d.copy()
    for c in d.columns:
        if c in PCT:
            d[c] = d[c].map(lambda v: "" if pd.isna(v) else f"{v * 100:.1f}%")
        elif d[c].dtype.kind == "f":
            d[c] = d[c].map(lambda v: "" if pd.isna(v) else f"{v:.2f}")
    return d.to_markdown(index=False)


def strip(rows):
    return pd.DataFrame([{k: v for k, v in r.items() if not k.startswith("_")} for r in rows])


COLS = ["venue", "ltv", "hl_lev", "total_lev", "cagr", "ret_last12m", "max_dd", "liq_lending", "liq_hl",
        "valve_per_year", "cushion_lending", "cushion_hl", "stress_liqs", "borrow_apr", "costs_apr",
        "liq_loss_apr"]


def main():
    lines = ["# Lending venues, the unwind valve, 25%/yr and reinvesting (1-minute engine v2)\n"]

    # ---------------------------------------------------------------- 1. grid per venue since 2024
    grid = []
    dfs = {}
    for v in MAIN:
        dfs[v] = load(v, START_2024)
        for L in [l for l in LTVS if l <= VENUES[v]["max_ltv"] - 0.04 + 1e-9]:
            for x in XS:
                grid.append(go(dfs[v], P(v, L, x)))
        print("grid", v, "done")
    g = strip(grid)
    g.to_csv(OUT / "grid_since2024.csv", index=False)
    span = f"{dfs['morpho_eth'].index[0]:%Y-%m-%d} .. {dfs['morpho_eth'].index[-1]:%Y-%m-%d}"

    best = (g[g.robust].sort_values("cagr", ascending=False).groupby("venue").head(1)
            .set_index("venue").reindex(MAIN).reset_index())
    two_x = g[(g.ltv == 0.70) & (g.hl_lev == 5.0)].set_index("venue").reindex(MAIN).reset_index()
    lines += [f"## 1. Same window for every venue ({span}), valve on, reinvest\n",
              "Robust = no liquidation, both cushions >= 3%, and still no liquidation when the oracle is "
              "assumed twice as wick-sensitive (k_dn 0.5, k_up 1.0).\n",
              "### Best robust configuration per venue\n", md(best[COLS]), "\n",
              "### All venues at the same 2x (LTV 70%, HL 5x)\n", md(two_x[COLS]), "\n"]

    # ---------------------------------------------------------------- 2. full window where history allows
    full_rows = []
    for v in ["compound_arb", "compound_eth", "aave_arb", "aave_eth"]:
        dff = load(v, "2023-08-17")
        b = best.set_index("venue").loc[v]
        for L, x in [(0.70, 5.0), (b.ltv, b.hl_lev)]:
            full_rows.append(go(dff, P(v, L, x)))
    f = strip(full_rows).drop_duplicates(["venue", "ltv", "hl_lev"])
    lines += ["## 2. Longer window (2023-08-17 .. now) for venues with history\n", md(f[COLS]), "\n"]

    # ---------------------------------------------------------------- 3. last 12 months, every venue
    l12 = []
    end = dfs["compound_arb"].index[-1]
    s12 = (end - pd.Timedelta(days=365)).strftime("%Y-%m-%d")
    mb = best.set_index("venue").loc["morpho_eth"]
    cfg12 = {v: [(0.70, 5.0), (best.set_index("venue").loc[v].ltv, best.set_index("venue").loc[v].hl_lev)]
             for v in MAIN}
    cfg12.update({"morpho_base": [(0.70, 5.0), (mb.ltv, mb.hl_lev)],
                  "morpho_arb": [(0.70, 5.0), (mb.ltv, mb.hl_lev)],
                  "hyperlend": [(0.55, 5.0), (0.60, 8.0)]})
    for v, cfgs in cfg12.items():
        d12 = load(v, s12)
        for L, x in cfgs:
            l12.append(go(d12, P(v, L, x), stress=False))
    t12 = strip(l12).drop_duplicates(["venue", "ltv", "hl_lev"])
    t12.to_csv(OUT / "last12m_all_venues.csv", index=False)
    lines += [f"## 3. Last 12 months ({s12} .. {end:%Y-%m-%d}), every venue incl. short histories\n",
              md(t12[["venue", "ltv", "hl_lev", "total_lev", "cagr", "max_dd", "liq_lending", "liq_hl",
                      "funding_apr", "staking_apr", "borrow_apr", "costs_apr"]]), "\n"]

    # ---------------------------------------------------------------- 4. liquidation mechanics, valve OFF
    # Every venue sits the same distance (9 LTV points) below its own liquidation threshold, HL 8x,
    # same Compound-Ethereum rates: what differs is only how much a liquidation takes.
    mech = []
    dm = load("compound_eth", "2023-08-17")
    for v in ["compound_arb", "compound_eth", "aave_arb", "aave_eth", "morpho_eth", "fluid_eth"]:
        L = round(VENUES[v]["lt"] - 0.09, 2)
        for k in (0.25, 1.0):
            p = P(v, L, 8.0, valve=False, k_dn=k, k_up=min(1.0, 2 * k))
            m = go(dm, p, stress=False)
            m["oracle"] = "calibrated" if k == 0.25 else "raw Binance wicks"
            m["rule"] = {0: "absorb all", 1: "partial 50%", 2: "full, LIF", 3: "back to LT"}[VENUES[v]["mode"]]
            nl = m["liq_lending"]
            m["loss_per_liq_pct_capital"] = (-m["liq_loss_apr"] * m["years"] / nl * 100) if nl else 0.0
            mech.append(m)
    mt = strip(mech)
    mt.to_csv(OUT / "liquidation_mechanics_valve_off.csv", index=False)
    lines += ["## 4. Valve OFF: what a liquidation costs on each venue\n",
              "Each venue 9 LTV points below its own liquidation threshold, HL 8x, same Compound-Ethereum "
              "rates for all, 2023-08-17 .. now.\n",
              md(mt[["venue", "rule", "ltv", "total_lev", "oracle", "cagr", "max_dd", "liq_lending", "liq_hl",
                     "liq_loss_apr", "loss_per_liq_pct_capital"]]), "\n"]

    # ---------------------------------------------------------------- 5. reinvest vs take profit
    rv = []
    curves = {}
    for v, start in [("compound_arb", "2023-08-17"), ("morpho_eth", START_2024)]:
        b = best.set_index("venue").loc[v]
        d = load(v, start)
        for L, x in [(0.70, 5.0), (b.ltv, b.hl_lev)]:
            for reinv in (True, False):
                r = run(d, P(v, L, x, reinvest=reinv))
                m = r["metrics"]
                m["cagr_or_equiv"] = m["cagr"]
                m["profit_x_capital"] = (r["hist"].wealth.iloc[-1] / 100_000) - 1
                m["withdrawn_usd"] = r["hist"].withdrawn.iloc[-1]
                rv.append(m)
                curves[(v, L, x, reinv)] = r["hist"]
    rvt = pd.DataFrame(rv).drop_duplicates(["venue", "ltv", "hl_lev", "reinvest"])
    rvt.to_csv(OUT / "reinvest_vs_takeprofit.csv", index=False)
    lines += ["## 5. Reinvest vs take profit (profit above $100k withdrawn every 30 days)\n",
              md(rvt[["venue", "ltv", "hl_lev", "total_lev", "reinvest", "cagr_or_equiv", "profit_x_capital",
                      "withdrawn_usd", "max_dd"]]), "\n"]

    # ---------------------------------------------------------------- 6. is 25% doable? by year + leverage needed
    yr_rows = []
    for v, start in [("compound_arb", "2023-08-17"), ("compound_eth", "2023-08-17"), ("aave_eth", "2023-08-17"),
                     ("morpho_eth", START_2024)]:
        b = best.set_index("venue").loc[v]
        d = load(v, start)
        for L, x in [(0.70, 5.0), (b.ltv, b.hl_lev)]:
            r = run(d, P(v, L, x))
            y = yearly(r["hist"])
            row = {"venue": v, "ltv": L, "hl_lev": x, "total_lev": 1 / ((1 - L) + 1 / x)}
            for yy, val in y.items():
                row[f"y{yy}"] = val
            row["ret_last12m"] = last12(r["hist"])
            yr_rows.append(row)
    yt = pd.DataFrame(yr_rows).drop_duplicates(["venue", "ltv", "hl_lev"])
    yt.to_csv(OUT / "yearly_returns.csv", index=False)

    fu = pd.read_csv(DATA / "hl_eth_funding_hourly.csv", index_col=0, parse_dates=True).funding
    li = pd.read_csv(DATA / "lido_steth_apy_daily.csv", index_col=0, parse_dates=True).steth_apy_pct / 100
    need = []
    for lab, a, b_ in [("since 2024", START_2024, None), ("last 12m", s12, None)]:
        fa = fu.loc[a:].mean() * 24 * 365
        sa = li.loc[a:].mean()
        for v in MAIN:
            br = pd.read_csv(DATA / VENUES[v]["rates"], index_col=0, parse_dates=True).borrow_apr.loc[a:].mean()
            b = best.set_index("venue").loc[v]
            # cost drag per unit of notional from the best robust config's own run (since 2024)
            lam_b = b.total_lev
            drag = -(b.costs_apr + b.slippage_other_apr + b.liq_loss_apr) / lam_b
            L = b.ltv
            spread = fa + sa - L * br - drag            # per unit of notional (equity return / lambda)
            need.append({"window": lab, "venue": v, "fund": fa, "stake": sa, "borrow": br, "ltv": L,
                         "return_per_1x": spread,
                         "lev_for_25": TARGET / spread if spread > 0 else np.nan,
                         "max_lev_at_this_ltv_x10": 1 / ((1 - L) + 0.1)})
    nt = pd.DataFrame(need)
    nt.to_csv(OUT / "leverage_needed_for_25pct.csv", index=False)
    lines += ["## 6. Is 25%/yr doable?\n", "### Calendar-year returns (reinvest, valve on)\n", md(yt), "\n",
              "### Total leverage needed for 25% at each window's average rates\n",
              "return_per_1x = funding + staking - LTV x borrow - (costs+slippage+liq)/leverage of the best "
              "config. lev_for_25 = 0.25 / return_per_1x (total notional / equity).\n",
              md(nt.assign(return_per_1x=nt.return_per_1x.map(lambda v: f"{v * 100:.2f}%"),
                           lev_for_25=nt.lev_for_25.map(lambda v: f"{v:.1f}x"))), "\n"]
    (OUT / "summary_venues.md").write_text("\n".join(lines))

    charts(g, best, mt, curves, yt, span)
    print((OUT / "summary_venues.md").read_text())


def charts(g, best, mt, curves, yt, span):
    # --- frontier: best robust CAGR per leverage bucket, per venue
    fig, ax = plt.subplots(figsize=(8.6, 4.8))
    bins = np.arange(1.25, 4.01, 0.25)
    for i, v in enumerate(MAIN):
        d = g[(g.venue == v) & g.robust].copy()
        d["b"] = pd.cut(d.total_lev, bins, labels=bins[:-1] + 0.125)
        e = d.groupby("b", observed=True).cagr.max()
        xs = e.index.astype(float)
        ax.plot(xs, e.values * 100, color=SERIES[i], marker="o", ms=4)
        ax.annotate(NAMES[v], (xs[-1], e.values[-1] * 100), xytext=(6, 0), textcoords="offset points",
                    color=SERIES[i], va="center", fontsize=9)
    ax.axhline(TARGET * 100, color=INK2, lw=1, ls="--")
    ax.text(bins[0], TARGET * 100 + 0.6, "25%/yr", color=INK2, fontsize=9)
    ax.set_xlabel("Total leverage (ETH notional / equity)")
    ax.set_ylabel("CAGR, %")
    ax.set_xlim(1.3, 4.3)
    ax.set_title(f"Best liquidation-free CAGR by leverage and lender ({span})", loc="left")
    fig.tight_layout()
    fig.savefig(OUT / "venue_frontier.png")
    plt.close(fig)

    # --- liquidation mechanics, valve off: liquidation losses per venue, two oracle assumptions
    fig, ax = plt.subplots(figsize=(8.6, 4.0))
    venues = list(dict.fromkeys(mt.venue))
    piv = mt.pivot(index="venue", columns="oracle", values="liq_loss_apr").reindex(venues) * -100
    piv = piv.sort_values("raw Binance wicks")
    ys = np.arange(len(piv))
    for i, (col, lab) in enumerate([("calibrated", "Calibrated oracle (base case)"),
                                    ("raw Binance wicks", "Raw Binance wicks (stress)")]):
        yy = ys + (0.2 if i == 0 else -0.2)
        ax.barh(yy, piv[col], 0.38, color=SERIES[i], label=lab)
        for y_, v_ in zip(yy, piv[col]):
            ax.text(v_ + 0.2, y_, f"{v_:.1f}", va="center", fontsize=8.5, color=INK)
    rules = mt.drop_duplicates("venue").set_index("venue")
    ax.set_yticks(ys, [f"{NAMES[v]}  ({rules.loc[v, 'rule']}, LTV {rules.loc[v, 'ltv']:.0%})" for v in piv.index])
    ax.set_xlabel("Liquidation losses, % of capital per year")
    ax.grid(axis="y", visible=False)
    ax.legend(loc="lower right", fontsize=8.5)
    ax.set_title("Valve off, 9 LTV points below each venue's threshold, HL 8x", loc="left")
    fig.tight_layout()
    fig.savefig(OUT / "liquidation_cost_valve_off.png")
    plt.close(fig)

    # --- reinvest vs take profit (Compound Arbitrum best config)
    b = best.set_index("venue").loc["compound_arb"]
    fig, ax = plt.subplots(figsize=(8.6, 4.4))
    for i, (reinv, lab) in enumerate([(True, "Reinvest"), (False, "Take profit monthly (cash kept aside)")]):
        h = curves[("compound_arb", b.ltv, b.hl_lev, reinv)]
        ax.plot(h.index, h.wealth / 1000, color=SERIES[i], label=lab)
        ax.annotate(f"${h.wealth.iloc[-1] / 1000:.0f}k", (h.index[-1], h.wealth.iloc[-1] / 1000),
                    xytext=(5, 0), textcoords="offset points", color=SERIES[i], va="center", fontsize=9)
    ax.set_ylabel("Wealth, $k (start $100k)")
    ax.legend(loc="upper left")
    ax.set_title(f"Compound Arbitrum, LTV {b.ltv:.0%} / HL {b.hl_lev:.0f}x: reinvest vs take profit", loc="left")
    fig.tight_layout()
    fig.savefig(OUT / "reinvest_vs_takeprofit.png")
    plt.close(fig)

    # --- calendar-year returns vs 25%
    sel = yt[yt.venue.isin(["compound_arb", "morpho_eth"])].copy()
    ycols = [c for c in ["y2023", "y2024", "y2025", "y2026", "ret_last12m"] if c in sel.columns]
    labels = {"y2023": "2023 (from Aug)", "y2024": "2024", "y2025": "2025", "y2026": "2026 YTD",
              "ret_last12m": "Last 12m"}
    fig, ax = plt.subplots(figsize=(9.2, 4.4))
    n = len(sel)
    w = 0.8 / n
    for i, (_, r) in enumerate(sel.iterrows()):
        vals = [r[c] * 100 if pd.notna(r[c]) else np.nan for c in ycols]
        xs = np.arange(len(ycols)) + (i - (n - 1) / 2) * w
        ax.bar(xs, vals, w * 0.92, color=SERIES[i],
               label=f"{NAMES[r.venue]} {r.ltv:.0%}/{r.hl_lev:.0f}x ({r.total_lev:.2f}x)")
    ax.axhline(TARGET * 100, color=INK2, lw=1, ls="--")
    ax.text(-0.45, TARGET * 100 + 1, "25%", color=INK2, fontsize=9)
    ax.set_xticks(np.arange(len(ycols)), [labels[c] for c in ycols])
    ax.set_ylabel("Return, %")
    ax.grid(axis="x", visible=False)
    ax.legend(loc="upper right", fontsize=8.5)
    ax.set_title("Calendar-year returns vs the 25% target (reinvest, valve on)", loc="left")
    fig.tight_layout()
    fig.savefig(OUT / "yearly_vs_25pct.png")
    plt.close(fig)


if __name__ == "__main__":
    main()
