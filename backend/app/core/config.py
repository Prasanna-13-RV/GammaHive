from functools import lru_cache
from pathlib import Path

from pydantic import AnyHttpUrl, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _normalize_database_url(value: str | None) -> str | None:
    if value is None:
        return None
    if value.startswith("postgres://"):
        return value.replace("postgres://", "postgresql+psycopg://", 1)
    if value.startswith("postgresql://"):
        return value.replace("postgresql://", "postgresql+psycopg://", 1)
    return value


class Settings(BaseSettings):
    app_env: str = "development"
    supabase_url: AnyHttpUrl | None = None
    supabase_secret_key: SecretStr | None = None
    supabase_jwks_url: AnyHttpUrl | None = None
    supabase_jwt_audience: str = "authenticated"
    supabase_jwt_secret: str | None = None
    # "supabase" uses DATABASE_URL; "supabase_https" uses the Data API.
    database_provider: str = "supabase"
    database_url: str | None = None
    local_database_url: str | None = None
    coindcx_encryption_key: SecretStr | None = None
    # Background loop that runs AI paper-trading sessions (set SESSION_RUNNER_ENABLED=0 to disable).
    session_runner_enabled: bool = True
    # CLI login belongs to the backend host, not to an application user.
    allow_shared_cli_providers: bool = False
    # Real-money futures orders. OFF by default; even when ON every order needs your explicit approval.
    live_trading_enabled: bool = False
    live_max_margin_usdt: float = 50.0      # largest margin per order, in USDT-equivalent
    live_max_leverage: float = 3.0
    live_allow_cross_margin: bool = False   # cross margin can put your whole USDT futures wallet at risk: opt in on purpose
    live_ticket_ttl_minutes: int = 10
    live_max_price_drift_pct: float = 0.5   # refuse to place a market order if price moved more than this since you reviewed it
    cors_origins: str = "http://localhost:3000"

    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[3] / ".env",
        env_ignore_empty=True,
        extra="ignore",
    )

    @field_validator("database_url")
    @classmethod
    def normalize_database_url(cls, value: str | None) -> str | None:
        return _normalize_database_url(value)

    @model_validator(mode="after")
    def select_database(self) -> "Settings":
        if not self.uses_supabase_database:
            self.database_url = _normalize_database_url(self.local_database_url)
        return self

    @property
    def uses_supabase_database(self) -> bool:
        return self.database_provider.strip().lower() in {"supabase", "supabase_https"}

    @property
    def uses_supabase_https(self) -> bool:
        return self.database_provider.strip().lower() == "supabase_https"

    @property
    def jwt_issuer(self) -> str:
        if self.supabase_url is None:
            raise RuntimeError("SUPABASE_URL must be configured to verify access tokens.")
        return f"{str(self.supabase_url).rstrip('/')}/auth/v1"

    @property
    def jwt_jwks_url(self) -> str:
        if self.supabase_jwks_url is not None:
            return str(self.supabase_jwks_url)
        if self.supabase_url is None:
            raise RuntimeError("SUPABASE_URL must be configured to resolve signing keys.")
        return f"{str(self.supabase_url).rstrip('/')}/auth/v1/.well-known/jwks.json"

    @property
    def cors_origin_list(self) -> list[str]:
        origins = [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]
        return origins or ["http://localhost:3000"]


@lru_cache
def get_settings() -> Settings:
    return Settings()
