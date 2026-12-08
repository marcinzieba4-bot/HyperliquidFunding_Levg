# Lending venues, the unwind valve, 25%/yr and reinvesting (1-minute engine v2)

## 1. Same window for every venue (2024-01-05 .. 2026-12-07), valve on, reinvest

Robust = no liquidation, both cushions >= 3%, and still no liquidation when the oracle is assumed twice as wick-sensitive (k_dn 0.5, k_up 1.0).

### Best robust configuration per venue

| venue        |   ltv |   hl_lev |   total_lev | cagr   | ret_last12m   | max_dd   |   liq_lending |   liq_hl |   valve_per_year | cushion_lending   | cushion_hl   |   stress_liqs | borrow_apr   | costs_apr   | liq_loss_apr   |
|:-------------|------:|---------:|------------:|:-------|:--------------|:---------|--------------:|---------:|-----------------:|:------------------|:-------------|--------------:|:-------------|:------------|:---------------|
| compound_arb |  0.75 |        8 |        2.67 | 26.6%  | 14.6%         | -2.0%    |             0 |        0 |             2.39 | 4.7%              | 4.2%         |             0 | -17.5%       | -5.5%       | -0.0%          |
| compound_eth |  0.75 |        8 |        2.67 | 26.3%  | 13.1%         | -2.2%    |             0 |        0 |             1.71 | 4.8%              | 4.2%         |             0 | -18.8%       | -5.1%       | -0.0%          |
| aave_arb     |  0.7  |        8 |        2.35 | 23.1%  | 12.6%         | -2.0%    |             0 |        0 |             3.08 | 4.6%              | 4.1%         |             0 | -14.8%       | -4.7%       | -0.0%          |
| aave_eth     |  0.7  |        8 |        2.35 | 18.7%  | 5.3%          | -1.4%    |             0 |        0 |             1.03 | 6.0%              | 4.0%         |             0 | -21.0%       | -3.6%       | -0.0%          |
| morpho_eth   |  0.75 |        8 |        2.67 | 28.2%  | 13.4%         | -2.2%    |             0 |        0 |             1.71 | 4.8%              | 4.2%         |             0 | -17.4%       | -5.2%       | -0.0%          |


### All venues at the same 2x (LTV 70%, HL 5x)

| venue        |   ltv |   hl_lev |   total_lev | cagr   | ret_last12m   | max_dd   |   liq_lending |   liq_hl |   valve_per_year | cushion_lending   | cushion_hl   |   stress_liqs | borrow_apr   | costs_apr   | liq_loss_apr   |
|:-------------|------:|---------:|------------:|:-------|:--------------|:---------|--------------:|---------:|-----------------:|:------------------|:-------------|--------------:|:-------------|:------------|:---------------|
| compound_arb |   0.7 |        5 |           2 | 21.4%  | 11.1%         | -0.9%    |             0 |        0 |             0    | 6.8%              | 8.8%         |             0 | -11.3%       | -2.2%       | -0.0%          |
| compound_eth |   0.7 |        5 |           2 | 20.7%  | 10.1%         | -0.9%    |             0 |        0 |             0.34 | 7.6%              | 8.8%         |             0 | -12.0%       | -2.5%       | -0.0%          |
| aave_arb     |   0.7 |        5 |           2 | 19.8%  | 10.6%         | -1.7%    |             0 |        0 |             2.39 | 4.2%              | 8.8%         |             0 | -12.0%       | -3.2%       | -0.0%          |
| aave_eth     |   0.7 |        5 |           2 | 16.0%  | 4.5%          | -1.2%    |             0 |        0 |             0.68 | 6.0%              | 8.8%         |             0 | -16.9%       | -2.5%       | -0.0%          |
| morpho_eth   |   0.7 |        5 |           2 | 22.2%  | 10.3%         | -0.9%    |             0 |        0 |             0    | 8.1%              | 8.8%         |             0 | -11.0%       | -2.3%       | -0.0%          |


## 2. Longer window (2023-08-17 .. now) for venues with history

