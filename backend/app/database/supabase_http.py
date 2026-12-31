"""Server-only transport for the Supabase Data API.

The storage implementation must enforce user ownership on every operation:
the secret key grants the service role and bypasses row-level security.
"""
from functools import lru_cache
import re
from urllib.parse import urlsplit

import httpx

from app.core.config import get_settings
from sqlalchemy.engine import Engine

_RESOURCE = re.compile(r"^[a-z][a-z0-9_]*$")


class SupabaseStorageError(RuntimeError):
    """A storage request failed without exposing credentials or response data."""


class SupabaseConflict(SupabaseStorageError):
    """A unique constraint rejected an entire request."""


def use_supabase_http(engine: Engine | None) -> bool:
    return engine is None and get_settings().uses_supabase_https


def rows(value: object) -> list[dict]:
    if not isinstance(value, list) or not all(isinstance(item, dict) for item in value):
        raise SupabaseStorageError("Supabase storage returned an unexpected response.")
    return value


class SupabaseHTTP:
    def __init__(self, url: str, secret: str, transport: httpx.BaseTransport | None = None) -> None:
        parsed = urlsplit(url)
        if (parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password
                or parsed.path not in ("", "/") or parsed.query or parsed.fragment):
            raise ValueError("SUPABASE_URL must be an HTTPS project origin.")
        if not secret:
            raise ValueError("SUPABASE_SECRET_KEY must be configured.")
        self._client = httpx.Client(
            base_url=f"{url.rstrip('/')}/rest/v1/",
            headers={"apikey": secret},
            timeout=10.0,
            follow_redirects=False,
            transport=transport,
        )

    def close(self) -> None:
        self._client.close()

    def request(
        self,
        method: str,
        resource: str,
        *,
        params: dict[str, str] | None = None,
        payload: object = None,
        prefer: str | None = None,
        rpc: bool = False,
    ) -> object:
        if method not in {"GET", "POST", "PATCH", "DELETE"} or not _RESOURCE.fullmatch(resource):
            raise ValueError("Invalid Supabase storage operation.")
        if rpc and method != "POST":
            raise ValueError("Supabase functions require POST.")
        path = f"rpc/{resource}" if rpc else resource
        headers = {"Prefer": prefer} if prefer else None
        try:
            response = self._client.request(method, path, params=params, json=payload, headers=headers)
        except httpx.RequestError:
            raise SupabaseStorageError("Supabase storage connection failed.") from None
        if not response.is_success:
            if response.status_code == 409:
                try:
                    error = response.json()
                except ValueError:
                    error = None
                if isinstance(error, dict) and error.get("code") == "23505":
                    raise SupabaseConflict("Supabase storage rejected a duplicate record.")
            raise SupabaseStorageError(f"Supabase storage request failed (HTTP {response.status_code}).")
        if response.status_code == 204 or not response.content:
            return None
        try:
            return response.json()
        except ValueError:
            raise SupabaseStorageError("Supabase storage returned invalid JSON.") from None


@lru_cache
def get_supabase_http() -> SupabaseHTTP:
    settings = get_settings()
    if settings.supabase_url is None or settings.supabase_secret_key is None:
        raise SupabaseStorageError("SUPABASE_URL and SUPABASE_SECRET_KEY must be configured.")
    return SupabaseHTTP(str(settings.supabase_url), settings.supabase_secret_key.get_secret_value())
