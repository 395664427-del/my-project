"""056 US7 T052：安装器单元/契约测试（mock，无真机 docker）。

覆盖：预检逻辑（OS/arch/内存/端口/Docker）、.env 随机生成（已存在不覆盖）、
幂等重跑（不毁卷、口令只展示一次）、离线 manifest 合 schema、权重许可门
（license_cleared=false 不内嵌）、子命令 upgrade/rollback/uninstall/purge、
日志脱敏（宪法 VIII）。

诚实边界：本文件是脚本干跑 + mock 单测，**不冒充真机安装**（T059 BLOCKED
待干净 Linux/macOS/WSL2 测试机）。所有 token/口令均为 fake/example 夹具。
"""

from __future__ import annotations

import base64
import json
import os
import shutil
import stat
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest

from scripts.build_offline_bundle import (
    build_installer_bundle,
    verify,
    verify_installer_manifest,
)

REPO = Path(__file__).resolve().parents[2]
INSTALL_SH = REPO / "scripts" / "install.sh"

FAKE_DOCKER = """#!/usr/bin/env bash
echo "docker $*" >> "$MOCK_LOG"
case "$1" in
  info) if [ "${2:-}" = "--format" ]; then echo 17179869184; else echo "fake docker info"; fi ;;
  compose)
    case "$2" in
      version) echo "Docker Compose version v2.29.0" ;;
      *) echo "fake compose $2" ;;
    esac ;;
  pull|tag|load) echo "fake $1" ;;
  login) cat >/dev/null; echo "fake login" ;;
  context) echo "colima" ;;
esac
exit 0
"""
FAKE_CURL = """#!/usr/bin/env bash
echo "curl $*" >> "$MOCK_LOG"
exit 0
"""


def _source_snippet(root: Path, snippet: str, extra_env: dict | None = None) -> subprocess.CompletedProcess:
    script = (
        "set -euo pipefail\n"
        f'export PANOPTES_INSTALL_ROOT="{root}"\n'
        f'export PANOPTES_PYTHON="{sys.executable}"\n'
        f'source "{INSTALL_SH}"\n'
        f"{snippet}\n"
    )
    env = {**os.environ, **(extra_env or {})}
    return subprocess.run(["bash", "-c", script], capture_output=True, text=True, env=env, cwd=str(REPO))


@pytest.fixture()
def fake_root(tmp_path):
    root = tmp_path / "root"
    (root / "deploy").mkdir(parents=True)
    (root / "scripts").mkdir()
    (root / "var").mkdir()
    shutil.copy(REPO / "deploy" / ".env.example", root / "deploy" / ".env.example")
    shutil.copy(REPO / "deploy" / "compose.yaml", root / "deploy" / "compose.yaml")
    for name in ("install.sh", "up_stack.sh", "build_offline_bundle.py"):
        shutil.copy(REPO / "scripts" / name, root / "scripts" / name)
    bindir = tmp_path / "bin"
    bindir.mkdir()
    (bindir / "docker").write_text(FAKE_DOCKER, encoding="utf-8")
    (bindir / "curl").write_text(FAKE_CURL, encoding="utf-8")
    (bindir / "docker").chmod(0o755)
    (bindir / "curl").chmod(0o755)
    return root, bindir, tmp_path


def _flow_env(fake_root, **overrides) -> dict:
    root, bindir, tmp_path = fake_root
    env = {
        **os.environ,
        "PATH": f"{bindir}:{os.environ['PATH']}",
        "MOCK_LOG": str(tmp_path / "calls.log"),
        "PANOPTES_INSTALL_ROOT": str(root),
        "PANOPTES_PYTHON": sys.executable,
        "PANOPTES_READY_TIMEOUT_S": "4",
        "PANOPTES_MIN_DISK_GB": "0",
        "PANOPTES_PORT": "18099",
    }
    env.update(overrides)
    return env


