import pytest

pytest.importorskip("sqlalchemy")

from sqlalchemy import func, select  # noqa: E402

from database.models import Base, Listing, PriceHistory, Product, Review  # noqa: E402
from database.seed import seed_database  # noqa: E402
from database.session import get_engine, session_scope  # noqa: E402

URL = "sqlite://"


def test_seed_counts_and_idempotency():
    Base.metadata.create_all(get_engine(URL))
    with session_scope(URL) as s:
        r = seed_database(s, reviews_per_listing=10)
        assert (r.products, r.listings, r.price_points, r.reviews) == (6, 36, 36 * 60, 360)
        assert seed_database(s).skipped
    with session_scope(URL) as s:
        assert s.scalar(select(func.count(PriceHistory.id))) == 36 * 60
        l = s.scalars(select(Listing)).first()
        assert l.current_price == l.price_histories[-1].price
        assert all(rv.sentiment_label is None for rv in s.scalars(select(Review)))
        s.delete(s.scalars(select(Product)).first())  # cascade
        s.flush()
        assert s.scalar(select(func.count(Listing.id))) == 30
