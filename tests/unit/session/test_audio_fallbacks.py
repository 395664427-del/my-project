"""043 timeout/cancellation/late-result fences; no real provider is invoked."""
from __future__ import annotations

from pathlib import Path
import threading

from panoptes.agent.session.audio_tools import (
    AudioToolService,
    TranscriptionRequest,
    as_execution_outcome,
    audio_tool_descriptor,
)
from panoptes.agent.session.budget import BudgetLedger
from panoptes.agent.session.invocation import PlanRequest, ToolInvocationWrapper
from panoptes.evidence.audio import transcript_evidence
from panoptes.media.audio import (
    AudioMediaInfo,
    AudioWindow,
    BackendIdentity,
    TranscriptionStatus,
)
from panoptes.agent import run_events
from panoptes.platform.db import Database

IDENTITY = BackendIdentity(
    backend_id="fixture.asr", backend_version="1", model_id="fixture",
    model_version="1", weights_hash="a" * 64, parameters_hash="b" * 64,
)


def raw_transcript():
    return {
        "status": "ok", "complete": True,
        "segments": [{
            "segment_id": "seg_late", "t_start": 0.0, "t_end": 1.0, "text": "late words",
            "words": [{"t_start": 0.0, "t_end": 1.0, "text": "late"}],
        }],
    }


class BlockingBackend:
    def __init__(self):
        self.started = threading.Event()
        self.release = threading.Event()
        self.calls = 0

    def identity(self):
        return IDENTITY

    def transcribe(self, **_kwargs):
        self.calls += 1
        self.started.set()
        assert self.release.wait(5), "test backend was not released"
        return raw_transcript()


def service(backend, path: Path) -> AudioToolService:
    return AudioToolService(
        backend=backend,
        prober=lambda _path: AudioMediaInfo(path=path, has_audio=True, duration_s=4.0),
    )


def request(path: Path, invocation_id: str, timeout_s=2.0) -> TranscriptionRequest:
    return TranscriptionRequest(
        invocation_id=invocation_id,
        working_set_revision=1,
        path=path,
        window=AudioWindow(t_start=0.0, t_end=4.0),
        timeout_s=timeout_s,
    )


def evidence_kwargs():
    return {
        "investigation_id": "inv_late", "tenant_id": "tenant_a", "user_id": "user_a",
        "source_id": "video_a", "content_hash": "c" * 64,
        "timebase_id": "tb_a", "timebase_version": "pts-v1",
        "question_id": "q_late", "tool_invocation_id": "call_late",
    }


def test_timeout_and_late_completion_are_separate_and_never_merge_evidence(tmp_path: Path) -> None:
    media = tmp_path / "late.mp4"
    media.write_bytes(b"fixture")
    backend = BlockingBackend()
    execution = service(backend, media).start(request(media, "call_timeout", timeout_s=0.01))
    assert backend.started.wait(1)

    timed_out = execution.wait()
    assert timed_out.status == TranscriptionStatus.TIMED_OUT
    assert timed_out.merge_allowed is False
    assert timed_out.evidence(**evidence_kwargs()).coverage_observations == ()

    backend.release.set()
    late = execution.poll_late(timeout_s=1)
    assert late is not None
    assert late.status == TranscriptionStatus.LATE_REJECTED
    assert late.late_reason == "rejected_timeout"
    assert late.audit_only is True
    assert late.outcome.status == TranscriptionStatus.SUCCEEDED
    assert late.outcome.cost.wall_s is not None
    assert late.merge_allowed is False
    quarantined = late.evidence(**evidence_kwargs())
    assert quarantined.observations == ()
    assert quarantined.coverage_observations == ()
    assert execution.wait().status == TranscriptionStatus.TIMED_OUT


def test_cancellation_is_not_failure_timeout_or_late_rejection(tmp_path: Path) -> None:
    media = tmp_path / "cancel.mp4"
    media.write_bytes(b"fixture")
    backend = BlockingBackend()
    execution = service(backend, media).start(request(media, "call_cancel"))
    assert backend.started.wait(1)

    cancelled = execution.cancel()
    assert cancelled.status == TranscriptionStatus.CANCELLED
    assert cancelled.late_reason is None
    assert cancelled.merge_allowed is False

    backend.release.set()
    late = execution.poll_late(timeout_s=1)
    assert late is not None
    assert late.status == TranscriptionStatus.LATE_REJECTED
    assert late.late_reason == "rejected_cancelled"
    assert late.outcome.status == TranscriptionStatus.SUCCEEDED


def test_old_revision_completion_is_late_rejected_with_quarantined_cost(tmp_path: Path) -> None:
    media = tmp_path / "revision.mp4"
    media.write_bytes(b"fixture")
    backend = BlockingBackend()
    execution = service(backend, media).start(request(media, "call_revision"))
    assert backend.started.wait(1)
    execution.advance_revision(2)
    backend.release.set()

    late = execution.wait()
    assert late.status == TranscriptionStatus.LATE_REJECTED
    assert late.late_reason == "rejected_revision"
    assert late.audit_only is True
    assert late.outcome.cost.cpu_s is not None
    assert late.evidence(**evidence_kwargs()).complete is False


