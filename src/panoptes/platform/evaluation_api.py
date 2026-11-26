"""043 independent-evaluation HTTP adapter (T043).

Only deterministic validation and explicitly injected offline-fake launchers are
supported.  The default launcher is ``None``: a valid request is persisted as
BLOCKED and no model/provider/media execution is attempted.  Runs and idempotency
records are scoped by authenticated ``tenant_id + user_id``.
"""

from __future__ import annotations

import json
import re
import secrets
import threading
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping

from fastapi import Request
from jsonschema import Draft202012Validator
from pydantic import ValidationError

from ..eval.investigation.baselines import eligible_arm_ids
from ..eval.investigation.independence import audit_case_independence, audit_execution_protocol, audit_history_manifest
from ..eval.investigation.outcomes import AttemptKey, DenominatorReport, reconcile_attempts
from ..eval.investigation.run import (
    authorize_cost,
    build_run_fingerprint,
    cost_estimate_digest,
    sha256_json,
)
from ..eval.investigation.schema import EvaluationCase, EvaluationOutcome

CASE_SCHEMA_PATH = (
    Path(__file__).resolve().parents[3]
    / "specs/043-unified-investigation-session/contracts/evaluation-case.schema.json"
)
SHA256_RE = re.compile(r"^[A-Fa-f0-9]{64}$")
ALLOWED_ARMS = {
    "unified", "single_frame", "uniform_frames", "fixed_window_pipeline", "dense_full_clip",
    "no_memory", "no_index", "no_verifier", "provider_real", "mutation",
}
REQUIRED_RUN_FIELDS = (
    "dataset_id", "dataset_version", "freeze_manifest_hash", "arm_ids", "model_profile_id",
    "budget_policy_ref", "attempt_count", "comparison_group_id", "paraphrase_policy_ref", "execution_protocol",
)
COST_ESTIMATE_USAGE_FIELDS = (
    "attempts", "input_tokens", "output_tokens", "cpu_s", "wall_s", "storage_bytes",
)
OFFLINE_FAKE = "offline_fake"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _localized(zh: str, en: str) -> dict[str, str]:
    return {"zh": zh, "en": en}


def _reason(code: str, zh: str, en: str) -> dict[str, Any]:
    return {"code": code, "message": _localized(zh, en)}


def normalized_case_hash(document: Mapping[str, Any]) -> str:
    """Hash the case while excluding its own declared/self-referential hash fields."""

    value = deepcopy(dict(document))
    value.pop("content_hash", None)
    freeze = value.get("freeze")
    if isinstance(freeze, dict):
        freeze.pop("manifest_sha256", None)
    return sha256_json(value)


def _schema_issues(document: Mapping[str, Any]) -> list[str]:
    schema = json.loads(CASE_SCHEMA_PATH.read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema)
    return [
        f"{list(error.absolute_path)}: {error.message}"
        for error in sorted(validator.iter_errors(document), key=lambda item: list(item.absolute_path))
    ]


def _has_double_annotation(case: Mapping[str, Any]) -> bool:
    annotators = {
        row.get("annotator_id") for row in case.get("annotations", [])
        if row.get("role") == "annotator" and row.get("annotator_id")
    }
    adjudication = case.get("adjudication", {})
    return bool(
        len(annotators) >= 2
        and adjudication.get("status") == "complete"
        and adjudication.get("adjudicator_id") not in annotators
        and adjudication.get("adjudicator_id")
        and adjudication.get("decision_ref")
        and adjudication.get("completed_at")
    )


