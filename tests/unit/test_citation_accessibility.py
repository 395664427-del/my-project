"""P1-B：citation 可访问性必须可证伪，不能恒为 True。"""

from __future__ import annotations

from pathlib import Path

from panoptes.agent.reasoning.citations import citation_for_observation, frame_accessible
from panoptes.eval.deep_reasoning import citation_rate


def test_frame_accessible_requires_real_file(tmp_path) -> None:
    assert frame_accessible("") is False
    assert frame_accessible(str(tmp_path / "missing.jpg")) is False
    real = tmp_path / "f_0001_1s.jpg"
    real.write_bytes(b"jpeg")
    assert frame_accessible(str(real)) is True


def test_citation_for_observation_uses_file_check(tmp_path) -> None:
    real = tmp_path / "f_0002_2s.jpg"
    real.write_bytes(b"jpeg")
    good = citation_for_observation(citation_id="c1", observation_id="obs_1",
                                    video_id="v1", start_s=2.0, frame_path=str(real))
    assert good["accessible"] is True
    bad = citation_for_observation(citation_id="c2", observation_id="obs_2",
                                   video_id="v1", start_s=3.0,
                                   frame_path=str(tmp_path / "nope.jpg"))
    assert bad["accessible"] is False
    explicit = citation_for_observation(citation_id="c3", observation_id="obs_3",
                                        video_id="v1", start_s=4.0, accessible=True)
    assert explicit["accessible"] is True


def test_citation_rate_counts_only_resolvable() -> None:
    assert citation_rate([]) is None
    citations = [
        {"citation_id": "a", "accessible": True},
        {"citation_id": "b", "accessible": False},
        {"citation_id": "c", "accessible": False},
        {"citation_id": "d", "accessible": True},
    ]
    assert citation_rate(citations) == 0.5


def test_citation_rate_all_false_is_zero_not_none() -> None:
    assert citation_rate([{"accessible": False}]) == 0.0
    assert citation_rate([{"accessible": True}]) == 1.0
    assert Path(".").is_dir()
