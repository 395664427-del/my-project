"""056 补口：ctl.sh 维护命令套件测试（start/stop/status/passwd/doctor）。

覆盖：source 不执行 main、纯函数（pid/镜像探针）、未安装/未运行的诚实报告、
口令隐藏输入不一致拒绝、env 注入改密 + 强度门 + 旧口令失效（真实隔离 SQLite）、
--generate 随机口令只展示一次且可验证、真实隔离 start→幂等→status→stop 生命周期。

诚实边界：生命周期测试用独立 PANOPTES_VAR_DIR 与随机空闲端口，不触碰用户运行实例；
口令均为 fake/example 夹具（宪法 VIII）。
"""

from __future__ import annotations

import os
import re
import socket
import subprocess
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
CTL_SH = REPO / "scripts" / "ctl.sh"
VENV_PY = REPO / ".venv" / "bin" / "python"

FAKE_CURL = """#!/usr/bin/env bash
echo "curl $*" >> "$MOCK_LOG"
exit "${FAKE_CURL_EXIT:-1}"
"""

BOOTSTRAP = """
from panoptes.platform.config import get_settings
from panoptes.platform.db import Database
from panoptes.platform import repo
s = get_settings()
db = Database(s.db_target)
repo.bootstrap_admin(db, username="testadmin", password="FakePass123", tenant_name="test-tenant")
"""

VERIFY = """
import sys
from panoptes.platform.config import get_settings
from panoptes.platform.db import Database
from panoptes.platform import repo, security
db = Database(get_settings().db_target)
u = repo.get_user_by_username(db, "testadmin")
print("ok" if security.verify_password(sys.argv[1], u["password_hash"]) else "bad")
"""


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture()
def ctl_root(tmp_path):
    """隔离 root：.venv 符号链接真实环境；var 独立；不触碰用户数据。"""
    root = tmp_path / "root"
    (root / "var").mkdir(parents=True)
    (root / "scripts").mkdir()
    (root / "var" / "models").mkdir()
    os.symlink(REPO / ".venv", root / ".venv")
    return root


def _env(ctl_root, tmp_path, **overrides) -> dict:
    env = {
        **os.environ,
        "PANOPTES_CTL_ROOT": str(ctl_root),
        "PANOPTES_VAR_DIR": str(ctl_root / "var"),
        "MOCK_LOG": str(tmp_path / "calls.log"),
    }
    for key in ("PANOPTES_NEW_PASSWORD", "PANOPTES_ADMIN_USER", "PANOPTES_PORT"):
        env.pop(key, None)
    env.update(overrides)
    return env


def _ctl(env, *args, stdin: str | None = None, timeout: int = 120):
    return subprocess.run(["bash", str(CTL_SH), *args], capture_output=True, text=True,
                          env=env, cwd=str(REPO), input=stdin, timeout=timeout)


def _source_snippet(snippet: str, extra_env: dict | None = None):
    script = "set -euo pipefail\n" f'source "{CTL_SH}"\n' f"{snippet}\n"
    return subprocess.run(["bash", "-c", script], capture_output=True, text=True,
                          env={**os.environ, **(extra_env or {})}, cwd=str(REPO))


# ---- 基础 / basics ------------------------------------------------------------


def test_help_and_unknown_command():
    r = subprocess.run(["bash", str(CTL_SH), "help"], capture_output=True, text=True)
    assert r.returncode == 0 and "start" in r.stdout
    r = subprocess.run(["bash", str(CTL_SH), "bogus"], capture_output=True, text=True)
    assert r.returncode == 2


def test_source_does_not_run_main():
    r = _source_snippet("ctl_pid_alive $$ && echo alive")
    assert r.returncode == 0
    assert "运行状态" not in r.stdout
    assert "alive" in r.stdout


def test_probe_url_with_fake_curl(tmp_path):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    curl = bindir / "curl"
    curl.write_text(FAKE_CURL, encoding="utf-8")
    curl.chmod(0o755)
    env = {"PATH": f"{bindir}:{os.environ['PATH']}", "MOCK_LOG": str(tmp_path / "log")}
    r = _source_snippet('ctl_probe_url "https://mirror.example"', {**env, "FAKE_CURL_EXIT": "0"})
    assert r.stdout.strip() == "ok"
    r = _source_snippet('ctl_probe_url "https://mirror.example"', {**env, "FAKE_CURL_EXIT": "1"})
    assert r.stdout.strip() == "unreachable"


