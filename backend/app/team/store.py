"""Database access for agent files, setting proposals, trading sessions and their event feed."""
from datetime import datetime, timezone
from uuid import UUID, uuid4

from sqlalchemy import delete, select, update
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.database.models import AgentFileRecord, AgentProposalRecord, SessionEventRecord, TradingSessionRecord
from app.database.research import get_engine
from app.database.supabase_http import use_supabase_http
from app.team import agent_files as af
from app.team import supabase_store, transient_events

KEEP_EVENTS = 1500


def utc(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)  # SQLite returns naive datetimes
    return value


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ---- agent files -------------------------------------------------------------------------------------
def load_agent(user: UUID, agent_id: str, engine: Engine | None = None) -> af.AgentFile:
    if use_supabase_http(engine):
        return supabase_store.load_agent(user, agent_id)
    with Session(engine or get_engine()) as s:
        record = s.get(AgentFileRecord, (user, agent_id))
        if record is not None:
            try:
                return af.parse(record.content)
            except af.AgentFileError:
                pass  # a corrupt stored file falls back to the built-in default
        return af.default_file(agent_id)


def load_agents(user: UUID, engine: Engine | None = None) -> dict[str, af.AgentFile]:
    return {agent_id: load_agent(user, agent_id, engine) for agent_id in af.PARAMS}


def save_agent(user: UUID, agent: af.AgentFile, engine: Engine | None = None) -> None:
    if use_supabase_http(engine):
        return supabase_store.save_agent(user, agent)
    with Session(engine or get_engine()) as s, s.begin():
        record = s.get(AgentFileRecord, (user, agent.id))
        content = af.serialize(agent)
        if record is None:
            s.add(AgentFileRecord(user_id=user, agent_id=agent.id, content=content, updated_at=_now()))
        else:
            record.content, record.updated_at = content, _now()


def reset_agent(user: UUID, agent_id: str, engine: Engine | None = None) -> None:
    if use_supabase_http(engine):
        return supabase_store.reset_agent(user, agent_id)
    with Session(engine or get_engine()) as s, s.begin():
        s.execute(delete(AgentFileRecord).where(AgentFileRecord.user_id == user, AgentFileRecord.agent_id == agent_id))


# ---- proposals ---------------------------------------------------------------------------------------
def add_proposal(user: UUID, agent_id: str, param: str, old: float | None, new: float, reason: str,
                 engine: Engine | None = None) -> UUID | None:
    if use_supabase_http(engine):
        return supabase_store.add_proposal(user, agent_id, param, old, new, reason)
    with Session(engine or get_engine()) as s, s.begin():
        exists = s.scalars(select(AgentProposalRecord).where(
            AgentProposalRecord.user_id == user, AgentProposalRecord.agent_id == agent_id,
            AgentProposalRecord.param == param, AgentProposalRecord.status == "pending")).first()
        if exists is not None:
            return None
        record = AgentProposalRecord(id=uuid4(), user_id=user, agent_id=agent_id, param=param, old_value=old,
                                     new_value=new, reason=reason[:500], status="pending", created_at=_now())
        s.add(record)
        return record.id


def list_proposals(user: UUID, status: str | None = "pending", engine: Engine | None = None) -> list[dict]:
    if use_supabase_http(engine):
        return supabase_store.list_proposals(user, status)
    with Session(engine or get_engine()) as s:
        query = select(AgentProposalRecord).where(AgentProposalRecord.user_id == user)
        if status:
            query = query.where(AgentProposalRecord.status == status)
        rows = s.scalars(query.order_by(AgentProposalRecord.created_at.desc()).limit(50))
        return [{"id": str(r.id), "agent_id": r.agent_id, "param": r.param,
                 "old_value": float(r.old_value) if r.old_value is not None else None, "new_value": float(r.new_value),
                 "reason": r.reason, "status": r.status, "created_at": utc(r.created_at).isoformat()} for r in rows]


