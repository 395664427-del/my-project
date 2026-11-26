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


def test_explicit_allowlist_overrides_reserved_proxy_addresses(tmp_path: Path):
    """运维显式白名单要能放行"域名解析到保留网段"的代理（如 198.18.0.0/15 fake-IP）。

    没有这条，专属网关在本机代理下会被误判为 SSRF；白名单是操作者的明确决定。
    """
    s = _settings(tmp_path)
    base_url = "https://gw.example.net/api/v3"
    s.model_url_allowed_hosts = "gw.example.net"
    # 公网 DNS 在 CI 不可靠，直接把解析结果替换成代理保留地址。
    original = modelconfig.socket.getaddrinfo

    def _fake_getaddrinfo(*args, **kwargs):
        return [(2, 1, 6, "", ("198.18.81.127", 443))]

    modelconfig.socket.getaddrinfo = _fake_getaddrinfo
    try:
        assert modelconfig.validate_endpoint(base_url, s) == ""
        s.model_url_allowed_hosts = "other.example.net"
        assert modelconfig.validate_endpoint(base_url, s) == "model_url_blocked"
    finally:
        modelconfig.socket.getaddrinfo = original
