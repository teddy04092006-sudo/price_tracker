from datetime import datetime

import pytest

from analyzer.keywords import extract_keywords
from analyzer.lexicon import Lexicon
from analyzer.price_alerts import detect_price_alert
from analyzer.sentiment import HybridSentimentAnalyzer
from analyzer.text_utils import normalize_text, tokenize
from database.enums import Sentiment
from scraper.mock_engine import MockMarket

P, N, U = Sentiment.POSITIVE, Sentiment.NEGATIVE, Sentiment.NEUTRAL


def reviews(seed=42, n=25):
    m = MockMarket(seed=seed, end=datetime(2026, 12, 4, 12))
    return [r for s in m.listings() for r in m.reviews(s, n)]


def test_normalisation_handles_accents_and_teencode():
    assert normalize_text("Hàng KHÔNG đẹp, ko đc") == "hang khong dep khong duoc"
    assert tokenize("sp tốt mn ơi") == ["san", "pham", "tot", "moi", "nguoi", "oi"]


@pytest.mark.parametrize("text,expected", [
    ("Mũ đẹp quá, giao nhanh, đóng gói kỹ", P),
    ("mu dep qua giao nhanh dong goi ky", P),                  # no accents
    ("Kính trong, không xước, quai cài chắc", P),              # 'không xước' is POSITIVE as a phrase
    ("Thất vọng, kính xước, giao chậm", N),
    ("hàng ko đẹp", N),                                        # negation flips a positive word
    ("không hài lòng, vỡ kính", N),
    ("Sản phẩm bình thường, tạm ổn", U),
    ("Đi mưa về hỏng luôn", N),
])
def test_lexicon_polarity(text, expected):
    assert HybridSentimentAnalyzer().analyze(text).label is expected


def test_lexicon_accuracy_on_mock_ground_truth():
    rows = reviews()
    res = HybridSentimentAnalyzer().analyze_many([r.comment for r in rows])
    acc = sum(x.label is r.expected_sentiment for x, r in zip(res, rows)) / len(rows)
    assert acc >= 0.97


def test_hybrid_model_trains_and_generalises():
    pytest.importorskip("sklearn")
    train, test = reviews(42), reviews(7)
    a = HybridSentimentAnalyzer()
    metrics = a.fit([r.comment for r in train], [r.rating for r in train])
    assert a.has_model and metrics["cv_accuracy"] > 0.95
    res = a.analyze_many([r.comment for r in test])
    assert sum(x.label is r.expected_sentiment for x, r in zip(res, test)) / len(test) >= 0.97
    # lexicon silent -> model decides alone
    r = a.analyze("zzz qqq")
    assert r.hits == 0 and r.model_score is not None


def test_model_roundtrip(tmp_path):
    pytest.importorskip("sklearn")
    rows = reviews()
    a = HybridSentimentAnalyzer()
    a.fit([r.comment for r in rows], [r.rating for r in rows])
    a.save(tmp_path / "m.pkl")
    b = HybridSentimentAnalyzer.load(tmp_path / "m.pkl")
    assert a.analyze("đẹp xịn").score == b.analyze("đẹp xịn").score


def test_keywords_top_praise_and_complaints():
    rows = reviews()
    kw = extract_keywords([r.comment for r in rows], top_n=8)
    praise = {k for k, _ in kw.praise}
    complaints = {k for k, _ in kw.complaints}
    assert {"đẹp", "giao nhanh", "đóng gói kỹ"} <= praise
    assert {"giao chậm", "đóng gói sơ sài"} <= complaints
    assert praise.isdisjoint(complaints)
    neg = extract_keywords(["Hàng không đẹp, ko xước"])
    assert ("không đẹp", 1) in neg.complaints


def test_lexicon_phrase_longest_match():
    ms = Lexicon().match("kính trong không xước")
    assert [m.display for m in ms] == ["kính trong", "không xước"] and all(m.weight > 0 for m in ms)


def test_price_alert_rules():
    hist = [100] * 10
    assert detect_price_alert(current=98, history=hist, target_price=90) is None
    a = detect_price_alert(current=80, history=hist, target_price=90)
    assert a.reasons == ["below_target", "sharp_drop"] and a.severity == "critical" and a.drop_pct == 0.2
    b = detect_price_alert(current=95, history=hist, target_price=99)
    assert b.reasons == ["below_target"] and b.severity == "warning"
    c = detect_price_alert(current=84, history=hist, target_price=50)
    assert c.reasons == ["sharp_drop"]
    assert detect_price_alert(current=0, history=hist, target_price=90) is None
    assert detect_price_alert(current=100, history=[], target_price=90) is None
    # a price that was always low is not a "drop"
    assert detect_price_alert(current=60, history=[60] * 6, target_price=50) is None