def _run_install(fake_root, args, env=None, stdin="") -> subprocess.CompletedProcess:
    root, _, _ = fake_root
    return subprocess.run(
        ["bash", str(root / "scripts" / "install.sh"), *args],
        capture_output=True, text=True, input=stdin,
        env=env or _flow_env(fake_root), cwd=str(root), start_new_session=True,
    )


def _calls(fake_root) -> str:
    _, _, tmp_path = fake_root
    log = tmp_path / "calls.log"
    return log.read_text(encoding="utf-8") if log.exists() else ""


def _host_arch() -> str:
    """宿主架构归一（与 install.sh check_arch_code 同口径）；离线包 arch 必须与宿主一致。"""
    import platform
    machine = platform.machine().lower()
    return "x86_64" if machine in ("x86_64", "amd64") else "arm64"


def _state(fake_root) -> dict:
    root, _, _ = fake_root
    path = root / "var" / "install.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


# ---- 预检纯逻辑 --------------------------------------------------------------

def test_preflight_os_arch_memory_pure_logic(tmp_path):
    snippet = """
printf '%s\\n' "$(check_os_code Linux) $(check_os_code Darwin) $(check_os_code Windows)"
printf '%s\\n' "$(check_arch_code x86_64) $(check_arch_code amd64) $(check_arch_code aarch64) $(check_arch_code arm64) $(check_arch_code mips)"
printf '%s\\n' "$(check_min_code 8 12) $(check_min_code 12 12) $(check_min_code 16 12) $(check_min_code 3 4)"
"""
    proc = _source_snippet(tmp_path, snippet)
    assert proc.returncode == 0, proc.stderr
    lines = proc.stdout.strip().splitlines()
    assert lines[0] == "ok ok unsupported_os"
    assert lines[1] == "x86_64 x86_64 arm64 arm64 unsupported_arch"
    assert lines[2] == "insufficient ok ok insufficient"


def test_preflight_blocks_low_build_memory_bilingually(tmp_path):
    # docker info 报 8GB（< 构建门槛 12GB，003 T074 OOM 先例）→ 双语拦截。
    snippet = """
docker() {
  if [ "$1" = info ] && [ "${2:-}" = --format ]; then echo 8589934592; else echo ok; fi
}
port_in_use() { return 1; }
detect_disk_gb() { echo 100; }
preflight build
"""
    proc = _source_snippet(tmp_path, snippet)
    assert proc.returncode == 1
    combined = proc.stdout + proc.stderr
    assert "内存不足" in combined and "Insufficient memory" in combined
    assert "12GB" in combined


def test_preflight_managed_skips_own_port_and_blocks_missing_docker(tmp_path):
    snippet = """
docker() {
  if [ "$1" = info ] && [ "${2:-}" = --format ]; then echo 17179869184; else echo ok; fi
}
port_in_use() { return 0; }
detect_disk_gb() { echo 100; }
preflight managed
"""
    proc = _source_snippet(tmp_path, snippet)
    assert proc.returncode == 0, proc.stderr  # 已安装实例重跑：端口被本栈占用不拦截
    snippet_missing = """
docker() { return 127; }
command() { if [ "${1:-}" = -v ] && [ "${2:-}" = docker ]; then return 1; fi; builtin command "$@"; }
port_in_use() { return 1; }
detect_disk_gb() { echo 100; }
preflight run
"""
    proc2 = _source_snippet(tmp_path, snippet_missing)
    assert proc2.returncode == 1
    assert "Docker" in (proc2.stdout + proc2.stderr)


# ---- .env 随机生成与幂等 ------------------------------------------------------

