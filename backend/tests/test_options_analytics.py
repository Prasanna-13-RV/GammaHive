import math
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.auth import AuthenticatedUser, get_current_user
from app.main import app
from app.options.analytics import ManualOptionInput, OptionDataError, calculate_option

NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


def option(**changes) -> ManualOptionInput:
    data = {
        "instrument": "manual-contract", "underlying": "BTC", "quote_currency": "USD",
        "option_type": "call", "exercise_style": "european", "settlement": "cash_linear",
        "observed_at": NOW, "expiry": NOW + timedelta(days=365),
        "underlying_price": 100, "strike": 100, "implied_volatility": 0.2,
        "risk_free_rate": 0.05, "continuous_yield": 0, "contract_multiplier": 2,
    }
    data.update(changes)
    return ManualOptionInput(**data)


def test_call_greeks_match_known_black_scholes_values() -> None:
    result = calculate_option(option(), NOW)
    assert result.theoretical_price_per_unit == pytest.approx(10.45058357)
    assert result.theoretical_price_per_contract == pytest.approx(20.90116714)
    assert result.delta_per_unit == pytest.approx(0.63683065)
    assert result.gamma_per_unit == pytest.approx(0.01876202)
    assert result.vega_per_volatility_point == pytest.approx(0.37524035)
    assert result.theta_per_calendar_day == pytest.approx(-0.01757268)
    assert result.stale is False


def test_put_value_and_stale_manual_snapshot_are_labeled() -> None:
    data = option(option_type="put")
    result = calculate_option(data, NOW + timedelta(minutes=6))
    assert result.theoretical_price_per_unit == pytest.approx(5.57352602)
    assert result.stale is True
    assert result.valuation_time == NOW


def test_put_call_parity_with_nonzero_carry() -> None:
    call = calculate_option(option(continuous_yield=0.03), NOW)
    put = calculate_option(option(option_type="put", continuous_yield=0.03), NOW)
    assert call.theoretical_price_per_unit - put.theoretical_price_per_unit == pytest.approx(
        100 * math.exp(-0.03) - 100 * math.exp(-0.05)
    )


def test_snapshot_is_stale_only_after_five_minutes() -> None:
    assert calculate_option(option(), NOW + timedelta(minutes=5)).stale is False
    assert calculate_option(option(), NOW + timedelta(minutes=5, seconds=1)).stale is True


def test_expired_and_future_observations_are_rejected() -> None:
    with pytest.raises(OptionDataError, match="expired"):
        calculate_option(option(), NOW + timedelta(days=365))
    with pytest.raises(OptionDataError, match="future"):
        calculate_option(option(), NOW - timedelta(seconds=1))


@pytest.mark.parametrize("changes", [
    {"exercise_style": "american"},
    {"settlement": "inverse"},
    {"implied_volatility": 0},
    {"underlying_price": float("nan")},
    {"expiry": datetime(2027, 1, 1)},
])
def test_invalid_or_unsupported_contract_terms_are_rejected(changes) -> None:
    with pytest.raises(ValidationError):
        option(**changes)


def test_options_endpoint_requires_authentication() -> None:
    now = datetime.now(timezone.utc)
    data = option(observed_at=now - timedelta(minutes=1),
                  expiry=now + timedelta(days=365)).model_dump(mode="json")
    with TestClient(app) as client:
        assert client.post("/api/v1/options/manual/analytics", json=data).status_code == 401
        app.dependency_overrides[get_current_user] = lambda: AuthenticatedUser(id="test-user")
        try:
            response = client.post("/api/v1/options/manual/analytics", json=data)
        finally:
            app.dependency_overrides.pop(get_current_user)
    assert response.status_code == 200
    assert response.json()["input"]["instrument"] == "manual-contract"
    assert response.json()["theoretical_price_per_contract"] > 0
