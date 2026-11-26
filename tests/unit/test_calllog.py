"""007 逐笔台账：并发写行完整、坏行可跳过。"""

from __future__ import annotations

import json
import sys
import threading
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from panoptes.llm.calllog import log_call, read_calls  # noqa: E402


def test_calllog_appends_complete_lines_under_concurrency(tmp_path: Path):
    path = tmp_path / "llm_calls.jsonl"

    def worker(i: int) -> None:
        log_call(path, {"stage": "P1", "model": f"m{i % 3}", "input_tokens": i})

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(24)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    rows = read_calls(path)
    assert len(rows) == 24
    assert [r["seq"] for r in rows] == list(range(1, 25))
    assert all({"ts", "stage", "model", "input_tokens"} <= set(r) for r in rows)
    # 每行都是合法 JSON（不会因并发写出现半行）
    for line in path.read_text(encoding="utf-8").splitlines():
        assert json.loads(line)


def test_calllog_ignores_broken_lines_and_missing_file(tmp_path: Path):
    path = tmp_path / "ledger.jsonl"
    path.write_text('{"seq":1,"stage":"P1"}\nnot-json\n{"seq":2,"stage":"P2"}\n', encoding="utf-8")
    assert [r["stage"] for r in read_calls(path)] == ["P1", "P2"]
    assert read_calls(tmp_path / "missing.jsonl") == []
    assert read_calls(None) == []


def test_calllog_write_failure_does_not_raise(tmp_path: Path):
    # 路径的父级是文件 → 无法创建目录；台账失败必须被吞掉，不能中断分析
    blocker = tmp_path / "blocker"
    blocker.write_text("x", encoding="utf-8")
    log_call(blocker / "llm_calls.jsonl", {"stage": "P1"})
