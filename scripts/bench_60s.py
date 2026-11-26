#!/usr/bin/env python3
"""SC-016 端到端墙钟基准：同素材同配置跑 N 次取中位数（033 T108）。

**为什么要这个脚本**：SC-016 的原文是"60 秒视频的端到端墙钟时间相对改造前增幅
≤ 30%（基线取同素材同配置 3 次的中位数）"。没有可复跑的测量脚本，这条指标就只能
靠一次性手工掐表，改造前后不可比。

口径（与写入的 markdown 的"口径声明"一节一致）：

- 墙钟 = `time.perf_counter()` 前后差；**不含**服务启动、鉴权、排队、报告渲染；
- 每轮都从共享入口 `panoptes.agent.loop.service.run_once` 新建一次勘查，
  不复用上一轮 state；
- 同素材、同配置连续跑 `--runs` 次（默认 3），SC-016 取**中位数**（不取最快一次）；
- 默认 `--model off`：**不解析模型档案、不访问模型网关**，只测确定性勘查循环
  （没有视觉调用时循环按既有契约如实降级）。要测含模型口径必须显式
  `--model auto`，网关成本由运行者承担。

`--help` 只走 argparse：所有 `panoptes.*` 导入都发生在参数解析之后，
因此帮助信息不会加载模型客户端或网关。

用法：

    .venv/bin/python scripts/bench_60s.py --video v_xxx --runs 3 \
        --db var/platform.db --out docs/upgrade-v2/benchmarks/2026-11.md

没有视频 / 媒体缺失 / 单轮失败时给明确错误并以非零退出，绝不写 0 值摘要。
"""

from __future__ import annotations

import argparse
import json
import platform
import sys
import time
from collections.abc import Sequence
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]


class BenchError(RuntimeError):
    """可预期的基准失败：打印人话并以 `code` 退出，不打印堆栈。"""

    def __init__(self, message: str, *, code: int = 2) -> None:
        super().__init__(message)
        self.code = code


# ---------------------------------------------------------------------------
# 纯函数：统计与渲染（测试直接调用，不依赖 panoptes/DB）
# ---------------------------------------------------------------------------
def _summarize(samples: Sequence[float]) -> dict[str, float | int]:
    """把逐轮墙钟（秒）归总成 SC-016 需要的口径。

    - `median_s`：排序后中间值；偶数取中间两个的算术平均（SC-016 的基线口径）
    - `mean_s`：算术平均（只作参考，不用于 SC-016 判定）
    - `min_s` / `max_s`：最小 / 最大
    - `spread_s`：极差 = max − min
    - `runs`：样本数
    """
    values = [float(sample) for sample in samples]
    if not values:
        raise ValueError("no samples: 至少需要 1 次测量")
    ordered = sorted(values)
    count = len(ordered)
    middle = count // 2
    if count % 2:
        median = ordered[middle]
    else:
        median = (ordered[middle - 1] + ordered[middle]) / 2.0
    return {
        "median_s": median,
        "mean_s": sum(ordered) / count,
        "min_s": ordered[0],
        "max_s": ordered[-1],
        "spread_s": ordered[-1] - ordered[0],
        "runs": count,
    }


def _fmt(value: Any) -> str:
    try:
        return f"{float(value):.3f}"
    except (TypeError, ValueError):
        return "—"


def _pct(value: float) -> str:
    sign = "+" if value >= 0 else ""
    return f"{sign}{value:.1f}%"


