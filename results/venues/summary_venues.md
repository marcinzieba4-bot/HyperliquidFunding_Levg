# Lending venues, the unwind valve, 25%/yr and reinvesting (1-minute engine v2)

## 1. Same window for every venue (2024-01-05 .. 2026-12-08), valve on, reinvest

Robust = no liquidation, both cushions >= 3%, and still no liquidation when the oracle is assumed twice as wick-sensitive (k_dn 0.5, k_up 1.0).

### Best robust configuration per venue

| venue        |   ltv |   hl_lev |   total_lev | cagr   | ret_last12m   | max_dd   |   liq_lending |   liq_hl |   valve_per_year | cushion_lending   | cushion_hl   |   stress_liqs | borrow_apr   | costs_apr   | liq_loss_apr   |
|:-------------|------:|---------:|------------:|:-------|:--------------|:---------|--------------:|---------:|-----------------:|:------------------|:-------------|--------------:|:-------------|:------------|:---------------|
| compound_arb |  0.75 |        8 |        2.67 | 26.5%  | 14.3%         | -2.0%    |             0 |        0 |             2.39 | 4.7%              | 4.2%         |             0 | -17.5%       | -5.5%       | -0.0%          |
| compound_eth |  0.75 |        8 |        2.67 | 26.3%  | 12.8%         | -2.2%    |             0 |        0 |             1.71 | 4.8%              | 4.2%         |             0 | -18.7%       | -5.1%       | -0.0%          |
| aave_arb     |  0.7  |        8 |        2.35 | 23.0%  | 12.4%         | -2.0%    |             0 |        0 |             3.07 | 4.6%              | 4.1%         |             0 | -14.9%       | -4.6%       | -0.0%          |
| aave_eth     |  0.7  |        8 |        2.35 | 24.3%  | 11.7%         | -1.4%    |             0 |        0 |             1.02 | 6.0%              | 4.0%         |             0 | -15.0%       | -3.8%       | -0.0%          |
| morpho_eth   |  0.75 |        8 |        2.67 | 28.2%  | 13.1%         | -2.2%    |             0 |        0 |             1.71 | 4.8%              | 4.2%         |             0 | -17.4%       | -5.2%       | -0.0%          |


### All venues at the same 2x (LTV 70%, HL 5x)

| venue        |   ltv |   hl_lev |   total_lev | cagr   | ret_last12m   | max_dd   |   liq_lending |   liq_hl |   valve_per_year | cushion_lending   | cushion_hl   |   stress_liqs | borrow_apr   | costs_apr   | liq_loss_apr   |
|:-------------|------:|---------:|------------:|:-------|:--------------|:---------|--------------:|---------:|-----------------:|:------------------|:-------------|--------------:|:-------------|:------------|:---------------|
| compound_arb |   0.7 |        5 |           2 | 21.4%  | 10.9%         | -0.8%    |             0 |        0 |             0    | 6.8%              | 8.8%         |             0 | -11.3%       | -2.3%       | -0.0%          |
| compound_eth |   0.7 |        5 |           2 | 20.8%  | 9.9%          | -0.9%    |             0 |        0 |             0.34 | 7.6%              | 8.8%         |             0 | -12.0%       | -2.5%       | -0.0%          |
| aave_arb     |   0.7 |        5 |           2 | 19.7%  | 10.4%         | -1.7%    |             0 |        0 |             2.39 | 4.2%              | 8.8%         |             0 | -12.1%       | -3.2%       | -0.0%          |
| aave_eth     |   0.7 |        5 |           2 | 20.7%  | 9.8%          | -1.2%    |             0 |        0 |             0.68 | 6.0%              | 8.8%         |             0 | -12.0%       | -2.6%       | -0.0%          |
| morpho_eth   |   0.7 |        5 |           2 | 22.2%  | 10.1%         | -0.9%    |             0 |        0 |             0    | 8.1%              | 8.8%         |             0 | -11.0%       | -2.3%       | -0.0%          |


## 2. Longer window (2023-08-17 .. now) for venues with history

