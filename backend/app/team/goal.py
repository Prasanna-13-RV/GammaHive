"""Goal planner: is 'turn A into B within N days' realistic, and what would make it so?

The answer comes from history, not opinion. Every strategy in the tournament (several coins, leverage 1x-5x,
fees and slippage included, liquidation enforced) is replayed over every rolling N-day window of the last
~1000 days. We count how often a window reached the target and how often it lost half or more. Picking the best
of many back-tests flatters the result, so the headline number is deliberately haircut. History is not a forecast.
"""
import asyncio
import statistics
from datetime import datetime, timezone
from decimal import Decimal, ROUND_DOWN
import math
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from starlette.concurrency import run_in_threadpool

from app.agents.quant import FEE_PCT, SLIP_PCT, _build_strategies, _positions, simulate
from app.integrations.coindcx import CoinDCXCandle, CoinDCXError, CoinDCXPublicClient

STEP = 4
RUIN = 0.5            # "ruin" = ending a window with half the money or less
HAIRCUT = 0.5
LEVERAGES = (1.0, 2.0, 3.0, 5.0)
MAX_DAYS = 180       # windows must still fit ~1000 daily candles after the 200-bar warm-up, at least 20 times
Rating = Literal["realistic", "stretch", "very_risky", "unrealistic"]
AnalysisLeverage = Literal[1, 2, 3, 5, 25, 30, 50, 75, 100]


class GoalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    start_amount: float = Field(gt=0, le=1e9)
    target_amount: float | None = Field(default=None, gt=0, le=1e12)   # None: no money goal, follow the market trend
    days: int = Field(ge=1, le=MAX_DAYS)
    mode: Literal["paper", "live_assist"] = "paper"
    coins: list[str] = Field(default_factory=list, max_length=6)
    max_leverage: float = Field(default=3, ge=1, le=5)
    currency: Literal["USDT", "INR"] = "USDT"
    analysis_leverage: AnalysisLeverage | None = None
    analysis_leverages: list[AnalysisLeverage] = Field(default_factory=list, max_length=3)

    @field_validator("coins")
    @classmethod
    def validate_coins(cls, coins: list[str]) -> list[str]:
        normalized = [coin.strip().upper() for coin in coins]
        if any(not (2 <= len(coin) <= 12 and coin.isascii() and coin.isalnum()) for coin in normalized):
            raise ValueError("Coins must be 2-12 letter or digit ticker symbols.")
        if len(set(normalized)) != len(normalized):
            raise ValueError("Choose each coin only once.")
        return normalized


class Combo(BaseModel):
    coin: str
    strategy: str
    leverage: float
    hit_rate: float
    ruin_rate: float
    median_multiple: float
    p10_multiple: float
    p90_multiple: float
    windows: int


class Scenario(BaseModel):
    label: str
    principal: float
    days: int
    required_return_pct: float
    conservative_hit_rate: float
    ruin_rate: float
    rating: Rating


class CoinTrend(BaseModel):
    coin: str
    price: float
    change_7d_pct: float
    change_30d_pct: float
    above_50d_average: bool
    trend: Literal["up", "down", "sideways"]


class CoinCall(BaseModel):
    """The team's current call for one coin: what its best back-tested strategy says today, checked against the trend."""
    coin: str
    action: Literal["long", "short", "wait"]
    leverage: float
    strategy: str
    trend: Literal["up", "down", "sideways"]
    reason: str


class LeverageAnalysis(BaseModel):
    leverage: int
    top: list[Combo]
    limitations: list[str]
    comparisons: list[Combo] = []


class Allocation(BaseModel):
    coin: str
    action: Literal["long", "short"]
    leverage: float
    capital: float
    price_usdt: float
    estimated_quantity: float


class AllocationPlan(BaseModel):
    currency: Literal["USDT", "INR"]
    positions: list[Allocation]
    cash: float
    unavailable_coins: list[str]
    as_of: datetime
    note: str