def test_status_without_install_is_honest(tmp_path):
    root = tmp_path / "empty"
    root.mkdir()
    r = _ctl(_env(root, tmp_path), "status")
    assert r.returncode == 1
    assert "no .venv" in r.stdout or "未找到 .venv" in r.stdout


def test_stop_when_not_running_idempotent(ctl_root, tmp_path):
    r = _ctl(_env(ctl_root, tmp_path), "stop")
    assert r.returncode == 0
    assert "idempotent" in r.stdout


# ---- passwd：强度门 / env 注入 / 旧口令失效 / --generate ----------------------


def _bootstrap(env):
    r = subprocess.run([str(VENV_PY), "-c", BOOTSTRAP], capture_output=True, text=True, env=env)
    assert r.returncode == 0, r.stderr


def _verify(env, password: str) -> bool:
    r = subprocess.run([str(VENV_PY), "-c", VERIFY, password], capture_output=True, text=True, env=env)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip() == "ok"


def test_passwd_mismatch_rejected(ctl_root, tmp_path):
    env = _env(ctl_root, tmp_path)
    r = _ctl(env, "passwd", stdin="FakePass123\nDifferent456\n")
    assert r.returncode == 1
    assert "不一致" in r.stderr


def test_passwd_env_injection_and_strength_gate(ctl_root, tmp_path):
    env = _env(ctl_root, tmp_path)
    _bootstrap(env)
    # 弱口令被平台单点强度门拒绝 / weak password rejected by the platform gate
    r = _ctl({**env, "PANOPTES_NEW_PASSWORD": "short"}, "passwd", "testadmin")
    assert r.returncode == 1
    # 合规改密：旧口令立即失效 / valid reset: old password revoked
    r = _ctl({**env, "PANOPTES_NEW_PASSWORD": "NewFake456"}, "passwd", "testadmin")
    assert r.returncode == 0, r.stderr
    assert _verify(env, "NewFake456")
    assert not _verify(env, "FakePass123")
    # 口令不得出现在任何输出 / password must not leak into output
    assert "NewFake456" not in r.stdout + r.stderr


def test_passwd_generate_shown_once_and_valid(ctl_root, tmp_path):
    env = _env(ctl_root, tmp_path)
    _bootstrap(env)
    r = _ctl(env, "passwd", "testadmin", "--generate")
    assert r.returncode == 0, r.stderr
    m = re.search(r"shown ONCE, save it now\): (\S+)", r.stdout)
    assert m, r.stdout
    pw = m.group(1)
    assert _verify(env, pw)
    assert not _verify(env, "FakePass123")


def test_passwd_unknown_user_honest(ctl_root, tmp_path):
    env = _env(ctl_root, tmp_path)
    _bootstrap(env)
    r = _ctl({**env, "PANOPTES_NEW_PASSWORD": "NewFake456"}, "passwd", "ghost")
    assert r.returncode == 1
    assert "no such user" in r.stderr or "不存在" in r.stderr


# ---- 真实隔离生命周期：start → 幂等 → status → stop ---------------------------


@pytest.mark.skipif(not VENV_PY.exists(), reason="repo .venv required")
def test_start_status_stop_lifecycle(ctl_root, tmp_path):
    port = _free_port()
    env = _env(ctl_root, tmp_path, PANOPTES_PORT=str(port), PANOPTES_CTL_READY_TIMEOUT_S="60")
    try:
        r = _ctl(env, "start", timeout=150)
        assert r.returncode == 0, r.stderr + r.stdout
        assert "started" in r.stdout
        assert "passwd --generate" in r.stdout  # 全新库必须提示改默认口令
        # 幂等：重复 start 不重复起进程 / idempotent re-start
        r2 = _ctl(env, "start", timeout=60)
        assert r2.returncode == 0
        assert "idempotent" in r2.stdout
        # status 健康 / status healthy
        r3 = _ctl(env, "status", timeout=60)
        assert r3.returncode == 0
        assert "200" in r3.stdout
        # 日志可见 / logs readable
        r4 = _ctl(env, "logs", "-n", "5", timeout=30)
        assert r4.returncode == 0
    finally:
        r = _ctl(env, "stop", timeout=60)
        assert r.returncode == 0
    time.sleep(0.5)
    with socket.socket() as s:
        s.settimeout(2)
        assert s.connect_ex(("127.0.0.1", port)) != 0  # 端口已释放 / port released
