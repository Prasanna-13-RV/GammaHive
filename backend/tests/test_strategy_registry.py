from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError

from app.api.routes import strategies as strategy_routes
from app.core.auth import AuthenticatedUser, get_current_user
from app.main import app
from app.strategies.backtest import BacktestRequest
from app.strategies.registry import (
    StrategyInput, StrategyNotFound, VersionInput, add_version, create_strategy, list_strategies,
)


def test_registry_versions_are_immutable_and_owner_scoped() -> None:
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.execute(text(
            "CREATE TABLE strategies (id CHAR(32) PRIMARY KEY, user_id CHAR(32) NOT NULL, "
            "name VARCHAR(100) NOT NULL, created_at DATETIME NOT NULL)"
        ))
        connection.execute(text(
            "CREATE TABLE strategy_versions (id CHAR(32) PRIMARY KEY, strategy_id CHAR(32) NOT NULL, "
            "version INTEGER NOT NULL, hypothesis TEXT NOT NULL, parameters JSON NOT NULL, "
            "created_at DATETIME NOT NULL, UNIQUE(strategy_id, version))"
        ))
    owner, other = uuid4(), uuid4()
    parameters = BacktestRequest(
        pair="B-BTC_USDT", strategy="momentum", lookback=20, threshold=0.01,
        initial_cash=1000, fee_rate=0.001, spread_rate=0.002, slippage_rate=0.001,
    )
    saved = create_strategy(owner, StrategyInput(name="Draft", hypothesis="Research idea", parameters=parameters), engine)
    version = add_version(owner, saved.id, VersionInput(
        hypothesis="Revised idea", parameters=parameters.model_copy(update={"lookback": 30}),
    ), engine)
    assert version.version == 2
    own = list_strategies(owner, engine)
    assert len(own) == 1
    assert [v.version for v in own[0].versions] == [2, 1]
    assert [v.parameters.lookback for v in own[0].versions] == [30, 20]
    assert list_strategies(other, engine) == []
    with pytest.raises(StrategyNotFound):
        add_version(other, saved.id, VersionInput(hypothesis="No", parameters=parameters), engine)
    assert len(list_strategies(owner, engine)[0].versions) == 2


def test_registry_route_uses_authenticated_owner_and_surfaces_database_failure(monkeypatch) -> None:
    owner = uuid4()
    received = []

    def fail(owner_id, data):
        received.append(owner_id)
        raise OperationalError("private connection", {}, Exception())

    monkeypatch.setattr(strategy_routes, "create_strategy", fail)
    parameters = BacktestRequest(
        pair="B-BTC_USDT", strategy="momentum", lookback=20, threshold=0.01,
        initial_cash=1000, fee_rate=0.001, spread_rate=0.002, slippage_rate=0.001,
    )
    data = StrategyInput(name="Draft", hypothesis="Research idea", parameters=parameters).model_dump(mode="json")
    with TestClient(app) as client:
        assert client.post("/api/v1/strategies/registry", json=data).status_code == 401
        app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(id=str(owner))
        try:
            response = client.post("/api/v1/strategies/registry", json=data)
        finally:
            app.dependency_overrides.pop(get_current_user)
    assert received == [owner]
    assert response.status_code == 503
    assert response.json() == {"detail": "Strategy draft could not be saved."}
