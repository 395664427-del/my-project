#!/usr/bin/env python3
"""web/server.py —— 控制台本地数据面 + 静态服务（预览用，零依赖）

它同时干三件事：
1. **静态服务**：把仓库当站点根，`/web/...` 直接可访问；
2. **媒体服务**：`/api/media/<task_id>` 支持 HTTP Range（逐帧/跳时刻的硬前提，见 005 FR-076）；
3. **只读数据面**：把 `runs/*/` 里的真实产物整理成前端要的形状（`/api/tasks`、`/api/tasks/<id>`、
   `/api/packs`、`/api/observability`）。

**为什么需要它**：前台只消费契约数据（FR-058），但 M3 的 003 后端还没落地。与其让前端读文件、
或者写一份"假后端"混进产品代码，不如把这件事显式地放在**预览数据面**里：接口形状照 003 的方向定，
数据来自 M1 引擎的真实产物，缺什么就在 `notes` 里说清楚。003 就位后，前端只换 `api.js` 的这一个适配层。

**状态与阶段由本文件推导**（不是让前端推）：`status`/`stages` 这类"任务级事实"必须由服务端给，
否则同一个任务在两个界面里可能显示成两种状态。推导规则写在 `derive_stages()` 里，并有集成测试守着。

用法：
    python3 web/server.py            # 默认 8000
    python3 web/server.py 9001
    # 打开 http://127.0.0.1:8000/web/index.html
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
RUNS = REPO / "runs"

# Range 能力复用设计目录里的预览服务实现（单点维护，避免两处 Range 逻辑漂移）
_DESIGN = REPO / "specs" / "005-command-center" / "design"
sys.path.insert(0, str(_DESIGN))
from serve import RANGE_RE, RangeHandler  # noqa: E402  （该模块只依赖标准库；RANGE_RE 复用同一份 Range 解析）

# ---------------------------------------------------------------------------
# 产物扫描与推导
# ---------------------------------------------------------------------------

#: 阶段耗时在 run_log/观影包里的键名 → 界面阶段的映射（P3 与 P4 是并行执行的）
_STAGE_DURATION_KEYS = {
    "P0": ["P0"],
    "P1": ["P1"],
    "P2": ["P2"],
    "P3": ["P3", "P3P4_parallel"],
    "P4": ["P4", "P3P4_parallel"],
    "P5": ["P5", "P5_render"],
    "P6": ["P6"],
}

#: 阶段 ← 哪些层的状态能决定这一阶段的成败。
#:
#: **刻意不把 control 层映射进来**：对照窗"未标定"（阴性对照不足 2 个）是**质量事实**，
#: 不是"P1 阶段失败"——把两者混为一谈会让界面报告一个根本没发生的失败（实测踩到过）。
#: 对照结论由观演台的对照区与报告的「已知局限」承担。
_STAGE_LAYERS = {
    "P1": ["l0", "sweep"],
    "P2": ["focus"],
    "P4": ["measure"],
    "P5": ["events"],
}
#: 没有层可依据的阶段，用"产物是否存在"判断（P0 的产物就是 video+plan；P3/P6 看耗时）
_STAGE_ALWAYS_DONE = {"P0", "P3", "P6"}


def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def derive_stages(pkg: dict, run_log: dict | None) -> dict:
    """把 `stats.stage_durations_s` + 层状态 + 跳过登记，推导成 P0–P6 的阶段状态。

    判定顺序（先坏后好，避免"跑挂"被显示成"已完成"）：
      ① 对应层 `failed` → 阶段 `failed`（带层说明）；
      ② 对应层 / 登记里 `skipped` → `skipped`（带原因）；
      ③ 有耗时、或对应层 `measured`、或该阶段的产物天然存在（P0 video+plan / P3P4 并行耗时 / P6 报告耗时）→ `done`；
      ④ 其余 → `pending`（**待执行 ≠ 没有异常**）。
    """
    durations = dict((pkg.get("stats") or {}).get("stage_durations_s") or {})
    skipped = set(((pkg.get("budget") or {}).get("skipped_stages") or []))
    layers = pkg.get("layers") or {}
    has_artifact = {
        "P0": bool(pkg.get("video")) and bool(pkg.get("plan")),
        "P3": "P3P4_parallel" in durations or "P3" in durations,
        "P6": "P6" in durations,
    }
    stages: dict[str, dict] = {}
    for stage, keys in _STAGE_DURATION_KEYS.items():
        dur = None
        for k in keys:
            if k in durations:
                dur = (dur or 0.0) + float(durations[k])
        mapped = _STAGE_LAYERS.get(stage, [])
        layer_states = {l: layers.get(l, {}).get("state") for l in mapped}

        state, note = "pending", ""
        failed = [l for l, s in layer_states.items() if s == "failed"]
        skipped_layers = [l for l, s in layer_states.items() if s == "skipped"]
        measured = [l for l, s in layer_states.items() if s == "measured"]
        if failed:
            state = "failed"
            note = next((layers.get(l, {}).get("note", "") for l in failed), "")
        elif stage in skipped or skipped_layers:
            state = "skipped"
            note = "因预算降级跳过（见参数与成本）"
        elif (dur is not None and dur > 0) or measured or has_artifact.get(stage):
            state = "done"
        stages[stage] = {
            "state": state,
            "duration_s": None if dur is None else round(dur, 3),
            "parallel": stage in ("P3", "P4") and "P3P4_parallel" in durations,
            "note": note or ("待执行（模型层未跑）" if state == "pending" and mapped else ""),
        }
    return stages


def _load_pkg(run_dir: Path) -> dict | None:
    """读观影包，并在**出口处**统一收口路径（产物里若残留绝对路径，不带到前端/导出数据）。"""
    pkg = _read_json(run_dir / "player_package.json")
    if pkg and isinstance(pkg.get("video"), dict) and pkg["video"].get("uri"):
        pkg["video"]["uri"] = _sanitize_uri(pkg["video"]["uri"])
    return pkg


def _run_dirs() -> list[Path]:
    if not RUNS.is_dir():
        return []
    out = [d for d in sorted(RUNS.iterdir()) if d.is_dir() and (d / "player_package.json").exists()]
    return sorted(out, key=lambda d: (d / "player_package.json").stat().st_mtime, reverse=True)


def derive_status(pkg: dict) -> tuple[str, str]:
    """任务级状态：`completed | partial | l0_only | failed`（前端只显示，不推导）。

    两类"不完美"必须分开处理（否则会把根本没发生的事说成失败）：
      · **层执行失败**（l0/sweep/focus/measure/events 任一 failed）→ `partial`，结论需谨慎；
      · **对照窗未标定**（control failed，例如全片没有未命中窗）→ 状态仍是 `completed`，
        但说明里必须写清"未检出的可信度依据缺失"（Principle VI 要的是这句话，
        不是把整次运行降级成失败）。
    """
    layers = pkg.get("layers") or {}
    model_layers = [k for k in layers if k not in ("l0", "budget")]
    if model_layers and all(layers[k].get("state") == "pending" for k in model_layers):
        return "l0_only", "仅跑了免费信号层（panoptes scan）；模型层待执行——这不等于「没有异常」"

    control_bad = layers.get("control", {}).get("state") == "failed"
    note = ("对照窗未标定：本条视频的假阳率基线不可信，「未检出」的可信度依据缺失（Principle VI）"
            if control_bad else "")
    creditable = [k for k in ("l0", "sweep", "focus", "measure", "events")
                  if layers.get(k, {}).get("state") == "failed"]
    if creditable:
        return "partial", "；".join(filter(None, ["存在失败的层：见各层说明，结论需谨慎", note]))
    if (pkg.get("budget") or {}).get("exhausted") or (pkg.get("budget") or {}).get("skipped_stages"):
        return "partial", "；".join(filter(None, ["预算断路器触发了降级或跳阶段（见参数与成本）", note]))
    if not pkg.get("events"):
        return "completed", "；".join(filter(None, ["分析完成，未检出事件——请结合对照窗与配置有效性判断（Principle VI）", note]))
    return "completed", note


def _event_stats(events: list[dict], reportable_ids, non_reportable_ids) -> dict:
    sev = {"high": 0, "medium": 0, "low": 0}
    label = {"event": 0, "near_miss": 0}
    suspected = 0
    for e in events:
        sev[e.get("severity", "medium")] = sev.get(e.get("severity", "medium"), 0) + 1
        label[e.get("label", "event")] = label.get(e.get("label", "event"), 0) + 1
        if e.get("state") == "suspected":
            suspected += 1
    return {
        "total": len(events),
        "suspected": suspected,
        "confirmed": len(events) - suspected,
        "severity": sev,
        "label": label,
        "reportable": len(reportable_ids or []),
        "non_reportable": len(non_reportable_ids or []),
    }


def task_summary(run_dir: Path) -> dict | None:
    pkg = _load_pkg(run_dir)
    if not pkg:
        return None
    run_log = _read_json(run_dir / "run_log.json") or {}
    events = pkg.get("events") or []
    status, status_note = derive_status(pkg)
    video = pkg.get("video") or {}
    return {
        "id": run_dir.name,
        "source": "runs",
        "video": {
            "name": (video.get("uri") or "").split("/")[-1] or video.get("video_id", ""),
            "uri": _sanitize_uri(video.get("uri", "")),
            "n_frames": video.get("n_frames"),
            "fps": video.get("fps"),
            "duration_s": video.get("duration_s"),
            "width": video.get("width"),
            "height": video.get("height"),
            "below_720p": video.get("below_720p", False),
        },
        "scenario_pack": pkg.get("scenario_pack", ""),
        "generated_at": pkg.get("generated_at", ""),
        "status": status,
        "status_note": status_note,
        "layers": pkg.get("layers") or {},
        "stages": derive_stages(pkg, run_log),
        "events": _event_stats(events, pkg.get("reportable_event_ids"), pkg.get("non_reportable_event_ids")),
        "cost": {
            "calls": (pkg.get("budget") or {}).get("calls", 0),
            "calls_budget": (pkg.get("budget") or {}).get("calls_budget", 0),
            "input_tokens": (pkg.get("budget") or {}).get("input_tokens", 0),
            "token_budget": (pkg.get("budget") or {}).get("token_budget", 0),
            "cached_windows": (pkg.get("budget") or {}).get("cached_windows", 0),
            "degradations": len((pkg.get("budget") or {}).get("degradations") or []),
        },
        "windows": len(pkg.get("windows") or []),
        "spikes": len(pkg.get("spikes") or []),
        # 桩运行产物（零 token 演示）必须能被界面识别：它的调用次数与时延由桩注入
        "stub_generated": bool(pkg.get("stub_generated")),
        "has": {
            "package": True,
            "run_log": bool(run_log),
            "events": bool((run_dir / "events.json").exists()),
            "report": bool((run_dir / "report.md").exists()),
            "video": _resolve_video(pkg) is not None,
            "annotated": bool((run_dir / "video_annotated.mp4").exists()),
            "contact_sheet": bool((run_dir / "contact_sheet.jpg").exists()),
            "frames": (run_dir / "frames").is_dir() and any((run_dir / "frames").iterdir()),
        },
    }


def _resolve_video(pkg: dict) -> Path | None:
    """把观影包里的播放地址解析成本机路径（相对仓库根，或绝对路径）。"""
    uri = (pkg.get("video") or {}).get("uri") or ""
    if not uri:
        return None
    p = Path(uri)
    cand = [p if p.is_absolute() else (REPO / p), REPO / "eval" / "videos" / p.name, RUNS / p.name]
    for c in cand:
        if c.is_file():
            return c
    return None


def task_detail(run_dir: Path) -> dict | None:
    summary = task_summary(run_dir)
    if not summary:
        return None
    pkg = _load_pkg(run_dir)
    events_payload = _read_json(run_dir / "events.json")
    report_md = None
    rp = run_dir / "report.md"
    if rp.exists():
        report_md = rp.read_text(encoding="utf-8", errors="replace")
    detail = {
        "id": run_dir.name,
        "summary": summary,
        "pkg": pkg,
        "run_log": _read_json(run_dir / "run_log.json"),
        "events_payload": events_payload,
        "report": {"md": report_md},
        "video_url": f"/api/media/{run_dir.name}" if summary["has"]["video"] else "",
        "generated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "notes": [],
    }
    if not report_md:
        detail["notes"].append("本产物没有报告文件（scan 只产出观影包）；报告页会说明这一点。")
    if not summary["has"]["video"]:
        detail["notes"].append("未找到视频文件：播放器会以「无可播放视频」呈现，但曲线与证据仍可查看。")
    return detail


def observability() -> dict:
    """双速模型可观测：把逐窗时延按提示词版本聚类（通道归属按提示词推断，并在 notes 里声明）。

    **为什么按提示词推断通道**：`run_log.json` 的窗口记录带 `prompt_version` 但不带模型名；
    模型名只在 `stats.models_used` 里。003 落地后应由后端给出权威 `channel`/`model` 字段。
    """
    samples, by_prompt, by_model = [], {}, {}
    stub_runs: list[str] = []
    for run_dir in _run_dirs():
        pkg = _load_pkg(run_dir) or {}
        if pkg.get("stub_generated"):
            stub_runs.append(run_dir.name)
        log = _read_json(run_dir / "run_log.json") or {}
        for w in (pkg.get("windows") or []):
            if w.get("from_cache"):
                continue
            pv = w.get("prompt_version") or "unknown"
            rec = {
                "task": run_dir.name,
                "t_start": w.get("t_start"),
                "prompt_version": pv,
                "fps": w.get("fps"),
                "latency_s": w.get("latency_s"),
                "input_tokens": w.get("input_tokens"),
                "output_tokens": w.get("output_tokens"),
                "parse_failed": w.get("parse_failed", False),
                "control_role": w.get("control_role", ""),
            }
            samples.append(rec)
            by_prompt.setdefault(pv, []).append(rec)
        # 同一模型可能在 run_log.stats 与包内 stats 两处登记——按**任务**去重后再计数，
        # 否则 models_used 的"覆盖任务数"会翻倍（实测踩到）。
        seen_models = set((log.get("stats") or {}).get("models_used") or [])
        seen_models |= set((pkg.get("stats") or {}).get("models_used") or [])
        for m in seen_models:
            by_model[m] = by_model.get(m, 0) + 1

    def agg(rows):
        lat = sorted(r["latency_s"] for r in rows if r.get("latency_s") is not None)
        if not lat:
            return None
        # nearest-rank 百分位：p50 在偶数样本上取**下中位数**（n=2 → 第 1 个），
        # 这样"p50 = 中位数"的直觉成立；原实现取上一档，两个样本时 p50 会等于较大值。
        import math as _math

        def pick(q):
            return lat[max(0, min(len(lat) - 1, _math.ceil(q * len(lat)) - 1))]
        return {
            "n": len(rows),
            # 时延分位数的**分母**（只有 latency_s 非空的窗口才进分位数）：露出来，前端才能核对
            "latency_n": len(lat),
            "latency_min": round(lat[0], 2),
            "latency_p50": round(pick(0.5), 2),
            "latency_p95": round(pick(0.95), 2),
            "latency_max": round(lat[-1], 2),
            "parse_failed": sum(1 for r in rows if r.get("parse_failed")),
            "calls_with_tokens": sum(1 for r in rows if r.get("input_tokens")),
        }

    # 通道归属（按提示词版本推断）：P1/P2 走快通道，P3 连续校验走慢通道；
    # v-verify 属 P4 验证档（当前 P4 是本地测量、不发调用，登记在此以免落到"未归属"）
    channel_of = {"v-sweep": "fast", "v-gap": "fast", "v-track": "strong", "v-verify": "strong"}
    by_channel: dict[str, list] = {}
    for pv, rows in by_prompt.items():
        base = pv.split("@")[0]
        by_channel.setdefault(channel_of.get(base, "other"), []).extend(rows)

    return {
        "window": "本机全部任务（runs/ 下所有观影包）",
        "generated_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "samples": samples,
        "by_prompt": [{"prompt_version": k, **(agg(v) or {})} for k, v in sorted(by_prompt.items())],
        "by_channel": [{"channel": k, **(agg(v) or {})} for k, v in sorted(by_channel.items())],
        "models_used": [{"model": k, "runs": v} for k, v in sorted(by_model.items(), key=lambda kv: -kv[1])],
        "notes": ([
            f"⚠️ 统计包含 {len(stub_runs)} 个**桩运行**产物（{'、'.join(stub_runs)}）："
            f"调用次数与时延由桩客户端注入，不代表真实模型表现（真实运行的产物里没有该标记）。"
        ] if stub_runs else []) + [
            "通道归属按提示词版本推断：v-sweep / v-gap → 快通道，v-track → 慢通道；"
            "模型名来自 run_log.stats.models_used（逐窗记录里没有模型字段）。",
            "统计口径：端到端单次调用耗时（latency_s），只计**未命中缓存**的窗口；"
            "缓存命中不产生调用，故不计入时延。",
            "003 后端应给出权威的 channel / model 字段，届时本页不再依赖推断。",
        ] if samples else ["暂无逐窗调用记录（先跑一次 panoptes analyze）。"],
    }


def packs_payload() -> dict:
    """场景包一览（真值来自引擎的 pack 定义，不在前端复制）"""
    try:
        sys.path.insert(0, str(REPO / "src"))
        from panoptes.scenario import loader  # noqa: PLC0415

        out = []
        for name in loader.available():
            p = loader.load(name)
            out.append({
                "id": p.id,
                "version": p.version,
                "name_zh": p.name_zh,
                "name_en": p.name_en,
                "description_zh": p.description_zh,
                "description_en": p.description_en,
                "domain_terms_zh": list(p.domain_terms_zh or []),
                "domain_terms_en": list(p.domain_terms_en or []),
                "anchor_terms": {k: list(v) for k, v in (p.anchor_terms or {}).items()},
                "thresholds": p.thresholds,
                "prompts": p.prompts,
                "gt_ref": p.gt_ref,
                "event_types": [
                    {
                        "id": e.id, "name_zh": e.name_zh, "name_en": e.name_en,
                        "guidance_zh": e.guidance_zh, "guidance_en": e.guidance_en,
                        "severity": e.severity, "core_type": e.resolved_core_type, "label": e.label,
                    }
                    for e in p.event_types
                ],
                "free_signals": [
                    {"id": s.id, "kind": s.kind, "params": s.params} for s in p.free_signals
                ],
                "measure_criteria": {
                    "gap_zero_tol": p.measure_criteria.gap_zero_tol,
                    "shrink_ratio": p.measure_criteria.shrink_ratio,
                },
            })
        return {"packs": out, "notes": ["场景包定义来自引擎（panoptes.scenario.loader）；界面只读，不改引擎常量。"]}
    except Exception as exc:  # 引擎不可用（例如在无 venv 的机器上双击打开）
        return {"packs": [], "notes": [f"引擎不可用，读不到场景包：{type(exc).__name__}: {exc}"]}


# ---------------------------------------------------------------------------
# HTTP 处理
# ---------------------------------------------------------------------------
class Handler(RangeHandler):
    """静态 + Range（继承）+ 只读数据面。"""

    def _send_file_with_range(self, path: Path):
        """按路径直接发文件并支持单段 Range。

        为什么不复用 `RangeHandler.do_GET`（它已经实现 Range）：那条路径依赖
        `translate_path()`，即**文件必须位于站点根之内**。生产上视频可能挂在别的盘/目录，
        媒体端点不该因此 404——所以这里显式读文件、显式写 206。
        """
        size = path.stat().st_size
        rng = self.headers.get("Range", "")
        m = RANGE_RE.match(rng.strip()) if rng else None
        start, end = 0, size - 1
        status = 200
        if m:
            start_s, end_s = m.group(1), m.group(2)
            if start_s == "" and end_s:
                start = max(0, size - int(end_s))
            elif start_s:
                start = int(start_s)
                end = min(int(end_s), size - 1) if end_s else size - 1
            if start >= size or start > end:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return None
            status = 206
        length = end - start + 1
        self.send_response(status)
        self.send_header("Content-Type", self.guess_type(str(path)))
        self.send_header("Accept-Ranges", "bytes")
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Content-Length", str(length))
        self.end_headers()
        with open(path, "rb") as f:
            f.seek(start)
            remaining = length
            while remaining > 0:
                chunk = f.read(min(65536, remaining))
                if not chunk:
                    break
                try:
                    self.wfile.write(chunk)
                except (BrokenPipeError, ConnectionResetError):
                    return None
                remaining -= len(chunk)
        return None

    def _json(self, payload, status: int = 200):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def list_directory(self, path):  # 目录不列目录，避免暴露 runs 内容
        self.send_error(403, "Directory listing disabled")
        return None

    def do_GET(self):  # noqa: C901
        path = self.path.split("?")[0]
        if path.startswith("/api/"):
            try:
                return self._api(path)
            except BrokenPipeError:
                return None
        if path == "/":
            # 根路径直接进控制台
            self.send_response(302)
            self.send_header("Location", "/web/index.html")
            self.end_headers()
            return None
        return super().do_GET()

    def do_HEAD(self):  # noqa: D102
        return super().do_HEAD()

    # -- 数据面 -------------------------------------------------------------
    def _api(self, path: str):
        if path == "/api/health":
            return self._json({
                "ok": True,
                "origin": f"http://{self.headers.get('Host', '127.0.0.1')}",
                "runs_dir": (str(RUNS.relative_to(REPO)) if RUNS.is_relative_to(REPO) else str(RUNS)),
                "tasks": len(_run_dirs()),
                "capabilities": ["tasks", "task_detail", "media", "packs", "observability"],
                "notes": [
                    "本地预览数据面（web/server.py）：只读、直接读 runs/ 产物；+"
                    "鉴权与多用户由 003 后端负责，本服务不做权限判定。",
                ] + ([] if _run_dirs() else [
                    "runs/ 下暂无产物：先跑 panoptes scan <video> 或 panoptes analyze <video>。",
                ]),
            })
        if path == "/api/tasks":
            tasks, notes = [], []
            for d in _run_dirs():
                s = task_summary(d)
                if s:
                    tasks.append(s)
            if not tasks:
                notes.append("runs/ 下暂无观影包。跑一次 panoptes scan 就有了（零 token）。")
            return self._json({"tasks": tasks, "notes": notes, "generated_at": _now()})
        if path == "/api/packs":
            return self._json(packs_payload())
        if path == "/api/observability":
            return self._json(observability())
        if path.startswith("/api/tasks/"):
            tid = path[len("/api/tasks/"):]
            run_dir = RUNS / tid
            if not (run_dir / "player_package.json").exists():
                return self._json({"error": "not_found", "id": tid}, 404)
            detail = task_detail(run_dir)
            return self._json(detail)
        if path.startswith("/api/media/"):
            return self._media(path[len("/api/media/"):])
        return self._json({"error": "unknown_endpoint", "path": path}, 404)

    def _media(self, rest: str):
        parts = rest.split("/")
        tid = parts[0]
        run_dir = RUNS / tid
        pkg = _load_pkg(run_dir)
        if not pkg:
            return self._json({"error": "not_found", "id": tid}, 404)
        if len(parts) == 1:
            video = _resolve_video(pkg)
            if not video:
                return self._json({"error": "video_unavailable", "id": tid}, 404)
            return self._send_file_with_range(video)
        if parts[1] == "frames" and len(parts) >= 3:
            f = run_dir / "frames" / "/".join(parts[2:])
            if not f.is_file():
                return self._json({"error": "frame_not_found", "name": parts[-1]}, 404)
            return self._send_file_with_range(f)
        return self._json({"error": "unknown_media_path", "path": rest}, 404)


def _sanitize_uri(uri: str) -> str:
    """把产物里的**绝对路径**改写为仓库相对路径（契约要求产物不记录绝对路径，FR-051）。

    引擎按调用方给的路径原样记录（CLI 传的是相对路径，脚本可能传绝对路径）；
    数据面在对外提供前统一收口，避免把用户的家目录结构带进前端与导出的静态数据。
    """
    if not uri:
        return uri
    p = Path(uri)
    if p.is_absolute() and p.is_relative_to(REPO):
        return str(p.relative_to(REPO))
    return uri


def _now() -> str:
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")


def serve(port: int = 8000):
    handler = lambda *a, **kw: Handler(*a, directory=str(REPO), **kw)  # noqa: E731
    httpd = _server(("127.0.0.1", port), handler)
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    print(f"▶ 控制台预览：{base}/web/index.html")
    print(f"  数据面：{base}/api/health（runs/ 下 {len(_run_dirs())} 个产物）")
    print("  Ctrl-C 结束")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n■ 已停止")
    finally:
        httpd.server_close()
    return 0


def _server(addr, handler):
    import socketserver

    class _S(socketserver.ThreadingTCPServer):
        allow_reuse_address = True
        daemon_threads = True

    return _S(addr, handler)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("port", nargs="?", type=int, default=8000)
    raise SystemExit(serve(ap.parse_args().port))
