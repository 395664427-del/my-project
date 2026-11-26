"""US1：摩托车—MPV 真实碰撞必须 confirmed（零 token 感知链路）。

跳过条件：种子视频未通过 git-lfs 拉取（文件不存在或过小）。这不是"测试失败"，
而是"证据不在场"——不能因此把用例改成通过。
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import jsonschema
import pytest

from panoptes.media.probe import probe
from panoptes.models.candidate import Candidate, CandidateSource
from panoptes.perception import engine, geometry, manifest, scene
from panoptes.scenario import loader

REPO = Path(__file__).resolve().parents[2]
VIDEO = REPO / "eval" / "videos" / "motorcycle_into_van.mp4"


def _require_video() -> str:
    if not VIDEO.exists() or VIDEO.stat().st_size < 1_000_000:
        pytest.skip("种子视频未拉取（git-lfs）：证据不在场，不用空文件冒充")
    return str(VIDEO)


@pytest.mark.integration
def test_motorcycle_crash_is_confirmed_with_valid_measurement(tmp_path):
    video = _require_video()
    pack = loader.load("traffic")
    profile = probe(video, count_frames=False)
    route = scene.route(video, profile, pack)
    calibration = geometry.load_calibration(None, mode=route.camera_mode)
    cand = Candidate(
        t_start=0.5, t_end=3.5, source=CandidateSource.MODEL_SWEEP, dynamics="碰撞候选"
    )
    run = engine.analyze_candidates(
        video, profile, [cand], pack,
        scene=route, calibration=calibration, manifest=manifest.load_manifest(),
    )
    assert run.available, run.notes
    outcome = run.outcomes[0]
    dec = outcome.decision
    assert dec.state.value == "confirmed_collision", (
        f"摩托车正样本未被确认：{dec.state}；notes={outcome.notes}"
    )
    m = dec.measurement
    assert m.validity.value == "valid"
    assert m.impact_detected is True
    assert m.post_impact_cue, "confirmed collision 必须有碰撞后证据"
    assert m.identity_distinct is True
    assert m.track_coverage >= 0.70
    assert m.gap_min_px is not None and m.gap_min_px <= 2.0
    assert dec.t_contact_est is not None and 0.5 <= dec.t_contact_est <= 3.5
    classes = {t.class_name for t in outcome.tracks}
    assert "motorcycle" in classes or "person" in classes, f"涉事轨迹类别={classes}"

    # 证据落盘：perception.json 通过 008 契约校验
    from panoptes.pipeline import perception_artifact

    path = perception_artifact.write(tmp_path, profile, None, SimpleNamespace(perception=run))
    assert path is not None and path.exists()
    schema = json.loads(
        (REPO / "specs" / "008-traffic-accident-quality" / "contracts"
         / "perception-evidence.schema.json").read_text(encoding="utf-8")
    )
    jsonschema.validate(json.loads(path.read_text(encoding="utf-8")), schema)
