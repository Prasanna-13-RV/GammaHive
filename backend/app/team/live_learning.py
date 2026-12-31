"""Learning from REAL trades: find positions opened through approved tickets that have since closed, work out what
actually happened, and hand the result to the reviewer. Outcomes come from CoinDCX's own fill history when it can be
read ("verified"); otherwise they are estimated from the stop/target and the last price and are labelled as such."""
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy.engine import Engine
from starlette.concurrency import run_in_threadpool

from app.integrations.coindcx import CoinDCXError
from app.team.store import utc
from app.trading import live
from app.trading import store as live_store


def _num(v) -> float | None:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def outcome_from_fills(ticket: live.Ticket, fills: list[dict], closed_at: datetime) -> dict | None:
    """P&L from the actual fills since the ticket was created. None when the fills cannot be matched."""
    long = ticket.side == "long"
    entry_side = "buy" if long else "sell"
    start_ms = ticket.created_at.timestamp() * 1000 - 2000
    rows = []
    for f in fills:
        price, qty, ts = _num(f.get("price")), _num(f.get("quantity")), _num(f.get("timestamp"))
        if price and qty and ts and ts >= start_ms and f.get("side") in ("buy", "sell"):
            rows.append((ts, f["side"], price, qty, _num(f.get("fee_amount")) or 0.0))
    rows.sort()
    entries = [r for r in rows if r[1] == entry_side]
    first_entry = entries[0][0] if entries else None
    exits = [r for r in rows if r[1] != entry_side and first_entry is not None and r[0] >= first_entry]
    if not entries or not exits:
        return None
    qe, qx = sum(r[3] for r in entries), sum(r[3] for r in exits)
    avg_e, avg_x = sum(r[2] * r[3] for r in entries) / qe, sum(r[2] * r[3] for r in exits) / qx
    matched = min(qe, qx)
    gross = (avg_x - avg_e) * matched * (1 if long else -1)
    fees = sum(r[4] for r in entries + exits)
    return {"entry": avg_e, "exit": avg_x, "gross": gross, "fees": fees, "net": gross - fees, "verified": True,
            "minutes_held": int((max(r[0] for r in exits) - first_entry) / 60000)}


def outcome_estimate(ticket: live.Ticket, last_price: float | None, now: datetime) -> dict:
    long = ticket.side == "long"
    entry = ticket.limit_price or ticket.quote_price
    exit_price = last_price if last_price else entry
    if last_price and ticket.stop and (last_price <= ticket.stop * 1.003 if long else last_price >= ticket.stop * 0.997):
        exit_price = ticket.stop
    elif last_price and ticket.target and (last_price >= ticket.target * 0.997 if long else last_price <= ticket.target * 1.003):
        exit_price = ticket.target
    gross = (exit_price - entry) * ticket.quantity * (1 if long else -1)
    fees = ticket.fee_usdt + ticket.slippage_usdt
    return {"entry": entry, "exit": exit_price, "gross": gross, "fees": fees, "net": gross - fees, "verified": False,
            "minutes_held": int((now - utc(ticket.created_at)).total_seconds() / 60)}


def closed_by(ticket: live.Ticket, exit_price: float) -> str:
    near = lambda a, b: a is not None and abs(exit_price - a) / a < 0.004  # noqa: E731
    return "stop" if near(ticket.stop, exit_price) else "target" if near(ticket.target, exit_price) else "manual"


async def reconcile(user: UUID, account, market, engine: Engine | None = None, now: datetime | None = None) -> list[dict]:
    """Find newly closed real trades, record the outcome on their tickets, and return review summaries."""
    now = now or datetime.now(timezone.utc)
    rows = await run_in_threadpool(live_store.list_recent, user, 60, engine)
    candidates = [r for r in rows if r["status"] == "placed" and r["ticket"]["kind"] == "open" and r["result"]
                  and r["result"].get("state") in ("filled_protected", "filled_unprotected") and not r["result"].get("closed")]
    if not candidates:
        return []
    positions = await live.fetch_positions(account)
    summaries = []
    for row in candidates:
        ticket = live.Ticket.model_validate(row["ticket"])
        pid = row["result"].get("position_id")
        if any(p["id"] == pid and (p["size"] > 0) == (ticket.side == "long") for p in positions):
            continue                                              # still open
        fills = None
        try:
            created = utc(ticket.created_at)
            fills = await account._signed("POST", "/exchange/v1/derivatives/futures/trades", {
                "pair": ticket.pair, "from_date": created.strftime("%Y-%m-%d"), "to_date": now.strftime("%Y-%m-%d"), "page": "1", "size": "100"})
        except CoinDCXError:
            fills = None
        result = outcome_from_fills(ticket, fills, now) if isinstance(fills, list) else None
        if result is None:
            try:
                last = float(await market.get_futures_price(ticket.pair))
            except CoinDCXError:
                last = None
            result = outcome_estimate(ticket, last, now)
        margin = ticket.margin_usdt or 1.0
        summary = {"id": str(ticket.id), "pair": ticket.pair, "side": ticket.side, "leverage": ticket.leverage, "strategy": "live",
                   "entry_reason": ticket.note or "(no reason recorded)", "entry": round(result["entry"], 8), "exit": round(result["exit"], 8),
                   "closed_by": closed_by(ticket, result["exit"]), "net_pnl": round(result["net"], 4),
                   "return_pct_of_margin": round(result["net"] / margin * 100, 2), "fees_and_funding": round(result["fees"], 4),
                   "minutes_held": result["minutes_held"], "venue": "live", "verified": result["verified"]}
        await run_in_threadpool(live_store.finish, ticket.id, "placed", {**row["result"], "closed": {**summary, "at": now.isoformat()}}, engine)
        summaries.append(summary)
    return summaries
