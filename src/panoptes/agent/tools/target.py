"""目标模板（033 T046 · FR-029/030/031）· 目标线索的登记与候选匹配。

**它是什么**：把用户给的**目标线索**（一张图片 / 一段文字描述 / 一个示例片段）
登记成带来源、外观特征、建立时间与置信度的模板，再用外观向量在候选上排序，
返回"候选 + 分数 + 理由"。

**它不是什么**（三条硬边界，对应 FR-030/031）：

1. **不断言身份**。`match()` 的每个返回都带 `candidate_only=True` /
   `identity_claim=False`，措辞只用"候选"；分数是**余弦相似度，不是概率**。
   即使全片最像，也不能据此认定"就是它"，更不能据此认定责任。
2. **空结果 ≠ 不存在**。没有索引、没有候选向量、没有匹配时，返回
   `verdict=not_found_in_range` 或 `status=unavailable`，并带上已检索范围、
   方式、抽样密度与可放宽项；绝不把空列表当成"目标没出现"。
3. **不假装有编码器**。没有 embedder / embedder 不支持图像 / 图片不可读 /
   片段取不到帧 → 结构化 `unavailable` + 原因码，空向量不参与打分。

本模块**不读取视频、不做检测与跟踪**：帧由调用方抽样后传入（`from_clip(frames=...)`），
目标出现与否属于后续的检索/追踪能力。接线前它也**不注册成原语**——避免让模型被派去
调用一个未接执行面的工具（`agent/tools/registry.STATUS` 的口径）。

向量空间：模板记录 `embedder_profile`（`profile_id@revision`）。候选若带
`embedder_profile` 且与模板不同，按"空间不一致"记不可打分，而不是算出一个 0 分
冒充"不像"。
"""

from __future__ import annotations

import math
import time
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ...retrieval.embeddings import cosine

#: 模板来源（FR-029 的三种线索）。
SOURCES = ("image", "text", "clip")

SOURCE_LABELS: dict[str, tuple[str, str]] = {
    "image": ("图片线索", "image clue"),
    "text": ("文字线索", "text clue"),
    "clip": ("示例片段", "example clip"),
}

#: 模板状态：ready=语义编码器 + 向量齐全；degraded=有向量但编码器不是语义空间；
#: unavailable=没有可用向量（原因见 reason_code）。
STATUSES = ("ready", "degraded", "unavailable")
STATUS_LABELS: dict[str, tuple[str, str]] = {
    "ready": ("可用", "ready"),
    "degraded": ("降级可用（非语义向量）", "degraded (non-semantic vectors)"),
    "unavailable": ("不可用", "unavailable"),
}

#: 匹配方法标识：与 `retrieval/embeddings.cosine` 同一口径，换方法必须换标识。
MATCH_METHOD = "template_cosine_v1"

#: 展示/筛选的初值。**阈值未在标注集上校准**，只用于排序分档，不是概率。
DEFAULT_TOP_K = 5
DEFAULT_THRESHOLD = 0.62

#: 建立置信的启发式先验（不是校准过的概率）：图片线索最具体，文字最泛。
DEFAULT_CONFIDENCE: dict[str, float] = {"image": 0.6, "text": 0.5, "clip": 0.55}

#: 失败/降级原因码（双语）。缺能力时必须说得出来，而不是只给一个空结果。
REASON_LABELS: dict[str, tuple[str, str]] = {
    "embedder_not_configured": (
        "没有配置外观编码器（embedder），无法建立模板",
        "no appearance embedder is configured, so no template can be built",
    ),
    "embedder_not_semantic": (
        "编码器是词法兜底（非语义向量），分数只能当弱线索",
        "the embedder is a lexical fallback (non-semantic vectors); scores are weak clues",
    ),
    "embedder_failed": (
        "编码器调用失败，没有拿到向量",
        "the embedder call failed and produced no vector",
    ),
    "image_embedding_unsupported": (
        "当前编码器不支持图像/片段编码",
        "the active embedder does not support image or clip encoding",
    ),
    "image_not_found": (
        "线索图片/片段帧不可读",
        "the clue image or clip frames are not readable",
    ),
    "clip_has_no_frames": (
        "示例片段没有提供任何帧，无法建立外观向量",
        "the example clip provided no frames, so no appearance vector can be built",
    ),
    "index_not_built": (
        "本段尚未建索引，无法检索候选（未检索 ≠ 没有出现）",
        "no index exists for this range; not searched is not the same as absent",
    ),
    "candidate_vector_missing": (
        "候选没有外观向量，无法比较（缺索引特征 ≠ 不相似）",
        "candidates carry no appearance vectors; missing features is not dissimilarity",
    ),
    "vector_dimension_mismatch": (
        "候选向量维度与模板不一致，不能比较",
        "candidate vector dimension differs from the template; they cannot be compared",
    ),
    "vector_space_mismatch": (
        "候选向量来自不同的编码空间，不能比较",
        "candidate vectors come from a different embedding space; they cannot be compared",
    ),
    "candidate_without_id": (
        "候选缺 candidate_id，结果无法引用",
        "a candidate has no candidate_id, so the result cannot be cited",
    ),
    "template_unavailable": (
        "模板本身不可用（没有外观向量）",
        "the template itself is unavailable (no appearance vector)",
    ),
}


