import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from threading import Barrier
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from app.api.routes import live as live_routes
from app.api.routes.coindcx import get_account_client, get_coindcx_client
from app.core.auth import AuthenticatedUser, get_current_user
from app.core.config import Settings
from app.integrations.coindcx import CoinDCXFuturesInstrumentResponse, CoinDCXTicker
from app.integrations.coindcx_account import CoinDCXAccountClient, sign
from app.main import app
from app.trading import live, store
from test_session import make_engine

INSTRUMENT = {"instrument": {"pair": "B-SOL_USDT", "status": "active", "min_quantity": "0.1", "quantity_increment": "0.1",
                             "price_increment": "0.01", "min_notional": "6", "max_leverage_long": "10", "max_leverage_short": "10",
                             "taker_fee": "0.059", "maker_fee": "0.0236"}}


class Market:
    def __init__(self, price=100.0, status="active"):
        self.price, self.status = price, status

    async def get_futures_instrument(self, pair, margin):
        data = json.loads(json.dumps(INSTRUMENT))
        data["instrument"]["status"] = self.status
        return CoinDCXFuturesInstrumentResponse.model_validate(data)

    async def get_futures_price(self, pair):
        return Decimal(str(self.price))

    async def get_tickers(self, markets=None):
        return [CoinDCXTicker(market="USDTINR", last_price="100")]


def cfg(**kw) -> Settings:
    return Settings(**{"live_trading_enabled": True, "live_max_margin_usdt": 50, "live_max_leverage": 3, **kw}, _env_file=None)


def request(**kw) -> live.TicketRequest:
    base = dict(pair="B-SOL_USDT", side="long", margin=20, leverage=2, stop=98.0, target=104.0)
    base.update(kw)
    return live.TicketRequest(**base)


def prep(req=None, market=None, balance=100.0, config=None):
    return asyncio.run(live.prepare_open(req or request(), market or Market(), config or cfg(), balance))


def test_ticket_numbers_follow_the_instrument_rules_and_include_costs() -> None:
    t = prep()
    assert t.quantity == pytest.approx(0.4) and t.notional_usdt == pytest.approx(40.0)     # 40 USDT / 100, step 0.1
    assert t.fee_usdt == pytest.approx(40 * 0.059 * 2 / 100) and t.slippage_usdt == pytest.approx(40 * 0.0003 * 2)
    assert t.loss_at_stop_usdt == pytest.approx(0.4 * 2 + t.fee_usdt + t.slippage_usdt)
    assert t.profit_at_target_usdt == pytest.approx(0.4 * 4 - t.fee_usdt - t.slippage_usdt)
    assert t.breakeven_price > 100 and t.liquidation_estimate == pytest.approx(100 * (1 - 0.5 + 0.005))
    assert t.risk_pct_of_balance == pytest.approx(t.loss_at_stop_usdt / 100 * 100) and t.net_reward_risk > 1
    short = prep(request(side="short", stop=102.0, target=96.0))
    assert short.breakeven_price < 100 and short.liquidation_estimate > 100


@pytest.mark.parametrize("kw, text", [
    ({"margin": 60}, "safety cap"), ({"leverage": 5}, "allowed 3x"), ({"stop": 101.0}, "stop-loss"),
    ({"target": 99.0}, "take-profit"), ({"margin": 3, "leverage": 1}, "minimum"), ({"target": 100.05}, "would not make money"),
    ({"order_type": "limit"}, "limit price"),
])
def test_ticket_refusals(kw, text) -> None:
    with pytest.raises(live.TicketError, match=text):
        prep(request(**kw))


def test_ticket_refuses_more_margin_than_the_free_balance() -> None:
    with pytest.raises(live.TicketError, match="free USDT futures balance"):
        prep(request(margin=30), balance=10)
    assert prep(request(margin=30), balance=None).quantity            # unknown balance: the exchange will decide


