"""T009：A2 任务内帧时间戳必须等于真实抽帧时刻。

历史缺陷：任务绑定的 A2 观察把 `timestamps` 恒写成 0.0，导致所有 Observation
都声称发生在第 0 秒，引用点回视频永远跳到开头。这里同时验证文件名解析与
Observation 落库后的 `time.start_s`。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from panoptes.agent import core
from panoptes.platform.config import PlatformSettings
from panoptes.platform.db import Database


def test_frame_time_from_name_variants() -> None:
    assert core._frame_time_from_name(Path("f_0000_00s.jpg")) == 0.0
    assert core._frame_time_from_name(Path("f_0021_29s.jpg")) == pytest.approx(21.29)
    assert core._frame_time_from_name(Path("f_0003.20s.jpg")) == pytest.approx(3.2)
    assert core._frame_time_from_name(Path("contact_sheet.jpg")) is None


class _Resolved:
    configured = True
    vision = True
    vision_ok = True
    base_url = "http://127.0.0.1:9/v1"
    api_key = "test-key"
    source = "test"
    fast_model = "fast"
    strong_model = "strong"


class _VisionResult:
    ok = True
    text = "画面里有一辆白色 MPV。"
    input_tokens = 10
    output_tokens = 5
    truncated = False
    error = ""


def test_task_frames_carry_real_timestamps(tmp_path: Path, monkeypatch) -> None:
    run_dir = tmp_path / "run"
    frames = run_dir / "frames"
    frames.mkdir(parents=True)
    for name in ("f_0000_00s.jpg", "f_0021_29s.jpg"):
        (frames / name).write_bytes(b"\xff\xd8\xff\xd9")

    class _Client:
        def __init__(self, *_args, **_kwargs) -> None:
            pass

        def call_vision(self, *_args, **_kwargs):
            return _VisionResult()

    monkeypatch.setattr(core, "LLMClient", _Client)
    settings = PlatformSettings(var_dir=tmp_path / "var", repo_root=tmp_path)
    db = Database(tmp_path / "t.db")
    observations, cost, code = core._vision_observations(
        db, settings, resolved=_Resolved(), tenant_id="t1", user_id="u1",
        video={"id": "v1"}, question="画面里有什么？", time_range=None,
        lang="zh", run_id="run_test", task={"id": "task1", "run_dir": str(run_dir)},
    )
    assert code == ""
    assert cost["calls"] == 1
    times = sorted(obs.time.start_s for obs in observations)
    assert times == pytest.approx([0.0, 21.29])
    sources = {obs.content.attributes.get("frame_time_source") for obs in observations}
    assert sources == {"filename"}
    # 落库后读回仍保留真实时刻（不是只在内存里对）。
    stored = db.query("SELECT t_start FROM observations ORDER BY t_start")
    assert [float(row["t_start"]) for row in stored] == pytest.approx([0.0, 21.29])


def test_undated_frames_are_flagged_not_faked(tmp_path: Path, monkeypatch) -> None:
    run_dir = tmp_path / "run"
    frames = run_dir / "frames"
    frames.mkdir(parents=True)
    (frames / "evidence.jpg").write_bytes(b"\xff\xd8\xff\xd9")

    class _Client:
        def __init__(self, *_args, **_kwargs) -> None:
            pass

        def call_vision(self, *_args, **_kwargs):
            return _VisionResult()

    monkeypatch.setattr(core, "LLMClient", _Client)
    settings = PlatformSettings(var_dir=tmp_path / "var", repo_root=tmp_path)
    db = Database(tmp_path / "t.db")
    observations, _cost, _code = core._vision_observations(
        db, settings, resolved=_Resolved(), tenant_id="t1", user_id="u1",
        video={"id": "v1"}, question="画面里有什么？", time_range=None,
        lang="zh", run_id="run_test2", task={"id": "task1", "run_dir": str(run_dir)},
    )
    assert observations
    assert observations[0].content.attributes.get("frame_time_source") == "unknown"
