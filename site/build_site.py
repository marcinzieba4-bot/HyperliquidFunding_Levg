"""
Looped Basis: pages for zembihf.xyz (Strategies > Crypto, next to WeekendETH Straddle).

  python3 src/fetch_data.py && python3 src/fetch_data.py --minute    # refresh data first (see README)
  python3 src/run_venues.py                                          # venue / 25% / reinvest study (read here)
  python3 site/build_site.py                                         # model book + live HL/Compound/Boros -> results/site/
  python3 site/deploy_site.py --dry-run
  python3 site/deploy_site.py

Writes
  results/site/Strategies/LoopedBasis/index.html          full report (logic, rules, backtest, risk, venues, trades)
  results/site/Strategies/LoopedBasis/status/index.html   what is on now (position, triggers we wait on, YTD/QTD, trades)
  results/site/Strategies/LoopedBasis/trades.csv          every trade of the model book
  results/site/desk_card.json, desk_entry.json            numbers for the strategies card and the front-page desk card
  results/site/book.json                                  the model book behind both pages

Model book: $100,000 on 17 Aug 2023 (first day of Compound III Arbitrum rates), reinvesting. ETH short on Hyperliquid,
wstETH collateral / USDC debt on Compound III Arbitrum, LTV 75%, HL 8x (2.67x total), 1-minute engine
(src/backtest_venues.py) with the instant unwind valve.
"""
from __future__ import annotations

import datetime as dt
import html
import json
import os
import sys
import time
from dataclasses import replace

import numpy as np
import pandas as pd
import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "src"))
from backtest_venues import DATA, VENUES, VParams, load, run  # noqa: E402

CAP = 100_000.0
START = "2023-08-17"
VENUE, LTV, HLX, EMF = "compound_arb", 0.75, 8.0, 0.65
NAME, ID, BASE = "Looped Basis", "looped-basis", "/Strategies/LoopedBasis/"
SUB = "HL ETH short · wstETH/USDC loop · instant unwind"
OUT = os.path.join(ROOT, "results", "site")
VRES = os.path.join(ROOT, "results", "venues")
CSS = open(os.path.join(ROOT, "site", "site.css")).read()
M = "\u2212"
TARGET = 0.25
MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
VNAME = {"compound_arb": "Compound III Arbitrum", "compound_eth": "Compound III Ethereum", "aave_arb": "Aave v3 Arbitrum",
         "aave_eth": "Aave v3 Ethereum Core", "morpho_eth": "Morpho Blue Ethereum", "morpho_base": "Morpho Blue Base",
         "morpho_arb": "Morpho Blue Arbitrum", "hyperlend": "HyperLend (HyperEVM)", "fluid_eth": "Fluid Ethereum"}
RULE = {0: "absorbs all, keeps 10%", 1: "50% of debt + bonus", 2: "any amount + 4.4%", 3: "to threshold + 2.5%"}
KIND = {"open": "Open: buy wstETH, supply, borrow USDC, short ETH on HL",
        "resize up": "Grow the loop: borrow USDC, buy wstETH, add ETH short",
        "resize down": "Shrink the loop: sell wstETH, repay USDC, buy back ETH short",
        "USDC lending->HL": "Borrow USDC on Compound → CCTP → HL margin",
        "USDC HL->lending": "Withdraw HL margin → CCTP → repay Compound",
        "valve: unwind loop": "Unwind valve: sell looped wstETH → repay, buy back the same ETH short (one tx)",
        "valve: HL stop": "HL reduce-only stop: buy back ETH short, sell the same wstETH → repay",
        "lending liquidation": "Compound liquidation (absorb)", "HL liquidation": "HL liquidation",
        "rebuild": "Rebuild after liquidation", "take profit": "Withdraw profit", "re-hedge": "Re-hedge after partial liquidation"}


# ------------------------------------------------------------------ formatting
def pct(x, d=1, sign=True):
    if x is None or (isinstance(x, float) and np.isnan(x)):
        return "–"
    if abs(x) < 0.5 * 10 ** -d:
        x = 0.0
    s = "+" if (sign and x > 0) else (M if x < 0 else "")
    return f"{s}{abs(x):.{d}f}%"


def usd(x, d=0, sign=False):
    if x is None or (isinstance(x, float) and np.isnan(x)):
        return "–"
    if abs(x) < 0.5 * 10 ** -d:
        x = 0.0
    s = ("+" if x > 0 else "") if sign else ""
    s = M if x < 0 else s
    return f"{s}${abs(x):,.{d}f}"


def num(x, d=0):
    return (M if x < 0 else "") + f"{abs(x):,.{d}f}"


def cls(x):
    return "pos" if x > 0 else ("neg" if x < 0 else "")


def dstr(s, dow=False):
    d = pd.Timestamp(s)
    return (d.strftime("%a ") if dow else "") + f"{d.day} {MON[d.month - 1]} {d.year}"


def esc(s):
    return html.escape(str(s), quote=True)


# ------------------------------------------------------------------ live market data (best effort, falls back to files)
def live():
    L = dict(now=dt.datetime.now(dt.UTC), eth=None, fund_now=None, fund_hist=None, borrow_now=None, boros=[], src=[])
    try:
        r = requests.post("https://api.hyperliquid.xyz/info", json={"type": "metaAndAssetCtxs"}, timeout=20).json()
        i = [u["name"] for u in r[0]["universe"]].index("ETH")
        L["eth"] = float(r[1][i]["markPx"])
        L["fund_now"] = float(r[1][i]["funding"])
        L["src"].append("HL mark + funding")
        now = int(time.time() * 1000)
        fh = requests.post("https://api.hyperliquid.xyz/info", json={"type": "fundingHistory", "coin": "ETH",
                                                                     "startTime": now - 5 * 86400 * 1000}, timeout=20).json()
        L["fund_hist"] = pd.Series({pd.Timestamp(x["time"], unit="ms", tz="UTC").floor("h"): float(x["fundingRate"]) for x in fh})
    except Exception as e:  # noqa: BLE001
        print("HL live failed:", e)
    try:
        from fetch_data import RPC, SEL_BORROW_RATE, SEL_UTIL, SECONDS_PER_YEAR
        arb = RPC(["https://arbitrum.gateway.tenderly.co", "https://arbitrum-one.public.blastapi.io"])
        comet = "0x9c4ec768c28520B50860ea7a15bd7213a9fF58bf"
        u = arb.call({"jsonrpc": "2.0", "id": 1, "method": "eth_call", "params": [{"to": comet, "data": SEL_UTIL}, "latest"]})["result"]
        b = arb.call({"jsonrpc": "2.0", "id": 1, "method": "eth_call",
                      "params": [{"to": comet, "data": SEL_BORROW_RATE + u[2:].rjust(64, "0")}, "latest"]})["result"]
        L["borrow_now"] = int(b, 16) * SECONDS_PER_YEAR / 1e18
        L["util_now"] = int(u, 16) / 1e18
        L["src"].append("Compound Arbitrum on-chain")
    except Exception as e:  # noqa: BLE001
        print("Compound live failed:", e)
    try:
        from fetch_data import BOROS_HL_ETH
        today = pd.Timestamp.now(tz="UTC")
        for mid, mat in BOROS_HL_ETH.items():
            mt = pd.Timestamp(dt.datetime.strptime(mat, "%d%b%Y"), tz="UTC") + pd.Timedelta(hours=8)
            if mt <= today + pd.Timedelta(days=7):
                continue
            d = requests.get("https://api-boros.pendle.finance/apis/v1/indicators",
                             params={"marketId": mid, "timeFrame": "1d", "select": "mr"}, timeout=20).json()
            res = [x for x in d.get("results", []) if x.get("mr") is not None]
            if res:
                L["boros"].append(dict(market=mat, maturity=mt, apr=res[-1]["mr"], days=(mt - today).days))
        L["boros"].sort(key=lambda x: x["maturity"])
        if L["boros"]:
            L["src"].append("Pendle Boros")
    except Exception as e:  # noqa: BLE001
        print("Boros live failed:", e)
    return L


# ------------------------------------------------------------------ top up minute candles + funding to the last hour
def topup():
    """Binance's daily archive lags a day: add the missing 1-minute candles from its API and the missing HL funding hours,
    so the book is marked to the last full hour. Both files are rebuilt from scratch by src/fetch_data.py anyway."""
    import backtest_venues as bv
    f_px, f_fu = DATA / "eth_usdt_1m.parquet", DATA / "hl_eth_funding_hourly.csv"
    try:
        px = pd.read_parquet(f_px)
        t, rows = int(px.index[-1].timestamp() * 1000) + 60_000, []
        while True:
            k = requests.get("https://data-api.binance.vision/api/v3/klines", timeout=30,
                             params={"symbol": "ETHUSDT", "interval": "1m", "startTime": t, "limit": 1000}).json()
            k = [x for x in k if x[6] < time.time() * 1000]          # closed candles only
            if not k:
                break
            rows += k
            t = k[-1][0] + 60_000
            if len(k) < 1000:
                break
        if rows:
            d = pd.DataFrame([r[:5] for r in rows], columns=["time", "open", "high", "low", "close"])
            d["time"] = pd.to_datetime(d.time, unit="ms", utc=True)
            d = d.set_index("time").astype("float32")
            px = pd.concat([px, d[d.index > px.index[-1]]])
            px.to_parquet(f_px)
            bv._PX = None
        fu = pd.read_csv(f_fu, index_col=0, parse_dates=True)
        fh = requests.post("https://api.hyperliquid.xyz/info", timeout=30, json={"type": "fundingHistory", "coin": "ETH",
                           "startTime": int(fu.index[-1].timestamp() * 1000) + 1}).json()
        add = pd.DataFrame({"funding": [float(x["fundingRate"]) for x in fh]},
                           index=pd.DatetimeIndex([pd.Timestamp(x["time"], unit="ms", tz="UTC").floor("h") for x in fh], name="time"))
        add = add[~add.index.duplicated()]
        add = add[add.index > fu.index[-1]]
        if len(add):
            pd.concat([fu, add]).to_csv(f_fu)
        print(f"top-up: candles to {px.index[-1]}, funding to {max(fu.index[-1], add.index.max() if len(add) else fu.index[-1])}")
    except Exception as e:  # noqa: BLE001
        print("top-up failed, using files as they are:", e)


