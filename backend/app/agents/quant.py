"""Quant agent: stress-tests many rule-based strategies on history and ranks them by worst case.

Each strategy is run long/short on daily candles with fees, slippage and leverage
(including liquidation), then again with costs tripled. History is split into
chronological folds; the score rewards the *worst* fold, not the average. Past
results do not predict the future; this ranks robustness, not certainty.
"""
import math
import statistics
from datetime import datetime
from typing import Callable, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel

from app.agents.technical import Evidence
from app.integrations.coindcx import CoinDCXCandle

FEE_PCT = 0.059    # CoinDCX futures taker fee (from the public instrument endpoint)
SLIP_PCT = 0.03    # assumed slippage per side
FOLDS = 4
MIN_BARS = 260
MAINTENANCE = 0.005
HEDGE_NAME = "Hedge: short on INR-margined + long on USDT-margined (same contract)"


class Metrics(BaseModel):
    total_return_pct: float
    max_drawdown_pct: float
    worst_fold_pct: float
    median_fold_pct: float
    worst_30d_pct: float
    trades: int
    liquidated: bool


class RankedStrategy(BaseModel):
    name: str
    family: str
    leverage: float
    score: float
    rating: Literal["robust", "mixed", "fragile", "fails"]
    normal: Metrics
    stressed: Metrics
    signal_today: Literal["long", "short", "flat"]


class QuantPayload(BaseModel):
    status: Literal["ready", "unavailable"]
    summary: str
    bars: int
    span_days: int
    tested: int
    consensus: dict[str, int]
    top: list[RankedStrategy]
    worst: list[RankedStrategy]
    benchmark_return_pct: float | None
    hedge_cost_pct: float
    assumptions: list[str]


class QuantMessage(BaseModel):
    message_id: UUID
    conversation_id: UUID
    task_id: UUID
    sender_agent: Literal["quant"] = "quant"
    receiver_agent: str = "orchestrator"
    instrument: str
    message_type: str = "strategy_tournament"
    timestamp: datetime
    evidence: list[Evidence] = []
    data_source: str = "CoinDCX daily candles, historical simulation"
    confidence: float | None = None
    payload: QuantPayload
    status: str = "partial"


Signal = Callable[[int], int]  # position decided at the close of bar i (-1, 0, 1)


def _ema(values: list[float], n: int) -> list[float]:
    out, cur, k = [], values[0], 2 / (n + 1)
    for v in values:
        cur += (v - cur) * k
        out.append(cur)
    return out


def _rsi(values: list[float], n: int = 14) -> list[float]:
    out = [50.0] * len(values)
    ag = al = 0.0
    for i in range(1, len(values)):
        d = values[i] - values[i - 1]
        g, l = max(d, 0), max(-d, 0)
        if i <= n:
            ag += g / n
            al += l / n
        else:
            ag = (ag * (n - 1) + g) / n
            al = (al * (n - 1) + l) / n
        if i >= n:
            out[i] = 100.0 if al == 0 else 100 - 100 / (1 + ag / al)
    return out


def _positions(sig: Signal, n: int) -> list[int]:
    return [sig(i) for i in range(n)]


def simulate(pos: list[int], o, h, l, c, lev: float, cost: float, breaks: frozenset[int] = frozenset()) -> tuple[list[float], bool, int]:
    """Equity curve. pos[i] is held over bar i+1 (decided at close i, so no look-ahead)."""
    eq = [1.0]
    liquidated, trades, prev = False, 0, 0
    for i in range(len(c) - 1):
        p = pos[i]
        e = eq[-1]
        if i in breaks:  # history hole before bar i+1: flatten, earn nothing across it
            if prev != 0:
                e -= e * lev * abs(prev) * cost
                prev = 0
            eq.append(max(e, 0.0))
            continue
        if p != prev:
            e -= e * lev * abs(p - prev) * cost  # fee + slippage on the size traded
            trades += 1 if p != 0 else 0
            prev = p
        if p != 0 and e > 0:
            adverse = (l[i + 1] / c[i] - 1) if p > 0 else -(h[i + 1] / c[i] - 1)
            if lev * adverse <= -(1 - MAINTENANCE):
                eq.append(0.0)
                liquidated = True
                eq.extend([0.0] * (len(c) - 2 - i))
                break
            e *= 1 + p * lev * (c[i + 1] / c[i] - 1)
        eq.append(max(e, 0.0))
    return eq, liquidated, trades


