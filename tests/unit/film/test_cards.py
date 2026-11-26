"""场景卡解析单测（040 T022 / FR-018–FR-023 / SC-006 / SC-015）。

这里测的不是"模型准不准"，而是**越界与失败会不会被当成成功**：
- 模型编了动机/情绪原因 → 必须 `parse_failed`，不许把编的内容落库；
- 多个字段多一个 → 不收（结构外的东西不进结构化字段）；
- 截断 / 空回复 / 坏 JSON → 必须降级，不许填默认值充成功。

提示词再怎么写，模型都可能越界；能拦住它的只有解析层。
"""

from __future__ import annotations

import pytest

from panoptes.film.cards import (
    CARD_STATUSES,
    CardResult,
    build_prompt,
    card_one,
    parse_card,
    summarize,
)

OK_JSON = ('{"place_zh":"户外草地","place_en":"outdoor grass",'
           '"action_zh":"两人沿着土路行走","action_en":"two people walk along a path"}')


def test_prompt_declares_no_audio_and_no_causality():
    zh = build_prompt("zh")
    assert "没有对白" in zh and "动机" in zh
    en = build_prompt("en")
    assert "no dialogue" in en.lower() and "motives" in en.lower()


def test_clean_json_parses():
    fields, error = parse_card(OK_JSON)
    assert error == ""
    assert fields["place_zh"] == "户外草地"
    assert fields["action_en"].startswith("two people")


def test_json_inside_code_fence_is_tolerated():
    fields, error = parse_card(f"```json\n{OK_JSON}\n```")
    assert error == "" and fields


def test_forbidden_motive_field_is_rejected():
    text = ('{"place_zh":"屋内","action_zh":"他站着","motive":"因为愧疚"}')
    fields, error = parse_card(text)
    assert fields is None
    assert error == "forbidden:motive"


def test_forbidden_emotion_cause_is_rejected():
    fields, error = parse_card('{"place_zh":"屋内","action_zh":"他站着","emotion_cause":"悲伤"}')
    assert fields is None and error.startswith("forbidden:")


def test_unexpected_field_is_rejected():
    fields, error = parse_card('{"place_zh":"屋内","action_zh":"他站着","weather":"下雨"}')
    assert fields is None and error.startswith("unexpected:")


def test_missing_place_or_action_is_rejected():
    assert parse_card('{"action_zh":"他站着"}')[1] == "missing_place"
    assert parse_card('{"place_zh":"屋内"}')[1] == "missing_action"


def test_non_json_and_empty_are_rejected():
    assert parse_card("画面里有人在走")[1] == "no_json"
    assert parse_card("")[1] == "empty"
    assert parse_card("[]")[1] == "no_json"


def test_statuses_are_the_declared_closed_set():
    assert set(CARD_STATUSES) == {
        "ok", "parse_failed", "unreviewed", "low_evidence", "degraded_skipped"}


class _FakeResult:
    def __init__(self, text: str, *, ok: bool = True, truncated: bool = False) -> None:
        self.text = text
        self.ok = ok
        self.truncated = truncated
        self.error = "" if ok else "boom"
        self.latency_s = 0.5
        self.input_tokens = 100
        self.output_tokens = 20


class _FakeClient:
    def __init__(self, results: list) -> None:
        self.results = results
        self.calls = 0

    def call_vision(self, *args, **kwargs):
        result = self.results[min(self.calls, len(self.results) - 1)]
        self.calls += 1
        return result


def test_retry_once_then_succeed():
    client = _FakeClient([_FakeResult("不是 JSON"), _FakeResult(OK_JSON)])
    result = card_one(client, scene_id="s1", frames=["x"], model="m")
    assert result.status == "ok"
    assert result.attempts == 2
    assert client.calls == 2


def test_two_failures_become_parse_failed_without_fake_content():
    client = _FakeClient([_FakeResult("不是 JSON"), _FakeResult("还是不是")])
    result = card_one(client, scene_id="s1", frames=["x"], model="m")
    assert result.status == "parse_failed"
    assert result.place_zh == "" and result.action_zh == "", "失败绝不能填默认内容"
    assert result.error


def test_truncated_output_is_a_failure_not_a_card():
    client = _FakeClient([_FakeResult(OK_JSON, truncated=True),
                          _FakeResult(OK_JSON, truncated=True)])
    result = card_one(client, scene_id="s1", frames=["x"], model="m")
    assert result.status == "parse_failed"
    assert result.error == "truncated"


def test_no_frames_is_low_evidence():
    result = card_one(_FakeClient([_FakeResult(OK_JSON)]), scene_id="s1", frames=[], model="m")
    assert result.status == "low_evidence"


def test_summary_keeps_failure_and_degradation_apart():
    results = [
        CardResult(scene_id="a", status="ok", input_tokens=10, output_tokens=5),
        CardResult(scene_id="b", status="parse_failed"),
        CardResult(scene_id="c", status="degraded_skipped"),
    ]
    summary = summarize(results)
    assert summary["cards_ok"] == 1
    assert summary["cards_parse_failed"] == 1
    assert summary["cards_degraded_skipped"] == 1
    assert summary["input_tokens"] == 10
    # 五类必须分列：既有专属键，也有"其余从未出现的状态补 0"，不做合并统计
    for status in CARD_STATUSES:
        assert f"cards_{status}" in summary
    assert summary["total"] == 3
    assert sum(summary[f"cards_{st}"] for st in CARD_STATUSES) == summary["total"]
