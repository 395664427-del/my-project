"""043 T062 InvestigationSession HTTP contract tests (offline SQLite only)."""
from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from jsonschema import Draft202012Validator, FormatChecker

from panoptes.agent.session.invocation import (
    ExecutionOutcome,
    InvocationError,
    ToolDescriptor,
)
from panoptes.agent.session.service import InvestigationSession, SessionTurnResult
from panoptes.evidence.graph import EvidenceGraph
from panoptes.evidence.store import EvidenceGraphStore
from panoptes.platform.db import Database
from panoptes.platform import repo
from panoptes.platform.investigations_api import mount_investigations_api
from tests.integration import test_session_service as fixtures

OWNER = {"tenant_id": "tenant_test", "user_id": "user_test"}
INV = fixtures.INV
ROOT = Path(__file__).resolve().parents[2]


class _ApiError(Exception):
    def __init__(self, code, status=400, lang="zh", **details):
        super().__init__(code)
        self.code = code
        self.status = status
        self.lang = lang
        self.details = details


class Harness:
    def __init__(self, db: Database, *, tools=(), runner=None):
        self.db = db
        self._seed_media()
        self.services = {}
        self.audits = []
        self.runner = runner or (lambda _context: SessionTurnResult())
        self.tools = tuple(tools)
        self.principal = SimpleNamespace(**OWNER)
        app = FastAPI()
        self.app = app

        def principal_of(request):
            return request.app.state.test_principal

        def lang_of(request, principal):
            del principal
            return "en" if request.headers.get("Accept-Language", "").startswith("en") else "zh"

        def lang_response(request, payload, principal, status=200, headers=None):
            return JSONResponse(
                {**payload, "lang": lang_of(request, principal)},
                status_code=status,
                headers=headers or {},
            )

        def factory(**owner):
            key = (owner["tenant_id"], owner["user_id"])
            if key not in self.services:
                self.services[key] = InvestigationSession(
                    self.db,
                    tenant_id=owner["tenant_id"],
                    user_id=owner["user_id"],
                    tools=self.tools,
                    turn_runner=self.runner,
                    evidence_graph_loader=lambda _ref, owner=owner: _graph_for(owner),
                    config_hash=fixtures.CONFIG_HASH,
                )
            return self.services[key]

        app.state.test_principal = self.principal
        mount_investigations_api(
            app,
            settings=SimpleNamespace(investigation_enabled=True),
            db=db,
            principal_of=principal_of,
            lang_response=lang_response,
            lang_of=lang_of,
            audit=lambda request, action, **kwargs: self.audits.append((action, kwargs)),
            api_error=_ApiError,
            session_factory=factory,
        )
        self.client = TestClient(app)

    @property
    def service(self) -> InvestigationSession:
        return self.services[(OWNER["tenant_id"], OWNER["user_id"])]

    def _seed_media(self):
        with self.db.tx() as cur:
            cur.execute(
                "INSERT INTO tenants (id, name, created_at) VALUES (?,?,?)",
                (OWNER["tenant_id"], "Offline tenant", "2026-11-16T00:00:00Z"),
            )
            cur.execute(
                "INSERT INTO users (id, tenant_id, username, display_name, password_hash,"
                " role, lang, enabled, created_at, token_epoch) VALUES (?,?,?,?,?,?,?,1,?,0)",
                (
                    OWNER["user_id"], OWNER["tenant_id"], "offline", "Offline",
                    "not-a-real-password", "member", "zh", "2026-11-16T00:00:00Z",
                ),
            )
        repo.create_video(
            self.db,
            tenant_id=OWNER["tenant_id"],
            user_id=OWNER["user_id"],
            name="offline-source",
            rel_path="",
            size_bytes=0,
            probe={"duration_s": 4.0},
            video_id="src_test",
            sha256="a" * 64,
        )

    def as_other(self):
        self.app.state.test_principal = SimpleNamespace(
            tenant_id="tenant_other", user_id="user_other",
        )

    def as_owner(self):
        self.app.state.test_principal = self.principal


