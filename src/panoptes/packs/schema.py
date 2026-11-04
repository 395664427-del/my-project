"""PackManifest（011 领域包契约，**已弃用**）。

.. deprecated:: 029
   本模型是 011 的流程层契约。统一契约见 `panoptes.packs.contract.PackManifestV2`；
   本模块只保留读取旧 manifest 的能力，不再新增字段。迁移说明见
   `panoptes.packs.loader.deprecated_response("packs.loader.load")`。
"""


from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

LEGACY_REPLACEMENT = "panoptes.packs.contract.PackManifestV2"


def deprecation_notice() -> dict:
    """结构化弃用说明（029 FR-006 / T028）。"""
    return {
        "deprecated": True,
        "entry": "packs.schema.PackManifest",
        "replacement": LEGACY_REPLACEMENT,
        "migration_zh": "新包一律使用统一契约 PackManifestV2（manifest_version=2）",
        "migration_en": "New packs must use the unified contract PackManifestV2 (manifest_version=2)",
    }


Maturity = Literal["draft", "shadow", "assisted", "auto"]
EventLevel = Literal["event", "hazard"]


class LocalizedText(BaseModel):
    model_config = ConfigDict(extra="forbid")
    zh: str = Field(min_length=1)
    en: str = Field(min_length=1)


class PackEventType(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    display_name: LocalizedText
    level: EventLevel = "event"
    severity: str = Field(min_length=1)
    primitive: str = Field(min_length=1)
    #: 领域同义词/口语说法；只存在于 pack，核心意图层通过 manifest 读取。
    aliases: list[str] = Field(default_factory=list)


class PackOntology(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entities: list[str] = Field(min_length=1)
    events: list[PackEventType] = Field(min_length=1)
    primitives: list[str] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique_events(self) -> "PackOntology":
        ids = [e.id for e in self.events]
        dup = sorted({i for i in ids if ids.count(i) > 1})
        if dup:
            raise ValueError(f"事件类型 id 重复：{dup}")
        return self


class PackMeasurement(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    unit: str = Field(min_length=1)
    method: str = Field(min_length=1)
    description: LocalizedText | None = None


class PackSeverity(BaseModel):
    model_config = ConfigDict(extra="forbid")
    levels: list[str] = Field(min_length=1)


class PackEvaluation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    set: str = Field(min_length=1)
    metrics: list[str] = Field(min_length=1)
    baseline: str = Field(min_length=1)


class PackCompliance(BaseModel):
    model_config = ConfigDict(extra="forbid")

    retention_days: int = Field(ge=1)
    human_review: Literal["always", "high_risk", "never"]
    data_residency: str = ""


class PackManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pack_id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    version: str = Field(pattern=r"^[0-9]+\.[0-9]+\.[0-9]+$")
    display_name: LocalizedText
    ontology: PackOntology
    measurements: list[PackMeasurement] = Field(min_length=1)
    severity: PackSeverity
    prompts: dict[str, str] = Field(min_length=1)
    report_templates: dict[str, str] = Field(min_length=1)
    evaluation: PackEvaluation
    maturity: Maturity
    compliance: PackCompliance
    compatible_event_schema: str = Field(pattern=r"^[34]\.[0-9]+$")
    hooks: PackHooks | None = None
    tenant_overrides: dict[str, Any] | None = None
    created_at: str = ""
    published_at: str = ""

    @model_validator(mode="after")
    def _prompts_have_versions(self) -> "PackManifest":
        for key, value in self.prompts.items():
            if not str(value or "").strip():
                raise ValueError(f"prompt {key} 的版本引用为空")
        return self

    def event(self, event_id: str) -> PackEventType | None:
        for item in self.ontology.events:
            if item.id == event_id:
                return item
        return None


class PackHooks(BaseModel):
    """领域措辞/判据词表（011 T117）。

    Pipeline 只保留通用机制；接触/强后果/骤停/报告场景词都由 pack 提供。
    这些字段是可选的：没有 hooks 的包仍可运行，但会缺少领域措辞增强。
    """

    model_config = ConfigDict(extra="forbid")

    contact_patterns: list[str] = Field(default_factory=list)
    strong_patterns: list[str] = Field(default_factory=list)
    stopped_patterns: list[str] = Field(default_factory=list)
    negations: list[str] = Field(default_factory=list)
    risk_suffix: list[str] = Field(default_factory=list)
    contact_phrases: list[str] = Field(default_factory=list)
    contact_negations: list[str] = Field(default_factory=list)
    traffic_terms: list[str] = Field(default_factory=list)
    road_terms_zh: list[str] = Field(default_factory=list)
    road_terms_en: list[str] = Field(default_factory=list)
    weather_terms_zh: list[str] = Field(default_factory=list)
    weather_terms_en: list[str] = Field(default_factory=list)


def manifest_contract(manifest: PackManifest) -> dict:
    return manifest.model_dump(mode="json", exclude_none=True)