| venue        |   ltv |   hl_lev |   total_lev | cagr   | ret_last12m   | max_dd   |   liq_lending |   liq_hl |   valve_per_year | cushion_lending   | cushion_hl   |   stress_liqs | borrow_apr   | costs_apr   | liq_loss_apr   |
|:-------------|------:|---------:|------------:|:-------|:--------------|:---------|--------------:|---------:|-----------------:|:------------------|:-------------|--------------:|:-------------|:------------|:---------------|
| compound_arb |  0.7  |        5 |        2    | 25.6%  | 10.9%         | -0.8%    |             0 |        0 |             0    | 6.8%              | 8.8%         |             0 | -12.9%       | -2.4%       | -0.0%          |
| compound_arb |  0.75 |        8 |        2.67 | 32.6%  | 14.4%         | -2.0%    |             0 |        0 |             2.11 | 4.7%              | 4.2%         |             0 | -21.0%       | -6.2%       | -0.0%          |
| compound_eth |  0.7  |        5 |        2    | 24.9%  | 9.9%          | -0.9%    |             0 |        0 |             0.3  | 7.6%              | 8.8%         |             0 | -13.6%       | -2.6%       | -0.0%          |
| compound_eth |  0.75 |        8 |        2.67 | 32.4%  | 12.9%         | -2.2%    |             0 |        0 |             1.51 | 4.8%              | 4.2%         |             0 | -22.4%       | -5.7%       | -0.0%          |
| aave_arb     |  0.7  |        5 |        2    | 23.6%  | 10.4%         | -1.7%    |             0 |        0 |             2.11 | 4.2%              | 8.8%         |             0 | -13.9%       | -3.4%       | -0.0%          |
| aave_arb     |  0.7  |        8 |        2.35 | 27.8%  | 12.4%         | -2.0%    |             0 |        0 |             2.72 | 4.5%              | 4.1%         |             0 | -17.6%       | -5.1%       | -0.0%          |
| aave_eth     |  0.7  |        5 |        2    | 24.7%  | 9.8%          | -1.2%    |             0 |        0 |             0.6  | 6.0%              | 8.8%         |             0 | -13.8%       | -2.8%       | -0.0%          |
| aave_eth     |  0.7  |        8 |        2.35 | 29.2%  | 11.7%         | -1.4%    |             0 |        0 |             0.91 | 6.0%              | 4.0%         |             0 | -17.7%       | -4.2%       | -0.0%          |


## 3. Last 12 months (2025-12-08 .. 2026-12-08), every venue incl. short histories

| venue        |   ltv |   hl_lev |   total_lev | cagr   | max_dd   |   liq_lending |   liq_hl | funding_apr   | staking_apr   | borrow_apr   | costs_apr   |
|:-------------|------:|---------:|------------:|:-------|:---------|--------------:|---------:|:--------------|:--------------|:-------------|:------------|
| compound_arb |  0.7  |        5 |        2    | 10.5%  | -0.5%    |             0 |        0 | 12.3%         | 4.9%          | -5.1%        | -1.7%       |
| compound_arb |  0.75 |        8 |        2.67 | 13.8%  | -0.6%    |             0 |        0 | 16.8%         | 6.6%          | -7.4%        | -2.2%       |
| compound_eth |  0.7  |        5 |        2    | 9.5%   | -0.5%    |             0 |        0 | 12.3%         | 4.9%          | -6.0%        | -1.6%       |
| compound_eth |  0.75 |        8 |        2.67 | 12.3%  | -0.6%    |             0 |        0 | 16.7%         | 6.6%          | -8.8%        | -2.1%       |
| aave_arb     |  0.7  |        5 |        2    | 10.0%  | -0.6%    |             0 |        0 | 12.3%         | 4.9%          | -5.5%        | -1.7%       |
| aave_arb     |  0.7  |        8 |        2.35 | 11.9%  | -0.7%    |             0 |        0 | 14.7%         | 5.8%          | -6.6%        | -1.9%       |
| aave_eth     |  0.7  |        5 |        2    | 9.4%   | -0.7%    |             0 |        0 | 12.3%         | 4.9%          | -6.1%        | -1.7%       |
| aave_eth     |  0.7  |        8 |        2.35 | 11.2%  | -0.8%    |             0 |        0 | 14.6%         | 5.8%          | -7.3%        | -1.9%       |
| morpho_eth   |  0.7  |        5 |        2    | 9.7%   | -0.5%    |             0 |        0 | 12.3%         | 4.9%          | -5.8%        | -1.7%       |
| morpho_eth   |  0.75 |        8 |        2.67 | 12.7%  | -0.7%    |             0 |        0 | 16.7%         | 6.6%          | -8.5%        | -2.1%       |
| morpho_base  |  0.7  |        5 |        2    | 8.7%   | -0.5%    |             0 |        0 | 12.2%         | 4.9%          | -6.7%        | -1.7%       |
| morpho_base  |  0.75 |        8 |        2.67 | 11.2%  | -0.7%    |             0 |        0 | 16.6%         | 6.6%          | -9.8%        | -2.1%       |
| morpho_arb   |  0.7  |        5 |        2    | 10.0%  | -0.5%    |             0 |        0 | 12.3%         | 4.9%          | -5.5%        | -1.7%       |
| morpho_arb   |  0.75 |        8 |        2.67 | 13.0%  | -0.7%    |             0 |        0 | 16.7%         | 6.6%          | -8.1%        | -2.2%       |
| hyperlend    |  0.55 |        5 |        1.54 | 1.8%   | -1.4%    |             0 |        0 | 9.1%          | 0.0%          | -6.0%        | -1.3%       |
| hyperlend    |  0.6  |        8 |        1.9  | 1.6%   | -1.9%    |             0 |        0 | 11.3%         | 0.0%          | -8.2%        | -1.5%       |