| venue        |   ltv |   hl_lev |   total_lev | cagr   | ret_last12m   | max_dd   |   liq_lending |   liq_hl |   valve_per_year | cushion_lending   | cushion_hl   |   stress_liqs | borrow_apr   | costs_apr   | liq_loss_apr   |
|:-------------|------:|---------:|------------:|:-------|:--------------|:---------|--------------:|---------:|-----------------:|:------------------|:-------------|--------------:|:-------------|:------------|:---------------|
| compound_arb |  0.7  |        5 |        2    | 25.6%  | 11.1%         | -0.8%    |             0 |        0 |             0    | 6.8%              | 8.8%         |             0 | -12.9%       | -2.4%       | -0.0%          |
| compound_arb |  0.75 |        8 |        2.67 | 32.7%  | 14.6%         | -2.0%    |             0 |        0 |             2.11 | 4.7%              | 4.2%         |             0 | -21.0%       | -6.2%       | -0.0%          |
| compound_eth |  0.7  |        5 |        2    | 24.9%  | 10.1%         | -0.9%    |             0 |        0 |             0.3  | 7.6%              | 8.8%         |             0 | -13.7%       | -2.6%       | -0.0%          |
| compound_eth |  0.75 |        8 |        2.67 | 32.3%  | 13.2%         | -2.2%    |             0 |        0 |             1.51 | 4.8%              | 4.2%         |             0 | -22.5%       | -5.7%       | -0.0%          |
| aave_arb     |  0.7  |        5 |        2    | 23.7%  | 10.6%         | -1.7%    |             0 |        0 |             2.11 | 4.2%              | 8.8%         |             0 | -13.8%       | -3.4%       | -0.0%          |
| aave_arb     |  0.7  |        8 |        2.35 | 27.9%  | 12.7%         | -2.0%    |             0 |        0 |             2.72 | 4.5%              | 4.1%         |             0 | -17.5%       | -5.1%       | -0.0%          |
| aave_eth     |  0.7  |        5 |        2    | 20.4%  | 4.5%          | -1.2%    |             0 |        0 |             0.6  | 6.0%              | 8.8%         |             0 | -19.0%       | -2.6%       | -0.0%          |
| aave_eth     |  0.7  |        8 |        2.35 | 24.0%  | 5.3%          | -1.4%    |             0 |        0 |             0.91 | 6.0%              | 4.0%         |             0 | -24.2%       | -3.9%       | -0.0%          |


## 3. Last 12 months (2025-12-07 .. 2026-12-07), every venue incl. short histories

| venue        |   ltv |   hl_lev |   total_lev | cagr   | max_dd   |   liq_lending |   liq_hl | funding_apr   | staking_apr   | borrow_apr   | costs_apr   |
|:-------------|------:|---------:|------------:|:-------|:---------|--------------:|---------:|:--------------|:--------------|:-------------|:------------|
| compound_arb |  0.7  |        5 |        2    | 10.5%  | -0.5%    |             0 |        0 | 12.4%         | 4.9%          | -5.1%        | -1.7%       |
| compound_arb |  0.75 |        8 |        2.67 | 13.8%  | -0.6%    |             0 |        0 | 16.8%         | 6.6%          | -7.4%        | -2.2%       |
| compound_eth |  0.7  |        5 |        2    | 9.5%   | -0.5%    |             0 |        0 | 12.3%         | 4.9%          | -6.0%        | -1.6%       |
| compound_eth |  0.75 |        8 |        2.67 | 12.4%  | -0.6%    |             0 |        0 | 16.7%         | 6.6%          | -8.8%        | -2.1%       |
| aave_arb     |  0.7  |        5 |        2    | 10.0%  | -0.6%    |             0 |        0 | 12.3%         | 4.9%          | -5.5%        | -1.7%       |
| aave_arb     |  0.7  |        8 |        2.35 | 12.0%  | -0.7%    |             0 |        0 | 14.7%         | 5.8%          | -6.6%        | -1.9%       |
| aave_eth     |  0.7  |        5 |        2    | 4.0%   | -0.7%    |             0 |        0 | 12.1%         | 4.8%          | -11.3%       | -1.6%       |
| aave_eth     |  0.7  |        8 |        2.35 | 4.7%   | -0.8%    |             0 |        0 | 14.3%         | 5.7%          | -13.4%       | -1.8%       |
| morpho_eth   |  0.7  |        5 |        2    | 9.7%   | -0.5%    |             0 |        0 | 12.3%         | 4.9%          | -5.8%        | -1.7%       |
| morpho_eth   |  0.75 |        8 |        2.67 | 12.7%  | -0.7%    |             0 |        0 | 16.7%         | 6.6%          | -8.5%        | -2.1%       |
| morpho_base  |  0.7  |        5 |        2    | 8.7%   | -0.5%    |             0 |        0 | 12.3%         | 4.9%          | -6.7%        | -1.7%       |
| morpho_base  |  0.75 |        8 |        2.67 | 11.2%  | -0.7%    |             0 |        0 | 16.6%         | 6.6%          | -9.8%        | -2.1%       |
| morpho_arb   |  0.7  |        5 |        2    | 10.0%  | -0.5%    |             0 |        0 | 12.3%         | 4.9%          | -5.5%        | -1.7%       |
| morpho_arb   |  0.75 |        8 |        2.67 | 13.1%  | -0.7%    |             0 |        0 | 16.7%         | 6.6%          | -8.1%        | -2.2%       |
| hyperlend    |  0.55 |        5 |        1.54 | 1.8%   | -1.4%    |             0 |        0 | 9.1%          | 0.0%          | -6.0%        | -1.3%       |
| hyperlend    |  0.6  |        8 |        1.9  | 1.6%   | -1.9%    |             0 |        0 | 11.3%         | 0.0%          | -8.2%        | -1.5%       |