# ------------------------------------------------------------------ the model book
def params(**kw):
    base = dict(venue=VENUE, ltv=LTV, hl_lev=HLX, em_frac=EMF, em_to_ltv=LTV)
    base.update(kw)
    return VParams(**base)


def stats_of(w: pd.Series) -> dict:
    r = w.pct_change().dropna()
    yrs = (w.index[-1] - w.index[0]).total_seconds() / (365 * 86400)
    cagr = (w.iloc[-1] / w.iloc[0]) ** (1 / yrs) - 1
    vol = r.std() * np.sqrt(365)
    down = r[r < 0]
    dd = w / w.cummax() - 1
    trough = dd.idxmin()
    peak = w.loc[:trough].idxmax()
    rec = w.loc[trough:][w.loc[trough:] >= w.loc[peak]]
    uw = (dd < 0).astype(int)
    runs = uw.groupby((uw != uw.shift()).cumsum()).sum()
    mo = w.resample("ME").last()
    mo = pd.concat([pd.Series([w.iloc[0]], index=[w.index[0] - pd.Timedelta(days=1)]), mo]).pct_change().dropna()
    return dict(cagr=cagr * 100, vol=vol * 100, sharpe=r.mean() * 365 / (r.std() * np.sqrt(365)),
                sortino=r.mean() * 365 / (np.sqrt((down ** 2).sum() / len(r)) * np.sqrt(365)) if len(down) else np.nan,
                maxdd=dd.min() * 100, dd_peak=str(peak.date()), dd_trough=str(trough.date()),
                dd_rec=str(rec.index[0].date()) if len(rec) else None, longest_uw=int(runs.max()) if len(runs) else 0,
                worst_day=r.min() * 100, worst_day_d=str(r.idxmin().date()), best_day=r.max() * 100,
                worst_month=mo.min() * 100, worst_month_d=f"{MON[mo.idxmin().month - 1]} {mo.idxmin().year}",
                best_month=mo.max() * 100, pos_months=(mo > 0).mean() * 100, n_months=len(mo),
                calmar=cagr / abs(dd.min()) if dd.min() < 0 else np.nan, final=w.iloc[-1], years=yrs)


def make_book():
    df = load(VENUE, START)
    p = params()
    R = run(df, p)
    H, T, m = R["hist"], R["trades"].copy(), R["metrics"]
    first = H.iloc[[0]].copy()
    first.index = df.index[:1]
    first[["wealth", "costs", "withdrawn", "funding", "staking", "borrow", "liq_loss"]] = [CAP, 0, 0, 0, 0, 0, 0]
    H = pd.concat([first, H])
    w = H.wealth
    S = stats_of(w)
    S.update(start=str(w.index[0].date()), end=str(w.index[-1].date()), liqs=m["liq_lending"] + m["liq_hl"],
             valves=m["valve_per_year"], transfers=m["transfers_per_year"], cush_l=m["cushion_lending"] * 100,
             cush_h=m["cushion_hl"] * 100, max_ltv=m["max_ltv_seen"] * 100, max_lev=m["max_hl_lev_seen"])
    v = VENUES[VENUE]
    em_ltv = LTV + EMF * (v["lt"] - LTV)
    em_lev = 1 / (1 / HLX - EMF * (1 / HLX - p.hl_mmr))
    lam = 1 / ((1 - LTV) + 1 / HLX)
    T["eth"] = T.usd / T.eth_price
    # last 12 months
    t12 = w.index[-1] - pd.Timedelta(days=365)
    S["last12"] = (w.iloc[-1] / w.loc[:t12].iloc[-1] - 1) * 100
    # monthly + yearly
    me = w.resample("ME").last()
    me0 = pd.concat([pd.Series([CAP], index=[w.index[0] - pd.Timedelta(days=1)]), me])
    mret = (me0.pct_change().dropna() * 100)
    monthly = {}
    for t_, val in mret.items():
        monthly.setdefault(str(t_.year), {})[str(t_.month)] = float(val)
    comp = H[["funding", "staking", "borrow", "costs", "liq_loss"]]
    ye = pd.concat([H.iloc[[0]], H.groupby(H.index.year).tail(1)])
    yearly = []
    for k in range(1, len(ye)):
        a, b = ye.iloc[k - 1], ye.iloc[k]
        dw = b.wealth - a.wealth
        f, s, br, c, lq = (b[x] - a[x] for x in ("funding", "staking", "borrow", "costs", "liq_loss"))
        yearly.append(dict(year=int(ye.index[k].year), ret=(b.wealth / a.wealth - 1) * 100, start=a.wealth, end=b.wealth,
                           funding=f, staking=s, borrow=-br, costs=-c, liq=-lq, other=dw - (f + s - br - c - lq),
                           f_pct=f / a.wealth * 100, s_pct=s / a.wealth * 100, b_pct=-br / a.wealth * 100,
                           c_pct=-c / a.wealth * 100,
                           trades=int(((T.time.dt.year == ye.index[k].year) & (T.kind != "open")).sum()),
                           valves=int(((T.time.dt.year == ye.index[k].year) & T.kind.str.startswith("valve")).sum())))
    # periods
    end = w.index[-1]

    def period(start, label):
        s0 = w.loc[:start]
        if len(s0) == 0:
            return None
        i0 = s0.index[-1]
        a, b = H.loc[i0], H.iloc[-1]
        return dict(label=label, start=str(i0.date()), pct=(b.wealth / a.wealth - 1) * 100, total=b.wealth - a.wealth,
                    funding=b.funding - a.funding, staking=b.staking - a.staking, borrow=-(b.borrow - a.borrow),
                    costs=-(b.costs - a.costs), liq=-(b.liq_loss - a.liq_loss))
    y0 = pd.Timestamp(f"{end.year}-01-01", tz="UTC")
    q0 = pd.Timestamp(f"{end.year}-{3 * ((end.month - 1) // 3) + 1:02d}-01", tz="UTC")
    m0 = pd.Timestamp(f"{end.year}-{end.month:02d}-01", tz="UTC")
    periods = dict(MTD=period(m0, "MTD"), QTD=period(q0, "QTD"), YTD=period(y0, "YTD"),
                   Inception=period(w.index[0], f"Since {dstr(w.index[0])}"))
    # inputs over the window
    fu = pd.read_csv(DATA / "hl_eth_funding_hourly.csv", index_col=0, parse_dates=True).funding
    li = pd.read_csv(DATA / "lido_steth_apy_daily.csv", index_col=0, parse_dates=True).steth_apy_pct / 100
    br = pd.read_csv(DATA / v["rates"], index_col=0, parse_dates=True).borrow_apr
    inputs = dict(fund=fu.loc[START:].mean() * 8760 * 100, stake=li.loc[START:].mean() * 100, borrow=br.loc[START:].mean() * 100,
                  fund12=fu.loc[t12:].mean() * 8760 * 100, stake12=li.loc[t12:].mean() * 100, borrow12=br.loc[t12:].mean() * 100)
    # stress tests and variants (same window)
    var = {}
    for key, pp in [("valve_off", params(valve=False)), ("raw_wicks", params(k_dn=1.0, k_up=1.0)),
                    ("lag10", params(lag_min=10)), ("x2", params(ltv=0.70, hl_lev=5.0, em_to_ltv=0.70)),
                    ("take_profit", params(reinvest=False)), ("x2_tp", params(ltv=0.70, hl_lev=5.0, em_to_ltv=0.70, reinvest=False)),
                    ("impact100", params(valve_impact_bps=100.0, slip=0.02))]:
        rr = run(df, pp)
        mm = rr["metrics"]
        ww = rr["hist"].wealth
        var[key] = dict(cagr=mm["cagr"] * 100, maxdd=mm["max_dd"] * 100, liqs=mm["liq_lending"] + mm["liq_hl"],
                        liq_loss=-mm["liq_loss_apr"] * 100, valves=mm["valve_per_year"],
                        last12=(ww.iloc[-1] / ww.loc[:t12].iloc[-1] - 1) * 100,
                        withdrawn=float(rr["hist"].withdrawn.iloc[-1]), final=float(ww.iloc[-1]))
    h12 = H.loc[t12:]
    a, b = h12.iloc[0], h12.iloc[-1]
    carry12 = (b.funding - a.funding) + (b.staking - a.staking) - (b.borrow - a.borrow)
    drag12 = (carry12 - (b.wealth - a.wealth)) / h12.wealth.mean() * 100      # costs, unwinds, buy-high/sell-low, % a year
    return dict(drag12=drag12, df=df, H=H, T=T, m=m, S=S, p=p, em_ltv=em_ltv, em_lev=em_lev, lam=lam, lt=v["lt"], monthly=monthly,
                yearly=yearly, periods=periods, inputs=inputs, var=var, marked=end, fu=fu, li=li, br=br)