def test_inactive_market_and_inr_margin_conversion() -> None:
    with pytest.raises(live.TicketError, match="not tradable"):
        prep(market=Market(status="inactive"))
    t = prep(request(margin_currency="INR", margin=2000))          # 2000 INR at 100 INR/USDT = 20 USDT
    assert t.margin_usdt == pytest.approx(20) and any("INR-margined" in w for w in t.warnings)


WRITES = {"create", "update_leverage", "exit", "create_tpsl"}


def sent(ex) -> list:
    """Requests that could change anything on the exchange (balance and position reads do not count)."""
    return [c for c in ex.calls if c[0] in WRITES]


class Exchange:
    """Records every signed request a ticket causes."""

    def __init__(self, order_status=200, hold_position=True, timeout_on_order=False):
        self.calls, self.order_status, self.hold, self.timeout = [], order_status, hold_position, timeout_on_order

    def handler(self, req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content or b"{}")
        self.calls.append((req.url.path.rsplit("/", 1)[-1], body, dict(req.headers)))
        path = req.url.path
        if path.endswith("/orders/create"):
            if self.timeout:
                raise httpx.ReadTimeout("slow")
            return httpx.Response(self.order_status, json=[{"id": "ord-1", "status": "open"}] if self.order_status == 200 else {"message": "Insufficient margin"})
        if path.endswith("/positions") and self.hold:
            return httpx.Response(200, json=[{"id": "pos-1", "pair": "B-SOL_USDT", "active_pos": 0.4 if body.get("margin_currency_short_name") == ["USDT"] else 0}])
        if path.endswith("/positions"):
            return httpx.Response(200, json=[])
        return httpx.Response(200, json={"ok": True})


def run_place(ticket, exchange, config=None, now=None, monkeypatch=None):
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(exchange.handler)) as http:
            return await live.place_ticket(ticket, CoinDCXAccountClient(http, "KEY", "SECRET"), Market(), config or cfg(), now)
    return asyncio.run(go())


@pytest.fixture(autouse=True)
def fast_sleep(monkeypatch):
    async def instant(_):
        return None
    monkeypatch.setattr(live.asyncio, "sleep", instant)


def test_market_order_sequence_bodies_and_signature() -> None:
    ex = Exchange()
    result = run_place(prep(), ex)
    assert result.state == "filled_protected" and result.position_id == "pos-1" and result.order_id == "ord-1"
    names = [c[0] for c in ex.calls]
    assert names == ["update_leverage", "create", "positions", "create_tpsl"]
    _, lev, _ = ex.calls[0]
    assert lev["leverage"] == "2" and lev["pair"] == "B-SOL_USDT" and lev["margin_currency_short_name"] == "USDT"
    order = ex.calls[1][1]["order"]
    assert order == {"side": "buy", "pair": "B-SOL_USDT", "order_type": "market", "price": None, "total_quantity": 0.4, "leverage": 2.0,
                     "notification": "email_notification", "time_in_force": None, "hidden": False, "post_only": False,
                     "margin_currency_short_name": "USDT", "position_margin_type": "isolated"}
    tpsl = ex.calls[3][1]
    assert tpsl["id"] == "pos-1" and tpsl["take_profit"] == {"stop_price": "104.0", "order_type": "take_profit_market"}
    assert tpsl["stop_loss"] == {"stop_price": "98.0", "order_type": "stop_market"}
    for _, body, headers in ex.calls:                                     # every request is signed over its exact body
        raw = json.dumps(body, separators=(",", ":"))
        assert headers["x-auth-apikey"] == "KEY" and headers["x-auth-signature"] == sign("SECRET", raw) and abs(body["timestamp"] / 1000 - datetime.now().timestamp()) < 30


def test_short_sells_and_failures_never_look_like_success() -> None:
    ex = Exchange()
    run_place(prep(request(side="short", stop=102.0, target=96.0)), ex)
    assert ex.calls[1][1]["order"]["side"] == "sell"

    rejected = run_place(prep(), Exchange(order_status=422))
    assert rejected.state == "failed" and "Insufficient margin" in rejected.error and "nothing was placed" in rejected.error

    unknown = run_place(prep(), Exchange(timeout_on_order=True))
    assert unknown.state == "unknown" and "may or may not" in unknown.error

    unprotected = run_place(prep(), Exchange(hold_position=False))
    assert unprotected.state == "filled_unprotected" and "Check CoinDCX now" in unprotected.error


