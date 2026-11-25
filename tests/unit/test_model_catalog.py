"""具体模型选择（DSH 式）单元测：覆盖解析、目录合并与缓存口径。

全部离线、零 token、假 Key（宪法 VIII）：端点用不可解析的公网域名，
DNS 失败按 validate_endpoint 口径放行到请求层，不产生真实网络调用。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from panoptes.platform import model_catalog as cat  # noqa: E402
from panoptes.platform import modelconfig as mc  # noqa: E402
from panoptes.platform import repo  # noqa: E402
from panoptes.platform.config import PlatformSettings  # noqa: E402
from panoptes.platform.db import Database  # noqa: E402
from panoptes.platform.secrets import SecretBox  # noqa: E402

GW = "https://1.1.1.1/v1"  # 公网 IP 字面量：本机 DNS 会把未知域名 fake-IP 到保留网段


@pytest.fixture()
def env(tmp_path):
    db = Database(tmp_path / "catalog.db")
    settings = PlatformSettings(var_dir=tmp_path / "var", repo_root=REPO)
    box = SecretBox(tmp_path / "secret.key")
    cat._FETCH_CACHE.clear()
    mc.set_model_override("")
    yield db, settings, box
    mc.set_model_override("")
    cat._FETCH_CACHE.clear()


def _profile(db, box, *, models=("m-fast", "m-strong"), verified=False, scope="system"):
    row = repo.save_model_profile(
        db, scope=scope, owner_id="" if scope == "system" else "u1",
        name="测试网关", preset="custom", label="测试网关", kind="openai",
        base_url=GW, api_key_enc=box.encrypt("sk-test-0000"), api_key_hint="••••0000",
        models=list(models), fast_model=models[0], strong_model=models[-1],
        vision=True, updated_by="test")
    if verified:
        repo.mark_model_profile_tested(
            db, row["id"], vision_ok=True, tested_models=list(models),
            fingerprint=mc.profile_fingerprint(row))
    return repo.get_model_profile(db, row["id"])


# ---------------------------------------------------------------------------
# normalize_model_id
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("raw,expected", [
    ("qwen4-max", "qwen4-max"),
    ("  hy4-flash  ", "hy4-flash"),
    ("moonshot/kimi-k3.1-pro", "moonshot/kimi-k3.1-pro"),
    ("", ""), (None, ""), ("   ", ""),
    ("bad model", ""), ("bad\nmodel", ""), ("x" * 121, ""),
])
def test_normalize_model_id(raw, expected):
    assert mc.normalize_model_id(raw) == expected


# ---------------------------------------------------------------------------
# resolve 的具体模型覆盖
# ---------------------------------------------------------------------------
def test_resolve_explicit_override_replaces_fast_and_strong(env):
    db, settings, box = env
    _profile(db, box)
    r = mc.resolve(db, settings, box, user_id="u1", fast_default="d-fast",
                   strong_default="d-strong", model_override="qwen4-max")
    assert r.configured
    assert r.fast_model == "qwen4-max"
    assert r.strong_model == "qwen4-max"
    assert "qwen4-max" in r.models
    assert r.base_url == GW  # 覆盖只改模型名，不改端点


def test_resolve_contextvar_override(env):
    db, settings, box = env
    _profile(db, box)
    mc.set_model_override("hy4")
    r = mc.resolve(db, settings, box, user_id="u1", fast_default="d", strong_default="d")
    assert r.fast_model == "hy4" and r.strong_model == "hy4"
    mc.set_model_override("")
    r2 = mc.resolve(db, settings, box, user_id="u1", fast_default="d", strong_default="d")
    assert r2.fast_model == "m-fast"  # 清空后回到档案快模型，不残留


def test_resolve_override_ignored_when_unconfigured(env):
    db, settings, box = env
    r = mc.resolve(db, settings, box, user_id="u1", fast_default="d", strong_default="d",
                   model_override="qwen4-max")
    assert not r.configured
    assert r.fast_model == ""


def test_resolve_invalid_override_keeps_profile(env):
    db, settings, box = env
    _profile(db, box)
    r = mc.resolve(db, settings, box, user_id="u1", fast_default="d", strong_default="d",
                   model_override="bad model")
    assert r.fast_model == "m-fast"


# ---------------------------------------------------------------------------
# entry_meta / meta_map
# ---------------------------------------------------------------------------
def test_entry_meta_route_inherits_base():
    meta = {"glm-5.3": {"label_zh": "GLM 5.3", "label_en": "GLM 5.3", "vision": True}}
    e = cat.entry_meta("tencent/glm-5.3", meta)
    assert e["label_zh"] == "GLM 5.3（腾讯路由）"
    assert e["label_en"] == "GLM 5.3 (Tencent route)"
    assert e["vision"] is True


def test_entry_meta_full_id_wins_over_base():
    meta = {
        "kimi-k3.1-pro": {"label_zh": "Kimi K3.1 Pro", "vision": None},
        "baidu/kimi-k3.1-pro": {"label_zh": "Kimi K3.1 Pro（百度路由）", "vision": True,
                                "note_zh": "已实测", "note_en": "probed"},
    }
    e = cat.entry_meta("baidu/kimi-k3.1-pro", meta)
    assert e["vision"] is True
    assert e["note_zh"] == "已实测"
    assert e["label_zh"] == "Kimi K3.1 Pro（百度路由）"


def test_entry_meta_unknown_vision_is_null():
    e = cat.entry_meta("totally-new-model", {})
    assert e["vision"] is None
    assert e["context"] is None
    assert e["label_zh"]  # 兜底显示名不为空


def test_meta_map_db_override(env):
    db, _settings, _box = env
    repo.put_settings(db, {"model_catalog_meta": '{"hy4": {"label_zh": "混元 4", "vision": true}}'})
    meta = cat.meta_map(db)
    assert meta["hy4"]["label_zh"] == "混元 4"
    assert meta["hy4"]["vision"] is True
    # 数据文件里的其它条目仍在（合并而非替换）
    assert "qwen4-max" in meta


def test_meta_map_bad_json_falls_back(env):
    db, _settings, _box = env
    repo.put_settings(db, {"model_catalog_meta": "{not json"})
    meta = cat.meta_map(db)
    assert "qwen4-max" in meta  # 坏覆盖不摧毁默认目录


# ---------------------------------------------------------------------------
# catalog：实时列表 × 档案，缓存与验证标记
# ---------------------------------------------------------------------------
def test_catalog_lists_gateway_models_with_verified_flag(env, monkeypatch):
    db, settings, box = env
    _profile(db, box, models=("qwen4-max", "hy4"), verified=True)
    calls = []

    def fake_list(base_url, api_key, settings=None, db=None):
        calls.append(base_url)
        return {"ok": True, "supported": True, "models": ["qwen4-max", "hy4", "hy4-flash"], "note": ""}

    monkeypatch.setattr(mc, "list_models", fake_list)
    data = cat.catalog(db, settings, box, user_id="u1")
    ids = [e["id"] for e in data["entries"]]
    assert ids == ["qwen4-max", "hy4", "hy4-flash"]  # 以网关实时列表为准，含档案未列的 hy4-flash
    assert all(e["verified"] for e in data["entries"])
    assert all(e["source"] == "gateway" for e in data["entries"])
    qwen = next(e for e in data["entries"] if e["id"] == "qwen4-max")
    assert qwen["vision"] is True and qwen["context"] == 1000000
    # 短缓存：第二次不再打网关
    cat.catalog(db, settings, box, user_id="u1")
    assert len(calls) == 1


def test_catalog_unverified_profile_flagged(env, monkeypatch):
    db, settings, box = env
    _profile(db, box, verified=False)
    monkeypatch.setattr(mc, "list_models",
                        lambda *a, **k: {"ok": True, "supported": True, "models": ["hy4"], "note": ""})
    data = cat.catalog(db, settings, box, user_id="u1")
    assert data["entries"] and all(not e["verified"] for e in data["entries"])


def test_catalog_falls_back_to_profile_models_when_unsupported(env, monkeypatch):
    db, settings, box = env
    _profile(db, box, models=("manual-model",), verified=True)
    monkeypatch.setattr(mc, "list_models",
                        lambda *a, **k: {"ok": False, "supported": False, "models": [],
                                         "note": "该网关不支持 /models"})
    data = cat.catalog(db, settings, box, user_id="u1")
    assert [e["id"] for e in data["entries"]] == ["manual-model"]
    assert data["entries"][0]["source"] == "profile"
    assert any("不支持" in n for n in data["notes"])  # 失败如实说明


def test_catalog_empty_when_nothing_configured(env):
    db, settings, box = env
    data = cat.catalog(db, settings, box, user_id="u1")
    assert data["entries"] == []
