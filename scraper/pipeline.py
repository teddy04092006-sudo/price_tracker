"""Scan pipeline: crawl every tracked listing -> persist prices/reviews -> score sentiment -> count alerts.

CLI:  python -m scraper.pipeline --once            (HTTP crawl against MOCK_BASE_URL / real URLs)
      python -m scraper.pipeline --once --inprocess (no network; uses the in-process mock engine)
"""
from __future__ import annotations

import argparse
import asyncio
import logging
from dataclasses import asdict, dataclass, field
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from analyzer.pipeline import analyze_pending
from config import settings, utcnow
from database.models import Listing, PriceHistory, Review
from database.queries import collect_alerts
from database.session import session_scope
from scraper.crawler import Crawler, ScrapeResult, ScrapeTarget
from scraper.fetchers import Fetcher, HttpxFetcher, InProcessMockFetcher
from scraper.mock_engine import MockMarket

log = logging.getLogger(__name__)


@dataclass
class ScanReport:
    started_at: datetime
    finished_at: datetime | None = None
    targets: int = 0
    ok: int = 0
    failed: int = 0
    warnings: int = 0
    new_price_points: int = 0
    new_reviews: int = 0
    scored_reviews: int = 0
    alerts: int = 0
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        d = asdict(self)
        for k in ("started_at", "finished_at"):
            d[k] = d[k].isoformat() if d[k] else None
        return d


@dataclass
class ScanState:
    """Process-local status shown by GET /scan/status."""
    running: bool = False
    last_report: dict | None = None
    last_error: str | None = None


scan_state = ScanState()


def _load_targets() -> list[ScrapeTarget]:
    with session_scope() as s:
        return [ScrapeTarget(i, url, p.value) for i, url, p in
                s.execute(select(Listing.id, Listing.url, Listing.platform)).all()]


def persist_results(session: Session, results: list[ScrapeResult], report: ScanReport) -> None:
    """Idempotent write of one scan: price point per listing + de-duplicated new reviews."""
    ids = [r.target.listing_id for r in results if r.item is not None]
    listings = {l.id: l for l in session.scalars(select(Listing).where(Listing.id.in_(ids)))} if ids else {}
    for r in results:
        if r.item is None:
            report.failed += 1
            report.errors.append(f"{r.target.url}: {r.error}")
            continue
        listing = listings.get(r.target.listing_id)
        if listing is None:
            continue
        report.ok += 1
        if r.warning:
            report.warnings += 1
            report.errors.append(f"{r.target.url}: {r.warning}")
        it = r.item
        listing.current_price, listing.original_price = it.price, it.original_price
        listing.sold_count, listing.rating_avg = it.sold_count, it.rating
        exists = session.scalar(select(PriceHistory.id).where(
            PriceHistory.listing_id == listing.id, PriceHistory.recorded_at == it.fetched_at))
        if exists is None:
            session.add(PriceHistory(listing_id=listing.id, price=it.price, sold_count=it.sold_count,
                                     recorded_at=it.fetched_at))
            report.new_price_points += 1
        if r.reviews:
            known = {(n, c) for n, c in session.execute(
                select(Review.reviewer_name, Review.comment).where(Review.listing_id == listing.id)).all()}
            for rv in r.reviews:
                key = (rv.reviewer_name, rv.comment)
                if key in known:
                    continue
                known.add(key)
                session.add(Review(listing_id=listing.id, reviewer_name=rv.reviewer_name, rating=rv.rating,
                                   comment=rv.comment, created_at=rv.created_at))
                report.new_reviews += 1
    session.flush()


def _persist_and_analyze(results: list[ScrapeResult], report: ScanReport) -> None:
    with session_scope() as s:
        persist_results(s, results, report)
        report.scored_reviews = analyze_pending(s)
        report.alerts = len(collect_alerts(s))


async def run_scan(fetcher: Fetcher | None = None, *, review_pages: int = 2) -> ScanReport:
    report = ScanReport(started_at=utcnow())
    targets = await asyncio.to_thread(_load_targets)
    report.targets = len(targets)
    owns_fetcher = fetcher is None
    if fetcher is None:
        fetcher = HttpxFetcher(proxies=settings.proxy_urls, politeness=(0.0, 0.2))
    try:
        results = await Crawler(fetcher, concurrency=settings.crawler_concurrency,
                                review_pages=review_pages).crawl(targets)
    finally:
        if owns_fetcher:
            await fetcher.aclose()
    await asyncio.to_thread(_persist_and_analyze, results, report)
    report.finished_at = utcnow()
    log.info("scan finished: %s", report.to_dict())
    return report


async def execute_scan(fetcher: Fetcher | None = None) -> None:
    """Run a scan and record the outcome in `scan_state` (never raises)."""
    scan_state.running = True
    try:
        scan_state.last_report = (await run_scan(fetcher)).to_dict()
        scan_state.last_error = None
    except Exception as exc:  # noqa: BLE001
        log.exception("scan failed")
        scan_state.last_error = f"{type(exc).__name__}: {exc}"
    finally:
        scan_state.running = False


def inprocess_fetcher() -> InProcessMockFetcher:
    market = MockMarket(seed=settings.mock_seed, days=settings.history_days, base_url=settings.mock_base_url)
    return InProcessMockFetcher(market, failure_rate=settings.mock_failure_rate)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--once", action="store_true", required=True)
    ap.add_argument("--inprocess", action="store_true", help="use the in-process mock engine (no network)")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    report = asyncio.run(run_scan(inprocess_fetcher() if args.inprocess else None))
    print(report.to_dict())


if __name__ == "__main__":
    main()
