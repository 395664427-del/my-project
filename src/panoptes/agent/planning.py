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


# 2026-11-11（T125）：旧档位判定 `select_ladder` 与元数据/报告/深析词表已删除。
# 唯一路由入口是 `agent.loop.dispatch.dispatch()`；词表的唯一副本在 `loop/dispatch.py`，
# 这里不再保留重复列表（cutover 后重复副本只会与路由漂移）。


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
