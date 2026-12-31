import json
import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from app.core.auth import AuthenticatedUser, authenticated_user_id, get_current_user, require_recent_password
from app.integrations import coindcx_credentials, gemini_credentials
from app.integrations.coindcx import CoinDCXError
from app.integrations.coindcx_account import CoinDCXAccountClient

router = APIRouter(prefix="/api/v1/settings", tags=["Settings"])
logger = logging.getLogger(__name__)
User = Annotated[AuthenticatedUser, Depends(get_current_user)]


async def _storage(fn, *args):
    try:
        return await run_in_threadpool(fn, *args)
    except RuntimeError as error:
        logger.error("CoinDCX credential storage failed (%s).", type(error).__name__)
        raise HTTPException(status_code=503, detail="CoinDCX credential storage is unavailable.") from error


def _response(configured: bool) -> JSONResponse:
    return JSONResponse({"configured": configured}, headers={"Cache-Control": "no-store"})


async def _gemini_storage(fn, *args):
    try:
        return await run_in_threadpool(fn, *args)
    except RuntimeError as error:
        logger.error("Gemini credential storage failed (%s).", type(error).__name__)
        raise HTTPException(status_code=503, detail="Gemini credential storage is unavailable. Check the Supabase setup.") from error


@router.get("/gemini")
async def gemini_status(user: User) -> JSONResponse:
    return _response(await _gemini_storage(gemini_credentials.configured, authenticated_user_id(user)))


@router.put("/gemini")
async def gemini_save(request: Request, user: User) -> JSONResponse:
    require_recent_password(user)
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > 4096:
            raise HTTPException(status_code=413, detail="Credential request is too large.")
        chunks.append(chunk)
    try:
        value = json.loads(b"".join(chunks))
    except (ValueError, UnicodeDecodeError):
        raise HTTPException(status_code=422, detail="Invalid credential request.") from None
    if not isinstance(value, dict) or set(value) != {"api_key"}:
        raise HTTPException(status_code=422, detail="Provide a Gemini API key.")
    key = value["api_key"]
    if not isinstance(key, str) or not 1 <= len(key) <= 512 or any(ord(char) < 33 or ord(char) > 126 for char in key):
        raise HTTPException(status_code=422, detail="Invalid Gemini API key.")
    await _gemini_storage(gemini_credentials.save, authenticated_user_id(user), key)
    return _response(True)


@router.delete("/gemini")
async def gemini_delete(user: User) -> JSONResponse:
    require_recent_password(user)
    await _gemini_storage(gemini_credentials.delete, authenticated_user_id(user))
    return _response(False)


@router.get("/coindcx")
async def status(user: User) -> JSONResponse:
    return _response(await _storage(coindcx_credentials.credentials_configured, authenticated_user_id(user)))


@router.post("/coindcx")
async def reveal(user: User) -> JSONResponse:
    require_recent_password(user)
    credentials = await _storage(coindcx_credentials.load_credentials, authenticated_user_id(user))
    if credentials is None:
        raise HTTPException(status_code=404, detail="No CoinDCX credentials are saved.")
    return JSONResponse(
        {"api_key": credentials.key.get_secret_value(), "api_secret": credentials.secret.get_secret_value()},
        headers={"Cache-Control": "no-store"},
    )


@router.put("/coindcx")
async def save(request: Request, user: User) -> JSONResponse:
    require_recent_password(user)
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > 4096:
            raise HTTPException(status_code=413, detail="Credential request is too large.")
        chunks.append(chunk)
    try:
        value = json.loads(b"".join(chunks))
    except (ValueError, UnicodeDecodeError):
        raise HTTPException(status_code=422, detail="Invalid credential request.") from None
    if not isinstance(value, dict) or set(value) != {"api_key", "api_secret"}:
        raise HTTPException(status_code=422, detail="Provide an API key and secret.")
    key, secret = value["api_key"], value["api_secret"]
    if any(not isinstance(item, str) or not 1 <= len(item) <= 512
           or any(ord(char) < 33 or ord(char) > 126 for char in item) for item in (key, secret)):
        raise HTTPException(status_code=422, detail="Invalid API key or secret.")
    await _storage(coindcx_credentials.save_credentials, authenticated_user_id(user), key, secret)
    return _response(True)


@router.delete("/coindcx")
async def delete(user: User) -> JSONResponse:
    require_recent_password(user)
    await _storage(coindcx_credentials.delete_credentials, authenticated_user_id(user))
    return _response(False)


@router.post("/coindcx/test")
async def test_coindcx(request: Request, user: User) -> JSONResponse:
    require_recent_password(user)
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > 4096:
            raise HTTPException(status_code=413, detail="Credential request is too large.")
        chunks.append(chunk)
    try:
        value = json.loads(b"".join(chunks))
    except (ValueError, UnicodeDecodeError):
        raise HTTPException(status_code=422, detail="Invalid connection test request.") from None
    if not isinstance(value, dict) or set(value) not in (set(), {"api_key", "api_secret"}):
        raise HTTPException(status_code=422, detail="Provide both credentials or use saved credentials.")
    if value:
        key, secret = value["api_key"], value["api_secret"]
        if any(not isinstance(item, str) or not 1 <= len(item) <= 512
               or any(ord(char) < 33 or ord(char) > 126 for char in item) for item in (key, secret)):
            raise HTTPException(status_code=422, detail="Invalid API key or secret.")
    else:
        saved = await _storage(coindcx_credentials.load_credentials, authenticated_user_id(user))
        if saved is None:
            raise HTTPException(status_code=404, detail="No CoinDCX credentials are saved.")
        key, secret = saved.key.get_secret_value(), saved.secret.get_secret_value()
    account = CoinDCXAccountClient(request.app.state.http_client, key, secret)
    try:
        await account.spot_balances()
    except CoinDCXError as error:
        logger.info("CoinDCX connection test failed (%s).", type(error).__name__)
        raise HTTPException(status_code=502, detail="CoinDCX connection failed. Check the key, secret, read permission, IP allowlist and network.") from error
    return JSONResponse({"connected": True}, headers={"Cache-Control": "no-store"})