def resolve_proposal(user: UUID, proposal_id: UUID, approve: bool, engine: Engine | None = None) -> dict:
    """Approve (applies the setting change to the agent's file) or reject a pending proposal."""
    if use_supabase_http(engine):
        return supabase_store.resolve_proposal(user, proposal_id, approve)
    with Session(engine or get_engine()) as s, s.begin():
        record = s.get(AgentProposalRecord, proposal_id)
        if record is None or record.user_id != user:
            raise LookupError("Proposal not found.")
        if record.status != "pending":
            raise ValueError("That proposal was already handled.")
        if approve:
            file_record = s.get(AgentFileRecord, (user, record.agent_id))
            try:
                agent = af.parse(file_record.content) if file_record else af.default_file(record.agent_id)
            except af.AgentFileError:
                agent = af.default_file(record.agent_id)
            updated = af.with_param(agent, record.param, float(record.new_value))
            content = af.serialize(updated)
            if file_record is None:
                s.add(AgentFileRecord(user_id=user, agent_id=agent.id, content=content, updated_at=_now()))
            else:
                file_record.content, file_record.updated_at = content, _now()
        record.status = "approved" if approve else "rejected"
        return {"id": str(record.id), "status": record.status}


# ---- sessions ----------------------------------------------------------------------------------------
def _summary(r: TradingSessionRecord) -> dict:
    """Latest known balance of the run, in USDT and in the run's own currency."""
    cfg, usage = r.config or {}, r.usage or {}
    fx = float(cfg.get("fx_inr_per_usdt") or 1.0) if cfg.get("currency") == "INR" else 1.0
    start = (r.paper_state or {}).get("starting_cash")
    equity = usage.get("equity", start) if cfg.get("mode") != "live_assist" else None
    return {"own_paper_account": r.paper_state is not None, "starting_usdt": start, "equity_usdt": equity,
            "return_pct": usage.get("return_pct", 0.0 if start else None),
            "equity_in_currency": round(equity * fx, 2) if equity is not None else None}


def session_view(r: TradingSessionRecord) -> dict:
    return {"id": str(r.id), "status": r.status, "config": r.config, "usage": r.usage, "cycles": r.cycles,
            "created_at": utc(r.created_at).isoformat(),
            "last_cycle_at": utc(r.last_cycle_at).isoformat() if r.last_cycle_at else None,
            "next_cycle_at": utc(r.next_cycle_at).isoformat() if r.next_cycle_at else None, "note": r.note,
            "summary": _summary(r)}


