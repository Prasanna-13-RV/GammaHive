import asyncio
import re
import time
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import httpx
from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException
from pydantic import BaseModel, Field
from xml.etree.ElementTree import Element, ParseError

FEED_URL = "https://cointelegraph.com/rss"
FED_FEED_URL = "https://www.federalreserve.gov/feeds/press_all.xml"
FEEDS = {
    "Cointelegraph": (FEED_URL, "cointelegraph.com"),
    "Federal Reserve": (FED_FEED_URL, "www.federalreserve.gov"),
}
MAX_FEED_BYTES = 1_000_000
SYMBOL_NAMES = {
    "BTC": "bitcoin", "ETH": "ethereum", "SOL": "solana", "XRP": "ripple", "DOGE": "dogecoin", "BNB": "binance coin",
    "ADA": "cardano", "AVAX": "avalanche", "LINK": "chainlink", "DOT": "polkadot", "LTC": "litecoin", "TRX": "tron",
    "TON": "toncoin", "SUI": "sui network", "ATOM": "cosmos", "NEAR": "near protocol", "APT": "aptos",
    "ARB": "arbitrum", "OP": "optimism", "INJ": "injective", "SHIB": "shiba inu", "PEPE": "pepe coin",
    "UNI": "uniswap", "AAVE": "aave", "FIL": "filecoin", "XLM": "stellar", "BCH": "bitcoin cash", "ETC": "ethereum classic",
}
POSITIVE_WORDS = {"approval", "approved", "gain", "gains", "growth", "rally", "rises", "surge"}
NEGATIVE_WORDS = {"ban", "banned", "crash", "decline", "drops", "fraud", "loss", "losses"}
NEGATIONS = {
    "no", "not", "never", "without", "denies", "denied", "cannot",
    "isn", "doesn", "didn", "wasn", "weren", "won", "hasn", "hadn", "couldn", "wouldn", "shouldn",
}


class NewsError(Exception):
    pass


class NewsArticle(BaseModel):
    title: str = Field(max_length=400)
    url: str
    published_at: datetime
    event_at: datetime | None = None
    retrieved_at: datetime
    source: str = "Cointelegraph"
    relevance: str
    sentiment: float | None = Field(default=None, ge=-1, le=1)


class NewsMessage(BaseModel):
    message_id: UUID
    conversation_id: UUID
    task_id: UUID
    sender_agent: str = "news"
    receiver_agent: str = "orchestrator"
    instrument: str
    message_type: str = "analysis"
    timestamp: datetime
    evidence: list[NewsArticle]
    data_source: str = "Cointelegraph and Federal Reserve RSS"
    confidence: float | None = None
    payload: dict[str, str | int]
    status: str = "completed"


class NewsClient:
    def __init__(self, http_client: httpx.AsyncClient) -> None:
        self._http_client = http_client
        self._cache: dict[str, tuple[float, Element]] = {}

    async def _fetch_feed(self, url: str) -> Element:
        cached = self._cache.get(url)
        if cached and time.monotonic() - cached[0] < 120:  # many coins in one cycle share the same two feeds
            return cached[1]
        root = await self._fetch_feed_uncached(url)
        self._cache[url] = (time.monotonic(), root)
        return root

    async def _fetch_feed_uncached(self, url: str) -> Element:
        try:
            async with self._http_client.stream(
                "GET", url, timeout=httpx.Timeout(8, connect=3), follow_redirects=False
            ) as response:
                if response.status_code != 200:
                    raise NewsError(f"News feed returned HTTP {response.status_code}.")
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    body.extend(chunk)
                    if len(body) > MAX_FEED_BYTES:
                        raise NewsError("News feed exceeded the size limit.")
        except httpx.TimeoutException as error:
            raise NewsError("News feed timed out.") from error
        except httpx.RequestError as error:
            raise NewsError("News feed is unavailable.") from error

        try:
            root = ElementTree.fromstring(body)
        except (ParseError, DefusedXmlException, ValueError) as error:
            raise NewsError("News feed returned invalid XML.") from error
        if root.tag != "rss" or root.find("channel") is None:
            raise NewsError("News feed returned an unexpected format.")
        return root

    async def get_news(self, pair: str, now: datetime) -> NewsMessage:
        results = await asyncio.gather(
            *(self._fetch_feed(url) for url, _ in FEEDS.values()), return_exceptions=True
        )
        failed: list[str] = []
        valid: list[tuple[str, str, Element]] = []
        for (source, (_, host)), result in zip(FEEDS.items(), results):
            if isinstance(result, NewsError):
                failed.append(f"{source}: {result}")
            elif isinstance(result, BaseException):
                raise result
            else:
                valid.append((source, host, result))
        if not valid:
            raise NewsError("; ".join(failed))

        symbol = pair.split("-", 1)[1].split("_", 1)[0].upper()
        # Many small coins use ordinary words as tickers (HOME, CAP, STAR, M, C). Unless it is a well-known
        # coin, require the ticker in capitals so "home" or "cap" in a headline is not read as the coin.
        name = SYMBOL_NAMES.get(symbol)
        pattern = re.compile(r"\b(?:" + "|".join(re.escape(t) for t in ([symbol, name] if name else [])) + r")\b", re.I) if name \
            else re.compile(r"(?<![A-Za-z0-9])" + re.escape(symbol) + r"(?![A-Za-z0-9])") if len(symbol) >= 2 else re.compile(r"(?!x)x")
        seen_urls: set[str] = set()
        seen_titles: set[str] = set()
        articles: list[NewsArticle] = []
        omitted = 0
        for source, host, root in valid:
            for item in root.findall("./channel/item"):
                title = " ".join((item.findtext("title") or "").split())
                link = (item.findtext("link") or "").strip()
                try:
                    url = urlsplit(link)
                    published = parsedate_to_datetime(item.findtext("pubDate") or "")
                except (TypeError, ValueError):
                    omitted += 1
                    continue
                if (
                    not title or len(title) > 400 or url.scheme != "https"
                    or url.hostname != host or url.username or url.password
                    or published.tzinfo is None
                ):
                    omitted += 1
                    continue
                published = published.astimezone(timezone.utc)
                if published > now or published < now - timedelta(hours=72):
                    omitted += 1
                    continue
                normalized = title.casefold()
                if link in seen_urls or normalized in seen_titles:
                    omitted += 1
                    continue
                seen_urls.add(link)
                seen_titles.add(normalized)
                words = set(re.findall(r"[a-z]+", title.casefold()))
                positive, negative = bool(words & POSITIVE_WORDS), bool(words & NEGATIVE_WORDS)
                score = None
                if not words & NEGATIONS and positive != negative:
                    score = 1.0 if positive else -1.0
                articles.append(NewsArticle(
                    title=title, url=link, published_at=published, retrieved_at=now,
                    source=source, sentiment=score,
                    relevance="asset_name_match" if pattern.search(title) else "unassessed",
                ))
        articles.sort(key=lambda article: article.published_at, reverse=True)
        return NewsMessage(
            message_id=uuid4(), conversation_id=uuid4(), task_id=uuid4(), instrument=pair,
            timestamp=now, evidence=articles[:15], status="partial" if failed else "completed",
            payload={
                "summary": "Headline keyword tone is a rough heuristic, not verified market sentiment.",
                "coverage": "Two feeds are not comprehensive news or macroeconomic coverage; event times are unassessed.",
                "omitted_items": omitted,
                "feed_errors": "; ".join(failed),
            },
        )
