"""交付物请求、旧回答门禁与 043 真实 DeliveryState 构建。

旧 ``requested/apply/enforce`` 纯函数继续服务既有回答契约。新增的
``DeliveryBuilder`` 是 **T055 支撑适配器**：它不生成媒体、不执行复合工具，
只把已经产生的 ArtifactRecord 组装成 DeliveryItem，并委托
``agent.session.delivery.DeliveryValidator`` 做真实文件、属主、完整性、类型、
Claim 版本与授权下载校验。没有真实产物的请求保持 pending/queued/building，
显式 delivered 输入也会被降级为 validating 后重新校验，绝不把计划当执行。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

from ..session.contracts import LocalizedText, Reason
from ..session.delivery import (
    ArtifactRecord,
    ArtifactResolver,
    ClaimResolver,
    DeliveryValidator,
    declare_missing,
)
from ..session.state import (
    ArtifactRef,
    DeliveryAlternative,
    DeliveryItem,
    DeliveryState,
    DeliveryValidation,
)

#: 交付物枚举。`answer` 永远默认包含（回答本身也是交付物）。
DELIVERABLES: tuple[str, ...] = (
    "answer",
    "screenshots",
    "report",
    "bbox_overlay",
    "ar_hud",
    "clip",
    "table",
    "dossier",
)

#: 显式措辞 → 交付物。英文按小写匹配；中文原样包含。
_TERMS: dict[str, tuple[str, ...]] = {
    "screenshots": (
        "截图", "截屏", "证据图", "抓图", "给我图", "来几张图", "附截图", "截图给我",
        "screenshot", "screenshots", "evidence frame", "still image",
    ),
    "report": (
        "报告", "简报", "出具报告", "生成报告", "写一份报告", "完整报告", "出报告",
        "report", "write up", "dossier",
    ),
    "bbox_overlay": (
        "bbox", "检测框", "标注框", "画框", "框出来", "框出", "标注出来",
        "bounding box", "bounding boxes", "annotation box", "draw boxes",
    ),
    "ar_hud": (
        "ar hud", "arhud", "hud", "ar 标注", "ar标注", "叠加标注", "标注视频",
        "ar overlay", "annotated video", "hud overlay",
    ),
    "clip": (
        "导出片段", "剪辑片段", "截取片段", "给我一个片段", "来一个片段", "发我一个片段", "切个片段",
        "剪一段", "截一段", "导出视频", "切一段", "cut a clip", "export video", "export clip",
    ),
    "table": (
        "清单", "表格", "逐条", "列表", "明细", "table", "list them", "itemized",
    ),
    "dossier": ("卷宗", "dossier", "case file"),
}

#: 缺项时的双语说明与可执行替代路径（宪法 IX：缺什么、怎么做到）。
_MISSING: dict[str, dict[str, str]] = {
    "screenshots": {
        "zh": "本次只记录了取证窗口与时间点，**未生成截图文件**。",
        "en": "This run recorded evidence windows and timestamps, but **no screenshot files were produced**.",
        "alt_zh": "要截图请提交全流程分析：确认后会产出证据帧与截图包。",
        "alt_en": "Submit the full pipeline analysis to produce evidence frames and a screenshot bundle.",
        "action": "run_pipeline",
    },
    "report": {
        "zh": "本次是**观察结论**，未生成报告产物。",
        "en": "This answer is observational; **no report artifact was produced**.",
        "alt_zh": "要报告请提交全流程分析：确认后产出双语报告（含证据与已知局限）。",
        "alt_en": "Submit the full pipeline analysis to produce a bilingual report with evidence and limitations.",
        "action": "run_pipeline",
    },
    "bbox_overlay": {
        "zh": "本次**未生成 CV 检测框标注**。",
        "en": "**No CV bounding-box overlay was produced** in this run.",
        "alt_zh": "带框标注需要全流程分析：确认后会产出标注视频与截图。",
        "alt_en": "Box overlays require the full pipeline analysis, which produces annotated video and stills.",
        "action": "run_pipeline",
    },
    "ar_hud": {
        "zh": "本次**未生成 AR HUD 标注视频**。",
        "en": "**No AR HUD annotated video was produced** in this run.",
        "alt_zh": "要 AR HUD 标注请提交全流程分析，并在确认时保留标注产物。",
        "alt_en": "Submit the full pipeline analysis and keep the annotated artifacts at confirmation.",
        "action": "run_pipeline",
    },
    "clip": {
        "zh": "本次**未导出片段**。",
        "en": "**No clip was exported** in this run.",
        "alt_zh": "片段导出属于任务产物：提交全流程分析后可在产物中导出。",
        "alt_en": "Clip export is a task artifact: submit the full pipeline analysis and export from its artifacts.",
        "action": "run_pipeline",
    },
    "table": {
        "zh": "本次**没有输出结构化清单**。",
        "en": "**No structured list was produced** in this run.",
        "alt_zh": "可以要求逐条清单（实例 / 时间 / 证据帧），计数必须先有测量判据。",
        "alt_en": "Ask for an itemized list (instance / time / evidence frame); counting requires a measurement criterion first.",
        "action": "",
    },
    "dossier": {
        "zh": "本次**未生成卷宗**。",
        "en": "**No dossier was produced** in this run.",
        "alt_zh": "卷宗用于多视频联合调查：需要时请提交多视频分析。",
        "alt_en": "A dossier is for joint multi-video investigation; submit a multi-video analysis.",
        "action": "multi_video",
    },
}

#: 兼容别名（历史调用方）
FIRST_CLASS = DELIVERABLES


def requested(question: str) -> tuple[str, ...]:
    """请求里显式要求的交付物（有序、去重；`answer` 永远在内）。"""
    text = str(question or "").lower()
    found: list[str] = ["answer"]
    for name in DELIVERABLES:
        if name == "answer":
            continue
        if any(term in text for term in _TERMS.get(name, ())):
            found.append(name)
    return tuple(found)


def _as_artifacts(artifacts: Iterable[Mapping[str, Any]] | None) -> set[str]:
    kinds: set[str] = set()
    for item in artifacts or ():
        if isinstance(item, Mapping):
            kind = str(item.get("kind") or item.get("type") or "")
        else:  # 允许直接传 "report" 这类字符串
            kind = str(item)
        if kind:
            kinds.add(kind)
    return kinds


def enforce(
    answer: Mapping[str, Any],
    question: str,
    *,
    artifacts: Iterable[Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """检查实际交付；返回 `{requested, delivered, missing[], limitations[], suggested_next[]}`。

    只认**实际产物**：截图必须有可访问引用，报告/标注/HUD/片段必须有产物路径；
    观察窗口与时间点不算截图（这是本项目最容易被糊弄过去的一步）。
    """
    wanted = list(requested(question))
    delivered: set[str] = {"answer"}
    citations = answer.get("citations") or []
    if any(bool(item.get("accessible")) for item in citations if isinstance(item, Mapping)):
        delivered.add("screenshots")
    delivered |= _as_artifacts(artifacts)

    missing = [name for name in wanted if name not in delivered]
    limitations: list[str] = []
    suggested: list[dict[str, Any]] = []
    details: list[dict[str, str]] = []
    for name in missing:
        meta = _MISSING.get(name)
        if not meta:
            continue
        limitations.append(meta["zh"])
        details.append({"code": name, "zh": meta["zh"], "en": meta["en"]})
        if meta.get("action"):
            suggested.append({
                "zh": meta["alt_zh"],
                "en": meta["alt_en"],
                "action": meta["action"],
            })
    return {
        "requested": wanted,
        "delivered": sorted(delivered),
        "missing": details,
        "limitations": limitations,
        "suggested_next": suggested,
    }


def apply(
    answer: dict[str, Any],
    question: str,
    *,
    artifacts: Iterable[Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """把交付物检查写进回答（就地修改并返回检查结果）。

    - `answer["deliverables"]`：请求/已交付/缺失（双语），供前端与报告消费；
    - `limitations`：缺项的**中文**说明（沿用既有回答契约）；
    - `suggested_next`：可执行的替代路径（去重，保留已有建议）。
    """
    gate = enforce(answer, question, artifacts=artifacts)
    answer["deliverables"] = gate
    if gate["missing"]:
        limitations = list(answer.get("limitations") or [])
        for item in gate["missing"]:
            line = item["zh"]
            if line not in limitations:
                limitations.append(line)
        answer["limitations"] = limitations
        existing = [str(item.get("zh") or "") for item in answer.get("suggested_next") or []
                    if isinstance(item, Mapping)]
        suggestions = list(answer.get("suggested_next") or [])
        for item in gate["suggested_next"]:
            if item["zh"] not in existing:
                suggestions.append(item)
        answer["suggested_next"] = suggestions
    return gate


# ---------------------------------------------------------------------------
# 043 T055 support: build requests -> real DeliveryState validation
# ---------------------------------------------------------------------------

_BUILD_KIND_ALIASES = {
    "report": "report",
    "screenshot": "screenshot",
    "screenshots": "screenshot",
    "frame": "screenshot",
    "clip": "clip",
    "crop": "clip",
    "crop_window": "clip",
    "annotation": "annotation",
    "annotations": "annotation",
    "bbox_overlay": "annotation",
    "ar_hud": "annotation",
    "list": "list",
    "table": "list",
    "instance_list": "list",
    "instance_manifest": "list",
    "crop_instance_list": "list",
    "cropped_instance_manifest": "list",
    "dossier": "dossier",
}
_BUILD_TITLES = {
    "report": ("调查报告", "Investigation report"),
    "screenshot": ("证据截图", "Evidence screenshots"),
    "clip": ("裁剪片段", "Cropped clip"),
    "annotation": ("证据标注", "Evidence annotation"),
    "list": ("裁剪实例清单", "Cropped instance manifest"),
    "dossier": ("调查卷宗", "Investigation dossier"),
}
_REQUEST_STATUS_ALIASES = {
    "planned": "pending",
    # An input success claim is only a request to validate, never proof.
    "executed": "validating",
    "delivered": "validating",
    "rejected": "cancelled",
    "partial": "building",
}
_REQUEST_STATUSES = {
    "pending",
    "queued",
    "building",
    "validating",
    "missing",
    "failed",
    "cancelled",
    *_REQUEST_STATUS_ALIASES,
}
_OPTIONAL_DECLARED_STATUSES = {"delivered", "missing", "failed", "cancelled", "superseded"}


def _build_kind(value: Any) -> str:
    normalized = str(value or "").strip().lower().replace("-", "_")
    try:
        return _BUILD_KIND_ALIASES[normalized]
    except KeyError as exc:
        raise ValueError(f"unsupported delivery build kind: {normalized or '<empty>'}") from exc


def _aware(value: datetime | str | None, *, default: datetime | None = None) -> datetime:
    candidate: Any = value if value is not None else default
    if isinstance(candidate, str):
        candidate = datetime.fromisoformat(candidate.replace("Z", "+00:00"))
    if not isinstance(candidate, datetime) or candidate.tzinfo is None or candidate.utcoffset() is None:
        raise ValueError("an aware datetime is required")
    return candidate.astimezone(UTC)


def _localized(value: LocalizedText | Mapping[str, Any] | None, kind: str) -> LocalizedText:
    if isinstance(value, LocalizedText):
        return value
    if value is None:
        zh, en = _BUILD_TITLES[kind]
        return LocalizedText(zh=zh, en=en)
    if not isinstance(value, Mapping):
        raise ValueError("delivery title must contain both zh and en")
    # Do not copy one language into the other: missing translations stay errors.
    return LocalizedText(zh=value.get("zh"), en=value.get("en"))


def _reason(value: Reason | Mapping[str, Any] | None) -> Reason | None:
    if value is None or isinstance(value, Reason):
        return value
    if not isinstance(value, Mapping):
        raise ValueError("missing_reason must be a bilingual Reason")
    return Reason.model_validate(dict(value))


def _alternative(value: DeliveryAlternative | Mapping[str, Any]) -> DeliveryAlternative:
    if isinstance(value, DeliveryAlternative):
        return value
    if not isinstance(value, Mapping):
        raise ValueError("delivery alternative must contain capability_id and bilingual description")
    return DeliveryAlternative.model_validate(dict(value))


def artifact_ref(value: ArtifactRecord | ArtifactRef | Mapping[str, Any]) -> ArtifactRef:
    """Project trusted artifact metadata; never accept a path as a download reference."""

    if isinstance(value, ArtifactRef):
        return value
    if isinstance(value, ArtifactRecord):
        return ArtifactRef(
            artifact_id=value.artifact_id,
            kind=value.kind,
            sha256=value.sha256,
            content_type=value.content_type,
            size_bytes=value.size_bytes,
            download_ref=value.download_ref,
        )
    if not isinstance(value, Mapping):
        raise ValueError("artifact must be ArtifactRecord, ArtifactRef or a metadata mapping")
    return ArtifactRef.model_validate({
        key: value[key]
        for key in ("artifact_id", "kind", "sha256", "content_type", "size_bytes", "download_ref")
    })


@dataclass(frozen=True)
class DeliveryBuildRequest:
    """Internal adapter input, not a new API/JSON-schema contract.

    ``artifact_refs`` references files already produced by an executed tool.  A
    request without them is useful for an honest planned/failed projection, but
    can never become delivered by this builder alone.
    """

    investigation_id: str
    kind: str
    delivery_id: str
    title: LocalizedText
    requirement: str = "required"
    status: str = "pending"
    requested_claim_ids: tuple[str, ...] = ()
    artifact_refs: tuple[ArtifactRef, ...] = ()
    missing_reason: Reason | None = None
    alternatives: tuple[DeliveryAlternative, ...] = ()
    created_at: datetime | str | None = None
    updated_at: datetime | str | None = None

    @classmethod
    def from_value(cls, value: DeliveryBuildRequest | Mapping[str, Any]) -> DeliveryBuildRequest:
        if isinstance(value, cls):
            return value
        if not isinstance(value, Mapping):
            raise TypeError("delivery build request must be a mapping or DeliveryBuildRequest")
        raw_artifacts = value.get("artifact_refs", value.get("artifacts", ())) or ()
        if isinstance(raw_artifacts, (str, bytes, Mapping)):
            raw_artifacts = (raw_artifacts,)
        kind = _build_kind(value.get("kind"))
        status = str(value.get("status") or ("validating" if raw_artifacts else "pending")).strip().lower()
        if status not in _REQUEST_STATUSES:
            raise ValueError(f"unsupported delivery build status: {status or '<empty>'}")
        return cls(
            investigation_id=str(value.get("investigation_id") or "").strip(),
            kind=kind,
            delivery_id=str(value.get("delivery_id") or f"del_{kind}").strip(),
            title=_localized(value.get("title"), kind),
            requirement=str(value.get("requirement") or "required"),
            status=status,
            requested_claim_ids=tuple(value.get("requested_claim_ids") or ()),
            artifact_refs=tuple(artifact_ref(item) for item in raw_artifacts),
            missing_reason=_reason(value.get("missing_reason")),
            alternatives=tuple(_alternative(item) for item in value.get("alternatives") or ()),
            created_at=value.get("created_at"),
            updated_at=value.get("updated_at"),
        )


def build_request(
    value: DeliveryBuildRequest | Mapping[str, Any] | None = None,
    /,
    **fields: Any,
) -> DeliveryBuildRequest:
    """Normalize one build request; this performs no I/O and marks nothing executed."""

    if value is not None and fields:
        if isinstance(value, DeliveryBuildRequest):
            raise TypeError("fields cannot be combined with DeliveryBuildRequest")
        value = {**dict(value), **fields}
    return DeliveryBuildRequest.from_value(value or fields)


def _default_failure(request: DeliveryBuildRequest) -> tuple[Reason, DeliveryAlternative]:
    legacy_kind = {
        "screenshot": "screenshots",
        "list": "table",
        "annotation": "bbox_overlay",
    }.get(request.kind, request.kind)
    text = _MISSING.get(legacy_kind, _MISSING["report"])
    reason = Reason(
        code="artifact_unavailable",
        text=LocalizedText(zh=text["zh"], en=text["en"]),
        evidence_ids=(request.delivery_id,),
    )
    alternative = DeliveryAlternative(
        capability_id=text.get("action") or "delivery.regenerate",
        description=LocalizedText(zh=text["alt_zh"], en=text["alt_en"]),
    )
    return reason, alternative


def _candidate_item(request: DeliveryBuildRequest, checked_at: datetime) -> DeliveryItem:
    status = _REQUEST_STATUS_ALIASES.get(request.status, request.status)
    created_at = _aware(request.created_at, default=checked_at)
    updated_at = _aware(request.updated_at, default=checked_at)
    active = status == "validating"
    item = DeliveryItem(
        delivery_id=request.delivery_id,
        kind=request.kind,
        requirement=request.requirement,
        title=request.title,
        status=status,
        requested_claim_ids=request.requested_claim_ids,
        artifact_refs=request.artifact_refs,
        validation=DeliveryValidation(
            exists=active,
            schema_valid=active,
            content_valid=active,
            references_valid=active,
            bilingual_valid=True,
            checked_at=checked_at if active else None,
            error_codes=() if active else ("not_checked",),
        ),
        missing_reason=request.missing_reason,
        alternatives=request.alternatives,
        created_at=created_at,
        updated_at=updated_at,
    )
    if status not in {"missing", "failed"}:
        return item
    default_reason, default_alternative = _default_failure(request)
    reason = request.missing_reason or default_reason
    return declare_missing(
        item,
        code=reason.code,
        zh=reason.text.zh,
        en=reason.text.en,
        alternative=(request.alternatives or (default_alternative,))[0],
        checked_at=checked_at,
        status=status,
    )


def _collection_status(items: Sequence[DeliveryItem]) -> str:
    if not items or all(item.status == "pending" for item in items):
        return "pending"
    if all(item.status == "cancelled" for item in items):
        return "cancelled"
    if all(
        item.status == "delivered"
        if item.requirement == "required"
        else item.status in _OPTIONAL_DECLARED_STATUSES
        for item in items
    ):
        return "complete"
    return "partial"


class DeliveryBuilder:
    """Build DeliveryState revisions using the one real session validator."""

    def __init__(
        self,
        *,
        root: str | Path,
        resolver: ArtifactResolver,
        tenant_id: str,
        user_id: str,
        claim_resolver: ClaimResolver | None = None,
    ) -> None:
        if not tenant_id or not user_id:
            raise ValueError("tenant_id and user_id are required")
        self.tenant_id = tenant_id
        self.user_id = user_id
        self.validator = DeliveryValidator(root=root, resolver=resolver, claim_resolver=claim_resolver)

    def build_state(
        self,
        requests: DeliveryBuildRequest | Mapping[str, Any] | Iterable[DeliveryBuildRequest | Mapping[str, Any]],
        *,
        checked_at: datetime | str,
        delivery_state_id: str | None = None,
        contract_revision: int = 1,
    ) -> DeliveryState:
        at = _aware(checked_at)
        if isinstance(requests, (DeliveryBuildRequest, Mapping)):
            source = (requests,)
        else:
            source = tuple(requests)
        normalized = tuple(build_request(item) for item in source)
        investigation_ids = {item.investigation_id for item in normalized}
        if len(investigation_ids) != 1 or not next(iter(investigation_ids), ""):
            raise ValueError("all delivery build requests must name one investigation_id")
        investigation_id = next(iter(investigation_ids))
        items = tuple(_candidate_item(item, at) for item in normalized)
        initial = DeliveryState(
            delivery_state_id=delivery_state_id or f"ds_{investigation_id}_r1",
            investigation_id=investigation_id,
            revision=1,
            as_of=at,
            contract_revision=contract_revision,
            items=items,
            status=_collection_status(items),
        )
        # This is the only delivered/failed decision point for active artifacts.
        return self.validator.validate_state(
            initial,
            tenant_id=self.tenant_id,
            user_id=self.user_id,
            checked_at=at,
        )

    build = build_state

    def build_item(
        self,
        request: DeliveryBuildRequest | Mapping[str, Any],
        *,
        checked_at: datetime | str,
    ) -> DeliveryItem:
        return self.build_state(request, checked_at=checked_at).items[0]

    def download_ref(
        self,
        state: DeliveryState,
        *,
        delivery_id: str,
        artifact_id: str,
        checked_at: datetime | str | None = None,
    ) -> str:
        at = _aware(checked_at, default=datetime.now(UTC)) if checked_at is not None else None
        return self.validator.authorized_download_ref(
            state,
            delivery_id=delivery_id,
            artifact_id=artifact_id,
            tenant_id=self.tenant_id,
            user_id=self.user_id,
            checked_at=at,
        )


def build_delivery_state(
    requests: DeliveryBuildRequest | Mapping[str, Any] | Iterable[DeliveryBuildRequest | Mapping[str, Any]],
    *,
    root: str | Path,
    resolver: ArtifactResolver,
    tenant_id: str,
    user_id: str,
    checked_at: datetime | str,
    claim_resolver: ClaimResolver | None = None,
    delivery_state_id: str | None = None,
    contract_revision: int = 1,
) -> DeliveryState:
    return DeliveryBuilder(
        root=root,
        resolver=resolver,
        tenant_id=tenant_id,
        user_id=user_id,
        claim_resolver=claim_resolver,
    ).build_state(
        requests,
        checked_at=checked_at,
        delivery_state_id=delivery_state_id,
        contract_revision=contract_revision,
    )


def download_ref(
    state: DeliveryState,
    *,
    delivery_id: str,
    artifact_id: str,
    root: str | Path,
    resolver: ArtifactResolver,
    tenant_id: str,
    user_id: str,
    checked_at: datetime | str | None = None,
    claim_resolver: ClaimResolver | None = None,
) -> str:
    return DeliveryBuilder(
        root=root,
        resolver=resolver,
        tenant_id=tenant_id,
        user_id=user_id,
        claim_resolver=claim_resolver,
    ).download_ref(
        state,
        delivery_id=delivery_id,
        artifact_id=artifact_id,
        checked_at=checked_at,
    )


# Short aliases for callers; all return DeliveryState, never a success boolean.
build = build_delivery_state
build_delivery = build_delivery_state
build_deliveries = build_delivery_state


__all__ = [
    "DELIVERABLES",
    "FIRST_CLASS",
    "DeliveryBuildRequest",
    "DeliveryBuilder",
    "apply",
    "artifact_ref",
    "build",
    "build_delivery",
    "build_delivery_state",
    "build_deliveries",
    "build_request",
    "download_ref",
    "enforce",
    "requested",
]