def venue_tables():
    out = {}
    try:
        g = pd.read_csv(os.path.join(VRES, "grid_since2024.csv"))
        best = g[g.robust].sort_values("cagr", ascending=False).groupby("venue").head(1)
        out["best"] = best.set_index("venue")
        out["two_x"] = g[(g.ltv == 0.70) & (g.hl_lev == 5.0)].set_index("venue")
        out["grid"] = g
        out["l12"] = pd.read_csv(os.path.join(VRES, "last12m_all_venues.csv"))
        out["mech"] = pd.read_csv(os.path.join(VRES, "liquidation_mechanics_valve_off.csv"))
        out["need"] = pd.read_csv(os.path.join(VRES, "leverage_needed_for_25pct.csv"))
        out["yearly"] = pd.read_csv(os.path.join(VRES, "yearly_returns.csv"))
    except FileNotFoundError as e:
        print("venue study missing, run src/run_venues.py:", e)
    return out


# ------------------------------------------------------------------ what we wait on
def outlook(B, L):
    H = B["H"]
    last = H.iloc[-1]
    P0 = last.eth
    P = L["eth"] or P0
    q, D, Mg, n = last.q_wsteth_eth, last.debt, last.hl_margin, last.short_eth
    eq_hl = Mg - n * (P - P0)
    O = dict(eth=P, eth_mark=P0, q=q, D=D, M=eq_hl, n=n, V=q * P, ltv=D / (q * P), lev=n * P / eq_hl,
             equity=q * P - D + eq_hl, delta=q - n)
    O["p_ref"] = last.p_ref
    O["band_lo"], O["band_hi"] = last.p_ref * (1 - 0.02), last.p_ref * (1 + 0.02)
    O["valve_px"] = D / (q * B["em_ltv"])
    O["liq_px"] = D / (q * B["lt"])
    O["hl_stop_px"] = (Mg + n * P0) / (n * (1 + 1 / B["em_lev"]))
    O["hl_liq_px"] = (Mg + n * P0) / (n * (1 + B["p"].hl_mmr))
    # carry now
    fu = B["fu"]
    if L["fund_hist"] is not None and len(L["fund_hist"]):
        fu = pd.concat([fu, L["fund_hist"][L["fund_hist"].index > fu.index[-1]]])
    now = fu.index[-1]
    O["f7"] = fu.loc[now - pd.Timedelta(days=7):].mean() * 8760 * 100
    O["f30"] = fu.loc[now - pd.Timedelta(days=30):].mean() * 8760 * 100
    O["f_now"] = (L["fund_now"] if L["fund_now"] is not None else fu.iloc[-1]) * 8760 * 100
    O["fund_asof"] = now
    O["stake"] = B["li"].iloc[-1] * 100
    O["borrow"] = (L["borrow_now"] if L["borrow_now"] is not None else B["br"].iloc[-1]) * 100
    lam = B["lam"]
    O["carry_now"] = lam * (O["f30"] + O["stake"]) - lam * LTV * O["borrow"]
    O["f_be_loop"] = O["borrow"] - O["stake"]                       # funding below which the looped part loses
    drag = B["drag12"]                                                # % of equity a year, last 12 months
    O["drag"] = drag
    O["carry_gross"] = O["carry_now"]
    O["carry_now"] = O["carry_gross"] - drag
    O["f_25"] = (TARGET * 100 + drag + lam * LTV * O["borrow"] - lam * O["stake"]) / lam
    O["boros"] = [b for b in L["boros"] if b["days"] >= 20] or L["boros"]   # the backtested rule: nearest maturity >= 20 days out
    O["boros_lock"] = bool(O["boros"]) and O["boros"][0]["apr"] * 100 > O["f30"]
    O["live_src"] = L["src"]
    O["now"] = L["now"]
    return O


# ------------------------------------------------------------------ shared page bits
def head(title, desc):
    return (f'<!DOCTYPE html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<title>{esc(title)}</title><meta name="description" content="{esc(desc)}"><link rel="preconnect" href="https://fonts.googleapis.com">'
            '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;600;700&family=IBM+Plex+Mono:wght@400;500&display=swap">'
            '<script src="https://cdnjs.cloudflare.com/ajax/libs/Chart.js/4.4.1/chart.umd.min.js"></script><style>\n' + CSS +
            '.kv td:first-child{white-space:normal;color:var(--ink2)}.kv td{white-space:normal}.kv td.n{white-space:nowrap;font-weight:600;color:var(--ink)}'
            '.formula{font-family:var(--mono);font-size:.82rem;background:color-mix(in srgb,var(--ink) 4%,transparent);border-radius:6px;padding:10px 12px;line-height:1.7;overflow-x:auto}'
            '.flow{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:10px;margin:8px 0}.flow div{border-top:3px solid var(--a);padding-top:6px;font-size:.86rem;color:var(--ink2)}'
            '.flow div.b{border-color:var(--b)}.flow div.c{border-color:var(--c)}.flow b{display:block;color:var(--ink);font-size:.9rem}'
            '.tall{max-height:560px;overflow:auto}details{margin:6px 0}summary{cursor:pointer;font-weight:600}'
            '.vt th,.vt td{font-size:.8rem;padding-left:5px;padding-right:5px}.lvl{display:grid;grid-template-columns:repeat(auto-fit,minmax(132px,1fr));gap:8px;margin:8px 0}.lvl div{border:1px solid var(--line);border-radius:6px;padding:8px 10px;font-size:.8rem;color:var(--ink2)}'
            '.lvl b{display:block;font-size:1.05rem;color:var(--ink);font-variant-numeric:tabular-nums}.lvl .now{border-color:var(--ink)}.lvl .red b{color:var(--neg)}.lvl .amb b{color:var(--warn)}'
            '</style></head>')


def nav(cur):
    a = 'class=cur' if cur == "full" else ''
    b = 'class=cur' if cur == "status" else ''
    return (f'<div class="eyebrow"><a href="/">ZembiHF</a> · <a href="/strategies/">Strategies</a> · Crypto · {NAME}</div>'
            f'<div class="tabs"><a href="{BASE}" {a}>Full report</a><a href="{BASE}status/" {b}>What is on now</a></div>')


def tail():
    return '</div><script src="/strategy-desk.js" defer></script></body></html>'


def rows(rs):
    return "".join(f'<tr><td>{k}</td><td class="n">{v}</td><td class="l note">{n}</td></tr>' for k, v, n in rs)


def tiles(ts):
    return '<div class="grid">' + "".join(f'<div class="tile"><div class="k">{k}</div><div class="v">{v}</div><div class="s">{s}</div></div>' for k, v, s in ts) + "</div>"


CHART_JS = """
const line='rgba(11,11,11,0.10)',A='#257de0',Bc='#f47230',C='#00a37a',Y='#f2a600',NEG='#ec4647',GR='#8a94a0',INK='#0b0b0b';
const usd=v=>(v<0?'\\u2212':'')+'$'+Math.abs(Math.round(v)).toLocaleString('en-US');
const kf=v=>Math.abs(v)>=1e6?(v<0?'\\u2212':'')+'$'+(Math.abs(v)/1e6).toFixed(1)+'M':(v<0?'\\u2212':'')+'$'+Math.round(Math.abs(v)/1e3)+'k';
const pf=v=>(v>0?'+':v<0?'\\u2212':'')+Math.abs(v).toFixed(1)+'%';
const xf=v=>v.toFixed(1)+'x';
Chart.defaults.font.family="'IBM Plex Sans',system-ui,sans-serif";Chart.defaults.color='#52514e';
const base=(yf,tip)=>({responsive:true,maintainAspectRatio:false,interaction:{mode:'index',intersect:false},
 plugins:{legend:{display:false},tooltip:{callbacks:{label:c=>c.dataset.label+': '+tip(c.parsed.y)}}},
 scales:{x:{grid:{display:false},ticks:{maxTicksLimit:8,autoSkip:true}},y:{grid:{color:line},ticks:{callback:yf}}}});
const leg=o=>{o.plugins.legend={display:true,position:'bottom',labels:{boxWidth:10}};return o};
"""


def trade_rows(T, newest_first=True):
    t = T.iloc[::-1] if newest_first else T
    out = ""
    for x in t.itertuples():
        out += (f'<tr><td>{x.time:%Y-%m-%d %H:%M}</td><td class="l">{esc(KIND.get(x.kind, x.kind))}</td><td>{usd(x.usd)}</td>'
                f'<td>{num(x.eth, 2)}</td><td>{num(x.eth_price, 2)}</td><td>{x.ltv_after * 100:.1f}%</td><td>{x.hl_lev_after:.1f}x</td></tr>')
    return out


TRADE_HEAD = ('<thead><tr><th>Time (UTC)</th><th class="l">Trade</th><th>USD</th><th>ETH</th><th>ETH price</th>'
              '<th>LTV after</th><th>HL lev. after</th></tr></thead>')


