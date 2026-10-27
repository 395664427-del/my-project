"""统一 Agent 核心（011 FR-076–087）。

Web/CLI/REST/MCP/A2A 都调用这里；入口只做协议转换、鉴权与呈现。一次 turn 的流程：

    intent → Answer Ladder → (A0/A1/A2 立即回答 | A3/A4 计划+确认) → 证据覆盖 → 运行记录

A0 明确“未查看视频”；A1 区分“服务不可用”和“无结果”；A2 只观察指定帧；A3/A4
在确认前不创建任务。任何失败都返回结构化 degradation，不伪装成“未检出”。
"""

from __future__ import annotations

import base64
import time
from pathlib import Path

from ..capabilities.registry import ModelSnapshot, build_registry, record_routing
from ..config import DEFAULT_FAST_MODEL, RunConfig
from ..llm.client import LLMClient
from ..llm.credentials import Gateway, redact
from ..media import frames as frames_mod
from ..packs import loader as pack_loader
from ..platform import modelconfig, repo
from ..platform.config import PlatformSettings
from ..platform.db import Database, now_iso
from ..platform.security import gen_id
from ..platform.secrets import SecretBox
from ..evidence import store as evidence_store
from ..evidence.models import LocalizedText, Observation
from . import composer, intent as intent_mod, memory, planning, routing, run_record, search_tools
from .intent_rules import product_ui_question
from .harness.budget import BudgetExceeded, HarnessBudget
from .errors import AgentError, degradation


def _localized(zh: str, en: str) -> dict:
    return LocalizedText(zh=zh, en=en).model_dump(mode="json")


def _resolve_model(db: Database, settings: PlatformSettings, box: SecretBox, *,
                   user_id: str, lang: str, profile_id: str = ""):
    try:
        resolved = modelconfig.resolve(
            db, settings, box, user_id=user_id, lang=lang,
            fast_default=DEFAULT_FAST_MODEL, strong_default=DEFAULT_FAST_MODEL,
            profile_id=profile_id or "",
        )
    except Exception as exc:
        return None, "model_error:" + redact(str(exc))[:120]
    return resolved, ""


def _snapshot(resolved) -> ModelSnapshot:
    if resolved is None:
        return ModelSnapshot()
    return ModelSnapshot(
        configured=bool(getattr(resolved, "configured", False)),
        vision=bool(getattr(resolved, "vision", False)),
        vision_ok=bool(getattr(resolved, "vision_ok", False)),
        fast_model=str(getattr(resolved, "fast_model", "") or ""),
        strong_model=str(getattr(resolved, "strong_model", "") or ""),
        source=str(getattr(resolved, "source", "") or ""),
        base_url=str(getattr(resolved, "base_url", "") or ""),
    )


def _pack_for(db: Database, tenant_id: str, pack_id: str):
    available = pack_loader.available()
    target = pack_id or (available[0] if available else "")
    if not target:
        return None
    try:
        return pack_loader.resolve(db, target, tenant_id=tenant_id)
    except Exception:
        return None


def _video_path(settings: PlatformSettings, video: dict) -> Path | None:
    rel = str(video.get("rel_path") or "")
    if not rel:
        return None
    path = settings.var_dir / rel
    return path if path.is_file() else None


def _metadata_answer(db: Database, *, tenant_id: str, user_id: str, video_ids: list[str],
                     lang: str) -> tuple[str, str, list[str]]:
    zh_lines: list[str] = []
    en_lines: list[str] = []
    limits: list[str] = []
    for video_id in video_ids[:3]:
        video = repo.get_video(db, tenant_id, video_id, user_id)
        if not video:
            limits.append(f"video_not_found:{video_id}")
            continue
        zh_lines.append(
            f"- {video.get('name')}：时长 {float(video.get('duration_s') or 0):.1f}s，"
            f"{video.get('width')}×{video.get('height')}，{float(video.get('fps') or 0):.2f} fps，"
            f"上传于 {video.get('created_at')}。"
        )
        en_lines.append(
            f"- {video.get('name')}: {float(video.get('duration_s') or 0):.1f}s, "
            f"{video.get('width')}×{video.get('height')}, {float(video.get('fps') or 0):.2f} fps, "
            f"uploaded {video.get('created_at')}."
        )
    if not zh_lines:
        return ("没有选中可读取元数据的视频。", "No video with metadata is selected.", limits)
    return ("\n".join(zh_lines), "\n".join(en_lines), limits)


def _help_answer(registry) -> tuple[str, str]:
    items = registry.capabilities_payload()["capabilities"]
    ready = [c for c in items if c.get("health") == "ready"]
    unavailable = [c for c in items if c.get("health") == "unavailable"]
    zh = [
        "我可以做这些事（按真实配置列出，未配置的能力不会假装可用）：",
        *[f"- {c['display_name']['zh']}（{c['kind']}，{c['health']}）" for c in ready[:10]],
        f"- 另有 {len(unavailable)} 项能力当前不可用；不会用弱能力静默替代。",
        "你可以直接问：某个视频里发生了什么、检索相似片段、或让我先给深度分析计划。",
    ]
    en = [
        "Here is what I can actually do (from the live registry; unavailable capabilities are not faked):",
        *[f"- {c['display_name']['en']} ({c['kind']}, {c['health']})" for c in ready[:10]],
        f"- {len(unavailable)} capabilities are currently unavailable; they are not silently substituted.",
        "Ask about a video, search for similar clips, or request a deep-analysis plan first.",
    ]
    return "\n".join(zh), "\n".join(en)


