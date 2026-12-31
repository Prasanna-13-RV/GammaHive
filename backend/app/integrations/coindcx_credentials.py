"""Encrypt per-user CoinDCX credentials before sending them to Supabase."""
from dataclasses import dataclass
import json
from uuid import UUID, uuid4

import httpx
from cryptography.fernet import Fernet, InvalidToken
from pydantic import SecretStr
from starlette.concurrency import run_in_threadpool

from app.core.config import get_settings
from app.database.supabase_http import SupabaseStorageError, get_supabase_http
from app.integrations.coindcx_account import CoinDCXAccountClient


@dataclass(frozen=True)
class CoinDCXCredentials:
    key: SecretStr
    secret: SecretStr
    revision: UUID


def _cipher() -> Fernet:
    key = get_settings().coindcx_encryption_key
    if key is None:
        raise SupabaseStorageError("CoinDCX encryption key is not configured.")
    try:
        return Fernet(key.get_secret_value().encode("ascii"))
    except (ValueError, UnicodeEncodeError):
        raise SupabaseStorageError("CoinDCX encryption key is invalid.") from None


def load_credentials(user_id: UUID) -> CoinDCXCredentials | None:
    value = get_supabase_http().request("POST", "gammahive_coindcx_load", rpc=True,
                                        payload={"p_user": str(user_id)})
    if value is None:
        return None
    if not isinstance(value, dict) or not isinstance(value.get("ciphertext"), str):
        raise SupabaseStorageError("CoinDCX credentials are unavailable.")
    try:
        revision = UUID(value["revision"])
        plaintext = _cipher().decrypt(value["ciphertext"].encode("ascii"))
        decoded = json.loads(plaintext)
    except (ValueError, KeyError, TypeError, UnicodeEncodeError, UnicodeDecodeError, InvalidToken):
        raise SupabaseStorageError("CoinDCX credentials are unavailable.") from None
    if (not isinstance(decoded, dict) or decoded.get("user_id") != str(user_id)
            or decoded.get("revision") != str(revision) or decoded.get("version") != 1
            or not isinstance(decoded.get("key"), str) or not decoded["key"]
            or not isinstance(decoded.get("secret"), str) or not decoded["secret"]):
        raise SupabaseStorageError("CoinDCX credentials are unavailable.") from None
    return CoinDCXCredentials(SecretStr(decoded["key"]), SecretStr(decoded["secret"]), revision)


def credentials_configured(user_id: UUID) -> bool:
    value = get_supabase_http().request("POST", "gammahive_coindcx_status", rpc=True,
                                        payload={"p_user": str(user_id)})
    if type(value) is not bool:
        raise SupabaseStorageError("CoinDCX credential status is unavailable.")
    return value


def save_credentials(user_id: UUID, key: str, secret: str) -> None:
    revision = uuid4()
    plaintext = json.dumps({"version": 1, "user_id": str(user_id), "revision": str(revision),
                            "key": key, "secret": secret}, separators=(",", ":")).encode("utf-8")
    ciphertext = _cipher().encrypt(plaintext).decode("ascii")
    get_supabase_http().request("POST", "gammahive_coindcx_store", rpc=True,
                                payload={"p_user": str(user_id), "p_ciphertext": ciphertext,
                                         "p_revision": str(revision)})


def delete_credentials(user_id: UUID) -> None:
    get_supabase_http().request("POST", "gammahive_coindcx_delete", rpc=True,
                                payload={"p_user": str(user_id)})


async def account_for_user(http: httpx.AsyncClient, user_id: UUID) -> CoinDCXAccountClient:
    credentials = await run_in_threadpool(load_credentials, user_id)
    if credentials is None:
        return CoinDCXAccountClient(http, None, None)
    return CoinDCXAccountClient(http, credentials.key.get_secret_value(),
                                credentials.secret.get_secret_value(), credentials.revision)
