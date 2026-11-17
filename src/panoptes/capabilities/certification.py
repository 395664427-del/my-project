"""043 T147 fail-closed domain-skill certification checklist.

This module evaluates evidence; it never creates quality evidence and has no API
for writing a ``certified`` flag.  Only real execution artifacts owned by T147 or
T159 can satisfy a requirement.  Unit tests, fixtures, demos and mechanism runs
remain candidates even when every field has the expected shape.
"""
from __future__ import annotations

import copy
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any, Literal

CERTIFICATION_REQUIREMENTS = (
    "independent_gt",
    "simple_baselines",
    "bilingual",
    "human_review",
    "canary",
    "rollback",
    "evidence_inventory",
)
REQUIRED_BASELINE_IDS = frozenset({
    "single_frame",
    "uniform_frames",
    "fixed_window_pipeline",
    "dense_full_clip",
    "no_memory",
    "no_index",
    "no_verifier",
})
REAL_CERTIFICATION_TASKS = frozenset({"T147", "T159"})
_REAL_SOURCES = frozenset({"real_execution", "real_t147", "real_t159"})
_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")

_REQUIREMENT_TEXT = {
    "independent_gt": {
        "zh": "独立人工原始媒体 GT，冻结、双标/裁决且无系统输出或源组泄漏。",
        "en": "Frozen independent human raw-media GT with double annotation/adjudication and no system-output or source-group leakage.",
    },
    "simple_baselines": {
        "zh": "同模型同预算的简单基线与 SC-003/008/009/020 等价真实质量报告。",
        "en": "Same-model, same-budget simple baselines and real equivalent SC-003/008/009/020 quality reports.",
    },
    "bilingual": {
        "zh": "中英文产物完整且经双语审查。",
        "en": "Complete Chinese and English artifacts with a passed bilingual review.",
    },
    "human_review": {
        "zh": "独立复核者实际读取像素与原始产物并留下通过记录。",
        "en": "An independent reviewer actually reads pixels and raw artifacts and records a pass.",
    },
    "canary": {
        "zh": "限定 cohort 的真实灰度与 parity 通过，且可随时回滚。",
        "en": "A real restricted-cohort canary passes parity and remains rollback-ready.",
    },
    "rollback": {
        "zh": "回滚方案经过演练，保留证据并恢复唯一执行器。",
        "en": "A rollback drill preserves evidence and restores the single executor.",
    },
    "evidence_inventory": {
        "zh": "配置、原始逐例结果和全部证据引用的完整清单与摘要。",
        "en": "A complete inventory of configuration, raw per-case results and every evidence reference/digest.",
    },
}


@dataclass(frozen=True)
class ChecklistResult:
    requirement: str
    status: Literal["passed", "rejected", "missing"]
    accepted_evidence_ids: tuple[str, ...] = ()
    reasons: tuple[dict[str, str], ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "requirement": self.requirement,
            "status": self.status,
            "accepted_evidence_ids": list(self.accepted_evidence_ids),
            "reasons": copy.deepcopy(list(self.reasons)),
            "text": copy.deepcopy(_REQUIREMENT_TEXT[self.requirement]),
        }


@dataclass(frozen=True)
class CertificationDecision:
    """Derived status only; callers cannot supply a desired certified state."""

    skill_id: str
    checklist: tuple[ChecklistResult, ...]
    status: Literal["candidate", "certified"] = field(init=False)
    gate_status: Literal["BLOCKED", "PASS"] = field(init=False)
    missing_requirements: tuple[str, ...] = field(init=False)

    def __post_init__(self) -> None:
        missing = tuple(item.requirement for item in self.checklist if item.status != "passed")
        passed = not missing and tuple(item.requirement for item in self.checklist) == CERTIFICATION_REQUIREMENTS
        object.__setattr__(self, "missing_requirements", missing)
        object.__setattr__(self, "status", "certified" if passed else "candidate")
        object.__setattr__(self, "gate_status", "PASS" if passed else "BLOCKED")

    @property
    def certified(self) -> bool:
        return self.status == "certified"

    def as_dict(self) -> dict[str, Any]:
        return {
            "schema_version": "panoptes.domain-certification-decision@1",
            "skill_id": self.skill_id,
            "status": self.status,
            "certified": self.certified,
            "gate_status": self.gate_status,
            "missing_requirements": list(self.missing_requirements),
            "checklist": [item.as_dict() for item in self.checklist],
            "evidence_policy": {
                "accepted_tasks": sorted(REAL_CERTIFICATION_TASKS),
                "mechanism_tests_are_not_real_evidence": True,
                "message": {
                    "zh": "certified 只能由真实 T147/T159 证据授予；机制测试与文档不能自动认证。",
                    "en": "Certified is granted only by real T147/T159 evidence; mechanism tests and documents cannot auto-certify.",
                },
            },
        }


