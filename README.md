# Delta-neutral ETH carry: Hyperliquid short + Compound wstETH loop (+ optional Boros fixed funding)

A backtested strategy that:
- **shorts ETH perps on Hyperliquid (HL)**, collecting funding (shorts are paid while funding is positive);
- **holds the matching long as a wstETH loop on Compound III**: wstETH collateral, borrow USDC, buy more wstETH;
- **moves USDC between the two venues quickly** so that neither leg gets liquidated;
- optionally **fixes the HL funding rate on Pendle Boros**.

Data window: 2023-05-12 to 2026-12-08, hourly. All of the data is real and public: HL funding,
ETH price, Lido yield, Compound borrow rates read on-chain, and Boros implied rates.

![equity](results/equity_curves.png)

---

## TL;DR: conclusions and how to use them

| # | Conclusion | What to do with it |
|---|---|---|
| 1 | **The carry is real and persistent.** Base loop (LTV 60%, HL 3x): **+16.3%/yr** over 3.6 years with no liquidations. Since Aug 2023 the max drawdown is only **-0.7%**. | Run the base settings. Expect **~6-8%/yr in today's regime** (last 12 months: 6.7%), not the 2024 numbers (29%). |
| 2 | **Returns depend on the regime.** 2024 made 29% because funding averaged ~25% APR. 2025 made 9.9% and 2026 makes ~6.4%. | Size up when 30-day HL funding is well above the USDC borrow rate. When funding < borrow, the loop adds nothing: run LTV 0-30%. |
| 3 | **Speed of transfers matters more than leverage.** With 1h reaction the base case never liquidates. With **4h or more** it gets liquidated once (Aug-5-2024 crash) and CAGR halves. | Automate it. Use a bot or alerts that act within **1 hour**, ideally minutes. Keep the long leg on **Arbitrum**, where HL's bridge lives (deposit ~1 min, withdraw ~3-5 min, $1). |
| 4 | **Hourly checks (section 4):** LTV ≤ 60% and HL ≤ 3-4x is the safe zone; LTV 65-70% gets liquidated 1-2 times. **With 10-minute transfers and rebalancing every 2% ETH move (section 5):** up to **1.7x total** is safe (65% LTV / 4x HL, 21% CAGR). **2.0x** (70% / 5x) survived 3.3 years at **25% CAGR**, but with only 1-4% to spare. **Above 2x**, liquidations depend on luck. | Run **65% / 4x (1.7x)** with a bot that rebalances on every 2-3% move. Treat **2x as the hard ceiling**, not a target, unless the instant unwind is automated (row 8, section 8). |
| 5 | **Boros fixed funding is priced fairly**: locked rates ≈ realised funding (+0.1pp average over 14 finished contracts). Fixing 100% gave up ~0.8pp/yr of return and cut volatility ~40%. Fixing *only when Boros > trailing 30-day funding* matched floating (7.3% vs 7.2%). | Use Boros **tactically**. Lock (short YU) when the implied rate is rich vs recent funding, or when funding looks set to collapse (Jan-Apr 2026: +3.5 to +5.3pp). Today Jan-27 is at **6.3%** vs 30-day realised 4.1% and 1-year 6.0%. Locking now is reasonable. |
| 6 | **Fixed costs kill small accounts on mainnet.** $10k pays **8.8%/yr** in costs at $15/rebalance. On Arbitrum at ~$3 it pays 2.6%. | Below ~$50k use **Arbitrum Compound**; it also had slightly cheaper USDC borrow (3.7% vs 4.0% over the last 30 days). |
| 7 | **Negative funding is the main non-liquidation risk.** May 2023, when HL was new, funding hit -127% APR for a month and caused the -10% drawdown. | Watch 7-day funding. If it is negative, reduce size or lock on Boros. A "carry filter" (de-lever when 7-day carry < 0) cut max drawdown from -10% to -6.4% for the same CAGR. |
| 8 | **The instant unwind lifts the safe leverage to 2.67x.** Only the looped part is leveraged, and it can be unwound in one transaction (sell looped wstETH, repay, buy back the same short) with no transfer. Compound Arbitrum, LTV 75% / HL 8x, 1-minute CCTP transfers: **+32.6%/yr since Aug 2023, max DD −2.0%, 0 liquidations**; still 0 with raw Binance wicks or 10-minute transfers. Valve off: 1 liquidation. | Run **Looped Basis** (section 8) **only with the unwind automated**: a flash-loan "repay with collateral" bot at LTV 81.5% plus an HL reduce-only stop at ~17.6x. Without automation, run 2x (70%/5x, +25.6%/yr). |
| 9 | **The lender sets the ceiling and the damage.** Compound III (85-86%) and Morpho Blue (86%) allow 75% LTV; Aave (79-82%) caps it near 70%, which costs ~2-4 points a year; HyperLend has no wstETH. If the unwind fails, one liquidation costs ~45-59% of capital on Compound III, ~20-26% on Morpho, ~11-16% on Aave and 2-11% on Fluid. | With the unwind automated, use **Compound III Arbitrum** (longest history, cheap CCTP, 8k wstETH cap). If you rely less on the unwind, prefer **Aave at 70%** (partial liquidations). Spread size across two lenders. |
| 10 | **25%/yr is history, not today.** 2023 +25.5%, 2024 +55.0%, 2025 +16.3%, 2026 +12.8%. Last 12 months: +14.4%. At current rates 25% needs ~6-7x, while ~2.9x is the ceiling. **Reinvesting beats monthly profit-taking** (+32.6% vs +22.3%/yr). | Expect ~12-15%/yr in today's regime. Scale up when 30-day HL funding is above ~10% APR (the status page shows it), and lock Boros when its fixed rate is above the 30-day realised rate. Reinvest. |

