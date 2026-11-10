"""040 T025 / FR-036 / FR-039 / FR-040：场景表产物补全（四件事）。

要守的四点，都是"看起来做了其实没做"的重灾区：

1. **证据帧必须落地**：每张帧都要能按 `<var>/<path>` 找到；一张都没有时写
   「无证据帧」而不是留空（留空会被读成"这个场景没有画面"）；
2. **英文版缺译写 "not available"**：不得把中文复制过去冒充英文；
3. **双页是两份独立文件**（`scenes.zh.html` / `scenes.en.html`），不是一页双语列；
4. **幂等**：同一输入两次渲染，六个文件逐字节相同（含 base64 缩略图）。

另外覆盖：`scenes.json` 字段集合、返回值里的 `bytes` 与磁盘一致、页脚指纹四项齐全。
"""

from __future__ import annotations

import hashlib
import json

from PIL import Image

from panoptes.film.render import scene_table
from panoptes.film.store import FilmStore
from panoptes.platform.db import Database

EXPECTED_JSON_FIELDS = {
    "scene_id", "t_start", "t_end", "act_id", "place_zh", "place_en",
    "action_zh", "action_en", "card_status", "characters", "evidence_frames",
}


def _jpeg(path, color=(110, 130, 150)) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (320, 200), color).save(path, format="JPEG")


def _seed(tmp_path):
    """一部"片"：3 个场景（中英齐全 / 缺英文 / 无证据帧）+ 1 个角色 + 1 条镜头。"""
    var = tmp_path / "var"
    frames = var / "film" / "v1" / "frames"
    _jpeg(frames / "scenes" / "sc_a_00.jpg")
    _jpeg(frames / "scenes" / "sc_a_01.jpg")
    _jpeg(frames / "scenes" / "sc_b_00.jpg")
    _jpeg(frames / "kf_00000.jpg")

    store = FilmStore(Database(tmp_path / "render.db"), tenant_id="t1", user_id="u1")
    store.upsert_index(
        index_id="fix_v1", video_id="v1", fingerprint="film@abcdef0123456789",
        status="ready",
        coverage={"shots_total": 1, "shots_attributed": 1, "shots_unprocessed": 0,
                  "scenes_total": 3,
                  "coverage_updated_at": "2026-11-10T12:00:00+08:00",
                  "scene_segments_version": "film_scene_v1@deadbeef"},
        cost={},
    )
    store.replace_shots("v1", [
        {"shot_id": "sh_v1_00000", "t_start": 0.0, "t_end": 10.0,
         "method": "ffmpeg-scene", "confidence": 0.5,
         "scene_id": "sc_a", "keyframe": "film/v1/frames/kf_00000.jpg"},
    ])
    store.replace_scenes("v1", [
        {"scene_id": "sc_a", "t_start": 0.0, "t_end": 10.0, "act_id": "act_1",
         "place_text_zh": "室内", "place_text_en": "Indoors",
         "place_inferred": 1, "action_zh": "一名女子在桌旁整理纸张",
         "action_en": "A woman sorts papers at a table",
         "card_status": "ok", "confidence": 0.71, "evidence_frames": []},
        {"scene_id": "sc_b", "t_start": 10.0, "t_end": 20.0, "act_id": "act_1",
         "place_text_zh": "庭院", "place_text_en": "",
         "place_inferred": 1, "action_zh": "男子穿过后院",
         "action_en": "",  # 缺英文 → 页面必须写 not available，不能抄中文
         "card_status": "ok", "confidence": None, "evidence_frames": []},
        {"scene_id": "sc_c", "t_start": 20.0, "t_end": 30.0, "act_id": "act_1",
         "place_text_zh": "未知", "place_text_en": "",
         "place_inferred": 1, "action_zh": "", "action_en": "",
         "card_status": "unreviewed", "confidence": None, "evidence_frames": []},
    ])
    store.replace_characters("v1", [
        {"character_id": "chr_v1_01", "label_zh": "角色01 · 深色长衫",
         "label_en": "Character 01 · dark gown", "ordinal_label": "",
         "appearance_desc": {}, "first_seen_t": 1.0, "total_duration_s": None,
         "scene_count": 2, "naming_source": "descriptive",
         "centroid": [], "possible_same_person": []},
    ])
    store.replace_appearances("v1", [
        {"appearance_id": "app_v1_01_0000", "scene_id": "sc_a",
         "character_id": "chr_v1_01", "t_start": 1.0, "t_end": 1.1,
         "visibility": "visible", "confidence": 0.9, "candidate_ids": [],
         "evidence_frames": []},
        {"appearance_id": "app_v1_01_0001", "scene_id": "sc_b",
         "character_id": "chr_v1_01", "t_start": 11.0, "t_end": 11.1,
         "visibility": "visible", "confidence": 0.9, "candidate_ids": [],
         "evidence_frames": []},
    ])
    return store, var


