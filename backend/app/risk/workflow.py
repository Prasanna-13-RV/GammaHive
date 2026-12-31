from datetime import datetime, timezone
from decimal import Decimal
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator, model_validator
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.database.models import RiskSettingsRecord, TradeProposalRecord
from app.database.research import get_engine
from app.database.supabase_http import SupabaseStorageError, get_supabase_http, rows, use_supabase_http
from app.risk.officer import RiskAssessment, RiskCheck, RiskFacts, RiskLimits, assess_risk


class RiskSettingsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    limits: RiskLimits
    paused: StrictBool


class RiskSettingsRead(RiskSettingsInput):
    updated_at: datetime


class ProposalFields(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    exchange: str = Field(min_length=1, max_length=60)
    instrument: str = Field(min_length=1, max_length=80)
    underlying: str = Field(min_length=1, max_length=30)
    option_type: Literal["call", "put"]
    side: Literal["buy", "sell"]
    strike: Decimal = Field(gt=0, max_digits=38, decimal_places=18)
    expiry: datetime
    quantity: Decimal = Field(gt=0, max_digits=38, decimal_places=18)
    multiplier: Decimal = Field(gt=0, max_digits=38, decimal_places=18)
    estimated_premium: Decimal = Field(ge=0, max_digits=38, decimal_places=18)
    quote_currency: str = Field(min_length=1, max_length=20)
    rationale: str = Field(min_length=1, max_length=2000)

    @field_validator("exchange", "instrument", "underlying", "quote_currency", "rationale")
    @classmethod
    def require_nonblank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Value must not be blank.")
        return value

    @field_validator("expiry")
    @classmethod
    def require_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Expiry must include a timezone.")
        return value.astimezone(timezone.utc)


class ProposalCreate(ProposalFields):
    @model_validator(mode="after")
    def require_future_expiry(self) -> "ProposalCreate":
        if self.expiry <= datetime.now(timezone.utc):
            raise ValueError("Expiry must be in the future.")
        return self


class RecordedAssessment(BaseModel):
    result: RiskAssessment
    settings: RiskSettingsInput | None


class ProposalRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    details: ProposalFields
    status: Literal["DRAFT", "USER_CANCELLED"]
    last_assessment: RecordedAssessment | None
    created_at: datetime
    updated_at: datetime


class ProposalNotFound(Exception):
    pass


class ProposalCancelled(Exception):
    pass


def _settings(record: RiskSettingsRecord) -> RiskSettingsRead:
    return RiskSettingsRead(limits=RiskLimits.model_validate(record.limits), paused=record.paused,
                            updated_at=record.updated_at)


def read_settings(owner: UUID, engine: Engine | None = None) -> RiskSettingsRead | None:
    if use_supabase_http(engine):
        result = rows(get_supabase_http().request("GET", "risk_settings", params={
            "user_id": f"eq.{owner}", "select": "limits,paused,updated_at", "limit": "1",
        }))
        return RiskSettingsRead.model_validate({key: value for key, value in result[0].items()
                                                if key in RiskSettingsRead.model_fields}) if result else None
    with Session(engine or get_engine()) as session:
        record = session.get(RiskSettingsRecord, owner)
        return _settings(record) if record is not None else None


def save_settings(owner: UUID, data: RiskSettingsInput, engine: Engine | None = None) -> RiskSettingsRead:
    now = datetime.now(timezone.utc)
    if use_supabase_http(engine):
        result = rows(get_supabase_http().request("POST", "risk_settings", params={"on_conflict": "user_id"},
            payload={"user_id": str(owner), **data.model_dump(mode="json"), "updated_at": now.isoformat()},
            prefer="resolution=merge-duplicates,return=representation"))
        if len(result) != 1:
            raise SupabaseStorageError("Supabase risk settings returned an unexpected response.")
        return RiskSettingsRead.model_validate({key: value for key, value in result[0].items()
                                                if key in RiskSettingsRead.model_fields})
    with Session(engine or get_engine(), expire_on_commit=False) as session, session.begin():
        record = session.get(RiskSettingsRecord, owner, with_for_update=True)
        if record is None:
            record = RiskSettingsRecord(user_id=owner, limits=data.limits.model_dump(mode="json"),
                                        paused=data.paused, updated_at=now)
            session.add(record)
        else:
            record.limits = data.limits.model_dump(mode="json")
            record.paused = data.paused
            record.updated_at = now
    return _settings(record)


def create_proposal(owner: UUID, data: ProposalCreate, engine: Engine | None = None) -> ProposalRead:
    now = datetime.now(timezone.utc)
    record = TradeProposalRecord(
        id=uuid4(), user_id=owner, details=data.model_dump(mode="json"), status="DRAFT",
        last_assessment=None, created_at=now, updated_at=now,
    )
    if use_supabase_http(engine):
        result = rows(get_supabase_http().request("POST", "trade_proposals", payload={
            "id": str(record.id), "user_id": str(owner), "details": record.details, "status": record.status,
            "last_assessment": None, "created_at": now.isoformat(), "updated_at": now.isoformat(),
        }, prefer="return=representation"))
        if len(result) != 1:
            raise SupabaseStorageError("Supabase proposal creation returned an unexpected response.")
        return ProposalRead.model_validate(result[0])
    with Session(engine or get_engine(), expire_on_commit=False) as session, session.begin():
        session.add(record)
    return ProposalRead.model_validate(record)


def list_proposals(owner: UUID, engine: Engine | None = None) -> list[ProposalRead]:
    if use_supabase_http(engine):
        result = rows(get_supabase_http().request("GET", "trade_proposals", params={
            "user_id": f"eq.{owner}", "select": "*", "order": "created_at.desc,id.desc", "limit": "50",
        }))
        return [ProposalRead.model_validate(record) for record in result]
    with Session(engine or get_engine()) as session:
        records = session.scalars(
            select(TradeProposalRecord).where(TradeProposalRecord.user_id == owner)
            .order_by(TradeProposalRecord.created_at.desc(), TradeProposalRecord.id.desc()).limit(50)
        )
        return [ProposalRead.model_validate(record) for record in records]


def _lock_proposal(session: Session, owner: UUID, proposal_id: UUID) -> TradeProposalRecord:
    record = session.scalar(
        select(TradeProposalRecord)
        .where(TradeProposalRecord.id == proposal_id, TradeProposalRecord.user_id == owner)
        .with_for_update()
    )
    if record is None:
        raise ProposalNotFound()
    return record


def evaluate_proposal(owner: UUID, proposal_id: UUID, engine: Engine | None = None) -> ProposalRead:
    if use_supabase_http(engine):
        for _ in range(5):
            found = rows(get_supabase_http().request("GET", "trade_proposals", params={
                "id": f"eq.{proposal_id}", "user_id": f"eq.{owner}", "select": "*", "limit": "1",
            }))
            if not found:
                raise ProposalNotFound()
            record = ProposalRead.model_validate(found[0])
            if record.status != "DRAFT":
                raise ProposalCancelled()
            saved = read_settings(owner)
            config = RiskSettingsInput(limits=saved.limits, paused=saved.paused) if saved else None
            now = datetime.now(timezone.utc)
            assessment = _assess(record.details, config, now)
            result = get_supabase_http().request("POST", "gammahive_record_risk_assessment", rpc=True, payload={
                "p_user": str(owner), "p_proposal": str(proposal_id),
                "p_expected_settings": config.model_dump(mode="json") if config else None,
                "p_assessment": assessment.model_dump(mode="json"), "p_now": now.isoformat(),
            })
            if result == "retry":
                continue
            if result == "missing":
                raise ProposalNotFound()
            if result == "cancelled":
                raise ProposalCancelled()
            if isinstance(result, dict):
                return ProposalRead.model_validate(result)
            raise SupabaseStorageError("Supabase risk assessment returned an unexpected response.")
        raise SupabaseStorageError("Risk settings changed repeatedly; retry the assessment.")
    now = datetime.now(timezone.utc)
    with Session(engine or get_engine(), expire_on_commit=False) as session, session.begin():
        record = _lock_proposal(session, owner, proposal_id)
        if record.status != "DRAFT":
            raise ProposalCancelled()
        saved = session.get(RiskSettingsRecord, owner, with_for_update=True)
        config = RiskSettingsInput(limits=RiskLimits.model_validate(saved.limits), paused=saved.paused) if saved else None
        assessment = _assess(ProposalFields.model_validate(record.details), config, now)
        record.last_assessment = assessment.model_dump(mode="json")
        record.updated_at = now
    return ProposalRead.model_validate(record)


def cancel_proposal(owner: UUID, proposal_id: UUID, engine: Engine | None = None) -> ProposalRead:
    if use_supabase_http(engine):
        result = rows(get_supabase_http().request("PATCH", "trade_proposals", params={
            "id": f"eq.{proposal_id}", "user_id": f"eq.{owner}", "status": "eq.DRAFT",
        }, payload={"status": "USER_CANCELLED", "updated_at": datetime.now(timezone.utc).isoformat()},
            prefer="return=representation"))
        if not result:
            result = rows(get_supabase_http().request("GET", "trade_proposals", params={
                "id": f"eq.{proposal_id}", "user_id": f"eq.{owner}", "select": "*", "limit": "1",
            }))
        if not result:
            raise ProposalNotFound()
        return ProposalRead.model_validate(result[0])
    with Session(engine or get_engine(), expire_on_commit=False) as session, session.begin():
        record = _lock_proposal(session, owner, proposal_id)
        if record.status == "DRAFT":
            record.status = "USER_CANCELLED"
            record.updated_at = datetime.now(timezone.utc)
    return ProposalRead.model_validate(record)


def _assess(details: ProposalFields, config: RiskSettingsInput | None, now: datetime) -> RecordedAssessment:
    facts = RiskFacts(paused=config.paused if config else None)
    assessment = RecordedAssessment(result=assess_risk(config.limits if config else None, facts, now), settings=config)
    assessment.result.checks.append(RiskCheck(
        code="expiry", status="fail" if details.expiry <= now else "unknown",
        detail="The reported contract has expired." if details.expiry <= now
        else "The reported expiry has not been verified against contract terms.",
    ))
    if assessment.result.decision != "blocked":
        raise RuntimeError("Risk gate unexpectedly passed without verified facts.")
    return assessment