**One-line verdict:** this structure turns ETH funding + staking − USDC borrow into a ~6-8% (today) to
15-30% (bull funding) USD yield with near-zero ETH exposure. Its profitability comes from leverage
discipline and fast transfers. Fixing funding on Boros is an insurance choice, not a free lunch.

---

## 1. How the strategy works

```
               ┌──────────── Compound III cUSDCv3 (Arbitrum or Ethereum) ───────────┐
 capital ──►   │ wstETH collateral (long ETH + ~2.6% staking)   borrow USDC @ ~3.7%  │
               └────────────────▲───────────────────────────────┬────────────────────┘
                                │ ETH ↓: HL profit → repay debt  │ ETH ↑: borrow more → HL margin
               ┌────────────────┴───────────────────────────────▼────────────────────┐
               │ Hyperliquid: short ETH-PERP, same ETH size    funding +4…+25%/yr     │
               └──────────────────────────────── optional: Boros short-YU (fix it) ───┘
```

Per $1 of hedged notional you earn `funding + staking − LTV × borrow`. Capital needed per $1 of
notional is `(1 − LTV) + 1/HL_leverage`.

**Base case: $100k, LTV 60%, HL 3x.** Notional = 100k / (0.4 + 0.333) = **$136k**.
- Compound: 96.6 wstETH-equivalent at $1,412 = $136k collateral, $82k USDC debt, $54.5k equity.
- HL: short 96.6 ETH, $45.5k margin.
- Liquidation distance: Compound liquidates at LTV 86%, which is ETH **-30%**. HL at 3x liquidates around ETH **+30%**. Rebalancing every ±8% keeps both far away.

The loop adds return only when `funding + staking > borrow` on the borrowed part. Over the last
year that was 6.0 + 2.6 − 3.7 ≈ +4.9% on the extra notional. It is thin, so the loop adds ~1.5pp/yr
today against 5-10pp/yr in 2024.

### Compound parameters (read on-chain 2026-12-08)

| market | wstETH borrow CF | liquidation CF | liquidation penalty | wstETH supply cap |
|---|---|---|---|---|
| Ethereum cUSDCv3 `0xc3d6…cdc3` | 82% | 86% | 9% (whole position absorbed) | 75,000 |
| Arbitrum cUSDCv3 `0x9c4e…58bf` | 80% | 85% | 10% | 8,000 |

Both markets price wstETH with a "wstETH / USD CAPO" feed (checked on-chain). CAPO multiplies
ETH/USD by the capped wstETH exchange rate, so a market stETH depeg does not liquidate you. A Compound III liquidation ("absorb") seizes **all** collateral, so
avoiding it is the whole game.

## 2. Rebalancing playbook ("quick transfer between accounts")

The backtest rebalances when ETH moves **±8%** from the last rebalance, every 30 days, or when hedge
drift exceeds 3%. Each rebalance resets both legs to the targets:

| ETH moves | Compound | Hyperliquid | Transfer |
|---|---|---|---|
| **Up** +8% | LTV falls (~55%), so there is spare borrow capacity | Short loses, leverage rises (~4.3x) | **Borrow USDC → bridge to HL margin.** On Arbitrum this is one chain: borrow, then deposit to the HL bridge (~1 min). |
| **Down** −8% | LTV rises (~65%) | Short gains, leverage falls (~2.2x) | **Withdraw HL profit (~3-5 min, $1) → repay USDC debt.** |

In both cases also resize the trade slightly: sell/buy a little wstETH and close/add a little
short, to keep total leverage constant.

Speed matters (from `results/latency_band_stress.csv`):

