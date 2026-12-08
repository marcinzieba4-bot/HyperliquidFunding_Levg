"""Run every scenario of the study and write tables + charts to ../results/.

    python src/run_backtests.py
"""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from backtest import Params, load_boros, load_market, metrics, run, yearly  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "results"
OUT.mkdir(exist_ok=True)

# chart styling (reference palette, light mode)
SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600"]
INK, INK2, GRID, AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 10, "axes.edgecolor": AXIS, "axes.labelcolor": INK2,
    "xtick.color": INK2, "ytick.color": INK2, "axes.grid": True, "grid.color": GRID,
    "grid.linewidth": 0.6, "axes.spines.top": False, "axes.spines.right": False,
    "legend.frameon": False, "figure.dpi": 100, "savefig.dpi": 160, "lines.linewidth": 2,
    "axes.titlecolor": INK, "axes.titlesize": 12, "axes.titleweight": "bold",
})

PCT_COLS = ["cagr", "vol", "max_dd", "funding_apr", "boros_apr", "staking_apr", "borrow_apr",
            "costs_apr", "liq_loss_apr"]


def fmt(df: pd.DataFrame) -> pd.DataFrame:
    d = df.copy()
    for c in d.columns:
        if c in PCT_COLS:
            d[c] = (d[c] * 100).map(lambda v: f"{v:.1f}%")
        elif c in ("sharpe", "max_ltv_seen", "max_hl_lev_seen", "gross_notional_x"):
            d[c] = d[c].map(lambda v: f"{v:.2f}")
    return d


def md(df: pd.DataFrame) -> str:
    return fmt(df).to_markdown(index=False)


