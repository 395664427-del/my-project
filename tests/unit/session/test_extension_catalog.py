"""043 extension catalogue: one ABI for knowledge and real providers.

These tests are offline.  The two providers use the real ProviderManifest/
ProviderRuntime ABI with deterministic transports; no model or media is called.
"""
from __future__ import annotations

import copy
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

import pytest

from panoptes.agent.session.extensions import ExtensionCatalog, ExtensionError
from panoptes.agent.session.invocation import ExecutionOutcome, ToolDescriptor
from panoptes.knowledge.packs import KnowledgePackRegistry
from panoptes.providers.base import ProviderRegistry, ProviderRuntime
from panoptes.providers.builtin import OfflineFakeTransport, offline_fake_arguments
from panoptes.providers.manifest import ProviderCapability, capability_schemas, make_sidecar_manifest
from tests.unit.session.test_knowledge_pack import valid_payload

REPO = Path(__file__).resolve().parents[3]
ARCH = REPO / "scripts/check_session_architecture.py"
BASELINE = REPO / "specs/043-unified-investigation-session/contracts/architecture-baseline.json"
SCHEMA = "https://json-schema.org/draft/2020-12/schema"


def _schema(*, required: bool = True) -> dict[str, Any]:
    return {
        "$schema": SCHEMA,
        "type": "object",
        "required": ["value"] if required else [],
        "properties": {"value": {"type": "number"}},
        "additionalProperties": False,
    }


def _legacy() -> ToolDescriptor:
    return ToolDescriptor(
        capability_id="scan",
        capability_version="1.0.0",
        provider_id="builtin.legacy",
        provider_version="1.0.0",
        input_schema=_schema(),
        output_schema=_schema(),
        handler=lambda args: ExecutionOutcome(result={"value": args["value"]}),
    )


def _manifest(kind: ProviderCapability, provider_id: str):
    input_schema, output_schema = capability_schemas(kind)
    input_schema = copy.deepcopy(input_schema)
    input_schema["required"] = [*input_schema["required"], "value"]
    input_schema["properties"]["value"] = {"type": "number"}
    output_schema = copy.deepcopy(output_schema)
    output_schema["properties"]["value"] = {"type": "number"}
    return make_sidecar_manifest(
        kind,
        provider_id=provider_id,
        version="1.0.0",
        artifact_ref=f"sidecar/{provider_id}",
        digest="sha256:" + "a" * 64,
        status="evaluation_only",
        input_schema=input_schema,
        output_schema=output_schema,
        health_status="ready",
    )


class _Transport:
    """Record requests around the real ABI's explicitly synthetic offline transport."""

    is_real = False

    def __init__(self, manifest) -> None:
        self.manifest = manifest
        self.delegate = OfflineFakeTransport(manifest)
        self.implementation_digest = manifest.implementation.digest
        self.requests: list[dict[str, Any]] = []
        self.cancelled: list[str] = []
        self.unknown_usage = False
        self.media_decode_s: float | None = None
        self.wall_s: float | None = None

    def invoke(self, request, *, cancellation):
        payload = dict(request)
        self.requests.append(payload)
        response = self.delegate.invoke(payload, cancellation=cancellation)
        response["output"]["value"] = payload["arguments"]["value"] + 1
        if self.unknown_usage:
            response["usage"] = {
                **{name: None for name in response["usage"] if name != "unknown_dimensions"},
                "unknown_dimensions": [name for name in response["usage"] if name != "unknown_dimensions"],
            }
        if self.media_decode_s is not None:
            response["usage"]["media_decode_s"] = self.media_decode_s
        if self.wall_s is not None:
            response["usage"]["wall_s"] = self.wall_s
        return response

    def health(self):
        return {"status": "ready", "reason_code": None}

    def cancel(self):
        if self.requests:
            self.cancelled.append(self.requests[-1]["invocation_id"])


def _catalog(*, tools=(), loader=None) -> ExtensionCatalog:
    return ExtensionCatalog(
        tenant_id="tenant_ext",
        user_id="user_ext",
        tools=tools,
        purpose="evaluation",
        provider_registry=ProviderRegistry(),
        knowledge_registry=KnowledgePackRegistry(),
        sandbox_loader=loader,
    )


def _register(catalog: ExtensionCatalog, kind: ProviderCapability, provider_id: str):
    manifest = _manifest(kind, provider_id)
    transport = _Transport(manifest)
    runtime = ProviderRuntime(manifest, transport)
    projected = catalog.register_provider(manifest, runtime=runtime)
    return projected, transport


