"""Read-only, signed CoinDCX account access (balances only).

Credentials stay on the backend. No order, withdrawal or transfer endpoint is
implemented here, and the key itself should be created with read-only rights.
"""
import hashlib
import hmac
import json
import math
import time
from decimal import Decimal, InvalidOperation
from typing import Any
from uuid import UUID

import httpx
from pydantic import BaseModel

from app.integrations.coindcx import COINDCX_API_URL, CoinDCXError, CoinDCXPublicClient

STABLE_QUOTES = ("USDT", "USDC", "BUSD")


class AccountNotConfigured(Exception):
    pass


class Holding(BaseModel):
    currency: str
    wallet: str  # "spot" | "futures"
    available: Decimal
    locked: Decimal
    total: Decimal
    price_usdt: Decimal | None = None
    value_usdt: Decimal | None = None


class FuturesPosition(BaseModel):
    pair: str
    margin_currency: str
    size: float
    avg_price: float
    liquidation_price: float | None = None
    locked_margin: float | None = None
    leverage: float | None = None


class AccountTrade(BaseModel):
    venue: str  # spot | futures
    pair: str
    side: str | None = None
    price: float
    quantity: float
    fee: float | None = None
    time: int | None = None  # epoch ms


class AccountHistory(BaseModel):
    status: str
    message: str | None = None
    spot_trades: list[AccountTrade] = []
    futures_trades: list[AccountTrade] = []
    futures_positions: list[FuturesPosition] = []
    errors: dict[str, str] = {}


class AccountPortfolio(BaseModel):
    status: str  # connected | not_configured | error
    message: str | None = None
    holdings: list[Holding] = []
    total_value_usdt: Decimal | None = None
    unpriced_currencies: list[str] = []
    futures_error: str | None = None
    fetched_at: str | None = None


def sign(secret: str, body: str) -> str:
    return hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest()


def _decimal(value: Any) -> Decimal:
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError):
        return Decimal(0)


class CoinDCXAccountClient:
    def __init__(self, http: httpx.AsyncClient, api_key: str | None, api_secret: str | None,
                 credential_revision: UUID | None = None) -> None:
        self._http = http
        self._key = api_key
        self._secret = api_secret
        self.credential_revision = credential_revision

    @property
    def configured(self) -> bool:
        return bool(self._key and self._secret)

    async def _signed(self, method: str, path: str, extra: dict | None = None) -> Any:
        if not self.configured:
            raise AccountNotConfigured
        body = json.dumps({**(extra or {}), "timestamp": int(time.time() * 1000)}, separators=(",", ":"))
        headers = {
            "Content-Type": "application/json",
            "X-AUTH-APIKEY": self._key or "",
            "X-AUTH-SIGNATURE": sign(self._secret or "", body),
        }
        try:
            response = await self._http.request(
                method, COINDCX_API_URL + path, content=body, headers=headers, follow_redirects=False,
            )
        except httpx.TimeoutException as error:
            raise CoinDCXError("CoinDCX account request timed out.") from error
        except httpx.HTTPError as error:
            raise CoinDCXError("CoinDCX could not be reached.") from error
        if response.status_code in (401, 403):
            raise CoinDCXError(
                "CoinDCX rejected the API key. Check the key/secret, that it has read permission, "
                "and that this machine's IP is whitelisted on the key."
            )
        if response.status_code == 429:
            raise CoinDCXError("CoinDCX is rate-limiting account requests; try again shortly.")
        if response.status_code != 200:
            detail = ""
            try:
                body = response.json()
                detail = str(body.get("message") or body.get("error") or "")[:200] if isinstance(body, dict) else ""
            except ValueError:
                pass
            raise CoinDCXError(f"CoinDCX rejected the request (HTTP {response.status_code})" + (f": {detail}" if detail else "."))
        try:
            return response.json()
        except ValueError as error:
            raise CoinDCXError("CoinDCX returned an unreadable account response.") from error

    async def spot_balances(self) -> list[Holding]:
        payload = await self._signed("POST", "/exchange/v1/users/balances")
        if not isinstance(payload, list):
            raise CoinDCXError("CoinDCX returned an unexpected balances response.")
        holdings = []
        for row in payload:
            if not isinstance(row, dict) or not isinstance(row.get("currency"), str):
                continue
            available, locked = _decimal(row.get("balance")), _decimal(row.get("locked_balance"))
            if available + locked > 0:
                holdings.append(Holding(
                    currency=row["currency"].upper(), wallet="spot",
                    available=available, locked=locked, total=available + locked,
                ))
        return holdings

    async def futures_wallets(self) -> list[Holding]:
        payload = await self._signed("GET", "/exchange/v1/derivatives/futures/wallets")
        if not isinstance(payload, list):
            raise CoinDCXError("CoinDCX returned an unexpected futures wallet response.")
        holdings = []
        for row in payload:
            if not isinstance(row, dict):
                continue
            name = row.get("currency_short_name") or row.get("currency")
            if not isinstance(name, str):
                continue
            available, locked = _decimal(row.get("balance")), _decimal(row.get("locked_balance"))
            if available + locked > 0:
                holdings.append(Holding(
                    currency=name.upper(), wallet="futures",
                    available=available, locked=locked, total=available + locked,
                ))
        return holdings


