"""DB-facing analyzer glue: train from stored reviews, score unscored reviews."""
from __future__ import annotations

import logging
from functools import lru_cache
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from analyzer.sentiment import HybridSentimentAnalyzer
from config import settings
from database.models import Review

log = logging.getLogger(__name__)
MIN_TRAIN_REVIEWS = 60


@lru_cache(maxsize=1)
def get_analyzer() -> HybridSentimentAnalyzer:
    """Hybrid analyzer if a trained model exists on disk, otherwise lexicon-only."""
    path = Path(settings.model_path)
    if path.exists():
        try:
            return HybridSentimentAnalyzer.load(path)
        except Exception:  # noqa: BLE001 - corrupt/incompatible pickle -> degrade gracefully
            log.exception("could not load %s; falling back to lexicon-only", path)
    return HybridSentimentAnalyzer()


def reload_analyzer() -> HybridSentimentAnalyzer:
    get_analyzer.cache_clear()
    return get_analyzer()


def train_from_db(session: Session, path: str | None = None) -> dict | None:
    """Fit the scikit-learn component on stored (comment, star rating) pairs and persist it."""
    rows = session.execute(select(Review.comment, Review.rating)).all()
    if len(rows) < MIN_TRAIN_REVIEWS:
        return None
    try:
        analyzer = HybridSentimentAnalyzer()
        metrics = analyzer.fit([r[0] for r in rows], [r[1] for r in rows])
    except (ImportError, ValueError) as exc:
        log.warning("model training skipped: %s", exc)
        return None
    analyzer.save(path or settings.model_path)
    reload_analyzer()
    return metrics


def analyze_pending(session: Session, analyzer: HybridSentimentAnalyzer | None = None, batch: int = 500) -> int:
    """Score every review that has no sentiment yet; returns how many were scored."""
    analyzer = analyzer or get_analyzer()
    total = 0
    while True:
        rows = session.scalars(select(Review).where(Review.sentiment_label.is_(None)).limit(batch)).all()
        if not rows:
            return total
        for review, res in zip(rows, analyzer.analyze_many([r.comment for r in rows])):
            review.sentiment_label, review.sentiment_score = res.label, res.score
        session.flush()
        total += len(rows)
