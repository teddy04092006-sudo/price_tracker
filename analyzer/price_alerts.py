"""Pure price-anomaly detection (no DB): below target price and/or sharp drop vs recent median."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from statistics import median
from typing import Sequence


@dataclass(frozen=True)
class AlertSignal:
    reasons: list[str]          # "below_target" | "sharp_drop"
    reference_price: float
    drop_pct: float             # 0..1 relative to reference
    severity: str               # "critical" | "warning"


@dataclass(frozen=True)
class PriceAlert:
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


def detect_price_alert(*, current: float, history: Sequence[float], target_price: float,
                       drop_threshold: float = 0.15) -> AlertSignal | None:
    """`history` = earlier prices of the same listing (oldest first), excluding `current`."""
    if current <= 0:
        return None
    if len(history) >= 3:
        reference = float(median(history))
    elif history:
        reference = float(history[-1])
    else:
        reference = float(current)
    drop = max(0.0, (reference - current) / reference) if reference > 0 else 0.0
    reasons = []
    if current < target_price:
        reasons.append("below_target")
    if drop >= drop_threshold:
        reasons.append("sharp_drop")
    if not reasons:
        return None
    severity = "critical" if len(reasons) == 2 or drop >= 0.25 else "warning"
    return AlertSignal(reasons, reference, round(drop, 4), severity)
