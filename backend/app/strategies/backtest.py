from datetime import datetime, timezone
from decimal import Decimal
from math import floor, isfinite
from typing import Annotated, Literal

import numpy as np
import pandas as pd
import vectorbt as vbt
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.integrations.coindcx import CoinDCXCandle

StrategyKind = Literal["mean_reversion", "momentum", "volatility"]
DAY_MS = 86_400_000


class BacktestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    pair: Literal["B-BTC_USDT", "B-ETH_USDT"]
    strategy: StrategyKind
    lookback: int = Field(ge=3, le=100)
    threshold: float = Field(gt=0, le=0.5)
    initial_cash: float = Field(gt=0, le=1_000_000_000)
    fee_rate: float = Field(ge=0, le=0.05)
    spread_rate: float = Field(ge=0, le=0.05)
    slippage_rate: float = Field(ge=0, le=0.05)


class EquityPoint(BaseModel):
    timestamp: datetime
    value: float
    benchmark: float


class BacktestSegment(BaseModel):
    start: datetime
    end: datetime
    total_return: float
    benchmark_return: float
    max_drawdown: float
    completed_trades: int
    win_rate: float | None
    profit_factor: float | None
    fees_paid: float
    equity_curve: list[EquityPoint]


class WalkForwardFold(BaseModel):
    training: BacktestSegment
    test: BacktestSegment


class BacktestReport(BaseModel):
    pair: str
    strategy: StrategyKind
    parameters: BacktestRequest
    data_source: str = "CoinDCX public spot daily candles"
    retrieved_at: datetime
    in_sample: BacktestSegment
    out_of_sample: BacktestSegment
    walk_forward: list[WalkForwardFold]
    limitations: list[str]
    paper_evaluation_eligible: Literal[False] = False


class OptimizationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    template: BacktestRequest
    lookbacks: list[Annotated[int, Field(strict=True, ge=3, le=60)]] = Field(min_length=1, max_length=3)
    thresholds: list[Annotated[float, Field(gt=0, le=0.5)]] = Field(min_length=1, max_length=3)

    @model_validator(mode="after")
    def unique_candidates(self) -> "OptimizationRequest":
        if len(set(self.lookbacks)) != len(self.lookbacks) or len(set(self.thresholds)) != len(self.thresholds):
            raise ValueError("Candidate values must not be duplicated.")
        return self


class OptimizedFold(BaseModel):
    selected_lookback: int
    selected_threshold: float
    training: BacktestSegment
    test: BacktestSegment


class OptimizationReport(BaseModel):
    request: OptimizationRequest
    retrieved_at: datetime
    data_source: str = "CoinDCX public spot daily candles"
    folds: list[OptimizedFold]
    limitations: list[str]
    paper_evaluation_eligible: Literal[False] = False


def signals(close: pd.Series, strategy: StrategyKind, lookback: int, threshold: float) -> tuple[pd.Series, pd.Series]:
    mean = close.rolling(lookback, min_periods=lookback).mean()
    if strategy == "mean_reversion":
        entry = close < mean * (1 - threshold)
        exit_ = close >= mean
    elif strategy == "momentum":
        entry = close > mean * (1 + threshold)
        exit_ = close < mean * (1 - threshold)
    else:
        volatility = close.pct_change().rolling(lookback, min_periods=lookback).std()
        entry = (volatility < threshold) & (close > mean)
        exit_ = (volatility >= threshold) | (close <= mean)
    return entry.shift(1, fill_value=False), exit_.shift(1, fill_value=False)


def _finite_or_none(value: float) -> float | None:
    value = float(value)
    return value if isfinite(value) else None