class GoalReport(BaseModel):
    kind: Literal["goal"] = "goal"
    rating: Rating
    headline: str
    required_return_pct: float
    required_per_day_pct: float
    conservative_hit_rate: float
    best_combo_hit_rate: float
    ruin_rate: float
    typical_outcome_pct: float
    worst_tenth_pct: float
    top: list[Combo]
    scenarios: list[Scenario]
    advice: list[str]
    calls: list[CoinCall] = []
    realistic_target: float
    can_start: bool
    can_practice: bool
    coins: list[str]
    windows: int
    assumptions: list[str]
    leverage_analysis: LeverageAnalysis | None = None
    allocation: AllocationPlan | None = None


def rate(conservative_hit: float, ruin: float) -> Rating:
    if conservative_hit >= 0.25 and ruin <= 0.2:
        return "realistic"
    if conservative_hit >= 0.10 and ruin <= 0.35:
        return "stretch"
    if conservative_hit >= 0.02:
        return "very_risky"
    return "unrealistic"


def _quantile(values: list[float], q: float) -> float:
    ordered = sorted(values)
    return ordered[min(int(q * len(ordered)), len(ordered) - 1)]


def _windows(daily: list[CoinDCXCandle], strategies, levs, horizon: int) -> dict[tuple[str, float], list[float]]:
    """End-of-window equity multiples for every (strategy, leverage) over every rolling `horizon`-bar window."""
    bars = sorted(daily, key=lambda c: c.time)
    o, h, l, c = ([float(getattr(b, k)) for b in bars] for k in ("open", "high", "low", "close"))
    cost = (FEE_PCT + SLIP_PCT) / 100
    breaks = [i for i in range(len(bars) - 1) if bars[i + 1].time - bars[i].time > 10 * 86_400_000]
    out: dict[tuple[str, float], list[float]] = {}
    for name, _family, sig in strategies:
        pos = _positions(sig, len(c))
        for lev in levs:
            results = []
            for start in range(200, len(c) - horizon - 1, STEP):       # skip the indicator warm-up
                end = start + horizon + 1
                if any(start <= b < end - 1 for b in breaks):
                    continue                                              # never span a hole in CoinDCX's history
                eq, _liq, _n = simulate(pos[start:end], o[start:end], h[start:end], l[start:end], c[start:end], lev, cost)
                results.append(eq[-1])
            out[(name, lev)] = results
    return out


def _evaluate(all_windows: dict, required_multiple: float) -> tuple[list[Combo], float, float, float]:
    """Rank combos and return (ranked combos, conservative hit rate, best hit rate, ruin rate of the leaders)."""
    ranked = []
    for (coin, strategy, lev), values in all_windows.items():
        if len(values) < 20:
            continue
        hit = sum(v >= required_multiple for v in values) / len(values)
        ruin = sum(v <= RUIN for v in values) / len(values)
        ranked.append(Combo(coin=coin, strategy=strategy, leverage=lev, hit_rate=hit, ruin_rate=ruin,
                            median_multiple=statistics.median(values), p10_multiple=_quantile(values, 0.1),
                            p90_multiple=_quantile(values, 0.9), windows=len(values)))
    ranked.sort(key=lambda x: x.hit_rate - x.ruin_rate, reverse=True)
    if not ranked:
        return [], 0.0, 0.0, 0.0
    leaders = ranked[:10]
    mean_hit = sum(x.hit_rate for x in leaders) / len(leaders)
    return ranked, mean_hit * HAIRCUT, ranked[0].hit_rate, sum(x.ruin_rate for x in leaders) / len(leaders)


def _strategies(candles: list[CoinDCXCandle]):
    bars = sorted(candles, key=lambda c: c.time)
    return _build_strategies(*([float(getattr(b, k)) for b in bars] for k in ("open", "high", "low", "close")))


