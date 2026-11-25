"""056 US7 T060：分发渠道契约测试（FR-041/042 / SC-010，mock 无真实账号）。

覆盖：多源 URL 解析（GitHub/Gitee/OBS/registry，bash 与 python 同口径）、
私有 token env 注入不落日志（宪法 VIII）、sha256 + manifest 签名校验、
重包大小门（Gitee ≤100MB / GitHub ≤2GB，重包永不入 git Release）、国内渠道回退。

诚实边界：无真实发布账号 → 本文件是契约/干跑验证，不冒充真实发布（SC-010）。
所有 token 均为 fake/example 夹具。
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.build_offline_bundle import build, verify
from scripts.release_publish import (
    GITEE_RELEASE_LIMIT,
    GITHUB_RELEASE_LIMIT,
    build_release_plan,
    credential_status,
    execute_plan,
    redact,
    release_asset_gate,
    resolve_channels,
    sync_repos,
    weight_license_gate,
)

REPO = Path(__file__).resolve().parents[2]
INSTALL_SH = REPO / "scripts" / "install.sh"

CN_ENV = {
    "PANOPTES_DIST_REGION": "cn",
    "PANOPTES_DIST_GITEE": "https://gitee.com/example/panoptes",
    "PANOPTES_SWR_REGISTRY": "swr.cn-north-4.myhuaweicloud.com",
    "PANOPTES_DIST_OBS": "https://obs.cn-north-4.myhuaweicloud.com",
}


def _bash(snippet: str, extra_env: dict | None = None) -> subprocess.CompletedProcess:
    script = (
        "set -euo pipefail\n"
        f'export PANOPTES_PYTHON="{sys.executable}"\n'
        f'source "{INSTALL_SH}"\n'
        f"{snippet}\n"
    )
    env = {**os.environ, **(extra_env or {})}
    return subprocess.run(["bash", "-c", script], capture_output=True, text=True, env=env, cwd=str(REPO))


# ---- 多源 URL 解析（bash 与 python 同口径）-----------------------------------

@pytest.mark.parametrize("region", ["intl", "cn"])
def test_channel_resolution_bash_and_python_agree(region):
    env = {**CN_ENV, "PANOPTES_DIST_REGION": region}
    for kind in ("git", "registry", "object-store"):
        proc = _bash(f"channel_lines {kind}", dict(env))
        assert proc.returncode == 0, proc.stderr
        rows = [line.split("|") for line in proc.stdout.strip().splitlines() if line]
        bash = [(r[0], r[1], r[2], r[3]) for r in rows]
        py = [(c["host"], c["base_url"], c["auth"], c["region"])
              for c in resolve_channels(env, kind)]
        assert py == bash, f"{kind} mismatch: {py} vs {bash}"
    hosts = [c["host"] for c in resolve_channels(env)]
    if region == "cn":
        assert hosts[:3] == ["gitee", "swr", "obs"]  # 国内优先
        assert hosts[3:] == ["github", "ghcr"]       # 国际回退在后
    else:
        assert hosts[:2] == ["github", "ghcr"]
        assert hosts[2:] == ["gitee", "swr", "obs"]


def test_channel_defaults_and_overrides():
    default = resolve_channels({})
    assert default[0]["base_url"] == "https://github.com/video-arts/panoptes"
    assert any(c["host"] == "ghcr" and c["base_url"] == "ghcr.io" for c in default)
    assert all(c["auth"] in {"pat_env", "token_env", "docker_login", "signed_url"} for c in default)
    custom = resolve_channels({
        "PANOPTES_DIST_GITHUB": "https://github.example.com/org/repo",
        "PANOPTES_REGISTRY": "ghcr.example.com",
    })
    assert custom[0]["base_url"] == "https://github.example.com/org/repo"
    assert any(c["base_url"] == "ghcr.example.com" for c in custom)
    # 渠道记录只含 auth 形态，不含任何 token 值
    assert "token" not in json.dumps(default).lower().replace("token_env", "")


# ---- 私有 token env 注入不落日志 ----------------------------------------------

def test_github_pat_injected_via_header_but_never_logged(tmp_path):
    token = "fake-gh-pat-abcdef123456"  # fake fixture token
    capture = tmp_path / "curl_args.txt"
    snippet = f"""
