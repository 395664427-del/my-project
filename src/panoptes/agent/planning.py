"""Answer Ladder、计划预览与确认（011 FR-007–013/077/083/084）。

三条不可协商的边界：

1. **A2 不做事件定性**：观察档只回答“指定帧/片段里可见什么”，事件级问题必须升到
   A3/A4 并先运行 L0。
2. **确认前无副作用**：A3/A4 只生成计划与一次性令牌；确认后才允许提交任务。
3. **重规划必须留 diff**：范围/目标/成本变化会生成新版本并回到待确认状态。
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from ..capabilities.registry import CapabilityRegistry
from ..packs.schema import PackManifest
from ..platform.db import Database, now_iso
from ..platform.security import gen_id
from .confirmation import ConfirmationError, issue_plan_token, scope_hash, verify_plan_token
from .intent_models import IntentRecord, LocalizedText, localized

LEVELS = {"A0", "A1", "A2", "A3", "A4"}


class LadderError(ValueError):
    def __init__(self, code: str, detail: str = "") -> None:
        self.code = code
        self.detail = detail
        super().__init__(detail or code)


@dataclass
class LadderDecision:
    level: str
    reason: LocalizedText
    estimated_calls: int
    estimated_cost_usd: float
    estimated_duration_s: float
    watched_frames: int

    def as_dict(self) -> dict:
        return {
            "level": self.level,
            "reason": self.reason.model_dump(mode="json"),
            "estimated_calls": self.estimated_calls,
            "estimated_cost_usd": self.estimated_cost_usd,
            "estimated_duration_s": self.estimated_duration_s,
            "watched_frames": self.watched_frames,
        }


_METADATA_TERMS = (
    "时长", "多长", "分辨率", "摄像头", "地点", "帧率", "什么时候拍",
    "duration", "resolution", "camera", "location", "when was",
)

#: 明确要“产物/任务”而不是“回答问题”的措辞。显式深度推理不应把它们
#: 改写成 A2；这些请求仍走 A3/A4 的管线与确认。
_REPORT_TERMS = (
    "报告", "简报", "全流程", "完整报告", "提交分析", "发起分析", "导出",
    "report", "dossier", "export", "full analysis",
)


def _is_explicit_report(intent: IntentRecord) -> bool:
    text = str(intent.slots.query or "").lower()
    return any(term in text for term in _REPORT_TERMS)


def is_metadata_question(intent: IntentRecord) -> bool:
    """问题是否只涉及视频元数据（不需要看画面）。"""
    text = (" ".join(intent.slots.targets) + " " + intent.slots.query).lower()
    return any(term in text for term in _METADATA_TERMS)


def select_ladder(intent: IntentRecord, *, settings=None, context: dict | None = None) -> LadderDecision:
    """旧档位判定。**DEPRECATED（2026-11-11 T123 cutover）**：已无调用方。

    唯一入口是 `agent.loop.dispatch.dispatch()`；本函数与 `_METADATA_TERMS` /
    `_REPORT_TERMS` / 深推理词表一并留待 T125 删除。保留仅为让尚未迁移的注释与
    dispatch 的影子对比有参照——**新代码不得调用**。
    """
    context = dict(context or {})
    requested = str(intent.slots.requested_ladder or context.get("requested_ladder") or "").upper()
    if intent.intent == "unsupported":
        return LadderDecision(
            "A0", localized("直接说明能力边界", "State the capability boundary directly"),
            0, 0.0, 1.0, 0)
    # 012：用户在界面上显式选择“深度推理”时，单视频的观察/分析问题直接
    # 进入有界取证循环；**先于澄清**，因为“这个视频有什么风险/做深度分析”
    # 本来就说不清具体事件类型，12 控制器可以先看再回答，不能先逼用户补 target。
    # intent=clarify（如“分析安全风险”被意图层判为信息不足）同样先于澄清——
    # 视频已附、用户已显式选深推理，逼问 target 是把已满足的前提再问一遍。
    # 明确要报告/全流程/多视频的请求不在此列，仍走 A3/A4。
    if (bool(context.get("force_deep"))
            and len(intent.slots.video_ids) == 1
            and intent.intent in ("observe", "analyze", "clarify")
            and not intent.slots.general_question
            and not is_metadata_question(intent)
            and not _is_explicit_report(intent)):
        return LadderDecision(
            "A2", localized(
                "深度推理（用户显式选择）：分层时间索引 + 有界取证循环；"
                "仍不做事件定性",
                "Deep reasoning (explicitly selected): hierarchical temporal index plus "
                "a bounded evidence loop; still not an event determination"),
            12, 0.08, 180.0, 45)
    # 带视频 + 一句说得清的问题，不因为"没填 target 槽"就降成 A0。
    # 反例（2026-11-01 实测）：「这段视频里有什么异常？」已带视频，仍被判 need_clarification，
    # ladder 落 A0，回答变成"当前档位不查看视频画面"——用户会认为系统不会看视频。
    def _substantive(i: IntentRecord) -> bool:
        q = str(i.slots.query or "").strip()
        return (bool(i.slots.video_ids) and len(q) >= 8
                and not i.slots.general_question and not is_metadata_question(i))

    if (intent.intent == "clarify" or intent.need_clarification) and not _substantive(intent):
        return LadderDecision(
            "A0", localized("信息不足，先澄清", "Insufficient information; ask first"),
            0, 0.0, 1.0, 0)
    if intent.intent == "search":
        decision = LadderDecision(
            "A1", localized("检索已有视频与产物，不启动深析",
                            "Retrieve existing videos/artifacts without deep analysis"),
            1, 0.002, 6.0, 0)
    elif intent.intent == "observe":
        if intent.slots.general_question or intent.slots.scope == "none":
            decision = LadderDecision(
                "A0", localized("未查看视频，基于平台能力/元数据直接回答",
                                "Answer from platform capabilities/metadata without viewing video"),
                0, 0.0, 1.0, 0)
        elif is_metadata_question(intent):
            decision = LadderDecision(
                "A0", localized("只读取视频元数据，未查看画面",
                                "Read video metadata only; no frames viewed"),
                0, 0.0, 1.0, 0)
        elif intent.slots.deep_reasoning and len(intent.slots.video_ids) == 1:
            # 012：深推理仍走 A2（只看证据、不做事件定性），但预算与轮次不同。
            # 事件级问题不会被这里压档：`analyze` 分支仍在前面。
            decision = LadderDecision(
                "A2", localized(
                    "深推理：分层时间索引 + 有界取证循环；仍是观察档，不做事件定性",
                    "Deep reasoning: hierarchical temporal index plus a bounded evidence loop; "
                    "still an observation level, not an event determination"),
                12, 0.08, 180.0, 45)
        else:
            decision = LadderDecision(
                "A2", localized("只看指定帧/短片段，不做事件定性",
                                "Inspect specified frames/short clips only; no event determination"),
                2, 0.02, 20.0, 4)
    elif intent.intent == "compare":
        decision = LadderDecision(
            "A4", localized("多视频/多摄像头调查需要统一时间线",
                            "Multi-video/multi-camera investigation needs a unified timeline"),
            80, 3.0, 900.0, 0)
    elif intent.intent == "act":
        decision = LadderDecision(
            "A3", localized("写操作提案，需用户确认后执行",
                            "Propose a write action; execute only after confirmation"),
            1, 0.01, 5.0, 0)
    elif intent.intent == "report" and intent.slots.task_id:
        decision = LadderDecision(
            "A1", localized("读取已有报告与证据，不重新分析",
                            "Read the existing report/evidence without re-analysis"),
            1, 0.001, 4.0, 0)
    else:  # analyze / report without task
        decision = LadderDecision(
            "A3", localized("事件级判断需要 L0 + 测量 + 证据链",
                            "Event-level determination requires L0 + measurement + evidence chain"),
            40, 1.0, 600.0, 0)

    if requested and requested in LEVELS and requested != decision.level:
        # 用户显式选择的档位直接执行；不在意图层做“某类问题只能停在某档”的拒绝表。
        # 缺 Recipe/能力时由计划与执行层报具体缺口，而不是在这里静默改档。
        estimates = {
            "A0": (0, 0.0, 1.0, 0),
            "A1": (1, 0.002, 6.0, 0),
            "A2": (2, 0.02, 20.0, 4),
            "A3": (40, 1.0, 600.0, 0),
            "A4": (80, 3.0, 900.0, 0),
        }
        calls, cost, duration, frames = estimates[requested]
        return LadderDecision(
            requested,
            localized(f"用户选择 {requested} 档", f"User selected level {requested}"),
            calls, cost, duration, frames,
        )
    return decision


def _goal(intent: IntentRecord, decision: LadderDecision) -> LocalizedText:
    if intent.intent == "search":
        return localized("找到与问题相关的视频片段与产物", "Find relevant video clips and artifacts")
    if intent.intent == "observe":
        return localized("回答指定画面/元数据的问题", "Answer the question about specified frames/metadata")
    if intent.intent == "compare":
        return localized("建立多视频时间线并列出候选关联", "Build a multi-video timeline and candidate links")
    if intent.intent == "report":
        return localized("给出带引用的报告结论", "Provide report conclusions with citations")
    if intent.intent == "act":
        return localized("提出可确认的写操作", "Propose a confirmable write action")
    return localized("判断是否存在事件级风险并给出证据", "Determine event-level risk with evidence")


def _scope(intent: IntentRecord) -> dict:
    return {
        "video_ids": list(intent.slots.video_ids),
        "task_id": intent.slots.task_id,
        "scope": intent.slots.scope,
        "time_range": intent.slots.time_range,
        "camera_id": intent.slots.camera_id,
        "site_id": intent.slots.site_id,
        "targets": list(intent.slots.targets),
        "query": intent.slots.query,
    }


def _is_stats_query(intent: IntentRecord) -> bool:
    """统计类查询识别（spec 013）：数车/停车/台账，中英都认；命中即路由 flow_stats。

    宪法 IX：用户显式要统计时必须被路由到对应能力（flow_stats Recipe），
    而不是掉进"抽样几帧数一下"的泛化兜底。
    """
    text = intent.slots.query or ""
    low = text.lower()
    keywords_zh = ("多少辆", "多少车", "几辆车", "数一数", "数一下", "停车统计",
                   "车辆统计", "台账", "统计一下")
    keywords_en = ("how many", "count ", "count of", "stopped for", "stop ledger",
                   "vehicle statistics")
    hit = any(k in text for k in keywords_zh) or any(k in low for k in keywords_en)
    return hit or intent.slots.pack == "flow_stats"


def _is_zone_query(intent: IntentRecord) -> bool:
    """监测类查询识别（spec 014）：围栏/敏感区域/闯入，中英都认；命中即路由 zone_intrusion。

    宪法 IX：用户显式要求区域监测时必须被路由到对应能力（zone_intrusion Recipe），
    而不是掉进"抽样几帧看看"的泛化兜底。
    """
    text = intent.slots.query or ""
    low = text.lower()
    keywords_zh = ("闯入", "围栏", "敏感区域", "入侵", "禁区", "铁路沿线",
                   "越界", "翻越", "禁入")
    keywords_en = ("intrusion", "fence", "perimeter", "restricted area",
                   "trespass", "no-entry zone")
    hit = any(k in text for k in keywords_zh) or any(k in low for k in keywords_en)
    return hit or intent.slots.pack == "zone_intrusion"


def _recipe_for(intent: IntentRecord, decision: LadderDecision,
                pack_id: str = "") -> tuple[str, str, list[dict]]:
    """按 pack + 档位选 Recipe；核心不写死任何 pack_id。"""
    from .recipes import builtin

    if decision.level not in ("A3", "A4"):
        return "", "", _light_steps(decision.level)
    # 观察/检索没有“深析”Recipe；不能拿场景包的默认事件 Recipe 冒充。
    # 返回空 Recipe，由 plan_for 生成具体 capability gap，调用方再选择可执行替代路径。
    if intent.intent in ("observe", "search"):
        return "", "", []
    if not pack_id and _is_stats_query(intent):
        # 013：统计类查询路由 flow_stats（显式请求被执行，而不是 capability_gap）
        pack_id = "flow_stats"
    if not pack_id and _is_zone_query(intent):
        # 014：监测类查询路由 zone_intrusion（宪法 IX：显式请求被执行）
        pack_id = "zone_intrusion"
    candidates = builtin.recipes_for(pack_id) if pack_id else []
    recipe = None
    if decision.level == "A4":
        for candidate in candidates:
            if any(item.name == "video_ids" for item in candidate.inputs):
                recipe = candidate
                break
    else:
        for candidate in candidates:
            if any(item.name == "video_id" for item in candidate.inputs):
                recipe = candidate
                break
    if recipe is None:
        return "", "", _generic_steps(decision.level)
    steps = [
        {
            "id": step.id,
            "use": step.use,
            "needs": list(step.needs),
            "status": "pending",
            "checkpoint": step.checkpoint,
            "on_failure": (step.on_failure.action if step.on_failure else "stop"),
        }
        for step in recipe.steps
    ]
    return recipe.recipe_id, recipe.version, steps


def _generic_steps(level: str) -> list[dict]:
    if level == "A4":
        return [
            {"id": "align", "use": "timeline.align", "status": "pending"},
            {"id": "search", "use": "retrieval.search", "needs": ["align"], "status": "pending"},
            {"id": "link", "use": "investigation.link", "needs": ["search"], "status": "pending"},
            {"id": "dossier", "use": "dossier.compose", "needs": ["link"], "status": "pending"},
        ]
    return [
        {"id": "l0", "use": "signal.free.l0", "status": "pending"},
        {"id": "analyze", "use": "analysis.deep", "needs": ["l0"], "status": "pending"},
        {"id": "evidence", "use": "evidence.bind", "needs": ["analyze"], "status": "pending"},
        {"id": "report", "use": "report.compose", "needs": ["evidence"], "status": "pending"},
    ]


def _light_steps(level: str) -> list[dict]:
    if level == "A0":
        return [{"id": "answer", "use": "answer.direct", "needs": [], "status": "pending"}]
    if level == "A1":
        return [
            {"id": "retrieve", "use": "retrieval.search", "needs": [], "status": "pending"},
            {"id": "compose", "use": "answer.compose", "needs": ["retrieve"], "status": "pending"},
        ]
    return [
        {"id": "select_frames", "use": "video.select_frames", "needs": [], "status": "pending"},
        {"id": "observe", "use": "vlm.frame_qa", "needs": ["select_frames"], "status": "pending"},
        {"id": "compose", "use": "answer.compose", "needs": ["observe"], "status": "pending"},
    ]


def _degradation_risks(intent: IntentRecord, decision: LadderDecision,
                       registry: CapabilityRegistry | None) -> list[LocalizedText]:
    risks: list[LocalizedText] = []
    if decision.level in ("A2", "A3", "A4"):
        vision = registry.get("vlm.gateway.frame_qa") if registry else None
        if vision is None or vision.health != "ready":
            risks.append(localized(
                "视觉能力不可用：只能保留元数据/检索结果，画面观察将标为未完成。",
                "Vision is unavailable: only metadata/retrieval results remain; frame observation will be marked incomplete.",
            ))
    if decision.level in ("A3", "A4"):
        risks.append(localized(
            "模型/测量可能因预算、超时或解析失败而降级；降级会写入报告局限。",
            "Model/measurement may degrade due to budget, timeout or parse failure; degradations are reported as limitations.",
        ))
        risks.append(localized(
            "事件结论只到“疑似/已确认”的证据门槛，不做责任认定。",
            "Event conclusions stop at the suspected/confirmed evidence threshold; no fault determination.",
        ))
    if not intent.slots.video_ids and decision.level in ("A2", "A3"):
        risks.append(localized(
            "没有绑定视频：确认后仍需先选择视频，否则计划无法执行。",
            "No video is bound: a video must be selected after confirmation before execution.",
        ))
    return risks


def plan_for(intent: IntentRecord, decision: LadderDecision, *, pack: PackManifest | None = None,
             settings=None, registry: CapabilityRegistry | None = None,
             context: dict | None = None) -> dict:
    recipe_id, recipe_version, steps = _recipe_for(
        intent, decision, pack.pack_id if pack else intent.slots.pack)
    gap = None
    if decision.level in ("A3", "A4") and not recipe_id:
        gap = {
            "code": "no_matching_recipe",
            "zh": "当前场景包没有可执行的全视频计数/检索深析 Recipe；"
                  "已改用 A2 抽样帧观察，这不是全视频唯一计数或完整报告。",
            "en": "The current pack has no executable full-video counting/retrieval "
                  "deep-analysis recipe. This falls back to A2 sampled-frame observation; "
                  "it is not a unique full-video count or a complete report.",
            "required_capability": f"{intent.intent}.deep.v1",
            "alternative_level": "A2",
        }
    plan_id = gen_id("plan_")
    run_id = gen_id("run_")
    external_model = decision.estimated_calls > 0 and decision.level != "A1"
    plan = {
        "plan_id": plan_id,
        "run_id": run_id,
        "conversation_id": str((context or {}).get("conversation_id") or ""),
        "level": decision.level,
        "intent": intent.intent,
        "goal": _goal(intent, decision).model_dump(mode="json"),
        "success_criteria": [
            localized("每条结论都能点回证据", "Every conclusion resolves to evidence").model_dump(mode="json"),
            localized("失败/降级如实标注", "Failures/degradations are stated honestly").model_dump(mode="json"),
        ],
        "scope": _scope(intent),
        "steps": steps,
        "estimated_cost": {
            "calls": decision.estimated_calls,
            "amount": decision.estimated_cost_usd,
            "currency": "USD",
        },
        "estimated_duration_s": decision.estimated_duration_s,
        "data_boundary": {
            "leaves_tenant": False,
            "leaves_region": False,
            "external_model_calls": external_model,
            "notes": localized(
                "证据帧/片段仅在本租户对象存储内；模型调用按已配置网关发送必要的文本/图像帧。",
                "Evidence frames/clips stay in tenant object storage; model calls send only necessary text/frames to the configured gateway.",
            ).model_dump(mode="json"),
        },
        "degradation_risks": [r.model_dump(mode="json") for r in
                              _degradation_risks(intent, decision, registry)],
        "evidence_plan": {
            "level": decision.level,
            "watched_frames": decision.watched_frames,
            "searched_scope": _scope(intent) if decision.level == "A1" else None,
            "recipe_id": recipe_id,
        },
        "pack_id": (pack.pack_id if pack else intent.slots.pack or ""),
        "pack_version": (pack.version if pack else ""),
        "recipe_id": recipe_id,
        "recipe_version": recipe_version,
        "capability_gap": gap,
        "status": ("capability_gap" if gap else
                   "awaiting_confirmation" if decision.level in ("A3", "A4") else "approved"),
        "version": 1,
        "confirm_required": decision.level in ("A3", "A4") and not gap,
        "created_at": now_iso(),
        "updated_at": now_iso(),
    }
    plan["reasoning_budget"] = _reasoning_budget(intent, decision, settings)
    return plan


def _reasoning_budget(intent: IntentRecord, decision: LadderDecision,
                      settings=None) -> dict:
    """A3/A4 计划预览里的深推理预算（轮数/调用/token/墙钟）。

    计划预览就是“要花多少”的承诺；只写档位不写上界，用户无法判断成本。
    """
    from .reasoning.budget import ReasoningBudget

    budget = ReasoningBudget.from_settings(settings)
    deep = bool(intent.slots.deep_reasoning) or intent.slots.question_type in (
        "T2", "T3", "T4", "T5", "T6", "T7", "T8")
    return {
        "enabled": deep and decision.level in ("A2", "A3", "A4"),
        "question_type": intent.slots.question_type or "",
        "rounds": budget.rounds,
        "windows_per_round": budget.windows_per_round,
        "max_frames": budget.max_frames,
        "max_vision_calls": budget.max_vision_calls,
        "max_input_tokens": budget.max_input_tokens,
        "wall_s": budget.wall_s,
        "estimated_calls": decision.estimated_calls,
        "estimated_cost_usd": decision.estimated_cost_usd,
    }


def persist_plan(db: Database, plan: dict, *, tenant_id: str, user_id: str) -> dict:
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO agent_plans (plan_id, tenant_id, user_id, run_id, conversation_id,"
            " level, status, version, plan_json, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                plan["plan_id"], tenant_id, user_id, plan.get("run_id", ""),
                plan.get("conversation_id", ""), plan.get("level", "A0"),
                plan.get("status", "draft"), int(plan.get("version") or 1),
                json.dumps(plan, ensure_ascii=False, default=str),
                plan.get("created_at") or now_iso(), now_iso(),
            ),
        )
    return plan


def get_plan(db: Database, tenant_id: str, user_id: str, plan_id: str) -> dict | None:
    row = db.one(
        "SELECT plan_json FROM agent_plans WHERE plan_id = ? AND tenant_id = ? AND user_id = ?",
        (plan_id, tenant_id, user_id),
    )
    if not row:
        return None
    try:
        return json.loads(dict(row)["plan_json"])
    except (TypeError, ValueError):
        return None


def issue_confirmation(db: Database, plan: dict, *, tenant_id: str, user_id: str,
                       secret: bytes, ttl_s: int = 900) -> dict:
    plan_hash = scope_hash(plan)
    token = issue_plan_token(
        secret, plan_id=plan["plan_id"], tenant_id=tenant_id, user_id=user_id,
        plan_hash=plan_hash, ttl_s=ttl_s,
    )
    from datetime import datetime, timedelta, timezone

    expires = (datetime.now(timezone.utc) + timedelta(seconds=max(60, int(ttl_s)))).isoformat(
        timespec="seconds")
    with db.tx() as cur:
        cur.execute(
            "UPDATE agent_plans SET confirmation_hash = ?, confirmation_expires_at = ?,"
            " updated_at = ? WHERE plan_id = ? AND tenant_id = ? AND user_id = ?",
            (plan_hash, expires, now_iso(), plan["plan_id"], tenant_id, user_id),
        )
    return {
        "confirmation_token": token,
        "plan_hash": plan_hash,
        "expires_in_s": max(60, int(ttl_s)),
        "one_time": True,
    }


def confirm_plan(db: Database, *, tenant_id: str, user_id: str, plan_id: str,
                 token: str, secret: bytes) -> dict:
    plan = get_plan(db, tenant_id, user_id, plan_id)
    if not plan:
        raise ConfirmationError("not_found", plan_id)
    payload = verify_plan_token(secret, token)
    if not payload:
        raise ConfirmationError("confirmation_expired")
    if (payload.get("p") != plan_id or payload.get("t") != tenant_id
            or payload.get("u") != user_id):
        raise ConfirmationError("confirmation_expired")
    if plan.get("status") != "awaiting_confirmation":
        raise ConfirmationError("confirmation_expired", "plan is not awaiting confirmation")
    current_hash = scope_hash(plan)
    row = db.one(
        "SELECT confirmation_hash FROM agent_plans WHERE plan_id = ? AND tenant_id = ? AND user_id = ?",
        (plan_id, tenant_id, user_id),
    )
    stored = str(dict(row).get("confirmation_hash") or "") if row else ""
    if not stored or stored != payload.get("h") or current_hash != stored:
        raise ConfirmationError("confirmation_expired", "plan scope changed")
    approved = {**plan, "status": "approved", "confirmed_at": now_iso(), "updated_at": now_iso()}
    with db.tx() as cur:
        cur.execute(
            "UPDATE agent_plans SET status = 'approved', plan_json = ?, confirmation_hash = '',"
            " updated_at = ? WHERE plan_id = ? AND tenant_id = ? AND user_id = ?",
            (json.dumps(approved, ensure_ascii=False, default=str), now_iso(),
             plan_id, tenant_id, user_id),
        )
    return approved


def replan(plan: dict, changes: dict, *, reason: str) -> dict:
    """生成新版本并回到待确认；changes 是浅层字段替换。"""
    diff = {
        "reason": reason,
        "from_version": int(plan.get("version") or 1),
        "changed": {},
    }
    new = {**plan}
    for key, value in changes.items():
        if key in ("plan_id", "run_id", "created_at"):
            continue
        if plan.get(key) != value:
            diff["changed"][key] = {"before": plan.get(key), "after": value}
            new[key] = value
    if not diff["changed"]:
        return plan
    new["version"] = int(plan.get("version") or 1) + 1
    new["diff_from_previous"] = diff
    new["status"] = "awaiting_confirmation" if new.get("level") in ("A3", "A4") else "approved"
    new["confirm_required"] = new["status"] == "awaiting_confirmation"
    new["updated_at"] = now_iso()
    new.pop("confirmed_at", None)
    return new


def save_replan(db: Database, plan: dict, *, tenant_id: str, user_id: str) -> dict:
    with db.tx() as cur:
        cur.execute(
            "UPDATE agent_plans SET status = ?, version = ?, plan_json = ?,"
            " confirmation_hash = '', updated_at = ? WHERE plan_id = ? AND tenant_id = ? AND user_id = ?",
            (plan.get("status", "awaiting_confirmation"), int(plan.get("version") or 1),
             json.dumps(plan, ensure_ascii=False, default=str), now_iso(),
             plan["plan_id"], tenant_id, user_id),
        )
    return plan


def ladder_payload(intent: IntentRecord, decision: LadderDecision, plan: dict,
                   confirmation: dict | None = None) -> dict:
    payload = {
        "intent": intent.as_dict(),
        "ladder": decision.as_dict(),
        "plan": plan,
        "evidence_coverage": plan.get("evidence_plan") or {},
    }
    if confirmation:
        payload["confirmation"] = confirmation
    return payload