## 4. Valve OFF: what a liquidation costs on each venue

Each venue 9 LTV points below its own liquidation threshold, HL 8x, same Compound-Ethereum rates for all, 2023-08-17 .. now.

| venue        | rule        |   ltv |   total_lev | oracle            | cagr   | max_dd   |   liq_lending |   liq_hl | liq_loss_apr   |   loss_per_liq_pct_capital |
|:-------------|:------------|------:|------------:|:------------------|:-------|:---------|--------------:|---------:|:---------------|---------------------------:|
| compound_arb | absorb all  |  0.76 |        2.74 | calibrated        | 26.5%  | -19.0%   |             1 |        0 | -14.3%         |                      47.49 |
| compound_arb | absorb all  |  0.76 |        2.74 | raw Binance wicks | 16.8%  | -29.8%   |             1 |        1 | -17.8%         |                      58.89 |
| compound_eth | absorb all  |  0.77 |        2.82 | calibrated        | 28.4%  | -16.7%   |             1 |        0 | -13.5%         |                      44.8  |
| compound_eth | absorb all  |  0.77 |        2.82 | raw Binance wicks | 18.3%  | -28.2%   |             1 |        1 | -17.2%         |                      57.1  |
| aave_arb     | partial 50% |  0.7  |        2.35 | calibrated        | 23.8%  | -15.5%   |             2 |        0 | -6.8%          |                      11.32 |
| aave_arb     | partial 50% |  0.7  |        2.35 | raw Binance wicks | 15.8%  | -24.7%   |             2 |        1 | -9.6%          |                      15.94 |
| aave_eth     | partial 50% |  0.73 |        2.53 | calibrated        | 26.1%  | -14.9%   |             2 |        0 | -6.7%          |                      11.05 |
| aave_eth     | partial 50% |  0.73 |        2.53 | raw Binance wicks | 17.2%  | -25.1%   |             2 |        1 | -9.8%          |                      16.29 |
| morpho_eth   | full, LIF   |  0.77 |        2.82 | calibrated        | 24.3%  | -25.2%   |             2 |        0 | -12.1%         |                      20.1  |
| morpho_eth   | full, LIF   |  0.77 |        2.82 | raw Binance wicks | 14.5%  | -35.6%   |             2 |        1 | -15.5%         |                      25.62 |
| fluid_eth    | back to LT  |  0.79 |        2.99 | calibrated        | 36.1%  | -4.0%    |             2 |        0 | -1.3%          |                       2.23 |
| fluid_eth    | back to LT  |  0.79 |        2.99 | raw Binance wicks | 22.1%  | -25.5%   |             2 |        1 | -6.7%          |                      11.15 |


## 5. Reinvest vs take profit (profit above $100k withdrawn every 30 days)