def _headers(key: str, revision: int | None = None) -> dict[str, str]:
    result = {"Idempotency-Key": key}
    if revision is not None:
        result["If-Match"] = f'"{revision}"'
    return result


def _create_body() -> dict:
    raw = fixtures._create_kwargs()
    result = {}
    for key, value in raw.items():
        if key == "idempotency_key":
            continue
        result[key] = value.model_dump(mode="json") if hasattr(value, "model_dump") else value
    return result


def _create(harness: Harness, key="create-session-0001"):
    response = harness.client.post(
        "/api/investigation-sessions",
        json=_create_body(),
        headers=_headers(key),
    )
    assert response.status_code == 201, response.text
    return response.json()


def _turn_body(revision=2):
    return {
        "task_contract": fixtures._contract(revision=revision).model_dump(mode="json"),
        "expected_working_set_revision": 1,
    }


def _assert_schema(name: str, payload: dict) -> None:
    schema = json.loads(
        (ROOT / f"specs/043-unified-investigation-session/contracts/{name}.schema.json")
        .read_text(encoding="utf-8"),
    )
    errors = list(Draft202012Validator(schema, format_checker=FormatChecker()).iter_errors(payload))
    assert not errors, "; ".join(error.message for error in errors)


def _plan(harness: Harness, capability_id: str, **changes):
    service = harness.service
    current = service.store.current_working_set(INV)
    head = service.store.get_session(INV)
    ledger = service._restore_ledger(current.budget_ledger)
    wrapper = service._wrapper(
        investigation_id=INV,
        trace_id=head["trace_ref"]["trace_id"],
        run_id=head["trace_ref"]["run_id"],
        turn_id=service.get(INV).turn_id,
        ledger=ledger,
    )
    context = SimpleNamespace(working_set=current)
    request = replace(
        fixtures._tool_request(context, f"api.{capability_id}.plan"),
        capability_id=capability_id,
        **changes,
    )
    return wrapper.plan(request), wrapper


def _write_tool(calls):
    def handler(_arguments):
        calls.append(1)
        return ExecutionOutcome()

    return ToolDescriptor(
        capability_id="fixture.write",
        capability_version="1.0.0",
        provider_id="offline.fixture",
        provider_version="1.0.0",
        input_schema={
            "type": "object",
            "required": ["operation"],
            "properties": {"operation": {"type": "string", "minLength": 1}},
            "additionalProperties": False,
        },
        permission="write",
        handler=handler,
    )


def _graph_for(owner) -> EvidenceGraph:
    payload = fixtures.stop_fixtures._evidence_graph().model_dump(mode="json")
    payload.update({
        "evidence_graph_id": "evg_api",
        "investigation_id": INV,
        "tenant_id": owner["tenant_id"],
        "user_id": owner["user_id"],
    })
    payload["observations"][0].update({
        "investigation_id": INV,
        "tenant_id": owner["tenant_id"],
        "user_id": owner["user_id"],
    })
    return EvidenceGraph.model_validate(payload)


def _seed_claim(harness: Harness):
    graph = _graph_for(OWNER)
    EvidenceGraphStore(harness.db, **OWNER).save_graph(graph)