def _gate():
    spec = importlib.util.spec_from_file_location("extension_catalog_architecture", ARCH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_knowledge_and_two_provider_types_share_one_projection_without_kernel_growth() -> None:
    legacy = _legacy()
    catalog = _catalog(tools=[legacy])
    gate = _gate()
    symbols = copy.deepcopy(json.loads(BASELINE.read_text(encoding="utf-8"))["fingerprint_symbols"])
    symbols["src/panoptes/agent/session/runtime.py"] = [
        "SessionRuntimeAdapter.run",
        "SessionRuntimeAdapter.harness_tools",
        "SessionRuntimeAdapter._make_harness_tool",
    ]
    before = gate.fingerprint_sources(REPO, symbols)
    old_projection = catalog.projection("scan")

    pack = valid_payload()
    registered_pack = catalog.register_knowledge_pack(pack)
    pair_projection, _ = _register(catalog, ProviderCapability.INTERACTION_MEASUREMENT, "prv_pair")
    quality_projection, _ = _register(catalog, ProviderCapability.VISUAL_QUALITY, "prv_quality")

    after = gate.fingerprint_sources(REPO, symbols)
    assert after == before
    assert gate.compare_fingerprints(before, after) == []
    assert gate.combined_fingerprint(after) == gate.combined_fingerprint(before)

    assert registered_pack["declarative_only"] is True
    assert len(catalog.knowledge_packs()) == 1
    assert pair_projection["extension_kind"] == "provider"
    assert quality_projection["extension_kind"] == "provider"
    assert pair_projection["capability_id"] != quality_projection["capability_id"]
    assert catalog.projection("scan")["typed_schema"] == old_projection["typed_schema"]
    assert catalog.projection("scan")["tool_card"] == old_projection["tool_card"]
    for item in registered_pack["capabilities"]:
        unified = catalog.projection(item["capability_id"])
        assert item["projection"]["typed_schema"] == unified["typed_schema"]
        assert item["projection"]["tool_card"] == unified["tool_card"]
        assert item["projection"]["capability_id"] == item["capability_id"] == unified["capability_id"]

    ids = {item.capability_id for item in catalog.descriptors()}
    assert ids == {
        "scan",
        pair_projection["capability_id"],
        quality_projection["capability_id"],
    }, "a Knowledge Pack is knowledge, not a third executable algorithm"
    assert catalog.descriptors()[0] is legacy


def test_pack_cannot_claim_a_new_algorithm_and_task_resolution_is_bilingual() -> None:
    catalog = _catalog(tools=[_legacy()])
    payload = valid_payload()
    payload["capabilities"].append({"capability_id": "new_open_vocab_detector"})
    with pytest.raises(ExtensionError) as caught:
        catalog.register_knowledge_pack(payload)
    assert caught.value.code == "pack_no_implementation"
    error = caught.value.as_dict()
    assert error["detail_zh"] and error["detail_en"]

    registered = catalog.register_knowledge_pack(valid_payload())
    resolved = catalog.resolve_knowledge_task(
        registered["pack_id"],
        {"task_id": "review_handover", "requires_new_algorithm": True},
    )
    assert resolved["code"] == "pack_no_implementation"
    assert resolved["detail_zh"] and resolved["detail_en"]


def test_provider_registration_is_idempotent_but_cannot_replace_an_old_capability() -> None:
    catalog = _catalog(tools=[_legacy()])
    projected, _ = _register(catalog, ProviderCapability.INTERACTION_MEASUREMENT, "prv_pair")
    manifest = _manifest(ProviderCapability.INTERACTION_MEASUREMENT, "prv_pair")
    again = catalog.register_provider(manifest, runtime=ProviderRuntime(manifest, _Transport(manifest)))
    assert again["capability_id"] == projected["capability_id"]
    assert len([item for item in catalog.descriptors() if item.capability_id == projected["capability_id"]]) == 1

    conflicting = _manifest(ProviderCapability.VISUAL_QUALITY, "prv_other")
    conflicting_payload = conflicting.to_dict()
    conflicting_payload["capability_id"] = "scan"
    with pytest.raises(ExtensionError) as caught:
        catalog.register_provider(type(conflicting).model_validate(conflicting_payload))
    assert caught.value.code == "duplicate_capability"
    assert catalog.projection("scan")["provider_id"] == "builtin.legacy"


def test_provider_manifest_is_a_redacted_projection_of_the_same_capability() -> None:
    catalog = _catalog()
    projected, _ = _register(catalog, ProviderCapability.VISUAL_QUALITY, "prv_quality")
    manifest = catalog.provider_manifest(projected["capability_id"])
    assert manifest["capability_id"] == projected["capability_id"]
    assert manifest["tool_card"] == projected["tool_card"]
    assert manifest["session_projection"]["typed_schema"] == projected["typed_schema"]
    assert "sandbox_loader" not in json.dumps(manifest)
