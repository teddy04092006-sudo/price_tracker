"""Hybrid Vietnamese sentiment analyzer = rule-based lexicon + TF-IDF/LogReg model (scikit-learn).

* Lexicon: precise, explainable, handles negation/intensifiers/teencode; works with zero training.
* Model  : learns from the star ratings of scraped reviews (distant supervision, TEXT ONLY features),
           so it generalises to phrasing the lexicon does not know.
Blend: score = w*lexicon + (1-w)*model; if the lexicon has no hit, the model decides alone.
"""
from __future__ import annotations

import math
import pickle
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from analyzer.lexicon import Lexicon
from analyzer.text_utils import normalize_text
from database.enums import Sentiment

ALPHA = 1.5        # VADER-style squashing constant
NEUTRAL_BAND = 0.25


def rating_to_label(rating: int) -> str:
    return (Sentiment.POSITIVE if rating >= 4 else Sentiment.NEGATIVE if rating <= 2 else Sentiment.NEUTRAL).value


def score_to_label(score: float, band: float = NEUTRAL_BAND) -> Sentiment:
    return Sentiment.POSITIVE if score >= band else Sentiment.NEGATIVE if score <= -band else Sentiment.NEUTRAL


@dataclass(frozen=True)
class SentimentResult:
    label: Sentiment
    score: float                 # -1 .. 1
    lexicon_score: float
    model_score: float | None
    hits: int                    # lexicon matches


class HybridSentimentAnalyzer:
    def __init__(self, lexicon: Lexicon | None = None, model=None, lexicon_weight: float = 0.6) -> None:
        self.lexicon = lexicon or Lexicon()
        self.model = model
        self.lexicon_weight = lexicon_weight

    @property
    def has_model(self) -> bool:
        return self.model is not None

    # ---------------------------------------------------------------- scoring
    def _lexicon(self, text: str) -> tuple[float, int]:
        matches = self.lexicon.match(text)
        raw = sum(m.weight for m in matches)
        return raw / math.sqrt(raw * raw + ALPHA), len(matches)

    def _model_scores(self, texts: Sequence[str]) -> list[float]:
        probs = self.model.predict_proba([normalize_text(t) for t in texts])
        idx = {c: i for i, c in enumerate(self.model.classes_)}
        pos, neg = idx.get(Sentiment.POSITIVE.value), idx.get(Sentiment.NEGATIVE.value)
        return [(p[pos] if pos is not None else 0.0) - (p[neg] if neg is not None else 0.0) for p in probs]

    def analyze_many(self, texts: Sequence[str]) -> list[SentimentResult]:
        if not texts:
            return []
        lex = [self._lexicon(t) for t in texts]
        mod = self._model_scores(texts) if self.has_model else [None] * len(texts)
        out = []
        for (ls, hits), ms in zip(lex, mod):
            if ms is None:
                score = ls
            elif hits == 0:
                score = ms
            else:
                score = self.lexicon_weight * ls + (1 - self.lexicon_weight) * ms
            out.append(SentimentResult(score_to_label(score), round(score, 4), round(ls, 4),
                                       None if ms is None else round(ms, 4), hits))
        return out

    def analyze(self, text: str) -> SentimentResult:
        return self.analyze_many([text])[0]

    # --------------------------------------------------------------- training
    def fit(self, texts: Sequence[str], ratings: Sequence[int]) -> dict:
        """Train on star ratings (text-only features). Raises ValueError if data is unusable."""
        from sklearn.feature_extraction.text import TfidfVectorizer
        from sklearn.linear_model import LogisticRegression
        from sklearn.model_selection import cross_val_score
        from sklearn.pipeline import make_pipeline

        labels = [rating_to_label(r) for r in ratings]
        counts = Counter(labels)
        if len(counts) < 2:
            raise ValueError("need at least two sentiment classes to train")
        X = [normalize_text(t) for t in texts]
        pipe = make_pipeline(
            TfidfVectorizer(ngram_range=(1, 3), min_df=2, sublinear_tf=True),
            LogisticRegression(max_iter=1000, class_weight="balanced"),
        )
        cv = None
        if min(counts.values()) >= 3:
            cv = float(cross_val_score(pipe, X, labels, cv=3).mean())
        pipe.fit(X, labels)
        self.model = pipe
        return {"samples": len(X), "classes": dict(counts), "cv_accuracy": cv}

    def save(self, path: str | Path) -> None:
        if self.model is None:
            raise ValueError("no trained model to save")
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        with open(path, "wb") as fh:
            pickle.dump(self.model, fh)

    @classmethod
    def load(cls, path: str | Path, **kwargs) -> "HybridSentimentAnalyzer":
        """Load a locally-trained model (pickle: only load files produced by this project)."""
        with open(path, "rb") as fh:
            return cls(model=pickle.load(fh), **kwargs)
