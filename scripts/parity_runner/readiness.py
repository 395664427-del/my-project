"""Separate offline mechanism verification from REAL_RUN external evidence."""
from __future__ import annotations

from typing import Any

_MECHANISMS = (
    (
        "DECODE_TELEMETRY_AND_GROUP_CAP_OFFLINE_VALIDATED",
        "OpenCV/ffmpeg 父计时、活动 decode 与进程组 CPU 周期 cap 已由合成故障注入验证。",
        "Parent-timed OpenCV/ffmpeg decode and active decode/process-group CPU caps passed synthetic fault injection.",
        "tests/unit/test_parity_runner_resources.py",
    ),
    (
        "FRAME_PTS_RETRY_SEMANTIC_ATTESTATION_OFFLINE_VALIDATED",
        "真实 PTS/time_base、非零/VFR、重试/compat、模型输入与语义成功清单的校验器已验证。",
        "The real-PTS/timebase, nonzero/VFR, retry/compat, model-input and semantic-success manifest validator passed offline tests.",
        "tests/unit/test_parity_runner_ledger.py",
    ),
    (
        "USAGE_FEE_LATE_RECONCILIATION_OFFLINE_VALIDATED",
        "失败/迟到/工具内 usage 与费用的 append-only 投影已验证，未知绝不按 0 汇总。",
        "Append-only failed/late/in-tool usage and fee projection passed offline tests; unknown is never totaled as zero.",
        "tests/unit/test_parity_runner_ledger.py",
    ),
    (
        "RESPONSE_INFLIGHT_QUEUE_ADMISSION_OFFLINE_VALIDATED",
        "queue/inflight/HTTP 事前准入与响应 token/byte/seconds、超时和迟到响应已验证。",
        "Queue/inflight/HTTP pre-admission and response token/byte/seconds, timeout and late-response enforcement passed offline tests.",
        "tests/unit/test_parity_runner_ledger.py",
    ),
    (
        "UNIFIED_PREPLAN_GUARD_OFFLINE_VALIDATED",
        "AST preplan 扫描与运行时 hook 防绕已证明可在 harness 前拒绝规划调用。",
        "AST preplan scanning and runtime hook guards proved denial of planning calls before the harness.",
        "tests/unit/test_parity_runner_resources.py",
    ),
    (
        "ARTIFACT_FLOW_AB_NINE_DIMENSION_OFFLINE_VALIDATED",
        "8 单元 artifact、flow A/B 与九维 parity 的合成采集、篡改和 unknown 反例已验证。",
        "Synthetic eight-unit artifact, flow A/B and nine-dimension parity collection, tamper and unknown cases passed offline tests.",
        "tests/unit/test_parity_runner_artifacts.py",
    ),
    (
        "GATEWAY_PROFILE_ATTESTATION_OFFLINE_VALIDATED",
        "非秘密 profile/gateway 的属主、模型、nonce、时效和 fingerprint 校验已验证。",
        "Non-secret profile/gateway owner, model, nonce, expiry and fingerprint validation passed offline tests.",
        "tests/unit/test_parity_runner_artifacts.py",
    ),
)