def reason_text(code: str, lang: str = "zh") -> str:
    """原因码 → 双语说明；未知码原样返回（不编一个假原因）。"""
    pair = REASON_LABELS.get(str(code))
    if pair is None:
        return str(code)
    return pair[0] if str(lang).lower() != "en" else pair[1]


def now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _new_id(prefix: str = "tmpl") -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def _l2(vector: Sequence[float]) -> tuple[float, ...]:
    norm = math.sqrt(sum(float(x) * float(x) for x in vector))
    if norm <= 0:
        return tuple(float(x) for x in vector)
    return tuple(float(x) / norm for x in vector)


def _vector(values: Any) -> tuple[float, ...]:
    """转成有限浮点元组；空/非法输入返回空元组（调用方按原因码降级）。"""
    if values is None:
        return ()
    if isinstance(values, (str, bytes)) or not isinstance(values, Sequence):
        return ()
    out: list[float] = []
    for value in values:
        if isinstance(value, bool):
            return ()
        try:
            number = float(value)
        except (TypeError, ValueError):
            return ()
        if not math.isfinite(number):
            return ()
        out.append(number)
    return tuple(out)


def _profile_of(embedder: Any) -> str:
    profile_id = str(getattr(embedder, "profile_id", "") or "")
    revision = str(getattr(embedder, "revision", "") or "")
    if profile_id and revision:
        return f"{profile_id}@{revision}"
    return profile_id or revision


def _semantic(embedder: Any) -> bool:
    return bool(getattr(embedder, "semantic", False))


def _same_attribute(expected: Any, actual: Any) -> bool:
    if isinstance(expected, str) and isinstance(actual, str):
        return expected.strip().lower() == actual.strip().lower()
    return expected == actual