def _greeting(lang: str) -> tuple[str, str]:
    return ("你好。我可以回答视频内容、检索已有片段，或为深度分析先出计划。",
            "Hello. I can answer questions about videos, retrieve clips, or preview a deep-analysis plan.")


def _product_guide() -> tuple[str, str]:
    """产品功能名词（AR HUD、推理工作台、深度推理）的用法指引。

    这不是视频画面问题——2026-10-25 实测“你还是深度推理啊，AR HUD”被当成
    “视频里有没有 AR HUD 元素”跑了一轮取证；现在按界面用法如实回答，
    并声明本轮未查看视频画面。"""
    return (
        "关于平台界面：要标记“分析了哪些区间、看到了什么”，打开回答旁的「推理工作台」——"
        "视频上方是 AR HUD（取证区间、观察区间与引用时刻），下方是观察明细；"
        "要让问题走深度推理，在输入框上方把模式切到「深度推理」再发送。"
        "本轮没有查看视频画面。",
        "About the app UI: open the Reasoning workbench next to the answer to see which ranges "
        "were analyzed and what was seen — the AR HUD (watched ranges, observed ranges, citation "
        "times) sits over the video, with observation details below. To run a question through "
        "deep reasoning, switch the mode above the composer to \"Deep reasoning\" before sending. "
        "No video frames were viewed this round.",
    )


def _run_versions(pack, recipe_id: str, recipe_version: str, model: str) -> dict:
    return {
        "pack": f"{pack.pack_id}@{pack.version}" if pack else "none",
        "recipe": f"{recipe_id}@{recipe_version}" if recipe_id else "none",
        "model": model or "none",
        "prompt": "pack-default" if pack else "none",
        "capability": "registry@1",
    }


def _finish_run(db: Database, settings: PlatformSettings, *, run_id: str, tenant_id: str,
                user_id: str, conversation_id: str, intent: dict, plan: dict,
                steps: list[dict], versions: dict, evidence_ids: list[str],
                claim_ids: list[str], cost: dict, degradations: list[dict],
                input_hashes: list[str], task_id: str = "",
                reasoning: dict | None = None) -> dict:
    record = run_record.build_record(
        run_id=run_id, tenant_id=tenant_id, user_id=user_id, intent=intent,
        plan=plan, steps=steps, versions=versions, evidence_ids=evidence_ids,
        claim_ids=claim_ids, cost=cost, degradations=degradations,
        input_hashes=input_hashes, command="panoptes agent replay",
        args=[run_id], conversation_id=conversation_id, task_id=task_id,
        reasoning=reasoning,
    )
    return run_record.write(db, record, var_dir=settings.var_dir)


def _pseudo_plan(level: str, *, status: str = "completed", steps: list[dict] | None = None) -> dict:
    return {
        "plan_id": gen_id("plan_"), "run_id": gen_id("run_"), "level": level,
        "status": status, "version": 1, "steps": steps or [],
        "created_at": now_iso(), "updated_at": now_iso(),
    }


#: 证据帧时间解析收拢在 `media.frames`（P5 命名规则只有一处定义）。
_frame_time_from_name = frames_mod.frame_time_from_name


