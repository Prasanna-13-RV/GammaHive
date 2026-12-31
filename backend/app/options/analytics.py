import math
from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

SECONDS_PER_YEAR = 365 * 24 * 60 * 60


class ManualOptionInput(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    instrument: str = Field(min_length=1, max_length=80)
    underlying: str = Field(min_length=1, max_length=30)
    quote_currency: str = Field(min_length=1, max_length=20)
    option_type: Literal["call", "put"]
    exercise_style: Literal["european"]
    settlement: Literal["cash_linear"]
    expiry: datetime
    observed_at: datetime
    underlying_price: float = Field(ge=1e-12, le=1e12)
    strike: float = Field(ge=1e-12, le=1e12)
    implied_volatility: float = Field(ge=1e-6, le=5)
    risk_free_rate: float = Field(ge=-1, le=1)
    continuous_yield: float = Field(ge=-1, le=1)
    contract_multiplier: float = Field(gt=0, le=1e9)

    @field_validator("instrument", "underlying", "quote_currency")
    @classmethod
    def require_nonblank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Value must not be blank.")
        return value

    @field_validator("expiry", "observed_at")
    @classmethod
    def require_timezone(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("A timezone is required.")
        return value.astimezone(timezone.utc)


class OptionAnalytics(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    input: ManualOptionInput
    model: Literal["black_scholes_merton"] = "black_scholes_merton"
    valuation_time: datetime
    snapshot_age_seconds: float
    stale: bool
    theoretical_price_per_unit: float
    theoretical_price_per_contract: float
    delta_per_unit: float
    gamma_per_unit: float
    vega_per_volatility_point: float
    theta_per_calendar_day: float
    assumptions: list[str]


class OptionDataError(ValueError):
    pass


def calculate_option(data: ManualOptionInput, now: datetime) -> OptionAnalytics:
    if now.tzinfo is None or now.utcoffset() is None:
        raise OptionDataError("Current time must include a timezone.")
    now = now.astimezone(timezone.utc)
    if data.observed_at > now:
        raise OptionDataError("The observation time cannot be in the future.")
    if data.expiry <= now:
        raise OptionDataError("The option has expired; theoretical Greeks are unavailable.")
    years = (data.expiry - data.observed_at).total_seconds() / SECONDS_PER_YEAR
    if years <= 0 or years > 5:
        raise OptionDataError("Time from observation to expiry must be within five years.")

    s, k = data.underlying_price, data.strike
    volatility, r, q = data.implied_volatility, data.risk_free_rate, data.continuous_yield
    root_t = math.sqrt(years)
    d1 = (math.log(s / k) + (r - q + volatility * volatility / 2) * years) / (volatility * root_t)
    d2 = d1 - volatility * root_t
    cdf = lambda x: 0.5 * math.erfc(-x / math.sqrt(2))
    density = math.exp(-0.5 * d1 * d1) / math.sqrt(2 * math.pi)
    spot_discount, strike_discount = math.exp(-q * years), math.exp(-r * years)
    if data.option_type == "call":
        price = s * spot_discount * cdf(d1) - k * strike_discount * cdf(d2)
        delta = spot_discount * cdf(d1)
        annual_theta = (
            -s * spot_discount * density * volatility / (2 * root_t)
            - r * k * strike_discount * cdf(d2)
            + q * s * spot_discount * cdf(d1)
        )
    else:
        price = k * strike_discount * cdf(-d2) - s * spot_discount * cdf(-d1)
        delta = spot_discount * (cdf(d1) - 1)
        annual_theta = (
            -s * spot_discount * density * volatility / (2 * root_t)
            + r * k * strike_discount * cdf(-d2)
            - q * s * spot_discount * cdf(-d1)
        )

    age = (now - data.observed_at).total_seconds()
    return OptionAnalytics(
        input=data, valuation_time=data.observed_at, snapshot_age_seconds=age,
        stale=age > 300,
        theoretical_price_per_unit=price,
        theoretical_price_per_contract=price * data.contract_multiplier,
        delta_per_unit=delta, gamma_per_unit=spot_discount * density / (s * volatility * root_t),
        vega_per_volatility_point=s * spot_discount * density * root_t / 100,
        theta_per_calendar_day=annual_theta / 365,
        assumptions=[
            "All inputs, including contract terms and volatility, are manually supplied and unverified.",
            "European cash-linear payoff, constant volatility and rates; values are theoretical, not exchange quotes.",
            "Vega is per one percentage-point volatility change; theta is per calendar day; Greeks are per underlying unit.",
            "No fees, bid-ask spread, liquidity, funding changes, or execution are modeled.",
        ],
    )
