from datetime import datetime, timezone
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictBool, field_validator


class RiskLimits(BaseModel):
    """Explicit limits, in one quote currency, for a proposed trade."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    currency: str = Field(min_length=1, max_length=20)
    max_trade_loss: Decimal = Field(gt=0, max_digits=38, decimal_places=18)
    max_portfolio_exposure: Decimal = Field(gt=0, max_digits=38, decimal_places=18)
    max_daily_loss: Decimal = Field(gt=0, max_digits=38, decimal_places=18)
    max_positions: int = Field(strict=True, gt=0, le=1_000_000)
    max_concentration: Decimal = Field(gt=0, le=1, max_digits=20, decimal_places=18)
    max_leverage: Decimal = Field(gt=0, le=100, max_digits=20, decimal_places=18)
    max_correlated_exposure: Decimal = Field(gt=0, max_digits=38, decimal_places=18)
    min_liquidity: Decimal = Field(gt=0, max_digits=38, decimal_places=18)
    max_spread: Decimal = Field(ge=0, le=1, max_digits=20, decimal_places=18)
    min_reward_risk: Decimal = Field(gt=0, max_digits=20, decimal_places=18)
    max_data_age_seconds: int = Field(strict=True, gt=0, le=86400)

    @field_validator("currency")
    @classmethod
    def normalize_currency(cls, value: str) -> str:
        value = value.strip().upper()
        if not value:
            raise ValueError("Currency is required.")
        return value


class RiskFacts(BaseModel):
    """Internal, backend-derived facts. Never accept this object as an API request."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    verified: StrictBool = False
    currency: str | None = None
    contract_verified: StrictBool | None = None
    maximum_loss: Decimal | None = Field(default=None, ge=0)
    projected_portfolio_exposure: Decimal | None = Field(default=None, ge=0)
    daily_loss: Decimal | None = Field(default=None, ge=0)
    projected_positions: int | None = Field(default=None, strict=True, ge=0)
    projected_concentration: Decimal | None = Field(default=None, ge=0, le=1)
    projected_leverage: Decimal | None = Field(default=None, ge=0)
    projected_correlated_exposure: Decimal | None = Field(default=None, ge=0)
    liquidity: Decimal | None = Field(default=None, ge=0)
    spread: Decimal | None = Field(default=None, ge=0, le=1)
    reward_risk: Decimal | None = Field(default=None, ge=0)
    observed_at: datetime | None = None
    duplicate: StrictBool | None = None
    paused: StrictBool | None = None


class RiskCheck(BaseModel):
    code: str
    status: Literal["pass", "fail", "unknown"]
    detail: str


class RiskAssessment(BaseModel):
    decision: Literal["blocked", "pass"]
    assessed_at: datetime
    checks: list[RiskCheck]


def assess_risk(limits: RiskLimits | None, facts: RiskFacts, now: datetime) -> RiskAssessment:
    """Evaluate every check; missing, stale or unverified inputs block the result."""
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("Assessment time must include a timezone.")
    now = now.astimezone(timezone.utc)
    checks: list[RiskCheck] = []

    def check(code: str, ok: bool | None, passed: str, failed: str) -> None:
        checks.append(RiskCheck(
            code=code, status="unknown" if ok is None else "pass" if ok else "fail",
            detail="Required data is unavailable." if ok is None else passed if ok else failed,
        ))

    check("settings", limits is not None, "Risk limits are configured.", "Risk limits are missing.")
    check("verified_data", facts.verified, "Facts are verified by the backend.", "Facts are not verified.")
    check("contract", facts.contract_verified, "Contract terms are verified.", "Contract terms are not verified.")
    check("currency", None if limits is None or facts.currency is None else facts.currency == limits.currency,
          "Currencies match.", "Fact currency differs from risk-limit currency.")
    check("pause", None if facts.paused is None else not facts.paused,
          "Emergency pause is off.", "Emergency pause is active.")
    check("duplicate", None if facts.duplicate is None else not facts.duplicate,
          "No duplicate was found.", "A duplicate was found.")

    if limits is None or facts.observed_at is None:
        fresh = None
    elif facts.observed_at.tzinfo is None or facts.observed_at.utcoffset() is None:
        fresh = False
    else:
        age = (now - facts.observed_at.astimezone(timezone.utc)).total_seconds()
        fresh = 0 <= age <= limits.max_data_age_seconds
    check("freshness", fresh, "Market data is current.", "Market data is stale, future-dated or lacks a timezone.")

    comparisons = (
        ("trade_loss", facts.maximum_loss, "max_trade_loss", "max"),
        ("portfolio_exposure", facts.projected_portfolio_exposure, "max_portfolio_exposure", "max"),
        ("daily_loss", facts.daily_loss, "max_daily_loss", "daily"),
        ("positions", facts.projected_positions, "max_positions", "max"),
        ("concentration", facts.projected_concentration, "max_concentration", "max"),
        ("leverage", facts.projected_leverage, "max_leverage", "max"),
        ("correlated_exposure", facts.projected_correlated_exposure, "max_correlated_exposure", "max"),
        ("liquidity", facts.liquidity, "min_liquidity", "min"),
        ("spread", facts.spread, "max_spread", "max"),
        ("reward_risk", facts.reward_risk, "min_reward_risk", "min"),
    )
    for code, value, limit_name, direction in comparisons:
        threshold = getattr(limits, limit_name) if limits is not None else None
        ok = None if value is None or threshold is None else (
            value >= threshold if direction == "min" else value < threshold if direction == "daily"
            else value <= threshold
        )
        check(code, ok, "Within configured limit.", "Configured limit is breached.")
    return RiskAssessment(
        decision="pass" if all(item.status == "pass" for item in checks) else "blocked",
        assessed_at=now, checks=checks,
    )
