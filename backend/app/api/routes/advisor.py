import logging
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict
from starlette.concurrency import run_in_threadpool

from app.core.auth import AuthenticatedUser, authenticated_user_id, get_current_user
from app.core.config import get_settings
from app.api.routes.coindcx import get_account_client
from app.integrations.coindcx_account import CoinDCXAccountClient
from app.team import advisor, live_learning, store
from app.team import session as ses

router = APIRouter(prefix="/api/v1/advisor", tags=["Account advisor"], dependencies=[Depends(get_current_user)])
logger = logging.getLogger(__name__)
User = Annotated[AuthenticatedUser, Depends(get_current_user)]


class ReviewBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    force: bool = False


def _deps(request: Request, account: CoinDCXAccountClient) -> ses.Deps:
    s = request.app.state
    return ses.Deps(market=s.coindcx, news=s.news, ai=s.ai, account=account, config=get_settings())


@router.post("/review")
async def review(body: ReviewBody, request: Request, user: User,
                 account: Annotated[CoinDCXAccountClient, Depends(get_account_client)]) -> dict:
    """Read the linked CoinDCX account and return audits and suggestions (cached for a few minutes)."""
    owner = authenticated_user_id(user)
    agents = await run_in_threadpool(store.load_agents, owner)
    return (await advisor.review(_deps(request, account), owner, agents, body.force)).model_dump(mode="json")


class NullFeed:
    async def add(self, *a, **k) -> None: ...
    async def status(self, *a, **k) -> None: ...
    async def say(self, *a, **k) -> None: ...


@router.post("/learn")
async def learn(request: Request, user: User,
                account: Annotated[CoinDCXAccountClient, Depends(get_account_client)]) -> dict:
    """Find real trades (opened through approved tickets) that have closed, and let the reviewer learn from them."""
    owner = authenticated_user_id(user)
    deps = _deps(request, account)
    if deps.account is None or not deps.account.configured:
        return {"closed": [], "lessons": 0, "message": "Link your CoinDCX account first."}
    closed = await live_learning.reconcile(owner, deps.account, deps.market, deps.engine)
    if not closed:
        return {"closed": [], "lessons": 0, "message": "No newly closed real trades to learn from."}
    agents = await run_in_threadpool(store.load_agents, owner)
    usage = {"calls": 0, "skipped": 0, "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0, "pending_review": list(closed)}
    session = {"id": "00000000-0000-0000-0000-000000000000", "config": ses.SessionConfig().model_dump(mode="json"), "usage": usage}
    from datetime import datetime, timezone
    before = sum(len(x.lessons) for x in agents.values())
    await ses._review(deps, NullFeed(), session, usage, agents, owner, datetime.now(timezone.utc))   # updates `agents` in place
    done = not usage["pending_review"]
    return {"closed": closed, "lessons_added": sum(len(x.lessons) for x in agents.values()) - before,
            "message": "Reviewed." if done else "The AI could not review them just now; they will be reviewed next time."}
