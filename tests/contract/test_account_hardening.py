"""056 T038：多用户生产加固契约（注册限流/邀请凭证/改密/配额键）。

配额超额 413 的上传侧断言归 US1（T009/T020，依赖上传接线）；此处覆盖账号端点本身。
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from panoptes.platform import repo
from panoptes.platform.app import create_app
from support import H, client, login_admin, platform_settings, register_user, settings  # noqa: F401


def _auth(token: str) -> dict:
    return {**H, "Authorization": f"Bearer {token}"}


def _code(r) -> str:
    return r.json().get("error", {}).get("code", "")


def test_register_burst_rate_limited_and_audited(tmp_path):
    s = platform_settings(tmp_path, register_rate_per_min=2, register_rate_burst=2)
    app = create_app(s)
    with TestClient(app, raise_server_exceptions=False) as c:
        for i in range(2):
            r = c.post("/api/auth/register", headers=H,
                       json={"username": f"bu{i}", "password": "Passw0rd-123", "org": "o"})
            assert r.status_code == 201, r.text
        r = c.post("/api/auth/register", headers=H,
                   json={"username": "bu2", "password": "Passw0rd-123", "org": "o"})
        assert r.status_code == 429, r.text
        assert _code(r) == "register_rate_limited"
        assert "Retry-After" in r.headers
        assert any(a["result"] == "rejected" for a in repo.list_audit(app.state.db, action="register"))
    app.state.runner.shutdown()


def test_register_window_lockout(tmp_path):
    s = platform_settings(tmp_path, register_max_failures=2, register_rate_burst=50,
                          register_rate_per_min=50)
    app = create_app(s)
    with TestClient(app, raise_server_exceptions=False) as c:
        # 两次弱口令失败注册（审计 rejected）
        for i in range(2):
            r = c.post("/api/auth/register", headers=H,
                       json={"username": f"lk{i}", "password": "short", "org": "o"})
            assert r.status_code == 400, r.text
        # 第三次即使合法也被窗口锁定
        r = c.post("/api/auth/register", headers=H,
                   json={"username": "lk_ok", "password": "Passw0rd-123", "org": "o"})
        assert r.status_code == 429, r.text
        assert _code(r) == "register_locked"
    app.state.runner.shutdown()


def test_invite_redeem_once_then_401_and_bare_tenant_rejected(client: TestClient):
    admin = login_admin(client)
    tenant_id = admin["tenant"]["id"]
    r = client.post("/api/admin/invites", headers=H,
                    json={"tenant_id": tenant_id, "role": "member", "label": "测试"})
    assert r.status_code == 201, r.text
    token = r.json()["token"]
    assert token.startswith("inv_")
    # 列表不回完整令牌
    lst = client.get("/api/admin/invites", headers=H).json()["invites"]
    assert all(token not in str(x) for x in lst)
    # 兑换注册成功（加入目标租户，role=member）
    r1 = client.post("/api/auth/register", headers=H,
                     json={"username": "inv_user1", "password": "Passw0rd-123", "invite_code": token})
    assert r1.status_code == 201, r1.text
    assert r1.json()["user"]["tenant_id"] == tenant_id
    assert r1.json()["user"]["role"] == "member"
    # 二次兑换统一 401 invite_invalid
    r2 = client.post("/api/auth/register", headers=H,
                     json={"username": "inv_user2", "password": "Passw0rd-123", "invite_code": token})
    assert r2.status_code == 401 and _code(r2) == "invite_invalid"
    # 裸 tenant id 不再是合法邀请码
    r3 = client.post("/api/auth/register", headers=H,
                     json={"username": "inv_user3", "password": "Passw0rd-123", "invite_code": tenant_id})
    assert r3.status_code == 401 and _code(r3) == "invite_invalid"


def test_admin_invite_revoke(client: TestClient):
    login_admin(client)
    r = client.post("/api/admin/invites", headers=H, json={"role": "member"})
    inv = r.json()["invite"]
    rv = client.post(f"/api/admin/invites/{inv['id']}/revoke", headers=H)
    assert rv.status_code == 200 and rv.json()["invite"]["status"] == "revoked"


def test_password_change_invalidates_old_jwt_and_reissues(client: TestClient):
    reg = register_user(client, "pw_user")
    old_token = reg["token"]
    # 旧口令错误 → 401
    bad = client.post("/api/account/password", headers=_auth(old_token),
                      json={"old_password": "wrong", "new_password": "N3wPassw0rd-456"})
    assert bad.status_code == 401
    # 弱新口令 → 422
    weak = client.post("/api/account/password", headers=_auth(old_token),
                       json={"old_password": "Passw0rd-123", "new_password": "short"})
    assert weak.status_code == 422
    # 正确改密 → 200 + 新 token + 其他设备退出提示
    ok = client.post("/api/account/password", headers=_auth(old_token),
                     json={"old_password": "Passw0rd-123", "new_password": "N3wPassw0rd-456"})
    assert ok.status_code == 200, ok.text
    body = ok.json()
    assert body.get("token") and body["token"] != old_token
    assert body.get("other_devices_signed_out")
    # 旧 JWT 立即失效
    old = client.get("/api/auth/session", headers=_auth(old_token))
    assert old.status_code == 401
    # 新 token 可用
    new = client.get("/api/auth/session", headers=_auth(body["token"]))
    assert new.status_code == 200
    # 审计无口令物质
    for a in repo.list_audit(client.app.state.db, action="password_change"):
        assert "Passw0rd" not in str(a) and "N3wPassw0rd" not in str(a)


def test_admin_user_patch_quota_keys(client: TestClient):
    admin = login_admin(client)
    admin_token = admin["token"]
    reg = register_user(client, "quota_user")  # 注册即登录会切换会话，故下面显式用管理员 Bearer
    uid = reg["user"]["id"]
    r = client.patch(f"/api/admin/users/{uid}", headers=_auth(admin_token),
                     json={"storage_quota_bytes": 1000, "max_running_tasks": 2})
    assert r.status_code == 200, r.text
    assert r.json()["user"]["storage_quota_bytes"] == 1000
    assert r.json()["user"]["max_running_tasks"] == 2
    # 负值拒绝
    neg = client.patch(f"/api/admin/users/{uid}", headers=_auth(admin_token),
                       json={"storage_quota_bytes": -1})
    assert neg.status_code == 400
