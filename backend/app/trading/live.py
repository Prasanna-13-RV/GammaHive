"""Real CoinDCX futures orders, only ever through a ticket that a person approves.

Nothing here runs on its own: a ticket is prepared (all numbers computed from live data and the instrument's
own rules), shown to the user, and `place_ticket` is called only from the approval endpoint. Hard caps from
settings apply to every ticket regardless of who proposed it.
"""
import asyncio
import re
from datetime import datetime, timedelta, timezone
from decimal import ROUND_DOWN, Decimal
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field

from app.core.config import Settings
from app.integrations.coindcx import CoinDCXError, CoinDCXPublicClient
from app.integrations.coindcx_account import CoinDCXAccountClient

MAINTENANCE = 0.005
SLIPPAGE_PCT = 0.03  # assumed adverse fill on market orders, each side
AMBIGUOUS = re.compile(r"timed out|could not be reached|HTTP 5\d\d|unreadable")


class TicketError(ValueError):
    pass


class TicketRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    pair: str = Field(pattern=r"^B-[A-Z0-9]{1,15}_USDT$")
    side: Literal["long", "short"]
    margin_currency: Literal["USDT", "INR"] = "USDT"
    margin: float = Field(gt=0, le=1e9, description="Margin to commit, in the margin currency")
    leverage: float = Field(ge=1, le=20)
    order_type: Literal["market", "limit"] = "market"
    margin_type: Literal["isolated", "crossed"] = "isolated"   # crossed: USDT only, and only if the server allows it
    limit_price: float | None = Field(default=None, gt=0)
    stop: float = Field(gt=0, description="Stop-loss trigger price (required)")
    target: float = Field(gt=0, description="Take-profit trigger price (required)")
    note: str = Field(default="", max_length=300)


class Ticket(BaseModel):
    id: UUID
    credential_revision: UUID | None = None
    kind: Literal["open", "exit", "adjust"] = "open"
    margin_type: str = "isolated"
    fx_rate: float | None = None        # INR per USDT used to size an INR-margined order
    old_stop: float | None = None       # adjust tickets: what is set now
    old_target: float | None = None
    pair: str
    side: Literal["long", "short"]
    margin_currency: str
    order_type: str
    limit_price: float | None
    leverage: float
    margin: float
    margin_usdt: float
    quantity: float
    notional_usdt: float
    quote_price: float
    stop: float | None = None
    target: float | None = None
    fee_usdt: float                 # entry + exit, taker, from the instrument's own fee rate
    slippage_usdt: float            # assumed, market orders only
    cost_pct: float                 # round trip, percent of position size
    breakeven_price: float
    liquidation_estimate: float | None = None
    loss_at_stop_usdt: float | None = None      # includes costs
    profit_at_target_usdt: float | None = None  # after costs
    net_reward_risk: float | None = None
    risk_pct_of_balance: float | None = None
    balance_usdt: float | None = None
    position_id: str | None = None
    warnings: list[str] = []
    note: str = ""
    source: str = "manual"
    created_at: datetime
    expires_at: datetime


def _floor(value: float, step: Decimal | None) -> float:
    if not step or step <= 0:
        return value
    return float((Decimal(str(value)) / step).to_integral_value(rounding=ROUND_DOWN) * step)


async def usdt_per_inr_rate(market: CoinDCXPublicClient) -> float:
    for t in await market.get_tickers(["USDTINR"]):
        if t.market == "USDTINR" and t.last_price > 0:
            return float(t.last_price)
    raise TicketError("Could not get the USDT/INR rate needed to size an INR-margined order.")