def test_env_generation_random_0600_and_never_overwrites(fake_root):
    root, _, _ = fake_root
    snippet = f"""
r1=$(generate_env_file "{root}/deploy/.env" "{root}/deploy/.env.example")
printf 'result=%s\\n' "$r1"
"""
    proc = _source_snippet(root, snippet)
    assert proc.returncode == 0, proc.stderr
    assert "result=generated" in proc.stdout
    env_path = root / "deploy" / ".env"
    mode = stat.S_IMODE(env_path.stat().st_mode)
    assert mode == 0o600
    values = {}
    for line in env_path.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.startswith("#"):
            key, _, value = line.partition("=")
            values[key] = value
    for key in ("POSTGRES_PASSWORD", "MINIO_ROOT_PASSWORD", "PANOPTES_S3_SECRET_KEY",
                "PANOPTES_ADMIN_PASSWORD", "PANOPTES_BACKUP_PASSPHRASE",
                "PANOPTES_JWT_KEY", "PANOPTES_MEDIA_KEY", "PANOPTES_SECRET_KEY"):
        assert values.get(key), f"{key} not generated"
    assert len(base64.b64decode(values["PANOPTES_JWT_KEY"])) == 32
    assert len(base64.b64decode(values["PANOPTES_MEDIA_KEY"])) == 32
    assert len(base64.urlsafe_b64decode(values["PANOPTES_SECRET_KEY"])) == 32
    assert values["POSTGRES_PASSWORD"] != values["PANOPTES_ADMIN_PASSWORD"]
    before = env_path.read_bytes()
    proc2 = _source_snippet(root, f"""
r2=$(generate_env_file "{root}/deploy/.env" "{root}/deploy/.env.example")
printf 'result=%s\\n' "$r2"
""")
    assert "result=kept" in proc2.stdout
    assert env_path.read_bytes() == before  # 已存在不覆盖（幂等）


def test_env_generation_randomness_across_installs(fake_root, tmp_path):
    root, _, _ = fake_root
    other = tmp_path / "other"
    other.mkdir()
    snippet = f"""
generate_env_file "{root}/deploy/.env" "{root}/deploy/.env.example" >/dev/null
generate_env_file "{other}/.env" "{root}/deploy/.env.example" >/dev/null
"""
    proc = _source_snippet(root, snippet)
    assert proc.returncode == 0, proc.stderr
    a = (root / "deploy" / ".env").read_text(encoding="utf-8")
    b = (other / ".env").read_text(encoding="utf-8")
    assert a != b  # openssl 随机：两次安装口令不同


# ---- 幂等重跑 / 子命令 --------------------------------------------------------

def test_idempotent_rerun_keeps_volumes_and_shows_password_once(fake_root):
    first = _run_install(fake_root, [])
    assert first.returncode == 0, first.stderr
    assert "One-time admin password" in first.stdout
    root, _, _ = fake_root
    env_before = (root / "deploy" / ".env").read_bytes()
    second = _run_install(fake_root, [])
    assert second.returncode == 0, second.stderr
    assert (root / "deploy" / ".env").read_bytes() == env_before
    assert "One-time admin password" not in second.stdout  # 口令不重复回显
    assert "kept untouched" in second.stdout
    calls = _calls(fake_root)
    assert "down -v" not in calls and "volume rm" not in calls  # 重跑不毁卷
    assert _state(fake_root)["admin_password_shown"] is True


def test_upgrade_records_previous_digests_and_rollback_restores(fake_root, tmp_path):
    # H2 单镜像口径：一个 digest 供 api/worker/migrate/gc 共用（app 键）。
    # H2 single-image policy: one digest shared by api/worker/migrate/gc ("app" key).
    old = {"app": "sha256:" + "11" * 32}
    new = {"app": "sha256:" + "33" * 32}
    env = _flow_env(fake_root, PANOPTES_NEW_IMAGE_DIGESTS=json.dumps(old))
    proc = _run_install(fake_root, ["--pull"], env=env)
    assert proc.returncode == 0, proc.stderr
    assert _state(fake_root)["image_digests"] == old
    manifest = tmp_path / "release.json"
    manifest.write_text(json.dumps({"version": "0.2.0", "image_digests": new}), encoding="utf-8")
    up = _run_install(fake_root, ["--upgrade", "--manifest", str(manifest)])
    assert up.returncode == 0, up.stderr
    state = _state(fake_root)
    assert state["image_digests"] == new
    assert state["previous_digests"] == old
    calls = _calls(fake_root)
    assert f"panoptes-api@{new['app']}" in calls
    assert "tag" in calls and "panoptes-api:latest" in calls  # retag 成 compose 期望名
    assert "up -d --no-build" in calls
    back = _run_install(fake_root, ["--rollback"])
    assert back.returncode == 0, back.stderr
    state = _state(fake_root)
    assert state["image_digests"] == old
    assert state["previous_digests"] == new
    assert f"panoptes-api@{old['app']}" in _calls(fake_root)
    assert "forward-compatible" in back.stdout