## 4. Valve OFF: what a liquidation costs on each venue (same Compound-Ethereum rates for all, 2023-05 .. now)

| venue        |   ltv |   hl_lev | oracle            | cagr   | max_dd   |   liq_lending |   liq_hl | liq_loss_apr   |
|:-------------|------:|---------:|:------------------|:-------|:---------|--------------:|---------:|:---------------|
| compound_arb |  0.7  |        5 | calibrated        | 23.3%  | -13.8%   |             0 |        0 | -0.0%          |
| compound_arb |  0.7  |        5 | raw Binance wicks | 23.3%  | -13.8%   |             0 |        0 | -0.0%          |
| compound_arb |  0.75 |        8 | calibrated        | 22.8%  | -21.3%   |             1 |        0 | -12.6%         |
| compound_arb |  0.75 |        8 | raw Binance wicks | 14.3%  | -31.4%   |             1 |        1 | -15.6%         |
| compound_eth |  0.7  |        5 | calibrated        | 23.3%  | -13.8%   |             0 |        0 | -0.0%          |
| compound_eth |  0.7  |        5 | raw Binance wicks | 23.3%  | -13.8%   |             0 |        0 | -0.0%          |
| compound_eth |  0.75 |        8 | calibrated        | 31.1%  | -18.1%   |             0 |        0 | -0.0%          |
| compound_eth |  0.75 |        8 | raw Binance wicks | 22.1%  | -22.8%   |             0 |        1 | -3.8%          |
| aave_arb     |  0.7  |        5 | calibrated        | 18.9%  | -13.8%   |             2 |        0 | -5.1%          |
| aave_arb     |  0.7  |        5 | raw Binance wicks | 18.9%  | -13.8%   |             2 |        0 | -5.1%          |
| aave_eth     |  0.7  |        5 | calibrated        | 23.3%  | -13.8%   |             0 |        0 | -0.0%          |
| aave_eth     |  0.7  |        5 | raw Binance wicks | 23.3%  | -13.8%   |             0 |        0 | -0.0%          |
| aave_eth     |  0.75 |        8 | calibrated        | 18.5%  | -25.7%   |             5 |        0 | -17.7%         |
| aave_eth     |  0.75 |        8 | raw Binance wicks | -3.0%  | -51.6%   |             9 |        1 | -27.9%         |
| morpho_eth   |  0.7  |        5 | calibrated        | 23.3%  | -13.8%   |             0 |        0 | -0.0%          |
| morpho_eth   |  0.7  |        5 | raw Binance wicks | 23.3%  | -13.8%   |             0 |        0 | -0.0%          |
| morpho_eth   |  0.75 |        8 | calibrated        | 31.1%  | -18.1%   |             0 |        0 | -0.0%          |
| morpho_eth   |  0.75 |        8 | raw Binance wicks | 22.1%  | -22.8%   |             0 |        1 | -3.8%          |
| fluid_eth    |  0.7  |        5 | calibrated        | 23.3%  | -13.8%   |             0 |        0 | -0.0%          |
| fluid_eth    |  0.7  |        5 | raw Binance wicks | 23.3%  | -13.8%   |             0 |        0 | -0.0%          |
| fluid_eth    |  0.75 |        8 | calibrated        | 31.1%  | -18.1%   |             0 |        0 | -0.0%          |
| fluid_eth    |  0.75 |        8 | raw Binance wicks | 22.1%  | -22.8%   |             0 |        1 | -3.8%          |


## 5. Reinvest vs take profit (profit above $100k withdrawn every 30 days)

