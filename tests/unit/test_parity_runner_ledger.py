"""Frame attestation, usage/fee and admission lifecycle fault injection."""
from __future__ import annotations

import threading
import time

import pytest

from scripts.parity_runner.admission import AdmissionController
from scripts.parity_runner.common import RunnerError
from scripts.parity_runner.frames import FrameAttestationLedger, validate_attempt_attestation
from scripts.parity_runner.usage import UsageLedger, zero_model_usage

SOURCE = "c" * 64


def _frame(index: int, pts: int) -> dict:
    return {
        "source_sha256": SOURCE,
        "timebase_version": "tb-test@1",
        "decode_index": index,
        "pts": pts,
        "time_base": "1/1000",
        "source_start_offset_s": 1.0,
        "media_time_s": pts / 1000 - 1.0,
        "decode_status": "decoded",
        "seek_status": "verified",
        "clock_source": "decoded_pts",
        "estimated": False,
    }


def _attempt(call_id: str = "call-1", index: int = 1, retry_of=None,
             compatibility: bool = False) -> dict:
    return {
        "call_id": call_id,
        "logical_call_id": "logical-1",
        "http_attempt_index": index,
        "retry_of": retry_of,
        "compatibility": compatibility,
        "visual": True,
        "decoded_frames": [_frame(0, 1000), _frame(1, 1100), _frame(2, 1300)],
        "model_input_indices": [0, 1] if index == 1 else [0, 1, 2],
        "semantic_success_indices": [0, 1] if index == 1 else [0, 2],
    }


def test_frame_attestation_vfr_nonzero_pts_retry_and_compat_totals() -> None:
    ledger = FrameAttestationLedger(source_sha256=SOURCE, timebase_version="tb-test@1",
                                    model_input_frames_per_call=12)
    ledger.add(_attempt())
    ledger.add(_attempt("call-2", 2, "call-1", compatibility=True))
    summary = ledger.summary(required_logical_call_ids={"logical-1"})
    assert summary["complete"] is True
    assert summary["decoded_frames"] == 6
    assert summary["model_input_frames_without_retry"] == 2
    assert summary["model_input_frames_with_retries"] == 5
    assert summary["semantic_success_frames"] == 4
    assert summary["compatibility_attempts"] == 1


def test_frame_attestation_orphan_duplicate_bad_pts_and_missing_frames_rejected() -> None:
    with pytest.raises(RunnerError) as exc:
        FrameAttestationLedger(source_sha256=SOURCE, timebase_version="tb-test@1").add(
            _attempt("orphan", 2, "missing-parent"))
    assert "RETRY_PARENT_MISSING" in exc.value.message_zh
    ledger = FrameAttestationLedger(source_sha256=SOURCE, timebase_version="tb-test@1")
    ledger.add(_attempt())
    with pytest.raises(RunnerError) as exc:
        ledger.add(_attempt())
    assert exc.value.code == "ATTESTATION_CALL_DUPLICATE"
    bad = _attempt("bad-pts")
    bad["decoded_frames"][1]["media_time_s"] = 99.0
    with pytest.raises(RunnerError) as exc:
        FrameAttestationLedger(source_sha256=SOURCE, timebase_version="tb-test@1").add(bad)
    assert "MEDIA_TIME_PTS_MISMATCH" in exc.value.message_zh
    missing = _attempt("missing")
    del missing["decoded_frames"]
    assert "DECODED_FRAME_MANIFEST_MISSING" in validate_attempt_attestation(
        missing, source_sha256=SOURCE, timebase_version="tb-test@1")


def test_frame_attestation_semantic_subset_cap_and_required_logical_set() -> None:
    bad = _attempt("bad-semantic")
    bad["semantic_success_indices"] = [0, 2]
    errors = validate_attempt_attestation(
        bad, source_sha256=SOURCE, timebase_version="tb-test@1", model_input_frames_per_call=1)
    assert "SEMANTIC_SUCCESS_NOT_MODEL_INPUT" in errors
    assert "MODEL_INPUT_FRAMES_PER_CALL_OVERSHOOT" in errors
    ledger = FrameAttestationLedger(source_sha256=SOURCE, timebase_version="tb-test@1")
    ledger.add(_attempt())
    summary = ledger.summary(required_logical_call_ids={"logical-1", "logical-missing"})
    assert summary["complete"] is False
    assert summary["missing_logical_call_ids"] == ["logical-missing"]


def test_frame_attestation_rejects_nan_and_non_bool_visual_flag() -> None:
    nan = _attempt("nan")
    nan["decoded_frames"][0]["media_time_s"] = float("nan")
    errors = validate_attempt_attestation(nan, source_sha256=SOURCE, timebase_version="tb-test@1")
    assert "MEDIA_TIME_S_INVALID" in errors
    bad_visual = _attempt("visual-flag")
    bad_visual["visual"] = "yes"
    assert "VISUAL_FLAG_INVALID" in validate_attempt_attestation(
        bad_visual, source_sha256=SOURCE, timebase_version="tb-test@1")