def _render_markdown(summary: dict[str, Any], meta: dict[str, Any]) -> str:
    """渲染人读的基准记录。必须同时包含"中位数"与"口径"两部分。"""
    samples = [float(sample) for sample in (meta.get("samples") or [])]
    baseline = meta.get("baseline") or None
    model_mode = str(meta.get("model") or "off")
    plan = meta.get("plan") or {}
    plan_rows = (
        [
            f"| 勘查计划 | mode=`{plan.get('mode') or 'unknown'}` / "
            f"reason=`{plan.get('reason_code') or ''}` |"
        ]
        if plan
        else []
    )
    lines: list[str] = [
        "# 60 秒视频端到端墙钟基准（SC-016 / T108）",
        "",
        "> 由 `scripts/bench_60s.py` 生成。SC-016 首值为 **provisional**；"
        "本文件是观测记录，不是发布结论。",
        "",
        "## 配置",
        "",
        "| 项 | 值 |",
        "| --- | --- |",
        f"| 视频 | `{meta.get('video_id') or 'unknown'}`"
        f"（{_fmt(meta.get('video_duration_s'))} s / {_fmt(meta.get('video_fps'))} fps） |",
        f"| 数据库 | `{meta.get('db') or 'unknown'}` |",
        f"| 勘查配置 | preset=`{meta.get('preset') or 'standard'}` / "
        f"lang=`{meta.get('lang') or 'zh'}` / max_steps={meta.get('max_steps') or 0} |",
        f"| 勘查问题 | {meta.get('question') or '（未记录）'} |",
        *plan_rows,
        f"| 模型口径 | `{model_mode}` |",
        f"| 运行次数 | {summary['runs']} |",
        f"| 运行环境 | host=`{meta.get('host') or 'unknown'}` / "
        f"python=`{meta.get('python') or 'unknown'}` |",
        f"| 生成时间（UTC） | {meta.get('generated_at') or '未记录'} |",
        "",
        "## 结果",
        "",
        "| 指标 | 秒 |",
        "| --- | ---: |",
        f"| 中位数（SC-016 基线口径） | {_fmt(summary['median_s'])} |",
        f"| 均值（仅参考） | {_fmt(summary['mean_s'])} |",
        f"| 最小值 | {_fmt(summary['min_s'])} |",
        f"| 最大值 | {_fmt(summary['max_s'])} |",
        f"| 极差（max − min） | {_fmt(summary['spread_s'])} |",
    ]
    if samples:
        lines += [
            "",
            "逐轮墙钟（秒）：" + " / ".join(_fmt(sample) for sample in samples),
        ]
    lines += ["", "## 改造前后对比（SC-016）", ""]
    if not baseline:
        lines += [
            "- 未提供改造前基线（`--baseline <旧版 summary.json>`）。",
            "- 因此**无法判定** SC-016 的“中位数增幅 ≤ 30%”；"
            "不得把本文件写成“通过”。",
        ]
    else:
        base_median = float(baseline.get("median_s") or 0.0)
        source = str(baseline.get("source") or "unknown")
        lines.append(f"- 改造前基线：`{source}`，中位数 = {_fmt(base_median)} s。")
        if base_median > 0:
            delta = (float(summary["median_s"]) - base_median) / base_median * 100.0
            verdict = "满足（增幅 ≤ 30%）" if delta <= 30.0 else "不满足（增幅 > 30%）"
            lines += [
                f"- 本次中位数：{_fmt(summary['median_s'])} s；增幅 = {_pct(delta)}。",
                f"- 判定：{verdict}。",
            ]
        else:
            lines.append("- 基线中位数为 0，无法计算增幅 → **无法判定**。")
    lines += [
        "",
        "## 口径声明",
        "",
        "- 墙钟 = `time.perf_counter()` 前后差（秒），在**同一进程**内逐轮测量；"
        "不含服务启动、鉴权、排队与报告渲染。",
        "- 每轮都调用共享入口 `panoptes.agent.loop.service.run_once` 新建一次勘查，"
        "不复用上一轮 state。",
        f"- 同素材、同配置连续跑 {summary['runs']} 次；SC-016 取**中位数**"
        "（偶数样本取中间两个的算术平均），不是均值、不是最快一次。",
        "- 极差 = 最大值 − 最小值；均值只作参考，不参与 SC-016 判定。",
        "- 同进程逐轮测量会复用 Python 导入与 OS 页缓存：首轮可能偏慢"
        "（懒加载/冷读），中位数通常对应热缓存口径；不要把它与独立进程手工计时直接比较。",
    ]
    if model_mode.startswith("off"):
        lines += [
            "- 本次为 `model=off` 口径：**不解析模型档案、不访问模型网关**，"
            "只测确定性勘查循环；**不是**含模型的端到端耗时，"
            "不能替代 SC-016 的正式基线。",
        ]
    else:
        lines += [
            "- 本次为 `model=auto` 口径：跑前由平台模型档案解析一次，"
            "勘查中的视觉/综合调用会走真实网关，消耗 token。",
        ]
    try:
        measured_duration = float(meta.get("video_duration_s") or 0.0)
    except (TypeError, ValueError):
        measured_duration = 0.0
    if not 59.5 <= measured_duration <= 60.5:
        lines.append(
            f"- 素材时长 {_fmt(measured_duration)} s ≠ 60 秒：按 SC-016 原文"
            "**不能直接作为该指标的证据**（SLO 口径是 60 秒视频）。"
        )
    lines += [
        "- 是否可作 SC-016 结论：只有当素材为 60 秒、且存在**改造前同素材同配置**"
        "基线（`--baseline`）时，才能按“中位数增幅 ≤ 30%”判定；"
        "其余情况只作为本机观测记录。",
        "",
    ]
    return "\n".join(lines)


