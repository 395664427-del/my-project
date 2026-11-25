"""043 T017 typed tool invocation planning and actual-execution wrapper.

The wrapper is deliberately not a planner: callers choose each tool and supply its
complete arguments, reason, expected gain, cost and coverage intent. It validates
those inputs, translates them to 041 commands, and executes an approved invocation
at most once. The 041 writer remains the only event/sequence authority.

No invocation table is introduced. Short-lived lease and projection-context caches
are runtime facilities only; committed invocation state is always rebuilt from 041.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import re
import threading
import uuid
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal, Protocol

from jsonschema import Draft202012Validator, FormatChecker

from ...platform.db import Database
from .. import run_events
from . import measurement_summary
from .budget import APPROVAL_KINDS, COST_KINDS, DIMENSIONS, BudgetError, BudgetLedger

Permission = Literal["read", "spend", "write"]
_GAP_KINDS = {
    "time", "space", "entity", "modality", "measurement",
    "alternative_hypothesis", "verification", "delivery",
}
_TERMINAL_STATES = {"succeeded", "failed", "cancelled", "late_rejected"}
_PRODUCER = {"component": "session-invocation-wrapper", "version": "1.0.0"}
_ORIGIN = {
    "kind": "runtime", "source": "runtime", "source_id": None,
    "source_run_id": None, "source_seq": None, "migration_id": None, "losses": [],
}
_SCHEMA_PATH = (
    Path(__file__).resolve().parents[4]
    / "specs/043-unified-investigation-session/contracts/tool-invocation.schema.json"
)
_REASON_TEXT = {
    "invalid_arguments": ("工具参数不符合 Provider 输入契约。", "Tool arguments do not satisfy the provider input contract."),
    "cost_estimate_required": ("ReAct 必须显式给出本次工具调用的成本估算；未知维度须标为 unknown。", "ReAct must provide an explicit tool-cost estimate; unknown dimensions must be marked unknown."),
    "shared_reason_not_executable": ("不同工具不得共用同一个理由。", "Distinct tools cannot share one reason."),
    "confirmation_required": ("该工具调用尚未获得用户批准。", "This tool invocation has not been approved by the user."),
    "plan_not_executable": ("当前计划修订不可执行。", "The current plan revision is not executable."),
    "revision_conflict": ("工作状态修订已经变化。", "The working-set revision has changed."),
    "approval_config_mismatch": ("批准未绑定当前配置哈希。", "The approval is not bound to the current configuration hash."),
    "execution_lease_unavailable": ("执行租约不可用，未调用 Provider。", "The execution lease is unavailable; the provider was not called."),
    "spend_policy_mismatch": ("支出政策与冻结计划不一致。", "The spend policy differs from the frozen plan."),
    "projection_context_required": ("缺少只读投影所需的调用上下文。", "Projection-only invocation context is required."),
    "budget_ledger_required": ("支出调用必须连接统一预算账本。", "A spend invocation requires the unified budget ledger."),
    "invocation_projection_invalid": ("调用投影不符合 043 契约。", "The invocation projection does not satisfy the 043 contract."),
    "capability_version_mismatch": ("当前 Provider 与已批准版本不一致。", "The current provider differs from the approved version."),
    "unknown_question_id": ("传入了不存在的 question_id；请改用当前案卷中的合法子问题 ID。", "Unknown question_id; select one of the active question IDs in dossier_view."),
    "unknown_hypothesis_id": ("传入了不存在的 hypothesis_id；请改用当前案卷中的合法假说 ID。", "Unknown hypothesis_id; select one of the valid hypothesis IDs in dossier_view."),
}


class InvocationError(ValueError):
    """Safe bilingual wrapper rejection; never includes provider argument values."""

    def __init__(self, code: str, *, valid_ids: Iterable[str] = (), detail: str = ""):
        self.code = code
        ids = [str(item) for item in valid_ids if str(item)]
        self.valid_ids = tuple(ids)
        zh, en = _REASON_TEXT.get(code, ("工具调用请求被拒绝。", "The tool invocation was rejected."))
        if ids:
            joined = ", ".join(ids[:12])
            zh = f"{zh}（合法 ID：[{joined}]）"
            en = f"{en} (valid IDs: [{joined}])"
        elif detail:
            zh = f"{zh}（{detail}）"
            en = f"{en} ({detail})"
        self.message = {"zh": zh, "en": en}
        msg = f"{code}: valid_ids={ids}" if ids else (f"{code}: {detail}" if detail else code)
        super().__init__(msg)


@dataclass(frozen=True)
class ToolDescriptor:
    """One typed catalog entry; ``method_ref`` is its immutable 041 method identity."""

    capability_id: str
    capability_version: str
    provider_id: str
    provider_version: str
    input_schema: Mapping[str, Any]
    handler: Callable[[dict[str, Any]], ExecutionOutcome | Mapping[str, Any]] | None = None
    permission: Permission = "read"
    output_schema: Mapping[str, Any] | None = None
    engine: str = "openjiuwen.ReActAgent"

    def __post_init__(self) -> None:
        if self.permission not in {"read", "spend", "write"}:
            raise ValueError("invalid tool permission")
        Draft202012Validator.check_schema(dict(self.input_schema))
        if self.output_schema is not None:
            Draft202012Validator.check_schema(dict(self.output_schema))

    @property
    def parameters_hash(self) -> str:
        return run_events.canonical_hash({
            "input_schema": self.input_schema,
            "output_schema": self.output_schema,
        })

    @property
    def method_ref(self) -> dict[str, Any]:
        return {
            "capability_id": self.capability_id,
            "capability_version": self.capability_version,
            "provider_id": self.provider_id,
            "provider_version": self.provider_version,
            "parameters_hash": self.parameters_hash,
        }


@dataclass(frozen=True)
class PlanRequest:
    """A complete model-proposed invocation, not a static tool sequence."""

    working_set_revision: int
    question_id: str
    capability_id: str
    arguments: dict[str, Any]
    why: dict[str, str]
    expected_evidence_gain: dict[str, str]
    gap_kind: str
    estimated_usage: dict[str, Any]
    coverage_intent: dict[str, Any]
    idempotency_key: str
    hypothesis_id: str | None = None
    parent_invocation_id: str | None = None
    invocation_id: str | None = None
    estimated_budget_left: dict[str, Any] | None = None
    money: dict[str, Any] | None = None
    permission: Permission | None = None
    spend_policy: dict[str, Any] | None = None
    essential: bool = False
    plan_revision: int = 1
    occurred_at: str | None = None


@dataclass(frozen=True)
class ExecutionOutcome:
    """Provider facts used to build observed/finished/late events.

    Totals are recomputed from entries and are never accepted from the provider.
    Missing terminal entries become one explicit all-unknown tool entry.
    """

    observations: tuple[dict[str, Any], ...] = ()
    coverage_delta: tuple[dict[str, Any], ...] = ()
    cost_entries: tuple[dict[str, Any], ...] = ()
    budget_left: dict[str, Any] | None = None
    money: dict[str, Any] | None = None
    result: dict[str, Any] | None = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "observations", observation_envelopes(self.observations))


def observation_envelope(value: Any) -> dict[str, Any]:
    """Project a T014 Observation/MeasurementEvidence into the 041 envelope.

    Existing envelope dictionaries remain valid.  Typed model instances retain their
    observation kind, provenance, payload and optional bound Measurement rather than
    degrading into an untyped text-only result.
    """
    if isinstance(value, Mapping) and "evidence" in value:
        return copy.deepcopy(dict(value))
    measurement = getattr(value, "measurement", None)
    observation = getattr(value, "observation", value)
    if isinstance(observation, Mapping) and "evidence" in observation:
        return copy.deepcopy(dict(observation))
    if not hasattr(observation, "observation_id"):
        raise ToolExecutionError("invalid_typed_observation")
    raw = observation.model_dump(mode="json")
    payload = raw.get("payload") or {}
    fields = copy.deepcopy(payload.get("fields") or {})
    for key in ("summary", "quotes", "acquisition"):
        if payload.get(key) is not None:
            fields[key] = copy.deepcopy(payload[key])
    fields.update({
        "observation_id": raw["observation_id"],
        "window": copy.deepcopy(raw["window"]),
        "timestamps": copy.deepcopy(raw["timestamps"]),
        "roi": copy.deepcopy(raw["roi"]),
        "method": copy.deepcopy(raw["method"]),
        # T171：证据图要能从信封还原出 typed Observation，而 Observation 的
        # 工具调用出处是必填字段——信封必须带上它，否则只能降级成"无出处观测"。
        "tool_invocation_id": raw.get("tool_invocation_id"),
    })
    if measurement is not None:
        measurement_raw = measurement.model_dump(mode="json")
        fields["output_kind"] = "measurement"
        fields["measurement"] = copy.deepcopy(measurement_raw)
        fields["measurement_id"] = measurement_raw["measurement_id"]
        fields["targets"] = copy.deepcopy(measurement_raw["targets"])
    validity = raw.get("validity") or {}
    if isinstance(validity, Mapping):
        validity = validity.get("state") or "unknown"
    content_hash = str(raw["content_hash"])
    if not re.fullmatch(r"sha256:[a-f0-9]{64}", content_hash):
        content_hash = (
            f"sha256:{content_hash}" if re.fullmatch(r"[a-f0-9]{64}", content_hash)
            else run_events.canonical_hash(raw["content_hash"])
        )
    artifacts = []
    seen_artifacts: set[tuple[str, str, str]] = set()
    for artifact in raw.get("raw_artifact_refs") or []:
        reference = {"kind": "artifact", "id": artifact["artifact_id"]}
        artifact_hash = artifact.get("sha256")
        if isinstance(artifact_hash, str) and re.fullmatch(r"[a-f0-9]{64}", artifact_hash):
            reference["content_hash"] = f"sha256:{artifact_hash}"
        # 052 D1：contact_sheet 把同一拼图工件对齐到多个时间点（idx // panels_per_sheet
        # 展开），041 EvidenceRefs 要求 uniqueItems——写入前按 (kind, id, hash) 保序去重；
        # 时间点→工件映射由 timestamps + panels_per_sheet 重建，不依赖重复引用。
        dedupe_key = (
            str(reference["kind"]), str(reference["id"]), str(reference.get("content_hash", ""))
        )
        if dedupe_key in seen_artifacts:
            continue
        seen_artifacts.add(dedupe_key)
        artifacts.append(reference)
    return {
        "evidence": {
            "kind": "observation",
            "id": raw["observation_id"],
            "content_hash": content_hash,
        },
        "observation_type": raw["observation_type"],
        "source_id": raw["source_id"],
        "content_hash": content_hash,
        "validity": validity,
        "semantic_status": raw["semantic_status"],
        "typed_payload": fields,
        "artifact_refs": artifacts,
    }


def observation_envelopes(values: Iterable[Any]) -> tuple[dict[str, Any], ...]:
    return tuple(observation_envelope(value) for value in values)


class ToolExecutionError(RuntimeError):
    """A safe provider failure with any actual costs/partial facts already known."""

    def __init__(self, code: str, *, outcome: ExecutionOutcome | None = None):
        self.code = code
        self.outcome = outcome or ExecutionOutcome()
        super().__init__(code)


@dataclass(frozen=True)
class ExecutionLease:
    key: str
    owner: str
    fencing_token: int


class ExecutionLeaseStore(Protocol):
    def acquire(self, *, key: str, owner: str) -> ExecutionLease | None: ...

    def valid(self, lease: ExecutionLease) -> bool: ...

    def release(self, lease: ExecutionLease) -> None: ...


class InMemoryExecutionLeaseStore:
    """Small process-local lease implementation; 041 still fences other processes."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._leases: dict[str, ExecutionLease] = {}
        self._counter = 0

    def acquire(self, *, key: str, owner: str) -> ExecutionLease | None:
        with self._lock:
            if key in self._leases:
                return None
            self._counter += 1
            lease = ExecutionLease(key=key, owner=owner, fencing_token=self._counter)
            self._leases[key] = lease
            return lease

    def valid(self, lease: ExecutionLease) -> bool:
        with self._lock:
            return self._leases.get(lease.key) == lease

    def release(self, lease: ExecutionLease) -> None:
        with self._lock:
            if self._leases.get(lease.key) == lease:
                self._leases.pop(lease.key, None)