def test_guards_disabled_expired_drift_caps_and_limit_orders() -> None:
    t = prep()
    with pytest.raises(live.TicketError, match="switched off"):
        run_place(t, Exchange(), Settings(live_trading_enabled=False, _env_file=None))
    with pytest.raises(live.TicketError, match="expired"):
        run_place(t, Exchange(), now=t.expires_at + timedelta(seconds=1))
    ex = Exchange()
    market = Market(price=101.0)                                        # +1% since review, limit is 0.5%

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(ex.handler)) as http:
            return await live.place_ticket(t, CoinDCXAccountClient(http, "K", "S"), market, cfg())
    with pytest.raises(live.TicketError, match="price moved"):
        asyncio.run(go())
    assert sent(ex) == []                                                # nothing was sent
    with pytest.raises(live.TicketError, match="safety caps"):
        run_place(t, Exchange(), cfg(live_max_margin_usdt=10))

    limit = prep(request(order_type="limit", limit_price=99.0))
    ex = Exchange()
    result = run_place(limit, ex)
    assert result.state == "limit_placed" and [c[0] for c in ex.calls] == ["update_leverage", "create"]
    assert ex.calls[1][1]["order"]["price"] == 99.0 and ex.calls[1][1]["order"]["time_in_force"] == "good_till_cancel"


def test_exit_ticket_closes_the_position() -> None:
    pos = {"id": "pos-1", "pair": "B-SOL_USDT", "margin_currency": "USDT", "size": -0.4, "avg_price": 100, "leverage": 2, "locked_margin": 20}
    t = live.prepare_exit(pos, 98.0, cfg())
    assert t.kind == "exit" and t.side == "short" and t.profit_at_target_usdt == pytest.approx(0.8)
    ex = Exchange()
    assert run_place(t, ex).state == "exited" and ex.calls[0][0] == "exit" and ex.calls[0][1]["id"] == "pos-1"


def api_client(monkeypatch, exchange=None, config=None):
    engine = make_engine()
    from app.trading import limits
    from app.database.models import LiveOrderRecord
    LiveOrderRecord.__table__.create(engine)
    monkeypatch.setattr(store, "get_engine", lambda: engine)
    monkeypatch.setattr(limits, "get_engine", lambda: engine)
    exchange = exchange or Exchange()
    http = httpx.AsyncClient(transport=httpx.MockTransport(exchange.handler))
    user = AuthenticatedUser(id=str(uuid4()), email="t@example.com")
    app.dependency_overrides[get_current_user] = lambda: user
    app.dependency_overrides[get_coindcx_client] = lambda: Market()
    revision = uuid4()
    app.dependency_overrides[get_account_client] = lambda: CoinDCXAccountClient(http, "K", "S", revision)
    app.dependency_overrides[live_routes.cfg] = lambda: config or cfg()
    return TestClient(app), exchange


BODY = {"pair": "B-SOL_USDT", "side": "long", "margin": 20, "leverage": 2, "stop": 98, "target": 104}


def test_concurrent_ticket_claims_are_atomic_and_owner_scoped(tmp_path) -> None:
    from app.database.models import LiveOrderRecord

    engine = create_engine(f"sqlite:///{tmp_path / 'orders.db'}", connect_args={"check_same_thread": False})
    LiveOrderRecord.__table__.create(engine)
    owner, other = uuid4(), uuid4()
    ticket = prep()
    store.save_new(owner, ticket, engine)
    with pytest.raises(LookupError):
        store.claim(other, ticket.id, engine)

    start = Barrier(2)
    flush_start = Barrier(2)

    def synchronize_orm_updates(session, flush_context, instances):
        if any(isinstance(record, LiveOrderRecord) and record.status == "placing" for record in session.dirty):
            flush_start.wait(timeout=5)

    def claim():
        start.wait(timeout=5)
        try:
            return store.claim(owner, ticket.id, engine)["status"]
        except ValueError:
            return "already claimed"

    event.listen(Session, "before_flush", synchronize_orm_updates)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: claim(), range(2)))
        assert sorted(results) == ["already claimed", "placing"]
        assert store.get(owner, ticket.id, engine)["status"] == "placing"
    finally:
        event.remove(Session, "before_flush", synchronize_orm_updates)
        engine.dispose()


