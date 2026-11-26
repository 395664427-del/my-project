#!/usr/bin/env python3
"""`probe` - reusable automated probe harness for the video agent platform.

Typical flow (see docs/probe-suite/RUNBOOK.md):

    # 0. 从目录起草 suite（离线，不需要服务）
    .venv/bin/python scripts/probe.py init --dir /path/to/clips --out /tmp/suite.json

    # 1. 把文件名解析成平台 video_id（必要时 --ingest 上传）
    .venv/bin/python scripts/probe.py resolve --suite /tmp/suite.json --ingest

    # 2. 起飞前自检（服务/鉴权/视频/prompt/可选 doctor）
    .venv/bin/python scripts/probe.py preflight --suite /tmp/suite.json --doctor

    # 3. 跑全量（默认串行；--repeat 2 做稳定性）
    .venv/bin/python scripts/probe.py run --suite /tmp/suite.json \
        --repeat 2 --max-minutes 240

    # 4. 与历史批次对比
    .venv/bin/python scripts/probe.py compare \
        --baseline var/hard/runs --new var/probe/run-x --suite /tmp/suite.json
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from dataclasses import replace
from pathlib import Path
from urllib.parse import urlparse

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from probe_suite import compare, report, runner, selftest, service  # noqa: E402
from probe_suite.client import ApiError, Client  # noqa: E402
from probe_suite.suite import Suite, SuiteError, load_sidecar  # noqa: E402

VIDEO_EXT = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".ts", ".flv", ".mpg", ".mpeg"}


def _load(path: str) -> Suite:
    try:
        return Suite.load(path)
    except SuiteError as exc:
        print(f"[suite] {exc}", file=sys.stderr)
        raise SystemExit(2)


def _repo_root(args: argparse.Namespace) -> Path:
    raw = getattr(args, "repo_root", "") or os.environ.get("PANOPTES_REPO_ROOT", "")
    return Path(raw).expanduser().resolve() if raw else Path.cwd()


def _base_url(suite: Suite | None, override: str = "") -> str:
    """--base-url > PANOPTES_BASE_URL > suite.platform.base_url.

    The env var wins over the suite on purpose: the same suite (with a localhost
    default) can be pointed at a cloud deployment without editing it.
    """
    if override:
        return override.rstrip("/")
    env = os.environ.get("PANOPTES_BASE_URL", "").strip()
    if env:
        return env.rstrip("/")
    return suite.platform.base_url if suite else "http://127.0.0.1:18898"


def _ensure_service(args: argparse.Namespace, suite: Suite | None) -> None:
    if not getattr(args, "ensure_service", False):
        return
    try:
        info = service.ensure_service(
            _base_url(suite, getattr(args, "base_url", "") or ""),
            allowed_hosts=getattr(args, "allowed_hosts", "") or "",
            repo_root=_repo_root(args))
    except RuntimeError as exc:
        print(f"[service] {exc}", file=sys.stderr)
        raise SystemExit(2) from exc
    if info.get("started"):
        print(f"[service] 已启动 pid={info['pid']} log={info['log']}")
    else:
        print("[service] 已在运行（未重启，避免打断在飞轮次）")


def _client(suite: Suite, args: argparse.Namespace | None = None) -> Client:
    platform = replace(suite.platform,
                       base_url=_base_url(suite, getattr(args, "base_url", "") if args else ""))
    try:
        return Client(platform, repo_root=_repo_root(args) if args else Path.cwd())
    except ApiError as exc:
        print(f"[auth] {exc}", file=sys.stderr)
        raise SystemExit(2)


# ---------------------------------------------------------------------------
# init
# ---------------------------------------------------------------------------
def _slug(name: str) -> str:
    slug = re.sub(r"[^0-9a-zA-Z\u4e00-\u9fff]+", "_", name).strip("_").lower()
    return slug or "case"


def cmd_init(args: argparse.Namespace) -> int:
    root = Path(args.dir).expanduser().resolve()
    if not root.is_dir():
        print(f"[init] 目录不存在: {root}", file=sys.stderr)
        return 2
    files = sorted(p for p in root.rglob("*")
                   if p.is_file() and p.suffix.lower() in VIDEO_EXT)
    if not files:
        print(f"[init] {root} 下没有视频文件（{', '.join(sorted(VIDEO_EXT))}）", file=sys.stderr)
        return 2
    if args.limit:
        files = files[:args.limit]
    cases = []
    seen: set[str] = set()
    for path in files:
        base = _slug(path.stem)
        cid = base
        n = 2
        while cid in seen:
            cid = f"{base}_{n}"
            n += 1
        seen.add(cid)
        cases.append({
            "id": cid,
            "scenario": base,
            "video": str(path.relative_to(root)) if args.relative else str(path),
            "prompts": {"zh": args.prompt_zh, "en": args.prompt_en},
        })
    suite = {
        "schema": "probe-suite/1",
        "name": args.name or root.name,
        "requirements": "",
        "platform": {"base_url": args.base_url},
        "protocol": {
            "effort": args.effort, "mode": args.mode, "langs": args.langs,
            "respond_async": True, "timeout_s": args.timeout, "poll_s": 5,
        },
        "dataset": {"dir": str(root), "ingest": False},
        "prompts_dir": "",
        "out_dir": args.out_dir or f"var/probe/{args.name or root.name}",
        "cases": cases,
    }
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(suite, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"[init] 写出 {out}：{len(cases)} 个视频，语言 {','.join(args.langs)}")
    if not (args.prompt_zh or args.prompt_en):
        missing = [lang for lang in args.langs if not getattr(args, f"prompt_{lang}")]
        print(f"[init] 还没填 {'/'.join(missing)} prompt：给每个 case 的 prompts 填问题文本")
        print("[init]        （值可以是文件路径，也可以是整段内联文本；也可用 --prompt-zh/--prompt-en 统一填）")
    print(f"[init] 然后跑：probe resolve --suite {out}")
    print(f"[init]          probe preflight --suite {out} --doctor --ensure-service")
    print(f"[init]          probe run --suite {out}")
    return 0


# ---------------------------------------------------------------------------
# resolve / preflight / plan
# ---------------------------------------------------------------------------
def cmd_resolve(args: argparse.Namespace) -> int:
    suite = _load(args.suite)
    mapping = load_sidecar(suite)
    try:
        mapping = runner.resolve_videos(suite, _client(suite, args), ingest=args.ingest)
    except RuntimeError as exc:
        print(f"[resolve] {exc}", file=sys.stderr)
        return 1
    print(f"[resolve] {len(mapping)} 个 case 已解析：")
    for case in suite.cases:
        print(f"  {case.id:24s} {case.video or '-':40s} -> {mapping.get(case.id,'?')}")
    print(f"[resolve] 写回 {suite.path.with_suffix('.resolved.json')}")
    return 0


def cmd_preflight(args: argparse.Namespace) -> int:
    suite = _load(args.suite)
    _ensure_service(args, suite)
    client = _client(suite, args)
    try:
        mapping = runner.resolve_videos(suite, client, ingest=args.ingest)
    except RuntimeError as exc:
        print(f"[preflight] {exc}", file=sys.stderr)
        return 1
    result = runner.preflight(
        suite, client, mapping, doctor=args.doctor,
        db_path=runner.resolve_db_path(suite, args.db, _repo_root(args)),
        repo_root=_repo_root(args))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if not result.get("ok"):
        print("[preflight] 未通过：服务/鉴权/视频/doctor 至少一项不满足", file=sys.stderr)
        return 1
    video_total = sum(len(per_lang) for per_lang in mapping.values())
    print(f"[preflight] ok · auth={result['auth_source']} · "
          f"{len(mapping)} 个 case / {video_total} 个视频 · {len(result['prompts'])} 条 prompt")
    return 0


def cmd_plan(args: argparse.Namespace) -> int:
    suite = _load(args.suite)
    mapping = suite.resolved_video_ids(load_sidecar(suite))
    rows = []
    for case in suite.cases:
        vid = ", ".join(f"{lang}:{v}" for lang, v in (mapping.get(case.id) or {}).items())
        rows.append({
            "case": case.id,
            "video": case.video,
            "video_id": vid,
            "prompts": {lang: case.prompt_hashes.get(lang) for lang in suite.protocol.langs},
            "langs": list(case.prompt_texts.keys()),
        })
    payload = {"suite": suite.name, "out_dir": suite.out_dir,
               "protocol": suite.protocol.to_dict(),
               "requirements": suite.requirements, "cases": rows}
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    missing = [r["case"] for r in rows if not r["video_id"]]
    if missing:
        print(f"[plan] 还有 {len(missing)} 个 case 没有 video_id：{', '.join(missing)}",
              file=sys.stderr)
        return 1
    print(f"[plan] {len(rows)} 个 case × {len(suite.protocol.langs)} 语言 "
          f"= {len(rows)*len(suite.protocol.langs)} 次运行")
    return 0


# ---------------------------------------------------------------------------
# run / collect / audit / compare
# ---------------------------------------------------------------------------
def cmd_run(args: argparse.Namespace) -> int:
    suite = _load(args.suite)
    _ensure_service(args, suite)
    client = _client(suite, args)
    try:
        mapping = runner.resolve_videos(suite, client, ingest=args.ingest)
    except RuntimeError as exc:
        print(f"[run] {exc}", file=sys.stderr)
        return 2
    out_dir = Path(args.out or suite.out_dir or "var/probe/run")
    try:
        return runner.run_suite(
            suite, client, mapping, out_dir=out_dir,
            case_ids=args.case or None, langs=args.lang or None,
            repeat=max(1, args.repeat), resume=not args.no_resume,
            max_minutes=args.max_minutes, fail_fast=args.fail_fast,
            canary_timeout_s=args.canary_timeout,
            db_override=args.db, repo_root=_repo_root(args))
    except RuntimeError as exc:  # lock contention etc.
        print(f"[run] {exc}", file=sys.stderr)
        return 2


def cmd_collect(args: argparse.Namespace) -> int:
    suite = _load(args.suite) if args.suite else None
    run_dir = Path(args.run)
    if not run_dir.is_dir():
        print(f"[collect] 目录不存在: {run_dir}", file=sys.stderr)
        return 2
    summary = runner.collect(run_dir, suite=suite)
    print(report.render_audit(run_dir=str(run_dir), rows=summary["cases"]))
    return 0


def cmd_audit(args: argparse.Namespace) -> int:
    suite = _load(args.suite) if args.suite else None
    run_dir = Path(args.run)
    if not run_dir.is_dir():
        print(f"[audit] 目录不存在: {run_dir}", file=sys.stderr)
        return 2
    rows = runner.rows_for(run_dir, suite=suite)
    if not rows:
        print(f"[audit] {run_dir} 里没有可识别的用例产物", file=sys.stderr)
        return 2
    text = report.render_audit(run_dir=str(run_dir), rows=rows)
    if args.write:
        out = run_dir / "AUDIT.md"
        out.write_text(text, encoding="utf-8")
        print(f"[audit] 写出 {out}")
    print(text)
    blockers = report.blockers(rows)
    return 1 if blockers and args.strict else 0


def cmd_compare(args: argparse.Namespace) -> int:
    suite = _load(args.suite) if args.suite else None
    for label, raw in (("baseline", args.baseline), ("new", args.new)):
        if not Path(raw).is_dir():
            print(f"[compare] {label} 目录不存在: {raw}", file=sys.stderr)
            return 2
    result = compare.compare(args.baseline, args.new, suite=suite, out=args.out)
    s = result["summary"]
    for row in result["rows"]:
        base = row.get("base") or {}
        new = row.get("new") or {}
        print(f"{row['key']:24s} base={str(base.get('wait_s','-')):>7}s "
              f"{str(base.get('status') or '-'):10s} -> "
              f"new={str(new.get('wait_s','-')):>7}s {str(new.get('status') or '-'):10s}")
    print(f"[compare] {s['base_present']}/{s['cases']} 基线可比 · "
          f"新批 blocker {s['base_blockers']}→{s['new_blockers']} · "
          f"总墙钟 {s['base_wait_s']}s→{s['new_wait_s']}s")
    if s["not_comparable"]:
        print(f"[compare] prompt 不可比：{', '.join(s['not_comparable'])}", file=sys.stderr)
    print(f"[compare] 写出 {result['diff_md']} / {result['diff_json']}")
    return 0


# ---------------------------------------------------------------------------
# selftest
# ---------------------------------------------------------------------------
def cmd_selftest(_args: argparse.Namespace) -> int:
    return selftest.main()


# ---------------------------------------------------------------------------
# service lifecycle
# ---------------------------------------------------------------------------
def cmd_service(args: argparse.Namespace) -> int:
    suite = _load(args.suite) if args.suite else None
    base = _base_url(suite, args.base_url)
    port = urlparse(base).port or 18898
    current = service.health(base)
    if args.action == "status":
        payload = {"base_url": base, "port": port,
                   "healthy": current is not None,
                   "health": current,
                   "managed_pid": service._read_pid(service.pidfile_for(port))}
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0 if current is not None else 1
    if args.action == "start":
        try:
            info = service.ensure_service(base, allowed_hosts=args.allowed_hosts,
                                          repo_root=_repo_root(args))
        except RuntimeError as exc:
            print(f"[service] {exc}", file=sys.stderr)
            return 2
        print(json.dumps(info, ensure_ascii=False, indent=2))
        return 0
    if args.action == "restart":
        if not args.yes:
            print("[service] restart 会打断在飞轮次，必须显式 --yes", file=sys.stderr)
            return 2
        service.assert_no_active_runs()
        stopped = service.stop_service(port)
        try:
            info = service.ensure_service(base, allowed_hosts=args.allowed_hosts,
                                          timeout_s=args.timeout,
                                          repo_root=_repo_root(args))
        except RuntimeError as exc:
            print(f"[service] {exc}", file=sys.stderr)
            return 2
        print(json.dumps({"stopped": stopped, "started": info},
                         ensure_ascii=False, indent=2))
        return 0
    if args.action == "stop":
        if not args.yes:
            print("[service] stop 必须显式 --yes", file=sys.stderr)
            return 2
        service.assert_no_active_runs()
        print(json.dumps(service.stop_service(port), ensure_ascii=False, indent=2))
        return 0
    return 2


# ---------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="probe", description="自动化视频探针测试台")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("init", help="从视频目录起草 suite JSON")
    p.add_argument("--dir", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--name", default="")
    p.add_argument("--base-url", default="http://127.0.0.1:18898")
    p.add_argument("--langs", nargs="+", default=["zh", "en"], choices=["zh", "en"])
    p.add_argument("--effort", default="high")
    p.add_argument("--mode", default="auto")
    p.add_argument("--timeout", type=int, default=2400)
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--relative", action="store_true", help="video 字段写相对路径")
    p.add_argument("--prompt-zh", default="", help="中文问题（内联文本或文件路径），填给所有 case")
    p.add_argument("--prompt-en", default="", help="英文问题（内联文本或文件路径），填给所有 case")
    p.add_argument("--out-dir", default="", help="批次产物目录（默认 var/probe/<name>）")
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("resolve", help="把视频文件名解析/上传成平台 video_id")
    p.add_argument("--suite", required=True)
    p.add_argument("--ingest", action="store_true", help="库里没有就上传")
    p.add_argument("--base-url", default="")
    p.add_argument("--repo-root", default="")
    p.set_defaults(func=cmd_resolve)

    p = sub.add_parser("preflight", help="起飞前自检")
    p.add_argument("--suite", required=True)
    p.add_argument("--ingest", action="store_true")
    p.add_argument("--doctor", action="store_true", help="额外跑 panoptes doctor agent")
    p.add_argument("--ensure-service", action="store_true", help="服务没起就先拉起")
    p.add_argument("--allowed-hosts", default="", help="PANOPTES_MODEL_URL_ALLOWED_HOSTS")
    p.add_argument("--base-url", default="")
    p.add_argument("--repo-root", default="", help="仓库根（默认 PANOPTES_REPO_ROOT 或 cwd）")
    p.add_argument("--db", default="", help="本地 platform.db（只影响事件计数，可缺省）")
    p.set_defaults(func=cmd_preflight)

    p = sub.add_parser("plan", help="打印展开后的用例矩阵（不联网）")
    p.add_argument("--suite", required=True)
    p.set_defaults(func=cmd_plan)

    p = sub.add_parser("run", help="执行批次")
    p.add_argument("--suite", required=True)
    p.add_argument("--out", default="")
    p.add_argument("--case", action="append", help="只跑指定 case id；可重复")
    p.add_argument("--lang", action="append", choices=["zh", "en"], help="只跑指定语言")
    p.add_argument("--repeat", type=int, default=1)
    p.add_argument("--no-resume", action="store_true")
    p.add_argument("--max-minutes", type=float, default=0)
    p.add_argument("--ingest", action="store_true")
    p.add_argument("--fail-fast", action="store_true")
    p.add_argument("--canary-timeout", type=int, default=1200,
                   help="首个执行的用例超时上限；到点判定平台不健康并中止整批（0=关闭）")
    p.add_argument("--ensure-service", action="store_true", help="服务没起就先拉起")
    p.add_argument("--allowed-hosts", default="", help="PANOPTES_MODEL_URL_ALLOWED_HOSTS")
    p.add_argument("--base-url", default="")
    p.add_argument("--repo-root", default="", help="仓库根（默认 PANOPTES_REPO_ROOT 或 cwd）")
    p.add_argument("--db", default="", help="本地 platform.db（只影响事件计数，可缺省）")
    p.set_defaults(func=cmd_run)

    p = sub.add_parser("collect", help="重算 summary/SUMMARY/AUDIT")
    p.add_argument("--run", required=True)
    p.add_argument("--suite", default="")
    p.set_defaults(func=cmd_collect)

    p = sub.add_parser("audit", help="只跑质量门，不改产物")
    p.add_argument("--run", required=True)
    p.add_argument("--suite", default="")
    p.add_argument("--write", action="store_true", help="把 AUDIT.md 写进 run 目录")
    p.add_argument("--strict", action="store_true", help="有 blocker 时退出码 1")
    p.set_defaults(func=cmd_audit)

    p = sub.add_parser("compare", help="基线 vs 新批对比")
    p.add_argument("--baseline", required=True)
    p.add_argument("--new", required=True)
    p.add_argument("--suite", default="")
    p.add_argument("--out", default="")
    p.set_defaults(func=cmd_compare)

    p = sub.add_parser("selftest", help="离线自检（假平台，不调模型）")
    p.set_defaults(func=cmd_selftest)

    p = sub.add_parser("service", help="本地平台服务生命周期")
    p.add_argument("action", choices=["status", "start", "restart", "stop"])
    p.add_argument("--suite", default="")
    p.add_argument("--base-url", default="")
    p.add_argument("--allowed-hosts", default="")
    p.add_argument("--timeout", type=int, default=120)
    p.add_argument("--yes", action="store_true")
    p.add_argument("--repo-root", default="")
    p.set_defaults(func=cmd_service)

    args = ap.parse_args(argv)
    try:
        return int(args.func(args))
    except SuiteError as exc:
        print(f"[suite] {exc}", file=sys.stderr)
        return 2
    except ApiError as exc:
        print(f"[api] {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("[stop] 中断", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
