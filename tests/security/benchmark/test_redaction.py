from __future__ import annotations

import json
from pathlib import Path

import pytest

from panoptes.eval.benchmark.redaction import assert_sanitized, redact_text, sanitize, secret_findings
from panoptes.eval.benchmark.store import ImmutableArtifactStore


def test_redaction_removes_fake_secrets_signed_urls_and_reasoning() -> None:
    value = {
        "api_key": "aaas_FAKE_FAKE_FAKE_FAKE",
        "Authorization": "Bearer FAKE_FAKE_FAKE_FAKE",
        "reasoning_content": "raw private chain of thought",
        "nested": {"url": "https://example.com/video.mp4?X-Amz-Signature=FAKE123&part=1"},
    }
    cleaned = sanitize(value)
    assert cleaned["api_key"] == "[REDACTED]"
    assert cleaned["reasoning_content"] == "[REDACTED]"
    assert "FAKE123" not in cleaned["nested"]["url"]
    assert_sanitized(cleaned)
    assert secret_findings(value)


def test_redact_text_preserves_non_secret_context() -> None:
    text = redact_text("call https://example.com/v.mp4?part=1 with Bearer FAKE_FAKE_FAKE")
    assert "part=1" in text
    assert "Bearer FAKE" not in text


def test_store_is_append_only_hash_bound_and_replayable(tmp_path: Path) -> None:
    store = ImmutableArtifactStore(tmp_path / "artifacts")
    store.append("similarity", {"pair_id": "pair_1", "score": 1}, key="pair_1")
    store.append("similarity", {"pair_id": "pair_2", "score": 0}, key="pair_2")
    with pytest.raises(ValueError, match="duplicate append key"):
        store.append("similarity", {"pair_id": "pair_1", "score": 0}, key="pair_1")
    assert len(store.records("similarity")) == 2
    assert store.replay("similarity") == store.replay("similarity")
    target = tmp_path / "artifacts" / "similarity.jsonl"
    rows = [json.loads(line) for line in target.read_text().splitlines()]
    rows[0]["score"] = 99
    target.write_text("\n".join(json.dumps(row) for row in rows) + "\n")
    with pytest.raises(ValueError, match="hash mismatch"):
        store.records("similarity")


pytestmark = pytest.mark.unit