def validate_evaluation_case(document: Mapping[str, Any]) -> dict[str, Any]:
    """Validate one case without reading a platform answer, task or model output."""

    issues = _schema_issues(document)
    try:
        case = EvaluationCase.model_validate(document)
    except ValidationError as error:
        for item in error.errors():
            issues.append(f"{list(item['loc'])}: {item['msg']}")
    else:
        independence = audit_case_independence(case.model_dump(mode="python"))
        if not independence.case_independent and case.split in {"dev", "test"}:
            issues.extend(f"independence: {code}" for code in independence.violation_codes or ["unapproved_exception"])
        if independence.witness_leak_detected:
            issues.append("independence: platform task/report/witness references are forbidden")
        if (case.split == "test" or case.task_family == "adversarial") and not _has_double_annotation(document):
            issues.append("annotations: two independent annotators and an independent adjudicator are required")
        annotators = {row.annotator_id for row in case.annotations if row.role == "annotator"}
        if case.review.status != "complete" or case.review.reviewer_id in annotators:
            issues.append("review: an independent completed reviewer is required")
        if case.answerability == "answerable" and case.expected_resolution == "abstain":
            issues.append("expected_resolution: an answerable case cannot require abstention")
        if case.answerability == "justified_abstain" and case.expected_resolution != "abstain":
            issues.append("expected_resolution: correct negative/refute-premise is not necessarily abstention")
        if case.status == "blocked" and case.block_reason is None:
            issues.append("status: blocked cases require a bilingual block_reason")
    unique = list(dict.fromkeys(issues))
    return {
        "valid": not unique,
        "issues": unique,
        "issues_i18n": [
            {
                "code": issue,
                "message": _localized(
                    "案例未通过确定性校验；请按该字段/规则修正后重试。",
                    "The case failed deterministic validation; correct the identified field/rule and retry.",
                ),
            }
            for issue in unique
        ],
        "message": _localized(
            "案例校验通过。" if not unique else "案例校验未通过；未调用模型或读取平台答案。",
            "Case validation passed." if not unique else "Case validation failed; no model was called and no platform answer was read.",
        ),
        "normalized_content_hash": normalized_case_hash(document),
        "model_calls": 0,
        "platform_answer_read": False,
        "dataset_cross_file_validation": _localized(
            "80 例唯一性、54 例双标及跨文件配额请继续使用 gt lint/dataset 校验。",
            "Continue with gt lint/dataset for the 80-case uniqueness, 54 double-annotation and cross-file quota checks.",
        ),
    }


class IdempotencyConflict(ValueError):
    pass


class EvaluationRunStore:
    """Small owner-scoped store for offline API fixtures, not a production database."""

    def __init__(self) -> None:
        self._runs: dict[tuple[str, str, str], dict[str, Any]] = {}
        self._idempotency: dict[tuple[str, str, str], dict[str, Any]] = {}
        self.lock = threading.RLock()

    def get(self, tenant_id: str, user_id: str, run_id: str) -> dict[str, Any] | None:
        with self.lock:
            value = self._runs.get((tenant_id, user_id, run_id))
            return deepcopy(value) if value is not None else None

    def save(self, record: Mapping[str, Any]) -> dict[str, Any]:
        key = (record["tenant_id"], record["user_id"], record["run_id"])
        with self.lock:
            self._runs[key] = deepcopy(dict(record))
            return deepcopy(self._runs[key])

    def idempotency(self, tenant_id: str, user_id: str, key: str) -> dict[str, Any] | None:
        with self.lock:
            value = self._idempotency.get((tenant_id, user_id, key))
            return deepcopy(value) if value is not None else None

    def remember_idempotency(
        self, tenant_id: str, user_id: str, key: str, request_hash: str, run_id: str,
    ) -> None:
        with self.lock:
            self._idempotency[(tenant_id, user_id, key)] = {
                "request_hash": request_hash, "run_id": run_id,
            }


def _public_run(record: Mapping[str, Any]) -> dict[str, Any]:
    return {
        key: deepcopy(value) for key, value in record.items()
        if key not in {"tenant_id", "user_id", "planned", "outcomes", "idempotency_request_hash", "cost_approval"}
    } | {
        "planned_attempt_count": len(record.get("planned", [])),
        "recorded_attempt_count": len(record.get("outcomes", [])),
        "real_model_run": False,
        "quality_conclusion": None,
    }


