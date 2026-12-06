"""Normalise raw marketplace payloads into typed snapshots.

To plug in a real marketplace, add a parser for its JSON/HTML shape that returns the same
`ItemSnapshot` / `ReviewSnapshot` types; the crawler, persistence and analyzer stay unchanged.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any


class ParseError(ValueError):
    """Payload does not look like a valid item/review response (e.g. a block page)."""


@dataclass(frozen=True)
class ItemSnapshot:
    item_id: str
    seller_name: str
    price: int
    original_price: int
    sold_count: int
    rating: float
    fetched_at: datetime


@dataclass(frozen=True)
class ReviewSnapshot:
    reviewer_name: str
    rating: int
    comment: str
    created_at: datetime


def parse_item_payload(p: Any) -> ItemSnapshot:
    try:
        price = int(p["price"]["current"])
        original = int(p["price"].get("original") or price)
        if price <= 0:
            raise ParseError(f"non-positive price {price}")
        return ItemSnapshot(
            item_id=str(p["item_id"]), seller_name=str(p["shop"]["name"]), price=price,
            original_price=original, sold_count=int(p.get("sold", 0)),
            rating=float(p.get("rating", 0.0)), fetched_at=datetime.fromisoformat(p["fetched_at"]),
        )
    except ParseError:
        raise
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise ParseError(f"bad item payload: {exc!r}") from exc


def parse_reviews_payload(p: Any) -> list[ReviewSnapshot]:
    try:
        out = []
        for r in p["reviews"]:
            rating = int(r["rating"])
            if not 1 <= rating <= 5:
                raise ParseError(f"rating out of range: {rating}")
            out.append(ReviewSnapshot(str(r["author"]), rating, str(r["comment"]).strip(),
                                      datetime.fromisoformat(r["created_at"])))
        return out
    except ParseError:
        raise
    except (KeyError, TypeError, ValueError) as exc:
        raise ParseError(f"bad reviews payload: {exc!r}") from exc
