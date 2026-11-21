"""051 SC-006 真实网关回归：同样 3 视频 + 同样晨跑提示词，前后对比降级码/覆盖/重入。

复刻 GUI /api/agent/chat 的核心路径（try_build_session_turn_runner + core.handle_turn，
effort=max / mode=auto），用本地 CLI 可信上下文（引导管理员，直连 DB，免 HTTP 认证）。
加载当前 worktree 新代码（L0.1/L1.1/L5.1/L3.1/L2.1/L2.2/L0.2）。

诚实口径：这是机制级前后对比（降级码集合/余额态/覆盖/重入是否执行），无独立 GT，
不宣称准确率/召回提升。地铁 1800s 视频单次约 20 分钟，三条合计约 30 分钟真实模型调用。
"""
from __future__ import annotations

import json
import sys
import time
from datetime import datetime, timezone

from panoptes.cli import _cli_platform
from panoptes.agent import core, agent_runtime as agent_runtime_mod, assistant
from panoptes.platform import repo

# 晨跑基线降级码（050/validation.md §5，2026-11-20 上午，旧代码）
BASELINE = {
    "v_ad513849a90068e0": {
        "label": "走廊暴力 162s",
        "conversation": "c_afd823701a979dd5",
        "codes": ["alternative_hypotheses_unresolved", "body_claim_missing", "budget_balance_unknown",
                  "required_delivery_incomplete", "required_questions_open", "verification_rejected"],
        "wall_s": 331,
    },
    "v_8a924bede42bf058": {
        "label": "地铁客流 1800s",
        "conversation": "c_66b272a26ed5e010",
        "codes": ["body_claim_missing", "budget_balance_unknown",
                  "required_delivery_incomplete", "verification_rejected"],
        "wall_s": 1248,
    },
    "v_549b24fbd55c722a": {
        "label": "交通事故",
        "conversation": "c_8e5f5a2d5c7f7d7a",
        "codes": ["body_claim_missing", "budget_balance_unknown",
                  "required_delivery_incomplete", "required_questions_open"],
        "wall_s": 278,
    },
}


def _morning_prompt(db, tenant_id, user_id, conversation_id):
    rows = db.query(
        "SELECT text FROM messages WHERE conversation_id=? AND tenant_id=? AND user_id=? "
        "AND role='user' ORDER BY created_at LIMIT 1",
        (conversation_id, tenant_id, user_id),
    )
    if not rows:
        raise SystemExit(f"找不到晨跑提示词: {conversation_id}")
    return rows[0]["text"]


def _run_one(settings, db, box, tenant_id, user_id, video_id, prompt, lang="zh"):
    from panoptes.platform.agent_api import _build_chat_payload, _answer_text
    conv = repo.create_conversation(db, tenant_id=tenant_id, user_id=user_id, title=f"SC006 {video_id}")
    conversation_id = conv["id"]
    # 与 GUI 一致：先落用户消息（含视频附件/effort），会话在界面可见。
    repo.add_message(
        db, conversation_id=conversation_id, tenant_id=tenant_id, user_id=user_id,
        role="user", kind="attachment", text=prompt,
        payload={"attachments": [{"kind": "video", "video_id": video_id}], "effort": "max"},
    )
    context = {"pack": "", "reasoning": "auto", "effort": "max",
               "video_ids": [video_id], "video_id": video_id}
    prior = assistant.conversation_history(db, conversation_id)
    runtime = agent_runtime_mod.PanoptesAgentRuntime(settings)
    runner, tools, runtime_error = agent_runtime_mod.try_build_session_turn_runner(
        runtime, db, settings, box,
        tenant_id=tenant_id, user_id=user_id, profile_id="",
        lang=lang, text=prompt, history=prior,
        context=dict(context), conversation_id=conversation_id,
    )
    if runtime_error:
        context["session_runtime_error"] = runtime_error
    t0 = time.monotonic()
    try:
        result = core.handle_turn(
            db, settings, box, tenant_id=tenant_id, user_id=user_id,
            conversation_id=conversation_id, text=prompt, lang=lang,
            video_ids=[video_id], context=context, requested_ladder="",
            session_turn_runner=runner, session_tools=tools,
        )
    finally:
        runtime.shutdown()
    wall = round(time.monotonic() - t0, 1)
    answer = result.get("answer") or {}
    # 与 GUI 一致：落助手消息（kind=agent + 完整 payload），界面可渲染答案卡片。
    try:
        payload, _exec_mode, _a4, _dossier = _build_chat_payload(result, requested_mode="auto", effort="max")
        repo.add_message(
            db, conversation_id=conversation_id, tenant_id=tenant_id, user_id=user_id,
            role="assistant", kind="agent", text=_answer_text(answer, lang), payload=payload,
        )
        repo.touch_conversation(db, conversation_id)
    except Exception as exc:  # noqa: BLE001 - 消息持久化失败不影响回归判定
        print(f"  [warn] persist assistant message failed: {type(exc).__name__}: {exc}", flush=True)
    session = result.get("session") or {}
    stop_decision = session.get("stop_decision") or {}
    degradations = result.get("degradations") or []
    deg_codes = sorted({str(d.get("code") or "") for d in degradations if d.get("code")})
    # session_incomplete 的 detail 里含 stop reason codes
    reason_codes = sorted({str(c) for c in (stop_decision.get("reasons") or [])
                           for c in [c.get("code")] if c})
    coverage = (answer.get("evidence_coverage") or {})
    budget = (session.get("working_set") or {}).get("budget_ledger") or {}
    return {
        "video_id": video_id,
        "conversation_id": conversation_id,
        "run_id": result.get("session_run_id") or (result.get("run") or {}).get("run_id"),
        "wall_s": wall,
        "status": result.get("status"),
        "stop_status": answer.get("stop_status") or session.get("stop_status"),
        "verified_claim_ids": answer.get("verified_claim_ids") or stop_decision.get("verified_claim_ids") or [],
        "degradation_codes": deg_codes,
        "stop_reason_codes": reason_codes,
        "continue_investigation": stop_decision.get("continue_investigation"),
        "reopened_question_ids": session.get("reopened_question_ids") or [],
        "balance_state": budget.get("balance_state"),
        "budget_status": budget.get("status"),
        "model_calls_used": ((budget.get("limits") or {}).get("model_calls") or {}).get("used"),
        "wall_s_used": ((budget.get("limits") or {}).get("wall_s") or {}).get("used"),
        "coverage_statement": coverage.get("statement"),
        "watched_frames": coverage.get("watched_frames"),
        "answer_text_zh": (answer.get("text") or {}).get("zh", "")[:1500],
        "runtime_error": runtime_error,
    }