# Keep these stable IDs for callers. They now explicitly describe external evidence,
# not missing offline mechanisms. No actual run is implied by the mechanisms above.
_BLOCKERS = (
    (
        "DECODE_SECONDS_NOT_FULLY_MEASURED",
        "DECODE_TELEMETRY_AND_GROUP_CAP_OFFLINE_VALIDATED",
        "当前真实媒体全路径的逐调用 decode 产物仍待 REAL_RUN 采集；合成遥测不等于实测。",
        "Per-call decode artifacts for all current real-media paths still require REAL_RUN collection; synthetic telemetry is not an actual measurement.",
    ),
    (
        "CPU_AND_DECODE_CAP_NOT_FULLY_ENFORCED",
        "DECODE_TELEMETRY_AND_GROUP_CAP_OFFLINE_VALIDATED",
        "当前主机/生产工作池的完整进程组 CPU 与 decode 采样仍待执行前证明；本机 ps 可用性不能替代该证据。",
        "Complete process-group CPU/decode sampling on the current host and production pools still needs pre-execution proof; local ps availability is not that evidence.",
    ),
    (
        "FRAME_PTS_AND_MODEL_INPUT_ATTESTATION_INCOMPLETE",
        "FRAME_PTS_RETRY_SEMANTIC_ATTESTATION_OFFLINE_VALIDATED",
        "当前模型的逐调用真实帧、PTS、重试与语义成功 manifest 尚未由生产适配器产生。",
        "Actual per-call frame, PTS, retry and semantic-success manifests have not yet been produced by production adapters.",
    ),
    (
        "USAGE_AND_LATE_COST_RECONCILIATION_INCOMPLETE",
        "USAGE_FEE_LATE_RECONCILIATION_OFFLINE_VALIDATED",
        "当前网关的失败/迟到/工具内 usage、单价、币种和金额仍未知，必须实际对账。",
        "Current-gateway failed/late/in-tool usage, unit prices, currency and amount remain unknown and require actual reconciliation.",
    ),
    (
        "RESPONSE_AND_CONCURRENCY_CAPS_NOT_FULLY_ENFORCED",
        "RESPONSE_INFLIGHT_QUEUE_ADMISSION_OFFLINE_VALIDATED",
        "生产 SDK/worker 的实际开始、响应、超时和迟到生命周期尚未接入该准入器并留证。",
        "Actual production SDK/worker start, response, timeout and late lifecycles have not yet been wired to this admission controller and evidenced.",
    ),
    (
        "UNIFIED_PREPLAN_ZERO_NOT_PROVEN",
        "UNIFIED_PREPLAN_GUARD_OFFLINE_VALIDATED",
        "当前 unified 生产源码/运行时尚未证明 pre-plan=0；guard 只在受控执行时生效，不能倒推生产为零。",
        "Current unified production source/runtime has not proven pre-plan=0; the guard applies only to controlled execution and does not prove production behavior.",
    ),
    (
        "ARTIFACT_AND_PARITY_ACCEPTANCE_NOT_FULLY_COLLECTED",
        "ARTIFACT_FLOW_AB_NINE_DIMENSION_OFFLINE_VALIDATED",
        "8 单元真实产物、flow A/B 和九维 parity 仍未实际生成；合成 manifest 不是当前交付证据。",
        "Actual artifacts, flow A/B and nine-dimension parity for all eight units have not been produced; synthetic manifests are not current delivery evidence.",
    ),
    (
        "GATEWAY_ATTESTATION_NOT_INDEPENDENTLY_VERIFIED",
        "GATEWAY_PROFILE_ATTESTATION_OFFLINE_VALIDATED",
        "当前公开 profile/gateway 的独立 attestation 仍待执行前冻结；不得读取数据库或凭证来伪造它。",
        "An independent attestation of the current public profile/gateway still needs pre-execution freezing; it must not be fabricated by reading a database or credentials.",
    ),
)


def offline_mechanisms() -> list[dict[str, Any]]:
    return [{
        "code": code,
        "status": "CODE_CLOSED_OFFLINE",
        "message_zh": zh,
        "message_en": en,
        "evidence": evidence,
        "real_run_evidence": False,
    } for code, zh, en, evidence in _MECHANISMS]


def enforcement_blockers() -> list[dict[str, str]]:
    return [{
        "code": code,
        "status": "EXTERNAL_EVIDENCE_PENDING",
        "offline_mechanism": mechanism,
        "message_zh": zh,
        "message_en": en,
    } for code, mechanism, zh, en in _BLOCKERS]


def readiness_report() -> dict[str, Any]:
    return {
        "schema_version": "043-parity-readiness@2",
        "real_run_status": "REAL_RUN_BLOCKED_NOT_FULLY_ENFORCED",
        "offline_mechanisms": offline_mechanisms(),
        "execution_blockers": enforcement_blockers(),
        "message_zh": "列出的代码机制仅完成离线验证；外部 blocker 必须靠当前源码、媒体和网关的真实证据关闭。",
        "message_en": "The listed code mechanisms are offline-verified only; external blockers require real evidence from current source, media and gateway.",
    }
