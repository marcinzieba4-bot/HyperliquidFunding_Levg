"""How far can leverage go with ~10-minute transfers and continuous rebalancing?

    python src/fetch_data.py --minute     # once, downloads 1-minute ETH prices
    python src/run_minute.py              # writes results/minute/*
"""
from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap  # noqa: E402

from backtest_minute import MParams, load_minute, run  # noqa: E402

OUT = Path(__file__).resolve().parent.parent / "results" / "minute"
OUT.mkdir(parents=True, exist_ok=True)

SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600"]
INK, INK2, GRID, AXIS = "#191919", "#666666", "#e7e7e7", "#c2c2c2"
plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 10, "axes.edgecolor": AXIS, "axes.labelcolor": INK2,
    "xtick.color": INK2, "ytick.color": INK2, "axes.grid": True, "grid.color": GRID,
    "grid.linewidth": 0.6, "axes.spines.top": False, "axes.spines.right": False,
    "legend.frameon": False, "savefig.dpi": 160, "lines.linewidth": 2,
    "axes.titlecolor": INK, "axes.titlesize": 12, "axes.titleweight": "bold",
})

LIQ_CF, MMR = 0.85, 0.02


def cushions(m: dict) -> tuple[float, float]:
    """Extra ETH move that would still have been needed for liquidation at the worst minute."""
    c_comp = LIQ_CF / m["max_ltv_seen"] - 1 if m["max_ltv_seen"] > 0 else 1.0
    lw = m["max_hl_lev_seen"]
    c_hl = (1 / lw - MMR) / (1 + MMR) if lw < 1 / MMR else 0.0
    return c_comp, c_hl


def row(m: dict) -> dict:
    cc, ch = cushions(m)
    return {**m, "cushion_comp": cc, "cushion_hl": ch,
            "robust": (m["liq_compound"] + m["liq_hl"] == 0) and min(cc, ch) >= 0.05}


PCT = ["cagr", "max_dd", "funding_apr", "staking_apr", "borrow_apr", "costs_apr", "liq_loss_apr",
       "cushion_comp", "cushion_hl", "cagr_last12m"]


def md(df: pd.DataFrame) -> str:
    d = df.copy()
    for c in d.columns:
        if c in PCT:
            d[c] = (d[c] * 100).map(lambda v: f"{v:.1f}%")
        elif c in ("total_lev", "max_ltv_seen", "max_hl_lev_seen"):
            d[c] = d[c].map(lambda v: f"{v:.2f}")
        elif c.endswith("per_year"):
            d[c] = d[c].map(lambda v: f"{v:.0f}")
    return d.to_markdown(index=False)