def test_session_lifecycle_schema_idempotency_and_read_projections(tmp_path: Path):
    harness = Harness(Database(tmp_path / "lifecycle.db"))
    created = _create(harness)
    _assert_schema("investigation-session", created)
    assert created["status"] == "created"
    assert created["working_set"]["revision"] == 1

    replay = harness.client.post(
        "/api/investigation-sessions", json=_create_body(), headers=_headers("create-session-0001"),
    )
    assert replay.status_code == 201
    assert replay.json() == created
    changed = _create_body()
    changed["task_contract"]["goal"]["original_text"] = "different"
    conflict = harness.client.post(
        "/api/investigation-sessions", json=changed, headers=_headers("create-session-0001"),
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "idempotency_conflict"

    listed = harness.client.get("/api/investigation-sessions?limit=1&cursor=0")
    assert listed.status_code == 200
    assert [item["investigation_id"] for item in listed.json()["items"]] == [INV]
    detail = harness.client.get(f"/api/investigation-sessions/{INV}")
    assert detail.status_code == 200
    assert detail.headers["etag"] == '"1"'
    _assert_schema("investigation-session", detail.json())
    working = harness.client.get(f"/api/investigation-sessions/{INV}/working-set?revision=1")
    assert working.status_code == 200
    assert working.json()["revision"] == 1

    cancelled = harness.client.post(
        f"/api/investigation-sessions/{INV}/cancel",
        json={},
        headers=_headers("cancel-api-0001", 1),
    )
    assert cancelled.status_code == 202, cancelled.text
    assert cancelled.json()["status"] == "cancelling"
    resumed = harness.client.post(
        f"/api/investigation-sessions/{INV}/resume",
        json={},
        headers=_headers("resume-api-0001", cancelled.json()["working_set_revision"]),
    )
    assert resumed.status_code == 202, resumed.text
    assert resumed.json()["status"] == "queued"
    assert resumed.json()["side_effect_replays"] == 0

    turn_input = _turn_body()
    turn_input["expected_working_set_revision"] = resumed.json()["working_set_revision"]
    turned = harness.client.post(
        f"/api/investigation-sessions/{INV}/turns",
        json=turn_input,
        headers=_headers("turn-api-0001", resumed.json()["working_set_revision"]),
    )
    assert turned.status_code == 202, turned.text
    assert turned.json()["investigation_id"] == INV
    assert turned.json()["working_set_revision"] > 1
    assert set(turned.json()["preprocessing"]) == {
        "status", "stage", "reason", "coverage_observation_ids",
    }
    turn_replay = harness.client.post(
        f"/api/investigation-sessions/{INV}/turns",
        json=turn_input,
        headers=_headers("turn-api-0001", resumed.json()["working_set_revision"]),
    )
    assert turn_replay.status_code == 202
    assert turn_replay.json() == turned.json()

    for suffix in ("evidence-graph", "coverage", "budget", "deliveries"):
        response = harness.client.get(f"/api/investigation-sessions/{INV}/{suffix}")
        assert response.status_code == 200, (suffix, response.text)
    assert set(harness.client.get(f"/api/investigation-sessions/{INV}/coverage").json()[
        "coverage_cube"
    ]["partitions"]) == {"inspected", "measured", "sampled", "indexed", "failed", "unknown"}


def test_write_invocation_requires_per_tool_confirmation_and_replays_safely(tmp_path: Path):
    calls = []
    harness = Harness(Database(tmp_path / "confirmation.db"), tools=(_write_tool(calls),))
    _create(harness)
    planned, wrapper = _plan(harness, "fixture.write", arguments={"operation": "create_report"})
    call_id = planned["invocation_id"]
    assert planned["plan_status"] == "proposed"
    with pytest.raises(InvocationError, match="confirmation_required"):
        wrapper.execute(call_id, current_working_set_revision=1, gap_kind="time")
    assert calls == []

    fetched = harness.client.get(
        f"/api/investigation-sessions/{INV}/tool-invocations/{call_id}?gap_kind=time",
    )
    assert fetched.status_code == 200, fetched.text
    _assert_schema("tool-invocation", fetched.json())
    body = {
        "subject_kind": "tool_invocation",
        "subject_id": call_id,
        "decision": "approved",
        "reason": {"zh": "批准生成报告", "en": "Approve report generation"},
        "expected_working_set_revision": 1,
    }
    confirmed = harness.client.post(
        f"/api/investigation-sessions/{INV}/confirmations",
        json=body,
        headers=_headers("confirm-write-0001", 1),
    )
    assert confirmed.status_code == 200, confirmed.text
    approved = confirmed.json()
    assert approved["plan_status"] == "approved"
    assert approved["execution_status"] == "not_executed"
    assert calls == []
    replay = harness.client.post(
        f"/api/investigation-sessions/{INV}/confirmations",
        json=body,
        headers=_headers("confirm-write-0001", 1),
    )
    assert replay.status_code == 200
    assert replay.json() == approved
    changed = {**body, "reason": {"zh": "不同请求", "en": "Different request"}}
    conflict = harness.client.post(
        f"/api/investigation-sessions/{INV}/confirmations",
        json=changed,
        headers=_headers("confirm-write-0001", 1),
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "idempotency_conflict"

    _events, approved_planned, _gap = harness.service._events(approved["trace_ref"]["trace_id"]), None, None
    approved_planned = next(
        event for event in _events
        if event["event_type"] == "planned" and event["invocation_id"] == approved["invocation_id"]
    )
    execution_wrapper = harness.service._wrapper(
        investigation_id=INV,
        trace_id=approved_planned["trace_id"],
        run_id=approved_planned["run_id"],
        turn_id=approved_planned["turn_id"],
        ledger=harness.service._restore_ledger(
            harness.service.store.current_working_set(INV).budget_ledger,
        ),
    )
    executed = execution_wrapper.execute(
        approved["invocation_id"], current_working_set_revision=2, gap_kind="time",
    )
    assert executed["execution_status"] == "succeeded"
    assert calls == [1]


def test_budget_expansion_is_approved_and_unknown_balance_is_blocked(tmp_path: Path):
    harness = Harness(Database(tmp_path / "budget.db"))
    _create(harness)
    body = {
        "subject_kind": "budget_expansion",
        "subject_id": "exp_api_expansion",
        "decision": "approved",
        "reason": {"zh": "继续必要调查", "en": "Continue the necessary investigation"},
        "expected_working_set_revision": 1,
        "delta": {"model_calls": 5},
    }
    expanded = harness.client.post(
        f"/api/investigation-sessions/{INV}/confirmations",
        json=body,
        headers=_headers("expand-budget-0001", 1),
    )
    assert expanded.status_code == 200, expanded.text
    ledger = expanded.json()
    assert ledger["limits"]["model_calls"]["limit"] == 25
    assert ledger["expansions"][0]["expansion_id"] == "exp_api_expansion"
    assert ledger["expansions"][0]["approved_by"] == OWNER["user_id"]
    replay = harness.client.post(
        f"/api/investigation-sessions/{INV}/confirmations",
        json=body,
        headers=_headers("expand-budget-0001", 1),
    )
    assert replay.status_code == 200
    assert replay.json() == ledger

    service = harness.service
    current = service.store.current_working_set(INV)
    unknown = service._restore_ledger(current.budget_ledger)
    dimensions = tuple(unknown._project_limits())
    unknown._entries = [{
        "entry_id": "cost_unknown",
        "tool_invocation_id": "call_unknown",
        "trace_event_id": "evt_unknown",
        "kind": "tool",
        "capability_id": "fixture.unknown",
        "model_profile_id": None,
        "prompt_version": None,
        "usage": {name: None for name in dimensions},
        "unknown_dimensions": list(dimensions),
        "recorded_at": current.as_of.isoformat(),
    }]
    unknown._recompute()
    unknown.revision += 1
    candidate = current.next_revision(budget_ledger=unknown.snapshot())
    current = service.store.append_working_set(candidate, expected_parent_revision=current.revision)
    assert current.budget_ledger["balance_state"] == "unknown"
    blocked_body = {**body, "expected_working_set_revision": current.revision}
    blocked = harness.client.post(
        f"/api/investigation-sessions/{INV}/confirmations",
        json=blocked_body,
        headers=_headers("expand-unknown-0001", current.revision),
    )
    assert blocked.status_code == 422
    assert blocked.json()["error"]["code"] == "cost_approval_required"
    assert service.store.get_session(INV)["working_set_revision"] == current.revision


def test_overspend_turn_is_blocked_before_provider(tmp_path: Path):
    calls = []

    def runner(context):
        request = replace(
            fixtures._tool_request(context, "api.overspend.plan"),
            capability_id="fixture.spend",
            permission="spend",
            estimated_usage=fixtures._usage(model_calls=1),
            money={"amount": 1.0, "currency": "USD"},
            spend_policy={
                "policy_ref": "offline.spend@1",
                "threshold_amount": 10.0,
                "estimated_amount": 1.0,
                "currency": "USD",
                "balance_state": "known",
                "approval_ref": None,
                "approval_kind": None,
            },
        )
        context.invocations.plan(request)
        return SessionTurnResult()

    descriptor = ToolDescriptor(
        capability_id="fixture.spend",
        capability_version="1.0.0",
        provider_id="offline.fixture",
        provider_version="1.0.0",
        input_schema={
            "type": "object",
            "required": ["window"],
            "properties": {"window": {"type": "string"}},
            "additionalProperties": False,
        },
        permission="spend",
        handler=lambda _args: calls.append(1) or ExecutionOutcome(),
    )
    harness = Harness(Database(tmp_path / "overspend.db"), tools=(descriptor,), runner=runner)
    body = _create_body()
    body["task_contract"]["budget_limits"]["model_calls"] = 0
    created = harness.client.post(
        "/api/investigation-sessions", json=body, headers=_headers("create-overspend-0001"),
    )
    assert created.status_code == 201, created.text
    response = harness.client.post(
        f"/api/investigation-sessions/{INV}/turns",
        json=_turn_body(),
        headers=_headers("turn-overspend-0001", 1),
    )
    assert response.status_code == 429, response.text
    assert response.json()["error"]["code"] == "budget_exceeded"
    assert calls == []


def test_claim_revision_appends_evidence_reopens_question_and_is_idempotent(tmp_path: Path):
    harness = Harness(Database(tmp_path / "claims.db"))
    _create(harness)
    _seed_claim(harness)
    body = {
        "claim_key": "clk_case",
        "expected_claim_revision": 1,
        "statement": {"zh": "原结论不受支持", "en": "The previous claim is unsupported"},
        "status": "unreviewed",
        "lifecycle_state": "active",
        "basis_evidence_ids": ["obs_1"],
        "reason": {"zh": "人工复核不支持", "en": "Human review does not support it"},
        "reviewer": {"kind": "human", "reviewer_id": "spoofed", "version": "1"},
    }
    corrected = harness.client.post(
        f"/api/investigation-sessions/{INV}/claim-revisions",
        json=body,
        headers=_headers("claim-correction-0001", 1),
    )
    assert corrected.status_code == 201, corrected.text
    claim = corrected.json()
    assert claim["revision"] == 2
    assert claim["body_eligible"] is False
    assert claim["correction"]["basis_evidence_ids"] == ["obs_1"]
    assert claim["correction"]["reviewer"]["reviewer_id"] == OWNER["user_id"]
    replay = harness.client.post(
        f"/api/investigation-sessions/{INV}/claim-revisions",
        json=body,
        headers=_headers("claim-correction-0001", 1),
    )
    assert replay.status_code == 201
    assert replay.json() == claim
    graph = harness.client.get(f"/api/investigation-sessions/{INV}/evidence-graph")
    assert graph.status_code == 200
    assert graph.json()["head_claim_ids"] == [claim["claim_id"]]
    verifications = graph.json()["verifications"]
    matching = [item for item in verifications if item["claim_id"] == claim["claim_id"]]
    assert len(matching) == 1
    verification = matching[0]
    assert verification["claim_id"] == claim["claim_id"]
    assert verification["aspects"][0]["reopen_question_ids"] == ["q_root"]
    assert verification["content"]["execution_status"] == "not_performed"
    assert verification["content"]["limitations"][0]["zh"]
    assert verification["content"]["limitations"][0]["en"]
    working = harness.client.get(f"/api/investigation-sessions/{INV}/working-set")
    assert working.json()["question_graph"]["questions"][0]["status"] == "investigating"

    no_evidence = harness.client.post(
        f"/api/investigation-sessions/{INV}/claim-revisions",
        json={**body, "basis_evidence_ids": [], "expected_claim_revision": 2},
        headers=_headers("claim-no-evidence-0001", 2),
    )
    assert no_evidence.status_code == 422
    assert no_evidence.json()["error"]["code"] == "correction_evidence_required"


@pytest.mark.parametrize("suffix", ["", "/working-set", "/evidence-graph", "/coverage", "/budget", "/deliveries"])
def test_cross_owner_and_missing_resources_have_identical_404(tmp_path: Path, suffix: str):
    harness = Harness(Database(tmp_path / f"isolation-{suffix.replace('/', '_') or 'detail'}.db"))
    _create(harness)
    harness.as_other()
    url = f"/api/investigation-sessions/{INV}{suffix}"
    cross = harness.client.get(url, headers={"X-Request-Id": "req_same"})
    missing = harness.client.get(
        f"/api/investigation-sessions/inv_missing{suffix}", headers={"X-Request-Id": "req_same"},
    )
    assert cross.status_code == missing.status_code == 404
    assert cross.json() == missing.json()
    error = cross.json()["error"]
    assert error["message"] == {"zh": "资源不存在", "en": "Resource not found"}
    assert error["details"] == {
        "field_errors": [],
        "question_ids": [],
        "capability_gaps": [],
        "alternatives": [],
        "expected_revision": None,
        "actual_revision": None,
    }


def test_create_source_refs_enforce_owner_and_hide_existence(tmp_path: Path):
    harness = Harness(Database(tmp_path / "source-isolation.db"))
    harness.as_other()
    responses = []
    for source_id in ("src_test", "src_missing"):
        body = _create_body()
        body["investigation_id"] = f"inv_{source_id}"
        body["task_contract"]["investigation_id"] = f"inv_{source_id}"
        body["question_graph"]["investigation_id"] = f"inv_{source_id}"
        body["source_refs"][0]["source_id"] = source_id
        body["task_contract"]["scope"]["source_ids"] = [source_id]
        response = harness.client.post(
            "/api/investigation-sessions",
            json=body,
            headers=_headers(f"create-{source_id}-0001"),
        )
        assert response.status_code == 404, response.text
        responses.append(response.json())
    assert responses[0] == responses[1]


def test_headers_bilingual_errors_and_internal_secret_never_leak(tmp_path: Path):
    secret = "sk-test-never-return-this"
    harness = Harness(
        Database(tmp_path / "errors.db"),
        runner=lambda _context: (_ for _ in ()).throw(RuntimeError(secret)),
    )
    missing_key = harness.client.post("/api/investigation-sessions", json=_create_body())
    assert missing_key.status_code == 422
    assert missing_key.json()["error"]["code"] == "idempotency_key_required"
    assert set(missing_key.json()["error"]["message"]) == {"zh", "en"}
    invalid_json = harness.client.post(
        "/api/investigation-sessions",
        content="{not-json",
        headers={**_headers("create-invalid-json-0001"), "Content-Type": "application/json"},
    )
    assert invalid_json.status_code == 400
    assert invalid_json.json()["error"]["code"] == "invalid_json"
    wrong_type = harness.client.post(
        "/api/investigation-sessions",
        content="{}",
        headers={**_headers("create-wrong-type-0001"), "Content-Type": "text/plain"},
    )
    assert wrong_type.status_code == 400
    assert wrong_type.json()["error"]["code"] == "invalid_json"
    _create(harness)
    no_match = harness.client.post(
        f"/api/investigation-sessions/{INV}/turns",
        json=_turn_body(),
        headers={"Idempotency-Key": "turn-no-match-0001"},
    )
    assert no_match.status_code == 422
    assert no_match.json()["error"]["details"]["field_errors"] == [
        {"path": "If-Match", "code": "required"},
    ]
    failed = harness.client.post(
        f"/api/investigation-sessions/{INV}/turns",
        json=_turn_body(),
        headers=_headers("turn-secret-error-0001", 1),
    )
    assert failed.status_code == 500
    assert failed.json()["error"]["code"] == "internal_error"
    assert secret not in failed.text
    assert set(failed.json()["error"]["message"]) == {"zh", "en"}
