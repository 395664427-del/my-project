"""056 T039：邀请凭证生命周期 + 原子兑换（哈希入库、明文仅一次、终态不可逆）。"""

from __future__ import annotations

from datetime import datetime, timedelta

from panoptes.platform import repo, security
from panoptes.platform.db import Database


def _db(tmp_path):
    return Database(tmp_path / "t.db")


def _tenant_user(db, username="admin"):
    t = repo.create_tenant(db, "T")
    u = repo.create_user(db, tenant_id=t["id"], username=username,
                         password="Nimei1234!", role="tenant_admin")
    return t, u


def test_invite_hash_stored_plaintext_never(tmp_path):
    db = _db(tmp_path)
    t, admin = _tenant_user(db)
    full = "inv_plaintext_secret_token"
    inv = repo.create_invite(db, token_hash=security.hash_api_key(full), tenant_id=t["id"],
                             role="member", label="x", created_by=admin["username"])
    assert inv["id"].startswith("inv_")
    assert inv["token_hash"] == security.hash_api_key(full)
    # 任何读取面都不回完整令牌（只存哈希）
    assert full not in str(repo.get_invite(db, inv["id"]))
    assert full not in str(repo.list_invites(db))


def test_invite_redeem_once_then_used_terminal(tmp_path):
    db = _db(tmp_path)
    t, admin = _tenant_user(db)
    h = security.hash_api_key("inv_once")
    repo.create_invite(db, token_hash=h, tenant_id=t["id"], created_by=admin["username"])
    u1 = repo.create_user(db, tenant_id=t["id"], username="m1", password="Nimei1234!")
    row, reason = repo.redeem_invite(db, h, redeemed_user_id=u1["id"])
    assert row is not None and reason == ""
    assert row["used_at"] and row["redeemed_user_id"] == u1["id"]
    # 二次兑换统一失败（used 终态）
    row2, reason2 = repo.redeem_invite(db, h, redeemed_user_id="u_other")
    assert row2 is None and reason2 == "used"


def test_invite_atomic_race_only_one_wins(tmp_path):
    db = _db(tmp_path)
    t, admin = _tenant_user(db)
    h = security.hash_api_key("inv_race")
    repo.create_invite(db, token_hash=h, tenant_id=t["id"], created_by=admin["username"])
    # 模拟两个并发兑换：rowcount 守卫保证仅一次成功
    r1, _ = repo.redeem_invite(db, h, redeemed_user_id="u_a")
    r2, reason2 = repo.redeem_invite(db, h, redeemed_user_id="u_b")
    assert r1 is not None
    assert r2 is None and reason2 in ("used", "race")


def test_invite_revoke_blocks_redeem(tmp_path):
    db = _db(tmp_path)
    t, admin = _tenant_user(db)
    h = security.hash_api_key("inv_rev")
    inv = repo.create_invite(db, token_hash=h, tenant_id=t["id"], created_by=admin["username"])
    repo.revoke_invite(db, inv["id"])
    row, reason = repo.redeem_invite(db, h, redeemed_user_id="u_x")
    assert row is None and reason == "revoked"


def test_invite_expired_blocks_redeem(tmp_path):
    db = _db(tmp_path)
    t, admin = _tenant_user(db)
    h = security.hash_api_key("inv_exp")
    past = (datetime.now().astimezone() - timedelta(hours=1)).isoformat(timespec="seconds")
    repo.create_invite(db, token_hash=h, tenant_id=t["id"], created_by=admin["username"],
                       expires_at=past)
    row, reason = repo.redeem_invite(db, h, redeemed_user_id="u_x")
    assert row is None and reason == "expired"


def test_invite_not_found(tmp_path):
    db = _db(tmp_path)
    row, reason = repo.redeem_invite(db, security.hash_api_key("inv_nope"), redeemed_user_id="u")
    assert row is None and reason == "not_found"
