from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest
from pydantic import ValidationError

from app.risk.officer import RiskFacts, RiskLimits, assess_risk


NOW = datetime(2026, 12, 28, tzinfo=timezone.utc)


def limits(**changes) -> RiskLimits:
    data = {
        "currency": "USDT", "max_trade_loss": "100", "max_portfolio_exposure": "1000",
        "max_daily_loss": "200", "max_positions": 5, "max_concentration": "0.5",
        "max_leverage": "2", "max_correlated_exposure": "500", "min_liquidity": "10000",
        "max_spread": "0.02", "min_reward_risk": "1.5", "max_data_age_seconds": 300,
    }
    data.update(changes)
    return RiskLimits(**data)


def facts(**changes) -> RiskFacts:
    data = {
        "verified": True, "currency": "USDT", "contract_verified": True,
        "maximum_loss": "100", "projected_portfolio_exposure": "1000", "daily_loss": "199",
        "projected_positions": 5, "projected_concentration": "0.5", "projected_leverage": "2",
        "projected_correlated_exposure": "500", "liquidity": "10000", "spread": "0.02",
        "reward_risk": "1.5", "observed_at": NOW - timedelta(seconds=300),
        "duplicate": False, "paused": False,
    }
    data.update(changes)
    return RiskFacts(**data)


def test_complete_verified_facts_at_limits_pass() -> None:
    result = assess_risk(limits(), facts(), NOW)
    assert result.decision == "pass"
    assert all(check.status == "pass" for check in result.checks)


@pytest.mark.parametrize(("changes", "code"), [
    ({"verified": False}, "verified_data"),
    ({"contract_verified": False}, "contract"),
    ({"currency": "BTC"}, "currency"),
    ({"maximum_loss": Decimal("100.01")}, "trade_loss"),
    ({"projected_portfolio_exposure": Decimal("1001")}, "portfolio_exposure"),
    ({"daily_loss": Decimal("200")}, "daily_loss"),
    ({"projected_positions": 6}, "positions"),
    ({"projected_concentration": Decimal("0.6")}, "concentration"),
    ({"projected_leverage": Decimal("2.1")}, "leverage"),
    ({"projected_correlated_exposure": Decimal("501")}, "correlated_exposure"),
    ({"liquidity": Decimal("9999")}, "liquidity"),
    ({"spread": Decimal("0.03")}, "spread"),
    ({"reward_risk": Decimal("1.4")}, "reward_risk"),
    ({"observed_at": NOW - timedelta(seconds=301)}, "freshness"),
    ({"observed_at": NOW + timedelta(seconds=1)}, "freshness"),
    ({"observed_at": datetime(2026, 12, 28)}, "freshness"),
    ({"duplicate": True}, "duplicate"),
    ({"paused": True}, "pause"),
])
def test_each_failure_blocks(changes, code) -> None:
    result = assess_risk(limits(), facts(**changes), NOW)
    assert result.decision == "blocked"
    assert next(check for check in result.checks if check.code == code).status == "fail"


def test_missing_settings_and_facts_are_not_assumed_safe() -> None:
    result = assess_risk(None, RiskFacts(), NOW)
    assert result.decision == "blocked"
    assert next(check for check in result.checks if check.code == "trade_loss").status == "unknown"
    assert next(check for check in result.checks if check.code == "contract").status == "unknown"


def test_invalid_or_nonfinite_limits_rejected() -> None:
    with pytest.raises(ValidationError):
        limits(max_trade_loss="NaN")
    with pytest.raises(ValidationError):
        limits(max_positions=0)
