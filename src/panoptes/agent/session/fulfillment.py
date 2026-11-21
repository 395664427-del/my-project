"""051 L2.1/T016: fulfill required inline list/report deliveries from the answer text.

会话路径此前把提示词里的 "table/清单" 解析成 required 交付项后**没有任何履行步骤**：
交付项永远 pending、validation 全 False，StopPolicy 对任何含 "table" 的提示词 100%
报 ``required_delivery_incomplete``（结构性必降级，见 050/validation.md §5.4）。

本模块是唯一的会话内联交付履行器：

- 只处理 ``requirement="required"`` 且 ``kind in {"list", "report"}`` 的交付项；
  截图/片段/标注/卷宗等媒体交付不在本模块履行（它们需要真实媒体工具产物）。
- 答案正文含**良构** markdown 表格（list）或结构化报告段（report）时，把原文
  **物化为真实 scoped 产物文件**（经注入的 materialize 回调写存储+持久注册），
  生成 ArtifactRef，置 ``validating`` + 五项 validation 全 True，再经
  ``DeliveryValidator.validate_item`` 真实文件校验（sha256/size/属主/类型）后才
  可能成为 ``delivered``——冻结契约 ``DeliveryItem._delivered_means_real_validated_artifact``
  不被绕过：空 artifact_refs 永远到不了 delivered。
- 答案不含良构内容、物化能力缺失或物化/校验失败 → ``declare_missing`` 双语
  reason + alternative（宪法 V 诚实降级）；绝不静默 pending，绝不把文字摘要
  冒充文件产物，绝不放宽 StopPolicy。
- 本模块不做模型调用、不建第二执行器/第二账本（宪法 XII）：履行结果作为
  ``delivery_state`` 更新经既有 runtime_update → 041 append-only trace 落账。

解析保守（设计 P3）：表格必须列数一致、表头非空、至少一行数据；报告必须 ≥2 个
带正文的标题段。解析不出 → 诚实 missing，而不是伪造交付。
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from .contracts import LocalizedText, Reason
from .delivery import (
    ArtifactRecord,
    ArtifactResolver,
    DeliveryValidator,
    LocalArtifactResolver,
    _next_state,
    declare_missing,
)
from .state import ArtifactRef, DeliveryAlternative, DeliveryItem, DeliveryState, DeliveryValidation

#: 物化回调协议：把一段交付内容写成真实 scoped 产物并持久注册，返回可信元数据。
#: 平台层实现（platform/session_delivery.py）负责 storage.put + storage_objects 登记；
#: 会话层只消费 ArtifactRecord，不接触本地路径/凭证。缺省 None = 无物化能力。
MaterializeFn = Callable[..., ArtifactRecord]

_INLINE_KINDS = frozenset({"list", "report"})
#: 已终态的交付项不再改写（delivered 是既成事实；failed/cancelled/superseded 保留审计）。
#: missing 允许在本轮答案真正含良构内容时重新履行（一次性请求按轮生效）。
_FULFILLABLE_STATUSES = frozenset({"pending", "queued", "building", "validating", "missing"})

_FENCE_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
_HEADING_RE = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$")
_SEPARATOR_CELL_RE = re.compile(r"^:?-+:?$")
_PIPE_SPLIT_RE = re.compile(r"(?<!\\)\|")

#: 双语失败说明与可执行替代路径（宪法 IV/IX：缺什么、怎么做到）。
_MISSING_TEXTS: dict[str, dict[str, str]] = {
    "inline_table_absent": {
        "zh": "本轮答案正文**不含良构 markdown 表格**（列数一致、表头非空、至少一行数据），无法物化为清单产物。",
        "en": "This turn's answer contains **no well-formed markdown table** (consistent columns, non-empty header, at least one data row); no list artifact can be materialized.",
        "alt_zh": "请要求逐条清单（实例 / 时间 / 证据帧）并以表格输出；计数必须先有测量判据。",
        "alt_en": "Ask for an itemized list (instance / time / evidence frame) rendered as a table; counting requires a measurement criterion first.",
        "action": "delivery.regenerate",
    },
    "inline_named_table_absent": {
        "zh": "本轮答案含表格，但**未找到与所要求表格同名/对应的良构表格**，不能拿别的表冒充。",
        "en": "The answer contains tables, but **no well-formed table matching the requested named table** was found; another table is not a substitute.",
        "alt_zh": "请在答案中按要求的表名（如 Table 1 / 表 1）输出对应表格后重试。",
        "alt_en": "Render the requested table under its name (e.g. Table 1) in the answer and retry.",
        "action": "delivery.regenerate",
    },
    "inline_report_absent": {
        "zh": "本轮答案正文**不含结构化报告段**（至少两个带正文的标题段），无法物化为报告产物。",
        "en": "This turn's answer contains **no structured report sections** (at least two headed sections with body text); no report artifact can be materialized.",
        "alt_zh": "要正式报告请提交全流程分析：确认后产出双语报告（含证据与已知局限）。",
        "alt_en": "Submit the full pipeline analysis to produce a bilingual report with evidence and limitations.",
        "action": "run_pipeline",
    },
    "delivery_materialization_unavailable": {
        "zh": "答案含所要求的内容，但当前部署**没有可用的产物存储接线**，无法物化为真实文件；不以文字摘要冒充产物。",
        "en": "The answer contains the requested content, but this deployment has **no artifact storage wiring**; it cannot be materialized into a real file. A text summary is not passed off as an artifact.",
        "alt_zh": "请在配置了对象存储（本地或 S3）的部署中重试，或提交全流程分析产出任务产物。",
        "alt_en": "Retry in a deployment with object storage configured (local or S3), or submit the full pipeline analysis for task artifacts.",
        "action": "run_pipeline",
    },
    "delivery_materialization_failed": {
        "zh": "答案含所要求的内容，但**产物物化失败**（写入/注册异常），交付保持诚实缺失。",
        "en": "The answer contains the requested content, but **artifact materialization failed** (write/registration error); the delivery stays honestly missing.",
        "alt_zh": "请重试本轮请求；若持续失败，提交全流程分析产出任务产物。",
        "alt_en": "Retry this turn; if it keeps failing, submit the full pipeline analysis for task artifacts.",
        "action": "delivery.regenerate",
    },
}


def _missing_reason(code: str, delivery_id: str) -> tuple[Reason, DeliveryAlternative]:
    text = _MISSING_TEXTS[code]
    reason = Reason(
        code=code,
        text=LocalizedText(zh=text["zh"], en=text["en"]),
        evidence_ids=(delivery_id,),
    )
    alternative = DeliveryAlternative(
        capability_id=text["action"],
        description=LocalizedText(zh=text["alt_zh"], en=text["alt_en"]),
    )
    return reason, alternative


@dataclass(frozen=True)
class MarkdownTable:
    """One well-formed GFM-style table extracted verbatim from the answer."""

    headers: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]
    source_lines: tuple[str, ...]
    caption_lines: tuple[str, ...]

    def as_markdown(self) -> str:
        return "\n".join(self.source_lines)

    def as_row_dicts(self) -> list[dict[str, str]]:
        keys: list[str] = []
        seen: dict[str, int] = {}
        for header in self.headers:
            key = header or "column"
            if key in seen:
                seen[key] += 1
                key = f"{key}_{seen[key]}"
            else:
                seen[key] = 1
            keys.append(key)
        return [dict(zip(keys, row, strict=True)) for row in self.rows]


def _split_row(line: str) -> tuple[str, ...] | None:
    """Split one markdown table row on unescaped pipes; None when not a row.

    保守判据：行必须以前导或 trailing 管道包围（模型交付表格的实际形态），
    避免把散文里的 "a | b" 误认为表格。
    """
    stripped = line.strip()
    if "|" not in stripped or not (stripped.startswith("|") or stripped.endswith("|")):
        return None
    cells = [cell.strip().replace("\\|", "|") for cell in _PIPE_SPLIT_RE.split(stripped)]
    if cells and cells[0] == "":
        cells = cells[1:]
    if cells and cells[-1] == "":
        cells = cells[:-1]
    if len(cells) < 2:
        return None
    return tuple(cells)


def extract_markdown_tables(text: str) -> tuple[MarkdownTable, ...]:
    """Conservatively extract well-formed markdown tables outside code fences.

    良构判据：表头 ≥2 个非空列；紧随的分隔行每列形如 ``---``/``:---:`` 且列数一致；
    至少一行数据且列数与表头一致。代码围栏内的表格是示例，不算交付内容。
    """
    lines = str(text or "").splitlines()
    tables: list[MarkdownTable] = []
    in_fence = False
    fence_marker = ""
    index = 0
    while index < len(lines):
        line = lines[index]
        fence = _FENCE_RE.match(line)
        if fence:
            marker = fence.group(1)[0] * 3
            if not in_fence:
                in_fence, fence_marker = True, marker
            elif marker == fence_marker:
                in_fence = False
            index += 1
            continue
        if in_fence:
            index += 1
            continue
        header = _split_row(line)
        separator = _split_row(lines[index + 1]) if index + 1 < len(lines) else None
        if (
            header is None
            or separator is None
            or len(header) != len(separator)
            or not all(cell and _SEPARATOR_CELL_RE.match(cell) for cell in separator)
            or not all(header)
        ):
            index += 1
            continue
        rows: list[tuple[str, ...]] = []
        cursor = index + 2
        while cursor < len(lines):
            row = _split_row(lines[cursor])
            if row is None or len(row) != len(header):
                break
            rows.append(row)
            cursor += 1
        if rows:
            tables.append(MarkdownTable(
                headers=header,
                rows=tuple(rows),
                source_lines=tuple(lines[index:cursor]),
                caption_lines=tuple(lines[max(0, index - 4):index]),
            ))
        index = cursor
    return tuple(tables)


@dataclass(frozen=True)
class ReportSection:
    heading: str
    body: str


def extract_report_sections(text: str) -> tuple[ReportSection, ...]:
    """ATX-headed sections with non-empty body, outside code fences."""
    lines = str(text or "").splitlines()
    sections: list[ReportSection] = []
    in_fence = False
    fence_marker = ""
    current_heading: str | None = None
    current_body: list[str] = []

    def flush() -> None:
        nonlocal current_heading, current_body
        if current_heading is not None:
            body = "\n".join(current_body).strip()
            if body:
                sections.append(ReportSection(heading=current_heading, body=body))
        current_heading, current_body = None, []

    for line in lines:
        fence = _FENCE_RE.match(line)
        if fence:
            marker = fence.group(1)[0] * 3
            if not in_fence:
                in_fence, fence_marker = True, marker
            elif marker == fence_marker:
                in_fence = False
            if current_heading is not None:
                current_body.append(line)
            continue
        heading = None if in_fence else _HEADING_RE.match(line)
        if heading is not None:
            flush()
            current_heading = heading.group(2).strip()
            current_body = []
        elif current_heading is not None:
            current_body.append(line)
    flush()
    return tuple(sections)


def has_structured_report(text: str) -> bool:
    """≥2 headed sections with body and ≥120 chars total: a structured report."""
    sections = extract_report_sections(text)
    return len(sections) >= 2 and sum(len(item.body) for item in sections) >= 120


def _named_table_pattern(item: DeliveryItem) -> re.Pattern[str] | None:
    """Recognize a concrete named-table requirement (Table 1 / 表 1) from its title."""
    for value in (item.title.en, item.title.zh):
        match = re.match(r"^\s*(?:table|表)\s*0*([0-9]+)\s*$", str(value or ""), re.IGNORECASE)
        if match:
            number = match.group(1).lstrip("0") or "0"
            return re.compile(rf"(?:table|表)\s*0*{number}\b", re.IGNORECASE)
    return None


def _select_table(item: DeliveryItem, tables: Sequence[MarkdownTable]) -> MarkdownTable | None:
    pattern = _named_table_pattern(item)
    if pattern is None:
        return tables[0] if tables else None
    for table in tables:
        context = "\n".join((*table.caption_lines, *table.source_lines[:1]))
        if pattern.search(context):
            return table
    return None


def _provenance_header(fulfiller: "InlineDeliveryFulfiller", item: DeliveryItem, at: datetime) -> str:
    return (
        "<!-- panoptes.session.inline_delivery@1 -->\n"
        f"# {item.title.zh} / {item.title.en}\n\n"
        f"- 调查会话 / Investigation: {fulfiller.investigation_id}\n"
        f"- 运行 / Run: {fulfiller.run_id or '—'}\n"
        f"- 交付项 / Delivery: {item.delivery_id}\n"
        f"- 生成时间 / Generated at: {at.isoformat()}\n"
        "- 来源 / Source: 本轮答案正文原文物化（未改写）。"
        " / Materialized verbatim from this turn's answer text (unmodified).\n"
    )


class InlineDeliveryFulfiller:
    """Turn-end fulfillment of required inline list/report deliveries.

    ``materialize`` 由平台层注入（写 scoped 存储 + 持久注册 + 授权 download_ref）；
    缺省 None 时履行器仍然工作，但对需要物化的交付诚实声明 missing（向后兼容）。
    ``resolver`` 缺省用本轮物化出的 ArtifactRecord 构建 LocalArtifactResolver；
    平台可注入持久 resolver 以便后续下载授权 re-resolve。
    """

    def __init__(
        self,
        *,
        root: str | Path,
        tenant_id: str,
        user_id: str,
        investigation_id: str,
        run_id: str = "",
        materialize: MaterializeFn | None = None,
        resolver: ArtifactResolver | None = None,
    ) -> None:
        if not tenant_id or not user_id or not investigation_id:
            raise ValueError("tenant_id, user_id and investigation_id are required")
        self.root = Path(root) if root else Path(".")
        self.tenant_id = tenant_id
        self.user_id = user_id
        self.investigation_id = investigation_id
        self.run_id = run_id
        self.materialize = materialize
        self.resolver = resolver

    # -- content payloads ---------------------------------------------------

    def _list_payloads(
        self, item: DeliveryItem, table: MarkdownTable, at: datetime,
    ) -> tuple[tuple[str, bytes], ...]:
        markdown = (
            _provenance_header(self, item, at)
            + "\n" + table.as_markdown() + "\n"
        )
        rows = json.dumps(table.as_row_dicts(), ensure_ascii=False, indent=2)
        return (
            ("text/markdown", markdown.encode("utf-8")),
            ("application/json", rows.encode("utf-8")),
        )

    def _report_payloads(
        self, item: DeliveryItem, answer_text: str, at: datetime,
    ) -> tuple[tuple[str, bytes], ...]:
        markdown = _provenance_header(self, item, at) + "\n" + answer_text.strip() + "\n"
        sections = extract_report_sections(answer_text)
        structured = json.dumps({
            "schema_version": "panoptes.session.inline_report@1",
            "investigation_id": self.investigation_id,
            "run_id": self.run_id,
            "delivery_id": item.delivery_id,
            "generated_at": at.isoformat(),
            "sections": [{"heading": s.heading, "body": s.body} for s in sections],
            "text": answer_text.strip(),
        }, ensure_ascii=False, indent=2)
        return (
            ("text/markdown", markdown.encode("utf-8")),
            ("application/json", structured.encode("utf-8")),
        )

    # -- fulfillment ---------------------------------------------------------

    def _materialize_item(
        self,
        item: DeliveryItem,
        payloads: Sequence[tuple[str, bytes]],
        at: datetime,
    ) -> DeliveryItem:
        records: list[ArtifactRecord] = []
        try:
            for content_type, data in payloads:
                record = self.materialize(
                    investigation_id=self.investigation_id,
                    run_id=self.run_id,
                    delivery_id=item.delivery_id,
                    kind=item.kind,
                    content_type=content_type,
                    data=data,
                )
                if not isinstance(record, ArtifactRecord):
                    raise TypeError("materialize must return an ArtifactRecord")
                records.append(record)
        except Exception as exc:  # noqa: BLE001 - 物化失败必须诚实缺失，不阻断整轮
            reason, alternative = _missing_reason("delivery_materialization_failed", item.delivery_id)
            return declare_missing(
                item,
                code=reason.code,
                zh=f"{reason.text.zh}（{type(exc).__name__}）",
                en=f"{reason.text.en} ({type(exc).__name__})",
                alternative=alternative,
                checked_at=at,
            )
        # 校验时刻必须在物化之后取：真实文件 mtime 与 record.created_at 都不得晚于
        # checked_at（DeliveryValidator 的时间戳门），否则会误判 artifact_timestamp_invalid。
        checked = datetime.now(UTC)
        refs = tuple(
            ArtifactRef(
                artifact_id=record.artifact_id,
                kind=record.kind,
                sha256=record.sha256,
                content_type=record.content_type,
                size_bytes=record.size_bytes,
                download_ref=record.download_ref,
            )
            for record in records
        )
        candidate = DeliveryItem(
            delivery_id=item.delivery_id,
            kind=item.kind,
            requirement=item.requirement,
            title=item.title,
            status="validating",
            requested_claim_ids=item.requested_claim_ids,
            artifact_refs=refs,
            validation=DeliveryValidation(
                exists=True,
                schema_valid=True,
                content_valid=True,
                references_valid=True,
                bilingual_valid=True,
                checked_at=checked,
                error_codes=(),
            ),
            missing_reason=None,
            alternatives=(),
            created_at=item.created_at,
            updated_at=checked,
        )
        resolver = self.resolver if self.resolver is not None else LocalArtifactResolver(records)
        validator = DeliveryValidator(root=self.root, resolver=resolver)
        # The only delivered decision point: real file + owner + integrity checks.
        return validator.validate_item(
            candidate,
            tenant_id=self.tenant_id,
            user_id=self.user_id,
            checked_at=checked,
        )

    def _fulfill_item(self, item: DeliveryItem, answer_text: str, at: datetime) -> DeliveryItem:
        if item.kind == "list":
            tables = extract_markdown_tables(answer_text)
            table = _select_table(item, tables)
            if table is None:
                code = "inline_named_table_absent" if tables else "inline_table_absent"
                reason, alternative = _missing_reason(code, item.delivery_id)
                return declare_missing(
                    item, code=code, zh=reason.text.zh, en=reason.text.en,
                    alternative=alternative, checked_at=at,
                )
            payloads = self._list_payloads(item, table, at)
        else:
            if not has_structured_report(answer_text):
                reason, alternative = _missing_reason("inline_report_absent", item.delivery_id)
                return declare_missing(
                    item, code="inline_report_absent", zh=reason.text.zh, en=reason.text.en,
                    alternative=alternative, checked_at=at,
                )
            payloads = self._report_payloads(item, answer_text, at)
        if self.materialize is None:
            reason, alternative = _missing_reason("delivery_materialization_unavailable", item.delivery_id)
            return declare_missing(
                item, code=reason.code, zh=reason.text.zh, en=reason.text.en,
                alternative=alternative, checked_at=at,
            )
        return self._materialize_item(item, payloads, at)

    def fulfill(
        self,
        state: DeliveryState,
        answer_text: str,
        *,
        checked_at: datetime | None = None,
    ) -> DeliveryState:
        """Return a new DeliveryState revision; inputs are never mutated.

        只改写可履行的 required 内联交付项；其它媒体交付/已终态项原样保留。
        没有任何可履行项时原样返回（不产生空 revision）。
        """
        candidates = [
            item for item in state.items
            if item.requirement == "required"
            and item.kind in _INLINE_KINDS
            and item.status in _FULFILLABLE_STATUSES
        ]
        if not candidates:
            return state
        at = checked_at if checked_at is not None else datetime.now(UTC)
        if at.tzinfo is None or at.utcoffset() is None:
            raise ValueError("an aware datetime is required")
        at = at.astimezone(UTC)
        text = str(answer_text or "")
        fulfilled: dict[str, DeliveryItem] = {}
        for item in candidates:
            # 物化/文件时间戳必须 ≤ checked_at：先物化再取校验时刻由调用方保证；
            # 这里对每个项独立处理，失败只影响该项（诚实 missing）。
            fulfilled[item.delivery_id] = self._fulfill_item(item, text, at)
        items = tuple(fulfilled.get(item.delivery_id, item) for item in state.items)
        if items == state.items:
            return state
        # as_of 不得早于任何项的 updated_at/checked_at（is_answerable 的时间戳门）。
        latest = max(
            [at, *(item.updated_at for item in items),
             *(item.validation.checked_at for item in items if item.validation.checked_at is not None)],
        )
        return _next_state(state, items, checked_at=latest)


__all__ = [
    "InlineDeliveryFulfiller",
    "MarkdownTable",
    "MaterializeFn",
    "ReportSection",
    "extract_markdown_tables",
    "extract_report_sections",
    "has_structured_report",
]
