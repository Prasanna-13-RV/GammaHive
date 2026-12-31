from datetime import datetime
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, Field

from app.agents.news import NewsMessage
from app.agents.options import OptionsSpecialistMessage
from app.agents.options_desk import OptionsDeskMessage
from app.agents.verdict import VerdictMessage
from app.agents.portfolio import PortfolioMessage
from app.agents.regime import RegimeMessage
from app.agents.strategy import StrategyMessage
from app.agents.technical import Evidence, TechnicalMessage


class CriticPayload(BaseModel):
    reviewed_message_ids: list[UUID]
    findings: list[str]


class CriticMessage(BaseModel):
    message_id: UUID
    conversation_id: UUID
    task_id: UUID
    sender_agent: Literal["critic"] = "critic"
    receiver_agent: str = "orchestrator"
    instrument: str
    message_type: str = "critique"
    timestamp: datetime
    evidence: list[Evidence] = Field(default_factory=list)
    data_source: str = "Referenced research messages"
    confidence: float | None = None
    payload: CriticPayload
    status: str = "completed"


def critique(
    instrument: str,
    conversation_id: UUID,
    messages: list[TechnicalMessage | RegimeMessage | NewsMessage | StrategyMessage | PortfolioMessage | OptionsSpecialistMessage | VerdictMessage | OptionsDeskMessage],
    errors: dict[str, str],
    now: datetime,
) -> CriticMessage:
    findings = [
        "Indicators and regime thresholds describe historical candles; they do not establish predictive power.",
        "No strategy backtest, verified portfolio assessment, options quote, or deterministic risk approval was performed.",
    ]
    if errors:
        findings.append("Research sources or timeframes failed: " + ", ".join(sorted(errors)) + ".")
    news = next((message for message in messages if isinstance(message, NewsMessage)), None)
    if news is None or not news.evidence:
        findings.append("No news evidence was available; absence of headlines does not establish absence of events.")
    else:
        findings.append("Headline keyword tone and limited sources do not establish market sentiment or causality.")
    regime = next((message for message in messages if isinstance(message, RegimeMessage)), None)
    if regime is not None and regime.payload.regime == "unstable":
        findings.append("The technical timeframes disagree; the apparent direction is unstable.")
    if any(isinstance(message, StrategyMessage) and message.payload.hypotheses for message in messages):
        findings.append("Strategy templates have not been backtested in this run; parameter selection may overfit.")
    if any(isinstance(message, PortfolioMessage) for message in messages):
        findings.append("Reported execution activity may be incomplete or duplicated and is not a reconciled position.")
    if any(isinstance(message, OptionsSpecialistMessage) for message in messages):
        findings.append("Manual options terms and market inputs are unverified; theoretical values are not exchange quotes.")
    if any(isinstance(message, OptionsSpecialistMessage) and message.payload.analytics.stale for message in messages):
        findings.append("The manual options snapshot is stale.")
    if any(isinstance(message, OptionsDeskMessage) and message.payload.status == "ready" for message in messages):
        findings.append("Option premiums are Black-Scholes estimates from realized volatility, not exchange quotes; compare with the live premium first.")
    verdict = next((message for message in messages if isinstance(message, VerdictMessage)), None)
    if verdict is not None and verdict.payload.action != "hold" and verdict.payload.confidence < 0.5:
        findings.append("The buy/sell call has low confidence; consider waiting for confirmation.")
    return CriticMessage(
        message_id=uuid4(), conversation_id=conversation_id, task_id=uuid4(),
        instrument=instrument, timestamp=now,
        payload=CriticPayload(reviewed_message_ids=[message.message_id for message in messages], findings=findings),
    )