def test_failed_backend_result_does_not_become_no_speech_or_empty_success(tmp_path: Path) -> None:
    media = tmp_path / "failed.mp4"
    media.write_bytes(b"fixture")

    class FailedBackend:
        def identity(self):
            return IDENTITY

        def transcribe(self, **_kwargs):
            return {"status": "failed", "reason": "invalid audio", "segments": []}

    result = service(FailedBackend(), media).transcribe(request(media, "call_failed"))
    assert result.status == TranscriptionStatus.FAILED
    assert result.status != TranscriptionStatus.NO_SPEECH
    assert result.status != TranscriptionStatus.NO_AUDIO_TRACK
    assert result.outcome.transcript is None
    assert result.merge_allowed is False


def test_accepted_success_is_not_retroactively_rejected_by_a_later_revision(tmp_path: Path) -> None:
    media = tmp_path / "accepted.mp4"
    media.write_bytes(b"fixture")

    class ImmediateBackend:
        def identity(self):
            return IDENTITY

        def transcribe(self, **_kwargs):
            return raw_transcript()

    execution = service(ImmediateBackend(), media).start(request(media, "call_accepted"))
    accepted = execution.wait()
    assert accepted.status == TranscriptionStatus.SUCCEEDED
    execution.advance_revision(2)
    assert execution.poll_late() is None
    assert execution.wait() is accepted


def test_041_projection_keeps_cost_but_late_has_no_observation_or_coverage(tmp_path: Path) -> None:
    media = tmp_path / "cost.mp4"
    media.write_bytes(b"fixture")
    backend = BlockingBackend()
    execution = service(backend, media).start(request(media, "call_cost", timeout_s=0.01))
    assert backend.started.wait(1)
    execution.wait()
    backend.release.set()
    late = execution.poll_late(timeout_s=1)
    assert late is not None

    outcome = as_execution_outcome(late, evidence_context=evidence_kwargs())
    assert outcome.observations == ()
    assert outcome.coverage_delta == ()
    assert outcome.cost_entries[0]["kind"] == "local_compute"
    assert outcome.cost_entries[0]["usage"]["cpu_s"] is not None
    assert outcome.result["status"] == "late_rejected"


def test_audio_descriptor_executes_through_real_041_wrapper(tmp_path: Path) -> None:
    media = tmp_path / "descriptor.mp4"
    media.write_bytes(b"fixture")

    class ImmediateBackend:
        def identity(self):
            return IDENTITY

        def transcribe(self, **_kwargs):
            return raw_transcript()

    context = evidence_kwargs() | {"investigation_id": "inv_audio_tool", "question_id": "q_audio_tool"}
    descriptor = audio_tool_descriptor(service(ImmediateBackend(), media), evidence_context=context)
    db = Database(tmp_path / "audio_tool.db")
    ledger = BudgetLedger("inv_audio_tool", as_of="2026-11-17T00:00:00Z")
    wrapper = ToolInvocationWrapper(
        db,
        tenant_id="tenant_a",
        user_id="user_a",
        trace_id="trc_audio_tool",
        run_id="run_audio_tool",
        turn_id="turn_audio_tool",
        investigation_id="inv_audio_tool",
        tools=[descriptor],
        ledger=ledger,
        config_hash="cfg_audio_tool",
    )
    arguments = {
        "invocation_id": "call_audio_tool",
        "working_set_revision": 1,
        "path": str(media),
        "window": {"t_start": 0.0, "t_end": 4.0},
        "language": "en",
        "timeout_s": 2.0,
    }
    planned = wrapper.plan(PlanRequest(
        working_set_revision=1,
        question_id="q_audio_tool",
        capability_id=descriptor.capability_id,
        arguments=arguments,
        why={"zh": "需要词级语音证据。", "en": "Word-timed speech evidence is required."},
        expected_evidence_gain={"zh": "增加音频模态。", "en": "Add the audio modality."},
        gap_kind="modality",
        estimated_usage={name: 0 for name in (
            "model_calls", "input_tokens", "output_tokens", "cpu_s", "wall_s", "decoded_frames", "storage_bytes",
        )},
        coverage_intent={
            "question_id": "q_audio_tool",
            "partition": "indexed",
            "window": {"t_start": 0.0, "t_end": 4.0, "timebase_id": "tb_a", "timebase_version": "pts-v1"},
            "roi": {
                "kind": "not_applicable", "coordinate_space": "not_applicable",
                "bbox": None, "polygon": None, "frame_width": None, "frame_height": None,
                "srid": None, "target_entity_ids": [], "target_tracklet_ids": [],
            },
            "modality": "audio",
            "max_gap_target_s": None,
            "semantic_required": True,
            "measurement_required": False,
        },
        idempotency_key="audio.tool.test",
        invocation_id="call_audio_tool",
    ))
    terminal = wrapper.execute(planned["invocation_id"], gap_kind="modality")

    assert terminal["execution_status"] == "succeeded"
    assert terminal["execution"]["observation_ids"]
    assert terminal["execution"]["coverage_observation_ids"]
    assert terminal["execution"]["cost_entry_ids"]
    events = run_events.read_trace(db, "tenant_a", "user_a", "trc_audio_tool")
    observed = next(item for item in events if item["event_type"] == "observed")
    assert observed["payload"]["observations"][0]["observation_type"] == "asr"
    assert observed["payload"]["coverage_delta"][0]["modality"] == "audio"
    assert ledger.consume_trace_events(events) == 1
    entry = ledger.entries[0]
    assert entry["kind"] == "local_compute"
    assert entry["usage"]["model_calls"] == 1
    assert entry["usage"]["cpu_s"] is not None