def _output_paths(out: str | Path) -> tuple[Path, Path]:
    """`--out` 指向 markdown；同名 `.json` 放在旁边。"""
    path = Path(out)
    md_path = path if path.suffix.lower() in (".md", ".markdown") else Path(f"{path}.md")
    return md_path, md_path.with_suffix(".json")


def _load_baseline(path: str) -> dict[str, Any]:
    """读旧版 summary json（`{"summary": {"median_s": ...}}` 或裸摘要）。"""
    target = Path(path)
    if not target.is_file():
        raise BenchError(f"基线文件不存在: {path}")
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise BenchError(f"基线文件无法解析: {path}: {exc}") from exc
    if not isinstance(payload, dict):
        raise BenchError(f"基线文件格式不对（应为 JSON 对象）: {path}")
    summary = payload.get("summary") if isinstance(payload.get("summary"), dict) else payload
    try:
        median = float(summary.get("median_s"))
    except (TypeError, ValueError) as exc:
        raise BenchError(f"基线文件缺少数值型 median_s: {path}") from exc
    return {"median_s": median, "source": str(target)}


# ---------------------------------------------------------------------------
# 真实测量（这里才 import panoptes；`--help` 不会走到）
# ---------------------------------------------------------------------------
def _run(args: argparse.Namespace) -> int:
    sys.path.insert(0, str(REPO / "src"))

    from panoptes.agent.loop import service
    from panoptes.platform.config import PlatformSettings
    from panoptes.platform.db import Database

    db_path = Path(args.db)
    if not db_path.is_file():
        raise BenchError(
            f"数据库不存在: {args.db}（先启动平台生成本地库，或用 --db 指向真实库）"
        )
    settings = PlatformSettings()
    var_dir = Path(settings.var_dir)
    db = Database(db_path, migrate=False)

    row = db.one("SELECT * FROM videos WHERE id = ?", (args.video,))
    if row is None:
        raise BenchError(f"视频不存在: {args.video!r}（库 {args.db}）")
    video = dict(row)
    tenant_id = str(args.tenant or video.get("tenant_id") or "")
    user_id = str(args.user or video.get("user_id") or "")
    if not tenant_id or not user_id:
        raise BenchError(f"视频行缺少 tenant_id/user_id，无法跑勘查: {args.video!r}")

    rel = str(video.get("rel_path") or "")
    media = var_dir / rel if rel else None
    if media is None or not media.is_file():
        raise BenchError(
            f"媒体文件缺失: {media if media is not None else 'rel_path 为空'}"
            f"（视频 {args.video!r}）"
        )
    duration = float(video.get("duration_s") or 0.0)
    if duration <= 0:
        raise BenchError(f"视频时长未知（duration_s={video.get('duration_s')!r}），无法建基准")

    resolved = None
    model_label = "off"
    if args.model == "auto":
        resolved, model_label = _resolve_model(db, settings, user_id=user_id, lang=args.lang)

    samples: list[float] = []
    plans: list[dict[str, Any]] = []
    started = time.perf_counter()
    for index in range(1, args.runs + 1):
        t0 = time.perf_counter()
        try:
            result = service.run_once(
                db=db,
                settings=settings,
                tenant_id=tenant_id,
                user_id=user_id,
                video=video,
                question=args.question,
                preset=args.preset,
                lang=args.lang,
                max_steps=args.max_steps,
                resolved=resolved,
            )
        except Exception as exc:  # noqa: BLE001 - 基准必须报出是哪一轮失败
            raise BenchError(
                f"第 {index}/{args.runs} 次勘查失败: {type(exc).__name__}: {exc}",
                code=3,
            ) from exc
        elapsed = time.perf_counter() - t0
        samples.append(elapsed)
        plans.append(
            {
                "mode": str((result.plan or {}).get("mode") or ""),
                "reason_code": str((result.plan or {}).get("reason_code") or ""),
            }
        )
        print(f"run {index}/{args.runs}: {elapsed:.3f} s")

    summary = _summarize(samples)
    meta: dict[str, Any] = {
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "video_id": str(video.get("id") or args.video),
        "video_duration_s": duration,
        "video_fps": float(video.get("fps") or 0.0),
        "db": str(db_path),
        "preset": args.preset,
        "lang": args.lang,
        "question": args.question,
        "max_steps": int(args.max_steps),
        "model": model_label,
        "plan": plans[0] if plans else {},
        "runs": len(samples),
        "samples": [round(sample, 6) for sample in samples],
        "elapsed_s": round(time.perf_counter() - started, 3),
        "host": platform.node(),
        "python": platform.python_version(),
        "baseline": _load_baseline(args.baseline) if args.baseline else None,
    }
    md_path, json_path = _write_outputs(args.out, summary, meta)
    print(
        f"OK bench: runs={summary['runs']} median={summary['median_s']:.3f}s "
        f"mean={summary['mean_s']:.3f}s spread={summary['spread_s']:.3f}s"
    )
    print(f"  md:  {md_path}")
    print(f"  json:{json_path}")
    return 0


