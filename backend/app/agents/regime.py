from datetime import datetime
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel

from app.agents.technical import Evidence, TechnicalMessage

Regime = Literal[
    "strong_bullish", "weak_bullish", "strong_bearish", "weak_bearish",
    "sideways", "high_volatility", "low_volatility", "unstable",
]


class RegimePayload(BaseModel):
    regime: Regime
    timeframe_directions: dict[str, str]
    normalized_atr: dict[str, float]
    assumptions: list[str]
    risks: list[str]


class RegimeMessage(BaseModel):
    message_id: UUID
    conversation_id: UUID
    task_id: UUID
    sender_agent: str = "regime"
    receiver_agent: str = "orchestrator"
    instrument: str
    message_type: str = "analysis"
    timestamp: datetime
    evidence: list[Evidence]
    data_source: str = "CoinDCX public spot candles"
    confidence: float | None = None
    payload: RegimePayload
    status: str = "completed"


def classify_regime(analyses: list[TechnicalMessage], now: datetime) -> RegimeMessage:
    if len(analyses) < 2 or len({item.interval for item in analyses}) != len(analyses):
        raise ValueError("At least two distinct timeframes are required.")
    if len({item.instrument for item in analyses}) != 1:
        raise ValueError("Timeframes must refer to the same instrument.")
    if any(item.payload.sma_50 is None for item in analyses):
        raise ValueError("At least 50 closed candles are required for each timeframe.")

    directions: dict[str, str] = {}
    volatility: dict[str, float] = {}
    spreads: list[float] = []
    for analysis in analyses:
        data = analysis.payload
        assert data.sma_50 is not None
        spread = (data.ema_20 - data.sma_50) / data.sma_50
        spreads.append(spread)
        directions[analysis.interval] = "bullish" if spread > 0.005 else (
            "bearish" if spread < -0.005 else "sideways"
        )
        volatility[analysis.interval] = data.atr_14 / data.last_close

    unique = set(directions.values())
    if "bullish" in unique and "bearish" in unique:
        regime: Regime = "unstable"
    elif any(value >= 0.05 for value in volatility.values()):
        regime = "high_volatility"
    elif all(value <= 0.005 for value in volatility.values()):
        regime = "low_volatility"
    elif unique == {"bullish"}:
        regime = "strong_bullish" if all(value >= 0.02 for value in spreads) else "weak_bullish"
    elif unique == {"bearish"}:
        regime = "strong_bearish" if all(value <= -0.02 for value in spreads) else "weak_bearish"
    else:
        regime = "sideways"

    return RegimeMessage(
        message_id=uuid4(), conversation_id=uuid4(), task_id=uuid4(),
        instrument=analyses[0].instrument, timestamp=now,
        evidence=[evidence for analysis in analyses for evidence in analysis.evidence],
        payload=RegimePayload(
            regime=regime, timeframe_directions=directions, normalized_atr=volatility,
            assumptions=[
                "Heuristic thresholds are illustrative, not statistically validated.",
                "Trend uses EMA-20 versus SMA-50; volatility uses ATR-14 divided by close.",
            ],
            risks=["Regimes can change abruptly; these classifications are not trade signals."],
        ),
    )
