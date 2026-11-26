"""056 US3 modelconfig 纯函数补充单测（T031 配套，T030 的单元侧）。

契约级行为（DB 覆盖免重启 / capabilities 三分支 / probe 持久化 / 凭证候选）在
`tests/contract/test_model_access.py`；这里聚焦纯函数的边界与归一化口径，
全部离线、零 token、零真实凭证。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from panoptes.platform import modelconfig as mc  # noqa: E402
from panoptes.platform import repo  # noqa: E402
from panoptes.platform.db import Database  # noqa: E402


@pytest.fixture()
def db(tmp_path):
    return Database(tmp_path / "modelconfig_056.db")


# ---------------------------------------------------------------------------
# normalize_allowed_hosts
# ---------------------------------------------------------------------------
def test_normalize_dedup_and_strip_trailing_dot():
    assert mc.normalize_allowed_hosts("Good.INVALID, good.invalid, sub.good.invalid.") == \
        "good.invalid,sub.good.invalid"


def test_normalize_single_label_hostname_allowed():
    # 纯主机名（无点）也合法；是否放行由后续 SSRF 私网判断决定。
    assert mc.normalize_allowed_hosts("intranet-gw") == "intranet-gw"


@pytest.mark.parametrize("bad", [
    "good.invalid/path", "good.invalid:443", "https://good.invalid", "*.good.invalid",
    "good..invalid", "-good.invalid", "good-.invalid", "good invalid", "good.*",
    "10.0.0.1", "169.254.169.254", "localhost", "foo.localhost", "a@b.invalid",
])
def test_normalize_rejects_bad_entries(bad):
    with pytest.raises(ValueError):
        mc.normalize_allowed_hosts(bad)


def test_normalize_empty_and_none():
    assert mc.normalize_allowed_hosts("") == ""
    assert mc.normalize_allowed_hosts(None) == ""
    assert mc.normalize_allowed_hosts(" , , ") == ""


# ---------------------------------------------------------------------------
# match_preset_by_host
# ---------------------------------------------------------------------------
def test_match_subdomain_and_case_and_path():
    # 子域命中预设主机；大小写/路径不敏感。
    assert mc.match_preset_by_host("https://SUB.Ark.cn-beijing.volces.com/api/v3") == "huoshan"
    assert mc.match_preset_by_host("https://ark.cn-beijing.volces.com") == "huoshan"


def test_match_unknown_and_malformed_is_custom():
    assert mc.match_preset_by_host("https://totally-unknown.invalid/v1") == "custom"
    assert mc.match_preset_by_host("not-a-url") == "custom"
    assert mc.match_preset_by_host("") == "custom"


def test_match_does_not_guess_for_huawei_placeholder():
    # huawei-maas 预设 base_url 为空 → 不参与主机匹配；未知华为网关仍落 custom。
    assert mc.match_preset_by_host("https://maas.myhuaweicloud.invalid/v1") == "custom"


# ---------------------------------------------------------------------------
# profile_capabilities 解析
# ---------------------------------------------------------------------------
def test_capabilities_defaults_when_missing():
    assert mc.profile_capabilities(None) == {"supports_thinking": "auto", "supports_reasoning_effort": False}
    assert mc.profile_capabilities({}) == {"supports_thinking": "auto", "supports_reasoning_effort": False}


def test_capabilities_parses_valid():
    row = {"capabilities_json": '{"supports_thinking":"no","supports_reasoning_effort":true}'}
    assert mc.profile_capabilities(row) == {"supports_thinking": "no", "supports_reasoning_effort": True}


@pytest.mark.parametrize("raw", ["not-json", "[1,2]", '{"supports_thinking":"bogus"}', ""])
def test_capabilities_invalid_falls_back_to_auto(raw):
    assert mc.profile_capabilities({"capabilities_json": raw})["supports_thinking"] == "auto"


# ---------------------------------------------------------------------------
# persist 合并语义
# ---------------------------------------------------------------------------
def _profile(db):
    return repo.save_model_profile(
        db, scope="system", owner_id="", preset="custom", label="L", kind="openai",
        base_url="https://x.invalid/v1", api_key_enc="enc-example", api_key_hint="****",
        models=["m1"], fast_model="m1", strong_model="m1")


def test_persist_unknown_preserves_existing(db):
    row = _profile(db)
    mc.persist_profile_capabilities(db, row["id"], {"supports_thinking": "no"})
    mc.persist_profile_capabilities(db, row["id"], {"supports_thinking": "auto"})
    assert mc.profile_capabilities(repo.get_model_profile(db, row["id"]))["supports_thinking"] == "no"


def test_persist_definite_overwrites(db):
    row = _profile(db)
    mc.persist_profile_capabilities(db, row["id"], {"supports_thinking": "no"})
    mc.persist_profile_capabilities(db, row["id"], {"supports_thinking": "yes"})
    assert mc.profile_capabilities(repo.get_model_profile(db, row["id"]))["supports_thinking"] == "yes"


def test_persist_preserves_reasoning_effort_declaration(db):
    row = _profile(db)
    mc.persist_profile_capabilities(db, row["id"], {"supports_reasoning_effort": True})
    mc.persist_profile_capabilities(db, row["id"], {"supports_thinking": "no"})
    caps = mc.profile_capabilities(repo.get_model_profile(db, row["id"]))
    assert caps["supports_thinking"] == "no" and caps["supports_reasoning_effort"] is True


def test_persist_missing_profile_is_noop(db):
    assert mc.persist_profile_capabilities(db, "mp_nonexistent", {"supports_thinking": "no"}) == {}


def test_persist_does_not_touch_verification(db):
    row = _profile(db)
    fp = mc.profile_fingerprint(row)
    repo.mark_model_profile_tested(db, row["id"], vision_ok=True, tested_models=["m1"], fingerprint=fp)
    mc.persist_profile_capabilities(db, row["id"], {"supports_thinking": "no"})
    after = repo.get_model_profile(db, row["id"])
    assert after["tested_fingerprint"] == fp and after["vision_ok"] == 1
    assert mc.profile_verified(after)


# ---------------------------------------------------------------------------
# profile_fingerprint：能力不入指纹，但实质配置变更仍失效
# ---------------------------------------------------------------------------
def test_fingerprint_ignores_capabilities_but_tracks_config(db):
    row = _profile(db)
    fp = mc.profile_fingerprint(row)
    row["capabilities_json"] = '{"supports_thinking":"no"}'
    assert mc.profile_fingerprint(row) == fp, "能力学习不入指纹"
    row["fast_model"] = "changed"
    assert mc.profile_fingerprint(row) != fp, "实质配置变更仍须使旧测试失效"


# ---------------------------------------------------------------------------
# 预设目录：双语完备 + extend, never rename
# ---------------------------------------------------------------------------
def test_presets_bilingual_and_legacy_preserved():
    legacy = {"huoshan", "huoshan-gateway", "kimi-code", "deepseek", "zhipu", "dashscope", "custom"}
    ids = {p["id"] for p in mc.PRESETS}
    assert legacy <= ids, "既有 7 预设不得改名/删除"
    assert "huawei-maas" in ids
    for p in mc.PRESETS:
        assert p.get("label_zh") and p.get("label_en"), p["id"]
        assert p.get("notes_zh") and p.get("notes_en"), p["id"]


def test_merge_thinking_states_precedence():
    assert mc._merge_thinking_states("yes", "no") == "no"   # 拒绝是实证，优先
    assert mc._merge_thinking_states("yes", "") == "yes"
    assert mc._merge_thinking_states("", "") == "auto"
    assert mc._merge_thinking_states("no", "no") == "no"