def _resolve_model(db: Any, settings: Any, *, user_id: str, lang: str) -> tuple[Any, str]:
    """`--model auto` 时按平台既有档案解析一次；失败如实标注，不静默换模型。"""
    try:
        from panoptes.config import DEFAULT_FAST_MODEL, DEFAULT_STRONG_MODEL
        from panoptes.platform import modelconfig
        from panoptes.platform.secrets import SecretBox

        box = SecretBox(Path(settings.secret_key_path))
        resolved = modelconfig.resolve(
            db,
            settings,
            box,
            user_id=user_id,
            fast_default=DEFAULT_FAST_MODEL,
            strong_default=DEFAULT_STRONG_MODEL,
            lang=lang,
        )
    except Exception as exc:  # noqa: BLE001 - 没模型不是基准错误，如实记录
        return None, f"auto:unavailable({type(exc).__name__})"
    if not getattr(resolved, "configured", False):
        return None, "auto:unconfigured"
    return resolved, f"auto:{getattr(resolved, 'fast_model', '') or 'unknown'}"


def _write_outputs(
    out: str | Path, summary: dict[str, Any], meta: dict[str, Any]
) -> tuple[Path, Path]:
    md_path, json_path = _output_paths(out)
    md_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(
        json.dumps({"summary": summary, "meta": meta}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    md_path.write_text(_render_markdown(summary, meta), encoding="utf-8")
    return md_path, json_path


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="bench_60s.py",
        description=(
            "同素材同配置跑 N 次勘查，记录墙钟并写 markdown+json（SC-016/T108）。"
            "默认 --model off，不加载模型网关。"
        ),
    )
    parser.add_argument("--video", required=True, help="平台 videos.id（本机 DB 里存在）")
    parser.add_argument("--runs", type=int, default=3, help="重复次数，默认 3（SC-016 取中位数）")
    parser.add_argument("--db", default="var/platform.db", help="平台 SQLite 库路径")
    parser.add_argument(
        "--out",
        default="docs/upgrade-v2/benchmarks/2026-11.md",
        help="markdown 输出路径（同名 .json 一并写出）",
    )
    parser.add_argument("--question", default="视频里发生了什么？", help="每轮使用的勘查问题")
    parser.add_argument("--preset", default="standard", choices=["fast", "standard", "thorough"],
                        help="勘查预算预设")
    parser.add_argument("--lang", default="zh", choices=["zh", "en"], help="回答语言")
    parser.add_argument("--max-steps", type=int, default=0, help="动作步数上限（0=按预算）")
    parser.add_argument("--tenant", default="", help="覆盖 tenant_id（默认取视频行）")
    parser.add_argument("--user", default="", help="覆盖 user_id（默认取视频行）")
    parser.add_argument(
        "--model",
        default="off",
        choices=["off", "auto"],
        help="off=不解析模型/不访问网关（默认）；auto=按平台档案解析并真实调用",
    )
    parser.add_argument("--baseline", default="", help="改造前 summary json，用于计算墙钟增幅")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.runs < 1:
        parser.error("--runs 必须 ≥ 1")
    if args.max_steps < 0:
        parser.error("--max-steps 必须 ≥ 0")
    try:
        return _run(args)
    except BenchError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return exc.code


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