def main():
    df = load_market("ethereum")
    df_arb = load_market("arbitrum")
    boros = load_boros()
    report = []

    # ------------------------------------------------------------------ 1. headline
    named = {
        "A  Unlevered hedge (no borrow)": Params(ltv=0.0, hl_lev=3),
        "B  Conservative loop": Params(ltv=0.5, hl_lev=2.5),
        "C  Base loop": Params(ltv=0.6, hl_lev=3),
        "D  Aggressive loop": Params(ltv=0.7, hl_lev=4),
        "E  Base + carry filter": Params(ltv=0.6, hl_lev=3, adaptive=True),
    }
    res = {k: run(df, replace(p, label=k)) for k, p in named.items()}
    head = pd.DataFrame([metrics(r) for r in res.values()])
    cols = ["label", "cagr", "vol", "max_dd", "sharpe", "rebalances", "liq_compound", "liq_hl",
            "max_ltv_seen", "max_hl_lev_seen", "funding_apr", "staking_apr", "borrow_apr",
            "costs_apr", "liq_loss_apr"]
    head[cols].to_csv(OUT / "headline.csv", index=False)
    report.append("## Headline (Ethereum Compound rates, 2023-05-12 .. 2026-12-08, $100k)\n\n" + md(head[cols]))

    # Arbitrum borrow rates (Arbitrum cUSDCv3 data starts 2023-08-17) vs Ethereum on the same window
    s = df_arb.index[0]
    cmp_rows = []
    for name, d, fc in (("Ethereum cUSDCv3, $15/rebalance", df.loc[s:], 15.0),
                        ("Arbitrum cUSDCv3, $15/rebalance", df_arb, 15.0),
                        ("Arbitrum cUSDCv3, $3/rebalance (L2 gas)", df_arb, 3.0)):
        m = metrics(run(d, Params(fixed_cost=fc, label=f"C  Base loop - {name}")))
        cmp_rows.append(m)
    cmp_df = pd.DataFrame(cmp_rows)[["label", "cagr", "max_dd", "borrow_apr", "funding_apr", "staking_apr", "costs_apr"]]
    report.append(f"## Borrow market: Ethereum vs Arbitrum ({s.date()} .. end)\n\n" + md(cmp_df))

    # ------------------------------------------------------------------ 2. yearly
    yr = {}
    for k in ("A  Unlevered hedge (no borrow)", "C  Base loop", "D  Aggressive loop", "E  Base + carry filter"):
        y = yearly(res[k])
        yr[k.split("  ")[1]] = y["return"]
    yr_df = pd.DataFrame(yr)
    yr_df.index.name = "year"
    spans = yearly(res["C  Base loop"])["years"]
    yr_df.insert(0, "years_covered", spans.round(2))
    yr_df.to_csv(OUT / "yearly.csv")
    yr_fmt = yr_df.copy()
    for c in yr_fmt.columns[1:]:
        yr_fmt[c] = (yr_fmt[c] * 100).map(lambda v: f"{v:.1f}%")
    report.append("## Calendar-year returns (not annualised; 2023 and 2026 are partial)\n\n"
                  + yr_fmt.reset_index().to_markdown(index=False))

    # last 12 months
    last = df.loc[df.index[-1] - pd.Timedelta(days=365):]
    l12 = pd.DataFrame([metrics(run(last, replace(p, label=k))) for k, p in named.items()])
    report.append("## Last 12 months only (current regime)\n\n" + md(l12[cols]))

    # ------------------------------------------------------------------ 3. grid
    rows = []
    for L in (0.0, 0.3, 0.4, 0.5, 0.6, 0.65, 0.7, 0.75):
        for x in (2, 2.5, 3, 4, 5):
            rows.append(metrics(run(df, Params(ltv=L, hl_lev=x, label=f"L{L}/x{x}"))))
    grid = pd.DataFrame(rows)
    grid.to_csv(OUT / "grid_ltv_x_hllev.csv", index=False)
    report.append("## Grid: target LTV x HL leverage (band 8%, 1h latency)\n\n"
                  + md(grid[["ltv", "hl_lev", "gross_notional_x", "cagr", "max_dd", "sharpe",
                             "liq_compound", "liq_hl", "max_ltv_seen", "max_hl_lev_seen"]]))

    # ------------------------------------------------------------------ 4. latency / band stress
    rows = []
    for name, base in (("Base", Params(ltv=0.6, hl_lev=3)), ("Aggressive", Params(ltv=0.7, hl_lev=4))):
        for band in (0.05, 0.08, 0.12):
            for lag in (0, 1, 4, 12, 24):
                m = metrics(run(df, replace(base, band=band, lag_h=lag, label=name)))
                rows.append(m)
    lat = pd.DataFrame(rows)
    lat.to_csv(OUT / "latency_band_stress.csv", index=False)
    report.append("## Stress: rebalance band x transfer latency\n\n"
                  + md(lat[["label", "band", "lag_h", "cagr", "max_dd", "rebalances", "liq_compound",
                            "liq_hl", "max_ltv_seen", "max_hl_lev_seen", "costs_apr"]]))

    # capital size (fixed costs)
    rows = [metrics(run(d, Params(capital=c, fixed_cost=fc, label=f"Base ${c:,.0f} - {nm}")))
            for nm, d, fc in (("Ethereum $15/rebalance", df.loc[df_arb.index[0]:], 15.0),
                              ("Arbitrum $3/rebalance", df_arb, 3.0))
            for c in (10_000, 50_000, 100_000, 1_000_000)]
    report.append(f"## Capital size (fixed gas/bridge costs), {df_arb.index[0].date()} .. end\n\n"
                  + md(pd.DataFrame(rows)[["label", "cagr", "costs_apr"]]))

    # ------------------------------------------------------------------ 5. Boros
    b0 = boros.time.min()
    win = df.loc[b0:]
    rows, bres = [], {}
    for nm, p in (("Base", Params(ltv=0.6, hl_lev=3)), ("Aggressive", Params(ltv=0.7, hl_lev=4))):
        for frac, rule in ((0.0, "always"), (0.5, "always"), (1.0, "always"), (1.0, "rich")):
            tag = "floating (no Boros)" if frac == 0 else (
                f"{int(frac*100)}% fixed every month" if rule == "always" else "100% fixed only when Boros > trailing-30d funding")
            r = run(win, replace(p, boros_frac=frac, boros_rule=rule, label=f"{nm} - {tag}"), boros)
            bres[(nm, frac, rule)] = r
            rows.append(metrics(r))
    bdf = pd.DataFrame(rows)
    bdf.to_csv(OUT / "boros_fixed_vs_floating.csv", index=False)
    report.append(f"## Fixing HL funding on Pendle Boros ({b0.date()} .. end)\n\n"
                  + md(bdf[["label", "cagr", "vol", "max_dd", "sharpe", "funding_apr", "boros_apr",
                            "staking_apr", "borrow_apr", "costs_apr"]]))

    # per-contract: locked fixed vs realised floating
    rolls = []
    t = b0
    while True:
        day = boros[boros.time == t.floor("D")]
        opts = day[(day.maturity - t).dt.days >= 20]
        if opts.empty:
            break
        o = opts.sort_values("maturity").iloc[0]
        end = min(o.maturity, df.index[-1])
        realised = df.funding.loc[t:end].mean() * 8760
        rolls.append(dict(entry=t.date(), maturity=o.maturity.date(), days=(end - t).days,
                          locked_fixed=o.mark_apr - 0.003, realised_floating=realised,
                          fixed_minus_floating=o.mark_apr - 0.003 - realised,
                          complete=o.maturity <= df.index[-1]))
        if o.maturity > df.index[-1]:
            break
        t = o.maturity
    rolls = pd.DataFrame(rolls)
    rolls.to_csv(OUT / "boros_rolls.csv", index=False)
    rf = rolls.copy()
    for c in ("locked_fixed", "realised_floating", "fixed_minus_floating"):
        rf[c] = (rf[c] * 100).map(lambda v: f"{v:.1f}%")
    report.append("## Boros roll-by-roll: fixed rate locked vs HL funding realised\n\n" + rf.to_markdown(index=False))

    (OUT / "summary.md").write_text("# Backtest output (auto-generated)\n\n" + "\n\n".join(report) + "\n")
    print("\n\n".join(report))

    # ================================================================== charts
    # 1. equity curves
    fig, ax = plt.subplots(figsize=(10, 5.2))
    keys = ["A  Unlevered hedge (no borrow)", "C  Base loop", "D  Aggressive loop", "E  Base + carry filter"]
    ends = []
    for c, k in zip(SERIES, keys):
        e = res[k]["hist"].equity / 1000
        ax.plot(e.index, e, color=c, label=k.split("  ")[1])
        ends.append([e.iloc[-1], e.index[-1]])
    ends.sort(key=lambda z: z[0])
    ypos = [ends[0][0]]
    for v, _ in ends[1:]:
        ypos.append(max(v, ypos[-1] + 3.5))  # keep end labels apart
    for (v, tx), y in zip(ends, ypos):
        ax.annotate(f"\\${v:.0f}k", (tx, y), xytext=(6, 0), textcoords="offset points",
                    va="center", color=INK, fontsize=9)
    ax.set_ylabel("equity, \\$k (start \\$100k)")
    ax.set_title("Delta-neutral ETH carry: equity, Hyperliquid short + Compound wstETH loop", loc="left")
    ax.legend(loc="upper left")
    ax.margins(x=0.06)
    fig.tight_layout(); fig.savefig(OUT / "equity_curves.png"); plt.close(fig)

    # 2. carry components (30d rolling APR)
    fig, ax = plt.subplots(figsize=(10, 4.6))
    roll = 24 * 30
    comp = {
        "HL funding (short receives)": (df.funding * 8760).rolling(roll).mean() * 100,
        "Compound USDC borrow APR": (df.borrow_apr).rolling(roll).mean() * 100,
        "wstETH staking APY": (df.stake_apy).rolling(roll).mean() * 100,
    }
    for c, (k, s) in zip(SERIES, comp.items()):
        ax.plot(s.index, s, color=c, label=k)
    ax.axhline(0, color=AXIS, lw=1)
    ax.set_ylabel("% per year, 30-day rolling")
    ax.set_title("Carry ingredients: what the short earns vs what the loop costs", loc="left")
    ax.legend(loc="upper right")
    fig.tight_layout(); fig.savefig(OUT / "carry_components.png"); plt.close(fig)

    # 3. grid heatmap (CAGR, liquidations marked)
    piv = grid.pivot(index="ltv", columns="hl_lev", values="cagr") * 100
    liq = grid.pivot(index="ltv", columns="hl_lev", values="liq_compound") + \
        grid.pivot(index="ltv", columns="hl_lev", values="liq_hl")
    near = (grid.pivot(index="ltv", columns="hl_lev", values="max_ltv_seen") > 0.80) | \
        (grid.pivot(index="ltv", columns="hl_lev", values="max_hl_lev_seen") > 15)
    fig, ax = plt.subplots(figsize=(7.5, 5.6))
    from matplotlib.colors import LinearSegmentedColormap
    cmap = LinearSegmentedColormap.from_list("blue", ["#cce3fd", "#84b9f3", "#338ced", "#1b64be", "#0e3d7e"])
    vals = piv.clip(lower=0).to_numpy()
    im = ax.imshow(vals, cmap=cmap, aspect="auto", origin="lower")
    ax.set_xticks(range(len(piv.columns)), [f"{c:g}x" for c in piv.columns])
    ax.set_yticks(range(len(piv.index)), [f"{r:.0%}" for r in piv.index])
    ax.set_xlabel("Hyperliquid leverage (short notional / HL equity)")
    ax.set_ylabel("Compound target LTV")
    ax.grid(False)
    for i in range(vals.shape[0]):
        for j in range(vals.shape[1]):
            v, nl = piv.iloc[i, j], liq.iloc[i, j]
            txt = f"{v:.1f}%" + (f"\n{int(nl)} liq" if nl else ("\nnear-miss" if near.iloc[i, j] else ""))
            ax.text(j, i, txt, ha="center", va="center", fontsize=8,
                    color="#ffffff" if vals[i, j] > np.nanmax(vals) * 0.55 else INK)
    ax.set_title("Annualised return by leverage (band 8%, 1h latency)", loc="left")
    fig.text(0.01, 0.01, "near-miss = Compound LTV > 80% or HL leverage > 15x at the worst hourly wick; liq = liquidations",
             color=INK2, fontsize=7.5)
    cb = fig.colorbar(im, ax=ax, fraction=0.04); cb.set_label("CAGR % (floored at 0)", color=INK2)
    fig.tight_layout(); fig.savefig(OUT / "grid_heatmap.png"); plt.close(fig)

    # 4. risk path of the base loop: LTV and HL leverage (two panels, one axis each)
    h = res["C  Base loop"]["hist"]
    fig, (a1, a2) = plt.subplots(2, 1, figsize=(10, 5.6), sharex=True)
    a1.plot(h.index, h.ltv * 100, color=SERIES[0])
    a1.axhline(86, color="#dc3c3d", lw=1, ls="--"); a1.text(h.index[0], 87, "Compound liquidation 86%", color=INK2, fontsize=8)
    a1.set_ylabel("Compound LTV %"); a1.set_ylim(40, 92)
    a1.set_title("Base loop: daily snapshot of both legs' risk", loc="left")
    a2.plot(h.index, h.hl_lev, color=SERIES[1])
    a2.set_ylabel("HL leverage x"); a2.set_ylim(0, 8)
    a2.text(h.index[0], 7.2, "HL liquidation ~ 25x+ equity loss (2% maint. margin)", color=INK2, fontsize=8)
    fig.tight_layout(); fig.savefig(OUT / "risk_path.png"); plt.close(fig)

    # 5. Boros fixed vs realised floating per contract
    fig, ax = plt.subplots(figsize=(10, 4.6))
    x = np.arange(len(rolls))
    w = 0.38
    ax.bar(x - w / 2 - 0.01, rolls.locked_fixed * 100, w, color=SERIES[0], label="Fixed APR locked on Boros (after 0.3pp spread)")
    ax.bar(x + w / 2 + 0.01, rolls.realised_floating * 100, w, color=SERIES[1], label="HL funding actually realised")
    ticks = [f"{d:%b %y}" + ("" if ok else "*") for d, ok in zip(pd.to_datetime(rolls.maturity), rolls.complete)]
    ax.set_xticks(x, ticks, rotation=0, fontsize=8)
    ax.axhline(0, color=AXIS, lw=1)
    ax.set_ylabel("% per year")
    ax.set_title("Boros HL-ETH: rate locked at entry vs floating funding over each contract (by maturity)", loc="left")
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.1), ncol=2)
    if not rolls.complete.iloc[-1]:
        fig.text(0.99, 0.01, f"* still running: {rolls.days.iloc[-1]} days so far", ha="right", color=INK2, fontsize=8)
    fig.tight_layout(); fig.savefig(OUT / "boros_fixed_vs_realised.png"); plt.close(fig)


if __name__ == "__main__":
    main()
