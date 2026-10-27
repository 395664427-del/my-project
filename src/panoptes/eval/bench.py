"""分层评测执行器：清单 + GT + 运行产物 → 指标/门禁/对比表。

两种模式：
- **fixture/回放**（默认推荐 CI）：`predictions_dir` 下每个 case_id 一个运行目录；
- **真实评测**：显式 `--allow-cost`，逐段调用 `run_analysis`（会产生费用，不默认执行）。
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import jsonschema
import yaml

from . import fingerprint as fp
from . import metrics as metrics_mod
from . import report as report_mod
from .normalize import Prediction, load_predictions

REPO = Path(__file__).resolve().parents[3]
SCHEMA = (
    REPO / "specs" / "008-traffic-accident-quality" / "contracts"
    / "benchmark-manifest.schema.json"
)


@dataclass
class BenchResult:
    out_dir: Path
    metrics: dict
    failures: list[str]
    fingerprint: dict
    report_md: str = ""
    errors: list[str] = field(default_factory=list)


def run(
    *,
    manifest_path: str | Path,
    gt_path: str | Path,
    predictions_dir: str | Path | None = None,
    out_dir: str | Path | None = None,
    allow_cost: bool = False,
    cfg=None,
    case_filter: list[str] | None = None,
) -> BenchResult:
    manifest_path = Path(manifest_path)
    gt_path = Path(gt_path)
    manifest = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    jsonschema.validate(manifest, schema)
    gt = yaml.safe_load(gt_path.read_text(encoding="utf-8"))
    gt_videos = {v["id"]: v for v in gt.get("videos") or []}
    if not gt_videos:
        raise ValueError(f"GT 文件没有 videos 条目：{gt_path}")

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out = Path(out_dir) if out_dir else REPO / "eval" / "runs" / stamp
    out.mkdir(parents=True, exist_ok=True)
    cases: list[metrics_mod.CaseResult] = []
    errors: list[str] = []
    wanted = set(case_filter or [])

    for case in manifest["cases"]:
        if wanted and case["case_id"] not in wanted:
            continue
        gt_entry = gt_videos.get(case["gt_ref"])
        if gt_entry is None:
            errors.append(f"{case['case_id']}: gt_ref {case['gt_ref']!r} 不存在")
            continue
        case_result = metrics_mod.CaseResult(
            case_id=case["case_id"],
            scene_type=case["scene_type"],
            camera_mode=case["camera_mode"],
            hard_negative=bool(case["hard_negative"]),
            duration_s=float(gt_entry.get("duration_s") or 0.0),
            gt_events=list(gt_entry.get("events") or []),
        )
        preds: list[Prediction] = []
        if predictions_dir is not None:
            run_dir = Path(predictions_dir) / case["case_id"]
            if (run_dir / "events.json").exists():
                preds = load_predictions(run_dir)
            else:
                case_result.errors.append(f"缺预测产物：{run_dir}")
        elif allow_cost:
            preds = _run_case(case, gt_entry, cfg, out)
        else:
            case_result.errors.append("无 predictions_dir 且未 --allow-cost：未执行")
        case_result.predictions = preds
        cases.append(case_result)

    metrics = metrics_mod.evaluate(cases)
    failures = report_mod.gate_failures(
        metrics,
        required_cases=len(cases) if wanted else len(manifest["cases"]),
    )
    fingerprint = fp.build(
        manifest_path=manifest_path,
        gt_path=gt_path,
        perception_cfg=_jsonable_config(cfg),
        prompt_versions=getattr(cfg, "_prompt_versions", []) if cfg is not None else [],
    )
    text = report_mod.render(
        metrics, benchmark_id=manifest["benchmark_id"],
        gt_version=manifest["gt_version"], fingerprint=fingerprint,
    )
    (out / "metrics.json").write_text(
        json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (out / "fingerprint.json").write_text(
        json.dumps(fingerprint, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (out / "report.md").write_text(text, encoding="utf-8")
    return BenchResult(
        out_dir=out, metrics=metrics, failures=failures,
        fingerprint=fingerprint, report_md=text, errors=errors,
    )


def _jsonable_config(cfg) -> dict:
    if cfg is None or not hasattr(cfg, "__dict__"):
        return {}
    out = {}
    for key, value in vars(cfg).items():
        if isinstance(value, (str, int, float, bool)) or value is None:
            out[key] = value
        elif isinstance(value, Path):
            out[key] = str(value)
    return out


def _run_case(case: dict, gt_entry: dict, cfg, out: Path) -> list[Prediction]:
    from ..config import RunConfig
    from ..pipeline.orchestrator import run_analysis

    from dataclasses import replace

    video = _resolve_video(gt_entry)
    if video is None:
        return []
    base = cfg or RunConfig()
    case_cfg = replace(
        base,
        out_dir=out / "runs" / case["case_id"],
        perception="on",
    )
    try:
        result = run_analysis(str(video), case_cfg)
    except Exception:
        return []
    if result.out_dir.exists():
        return load_predictions(result.out_dir)
    return []


def _resolve_video(gt_entry: dict) -> Path | None:
    file_name = str(gt_entry.get("file") or "")
    if not file_name:
        return None
    for base in (REPO / "eval" / "videos", REPO / "eval" / "hazard"):
        p = base / file_name
        if p.exists():
            return p
    return None
