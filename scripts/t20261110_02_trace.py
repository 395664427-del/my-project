"""T-20261110-02 阶段 0 真实轨迹（T-road / T-rail / T-film / T-multi）。

只读验收副本 `var/acceptance/`（DB + 密钥副本 + 媒体副本），真实模型网关；
不打印/写入任何密钥。输出只含回答、路由、工具轨迹、覆盖图与运行 id。

用法：
    .venv/bin/python scripts/t20261110_02_trace.py --case road
    .venv/bin/python scripts/t20261110_02_trace.py --case rail --out ...
"""

from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path
from urllib.parse import urlparse

REPO = Path(__file__).resolve().parents[1]

CASES = {
    "road": {
        "video_id": "v_e1e5e5eb40c13eca",
        "text": "到底有没有碰",
        "expect": "T-road：粗看全片 + 峰值精看；回答疑似/时刻/未看区间；不走关键词另一套引擎",
    },
    "rail": {
        "video_id": "v_12b77175b49fe537",
        "text": "有没有人上轨",
        "expect": "T-rail：默认 agent_loop；粗看→定位→精看；列未看区间；不澄清、不误跑 traffic 报告",
    },
    "film": {
        "video_id": "v_2b40980048c87e75",
        "text": "这段片子的主要人物和关系是什么？先粗看再细看，没有对白就不要编台词。",
        "expect": "T-film：10min 公版片切片；先索引/scan；无对白不编台词；关系=同场共现不是身份",
    },
    "multi": {
        "video_ids": ["v_e1e5e5eb40c13eca", "v_b27051955b5b1a4d"],
        "text": "这两段同路口视频里，那辆白车是不是同一线索？",
        "expect": "T-multi：联合时间线 + 外观相似 + 需人审，不给身份",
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


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--case", required=True, choices=sorted(CASES))
    parser.add_argument("--var-dir", default=str(REPO / "var" / "acceptance"))
    parser.add_argument("--out", default="")
    parser.add_argument("--timeout-s", type=int, default=420)
    parser.add_argument("--max-evidence-calls", type=int, default=0)
    args = parser.parse_args()

    case = CASES[args.case]
    os.environ.setdefault("PANOPTES_AGENT_LOOP", "1")
    from panoptes.agent import agent_runtime, core, memory
    from panoptes.platform import repo
    from panoptes.platform.config import PlatformSettings
    from panoptes.platform.db import Database
    from panoptes.platform.secrets import SecretBox

    _allow_gateway_host(Path(args.var_dir) / "platform.db")
    settings = PlatformSettings(
        var_dir=Path(args.var_dir), repo_root=REPO,
        embedded_worker=False, agent_runtime="auto", agent_loop_enabled=True,
        investigation_mode="legacy", agent_open_exploration=True,
        agent_timeout_s=max(60, int(args.timeout_s)),
        agent_max_iterations=10, agent_max_tool_calls=14,
    )
    db = Database(settings.db_path)
    video_ids = case.get("video_ids") or [case["video_id"]]
    video = repo.get_video(db, "t_4595b265729b0b22", video_ids[0], "u_aea06b77ab58b4e2")
    if not video:
        raise SystemExit(f"video not found: {video_ids[0]}")
    conv = repo.create_conversation(
        db, tenant_id="t_4595b265729b0b22", user_id="u_aea06b77ab58b4e2",
        title=f"T-20261110-02 {args.case}")
    conversation_id = conv["id"]
    box = SecretBox(settings.secret_key_path)
    runtime = agent_runtime.PanoptesAgentRuntime(settings)

    def observe_agent(*, text: str, video_id: str, lang: str, tier: str = "standard",
                      prior_coverage: dict | None = None, duration_s: float = 0.0):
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
            db, settings, box, tenant_id="t_4595b265729b0b22",
            user_id="u_aea06b77ab58b4e2", profile_id="", lang=lang,
            text=text, history=history, context=ctx,
            conversation_id=conversation_id)

    started = time.monotonic()
    result = core.handle_turn(
        db, settings, box, tenant_id="t_4595b265729b0b22",
        user_id="u_aea06b77ab58b4e2", conversation_id=conversation_id,
        text=case["text"], lang="zh", video_ids=video_ids,
        context={"reasoning": "auto", "requested_mode": "auto"},
        observe_agent=observe_agent,
    )
    duration_ms = round((time.monotonic() - started) * 1000, 1)

    answer = result.get("answer") or {}
    trace = answer.get("tool_trace") or []
    tools = [str(item.get("tool") or "") for item in trace]
    summaries = [str(item.get("summary") or "") for item in trace]

    def used(tool: str) -> bool:
        return any(summary.startswith(tool + " ") for summary in summaries)
    cov = answer.get("coverage_map") or {}
    partition = ((cov.get("partition_s") if isinstance(cov, dict) else None)
                 or (answer.get("evidence_coverage") or {}).get("coverage_map") or {})
    text_zh = str((answer.get("text") or {}).get("zh") or "")
    payload = {
        "task_id": "T-20261110-02",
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
        "tools": tools,
        "coverage": cov,
        "coverage_partition_s": partition,
        "unseen": answer.get("unseen") or [],
        "not_fine": answer.get("not_fine") or [],
        "evidence_budget": answer.get("evidence_budget") or {},
        "degradations": result.get("degradations") or [],
        "checks": {
            "agent_loop": (result.get("routing") or {}).get("executed") == "agent_loop",
            "has_motion_map": used("motion_map"),
            "has_coarse_scan": used("scan") or used("motion_map"),
            "has_locate_or_fine": used("zoom") or used("dense_frames"),
            "lists_unseen": ("未看" in text_zh or "未细看" in text_zh),
            "no_traffic_report": "awaiting_confirmation" not in str(result.get("status")),
            "not_identity": ("身份" not in text_zh
                             or any(k in text_zh for k in ("无法确认", "不能", "未确认",
                                                           "不是身份", "不给身份",
                                                           "身份识别"))),
        },
    }
    out = Path(args.out) if args.out else (
        REPO / "docs/upgrade-v2/evidence/acceptance/T-20261110-02"
        / f"trace-{args.case}.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "case": args.case, "out": str(out), "duration_ms": duration_ms,
        "status": payload["status"], "ladder": (payload["ladder"] or {}).get("level"),
        "routing": payload["routing"], "tools": tools,
        "checks": payload["checks"],
        "answer_head": text_zh[:600],
    }, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
