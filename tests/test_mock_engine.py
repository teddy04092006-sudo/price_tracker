from datetime import datetime

from database.enums import Platform, Sentiment
from scraper.mock_engine import MockMarket, build_item_payload, strip_accents

END = datetime(2026, 12, 4, 12)


def market(seed: int = 42) -> MockMarket:
    return MockMarket(seed=seed, end=END)


def test_catalog_shape():
    ls = market().listings()
    assert len(ls) == 6 * 3 * 2
    assert {l.platform for l in ls} == set(Platform)
    assert len({l.item_id for l in ls}) == len(ls) and len({l.url for l in ls}) == len(ls)


def test_deterministic_and_seed_sensitive():
    a, b, c = market(), market(), market(seed=7)
    spec = a.listings()[0]
    assert a.price_series(spec) == b.price_series(b.listings()[0])
    assert a.price_series(spec) != c.price_series(c.listings()[0])
    assert a.reviews(spec) == b.reviews(b.listings()[0])


def test_series_length_bounds_and_monotonic_sold():
    m = market()
    for spec in m.listings():
        s = m.price_series(spec)
        assert len(s) == 30 * 2
        assert s[-1].recorded_at == END
        assert all(p.recorded_at < q.recorded_at for p, q in zip(s, s[1:]))
        assert all(p.sold_count <= q.sold_count for p, q in zip(s, s[1:]))
        base = spec.product.base_price * spec.price_factor
        assert all(0.4 * base < p.price < 1.3 * base for p in s)
        assert all(p.price % 1000 == 0 for p in s)


def test_flash_sales_create_visible_drops():
    m = market()
    drops = 0
    for spec in m.listings():
        s = m.price_series(spec)
        if min(p.price for p in s) < 0.85 * max(p.price for p in s):
            drops += 1
    assert drops >= len(m.listings()) * 0.8  # nearly every listing has a >15% swing


def test_live_quote_stable_within_hour():
    m = market()
    spec = m.listings()[0]
    t1, t2 = datetime(2026, 12, 4, 13, 5), datetime(2026, 12, 4, 13, 50)
    assert m.live_quote(spec, t1).price == m.live_quote(spec, t2).price


def test_reviews_vietnamese_and_labelled():
    m = market()
    rows = [r for s in m.listings() for r in m.reviews(s, count=40)]
    assert {r.expected_sentiment for r in rows} == set(Sentiment)
    pos = sum(r.expected_sentiment is Sentiment.POSITIVE for r in rows) / len(rows)
    assert 0.55 < pos < 0.9
    for r in rows:
        if r.expected_sentiment is Sentiment.POSITIVE:
            assert r.rating >= 4
        elif r.expected_sentiment is Sentiment.NEGATIVE:
            assert r.rating <= 2
        else:
            assert r.rating == 3
    assert any(r.comment != strip_accents(r.comment) for r in rows)  # accented text present
    assert any(r.comment == strip_accents(r.comment) and " " in r.comment for r in rows)  # unaccented too
    assert any(" ko " in f" {r.comment} " or " đc" in r.comment for r in rows)  # teencode present


def test_item_payload_has_no_ground_truth():
    m = market()
    spec = m.listings()[0]
    p = build_item_payload(spec, m.live_quote(spec, END))
    assert p["price"]["current"] > 0 and "expected_sentiment" not in str(p)
