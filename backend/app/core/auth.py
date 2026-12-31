from functools import lru_cache
import time
from typing import Annotated, Any
from uuid import UUID

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWKClient
from jwt.exceptions import InvalidTokenError, PyJWKClientConnectionError, PyJWKClientError
from pydantic import BaseModel

from app.core.config import get_settings
from app.database.local import ensure_local_user

bearer_scheme = HTTPBearer(auto_error=False)


@lru_cache(maxsize=4)
def _jwks_client(url: str) -> PyJWKClient:
    # One client per process: it caches the signing keys, so requests do not re-download them from Supabase.
    return PyJWKClient(url, timeout=5, cache_keys=True, lifespan=3600)


class AuthenticatedUser(BaseModel):
    id: str
    email: str | None = None
    password_authenticated_at: int | None = None


def require_recent_password(user: AuthenticatedUser) -> None:
    now = time.time()
    authenticated_at = user.password_authenticated_at
    if authenticated_at is None or authenticated_at > now + 30 or now - authenticated_at > 300:
        raise HTTPException(status_code=403, detail="Verify your password again before changing exchange credentials.")


def authenticated_user_id(user: AuthenticatedUser) -> UUID:
    try:
        return UUID(user.id)
    except ValueError as error:
        raise HTTPException(status_code=401, detail="Invalid authenticated user identifier.") from error


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Valid Supabase authentication is required.",
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer_scheme)],
) -> AuthenticatedUser:
    if credentials is None:
        raise _unauthorized()

    settings = get_settings()
    if settings.supabase_url is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Supabase authentication is not configured.",
        )
    token = credentials.credentials
    try:
        header = jwt.get_unverified_header(token)
        algorithm = header.get("alg")
        common_options: dict[str, Any] = {
            "audience": settings.supabase_jwt_audience,
            "issuer": settings.jwt_issuer,
            "algorithms": [],
        }
        if algorithm == "HS256":
            if not settings.supabase_jwt_secret:
                raise _unauthorized()
            common_options["algorithms"] = ["HS256"]
            claims = jwt.decode(token, settings.supabase_jwt_secret, **common_options)
        elif algorithm in {"ES256", "RS256", "EdDSA"}:
            common_options["algorithms"] = [algorithm]
            signing_key = _jwks_client(settings.jwt_jwks_url).get_signing_key_from_jwt(token)
            claims = jwt.decode(token, signing_key.key, **common_options)
        else:
            raise _unauthorized()
    except PyJWKClientConnectionError as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Supabase signing keys are temporarily unavailable.",
        ) from error
    except (InvalidTokenError, PyJWKClientError) as error:
        raise _unauthorized() from error

    subject = claims.get("sub")
    if not isinstance(subject, str) or not subject:
        raise _unauthorized()
    email = claims.get("email")
    amr = claims.get("amr")
    password_times = [
        item["timestamp"] for item in amr
        if isinstance(item, dict) and item.get("method") == "password"
        and type(item.get("timestamp")) is int
    ] if isinstance(amr, list) else []
    user = AuthenticatedUser(id=subject, email=email if isinstance(email, str) else None,
                             password_authenticated_at=max(password_times) if password_times else None)
    try:
        ensure_local_user(UUID(subject), user.email)
    except ValueError:
        pass
    return user
