"""节点 handler 注册：把 Playbook 节点映射到实际执行函数（030 FR-014 / T017）。

分层约束
--------
- 本模块**不 import `agent/`**（FR-045）；它只依赖能力层与既有管线。
- `skill.*` 的 handler 直接调用**现有真实管线入口**，不另写一套检测/统计逻辑：
  `traffic` → `pipeline/orchestrator.run_analysis`；
  `road_debris` / `wrong_way` → `pipeline/hazard_pipeline.run_hazard_analysis`；
  `flow_stats` → `pipeline/stats_pipeline.run_statistics`；
  `zone_intrusion` / `rail_intrusion` → `pipeline/zone_pipeline.run_zone_monitoring`。
- 管线入口在 handler 内部**惰性 import**：能力层被 API/目录引用时不拉起 cv2/yolo。

handler 契约
------------
`(node, inputs) -> dict`，参数只从 `node.params` 的**白名单**读取；
不 eval、不执行外部命令、不发 HTTP（模型调用是管线自己的行为，不是本模块的）。

- 成功：输出端口键（`events`/`coverage`/`report`/...）+ `status="ok"`（可省略）。
  管线**部分成功**（如无凭证只跑完小模型候选）返回 `degradation={code,reason,...}`，
  执行器据此把节点标 `degraded` 但保留真实输出。
- 失败：`{"status": <code>, "reason": ..., "detail_zh": ..., "detail_en": ...}`，
  `code ∈ FAILURE_CODES`（与 `capabilities/nodes.py` 的 `FailureSemantics` 同集合）。
  **失败结果不得携带 events/claims/report**——不允许用空列表或占位报告冒充“没有事件”。

`rail_intrusion` 的默认轨道带属于平台/agent 确认口的领域决策
（`platform/agent_api.py`），不在本模块凭空生成；缺 `zones` 一律 `invalid_input`。
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any, Callable

Handler = Callable[[Any, dict[str, Any]], dict[str, Any]]

#: 适配器实现的语义版本；参与内容寻址缓存键（`agent/playbook/compile.content_key`）。
ADAPTER_VERSION = "1.0.0"

#: 首批 6 个 `skill.*` 节点（与 `scenario/packs/` 的 pack_id 一一对应）。
SKILL_PACKS: tuple[str, ...] = (
    "traffic",
    "road_debris",
    "wrong_way",
    "flow_stats",
    "zone_intrusion",
    "rail_intrusion",
)

#: 失败码集合（与 `capabilities/nodes.FailureSemantics` 保持一致，外加显式的未实现）。
FAILURE_CODES: frozenset[str] = frozenset({
    "unavailable",
    "not_found",
    "invalid_input",
    "timeout",
    "budget_exceeded",
    "parse_error",
    "cancelled",
    "not_implemented",
})

_MONITORING_PACKS = frozenset({"zone_intrusion", "rail_intrusion"})

_HANDLERS: dict[str, Handler] = {}
_HANDLER_VERSIONS: dict[str, str] = {}


class AdapterError(ValueError):
    """注册/参数错误；handler 也可抛它把结构化失败码交给执行器。"""

    def __init__(
        self,
        code: str,
        detail: str = "",
        *,
        detail_zh: str = "",
        detail_en: str = "",
    ) -> None:
        self.code = code
        self.detail = detail
        self.detail_zh = detail_zh
        self.detail_en = detail_en
        super().__init__(detail or code)


def register_handler(
    node_type: str,
    handler: Handler,
    *,
    replace: bool = False,
    version: str = "",
) -> None:
    key = str(node_type or "").strip()
    if not key:
        raise AdapterError("handler_invalid", "node_type 不能为空")
    if key in _HANDLERS and not replace:
        raise AdapterError("handler_exists", f"{key} 已有 handler；显式 replace=True 才覆盖")
    _HANDLERS[key] = handler
    _HANDLER_VERSIONS[key] = str(version or ADAPTER_VERSION)


def get_handler(node_type: str) -> Handler | None:
    return _HANDLERS.get(str(node_type or ""))


def list_handlers() -> list[str]:
    return sorted(_HANDLERS)


def clear_handlers() -> None:
    _HANDLERS.clear()
    _HANDLER_VERSIONS.clear()


def tool_version(node_type: str) -> str:
    """节点实现的版本（缓存键的一部分）。

    优先 handler 版本；未注册 handler 时回退到节点描述符版本；都取不到返回 `unknown`
    （`unknown` 让缓存键照常稳定，但语义上表示“没有实现版本可声明”）。
    """
    key = str(node_type or "")
    if key in _HANDLER_VERSIONS:
        return _HANDLER_VERSIONS[key]
    try:  # 描述符注册表是惰性的，避免 import 期副作用
        from . import nodes

        descriptor = nodes.get(key)
    except Exception:  # noqa: BLE001 - 版本查询失败不应让执行器崩
        descriptor = None
    return descriptor.version if descriptor is not None else "unknown"


def is_known_failure(code: str) -> bool:
    return str(code or "") in FAILURE_CODES


# ---------------------------------------------------------------------------
# 结构化结果helper
# ---------------------------------------------------------------------------


def _ok(**payload: Any) -> dict[str, Any]:
    payload.setdefault("status", "ok")
    return payload


def _fail(code: str, reason: str, zh: str, en: str, **extra: Any) -> dict[str, Any]:
    if code not in FAILURE_CODES:
        raise AdapterError("handler_invalid", f"未知失败码：{code}")
    return {
        "status": code,
        "reason": reason,
        "detail_zh": zh,
        "detail_en": en,
        **extra,
    }


def _degrade(
    code: str,
    reason: str,
    zh: str,
    en: str,
    **payload: Any,
) -> dict[str, Any]:
    """部分成功：输出真实结果，同时声明降级原因（执行器标 `degraded`）。"""
    if code not in FAILURE_CODES:
        raise AdapterError("handler_invalid", f"未知失败码：{code}")
    payload.setdefault("status", "ok")
    payload["degradation"] = {
        "code": code,
        "reason": reason,
        "detail_zh": zh,
        "detail_en": en,
    }
    return payload


# ---------------------------------------------------------------------------
# 通用取值
# ---------------------------------------------------------------------------


def _as_dict(value: Any) -> dict[str, Any]:
    """把 pydantic 模型 / dataclass / dict 统一成 dict；失败返回空 dict。"""
    if isinstance(value, dict):
        return dict(value)
    dump = getattr(value, "model_dump", None)
    if callable(dump):
        for kwargs in ({"mode": "json"}, {}):
            try:
                data = dump(**kwargs)
            except TypeError:
                continue
            if isinstance(data, dict):
                return data
    as_dict = getattr(value, "as_dict", None)
    if callable(as_dict):
        data = as_dict()
        if isinstance(data, dict):
            return data
    return {}


def _video_info(ref: Any) -> dict[str, Any]:
    """VideoRef（str / Path / dict / 平台对象）→ `{path, duration_s, ...}`。

    只做**归一化**，不在这里 probe：probe 由 `video.input` / `time.scope` 按需做，
    以免一个节点把整段视频解析三遍。
    """
    info: dict[str, Any] = {}
    if isinstance(ref, dict):
        info.update(ref)
        path = ref.get("path") or ref.get("uri") or ref.get("local_path") or ""
    elif isinstance(ref, (str, Path)):
        path = str(ref)
    else:
        path = str(getattr(ref, "path", "") or getattr(ref, "uri", "") or "")
    if path:
        info["path"] = str(path)
    return info


def _require_video_path(ref: Any, *, zh: str, en: str) -> tuple[str, dict[str, Any]] | dict[str, Any]:
    info = _video_info(ref)
    path = str(info.get("path") or "").strip()
    if not path:
        return _fail("invalid_input", "video_path_missing", zh, en)
    return path, info


def _probe_video(path: str) -> dict[str, Any]:
    """用既有 media.probe 取时长/帧率/分辨率；不可读时如实返回失败码。"""
    from ..media.probe import VideoProbeError, probe

    try:
        profile = probe(path, count_frames=False)
    except VideoProbeError as exc:
        return _fail(
            "unavailable",
            "video_unreadable",
            f"视频不可解码或缺少视频流：{exc}",
            f"Video is not decodable or has no video stream: {exc}",
        )
    except Exception as exc:  # noqa: BLE001 - ffprobe 缺失/超时也必须如实降级
        return _fail(
            "unavailable",
            "video_probe_failed",
            f"视频探测失败（{type(exc).__name__}）：{exc}",
            f"Video probe failed ({type(exc).__name__}): {exc}",
        )
    return _ok(
        video={
            "path": path,
            "duration_s": float(getattr(profile, "duration_s", 0.0) or 0.0),
            "fps": float(getattr(profile, "fps", 0.0) or 0.0),
            "width": int(getattr(profile, "width", 0) or 0),
            "height": int(getattr(profile, "height", 0) or 0),
            "n_frames": int(getattr(profile, "n_frames", 0) or 0),
            "video_id": str(getattr(profile, "video_id", "") or ""),
            "source": "probe",
        }
    )


def _artifact_paths(out_dir: Path) -> dict[str, str]:
    """只声明**确实存在**的产物；不存在就留空，不让下游以为文件在那儿。"""
    names = {
        "out_dir": "",
        "events_json": "events.json",
        "run_log": "run_log.json",
        "report_md": "report.md",
        "report_zh_md": "report.zh.md",
        "report_en_md": "report.en.md",
        "report_html": "report.html",
        "ledger_json": "ledger.json",
    }
    out: dict[str, str] = {"out_dir": str(out_dir)}
    for key, name in names.items():
        if not name:
            continue
        candidate = out_dir / name
        if candidate.is_file():
            out[key] = str(candidate)
    return out


def _read_reports(out_dir: Path) -> dict[str, Any]:
    """读管线写下的双语报告文本（只读真实产物，不合成报告）。"""
    out: dict[str, Any] = {"zh": None, "en": None}
    for lang, name in (("zh", "report.zh.md"), ("en", "report.en.md")):
        candidate = out_dir / name
        if not candidate.is_file():
            continue
        try:
            out[lang] = candidate.read_text(encoding="utf-8")
        except OSError:
            continue
    if out["zh"] is None and out["en"] is None:
        fallback = out_dir / "report.md"
        if fallback.is_file():
            try:
                out["zh"] = fallback.read_text(encoding="utf-8")
            except OSError:
                pass
    return out


def _read_json(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _coverage_from_run_log(out_dir: Path, events: list[dict[str, Any]]) -> dict[str, Any]:
    """覆盖率只从管线自写的 `run_log.json` 取；取不到就如实给 null + source。"""
    log = _read_json(out_dir / "run_log.json")
    video = log.get("video") if isinstance(log.get("video"), dict) else {}
    l0 = log.get("l0") if isinstance(log.get("l0"), dict) else {}
    budget = log.get("budget") if isinstance(log.get("budget"), dict) else {}
    windows = log.get("windows") if isinstance(log.get("windows"), list) else []
    duration = video.get("duration_s")
    coverage_s = l0.get("coverage_s")
    ratio: float | None = None
    try:
        if duration and coverage_s is not None:
            ratio = round(min(1.0, float(coverage_s) / float(duration)), 4)
    except (TypeError, ValueError):
        ratio = None
    return {
        "duration_ratio": ratio,
        # 精看覆盖率目前没有逐事件统计（P2 只有窗口数），给 null 而不是猜一个数。
        "fine_ratio": None,
        "l0_coverage_s": coverage_s,
        "windows": len(windows),
        "observed_counts": {
            "events": len(events),
            "windows": len(windows),
            "calls": budget.get("calls"),
        },
        "source": "run_log.json:l0.coverage_s" if ratio is not None else "run_log.json:missing",
    }


def _usage_from_run_log(out_dir: Path) -> dict[str, Any]:
    log = _read_json(out_dir / "run_log.json")
    budget = log.get("budget") if isinstance(log.get("budget"), dict) else {}
    hazard = log.get("hazard") if isinstance(log.get("hazard"), dict) else {}
    small = hazard.get("smallmodel") if isinstance(hazard.get("smallmodel"), dict) else {}
    frames = small.get("frames_analyzed")
    return {
        "frames": frames,
        # 管线不按 token 计价（007 只记用量），usd 给 null 而不是编一个成本。
        "usd": None,
        "calls": budget.get("calls"),
        "input_tokens": budget.get("input_tokens"),
        "output_tokens": budget.get("output_tokens"),
        "cached_windows": budget.get("cached_windows"),
        "source": "run_log.json:budget" if budget else "unknown",
    }


# ---------------------------------------------------------------------------
# 管线映射（真实入口，不复制实现）
# ---------------------------------------------------------------------------

_PIPELINE_REASONS: dict[str, tuple[str, str]] = {
    "model_missing": ("模型权重缺失，确定性管线无法运行", "Model weights are missing; the deterministic pipeline cannot run"),
    "video_unreadable": ("视频不可解码或缺少视频流", "Video is not decodable or has no video stream"),
    "video_too_long": ("视频超出该监测/统计包的单片段上限", "Clip exceeds this pack's single-clip limit"),
    "zones_missing": ("缺少区域定义（zones）", "Zone definitions (zones) are missing"),
    "zones_invalid": ("区域定义格式不合法（需要 name + polygon ≥3 点）", "Invalid zone definition (needs name + polygon with >=3 points)"),
    "pack_invalid": ("场景包与该管线口径不匹配", "Scenario pack does not match this pipeline mode"),
    "pack_unavailable": ("场景包无法加载", "Scenario pack cannot be loaded"),
    "credentials_missing": ("没有可用的大模型凭证，分析未能执行", "No usable model credentials; analysis did not run"),
    "invalid_lang": ("lang 只支持 zh / en", "lang only supports zh / en"),
    "video_not_local": ("Playbook 适配器只接受本地可读视频路径", "The playbook adapter only accepts a locally readable video path"),
    "scope_invalid": ("时间窗口不合法", "Invalid time window"),
}


def _fail_reason(code: str, reason: str, *, extra_zh: str = "", extra_en: str = "") -> dict[str, Any]:
    zh, en = _PIPELINE_REASONS.get(reason, ("该节点无法执行", "This node cannot run"))
    if extra_zh:
        zh = f"{zh}：{extra_zh}"
    if extra_en:
        en = f"{en}: {extra_en}"
    return _fail(code, reason, zh, en)


def _map_exception(exc: BaseException) -> dict[str, Any]:
    """管线异常 → 结构化失败。绝不让异常变成“没有事件”。"""
    raw_code = str(getattr(exc, "code", "") or type(exc).__name__)
    detail = str(getattr(exc, "detail", "") or exc)
    mapping = {
        "model_missing": ("unavailable", "model_missing"),
        "video_unreadable": ("unavailable", "video_unreadable"),
        "video_too_long": ("invalid_input", "video_too_long"),
        "zones_missing": ("invalid_input", "zones_missing"),
        "pack_invalid": ("invalid_input", "pack_invalid"),
        "StatsError": ("unavailable", "pipeline_error"),
        "ZoneError": ("unavailable", "pipeline_error"),
        "ScenarioPackError": ("unavailable", "pack_unavailable"),
    }
    code, reason = mapping.get(raw_code, ("unavailable", f"pipeline_error:{raw_code}"))
    zh, en = _PIPELINE_REASONS.get(reason, ("管线执行失败", "Pipeline failed"))
    return _fail(
        code,
        reason,
        f"{zh}（{raw_code}）：{detail}",
        f"{en} ({raw_code}): {detail}",
        pipeline_code=raw_code,
    )


def _run_config(pack_id: str, out_dir: Path, lang: str, params: dict[str, Any]) -> Any:
    from ..config import RunConfig

    allowed = {"concern", "strictness", "perception", "scene_route"}
    kwargs = {key: params[key] for key in allowed if key in params}
    return RunConfig(out_dir=out_dir, lang=lang, pack=pack_id, **kwargs)


def _normalize_zones(raw: Any) -> tuple[list[dict[str, Any]] | None, dict[str, Any] | None]:
    if not raw:
        return None, _fail_reason("invalid_input", "zones_missing")
    if not isinstance(raw, (list, tuple)):
        return None, _fail_reason("invalid_input", "zones_invalid", extra_zh="zones 必须是数组", extra_en="zones must be a list")
    out: list[dict[str, Any]] = []
    for item in raw:
        data = _as_dict(item)
        name = str(data.get("name") or "").strip()
        polygon = data.get("polygon")
        points: list[list[float]] = []
        if isinstance(polygon, (list, tuple)):
            for point in polygon:
                if not isinstance(point, (list, tuple)) or len(point) != 2:
                    continue
                try:
                    points.append([float(point[0]), float(point[1])])
                except (TypeError, ValueError):
                    continue
        if not name or len(points) < 3:
            return None, _fail_reason(
                "invalid_input",
                "zones_invalid",
                extra_zh=f"区域 {name or '?'} 需要 polygon 至少 3 个 [x, y] 点",
                extra_en=f"zone {name or '?'} needs a polygon with at least 3 [x, y] points",
            )
        out.append({"name": name, "polygon": points})
    return out, None


def _resolve_out_dir(
    pack_id: str,
    video_path: str,
    lang: str,
    params: dict[str, Any],
    zones: list[dict[str, Any]] | None,
) -> Path:
    """产物目录：`params.out_dir` 优先；否则按内容确定性地落在 `runs/playbook/`。

    确定性目录让内容寻址缓存有实际意义（同输入 → 同目录 → 同键 → 命中）。
    `PANOPTES_PLAYBOOK_WORKDIR` 可改根目录（测试用临时目录）。
    """
    raw = params.get("out_dir")
    if raw:
        target = Path(str(raw))
        target.mkdir(parents=True, exist_ok=True)
        return target
    root = Path(os.environ.get("PANOPTES_PLAYBOOK_WORKDIR") or (Path.cwd() / "runs" / "playbook"))
    digest = hashlib.sha256(
        json.dumps(
            {
                "pack": pack_id,
                "video": video_path,
                "lang": lang,
                "params": {k: v for k, v in params.items() if k != "out_dir"},
                "zones": zones,
            },
            sort_keys=True,
            ensure_ascii=False,
            default=str,
        ).encode("utf-8")
    ).hexdigest()[:16]
    target = root / pack_id / digest
    target.mkdir(parents=True, exist_ok=True)
    return target


def _from_run_result(result: Any, out_dir: Path, *, engine: str) -> dict[str, Any]:
    """`orchestrator.run_analysis` / `hazard_pipeline.run_hazard_analysis` → 节点输出。"""
    # 碰撞/抛洒物管线把产物写到 `<out_dir>/<video_id>_<n_frames>/`（RunResult.out_dir），
    # 不是调用方给的父目录；产物/覆盖一律按管线自己声明的目录读，避免“读空”后报 0。
    declared = Path(str(getattr(result, "out_dir", "") or ""))
    artifacts_dir = declared if declared.is_dir() else Path(out_dir)
    raw_events = getattr(result, "events", None) or []
    events = [_as_dict(item) for item in raw_events]
    events = [item for item in events if item]
    report = _as_dict(getattr(result, "report", None))
    exit_code = int(getattr(result, "exit_code", 0) or 0)
    error = str(getattr(result, "error", "") or "")
    notes = [str(item) for item in (getattr(result, "notes", None) or [])]
    warnings = [str(item) for item in (getattr(result, "warnings", None) or [])]
    payload: dict[str, Any] = {
        "events": events,
        "report": report or None,
        # 兼容 golden 等价口径：管线报告里的 ledger 也是节点台账端口。
        "ledger": (report or {}).get("ledger"),
        "coverage": _coverage_from_run_log(artifacts_dir, events),
        "usage": _usage_from_run_log(artifacts_dir),
        "artifacts": _artifact_paths(artifacts_dir),
        "notes": notes,
        "warnings": warnings,
        "exit_code": exit_code,
        "engine": engine,
    }
    if exit_code == 0:
        return _ok(**payload)

    # 退出码语义（契约见 specs/001-pipeline-engine/contracts/cli.md）
    # 2 不可读 / 5 无凭证：没有产生任何分析；其余是“跑过但不完整”。
    if exit_code in (2, 5) and not events and not report:
        code = "unavailable"
        reason = "video_unreadable" if exit_code == 2 else "credentials_missing"
        return _fail_reason(code, reason, extra_zh=error, extra_en=error)
    if exit_code == 4 and not events and not report:
        return _fail_reason("parse_error", "pipeline_error", extra_zh=error or "全部候选解析失败", extra_en=error or "all candidates failed to parse")
    code, reason = {
        2: ("unavailable", "video_unreadable"),
        3: ("budget_exceeded", "pipeline_budget_exhausted"),
        4: ("parse_error", "pipeline_parse_failed"),
        5: ("unavailable", "credentials_missing"),
        6: ("parse_error", "pipeline_redline"),
        7: ("unavailable", "pipeline_render_partial"),
    }.get(exit_code, ("unavailable", "pipeline_incomplete"))
    zh, en = {
        "video_unreadable": ("视频不可解码，仅保留了已产出的部分结果", "Video is not decodable; only partial results were kept"),
        "credentials_missing": ("没有可用的大模型凭证，模型复核未执行", "No usable model credentials; model review did not run"),
        "pipeline_budget_exhausted": ("预算触顶，分析按降级档完成", "Budget exhausted; analysis finished in degraded mode"),
        "pipeline_parse_failed": ("部分候选解析失败，结论可能不完整", "Some candidates failed to parse; conclusions may be incomplete"),
        "pipeline_redline": ("报告触发措辞红线，正文可能缺失", "Report hit a wording red line; body may be missing"),
        "pipeline_render_partial": ("标注视频渲染部分失败，分析本身已完成", "Annotated video rendering partially failed; analysis itself completed"),
        "pipeline_incomplete": ("管线未完整结束", "Pipeline did not complete"),
    }.get(reason, ("管线未完整结束", "Pipeline did not complete"))
    return _degrade(code, reason, f"{zh}：{error}" if error else zh, f"{en}: {error}" if error else en, **payload)


def _from_stats_result(result: Any, out_dir: Path) -> dict[str, Any]:
    ledger = [_as_dict(row) for row in (getattr(result, "ledger", None) or [])]
    ledger = [row for row in ledger if row]
    samples = int(getattr(result, "samples", 0) or 0)
    duration = float(getattr(result, "duration_s", 0.0) or 0.0)
    sample_fps = round(samples / duration, 3) if duration > 0 else None
    coverage = {
        # 统计包在整段时长上按固定步长采样：时长覆盖 100%，但时间精度是“采样级”。
        "duration_ratio": 1.0 if duration > 0 else None,
        "fine_ratio": None,
        "sampled_frames": samples,
        "sample_fps": sample_fps,
        "basis": "uniform_sampling",
        "observed_counts": {"ledger_rows": len(ledger), "events": 0},
        "source": "stats_pipeline.scan",
    }
    notes = [str(item) for item in (getattr(result, "notes", None) or [])]
    return _ok(
        # 统计包不产出事件清单（analysis_mode=statistics）：events 恒为空，
        # 真实结果在 ledger 端口；不要让下游把台账当事件。
        events=[],
        events_note_zh="统计型场景包不产出事件清单，结果在 ledger（台账）端口",
        events_note_en="Statistics packs produce no event list; results are on the ledger port",
        ledger=ledger,
        summary=_as_dict(getattr(result, "summary", None)),
        coverage=coverage,
        report=_read_reports(out_dir),
        usage={
            "frames": samples,
            "usd": None,
            "calls": None,
            "source": "stats_pipeline: no model calls in ledger mode",
        },
        artifacts=_artifact_paths(out_dir),
        notes=notes,
        engine="stats_pipeline.run_statistics",
    )


def _from_zone_result(result: Any, out_dir: Path) -> dict[str, Any]:
    events = [_as_dict(item) for item in (getattr(result, "events", None) or [])]
    events = [item for item in events if item]
    tracks = [_as_dict(item) for item in (getattr(result, "tracks", None) or [])]
    train_intervals = [
        _as_dict(item) for item in (getattr(result, "train_intervals", None) or [])
    ]
    samples = int(getattr(result, "samples", 0) or 0)
    duration = float(getattr(result, "duration_s", 0.0) or 0.0)
    coverage = {
        "duration_ratio": 1.0 if duration > 0 else None,
        "fine_ratio": None,
        "sampled_frames": samples,
        "sample_fps": round(samples / duration, 3) if duration > 0 else None,
        "basis": "uniform_sampling",
        "observed_counts": {
            "events": len(events),
            "tracks": len(tracks),
            "train_intervals": len(train_intervals),
        },
        "source": "zone_pipeline.scan",
    }
    notes = [str(item) for item in (getattr(result, "notes", None) or [])]
    calls = getattr(result, "calls", None)
    return _ok(
        events=events,
        # 兼容 golden 等价口径：监测包的 tracks 在台账端口上也叫 ledger。
        ledger=tracks,
        tracks=tracks,
        train_intervals=train_intervals,
        coverage=coverage,
        report=_read_reports(out_dir),
        usage={"frames": samples, "usd": None, "calls": calls, "source": "zone_pipeline"},
        artifacts=_artifact_paths(out_dir),
        notes=notes,
        engine="zone_pipeline.run_zone_monitoring",
    )


def _call_pipeline(
    pack: Any,
    video_path: str,
    out_dir: Path,
    lang: str,
    params: dict[str, Any],
    zones: list[dict[str, Any]] | None,
) -> dict[str, Any]:
    """按 pack 的 `analysis_mode` 调**既有真实入口**。"""
    pack_id = str(pack.id)
    mode = str(getattr(pack, "analysis_mode", "collision") or "collision")
    count_frames = bool(params.get("count_frames", True))
    render_hud = bool(params.get("render_hud", False))

    if mode == "statistics":
        from ..pipeline import stats_pipeline

        result = stats_pipeline.run_statistics(
            video_path,
            out_dir=str(out_dir),
            pack=pack,
            lang=lang,
            render_hud=render_hud,
        )
        return _from_stats_result(result, out_dir)

    if mode == "monitoring":
        from ..pipeline import zone_pipeline

        result = zone_pipeline.run_zone_monitoring(
            video_path,
            zones=list(zones or []),
            out_dir=str(out_dir),
            pack=pack,
            lang=lang,
            render_hud=render_hud,
        )
        return _from_zone_result(result, out_dir)

    cfg = _run_config(pack_id, out_dir, lang, params)
    if mode == "hazard":
        from ..pipeline import hazard_pipeline

        result = hazard_pipeline.run_hazard_analysis(
            video_path, cfg, pack, None, count_frames=count_frames
        )
        return _from_run_result(result, out_dir, engine="hazard_pipeline.run_hazard_analysis")

    from ..pipeline import orchestrator

    result = orchestrator.run_analysis(
        video_path, cfg, pack=pack, count_frames=count_frames
    )
    return _from_run_result(result, out_dir, engine="orchestrator.run_analysis")


# ---------------------------------------------------------------------------
# 节点 handler：输入 / 时间范围
# ---------------------------------------------------------------------------


def handle_video_input(node: Any, inputs: dict[str, Any]) -> dict[str, Any]:
    """`video.input`：把上下文里的视频引用归一化成带时长的 VideoRef。

    调用方已给 `duration_s` 时直接采信（标注 `source="caller"`，不额外跑 ffprobe）；
    否则用既有 `media.probe` 读真实时长。不可读就 `unavailable`，不编一个 0 秒。
    """
    ref = inputs.get("video")
    if ref is None:
        ref = inputs.get("video_path")
    resolved = _require_video_path(
        ref,
        zh="缺少视频输入（video / video_path）",
        en="Missing video input (video / video_path)",
    )
    if isinstance(resolved, dict):
        return resolved
    path, info = resolved
    target = Path(path)
    if not target.is_file():
        return _fail(
            "not_found",
            "video_not_found",
            f"视频文件不存在：{path}",
            f"Video file not found: {path}",
        )
    duration = info.get("duration_s")
    if duration is not None:
        try:
            duration_s = float(duration)
        except (TypeError, ValueError):
            duration_s = 0.0
        if duration_s <= 0:
            return _fail(
                "invalid_input",
                "video_duration_invalid",
                f"调用方给出的 duration_s 非法：{duration!r}",
                f"Caller-provided duration_s is invalid: {duration!r}",
            )
        video = {
            "path": path,
            "duration_s": round(duration_s, 3),
            "fps": info.get("fps"),
            "width": info.get("width"),
            "height": info.get("height"),
            "n_frames": info.get("n_frames"),
            "video_id": str(info.get("video_id") or ""),
            "source": "caller",
        }
        return _ok(video=video)

    probed = _probe_video(path)
    if probed.get("status") != "ok":
        return probed
    return probed


def handle_time_scope(node: Any, inputs: dict[str, Any]) -> dict[str, Any]:
    """`time.scope`：给下游一个显式时间窗；不给参数就声明“全片/时长未知”。"""
    params = dict(getattr(node, "params", None) or {})
    info = _video_info(inputs.get("video"))
    raw_video = inputs.get("video")
    video = dict(info)
    if not video.get("path"):
        return _fail(
            "invalid_input",
            "video_path_missing",
            "缺少视频输入（video.path）",
            "Missing video input (video.path)",
        )
    duration = info.get("duration_s")
    try:
        duration_s = float(duration) if duration is not None else None
    except (TypeError, ValueError):
        duration_s = None

    t0_raw = params.get("t0")
    t1_raw = params.get("t1")
    try:
        t0 = float(t0_raw) if t0_raw is not None else 0.0
        t1 = float(t1_raw) if t1_raw is not None else duration_s
    except (TypeError, ValueError):
        return _fail_reason("invalid_input", "scope_invalid", extra_zh=f"t0={t0_raw!r} t1={t1_raw!r}", extra_en=f"t0={t0_raw!r} t1={t1_raw!r}")
    if t0 < 0:
        return _fail_reason("invalid_input", "scope_invalid", extra_zh="t0 不能为负", extra_en="t0 must not be negative")
    if t1 is not None and t1 <= t0:
        return _fail_reason("invalid_input", "scope_invalid", extra_zh=f"t1({t1}) 必须大于 t0({t0})", extra_en=f"t1({t1}) must be greater than t0({t0})")
    if t1 is not None and duration_s is not None and t1 > duration_s + 1e-6:
        return _fail_reason(
            "invalid_input",
            "scope_invalid",
            extra_zh=f"t1({t1}) 超出视频时长({duration_s})",
            extra_en=f"t1({t1}) exceeds video duration ({duration_s})",
        )
    window = {
        "t0": t0,
        "t1": t1,
        "duration_s": duration_s,
        "basis": "params" if (t0_raw is not None or t1_raw is not None) else (
            "full_clip" if duration_s else "duration_unknown"
        ),
    }
    if isinstance(raw_video, dict):
        merged = dict(raw_video)
        merged.update(video)
        video = merged
    return _ok(video=video, window=window)


# ---------------------------------------------------------------------------
# 节点 handler：6 个 skill.*（真实管线）
# ---------------------------------------------------------------------------


_SKILL_PARAM_ALLOWLIST = frozenset({
    "lang",
    "out_dir",
    "count_frames",
    "render_hud",
    "zones",
    "concern",
    "strictness",
    "perception",
    "scene_route",
})


def handle_skill(node: Any, inputs: dict[str, Any]) -> dict[str, Any]:
    """`skill.<pack_id>`：把节点参数映射到现有管线，输出按端口映射。

    - 参数只读白名单；未知参数如实回显在 `ignored_params`（不执行、不透传）。
    - 缺视频 → `invalid_input`；路径不是本地文件 → `not_found`；
    - 监测包缺 `zones` → `invalid_input`（默认轨道带属平台/agent 决策，不在此生成）；
    - 管线异常/权重缺失/凭证缺失 → 结构化失败码，绝不返回空 events 冒充“无事件”。
    """
    node_type = str(getattr(node, "type", "") or "")
    pack_id = node_type.split(".", 1)[1] if "." in node_type else ""
    if pack_id not in SKILL_PACKS:
        return _fail(
            "invalid_input",
            "unknown_skill_pack",
            f"未知技能节点：{node_type!r}（可用：{', '.join(SKILL_PACKS)}）",
            f"Unknown skill node: {node_type!r} (available: {', '.join(SKILL_PACKS)})",
        )
    params = dict(getattr(node, "params", None) or {})
    ignored = sorted(key for key in params if key not in _SKILL_PARAM_ALLOWLIST)
    lang = str(params.get("lang", "zh") or "zh")
    if lang not in ("zh", "en"):
        return _fail_reason("invalid_input", "invalid_lang", extra_zh=repr(lang), extra_en=repr(lang))

    resolved = _require_video_path(
        inputs.get("video"),
        zh="缺少视频输入（video.path）",
        en="Missing video input (video.path)",
    )
    if isinstance(resolved, dict):
        return resolved
    path, _info = resolved
    target = Path(path)
    if not target.is_file():
        # 平台可能传的是资产 id/URL：如实说明适配器边界，而不是当成“没有事件”。
        pathlike = target.is_absolute() or "/" in path or "\\" in path or bool(target.suffix)
        reason = "video_not_found" if pathlike else "video_not_local"
        return _fail_reason(
            "not_found" if reason == "video_not_found" else "unavailable",
            reason,
            extra_zh=str(target),
            extra_en=str(target),
        )

    zones: list[dict[str, Any]] | None = None
    if pack_id in _MONITORING_PACKS:
        zones, error = _normalize_zones(params.get("zones"))
        if error is not None:
            return error

    try:
        from ..scenario import loader as scenario_loader

        pack = scenario_loader.load(pack_id)
    except Exception as exc:  # noqa: BLE001 - 包不可加载必须如实降级
        return _fail_reason(
            "unavailable",
            "pack_unavailable",
            extra_zh=f"{type(exc).__name__}: {exc}",
            extra_en=f"{type(exc).__name__}: {exc}",
        )

    out_dir = _resolve_out_dir(pack_id, path, lang, params, zones)
    try:
        output = _call_pipeline(pack, path, out_dir, lang, params, zones)
    except Exception as exc:  # noqa: BLE001 - 管线异常必须转结构化状态
        return _map_exception(exc)

    if output.get("status") == "ok":
        output["pack_id"] = pack_id
        output["analysis_mode"] = str(getattr(pack, "analysis_mode", "") or "")
        output["params"] = {
            key: value for key, value in params.items() if key in _SKILL_PARAM_ALLOWLIST
        }
        if ignored:
            output["ignored_params"] = ignored
        output.setdefault("events", [])
    return output


# ---------------------------------------------------------------------------
# 节点 handler：证据 / Claim / 报告
# ---------------------------------------------------------------------------


def _event_window(event: dict[str, Any]) -> tuple[float | None, float | None]:
    for start_key, end_key in (("t_start", "t_end"), ("t_enter", "t_exit")):
        if start_key in event or end_key in event:
            try:
                start = float(event.get(start_key)) if event.get(start_key) is not None else None
                end = float(event.get(end_key)) if event.get(end_key) is not None else None
            except (TypeError, ValueError):
                return None, None
            return start, end
    return None, None


def _event_id(event: dict[str, Any], index: int) -> str:
    return str(event.get("event_id") or event.get("id") or f"item_{index}")


def _event_evidence(event: dict[str, Any]) -> dict[str, Any]:
    """从事件里取**已经存在**的证据三元组；不补、不猜。"""
    evidence = event.get("evidence") if isinstance(event.get("evidence"), dict) else {}
    frames = [str(item) for item in (evidence.get("frames") or []) if item]
    if not frames:
        for key in ("crop", "context_frame", "train_crop"):
            if event.get(key):
                frames.append(str(event[key]))
    measurement = evidence.get("measurement")
    if measurement is None and isinstance(event.get("measurement"), dict):
        measurement = event.get("measurement")
    quotes = [str(item) for item in (evidence.get("model_quotes") or []) if item]
    if not quotes and event.get("model_quote"):
        quotes = [str(event["model_quote"])]
    missing: list[str] = []
    if not frames:
        missing.append("frames")
    if measurement is None:
        missing.append("measurement")
    if not quotes:
        missing.append("model_quotes")
    return {
        "frames": frames,
        "measurement": measurement if isinstance(measurement, dict) else measurement,
        "model_quotes": quotes,
        "missing": missing,
        "complete": not missing,
    }


def handle_evidence_bind(node: Any, inputs: dict[str, Any]) -> dict[str, Any]:
    """`evidence.bind`：把事件的证据三元组汇总成证据包（缺项如实列出）。"""
    raw_events = inputs.get("events")
    if raw_events is None:
        return _fail(
            "unavailable",
            "events_missing",
            "上游未产出 events，无法绑定证据（原因见上游节点状态）",
            "Upstream produced no events; evidence cannot be bound (see upstream node status)",
        )
    if not isinstance(raw_events, (list, tuple)):
        return _fail(
            "invalid_input",
            "events_not_list",
            f"events 必须是数组，实际 {type(raw_events).__name__}",
            f"events must be a list, got {type(raw_events).__name__}",
        )
    items: list[dict[str, Any]] = []
    total_missing = 0
    for index, raw in enumerate(raw_events):
        event = _as_dict(raw)
        if not event:
            continue
        event_id = _event_id(event, index)
        evidence = _event_evidence(event)
        if evidence["missing"]:
            total_missing += 1
        items.append({"event_id": event_id, "ref": f"evref:{event_id}", **evidence})
    return _ok(
        evidence={
            "items": items,
            "complete": total_missing == 0,
            "incomplete_total": total_missing,
            "source": "events",
        }
    )


_NEGATION_MARKERS = (
    "未接触",
    "未见接触",
    "未看到接触",
    "没有接触",
    "并无接触",
    "无接触",
    "未贴合",
    "未发生碰撞",
    "没有碰撞",
    "未见碰撞",
    "no contact",
    "not contact",
    "did not touch",
    "no collision",
)


def _claim_status(event: dict[str, Any]) -> str:
    """Claim 级别只沿用事件自己声明的状态，**永不升级**；缺省按 suspected。"""
    raw = str(event.get("status") or event.get("state") or "").strip().lower()
    if raw == "confirmed":
        return "confirmed"
    if raw in ("suspected", "suspect"):
        return "suspected"
    if raw in ("observation", "observed"):
        return "observation"
    return "suspected"


def _event_conflicts(event_id: str, event: dict[str, Any]) -> list[dict[str, Any]]:
    """冲突并列保留：管线显式冲突 + 测量/模型原话的否定词启发式。"""
    conflicts: list[dict[str, Any]] = []
    explicit = event.get("conflicts")
    if isinstance(explicit, (list, tuple)):
        for raw in explicit:
            item = _as_dict(raw)
            if not item:
                continue
            item.setdefault("event_id", event_id)
            item.setdefault("source", "pipeline")
            conflicts.append(item)
    evidence = event.get("evidence") if isinstance(event.get("evidence"), dict) else {}
    quotes = [str(item) for item in (evidence.get("model_quotes") or []) if item]
    measurement = evidence.get("measurement") if isinstance(evidence.get("measurement"), dict) else {}
    verdict = str(measurement.get("verdict") or "")
    impact = measurement.get("impact_detected")
    if (verdict in ("collision", "near_miss") or impact is True) and quotes:
        negated = [q for q in quotes if any(marker in q.lower() for marker in _NEGATION_MARKERS)]
        if negated:
            conflicts.append({
                "event_id": event_id,
                "kind": "measurement_vs_model",
                "method": "negation_keyword_heuristic",
                "measurement": {
                    "verdict": verdict,
                    "impact_detected": impact,
                    "validity": measurement.get("validity"),
                },
                "model_quotes": negated,
                "resolution": "并列保留，不自动判定哪一方正确",
            })
    return conflicts


def handle_claim_emit(node: Any, inputs: dict[str, Any]) -> dict[str, Any]:
    """`claim.emit`：把事件与证据转成 Claim，**不升级**状态、冲突并列保留。

    越级 `confirmed` 由 `execute_flow` 按 `flow.claim_ceiling` 强制拒绝；
    本 handler 只负责如实搬运，不做第二次放宽。
    """
    raw_events = inputs.get("events")
    if raw_events is None:
        return _fail(
            "unavailable",
            "events_missing",
            "上游未产出 events，无法生成 Claim（不得把缺失当成“没有事件”）",
            "Upstream produced no events; claims cannot be emitted (absence is not 'no events')",
        )
    if not isinstance(raw_events, (list, tuple)):
        return _fail(
            "invalid_input",
            "events_not_list",
            f"events 必须是数组，实际 {type(raw_events).__name__}",
            f"events must be a list, got {type(raw_events).__name__}",
        )
    raw_evidence = inputs.get("evidence")
    evidence_items = (
        raw_evidence.get("items")
        if isinstance(raw_evidence, dict) and isinstance(raw_evidence.get("items"), list)
        else []
    )
    evidence_index = {
        str(item.get("event_id")): item
        for item in (_as_dict(entry) for entry in evidence_items)
        if item
    }

    claims: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []
    for index, raw in enumerate(raw_events):
        event = _as_dict(raw)
        if not event:
            continue
        event_id = _event_id(event, index)
        start, end = _event_window(event)
        kind = str(event.get("type") or event.get("kind") or "event")
        span_zh = f"{start:.2f}–{end:.2f}s" if start is not None and end is not None else "时间未知"
        span_en = f"{start:.2f}-{end:.2f}s" if start is not None and end is not None else "time unknown"
        evidence_entry = evidence_index.get(event_id) or {}
        claims.append({
            "id": f"claim_{event_id}",
            "event_id": event_id,
            "kind": kind,
            "status": _claim_status(event),
            "t_start": start,
            "t_end": end,
            "statement_zh": f"{span_zh} 的记录项 {event_id}（类型 {kind}）",
            "statement_en": f"Recorded item {event_id} at {span_en} (type {kind})",
            "evidence_ref": evidence_entry.get("ref"),
            "evidence_complete": bool(evidence_entry.get("complete")),
        })
        conflicts.extend(_event_conflicts(event_id, event))
    return _ok(
        claims=claims,
        conflicts=conflicts,
        claim_note_zh="Claim 级别沿用事件自身状态，未做升级；冲突项并列保留",
        claim_note_en="Claim levels copy the event's own state with no upgrading; conflicts are kept side by side",
    )


def handle_report_compose(node: Any, inputs: dict[str, Any]) -> dict[str, Any]:
    """`report.compose`：把 Claim 与覆盖写成双语摘要（不产生新的分析结论）。"""
    claims = inputs.get("claims")
    coverage = inputs.get("coverage")
    if not isinstance(claims, list) or not isinstance(coverage, dict):
        return _fail(
            "unavailable",
            "upstream_incomplete",
            "上游未同时产出 Claim 与覆盖记录，无法生成摘要（不做无依据的结论）",
            "Upstream did not produce both claims and coverage; refusing to compose an unsupported summary",
        )
    complete = sum(1 for claim in claims if isinstance(claim, dict) and claim.get("evidence_complete"))
    duration_ratio = coverage.get("duration_ratio")
    counts = coverage.get("observed_counts") if isinstance(coverage.get("observed_counts"), dict) else {}
    limitations: list[str] = []
    if complete < len(claims):
        limitations.append(
            f"{len(claims) - complete} 项 Claim 证据不完整，不得作为 confirmed 依据 / "
            f"{len(claims) - complete} claims lack complete evidence and cannot support confirmed"
        )
    if duration_ratio is None:
        limitations.append(
            "覆盖率未知（管线未提供覆盖记录）/ coverage unknown (pipeline provided no coverage record)"
        )
    else:
        limitations.append(
            f"时长覆盖 {duration_ratio:.0%} / duration coverage {duration_ratio:.0%}"
        )
    zh_lines = [
        "# 场景 Playbook 执行摘要",
        "",
        f"- Claim：{len(claims)} 项（证据齐备 {complete} 项）",
        f"- 时长覆盖：{'未知' if duration_ratio is None else f'{duration_ratio:.1%}'}",
        f"- 采样帧：{coverage.get('sampled_frames', '未知')}",
        f"- 观测计数：{json.dumps(counts, ensure_ascii=False, sort_keys=True)}",
        "",
        "## Claim 清单",
    ]
    if claims:
        for claim in claims:
            if not isinstance(claim, dict):
                continue
            zh_lines.append(
                f"- [{claim.get('status', 'suspected')}] {claim.get('statement_zh', claim.get('id', '?'))}"
                f"（证据{'齐备' if claim.get('evidence_complete') else '不完整'}）"
            )
    else:
        zh_lines.append("- 本次未产出 Claim（统计型包请以台账为准）")
    zh_lines += ["", "## 已知局限", *[f"- {item.split(' / ')[0]}" for item in limitations], ""]
    zh_lines.append("> 本摘要由 Playbook 的 `report.compose` 节点生成，不替代场景管线的正式报告。")

    en_lines = [
        "# Scenario playbook execution summary",
        "",
        f"- Claims: {len(claims)} ({complete} with complete evidence)",
        f"- Duration coverage: {'unknown' if duration_ratio is None else f'{duration_ratio:.1%}'}",
        f"- Sampled frames: {coverage.get('sampled_frames', 'unknown')}",
        f"- Observed counts: {json.dumps(counts, ensure_ascii=False, sort_keys=True)}",
        "",
        "## Claims",
    ]
    if claims:
        for claim in claims:
            if not isinstance(claim, dict):
                continue
            en_lines.append(
                f"- [{claim.get('status', 'suspected')}] {claim.get('statement_en', claim.get('id', '?'))}"
                f" (evidence {'complete' if claim.get('evidence_complete') else 'incomplete'})"
            )
    else:
        en_lines.append("- No claims were emitted (statistics packs report their ledger instead)")
    en_lines += ["", "## Known limitations", *[f"- {item.split(' / ')[-1]}" for item in limitations], ""]
    en_lines.append("> Generated by the playbook `report.compose` node; not a replacement for the pipeline report.")

    return _ok(
        report={
            "zh": "\n".join(zh_lines),
            "en": "\n".join(en_lines),
            "claims": len(claims),
            "claims_complete": complete,
            "coverage": coverage,
            "limitations": limitations,
            "source": "playbook.report.compose",
        }
    )


# ---------------------------------------------------------------------------
# 注册
# ---------------------------------------------------------------------------

_BUILTIN_REGISTERED = False


def register_builtin_handlers() -> list[str]:
    """注册首批 handler（幂等）。

    - 6 个 `skill.*` → 既有真实管线；
    - `video.input` / `time.scope` / `evidence.bind` / `claim.emit` / `report.compose`
      是 Playbook 层的确定性节点实现；
    - `human.confirm` **不注册**：没有交互通道时由 `execute_flow` 按 checkpoint 语义处置，
      注册一个“自动批准”的 handler 等于伪造人工确认。
    """
    global _BUILTIN_REGISTERED
    mapping: dict[str, Handler] = {
        "video.input": handle_video_input,
        "time.scope": handle_time_scope,
        "evidence.bind": handle_evidence_bind,
        "claim.emit": handle_claim_emit,
        "report.compose": handle_report_compose,
    }
    for pack_id in SKILL_PACKS:
        mapping[f"skill.{pack_id}"] = handle_skill
    for node_type, handler in mapping.items():
        register_handler(node_type, handler, replace=True, version=ADAPTER_VERSION)
    _BUILTIN_REGISTERED = True
    return list_handlers()


register_builtin_handlers()


__all__ = [
    "ADAPTER_VERSION",
    "AdapterError",
    "FAILURE_CODES",
    "Handler",
    "SKILL_PACKS",
    "clear_handlers",
    "get_handler",
    "handle_claim_emit",
    "handle_evidence_bind",
    "handle_report_compose",
    "handle_skill",
    "handle_time_scope",
    "handle_video_input",
    "is_known_failure",
    "list_handlers",
    "register_builtin_handlers",
    "register_handler",
    "tool_version",
]