def main():
    settings, db, box, user, tenant = _cli_platform()
    tenant_id, user_id = user["tenant_id"], user["id"]
    print(f"SC-006 回归 tenant={tenant_id} user={user_id} admin={settings.bootstrap_admin}", flush=True)
    results = {}
    for video_id, base in BASELINE.items():
        prompt = _morning_prompt(db, tenant_id, user_id, base["conversation"])
        print(f"\n=== RUN {video_id} ({base['label']}) effort=max ===", flush=True)
        try:
            res = _run_one(settings, db, box, tenant_id, user_id, video_id, prompt)
        except Exception as exc:  # noqa: BLE001
            res = {"video_id": video_id, "error": f"{type(exc).__name__}: {exc}"}
        results[video_id] = res
        # 实时落盘，防长任务中断丢失
        with open("var/sc006_regression_051.json", "w", encoding="utf-8") as fh:
            json.dump({"generated_at": datetime.now(timezone.utc).isoformat(),
                       "baseline": BASELINE, "results": results}, fh, ensure_ascii=False, indent=2, default=str)
        print(json.dumps(res, ensure_ascii=False, default=str)[:1200], flush=True)

    print("\n\n========== SC-006 前后对比 ==========", flush=True)
    for video_id, base in BASELINE.items():
        res = results.get(video_id) or {}
        if res.get("error"):
            print(f"\n{video_id} ({base['label']}): ERROR {res['error']}", flush=True)
            continue
        before = set(base["codes"])
        after = set(res.get("stop_reason_codes") or res.get("degradation_codes") or [])
        gone = sorted(before - after)
        new = sorted(after - before)
        print(f"\n{video_id} ({base['label']})", flush=True)
        print(f"  wall: {base['wall_s']}s -> {res.get('wall_s')}s", flush=True)
        print(f"  stop_status: {res.get('stop_status')}  balance: {res.get('balance_state')}  "
              f"model_calls.used: {res.get('model_calls_used')}  wall.used: {res.get('wall_s_used')}", flush=True)
        print(f"  降级码 before: {sorted(before)}", flush=True)
        print(f"  降级码 after : {sorted(after)}", flush=True)
        print(f"  消失: {gone}", flush=True)
        print(f"  新增: {new}", flush=True)
        print(f"  verified_claims: {res.get('verified_claim_ids')}  reentry: {res.get('continue_investigation')}  "
              f"reopened: {res.get('reopened_question_ids')}", flush=True)
    print("\n诚实口径：机制级前后对比，无独立 GT，不宣称准确率提升。", flush=True)


if __name__ == "__main__":
    main()