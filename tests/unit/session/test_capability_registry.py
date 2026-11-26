"""043 T138: one capability directory and read-only UI/CLI projections.

All provider transports in this module are deterministic offline test doubles for
registration/projection only.  No test invokes a model or claims a real-provider
quality result.
"""
from __future__ import annotations

import copy
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from panoptes.agent.session.invocation import ExecutionOutcome, ToolDescriptor
from panoptes.capabilities.catalog import (
    build_catalog,
    build_cli_projection,
    build_ui_projection,
)
from panoptes.capabilities.registry import (
    CapabilityDirectory,
    build_capability_directory,
    build_registry,
)
from panoptes.knowledge.packs import KnowledgePackError, KnowledgePackRegistry
from panoptes.platform.config import PlatformSettings
from panoptes.providers.base import CapabilityGapError, ProviderRegistry, ProviderRuntime
from panoptes.providers.manifest import ProviderCapability, make_sidecar_manifest
from tests.unit.session.test_knowledge_pack import valid_payload

REPO = Path(__file__).resolve().parents[3]
ARCHITECTURE_SCRIPT = REPO / "scripts" / "check_session_architecture.py"
ARCHITECTURE_BASELINE = (
    REPO / "specs" / "043-unified-investigation-session" / "contracts" / "architecture-baseline.json"
)
SCHEMA = "https://json-schema.org/draft/2020-12/schema"

pytestmark = pytest.mark.unit


def _schema(name: str = "value") -> dict[str, Any]:
    return {
        "$schema": SCHEMA,
        "type": "object",
        "required": [name],
        "properties": {name: {"type": "number"}},
        "additionalProperties": False,
    }


def _legacy(capability_id: str = "scan") -> ToolDescriptor:
    return ToolDescriptor(
        capability_id=capability_id,
        capability_version="1.0.0",
        provider_id=f"builtin.legacy.{capability_id}",
        provider_version="1.0.0",
        input_schema=_schema(),
        output_schema=_schema(),
        handler=lambda args: ExecutionOutcome(result={"value": args["value"]}),
    )


def _manifest(
    kind: ProviderCapability = ProviderCapability.INTERACTION_MEASUREMENT,
    provider_id: str = "prv_pair",
    *,
    status: str = "evaluation_only",
    health_status: str = "ready",
):
    return make_sidecar_manifest(
        kind,
        provider_id=provider_id,
        version="2.3.4",
        artifact_ref=f"sidecar/{provider_id}",
        digest="sha256:" + "a" * 64,
        status=status,
        health_status=health_status,
    )


class _Transport:
    """Registration-only transport; projection tests must never call invoke."""

    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []

    def invoke(self, request, *, cancellation):
        self.requests.append(dict(request))
        raise AssertionError("a read projection must not execute a Provider")

    def health(self):
        return {"status": "ready", "reason_code": None}

    def cancel(self, *args):
        return None


def _directory(
    *,
    tenant_id: str = "tenant_a",
    user_id: str = "user_a",
    purpose: str = "evaluation",
    legacy=(),
    provider_registry: ProviderRegistry | None = None,
) -> CapabilityDirectory:
    return CapabilityDirectory(
        tenant_id=tenant_id,
        user_id=user_id,
        purpose=purpose,
        legacy=legacy,
        provider_registry=provider_registry,
        knowledge_registry=KnowledgePackRegistry(),
    )


def _register_provider(directory: CapabilityDirectory, manifest=None):
    manifest = manifest or _manifest()
    transport = _Transport()
    runtime = ProviderRuntime(manifest, transport)
    projected = directory.register_provider(manifest, runtime=runtime)
    return projected, runtime, transport


