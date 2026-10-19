"""003 平台后端集成测试（无网络、零 token）。

覆盖 spec 的可验收条款：US1 上传→任务→产物、US2 租户隔离、US3 API Key、
US4 双语与语言协商、US5 受权媒体、模型配置的解析优先级与密钥不外泄。
执行类用例跑**真实的引擎子进程**（scan 模式零 token），因此这里验的是端到端链路，
不是桩。
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))

from panoptes.platform.app import create_app  # noqa: E402
from panoptes.platform.config import PlatformSettings  # noqa: E402
from panoptes.platform.messages import audit as messages_audit  # noqa: E402

pytestmark = pytest.mark.integration

H = {"X-Panoptes-Client": "web"}
ADMIN = ("jamespang", "Nimei1234")


# ---------------------------------------------------------------------------
# 夹具
# ---------------------------------------------------------------------------
@pytest.fixture()
def settings(tmp_path: Path) -> PlatformSettings:
    return PlatformSettings(var_dir=tmp_path / "var", repo_root=REPO, task_concurrency=1)


@pytest.fixture()
def client(settings: PlatformSettings):
    app = create_app(settings)
    with TestClient(app, raise_server_exceptions=False) as c:
        c.app = app
        yield c
    app.state.runner.shutdown()


def login(client: TestClient, username: str, password: str):
    r = client.post("/api/auth/login", json={"username": username, "password": password}, headers=H)
    assert r.status_code == 200, r.text
    return r.json()


def register(client: TestClient, username: str, org: str = ""):
    r = client.post("/api/auth/register", headers=H, json={
        "username": username, "password": "Passw0rd-123", "org": org or f"{username} 的组织",
    })
    assert r.status_code == 201, r.text
    return r.json()


def make_video(path: Path, seconds: float = 3.0) -> Path:
    """临时生成一段可解码的小视频（真实 ffmpeg，不用假文件）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
         f"testsrc=size=320x240:rate=25", "-t", str(seconds), "-pix_fmt", "yuv420p", str(path)],
        check=True,
    )
    return path


def upload(client: TestClient, path: Path, name: str = "clip.mp4") -> dict:
    with open(path, "rb") as f:
        r = client.post("/api/videos", headers=H, files={"file": (name, f, "video/mp4")})
    assert r.status_code == 201, r.text
    return r.json()["video"]


def wait_task(client: TestClient, task_id: str, timeout: float = 180.0, lang: str = "") -> dict:
    q = f"?lang={lang}" if lang else ""
    deadline = time.time() + timeout
    while time.time() < deadline:
        r = client.get(f"/api/tasks/{task_id}{q}", headers=H)
        assert r.status_code == 200, r.text
        detail = r.json()
        status = detail["platform"]["status"]
        if status in ("succeeded", "failed", "canceled"):
            return detail
        time.sleep(0.5)
    raise AssertionError(f"任务 {task_id} 在 {timeout}s 内未到终态")


# ---------------------------------------------------------------------------
# US4 / 平台基础
# ---------------------------------------------------------------------------
def test_messages_bilingual_complete():
    """宪法 Principle IV 的可执行证明：平台文案缺翻数必须为 0。"""
    report = messages_audit()
    assert report["ok"], f"缺翻：{report['missing']}"
    assert report["total"] > 30


def test_health_declares_platform(client: TestClient):
    h = client.get("/api/health").json()
    assert h["ok"] and h["platform"] is True
    assert "auth" in h["capabilities"]
    # 默认管理员口令尚未修改时必须**如实提示**，不能假装安全
    assert any("默认管理员口令" in n for n in h["notes"])


def test_bootstrap_admin_login_and_bad_credentials(client: TestClient):
    data = login(client, *ADMIN)
    assert data["user"]["role"] == "platform_admin"
    assert data["tenant"]["name"]

    bad = client.post("/api/auth/login", headers=H,
                      json={"username": ADMIN[0], "password": "wrong-password"})
    assert bad.status_code == 401
    assert bad.json()["error"]["code"] == "bad_credentials"

    who = client.get("/api/auth/session").json()
    assert who["user"]["username"] == ADMIN[0]
    assert who["capabilities"]["admin"] is True


def test_language_negotiation(client: TestClient):
    login(client, *ADMIN)
    # ?lang=en 优先
    r = client.get("/api/auth/session?lang=en")
    assert r.json()["lang"] == "en"
    # 不带参数 → 用户默认（zh）
    assert client.get("/api/auth/session").json()["lang"] == "zh"
    # Accept-Language: en 协商生效
    assert client.get("/api/auth/session", headers={"Accept-Language": "en-US,en;q=0.9"}).json()["lang"] == "en"
    # 不支持的语种 → 回落并明示实际所用语言
    fallback = client.get("/api/auth/session", headers={"Accept-Language": "ja"}).json()
    assert fallback["lang"] == "zh"
    # 错误消息也按语言协商
    err = client.post("/api/auth/login?lang=en", headers=H,
                      json={"username": "nobody", "password": "x"})
    assert err.status_code == 401
    assert "Incorrect account" in err.json()["error"]["message"]
    # 用户偏好持久化后，无参数请求跟随用户
    assert client.patch("/api/auth/prefs", headers=H, json={"lang": "en"}).status_code == 200
    assert client.get("/api/auth/session").json()["lang"] == "en"
    client.patch("/api/auth/prefs", headers=H, json={"lang": "zh"})


def test_csrf_header_required_for_cookie_writes(client: TestClient):
    login(client, *ADMIN)
    r = client.put("/api/model/config", json={"preset": "huoshan"})   # 故意不带 CSRF 头
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "forbidden"


