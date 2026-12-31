import asyncio
from datetime import datetime, timezone

import httpx
import pytest

from app.agents.news import NewsClient, NewsError

NOW = datetime(2026, 1, 2, tzinfo=timezone.utc)


def test_news_validates_sources_timestamps_and_duplicates() -> None:
    xml = b"""<rss><channel>
      <item><title>Bitcoin update</title><link>https://cointelegraph.com/news/a</link>
        <pubDate>Thu, 01 Jan 2026 12:00:00 GMT</pubDate></item>
      <item><title>Bitcoin update</title><link>https://cointelegraph.com/news/b</link>
        <pubDate>Thu, 01 Jan 2026 11:00:00 GMT</pubDate></item>
      <item><title>Old update</title><link>https://cointelegraph.com/news/old</link>
        <pubDate>Mon, 01 Dec 2025 12:00:00 GMT</pubDate></item>
      <item><title>Not the source</title><link>https://example.com/news/other</link>
        <pubDate>Thu, 01 Jan 2026 12:00:00 GMT</pubDate></item>
    </channel></rss>"""

    async def run() -> None:
        def respond(request: httpx.Request) -> httpx.Response:
            if request.url.host == "www.federalreserve.gov":
                return httpx.Response(503)
            assert str(request.url) == "https://cointelegraph.com/rss"
            return httpx.Response(200, content=xml)

        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
            result = await NewsClient(http).get_news("B-BTC_USDT", NOW)
        assert len(result.evidence) == 1
        assert result.evidence[0].relevance == "asset_name_match"
        assert result.evidence[0].sentiment is None
        assert result.evidence[0].event_at is None
        assert result.payload["omitted_items"] == 3
        assert result.status == "partial"
        assert "Federal Reserve" in result.payload["feed_errors"]

    asyncio.run(run())


def test_both_sources_and_headline_tone_are_attributed() -> None:
    crypto = b"""<rss><channel>
      <item><title>Bitcoin gains</title><link>https://cointelegraph.com/news/a</link>
        <pubDate>Thu, 01 Jan 2026 12:00:00 GMT</pubDate></item>
      <item><title>Bitcoin not approved</title><link>https://cointelegraph.com/news/b</link>
        <pubDate>Thu, 01 Jan 2026 11:00:00 GMT</pubDate></item>
    </channel></rss>"""
    fed = b"""<rss><channel>
      <item><title>Federal Reserve announces meeting</title>
        <link>https://www.federalreserve.gov/newsevents/test.htm</link>
        <pubDate>Thu, 01 Jan 2026 10:00:00 GMT</pubDate></item>
    </channel></rss>"""

    async def run() -> None:
        def respond(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, content=fed if request.url.host == "www.federalreserve.gov" else crypto)

        async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as http:
            result = await NewsClient(http).get_news("B-BTC_USDT", NOW)
        assert result.status == "completed"
        assert [article.source for article in result.evidence] == [
            "Cointelegraph", "Cointelegraph", "Federal Reserve"
        ]
        assert result.evidence[0].sentiment == 1
        assert result.evidence[1].sentiment is None
        assert result.evidence[2].sentiment is None

    asyncio.run(run())


@pytest.mark.parametrize("body", [
    b"not xml",
    b'<!DOCTYPE rss [<!ENTITY x "x">]><rss><channel>&x;</channel></rss>',
    b"<other/>",
])
def test_news_rejects_malformed_and_unsafe_xml(body: bytes) -> None:
    async def run() -> None:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(lambda _: httpx.Response(200, content=body))
        ) as http:
            with pytest.raises(NewsError):
                await NewsClient(http).get_news("B-BTC_USDT", NOW)

    asyncio.run(run())


def test_news_does_not_follow_redirects() -> None:
    async def run() -> None:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(
                lambda _: httpx.Response(302, headers={"Location": "https://example.com"})
            ),
            follow_redirects=True,
        ) as http:
            with pytest.raises(NewsError, match="302"):
                await NewsClient(http).get_news("B-BTC_USDT", NOW)

    asyncio.run(run())
