"""Offline integration of two real Provider ABI types and the Session runtime."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from panoptes.agent.harness import HarnessRuntime
from panoptes.agent.session.extensions import ExtensionError
from panoptes.agent.session.runtime import SessionRuntimeAdapter
from panoptes.agent.session.state import TraceRef, WorkingSet
from panoptes.providers.base import ProviderRuntime
from panoptes.providers.manifest import ProviderCapability
from panoptes.providers.security import PROVIDER_REVOCATIONS
from tests.integration.test_session_runtime_adapter import _working_set
from tests.unit.session.test_extension_catalog import _catalog, _legacy, _manifest, _register
from tests.unit.session.test_extension_security import _coverage, _request, _wrapper

pytest.importorskip("openjiuwen")


def _finished_result(wrapper, invocation_id: str):
    event = next(
        item for item in wrapper._events()
        if item["event_type"] == "finished" and item["invocation_id"] == invocation_id
    )
    return event["payload"]["result"]


def _adapter(harness, wrapper, ledger, bootstrap):
    snapshot = _working_set().model_dump(mode="python")
    snapshot["trace_cursor"] = TraceRef.after_planned(
        trace_id="trc_extension",
        run_id="run_extension",
        last_event_id=bootstrap["trace_ref"]["last_event_id"],
        last_seq=bootstrap["trace_ref"]["last_seq"],
    )
    snapshot["budget_ledger"] = ledger.snapshot()
    return SessionRuntimeAdapter(
        harness,
        invocations=wrapper,
        working_set=WorkingSet.model_validate(snapshot),
    )


def test_two_provider_types_and_legacy_capability_share_runtime_and_typed_requests(tmp_path: Path) -> None:
    catalog = _catalog(tools=[_legacy()])
    pair, pair_transport = _register(catalog, ProviderCapability.INTERACTION_MEASUREMENT, "prv_pair")
    quality, quality_transport = _register(catalog, ProviderCapability.VISUAL_QUALITY, "prv_quality")
    wrapper, ledger = _wrapper(tmp_path, catalog)
    harness = HarnessRuntime(SimpleNamespace(
        agent_runtime="openjiuwen", agent_concurrency=1, agent_verify_ssl=False,
    ))
    try:
        bootstrap = wrapper.plan(_request("scan", "extension-bootstrap-0001"))
        adapter = _adapter(harness, wrapper, ledger, bootstrap)
        registered = adapter.harness_tools()
        assert {"scan", pair["capability_id"], quality["capability_id"]} <= set(registered)
        for capability_id in (pair["capability_id"], quality["capability_id"]):
            model_schema = adapter._model_schema(catalog.require(capability_id))
            assert "value" in model_schema["properties"]["arguments"]["required"]
            assert "actual_input_manifest" in model_schema["properties"]["arguments"]["required"]
            assert model_schema["properties"]["arguments"]["additionalProperties"] is False

        for index, capability_id in enumerate(("scan", pair["capability_id"], quality["capability_id"])):
            planned = wrapper.plan(_request(capability_id, f"extension-integration-{index:04d}"))
            if capability_id == "scan":
                terminal = wrapper.execute(planned["invocation_id"])
            else:
                with catalog.bind_invocation(
                    invocation_id=planned["invocation_id"],
                    question_id="q_ext",
                    idempotency_key=planned["idempotency_key"],
                    coverage_intent=_coverage(),
                    investigation_id="inv_test",
                    working_set_revision=planned["working_set_revision"],
                ):
                    terminal = wrapper.execute(planned["invocation_id"])
            assert terminal["execution_status"] == "succeeded"
            expected = 4 if capability_id == "scan" else 5
            assert _finished_result(wrapper, planned["invocation_id"])["value"] == expected
            if capability_id != "scan":
                observed = next(
                    item for item in wrapper._events()
                    if item["event_type"] == "observed" and item["invocation_id"] == planned["invocation_id"]
                )
                coverage = observed["payload"]["coverage_delta"][0]
                assert coverage["method"]["capability_id"] == capability_id
                assert coverage["record_status"] == "committed"
                assert coverage["partition"] == "failed", "synthetic/unknown validity is not successful measured coverage"
                assert len(observed["payload"]["observations"]) == 1

        for transport in (pair_transport, quality_transport):
            assert len(transport.requests) == 1
            request = transport.requests[0]
            assert request["tenant_id"] == "tenant_ext"
            assert request["user_id"] == "user_ext"
            assert request["question_id"] == "q_ext"
            assert request["arguments"]["value"] == 4
            assert request["arguments"]["actual_input_manifest"]["frames"]
            assert request["idempotency_key"].startswith("extension-integration-")
    finally:
        harness.shutdown()


def test_invalid_provider_output_schema_is_an_explicit_failed_invocation(tmp_path: Path) -> None:
    catalog = _catalog()
    manifest = _manifest(ProviderCapability.VISUAL_QUALITY, "prv_bad_schema")
    transport = __import__("tests.unit.session.test_extension_catalog", fromlist=["_Transport"])._Transport(manifest)
    transport.invoke = lambda request, *, cancellation: {"result": {"unexpected": True}}  # type: ignore[method-assign]
    projected = catalog.register_provider(manifest, runtime=ProviderRuntime(manifest, transport))
    wrapper, _ = _wrapper(tmp_path, catalog)
    planned = wrapper.plan(_request(projected["capability_id"]))
    with catalog.bind_invocation(
        invocation_id=planned["invocation_id"],
        question_id="q_ext",
        idempotency_key=planned["idempotency_key"],
        coverage_intent=_coverage(),
        investigation_id="inv_test",
        working_set_revision=planned["working_set_revision"],
    ):
        terminal = wrapper.execute(planned["invocation_id"])
    assert terminal["execution_status"] == "failed"
    assert terminal["execution"]["error"]["code"] in {"provider_output_invalid", "invalid_tool_result"}
    result = _finished_result(wrapper, planned["invocation_id"])
    assert result is None or "error" in result
    observed = next(
        item for item in wrapper._events()
        if item["event_type"] == "observed" and item["invocation_id"] == planned["invocation_id"]
    )
    assert observed["payload"]["coverage_delta"][0]["partition"] == "failed"


def test_emergency_withdrawal_updates_existing_runtime_projection_globally(tmp_path: Path) -> None:
    provider_id = "prv_runtime_withdrawal"
    catalog = _catalog(tools=[_legacy()])
    projected, _ = _register(catalog, ProviderCapability.INTERACTION_MEASUREMENT, provider_id)
    wrapper, ledger = _wrapper(tmp_path, catalog)
    harness = HarnessRuntime(SimpleNamespace(
        agent_runtime="openjiuwen", agent_concurrency=1, agent_verify_ssl=False,
    ))
    try:
        bootstrap = wrapper.plan(_request("scan", "extension-bootstrap-0001"))
        adapter = _adapter(harness, wrapper, ledger, bootstrap)
        assert projected["capability_id"] in adapter.harness_tools()
        catalog.emergency_withdraw(
            provider_id=provider_id,
            reason={"zh": "紧急撤回。", "en": "Emergency withdrawal."},
        )
        remaining = adapter.harness_tools()
        assert projected["capability_id"] not in remaining
        assert "scan" in remaining
        with pytest.raises(ExtensionError) as caught:
            catalog.require(projected["capability_id"])
        assert caught.value.code == "provider_withdrawn"
    finally:
        harness.shutdown()
        PROVIDER_REVOCATIONS.clear(provider_id)
