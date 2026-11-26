"""词法分词与评分（004 P1）。"""

from __future__ import annotations

from panoptes.retrieval.text import (
    make_snippet,
    normalize_text,
    query_terms,
    score_document,
    tokenize,
)


def test_normalize_nfkc_and_case():
    assert normalize_text("  ＡＢＣ　白色  ") == "abc 白色"


def test_tokenize_chinese_unigrams_and_bigrams():
    tokens = tokenize("白色面包车")
    assert "白" in tokens
    assert "白色" in tokens
    assert "面包" in tokens
    assert "包车" in tokens


def test_tokenize_latin_words_and_numbers():
    tokens = tokenize("White van v2.1 rear-end")
    assert "white" in tokens
    assert "van" in tokens
    assert "v2.1" in tokens
    assert "rear-end" in tokens


def test_query_terms_drop_stopwords_but_keep_fallback():
    assert "的" not in query_terms("白色 的 车")
    assert query_terms("的 了") == ["的", "了"]


def test_score_prefers_title_over_snippet_over_body():
    title = score_document("碰撞", title_zh="机动车碰撞", snippet_zh="", text_norm="")
    snippet = score_document("碰撞", title_zh="事件", snippet_zh="发生碰撞", text_norm="")
    body = score_document("碰撞", title_zh="事件", snippet_zh="描述", text_norm="发生碰撞")
    assert title > snippet > body > 0


def test_score_phrase_bonus():
    with_phrase = score_document("白色面包车", title_zh="白色面包车倒车", text_norm="")
    without_phrase = score_document("白色面包车", title_zh="白色 车辆", text_norm="")
    assert with_phrase > without_phrase


def test_score_empty_query_is_zero():
    assert score_document("", title_zh="碰撞") == 0.0


def test_snippet_centers_on_hit():
    text = "前文" * 100 + "白色面包车" + "后文" * 100
    snippet = make_snippet(text, "白色面包车", limit=60)
    assert "白色面包车" in snippet
    assert snippet.startswith("…") and snippet.endswith("…")
