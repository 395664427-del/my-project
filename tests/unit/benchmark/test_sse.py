from __future__ import annotations

import copy
import json
import threading
from pathlib import Path

import pytest

from panoptes.eval.benchmark.external_config import ExternalConfig
from panoptes.eval.benchmark.l0_guard import L0BlockedError, require_l0, validate_l0
from panoptes.eval.benchmark.sse import (
    AnswerSseParser,
    IncrementalSseParser,
    SseLimits,
    SseProtocolError,
)
from panoptes.eval.benchmark.vlx_vr import FakeStream, FakeVLXTransport, VLXClient

FIXTURES = Path(__file__).parents[2] / "fixtures" / "benchmark"
STREAMS = json.loads((FIXTURES / "vlx_sse_streams.json").read_text(encoding="utf-8"))["cases"]
L0 = json.loads((FIXTURES / "l0_attestations.json").read_text(encoding="utf-8"))
MEDIA_HASH = L0["valid"]["source_content_sha256"]


def config() -> ExternalConfig:
    return ExternalConfig(endpoint="https://api.example.com", api_key="synthetic-not-a-real-key")


def client_for(case: str, **kwargs) -> tuple[VLXClient, FakeVLXTransport]:
    transport = FakeVLXTransport(
        [FakeStream([chunk.encode("utf-8") for chunk in STREAMS[case]["chunks"]])],
        stop_outcomes=kwargs.pop("stop_outcomes", None),
    )
    return VLXClient(config(), transport=transport, **kwargs), transport


def run_case(case: str, **kwargs):
    client, transport = client_for(case, **kwargs)
    result = client.run(
        external_attempt_id=f"attempt_{case}", question="Synthetic question?",
        video_url="https://media.example.com/synthetic.mp4",
    )
    return result, transport


def test_incremental_parser_handles_every_byte_boundary_and_multibyte_text() -> None:
    events = (
        "data: {\"id\":\"req_utf8\",\"choices\":[{\"delta\":{\"content\":\"答案\"}}]}\r\n\r\n"
        "data: [DONE]\r\n\r\n"
    ).encode("utf-8")
    for split in range(1, len(events) + 1):
        parser = AnswerSseParser()
        parser.feed(events[:split])
        parser.feed(events[split:])
        result = parser.finish()
        assert result.answer == "答案"
        assert result.public_request_id == "req_utf8"


def test_sse_fields_comments_multiline_and_cr_delimiters() -> None:
    parser = IncrementalSseParser()
    events = parser.feed(b": heartbeat\rdata: first\rdata: second\rid: abc\r\r")
    assert [(event.data, event.event_id) for event in events] == [("first\nsecond", "abc")]
    assert parser.finish() == []


@pytest.mark.parametrize("case", ["normal", "empty_choices_then_done", "unknown_usage"])
def test_fake_client_completed_answer_only(case: str) -> None:
    result, transport = run_case(case)
    expected = STREAMS[case]
    assert result.status == expected["expected_status"]
    assert result.answer == expected["expected_answer"]
    assert result.stats.done_seen is True
    assert result.stats.reasoning_chars_discarded >= 0
    assert result.answer is not None and "synthetic hidden scratch" not in result.answer
    assert len(transport.stream_calls) == 1
    assert transport.stop_calls == []


@pytest.mark.parametrize(
    "case,error",
    [
        ("empty_choices_without_done", "stream_truncated"),
        ("reasoning_only", "empty_answer"),
        ("bad_json", "invalid_json"),
        ("request_id_mismatch", "request_id_mismatch"),
        ("duplicate_done", "duplicate_done"),
        ("event_after_done", "event_after_done"),
    ],
)
def test_fake_client_rejects_bad_streams_without_retry(case: str, error: str) -> None:
    result, transport = run_case(case)
    assert result.status == "invalid_output"
    assert result.error and result.error["reason_code"] == error
    assert result.answer is None
    assert len(transport.stream_calls) == 1


def test_empty_choices_is_not_done() -> None:
    parser = AnswerSseParser()
    parser.feed(
        b"data: {\"id\":\"req\",\"choices\":[{\"delta\":{\"content\":\"partial\"}}]}\n\n"
        b"data: {\"id\":\"req\",\"choices\":[]}\n\n"
    )
    assert parser.stats().empty_choices_seen is True
    assert parser.done_seen is False
    with pytest.raises(SseProtocolError, match="stream_truncated"):
        parser.finish()


