from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.database.models import LiveOrderRecord
from app.database.research import get_engine
from app.database.supabase_http import SupabaseStorageError, get_supabase_http, rows as http_rows, use_supabase_http
from app.team.store import utc
from app.trading.live import Ticket


def _view(r: LiveOrderRecord) -> dict:
    return {"id": str(r.id), "status": r.status, "ticket": r.ticket, "result": r.result,
            "created_at": utc(r.created_at).isoformat(), "decided_at": utc(r.decided_at).isoformat() if r.decided_at else None}


def _http_view(row: dict) -> dict:
    return {"id": row["id"], "status": row["status"], "ticket": row["ticket"], "result": row["result"],
            "created_at": datetime.fromisoformat(row["created_at"].replace("Z", "+00:00")).isoformat(),
            "decided_at": datetime.fromisoformat(row["decided_at"].replace("Z", "+00:00")).isoformat() if row["decided_at"] else None}


def save_new(user: UUID, ticket: Ticket, engine: Engine | None = None) -> dict:
    if use_supabase_http(engine):
        result = http_rows(get_supabase_http().request("POST", "live_orders", payload={
            "id": str(ticket.id), "user_id": str(user), "status": "pending", "ticket": ticket.model_dump(mode="json"),
            "created_at": ticket.created_at.isoformat(),
        }, prefer="return=representation"))
        if len(result) != 1:
            raise SupabaseStorageError("Supabase ticket creation returned an unexpected response.")
        return _http_view(result[0])
    with Session(engine or get_engine()) as s, s.begin():
        record = LiveOrderRecord(id=ticket.id, user_id=user, status="pending", ticket=ticket.model_dump(mode="json"),
                                 created_at=ticket.created_at)
        s.add(record)
        s.flush()
        return _view(record)


def get(user: UUID, ticket_id: UUID, engine: Engine | None = None) -> dict | None:
    if use_supabase_http(engine):
        result = http_rows(get_supabase_http().request("GET", "live_orders", params={
            "id": f"eq.{ticket_id}", "user_id": f"eq.{user}", "select": "*", "limit": "1",
        }))
        return _http_view(result[0]) if result else None
    with Session(engine or get_engine()) as s:
        r = s.get(LiveOrderRecord, ticket_id)
        return _view(r) if r is not None and r.user_id == user else None


def list_recent(user: UUID, limit: int = 20, engine: Engine | None = None) -> list[dict]:
    if use_supabase_http(engine):
        result = http_rows(get_supabase_http().request("GET", "live_orders", params={
            "user_id": f"eq.{user}", "select": "*", "order": "created_at.desc", "limit": str(limit),
        }))
        return [_http_view(item) for item in result]
    with Session(engine or get_engine()) as s:
        rows = s.scalars(select(LiveOrderRecord).where(LiveOrderRecord.user_id == user)
                         .order_by(LiveOrderRecord.created_at.desc()).limit(limit))
        return [_view(r) for r in rows]


def claim(user: UUID, ticket_id: UUID, engine: Engine | None = None) -> dict:
    """Atomically move pending -> placing so one approval can never send an order twice."""
    if use_supabase_http(engine):
        result = http_rows(get_supabase_http().request("PATCH", "live_orders", params={
            "id": f"eq.{ticket_id}", "user_id": f"eq.{user}", "status": "eq.pending",
        }, payload={"status": "placing", "decided_at": datetime.now(timezone.utc).isoformat()},
            prefer="return=representation"))
        if result:
            return _http_view(result[0])
        record = get(user, ticket_id)
        if record is None:
            raise LookupError("Ticket not found.")
        raise ValueError(f"This ticket is already {record['status']}.")
    with Session(engine or get_engine()) as s, s.begin():
        r = s.scalar(
            update(LiveOrderRecord)
            .where(LiveOrderRecord.id == ticket_id, LiveOrderRecord.user_id == user,
                   LiveOrderRecord.status == "pending")
            .values(status="placing", decided_at=datetime.now(timezone.utc))
            .returning(LiveOrderRecord)
        )
        if r is not None:
            return _view(r)
        r = s.scalar(select(LiveOrderRecord).where(LiveOrderRecord.id == ticket_id, LiveOrderRecord.user_id == user))
        if r is None:
            raise LookupError("Ticket not found.")
        raise ValueError(f"This ticket is already {r.status}.")


def finish(ticket_id: UUID, status: str, result: dict | None, engine: Engine | None = None) -> None:
    if use_supabase_http(engine):
        # A claimed ticket always has a decision time; protection updates preserve it too.
        get_supabase_http().request("PATCH", "live_orders", params={"id": f"eq.{ticket_id}"},
            payload={"status": status, "result": result})
        return
    with Session(engine or get_engine()) as s, s.begin():
        r = s.get(LiveOrderRecord, ticket_id)
        if r is not None:
            r.status, r.result = status, result
            r.decided_at = r.decided_at or datetime.now(timezone.utc)
