"""Vietnamese text normalisation: lowercase -> strip accents -> expand teencode.

Working on accent-stripped text makes 'không xước' and 'khong xuoc' (very common in real reviews)
match the same lexicon entry.
"""
from __future__ import annotations

import re
import unicodedata

TEENCODE: dict[str, list[str]] = {
    "ko": ["khong"], "k": ["khong"], "kh": ["khong"], "khg": ["khong"], "hk": ["khong"], "hok": ["khong"],
    "dc": ["duoc"], "dk": ["duoc"],
    "sp": ["san", "pham"], "mn": ["moi", "nguoi"], "vs": ["voi"], "nhg": ["nhung"],
    "qa": ["qua"], "lun": ["luon"], "j": ["gi"],
    "oke": ["ok"], "okie": ["ok"], "okla": ["ok"], "tks": ["cam", "on"], "thanks": ["cam", "on"],
}
_TOKEN_RE = re.compile(r"[a-z0-9]+")


def strip_accents(text: str) -> str:
    text = text.replace("đ", "d").replace("Đ", "D")
    return "".join(c for c in unicodedata.normalize("NFD", text) if unicodedata.category(c) != "Mn")


def tokenize(text: str) -> list[str]:
    tokens: list[str] = []
    for tok in _TOKEN_RE.findall(strip_accents(text.lower())):
        tokens.extend(TEENCODE.get(tok, [tok]))
    return tokens


def normalize_text(text: str) -> str:
    return " ".join(tokenize(text))
