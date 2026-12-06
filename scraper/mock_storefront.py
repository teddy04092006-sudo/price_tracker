"""Mock Storefront API: a local fake marketplace the crawler hits over real HTTP.

Mounted inside the main API app (see api/main.py); can also run standalone:
    uvicorn scraper.mock_storefront:app --port 9000
MOCK_FAILURE_RATE (default 0.15) randomly returns 429/503 so retry/backoff is exercised.
"""
from __future__ import annotations

import random

from fastapi import APIRouter, FastAPI, HTTPException, Query

from config import settings
from scraper.mock_engine import MockMarket, build_item_payload, build_reviews_payload

router = APIRouter(prefix="/mock", tags=["mock storefront"])
market = MockMarket(seed=settings.mock_seed, days=settings.history_days, base_url=settings.mock_base_url)
_specs = {s.item_id: s for s in market.listings()}


def _chaos() -> None:
    if random.random() < settings.mock_failure_rate:
        if random.random() < 0.5:
            raise HTTPException(429, "Too Many Requests", headers={"Retry-After": "1"})
        raise HTTPException(503, "Service Unavailable")


def _spec(item_id: str):
    spec = _specs.get(item_id)
    if spec is None:
        raise HTTPException(404, f"Unknown item '{item_id}'")
    return spec


@router.get("/items", summary="List all mock items (no chaos)")
def list_items() -> list[dict]:
    return [{"item_id": s.item_id, "platform": s.platform.value, "sku": s.product.sku, "url": s.url}
            for s in _specs.values()]


@router.get("/items/{item_id}", summary="Item detail: live price, sold count, rating")
def get_item(item_id: str) -> dict:
    _chaos()
    spec = _spec(item_id)
    return build_item_payload(spec, market.live_quote(spec))


@router.get("/items/{item_id}/reviews", summary="Paged customer reviews")
def get_reviews(item_id: str, page: int = Query(1, ge=1), limit: int = Query(20, ge=1, le=100)) -> dict:
    _chaos()
    spec = _spec(item_id)
    return build_reviews_payload(spec, market.reviews(spec, count=60), page, limit)


app = FastAPI(title="Mock E-commerce Storefront", version="1.0")
app.include_router(router)
