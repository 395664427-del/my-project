"""043 T157 legacy-capability regression guards.

These tests are offline mechanism checks only.  They do not measure model quality,
recall, precision, or the semantic correctness of a rendered HUD.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from panoptes.film import build as build_mod, scene_index
from panoptes.platform.db import Database
from unit.film.test_run_build_e2e import (
    PARAMS,
    SCENE_PARAMS,
    _keyframes,
    _profile,
    _scenes,
    _shots,
)


REPO = Path(__file__).resolve().parents[2]
LEGACY_RUNS = (
    "car_into_truck_hood_873",
    "jilin_tonghua_rear_end_1022",
    "hazard_debris_en",
    "hazard_wrongway_en",
    "demo_en_debris",
    "demo_en_wrongway",
    "demo_zh_debris",
    "demo_zh_wrongway",
)


def test_gt_v2_roundtrip_is_non_vacuous_repeatable_and_matches_baseline(tmp_path):
    """Reject the empty-input false success accepted by eval/gt_compare.py itself."""
    from eval.gt_compare import compare

    aggregate = {
        "packages": 0,
        "events": 0,
        "roundtrip_ok": 0,
        "roundtrip_failed": 0,
        "failures": [],
    }
    for run in LEGACY_RUNS:
        first = compare(REPO / "runs" / run, tmp_path / f"{run}.a.json")
        second = compare(REPO / "runs" / run, tmp_path / f"{run}.b.json")
        assert first == second
        assert first["ok"] is True
        assert first["pack"]["ok"] is True
        # A missing package must never turn this aggregate regression into a pass.
        assert first["artifacts"]["packages"] == 1, run
        for key in ("packages", "events", "roundtrip_ok", "roundtrip_failed"):
            aggregate[key] += first["artifacts"][key]
        aggregate["failures"].extend(first["artifacts"]["failures"])

    baseline = json.loads((REPO / "eval" / "gt_v2_migration.json").read_text(encoding="utf-8"))
    assert aggregate == baseline["artifacts"]
    assert aggregate["packages"] == 8
    assert aggregate["events"] == aggregate["roundtrip_ok"] == 7
    assert aggregate["roundtrip_failed"] == 0


def test_full_build_with_zero_person_crops_finishes_without_characters(tmp_path, monkeypatch):
    """A locally valid video with no detected people must not abort the whole BUILD."""
    monkeypatch.setattr(build_mod, "probe_film", _profile)
    monkeypatch.setattr(build_mod, "detect_shots_adaptive", _shots)
    monkeypatch.setattr(build_mod.frames_mod, "extract_keyframes", _keyframes)
    monkeypatch.setattr(scene_index, "keyframe_signature", lambda path: [0.5] * 8)
    monkeypatch.setattr(build_mod.scene_index, "merge_shots_into_scenes", _scenes)
    monkeypatch.setattr(build_mod.characters_mod, "collect_crops", lambda *args, **kwargs: [])

    db = Database(tmp_path / "empty-crops.db")
    result = build_mod.run_build(
        db,
        video_id="v_empty_crops",
        video_path="ignored.mp4",
        tenant_id="t1",
        user_id="u1",
        params=PARAMS,
        scene_params=SCENE_PARAMS,
        frame_root=tmp_path / "var" / "film",
        detector=object(),
        embedder=object(),
    )

    assert result.shots == 30
    assert result.coverage["characters_total"] == 0
    assert any("裁片 0" in note for note in result.notes)


def test_gt_compare_rejects_empty_root_and_survives_external_paths(tmp_path):
    """T157: empty evidence is not a pass, and an external root must not crash."""
    from eval.gt_compare import compare

    empty = compare(tmp_path / "missing", tmp_path / "empty.json")
    assert empty["ok"] is False
    assert empty["artifacts"]["packages"] == 0
    assert empty["artifacts"]["events"] == 0
    assert empty["artifacts"]["non_vacuous"] is False
    assert empty["artifacts"]["event_vacuous"] is True

    source = REPO / "runs" / "car_into_truck_hood_873" / "player_package.json"
    external = tmp_path / "outside-root" / "case" / "player_package.json"
    external.parent.mkdir(parents=True)
    external.write_bytes(source.read_bytes())
    result = compare(tmp_path / "outside-root", tmp_path / "outside.json")
    assert result["ok"] is True
    assert result["artifacts"]["packages"] == 1
    assert result["artifacts"]["events"] == 0
    assert result["artifacts"]["non_vacuous"] is True
    assert result["artifacts"]["event_vacuous"] is True
    assert result["artifacts"]["failures"] == []
    assert result["artifacts"]["failures"] == []
