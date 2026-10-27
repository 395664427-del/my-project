"""T019：Observation 查询支持时间/来源/类型过滤，且保持租户隔离。"""

from __future__ import annotations

from pathlib import Path

from panoptes.evidence import store as evidence_store
from panoptes.evidence.models import LocalizedText
from panoptes.platform.db import Database


def _obs(db: Database, obs_id: str, *, start: float, end: float,
         source_type: str = "frame", modality: str = "visual",
         tenant: str = "t1", user: str = "u1", label: str = "frame_observation",
         video: str = "v1") -> None:
    obs = evidence_store.make_observation(
        observation_id=obs_id, tenant_id=tenant, user_id=user,
        source_type=source_type, source_id=f"{video}:{start}", modality=modality,
        summary=LocalizedText(zh="画面里有一辆车", en="A vehicle is visible"),
        capability_id="vlm.frame_qa", version="1.0", score=0.5,
        start_s=start, end_s=end, label=label,
    )
    evidence_store.create_observation(db, obs, video_id=video)


def test_time_filter_uses_interval_overlap(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db")
    _obs(db, "obs_a", start=0.0, end=2.0)
    _obs(db, "obs_b", start=2.0, end=5.0)
    _obs(db, "obs_c", start=10.0, end=12.0)

    crossing = evidence_store.list_observations(db, "t1", "u1", video_id="v1",
                                                start_s=1.5, end_s=3.0)
    assert {row["observation_id"] for row in crossing} == {"obs_a", "obs_b"}
    later = evidence_store.list_observations(db, "t1", "u1", video_id="v1",
                                             start_s=9.0)
    assert [row["observation_id"] for row in later] == ["obs_c"]


def test_source_modality_and_label_filters(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db")
    _obs(db, "obs_frame", start=0.0, end=1.0, source_type="frame")
    _obs(db, "obs_measure", start=0.0, end=1.0, source_type="task",
         modality="structured", label="measurement")
    frames = evidence_store.list_observations(db, "t1", "u1", video_id="v1",
                                              source_type="frame")
    assert [row["observation_id"] for row in frames] == ["obs_frame"]
    measurements = evidence_store.list_observations(db, "t1", "u1", video_id="v1",
                                                     label="measurement")
    assert [row["observation_id"] for row in measurements] == ["obs_measure"]
    structured = evidence_store.list_observations(db, "t1", "u1", video_id="v1",
                                                   modality="structured")
    assert [row["observation_id"] for row in structured] == ["obs_measure"]


def test_cross_tenant_query_returns_nothing(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db")
    _obs(db, "obs_a", start=0.0, end=1.0)
    assert evidence_store.list_observations(db, "t2", "u1", video_id="v1") == []
    assert evidence_store.list_observations(db, "t1", "u2", video_id="v1") == []
