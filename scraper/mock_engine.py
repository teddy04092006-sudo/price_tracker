"""Deterministic mock e-commerce engine.

Generates realistic 30-day price/sold histories (mean-reverting random walk + flash sales),
live price ticks, and natural Vietnamese reviews (teencode, abbreviations, unaccented text).
Pure standard library: no DB / web framework required, so it is trivially unit-testable.

Everything is seeded per-key (sha256), so the same (seed, listing) always yields the same data.
"""
from __future__ import annotations

import hashlib
import random
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from config import utcnow
from database.enums import Platform, Sentiment

PLATFORM_SLUG = {Platform.SHOPEE: "shopee", Platform.LAZADA: "lazada", Platform.TIKTOK_SHOP: "tiktok"}
PLATFORM_PRICE_FACTOR = {Platform.SHOPEE: 1.00, Platform.LAZADA: 1.03, Platform.TIKTOK_SHOP: 0.95}
SELLERS: dict[Platform, tuple[str, ...]] = {
    Platform.SHOPEE: ("HCKT Official", "Mũ Bảo Hiểm Sài Gòn"),
    Platform.LAZADA: ("LazMall Helmet House", "Royal Store Official"),
    Platform.TIKTOK_SHOP: ("Helmet Zone", "Nón Sơn Chính Hãng"),
}


@dataclass(frozen=True)
class ProductSpec:
    sku: str
    name: str
    category: str
    base_price: int  # VND
    target_price: int  # VND, alert threshold
    kind: str  # "helmet" | "accessory"  (selects review vocabulary)


CATALOG: tuple[ProductSpec, ...] = (
    ProductSpec("MBH-001", "Mũ bảo hiểm 3/4 Royal M139 có kính", "Mũ bảo hiểm", 450_000, 405_000, "helmet"),
    ProductSpec("MBH-002", "Mũ fullface Andes 3S đen nhám", "Mũ bảo hiểm", 650_000, 585_000, "helmet"),
    ProductSpec("MBH-003", "Mũ bảo hiểm nửa đầu Protec Gloss", "Mũ bảo hiểm", 250_000, 225_000, "helmet"),
    ProductSpec("MBH-004", "Mũ fullface Yohe 978 hai kính", "Mũ bảo hiểm", 850_000, 765_000, "helmet"),
    ProductSpec("PK-001", "Kính phượt chống UV chống bụi", "Phụ kiện", 120_000, 108_000, "accessory"),
    ProductSpec("PK-002", "Găng tay đi xe máy Probiker", "Phụ kiện", 180_000, 162_000, "accessory"),
)


@dataclass(frozen=True)
class ListingSpec:
    item_id: str
    product: ProductSpec
    platform: Platform
    seller_name: str
    url: str
    original_price: int
    rating_avg: float
    base_rate: float  # average units sold per day
    price_factor: float


@dataclass(frozen=True)
class PricePoint:
    recorded_at: datetime
    price: int
    original_price: int
    sold_count: int


@dataclass(frozen=True)
class MockReview:
    reviewer_name: str
    rating: int
    comment: str
    created_at: datetime
    expected_sentiment: Sentiment  # ground truth, used only to evaluate the analyzer; never exposed by the API


def _round_k(x: float) -> int:
    return max(1000, int(round(x / 1000.0)) * 1000)


# --------------------------------------------------------------------------- vocabulary
POS_OPEN = ["Mũ đẹp quá shop ơi.", "Hàng nhận được rất ưng ý.", "Mua lần 2 rồi,", "Sản phẩm xịn,", "Shop uy tín,", "Chuẩn hàng,"]
POS_CLOSE = ["Sẽ ủng hộ shop tiếp.", "5 sao cho shop.", "Recommend mọi người nên mua.", "Cảm ơn shop nhiều.", "Rất hài lòng."]
POS_COMMON = ["đóng gói kỹ", "giao nhanh", "đúng mô tả", "shop tư vấn nhiệt tình",
              "giá rẻ so với chất lượng", "hàng chính hãng", "đóng gói cẩn thận", "giao hàng nhanh"]
POS_HELMET = ["mũ chắc chắn", "đẹp, xịn", "kính trong, không xước", "lót mũ êm",
              "quai cài chắc", "mũ nhẹ đội không đau đầu", "sơn bóng đẹp"]
POS_ACC = ["chất lượng tốt", "dùng bền", "form chuẩn", "chống nắng tốt", "đường may chắc"]

NEG_OPEN = ["Thất vọng quá.", "Không như kỳ vọng.", "Hàng nhận được tệ,", "Mua về hối hận,", "Không nên mua,"]
NEG_CLOSE = ["Sẽ không mua lại.", "1 sao cho shop.", "Mọi người cân nhắc kỹ.", "Phí tiền.", "Shop xem lại chất lượng giùm."]
NEG_COMMON = ["giao chậm", "đóng gói sơ sài", "không giống hình", "hàng móp méo",
              "shop trả lời chậm", "tệ", "thất vọng về chất lượng"]