def test_apply_digests_legacy_equal_ok_and_drift_refused(fake_root):
    # 旧 manifest 逐服务 digest 一致 → 接受；不一致 → 拒绝版本漂移（H2 fail-fast）。
    # Legacy per-service digests equal -> accepted; differing -> version drift refused.
    equal = {"api": "sha256:" + "ab" * 32, "worker": "sha256:" + "ab" * 32,
             "migrate": "sha256:" + "ab" * 32, "gc": "sha256:" + "ab" * 32}
    ok = _source_snippet(fake_root[0], f"apply_digests '{json.dumps(equal)}'",
                         _flow_env(fake_root))
    assert ok.returncode == 0, ok.stderr
    assert f"panoptes-api@{equal['api']}" in _calls(fake_root)
    drift = {"api": "sha256:" + "11" * 32, "worker": "sha256:" + "22" * 32}
    bad = _source_snippet(fake_root[0], f"apply_digests '{json.dumps(drift)}'",
                          _flow_env(fake_root))
    assert bad.returncode == 1
    combined = bad.stdout + bad.stderr
    assert "漂移" in combined and "drift" in combined
    missing = _source_snippet(fake_root[0], "apply_digests '{}'", _flow_env(fake_root))
    assert missing.returncode == 1


def test_upgrade_without_manifest_or_digests_refused(fake_root):
    proc = _run_install(fake_root, ["--upgrade"])
    assert proc.returncode == 1
    combined = proc.stdout + proc.stderr
    assert "--manifest" in combined and "digest" in combined.lower()


def test_rollback_without_history_refused(fake_root):
    proc = _run_install(fake_root, ["--rollback"])
    assert proc.returncode == 1
    assert "previous" in (proc.stdout + proc.stderr).lower()


def test_uninstall_keeps_volumes_purge_needs_double_confirmation(fake_root):
    proc = _run_install(fake_root, [])
    assert proc.returncode == 0, proc.stderr
    un = _run_install(fake_root, ["--uninstall"])
    assert un.returncode == 0, un.stderr
    calls = _calls(fake_root)
    down_lines = [line for line in calls.splitlines() if " down" in line]
    assert down_lines and all(" -v" not in line for line in down_lines)  # 默认保留数据卷
    assert "data volumes kept" in un.stdout
    wrong = _run_install(fake_root, ["--purge"], stdin="no\n")
    assert wrong.returncode == 1
    assert "Aborted" in wrong.stdout + wrong.stderr
    assert "down -v" not in _calls(fake_root)
    ok = _run_install(fake_root, ["--purge"], stdin="PURGE\n")
    assert ok.returncode == 0, ok.stderr
    assert "down -v" in _calls(fake_root)  # 显式确认后才删卷
    assert _state(fake_root)["purged"] is True


def test_dry_run_makes_no_changes(fake_root):
    root, _, _ = fake_root
    proc = _run_install(fake_root, ["--dry-run"])
    assert proc.returncode == 0, proc.stderr
    assert "dry-run" in proc.stdout
    assert not (root / "deploy" / ".env").exists()
    assert _calls(fake_root) == ""  # 干跑不动 docker


# ---- 日志脱敏（宪法 VIII）----------------------------------------------------