| Base (LTV 60%, 3x), band 8% | 0h lag | 1h | 4h | 12h | 24h |
|---|---|---|---|---|---|
| CAGR | 16.4% | 16.3% | 8.6% | 11.4% | 4.3% |
| liquidations | 0 | 0 | 1 | 1 | 2 |
| worst Compound LTV | 74% | 82% | 87% | 93% | 90% |

The worst hourly wicks in the sample were ETH **−16.5%** (2024-08-05 01:00 UTC), −15% (2025-02-03)
and −11% / +13% in the same hour (2025-10-10). Plan for a 15% move inside one hour.

**Practical setup:**
- Use the same wallet on Arbitrum for Compound and the HL bridge.
- Keep a small USDC float (~2-3% of notional) as an emergency top-up for either side.
- Set alerts or a bot at LTV > 68% and HL leverage > 4.5x.
- Use HL maker orders to cut the 4.5bp taker fee.

## 3. Fixing the funding rate: Pendle Boros

You can fix the funding. [Pendle Boros](https://boros.pendle.finance) lists **Hyperliquid ETH
funding-rate markets**: monthly maturities, settled hourly against HL's own funding.
- **How to fix:** take **short YU** with the same ETH notional as your HL short. You then receive
  the fixed rate and pay HL floating, so your net funding becomes fixed.
  [Docs](https://docs.pendle.finance/boros-academy/advanced-strategies/fixed-funding-rates-receivables).
- **Current markets:** HYPERLIQUID-ETH-25DEC2026 at 7.3% and **29JAN2027 at 6.3%** (2026-12-08). Collateral is ETH (WETH on Arbitrum).
- **Fees:** taker 0.05% × years to maturity, settlement 0.1%/yr. Initial margin is ≈0.7% of notional for ~50 days.
- **Capacity:** Dec OI 7.1k ETH (soft cap 14k). Jan is thin (652 ETH OI, no 24h volume).
- **Alternative:** Rho X also lists HL ETH funding futures (USDC/USDT collateral). Liquidity not verified.
- **Hyperliquid itself** has no fixed-rate product.

Backtest (2025-09-10 to 2026-12-08, the whole life of Boros HL markets). The model assumes a
0.3pp spread to cross the book and 3% of notional parked as margin:

| Base loop | CAGR | vol | Sharpe |
|---|---|---|---|
| floating | 7.2% | 0.5% | 14.3 |
| 50% fixed every month | 6.8% | 0.3% | 19.4 |
| 100% fixed every month | 6.4% | 0.3% | 21.9 |
| 100% fixed *only when Boros > trailing-30d funding* | **7.3%** | 0.4% | 18.2 |

![boros](results/boros_fixed_vs_realised.png)

Only funding can be fixed this way. The Compound USDC borrow rate stays floating, though it tracks
funding loosely: both rise in bull markets.

## 4. Backtest results

![carry](results/carry_components.png)

### Headline: Ethereum Compound rates, $100k, band 8%, 1h latency

| Strategy | CAGR | max DD | liquidations | worst LTV / HL lev | funding | staking | borrow | costs |
|---|---|---|---|---|---|---|---|---|
| A Unlevered hedge (wstETH + HL short, no borrow) | 11.4% | −5.4% | 0 | – / 9.2x | +11.7% | +2.8% | 0 | −1.3% |
| B Conservative loop (LTV 50%, 2.5x) | 13.8% | −8.1% | 0 | 69% / 6.1x | +18.1% | +4.3% | −4.5% | −1.5% |
| **C Base loop (LTV 60%, 3x)** | **16.3%** | −10.0% | 0 | 82% / 9.2x | +23.3% | +5.5% | −7.0% | −1.8% |
| D Aggressive loop (LTV 70%, 4x) | 13.2% | −13.3% | 2 | 96% / 25x | +30.4% | +7.0% | −10.4% | −2.1% (−10.9% liq.) |
| E Base + carry filter | 16.2% | **−6.4%** | 0 | 82% / 11x | +24.4% | +5.3% | −6.3% | −3.6% |

How to read the table:
- Income columns are average yearly contributions in % of starting capital.
- The −10% drawdown in A-E is the May-2023 negative-funding episode. From Aug 2023 onward the base case's max drawdown is −0.7%.
- With **Arbitrum** borrow rates and L2 gas, the base case earned 18.3% vs 17.5% for Ethereum over the same window.

Calendar years (2023 and 2026 are partial):

| year | Unlevered | Base | Aggressive | Base + filter |
|---|---|---|---|---|
| 2023 (from May) | 8.8% | 13.6% | 17.8% | 16.7% |
| 2024 | 19.7% | **29.2%** | 23.2% | 27.6% |
| 2025 | 7.6% | 9.9% | −0.7% | 9.2% |
| 2026 (to Dec 8) | 5.1% | 6.4% | 7.9% | 5.1% |

Last 12 months: Unlevered 5.3%, Conservative 5.8%, **Base 6.7%**, Aggressive 8.4% (no
liquidation, but 83% worst LTV). For reference, plain USDC supply on Compound is ~2.2%.

### Leverage grid

![grid](results/grid_heatmap.png)

![risk](results/risk_path.png)

Full tables are in [`results/summary.md`](results/summary.md) and the CSVs in `results/`.

## 5. Faster transfers: how far can leverage go? (1-minute backtest)

**Question:** if USDC moves between Compound and Hyperliquid in **10 minutes**, and a bot re-splits
the money after every small ETH move, can total leverage go above 2x?

**Engine:** `src/backtest_minute.py` (numba). It runs on 1.74M one-minute bars from 2023-08-17 to
2026-12-07, with Arbitrum Compound (liquidation at 85%, 10% penalty) and Arbitrum borrow rates.
- **Funds are really in flight.** When ETH rises, USDC is borrowed now and lands on HL margin 10
  minutes later. When ETH falls, USDC leaves HL now ($1 fee) and repays debt 10 minutes later.
  While in transit it protects neither leg.
- **Liquidations** are checked on every minute's high/low.
- **Rebalancing:** every ±1/2/3% ETH move the equity is re-split. The position is shrunk at once
  when total leverage is 3% over target. It is grown back only when no transfer is in flight.
- **Optional "valve":** instant de-leverage that needs no transfer. Sell wstETH, repay, and buy back
  the same ETH on HL, at the close of the minute when LTV or HL leverage passes the halfway point to
  liquidation.
- **Check against the hourly engine:** with instant transfers and the old rules it reproduces the
  hourly result (18.2% vs 18.3%).

**The constraint is the size of the worst moves, not transfer speed.** Worst ETH moves in the
sample (Binance 1m):

| window | worst drop | worst rise |
|---|---|---|
| 1 minute | −9.9% (2025-02-03 02:07) | +12.4% (2025-10-10 21:56) |
| 10 minutes | −16.8% (2025-02-03) | +15.4% (2025-10-10) |
| 60 minutes | −25.0% | +25.5% |

Each leg needs a buffer bigger than the move that can happen before the money arrives. A 12% candle
inside one minute can't be outrun by any transfer.

![equity 10min](results/minute/equity_10min.png)

Results with 10-minute transfers and a 2% band, $100k. "Cushion" is the extra ETH move that
would still have been needed for a liquidation at the single worst minute of the 3.3 years:

| setting (LTV / HL lev) | total lev | CAGR | last 12m | liquidations | Compound cushion | HL cushion |
|---|---|---|---|---|---|---|
| 60% / 3x | 1.36x | 17.4% | 7.1% | 0 | 13% | 16% |
| **65% / 4x** | **1.67x** | **21.2%** | **8.6%** | **0** | **6.5%** | **8.5%** |
| 70% / 5x | 2.0x | 25.4% | 10.1% | 0 | **1.1%** | 3.8% |
| 72% / 6x + valve | 2.24x | 18.4% | 11.2% | 1 (HL, Oct-2025) | 2% | 0 |
| 75% / 8x + valve | 2.67x | 5.2% | 10.9% | 3 (Feb-2025, Oct-2025) | – | – |

![heatmap](results/minute/heatmap_10min_with_valve.png)

What this means:
- **Yes, fast transfers raise the safe leverage**, from ~1.36x (hourly checks, ±8% band) to
  **~1.7x** with real margin to spare. 2.0x survived the whole sample with zero liquidations, at
  25.4%/yr (10.1% over the last 12 months).
- **2x is the ceiling, not a target.** At 2x the Aug-5-2024 crash (ETH −16% in 5 minutes) took
  Compound LTV to 84% against 85% liquidation. The Feb-3-2025 and Oct-10-2025 rebounds took HL to
  16-31x. Another wick 1-2% bigger would
  have cost ~10% of collateral (Compound) or the whole HL margin.
- **Above 2x, survival is luck.** 2.3x got liquidated at 5- and 10-minute transfer times but not at
  1 or 30 minutes. 2.7x was liquidated in every variant. The grid is non-monotonic beyond 2x (7x
  worse than 8x, for example), which shows these cells are timing coincidences, not edges.
- **The valve barely changes the 10-minute result**, because the killer moves happen inside one
  minute. It is still worth having, because it replaces transfer speed: at 2x with the valve, even
  **4-hour** transfers stayed liquidation-free (23.6%). Without it, 30-minute transfers already
  produced 3 liquidations.
- **Constant transferring costs money.** A 2% band means ~890 transfers/yr; the HL $1 withdrawal fee
  dominates. Costs run 1.9-2.7%/yr at $100k, ~4-5% at $25k and ~1.2-2.1% at $1M.
  - A **3% band** halves the transfer count (~410/yr) at slightly higher CAGR, but leaves a thinner
    HL cushion (5.6% vs 8.5% at 65%/4x).
  - A **1% band** costs too much: ~3,200 transfers/yr, about 4%/yr in costs.

**How to use it:**
- Run **65% LTV / 4x HL** (≈1.7x total, ~8-9%/yr today).
- Use a bot with three rules:
  1. On every 2-3% ETH move, re-split USDC between the venues.
  2. Shrink both legs immediately if total leverage is >3% over target.
  3. Fire the instant valve at LTV 75% or HL ~7.5x.
- Use 2x only with capital you accept losing 10-20% of in a once-a-year wick.

## 6. Model and assumptions (and what they leave out)

- **Prices:** Binance ETH/USDT 1h OHLC stand in for the HL oracle and Chainlink. Liquidations are checked against the **hourly high/low** before any rebalance can react. Spot wicks are deeper than Chainlink's, so this is conservative for Compound.
- **Funding:** HL hourly `fundingHistory`, paid on the hourly close. 1.8% of missing hours are forward-filled.
- **Staking:** Lido stETH APY, daily, from DefiLlama.
- **Borrow:** Compound III USDC `getBorrowRate(getUtilization())` via archive `eth_call`, Ethereum and Arbitrum. Sections 1-5 used one read at 00:00 UTC a day. The data files now hold the **average of 4 reads a day (03/09/15/21 UTC)**, which section 8 uses, because Aave Ethereum spikes at midnight (Compound changed by <0.1pp). **COMP rewards are excluded.**
- **Liquidations:**
  - Compound absorb takes all collateral at 91% of its value at the 86% LTV trigger.
  - HL liquidation happens at 2% maintenance margin, and **all remaining margin is assumed lost**.
  - After a liquidation, the position is rebuilt at the bar close.
- **Costs per rebalance:**
  - swaps: 5bp on wstETH traded;
  - HL: 4.5bp taker on the short resized;
  - transfers: 1bp on USDC moved;
  - fixed: **$15** (gas + $1 HL withdrawal). The L2 runs use $3.
  - Entry and exit costs are included.
- **Not modelled:**
  - stETH/ETH market depeg (it only matters if you must sell wstETH in a depeg);
  - smart-contract, oracle and bridge risk, or an HL outage;
  - Compound wstETH supply cap (8k on Arbitrum is fine for retail size);
  - HL funding-cap changes;
  - taxes;
  - the small ETH delta of Boros' ETH margin.
- **Boros:** fixed rate = daily mark APR of the nearest maturity at least 20 days out, minus a 0.3pp spread, then held to maturity and rolled. The notional is set at entry. Settlements in ETH are converted at spot.

## 7. Reproduce

```bash
pip install -r requirements.txt
python src/fetch_data.py          # downloads everything into data/ (Compound via public archive RPCs, slow)
python src/run_backtests.py       # writes results/*.csv, *.png, summary.md
python src/fetch_data.py --minute # 1-minute ETH prices (~1 min download, not committed)
python src/run_minute.py          # 10-minute-transfer leverage study -> results/minute/
python src/fetch_data.py --aave    # Aave v3 USDC borrow rates (Arbitrum, Ethereum), 4 reads a day
python src/fetch_data.py --morpho  # Morpho Blue wstETH/USDC (Ethereum, Base, Arbitrum) + HyperLend USDC
python src/run_venues.py           # section 8: lenders, valve, 25%, reinvest -> results/venues/
python site/build_site.py          # Looped Basis pages -> results/site/ (tops up candles + funding, live HL/Compound/Boros)
python site/deploy_site.py         # publish to zembihf.xyz (boto3, AWS_Key/AWS_Pass; --dry-run first)
```

Use `src/backtest.py::Params` to try other settings (LTV, HL leverage, band, latency, costs,
`boros_frac`, `boros_rule`, `adaptive`). Data snapshots up to 2026-12-08 are committed in `data/`.

## 8. Looped Basis: the instant unwind, other lenders, 25%/yr and reinvesting (1-minute engine v2)

Engine: `src/backtest_venues.py` (numba, 1-minute bars). Study: `src/run_venues.py` → [`results/venues/summary_venues.md`](results/venues/summary_venues.md).
What changed against section 5:
- **Transfers by Circle CCTP fast transfer (~1 minute)** between Arbitrum and HyperCore, instead of 10 minutes.
- **The unwind is an intra-minute stop**, not a trade at the minute's close. It fills 1% worse than the trigger plus 50bp DEX impact. It unwinds back to the target, not 15 points below it.
- **Oracle wicks are calibrated.** Compound and Aave read Chainlink, which saw about 25% of Binance's 1-minute down-wicks and 50% of the up-wicks in the three crashes checked. Every result is re-run with raw Binance wicks as a stress.
- **Each lender's own liquidation rule** (Compound absorb, Aave/Spark/HyperLend 50% close factor, Morpho full + LIF, Fluid back to threshold) and its own USDC borrow-rate history.
- **Borrow rates are the average of 4 reads a day** (03/09/15/21 UTC). Aave Ethereum's rate jumps to ~14% at 00:00 UTC, so midnight snapshots overstated it.

### 8.1 Only the looped part is leveraged: the instant unwind

With $100k, LTV 75% and HL 8x (total 2.67x):

| piece | $ | where it comes from |
|---|---|---|
| wstETH bought with your own money ("first collateral") | 100k | your capital |
| wstETH bought with borrowed USDC (the loop) | 167k | borrowed |
| USDC sent to HL as short margin | 33k | borrowed |
| **wstETH total / USDC debt / HL short** | **267k / 200k / 267k** | LTV 200/267 = 75%, HL 267/33 = 8x |

The first $100k is not leveraged. Only the looped $167k is, and the loop can be **unwound in a single
transaction without moving any money between venues**:
1. Sell part of the looped wstETH for USDC (flash-loan style), repay the debt.
2. Buy back the same amount of ETH short on HL.

The hedge stays intact and LTV drops at once. Example: ETH falls 8% and LTV reaches 81.5%. The unwind
sells $64k of wstETH, repays $64k of debt and buys back $64k of short. LTV is back at 75%. You hold
less notional (1.8x) until the HL profit arrives by CCTP and the loop is rebuilt. The HL side has the
same tool: a reduce-only stop on HL's mark price. It buys back short when HL leverage gets too high,
and the same amount of wstETH is sold to repay debt.

The backtest fires the unwind 65% of the way from the target LTV to liquidation (lending side) and from
the target to 50x (HL side). It fills 1% worse than the trigger price and pays another 50bp of DEX
impact plus normal fees. It unwinds back to the target. At 75% LTV that was best, and unwinding
5-10 points deeper only gave up carry. Above 75% LTV the deeper unwind is needed to avoid liquidation,
and returns then end up below the 75% setting.

Why it matters even though the first $100k is your own: **a liquidation sells your collateral, not only
the looped part.** How much it takes depends on the lender, which is what the venue comparison below
is about:

| rule | venues | what a liquidation takes |
|---|---|---|
| absorb | Compound III | **all** collateral; you lose 9-10% of it |
| partial 50% | Aave v3, Spark, HyperLend | half the debt is repaid with a 6-7.2% bonus (15% on HyperLend); about 2.5-3% of collateral lost; 100% if HF < 0.95 |
| full, LIF | Morpho Blue (86% LLTV) | liquidators may repay all of it with a 4.38% bonus; about 3.8% of collateral lost |
| back to LT | Fluid | just enough to return to the threshold, 2.5% penalty on that slice |


### 8.2 The model book: Looped Basis (Compound III Arbitrum, LTV 75%, HL 8x, 2.67x)

$100k on 2023-08-17, reinvesting, marked 2026-12-08:

| | |
|---|---|
| return per year (compounded) | **+32.6%** ($255,053) |
| last 12 months | +14.4% |
| YTD · QTD · MTD | +12.7% · +2.1% · +0.08% |
| largest drawdown | −1.98% (2024-08-04 → 2024-08-10) |
| volatility · Sharpe · Sortino (daily) | 2.8% · 10.0 · 17.7 |
| liquidations · unwinds | 0 · 2.1 a year (on 2024-08-05, 2025-02-03, 2025-10-10) |
| tightest margins | 4.7% more ETH drop to a Compound liquidation, 4.2% more rise to HL's |
| trades | 3,289: 1,499 lending→HL, 1,449 HL→lending, 237 shrinks, 97 grows, 6 unwinds, 1 HL stop(s) |

Calendar years: 2023 +25.5%, 2024 +55.0%, 2025 +16.3%, 2026 +12.8% (2023 from Aug, 2026 to date).

Stress tests (same window):

| variant | per year | max DD | liquidations |
|---|---|---|---|
| base | +32.6% | −2.0% | 0 |
| unwind valve off | +25.3% | −21.0% | 1 |
| oracle sees every Binance wick | +31.7% | −2.1% | 0 |
| transfers take 10 minutes | +29.8% | −3.1% | 0 |
| unwind fills 2% off + 100bp impact | +30.1% | −5.1% | 0 |
| safer 2x (70% / 5x) | +25.6% | −0.8% | 0 |

**Why this differs from section 5** (75%/8x was liquidated 3 times there): there the valve traded at the minute's close
after the wick had already done the damage, and it cut 15 LTV points deep. Here it is a stop that fires inside the
minute, and funds move in ~1 minute. Without the valve the same book is still liquidated once (3 Feb 2025). **The
2.67x result depends on automating both unwind legs**; without that automation, stay at 2x.

### 8.3 Which lender

Same window for all (2024-01-05 to now, the start of Morpho's history), valve on. "Robust" means no liquidation,
both margins ≥3%, and no liquidation with an oracle twice as wick-sensitive.

| lender | 2x (70%/5x) | best robust setting | its CAGR | last 12m | max DD | unwinds/yr |
|---|---|---|---|---|---|---|
| Compound III Arbitrum | +21.4% | 75% / 8x (2.67x) | **+26.5%** | +14.3% | −2.0% | 2.4 |
| Compound III Ethereum | +20.8% | 75% / 8x (2.67x) | **+26.3%** | +12.8% | −2.2% | 1.7 |
| Morpho Blue Ethereum | +22.2% | 75% / 8x (2.67x) | **+28.2%** | +13.1% | −2.2% | 1.7 |
| Aave v3 Arbitrum | +19.7% | 70% / 8x (2.35x) | **+23.0%** | +12.4% | −2.0% | 3.1 |
| Aave v3 Ethereum | +20.7% | 70% / 8x (2.35x) | **+24.3%** | +11.7% | −1.4% | 1.0 |

Last 12 months, every lender (incl. short histories):

| lender | setting | return | max DD |
|---|---|---|---|
| Compound III Arbitrum | 70% / 5x | +10.5% | −0.45% |
| Compound III Arbitrum | 75% / 8x | +13.8% | −0.61% |
| Compound III Ethereum | 70% / 5x | +9.5% | −0.46% |
| Compound III Ethereum | 75% / 8x | +12.3% | −0.62% |
| Aave v3 Arbitrum | 70% / 5x | +10.0% | −0.61% |
| Aave v3 Arbitrum | 70% / 8x | +11.9% | −0.72% |
| Aave v3 Ethereum | 70% / 5x | +9.4% | −0.67% |
| Aave v3 Ethereum | 70% / 8x | +11.2% | −0.80% |
| Morpho Blue Ethereum | 70% / 5x | +9.7% | −0.48% |
| Morpho Blue Ethereum | 75% / 8x | +12.7% | −0.66% |
| Morpho Blue Base | 70% / 5x | +8.7% | −0.51% |
| Morpho Blue Base | 75% / 8x | +11.2% | −0.71% |
| Morpho Blue Arbitrum | 70% / 5x | +10.0% | −0.50% |
| Morpho Blue Arbitrum | 75% / 8x | +13.0% | −0.67% |
| HyperLend | 55% / 5x | +1.8% | −1.38% |
| HyperLend | 60% / 8x | +1.6% | −1.87% |

Valve off, each lender 9 LTV points below its own liquidation threshold, HL 8x, the same Compound-Ethereum rates
for all (Fluid has no public rate history), 2023-08-17 to now. This isolates what a liquidation takes:

| lender | rule | LTV | oracle | per year | max DD | liquidations (lending / HL) | loss per lending liquidation, % of capital |
|---|---|---|---|---|---|---|---|
| Compound III Arbitrum | absorb all | 76% | calibrated | +26.5% | −19.0% | 1 / 0 | 47.5% |
| Compound III Arbitrum | absorb all | 76% | raw Binance wicks | +16.8% | −29.8% | 1 / 1 | 58.9% |
| Compound III Ethereum | absorb all | 77% | calibrated | +28.4% | −16.7% | 1 / 0 | 44.8% |
| Compound III Ethereum | absorb all | 77% | raw Binance wicks | +18.3% | −28.2% | 1 / 1 | 57.1% |
| Aave v3 Arbitrum | partial 50% | 70% | calibrated | +23.8% | −15.5% | 2 / 0 | 11.3% |
| Aave v3 Arbitrum | partial 50% | 70% | raw Binance wicks | +15.8% | −24.7% | 2 / 1 | 15.9% |
| Aave v3 Ethereum | partial 50% | 73% | calibrated | +26.1% | −14.9% | 2 / 0 | 11.0% |
| Aave v3 Ethereum | partial 50% | 73% | raw Binance wicks | +17.2% | −25.1% | 2 / 1 | 16.3% |
| Morpho Blue Ethereum | full, LIF | 77% | calibrated | +24.3% | −25.2% | 2 / 0 | 20.1% |
| Morpho Blue Ethereum | full, LIF | 77% | raw Binance wicks | +14.5% | −35.6% | 2 / 1 | 25.6% |
| Fluid Ethereum | back to LT | 79% | calibrated | +36.1% | −4.0% | 2 / 0 | 2.2% |
| Fluid Ethereum | back to LT | 79% | raw Binance wicks | +22.1% | −25.5% | 2 / 1 | 11.2% |

![frontier](results/venues/venue_frontier.png)
![liq cost](results/venues/liquidation_cost_valve_off.png)

- **Compound III (85-86%) and Morpho Blue (86%)** allow LTV 75%. Aave Arbitrum's 79% threshold caps LTV near 70%.
- **Above 75% LTV returns fall.** At 78-80% normal noise keeps firing the unwind, or a gap gets the book liquidated.
- **With the unwind working, the lender barely matters:** no lender was liquidated. **If the unwind fails, it matters
  a lot.** One liquidation at this leverage cost about half the capital on Compound III, which absorbs all collateral
  and leaves the short unhedged until it is rebuilt. It cost about a fifth on Morpho, a tenth on Aave and a few
  percent on Fluid.
- **Morpho Ethereum** had the best robust return, but only about $4M was free to borrow in Dec 2026.
- **HyperLend** has no wstETH: its collateral is UETH, with no staking yield, a 65% borrow limit and a 15% bonus. It made +1.8% over 12 months, so it is not usable.
- **Fluid** (88%, liquidates only back to the threshold) has the mildest liquidation, but no public rate history.

### 8.4 Is 25% a year doable?

| window | lender | HL funding | staking | borrow | return per 1x notional | leverage needed for 25% |
|---|---|---|---|---|---|---|
| since 2024 | compound_arb | 12.1% | 2.8% | 6.1% | 8.27% | **3.0x** |
| since 2024 | morpho_eth | 12.1% | 2.8% | 5.6% | 8.73% | **2.9x** |
| last 12m | compound_arb | 6.0% | 2.4% | 3.6% | 3.73% | **6.7x** |
| last 12m | morpho_eth | 6.0% | 2.4% | 4.1% | 3.40% | **7.3x** |

![25%](results/venues/yearly_vs_25pct.png)

- **Over the whole backtest: yes** (+32.6%/yr), but only because of 2023-24 funding (~22% APR).
- **In the current regime: no.** The last 12 months made +14.4%. At last-12-month rates 25% would need
  ~6-7x total leverage, and the lending thresholds allow ~2.9x at most.
- **25% comes back when HL ETH funding averages about 10% APR or more** (at today's borrow and staking,
  after costs). The status page tracks this live.

### 8.5 Reinvest or take profit

| lender | setting | profits | per year | profit, % of $100k | cash taken out |
|---|---|---|---|---|---|
| Compound III Arbitrum | 70% / 5x | reinvest | +25.6% | 113% | $0 |
| Compound III Arbitrum | 70% / 5x | take profit monthly | +18.7% | 76% | $76,353 |
| Compound III Arbitrum | 75% / 8x | reinvest | +32.6% | 155% | $0 |
| Compound III Arbitrum | 75% / 8x | take profit monthly | +22.3% | 95% | $94,812 |
| Morpho Blue Ethereum | 70% / 5x | reinvest | +22.2% | 80% | $0 |
| Morpho Blue Ethereum | 70% / 5x | take profit monthly | +17.2% | 59% | $58,877 |
| Morpho Blue Ethereum | 75% / 8x | reinvest | +28.2% | 107% | $0 |
| Morpho Blue Ethereum | 75% / 8x | take profit monthly | +21.0% | 75% | $74,708 |

![reinvest](results/venues/reinvest_vs_takeprofit.png)

Reinvesting is the default. Funding lands as HL margin, and the next transfer moves it into the loop at no
extra cost. Taking profit monthly gives up about a third of the return.

### 8.6 On the website

The model book is published as **Looped Basis** on zembihf.xyz → Strategies → Crypto. It takes the place of
Leveraged Basis (Derive): first tab and card, first card on the home page Strategy Desk.
- `/Strategies/LoopedBasis/` is the full report: logic, rules, charts, risk, lenders, 25%, reinvest, and every unwind. `trades.csv` holds all trades.
- `/Strategies/LoopedBasis/status/` shows what is on now: the position, the ETH levels that trigger transfers, the unwind and the HL stop, funding against break-even and the 25% pace, Boros, YTD/QTD/MTD with attribution, and the last 7 days of trades.

```bash
python3 site/build_site.py          # tops up 1-minute candles + funding, runs the book, live HL/Compound/Boros
python3 site/deploy_site.py --dry-run
python3 site/deploy_site.py         # needs boto3 + AWS_Key/AWS_Pass; backs up every file it overwrites
```
