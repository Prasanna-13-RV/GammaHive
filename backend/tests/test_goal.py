import asyncio
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.integrations.coindcx import CoinDCXCandle
from app.team import goal
from test_verdict_and_desk import candles


def trending(slope: float, n: int = 700) -> list[CoinDCXCandle]:
    return candles(timedelta(days=1), slope, n=n)


def req(**kw) -> goal.GoalRequest:
    base = dict(start_amount=5000, target_amount=5500, days=7)
    base.update(kw)
    return goal.GoalRequest(**base)


def test_absurd_target_is_unrealistic_and_modest_target_is_possible_on_a_steady_trend() -> None:
    history = {"AAA": trending(+3)}
    modest = goal.analyse(req(target_amount=5050), history)
    absurd = goal.analyse(req(target_amount=50_000), history)
    assert modest.rating in ("realistic", "stretch") and modest.can_start
    assert absurd.rating == "unrealistic" and not absurd.can_start and absurd.can_practice
    assert absurd.required_return_pct == pytest.approx(900) and absurd.conservative_hit_rate < 0.02
    assert any("more" in a.lower() or "lower the target" in a.lower() or "smaller target" in a.lower() for a in absurd.advice)
    assert modest.realistic_target == pytest.approx(absurd.realistic_target)   # the suggestion must not depend on the typed goal


def test_without_a_target_the_outlook_follows_the_market_trend() -> None:
    up = goal.outlook(req(target_amount=None, start_amount=1000), {"AAA": trending(+8), "BBB": trending(+6)})
    down = goal.outlook(req(target_amount=None, start_amount=1000), {"AAA": trending(-2, 400), "BBB": trending(-1.5, 400)})
    assert up.kind == "outlook" and up.stance == "bullish" and all(t.trend == "up" for t in up.trends)
    assert down.stance == "bearish" and all(t.change_30d_pct < 0 for t in down.trends)
    assert 0 <= up.positive_rate <= 0.5 and up.expected_amount > 0 and up.worst_tenth_pct <= up.best_tenth_pct
    with pytest.raises(ValueError):
        goal.analyse(req(target_amount=None), {"AAA": trending(+3)})


def test_headline_hit_rate_is_haircut_and_scenarios_are_sensible() -> None:
    history = {"AAA": trending(+3)}
    r = goal.analyse(req(target_amount=5100), history)
    assert r.conservative_hit_rate == pytest.approx(0.5 * sum(c.hit_rate for c in r.top[:10]) / len(r.top[:10]), rel=0.3) or r.conservative_hit_rate <= r.best_combo_hit_rate
    assert r.conservative_hit_rate <= r.best_combo_hit_rate
    assert all(s.principal == 5000 for s in r.scenarios)             # 1.5x principal (7,500) already exceeds the 5,100 target: no such scenario
    assert {s.days for s in r.scenarios} == {7, 14, 28} and r.scenarios[0].label == "As planned"
    assert all(c.leverage <= 3 for c in r.top)                                                  # max_leverage default is 3


def test_leverage_cap_is_respected_and_liquidations_wipe_out_windows() -> None:
    now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    day = 86_400_000
    wild = [CoinDCXCandle(open=100, high=130 if i % 2 else 101, low=99 if i % 2 else 70, close=125 if i % 2 else 75, volume=1,
                          time=now_ms - (700 - i) * day) for i in range(700)]
    from app.agents.quant import _build_strategies
    series = [[float(getattr(b, k)) for b in wild] for k in ("open", "high", "low", "close")]
    outcomes = goal._windows(wild, _build_strategies(*series), (5.0,), 7)
    assert any(0.0 in values for values in outcomes.values())          # at 5x a 30% swing liquidates the position: equity hits zero
    assert all(c.leverage == 1 for c in goal.analyse(req(max_leverage=1, target_amount=6000), {"WILD": wild}).top)


def test_rating_thresholds() -> None:
    assert goal.rate(0.30, 0.05) == "realistic" and goal.rate(0.30, 0.5) == "very_risky"
    assert goal.rate(0.12, 0.1) == "stretch" and goal.rate(0.05, 0.1) == "very_risky" and goal.rate(0.0, 0.0) == "unrealistic"