async def prepare_open(req: TicketRequest, market: CoinDCXPublicClient, cfg: Settings, balance: float | None,
                       source: str = "manual", now: datetime | None = None) -> Ticket:
    now = now or datetime.now(timezone.utc)
    try:
        inst = (await market.get_futures_instrument(req.pair, req.margin_currency)).instrument
        price = float(await market.get_futures_price(req.pair))
        inr_rate = await usdt_per_inr_rate(market) if req.margin_currency == "INR" else 1.0
    except CoinDCXError as error:
        raise TicketError(f"Live data is unavailable: {error}") from error
    if inst.status != "active":
        raise TicketError(f"{req.pair} is not tradable right now (status: {inst.status}).")
    long = req.side == "long"
    sign = 1 if long else -1
    if req.margin_type == "crossed":
        if req.margin_currency != "USDT":
            raise TicketError("CoinDCX only supports cross margin on USDT-margined futures.")
        if not cfg.live_allow_cross_margin:
            raise TicketError("Cross margin is disabled by the server administrator. It can put your whole futures wallet at risk.")
    margin_usdt = req.margin if req.margin_currency == "USDT" else req.margin / inr_rate
    if margin_usdt > cfg.live_max_margin_usdt:
        raise TicketError(f"Margin {margin_usdt:,.2f} USDT is above your effective safety cap of {cfg.live_max_margin_usdt:g} USDT. Review your limits in Settings.")
    exchange_max = inst.max_leverage_long if long else inst.max_leverage_short
    max_lev = min(cfg.live_max_leverage, float(exchange_max) if exchange_max else cfg.live_max_leverage)
    if req.leverage > max_lev:
        raise TicketError(f"Leverage {req.leverage:g}x is above the allowed {max_lev:g}x (your cap or the exchange's limit).")
    if balance is not None and margin_usdt > balance + 1e-9:
        raise TicketError(f"Your free {req.margin_currency} futures balance is {balance:,.2f}, less than the margin requested.")
    entry = req.limit_price if req.order_type == "limit" and req.limit_price else price
    if req.order_type == "limit" and not req.limit_price:
        raise TicketError("A limit order needs a limit price.")
    if not sign * (entry - req.stop) > 0:
        raise TicketError("The stop-loss must be on the losing side of the entry price.")
    if not sign * (req.target - entry) > 0:
        raise TicketError("The take-profit must be on the winning side of the entry price.")
    qty = _floor(margin_usdt * req.leverage / entry, inst.quantity_increment)
    notional = qty * entry
    if qty <= 0 or (inst.min_quantity and Decimal(str(qty)) < inst.min_quantity):
        raise TicketError(f"That size is below the minimum order quantity ({inst.min_quantity}). Add margin or leverage.")
    if inst.min_notional and notional < float(inst.min_notional):
        raise TicketError(f"The position ({notional:,.2f} USDT) is below the minimum order value of {float(inst.min_notional):g} USDT.")

    taker = float(inst.taker_fee) if inst.taker_fee is not None else 0.059
    maker = float(inst.maker_fee) if inst.maker_fee is not None else taker
    entry_fee = notional * (maker if req.order_type == "limit" else taker) / 100
    exit_fee = notional * taker / 100
    slip = notional * SLIPPAGE_PCT / 100 * (2 if req.order_type == "market" else 1)
    fees, cost = entry_fee + exit_fee, entry_fee + exit_fee + slip
    cost_pct = cost / notional * 100
    crossed = req.margin_type == "crossed"
    liq = None if crossed else (entry * (1 - 1 / req.leverage + MAINTENANCE) if long else entry * (1 + 1 / req.leverage - MAINTENANCE))
    loss = qty * abs(entry - req.stop) + cost
    profit = qty * abs(req.target - entry) - cost
    warnings: list[str] = []
    if req.leverage >= 3:
        warnings.append(f"{req.leverage:g}x leverage magnifies losses: a {100 / req.leverage:.0f}% move against you wipes out the margin.")
    stop_pct = abs(entry - req.stop) / entry * 100
    if stop_pct < 0.4:
        warnings.append(f"The stop is only {stop_pct:.2f}% away; normal price noise can trigger it.")
    if profit <= 0:
        raise TicketError("After fees and slippage the take-profit would not make money. Move the target further away.")
    if profit < 2 * cost:
        warnings.append("The profit at the target is less than twice the trading costs; most of a win would go to fees.")
    fx = inr_rate if req.margin_currency == "INR" else None
    if fx:
        move = req.margin * 0.01
        warnings.append(f"INR-margined at {fx:,.2f} INR per USDT. The contract is priced in USDT, so your {req.margin:,.0f} INR margin is converted. "
                        f"Each 1% move in USDT/INR changes that margin's value by about {move:,.0f} INR, on top of the trade's own profit or loss. "
                        "Fees and margin figures on the exchange for INR futures are quoted in USDT.")
    if crossed:
        warnings.append("CROSS MARGIN: your entire USDT futures wallet backs this position. If the trade goes badly you can lose more than the margin "
                        "shown here, up to the whole wallet. No fixed liquidation price can be shown.")
    if req.order_type == "limit":
        warnings.append("A limit order may never fill, and protective stop/take-profit can only be attached after it fills.")
    if (entry > price and not long and req.order_type == "limit") or (entry < price and long and req.order_type == "limit"):
        warnings.append("This limit price is better than the market, so it waits for the price to come to you.")
    return Ticket(
        id=uuid4(), pair=req.pair, side=req.side, margin_currency=req.margin_currency, order_type=req.order_type,
        limit_price=req.limit_price, leverage=req.leverage, margin=req.margin, margin_usdt=margin_usdt, quantity=qty,
        notional_usdt=notional, quote_price=price, stop=req.stop, target=req.target, fee_usdt=fees, slippage_usdt=slip,
        cost_pct=cost_pct, breakeven_price=entry * (1 + sign * cost_pct / 100), liquidation_estimate=liq, margin_type=req.margin_type, fx_rate=fx,
        loss_at_stop_usdt=loss, profit_at_target_usdt=profit, net_reward_risk=profit / loss,
        risk_pct_of_balance=(loss / balance * 100) if balance else None, balance_usdt=balance, warnings=warnings,
        note=req.note, source=source, created_at=now, expires_at=now + timedelta(minutes=cfg.live_ticket_ttl_minutes),
    )


