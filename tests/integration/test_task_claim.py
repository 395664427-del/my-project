"""T012：任务完成必须产出可解析的 Event Claim。

历史缺陷：`build_event_claim` 只被测试调用，生产路径 `claim_ids` 永远为空，
报告页的证据链只有卡片、没有可审计的 Claim。这里验证绑定、幂等与引用可解析。
"""

from __future__ import annotations

from pathlib import Path

from panoptes.evidence import store as evidence_store
from panoptes.evidence.task_binding import bind_task_events
from panoptes.platform.db import Database

PKG = {
    "pack_id": "traffic",
    "events": [{
        "event_id": "ev1",
        "video_id": "v1",
        "type": "collision",
        "severity": "high",
        "label": "event",
        "t_start": 2.0,
        "t_end": 4.5,
        "t_contact_est": 3.2,
        "state": "confirmed",
        "confidence": 0.86,
        "name_zh": "碰撞",
        "name_en": "Collision",
        "rationale": "电动车与面包车接触后倒地",
        "observation_zh": "画面左上的白色面包车与电动两轮车接触",
        "observation_en": "The white van at the upper left contacts the two-wheeler",
        "guidance_zh": "建议人工复核接触时刻",
        "guidance_en": "Review the contact moment",
        "evidence": {
            "frames": ["frames/f_0003_20s.jpg", "frames/f_0004_50s.jpg"],
            "measurement": {"verdict": "collision", "confidence": 0.9,
                            "deterministic_impact": True},
            "model_quotes": ["接触发生在第 3 秒（v-gap@1.0）"],
        },
        "limitations": [],
    }],
}


def _run_dir(tmp_path: Path) -> Path:
    run_dir = tmp_path / "run"
    (run_dir / "frames").mkdir(parents=True)
    for name in ("f_0003_20s.jpg", "f_0004_50s.jpg"):
        (run_dir / "frames" / name).write_bytes(b"\xff\xd8\xff\xd9")
    return run_dir


def test_bind_events_creates_resolvable_claims(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db")
    run_dir = _run_dir(tmp_path)
    result = bind_task_events(
        db, tenant_id="t1", user_id="u1", task_id="task1", video_id="v1",
        pkg=PKG, run_dir=run_dir)

    assert result["claim_ids"], "任务完成后必须至少有一条 Claim"
    assert result["observation_ids"]
    claim = evidence_store.get_claim(db, "t1", "u1", result["claim_ids"][0])
    assert claim is not None
    assert claim["state"] in ("confirmed", "suspected")
    assert claim["evidence_ids"], "Claim 必须挂到证据上"
    for obs_id in claim["evidence_ids"]:
        assert evidence_store.get_observation(db, "t1", "u1", obs_id) is not None


def test_bind_events_is_idempotent(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db")
    run_dir = _run_dir(tmp_path)
    first = bind_task_events(db, tenant_id="t1", user_id="u1", task_id="task1",
                             video_id="v1", pkg=PKG, run_dir=run_dir)
    second = bind_task_events(db, tenant_id="t1", user_id="u1", task_id="task1",
                              video_id="v1", pkg=PKG, run_dir=run_dir)
    assert first["claim_ids"] == second["claim_ids"]
    rows = db.query("SELECT claim_id FROM claims")
    assert len(rows) == len(first["claim_ids"])


def test_missing_frames_do_not_fabricate_evidence(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db")
    pkg = {"events": [{**PKG["events"][0],
                       "evidence": {"frames": ["frames/nope.jpg"]}}]}
    result = bind_task_events(db, tenant_id="t1", user_id="u1", task_id="task2",
                              video_id="v1", pkg=pkg, run_dir=_run_dir(tmp_path))
    assert result["claim_ids"] == []
    assert any("frame_missing" in item for item in result["limitations"])


def test_tenant_isolation_of_claims(tmp_path: Path) -> None:
    db = Database(tmp_path / "t.db")
    result = bind_task_events(db, tenant_id="t1", user_id="u1", task_id="task3",
                              video_id="v1", pkg=PKG, run_dir=_run_dir(tmp_path))
    claim_id = result["claim_ids"][0]
    # 跨租户与不存在同形：返回 None，不泄露存在性。
    assert evidence_store.get_claim(db, "t2", "u1", claim_id) is None
    assert evidence_store.get_claim(db, "t1", "u2", claim_id) is None
