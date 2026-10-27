"""观影包 1.1：perception 层、轨迹元数据与旧包回退。"""

from __future__ import annotations

from types import SimpleNamespace

from panoptes.models.player_package import (
    LAYER_KEYS,
    LayerState,
    PackageBoxTrack,
    PlayerPackage,
)
from panoptes.models.profile import AnalysisPlan, VideoProfile
from panoptes.pipeline import player_package as pp
from panoptes.perception.geometry import default_calibration
from panoptes.models.scene import CameraMode, SceneProfile, SceneType


def _profile() -> VideoProfile:
    return VideoProfile(
        video_id="v1", path="v1.mp4", n_frames=300, fps=30,
        width=1280, height=720,
    )


def _plan() -> AnalysisPlan:
    return AnalysisPlan(window_s=5, stride_s=2, fps=10, width=640)


def _run():
    scene = SceneProfile(
        route_id="dashcam_general", camera_mode=CameraMode.DASHCAM,
        scene_type=SceneType.OTHER, width=1280, height=720, notes=["unit"],
    )
    trk = SimpleNamespace(
        track_id=7, class_name="motorcycle", t_start=1.0, t_end=2.0,
        state=SimpleNamespace(value="confirmed"),
        quality=SimpleNamespace(
            model_dump=lambda **_: {"detection_support": 0.9, "lost_frames": 0}
        ),
        reid_count=0, previous_track_id=None,
        frames=[
            SimpleNamespace(t_s=1.0, bbox=[10, 20, 30, 40], score=0.9),
        ],
    )
    ev = SimpleNamespace(
        pair_track_ids=[7, 8], method="scale_ttc",
        validity=SimpleNamespace(value="valid"), invalid_reason=None,
        gap_min_px=0.0, gap_min_m=None, ttc_min_s=0.5,
        post_impact_cue=[SimpleNamespace(value="deceleration")],
        identity_distinct=True, track_coverage=0.9, confidence=0.8,
    )
    return SimpleNamespace(
        scene=scene,
        calibration=default_calibration("dashcam"),
        tracks=[trk],
        outcomes=[SimpleNamespace(
            decision=SimpleNamespace(measurement=ev, state=SimpleNamespace(value="confirmed")),
            t0=1.0, candidate=SimpleNamespace(t_end=2.0),
        )],
        model_refs=[],
        notes=[],
        available=True,
    )


def test_perception_layer_and_track_metadata_are_serialized():
    pkg = pp.build(
        profile=_profile(), plan=_plan(), perception_run=_run(), events=[]
    )
    assert list(pkg.layers) == LAYER_KEYS
    assert pkg.layer("perception").state is LayerState.MEASURED
    assert pkg.perception is not None
    assert pkg.perception.tracks[0]["track_id"] == 7
    payload = pkg.model_dump(mode="json", by_alias=True)
    assert payload["perception"]["scene"]["camera_mode"] == "dashcam"


def test_old_package_without_perception_layer_still_loads():
    pkg = pp.build(profile=_profile(), plan=_plan(), events=None)
    assert pkg.perception is None
    assert pkg.layer("perception").state is LayerState.PENDING
    payload = pkg.model_dump(mode="json", by_alias=True)
    assert PlayerPackage.model_validate(payload).perception is None


def test_box_track_uses_class_alias_in_json():
    bt = PackageBoxTrack(
        role="目标7", t0_s=1.0, fps=10.0, boxes=[[1, 2, 3, 4]],
        track_id=7, class_name="motorcycle", source="detector", quality=0.9,
    )
    payload = bt.model_dump(mode="json", by_alias=True)
    assert payload["class"] == "motorcycle"
    assert payload["track_id"] == 7
