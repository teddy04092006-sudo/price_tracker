"""Pure-Python enums (no SQLAlchemy import, so the mock engine can use them standalone)."""
from __future__ import annotations

from enum import Enum


class Platform(str, Enum):
    SHOPEE = "Shopee"
    LAZADA = "Lazada"
    TIKTOK_SHOP = "TikTok Shop"


class Sentiment(str, Enum):
    POSITIVE = "Positive"
    NEUTRAL = "Neutral"
    NEGATIVE = "Negative"
