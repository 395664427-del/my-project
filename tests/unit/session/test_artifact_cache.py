"""043 T100: real artifact hashes, strict reuse and restart-safe Provider calls.

All providers are local fakes.  These tests prove mechanism behavior, not model quality.
"""
from __future__ import annotations

import copy
import hashlib
from pathlib import Path

import pytest

from panoptes.catalog.artifact_cache import (
    ArtifactHashMismatch,
    ArtifactStore,
    ProviderIdempotencyConflict,
    ProviderJobRunner,
)
from panoptes.media import frame_cache

BASE = {
    "source_id": "v_test",
    "content_hash": "a" * 64,
    "timebase_version": "decoded-pts@1",
    "index_version": "catalog:generation-1",
    "criteria_version": "criteria@2",
    "model_profile_id": "vision@3",
    "tool_versions": {"semantic": "semantic@2"},
    "prompt_version": "prompt@5",
}
OWNER = {"tenant_id": "tenant_a", "user_id": "user_a"}


@pytest.fixture(autouse=True)
def isolated_frame_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("PANOPTES_FRAME_CACHE_DIR", str(tmp_path / "frame-cache"))
    monkeypatch.setenv("PANOPTES_FRAME_CACHE", "1")
    frame_cache.clear()
    yield
    frame_cache.clear()


def _store(tmp_path: Path, **owner: str) -> ArtifactStore:
    return ArtifactStore(tmp_path / "catalog", **(owner or OWNER))


def test_artifact_hash_is_real_and_reference_restores_payload_with_owner_checks(tmp_path: Path) -> None:
    store = _store(tmp_path)
    written = store.write(
        "detection-window",
        {"detections": [{"entity_id": "ent_a"}], "usage": {"input_tokens": None}},
        kind="detection",
        fingerprint=BASE,
    )
    path = store.path("detection-window")
    actual = hashlib.sha256(path.read_bytes()).hexdigest()
    assert written["sha256"] == actual
    assert written["size_bytes"] == path.stat().st_size

    reference = store.reference("detection-window")
    assert reference == {
        "artifact_id": "detection-window",
        "kind": "detection",
        "sha256": actual,
        "size_bytes": path.stat().st_size,
    }
    restored = store.resolve(reference)
    assert restored is not None
    assert restored["payload"]["usage"]["input_tokens"] is None

    bad = {**reference, "sha256": "0" * 64}
    with pytest.raises(ArtifactHashMismatch):
        store.resolve(bad)
    outsider = _store(tmp_path, tenant_id="tenant_a", user_id="user_b")
    assert outsider.resolve(reference) is None
    assert outsider.resolve({**reference, "artifact_id": "missing"}) is None


def test_match_skips_artifact_compute_but_withdrawal_and_fingerprint_drift_are_visible(tmp_path: Path) -> None:
    store = _store(tmp_path)
    video = tmp_path / "source.mp4"
    video.write_bytes(b"video bytes")
    calls = []

    def produce():
        calls.append("compute")
        return {"tracks": [{"tracklet_id": "trk_a"}], "usage": {"model_calls": None}}

    first = store.get_or_compute(
        "tracking-window", video=video, kind="tracking", params={"window": [0, 1]},
        fingerprint=BASE, producer=produce,
    )
    second = store.get_or_compute(
        "tracking-window", video=video, kind="tracking", params={"window": [0, 1]},
        fingerprint=BASE, producer=produce,
    )
    assert first["cache"]["status"] == "miss"
    assert second["cache"]["status"] == "match"
    assert second["artifact"]["payload"]["usage"]["model_calls"] is None
    assert calls == ["compute"]

    changed = copy.deepcopy(BASE)
    changed["index_version"] = "catalog:generation-2"
    recomputed = store.get_or_compute(
        "tracking-window", video=video, kind="tracking", params={"window": [0, 1]},
        fingerprint=changed, producer=produce,
    )
    assert recomputed["cache"]["status"] in {"mismatch", "stale"}
    assert "index_version" in recomputed["cache"]["changed_items"]
    assert calls == ["compute", "compute"]

    store.write(
        "tracking-window", {"tracks": ["withdrawn"]}, kind="tracking",
        fingerprint=changed, withdrawn=True,
    )
    after_withdrawal = store.get_or_compute(
        "tracking-window", video=video, kind="tracking", params={"window": [0, 1]},
        fingerprint=changed, producer=produce,
    )
    assert after_withdrawal["previous"]["status"] == "stale"
    assert after_withdrawal["previous"]["reason_code"] == "cache_withdrawn"
    assert after_withdrawal["cache"]["reason_code"] == "cache_withdrawn"
    assert calls == ["compute", "compute", "compute"]


