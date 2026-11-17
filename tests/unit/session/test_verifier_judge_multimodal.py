"""043 T172：内容复核的裁判必须真的看到像素。

纯离线测试：不触网，模型调用被替换成记录器。
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from panoptes.agent.loop import verifier_judge

pytestmark = pytest.mark.unit

FRAME = "A" * 400  # 足够长的 base64 载荷被视为像素而不是文本


class _FakeResult:
    def __init__(self, text: str = "supported") -> None:
        self.ok = True
        self.text = text
        self.input_tokens = 7
        self.output_tokens = 3
        self.latency_s = 0.01


class _Recorder:
    def __init__(self) -> None:
        self.vision: list[tuple[list[str], str]] = []
        self.text: list[list[dict[str, Any]]] = []


def _resolved() -> Any:
    return SimpleNamespace(
        configured=True, fast_model="fake-model", strong_model="fake-model",
        base_url="http://127.0.0.1:9/v1", api_key="test-key", source="test")


def _read(content: Any) -> SimpleNamespace:
    return SimpleNamespace(content=content)


def test_content_review_sends_the_actual_frames(monkeypatch: pytest.MonkeyPatch) -> None:
    """T172 反例：内容层不得只发文本。"""
    recorder = _Recorder()

    def _vision(self, frames, prompt, **kwargs):
        recorder.vision.append((list(frames), prompt))
        return _FakeResult()

    def _text(self, messages, **kwargs):
        recorder.text.append(list(messages))
        return _FakeResult()

    monkeypatch.setattr("panoptes.llm.client.LLMClient.call_vision", _vision, raising=False)
    monkeypatch.setattr("panoptes.llm.client.LLMClient.call_text", _text, raising=False)

    judge = verifier_judge.build_judge(_resolved(), lang="zh")
    assert judge is not None
    answer = judge({"claim": {"statement_zh": "画面里有一辆车。"},
                    "reads": [_read({"frames": [FRAME, FRAME]})]})
    assert answer == "supported"
    assert recorder.vision, "内容复核没有走多模态调用"
    assert len(recorder.vision[0][0]) == 2
    assert recorder.text == [], "有像素时不得退化成纯文本复核"


def test_text_only_evidence_uses_text_and_stays_honest(monkeypatch: pytest.MonkeyPatch) -> None:
    recorder = _Recorder()
    monkeypatch.setattr(
        "panoptes.llm.client.LLMClient.call_text",
        lambda self, messages, **kwargs: (recorder.text.append(list(messages)), _FakeResult())[1],
        raising=False)
    monkeypatch.setattr(
        "panoptes.llm.client.LLMClient.call_vision",
        lambda self, frames, prompt, **kwargs: pytest.fail("没有像素时不得走视觉调用"),
        raising=False)
    judge = verifier_judge.build_judge(_resolved(), lang="zh")
    assert judge is not None
    judge({"claim": {"statement_zh": "间隙为 0。"}, "reads": [_read({"text": "gap=0.00px"})]})
    assert recorder.text, "纯文本证据应当走文本复核"
    assert "gap=0.00px" in str(recorder.text[0])


def test_unreadable_evidence_is_not_a_silent_pass(monkeypatch: pytest.MonkeyPatch) -> None:
    """T172 反例：读不到任何内容时必须显式失败，不得记成已复核。"""
    monkeypatch.setattr(
        "panoptes.llm.client.LLMClient.call_text",
        lambda self, messages, **kwargs: pytest.fail("读不到内容时不得调用模型"),
        raising=False)
    monkeypatch.setattr(
        "panoptes.llm.client.LLMClient.call_vision",
        lambda self, frames, prompt, **kwargs: pytest.fail("读不到内容时不得调用模型"),
        raising=False)
    judge = verifier_judge.build_judge(_resolved(), lang="zh")
    assert judge is not None
    with pytest.raises(RuntimeError) as excinfo:
        judge({"claim": {"statement_zh": "有一辆车。"}, "reads": [_read(None)]})
    assert "reviewer_content_not_readable" in str(excinfo.value)


def test_cost_entry_records_the_real_frame_count(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "panoptes.llm.client.LLMClient.call_vision",
        lambda self, frames, prompt, **kwargs: _FakeResult(),
        raising=False)
    judge = verifier_judge.build_judge(_resolved(), lang="zh")
    assert judge is not None
    judge({"claim": {"statement_zh": "有一辆车。"}, "reads": [_read({"frames": [FRAME]})]})
    entries = verifier_judge.cost_entries(judge)
    assert entries and entries[0]["image_count"] == 1, entries
