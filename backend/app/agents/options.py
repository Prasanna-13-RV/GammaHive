from datetime import datetime
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel

from app.agents.technical import Evidence
from app.options.analytics import ManualOptionInput, OptionAnalytics, calculate_option


class OptionsSpecialistPayload(BaseModel):
    analytics: OptionAnalytics
    findings: list[str]


class OptionsSpecialistMessage(BaseModel):
    message_id: UUID
    conversation_id: UUID
    task_id: UUID
    sender_agent: Literal["options_specialist"] = "options_specialist"
    receiver_agent: str = "user"
    instrument: str
    message_type: str = "manual_analytics"
    timestamp: datetime
    evidence: list[Evidence]
    data_source: str = "User-supplied manual inputs"
    confidence: float | None = None
    payload: OptionsSpecialistPayload
    status: Literal["partial"] = "partial"


def assess_manual_option(data: ManualOptionInput, now: datetime) -> OptionsSpecialistMessage:
    """Produce sourced, theoretical option analysis without asserting exchange terms."""
    analytics = calculate_option(data, now)
    findings = [
        "Contract terms, volatility and market inputs are user-supplied and not independently verified.",
        "Theoretical value and Greeks are not executable quotes, position sizing or risk approval.",
        "Liquidity, exchange settlement rules, portfolio exposure and maximum loss are not assessed.",
    ]
    if analytics.stale:
        findings.append("The supplied snapshot is more than five minutes old.")
    return OptionsSpecialistMessage(
        message_id=uuid4(), conversation_id=uuid4(), task_id=uuid4(), instrument=data.instrument,
        timestamp=now, evidence=[Evidence(
            source="User-supplied manual inputs", observed_at=data.observed_at, retrieved_at=now,
        )],
        payload=OptionsSpecialistPayload(analytics=analytics, findings=findings),
    )