def test_ticket_database_failure_does_not_assume_missing_migration(monkeypatch) -> None:
    c, _ = api_client(monkeypatch)

    def unavailable(*args, **kwargs):
        raise OperationalError("private connection", {}, Exception("connection failed"))

    monkeypatch.setattr(store, "list_recent", unavailable)
    try:
        with c:
            response = c.get("/api/v1/live/tickets")
            assert response.status_code == 503
            assert response.json()["detail"] == "Storage is unavailable. Check the database connection and migration status."
            assert "private connection" not in response.text
    finally:
        app.dependency_overrides.clear()


def test_api_requires_typed_confirmation_and_one_approval_per_ticket(monkeypatch) -> None:
    c, ex = api_client(monkeypatch)
    try:
        with c:
            ticket = c.post("/api/v1/live/tickets", json=BODY).json()
            tid = ticket["id"]
            assert ticket["status"] == "pending" and ticket["ticket"]["quantity"] == 0.4
            assert sent(ex) == []                                                 # creating a ticket sends nothing
            assert c.post(f"/api/v1/live/tickets/{tid}/approve", json={"confirm": False, "typed": "SOL"}).status_code == 422
            assert c.post(f"/api/v1/live/tickets/{tid}/approve", json={"confirm": True, "typed": "BTC"}).status_code == 422
            assert sent(ex) == []
            done = c.post(f"/api/v1/live/tickets/{tid}/approve", json={"confirm": True, "typed": "sol"})
            assert done.status_code == 200 and done.json()["status"] == "placed" and done.json()["result"]["state"] == "filled_protected"
            before = len(sent(ex))
            again = c.post(f"/api/v1/live/tickets/{tid}/approve", json={"confirm": True, "typed": "SOL"})
            assert again.status_code == 409 and len(sent(ex)) == before            # a second click cannot send a second order
            assert c.post("/api/v1/live/tickets", json={**BODY, "margin": 500}).status_code == 422
            other = AuthenticatedUser(id=str(uuid4()), email="o@example.com")
            app.dependency_overrides[get_current_user] = lambda: other
            assert c.post(f"/api/v1/live/tickets/{tid}/approve", json={"confirm": True, "typed": "SOL"}).status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_exchange_error_is_shown_once_but_not_saved(monkeypatch) -> None:
    c, _ = api_client(monkeypatch, exchange=Exchange(order_status=422))
    try:
        with c:
            tid = c.post("/api/v1/live/tickets", json=BODY).json()["id"]
            response = c.post(f"/api/v1/live/tickets/{tid}/approve", json={"confirm": True, "typed": "SOL"})
            assert "Insufficient margin" in response.json()["result"]["error"]
            saved = c.get("/api/v1/live/tickets").json()
            assert "Insufficient margin" not in json.dumps(saved)
            assert any(row["id"] == tid and row["result"]["error"] for row in saved)
    finally:
        app.dependency_overrides.clear()


