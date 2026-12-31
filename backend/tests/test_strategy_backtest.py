from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.api.routes.coindcx import get_coindcx_client
from app.core.auth import AuthenticatedUser, get_current_user
from app.integrations.coindcx import CoinDCXCandle
from app.main import app
from app.strategies.backtest import (
    BacktestRequest, OptimizationRequest, optimize_walk_forward, run_backtest, signals,
)


NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def bars(prices: list[int]) -> list[CoinDCXCandle]:
    return [
        CoinDCXCandle(open=p, high=p + 1, low=p - 1, close=p, volume=10,
                      time=int((NOW - timedelta(days=len(prices) - i)).timestamp() * 1000))
        for i, p in enumerate(prices)
    ]


def request(**changes) -> BacktestRequest:
    data = {
        "pair": "B-BTC_USDT", "strategy": "momentum", "lookback": 3,
        "threshold": 0.01, "initial_cash": 1000, "fee_rate": 0.001,
        "spread_rate": 0.002, "slippage_rate": 0.001,
    }
    data.update(changes)
    return BacktestRequest(**data)


def test_signals_act_on_following_bar_and_do_not_use_future() -> None:
    close = pd.Series([100.0, 100.0, 100.0, 110.0, 111.0, 112.0])
    entries, _ = signals(close, "momentum", 3, 0.01)
    assert not entries.iloc[3]
    assert entries.iloc[4]
    modified = close.copy()
    modified.iloc[-1] = 1000
    changed_entries, changed_exits = signals(modified, "momentum", 3, 0.01)
    original_entries, original_exits = signals(close, "momentum", 3, 0.01)
    pd.testing.assert_series_equal(changed_entries.iloc[:-1], original_entries.iloc[:-1])
    pd.testing.assert_series_equal(changed_exits.iloc[:-1], original_exits.iloc[:-1])


def test_flat_market_has_no_strategy_trade_but_benchmark_includes_costs() -> None:
    report = run_backtest(request(), bars([100] * 60), NOW)
    assert report.in_sample.total_return == 0
    assert report.in_sample.completed_trades == 0
    assert report.in_sample.win_rate is None
    assert report.in_sample.benchmark_return < 0
    assert report.paper_evaluation_eligible is False
    assert report.in_sample.end < report.out_of_sample.start


def test_fees_reduce_performance_and_future_changes_do_not_change_in_sample() -> None:
    history = bars(list(range(100, 160)))
    free = run_backtest(request(threshold=0.005, fee_rate=0, spread_rate=0, slippage_rate=0), history, NOW)
    costly = run_backtest(request(threshold=0.005), history, NOW)
    assert costly.in_sample.total_return < free.in_sample.total_return
    assert costly.in_sample.fees_paid > 0
    future = list(history)
    future[-1] = future[-1].model_copy(update={"high": Decimal("201"), "close": Decimal("200")})
    changed = run_backtest(request(threshold=0.005), future, NOW)
    assert changed.in_sample == costly.in_sample


def test_entry_is_filled_at_next_open_not_signal_close() -> None:
    history = bars([100, 100, 100] + [110] * 57)
    history[4] = history[4].model_copy(update={"open": Decimal("120"), "high": Decimal("121")})
    result = run_backtest(request(fee_rate=0, spread_rate=0, slippage_rate=0), history, NOW)
    assert result.in_sample.equity_curve[0].value == pytest.approx(1000 * 110 / 120)


def test_walk_forward_uses_disjoint_test_windows_after_training() -> None:
    result = run_backtest(request(), bars([100 + i % 10 for i in range(160)]), NOW)
    assert len(result.walk_forward) == 2
    for fold in result.walk_forward:
        assert len(fold.training.equity_curve) == 90
        assert len(fold.test.equity_curve) == 30
        assert fold.training.end < fold.test.start
    assert result.walk_forward[0].test.end < result.walk_forward[1].test.start


def test_optimization_selects_without_seeing_the_test_window() -> None:
    history = bars([100 + i % 10 for i in range(160)])
    grid = OptimizationRequest(template=request(), lookbacks=[5, 3], thresholds=[0.02, 0.005])
    baseline = optimize_walk_forward(grid, history, NOW)
    assert len(baseline.folds) == 2
    modified = list(history)
    modified[100] = modified[100].model_copy(update={"high": Decimal("201"), "close": Decimal("200")})
    changed = optimize_walk_forward(grid, modified, NOW)
    assert baseline.folds[0].training == changed.folds[0].training
    assert baseline.folds[0].selected_lookback == changed.folds[0].selected_lookback
    assert baseline.folds[0].selected_threshold == changed.folds[0].selected_threshold
    assert baseline.folds[0].training.end < baseline.folds[0].test.start
    assert baseline.paper_evaluation_eligible is False