export PANOPTES_GITHUB_TOKEN='{token}'
curl() {{ printf '%s\\n' "$*" >> "{capture}"; return 0; }}
download_with_fallback "releases/manifest.json" "{tmp_path}/manifest.json" git
printf 'host=%s region=%s\\n' "$DOWNLOADED_HOST" "$DOWNLOADED_REGION"
"""
    proc = _bash(snippet)
    assert proc.returncode == 0, proc.stderr
    assert token not in proc.stdout and token not in proc.stderr  # 日志无明文
    assert "host=github" in proc.stdout
    args = capture.read_text(encoding="utf-8")
    assert f"Authorization: token {token}" in args  # env → header 注入真实发生


def test_gitee_token_in_query_but_redacted_in_logs(tmp_path):
    token = "fake-gitee-token-xyz987"  # fake fixture token
    capture = tmp_path / "curl_args.txt"
    snippet = f"""
export PANOPTES_DIST_REGION=cn
export PANOPTES_DIST_GITEE='https://gitee.com/example/panoptes'
export PANOPTES_GITEE_TOKEN='{token}'
curl() {{ printf '%s\\n' "$*" >> "{capture}"; return 0; }}
download_with_fallback "install.sh" "{tmp_path}/install.sh" git
printf 'host=%s\\n' "$DOWNLOADED_HOST"
"""
    proc = _bash(snippet)
    assert proc.returncode == 0, proc.stderr
    assert token not in proc.stdout and token not in proc.stderr
    assert "host=gitee" in proc.stdout
    assert f"access_token={token}" in capture.read_text(encoding="utf-8")


def test_registry_login_password_via_stdin_not_argv(tmp_path):
    password = "fake-registry-pass-000"  # fake fixture
    capture = tmp_path / "docker_args.txt"
    stdin_capture = tmp_path / "docker_stdin.txt"
    snippet = f"""
export PANOPTES_REGISTRY_USER='fake-user'
export PANOPTES_REGISTRY_PASSWORD='{password}'
docker() {{ printf '%s\\n' "$*" >> "{capture}"; cat > "{stdin_capture}"; return 0; }}
registry_login "swr.cn-north-4.myhuaweicloud.com"
"""
    proc = _bash(snippet)
    assert proc.returncode == 0, proc.stderr
    args = capture.read_text(encoding="utf-8")
    assert "--password-stdin" in args
    assert password not in args  # 口令不进 argv
    assert stdin_capture.read_text(encoding="utf-8") == password
    assert password not in proc.stdout and password not in proc.stderr


def test_python_redact_and_plan_report_contain_no_tokens():
    env = {"PANOPTES_GITHUB_TOKEN": "fake-gh-pat-111222",  # fake fixture
           "PANOPTES_GITEE_TOKEN": "fake-gitee-333444"}    # fake fixture
    text = "Authorization: token fake-gh-pat-111222 access_token=fake-gitee-333444 password=fake-gh-pat-111222"
    masked = redact(text, env)
    assert "fake-gh-pat-111222" not in masked and "fake-gitee-333444" not in masked
    plan = build_release_plan("0.1.0", env)
    dumped = json.dumps(plan, ensure_ascii=False)
    assert "fake-gh-pat-111222" not in dumped and "fake-gitee-333444" not in dumped


# ---- sha256 + manifest 签名校验 -----------------------------------------------

def test_sha256_verify_bash_and_bundle_signature_python(tmp_path):
    payload = tmp_path / "payload.bin"
    payload.write_bytes(b"fake-payload-bytes")  # fake fixture
    import hashlib

    expected = hashlib.sha256(payload.read_bytes()).hexdigest()
    ok = _bash(f'verify_sha256 "{payload}" "{expected}" && echo MATCH')
    assert "MATCH" in ok.stdout
    bad = _bash(f'verify_sha256 "{payload}" "{"0" * 64}" || echo MISMATCH')
    assert "MISMATCH" in bad.stdout
    src = tmp_path / "src"
    src.mkdir()
    (src / "a.txt").write_text("a", encoding="utf-8")
    bundle = tmp_path / "b.tar.gz"
    build([str(src)], str(bundle), signing_key=b"test-signing-key")
    assert verify(str(bundle), signing_key=b"test-signing-key")["ok"] is True
    assert verify(str(bundle), signing_key=b"wrong-key")["ok"] is False
    assert verify(str(bundle), signing_key=None)["ok"] is False  # 未签名不当已签名


def test_upgrade_downloaded_manifest_requires_sha256(tmp_path):
    # 下载 manifest 无 --manifest-sha256 → 诚实拒绝（校验纪律）。
    snippet = """
