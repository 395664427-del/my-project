"""三套词表的唯一映射（033 T062 / FR-063 / design §9.1）。

**只允许一套映射**。仓库里同时存在三种语境，写法各不相同：

| 语境 | 取值 | 备注 |
|---|---|---|
| 结论状态（032 账本） | `confirmed` / `suspected` / `unreviewed` | claim 里的 `status` |
| 复核裁决（033 复核员） | `supported` / `unsupported` / `undecidable` | verifier 的输出 |
| 031 裁决（`agent.verdict`） | `confirmed` / `rejected` / `unreviewed` | 场景包裁决 |

唯一映射（design §9.1）：

```
supported   ↔ confirmed   ↔ confirmed
unsupported ↔ suspected   ↔ rejected      # 且不进正文（由 body/promotable 判据另行执行）
undecidable ↔ unreviewed  ↔ unreviewed
```

三条纪律：

1. **未知值报错**：未知词或未知取值一律抛 `UnknownState` / `UnknownVocabulary`，
   绝不静默回退到 `unreviewed`——静默回退会把"复核崩了"写成"证据不足"。
2. **双向可逆**：三种词表都经 `map_state()` 单函数换行；`validate_mapping()` 在导入时
   自检双射（每个取值在每个方向都有唯一像），任何漂移立即失败。
3. **序列化补充不是第四套词**：032 `answer.schema.json` 的 `review.verdict` 枚举是
   `supported / unsupported / unreviewed`（没有 `undecidable` 字面量）。`to_review_verdict()`
   只负责这条序列化规则（`undecidable → unreviewed`），不是新的词表。
"""

from __future__ import annotations

from typing import Any

from .. import verdict as verdict_mod

#: 结论状态（032）。
CLAIM_STATES: tuple[str, ...] = ("confirmed", "suspected", "unreviewed")

#: 复核裁决（033）。
VERIFIER_STATES: tuple[str, ...] = ("supported", "unsupported", "undecidable")

#: 031 裁决状态；直接引用 `agent.verdict.STATES`，不另抄一份。
VERDICT_STATES: tuple[str, ...] = tuple(verdict_mod.STATES)

VOCABULARIES: tuple[str, ...] = ("claim", "verifier", "verdict")


class UnknownState(ValueError):
    """词表里不存在的取值。"""


class UnknownVocabulary(ValueError):
    """不存在的词表名（allowed: claim / verifier / verdict）。"""


#: 唯一映射表：verifier 作行号，另两套词表作列。
MAPPING: dict[str, dict[str, str]] = {
    "supported": {"claim": "confirmed", "verifier": "supported",
                  "verdict": verdict_mod.CONFIRMED},
    "unsupported": {"claim": "suspected", "verifier": "unsupported",
                    "verdict": verdict_mod.REJECTED},
    "undecidable": {"claim": "unreviewed", "verifier": "undecidable",
                    "verdict": verdict_mod.UNREVIEWED},
}

#: 032 answer 契约 `review.verdict` 的序列化枚举（见模块文档第 3 条）。
_REVIEW_VERDICT = {
    "supported": "supported",
    "unsupported": "unsupported",
    "undecidable": "unreviewed",
}
_REVIEW_VERDICT_BACK = {value: key for key, value in _REVIEW_VERDICT.items()}

#: (词表, 取值) → 行号；由 `_build_index()` 生成并断言三套词表各自不重复。
_INDEX: dict[tuple[str, str], str] = {}


def _build_index() -> dict[tuple[str, str], str]:
    index: dict[tuple[str, str], str] = {}
    problems: list[str] = []
    for row_id, row in MAPPING.items():
        for vocab in VOCABULARIES:
            value = row.get(vocab)
            if value is None:
                problems.append(f"{row_id}: 缺 {vocab} 词")
                continue
            key = (vocab, value)
            if key in index:
                problems.append(f"{vocab}:{value} 同时映射到 {index[key]} 与 {row_id}")
            index[key] = row_id
    if problems:
        raise ValueError("verdict_map 映射表不是双射：" + "; ".join(problems))
    return index


_INDEX = _build_index()


def _check_vocabulary(name: str) -> str:
    vocab = str(name or "").strip().lower()
    if vocab not in VOCABULARIES:
        raise UnknownVocabulary(
            f"unknown vocabulary {name!r}; allowed: {'/'.join(VOCABULARIES)}"
            f"（未知词表：{name!r}）")
    return vocab


_ROW_ORDER: tuple[str, ...] = tuple(MAPPING)


def _check_state(value: Any, vocab: str) -> str:
    if not isinstance(value, str):
        raise UnknownState(
            f"{vocab} state must be a string, got {type(value).__name__}"
            f"（{vocab} 取值必须是字符串）")
    text = value.strip()
    if (vocab, text) not in _INDEX:
        raise UnknownState(
            f"unknown {vocab} state {value!r}; allowed: "
            f"{'/'.join(MAPPING[row][vocab] for row in _ROW_ORDER)}"
            f"（未知的 {vocab} 取值：{value!r}）")
    return text


def map_state(value: Any, *, source: str, target: str) -> str:
    """**唯一映射函数**：`source` 词表的 `value` → `target` 词表的对应取值。

    `source`/`target` ∈ `claim` / `verifier` / `verdict`；同词表映射返回自身的规范化值。
    未知词表抛 `UnknownVocabulary`，未知取值抛 `UnknownState`。
    """
    src = _check_vocabulary(source)
    dst = _check_vocabulary(target)
    text = _check_state(value, src)
    return MAPPING[_INDEX[(src, text)]][dst]