def _f(value: Any) -> float | None:
    try:
        number = float(value)
        return number if math.isfinite(number) else None
    except (TypeError, ValueError):
        return None


async def load_history(account: CoinDCXAccountClient, pair: str | None, days: int) -> AccountHistory:
    """Spot trades, futures trades and open futures positions (INR and USDT margin kept separate)."""
    if not account.configured:
        return AccountHistory(status="not_configured",
                              message="Add your CoinDCX credentials in Settings.")
    out = AccountHistory(status="connected")
    try:
        rows = await account._signed("POST", "/exchange/v1/orders/trade_history", {"limit": 50, "sort": "desc"})
        for r in rows if isinstance(rows, list) else []:
            price, qty = _f(r.get("price")), _f(r.get("quantity"))
            if isinstance(r, dict) and price is not None and qty is not None:
                out.spot_trades.append(AccountTrade(
                    venue="spot", pair=str(r.get("symbol", "")), side=r.get("side"), price=price, quantity=qty,
                    fee=_f(r.get("fee_amount")), time=int(r["timestamp"]) if str(r.get("timestamp", "")).isdigit() else None))
    except CoinDCXError as error:
        out.errors["spot_trades"] = str(error)
    for margin in ("INR", "USDT"):
        try:
            rows = await account._signed("POST", "/exchange/v1/derivatives/futures/positions",
                                         {"page": "1", "size": "50", "margin_currency_short_name": [margin]})
            for r in rows if isinstance(rows, list) else []:
                size = _f(r.get("active_pos")) if isinstance(r, dict) else None
                if size:
                    out.futures_positions.append(FuturesPosition(
                        pair=str(r.get("pair", "")), margin_currency=margin, size=size,
                        avg_price=_f(r.get("avg_price")) or 0.0, liquidation_price=_f(r.get("liquidation_price")),
                        locked_margin=_f(r.get("locked_margin")), leverage=_f(r.get("leverage"))))
        except CoinDCXError as error:
            out.errors[f"futures_positions_{margin}"] = str(error)
    if pair:
        from datetime import datetime, timedelta, timezone
        end = datetime.now(timezone.utc)
        try:
            rows = await account._signed("POST", "/exchange/v1/derivatives/futures/trades", {
                "pair": pair, "from_date": (end - timedelta(days=min(max(days, 1), 90))).strftime("%Y-%m-%d"),
                "to_date": end.strftime("%Y-%m-%d"), "page": "1", "size": "50"})
            for r in rows if isinstance(rows, list) else []:
                price, qty = _f(r.get("price")), _f(r.get("quantity"))
                if isinstance(r, dict) and price is not None and qty is not None:
                    out.futures_trades.append(AccountTrade(
                        venue="futures", pair=pair, side=r.get("side"), price=price, quantity=qty,
                        fee=_f(r.get("fee_amount")), time=int(r["timestamp"]) if str(r.get("timestamp", "")).isdigit() else None))
        except CoinDCXError as error:
            out.errors["futures_trades"] = str(error)
    return out


async def load_portfolio(account: CoinDCXAccountClient, market: CoinDCXPublicClient) -> AccountPortfolio:
    from datetime import datetime, timezone

    if not account.configured:
        return AccountPortfolio(
            status="not_configured",
            message="Add your read-only CoinDCX credentials in Settings.",
        )
    futures_error = None
    try:
        holdings = await account.spot_balances()
    except CoinDCXError as error:
        return AccountPortfolio(status="error", message=str(error))
    try:
        holdings += await account.futures_wallets()
    except CoinDCXError as error:
        futures_error = str(error)

    prices: dict[str, Decimal] = {}
    try:
        for ticker in await market.get_tickers():
            prices[ticker.market.upper()] = ticker.last_price
    except CoinDCXError:
        pass
    inr_per_usdt = prices.get("USDTINR")
    unpriced: list[str] = []
    total = Decimal(0)
    for holding in holdings:
        cur = holding.currency
        price: Decimal | None = None
        if cur in STABLE_QUOTES:
            price = Decimal(1)
        elif cur == "INR" and inr_per_usdt:
            price = Decimal(1) / inr_per_usdt
        else:
            price = prices.get(f"{cur}USDT")
            if price is None and inr_per_usdt and prices.get(f"{cur}INR"):
                price = prices[f"{cur}INR"] / inr_per_usdt
        if price is None:
            if cur not in unpriced:
                unpriced.append(cur)
            continue
        holding.price_usdt = price
        holding.value_usdt = (holding.total * price).quantize(Decimal("0.01"))
        total += holding.value_usdt
    holdings.sort(key=lambda h: h.value_usdt or Decimal(-1), reverse=True)
    return AccountPortfolio(
        status="connected", holdings=holdings, total_value_usdt=total.quantize(Decimal("0.01")),
        unpriced_currencies=unpriced, futures_error=futures_error,
        fetched_at=datetime.now(timezone.utc).isoformat(),
    )
