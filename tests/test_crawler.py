import asyncio
import random
from datetime import datetime

import pytest

from scraper.crawler import Crawler, ScrapeTarget
from scraper.fetchers import InProcessMockFetcher
from scraper.mock_engine import MockMarket
from scraper.parsers import ParseError, parse_item_payload, parse_reviews_payload

END = datetime(2026, 12, 4, 12)


def make(failure_rate=0.0):
    m = MockMarket(end=END, base_url="http://x")
    fetcher = InProcessMockFetcher(m, failure_rate=failure_rate, rng=random.Random(1))
    targets = [ScrapeTarget(i, s.url, s.platform.value) for i, s in enumerate(m.listings(), 1)]
    return m, fetcher, targets


def test_parsers_reject_block_pages():
    with pytest.raises(ParseError):
        parse_item_payload({"error": "captcha"})
    with pytest.raises(ParseError):
        parse_item_payload({"item_id": "a", "shop": {"name": "s"}, "price": {"current": 0}, "fetched_at": END.isoformat()})
    with pytest.raises(ParseError):
        parse_reviews_payload({"reviews": [{"author": "a", "rating": 9, "comment": "x", "created_at": END.isoformat()}]})


def test_crawl_all_listings():
    m, fetcher, targets = make()
    results = asyncio.run(Crawler(fetcher, concurrency=5).crawl(targets))
    assert len(results) == 36 and all(r.error is None for r in results)
    assert all(r.item.price > 0 and len(r.reviews) == 40 for r in results)  # 2 pages x 20


def test_retry_makes_flaky_source_reliable():
    _, fetcher, targets = make(failure_rate=0.3)
    results = asyncio.run(Crawler(fetcher, concurrency=8).crawl(targets))
    assert sum(r.error is None for r in results) >= 34  # P(5 consecutive failures) = 0.3^5 per request


def test_failures_are_isolated_per_target():
    _, fetcher, targets = make()
    targets.append(ScrapeTarget(999, "http://x/mock/items/does-not-exist"))
    results = asyncio.run(Crawler(fetcher).crawl(targets))
    bad = [r for r in results if r.error]
    assert len(bad) == 1 and bad[0].target.listing_id == 999 and "NotFoundError" in bad[0].error
    assert sum(r.item is not None for r in results) == 36


def test_concurrency_is_capped():
    peak = {"cur": 0, "max": 0}

    class Slow:
        async def get_json(self, url, params=None):
            peak["cur"] += 1
            peak["max"] = max(peak["max"], peak["cur"])
            await asyncio.sleep(0.01)
            peak["cur"] -= 1
            raise RuntimeError("stop")  # fail fast after measuring

        async def aclose(self): ...

    targets = [ScrapeTarget(i, f"http://x/{i}") for i in range(30)]
    asyncio.run(Crawler(Slow(), concurrency=4).crawl(targets))
    assert 1 < peak["max"] <= 4