def to_claim_state(state: Any) -> str:
    """复核裁决 → 结论状态（supported→confirmed / unsupported→suspected / undecidable→unreviewed）。"""
    return map_state(state, source="verifier", target="claim")


def to_verifier_state(state: Any) -> str:
    """结论状态 → 复核裁决。"""
    return map_state(state, source="claim", target="verifier")


def to_verdict_state(state: Any) -> str:
    """复核裁决 → 031 裁决状态（supported→confirmed / unsupported→rejected / undecidable→unreviewed）。"""
    return map_state(state, source="verifier", target="verdict")


def from_verdict_state(state: Any) -> str:
    """031 裁决状态 → 复核裁决。"""
    return map_state(state, source="verdict", target="verifier")


def claim_to_verdict(state: Any) -> str:
    """结论状态 → 031 裁决状态（经复核词表换行，仍只走一张表）。"""
    return map_state(state, source="claim", target="verdict")


def verdict_to_claim(state: Any) -> str:
    """031 裁决状态 → 结论状态。"""
    return map_state(state, source="verdict", target="claim")


def to_review_verdict(state: Any) -> str:
    """复核裁决 → 032 `answer.review.verdict` 枚举（`undecidable` 序列化为 `unreviewed`）。"""
    verified = map_state(state, source="verifier", target="verifier")
    return _REVIEW_VERDICT[verified]


def review_verdict_to_state(value: Any) -> str:
    """032 `answer.review.verdict` → 复核裁决（`unreviewed` 还原为 `undecidable`）。"""
    if not isinstance(value, str) or value.strip() not in _REVIEW_VERDICT_BACK:
        raise UnknownState(
            f"unknown review verdict {value!r}; allowed: "
            f"{'/'.join(_REVIEW_VERDICT_BACK)}（未知的复核 verdict：{value!r}）")
    return _REVIEW_VERDICT_BACK[value.strip()]


def map_schema_state(value: Any, *, source_schema: str, target_schema: str) -> str:
    """Map a typed Provider/Session status through the single three-state table.

    ``review`` names only the 032 serialization enum; it is not a fourth runtime
    vocabulary.  Unknown schema names and values remain hard errors, so a Provider
    crash or new status can never be silently promoted to ``unreviewed``.
    """

    source = str(source_schema or "").strip().lower()
    target = str(target_schema or "").strip().lower()
    if source not in {*VOCABULARIES, "review"}:
        raise UnknownVocabulary(
            f"unknown schema vocabulary {source_schema!r}（未知 Schema 词表）"
        )
    if target not in {*VOCABULARIES, "review"}:
        raise UnknownVocabulary(
            f"unknown schema vocabulary {target_schema!r}（未知 Schema 词表）"
        )
    verifier = (
        review_verdict_to_state(value)
        if source == "review"
        else map_state(value, source=source, target="verifier")
    )
    return (
        to_review_verdict(verifier)
        if target == "review"
        else map_state(verifier, source="verifier", target=target)
    )


def validate_mapping() -> dict[str, Any]:
    """自检：三套词表各自恰好全覆盖、双向映射可逆、无重复像。

    返回可直接写进产物的摘要；任何漂移抛 `ValueError`（导入时即执行一次）。
    """
    counts: dict[str, int] = {}
    for vocab, states in (("claim", CLAIM_STATES), ("verifier", VERIFIER_STATES),
                          ("verdict", VERDICT_STATES)):
        mapped = {MAPPING[row][vocab] for row in MAPPING}
        if mapped != set(states) or len(mapped) != len(states):
            raise ValueError(
                f"{vocab} 词表与映射不一致：mapping={sorted(mapped)} states={sorted(states)}")
        counts[vocab] = len(states)

    roundtrips = 0
    for source, target in (("claim", "verifier"), ("verifier", "claim"),
                           ("claim", "verdict"), ("verdict", "claim"),
                           ("verifier", "verdict"), ("verdict", "verifier")):
        for row in MAPPING:
            forward = map_state(MAPPING[row][source], source=source, target=target)
            back = map_state(forward, source=target, target=source)
            if back != MAPPING[row][source]:
                raise ValueError(
                    f"映射不可逆：{source}:{MAPPING[row][source]} → {target}:{forward} → {source}:{back}")
            roundtrips += 1

    for row in MAPPING:
        if to_claim_state(row) != MAPPING[row]["claim"]:
            raise ValueError(f"to_claim_state 与映射表不一致：{row}")
        if to_verdict_state(row) != MAPPING[row]["verdict"]:
            raise ValueError(f"to_verdict_state 与映射表不一致：{row}")
    return {
        "ok": True,
        "vocabularies": list(VOCABULARIES),
        "states": counts,
        "rows": len(MAPPING),
        "roundtrips": roundtrips,
    }


#: 导入时自检一次：映射漂移不允许活到运行期。
VALIDATION: dict[str, Any] = validate_mapping()


__all__ = [
    "CLAIM_STATES",
    "MAPPING",
    "VALIDATION",
    "VERDICT_STATES",
    "VERIFIER_STATES",
    "VOCABULARIES",
    "UnknownState",
    "UnknownVocabulary",
    "claim_to_verdict",
    "from_verdict_state",
    "map_schema_state",
    "map_state",
    "review_verdict_to_state",
    "to_claim_state",
    "to_review_verdict",
    "to_verdict_state",
    "to_verifier_state",
    "validate_mapping",
    "verdict_to_claim",
]
