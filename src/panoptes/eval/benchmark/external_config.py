"""Runtime-only OM configuration for the optional real VLX-VR benchmark."""
from __future__ import annotations

import hashlib
import json
import os
from dataclasses import dataclass, field
from typing import Any, Mapping
from urllib.parse import urlparse

from panoptes.platform.modelconfig import validate_endpoint

from .redaction import redact_text

MODEL_ID = "vlx-vr"
STREAM_PATH = "/os/v2/vlx/vr/stream"
STOP_PATH = "/os/v2/vlx/vr/stop"
TEMPERATURE = 0
THINKING = True
REASONING_EFFORT = "medium"


class ExternalConfigError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(f"{code}: {redact_text(message)[:240]}")


@dataclass(frozen=True)
class ExternalConfig:
    endpoint: str
    api_key: str = field(repr=False)
    model: str = MODEL_ID
    temperature: int = TEMPERATURE
    thinking: bool = THINKING
    reasoning_effort: str = REASONING_EFFORT

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None, *, settings: Any = None) -> "ExternalConfig":
        env = os.environ if environ is None else environ
        endpoint = str(env.get("OM_API_ENDPOINT") or "").strip().rstrip("/")
        api_key = str(env.get("OM_API_KEY") or "").strip()
        if not endpoint:
            raise ExternalConfigError("endpoint_missing", "OM_API_ENDPOINT is required")
        if not api_key:
            raise ExternalConfigError("credential_missing", "OM_API_KEY is required")
        parsed = urlparse(endpoint)
        if parsed.scheme != "https" or not parsed.hostname or parsed.username or parsed.password:
            raise ExternalConfigError("model_url_blocked", "OM endpoint must be HTTPS without embedded credentials")
        blocked = validate_endpoint(endpoint, settings)
        if blocked:
            raise ExternalConfigError(blocked, "OM endpoint was rejected by network policy")
        return cls(endpoint=endpoint, api_key=api_key)

    @property
    def stream_url(self) -> str:
        return self.endpoint + STREAM_PATH

    @property
    def stop_url(self) -> str:
        return self.endpoint + STOP_PATH

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "model": self.model,
            "temperature": self.temperature,
            "thinking": self.thinking,
            "reasoning_effort": self.reasoning_effort,
        }

    @property
    def parameters_hash(self) -> str:
        raw = json.dumps(self.parameters, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()

    @property
    def endpoint_fingerprint(self) -> str:
        return hashlib.sha256((self.endpoint + "\n" + self.parameters_hash).encode("utf-8")).hexdigest()

    def headers(self, *, sse: bool) -> dict[str, str]:
        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        if sse:
            headers["Accept"] = "text/event-stream"
        return headers

    def request_body(self, *, question: str, video_url: str) -> dict[str, Any]:
        if not question.strip():
            raise ExternalConfigError("question_missing", "question is required")
        if not video_url.startswith("https://"):
            raise ExternalConfigError("media_url_blocked", "external media URL must use HTTPS")
        return {
            **self.parameters,
            "messages": [{
                "role": "user",
                "content": [
                    {"type": "text", "text": question},
                    {"type": "video_url", "video_url": {"url": video_url}},
                ],
            }],
            "stream": True,
        }

    def public_view(self) -> dict[str, Any]:
        return {
            "endpoint_fingerprint": self.endpoint_fingerprint,
            "model": self.model,
            "parameters": self.parameters,
            "parameters_hash": self.parameters_hash,
            "credential_configured": True,
        }


__all__ = ["ExternalConfig", "ExternalConfigError", "MODEL_ID", "STOP_PATH", "STREAM_PATH"]