# ---------------------------------------------------------------------------
# US2 租户隔离
# ---------------------------------------------------------------------------
def test_tenant_isolation_is_total_and_indistinguishable(client: TestClient, tmp_path: Path):
    a = register(client, "alice_a", "A 公司")
    video = upload(client, make_video(tmp_path / "a.mp4"))
    task = client.post("/api/tasks", headers=H,
                       json={"video_id": video["id"], "mode": "scan"}).json()["task"]
    wait_task(client, task["id"])

    # 换 B 租户
    b = register(client, "bob_b", "B 公司")
    assert a["tenant"]["id"] != b["tenant"]["id"]

    # B 看不到 A 的任何东西
    assert all(t["id"] != task["id"] for t in client.get("/api/tasks", headers=H).json()["tasks"])
    assert client.get("/api/videos", headers=H).json()["videos"] == []

    for path in (f"/api/tasks/{task['id']}", f"/api/media/{task['id']}",
                 f"/api/tasks/{task['id']}/artifact/report.md",
                 f"/api/tasks/{task['id']}/artifact/player_package.json",
                 f"/api/media/{task['id']}/frames/whatever.jpg"):
        r = client.get(path, headers=H)
        assert r.status_code == 404, f"{path} 应被拒：{r.status_code}"
    # 拒绝与"不存在"不可区分：错误码与消息都一致
    rnd = client.get("/api/tasks/task_deadbeefdeadbeef", headers=H)
    assert rnd.status_code == 404
    assert client.get(f"/api/tasks/{task['id']}", headers=H).json()["error"]["code"] == \
        rnd.json()["error"]["code"] == "not_found"

    # 删除视频也只能删自己的
    assert client.delete(f"/api/videos/{video['id']}", headers=H).status_code == 404

    # 自己的任务仍然可读（证明上面的 404 来自隔离而不是接口坏了）
    login(client, "alice_a", "Passw0rd-123")
    assert client.get(f"/api/tasks/{task['id']}", headers=H).status_code == 200


def test_media_range_and_frames(client: TestClient, tmp_path: Path):
    login(client, *ADMIN)
    video = upload(client, make_video(tmp_path / "v.mp4"))
    task = client.post("/api/tasks", headers=H,
                       json={"video_id": video["id"], "mode": "scan"}).json()["task"]
    detail = wait_task(client, task["id"])

    full = client.get(f"/api/media/{task['id']}", headers=H)
    assert full.status_code == 200
    assert full.headers["accept-ranges"] == "bytes"

    part = client.get(f"/api/media/{task['id']}", headers={**H, "Range": "bytes=0-1023"})
    assert part.status_code == 206
    assert len(part.content) == 1024
    assert part.headers["content-range"].startswith("bytes 0-1023/")

    bad = client.get(f"/api/media/{task['id']}", headers={**H, "Range": "bytes=99999999-"})
    assert bad.status_code == 416

    # 证据帧（scan 没有事件，就没有帧目录）——不存在的帧必须 404 而不是空文件
    assert client.get(f"/api/media/{task['id']}/frames/none.jpg", headers=H).status_code == 404
    assert detail["summary"]["has"]["package"] is True


# ---------------------------------------------------------------------------
# US1 上传 → 任务 → 产物
# ---------------------------------------------------------------------------
def test_scan_task_end_to_end(client: TestClient, tmp_path: Path):
    login(client, *ADMIN)
    video = upload(client, make_video(tmp_path / "e2e.mp4"))
    # 时长/帧率是 ffprobe 实测
    assert video["duration_s"] == pytest.approx(3.0, abs=0.3)
    assert video["fps"] == pytest.approx(25.0, abs=0.1)
    assert video["n_frames"] == 75
    assert video["width"] == 320 and video["height"] == 240

    submitted = client.post("/api/tasks", headers=H, json={
        "video_id": video["id"], "mode": "scan", "concern": "看看有没有异常",
    })
    assert submitted.status_code == 202
    task = submitted.json()["task"]
    assert task["status"] in ("queued", "running", "succeeded")
    assert task["platform"]["mode"] == "scan"

    detail = wait_task(client, task["id"])
    assert detail["platform"]["status"] == "succeeded", detail["platform"]["error"]
    summary = detail["summary"]
    assert summary["status"] == "l0_only"          # 只跑了免费信号层，必须如实标注
    assert summary["has"]["package"] is True
    assert detail["pkg"]["layers"]["l0"]["state"] == "measured"
    assert detail["pkg"]["layers"]["sweep"]["state"] == "pending"
    # 进度文件被解析出真实阶段（不是编造的）
    assert "L0" in detail["platform"]["progress"]["stages"]

    # 产物可下载，且形状对得上
    pkg = client.get(f"/api/tasks/{task['id']}/artifact/player_package.json", headers=H)
    assert pkg.status_code == 200
    assert pkg.json()["package_version"]
    assert client.get(f"/api/tasks/{task['id']}/artifact/report.md", headers=H).status_code == 404
    assert client.get(f"/api/tasks/{task['id']}/artifact/../../etc/passwd", headers=H).status_code == 404

    listed = client.get("/api/tasks", headers=H).json()["tasks"]
    assert [t["id"] for t in listed] == [task["id"]]
    assert listed[0]["platform"]["status"] == "succeeded"


def test_upload_rejects_unreadable_and_does_not_register(client: TestClient, tmp_path: Path):
    login(client, *ADMIN)
    fake = tmp_path / "not_a_video.mp4"
    fake.write_bytes(b"this is definitely not a video" * 10)
    r = client.post("/api/videos", headers=H, files={"file": ("not_a_video.mp4", open(fake, "rb"), "video/mp4")})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "video_unreadable"
    # 宪法 V：不可解析的输入不得登记为资产，也不得产出"无事件"式结论
    assert client.get("/api/videos", headers=H).json()["videos"] == []


