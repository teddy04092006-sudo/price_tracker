from dataclasses import asdict
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Response
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from api import schemas
from database import queries
from database.enums import Platform, Sentiment
from database.models import Listing, Product, Review
from database.session import get_session
from scraper.pipeline import execute_scan, scan_state

router = APIRouter()
SessionDep = Annotated[Session, Depends(get_session)]


def _product_out(p: Product) -> schemas.ProductOut:
    prices = [l.current_price for l in p.listings if l.current_price > 0]
    return schemas.ProductOut(
        id=p.id, name=p.name, sku=p.sku, category=p.category, target_price=p.target_price,
        created_at=p.created_at, listings_count=len(p.listings), lowest_price=min(prices) if prices else None)


def _get_product(session: Session, product_id: int) -> Product:
    product = session.get(Product, product_id)
    if product is None:
        raise HTTPException(404, f"Product {product_id} not found")
    return product


# ------------------------------------------------------------------ system
@router.get("/health", tags=["system"], summary="Liveness + basic counts")
def health(session: SessionDep) -> dict:
    return {"status": "ok", "products": session.scalar(select(func.count(Product.id))),
            "scan_running": scan_state.running}


# ---------------------------------------------------------------- products
@router.post("/products", response_model=schemas.ProductOut, status_code=201, tags=["products"],
             summary="Start tracking a product (optionally with its marketplace listings)")
def create_product(body: schemas.ProductCreate, session: SessionDep):
    product = Product(name=body.name, sku=body.sku, category=body.category, target_price=body.target_price)
    for l in body.listings:
        product.listings.append(Listing(platform=l.platform, seller_name=l.seller_name, url=l.url,
                                        current_price=0, original_price=l.original_price))
    session.add(product)
    try:
        session.flush()
    except IntegrityError:
        session.rollback()
        raise HTTPException(409, "SKU or listing URL already exists")
    return _product_out(product)


@router.get("/products", response_model=list[schemas.ProductOut], tags=["products"])
def list_products(session: SessionDep, category: str | None = None):
    q = select(Product).options(selectinload(Product.listings)).order_by(Product.name)
    if category:
        q = q.where(Product.category == category)
    return [_product_out(p) for p in session.scalars(q).all()]


@router.get("/products/{product_id}", response_model=schemas.ProductOut, tags=["products"])
def get_product(product_id: int, session: SessionDep):
    return _product_out(_get_product(session, product_id))


@router.delete("/products/{product_id}", status_code=204, tags=["products"],
               summary="Stop tracking (cascades to listings, history, reviews)")
def delete_product(product_id: int, session: SessionDep):
    session.delete(_get_product(session, product_id))
    return Response(status_code=204)


@router.get("/products/{product_id}/listings", response_model=list[schemas.ListingOut], tags=["products"])
def product_listings(product_id: int, session: SessionDep):
    _get_product(session, product_id)
    return session.scalars(select(Listing).where(Listing.product_id == product_id)
                           .order_by(Listing.platform, Listing.current_price)).all()


# --------------------------------------------------------------- analytics
@router.get("/products/{product_id}/price-history", response_model=list[schemas.PriceSeriesOut],
            tags=["analytics"], summary="Price & sold-count history per listing")
def price_history(product_id: int, session: SessionDep, days: int = Query(30, ge=1, le=365),
                  platform: Platform | None = None):
    _get_product(session, product_id)
    return queries.price_history_series(session, product_id, days, platform)


@router.get("/products/{product_id}/sentiment", response_model=schemas.SentimentSummaryOut, tags=["analytics"])
def product_sentiment(product_id: int, session: SessionDep):
    _get_product(session, product_id)
    return queries.sentiment_summary(session, product_id)


@router.get("/products/{product_id}/keywords", response_model=schemas.KeywordsOut, tags=["analytics"],
            summary="Top praised / complained-about phrases")
def product_keywords(product_id: int, session: SessionDep, top_n: int = Query(10, ge=1, le=50)):
    _get_product(session, product_id)
    kw = queries.product_keywords(session, product_id, top_n)
    return schemas.KeywordsOut(
        praise=[schemas.KeywordItem(keyword=k, count=c) for k, c in kw.praise],
        complaints=[schemas.KeywordItem(keyword=k, count=c) for k, c in kw.complaints])


@router.get("/products/{product_id}/reviews", response_model=list[schemas.ReviewOut], tags=["analytics"])
def product_reviews(product_id: int, session: SessionDep, sentiment: Sentiment | None = None,
                    limit: int = Query(50, ge=1, le=500)):
    _get_product(session, product_id)
    q = (select(Review, Listing).join(Listing, Listing.id == Review.listing_id)
         .where(Listing.product_id == product_id).order_by(Review.created_at.desc()).limit(limit))
    if sentiment is not None:
        q = q.where(Review.sentiment_label == sentiment)
    return [schemas.ReviewOut(
        id=r.id, platform=l.platform.value, seller_name=l.seller_name, reviewer_name=r.reviewer_name,
        rating=r.rating, comment=r.comment, sentiment_label=r.sentiment_label,
        sentiment_score=r.sentiment_score, created_at=r.created_at) for r, l in session.execute(q).all()]


@router.get("/alerts", response_model=list[schemas.AlertOut], tags=["alerts"],
            summary="Listings below target price or with a sharp price drop")
def alerts(session: SessionDep, only_competitors: bool = False, product_id: int | None = None,
           drop_threshold: float | None = Query(None, gt=0, lt=1)):
    return [schemas.AlertOut(**asdict(a)) for a in queries.collect_alerts(
        session, drop_threshold=drop_threshold, only_competitors=only_competitors, product_id=product_id)]


# -------------------------------------------------------------------- scan
@router.post("/scan", response_model=schemas.ScanStatusOut, status_code=202, tags=["scan"],
             summary="Trigger Scan: crawl all listings now (runs in background)")
async def trigger_scan(background: BackgroundTasks):
    if scan_state.running:
        raise HTTPException(409, "A scan is already running")
    scan_state.running = True  # set before scheduling so concurrent calls get 409
    background.add_task(execute_scan)
    return schemas.ScanStatusOut(running=True, last_report=scan_state.last_report,
                                 last_error=scan_state.last_error)


@router.get("/scan/status", response_model=schemas.ScanStatusOut, tags=["scan"])
def scan_status():
    return schemas.ScanStatusOut(running=scan_state.running, last_report=scan_state.last_report,
                                 last_error=scan_state.last_error)
