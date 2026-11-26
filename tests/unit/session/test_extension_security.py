"""Security, cancellation, withdrawal and confirmation at the extension boundary."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from panoptes.agent.session.budget import DIMENSIONS, BudgetLedger
from panoptes.agent.session.extensions import ExtensionError
from panoptes.agent.session.invocation import PlanRequest, ToolInvocationWrapper
from panoptes.agent.session.runtime import SessionRuntimeAdapter  # noqa: F401  (import smoke for adapter wiring)
from panoptes.providers.base import ProviderRuntime
from panoptes.providers.builtin import offline_fake_arguments
from panoptes.providers.manifest import ProviderCapability
from panoptes.providers.security import PROVIDER_REVOCATIONS, SecurityError
from panoptes.platform.db import Database
from tests.unit.session.test_extension_catalog import (
    _Transport,
    _catalog,
    _manifest,
    _register,
    _schema,
)


def _usage() -> dict:
    return {**{name: 0 for name in DIMENSIONS}, "unknown_dimensions": []}


def _coverage() -> dict:
    return {
        "question_id": "q_ext",
        "partition": "sampled",
        "window": {"t_start": 0.0, "t_end": 1.0, "timebase_id": "tb_ext", "timebase_version": "pts-v1"},
        "roi": {
            "kind": "full_frame", "coordinate_space": "not_applicable", "bbox": None, "polygon": None,
            "frame_width": 640, "frame_height": 480, "srid": None,
            "target_entity_ids": [], "target_tracklet_ids": [],
        },
        "modality": "visual", "max_gap_target_s": 1.0,
        "semantic_required": False, "measurement_required": False,
    }


def _request(capability_id: str, key: str = "extension-request-0001") -> PlanRequest:
    capability = next((item for item in ProviderCapability if item.capability_id == capability_id), None)
    arguments = offline_fake_arguments(capability) if capability is not None else {}
    arguments["value"] = 4
    return PlanRequest(
        working_set_revision=1,
        question_id="q_ext",
        capability_id=capability_id,
        arguments=arguments,
        why={"zh": "需要 Provider 的真实测量。", "en": "A real provider measurement is required."},
        expected_evidence_gain={"zh": "获得 typed 输出。", "en": "Obtain typed output."},
        gap_kind="measurement",
        estimated_usage=_usage(),
        estimated_budget_left=_usage(),
        coverage_intent=_coverage(),
        idempotency_key=key,
    )


def _wrapper(tmp_path: Path, catalog):
    ledger = BudgetLedger("inv_test", limits={name: 1000 for name in DIMENSIONS})
    wrapper = ToolInvocationWrapper(
        Database(tmp_path / "extension.db"),
        tenant_id="tenant_ext",
        user_id="user_ext",
        trace_id="trc_extension",
        run_id="run_extension",
        turn_id="turn_extension",
        investigation_id="inv_test",
        tools=catalog.descriptors(),
        config_hash="cfg_extension",
        ledger=ledger,
    )
    return wrapper, ledger


def _bind(catalog, invocation_id: str):
    return catalog.bind_invocation(
        invocation_id=invocation_id,
        question_id="q_ext",
        idempotency_key="extension-request-0001",
        coverage_intent=_coverage(),
        investigation_id="inv_test",
        working_set_revision=1,
    )


def test_write_provider_requires_confirmation_for_that_specific_tool(tmp_path: Path) -> None:
    catalog = _catalog()
    manifest = _manifest(ProviderCapability.INTERACTION_MEASUREMENT, "prv_write")
    payload = manifest.to_dict()
    payload["tool_card"]["permission"] = "write"
    payload["security"]["permissions"] = sorted(set(payload["security"]["permissions"]) | {"external_side_effect"})
    manifest = type(manifest).model_validate(payload)
    transport = _Transport(manifest)
    projected = catalog.register_provider(manifest, runtime=ProviderRuntime(manifest, transport))
    assert projected["tool_card"]["permission"] == "write"
    wrapper, _ = _wrapper(tmp_path, catalog)
    pending = wrapper.plan(_request(projected["capability_id"]))
    assert pending["confirmation"]["required"] is True
    assert pending["execution_status"] == "not_executed"
    with pytest.raises(Exception, match="confirmation_required"):
        wrapper.execute(pending["invocation_id"])
    assert transport.requests == []

    approved = wrapper.confirm(
        pending["invocation_id"],
        approval={
            "ref": "approval_extension_0001", "kind": "user", "config_hash": "cfg_extension",
            "approved_by": "user_ext", "approved_at": "2026-11-17T00:00:00Z",
        },
        expected_working_set_revision=1,
    )
    with catalog.bind_invocation(
        invocation_id=approved["invocation_id"],
        question_id="q_ext",
        idempotency_key=approved["idempotency_key"],
        coverage_intent=_coverage(),
        investigation_id="inv_test",
        working_set_revision=approved["working_set_revision"],
    ):
        terminal = wrapper.execute(approved["invocation_id"])
    assert terminal["execution_status"] == "succeeded"
    assert len(transport.requests) == 1


def test_unknown_provider_usage_is_null_and_execution_lease_prevents_duplicate_side_effects(tmp_path: Path) -> None:
    catalog = _catalog()
    projected, transport = _register(catalog, ProviderCapability.INTERACTION_MEASUREMENT, "prv_unknown_usage")
    transport.unknown_usage = True
    wrapper, ledger = _wrapper(tmp_path, catalog)
    planned = wrapper.plan(_request(projected["capability_id"]))
    with _bind(catalog, planned["invocation_id"]):
        terminal = wrapper.execute(planned["invocation_id"])
        replay = wrapper.execute(planned["invocation_id"])
    assert terminal["execution_status"] == replay["execution_status"] == "succeeded"
    assert len(transport.requests) == 1
    finished = next(
        event for event in wrapper._events()
        if event["event_type"] == "finished" and event["invocation_id"] == planned["invocation_id"]
    )
    cost = finished["payload"]["actual_cost"]
    assert set(cost["totals"]["unknown_dimensions"]) == set(DIMENSIONS)
    assert all(cost["totals"][name] is None for name in DIMENSIONS)
    ledger.consume_trace_event(next(
        event for event in wrapper._events()
        if event["event_type"] == "finished" and event["invocation_id"] == planned["invocation_id"]
    ))
    snapshot = ledger.snapshot()
    assert snapshot["balance_state"] == "unknown"
    assert all(snapshot["limits"][name]["used"] is None for name in DIMENSIONS)


def test_media_decode_cost_is_split_without_double_counting_wall_time(tmp_path: Path) -> None:
    catalog = _catalog()
    projected, transport = _register(catalog, ProviderCapability.INTERACTION_MEASUREMENT, "prv_decode_cost")
    transport.media_decode_s = 0.0004
    transport.wall_s = 0.001
    wrapper, _ = _wrapper(tmp_path, catalog)
    planned = wrapper.plan(_request(projected["capability_id"]))
    with _bind(catalog, planned["invocation_id"]):
        terminal = wrapper.execute(planned["invocation_id"])
    assert terminal["execution_status"] == "succeeded"
    finished = next(
        event for event in wrapper._events()
        if event["event_type"] == "finished" and event["invocation_id"] == planned["invocation_id"]
    )
    actual = finished["payload"]["actual_cost"]
    assert actual["totals"]["unknown_dimensions"] == ["cpu_s"]
    assert actual["totals"]["wall_s"] == pytest.approx(0.001)
    assert actual["totals"]["decoded_frames"] == 2
    entries = actual["entries"]
    assert len(entries) == 2
    decode = next(entry for entry in entries if entry["kind"] == "media_decode")
    tool = next(entry for entry in entries if entry["kind"] == "tool")
    assert decode["usage"]["wall_s"] == pytest.approx(0.0004)
    assert tool["usage"]["wall_s"] == pytest.approx(0.0006)

def test_cancelled_provider_result_is_audit_only_and_emergency_withdrawal_is_global(tmp_path: Path) -> None:
    provider_id = "prv_emergency_global"
    catalog = _catalog()
    projected, transport = _register(catalog, ProviderCapability.VISUAL_QUALITY, provider_id)
    other = _catalog()
    other_manifest = _manifest(ProviderCapability.VISUAL_QUALITY, provider_id)
    other.register_provider(other_manifest, runtime=ProviderRuntime(other_manifest, _Transport(other_manifest)))
    wrapper, _ = _wrapper(tmp_path, catalog)
    planned = wrapper.plan(_request(projected["capability_id"]))
    original = transport.invoke

    def cancel_then_return(request, *, cancellation):
        wrapper.cancel(planned["invocation_id"], current_working_set_revision=1)
        return original(request, cancellation=cancellation)

    transport.invoke = cancel_then_return  # type: ignore[method-assign]
    try:
        with _bind(catalog, planned["invocation_id"]):
            late = wrapper.execute(planned["invocation_id"])
        assert late["execution_status"] == "late_rejected"
        assert late["execution"]["coverage_observation_ids"] == []

        withdrawn = catalog.emergency_withdraw(
            provider_id=provider_id,
            version="1.0.0",
            reason={"zh": "发现供应链风险，立即全局撤回。", "en": "Supply-chain risk found; withdraw globally now."},
        )
        assert withdrawn["status"] == "withdrawn"
        for current in (catalog, other):
            with pytest.raises(ExtensionError) as caught:
                current.require(projected["capability_id"])
            assert caught.value.code == "provider_withdrawn"
            assert projected["capability_id"] not in {item.capability_id for item in current.descriptors()}
    finally:
        PROVIDER_REVOCATIONS.clear(provider_id)


def test_licensed_sandbox_load_failure_is_honest_bilingual_and_not_executable() -> None:
    def denied(*args, **kwargs):
        raise SecurityError("sandbox_load_failed")

    catalog = _catalog(loader=denied)
    manifest = _manifest(ProviderCapability.INTERACTION_MEASUREMENT, "prv_sandbox_failure")
    projected = catalog.register_provider(manifest)
    assert projected["status"] == "load_failed"
    assert projected["health"] == "unavailable"
    assert projected["error"]["code"] == "licensed_sandbox_load_failed"
    assert projected["error"]["detail_zh"] and projected["error"]["detail_en"]
    assert projected["capability_id"] not in {item.capability_id for item in catalog.descriptors()}
    with pytest.raises(ExtensionError) as caught:
        catalog.require(projected["capability_id"])
    assert caught.value.code == "licensed_sandbox_load_failed"
    assert "denied" not in json.dumps(caught.value.as_dict(), ensure_ascii=False)


def test_missing_and_foreign_scope_manifest_have_the_same_safe_error() -> None:
    catalog = _catalog()
    projected, _ = _register(catalog, ProviderCapability.VISUAL_QUALITY, "prv_scoped")
    foreign = _catalog()
    errors = []
    for capability_id in (projected["capability_id"], "not.present"):
        with pytest.raises(ExtensionError) as caught:
            foreign.provider_manifest(capability_id)
        errors.append(caught.value.as_dict())
    assert errors[0] == errors[1]
    assert errors[0]["code"] == "capability_not_found"
    assert errors[0]["detail_zh"] and errors[0]["detail_en"]
