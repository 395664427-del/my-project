"""040 导入不得清空 ask 成本（账目失真修复）。

背景：`scripts/import_film_index_to_platform.py` 整行替换 `film_indexes`，会把
问答已花的 `cost_json.ask_*` 清零。修法选择"**合并**"而不是加 `ask_json` 列（V27）：
`cost_json` 本来就是成本的家；加列要动 V24 结构/台账/所有读写点，收益只是一个字段位置。

这里测两层：
1. `merge_ask_cost()` 的规则（源 0 → 保留目标；两边都有 → 相加并记 `ask_merged_from`）；
2. 真实跑导入脚本两次：目标库先说 3 次 / 3838 in / 998 out，导入后仍在且不翻倍。
"""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

from panoptes.platform.db import Database

REPO = Path(__file__).resolve().parents[3]


def _import_module():
    spec = importlib.util.spec_from_file_location(
        "import_film_index", REPO / "scripts" / "import_film_index_to_platform.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


def _cost(calls: int = 0, read: int = 0, written: int = 0) -> dict:
    return {"ask_calls": calls, "ask_input_tokens": read,
            "ask_output_tokens": written,
            "ask_models": {"mock-model": calls} if calls else {}}


# ---------------------------------------------------------------------------
# 1. 纯函数规则
# ---------------------------------------------------------------------------
def test_source_zero_keeps_target_cost():
    module = _import_module()
    merged, preserved = module.merge_ask_cost({}, _cost(3, 3838, 998))

    assert merged["ask_calls"] == 3
    assert merged["ask_input_tokens"] == 3838
    assert merged["ask_output_tokens"] == 998
    assert preserved == {"ask_calls": 3, "ask_input_tokens": 3838,
                         "ask_output_tokens": 998}
    assert merged["ask_merged_from"]["ask_calls"] == {"target": 3}


def test_source_explicit_zero_is_treated_as_empty():
    module = _import_module()
    merged, _ = module.merge_ask_cost(_cost(0, 0, 0), _cost(3, 3838, 998))
    assert merged["ask_calls"] == 3


def test_both_sides_sum_up_and_record_origin():
    module = _import_module()
    merged, preserved = module.merge_ask_cost(_cost(2, 100, 20), _cost(3, 3838, 998))

    assert merged["ask_calls"] == 5
    assert merged["ask_input_tokens"] == 3938
    assert merged["ask_output_tokens"] == 1018
    assert merged["ask_models"] == {"mock-model": 5}
    assert preserved["ask_calls"] == 5
    origin = merged["ask_merged_from"]["ask_calls"]
    assert origin == {"source": 2, "target": 3, "sum": 5}


def test_preserve_off_keeps_source_only():
    module = _import_module()
    merged, preserved = module.merge_ask_cost(_cost(2, 100, 20), _cost(3, 3838, 998),
                                             preserve=False)
    assert merged["ask_calls"] == 2
    assert preserved == {}


# ---------------------------------------------------------------------------
# 2. 端到端：真跑导入脚本（临时库）
# ---------------------------------------------------------------------------
def _seed_source(db_path: Path) -> None:
    db = Database(db_path)
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO film_indexes (index_id, tenant_id, user_id, video_id,"
            " fingerprint, status, coverage_json, cost_json, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?)",
            ("fix_v_test", "t_src", "u_src", "v_test", "film@src", "ready",
             "{}", json.dumps({"token": {"measured": 0}}), "2026-11-10T00:00:00",
             "2026-11-10T00:00:00"))


def _seed_owner(db_path: Path, tenant_id: str, user_id: str) -> None:
    """videos 有 FK(tenant_id/user_id)：临时库要先造属主，否则插入被拒。"""
    db = Database(db_path)
    with db.tx() as cur:
        cur.execute("INSERT OR IGNORE INTO tenants (id, name, created_at)"
                    " VALUES (?, ?, ?)", (tenant_id, tenant_id, "2026-11-10T00:00:00"))
        cur.execute(
            "INSERT OR IGNORE INTO users (id, tenant_id, username, password_hash,"
            " created_at) VALUES (?, ?, ?, ?, ?)",
            (user_id, tenant_id, user_id, "x", "2026-11-10T00:00:00"))


def _seed_target(db_path: Path) -> None:
    _seed_owner(db_path, "t_dst", "u_dst")
    db = Database(db_path)
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO film_indexes (index_id, tenant_id, user_id, video_id,"
            " fingerprint, status, coverage_json, cost_json, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?)",
            ("fix_v_test", "t_dst", "u_dst", "v_test", "film@dst", "ready",
             "{}", json.dumps(_cost(3, 3838, 998)), "2026-11-10T00:00:00",
             "2026-11-10T00:00:00"))


def _args(tmp_path: Path) -> list[str]:
    return ["--source-db", str(tmp_path / "src.db"), "--source-tenant", "t_src",
            "--source-user", "u_src", "--platform-db", str(tmp_path / "dst.db"),
            "--video-id", "v_test", "--tenant", "t_dst", "--user", "u_dst",
            "--name", "test film"]


def test_import_keeps_ask_cost_end_to_end(tmp_path):
    module = _import_module()
    _seed_source(tmp_path / "src.db")
    _seed_target(tmp_path / "dst.db")

    assert module.main(_args(tmp_path)) == 0

    target = Database(tmp_path / "dst.db", migrate=False)
    cost = json.loads(target.one(
        "SELECT cost_json FROM film_indexes WHERE video_id='v_test'")["cost_json"])
    assert cost["ask_calls"] == 3
    assert cost["ask_input_tokens"] == 3838
    assert cost["ask_output_tokens"] == 998

    # 再跑一次：幂等，不翻倍
    assert module.main(_args(tmp_path)) == 0
    cost = json.loads(Database(tmp_path / "dst.db", migrate=False).one(
        "SELECT cost_json FROM film_indexes WHERE video_id='v_test'")["cost_json"])
    assert cost["ask_calls"] == 3, "重复导入不能把 ask 次数累加"
    assert cost["ask_input_tokens"] == 3838


def test_import_can_explicitly_drop_cost(tmp_path):
    module = _import_module()
    _seed_source(tmp_path / "src.db")
    _seed_target(tmp_path / "dst.db")
    args = _args(tmp_path) + ["--no-preserve-ask-cost"]

    assert module.main(args) == 0

    cost = json.loads(Database(tmp_path / "dst.db", migrate=False).one(
        "SELECT cost_json FROM film_indexes WHERE video_id='v_test'")["cost_json"])
    assert cost.get("ask_calls", 0) == 0
