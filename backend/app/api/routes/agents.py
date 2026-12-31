import asyncio
import json
import logging
from datetime import datetime, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from sqlalchemy.exc import SQLAlchemyError
from starlette.concurrency import run_in_threadpool

from app.agents.news import NewsClient, NewsError, NewsMessage
from app.agents.options import OptionsSpecialistMessage, assess_manual_option
from app.agents.orchestrator import ResearchRun, run_research
from app.agents.portfolio import PortfolioActivity, PortfolioDataError, portfolio_activity
from app.agents.regime import RegimeMessage, classify_regime
from app.agents.technical import TechnicalDataError, TechnicalMessage, analyze_candles
from app.api.routes.coindcx import get_account_client, get_coindcx_client, validate_pair
from app.core.auth import AuthenticatedUser, authenticated_user_id, get_current_user
from app.database.research import list_runs
from app.integrations.coindcx import CoinDCXPublicClient
from app.integrations.coindcx_account import CoinDCXAccountClient, load_portfolio
from app.options.analytics import ManualOptionInput, OptionDataError
from app.trading import live

router = APIRouter(
    prefix="/api/v1/agents",
    tags=["Research agents"],
    dependencies=[Depends(get_current_user)],
)
logger = logging.getLogger(__name__)


class ResearchInputs(BaseModel):
    model_config = ConfigDict(extra="forbid")

    include_portfolio: StrictBool = False
    manual_option: ManualOptionInput | None = None
    # Amount (in the quote currency, e.g. USDT) the user wants to put to work.
    budget: float | None = Field(default=None, gt=0, le=1e9, allow_inf_nan=False)
    # Currency the budget is typed in. INR is converted to USDT at the live CoinDCX USDT/INR rate.
    budget_currency: Literal["USDT", "INR"] = "USDT"


def get_news_client(request: Request) -> NewsClient:
    return request.app.state.news


@router.get("/portfolio", response_model=PortfolioActivity)
async def portfolio(
    current_user: Annotated[AuthenticatedUser, Depends(get_current_user)],
) -> PortfolioActivity:
    try:
        return await run_in_threadpool(portfolio_activity, authenticated_user_id(current_user))
    except (SQLAlchemyError, RuntimeError, PortfolioDataError) as error:
        logger.error("Could not retrieve portfolio activity (%s).", type(error).__name__)
        raise HTTPException(status_code=503, detail="Portfolio activity is unavailable.") from error


@router.post("/options/manual", response_model=OptionsSpecialistMessage)
async def options_specialist(data: ManualOptionInput) -> OptionsSpecialistMessage:
    try:
        return assess_manual_option(data, datetime.now(timezone.utc))
    except OptionDataError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


@router.get("/research", response_model=list[ResearchRun])
async def research_history(
    current_user: Annotated[AuthenticatedUser, Depends(get_current_user)],
) -> list[ResearchRun]:
    try:
        return await run_in_threadpool(list_runs, authenticated_user_id(current_user))
    except (SQLAlchemyError, RuntimeError) as error:
        logger.error("Could not retrieve research history (%s).", type(error).__name__)
        raise HTTPException(status_code=503, detail="Research history is unavailable.") from error


async def _prepare(
    pair: str, inputs: ResearchInputs | None, current_user: AuthenticatedUser,
):
    owner = authenticated_user_id(current_user)
    pair = validate_pair(pair)
    if len(pair) > 40:
        raise HTTPException(status_code=422, detail="Instrument identifier is too long.")
    inputs = inputs or ResearchInputs()
    if inputs.manual_option is not None and inputs.manual_option.underlying.upper() != pair[2:].split("_", 1)[0].upper():
        raise HTTPException(status_code=422, detail="Manual option underlying must match the research instrument.")
    activity = None
    if inputs.include_portfolio:
        try:
            activity = await run_in_threadpool(portfolio_activity, owner)
        except (SQLAlchemyError, RuntimeError, PortfolioDataError) as error:
            logger.error("Could not retrieve portfolio activity for research (%s).", type(error).__name__)
            raise HTTPException(status_code=503, detail="Portfolio activity is unavailable.") from error
    return owner, pair, inputs, activity


async def _budget_usdt(inputs: ResearchInputs, market: CoinDCXPublicClient) -> tuple[float | None, float | None]:
    """The budget in USDT (what the USDT futures are priced in) and the INR-per-USDT rate used, if any."""
    if inputs.budget is None or inputs.budget_currency == "USDT":
        return inputs.budget, None
    try:
        rate = await live.usdt_per_inr_rate(market)
    except Exception as error:  # noqa: BLE001 - any market failure means there is no rate to convert with
        raise HTTPException(status_code=503, detail="Could not get the USDT/INR rate to convert your INR amount.") from error
    return round(inputs.budget / rate, 2), rate


