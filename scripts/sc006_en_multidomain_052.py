"""052 英文提示词多品种矩阵：6 域样片 × lang=en，验证「英文进 → 纯英文出」。

复刻 GUI /api/agent/chat 核心路径（try_build_session_turn_runner + core.handle_turn，
effort=max / mode=auto / lang=en——等价于英文界面下发英文提示词）。

验收口径（用户 2026-11-20）：
1. 回答正文（text.en / _answer_text(answer,"en")）CJK 字符数 = 0（不含中文混排）；
2. 各品种（暴力/交通/铁路/站厅客流/体育/长道路）正常出结论带时间锚；
3. 降级可归因（单模型豁免声明 expected，以英文呈现）。

诚实边界：无独立 GT，不宣称准确率；语言一致性是确定性检查，内容质量仅人工抽读。
本脚本不改产品代码；依赖 052 词表扩充后的路由（violence/car accident/crowd flow 等）。
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone

from panoptes.cli import _cli_platform
from panoptes.agent import core, agent_runtime as agent_runtime_mod, assistant
from panoptes.platform import repo

# 短片在前：前两条 ~5 分钟内先验证语言一致性，再跑长片。
MATRIX = [
    ("v_549b24fbd55c722a", "交通 16.6s",
     "Was there a car accident in this dashcam clip? Determine whether any collision happened, "
     "and give the exact timestamps."),
    ("v_12b77175b49fe537", "铁路 19.3s",
     "Does anyone trespass onto the railway tracks in this footage? Identify every person "
     "entering the track area, with timestamps."),
    ("v_e47685061341e5fb", "篮球 82.5s",
     "Describe this basketball clip: how many players are on the court, and what are the key "
     "actions and plays with timestamps?"),
    ("v_ad513849a90068e0", "走廊暴力 161.9s",
     "Is there any violence or physical assault in this corridor camera footage? Review the "
     "full duration for fighting, brawling or attacks, and list every incident with timestamps."),
    ("v_c4d1eb8301dec7ae", "道路 455.6s",
     "Review the full duration of this road footage for car accidents, sudden braking, or "
     "dangerous maneuvers. Report each event with timestamps."),
    ("v_5684c82c62495c34", "站厅客流 612s",
     "Analyze passenger flow and crowd congestion in this station hall over the full duration. "
     "How many people are present at peak, and when does congestion occur?"),
]


def _cjk_count(s: str) -> int:
    return sum(1 for ch in str(s or "") if "\u4e00" <= ch <= "\u9fff")


def _run_one(settings, db, box, tenant_id, user_id, video_id, prompt):
    from panoptes.platform.agent_api import _build_chat_payload, _answer_text
    conv = repo.create_conversation(db, tenant_id=tenant_id, user_id=user_id, title=f"EN052 {video_id}")
    conversation_id = conv["id"]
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
        lang="en", text=prompt, history=prior,
        context=dict(context), conversation_id=conversation_id,
    )
    if runtime_error:
        context["session_runtime_error"] = runtime_error
    t0 = time.monotonic()
    try:
        result = core.handle_turn(
            db, settings, box, tenant_id=tenant_id, user_id=user_id,
            conversation_id=conversation_id, text=prompt, lang="en",
            video_ids=[video_id], context=context, requested_ladder="",
            session_turn_runner=runner, session_tools=tools,
        )
    finally:
        runtime.shutdown()
    wall = round(time.monotonic() - t0, 1)
    answer = result.get("answer") or {}
    display_text = _answer_text(answer, "en")
    try:
        payload, _exec_mode, _a4, _dossier = _build_chat_payload(result, requested_mode="auto", effort="max")
        repo.add_message(
            db, conversation_id=conversation_id, tenant_id=tenant_id, user_id=user_id,
            role="assistant", kind="agent", text=display_text, payload=payload,
        )
        repo.touch_conversation(db, conversation_id)
    except Exception as exc:  # noqa: BLE001
        print(f"  [warn] persist assistant message failed: {type(exc).__name__}: {exc}", flush=True)
    session = result.get("session") or {}
    stop_decision = session.get("stop_decision") or {}
    deg_codes = sorted({str(d.get("code") or "") for d in (result.get("degradations") or []) if d.get("code")})
    reason_codes = sorted({str(c.get("code")) for c in (stop_decision.get("reasons") or []) if c.get("code")})
    coverage = (answer.get("evidence_coverage") or {})
    text_en = str((answer.get("text") or {}).get("en") or "")
    return {
        "video_id": video_id,
        "conversation_id": conversation_id,
        "run_id": result.get("session_run_id") or (result.get("run") or {}).get("run_id"),
        "wall_s": wall,
        "status": result.get("status"),
        "stop_status": answer.get("stop_status") or session.get("stop_status"),
        "degradation_codes": deg_codes,
        "stop_reason_codes": reason_codes,
        "coverage_statement": coverage.get("statement"),
        "watched_frames": coverage.get("watched_frames"),
        # 语言验收：英文回答正文的中文字符数必须为 0
        "cjk_in_text_en": _cjk_count(text_en),
        "cjk_in_display": _cjk_count(display_text),
        "answer_text_en": text_en[:1500],
        "runtime_error": runtime_error,
    }


def main():
    settings, db, box, user, tenant = _cli_platform()
    tenant_id, user_id = user["tenant_id"], user["id"]
    print(f"EN052 英文矩阵 tenant={tenant_id} user={user_id}", flush=True)
    results = {}
    for video_id, label, prompt in MATRIX:
        print(f"\n=== RUN {video_id} ({label}) lang=en effort=max ===", flush=True)
        try:
            res = _run_one(settings, db, box, tenant_id, user_id, video_id, prompt)
        except Exception as exc:  # noqa: BLE001
            res = {"video_id": video_id, "label": label, "error": f"{type(exc).__name__}: {exc}"}
        res["label"] = label
        results[video_id] = res
        with open("var/sc006_en_multidomain_052.json", "w", encoding="utf-8") as fh:
            json.dump({"generated_at": datetime.now(timezone.utc).isoformat(),
                       "matrix": [m[:2] for m in MATRIX], "results": results},
                      fh, ensure_ascii=False, indent=2, default=str)
        print(json.dumps(res, ensure_ascii=False, default=str)[:1200], flush=True)

    print("\n========== EN052 语言一致性汇总 ==========", flush=True)
    for video_id, label, _prompt in MATRIX:
        res = results.get(video_id) or {}
        if res.get("error"):
            print(f"{video_id} ({label}): ERROR {res['error']}", flush=True)
            continue
        ok = "PASS" if (res.get("cjk_in_text_en") == 0 and res.get("cjk_in_display") == 0) else "FAIL"
        print(f"{video_id} ({label}): {ok}  cjk_text_en={res.get('cjk_in_text_en')} "
              f"cjk_display={res.get('cjk_in_display')}  wall={res.get('wall_s')}s  "
              f"stop={res.get('stop_status')}", flush=True)
    print("诚实口径：语言一致性为确定性检查；内容质量无独立 GT，不宣称准确率。", flush=True)


if __name__ == "__main__":
    main()
