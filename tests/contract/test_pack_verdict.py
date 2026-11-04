"""031 US5：包内判据完整性在安装期校验（FR-011 / SC-007）。"""

from __future__ import annotations

import json

import pytest

from panoptes.packs import loader
from panoptes.platform.db import Database

CRITERIA = {
    "criteria_id": "demo.detect",
    "version": "1.0",
    "subject_zh": "目标",
    "subject_en": "target",
    "field": "present",
    "tier": "verdict",
    "positive": [{"code": "P1", "kind": "positive", "text_zh": "看得见", "text_en": "visible"}],
    "negative": [{"code": "N1", "kind": "negative", "text_zh": "看不见", "text_en": "invisible"}],
    "counterfactual": {
        "question_zh": "涂黑后还看得到吗？",
        "question_en": "Still visible after blacking it out?",
        "yes_zh": "还看得到 → 按反例处理",
        "yes_en": "still visible → treat as negative",
        "no_zh": "看不到 → 正常判",
        "no_en": "not visible → judge normally",
    },
    "quote_hint_zh": "一句可见特征",
    "quote_hint_en": "one visible feature",
}

VERDICT_BLOCK = """
verdict:
  criteria_ref: [demo.detect@1.0]
  tiers: [verdict]
"""


def write_pack(root, *, doc: dict | None = None, block: str = VERDICT_BLOCK):
    root.mkdir(parents=True, exist_ok=True)
    (root / "manifest.yaml").write_text(
        f"""
manifest_version: '2'
pack_id: demo_verdict
kind: execution
name: {{zh: 演示包, en: Demo pack}}
description: {{zh: 演示, en: Demo}}
version: 0.1.0
maturity: draft
uses_free_signals: true
free_signal_stages: [l0_motion]
tools: [{{name: scan, layer: measurement}}]
event_types:
  - id: collision
    name: {{zh: 碰撞, en: Collision}}
    severity: high
    guidance: {{zh: 复核接触, en: review contact}}
{block}
""",
        encoding="utf-8",
    )
    (root / "rules.yaml").write_text("thresholds: {min_gap_px: 3}\n", encoding="utf-8")
    if doc is not None:
        crit_dir = root / "criteria"
        crit_dir.mkdir(exist_ok=True)
        (crit_dir / f"{doc['criteria_id']}.json").write_text(
            json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    return root


@pytest.fixture()
def env(tmp_path):
    return Database(tmp_path / "t.db"), tmp_path / "packs"


def test_complete_criteria_installs(env, tmp_path):
    db, packs = env
    src = write_pack(tmp_path / "out" / "demo_verdict", doc=CRITERIA)
    result = loader.install_pack(src, tenant_id="t1", db=db, root=packs)
    assert result["ok"]
    manifest = loader.load_pack("demo_verdict", tenant_id="t1", db=db, root=packs)
    assert manifest.verdict.criteria_ref == ["demo.detect@1.0"]


def test_missing_criteria_file_is_rejected(env, tmp_path):
    db, packs = env
    src = write_pack(tmp_path / "out" / "demo_verdict", doc=None)
    with pytest.raises(loader.PackError) as exc:
        loader.install_pack(src, tenant_id="t1", db=db, root=packs)
    assert exc.value.code == "pack_criteria_missing"


def test_missing_negative_is_rejected(env, tmp_path):
    db, packs = env
    bad = {**CRITERIA, "negative": []}
    src = write_pack(tmp_path / "out" / "demo_verdict", doc=bad)
    with pytest.raises(loader.PackError) as exc:
        loader.install_pack(src, tenant_id="t1", db=db, root=packs)
    assert exc.value.code == "pack_criteria_incomplete"


def test_missing_english_is_rejected(env, tmp_path):
    db, packs = env
    bad = {**CRITERIA, "subject_en": ""}
    src = write_pack(tmp_path / "out" / "demo_verdict", doc=bad)
    with pytest.raises(loader.PackError) as exc:
        loader.install_pack(src, tenant_id="t1", db=db, root=packs)
    assert exc.value.code == "pack_criteria_incomplete"


def test_tier_mismatch_is_rejected(env, tmp_path):
    db, packs = env
    bad = {**CRITERIA, "tier": "gate"}
    src = write_pack(tmp_path / "out" / "demo_verdict", doc=bad)
    with pytest.raises(loader.PackError) as exc:
        loader.install_pack(src, tenant_id="t1", db=db, root=packs)
    assert exc.value.code == "pack_criteria_tier_mismatch"
