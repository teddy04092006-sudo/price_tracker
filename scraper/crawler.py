"""Async crawler: fetches item detail + reviews for many listings concurrently.

Failures are isolated per target (one bad listing never aborts the scan) and reported in the result.
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field

from scraper.fetchers import Fetcher
from scraper.parsers import ItemSnapshot, ReviewSnapshot, parse_item_payload, parse_reviews_payload

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class ScrapeTarget:
    listing_id: int
    url: str
    platform: str = ""


@dataclass
class ScrapeResult:
    target: ScrapeTarget
    item: ItemSnapshot | None = None
    reviews: list[ReviewSnapshot] = field(default_factory=list)
    error: str | None = None      # item failed -> nothing to persist
    warning: str | None = None    # item OK but reviews failed/partial


class Crawler:
    def __init__(self, fetcher: Fetcher, *, concurrency: int = 8, review_pages: int = 2,
                 review_page_size: int = 20) -> None:
        self.fetcher = fetcher
        self.review_pages, self.page_size = review_pages, review_page_size
        self._sem = asyncio.Semaphore(concurrency)  # global cap on in-flight listings

    async def crawl_one(self, target: ScrapeTarget) -> ScrapeResult:
        result = ScrapeResult(target)
        async with self._sem:
            try:
                result.item = parse_item_payload(await self.fetcher.get_json(target.url))
            except Exception as exc:  # noqa: BLE001 - isolate every failure mode per target
                result.error = f"{type(exc).__name__}: {exc}"
                log.warning("item failed %s: %s", target.url, result.error)
                return result
            try:
                for page in range(1, self.review_pages + 1):
                    payload = await self.fetcher.get_json(
                        target.url.rstrip("/") + "/reviews", params={"page": page, "limit": self.page_size})
                    batch = parse_reviews_payload(payload)
                    result.reviews.extend(batch)
                    if len(batch) < self.page_size:
                        break
            except Exception as exc:  # noqa: BLE001
                result.warning = f"reviews: {type(exc).__name__}: {exc}"
                log.warning("reviews failed %s: %s", target.url, result.warning)
        return result

    async def crawl(self, targets: list[ScrapeTarget]) -> list[ScrapeResult]:
        return list(await asyncio.gather(*(self.crawl_one(t) for t in targets)))
