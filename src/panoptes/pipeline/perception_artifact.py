"""落盘 `perception.json`（spec 008 T034）。

事件 JSON 只放摘要；完整轨迹/测量序列放这里。没跑感知时**不生成文件**，
报告据此写"未提供"，而不是伪造一份空档案。
"""

from __future__ import annotations

import json
from pathlib import Path

from ..models.profile import VideoProfile


def write(
    out_dir: str | Path,
    profile: VideoProfile,
    plan,
    measure,
    *,
    run_id: str = "",
) -> Path | None:
    run = getattr(measure, "perception", None)
    scene = getattr(run, "scene", None) if run is not None else None
    if run is None or scene is None:
        return None
    from datetime import datetime

    from ..perception.engine import record_measurement

    rid = run_id or f"{profile.video_id}_{profile.n_frames}"
    record = record_measurement(
        run,
        scene=scene,
        calibration=getattr(run, "calibration", None),
        run_id=rid,
        video_id=profile.video_id,
        generated_at=datetime.now().astimezone().isoformat(timespec="seconds"),
    )
    # 标定缺失时 record_measurement 可能拿到 None；用无度量档案兜底（明确写原因）。
    if record.calibration is None:
        from ..perception.geometry import default_calibration

        record.calibration = default_calibration(scene.camera_mode)
    payload = record.model_dump(mode="json", by_alias=True)
    path = Path(out_dir) / "perception.json"
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return path
