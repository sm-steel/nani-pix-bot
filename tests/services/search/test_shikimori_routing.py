import httpx
import pytest

from nani_pix_bot.services.search import shikimori
from nani_pix_bot.services.search.shikimori_routing import ShikimoriProxyClient

PRIMARY = "http://example-user:example-password@primary.example:8888"
FALLBACK = "http://example-user:example-password@fallback.example:8888"
SCREENSHOT = "https://shikimori.io/screenshot.jpg"


@pytest.mark.parametrize("operation", ["search", "screenshot"])
async def test_transport_failure_replays_the_request_through_fallback(
    monkeypatch: pytest.MonkeyPatch, operation: str
) -> None:
    calls: list[tuple[httpx.AsyncHTTPTransport, str, bytes]] = []

    async def proxy_request(
        transport: httpx.AsyncHTTPTransport, request: httpx.Request
    ) -> httpx.Response:
        assert request.extensions["timeout"]["connect"] == 5
        assert request.url.scheme == "https"
        assert "Proxy-Authorization" not in request.headers
        calls.append((transport, request.method, await request.aread()))
        if len(calls) == 1:
            raise httpx.ConnectTimeout("transport detail")
        if operation == "search":
            return httpx.Response(200, json={"data": {"animes": [{"id": "1", "name": "Test"}]}})
        return httpx.Response(200, content=b"image")

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", proxy_request)
    async with ShikimoriProxyClient(PRIMARY, FALLBACK) as client:
        if operation == "search":
            assert (await shikimori.search(client, "Test"))[0].shikimori_id == 1
        else:
            assert (await client.get(SCREENSHOT)).content == b"image"

    assert len(calls) == 2
    assert calls[0][0] is not calls[1][0]
    assert calls[0][1:] == calls[1][1:]


@pytest.mark.parametrize("status", [200, 429, 503])
async def test_primary_http_response_does_not_trigger_fallback(
    monkeypatch: pytest.MonkeyPatch, status: int
) -> None:
    calls = 0

    async def proxy_request(_transport, _request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(status)

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", proxy_request)
    async with ShikimoriProxyClient(PRIMARY, FALLBACK) as client:
        assert (await client.get(SCREENSHOT)).status_code == status
    assert calls == 1


@pytest.mark.parametrize(("fallback", "expected_attempts"), [(None, 1), (FALLBACK, 2)])
async def test_failed_proxy_attempts_redact_details_and_never_go_direct(
    monkeypatch: pytest.MonkeyPatch, fallback: str | None, expected_attempts: int, log_records
) -> None:
    attempts = 0

    async def proxy_request(_transport, _request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        raise httpx.ProxyError(f"transport detail {PRIMARY}")

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", proxy_request)
    async with ShikimoriProxyClient(PRIMARY, fallback) as client:
        with pytest.raises(
            httpx.ProxyError, match=r"^shikimori \w+ proxy transport failed$"
        ) as exc:
            await client.get(SCREENSHOT)
        with pytest.raises(httpx.UnsupportedProtocol, match="require https"):
            await client.get("http://shikimori.io/screenshot.jpg")
    assert attempts == expected_attempts
    assert "example-password" not in str(exc.value)
    assert all("example-password" not in record.message for record in log_records)
