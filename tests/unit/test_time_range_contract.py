"""T010：时间范围键名必须显式归一，缺键不得静默不过滤。

两个契约在仓库里并存：意图槽位/证据用 `start_s/end_s`，检索过滤用 `start/end`。
直接互传时缺键会被当成“没有时间过滤”，把“只看这段”悄悄变成“查了全库”。
"""

from __future__ import annotations

import pytest

from panoptes.agent import search_tools
from panoptes.retrieval.models import normalize_time_range


def test_normalize_accepts_both_key_styles() -> None:
    assert normalize_time_range({"start_s": 1, "end_s": 2}) == {
        "start_s": 1.0, "end_s": 2.0, "start": 1.0, "end": 2.0}
    assert normalize_time_range({"start": 3, "end": 4}) == {
        "start_s": 3.0, "end_s": 4.0, "start": 3.0, "end": 4.0}


def test_normalize_keeps_one_sided_ranges() -> None:
    assert normalize_time_range({"start_s": 5})["start"] == 5.0
    assert normalize_time_range({"end": 9})["end"] == 9.0


def test_normalize_rejects_unknown_keys() -> None:
    with pytest.raises(ValueError):
        normalize_time_range({"from": 1, "to": 2})
    with pytest.raises(ValueError):
        normalize_time_range({"start_s": 9, "end_s": 1})
    with pytest.raises(ValueError):
        normalize_time_range({"start_s": "abc", "end_s": 2})


def test_normalize_empty_is_no_filter() -> None:
    assert normalize_time_range(None) is None
    assert normalize_time_range({}) is None
    assert normalize_time_range({"start_s": None, "end_s": None}) is None


def test_search_returns_invalid_input_instead_of_silent_full_scan() -> None:
    class _Settings:
        retrieval_enabled = True

    result = search_tools.search(
        object(), _Settings(), tenant_id="t1", user_id="u1", lang="zh",
        query="撞击", time_range={"from": 10, "to": 20},
    )
    assert result["status"] == "invalid_input"
    assert result["degraded_reason"] == "invalid_time_range"
    assert result["hits"] == []