def test_reference_recovery_after_cache_eviction_does_not_recompute(tmp_path: Path) -> None:
    store = _store(tmp_path)
    video = tmp_path / "recover.mp4"
    video.write_bytes(b"recoverable bytes")
    calls = []
    kwargs = {
        "video": video,
        "kind": "ocr",
        "params": {"window": [2, 3]},
        "fingerprint": BASE,
        "producer": lambda: calls.append("compute") or {"text": "recover me"},
    }
    store.get_or_compute("ocr-window", **kwargs)
    frame_cache.clear()
    recovered = store.get_or_compute("ocr-window", **kwargs)
    assert recovered["cache"]["status"] == "match"
    assert recovered["cache"]["reason_code"] == "artifact_reference_recovered"
    assert recovered["artifact"]["payload"] == {"text": "recover me"}
    assert calls == ["compute"]


def test_provider_restart_replays_job_without_duplicate_side_effect_and_preserves_unknown_usage(tmp_path: Path) -> None:
    store = _store(tmp_path)
    video = tmp_path / "provider.mp4"
    video.write_bytes(b"provider source")
    calls = []
    side_effects = []

    def provider(*, request, idempotency_key):
        calls.append((request, idempotency_key))
        side_effects.append("external-write")
        return {"payload": {"answer": "done"}, "usage": {"input_tokens": None, "model_calls": 1}}

    request = {"question": "count", "window": [0, 1]}
    kwargs = {
        "job_id": "job_provider",
        "idempotency_key": "provider-key-0001",
        "request": request,
        "video": video,
        "kind": "semantic",
        "params": {"window": [0, 1]},
        "fingerprint": BASE,
    }
    runner = ProviderJobRunner(store)
    first = runner.execute(provider=provider, **kwargs)
    assert first["status"] == "succeeded"
    assert first["replayed"] is False
    assert first["job"]["usage"]["input_tokens"] is None
    assert first["artifact"]["fingerprint"]["content_hash"] == hashlib.sha256(
        b"provider source",
    ).hexdigest()

    video.touch()  # mtime is diagnostic only; identical bytes must remain replayable.
    restarted = ProviderJobRunner(_store(tmp_path))
    replay = restarted.execute(provider=provider, **kwargs)
    recovered = restarted.resume("job_provider", provider=provider)
    assert replay["replayed"] is True
    assert recovered["replayed"] is True
    assert recovered["artifact"]["sha256"] == first["artifact"]["sha256"]
    assert len(calls) == 1
    assert side_effects == ["external-write"]

    with pytest.raises(ProviderIdempotencyConflict):
        restarted.execute(provider=provider, **{**kwargs, "request": {"question": "different"}})
    assert len(calls) == 1


def test_crash_recovery_reuses_provider_idempotency_key_before_any_new_side_effect(tmp_path: Path) -> None:
    store = _store(tmp_path)
    video = tmp_path / "crash.mp4"
    video.write_bytes(b"crash source")
    provider_keys = []
    external_writes = []
    completed = {}
    crash_state = {"pending": True}

    class SimulatedCrash(RuntimeError):
        pass

    def provider(*, request, idempotency_key):
        provider_keys.append(idempotency_key)
        if idempotency_key not in completed:
            # A real idempotent Provider deduplicates this key at its side-effect boundary.
            external_writes.append(idempotency_key)
            completed[idempotency_key] = {"payload": {"ocr": "文字"}, "usage": {"output_tokens": None}}
        if crash_state["pending"]:
            crash_state["pending"] = False
            raise SimulatedCrash("after Provider commit, before local checkpoint")
        return completed[idempotency_key]

    runner = ProviderJobRunner(store)
    kwargs = {
        "job_id": "job_crash",
        "idempotency_key": "provider-crash-0001",
        "request": {"crash_once": True},
        "video": video,
        "kind": "ocr",
        "params": {"window": [0, 1]},
        "fingerprint": BASE,
    }
    with pytest.raises(SimulatedCrash):
        runner.execute(provider=provider, **kwargs)
    recovered = ProviderJobRunner(_store(tmp_path)).resume("job_crash", provider=provider)
    assert recovered["status"] == "succeeded"
    assert external_writes == ["provider-crash-0001"]
    assert provider_keys == ["provider-crash-0001", "provider-crash-0001"]
    assert recovered["job"]["usage"]["output_tokens"] is None