# ------------------------------------------------------------------ full report
def full_page(B, V, O):
    S, H, T, I, X = B["S"], B["H"], B["T"], B["inputs"], B["var"]
    lam, em_ltv, em_lev, lt = B["lam"], B["em_ltv"], B["em_lev"], B["lt"]
    yrs = B["yearly"]
    lede = (f"Short ETH perpetuals on Hyperliquid to collect funding, and hold the same ETH as wstETH looped on Compound III (Arbitrum): "
            f"wstETH collateral, borrow USDC, buy more wstETH. The price risk cancels; the book earns funding + staking − borrow on "
            f"{lam:.2f}× its equity. USDC moves between the two venues in about a minute (Circle CCTP) to hold LTV at {LTV:.0%} and HL leverage "
            f"at {HLX:.0f}×. In a crash a one-transaction unwind sells looped wstETH, repays debt and buys back the matching short, so nothing "
            f"has to arrive in time. Backtest {dstr(S['start'])} to {dstr(S['end'])} on 1-minute prices: {pct(S['cagr'])} a year compounded, "
            f"largest drawdown {pct(S['maxdd'])}, {S['liqs']} liquidations. <a href=\"{BASE}status/\">What is on now →</a>")
    tl = tiles([
        ("Per year", pct(S["cagr"]), f"compounded · ${CAP / 1e3:.0f}k → {usd(S['final'])}"),
        ("Last 12 months", pct(S["last12"]), f"funding {I['fund12']:.1f}% APR vs {I['fund']:.1f}% average"),
        ("Largest drawdown", pct(S["maxdd"], 2), f"daily marks · worst day {pct(S['worst_day'], 2)}"),
        ("Sharpe · Sortino", f"{S['sharpe']:.1f} · {S['sortino']:.1f}", "daily, annualised; tails are in liquidation risk, see Risk"),
        ("Liquidations", f"{S['liqs']}", f"unwind valve fired {S['valves']:.1f}× a year"),
        ("Leverage", f"{lam:.2f}×", f"LTV {LTV:.0%} on Compound · {HLX:.0f}× on HL"),
    ])
    # loop anatomy for $100k
    N = CAP * lam
    D = N * LTV
    Mg = N / HLX
    anatomy = f"""
<h2>How it works</h2>
<div class="flow"><div><b>1 · Supply</b>Buy wstETH with your own money and supply it to Compound III as collateral.</div>
<div><b>2 · Loop</b>Borrow USDC against it ({LTV:.0%} LTV), buy more wstETH, supply it too.</div>
<div class="b"><b>3 · Hedge</b>Borrow the HL margin as well, send it by CCTP, short the same ETH on Hyperliquid at {HLX:.0f}×.</div>
<div class="c"><b>4 · Keep it balanced</b>Every 2% ETH move: move USDC between the venues; resize if the stack drifts 3% off target.</div></div>
<div class="two">
<div class="panel"><h3>The position on ${CAP / 1e3:.0f}k</h3><table class="kv"><tbody>{rows([
        ("wstETH bought with your own money", usd(CAP), "the first collateral: not leveraged"),
        ("wstETH bought with borrowed USDC (the loop)", usd(N - CAP), "the only leveraged part"),
        ("USDC sent to HL as margin", usd(Mg), "also borrowed"),
        ("wstETH total · USDC debt", f"{usd(N)} · {usd(D)}", f"LTV {D / N:.0%}; liquidation at {lt:.0%}"),
        ("ETH short on Hyperliquid", usd(N), f"{N / Mg:.0f}× on {usd(Mg)} margin; liquidation ≈ 50×"),
        ("Net ETH exposure", "0", "wstETH long = HL short"),
    ])}</tbody></table>
<div class="formula">equity return ≈ {lam:.2f} × (funding + staking) − {lam * LTV:.2f} × borrow − costs<br>
total leverage = 1 ÷ ((1 − LTV) + 1 ÷ HL leverage) = 1 ÷ ({1 - LTV:.2f} + {1 / HLX:.3f}) = {lam:.2f}</div></div>
<div class="panel"><h3>The instant unwind (only the looped part is leveraged)</h3>
<p>Moving money between venues is the slow part. The unwind needs no transfer: it shrinks the loop in place.</p><ol>
<li><b>Lending side.</b> When the oracle price takes LTV to {em_ltv:.1%} ({EMF:.0%} of the way from {LTV:.0%} to the {lt:.0%} threshold), one transaction (flash-loan style) sells looped wstETH for USDC and repays debt back to {LTV:.0%}. The same ETH short is bought back on HL. Example: ETH −8% puts LTV at 81.5%; the unwind sells about $64k of wstETH, repays $64k and buys back $64k of short.</li>
<li><b>HL side.</b> A reduce-only stop on HL's mark price fires when HL leverage reaches {em_lev:.1f}× and buys back short to {HLX:.0f}×; the same wstETH is sold to repay debt.</li>
<li><b>Afterwards.</b> The hedge is intact and the book is smaller (about 1.8× instead of {lam:.2f}×) until the next transfer lands and the loop is rebuilt.</li></ol>
<p class="note">Fills are modelled 1% worse than the trigger plus 50bp DEX impact and normal fees. A liquidation still sells your own collateral too: Compound III takes all of it and keeps 10%, which is why the unwind fires well before.</p></div></div>"""
    rules = f"""
<h2>Rules</h2>
<div class="panel tscroll"><table class="kv"><tbody>{rows([
        ("Lending venue", "Compound III Arbitrum, cUSDCv3", "wstETH collateral, USDC debt; borrow limit 80%, liquidation 85%, 10% penalty; CAPO wstETH oracle"),
        ("Target", f"LTV {LTV:.0%} · HL {HLX:.0f}×", f"{lam:.2f}× ETH notional per $ of equity"),
        ("Rebalance check", "every 2% ETH move, or 30 days", "send USDC to whichever leg needs it: lending → HL when ETH rises, HL → lending when it falls"),
        ("Resize", "stack 3% above target: shrink · 10% below: grow", "grow only when no transfer is in flight"),
        ("Transfers", "Circle CCTP fast transfer, ~1 min", "Arbitrum ↔ HyperCore, about $0.2; min transfer 0.2% of equity"),
        ("Unwind valve (lending)", f"LTV {em_ltv:.1%} → back to {LTV:.0%}", "sell looped wstETH, repay, buy back the same short; intra-minute stop"),
        ("Reduce-only stop (HL)", f"HL leverage {em_lev:.1f}× → back to {HLX:.0f}×", "buy back short on HL mark price, sell the same wstETH to repay"),
        ("Profits", "reinvested", "funding paid to the short builds HL margin; the next transfer recycles it into the loop"),
        ("Costs", "swap 5bp · perp 4.5bp · ~$0.3-0.5 per transfer", "valve: 1% slippage + 50bp impact"),
    ])}</tbody></table></div>"""

    # yearly table + attribution chart
    yt = "".join(
        f'<tr><td>{y["year"]}{" (from Aug)" if k == 0 else (" (YTD)" if k == len(yrs) - 1 else "")}</td><td class="{cls(y["ret"])}"><b>{pct(y["ret"])}</b></td>'
        f'<td class="pos">{usd(y["funding"], 0, True)}</td><td class="pos">{usd(y["staking"], 0, True)}</td><td class="neg">{usd(y["borrow"], 0, True)}</td>'
        f'<td class="neg">{usd(y["costs"], 0, True)}</td><td class="{cls(y["other"] + y["liq"])}">{usd(y["other"] + y["liq"], 0, True)}</td>'
        f'<td>{y["trades"]:,}</td><td>{y["valves"]}</td><td>{usd(y["end"])}</td></tr>'
        for k, y in enumerate(yrs))
    # monthly heatmap
    mh = ""
    allv = [v for y in B["monthly"].values() for v in y.values()]
    mx = max(abs(v) for v in allv)
    for y in sorted(B["monthly"]):
        cells = ""
        for mo in range(1, 13):
            v = B["monthly"][y].get(str(mo))
            if v is None:
                cells += "<td></td>"
            else:
                a = min(abs(v) / mx, 1) * 0.45
                col = f"rgba(0,138,23,{a:.2f})" if v >= 0 else f"rgba(236,70,71,{a:.2f})"
                cells += f'<td class="c" style="background:{col}">{pct(v)}</td>'
        yv = next(x["ret"] for x in yrs if str(x["year"]) == y)
        mh += f'<tr><td>{y}</td>{cells}<td class="{cls(yv)}"><b>{pct(yv)}</b></td></tr>'

    # risk
    risk = f"""
<h2>Risk statistics</h2>
<div class="panel tscroll"><table class="kv"><tbody>{rows([
        ("Return per year (compounded)", pct(S['cagr']), f"${CAP / 1e3:.0f}k on {dstr(S['start'])} → {usd(S['final'])} on {dstr(S['end'])}"),
        ("Volatility (annualised)", pct(S['vol'], 2, False), "daily marks × √365: very low because price risk is hedged"),
        ("Sharpe · Sortino", f"{S['sharpe']:.1f} · {S['sortino']:.1f}", "no risk-free rate. Daily volatility hides the real risks below, which are jumps: liquidation, depeg, venue failure"),
        ("Largest drawdown", pct(S['maxdd'], 2), f"peak {S['dd_peak']}, low {S['dd_trough']}" + (f", recovered {S['dd_rec']}" if S['dd_rec'] else "")),
        ("Longest time below a high", f"{S['longest_uw']} days", ""),
        ("Worst day · worst month", f"{pct(S['worst_day'], 2)} · {pct(S['worst_month'], 2)}", f"{S['worst_day_d']} · {S['worst_month_d']}"),
        ("Months up", f"{S['pos_months']:.0f}%", f"of {S['n_months']} months; best month {pct(S['best_month'])}"),
        ("Liquidations · unwinds", f"{S['liqs']} · {S['valves']:.1f} a year", f"tightest moments: {S['cush_l']:.1f}% more ETH drop would have liquidated the loan, {S['cush_h']:.1f}% more rise the short"),
        ("Highest LTV · HL leverage seen", f"{S['max_ltv']:.1f}% · {S['max_lev']:.1f}×", f"liquidation at {lt:.0%} · ≈50×"),
        ("Without the unwind valve", f"{pct(X['valve_off']['cagr'])}/yr", f"{X['valve_off']['liqs']} liquidation(s), max DD {pct(X['valve_off']['maxdd'])}, liquidation losses {X['valve_off']['liq_loss']:.1f}%/yr"),
        ("If the oracle saw every Binance wick", f"{pct(X['raw_wicks']['cagr'])}/yr", f"{X['raw_wicks']['liqs']} liquidation(s), max DD {pct(X['raw_wicks']['maxdd'])}; base case keeps 25% of down-wicks and 50% of up-wicks, as Chainlink did in three crashes"),
        ("Transfers take 10 minutes, not 1", f"{pct(X['lag10']['cagr'])}/yr", f"{X['lag10']['liqs']} liquidation(s), max DD {pct(X['lag10']['maxdd'])}"),
        ("Unwind fills 2% off + 100bp impact", f"{pct(X['impact100']['cagr'])}/yr", f"{X['impact100']['liqs']} liquidation(s)"),
        ("Safer 2× (LTV 70%, HL 5×)", f"{pct(X['x2']['cagr'])}/yr", f"last 12 months {pct(X['x2']['last12'])}; {X['x2']['liqs']} liquidations; much wider margins"),
    ])}</tbody></table></div>"""

    # venues
    vt = ""

    def avg_borrow(vk, since):
        r = pd.read_csv(DATA / VENUES[vk]["rates"], index_col=0, parse_dates=True).borrow_apr
        return r.loc[since:].mean() * 100
    t12s = str((pd.Timestamp(S["end"]) - pd.Timedelta(days=365)).date())
    def liq_cost(vk):
        mk = {"morpho_arb": "morpho_eth", "morpho_base": "morpho_eth"}.get(vk, vk)
        r = V["mech"][(V["mech"].venue == mk) & (V["mech"].oracle == "calibrated")] if "mech" in V and "rule" in V["mech"] else []
        return f'{r.iloc[0].loss_per_liq_pct_capital:.0f}%' if len(r) and r.iloc[0].liq_lending > 0 else "–"
    if "best" in V:
        bst, two = V["best"], V["two_x"]
        l12 = V["l12"].set_index(["venue", "ltv", "hl_lev"])
        for vk in ["compound_arb", "compound_eth", "morpho_eth", "aave_arb", "aave_eth"]:
            if vk not in bst.index:
                continue
            b, t2 = bst.loc[vk], two.loc[vk]
            vv = VENUES[vk]
            try:
                l12b = l12.loc[(vk, b.ltv, b.hl_lev)].cagr * 100
            except KeyError:
                l12b = np.nan
            vt += (f'<tr><td>{VNAME[vk]}</td><td>{vv["lt"] * 100:g}%</td><td class="l">{RULE[vv["mode"]]}</td><td>{avg_borrow(vk, "2024-01-05"):.1f}%</td>'
                   f'<td>{pct(t2.cagr * 100)}</td><td>{b.ltv:.0%} / {b.hl_lev:.0f}× ({b.total_lev:.2f}×)</td><td><b>{pct(b.cagr * 100)}</b></td><td>{pct(l12b)}</td><td>{b.valve_per_year:.1f}</td><td>{liq_cost(vk)}</td></tr>')
        for vk in ["morpho_arb", "morpho_base", "hyperlend"]:
            r_ = V["l12"][V["l12"].venue == vk]
            if len(r_):
                r2 = r_.iloc[0]
                vv = VENUES[vk]
                vt += (f'<tr><td>{VNAME[vk]}</td><td>{vv["lt"] * 100:g}%</td><td class="l">{RULE[vv["mode"]]}</td><td>{avg_borrow(vk, t12s):.1f}%*</td>'
                       f'<td>–</td><td>{r2.ltv:.0%} / {r2.hl_lev:.0f}×</td><td>–</td><td>{pct(r2.cagr * 100)}</td><td>–</td><td>{liq_cost(vk)}</td></tr>')
    venues = f"""
<h2>Which lender</h2>
<p>Same engine, same valve, each lender's own USDC borrow-rate history and liquidation rule, window 5 Jan 2024 to {dstr(S['end'])} (the first day Morpho has a rate history). Best = highest return with no liquidation, both margins ≥3%, and still no liquidation when the oracle is assumed twice as wick-sensitive.</p>
<div class="panel tscroll"><table class="vt"><thead><tr><th>Lender</th><th>Liq. at</th><th class="l">Liquidation takes</th><th>Borrow</th><th>At 2×</th><th>Best robust</th><th>Its CAGR</th><th>Last 12m</th><th>Unwinds/yr</th><th>1 liq. costs†</th></tr></thead><tbody>{vt}</tbody></table>
<p class="note">Borrow: average USDC borrow rate over the window. At 2×: LTV 70%, HL 5×. * last 12 months only (shorter history). † Unwind valve off, LTV 9 points below that lender's threshold, HL 8×, same rates for all, Aug 2023 to now: average loss per lending liquidation, % of capital (Compound III takes all collateral and keeps 10%, the short is then left unhedged until rebuilt). HyperLend has no wstETH: its collateral is UETH with no staking yield, a 65% borrow limit and a 15% liquidation bonus. Fluid (88% threshold, liquidates only back to the threshold at 2.5%) has the gentlest liquidation but no public rate history and charged 5.5-5.8% in Dec 2026. Spark (83/84%) prices USDS/DAI at the Sky Savings Rate + 1-1.25% by governance.</p></div>
<ul>
<li><b>Thresholds of 85-86% (Compound, Morpho) allow LTV 75%;</b> Aave's 79-82% caps it near 70%, which costs about 2-4 points a year.</li>
<li><b>75% is the practical ceiling:</b> in tests at 78-80% ordinary noise kept firing the unwind, or a gap got through it and the book was liquidated.</li>
<li><b>With the unwind working, the lender barely matters</b> (no liquidation anywhere). <b>If it fails, it matters a lot:</b> one Compound III liquidation cost about half the capital at this leverage, Morpho about a fifth, Aave about a tenth, Fluid a few percent.</li>
<li><b>Morpho Ethereum</b> had the best robust return since 2024, but only about $4M was free to borrow in Dec 2026. Compound Arbitrum (the model book) has the longest history, cheap CCTP transfers and an 8,000 wstETH supply cap.</li>
</ul>"""
    # 25%
    need = V.get("need")
    nrow = ""
    if need is not None:
        for x in need[need.venue == VENUE].itertuples():
            nrow += f'<tr><td>{x.window}</td><td>{x.fund * 100:.1f}%</td><td>{x.stake * 100:.1f}%</td><td>{x.borrow * 100:.1f}%</td><td>{x.return_per_1x * 100:.2f}%</td><td><b>{x.lev_for_25:.1f}×</b></td></tr>'
    f25 = (TARGET * 100 + O["drag"] + lam * LTV * I["borrow12"] - lam * I["stake12"]) / lam
    yrows = "".join(f'<td class="{cls(y["ret"])}">{pct(y["ret"])}</td>' for y in yrs)
    is25 = f"""
<h2>Is 25% a year doable?</h2>
<div class="panel tscroll"><table><thead><tr><th>Year</th>{"".join(f"<th>{y['year']}</th>" for y in yrs)}<th>Whole period</th><th>Last 12m</th></tr></thead>
<tbody><tr><td>{NAME} ({lam:.2f}×)</td>{yrows}<td class="pos"><b>{pct(S['cagr'])}</b></td><td>{pct(S['last12'])}</td></tr>
<tr><td>Safer 2×</td><td colspan="{len(yrs)}" class="l note">see Risk statistics</td><td>{pct(X['x2']['cagr'])}</td><td>{pct(X['x2']['last12'])}</td></tr></tbody></table>
<table><thead><tr><th>Window</th><th>HL funding</th><th>Staking</th><th>Borrow</th><th>Return per 1× of notional</th><th>Leverage needed for 25%</th></tr></thead><tbody>{nrow}</tbody></table>
<p class="note">Return per 1× = funding + staking − LTV × borrow − costs per unit of notional. The book can run about 2.7-2.9× at most (LTV ≤ 75-78%).</p></div>
<ul><li><b>Over the whole backtest, yes:</b> {pct(S['cagr'])} a year, carried by 2023-24 when HL ETH funding averaged {B['fu'].loc['2024'].mean() * 8760 * 100:.0f}% APR (2025: {B['fu'].loc['2025'].mean() * 8760 * 100:.1f}%, 2026: {B['fu'].loc['2026'].mean() * 8760 * 100:.1f}%).</li>
<li><b>In today's regime, no:</b> the last 12 months made {pct(S['last12'])}. At last-12-month rates 25% would need about {need[(need.venue == VENUE) & (need.window == 'last 12m')].lev_for_25.iloc[0] if need is not None else float('nan'):.1f}× leverage, which the lending thresholds do not allow.</li>
<li><b>What brings 25% back:</b> HL ETH funding averaging about {f25:.1f}% APR or more (at last-12-month borrow and staking, after costs). That is the number to watch; the status page tracks it at live rates.</li></ul>"""
    # reinvest
    tp, x2tp = X["take_profit"], X["x2_tp"]
    reinv = f"""
<h2>Reinvest or take profit?</h2>
<div class="panel tscroll"><table><thead><tr><th>Setting</th><th>Reinvest: per year</th><th>Reinvest: ${CAP / 1e3:.0f}k becomes</th><th>Take profit monthly: per year</th><th>Cash taken out</th><th>Total wealth</th></tr></thead><tbody>
<tr><td>{LTV:.0%} / {HLX:.0f}× ({lam:.2f}×)</td><td><b>{pct(S['cagr'])}</b></td><td>{usd(S['final'])}</td><td>{pct(tp['cagr'])}</td><td>{usd(tp['withdrawn'])}</td><td>{usd(tp['final'])}</td></tr>
<tr><td>70% / 5× (2×)</td><td><b>{pct(X['x2']['cagr'])}</b></td><td>{usd(X['x2']['final'])}</td><td>{pct(x2tp['cagr'])}</td><td>{usd(x2tp['withdrawn'])}</td><td>{usd(x2tp['final'])}</td></tr></tbody></table>
<p class="note">Take profit: every 30 days profit above ${CAP / 1e3:.0f}k is withdrawn from HL margin and kept in cash (no yield). Reinvesting compounds the carry on a growing stack and costs nothing extra: funding lands as HL margin and the next transfer moves it into the loop.</p></div>"""

    # trades
    T2 = T[T.kind != "open"]
    by_year = T2.groupby([T2.time.dt.year, "kind"]).size().unstack(fill_value=0)
    vol_y = T2.groupby(T2.time.dt.year).usd.sum()
    cols = [c for c in ["USDC lending->HL", "USDC HL->lending", "resize up", "resize down", "valve: unwind loop", "valve: HL stop",
                        "lending liquidation", "HL liquidation"] if c in by_year.columns]
    ty = "".join(f'<tr><td>{yr}</td>' + "".join(f'<td>{int(by_year.loc[yr, c]):,}</td>' for c in cols) + f'<td>{usd(vol_y.loc[yr])}</td></tr>' for yr in by_year.index)
    TV = T[T.kind.str.startswith("valve") | T.kind.str.contains("liquidation")]
    trades = f"""
<h2>The trades</h2>
<p>{len(T2):,} trades over {S['years']:.1f} years, about {len(T2) / S['years'] / 365:.1f} a day. Almost all are USDC transfers that keep the two legs funded; the loop itself is resized a few times a month.</p>
<div class="panel tscroll"><table><thead><tr><th>Year</th>{"".join(f"<th>{esc(KIND[c].split(':')[0] if c.startswith('valve') else c)}</th>" for c in cols)}<th>USD moved</th></tr></thead><tbody>{ty}</tbody></table></div>
<h3>Every unwind and stop</h3>
<div class="panel tscroll"><table>{TRADE_HEAD}<tbody>{trade_rows(TV)}</tbody></table>
<p class="note">All of them fired inside crash or squeeze minutes: 5 Aug 2024, 3 Feb 2025, 10 Oct 2025. Without them the same book is liquidated on 3 Feb 2025.</p></div>
<details><summary>Last 60 trades</summary><div class="panel tscroll tall"><table>{TRADE_HEAD}<tbody>{trade_rows(T2.tail(60))}</tbody></table></div></details>
<p class="note">Every trade: <a href="{BASE}trades.csv">trades.csv</a> ({len(T):,} rows: time, trade, USD, ETH price, LTV and HL leverage after).</p>"""

    keep = f"""
<h2>What to keep in mind</h2>
<ul>
<li><b>Funding is the engine and it moves.</b> Funding paid {I['fund']:.1f}% APR on average since Aug 2023 but {I['fund12']:.1f}% over the last 12 months. In HL's first weeks (May 2023) it averaged {B['fu'].loc[:'2023-05-31'].mean() * 8760 * 100:.0f}% APR (shorts paid); the backtest starts later, in Aug 2023, when the Compound Arbitrum rate history begins. Negative funding is paid at {lam:.2f}×.</li>
<li><b>Hyperliquid auto-deleveraging.</b> In extreme moves HL can close profitable positions against bankrupt ones (it did on 10 Oct 2025). A short closed that way leaves the wstETH long unhedged until it is re-opened.</li>
<li><b>wstETH is not ETH.</b> Compound values it with a capped exchange-rate oracle, so a market discount does not liquidate the loan, but the unwind sells wstETH at the market price and would realise the discount.</li>
<li><b>Venue risk.</b> Smart contracts (Compound, CCTP, HL bridge), Circle attestation delays, a USDC borrow-rate spike (Compound's curve jumps above 90% utilisation), supply caps (8,000 wstETH on Arbitrum).</li>
<li><b>The unwind must exist.</b> The backtest assumes a keeper fires both legs within the minute: a flash-loan "repay with collateral" on Compound (DeFi Saver-style automation or an own bot) plus a reduce-only stop on HL. Without it, run 2× (LTV 70%, HL 5×).</li>
<li><b>Model.</b> 1-minute Binance ETH/USDT candles; oracle extremes keep 25% of down-wicks and 50% of up-wicks (calibrated on Chainlink in three crashes); HL funding hourly; Compound and Lido rates daily; staking accrues into the collateral.</li>
</ul>"""

    # charts
    Hd = H[H.index.hour == 0]
    w = Hd.wealth
    dd = (w / w.cummax() - 1) * 100
    D_ = dict(t=[f"{t:%Y-%m-%d}" for t in Hd.index], eq=[round(v) for v in w], dd=[round(v, 3) for v in dd],
              ltv=[round(v * 100, 2) for v in Hd.ltv], lev=[round(v, 2) for v in Hd.hl_lev], eth=[round(v, 1) for v in Hd.eth],
              years=[str(y["year"]) for y in yrs], yf=[round(y["funding"]) for y in yrs], ys=[round(y["staking"]) for y in yrs],
              yb=[round(y["borrow"]) for y in yrs], yc=[round(y["costs"] + y["other"] + y["liq"]) for y in yrs],
              em_ltv=round(em_ltv * 100, 2), lt=lt * 100, em_lev=round(em_lev, 2))
    js = CHART_JS + "const D=" + json.dumps(D_) + ";" + """
new Chart(document.getElementById('eq'),{type:'line',data:{labels:D.t,datasets:[{label:'Account',data:D.eq,borderColor:A,borderWidth:1.8,pointRadius:0,tension:0}]},options:base(kf,usd)});
new Chart(document.getElementById('eth'),{type:'line',data:{labels:D.t,datasets:[{label:'ETH',data:D.eth,borderColor:GR,borderWidth:1.2,pointRadius:0,tension:0}]},options:base(v=>'$'+v.toLocaleString('en-US'),usd)});
new Chart(document.getElementById('dd'),{type:'line',data:{labels:D.t,datasets:[{label:'Below previous high',data:D.dd,borderColor:NEG,backgroundColor:'rgba(236,70,71,0.15)',fill:true,borderWidth:1.2,pointRadius:0,tension:0}]},options:base(v=>v.toFixed(1)+'%',v=>v.toFixed(2)+'%')});
const ol=leg(base(v=>v+'%',v=>v.toFixed(1)+'%'));
new Chart(document.getElementById('ltv'),{type:'line',data:{labels:D.t,datasets:[{label:'LTV (daily)',data:D.ltv,borderColor:A,borderWidth:1.2,pointRadius:0},{label:'Unwind fires',data:D.t.map(()=>D.em_ltv),borderColor:Y,borderDash:[5,4],borderWidth:1.2,pointRadius:0},{label:'Liquidation',data:D.t.map(()=>D.lt),borderColor:NEG,borderDash:[5,4],borderWidth:1.2,pointRadius:0}]},options:ol});
const ov=leg(base(xf,v=>v.toFixed(1)+'x'));
new Chart(document.getElementById('lev'),{type:'line',data:{labels:D.t,datasets:[{label:'HL leverage (daily)',data:D.lev,borderColor:Bc,borderWidth:1.2,pointRadius:0},{label:'Stop fires',data:D.t.map(()=>D.em_lev),borderColor:Y,borderDash:[5,4],borderWidth:1.2,pointRadius:0}]},options:ov});
const oy=leg(base(kf,usd));oy.scales.x.stacked=true;oy.scales.y.stacked=true;
new Chart(document.getElementById('yr'),{type:'bar',data:{labels:D.years,datasets:[{label:'HL funding',data:D.yf,backgroundColor:A},{label:'wstETH staking',data:D.ys,backgroundColor:C},{label:'USDC borrow',data:D.yb,backgroundColor:Bc},{label:'Costs, unwinds, other',data:D.yc,backgroundColor:GR}]},options:oy});
"""
    body = (head(f"{NAME} — ZembiHF", SUB) + '<body><div class="wrap">' + nav("full") + f"<h1>{NAME}</h1><p class=\"lede\">{lede}</p>" + tl + anatomy + rules
            + f'<h2>Cumulative profit</h2><div class="panel"><div class="chart"><canvas id="eq" aria-label="Account value"></canvas></div><p class="note">Model account, ${CAP / 1e3:.0f}k on {dstr(S["start"])}, reinvesting, marked daily at 00:00 UTC.</p></div>'
            + '<div class="two"><div class="panel"><div class="chart sm"><canvas id="dd" aria-label="Drawdown"></canvas></div><p class="note">Drawdown from the previous high.</p></div>'
            + '<div class="panel"><div class="chart sm"><canvas id="eth" aria-label="ETH price"></canvas></div><p class="note">ETH over the same days: the book does not care which way it goes.</p></div></div>'
            + '<h2>How close it came</h2><div class="two"><div class="panel"><div class="chart sm"><canvas id="ltv" aria-label="LTV"></canvas></div><p class="note">Compound LTV at each midnight; the unwind is an intra-minute stop.</p></div>'
            + '<div class="panel"><div class="chart sm"><canvas id="lev" aria-label="HL leverage"></canvas></div><p class="note">HL leverage at each midnight.</p></div></div>'
            + f'<h2>Where the money came from</h2><div class="panel"><div class="chart sm"><canvas id="yr" aria-label="Profit by year and source"></canvas></div>'
            + f'<div class="tscroll"><table><thead><tr><th>Year</th><th>Return</th><th>HL funding</th><th>Staking</th><th>USDC borrow</th><th>Costs</th><th>Unwinds, other</th><th>Trades</th><th>Unwinds</th><th>Account at end</th></tr></thead><tbody>{yt}</tbody></table></div>'
            + f'<p class="note">Funding {I["fund"]:.1f}% APR, staking {I["stake"]:.1f}%, USDC borrow {I["borrow"]:.1f}% on average over the backtest.</p></div>'
            + f'<h2>Monthly return</h2><div class="panel tscroll"><table class="heat"><thead><tr><th>Year</th>{"".join(f"<th>{m}</th>" for m in MON)}<th>Year</th></tr></thead><tbody>{mh}</tbody></table></div>'
            + risk + venues + is25 + reinv + trades + keep
            + f'<p class="note">Data: Hyperliquid ETH funding (hourly), Binance ETH/USDT 1-minute candles, Lido stETH APR, USDC borrow rates read on-chain (Compound, Aave) or from the Morpho and HyperLend APIs, Chainlink rounds for the oracle calibration. Model book, not a live account. Built {dt.datetime.now(dt.UTC):%Y-%m-%d %H:%M} UTC.</p>'
            + f"<script>{js}</script>" + tail())
    return body