def _metrics(eq: list[float], liquidated: bool, trades: int) -> Metrics:
    n = len(eq)
    peak, mdd = eq[0], 0.0
    for v in eq:
        peak = max(peak, v)
        mdd = max(mdd, (peak - v) / peak if peak > 0 else 1.0)
    cuts = [round(i * (n - 1) / FOLDS) for i in range(FOLDS + 1)]
    folds = [(eq[b] / eq[a] - 1) if eq[a] > 0 else -1.0 for a, b in zip(cuts, cuts[1:])]
    w = 30
    worst30 = min(((eq[i + w] / eq[i] - 1) if eq[i] > 0 else -1.0) for i in range(n - w)) if n > w else 0.0
    return Metrics(
        total_return_pct=round((eq[-1] - 1) * 100, 2), max_drawdown_pct=round(mdd * 100, 2),
        worst_fold_pct=round(min(folds) * 100, 2), median_fold_pct=round(statistics.median(folds) * 100, 2),
        worst_30d_pct=round(worst30 * 100, 2), trades=trades, liquidated=liquidated,
    )


def _build_strategies(o, h, l, c) -> list[tuple[str, str, Signal]]:
    n = len(c)
    out: list[tuple[str, str, Signal]] = []
    for fast, slow in ((10, 30), (20, 50), (50, 200)):
        ef, es = _ema(c, fast), _ema(c, slow)
        warm = slow
        for mode in ("long/short", "long-only"):
            def sig(i, ef=ef, es=es, warm=warm, mode=mode):
                if i < warm:
                    return 0
                return 1 if ef[i] > es[i] else (-1 if mode == "long/short" else 0)
            out.append((f"EMA {fast}/{slow} trend ({mode})", "Trend following", sig))
    for look in (10, 20, 55):
        for mode in ("long/short", "long-only"):
            state = {"v": 0}
            pos = [0] * n
            for i in range(n):
                if i > look:
                    hh, ll = max(h[i - look:i]), min(l[i - look:i])
                    if c[i] > hh:
                        state["v"] = 1
                    elif c[i] < ll:
                        state["v"] = -1 if mode == "long/short" else 0
                pos[i] = state["v"]
            out.append((f"{look}-day breakout ({mode})", "Breakout", lambda i, pos=pos: pos[i]))
    r = _rsi(c)
    for lo, hi in ((30, 70), (25, 75)):
        pos, cur = [0] * n, 0
        for i in range(n):
            if cur == 0 and r[i] < lo:
                cur = 1
            elif cur == 0 and r[i] > hi:
                cur = -1
            elif (cur == 1 and r[i] > 50) or (cur == -1 and r[i] < 50):
                cur = 0
            pos[i] = cur
        out.append((f"RSI {lo}/{hi} mean reversion", "Mean reversion", lambda i, pos=pos: pos[i]))
    return out


