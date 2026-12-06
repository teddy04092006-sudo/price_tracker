"""Seed the DB with 30 days of mock history.  Usage:  python -m database.seed --reset"""
from __future__ import annotations

import argparse
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from config import settings
from database.models import Base, Listing, PriceHistory, Product, Review
from database.session import get_engine, session_scope
from scraper.mock_engine import MockMarket


@dataclass
class SeedReport:
    products: int = 0
    listings: int = 0
    price_points: int = 0
    reviews: int = 0
    skipped: bool = False


def seed_database(session: Session, *, days: int = 30, seed: int = 42,
                  reviews_per_listing: int = 25, base_url: str | None = None) -> SeedReport:
    """Idempotent: does nothing if products already exist."""
    report = SeedReport()
    if session.scalar(select(func.count(Product.id))):
        report.skipped = True
        return report

    market = MockMarket(seed=seed, days=days, base_url=base_url or settings.mock_base_url)
    products: dict[str, Product] = {}
    for p in market.catalog:
        products[p.sku] = Product(name=p.name, sku=p.sku, category=p.category, target_price=p.target_price)
    session.add_all(products.values())
    session.flush()
    report.products = len(products)

    pairs: list[tuple[Listing, object]] = []
    for spec in market.listings():
        series = market.price_series(spec)
        last = series[-1]
        listing = Listing(
            product_id=products[spec.product.sku].id, platform=spec.platform, seller_name=spec.seller_name,
            url=spec.url, current_price=last.price, original_price=last.original_price,
            sold_count=last.sold_count, rating_avg=spec.rating_avg,
        )
        pairs.append((listing, spec))
    session.add_all([l for l, _ in pairs])
    session.flush()
    report.listings = len(pairs)

    for listing, spec in pairs:
        history = [PriceHistory(listing_id=listing.id, price=pt.price, sold_count=pt.sold_count,
                                recorded_at=pt.recorded_at) for pt in market.price_series(spec)]
        reviews = [Review(listing_id=listing.id, reviewer_name=r.reviewer_name, rating=r.rating,
                          comment=r.comment, created_at=r.created_at)
                   for r in market.reviews(spec, count=reviews_per_listing)]
        session.add_all(history + reviews)
        report.price_points += len(history)
        report.reviews += len(reviews)
    session.flush()
    return report


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--days", type=int, default=settings.history_days)
    ap.add_argument("--seed", type=int, default=settings.mock_seed)
    ap.add_argument("--reviews", type=int, default=25, help="reviews per listing")
    ap.add_argument("--reset", action="store_true", help="drop all tables first")
    args = ap.parse_args()
    engine = get_engine()
    if args.reset:
        Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    with session_scope() as s:
        r = seed_database(s, days=args.days, seed=args.seed, reviews_per_listing=args.reviews)
    print("Already seeded - use --reset to rebuild." if r.skipped else
          f"Seeded {r.products} products, {r.listings} listings, "
          f"{r.price_points} price points, {r.reviews} reviews.")


if __name__ == "__main__":
    main()