docker() { if [ "$1" = info ] && [ "${2:-}" = --format ]; then echo 17179869184; else echo ok; fi; }
port_in_use() { return 1; }
detect_disk_gb() { echo 100; }
curl() { return 0; }
MANIFEST_ARG="https://github.com/example/panoptes/releases/manifest.json"
MANIFEST_SHA=""
cmd_upgrade
"""
    proc = _bash(snippet, {"PANOPTES_INSTALL_ROOT": str(tmp_path)})
    assert proc.returncode == 1
    assert "sha256" in (proc.stdout + proc.stderr)


# ---- 重包大小门与宿主规则 -----------------------------------------------------

def test_release_size_gate_boundaries_and_heavy_rules():
    small = {"name": "install.sh", "kind": "installer", "size": 1024}
    assert release_asset_gate([small], "gitee") == []
    at_limit = {"name": "m.json", "kind": "manifest", "size": GITEE_RELEASE_LIMIT}
    assert release_asset_gate([at_limit], "gitee") == []
    over = {"name": "m.json", "kind": "manifest", "size": GITEE_RELEASE_LIMIT + 1}
    errs = release_asset_gate([over], "gitee")
    assert errs and "OBS/registry" in errs[0]
    gh_over = {"name": "big.bin", "kind": "manifest", "size": GITHUB_RELEASE_LIMIT + 1}
    assert release_asset_gate([gh_over], "github")
    assert release_asset_gate([{"name": "big.bin", "kind": "manifest",
                                "size": GITHUB_RELEASE_LIMIT}], "github") == []
    # 重包（镜像 tar/权重）无论大小都拒绝入 git Release
    for host in ("github", "gitee"):
        for kind in ("image-tar", "weights"):
            errs = release_asset_gate([{"name": "x", "kind": kind, "size": 1}], host)
            assert errs and "heavy asset refused" in errs[0]


def test_weight_license_gate_publish():
    assert weight_license_gate([{"file": "w.onnx", "embedded": True, "license_cleared": True}]) == []
    errs = weight_license_gate([{"file": "w.onnx", "embedded": True, "license_cleared": False}])
    assert errs and "license" in errs[0]
    plan = build_release_plan("0.1.0", {}, weights=[{"file": "w.onnx", "embedded": True,
                                                      "license_cleared": False}])
    assert plan["gate_errors"]


# ---- 国内渠道回退 --------------------------------------------------------------

def test_cn_fallback_records_channel_in_manifest_state(tmp_path):
    snippet = f"""