def test_redact_masks_secret_values_and_generic_patterns(tmp_path):
    snippet = """
export PANOPTES_ADMIN_PASSWORD='fake-admin-pass-abc123'   # fake fixture
export PANOPTES_GITHUB_TOKEN='fake-gh-pat-xyz789'        # fake fixture
printf 'password=fake-admin-pass-abc123 token=fake-gh-pat-xyz789\\n' | redact_text
printf 'Authorization: token fake-gh-pat-xyz789\\n' | redact_text
printf 'url?access_token=fake-gitee-tok-000\\n' | redact_text
log "admin=fake-admin-pass-abc123"
"""
    proc = _source_snippet(tmp_path, snippet)
    assert proc.returncode == 0, proc.stderr
    assert "fake-admin-pass-abc123" not in proc.stdout
    assert "fake-gh-pat-xyz789" not in proc.stdout
    assert "fake-gitee-tok-000" not in proc.stdout
    assert proc.stdout.count("***") >= 4


def test_install_progress_logs_and_mock_calls_contain_no_password(fake_root):
    proc = _run_install(fake_root, [])
    assert proc.returncode == 0, proc.stderr
    root, _, _ = fake_root
    password = ""
    for line in (root / "deploy" / ".env").read_text(encoding="utf-8").splitlines():
        if line.startswith("PANOPTES_ADMIN_PASSWORD="):
            password = line.split("=", 1)[1]
    assert password
    # 一次性展示块之外，进度日志与 docker/curl 调用记录不得含口令明文。
    progress = "\n".join(
        line for line in proc.stdout.splitlines()
        if not line.startswith("PANOPTES_ADMIN_PASSWORD=")
    )
    assert password not in progress
    assert password not in _calls(fake_root)
    assert password not in proc.stderr


# ---- 离线 manifest schema 与权重许可门 ---------------------------------------

def _installer_manifest(**overrides) -> dict:
    base = {
        "bundle_version": "2",
        "version": "0.1.0",
        "arch": "arm64",
        "image_digests": {"api": "sha256:" + "ab" * 32},
        "weights": [{"file": "yolox_s.onnx", "sha256": "cd" * 32,
                     "license_cleared": False, "embedded": False}],
        "channels": [{"kind": "registry", "host": "swr",
                      "base_url": "swr.cn-north-4.myhuaweicloud.com",
                      "auth": "docker_login", "region": "cn"}],
        "files": [],
        "signed": True,
    }
    base.update(overrides)
    return base


def test_offline_manifest_schema_valid_and_invalid():
    assert verify_installer_manifest(_installer_manifest()) == []
    assert any("arch" in e for e in verify_installer_manifest(_installer_manifest(arch="mips")))
    assert any("sha256" in e for e in verify_installer_manifest(
        _installer_manifest(image_digests={"api": "latest"})))
    assert any("license" in e for e in verify_installer_manifest(
        _installer_manifest(weights=[{"file": "w.onnx", "sha256": "ab" * 32,
                                      "license_cleared": False, "embedded": True}])))
    assert any("channel" in e for e in verify_installer_manifest(
        _installer_manifest(channels=[{"kind": "ftp", "host": "x", "base_url": "y",
                                       "auth": "z", "region": "cn"}])))
    assert any("version" in e for e in verify_installer_manifest(_installer_manifest(version="")))


def _fake_save_runner(cmd, check=False):
    assert cmd[:2] == ["docker", "save"]
    Path(cmd[3]).write_bytes(b"fake-image-tar-bytes")  # fake fixture, not a real image
    return 0


