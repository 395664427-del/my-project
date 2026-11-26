"""Declarative scene evidence policies for built-in packs."""
from ._scene_policy_types import ScenePolicy

BASE: dict[str, ScenePolicy] = {
    "rail_transit": ScenePolicy(
        "rail_transit", ("dense_frames", "zoom", "scan", "posture", "motion_map"), "dense_frames",
        8.0, 4.0,
        "铁路场景：横穿/侵入往往只有数秒，优先 dense_frames 逐帧看。",
        "Rail scene: crossings last only seconds; prefer dense_frames.",
    ),
    "road_traffic": ScenePolicy(
        "road_traffic", ("dense_frames", "zoom", "scan", "posture", "motion_map"), "dense_frames",
        8.0, 4.0,
        "道路场景：接触/抛洒发生在一瞬间，优先 dense_frames。",
        "Road scene: contact/debris happen in an instant; prefer dense_frames.",
    ),
    "indoor_public": ScenePolicy(
        "indoor_public", ("zoom", "dense_frames", "scan", "posture", "motion_map"), "zoom",
        12.0, 6.0,
        "室内场景：动作慢、目标小，优先 zoom 放大；窗口可放宽到 12s。",
        "Indoor scene: slow motion and small targets; prefer zoom, up to 12s.",
    ),
    "other": ScenePolicy(
        "other", ("motion_map", "scan", "zoom", "dense_frames", "posture"), "motion_map",
        6.0, 4.0,
        "其他场景：不假设运动速度，先用零 token 的 motion_map 定位。",
        "Other scene: assume nothing about speed; locate with zero-token motion_map first.",
    ),
    "unknown": ScenePolicy(
        "unknown", ("motion_map", "scan", "zoom", "dense_frames", "posture"), "motion_map",
        6.0, 4.0,
        "场景未知：用保守窗口先定位，不推断场景类型。",
        "Unknown scene: conservative window and zero-token locating; do not infer the scene.",
    ),
}

__all__ = ["BASE"]
