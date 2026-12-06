"""APScheduler worker: runs the scan pipeline every SCAN_INTERVAL_MINUTES.

SCAN_MODE=http (default) crawls over HTTP; SCAN_MODE=inprocess uses the in-process mock engine.
"""
from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime, timedelta, timezone

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger

from config import settings
from database.session import init_db
from scraper.pipeline import execute_scan, inprocess_fetcher, scan_state

log = logging.getLogger("scheduler")


async def scan_job() -> None:
    log.info("scheduled scan starting")
    fetcher = inprocess_fetcher() if os.getenv("SCAN_MODE", "http") == "inprocess" else None
    await execute_scan(fetcher)
    log.info("scheduled scan done: %s", scan_state.last_report or scan_state.last_error)


async def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    init_db()
    scheduler = AsyncIOScheduler(timezone="UTC")
    scheduler.add_job(
        scan_job, IntervalTrigger(minutes=settings.scan_interval_minutes), id="scan",
        max_instances=1, coalesce=True,  # never overlap; collapse missed runs into one
        next_run_time=datetime.now(timezone.utc) + timedelta(seconds=15),
    )
    scheduler.start()
    log.info("scheduler started: scan every %d min", settings.scan_interval_minutes)
    await asyncio.Event().wait()


if __name__ == "__main__":
    asyncio.run(main())