| venue        |   ltv |   hl_lev |   total_lev | reinvest   | cagr_or_equiv   |   profit_x_capital |   withdrawn_usd | max_dd   |
|:-------------|------:|---------:|------------:|:-----------|:----------------|-------------------:|----------------:|:---------|
| compound_arb |  0.7  |        5 |        2    | True       | 25.6%           |               1.13 |             0   | -0.8%    |
| compound_arb |  0.7  |        5 |        2    | False      | 18.7%           |               0.76 |         76352.8 | -0.7%    |
| compound_arb |  0.75 |        8 |        2.67 | True       | 32.6%           |               1.55 |             0   | -2.0%    |
| compound_arb |  0.75 |        8 |        2.67 | False      | 22.3%           |               0.95 |         94812.1 | -1.3%    |
| morpho_eth   |  0.7  |        5 |        2    | True       | 22.2%           |               0.8  |             0   | -0.9%    |
| morpho_eth   |  0.7  |        5 |        2    | False      | 17.2%           |               0.59 |         58876.8 | -0.7%    |
| morpho_eth   |  0.75 |        8 |        2.67 | True       | 28.2%           |               1.07 |             0   | -2.2%    |
| morpho_eth   |  0.75 |        8 |        2.67 | False      | 21.0%           |               0.75 |         74708.1 | -1.5%    |


## 6. Is 25%/yr doable?

### Calendar-year returns (reinvest, valve on)

| venue        |   ltv |   hl_lev |   total_lev | y2023   | y2024   | y2025   | y2026   | ret_last12m   |
|:-------------|------:|---------:|------------:|:--------|:--------|:--------|:--------|:--------------|
| compound_arb |  0.7  |        5 |        2    | 19.1%   | 41.9%   | 14.9%   | 9.7%    | 10.9%         |
| compound_arb |  0.75 |        8 |        2.67 | 26.0%   | 55.0%   | 16.3%   | 12.8%   | 14.4%         |
| compound_eth |  0.7  |        5 |        2    | 18.7%   | 43.1%   | 13.5%   | 8.8%    | 9.9%          |
| compound_eth |  0.75 |        8 |        2.67 | 25.5%   | 58.5%   | 14.8%   | 11.3%   | 12.9%         |
| aave_eth     |  0.7  |        5 |        2    | 18.2%   | 43.9%   | 12.7%   | 8.7%    | 9.8%          |
| aave_eth     |  0.7  |        8 |        2.35 | 21.8%   | 53.4%   | 13.8%   | 10.4%   | 11.7%         |
| morpho_eth   |  0.7  |        5 |        2    |         | 44.8%   | 14.2%   | 8.9%    | 10.1%         |
| morpho_eth   |  0.75 |        8 |        2.67 |         | 61.5%   | 15.1%   | 11.6%   | 13.1%         |


### Total leverage needed for 25% at each window's average rates

return_per_1x = funding + staking - LTV x borrow - (costs+slippage+liq)/leverage of the best config. lev_for_25 = 0.25 / return_per_1x (total notional / equity).

| window     | venue        | fund   | stake   | borrow   |   ltv | return_per_1x   | lev_for_25   |   max_lev_at_this_ltv_x10 |
|:-----------|:-------------|:-------|:--------|:---------|------:|:----------------|:-------------|--------------------------:|
| since 2024 | compound_arb | 12.1%  | 2.8%    | 6.1%     |  0.75 | 8.27%           | 3.0x         |                      2.86 |
| since 2024 | compound_eth | 12.1%  | 2.8%    | 6.4%     |  0.75 | 8.24%           | 3.0x         |                      2.86 |
| since 2024 | aave_arb     | 12.1%  | 2.8%    | 6.6%     |  0.7  | 8.34%           | 3.0x         |                      2.5  |
| since 2024 | aave_eth     | 12.1%  | 2.8%    | 6.4%     |  0.7  | 8.84%           | 2.8x         |                      2.5  |
| since 2024 | morpho_eth   | 12.1%  | 2.8%    | 5.6%     |  0.75 | 8.73%           | 2.9x         |                      2.86 |
| last 12m   | compound_arb | 6.0%   | 2.4%    | 3.6%     |  0.75 | 3.73%           | 6.7x         |                      2.86 |
| last 12m   | compound_eth | 6.0%   | 2.4%    | 4.3%     |  0.75 | 3.35%           | 7.5x         |                      2.86 |
| last 12m   | aave_arb     | 6.0%   | 2.4%    | 4.0%     |  0.7  | 3.75%           | 6.7x         |                      2.5  |
| last 12m   | aave_eth     | 6.0%   | 2.4%    | 4.4%     |  0.7  | 3.79%           | 6.6x         |                      2.5  |
| last 12m   | morpho_eth   | 6.0%   | 2.4%    | 4.1%     |  0.75 | 3.40%           | 7.3x         |                      2.86 |