def _calls(ranked: list[Combo], strategies_by_coin: dict, history: dict[str, list[CoinDCXCandle]],
           trends: dict[str, CoinTrend]) -> list[CoinCall]:
    """Per coin: the position its best strategy holds after the latest daily close, kept only when the trend agrees."""
    calls = []
    for coin in sorted(history):
        best = next((x for x in ranked if x.coin == coin), None)
        trend = trends[coin]
        if best is None:
            calls.append(CoinCall(coin=coin, action="wait", leverage=1, strategy="-", trend=trend.trend,
                                  reason="Not enough history to test strategies on this coin."))
            continue
        sig = next(s for name, _f, s in strategies_by_coin[coin] if name == best.strategy)
        side = sig(len(history[coin]) - 1)
        word = {1: "long", -1: "short", 0: "flat"}[side]
        if best.median_multiple <= 1.0:
            action, reason = "wait", f"Its best strategy ({best.strategy}) lost money in a typical window, so there is no edge to trade."
        elif side == 0:
            action, reason = "wait", f"{best.strategy} has no position right now; wait for its next signal."
        elif (side == 1 and trend.trend == "down") or (side == -1 and trend.trend == "up"):
            action = "wait"
            reason = (f"{best.strategy} says {word}, but the 30-day trend is {trend.trend}. "
                      f"Wait until both agree{' (e.g. the bounce fails before shorting)' if trend.trend == 'down' else ''}.")
        else:
            action = "long" if side == 1 else "short"
            reason = (f"{best.strategy} is {word} and the trend is {trend.trend} "
                      f"(7d {trend.change_7d_pct:+.1f}%, 30d {trend.change_30d_pct:+.1f}%).")
            if trend.trend == "down" and trend.change_7d_pct > 3 and action == "short":
                reason += " Price bounced this week, so enter on weakness, not into the bounce."
        calls.append(CoinCall(coin=coin, action=action, leverage=best.leverage if action != "wait" else 1,
                              strategy=best.strategy, trend=trend.trend, reason=reason))
    return calls


def _leverage_note(ranked: list[Combo]) -> str | None:
    """Why the leader uses the leverage it does: compare its bad tail at 1x with the highest leverage tested."""
    if not ranked:
        return None
    lead = ranked[0]
    same = {x.leverage: x for x in ranked if x.coin == lead.coin and x.strategy == lead.strategy}
    low, high = same.get(1.0), same.get(max(same))
    if lead.leverage == 1.0 and high is not None and high.leverage > 1 and high.p10_multiple < low.p10_multiple:
        ruin = f", and losing half or more went from {low.ruin_rate:.0%} to {high.ruin_rate:.0%}" if high.ruin_rate > low.ruin_rate else ""
        return (f"Why 1x: with {lead.coin} · {lead.strategy}, a bad window (10th percentile) was {(low.p10_multiple - 1) * 100:+.1f}% at 1x "
                f"but {(high.p10_multiple - 1) * 100:+.1f}% at {high.leverage:g}x{ruin}. "
                "Leverage multiplies losses as much as gains, so the safest edge wins the ranking.")
    return None


def _leverage_analysis(req: GoalRequest, history: dict[str, list[CoinDCXCandle]],
                       strategies_by_coin: dict) -> LeverageAnalysis | None:
    leverages = list(dict.fromkeys(req.analysis_leverages or ([req.analysis_leverage] if req.analysis_leverage is not None else [])))
    if not leverages:
        return None
    windows = {}
    for coin, candles in history.items():
        for (strategy, leverage), values in _windows(
            candles, strategies_by_coin[coin], tuple(float(value) for value in leverages), req.days
        ).items():
            windows[(coin, strategy, leverage)] = values
    required = req.target_amount / req.start_amount if req.target_amount is not None else 1.0 + 1e-9
    ranked, _, _, _ = _evaluate(windows, required)
    return LeverageAnalysis(
        leverage=leverages[0],
        top=[item for item in ranked if item.leverage == leverages[0]][:6],
        comparisons=[item for leverage in leverages for item in [c for c in ranked if c.leverage == leverage][:6]],
        limitations=[
            "Experimental historical sensitivity only; this does not change run risk limits or start eligibility.",
            "Daily candles cannot establish intraday execution order or exact liquidation. High-leverage results can be very inaccurate.",
            "Simplified fees and liquidation; funding, maintenance tiers, contract limits, gaps and fills are not fully modelled.",
            "Historical results are not a forecast or an executable trading recommendation.",
        ],
    )


