"""T029：嵌入 stage——复用 004 索引，计数不符/无帧即 failed。"""

from __future__ import annotations

import pytest

from panoptes.catalog import artifacts as artifacts_mod
from panoptes.catalog import embed_stage
from panoptes.catalog.store import CatalogStore


@pytest.fixture()
def stores(tmp_path):
    root = tmp_path / "catalog" / "v1"
    root.mkdir(parents=True)
    return CatalogStore(root, video_id="v1"), artifacts_mod.ArtifactStore(root)


def _video() -> dict:
    return {"id": "v1", "sha256": "sha_embed", "duration_s": 10.0,
            "tenant_id": "t", "user_id": "u"}


def _result(indexed: int = 10, expected: int = 10, semantic: bool = True) -> dict:
    return {"expected": {"frames": expected}, "indexed": {"frames": indexed},
            "tombstoned": 0, "sample_fps": 1.0, "duration_s": 10.0,
            "embedder": "fake@1", "semantic": semantic}


def test_embed_ready_records_counts_and_embedder(stores) -> None:
    store, artifacts = stores
    run = embed_stage.run_embed(store, artifacts, db=None, video=_video(),
                                settings=object(), indexer=lambda **kw: _result())
    assert run.record.status.value == "ready", run.record.error
    art = artifacts.payload("embeddings")
    assert art["expected_frames"] == art["indexed_frames"] == 10
    assert art["embedder"] == "fake@1" and art["semantic"] is True
    assert art["vector_store"] == "index_vectors(004)"


def test_embed_missing_frames_fails(stores) -> None:
    store, artifacts = stores
    run = embed_stage.run_embed(store, artifacts, db=None, video=_video(),
                                settings=object(),
                                indexer=lambda **kw: _result(indexed=6, expected=10))
    assert run.record.status.value == "failed"
    assert "embed_indexed_frames" in (run.record.error or "")


def test_embed_no_frames_fails(stores) -> None:
    store, artifacts = stores
    run = embed_stage.run_embed(store, artifacts, db=None, video=_video(),
                                settings=object(),
                                indexer=lambda **kw: _result(indexed=0, expected=0))
    assert run.record.status.value == "failed"
    assert "no_frames" in (run.record.error or "")


def test_embed_indexer_error_fails_not_ready(stores) -> None:
    store, artifacts = stores

    def _boom(**kwargs):
        raise RuntimeError("encoder unavailable")

    run = embed_stage.run_embed(store, artifacts, db=None, video=_video(),
                                settings=object(), indexer=_boom)
    assert run.record.status.value == "failed"
    assert "RuntimeError" in (run.record.error or "")


def test_embed_non_semantic_is_recorded_not_hidden(stores) -> None:
    store, artifacts = stores
    run = embed_stage.run_embed(store, artifacts, db=None, video=_video(),
                                settings=object(),
                                indexer=lambda **kw: _result(semantic=False))
    assert run.record.status.value == "ready"
    art = artifacts.payload("embeddings")
    assert art["semantic"] is False
    assert any(c["name"] == "embed_semantic" for c in
               run.record.quality["checks"])