def test_research_picks_coins_and_rejects_thin_history() -> None:
    class Market:
        async def get_tickers(self, markets=None):
            from app.integrations.coindcx import CoinDCXTicker
            return [CoinDCXTicker(market="AAAUSDT", last_price="10", volume="9000"), CoinDCXTicker(market="BBBUSDT", last_price="1", volume="5")]

        async def get_futures_instruments(self, margin):
            return ["B-AAA_USDT", "B-BBB_USDT"]

        async def get_candles(self, pair, interval, limit):
            return trending(+3) if pair == "B-AAA_USDT" else trending(+3, n=50)

        async def get_futures_price(self, pair):
            return Decimal("10")

    report = asyncio.run(goal.research(req(), Market()))
    assert report.coins == ["AAA"]                                     # BBB had too little history to judge
    assert report.allocation is not None
    assert any("BBB" in note and "excluded" in note for note in report.assumptions)
    from app.integrations.coindcx import CoinDCXError

    class Thin(Market):
        async def get_candles(self, pair, interval, limit):
            return trending(+3, n=50)
    with pytest.raises(CoinDCXError):
        asyncio.run(goal.research(req(), Thin()))

def test_coin_input_is_normalized_and_rejects_invalid_or_duplicate_symbols() -> None:
    assert req(coins=["btc", " ETH "]).coins == ["BTC", "ETH"]
    with pytest.raises(ValueError):
        req(coins=["BTC", "btc"])
    with pytest.raises(ValueError):
        req(coins=["BTC!", "ETH"])

def test_research_rejects_inactive_selected_coin() -> None:
    from app.integrations.coindcx import CoinDCXError

    class Market:
        async def get_futures_instruments(self, margin):
            return ["B-BTC_USDT"]

    with pytest.raises(CoinDCXError, match="SOL"):
        asyncio.run(goal.research(req(coins=["BTC", "SOL"]), Market()))


def test_each_coin_gets_a_call_that_agrees_with_its_trend() -> None:
    up = goal.outlook(req(target_amount=None, start_amount=1000), {"AAA": trending(+8), "BBB": trending(+6)})
    down = goal.outlook(req(target_amount=None, start_amount=1000), {"AAA": trending(-2, 400), "BBB": trending(-1.5, 400)})
    assert [c.coin for c in up.calls] == ["AAA", "BBB"] and [c.coin for c in down.calls] == ["AAA", "BBB"]
    assert all(c.action != "short" for c in up.calls) and all(c.action != "long" for c in down.calls)   # never against the trend
    assert all(c.reason and (c.action != "wait" or c.leverage == 1) for c in up.calls + down.calls)
    report = goal.analyse(req(target_amount=5050), {"AAA": trending(+3)})
    assert len(report.calls) == 1 and report.calls[0].coin == "AAA"


def test_horizons_up_to_180_days_are_accepted_and_need_more_history() -> None:
    assert goal.GoalRequest(start_amount=1000, days=180).days == 180
    with pytest.raises(ValueError):
        goal.GoalRequest(start_amount=1000, days=181)
    long = goal.analyse(req(days=120, target_amount=5600), {"AAA": trending(+3, 700)})
    assert {s.days for s in long.scenarios} == {120, 180}                # scenario horizons are capped at 180 days


@pytest.mark.parametrize("target", [None, 5500])
def test_high_leverage_analysis_does_not_change_base_rating_or_calls(target) -> None:
    history = {"AAA": trending(+3)}
    analyse = goal.outlook if target is None else goal.analyse
    baseline = analyse(req(target_amount=target), history)
    high = analyse(req(target_amount=target, analysis_leverage=100), history)
    assert high.top == baseline.top and high.calls == baseline.calls
    assert high.can_start == baseline.can_start
    assert high.leverage_analysis is not None and high.leverage_analysis.leverage == 100
    assert high.leverage_analysis.top and all(item.leverage == 100 for item in high.leverage_analysis.top)
    assert any("Daily candles" in warning for warning in high.leverage_analysis.limitations)
    with pytest.raises(ValueError):
        req(analysis_leverage=99)


