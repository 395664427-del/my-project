"""T110：五类抽检的确定性抽样与"未测不算通过"评分口径。"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "scripts" / "spotcheck.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("spotcheck", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _cases(count: int = 40) -> list[dict]:
    cases: list[dict] = []
    for sc in ("SC-021", "SC-023", "SC-024", "SC-025", "SC-027"):
        for index in range(count):
            cases.append(
                {
                    "case_id": f"{sc}-c{index:03d}",
                    "sc": sc,
                    "scene": "road" if index % 2 == 0 else "rail",
                    "source": "vision" if index % 3 else "measured",
                    "video_id": "v_demo",
                    "span": {"t_start": 0.0, "t_end": 10.0},
                }
            )
    return cases


def _write_cases(path: Path, cases: list[dict]) -> Path:
    path.write_text(
        "\n".join(json.dumps(case, ensure_ascii=False) for case in cases) + "\n",
        encoding="utf-8",
    )
    return path


def _write_sheet(path: Path, sheet: dict) -> Path:
    path.write_text(json.dumps(sheet, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


def _mark_all(sheet: dict, *, verdict: str = "pass", reviewer: str = "qa-01",
              evidence: dict | None = None) -> None:
    pointer = evidence or {"kind": "frame", "ref": "var/frames/demo.jpg", "t_start": 1.0, "t_end": 1.0}
    for sample in sheet["samples"]:
        sample["verdict"] = verdict
        sample["reviewer"] = reviewer
        sample["review_evidence"] = pointer


def test_new_same_seed_is_byte_identical(tmp_path) -> None:
    mod = _load_module()
    cases_path = _write_cases(tmp_path / "cases.jsonl", _cases())
    first = tmp_path / "sheet1.json"
    second = tmp_path / "sheet2.json"
    assert mod.main(["new", "--cases", str(cases_path), "--per-sc", "5", "--seed", "7",
                     "--out", str(first)]) == 0
    assert mod.main(["new", "--cases", str(cases_path), "--per-sc", "5", "--seed", "7",
                     "--out", str(second)]) == 0
    assert first.read_bytes() == second.read_bytes()
    sheet = json.loads(first.read_text(encoding="utf-8"))
    assert len(sheet["samples"]) == 25
    assert all(sample["verdict"] == "untested" for sample in sheet["samples"])


def test_different_seed_samples_differ(tmp_path) -> None:
    mod = _load_module()
    cases_path = _write_cases(tmp_path / "cases.jsonl", _cases())
    first = tmp_path / "sheet_seed7.json"
    second = tmp_path / "sheet_seed8.json"
    assert mod.main(["new", "--cases", str(cases_path), "--per-sc", "5", "--seed", "7",
                     "--out", str(first)]) == 0
    assert mod.main(["new", "--cases", str(cases_path), "--per-sc", "5", "--seed", "8",
                     "--out", str(second)]) == 0
    ids_first = {sample["sample_id"] for sample in json.loads(first.read_text())["samples"]}
    ids_second = {sample["sample_id"] for sample in json.loads(second.read_text())["samples"]}
    assert ids_first == ids_second  # sample_id 只是序号，不能用来判断抽样差异
    case_ids_first = {sample["case_id"] for sample in json.loads(first.read_text())["samples"]}
    case_ids_second = {sample["case_id"] for sample in json.loads(second.read_text())["samples"]}
    assert case_ids_first != case_ids_second


def test_stratified_sampling_covers_scenes() -> None:
    mod = _load_module()
    sheet = mod.sample_sheet(_cases(), per_sc=10, seed=7)
    sc021 = [sample for sample in sheet["samples"] if sample["sc"] == "SC-021"]
    assert {sample["scene"] for sample in sc021} == {"road", "rail"}


def test_untested_does_not_count_as_pass(tmp_path) -> None:
    mod = _load_module()
    sheet = mod.sample_sheet(_cases(), per_sc=2, seed=7)
    first = sheet["samples"][0]
    second = sheet["samples"][1]
    first["verdict"] = "pass"
    first["reviewer"] = "qa-01"
    first["review_evidence"] = {"kind": "frame", "ref": "var/frames/demo.jpg"}
    sheet_path = _write_sheet(tmp_path / "sheet.json", sheet)
    result_path = tmp_path / "result.json"
    assert mod.main(["score", "--sheet", str(sheet_path), "--out", str(result_path)]) == 1
    result = json.loads(result_path.read_text(encoding="utf-8"))
    category = next(row for row in result["categories"] if row["sc"] == first["sc"])
    assert category["pass"] == 1
    assert category["untested"] == 1
    assert category["sc_met"] is False
    assert category["status"] == "incomplete"
    assert result["overall"]["sc_met"] is False
    assert second["sample_id"] in result["untested_samples"]
    assert first["sample_id"] not in result["untested_samples"]


def test_all_pass_can_meet_sc(tmp_path) -> None:
    mod = _load_module()
    sheet = mod.sample_sheet(_cases(), per_sc=2, seed=7)
    _mark_all(sheet)
    sheet_path = _write_sheet(tmp_path / "sheet.json", sheet)
    result_path = tmp_path / "result.json"
    assert mod.main(["score", "--sheet", str(sheet_path), "--out", str(result_path)]) == 0
    result = json.loads(result_path.read_text(encoding="utf-8"))
    assert result["overall"]["status"] == "pass"
    assert result["overall"]["sc_met"] is True
    assert all(row["sc_met"] for row in result["categories"])


def test_pass_without_reviewer_or_evidence_is_unauditable(tmp_path) -> None:
    mod = _load_module()
    sheet = mod.sample_sheet(_cases(), per_sc=2, seed=7)
    _mark_all(sheet)
    sheet["samples"][0]["reviewer"] = ""
    sheet_path = _write_sheet(tmp_path / "sheet.json", sheet)
    result_path = tmp_path / "result.json"
    assert mod.main(["score", "--sheet", str(sheet_path), "--out", str(result_path)]) == 1
    result = json.loads(result_path.read_text(encoding="utf-8"))
    category = next(row for row in result["categories"] if row["sc"] == sheet["samples"][0]["sc"])
    assert category["unauditable"] == 1
    assert category["sc_met"] is False
    assert sheet["samples"][0]["sample_id"] in result["unauditable_samples"]


def test_unknown_verdict_is_treated_as_untested(tmp_path) -> None:
    mod = _load_module()
    sheet = mod.sample_sheet(_cases(), per_sc=2, seed=7)
    _mark_all(sheet)
    sheet["samples"][0]["verdict"] = "passed"
    sheet_path = _write_sheet(tmp_path / "sheet.json", sheet)
    result_path = tmp_path / "result.json"
    assert mod.main(["score", "--sheet", str(sheet_path), "--out", str(result_path)]) == 1
    result = json.loads(result_path.read_text(encoding="utf-8"))
    category = next(row for row in result["categories"] if row["sc"] == sheet["samples"][0]["sc"])
    assert category["untested"] == 1
    assert category["invalid"] == 1
    assert category["sc_met"] is False
    assert any("未知 verdict" in warning for warning in result["warnings"])


def test_shortfall_blocks_pass(tmp_path) -> None:
    mod = _load_module()
    cases = _cases(count=10)
    cases = [case for case in cases if case["sc"] == "SC-021"]
    cases_path = _write_cases(tmp_path / "cases.jsonl", cases)
    sheet_path = tmp_path / "sheet.json"
    assert mod.main(["new", "--cases", str(cases_path), "--per-sc", "5", "--seed", "7",
                     "--out", str(sheet_path)]) == 1  # 其余四类没有案例 -> 显式不足
    sheet = json.loads(sheet_path.read_text(encoding="utf-8"))
    _mark_all(sheet)
    _write_sheet(sheet_path, sheet)
    result_path = tmp_path / "result.json"
    assert mod.main(["score", "--sheet", str(sheet_path), "--out", str(result_path)]) == 1
    result = json.loads(result_path.read_text(encoding="utf-8"))
    assert result["overall"]["shortfall"] > 0
    assert result["overall"]["sc_met"] is False
    no_samples = [row for row in result["categories"] if row["status"] == "no_samples"]
    assert len(no_samples) == 4


def test_empty_cases_file_is_input_error(tmp_path) -> None:
    mod = _load_module()
    empty = tmp_path / "cases.jsonl"
    empty.write_text("\n", encoding="utf-8")
    assert mod.main(["new", "--cases", str(empty), "--out", str(tmp_path / "sheet.json")]) == 2
