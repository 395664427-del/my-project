"""模型端点 SSRF 防护（P0）：用户可控 URL 不能把平台变成内网跳板。"""

from __future__ import annotations

from pathlib import Path

from panoptes.platform import modelconfig
from panoptes.platform.config import PlatformSettings


def _settings(tmp_path: Path, **kw) -> PlatformSettings:
    base = dict(var_dir=tmp_path / "var", allow_insecure_model_urls=False,
                allow_local_model_urls=False)
    base.update(kw)
    return PlatformSettings(**base)


def test_blocks_private_loopback_and_metadata_addresses(tmp_path: Path):
    s = _settings(tmp_path)
    for url in (
        "http://127.0.0.1:9000/v1",
        "http://localhost:9000/v1",
        "http://169.254.169.254/latest/meta-data",
        "https://10.0.0.5/v1",
        "https://192.168.1.10/v1",
        "https://[::1]/v1",
    ):
        assert modelconfig.validate_endpoint(url, s) == "model_url_blocked", url


def test_blocks_downgrade_and_userinfo(tmp_path: Path):
    s = _settings(tmp_path)
    assert modelconfig.validate_endpoint("http://api.example.com/v1", s) == "model_url_blocked"
    assert modelconfig.validate_endpoint("https://user:secret@api.example.com/v1", s) == "model_url_blocked"
    assert modelconfig.validate_endpoint("file:///etc/passwd", s) == "model_url_blocked"


def test_allows_https_public_host_and_optional_allowlist(tmp_path: Path):
    s = _settings(tmp_path)
    # 用公网 IP 字面量，避免测试依赖 DNS 解析结果。
    assert modelconfig.validate_endpoint("https://8.8.8.8/v1", s) == ""
    s.model_url_allowed_hosts = "8.8.8.8, .volces.com"
    assert modelconfig.validate_endpoint("https://8.8.8.8/v1", s) == ""
    assert modelconfig.validate_endpoint("https://1.1.1.1/v1", s) == "model_url_blocked"


def test_local_endpoints_are_opt_in(tmp_path: Path):
    s = _settings(tmp_path, allow_insecure_model_urls=True, allow_local_model_urls=True)
    assert modelconfig.validate_endpoint("http://127.0.0.1:9/v1", s) == ""
    assert modelconfig.validate_endpoint("http://localhost:9/v1", s) == ""
