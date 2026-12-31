import asyncio
import logging
from datetime import datetime, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool

from app.api.routes.coindcx import get_coindcx_client, validate_pair
from app.core.auth import AuthenticatedUser, authenticated_user_id, get_current_user
from app.integrations.coindcx import CoinDCXError, CoinDCXPublicClient
from app.paper import engine, service, store

router = APIRouter(prefix="/api/v1/paper", tags=["Paper trading"], dependencies=[Depends(get_current_user)])
logger = logging.getLogger(__name__)


class OpenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    pair: str
    venue: Literal["spot", "futures"]
    side: Literal["long", "short"]
    margin: float = Field(gt=0, le=1e9)
    leverage: float = Field(default=1, ge=1, le=10)
    stop: float | None = Field(default=None, gt=0)
    target: float | None = Field(default=None, gt=0)
    source: Literal["manual", "verdict"] = "manual"


class ResetRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    starting_cash: float = Field(default=1000, ge=10, le=1e9)


_prices = service.live_prices


async def _load(owner) -> engine.PaperAccount:
    try:
        return await run_in_threadpool(store.load_account, owner) or engine.new_account()
    except (SQLAlchemyError, RuntimeError) as error:
        logger.error("Could not load paper account (%s).", type(error).__name__)
        raise HTTPException(status_code=503, detail="Paper trading storage is unavailable (apply migration 0006).") from error


async def _save(owner, acct: engine.PaperAccount) -> None:
    try:
        await run_in_threadpool(store.save_account, owner, acct)
    except (SQLAlchemyError, RuntimeError) as error:
        logger.error("Could not save paper account (%s).", type(error).__name__)
        raise HTTPException(status_code=503, detail="Paper trading storage is unavailable (apply migration 0006).") from error


async def _tick(acct: engine.PaperAccount, market: CoinDCXPublicClient, now: datetime) -> dict[str, float]:
    try:
        prices, _closed = await service.tick(acct, market, now)
    except CoinDCXError as error:
        raise HTTPException(status_code=503, detail=f"Could not fetch prices: {error}") from error
    return prices


@router.get("")
async def get_account(
    market: Annotated[CoinDCXPublicClient, Depends(get_coindcx_client)],
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
) -> dict:
    owner = authenticated_user_id(user)
    acct = await _load(owner)
    now = datetime.now(timezone.utc)
    before = (len(acct.positions), acct.cash)
    prices = await _tick(acct, market, now) if acct.positions else {}
    if (len(acct.positions), acct.cash) != before or acct.positions:
        await _save(owner, acct)
    return engine.mark_to_market(acct, prices, now)


@router.post("/open")
async def open_trade(
    body: OpenRequest,
    market: Annotated[CoinDCXPublicClient, Depends(get_coindcx_client)],
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
) -> dict:
    owner = authenticated_user_id(user)
    pair = validate_pair(body.pair)
    acct = await _load(owner)
    now = datetime.now(timezone.utc)
    try:
        price = (await _prices(market, {pair})).get(pair)
        if price is None:
            raise HTTPException(status_code=503, detail="No live price for that pair.")
        engine.open_position(acct, pair=pair, venue=body.venue, side=body.side, margin=body.margin,
                             leverage=body.leverage, price=price, stop=body.stop, target=body.target,
                             now=now, source=body.source)
    except engine.PaperError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    except CoinDCXError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    await _save(owner, acct)
    return engine.mark_to_market(acct, {pair: price}, now)


@router.post("/close/{position_id}")
async def close_trade(
    position_id: str,
    market: Annotated[CoinDCXPublicClient, Depends(get_coindcx_client)],
    user: Annotated[AuthenticatedUser, Depends(get_current_user)],
) -> dict:
    owner = authenticated_user_id(user)
    acct = await _load(owner)
    pos = next((p for p in acct.positions if str(p.id) == position_id), None)
    if pos is None:
        raise HTTPException(status_code=404, detail="Open position not found.")
    now = datetime.now(timezone.utc)
    try:
        prices = await _prices(market, {p.pair for p in acct.positions})
    except CoinDCXError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    if pos.pair not in prices:
        raise HTTPException(status_code=503, detail="No live price for that pair.")
    engine.close_manual(acct, pos, prices[pos.pair], now)
    await _save(owner, acct)
    return engine.mark_to_market(acct, prices, now)


@router.post("/reset")
async def reset(body: ResetRequest, user: Annotated[AuthenticatedUser, Depends(get_current_user)]) -> dict:
    owner = authenticated_user_id(user)
    acct = engine.new_account(body.starting_cash)
    await _save(owner, acct)
    return engine.mark_to_market(acct, {}, datetime.now(timezone.utc))
