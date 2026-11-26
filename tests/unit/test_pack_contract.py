"""029 FR-001/004/027/028：统一扩展契约的字段与跨字段校验。"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from panoptes.packs.contract import PackManifestV2


def base(**overrides):
    payload = {
        "manifest_version": "2",
        "pack_id": "demo_pack",
        "kind": "execution",
        "name": {"zh": "演示包", "en": "Demo pack"},
        "description": {"zh": "演示", "en": "Demo"},
        "version": "0.1.0",
        "maturity": "draft",
        "uses_free_signals": True,
        "free_signal_stages": ["l0_motion"],
        "tools": [{"name": "scan", "layer": "measurement"}],
        "event_types": [{
            "id": "collision",
            "name": {"zh": "碰撞", "en": "Collision"},
            "severity": "high",
            "guidance": {"zh": "复核接触", "en": "review contact"},
        }],
    }
    payload.update(overrides)
    return payload


def test_valid_manifest_builds():
    manifest = PackManifestV2.model_validate(base())
    assert manifest.pack_id == "demo_pack"
    assert manifest.event_ids() == ["collision"]
    assert manifest.declared_layers() == {"scan": "measurement"}


def test_tool_layer_is_required_fr027():
    payload = base(tools=[{"name": "scan"}])
    with pytest.raises(ValidationError) as exc:
        PackManifestV2.model_validate(payload)
    assert "layer" in str(exc.value)


def test_free_signal_stages_required_fr028():
    payload = base(uses_free_signals=True, free_signal_stages=[])
    with pytest.raises(ValidationError) as exc:
        PackManifestV2.model_validate(payload)
    assert "free_signal_stages" in str(exc.value)


def test_free_signal_false_is_allowed():
    manifest = PackManifestV2.model_validate(
        base(uses_free_signals=False, free_signal_stages=[])
    )
    assert manifest.uses_free_signals is False


def test_auto_requires_baseline_fr009():
    with pytest.raises(ValidationError) as exc:
        PackManifestV2.model_validate(base(maturity="auto"))
    assert "baseline" in str(exc.value)

    ok = PackManifestV2.model_validate(base(maturity="auto", evaluation={"baseline": {"set": "gt_v2"}}))
    assert ok.maturity == "auto"


def test_execution_requires_event_types_but_statistics_does_not():
    with pytest.raises(ValidationError):
        PackManifestV2.model_validate(base(event_types=[]))
    stats = PackManifestV2.model_validate(
        base(event_types=[], analysis_mode="statistics")
    )
    assert stats.analysis_mode == "statistics"


def test_bilingual_is_mandatory_constitution_iv():
    with pytest.raises(ValidationError):
        PackManifestV2.model_validate(base(name={"zh": "演示包"}))


def test_event_id_must_be_unique():
    event = {
        "id": "collision",
        "name": {"zh": "碰撞", "en": "Collision"},
        "severity": "high",
        "guidance": {"zh": "复核", "en": "review"},
    }
    with pytest.raises(ValidationError) as exc:
        PackManifestV2.model_validate(base(event_types=[event, dict(event)]))
    assert "重复" in str(exc.value)


def test_requires_platform_expression_is_restricted_r8():
    with pytest.raises(ValidationError):
        PackManifestV2.model_validate(base(requires_platform="~=0.2"))
    ok = PackManifestV2.model_validate(base(requires_platform=">=0.1.0,<1.0.0"))
    assert ok.requires_platform == ">=0.1.0,<1.0.0"


# ---------------------------------------------------------------------------
# 030 FR-043 / FR-044：playbook_ref / agent_policy_ref（T013）
# ---------------------------------------------------------------------------


def test_legacy_manifest_without_playbook_refs_stays_valid():
    manifest = PackManifestV2.model_validate(base())
    assert manifest.playbook_ref == ""
    assert manifest.agent_policy_ref == ""


def test_workflow_kind_requires_playbook_ref_bilingual():
    with pytest.raises(ValidationError) as exc:
        PackManifestV2.model_validate(base(kind="workflow"))
    text = str(exc.value)
    assert "playbook_ref" in text
    assert "必须声明" in text          # 中文
    assert "requires playbook_ref" in text  # English


def test_hybrid_kind_requires_playbook_ref():
    with pytest.raises(ValidationError):
        PackManifestV2.model_validate(base(kind="hybrid"))


def test_workflow_with_builtin_playbook_ref_is_valid():
    manifest = PackManifestV2.model_validate(
        base(kind="workflow", playbook_ref="builtin:traffic")
    )
    assert manifest.playbook_ref == "builtin:traffic"
    assert manifest.agent_policy_ref == ""


def test_pack_relative_refs_are_valid():
    manifest = PackManifestV2.model_validate(base(
        kind="hybrid",
        playbook_ref="playbooks/traffic.yaml",
        agent_policy_ref="agent-policy.yaml",
    ))
    assert manifest.playbook_ref == "playbooks/traffic.yaml"
    assert manifest.agent_policy_ref == "agent-policy.yaml"


@pytest.mark.parametrize("ref", [
    "/etc/passwd",
    "../outside.yaml",
    "a/../../b.yaml",
    "..\\evil.yaml",
    "builtin:../agent",
    "builtin:Traffic",
])
def test_playbook_ref_rejects_escape_and_bad_builtin(ref):
    with pytest.raises(ValidationError):
        PackManifestV2.model_validate(base(kind="workflow", playbook_ref=ref))


def test_agent_policy_ref_is_optional_but_checked():
    ok = PackManifestV2.model_validate(base(agent_policy_ref=""))
    assert ok.agent_policy_ref == ""
    with pytest.raises(ValidationError):
        PackManifestV2.model_validate(base(agent_policy_ref="../agent-policy.yaml"))


def test_exported_manifest_schemas_match_model_fr044():
    import json
    from pathlib import Path

    from panoptes.packs.contract import manifest_published_schema, manifest_schema

    contracts = Path(__file__).resolve().parents[2] / "specs/029-extension-contract/contracts"
    model_schema = json.loads(
        (contracts / "pack-manifest.model.schema.json").read_text(encoding="utf-8")
    )
    published_schema = json.loads(
        (contracts / "pack-manifest.schema.json").read_text(encoding="utf-8")
    )
    assert model_schema == manifest_schema()
    assert published_schema == manifest_published_schema()
    for schema in (model_schema, published_schema):
        assert schema["properties"]["playbook_ref"]["default"] == ""
        assert schema["properties"]["agent_policy_ref"]["default"] == ""


# ---------------------------------------------------------------------------
# 030 T013：loader 解析 builtin:<pack_id> / 包内相对路径，拒绝逃逸
# ---------------------------------------------------------------------------


def _workflow_manifest(ref: str, *, agent_policy_ref: str = "") -> PackManifestV2:
    return PackManifestV2.model_validate(base(
        kind="workflow",
        playbook_ref=ref,
        agent_policy_ref=agent_policy_ref,
    ))


def test_loader_resolves_builtin_playbook_ref():
    from pathlib import Path

    from panoptes.packs import loader

    info = loader.resolve_playbook_ref(_workflow_manifest("builtin:traffic"))
    assert info["kind"] == "builtin"
    assert info["pack_id"] == "traffic"
    assert info["exists"] is True
    assert Path(info["path"]).name == "traffic.yaml"


def test_loader_rejects_absolute_ref_and_traversal(tmp_path):
    from panoptes.packs import loader

    for ref in ("/etc/passwd", "../outside.yaml"):
        with pytest.raises(loader.PackError) as exc:
            loader.resolve_pack_ref(ref, tmp_path)
        assert exc.value.code in {"playbook_ref_invalid", "pack_path_escape"}


def test_loader_rejects_symlink_escape(tmp_path):
    from panoptes.packs import loader

    pack = tmp_path / "pack"
    pack.mkdir()
    outside = tmp_path / "outside.yaml"
    outside.write_text("flow_id: demo.flow\n", encoding="utf-8")
    (pack / "playbook.yaml").symlink_to(outside)

    with pytest.raises(loader.PackError) as exc:
        loader.resolve_playbook_ref(_workflow_manifest("playbook.yaml"), pack)
    assert exc.value.code == "pack_path_escape"


def test_loader_accepts_pack_relative_playbook(tmp_path):
    from panoptes.packs import loader

    pack = tmp_path / "pack"
    (pack / "sub").mkdir(parents=True)
    (pack / "sub" / "playbook.yaml").write_text("flow_id: demo.flow\n", encoding="utf-8")

    info = loader.resolve_playbook_ref(_workflow_manifest("sub/playbook.yaml"), pack)
    assert info["kind"] == "pack"
    assert info["exists"] is True


def test_loader_requires_existing_playbook_for_workflow(tmp_path):
    from panoptes.packs import loader

    with pytest.raises(loader.PackError) as exc:
        loader.resolve_playbook_ref(_workflow_manifest("playbook.yaml"), tmp_path)
    assert exc.value.code == "playbook_missing"

    # execution 包保持旧语义：没有 playbook_ref 也合法。
    plain = PackManifestV2.model_validate(base())
    assert loader.resolve_playbook_ref(plain)["required"] is False


def test_install_fails_when_workflow_playbook_is_missing(tmp_path):
    from panoptes.packs import loader
    from panoptes.platform.db import Database

    src = tmp_path / "outside" / "demo_workflow"
    src.mkdir(parents=True)
    (src / "manifest.yaml").write_text(
        """
