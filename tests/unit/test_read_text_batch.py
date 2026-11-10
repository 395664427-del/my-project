"""T037：批量窗口 OCR（FR-019/020）。

要点：单窗失败不影响其它窗；不可读如实返回三档（readable/blurry/unavailable）；
没有后端时 `available=False` 且不假装"画面没字"。
"""

from __future__ import annotations

import pytest

from panoptes.agent.tools import read_text


def _windows() -> list[dict]:
    return [
        {"t0": 0.0, "t1": 2.0},
        {"t_start": 3.0, "t_end": 4.0},
        {"window": {"t0": 5.0, "t1": 6.0}},
        (7.0, 8.0),
    ]


def test_batch_returns_per_window_contract() -> None:
    def fake(window: dict) -> dict:
        return {"text": f"plate@{window['t0']}", "confidence": 0.9}

    result = read_text.read_text_batch(_windows(), fake)
    assert result["available"] is True
    assert result["method"] == "ocr.batch.v1"
    assert len(result["results"]) == 4
    for item in result["results"]:
        assert item["readability"] == "readable"
        assert item["text"].startswith("plate@")
        assert item["confidence"] == pytest.approx(0.9)
        assert item["method"] == "ocr.batch.v1"
        assert item["reason"] and item["reason_en"]
        assert set(item["window"]) == {"t0", "t1"}
    assert result["counts"] == {"readable": 4, "blurry": 0, "unavailable": 0}
    # 合并文本带窗口标记，只含可读结果
    assert "[0.0-2.0s]" in result["text"]
    assert result["text"].count("plate@") == 4


def test_one_failed_window_does_not_discard_the_others() -> None:
    def fake(window: dict) -> dict:
        if window["t0"] == 3.0:
            raise TimeoutError("gateway timeout")
        return {"text": "苏F·R23P2", "confidence": 0.8}

    result = read_text.read_text_batch(_windows(), fake)
    assert result["available"] is True
    assert len(result["results"]) == 4, "单窗失败不得丢掉整批"
    failed = [r for r in result["results"] if r["readability"] == "unavailable"]
    assert len(failed) == 1
    assert failed[0]["reason_code"] == "ocr_failed"
    assert "TimeoutError" in failed[0]["reason"]
    assert result["counts"] == {"readable": 3, "blurry": 0, "unavailable": 1}


def test_blurry_is_not_no_text() -> None:
    """OCR 跑了但没读出可辨认文字 → blurry，并声明不能当成"没有文字"。"""
    result = read_text.read_text_batch([{"t0": 0, "t1": 1}], lambda w: {"text": ""})
    item = result["results"][0]
    assert item["readability"] == "blurry"
    assert item["reason_code"] == "no_legible_text"
    assert "不等于画面里没有文字" in item["reason"]


def test_low_confidence_becomes_blurry() -> None:
    result = read_text.read_text_batch(
        [{"t0": 0, "t1": 1}],
        lambda w: {"text": "看不清的车牌", "confidence": 0.2},
        min_confidence=0.5,
    )
    item = result["results"][0]
    assert item["readability"] == "blurry"
    assert item["reason_code"] == "low_confidence"
    assert item["text"] == "看不清的车牌"  # 低置信文本仍保留，只是不算可读


def test_string_result_is_readable_without_confidence() -> None:
    result = read_text.read_text_batch([{"t0": 0, "t1": 1}], lambda w: " 出口 300m ")
    item = result["results"][0]
    assert item["readability"] == "readable"
    assert item["text"] == "出口 300m"
    assert item["reason_code"] == "readable_no_confidence"


def test_none_result_is_unavailable_not_no_text() -> None:
    result = read_text.read_text_batch([{"t0": 0, "t1": 1}], lambda w: None)
    item = result["results"][0]
    assert item["readability"] == "unavailable"
    assert item["reason_code"] == "ocr_returned_none"
    assert "无法判定" in item["reason"]


def test_backend_error_field_is_unavailable() -> None:
    result = read_text.read_text_batch(
        [{"t0": 0, "t1": 1}],
        lambda w: {"ok": False, "error": "vision_call_failed"},
    )
    item = result["results"][0]
    assert item["readability"] == "unavailable"
    assert item["reason_code"] == "ocr_failed"
    assert "vision_call_failed" in item["reason"]


def test_no_backend_is_honest() -> None:
    result = read_text.read_text_batch(_windows())
    assert result["available"] is False
    assert result["reason_code"] == "no_ocr_backend"
    assert result["reason"] and result["reason_en"]
    assert all(item["readability"] == "unavailable" for item in result["results"])
    assert result["counts"]["unavailable"] == 4
    assert result["text"] == ""


def test_backend_object_with_available_flag() -> None:
    class OfflineBackend:
        available = False
        reason = "needs a vision profile"

        def __call__(self, window):  # pragma: no cover - 不应被调用
            raise AssertionError("offline backend must not be called")

    result = read_text.read_text_batch([{"t0": 0, "t1": 1}], OfflineBackend())
    assert result["available"] is False
    assert "needs a vision profile" in result["reason"]
    assert result["results"][0]["readability"] == "unavailable"


def test_invalid_window_does_not_poison_the_batch() -> None:
    def fake(window: dict) -> dict:
        return {"text": "OK", "confidence": 0.9}

    result = read_text.read_text_batch([{"bad": 1}, {"t0": 0, "t1": 1}], fake)
    assert result["results"][0]["readability"] == "unavailable"
    assert result["results"][0]["reason_code"] == "invalid_window"
    assert result["results"][1]["readability"] == "readable"


def test_empty_windows_is_not_an_error() -> None:
    result = read_text.read_text_batch([], lambda w: "x")
    assert result["available"] is True
    assert result["results"] == []
    assert result["reason_code"] == "no_windows"
    assert result["text"] == ""


def test_non_callable_backend_is_honest() -> None:
    result = read_text.read_text_batch([{"t0": 0, "t1": 1}], "not-a-callable")
    assert result["available"] is False
    assert result["reason_code"] == "no_ocr_backend"