def _field_errors(missing: Iterable[str]) -> list[dict[str, str]]:
    return [{"path": name, "code": "required"} for name in missing]


def _frozen_configuration(body: Mapping[str, Any]) -> dict[str, Any]:
    excluded = {
        "cost_estimate", "cost_approval", "cost_approval_ref", "run_id", "created_at", "started_at",
        "ended_at", "output_dir", "output_path", "actual_cost", "actual_usage", "result",
    }
    return deepcopy({key: value for key, value in body.items() if key not in excluded})


def _history_ref(body: Mapping[str, Any]) -> dict[str, Any] | None:
    ref = body.get("history_manifest_ref")
    digest = body.get("history_manifest_sha256")
    if ref is None and digest is None:
        return None
    return {
        "manifest_ref": ref,
        "sha256": digest,
        "origin_mode": body.get("history_origin_mode", "longitudinal_memory"),
        "entries_count": body.get("history_entries_count"),
        "answer_like_entries": body.get("history_answer_like_entries"),
        "gold_witness_access": False,
        "provenance_complete": True,
        "access_audit_passed": True,
    }


def _protocol_candidate(body: Mapping[str, Any], history_ref: Mapping[str, Any] | None) -> dict[str, Any]:
    protocol = body["execution_protocol"]
    mode = protocol["mode"]
    return {
        "mode": mode,
        "protocol_version": protocol["protocol_version"],
        "protocol_valid": True,
        "preexisting_case_artifact_policy": {
            "fresh_independent": "forbid_all",
            "longitudinal_memory": "allow_declared_history_only",
            "non_independent_regression": "allow_regression_only",
        }[mode],
        "current_attempt_artifact_policy": (
            "regression_unrestricted" if mode == "non_independent_regression"
            else "allow_provenanced_raw_media_derivatives"
        ),
        "generic_asset_manifest_ref": body.get("generic_asset_manifest_ref"),
        "generic_asset_manifest_sha256": body.get("generic_asset_manifest_sha256"),
        "current_attempt_manifest_ref": None,
        "current_attempt_manifest_sha256": None,
        "history_manifest": deepcopy(history_ref),
        "accessed_artifact_classes": [],
        "forbidden_access_detected": False,
        "violation_codes": [],
    }


def _arm_candidate(arm_id: str, body: Mapping[str, Any], history_ref: Mapping[str, Any] | None) -> dict[str, Any]:
    mode = body["execution_protocol"]["mode"]
    real_history = bool(mode == "longitudinal_memory" and arm_id == "unified")
    return {
        "arm_id": arm_id,
        "history_policy": {
            "protocol_mode": mode,
            "real_history": real_history,
            "history_ref": history_ref.get("manifest_ref") if history_ref and real_history else None,
            "history_manifest_sha256": history_ref.get("sha256") if history_ref and real_history else None,
        },
    }