def prepare_exit(position: dict, price: float, cfg: Settings, now: datetime | None = None) -> Ticket:
    now = now or datetime.now(timezone.utc)
    size = float(position["size"])
    long = size > 0
    qty = abs(size)
    pnl = (price - float(position["avg_price"])) * size
    return Ticket(
        id=uuid4(), kind="exit", pair=position["pair"], side="long" if long else "short",
        margin_currency=position["margin_currency"], order_type="market", limit_price=None,
        leverage=float(position.get("leverage") or 1), margin=float(position.get("locked_margin") or 0),
        margin_usdt=float(position.get("locked_margin") or 0), quantity=qty, notional_usdt=qty * price, quote_price=price,
        fee_usdt=qty * price * 0.059 / 100, slippage_usdt=qty * price * SLIPPAGE_PCT / 100, cost_pct=0.059 + SLIPPAGE_PCT,
        breakeven_price=float(position["avg_price"]), profit_at_target_usdt=pnl, position_id=position["id"],
        warnings=["This closes the whole position at the market price. Pending stop-loss and take-profit orders on it are cancelled by the exchange."],
        created_at=now, expires_at=now + timedelta(minutes=cfg.live_ticket_ttl_minutes),
    )


def prepare_adjust(position: dict, new_stop: float, new_target: float | None, price: float, cfg: Settings,
                   now: datetime | None = None, source: str = "manual", note: str = "") -> Ticket:
    """Move the stop-loss (and optionally the take-profit) of an open position. Never allowed to loosen the stop."""
    now = now or datetime.now(timezone.utc)
    size = float(position["size"])
    long = size > 0
    old_stop = float(position["stop_loss_trigger"]) if position.get("stop_loss_trigger") else None
    old_target = float(position["take_profit_trigger"]) if position.get("take_profit_trigger") else None
    target = new_target if new_target else old_target
    if target is None:
        raise TicketError("CoinDCX sets the stop-loss and take-profit together, so give a take-profit price as well.")
    if long and not new_stop < price or (not long and not new_stop > price):
        raise TicketError("The stop must be on the losing side of the current price, otherwise it would trigger immediately.")
    if long and not target > price or (not long and not target < price):
        raise TicketError("The take-profit must be on the winning side of the current price.")
    if old_stop is not None and ((long and new_stop < old_stop) or (not long and new_stop > old_stop)):
        raise TicketError("That would move the stop further away from the price. The app only tightens stops, never loosens them.")
    avg = float(position["avg_price"])
    locked = (new_stop - avg) * size
    return Ticket(
        id=uuid4(), kind="adjust", pair=position["pair"], side="long" if long else "short", margin_currency=position["margin_currency"],
        order_type="market", limit_price=None, leverage=float(position.get("leverage") or 1), margin=float(position.get("locked_margin") or 0),
        margin_usdt=float(position.get("locked_margin") or 0), quantity=abs(size), notional_usdt=abs(size) * price, quote_price=price,
        stop=new_stop, target=target, old_stop=old_stop, old_target=old_target, fee_usdt=0.0, slippage_usdt=0.0, cost_pct=0.0,
        breakeven_price=avg, loss_at_stop_usdt=-locked if locked < 0 else None, profit_at_target_usdt=(target - avg) * size,
        position_id=str(position["id"]), source=source, note=note,
        warnings=[("If the stop triggers it locks in about %s USDT of profit before fees." % f"{locked:,.2f}") if locked > 0 else
                  "The stop is still on the losing side of your entry, so it limits the loss but does not lock in profit.",
                  "CoinDCX replaces the position's stop-loss and take-profit with these values. If the exchange refuses, nothing changes."],
        created_at=now, expires_at=now + timedelta(minutes=cfg.live_ticket_ttl_minutes))