def _architecture_gate():
    spec = importlib.util.spec_from_file_location(
        "capability_registry_architecture_gate", ARCHITECTURE_SCRIPT,
    )
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_provider_manifest_drives_schema_card_and_ui_cli_from_one_capability_id() -> None:
    directory = _directory()
    manifest = _manifest()
    projected, _runtime, transport = _register_provider(directory, manifest)

    assert projected["capability_id"] == manifest.capability_id
    assert projected["provider_id"] == projected["provider"]["provider_id"] == manifest.provider_id
    assert projected["provider_version"] == projected["capability_version"] == "2.3.4"
    assert projected["typed_schema"] == manifest.input_schema
    assert projected["input_schema"] == manifest.input_schema
    assert projected["output_schema"] == manifest.output_schema
    assert projected["tool_card"] == manifest.tool_card()
    assert projected["provider"]["manifest"]["tool_card"] == projected["tool_card"]
    assert projected["provider"]["manifest"]["provider_id"] == manifest.provider_id
    assert projected["ui"]["typed_schema"] == projected["typed_schema"]
    assert projected["ui"]["tool_card"] == projected["tool_card"]
    assert projected["ui"]["label"] == projected["tool_card"]["i18n"]
    assert projected["cli"]["input_schema"] == projected["input_schema"]
    assert projected["cli"]["output_schema"] == projected["output_schema"]
    assert build_ui_projection(directory, manifest.capability_id) == projected["ui"]
    assert build_cli_projection(directory, manifest.capability_id) == projected["cli"]
    assert transport.requests == []


def test_projection_is_detached_and_cannot_change_execution_or_public_manifest() -> None:
    directory = _directory()
    projected, runtime, transport = _register_provider(directory)
    capability_id = projected["capability_id"]
    before = copy.deepcopy(projected)

    projected["input_schema"]["required"].append("projection_injection")
    projected["tool_card"]["i18n"]["zh"] = "篡改"
    projected["ui"]["requires_confirmation"] = True
    projected["provider"]["manifest"]["status"] = "active"

    assert directory.projection(capability_id) == before
    assert directory.provider_manifest(capability_id)["tool_card"] == before["tool_card"]
    assert directory.resolve_provider(capability_id) is runtime
    assert runtime.manifest.status == "evaluation_only"
    assert transport.requests == []


def test_unknown_and_unavailable_capabilities_return_structured_bilingual_reasons() -> None:
    directory = _directory(purpose="production")
    unknown = directory.projection("video.unknown.capability")
    assert unknown["available"] is False
    assert unknown["executable"] is False
    assert unknown["error"]["code"] == "capability_not_found"
    assert unknown["error"]["detail_zh"]
    assert unknown["error"]["detail_en"]
    assert unknown["ui"]["disabled"] is True
    assert unknown["typed_schema"] is None
    assert unknown["tool_card"] is None

    # An evaluation-only declaration is visible as a gap in production, never as
    # an active algorithm or as a negative content result.
    manifest = _manifest(status="evaluation_only")
    runtime = ProviderRuntime(manifest, _Transport())
    unavailable = directory.register_provider(manifest, runtime=runtime)
    assert unavailable["available"] is False
    assert unavailable["error"]["code"] == "provider_not_active"
    assert unavailable["error"]["detail_zh"]
    assert unavailable["error"]["detail_en"]
    assert unavailable["status"] == "evaluation_only"
    assert unavailable["ui"]["unavailable_reason"]["zh"]
    assert unavailable["ui"]["unavailable_reason"]["en"]
    with pytest.raises(CapabilityGapError) as caught:
        directory.resolve_provider(manifest.capability_id)
    assert caught.value.gap.code == "provider_not_active"

    missing_runtime = _directory(purpose="evaluation")
    declared = _manifest(provider_id="prv_without_runtime")
    unavailable = missing_runtime.register_provider(declared)
    assert unavailable["available"] is False
    assert unavailable["error"]["code"] == "provider_unavailable"
    assert unavailable["error"]["detail_zh"] and unavailable["error"]["detail_en"]


def test_legacy_registries_are_adapters_not_competing_manifest_sources() -> None:
    legacy = _legacy()
    directory = _directory(legacy=[legacy])
    projected = directory.projection("scan")
    assert projected["extension_kind"] == "legacy"
    assert projected["adapter"] == "session_tool_descriptor"
    assert projected["provider"]["manifest"] is None
    assert projected["typed_schema"] == legacy.input_schema
    assert projected["tool_card"]["capability_id"] == "scan"
    assert directory.legacy_descriptors() == (legacy,)

    old = build_registry(PlatformSettings())
    assert old.get("retrieval.lexical.text") is not None
    adapted = old.as_directory(tenant_id="tenant_a", user_id="user_a")
    old_projection = adapted.projection("retrieval.lexical.text")
    assert old_projection["extension_kind"] == "legacy"
    assert old_projection["adapter"] == "011_capability_descriptor"
    assert old_projection["input_schema"]["x-adapter"] == "011-capability-descriptor"
    assert old_projection["display_name"] == old.get("retrieval.lexical.text").display_name.model_dump()

    built = build_capability_directory(
        PlatformSettings(), tenant_id="tenant_a", user_id="user_a",
    )
    assert built.projection("retrieval.lexical.text")["capability_id"] == "retrieval.lexical.text"


