"""Deterministic offline attempt runner and replay ledger for 043 (T035).

The module deliberately knows nothing about a model SDK, media decoder, database,
or gold answer.  Callers inject synthetic attempts and an offline executor.  A
replay reads the recorded result instead of calling that executor again.

Two different ideas are kept separate:

* the *configuration fingerprint* is stable across attempt ids, timestamps and
  output locations;
* actual usage is measured per attempt.  Missing usage is ``None`` plus an
  explicit ``unknown_dimensions`` entry, never a convenient numeric zero.
"""

from __future__ import annotations

import hashlib
import json
import math
from copy import deepcopy
from dataclasses import asdict, dataclass, is_dataclass
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Protocol

from pydantic import BaseModel

RUN_FINGERPRINT_VERSION = "043-run-fingerprint@1"
ATTEMPT_RECORD_VERSION = "043-attempt-record@1"
COST_USAGE_DIMENSIONS = (
    "model_calls",
    "input_tokens",
    "output_tokens",
    "cpu_s",
    "wall_s",
    "decoded_frames",
    "storage_bytes",
)
COST_DIMENSIONS = (*COST_USAGE_DIMENSIONS, "media_decode_s")
_VOLATILE_CONFIGURATION_KEYS = {
    "run_id",
    "attempt_id",
    "created_at",
    "started_at",
    "ended_at",
    "output_dir",
    "output_path",
    "actual_cost",
    "actual_usage",
    "result",
}
_IDENTITY_FIELDS = ("run_id", "attempt_id", "case_id", "arm_id", "attempt_index")


class AttemptExecutor(Protocol):
    """Offline-only execution port; no network or provider implementation lives here."""

    def __call__(self, attempt: Mapping[str, Any]) -> Mapping[str, Any] | Any: ...


@dataclass(frozen=True)
class CostAuthorization:
    allowed: bool
    issues: tuple[str, ...] = ()
    estimate_hash: str | None = None
    approval_ref: str | None = None

    def require_allowed(self) -> None:
        if not self.allowed:
            raise CostApprovalError(self.issues)


@dataclass(frozen=True)
class ReplayReport:
    zero_diff: bool
    attempt_count: int
    differences: tuple[str, ...] = ()
    output_sha256: str | None = None


class CostApprovalError(ValueError):
    """A paid run was not approved for the exact frozen configuration/estimate."""

    def __init__(self, issues: Iterable[str]) -> None:
        self.issues = tuple(issues)
        super().__init__("cost approval blocked: " + ", ".join(self.issues))


