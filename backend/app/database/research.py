from __future__ import annotations

from functools import lru_cache
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import create_engine, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.database.models import ResearchRunRecord
from app.database.supabase_http import get_supabase_http, rows, use_supabase_http

if TYPE_CHECKING:
    from app.agents.orchestrator import ResearchRun


@lru_cache
def get_engine() -> Engine:
    settings = get_settings()
    if settings.uses_supabase_https:
        raise RuntimeError("This storage operation is not yet available over Supabase HTTPS.")
    url = settings.database_url
    if not url:
        raise RuntimeError("DATABASE_URL must be configured to store research runs.")
    return create_engine(url, pool_pre_ping=True, connect_args={"connect_timeout": 5})


def save_run(user_id: UUID, run: ResearchRun, engine: Engine | None = None) -> None:
    if use_supabase_http(engine):
        get_supabase_http().request("POST", "research_runs", payload={
            "id": str(run.conversation_id), "user_id": str(user_id), "instrument": run.instrument,
            "created_at": run.timestamp.isoformat(), "result": run.model_dump(mode="json"),
        })
        return
    with Session(engine or get_engine()) as session, session.begin():
        session.add(ResearchRunRecord(
            id=run.conversation_id, user_id=user_id, instrument=run.instrument,
            created_at=run.timestamp, result=run.model_dump(mode="json"),
        ))


def list_runs(user_id: UUID, engine: Engine | None = None) -> list[ResearchRun]:
    from app.agents.orchestrator import ResearchRun

    if use_supabase_http(engine):
        result = rows(get_supabase_http().request("GET", "research_runs", params={
            "select": "result", "user_id": f"eq.{user_id}", "order": "created_at.desc", "limit": "20",
        }))
        return [ResearchRun.model_validate(record["result"]) for record in result]
    with Session(engine or get_engine()) as session:
        records = session.scalars(
            select(ResearchRunRecord)
            .where(ResearchRunRecord.user_id == user_id)
            .order_by(ResearchRunRecord.created_at.desc())
            .limit(20)
        )
        return [ResearchRun.model_validate(record.result) for record in records]