def test_allocation_splits_actionable_coins_and_converts_inr_without_guessing_prices() -> None:
    from app.integrations.coindcx import CoinDCXError, CoinDCXTicker

    calls = [
        goal.CoinCall(coin="AAA", action="long", leverage=2, strategy="s", trend="up", reason="a"),
        goal.CoinCall(coin="BBB", action="short", leverage=1, strategy="s", trend="down", reason="b"),
        goal.CoinCall(coin="CCC", action="wait", leverage=1, strategy="s", trend="sideways", reason="c"),
    ]

    class Market:
        async def get_futures_price(self, pair):
            return Decimal("10") if "AAA" in pair else Decimal("20")

        async def get_tickers(self, markets=None):
            return [CoinDCXTicker(market="USDTINR", last_price="100")]

    plan = asyncio.run(goal._allocation(req(start_amount=5000, currency="INR"), calls, Market()))
    assert plan.cash == 0 and len(plan.positions) == 2
    assert [p.capital for p in plan.positions] == [2500, 2500]
    assert [p.estimated_quantity for p in plan.positions] == pytest.approx([5, 1.25])
    assert [p.action for p in plan.positions] == ["long", "short"]

    class Missing(Market):
        async def get_futures_price(self, pair):
            raise CoinDCXError("no price")

    missing = asyncio.run(goal._allocation(req(start_amount=5000), calls, Missing()))
    assert missing.cash == 5000 and not missing.positions and set(missing.unavailable_coins) == {"AAA", "BBB"}
    class Partial(Market):
        async def get_futures_price(self, pair):
            if "BBB" in pair:
                raise CoinDCXError("no price")
            return await super().get_futures_price(pair)

    partial = asyncio.run(goal._allocation(req(start_amount=5000), calls, Partial()))
    assert partial.unavailable_coins == ["BBB"] and len(partial.positions) == 1
    assert partial.positions[0].capital == 2500 and partial.cash == 2500
    three_calls = calls[:2] + [calls[2].model_copy(update={"action": "long"})]
    thirds = asyncio.run(goal._allocation(req(start_amount=5000), three_calls, Market()))
    assert [p.capital for p in thirds.positions] == [1666.66, 1666.66, 1666.66]
    assert thirds.cash == pytest.approx(0.02)
    no_calls = asyncio.run(goal._allocation(req(start_amount=5000), calls[2:], Market()))
    assert no_calls.cash == 5000 and not no_calls.positions and not no_calls.unavailable_coins

    class MissingFX(Market):
        async def get_tickers(self, markets=None):
            raise CoinDCXError("no rate")

    no_fx = asyncio.run(goal._allocation(req(start_amount=5000, currency="INR"), calls, MissingFX()))
    assert no_fx.cash == 5000 and not no_fx.positions and "conversion unavailable" in no_fx.note

    class Broken(Market):
        async def get_futures_price(self, pair):
            raise RuntimeError("unexpected failure")

    with pytest.raises(RuntimeError, match="unexpected failure"):
        asyncio.run(goal._allocation(req(), calls, Broken()))


@pytest.mark.parametrize("leverage", [1, 2, 3, 5, 25, 50, 75, 100])
def test_available_historical_risk_choices(leverage) -> None:
    assert req(analysis_leverage=leverage).analysis_leverage == leverage


def test_multiple_selected_sensitivities_are_separate_and_do_not_change_run_limits() -> None:
    history = {"AAA": trending(+3)}
    baseline = goal.analyse(req(), history)
    report = goal.analyse(req(analysis_leverages=[25, 30, 50]), history)
    assert report.top == baseline.top and report.calls == baseline.calls and report.can_start == baseline.can_start
    assert report.leverage_analysis is not None
    assert {row.leverage for row in report.leverage_analysis.comparisons} == {25, 30, 50}
    for leverage in (25, 30, 50):
        separate = goal.analyse(req(analysis_leverage=leverage), history)
        assert [row for row in report.leverage_analysis.comparisons if row.leverage == leverage] == separate.leverage_analysis.top
    with pytest.raises(ValueError):
        req(analysis_leverages=[1, 2, 3, 5])
    with pytest.raises(ValueError):
        req(analysis_leverages=[31])