NEG_HELMET = ["kính xước", "vỡ kính", "mũ lỏng", "mùi nhựa nồng", "quai cài lỏng",
              "mũ nặng đội đau đầu", "sơn bong tróc"]
NEG_ACC = ["nhanh hỏng", "chất lượng kém", "bị lỗi đường may", "mau bong"]

NEU_OPEN = ["Sản phẩm tạm được,", "Bình thường,", "Cũng ổn,", "Dùng được,"]
NEU_CLOSE = ["Chưa dùng lâu nên chưa biết.", "Giá hơi cao so với mặt bằng.", "Tạm ổn thôi.", "Cho 3 sao."]
NEU_ASPECTS = ["giao hơi lâu nhưng sản phẩm ổn", "chất lượng tạm được", "đúng giá tiền",
               "giá hơi cao", "đóng gói bình thường", "tạm ổn"]

TEENCODE = {"không": "ko", "được": "đc", "sản phẩm": "sp", "mọi người": "mn",
            "với": "vs", "nhưng": "nhg", "quá": "qá", "luôn": "lun", "rất": "rát"}
_TEEN_RE = re.compile(r"\b(" + "|".join(map(re.escape, TEENCODE)) + r")\b", re.IGNORECASE)

NAME_STEMS = ["thanh", "minh", "hoang", "linh", "an", "quan", "trang", "huy", "nam", "mai", "tuan", "ngoc"]


def strip_accents(text: str) -> str:
    text = text.replace("đ", "d").replace("Đ", "D")
    return "".join(c for c in unicodedata.normalize("NFD", text) if unicodedata.category(c) != "Mn")


def _compose_comment(rng: random.Random, kind: str, sentiment: Sentiment) -> str:
    if sentiment is Sentiment.POSITIVE:
        pool = POS_COMMON + (POS_HELMET if kind == "helmet" else POS_ACC)
        opener, closer = rng.choice(POS_OPEN), rng.choice(POS_CLOSE)
        aspects = rng.sample(pool, rng.randint(1, 3))
    elif sentiment is Sentiment.NEGATIVE:
        pool = NEG_COMMON + (NEG_HELMET if kind == "helmet" else NEG_ACC)
        opener, closer = rng.choice(NEG_OPEN), rng.choice(NEG_CLOSE)
        aspects = rng.sample(pool, rng.randint(1, 3))
    else:
        opener, closer = rng.choice(NEU_OPEN), rng.choice(NEU_CLOSE)
        aspects = rng.sample(NEU_ASPECTS, rng.randint(1, 2))
    text = f"{opener} {', '.join(aspects)}. {closer}"
    if rng.random() < 0.45:  # teencode / abbreviations
        text = _TEEN_RE.sub(lambda m: TEENCODE[m.group(0).lower()], text.lower())
    if rng.random() < 0.10:  # unaccented, as many real reviewers type
        text = strip_accents(text)
    return text