def certification_checklist() -> tuple[dict[str, Any], ...]:
    """Return the versioned requirement template, with no completion implied."""

    return tuple(
        {
            "requirement": requirement,
            "text": copy.deepcopy(_REQUIREMENT_TEXT[requirement]),
            "accepted_evidence_tasks": sorted(REAL_CERTIFICATION_TASKS),
            "initial_status": "missing",
        }
        for requirement in CERTIFICATION_REQUIREMENTS
    )


def _reason(code: str, zh: str, en: str) -> dict[str, str]:
    return {"code": code, "zh": zh, "en": en}


def _nonempty(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _common_problems(evidence: Mapping[str, Any], *, duplicate: bool) -> list[dict[str, str]]:
    problems: list[dict[str, str]] = []
    source = evidence.get("source")
    task_id = evidence.get("task_id")
    if source not in _REAL_SOURCES or task_id not in REAL_CERTIFICATION_TASKS:
        problems.append(_reason(
            "real_t147_t159_evidence_required",
            "只接受真实 T147/T159 执行证据；机制测试、fixture、demo 和其他任务不能认证。",
            "Only real T147/T159 execution evidence is accepted; mechanism tests, fixtures, demos and other tasks cannot certify.",
        ))
    if source == "real_t147" and task_id != "T147" or source == "real_t159" and task_id != "T159":
        problems.append(_reason(
            "evidence_task_source_mismatch",
            "证据来源与任务编号不一致。",
            "The evidence source and task id do not match.",
        ))
    if evidence.get("status") != "passed":
        problems.append(_reason(
            "evidence_not_passed",
            "证据门尚未通过，不能按通过计算。",
            "The evidence gate has not passed and cannot count as a pass.",
        ))
    for field_name in ("evidence_id", "run_ref", "artifact_ref"):
        if not _nonempty(evidence.get(field_name)):
            problems.append(_reason(
                "evidence_reference_required",
                f"真实证据缺少 {field_name}。",
                f"Real evidence is missing {field_name}.",
            ))
    if not isinstance(evidence.get("sha256"), str) or not _SHA256_RE.fullmatch(evidence["sha256"]):
        problems.append(_reason(
            "evidence_digest_required",
            "真实证据必须带 64 位 SHA-256 内容摘要。",
            "Real evidence must carry a 64-hex SHA-256 content digest.",
        ))
    if not isinstance(evidence.get("details"), Mapping):
        problems.append(_reason(
            "evidence_details_required",
            "证据缺少结构化验收事实。",
            "The evidence lacks structured acceptance facts.",
        ))
    if duplicate:
        problems.append(_reason(
            "duplicate_evidence_id",
            "证据 ID 必须唯一，不能重复计数。",
            "Evidence ids must be unique and cannot be counted twice.",
        ))
    return problems


def _independent_gt(details: Mapping[str, Any]) -> list[dict[str, str]]:
    if (
        details.get("origin") == "human_raw_media"
        and details.get("system_output_seen") is False
        and isinstance(details.get("annotators"), int)
        and not isinstance(details.get("annotators"), bool)
        and details["annotators"] >= 2
        and _nonempty(details.get("adjudication_ref"))
        and _nonempty(details.get("dataset_ref"))
        and details.get("frozen") is True
        and details.get("source_group_leak_count") == 0
    ):
        return []
    return [_reason(
        "independent_gt_invalid",
        "GT 必须来自独立人工原始媒体，冻结、双标裁决、未看系统输出且源组零泄漏。",
        "GT must be independent human raw-media annotation, frozen, double-annotated/adjudicated, system-output-blind and source-group leak-free.",
    )]


def _simple_baselines(details: Mapping[str, Any]) -> list[dict[str, str]]:
    gates = details.get("equivalent_gates")
    valid = (
        isinstance(details.get("baseline_ids"), list)
        and REQUIRED_BASELINE_IDS <= set(details["baseline_ids"])
        and details.get("same_model") is True
        and details.get("same_budget") is True
        and details.get("fresh_protocol") is True
        and _nonempty(details.get("strongest_baseline_id"))
        and _nonempty(details.get("paired_report_ref"))
        and details.get("source_group_cluster_ci") is True
        and isinstance(gates, Mapping)
        and all(gates.get(gate) == "passed" for gate in ("SC-003", "SC-008", "SC-009", "SC-020"))
    )
    if valid:
        return []
    return [_reason(
        "simple_baseline_evidence_invalid",
        "必须保留七类基线、同模型同预算 fresh 配对、最强基线与聚类区间，并通过等价质量门。",
        "All seven baselines, same-model/budget fresh pairing, the strongest baseline, clustered intervals and equivalent quality gates are required.",
    )]


def _bilingual(details: Mapping[str, Any]) -> list[dict[str, str]]:
    coverage = details.get("coverage")
    if (
        _nonempty(details.get("zh_artifact_ref"))
        and _nonempty(details.get("en_artifact_ref"))
        and isinstance(coverage, (int, float))
        and not isinstance(coverage, bool)
        and float(coverage) == 1.0
        and details.get("review_status") == "passed"
    ):
        return []
    return [_reason(
        "bilingual_review_invalid",
        "双语产物与 100% 覆盖审查缺一不可。",
        "Both language artifacts and a passed 100% bilingual review are required.",
    )]


def _human_review(details: Mapping[str, Any]) -> list[dict[str, str]]:
    reads = details.get("content_reads")
    if (
        _nonempty(details.get("reviewer_id"))
        and details.get("independent_reviewer") is True
        and isinstance(reads, list)
        and bool(reads)
        and all(_nonempty(item) for item in reads)
        and details.get("verdict") == "passed"
        and _nonempty(details.get("review_record_ref"))
    ):
        return []
    return [_reason(
        "human_content_review_invalid",
        "人审必须独立、实际读取内容并有可追溯通过记录，不能只看文本或口头确认。",
        "Human review must be independent, actually read content and leave a traceable pass; text-only or verbal approval is insufficient.",
    )]


def _canary(details: Mapping[str, Any]) -> list[dict[str, str]]:
    if (
        _nonempty(details.get("canary_ref"))
        and _nonempty(details.get("cohort_ref"))
        and details.get("status") == "passed"
        and details.get("parity_status") == "passed"
        and details.get("rollback_ready") is True
    ):
        return []
    return [_reason(
        "canary_evidence_invalid",
        "需要真实限定灰度、parity 通过和可回滚证据。",
        "A real restricted canary, passed parity and rollback readiness are required.",
    )]


def _rollback(details: Mapping[str, Any]) -> list[dict[str, str]]:
    if (
        _nonempty(details.get("rollback_plan_ref"))
        and _nonempty(details.get("drill_ref"))
        and details.get("evidence_preserved") is True
        and details.get("single_executor_restored") is True
        and details.get("status") == "passed"
    ):
        return []
    return [_reason(
        "rollback_drill_invalid",
        "回滚必须经过演练，保留证据且恢复唯一执行器。",
        "Rollback must be drilled, preserve evidence and restore the single executor.",
    )]


def _inventory(
    details: Mapping[str, Any],
    evidence: Mapping[str, Any],
    accepted: Mapping[str, Mapping[str, Any]],
) -> list[dict[str, str]]:
    entries = details.get("entries")
    if not isinstance(entries, list) or details.get("complete") is not True \
            or not _nonempty(details.get("config_hash")) or not _nonempty(details.get("raw_results_ref")):
        return [_reason(
            "evidence_inventory_invalid",
            "证据清单必须完整并包含配置与原始逐例结果。",
            "The inventory must be complete and include configuration and raw per-case results.",
        )]
    by_id = {
        item.get("evidence_id"): item
        for item in entries
        if isinstance(item, Mapping) and _nonempty(item.get("evidence_id"))
    }
    if len(by_id) != len(entries) or set(by_id) != set(accepted):
        return [_reason(
            "evidence_inventory_coverage_mismatch",
            "清单必须逐项覆盖全部被接受证据，不能缺项或重复。",
            "The inventory must cover every accepted evidence item exactly once, without omissions or duplicates.",
        )]
    for evidence_id, item in by_id.items():
        expected = accepted[evidence_id]
        if item.get("artifact_ref") != expected.get("artifact_ref") \
                or item.get("sha256") != expected.get("sha256"):
            return [_reason(
                "evidence_inventory_digest_mismatch",
                "清单引用或摘要与原始证据不一致。",
                "An inventory reference or digest differs from the original evidence.",
            )]
    if evidence.get("requirement") != "evidence_inventory":
        return [_reason("evidence_inventory_kind_mismatch", "清单类型不匹配。", "Inventory kind mismatch.")]
    return []


_VALIDATORS = {
    "independent_gt": _independent_gt,
    "simple_baselines": _simple_baselines,
    "bilingual": _bilingual,
    "human_review": _human_review,
    "canary": _canary,
    "rollback": _rollback,
}


def evaluate_certification(
    skill_id: str,
    evidences: Iterable[Mapping[str, Any]],
) -> CertificationDecision:
    """Derive a certification decision from real T147/T159 artifacts, fail closed.

    No test result is read implicitly.  A caller must supply the actual evidence
    records and their content digests; labels such as ``mechanism_test`` never
    satisfy a requirement.  The function performs no writes, canary or cutover.
    """

    if not _nonempty(skill_id):
        raise ValueError("skill_id is required")
    items = list(evidences)
    if any(not isinstance(item, Mapping) for item in items):
        raise TypeError("certification evidence entries must be mappings")
    counts: dict[str, int] = {}
    for item in items:
        evidence_id = item.get("evidence_id")
        if _nonempty(evidence_id):
            counts[evidence_id] = counts.get(evidence_id, 0) + 1

    results: list[ChecklistResult] = []
    accepted: dict[str, Mapping[str, Any]] = {}
    for requirement in CERTIFICATION_REQUIREMENTS:
        candidates = [item for item in items if item.get("requirement") == requirement]
        if not candidates:
            results.append(ChecklistResult(
                requirement=requirement,
                status="missing",
                reasons=(_reason(
                    "real_evidence_missing",
                    "尚未提供该项真实 T147/T159 证据。",
                    "No real T147/T159 evidence has been supplied for this requirement.",
                ),),
            ))
            continue
        accepted_here: list[str] = []
        reasons: list[dict[str, str]] = []
        for evidence in candidates:
            problems = _common_problems(
                evidence,
                duplicate=counts.get(str(evidence.get("evidence_id")), 0) > 1,
            )
            details = evidence.get("details")
            if not problems and requirement == "evidence_inventory":
                problems = _inventory(details, evidence, accepted)
            elif not problems:
                problems = _VALIDATORS[requirement](details)
            if problems:
                reasons.extend(problems)
            else:
                evidence_id = str(evidence["evidence_id"])
                accepted_here.append(evidence_id)
                accepted[evidence_id] = evidence
        results.append(ChecklistResult(
            requirement=requirement,
            status="passed" if accepted_here else "rejected",
            accepted_evidence_ids=tuple(accepted_here),
            reasons=tuple(reasons),
        ))
    return CertificationDecision(skill_id=skill_id, checklist=tuple(results))


__all__ = [
    "CERTIFICATION_REQUIREMENTS",
    "REQUIRED_BASELINE_IDS",
    "REAL_CERTIFICATION_TASKS",
    "CertificationDecision",
    "ChecklistResult",
    "certification_checklist",
    "evaluate_certification",
]