def analyse(req: GoalRequest, history: dict[str, list[CoinDCXCandle]]) -> GoalReport:
    """Pure function of the history (so it is testable and repeatable)."""
    if req.target_amount is None:
        raise ValueError("analyse() needs a target; use outlook() for market-led runs.")
    levs = tuple(x for x in LEVERAGES if x <= req.max_leverage)
    horizons = sorted({req.days, min(req.days * 2, MAX_DAYS), min(req.days * 4, MAX_DAYS)})
    strategies_by_coin = {coin: _strategies(candles) for coin, candles in history.items()}
    windows: dict[int, dict] = {}
    for hz in horizons:
        merged: dict = {}
        for coin, candles in history.items():
            for (name, lev), vals in _windows(candles, strategies_by_coin[coin], levs, hz).items():
                merged[(coin, name, lev)] = vals
        windows[hz] = merged

    required = req.target_amount / req.start_amount
    ranked, cons, best_hit, ruin = _evaluate(windows[req.days], required)
    rating_now = rate(cons, ruin)
    leaders = ranked[:10]
    pooled = [v for x in leaders for v in windows[req.days][(x.coin, x.strategy, x.leverage)]] or [1.0]
    typical, worst = sum(pooled) / len(pooled), _quantile(pooled, 0.1)

    scenarios: list[Scenario] = []
    for hz in horizons:
        for mult in (1.0, 1.5, 2.0, 3.0):
            principal = req.start_amount * mult
            if (mult != 1.0 and hz != req.days) or (mult != 1.0 and principal * 1.02 >= req.target_amount):
                continue  # more money only matters while there is still something left to earn
            _r, c2, _b, ru = _evaluate(windows[hz], req.target_amount / principal)
            label = ("As planned" if mult == 1 and hz == req.days else
                     f"Start with {principal:,.0f}" if hz == req.days else f"Give it {hz} days")
            scenarios.append(Scenario(label=label, principal=principal, days=hz, required_return_pct=(req.target_amount / principal - 1) * 100,
                                      conservative_hit_rate=c2, ruin_rate=ru, rating=rate(c2, ru)))

    # Rank by median outcome among low-ruin strategies so the suggested target does not depend on the typed goal.
    safe = [x for x in _evaluate(windows[req.days], 1.0)[0] if x.ruin_rate <= 0.05]
    neutral = sorted(safe, key=lambda x: x.median_multiple, reverse=True)[:10]
    neutral_pool = [v for x in neutral for v in windows[req.days][(x.coin, x.strategy, x.leverage)]] or [1.0]
    realistic_target = req.start_amount * max(_quantile(neutral_pool, 0.75), 1.0)
    advice: list[str] = []
    if rating_now in ("realistic", "stretch"):
        advice.append(f"On past data the best strategies reached this {best_hit:.0%} of the time, but about {ruin:.0%} of attempts lost half the money or more. Treat it as a stretch, not a plan.")
    else:
        advice.append(f"Going from {req.start_amount:,.0f} to {req.target_amount:,.0f} in {req.days} day(s) needs {(required - 1) * 100:,.0f}% "
                      f"({((required ** (1 / req.days)) - 1) * 100:,.1f}% per day, compounded). Over the last ~1000 days the best strategies "
                      f"averaged {(typical - 1) * 100:+.1f}% over a {req.days}-day window; the worst tenth of windows ended at {(worst - 1) * 100:+.1f}%.")
    ok = [s for s in scenarios if s.rating in ("realistic", "stretch") and s.label != "As planned"]
    more_money = next((s for s in ok if s.days == req.days), None)
    more_time = next((s for s in sorted(ok, key=lambda s: s.days) if s.principal == req.start_amount), None)
    if rating_now not in ("realistic", "stretch"):
        if more_money:
            advice.append(f"Adding principal helps most: starting with about {more_money.principal:,.0f} makes the same target a {more_money.rating.replace('_', ' ')} goal.")
        if more_time:
            advice.append(f"More time also helps: {more_time.days} days turns it into a {more_time.rating.replace('_', ' ')} goal.")
        if not more_money and not more_time:
            advice.append("Even with more money or more time, history does not support this target. Lower the target, or treat it as a long-term goal.")
        good = realistic_target / req.start_amount
        if good > 1.005:
            advice.append(f"A target the best strategies reached in about one {req.days}-day window out of four is roughly {realistic_target:,.0f} "
                          f"(+{(good - 1) * 100:.1f}%). Even that is not a promise.")
        else:
            advice.append("Even the best strategies did not make money in three out of four windows of this length, so a smaller target would not be safe either.")
    if leaders and leaders[0].leverage >= 3:
        advice.append("The leaders rely on high leverage, which also multiplies fees and the chance of liquidation. The app will not raise leverage to catch up.")
    lev_note = _leverage_note(ranked)
    if lev_note:
        advice.append(lev_note)
    advice.append("Trading costs (about 0.2% of position size per round trip) are included. Many small trades quickly eat a small edge, so waiting is part of the plan.")
    calls = _calls(ranked, strategies_by_coin, history, {c: _trend(c, history[c]) for c in history})
    headline = {"realistic": "Possible on past data", "stretch": "A stretch: possible but risky",
                "very_risky": "Very risky: history rarely supports this", "unrealistic": "Not realistic on past data"}[rating_now]
    return GoalReport(
        rating=rating_now, headline=headline, required_return_pct=(required - 1) * 100,
        required_per_day_pct=((required ** (1 / req.days)) - 1) * 100, conservative_hit_rate=cons, best_combo_hit_rate=best_hit,
        ruin_rate=ruin, typical_outcome_pct=(typical - 1) * 100, worst_tenth_pct=(worst - 1) * 100, top=ranked[:6], scenarios=scenarios,
        advice=advice, calls=calls, realistic_target=realistic_target, can_start=rating_now in ("realistic", "stretch"),
        can_practice=True, coins=sorted(history), windows=sum(len(v) for v in windows[req.days].values()),
        leverage_analysis=_leverage_analysis(req, history, strategies_by_coin),
        assumptions=[
            f"Costs: {FEE_PCT}% fee + {SLIP_PCT}% slippage per side. Funding is not modelled.",
            "Daily candles; each window starts flat and follows each strategy's signals. Liquidation is enforced bar by bar.",
            f"The headline hit rate is halved ({HAIRCUT:.0%}) because choosing the best of many back-tests overstates what to expect.",
            "Past windows overlap, so they are not independent samples. This is not a forecast.",
            "Real trading adds things history cannot show: gaps, outages, fills worse than assumed.",
        ])