# --------------------------------------------------------------------------- engine
class MockMarket:
    """Reproducible simulated marketplace across Shopee / Lazada / TikTok Shop."""

    def __init__(
        self,
        seed: int = 42,
        days: int = 30,
        points_per_day: int = 2,
        end: datetime | None = None,
        base_url: str = "http://localhost:9000",
        catalog: tuple[ProductSpec, ...] = CATALOG,
    ) -> None:
        self.seed, self.days, self.points_per_day = seed, days, points_per_day
        self.end = (end or utcnow()).replace(minute=0, second=0, microsecond=0)
        self.base_url = base_url.rstrip("/")
        self.catalog = catalog
        self._series_cache: dict[str, list[PricePoint]] = {}

    def _rng(self, *parts: object) -> random.Random:
        digest = hashlib.sha256(":".join(map(str, (self.seed, *parts))).encode()).hexdigest()
        return random.Random(int(digest[:16], 16))

    def listings(self) -> list[ListingSpec]:
        out: list[ListingSpec] = []
        for product in self.catalog:
            for platform in Platform:
                for idx, seller in enumerate(SELLERS[platform], start=1):
                    item_id = f"{PLATFORM_SLUG[platform]}-{product.sku}-{idx}"
                    rng = self._rng("listing", item_id)
                    rate = rng.uniform(8, 60) * min(2.0, (500_000 / product.base_price) ** 0.5)
                    out.append(ListingSpec(
                        item_id=item_id, product=product, platform=platform, seller_name=seller,
                        url=f"{self.base_url}/mock/items/{item_id}",
                        original_price=_round_k(product.base_price * 1.25 * (1 + rng.uniform(0, 0.1))),
                        rating_avg=round(rng.uniform(3.9, 4.9), 1),
                        base_rate=rate,
                        price_factor=PLATFORM_PRICE_FACTOR[platform] * (1 + rng.uniform(-0.05, 0.05)),
                    ))
        return out

    def price_series(self, spec: ListingSpec) -> list[PricePoint]:
        """days * points_per_day points ending exactly at `self.end` (oldest first)."""
        if spec.item_id in self._series_cache:
            return self._series_cache[spec.item_id]
        rng = self._rng("price", spec.item_id)
        ppd, n = self.points_per_day, self.days * self.points_per_day
        step = timedelta(hours=24 / ppd)

        flash: dict[int, float] = {}  # index -> discount depth
        for _ in range(rng.randint(1, 3)):
            start = rng.randrange(0, max(1, n - ppd * 2))
            depth = rng.uniform(0.12, 0.32)
            for i in range(start, min(n, start + rng.randint(ppd, ppd * 2))):
                flash[i] = max(flash.get(i, 0.0), depth)

        level, sold, points = 1.0, rng.randint(200, 5000), []
        for i in range(n):
            level += (1 - level) * 0.15 + rng.gauss(0, 0.008)  # mean-reverting walk
            level = min(1.12, max(0.90, level))
            depth = flash.get(i, 0.0)
            price = _round_k(spec.product.base_price * spec.price_factor * level * (1 - depth))
            mean = spec.base_rate / ppd * (1 + 4 * depth)  # flash sales boost sales
            sold += max(0, int(rng.gauss(mean, mean * 0.4)))
            points.append(PricePoint(self.end - step * (n - 1 - i), price, spec.original_price, sold))
        self._series_cache[spec.item_id] = points
        return points

    def live_quote(self, spec: ListingSpec, at: datetime | None = None) -> PricePoint:
        """Current quote; stable within the same UTC hour, ~10% chance of a deep drop per hour."""
        at = at or utcnow()
        rng = self._rng("live", spec.item_id, at.strftime("%Y%m%d%H"))
        last = self.price_series(spec)[-1]
        price = last.price * (1 + rng.gauss(0, 0.01))
        if rng.random() < 0.10:
            price *= 1 - rng.uniform(0.15, 0.30)
        return PricePoint(at, _round_k(price), spec.original_price,
                          last.sold_count + rng.randint(0, int(spec.base_rate) + 1))

    def reviews(self, spec: ListingSpec, count: int = 25, until: datetime | None = None) -> list[MockReview]:
        rng = self._rng("reviews", spec.item_id)
        until = until or self.end
        quality = (spec.rating_avg - 3.5) / 1.5
        p_pos = 0.55 + 0.35 * quality
        p_neg = (1 - p_pos) * 0.55
        out: list[MockReview] = []
        for _ in range(count):
            r = rng.random()
            sentiment = (Sentiment.POSITIVE if r < p_pos
                         else Sentiment.NEGATIVE if r < p_pos + p_neg else Sentiment.NEUTRAL)
            rating = {Sentiment.POSITIVE: rng.choice([5, 5, 5, 4]),
                      Sentiment.NEUTRAL: 3,
                      Sentiment.NEGATIVE: rng.choice([1, 1, 2])}[sentiment]
            stem = rng.choice(NAME_STEMS) + str(rng.randint(0, 99))
            out.append(MockReview(
                reviewer_name=f"{stem[0]}{'*' * rng.randint(3, 6)}{stem[-1]}",
                rating=rating,
                comment=_compose_comment(rng, spec.product.kind, sentiment),
                created_at=until - timedelta(minutes=rng.randint(0, self.days * 24 * 60)),
                expected_sentiment=sentiment,
            ))
        return sorted(out, key=lambda x: x.created_at, reverse=True)


def build_item_payload(spec: ListingSpec, quote: PricePoint) -> dict[str, Any]:
    """JSON shape served by the mock storefront (mimics a marketplace item-detail API)."""
    discount = round((1 - quote.price / quote.original_price) * 100, 1) if quote.original_price else 0.0
    return {
        "item_id": spec.item_id,
        "platform": spec.platform.value,
        "sku": spec.product.sku,
        "name": spec.product.name,
        "shop": {"name": spec.seller_name},
        "price": {"current": quote.price, "original": quote.original_price, "discount_pct": discount},
        "sold": quote.sold_count,
        "rating": spec.rating_avg,
        "fetched_at": quote.recorded_at.isoformat(),
    }


def build_reviews_payload(spec: ListingSpec, rows: list[MockReview], page: int, limit: int) -> dict[str, Any]:
    """Paged review JSON (ground-truth sentiment is deliberately NOT included)."""
    chunk = rows[(page - 1) * limit: page * limit]
    return {
        "item_id": spec.item_id, "page": page, "total": len(rows),
        "reviews": [{"author": r.reviewer_name, "rating": r.rating, "comment": r.comment,
                     "created_at": r.created_at.isoformat()} for r in chunk],
    }
