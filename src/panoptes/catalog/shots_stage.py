"""分镜 stage（033 T027）：复用 `film.probe.detect_shots` 的零 token 切分。

产物只声明**镜头区间**，不做场景/角色推断（那是后续 stage）；质量门要求
镜头覆盖 100% 时长、且至少 1 个镜头。失败不写 ready。
"""

from __future__ import annotations

from typing import Any, Callable

from . import quality as quality_mod
from .artifacts import ArtifactStore
from .stages import stage_key
from .store import CatalogStore

STAGE_NAME = "shots"
STAGE_VERSION = "1"
ARTIFACT = "shots"


def build_artifact(profile: Any, shots: list[Any], *, split_k: int = 3) -> dict[str, Any]:
    rows = []
    covered = 0.0
    for index, shot in enumerate(shots or []):
        start = round(float(getattr(shot, "t_start", 0.0) or 0.0), 6)
        end = round(float(getattr(shot, "t_end", 0.0) or 0.0), 6)
        if end < start:
            start, end = end, start
        covered += max(0.0, end - start)
        rows.append({"index": index, "t_start": start, "t_end": end,
                     "boundary_score": round(float(
                         getattr(shot, "boundary_score", 0.0) or 0.0), 4)})
    duration = round(float(getattr(profile, "duration_s", 0.0) or 0.0), 6)
    return {
        "method": "ffmpeg-scene",
        "split_k": int(split_k),
        "duration_s": duration,
        "count": len(rows),
        "covered_s": round(covered, 6),
        "shots": rows,
    }


def quality_checks(artifact: dict[str, Any]) -> list[quality_mod.QualityCheck]:
    duration = float(artifact.get("duration_s") or 0.0)
    covered = float(artifact.get("covered_s") or 0.0)
    count = len(artifact.get("shots") or [])
    return [
        quality_mod.check_shot_coverage(covered, duration),
        quality_mod.QualityCheck(
            name="shots_nonempty", ok=count > 0, value=float(count), threshold=1.0,
            unit="shots",
            note_zh="至少要有 1 个镜头；空列表表示没切出东西，不能当“无镜头”",
            note_en="at least one shot is required; an empty list is not evidence of no shots"),
    ]


def run_shots(
    store: CatalogStore,
    artifacts: ArtifactStore,
    *,
    path: str,
    content_hash: str = "",
    profile: Any = None,
    split_k: int = 3,
    detect: Callable[..., list[Any]] | None = None,
) -> Any:
    """执行/跳过分镜 stage；返回 `StageRun`。"""
    if profile is None:
        from ..film import probe as film_probe

        profile = film_probe.probe_film(path)
    if detect is None:
        from ..film import probe as film_probe

        detect = film_probe.detect_shots
    sha = str(content_hash or getattr(profile, "content_hash", "") or "")
    key = stage_key(sha, STAGE_NAME, STAGE_VERSION, params_hash=f"split_k={int(split_k)}")

    def _build() -> dict[str, Any]:
        shots = list(detect(path, profile, split_k=int(split_k)))
        artifact = build_artifact(profile, shots, split_k=int(split_k))
        artifacts.write(ARTIFACT, artifact)
        return artifact

    return store.run_stage(STAGE_NAME, key, _build, version=STAGE_VERSION,
                           gate=quality_checks)


__all__ = ["ARTIFACT", "STAGE_NAME", "STAGE_VERSION", "build_artifact",
           "quality_checks", "run_shots"]
