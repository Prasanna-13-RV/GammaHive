"""HTTPS storage for the AI team and its background runner."""
from datetime import datetime, timezone
from uuid import UUID, uuid4

from app.database.models import TradingSessionRecord
from app.database.supabase_http import SupabaseStorageError, get_supabase_http, rows
from app.team import agent_files as af


def _read(table: str, **params: str) -> list[dict]:
    return rows(get_supabase_http().request("GET", table, params=params))


def _one(table: str, **params: str) -> dict | None:
    found = _read(table, limit="1", **params)
    return found[0] if found else None


def _dt(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value.replace("Z", "+00:00")) if value else None


def _view(row: dict) -> dict:
    from app.team.store import session_view

    record = TradingSessionRecord(
        id=UUID(row["id"]), user_id=UUID(row["user_id"]), status=row["status"], config=row["config"],
        usage=row["usage"], cycles=row["cycles"], created_at=_dt(row["created_at"]),
        last_cycle_at=_dt(row["last_cycle_at"]), next_cycle_at=_dt(row["next_cycle_at"]),
        note=row["note"], paper_state=row["paper_state"],
    )
    return session_view(record)


def _pages(table: str, **params: str) -> list[dict]:
    result: list[dict] = []
    while True:
        page = _read(table, limit="1000", offset=str(len(result)), **params)
        result.extend(page)
        if not page:
            return result


def load_agent(user: UUID, agent_id: str) -> af.AgentFile:
    row = _one("agent_files", user_id=f"eq.{user}", agent_id=f"eq.{agent_id}", select="content")
    if row:
        try:
            return af.parse(row["content"])
        except af.AgentFileError:
            pass
    return af.default_file(agent_id)


def save_agent(user: UUID, agent: af.AgentFile) -> None:
    get_supabase_http().request("POST", "agent_files", params={"on_conflict": "user_id,agent_id"},
        payload={"user_id": str(user), "agent_id": agent.id, "content": af.serialize(agent),
                 "updated_at": datetime.now(timezone.utc).isoformat()}, prefer="resolution=merge-duplicates")


def reset_agent(user: UUID, agent_id: str) -> None:
    get_supabase_http().request("DELETE", "agent_files", params={"user_id": f"eq.{user}", "agent_id": f"eq.{agent_id}"})


def add_proposal(user: UUID, agent_id: str, param: str, old: float | None, new: float, reason: str) -> UUID | None:
    if _one("agent_proposals", user_id=f"eq.{user}", agent_id=f"eq.{agent_id}", param=f"eq.{param}",
            status="eq.pending", select="id"):
        return None
    proposal_id = uuid4()
    get_supabase_http().request("POST", "agent_proposals", payload={
        "id": str(proposal_id), "user_id": str(user), "agent_id": agent_id, "param": param,
        "old_value": old, "new_value": new, "reason": reason[:500], "status": "pending",
        "created_at": datetime.now(timezone.utc).isoformat(),
    })
    return proposal_id


def list_proposals(user: UUID, status: str | None) -> list[dict]:
    params = {"user_id": f"eq.{user}", "select": "*", "order": "created_at.desc", "limit": "50"}
    if status:
        params["status"] = f"eq.{status}"
    return [{"id": r["id"], "agent_id": r["agent_id"], "param": r["param"],
             "old_value": float(r["old_value"]) if r["old_value"] is not None else None,
             "new_value": float(r["new_value"]), "reason": r["reason"], "status": r["status"],
             "created_at": _dt(r["created_at"]).isoformat()} for r in _read("agent_proposals", **params)]


def resolve_proposal(user: UUID, proposal_id: UUID, approve: bool) -> dict:
    for _ in range(5):
        proposal = _one("agent_proposals", id=f"eq.{proposal_id}", user_id=f"eq.{user}", select="*")
        if proposal is None:
            raise LookupError("Proposal not found.")
        if proposal["status"] != "pending":
            raise ValueError("That proposal was already handled.")
        file_row = None
        content = None
        if approve:
            file_row = _one("agent_files", user_id=f"eq.{user}", agent_id=f"eq.{proposal['agent_id']}", select="content")
            try:
                agent = af.parse(file_row["content"]) if file_row else af.default_file(proposal["agent_id"])
            except af.AgentFileError:
                agent = af.default_file(proposal["agent_id"])
            content = af.serialize(af.with_param(agent, proposal["param"], float(proposal["new_value"])))
        result = get_supabase_http().request("POST", "gammahive_resolve_agent_proposal", rpc=True, payload={
            "p_user": str(user), "p_proposal": str(proposal_id), "p_approve": approve,
            "p_expected_content": file_row["content"] if file_row else None,
            "p_new_content": content,
        })
        if result == "retry":
            continue
        if result == "missing":
            raise LookupError("Proposal not found.")
        if result == "handled":
            raise ValueError("That proposal was already handled.")
        if result == "ok":
            return {"id": str(proposal_id), "status": "approved" if approve else "rejected"}
        raise SupabaseStorageError("Supabase proposal update returned an unexpected response.")
    raise SupabaseStorageError("Agent file changed repeatedly; retry the proposal.")


