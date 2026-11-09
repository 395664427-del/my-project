"""032 契约：勘查六份 JSON Schema 的可解析性、副本一致性与行为门禁。

三条断言线：
1. **副本一致**：运行时的 `src/panoptes/agent/loop/schemas/` 必须与设计真值
   `specs/032-analyst-agent-core/contracts/` 逐字节相同（哈希比对）。不同步即失败，
   避免"schema 改了运行时没改"。
2. **schema 合法**：每份都通过 draft 2020-12 metaschema 自检。
3. **行为门禁**：关键约束不是写在文档里的愿望，而是校验器真的会拒。
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from panoptes.agent.loop import schema as contract

pytestmark = pytest.mark.contract

REPO = Path(__file__).resolve().parents[2]
SPEC_CONTRACTS = REPO / "specs" / "032-analyst-agent-core" / "contracts"
RUNTIME_SCHEMAS = REPO / "src" / "panoptes" / "agent" / "loop" / "schemas"


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.mark.parametrize("filename", contract.SCHEMA_FILENAMES)
def test_runtime_schema_is_identical_to_design_copy(filename: str) -> None:
    design = SPEC_CONTRACTS / filename
    runtime = RUNTIME_SCHEMAS / filename
    assert design.is_file(), f"设计副本缺失: {design}"
    assert runtime.is_file(), f"运行时副本缺失: {runtime}"
    assert _sha256(design) == _sha256(runtime), (
        f"{filename} 运行时副本与设计真值不一致；先同步再提交"
    )


def test_all_schemas_pass_draft_2020_12_metaschema() -> None:
    assert contract.selftest() == {name: True for name in contract.SCHEMAS}


def test_schema_ids_are_stable() -> None:
    for short in contract.SCHEMAS:
        assert contract.schema_version(short).startswith("https://panoptes.local/schemas/")


# --------------------------------------------------------------------------
# 行为门禁
# --------------------------------------------------------------------------

_VALID_ACTION = {
    "op": "focus",
    "args": {"span": {"t_start": 12.0, "t_end": 18.0}, "fps": 8},
    "why": {"text": "目录提示 12:41 有聚集", "lang": "zh"},
    "expect": {"text": "看到倒地瞬间", "lang": "zh"},
    "purpose": "explore",
}


def test_action_accepts_a_minimal_valid_action() -> None:
    contract.validate(_VALID_ACTION, "action")


def test_action_rejects_unknown_primitive() -> None:
    bad = {**_VALID_ACTION, "op": "hover"}
    with pytest.raises(contract.ContractError):
        contract.validate(bad, "action")


def test_action_requires_reason_and_expectation() -> None:
    for field in ("why", "expect"):
        bad = {k: v for k, v in _VALID_ACTION.items() if k != field}
        with pytest.raises(contract.ContractError):
            contract.validate(bad, "action")


def test_answer_rejects_empty_claims() -> None:
    """FR-028：没有结论不是"合格的空答案"，是非法载荷。"""
    bad = {
        "investigation_id": "inv_1", "answer_version": 1,
        "role_id": "investigator", "prompt_version": "inv@1.0",
        "claims": [], "gaps": [], "corrections": [],
        "coverage": {}, "limitations_zh": [], "limitations_en": [],
        "budget_summary": {
            "preset": "standard", "used": {"tokens": 1}, "ratio": 0.1,
            "expansions": [], "stopped_by_budget": False,
        },
    }
    with pytest.raises(contract.ContractError):
        contract.validate(bad, "answer")


def test_answer_requires_bilingual_limitations() -> None:
    """宪法 IV：面向用户的局限说明必须双语，缺一即非法。"""
    bad = {
        "investigation_id": "inv_1", "answer_version": 1,
        "role_id": "investigator", "prompt_version": "inv@1.0",
        "claims": [{"claim_id": "c1"}], "gaps": [], "corrections": [],
        "coverage": {}, "limitations_zh": ["未看 0–120s"],
        "budget_summary": {
            "preset": "standard", "used": {"tokens": 1}, "ratio": 0.1,
            "expansions": [], "stopped_by_budget": False,
        },
    }
    with pytest.raises(contract.ContractError):
        contract.validate(bad, "answer")


def test_evidence_pointer_requires_observation_id() -> None:
    """FR-041：时间区间必须有观测标识；只有时间戳不算证据。"""
    bad = {"t_start": 1.0, "t_end": 2.0, "source": "vision", "frame_range": [10, 20]}
    with pytest.raises(contract.ContractError):
        contract.validate(bad, "evidence-pointer")


def test_progress_event_requires_budget_and_coverage_delta() -> None:
    good = {
        "investigation_id": "inv_1", "seq": 1, "step": 1, "op": "catalog",
        "budget_used": {"tokens": 0, "wall_s": 0.0, "cpu_s": 0.0, "frames": 0},
        "coverage_delta": {"inspected": [], "indexed": [], "failed": []},
        "ts": "2026-11-09T00:00:00Z",
    }
    contract.validate(good, "progress-event")
    for field in ("budget_used", "coverage_delta", "ts"):
        bad = {k: v for k, v in good.items() if k != field}
        with pytest.raises(contract.ContractError):
            contract.validate(bad, "progress-event")


def test_investigation_state_requires_free_signal_flag_when_running() -> None:
    """宪法 II 的机械落法：running 状态必须有免费信号留痕（research R11）。"""
    base = {
        "schema_version": "investigation.state@1",
        "investigation_id": "inv_1", "state_version": 1, "status": "running",
        "role": "investigator", "question": {"text_zh": "有没有值得看的事"},
        "scope": {"video_id": "v1", "duration_s": 1200.0},
        "observations": [], "entities": [], "findings": [], "falsified": [],
        "open_questions": [], "coverage": {}, "visited": [],
        "budget": {}, "steps": [],
    }
    with pytest.raises(contract.ContractError):
        contract.validate(base, "investigation-state")
