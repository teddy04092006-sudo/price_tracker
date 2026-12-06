"""Vietnamese e-commerce sentiment lexicon (phrase-level, with negation & intensifier handling).

Entries are (display phrase, weight in [-1, 1]). Matching is longest-n-gram-first on accent-stripped
tokens, so "không xước" (positive) wins over a negated "xước". Extend RAW_ENTRIES to widen coverage.
"""
from __future__ import annotations

from dataclasses import dataclass

from analyzer.text_utils import tokenize

RAW_ENTRIES: tuple[tuple[str, float], ...] = (
    # ---- positive: service / logistics
    ("đóng gói kỹ", 0.6), ("đóng gói cẩn thận", 0.6), ("giao nhanh", 0.6), ("giao hàng nhanh", 0.6),
    ("đúng mô tả", 0.6), ("tư vấn nhiệt tình", 0.6), ("nhiệt tình", 0.5), ("giá rẻ so với chất lượng", 0.7),
    ("giá rẻ", 0.5), ("hàng chính hãng", 0.6), ("chính hãng", 0.5), ("uy tín", 0.6), ("chuẩn hàng", 0.6),
    ("đúng giá tiền", 0.05),
    # ---- positive: product
    ("mũ chắc chắn", 0.7), ("chắc chắn", 0.6), ("đẹp", 0.6), ("xịn", 0.6), ("kính trong", 0.5),
    ("không xước", 0.6), ("lót mũ êm", 0.5), ("quai cài chắc", 0.6), ("mũ nhẹ", 0.5),
    ("đội không đau đầu", 0.6), ("sơn bóng", 0.4), ("chất lượng tốt", 0.7), ("dùng bền", 0.6), ("bền", 0.5),
    ("form chuẩn", 0.6), ("chống nắng tốt", 0.5), ("đường may chắc", 0.6), ("tốt", 0.5), ("chuẩn", 0.4),
    # ---- positive: general
    ("ưng ý", 0.7), ("hài lòng", 0.7), ("ủng hộ", 0.5), ("recommend", 0.6), ("nên mua", 0.6),
    ("mua lần 2", 0.5), ("5 sao", 0.7), ("cảm ơn", 0.3), ("ok", 0.3), ("ổn", 0.3),
    # ---- negative: service / logistics
    ("giao chậm", -0.6), ("giao hơi lâu", -0.3), ("giao lâu", -0.5), ("đóng gói sơ sài", -0.6),
    ("sơ sài", -0.5), ("không giống hình", -0.7), ("không đúng mô tả", -0.7), ("hàng móp méo", -0.7),
    ("móp méo", -0.7), ("trả lời chậm", -0.5), ("chậm", -0.4), ("cân nhắc", -0.3), ("xem lại", -0.4),
    # ---- negative: product
    ("kính xước", -0.8), ("xước", -0.6), ("vỡ kính", -0.9), ("bị vỡ", -0.8), ("mũ lỏng", -0.7),
    ("quai cài lỏng", -0.7), ("bị lỏng", -0.6), ("mùi nhựa nồng", -0.7), ("mùi nhựa", -0.5),
    ("mũ nặng", -0.5), ("đau đầu", -0.6), ("sơn bong tróc", -0.8), ("bong tróc", -0.8), ("nhanh hỏng", -0.8),
    ("hỏng", -0.7), ("chất lượng kém", -0.8), ("kém", -0.6), ("lỗi đường may", -0.7), ("mau bong", -0.7),
    ("hàng giả", -0.9), ("lừa đảo", -0.9),
    # ---- negative: general
    ("tệ", -0.8), ("thất vọng về chất lượng", -0.9), ("thất vọng", -0.8), ("hối hận", -0.8),
    ("không nên mua", -0.8), ("không như kỳ vọng", -0.7), ("phí tiền", -0.8), ("không mua lại", -0.7),
    ("không hài lòng", -0.8), ("1 sao", -0.7),
    # ---- neutral / mildly hedged
    ("tạm được", 0.05), ("bình thường", 0.0), ("cũng ổn", 0.05), ("tạm ổn", 0.05), ("dùng được", 0.05),
    ("giá hơi cao", -0.1), ("chưa dùng lâu", 0.0), ("chưa biết", 0.0), ("3 sao", 0.0),
)

# Matched phrases that carry sentiment but are not product/service aspects -> excluded from keyword lists.
NON_ASPECT = {"cảm ơn", "ok", "ổn", "5 sao", "1 sao", "3 sao", "recommend", "nên mua", "ủng hộ", "mua lần 2",
              "hài lòng", "ưng ý", "tệ", "hối hận", "phí tiền", "thất vọng", "cân nhắc", "xem lại",
              "không nên mua", "không mua lại", "không hài lòng", "bình thường", "tạm được", "tạm ổn",
              "cũng ổn", "dùng được", "chưa biết", "chưa dùng lâu", "không như kỳ vọng"}

NEGATORS = {"khong", "chang", "chua"}
NEGATION_FILLERS = {"co", "hay", "duoc"}
INTENSIFIERS = {"rat", "cuc", "sieu", "that"}
NEGATION_FACTOR, INTENSIFIER_FACTOR = -0.7, 1.3


@dataclass(frozen=True)
class Match:
    display: str
    weight: float      # effective weight after negation / intensifier
    negated: bool
    aspect: bool


class Lexicon:
    def __init__(self, entries: tuple[tuple[str, float], ...] = RAW_ENTRIES) -> None:
        self._table = {tuple(tokenize(d)): (d, w) for d, w in entries}
        self._max_n = max(len(k) for k in self._table)

    def match(self, text: str) -> list[Match]:
        toks, i, out = tokenize(text), 0, []
        while i < len(toks):
            hit = None
            for n in range(min(self._max_n, len(toks) - i), 0, -1):
                hit = self._table.get(tuple(toks[i:i + n]))
                if hit:
                    break
            if not hit:
                i += 1
                continue
            display, weight = hit
            j = i - 1
            while j >= 0 and toks[j] in NEGATION_FILLERS:
                j -= 1
            negated = j >= 0 and toks[j] in NEGATORS and toks[i] not in NEGATORS and weight != 0
            if negated:
                weight *= NEGATION_FACTOR
            if weight != 0 and ((i > 0 and toks[i - 1] in INTENSIFIERS) or
                                (i + n < len(toks) and toks[i + n] == "qua")):
                weight *= INTENSIFIER_FACTOR
            out.append(Match(display, weight, negated, display not in NON_ASPECT))
            i += n
        return out
