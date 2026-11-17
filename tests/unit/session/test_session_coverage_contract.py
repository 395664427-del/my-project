"""043 T172：「工具 → 会话」的类型化覆盖契约。

两条反例直接对应 spec SC-006 与 012 审计里反复出现的同一个漏洞：

* 101 秒区间只成功判读 12 帧 → **不得**通过强否定门；
* 同样的区间按 0.5fps 密帧覆盖 → **可以**通过。

这两条只依赖会话工作集里那个立方体的**形状**（records + source_observations），
因此也证明"会话产出的覆盖"与"停止门读到的覆盖"是同一份事实。
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from panoptes.agent.session.graph_builder import observation_from_envelope
from panoptes.evidence.coverage import CoverageCube
from panoptes.evidence.graph import (
    Acquisition,
    MethodRef,
    Observation,
    ObservationPayload,
    ObservationValidity,
    ROI,
    Window,
)

pytestmark = pytest.mark.unit

INVESTIGATION = "inv_coverage_contract"
TENANT = "tenant_coverage_contract"
USER = "user_coverage_contract"
QUESTION = "q_turn_1"


def _session_shaped_cube(*, frame_count: int, duration_s: float,
                        partition: str = "inspected") -> dict:
    """Build the cube shape the session persists (records + source_observations)."""
    window = Window(t_start=0.0, t_end=duration_s,
                    timebase_id="tb_contract", timebase_version="v1")
    step = duration_s / max(1, frame_count)
    timestamps = [
        {"t": round(min(duration_s - 1e-3, step * index), 6),
         "frame_no": index,
         "observation_id": "obs_contract_1",
         "source_frame": None}
        for index in range(frame_count)
    ]
    observation = Observation(
        observation_id="obs_contract_1",
        investigation_id=INVESTIGATION,
        tenant_id=TENANT,
        user_id=USER,
        observation_type="visual",
        tool_invocation_id=None,
        source_id="video_contract",
        content_hash="a" * 64,
        timebase_id=window.timebase_id,
        window=window,
        timestamps=timestamps,
        roi=ROI(kind="full_frame", coordinate_space="not_applicable"),
        modality="visual",
        method=MethodRef(
            capability_id="video.zoom", capability_version="1.0.0",
            provider_id="builtin.eyes", provider_version="1.0.0",
            parameters_hash="sha256:" + "b" * 64),
        payload=ObservationPayload(
            summary=None, quotes=[], fields={"frames": frame_count},
            # 成功判读必须带采集事实：解码/模型输入/语义成功三个数分列。
            acquisition=Acquisition(
                decoded_frame_count=frame_count,
                model_input_frame_count=frame_count,
                semantic_success_frame_count=frame_count,
                actual_input_manifest_ref=None)),
        validity=ObservationValidity(state="valid"),
        semantic_status="succeeded",
        created_at=datetime.now(UTC),
    )
    cube = CoverageCube(coverage_cube_id="cc_contract", investigation_id=INVESTIGATION)
    cube.commit(
        observation,
        coverage_id="cov_contract_1",
        question_id=QUESTION,
        partition=partition,
        working_set_revision=1,
        measurement_validity="not_applicable",
    )
    # 会话工作集里的立方体就是这个形状（partition 只是显示投影）。
    return {
        "coverage_cube_id": cube.coverage_cube_id,
        "investigation_id": cube.investigation_id,
        "revision": cube.revision,
        "as_of": cube.as_of.isoformat() if cube.as_of else None,
        "observation_ids": list(cube.observation_ids),
        "question_texts": dict(cube.question_texts),
        "records": [item.model_dump(mode="json") for item in cube.records],
        "source_observations": {
            coverage_id: item.model_dump(mode="json")
            for coverage_id, item in cube.source_observations.items()
        },
        "failed_history": [],
        "negative_assessments": [],
    }


def _assess(snapshot: dict):
    cube = CoverageCube.from_snapshot(snapshot)
    return cube.assess_negative(
        claim_id="clm_negative_1",
        window=Window(t_start=0.0, t_end=101.0, timebase_id="tb_contract",
                      timebase_version="v1"),
        question_id=QUESTION,
        roi=ROI(kind="full_frame", coordinate_space="not_applicable"),
        modality="visual",
        source_id="video_contract",
    )


def test_twelve_frames_over_101_seconds_cannot_pass_the_negative_gate() -> None:
    """T172 反例：稀疏抽样不得支撑"没有发生"。"""
    snapshot = _session_shaped_cube(frame_count=12, duration_s=101.0)
    assessment = _assess(snapshot)
    assert assessment.allowed is False
    assert any("gap" in str(code) or "density" in str(code)
               for code in assessment.blockers), assessment.blockers


def test_dense_coverage_clears_the_sampling_gap_blocker() -> None:
    """密帧覆盖必须消除"采样太稀"这一条阻断。

    这里**不**断言整门放行：放行还需要源帧验证（source_frame_unverified）
    与对照有效性（control_invalid），那是另外两件事。此处只证明密度门
    读的是真实帧点与最大空洞，而不是分区秒数。
    """
    sparse = _assess(_session_shaped_cube(frame_count=12, duration_s=101.0))
    dense = _assess(_session_shaped_cube(frame_count=202, duration_s=101.0))
    assert "sampling_gap_too_large" in sparse.blockers, sparse.blockers
    assert "sampling_gap_too_large" not in dense.blockers, dense.blockers
    assert dense.time_ok is True, dense


def test_session_cube_restores_the_typed_records() -> None:
    """会话产出的形状必须能被停止门还原成真正的权威立方体。"""
    snapshot = _session_shaped_cube(frame_count=12, duration_s=101.0)
    restored = CoverageCube.from_snapshot(snapshot)
    assert restored.records, "还原后没有任何 CoverageObservation"
    assert restored.source_observations, "还原后没有源观测"


def test_envelope_round_trip_keeps_the_session_identity() -> None:
    """从 041 信封还原的 Observation 必须属于本次调查，而不是某个 legacy 占位。"""
    snapshot = _session_shaped_cube(frame_count=3, duration_s=6.0)
    envelope = {
        "evidence": {"kind": "observation", "id": "obs_contract_1"},
        "observation_type": "visual",
        "source_id": "video_contract",
        "content_hash": "sha256:" + "a" * 64,
        "validity": "valid",
        "semantic_status": "succeeded",
        "typed_payload": {
            "observation_id": "obs_contract_1",
            "window": {"t_start": 0.0, "t_end": 6.0,
                       "timebase_id": "tb_contract", "timebase_version": "v1"},
            "timestamps": [{"t": 0.5, "frame_no": 1, "observation_id": "obs_contract_1",
                            "source_frame": None}],
            "roi": {"kind": "full_frame", "coordinate_space": "not_applicable"},
            "method": {"capability_id": "video.zoom", "capability_version": "1.0.0",
                       "provider_id": "builtin.eyes", "provider_version": "1.0.0",
                       "parameters_hash": "sha256:" + "b" * 64},
        },
        "artifact_refs": [],
    }
    rebuilt = observation_from_envelope(
        envelope, investigation_id=INVESTIGATION, tenant_id=TENANT, user_id=USER)
    assert rebuilt is not None
    assert rebuilt.investigation_id == INVESTIGATION
    assert rebuilt.tenant_id == TENANT