@dataclass
class _ProjectionContext:
    request: PlanRequest
    spend_policy: dict[str, Any] | None
    approval: dict[str, Any] | None = None


@lru_cache(maxsize=1)
def _tool_validator() -> Draft202012Validator:
    schema = json.loads(_SCHEMA_PATH.read_text(encoding="utf-8"))
    return Draft202012Validator(schema, format_checker=FormatChecker())


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def _usage(value: Any, *, allow_none: bool = True) -> dict[str, Any]:
    if not isinstance(value, Mapping) or set(value) - set(DIMENSIONS) - {"unknown_dimensions"}:
        raise InvocationError("invalid_usage")
    supplied_unknown = value.get("unknown_dimensions")
    if supplied_unknown is not None and (
        not isinstance(supplied_unknown, (list, tuple))
        or any(item not in DIMENSIONS for item in supplied_unknown)
        or len(set(supplied_unknown)) != len(supplied_unknown)
    ):
        raise InvocationError("invalid_usage")
    unknown = set(supplied_unknown or [])
    result: dict[str, Any] = {}
    for dimension in DIMENSIONS:
        if dimension not in value:
            if not allow_none:
                raise InvocationError("invalid_usage")
            number = None
        else:
            number = value[dimension]
        if number is not None:
            if isinstance(number, bool) or not isinstance(number, (int, float)) \
                    or not math.isfinite(float(number)) or number < 0:
                raise InvocationError("invalid_usage")
        elif supplied_unknown is None:
            unknown.add(dimension)
        if (dimension in unknown) != (number is None):
            raise InvocationError("usage_unknown_mismatch")
        result[dimension] = number
    result["unknown_dimensions"] = [item for item in DIMENSIONS if item in unknown]
    return result


#: 模型自然说法 → 规范预算维度。
_ESTIMATE_ALIASES: dict[str, str] = {
    "calls": "model_calls",
    "call": "model_calls",
    "calls_left": "model_calls",
    "model_call": "model_calls",
    "tokens": "input_tokens",
    "token": "input_tokens",
    "input_token": "input_tokens",
    "output_token": "output_tokens",
    "seconds": "wall_s",
    "sec": "wall_s",
    "cpu": "cpu_s",
    "frames": "decoded_frames",
    "bytes": "storage_bytes",
}


