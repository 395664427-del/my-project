"""Opsis P2：真实 ReAct 回环（本地 mock 模型）、越界回退与无凭证降级。"""

from __future__ import annotations

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from panoptes.config import RunConfig  # noqa: E402
from panoptes.llm.credentials import CredentialError, Gateway  # noqa: E402
from panoptes.models.budget import BudgetLedger  # noqa: E402
from panoptes.pipeline import agent_stage  # noqa: E402
from panoptes.platform.harness.runlog import read_agent_run  # noqa: E402
from panoptes.scenario import loader  # noqa: E402


def _items() -> list[dict]:
    return [
        {
            "candidate_id": "c0", "window": [10.0, 12.0], "verdict": "suspected",
            "confidence": 0.41, "dynamics": "两车距离快速缩小", "entities": ["画面左上的白色轿车"],
            "triggers": ["overlap_ambiguity"], "target_level": "L3c",
            "default_decision": "escalate", "allowed_decisions": ["escalate"],
        },
        {
            "candidate_id": "c1", "window": [20.0, 22.0], "verdict": "normal",
            "confidence": 0.83, "dynamics": "车流平稳", "entities": [],
            "triggers": [], "target_level": None,
            "default_decision": "reject", "allowed_decisions": ["reject"],
        },
    ]


def _mock_server(decision_for_c0: str = "escalate"):
    bodies: list[dict] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # noqa: A003
            pass

        def do_POST(self):  # noqa: N802
            n = int(self.headers.get("content-length") or 0)
            body = json.loads(self.rfile.read(n) or b"{}")
            bodies.append(body)
            has_tool = any(m.get("role") == "tool" for m in body.get("messages") or [])
            if not has_tool:
                msg = {"role": "assistant", "content": "", "tool_calls": [{
                    "id": "call_1", "type": "function",
                    "function": {"name": "get_p2_evidence", "arguments": "{}"}}]}
                finish = "tool_calls"
            else:
                decisions = [
                    {"candidate_id": "c0", "decision": decision_for_c0,
                     "reason": "画面重叠且置信度低，须由 L4 收口",
                     "evidence": ["window=10.0-12.0s", "confidence=0.41",
                                  "trigger=overlap_ambiguity"]},
                    {"candidate_id": "c1", "decision": "reject",
                     "reason": "车流平稳，无升档证据",
                     "evidence": ["window=20.0-22.0s", "verdict=normal"]},
                ]
                msg = {"role": "assistant",
                       "content": json.dumps({"decisions": decisions}, ensure_ascii=False)}
                finish = "stop"
            out = {"id": "chatcmpl-test", "object": "chat.completion", "created": 0,
                   "model": "mock", "choices": [{"index": 0, "message": msg,
                                                 "finish_reason": finish}],
                   "usage": {"prompt_tokens": 120, "completion_tokens": 30,
                             "total_tokens": 150}}
            raw = json.dumps(out).encode()
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, bodies


def _cfg(tmp_path: Path) -> RunConfig:
    return RunConfig(
        out_dir=tmp_path, pack="traffic", fast_model="mock", strong_model="mock",
        agent_decisions="auto", agent_log_path=tmp_path / "agent_run.jsonl",
        call_log_path=tmp_path / "llm_calls.jsonl", concurrency=1,
    )


def _ledger() -> BudgetLedger:
    return BudgetLedger(video_duration_s=60.0, max_calls_per_minute=40,
                        max_input_tokens_per_minute=400_000)


def _reset_runtime() -> None:
    if agent_stage._RUNTIME is not None:
        agent_stage._RUNTIME.shutdown()
        agent_stage._RUNTIME = None


def test_p2_decisions_run_two_model_turns_and_persist(monkeypatch, tmp_path):
    pytest.importorskip("openjiuwen")
    srv, bodies = _mock_server()
    monkeypatch.setenv("PANOPTES_AGENT_VERIFY_SSL", "0")
    monkeypatch.setattr(agent_stage, "get_gateway", lambda: Gateway(
        base_url=f"http://127.0.0.1:{srv.server_address[1]}/v1",
        api_key="test-key", source="test"))
    _reset_runtime()
    try:
        ledger = _ledger()
        result = agent_stage.decide_p2(
            _items(), cfg=_cfg(tmp_path), pack=loader.load("traffic"),
            ledger=ledger, l0_summary={"full_coverage": True, "spikes": []})
        assert result.engine_path == "openjiuwen.ReActAgent", result.error
        assert result.decisions["c0"]["decision"] == "escalate"
        assert result.decisions["c1"]["decision"] == "reject"
        assert ledger.calls == 1, "P2 裁决必须计入预算台账"
        assert ledger.input_tokens > 0, "SDK 回调应累计 P2 agent 的输入 token"
        from panoptes.llm.calllog import read_calls
        calls = read_calls(tmp_path / "llm_calls.jsonl")
        assert any(c.get("stage") == "P2_AGENT" for c in calls), calls
        assert len(bodies) >= 2, "必须经历 模型→工具→模型 两轮"
        assert any(
            any(t.get("function", {}).get("name") == "get_p2_evidence"
                for t in b.get("tools") or [])
            for b in bodies), "模型请求里必须有 P2 证据工具声明"

        payload = read_agent_run(tmp_path / "agent_run.jsonl")
        assert payload["run"]["role"] == "opsis"
        assert payload["run"]["engine_path"] == "openjiuwen.ReActAgent"
        assert payload["run"]["status"] == "succeeded"
        assert payload["run"]["usage"]["usage_available"] is True
        assert payload["run"]["usage"]["input_tokens"] > 0
        assert any(s.get("name") == "get_p2_evidence" for s in payload["steps"])
        assert {d["subject"] for d in payload["decisions"]} == {"c0", "c1"}
        c0 = next(d for d in payload["decisions"] if d["subject"] == "c0")
        assert c0["from_tier"] == "L2" and c0["to_tier"] == "L3c"
        assert c0["triggers"] == ["overlap_ambiguity"]
    finally:
        _reset_runtime()
        srv.shutdown()


