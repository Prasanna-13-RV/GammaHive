"""Paper-trading engine: realistic fills and costs, nothing is ever sent to an exchange.

Costs modelled: taker fee on entry and exit, slippage against you on market fills
(entry, exit, stop-outs), funding on futures, leverage with liquidation. Limit-style
exits (targets) fill at the target price. Fee levels are assumptions; check your tier.
"""
from datetime import datetime, timezone
from typing import Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, Field

MAINTENANCE = 0.005
BAR_MS = 900_000  # 15-minute bars are used to replay price action


class PaperError(ValueError):
    pass


class PaperSettings(BaseModel):
    spot_fee_pct: float = 0.10       # assumed spot taker fee
    futures_fee_pct: float = 0.059   # CoinDCX futures taker fee (public instrument endpoint)
    slippage_pct: float = 0.03       # adverse fill on market orders / stop-outs
    funding_pct_8h: float = 0.01     # assumed average funding paid per 8 hours (charged both ways, conservative)


class PaperPosition(BaseModel):
    id: UUID
    pair: str
    venue: Literal["spot", "futures"]
    side: Literal["long", "short"]
    margin: float
    leverage: float
    qty: float
    entry_price: float
    entry_fee: float
    stop: float | None = None
    target: float | None = None
    liquidation: float | None = None
    opened_at: datetime
    last_checked_ms: int
    source: str = "manual"
    strategy: str = ""
    note: str = ""
    trail_pct: float | None = None      # trailing stop distance in percent; the stop only ever moves in your favour
    best_price: float | None = None     # best price seen since entry (drives the trailing stop)


class PaperTrade(BaseModel):
    id: UUID
    pair: str
    venue: str
    side: str
    leverage: float
    qty: float
    entry_price: float
    exit_price: float
    margin: float
    opened_at: datetime
    closed_at: datetime
    reason: Literal["target", "stop", "liquidation", "manual"]
    gross_pnl: float
    fees: float
    funding: float
    net_pnl: float
    return_pct: float  # net P&L as a percent of margin
    source: str = "manual"
    strategy: str = ""
    note: str = ""


class PaperAccount(BaseModel):
    starting_cash: float = 1000.0
    cash: float = 1000.0
    settings: PaperSettings = Field(default_factory=PaperSettings)
    positions: list[PaperPosition] = []
    trades: list[PaperTrade] = []


def round_trip_cost_pct(settings: PaperSettings, venue: str = "futures", hold_hours: float = 12) -> float:
    """All-in cost of entering and leaving one trade, as a percent of position size (fees, slippage, funding)."""
    fee = settings.spot_fee_pct if venue == "spot" else settings.futures_fee_pct
    funding = settings.funding_pct_8h * hold_hours / 8 if venue == "futures" else 0.0
    return 2 * fee + 2 * settings.slippage_pct + funding


def new_account(cash: float = 1000.0) -> PaperAccount:
    if not 10 <= cash <= 1e9:
        raise PaperError("Starting balance must be between 10 and 1,000,000,000 USDT.")
    return PaperAccount(starting_cash=cash, cash=cash)


def _fee_pct(acct: PaperAccount, venue: str) -> float:
    return acct.settings.spot_fee_pct if venue == "spot" else acct.settings.futures_fee_pct


def open_position(
    acct: PaperAccount, *, pair: str, venue: str, side: str, margin: float, leverage: float, price: float,
    stop: float | None, target: float | None, now: datetime, source: str = "manual",
    strategy: str = "", note: str = "", trail_pct: float | None = None,
) -> PaperPosition:
    if venue not in ("spot", "futures") or side not in ("long", "short"):
        raise PaperError("Unknown venue or side.")
    if venue == "spot" and (side != "long" or leverage != 1):
        raise PaperError("Spot can only be bought (long, 1x). Use futures to short.")
    if not 1 <= leverage <= 10:
        raise PaperError("Leverage must be between 1x and 10x.")
    if price <= 0 or margin <= 0:
        raise PaperError("Price and margin must be positive.")
    slip = acct.settings.slippage_pct / 100
    fill = price * (1 + slip) if side == "long" else price * (1 - slip)
    notional = margin * leverage
    if notional < 6:
        raise PaperError("Position is below the 6 USDT minimum order size.")
    entry_fee = notional * _fee_pct(acct, venue) / 100
    if margin + entry_fee > acct.cash + 1e-9:
        raise PaperError(f"Not enough paper cash: need {margin + entry_fee:,.2f}, have {acct.cash:,.2f}.")
    liq = None
    if venue == "futures":
        liq = fill * (1 - 1 / leverage + MAINTENANCE) if side == "long" else fill * (1 + 1 / leverage - MAINTENANCE)
    sign = 1 if side == "long" else -1
    if stop is not None and not (sign * (fill - stop) > 0):
        raise PaperError("Stop-loss must be on the losing side of the entry price.")
    if target is not None and not (sign * (target - fill) > 0):
        raise PaperError("Target must be on the winning side of the entry price.")
    if stop is not None and liq is not None and not (sign * (stop - liq) > 0):
        raise PaperError(f"Stop-loss is beyond the liquidation price ({liq:,.2f}); lower the leverage.")
    acct.cash -= margin + entry_fee
    pos = PaperPosition(
        id=uuid4(), pair=pair, venue=venue, side=side, margin=margin, leverage=leverage, qty=notional / fill,
        entry_price=fill, entry_fee=entry_fee, stop=stop, target=target, liquidation=liq, opened_at=now,
        last_checked_ms=int(now.timestamp() * 1000), source=source,
        strategy=strategy[:80], note=note[:400],
        trail_pct=trail_pct if trail_pct and 0.3 <= trail_pct <= 15 else None, best_price=fill,
    )
    acct.positions.append(pos)
    return pos


