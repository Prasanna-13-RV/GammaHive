from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.api.routes import paper as paper_routes
from app.api.routes.coindcx import get_coindcx_client
from app.core.auth import AuthenticatedUser, get_current_user
from app.integrations.coindcx import CoinDCXCandle, CoinDCXTicker
from app.main import app
from app.paper import engine
from app.paper.engine import PaperError, new_account, open_position

NOW = datetime(2026, 12, 29, 12, 0, tzinfo=timezone.utc)


def opened(acct, **kw):
    args = dict(pair="B-BTC_USDT", venue="futures", side="short", margin=100, leverage=2, price=50000,
                stop=50500, target=49000, now=NOW)
    args.update(kw)
    return open_position(acct, **args)


def test_open_deducts_margin_and_entry_fee_and_slips_against_you() -> None:
    acct = new_account(1000)
    pos = opened(acct)
    assert pos.entry_price == pytest.approx(50000 * (1 - 0.0003))      # short fills lower
    notional = 100 * 2
    assert pos.entry_fee == pytest.approx(notional * 0.00059)
    assert acct.cash == pytest.approx(1000 - 100 - pos.entry_fee)
    assert pos.liquidation == pytest.approx(pos.entry_price * (1 + 0.5 - 0.005))


def test_target_hit_nets_out_fees_and_cash_reconciles() -> None:
    acct = new_account(1000)
    pos = opened(acct)
    bars = [(int(NOW.timestamp() * 1000), 50000, 50100, 48900, 49000)]
    trade = engine.evaluate(acct, pos, bars, NOW + timedelta(minutes=15))
    assert trade and trade.reason == "target"
    gross = (49000 - pos.entry_price) * pos.qty * -1
    assert trade.gross_pnl == pytest.approx(gross) and trade.gross_pnl > 0
    assert trade.net_pnl == pytest.approx(trade.gross_pnl - trade.fees - trade.funding)
    assert acct.cash == pytest.approx(1000 + trade.net_pnl)           # nothing created from thin air
    assert acct.positions == []


def test_stop_beats_target_in_same_bar_and_pays_slippage() -> None:
    acct = new_account(1000)
    pos = opened(acct)
    trade = engine.evaluate(acct, pos, [(int(NOW.timestamp() * 1000), 50000, 50600, 48900, 49500)], NOW + timedelta(minutes=15))
    assert trade.reason == "stop" and trade.exit_price == pytest.approx(50500 * 1.0003) and trade.net_pnl < 0


def test_liquidation_loses_margin_but_never_more() -> None:
    acct = new_account(1000)
    pos = opened(acct, stop=None, target=None, leverage=5)
    trade = engine.evaluate(acct, pos, [(int(NOW.timestamp() * 1000), 50000, 60000, 49900, 59000)], NOW + timedelta(minutes=15))
    assert trade.reason == "liquidation" and trade.net_pnl == pytest.approx(-(100 + pos.entry_fee))
    assert acct.cash == pytest.approx(1000 - 100 - pos.entry_fee)


def test_funding_accrues_with_time_and_validations() -> None:
    acct = new_account(1000)
    pos = opened(acct, stop=None, target=None)
    held = engine.close_position(acct, pos, pos.entry_price, "manual", NOW + timedelta(hours=16))
    assert held.funding == pytest.approx(pos.qty * pos.entry_price * 0.0001 * 2)
    for kwargs in ({"venue": "spot", "side": "short", "leverage": 1}, {"margin": 5000}, {"stop": 49000},
                   {"target": 51000}, {"leverage": 20}, {"margin": 2, "leverage": 1}):
        with pytest.raises(PaperError):
            opened(new_account(1000), **kwargs)
    with pytest.raises(PaperError):  # stop beyond liquidation
        opened(new_account(1000), side="long", price=50000, stop=24000, target=60000, leverage=5)


def test_paper_api_round_trip_with_fake_store(monkeypatch) -> None:
    saved = {}
    monkeypatch.setattr(paper_routes.store, "load_account", lambda uid: saved.get("a"))
    monkeypatch.setattr(paper_routes.store, "save_account", lambda uid, a: saved.__setitem__("a", a))

    class Market:
        async def get_futures_price(self, pair):
            return 50000

        async def get_candles(self, *a, **k):
            return []

    app.dependency_overrides[get_coindcx_client] = lambda: Market()
    app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(
        id="00000000-0000-0000-0000-000000000001", email="t@example.com", claims={})
    try:
        with TestClient(app) as client:
            r = client.post("/api/v1/paper/open", json={"pair": "B-BTC_USDT", "venue": "futures", "side": "long",
                                                         "margin": 100, "leverage": 2, "stop": 49000, "target": 52000})
            assert r.status_code == 200 and len(r.json()["open"]) == 1
            assert client.post("/api/v1/paper/open", json={"pair": "B-BTC_USDT", "venue": "spot", "side": "short",
                                                            "margin": 50}).status_code == 422
            pid = r.json()["open"][0]["id"]
            closed = client.post(f"/api/v1/paper/close/{pid}").json()
            assert closed["open"] == [] and closed["stats"]["closed"] == 1 and closed["stats"]["net_pnl"] < 0  # fees+slippage
            assert client.post("/api/v1/paper/reset", json={"starting_cash": 500}).json()["cash"] == 500
    finally:
        app.dependency_overrides.clear()