def _segment(
    close: pd.Series, opens: pd.Series, entries: pd.Series, exits: pd.Series, request: BacktestRequest,
) -> BacktestSegment:
    params = {
        "price": opens, "init_cash": request.initial_cash, "size": np.inf,
        "fees": request.fee_rate, "slippage": request.slippage_rate + request.spread_rate / 2,
        "freq": "1D",
    }
    portfolio = vbt.Portfolio.from_signals(close, entries, exits, **params)
    benchmark_entries = pd.Series(False, index=close.index)
    benchmark_entries.iloc[0] = True
    benchmark = vbt.Portfolio.from_signals(close, benchmark_entries, pd.Series(False, index=close.index), **params)
    values, benchmark_values = portfolio.value(), benchmark.value()
    if not all(isfinite(float(value)) for value in (*values, *benchmark_values)):
        raise ValueError("Simulation produced non-finite equity values.")
    total_return, benchmark_return = float(portfolio.total_return()), float(benchmark.total_return())
    fees_paid = float(portfolio.orders.fees.sum())
    if not all(isfinite(value) for value in (total_return, benchmark_return, fees_paid)):
        raise ValueError("Simulation produced non-finite performance values.")
    high_water, drawdown = request.initial_cash, 0.0
    for value in values:
        high_water = max(high_water, float(value))
        drawdown = min(drawdown, float(value) / high_water - 1)
    return BacktestSegment(
        start=close.index[0].to_pydatetime(), end=close.index[-1].to_pydatetime(),
        total_return=total_return, benchmark_return=benchmark_return,
        max_drawdown=drawdown, completed_trades=int(portfolio.trades.closed.count()),
        win_rate=_finite_or_none(portfolio.trades.closed.win_rate()),
        profit_factor=_finite_or_none(portfolio.trades.closed.profit_factor()),
        fees_paid=fees_paid,
        equity_curve=[
            EquityPoint(timestamp=index.to_pydatetime(), value=float(value), benchmark=float(benchmark_value))
            for index, value, benchmark_value in zip(close.index, values, benchmark_values)
        ],
    )


def closed_daily_candles(
    candles: list[CoinDCXCandle], now: datetime, minimum: int,
) -> list[CoinDCXCandle]:
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("Observation time must include a timezone.")
    if any(c.time <= 0 or c.time > now.timestamp() * 1000 for c in candles):
        raise ValueError("Candles contain invalid or future timestamps.")
    bars = sorted(candles, key=lambda candle: candle.time)
    if any(b.time - a.time != DAY_MS for a, b in zip(bars, bars[1:])):
        raise ValueError("Daily candles contain duplicate timestamps or gaps.")
    bars = [bar for bar in bars if bar.time + DAY_MS <= now.timestamp() * 1000]
    if len(bars) < minimum:
        raise ValueError(f"At least {minimum} closed daily candles are required.")
    if now.timestamp() * 1000 - (bars[-1].time + DAY_MS) > 2 * DAY_MS:
        raise ValueError("The latest closed daily candle is stale.")
    for bar in bars:
        values = (bar.open, bar.high, bar.low, bar.close, bar.volume)
        if (
            any(not value.is_finite() or not isfinite(float(value)) for value in values)
            or min(bar.open, bar.high, bar.low, bar.close, bar.volume) <= 0
            or min(bar.open, bar.high, bar.low, bar.close) < Decimal("1e-12")
            or max(bar.open, bar.high, bar.low, bar.close) > Decimal("1e12")
            or bar.volume > Decimal("1e18")
            or bar.high < max(bar.open, bar.close, bar.low)
            or bar.low > min(bar.open, bar.close)
        ):
            raise ValueError("Candles contain invalid OHLCV values or zero volume.")
    return bars


