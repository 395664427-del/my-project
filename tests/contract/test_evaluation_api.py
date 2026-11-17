"""T043 API contracts: deterministic validation, owner isolation and offline-only runs."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from panoptes.eval.investigation.run import build_run_fingerprint, cost_estimate_digest
from panoptes.platform.app import ApiError, _error_response, create_app
from tests.support import platform_settings
from panoptes.platform.evaluation_api import EvaluationRunStore, mount_evaluation_api
from unit.test_eval_session_schema import make_case_payload, make_history_payload, make_history_ref, make_outcome_payload

pytestmark = pytest.mark.contract


def _language(request) -> str:
    return "en" if (request.headers.get("Accept-Language") or "").startswith("en") else "zh"


def _client(*, launcher=None, approval_resolver=None, store=None):
    app = FastAPI()

    @app.exception_handler(ApiError)
    async def handle(request, error):
        return _error_response(error, "req_evaluation_test")

    def principal_of(request):
        return SimpleNamespace(
            tenant_id=request.headers.get("X-Test-Tenant", "tenant_a"),
            user_id=request.headers.get("X-Test-User", "user_a"),
        )

    def lang_response(request, payload, principal, status=200, headers=None):
        return JSONResponse({**payload, "lang": _language(request)}, status_code=status, headers=headers or {})

    mount_evaluation_api(
        app,
        principal_of=principal_of,
        lang_response=lang_response,
        lang_of=lambda request, principal: _language(request),
        api_error=ApiError,
        store=store,
        run_launcher=launcher,
        cost_approval_resolver=approval_resolver,
    )
    return TestClient(app, raise_server_exceptions=False)


def _run_body(**updates):
    body = {
        "dataset_id": "offline-v2-fixture",
        "dataset_version": "043-independent-gt@2",
        "freeze_manifest_hash": "06" * 32,
        "arm_ids": ["unified"],
        "model_profile_id": "offline-model@1",
        "budget_policy_ref": "043-eval-budget@1",
        "attempt_count": 1,
        "comparison_group_id": "controlled",
        "paraphrase_policy_ref": "offline-paraphrase@1",
        "execution_protocol": {"mode": "fresh_independent", "protocol_version": "043-execution-protocol@2"},
        "case_ids": ["case_fresh_1"],
        "execution_mode": "offline_fake",
    }
    body.update(updates)
    return body


def _approval_for_spend(body, **estimate_updates):
    estimate = {
        "attempts": 1,
        "input_tokens": 10,
        "output_tokens": 5,
        "cpu_s": 0.2,
        "media_decode_s": 0.1,
        "wall_s": 1.0,
        "storage_bytes": 100,
        "amount": 0.01,
        "balance": 1.0,
        "currency": "USD",
        "price_input_per_token": 0.000001,
        "price_output_per_token": 0.000002,
        "price_other_calls": 0.0,
    }
    estimate.update(estimate_updates)
    estimate["config_hash"] = build_run_fingerprint(body)["config_hash"]
    estimate["cost_estimate_hash"] = cost_estimate_digest(estimate)
    approval = {
        "approved": True,
        "cost_approval_ref": "offline-approval-1",
        "config_hash": estimate["config_hash"],
        "cost_estimate_hash": estimate["cost_estimate_hash"],
    }
    return estimate, approval


def _spend_body(**updates):
    body = _run_body(spend_required=True, **updates)
    estimate, approval = _approval_for_spend(body)
    body.update({"cost_estimate": estimate, "cost_approval": approval, "cost_approval_ref": approval["cost_approval_ref"]})
    return body


def _fake_outcome(run_id: str) -> dict:
    outcome = make_outcome_payload()
    outcome.update({
        "dataset_id": "offline-v2-fixture",
        "dataset_version": "043-independent-gt@2",
        "run_id": run_id,
        "comparison_group_id": "controlled",
        "certification_profile": "043-certification@2",
        "threshold_set_id": "thresholds-v2",
    })
    outcome["trace_ref"]["run_id"] = run_id
    outcome["execution_protocol"]["protocol_version"] = "043-execution-protocol@2"
    outcome["stability"]["attempt_count"] = 1
    return outcome


def test_case_validate_is_deterministic_and_rejects_platform_gold() -> None:
    client = _client()
    valid = client.post("/api/evaluation-cases:validate", json=make_case_payload())
    assert valid.status_code == 200, valid.text
    payload = valid.json()
    assert payload["valid"] is True
    assert len(payload["normalized_content_hash"]) == 64
    assert payload["model_calls"] == 0
    assert payload["platform_answer_read"] is False
    assert payload["message"]["zh"] and payload["message"]["en"]
    assert payload["dataset_cross_file_validation"]["zh"]
    assert payload["dataset_cross_file_validation"]["en"]

    leaked = make_case_payload()
    leaked["independence"]["platform_report_id"] = "report_self"
    invalid = client.post("/api/evaluation-cases:validate", json=leaked)
    assert invalid.status_code == 200
    assert invalid.json()["valid"] is False
    assert invalid.json()["issues"]
    assert invalid.json()["normalized_content_hash"] != payload["normalized_content_hash"]


def test_offline_fake_run_read_outcomes_and_idempotent_replay() -> None:
    calls = []

    def launcher(run):
        calls.append(run["run_id"])
        return {"outcomes": [_fake_outcome(run["run_id"])]}

    client = _client(launcher=launcher)
    body = _run_body()
    headers = {"Idempotency-Key": "offline-run-key-1"}
    first = client.post("/api/evaluation-runs", json=body, headers=headers)
    assert first.status_code == 202, first.text
    created = first.json()
    assert created["status"] == "COMPLETE"
    assert created["planned_attempt_count"] == created["recorded_attempt_count"] == 1
    assert created["real_model_run"] is False
    assert created["quality_conclusion"] is None
    run_id = created["run_id"]

    replay = client.post("/api/evaluation-runs", json=body, headers=headers)
    assert replay.status_code == 202
    assert replay.json()["run_id"] == run_id
    assert replay.headers["Idempotency-Replayed"] == "true"
    assert calls == [run_id]

    conflict = client.post("/api/evaluation-runs", json=_run_body(attempt_count=2), headers=headers)
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "idempotency_conflict"
    assert conflict.json()["error"]["detail_zh"]
    assert conflict.json()["error"]["detail_en"]

    detail = client.get(f"/api/evaluation-runs/{run_id}")
    assert detail.status_code == 200
    assert detail.json()["run_fingerprint"]["config_hash"] == created["config_hash"]
    outcomes = client.get(f"/api/evaluation-runs/{run_id}/outcomes")
    assert outcomes.status_code == 200
    assert outcomes.json()["count"] == 1
    assert outcomes.json()["items"][0]["execution_protocol"]["accessed_artifact_classes"] == ["raw_media"]
    assert outcomes.json()["rates"]["strict_success_rate"] == 1.0


def test_missing_idempotency_key_and_cross_owner_run_are_safe_and_bilingual() -> None:
    client = _client(launcher=lambda run: {"outcomes": [_fake_outcome(run["run_id"])]})
    missing = client.post("/api/evaluation-runs", json=_run_body(), headers={"Accept-Language": "en"})
    assert missing.status_code == 422
    assert missing.json()["error"]["detail_zh"]
    assert missing.json()["error"]["detail_en"]

    created = client.post("/api/evaluation-runs", json=_run_body(), headers={"Idempotency-Key": "owner-scope-key"})
    run_id = created.json()["run_id"]
    missing_run = client.get("/api/evaluation-runs/eval_does_not_exist")
    other_user = client.get(f"/api/evaluation-runs/{run_id}", headers={"X-Test-User": "user_b"})
    assert missing_run.status_code == other_user.status_code == 404
    assert missing_run.json() == other_user.json()
    assert missing_run.json()["error"]["detail_zh"]
    assert missing_run.json()["error"]["detail_en"]


def test_unknown_price_currency_or_balance_blocks_before_offline_executor() -> None:
    calls = []
    client = _client(launcher=lambda run: calls.append(run) or {"outcomes": []})
    for field, value in (("price_input_per_token", "unknown"), ("currency", "unknown"), ("balance", None)):
        body = _run_body(spend_required=True)
        estimate, approval = _approval_for_spend(body, **{field: value})
        approval["cost_estimate_hash"] = cost_estimate_digest(estimate)
        body.update({"cost_estimate": estimate, "cost_approval": approval, "cost_approval_ref": "offline-approval-1"})
        response = client.post("/api/evaluation-runs", json=body, headers={"Idempotency-Key": f"cost-{field}-key"})
        assert response.status_code == 422, response.text
        assert response.json()["error"]["code"] == "cost_approval_required"
        assert response.json()["error"]["detail_zh"] and response.json()["error"]["detail_en"]
    assert calls == []


def test_approved_real_request_is_blocked_not_a_real_model_run() -> None:
    calls = []
    body = _run_body(execution_mode="real", spend_required=True)
    estimate, approval = _approval_for_spend(body)
    body.update({"cost_estimate": estimate, "cost_approval_ref": "approved-real-ref"})
    client = _client(
        launcher=lambda run: calls.append(run) or {"outcomes": []},
        approval_resolver=lambda ref, **scope: approval if ref == "approved-real-ref" and scope == {
            "tenant_id": "tenant_a", "user_id": "user_a"
        } else None,
    )
    response = client.post("/api/evaluation-runs", json=body, headers={"Idempotency-Key": "approved-real-run"})
    assert response.status_code == 202, response.text
    assert response.json()["status"] == "BLOCKED"
    assert response.json()["blocked_reason"]["code"] == "offline_execution_only"
    assert response.json()["rates"]["strict_success_rate"] is None
    assert calls == []


def test_fresh_no_memory_and_provider_in_controlled_group_are_rejected() -> None:
    client = _client()
    fresh = client.post(
        "/api/evaluation-runs",
        json=_run_body(arm_ids=["no_memory"]),
        headers={"Idempotency-Key": "fresh-no-memory"},
    )
    assert fresh.status_code == 422
    assert fresh.json()["error"]["code"] == "independence_violation"

    provider = client.post(
        "/api/evaluation-runs",
        json=_run_body(arm_ids=["provider_real"]),
        headers={"Idempotency-Key": "provider-controlled"},
    )
    assert provider.status_code == 422
    assert provider.json()["error"]["code"] == "independence_violation"


def test_offline_executor_exception_is_incomplete_with_null_rates() -> None:
    def fail(_run):
        raise RuntimeError("sensitive provider detail must not be persisted")

    client = _client(launcher=fail)
    response = client.post(
        "/api/evaluation-runs",
        json=_run_body(),
        headers={"Idempotency-Key": "offline-failure-key"},
    )
    assert response.status_code == 202, response.text
    assert response.json()["status"] == "INCOMPLETE"
    assert response.json()["rates"]["strict_success_rate"] is None
    assert response.json()["incomplete_reasons"] == [
        {"code": "offline_outcome_invalid", "type": "RuntimeError"}
    ]
    assert "sensitive provider detail" not in response.text


def test_longitudinal_history_loader_is_scoped_and_never_fresh_certified() -> None:
    history = make_history_payload()
    ref = make_history_ref()
    calls = []

    def loader(manifest_ref, **scope):
        calls.append((manifest_ref, scope))
        return history

    app = FastAPI()

    @app.exception_handler(ApiError)
    async def handle(request, error):
        return _error_response(error, "req_evaluation_test")

    def principal_of(request):
        return SimpleNamespace(tenant_id="tenant_history", user_id="user_history")

    def lang_response(request, payload, principal, status=200, headers=None):
        return JSONResponse({**payload, "lang": "zh"}, status_code=status, headers=headers or {})

    mount_evaluation_api(
        app,
        principal_of=principal_of,
        lang_response=lang_response,
        lang_of=lambda request, principal: "zh",
        api_error=ApiError,
        history_manifest_loader=loader,
    )
    client = TestClient(app, raise_server_exceptions=False)
    body = _run_body(
        execution_protocol={"mode": "longitudinal_memory", "protocol_version": "043-execution-protocol@2"},
        history_manifest_ref=ref["manifest_ref"],
        history_manifest_sha256=ref["sha256"],
        history_origin_mode="longitudinal_memory",
    )
    response = client.post("/api/evaluation-runs", json=body, headers={"Idempotency-Key": "history-loader-key"})
    assert response.status_code == 202, response.text
    assert response.json()["status"] == "BLOCKED"
    assert response.json()["blocked_reason"]["code"] == "offline_executor_unavailable"
    assert calls == [(ref["manifest_ref"], {"tenant_id": "tenant_history", "user_id": "user_history"})]
    assert response.json()["execution_protocol"]["mode"] == "longitudinal_memory"
    assert response.json()["execution_protocol"]["history_manifest"]["entries_count"] == 1
    assert response.json()["execution_protocol"]["history_manifest"]["answer_like_entries"] == 0
    assert response.json()["quality_conclusion"] is None


def test_store_cannot_read_another_tenant_even_with_same_run_id() -> None:
    store = EvaluationRunStore()
    client = _client(store=store, launcher=lambda run: {"outcomes": [_fake_outcome(run["run_id"])]})
    created = client.post("/api/evaluation-runs", json=_run_body(), headers={"Idempotency-Key": "tenant-isolation"})
    run_id = created.json()["run_id"]
    response = client.get(
        f"/api/evaluation-runs/{run_id}/outcomes",
        headers={"X-Test-Tenant": "tenant_b", "X-Test-User": "user_a"},
    )
    assert response.status_code == 404
    assert store.get("tenant_b", "user_a", run_id) is None


def test_create_app_mounts_evaluation_endpoints(tmp_path) -> None:
    app = create_app(platform_settings(tmp_path))
    paths = {route.path for route in app.routes}
    assert {
        "/api/evaluation-cases:validate",
        "/api/evaluation-runs",
        "/api/evaluation-runs/{run_id}",
        "/api/evaluation-runs/{run_id}/outcomes",
    } <= paths