| venue        |   ltv |   hl_lev |   total_lev | reinvest   | cagr_or_equiv   |   profit_x_capital |   withdrawn_usd | max_dd   |
|:-------------|------:|---------:|------------:|:-----------|:----------------|-------------------:|----------------:|:---------|
| compound_arb |  0.7  |        5 |        2    | True       | 25.6%           |               1.13 |             0   | -0.8%    |
| compound_arb |  0.7  |        5 |        2    | False      | 18.7%           |               0.77 |         76525.5 | -5.0%    |
| compound_arb |  0.75 |        8 |        2.67 | True       | 32.7%           |               1.56 |             0   | -2.0%    |
| compound_arb |  0.75 |        8 |        2.67 | False      | 22.3%           |               0.95 |         94859.6 | -6.4%    |
| morpho_eth   |  0.7  |        5 |        2    | True       | 22.2%           |               0.8  |             0   | -0.9%    |
| morpho_eth   |  0.7  |        5 |        2    | False      | 17.2%           |               0.59 |         58876.8 | -5.3%    |
| morpho_eth   |  0.75 |        8 |        2.67 | True       | 28.2%           |               1.07 |             0   | -2.2%    |
| morpho_eth   |  0.75 |        8 |        2.67 | False      | 21.0%           |               0.75 |         74708.1 | -7.4%    |


## 6. Is 25%/yr doable?

### Calendar-year returns (reinvest, valve on)

| venue        |   ltv |   hl_lev |   total_lev | y2023   | y2024   | y2025   | y2026   | ret_last12m   |
|:-------------|------:|---------:|------------:|:--------|:--------|:--------|:--------|:--------------|
| compound_arb |  0.7  |        5 |        2    | 19.1%   | 42.4%   | 14.8%   | 9.9%    | 11.1%         |
| compound_arb |  0.75 |        8 |        2.67 | 25.9%   | 55.4%   | 16.1%   | 12.9%   | 14.6%         |
| compound_eth |  0.7  |        5 |        2    | 18.7%   | 42.9%   | 13.5%   | 8.9%    | 10.1%         |
| compound_eth |  0.75 |        8 |        2.67 | 25.5%   | 58.2%   | 14.9%   | 11.6%   | 13.2%         |
| aave_eth     |  0.7  |        5 |        2    | 18.2%   | 35.0%   | 12.6%   | 3.4%    | 4.5%          |
| aave_eth     |  0.7  |        8 |        2.35 | 21.7%   | 42.4%   | 13.8%   | 4.0%    | 5.3%          |
| morpho_eth   |  0.7  |        5 |        2    |         | 44.8%   | 14.2%   | 9.1%    | 10.3%         |
| morpho_eth   |  0.75 |        8 |        2.67 |         | 61.5%   | 15.1%   | 11.8%   | 13.4%         |


### Total leverage needed for 25% at each window's average rates

return_per_1x = funding + staking - LTV x borrow - (costs+slippage+liq)/leverage of the best config. lev_for_25 = 0.25 / return_per_1x (total notional / equity).

| window     | venue        | fund   | stake   | borrow   |   ltv | return_per_1x   | lev_for_25   |   max_lev_at_this_ltv_x10 |
|:-----------|:-------------|:-------|:--------|:---------|------:|:----------------|:-------------|--------------------------:|
| since 2024 | compound_arb | 12.1%  | 2.8%    | 6.1%     |  0.75 | 8.29%           | 301.7%       |                      2.86 |
| since 2024 | compound_eth | 12.1%  | 2.8%    | 6.4%     |  0.75 | 8.22%           | 304.1%       |                      2.86 |
| since 2024 | aave_arb     | 12.1%  | 2.8%    | 6.6%     |  0.7  | 8.37%           | 298.7%       |                      2.5  |
| since 2024 | aave_eth     | 12.1%  | 2.8%    | 9.3%     |  0.7  | 6.92%           | 361.1%       |                      2.5  |
| since 2024 | morpho_eth   | 12.1%  | 2.8%    | 5.6%     |  0.75 | 8.73%           | 286.3%       |                      2.86 |
| last 12m   | compound_arb | 6.1%   | 2.4%    | 3.6%     |  0.75 | 3.74%           | 669.1%       |                      2.86 |
| last 12m   | compound_eth | 6.1%   | 2.4%    | 4.3%     |  0.75 | 3.38%           | 740.5%       |                      2.86 |
| last 12m   | aave_arb     | 6.1%   | 2.4%    | 3.9%     |  0.7  | 3.75%           | 666.2%       |                      2.5  |
| last 12m   | aave_eth     | 6.1%   | 2.4%    | 8.2%     |  0.7  | 1.26%           | 1990.8%      |                      2.5  |
| last 12m   | morpho_eth   | 6.1%   | 2.4%    | 4.1%     |  0.75 | 3.41%           | 732.6%       |                      2.86 |

