"""FastAPI app.  Run:  uvicorn api.main:app --reload   ->  Swagger UI at /docs"""
import asyncio
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI

from api.routes import router
from bootstrap import bootstrap
from config import settings

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("api")


@asynccontextmanager
async def lifespan(_: FastAPI):
    info = await asyncio.to_thread(bootstrap)  # tables + 30-day mock history + sentiment model (idempotent)
    log.info("bootstrap complete: %s", info)
    yield


app = FastAPI(
    title="Omni-Channel E-Commerce Price & Sentiment Tracker",
    version="1.0.0",
    description=("Track product prices across Shopee / Lazada / TikTok Shop, analyse Vietnamese reviews, "
                 "and raise price-drop alerts.\n\nTheo dõi biến động giá đa sàn, phân tích cảm xúc đánh giá "
                 "tiếng Việt và cảnh báo giảm giá."),
    lifespan=lifespan,
)
app.include_router(router)

if settings.enable_mock_storefront:  # the fake marketplace the crawler hits in demo mode
    from scraper.mock_storefront import router as mock_router

    app.include_router(mock_router)