def test_bilingual_scope_version_cost_and_confirmation_are_complete() -> None:
    manifest = _manifest()
    payload = manifest.to_dict()
    payload["tool_card"]["permission"] = "write"
    manifest = type(manifest).model_validate(payload)
    directory = _directory(tenant_id="tenant_scope", user_id="user_scope")
    projected, _runtime, _transport = _register_provider(directory, manifest)

    assert projected["display_name"]["zh"] and projected["display_name"]["en"]
    assert projected["ui"]["label"] == projected["display_name"]
    assert projected["ui"]["text"] == projected["display_name"]["zh"]
    assert directory.projection(manifest.capability_id, lang="en")["ui"]["text"] == projected["display_name"]["en"]
    assert projected["scope"] == {
        "tenant_id": "tenant_scope",
        "user_id": "user_scope",
        "configuration": "tenant",
        "content": "tenant_user",
    }
    assert projected["provider"]["manifest"]["isolation"]["configuration_scope"] == "tenant"
    assert projected["cost"] == payload["tool_card"]["cost"]
    assert projected["permission"] == "write"
    assert projected["confirmation"]["required"] is True
    assert projected["confirmation"]["reason_code"] == "write_confirmation_required"
    assert projected["ui"]["requires_confirmation"] is True
    assert projected["cli"]["confirmation"] == projected["confirmation"]

    other_tenant = _directory(
        tenant_id="tenant_b",
        user_id="user_b",
        provider_registry=directory.provider_registry,
    )
    isolated = other_tenant.projection(manifest.capability_id)
    assert isolated["error"]["code"] == "capability_not_found"


def test_catalog_and_knowledge_pack_use_the_same_projection_without_tool_sequence() -> None:
    tools = [_legacy(name) for name in ("scan", "focus", "track", "measure")]
    directory = _directory(legacy=tools)
    registered = directory.register_knowledge_pack(valid_payload())
    assert registered["declarative_only"] is True
    assert not ({"executor", "ops", "fixed_steps", "tool_sequence"} & set(registered))
    for item in registered["capabilities"]:
        assert item["projection"] == directory.projection(item["capability_id"])

    projected, _runtime, _transport = _register_provider(directory)
    catalog = build_catalog(directory)
    assert catalog["items"] == directory.projections()
    assert catalog["ui"] == [item["ui"] for item in catalog["items"]]
    assert catalog["cli"] == [item["cli"] for item in catalog["items"]]
    assert catalog["coverage"]["total"] == len(catalog["items"])
    assert projected["capability_id"] in {item["capability_id"] for item in catalog["items"]}

    invalid = valid_payload()
    invalid["capabilities"].append({"capability_id": "new_algorithm_without_provider"})
    with pytest.raises(KnowledgePackError) as caught:
        directory.register_knowledge_pack(invalid)
    assert caught.value.code == "pack_no_implementation"
    assert caught.value.detail_zh and caught.value.detail_en


def test_consecutive_knowledge_and_two_provider_capabilities_have_zero_ast_growth() -> None:
    tools = [_legacy(name) for name in ("scan", "focus", "track", "measure")]
    directory = _directory(legacy=tools)
    gate = _architecture_gate()
    symbols = copy.deepcopy(json.loads(ARCHITECTURE_BASELINE.read_text(encoding="utf-8"))["fingerprint_symbols"])
    symbols["src/panoptes/agent/session/runtime.py"] = [
        "SessionRuntimeAdapter.run",
        "SessionRuntimeAdapter.harness_tools",
        "SessionRuntimeAdapter._make_harness_tool",
    ]
    before = gate.fingerprint_sources(REPO, symbols)
    before_combined = gate.combined_fingerprint(before)

    directory.register_knowledge_pack(valid_payload())
    _register_provider(
        directory,
        _manifest(ProviderCapability.INTERACTION_MEASUREMENT, "prv_pair_growth"),
    )
    _register_provider(
        directory,
        _manifest(ProviderCapability.VISUAL_QUALITY, "prv_quality_growth"),
    )

    after = gate.fingerprint_sources(REPO, symbols)
    assert after == before
    assert gate.compare_fingerprints(before, after) == []
    assert gate.combined_fingerprint(after) == before_combined
    assert len(directory.projections()) == 6