def test_analyze_requires_model_config(client: TestClient, tmp_path: Path, settings: PlatformSettings):
    """未配置模型时 analyze 被拒（422），且**不产生任务**（不留假运行中的记录）。"""
    login(client, *ADMIN)
    video = upload(client, make_video(tmp_path / "m.mp4"))
    # 关掉本机网关回落，模拟"什么都没配"
    settings.allow_local_gateway = False
    r = client.post("/api/tasks", headers=H, json={"video_id": video["id"], "mode": "analyze"})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "model_not_configured"
    assert "模型与接入" in r.json()["error"]["message"]
    assert client.get("/api/tasks", headers=H).json()["tasks"] == []


def test_second_upload_same_name_is_independent(client: TestClient, tmp_path: Path):
    """同一租户重复上传同名视频：各自独立，互不覆盖（Edge Case）。"""
    login(client, *ADMIN)
    v1 = upload(client, make_video(tmp_path / "same.mp4"), name="same.mp4")
    v2 = upload(client, make_video(tmp_path / "same2.mp4"), name="same.mp4")
    assert v1["id"] != v2["id"]
    assert len(client.get("/api/videos", headers=H).json()["videos"]) == 2


# ---------------------------------------------------------------------------
# US3 API Key
# ---------------------------------------------------------------------------
def test_api_key_lifecycle_and_audit(client: TestClient, tmp_path: Path):
    login(client, *ADMIN)
    created = client.post("/api/keys", headers=H, json={"label": "集成方 A"})
    assert created.status_code == 201
    full = created.json()["key"]
    assert full.startswith("pk_")
    key_id = created.json()["api_key"]["id"]

    # 再次查询只回前缀，不回完整值
    keys = client.get("/api/keys", headers=H).json()["keys"]
    assert keys[0]["prefix"] == full[:11]
    assert full not in json.dumps(keys, ensure_ascii=False)

    # 用 Key 认证（无需 Cookie）走一遍只读接口
    r = client.get("/api/tasks", headers={"Authorization": f"Bearer {full}"})
    assert r.status_code == 200
    # 使用被计量
    assert client.get("/api/keys", headers=H).json()["keys"][0]["calls"] >= 1

    # 吊销后立即失效
    assert client.delete(f"/api/keys/{key_id}", headers=H).status_code == 200
    assert client.get("/api/tasks", headers={"Authorization": f"Bearer {full}"}).status_code == 401

    entries = client.get("/api/admin/audit?limit=200", headers=H).json()["entries"]
    actions = {e["action"] for e in entries}
    assert {"apikey_create", "apikey_revoke", "login"} <= actions
    assert all("pk_" not in json.dumps(e, ensure_ascii=False) for e in entries), "审计里不得出现完整密钥"


def test_quota_blocks_submission_without_calls(client: TestClient, tmp_path: Path, settings: PlatformSettings):
    admin = login(client, *ADMIN)
    tenant_id = admin["tenant"]["id"]
    video = upload(client, make_video(tmp_path / "q.mp4"))
    assert client.patch(f"/api/admin/tenants/{tenant_id}", headers=H,
                        json={"call_quota": 1}).status_code == 200

    from panoptes.platform.db import Database

    db = Database(settings.db_path)
    with db.tx() as cur:
        cur.execute("UPDATE tenants SET calls_used = 1 WHERE id = ?", (tenant_id,))

    r = client.post("/api/tasks", headers=H, json={"video_id": video["id"], "mode": "scan"})
    assert r.status_code == 429
    assert r.json()["error"]["code"] == "quota_exceeded"
    assert client.get("/api/tasks", headers=H).json()["tasks"] == []
    assert any(e["action"] == "quota_reject"
               for e in client.get("/api/admin/audit", headers=H).json()["entries"])


# ---------------------------------------------------------------------------
# §7 模型配置
# ---------------------------------------------------------------------------
def test_model_presets_contract(client: TestClient):
    login(client, *ADMIN)
    data = client.get("/api/model/presets").json()
    ids = [p["id"] for p in data["presets"]]
    assert "huoshan" in ids and "kimi-code" in ids and "custom" in ids
    assert "allow_user_config" in data and "allow_system_models" in data
    huoshan = next(p for p in data["presets"] if p["id"] == "huoshan")
    models = [m["id"] for m in huoshan["models"]]
    # 系统默认要用的两个模型必须在预设里
    assert "deepseek-v4.1-flash" in models and "glm-5.3-flash" in models
    assert all(m["label_zh"] and m["label_en"] for m in huoshan["models"]), "预设模型名也必须双语"