def test_optimization_ties_are_deterministic_and_grid_is_bounded() -> None:
    grid = OptimizationRequest(template=request(), lookbacks=[5, 3], thresholds=[0.02, 0.005])
    result = optimize_walk_forward(grid, bars([100] * 130), NOW)
    assert result.folds[0].selected_lookback == 3
    assert result.folds[0].selected_threshold == 0.005
    with pytest.raises(ValueError):
        OptimizationRequest(template=request(), lookbacks=[3, 3], thresholds=[0.01])
    with pytest.raises(ValueError):
        OptimizationRequest(template=request(), lookbacks=[3, 4, 5, 6], thresholds=[0.01])
    with pytest.raises(ValueError, match="closed daily candles"):
        optimize_walk_forward(grid, bars([100] * 100), NOW)


@pytest.mark.parametrize("kind", ["mean_reversion", "momentum", "volatility"])
def test_each_strategy_produces_a_report(kind) -> None:
    report = run_backtest(request(strategy=kind), bars([100 + i % 10 for i in range(60)]), NOW)
    assert report.strategy == kind
    assert report.out_of_sample.equity_curve


def test_rejects_gaps_stale_data_and_zero_volume() -> None:
    candles = bars([100] * 60)
    with pytest.raises(ValueError, match="gaps"):
        run_backtest(request(), candles[:20] + candles[21:], NOW)
    with pytest.raises(ValueError, match="stale"):
        run_backtest(request(), candles, NOW + timedelta(days=4))
    candles[10] = candles[10].model_copy(update={"volume": Decimal("0")})
    with pytest.raises(ValueError, match="zero volume"):
        run_backtest(request(), candles, NOW)


def test_backtest_route_requires_auth_and_rejects_invalid_costs() -> None:
    with TestClient(app) as client:
        data = request().model_dump(mode="json")
        assert client.post("/api/v1/strategies/backtest", json=data).status_code == 401
        app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(id=str(uuid4()))
        app.dependency_overrides[get_coindcx_client] = lambda: object()
        try:
            data["fee_rate"] = -0.01
            assert client.post("/api/v1/strategies/backtest", json=data).status_code == 422
        finally:
            app.dependency_overrides.pop(get_current_user)
            app.dependency_overrides.pop(get_coindcx_client)


def test_backtest_route_returns_a_research_report() -> None:
    now = datetime.now(timezone.utc)
    sample = bars([100 + i % 10 for i in range(60)])
    shift_ms = int((now - NOW).total_seconds() * 1000)
    sample = [bar.model_copy(update={"time": bar.time + shift_ms}) for bar in sample]

    class Market:
        async def get_spot_candles(self, pair, interval, limit, start_time, end_time):
            assert (pair, interval, limit) == ("B-BTC_USDT", "1d", 365)
            return sample

    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(id=str(uuid4()))
    app.dependency_overrides[get_coindcx_client] = lambda: Market()
    try:
        with TestClient(app) as client:
            response = client.post("/api/v1/strategies/backtest", json=request().model_dump(mode="json"))
    finally:
        app.dependency_overrides.pop(get_current_user)
        app.dependency_overrides.pop(get_coindcx_client)
    assert response.status_code == 200
    assert response.json()["paper_evaluation_eligible"] is False
    assert response.json()["out_of_sample"]["equity_curve"]


def test_walk_forward_route_requires_auth_and_returns_bounded_results() -> None:
    now = datetime.now(timezone.utc)
    shift_ms = int((now - NOW).total_seconds() * 1000)
    sample = [bar.model_copy(update={"time": bar.time + shift_ms}) for bar in bars([100] * 130)]

    class Market:
        async def get_spot_candles(self, pair, interval, limit, start_time, end_time):
            return sample

    data = {"template": request().model_dump(mode="json"), "lookbacks": [3], "thresholds": [0.01]}
    with TestClient(app) as client:
        assert client.post("/api/v1/strategies/walk-forward", json=data).status_code == 401
        app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(id=str(uuid4()))
        app.dependency_overrides[get_coindcx_client] = lambda: Market()
        try:
            response = client.post("/api/v1/strategies/walk-forward", json=data)
            assert response.status_code == 200
            assert response.json()["paper_evaluation_eligible"] is False
            assert len(response.json()["folds"]) == 1
            data["lookbacks"] = [3, 3]
            assert client.post("/api/v1/strategies/walk-forward", json=data).status_code == 422
        finally:
            app.dependency_overrides.pop(get_current_user)
            app.dependency_overrides.pop(get_coindcx_client)
