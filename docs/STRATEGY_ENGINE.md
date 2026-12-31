# Strategy engine

## Status

The experimental Strategy Lab runs three fixed, user-parameterized spot-only research rules using VectorBT Community and up to 365 CoinDCX daily candles. It produces separate chronological in-sample and out-of-sample reports and rolling 90-day training/30-day test folds, including equity values, a buy-and-hold benchmark, returns, closed-trade statistics and explicit user-entered costs. Runs are not saved and cannot activate strategies or qualify them for paper evaluation. Users may save hypotheses and input parameters as immutable versions of private drafts, subject to database connectivity and revision `0004_strategy_registry`; the registry lists the latest 50 drafts with at most 100 versions each.

An on-demand weekly ranking compares only BTC and ETH, reporting one-week and four-week returns and daily-return volatility. It rejects stale, invalid, or misaligned candle sets and reports partial failures. It does not establish liquidity, analyze news or options, schedule a weekly job, investigate causes of declines, or generate a candidate.

Signals are generated after a daily close and simulated at the next daily open. Each segment starts flat with the specified cash, invests available cash long-only, and marks open positions to the final close without estimated exit costs. Fees, half-spread and slippage are assumptions entered by the user; unlimited liquidity and full fills are assumed. Candles with gaps, stale data, invalid OHLCV or zero volume are rejected. No stop loss, market impact or exchange order limits are modeled. Rolling folds use fixed parameters without optimization and do not carry positions across boundaries. Both test methods can still be contaminated by manual parameter selection.

The separate walk-forward grid tool accepts up to three lookbacks (3–60 days) and three thresholds. For each 90-day training window it selects the best net return, breaking ties by smallest lookback then threshold, and evaluates the following 30 days. Indicators may use prior candles for warm-up. Every segment starts flat; open positions are marked rather than liquidated. Overlapping training windows, user-selected grids and repeated experiments can overfit; test returns are not independent validation or paper-trading approval. Incomplete final folds are omitted.

Mean reversion enters below the rolling mean by the chosen threshold and exits at or above the mean. Momentum enters above the mean by the threshold and exits below it by the threshold. Low-volatility trend enters when the close is above its mean and rolling daily-return standard deviation is below the threshold; it exits when either condition reverses. Thresholds and lookbacks are not calibrated.

VectorBT 1.2.3 is distributed under Apache 2.0 with Commons Clause; review its license before selling products or services primarily consisting of VectorBT. Its Python requirement excludes 3.15, so use the separately configured Python 3.12–3.14 backend environment.

## Research design

Strategies will be versioned, parameterized, and explicit about market conditions, required data, entry/exit/stop rules, sizing assumptions, liquidity, fees/slippage, and maximum theoretical risk. Candidate strategies include mean reversion, momentum, breakout, volatility research, and the defined weekly-underperformer hypothesis.

The weekly-underperformer strategy must define a liquid universe, calculate one-week and four-week returns, check broader market direction/liquidity/volatility, request relevant news and technical analysis, investigate deterioration versus temporary weakness, and compare results with buy-and-hold and relevant benchmarks. A poor recent return is not evidence of recovery.

## Validation

Backtests must use timestamp-correct data and avoid look-ahead/data leakage. Report drawdown, win rate, profit factor, average win/loss, fees, slippage, and risk-adjusted metrics, with out-of-sample and walk-forward validation. Options tests require actual historical option prices and verified contract/settlement mechanics; an underlying-price backtest must never be presented as an options backtest.

The full weekly-underperformer workflow, novel strategy discovery, realistic liquidity modeling, and historical options backtesting are not implemented. No strategy activates automatically.
