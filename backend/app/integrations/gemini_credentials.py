"""Store per-user Gemini keys as backend-encrypted ciphertext."""
import json
from uuid import UUID, uuid4

from cryptography.fernet import InvalidToken
from pydantic import SecretStr

from app.database.supabase_http import SupabaseStorageError, get_supabase_http
from app.integrations.coindcx_credentials import _cipher


def configured(user: UUID) -> bool:
    value = get_supabase_http().request("POST", "gammahive_gemini_status", rpc=True, payload={"p_user": str(user)})
    if type(value) is not bool:
        raise SupabaseStorageError("Gemini credential status is unavailable.")
    return value


def load(user: UUID) -> SecretStr | None:
    value = get_supabase_http().request("POST", "gammahive_gemini_load", rpc=True, payload={"p_user": str(user)})
    if value is None:
        return None
    try:
        revision = UUID(value["revision"])
        decoded = json.loads(_cipher().decrypt(value["ciphertext"].encode("ascii")))
        if (not isinstance(decoded, dict) or decoded.get("user_id") != str(user) or decoded.get("revision") != str(revision)
                or decoded.get("version") != 1 or decoded.get("provider") != "gemini"
                or not isinstance(decoded.get("key"), str) or not decoded["key"]):
            raise ValueError()
        return SecretStr(decoded["key"])
    except (ValueError, KeyError, TypeError, AttributeError, UnicodeEncodeError, UnicodeDecodeError, InvalidToken):
        raise SupabaseStorageError("Gemini credentials are unavailable.") from None


def save(user: UUID, key: str) -> None:
    revision = uuid4()
    plaintext = json.dumps({"version": 1, "provider": "gemini", "user_id": str(user), "revision": str(revision),
                            "key": key}, separators=(",", ":")).encode("utf-8")
    ciphertext = _cipher().encrypt(plaintext).decode("ascii")
    get_supabase_http().request("POST", "gammahive_gemini_store", rpc=True,
                                payload={"p_user": str(user), "p_ciphertext": ciphertext, "p_revision": str(revision)})


def delete(user: UUID) -> None:
    get_supabase_http().request("POST", "gammahive_gemini_delete", rpc=True, payload={"p_user": str(user)})
