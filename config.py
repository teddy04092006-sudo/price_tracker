"""Central configuration (12-factor: everything overridable via environment variables)."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import datetime, timezone


def utcnow() -> datetime:
    """Naive UTC timestamp (SQLite drops tzinfo, so we store naive UTC everywhere)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _flag(name: str, default: str = "1") -> bool:
    return os.getenv(name, default).strip().lower() not in ("0", "false", "no", "")


def _list(name: str) -> tuple[str, ...]:
    return tuple(p.strip() for p in os.getenv(name, "").split(",") if p.strip())


@dataclass(frozen=True)
class Settings:
    database_url: str = os.getenv("DATABASE_URL", "sqlite:///./data/tracker.db")
    # Mock storefront is mounted inside the API app, so the default points at the API.
    mock_base_url: str = os.getenv("MOCK_BASE_URL", "http://localhost:8000")
    mock_seed: int = int(os.getenv("MOCK_SEED", "42"))
    mock_failure_rate: float = float(os.getenv("MOCK_FAILURE_RATE", "0.15"))
    enable_mock_storefront: bool = field(default_factory=lambda: _flag("ENABLE_MOCK_STOREFRONT"))
    history_days: int = int(os.getenv("HISTORY_DAYS", "30"))
    own_seller: str = os.getenv("OWN_SELLER_NAME", "HCKT Official")  # everyone else = competitor
    scan_interval_minutes: int = int(os.getenv("SCAN_INTERVAL_MINUTES", "15"))
    alert_drop_threshold: float = float(os.getenv("ALERT_DROP_THRESHOLD", "0.15"))
    crawler_concurrency: int = int(os.getenv("CRAWLER_CONCURRENCY", "8"))
    proxy_urls: tuple[str, ...] = field(default_factory=lambda: _list("PROXY_URLS"))
    model_path: str = os.getenv("MODEL_PATH", "./data/sentiment_model.pkl")
    api_url: str = os.getenv("API_URL", "http://localhost:8000")


settings = Settings()