def normalize_model_estimate(value: Any) -> dict[str, Any]:
    """把模型给出的**估算**归一成规范的按维度账本形状。

    真实模型会用自然说法报预算（"还剩 24 次"、"calls": 1），而规范账本要求
    逐维度的数字。**模型的估算不是事实**：只保留能识别到维度的数字，其余一律
    记为未知（null），绝不把猜测当成真实用量；真正的账本权威仍是 BudgetLedger。

    这不是理论风险：真实网关实测，模型返回 ``estimated_budget_left: 24``（整数）
    与 ``estimated_usage: {"calls": 1}``（非维度键），严格 schema 会拒绝
    **每一次**工具调用——Agent 一个画面都看不到，答案只剩"未看/未细看区间"。
    """
    if value is None or isinstance(value, bool):
        return {}
    if isinstance(value, (int, float)):
        value = {"model_calls": value}
    if not isinstance(value, Mapping):
        return {}
    result: dict[str, Any] = {}
    for key, number in value.items():
        name = _ESTIMATE_ALIASES.get(str(key), str(key))
        if name not in DIMENSIONS:
            continue
        if isinstance(number, bool) or not isinstance(number, (int, float)):
            continue
        if number < 0 or not math.isfinite(float(number)):
            continue
        result[name] = number
    return result


def _money(value: Any) -> dict[str, Any]:
    if value is None:
        return {"amount": None, "currency": None}
    if not isinstance(value, Mapping) or set(value) != {"amount", "currency"}:
        raise InvocationError("invalid_money")
    amount = value["amount"]
    currency = value["currency"]
    if amount is not None and (
        isinstance(amount, bool) or not isinstance(amount, (int, float))
        or not math.isfinite(float(amount)) or amount < 0
    ):
        raise InvocationError("invalid_money")
    if currency is not None and (not isinstance(currency, str) or not re.fullmatch(r"[A-Z]{3}", currency)):
        raise InvocationError("invalid_money")
    return {"amount": amount, "currency": currency}


def _reason(code: str, zh: str, en: str, evidence_refs: Iterable[dict[str, Any]] = ()) -> dict[str, Any]:
    return {
        "code": code,
        "text": {"zh": zh, "en": en},
        "evidence_refs": list(evidence_refs),
    }


_PRECOMPUTED_UNSET = object()


