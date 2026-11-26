"""056 补口：quickstart 一键本地拉起 + 国内镜像默认的单元/契约测试（mock，无真实下载）。

覆盖：镜像选择纯函数（pip/HF/extras/Python 版本门）、--dry-run 零副作用、
source 不执行 main、fetch 脚本候选来源顺序（覆盖/off/cn）与 sha256/尺寸门拒绝坏字节、
预签名 URL 的 query 不进日志（宪法 VIII）。

诚实边界：本文件是脚本干跑 + mock 单测，**不冒充干净新机器真机首装**
（与 056 T059 同口径）。所有 URL/口令均为 example 夹具。
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
QUICKSTART_SH = REPO / "scripts" / "quickstart.sh"
SMALLMODEL_SH = REPO / "scripts" / "fetch_smallmodel.sh"
RETRIEVAL_SH = REPO / "scripts" / "fetch_retrieval_model.sh"
EMBEDDING_SH = REPO / "scripts" / "fetch_embedding_model.sh"

# fake curl：记录参数；按 FAKE_CURL_EXIT 决定成败；成功时向 -o 目标写垃圾字节
# （用于验证 sha256/尺寸门会拒绝坏字节）。
FAKE_CURL = """#!/usr/bin/env bash
echo "curl $*" >> "$MOCK_LOG"
out="" prev=""
for a in "$@"; do
  if [ "$prev" = "-o" ]; then out="$a"; fi
  prev="$a"
