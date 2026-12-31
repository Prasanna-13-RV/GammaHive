import re
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from app.core.auth import AuthenticatedUser, authenticated_user_id, get_current_user
from app.integrations.coindcx_credentials import account_for_user
from app.integrations.coindcx_account import AccountHistory, AccountPortfolio, CoinDCXAccountClient, load_history, load_portfolio
from app.integrations.coindcx import (
    CoinDCXError,
    CoinDCXCandle,
    CoinDCXFuturesCandles,
    CoinDCXFuturesInstrumentResponse,
    CoinDCXMarket,
    CoinDCXOrderBook,
    CoinDCXPublicClient,
    CoinDCXRateLimitError,
    CoinDCXSpotTrade,
    CoinDCXTicker,
    CoinDCXTrade,
)

router = APIRouter(
    prefix="/api/v1/integrations/coindcx",
    tags=["CoinDCX"],
    dependencies=[Depends(get_current_user)],
)

PAIR_PATTERN = re.compile(r"^[A-Za-z0-9]+-[A-Za-z0-9]+_[A-Za-z0-9]+$")
SPOT_INTERVALS = {
    "1m", "15m", "1h", "1d"
}
FUTURES_RESOLUTIONS = {"1", "5", "60", "1D"}
SPOT_ORDER_BOOK_DEPTHS = {1, 5, 10, 20, 50, 100, 200}
FUTURES_ORDER_BOOK_DEPTHS = {10, 20, 50}


def get_coindcx_client(request: Request) -> CoinDCXPublicClient:
    return request.app.state.coindcx


async def get_account_client(request: Request, user: Annotated[AuthenticatedUser, Depends(get_current_user)]) -> CoinDCXAccountClient:
    try:
        return await account_for_user(request.app.state.http_client, authenticated_user_id(user))
    except RuntimeError as error:
        raise HTTPException(status_code=503, detail="CoinDCX credential storage is unavailable.") from error


async def coindcx_error_handler(_: Request, error: CoinDCXError) -> JSONResponse:
    headers = {}
    if isinstance(error, CoinDCXRateLimitError) and error.retry_after:
        if error.retry_after.isdigit():
            headers["Retry-After"] = error.retry_after
    return JSONResponse(
        status_code=error.status_code,
        content={"detail": str(error)},
        headers=headers,
    )


def validate_pair(pair: str) -> str:
    if not PAIR_PATTERN.fullmatch(pair):
        raise HTTPException(status_code=422, detail="Use a CoinDCX pair such as B-BTC_USDT.")
    return pair


@router.get("/capabilities")
def get_capabilities() -> dict:
    return {
        "exchange": "CoinDCX",
        "read_only": True,
        "rest": {
            "spot_markets": True,
            "spot_market_details": True,
            "spot_tickers": True,
            "spot_candles": True,
            "spot_recent_trades": True,
            "spot_order_book": True,
            "futures_instruments": True,
            "futures_instrument_details": True,
            "futures_recent_trades": True,
            "futures_order_book": True,
            "futures_candles": True,
        },
        "streaming": {
            "spot_public_streams_documented": True,
            "spot_current_prices_10s_implemented": True,
            "other_spot_streams_implemented": False,
            "futures_public_streams_documented": True,
            "futures_public_streams_implemented": False,
        },
        "not_available": [
            "Officially documented CoinDCX crypto-options market data has not been verified.",
            "Authenticated account reads are not enabled.",
            "Order placement and other exchange mutations are not implemented.",
        ],
        "sources": [
            "https://docs.coindcx.com/",
            "https://coindcx.com/api/help/Market%20Data%20on%20CoinDCX%20API/Candles",
        ],
    }


@router.get("/connection")
async def test_connection(
    client: Annotated[CoinDCXPublicClient, Depends(get_coindcx_client)],
) -> dict[str, int | str]:
    markets = await client.get_markets()
    return {
        "exchange": "CoinDCX",
        "status": "connected",
        "spot_markets_available": len(markets),
    }


@router.get("/spot/markets", response_model=list[str])
async def get_spot_markets(
    client: Annotated[CoinDCXPublicClient, Depends(get_coindcx_client)],
) -> list[str]:
    return await client.get_markets()


@router.get("/spot/market-details", response_model=list[CoinDCXMarket])
async def get_spot_market_details(
    client: Annotated[CoinDCXPublicClient, Depends(get_coindcx_client)],
) -> list[CoinDCXMarket]:
    return await client.get_market_details()


@router.get("/spot/tickers", response_model=list[CoinDCXTicker])
async def get_spot_tickers(
    client: Annotated[CoinDCXPublicClient, Depends(get_coindcx_client)],
    markets: Annotated[list[str] | None, Query(max_length=10)] = None,
) -> list[CoinDCXTicker]:
    return await client.get_tickers(markets)


