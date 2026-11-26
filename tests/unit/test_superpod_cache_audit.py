"""缓存审计：键含版本与输入摘要；命中可读来源运行；不重复计费。"""

from __future__ import annotations

from panoptes.agent.superpod.cache import ContentCache, content_key, digest_of


def test_cache_hit_returns_payload_and_source_run(tmp_path):
    cache = ContentCache(tmp_path / "cache")
    key = content_key(worker_id="perception.segment_scan", worker_version="1.0.0",
                      input_digest=digest_of({"t0": 0, "t1": 4}))
    assert cache.get(key) is None
    cache.put(key, payload={"observations": [{"kind": "activity", "score": 0.2}]},
              worker_id="perception.segment_scan", worker_version="1.0.0",
              run_id="spr_source")
    cached = cache.get(key)
    assert cached["payload"]["observations"][0]["score"] == 0.2
    assert cached["source_run_id"] == "spr_source"
    assert cached["worker_version"] == "1.0.0"
    audit = cache.audit()
    assert audit["hits"] == 1 and audit["enabled"] is True


def test_key_changes_with_version_and_input():
    base = content_key(worker_id="w", worker_version="1.0.0", input_digest="abc")
    assert base != content_key(worker_id="w", worker_version="2.0.0", input_digest="abc")
    assert base != content_key(worker_id="w", worker_version="1.0.0", input_digest="abd")


def test_disabled_cache_is_explicit(tmp_path):
    cache = ContentCache(None)
    assert cache.enabled is False
    assert cache.get("anything") is None
    assert cache.audit()["enabled"] is False


def test_corrupt_entry_is_miss_not_crash(tmp_path):
    cache = ContentCache(tmp_path / "cache")
    key = "a" * 24
    (tmp_path / "cache" / f"{key}.json").write_text("{bad json", encoding="utf-8")
    assert cache.get(key) is None
    assert cache.misses == 1
