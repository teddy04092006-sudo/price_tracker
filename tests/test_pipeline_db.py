import asyncio

import pytest

pytest.importorskip("sqlalchemy")

from sqlalchemy import func, select  # noqa: E402

from bootstrap import bootstrap  # noqa: E402
from database.models import PriceHistory, Review  # noqa: E402
from database.queries import collect_alerts, price_history_series, product_keywords, sentiment_summary  # noqa: E402
from database.session import session_scope  # noqa: E402
from scraper.pipeline import inprocess_fetcher, run_scan  # noqa: E402


def test_bootstrap_then_scan_end_to_end():
    info = bootstrap(reset=True)
    assert info["seed"]["listings"] == 36 and info["seed"]["price_points"] == 36 * 60
    with session_scope() as s:
        assert s.scalar(select(func.count(Review.id)).where(Review.sentiment_label.is_(None))) == 0

    first = asyncio.run(run_scan(inprocess_fetcher()))
    assert first.targets == first.ok == 36 and first.failed == 0 and first.new_price_points == 36
    second = asyncio.run(run_scan(inprocess_fetcher()))
    assert second.new_price_points == 36 and second.new_reviews == 0  # reviews are de-duplicated

    with session_scope() as s:
        assert s.scalar(select(func.count(PriceHistory.id))) == 36 * 60 + 72
        assert s.scalar(select(func.count(Review.id)).where(Review.sentiment_label.is_(None))) == 0
        series = price_history_series(s, 1, days=30)
        assert len(series) == 6 and all(x["points"] for x in series)
        summary = sentiment_summary(s, 1)
        assert summary["total"] == summary["scored"] > 0 and "Positive" in summary["counts"]
        assert product_keywords(s, 1).praise
        for a in collect_alerts(s):
            assert a.reasons and a.severity in ("warning", "critical") and a.current_price > 0
