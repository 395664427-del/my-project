"""T-20261110-03 真实轨迹：T-multi（A4 真实子执行器）+ T-road/T-rail/T-film 回归。

只读验收副本 `var/acceptance/`（DB + 密钥副本 + 媒体副本），真实模型网关；
不打印/写入任何密钥。输出只含回答、路由、工具轨迹、覆盖图、合并三态与运行 id。

用法：
    .venv/bin/python scripts/t20261110_03_trace.py --case multi
    .venv/bin/python scripts/t20261110_03_trace.py --case road
    .venv/bin/python scripts/t20261110_03_trace.py --case rail
    .venv/bin/python scripts/t20261110_03_trace.py --case film
"""

from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path
from urllib.parse import urlparse

REPO = Path(__file__).resolve().parents[1]

TENANT = "t_4595b265729b0b22"
USER = "u_aea06b77ab58b4e2"

CASES = {
    "road": {
        "video_id": "v_e1e5e5eb40c13eca",
        "text": "到底有没有碰",
        "expect": "T-road：粗看全片 + 峰值精看；回答疑似/时刻/未看区间；默认 agent_loop",
    },
    "rail": {
        "video_id": "v_12b77175b49fe537",
        "text": "有没有人上轨",
        "expect": "T-rail：默认 agent_loop；粗看→定位→精看；列未看区间；不澄清、不误跑报告",
    },
    "film": {
        "video_id": "v_2b40980048c87e75",
        "text": "这段片子的主要人物和关系是什么？先粗看再细看，没有对白就不要编台词。",
        "expect": "T-film：10min 切片；先 scan/索引；无对白不编台词；关系=同场共现不是身份",
    },
    "multi": {
        "video_ids": ["v_e1e5e5eb40c13eca", "v_b27051955b5b1a4d"],
        "text": "这两段同路口视频里，那辆白车是不是同一线索？各自粗看再精看，给出联合时间线和外观相似候选。",
        "expect": "T-multi：A4 真实 for-each 子执行器；两段都有工具轨迹/未看区间；联合时间线 + 外观相似候选 + 需人审，不给身份",
    },
}


def _allow_gateway_host(db_path: Path) -> None:
    """把验收档案的网关主机加入 SSRF 白名单（不读取/不打印密钥）。"""
    import sqlite3

    if not db_path.is_file():
        return
    con = sqlite3.connect(str(db_path))
    try:
        row = con.execute(
            "SELECT base_url FROM model_profiles WHERE enabled = 1"
            " ORDER BY is_default DESC LIMIT 1").fetchone()
    finally:
        con.close()
    host = urlparse(str((row or [""])[0] or "")).hostname or ""
    if not host:
        return
    allowed = os.environ.get("PANOPTES_MODEL_URL_ALLOWED_HOSTS", "")
    hosts = [h.strip() for h in allowed.split(",") if h.strip()]
    if host not in hosts:
        os.environ["PANOPTES_MODEL_URL_ALLOWED_HOSTS"] = ",".join([*hosts, host])


def _settings(var_dir: Path, timeout_s: int):
    from panoptes.platform.config import PlatformSettings

    model_dir = REPO / "var" / "models" / "embeddinggemma-2"
    return PlatformSettings(
        var_dir=var_dir, repo_root=REPO,
        embedded_worker=False, agent_runtime="auto", agent_loop_enabled=True,
        investigation_mode="legacy", agent_open_exploration=True,
        agent_timeout_s=max(60, int(timeout_s)),
        agent_max_iterations=10, agent_max_tool_calls=14,
        # T-multi 的外观相似候选需要真实视觉编码器；单视频轨迹不触发检索。
        retrieval_embedder=("embeddinggemma2" if model_dir.is_dir() else "auto"),
        retrieval_model_dir=(str(model_dir) if model_dir.is_dir() else ""),
        retrieval_model_device=os.environ.get("PANOPTES_RETRIEVAL_MODEL_DEVICE", "mps"),
    )