def create_session(user: UUID, config: dict, engine: Engine | None = None, paper_state: dict | None = None) -> dict:
    if use_supabase_http(engine):
        return supabase_store.create_session(user, config, paper_state)
    with Session(engine or get_engine()) as s, s.begin():
        record = TradingSessionRecord(
            id=uuid4(), user_id=user, status="running", config=config, cycles=0, created_at=_now(),
            next_cycle_at=_now(), paper_state=paper_state,
            usage={"calls": 0, "skipped": 0, "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0, "pending_review": []})
        s.add(record)
        s.flush()
        return session_view(record)


def load_run_paper(session_id: UUID, engine: Engine | None = None) -> dict | None:
    """The run's own paper account state, or None for older runs that share the user's paper account."""
    if use_supabase_http(engine):
        return supabase_store.load_run_paper(session_id)
    with Session(engine or get_engine()) as s:
        record = s.get(TradingSessionRecord, session_id)
        return dict(record.paper_state) if record is not None and record.paper_state is not None else None


def save_run_paper(session_id: UUID, state: dict, engine: Engine | None = None) -> None:
    if use_supabase_http(engine):
        return supabase_store.save_run_paper(session_id, state)
    with Session(engine or get_engine()) as s, s.begin():
        record = s.get(TradingSessionRecord, session_id)
        if record is not None:
            record.paper_state = state


def ai_usage_totals(user: UUID, engine: Engine | None = None) -> dict:
    """AI usage summed over every run the user has ever started (persisted, survives restarts)."""
    if use_supabase_http(engine):
        return supabase_store.ai_usage_totals(user)
    totals = {"runs": 0, "calls": 0, "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0, "premium_requests": 0.0}
    with Session(engine or get_engine()) as s:
        for usage in s.scalars(select(TradingSessionRecord.usage).where(TradingSessionRecord.user_id == user)):
            usage = usage or {}
            totals["runs"] += 1
            for key in ("calls", "input_tokens", "output_tokens"):
                totals[key] += int(usage.get(key, 0) or 0)
            totals["cost_usd"] = round(totals["cost_usd"] + float(usage.get("cost_usd", 0) or 0), 5)
            totals["premium_requests"] = round(totals["premium_requests"] + float(usage.get("premium_requests", 0) or 0), 3)
    return totals


def get_session(session_id: UUID, user: UUID | None = None, engine: Engine | None = None) -> dict | None:
    if use_supabase_http(engine):
        return supabase_store.get_session(session_id, user)
    with Session(engine or get_engine()) as s:
        record = s.get(TradingSessionRecord, session_id)
        if record is None or (user is not None and record.user_id != user):
            return None
        return {**session_view(record), "user_id": str(record.user_id)}


def list_sessions(user: UUID, engine: Engine | None = None, limit: int = 100) -> list[dict]:
    if use_supabase_http(engine):
        return supabase_store.list_sessions(user, limit)
    with Session(engine or get_engine()) as s:
        rows = s.scalars(select(TradingSessionRecord).where(TradingSessionRecord.user_id == user)
                         .order_by(TradingSessionRecord.created_at.desc()).limit(limit))
        return [session_view(r) for r in rows]


def update_session(session_id: UUID, engine: Engine | None = None, **fields) -> None:
    if use_supabase_http(engine):
        return supabase_store.update_session(session_id, **fields)
    with Session(engine or get_engine()) as s, s.begin():
        record = s.get(TradingSessionRecord, session_id)
        if record is not None:
            for key, value in fields.items():
                setattr(record, key, value)


def edit_paused_session(session_id: UUID, user: UUID, config: dict, engine: Engine | None = None) -> bool:
    if use_supabase_http(engine):
        return supabase_store.edit_paused_session(session_id, user, config)
    with Session(engine or get_engine()) as s, s.begin():
        result = s.execute(update(TradingSessionRecord).where(
            TradingSessionRecord.id == session_id, TradingSessionRecord.user_id == user,
            TradingSessionRecord.status == "paused").values(config=config))
        return result.rowcount == 1


def delete_session(session_id: UUID, user: UUID, engine: Engine | None = None) -> bool:
    """Delete a run with its events and its own paper account. Returns False when it is not the user's."""
    if use_supabase_http(engine):
        deleted = supabase_store.delete_session(session_id, user)
        if deleted:
            transient_events.discard(session_id)
        return deleted
    with Session(engine or get_engine()) as s, s.begin():
        record = s.get(TradingSessionRecord, session_id)
        if record is None or record.user_id != user:
            return False
        s.execute(delete(SessionEventRecord).where(SessionEventRecord.session_id == session_id))
        s.delete(record)
    transient_events.discard(session_id)
    return True


def due_sessions(now: datetime, engine: Engine | None = None) -> list[UUID]:
    if use_supabase_http(engine):
        return supabase_store.due_sessions(now)
    with Session(engine or get_engine()) as s:
        rows = s.scalars(select(TradingSessionRecord).where(TradingSessionRecord.status == "running"))
        return [r.id for r in rows if r.next_cycle_at is None or utc(r.next_cycle_at) <= now]


def add_event(session_id: UUID, kind: str, agent: str | None, text: str, data: dict | None = None,
              engine: Engine | None = None) -> None:
    transient_events.add(session_id, kind, agent, text, data)


def list_events(session_id: UUID, after: int = 0, limit: int = 200, engine: Engine | None = None) -> list[dict]:
    if use_supabase_http(engine):
        saved = supabase_store.list_events(session_id, after, limit)
    else:
        with Session(engine or get_engine()) as s:
            records = s.scalars(select(SessionEventRecord).where(
                SessionEventRecord.session_id == session_id, SessionEventRecord.id > after)
                .order_by(SessionEventRecord.id).limit(limit))
            saved = [{"id": r.id, "at": utc(r.created_at).isoformat(), "kind": r.kind, "agent": r.agent,
                      "text": r.text, "data": r.data} for r in records]
    return (saved + transient_events.list_after(session_id, after, limit - len(saved)))[:limit]


def prune_events(session_id: UUID, engine: Engine | None = None) -> None:
    # Historical events are retained; new in-memory activity is bounded on insertion.
    return
