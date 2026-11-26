"""统一扩展契约 PackManifestV2（029 FR-001 / FR-027 / FR-028 / FR-004）。

单一契约：执行口径包（execution）与流程包（workflow）共用一份 manifest 外壳，
用 `kind` 分流；不再新增第三套扩展词汇。

宪法落点：
- 原则 III：`tools[].layer` 必填（measurement | semantics）——缺字段即安装失败。
- 原则 II：`uses_free_signals` 必填，为真时必须给出 `free_signal_stages`。
- 原则 IV：`name` / `description` / 事件名称与处置指引全部强制双语。
- FR-004：`entrypoint` 只有内置包可声明（由 loader 施加来源约束，schema 层不区分）。

030 增量（FR-043/FR-044）：新增可选 `playbook_ref` / `agent_policy_ref`；
`kind=workflow|hybrid` 时 `playbook_ref` 必填。旧 manifest（无这两个字段）继续合法。

导出 schema：`python -m panoptes.packs.contract --out specs/029-extension-contract/contracts`
会同时写出 `pack-manifest.model.schema.json`（纯模型）与 `pack-manifest.schema.json`
（加上 `$schema` / `$id` 的发布版），两者是同一次导出的产物。
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

ManifestVersion = Literal["2"]
PackKind = Literal["execution", "workflow", "hybrid"]
AnalysisMode = Literal["analyze", "statistics", "monitoring", "film", ""]
Maturity = Literal["draft", "shadow", "assisted", "auto"]
ToolLayer = Literal["measurement", "semantics"]

#: 与 contracts/pack-manifest.schema.json 保持一致（research R8：只支持两种式样）。
VERSION_SPEC_RE = r"^>=\d+\.\d+\.\d+(,<\d+\.\d+\.\d+)?$"
_PROMPT_RE = re.compile(r"^panoptes\.[a-z0-9_.]+$")
#: 030 FR-043：`builtin:<pack_id>` 的 pack_id 与 manifest 自身约束一致。
_BUILTIN_REF_RE = re.compile(r"^builtin:[a-z][a-z0-9_]{2,31}$")
#: 030 FR-043：包内相对路径只允许正向段，禁止空段 / `.` / `..` / 反斜杠。
_REF_PARTS_INVALID = ("", ".", "..")


def is_safe_pack_ref(ref: str) -> bool:
    """`builtin:<pack_id>` 或包内相对路径；绝对路径 / `..` / 反斜杠一律不合法。

    符号链接逃逸无法在纯字符串层判定，由 `packs.loader` 在解析时用
    `Path.resolve()` 相对包目录复核（T013）。
    """
    value = str(ref or "").strip()
    if not value:
        return False
    if value.startswith("builtin:"):
        return bool(_BUILTIN_REF_RE.match(value))
    if value.startswith(("/", "\\")) or "\\" in value:
        return False
    return all(part not in _REF_PARTS_INVALID for part in value.split("/"))


class LocalizedText(BaseModel):
    model_config = ConfigDict(extra="forbid")

    zh: str = Field(min_length=1)
    en: str = Field(min_length=1)

    def for_lang(self, lang: str) -> str:
        return self.en if str(lang).lower().startswith("en") else self.zh


class ToolDecl(BaseModel):
    """包声明的工具。`layer` 是宪法原则 III 在扩展面的唯一载体。"""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    layer: ToolLayer
    readonly: Literal[True] = True


class EventTypeDecl(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    name: LocalizedText
    severity: str = Field(min_length=1)
    guidance: LocalizedText


class EvaluationDecl(BaseModel):
    model_config = ConfigDict(extra="forbid")

    baseline: dict[str, Any] | None = None


class CriteriaCriterionDoc(BaseModel):
    """判据条目（与 031 contracts/criteria.schema.json 对齐）。"""

    model_config = ConfigDict(extra="forbid")

    code: str = Field(pattern=r"^[PN][0-9]{1,2}$")
    kind: Literal["positive", "negative"]
    text_zh: str = Field(min_length=1)
    text_en: str = Field(min_length=1)


class VerdictCriteriaDoc(BaseModel):
    """一份裁决判据（场景包资产，031 FR-005/FR-010）。"""

    model_config = ConfigDict(extra="forbid")

    criteria_id: str = Field(pattern=r"^[a-z0-9]+([._-][a-z0-9]+)*$")
    version: str = Field(pattern=r"^[0-9]+\.[0-9]+$")
    subject_zh: str = Field(min_length=1)
    subject_en: str = Field(min_length=1)
    field: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    tier: Literal["gate", "verdict", "narrative"]
    positive: list[CriteriaCriterionDoc] = Field(min_length=1)
    negative: list[CriteriaCriterionDoc] = Field(min_length=1)
    counterfactual: dict[str, str]
    quote_hint_zh: str = Field(min_length=1)
    quote_hint_en: str = Field(min_length=1)

    @model_validator(mode="after")
    def _check(self) -> "VerdictCriteriaDoc":
        for key in ("question_zh", "question_en", "yes_zh", "yes_en", "no_zh", "no_en"):
            if not str(self.counterfactual.get(key) or "").strip():
                raise ValueError(f"反事实字段 {key} 不能为空（031 FR-005 / 宪法 IV）")
        return self


def validate_criteria_doc(doc: dict) -> VerdictCriteriaDoc:
    """校验一份判据文档；不完整时抛 ValueError（附缺项原因）。"""
    return VerdictCriteriaDoc(**doc)


class VerdictDecl(BaseModel):
    """031 FR-011：包内声明的裁决能力（判据引用 + 档位）。"""

    model_config = ConfigDict(extra="forbid")

    criteria_ref: list[str] = Field(min_length=1)
    tiers: list[Literal["gate", "verdict", "narrative"]] = Field(min_length=1)
    require_evidence: bool = True

    @model_validator(mode="after")
    def _check(self) -> "VerdictDecl":
        for ref in self.criteria_ref:
            if not re.match(r"^[a-z0-9]+([._-][a-z0-9]+)*@[0-9]+\.[0-9]+$", ref):
                raise ValueError(f"criteria_ref 必须是 id@x.y：{ref}")
        return self


class PackManifestV2(BaseModel):
    """包的唯一声明（制品）。`content_hash` 由安装时计算，不参与自身哈希。"""

    model_config = ConfigDict(extra="forbid")

    manifest_version: ManifestVersion = "2"
    pack_id: str = Field(pattern=r"^[a-z][a-z0-9_]{2,31}$")
    kind: PackKind
    #: 执行口径包的运行形态：analyze（事件分析）/ statistics（台账统计）/
    #: monitoring（区域监测）/ film（叙事索引：镜头→场景→幕 + 角色簇）。
    #: 统计、监测与电影包都没有事件类型清单，这是合法的。
    analysis_mode: AnalysisMode = ""
    name: LocalizedText
    description: LocalizedText
    version: str = Field(pattern=r"^\d+\.\d+\.\d+$")
    maturity: Maturity
    requires_platform: str = ""
    requires_capabilities: list[str] = Field(default_factory=list)
    uses_free_signals: bool
    free_signal_stages: list[str] = Field(default_factory=list)
    tools: list[ToolDecl] = Field(default_factory=list)
    event_types: list[EventTypeDecl] = Field(default_factory=list)
    thresholds: dict[str, float] = Field(default_factory=dict)
    measure_criteria: dict[str, float] = Field(default_factory=dict)
    prompts: list[str] = Field(default_factory=list)
    evaluation: EvaluationDecl | None = None
    #: 仅内置包可声明；外部包带 entrypoint 由 loader 拒绝（FR-004）。
    entrypoint: str = ""
    #: 030 FR-043：`kind=workflow|hybrid` 必填。取值是 `builtin:<pack_id>`
    #: 或包内相对路径（如 `playbook.yaml`），由 `packs.loader` 解析并做逃逸检查。
    playbook_ref: str = ""
    #: 030 FR-043：可选的 agent 策略文件引用（同一套解析规则，不强制存在）。
    agent_policy_ref: str = ""
    #: 031 FR-011：可选的裁决能力声明（判据引用 + 档位）；缺省表示本包不做模型裁决。
    verdict: VerdictDecl | None = None
    content_hash: str = ""

    @model_validator(mode="after")
    def _check(self) -> "PackManifestV2":
        if self.requires_platform and not re.match(VERSION_SPEC_RE, self.requires_platform):
            raise ValueError(
                f"requires_platform={self.requires_platform!r} 不合法；"
                "只支持 '>=x.y.z' 或 '>=x.y.z,<a.b.c'"
            )
        if self.uses_free_signals and not self.free_signal_stages:
            raise ValueError(
                "uses_free_signals=true 时必须声明 free_signal_stages（宪法原则 II / FR-028）"
            )
        if self.maturity == "auto" and not (self.evaluation and self.evaluation.baseline):
            raise ValueError(
                "maturity=auto 必须有 evaluation.baseline（沿用 011 pack_eval_required 语义 / FR-009）"
            )
        if (self.kind == "execution"
                and self.analysis_mode not in ("statistics", "monitoring", "film")
                and not self.event_types):
            raise ValueError(
                "kind=execution 且 analysis_mode 非 statistics/monitoring/film 时，"
                "event_types 不能为空（FR-001）"
            )
        ids = [e.id for e in self.event_types]
        dup = sorted({i for i in ids if ids.count(i) > 1})
        if dup:
            raise ValueError(f"事件类型 id 重复：{dup}")
        bad_prompt = [p for p in self.prompts if not _PROMPT_RE.match(p)]
        if bad_prompt:
            raise ValueError(f"prompts 必须是 panoptes.* 版本引用：{bad_prompt}")
        if self.entrypoint and not self.entrypoint.startswith("panoptes."):
            raise ValueError(f"entrypoint 必须是 panoptes.* 点分路径：{self.entrypoint!r}")
        # 030 FR-043：流程包/混合包必须指向一份 Playbook。
        if self.kind in ("workflow", "hybrid") and not self.playbook_ref:
            raise ValueError(
                "kind=workflow|hybrid 必须声明 playbook_ref（builtin:<pack_id> 或包内相对路径）。"
                " kind=workflow|hybrid requires playbook_ref (builtin:<pack_id> or a pack-relative path)."
            )
        for label, ref in (
            ("playbook_ref", self.playbook_ref),
            ("agent_policy_ref", self.agent_policy_ref),
        ):
            if ref and not is_safe_pack_ref(ref):
                raise ValueError(
                    f"{label}={ref!r} 不合法：只允许 builtin:<pack_id> 或包内相对路径，"
                    "禁止绝对路径、'..' 与反斜杠。"
                    f" {label}={ref!r} is invalid: only builtin:<pack_id> or a pack-relative path;"
                    " absolute paths, '..' and backslashes are rejected."
                )
        return self

    def event_ids(self) -> list[str]:
        return [e.id for e in self.event_types]

    def declared_layers(self) -> dict[str, str]:
        return {t.name: t.layer for t in self.tools}


def manifest_schema() -> dict[str, Any]:
    """由模型导出 JSON Schema（模型是源，schema 是产物）。"""
    return PackManifestV2.model_json_schema()


#: `pack-manifest.schema.json` 的发布版头（纯模型产物只含 `$defs` 起的内容）。
SCHEMA_DIALECT = "https://json-schema.org/draft/2020-12/schema"
SCHEMA_ID = "https://panoptes.local/schemas/pack-manifest.schema.json"


def manifest_published_schema() -> dict[str, Any]:
    """带 `$schema` / `$id` 的发布版 schema（两份契约文件必须同一次导出）。"""
    return {"$schema": SCHEMA_DIALECT, "$id": SCHEMA_ID, **manifest_schema()}


def export_contracts(out: str | Path) -> list[Path]:
    """写出 `pack-manifest.model.schema.json` 与 `pack-manifest.schema.json`。"""
    target = Path(out)
    target.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for name, payload in (
        ("pack-manifest.model.schema.json", manifest_schema()),
        ("pack-manifest.schema.json", manifest_published_schema()),
    ):
        path = target / name
        path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        written.append(path)
    return written


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="导出 PackManifestV2 JSON Schema")
    ap.add_argument("--out", default="specs/029-extension-contract/contracts")
    args = ap.parse_args(argv)
    for path in export_contracts(args.out):
        print(f"written: {path}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
