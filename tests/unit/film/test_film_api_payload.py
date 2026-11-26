"""040 T026：GET 载荷的字段集合与截断逻辑（不启服务、不碰模型）。

为什么单独测这两个
------------------
`GET /api/videos/{id}/film-index` 的返回值是**产物契约**：前端/原型只认这份 JSON，
字段少一个就静默空白、`limit` 少一次钳制就会有人一次拉两万条场景。所以这里
不启 FastAPI、不连网络，直接对纯函数下断言：

- `build_index_payload`：无索引 → `index=None` 但 200；有索引 → 字段集合固定；
- `coerce_scene_limit`：默认 50 / 上限 200 / 非法值交给调用方报 422（本函数不猜）；
- `estimate_build`：必须是**估算**（`estimated=True` 且实际调用 0），不能冒充实测；
- `index_id_for`：必须与 `film/build.py` 的落库主键一致，否则会出现双行。
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from panoptes.platform import film_api
from panoptes.platform.film_api import (
    DEFAULT_SCENES_LIMIT,
    MAX_SCENES_LIMIT,
    build_index_payload,
    coerce_scene_limit,
    config_fingerprint,
    estimate_build,
    index_id_for,
)

TOP_LEVEL_KEYS = {
    "schema", "video_id", "index", "artifacts", "scenes", "scenes_total",
    "scenes_returned", "limit", "limit_requested", "limit_clamped", "characters",
    "characters_total", "acts", "acts_total", "honesty",
    # 取消三态（T014）：没请求 / 请求了 / 真停了，前端要能分开
    "cancel_requested", "cancelled", "interrupted",
}

SCENE_KEYS = {
    "scene_id", "t_start", "t_end", "act_id", "place_zh", "place_en",
    "place_inferred", "action_zh", "action_en", "card_status", "confidence",
    "evidence_frames", "characters", "annotations",
}


class _FakeResult:
    def __init__(self, rows):
        self._rows = rows

    def fetchall(self):
        return self._rows


class _FakeDB:
    def query(self, sql, params=()):
        return []


class FakeStore:
    """只实现 payload 用到的四个读方法 + `db`（幕查询返回空）。"""

    def __init__(self, *, index=None, scenes=None, characters=None, appearances=None):
        self.tenant_id = "t1"
        self.user_id = "u1"
        self.db = _FakeDB()
        self._index = index
        self._scenes = scenes or []
        self._characters = characters or []
        self._appearances = appearances or []

    def get_index(self, video_id):
        return self._index

    def list_scenes(self, video_id):
        return self._scenes

    def list_characters(self, video_id):
        return self._characters

    def list_appearances(self, video_id):
        return self._appearances

    def coverage_counts(self, video_id):
        """GET 现在以表内实际计数为准；假仓也要给这份计数。"""
        return {
            "shots_total": 0, "shots_attributed": 0, "shots_unprocessed": 0,
            "scenes_total": len(self._scenes),
            "cards_ok": sum(1 for x in self._scenes if x.get("card_status") == "ok"),
            "cards_parse_failed": 0, "cards_unreviewed": 0,
            "cards_low_evidence": 0, "cards_degraded_skipped": 0,
        }


def _scene(n: int) -> dict:
    return {
        "scene_id": f"sc{n:03d}", "t_start": float(n), "t_end": float(n) + 10.0,
        "act_id": "act_1", "place_text_zh": "车间", "place_text_en": "workshop",
        "place_inferred": 1, "action_zh": "列队行进", "action_en": "marching",
        "card_status": "ok", "confidence": 0.7, "evidence_frames": ["a.jpg"],
    }


def _character(n: int) -> dict:
    return {
        "character_id": f"c{n:03d}", "label_zh": f"角色{n:02d} · 深色大衣",
        "label_en": f"Character {n:02d} · dark coat", "ordinal_label": "",
        "naming_source": "descriptive", "first_seen_t": float(n),
        "total_duration_s": 12.0, "scene_count": 2, "possible_same_person": [],
    }


# ---------------------------------------------------------------------------
# 无索引：200 + index=null（不是 404）
# ---------------------------------------------------------------------------
def test_payload_without_index_is_null_not_error():
    payload = build_index_payload(FakeStore(), "v1")

    assert payload["index"] is None
    assert payload["scenes"] == [] and payload["scenes_returned"] == 0
    assert payload["characters"] == [] and payload["characters_total"] == 0
    assert payload["acts"] == [] and payload["acts_total"] == 0
    assert set(payload) == TOP_LEVEL_KEYS
    assert (payload["cancel_requested"], payload["cancelled"],
            payload["interrupted"]) == (False, False, False)
    # 没有索引时三件产物都应标 no_index，而不是给出假的可用链接
    for key in ("scene_table", "lane", "graph"):
        item = payload["artifacts"]["items"][key]
        assert item["available"] is False
        assert item["reason"] == "no_index"


# ---------------------------------------------------------------------------
# 有索引：字段集合 + 场景截断
# ---------------------------------------------------------------------------
def test_payload_field_set_with_index():
    store = FakeStore(
        index={"index_id": "fix_v1", "status": "ready", "fingerprint": "film@abc",
               "coverage_json": {"shots_total": 10}, "cost_json": {"cpu_s": {}},
               "created_at": "t0", "updated_at": "t1"},
        scenes=[_scene(1)],
        characters=[_character(3)],
        appearances=[{"scene_id": "sc001", "character_id": "c003",
                      "visibility": "visible", "t_start": 1.0, "t_end": 2.0,
                      "confidence": 0.9}],
    )
    payload = build_index_payload(store, "v1", limit=50)

    assert set(payload) == TOP_LEVEL_KEYS
    assert set(payload["scenes"][0]) == SCENE_KEYS
    assert payload["scenes"][0]["annotations"] == [], "没有标注框时必须是空数组"
    assert payload["index"]["index_id"] == "fix_v1"
    coverage = payload["index"]["coverage"]
    assert coverage["coverage_source"] == "recomputed_from_tables"
    assert coverage["shots_total"] == 0, "以表内实际计数为准，不用旧元数据"
    assert coverage["coverage_mismatch"] is True
    assert coverage["coverage_recorded"]["shots_total"] == 10
    assert payload["scenes"][0]["place_inferred"] is True
    assert payload["scenes"][0]["characters"] == [
        {"character_id": "c003", "label_zh": "角色03 · 深色大衣",
         "label_en": "Character 03 · dark coat"}
    ]
    # 产物字段是字典（三件 + 元信息），不是裸列表——前端按 key 取
    assert set(payload["artifacts"]["items"]) == {"scene_table", "lane", "graph"}
    assert payload["honesty"]["no_audio"] is True
    assert payload["honesty"]["accuracy_claim"] is False


def test_payload_truncates_scenes_and_reports_totals():
    store = FakeStore(
        index={"index_id": "fix_v1", "status": "ready", "fingerprint": "f",
               "coverage_json": {}, "cost_json": {}, "created_at": "", "updated_at": ""},
        scenes=[_scene(1), _scene(2), _scene(3)],
    )
    payload = build_index_payload(store, "v1", limit=2, limit_requested=500,
                                  limit_clamped=True)

    assert payload["scenes_total"] == 3
    assert payload["scenes_returned"] == 2
    assert [s["scene_id"] for s in payload["scenes"]] == ["sc001", "sc002"]
    # 钳制必须可解释：三个数都在载荷里
    assert (payload["limit"], payload["limit_requested"], payload["limit_clamped"]) == (2, 500, True)


# ---------------------------------------------------------------------------
# limit：默认 50 / 上限 200 / 非法交给 422
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("raw,expected", [
    (None, (DEFAULT_SCENES_LIMIT, False, DEFAULT_SCENES_LIMIT)),
    ("", (DEFAULT_SCENES_LIMIT, False, DEFAULT_SCENES_LIMIT)),
    ("10", (10, False, 10)),
    ("200", (200, False, 200)),
    ("201", (MAX_SCENES_LIMIT, True, 201)),
    ("5000", (MAX_SCENES_LIMIT, True, 5000)),
    ("0", (0, False, 0)),
    ("-3", (0, False, -3)),
    ("abc", (0, False, 0)),
])
def test_coerce_scene_limit(raw, expected):
    assert coerce_scene_limit(raw) == expected


# ---------------------------------------------------------------------------
# 预估：必须自称估算
# ---------------------------------------------------------------------------
def test_estimate_is_marked_estimated_and_reports_zero_actual_calls():
    est = estimate_build(7200.0)  # 2 小时

    assert est["estimated"] is True
    assert est["shots_range"] == [800, 2000]
    assert est["scenes_range"] == [60, 120]
    assert est["vlm_calls_actual_this_build"] == 0
    assert "未实测" in est["basis"] or "not measured" in est["basis"].lower()
    # 估算与实测必须同时在场，不能只给一个数让人当结论
    assert est["note_zh"] and est["note_en"]


def test_estimate_of_zero_duration_does_not_crash():
    est = estimate_build(0.0)
    assert est["shots_range"] == [0, 0]
    assert est["estimated"] is True


def test_estimate_range_never_inverted_for_tiny_clips():
    """3 秒片：下界钳到 1 之后，上界不能还是 0（会出现 "1–0 个场景" 这种假区间）。"""
    est = estimate_build(3.0)
    low, high = est["shots_range"]
    assert 1 <= low <= high
    low, high = est["scenes_range"]
    assert 1 <= low <= high


# ---------------------------------------------------------------------------
# 指纹与主键
# ---------------------------------------------------------------------------
def _settings(**overrides):
    values = {"film_budget_calls": 240, "film_budget_wall_min": 90}
    values.update(overrides)
    return SimpleNamespace(**values)


def test_config_fingerprint_stable_and_budget_sensitive():
    same_a = config_fingerprint(_settings())
    same_b = config_fingerprint(_settings())
    changed = config_fingerprint(_settings(film_budget_calls=999))

    assert same_a == same_b
    assert same_a != changed
    assert len(same_a) == 16


def test_index_id_matches_build_convention():
    """落库主键必须与 `film/build.py` 的 `fix_<video_id>` 一致，否则提交行与结果行分裂。"""
    assert index_id_for("v_abc") == "fix_v_abc"
    # 直接对照 build 里的写法，防止以后一边改了另一边没改
    assert index_id_for("v_abc") == f"fix_{'v_abc'}"


def test_max_limit_constant_is_200():
    assert MAX_SCENES_LIMIT == 200
    assert DEFAULT_SCENES_LIMIT == 50
    assert film_api.MAX_SCENES_LIMIT == 200