done
if [ "${FAKE_CURL_EXIT:-1}" = "0" ] && [ -n "$out" ]; then printf 'garbage-bytes' > "$out"; fi
exit "${FAKE_CURL_EXIT:-1}"
"""


@pytest.fixture()
def fake_bin(tmp_path):
    bindir = tmp_path / "bin"
    bindir.mkdir()
    curl = bindir / "curl"
    curl.write_text(FAKE_CURL, encoding="utf-8")
    curl.chmod(0o755)
    return bindir


def _env(fake_bin, tmp_path, **overrides) -> dict:
    env = {
        **os.environ,
        "PATH": f"{fake_bin}:{os.environ['PATH']}",
        "MOCK_LOG": str(tmp_path / "calls.log"),
    }
    # 清掉可能影响断言的继承值 / drop inherited values that would skew assertions
    for key in ("PANOPTES_MIRROR", "PANOPTES_PIP_INDEX_URL", "PANOPTES_HF_ENDPOINT",
                "HF_ENDPOINT", "PANOPTES_SMALLMODEL_URL", "PANOPTES_RETRIEVAL_MODEL_DIR"):
        env.pop(key, None)
    env.update(overrides)
    return env


def _source_snippet(snippet: str, extra_env: dict | None = None) -> subprocess.CompletedProcess:
    script = "set -euo pipefail\n" f'source "{QUICKSTART_SH}"\n' f"{snippet}\n"
    env = {**os.environ, **(extra_env or {})}
    return subprocess.run(["bash", "-c", script], capture_output=True, text=True, env=env, cwd=str(REPO))


# ---- quickstart 纯函数 / pure helpers ----------------------------------------


def test_source_does_not_run_main():
    r = _source_snippet('qs_pip_index')
    assert r.returncode == 0
    assert "one-click" not in r.stdout  # main 的横幅不得出现 / main banner must not appear
    assert r.stdout.strip() == "https://pypi.tuna.tsinghua.edu.cn/simple"


@pytest.mark.parametrize("mirror,expected", [
    ("cn", "https://pypi.tuna.tsinghua.edu.cn/simple"),
    ("off", "https://pypi.org/simple"),
])
def test_pip_index_mirror_mode(mirror, expected):
    r = _source_snippet(f'MIRROR={mirror}; qs_pip_index')
    assert r.returncode == 0 and r.stdout.strip() == expected


def test_pip_index_explicit_override_wins():
    r = _source_snippet('qs_pip_index', {"PANOPTES_PIP_INDEX_URL": "https://mirror.example/simple"})
    assert r.stdout.strip() == "https://mirror.example/simple"


@pytest.mark.parametrize("mirror,expected", [
    ("cn", "https://hf-mirror.com"),
    ("off", "https://huggingface.co"),
])
def test_hf_endpoint_mirror_mode(mirror, expected):
    r = _source_snippet(f'MIRROR={mirror}; qs_hf_endpoint')
    assert r.returncode == 0 and r.stdout.strip() == expected


def test_hf_endpoint_override_precedence():
    r = _source_snippet('qs_hf_endpoint', {
        "HF_ENDPOINT": "https://hf.example",
        "PANOPTES_HF_ENDPOINT": "https://panoptes.example",
    })
    assert r.stdout.strip() == "https://panoptes.example"
    r = _source_snippet('qs_hf_endpoint', {"HF_ENDPOINT": "https://hf.example"})
    assert r.stdout.strip() == "https://hf.example"


@pytest.mark.parametrize("mode,expected", [
    ("default", "agent perception retrieval"),
    ("minimal", ""),
    ("full", "agent perception retrieval storage redis embeddinggemma interop"),
])
def test_extras_tiers(mode, expected):
    r = _source_snippet(f'MODE={mode}; qs_extras')
    assert r.returncode == 0 and r.stdout.strip() == expected


@pytest.mark.parametrize("version,expected", [
    ("3.11", "ok"), ("3.13", "ok"), ("3.14", "ok"), ("4.0", "ok"),
    ("3.10", "insufficient"), ("2.7", "insufficient"), ("", "insufficient"),
    ("abc", "insufficient"), ("3.11rc1", "insufficient"),
])
def test_python_version_gate(version, expected):
    r = _source_snippet(f'qs_py_ok "{version}"')
    assert r.returncode == 0 and r.stdout.strip() == expected


# ---- quickstart --dry-run：零副作用 ------------------------------------------


def test_dry_run_cn_default_no_side_effects(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    r = subprocess.run(
        ["bash", str(QUICKSTART_SH), "--dry-run"],
        capture_output=True, text=True, cwd=str(REPO),
        env={**os.environ, "PANOPTES_QUICKSTART_ROOT": str(root)},
    )
    assert r.returncode == 0, r.stderr
    assert "pypi.tuna.tsinghua.edu.cn" in r.stdout
    assert "hf-mirror.com" in r.stdout
    assert "no changes made" in r.stdout
    assert not (root / ".venv").exists()
    assert not (root / "var").exists()


def test_dry_run_official_switch(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    r = subprocess.run(
        ["bash", str(QUICKSTART_SH), "--dry-run", "--official"],
        capture_output=True, text=True, cwd=str(REPO),
        env={**os.environ, "PANOPTES_QUICKSTART_ROOT": str(root)},
    )
    assert r.returncode == 0, r.stderr
    assert "https://pypi.org/simple" in r.stdout
    assert "https://huggingface.co" in r.stdout
    assert "pypi.tuna.tsinghua.edu.cn" not in r.stdout


def test_dry_run_full_mentions_embedding(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    r = subprocess.run(
        ["bash", str(QUICKSTART_SH), "--dry-run", "--full"],
        capture_output=True, text=True, cwd=str(REPO),
        env={**os.environ, "PANOPTES_QUICKSTART_ROOT": str(root)},
    )
    assert r.returncode == 0, r.stderr
    assert "EmbeddingGemma-2" in r.stdout


def test_invalid_port_and_mirror_rejected(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    base = {**os.environ, "PANOPTES_QUICKSTART_ROOT": str(root)}
    r = subprocess.run(["bash", str(QUICKSTART_SH), "--dry-run", "--port", "abc"],
                       capture_output=True, text=True, env=base)
    assert r.returncode == 2
    r = subprocess.run(["bash", str(QUICKSTART_SH), "--dry-run"],
                       capture_output=True, text=True, env={**base, "PANOPTES_MIRROR": "bogus"})
    assert r.returncode == 2


# ---- fetch_smallmodel：候选顺序 / 覆盖 / sha256 门 -----------------------------


def _run_smallmodel(fake_bin, tmp_path, dest, **env_overrides):
    env = _env(fake_bin, tmp_path, **env_overrides)
    return subprocess.run(["bash", str(SMALLMODEL_SH), str(dest)],
                          capture_output=True, text=True, env=env, cwd=str(REPO))


def test_smallmodel_cn_candidate_order(fake_bin, tmp_path):
    dest = tmp_path / "yolox_s.onnx"
    r = _run_smallmodel(fake_bin, tmp_path, dest)
    assert r.returncode == 1  # fake curl 全部失败 / all fake downloads fail
    log = (tmp_path / "calls.log").read_text(encoding="utf-8")
    urls = [line.split()[-1] for line in log.splitlines() if line.startswith("curl ")]
    assert urls[0].startswith("https://gh-proxy.com/https://github.com/")
    assert urls[1].startswith("https://ghfast.top/https://github.com/")
    assert urls[2].startswith("https://github.com/")
    assert not dest.exists()


def test_smallmodel_official_mode_origin_only(fake_bin, tmp_path):
    dest = tmp_path / "yolox_s.onnx"
    r = _run_smallmodel(fake_bin, tmp_path, dest, PANOPTES_MIRROR="off")
    assert r.returncode == 1
    log = (tmp_path / "calls.log").read_text(encoding="utf-8")
    urls = [line.split()[-1] for line in log.splitlines() if line.startswith("curl ")]
    assert urls == ["https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0/yolox_s.onnx"]


def test_smallmodel_override_is_only_source_and_query_never_logged(fake_bin, tmp_path):
    dest = tmp_path / "yolox_s.onnx"
    r = _run_smallmodel(
        fake_bin, tmp_path, dest,
        PANOPTES_SMALLMODEL_URL="https://bucket.obs.example/yolox_s.onnx?sig=SUPERSECRET",
    )
    assert r.returncode == 1
    log = (tmp_path / "calls.log").read_text(encoding="utf-8")
    urls = [line.split()[-1] for line in log.splitlines() if line.startswith("curl ")]
    assert urls == ["https://bucket.obs.example/yolox_s.onnx?sig=SUPERSECRET"]
    # 凭证纪律：脚本输出只打印去 query 来源 / script output strips the presigned query
    assert "SUPERSECRET" not in r.stdout and "SUPERSECRET" not in r.stderr
    assert "bucket.obs.example/yolox_s.onnx" in r.stdout


def test_smallmodel_sha_gate_rejects_bad_bytes(fake_bin, tmp_path):
    dest = tmp_path / "yolox_s.onnx"
    # fake curl“成功”但写入垃圾字节 → 每个候选都必须被 sha256 门拒绝。
    # fake curl "succeeds" with garbage bytes -> every candidate must fail the sha256 gate.
    r = _run_smallmodel(fake_bin, tmp_path, dest, FAKE_CURL_EXIT="0")
    assert r.returncode == 1
    assert "sha256" in (r.stdout + r.stderr)
    assert not dest.exists()
    assert not list(tmp_path.glob("yolox_s.onnx.tmp.*"))


# ---- fetch_retrieval_model / fetch_embedding_model：端点与完整性门 ------------


def test_retrieval_default_mirror_with_origin_fallback(fake_bin, tmp_path):
    dest = tmp_path / "siglip2"
    r = subprocess.run(["bash", str(RETRIEVAL_SH)], capture_output=True, text=True,
                       env=_env(fake_bin, tmp_path, PANOPTES_RETRIEVAL_MODEL_DIR=str(dest)))
    assert r.returncode != 0
    log = (tmp_path / "calls.log").read_text(encoding="utf-8")
    assert "https://hf-mirror.com/onnx-community/" in log
    assert "https://huggingface.co/onnx-community/" in log  # 兜底 / fallback
    assert log.index("hf-mirror.com") < log.index("huggingface.co")


def test_retrieval_official_and_override(fake_bin, tmp_path):
    dest = tmp_path / "siglip2"
    r = subprocess.run(["bash", str(RETRIEVAL_SH)], capture_output=True, text=True,
                       env=_env(fake_bin, tmp_path, PANOPTES_RETRIEVAL_MODEL_DIR=str(dest),
                                PANOPTES_MIRROR="off"))
    assert r.returncode != 0
    log = (tmp_path / "calls.log").read_text(encoding="utf-8")
    assert "hf-mirror.com" not in log
    (tmp_path / "calls.log").unlink()
    r = subprocess.run(["bash", str(RETRIEVAL_SH)], capture_output=True, text=True,
                       env=_env(fake_bin, tmp_path, PANOPTES_RETRIEVAL_MODEL_DIR=str(dest),
                                PANOPTES_HF_ENDPOINT="https://my.mirror.example"))
    assert r.returncode != 0
    log = (tmp_path / "calls.log").read_text(encoding="utf-8")
    assert "https://my.mirror.example/onnx-community/" in log


def test_embedding_default_mirror_and_weight_gate(fake_bin, tmp_path):
    dest = tmp_path / "embeddinggemma-2"
    # fake curl“成功”写垃圾字节：小文件放行，model.safetensors 必须被尺寸+sha256 门拒绝。
    # Garbage bytes: small files pass, model.safetensors must fail the size+sha256 gate.
    r = subprocess.run(["bash", str(EMBEDDING_SH), str(dest)], capture_output=True, text=True,
                       env=_env(fake_bin, tmp_path, FAKE_CURL_EXIT="0"))
    assert r.returncode == 1
    log = (tmp_path / "calls.log").read_text(encoding="utf-8")
    assert "https://hf-mirror.com/google/embeddinggemma-2/" in log
    assert "https://huggingface.co/google/embeddinggemma-2/" in log
    assert not (dest / "model.safetensors").exists()
    assert "integrity" in (r.stdout + r.stderr) or "校验" in (r.stdout + r.stderr)


def test_embedding_official_mode(fake_bin, tmp_path):
    dest = tmp_path / "embeddinggemma-2"
    r = subprocess.run(["bash", str(EMBEDDING_SH), str(dest)], capture_output=True, text=True,
                       env=_env(fake_bin, tmp_path, PANOPTES_MIRROR="off"))
    assert r.returncode != 0
    log = (tmp_path / "calls.log").read_text(encoding="utf-8")
    assert "hf-mirror.com" not in log
    assert "https://huggingface.co/google/embeddinggemma-2/" in log
