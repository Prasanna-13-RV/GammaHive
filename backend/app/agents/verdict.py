"""Verdict agent: turns the other agents' findings into one plain buy / sell / wait call.

The score is a transparent weighted sum of signals from the technical, regime and
news messages. It is a heuristic read of current conditions, not a prediction and
not backtested, and the response says so.
"""
from datetime import datetime
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel

from app.agents.news import NewsMessage
from app.agents.regime import RegimeMessage
from app.agents.technical import Evidence, TechnicalMessage

Action = Literal["strong_buy", "buy", "hold", "sell", "strong_sell", "no_signal"]

LABELS: dict[str, str] = {
    "strong_buy": "STRONG BUY", "buy": "BUY", "hold": "WAIT",
    "sell": "SELL", "strong_sell": "STRONG SELL", "no_signal": "NO SIGNAL",
}


class Component(BaseModel):
    name: str
    signal: float  # -1 bearish .. +1 bullish
    weight: float
    contribution: float
    note: str


class TradePlan(BaseModel):
    venue: Literal["spot", "futures", "options"]
    side: str  # e.g. "Buy", "Sell", "Long", "Short", "Buy call", "Buy put", "Stand aside"
    fit: Literal["best", "ok", "avoid"]
    title: str
    summary: str
    how_it_profits: str
    size: str
    entry: float | None = None
    stop: float | None = None
    target: float | None = None
    profit_at_target: float | None = None
    loss_at_stop: float | None = None
    leverage: float | None = None
    liquidation: float | None = None
    notes: list[str] = []


class VerdictPayload(BaseModel):
    action: Action
    label: str
    score: float  # -100 .. +100
    confidence: float  # 0 .. 1
    headline: str
    timing: str
    reasons_for: list[str]
    reasons_against: list[str]
    components: list[Component]
    price: float | None = None
    entry_low: float | None = None
    entry_high: float | None = None
    stop: float | None = None
    target: float | None = None
    risk_reward: float | None = None
    caveats: list[str]
    plans: list[TradePlan] = []


class VerdictMessage(BaseModel):
    message_id: UUID
    conversation_id: UUID
    task_id: UUID
    sender_agent: Literal["verdict"] = "verdict"
    receiver_agent: str = "user"
    instrument: str
    message_type: str = "recommendation"
    timestamp: datetime
    evidence: list[Evidence] = []
    data_source: str = "Technical, regime and news agent messages"
    confidence: float | None = None
    payload: VerdictPayload
    status: str = "completed"


def fnum(x: float) -> str:
    """Readable for BTC (50,000) and for sub-cent coins (0.000123)."""
    ax = abs(x)
    return f"{x:,.0f}" if ax >= 1000 else f"{x:,.2f}" if ax >= 1 else f"{x:.5g}"