export PANOPTES_DIST_GITEE='https://gitee.com/example/panoptes'
curl() {{
  case "$*" in
    *github.com*) return 22 ;;   # 国际渠道不可达
    *gitee.com*) return 0 ;;
  esac
  return 22
}}
download_with_fallback "releases/manifest.json" "{tmp_path}/m.json" git
printf 'host=%s region=%s\\n' "$DOWNLOADED_HOST" "$DOWNLOADED_REGION"
state_append_channel git "$DOWNLOADED_HOST" "$DOWNLOADED_BASE" "$DOWNLOADED_AUTH" "$DOWNLOADED_REGION" true
"""
    proc = _bash(snippet, {"PANOPTES_INSTALL_ROOT": str(tmp_path),
                           "PANOPTES_INSTALL_STATE": str(tmp_path / "install.json")})
    assert proc.returncode == 0, proc.stderr
    assert "host=gitee region=cn" in proc.stdout
    assert "falling back" in proc.stdout
    state = json.loads((tmp_path / "install.json").read_text(encoding="utf-8"))
    entry = state["channels"][-1]
    assert entry["host"] == "gitee" and entry["region"] == "cn"
    assert entry["auth"] == "token_env" and entry["verified"] is True


def test_all_channels_unreachable_fails_honestly(tmp_path):
    snippet = f"""
