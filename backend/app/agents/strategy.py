from datetime import datetime
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel

from app.agents.regime import RegimeMessage
from app.agents.technical import Evidence


class StrategyHypothesis(BaseModel):
    name: str
    category: str
    observed_regime: str
    underlying: str
    required_data: list[str]
    entry_rule: str
    exit_rule: str
    stop_loss: str
    position_sizing: str
    options_requirements: str
    maximum_risk: str
    backtest_status: Literal["not_tested"] = "not_tested"
    rationale: str
    limitations: list[str]


class StrategyPayload(BaseModel):
    source_message_ids: list[UUID]
    hypotheses: list[StrategyHypothesis]
    limitations: list[str]


class StrategyMessage(BaseModel):
    message_id: UUID
    conversation_id: UUID
    task_id: UUID
    sender_agent: Literal["strategy"] = "strategy"
    receiver_agent: str = "orchestrator"
    instrument: str
    message_type: str = "research_hypotheses"
    timestamp: datetime
    evidence: list[Evidence]
    data_source: str = "Regime message and fixed strategy templates"
    confidence: float | None = None
    payload: StrategyPayload
    status: Literal["completed", "partial"]


def strategy_hypotheses(
    instrument: str, conversation_id: UUID, regime: RegimeMessage | None, now: datetime,
) -> StrategyMessage:
    """Create research-only templates linked to the observed regime, not trade recommendations."""
    templates = (
        ("Mean reversion", "mean_reversion", "Close falls below its rolling mean by the chosen threshold.",
         "Close returns to or above its rolling mean."),
        ("Momentum", "momentum", "Close rises above its rolling mean by the chosen threshold.",
         "Close falls below its rolling mean by the chosen threshold."),
        ("Low-volatility trend", "volatility", "Close exceeds its rolling mean while daily-return volatility is below the chosen threshold.",
         "Either the close falls to the mean or volatility reaches the threshold."),
    )
    hypotheses = [] if regime is None else [
        StrategyHypothesis(
            name=name, category=category, observed_regime=regime.payload.regime, underlying=instrument,
            required_data=["Closed daily spot OHLCV candles", "User-specified costs and parameters"],
            entry_rule=entry, exit_rule=exit_,
            stop_loss="Not configured in the current spot simulator.",
            position_sizing="The current spot simulator invests available cash long-only, not risk-sized.",
            options_requirements="Options terms and historical option prices are unavailable and not assessed.",
            maximum_risk="Not assessed; this is not a risk approval.",
            rationale="Compare a predefined rule with alternatives; regime suitability is not established.",
            limitations=[
                "The regime classifier is an unvalidated heuristic.",
                "The current simulator assumes full fills and does not model liquidity or market impact.",
                "User-selected parameters may be overfit; no strategy is activated automatically.",
            ],
        )
        for name, category, entry, exit_ in templates
    ]
    return StrategyMessage(
        message_id=uuid4(), conversation_id=conversation_id, task_id=uuid4(), instrument=instrument,
        timestamp=now, evidence=regime.evidence if regime else [], status="completed" if regime else "partial",
        payload=StrategyPayload(
            source_message_ids=[regime.message_id] if regime else [],
            hypotheses=hypotheses,
            limitations=[
                "Fixed templates only; novel strategy discovery and option backtesting are not implemented.",
                "No regime analysis was available." if regime is None else
                "No backtest or portfolio-specific assessment was performed in this research run.",
            ],
        ),
    )