def test_missing_request_id_cannot_complete() -> None:
    parser = AnswerSseParser()
    parser.feed(b"data: {\"choices\":[{\"delta\":{\"content\":\"answer\"}}]}\n\ndata: [DONE]\n\n")
    with pytest.raises(SseProtocolError, match="request_id_missing"):
        parser.finish()


def test_invalid_utf8_is_not_repaired() -> None:
    parser = AnswerSseParser()
    with pytest.raises(SseProtocolError, match="invalid_utf8"):
        parser.feed(b"data: \xff\n\n")


def test_response_line_event_answer_and_reasoning_limits() -> None:
    with pytest.raises(SseProtocolError, match="response_limit"):
        AnswerSseParser(limits=SseLimits(max_response_bytes=4)).feed(b"12345")
    with pytest.raises(SseProtocolError, match="line_limit"):
        AnswerSseParser(limits=SseLimits(max_line_bytes=4)).feed(b"data: 12345")
    with pytest.raises(SseProtocolError, match="event_limit"):
        AnswerSseParser(limits=SseLimits(max_events=1)).feed(b"data: [DONE]\n\ndata: [DONE]\n\n")
    with pytest.raises(SseProtocolError, match="answer_limit"):
        AnswerSseParser(limits=SseLimits(max_answer_chars=2)).feed(
            b"data: {\"id\":\"r\",\"choices\":[{\"delta\":{\"content\":\"abc\"}}]}\n\n"
        )
    with pytest.raises(SseProtocolError, match="reasoning_limit"):
        AnswerSseParser(limits=SseLimits(max_reasoning_bytes=2)).feed(
            b"data: {\"id\":\"r\",\"choices\":[{\"delta\":{\"reasoning_content\":\"abc\"}}]}\n\n"
        )


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def test_idle_and_total_time_limits() -> None:
    idle_clock = FakeClock()
    idle = AnswerSseParser(limits=SseLimits(idle_timeout_s=2), clock=idle_clock)
    idle_clock.now = 3
    with pytest.raises(SseProtocolError, match="idle_timeout"):
        idle.feed(b"")
    total_clock = FakeClock()
    total = AnswerSseParser(limits=SseLimits(total_timeout_s=5, idle_timeout_s=50), clock=total_clock)
    total_clock.now = 6
    with pytest.raises(SseProtocolError, match="total_timeout"):
        total.feed(b"")


def test_public_request_id_cancels_stop_and_isolates_late_answer() -> None:
    client, transport = client_for("cancel_and_late")

    def cancel_on_id(public_id: str) -> None:
        assert public_id == "req_cancel"
        stop = client.cancel("attempt_cancel")
        assert stop.status == "succeeded"

    result = client.run(
        external_attempt_id="attempt_cancel", question="q", video_url="https://media.example.com/v",
        on_public_request_id=cancel_on_id,
    )
    assert result.status == "cancelled"
    assert result.answer is None
    assert result.late_result_status == "rejected_cancelled"
    assert result.stop_status == "succeeded"
    assert transport.stop_calls == ["req_cancel"]
    assert len(transport.stream_calls) == 1


def test_stop_failure_is_explicit_and_late_content_still_isolated() -> None:
    client, transport = client_for("cancel_and_late", stop_outcomes=[RuntimeError("synthetic stop failure")])

    def cancel_on_id(_: str) -> None:
        client.cancel_public_request("req_cancel")

    result = client.run(
        external_attempt_id="attempt_cancel", question="q", video_url="https://media.example.com/v",
        on_public_request_id=cancel_on_id,
    )
    assert result.status == "cancelled"
    assert result.answer is None
    assert result.stop_status == "failed"
    assert result.stop_error and result.stop_error["reason_code"] == "stop_failed"
    assert "billing may continue" in result.stop_error["detail_en"]
    assert transport.stop_calls == ["req_cancel"]


def test_restart_tombstone_rejects_late_public_request() -> None:
    client, transport = client_for("normal")
    result = client.run(
        external_attempt_id="attempt_old", question="q", video_url="https://media.example.com/v",
        late_request_status=lambda public_id: "rejected_cancelled" if public_id == "req_normal" else None,
    )
    assert result.status == "cancelled"
    assert result.answer is None
    assert result.late_result_status == "rejected_cancelled"
    assert transport.stop_calls == ["req_normal"]