def test_weight_license_gate_blocks_embedding(tmp_path):
    weight = tmp_path / "yolox_s.onnx"
    weight.write_bytes(b"fake-weight-bytes")  # fake fixture
    out = tmp_path / "bundle.tar.gz"
    result = build_installer_bundle(
        str(out), version="0.1.0", arch="arm64",
        compose_file=str(REPO / "deploy" / "compose.yaml"),
        env_example=str(REPO / "deploy" / ".env.example"),
        install_script=str(INSTALL_SH),
        up_stack_script=str(REPO / "scripts" / "up_stack.sh"),
        images=["panoptes-api:latest"],
        weights=[{"file": str(weight), "license_cleared": False}],
        signing_key=b"test-signing-key", runner=_fake_save_runner)
    assert result["weights_embedded"] == 0 and result["weights_declared"] == 1
    with tarfile.open(out) as archive:
        names = archive.getnames()
        manifest = json.loads(archive.extractfile("manifest.json").read())
    assert "weights/yolox_s.onnx" not in names  # 许可未清 → 不内嵌
    assert manifest["weights"][0]["license_cleared"] is False
    assert manifest["weights"][0]["embedded"] is False
    assert verify(str(out), signing_key=b"test-signing-key")["ok"] is True
    cleared = build_installer_bundle(
        str(tmp_path / "b2.tar.gz"), version="0.1.0", arch="x86_64",
        compose_file=str(REPO / "deploy" / "compose.yaml"),
        env_example=str(REPO / "deploy" / ".env.example"),
        install_script=str(INSTALL_SH),
        images=["panoptes-api:latest"],
        weights=[{"file": str(weight), "license_cleared": True}],
        signing_key=b"test-signing-key", runner=_fake_save_runner)
    assert cleared["weights_embedded"] == 1
    with tarfile.open(tmp_path / "b2.tar.gz") as archive:
        assert "weights/yolox_s.onnx" in archive.getnames()


def test_bundle_deny_list_and_signature_rejection(tmp_path):
    weight = tmp_path / "yolox_s.onnx"
    weight.write_bytes(b"fake-weight-bytes")  # fake fixture
    out = tmp_path / "bundle.tar.gz"
    build_installer_bundle(
        str(out), version="0.1.0", arch="arm64",
        compose_file=str(REPO / "deploy" / "compose.yaml"),
        env_example=str(REPO / "deploy" / ".env.example"),
        install_script=str(INSTALL_SH),
        images=["panoptes-api:latest"],
        weights=[{"file": str(weight), "license_cleared": True}],
        signing_key=b"test-signing-key", runner=_fake_save_runner)
    assert verify(str(out), signing_key=b"wrong-key")["ok"] is False
    secret = tmp_path / "secret.key"
    secret.write_bytes(b"fake-key-material")  # fake fixture
    with pytest.raises(ValueError, match="denied"):
        build_installer_bundle(
            str(tmp_path / "b3.tar.gz"), version="0.1.0", arch="arm64",
            compose_file=str(REPO / "deploy" / "compose.yaml"),
            env_example=str(REPO / "deploy" / ".env.example"),
            install_script=str(INSTALL_SH),
            images=["panoptes-api:latest"],
            weights=[{"file": str(secret), "license_cleared": True}],
            signing_key=b"test-signing-key", runner=_fake_save_runner)
    real_env = tmp_path / ".env"
    real_env.write_text("POSTGRES_PASSWORD=fake-placeholder\n", encoding="utf-8")  # fake fixture
    with pytest.raises(ValueError, match="denied"):
        build_installer_bundle(
            str(tmp_path / "b4.tar.gz"), version="0.1.0", arch="arm64",
            compose_file=str(REPO / "deploy" / "compose.yaml"),
            env_example=str(real_env),
            install_script=str(INSTALL_SH),
            images=["panoptes-api:latest"],
            signing_key=b"test-signing-key", runner=_fake_save_runner)