class MarketOutlook(BaseModel):
    """What the team expects when there is no money goal: it follows the market trend."""
    kind: Literal["outlook"] = "outlook"
    stance: Literal["bullish", "bearish", "mixed"]
    headline: str
    days: int
    positive_rate: float          # share of past windows the leading strategies ended above the start (haircut)
    ruin_rate: float
    typical_outcome_pct: float
    worst_tenth_pct: float
    best_tenth_pct: float
    expected_amount: float        # start_amount moved by the typical outcome, in the request's currency
    trends: list[CoinTrend]
    top: list[Combo]
    advice: list[str]
    calls: list[CoinCall] = []
    can_start: bool = True
    can_practice: bool = True
    coins: list[str]
    windows: int
    assumptions: list[str]
    leverage_analysis: LeverageAnalysis | None = None
    allocation: AllocationPlan | None = None


def _trend(coin: str, candles: list[CoinDCXCandle]) -> CoinTrend:
    closes = [float(b.close) for b in sorted(candles, key=lambda c: c.time)]
    last = closes[-1]
    ch7, ch30 = (last / closes[-8] - 1) * 100, (last / closes[-31] - 1) * 100
    above = last > sum(closes[-50:]) / 50
    trend = "up" if ch30 > 3 and above else "down" if ch30 < -3 and not above else "sideways"
    return CoinTrend(coin=coin, price=last, change_7d_pct=round(ch7, 2), change_30d_pct=round(ch30, 2), above_50d_average=above, trend=trend)