class PlaceResult(BaseModel):
    state: Literal["filled_protected", "filled_unprotected", "limit_placed", "exited", "adjusted", "failed", "unknown"]
    steps: list[str] = []
    order_id: str | None = None
    position_id: str | None = None
    error: str | None = None


async def _positions(account: CoinDCXAccountClient, margin: str) -> list[dict]:
    rows = await account._signed("POST", "/exchange/v1/derivatives/futures/positions",
                                 {"page": "1", "size": "50", "margin_currency_short_name": [margin]})
    return [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []


async def fetch_positions(account: CoinDCXAccountClient) -> list[dict]:
    """Open futures positions (INR and USDT margin), normalised. For INR futures the exchange quotes margin values in USDT."""
    out = []
    for margin in ("USDT", "INR"):
        for r in await _positions(account, margin):
            size = float(r.get("active_pos") or 0)
            if size == 0:
                continue
            f = lambda k: float(r[k]) if r.get(k) not in (None, "", 0, 0.0) else None  # noqa: E731
            out.append({"id": str(r.get("id")), "pair": r.get("pair"), "margin_currency": margin, "size": size,
                        "avg_price": float(r.get("avg_price") or 0), "liquidation_price": f("liquidation_price"),
                        "locked_margin": f("locked_margin"), "leverage": f("leverage"),
                        "stop_loss_trigger": f("stop_loss_trigger"), "take_profit_trigger": f("take_profit_trigger"),
                        "margin_type": r.get("position_margin_type") or r.get("margin_type")})
    return out


async def attach_protection(ticket: Ticket, account: CoinDCXAccountClient) -> tuple[str | None, str]:
    """Set the stop-loss and take-profit on the (now existing) position. Returns (position id, message)."""
    for r in await _positions(account, ticket.margin_currency):
        if r.get("pair") == ticket.pair and float(r.get("active_pos") or 0) != 0:
            sign = 1 if ticket.side == "long" else -1
            if float(r["active_pos"]) * sign <= 0:
                continue
            await account._signed("POST", "/exchange/v1/derivatives/futures/positions/create_tpsl", {
                "id": r["id"],
                "take_profit": {"stop_price": str(ticket.target), "order_type": "take_profit_market"},
                "stop_loss": {"stop_price": str(ticket.stop), "order_type": "stop_market"},
            })
            return str(r["id"]), "Stop-loss and take-profit are set on the exchange."
    return None, "The position is not open yet."


async def place_ticket(ticket: Ticket, account: CoinDCXAccountClient, market: CoinDCXPublicClient, cfg: Settings,
                       now: datetime | None = None) -> PlaceResult:
    """Send the approved ticket to CoinDCX. Raises TicketError for refusals; returns what happened otherwise."""
    now = now or datetime.now(timezone.utc)
    if not cfg.live_trading_enabled:
        raise TicketError("Live trading is switched off by the server administrator.")
    if not account.configured:
        raise TicketError("Add your CoinDCX API key and secret in Settings first.")
    if now > ticket.expires_at:
        raise TicketError("This ticket expired. Create a fresh one so you review current prices.")
    if ticket.kind == "open" and (ticket.margin_usdt > cfg.live_max_margin_usdt + 1e-9 or ticket.leverage > cfg.live_max_leverage + 1e-9):
        raise TicketError("This ticket is above the safety caps configured on the server.")
    steps: list[str] = []
    if ticket.kind == "adjust":
        try:
            await account._signed("POST", "/exchange/v1/derivatives/futures/positions/create_tpsl", {
                "id": ticket.position_id,
                "take_profit": {"stop_price": str(ticket.target), "order_type": "take_profit_market"},
                "stop_loss": {"stop_price": str(ticket.stop), "order_type": "stop_market"}})
        except CoinDCXError as error:
            if AMBIGUOUS.search(str(error)):
                return PlaceResult(state="unknown", error=f"The request did not finish, so the new stop may or may not be set. Check CoinDCX. ({error})")
            return PlaceResult(state="failed", error=f"CoinDCX refused the change; your existing stop and target are unchanged: {error}")
        return PlaceResult(state="adjusted", steps=[f"Stop-loss moved to {ticket.stop}, take-profit {ticket.target}."], position_id=ticket.position_id)
    if ticket.kind == "exit":
        try:
            await account._signed("POST", "/exchange/v1/derivatives/futures/positions/exit", {"id": ticket.position_id})
        except CoinDCXError as error:
            if AMBIGUOUS.search(str(error)):
                return PlaceResult(state="unknown", error=f"The exit request did not finish, so the position may or may not be closed. Check CoinDCX. ({error})")
            return PlaceResult(state="failed", error=f"CoinDCX refused the exit: {error}")
        return PlaceResult(state="exited", steps=["Exit order sent for the whole position."], position_id=ticket.position_id)
    try:
        price = float(await market.get_futures_price(ticket.pair))
        if ticket.order_type == "market":
            drift = abs(price - ticket.quote_price) / ticket.quote_price * 100
            if drift > cfg.live_max_price_drift_pct:
                raise TicketError(f"The price moved {drift:.2f}% since you reviewed this ticket (limit {cfg.live_max_price_drift_pct:g}%). Create a new one.")
        await account._signed("POST", "/exchange/v1/derivatives/futures/positions/update_leverage", {
            "leverage": str(int(ticket.leverage) if ticket.leverage == int(ticket.leverage) else ticket.leverage),
            "pair": ticket.pair, "margin_currency_short_name": ticket.margin_currency})
        steps.append(f"Leverage set to {ticket.leverage:g}x.")
    except CoinDCXError as error:
        return PlaceResult(state="failed", steps=steps, error=f"Nothing was ordered: {error}")
    try:
        body = await account._signed("POST", "/exchange/v1/derivatives/futures/orders/create", {"order": {
            "side": "buy" if ticket.side == "long" else "sell", "pair": ticket.pair, "order_type": ticket.order_type,
            "price": ticket.limit_price if ticket.order_type == "limit" else None, "total_quantity": ticket.quantity,
            "leverage": ticket.leverage, "notification": "email_notification",
            "time_in_force": "good_till_cancel" if ticket.order_type == "limit" else None, "hidden": False, "post_only": False,
            "margin_currency_short_name": ticket.margin_currency, "position_margin_type": ticket.margin_type}})
    except CoinDCXError as error:
        # A timeout, dropped connection or server error means we cannot tell whether the order was accepted.
        if AMBIGUOUS.search(str(error)):
            return PlaceResult(state="unknown", steps=steps, error="The request to CoinDCX did not finish, so the order may or may not "
                               f"have been placed. Check your CoinDCX positions and orders before doing anything else. ({error})")
        return PlaceResult(state="failed", steps=steps, error=f"CoinDCX refused the order, nothing was placed: {error}")
    first = (body[0] if isinstance(body, list) and body else (body.get("orders", [body])[0] if isinstance(body, dict) else {})) or {}
    order_id = str(first.get("id")) if isinstance(first, dict) and first.get("id") else None
    steps.append(f"Order sent to CoinDCX ({ticket.order_type}, {ticket.quantity:g} {ticket.pair[2:].split('_')[0]}).")
    if ticket.order_type == "limit":
        return PlaceResult(state="limit_placed", steps=steps + ["Waiting for the price to reach your limit. After it fills, press 'Set stop-loss and take-profit'."], order_id=order_id)
    for _ in range(6):  # a market order normally fills within a second or two
        await asyncio.sleep(1.0)
        try:
            position_id, message = await attach_protection(ticket, account)
        except CoinDCXError as error:
            return PlaceResult(state="filled_unprotected", order_id=order_id, steps=steps, error=f"The order was sent but the stop-loss could not be set: {error}")
        if position_id:
            return PlaceResult(state="filled_protected", order_id=order_id, position_id=position_id, steps=steps + [message])
    return PlaceResult(state="filled_unprotected", order_id=order_id, steps=steps,
                       error="The order was sent but no open position was found to protect. Check CoinDCX now.")