def test_offline_install_loads_images_and_respects_license_gate(fake_root, tmp_path):
    root, _, _ = fake_root
    weight = tmp_path / "yolox_s.onnx"
    weight.write_bytes(b"fake-weight-bytes")  # fake fixture
    bundle = tmp_path / "offline.tar.gz"
    build_installer_bundle(
        str(bundle), version="0.3.0", arch=_host_arch(),
        compose_file=str(REPO / "deploy" / "compose.yaml"),
        env_example=str(REPO / "deploy" / ".env.example"),
        install_script=str(INSTALL_SH),
        up_stack_script=str(REPO / "scripts" / "up_stack.sh"),
        images=["panoptes-api:latest"],
        weights=[{"file": str(weight), "license_cleared": False}],
        signing_key=b"test-signing-key", runner=_fake_save_runner)
    key = tmp_path / "signing.key"
    key.write_bytes(b"test-signing-key")
    proc = _run_install(fake_root, ["--offline", str(bundle), "--signing-key-file", str(key)])
    assert proc.returncode == 0, proc.stderr
    calls = _calls(fake_root)
    assert "load -i" in calls
    # H2：load 后必须 retag 成 compose 期望名（单镜像供四个 app 服务）。
    tag_lines = [line for line in calls.splitlines() if line.startswith("docker tag ")]
    assert any(line.endswith(" panoptes-api:latest") for line in tag_lines)
    assert "up -d --no-build" in calls
    assert not (root / "var" / "models" / "yolox_s.onnx").exists()  # 许可门：未内嵌不落盘
    assert "license gate" in proc.stdout
    # M8：离线预检与架构比对真实发生（双语）。
    assert "Preflight passed" in proc.stdout and "预检通过" in proc.stdout
    assert "Architecture match verified" in proc.stdout
    assert _state(fake_root)["mode"] == "offline"
    assert _state(fake_root)["version"] == "0.3.0"
    unsigned = _run_install(fake_root, ["--offline", str(bundle)])
    assert unsigned.returncode == 1  # 缺签名密钥拒绝
    wrong = _run_install(fake_root, ["--offline", str(bundle), "--signing-key-file", str(key)],
                         env=_flow_env(fake_root))
    assert wrong.returncode == 0
    key.write_bytes(b"wrong-key")
    tampered = _run_install(fake_root, ["--offline", str(bundle), "--signing-key-file", str(key)])
    assert tampered.returncode == 1  # 签名不符拒绝安装


def _build_offline_fixture(fake_root, tmp_path, *, arch: str, cleared: bool = False,
                           images=("panoptes-api:latest",)):
    """构造签名离线包 + 签名密钥（fake 夹具，无真实镜像/权重）。"""
    weight = tmp_path / "yolox_s.onnx"
    weight.write_bytes(b"fake-weight-bytes")  # fake fixture
    bundle = tmp_path / "offline.tar.gz"
    build_installer_bundle(
        str(bundle), version="0.3.0", arch=arch,
        compose_file=str(REPO / "deploy" / "compose.yaml"),
        env_example=str(REPO / "deploy" / ".env.example"),
        install_script=str(INSTALL_SH),
        up_stack_script=str(REPO / "scripts" / "up_stack.sh"),
        images=list(images),
        weights=[{"file": str(weight), "license_cleared": cleared}],
        signing_key=b"test-signing-key", runner=_fake_save_runner)
    key = tmp_path / "signing.key"
    key.write_bytes(b"test-signing-key")
    return bundle, key


def test_offline_arch_mismatch_refused_bilingually(fake_root, tmp_path):
    # M8：manifest.arch 与宿主不符 → 诚实拦截（跨架构镜像起不来）。
    other = "arm64" if _host_arch() == "x86_64" else "x86_64"
    bundle, key = _build_offline_fixture(fake_root, tmp_path, arch=other)
    proc = _run_install(fake_root, ["--offline", str(bundle), "--signing-key-file", str(key)])
    assert proc.returncode == 1
    combined = proc.stdout + proc.stderr
    assert "架构不符" in combined and "arch mismatch" in combined
    assert "load -i" not in _calls(fake_root)  # 拦截发生在 docker load 之前


def test_offline_preflight_blocks_missing_docker_before_load(fake_root, tmp_path):
    # M8：离线路径先预检；Docker 不可达 → 拦截，绝不 docker load。
    root, bindir, _ = fake_root
    bundle, key = _build_offline_fixture(fake_root, tmp_path, arch=_host_arch())
    (bindir / "docker").write_text("#!/usr/bin/env bash\nexit 127\n", encoding="utf-8")
    (bindir / "docker").chmod(0o755)
    proc = _run_install(fake_root, ["--offline", str(bundle), "--signing-key-file", str(key)])
    assert proc.returncode == 1
    assert "Docker" in (proc.stdout + proc.stderr)
    assert "load -i" not in _calls(fake_root)