def mount_evaluation_api(
    app,
    *,
    settings=None,
    db=None,
    principal_of: Callable,
    lang_response: Callable,
    lang_of: Callable,
    audit: Callable | None = None,
    api_error,
    store: EvaluationRunStore | None = None,
    cost_approval_resolver: Callable | None = None,
    history_manifest_loader: Callable | None = None,
    run_launcher: Callable | None = None,
    offline_executor: Callable | None = None,
) -> None:
    """Mount the four T043 endpoints on an existing application.

    ``run_launcher``/``offline_executor`` is called only for an explicit
    ``execution_mode=offline_fake`` request.  A real/mock-looking request never
    causes a provider to be constructed here.
    """

    del settings, db  # Authentication/ownership comes only from principal_of.
    run_store = store or getattr(app.state, "evaluation_run_store", None)
    if run_store is None:
        run_store = EvaluationRunStore()
        app.state.evaluation_run_store = run_store
    launcher = run_launcher or offline_executor

    def _raise(code: str, status: int, lang: str, zh: str, en: str, **details) -> None:
        details.setdefault("field_errors", [])
        details.setdefault("question_ids", [])
        details.setdefault("capability_gaps", [])
        details.setdefault("alternatives", [])
        details.setdefault("expected_revision", None)
        details.setdefault("actual_revision", None)
        raise api_error(code, status, lang, detail_zh=zh, detail_en=en, **details)

    def _not_found(lang: str) -> None:
        _raise(
            "not_found", 404, lang,
            "资源不存在，或不属于当前用户。",
            "Resource not found or not owned by the current user.",
        )

    async def _body(request: Request, lang: str) -> dict[str, Any]:
        try:
            value = await request.json()
        except (json.JSONDecodeError, UnicodeDecodeError, ValueError):
            _raise("invalid_json", 400, lang, "请求体不是有效 JSON。", "Request body is not valid JSON.")
        if not isinstance(value, dict):
            _raise("schema_validation_failed", 422, lang, "请求体必须是 JSON 对象。", "Request body must be a JSON object.")
        return value

    @app.post("/api/evaluation-cases:validate")
    async def evaluation_case_validate(request: Request):
        principal = principal_of(request)
        lang = lang_of(request, principal)
        body = await _body(request, lang)
        result = validate_evaluation_case(body)
        return lang_response(request, result, principal)

    def _validate_run_shape(body: Mapping[str, Any], lang: str) -> None:
        missing = [name for name in REQUIRED_RUN_FIELDS if name not in body]
        if missing:
            _raise(
                "schema_validation_failed", 422, lang,
                "评测运行缺少必填配置。",
                "The evaluation run is missing required configuration.",
                field_errors=_field_errors(missing),
            )
        for name in ("dataset_id", "dataset_version", "model_profile_id", "budget_policy_ref",
                     "comparison_group_id", "paraphrase_policy_ref"):
            if not isinstance(body.get(name), str) or not body[name].strip():
                _raise("schema_validation_failed", 422, lang, "评测配置包含空标识。",
                       "Evaluation configuration contains an empty identifier.", field_errors=[{"path": name, "code": "non_empty"}])
        if not isinstance(body.get("freeze_manifest_hash"), str) or not SHA256_RE.fullmatch(body["freeze_manifest_hash"]):
            _raise("schema_validation_failed", 422, lang, "冻结清单 hash 必须是 SHA-256。",
                   "freeze_manifest_hash must be a SHA-256 digest.", field_errors=[{"path": "freeze_manifest_hash", "code": "sha256"}])
        arms = body.get("arm_ids")
        if not isinstance(arms, list) or not arms or any(not isinstance(arm, str) for arm in arms):
            _raise("schema_validation_failed", 422, lang, "arm_ids 必须是非空字符串数组。",
                   "arm_ids must be a non-empty string array.", field_errors=[{"path": "arm_ids", "code": "arm_ids"}])
        if len(set(arms)) != len(arms) or set(arms) - ALLOWED_ARMS:
            _raise("schema_validation_failed", 422, lang, "评测臂重复或未注册。",
                   "Evaluation arms are duplicated or unregistered.", field_errors=[{"path": "arm_ids", "code": "registered_unique"}])
        attempts = body.get("attempt_count")
        if type(attempts) is not int or not 1 <= attempts <= 5:
            _raise("schema_validation_failed", 422, lang, "attempt_count 必须是 1–5 的整数。",
                   "attempt_count must be an integer from 1 to 5.", field_errors=[{"path": "attempt_count", "code": "range"}])
        protocol = body.get("execution_protocol")
        if not isinstance(protocol, dict) or protocol.get("mode") not in {
            "fresh_independent", "longitudinal_memory", "non_independent_regression",
        } or not isinstance(protocol.get("protocol_version"), str):
            _raise("schema_validation_failed", 422, lang, "执行协议或版本无效。",
                   "The execution protocol or version is invalid.", field_errors=[{"path": "execution_protocol", "code": "protocol"}])
        if body.get("dataset_version") == "043-independent-gt@2" and protocol["protocol_version"] != "043-execution-protocol@2":
            _raise("independence_violation", 422, lang, "v2 数据、执行协议和阈值不得混版。",
                   "The v2 dataset, execution protocol and thresholds cannot be mixed with another profile.")
        case_ids = body.get("case_ids", [])
        if not isinstance(case_ids, list) or any(not isinstance(case_id, str) or not case_id for case_id in case_ids) or len(set(case_ids)) != len(case_ids):
            _raise("schema_validation_failed", 422, lang, "case_ids 必须是唯一非空字符串数组。",
                   "case_ids must be unique non-empty strings.", field_errors=[{"path": "case_ids", "code": "unique"}])
        if "case_count" in body and (type(body["case_count"]) is not int or body["case_count"] < 0):
            _raise("schema_validation_failed", 422, lang, "case_count 必须是非负整数。",
                   "case_count must be a non-negative integer.", field_errors=[{"path": "case_count", "code": "integer"}])

    def _validate_protocol(body: Mapping[str, Any], lang: str, principal) -> tuple[dict[str, Any] | None, Mapping[str, Any] | None, list[str]]:
        mode = body["execution_protocol"]["mode"]
        arms = body["arm_ids"]
        issues: list[str] = []
        history_ref = _history_ref(body)
        if mode == "fresh_independent" and history_ref is not None:
            issues.append("fresh_history_forbidden")
        if mode == "longitudinal_memory" and history_ref is None:
            issues.append("longitudinal_history_required")
        if history_ref is not None and (
            not isinstance(history_ref.get("manifest_ref"), str)
            or not isinstance(history_ref.get("sha256"), str)
            or not SHA256_RE.fullmatch(history_ref["sha256"])
        ):
            issues.append("history_manifest_ref_invalid")
        allowed = set(eligible_arm_ids(mode, include_unified=True))
        if "provider_real" in arms:
            if mode != "non_independent_regression" or body["comparison_group_id"] != "provider_real_separate":
                issues.append("provider_requires_separate_regression_group")
            if len(arms) != 1 or body["attempt_count"] != 5:
                issues.append("provider_cost_formula_must_be_Nx5x1")
        elif set(arms) - allowed:
            issues.append("baseline_protocol_ineligible")
        if "mutation" in arms and mode != "non_independent_regression":
            issues.append("mutation_requires_regression")
        if body.get("generic_asset_manifest_ref") is not None and not SHA256_RE.fullmatch(
            str(body.get("generic_asset_manifest_sha256", ""))
        ):
            issues.append("generic_asset_hash_required")

        history_document = None
        if history_ref is not None and not issues:
            supplied = body.get("history_manifest")
            if supplied is not None and not isinstance(supplied, Mapping):
                issues.append("history_manifest_invalid")
            elif supplied is not None:
                history_document = supplied
            elif history_manifest_loader is not None:
                history_document = history_manifest_loader(
                    history_ref["manifest_ref"],
                    tenant_id=principal.tenant_id,
                    user_id=principal.user_id,
                )
            if history_document is None:
                issues.append("history_manifest_unavailable")
            else:
                history_audit = audit_history_manifest(history_document)
                if not history_audit.valid:
                    issues.extend(history_audit.issues or history_audit.violation_codes)
                if history_document.get("content_hash") != history_ref["sha256"]:
                    issues.append("history_manifest_hash_mismatch")
                entries = history_document.get("entries", [])
                computed_count = len(entries)
                computed_answer_like = sum(entry.get("answer_like") is True for entry in entries)
                if history_ref.get("entries_count") is None:
                    history_ref["entries_count"] = computed_count
                if history_ref.get("answer_like_entries") is None:
                    history_ref["answer_like_entries"] = computed_answer_like
                if history_ref["entries_count"] != computed_count:
                    issues.append("history_manifest_entries_count_mismatch")
                if history_ref["answer_like_entries"] != computed_answer_like:
                    issues.append("history_manifest_answer_like_count_mismatch")
        if issues:
            return history_ref, history_document, issues

        candidate = _protocol_candidate(body, history_ref)
        for arm_id in arms:
            arm = _arm_candidate(arm_id, body, history_ref)
            arm_protocol = deepcopy(candidate)
            if arm_id == "no_index" and arm_protocol["mode"] == "fresh_independent":
                arm_protocol["current_attempt_artifact_policy"] = "allow_except_index_and_catalog"
            result = audit_execution_protocol(arm_protocol, arm=arm, history_manifest=history_document)
            if not result.protocol_valid:
                issues.extend(f"{arm_id}:{issue}" for issue in result.issues)
        return history_ref, history_document, list(dict.fromkeys(issues))

    def _planned(body: Mapping[str, Any]) -> list[AttemptKey]:
        comparison = body["comparison_group_id"]
        return [
            AttemptKey(case_id=case_id, arm_id=arm_id, attempt_index=index, comparison_group_id=comparison)
            for case_id in body.get("case_ids", [])
            for arm_id in body["arm_ids"]
            for index in range(1, body["attempt_count"] + 1)
        ]

    def _authorize(body: Mapping[str, Any], config_hash: str, offline_fake: bool, planned_count: int | None, principal) -> dict[str, Any]:
        spend_required = body.get("spend_required", not offline_fake)
        if spend_required is not True:
            return {"required": False, "allowed": True, "issues": []}
        estimate = body.get("cost_estimate")
        approval_ref = body.get("cost_approval_ref")
        approval = None
        if offline_fake and isinstance(body.get("cost_approval"), Mapping):
            # Explicit offline fixtures may construct a fake approval.  Real runs
            # must resolve the ref through the approved user/tenant policy port.
            approval = deepcopy(body["cost_approval"])
            approval["cost_approval_ref"] = approval_ref
        elif approval_ref and cost_approval_resolver is not None:
            approval = cost_approval_resolver(
                approval_ref,
                tenant_id=principal.tenant_id,
                user_id=principal.user_id,
            )
            if isinstance(approval, Mapping):
                approval = deepcopy(approval)
                approval.setdefault("cost_approval_ref", approval_ref)
        if isinstance(estimate, Mapping):
            missing_usage = [name for name in COST_ESTIMATE_USAGE_FIELDS if name not in estimate]
            if "media_decode_s" not in estimate and "decode_s" not in estimate:
                missing_usage.append("media_decode_s")
            if planned_count is not None and estimate.get("attempts") != planned_count:
                missing_usage.append("attempts_does_not_match_plan")
            if missing_usage:
                return {
                    "required": True, "allowed": False,
                    "issues": [f"cost_estimate_{name}_unknown" for name in missing_usage],
                    "estimate_hash": cost_estimate_digest(estimate),
                    "approval_ref": approval_ref,
                }
        authorization = authorize_cost(config_hash=config_hash, cost_estimate=estimate, cost_approval=approval)
        return {
            "required": True,
            "allowed": authorization.allowed,
            "issues": list(authorization.issues),
            "estimate_hash": authorization.estimate_hash,
            "approval_ref": authorization.approval_ref,
        }

    @app.post("/api/evaluation-runs")
    async def evaluation_run_create(request: Request):
        principal = principal_of(request)
        lang = lang_of(request, principal)
        idem_key = (request.headers.get("Idempotency-Key") or "").strip()
        if len(idem_key) < 8 or len(idem_key) > 128:
            _raise("schema_validation_failed", 422, lang, "写请求必须带 8–128 字符的 Idempotency-Key。",
                   "Writes require an 8–128 character Idempotency-Key.", field_errors=[{"path": "Idempotency-Key", "code": "required"}])
        body = await _body(request, lang)
        _validate_run_shape(body, lang)
        history_ref, history_document, protocol_issues = _validate_protocol(body, lang, principal)
        del history_document
        if protocol_issues:
            _raise("independence_violation", 422, lang, "执行协议、历史或基线配置未通过独立性校验。",
                   "Execution protocol, history or baseline configuration failed independence validation.",
                   field_errors=[{"path": "execution_protocol", "code": issue} for issue in protocol_issues])
        offline_fake = body.get("execution_mode") == OFFLINE_FAKE
        fingerprint = build_run_fingerprint(_frozen_configuration(body))
        config_hash = str(fingerprint["config_hash"])
        planned = _planned(body)
        case_count = len(body.get("case_ids", [])) or body.get("case_count")
        planned_count = (
            len(planned) if body.get("case_ids") else
            (case_count * len(body["arm_ids"]) * body["attempt_count"] if type(case_count) is int else None)
        )
        authorization = _authorize(body, config_hash, offline_fake, planned_count, principal)
        if not authorization["allowed"]:
            _raise("cost_approval_required", 422, lang,
                   "支出运行必须绑定同一配置 hash 的明确批准；未知价格、币种或余额不能按零放行。",
                   "Spend requires explicit approval for the exact configuration hash; unknown price, currency or balance is never zero-approved.",
                   field_errors=[{"path": "cost_estimate/cost_approval_ref", "code": issue} for issue in authorization["issues"]])

        request_hash = sha256_json(body)
        with run_store.lock:
            previous = run_store.idempotency(principal.tenant_id, principal.user_id, idem_key)
            if previous is not None:
                if previous["request_hash"] != request_hash:
                    _raise("idempotency_conflict", 409, lang, "同一 Idempotency-Key 不能用于不同请求。",
                           "The same Idempotency-Key cannot be reused for a different request.")
                existing = run_store.get(principal.tenant_id, principal.user_id, previous["run_id"])
                if existing is None:
                    _not_found(lang)
                return lang_response(request, _public_run(existing), principal, status=202,
                                     headers={"Idempotency-Replayed": "true"})

            run_id = f"eval_{secrets.token_hex(12)}"
            outcomes: list[EvaluationOutcome] = []
            incomplete: list[dict[str, Any]] = []
            blocked = None
            if not offline_fake:
                blocked = _reason(
                    "offline_execution_only",
                    "真实模型执行未启动；此实现只支持离线假执行，当前运行保持 BLOCKED。",
                    "No real model execution was started; this implementation supports only offline-fake execution and the run is BLOCKED.",
                )
            elif launcher is None:
                blocked = _reason(
                    "offline_executor_unavailable",
                    "没有注入离线假执行器；未调用模型，运行保持 BLOCKED。",
                    "No offline-fake launcher was injected; no model was called and the run is BLOCKED.",
                )
            elif not planned:
                blocked = _reason(
                    "offline_case_plan_required",
                    "离线假执行需要显式唯一 case_ids；未启动全量运行。",
                    "Offline-fake execution requires explicit unique case_ids; no full run was started.",
                )
            else:
                try:
                    returned = launcher({
                        "run_id": run_id,
                        "config_hash": config_hash,
                        "configuration": deepcopy(fingerprint["configuration"]),
                        "planned": [key.to_dict() for key in planned],
                        "execution_protocol": _protocol_candidate(body, history_ref),
                        "cost_authorization": deepcopy(authorization),
                    })
                    rows = returned.get("outcomes", []) if isinstance(returned, Mapping) else returned
                    for value in rows:
                        outcome = value if isinstance(value, EvaluationOutcome) else EvaluationOutcome.model_validate(value)
                        if outcome.run_id != run_id:
                            raise ValueError("outcome_run_id_mismatch")
                        outcomes.append(outcome)
                    if isinstance(returned, Mapping) and returned.get("blocked_reason"):
                        reason = returned["blocked_reason"]
                        blocked = reason if isinstance(reason, Mapping) else _reason(
                            str(reason), "离线运行被阻塞。", "The offline run is blocked.",
                        )
                    if isinstance(returned, Mapping):
                        incomplete.extend(returned.get("incomplete_reasons", []))
                except Exception as error:  # noqa: BLE001 - offline failures stay typed and secret-free
                    incomplete.append({"code": "offline_outcome_invalid", "type": type(error).__name__})

            record: dict[str, Any] = {
                "schema_version": "043-evaluation-run@1",
                "run_id": run_id,
                "tenant_id": principal.tenant_id,
                "user_id": principal.user_id,
                "created_at": _now(),
                "config_hash": config_hash,
                "run_fingerprint": fingerprint,
                "configuration": deepcopy(fingerprint["configuration"]),
                "execution_protocol": _protocol_candidate(body, history_ref),
                "dataset_id": body["dataset_id"],
                "dataset_version": body["dataset_version"],
                "freeze_manifest_hash": body["freeze_manifest_hash"],
                "arm_ids": list(body["arm_ids"]),
                "attempt_count": body["attempt_count"],
                "comparison_group_id": body["comparison_group_id"],
                "history_manifest_ref": history_ref.get("manifest_ref") if history_ref else None,
                "history_manifest_sha256": history_ref.get("sha256") if history_ref else None,
                "generic_asset_manifest_ref": body.get("generic_asset_manifest_ref"),
                "cost_estimate": deepcopy(body.get("cost_estimate")),
                "cost_authorization": authorization,
                "planned": [key.to_dict() for key in planned],
                "outcomes": [],
                "incomplete_reasons": incomplete,
                "idempotency_request_hash": request_hash,
            }
            if blocked:
                denominator = DenominatorReport.blocked(blocked["code"], planned=planned, recorded=outcomes)
                record["status"] = "BLOCKED"
                record["blocked_reason"] = blocked
            else:
                denominator = reconcile_attempts(planned, outcomes)
                record["status"] = denominator.status
                record["blocked_reason"] = None
                if incomplete and record["status"] == "COMPLETE":
                    record["status"] = "INCOMPLETE"
            record["outcomes"] = [outcome.model_dump(mode="json") for outcome in outcomes]
            record["denominator"] = denominator.to_dict()
            record["rates"] = denominator.rates
            if incomplete and not blocked:
                record["status"] = "INCOMPLETE"
                record["denominator"]["status"] = "INCOMPLETE"
                record["denominator"]["publishable"] = False
                record["rates"] = {name: None for name in denominator.rates}
            run_store.save(record)
            run_store.remember_idempotency(principal.tenant_id, principal.user_id, idem_key, request_hash, run_id)
            if audit is not None:
                audit(request, "evaluation_run_offline", p=principal, target=run_id, detail=record["status"])
            return lang_response(request, _public_run(record), principal, status=202,
                                 headers={"Idempotency-Replayed": "false"})

    def _owned_run(run_id: str, principal) -> dict[str, Any]:
        record = run_store.get(principal.tenant_id, principal.user_id, run_id)
        if record is None:
            return {}
        return record

    @app.get("/api/evaluation-runs/{run_id}")
    async def evaluation_run_detail(run_id: str, request: Request):
        principal = principal_of(request)
        lang = lang_of(request, principal)
        record = _owned_run(run_id, principal)
        if not record:
            _not_found(lang)
        return lang_response(request, _public_run(record), principal)

    @app.get("/api/evaluation-runs/{run_id}/outcomes")
    async def evaluation_run_outcomes(run_id: str, request: Request):
        principal = principal_of(request)
        lang = lang_of(request, principal)
        record = _owned_run(run_id, principal)
        if not record:
            _not_found(lang)
        outcomes = record.get("outcomes", [])
        return lang_response(request, {
            "run_id": run_id,
            "status": record["status"],
            "items": outcomes,
            "count": len(outcomes),
            "planned_attempt_count": len(record.get("planned", [])),
            "recorded_attempt_count": len(outcomes),
            "denominator": record.get("denominator"),
            "rates": record.get("rates"),
            "quality_conclusion": None,
        }, principal)


__all__ = [
    "EvaluationRunStore",
    "IdempotencyConflict",
    "mount_evaluation_api",
    "normalized_case_hash",
    "validate_evaluation_case",
]
