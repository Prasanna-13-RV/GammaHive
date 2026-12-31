"""Options Desk agent: model-priced option ideas sized to the user's budget.

CoinDCX publishes no options chain through its API, so premiums here are
Black-Scholes estimates from the asset's recent realized volatility. They guide
strike/expiry choice and sizing; always compare with the live premium before trading.
"""
import math
from datetime import datetime, timedelta
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel

from app.agents.technical import Evidence
from app.agents.verdict import TradePlan, VerdictMessage, fnum
from app.integrations.coindcx import CoinDCXCandle
from app.options.analytics import ManualOptionInput, OptionDataError, calculate_option

EXPIRY_DAYS = (7, 14, 30)
OTM_STEPS = (0.0, 0.03, 0.06)


class OptionIdea(BaseModel):
    option_type: Literal["call", "put"]
    expiry: datetime
    days_to_expiry: int
    strike: float
    moneyness: str
    premium_per_unit: float
    units: float  # underlying units the budget buys
    cost: float  # = max loss for a long option
    breakeven: float
    breakeven_move_pct: float
    prob_profit: float  # model probability of finishing beyond breakeven
    scenario_price: float  # underlying after a one-standard-deviation move in our direction by expiry
    scenario_payoff: float  # profit/loss on the whole position in that scenario
    scenario_roi_pct: float
    delta: float
    theta_per_day: float  # for the whole position
    recommended: bool = False


class OptionsDeskPayload(BaseModel):
    status: Literal["ready", "no_trade"]
    summary: str
    underlying: str
    quote_currency: str
    spot: float
    budget: float
    volatility_used: float
    direction: Literal["call", "put"] | None
    ideas: list[OptionIdea]
    caveats: list[str]


class OptionsDeskMessage(BaseModel):
    message_id: UUID
    conversation_id: UUID
    task_id: UUID
    sender_agent: Literal["options_desk"] = "options_desk"
    receiver_agent: str = "user"
    instrument: str
    message_type: str = "options_ideas"
    timestamp: datetime
    evidence: list[Evidence] = []
    data_source: str = "Black-Scholes model on CoinDCX candles (no exchange options feed)"
    confidence: float | None = None
    payload: OptionsDeskPayload
    status: str = "partial"


def realized_volatility(daily: list[CoinDCXCandle], window: int = 30) -> float | None:
    closes = [float(c.close) for c in sorted(daily, key=lambda c: c.time)][-(window + 1):]
    if len(closes) < 8:
        return None
    rets = [math.log(b / a) for a, b in zip(closes, closes[1:]) if a > 0 and b > 0]
    if len(rets) < 7:
        return None
    mean = sum(rets) / len(rets)
    var = sum((r - mean) ** 2 for r in rets) / (len(rets) - 1)
    return math.sqrt(var) * math.sqrt(365)


def _norm_cdf(x: float) -> float:
    return 0.5 * math.erfc(-x / math.sqrt(2))


def _prob_beyond(spot: float, level: float, vol: float, years: float, above: bool) -> float:
    d = (math.log(spot / level) - 0.5 * vol * vol * years) / (vol * math.sqrt(years))
    return _norm_cdf(d) if above else _norm_cdf(-d)