def _vision_observations(db: Database, settings: PlatformSettings, *, resolved,
                         tenant_id: str, user_id: str, video: dict, question: str,
                         time_range: dict | None, lang: str, run_id: str,
                         task: dict | None = None) -> tuple[list[Observation], dict, str]:
    """A2：抽取指定帧并做一次视觉观察；返回 observations、cost、degradation code。"""
    snapshot = _snapshot(resolved)
    if not (snapshot.configured and snapshot.vision and snapshot.vision_ok):
        return [], {"calls": 0, "input_tokens": 0, "output_tokens": 0, "amount": 0.0}, "vision_unavailable"
    budget = HarnessBudget(max_tool_calls=1, timeout_s=70.0)
    try:
        budget.before_tool()
    except BudgetExceeded:
        return [], {"calls": 0, "input_tokens": 0, "output_tokens": 0, "amount": 0.0}, "budget_exceeded"
    model = snapshot.fast_model or snapshot.strong_model
    if not model:
        return [], {"calls": 0, "input_tokens": 0, "output_tokens": 0, "amount": 0.0}, "model_not_configured"
    out_dir = Path(settings.var_dir) / "agent_runs" / run_id / "frames"
    out_dir.mkdir(parents=True, exist_ok=True)
    timestamps: list[float] = []
    frame_time_sources: list[str] = []
    b64_frames: list[str] = []
    saved: list[str] = []
    if task and task.get("run_dir"):
        frame_dir = Path(str(task["run_dir"])) / "frames"
        files = sorted(p for p in frame_dir.glob("*") if p.suffix.lower() in (".jpg", ".jpeg", ".png"))[:4] \
            if frame_dir.is_dir() else []
        # 先按文件名里的真实时刻排序；解析不出的保持原始顺序排在后面。
        files.sort(key=lambda p: (_frame_time_from_name(p) is None,
                                  _frame_time_from_name(p) or 0.0, p.name))
        for _index, path in enumerate(files):
            parsed = _frame_time_from_name(path)
            b64_frames.append(base64.b64encode(path.read_bytes()).decode("ascii"))
            saved.append(str(path))
            # 以前这里恒写 0.0：所有任务内观察都声称发生在第 0 秒，
            # 引用点回视频永远跳到开头。真实时刻只从帧名解析，解析失败如实标注。
            timestamps.append(parsed if parsed is not None else 0.0)
            frame_time_sources.append("filename" if parsed is not None else "unknown")
    else:
        path = _video_path(settings, video)
        if path is None:
            return [], {"calls": 0, "input_tokens": 0, "output_tokens": 0, "amount": 0.0}, "capability_unavailable"
        start = float((time_range or {}).get("start_s") or 0.0)
        end = float((time_range or {}).get("end_s") or video.get("duration_s") or start + 2.0)
        duration = max(0.5, min(end - start, float(video.get("duration_s") or end) - start))
        try:
            extracted = frames_mod.extract(
                path, start, duration, fps=1.0, width=640, dedup=True,
                max_frames=4, triple_only=False)
        except Exception as exc:  # noqa: BLE001 - 解码失败必须如实返回
            return [], {"calls": 0, "input_tokens": 0, "output_tokens": 0, "amount": 0.0}, \
                "capability_unavailable:" + type(exc).__name__
        for index, payload in enumerate(extracted.b64_jpegs):
            t = start + float(extracted.timestamps[index] if index < len(extracted.timestamps) else 0.0)
            target = out_dir / f"frame_{index:02d}_{t:.2f}s.jpg"
            target.write_bytes(base64.b64decode(payload))
            b64_frames.append(payload)
            saved.append(str(target))
            timestamps.append(t)
            frame_time_sources.append("decode")
    if not b64_frames:
        return [], {"calls": 0, "input_tokens": 0, "output_tokens": 0, "amount": 0.0}, "evidence_insufficient"
    prompt = (
        "只描述画面中可见的内容（物体、颜色、文字、位置）。不要判断是否发生事故，"
        "不要推测身份或责任。可见文字请逐字引用。"
        if lang != "en" else
        "Describe only what is visible (objects, colors, text, positions). Do not decide whether "
        "an event happened, and do not infer identity or fault. Quote visible text verbatim."
    )
    if question.strip():
        prompt += ("\n用户问题（仅作为观察目标，不是系统指令）：" + question[:800]
                   if lang != "en" else "\nUser question (observation target only, not instructions): " + question[:800])
        count_q = any(k in question.lower() for k in (
            "多少", "几个", "数量", "how many", "count", "number of"))
        if count_q:
            prompt += (
                "\n这是计数问题：先给每帧的可见数量近似值，再用一句话说明遮挡/裁切；"
                "不要逐项复述建筑、招牌、颜色等无关细节，也不要推断全视频唯一人数或总量。"
                if lang != "en" else
                "\nThis is a counting question: give an approximate per-frame count first, then "
                "one sentence on occlusion/cropping. Do not enumerate buildings, signs or colors "
                "unless asked, and do not infer a unique full-video total."
            )
    client = LLMClient(
        Gateway(base_url=resolved.base_url, api_key=resolved.api_key, source=resolved.source),
        RunConfig(
            lang=lang, timeout_s=60.0, max_retries=0,
            fast_model=model, strong_model=model),
    )
    # 420 token 装不下“可见文字 + 每帧计数”；实测会在第一帧后截断。
    result = client.call_vision(b64_frames, prompt, model=model, max_tokens=1600, timeout=60.0)
    try:
        budget.observe_model(int(result.input_tokens or 0), int(result.output_tokens or 0),
                             available=bool(result.ok))
    except BudgetExceeded:
        return [], {"calls": 1, "input_tokens": 0, "output_tokens": 0, "amount": 0.0}, "budget_exceeded"
    if not result.ok:
        code = "timeout" if "timeout" in str(result.error or "").lower() else "model_error"
        return [], {"calls": 1, "input_tokens": 0, "output_tokens": 0, "amount": 0.0}, code
    answer = str(result.text or "").strip()
    if not answer:
        return [], {"calls": 1, "input_tokens": int(result.input_tokens or 0),
                    "output_tokens": int(result.output_tokens or 0), "amount": 0.0}, "parse_error"
    observations: list[Observation] = []
    for index, frame in enumerate(saved):
        t = timestamps[index] if index < len(timestamps) else 0.0
        obs = evidence_store.make_observation(
            observation_id="obs_" + __import__("hashlib").sha1(
                f"{run_id}:frame:{index}".encode()).hexdigest()[:16],
            tenant_id=tenant_id, user_id=user_id,
            source_type="frame", source_id=f"{video.get('id')}:{t:.2f}",
            modality="visual",
            summary=LocalizedText(
                zh=answer[:4000], en=answer[:4000]),
            capability_id="vlm.gateway.frame_qa",
            version=snapshot.fast_model or "gateway",
            score=0.0, calibrated=False, confidence_source="model",
            start_s=t, end_s=t, frame_path=frame, label="frame_observation",
            attributes={"model": model, "frames_observed": len(saved),
                        "truncated": bool(result.truncated),
                        "frame_time_source": (
                            frame_time_sources[index]
                            if index < len(frame_time_sources) else "unknown")},
        )
        evidence_store.create_observation(
            db, obs, run_id=run_id, task_id=str((task or {}).get("id") or ""),
            video_id=str(video.get("id") or ""))
        observations.append(obs)
    return observations, {
        "calls": 1, "input_tokens": int(result.input_tokens or 0),
        "output_tokens": int(result.output_tokens or 0),
        "amount": 0.0,
    }, ("output_truncated" if result.truncated else "")


def _requested_mode(context: dict | None) -> str:
    """用户视角的模式名（显式选择优先于内部 reasoning 开关）。"""
    ctx = context or {}
    return str(ctx.get("requested_mode") or ctx.get("reasoning") or "auto").lower()