@dataclass(frozen=True)
class TargetTemplate:
    """一条目标线索的登记记录（FR-029：来源 / 外观特征 / 向量 / 时间 / 置信 / 属性）。"""

    template_id: str
    source: str
    source_ref: str
    vector: tuple[float, ...]
    created_at: str
    confidence: float
    features: tuple[str, ...] = ()
    attributes: Mapping[str, Any] = field(default_factory=dict)
    embedder_profile: str = ""
    status: str = "ready"
    reason_code: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.template_id, str) or not self.template_id.strip():
            raise ValueError("template_id 必填 / template_id is required")
        if self.source not in SOURCES:
            raise ValueError(f"source 必须是 {SOURCES} 之一，实际 {self.source!r}")
        if not isinstance(self.source_ref, str) or not self.source_ref.strip():
            raise ValueError("source_ref 必填（图片路径/文字原文/片段引用）")
        if not isinstance(self.created_at, str) or not self.created_at.strip():
            raise ValueError("created_at 必填（ISO8601 UTC）")
        if not isinstance(self.vector, tuple) or any(
                not isinstance(x, float) or not math.isfinite(x) for x in self.vector):
            raise ValueError("vector 必须是有限浮点元组")
        if isinstance(self.confidence, bool) or not isinstance(self.confidence, (int, float)):
            raise ValueError("confidence 必须是 0..1 的数字")
        if not 0.0 <= float(self.confidence) <= 1.0:
            raise ValueError(f"confidence 必须在 0..1，实际 {self.confidence}")
        if self.status not in STATUSES:
            raise ValueError(f"status 必须是 {STATUSES} 之一，实际 {self.status!r}")
        if self.status == "unavailable":
            if not self.reason_code:
                raise ValueError("unavailable 模板必须给 reason_code")
            if self.vector:
                raise ValueError("unavailable 模板不得携带外观向量（避免被误用于打分）")
        elif not self.vector:
            raise ValueError(f"{self.status} 模板必须有外观向量")
        if self.status == "degraded" and not self.reason_code:
            raise ValueError("degraded 模板必须给 reason_code（说明为何只是降级可用）")
        if self.status != "degraded" and self.status != "unavailable" and self.reason_code:
            raise ValueError("ready 模板不应携带 reason_code")

    # ---- 构造 ---------------------------------------------------------
    @classmethod
    def _build(cls, *, source: str, source_ref: str, template_id: str = "",
               confidence: float | None, features: Sequence[str] = (),
               attributes: Mapping[str, Any] | None = None, created_at: str = "",
               embedder_profile: str = "", status: str, reason_code: str = "",
               vector: Sequence[float] = ()) -> "TargetTemplate":
        return cls(
            template_id=(template_id or _new_id()).strip(),
            source=source,
            source_ref=source_ref,
            vector=_l2(_vector(vector)),
            created_at=created_at or now_iso(),
            confidence=float(DEFAULT_CONFIDENCE[source] if confidence is None else confidence),
            features=tuple(str(item) for item in features if str(item).strip()),
            attributes=dict(attributes or {}),
            embedder_profile=embedder_profile,
            status=status,
            reason_code=reason_code,
        )

    @classmethod
    def _unavailable(cls, *, source: str, source_ref: str, reason_code: str,
                     template_id: str = "", confidence: float = 0.0,
                     features: Sequence[str] = (), attributes: Mapping[str, Any] | None = None,
                     created_at: str = "", embedder_profile: str = "") -> "TargetTemplate":
        return cls._build(
            source=source, source_ref=source_ref, template_id=template_id,
            confidence=confidence, features=features, attributes=attributes,
            created_at=created_at, embedder_profile=embedder_profile,
            status="unavailable", reason_code=reason_code,
        )

    @classmethod
    def from_text(cls, text: str, *, embedder: Any = None, template_id: str = "",
                  confidence: float | None = None, features: Sequence[str] = (),
                  attributes: Mapping[str, Any] | None = None,
                  created_at: str = "") -> "TargetTemplate":
        """从文字描述建立模板。没有 embedder → 结构化 unavailable。"""
        description = str(text or "").strip()
        if not description:
            raise ValueError("text 必填（目标线索的文字描述）")
        if embedder is None:
            return cls._unavailable(source="text", source_ref=description,
                                    reason_code="embedder_not_configured",
                                    template_id=template_id, confidence=0.0,
                                    features=features, attributes=attributes,
                                    created_at=created_at)
        try:
            vectors = embedder.embed_texts([description])
        except Exception as exc:  # noqa: BLE001 - 编码器失败要如实降级
            return cls._unavailable(
                source="text", source_ref=description, reason_code="embedder_failed",
                template_id=template_id, confidence=0.0, features=features,
                attributes={**dict(attributes or {}), "embedder_error": type(exc).__name__},
                created_at=created_at, embedder_profile=_profile_of(embedder))
        vector = _vector((vectors or [[]])[0] if vectors else [])
        if not vector:
            return cls._unavailable(
                source="text", source_ref=description, reason_code="embedder_failed",
                template_id=template_id, confidence=0.0, features=features,
                attributes=attributes, created_at=created_at,
                embedder_profile=_profile_of(embedder))
        degraded = not _semantic(embedder)
        return cls._build(
            source="text", source_ref=description, template_id=template_id,
            confidence=confidence, features=features, attributes=attributes,
            created_at=created_at, embedder_profile=_profile_of(embedder),
            status="degraded" if degraded else "ready",
            reason_code="embedder_not_semantic" if degraded else "",
            vector=vector,
        )

    @classmethod
    def from_image(cls, image: str | Path, *, embedder: Any = None, template_id: str = "",
                   confidence: float | None = None, features: Sequence[str] = (),
                   attributes: Mapping[str, Any] | None = None,
                   created_at: str = "") -> "TargetTemplate":
        """从一张图片建立模板。编码器不支持图像时如实 unavailable。"""
        path = Path(image)
        ref = str(image)
        if embedder is None:
            return cls._unavailable(source="image", source_ref=ref,
                                    reason_code="embedder_not_configured",
                                    template_id=template_id, confidence=0.0,
                                    features=features, attributes=attributes,
                                    created_at=created_at)
        if not callable(getattr(embedder, "embed_images", None)):
            return cls._unavailable(source="image", source_ref=ref,
                                    reason_code="image_embedding_unsupported",
                                    template_id=template_id, confidence=0.0,
                                    features=features, attributes=attributes,
                                    created_at=created_at,
                                    embedder_profile=_profile_of(embedder))
        if not path.is_file():
            return cls._unavailable(source="image", source_ref=ref,
                                    reason_code="image_not_found",
                                    template_id=template_id, confidence=0.0,
                                    features=features, attributes=attributes,
                                    created_at=created_at,
                                    embedder_profile=_profile_of(embedder))
        try:
            vectors = embedder.embed_images([path])
        except Exception as exc:  # noqa: BLE001 - 编码器失败要如实降级
            return cls._unavailable(
                source="image", source_ref=ref, reason_code="embedder_failed",
                template_id=template_id, confidence=0.0, features=features,
                attributes={**dict(attributes or {}), "embedder_error": type(exc).__name__},
                created_at=created_at, embedder_profile=_profile_of(embedder))
        vector = _vector((vectors or [[]])[0] if vectors else [])
        if not vector:
            return cls._unavailable(
                source="image", source_ref=ref, reason_code="embedder_failed",
                template_id=template_id, confidence=0.0, features=features,
                attributes=attributes, created_at=created_at,
                embedder_profile=_profile_of(embedder))
        degraded = not _semantic(embedder)
        return cls._build(
            source="image", source_ref=ref, template_id=template_id,
            confidence=confidence, features=features, attributes=attributes,
            created_at=created_at, embedder_profile=_profile_of(embedder),
            status="degraded" if degraded else "ready",
            reason_code="embedder_not_semantic" if degraded else "",
            vector=vector,
        )

    @classmethod
    def from_clip(cls, frames: Sequence[str | Path], *, embedder: Any = None,
                  clip_ref: str = "", template_id: str = "",
                  confidence: float | None = None, features: Sequence[str] = (),
                  attributes: Mapping[str, Any] | None = None,
                  created_at: str = "") -> "TargetTemplate":
        """从示例片段（**调用方抽好的帧**，本模块不读视频）建立模板。

        多帧向量取平均后归一；缺帧/不可读帧如实计入 `attributes`，一帧都读不到
        则 unavailable。
        """
        paths = [Path(item) for item in frames or ()]
        ref = str(clip_ref or (f"frames:{len(paths)}"))
        if not paths:
            return cls._unavailable(source="clip", source_ref=ref,
                                    reason_code="clip_has_no_frames",
                                    template_id=template_id, confidence=0.0,
                                    features=features, attributes=attributes,
                                    created_at=created_at)
        if embedder is None:
            return cls._unavailable(source="clip", source_ref=ref,
                                    reason_code="embedder_not_configured",
                                    template_id=template_id, confidence=0.0,
                                    features=features,
                                    attributes={**dict(attributes or {}),
                                                "frame_count": len(paths)},
                                    created_at=created_at)
        if not callable(getattr(embedder, "embed_images", None)):
            return cls._unavailable(source="clip", source_ref=ref,
                                    reason_code="image_embedding_unsupported",
                                    template_id=template_id, confidence=0.0,
                                    features=features,
                                    attributes={**dict(attributes or {}),
                                                "frame_count": len(paths)},
                                    created_at=created_at,
                                    embedder_profile=_profile_of(embedder))
        readable = [path for path in paths if path.is_file()]
        if not readable:
            return cls._unavailable(source="clip", source_ref=ref,
                                    reason_code="image_not_found",
                                    template_id=template_id, confidence=0.0,
                                    features=features, attributes=attributes,
                                    created_at=created_at,
                                    embedder_profile=_profile_of(embedder))
        try:
            vectors = embedder.embed_images(readable)
        except Exception as exc:  # noqa: BLE001 - 编码器失败要如实降级
            return cls._unavailable(
                source="clip", source_ref=ref, reason_code="embedder_failed",
                template_id=template_id, confidence=0.0, features=features,
                attributes={**dict(attributes or {}), "embedder_error": type(exc).__name__},
                created_at=created_at, embedder_profile=_profile_of(embedder))
        matrix = [_vector(item) for item in (vectors or [])]
        matrix = [item for item in matrix if item]
        if not matrix:
            return cls._unavailable(
                source="clip", source_ref=ref, reason_code="embedder_failed",
                template_id=template_id, confidence=0.0, features=features,
                attributes=attributes, created_at=created_at,
                embedder_profile=_profile_of(embedder))
        dimension = len(matrix[0])
        if any(len(item) != dimension for item in matrix):
            return cls._unavailable(
                source="clip", source_ref=ref, reason_code="embedder_failed",
                template_id=template_id, confidence=0.0, features=features,
                attributes={**dict(attributes or {}),
                            "embedder_error": "inconsistent_dimension"},
                created_at=created_at, embedder_profile=_profile_of(embedder))
        mean = [sum(item[i] for item in matrix) / len(matrix) for i in range(dimension)]
        degraded = not _semantic(embedder)
        merged_attributes = {**dict(attributes or {}), "frame_count": len(readable)}
        if len(readable) < len(paths):
            merged_attributes["missing_frames"] = len(paths) - len(readable)
        return cls._build(
            source="clip", source_ref=ref, template_id=template_id,
            confidence=confidence, features=features, attributes=merged_attributes,
            created_at=created_at, embedder_profile=_profile_of(embedder),
            status="degraded" if degraded else "ready",
            reason_code="embedder_not_semantic" if degraded else "",
            vector=mean,
        )

    # ---- 序列化 -------------------------------------------------------
    def to_dict(self) -> dict[str, Any]:
        return {
            "template_id": self.template_id,
            "source": self.source,
            "source_ref": self.source_ref,
            "vector": list(self.vector),
            "created_at": self.created_at,
            "confidence": self.confidence,
            "confidence_kind": "heuristic_prior",
            "features": list(self.features),
            "attributes": dict(self.attributes),
            "embedder_profile": self.embedder_profile,
            "status": self.status,
            "reason_code": self.reason_code,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "TargetTemplate":
        if not isinstance(data, Mapping):
            raise ValueError("模板必须是对象 / template must be an object")
        required = ("template_id", "source", "source_ref", "vector", "created_at",
                    "confidence", "status")
        missing = [key for key in required if key not in data]
        if missing:
            raise ValueError(f"模板缺字段：{', '.join(missing)}")
        vector = _vector(data.get("vector"))
        if data["status"] != "unavailable" and not vector:
            raise ValueError("模板缺可用向量（unavailable 之外的状态必须有向量）")
        return cls(
            template_id=data["template_id"],
            source=data["source"],
            source_ref=data["source_ref"],
            vector=vector,
            created_at=data["created_at"],
            confidence=float(data["confidence"]),
            features=tuple(data.get("features") or ()),
            attributes=dict(data.get("attributes") or {}),
            embedder_profile=str(data.get("embedder_profile") or ""),
            status=data["status"],
            reason_code=str(data.get("reason_code") or ""),
        )

    # ---- 说明 ---------------------------------------------------------
    def explain(self, lang: str = "zh") -> dict[str, Any]:
        """模板自述（双语可渲染）：来源、状态、置信、向量空间、不可用原因。"""
        zh = str(lang).lower() != "en"
        source_label = SOURCE_LABELS[self.source][0 if zh else 1]
        status_label = STATUS_LABELS[self.status][0 if zh else 1]
        reason = reason_text(self.reason_code, "zh" if zh else "en") if self.reason_code else ""
        return {
            "template_id": self.template_id,
            "source": self.source,
            "source_label": source_label,
            "source_ref": self.source_ref,
            "status": self.status,
            "status_label": status_label,
            "confidence": self.confidence,
            "confidence_kind": "heuristic_prior",
            "vector_dimension": len(self.vector),
            "embedder_profile": self.embedder_profile,
            "created_at": self.created_at,
            "reason_code": self.reason_code,
            "reason": reason,
            "candidate_only": True,
        }

    # ---- 匹配 ---------------------------------------------------------
    def match(self, candidates: Sequence[Mapping[str, Any]], *,
              index_available: bool = True,
              top_k: int = DEFAULT_TOP_K,
              threshold: float = DEFAULT_THRESHOLD,
              t_range: tuple[float, float] | None = None,
              density_fps: float | None = None,
              method: str = MATCH_METHOD) -> dict[str, Any]:
        """在候选上排序（FR-030/031）：返回候选 + 分数 + 理由，**从不断言身份**。

        候选是调用方从检索/跟踪拿到的区间候选，每个至少要有可引用的
        `candidate_id` 与外观 `vector`；可带 `attributes/t_start/t_end/frame/
        entity_id/embedder_profile`。缺向量/维度不符/空间不符的候选记入
        `unscorable_reasons`，不参与排序，也不被当成"不像"。
        """
        if isinstance(top_k, bool) or not isinstance(top_k, int) or top_k < 1:
            raise ValueError("top_k 必须是 >=1 的整数")
        if isinstance(threshold, bool) or not isinstance(threshold, (int, float)) \
                or not 0.0 <= float(threshold) <= 1.0:
            raise ValueError("threshold 必须在 0..1")
        if not isinstance(index_available, bool):
            raise ValueError("index_available 必须是 bool")
        if density_fps is not None and (
                isinstance(density_fps, bool) or not isinstance(density_fps, (int, float))
                or float(density_fps) <= 0):
            raise ValueError("density_fps 必须是正数或 None")
        searched = {
            "t_start": None if t_range is None else float(t_range[0]),
            "t_end": None if t_range is None else float(t_range[1]),
            "method": str(method),
            "density_fps": None if density_fps is None else float(density_fps),
            "candidates": len(candidates),
            "scored": 0,
            "unscorable": 0,
        }
        if t_range is not None and searched["t_start"] > searched["t_end"]:
            raise ValueError("t_range 必须 t_start <= t_end")

        report: dict[str, Any] = {
            "template_id": self.template_id,
            "template_source": self.source,
            "template_status": self.status,
            "template_profile": self.embedder_profile,
            "template_confidence": self.confidence,
            "template_confidence_kind": "heuristic_prior",
            "template_features": list(self.features),
            "method": str(method),
            "score_kind": "cosine_similarity",
            "threshold": float(threshold),
            "top_k": top_k,
            "candidate_only": True,
            "identity_claim": False,
            "searched": searched,
            "matches": [],
            "unscorable_reasons": {},
            "verdict": "unavailable",
            "claim_zh": "",
            "claim_en": "",
            "limits_zh": [
                "分数是余弦相似度，不是概率，也不代表身份确认",
                "模板只与候选向量比较，不做检测/跟踪/遮挡推断",
                "阈值是初值、未在标注集上校准",
            ],
            "limits_en": [
                "the score is cosine similarity, not a probability and not an identity check",
                "the template only compares appearance vectors; no detection/tracking/occlusion logic",
                "the threshold is an initial value and has not been calibrated on a labelled set",
            ],
            "relaxations_zh": [],
            "relaxations_en": [],
            "unavailable": None,
        }
        if self.status == "degraded":
            note_zh = reason_text("embedder_not_semantic", "zh")
            note_en = reason_text("embedder_not_semantic", "en")
            report["limits_zh"].append(f"模板向量为降级空间（{self.embedder_profile or 'unknown'}）：{note_zh}")
            report["limits_en"].append(
                f"template vectors are from a degraded space ({self.embedder_profile or 'unknown'}): {note_en}")

        if self.status == "unavailable":
            return self._unavailable_report(
                report, searched, code=self.reason_code or "template_unavailable")
        if not index_available:
            return self._unavailable_report(report, searched, code="index_not_built")

        def _drop(code: str) -> None:
            counts = report["unscorable_reasons"]
            counts[code] = int(counts.get(code, 0)) + 1
            searched["unscorable"] = int(searched["unscorable"]) + 1

        scored: list[dict[str, Any]] = []
        for item in candidates:
            if not isinstance(item, Mapping):
                raise ValueError("候选必须是 dict / candidates must be mappings")
            candidate_id = str(item.get("candidate_id") or item.get("id") or "").strip()
            if not candidate_id:
                _drop("candidate_without_id")
                continue
            candidate_vector = _vector(item.get("vector"))
            if not candidate_vector:
                _drop("candidate_vector_missing")
                continue
            if len(candidate_vector) != len(self.vector):
                _drop("vector_dimension_mismatch")
                continue
            candidate_profile = str(item.get("embedder_profile") or "")
            if candidate_profile and self.embedder_profile \
                    and candidate_profile != self.embedder_profile:
                _drop("vector_space_mismatch")
                continue
            score = round(float(cosine(list(self.vector), list(candidate_vector))), 4)
            hits, misses = self._compare_attributes(item.get("attributes"))
            scored.append({
                "candidate_id": candidate_id,
                "score": score,
                "score_kind": "cosine_similarity",
                "band": ("high" if score >= 0.8 else
                         "medium" if score >= float(threshold) else "low"),
                "candidate_only": True,
                "assertion": "candidate_only",
                "reasons_zh": self._match_reasons(score, hits, misses, zh=True),
                "reasons_en": self._match_reasons(score, hits, misses, zh=False),
                "attribute_hits": hits,
                "attribute_misses": misses,
                "t_start": self._number(item.get("t_start", item.get("t0"))),
                "t_end": self._number(item.get("t_end", item.get("t1"))),
                "frame": item.get("frame"),
                "entity_id": item.get("entity_id"),
                "track_id": item.get("track_id"),
            })
        searched["scored"] = len(scored)
        if not candidates:
            return self._not_found_report(report, searched, threshold=float(threshold),
                                           best=None, scored=0)
        if not scored:
            return self._unavailable_report(
                report, searched, code="candidate_vector_missing")
        ranked = sorted(scored, key=lambda row: (-float(row["score"]), str(row["candidate_id"])))
        accepted = [row for row in ranked if float(row["score"]) >= float(threshold)][:top_k]
        report["matches"] = accepted
        best = float(ranked[0]["score"])
        if not accepted:
            return self._not_found_report(report, searched, threshold=float(threshold),
                                           best=best, scored=len(ranked))
        report["verdict"] = "candidates"
        report["claim_zh"] = (
            f"在已给候选中找到 {len(accepted)} 个超过阈值 {float(threshold):.2f} 的候选"
            f"（最高余弦 {best:.2f}）。候选只是线索：分数是外观相似度，不是概率，"
            "不能据此断言“就是它”，需要人工复核或更强证据。")
        report["claim_en"] = (
            f"{len(accepted)} candidate(s) exceed the {float(threshold):.2f} threshold "
            f"(best cosine {best:.2f}). Candidates are leads only: the score is appearance "
            "similarity, not a probability, and this is not an identity claim; human review "
            "or stronger evidence is required.")
        return report

    # ---- 匹配内部 -----------------------------------------------------
    def _unavailable_report(self, report: dict[str, Any], searched: dict[str, Any], *,
                            code: str) -> dict[str, Any]:
        report["verdict"] = "unavailable"
        report["unavailable"] = {
            "reason_code": code,
            "reason_zh": reason_text(code, "zh"),
            "reason_en": reason_text(code, "en"),
        }
        report["claim_zh"] = (
            f"目标匹配不可用（{reason_text(code, 'zh')}）；未给出任何匹配结论，"
            "也不把空结果当作“目标没有出现”。")
        report["claim_en"] = (
            f"target matching is unavailable ({reason_text(code, 'en')}); no match conclusion "
            "is given, and an empty result is not evidence of absence.")
        return report

    def _not_found_report(self, report: dict[str, Any], searched: dict[str, Any], *,
                          threshold: float, best: float | None,
                          scored: int) -> dict[str, Any]:
        report["verdict"] = "not_found_in_range"
        span_zh = ("未提供" if searched["t_start"] is None
                   else f"{searched['t_start']:.2f}-{searched['t_end']:.2f}s")
        span_en = ("not provided" if searched["t_start"] is None
                   else f"{searched['t_start']:.2f}-{searched['t_end']:.2f}s")
        density_zh = ("未提供" if searched["density_fps"] is None
                      else f"{searched['density_fps']:.2f}fps")
        density_en = ("not provided" if searched["density_fps"] is None
                      else f"{searched['density_fps']:.2f}fps")
        best_zh = "无可比较候选" if best is None else f"最高余弦 {best:.2f}"
        best_en = "no comparable candidate" if best is None else f"best cosine {best:.2f}"
        report["relaxations_zh"] = [
            f"降低阈值（当前 {threshold:.2f}）",
            f"扩大检索区间（当前 {span_zh}）",
            "补充更具体的外观线索（颜色 + 类别 + 服饰/车牌等）",
            "换用图片或示例片段作为线索",
        ]
        report["relaxations_en"] = [
            f"lower the threshold (currently {threshold:.2f})",
            f"widen the searched range (currently {span_en})",
            "add more specific appearance clues (colour + class + clothing/plate, etc.)",
            "use an image or an example clip as the clue",
        ]
        report["claim_zh"] = (
            f"在本段未找到超过阈值 {threshold:.2f} 的候选（{best_zh}；已给候选 "
            f"{searched['candidates']} 条、可打分 {scored} 条；范围 {span_zh}，"
            f"方式 {searched['method']}，密度 {density_zh}）。未找到 ≠ 没有出现，"
            "可按 relaxations 放宽后重试。")
        report["claim_en"] = (
            f"no candidate above the {threshold:.2f} threshold was found in this range "
            f"({best_en}; {searched['candidates']} candidate(s) given, {scored} scored; "
            f"range {span_en}, method {searched['method']}, density {density_en}). "
            "Not found is not the same as absent; retry with the listed relaxations.")
        return report

    def _compare_attributes(self, candidate_attributes: Any) -> tuple[list[dict[str, Any]],
                                                                     list[dict[str, Any]]]:
        """标量属性对比：命中/冲突都保留 key 与两侧取值，理由按语言渲染。"""
        if not self.attributes or not isinstance(candidate_attributes, Mapping):
            return [], []
        hits: list[dict[str, Any]] = []
        misses: list[dict[str, Any]] = []
        for key, expected in self.attributes.items():
            if isinstance(expected, (dict, list, tuple, set)):
                continue  # 只比较标量属性，避免拿嵌套结构做等价判断
            if key not in candidate_attributes:
                continue
            actual = candidate_attributes[key]
            if _same_attribute(expected, actual):
                hits.append({"key": key, "value": actual})
            else:
                misses.append({"key": key, "expected": expected, "actual": actual})
        return hits, misses

    @staticmethod
    def _match_reasons(score: float, hits: list[dict[str, Any]],
                       misses: list[dict[str, Any]], *, zh: bool) -> list[str]:
        reasons = [
            (f"外观向量余弦 {score:.2f}（相似度，不是身份概率）" if zh
             else f"appearance cosine {score:.2f} (similarity, not identity probability)")
        ]
        if hits:
            joined = "、".join(f"{item['key']}={item['value']}" for item in hits) if zh \
                else ", ".join(f"{item['key']}={item['value']}" for item in hits)
            reasons.append(("属性一致：" + joined) if zh else ("matching attributes: " + joined))
        if misses:
            joined = ("；".join(
                f"{item['key']}: 期望 {item['expected']}，候选 {item['actual']}" for item in misses)
                if zh else "; ".join(
                f"{item['key']}: expected {item['expected']}, candidate {item['actual']}"
                for item in misses))
            reasons.append(("属性不一致：" + joined) if zh
                           else ("conflicting attributes: " + joined))
        if not hits and not misses:
            reasons.append(("候选未提供可比较属性，仅按外观向量排序" if zh
                            else "candidate provided no comparable attributes; ranked by "
                                 "appearance vector only"))
        return reasons

    @staticmethod
    def _number(value: Any) -> float | None:
        if value is None or isinstance(value, bool):
            return None
        try:
            number = float(value)
        except (TypeError, ValueError):
            return None
        return number if math.isfinite(number) else None


__all__ = [
    "DEFAULT_CONFIDENCE",
    "DEFAULT_THRESHOLD",
    "DEFAULT_TOP_K",
    "MATCH_METHOD",
    "REASON_LABELS",
    "SOURCES",
    "SOURCE_LABELS",
    "STATUSES",
    "STATUS_LABELS",
    "TargetTemplate",
    "now_iso",
    "reason_text",
]