def _clamp(value: float, low: float = -1.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def _trend(m: TechnicalMessage) -> tuple[float, str]:
    p = m.payload
    slow = p.sma_50 or p.sma_20
    spread = (p.ema_20 - slow) / slow
    above = (p.last_close - p.ema_20) / p.ema_20
    signal = _clamp(spread / 0.03 * 0.7 + above / 0.03 * 0.3)
    side = "above" if p.last_close >= p.ema_20 else "below"
    return signal, f"price is {side} its 20-period average; fast average {'above' if spread >= 0 else 'below'} slow"


def _rsi(m: TechnicalMessage) -> tuple[float, str]:
    r = m.payload.rsi_14
    if r >= 70:
        return -_clamp((r - 70) / 15 + 0.4, 0, 1), f"RSI {r:.0f} is overbought (pullback risk)"
    if r <= 30:
        return _clamp((30 - r) / 15 + 0.4, 0, 1), f"RSI {r:.0f} is oversold (bounce potential)"
    return _clamp((r - 50) / 40), f"RSI {r:.0f} is {'above' if r >= 50 else 'below'} the 50 midline"


def _macd(m: TechnicalMessage) -> tuple[float, str] | None:
    p = m.payload
    if p.macd_histogram is None:
        return None
    scale = p.atr_14 * 0.25 or 1.0
    return _clamp(p.macd_histogram / scale), f"MACD histogram {'positive' if p.macd_histogram >= 0 else 'negative'}"


def _range_position(m: TechnicalMessage) -> tuple[float, str]:
    p = m.payload
    span = p.resistance_20 - p.support_20
    if span <= 0:
        return 0.0, "no usable support/resistance range"
    pos = (p.last_close - p.support_20) / span  # 0 at support, 1 at resistance
    if p.breakout == "up":
        return 0.6, "breaking above recent resistance"
    if p.breakout == "down":
        return -0.6, "breaking below recent support"
    return _clamp((0.5 - pos) * 1.6), f"price sits {pos * 100:.0f}% of the way from support to resistance"


def build_verdict(
    pair: str, conversation_id: UUID, technical: list[TechnicalMessage],
    regime: RegimeMessage | None, news: NewsMessage | None, now: datetime,
    weekly: TechnicalMessage | None = None,
) -> VerdictMessage:
    by_tf = {m.interval: m for m in technical}
    h1, d1 = by_tf.get("1h"), by_tf.get("1d")
    base = h1 or d1
    caveats = [
        "Heuristic score from indicators and headlines; not backtested and not a prediction.",
        "Not financial advice. Size positions for money you can afford to lose and use the stop.",
    ]
    if base is None:
        payload = VerdictPayload(
            action="no_signal", label=LABELS["no_signal"], score=0, confidence=0,
            headline="Not enough market data to give a call.", timing="Try again once candles load.",
            reasons_for=[], reasons_against=["Technical data was unavailable."], components=[], caveats=caveats,
        )
        return VerdictMessage(
            message_id=uuid4(), conversation_id=conversation_id, task_id=uuid4(),
            instrument=pair, timestamp=now, payload=payload, status="partial",
        )

    comps: list[Component] = []

    def add(name: str, weight: float, result: tuple[float, str] | None, trend: float = 0.0) -> None:
        if result is not None:
            if result[0] * trend < 0 and abs(trend) > 0.5:
                # Contrarian signals (overbought, near resistance) are weaker against a strong trend.
                result = (result[0] * 0.5, result[1] + " (discounted: strong opposing trend)")
            comps.append(Component(name=name, signal=round(result[0], 3), weight=weight,
                                   contribution=round(result[0] * weight, 2), note=result[1]))

    if weekly:
        add("Weekly trend", 15, _trend(weekly))
    if d1:
        t = _trend(d1)
        add("Daily trend", 25, t)
        add("Daily momentum (RSI)", 7, _rsi(d1), t[0])
        add("Daily MACD", 8, _macd(d1))
    if h1:
        t = _trend(h1)
        add("Hourly trend", 15, t)
        add("Hourly momentum (RSI)", 8, _rsi(h1), t[0])
        add("Hourly MACD", 10, _macd(h1))
        add("Price vs recent range (1h)", 10, _range_position(h1), t[0])
        if h1.payload.vwap_utc_session_proxy:
            v = h1.payload.vwap_utc_session_proxy
            add("Price vs session VWAP", 5, (_clamp((h1.payload.last_close - v) / v / 0.01),
                                             f"price {'above' if h1.payload.last_close >= v else 'below'} session VWAP proxy"))

    scores = [a.sentiment for a in news.evidence if a.sentiment is not None and a.relevance != "unassessed"] if news else []
    if scores:
        tone = sum(scores) / len(scores)
        add("News tone", 12, (_clamp(tone), f"{len(scores)} relevant headlines lean "
                              f"{'positive' if tone > 0 else 'negative' if tone < 0 else 'neutral'}"))
    elif news and news.evidence:
        caveats.append("Headlines were found but none had a readable tone, so news did not influence the score.")

    # Normalise by the weights actually available so a missing source can't cap the score.
    total_weight = sum(c.weight for c in comps) or 1.0
    for c in comps:
        c.contribution = round(c.signal * c.weight / total_weight * 100, 2)
    score = round(sum(c.contribution for c in comps), 1)
    if score >= 45:
        action: Action = "strong_buy"
    elif score >= 20:
        action = "buy"
    elif score <= -45:
        action = "strong_sell"
    elif score <= -20:
        action = "sell"
    else:
        action = "hold"

    # Confidence: strength of the score, boosted by timeframe agreement, cut by instability.
    confidence = min(abs(score) / 60, 1.0) * 0.6 + 0.2
    if h1 and d1:
        same = (_trend(h1)[0] > 0) == (_trend(d1)[0] > 0)
        confidence += 0.1 if same else -0.15
        if not same:
            caveats.append("Hourly and daily trends disagree, so conviction is reduced.")
    else:
        confidence -= 0.1
        caveats.append("Only one timeframe was available.")
    if weekly and d1:
        if (_trend(weekly)[0] > 0) != (_trend(d1)[0] > 0):
            confidence -= 0.08
            caveats.append("The weekly trend disagrees with the daily trend: the bigger picture points the other way.")
        else:
            confidence += 0.05
    elif not weekly:
        caveats.append("Weekly timeframe unavailable (CoinDCX history too short or broken), so the big-picture trend was not weighed.")
    regime_name = regime.payload.regime if regime else None
    if regime_name in ("unstable", "high_volatility"):
        confidence -= 0.12
        caveats.append(f"Market regime is {regime_name.replace('_', ' ')}: expect larger and faster swings.")
    if not news or not news.evidence:
        caveats.append("No news signal was available.")
    confidence = round(_clamp(confidence, 0.1, 0.9), 2)

    ordered = sorted(comps, key=lambda c: abs(c.contribution), reverse=True)
    bullish = [f"{c.name}: {c.note}" for c in ordered if c.contribution > 1]
    bearish = [f"{c.name}: {c.note}" for c in ordered if c.contribution < -1]

    price = base.payload.last_close
    atr = base.payload.atr_14
    support, resistance = base.payload.support_20, base.payload.resistance_20
    entry_low = entry_high = stop = target = rr = None
    if action in ("buy", "strong_buy"):
        entry_low, entry_high = price - 0.25 * atr, price + 0.1 * atr
        stop = min(max(support, price - 2 * atr), price - 1 * atr)
        risk = price - stop
        target = price + 2 * risk
        rr = 2.0
        headline = "Good moment to buy." if action == "strong_buy" else "Leaning buy — reasonable entry."
        timing = "Conditions favour buying now or on a small dip into the entry zone."
    elif action in ("sell", "strong_sell"):
        entry_low, entry_high = price - 0.1 * atr, price + 0.25 * atr
        stop = max(min(resistance, price + 2 * atr), price + 1 * atr)
        risk = stop - price
        target = price - 2 * risk
        rr = 2.0
        headline = "Good moment to sell." if action == "strong_sell" else "Leaning sell — consider taking profit."
        timing = "Conditions favour selling / reducing now or on a small bounce into the zone."
    else:
        headline = "Wait — no clear edge right now."
        timing = "Signals are mixed. Waiting for a clearer trend usually beats forcing a trade."

    payload = VerdictPayload(
        action=action, label=LABELS[action], score=score, confidence=confidence,
        headline=headline, timing=timing, reasons_for=bullish[:5], reasons_against=bearish[:5],
        components=comps, price=price, entry_low=entry_low, entry_high=entry_high,
        stop=stop, target=target, risk_reward=rr, caveats=caveats,
    )
    return VerdictMessage(
        message_id=uuid4(), conversation_id=conversation_id, task_id=uuid4(), instrument=pair,
        timestamp=now, confidence=confidence, payload=payload,
        evidence=[e for m in technical for e in m.evidence][:2],
    )


def trade_plans(v: VerdictPayload, asset: str, quote: str, budget: float, held: float | None, leverage: float = 2.0) -> list[TradePlan]:
    """Spell out how to act on the call in spot, futures and (added later) options."""
    if v.action in ("hold", "no_signal") or not v.price or v.stop is None or v.target is None:
        return []
    price, stop, target = v.price, v.stop, v.target
    bull = v.action in ("buy", "strong_buy")
    fee_note = "Fees, funding and slippage are not included."
    plans: list[TradePlan] = []

    if bull:
        units = budget / price
        plans.append(TradePlan(
            venue="spot", side="Buy", fit="best", title=f"Buy {asset} on spot",
            summary=f"Spend {budget:,.0f} {quote} to buy about {fnum(units)} {asset} and hold.",
            how_it_profits="You profit if the price rises. No liquidation risk and no expiry; you can only lose what the price falls.",
            size=f"{fnum(units)} {asset} ({budget:,.0f} {quote})", entry=price, stop=stop, target=target,
            profit_at_target=units * (target - price), loss_at_stop=units * (price - stop),
            notes=[fee_note, "Safest way to act on a buy call."],
        ))
    else:
        if held is None:
            plans.append(TradePlan(
                venue="spot", side="Check holdings", fit="avoid", title="Spot holdings unavailable",
                summary=f"Your {asset} spot holdings could not be verified. Check your account before selling.",
                how_it_profits="On spot, selling reduces exposure only if you hold the asset.",
                size="—", notes=["To profit from a fall you need futures (short) or a put option."],
            ))
        elif held > 0:
            plans.append(TradePlan(
                venue="spot", side="Sell", fit="best", title=f"Sell / reduce your {asset}",
                summary=f"You hold {fnum(held)} {asset}. Selling some or all locks in today's price.",
                how_it_profits=f"You avoid a further drop: if price reaches the target you have dodged about {fnum(held * (price - target))} {quote} of losses.",
                size=f"up to {fnum(held)} {asset}", entry=price, stop=stop, target=target,
                profit_at_target=held * (price - target), loss_at_stop=held * (stop - price),
                notes=["'Loss at stop' here is upside you would give up if the price rises instead.", fee_note],
            ))
        else:
            plans.append(TradePlan(
                venue="spot", side="Stand aside", fit="avoid", title="Nothing to sell on spot",
                summary=f"You hold no {asset}. On spot you can't profit from a falling price, only avoid buying.",
                how_it_profits="Staying in cash/USDT sidesteps the drop but doesn't earn from it.",
                size="—", notes=["To profit from a fall you need futures (short) or a put option."],
            ))
    qty = budget * leverage / price
    liq = price * (1 - 1 / leverage) if bull else price * (1 + 1 / leverage)
    plans.append(TradePlan(
        venue="futures", side="Long" if bull else "Short", fit="ok" if bull else "best",
        title=f"{'Long' if bull else 'Short'} {asset} perpetual futures at {leverage:g}x",
        summary=f"Put up {budget:,.0f} {quote} margin for a {budget * leverage:,.0f} {quote} position (about {fnum(qty)} {asset}).",
        how_it_profits=("You profit if price rises." if bull else "You profit if price falls; this is how you trade a sell signal without owning the coin.")
        + f" Leverage multiplies both gains and losses by {leverage:g}.",
        size=f"{fnum(qty)} {asset} · {leverage:g}x · margin {budget:,.0f} {quote}", entry=price, stop=stop, target=target,
        profit_at_target=qty * abs(target - price), loss_at_stop=qty * abs(stop - price),
        leverage=leverage, liquidation=liq,
        notes=[f"Rough liquidation near {fnum(liq)} (ignores maintenance margin and fees). Always set the stop-loss first.",
               "Funding fees apply while the position is open.", "Higher leverage means a smaller move wipes out your margin."],
    ))
    return plans