def build_options_desk(
    pair: str, conversation_id: UUID, verdict: VerdictMessage, daily: list[CoinDCXCandle],
    budget: float, now: datetime,
) -> OptionsDeskMessage:
    underlying = pair[2:].split("_", 1)[0]
    quote = pair.rsplit("_", 1)[-1]
    v = verdict.payload
    spot = v.price or 0.0
    vol = realized_volatility(daily)
    caveats = [
        "CoinDCX exposes no options chain via its API: premiums are model estimates (Black-Scholes, 0% rate), not exchange quotes.",
        f"Volatility used: {'recent 30-day realized' if vol else 'default 60%'}; real implied volatility is usually higher, so real premiums are often pricier.",
        "A long option can lose its whole premium. Cost shown equals the maximum loss.",
    ]
    vol_used = min(max(vol if vol else 0.6, 0.2), 3.0)

    def done(status: str, summary: str, direction=None, ideas=None) -> OptionsDeskMessage:
        return OptionsDeskMessage(
            message_id=uuid4(), conversation_id=conversation_id, task_id=uuid4(), instrument=pair,
            timestamp=now, confidence=verdict.confidence,
            payload=OptionsDeskPayload(
                status=status, summary=summary, underlying=underlying, quote_currency=quote, spot=spot,
                budget=budget, volatility_used=round(vol_used, 3), direction=direction,
                ideas=ideas or [], caveats=caveats,
            ),
        )

    if spot <= 0 or v.action == "no_signal":
        return done("no_trade", "No reliable price/signal, so no option ideas.")
    if v.action == "hold":
        return done("no_trade", "The verdict is WAIT. Buying options in a directionless market mostly pays "
                    "time decay, so the desk is standing aside.")
    direction: Literal["call", "put"] = "call" if v.action in ("buy", "strong_buy") else "put"
    sign = 1 if direction == "call" else -1
    ideas: list[OptionIdea] = []
    for days in EXPIRY_DAYS:
        expiry = now + timedelta(days=days)
        years = days / 365
        for step in OTM_STEPS:
            strike = float(f"{spot * (1 + sign * step):.4g}") if spot < 1000 else round(spot * (1 + sign * step))
            try:
                a = calculate_option(ManualOptionInput(
                    instrument=f"{underlying}-{direction}-{strike:g}-{expiry:%Y%m%d}", underlying=underlying,
                    quote_currency=quote, option_type=direction, exercise_style="european",
                    settlement="cash_linear", expiry=expiry, observed_at=now, underlying_price=spot,
                    strike=strike, implied_volatility=vol_used, risk_free_rate=0, continuous_yield=0,
                    contract_multiplier=1,
                ), now)
            except (OptionDataError, ValueError):
                continue
            prem = a.theoretical_price_per_unit
            if prem <= 0:
                continue
            units = budget / prem
            breakeven = strike + sign * prem
            scenario = spot * (1 + sign * vol_used * math.sqrt(years))
            payoff = (max(0.0, sign * (scenario - strike)) - prem) * units
            roi = payoff / budget * 100
            ideas.append(OptionIdea(
                option_type=direction, expiry=expiry, days_to_expiry=days, strike=strike,
                moneyness="At the money" if step == 0 else f"{step * 100:.0f}% out of the money",
                premium_per_unit=prem, units=units, cost=budget, breakeven=breakeven,
                breakeven_move_pct=(breakeven / spot - 1) * 100,
                prob_profit=_prob_beyond(spot, breakeven, vol_used, years, above=direction == "call"),
                scenario_price=scenario, scenario_payoff=payoff, scenario_roi_pct=roi, delta=a.delta_per_unit * units,
                theta_per_day=a.theta_per_calendar_day * units,
            ))
    if not ideas:
        return done("no_trade", "Could not price any contracts.")
    # Prefer ideas that pay well in a typical move, are likely enough, and don't bleed premium too fast.
    def merit(i: OptionIdea) -> float:
        decay = abs(i.theta_per_day) / budget
        return i.scenario_roi_pct * i.prob_profit - decay * 300
    best = max(ideas, key=merit)
    best.recommended = True
    ideas.sort(key=lambda i: (i.days_to_expiry, abs(i.strike - spot)))
    word = "call (profits if price rises)" if direction == "call" else "put (profits if price falls)"
    summary = (
        f"Verdict is {v.label}, so the desk favours a long {word}. With {budget:,.0f} {quote} the best-balanced "
        f"idea is the {best.days_to_expiry}-day {fnum(best.strike)} {direction}: about {fnum(best.units)} {underlying}, "
        f"max loss {best.cost:,.0f} {quote}, breakeven {fnum(best.breakeven)}."
    )
    return done("ready", summary, direction, ideas)


def options_plan(d: OptionsDeskPayload) -> TradePlan:
    best = next((i for i in d.ideas if i.recommended), None)
    if d.status != "ready" or best is None:
        return TradePlan(venue="options", side="Stand aside", fit="avoid", title="No options trade",
                         summary=d.summary, how_it_profits="—", size="—")
    word = "call" if best.option_type == "call" else "put"
    return TradePlan(
        venue="options", side=f"Buy {word}", fit="ok",
        title=f"Buy a {best.days_to_expiry}-day {fnum(best.strike)} {word}",
        summary=f"Pay about {best.cost:,.0f} {d.quote_currency} premium for {fnum(best.units)} {d.underlying} of exposure.",
        how_it_profits=("Profits if price rises beyond " if word == "call" else "Profits if price falls below ")
        + f"{fnum(best.breakeven)} before expiry. Your loss is capped at the premium.",
        size=f"{fnum(best.units)} {d.underlying}", entry=best.strike, target=best.scenario_price,
        profit_at_target=best.scenario_payoff, loss_at_stop=-best.cost,
        notes=[f"Model chance of profit about {best.prob_profit:.0%}.", "Premium is a model estimate; check the real quote."],
    )
