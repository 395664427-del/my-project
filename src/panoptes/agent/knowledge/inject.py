"""知识注入：确定性排序 + 长度上限 + 裁剪声明（033 T102 / FR-091/093）。

注入只做三件事，**不碰分发**（宪法 X）：

1. **排序**：`order_units()` 出确定性顺序（版本降序 → id 升序）；同一批知识
   不论调用方按什么顺序传进来，提示文本与声明都一致。
2. **限额**：`max_chars` 卡整块提示预算，`per_unit_chars` 卡单条正文。超预算的
   条目**整条不注入**并在 `dropped_ids` 里点名；单条超限的正文截断后仍在
   `clipped_ids` 里点名，块首加 `（已截断 / truncated）` 标记。
3. **声明**：`Injection.declaration()` 给机器读（进轨迹/产物），
   `Injection.note(lang)` 给人读（进回答，双语），二者口径一致。

"不得静默截断"的落点是：只要发生任何裁剪，`truncated` 必为 `True`，被裁的 id
必出现在声明里；**空输入返回空声明**（`chars=0`、`truncated=False`）。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, Mapping

from .units import STATUS_ACTIVE, KnowledgeUnit, order_units

#: 默认总预算（字符）与单条正文上限（字符）。可在调用点覆盖，值进声明。
DEFAULT_MAX_CHARS = 4000
DEFAULT_PER_UNIT_CHARS = 800

#: 注入语言：知识单元双语必填，提示按语言取一侧（FR-090 只要求注入，不要求双份占预算）。
LANGS = ("zh", "en")

#: `Injection.declaration()` 的固定字段；契约文件与单测都以此为准。
DECLARATION_FIELDS = ("used_ids", "versions", "truncated", "dropped_ids", "chars")

_PREAMBLE: dict[str, str] = {
    "zh": "以下为本次注入的场景知识（行首为版本；被裁剪的条目已标注）：",
    "en": "Injected scenario knowledge for this run (version inline; clipped items are marked):",
}

_LABELS: dict[str, dict[str, str]] = {
    "zh": {
        "scope": "范围",
        "title": "标题",
        "body": "正文",
        "clipped": "（已截断 / truncated）",
    },
    "en": {
        "scope": "scope",
        "title": "title",
        "body": "body",
        "clipped": " [truncated]",
    },
}


def _require_budget(name: str, value: Any, *, minimum: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{name} 必须是整数 / must be an int")
    if value < minimum:
        raise ValueError(f"{name} 不得小于 {minimum}，实际 {value}")
    return value


def _normalize(text: str) -> str:
    """渲染前归一空白：知识正文里的换行折成单空格，保证一条知识占一个提示块。"""
    return " ".join(text.split())


def _render(unit: KnowledgeUnit, *, title: str, body: str, clipped: bool, lang: str) -> str:
    labels = _LABELS[lang]
    tag = labels["clipped"] if clipped else ""
    scope = unit.scope
    return "\n".join([
        f"- {unit.id} @ {unit.version}{tag}",
        f"  {labels['scope']}: tenant={scope.tenant}; pack={scope.pack}; video_type={scope.video_type}",
        f"  {labels['title']}: {title}",
        f"  {labels['body']}: {body}",
    ])


@dataclass(frozen=True)
class Injection:
    """一次注入的结果：提示块 + 可声明的事实。

    字段口径：

    - `used_ids` / `versions`：真正进了提示的条目与版本（回答里"用了哪一版"）；
    - `dropped_ids`：没进提示的条目（停用或超总预算）；
    - `truncated`：**任意**裁剪（单条截断或超预算丢弃）为真；
    - `chars`：提示块实际字符数（含导语与块间换行，等于 `len(text())`）。
    """

    _text: str
    used_ids: tuple[str, ...]
    versions: Mapping[str, str]
    truncated: bool
    dropped_ids: tuple[str, ...]
    clipped_ids: tuple[str, ...] = ()
    budget_dropped_ids: tuple[str, ...] = ()
    disabled_ids: tuple[str, ...] = ()
    max_chars: int = DEFAULT_MAX_CHARS
    per_unit_chars: int = DEFAULT_PER_UNIT_CHARS
    lang: str = "zh"

    def text(self) -> str:
        """提示块（无知识时为空字符串）。"""
        return self._text

    @property
    def chars(self) -> int:
        return len(self._text)

    def declaration(self) -> dict[str, Any]:
        """进轨迹/产物的机器可读声明（字段固定，见 `DECLARATION_FIELDS`）。"""
        return {
            "used_ids": list(self.used_ids),
            "versions": dict(self.versions),
            "truncated": self.truncated,
            "dropped_ids": list(self.dropped_ids),
            "chars": self.chars,
        }

    def note(self, lang: str = "zh") -> str:
        """进回答的人读声明（双语）：用了哪些、裁了哪些、预算多少。"""
        if lang not in LANGS:
            raise ValueError(f"lang 必须是 {LANGS} 之一")
        if lang == "zh":
            parts: list[str] = []
            if self.used_ids:
                pairs = " / ".join(f"{uid}@{self.versions[uid]}" for uid in self.used_ids)
                parts.append(f"本次注入场景知识 {len(self.used_ids)} 条（{pairs}）")
            else:
                parts.append("本次未注入场景知识")
            if self.disabled_ids:
                parts.append(f"已停用未注入：{', '.join(self.disabled_ids)}")
            if self.clipped_ids:
                parts.append(f"单条超 {self.per_unit_chars} 字已裁剪：{', '.join(self.clipped_ids)}")
            if self.budget_dropped_ids:
                parts.append(f"总量超上限未注入：{', '.join(self.budget_dropped_ids)}")
            if not self.truncated:
                parts.append("无裁剪")
            parts.append(f"字符 {self.chars}/{self.max_chars}")
            return "；".join(parts) + "。"
        parts = []
        if self.used_ids:
            pairs = " / ".join(f"{uid}@{self.versions[uid]}" for uid in self.used_ids)
            parts.append(f"injected {len(self.used_ids)} knowledge unit(s) ({pairs})")
        else:
            parts.append("no scenario knowledge injected")
        if self.disabled_ids:
            parts.append(f"disabled, not injected: {', '.join(self.disabled_ids)}")
        if self.clipped_ids:
            parts.append(f"clipped at {self.per_unit_chars} chars: {', '.join(self.clipped_ids)}")
        if self.budget_dropped_ids:
            parts.append(f"dropped over total budget: {', '.join(self.budget_dropped_ids)}")
        if not self.truncated:
            parts.append("not truncated")
        parts.append(f"chars {self.chars}/{self.max_chars}")
        return "; ".join(parts) + "."


def inject(
    units: Iterable[KnowledgeUnit],
    *,
    max_chars: int = DEFAULT_MAX_CHARS,
    per_unit_chars: int = DEFAULT_PER_UNIT_CHARS,
    lang: str = "zh",
) -> Injection:
    """把知识单元注入成一段提示块，并把裁剪事实显式声明出来。

    - 只注入 `status == active` 的单元；停用的进 `disabled_ids`（不静默忽略）；
    - 顺序由 `order_units()` 决定，与输入顺序无关；
    - 超 `max_chars` 的**整条丢弃**（不截半条知识，避免模型拿到半句结论）；
    - 超 `per_unit_chars` 的正文截断 + 块首标记，`truncated=True`。
    """
    if lang not in LANGS:
        raise ValueError(f"lang 必须是 {LANGS} 之一")
    max_chars = _require_budget("max_chars", max_chars, minimum=0)
    per_unit_chars = _require_budget("per_unit_chars", per_unit_chars, minimum=1)

    candidates: list[KnowledgeUnit] = []
    disabled_ids: list[str] = []
    seen_ids: set[str] = set()
    for unit in units:
        if not isinstance(unit, KnowledgeUnit):
            raise ValueError(f"inject 需要 KnowledgeUnit，拿到 {type(unit).__name__}")
        if unit.id in seen_ids:
            raise ValueError(f"同一 id 的多个版本不能同时注入：{unit.id}（先选定版本）")
        seen_ids.add(unit.id)
        if unit.status != STATUS_ACTIVE:
            disabled_ids.append(unit.id)
        else:
            candidates.append(unit)

    preamble = _PREAMBLE[lang] if candidates else ""
    blocks: list[str] = []
    used_ids: list[str] = []
    versions: dict[str, str] = {}
    clipped_ids: list[str] = []
    budget_dropped_ids: list[str] = []
    used_chars = len(preamble) + 1 if candidates else 0  # 导语与首块之间的 "\n"

    for unit in order_units(candidates):
        raw_body = unit.body_zh if lang == "zh" else unit.body_en
        body = _normalize(raw_body)
        clipped = len(body) > per_unit_chars
        if clipped:
            body = body[:per_unit_chars] + "…"
            clipped_ids.append(unit.id)
        block = _render(
            unit,
            title=_normalize(unit.title_zh if lang == "zh" else unit.title_en),
            body=body,
            clipped=clipped,
            lang=lang,
        )
        addition = len(block) + (1 if blocks else 0)  # 块间用 "\n" 连接
        if used_chars + addition > max_chars:
            budget_dropped_ids.append(unit.id)
            continue
        blocks.append(block)
        used_ids.append(unit.id)
        versions[unit.id] = unit.version
        used_chars += addition

    text = preamble + "\n" + "\n".join(blocks) if blocks else ""
    dropped_ids = disabled_ids + budget_dropped_ids
    return Injection(
        _text=text,
        used_ids=tuple(used_ids),
        versions=versions,
        truncated=bool(clipped_ids or budget_dropped_ids),
        dropped_ids=tuple(dropped_ids),
        clipped_ids=tuple(clipped_ids),
        budget_dropped_ids=tuple(budget_dropped_ids),
        disabled_ids=tuple(disabled_ids),
        max_chars=max_chars,
        per_unit_chars=per_unit_chars,
        lang=lang,
    )


__all__ = [
    "DECLARATION_FIELDS",
    "DEFAULT_MAX_CHARS",
    "DEFAULT_PER_UNIT_CHARS",
    "Injection",
    "LANGS",
    "inject",
]