class ToolInvocationWrapper:
    """Validate, approve and execute catalog tools through the sole 041 writer."""

    def __init__(
        self,
        db: Database,
        *,
        tenant_id: str,
        user_id: str,
        trace_id: str,
        run_id: str,
        turn_id: str,
        investigation_id: str,
        tools: Iterable[ToolDescriptor],
        config_hash: str,
        ledger: BudgetLedger | None = None,
        lease_store: ExecutionLeaseStore | None = None,
        revision_provider: Callable[[], int] | None = None,
        clock: Callable[[], str] | None = None,
        measurement_store: Any = None,
    ) -> None:
        self.db = db
        self.tenant_id = tenant_id
        self.user_id = user_id
        self.trace_id = trace_id
        self.run_id = run_id
        self.turn_id = turn_id
        self.investigation_id = investigation_id
        tool_items = tuple(tools)
        self.tools = {tool.capability_id: tool for tool in tool_items}
        if len(self.tools) != len(tool_items):
            raise ValueError("duplicate capability_id")
        if not config_hash:
            raise ValueError("config_hash is required")
        self.config_hash = config_hash
        self.ledger = ledger
        self.leases = lease_store or InMemoryExecutionLeaseStore()
        self.revision_provider = revision_provider
        self.clock = clock or _utc_now
        # 051 T022/L1.1: optional full measurement payload store (Constitution I).
        # None keeps the writer fail-closed for oversized payloads — summaries are
        # only ever emitted after the full payload is durably persisted.
        self.measurement_store = measurement_store
        self._contexts: dict[str, _ProjectionContext] = {}
        self._cancel_requests: set[str] = set()
        self._lease_owner = uuid.uuid4().hex
        self.ensure_trace()

    def ensure_trace(self) -> dict[str, Any]:
        """Reuse 041's empty-head bootstrap; never allocate an event or seq here."""
        return run_events.bootstrap_trace(
            self.db,
            tenant_id=self.tenant_id,
            user_id=self.user_id,
            trace_id=self.trace_id,
            run_id=self.run_id,
        )

    def _events(self) -> list[dict[str, Any]]:
        events: list[dict[str, Any]] = []
        after_seq = 0
        while True:
            page = run_events.read_trace(
                self.db, self.tenant_id, self.user_id, self.trace_id,
                after_seq=after_seq, limit=1000,
            )
            if not page:
                return events
            events.extend(page)
            after_seq = int(page[-1]["seq"])
            if len(page) < 1000:
                return events

    def _view(self, invocation_id: str) -> dict[str, Any]:
        try:
            return run_events.project_trace(self._events())["invocations"][invocation_id]
        except KeyError:
            raise InvocationError("invocation_not_found") from None

    def _planned(self, invocation_id: str) -> dict[str, Any]:
        planned = self._view(invocation_id).get("planned")
        if planned is None:
            raise InvocationError("invocation_not_found")
        return planned

    def _base_event(
        self,
        event_type: str,
        *,
        invocation_id: str | None,
        parent_invocation_id: str | None,
        working_set_revision: int,
        idempotency_key: str,
        occurred_at: str,
        caused_by_event_id: str | None,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        return {
            "schema_version": run_events.TRACE_CONTRACT_VERSION,
            "trace_id": self.trace_id,
            "event_type": event_type,
            "tenant_id": self.tenant_id,
            "user_id": self.user_id,
            "run_id": self.run_id,
            "turn_id": self.turn_id,
            "invocation_id": invocation_id,
            "parent_invocation_id": parent_invocation_id,
            "working_set_revision": working_set_revision,
            "idempotency_key": idempotency_key,
            "occurred_at": occurred_at,
            "caused_by_event_id": caused_by_event_id,
            "producer": copy.deepcopy(_PRODUCER),
            "origin": copy.deepcopy(_ORIGIN),
            "payload": payload,
        }

    def _append(self, event: dict[str, Any]) -> dict[str, Any]:
        return run_events.append_trace_event(
            self.db, tenant_id=self.tenant_id, user_id=self.user_id, event=event,
        )

    def _tool(self, capability_id: str) -> ToolDescriptor:
        try:
            return self.tools[capability_id]
        except KeyError:
            raise InvocationError("capability_not_found") from None

    @staticmethod
    def _validate_arguments(tool: ToolDescriptor, arguments: dict[str, Any]) -> None:
        validator = Draft202012Validator(dict(tool.input_schema), format_checker=FormatChecker())
        errors = sorted(validator.iter_errors(arguments), key=lambda error: list(error.absolute_path))
        if errors:
            # 058 P0：透传精确字段路径+规则，模型才能自我修正（旧代码丢弃细节→盲重试×35）。
            first = errors[0]
            path = ".".join(str(p) for p in first.absolute_path) or "(root)"
            detail = f"field={path}; rule={first.validator}; {first.message}"[:240]
            raise InvocationError("invalid_arguments", detail=detail)

    def _derive_budget_left(self, estimated_usage: dict[str, Any]) -> dict[str, Any]:
        if self.ledger is None:
            raise InvocationError("estimated_budget_left_required")
        limits = self.ledger.snapshot()["limits"]
        unknown: list[str] = []
        result: dict[str, Any] = {}
        for dimension in DIMENSIONS:
            remaining = limits[dimension]["remaining"]
            estimated = estimated_usage[dimension]
            if remaining is None or estimated is None:
                result[dimension] = None
                unknown.append(dimension)
            else:
                result[dimension] = remaining - estimated
        result["unknown_dimensions"] = unknown
        return result

    @staticmethod
    def _normalize_spend_policy(value: Any, money: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(value, Mapping):
            raise InvocationError("invalid_spend_policy")
        allowed = {
            "policy_ref", "threshold_amount", "estimated_amount", "threshold_exceeded",
            "currency", "balance_state", "approval_ref", "approval_kind",
        }
        if set(value) - allowed:
            raise InvocationError("invalid_spend_policy")
        required = allowed - {"threshold_exceeded"}
        if not required <= set(value) or not isinstance(value.get("policy_ref"), str) \
                or not value["policy_ref"]:
            raise InvocationError("invalid_spend_policy")
        policy = {key: copy.deepcopy(value[key]) for key in required}
        for field_name in ("threshold_amount", "estimated_amount"):
            number = policy[field_name]
            if number is not None and (
                isinstance(number, bool) or not isinstance(number, (int, float))
                or not math.isfinite(float(number)) or number < 0
            ):
                raise InvocationError("invalid_spend_policy")
        currency = policy["currency"]
        if currency is not None and (not isinstance(currency, str) or not re.fullmatch(r"[A-Z]{3}", currency)):
            raise InvocationError("invalid_spend_policy")
        if policy["balance_state"] not in {"known", "unknown"}:
            raise InvocationError("invalid_spend_policy")
        if policy["approval_kind"] not in {*APPROVAL_KINDS, None}:
            raise InvocationError("invalid_spend_policy")
        if policy["approval_ref"] is not None and (
            not isinstance(policy["approval_ref"], str) or len(policy["approval_ref"]) < 8
        ):
            raise InvocationError("invalid_spend_policy")
        if policy["estimated_amount"] != money["amount"] or policy["currency"] != money["currency"]:
            raise InvocationError("spend_policy_mismatch")
        threshold = policy["threshold_amount"]
        estimated = policy["estimated_amount"]
        # False for unknown means only "not known to exceed"; unknown still forces
        # confirmation below and is never converted to a numeric zero.
        policy["threshold_exceeded"] = bool(
            threshold is not None and estimated is not None and estimated >= threshold,
        )
        return policy

    def _approval(self, value: Any) -> dict[str, Any]:
        if not isinstance(value, Mapping):
            raise InvocationError("approval_required")
        required = {"ref", "kind", "config_hash", "approved_by", "approved_at"}
        if set(value) != required:
            raise InvocationError("approval_required")
        approval = dict(value)
        if approval["kind"] not in APPROVAL_KINDS \
                or not isinstance(approval["ref"], str) or len(approval["ref"]) < 8 \
                or not isinstance(approval["approved_by"], str) or not approval["approved_by"] \
                or not isinstance(approval["approved_at"], str) or not approval["approved_at"]:
            raise InvocationError("approval_required")
        if approval["config_hash"] != self.config_hash:
            raise InvocationError("approval_config_mismatch")
        return approval

    def _authorize_spend(
        self,
        request: PlanRequest,
        policy: dict[str, Any],
        approval: Mapping[str, Any] | None,
    ) -> Any:
        if self.ledger is None:
            raise InvocationError("budget_ledger_required")
        base_policy = {key: copy.deepcopy(value) for key, value in policy.items() if key != "threshold_exceeded"}
        try:
            return self.ledger.authorize_spend(
                base_policy,
                config_hash=self.config_hash,
                approval=approval,
                essential=request.essential,
                estimated_usage=_usage(request.estimated_usage),
            )
        except BudgetError as exc:
            raise InvocationError(exc.code) from None

    def _prepare_plan(
        self,
        request: PlanRequest,
    ) -> tuple[ToolDescriptor, dict[str, Any] | None, dict[str, Any], str, PlanRequest]:
        if not isinstance(request, PlanRequest) \
                or isinstance(request.working_set_revision, bool) or request.working_set_revision < 1 \
                or isinstance(request.plan_revision, bool) or request.plan_revision < 1:
            raise InvocationError("invalid_plan")
        if request.gap_kind not in _GAP_KINDS:
            raise InvocationError("invalid_expected_gain")
        tool = self._tool(request.capability_id)
        permission = request.permission or tool.permission
        if permission != tool.permission:
            raise InvocationError("permission_mismatch")
        self._validate_arguments(tool, request.arguments)
        if request.coverage_intent.get("question_id") != request.question_id:
            raise InvocationError("coverage_question_mismatch")

        estimated_usage = _usage(request.estimated_usage)
        request = replace(request, estimated_usage=estimated_usage)
        budget_left = (
            _usage(request.estimated_budget_left)
            if request.estimated_budget_left is not None
            else self._derive_budget_left(estimated_usage)
        )
        money = _money(request.money)
        policy: dict[str, Any] | None = None
        decision = None
        if permission == "spend":
            policy = self._normalize_spend_policy(request.spend_policy, money)
            decision = self._authorize_spend(request, policy, None)
            if not decision.allowed and not decision.requires_confirmation:
                raise InvocationError(decision.reason_code)
        elif request.spend_policy is not None:
            raise InvocationError("invalid_spend_policy")

        requires_confirmation = permission == "write"
        reason_code = "write_confirmation_required" if requires_confirmation else None
        if permission == "spend":
            if policy["threshold_exceeded"] or decision.requires_confirmation:
                requires_confirmation = True
                reason_code = (
                    "spend_threshold_exceeded"
                    if policy["threshold_exceeded"] and not decision.unknown_fields
                    else decision.reason_code or "spend_confirmation_required"
                )
        confirmation = {
            "required": requires_confirmation,
            "status": "pending" if requires_confirmation else "not_required",
            "confirmed_by": None,
            "confirmed_at": None,
            "reason_code": reason_code,
        }
        plan_status = "proposed" if requires_confirmation else "approved"
        # Preserve normalized values in the context without mutating caller input.
        normalized_request = replace(
            request,
            estimated_budget_left=budget_left,
            money=money,
            permission=permission,
            spend_policy=policy,
        )
        return tool, policy, confirmation, plan_status, normalized_request

    def _planned_fingerprint(self, event: Mapping[str, Any]) -> str:
        stable = copy.deepcopy(dict(event))
        stable.pop("invocation_id", None)
        stable.pop("occurred_at", None)
        stable.pop("idempotency_key", None)
        for server_owned in ("event_id", "seq", "recorded_at", "request_hash"):
            stable.pop(server_owned, None)
        return run_events.canonical_hash(stable)

    def _append_planned(
        self,
        request: PlanRequest,
        tool: ToolDescriptor,
        policy: dict[str, Any] | None,
        confirmation: dict[str, Any],
        plan_status: str,
        *,
        approval: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        invocation_id = request.invocation_id or f"call_{uuid.uuid4().hex}"
        occurred_at = request.occurred_at or self.clock()
        request = replace(request, invocation_id=invocation_id, occurred_at=occurred_at)
        arguments = copy.deepcopy(request.arguments)
        payload = {
            "capability": tool.method_ref,
            "requested_args": arguments,
            "requested_args_hash": run_events.canonical_hash(arguments),
            "why": copy.deepcopy(request.why),
            "expected_evidence_gain": copy.deepcopy(request.expected_evidence_gain),
            "planned_cost": {
                "estimated_usage": _usage(request.estimated_usage),
                "estimated_budget_left": _usage(request.estimated_budget_left),
                "money": _money(request.money),
            },
            "coverage_intent": [copy.deepcopy(request.coverage_intent)],
            "permission": request.permission,
            "confirmation": copy.deepcopy(confirmation),
            "plan_status": plan_status,
            "plan_revision": request.plan_revision,
        }
        command = self._base_event(
            "planned",
            invocation_id=invocation_id,
            parent_invocation_id=request.parent_invocation_id,
            working_set_revision=request.working_set_revision,
            idempotency_key=request.idempotency_key,
            occurred_at=occurred_at,
            caused_by_event_id=None,
            payload=payload,
        )
        fingerprint = self._planned_fingerprint(command)
        for existing in self._events():
            if existing["idempotency_key"] != request.idempotency_key:
                continue
            if existing["event_type"] != "planned" or self._planned_fingerprint(existing) != fingerprint:
                raise run_events.TraceEventError("idempotency_conflict")
            self._contexts[existing["invocation_id"]] = _ProjectionContext(
                replace(
                    request,
                    invocation_id=existing["invocation_id"],
                    occurred_at=existing["occurred_at"],
                ),
                policy,
                approval,
            )
            return existing
        appended = self._append(command)
        self._contexts[invocation_id] = _ProjectionContext(request, policy, approval)
        return appended

    def plan(self, request: PlanRequest | Mapping[str, Any]) -> dict[str, Any]:
        return self.plan_many([request])[0]

    def plan_react(self, request: PlanRequest | Mapping[str, Any]) -> dict[str, Any]:
        """Validate one model-owned ReAct action against earlier ReAct actions.

        ``plan``/``plan_many`` retain their existing batch contract.  This entry is
        used only by the current Session ReAct adapter, where sequential calls must
        not smuggle in one shared static rationale across different capabilities.
        The model still owns the tool, complete arguments, expected gain and cost;
        this method performs no selection, reordering, fallback or execution.
        """

        normalized = request if isinstance(request, PlanRequest) else PlanRequest(**dict(request))
        reason_hash = run_events.canonical_hash(normalized.why)
        for event in self._events():
            if event["event_type"] != "planned":
                continue
            payload = event["payload"]
            other_reason = run_events.canonical_hash(payload["why"])
            other_capability = payload["capability"]["capability_id"]
            if other_reason == reason_hash and other_capability != normalized.capability_id:
                raise InvocationError("shared_reason_not_executable")
        return self.plan(normalized)

    def plan_many(self, requests: Iterable[PlanRequest | Mapping[str, Any]]) -> list[dict[str, Any]]:
        normalized = [
            request if isinstance(request, PlanRequest) else PlanRequest(**dict(request))
            for request in requests
        ]
        if not normalized:
            raise InvocationError("empty_plan")
        keys = [request.idempotency_key for request in normalized]
        if len(set(keys)) != len(keys):
            raise InvocationError("idempotency_conflict")
        reasons = [run_events.canonical_hash(request.why) for request in normalized]
        if len(normalized) > 1 and len(set(reasons)) != len(reasons):
            raise InvocationError("shared_reason_not_executable")

        prepared = [self._prepare_plan(request) for request in normalized]
        planned_ids: list[str] = []
        for _request, (tool, policy, confirmation, plan_status, normalized_request) in zip(
            normalized, prepared, strict=True,
        ):
            appended = self._append_planned(normalized_request, tool, policy, confirmation, plan_status)
            planned_ids.append(appended["invocation_id"])
        return [self.get(invocation_id) for invocation_id in planned_ids]

    def _context(
        self,
        invocation_id: str,
        *,
        gap_kind: str | None = None,
        hypothesis_id: str | None = None,
        spend_policy: Mapping[str, Any] | None = None,
    ) -> _ProjectionContext:
        planned = self._planned(invocation_id)
        cached = self._contexts.get(invocation_id)
        if cached is not None:
            if gap_kind is not None and gap_kind != cached.request.gap_kind:
                raise InvocationError("projection_context_mismatch")
            if spend_policy is not None and cached.spend_policy is not None:
                supplied = self._normalize_spend_policy(spend_policy, _money(cached.request.money))
                if supplied != cached.spend_policy:
                    raise InvocationError("spend_policy_mismatch")
            return cached

        payload = planned["payload"]
        if gap_kind is None:
            raise InvocationError("projection_context_required")
        coverage = payload["coverage_intent"]
        if len(coverage) != 1:
            raise InvocationError("projection_context_required")
        money = _money(payload["planned_cost"]["money"])
        policy = (
            self._normalize_spend_policy(spend_policy, money)
            if payload["permission"] == "spend" else None
        )
        request = PlanRequest(
            working_set_revision=planned["working_set_revision"],
            question_id=coverage[0]["question_id"],
            hypothesis_id=hypothesis_id,
            capability_id=payload["capability"]["capability_id"],
            arguments=copy.deepcopy(payload["requested_args"]),
            why=copy.deepcopy(payload["why"]),
            expected_evidence_gain=copy.deepcopy(payload["expected_evidence_gain"]),
            gap_kind=gap_kind,
            estimated_usage=copy.deepcopy(payload["planned_cost"]["estimated_usage"]),
            estimated_budget_left=copy.deepcopy(payload["planned_cost"]["estimated_budget_left"]),
            money=money,
            permission=payload["permission"],
            spend_policy=policy,
            parent_invocation_id=planned["parent_invocation_id"],
            invocation_id=invocation_id,
            coverage_intent=copy.deepcopy(coverage[0]),
            idempotency_key=planned["idempotency_key"],
            plan_revision=payload["plan_revision"],
            occurred_at=planned["occurred_at"],
        )
        approval = self._approval_from_revision(invocation_id)
        context = _ProjectionContext(request, policy, approval)
        self._contexts[invocation_id] = context
        return context

    def _approval_from_revision(self, invocation_id: str) -> dict[str, Any] | None:
        for event in self._events():
            if event["event_type"] != "revised":
                continue
            changes = event["payload"].get("changes") or {}
            if changes.get("approved_invocation_id") == invocation_id:
                approval = changes.get("approval")
                if isinstance(approval, dict):
                    return copy.deepcopy(approval)
        return None

    def get(
        self,
        invocation_id: str,
        *,
        gap_kind: str | None = None,
        hypothesis_id: str | None = None,
        spend_policy: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        context = self._context(
            invocation_id,
            gap_kind=gap_kind,
            hypothesis_id=hypothesis_id,
            spend_policy=spend_policy,
        )
        events = self._events()
        projection_events = events
        projection_policy = context.spend_policy
        unknown_numeric = bool(
            projection_policy
            and any(projection_policy[field] is None for field in ("threshold_amount", "estimated_amount", "currency"))
        )
        if unknown_numeric:
            # 041's projector currently requires numeric threshold/amount even for
            # pending/approved unknown spend. Use a detached shadow solely to reuse
            # its projection logic, then restore every nullable fact. No shadow zero
            # is persisted or returned, and unknown remains confirmation-gated.
            projection_events = copy.deepcopy(events)
            shadow = copy.deepcopy(projection_policy)
            for field_name in ("threshold_amount", "estimated_amount"):
                if shadow[field_name] is None:
                    shadow[field_name] = 0
            if shadow["currency"] is None:
                shadow["currency"] = "USD"
            for event in projection_events:
                if event["event_type"] == "planned" and event["invocation_id"] == invocation_id:
                    event["payload"]["planned_cost"]["money"] = {
                        "amount": shadow["estimated_amount"],
                        "currency": shadow["currency"],
                    }
            projection_policy = shadow
        projected = run_events.tool_invocation_projection(
            projection_events,
            invocation_id=invocation_id,
            investigation_id=self.investigation_id,
            question_id=context.request.question_id,
            gap_kind=context.request.gap_kind,
            hypothesis_id=context.request.hypothesis_id,
            spend_policy=projection_policy,
        )
        if unknown_numeric:
            projected["spend_policy"] = copy.deepcopy(context.spend_policy)
        errors = list(_tool_validator().iter_errors(projected))
        if errors:
            raise InvocationError("invocation_projection_invalid")
        return projected

    def _append_revision(
        self,
        invocation_id: str,
        *,
        new_working_set_revision: int,
        reason: dict[str, Any],
        changes: dict[str, Any],
        idempotency_suffix: str,
    ) -> dict[str, Any]:
        planned = self._planned(invocation_id)
        related = [
            event for event in self._events()
            if event.get("invocation_id") == invocation_id
        ]
        caused_by = related[-1]["event_id"]
        now = self.clock()
        payload = {
            "subject": {"kind": "plan", "id": invocation_id},
            "from_revision": planned["payload"]["plan_revision"],
            "to_revision": planned["payload"]["plan_revision"] + 1,
            "supersedes_event_ids": [planned["event_id"]],
            "reason": copy.deepcopy(reason),
            "evidence_refs": copy.deepcopy(reason.get("evidence_refs") or []),
            "changes": copy.deepcopy(changes),
            "as_of": now,
            "state_effect": "new_revision_only",
        }
        event = self._base_event(
            "revised",
            invocation_id=None,
            parent_invocation_id=None,
            working_set_revision=new_working_set_revision,
            idempotency_key=planned["idempotency_key"] + idempotency_suffix,
            occurred_at=now,
            caused_by_event_id=caused_by,
            payload=payload,
        )
        return self._append(event)

    def supersede(
        self,
        invocation_id: str,
        *,
        new_working_set_revision: int,
        reason: dict[str, Any],
        changes: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Append only a plan revision; this never approves a pending invocation."""
        planned = self._planned(invocation_id)
        if new_working_set_revision <= planned["working_set_revision"]:
            raise InvocationError("revision_conflict")
        return self._append_revision(
            invocation_id,
            new_working_set_revision=new_working_set_revision,
            reason=reason,
            changes=changes or {},
            idempotency_suffix=f".revised.{new_working_set_revision}",
        )

    def _approved_replay(self, invocation_id: str, approval_ref: str) -> dict[str, Any] | None:
        for event in self._events():
            if event["event_type"] != "revised":
                continue
            payload = event["payload"]
            changes = payload.get("changes") or {}
            approval = changes.get("approval") or {}
            if invocation_id not in payload.get("supersedes_event_ids", []) \
                    and self._planned(invocation_id)["event_id"] not in payload.get("supersedes_event_ids", []):
                continue
            if approval.get("ref") != approval_ref:
                continue
            new_id = changes.get("approved_invocation_id")
            if isinstance(new_id, str) and any(
                item["event_type"] == "planned" and item["invocation_id"] == new_id
                for item in self._events()
            ):
                return self.get(new_id)
        return None

    def confirm(
        self,
        invocation_id: str,
        *,
        approval: Mapping[str, Any],
        expected_working_set_revision: int,
    ) -> dict[str, Any]:
        """User approval creates a new executable plan revision/invocation.

        The pending planned event is only superseded. A revised event by itself can
        never flip its confirmation or make it executable.
        """
        checked_approval = self._approval(approval)
        replay = self._approved_replay(invocation_id, checked_approval["ref"])
        if replay is not None:
            return replay
        planned = self._planned(invocation_id)
        view = self._view(invocation_id)
        if expected_working_set_revision != planned["working_set_revision"] \
                or (self.revision_provider and self.revision_provider() != expected_working_set_revision):
            raise InvocationError("revision_conflict")
        if view["plan_status"] != "proposed" or view["execution_status"] != "not_executed":
            raise InvocationError("plan_not_pending")
        confirmation = planned["payload"]["confirmation"]
        if not confirmation["required"] or confirmation["status"] != "pending":
            raise InvocationError("confirmation_not_required")

        context = self._context(invocation_id)
        request = context.request
        tool = self._tool(request.capability_id)
        new_policy = context.spend_policy
        if request.permission == "spend":
            new_policy = {
                **context.spend_policy,
                "approval_ref": checked_approval["ref"],
                "approval_kind": checked_approval["kind"],
            }
            decision = self._authorize_spend(request, new_policy, checked_approval)
            if not decision.allowed:
                raise InvocationError(decision.reason_code)

        new_revision = request.working_set_revision + 1
        new_plan_revision = request.plan_revision + 1
        digest = hashlib.sha256(
            f"{invocation_id}\0{new_plan_revision}\0{checked_approval['ref']}".encode(),
        ).hexdigest()[:24]
        new_invocation_id = f"call_{digest}"
        new_key = f"{request.idempotency_key}.approved.{new_plan_revision}"
        new_request = replace(
            request,
            working_set_revision=new_revision,
            invocation_id=new_invocation_id,
            idempotency_key=new_key,
            plan_revision=new_plan_revision,
            spend_policy=new_policy,
            occurred_at=self.clock(),
        )
        reason = _reason(
            "user_confirmation_approved",
            "用户已批准该具体工具调用，生成新的可执行计划修订。",
            "The user approved this specific tool invocation; a new executable plan revision was created.",
            [{"kind": "human_review", "id": f"human_{digest}"}],
        )
        self._append_revision(
            invocation_id,
            new_working_set_revision=new_revision,
            reason=reason,
            changes={
                "approved_invocation_id": new_invocation_id,
                "approval": copy.deepcopy(checked_approval),
            },
            idempotency_suffix=f".confirmation.{new_plan_revision}",
        )
        approved_confirmation = {
            "required": True,
            "status": "approved",
            "confirmed_by": checked_approval["approved_by"],
            "confirmed_at": checked_approval["approved_at"],
            "reason_code": None,
        }
        self._append_planned(
            new_request,
            tool,
            new_policy,
            approved_confirmation,
            "approved",
            approval=checked_approval,
        )
        return self.get(new_invocation_id)

    def _pre_execution_reject(
        self,
        invocation_id: str,
        *,
        reason: dict[str, Any],
        idempotency_suffix: str = ".rejected",
    ) -> dict[str, Any]:
        planned = self._planned(invocation_id)
        event = self._base_event(
            "rejected",
            invocation_id=invocation_id,
            parent_invocation_id=planned["parent_invocation_id"],
            working_set_revision=planned["working_set_revision"],
            idempotency_key=planned["idempotency_key"] + idempotency_suffix,
            occurred_at=self.clock(),
            caused_by_event_id=planned["event_id"],
            payload={
                "rejection_kind": "pre_execution",
                "reason": copy.deepcopy(reason),
                "state_effect": "not_executed",
                "late_result": None,
            },
        )
        return self._append(event)

    def reject(
        self,
        invocation_id: str,
        *,
        reason: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        view = self._view(invocation_id)
        if view["execution_status"] != "not_executed" or view["plan_status"] != "proposed":
            raise InvocationError("plan_not_pending")
        self._pre_execution_reject(
            invocation_id,
            reason=reason or _reason(
                "confirmation_rejected",
                "用户拒绝了该工具调用，未产生实际执行。",
                "The user rejected this tool invocation; no actual execution occurred.",
            ),
        )
        return self.get(invocation_id)

    @staticmethod
    def _outcome(value: ExecutionOutcome | Mapping[str, Any]) -> ExecutionOutcome:
        if isinstance(value, ExecutionOutcome):
            return value
        if not isinstance(value, Mapping):
            raise ToolExecutionError("invalid_tool_result")
        allowed = {"observations", "coverage_delta", "cost_entries", "budget_left", "money", "result"}
        if set(value) - allowed:
            raise ToolExecutionError("invalid_tool_result")
        return ExecutionOutcome(
            observations=observation_envelopes(value.get("observations", ())),
            coverage_delta=tuple(value.get("coverage_delta", ())),
            cost_entries=tuple(value.get("cost_entries", ())),
            budget_left=value.get("budget_left"),
            money=value.get("money"),
            result=value.get("result"),
        )

    def _unknown_entry(self, invocation_id: str, capability_id: str, attempt: int) -> dict[str, Any]:
        return {
            "entry_id": f"cost_{invocation_id}_{attempt}_unknown",
            "kind": "tool",
            "capability_id": capability_id,
            "model_profile_id": None,
            "prompt_version": None,
            "usage": _usage({}),
        }

    def _actual_cost(
        self,
        outcome: ExecutionOutcome,
        *,
        invocation_id: str,
        capability_id: str,
        attempt: int,
    ) -> dict[str, Any]:
        raw_entries = list(outcome.cost_entries) or [self._unknown_entry(invocation_id, capability_id, attempt)]
        entries: list[dict[str, Any]] = []
        seen: set[str] = set()
        for raw in raw_entries:
            if not isinstance(raw, Mapping):
                raise InvocationError("invalid_cost_entry")
            required = {"entry_id", "kind", "capability_id", "model_profile_id", "prompt_version", "usage"}
            if set(raw) != required or raw["kind"] not in COST_KINDS:
                raise InvocationError("invalid_cost_entry")
            entry = copy.deepcopy(dict(raw))
            if not isinstance(entry["entry_id"], str) or not re.fullmatch(
                r"cost_[A-Za-z0-9_-]+", entry["entry_id"],
            ) or entry["entry_id"] in seen:
                raise InvocationError("invalid_cost_entry")
            seen.add(entry["entry_id"])
            entry["usage"] = _usage(entry["usage"])
            entries.append(entry)

        unknown = {
            dimension
            for entry in entries
            for dimension in entry["usage"]["unknown_dimensions"]
        }
        totals: dict[str, Any] = {}
        for dimension in DIMENSIONS:
            if dimension in unknown:
                totals[dimension] = None
            else:
                values = [entry["usage"][dimension] for entry in entries]
                totals[dimension] = (
                    sum(values) if all(isinstance(value, int) and not isinstance(value, bool) for value in values)
                    else math.fsum(float(value) for value in values)
                )
        totals["unknown_dimensions"] = [dimension for dimension in DIMENSIONS if dimension in unknown]
        return {
            "entries": entries,
            "totals": totals,
            "budget_left": _usage(outcome.budget_left) if outcome.budget_left is not None else None,
            "money": _money(outcome.money),
        }

    def _append_observed(
        self,
        executed: dict[str, Any],
        outcome: ExecutionOutcome,
    ) -> dict[str, Any] | None:
        if not outcome.observations and not outcome.coverage_delta:
            return None
        if not outcome.observations:
            raise InvocationError("coverage_without_observation")
        observed_payload = measurement_summary.project_observed_payload(
            {
                "executed_event_id": executed["event_id"],
                "observations": copy.deepcopy(list(outcome.observations)),
                "coverage_delta": copy.deepcopy(list(outcome.coverage_delta)),
            },
            store=self.measurement_store,
        )
        event = self._base_event(
            "observed",
            invocation_id=executed["invocation_id"],
            parent_invocation_id=executed["parent_invocation_id"],
            working_set_revision=executed["working_set_revision"],
            idempotency_key=executed["idempotency_key"].replace(".executed.", ".observed."),
            occurred_at=self.clock(),
            caused_by_event_id=executed["event_id"],
            payload=observed_payload,
        )
        return self._append(event)

    def _append_finished(
        self,
        executed: dict[str, Any],
        outcome: ExecutionOutcome,
        *,
        status: Literal["succeeded", "failed", "cancelled"],
        reason: dict[str, Any] | None,
        observed: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        planned = self._planned(executed["invocation_id"])
        attempt = executed["payload"]["attempt"]
        actual_cost = self._actual_cost(
            outcome,
            invocation_id=executed["invocation_id"],
            capability_id=planned["payload"]["capability"]["capability_id"],
            attempt=attempt,
        )
        evidence_refs = [copy.deepcopy(item["evidence"]) for item in outcome.observations]
        coverage_refs = [
            {"kind": "coverage", "id": item["coverage_id"]}
            for item in outcome.coverage_delta
        ]
        finished_payload = measurement_summary.project_finished_payload(
            {
                "scope": "invocation",
                "attempt": attempt,
                "status": status,
                "started_at": executed["payload"]["started_at"],
                "ended_at": self.clock(),
                "actual_cost": actual_cost,
                "coverage_refs": coverage_refs,
                "evidence_refs": evidence_refs,
                "terminal_reason": copy.deepcopy(reason),
                "degradations": [],
                "result": copy.deepcopy(outcome.result),
            },
            store=self.measurement_store,
        )
        event = self._base_event(
            "finished",
            invocation_id=executed["invocation_id"],
            parent_invocation_id=executed["parent_invocation_id"],
            working_set_revision=executed["working_set_revision"],
            idempotency_key=executed["idempotency_key"].replace(".executed.", f".{status}."),
            occurred_at=self.clock(),
            caused_by_event_id=(observed or executed)["event_id"],
            payload=finished_payload,
        )
        return self._append(event)

    def _current_revision(self, invocation_id: str, supplied: int | None = None) -> int:
        revisions = [
            int(event["working_set_revision"])
            for event in self._events()
            if event.get("working_set_revision") is not None
        ]
        values = [self._planned(invocation_id)["working_set_revision"], *revisions]
        if self.revision_provider is not None:
            values.append(self.revision_provider())
        if supplied is not None:
            values.append(supplied)
        return max(values)

    def _late_reason(
        self,
        invocation_id: str,
        lease: ExecutionLease,
        supplied_revision: int | None,
    ) -> str | None:
        if invocation_id in self._cancel_requests:
            return "rejected_cancelled"
        if self._view(invocation_id)["plan_status"] in {"rejected", "superseded"}:
            return "rejected_superseded"
        if self._current_revision(invocation_id, supplied_revision) \
                != self._planned(invocation_id)["working_set_revision"]:
            return "rejected_revision"
        if not self.leases.valid(lease):
            return "rejected_superseded"
        return None

    def _append_late(
        self,
        executed: dict[str, Any],
        outcome: ExecutionOutcome,
        *,
        late_reason: str,
        supplied_revision: int | None,
    ) -> dict[str, Any]:
        invocation_id = executed["invocation_id"]
        planned = self._planned(invocation_id)
        reason_code = {
            "rejected_cancelled": "invocation_cancelled",
            "rejected_superseded": "plan_superseded",
            "rejected_revision": "stale_working_set_revision",
        }[late_reason]
        messages = {
            "rejected_cancelled": ("调用已取消，迟到结果仅审计不合并。", "The invocation was cancelled; the late result is audit-only."),
            "rejected_superseded": ("计划已被取代，迟到结果仅审计不合并。", "The plan was superseded; the late result is audit-only."),
            "rejected_revision": ("结果属于旧修订，仅审计不合并。", "The result belongs to an old revision and is audit-only."),
        }
        zh, en = messages[late_reason]
        current_revision = self._current_revision(invocation_id, supplied_revision)
        actual_cost = self._actual_cost(
            outcome,
            invocation_id=invocation_id,
            capability_id=planned["payload"]["capability"]["capability_id"],
            attempt=executed["payload"]["attempt"],
        )
        late_payload = measurement_summary.project_late_payload(
            {
                "rejection_kind": "late_result",
                "reason": _reason(reason_code, zh, en),
                "state_effect": "audit_only",
                "late_result": {
                    "attempt": executed["payload"]["attempt"],
                    "started_at": executed["payload"]["started_at"],
                    "ended_at": self.clock(),
                    "actual_args": copy.deepcopy(executed["payload"]["actual_args"]),
                    "actual_args_hash": executed["payload"]["actual_args_hash"],
                    "actual_cost": actual_cost,
                    "unmerged_coverage": copy.deepcopy(list(outcome.coverage_delta)),
                    "quarantined_evidence_refs": [
                        copy.deepcopy(item["evidence"]) for item in outcome.observations
                    ],
                    "late_reason": late_reason,
                    "current_working_set_revision": current_revision,
                    "merge_policy": "audit_only_no_working_set_merge",
                    "result": copy.deepcopy(outcome.result),
                },
            },
            store=self.measurement_store,
        )
        event = self._base_event(
            "rejected",
            invocation_id=invocation_id,
            parent_invocation_id=executed["parent_invocation_id"],
            working_set_revision=executed["working_set_revision"],
            idempotency_key=executed["idempotency_key"].replace(".executed.", ".late_rejected."),
            occurred_at=self.clock(),
            caused_by_event_id=executed["event_id"],
            payload=late_payload,
        )
        return self._append(event)

    def execute(
        self,
        invocation_id: str,
        *,
        current_working_set_revision: int | None = None,
        gap_kind: str | None = None,
        hypothesis_id: str | None = None,
        spend_policy: Mapping[str, Any] | None = None,
        precomputed_handler_result: Any = _PRECOMPUTED_UNSET,
    ) -> dict[str, Any]:
        context = self._context(
            invocation_id,
            gap_kind=gap_kind,
            hypothesis_id=hypothesis_id,
            spend_policy=spend_policy,
        )
        view = self._view(invocation_id)
        if view["execution_status"] in _TERMINAL_STATES | {"executing"}:
            return self.get(invocation_id)
        planned = self._planned(invocation_id)
        payload = planned["payload"]
        if view["plan_status"] != "approved" or payload["plan_status"] != "approved":
            if view["plan_status"] == "proposed" and payload["confirmation"]["status"] == "pending":
                raise InvocationError("confirmation_required")
            raise InvocationError("plan_not_executable")
        if payload["confirmation"]["required"] and payload["confirmation"]["status"] != "approved":
            raise InvocationError("confirmation_required")
        if self._current_revision(invocation_id, current_working_set_revision) \
                != planned["working_set_revision"]:
            raise InvocationError("revision_conflict")
        tool = self._tool(context.request.capability_id)
        if payload["capability"] != tool.method_ref:
            raise InvocationError("capability_version_mismatch")
        if context.request.permission == "spend":
            decision = self._authorize_spend(context.request, context.spend_policy, context.approval)
            if not decision.allowed:
                if decision.reason_code in {"approval_mismatch", "approval_config_mismatch"}:
                    raise InvocationError(decision.reason_code)
                if decision.requires_confirmation:
                    raise InvocationError("confirmation_required")
                raise InvocationError(decision.reason_code)

        lease = self.leases.acquire(key=f"{self.trace_id}:{invocation_id}:1", owner=self._lease_owner)
        if lease is None:
            raise InvocationError("execution_lease_unavailable")
        started_at = self.clock()
        executed_command = self._base_event(
            "executed",
            invocation_id=invocation_id,
            parent_invocation_id=planned["parent_invocation_id"],
            working_set_revision=planned["working_set_revision"],
            idempotency_key=f"{planned['idempotency_key']}.executed.1",
            occurred_at=started_at,
            caused_by_event_id=planned["event_id"],
            payload={
                "capability": tool.method_ref,
                "attempt": 1,
                "engine": tool.engine,
                "started_at": started_at,
                "actual_args": copy.deepcopy(payload["requested_args"]),
                "actual_args_hash": payload["requested_args_hash"],
                "status": "started",
            },
        )
        try:
            executed = self._append(executed_command)
            if not self.leases.valid(lease):
                outcome = ExecutionOutcome()
                self._append_finished(
                    executed,
                    outcome,
                    status="failed",
                    reason=_reason(
                        "execution_lease_lost",
                        "执行租约在 Provider 调用前失效。",
                        "The execution lease was lost before the provider call.",
                    ),
                )
                return self.get(invocation_id)

            outcome = ExecutionOutcome()
            failure: ToolExecutionError | None = None
            try:
                if precomputed_handler_result is not _PRECOMPUTED_UNSET:
                    if isinstance(precomputed_handler_result, BaseException):
                        raise precomputed_handler_result
                    raw_outcome = precomputed_handler_result
                else:
                    if tool.handler is None:
                        raise ToolExecutionError("provider_unavailable")
                    raw_outcome = tool.handler(copy.deepcopy(payload["requested_args"]))
                outcome = self._outcome(raw_outcome)
                if tool.output_schema is not None:
                    errors = list(Draft202012Validator(
                        dict(tool.output_schema), format_checker=FormatChecker(),
                    ).iter_errors(outcome.result))
                    if errors:
                        raise ToolExecutionError("invalid_tool_result", outcome=outcome)
            except ToolExecutionError as exc:
                failure = exc
                outcome = exc.outcome
            except Exception:
                failure = ToolExecutionError("tool_execution_failed")
                outcome = ExecutionOutcome()

            late_reason = self._late_reason(invocation_id, lease, current_working_set_revision)
            if late_reason is not None:
                self._append_late(
                    executed,
                    outcome,
                    late_reason=late_reason,
                    supplied_revision=current_working_set_revision,
                )
                return self.get(invocation_id)

            observed = self._append_observed(executed, outcome)
            if failure is not None:
                self._append_finished(
                    executed,
                    outcome,
                    status="failed",
                    reason=_reason(
                        failure.code,
                        "工具实际执行失败；已保留已知成本与部分事实。",
                        "Actual tool execution failed; known costs and partial facts were preserved.",
                    ),
                    observed=observed,
                )
            else:
                self._append_finished(executed, outcome, status="succeeded", reason=None, observed=observed)
            return self.get(invocation_id)
        finally:
            self.leases.release(lease)

    def cancel(
        self,
        invocation_id: str,
        *,
        current_working_set_revision: int,
        cost_entries: Iterable[dict[str, Any]] = (),
    ) -> dict[str, Any]:
        """Cancel without ever converting a later provider result into valid state."""
        view = self._view(invocation_id)
        if view["execution_status"] in _TERMINAL_STATES:
            return self.get(invocation_id)
        self._cancel_requests.add(invocation_id)
        if view["execution_status"] == "not_executed":
            self._pre_execution_reject(
                invocation_id,
                reason=_reason(
                    "invocation_cancelled",
                    "调用在执行前被取消。",
                    "The invocation was cancelled before execution.",
                ),
                idempotency_suffix=".cancelled.pre_execution",
            )
            return self.get(invocation_id)

        executed = view.get("executed")
        if executed is None:
            raise InvocationError("plan_not_executable")
        if self._current_revision(invocation_id, current_working_set_revision) \
                == executed["working_set_revision"] and view.get("finished") is None:
            outcome = ExecutionOutcome(cost_entries=tuple(cost_entries))
            self._append_finished(
                executed,
                outcome,
                status="cancelled",
                reason=_reason(
                    "invocation_cancelled",
                    "调用已取消；迟到结果不得合并。",
                    "The invocation was cancelled; late results must not be merged.",
                ),
            )
        return self.get(invocation_id)


__all__ = [
    "ExecutionLease",
    "ExecutionLeaseStore",
    "ExecutionOutcome",
    "InMemoryExecutionLeaseStore",
    "InvocationError",
    "PlanRequest",
    "ToolDescriptor",
    "ToolExecutionError",
    "ToolInvocationWrapper",
    "observation_envelope",
    "observation_envelopes",
]