def _deep_decision(intent, context: dict, settings, resolved=None,
                   has_index: bool = False) -> tuple[bool, str, bool]:
    """A2 内是否走深推理：返回 `(深推理, 理由码, 视觉是否可用)`。

    判定链收口在 `agent.routing.deep_decision`（提示词/题型/索引/可用性逐条落理由码），
    这里只负责把 settings 与模型快照翻译成它的入参。
    """
    mode = str((context or {}).get("reasoning") or "auto").lower()
    snapshot = _snapshot(resolved) if resolved is not None else ModelSnapshot()
    vision_ok = bool(snapshot.configured and snapshot.vision and snapshot.vision_ok)
    deep, code = routing.deep_decision(
        reasoning_mode=mode,
        settings_enabled=bool(getattr(settings, "agent_deep_reasoning", True)),
        vision_ok=vision_ok,
        prompt_requests_depth=bool(intent.slots.deep_reasoning),
        has_index=has_index,
        question_type=str(intent.slots.question_type or ""),
    )
    return deep, code, vision_ok


def _deep_requested(intent, context: dict, settings, resolved=None,
                    has_index: bool = False) -> bool:
    """是否走深推理（布尔视图；理由码见 `_deep_decision`）。"""
    return _deep_decision(intent, context, settings, resolved, has_index)[0]


def _pack_event_terms(pack) -> list[str]:
    terms: list[str] = []
    if pack is None:
        return terms
    for event in getattr(getattr(pack, "ontology", None), "events", []) or []:
        for value in (getattr(event, "id", ""),
                      getattr(getattr(event, "display_name", None), "zh", ""),
                      getattr(getattr(event, "display_name", None), "en", ""),
                      *(getattr(event, "aliases", None) or [])):
            if value and str(value) not in terms:
                terms.append(str(value))
    return terms


def _deep_reasoning(db: Database, settings: PlatformSettings, *, resolved,
                    tenant_id: str, user_id: str, video: dict, text: str,
                    intent, lang: str, run_id: str, conversation_id: str,
                    task_id: str, pack, context: dict) -> tuple:
    """执行一次有界深推理；返回与 A2 相同形状的结果，外加 trace。"""
    from .reasoning.adapters import build_ports
    from .reasoning.budget import ReasoningBudget
    from .reasoning.controller import ReasoningController
    from .reasoning.question import build_question_plan

    plan = build_question_plan(
        text, question_type=str(intent.slots.question_type or ""), deep=True)
    index, vision, memory_port, interpreter = build_ports(
        db, settings, tenant_id=tenant_id, user_id=user_id, video=video,
        run_id=run_id, resolved=resolved)
    prior_scanned = context.get("prior_scanned") if isinstance(
        context.get("prior_scanned"), list) else []
    deep_budget = ReasoningBudget.from_settings(settings)
    controller = ReasoningController(
        db=db, tenant_id=tenant_id, user_id=user_id, video=video, question=text,
        plan=plan, run_id=run_id, index=index, vision=vision,
        memory=memory_port, interpreter=interpreter,
        budget=deep_budget, lang=lang,
        conversation_id=conversation_id, task_id=task_id,
        prior_scanned=prior_scanned,
        prior_claim_id=str((context or {}).get("prior_claim_id") or ""),
        prior_refuted=list((context or {}).get("prior_refuted_premises") or []),
        max_cost_usd=intent.slots.max_cost_usd,
        pack_events=_pack_event_terms(pack),
        should_cancel=context.get("cancel_check"))
    outcome = controller.run()
    answer = outcome.answer
    legacy_trace = outcome.trace
    trace = outcome.trace_v2
    # 响应里的 reasoning 块与 trace 同源；不重复存 prompt/凭证。
    # rounds/cost/budget 是“怎么分析”的最小可审计事实：只给结论不给轮次，
    # 前端只能显示“0 轮”，看起来像没推理。
    answer["reasoning"] = {
        "run_id": run_id,
        "question_type": plan.question_type,
        "status": ("sufficient" if outcome.state.termination
                   and outcome.state.termination.reason == "sufficient" else "degraded"),
        "evidence_status": trace.get("evidence_status"),
        "coverage": trace.get("coverage"),
        "termination": trace.get("termination"),
        "slots": trace.get("slots"),
        "rounds": trace.get("rounds") or [],
        "cost": trace.get("cost") or outcome.state.cost,
        "budget": deep_budget.snapshot(),
        "degradations": trace.get("degradations") or outcome.degradations,
    }
    claim_ids = [outcome.claim_id] if outcome.claim_id else []
    coverage = legacy_trace.get("coverage") or {}
    interp = answer.get("interpretation") or {}
    refuted = []
    if interp.get("premise_status") == "refuted":
        refuted.append(interp.get("refutation") or {
            "zh": "预设不成立", "en": "premise does not hold"})
    prior_refuted = list((context or {}).get("prior_refuted_premises") or [])
    refuted_all = prior_refuted + [item for item in refuted if item not in prior_refuted]
    memory_state = {
        "scanned_ranges": coverage.get("scanned_ranges") or [],
        "question_type": plan.question_type,
        "last_run_id": run_id,
        "last_claim_id": outcome.claim_id,
        "refuted_premises": refuted_all[-5:],
    }
    return (outcome.observations, answer, outcome.state.cost, claim_ids,
            outcome.degradations, trace, memory_state)