@router.get("/spot/{pair}/candles", response_model=list[CoinDCXCandle])
async def get_spot_candles(
    pair: str,
    client: Annotated[CoinDCXPublicClient, Depends(get_coindcx_client)],
    interval: str = "1m",
    limit: int = Query(default=500, ge=1, le=1000),
    start_time: int | None = Query(default=None, alias="startTime", ge=0),
    end_time: int | None = Query(default=None, alias="endTime", ge=0),
) -> list[CoinDCXCandle]:
    pair = validate_pair(pair)
    if interval not in SPOT_INTERVALS:
        raise HTTPException(status_code=422, detail="Unsupported CoinDCX candle interval.")
    if start_time is not None and end_time is not None and end_time < start_time:
        raise HTTPException(status_code=422, detail="endTime must be greater than or equal to startTime.")
    return await client.get_spot_candles(pair, interval, limit, start_time, end_time)


@router.get("/spot/{pair}/trades", response_model=list[CoinDCXTrade])
async def get_spot_trades(
    pair: str,
    client: Annotated[CoinDCXPublicClient, Depends(get_coindcx_client)],
    limit: int = Query(default=100, ge=1, le=500),
) -> list[CoinDCXSpotTrade]:
    return await client.get_spot_trades(validate_pair(pair), limit)


@router.get("/spot/{pair}/order-book", response_model=CoinDCXOrderBook)
async def get_spot_order_book(
    pair: str,
    client: Annotated[CoinDCXPublicClient, Depends(get_coindcx_client)],
    depth: int = 20,
) -> CoinDCXOrderBook:
    if depth not in SPOT_ORDER_BOOK_DEPTHS:
        raise HTTPException(
            status_code=422,
            detail="CoinDCX supports spot order-book depths of 1, 5, 10, 20, 50, 100, or 200.",
        )
    return await client.get_spot_order_book(validate_pair(pair), depth)


@router.get("/futures/{margin_currency}/instruments", response_model=list[str])
async def get_futures_instruments(
    margin_currency: Literal["INR", "USDT"],
    client: Annotated[CoinDCXPublicClient, Depends(get_coindcx_client)],
) -> list[str]:
    return await client.get_futures_instruments(margin_currency)


@router.get(
    "/futures/{margin_currency}/{pair}/instrument",
    response_model=CoinDCXFuturesInstrumentResponse,
)
async def get_futures_instrument(
    margin_currency: Literal["INR", "USDT"],
    pair: str,
    client: Annotated[CoinDCXPublicClient, Depends(get_coindcx_client)],
) -> CoinDCXFuturesInstrumentResponse:
    return await client.get_futures_instrument(validate_pair(pair), margin_currency)


@router.get("/futures/{pair}/trades", response_model=list[CoinDCXTrade])
async def get_futures_trades(
    pair: str,
    client: Annotated[CoinDCXPublicClient, Depends(get_coindcx_client)],
) -> list[CoinDCXTrade]:
    return await client.get_futures_trades(validate_pair(pair))


@router.get("/futures/{pair}/order-book", response_model=CoinDCXOrderBook)
async def get_futures_order_book(
    pair: str,
    client: Annotated[CoinDCXPublicClient, Depends(get_coindcx_client)],
    depth: int = 20,
) -> CoinDCXOrderBook:
    if depth not in FUTURES_ORDER_BOOK_DEPTHS:
        raise HTTPException(status_code=422, detail="CoinDCX supports futures order-book depths of 10, 20, or 50.")
    return await client.get_futures_order_book(validate_pair(pair), depth)


@router.get("/futures/{pair}/candles", response_model=CoinDCXFuturesCandles)
async def get_futures_candles(
    pair: str,
    client: Annotated[CoinDCXPublicClient, Depends(get_coindcx_client)],
    start_time: int = Query(alias="from", ge=0),
    end_time: int = Query(alias="to", ge=0),
    resolution: str = "1",
) -> CoinDCXFuturesCandles:
    pair = validate_pair(pair)
    if end_time < start_time:
        raise HTTPException(status_code=422, detail="to must be greater than or equal to from.")
    if resolution not in FUTURES_RESOLUTIONS:
        raise HTTPException(status_code=422, detail="Unsupported CoinDCX futures candle resolution.")
    return await client.get_futures_candles(pair, start_time, end_time, resolution)


@router.get("/account/portfolio", response_model=AccountPortfolio)
async def account_portfolio(
    account: Annotated[CoinDCXAccountClient, Depends(get_account_client)],
    market: Annotated[CoinDCXPublicClient, Depends(get_coindcx_client)],
) -> AccountPortfolio:
    """Read-only balances from the user's CoinDCX account, valued in USDT."""
    return await load_portfolio(account, market)


@router.get("/account/history", response_model=AccountHistory)
async def account_history(
    account: Annotated[CoinDCXAccountClient, Depends(get_account_client)],
    pair: str | None = None,
    days: int = Query(30, ge=1, le=90),
) -> AccountHistory:
    """Recent spot trades, open futures positions (INR and USDT margin) and, with ?pair=, futures trades."""
    return await load_history(account, validate_pair(pair) if pair else None, days)