def test_model_config_priority_and_masking(client: TestClient, settings: PlatformSettings):
    login(client, *ADMIN)
    secret = "sk-system-secret-ABCD1234"
    assert client.put("/api/admin/model", headers=H, json={
        "preset": "huoshan", "base_url": "https://example.invalid/v1", "api_key": secret,
        "models": ["deepseek-v4.1-flash", "glm-5.3-flash"],
        "fast_model": "deepseek-v4.1-flash", "strong_model": "glm-5.3-flash",
    }).status_code == 200

    cfg = client.get("/api/model/config").json()
    assert cfg["source"] == "system"
    assert cfg["effective"]["api_key_hint"].endswith("1234")
    assert secret not in json.dumps(cfg, ensure_ascii=False), "读接口绝不能回显完整密钥"
    assert cfg["system"]["fast_model"] == "deepseek-v4.1-flash"

    # 用户自有配置优先
    user_secret = "sk-user-secret-WXYZ9999"
    r = client.put("/api/model/config", headers=H, json={
        "preset": "custom", "base_url": "https://user.example.invalid/v1", "api_key": user_secret,
        "models": ["my-vision-model"], "fast_model": "my-vision-model", "strong_model": "my-vision-model",
    })
    assert r.status_code == 200
    cfg = client.get("/api/model/config").json()
    assert cfg["source"] == "user"
    assert cfg["effective"]["fast_model"] == "my-vision-model"
    assert user_secret not in json.dumps(cfg, ensure_ascii=False)

    # 留空 api_key = 沿用已存值（不得变成空 key）
    assert client.put("/api/model/config", headers=H, json={
        "preset": "custom", "base_url": "https://user.example.invalid/v1",
        "models": ["my-vision-model"], "fast_model": "my-vision-model", "strong_model": "my-vision-model",
    }).status_code == 200
    assert client.get("/api/model/config").json()["source"] == "user"

    # 清除 → 回落系统默认
    assert client.delete("/api/model/config", headers=H).json()["source"] == "system"

    # 新用户没有自有配置 → 用系统默认（"其他用户零配置可用"）
    register(client, "carol_c", "C 公司")
    cfg2 = client.get("/api/model/config").json()
    assert cfg2["source"] == "system"

    # 关闭用户自配后，写入被拒（注册会切走会话，这里重新以管理员身份操作）
    login(client, *ADMIN)
    assert client.patch("/api/admin/settings", headers=H,
                        json={"allow_user_config": False}).status_code == 200
    assert client.put("/api/model/config", headers=H, json={
        "preset": "custom", "base_url": "https://x.invalid/v1", "api_key": "k",
        "fast_model": "m", "strong_model": "m",
    }).status_code == 403
    assert client.patch("/api/admin/settings", headers=H, json={"allow_user_config": True}).status_code == 200


def test_model_config_validation(client: TestClient):
    login(client, *ADMIN)
    r = client.put("/api/model/config", headers=H,
                   json={"preset": "custom", "base_url": "", "fast_model": "", "strong_model": ""})
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "model_config_invalid"
    assert "base_url" in r.json()["error"]["message"]


def test_secret_is_encrypted_at_rest(client: TestClient, settings: PlatformSettings):
    """密钥不得以明文落在库里（宪法 VIII 的有界例外：加密落盘 + 只回掩码）。"""
    login(client, *ADMIN)
    secret = "sk-plaintext-must-not-appear-7777"
    client.put("/api/admin/model", headers=H, json={
        "preset": "custom", "base_url": "https://enc.invalid/v1", "api_key": secret,
        "models": ["m"], "fast_model": "m", "strong_model": "m",
    })
    raw = (settings.var_dir / "platform.db").read_bytes()
    assert secret.encode() not in raw, "完整密钥出现在数据库文件里"
    key_file = settings.var_dir / "secret.key"
    assert key_file.exists()
    assert oct(key_file.stat().st_mode)[-3:] == "600", "加密密钥文件权限必须是 0600"


def test_import_local_gateway_is_opt_in(client: TestClient, settings: PlatformSettings):
    """「读取本机配置」只在管理员显式调用时发生；未配置系统模型时不自动落库。"""
    login(client, *ADMIN)
    before = client.get("/api/admin/model").json()
    assert before["system"] is None
    r = client.post("/api/admin/model/import-local", headers=H)
    # 本机可能没有可用网关（CI/干净机器）：此时必须给明确原因，而不是成功一个空配置
    assert r.status_code in (200, 422)
    if r.status_code == 422:
        assert r.json()["error"]["code"] == "model_unreachable"
    else:
        cfg = r.json()["config"]
        assert cfg["fast_model"] == "deepseek-v4.1-flash"
        assert cfg["strong_model"] == "glm-5.3-flash"
        assert "key" not in json.dumps(cfg).lower() or "api_key_hint" in cfg


# ---------------------------------------------------------------------------
# 管理面
# ---------------------------------------------------------------------------
def test_admin_user_management_and_last_admin_protection(client: TestClient):
    admin = login(client, *ADMIN)
    created = client.post("/api/admin/users", headers=H, json={
        "username": "ops_user", "password": "Ops-Passw0rd", "role": "member", "display_name": "运维",
    })
    assert created.status_code == 201
    uid = created.json()["user"]["id"]
    assert created.json()["user"]["tenant_id"] == admin["tenant"]["id"]

    assert client.patch(f"/api/admin/users/{uid}", headers=H, json={"enabled": False}).status_code == 200
    assert client.post("/api/auth/login", headers=H,
                       json={"username": "ops_user", "password": "Ops-Passw0rd"}).status_code == 403

    # 最后一个平台管理员不得被停用/降级
    me = admin["user"]["id"]
    r = client.patch(f"/api/admin/users/{me}", headers=H, json={"enabled": False})
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "last_admin_protected"

    # 普通用户看不到管理面
    register(client, "dave_d", "D 公司")
    assert client.get("/api/admin/users", headers=H).status_code == 403


