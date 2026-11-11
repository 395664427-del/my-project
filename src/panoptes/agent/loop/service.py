"""勘查服务（032 · US1 的共享入口）。

CLI 与 HTTP 走同一条路径：**只有一份编排逻辑**，否则"命令行能跑、接口跑不通"
这类分叉会在联调时才暴露。

本版策略是**脚本化**（catalog → skim → focus），不是模型驱动——Phase D 才接模型。
它证明的是：状态、账本、不变量、证据闸门、答案契约在真实素材上成立。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ...platform.db import Database
from ..roles import verifier
from ..tools import registry as tools_registry
from . import bootstrap as bootstrap_mod
from . import cost as cost_mod
from . import coverage as coverage_mod
from . import execute as execute_mod
from . import fingerprint as fingerprint_mod
from . import gaps as gaps_mod
from . import render as render_mod
from . import snapshot as snapshot_mod
from . import store as store_mod
from . import transitions as tr
from . import triplet
from . import verifier_judge
from .adapters import RealPorts
from .governor import parse_profiles
from .state import InvestigationState


class InvestigationCancelled(RuntimeError):
    """作业被取消：停在一致状态，不再启动新的副作用。"""


@dataclass
class RunResult:
    state: InvestigationState
    answer: dict[str, Any] = field(default_factory=dict)
    views: list[dict[str, Any]] = field(default_factory=list)
    plan: dict[str, Any] = field(default_factory=dict)
    corrections: list[dict[str, Any]] = field(default_factory=list)


def budget_dims(settings: Any, preset: str) -> dict[str, dict[str, float]]:
    """按预设从配置推导四维预算。全 0 表示不跟踪，这里总是给出有限值。"""
    profiles = parse_profiles(getattr(settings, "investigation_budget_tokens", ""))
    name = preset if preset in ("fast", "standard", "thorough") else "standard"
    tokens = 0.0 if preset == "unlimited" else float(profiles.get(name, 220_000))
    return {
        "tokens": {"total": tokens, "used": 0.0},
        "wall_s": {"total": float(getattr(settings, "investigation_budget_wall_s", 600.0)),
                   "used": 0.0},
        "cpu_s": {"total": float(getattr(settings, "investigation_budget_cpu_s", 300.0)),
                  "used": 0.0},
        "frames": {"total": float(getattr(settings, "investigation_budget_frames", 400)),
                   "used": 0.0},
    }


def _pointer(obs: dict[str, Any]) -> dict[str, Any]:
    span = obs.get("span") or {}
    src = obs.get("source") or {}
    frames = obs.get("frames") or {}
    return {"t_start": float(span.get("t_start") or 0.0),
            "t_end": float(span.get("t_end") or 0.0),
            "observation_id": str(obs.get("observation_id") or ""),
            "source": {"kind": str(src.get("kind") or "vision"),
                       "ref": str(src.get("ref") or "unknown")},
            "frame_range": {"start": int(frames.get("start") or 0),
                            "end": int(frames.get("end") or 0)}}


def _step(state: InvestigationState, action: dict[str, Any], ports: RealPorts,
          snaps: snapshot_mod.Snapshots, views: list[dict[str, Any]],
          *, projection_tokens: int) -> tuple[InvestigationState, str]:
    """执行一个动作并入账。返回 `(新状态, 失败原因)`。"""
    decision = tr.decide(state, action)
    state = decision.state
    if not decision.accepted:
        views.append(render_mod.render(state, max_tokens=projection_tokens))
        return state, ""
    executed = execute_mod.execute(decision.action, state, ports)
    state = execute_mod.merge_observation(state, executed, decision.action)
    if state.status == "created":
        # 零 token 首轮：无论工具是否成功，"扫过全片"这件事发生了；
        # 失败会在 coverage.failed 里如实体现，不会被这条留痕掩盖。
        state = state.start(first_op=str(decision.action.get("op") or "catalog"),
                            coverage_ratio=1.0)
    state, reason, issues = snapshot_mod.attempt(state, snaps)
    if reason:
        return state or state, f"{reason}:{issues[:1]}"
    views.append(render_mod.render(state, max_tokens=projection_tokens))
    return state, ""


def _client_for(resolved: Any, *, lang: str, timeout_s: float = 90.0) -> tuple[Any, str]:
    """一次构造 LLM 客户端 + 模型名；判读与调度共用，避免重复建连。"""
    model = str(getattr(resolved, "fast_model", "") or getattr(resolved, "strong_model", "") or "")
    if not model:
        return None, ""
    from ...llm.client import LLMClient, RunConfig
    from ...llm.credentials import Gateway

    client = LLMClient(
        Gateway(base_url=resolved.base_url, api_key=resolved.api_key,
                source=getattr(resolved, "source", "")),
        RunConfig(lang=lang, timeout_s=float(timeout_s), max_retries=0,
                  fast_model=model, strong_model=model))
    return client, model


def build_planner(resolved: Any, *, lang: str = "zh") -> Any:
    """模型驱动的调度器。没有可用模型时返回 None（调用方退回固定策略）。"""
    if resolved is None or not getattr(resolved, "configured", False):
        return None
    client, model = _client_for(resolved, lang=lang, timeout_s=45.0)
    if client is None:
        return None
    from .planner import Planner

    return Planner(client, model, lang=lang)


def build_describer(resolved: Any, *, lang: str = "zh", timeout_s: float = 90.0,
                    max_tokens: int = 600) -> Any:
    """从已解析的模型档案造一个判读器。没有视觉能力就返回 None（且不假装）。"""
    if resolved is None or not getattr(resolved, "configured", False):
        return None
    if not (getattr(resolved, "vision", False) and getattr(resolved, "vision_ok", False)):
        return None
    model = str(getattr(resolved, "fast_model", "") or getattr(resolved, "strong_model", "") or "")
    if not model:
        return None
    from ...llm.client import LLMClient, RunConfig
    from ...llm.credentials import Gateway
    from .think import VisionDescriber

    client = LLMClient(
        Gateway(base_url=resolved.base_url, api_key=resolved.api_key,
                source=getattr(resolved, "source", "")),
        RunConfig(lang=lang, timeout_s=float(timeout_s), max_retries=0,
                  fast_model=model, strong_model=model))
    return VisionDescriber(client, model, lang=lang, timeout_s=timeout_s,
                           max_tokens=max_tokens)


def _index_port(db: Any, settings: Any, *, tenant_id: str, user_id: str,
                has_index: bool) -> Any:
    """按真实索引状态注入检索端口（P0-2）。

    没有索引时返回 ``None``，让 ``skim`` 明确说"未建索引"，而不是拿空候选
    冒充"没有相关片段"（宪法 V）。适配器自身失败也只降级、不中断勘查。
    """
    if db is None or not has_index:
        return None
    try:
        from ..reasoning.adapters import SegmentIndexAdapter

        return SegmentIndexAdapter(
            db, tenant_id=tenant_id, user_id=user_id, settings=settings)
    except Exception:  # noqa: BLE001 - 索引端口不可用不应让勘查起不来
        return None


def _drain_usage(state: InvestigationState, planner: Any) -> InvestigationState:
    """把 planner 记录的每次调用并入成本账本（P0-6）。"""
    usage = getattr(planner, "usage", None)
    if not usage:
        return state
    entries = list(usage)
    usage.clear()
    for entry in entries:
        entry["run_id"] = str(state.raw.get("investigation_id") or "")
        entry["step_seq"] = len(state.steps) + 1
        state = state.record_cost(entry)
    return state


def _record_synthesis(state: InvestigationState, synthesis: Any) -> InvestigationState:
    if synthesis is None or not hasattr(synthesis, "ok"):
        return state
    entry = cost_mod.entry_from_llm(
        role="synthesis", result=synthesis,
        model=str(getattr(synthesis, "model", "") or ""),
        prompt_version="synthesize@1",
        run_id=str(state.raw.get("investigation_id") or ""),
        step_seq=len(state.steps) + 1)
    return state.record_cost(entry)


def _catalog_fallback_plan(plan: dict[str, Any]) -> dict[str, Any]:
    """建档未接入时的降级计划（T016）：带结构化缺口，不只写一句 reason。"""
    return {
        **plan,
        "mode": "direct",
        "reason_code": "catalog_build_out_of_scope",
        "reason_zh": plan["reason_zh"] + "；建档尚未接入，本次退化为直接勘查",
        "reason_en": plan["reason_en"] + "; catalog build is not wired yet, "
                                        "falling back to a direct pass",
        "capability_gap": gaps_mod.catalog_build_out_of_scope().to_dict(),
    }


def run_once(*, db: Database | None, settings: Any, tenant_id: str, user_id: str,
             video: dict[str, Any], question: str, preset: str = "standard",
             lang: str = "zh", max_steps: int = 0,
             catalog_override: str = "", resolved: Any = None,
             investigation_id: str = "", initial_state: Any = None,
             conversation_id: str = "",
             should_cancel: Any = None, on_state: Any = None) -> RunResult:
    """跑一次勘查（脚本策略）。调用方负责鉴权与视频归属校验。"""
    video_id = str(video.get("id") or "")
    path = None
    rel = str(video.get("rel_path") or "")
    if rel:
        candidate = Path(str(getattr(settings, "var_dir", ""))) / rel
        path = candidate if candidate.is_file() else None
    if path is None:
        raise ValueError("media_missing")

    duration = float(video.get("duration_s") or 0.0)
    fps = float(video.get("fps") or 0.0) or 25.0
    if duration <= 0:
        raise ValueError("duration_unknown")

    has_index = False
    if db is not None:
        try:
            from ...retrieval import segment_repo

            status = segment_repo.index_status(db, tenant_id, user_id, video_id)
            has_index = str((status or {}).get("status") or "") in ("ready", "stale")
        except Exception:  # noqa: BLE001 - 索引状态读不到就当没有
            has_index = False

    plan = bootstrap_mod.plan(
        duration, has_index=has_index,
        threshold_s=float(getattr(settings, "investigation_index_threshold_s", 300.0)),
        override=catalog_override)
    if plan["mode"] == "build_index_first":
        # 建档不在本规格范围内（033）；这里如实说明并按"直接勘查"继续，
        # 绝不假装已经建好目录。
        plan = _catalog_fallback_plan(plan)

    dims = budget_dims(settings, preset)
    model_name = str(getattr(resolved, "fast_model", "") or "")
    fingerprint = fingerprint_mod.build(video=video, has_index=has_index, model=model_name)
    if initial_state is not None:
        state = initial_state
        if not isinstance(state, InvestigationState) and isinstance(state, dict):
            state = InvestigationState.from_dict(state)
        # 继承来的状态保留上一轮指纹（FR-054）：这里**不补写**，否则"旧账本
        # 缺指纹、无法校验"会被悄悄洗成"指纹匹配"。
        scope = dict(state.raw.get("scope") or {})
        if conversation_id and str(scope.get("conversation_id") or "") != conversation_id:
            state = state.evolve(scope={**scope, "conversation_id": conversation_id})
    else:
        state = InvestigationState.new(
            question=question, lang=lang, video_id=video_id, duration_s=duration,
            fps_measured=fps, preset=preset if preset in
            ("fast", "standard", "thorough", "unlimited") else "standard", budget_dims=dims,
            threshold=float(getattr(settings, "investigation_budget_warn_ratio", 0.8)))
        if investigation_id:
            state = state.evolve(investigation_id=str(investigation_id))
        if conversation_id:
            state = state.evolve(
                scope={**dict(state.raw.get("scope") or {}),
                       "conversation_id": conversation_id})
        state = state.evolve(fingerprint=fingerprint)
    snaps = snapshot_mod.Snapshots()
    snaps.push(state)
    describer = build_describer(resolved, lang=lang)
    index = _index_port(db, settings, tenant_id=tenant_id, user_id=user_id,
                        has_index=has_index)
    ports = RealPorts(path=path, db=db, tenant_id=tenant_id, user_id=user_id,
                      video_id=video_id, index=index, lang=lang,
                      describer=describer, question=question, settings=settings)
    projection_tokens = int(getattr(settings, "investigation_projection_max_tokens", 6000))
    views = [render_mod.render(state, max_tokens=projection_tokens)]

    import math

    whole = {"t_start": 0.0, "t_end": math.floor(float(duration) * 1000.0) / 1000.0}
    planner = build_planner(resolved, lang=lang)
    plan = {**plan, "planner": "model" if planner is not None else "heuristic"}

    state, failure = _drive(state, ports, planner, question=question, lang=lang,
                            projected=projection_tokens, views=views, max_steps=max_steps,
                            whole=whole, snaps=snaps, should_cancel=should_cancel,
                            on_state=on_state)
    if failure:
        raise RuntimeError(f"invariant_or_rollback_failed:{failure}")
    plan = {**plan, "index_port": "ready" if index is not None else "missing"}
    synthesis = _synthesize(resolved, state, question=question, lang=lang)
    state = _record_synthesis(state, synthesis)
    judge = verifier_judge.build_judge(resolved, lang=lang)
    cost_entries: list[dict[str, Any]] = []
    result = RunResult(state=state, views=views, plan=plan)
    result.answer = _finish(state, lang=lang, plan=plan, synthesis=synthesis,
                            judge=judge, cost_sink=cost_entries)
    # 复核成本也入账（FR-096/SC-012）：预算不足时仍保留记录，但不让"扣预算失败"
    # 把已经算出来的答案吞掉（记账与产出分离）。
    for entry in cost_entries:
        try:
            state = state.record_cost(entry)
        except Exception:  # noqa: BLE001 - 扣预算失败不掩盖成本事实
            state = state.record_cost(entry, charge=False)
    try:
        state = state.transition("answered")
    except ValueError:
        pass
    result.state = state
    if db is not None:
        try:
            store_mod.save(db, state, tenant_id=tenant_id, user_id=user_id,
                           conversation_id=conversation_id)
        except Exception:  # noqa: BLE001 - 落库失败不该吞掉已经算出来的答案
            pass
    return result


#: 没有模型时的固定策略：先零 token 目录，再对开头做一次真实取样。
def _heuristic_action(state: InvestigationState, whole: dict[str, float],
                      duration: float) -> dict[str, Any] | None:
    import math

    if not state.free_signal_passed:
        return {"op": "catalog", "args": {"span": whole},
                "why": {"text": "先建立/读取全片目录", "lang": "zh"},
                "expect": {"text": "得到镜头清单", "lang": "zh"}, "purpose": "explore"}
    if not any(o.get("op") == "focus" for o in state.observations):
        end = math.floor(min(8.0, float(duration)) * 1000.0) / 1000.0
        return {"op": "focus", "args": {"span": {"t_start": 0.0, "t_end": end},
                                        "frames": 8},
                "why": {"text": "对开头做一次真实取样", "lang": "zh"},
                "expect": {"text": "拿到像素与时间戳", "lang": "zh"}, "purpose": "explore"}
    return None


def _drive(state: InvestigationState, ports: Any, planner: Any, *, question: str,
           lang: str, projected: int, views: list[dict[str, Any]], max_steps: int,
           whole: dict[str, float], snaps: Any,
           should_cancel: Any = None,
           on_state: Any = None) -> tuple[InvestigationState, str]:
    """主循环：模型选动作 → 五道闸门 → 执行 → 并入 → 校验。

    `max_steps` 是**成本护栏**，不是"看不出就不看"的借口：撞到上限时答案会明确
    写"因步数上限收尾"。
    """
    budget_steps = max_steps or 8
    rejections = 0
    planned = False
    for _ in range(budget_steps):
        if should_cancel is not None and should_cancel():
            raise InvestigationCancelled("cancelled_before_next_action")
        # 动态工作流的第一步：先把任务拆成可验证子目标（只拆一次；之后靠 revise 调整）
        if planner is not None and state.free_signal_passed and not planned:
            view0 = render_mod.render(state, max_tokens=projected, lang=lang)
            subs = planner.make_plan(question=question, view_text=view0["text"],
                                     duration_s=state.duration_s)
            state = _drain_usage(state, planner)
            if subs:
                state = state.evolve(open_questions=[
                    InvestigationState.sub_question(s["question_zh"], s["question_en"])
                    for s in subs])
            planned = True
        target = _open_goal(state)
        if planner is not None and state.free_signal_passed:
            view = render_mod.render(state, max_tokens=projected, lang=lang)
            action = planner.next_action(
                question=question, view_text=view["text"], state=state,
                focus_goal=str((target or {}).get("question_zh") or ""))
            state = _drain_usage(state, planner)
            if action is None:
                action = _heuristic_action(state, whole, state.duration_s)
                # P0-5：模型没给出动作是"可归因的降级"，不是"什么都没发生"。
                state = state.add_step(
                    phase="check", op="planner", decision="fallback",
                    why={"text": "模型 planner 未给出动作，退回脚本策略",
                         "lang": "en" if str(lang).startswith("en") else "zh"})
        else:
            action = _heuristic_action(state, whole, state.duration_s)
        if action is None:
            break
        if str(action.get("op")) == "answer":
            # 模型自己判定"够了"。这一步必须留痕，否则轨迹里看不出是谁收的尾
            # （会让人以为是步数上限停的）。
            state = state.add_step(
                phase="check", op="answer", decision="accepted",
                why=action.get("why") if isinstance(action.get("why"), dict) else None)
            break
        decision = tr.decide(state, action)
        state = decision.state
        if not decision.accepted:
            rejections += 1
            views.append(render_mod.render(state, max_tokens=projected))
            if rejections >= 3:
                break
            continue
        executed = execute_mod.execute(decision.action, state, ports)
        # P0-8：修订必须绑定**本次**动作的观察；失败/非解释性观察不得借用旧视觉内容。
        this_obs = executed.observation
        revise_observation = ""
        if not this_obs.get("degraded"):
            revise_observation = str(
                ((this_obs.get("payload") or {}).get("fields") or {}).get("summary_zh") or "")
        state = execute_mod.merge_observation(state, executed, decision.action)
        if state.status == "created":
            state = state.start(first_op=str(decision.action.get("op") or "catalog"),
                                coverage_ratio=1.0)
        state, reason, issues = snapshot_mod.attempt(state, snaps)
        if reason:
            return state, f"{reason}:{issues[:1]}"
        views.append(render_mod.render(state, max_tokens=projected))
        # 动态工作流的第二步：每看到一段就复核子目标，允许加/减/关
        if planner is not None and target is not None:
            state = _revise(state, planner, target, lang=lang,
                            observation=revise_observation)
            state = _drain_usage(state, planner)
        if on_state is not None:
            on_state(state)
        # 只有真的拆出了子目标时，'子目标全关'才算收尾理由；
        # 没拆出计划时不能因为 _open_goal 为空就停（会把循环退化成一步）。
        if _should_stop(state) or (planned and not _open_goal(state)):
            break
    if on_state is not None:
        on_state(state)
    return state, ""


def _open_goal(state: InvestigationState) -> dict[str, Any] | None:
    for q in state.raw.get("open_questions") or []:
        if str(q.get("status") or "open") == "open":
            return q
    return None


def _revise(state: InvestigationState, planner: Any, target: dict[str, Any],
            *, lang: str = "zh", observation: str = "") -> InvestigationState:
    """把"这个子目标完了没 / 要不要加一个"的结论写回状态。失败即跳过。

    ``observation`` 必须由调用方传入**刚执行动作**的观察摘要；空字符串表示
    本次动作没有产生可用观察（失败/非解释性），此时不得回退到历史观察（P0-8）。
    """
    goal = str(target.get("question_zh") or "")
    subs = [str(q.get("question_zh") or "") for q in (state.raw.get("open_questions") or [])]
    rev = planner.revise(current=goal, observation=observation, subgoals=subs)
    if not isinstance(rev, dict):
        return state
    goals = [dict(q) for q in (state.raw.get("open_questions") or [])]
    for item in goals:
        if item.get("sub_question_id") == target.get("sub_question_id"):
            item["status"] = str(rev.get("status") or "open")
    for idx in rev.get("drop") or []:
        pos = int(idx) - 1
        if 0 <= pos < len(goals):
            goals[pos]["status"] = "falsified"
    for extra in rev.get("add") or []:
        goals.append(InvestigationState.sub_question(
            str(extra.get("question_zh") or ""), str(extra.get("question_en") or "")))
    return state.evolve(open_questions=goals)


def _interpreted(state: InvestigationState) -> list[dict[str, Any]]:
    out = []
    for obs in state.observations:
        fields = ((obs.get("payload") or {}).get("fields") or {})
        if not obs.get("degraded") and fields.get("interpreted"):
            out.append(obs)
    return out


def _has_fine(state: InvestigationState) -> bool:
    """是否已经"凑近看过"（precision=fine）。

    只有粗看（scan）不算看过：全片扫一遍只建立印象，按文档的说法，
    "看见"和"看清"是两件事；没有细看就收尾，等于把粗看当结论。
    """
    for obs in state.observations:
        delta = obs.get("coverage_delta") or {}
        for item in delta.get("inspected") or []:
            if str(item.get("precision") or "") == "fine":
                return True
    return False


def _should_stop(state: InvestigationState) -> bool:
    """停止条件：**判据驱动**，不是步数刹车。

    1. 全片已覆盖 + 至少有一次细看 + 有判读结果 → 够了；
    2. 连续两步没有新增覆盖 → 边际收益归零，再看不划算；
    3. 已拿到 6 条判读 → 成本护栏（触顶会在局限里写明）。
    """

    seen = _interpreted(state)
    if seen and _has_fine(state):
        return True
    merges = [s for s in state.steps if s.get("phase") == "merge"]
    if len(merges) >= 3:
        a = float((merges[-3].get("coverage_after") or {}).get("accounted_s") or 0.0)
        b = float((merges[-1].get("coverage_after") or {}).get("accounted_s") or 0.0)
        if b - a <= 1e-6:
            return True
    return len(seen) >= 6


def _digest(state: InvestigationState, lang: str = "zh") -> str:
    """把已判读的观察压成一段给收尾用的事实清单（带时间点）。"""
    lines: list[str] = []
    for obs in _interpreted(state):
        span = obs.get("span") or {}
        fields = ((obs.get("payload") or {}).get("fields") or {})
        text = str(fields.get("summary_zh") or "").strip().replace("\n", " ")[:400]
        count = int((obs.get("frames") or {}).get("count") or 0)
        lines.append(f"- {float(span.get('t_start') or 0):.1f}-"
                     f"{float(span.get('t_end') or 0):.1f}s（{count} 帧）：{text}")
    return "\n".join(lines)


def _synthesize(resolved: Any, state: InvestigationState, *, question: str,
                lang: str = "zh") -> Any:
    """让模型把观察收敛成一条结论；没有模型或失败返回 None（退回拼接）。"""
    if resolved is None or not getattr(resolved, "configured", False):
        return None
    client, model = _client_for(resolved, lang=lang, timeout_s=60.0)
    if client is None:
        return None
    from .think import synthesize

    digest = _digest(state)
    if not digest:
        return None
    return synthesize(client, model, question=question, digest=digest, lang=lang)


#: 否定措辞（中英）。出现即按"最低证据等级"改写口径（FR-104）。
_NEGATIVE_MARKERS_ZH = ("没有", "未发现", "未出现", "未见", "不存在", "未观察到")
_NEGATIVE_MARKERS_EN = ("not found", "no evidence", "did not", "absent", "no anomaly",
                        "not seen", "none")

#: 分区 → 允许的否定措辞（FR-104 一一对应）。
_NEGATIVE_WORDING: dict[str, tuple[str, str]] = {
    "measured": ("测量未见（有有效性判据）", "no anomaly by measurement (validity checked)"),
    "inspected": ("视觉未见（逐帧细看）", "no anomaly in inspected frames"),
    "sampled": ("抽样未发现", "not found in sampled frames"),
    "indexed": ("索引未见", "not found in the index"),
    "failed": ("取证失败，不能下否定结论", "evidence failed; no negative claim allowed"),
    "unknown": ("该区间未查看，不能下否定结论", "span unwatched; no negative claim allowed"),
}


def _has_negative(text: Any) -> bool:
    low = str(text or "").lower()
    return any(marker in low for marker in _NEGATIVE_MARKERS_ZH + _NEGATIVE_MARKERS_EN)


def _overlaps(entry: dict[str, Any], t0: float, t1: float) -> bool:
    e0 = float(entry.get("t_start") or 0.0)
    e1 = float(entry.get("t_end") or 0.0)
    if e1 <= e0:
        return False
    if t1 <= t0:
        return e0 <= t0 <= e1
    return e0 < t1 and t0 < e1


def _span_lane(cov: dict[str, Any], t0: float, t1: float) -> str:
    """按优先级返回结论区间内的最高证据等级；没有覆盖条目即 `unknown`。"""
    for lane in ("measured", "inspected", "sampled", "indexed", "failed"):
        if any(_overlaps(entry, t0, t1) for entry in cov.get(lane) or []):
            return lane
    return "unknown"


def _negative_qualifier(cov: dict[str, Any], t0: float, t1: float) -> tuple[str, str]:
    lane = _span_lane(cov, t0, t1)
    return _NEGATIVE_WORDING.get(lane, _NEGATIVE_WORDING["unknown"])


def _apply_negative_guard(claims: list[dict[str, Any]],
                          cov: dict[str, Any]) -> tuple[list[str], list[str]]:
    """按最低证据等级改写否定措辞（FR-104/105）；返回要追加的局限说明。

    只处理"否定类"语句；覆盖已达到全片细看/测量时不动原文。改写是**追加口径**
    而不是删掉原句——原文与订正都可审计。
    """
    lim_zh: list[str] = []
    lim_en: list[str] = []
    if coverage_mod.is_negative_ready(cov):
        return lim_zh, lim_en
    for claim in claims:
        if not (_has_negative(claim.get("statement_zh"))
                or _has_negative(claim.get("statement_en"))):
            continue
        zh_word, en_word = _negative_qualifier(
            cov, float(claim.get("t_start") or 0.0),
            float(claim.get("t_end") or 0.0))
        claim["statement_zh"] = f"{claim.get('statement_zh', '')}（口径：{zh_word}）"
        claim["statement_en"] = f"{claim.get('statement_en', '')} (wording: {en_word})"
        lim_zh.append(f"否定措辞已按证据等级订正：{zh_word}")
        lim_en.append(f"negative wording corrected to evidence level: {en_word}")
    return lim_zh, lim_en


def _finish(state: InvestigationState, *, lang: str, plan: dict[str, Any],
            synthesis: Any = None,
            judge: Any = None,
            cost_sink: list[dict[str, Any]] | None = None,
            ) -> dict[str, Any]:
    """收尾：把"看到了什么 / 没看到什么"如实写成结论。

    两种情形必须区分：
    - **判读过**（`fields.interpreted=true`）：把模型原话作为结论陈述；
      有复核模型时送独立复核，没有时如实写"未复核"；
    - **只采样**：明说"未做语义解读"，不得暗示看过内容。
    """
    obs = state.observations
    claims: list[dict[str, Any]] = []
    interpreted = next((o for o in obs
                        if not o.get("degraded")
                        and bool(((o.get("payload") or {}).get("fields") or {}).get("interpreted"))),
                       None)
    sampled = next((o for o in obs if not o.get("degraded")), None)
    failed = next((o for o in obs if o.get("degraded")), None)
    limits_zh: list[str] = []
    limits_en: list[str] = []

    if synthesis is not None and getattr(synthesis, "ok", False) and interpreted is not None:
        seen = _interpreted(state)
        pts = [_pointer(o) for o in seen][:6]
        t0 = min(float((o.get("span") or {}).get("t_start") or 0) for o in seen)
        t1 = max(float((o.get("span") or {}).get("t_end") or 0) for o in seen)
        quotes = triplet.model_quotes_of_many(seen)
        if not quotes:
            # 没有逐观测原话时，综合段本身就是模型的话；如实标为"综合段"而非编造。
            quotes = [str(synthesis.text_zh or synthesis.text or "").strip()]
        measurement = triplet.measurement_for(seen, t0, t1) or triplet.not_applicable(
            "结论由模型综合观察得出；本条未绑定定量测量",
            "conclusion synthesised from observations; no quantitative measurement attached")
        claims.append(tr.build_claim(
            statement_zh=str(synthesis.text_zh or synthesis.text or ""),
            statement_en=str(synthesis.text_en or synthesis.text or ""),
            t_start=t0, t_end=t1, evidence=pts, kind="conclusion",
            status="unreviewed", confidence="medium",
            measurement=measurement, model_quotes=[q for q in quotes if q]))

    if not claims and interpreted is not None:
        fields = ((interpreted.get("payload") or {}).get("fields") or {})
        span = interpreted.get("span") or {}
        text_zh = str(fields.get("summary_zh") or "").strip()
        text_en = str(fields.get("summary_en") or "").strip()
        if not text_en:
            limits_zh.append("英文为原文照录（模型未给出英文段落）")
            limits_en.append("English is the original text; the model returned no English part")
            text_en = text_zh
        measurement = triplet.measurement_for([interpreted], float(span.get("t_start") or 0.0),
                                              float(span.get("t_end") or 0.0))
        if measurement is None:
            measurement = triplet.not_applicable(
                "本条为画面判读，未绑定定量测量",
                "this is a visual reading with no quantitative measurement attached")
        quotes = triplet.model_quotes_of(interpreted) or [text_zh or text_en]
        claims.append(tr.build_claim(
            statement_zh=text_zh or "模型未给出可用的画面描述。",
            statement_en=text_en or "The model returned no usable description.",
            t_start=float(span.get("t_start") or 0.0), t_end=float(span.get("t_end") or 0.0),
            evidence=[_pointer(interpreted)], kind="conclusion", status="unreviewed",
            confidence="low", measurement=measurement,
            model_quotes=[q for q in quotes if q]))
    elif not claims and sampled is not None:
        span = sampled.get("span") or {}
        count = int((sampled.get("frames") or {}).get("count") or 0)
        claims.append(tr.build_claim(
            statement_zh=(f"已对 {float(span.get('t_start') or 0):.1f}–"
                          f"{float(span.get('t_end') or 0):.1f}s 取样 {count} 帧；"
                          "本次未接入模型，未做语义解读，因此该段只能算“已看像素”。"),
            statement_en=(f"Sampled {count} frames over {float(span.get('t_start') or 0):.1f}-"
                          f"{float(span.get('t_end') or 0):.1f}s; no model was attached, so the "
                          "content was not judged: pixels seen, nothing interpreted."),
            t_start=float(span.get("t_start") or 0.0), t_end=float(span.get("t_end") or 0.0),
            evidence=[_pointer(sampled)], kind="unobserved_candidate", status="unreviewed",
            confidence="low", coverage=triplet.coverage_of(sampled)))

    if failed is not None:
        span = failed.get("span") or {}
        code = str((failed.get("degraded") or {}).get("reason_code") or "unavailable")
        claims.append(tr.build_claim(
            statement_zh=f"另有取证未能完成（{code}）；能力缺失不等于“没有异常”。",
            statement_en=f"Another evidence step failed ({code}); a missing capability is "
                         "not evidence of absence.",
            t_start=float(span.get("t_start") or 0.0), t_end=float(span.get("t_end") or 0.0),
            evidence=[_pointer(failed)], kind="unobserved_candidate", status="unreviewed",
            confidence="low"))
    if not claims:
        raise RuntimeError("no_observations")
    # T041/T042：覆盖声明必须进答案；否定结论按最低证据等级改写口径（FR-104/105）。
    cov = state.coverage
    limits_zh.append("覆盖：" + coverage_mod.describe(cov, "zh"))
    limits_en.append("coverage: " + coverage_mod.describe(cov, "en"))
    neg_zh, neg_en = _apply_negative_guard(claims, cov)
    limits_zh.extend(neg_zh)
    limits_en.extend(neg_en)
    if str(plan.get("planner") or "heuristic") == "model":
        limits_zh.append("本次由模型 planner 决策 + 真实取样；不是全片结论")
        limits_en.append("model-planned with real sampling; not a whole-video conclusion")
    else:
        limits_zh.append("本次为脚本策略 + 真实取样（模型 planner 未启用）；不是全片结论")
        limits_en.append("scripted policy with real sampling (model planner off); "
                         "not a whole-video conclusion")
    if any(str(step.get("decision") or "") == "fallback"
           and str(step.get("op") or "") == "planner" for step in state.steps):
        limits_zh.append("有步骤因模型未给出动作而退回脚本策略（已在轨迹留痕）")
        limits_en.append("some steps fell back to the scripted policy because the model "
                         "returned no action (traced)")
    if plan.get("mode") == "direct":
        limits_zh.append(plan.get("reason_zh") or "")
        limits_en.append(plan.get("reason_en") or "")
    # 独立复核（033 T117 / FR-062–065）：只复核将进正文的结论，≤5 条；
    # 不支持的不得进正文，超出上限的标"未复核-超出上限"且不进正文。
    if judge is not None:
        pool = [_pointer(o) for o in state.observations]
        review = verifier.review_claims(claims, pool, judge=judge,
                                        criteria=verifier.criteria_for_claim,
                                        max_claims=verifier.MAX_CLAIMS)
        claims, _ = verifier.apply_reviews(claims, review)
        summary_zh, summary_en = verifier.review_summary_lines(review)
        limits_zh.append(summary_zh)
        limits_en.append(summary_en)
        if cost_sink is not None:
            cost_sink.extend(verifier_judge.cost_entries(judge))
    else:
        limits_zh.append("未配置复核模型：本次结论未经独立复核，只能作为观察线索")
        limits_en.append("No reviewer model is configured: these conclusions were not "
                         "independently reviewed; treat them as observation leads")
    return tr.answer(state, claims=claims, decision="finish",
                     limitations_zh=[x for x in limits_zh if x],
                     limitations_en=[x for x in limits_en if x])


def estimate(*, settings: Any, video: dict[str, Any], preset: str = "standard") -> dict[str, Any]:
    """预估：给"选不限/调高预算"前的知情确认用（FR-045）。"""
    duration = float(video.get("duration_s") or 0.0)
    dims = budget_dims(settings, preset)
    per_minute_frames = 8.0
    est_frames = min(float(dims["frames"]["total"]), max(8.0, duration / 60.0 * per_minute_frames))
    return {
        "preset": preset if preset in ("fast", "standard", "thorough", "unlimited") else "standard",
        "duration_s": round(duration, 3),
        "estimate": {"frames": int(est_frames),
                     "tokens": int(est_frames * 42),
                     "calls": 3,
                     "wall_s": max(5.0, round(duration / 60.0 * 6.0, 1))},
        "budget": dims,
        "requires_acknowledgement": preset == "unlimited",
        "tools": tools_registry.describe("zh"),
    }


__all__ = ["RunResult", "budget_dims", "estimate", "run_once"]