manifest_version: '2'
pack_id: demo_workflow
kind: workflow
name: {zh: 流程包, en: Workflow pack}
description: {zh: 演示, en: Demo}
version: 0.1.0
maturity: draft
uses_free_signals: false
playbook_ref: playbook.yaml
tools: [{name: scan, layer: measurement}]
event_types:
  - id: collision
    name: {zh: 碰撞, en: Collision}
    severity: high
    guidance: {zh: 复核, en: review}
""",
        encoding="utf-8",
    )
    db = Database(tmp_path / "t.db")
    with pytest.raises(loader.PackError) as exc:
        loader.install_pack(src, tenant_id="t1", db=db, root=tmp_path / "packs")
    assert exc.value.code == "playbook_missing"
    # 安装失败不留下登记行（不留半装包）。
    assert loader.list_installed(tenant_id="t1", db=db) == []


def _write_workflow_pack(pack_dir, *, with_playbook: bool) -> None:
    pack_dir.mkdir(parents=True)
    (pack_dir / "manifest.yaml").write_text(
        """
manifest_version: '2'
pack_id: demo_workflow
kind: workflow
name: {zh: 流程包, en: Workflow pack}
description: {zh: 演示, en: Demo}
version: 0.1.0
maturity: draft
uses_free_signals: false
playbook_ref: playbook.yaml
tools: [{name: scan, layer: measurement}]
event_types:
  - id: collision
    name: {zh: 碰撞, en: Collision}
    severity: high
    guidance: {zh: 复核, en: review}
