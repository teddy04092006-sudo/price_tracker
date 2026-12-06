import pytest

pytest.importorskip("fastapi")
pytest.importorskip("httpx")
pytest.importorskip("sqlalchemy")

from fastapi.testclient import TestClient  # noqa: E402

from api.main import app  # noqa: E402


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:  # runs lifespan -> bootstrap
        yield c


def test_health_and_listing(client):
    assert client.get("/health").json()["status"] == "ok"
    products = client.get("/products").json()
    assert len(products) == 6 and all(p["listings_count"] == 6 and p["lowest_price"] for p in products)


def test_create_duplicate_and_delete(client):
    body = {"name": "Mũ test", "sku": "TEST-1", "category": "Mũ bảo hiểm", "target_price": 100000,
            "listings": [{"platform": "Shopee", "seller_name": "S", "url": "http://localhost:8000/mock/items/x"}]}
    r = client.post("/products", json=body)
    assert r.status_code == 201
    assert client.post("/products", json=body).status_code == 409
    pid = r.json()["id"]
    assert client.delete(f"/products/{pid}").status_code == 204
    assert client.get(f"/products/{pid}").status_code == 404
    assert client.post("/products", json={**body, "target_price": 0}).status_code == 422


def test_analytics_endpoints(client):
    series = client.get("/products/1/price-history", params={"days": 30}).json()
    assert len(series) == 6 and {s["platform"] for s in series} == {"Shopee", "Lazada", "TikTok Shop"}
    s = client.get("/products/1/sentiment").json()
    assert s["total"] == s["scored"] and s["total"] > 0
    kw = client.get("/products/1/keywords").json()
    assert kw["praise"] and kw["complaints"] is not None
    neg = client.get("/products/1/reviews", params={"sentiment": "Negative", "limit": 5}).json()
    assert all(r["sentiment_label"] == "Negative" for r in neg)


def test_alerts_schema(client):
    for a in client.get("/alerts").json():
        assert a["reasons"] and 0 <= a["drop_pct"] <= 1
    comp = client.get("/alerts", params={"only_competitors": True}).json()
    assert all(a["is_competitor"] for a in comp)


def test_mock_storefront_and_scan_status(client):
    item = client.get("/mock/items/shopee-MBH-001-1").json()
    assert item["price"]["current"] > 0
    assert client.get("/mock/items/shopee-MBH-001-1/reviews", params={"page": 1, "limit": 5}).json()["reviews"]
    assert client.get("/mock/items/nope").status_code == 404
    assert "running" in client.get("/scan/status").json()