# ------------------------------------------------------------------ status page
def status_page(B, O):
    S, H, T, P = B["S"], B["H"], B["T"], B["periods"]
    marked = B["marked"]
    yr = str(marked.year)
    ytd, qtd, mtd = P["YTD"], P["QTD"], P["MTD"]
    lam = B["lam"]
    dd_now = (H.wealth.iloc[-1] / H.wealth.max() - 1) * 100
    lede = (f"Model book on a ${CAP / 1e3:.0f}k account started {dstr(S['start'])}, reinvesting, marked {marked:%Y-%m-%d %H:%M} UTC: "
            f"{usd(H.wealth.iloc[-1])}. The book is always on: {lam:.2f}× ETH notional, LTV {LTV:.0%} on Compound III Arbitrum, "
            f"ETH short at {HLX:.0f}× on Hyperliquid. Live prices {O['now']:%Y-%m-%d %H:%M} UTC: ETH {num(O['eth'], 2)}.")
    tl = tiles([
        ("Book", '<span class="pill on">ON · %.2f×</span>' % lam, f"net ETH {num(O['delta'], 2)} · hedged"),
        ("LTV now", f"{O['ltv'] * 100:.1f}%", f"unwind at {B['em_ltv'] * 100:.1f}% · liquidation {B['lt'] * 100:.0f}%"),
        ("HL leverage now", f"{O['lev']:.1f}×", f"stop at {B['em_lev']:.1f}× · liquidation ≈50×"),
        ("Year to date", f'<span class="{cls(ytd["pct"])}">{pct(ytd["pct"])}</span>', f"{usd(ytd['total'], 0, True)} · QTD {pct(qtd['pct'])}"),
        ("Carry now", f"{O['carry_now']:.1f}%", f"a year on equity: 30-day funding, today's borrow, minus {O['drag']:.1f}% costs (last 12m)"),
        ("Drawdown", pct(dd_now, 2), f"high {usd(H.wealth.max())}"),
    ])
    pos = f"""
<h2>The position</h2>
<div class="two"><div class="panel"><h3>Compound III Arbitrum</h3><table class="kv"><tbody>{rows([
        ("wstETH collateral", f"{num(O['q'], 2)} ETH", f"{usd(O['V'])} at ETH {num(O['eth'], 2)}"),
        ("USDC debt", usd(O['D']), f"borrow rate {O['borrow']:.2f}% APR now"),
        ("LTV", f"{O['ltv'] * 100:.1f}%", f"target {LTV:.0%} · unwind {B['em_ltv'] * 100:.1f}% · liquidation {B['lt'] * 100:.0f}%"),
    ])}</tbody></table></div>
<div class="panel"><h3>Hyperliquid</h3><table class="kv"><tbody>{rows([
        ("ETH short", f"{num(O['n'], 2)} ETH", f"{usd(O['n'] * O['eth'])} notional"),
        ("Margin (USDC)", usd(O['M']), f"funding now {O['f_now']:.1f}% APR (hourly rate × 8760)"),
        ("Leverage", f"{O['lev']:.1f}×", f"target {HLX:.0f}× · stop {B['em_lev']:.1f}× · liquidation ≈50×"),
    ])}</tbody></table></div></div>"""

    def gauge(frac, mark=None):
        frac = max(0.0, min(1.0, frac))
        mk = "" if mark is None else f'<b style="left:{max(0, min(100, mark * 100)):.1f}%"></b>'
        return f'<div class="gauge"><i style="width:{frac * 100:.1f}%"></i>{mk}</div>'
    P_ = O["eth"]
    lv = [("Lending liquidation", O["liq_px"], "red"), ("Unwind valve", O["valve_px"], "amb"), ("Rebalance ↓", O["band_lo"], ""),
          ("ETH now", P_, "now"), ("Rebalance ↑", O["band_hi"], ""), ("HL stop", O["hl_stop_px"], "amb"), ("HL liquidation", O["hl_liq_px"], "red")]
    lvl = '<div class="lvl">' + "".join(f'<div class="{c}">{k}<b>{num(v, 0)}</b>{pct((v / P_ - 1) * 100) if c != "now" else "live"}</div>' for k, v, c in lv) + "</div>"
    b0 = O["boros"][0] if O["boros"] else None
    boros_txt = (f"<b>Boros fixed funding: {b0['apr'] * 100:.2f}% to {b0['market']}</b> ({b0['days']} days) vs 30-day realised {O['f30']:.2f}%. "
                 + ("Rule: lock (short YU) only when the fixed rate beats the trailing 30-day funding. "
                    + ('<span class="pill on">Lock: fixed is richer</span>' if O["boros_lock"] else '<span class="pill off">Stay floating</span>'))
                 + (f" Next: {O['boros'][1]['apr'] * 100:.2f}% to {O['boros'][1]['market']}." if len(O["boros"]) > 1 else "")) if b0 else "<b>Boros</b>: no live quote."
    ind = f"""
<h2>Indicators we are waiting on</h2>
<div class="panel">
<p><b>ETH price levels that make the book act</b>: transfers at the next 2% move from the last rebalance price ({num(O['p_ref'], 2)}); the unwind valve and the HL stop are intra-minute stops; the liquidation levels are what they protect.</p>
{lvl}
<p><b>LTV {O['ltv'] * 100:.1f}%</b> — the unwind sells looped wstETH at {B['em_ltv'] * 100:.1f}% (ETH {num(O['valve_px'], 0)}, {pct((O['valve_px'] / P_ - 1) * 100)}); liquidation at {B['lt'] * 100:.0f}% (ETH {num(O['liq_px'], 0)}). Normal transfers keep it near {LTV:.0%}.</p>
{gauge(O['ltv'] / B['lt'], B['em_ltv'] / B['lt'])}
<p><b>HL leverage {O['lev']:.1f}×</b> — the reduce-only stop buys back short at {B['em_lev']:.1f}× (ETH {num(O['hl_stop_px'], 0)}, {pct((O['hl_stop_px'] / P_ - 1) * 100)}); HL liquidates near 50× (ETH {num(O['hl_liq_px'], 0)}).</p>
{gauge(O['lev'] / 50, B['em_lev'] / 50)}
<p><b>HL ETH funding, 30 days: {O['f30']:.2f}% APR</b> (7 days {O['f7']:.2f}%, now {O['f_now']:.2f}%). The looped part pays for itself above {O['f_be_loop']:.2f}% (borrow {O['borrow']:.2f}% − staking {O['stake']:.2f}%); the book runs at a 25% a year pace above <b>{O['f_25']:.1f}%</b>. Below the first line, cut the loop toward 1× (wstETH + short, no borrow).</p>
{gauge(O['f30'] / max(O['f_25'] * 1.25, 1), O['f_25'] / max(O['f_25'] * 1.25, 1))}
<p><b>USDC borrow {O['borrow']:.2f}% vs staking {O['stake']:.2f}%</b> — Compound Arbitrum{f", utilisation {O.get('util_now', 0) * 100:.0f}%" if 'util_now' in O else ''}. A borrow spike (the curve steepens above 90% utilisation) is the second thing that turns the carry negative; Morpho or Aave are the fallback lenders.</p>
<p>{boros_txt}</p>
</div>"""
    prow = ""
    for k in ("MTD", "QTD", "YTD", "Inception"):
        p = P[k]
        if p is None:
            continue
        prow += (f'<tr><td>{p["label"]}</td><td class="{cls(p["total"])}"><b>{usd(p["total"], 0, True)}</b></td><td class="{cls(p["pct"])}">{pct(p["pct"], 2)}</td>'
                 f'<td class="pos">{usd(p["funding"], 0, True)}</td><td class="pos">{usd(p["staking"], 0, True)}</td><td class="neg">{usd(p["borrow"], 0, True)}</td>'
                 f'<td class="neg">{usd(p["costs"], 0, True)}</td><td class="{cls(p["total"] - p["funding"] - p["staking"] - p["borrow"] - p["costs"])}">{usd(p["total"] - p["funding"] - p["staking"] - p["borrow"] - p["costs"], 0, True)}</td></tr>')
    perf = f"""
<h2>Performance</h2>
<div class="panel tscroll"><table><thead><tr><th>Period</th><th>Total</th><th>% of account at start</th><th>HL funding</th><th>Staking</th><th>USDC borrow</th><th>Costs</th><th>Unwinds, other</th></tr></thead><tbody>{prow}</tbody></table>
<p class="note">Model book, same rules and data as the full report, marked {marked:%Y-%m-%d %H:%M} UTC (last 1-minute candle). Percentages are of the account at the start of each period (the book compounds). Not a live account.</p></div>"""
    Y = H[(H.index.year == marked.year)]
    Y = Y[(Y.index.hour == 0) | (Y.index == Y.index[-1])]
    y0 = H.loc[:f"{yr}-01-01"].iloc[-1]
    cum = dict(t=[f"{t:%Y-%m-%d}" for t in Y.index], tot=[round(v - y0.wealth) for v in Y.wealth],
               f=[round(v - y0.funding) for v in Y.funding], s=[round(v - y0.staking) for v in Y.staking],
               b=[round(-(v - y0.borrow)) for v in Y.borrow], c=[round(-(v - y0.costs)) for v in Y.costs])
    js = CHART_JS + "const YC=" + json.dumps(cum) + ";" + """
new Chart(document.getElementById('ytd'),{type:'line',data:{labels:YC.t,datasets:[{label:'Total',data:YC.tot,borderColor:INK,borderWidth:2.2,pointRadius:0},{label:'HL funding',data:YC.f,borderColor:A,borderWidth:1.4,pointRadius:0},{label:'Staking',data:YC.s,borderColor:C,borderWidth:1.4,pointRadius:0},{label:'USDC borrow',data:YC.b,borderColor:Bc,borderWidth:1.4,pointRadius:0},{label:'Costs',data:YC.c,borderColor:GR,borderWidth:1.4,pointRadius:0}]},options:leg(base(kf,usd))});
"""
    last7 = T[T.time >= marked - pd.Timedelta(days=7)]
    q0 = pd.Timestamp(P["QTD"]["start"], tz="UTC") if P["QTD"] else marked - pd.Timedelta(days=90)
    TQ = T[(T.time >= q0) & (T.kind != "open")]
    qc = TQ.kind.value_counts()
    qsum = " · ".join(f"{int(v)} × {esc(k)}" for k, v in qc.items())
    vy = T[(T.time.dt.year == marked.year) & (T.kind.str.startswith("valve") | T.kind.str.contains("liquidation"))]
    trades = (f'<h2>Trades in the last 7 days</h2><div class="panel tscroll tall"><table>{TRADE_HEAD}<tbody>{trade_rows(last7)}</tbody></table>'
              f'<p class="note">This quarter: {qsum or "no trades"}. Unwinds and liquidations in {yr}: {len(vy) if len(vy) else "none"}.'
              f' Every trade since the start: <a href="{BASE}trades.csv">trades.csv</a>; the full report explains each kind.</p></div>')
    nxt = f"""
<h2>What's next</h2>
<ul>
<li>ETH closes a minute below {num(O['band_lo'], 0)}: withdraw HL profit by CCTP and repay Compound (LTV back to {LTV:.0%}). Above {num(O['band_hi'], 0)}: borrow USDC and top up HL margin (back to {HLX:.0f}×).</li>
<li>Oracle ETH at {num(O['valve_px'], 0)}: the unwind sells looped wstETH and buys back the matching short in the same minute. HL mark at {num(O['hl_stop_px'], 0)}: the reduce-only stop buys back short.</li>
<li>If the loop drifts 3% above target (after a rally) it is trimmed; 10% below (after an unwind) it is rebuilt once no transfer is in flight.</li>
<li>Watch HL 30-day funding against {O['f_25']:.1f}% (25% pace) and {O['f_be_loop']:.2f}% (loop break-even); watch Boros for a fixed rate above the 30-day realised.</li>
<li>This page is re-marked when the data is refreshed (python3 site/build_site.py, then site/deploy_site.py).</li>
</ul>"""
    body = (head(f"{NAME} — what is on now — ZembiHF", SUB) + '<body><div class="wrap">' + nav("status") + f"<h1>{NAME} — what is on now</h1><p class=\"lede\">{lede}</p>" + tl
            + pos + ind + perf + f'<div class="panel"><div class="chart"><canvas id="ytd" aria-label="Cumulative profit this year by source"></canvas></div><p class="note">Cumulative profit in {yr} by source, daily.</p></div>'
            + trades + nxt + f'<p class="note">Live inputs: {", ".join(O["live_src"]) or "none (file data)"}. Funding through {O["fund_asof"]:%Y-%m-%d %H:%M} UTC.</p>'
            + f"<script>{js}</script>" + tail())
    signal = (f"ON {lam:.2f}× · LTV {O['ltv'] * 100:.1f}% · HL {O['lev']:.1f}× · rebalance at {num(O['band_lo'], 0)}/{num(O['band_hi'], 0)}"
              f" · unwind {num(O['valve_px'], 0)} · HL stop {num(O['hl_stop_px'], 0)} · funding 30d {O['f30']:.1f}%")
    return body, signal