curl() {{ return 22; }}
if download_with_fallback "x" "{tmp_path}/x" git; then echo UNEXPECTED; else echo FAILED_HONEST; fi
"""
    proc = _bash(snippet)
    assert "FAILED_HONEST" in proc.stdout


# ---- 发布计划诚实（无账号 → blocked，不冒充）---------------------------------

def test_plan_without_credentials_is_blocked_not_success():
    plan = build_release_plan("0.1.0", {})
    assert plan["real_publish"] is False
    assert "push_registry" in plan["blocked"]
    assert "obs_upload" in plan["blocked"]
    assert "git_release_github" in plan["blocked"]
    assert "git_release_gitee" in plan["blocked"]
    assert credential_status({}) == {"github": False, "gitee": False,
                                     "registry": False, "obs": False}
    report = execute_plan(plan, {}, runner=lambda *a, **k: subprocess.CompletedProcess(a, 0))
    assert report["real_publish"] is False  # 只有本地 build 完成不算真实发布
    assert report["blocked"]


def test_execute_plan_with_mock_runner_reports_real_results(tmp_path):
    env = {
        "PANOPTES_GITHUB_TOKEN": "fake-gh-1",  # fake fixture
        "PANOPTES_GITEE_TOKEN": "fake-gi-1",   # fake fixture
        "PANOPTES_DIST_GITEE": "https://gitee.com/example/panoptes",
        "PANOPTES_REGISTRY_USER": "fake-user",
        "PANOPTES_REGISTRY_PASSWORD": "fake-pass",  # fake fixture
        "PANOPTES_DIST_OBS": "https://obs.example.com",
        "PANOPTES_S3_ENDPOINT": "https://obs.example.com",
        "PANOPTES_S3_ACCESS_KEY": "fake-ak",   # fake fixture
        "PANOPTES_S3_SECRET_KEY": "fake-sk",   # fake fixture
    }
    calls = []

    def runner(cmd, check=False, capture_output=False, text=False):
        calls.append(list(cmd))
        out = ""
        if cmd[:2] == ["docker", "inspect"]:
            out = "ghcr.io/video-arts/panoptes-api@sha256:" + "ab" * 32
        return subprocess.CompletedProcess(cmd, 0, stdout=out, stderr="")

    def uploader(path, env_):
        return {"bucket": "panoptes", "key": f"releases/{Path(path).name}", "sha256": "cd" * 32}

    http_requests = []

    def http(req):
        http_requests.append(req)

        class Resp:
            def read(self):
                return json.dumps({"id": 1, "tag_name": "v0.1.0", "state": "uploaded"}).encode()

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        return Resp()

    # M8：轻量附件给真实文件路径（execute 时真实上传，缺文件诚实失败）。
    assets = []
    for name, kind, payload in (("install.sh", "installer", b"#!/bin/sh\n# fake\n"),
                                ("manifest.json", "manifest", b'{"version":"0.1.0"}'),
                                ("SHA256SUMS", "checksum", b"fake  install.sh\n")):
        path = tmp_path / name
        path.write_bytes(payload)  # fake fixture
        assets.append({"name": name, "kind": kind, "path": str(path)})
    bundle = tmp_path / "offline.tar.gz"
    bundle.write_bytes(b"fake-bundle-bytes")  # fake fixture
    plan = build_release_plan("0.1.0", env, bundle_path=str(bundle), light_assets=assets)
    report = execute_plan(plan, env, runner=runner, uploader=uploader, http=http)
    assert report["real_publish"] is True
    assert not report["blocked"] and not report["failed"]
    assert any(c[:2] == ["docker", "push"] for c in calls)
    assert any(c[:2] == ["git", "push"] for c in calls)
    pushed = [c for c in calls if c[:2] == ["git", "push"]]
    assert {c[2] for c in pushed} == {"github", "gitee"}  # 双仓库同步
    push_step = next(s for s in report["steps"] if s["id"] == "push_registry")
    digests = push_step["image_digests"]
    assert all(v.startswith("ghcr.io/") and "@sha256:" in v for v in digests.values())
    # H2 单镜像口径：报告给出统一 app digest 与 manifest 形态。
    assert push_step["app_digest"] == "sha256:" + "ab" * 32
    assert push_step["manifest_image_digests"] == {"app": "sha256:" + "ab" * 32}
    # M8：附件真实上传——GitHub uploads API 与 Gitee attach_files 都被调用。
    urls = [r.full_url for r in http_requests]
    assert any(u.startswith("https://uploads.github.com/") and "name=install.sh" in u for u in urls)
    assert any(u.endswith("/attach_files") for u in urls)
    for host in ("github", "gitee"):
        step = next(s for s in report["steps"] if s["id"] == f"git_release_{host}")
        assert len(step["uploaded_assets"]) == 3
        assert all(a["sha256"] and a["size"] > 0 for a in step["uploaded_assets"])


def test_execute_plan_missing_asset_file_fails_honestly(tmp_path):
    # M8：附件路径缺文件 → 该步骤 failed（不冒充已上传）。
    env = {"PANOPTES_GITHUB_TOKEN": "fake-gh-1"}  # fake fixture
    assets = [{"name": "install.sh", "kind": "installer", "path": str(tmp_path / "nope.sh")}]
    plan = build_release_plan("0.1.0", env, light_assets=assets)

    def http(req):
        class Resp:
            def read(self):
                return json.dumps({"id": 1}).encode()

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        return Resp()

    report = execute_plan(plan, env, runner=lambda *a, **k: subprocess.CompletedProcess(a, 0),
                          http=http)
    step = next(s for s in report["steps"] if s["id"] == "git_release_github")
    assert step["status"] == "failed"
    assert "missing on disk" in step["reason"]
    assert "git_release_github" in report["failed"]


def test_release_remotes_configurable(tmp_path):
    # M8：remote 名可配（此前写死 github/gitee）。
    from scripts.release_publish import release_remotes
    assert release_remotes({}) == ["github", "gitee"]
    assert release_remotes({"PANOPTES_RELEASE_REMOTES": "origin, upstream"}) == ["origin", "upstream"]
    assert release_remotes({"PANOPTES_RELEASE_REMOTES": "github gitee"}) == ["github", "gitee"]
    env = {"PANOPTES_GITHUB_TOKEN": "fake-gh-1",  # fake fixture
           "PANOPTES_RELEASE_REMOTES": "github"}
    plan = build_release_plan("0.1.0", env, light_assets=[])
    sync = next(s for s in plan["steps"] if s["id"] == "repo_sync")
    assert sync["status"] == "planned" and sync["remotes"] == ["github"]
    calls = []

    def runner(cmd, check=False, **kw):
        calls.append(list(cmd))
        out = "ghcr.io/video-arts/panoptes-api@sha256:" + "ab" * 32 if cmd[:2] == ["docker", "inspect"] else ""
        return subprocess.CompletedProcess(cmd, 0, stdout=out, stderr="")

    def http(req):
        class Resp:
            def read(self):
                return json.dumps({"id": 1, "state": "uploaded"}).encode()

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        return Resp()

    report = execute_plan(plan, env, runner=runner, http=http)
    pushed = [c for c in calls if c[:2] == ["git", "push"]]
    assert pushed == [["git", "push", "github", "v0.1.0"]]
    assert next(s for s in report["steps"] if s["id"] == "repo_sync")["pushed"] == ["github"]
    # 未知 remote 无凭证映射 → 计划阶段诚实 blocked。
    weird = build_release_plan("0.1.0", {"PANOPTES_GITHUB_TOKEN": "x",
                                         "PANOPTES_RELEASE_REMOTES": "mystery"})
    assert next(s for s in weird["steps"] if s["id"] == "repo_sync")["status"] == "blocked"


def test_upload_asset_token_in_request_but_never_in_report(tmp_path):
    # M8/宪法 VIII：token 经 header（GitHub）/表单 body（Gitee），报告与日志无明文。
    from scripts.release_publish import git_release_upload_asset
    asset = tmp_path / "install.sh"
    asset.write_bytes(b"#!/bin/sh\n# fake fixture\n")
    import hashlib
    expected_sha = hashlib.sha256(asset.read_bytes()).hexdigest()
    seen = []

    def http(req):
        seen.append(req)

        class Resp:
            def read(self):
                return json.dumps({"state": "uploaded", "browser_download_url": "https://example/x"}).encode()

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        return Resp()

    gh_token = "fake-gh-upload-token-abc"  # fake fixture
    gi_token = "fake-gi-upload-token-xyz"  # fake fixture
    gh = git_release_upload_asset("github", "o/r", 7, gh_token, str(asset), "install.sh", http=http)
    gi = git_release_upload_asset("gitee", "o/r", 7, gi_token, str(asset), "install.sh", http=http)
    assert gh["sha256"] == expected_sha and gi["sha256"] == expected_sha
    gh_req, gi_req = seen
    assert gh_req.get_header("Authorization") == f"token {gh_token}"
    assert "uploads.github.com" in gh_req.full_url and "api.github.com" not in gh_req.full_url
    assert gi_token.encode() in gi_req.data  # Gitee token 在 multipart body，不入 URL
    assert gi_token not in gi_req.full_url
    dumped = json.dumps({"gh": gh, "gi": gi}, ensure_ascii=False)
    assert gh_token not in dumped and gi_token not in dumped
    assert gh_token not in redact(f"Authorization: token {gh_token}", {"PANOPTES_GITHUB_TOKEN": gh_token})


def test_plan_asset_gate_uses_real_file_sizes(tmp_path):
    # M8：大小门按真实文件大小（声明 size=0 不能绕过 Gitee 100MB 门）。
    big = tmp_path / "big.bin"
    with open(big, "wb") as handle:
        handle.truncate(GITEE_RELEASE_LIMIT + 1)  # 稀疏文件，不占真实磁盘
    assets = [{"name": "big.bin", "kind": "manifest", "path": str(big), "size": 0}]
    env = {"PANOPTES_GITEE_TOKEN": "fake-gi-1",  # fake fixture
           "PANOPTES_DIST_GITEE": "https://gitee.com/example/panoptes"}
    plan = build_release_plan("0.1.0", env, light_assets=assets)
    step = next(s for s in plan["steps"] if s["id"] == "git_release_gitee")
    assert step["status"] == "blocked"
    assert step["assets"][0]["size"] == GITEE_RELEASE_LIMIT + 1
    assert any("exceeds" in e for e in step["gate_errors"])


def test_sync_repos_runner():
    calls = []

    def runner(cmd, check=False):
        calls.append(list(cmd))
        return subprocess.CompletedProcess(cmd, 0)

    pushed = sync_repos(["github", "gitee"], "v0.1.0", runner=runner)
    assert pushed == ["github", "gitee"]
    assert calls == [["git", "push", "github", "v0.1.0"], ["git", "push", "gitee", "v0.1.0"]]
