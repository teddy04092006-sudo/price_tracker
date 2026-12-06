"""Fetch backends. All expose:  `await fetcher.get_json(url, params) -> Any`  and  `await fetcher.aclose()`.

* HttpxFetcher        - production path: async HTTP, UA rotation, proxy round-robin, jittered delays,
                        exponential backoff on 429/5xx/timeouts/bot-challenge pages.
* PlaywrightFetcher   - headless-browser fallback for JS-rendered pages (optional dependency).
* InProcessMockFetcher- calls the mock engine directly (no network): offline demos and tests.
"""
from __future__ import annotations

import asyncio
import itertools
import json
import logging
import random
import re
from typing import Any, Protocol, Sequence
from urllib.parse import urlparse

from scraper.mock_engine import MockMarket, build_item_payload, build_reviews_payload
from scraper.retry import NotFoundError, RetryableError, retry_async
from scraper.user_agents import browser_headers, random_user_agent

log = logging.getLogger(__name__)
RETRYABLE_STATUS = {408, 425, 429, 500, 502, 503, 504}


class Fetcher(Protocol):
    async def get_json(self, url: str, params: dict | None = None) -> Any: ...
    async def aclose(self) -> None: ...


def _retry_after(value: str | None) -> float | None:
    try:
        return float(value) if value else None
    except ValueError:
        return None  # HTTP-date form is ignored; backoff still applies


class HttpxFetcher:
    def __init__(self, *, timeout: float = 10.0, retries: int = 4, base_delay: float = 0.5,
                 max_delay: float = 30.0, proxies: Sequence[str] = (),
                 politeness: tuple[float, float] = (0.0, 0.0)) -> None:
        import httpx  # lazy: keeps the rest of the package importable without httpx

        self._httpx = httpx
        self._clients = [httpx.AsyncClient(timeout=timeout, follow_redirects=True, proxy=p)
                         for p in (list(proxies) or [None])]
        self._cycle = itertools.cycle(self._clients)  # round-robin across proxies
        self._retries, self._base, self._max = retries, base_delay, max_delay
        self._politeness = politeness

    async def get_json(self, url: str, params: dict | None = None) -> Any:
        httpx = self._httpx

        async def _once() -> Any:
            lo, hi = self._politeness
            if hi > 0:
                await asyncio.sleep(random.uniform(lo, hi))  # human-like pacing
            client = next(self._cycle)
            try:
                resp = await client.get(url, params=params, headers=browser_headers())
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                raise RetryableError(f"{type(exc).__name__}: {exc}") from exc
            if resp.status_code in RETRYABLE_STATUS:
                raise RetryableError(f"HTTP {resp.status_code}", _retry_after(resp.headers.get("Retry-After")))
            if resp.status_code == 404:
                raise NotFoundError(url)
            resp.raise_for_status()
            try:
                return resp.json()
            except ValueError as exc:  # HTML captcha / block page served with 200
                raise RetryableError("non-JSON response (possible bot challenge)") from exc

        return await retry_async(_once, retries=self._retries, base_delay=self._base, max_delay=self._max)

    async def aclose(self) -> None:
        await asyncio.gather(*(c.aclose() for c in self._clients))


class PlaywrightFetcher:
    """Headless Chromium for pages that need JS. `pip install playwright && playwright install chromium`.

    A fresh context (random UA, vi-VN locale) is created per request; 403/429 are retried with backoff.
    """

    def __init__(self, *, headless: bool = True, retries: int = 3, base_delay: float = 1.0,
                 max_delay: float = 30.0, proxy: str | None = None, timeout_ms: int = 20000) -> None:
        self._headless, self._proxy, self._timeout = headless, proxy, timeout_ms
        self._retries, self._base, self._max = retries, base_delay, max_delay
        self._pw = self._browser = None

    async def _ensure(self) -> None:
        if self._browser is None:
            from playwright.async_api import async_playwright  # lazy import

            self._pw = await async_playwright().start()
            launch = {"headless": self._headless}
            if self._proxy:
                launch["proxy"] = {"server": self._proxy}
            self._browser = await self._pw.chromium.launch(**launch)

    async def get_html(self, url: str) -> str:
        await self._ensure()

        async def _once() -> str:
            ctx = await self._browser.new_context(user_agent=random_user_agent(), locale="vi-VN")
            try:
                page = await ctx.new_page()
                try:
                    resp = await page.goto(url, wait_until="domcontentloaded", timeout=self._timeout)
                except Exception as exc:  # playwright TimeoutError / network errors
                    raise RetryableError(f"{type(exc).__name__}: {exc}") from exc
                status = resp.status if resp else 0
                if status in RETRYABLE_STATUS or status == 403:
                    raise RetryableError(f"HTTP {status}")
                if status == 404:
                    raise NotFoundError(url)
                return await page.content()
            finally:
                await ctx.close()

        return await retry_async(_once, retries=self._retries, base_delay=self._base, max_delay=self._max)

    async def get_json(self, url: str, params: dict | None = None) -> Any:
        if params:
            from urllib.parse import urlencode
            url = f"{url}{'&' if '?' in url else '?'}{urlencode(params)}"
        html = await self.get_html(url)
        m = re.search(r"<pre[^>]*>(.*?)</pre>|<body[^>]*>(.*?)</body>", html, re.S)
        text = next((g for g in (m.groups() if m else ()) if g), "").strip()
        try:
            return json.loads(text)
        except ValueError as exc:
            raise RetryableError("page is not JSON (possible bot challenge)") from exc

    async def aclose(self) -> None:
        if self._browser:
            await self._browser.close()
        if self._pw:
            await self._pw.stop()


class InProcessMockFetcher:
    """Serves mock-storefront responses without any network. Optional random failures exercise retry."""

    _ROUTE = re.compile(r"/mock/items/([^/]+)(/reviews)?")

    def __init__(self, market: MockMarket, *, failure_rate: float = 0.0, retries: int = 4,
                 base_delay: float = 0.0, rng: random.Random | None = None, sleep=asyncio.sleep) -> None:
        self._market = market
        self._specs = {s.item_id: s for s in market.listings()}
        self._failure_rate, self._retries, self._base = failure_rate, retries, base_delay
        self._rng, self._sleep = rng or random.Random(0), sleep

    def _serve(self, url: str, params: dict) -> Any:
        m = self._ROUTE.fullmatch(urlparse(url).path)
        spec = self._specs.get(m.group(1)) if m else None
        if spec is None:
            raise NotFoundError(url)
        if m.group(2):
            return build_reviews_payload(spec, self._market.reviews(spec, count=60),
                                         int(params.get("page", 1)), int(params.get("limit", 20)))
        return build_item_payload(spec, self._market.live_quote(spec))

    async def get_json(self, url: str, params: dict | None = None) -> Any:
        async def _once() -> Any:
            if self._failure_rate and self._rng.random() < self._failure_rate:
                raise RetryableError("simulated HTTP 503")
            return self._serve(url, params or {})

        return await retry_async(_once, retries=self._retries, base_delay=self._base, sleep=self._sleep)

    async def aclose(self) -> None:
        return None