def _funding(acct: PaperAccount, pos: PaperPosition, price: float, now: datetime) -> float:
    if pos.venue != "futures":
        return 0.0
    hours = max((now - pos.opened_at).total_seconds() / 3600, 0)
    return pos.qty * price * (acct.settings.funding_pct_8h / 100) * hours / 8


def close_position(acct: PaperAccount, pos: PaperPosition, price: float, reason: str, now: datetime) -> PaperTrade:
    sign = 1 if pos.side == "long" else -1
    gross = (price - pos.entry_price) * pos.qty * sign
    exit_fee = price * pos.qty * _fee_pct(acct, pos.venue) / 100
    funding = _funding(acct, pos, price, now)
    # A liquidation forfeits the whole margin (the exchange keeps the maintenance margin).
    returned = 0.0 if reason == "liquidation" else max(0.0, pos.margin + gross - exit_fee - funding)
    acct.cash += returned
    acct.positions = [p for p in acct.positions if p.id != pos.id]
    net = gross - pos.entry_fee - exit_fee - funding
    if returned == 0.0:  # cannot lose more than the margin
        net = -(pos.margin + pos.entry_fee)
    trade = PaperTrade(
        id=uuid4(), pair=pos.pair, venue=pos.venue, side=pos.side, leverage=pos.leverage, qty=pos.qty,
        entry_price=pos.entry_price, exit_price=price, margin=pos.margin, opened_at=pos.opened_at, closed_at=now,
        reason=reason, gross_pnl=gross, fees=pos.entry_fee + exit_fee, funding=funding, net_pnl=net,
        return_pct=net / pos.margin * 100, source=pos.source, strategy=pos.strategy, note=pos.note,
    )
    acct.trades.insert(0, trade)
    del acct.trades[200:]
    return trade


def close_manual(acct: PaperAccount, pos: PaperPosition, market_price: float, now: datetime) -> PaperTrade:
    slip = acct.settings.slippage_pct / 100
    price = market_price * (1 - slip) if pos.side == "long" else market_price * (1 + slip)
    return close_position(acct, pos, price, "manual", now)


def evaluate(acct: PaperAccount, pos: PaperPosition, bars: list[tuple[int, float, float, float, float]], now: datetime) -> PaperTrade | None:
    """Replay bars (start_ms, open, high, low, close) after the last check; exit on the first trigger.
    If one bar touches several levels we assume the worst: liquidation, then stop, then target."""
    slip = acct.settings.slippage_pct / 100
    long = pos.side == "long"
    for t, _o, hi, lo, _c in sorted(bars):
        if t < pos.last_checked_ms:
            continue
        hit_liq = pos.liquidation is not None and ((lo <= pos.liquidation) if long else (hi >= pos.liquidation))
        hit_stop = pos.stop is not None and ((lo <= pos.stop) if long else (hi >= pos.stop))
        hit_target = pos.target is not None and ((hi >= pos.target) if long else (lo <= pos.target))
        end = datetime.fromtimestamp(min(t + BAR_MS, now.timestamp() * 1000) / 1000, tz=timezone.utc)
        if hit_liq:
            return close_position(acct, pos, pos.liquidation, "liquidation", end)
        if hit_stop:
            price = pos.stop * (1 - slip) if long else pos.stop * (1 + slip)
            return close_position(acct, pos, price, "stop", end)
        if hit_target:
            return close_position(acct, pos, pos.target, "target", end)
        if pos.trail_pct:  # ratchet the stop behind the best price; it never moves against you
            pos.best_price = max(pos.best_price or pos.entry_price, hi) if long else min(pos.best_price or pos.entry_price, lo)
            trailed = pos.best_price * (1 - pos.trail_pct / 100) if long else pos.best_price * (1 + pos.trail_pct / 100)
            if pos.stop is None or (trailed > pos.stop if long else trailed < pos.stop):
                pos.stop = trailed
        pos.last_checked_ms = t + BAR_MS
    return None


def mark_to_market(acct: PaperAccount, prices: dict[str, float], now: datetime) -> dict:
    rows, unrealized, locked = [], 0.0, 0.0
    for p in acct.positions:
        price = prices.get(p.pair)
        sign = 1 if p.side == "long" else -1
        if price is None:
            upnl = 0.0
        else:
            upnl = (price - p.entry_price) * p.qty * sign - p.entry_fee - _funding(acct, p, price, now) \
                - price * p.qty * _fee_pct(acct, p.venue) / 100
        unrealized += upnl
        locked += p.margin
        rows.append({**p.model_dump(mode="json"), "mark_price": price, "unrealized_pnl": upnl,
                     "unrealized_pct": upnl / p.margin * 100})
    wins = [t for t in acct.trades if t.net_pnl > 0]
    net = sum(t.net_pnl for t in acct.trades)
    equity = acct.cash + locked + sum(r["unrealized_pnl"] + p.entry_fee for r, p in zip(rows, acct.positions))
    return {
        "starting_cash": acct.starting_cash, "cash": acct.cash, "equity": equity,
        "return_pct": (equity / acct.starting_cash - 1) * 100, "unrealized_pnl": unrealized,
        "open": rows, "trades": [t.model_dump(mode="json") for t in acct.trades[:50]],
        "stats": {
            "closed": len(acct.trades), "win_rate_pct": (len(wins) / len(acct.trades) * 100) if acct.trades else None,
            "net_pnl": net, "fees": sum(t.fees for t in acct.trades), "funding": sum(t.funding for t in acct.trades),
            "best": max((t.net_pnl for t in acct.trades), default=None),
            "worst": min((t.net_pnl for t in acct.trades), default=None),
        },
        "settings": acct.settings.model_dump(),
    }