def test_per_user_limits_require_password_and_apply_again_at_approval(monkeypatch) -> None:
    import time

    c, ex = api_client(monkeypatch)
    owner = app.dependency_overrides[get_current_user]()
    try:
        with c:
            tid = c.post("/api/v1/live/tickets", json=BODY).json()["id"]
            values = {"max_margin_usdt": 10, "max_leverage": 2}
            assert c.post("/api/v1/live/limits", json=values).status_code == 403
            app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
                id=owner.id, password_authenticated_at=int(time.time()))
            assert c.post("/api/v1/live/limits", json={"max_margin_usdt": 100, "max_leverage": 2}).status_code == 422
            assert c.post("/api/v1/live/limits", json=values).status_code == 200
            assert c.get("/api/v1/live/status").json()["max_margin_usdt"] == 10
            assert c.post("/api/v1/live/tickets", json=BODY).status_code == 422
            assert c.post(f"/api/v1/live/tickets/{tid}/approve", json={"confirm": True, "typed": "SOL"}).status_code == 422
            assert sent(ex) == []
            app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(id=str(uuid4()))
            assert c.get("/api/v1/live/limits").json()["max_margin_usdt"] == 50
    finally:
        app.dependency_overrides.clear()


def test_ai_ticket_review_is_owner_scoped_and_never_places_an_order(monkeypatch) -> None:
    from types import SimpleNamespace
    from app.team import agent_files as af

    c, ex = api_client(monkeypatch)
    monkeypatch.setattr(live_routes.team_store, "load_agent", lambda user, agent: af.default_file(agent))

    class AI:
        async def complete(self, **kwargs):
            assert "credential_revision" not in kwargs["prompt"]
            return SimpleNamespace(text='{"rating":2,"summary":"Risky","suggestions":["Review the stop"]}', model="test")

    try:
        with c:
            app.state.ai = AI()
            tid = c.post("/api/v1/live/tickets", json=BODY).json()["id"]
            response = c.post(f"/api/v1/live/tickets/{tid}/review")
            assert response.status_code == 200 and response.json()["review"]["rating"] == 2
            assert sent(ex) == []
            app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(id=str(uuid4()))
            assert c.post(f"/api/v1/live/tickets/{tid}/review").status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_ticket_cannot_be_approved_after_credentials_change(monkeypatch) -> None:
    c, ex = api_client(monkeypatch)
    new_http = httpx.AsyncClient(transport=httpx.MockTransport(ex.handler))
    try:
        with c:
            tid = c.post("/api/v1/live/tickets", json=BODY).json()["id"]
            app.dependency_overrides[get_account_client] = lambda: CoinDCXAccountClient(new_http, "new", "secret", uuid4())
            response = c.post(f"/api/v1/live/tickets/{tid}/approve", json={"confirm": True, "typed": "SOL"})
            assert response.status_code == 409 and sent(ex) == []
            assert c.get("/api/v1/live/tickets").json()[0]["status"] == "pending"
    finally:
        app.dependency_overrides.clear()
        asyncio.run(new_http.aclose())


def test_api_declined_and_disabled_and_unknown_outcome(monkeypatch) -> None:
    c, ex = api_client(monkeypatch, config=Settings(live_trading_enabled=False, live_max_margin_usdt=50, live_max_leverage=3, _env_file=None))
    try:
        with c:
            tid = c.post("/api/v1/live/tickets", json=BODY).json()["id"]               # review is allowed while disabled
            r = c.post(f"/api/v1/live/tickets/{tid}/approve", json={"confirm": True, "typed": "SOL"})
            assert r.status_code == 403 and "switched off" in r.json()["detail"] and sent(ex) == []
            assert c.post(f"/api/v1/live/tickets/{tid}/decline").json()["status"] == "declined"
            assert c.post(f"/api/v1/live/tickets/{tid}/decline").status_code == 409
    finally:
        app.dependency_overrides.clear()
    c, ex = api_client(monkeypatch, exchange=Exchange(timeout_on_order=True))
    try:
        with c:
            tid = c.post("/api/v1/live/tickets", json=BODY).json()["id"]
            r = c.post(f"/api/v1/live/tickets/{tid}/approve", json={"confirm": True, "typed": "SOL"}).json()
            assert r["status"] == "unknown" and r["result"]["state"] == "unknown"
            assert c.post(f"/api/v1/live/tickets/{tid}/approve", json={"confirm": True, "typed": "SOL"}).status_code == 409
    finally:
        app.dependency_overrides.clear()