def test_offline_retag_missing_app_image_refused(fake_root, tmp_path):
    # H2：load 后找不到应用镜像 → 诚实失败，不带缺失 up。
    root, bindir, _ = fake_root
    bundle, key = _build_offline_fixture(fake_root, tmp_path, arch=_host_arch())
    (bindir / "docker").write_text(
        '#!/usr/bin/env bash\n'
        'echo "docker $*" >> "$MOCK_LOG"\n'
        'case "$1" in\n'
        '  info) if [ "${2:-}" = "--format" ]; then echo 17179869184; else echo ok; fi ;;\n'
        '  compose) case "$2" in version) echo "Docker Compose version v2.29.0";; *) echo ok;; esac ;;\n'
        '  image) exit 1 ;;\n'  # image inspect：镜像不存在
        '  pull|tag|load) echo "fake $1" ;;\n'
        '  login) cat >/dev/null ;;\n'
        '  context) echo colima ;;\n'
        'esac\nexit 0\n', encoding="utf-8")
    (bindir / "docker").chmod(0o755)
    proc = _run_install(fake_root, ["--offline", str(bundle), "--signing-key-file", str(key)])
    assert proc.returncode == 1
    combined = proc.stdout + proc.stderr
    assert "未找到应用镜像" in combined and "No app image found" in combined
    assert "up -d --no-build" not in _calls(fake_root)


def test_offline_weight_install_is_atomic_and_license_gated(fake_root, tmp_path):
    # M8：许可已清的权重经 tmp+原子 rename 落盘；不留 .tmp 残文件。
    root, _, _ = fake_root
    bundle, key = _build_offline_fixture(fake_root, tmp_path, arch=_host_arch(), cleared=True)
    proc = _run_install(fake_root, ["--offline", str(bundle), "--signing-key-file", str(key)])
    assert proc.returncode == 0, proc.stderr
    dest = root / "var" / "models" / "yolox_s.onnx"
    assert dest.read_bytes() == b"fake-weight-bytes"
    assert "atomic" in proc.stdout
    assert not list((root / "var" / "models").glob("*.tmp*"))  # 无半截文件


def test_child_env_whitelist_passes_readonly_config_not_credentials(monkeypatch):
    # H3：只读运行配置进子进程；平台凭证绝不进白名单（凭证隔离不放宽）。
    from panoptes.platform import tasks
    monkeypatch.setenv("PANOPTES_VAR_DIR", "/data")
    monkeypatch.setenv("PANOPTES_FRAME_CACHE_DIR", "/data/cache/frames")
    monkeypatch.setenv("PANOPTES_SMALLMODEL_URL", "https://obs.example.com/yolox_s.onnx")
    monkeypatch.setenv("PANOPTES_MODEL_URL_ALLOWED_HOSTS", "gateway.example.com")
    monkeypatch.setenv("PANOPTES_AGENT_RUNTIME", "auto")
    monkeypatch.setenv("PANOPTES_DB_URL", "postgresql://user:db-secret@db/panoptes")
    monkeypatch.setenv("PANOPTES_S3_SECRET_KEY", "s3-secret")
    monkeypatch.setenv("PANOPTES_ADMIN_PASSWORD", "admin-secret")
    monkeypatch.setenv("PANOPTES_BACKUP_PASSPHRASE", "backup-secret")
    monkeypatch.setenv("PANOPTES_GATEWAY_API_KEY", "model-key-secret")
    env = tasks.child_env()
    assert env["PANOPTES_VAR_DIR"] == "/data"
    assert env["PANOPTES_FRAME_CACHE_DIR"] == "/data/cache/frames"
    assert env["PANOPTES_SMALLMODEL_URL"] == "https://obs.example.com/yolox_s.onnx"
    assert env["PANOPTES_MODEL_URL_ALLOWED_HOSTS"] == "gateway.example.com"
    assert env["PANOPTES_AGENT_RUNTIME"] == "auto"
    for leaked in ("PANOPTES_DB_URL", "PANOPTES_S3_SECRET_KEY", "PANOPTES_ADMIN_PASSWORD",
                   "PANOPTES_BACKUP_PASSPHRASE", "PANOPTES_GATEWAY_API_KEY"):
        assert leaked not in env
