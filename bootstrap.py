"""One-shot setup: create tables, seed 30 days of mock history, train + apply sentiment analysis.

    python bootstrap.py            # idempotent
    python bootstrap.py --reset    # drop everything and rebuild
"""
from __future__ import annotations

import argparse
import logging

from analyzer.pipeline import analyze_pending, train_from_db
from config import settings
from database.models import Base
from database.seed import seed_database
from database.session import get_engine, init_db, session_scope

log = logging.getLogger(__name__)


def bootstrap(*, reset: bool = False, seed: bool = True) -> dict:
    if reset:
        Base.metadata.drop_all(get_engine())
    init_db()
    info: dict = {}
    with session_scope() as s:
        if seed:
            info["seed"] = seed_database(s, days=settings.history_days, seed=settings.mock_seed).__dict__
        info["training"] = train_from_db(s)
        info["scored_reviews"] = analyze_pending(s)
    return info


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--reset", action="store_true")
    ap.add_argument("--no-seed", action="store_true")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO)
    print(bootstrap(reset=a.reset, seed=not a.no_seed))
