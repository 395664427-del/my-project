"""040 评测门禁的 CI 固化（防回退）。

把 `scripts/eval_film_index.py` 的门禁抽成纯函数 `gate_failures(struct, label)` 后，
这里用临时库造四种情况：
1. 正例（卡片全 ok + act_id 合法）→ 门禁空、CLI exit 0；
2. 正例（未跑卡片：全部 unreviewed，计数自洽）→ 仍 exit 0（允许）；
3. 负例（1 个场景写不存在的 act_id）→ exit 1 且输出含 `act_id 孤儿=1`；
4. 负例（coverage 卡片计数与实际不符）→ exit 1 且输出含 `卡片计数合计`。

为什么要正例：门禁最容易写成"永远红"——那样 CI 会被人关掉，比没有门禁更糟。
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

from panoptes.platform.db import Database

REPO = Path(__file__).resolve().parents[3]


def _eval_module():
    spec = importlib.util.spec_from_file_location(
        "eval_film_index", REPO / "scripts" / "eval_film_index.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


def _seed(tmp_path: Path, *, cards: tuple[str, str] = ("ok", "ok"),
          act_id: str = "act_v1_0000", recorded: dict | None = None) -> Path:
    """最小可用库：2 场景 / 2 镜头 / 1 幕段 / 1 行索引。"""
    db_path = tmp_path / "film.db"
    db = Database(db_path)
    coverage = {
        "cards_ok": cards.count("ok"),
        "cards_parse_failed": cards.count("parse_failed"),
        "cards_unreviewed": cards.count("unreviewed"),
        "cards_low_evidence": cards.count("low_evidence"),
        "cards_degraded_skipped": cards.count("degraded_skipped"),
    }
    if recorded:
        coverage.update(recorded)
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO film_indexes (index_id, tenant_id, user_id, video_id,"
            " fingerprint, status, coverage_json, cost_json, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?)",
            ("fix_v1", "t1", "u1", "v1", "film@test", "ready",
             json.dumps(coverage), "{}", "2026-11-10T00:00:00", "2026-11-10T00:00:00"))
        for index, scene_id in enumerate(("scn_1", "scn_2"), start=1):
            cur.execute(
                "INSERT INTO film_shots (shot_id, tenant_id, user_id, video_id,"
                " t_start, t_end, scene_id, segment_id) VALUES (?,?,?,?,?,?,?,?)",
                (f"shot_{index}", "t1", "u1", "v1", float(index - 1), float(index),
                 scene_id, ""))
            cur.execute(
                "INSERT INTO film_scenes (scene_id, tenant_id, user_id, video_id,"
                " act_id, t_start, t_end, card_status, evidence_frames, merge_reasons,"
                " segment_id) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (scene_id, "t1", "u1", "v1", act_id, float(index - 1), float(index),
                 cards[index - 1], "[]", "[]", ""))
        cur.execute(
            "INSERT INTO temporal_segments (segment_id, tenant_id, user_id, video_id,"
            " level, t_start, t_end, method, version, attributes_json, created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            ("act_v1_0000", "t1", "u1", "v1", "act", 0.0, 2.0, "test", "v@1",
             json.dumps({"act_index": 0, "scene_ids": ["scn_1", "scn_2"]}),
             "2026-11-10T00:00:00"))
    return db_path


def _run(module, db_path: Path, tmp_path: Path, capsys):
    code = module.main(["--tenant", "t1", "--user", "u1",
                        "--var-dir", str(tmp_path / "var"),
                        "--target", f"lab|{db_path}|v1|",
                        "--out", str(tmp_path / "report.md"), "--fixes", ""])
    captured = capsys.readouterr()
    return code, captured.out + captured.err


def _struct(module, db_path: Path, tmp_path: Path) -> dict:
    return module.collect_structure(db_path, "v1", "t1", "u1", tmp_path / "var")


def test_positive_gate_passes(tmp_path):
    module = _eval_module()
    db_path = _seed(tmp_path)
    struct = _struct(module, db_path, tmp_path)

    assert module.gate_failures(struct, "lab") == []


def test_positive_all_unreviewed_is_allowed(tmp_path, capsys):
    module = _eval_module()
    db_path = _seed(tmp_path, cards=("unreviewed", "unreviewed"))
    struct = _struct(module, db_path, tmp_path)
    assert module.gate_failures(struct, "lab") == []

    code, output = _run(module, db_path, tmp_path, capsys)
    assert code == 0, output


def test_negative_orphan_act_id_exits_1(tmp_path, capsys):
    module = _eval_module()
    db_path = _seed(tmp_path, act_id="act_bogus_9999")
    struct = _struct(module, db_path, tmp_path)
    failures = module.gate_failures(struct, "lab")
    assert failures == ["lab:act_id 孤儿=1"], failures  # 两个场景共用同一个孤儿 id，按集合计 1

    code, output = _run(module, db_path, tmp_path, capsys)
    assert code == 1, output
    assert "act_id 孤儿=1" in output


def test_negative_card_count_mismatch_exits_1(tmp_path, capsys):
    module = _eval_module()
    db_path = _seed(tmp_path, recorded={"cards_unreviewed": 1})
    struct = _struct(module, db_path, tmp_path)
    failures = module.gate_failures(struct, "lab")
    assert "lab:卡片计数合计=3/2" in failures
    assert "lab:卡片记录与场景不一致" in failures

    code, output = _run(module, db_path, tmp_path, capsys)
    assert code == 1, output
    assert "卡片计数合计" in output
