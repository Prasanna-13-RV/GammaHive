import logging
from datetime import datetime, timezone
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool

from app.api.routes.coindcx import get_coindcx_client
from app.core.auth import AuthenticatedUser, authenticated_user_id, get_current_user
from app.integrations.coindcx import CoinDCXPublicClient
from app.strategies.backtest import (
    BacktestReport, BacktestRequest, OptimizationReport, OptimizationRequest, optimize_walk_forward, run_backtest,
)
from app.strategies.weekly import WeeklyScan, scan_weekly
from app.strategies.registry import (
    StrategyInput, StrategyNotFound, StrategyRead, VersionInput, VersionLimitReached, VersionRead,
    add_version, create_strategy, list_strategies,
)

router = APIRouter(
    prefix="/api/v1/strategies", tags=["Strategy research"], dependencies=[Depends(get_current_user)],
)
logger = logging.getLogger(__name__)


@router.get("/registry", response_model=list[StrategyRead])
async def registry(user: Annotated[AuthenticatedUser, Depends(get_current_user)]) -> list[StrategyRead]:
    try:
        return await run_in_threadpool(list_strategies, authenticated_user_id(user))
    except (SQLAlchemyError, RuntimeError) as error:
        logger.error("Could not retrieve strategy registry (%s).", type(error).__name__)
        raise HTTPException(status_code=503, detail="Strategy registry is unavailable.") from error


@router.post("/registry", response_model=StrategyRead, status_code=201)
async def register(
    data: StrategyInput, user: Annotated[AuthenticatedUser, Depends(get_current_user)],
) -> StrategyRead:
    try:
        return await run_in_threadpool(create_strategy, authenticated_user_id(user), data)
    except (SQLAlchemyError, RuntimeError) as error:
        logger.error("Could not save strategy draft (%s).", type(error).__name__)
        raise HTTPException(status_code=503, detail="Strategy draft could not be saved.") from error


@router.post("/registry/{strategy_id}/versions", response_model=VersionRead, status_code=201)
async def register_version(
    strategy_id: UUID, data: VersionInput, user: Annotated[AuthenticatedUser, Depends(get_current_user)],
) -> VersionRead:
    try:
        return await run_in_threadpool(add_version, authenticated_user_id(user), strategy_id, data)
    except StrategyNotFound as error:
        raise HTTPException(status_code=404, detail="Strategy not found.") from error
    except VersionLimitReached as error:
        raise HTTPException(status_code=409, detail="A strategy may have at most 100 versions.") from error
    except (SQLAlchemyError, RuntimeError) as error:
        logger.error("Could not save strategy version (%s).", type(error).__name__)
        raise HTTPException(status_code=503, detail="Strategy version could not be saved.") from error


@router.get("/weekly-scan", response_model=WeeklyScan)
async def weekly_scan(
    client: Annotated[CoinDCXPublicClient, Depends(get_coindcx_client)],
) -> WeeklyScan:
    result = await scan_weekly(client, datetime.now(timezone.utc))
    if result.status == "failed":
        raise HTTPException(status_code=503, detail=result.errors)
    return result


@router.post("/backtest", response_model=BacktestReport)
async def backtest(
    request: BacktestRequest,
    client: Annotated[CoinDCXPublicClient, Depends(get_coindcx_client)],
) -> BacktestReport:
    candles = await client.get_spot_candles(request.pair, "1d", 365, None, None)
    try:
        return await run_in_threadpool(run_backtest, request, candles, datetime.now(timezone.utc))
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.post("/walk-forward", response_model=OptimizationReport)
async def walk_forward(
    request: OptimizationRequest,
    client: Annotated[CoinDCXPublicClient, Depends(get_coindcx_client)],
) -> OptimizationReport:
    candles = await client.get_spot_candles(request.template.pair, "1d", 365, None, None)
    try:
        return await run_in_threadpool(optimize_walk_forward, request, candles, datetime.now(timezone.utc))
    except ValueError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
