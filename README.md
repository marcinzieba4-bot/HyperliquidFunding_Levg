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
| 4 | **LTV ≤ 60% and HL ≤ 3-4x is the safe zone.** LTV 65-70% gets liquidated 1-2 times (Aug-2024, Feb-2025 wicks). 75% blows up. HL 5x gets liquidated twice. | Keep **target LTV 50-60%** (liquidation at 86%) and **HL 2.5-3x**. Rebalance when ETH moves **±8%** from the last rebalance. |
| 5 | **Boros fixed funding is priced fairly**: locked rates ≈ realised funding (+0.1pp average over 14 finished contracts). Fixing 100% gave up ~0.8pp/yr of return and cut volatility ~40%. Fixing *only when Boros > trailing 30-day funding* matched floating (7.3% vs 7.2%). | Use Boros **tactically**. Lock (short YU) when the implied rate is rich vs recent funding, or when funding looks set to collapse (Jan-Apr 2026: +3.5 to +5.3pp). Today Jan-27 is at **6.3%** vs 30-day realised 4.1% and 1-year 6.0%. Locking now is reasonable. |
| 6 | **Fixed costs kill small accounts on mainnet.** $10k pays **8.8%/yr** in costs at $15/rebalance. On Arbitrum at ~$3 it pays 2.6%. | Below ~$50k use **Arbitrum Compound**; it also had slightly cheaper USDC borrow (3.7% vs 4.0% over the last 30 days). |
| 7 | **Negative funding is the main non-liquidation risk.** May 2023, when HL was new, funding hit -127% APR for a month and caused the -10% drawdown. | Watch 7-day funding. If it is negative, reduce size or lock on Boros. A "carry filter" (de-lever when 7-day carry < 0) cut max drawdown from -10% to -6.4% for the same CAGR. |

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

## 5. Model and assumptions (and what they leave out)

- **Prices:** Binance ETH/USDT 1h OHLC stand in for the HL oracle and Chainlink. Liquidations are checked against the **hourly high/low** before any rebalance can react. Spot wicks are deeper than Chainlink's, so this is conservative for Compound.
- **Funding:** HL hourly `fundingHistory`, paid on the hourly close. 1.8% of missing hours are forward-filled.
- **Staking:** Lido stETH APY, daily, from DefiLlama.
- **Borrow:** Compound III USDC `getBorrowRate(getUtilization())`, read via archive `eth_call` at 00:00 UTC daily for Ethereum and Arbitrum. **COMP rewards are excluded.**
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

## 6. Reproduce

```bash
pip install -r requirements.txt
python src/fetch_data.py          # downloads everything into data/ (Compound via public archive RPCs, slow)
python src/run_backtests.py       # writes results/*.csv, *.png, summary.md
```

Use `src/backtest.py::Params` to try other settings (LTV, HL leverage, band, latency, costs,
`boros_frac`, `boros_rule`, `adaptive`). Data snapshots up to 2026-12-08 are committed in `data/`.