def test_stale_revision_is_blocked_before_external_side_effect() -> None:
    client, transport = client_for("normal")
    result = client.run(
        external_attempt_id="attempt_old", revision=1, question="q",
        video_url="https://media.example.com/v", is_current=lambda attempt, revision: False,
    )
    assert result.status == "cancelled"
    assert result.late_result_status == "rejected_superseded"
    assert transport.stream_calls == []
    assert transport.stop_calls == []


def test_cancel_before_send_and_transport_timeout_never_retry() -> None:
    client, transport = client_for("normal")
    cancelled = threading.Event()
    cancelled.set()
    result = client.run(
        external_attempt_id="attempt_pre", question="q", video_url="https://media.example.com/v",
        cancel_event=cancelled,
    )
    assert result.status == "cancelled"
    assert transport.stream_calls == []

    timeout_transport = FakeVLXTransport([FakeStream([TimeoutError("synthetic")])])
    timeout_client = VLXClient(config(), transport=timeout_transport)
    timed_out = timeout_client.run(
        external_attempt_id="attempt_timeout", question="q", video_url="https://media.example.com/v",
    )
    assert timed_out.status == "timed_out"
    assert len(timeout_transport.stream_calls) == 1


def test_usage_is_null_not_zero_and_public_usage_is_projected() -> None:
    unknown, _ = run_case("unknown_usage")
    assert unknown.usage is None
    known, _ = run_case("normal")
    assert known.usage == {"input_tokens": 11, "output_tokens": 2}


def test_no_l0_or_local_evidence_is_added_to_external_payload() -> None:
    result, transport = run_case("normal")
    assert result.ok
    payload = transport.stream_calls[0]["payload"]
    serialized = json.dumps(payload, ensure_ascii=False)
    assert "candidates" not in payload
    assert "covered_intervals" not in serialized
    assert "synthetic-control-v1" not in serialized
    assert payload["model"] == "vlx-vr"
    assert payload["temperature"] == 0
    assert payload["thinking"] is True
    assert payload["reasoning_effort"] == "medium"


def test_l0_guard_accepts_complete_zero_model_attestation() -> None:
    decision = validate_l0(L0["valid"], source_content_sha256=MEDIA_HASH, duration_s=12.0)
    assert decision.allowed
    view = decision.require()
    assert view.model_calls == 0
    assert view.frames_examined == 24
    assert "candidates" not in view.__dict__
    assert len(view.attestation_sha256) == 64


def test_l0_guard_rejects_gap_invalid_control_and_media_mismatch() -> None:
    gap = validate_l0(L0["coverage_gap"], source_content_sha256=MEDIA_HASH, duration_s=12.0)
    assert not gap.allowed
    assert "l0_coverage_gap" in {reason.reason_code for reason in gap.reasons}
    control = validate_l0(L0["invalid_control"], source_content_sha256=MEDIA_HASH, duration_s=12.0)
    assert "l0_control_invalid" in {reason.reason_code for reason in control.reasons}
    mismatch = validate_l0(L0["valid"], source_content_sha256="f" * 64, duration_s=12.0)
    assert "l0_media_mismatch" in {reason.reason_code for reason in mismatch.reasons}


def test_l0_guard_requires_intervals_zero_calls_and_honest_cost() -> None:
    ratio_only = copy.deepcopy(L0["valid"])
    del ratio_only["covered_intervals"]
    ratio_only["coverage_ratio"] = 1.0
    decision = validate_l0(ratio_only, source_content_sha256=MEDIA_HASH, duration_s=12.0)
    assert "l0_intervals_missing" in {reason.reason_code for reason in decision.reasons}
    ratio_only["covered_intervals"] = [[0, 12]]
    ratio_only["model_calls"] = 1
    ratio_only["local_cost"]["cpu_s"] = None
    decision = validate_l0(ratio_only, source_content_sha256=MEDIA_HASH, duration_s=12.0)
    codes = {reason.reason_code for reason in decision.reasons}
    assert {"l0_not_zero_model", "l0_cost_invalid"} <= codes
    with pytest.raises(L0BlockedError):
        require_l0(None, source_content_sha256=MEDIA_HASH, duration_s=12.0)


def test_l0_reasons_are_bilingual() -> None:
    decision = validate_l0(L0["coverage_gap"], source_content_sha256=MEDIA_HASH, duration_s=12.0)
    assert all(reason.detail_zh and reason.detail_en for reason in decision.reasons)


pytestmark = pytest.mark.unit
