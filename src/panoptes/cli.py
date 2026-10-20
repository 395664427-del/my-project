"""CLI 入口（FR-054；契约见 specs/001-pipeline-engine/contracts/cli.md）。

约定：
- **stdout** 输出运行摘要（人类可读）；最后一行是 `#PANOPTES_SUMMARY ` 前缀的 JSON，
  便于流水线抓取；
- **stderr** 输出错误与警告；
- 退出码区分失败原因（见 orchestrator 的 EXIT_* 常量）——**不可解码、预算耗尽、
  全部解析失败**必须能被脚本分辨，不能都退成 1。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .config import RunConfig
from .i18n import strings as i18n

EXIT_USAGE = 1


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="panoptes",
        description="九问百目 · Jiuwen Panoptes —— 视频异常事件深析引擎（Opsis P0-P6）",
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("analyze", help="分析一段视频：事件 JSON + AR 标注视频 + 证据链报告")
    a.add_argument("video", help="视频文件路径")
    a.add_argument("--concern", default="", help="自然语言关切（作为加权因子注入，不替换系统提示词）")
    a.add_argument("--pack", default="traffic", help="场景包 id（默认 traffic）")
    a.add_argument("--pack-path", default=None, help="自定义场景包文件（YAML/JSON）")
    a.add_argument("--budget-calls", type=int, default=None, help="调用次数上限（默认按每分钟视频口径 + 短片下限）")
    a.add_argument("--budget-tokens", type=int, default=None, help="输入 token 上限")
    a.add_argument("--min-call-budget", type=int, default=None, help="短片调用额度下限")
    a.add_argument("--out", default="runs", help="产物目录（默认 runs/）")
    a.add_argument("--lang", choices=["zh", "en"], default="zh", help="报告语言")
    a.add_argument("--strictness", choices=["normal", "strict"], default="normal")
    a.add_argument("--concurrency", type=int, default=None, help="并发调用数（默认 3）")
    a.add_argument("--cache-dir", default=None, help="缓存目录（默认 .eval-cache/）")
    a.add_argument("--no-cache", action="store_true", help="禁用缓存读取（仍会写入）")
    a.add_argument("--no-l0", action="store_true", help="关闭 L0 免费信号（仅用于对照基线实验）")
    a.add_argument("--no-dedup", action="store_true", help="关闭 SSIM 关键帧去冗（对照实验用）")
    a.add_argument("--fast-frames", action="store_true", help="用估算帧数代替精确解码计数（更快，但时间基准精度下降）")
    a.add_argument("--fast-model", default=None, help="快通道模型名（平台按用户/系统配置注入；不得硬编码进业务代码）")
    a.add_argument("--strong-model", default=None, help="强通道模型名（同上）")
    a.add_argument("--progress-file", default=None, help="阶段进度落点（JSONL：{stage,state,ts}），平台用它显示「当前阶段」")
    a.add_argument("--call-log", default=None, help="逐笔模型调用台账（JSONL）；平台用它展示每笔 token，失败任务也保留")
    a.add_argument("--agent-log", default=None, help="agent 运行记录（JSONL）；平台导入 agent_runs/steps/decisions")
    a.add_argument("--agent-decisions", choices=["auto", "off"], default="auto",
                   help="Opsis P2 阶段内裁决：auto=有凭证/SDK 时走 harness，失败回退规则；off=强制规则")
    a.add_argument("--pack-overrides", default=None, help="租户级场景包收紧（JSON 文件或内联 JSON）：{enabled_types,thresholds}")
    a.add_argument("--quiet", action="store_true")

    sub.add_parser("packs", help="列出内置场景包")
    sub.add_parser("audit", help="双语缺翻检测（宪法 Principle IV 的可执行证明）")
    sub.add_parser("doctor", help="环境自检：外部依赖、凭证、场景包")

    s = sub.add_parser(
        "scan",
        help="扫描分析（P0+L0，零 token、不读凭证）：先给免费信号全景与观影包",
    )
    s.add_argument("video", help="视频文件路径")
    s.add_argument("--pack", default="traffic", help="场景包 id（默认 traffic）")
    s.add_argument("--pack-path", default=None, help="自定义场景包文件（YAML/JSON）")
    s.add_argument("--out", default="runs", help="产物目录（默认 runs/）")
    s.add_argument("--lang", choices=["zh", "en"], default="zh", help="产物语言")
    s.add_argument("--video-uri", default="", help="写入观影包的可播放地址（默认为视频路径）")
    s.add_argument("--fast-frames", action="store_true", help="用估算帧数代替精确解码计数")
    s.add_argument("--progress-file", default=None, help="阶段进度落点（JSONL）")
    s.add_argument("--pack-overrides", default=None, help="租户级场景包收紧（JSON 文件或内联 JSON）")
    s.add_argument("--quiet", action="store_true")

    return p


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    if args.cmd == "packs":
        return _cmd_packs()
    if args.cmd == "audit":
        return _cmd_audit()
    if args.cmd == "doctor":
        return _cmd_doctor()
    if args.cmd == "analyze":
        return _cmd_analyze(args)
    if args.cmd == "scan":
        return _cmd_scan(args)
    return EXIT_USAGE


# ---------------------------------------------------------------------------
def _load_pack_overrides(raw: str | None) -> dict:
    """读租户级场景包收紧配置（文件路径或内联 JSON）；读不懂就明确失败。"""
    if not raw:
        return {}
    text = raw
    p = Path(raw)
    if p.is_file():
        text = p.read_text(encoding="utf-8")
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise SystemExit(f"--pack-overrides 不是合法 JSON：{exc}")
    if not isinstance(data, dict):
        raise SystemExit("--pack-overrides 必须是 JSON 对象")
    return data


def _cmd_analyze(args) -> int:
    from .pipeline.orchestrator import run_analysis

    cfg = RunConfig(
        out_dir=Path(args.out),
        lang=args.lang,
        pack=args.pack,
        concern=args.concern,
        strictness=args.strictness,
        disable_l0=args.no_l0,
        ssim_dedup=not args.no_dedup,
    )
    if args.budget_calls is not None:
        # 显式指定上限时，禁用短片下限（用户口径优先）
        cfg.min_call_budget = args.budget_calls
        cfg.max_calls_per_minute = args.budget_calls
    if args.budget_tokens is not None:
        cfg.max_input_tokens_per_minute = args.budget_tokens
    if args.min_call_budget is not None:
        cfg.min_call_budget = args.min_call_budget
    if args.concurrency is not None:
        cfg.concurrency = max(1, args.concurrency)
    if args.cache_dir:
        cfg.cache_dir = Path(args.cache_dir)
    if args.pack_path:
        cfg.scenario_pack_path = Path(args.pack_path)
    # 模型名与进度落点：平台注入的运营面参数，不改变引擎默认行为
    if args.fast_model:
        cfg.fast_model = args.fast_model
    if args.strong_model:
        cfg.strong_model = args.strong_model
    if args.progress_file:
        cfg.progress_path = Path(args.progress_file)
    if args.call_log:
        cfg.call_log_path = Path(args.call_log)
    if getattr(args, "agent_log", None):
        cfg.agent_log_path = Path(args.agent_log)
    cfg.agent_decisions = getattr(args, "agent_decisions", "auto") or "auto"
    cfg.pack_overrides = _load_pack_overrides(args.pack_overrides)

    print(f"▶ {i18n.t('cli.analyzing', cfg.lang)}: {args.video}")
    result = run_analysis(args.video, cfg, count_frames=not args.fast_frames)

    for note in result.notes:
        if not args.quiet:
            print(f"  · {note}")
    for w in result.warnings:
        print(f"  ⚠️ {w}", file=sys.stderr)

    if result.report is not None:
        r = result.report
        n_rep = len(r.reportable_events)
        print(f"✔ {i18n.t('cli.done', cfg.lang)}")
        print(f"  {i18n.t('cli.out_dir', cfg.lang)}: {result.out_dir}")
        print(f"  {i18n.t('cli.events_found', cfg.lang)}: {len(result.events)}"
              f"（进正文 {n_rep}、仅在局限中登记 {len(result.events) - n_rep}）")
        print(f"  {i18n.t('cost.calls', cfg.lang)}: {r.ledger.calls}/{r.ledger.call_budget}"
              f"  |  {i18n.t('cost.input_tokens', cfg.lang)}: {r.ledger.input_tokens}/{r.ledger.token_budget}")
        if r.ledger.degradations:
            print(f"  {i18n.t('cost.degradations', cfg.lang)}: {len(r.ledger.degradations)} 次"
                  f"（详见报告参数与成本章节）")
        for e in r.reportable_events:
            print(f"    - {e.event_id} {i18n.event_type_name(e.type.value, cfg.lang)} "
                  f"{e.t_start:.1f}-{e.t_end:.1f}s "
                  f"[{i18n.state_name(e.state.value, cfg.lang)}] conf={e.confidence:.2f}")
        for e in r.non_reportable_events:
            print(f"    - {e.event_id} （证据不完整，仅在报告「已知局限」中登记）")
        print("  产物: events.json / video_annotated.mp4 / contact_sheet.jpg / "
              "report.md / report.html / run_log.json")

    summary = {
        "exit_code": result.exit_code,
        "out_dir": str(result.out_dir),
        "events": len(result.events),
        "reportable": len(result.report.reportable_events) if result.report else 0,
        "calls": result.report.ledger.calls if result.report else 0,
        "degradations": len(result.report.ledger.degradations) if result.report else 0,
        "error": result.error,
    }
    print("#PANOPTES_SUMMARY " + json.dumps(summary, ensure_ascii=False))

    if result.error:
        print(f"✘ {result.error}", file=sys.stderr)
    return result.exit_code


def _cmd_scan(args) -> int:
    """扫描分析：零 token 的 P0+L0，产出观影包（模型层如实标 pending）。"""
    from .pipeline.scan import run_scan

    cfg = RunConfig(out_dir=Path(args.out), lang=args.lang, pack=args.pack)
    if args.pack_path:
        cfg.scenario_pack_path = Path(args.pack_path)
    if args.progress_file:
        cfg.progress_path = Path(args.progress_file)
    cfg.pack_overrides = _load_pack_overrides(args.pack_overrides)

    print(f"▶ 扫描分析（免费信号，零 token）: {args.video}")
    result = run_scan(
        args.video,
        cfg,
        count_frames=not args.fast_frames,
        video_uri=args.video_uri,
    )

    for note in result.notes:
        if not args.quiet:
            print(f"  · {note}")
    for w in result.warnings:
        print(f"  ⚠️ {w}", file=sys.stderr)

    summary = {
        "cmd": "scan",
        "exit_code": result.exit_code,
        "out_dir": str(result.out_dir),
        "package": str(result.package_path) if result.package_path else None,
        "spikes": len(result.l0.spikes) if result.l0 else 0,
        "coverage_s": result.l0.coverage_s if result.l0 else 0.0,
        "l0_seconds": round(result.l0_seconds, 3),
        "calls": 0,
        "error": result.error,
    }
    if result.profile is not None and result.l0 is not None:
        print("✔ 扫描完成（未调用任何模型）")
        print(f"  覆盖: {result.l0.coverage_s:.1f}s / {result.profile.duration_s:.1f}s"
              f"  |  突变时刻: {len(result.l0.spikes)} 个")
        for s in sorted(result.l0.spikes, key=lambda x: -x.strength)[:5]:
            print(f"    - t={s.t_s:7.2f}s  帧 {s.frame_index:<6d} 强度 z={s.strength:.2f}")
        print(f"  观影包: {result.package_path}")
    elif result.error:
        print(f"✘ {result.error}", file=sys.stderr)

    print("#PANOPTES_SUMMARY " + json.dumps(summary, ensure_ascii=False))
    return result.exit_code


def _cmd_packs() -> int:
    from .scenario import loader

    for name in loader.available():
        try:
            p = loader.load(name)
            ids = ", ".join(e.id for e in p.event_types)
            print(f"{name}@{p.version}  {p.name_zh} / {p.name_en}")
            print(f"   事件类型（{len(p.event_types)}）：{ids}")
            print(f"   免费信号（{len(p.free_signals)}）：{', '.join(s.id for s in p.free_signals)}")
            print(f"   提示词：{p.prompts}")
            print(f"   GT 回归集：{p.gt_ref}")
        except Exception as exc:
            print(f"{name}  ⚠️ 加载失败：{exc}", file=sys.stderr)
            return EXIT_USAGE
    return 0


def _cmd_audit() -> int:
    """双语缺翻检测（SC-009 的可执行证明）。"""
    from .i18n import strings
    from .scenario import loader

    result = strings.audit_coverage()
    print(f"i18n 缺翻检测：检查 {result['total']} 项，缺失 {len(result['missing'])} 项")
    for kind, key, lang in result["missing"]:
        print(f"  ✘ [{kind}] {key} 缺 {lang}")

    print()
    total_events = 0
    missing_events = 0
    for name in loader.available():
        pack = loader.load(name)
        for spec in pack.event_types:
            total_events += 1
            for field_name, value in (
                ("name_zh", spec.name_zh), ("name_en", spec.name_en),
                ("guidance_zh", spec.guidance_zh), ("guidance_en", spec.guidance_en),
            ):
                if not (value or "").strip():
                    missing_events += 1
                    print(f"  ✘ [pack:{name}] {spec.id}.{field_name} 缺失")
    print(f"场景包双语字段：检查 {total_events * 4} 项，缺失 {missing_events} 项")
    ok = result["ok"] and missing_events == 0
    print()
    print("✔ 双语完备（缺翻数 = 0）" if ok else "✘ 存在缺翻")
    return 0 if ok else EXIT_USAGE


def _cmd_doctor() -> int:
    import shutil

    problems = 0
    # 外部依赖
    for exe in ("ffmpeg", "ffprobe"):
        path = shutil.which(exe)
        print(f"{'✔' if path else '✘'} {exe}: {path or '未找到'}")
        problems += 0 if path else 1
    # Python 依赖
    for mod in ("cv2", "numpy", "PIL", "requests", "pydantic", "yaml", "jsonschema"):
        try:
            __import__(mod)
            print(f"✔ {mod}")
        except ImportError:
            print(f"✘ {mod}: 未安装")
            problems += 1
    # 凭证（不打印内容）
    from .llm.credentials import CredentialError, get_gateway

    try:
        gw = get_gateway()
        print(f"✔ 模型网关：{gw.base_url}（来源 {gw.source}；凭证不显示）")
    except CredentialError as exc:
        print(f"✘ 模型网关：{exc}")
        problems += 1
    # 场景包
    from .scenario import loader

    for name in loader.available():
        try:
            p = loader.load(name)
            print(f"✔ 场景包 {name}@{p.version}")
        except Exception as exc:
            print(f"✘ 场景包 {name}: {exc}")
            problems += 1
    # 双语
    from .i18n import strings

    au = strings.audit_coverage()
    print(f"{'✔' if au['ok'] else '✘'} 双语完备性：{au['total']} 项，缺失 {len(au['missing'])}")
    problems += 0 if au["ok"] else 1

    print()
    print("环境就绪" if problems == 0 else f"存在 {problems} 个问题")
    return 0 if problems == 0 else EXIT_USAGE


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
