"""引擎子进程环境变量白名单：平台凭证不得随 os.environ 泄漏给子进程。"""

from __future__ import annotations

from panoptes.platform import tasks


def test_child_env_drops_platform_secrets(monkeypatch):
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    monkeypatch.setenv("PANOPTES_ADMIN_PASSWORD", "admin-secret")
    monkeypatch.setenv("PANOPTES_DB_URL", "postgresql://user:db-secret@db/panoptes")
    monkeypatch.setenv("PANOPTES_S3_SECRET_KEY", "s3-secret")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "aws-secret")

    env = tasks.child_env()

    assert env["PATH"] == "/usr/bin:/bin"
    for leaked in ("PANOPTES_ADMIN_PASSWORD", "PANOPTES_DB_URL",
                   "PANOPTES_S3_SECRET_KEY", "AWS_SECRET_ACCESS_KEY"):
        assert leaked not in env


def test_child_env_keeps_proxy_and_tls_settings(monkeypatch):
    monkeypatch.setenv("HTTPS_PROXY", "http://proxy.example:8080")
    monkeypatch.setenv("REQUESTS_CA_BUNDLE", "/etc/ssl/certs/ca.pem")
    monkeypatch.setenv("TZ", "Asia/Shanghai")

    env = tasks.child_env()

    assert env["HTTPS_PROXY"] == "http://proxy.example:8080"
    assert env["REQUESTS_CA_BUNDLE"] == "/etc/ssl/certs/ca.pem"
    assert env["TZ"] == "Asia/Shanghai"