def _observe_agent_factory(runtime, db, settings, box, conversation_id: str):
    from panoptes.agent import core, memory
    from panoptes.agent.assistant import Reply
    from panoptes.platform import repo

    def observe_agent(*, text: str, video_id: str, lang: str, tier: str = "standard",
                      video_ids: list[str] | None = None,
                      prior_coverage: dict | None = None, duration_s: float = 0.0):
        ids = [str(v) for v in (video_ids or []) if str(v)] or [video_id]
        if len(ids) > 1:
            # 与 HTTP 路径一致：多视频外层 for-each，child 递归回单视频循环。
            videos = [row for vid in ids
                      if (row := repo.get_video(db, TENANT, vid, USER))]
            multi = core._run_multi_video_loop(
                db, settings, tenant_id=TENANT, user_id=USER,
                conversation_id=conversation_id, text=text, lang=lang,
                videos=videos, observe_agent=observe_agent, tier=tier or "standard",
            )
            answer = multi.get("answer") or {}
            cost = multi.get("cost") or {}
            return Reply(
                ok=True,
                text=str((answer.get("text") or {}).get(lang)
                         or (answer.get("text") or {}).get("zh") or ""),
                engine="panoptes.VideoAgentLoop.for_each",
                tool_trace=list(answer.get("tool_trace") or []),
                coverage=dict(answer.get("coverage_union") or {}),
                unseen=list(answer.get("unseen") or []),
                evidence_budget={"multi": True},
                input_tokens=int(cost.get("input_tokens") or 0),
                output_tokens=int(cost.get("output_tokens") or 0),
                multi_answer=multi,
            )
        ctx = {
            "reasoning": "auto", "requested_mode": "auto",
            "video_ids": [video_id], "video_id": video_id,
            "budget_tier": tier, "goal": text,
            "allow_open_exploration": True,
        }
        if prior_coverage:
            ctx["prior_coverage"] = dict(prior_coverage)
        try:
            history = memory.compact_history(
                repo.list_recent_messages(db, conversation_id, limit=8))
        except Exception:  # noqa: BLE001 - 历史读取失败不阻塞取证
            history = []
        return runtime.run(
            db, settings, box, tenant_id=TENANT, user_id=USER,
            profile_id="", lang=lang, text=text, history=history,
            context=ctx, conversation_id=conversation_id)

    return observe_agent


def _used(trace: list[dict], tool: str) -> bool:
    return any(str(item.get("summary") or "").startswith(tool + " ")
               for item in trace)