def main():
    topup()
    L = live()
    B = make_book()
    V = venue_tables()
    O = outlook(B, L)
    d = os.path.join(OUT, "Strategies", "LoopedBasis")
    os.makedirs(os.path.join(d, "status"), exist_ok=True)
    open(os.path.join(d, "index.html"), "w").write(full_page(B, V, O))
    st, signal = status_page(B, O)
    open(os.path.join(d, "status", "index.html"), "w").write(st)
    T = B["T"]
    T.assign(time=T.time.dt.strftime("%Y-%m-%d %H:%M"), usd=T.usd.round(2), eth=T.eth.round(4), eth_price=T.eth_price.round(2),
             ltv_after=T.ltv_after.round(4), hl_lev_after=T.hl_lev_after.round(3)).to_csv(os.path.join(d, "trades.csv"), index=False)
    S, P = B["S"], B["periods"]
    card = dict(ytd=P["YTD"]["pct"], qtd=P["QTD"]["pct"], mtd=P["MTD"]["pct"] if P["MTD"] else 0.0, year=str(B["marked"].year),
                marked=str(B["marked"].date()), signal=signal, per_year=S["cagr"], last12=S["last12"], sharpe=S["sharpe"],
                maxdd=S["maxdd"], liqs=int(S["liqs"]), lev=B["lam"], start=S["start"], end=str(B["marked"].date()), account=CAP)
    json.dump(card, open(os.path.join(OUT, "desk_card.json"), "w"), indent=1)
    json.dump(dict(status="awaiting", signal=dict(text=signal, as_of=str(B["marked"].date()))), open(os.path.join(OUT, "desk_entry.json"), "w"), indent=1)
    book = dict(card=card, periods=P, stats=S, inputs=B["inputs"], variants=B["var"], yearly=B["yearly"],
                outlook={k: (str(v) if isinstance(v, (dt.date, dt.datetime, pd.Timestamp)) else v) for k, v in O.items() if k != "boros"},
                boros=[{**b, "maturity": str(b["maturity"])} for b in O["boros"]])
    json.dump(book, open(os.path.join(OUT, "book.json"), "w"), indent=1,
              default=lambda o: None if (isinstance(o, float) and np.isnan(o)) else (o.item() if hasattr(o, "item") else str(o)))
    print("built", OUT, "| YTD", pct(card["ytd"]), "QTD", pct(card["qtd"]), "MTD", pct(card["mtd"]), "| per year", pct(card["per_year"]),
          "| last 12m", pct(card["last12"]), "| signal:", signal)


if __name__ == "__main__":
    main()
