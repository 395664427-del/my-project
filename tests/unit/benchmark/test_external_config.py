from __future__ import annotations

from types import SimpleNamespace

import pytest

from panoptes.eval.benchmark.costs import external_cost
from panoptes.eval.benchmark.external_config import ExternalConfig, ExternalConfigError


def test_external_config_is_frozen_and_never_exposes_key() -> None:
    config = ExternalConfig.from_env({
        "OM_API_ENDPOINT": "https://api.om-agent.cn",
        "OM_API_KEY": "aaas_FAKE_FAKE_FAKE",
    }, settings=SimpleNamespace(
        model_url_allowed_hosts="api.om-agent.cn",
        allow_insecure_model_urls=False,
        allow_local_model_urls=False,
    ))
    assert config.temperature == 0
    assert config.thinking is True
    assert config.reasoning_effort == "medium"
    assert config.stream_url.endswith("/os/v2/vlx/vr/stream")
    assert config.stop_url.endswith("/os/v2/vlx/vr/stop")
    assert "aaas_FAKE" not in repr(config.public_view())
    body = config.request_body(question="What happens?", video_url="https://example.com/v.mp4")
    assert body["temperature"] == 0
    assert body["reasoning_effort"] == "medium"
    assert body["stream"] is True
    assert "top_p" not in body
    assert "agentId" not in body


def test_external_config_requires_https_and_credentials() -> None:
    with pytest.raises(ExternalConfigError, match="endpoint"):
        ExternalConfig.from_env({"OM_API_KEY": "aaas_FAKE_FAKE"})
    with pytest.raises(ExternalConfigError, match="HTTPS"):
        ExternalConfig.from_env({
            "OM_API_ENDPOINT": "http://api.om-agent.cn",
            "OM_API_KEY": "aaas_FAKE_FAKE",
        })


def test_provider_unknown_cost_is_null_not_zero() -> None:
    cost = external_cost({"model_calls": 1}, wall_s=1.2, not_comparable_dimensions=["provider_media_processing"])
    assert cost["usage"]["input_tokens"] is None
    assert cost["usage"]["decoded_frames"] is None
    assert cost["usage"]["wall_s"] == 1.2
    assert "input_tokens" in cost["unknown_dimensions"]
    assert "provider_media_processing" in cost["not_comparable_dimensions"]


pytestmark = pytest.mark.unit
