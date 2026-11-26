"""040 FR-032 / 缺陷 D2：`coverage_json` 必须能被后续阶段刷新成表内真实计数。

背景：`run_build` 只统计自己那一段；卡片是之后的阶段。2026-11-10 的评测在
`var/film_xcw.db` 上发现 `coverage_json` 停在 `cards_unreviewed=177`，
而 `film_scenes` 实际是 `ok=177`——元数据说谎比数字难看更严重。

这组测试守两件事：
- 五类卡片状态**固定齐全**（缺省 0 也要出现），否则旧键会残留成假计数；
- `refresh_coverage` 把计数覆盖上去，并保留阶段元数据（stage_status 等）。
"""

from __future__ import annotations

from panoptes.film.store import FilmStore
from panoptes.platform.db import Database


def _store(tmp_path) -> FilmStore:
    return FilmStore(Database(tmp_path / "coverage.db"), tenant_id="t1", user_id="u1")


def _scene(n: int, status: str) -> dict:
    return {
        "scene_id": f"sc{n}",
        "t_start": float(n),
        "t_end": float(n) + 1.0,
        "card_status": status,
    }


def test_coverage_counts_always_has_five_card_classes(tmp_path):
    store = _store(tmp_path)
    store.replace_scenes("v1", [_scene(0, "ok"), _scene(1, "parse_failed")])

    counts = store.coverage_counts("v1")

    for status in ("ok", "parse_failed", "unreviewed", "low_evidence", "degraded_skipped"):
        assert f"cards_{status}" in counts, f"缺 cards_{status}"
    assert counts["cards_ok"] == 1
    assert counts["cards_parse_failed"] == 1
    assert counts["cards_unreviewed"] == 0


def test_refresh_coverage_overwrites_stale_card_counts(tmp_path):
    store = _store(tmp_path)
    store.upsert_index(
        index_id="fix_v1", video_id="v1", fingerprint="film@x", status="ready",
        coverage={"cards_unreviewed": 177, "stage_status": {"cards": "not_implemented"}},
        cost={"cpu_s": {"decode": 1.0}},
    )
    store.replace_scenes("v1", [_scene(0, "ok"), _scene(1, "ok")])

    coverage = store.refresh_coverage("v1", extra={"cards_updated_at": "2026-11-10T00:00:00"})

    assert coverage["cards_ok"] == 2
    assert coverage["cards_unreviewed"] == 0, "旧的 unreviewed=177 必须被真实计数覆盖"
    # 阶段元数据与额外字段要保留，不能因为刷新覆盖丢了
    assert coverage["stage_status"] == {"cards": "not_implemented"}
    assert coverage["cards_updated_at"] == "2026-11-10T00:00:00"
    assert coverage["coverage_updated_at"]
    # 成本仍是独立列，不被 coverage 刷新影响
    assert (store.get_index("v1") or {}).get("cost_json") == {"cpu_s": {"decode": 1.0}}


def test_refresh_coverage_on_missing_index_is_a_noop(tmp_path):
    store = _store(tmp_path)
    assert store.refresh_coverage("nope") == {}
    assert store.get_index("nope") is None
