from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from database.enums import Platform, Sentiment


class ListingCreate(BaseModel):
    platform: Platform
    seller_name: str = Field(min_length=1, max_length=255)
    url: str = Field(pattern=r"^https?://\S+$", max_length=1000, description="Item URL the crawler will fetch")
    original_price: int = Field(0, ge=0)


class ProductCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    sku: str = Field(min_length=1, max_length=64)
    category: str = Field(min_length=1, max_length=100)
    target_price: int = Field(gt=0, description="Alert when any listing drops below this price (VND)")
    listings: list[ListingCreate] = Field(default_factory=list)

    model_config = ConfigDict(json_schema_extra={"example": {
        "name": "Mũ bảo hiểm 3/4 Royal M139", "sku": "MBH-900", "category": "Mũ bảo hiểm", "target_price": 400000,
        "listings": [{"platform": "Shopee", "seller_name": "Shop A",
                      "url": "http://localhost:8000/mock/items/shopee-MBH-001-1"}]}})


class ListingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    product_id: int
    platform: Platform
    seller_name: str
    url: str
    current_price: int
    original_price: int
    sold_count: int
    rating_avg: float
    updated_at: datetime


class ProductOut(BaseModel):
    id: int
    name: str
    sku: str
    category: str
    target_price: int
    created_at: datetime
    listings_count: int
    lowest_price: int | None = None


class PricePointOut(BaseModel):
    recorded_at: datetime
    price: int
    sold_count: int


class PriceSeriesOut(BaseModel):
    listing_id: int
    platform: str
    seller_name: str
    points: list[PricePointOut]


class SentimentSummaryOut(BaseModel):
    total: int
    scored: int
    avg_score: float | None
    avg_rating: float | None
    counts: dict[str, int]
    by_platform: dict[str, dict[str, int]]


class KeywordItem(BaseModel):
    keyword: str
    count: int


class KeywordsOut(BaseModel):
    praise: list[KeywordItem]
    complaints: list[KeywordItem]


class ReviewOut(BaseModel):
    id: int
    platform: str
    seller_name: str
    reviewer_name: str
    rating: int
    comment: str
    sentiment_label: Sentiment | None
    sentiment_score: float | None
    created_at: datetime


class AlertOut(BaseModel):
    listing_id: int
    product_id: int
    product_name: str
    sku: str
    platform: str
    seller_name: str
    is_competitor: bool
    current_price: int
    reference_price: int
    target_price: int
    drop_pct: float
    reasons: list[str]
    severity: str
    url: str
    detected_at: datetime


class ScanStatusOut(BaseModel):
    running: bool
    last_report: dict | None = None
    last_error: str | None = None
