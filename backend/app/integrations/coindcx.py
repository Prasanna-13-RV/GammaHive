import asyncio
import copy
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from decimal import Decimal
from typing import Any, TypeVar

import httpx
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError, model_validator

COINDCX_API_URL = "https://api.coindcx.com"
COINDCX_PUBLIC_URL = "https://public.coindcx.com"
REQUEST_TIMEOUT_SECONDS = 8.0
MAX_CONCURRENT_REQUESTS = 4
MAX_CACHE_ENTRIES = 128

T = TypeVar("T", bound=BaseModel)
V = TypeVar("V")


class CoinDCXError(Exception):
    status_code = 502

    def __init__(self, message: str) -> None:
        super().__init__(message)


class CoinDCXTimeoutError(CoinDCXError):
    status_code = 504


class CoinDCXRateLimitError(CoinDCXError):
    status_code = 503

    def __init__(self, retry_after: str | None) -> None:
        super().__init__("CoinDCX is temporarily rate-limiting public requests.")
        self.retry_after = retry_after


class CoinDCXTicker(BaseModel):
    model_config = ConfigDict(extra="allow")

    market: str
    last_price: Decimal
    change_24_hour: Decimal | None = None
    high: Decimal | None = None
    low: Decimal | None = None
    volume: Decimal | None = None
    bid: Decimal | None = None
    ask: Decimal | None = None
    timestamp: int | None = None


class CoinDCXMarket(BaseModel):
    model_config = ConfigDict(extra="allow")

    pair: str | None = None
    coindcx_name: str | None = None
    base_currency_short_name: str | None = None
    target_currency_short_name: str | None = None
    status: str | None = None

    @model_validator(mode="after")
    def require_market_identifier(self) -> "CoinDCXMarket":
        if not self.pair and not self.coindcx_name:
            raise ValueError("Market response is missing its identifier.")
        return self


class CoinDCXCandle(BaseModel):
    model_config = ConfigDict(extra="allow")

    open: Decimal
    high: Decimal
    low: Decimal
    close: Decimal
    volume: Decimal
    time: int


class CoinDCXTrade(BaseModel):
    model_config = ConfigDict(extra="allow")

    price: Decimal
    quantity: Decimal
    timestamp: int
    is_maker: bool


class CoinDCXSpotTrade(BaseModel):
    model_config = ConfigDict(extra="allow", populate_by_name=True)

    price: Decimal = Field(alias="p")
    quantity: Decimal = Field(alias="q")
    timestamp: int = Field(alias="T")
    is_maker: bool = Field(alias="m")
    market: str | None = Field(default=None, alias="s")


class CoinDCXOrderBook(BaseModel):
    model_config = ConfigDict(extra="allow")

    asks: dict[str, Decimal]
    bids: dict[str, Decimal]
    ts: int | None = None
    timestamp: int | None = None
    vs: int | None = None


class CoinDCXFuturesInstrument(BaseModel):
    model_config = ConfigDict(extra="allow")

    pair: str
    status: str
    kind: str | None = None
    margin_currency_short_name: str | None = None
    quote_currency_short_name: str | None = None
    settle_currency_short_name: str | None = None
    min_quantity: Decimal | None = None
    max_quantity: Decimal | None = None
    quantity_increment: Decimal | None = None
    price_increment: Decimal | None = None
    min_notional: Decimal | None = None
    max_leverage_long: Decimal | None = None
    max_leverage_short: Decimal | None = None
    taker_fee: Decimal | None = None
    maker_fee: Decimal | None = None
    unit_contract_value: Decimal | None = None


class CoinDCXFuturesInstrumentResponse(BaseModel):
    model_config = ConfigDict(extra="allow")

    instrument: CoinDCXFuturesInstrument


class CoinDCXFuturesCandles(BaseModel):
    model_config = ConfigDict(extra="allow")

    s: str
    data: list[CoinDCXCandle]