""",
        encoding="utf-8",
    )
    if with_playbook:
        (pack_dir / "playbook.yaml").write_text(
            "schema_version: packflow@1\nflow_id: demo_workflow.v1\nversion: 0.1.0\n"
            "pack_id: demo_workflow\n",
            encoding="utf-8",
        )


def test_install_and_load_workflow_pack_with_playbook(tmp_path):
    from panoptes.packs import loader
    from panoptes.platform.db import Database

    src = tmp_path / "outside" / "demo_workflow"
    _write_workflow_pack(src, with_playbook=True)
    db = Database(tmp_path / "t.db")
    result = loader.install_pack(src, tenant_id="t1", db=db, root=tmp_path / "packs")
    assert result["playbook_ref"]["ref"] == "playbook.yaml"
    assert result["playbook_ref"]["exists"] is True

    manifest = loader.load_pack("demo_workflow", tenant_id="t1", db=db,
                                root=tmp_path / "packs")
    assert manifest.playbook_ref == "playbook.yaml"

    # 安装后被删：加载必须明确失败，不得静默降级成"没 Playbook"。
    installed = tmp_path / "packs" / "t1" / "demo_workflow" / "0.1.0" / "playbook.yaml"
    installed.unlink()
    with pytest.raises(loader.PackError) as exc:
        loader.load_pack("demo_workflow", tenant_id="t1", db=db, root=tmp_path / "packs")
    assert exc.value.code == "playbook_missing"