def _known_usage(input_tokens: int, output_tokens: int) -> dict:
    return {
        "input_tokens": input_tokens, "output_tokens": output_tokens,
        "usage_available": True,
    }


def _fee(amount: str, currency: str = "USD") -> dict:
    return {"amount": amount, "currency": currency}


def test_usage_failed_late_tool_fee_projection_never_fakes_zero() -> None:
    ledger = UsageLedger()
    ledger.record(event_id="e1", call_id="c1", attempt_id="a1", kind="direct",
                  status="succeeded", usage=_known_usage(10, 5), fee=_fee("1.0"))
    ledger.record(event_id="e2", call_id="c2", attempt_id="a2", kind="tool",
                  status="timed_out", usage=None, fee=None)
    ledger.record(event_id="e3", call_id="c2", attempt_id="a2", kind="tool",
                  status="late", usage=_known_usage(7, 2), fee=_fee("0.5"), late=True)
    ledger.record(event_id="e4", call_id="c3", attempt_id="a3", kind="review",
                  status="failed", usage={"input_tokens": 0, "output_tokens": 0}, fee=None)
    summary = ledger.summary()
    assert summary["actual_http_attempts"] == 3
    assert summary["actual_model_calls"] == 3
    assert summary["input_tokens"] is None and summary["output_tokens"] is None
    assert summary["known_input_tokens"] == 17 and summary["known_output_tokens"] == 7
    assert summary["unknown_usage_attempts"] == 1
    assert summary["late_events"] == 1 and summary["late_attempts"] == 1
    assert summary["tool_attempts"] == 1 and summary["failed_attempts"] == 1
    assert summary["amount"] is None and summary["known_amount"] == "1.5"
    assert summary["fee_available"] is False
    assert "timed_out" not in {event["status"] for event in ledger.projection() if event["attempt_id"] == "a2"}
    with pytest.raises(RunnerError) as exc:
        ledger.authorize(input_tokens=1, caps={"input_tokens": 100})
    assert exc.value.code == "USAGE_UNKNOWN_CAP_UNPROVEN"
    assert ledger.cap_violations({"input_tokens": 100, "amount": "2"})["unknown"] == ["input_tokens", "amount"]


def test_usage_duplicate_zero_model_and_cap_equality() -> None:
    empty = UsageLedger()
    assert zero_model_usage(0, empty)["input_tokens"] == 0
    ledger = UsageLedger()
    ledger.record(event_id="e1", call_id="c1", attempt_id="a1", kind="direct",
                  status="succeeded", usage=_known_usage(10, 5), fee=_fee("1.0"))
    ledger.authorize(input_tokens=90, output_tokens=5, amount="1.0",
                     caps={"input_tokens": 100, "output_tokens": 10, "amount": "2"})
    with pytest.raises(RunnerError):
        ledger.authorize(input_tokens=91, caps={"input_tokens": 100})
    with pytest.raises(RunnerError):
        ledger.record(event_id="e1", call_id="c1", attempt_id="a1", kind="direct",
                      status="succeeded", usage=_known_usage(1, 1))
    assert ledger.cap_violations({"input_tokens": 9, "amount": "0.5"})["overshoot"] == [
        "input_tokens", "amount"]
    with pytest.raises(RunnerError):
        zero_model_usage(0, ledger)


def _controller(**overrides) -> AdmissionController:
    values = {
        "max_inflight": 2, "max_queued": 2,
        "max_single_response_tokens": 10, "max_single_response_bytes": 100,
        "max_single_response_seconds": 2.0, "max_http_attempts": 10,
        "retry_additional_per_call": 1, "compatibility_per_call": 1,
    }
    values.update(overrides)
    return AdmissionController(**values)