@router.post("/research/{pair}", response_model=ResearchRun)
async def research(
    pair: str,
    market: Annotated[CoinDCXPublicClient, Depends(get_coindcx_client)],
    news: Annotated[NewsClient, Depends(get_news_client)],
    account: Annotated[CoinDCXAccountClient, Depends(get_account_client)],
    current_user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    inputs: ResearchInputs | None = None,
) -> ResearchRun:
    _, pair, inputs, activity = await _prepare(pair, inputs, current_user)
    budget, _rate = await _budget_usdt(inputs, market)
    try:
        result = await run_research(
            pair, market, news, activity, inputs.manual_option, budget,
            (lambda: load_portfolio(account, market)) if account.configured else None,
        )
    except OptionDataError as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    if result.status == "failed":
        raise HTTPException(status_code=503, detail=result.errors)
    return result


@router.post("/research-stream/{pair}")
async def research_stream(
    pair: str,
    market: Annotated[CoinDCXPublicClient, Depends(get_coindcx_client)],
    news: Annotated[NewsClient, Depends(get_news_client)],
    account: Annotated[CoinDCXAccountClient, Depends(get_account_client)],
    current_user: Annotated[AuthenticatedUser, Depends(get_current_user)],
    inputs: ResearchInputs | None = None,
) -> StreamingResponse:
    """Run research and stream newline-delimited JSON events (agent status, chat, final result)."""
    _, pair, inputs, activity = await _prepare(pair, inputs, current_user)
    budget, rate = await _budget_usdt(inputs, market)
    queue: asyncio.Queue[dict | None] = asyncio.Queue()
    if rate is not None:
        await queue.put({"type": "fx", "amount": inputs.budget, "currency": "INR", "inr_per_usdt": rate, "budget_usdt": budget})

    async def emit(event: dict) -> None:
        await queue.put(event)

    async def worker() -> None:
        try:
            result = await run_research(
                pair, market, news, activity, inputs.manual_option, budget,
                (lambda: load_portfolio(account, market)) if account.configured else None, emit,
            )
            if result.status == "failed":
                await queue.put({"type": "error", "detail": result.errors})
                return
            await queue.put({"type": "result", "saved": False, "run": result.model_dump(mode="json")})
        except OptionDataError as error:
            await queue.put({"type": "error", "detail": str(error)})
        except Exception:  # noqa: BLE001 - report instead of dropping the stream
            logger.exception("Research stream failed.")
            await queue.put({"type": "error", "detail": "Research failed unexpectedly."})
        finally:
            await queue.put(None)

    task = asyncio.create_task(worker())

    async def events():
        try:
            while (event := await queue.get()) is not None:
                yield json.dumps(event, default=str) + "\n"
        finally:
            if not task.done():
                task.cancel()

    return StreamingResponse(events(), media_type="application/x-ndjson", headers={"Cache-Control": "no-store"})


@router.get("/news/{pair}", response_model=NewsMessage)
async def news_analysis(
    pair: str,
    client: Annotated[NewsClient, Depends(get_news_client)],
) -> NewsMessage:
    try:
        return await client.get_news(validate_pair(pair), datetime.now(timezone.utc))
    except NewsError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


@router.get("/technical/{pair}", response_model=TechnicalMessage)
async def technical_analysis(
    pair: str,
    client: Annotated[CoinDCXPublicClient, Depends(get_coindcx_client)],
    interval: Literal["1m", "15m", "1h", "1d"] = "1h",
) -> TechnicalMessage:
    pair = validate_pair(pair)
    candles = await client.get_spot_candles(pair, interval, 200, None, None)
    try:
        return analyze_candles(pair, interval, candles, datetime.now(timezone.utc))
    except TechnicalDataError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error


@router.get("/regime/{pair}", response_model=RegimeMessage)
async def regime_analysis(
    pair: str,
    client: Annotated[CoinDCXPublicClient, Depends(get_coindcx_client)],
) -> RegimeMessage:
    pair = validate_pair(pair)
    intervals = ("1h", "1d")
    candle_sets = await asyncio.gather(*(
        client.get_spot_candles(pair, interval, 200, None, None) for interval in intervals
    ))
    now = datetime.now(timezone.utc)
    try:
        analyses = [
            analyze_candles(pair, interval, candles, now)
            for interval, candles in zip(intervals, candle_sets)
        ]
        return classify_regime(analyses, now)
    except ValueError as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
