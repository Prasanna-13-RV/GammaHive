"""Per-user live limits; server settings remain hard upper bounds."""
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.database.models import LiveLimitsRecord
from app.database.research import get_engine
from app.database.supabase_http import SupabaseStorageError, get_supabase_http, rows, use_supabase_http


class LiveLimits(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    max_margin_usdt: float = Field(gt=0, le=1e9)
    max_leverage: float = Field(ge=1, le=20)


def load(user: UUID, engine: Engine | None = None) -> LiveLimits | None:
    if use_supabase_http(engine):
        found = rows(get_supabase_http().request("GET", "live_limits", params={
            "user_id": f"eq.{user}", "select": "max_margin_usdt,max_leverage", "limit": "1",
        }))
        return LiveLimits.model_validate(found[0]) if found else None
    with Session(engine or get_engine()) as session:
        record = session.get(LiveLimitsRecord, user)
        return LiveLimits(max_margin_usdt=record.max_margin_usdt, max_leverage=record.max_leverage) if record else None


def save(user: UUID, value: LiveLimits, engine: Engine | None = None) -> None:
    if use_supabase_http(engine):
        result = rows(get_supabase_http().request("POST", "live_limits", params={"on_conflict": "user_id"},
            payload={"user_id": str(user), **value.model_dump()}, prefer="resolution=merge-duplicates,return=representation"))
        if len(result) != 1:
            raise SupabaseStorageError("Live limits could not be saved.")
        return
    with Session(engine or get_engine()) as session, session.begin():
        record = session.get(LiveLimitsRecord, user)
        if record is None:
            session.add(LiveLimitsRecord(user_id=user, **value.model_dump()))
        else:
            record.max_margin_usdt = value.max_margin_usdt
            record.max_leverage = value.max_leverage


def effective(config: Settings, value: LiveLimits | None) -> Settings:
    if value is None:
        return config
    return config.model_copy(update={
        "live_max_margin_usdt": min(config.live_max_margin_usdt, value.max_margin_usdt),
        "live_max_leverage": min(config.live_max_leverage, value.max_leverage),
    })
