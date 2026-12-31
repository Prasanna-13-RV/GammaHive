"""Bounded, process-local activity; never written to the database."""
from collections import OrderedDict, deque
from copy import deepcopy
from datetime import datetime, timezone
from threading import Lock
from time import time
from uuid import UUID

_lock = Lock()
_events: OrderedDict[UUID, deque[dict]] = OrderedDict()
_next_id = int(time() * 1000) * 1000
MAX_SESSIONS = 100
MAX_EVENTS = 300


def add(session_id: UUID, kind: str, agent: str | None, text: str, data: dict | None) -> None:
    global _next_id
    with _lock:
        _next_id += 1
        if session_id not in _events:
            if len(_events) >= MAX_SESSIONS:
                _events.popitem(last=False)
            _events[session_id] = deque(maxlen=MAX_EVENTS)
        _events.move_to_end(session_id)
        _events[session_id].append({
            "id": _next_id, "at": datetime.now(timezone.utc).isoformat(), "kind": kind,
            "agent": agent, "text": text[:1200], "data": deepcopy(data),
        })


def list_after(session_id: UUID, after: int, limit: int) -> list[dict]:
    with _lock:
        return deepcopy([event for event in _events.get(session_id, ()) if event["id"] > after][:limit])


def discard(session_id: UUID) -> None:
    with _lock:
        _events.pop(session_id, None)
