from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool

from app.core.auth import AuthenticatedUser, authenticated_user_id, get_current_user
from app.team import store

router = APIRouter(prefix="/api/v1", tags=["telemetry"])


@router.get("/telemetry")
async def telemetry(user: Annotated[AuthenticatedUser, Depends(get_current_user)]) -> dict:
    """Only this user's persisted run usage; server-wide request data is private."""
    try:
        saved = await run_in_threadpool(store.ai_usage_totals, authenticated_user_id(user))
    except (SQLAlchemyError, RuntimeError):
        saved = None
    return {"saved_usage": saved}
