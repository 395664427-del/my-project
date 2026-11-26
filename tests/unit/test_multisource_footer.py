"""回归：多视频回答的覆盖尾注必须逐源给出，不得合并到单时间轴（容器覆盖自相矛盾缺陷）。

机制：`_coverage_map_from_working_set` 检测多源后把逐源覆盖附在 cov["per_source_coverage"]，
`answer_footer` 据此逐段渲染。两者都不是受冻结指纹保护的符号。
"""
from __future__ import annotations

import pytest

from panoptes.agent.core import _coverage_map_from_working_set
from panoptes.agent.loop import runtime as loop_runtime

pytestmark = pytest.mark.unit


def _ws(sources: list[str], *, order: list[str] | None = None) -> dict:
    records = [
        {"record_status": "committed", "coverage_id": f"c{i}", "source_id": sid,
         "partition": "sampled", "window": {"t_start": 0.0, "t_end": 14.0},
         "timestamps": [0.0, 2.0, 4.0], "modality": "visual"}
        for i, sid in enumerate(sources)
    ]
    return {
        "fingerprints": [{"source_id": sid} for sid in (order or sources)],
        "coverage_cube": {"records": records},
    }


def test_projection_attaches_per_source_coverage_for_multi_source() -> None:
    proj = _coverage_map_from_working_set(_ws(["v1", "v2"]))
    ps = proj["coverage"].get("per_source_coverage")
    assert isinstance(ps, dict) and set(ps) == {"v1", "v2"}
    assert ps["v1"]["ordinal"] == 1 and ps["v2"]["ordinal"] == 2


def test_footer_is_per_source_not_merged() -> None:
    proj = _coverage_map_from_working_set(_ws(["v1", "v2"]))
    footer = loop_runtime.answer_footer(proj["coverage"], lang="zh")
    assert "逐源覆盖声明" in footer
    assert "第1段（v1）" in footer
    assert "第2段（v2）" in footer
    assert footer.count("未看/未细看区间") == 2


def test_footer_ordinal_follows_attachment_order() -> None:
    proj = _coverage_map_from_working_set(_ws(["v1", "v2"], order=["v2", "v1"]))
    footer = loop_runtime.answer_footer(proj["coverage"], lang="zh")
    assert "第1段（v2）" in footer
    assert "第2段（v1）" in footer


def test_single_source_keeps_legacy_footer() -> None:
    proj = _coverage_map_from_working_set(_ws(["v1"]))
    assert "per_source_coverage" not in proj["coverage"]
    footer = loop_runtime.answer_footer(proj["coverage"], lang="zh")
    assert "逐源覆盖声明" not in footer
    assert "未看/未细看区间" in footer


def test_empty_working_set_footer_empty() -> None:
    assert loop_runtime.answer_footer({}, lang="zh") == ""


def test_footer_en_labels() -> None:
    proj = _coverage_map_from_working_set(_ws(["v1", "v2"]))
    footer = loop_runtime.answer_footer(proj["coverage"], lang="en")
    assert "Per-source coverage" in footer
    assert "segment 1 (v1)" in footer