def test_out_of_set_decision_falls_back_and_is_reported(monkeypatch, tmp_path):
    pytest.importorskip("openjiuwen")
    srv, _ = _mock_server(decision_for_c0="reject")  # c0 只允许 escalate
    monkeypatch.setenv("PANOPTES_AGENT_VERIFY_SSL", "0")
    monkeypatch.setattr(agent_stage, "get_gateway", lambda: Gateway(
        base_url=f"http://127.0.0.1:{srv.server_address[1]}/v1",
        api_key="test-key", source="test"))
    _reset_runtime()
    try:
        result = agent_stage.decide_p2(
            _items(), cfg=_cfg(tmp_path), pack=loader.load("traffic"),
            ledger=_ledger(), l0_summary={})
        assert result.decisions["c0"]["decision"] == "escalate"
        assert "not allowed" in result.error or "outside" in result.error
        payload = read_agent_run(tmp_path / "agent_run.jsonl")
        c0 = next(d for d in payload["decisions"] if d["subject"] == "c0")
        assert c0["decision"] == "escalate"
        assert "deterministic fallback" in c0["reason"]
    finally:
        _reset_runtime()
        srv.shutdown()


def test_missing_credentials_falls_back_without_calling_a_model(monkeypatch, tmp_path):
    pytest.importorskip("openjiuwen")

    def _no_gateway():
        raise CredentialError("no gateway configured")

    monkeypatch.setattr(agent_stage, "get_gateway", _no_gateway)
    result = agent_stage.decide_p2(
        _items(), cfg=_cfg(tmp_path), pack=loader.load("traffic"),
        ledger=_ledger(), l0_summary={})
    assert result.engine_path == "deterministic_fallback"
    assert result.decisions["c0"]["decision"] == "escalate"
    assert result.decisions["c1"]["decision"] == "reject"
    assert "credentials" in result.error
    payload = read_agent_run(tmp_path / "agent_run.jsonl")
    assert payload["run"]["status"] == "failed"
    assert "credentials" in payload["run"]["failure_reason"]


def test_decision_without_evidence_tool_call_is_rejected(monkeypatch, tmp_path):
    pytest.importorskip("openjiuwen")
    import json as _json
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # noqa: A003
            pass

        def do_POST(self):  # noqa: N802
            n = int(self.headers.get("content-length") or 0)
            self.rfile.read(n)
            msg = {"role": "assistant", "content": _json.dumps({"decisions": [
                {"candidate_id": "c0", "decision": "escalate", "reason": "no tool",
                 "evidence": ["invented"]},
                {"candidate_id": "c1", "decision": "reject", "reason": "no tool",
                 "evidence": ["invented"]},
            ]})}
            raw = _json.dumps({"id": "x", "object": "chat.completion", "created": 0,
                               "model": "mock", "choices": [{"index": 0, "message": msg,
                                                             "finish_reason": "stop"}],
                               "usage": {"prompt_tokens": 10, "completion_tokens": 5}}).encode()
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    monkeypatch.setenv("PANOPTES_AGENT_VERIFY_SSL", "0")
    monkeypatch.setattr(agent_stage, "get_gateway", lambda: Gateway(
        base_url=f"http://127.0.0.1:{srv.server_address[1]}/v1",
        api_key="test-key", source="test"))
    _reset_runtime()
    try:
        result = agent_stage.decide_p2(
            _items(), cfg=_cfg(tmp_path), pack=loader.load("traffic"),
            ledger=_ledger(), l0_summary={})
        assert result.decisions["c0"]["decision"] == "escalate"
        assert "get_p2_evidence" in result.error
        payload = read_agent_run(tmp_path / "agent_run.jsonl")
        assert payload["run"]["status"] == "failed"
        assert "get_p2_evidence" in payload["run"]["failure_reason"]
        assert any(s.get("kind") == "model" for s in payload["steps"]), \
            "失败前的模型调用步骤必须保留"
    finally:
        _reset_runtime()
        srv.shutdown()