def test_admission_queue_inflight_retry_compat_and_response_equality() -> None:
    controller = _controller()
    for call_id in ("c1", "c2"):
        controller.submit(call_id)
    with pytest.raises(RunnerError) as exc:
        controller.submit("c4")
    assert exc.value.code == "QUEUE_CAP_DENIED"
    assert controller.start_next() == "c1"
    assert controller.start_next() == "c2"
    controller.submit("c3")
    assert controller.start_next() is None
    controller.begin_http_attempt("c1", "a1")
    controller.begin_http_attempt("c1", "a2")
    with pytest.raises(RunnerError) as exc:
        controller.begin_http_attempt("c1", "a3")
    assert exc.value.code == "RETRY_CAP_DENIED"
    assert controller.complete("a1", usage=_known_usage(5, 10), response_bytes=50,
                               elapsed_s=1.0, final=False) == []
    controller.begin_http_attempt("c1", "compat", compatibility=True)
    assert controller.complete("a2", usage=_known_usage(5, 10), response_bytes=100,
                               elapsed_s=2.0) == []
    assert controller.start_next() == "c3"
    controller.begin_http_attempt("c3", "c3-a")
    controller.complete("c3-a", usage=_known_usage(1, 1), response_bytes=1, elapsed_s=0.1)
    snapshot = controller.snapshot()
    assert snapshot["max_observed_inflight"] == 2 and snapshot["max_observed_queued"] == 2
    assert snapshot["inflight"] == 1  # c2 remains active
    assert snapshot["http_attempts"] == 4


def test_response_overshoot_unknown_usage_timeout_and_late_response() -> None:
    controller = _controller()
    controller.start("c1")
    controller.begin_http_attempt("c1", "a1")
    errors = controller.complete("a1", usage=_known_usage(1, 11),
                                 response_bytes=101, elapsed_s=2.1)
    assert set(errors) == {"RESPONSE_BYTES_OVERSHOOT", "RESPONSE_SECONDS_OVERSHOOT",
                           "RESPONSE_TOKENS_OVERSHOOT"}
    controller.start("c2")
    controller.begin_http_attempt("c2", "a2")
    assert controller.complete("a2", usage=None, response_bytes=1, elapsed_s=0.1) == [
        "RESPONSE_USAGE_UNKNOWN"]
    controller.start("c3")
    controller.begin_http_attempt("c3", "a3")
    controller.timeout("c3")
    assert controller.complete("a3", usage=_known_usage(4, 3), response_bytes=10,
                               elapsed_s=3.0, late=True) == ["RESPONSE_SECONDS_OVERSHOOT"]
    with pytest.raises(RunnerError) as exc:
        controller.complete("a3", usage=_known_usage(4, 3), response_bytes=10,
                            elapsed_s=3.0, late=True)
    assert exc.value.code == "RESPONSE_DUPLICATE"
    controller.start("c4")
    controller.begin_http_attempt("c4", "a4")
    assert controller.complete("a4", usage=_known_usage(1, 1), response_bytes=101,
                               elapsed_s=0.1, final=False) == ["RESPONSE_BYTES_OVERSHOOT"]
    with pytest.raises(RunnerError) as exc:
        controller.begin_http_attempt("c4", "a5")
    assert exc.value.code == "CALL_NOT_INFLIGHT"
    snapshot = controller.snapshot()
    assert snapshot["timed_out_calls"] == 0
    late_response = next(item for item in snapshot["responses"] if item["attempt_id"] == "a3")
    assert late_response["late"] is True
    assert late_response["usage"]["input_tokens"] == 4


def test_zero_response_token_cap_requires_known_zero_not_unknown() -> None:
    controller = _controller(max_single_response_tokens=0)
    controller.start("unknown")
    controller.begin_http_attempt("unknown", "unknown-a")
    assert controller.complete("unknown-a", usage=None, response_bytes=0,
                               elapsed_s=0.0) == ["RESPONSE_USAGE_UNKNOWN"]
    controller.start("zero")
    controller.begin_http_attempt("zero", "zero-a")
    assert controller.complete("zero-a", usage=_known_usage(0, 0),
                               response_bytes=0, elapsed_s=0.0) == []
    controller.start("positive")
    controller.begin_http_attempt("positive", "positive-a")
    assert controller.complete("positive-a", usage=_known_usage(0, 1),
                               response_bytes=0, elapsed_s=0.0) == ["RESPONSE_TOKENS_OVERSHOOT"]


def test_admission_concurrent_start_never_exceeds_inflight_cap() -> None:
    controller = _controller(max_queued=0)
    failures = []

    def work(index: int) -> None:
        call_id = f"c{index}"
        try:
            controller.start(call_id)
            controller.begin_http_attempt(call_id, f"a{index}")
            time.sleep(0.01)
            controller.complete(f"a{index}", usage=_known_usage(1, 1),
                                response_bytes=1, elapsed_s=0.01)
        except RunnerError as exc:
            failures.append(exc.code)

    threads = [threading.Thread(target=work, args=(index,)) for index in range(12)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    snapshot = controller.snapshot()
    assert snapshot["max_observed_inflight"] <= 2
    assert len(snapshot["responses"]) + len(failures) == 12
    assert set(failures).issubset({"INFLIGHT_CAP_DENIED"})
    with pytest.raises(RunnerError) as exc:
        controller.submit("queue-denied")
    assert exc.value.code == "QUEUE_CAP_DENIED"
