"""能力注册表与路由（011 FR-017/018/024/081）。

设计取舍：

- **描述符是数据，不是代码分支**：路由只看 `kind/tasks/health/deployment/policy`，
  不在调用点写“如果有 VLM 就用 VLM”的隐藏规则。
- **health 来自真实状态**：模型档案、权重文件、检索开关在构造时探测；探测不到就
  `unavailable`/`unknown`，绝不把“没配置”写成“ready”。
- **路由必须留痕**：每次选择都产出候选、分数、选择、降级链与版本；调用方写
  `routing_decisions`，不得静默替换成更弱的能力。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..platform.config import PlatformSettings
from ..platform.db import Database, now_iso
from ..platform.security import gen_id


class LocalizedText(BaseModel):
    model_config = ConfigDict(extra="forbid")
    zh: str = Field(min_length=1)
    en: str = Field(min_length=1)


class CapabilityModalities(BaseModel):
    model_config = ConfigDict(extra="forbid")
    input: list[str] = Field(min_length=1)
    output: list[str] = Field(min_length=1)


class CapabilityCost(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["compute", "token", "request", "license", "zero"]
    unit: str = Field(min_length=1)
    estimate: float = Field(ge=0.0)
    currency: str = "USD"


class CapabilityLatency(BaseModel):
    model_config = ConfigDict(extra="forbid")
    p50_ms: float = Field(ge=0.0)
    p95_ms: float = Field(ge=0.0)


class CapabilityQuality(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["measured", "unknown"] = "unknown"
    benchmark: str = ""
    metric: str = ""
    value: float | None = None
    sample_size: int | None = Field(default=None, ge=0)
    version: str = ""

    @model_validator(mode="after")
    def _measured_needs_evidence(self) -> "CapabilityQuality":
        if self.status == "measured":
            missing = [
                name for name, value in (
                    ("benchmark", self.benchmark), ("metric", self.metric),
                    ("value", self.value), ("sample_size", self.sample_size),
                ) if value in (None, "")
            ]
            if missing:
                raise ValueError(f"quality=measured 缺少可复现字段：{missing}")
        return self


class CapabilityConstraints(BaseModel):
    model_config = ConfigDict(extra="allow")
    max_resolution: str = ""
    min_object_px: float | None = Field(default=None, ge=0.0)
    night: Literal["supported", "degraded", "unsupported", "unknown"] = "unknown"
    occlusion: Literal["supported", "degraded", "unsupported", "unknown"] = "unknown"
    notes: LocalizedText | None = None


class CapabilityDescriptor(BaseModel):
    model_config = ConfigDict(extra="forbid")

    capability_id: str = Field(pattern=r"^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$")
    kind: Literal["llm", "vlm", "embedding", "detector", "tracker", "cv",
                  "retrieval", "ocr", "asr", "sensor", "action", "agent"]
    display_name: LocalizedText
    modalities: CapabilityModalities
    tasks: list[str] = Field(min_length=1)
    deployment: list[Literal["central", "edge"]] = Field(min_length=1)
    resources: dict[str, Any] = Field(default_factory=dict)
    cost: CapabilityCost
    latency: CapabilityLatency
    quality: CapabilityQuality = Field(default_factory=CapabilityQuality)
    constraints: CapabilityConstraints = Field(default_factory=CapabilityConstraints)
    version: str = Field(min_length=1)
    health: Literal["ready", "degraded", "unavailable", "unknown"] = "unknown"
    fallback: list[str] = Field(default_factory=list)
    license: str = ""


@dataclass
class ModelSnapshot:
    """当前账号可用的模型档案快照；只含“是否可用/是否视觉”，不含密钥。"""

    configured: bool = False
    vision: bool = False
    vision_ok: bool = False
    fast_model: str = ""
    strong_model: str = ""
    source: str = ""
    base_url: str = ""


def _health_rank(health: str) -> int:
    return {"ready": 3, "degraded": 2, "unknown": 1, "unavailable": 0}.get(health, 0)


def _localized(zh: str, en: str) -> LocalizedText:
    return LocalizedText(zh=zh, en=en)


def _zero_cost() -> CapabilityCost:
    return CapabilityCost(kind="zero", unit="call", estimate=0.0)


def _weight_exists(settings: PlatformSettings, relative: str) -> bool:
    path = Path(settings.repo_root) / relative
    return path.is_file()


def build_registry(settings: PlatformSettings, *, model: ModelSnapshot | None = None,
                   db: Database | None = None, tenant_id: str = "") -> "CapabilityRegistry":
    """按真实运行状态构造能力清单。"""
    model = model or ModelSnapshot()
    descriptors: list[CapabilityDescriptor] = []

    llm_health = "ready" if model.configured else "unavailable"
    descriptors.append(CapabilityDescriptor(
        capability_id="llm.gateway.chat",
        kind="llm",
        display_name=_localized("大模型网关（对话/规划/合成）", "LLM gateway (chat/plan/compose)"),
        modalities=CapabilityModalities(input=["text"], output=["text", "json"]),
        tasks=["intent", "plan", "compose", "review", "general_chat"],
        deployment=["central"],
        resources={"gpu": False},
        cost=CapabilityCost(kind="token", unit="1k_tokens", estimate=0.0),
        latency=CapabilityLatency(p50_ms=1800.0, p95_ms=6000.0),
        quality=CapabilityQuality(status="unknown"),
        constraints=CapabilityConstraints(night="unknown", occlusion="unknown"),
        version=model.fast_model or "unconfigured",
        health=llm_health,
        fallback=[],
        license="provider terms",
    ))
    descriptors.append(CapabilityDescriptor(
        capability_id="vlm.gateway.frame_qa",
        kind="vlm",
        display_name=_localized("视觉问答（证据帧）", "Vision QA (evidence frames)"),
        modalities=CapabilityModalities(input=["image", "text"], output=["text", "json"]),
        tasks=["observe_frame", "read_scene_text", "describe_frame"],
        deployment=["central"],
        resources={"gpu": False},
        cost=CapabilityCost(kind="token", unit="1k_tokens", estimate=0.0),
        latency=CapabilityLatency(p50_ms=2500.0, p95_ms=9000.0),
        quality=CapabilityQuality(status="unknown"),
        constraints=CapabilityConstraints(
            max_resolution="model dependent", night="unknown", occlusion="unknown",
            notes=_localized("只回答帧内可见内容，不做事件定性", "Frame-visible content only; no event determination"),
        ),
        version=model.fast_model if (model.vision and model.vision_ok) else "unconfigured",
        health="ready" if (model.configured and model.vision and model.vision_ok) else "unavailable",
        fallback=[],
        license="provider terms",
    ))

    embedder = str(getattr(settings, "retrieval_embedder", "auto") or "auto")
    retrieval_on = bool(getattr(settings, "retrieval_enabled", True))
    model_dir = str(getattr(settings, "retrieval_model_dir", "") or "")
    visual_ready = retrieval_on and (
        embedder not in ("auto", "stub") and bool(model_dir) and Path(model_dir).is_dir())
    descriptors.append(CapabilityDescriptor(
        capability_id="retrieval.lexical.text",
        kind="retrieval",
        display_name=_localized("词法检索（事件/报告/标签）", "Lexical retrieval (events/reports/labels)"),
        modalities=CapabilityModalities(input=["text"], output=["text", "score"]),
        tasks=["search_text", "search_label", "task_search"],
        deployment=["central", "edge"],
        resources={"gpu": False, "cpu_cores": 1},
        cost=_zero_cost(),
        latency=CapabilityLatency(p50_ms=40.0, p95_ms=250.0),
        quality=CapabilityQuality(status="unknown"),
        constraints=CapabilityConstraints(
            notes=_localized("召回依赖已入库文本，不是语义理解", "Recall depends on indexed text, not semantic understanding")),
        version="lexical_v1",
        health="ready" if retrieval_on else "unavailable",
        fallback=[],
        license="internal",
    ))
    descriptors.append(CapabilityDescriptor(
        capability_id="retrieval.visual.crossmodal",
        kind="embedding",
        display_name=_localized("跨模态向量检索", "Cross-modal vector retrieval"),
        modalities=CapabilityModalities(input=["text", "image", "video"], output=["vector", "score"]),
        tasks=["search_image", "search_video", "search_text_visual"],
        deployment=["central", "edge"],
        resources={"gpu": False, "cpu_cores": 4, "memory_mb": 4096},
        cost=CapabilityCost(kind="compute", unit="query", estimate=0.0),
        latency=CapabilityLatency(p50_ms=300.0, p95_ms=1500.0),
        quality=CapabilityQuality(status="unknown"),
        constraints=CapabilityConstraints(
            notes=_localized(
                "视觉分是余弦相似度，不是概率；相似不等于同一目标",
                "Visual scores are cosine similarity, not probabilities; similar is not the same target",
            )),
        version=f"{embedder}:{getattr(settings, 'retrieval_mrl_dim', 768)}",
        health="ready" if visual_ready else ("degraded" if retrieval_on else "unavailable"),
        fallback=["retrieval.lexical.text"],
        license="model dependent",
    ))

    yolox = _weight_exists(settings, "var/models/yolox_s.onnx")
    dfine = _weight_exists(settings, "var/models/manifest.yaml")
    descriptors.append(CapabilityDescriptor(
        capability_id="detector.yolox.small",
        kind="detector",
        display_name=_localized("YOLOX-S 小模型（候选生成）", "YOLOX-S small detector (candidates)"),
        modalities=CapabilityModalities(input=["image", "video"], output=["boxes", "labels"]),
        tasks=["vehicle_detection", "person_detection", "candidate_generation"],
        deployment=["central", "edge"],
        resources={"gpu": False, "cpu_cores": 2},
        cost=_zero_cost(),
        latency=CapabilityLatency(p50_ms=80.0, p95_ms=250.0),
        quality=CapabilityQuality(status="unknown"),
        constraints=CapabilityConstraints(
            max_resolution="640-1280", min_object_px=12.0, night="degraded", occlusion="degraded",
            notes=_localized("只产候选，不做事件定性", "Candidates only; no event determination"),
        ),
        version="yolox-s",
        health="ready" if yolox else "unavailable",
        fallback=[],
        license="Apache-2.0 (model weights fetched separately)",
    ))
    descriptors.append(CapabilityDescriptor(
        capability_id="detector.dfine.roaduser",
        kind="detector",
        display_name=_localized("D-FINE 道路用户检测", "D-FINE road-user detector"),
        modalities=CapabilityModalities(input=["image", "video"], output=["boxes", "labels", "tracks"]),
        tasks=["road_user_detection", "candidate_generation"],
        deployment=["central", "edge"],
        resources={"gpu": False, "cpu_cores": 4},
        cost=_zero_cost(),
        latency=CapabilityLatency(p50_ms=120.0, p95_ms=350.0),
        quality=CapabilityQuality(status="unknown"),
        constraints=CapabilityConstraints(
            night="degraded", occlusion="degraded",
            notes=_localized("权重与 11 类清单未在当前仓库验证", "Weights and 11-class manifest are not verified in this repo"),
        ),
        version="dfine-roaduser",
        health="ready" if dfine else "unavailable",
        fallback=["detector.yolox.small"],
        license="model dependent",
    ))
    descriptors.append(CapabilityDescriptor(
        capability_id="tracker.bytetrack.generic",
        kind="tracker",
        display_name=_localized("ByteTrack 风格跟踪", "ByteTrack-style tracking"),
        modalities=CapabilityModalities(input=["boxes", "frames"], output=["tracks"]),
        tasks=["multi_object_tracking", "timeline"],
        deployment=["central", "edge"],
        resources={"gpu": False, "cpu_cores": 1},
        cost=_zero_cost(),
        latency=CapabilityLatency(p50_ms=15.0, p95_ms=60.0),
        quality=CapabilityQuality(status="unknown"),
        constraints=CapabilityConstraints(occlusion="degraded"),
        version="bytetrack_v1",
        health="ready",
        fallback=[],
        license="internal",
    ))
    descriptors.append(CapabilityDescriptor(
        capability_id="ocr.vlm.visibility",
        kind="ocr",
        display_name=_localized("视觉模型 OCR（画面文字）", "Vision-model OCR (on-screen text)"),
        modalities=CapabilityModalities(input=["image", "text"], output=["text"]),
        tasks=["read_on_screen_text"],
        deployment=["central"],
        resources={"gpu": False},
        cost=CapabilityCost(kind="token", unit="1k_tokens", estimate=0.0),
        latency=CapabilityLatency(p50_ms=2000.0, p95_ms=7000.0),
        quality=CapabilityQuality(status="unknown"),
        constraints=CapabilityConstraints(
            notes=_localized("仅限可见文字；不保证逐字准确", "Visible text only; verbatim accuracy not guaranteed"),
        ),
        version=model.fast_model if (model.vision and model.vision_ok) else "unconfigured",
        health="ready" if (model.configured and model.vision and model.vision_ok) else "unavailable",
        fallback=[],
        license="provider terms",
    ))
    descriptors.append(CapabilityDescriptor(
        capability_id="asr.whisper.local",
        kind="asr",
        display_name=_localized("语音转写（未接入）", "Speech transcription (not integrated)"),
        modalities=CapabilityModalities(input=["audio"], output=["text"]),
        tasks=["transcribe_audio"],
        deployment=["central"],
        resources={"gpu": False},
        cost=_zero_cost(),
        latency=CapabilityLatency(p50_ms=0.0, p95_ms=0.0),
        quality=CapabilityQuality(status="unknown"),
        constraints=CapabilityConstraints(
            notes=_localized("当前版本未接入音频塔", "Audio modality is not integrated in this version"),
        ),
        version="none",
        health="unavailable",
        fallback=[],
        license="n/a",
    ))
    descriptors.append(CapabilityDescriptor(
        capability_id="action.platform.write",
        kind="action",
        display_name=_localized("平台写操作（需确认）", "Platform write actions (confirmation required)"),
        modalities=CapabilityModalities(input=["json"], output=["json"]),
        tasks=["start_analysis", "export_evidence", "disposition"],
        deployment=["central", "edge"],
        resources={"gpu": False},
        cost=_zero_cost(),
        latency=CapabilityLatency(p50_ms=20.0, p95_ms=100.0),
        quality=CapabilityQuality(status="unknown"),
        constraints=CapabilityConstraints(
            notes=_localized("Agent 只能提议；用户确认后由平台执行", "Agent may propose only; the platform executes after user confirmation"),
        ),
        version="platform-v1",
        health="ready",
        fallback=[],
        license="internal",
    ))
    # 016：执行面能力（片段粗扫 / 高价值窗口细看）。它们是"编排能力"，
    # 不新增模型；帧级 fan-out 默认关闭，只能在有子问题/ROI/触发器时启用。
    descriptors.append(CapabilityDescriptor(
        capability_id="superpod.scan.segment",
        kind="cv",
        display_name=_localized("并行片段粗扫", "Parallel segment scan"),
        modalities=CapabilityModalities(input=["video"], output=["coverage", "candidates"]),
        tasks=["coarse_scan", "candidate_timeline"],
        deployment=["central"],
        resources={"gpu": False, "cpu_cores": 8},
        cost=_zero_cost(),
        latency=CapabilityLatency(p50_ms=600.0, p95_ms=2500.0),
        quality=CapabilityQuality(status="unknown"),
        constraints=CapabilityConstraints(
            notes=_localized(
                "并发受网关吞吐与租户配额约束；覆盖按真实读取帧计算，未覆盖区间不等于“没有事件”",
                "Concurrency is bounded by gateway throughput and tenant quota; coverage uses "
                "actually read frames, and unscanned intervals do not mean “nothing happened”",
            ),
        ),
        version="superpod.scan@1.0.0",
        health="ready",
        fallback=["detector.yolox.small"],
        license="internal",
    ))
    descriptors.append(CapabilityDescriptor(
        capability_id="superpod.focus.window",
        kind="cv",
        display_name=_localized("高价值窗口细看 + 帧级验证", "Window focus and frame verification"),
        modalities=CapabilityModalities(input=["video", "frames", "text"], output=["claims", "quotes"]),
        tasks=["window_review", "frame_verification", "evidence_merge"],
        deployment=["central"],
        resources={"gpu": False},
        cost=CapabilityCost(kind="token", unit="1k_tokens", estimate=0.0),
        latency=CapabilityLatency(p50_ms=2500.0, p95_ms=9000.0),
        quality=CapabilityQuality(status="unknown"),
        constraints=CapabilityConstraints(
            notes=_localized(
                "帧级 fan-out 默认关闭；必须有子问题、ROI 与 gap 触发器，且记录预算与消融",
                "Frame-level fan-out is off by default; a sub-question, ROI and gap trigger are "
                "required, and budget plus ablation must be recorded",
            ),
        ),
        version="superpod.focus@1.0.0",
        health="ready" if (model.configured and model.vision and model.vision_ok) else "unavailable",
        fallback=["superpod.scan.segment"],
        license="internal",
    ))
    # 032 勘查循环：能力对用户的价值不是"多一个工具"，而是"能自主决定看哪里，
    # 并且说清没看哪里"。所以 constraints 里写死亡线：它是观察级结论，不替代事件定性。
    investigation_on = bool(getattr(settings, "investigation_enabled", False))
    vision_on = bool(model.configured and model.vision and model.vision_ok)
    descriptors.append(CapabilityDescriptor(
        capability_id="agent.investigation.loop",
        kind="agent",
        display_name=_localized(
            "勘查循环（模型决定看哪里 / 未看必须披露）",
            "Investigation loop (model-chosen attention; unwatched ranges disclosed)",
        ),
        modalities=CapabilityModalities(
            input=["video", "frames", "text"], output=["claims", "evidence", "coverage"]),
        tasks=["investigate", "open_exploration", "followup_reuse", "self_correction"],
        deployment=["central", "edge"],
        resources={"gpu": False, "cpu_cores": 4, "memory_mb": 4096},
        cost=CapabilityCost(kind="token", unit="investigation", estimate=0.0),
        latency=CapabilityLatency(p50_ms=120000.0, p95_ms=300000.0),
        quality=CapabilityQuality(status="unknown"),
        constraints=CapabilityConstraints(
            notes=_localized(
                "观察级结论：不替代事件定性，也不等于召回率；未看与取证失败的区间必须随答案披露",
                "Observation-level: not an event determination and not a recall claim; "
                "unwatched and failed ranges must ship with the answer",
            )),
        version="investigation.loop@1",
        health=("ready" if investigation_on and vision_on
                else "degraded" if investigation_on else "unavailable"),
        fallback=["vision.vqa.assistant"] if vision_on else [],
        license="internal",
    ))
    return CapabilityRegistry(descriptors, model=model)


@dataclass
class CapabilityRegistry:
    descriptors: list[CapabilityDescriptor]
    model: ModelSnapshot = field(default_factory=ModelSnapshot)

    @staticmethod
    def _placement(deployment: str) -> str:
        """部署形态 → 能力放置（central/edge）；两者不是同义词。"""
        return {
            "cloud": "central",
            "on_prem": "central",
            "hybrid": "central",
            "edge": "edge",
            "air_gapped": "edge",
            "central": "central",
        }.get(str(deployment or "").lower(), str(deployment or ""))

    def list(self, *, kind: str = "", deployment: str = "") -> list[dict]:
        placement = self._placement(deployment)
        out = []
        for d in self.descriptors:
            if kind and d.kind != kind:
                continue
            if placement and placement not in d.deployment:
                continue
            out.append(d.model_dump(mode="json", exclude_none=True))
        return out

    def get(self, capability_id: str) -> CapabilityDescriptor | None:
        for d in self.descriptors:
            if d.capability_id == capability_id:
                return d
        return None

    def route(self, *, task: str, kind: str = "", modality: str = "",
              deployment: str = "central", policy: str = "balanced") -> dict:
        """按能力/成本/延迟/可用性选择；返回可落库的路由记录。"""
        placement = self._placement(deployment)
        candidates: list[dict] = []
        for d in self.descriptors:
            if kind and d.kind != kind:
                continue
            if task and task not in d.tasks:
                continue
            if modality and modality not in d.modalities.input:
                continue
            if placement and placement not in d.deployment:
                continue
            score = float(_health_rank(d.health) * 100)
            if d.quality.status == "measured" and d.quality.value is not None:
                score += float(d.quality.value) * 20.0
            if policy == "cost":
                score -= float(d.cost.estimate) * 100.0
            elif policy == "quality":
                score += 10.0 if d.quality.status == "measured" else 0.0
            score -= float(d.latency.p95_ms) / 1000.0
            reason = f"health={d.health}"
            if d.quality.status == "unknown":
                reason += "; quality=unknown"
            candidates.append({
                "capability_id": d.capability_id,
                "score": round(score, 3),
                "health": d.health,
                "reason": reason,
            })
        candidates.sort(key=lambda c: (-c["score"], c["capability_id"]))
        # 不可用能力可以出现在候选里（便于解释），但**不得被选中**。
        selectable = [c for c in candidates if c.get("health") != "unavailable"]
        selected = selectable[0]["capability_id"] if selectable else ""
        fallback_chain: list[str] = []
        if selected:
            descriptor = self.get(selected)
            fallback_chain = list(descriptor.fallback) if descriptor else []
        return {
            "routing_id": gen_id("rt_"),
            "request": {
                "task": task, "kind": kind, "modality": modality,
                "deployment": deployment, "policy": policy,
            },
            "candidates": candidates,
            "selected": selected,
            "fallback_chain": fallback_chain,
            "failure_reason": "" if selected else "capability_unavailable",
            "versions": {
                c["capability_id"]: (self.get(c["capability_id"]).version
                                     if self.get(c["capability_id"]) else "")
                for c in candidates
            },
            "created_at": now_iso(),
        }

    def capabilities_payload(self, *, deployment: str = "central") -> dict:
        """给 Agent/API 的“真实能力清单”；附未评测与部署限制说明。"""
        items = self.list(deployment=deployment)
        return {
            "capabilities": items,
            "deployment": deployment,
            "notes": {
                "zh": "quality=unknown 表示未在该部署上完成可复现评测；不得据此宣称准确率。",
                "en": "quality=unknown means no reproducible evaluation on this deployment; do not claim accuracy.",
            },
            "unavailable": [
                {"capability_id": c["capability_id"], "reason": "health=" + str(c["health"])}
                for c in items if c.get("health") == "unavailable"
            ],
        }


def record_routing(db: Database, decision: dict, *, tenant_id: str, user_id: str,
                   run_id: str = "", step_run_id: str = "") -> dict:
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO routing_decisions (routing_id, tenant_id, user_id, run_id, step_run_id,"
            " request_json, candidates_json, selected, fallback_json, failure_reason,"
            " versions_json, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (
                decision["routing_id"], tenant_id, user_id, run_id, step_run_id,
                json.dumps(decision.get("request") or {}, ensure_ascii=False),
                json.dumps(decision.get("candidates") or [], ensure_ascii=False),
                decision.get("selected", ""),
                json.dumps(decision.get("fallback_chain") or [], ensure_ascii=False),
                decision.get("failure_reason", ""),
                json.dumps(decision.get("versions") or {}, ensure_ascii=False),
                decision.get("created_at") or now_iso(),
            ),
        )
    return decision


def list_routing(db: Database, tenant_id: str, user_id: str, *, run_id: str = "",
                 limit: int = 100) -> list[dict]:
    clauses = ["tenant_id = ?", "user_id = ?"]
    params: list[Any] = [tenant_id, user_id]
    if run_id:
        clauses.append("run_id = ?")
        params.append(run_id)
    params.append(max(1, min(int(limit or 100), 500)))
    rows = db.query(
        f"SELECT * FROM routing_decisions WHERE {' AND '.join(clauses)}"
        " ORDER BY created_at DESC LIMIT ?",
        tuple(params),
    )
    out = []
    for row in rows:
        data = dict(row)
        out.append({
            "routing_id": data["routing_id"],
            "run_id": data.get("run_id", ""),
            "request": json.loads(data.get("request_json") or "{}"),
            "candidates": json.loads(data.get("candidates_json") or "[]"),
            "selected": data.get("selected", ""),
            "fallback_chain": json.loads(data.get("fallback_json") or "[]"),
            "failure_reason": data.get("failure_reason", ""),
            "versions": json.loads(data.get("versions_json") or "{}"),
            "created_at": data.get("created_at", ""),
        })
    return out

# boundary: bc_measured_needs_baseline | evidence | 声明为实测的能力必须同时带基准集、指标、数值、样本量与版本；否则一律标为未实测 | Capabilities declared as measured must carry benchmark, metric, value, sample size and version; otherwise they are marked unknown | validator:src/panoptes/capabilities/registry.py
# boundary: bc_occlusion_gap_zero | occlusion | 目标重叠或遮挡导致的零间隙不能判为接触；模型口供与测量冲突时必须并列展示 | Zero gap caused by overlap or occlusion is not contact; when model reading conflicts with measurement both must be shown side by side | constitution:I
