import httpx
import pytest

from app.core.config import Settings
from app.database.supabase_http import SupabaseHTTP, SupabaseStorageError


def test_secret_is_server_only_and_requests_use_https() -> None:
    requests = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json=[{"id": 1}])

    client = SupabaseHTTP("https://project.supabase.co", "sb_secret_private", httpx.MockTransport(handler))
    try:
        assert client.request("GET", "trading_sessions", params={"user_id": "eq.user"}) == [{"id": 1}]
        assert requests[0].url.scheme == "https"
        assert requests[0].url.path == "/rest/v1/trading_sessions"
        assert requests[0].headers["apikey"] == "sb_secret_private"
        assert "authorization" not in requests[0].headers
        assert "sb_secret_private" not in repr(Settings(supabase_secret_key="sb_secret_private", _env_file=None))
    finally:
        client.close()


@pytest.mark.parametrize("url", [
    "http://project.supabase.co",
    "https://user:pass@project.supabase.co",
    "https://project.supabase.co/path",
    "https://project.supabase.co?redirect=x",
])
def test_rejects_unsafe_project_origins(url: str) -> None:
    with pytest.raises(ValueError):
        SupabaseHTTP(url, "secret")


def test_invalid_operation_cannot_redirect_secret() -> None:
    client = SupabaseHTTP("https://project.supabase.co", "secret", httpx.MockTransport(lambda _: httpx.Response(200)))
    try:
        for resource in ("../other", "https://other.example", "table?x=1", "rpc/function"):
            with pytest.raises(ValueError):
                client.request("GET", resource)
        with pytest.raises(ValueError):
            client.request("GET", "function", rpc=True)
    finally:
        client.close()


@pytest.mark.parametrize("response", [
    httpx.Response(403, text="private database details"),
    httpx.Response(302, headers={"Location": "https://other.example"}),
    httpx.Response(200, text="not JSON"),
])
def test_response_errors_do_not_expose_data(response: httpx.Response) -> None:
    client = SupabaseHTTP("https://project.supabase.co", "secret", httpx.MockTransport(lambda _: response))
    try:
        with pytest.raises(SupabaseStorageError) as error:
            client.request("GET", "trading_sessions")
        assert "private database details" not in str(error.value)
    finally:
        client.close()


def test_network_errors_do_not_expose_request_details() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("sensitive connection details", request=request)

    client = SupabaseHTTP("https://project.supabase.co", "secret", httpx.MockTransport(handler))
    try:
        with pytest.raises(SupabaseStorageError, match="connection failed") as error:
            client.request("GET", "trading_sessions")
        assert "sensitive" not in str(error.value)
    finally:
        client.close()