def run_tournament(pair: str, conversation_id: UUID, daily: list[CoinDCXCandle], now: datetime) -> QuantMessage:
    bars = sorted(daily, key=lambda x: x.time)
    base = dict(message_id=uuid4(), conversation_id=conversation_id, task_id=uuid4(), instrument=pair, timestamp=now)
    hedge_cost = round(4 * (FEE_PCT + SLIP_PCT), 3)
    assumptions = [
        f"Costs: {FEE_PCT}% taker fee + {SLIP_PCT}% slippage per side (stress test triples both).",
        "Daily candles, decisions at the close, trades fill at the next bar. Funding fees are not modelled.",
        "Leverage 1x-3x with liquidation checked on each bar's worst price.",
        "Score = worst chronological fold + half the median fold - half the max drawdown - 8 per extra turn of leverage. Liquidation = fails.",
        "The sample is mostly one market regime; strategies tuned by looking back are prone to overfitting.",
        "History is not a forecast: a strategy that survived the past can still fail.",
    ]
    if len(bars) < MIN_BARS:
        return QuantMessage(**base, payload=QuantPayload(
            status="unavailable", summary=f"Need {MIN_BARS} daily candles to test strategies; got {len(bars)}.",
            bars=len(bars), span_days=len(bars), tested=0, consensus={}, top=[], worst=[],
            benchmark_return_pct=None, hedge_cost_pct=hedge_cost, assumptions=assumptions))
    o, h, l, c = ([float(getattr(b, k)) for b in bars] for k in ("open", "high", "low", "close"))
    breaks = frozenset(i for i in range(len(bars) - 1) if bars[i + 1].time - bars[i].time > 10 * 86_400_000)
    if breaks:
        holes = sum((bars[i + 1].time - bars[i].time) // 86_400_000 for i in breaks)
        assumptions.append(f"CoinDCX history has {len(breaks)} hole(s) totalling about {holes} days; positions are closed across them and no return is invented.")
    cost, stress_cost = (FEE_PCT + SLIP_PCT) / 100, 3 * (FEE_PCT + SLIP_PCT) / 100
    ranked: list[RankedStrategy] = []
    for name, family, sig in _build_strategies(o, h, l, c):
        pos = _positions(sig, len(c))
        today = {1: "long", -1: "short", 0: "flat"}[pos[-1]]
        for lev in (1.0, 2.0, 3.0):
            m1 = _metrics(*simulate(pos, o, h, l, c, lev, cost, breaks))
            m2 = _metrics(*simulate(pos, o, h, l, c, lev, stress_cost, breaks))
            if m1.liquidated or m2.liquidated:
                score, rating = -1000.0, "fails"
            else:
                score = m1.worst_fold_pct + 0.5 * m1.median_fold_pct - 0.5 * m1.max_drawdown_pct - 8 * (lev - 1)
                if m1.worst_fold_pct > 0 and m2.total_return_pct > 0 and m1.trades >= 8:
                    rating = "robust"
                elif m1.total_return_pct > 0 and m2.total_return_pct > 0:
                    rating = "mixed"
                else:
                    rating = "fragile"
            ranked.append(RankedStrategy(name=name, family=family, leverage=lev, score=round(score, 2),
                                         rating=rating, normal=m1, stressed=m2, signal_today=today))
    ranked.sort(key=lambda s: s.score, reverse=True)
    benchmark = round((c[-1] / c[0] - 1) * 100, 2)
    viable = [s for s in ranked if s.rating in ("robust", "mixed")][:10]
    consensus = {k: sum(1 for s in viable if s.signal_today == k) for k in ("long", "short", "flat")}
    best = ranked[0]
    span = len(bars)
    if viable:
        lean = max(consensus, key=consensus.get)
        summary = (f"Tested {len(ranked)} strategy/leverage combinations over {span} daily bars. Best by worst case: "
                   f"{best.name} at {best.leverage:g}x ({best.rating}), saying {best.signal_today} today. "
                   f"Among the top {len(viable)} survivors: {consensus['long']} long, {consensus['short']} short, "
                   f"{consensus['flat']} flat, so the survivors lean {lean}.")
    else:
        summary = (f"Tested {len(ranked)} combinations over {span} daily bars and none survived the stress test "
                   "with positive results. Sitting out is the evidence-backed choice.")
    return QuantMessage(**base, confidence=None, payload=QuantPayload(
        status="ready", summary=summary, bars=len(bars), span_days=span, tested=len(ranked), consensus=consensus,
        top=ranked[:5], worst=[s for s in ranked if s.rating == "fails"][:3] or ranked[-3:],
        benchmark_return_pct=benchmark, hedge_cost_pct=hedge_cost, assumptions=assumptions))