class CoinDCXPublicClient:
    def __init__(self, http_client: httpx.AsyncClient) -> None:
        self._http_client = http_client
        self._request_semaphore = asyncio.Semaphore(MAX_CONCURRENT_REQUESTS)
        self._cache: OrderedDict[tuple[str, ...], tuple[float, Any]] = OrderedDict()
        self._inflight: dict[tuple[str, ...], asyncio.Task[Any]] = {}

    async def _cached(self, key: tuple[str, ...], ttl: float, load: Callable[[], Awaitable[V]]) -> V:
        cached = self._cache.get(key)
        if cached is not None:
            if time.monotonic() < cached[0]:
                self._cache.move_to_end(key)
                return copy.deepcopy(cached[1])
            del self._cache[key]
        task = self._inflight.get(key)
        if task is not None and task.done():
            del self._inflight[key]
            task = None
        if task is None:
            async def fetch() -> V:
                value = await load()
                if ttl > 0:
                    self._cache[key] = (time.monotonic() + ttl, copy.deepcopy(value))
                    self._cache.move_to_end(key)
                    while len(self._cache) > MAX_CACHE_ENTRIES:
                        self._cache.popitem(last=False)
                return value

            task = asyncio.create_task(fetch())
            self._inflight[key] = task

            def finished(done: asyncio.Task[Any]) -> None:
                if self._inflight.get(key) is done:
                    self._inflight.pop(key)
                if not done.cancelled():
                    done.exception()

            task.add_done_callback(finished)
        return copy.deepcopy(await asyncio.shield(task))

    async def _get_json(
        self,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        public_host: bool = False,
    ) -> Any:
        base_url = COINDCX_PUBLIC_URL if public_host else COINDCX_API_URL
        try:
            async with self._request_semaphore:
                response = await self._http_client.get(f"{base_url}{path}", params=params)
        except httpx.TimeoutException as error:
            raise CoinDCXTimeoutError("CoinDCX did not respond before the request timed out.") from error
        except httpx.RequestError as error:
            raise CoinDCXError("CoinDCX could not be reached.") from error

        if not response.is_success:
            if response.status_code == 429:
                raise CoinDCXRateLimitError(response.headers.get("Retry-After"))
            raise CoinDCXError(f"CoinDCX returned HTTP {response.status_code}.")
        try:
            return response.json()
        except ValueError as error:
            raise CoinDCXError("CoinDCX returned invalid JSON.") from error

    @staticmethod
    def _parse_list(payload: Any, model: type[T], endpoint: str) -> list[T]:
        try:
            return TypeAdapter(list[model]).validate_python(payload)
        except ValidationError as error:
            raise CoinDCXError(f"CoinDCX returned an invalid {endpoint} response.") from error

    async def get_markets(self) -> list[str]:
        async def load() -> list[str]:
            payload = await self._get_json("/exchange/v1/markets")
            if not isinstance(payload, list) or any(not isinstance(item, str) or not item for item in payload):
                raise CoinDCXError("CoinDCX returned an invalid spot market list.")
            return payload
        return await self._cached(("markets",), 300, load)

    async def get_market_details(self) -> list[CoinDCXMarket]:
        async def load() -> list[CoinDCXMarket]:
            payload = await self._get_json("/exchange/v1/markets_details")
            return self._parse_list(payload, CoinDCXMarket, "spot market details")
        return await self._cached(("market_details",), 60, load)

    async def get_tickers(self, markets: list[str] | None = None) -> list[CoinDCXTicker]:
        async def load() -> list[CoinDCXTicker]:
            payload = await self._get_json("/exchange/ticker")
            return self._parse_list(payload, CoinDCXTicker, "spot ticker")
        # Tickers can determine real-order sizing: share concurrent requests, not old prices.
        tickers = await self._cached(("tickers",), 0, load)
        if markets:
            requested = set(markets)
            tickers = [ticker for ticker in tickers if ticker.market in requested]
        return tickers

    async def get_spot_candles(
        self,
        pair: str,
        interval: str,
        limit: int,
        start_time: int | None,
        end_time: int | None,
    ) -> list[CoinDCXCandle]:
        params: dict[str, Any] = {"pair": pair, "interval": interval, "limit": limit}
        if start_time is not None:
            params["startTime"] = start_time
        if end_time is not None:
            params["endTime"] = end_time
        payload = await self._get_json(
            "/market_data/candles/",
            params=params,
            public_host=True,
        )
        return self._parse_list(payload, CoinDCXCandle, "spot candle")

    async def get_spot_trades(self, pair: str, limit: int) -> list[CoinDCXSpotTrade]:
        payload = await self._get_json(
            "/market_data/trade_history",
            params={"pair": pair, "limit": limit},
        )
        return self._parse_list(payload, CoinDCXSpotTrade, "spot trade")

    async def get_spot_order_book(self, pair: str, depth: int) -> CoinDCXOrderBook:
        payload = await self._get_json(
            "/market_data/orderbook",
            params={"pair": pair, "depth": depth},
        )
        return self._parse_object(payload, CoinDCXOrderBook, "spot order book")

    async def get_futures_instruments(self, margin_currency: str) -> list[str]:
        async def load() -> list[str]:
            payload = await self._get_json(
                "/exchange/v1/derivatives/futures/data/active_instruments",
                params={"margin_currency_short_name[]": margin_currency},
            )
            if not isinstance(payload, list) or any(not isinstance(item, str) or not item for item in payload):
                raise CoinDCXError("CoinDCX returned an invalid futures instrument list.")
            return payload
        return await self._cached(("futures_instruments", margin_currency), 30, load)

    async def get_futures_instrument(
        self,
        pair: str,
        margin_currency: str,
    ) -> CoinDCXFuturesInstrumentResponse:
        payload = await self._get_json(
            "/exchange/v1/derivatives/futures/data/instrument",
            params={"pair": pair, "margin_currency_short_name": margin_currency},
        )
        return self._parse_object(payload, CoinDCXFuturesInstrumentResponse, "futures instrument")

    async def get_futures_trades(self, pair: str) -> list[CoinDCXTrade]:
        payload = await self._get_json(
            "/exchange/v1/derivatives/futures/data/trades",
            params={"pair": pair},
        )
        return self._parse_list(payload, CoinDCXTrade, "futures trade")

    async def get_futures_order_book(self, pair: str, depth: int) -> CoinDCXOrderBook:
        payload = await self._get_json(
            f"/market_data/v3/orderbook/{pair}-futures/{depth}",
            public_host=True,
        )
        return self._parse_object(payload, CoinDCXOrderBook, "futures order book")

    async def get_futures_candles(
        self,
        pair: str,
        start_time: int,
        end_time: int,
        resolution: str,
    ) -> CoinDCXFuturesCandles:
        payload = await self._get_json(
            "/market_data/candlesticks",
            params={
                "pair": pair,
                "from": start_time,
                "to": end_time,
                "resolution": resolution,
                "pcode": "f",
            },
            public_host=True,
        )
        return self._parse_object(payload, CoinDCXFuturesCandles, "futures candles")

    async def get_candles(self, pair: str, interval: str, limit: int) -> list[CoinDCXCandle]:
        """Perpetual-futures OHLCV in the same shape as spot candles.

        CoinDCX futures candles come in 5m/1h/1d; 15m is built from 5m. `time` is the bar's open in ms.
        """
        from app.agents.charts import resample  # local import: charts imports this module

        if interval not in ("5m", "15m", "1h", "1d"):
            raise CoinDCXError("Unsupported futures candle interval.")
        resolution, seconds = {"5m": ("5", 300), "15m": ("5", 300), "1h": ("60", 3600), "1d": ("1D", 86400)}[interval]
        bars = limit * (3 if interval == "15m" else 1)
        end = int(time.time())
        data = await self.get_futures_candles(pair, end - seconds * bars, end, resolution)
        if data.s != "ok" or not data.data:
            raise CoinDCXError(f"CoinDCX has no futures candles for {pair}.")
        candles = sorted(data.data, key=lambda c: c.time)
        return resample(candles, 900_000) if interval == "15m" else candles

    async def get_futures_price(self, pair: str) -> Decimal:
        """Latest traded price on the perpetual."""
        trades = await self.get_futures_trades(pair)
        if not trades:
            raise CoinDCXError(f"CoinDCX returned no recent futures trades for {pair}.")
        stamped = [t for t in trades if getattr(t, "timestamp", None) is not None]
        latest = max(stamped, key=lambda t: float(t.timestamp)) if stamped else trades[-1]
        return latest.price

    @staticmethod
    def _parse_object(payload: Any, model: type[T], endpoint: str) -> T:
        try:
            return model.model_validate(payload)
        except ValidationError as error:
            raise CoinDCXError(f"CoinDCX returned an invalid {endpoint} response.") from error
