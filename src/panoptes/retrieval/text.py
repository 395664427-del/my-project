"""文本归一化与词法匹配（004 P1）。

诚实边界：这里的向量/评分是**词法**的，不是语义嵌入。中文用单字 + 双字
（不依赖 jieba，避免为了 P1 引入运行时依赖）；英文/数字按词切分。查询与
索引必须使用同一套 `normalize_text`/`tokenize`，否则评分不可复现。
"""

from __future__ import annotations

import re
import unicodedata

_CJK = r"\u3400-\u4dbf\u4e00-\u9fff"
_CJK_CHAR_RE = re.compile(f"[{_CJK}]")
_WORD_RE = re.compile(r"[a-z0-9]+(?:[._+-][a-z0-9]+)*")
_SPACE_RE = re.compile(r"\s+")

#: 只从评分里去掉，不影响原文/短语命中。中英各一小张，刻意保持可审计。
_STOP = {
    "的", "了", "在", "是", "和", "与", "及", "或", "有", "无", "被", "把", "将",
    "一个", "这个", "那个", "画面", "视频", "视频中", "进行", "发生",
    "a", "an", "the", "is", "are", "was", "were", "of", "to", "in", "on",
    "at", "for", "and", "or", "with", "by", "from", "this", "that",
}


def normalize_text(text: str) -> str:
    """NFKC + 小写 + 折叠空白；保留中文标点以便短语匹配。"""
    raw = unicodedata.normalize("NFKC", str(text or ""))
    return _SPACE_RE.sub(" ", raw.strip().lower())


def tokenize(text: str) -> list[str]:
    """返回去重后的词法 token（保持首次出现顺序）。

    中文：每个汉字 + 相邻双字；英文：词（允许 `rear-end`/`v2.1` 这类连接）。
    """
    norm = normalize_text(text)
    out: list[str] = []
    seen: set[str] = set()

    def add(token: str) -> None:
        if token and token not in seen:
            seen.add(token)
            out.append(token)

    # 英文/数字词
    for match in _WORD_RE.finditer(norm):
        add(match.group(0))

    # 中文单字 + 双字（在去掉英文/数字后的字符流上滑窗）
    chars = [c for c in norm if _CJK_CHAR_RE.match(c)]
    for ch in chars:
        add(ch)
    for a, b in zip(chars, chars[1:], strict=False):
        add(a + b)
    return out


def query_terms(text: str) -> list[str]:
    """评分用 token：去掉停用词与「全是停用词」的双字；全被去掉时回退到单字/词。

    中文单字只在整条查询没有多字中文词时才保留：否则「红色毛衣」会被拆出
    「色」，命中报告里任意「深色/白色」都算相关，造成跨场景假阳性。
    """
    tokens = tokenize(text)
    kept = [
        t for t in tokens
        if t not in _STOP and not (len(t) == 2 and all(ch in _STOP for ch in t))
    ]
    has_cjk_phrase = any(
        len(t) >= 2 and all(_CJK_CHAR_RE.match(ch) for ch in t) for t in kept
    )
    if has_cjk_phrase:
        kept = [t for t in kept if not (len(t) == 1 and _CJK_CHAR_RE.match(t))]
    if kept:
        return kept
    fallback = [
        t for t in tokens
        if len(t) == 1 or not all(ch in _STOP for ch in t)
    ]
    return fallback or tokens


def term_set(text: str) -> set[str]:
    return set(query_terms(text))


def phrase(text: str) -> str:
    """短语匹配用的归一化串：只保留中英文与数字，去掉标点/空白。"""
    norm = normalize_text(text)
    return "".join(c for c in norm if _CJK_CHAR_RE.match(c) or c.isalnum())


def score_document(
    query: str,
    *,
    title_zh: str = "",
    title_en: str = "",
    snippet_zh: str = "",
    snippet_en: str = "",
    text_norm: str = "",
) -> float:
    """0..1 的词法相关度。

    权重：标题 3、摘要/实体 2、正文 1。每个查询词取它在最高权重字段的命中，
    再除以理论上限；短语命中加 0.12（标题）或 0.08（摘要/正文）。这样同一查询
    在不同长度的记录上分数可比，且不会因为正文重复堆词而无限增大。
    """
    terms = query_terms(query)
    if not terms:
        return 0.0

    title_tokens = set(tokenize(f"{title_zh} {title_en}"))
    snippet_tokens = set(tokenize(f"{snippet_zh} {snippet_en}"))
    body_tokens = set(tokenize(text_norm))

    total = 0.0
    for term in terms:
        if term in title_tokens:
            total += 3.0
        elif term in snippet_tokens:
            total += 2.0
        elif term in body_tokens:
            total += 1.0
    score = total / (len(terms) * 3.0)

    phrase_norm = phrase(query)
    if len(phrase_norm) >= 2:
        if phrase_norm in phrase(f"{title_zh} {title_en}"):
            score += 0.12
        elif phrase_norm in phrase(f"{snippet_zh} {snippet_en} {text_norm}"):
            score += 0.08

    return max(0.0, min(1.0, round(score, 6)))


def make_snippet(text: str, query: str, *, limit: int = 240) -> str:
    """围绕首个命中词截一段；没有命中就取开头。不改变原文语义。"""
    raw = str(text or "").strip()
    if not raw:
        return ""
    if len(raw) <= limit:
        return raw
    needles = [t for t in query_terms(query) if len(t) >= 2]
    low = raw.lower()
    pos = -1
    for needle in needles:
        pos = low.find(needle.lower())
        if pos >= 0:
            break
    if pos < 0:
        return raw[:limit].rstrip() + "…"
    start = max(0, pos - limit // 3)
    end = min(len(raw), start + limit)
    prefix = "…" if start > 0 else ""
    suffix = "…" if end < len(raw) else ""
    return f"{prefix}{raw[start:end].strip()}{suffix}"