def test_password_change_invalidates_old_token(client: TestClient):
    data = register(client, "erin_e", "E 公司")
    token = data["token"]
    assert client.get("/api/auth/session", headers={"Authorization": f"Bearer {token}"}).status_code == 200
    # 管理员改密 → 旧令牌立即失效
    login(client, *ADMIN)
    users = {u["username"]: u for u in client.get("/api/admin/users", headers=H).json()["users"]}
    assert client.patch(f"/api/admin/users/{users['erin_e']['id']}", headers=H,
                        json={"password": "Brand-New-Pass1"}).status_code == 200
    assert client.get("/api/auth/session", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_restart_marks_orphan_tasks_failed(settings: PlatformSettings):
    """FR-022：重启后不得留下"假的运行中"。"""
    app = create_app(settings)
    db = app.state.db
    from panoptes.platform import repo

    tenant = repo.create_tenant(db, "重启租户")
    user = repo.create_user(db, tenant_id=tenant["id"], username="restart_u", password="Passw0rd-123")
    video = repo.create_video(db, tenant_id=tenant["id"], user_id=user["id"], name="x.mp4",
                              rel_path="uploads/x.mp4", size_bytes=1,
                              probe={"duration_s": 1, "fps": 25, "width": 2, "height": 2, "n_frames": 25})
    task = repo.create_task(db, tenant_id=tenant["id"], user_id=user["id"], video_id=video["id"],
                            mode="scan", concern="", pack="traffic", strictness="normal", lang="zh",
                            model_source="none", model_label="", model_fast="", model_strong="")
    repo.update_task(db, task["id"], status="running")
    app.state.runner.shutdown()

    app2 = create_app(settings)
    with TestClient(app2, raise_server_exceptions=False) as c:
        assert app2.state.interrupted >= 1
        row = c.app.state.db.one("SELECT * FROM tasks WHERE id = ?", (task["id"],))
        assert row["status"] == "failed"
        assert "重启" in row["error"]
    app2.state.runner.shutdown()


def test_local_gateway_never_leaks_key_suffix(client: TestClient, settings: PlatformSettings):
    """本机/环境网关是**宿主凭证**：连后 4 位都不回显（普通成员也可能读这个接口）。

    只有用户自己填的密钥才回掩码——那本来就是他自己输入的。
    """
    settings.gateway_base_url = "https://host-gateway.invalid/v1"
    settings.gateway_api_key = "sk-host-secret-NEVER-SHOW-9876"
    settings.allow_system_models = False          # 排除系统默认干扰，逼它落到 local
    login(client, *ADMIN)

    cfg = client.get("/api/model/config").json()
    assert cfg["source"] == "local"
    assert cfg["effective"]["api_key_hint"] == "", "本机网关不得回显任何密钥字符（含后 4 位）"
    body = json.dumps(cfg, ensure_ascii=False)
    assert "9876" not in body and "sk-host-secret" not in body
    # 说明文字必须双语（FR-034）
    assert "环境变量" in cfg["hints"][-1] or "environment" in cfg["hints"][-1].lower()
    en = client.get("/api/model/config?lang=en").json()
    assert all("\\u" not in h and not any("\u4e00" <= ch <= "\u9fff" for ch in h) for h in en["hints"]), \
        f"英文语境下不应出现中文说明：{en['hints']}"


def test_task_lifecycle_note_is_bilingual(client: TestClient, tmp_path: Path):
    """任务生命周期说明由平台产生 → 必须双语（不能把中文塞给英文界面）。"""
    login(client, *ADMIN)
    video = upload(client, make_video(tmp_path / "b.mp4", 1.0))
    task = client.post("/api/tasks?lang=en", headers=H,
                       json={"video_id": video["id"], "mode": "scan"}).json()["task"]
    # 提交响应（?lang=en）里的说明就该是英文
    zh = lambda text: any("\u4e00" <= ch <= "\u9fff" for ch in text)
    assert not zh(task["status_note"]), f"英文语境的提交响应带了中文说明：{task['status_note']}"
    # 详情页跟随请求语言协商（不带 lang → 用户默认 zh；带 lang=en → 英文）
    assert zh(wait_task(client, task["id"])["summary"]["status_note"]), "中文语境下应给中文说明"
    en_detail = wait_task(client, task["id"], lang="en")
    assert not zh(en_detail["summary"]["status_note"]), \
        f"英文任务状态说明是中文：{en_detail['summary']['status_note']}"
    # 产物自身语言单独记录：界面语言与它不一致时，界面才能如实标注"引擎原文"
    assert en_detail["platform"]["text_lang"] == "en"
    assert en_detail["summary"]["text_lang"] == "en"


def test_openapi_documents_public_endpoints(client: TestClient):
    spec = client.get("/api/openapi.json").json()
    paths = spec["paths"]
    for p in ("/api/auth/login", "/api/videos", "/api/tasks", "/api/model/config",
              "/api/admin/model", "/api/keys", "/api/media/{task_id}"):
        assert p in paths, f"OpenAPI 未覆盖 {p}"


def test_registration_creates_isolated_tenant(client: TestClient):
    a = register(client, f"u{uuid.uuid4().hex[:8]}", "甲单位")
    b = register(client, f"u{uuid.uuid4().hex[:8]}", "乙单位")
    assert a["tenant"]["id"] != b["tenant"]["id"]
    assert a["user"]["role"] == "tenant_admin"
    # 邀请码 = 租户 id：带码注册加入既有租户
    c = register_with_invite(client, f"u{uuid.uuid4().hex[:8]}", a["tenant"]["id"])
    assert c["tenant"]["id"] == a["tenant"]["id"]
    assert c["user"]["role"] == "member"


def register_with_invite(client: TestClient, username: str, invite: str):
    r = client.post("/api/auth/register", headers=H, json={
        "username": username, "password": "Passw0rd-123", "invite_code": invite,
    })
    assert r.status_code == 201, r.text
    return r.json()


def test_bad_invite_rejected(client: TestClient):
    r = client.post("/api/auth/register", headers=H, json={
        "username": f"u{uuid.uuid4().hex[:8]}", "password": "Passw0rd-123", "invite_code": "t_nope",
    })
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "invite_invalid"


def test_stage_shape_is_consistent_whether_or_not_artifacts_exist(client: TestClient, tmp_path: Path):
    """阶段条的数据形状在"跑完"与"在跑"两种状态下必须同形（都是 `{state, duration_s, ...}`）。

    这是实测踩到的缺陷：早期实现把**进度文件的扁平映射**（`{"P1": "done"}`）直接塞进摘要，
    界面按 `stages[k].state` 读会拿到 `undefined` → 跑完的阶段静默显示成"待执行"，
    耗时也一并丢失。有产物时必须以 `derive_stages` 为准。
    """
    login(client, *ADMIN)
    video = upload(client, make_video(tmp_path / "stage.mp4", 2.0))
    task = client.post("/api/tasks", headers=H,
                       json={"video_id": video["id"], "mode": "scan"}).json()["task"]

    # 在跑/排队：阶段来自进度文件，必须是"规范化后"的对象形状
    inflight = client.get("/api/tasks", headers=H).json()["tasks"][0]
    for name, st in (inflight["stages"] or {}).items():
        assert isinstance(st, dict), f"在跑任务的阶段 {name} 不是对象：{st!r}"
        assert st.get("state") in ("done", "running", "failed", "skipped", "pending")
        assert st["duration_s"] is None, "还没有产物时不得编造耗时"

    detail = wait_task(client, task["id"])
    stages = detail["summary"]["stages"]
    # 完成后必须是 derive_stages 的**完整 P0…P6 视图**（进度文件里只有 P0 与 L0，
    # 所以"键齐全"本身就是"没有被扁平映射覆盖"的证据）
    assert set(stages) == {"P0", "P1", "P2", "P3", "P4", "P5", "P6"}, \
        f"完成的扫描任务应给完整阶段视图：{sorted(stages)}"
    assert stages["P0"]["state"] == "done"
    assert stages["P1"]["state"] == "done", "L0 已实测 → P1 段应判为 done"
    assert all(isinstance(v, dict) and "state" in v for v in stages.values())
    # scan 不登记逐阶段耗时 → 耗时如实为 None，不编（analyze 才有 stage_durations_s）
    assert stages["P0"]["duration_s"] is None


# ---------------------------------------------------------------------------
# 多用户凭证：加密保存 / 不丢失 / 互不可见（用户明确要求的保障）
# ---------------------------------------------------------------------------
def test_user_model_config_survives_restart(client: TestClient, settings: PlatformSettings, tmp_path: Path):
    """配置跨重启保留且仍能解密——"加密保存"必须包含**可恢复**，否则只是加密了而已。"""
    login(client, *ADMIN)
    secret = "sk-persist-me-1234"
    assert client.put("/api/model/config", headers=H, json={
        "preset": "custom", "base_url": "https://persist.invalid/v1", "api_key": secret,
        "models": ["m1"], "fast_model": "m1", "strong_model": "m1",
    }).status_code == 200
    before = client.get("/api/model/config").json()
    assert before["source"] == "user" and before["user"]["api_key_hint"].endswith("1234")

    # 模拟进程重启：同一个数据目录重新建 app（新的 SecretBox/DB 连接，同一把密钥文件）
    app2 = create_app(settings)
    with TestClient(app2, raise_server_exceptions=False) as c2:
        login(c2, *ADMIN)
        after = c2.get("/api/model/config").json()
        assert after["source"] == "user", "重启后自有配置丢失了"
        assert after["effective"]["base_url"] == "https://persist.invalid/v1"
        assert after["user"]["api_key_hint"].endswith("1234")
        assert after["vault"]["readable"] is True, "重启后配置应仍可解密"

    # 库里不得出现明文，也不得出现可逆形式
    raw = (settings.var_dir / "platform.db").read_bytes()
    assert secret.encode() not in raw


def test_each_user_has_own_encrypted_config_and_they_do_not_interfere(client: TestClient,
                                                                     settings: PlatformSettings):
    """多用户的硬要求：每人一份、各自加密、互不可见、互不覆盖。"""
    a = register(client, "mua_alpha", "甲租户")
    b = register(client, "mub_beta", "乙租户")
    key_a, key_b = "sk-alpha-key-AAAA", "sk-beta-key-BBBB"

    # 注册会切走会话 → 存 A 的配置前先回到 A（否则存的是 B 的）
    login(client, "mua_alpha", "Passw0rd-123")
    assert client.put("/api/model/config", headers=H, json={
        "preset": "custom", "base_url": "https://alpha.invalid/v1", "api_key": key_a,
        "models": ["alpha-vision"], "fast_model": "alpha-vision", "strong_model": "alpha-vision",
    }).status_code == 200

    login(client, "mub_beta", "Passw0rd-123")
    cfg_b = client.get("/api/model/config").json()
    assert cfg_b["source"] != "user", "B 不该看到 A 的自有配置"
    assert key_a[:-4] not in json.dumps(cfg_b, ensure_ascii=False)
    assert client.put("/api/model/config", headers=H, json={
        "preset": "custom", "base_url": "https://beta.invalid/v1", "api_key": key_b,
        "models": ["beta-vision"], "fast_model": "beta-vision", "strong_model": "beta-vision",
    }).status_code == 200

    login(client, "mua_alpha", "Passw0rd-123")
    cfg_a = client.get("/api/model/config").json()
    body_a = json.dumps(cfg_a, ensure_ascii=False)
    assert cfg_a["source"] == "user" and "alpha.invalid" in body_a
    assert "beta.invalid" not in body_a, "A 看到了 B 的配置"
    assert key_a[:-4] not in body_a, "读接口回了密钥（应只回掩码）"
    assert key_b[:-4] not in body_a
    assert cfg_a["vault"]["history"] == [], "新用户不该有历史版本"

    # 两份配置在库里各自加密、互不影响
    from panoptes.platform.db import Database

    db = Database(settings.db_path)
    rows = db.query("SELECT scope, owner_id, api_key_enc FROM model_configs WHERE scope='user'")
    assert len(rows) == 2
    encs = {r["owner_id"]: r["api_key_enc"] for r in rows}
    assert len(set(encs.values())) == 2
    assert all(key_a not in v and key_b not in v for v in encs.values())
    assert a["user"]["id"] != b["user"]["id"]


def test_config_history_lets_you_undo_a_mistake(client: TestClient, settings: PlatformSettings):
    """误改可撤销：覆盖时旧版本被留档（密文原样），且可恢复。"""
    login(client, *ADMIN)
    v1 = "sk-first-version-1111"
    client.put("/api/model/config", headers=H, json={
        "preset": "custom", "base_url": "https://h.invalid/v1", "api_key": v1,
        "models": ["m"], "fast_model": "m", "strong_model": "m",
    })
    v2 = "sk-second-version-2222"
    client.put("/api/model/config", headers=H, json={
        "preset": "custom", "base_url": "https://h.invalid/v1", "api_key": v2,
        "models": ["m"], "fast_model": "m", "strong_model": "m",
    })

    cfg = client.get("/api/model/config").json()
    assert cfg["user"]["api_key_hint"].endswith("2222")
    hist = cfg["vault"]["history"]
    assert len(hist) == 1 and hist[0]["has_key"] is True
    assert hist[0]["api_key_hint"].endswith("1111"), "历史里应是被覆盖掉的那一版"
    assert "api_key_enc" not in json.dumps(hist), "历史接口不得回密文"

    # 恢复 → 当前变回第一版，第二版被留档（可再切回）
    r = client.post("/api/model/config/restore", headers=H, json={"history_id": hist[0]["id"]})
    assert r.status_code == 200, r.text
    assert r.json()["config"]["api_key_hint"].endswith("1111")
    cfg2 = client.get("/api/model/config").json()
    assert cfg2["user"]["api_key_hint"].endswith("1112".replace("1112", "1111"))
    hints = [h["api_key_hint"] for h in cfg2["vault"]["history"]]
    assert any(h.endswith("2222") for h in hints), "被替换下来的版本也要留档"

    # 别人的历史恢复不了（跨用户不可见）
    register(client, "muc_gamma", "丙租户")
    r2 = client.post("/api/model/config/restore", headers=H, json={"history_id": hist[0]["id"]})
    assert r2.status_code == 404


def test_config_becomes_unreadable_only_if_key_file_changes(client: TestClient,
                                                           settings: PlatformSettings):
    """密钥文件被换掉时：如实报"读不出来"，而不是静默退化成空密钥。"""
    login(client, *ADMIN)
    client.put("/api/model/config", headers=H, json={
        "preset": "custom", "base_url": "https://lost.invalid/v1", "api_key": "sk-lost-key-9999",
        "models": ["m"], "fast_model": "m", "strong_model": "m",
    })
    assert client.get("/api/model/config").json()["vault"]["readable"] is True
    fingerprint_ok = client.get("/api/model/config").json()["vault"]["key_fingerprint"]

    # 换掉**凭证加密密钥**（模拟密钥文件丢失/被替换）。
    # 注意：会话签名用的是另一个文件（jwt.key），所以这一步不会把当前登录踢掉——
    # 密钥分离的意义就在这里：轮换凭证密钥不需要所有人重新登录。
    settings.secret_key_path.write_text("bm90LXRoZS1zYW1lLWtleQ==", encoding="ascii")
    cfg = client.get("/api/model/config").json()
    assert cfg["vault"]["readable"] is False, "密钥文件变了却仍报可读"
    assert cfg["vault"]["key_fingerprint"] != fingerprint_ok, "指纹应随密钥文件变化"
    assert cfg["user"]["api_key_hint"].endswith("9999"), "掩码是展示用的，仍可显示"
    # 解析时明确失败，不得用空密钥去调模型
    assert cfg["source"] != "user" or cfg["effective"]["api_key_hint"] == ""


def test_vault_backup_includes_key_and_manifest(client: TestClient, settings: PlatformSettings):
    """备份必须**成对**（库+密钥），否则还原后用户密钥全部解不开。"""
    admin = login(client, *ADMIN)
    r = client.post("/api/admin/vault/backup", headers=H, json={"note": "单测"})
    assert r.status_code == 200, r.text
    info = r.json()["backup"]
    assert "secret.key" in info["files"] and "platform.db" in info["files"]
    assert info["key_included"] is True
    assert len(info["key_fingerprint"]) == 8

    dest = settings.var_dir / info["path"]
    assert (dest / "platform.db").stat().st_size > 0
    assert oct((dest / "secret.key").stat().st_mode)[-3:] == "600", "备份里的密钥也必须 0600"
    manifest = json.loads((dest / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["key_fingerprint"] == info["key_fingerprint"]

    vault = client.get("/api/admin/model", headers=H).json()["vault"]
    assert vault["backup_count"] >= 1
    assert vault["key_fingerprint"] == info["key_fingerprint"]
    assert vault["unreadable"] == []
    audited = [e for e in client.get("/api/admin/audit", headers=H).json()["entries"]
               if e["action"] == "vault_backup"]
    assert audited and audited[0]["actor"] == admin["user"]["username"], \
        "备份是敏感操作：审计里必须能还原「谁在什么时候备了什么」"


def test_user_vault_block_matches_frontend_contract(client: TestClient):
    """`vault` 块的字段是前端要照着讲清楚的东西——缺一个字段前端就得猜。"""
    login(client, *ADMIN)
    v = client.get("/api/model/config").json()["vault"]
    for field in ("encrypted", "scheme", "scope", "key_file", "key_fingerprint",
                  "saved_at", "saved_by", "readable", "restore_supported", "history"):
        assert field in v, f"vault 缺字段 {field}"
    assert v["encrypted"] is True and v["scope"] == "per-user"
    assert "Fernet" in v["scheme"]
    assert v["key_file"].startswith("var/")


def test_unreadable_config_says_so_and_falls_back_explicitly(client: TestClient,
                                                            settings: PlatformSettings):
    """读不出来的配置必须**明说并指出当前用的是谁**，不能让用户以为自己的配置还在生效。"""
    login(client, *ADMIN)
    client.put("/api/model/config", headers=H, json={
        "preset": "custom", "base_url": "https://mine.invalid/v1", "api_key": "sk-mine-7777",
        "models": ["m"], "fast_model": "m", "strong_model": "m",
    })
    settings.secret_key_path.write_text("cm90YXRlZC1rZXk=", encoding="ascii")   # 模拟密钥文件被换

    cfg = client.get("/api/model/config").json()
    assert cfg["vault"]["readable"] is False
    joined = " ".join(cfg["hints"])
    assert "无法解密" in joined, f"应给出明确原因：{cfg['hints']}"
    assert "系统默认" in joined or "其它来源" in joined or "重新填写" in joined, \
        "还应说明当前实际用的是什么"
    # 英文语境下同样要说明（且不得夹中文）
    en = client.get("/api/model/config?lang=en").json()
    assert "cannot be decrypted" in " ".join(en["hints"])
    assert not any("\u4e00" <= ch <= "\u9fff" for ch in " ".join(en["hints"]))


def test_each_task_runs_with_its_owners_model_config(client: TestClient, tmp_path: Path):
    """多用户的最后一环：**任务用的必须是提交者自己的配置**。

    用不可达的假端点 + 提交后立即取消，所以这条测试既不碰真实网关也不产生费用——
    它验的是"配置选对了人"，而不是"模型答得好不好"。
    """
    register(client, "own_a", "甲单位")
    login(client, "own_a", "Passw0rd-123")
    client.put("/api/model/config", headers=H, json={
        "preset": "custom", "base_url": "https://alpha.invalid/v1", "api_key": "sk-alpha-0001",
        "models": ["alpha-vision"], "fast_model": "alpha-vision", "strong_model": "alpha-vision",
    })
    vid_a = upload(client, make_video(tmp_path / "a.mp4", 1.0))
    task_a = client.post("/api/tasks", headers=H, json={
        "video_id": vid_a["id"], "mode": "analyze", "concern": "A 的任务"}).json()["task"]
    assert task_a["platform"]["model"]["fast"] == "alpha-vision"
    assert task_a["platform"]["model"]["source"] == "user"

    register(client, "own_b", "乙单位")
    login(client, "own_b", "Passw0rd-123")
    client.put("/api/model/config", headers=H, json={
        "preset": "custom", "base_url": "https://beta.invalid/v1", "api_key": "sk-beta-0002",
        "models": ["beta-vision"], "fast_model": "beta-vision", "strong_model": "beta-vision",
    })
    vid_b = upload(client, make_video(tmp_path / "b.mp4", 1.0))
    task_b = client.post("/api/tasks", headers=H, json={
        "video_id": vid_b["id"], "mode": "analyze", "concern": "B 的任务"}).json()["task"]
    assert task_b["platform"]["model"]["fast"] == "beta-vision"

    # 各自只看得见自己的任务与配置来源
    rows_b = {t["id"]: t for t in client.get("/api/tasks", headers=H).json()["tasks"]}
    assert task_a["id"] not in rows_b, "B 看到了 A 的任务"
    assert rows_b[task_b["id"]]["platform"]["model"]["fast"] == "beta-vision"

    login(client, "own_a", "Passw0rd-123")
    detail_a = client.get(f"/api/tasks/{task_a['id']}").json()
    assert detail_a["platform"]["model"]["fast"] == "alpha-vision"
    assert "beta" not in json.dumps(detail_a["platform"]["model"]), "A 的任务里出现了 B 的模型"

    # 收尾：取消两个任务，避免真的去调外部端点（零费用）
    for tid, user in ((task_a["id"], "own_a"), (task_b["id"], "own_b")):
        login(client, user, "Passw0rd-123")
        client.post(f"/api/tasks/{tid}/cancel", headers=H)


def test_vault_reports_reason_and_marks_the_restored_revision(client: TestClient,
                                                             settings: PlatformSettings):
    """`readable_reason` 与 `is_current`：界面不该靠猜（这两个字段就是为"说得准"加的）。

    - `readable_reason` 区分"密钥文件不在"与"密钥文件被换过"（下一步动作不同）；
    - `is_current`：恢复旧版本后，那一条**仍在历史里**且要标成当前——否则用户以为恢复没生效。
    """
    login(client, *ADMIN)
    client.put("/api/model/config", headers=H, json={
        "preset": "custom", "base_url": "https://r.invalid/v1", "api_key": "sk-rev-1111",
        "models": ["m"], "fast_model": "m", "strong_model": "m",
    })
    client.put("/api/model/config", headers=H, json={
        "preset": "custom", "base_url": "https://r.invalid/v1", "api_key": "sk-rev-2222",
        "models": ["m"], "fast_model": "m", "strong_model": "m",
    })
    hist = client.get("/api/model/config").json()["vault"]["history"]
    assert hist and all(h["is_current"] is False for h in hist)

    entry = hist[0]
    client.post("/api/model/config/restore", headers=H, json={"history_id": entry["id"]})
    after = client.get("/api/model/config").json()["vault"]
    restored = next(h for h in after["history"] if h["id"] == entry["id"])
    assert restored["is_current"] is True, "恢复后那一版必须标成当前"
    assert after["saved_by"] == "jamespang" and after["owner"] == "jamespang"
    assert after["readable_reason"] == ""

    # 密钥文件被换 → 原因字段可用，且与首次缺失区分开
    settings.secret_key_path.write_text("YW5vdGhlci1rZXk=", encoding="ascii")
    v = client.get("/api/model/config").json()["vault"]
    assert v["readable"] is False
    assert v["readable_reason"] in ("key_file_missing", "key_file_changed")
