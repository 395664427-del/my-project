"""052 D1（T003）：contact_sheet 拼图工件引用去重。

复现 `agent_runtime._frame_coverage` 的 `idx // panels_per_sheet` 展开（96 时间点 →
24 张拼图、每张被引用 4 次），断言信封产出的 `artifact_refs` 无重复且回到 24 个、
timestamps 完整保留 96 个、并通过冻结 041 schema 的 `EvidenceRefs`（uniqueItems）校验。
现状红：重复引用写入轨迹被 `invalid_trace_event` 拒绝，≥90s 全局 scan 100% 失败。
"""
from __future__ import annotations

import copy
import json
import pathlib

from panoptes.agent.session.invocation import observation_envelope

SCHEMA_PATH = (
    pathlib.Path(__file__).resolve().parents[2]
    / "specs" / "041-run-trace-single-source" / "contracts" / "trace-event.schema.json"
)


class _FakeObservation:
    """Duck-typed typed Observation：信封只依赖 model_dump() 与 observation_id。"""

    def __init__(self, raw: dict) -> None:
        self._raw = raw
        self.observation_id = raw["observation_id"]

    def model_dump(self, mode: str = "json") -> dict:
        return copy.deepcopy(self._raw)


def _hex(i: int) -> str:
    return f"{i:064x}"


def _contact_sheet_obs(n_panels: int = 96, n_sheets: int = 24) -> _FakeObservation:
    sheets = [{"artifact_id": f"art_sheet_{i:03d}", "sha256": _hex(i)} for i in range(n_sheets)]
    panels_per_sheet = max(1, n_panels // n_sheets)
    refs: list[dict] = [
        sheets[min(len(sheets) - 1, idx // panels_per_sheet)]
        for idx in range(n_panels)
    ]
    raw = {
        "observation_id": "obs_052_contact_sheet",
        "observation_type": "frame_observation",
        "source_id": "v_test",
        "content_hash": _hex(9001),
        "semantic_status": "observed",
        "validity": {"state": "valid"},
        "window": {"t_start": 0.0, "t_end": 450.0},
        "timestamps": [round(450.0 * i / n_panels, 3) for i in range(n_panels)],
        "roi": None,
        "method": {"name": "scan", "parameters": {"layout": "contact_sheet"}},
        "payload": {"fields": {"tool": "scan", "layout": "contact_sheet"}},
        "raw_artifact_refs": refs,
    }
    return _FakeObservation(raw)


def test_contact_sheet_artifact_refs_deduped_to_unique_sheets():
    env = observation_envelope(_contact_sheet_obs())
    refs = env["artifact_refs"]
    ids = [r["id"] for r in refs]
    assert len(refs) == 24                    # 现状红：96
    assert len(set(ids)) == len(ids)          # 无重复（041 EvidenceRefs uniqueItems）
    assert ids == [f"art_sheet_{i:03d}" for i in range(24)]  # 保序


def test_contact_sheet_timestamps_fully_preserved():
    env = observation_envelope(_contact_sheet_obs())
    fields = env["typed_payload"]
    assert len(fields["timestamps"]) == 96    # 时间点一个不少；面板→拼图映射可由 panels_per_sheet 重建
    assert fields["layout"] == "contact_sheet"


def test_contact_sheet_refs_pass_frozen_schema_uniqueitems():
    import jsonschema

    schema = json.loads(SCHEMA_PATH.read_text())
    defs = schema.get("$defs") or {}
    validator = jsonschema.Draft202012Validator(
        {"$ref": "#/$defs/EvidenceRefs", "$defs": defs})
    env = observation_envelope(_contact_sheet_obs())
    errors = list(validator.iter_errors(env["artifact_refs"]))
    assert not errors                        # 现状红：uniqueItems 拒绝 96 个重复引用


def test_upstream_unique_refs_unchanged_by_dedupe():
    """上游本就无重复时逐条保留（不吞合法引用）。"""
    env = observation_envelope(_contact_sheet_obs(n_panels=4, n_sheets=4))
    assert [r["id"] for r in env["artifact_refs"]] == [
        f"art_sheet_{i:03d}" for i in range(4)
    ]
