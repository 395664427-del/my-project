#!/usr/bin/env python
"""055 T030（US3 · FR-013/SC-003）：N×30min 区域多路真实网关基线脚本。

口径（如实）：
- 素材门槛：≥4 路平台注册视频，且至少 1 路时长 ≥1800s（30min）；
- 建账分项：墙钟 / 模型调用 / token / 本地 CPU 秒 / 逐源六分区覆盖 / 融合计数；
- 串行对照：medium 档（投影并发=1，串行诚实）vs 指定档（默认 high，投影并发=2）；
  两档预算投影不同，提速比是 **provisional** 对照，不是同预算加速结论；
- 所有数字标 ``provisional``；无独立 GT，``quality_conclusion`` 恒 null；
- 缺网关 / 缺素材 / 缺密钥文件 / SDK 不可用 → **BLOCKED** 诚实退出（exit 2），
  不伪造任何数字；预检只查存在性，不读取/不打印任何密钥值。

平台任务 fan-out 排队（task_concurrency=1/tenant=2）默认计入投影；本脚本的
A4 子勘查是进程内有界并行（effort 投影），不走平台任务队列。基线如需调
PANOPTES_TASK_CONCURRENCY/PANOPTES_TENANT_CONCURRENCY，必须显式声明（文档化，
非静默），报告记录当时生效值。

用法 / Usage:
    python scripts/eval_region_baseline.py --help
    python scripts/eval_region_baseline.py --dry-run --video-ids v_a v_b v_c v_d
    python scripts/eval_region_baseline.py --video-ids v_a v_b v_c v_d \
        --effort high --serial-compare --out var/eval/region_baseline.json

真实基线实跑（T031）由集成者负责；本脚本只建账与诚实门禁。
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT / "src"))

from panoptes.agent import investigation  # noqa: E402
from panoptes.platform import repo  # noqa: E402
from panoptes.platform.config import PlatformSettings, region_queue_projection  # noqa: E402
from panoptes.platform.db import Database  # noqa: E402

MIN_SOURCES = 4
MIN_LONG_S = 1800.0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=("055 N×30min 区域多路真实网关基线（墙钟/调用/token/CPU秒/覆盖分项 + 串行对照，provisional）"
                     " / 055 N×30min region multi-source real-gateway baseline "
                     "(wall/calls/tokens/CPU-s/coverage ledger + serial comparison, provisional)"))
    parser.add_argument("--db", type=Path, default=None,
                        help="平台数据库路径（缺省 var/platform.db）/ Platform DB path (default var/platform.db)")
    parser.add_argument("--video-ids", nargs="+", required=False, default=[],
                        help="平台注册视频 id（本人）/ Registered video ids (owned)")
    parser.add_argument("--tenant", default="default", help="租户 id / Tenant id")
    parser.add_argument("--user", default="", help="属主用户 id（必填于实跑）/ Owner user id")
    parser.add_argument("--effort", default="high", choices=["medium", "high", "max"],
                        help="并行臂投入度（并发由投影）/ Parallel-arm effort (concurrency projected)")
    parser.add_argument("--query", default="这个区域这几路画面里有没有异常？请逐路声明覆盖。",
                        help="区域问题 / Region question")
    parser.add_argument("--lang", default="zh", choices=["zh", "en"])
    parser.add_argument("--serial-compare", action="store_true",
                        help="加跑 medium 串行对照臂 / Also run the medium serial comparison arm")
    parser.add_argument("--min-sources", type=int, default=MIN_SOURCES,
                        help="最少路数（默认 4）/ Minimum sources (default 4)")
    parser.add_argument("--min-long-s", type=float, default=MIN_LONG_S,
                        help="至少一路的最小时长秒（默认 1800）/ Min duration of the longest source (default 1800)")
    parser.add_argument("--out", type=Path, default=None,
                        help="报告输出 JSON（缺省 var/eval/region_baseline_<utc>.json）/ Report output JSON")
    parser.add_argument("--dry-run", action="store_true",
                        help="只预检（READY/BLOCKED），不执行 / Preflight only (READY/BLOCKED), no execution")
    return parser


def _preflight(args: argparse.Namespace, settings: PlatformSettings) -> tuple[dict, list[str]]:
    """只读预检：素材/网关/密钥文件存在性/SDK。不读密钥值、不调模型。"""
    blocked: list[str] = []
    facts: dict = {
        "min_sources": args.min_sources,
        "min_long_s": args.min_long_s,
        "video_ids": list(args.video_ids),
        "durations_s": {},
        "media_present": {},
        "gateway_configured": False,
        "secret_key_file_present": False,
        "sdk_available": False,
        "runtime_mode": "",
        "queue_projection": region_queue_projection(settings),
    }
    if len(args.video_ids) < args.min_sources:
        blocked.append(f"sources_lt_{args.min_sources}: 需要 ≥{args.min_sources} 路 / need >= {args.min_sources} sources")
    db_path = args.db or settings.db_path
    facts["db_path"] = str(db_path)
    db = None
    if not Path(db_path).is_file():
        blocked.append("db_missing: 平台数据库不存在 / platform DB missing")
    else:
        try:
            db = Database(db_path, migrate=False)
        except Exception as exc:  # noqa: BLE001
            blocked.append(f"db_unreadable: {type(exc).__name__}")
    videos: list[dict] = []
    if db is not None and args.video_ids:
        if not args.user:
            blocked.append("user_required: 实跑需指定属主 / --user required for a real run")
        for vid in args.video_ids:
            try:
                video = repo.get_video(db, args.tenant, vid, args.user) if args.user else None
            except Exception:  # noqa: BLE001
                video = None
            if not video:
                blocked.append(f"video_not_found_or_not_owned:{vid}")
                continue
            videos.append(video)
            duration = float(video.get("duration_s") or 0.0)
            facts["durations_s"][vid] = duration
            rel = str(video.get("rel_path") or "")
            present = bool(rel) and (Path(settings.var_dir) / rel).is_file()
            facts["media_present"][vid] = present
            if not present:
                blocked.append(f"media_missing:{vid}")
    if videos:
        if len(videos) < args.min_sources:
            blocked.append(f"owned_sources_lt_{args.min_sources}")
        if not any(float(v.get("duration_s") or 0.0) >= args.min_long_s for v in videos):
            blocked.append(f"no_source_ge_{args.min_long_s:.0f}s: 缺 ≥{args.min_long_s:.0f}s 长路 / no source >= {args.min_long_s:.0f}s")
    # 网关存在性（不打印任何值）：平台网关 env 或库内模型档案任一配置即可。
    gateway_configured = bool(str(getattr(settings, "gateway_base_url", "") or "").strip())
    if db is not None and not gateway_configured:
        try:
            row = db.one("SELECT COUNT(*) AS n FROM model_profiles WHERE base_url IS NOT NULL AND base_url != ''", ())
            gateway_configured = bool(row and (row["n"] if isinstance(row, dict) else row[0]))
        except Exception:  # noqa: BLE001
            gateway_configured = False
    facts["gateway_configured"] = gateway_configured
    if not gateway_configured:
        blocked.append("gateway_missing: 未配置模型网关 / model gateway not configured")
    facts["secret_key_file_present"] = Path(settings.secret_key_path).is_file()
    if not facts["secret_key_file_present"]:
        blocked.append("secret_key_file_missing: 缺 var/secret.key（只查存在性，不读值）/ secret key file missing (existence only)")
    try:
        from panoptes.agent.agent_runtime import PanoptesAgentRuntime
        runtime = PanoptesAgentRuntime(settings)
        facts["runtime_mode"] = str(getattr(runtime, "mode", ""))
        facts["sdk_available"] = bool(runtime.harness.ensure_sdk())
        if not facts["sdk_available"]:
            facts["sdk_import_error"] = str(getattr(runtime, "import_error", ""))[:240]
        if facts["runtime_mode"] == "off":
            blocked.append("runtime_off: PANOPTES_AGENT_RUNTIME=off")
        elif not facts["sdk_available"]:
            blocked.append("sdk_unavailable: ReAct SDK 不可用 / ReAct SDK unavailable")
    except Exception as exc:  # noqa: BLE001
        blocked.append(f"runtime_unavailable: {type(exc).__name__}")
    facts["videos"] = videos
    return facts, blocked


def _arm_report(result: dict, *, effort: str, wall_s: float, cpu_s: float) -> dict:
    """单臂建账：全部来自本轮实测/既有账本，未知保持 null。"""
    account = result.get("region_cost_account") or {}
    scheduling = result.get("scheduling") or {}
    projection = result.get("region_effort_projection") or {}
    coverage_rows = []
    for child in result.get("children") or []:
        coverage_rows.append({
            "source_id": child.get("video_id"),
            "status": child.get("status"),
            "coverage": child.get("coverage") or {},
        })
    fusion = result.get("region_fusion") or {}
    return {
        "effort": effort,
        "provisional": True,
        "status": result.get("status"),
        "wall_s": round(wall_s, 3),
        "cpu_s": round(cpu_s, 3),
        "parallel_cap_projected": scheduling.get("parallel_cap"),
        "peak_concurrency_observed": scheduling.get("peak_concurrency"),
        "queue": scheduling.get("queue") or [],
        "cost_account": account,
        "per_source_coverage": coverage_rows,
        "region_wall_projection_s": projection.get("region_wall_projection_s"),
        "serial_wall_projection_s": (projection.get("totals") or {}).get("serial_wall_s"),
        "wall_within_projection": (
            None if projection.get("region_wall_projection_s") is None
            else wall_s <= float(projection["region_wall_projection_s"])),
        "region_fusion": {
            "fused_event_count": fusion.get("fused_event_count"),
            "model_calls": fusion.get("model_calls"),
            "measurement_artifacts": fusion.get("measurement_artifacts"),
        },
        "children_failed": [c.get("video_id") for c in result.get("children") or []
                            if c.get("status") == "failed"],
    }


def _run_arm(args: argparse.Namespace, settings: PlatformSettings, db: Database,
             videos: list[dict], *, effort: str) -> dict:
    from panoptes.agent import multi_video
    from panoptes.agent.agent_runtime import PanoptesAgentRuntime
    from panoptes.platform.secrets import SecretBox

    runtime = PanoptesAgentRuntime(settings)
    box = SecretBox(settings.secret_key_path)
    child_runner = multi_video.runtime_child_runner(
        runtime, db, settings, box,
        tenant_id=args.tenant, user_id=args.user, conversation_id="",
        profile_id="", lang=args.lang, query=args.query, tier="standard")
    inv_id = f"inv_region_baseline_{effort}_{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}"
    wall_start = time.monotonic()
    cpu_start = time.process_time()
    result = investigation.investigate(
        db, settings, tenant_id=args.tenant, user_id=args.user,
        video_ids=[str(v["id"]) for v in videos], videos=videos,
        query=args.query, lang=args.lang,
        run_child=child_runner, executor_name=investigation.EXECUTOR_AGENT_LOOP,
        effort=effort, investigation_id=inv_id)
    wall_s = time.monotonic() - wall_start
    cpu_s = time.process_time() - cpu_start
    report = _arm_report(result, effort=effort, wall_s=wall_s, cpu_s=cpu_s)
    report["investigation_id"] = inv_id
    return report


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    settings = PlatformSettings()
    facts, blocked = _preflight(args, settings)
    videos = facts.pop("videos", [])
    report: dict = {
        "schema_version": "region-baseline@1",
        "feature": "055-region-multisource-investigation",
        "task": "T030 (script) / T031 (real run, integrator)",
        "provisional": True,
        "quality_conclusion": None,
        "real_model_run": False,
        "preflight": facts,
        "blocked_reasons": blocked,
        "note_zh": ("所有指标 provisional；无独立多机位 GT，不作准确率/召回宣称。"
                    "串行对照臂为 medium 投影（并发=1），与并行臂预算不同，提速比仅供参考。"),
        "note_en": ("All metrics provisional; no independent multi-camera GT, no accuracy/recall "
                    "claims. The serial arm uses the medium projection (concurrency=1) with a "
                    "different budget; speedup is indicative only."),
    }
    if blocked:
        report["status"] = "BLOCKED"
        out = args.out
        if out is not None:
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
            report["report_path"] = str(out)
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 2
    report["status"] = "READY"
    if args.dry_run:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    db = Database(args.db or settings.db_path, migrate=False)
    arms: dict[str, dict] = {}
    parallel_arm = _run_arm(args, settings, db, videos, effort=args.effort)
    arms["parallel"] = parallel_arm
    report["real_model_run"] = True
    if args.serial_compare:
        arms["serial"] = _run_arm(args, settings, db, videos, effort="medium")
        serial_wall = arms["serial"].get("wall_s")
        parallel_wall = parallel_arm.get("wall_s")
        report["speedup_vs_serial"] = (
            round(serial_wall / parallel_wall, 3)
            if serial_wall and parallel_wall and parallel_wall > 0 else None)
        report["speedup_provisional"] = True
    report["arms"] = arms
    report["status"] = "COMPLETE"
    out = args.out or (Path(settings.var_dir) / "eval" /
                       f"region_baseline_{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    report["report_path"] = str(out)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