def _plain(value: Any) -> Any:
    if isinstance(value, BaseModel):
        return _plain(value.model_dump(mode="json", exclude_none=False))
    if is_dataclass(value) and not isinstance(value, type):
        return _plain(asdict(value))
    if isinstance(value, Mapping):
        return {str(key): _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    if isinstance(value, Path):
        return str(value)
    return deepcopy(value)


def canonical_json_bytes(value: Any) -> bytes:
    """Canonical UTF-8 JSON used by fingerprints, JSONL and replay comparison."""

    return json.dumps(
        _plain(value),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def canonical_json(value: Any) -> str:
    return canonical_json_bytes(value).decode("utf-8")


def sha256_json(value: Any) -> str:
    return hashlib.sha256(canonical_json_bytes(value)).hexdigest()


def attempt_record_digest(record: Mapping[str, Any]) -> str:
    payload = _plain(record)
    payload.pop("record_sha256", None)
    return sha256_json(payload)


def seal_attempt_record(record: Mapping[str, Any]) -> dict[str, Any]:
    sealed = _plain(record)
    sealed["record_sha256"] = attempt_record_digest(sealed)
    return sealed


def _frozen_configuration(configuration: Mapping[str, Any]) -> dict[str, Any]:
    frozen = _plain(configuration)
    for key in _VOLATILE_CONFIGURATION_KEYS:
        frozen.pop(key, None)
    return frozen


def build_run_fingerprint(configuration: Mapping[str, Any]) -> dict[str, Any]:
    """Bind dataset/protocol/model/budget/tool/prompt configuration, not runtime noise."""

    if not isinstance(configuration, Mapping) or not configuration:
        raise ValueError("a non-empty frozen run configuration is required")
    frozen = _frozen_configuration(configuration)
    return {
        "schema_version": RUN_FINGERPRINT_VERSION,
        "configuration": frozen,
        "config_hash": sha256_json(frozen),
    }


def run_fingerprint(configuration: Mapping[str, Any]) -> str:
    """Return only the configuration hash for registry/budget bindings."""

    return str(build_run_fingerprint(configuration)["config_hash"])


def fingerprint_configuration_hash(fingerprint: Mapping[str, Any]) -> str:
    expected = build_run_fingerprint(fingerprint.get("configuration") or {})
    if fingerprint.get("schema_version") != RUN_FINGERPRINT_VERSION:
        raise ValueError("unsupported run fingerprint version")
    if fingerprint.get("config_hash") != expected["config_hash"]:
        raise ValueError("run fingerprint configuration/hash mismatch")
    return str(expected["config_hash"])


def _is_known_number(value: Any) -> bool:
    return type(value) in {int, float} and math.isfinite(value) and value >= 0


def _unknown(value: Any) -> bool:
    return value is None or (isinstance(value, str) and value.strip().lower() in {"", "unknown", "null", "n/a"})


def honest_cost(
    usage: Mapping[str, Any] | None = None,
    *,
    unknown_dimensions: Iterable[str] = (),
    cost_entry_ids: Iterable[str] = (),
    media_decode_s: Any = None,
) -> dict[str, Any]:
    """Normalize measured usage while preserving every unknown dimension as null."""

    raw_usage = dict(usage or {})
    unknown = set(unknown_dimensions)
    unsupported = unknown.difference(COST_DIMENSIONS)
    if unsupported:
        raise ValueError(f"unsupported cost dimensions: {sorted(unsupported)}")

    normalized: dict[str, float | int | None] = {}
    for dimension in COST_USAGE_DIMENSIONS:
        value = raw_usage.get(dimension)
        if _unknown(value) or dimension in unknown:
            normalized[dimension] = None
            unknown.add(dimension)
        elif not _is_known_number(value):
            raise ValueError(f"{dimension} must be a finite non-negative number or unknown")
        else:
            normalized[dimension] = value

    if _unknown(media_decode_s) or "media_decode_s" in unknown:
        normalized_media = None
        unknown.add("media_decode_s")
    elif not _is_known_number(media_decode_s):
        raise ValueError("media_decode_s must be a finite non-negative number or unknown")
    else:
        normalized_media = media_decode_s

    if not unknown:
        attribution = "complete"
    elif len(unknown) == len(COST_DIMENSIONS):
        attribution = "unknown"
    else:
        attribution = "partial"
    return {
        "usage": normalized,
        "unknown_dimensions": [name for name in COST_DIMENSIONS if name in unknown],
        "cost_entry_ids": list(dict.fromkeys(str(item) for item in cost_entry_ids if str(item))),
        "media_decode_s": normalized_media,
        "attribution_status": attribution,
    }


def normalize_cost(cost: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Accept either a usage mapping or an existing cost envelope."""

    raw = dict(cost or {})
    usage = raw.get("usage") if isinstance(raw.get("usage"), Mapping) else raw
    return honest_cost(
        usage,
        unknown_dimensions=raw.get("unknown_dimensions") or (),
        cost_entry_ids=raw.get("cost_entry_ids") or (),
        media_decode_s=raw.get("media_decode_s"),
    )


def aggregate_costs(costs: Iterable[Mapping[str, Any]]) -> dict[str, Any]:
    """Sum known costs; one unknown component makes that aggregate dimension unknown."""

    rows = [normalize_cost(cost) for cost in costs]
    totals: dict[str, float | int | None] = {}
    unknown: set[str] = set()
    for dimension in COST_USAGE_DIMENSIONS:
        values = [row["usage"][dimension] for row in rows]
        if not rows or any(value is None for value in values):
            totals[dimension] = None
            unknown.add(dimension)
        else:
            totals[dimension] = sum(values)
    media_values = [row["media_decode_s"] for row in rows]
    if not rows or any(value is None for value in media_values):
        media_decode_s = None
        unknown.add("media_decode_s")
    else:
        media_decode_s = sum(media_values)
    return honest_cost(
        totals,
        unknown_dimensions=unknown,
        cost_entry_ids=[entry for row in rows for entry in row["cost_entry_ids"]],
        media_decode_s=media_decode_s,
    )


def cost_estimate_digest(cost_estimate: Mapping[str, Any]) -> str:
    estimate = _plain(cost_estimate)
    estimate.pop("estimate_hash", None)
    estimate.pop("cost_estimate_hash", None)
    return sha256_json(estimate)


def _approval_config_hash(value: Mapping[str, Any]) -> Any:
    return value.get("config_hash", value.get("configuration_hash"))


def authorize_cost(
    *,
    config_hash: str,
    cost_estimate: Mapping[str, Any] | None,
    cost_approval: Mapping[str, Any] | None,
) -> CostAuthorization:
    """Fail closed before spending when hashes, prices, currency or balance are unknown."""

    issues: list[str] = []
    estimate = dict(cost_estimate or {})
    approval = dict(cost_approval or {})
    if not isinstance(config_hash, str) or len(config_hash) != 64 or any(
        character not in "0123456789abcdefABCDEF" for character in config_hash
    ):
        issues.append("run_config_hash_missing")
    if not estimate:
        issues.append("cost_estimate_missing")
    if not approval:
        issues.append("cost_approval_missing")

    estimate_hash = cost_estimate_digest(estimate) if estimate else None
    if estimate and _approval_config_hash(estimate) != config_hash:
        issues.append("cost_estimate_config_hash_mismatch")
    approval_hash = _approval_config_hash(approval)
    if not approval_hash:
        issues.append("cost_approval_config_hash_missing")
    elif approval_hash != config_hash:
        issues.append("cost_approval_config_hash_mismatch")

    approved = (
        approval.get("approved") is True
        if "approved" in approval
        else approval.get("status") == "approved"
    )
    if not approved:
        issues.append("cost_not_approved")
    approval_ref = approval.get("cost_approval_ref", approval.get("approval_ref"))
    if not approval_ref:
        issues.append("cost_approval_ref_missing")

    declared_estimate_hash = approval.get("cost_estimate_hash", approval.get("estimate_hash"))
    if not declared_estimate_hash:
        issues.append("cost_estimate_hash_missing")
    elif estimate_hash is not None and declared_estimate_hash != estimate_hash:
        issues.append("cost_estimate_hash_mismatch")
    embedded_estimate_hash = estimate.get("cost_estimate_hash", estimate.get("estimate_hash"))
    if embedded_estimate_hash is not None and embedded_estimate_hash != estimate_hash:
        issues.append("embedded_cost_estimate_hash_mismatch")

    numeric_fields = (
        "amount",
        "balance",
        "price_input_per_token",
        "price_output_per_token",
        "price_other_calls",
    )
    for field in numeric_fields:
        if field in estimate and not _is_known_number(estimate[field]):
            issues.append(f"{field}_unknown")
    for required in ("amount", "balance", "price_input_per_token", "price_output_per_token"):
        if required not in estimate:
            issues.append(f"{required}_unknown")
    currency = estimate.get("currency")
    if _unknown(currency):
        issues.append("currency_unknown")
    if _is_known_number(estimate.get("amount")) and _is_known_number(estimate.get("balance")):
        if estimate["balance"] < estimate["amount"]:
            issues.append("insufficient_balance")

    unique_issues = tuple(dict.fromkeys(issues))
    return CostAuthorization(
        allowed=not unique_issues,
        issues=unique_issues,
        estimate_hash=estimate_hash,
        approval_ref=str(approval_ref) if approval_ref else None,
    )


def require_cost_approval(**kwargs: Any) -> CostAuthorization:
    authorization = authorize_cost(**kwargs)
    authorization.require_allowed()
    return authorization


def _attempt_payload(record: Mapping[str, Any]) -> dict[str, Any]:
    attempt = record.get("attempt", record)
    if not isinstance(attempt, Mapping):
        raise ValueError("attempt must be an object")
    return dict(attempt)


def validate_attempt_identity(record: Mapping[str, Any]) -> dict[str, Any]:
    attempt = _attempt_payload(record)
    for field in _IDENTITY_FIELDS[:4]:
        if not isinstance(attempt.get(field), str) or not attempt[field]:
            raise ValueError(f"attempt {field} is required")
    index = attempt.get("attempt_index")
    if type(index) is not int or index < 1:
        raise ValueError("attempt_index must be a positive integer")
    return attempt


def attempt_key(record: Mapping[str, Any]) -> tuple[str, str, int, str]:
    attempt = validate_attempt_identity(record)
    return (
        attempt["case_id"],
        attempt["arm_id"],
        attempt["attempt_index"],
        str(attempt.get("comparison_group_id", "")),
    )


def _validate_record(record: Mapping[str, Any]) -> None:
    validate_attempt_identity(record)
    if record.get("schema_version") != ATTEMPT_RECORD_VERSION:
        raise ValueError("unsupported attempt record version")
    fingerprint = record.get("run_fingerprint")
    if not isinstance(fingerprint, Mapping):
        raise ValueError("run_fingerprint is required")
    fingerprint_configuration_hash(fingerprint)
    if "cost" not in record or "result" not in record:
        raise ValueError("attempt result and cost are required")
    if record.get("record_sha256") != attempt_record_digest(record):
        raise ValueError("attempt record self-hash mismatch")
    canonical_json_bytes(record)


def read_attempt_jsonl(path: str | Path) -> list[dict[str, Any]]:
    source = Path(path)
    rows: list[dict[str, Any]] = []
    keys: set[tuple[str, str, int, str]] = set()
    attempt_ids: set[str] = set()
    with source.open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError as error:
                raise ValueError(f"invalid attempt JSONL at line {line_number}") from error
            if not isinstance(record, dict):
                raise ValueError(f"attempt JSONL line {line_number} is not an object")
            _validate_record(record)
            key = attempt_key(record)
            attempt_id = record["attempt"]["attempt_id"]
            if key in keys or attempt_id in attempt_ids:
                raise ValueError(f"duplicate attempt at line {line_number}")
            keys.add(key)
            attempt_ids.add(attempt_id)
            rows.append(record)
    return rows


def write_attempt_jsonl(
    path: str | Path,
    records: Iterable[Mapping[str, Any]],
    *,
    allow_overwrite: bool = False,
) -> Path:
    destination = Path(path)
    rows = list(records)
    keys: set[tuple[str, str, int, str]] = set()
    attempt_ids: set[str] = set()
    payload = bytearray()
    for record in rows:
        _validate_record(record)
        key = attempt_key(record)
        attempt_id = record["attempt"]["attempt_id"]
        if key in keys or attempt_id in attempt_ids:
            raise ValueError("duplicate attempts cannot be written")
        keys.add(key)
        attempt_ids.add(attempt_id)
        payload.extend(canonical_json_bytes(record))
        payload.extend(b"\n")
    destination.parent.mkdir(parents=True, exist_ok=True)
    mode = "wb" if allow_overwrite else "xb"
    with destination.open(mode) as handle:
        handle.write(payload)
        handle.flush()
    return destination


def append_attempt_jsonl(path: str | Path, record: Mapping[str, Any]) -> Path:
    destination = Path(path)
    _validate_record(record)
    if destination.exists():
        existing = read_attempt_jsonl(destination)
        if attempt_key(record) in {attempt_key(row) for row in existing}:
            raise ValueError("duplicate attempt key")
        if record["attempt"]["attempt_id"] in {row["attempt"]["attempt_id"] for row in existing}:
            raise ValueError("duplicate attempt_id")
        if not existing and destination.stat().st_size:
            raise ValueError("existing JSONL contains no valid attempts")
    else:
        write_attempt_jsonl(destination, [record])
        return destination
    with destination.open("ab") as handle:
        handle.write(canonical_json_bytes(record) + b"\n")
        handle.flush()
    return destination


class AttemptJsonlStore:
    """Small append-only per-attempt store; duplicates are never silently replaced."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def append(self, record: Mapping[str, Any]) -> dict[str, Any]:
        append_attempt_jsonl(self.path, record)
        return deepcopy(dict(record))

    def records(self) -> list[dict[str, Any]]:
        return read_attempt_jsonl(self.path) if self.path.exists() else []


def _unknown_attempt_cost() -> dict[str, Any]:
    return honest_cost()


def execute_offline_attempt(
    attempt: Mapping[str, Any],
    *,
    configuration: Mapping[str, Any],
    executor: AttemptExecutor | Callable[[Mapping[str, Any]], Any],
    jsonl_path: str | Path | None = None,
    spend_required: bool = False,
    cost_estimate: Mapping[str, Any] | None = None,
    cost_approval: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Execute one injected offline attempt and optionally append its canonical record.

    ``spend_required`` is a mechanism test for the approval gate.  This function
    still invokes only the caller-supplied offline executor; it never creates a
    real provider or network client.  A blocked attempt is recorded as BLOCKED,
    with null scores/costs, and the executor is not called.
    """

    attempt_data = validate_attempt_identity(attempt)
    fingerprint = build_run_fingerprint(configuration)
    supplied_fingerprint = attempt_data.get("run_fingerprint")
    if supplied_fingerprint is not None and supplied_fingerprint != fingerprint:
        raise ValueError("attempt was planned against a different run fingerprint")
    base: dict[str, Any] = {
        "schema_version": ATTEMPT_RECORD_VERSION,
        "run_fingerprint": fingerprint,
        "attempt": _plain(attempt_data),
        "result": None,
        "cost": _unknown_attempt_cost(),
        "denominator_included": True,
    }
    needs_approval = spend_required or attempt_data.get("spend_required") is True
    authorization = authorize_cost(
        config_hash=str(fingerprint["config_hash"]),
        cost_estimate=cost_estimate,
        cost_approval=cost_approval,
    ) if needs_approval else None
    if authorization is not None and not authorization.allowed:
        record = {
            **base,
            "run_status": "blocked",
            "preflight_status": "BLOCKED",
            "denominator_included": False,
            "score": None,
            "failure": {"code": "cost_approval_blocked", "issues": list(authorization.issues)},
            "cost_authorization": {
                "allowed": False,
                "issues": list(authorization.issues),
                "estimate_hash": authorization.estimate_hash,
                "approval_ref": authorization.approval_ref,
            },
        }
    else:
        if authorization is not None:
            base["cost_authorization"] = {
                "allowed": True,
                "issues": [],
                "estimate_hash": authorization.estimate_hash,
                "approval_ref": authorization.approval_ref,
            }
        try:
            returned = executor(deepcopy(attempt_data))
            envelope = dict(returned) if isinstance(returned, Mapping) else {"output": returned}
            record = {
                **base,
                "result": _plain(envelope.get("output")),
                "run_status": str(envelope.get("run_status", "completed")),
                "cost": normalize_cost(envelope.get("cost", envelope.get("usage"))),
            }
            for key in ("artifacts", "score", "metadata"):
                if key in envelope:
                    record[key] = _plain(envelope[key])
        except Exception as error:
            # Do not persist exception messages: provider errors can contain secrets.
            record = {
                **base,
                "run_status": "failed",
                "score": None,
                "failure": {"code": "offline_executor_error", "type": type(error).__name__},
            }
    record = seal_attempt_record(record)
    _validate_record(record)
    if jsonl_path is not None:
        append_attempt_jsonl(jsonl_path, record)
    return record


def replay_attempt(record: Mapping[str, Any]) -> dict[str, Any]:
    """Return the persisted result exactly; there is intentionally no executor argument."""

    _validate_record(record)
    return deepcopy(dict(record))


def _diff(left: Any, right: Any, path: str = "$") -> list[str]:
    if type(left) is not type(right):
        return [f"{path}: type {type(left).__name__} != {type(right).__name__}"]
    if isinstance(left, Mapping):
        differences: list[str] = []
        for key in sorted(set(left) | set(right)):
            if key not in left or key not in right:
                differences.append(f"{path}.{key}: missing on one side")
            else:
                differences.extend(_diff(left[key], right[key], f"{path}.{key}"))
        return differences
    if isinstance(left, list):
        if len(left) != len(right):
            return [f"{path}: length {len(left)} != {len(right)}"]
        return [item for index, (a, b) in enumerate(zip(left, right, strict=True)) for item in _diff(a, b, f"{path}[{index}]")]
    return [] if left == right else [f"{path}: {left!r} != {right!r}"]


def compare_attempt_records(
    original: Iterable[Mapping[str, Any]],
    replayed: Iterable[Mapping[str, Any]],
) -> tuple[str, ...]:
    left = list(original)
    right = list(replayed)
    differences = _diff(left, right)
    if canonical_json_bytes(left) != canonical_json_bytes(right) and not differences:
        differences.append("$: canonical JSON differs")
    return tuple(differences)


def replay_jsonl(
    source_path: str | Path,
    destination_path: str | Path,
    *,
    executor: AttemptExecutor | Callable[[Mapping[str, Any]], Any] | None = None,
) -> ReplayReport:
    """Replay with byte-for-byte comparison and no implicit model/tool execution.

    With no executor this replays recorded results.  Supplying an *offline fake*
    executor additionally re-executes each synthetic attempt and compares the
    full record, which tests determinism rather than merely copying bytes.
    Spending-marked attempts always use recorded-result mode and reject an
    executor, so replay can never repeat a paid call.
    """

    source = Path(source_path)
    destination = Path(destination_path)
    if source.resolve() == destination.resolve():
        raise ValueError("replay destination must differ from source")
    originals = read_attempt_jsonl(source)
    replayed: list[dict[str, Any]] = []
    for record in originals:
        if executor is not None and record["attempt"].get("spend_required") is True:
            raise ValueError("spending-marked attempts cannot be re-executed during replay")
        if executor is None:
            replayed.append(replay_attempt(record))
        else:
            replayed.append(execute_offline_attempt(
                record["attempt"],
                configuration=record["run_fingerprint"]["configuration"],
                executor=executor,
            ))
    differences = compare_attempt_records(originals, replayed)
    write_attempt_jsonl(destination, replayed)
    original_bytes = b"".join(canonical_json_bytes(record) + b"\n" for record in originals)
    replayed_bytes = destination.read_bytes()
    if original_bytes != replayed_bytes:
        differences = (*differences, "$: JSONL bytes differ")
    return ReplayReport(
        zero_diff=not differences,
        attempt_count=len(replayed),
        differences=tuple(differences),
        output_sha256=hashlib.sha256(replayed_bytes).hexdigest(),
    )


# Descriptive aliases used by scripts and downstream offline tests.
run_attempt = execute_offline_attempt
offline_replay = replay_jsonl
verify_offline_replay = replay_jsonl
cost_from_usage = honest_cost


__all__ = [
    "ATTEMPT_RECORD_VERSION",
    "AttemptExecutor",
    "AttemptJsonlStore",
    "COST_DIMENSIONS",
    "COST_USAGE_DIMENSIONS",
    "CostApprovalError",
    "CostAuthorization",
    "RUN_FINGERPRINT_VERSION",
    "ReplayReport",
    "aggregate_costs",
    "append_attempt_jsonl",
    "attempt_key",
    "attempt_record_digest",
    "authorize_cost",
    "build_run_fingerprint",
    "canonical_json",
    "canonical_json_bytes",
    "compare_attempt_records",
    "cost_estimate_digest",
    "cost_from_usage",
    "execute_offline_attempt",
    "fingerprint_configuration_hash",
    "honest_cost",
    "normalize_cost",
    "offline_replay",
    "read_attempt_jsonl",
    "replay_attempt",
    "replay_jsonl",
    "require_cost_approval",
    "run_attempt",
    "run_fingerprint",
    "seal_attempt_record",
    "sha256_json",
    "validate_attempt_identity",
    "verify_offline_replay",
    "write_attempt_jsonl",
]
