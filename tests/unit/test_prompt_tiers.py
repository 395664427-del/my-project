"""提示词输出分档 lint（VSS 的 OSL 分档思想，2026-11-04）。

约定：每个内置提示词必须显式声明 tier，且**闸门档不得要求结构化 JSON**——
闸门要的是一个判定（越短越好），复核才要判据与证据。混在一起会让每个窗口都付
解释性 token 的钱，而且更慢。
"""

from __future__ import annotations

from panoptes.prompts.registry import build_default_registry

ALLOWED = {"gate", "verdict", "narrative"}


def _templates():
    reg = build_default_registry()
    for name, versions in reg.available().items():
        for version in versions:
            yield name, version, reg.get(name, version)


def test_every_prompt_declares_a_valid_tier():
    bad = [f"{n}@{v}: {t.tier}" for n, v, t in _templates() if t.tier not in ALLOWED]
    assert not bad, "tier 取值必须是 gate/verdict/narrative：" + "; ".join(bad)


def test_gate_prompts_do_not_ask_for_structured_json():
    bad = [f"{n}@{v}" for n, v, t in _templates() if t.tier == "gate" and t.structured]
    assert not bad, "闸门档不得要求结构化 JSON（会推高每窗成本）：" + "; ".join(bad)


def test_at_least_one_gate_and_one_verdict_exist():
    tiers = {t.tier for _, _, t in _templates()}
    assert {"gate", "verdict"} <= tiers
