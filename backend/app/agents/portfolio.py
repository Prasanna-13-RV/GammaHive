from datetime import datetime, timezone
from decimal import Decimal, localcontext
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ValidationError
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.database.models import ManualExecutionRecord
from app.database.research import get_engine
from app.database.supabase_http import use_supabase_http
from app.agents.technical import Evidence
from app.options.executions import ExecutionRead, http_execution_records

MAX_EXECUTIONS = 5000
MAX_GROUPS = 100


class PortfolioDataError(Exception):
    pass


class ReportedFlow(BaseModel):
    exchange: str
    instrument: str
    underlying: str
    option_type: Literal["call", "put"]
    strike: Decimal
    expiry: datetime
    multiplier: Decimal
    quote_currency: str
    net_reported_quantity: Decimal
    record_count: int
    execution_ids: list[UUID]
    latest_execution_at: datetime


class PortfolioActivity(BaseModel):
    status: Literal["partial", "unavailable"]
    assessed_at: datetime
    record_count: int | None
    reported_flows: list[ReportedFlow]
    truncated: bool
    limitations: list[str]


class PortfolioMessage(BaseModel):
    message_id: UUID
    conversation_id: UUID
    task_id: UUID
    sender_agent: Literal["portfolio"] = "portfolio"
    receiver_agent: str = "orchestrator"
    instrument: str
    message_type: str = "reported_activity"
    timestamp: datetime
    evidence: list[Evidence]
    data_source: str = "User-reported execution records"
    confidence: float | None = None
    payload: PortfolioActivity
    status: Literal["partial", "unavailable"]


def activity_message(instrument: str, conversation_id: UUID, activity: PortfolioActivity) -> PortfolioMessage:
    evidence = []
    if activity.reported_flows:
        evidence.append(Evidence(
            source="User-reported execution records",
            observed_at=max(flow.latest_execution_at for flow in activity.reported_flows),
            retrieved_at=activity.assessed_at,
        ))
    return PortfolioMessage(
        message_id=uuid4(), conversation_id=conversation_id, task_id=uuid4(), instrument=instrument,
        timestamp=activity.assessed_at, status=activity.status, payload=activity, evidence=evidence,
    )


def summarize_activity(records: list[ExecutionRead], now: datetime) -> PortfolioActivity:
    """Summarize user-reported fills without asserting exchange positions or P&L."""
    limitations = [
        "Records are user-reported, unverified and may be incomplete or duplicated.",
        "Net buy-minus-sell quantities are not reconciled positions and do not account for expiries or settlement.",
        "Account balances, capital, exposure, concentration, correlations and P&L are unavailable.",
        "No risk check, trade approval or exchange account verification was performed.",
    ]
    if len(records) > MAX_EXECUTIONS:
        return PortfolioActivity(
            status="unavailable", assessed_at=now, record_count=None, reported_flows=[], truncated=True,
            limitations=limitations + ["More than 5000 execution records; no partial net quantities are calculated."],
        )
    grouped: dict[tuple, ReportedFlow] = {}
    with localcontext() as context:
        context.prec = 80
        for item in records:
            key = (
                item.exchange, item.instrument, item.underlying, item.option_type, item.strike,
                item.expiry, item.multiplier, item.quote_currency,
            )
            group = grouped.get(key)
            if group is None:
                group = ReportedFlow(
                    exchange=item.exchange, instrument=item.instrument, underlying=item.underlying,
                    option_type=item.option_type, strike=item.strike, expiry=item.expiry,
                    multiplier=item.multiplier, quote_currency=item.quote_currency,
                    net_reported_quantity=Decimal(0), record_count=0, execution_ids=[],
                    latest_execution_at=item.executed_at,
                )
                grouped[key] = group
            group.net_reported_quantity += item.quantity if item.side == "buy" else -item.quantity
            group.record_count += 1
            group.execution_ids.append(item.id)
            group.latest_execution_at = max(group.latest_execution_at, item.executed_at)
    ordered = sorted(grouped.values(), key=lambda item: (item.latest_execution_at, item.instrument), reverse=True)
    truncated = len(ordered) > MAX_GROUPS
    if truncated:
        limitations.append("Only the 100 most recent contract groups are shown.")
    return PortfolioActivity(
        status="partial", assessed_at=now, record_count=len(records),
        reported_flows=ordered[:MAX_GROUPS], truncated=truncated, limitations=limitations,
    )


def portfolio_activity(owner: UUID, engine: Engine | None = None) -> PortfolioActivity:
    if use_supabase_http(engine):
        try:
            validated = http_execution_records(owner, MAX_EXECUTIONS + 1)
        except ValidationError as error:
            raise PortfolioDataError("An execution record is invalid.") from error
        return summarize_activity(validated, datetime.now(timezone.utc))
    with Session(engine or get_engine()) as session:
        records = session.scalars(
            select(ManualExecutionRecord).where(ManualExecutionRecord.user_id == owner)
            .order_by(ManualExecutionRecord.executed_at.desc(), ManualExecutionRecord.id.desc())
            .limit(MAX_EXECUTIONS + 1)
        )
        try:
            validated = [ExecutionRead.model_validate(record) for record in records]
        except ValidationError as error:
            raise PortfolioDataError("An execution record is invalid.") from error
        return summarize_activity(validated, datetime.now(timezone.utc))
