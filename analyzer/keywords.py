"""Top praise / complaint phrases per product, taken from lexicon aspect matches."""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Iterable

from analyzer.lexicon import Lexicon

MIN_ABS_WEIGHT = 0.4


@dataclass
class KeywordSummary:
    praise: list[tuple[str, int]] = field(default_factory=list)
    complaints: list[tuple[str, int]] = field(default_factory=list)


def extract_keywords(texts: Iterable[str], top_n: int = 10, lexicon: Lexicon | None = None) -> KeywordSummary:
    lex = lexicon or Lexicon()
    praise: Counter[str] = Counter()
    complaints: Counter[str] = Counter()
    for text in texts:
        seen: set[tuple[str, bool]] = set()  # count a phrase once per review
        for m in lex.match(text):
            if not m.aspect or abs(m.weight) < MIN_ABS_WEIGHT or (m.display, m.negated) in seen:
                continue
            seen.add((m.display, m.negated))
            label = f"không {m.display}" if m.negated else m.display
            (praise if m.weight > 0 else complaints)[label] += 1
    return KeywordSummary(praise.most_common(top_n), complaints.most_common(top_n))
