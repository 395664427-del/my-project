"""040 T060：自检标注（GT）的结构守卫。

这份 GT 是**自检**标注（同一类模型、无第二人复核），它的价值全在"不夸大"。
所以测试守的不是"标注对不对"（那需要第二个人），而是**标注文件不能悄悄失去诚实声明**：

- 头部必须仍写明覆盖范围与局限（`covers` / `limits`）；
- 每条必须有可复现的卡片文本指纹（`card_action_sha256`），否则重建索引后旧判断会静默失效；
- `action_ok` 只能是三态，`t_end > t_start`，`scene_id` 不重复且按时间有序；
- 报告文件必须仍带"不是准确率"的口径声明。
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[3]
SPEC = REPO / "specs" / "040-film-narrative-index"
GT = SPEC / "gt" / "scenes.yaml"
REPORT = SPEC / "eval-2026-11-10.md"
README = SPEC / "gt" / "README.md"

REQUIRED_FIELDS = (
    "scene_id", "t_start", "t_end", "query_t", "place_zh",
    "present_character_labels", "action_ok", "people_seen",
    "card_action_zh_at_annotation", "card_action_sha256", "notes",
)


def _gt() -> dict:
    return yaml.safe_load(GT.read_text(encoding="utf-8"))


def test_gt_file_exists_and_is_bilingual_on_limits():
    assert GT.is_file(), "GT 文件缺失"
    doc = _gt()
    annotator = doc["annotator"]
    # 诚实声明是这份 GT 的核心；少一条就等于把它当成了独立人工标注
    assert "AI" in annotator["who"] or "助手" in annotator["who"]
    assert "无第二人复核" in annotator["who"] or "无第二" in annotator["who"]
    assert re.search(r"\d+\s*/\s*\d+", annotator["covers"]), annotator["covers"]
    limits = "\n".join(annotator["limits"])
    for phrase in ("不是独立人工标注", "不代表全片", "自证", "身份认定"):
        assert phrase in limits, f"limits 缺少诚实声明：{phrase}"


def test_gt_entries_have_required_fields_and_valid_values():
    doc = _gt()
    scenes = doc["scenes"]
    assert len(scenes) >= 20, f"至少 20 条，当前 {len(scenes)}"
    ids = [str(item["scene_id"]) for item in scenes]
    assert len(ids) == len(set(ids)), "scene_id 重复"
    for item in scenes:
        missing = [field for field in REQUIRED_FIELDS if field not in item]
        assert not missing, f"{item['scene_id']} 缺字段 {missing}"
        assert item["action_ok"] in ("yes", "no", "unknown"), item["action_ok"]
        assert float(item["t_end"]) > float(item["t_start"]), item["scene_id"]
        assert float(item["t_start"]) <= float(item["query_t"]) < float(item["t_end"]), \
            f"{item['scene_id']} 的 query_t 不在区间内"
        assert isinstance(item["present_character_labels"], list)
        assert int(item["people_seen"]) >= 0
        assert re.fullmatch(r"[0-9a-f]{12}", str(item["card_action_sha256"])), \
            f"{item['scene_id']} 的卡片指纹格式不对"
        assert str(item["notes"]).strip(), f"{item['scene_id']} 缺 notes（判断必须可追溯）"


def test_gt_entries_are_time_ordered_and_single_film():
    doc = _gt()
    starts = [float(item["t_start"]) for item in doc["scenes"]]
    assert starts == sorted(starts), "GT 条目应按时间排序（便于对照）"
    film = doc["film"]
    assert film["video_id"] == "v_xcw"
    assert film["year"] == 1948
    # 边界来源必须在文件里说明是索引自身，否则 ±2s 会被误读成精度
    limits = "\n".join(doc["annotator"]["limits"])
    assert "boundary_source" in limits or "取自索引" in limits


def test_gt_readme_states_selfcheck_and_limits():
    assert README.is_file(), "gt/README.md 缺失"
    # README 用 markdown 强调（**…**）包住关键词，判定前先去掉标记再查
    text = README.read_text(encoding="utf-8").replace("*", "").replace("`", "")
    for phrase in ("不是独立人工标注", "不能", "准确率", "算不出来"):
        assert phrase in text, f"README 缺少关键声明：{phrase}"


def test_report_keeps_disclaimer_and_sample_sizes():
    assert REPORT.is_file(), "评测报告缺失（先跑 scripts/eval_film_index.py）"
    text = REPORT.read_text(encoding="utf-8")
    assert "不是准确率" in text
    assert "自检" in text
    assert "无统计显著性" in text or "无统计" in text
    # 每个**统计**比例都要带样本量：出现百分比的地方必须同时出现 n=
    # 例外只有两类：① 规范句（含"必须"，如"证据率必须达到 100%"）；
    # ② 引用块（`>` 开头）里的口径说明。它们不是统计结果，不能要求样本量。
    for line in text.splitlines():
        if "（n=" in line or "n=" in line:
            continue
        if line.lstrip().startswith(">") or "必须" in line:
            continue
        assert not re.search(r"\d+(\.\d+)?%", line), \
            f"这一行有百分比却没有样本量：{line[:80]}"
