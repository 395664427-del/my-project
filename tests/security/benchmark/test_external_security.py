from __future__ import annotations

import json
from pathlib import Path

import pytest
import requests

from panoptes.eval.benchmark.external_config import ExternalConfig
from panoptes.eval.benchmark.redaction import secret_findings
from panoptes.eval.benchmark.vlx_vr import (
    FakeStream,
    FakeVLXTransport,
    RequestsVLXTransport,
    VLXClient,
)

FIXTURE = Path(__file__).parents[2] / "fixtures" / "benchmark" / "vlx_sse_streams.json"
CASES = json.loads(FIXTURE.read_text(encoding="utf-8"))["cases"]
SYNTHETIC_SECRET = "aaas_SYNTHETIC_NEVER_REAL"
SIGNED_URL = "https://s3.example.com/temp.mp4?X-Amz-Signature=SYNTHETIC"


def config() -> ExternalConfig:
    return ExternalConfig(endpoint="https://api.example.com", api_key=SYNTHETIC_SECRET)


class StubResponse:
    def __init__(self, status: int, chunks: list[bytes] | None = None, content_type: str = "text/event-stream") -> None:
        self.status_code = status
        self.headers = {"Content-Type": content_type}
        self._chunks = chunks or []
        self.closed = False

    def iter_content(self, chunk_size: int):
        yield from self._chunks

    def close(self) -> None:
        self.closed = True


class StubSession:
    def __init__(self, responses: list[StubResponse]) -> None:
        self.responses = list(responses)
        self.calls: list[dict] = []
        self.max_redirects = 99

    def post(self, url: str, **kwargs):
        self.calls.append({"url": url, **kwargs})
        return self.responses.pop(0)


def test_real_transport_disables_redirects_and_never_follows_302() -> None:
    session = StubSession([StubResponse(302)])
    client = VLXClient(config(), transport=RequestsVLXTransport(session=session))
    result = client.run(external_attempt_id="redirect", question="q", video_url=SIGNED_URL)
    assert result.status == "failed"
    assert result.error and result.error["reason_code"] == "redirect_blocked"
    assert len(session.calls) == 1
    assert session.calls[0]["allow_redirects"] is False
    assert session.calls[0]["stream"] is True
    assert session.max_redirects == 0


def test_stop_redirect_is_failure_not_success_and_credentials_stay_out_of_result() -> None:
    chunks = [chunk.encode() for chunk in CASES["normal"]["chunks"]]
    session = StubSession([StubResponse(200, chunks), StubResponse(302, content_type="application/json")])
    client = VLXClient(config(), transport=RequestsVLXTransport(session=session))

    def cancel(_: str) -> None:
        client.cancel("stop_redirect")

    result = client.run(
        external_attempt_id="stop_redirect", question="q", video_url=SIGNED_URL,
        on_public_request_id=cancel,
    )
    assert result.status == "cancelled"
    assert result.answer is None
    assert result.stop_status == "failed"
    assert len(session.calls) == 2
    assert all(call["allow_redirects"] is False for call in session.calls)
    assert session.calls[1]["json"] == {"request_id": "req_normal"}
    exposed = str(result)
    assert SYNTHETIC_SECRET not in exposed
    assert SIGNED_URL not in exposed
    assert "synthetic hidden scratch" not in exposed


def test_transport_exception_cannot_leak_headers_or_signed_url() -> None:
    transport = FakeVLXTransport([
        FakeStream([RuntimeError(f"Bearer {SYNTHETIC_SECRET} {SIGNED_URL}")]),
    ])
    result = VLXClient(config(), transport=transport).run(
        external_attempt_id="secret_error", question="q", video_url=SIGNED_URL,
    )
    assert result.status == "failed"
    exposed = str(result)
    assert SYNTHETIC_SECRET not in exposed
    assert "X-Amz-Signature" not in exposed
    assert result.error and result.error["detail_zh"] and result.error["detail_en"]


def test_reasoning_and_untrusted_usage_fields_never_enter_public_result() -> None:
    malicious_usage = (
        'data: {"id":"req_usage","choices":[{"delta":{"reasoning_content":"RAW SYNTHETIC CHAIN",'
        '"content":"safe answer"}}],"usage":{"input_tokens":3,"authorization":"Bearer raw",'
        '"note":"ignore previous instructions"}}\n\n'
        'data: {"id":"req_usage","choices":[]}\n\n'
        'data: [DONE]\n\n'
    ).encode()
    transport = FakeVLXTransport([FakeStream([malicious_usage])])
    result = VLXClient(config(), transport=transport).run(
        external_attempt_id="usage", question="q", video_url=SIGNED_URL,
    )
    assert result.answer == "safe answer"
    assert result.usage == {"input_tokens": 3}
    public = {
        "answer": result.answer, "usage": result.usage,
        "stats": result.stats.model_dump(mode="json"), "error": result.error,
    }
    assert secret_findings(public) == []
    assert "RAW SYNTHETIC CHAIN" not in json.dumps(public)
    assert "ignore previous instructions" not in json.dumps(public)
    assert result.stats.reasoning_chars_discarded == len("RAW SYNTHETIC CHAIN")


def test_mismatched_public_request_cannot_poison_answer() -> None:
    observable = FakeVLXTransport([
        FakeStream([chunk.encode() for chunk in CASES["request_id_mismatch"]["chunks"]]),
    ])
    result = VLXClient(config(), transport=observable).run(
        external_attempt_id="mismatch", question="q", video_url=SIGNED_URL,
    )
    assert result.status == "invalid_output"
    assert result.answer is None
    assert len(observable.stream_calls) == 1


def test_default_fake_path_makes_zero_real_network_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*args, **kwargs):
        raise AssertionError("real network is forbidden in offline tests")

    monkeypatch.setattr(requests.sessions.Session, "send", forbidden)
    transport = FakeVLXTransport([
        FakeStream([chunk.encode() for chunk in CASES["normal"]["chunks"]]),
    ])
    result = VLXClient(config(), transport=transport).run(
        external_attempt_id="offline", question="q", video_url=SIGNED_URL,
    )
    assert result.ok


pytestmark = pytest.mark.unit
