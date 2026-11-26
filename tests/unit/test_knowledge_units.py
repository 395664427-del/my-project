"""T101：知识单元契约与严格校验（033 FR-090/091/094）。

钉死四件事：

1. `contracts/knowledge-unit.json` 与代码投影逐字段一致（字段/必填/枚举/上限/哈希口径）；
2. 双语缺一即 `ValueError`（宪法 IV），不存在"先单语"的入口；
3. `body_sha256` 是可复算的正文指纹：同版本改字会被 `from_dict` / `upsert` 抓住；
4. 注册表：同版本幂等、升版本进历史、停用即回出厂、回滚回到上一版、历史跨重启保留。
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from panoptes.agent.knowledge import (
    REQUIRED_FIELDS,
    SCOPE_KEYS,
    STATUS_VALUES,
    KnowledgeRegistry,
    KnowledgeUnit,
    Scope,
    body_sha256,
    order_units,
    version_key,
)
from panoptes.agent.knowledge.inject import DECLARATION_FIELDS, DEFAULT_MAX_CHARS, DEFAULT_PER_UNIT_CHARS, LANGS
from panoptes.agent.knowledge.registry import PERSIST_SCHEMA
from panoptes.agent.knowledge.units import (
    BODY_MAX,
    ID_MAX,
    SOURCE_MAX,
    TITLE_MAX,
    VERSION_MAX,
)

REPO = Path(__file__).resolve().parents[2]
CONTRACT = REPO / "specs" / "033-agent-capability-system" / "contracts" / "knowledge-unit.json"

#: 用契约里的哈希口径独立算出的黄金值（不是调 `body_sha256` 反推）。
GOLDEN_ZH = "轨道带默认在画面中部 y 42%–74%。"
GOLDEN_EN = "Default track band is mid-frame, y 42%-74%."
GOLDEN_SHA = "38e811ba7c94d60cdb154aae8775ba9c0049b0c270e3e02d1a2a16f80611c09a"


def load_contract() -> dict:
    return json.loads(CONTRACT.read_text(encoding="utf-8"))


def make_unit(**overrides) -> KnowledgeUnit:
    data: dict = {
        "id": "ku-rail-zone",
        "version": "v1.0.0",
        "scope": Scope(tenant="acme", pack="rail_intrusion", video_type="rail_transit"),
        "status": "active",
        "title_zh": "轨道带知识",
        "title_en": "Track band knowledge",
        "body_zh": GOLDEN_ZH,
        "body_en": GOLDEN_EN,
        "source": "pack:rail_intrusion",
    }
    data.update(overrides)
    return KnowledgeUnit(**data)


# ---------------------------------------------------------------------------
# 契约 ↔ 代码投影
# ---------------------------------------------------------------------------
def test_contract_is_valid_versioned_and_matches_required_fields() -> None:
    contract = load_contract()
    assert contract["version"] == "1.0.0"
    assert contract["additional_properties"] is False
    assert contract["required"] == list(REQUIRED_FIELDS)
    assert list(contract["fields"]) == list(REQUIRED_FIELDS), "契约字段顺序必须与 to_dict 一致"
    assert contract["generated_from"] == "panoptes.agent.knowledge.units.KnowledgeUnit"


def test_contract_enums_and_limits_match_code() -> None:
    contract = load_contract()
    assert contract["enums"]["status"] == list(STATUS_VALUES)
    assert contract["enums"]["scope_keys"] == list(SCOPE_KEYS)
    assert contract["enums"]["injection_lang"] == list(LANGS)

    fields = contract["fields"]
    assert fields["id"]["max_length"] == ID_MAX
    assert fields["version"]["max_length"] == VERSION_MAX
    assert fields["source"]["max_length"] == SOURCE_MAX
    assert fields["title_zh"]["max_length"] == TITLE_MAX
    assert fields["title_en"]["max_length"] == TITLE_MAX
    assert fields["body_zh"]["max_length"] == BODY_MAX
    assert fields["body_en"]["max_length"] == BODY_MAX
    assert fields["scope"]["required"] == list(SCOPE_KEYS)
    assert fields["scope"]["additional_properties"] is False


def test_contract_hash_and_injection_rules_match_code() -> None:
    contract = load_contract()
    recipe = contract["derived"]["body_sha256"]
    assert recipe["algorithm"] == "sha256"
    assert recipe["over"] == {"zh": "body_zh", "en": "body_en"}
    assert recipe["encoding"] == "utf-8" and recipe["hex"] is True
    assert recipe["json_options"] == {"ensure_ascii": False, "sort_keys": True, "separators": [",", ":"]}

    injection = contract["injection"]
    assert injection["default_max_chars"] == DEFAULT_MAX_CHARS
    assert injection["default_per_unit_chars"] == DEFAULT_PER_UNIT_CHARS
    assert injection["declaration_fields"] == list(DECLARATION_FIELDS)
    assert contract["boundary"]["must_not_change"] == "dispatch"
    assert contract["boundary"]["may_inject_into"] == ["prompt_text", "policy_parameters"]


# ---------------------------------------------------------------------------
# 严格校验
# ---------------------------------------------------------------------------
def test_roundtrip_and_persisted_hash() -> None:
    unit = make_unit()
    data = unit.to_dict()
    assert list(data) == list(REQUIRED_FIELDS)
    assert data["body_sha256"] == GOLDEN_SHA
    assert KnowledgeUnit.from_dict(data) == unit


def test_hash_follows_declared_recipe_and_is_stable() -> None:
    unit = make_unit()
    payload = json.dumps(
        {"zh": unit.body_zh, "en": unit.body_en},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    assert unit.body_sha256 == hashlib.sha256(payload.encode("utf-8")).hexdigest()
    assert unit.body_sha256 == body_sha256(unit.body_zh, unit.body_en)
    # 换语言槽位必须换指纹（不能靠"挪正文"绕过版本校验）
    assert body_sha256(unit.body_en, unit.body_zh) != unit.body_sha256


@pytest.mark.parametrize("field", ["title_zh", "title_en", "body_zh", "body_en"])
def test_bilingual_missing_rejected(field: str) -> None:
    with pytest.raises(ValueError, match="缺少"):
        make_unit(**{field: ""})


@pytest.mark.parametrize("field", ["title_zh", "title_en", "body_zh", "body_en"])
def test_bilingual_whitespace_only_rejected(field: str) -> None:
    with pytest.raises(ValueError, match="缺少"):
        make_unit(**{field: "   "})


def test_status_enum_is_closed() -> None:
    with pytest.raises(ValueError, match="status"):
        make_unit(status="draft")


@pytest.mark.parametrize("missing", ["id", "version", "scope", "status", "source", "body_sha256"])
def test_from_dict_requires_every_field(missing: str) -> None:
    data = make_unit().to_dict()
    data.pop(missing)
    with pytest.raises(ValueError, match="缺字段"):
        KnowledgeUnit.from_dict(data)


def test_from_dict_rejects_unknown_field() -> None:
    data = make_unit().to_dict()
    data["hint"] = "悄悄加字段"
    with pytest.raises(ValueError, match="未知字段"):
        KnowledgeUnit.from_dict(data)


def test_from_dict_rejects_tampered_body_under_same_version() -> None:
    data = make_unit().to_dict()
    data["body_zh"] = data["body_zh"] + "（偷偷加一句）"
    with pytest.raises(ValueError, match="哈希不匹配"):
        KnowledgeUnit.from_dict(data)


def test_scope_requires_three_keys_and_rejects_unknown() -> None:
    with pytest.raises(ValueError, match="缺键"):
        Scope.from_dict({"tenant": "acme", "pack": "traffic"})
    with pytest.raises(ValueError, match="未知键"):
        Scope.from_dict({"tenant": "acme", "pack": "traffic", "video_type": "road", "region": "cn"})
    assert Scope.from_dict({"tenant": "acme", "pack": "*", "video_type": "*"}).to_dict() == {
        "tenant": "acme", "pack": "*", "video_type": "*",
    }


def test_scope_matching_prefers_not_guessing() -> None:
    wildcard = Scope()
    rail = Scope(tenant="acme", pack="rail_intrusion", video_type="rail_transit")
    assert wildcard.matches(rail)
    assert rail.matches(rail)
    assert not rail.matches(Scope(tenant="acme", pack="traffic", video_type="rail_transit"))
    # 上下文未知（*）不匹配任何限定值：宁可不注入，也不猜。
    assert not rail.matches(Scope())


def test_version_key_is_natural_and_deterministic() -> None:
    assert version_key("v1.0.10") > version_key("v1.0.9")
    assert version_key("v-gap@1.2") == version_key("v-gap@1.2")
    units = [make_unit(id="ku-b", version="1.0.0"), make_unit(id="ku-a", version="2.0.0")]
    assert [unit.id for unit in order_units(units)] == ["ku-a", "ku-b"]


# ---------------------------------------------------------------------------
# 注册表
# ---------------------------------------------------------------------------
def test_registry_upsert_is_idempotent_and_ordered() -> None:
    registry = KnowledgeRegistry()
    older = make_unit(id="ku-a", version="1.0.0")
    newer = make_unit(id="ku-b", version="2.0.0")
    assert registry.upsert(older) is older
    assert registry.upsert(older) == older
    registry.upsert(newer)
    assert [unit.id for unit in registry.active_units()] == ["ku-b", "ku-a"]
    assert [unit.id for unit in registry.list()] == ["ku-b", "ku-a"]


def test_registry_rejects_same_version_with_different_body() -> None:
    registry = KnowledgeRegistry()
    registry.upsert(make_unit())
    with pytest.raises(ValueError, match="已存在且内容不同"):
        registry.upsert(make_unit(body_zh="同一版本改了正文。"))


def test_registry_rejects_lower_new_version() -> None:
    registry = KnowledgeRegistry()
    registry.upsert(make_unit(version="2.0.0"))
    with pytest.raises(ValueError, match="必须大于"):
        registry.upsert(make_unit(version="1.0.0"))


def test_registry_disable_returns_to_factory_and_rollback_restores() -> None:
    registry = KnowledgeRegistry()
    registry.upsert(make_unit(version="1.0.0"))
    registry.upsert(make_unit(version="1.1.0"))
    assert registry.get("ku-rail-zone").version == "1.1.0"
    assert registry.versions("ku-rail-zone") == ("1.0.0", "1.1.0")

    disabled = registry.disable("ku-rail-zone")
    assert disabled.status == "disabled"
    assert registry.active_units() == []
    assert [unit.status for unit in registry.list()] == ["disabled"]

    restored = registry.rollback("ku-rail-zone")
    assert restored is not None
    assert restored.version == "1.0.0"
    assert restored.status == "active"
    assert [unit.version for unit in registry.active_units()] == ["1.0.0"]
    assert registry.rollback("ku-rail-zone") is None, "没有更早版本时必须如实返回 None"
    with pytest.raises(KeyError):
        registry.rollback("ku-unknown")


def test_registry_persists_json_and_history_survives_restart(tmp_path: Path) -> None:
    path = tmp_path / "var" / "knowledge_units.json"
    registry = KnowledgeRegistry(path)
    assert not path.exists(), "构造注册表不得写文件"

    registry.upsert(make_unit(version="1.0.0"))
    registry.upsert(make_unit(version="1.1.0"))
    assert path.exists(), "upsert 后才落盘"
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["schema"] == PERSIST_SCHEMA
    assert payload["units"][0]["version"] == "1.1.0"
    assert [item["version"] for item in payload["units"][0]["history"]] == ["1.0.0"]

    reloaded = KnowledgeRegistry(path)
    assert reloaded.get("ku-rail-zone").version == "1.1.0"
    assert reloaded.rollback("ku-rail-zone").version == "1.0.0"
    assert KnowledgeRegistry(path).get("ku-rail-zone").version == "1.0.0"


def test_registry_load_rejects_tampered_file(tmp_path: Path) -> None:
    path = tmp_path / "knowledge_units.json"
    registry = KnowledgeRegistry(path)
    registry.upsert(make_unit())
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload["units"][0]["body_zh"] = "绕过接口直接改文件"
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ValueError, match="哈希不匹配"):
        KnowledgeRegistry(path)