def _sha(path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _render(tmp_path, out_name: str):
    store, var = _seed(tmp_path)
    out = tmp_path / out_name
    files = scene_table.render_scene_table_full(
        store, "v1", out, var_dir=var)
    return files, out, var


# ---------------------------------------------------------------------------
# 四件产物都生成
# ---------------------------------------------------------------------------
def test_full_renderer_produces_six_files_with_sizes(tmp_path):
    files, out, _var = _render(tmp_path, "out")

    names = sorted(entry["path"].name for entry in files)
    assert names == ["scenes.csv", "scenes.en.html", "scenes.html",
                     "scenes.json", "scenes.md", "scenes.zh.html"]
    for entry in files:
        assert entry["path"].is_file()
        assert entry["bytes"] == entry["path"].stat().st_size > 0, entry


def test_legacy_three_files_keep_their_paths(tmp_path):
    _files, out, _var = _render(tmp_path, "out")

    assert (out / "scenes.csv").is_file()
    assert (out / "scenes.md").is_file()
    assert (out / "scenes.html").is_file()
    legacy = (out / "scenes.html").read_text(encoding="utf-8")
    # 旧页保持"一页双语列"的形状，不被新页面替换
    assert "<span class='en'>" in legacy or "<span class='en'>" in legacy or "场景 ID" in legacy


# ---------------------------------------------------------------------------
# 证据帧：落地校验 / 折叠 / 无帧如实写
# ---------------------------------------------------------------------------
def test_evidence_frames_are_landable_and_rendered_as_details(tmp_path):
    _files, out, var = _render(tmp_path, "out")
    html_zh = (out / "scenes.zh.html").read_text(encoding="utf-8")

    assert "<details><summary>2 帧</summary>" in html_zh, "sc_a 有两张场景证据帧"
    assert "data:image/jpeg;base64," in html_zh, "内联缩略图（x=2.78MB 级别的片子走内联）"

    payload = json.loads((out / "scenes.json").read_text(encoding="utf-8"))
    by_id = {item["scene_id"]: item for item in payload}
    evidence = by_id["sc_a"]["evidence_frames"]
    assert len(evidence) == 2
    for relative in evidence:
        assert not relative.startswith("/"), "证据帧用相对 var/ 的路径"
        assert (var / relative).is_file(), f"证据帧必须能落地：{relative}"


def test_scene_without_evidence_says_so_instead_of_blank(tmp_path):
    _files, out, _var = _render(tmp_path, "out")
    html_zh = (out / "scenes.zh.html").read_text(encoding="utf-8")
    html_en = (out / "scenes.en.html").read_text(encoding="utf-8")
    payload = json.loads((out / "scenes.json").read_text(encoding="utf-8"))

    # sc_c 没有场景证据帧，也没有镜头关键帧 → 必须写"无证据帧"
    assert scene_table.NO_EVIDENCE_ZH in html_zh
    assert scene_table.NO_EVIDENCE_EN in html_en
    no_evidence = [item for item in payload if item["scene_id"] == "sc_c"]
    assert no_evidence and no_evidence[0]["evidence_frames"] == []


# ---------------------------------------------------------------------------
# 英文缺译：not available，不复制中文
# ---------------------------------------------------------------------------
def test_english_page_marks_missing_translation_instead_of_copying_chinese(tmp_path):
    _files, out, _var = _render(tmp_path, "out")
    html_en = (out / "scenes.en.html").read_text(encoding="utf-8")

    assert scene_table.NOT_AVAILABLE_EN in html_en
    # sc_b 的英文 place/action 为空：英文页不得出现那条中文原文
    assert "男子穿过后院" not in html_en
    assert "庭院" not in html_en
    payload = json.loads((out / "scenes.json").read_text(encoding="utf-8"))
    by_id = {item["scene_id"]: item for item in payload}
    assert by_id["sc_b"]["action_en"] == "", "JSON 保留空值，由消费方决定怎么显示"


def test_two_language_pages_are_separate_single_language_documents(tmp_path):
    _files, out, _var = _render(tmp_path, "out")
    zh = (out / "scenes.zh.html").read_text(encoding="utf-8")
    en = (out / "scenes.en.html").read_text(encoding="utf-8")

    assert '<html lang="zh-CN">' in zh and '<html lang="en">' in en
    assert "场景 ID" in zh and "Scene ID" not in zh
    assert "Scene ID" in en and "场景 ID" not in en


# ---------------------------------------------------------------------------
# 指纹脚注
# ---------------------------------------------------------------------------
def test_footer_carries_fingerprint_and_confidence_caveat(tmp_path):
    _files, out, _var = _render(tmp_path, "out")
    zh = (out / "scenes.zh.html").read_text(encoding="utf-8")
    en = (out / "scenes.en.html").read_text(encoding="utf-8")

    for text in ("film@abcdef0123456789", "fix_v1",
                 "2026-11-10T12:00:00+08:00", "film_scene_v1@deadbeef"):
        assert text in zh, f"中文页脚缺 {text}"
        assert text in en, f"英文页脚缺 {text}"
    assert "不代表内容正确" in zh
    assert "not the probability that the content is correct" in en


# ---------------------------------------------------------------------------
# 幂等 + JSON 字段
# ---------------------------------------------------------------------------
def test_render_is_idempotent(tmp_path):
    files_a, out_a, _var = _render(tmp_path / "a", "out")
    files_b, out_b, _var2 = _render(tmp_path / "b", "out")

    for entry in files_a:
        name = entry["path"].name
        assert _sha(out_a / name) == _sha(out_b / name), f"{name} 两次渲染不一致"


def test_scenes_json_field_set_and_alignment(tmp_path):
    _files, out, _var = _render(tmp_path, "out")
    payload = json.loads((out / "scenes.json").read_text(encoding="utf-8"))

    assert len(payload) == 3, "三个场景都要有，不能因为卡片状态过滤"
    for item in payload:
        assert set(item) == EXPECTED_JSON_FIELDS
        assert isinstance(item["characters"], list)
        for character in item["characters"]:
            assert set(character) == {"character_id", "label_zh", "label_en"}
    first = payload[0]
    assert first["act_id"] == "act_1"
    assert first["characters"][0]["character_id"] == "chr_v1_01"
    # 与 film_api payload 的差异：这里 evidence_frames 是**路径列表**，
    # API 里为了载荷体积只给数量（见模块 docstring）。
    assert isinstance(first["evidence_frames"], list)