def run_backtest(request: BacktestRequest, candles: list[CoinDCXCandle], now: datetime) -> BacktestReport:
    bars = closed_daily_candles(candles, now, request.lookback + 20)
    index = pd.to_datetime([bar.time for bar in bars], unit="ms", utc=True)
    close = pd.Series([float(bar.close) for bar in bars], index=index)
    opens = pd.Series([float(bar.open) for bar in bars], index=index)
    entries, exits = signals(close, request.strategy, request.lookback, request.threshold)
    start = request.lookback + 1
    split = start + floor((len(bars) - start) * 0.7)

    def segment(begin: int, end: int) -> BacktestSegment:
        return _segment(close.iloc[begin:end], opens.iloc[begin:end],
                        entries.iloc[begin:end], exits.iloc[begin:end], request)

    folds = [
        WalkForwardFold(
            training=segment(begin, begin + 90),
            test=segment(begin + 90, begin + 120),
        )
        for begin in range(start, len(bars) - 119, 30)
    ]
    return BacktestReport(
        pair=request.pair, strategy=request.strategy, parameters=request, retrieved_at=now.astimezone(timezone.utc),
        in_sample=segment(start, split), out_of_sample=segment(split, len(bars)),
        walk_forward=folds,
        limitations=[
            "Spot-only historical simulation, not an options backtest or a trade recommendation.",
            "Signals use closed daily bars and execute at the following bar's open; open positions are marked to the final close.",
            "Open positions and the benchmark are not liquidated at the end; estimated exit costs are not included.",
            "Each segment starts flat with the specified cash; entries invest available cash long-only, without a stop loss.",
            "Equity timestamps are candle opening times; equity is marked at each candle's close.",
            "Fees, half-spread and slippage are user assumptions, not verified historical execution costs.",
            "Full fills and unlimited liquidity are assumed; no order-book depth, market impact, or exchange minimums are modeled.",
            "Rolling folds use 90 training days and the following 30 test days; no parameter optimization is performed.",
            "Each segment starts flat, so folds do not carry positions forward; incomplete final test windows are omitted.",
            "Parameters are user-selected and may have been tuned using the test periods; results do not establish statistical significance.",
        ],
    )


def optimize_walk_forward(
    request: OptimizationRequest, candles: list[CoinDCXCandle], now: datetime,
) -> OptimizationReport:
    """Select fixed-grid parameters on each 90-day training window, then evaluate the next 30 days."""
    start = max(request.lookbacks) + 1
    bars = closed_daily_candles(candles, now, start + 120)
    index = pd.to_datetime([bar.time for bar in bars], unit="ms", utc=True)
    close = pd.Series([float(bar.close) for bar in bars], index=index)
    opens = pd.Series([float(bar.open) for bar in bars], index=index)
    candidates = []
    for lookback in sorted(request.lookbacks):
        for threshold in sorted(request.thresholds):
            params = BacktestRequest.model_validate({
                **request.template.model_dump(), "lookback": lookback, "threshold": threshold,
            })
            entry, exit_ = signals(close, params.strategy, lookback, threshold)
            candidates.append((params, entry, exit_))
    folds: list[OptimizedFold] = []
    for begin in range(start, len(bars) - 119, 30):
        train_end, test_end = begin + 90, begin + 120
        evaluated = [
            (
                _segment(close.iloc[begin:train_end], opens.iloc[begin:train_end],
                         entry.iloc[begin:train_end], exit_.iloc[begin:train_end], params),
                params, entry, exit_,
            )
            for params, entry, exit_ in candidates
        ]
        training, selected, entry, exit_ = max(
            evaluated, key=lambda item: (item[0].total_return, -item[1].lookback, -item[1].threshold),
        )
        test = _segment(close.iloc[train_end:test_end], opens.iloc[train_end:test_end],
                        entry.iloc[train_end:test_end], exit_.iloc[train_end:test_end], selected)
        folds.append(OptimizedFold(
            selected_lookback=selected.lookback, selected_threshold=selected.threshold,
            training=training, test=test,
        ))
    return OptimizationReport(
        request=request, retrieved_at=now.astimezone(timezone.utc), folds=folds,
        limitations=[
            "Spot-only simulation; not an options backtest, trade recommendation or risk approval.",
            "Each 90-day training window selects the highest net return from the supplied grid; the next 30 days are tested.",
            "Ties choose the smallest lookback, then smallest threshold; indicator warm-up may use earlier candles.",
            "Every segment starts flat and open positions are marked to the final close without estimated exit costs.",
            "User-provided costs, full fills and unlimited liquidity are assumptions; market impact and stops are not modeled.",
            "Grid selection, repeated experimentation and reuse of test periods can overfit; results are not independently validated.",
        ],
    )
