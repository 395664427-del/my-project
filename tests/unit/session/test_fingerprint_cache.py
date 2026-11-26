"""043 T091: seven-item fingerprints and all-artifact cache reuse gates.

These are mechanism tests only.  No model gateway or media decoder is required.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os

import pytest

from panoptes.agent.loop import fingerprint as fp
from panoptes.media import frame_cache


BASE = {
    "source_id": "v_test",
    "content_hash": "a" * 64,
    "timebase_version": "decoded-pts@1",
    "index_version": "catalog:generation-1",
    "criteria_version": "criteria@2",
    "model_profile_id": "vision@3",
    "tool_versions": {"scan": "scan@4", "semantic": "semantic@2"},
    "prompt_version": "prompt@5",
}


@pytest.fixture(autouse=True)
def isolated_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("PANOPTES_FRAME_CACHE_DIR", str(tmp_path / "cache"))
    monkeypatch.setenv("PANOPTES_FRAME_CACHE", "1")
    frame_cache.clear()
    yield
    frame_cache.clear()


def _key(video, fingerprint=BASE, *, kind="semantic", params=None):
    return frame_cache.make_key(
        video,
        kind=kind,
        params=params or {"window": [0.0, 1.0], "roi": "full"},
        fingerprint=fingerprint,
    )


def test_build_uses_real_provider_or_stable_ready_stage_keys_not_readiness() -> None:
    video = {
        "id": "v_test",
        "sha256": BASE["content_hash"],
        "timebase_version": BASE["timebase_version"],
    }
    built = fp.build(
        video=video,
        has_index=True,
        model=BASE["model_profile_id"],
        criteria=BASE["criteria_version"],
        tools=BASE["tool_versions"],
        prompt=BASE["prompt_version"],
        generation_provider=lambda: {"id": "gen_004_actual", "status": "active"},
    )
    assert set(built) == {"source_id", *fp.FINGERPRINT_ITEMS}
    assert built["index_version"] == "gen_004_actual"
    assert "ready" not in built.values()

    stages_v1 = {
        "timebase": {"status": "ready", "key": "timebase-key-1", "version": "decode@1"},
        "semantic": {"status": "ready", "key": "semantic-key-1", "version": "semantic@1"},
        # Checkpoint/building records are not a new evidence generation.
        "session.build": {"status": "building", "key": "checkpoint-9", "version": "9"},
    }
    stages_v2 = copy.deepcopy(stages_v1)
    stages_v2["semantic"]["key"] = "semantic-key-2"
    first = fp.build(
        video=video, has_index=True, model="vision@3", stage_keys=stages_v1,
    )
    same = fp.build(
        video=video, has_index=True, model="vision@3", stage_keys=stages_v1,
    )
    changed = fp.build(
        video=video, has_index=True, model="vision@3", stage_keys=stages_v2,
    )
    assert first["index_version"] == same["index_version"]
    assert first["index_version"] != changed["index_version"]
    assert first["index_version"].startswith("catalog:")

    unknown = fp.build(video=video, has_index=True, model="vision@3")
    assert unknown["index_version"] == "unknown"
    assert unknown["index_version"] not in {"ready", "missing", "0"}
    assert fp.compare(unknown, unknown)["reusable"] is False
    empty = fp.build(video=video, has_index=False, model="vision@3", stage_keys={})
    assert empty["index_version"] == "none"


def test_file_hash_binds_bytes_even_when_path_size_and_mtime_are_reused(tmp_path) -> None:
    video = tmp_path / "same.mp4"
    video.write_bytes(b"AAAA")
    stamp = 1_700_000_000_000_000_000
    os.utime(video, ns=(stamp, stamp))
    first = frame_cache.file_fingerprint(video)
    assert first["content_hash"] == hashlib.sha256(b"AAAA").hexdigest()
    assert first["content_sha256"] == first["content_hash"]

    key1 = _key(video)
    video.write_bytes(b"BBBB")  # same size; restore mtime to defeat stat-only keys
    os.utime(video, ns=(stamp, stamp))
    second = frame_cache.file_fingerprint(video)
    key2 = _key(video)
    assert second["content_hash"] == hashlib.sha256(b"BBBB").hexdigest()
    assert key2 != key1


@pytest.mark.parametrize(
    ("field", "new_value"),
    [
        ("content_hash", "b" * 64),
        ("timebase_version", "decoded-pts@2"),
        ("index_version", "catalog:generation-2"),
        ("criteria_version", "criteria@3"),
        ("model_profile_id", "vision@4"),
        ("tool_versions", {"scan": "scan@5", "semantic": "semantic@2"}),
        ("prompt_version", "prompt@6"),
    ],
)
def test_each_fingerprint_change_stales_inheritance_and_reacquires(tmp_path, field, new_value) -> None:
    previous = copy.deepcopy(BASE)
    current = copy.deepcopy(BASE)
    current[field] = new_value
    comparison = fp.compare(previous, current)
    assert comparison["ok"] is False
    assert comparison["reusable"] is False
    assert comparison["status"] in {"mismatch", "stale"}
    assert field in comparison["changed_items"]
    assert comparison["degraded"] == []

    video = tmp_path / "logical-source.mp4"  # explicit hash is authoritative when no file exists
    old_key = _key(video, previous)
    new_key = _key(video, current)
    assert new_key != old_key
    frame_cache.store(old_key, {"answer": "old"}, fingerprint=previous)
    calls = []
    fresh, hit = frame_cache.cached(
        new_key,
        lambda: calls.append("compute") or {"answer": "fresh"},
        fingerprint=current,
    )
    assert hit is False
    assert fresh == {"answer": "fresh"}
    assert calls == ["compute"]


def test_generation_change_is_stale_even_if_readiness_stays_ready(tmp_path) -> None:
    before = fp.build(
        video={"id": "v_test", "sha256": BASE["content_hash"]},
        has_index=True,
        model="vision@3",
        generation_provider={"generation_id": "gen_before", "status": "active"},
    )
    after = fp.build(
        video={"id": "v_test", "sha256": BASE["content_hash"]},
        has_index=True,
        model="vision@3",
        generation_provider={"generation_id": "gen_after", "status": "active"},
    )
    assert before["index_version"] != after["index_version"]
    result = fp.compare(before, after)
    assert result["reusable"] is False
    assert "index_version" in result["changed_items"]

    key = _key(tmp_path / "source", before)
    frame_cache.store(key, {"answer": "old"}, fingerprint=before)
    calls = []
    value, hit = frame_cache.cached(
        _key(tmp_path / "source", after),
        lambda: calls.append("model") or {"answer": "new"},
        fingerprint=after,
    )
    assert (value, hit, calls) == ({"answer": "new"}, False, ["model"])


@pytest.mark.parametrize("kind", ["frames", "detection", "tracking", "ocr", "asr", "vector", "semantic"])
def test_every_artifact_family_match_skips_media_and_model_compute(tmp_path, kind) -> None:
    video = tmp_path / f"{kind}.mp4"
    key = _key(video, kind=kind)
    calls = []

    def acquire():
        calls.append((kind, "media+model"))
        return {"kind": kind, "answer": "computed", "usage": {"model_calls": None}}

    first, first_hit = frame_cache.cached(key, acquire, fingerprint=BASE)
    second, second_hit = frame_cache.cached(key, acquire, fingerprint=BASE)
    assert first_hit is False
    assert second_hit is True
    assert second == first
    assert calls == [(kind, "media+model")]
    # Unknown usage remains unknown after a cache round trip; it is never coerced to zero.
    assert second["usage"]["model_calls"] is None


@pytest.mark.parametrize(
    ("stored_changes", "reason"),
    [
        ({"status": "stale"}, "evidence_unit_stale"),
        ({"withdrawn": True}, "cache_withdrawn"),
        ({"approval_status": "pending_review"}, "memory_not_approved"),
    ],
)
def test_stale_withdrawn_and_unapproved_entries_always_reacquire(tmp_path, stored_changes, reason) -> None:
    key = _key(tmp_path / "guarded")
    frame_cache.store(key, {"answer": "forbidden"}, fingerprint=BASE, **stored_changes)
    decision = frame_cache.lookup(key, fingerprint=BASE)
    assert decision.status == "stale"
    assert decision.reason_code == reason
    assert decision.reusable is False
    calls = []
    value, hit = frame_cache.cached(
        key, lambda: calls.append("fresh") or {"answer": "fresh"}, fingerprint=BASE,
    )
    assert (value, hit, calls) == ({"answer": "fresh"}, False, ["fresh"])


def test_legacy_cache_without_fingerprint_is_read_only_and_reacquired(tmp_path) -> None:
    key = "d" * 32
    # A current-path entry with no fingerprint is never promoted to a match.
    frame_cache.store(key, {"answer": "legacy-no-fingerprint"})
    decision = frame_cache.lookup(key, fingerprint=BASE)
    assert decision.status == "stale"
    assert decision.reason_code == "fingerprint_missing"
    calls = []
    value, hit = frame_cache.cached(
        key, lambda: calls.append("fresh") or {"answer": "fresh"}, fingerprint=BASE,
    )
    assert (value, hit, calls) == ({"answer": "fresh"}, False, ["fresh"])

    # A v1 file remains available through the explicit read-only migration API;
    # reuse never reads it and reacquisition does not overwrite it.
    legacy_key = "e" * 32
    legacy_path = frame_cache.cache_root() / legacy_key[:2] / f"{legacy_key}.json"
    legacy_path.parent.mkdir(parents=True, exist_ok=True)
    legacy_raw = {"v": "frame-cache@1", "key": legacy_key, "payload": {"answer": "v1"}}
    legacy_path.write_text(json.dumps(legacy_raw), encoding="utf-8")
    before = legacy_path.read_bytes()
    assert frame_cache.read_legacy(legacy_key)["payload"] == {"answer": "v1"}
    value, hit = frame_cache.cached(
        legacy_key, lambda: {"answer": "v2"}, fingerprint=BASE,
    )
    assert (value, hit) == ({"answer": "v2"}, False)
    assert legacy_path.read_bytes() == before


def test_missing_and_readiness_only_dimensions_fail_closed() -> None:
    for bad in (None, "", "unknown", "ready", "missing", "0"):
        current = copy.deepcopy(BASE)
        current["index_version"] = bad
        assert fp.compare(BASE, current)["reusable"] is False
    incomplete = {key: value for key, value in BASE.items() if key != "prompt_version"}
    comparison = fp.compare(incomplete, incomplete)
    assert comparison["reusable"] is False
    assert "prompt_version" in comparison["unknown_items"]