def create_session(user: UUID, config: dict, paper_state: dict | None) -> dict:
    now = datetime.now(timezone.utc).isoformat()
    payload = {"id": str(uuid4()), "user_id": str(user), "status": "running", "config": config,
               "cycles": 0, "created_at": now, "next_cycle_at": now, "paper_state": paper_state,
               "usage": {"calls": 0, "skipped": 0, "input_tokens": 0, "output_tokens": 0,
                         "cost_usd": 0.0, "pending_review": []}}
    result = rows(get_supabase_http().request("POST", "trading_sessions", payload=payload, prefer="return=representation"))
    if len(result) != 1:
        raise SupabaseStorageError("Supabase session creation returned an unexpected response.")
    return _view(result[0])


def load_run_paper(session_id: UUID) -> dict | None:
    row = _one("trading_sessions", id=f"eq.{session_id}", select="paper_state")
    return dict(row["paper_state"]) if row and row["paper_state"] is not None else None


def save_run_paper(session_id: UUID, state: dict) -> None:
    get_supabase_http().request("PATCH", "trading_sessions", params={"id": f"eq.{session_id}"}, payload={"paper_state": state})


def ai_usage_totals(user: UUID) -> dict:
    totals = {"runs": 0, "calls": 0, "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0, "premium_requests": 0.0}
    for row in _pages("trading_sessions", user_id=f"eq.{user}", select="usage", order="id.asc"):
        usage = row["usage"] or {}
        totals["runs"] += 1
        for key in ("calls", "input_tokens", "output_tokens"):
            totals[key] += int(usage.get(key, 0) or 0)
        totals["cost_usd"] = round(totals["cost_usd"] + float(usage.get("cost_usd", 0) or 0), 5)
        totals["premium_requests"] = round(totals["premium_requests"] + float(usage.get("premium_requests", 0) or 0), 3)
    return totals


def get_session(session_id: UUID, user: UUID | None) -> dict | None:
    params = {"id": f"eq.{session_id}", "select": "*"}
    if user is not None:
        params["user_id"] = f"eq.{user}"
    row = _one("trading_sessions", **params)
    return {**_view(row), "user_id": row["user_id"]} if row else None


def list_sessions(user: UUID, limit: int) -> list[dict]:
    return [_view(row) for row in _read("trading_sessions", user_id=f"eq.{user}", select="*",
                                        order="created_at.desc", limit=str(limit))]


def update_session(session_id: UUID, **fields) -> None:
    payload = {key: value.isoformat() if isinstance(value, datetime) else value for key, value in fields.items()}
    get_supabase_http().request("PATCH", "trading_sessions", params={"id": f"eq.{session_id}"}, payload=payload)


def edit_paused_session(session_id: UUID, user: UUID, config: dict) -> bool:
    result = get_supabase_http().request(
        "PATCH", "trading_sessions",
        params={"id": f"eq.{session_id}", "user_id": f"eq.{user}", "status": "eq.paused", "select": "id"},
        payload={"config": config}, prefer="return=representation")
    return bool(rows(result))


def delete_session(session_id: UUID, user: UUID) -> bool:
    result = get_supabase_http().request("DELETE", "trading_sessions", params={"id": f"eq.{session_id}",
        "user_id": f"eq.{user}", "select": "id"}, prefer="return=representation")
    return bool(rows(result))


def due_sessions(now: datetime) -> list[UUID]:
    found = _pages("trading_sessions", select="id", status="eq.running", order="id.asc",
                   **{"or": f"(next_cycle_at.is.null,next_cycle_at.lte.{now.isoformat()})"})
    return [UUID(row["id"]) for row in found]


def add_event(session_id: UUID, kind: str, agent: str | None, text: str, data: dict | None) -> None:
    get_supabase_http().request("POST", "session_events", payload={"session_id": str(session_id),
        "created_at": datetime.now(timezone.utc).isoformat(), "kind": kind, "agent": agent, "text": text[:1200], "data": data})


def list_events(session_id: UUID, after: int, limit: int) -> list[dict]:
    found = _read("session_events", session_id=f"eq.{session_id}", id=f"gt.{after}",
                  select="id,created_at,kind,agent,text,data", order="id.asc", limit=str(limit))
    return [{"id": r["id"], "at": _dt(r["created_at"]).isoformat(), "kind": r["kind"], "agent": r["agent"],
             "text": r["text"], "data": r["data"]} for r in found]


def prune_events(session_id: UUID) -> None:
    found = _read("session_events", session_id=f"eq.{session_id}", select="id", order="id.desc", offset="1500", limit="1")
    if found:
        get_supabase_http().request("DELETE", "session_events", params={"session_id": f"eq.{session_id}",
            "id": f"lte.{found[0]['id']}"})