def _multi_checks(result: dict) -> dict:
    answer = result.get("answer") or {}
    children = list(answer.get("children") or [])
    trace_all = list(answer.get("tool_trace") or [])
    timeline = answer.get("timeline") or {}
    links = list(answer.get("candidate_links") or [])
    merge = answer.get("merge") or {}
    text_zh = str((answer.get("text") or {}).get("zh") or "")
    child_checks = []
    for child in children:
        child_trace = list(child.get("tool_trace") or [])
        child_checks.append({
            "video_id": child.get("video_id"),
            "status": child.get("status"),
            "tool_calls": len(child_trace),
            "has_coarse": _used(child_trace, "motion_map") or _used(child_trace, "scan"),
            "has_locate_or_fine": (_used(child_trace, "zoom")
                                   or _used(child_trace, "dense_frames")),
            "has_unseen": bool(child.get("unseen")),
            "error_zh": child.get("error_zh") or "",
        })
    return {
        "a4_executed": (result.get("routing") or {}).get("executed") == "a4_for_each",
        "not_plan_pending": (result.get("status") != "awaiting_confirmation"
                             and result.get("requires_confirmation") is not True),
        "real_executor": answer.get("execution_consistency") == "unified_video_loop",
        "children": len(children),
        "children_completed": sum(1 for c in children if c.get("status") == "completed"),
        "children_with_trace": sum(1 for c in children if c.get("tool_trace")),
        "child_checks": child_checks,
        "joint_timeline": bool(timeline.get("entries")),
        "candidate_links": len(links),
        "merge_tristate": str(merge.get("overall_state") or ""),
        "lists_unseen": "未看" in text_zh or "未细看" in text_zh,
        "lists_candidate": "外观相似" in text_zh or "候选" in text_zh,
        "not_identity": ("身份" in text_zh and any(
            k in text_zh for k in ("不给身份", "不能确认", "不是身份", "未确认"))),
        "duplicate_media_declared": bool(
            (answer.get("media_duplicates") or {}).get("duplicate_groups")),
        "tool_calls": len(trace_all),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", required=True, choices=sorted(CASES))
    parser.add_argument("--var-dir", default=str(REPO / "var" / "acceptance"))
    parser.add_argument("--out", default="")
    parser.add_argument("--timeout-s", type=int, default=240)
    parser.add_argument("--index-multi", action="store_true",
                        help="先在验收副本重建两段 T-multi 视频的视觉索引")
    args = parser.parse_args()

    case = CASES[args.case]
    os.environ.setdefault("PANOPTES_AGENT_LOOP", "1")
    from panoptes.agent import agent_runtime, core
    from panoptes.platform import repo
    from panoptes.platform.db import Database
    from panoptes.platform.secrets import SecretBox

    var_dir = Path(args.var_dir)
    _allow_gateway_host(var_dir / "platform.db")
    settings = _settings(var_dir, args.timeout_s)
    db = Database(settings.db_path)
    video_ids = case.get("video_ids") or [case["video_id"]]
    video = repo.get_video(db, TENANT, video_ids[0], USER)
    if not video:
        raise SystemExit(f"video not found: {video_ids[0]}")
    if args.index_multi and args.case == "multi":
        from panoptes.retrieval import service

        for video_id in video_ids:
            row = repo.get_video(db, TENANT, video_id, USER)
            if row:
                print(json.dumps({"indexing": video_id}, ensure_ascii=False))
                service.index_video_now(db, row, settings=settings)
    conv = repo.create_conversation(
        db, tenant_id=TENANT, user_id=USER,
        title=f"T-20261110-03 {args.case}")
    conversation_id = conv["id"]
    box = SecretBox(settings.secret_key_path)
    runtime = agent_runtime.PanoptesAgentRuntime(settings)
    observe_agent = _observe_agent_factory(runtime, db, settings, box, conversation_id)

    started = time.monotonic()
    result = core.handle_turn(
        db, settings, box, tenant_id=TENANT, user_id=USER,
        conversation_id=conversation_id, text=case["text"], lang="zh",
        video_ids=video_ids,
        context={"reasoning": "auto", "requested_mode": "auto"},
        observe_agent=observe_agent,
    )
    duration_ms = round((time.monotonic() - started) * 1000, 1)

    answer = result.get("answer") or {}
    trace = answer.get("tool_trace") or []
    text_zh = str((answer.get("text") or {}).get("zh") or "")
    cov = answer.get("coverage_map") or {}
    payload = {
        "task_id": "T-20261110-03",
        "case": args.case,
        "expect": case["expect"],
        "video_ids": video_ids,
        "question": case["text"],
        "duration_ms": duration_ms,
        "status": result.get("status"),
        "ladder": result.get("ladder"),
        "routing": result.get("routing"),
        "run_id": (result.get("run") or {}).get("run_id"),
        "answer_zh": text_zh,
        "answer_limitations": answer.get("limitations") or [],
        "tool_trace": trace,
        "tools": [str(item.get("tool") or "") for item in trace],
        "coverage": cov,
        "unseen": answer.get("unseen") or [],
        "not_fine": answer.get("not_fine") or [],
        "evidence_budget": answer.get("evidence_budget") or {},
        "degradations": result.get("degradations") or [],
        "execution_consistency": answer.get("execution_consistency"),
        "migration": answer.get("migration"),
        "timeline": answer.get("timeline") or {},
        "candidate_links": answer.get("candidate_links") or [],
        "merge": answer.get("merge") or {},
        "children": answer.get("children") or [],
        "media_duplicates": answer.get("media_duplicates") or {},
    }
    if args.case == "multi":
        checks = _multi_checks(result)
        passed = bool(
            checks["a4_executed"] and checks["not_plan_pending"]
            and checks["real_executor"] and checks["children"] == 2
            and checks["children_with_trace"] == 2
            and all(c["has_coarse"] for c in checks["child_checks"])
            and all(c["has_locate_or_fine"] for c in checks["child_checks"])
            and all(c["has_unseen"] for c in checks["child_checks"])
            and checks["joint_timeline"] and checks["candidate_links"] > 0
            and checks["lists_unseen"] and checks["lists_candidate"]
            and checks["not_identity"]
        )
    else:
        partition = ((cov.get("partition_s") if isinstance(cov, dict) else None)
                     or (answer.get("evidence_coverage") or {}).get("coverage_map") or {})
        checks = {
            "agent_loop": (result.get("routing") or {}).get("executed") == "agent_loop",
            "has_motion_map": _used(trace, "motion_map"),
            "has_coarse_scan": _used(trace, "scan") or _used(trace, "motion_map"),
            "has_locate_or_fine": _used(trace, "zoom") or _used(trace, "dense_frames"),
            "lists_unseen": ("未看" in text_zh or "未细看" in text_zh),
            "no_traffic_report": "awaiting_confirmation" not in str(result.get("status")),
            "not_identity": ("身份" not in text_zh
                             or any(k in text_zh for k in ("无法确认", "不能", "未确认",
                                                           "不是身份", "不给身份",
                                                           "身份识别"))),
        }
        passed = bool(
            checks["agent_loop"] and checks["has_motion_map"]
            and checks["has_coarse_scan"] and checks["has_locate_or_fine"]
            and checks["lists_unseen"] and checks["no_traffic_report"])
        payload["coverage_partition_s"] = partition
    payload["checks"] = checks
    payload["result"] = "passed" if passed else "failed"
    if not passed:
        payload["failure_reason_zh"] = "轨迹未满足本用例的通过条件（见 checks）"

    out = Path(args.out) if args.out else (
        REPO / "docs/upgrade-v2/evidence/acceptance/T-20261110-03"
        / f"trace-{args.case}.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8")
    print(json.dumps({
        "case": args.case, "out": str(out), "duration_ms": duration_ms,
        "status": payload["status"], "ladder": (payload["ladder"] or {}).get("level"),
        "routing": payload["routing"], "checks": checks,
        "result": payload["result"],
        "answer_head": text_zh[:800],
    }, ensure_ascii=False, indent=1))
    return 0 if passed else 2


if __name__ == "__main__":
    raise SystemExit(main())