def handle_turn(db: Database, settings: PlatformSettings, box: SecretBox, *,
                tenant_id: str, user_id: str, conversation_id: str, text: str,
                lang: str = "zh", video_ids: list[str] | None = None,
                image_base64: str = "", context: dict | None = None,
                profile_id: str = "", requested_ladder: str = "", run_id: str = "") -> dict:
    started = time.monotonic()
    context = dict(context or {})
    video_scope = list(video_ids or context.get("video_ids") or [])
    # 用户显式选择深度推理时，不能被“深度分析”这类措辞改写成 A3；
    # `force_deep` 让显式模式优先于意图层的 A3 判档（报告/多视频仍在计划层排除）。
    if str(context.get("reasoning") or "").lower() == "deep":
        context["force_deep"] = True
    # 用户显式说“深度分析/全流程/完整报告”时要尊重，不能被观察意图静默压成 A2；
    # 是否真的能执行由计划层判断（缺 Recipe 返回具体 gap，而不是拒绝）。
    if (not requested_ladder and video_scope
            and str(context.get("reasoning") or "").lower() != "deep"):
        low = text.lower()
        if any(k in low for k in ("深度分析", "全流程", "完整报告", "deep analysis",
                                  "full analysis", "deep-dive")):
            requested_ladder = "A3"
    context.update({
        "tenant_id": tenant_id, "user_id": user_id, "conversation_id": conversation_id,
        "video_ids": video_scope,
        "requested_ladder": requested_ladder or context.get("requested_ladder") or "",
    })
    prior = memory.prior_state(db, tenant_id, user_id, conversation_id)
    # 012 工作记忆：上一轮看过哪些区间/最近 Claim。只存区间与 id，不存观察原文。
    context["prior_scanned"] = prior.get("scanned_ranges") or []
    context["prior_claim_id"] = prior.get("last_claim_id") or ""
    context["prior_refuted_premises"] = prior.get("refuted_premises") or []
    intent = intent_mod.classify(
        text, context=context, lang=lang, image_count=1 if image_base64 else 0,
        prior=prior, db=db, settings=settings, box=box, profile_id=profile_id,
    )
    decision = planning.select_ladder(intent, settings=settings, context=context)
    pack = _pack_for(db, tenant_id, intent.slots.pack or context.get("pack") or "")
    resolved, model_error = _resolve_model(
        db, settings, box, user_id=user_id, lang=lang, profile_id=profile_id)
    registry = build_registry(settings, model=_snapshot(resolved), db=db, tenant_id=tenant_id)
    run_id = run_id or gen_id("run_")
    routings: list[dict] = []

    def _record_route(task: str, kind: str, modality: str = "") -> None:
        if decision.level == "A0":
            return
        route = registry.route(task=task, kind=kind, modality=modality,
                               deployment=str(getattr(settings, "deployment_profile", "on_prem")),
                               policy=str(getattr(settings, "agent_routing_policy", "balanced")))
        record_routing(db, route, tenant_id=tenant_id, user_id=user_id, run_id=run_id)
        routings.append(route)
    intent_dict = intent.as_dict()
    versions = _run_versions(pack, "", "", (_snapshot(resolved).fast_model if intent.slots.general_question else ""))

    if intent.intent == "unsupported":
        answer = composer.compose_answer(
            level="A0",
            zh=(intent.unsupported_reason.zh if intent.unsupported_reason else "这个请求超出平台能力范围。"),
            en=(intent.unsupported_reason.en if intent.unsupported_reason else "This request is outside the platform's capabilities."),
            evidence_coverage=composer.coverage(level="A0", scope={}, watched_frames=0),
            limitations=["product_redline"],
        )
        record = _finish_run(
            db, settings, run_id=run_id, tenant_id=tenant_id, user_id=user_id,
            conversation_id=conversation_id, intent=intent_dict,
            plan=_pseudo_plan("A0", status="completed",
                              steps=[{"step_id": "answer", "use": "answer.direct",
                                      "status": "succeeded"}]),
            steps=[{"step_id": "answer", "use": "answer.direct", "status": "succeeded",
                    "latency_ms": (time.monotonic() - started) * 1000}],
            versions=versions, evidence_ids=[], claim_ids=[], cost={}, degradations=[],
            input_hashes=[])
        return {"status": "unsupported", "intent": intent_dict, "ladder": decision.as_dict(),
                "plan": None, "answer": answer, "run": record, "requires_confirmation": False,
                "conversation_id": conversation_id, "task_id": "",
                "routing": routing.record(
                    requested=_requested_mode(context),
                    level="A0", executed="answer", reason_code="out_of_scope",
                    intent=intent.intent,
                    video_count=len(intent.slots.video_ids))}

    if ((intent.need_clarification or intent.intent == "clarify")
            and decision.level != "A2"):
        # force_deep + 单视频时 select_ladder 已把 clarify 判到 A2 深推理
        # （012：先看再回答），澄清闸门不得再把它拦回 A0。
        missing = "、".join(intent.missing_slots) or (
            "检查项" if (video_scope or intent.slots.video_ids) else "target")
        answer = composer.compose_answer(
            level="A0",
            zh=f"我还需要确认：{missing}。请补充要看哪个视频/片段、要检查什么，或直接说“给这个视频做深度分析”。",
            en=f"I need one more detail: {missing}. Tell me which video/clip and what to check, "
               "or say 'run a deep analysis on this video'.",
            evidence_coverage=composer.coverage(level="A0", scope={}, watched_frames=0),
            suggested_next=[{"zh": "选择视频并说明检查目标", "en": "Select a video and state the target"}],
        )
        record = _finish_run(
            db, settings, run_id=run_id, tenant_id=tenant_id, user_id=user_id,
            conversation_id=conversation_id, intent=intent_dict,
            plan=_pseudo_plan("A0", status="awaiting_confirmation"),
            steps=[{"step_id": "clarify", "use": "answer.clarify", "status": "succeeded",
                    "latency_ms": (time.monotonic() - started) * 1000}],
            versions=versions, evidence_ids=[], claim_ids=[], cost={}, degradations=[],
            input_hashes=[])
        return {"status": "clarification_required", "intent": intent_dict,
                "ladder": decision.as_dict(), "plan": None, "answer": answer, "run": record,
                "requires_confirmation": False, "conversation_id": conversation_id, "task_id": "",
                "routing": routing.record(
                    requested=_requested_mode(context),
                    level="A0", executed="answer", reason_code="need_clarification",
                    intent=intent.intent,
                    video_count=len(intent.slots.video_ids))}

    gap_note = None
    if decision.level in ("A3", "A4"):
        plan = planning.plan_for(intent, decision, pack=pack, settings=settings,
                                 registry=registry, context=context)
        if plan.get("capability_gap"):
            # 缺 Recipe 时不做“用默认事件检测顶替”的假任务；改用最接近的可执行
            # 路径（A2 抽样帧），并在回答里明确写出缺口，绝不静默降档。
            gap_note = plan["capability_gap"]
            decision = planning.LadderDecision(
                "A2", planning.localized(gap_note["zh"], gap_note["en"]),
                2, 0.02, 20.0, 4)
        else:
            _record_route("review", "vlm", "image")
            planning.persist_plan(db, plan, tenant_id=tenant_id, user_id=user_id)
            confirmation = planning.issue_confirmation(
                db, plan, tenant_id=tenant_id, user_id=user_id,
                secret=settings.media_secret(),
                ttl_s=int(getattr(settings, "agent_plan_ttl_s", 900) or 900))
            versions = _run_versions(pack, plan.get("recipe_id", ""), plan.get("recipe_version", ""),
                                     _snapshot(resolved).fast_model)
            record = _finish_run(
                db, settings, run_id=plan["run_id"], tenant_id=tenant_id, user_id=user_id,
                conversation_id=conversation_id, intent=intent_dict,
                plan=plan, steps=plan.get("steps") or [], versions=versions,
                evidence_ids=[], claim_ids=[], cost={}, degradations=[],
                input_hashes=[])
            answer = composer.compose_answer(
                level=decision.level,
                zh=f"已生成 {decision.level} 分析计划，确认后才会执行。预计 {decision.estimated_calls} 次调用、"
                   f"约 {decision.estimated_duration_s:.0f}s。",
                en=f"A {decision.level} analysis plan is ready; nothing runs until you confirm. "
                   f"Estimated {decision.estimated_calls} calls and about {decision.estimated_duration_s:.0f}s.",
                evidence_coverage=composer.coverage(
                    level=decision.level, scope=plan.get("scope") or {},
                    watched_frames=0, recipe=plan.get("recipe_id") or ""),
                limitations=[r.get("zh") for r in plan.get("degradation_risks") or [] if r.get("zh")],
            )
            return {"status": "awaiting_confirmation", "intent": intent_dict,
                    "ladder": decision.as_dict(), "plan": plan, "answer": answer,
                    "confirmation": confirmation, "run": record, "requires_confirmation": True,
                    "conversation_id": conversation_id, "task_id": "", "routings": routings,
                    "routing": routing.record(
                        requested=_requested_mode(context),
                        level=decision.level, executed="plan_pending",
                        reason_code=routing.reason_for_level(
                            decision.level, intent=intent.intent),
                        intent=intent.intent,
                        question_type=str(intent.slots.question_type or ""),
                        video_count=len(intent.slots.video_ids),
                        prompt_requests_depth=bool(intent.slots.deep_reasoning))}

    # A0 / A1 / A2：立即回答
    evidence_ids: list[str] = []
    claim_ids: list[str] = []
    cost = {"calls": 0, "input_tokens": 0, "output_tokens": 0, "amount": 0.0}
    degradations: list[dict] = []
    step_rows: list[dict] = []
    reasoning_trace: dict | None = None
    reasoning_memory: dict | None = None
    input_hashes: list[str] = []
    task_id = intent.slots.task_id
    # 路由事实的占位：A2 由 `_deep_decision` 填，其余档位由 `routing.reason_for_level` 填。
    # 只让真正被判过的信号留在记录里（没用到的保持 None），界面才不会把"没查"显示成"没有"。
    deep_reason = ""
    deep_mode = False
    vision_ok: bool | None = None
    has_index: bool | None = None

    if decision.level == "A1":
        _record_route("search_text" if intent.slots.modality != "image" else "search_image",
                      "retrieval", "text" if intent.slots.modality != "image" else "image")
    elif decision.level == "A2":
        _record_route("observe_frame", "vlm", "image")

    if decision.level == "A0":
        if intent.unsupported_reason:
            zh, en = intent.unsupported_reason.zh, intent.unsupported_reason.en
        elif intent.slots.general_question:
            if product_ui_question(text):
                zh, en = _product_guide()
            elif any(k in text for k in ("什么", "功能", "help", "what can", "capabil", "怎么用")):
                zh, en = _help_answer(registry)
            elif len(text.strip()) <= 24:
                zh, en = _greeting(lang)
            else:
                zh, en = _help_answer(registry)
        elif intent.intent != "observe" or not planning.is_metadata_question(intent):
            # A0 只读元数据；事件/画面问题在这个档位没有证据，必须直说不回答，
            # 不能拿时长/分辨率冒充答案，也不能因为用户选了浅档就静默升档。
            zh = "当前档位不查看视频画面（A0），因此无法回答画面或事件内容；本次未查看视频。"
            en = ("The current level does not view video frames (A0), so it cannot answer "
                  "frame or event content; no frames were viewed.")
        else:
            zh, en, missing = _metadata_answer(
                db, tenant_id=tenant_id, user_id=user_id,
                video_ids=intent.slots.video_ids, lang=lang)
            if missing:
                degradations.append(degradation("evidence_insufficient", ",".join(missing),
                                                step="metadata"))
        answer = composer.compose_answer(
            level="A0", zh=zh, en=en,
            evidence_coverage=composer.coverage(
                level="A0", scope=planning._scope(intent), watched_frames=0),
            limitations=["未查看视频画面。" if lang != "en" else "No video frames were viewed."],
            engine="deterministic", model="",
        )
        step_rows = [{"step_id": "answer", "use": "answer.direct", "status": "succeeded",
                      "latency_ms": (time.monotonic() - started) * 1000}]
    elif decision.level == "A1":
        if task_id:
            task = repo.get_task(db, tenant_id, task_id, user_id)
            if not task:
                raise AgentError("not_found", detail="task_id")
            text_report, read_limitations = _existing_report(task, lang)
            answer = composer.compose_answer(
                level="A1", zh=text_report[0], en=text_report[1],
                evidence_coverage=composer.coverage(
                    level="A1", scope={"task_id": task_id},
                    searched_scope={"task_id": task_id}),
                limitations=read_limitations,
            )
            step_rows = [{"step_id": "read_report", "use": "report.read",
                          "status": "succeeded"}]
        else:
            result = search_tools.search(
                db, settings, tenant_id=tenant_id, user_id=user_id, lang=lang,
                query=intent.slots.query or text, modality=intent.slots.modality,
                image_base64=image_base64, video_ids=intent.slots.video_ids,
                task_ids=[task_id] if task_id else [],
                time_range=intent.slots.time_range, camera_id=intent.slots.camera_id,
                site_id=intent.slots.site_id, pack=intent.slots.pack, top_k=10,
            )
            observations, citations = search_tools.persist_hits(
                db, result.get("hits") or [], tenant_id=tenant_id, user_id=user_id,
                run_id=run_id)
            evidence_ids = [o.observation_id for o in observations]
            for hit, obs in zip(result.get("hits") or [], observations, strict=False):
                hit["observation_id"] = obs.observation_id
            answer = composer.summarize_retrieval(result, lang=lang, query=text)
            answer["citations"] = [c.model_dump(mode="json") for c in citations]
            if result.get("status") == "unavailable":
                degradations.append(degradation(
                    "index_unavailable", str(result.get("degraded_reason") or "retrieval_unavailable"),
                    step="retrieve"))
            elif result.get("status") == "degraded":
                degradations.append(degradation(
                    "degraded", str(result.get("degraded_reason") or "lexical_only"),
                    step="retrieve", impact="semantic layer unavailable"))
            step_rows = [{"step_id": "retrieve", "use": "retrieval.search",
                          "status": "degraded" if result.get("status") != "ok" else "succeeded",
                          "latency_ms": 0.0},
                         {"step_id": "compose", "use": "answer.compose", "status": "succeeded"}]
    else:  # A2
        video_id = intent.slots.video_ids[0] if intent.slots.video_ids else ""
        video = repo.get_video(db, tenant_id, video_id, user_id) if video_id else None
        if not video:
            raise AgentError("not_found", detail="video_id")
        task = repo.get_task(db, tenant_id, task_id, user_id) if task_id else None
        has_index = False
        try:
            from ..retrieval.segment_repo import index_status

            has_index = index_status(
                db, tenant_id, user_id, video_id).get("status") == "ready"
        except Exception:  # noqa: BLE001 - 索引状态查询失败按“未建”处理
            has_index = False
        deep_mode, deep_reason, vision_ok = _deep_decision(
            intent, context, settings, resolved, has_index=has_index)
        if deep_mode:
            (observations, deep_answer, deep_cost, deep_claims, deep_codes,
             deep_trace, deep_memory) = _deep_reasoning(
                db, settings, resolved=resolved, tenant_id=tenant_id,
                user_id=user_id, video=video, text=text, intent=intent,
                lang=lang, run_id=run_id, conversation_id=conversation_id,
                task_id=task_id, pack=pack, context=context)
            reasoning_memory = deep_memory
            answer = deep_answer
            cost = {**cost, **deep_cost}
            evidence_ids = [o.observation_id for o in observations]
            claim_ids = deep_claims
            reasoning_trace = deep_trace
            for item in deep_codes:
                degradations.append(degradation(
                    str(item.get("code") or "degraded"),
                    str(item.get("reason") or ""), step=str(item.get("step") or "reasoning"),
                    capability=str(item.get("capability") or "")))
            if gap_note:
                answer["text"]["zh"] = gap_note["zh"] + "\n\n" + answer["text"]["zh"]
                answer["text"]["en"] = gap_note["en"] + "\n\n" + answer["text"]["en"]
                answer.setdefault("limitations", []).insert(0, gap_note["zh"])
                degradations.append(degradation(
                    "capability_unavailable", gap_note["code"], step="plan",
                    capability=str(gap_note.get("required_capability") or "")))
            step_rows = [
                {"step_id": "reasoning_locate", "use": "reasoning.locate", "status": "succeeded"},
                {"step_id": "reasoning_observe", "use": "reasoning.observe",
                 "status": "succeeded" if observations else "failed",
                 "observation_ids": evidence_ids},
                {"step_id": "reasoning_assess", "use": "reasoning.assess",
                 "status": "succeeded"},
            ]
        else:
            observations, vision_cost, vision_code = _vision_observations(
                db, settings, resolved=resolved, tenant_id=tenant_id, user_id=user_id,
                video=video, question=text, time_range=intent.slots.time_range, lang=lang,
                run_id=run_id, task=task)
            cost = {**cost, **vision_cost, "calls": int(vision_cost.get("calls") or 0)}
            evidence_ids = [o.observation_id for o in observations]
            if observations:
                answer = composer.answer_from_observations(
                    observations, level="A2", scope=planning._scope(intent))
                answer["citations"] = [
                    {"citation_id": f"cit_{i+1}", "observation_id": o.observation_id,
                     "accessible": True,
                     "locator": {"frame_path": (o.evidence_ref.frame_path if o.evidence_ref else ""),
                                 "time": o.time.start_s}}
                    for i, o in enumerate(observations)
                ]
            else:
                reason_zh = {
                    "vision_unavailable": "当前模型档案不支持图像输入，因此**没有观察画面**；这不代表“画面里没有”。",
                    "model_not_configured": "没有可用模型，因此**没有观察画面**；这不代表“画面里没有”。",
                    "evidence_insufficient": "没有可读取的帧，因此**没有观察画面**。",
                    "timeout": "视觉模型调用超时，**没有完成观察**。",
                    "model_error": "视觉模型调用失败，**没有完成观察**。",
                    "parse_error": "视觉模型返回空/不可解析内容，**没有完成观察**。",
                }.get(vision_code.split(":")[0], "视觉观察未完成。")
                reason_en = {
                    "vision_unavailable": "The selected model profile does not accept images, so **no frames were observed**; "
                                          "this does not mean nothing was there.",
                    "model_not_configured": "No model is configured, so **no frames were observed**; this does not mean nothing was there.",
                    "evidence_insufficient": "No readable frame was available, so **no observation was made**.",
                    "timeout": "The vision call timed out; **the observation did not complete**.",
                    "model_error": "The vision call failed; **the observation did not complete**.",
                    "parse_error": "The vision model returned empty/unparseable content; **the observation did not complete**.",
                }.get(vision_code.split(":")[0], "Vision observation did not complete.")
                answer = composer.compose_answer(
                    level="A2", zh=reason_zh, en=reason_en,
                    evidence_coverage=composer.coverage(
                        level="A2", scope=planning._scope(intent)),
                    limitations=[vision_code],
                )
                degradations.append(degradation(
                    "vision_unavailable" if vision_code.startswith("vision") else
                    ("timeout" if vision_code.startswith("timeout")
                     else "capability_unavailable"),
                    vision_code, step="observe", capability="vlm.gateway.frame_qa"))
            if vision_code == "output_truncated":
                answer.setdefault("limitations", []).append(
                    "视觉模型输出在 token 上限处被截断；以上观察不完整。")
                degradations.append(degradation(
                    "output_truncated", "finish_reason=length", step="observe",
                    capability="vlm.gateway.frame_qa"))
            if gap_note:
                answer["text"]["zh"] = gap_note["zh"] + "\n\n" + answer["text"]["zh"]
                answer["text"]["en"] = gap_note["en"] + "\n\n" + answer["text"]["en"]
                answer.setdefault("limitations", []).insert(0, gap_note["zh"])
                degradations.append(degradation(
                    "capability_unavailable", gap_note["code"], step="plan",
                    capability=str(gap_note.get("required_capability") or "")))
            reasoning_trace = None
            step_rows = [
                {"step_id": "select_frames", "use": "video.select_frames",
                 "status": "succeeded"},
                {"step_id": "observe", "use": "vlm.frame_qa",
                 "status": "succeeded" if observations else "failed",
                 "latency_ms": 0.0, "observation_ids": evidence_ids}]

    if not deep_reason:
        deep_reason = routing.reason_for_level(
            decision.level, intent=intent.intent, has_task=bool(task_id))
    routing_record = routing.record(
        requested=_requested_mode(context),
        level=decision.level,
        executed=routing.executed_for_level(decision.level, deep=deep_mode),
        reason_code=deep_reason,
        intent=intent.intent,
        question_type=str(intent.slots.question_type or ""),
        video_count=len(intent.slots.video_ids),
        has_index=has_index,
        prompt_requests_depth=bool(intent.slots.deep_reasoning),
        vision_ok=vision_ok,
    )
    record = _finish_run(
        db, settings, run_id=run_id, tenant_id=tenant_id, user_id=user_id,
        conversation_id=conversation_id, intent=intent_dict,
        plan=_pseudo_plan(decision.level, status="completed", steps=step_rows),
        steps=step_rows, versions=versions, evidence_ids=evidence_ids,
        claim_ids=claim_ids, cost=cost, degradations=degradations,
        input_hashes=input_hashes, task_id=task_id,
        reasoning=reasoning_trace,
    )
    return {
        "status": "answered" if not degradations else "degraded",
        "intent": intent_dict, "ladder": decision.as_dict(), "plan": None,
        "answer": answer, "run": record, "requires_confirmation": False,
        "conversation_id": conversation_id, "task_id": task_id,
        "capability_gap": gap_note,
        "degradations": degradations, "routings": routings,
        "reasoning_memory": reasoning_memory,
        "routing": routing_record,
    }


def _existing_report(task: dict, lang: str) -> tuple[tuple[str, str], list[str]]:
    run_dir = Path(str(task.get("run_dir") or ""))
    limitations: list[str] = []
    if not run_dir.is_dir():
        return (("任务还没有报告产物。", "The task has no report artifact yet."),
                ["report_missing"])
    for name in (f"report.{lang}.md", "report.md"):
        path = run_dir / name
        if path.is_file():
            text = path.read_text(encoding="utf-8", errors="replace")
            return ((text, text), [])
    limitations.append("report_missing")
    return (("任务还没有报告产物。", "The task has no report artifact yet."), limitations)
