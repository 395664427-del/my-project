"""043 T172：会话路径的类型化覆盖与内容复核的已知缺口。

这些是**已定位、尚未修复**的缺口的钉子测试：它们现在必须失败（xfail），
一旦有人接通，strict xfail 会让测试失败并提醒摘掉标记。
"""

from __future__ import annotations

import pathlib
import tempfile
from typing import Any

import pytest

from panoptes.agent import core
from panoptes.agent.session.store import InvestigationSessionStore
from panoptes.evidence.coverage import CoverageCube

pytestmark = pytest.mark.integration

sys_path = str(pathlib.Path(__file__).resolve().parents[1])
import sys

if sys_path not in sys.path:
    sys.path.insert(0, sys_path)


def _session_and_cube(tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch):
    import test_session_single_loop as fixtures

    settings, db, videos = fixtures._platform(tmp_path, monkeypatch)
    fake = fixtures.FakeObservationDrivenReAct()
    holder: dict[str, Any] = {"kind": "video_qa"}
    core.handle_turn(
        db, settings, None,
        tenant_id=videos[0]["tenant_id"], user_id=videos[0]["user_id"],
        conversation_id="probe_typed_coverage",
        text=fixtures.REQUEST_TEXT["video_qa"], lang="zh",
        video_ids=[videos[0]["id"]], run_id="run_probe_typed_coverage",
        session_turn_runner=fixtures._runner(fake, holder),
        session_tools=fixtures._descriptors(fake),
    )
    store = InvestigationSessionStore(
        db, tenant_id=videos[0]["tenant_id"], user_id=videos[0]["user_id"])
    sessions = store.list_sessions()
    working_set = store.current_working_set(sessions[0]["investigation_id"])
    return working_set


def test_live_session_cube_carries_typed_coverage_records(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    """T172：会话路径必须产出类型化覆盖（工具 → 会话的覆盖契约）。

    这条断言原本是一条 strict xfail 的缺口钉子；接通后 XPASS 强制把它转成
    真断言——否则"缺口已修"这件事本身没有留下任何证据。
    """
    working_set = _session_and_cube(tmp_path, monkeypatch)
    cube = dict(working_set.coverage_cube or {})
    assert cube.get("records"), "会话路径的类型化覆盖记录为空"
    assert cube.get("source_observations"), "会话路径没有覆盖记录的源观测"
    restored = CoverageCube.from_snapshot(cube)
    assert restored.records, "还原后的权威立方体没有任何 CoverageObservation"


@pytest.mark.xfail(
    strict=True,
    reason="043 T172 未完成：四层复核的 adjudicate_candidate 在生产路径没有调用者，"
           "内容层的执行状态一律 not_performed，默认路径因此拿不到 answered。",
)
def test_production_path_actually_runs_the_content_review(
    tmp_path: pathlib.Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    from panoptes.agent.session import review_adjudication

    calls: list[str] = []
    original = review_adjudication.adjudicate_candidate

    def _tracked(*args: Any, **kwargs: Any):
        calls.append("adjudicate_candidate")
        return original(*args, **kwargs)

    monkeypatch.setattr(review_adjudication, "adjudicate_candidate", _tracked)
    working_set = _session_and_cube(tmp_path, monkeypatch)
    assert working_set is not None
    assert calls, "生产路径没有调用四层复核裁决"
