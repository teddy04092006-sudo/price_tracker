"""Read-side queries shared by the API and the scan pipeline."""
from __future__ import annotations

from collections import defaultdict
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from analyzer.keywords import KeywordSummary, extract_keywords
from analyzer.price_alerts import PriceAlert, detect_price_alert
from config import settings
from database.enums import Platform
from database.models import Listing, PriceHistory, Product, Review


def collect_alerts(session: Session, *, drop_threshold: float | None = None, window_days: int = 7,
                   only_competitors: bool = False, product_id: int | None = None) -> list[PriceAlert]:
    """Latest price of every listing vs its own recent median and vs the product's target price."""
    threshold = settings.alert_drop_threshold if drop_threshold is None else drop_threshold
    latest = session.scalar(select(func.max(PriceHistory.recorded_at)))
    if latest is None:
        return []
    q = select(Listing, Product).join(Product, Product.id == Listing.product_id)
    if product_id is not None:
        q = q.where(Product.id == product_id)
    listings = session.execute(q).all()
    rows = session.execute(
        select(PriceHistory.listing_id, PriceHistory.price, PriceHistory.recorded_at)
        .where(PriceHistory.recorded_at >= latest - timedelta(days=window_days))
        .order_by(PriceHistory.listing_id, PriceHistory.recorded_at)
    ).all()
    by_listing: dict[int, list[tuple]] = defaultdict(list)
    for lid, price, ts in rows:
        by_listing[lid].append((ts, price))

    alerts: list[PriceAlert] = []
    for listing, product in listings:
        pts = by_listing.get(listing.id)
        if not pts:
            continue
        ts, current = pts[-1]
        sig = detect_price_alert(current=current, history=[p for _, p in pts[:-1]],
                                 target_price=product.target_price, drop_threshold=threshold)
        if sig is None:
            continue
        is_competitor = listing.seller_name != settings.own_seller
        if only_competitors and not is_competitor:
            continue
        alerts.append(PriceAlert(
            listing_id=listing.id, product_id=product.id, product_name=product.name, sku=product.sku,
            platform=listing.platform.value, seller_name=listing.seller_name, is_competitor=is_competitor,
            current_price=current, reference_price=int(round(sig.reference_price)),
            target_price=product.target_price, drop_pct=sig.drop_pct, reasons=sig.reasons,
            severity=sig.severity, url=listing.url, detected_at=ts))
    alerts.sort(key=lambda a: (a.severity != "critical", -a.drop_pct))
    return alerts


def price_history_series(session: Session, product_id: int, days: int = 30,
                         platform: Platform | None = None) -> list[dict]:
    q = select(Listing).where(Listing.product_id == product_id).order_by(Listing.platform, Listing.id)
    if platform is not None:
        q = q.where(Listing.platform == platform)
    listings = session.scalars(q).all()
    if not listings:
        return []
    ids = [l.id for l in listings]
    latest = session.scalar(select(func.max(PriceHistory.recorded_at)).where(PriceHistory.listing_id.in_(ids)))
    points: dict[int, list[dict]] = defaultdict(list)
    if latest is not None:
        rows = session.execute(
            select(PriceHistory.listing_id, PriceHistory.recorded_at, PriceHistory.price, PriceHistory.sold_count)
            .where(PriceHistory.listing_id.in_(ids), PriceHistory.recorded_at >= latest - timedelta(days=days))
            .order_by(PriceHistory.listing_id, PriceHistory.recorded_at)).all()
        for lid, ts, price, sold in rows:
            points[lid].append({"recorded_at": ts, "price": price, "sold_count": sold})
    return [{"listing_id": l.id, "platform": l.platform.value, "seller_name": l.seller_name,
             "points": points.get(l.id, [])} for l in listings]


def sentiment_summary(session: Session, product_id: int) -> dict:
    rows = session.execute(
        select(Listing.platform, Review.sentiment_label, func.count(Review.id),
               func.sum(Review.sentiment_score), func.sum(Review.rating))
        .join(Review, Review.listing_id == Listing.id)
        .where(Listing.product_id == product_id)
        .group_by(Listing.platform, Review.sentiment_label)).all()
    counts: dict[str, int] = defaultdict(int)
    by_platform: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    total = scored = 0
    score_sum = rating_sum = 0.0
    for platform, label, n, s_sum, r_sum in rows:
        key = label.value if label is not None else "Unscored"
        counts[key] += n
        by_platform[platform.value][key] += n
        total += n
        rating_sum += r_sum or 0
        if label is not None:
            scored += n
            score_sum += s_sum or 0
    return {
        "total": total, "scored": scored,
        "avg_score": round(score_sum / scored, 4) if scored else None,
        "avg_rating": round(rating_sum / total, 2) if total else None,
        "counts": dict(counts), "by_platform": {k: dict(v) for k, v in by_platform.items()},
    }


def product_keywords(session: Session, product_id: int, top_n: int = 10) -> KeywordSummary:
    comments = session.scalars(
        select(Review.comment).join(Listing, Listing.id == Review.listing_id)
        .where(Listing.product_id == product_id)).all()
    return extract_keywords(comments, top_n=top_n)