def outlook(req: GoalRequest, history: dict[str, list[CoinDCXCandle]]) -> MarketOutlook:
    """Market-led view for runs without a goal. Pure function of the history."""
    levs = tuple(x for x in LEVERAGES if x <= req.max_leverage)
    merged: dict = {}
    strategies_by_coin = {coin: _strategies(candles) for coin, candles in history.items()}
    for coin, candles in history.items():
        for (name, lev), vals in _windows(candles, strategies_by_coin[coin], levs, req.days).items():
            merged[(coin, name, lev)] = vals
    ranked, positive, _best, ruin = _evaluate(merged, 1.0 + 1e-9)
    leaders = ranked[:10]
    pooled = [v for x in leaders for v in merged[(x.coin, x.strategy, x.leverage)]] or [1.0]
    typical, worst, best = sum(pooled) / len(pooled), _quantile(pooled, 0.1), _quantile(pooled, 0.9)
    trends = [_trend(c, history[c]) for c in sorted(history)]
    ups, downs = sum(t.trend == "up" for t in trends), sum(t.trend == "down" for t in trends)
    stance = "bullish" if ups > len(trends) / 2 else "bearish" if downs > len(trends) / 2 else "mixed"
    headline = {"bullish": "Market trending up: the team will lean long, with stops",
                "bearish": "Market trending down: the team will favour shorts or stay in cash",
                "mixed": "Mixed market: the team will be selective and wait for clear setups"}[stance]
    advice = [f"No money goal set, so the team follows the trend and protects capital first. Over past {req.days}-day windows the leading "
              f"strategies ended above the start about {positive:.0%} of the time (after a {HAIRCUT:.0%} haircut).",
              f"Typical outcome {(typical - 1) * 100:+.1f}%; the worst tenth of windows ended at {(worst - 1) * 100:+.1f}%, the best tenth at {(best - 1) * 100:+.1f}%."]
    if stance == "bearish":
        advice.append("Most coins are below their 50-day average. Expect fewer trades and more time in cash.")
    if leaders and leaders[0].leverage >= 3:
        advice.append("The leaders use high leverage; the risk agent still caps leverage and loss per trade.")
    lev_note = _leverage_note(ranked)
    if lev_note:
        advice.append(lev_note)
    calls = _calls(ranked, strategies_by_coin, history, {t.coin: t for t in trends})
    return MarketOutlook(
        stance=stance, headline=headline, days=req.days, positive_rate=positive, ruin_rate=ruin,
        typical_outcome_pct=(typical - 1) * 100, worst_tenth_pct=(worst - 1) * 100, best_tenth_pct=(best - 1) * 100,
        expected_amount=round(req.start_amount * typical, 2), trends=trends, top=ranked[:6], advice=advice, calls=calls,
        coins=sorted(history), windows=sum(len(v) for v in merged.values()),
        leverage_analysis=_leverage_analysis(req, history, strategies_by_coin),
        assumptions=[f"Costs: {FEE_PCT}% fee + {SLIP_PCT}% slippage per side.",
                     "Trend = 30-day change and position against the 50-day average on daily candles.",
                     "History is not a forecast; past windows overlap."])


