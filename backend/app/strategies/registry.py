from datetime import datetime, timezone
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.database.models import StrategyRecord, StrategyVersionRecord
from app.database.research import get_engine
from app.database.supabase_http import SupabaseStorageError, get_supabase_http, rows, use_supabase_http
from app.strategies.backtest import BacktestRequest


class VersionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    hypothesis: str = Field(min_length=1, max_length=2000)
    parameters: BacktestRequest

    @field_validator("hypothesis")
    @classmethod
    def hypothesis_not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Hypothesis must not be blank.")
        return value


class StrategyInput(VersionInput):
    name: str = Field(min_length=1, max_length=100)

    @field_validator("name")
    @classmethod
    def name_not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Name must not be blank.")
        return value


class VersionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    version: int
    hypothesis: str
    parameters: BacktestRequest
    created_at: datetime


class StrategyRead(BaseModel):
    id: UUID
    name: str
    created_at: datetime
    versions: list[VersionRead]
    status: Literal["draft"] = "draft"


class StrategyNotFound(Exception):
    pass


class VersionLimitReached(Exception):
    pass


def create_strategy(owner: UUID, data: StrategyInput, engine: Engine | None = None) -> StrategyRead:
    now = datetime.now(timezone.utc)
    strategy = StrategyRecord(id=uuid4(), user_id=owner, name=data.name, created_at=now)
    version = StrategyVersionRecord(
        id=uuid4(), strategy_id=strategy.id, version=1, hypothesis=data.hypothesis,
        parameters=data.parameters.model_dump(mode="json"), created_at=now,
    )
    if use_supabase_http(engine):
        get_supabase_http().request("POST", "gammahive_create_strategy", rpc=True, payload={
            "p_user": str(owner), "p_strategy": str(strategy.id), "p_version": str(version.id),
            "p_name": data.name, "p_hypothesis": data.hypothesis,
            "p_parameters": data.parameters.model_dump(mode="json"), "p_created_at": now.isoformat(),
        })
        return StrategyRead(id=strategy.id, name=strategy.name, created_at=now, versions=[VersionRead.model_validate(version)])
    with Session(engine or get_engine(), expire_on_commit=False) as session, session.begin():
        session.add(strategy)
        session.flush()
        session.add(version)
    return StrategyRead(id=strategy.id, name=strategy.name, created_at=now, versions=[VersionRead.model_validate(version)])


def add_version(owner: UUID, strategy_id: UUID, data: VersionInput, engine: Engine | None = None) -> VersionRead:
    if use_supabase_http(engine):
        result = get_supabase_http().request("POST", "gammahive_add_strategy_version", rpc=True, payload={
            "p_user": str(owner), "p_strategy": str(strategy_id), "p_version": str(uuid4()),
            "p_hypothesis": data.hypothesis, "p_parameters": data.parameters.model_dump(mode="json"),
            "p_created_at": datetime.now(timezone.utc).isoformat(),
        })
        if isinstance(result, dict):
            if result.get("error") == "not_found":
                raise StrategyNotFound()
            if result.get("error") == "limit":
                raise VersionLimitReached()
            if "id" in result:
                return VersionRead.model_validate(result)
        raise SupabaseStorageError("Supabase strategy update returned an unexpected response.")
    with Session(engine or get_engine(), expire_on_commit=False) as session, session.begin():
        strategy = session.scalar(
            select(StrategyRecord).where(StrategyRecord.id == strategy_id, StrategyRecord.user_id == owner)
            .with_for_update()
        )
        if strategy is None:
            raise StrategyNotFound()
        latest = session.scalar(
            select(func.max(StrategyVersionRecord.version)).where(StrategyVersionRecord.strategy_id == strategy_id)
        )
        if latest is None:
            raise RuntimeError("Strategy has no initial version.")
        if latest >= 100:
            raise VersionLimitReached()
        version = StrategyVersionRecord(
            id=uuid4(), strategy_id=strategy_id, version=latest + 1,
            hypothesis=data.hypothesis, parameters=data.parameters.model_dump(mode="json"),
            created_at=datetime.now(timezone.utc),
        )
        session.add(version)
    return VersionRead.model_validate(version)


def list_strategies(owner: UUID, engine: Engine | None = None) -> list[StrategyRead]:
    if use_supabase_http(engine):
        strategies = rows(get_supabase_http().request("GET", "strategies", params={
            "user_id": f"eq.{owner}", "select": "id,name,created_at", "order": "created_at.desc,id.desc", "limit": "50",
        }))
        if not strategies:
            return []
        grouped: dict[str, list[VersionRead]] = {item["id"]: [] for item in strategies}
        offset = 0
        while True:
            versions = rows(get_supabase_http().request("GET", "strategy_versions", params={
                "strategy_id": f"in.({','.join(grouped)})", "select": "*", "order": "version.desc,id.desc",
                "limit": "1000", "offset": str(offset),
            }))
            for item in versions:
                grouped[item["strategy_id"]].append(VersionRead.model_validate(item))
            offset += len(versions)
            if not versions:
                break
        return [StrategyRead(id=item["id"], name=item["name"], created_at=item["created_at"],
                             versions=grouped[item["id"]]) for item in strategies]
    with Session(engine or get_engine()) as session:
        strategies = list(session.scalars(
            select(StrategyRecord).where(StrategyRecord.user_id == owner)
            .order_by(StrategyRecord.created_at.desc(), StrategyRecord.id.desc()).limit(50)
        ))
        ids = [item.id for item in strategies]
        versions = session.scalars(
            select(StrategyVersionRecord).join(StrategyRecord)
            .where(StrategyRecord.user_id == owner, StrategyRecord.id.in_(ids))
            .order_by(StrategyVersionRecord.version.desc())
        )
        grouped: dict[UUID, list[VersionRead]] = {item.id: [] for item in strategies}
        for item in versions:
            grouped[item.strategy_id].append(VersionRead.model_validate(item))
        return [
            StrategyRead(id=item.id, name=item.name, created_at=item.created_at, versions=grouped[item.id])
            for item in strategies
        ]