def main():
    df = load_minute("arbitrum")
    last = df.loc[df.index[-1] - pd.Timedelta(days=365):]
    rep = [f"Window {df.index[0].date()} .. {df.index[-1].date()} (1-minute bars), Arbitrum Compound, $100k."]

    # ---------------------------------------------------------------- grid
    rows = []
    for em in (False, True):
        for L in (0.6, 0.65, 0.7, 0.72, 0.75, 0.78):
            for x in (3, 4, 5, 6, 7, 8, 10):
                for band in (0.01, 0.02, 0.03):
                    p = MParams(ltv=L, hl_lev=x, band=band, emergency=em, lag_min=10)
                    rows.append(row(run(df, p)["metrics"]))
    g = pd.DataFrame(rows)
    g.to_csv(OUT / "grid_10min.csv", index=False)

    # best band per (L, x, emergency): highest CAGR among liquidation-free runs, else highest CAGR
    def pick(d):
        ok = d[(d.liq_compound + d.liq_hl) == 0]
        return (ok if len(ok) else d).sort_values("cagr").iloc[-1]
    best = g.groupby(["emergency", "ltv", "hl_lev"], as_index=False).apply(pick, include_groups=False)
    best = best.reset_index(drop=True) if "emergency" in best.columns else best.reset_index()
    best.to_csv(OUT / "best_band_per_cell.csv", index=False)

    cols = ["emergency", "ltv", "hl_lev", "total_lev", "band", "cagr", "max_dd", "liq_compound", "liq_hl",
            "max_ltv_seen", "max_hl_lev_seen", "cushion_comp", "cushion_hl", "robust"]
    frontier = (best[(best.liq_compound + best.liq_hl) == 0]
                .sort_values(["emergency", "total_lev"]))
    rep.append("## All liquidation-free settings (10-min transfers, best band of 1/2/3%)\n\n" + md(frontier[cols]))

    # --------------------------------------------------- named configs, last 12m, lag sensitivity
    named = {
        "Base (60% / 3x)": MParams(ltv=0.60, hl_lev=3),
        "1.7x (65% / 4x)": MParams(ltv=0.65, hl_lev=4),
        "2.0x (70% / 5x)": MParams(ltv=0.70, hl_lev=5),
        "2.0x (70% / 5x) + valve": MParams(ltv=0.70, hl_lev=5, emergency=True),
        "2.3x (72% / 6x) + valve": MParams(ltv=0.72, hl_lev=6, emergency=True),
        "2.7x (75% / 8x) + valve": MParams(ltv=0.75, hl_lev=8, emergency=True),
    }
    nrows, curves = [], {}
    for k, p in named.items():
        r = run(df, replace(p, label=k))
        curves[k] = r["hist"].equity
        m = row(r["metrics"])
        m["cagr_last12m"] = run(last, p)["metrics"]["cagr"]
        nrows.append(m)
    nd = pd.DataFrame(nrows)
    nd.to_csv(OUT / "named_configs.csv", index=False)
    rep.append("## Named settings (band 2%, 10-min transfers)\n\n" + md(nd[[
        "label", "total_lev", "cagr", "cagr_last12m", "max_dd", "liq_compound", "liq_hl", "max_ltv_seen",
        "max_hl_lev_seen", "cushion_comp", "cushion_hl", "transfers_per_year", "funding_apr",
        "staking_apr", "borrow_apr", "costs_apr", "liq_loss_apr"]]))

    lrows = []
    for k in ("Base (60% / 3x)", "2.0x (70% / 5x)", "2.0x (70% / 5x) + valve", "2.3x (72% / 6x) + valve"):
        for lag in (1, 5, 10, 30, 60, 240):
            m = row(run(df, replace(named[k], lag_min=lag, label=k))["metrics"])
            lrows.append(m)
    ld = pd.DataFrame(lrows)
    ld.to_csv(OUT / "lag_sensitivity.csv", index=False)
    rep.append("## Transfer-time sensitivity (band 2%)\n\n" + md(ld[[
        "label", "lag_min", "cagr", "max_dd", "liq_compound", "liq_hl", "max_ltv_seen", "max_hl_lev_seen"]]))

    crows = []
    for k in ("Base (60% / 3x)", "2.0x (70% / 5x)"):
        for cap in (25_000, 100_000, 1_000_000):
            m = row(run(df, replace(named[k], capital=cap, label=f"{k} ${cap:,.0f}"))["metrics"])
            crows.append(m)
    rep.append("## Capital size (each transfer costs ~$0.3 to HL / ~$1.3 back incl. HL $1 fee)\n\n"
               + md(pd.DataFrame(crows)[["label", "cagr", "costs_apr", "transfers_per_year"]]))

    (OUT / "summary_minute.md").write_text("# 10-minute transfer backtest (auto-generated)\n\n" + "\n\n".join(rep) + "\n")
    print("\n\n".join(rep))

    # ---------------------------------------------------------------- charts
    for em, name in ((False, "heatmap_10min_transfer_only.png"), (True, "heatmap_10min_with_valve.png")):
        b = best[best.emergency == em]
        piv = b.pivot(index="ltv", columns="hl_lev", values="cagr") * 100
        liq = b.pivot(index="ltv", columns="hl_lev", values="liq_compound") + b.pivot(index="ltv", columns="hl_lev", values="liq_hl")
        rob = b.pivot(index="ltv", columns="hl_lev", values="robust")
        tl = b.pivot(index="ltv", columns="hl_lev", values="total_lev")
        fig, ax = plt.subplots(figsize=(8.6, 5.8))
        cmap = LinearSegmentedColormap.from_list("blue", ["#cce3fd", "#84b9f3", "#338ced", "#1b64be", "#0e3d7e"])
        vals = piv.clip(lower=0).to_numpy()
        im = ax.imshow(vals, cmap=cmap, aspect="auto", origin="lower", vmin=0, vmax=35)
        ax.set_xticks(range(len(piv.columns)), [f"{c:g}x" for c in piv.columns])
        ax.set_yticks(range(len(piv.index)), [f"{r:.0%}" for r in piv.index])
        ax.set_xlabel("Hyperliquid leverage")
        ax.set_ylabel("Compound target LTV")
        ax.grid(False)
        for i in range(vals.shape[0]):
            for j in range(vals.shape[1]):
                v, nl, ok, t = piv.iloc[i, j], liq.iloc[i, j], rob.iloc[i, j], tl.iloc[i, j]
                tag = f"{int(nl)} liq" if nl else ("ok" if ok else "thin")
                ax.text(j, i, f"{v:.1f}%\n{t:.1f}x · {tag}", ha="center", va="center", fontsize=7.5,
                        color="#ffffff" if vals[i, j] > 20 else INK)
        ttl = "with instant de-leverage valve" if em else "transfers only"
        ax.set_title(f"CAGR, 10-min transfers, {ttl}", loc="left")
        fig.text(0.01, 0.01, "cell: CAGR / total leverage (notional ÷ capital) / ok = no liquidation and ≥5% cushion left "
                 "at the worst minute, thin = survived with <5%", color=INK2, fontsize=7)
        cb = fig.colorbar(im, ax=ax, fraction=0.04); cb.set_label("CAGR % (floored at 0)", color=INK2)
        fig.tight_layout(rect=(0, 0.03, 1, 1)); fig.savefig(OUT / name); plt.close(fig)

    fig, ax = plt.subplots(figsize=(10, 5.2))
    keys = ["Base (60% / 3x)", "2.0x (70% / 5x)", "2.3x (72% / 6x) + valve", "2.7x (75% / 8x) + valve"]
    ends = []
    for c, k in zip(SERIES, keys):
        e = curves[k] / 1000
        ax.plot(e.index, e, color=c, label=k)
        ends.append([e.iloc[-1], e.index[-1]])
    ends.sort(key=lambda z: z[0])
    ypos = [ends[0][0]]
    for v, _ in ends[1:]:
        ypos.append(max(v, ypos[-1] + 5))
    for (v, tx), y in zip(ends, ypos):
        ax.annotate(f"\\${v:.0f}k", (tx, y), xytext=(6, 0), textcoords="offset points", va="center", color=INK, fontsize=9)
    ax.set_ylabel("equity, \\$k (start \\$100k)")
    ax.set_title("10-minute transfers, rebalance every 2% ETH move: equity by leverage", loc="left")
    ax.legend(loc="upper left")
    ax.margins(x=0.06)
    fig.tight_layout(); fig.savefig(OUT / "equity_10min.png"); plt.close(fig)


if __name__ == "__main__":
    main()