async def _allocation(req: GoalRequest, calls: list[CoinCall], market: CoinDCXPublicClient) -> AllocationPlan:
    active = [call for call in calls if call.action != "wait"]
    note = ("Illustrative equal split among actionable signals, not orders or guaranteed returns; the entire amount can be exposed. "
            "A signal without a usable quote keeps its share in cash; allocation rounding also stays in cash. "
            "The combined portfolio is not backtested; strategy hit rates do not describe it. "
            "Uses the latest available futures trade; "
            "prices can be stale. Quantity excludes fees, contract increments and exchange limits. "
            "Quotes are for USDT-margined futures; INR estimates use USDT/INR conversion, not INR futures quotes. "
            "Short means opening a short, not selling owned coins. Diversification does not eliminate loss.")
    if not active:
        return AllocationPlan(currency=req.currency, positions=[], cash=req.start_amount,
                              unavailable_coins=[], as_of=datetime.now(timezone.utc), note=note)
    results = await asyncio.gather(
        *(market.get_futures_price(f"B-{call.coin}_USDT") for call in active),
        market.get_tickers(["USDTINR"]) if req.currency == "INR" else asyncio.sleep(0, result=None),
        return_exceptions=True,
    )
    for result in results:
        if isinstance(result, BaseException) and not isinstance(result, CoinDCXError):
            raise result
    fx_result = results[-1]
    rate = 1.0
    if req.currency == "INR":
        if isinstance(fx_result, BaseException):
            rate = 0.0
        else:
            rate = next((float(t.last_price) for t in fx_result
                         if t.market == "USDTINR" and t.last_price.is_finite() and t.last_price > 0), 0.0)
    if not math.isfinite(rate) or rate <= 0:
        return AllocationPlan(currency=req.currency, positions=[], cash=req.start_amount,
                              unavailable_coins=[call.coin for call in active], as_of=datetime.now(timezone.utc),
                              note=note + " USDT/INR conversion unavailable; all capital remains unallocated.")
    priced = []
    unavailable = []
    for call, result in zip(active, results[:-1]):
        if isinstance(result, BaseException) or not math.isfinite(float(result)) or float(result) <= 0:
            unavailable.append(call.coin)
        else:
            priced.append((call, float(result)))
    principal = Decimal(str(req.start_amount))
    share_decimal = (principal / len(active)).quantize(Decimal("0.01"), rounding=ROUND_DOWN)
    share = float(share_decimal)
    usable = [(call, price) for call, price in priced
              if math.isfinite(share / rate * call.leverage / price)
              and share / rate * call.leverage / price > 0]
    unavailable.extend(call.coin for call, price in priced if (call, price) not in usable)
    positions = [Allocation(coin=call.coin, action=call.action, leverage=call.leverage,
                            capital=share, price_usdt=price,
                            estimated_quantity=share / rate * call.leverage / price)
                 for call, price in usable]
    cash = float(principal - share_decimal * len(positions))
    return AllocationPlan(currency=req.currency, positions=positions, cash=cash,
                          unavailable_coins=unavailable, as_of=datetime.now(timezone.utc), note=note)


async def research(req: GoalRequest, market: CoinDCXPublicClient) -> GoalReport | MarketOutlook:
    coins = req.coins
    if coins:
        futures = set(await market.get_futures_instruments("USDT"))
        unavailable = [coin for coin in coins if f"B-{coin}_USDT" not in futures]
        if unavailable:
            raise CoinDCXError("Not active CoinDCX USDT futures coins: " + ", ".join(unavailable))
    if not coins:  # the most-traded futures coins
        tickers = await market.get_tickers()
        futures = set(await market.get_futures_instruments("USDT"))
        ranked = sorted(((float(t.last_price) * float(t.volume or 0), t.market[:-4]) for t in tickers
                         if t.market.endswith("USDT") and f"B-{t.market[:-4]}_USDT" in futures), reverse=True)
        coins = [sym for _t, sym in ranked[:5]]
    results = await asyncio.gather(*(market.get_candles(f"B-{c}_USDT", "1d", 1000) for c in coins), return_exceptions=True)
    need = max(400, 200 + req.days + 1 + 20 * STEP)   # warm-up + one window + at least 20 window starts
    history = {c: r for c, r in zip(coins, results) if not isinstance(r, BaseException) and len(r) >= need}
    if not history:
        raise CoinDCXError("Not enough price history was available to judge this goal.")
    report = await run_in_threadpool(outlook if req.target_amount is None else analyse, req, history)
    missing = sorted(set(coins) - set(history))
    if missing:
        report.assumptions.append(f"Insufficient or unavailable history for {', '.join(missing)}; those coins were excluded.")
    report.allocation = await _allocation(req, report.calls, market)
    return report
