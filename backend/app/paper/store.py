from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.database.models import PaperAccountRecord
from app.database.research import get_engine
from app.database.supabase_http import get_supabase_http, rows, use_supabase_http
from app.paper.engine import PaperAccount


def load_account(user_id: UUID, engine: Engine | None = None) -> PaperAccount | None:
    if use_supabase_http(engine):
        result = rows(get_supabase_http().request("GET", "paper_accounts", params={
            "user_id": f"eq.{user_id}", "select": "state", "limit": "1",
        }))
        return PaperAccount.model_validate(result[0]["state"]) if result else None
    with Session(engine or get_engine()) as session:
        record = session.get(PaperAccountRecord, user_id)
        return PaperAccount.model_validate(record.state) if record else None


def save_account(user_id: UUID, account: PaperAccount, engine: Engine | None = None) -> None:
    if use_supabase_http(engine):
        get_supabase_http().request("POST", "paper_accounts", params={"on_conflict": "user_id"},
            payload={"user_id": str(user_id), "state": account.model_dump(mode="json"),
                     "updated_at": datetime.now(timezone.utc).isoformat()},
            prefer="resolution=merge-duplicates")
        return
    with Session(engine or get_engine()) as session, session.begin():
        record = session.get(PaperAccountRecord, user_id)
        state = account.model_dump(mode="json")
        if record is None:
            session.add(PaperAccountRecord(user_id=user_id, state=state, updated_at=datetime.now(timezone.utc)))
        else:
            record.state, record.updated_at = state, datetime.now(timezone.utc)
