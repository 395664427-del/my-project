"""T150：只读产物工具（报告导出 / 截图包）。"""

from __future__ import annotations

import json

from panoptes.agent.loop import artifact_tools as a


def _report_task(tmp_path):
    task = tmp_path / "task_1" / "run_1"
    task.mkdir(parents=True)
    (task / "report.zh.md").write_text("# 中文报告", encoding="utf-8")
    (task / "report.en.md").write_text("# English report", encoding="utf-8")
    (task / "report.md").write_text("# default", encoding="utf-8")
    return task


def test_report_export_prefers_requested_language(tmp_path) -> None:
    task = _report_task(tmp_path)
    zh = a.report_export(task, lang="zh")
    en = a.report_export(task, lang="en")
    assert zh["ok"] and en["ok"]
    assert zh["primary"].endswith("report.zh.md")
    assert en["primary"].endswith("report.en.md")
    assert zh["formats"] == ["md"]
    assert zh["languages"] == ["en", "zh"]


def test_report_export_is_honest_when_missing(tmp_path) -> None:
    missing_dir = a.report_export(tmp_path / "nope")
    assert missing_dir["ok"] is False and missing_dir["reason"] == "run_dir_missing"
    empty = tmp_path / "task_empty"
    empty.mkdir()
    got = a.report_export(empty)
    assert got["ok"] is False and got["reason"] == "report_missing"
    assert got["message"]["zh"] and got["message"]["en"]


def test_screenshot_bundle_collects_frames_and_contact_sheet(tmp_path) -> None:
    task = _report_task(tmp_path)
    (task / "frames").mkdir()
    for name in ("a.jpg", "b.png"):
        (task / "frames" / name).write_bytes(b"x")
    (task / "contact_sheet.jpg").write_bytes(b"x")

    got = a.screenshot_bundle(task)
    assert got["ok"] is True
    assert got["count"] == 3 and got["total"] == 3
    assert got["truncated"] is False


def test_screenshot_bundle_writes_manifest_when_asked(tmp_path) -> None:
    task = _report_task(tmp_path)
    (task / "frames").mkdir()
    for name in ("a.jpg", "b.jpg"):
        (task / "frames" / name).write_bytes(b"x")
    out = tmp_path / "bundle"

    got = a.screenshot_bundle(task, out_dir=out)
    assert got["ok"] is True
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["count"] == 2
    assert len(manifest["items"]) == 2
    assert (out / "a.jpg").exists() and (out / "b.jpg").exists()


def test_screenshot_bundle_truncates_explicitly(tmp_path) -> None:
    task = _report_task(tmp_path)
    (task / "frames").mkdir()
    for index in range(5):
        (task / "frames" / f"{index}.jpg").write_bytes(b"x")

    got = a.screenshot_bundle(task, limit=2)
    assert got["count"] == 2 and got["total"] == 5
    assert got["truncated"] is True


def test_screenshot_bundle_honest_when_no_frames(tmp_path) -> None:
    task = _report_task(tmp_path)
    got = a.screenshot_bundle(task)
    assert got["ok"] is False and got["reason"] == "no_frames"
    assert got["message"]["zh"] and got["message"]["en"]
