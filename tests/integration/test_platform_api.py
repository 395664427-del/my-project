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
    s = PlatformSettings(var_dir=tmp_path / "var", repo_root=REPO, task_concurrency=1)
    # 这些用例默认不加载 openjiuwen（快、离线、零 token）；ReAct 路径有专门用例。
    s.agent_runtime = "off"
    return s


@pytest.fixture()
def client(settings: PlatformSettings, monkeypatch):
    # 默认不联网：自由对话一律按"没有可用模型"处理（确定性上传引导）。
    # 需要验证真实对话路径的用例自己再 monkeypatch `assistant.answer`。
    from panoptes.agent import assistant

    def _no_model(*args, **kwargs):
        return assistant.Reply(ok=False, reason="no_model")

    monkeypatch.setattr(assistant, "answer", _no_model)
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
         "testsrc=size=320x240:rate=25", "-t", str(seconds), "-pix_fmt", "yuv420p", str(path)],
        check=True,
    )
    return path


def upload(client: TestClient, path: Path, name: str = "clip.mp4") -> dict:
    with open(path, "rb") as f:
        r = client.post("/api/videos", headers=H, files={"file": (name, f, "video/mp4")})
    assert r.status_code == 201, r.text
    return r.json()["video"]


def verify_active_profile(settings: PlatformSettings, user_id: str, models: list[str]) -> str:
    """测试用：把该用户当前默认档案标记为已通过带图测试（不发起真实调用）。"""
    from panoptes.platform import modelconfig, repo
    from panoptes.platform.db import Database

    db = Database(settings.db_path)
    profile = repo.get_default_model_profile(db, "user", user_id)
    assert profile, "没有默认档案"
    repo.mark_model_profile_tested(
        db, profile["id"], vision_ok=True, tested_models=models,
        fingerprint=modelconfig.profile_fingerprint(profile),
    )
    return profile["id"]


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
    # FR-048：个人设置 > 租户默认 > 浏览器语言。登录用户的租户默认是 zh，
    # 所以英文浏览器头**不该**把界面抢成英文（实测踩过的坑）。
    assert client.get("/api/auth/session", headers={"Accept-Language": "en-US,en;q=0.9"}).json()["lang"] == "zh"
    # 用户显式改偏好后，用户设置生效
    client.patch("/api/auth/prefs", headers=H, json={"lang": "en"})
    assert client.get("/api/auth/session", headers={"Accept-Language": "zh-CN"}).json()["lang"] == "en"
    client.patch("/api/auth/prefs", headers=H, json={"lang": "zh"})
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


def test_task_report_language_follows_user_instruction(client: TestClient, tmp_path: Path):
    """用户指令语言决定产物语言，界面语言只作回退。"""
    login(client, *ADMIN)
    video = upload(client, make_video(tmp_path / "lang.mp4"))
    cases = [
        ("检查有没有车辆逆行", "en", "zh"),
        ("Look for a wrong-way vehicle", "zh", "en"),
    ]
    for concern, ui_lang, expected in cases:
        submitted = client.post("/api/tasks?lang=" + ui_lang, headers=H, json={
            "video_id": video["id"], "mode": "scan", "concern": concern,
        })
        assert submitted.status_code == 202, submitted.text
        detail = wait_task(client, submitted.json()["task"]["id"])
        assert detail["platform"]["status"] == "succeeded", detail["platform"]["error"]
        assert detail["pkg"]["lang"] == expected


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
    assert "huoshan" in ids and "huoshan-gateway" in ids and "kimi-code" in ids and "custom" in ids
    assert "allow_user_config" in data and "allow_system_models" in data
    huoshan = next(p for p in data["presets"] if p["id"] == "huoshan")
    models = [m["id"] for m in huoshan["models"]]
    # 系统默认要用的两个模型必须在预设里
    assert "deepseek-v4.1-flash" in models and "glm-5.3-flash" in models
    assert all(m["label_zh"] and m["label_en"] for m in huoshan["models"]), "预设模型名也必须双语"
    gateway = next(p for p in data["presets"] if p["id"] == "huoshan-gateway")
    assert gateway["base_url"] == "https://st8tp3ajl0df3n8b8l8qu.apigateway-cn-beijing.volceapi.com/v1"
    assert gateway["label_zh"] and gateway["label_en"]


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
    def zh(text):
        return any("\u4e00" <= ch <= "\u9fff" for ch in text)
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
    # 056：邀请凭证由管理员签发，带凭证注册加入既有租户
    c = register_with_invite(client, f"u{uuid.uuid4().hex[:8]}", a["tenant"]["id"])
    assert c["tenant"]["id"] == a["tenant"]["id"]
    assert c["user"]["role"] == "member"


def register_with_invite(client: TestClient, username: str, invite: str):
    # 056：邀请改为一次性凭证（裸 tenant id 不再合法）——由平台管理员签发后兑换
    login(client, *ADMIN)
    inv = client.post("/api/admin/invites", headers=H,
                      json={"tenant_id": invite, "role": "member"})
    assert inv.status_code == 201, inv.text
    r = client.post("/api/auth/register", headers=H, json={
        "username": username, "password": "Passw0rd-123", "invite_code": inv.json()["token"],
    })
    assert r.status_code == 201, r.text
    return r.json()


def test_bad_invite_rejected(client: TestClient):
    r = client.post("/api/auth/register", headers=H, json={
        "username": f"u{uuid.uuid4().hex[:8]}", "password": "Passw0rd-123", "invite_code": "t_nope",
    })
    assert r.status_code == 401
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
    rows = db.query("SELECT scope, owner_id, api_key_enc FROM model_profiles WHERE scope='user'")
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


def test_each_task_runs_with_its_owners_model_config(client: TestClient, tmp_path: Path,
                                                     settings: PlatformSettings):
    """多用户的最后一环：**任务用的必须是提交者自己的配置**。

    用不可达的假端点 + 提交后立即取消，所以这条测试既不碰真实网关也不产生费用——
    它验的是"配置选对了人"，而不是"模型答得好不好"。
    """
    register(client, "own_a", "甲单位")
    login(client, "own_a", "Passw0rd-123")
    uid_a = client.get("/api/auth/session").json()["user"]["id"]
    client.put("/api/model/config", headers=H, json={
        "preset": "custom", "base_url": "https://alpha.invalid/v1", "api_key": "sk-alpha-0001",
        "models": ["alpha-vision"], "fast_model": "alpha-vision", "strong_model": "alpha-vision",
    })
    verify_active_profile(settings, uid_a, ["alpha-vision"])
    vid_a = upload(client, make_video(tmp_path / "a.mp4", 1.0))
    task_a = client.post("/api/tasks", headers=H, json={
        "video_id": vid_a["id"], "mode": "analyze", "concern": "A 的任务"}).json()["task"]
    assert task_a["platform"]["model"]["fast"] == "alpha-vision"
    assert task_a["platform"]["model"]["source"] == "user"

    register(client, "own_b", "乙单位")
    login(client, "own_b", "Passw0rd-123")
    uid_b = client.get("/api/auth/session").json()["user"]["id"]
    client.put("/api/model/config", headers=H, json={
        "preset": "custom", "base_url": "https://beta.invalid/v1", "api_key": "sk-beta-0002",
        "models": ["beta-vision"], "fast_model": "beta-vision", "strong_model": "beta-vision",
    })
    verify_active_profile(settings, uid_b, ["beta-vision"])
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


# ---------------------------------------------------------------------------
# 005 对话式主控台：会话 / 产出卡 / 处置 / 报告追加 / 证据导出 / 场景包启停
# ---------------------------------------------------------------------------
def _seed_package(settings: PlatformSettings, db, tenant_id: str, user_id: str,
                  task_id: str = "task_seed_chat") -> dict:
    """写一个**受控的**观影包 + 任务行：让对话/报告/处置能在零 token 下被验证。

    这不是"伪造引擎输出"：测试要验的是平台如何**解读**产物（卡片、处置、导出），
    产物本身必须形状正确；生产路径仍由真实引擎写入。
    """
    from panoptes.platform.db import now_iso
    from panoptes.platform.security import gen_id

    vid = gen_id("v_")
    with db.tx() as cur:
        cur.execute(
            "INSERT INTO videos (id, tenant_id, user_id, name, rel_path, size_bytes, duration_s,"
            " fps, width, height, n_frames, notes_json, created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (vid, tenant_id, user_id, "seed.mp4", "", 1024, 10.0, 25.0, 640, 360, 250, "[]", now_iso()))
        cur.execute(
            "INSERT OR REPLACE INTO tasks (id, tenant_id, user_id, video_id, mode, concern, pack,"
            " strictness, lang, status, error, exit_code, run_dir, model_source, model_label,"
            " model_fast, model_strong, cancel_requested, calls, input_tokens, output_tokens,"
            " created_at, started_at, ended_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (task_id, tenant_id, user_id, vid, "analyze", "测试", "traffic", "normal", "zh",
             "succeeded", "", 0, "", "system", "系统默认", "m-fast", "m-strong", 0,
             3, 120, 30, now_iso(), now_iso(), now_iso()))
    run = settings.runs_dir / task_id
    run.mkdir(parents=True, exist_ok=True)
    pkg = {
        "package_version": "1.0",
        "generated_at": now_iso(),
        "scenario_pack": "traffic@1.0",
        "lang": "zh",
        "video": {"uri": "uploads/seed.mp4", "video_id": "seed", "duration_s": 10.0,
                  "fps": 25.0, "width": 640, "height": 360, "n_frames": 250},
        "layers": {"events": {"state": "measured", "note": "1 起"},
                   "control": {"state": "failed", "note": "阴性对照窗不足"}},
        "signals": [], "spikes": [], "kept_frames": [], "windows": [], "candidates": [],
        "measurements": [{
            "t_start": 2.0, "t_end": 4.0, "event_id": "evt_001",
            "method": "template_match", "verdict": "collision",
            "gap_px_end": 12.5, "confidence": 0.9, "available": True,
            "gap_series": {"name": "gap_px", "unit": "px", "t_start_s": 2.0,
                           "t_step_s": 0.1, "values": [40, 30, 20, 12.5]},
        }],
        "events": [{
            "event_id": "evt_001", "video_id": "seed", "type": "collision",
            "severity": "high", "label": "event", "t_start": 2.0, "t_end": 4.0,
            "t_contact_est": 3.0,
            "entities": [{"role": "目标1", "desc": "白色轿车", "bbox_track": []}],
            "evidence": {"frames": ["frames/f_0002_00s.jpg"],
                         "measurement": {"method": "template_match", "verdict": "collision"}},
            "confidence": 0.9, "rationale": "测试用的模型原话。",
            "human_review": True, "state": "suspected", "trigger": "gap_zero",
            "reached_level": "L4", "name_zh": "碰撞", "name_en": "Collision",
            "guidance_zh": "建议人工复核", "guidance_en": "Recommend human review",
            "limitations": ["测试局限"], "contradictions": [],
        }],
        "reportable_event_ids": ["evt_001"], "non_reportable_event_ids": [],
        "control": {"windows": []},
        "budget": {"calls": 3, "calls_budget": 30, "input_tokens": 120, "output_tokens": 30,
                   "degradations": [{"reason": "test"}], "skipped_stages": []},
        "stats": {"stage_durations_s": {"P0": 0.1, "P1": 0.2},
                  "models_used": ["m-fast"], "prompt_versions_used": ["v-sweep@1.0"],
                  "total_duration_s": 1.0},
        "notes": [],
    }
    (run / "player_package.json").write_text(json.dumps(pkg, ensure_ascii=False), encoding="utf-8")
    (run / "report.md").write_text("# 测试报告\n\n1 · 执行摘要\n", encoding="utf-8")
    (run / "frames").mkdir(exist_ok=True)
    (run / "frames" / "f_0002_00s.jpg").write_bytes(b"\xff\xd8\xff\xd9")
    return {"task_id": task_id, "video_id": vid}


def test_conversations_ask_and_ownership(client: TestClient):
    login(client, *ADMIN)
    r = client.post("/api/conversations", headers=H, json={})
    assert r.status_code == 201, r.text
    cid = r.json()["conversation"]["id"]

    r = client.post(f"/api/conversations/{cid}/messages", headers=H, json={"text": "你好"})
    assert r.status_code == 201, r.text
    msgs = r.json()["messages"]
    assert msgs[0]["role"] == "user" and msgs[0]["text"] == "你好"
    ask = next(m for m in msgs if m["role"] == "assistant")
    # 043: a greeting is answered directly; no fake analysis card is required.
    assert ask["text"]
    assert ask["payload"].get("cards", []) == []
    # 文本会话也要有可读标题（左栏不能显示一长串预览）
    convs = client.get("/api/conversations", headers=H).json()["conversations"]
    assert any(c["id"] == cid and c["title"] == "你好" for c in convs)

    # 同租户的另一个账号看不到这个会话（个人工作台，不是租户共享）
    register(client, "chat_other", "同租户")
    login(client, "chat_other", "Passw0rd-123")
    assert client.get(f"/api/conversations/{cid}", headers=H).status_code == 404
    assert all(c["id"] != cid for c in client.get("/api/conversations", headers=H).json()["conversations"])


@pytest.mark.skip(reason=(
    "043 removed the legacy assistant.answer fallback from the chat path; the "
    "unified Session/ReAct owns the turn.  Model-free behavior is covered by "
    "test_session_foundation and the cutover contract tests."
))
def test_chat_reply_uses_model_and_keeps_actions_deterministic(client: TestClient, monkeypatch):
    """自由提问走模型；分析指令在没有视频时仍给上传引导，不假装开始分析。"""
    from panoptes.agent import assistant

    login(client, *ADMIN)
    calls = []

    def fake_answer(db, settings, box, **kw):
        calls.append(kw)
        return assistant.Reply(
            ok=True, text="你好，我是Video Arts 助手，可以聊平台用法，也可以帮你分析视频。",
            model="fake-vision", source="user",
            input_tokens=21, output_tokens=18, latency_ms=240,
        )

    monkeypatch.setattr(assistant, "answer", fake_answer)
    cid = client.post("/api/conversations", headers=H, json={}).json()["conversation"]["id"]

    r = client.post(f"/api/conversations/{cid}/messages", headers=H,
                    json={"text": "你好，你能做什么？"})
    assert r.status_code == 201, r.text
    reply = next(m for m in r.json()["messages"] if m["role"] == "assistant")
    assert reply["text"].startswith("你好")
    assert reply["payload"]["chat"]["model"] == "fake-vision"
    assert reply["payload"]["cards"] == [], "纯闲聊不该弹上传卡"
    assert calls[0]["text"] == "你好，你能做什么？"

    # 第二轮要带上一轮上下文（否则模型每次都像失忆）
    r = client.post(f"/api/conversations/{cid}/messages", headers=H,
                    json={"text": "再详细一点"})
    assert r.status_code == 201, r.text
    history = calls[-1]["history"]
    assert any(h["role"] == "user" and "你能做什么" in h["content"] for h in history)
    assert any(h["role"] == "assistant" and "Video Arts 助手" in h["content"] for h in history)

    # 明确的视频分析指令：即使模型回答成功，也要附上传/资料库快捷入口
    r = client.post(f"/api/conversations/{cid}/messages", headers=H,
                    json={"text": "帮我分析一下这段监控视频"})
    assert r.status_code == 201, r.text
    reply = next(m for m in r.json()["messages"] if m["role"] == "assistant")
    ask = next((c for c in reply["payload"]["cards"] if c["type"] == "ask"), None)
    assert ask and any(o["id"] == "upload_video" for o in ask["options"])


def test_chat_react_loop_calls_platform_tool(settings: PlatformSettings, monkeypatch):
    """真 ReAct 循环：SDK 先发 tool_call，工具查真实任务，再把观测交回模型。

    用本地 mock `/chat/completions`（不是外部模型、零 token）；断言两轮模型调用、
    工具轨迹、以及工具真的读到了任务行——证明不是"一次 completion 冒充 agent"。
    """
    pytest.importorskip("openjiuwen")
    import json as _json
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    from panoptes.platform import modelconfig, repo

    bodies: list[dict] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # noqa: A003 - silence test server
            pass

        def do_POST(self):  # noqa: N802 - BaseHTTPRequestHandler API
            n = int(self.headers.get("content-length") or 0)
            body = _json.loads(self.rfile.read(n) or b"{}")
            bodies.append(body)
            has_tool = any(m.get("role") == "tool" for m in body.get("messages") or [])
            if not has_tool:
                msg = {"role": "assistant", "content": "", "tool_calls": [{
                    "id": "call_1", "type": "function",
                    "function": {"name": "get_task_status", "arguments": "{}"}}]}
                finish = "tool_calls"
            else:
                tool_msg = [m for m in body["messages"] if m.get("role") == "tool"][-1]["content"]
                data = _json.loads(tool_msg)
                msg = {"role": "assistant",
                       "content": f"任务 {data.get('task_id')} 当前是 {data.get('status')}。"}
                finish = "stop"
            out = {"id": "chatcmpl-test", "object": "chat.completion", "created": 0,
                   "model": "mock", "choices": [{"index": 0, "message": msg,
                                                 "finish_reason": finish}],
                   "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}}
            raw = _json.dumps(out).encode()
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        settings.agent_runtime = "openjiuwen"
        settings.embedded_worker = False  # 不让队列 worker 抢跑这个 queued 任务
        app = create_app(settings)
        with TestClient(app, raise_server_exceptions=False) as c:
            login(c, *ADMIN)
            db = app.state.db
            user = db.one("SELECT id, tenant_id FROM users WHERE username = ?", (ADMIN[0],))
            video = repo.create_video(
                db, tenant_id=user["tenant_id"], user_id=user["id"], name="probe.mp4",
                rel_path="videos/probe.mp4", size_bytes=100,
                probe={"duration_s": 1.0, "fps": 25, "width": 320, "height": 240, "n_frames": 25})
            task = repo.create_task(
                db, tenant_id=user["tenant_id"], user_id=user["id"], video_id=video["id"],
                mode="scan", concern="probe", pack="traffic", strictness="normal", lang="zh",
                model_source="user", model_label="mock", model_fast="mock", model_strong="mock")

            resolved = modelconfig.Resolved(
                source="user", base_url=f"http://127.0.0.1:{srv.server_address[1]}/v1",
                api_key="test-key", fast_model="mock", models=["mock"])
            monkeypatch.setattr(modelconfig, "resolve", lambda *a, **kw: resolved)

            cid = c.post("/api/conversations", headers=H, json={}).json()["conversation"]["id"]
            r = c.post(f"/api/conversations/{cid}/messages", headers=H,
                       json={"text": "这个任务跑到哪了？",
                             "context": {"task_id": task["id"]}})
            assert r.status_code == 201, r.text
            reply = next(m for m in r.json()["messages"] if m["role"] == "assistant")
            chat = reply["payload"].get("chat")
            import json as _json
            assert chat, _json.dumps(reply, ensure_ascii=False)
            assert chat["engine"] == "openjiuwen.ReActAgent"
            assert any(t["tool"] == "get_task_status" for t in chat["tool_trace"]), chat
            assert task["id"] in reply["text"]
            assert len(bodies) >= 2, "ReAct 必须至少经历 模型→工具→模型 两轮"
            assert any(
                any(t.get("function", {}).get("name") == "get_task_status"
                    for t in b.get("tools") or [])
                for b in bodies), "模型请求里必须有平台工具声明"
            assert any(m.get("role") == "tool" for b in bodies for m in b.get("messages") or []), \
                "第二轮必须带上工具观测"

            # 002 harness：运行记录必须落库，且工具步骤可在单条 run 里回溯。
            runs = repo.list_agent_runs(db, user["tenant_id"], user["id"], role="assistant")
            assert runs, "chat ReAct run must be recorded"
            detail = repo.get_agent_run(db, user["tenant_id"], user["id"], runs[0]["id"])
            assert detail["status"] == "succeeded"
            assert detail["engine_path"] == "openjiuwen.ReActAgent"
            assert any(step["kind"] == "tool" and step["name"] == "get_task_status"
                       for step in detail["steps"]), detail["steps"]
        app.state.runner.shutdown()
    finally:
        srv.shutdown()


def test_chat_vision_tool_reads_only_the_task_frame(settings: PlatformSettings, monkeypatch):
    """证据帧 OCR/VQA：走 openjiuwen Vision 插件，但只读本任务 frames/ 下的文件。"""
    pytest.importorskip("openjiuwen")
    import json as _json
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    from panoptes.platform import modelconfig, repo

    bodies: list[dict] = []
    vision_calls = 0

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # noqa: A003 - silence test server
            pass

        def do_POST(self):  # noqa: N802 - BaseHTTPRequestHandler API
            nonlocal vision_calls
            n = int(self.headers.get("content-length") or 0)
            body = _json.loads(self.rfile.read(n) or b"{}")
            bodies.append(body)
            msgs = body.get("messages") or []
            is_vision = any(
                isinstance(m.get("content"), list)
                and any(isinstance(c, dict) and c.get("type") == "image_url"
                        for c in m["content"])
                for m in msgs)
            if is_vision:
                vision_calls += 1
                msg = {"role": "assistant", "content": "画面中可见蓝色路牌，文字为「测试路段」。"}
                finish = "stop"
            elif not any(m.get("role") == "tool" for m in msgs):
                msg = {"role": "assistant", "content": "", "tool_calls": [{
                    "id": "call_vision_1", "type": "function",
                    "function": {"name": "inspect_evidence_frame",
                                 "arguments": _json.dumps(
                                     {"frame": "frame.jpg",
                                      "question": "路牌上写的什么？"},
                                     ensure_ascii=False)}}]}
                finish = "tool_calls"
            else:
                tool_msg = [m for m in msgs if m.get("role") == "tool"][-1]["content"]
                data = _json.loads(tool_msg)
                msg = {"role": "assistant",
                       "content": f"证据帧可见：{data.get('answer') or data.get('ocr_text') or '—'}"}
                finish = "stop"
            out = {"id": "chatcmpl-vision", "object": "chat.completion", "created": 0,
                   "model": "mock", "choices": [{"index": 0, "message": msg,
                                                 "finish_reason": finish}],
                   "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}}
            raw = _json.dumps(out).encode()
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        settings.agent_runtime = "openjiuwen"
        settings.embedded_worker = False
        app = create_app(settings)
        with TestClient(app, raise_server_exceptions=False) as c:
            login(c, *ADMIN)
            db = app.state.db
            user = db.one("SELECT id, tenant_id FROM users WHERE username = ?", (ADMIN[0],))
            video = repo.create_video(
                db, tenant_id=user["tenant_id"], user_id=user["id"], name="vision.mp4",
                rel_path="videos/vision.mp4", size_bytes=100,
                probe={"duration_s": 1.0, "fps": 25, "width": 320, "height": 240, "n_frames": 25})
            task = repo.create_task(
                db, tenant_id=user["tenant_id"], user_id=user["id"], video_id=video["id"],
                mode="scan", concern="probe", pack="traffic", strictness="normal", lang="zh",
                model_source="user", model_label="mock", model_fast="mock", model_strong="mock")

            # 视觉工具要求任务已有产物目录；帧只放在本任务 frames/ 下。
            run_root = settings.runs_dir / task["id"]
            (run_root / "frames").mkdir(parents=True, exist_ok=True)
            (run_root / "player_package.json").write_text(
                _json.dumps({"video": {"uri": "vision.mp4"}, "lang": "zh"}), encoding="utf-8")
            (run_root / "frames" / "frame.jpg").write_bytes(b"\xff\xd8\xff\xe0" + b"0" * 64)

            resolved = modelconfig.Resolved(
                source="user", base_url=f"http://127.0.0.1:{srv.server_address[1]}/v1",
                api_key="test-key", fast_model="mock", strong_model="mock",
                models=["mock"], vision=True)
            monkeypatch.setattr(modelconfig, "resolve", lambda *a, **kw: resolved)

            cid = c.post("/api/conversations", headers=H, json={}).json()["conversation"]["id"]
            r = c.post(f"/api/conversations/{cid}/messages", headers=H,
                       json={"text": "这帧里路牌写的什么？",
                             "context": {"task_id": task["id"]}})
            assert r.status_code == 201, r.text
            reply = next(m for m in r.json()["messages"] if m["role"] == "assistant")
            chat = reply["payload"].get("chat")
            import json as _json
            assert chat, _json.dumps(reply, ensure_ascii=False)
            assert chat["engine"] == "openjiuwen.ReActAgent"
            assert any(t["tool"] == "inspect_evidence_frame" for t in chat["tool_trace"]), chat
            assert "测试路段" in reply["text"]
            assert vision_calls >= 1, "VQA 必须真的把证据帧送给视觉模型"
            assert any(
                any(t.get("function", {}).get("name") == "inspect_evidence_frame"
                    for t in b.get("tools") or [])
                for b in bodies), "模型请求里必须有证据帧工具声明"
            assert any(
                isinstance(m.get("content"), list)
                for b in bodies for m in b.get("messages") or []), \
                "视觉请求必须带 image_url 内容块"
        app.state.runner.shutdown()
    finally:
        srv.shutdown()


def test_conversation_turn_expands_pipeline_cards(client: TestClient, settings: PlatformSettings,
                                                  tmp_path: Path):
    login(client, *ADMIN)
    video = upload(client, make_video(tmp_path / "chat.mp4", 1.0), "chat.mp4")
    cid = client.post("/api/conversations", headers=H, json={}).json()["conversation"]["id"]
    r = client.post(f"/api/conversations/{cid}/messages", headers=H, json={
        "text": "检查有没有异常", "video_id": video["id"], "mode": "scan", "pack": "traffic"})
    assert r.status_code == 201, r.text
    tid = r.json()["task_id"]
    assert tid and r.json()["conversation"]["task_status"] in ("queued", "running", "succeeded")

    wait_task(client, tid)
    d = client.get(f"/api/conversations/{cid}", headers=H).json()
    assert d["running"] is False
    kinds = [m["kind"] for m in d["messages"]]
    assert kinds[0] == "attachment" and "turn-ack" in kinds and "turn-result" in kinds
    ack = next(m for m in d["messages"] if m["kind"] == "turn-ack")
    pipeline = ack["payload"]["cards"][0]
    assert pipeline["type"] == "pipeline"
    assert [s["key"] for s in pipeline["stages"]] == ["P0", "L0"], "扫描只画 P0+L0，不画 7 个模型阶段"
    assert pipeline["stages"][0]["state"] == "done"
    assert pipeline["percent"] == 100
    assert pipeline["mode"] == "scan" and pipeline["stub_generated"] is False
    assert pipeline["plan"]["window_s"] == 5.0 and pipeline["plan"]["stride_s"] == 2.0
    # 扫描完成不能说成"分析完成"：它零 token、未调用模型，不判定事故
    result = next(m for m in d["messages"] if m["kind"] == "turn-result")
    scan_text = result["payload"]["i18n"]["zh"]
    assert "扫描完成" in scan_text and "未调用模型" in scan_text
    assert "分析完成" not in scan_text
    # 左栏标题：首条消息自动成为会话名
    assert d["conversation"]["title"] == "检查有没有异常"


def test_chat_statistics_creates_a_linked_agent_run(client: TestClient,
                                                   settings: PlatformSettings,
                                                   tmp_path: Path):
    """对话页发起的统计任务必须留下可反查的 Agent 运行记录。

    2026-10-26 用户实测：新跑的统计任务报告页仍显示"该任务没有 Agent 运行记录"——
    统计/监测入口直接建任务、从不写运行记录，报告页按 task_id 反查永远 404。
    """
    login(client, *ADMIN)
    video = upload(client, make_video(tmp_path / "stats_chat.mp4", 1.0), "stats_chat.mp4")
    cid = client.post("/api/conversations", headers=H, json={}).json()["conversation"]["id"]
    # 界面走的是 /api/agent/chat（chat.js 的 agentChat），不是旧版 conversations/messages
    r = client.post("/api/agent/chat", headers=H, json={
        "text": "统计车流人流", "video_ids": [video["id"]],
        "conversation_id": cid, "mode": "statistics"})
    assert r.status_code == 201, r.text
    body = r.json()
    tid = body["task_id"]
    cid = body["conversation"]["id"]
    assert tid and body.get("run_id", "").startswith("run_")

    record = client.get(f"/api/agent/tasks/{tid}/run", headers=H)
    assert record.status_code == 200, record.text
    run = record.json()["run"]
    assert run["task_id"] == tid and run["conversation_id"] == cid
    assert run["plan"]["execution"] == "deterministic_pipeline"
    assert run["plan"]["recipe_id"] == "flow_stats.ledger.v1"
    assert [st["step_id"] for st in run["steps"]] == ["submit", "await", "answer"]

    # 任务落终态后，记录必须跟着收尾（成功或失败都行；这里验的是"不再挂着 running"）
    wait_task(client, tid)
    fresh = client.get(f"/api/agent/tasks/{tid}/run", headers=H).json()["run"]
    assert fresh["plan"]["status"] in ("completed", "failed"), fresh["plan"]["status"]
    assert all(st["status"] != "pending" for st in fresh["steps"]), fresh["steps"]


def _insert_running_task(client: TestClient, *, video_id: str) -> str:
    """直接插一条运行中的任务（绕过队列，避免后台 runner 在测试里真的启动引擎）。"""
    from panoptes.platform.db import now_iso

    session = client.get("/api/auth/session", headers=H).json()
    task_id = "task_running_progress"
    ts = now_iso()
    with client.app.state.db.tx() as cur:
        cur.execute(
            "INSERT INTO tasks (id, tenant_id, user_id, video_id, mode, concern, pack, strictness,"
            " lang, status, model_source, model_label, model_fast, model_strong,"
            " model_profile_id, created_at, started_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,'system','test','m-fast','m-strong','',?,?)",
            (task_id, session["tenant"]["id"], session["user"]["id"], video_id,
             "analyze", "", "traffic", "normal", "zh", "running", ts, ts),
        )
    return task_id


def _insert_flow_task(client: TestClient, *, video_id: str, mode: str,
                      status: str = "succeeded") -> str:
    """插一条统计/监测任务（不走引擎：这里要验的是**渲染口径**，不是管线本身）。"""
    from panoptes.platform.db import now_iso

    session = client.get("/api/auth/session", headers=H).json()
    task_id = f"task_{mode}_flow"
    ts = now_iso()
    with client.app.state.db.tx() as cur:
        cur.execute(
            "INSERT INTO tasks (id, tenant_id, user_id, video_id, mode, concern, pack, strictness,"
            " lang, status, model_source, model_label, model_fast, model_strong,"
            " model_profile_id, created_at, started_at, ended_at, exit_code)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,'system','test','m-fast','m-strong','',?,?,?,0)",
            (task_id, session["tenant"]["id"], session["user"]["id"], video_id,
             mode, "", "traffic", "normal", "zh", status, ts, ts, ts),
        )
    return task_id


def _write_flow_artifacts(settings: PlatformSettings, task_id: str, *, provenance: str,
                          summary: dict) -> None:
    """写一份**旧版形态**的进度文件（每阶段只有 running、没有终态）+ 产物。"""
    settings.progress_dir.mkdir(parents=True, exist_ok=True)
    records = [
        {"stage": "scan", "state": "running", "ts": 1.0, "note": ""},
        {"stage": "ledger", "state": "running", "ts": 5.0, "note": ""},
        {"stage": "crops", "state": "running", "ts": 6.0, "note": ""},
        {"stage": "report", "state": "running", "ts": 8.0, "note": ""},
        {"stage": "end", "state": "done", "ts": 9.0, "note": "done"},
    ]
    (settings.progress_dir / f"{task_id}.jsonl").write_text(
        "\n".join(json.dumps(r) for r in records) + "\n", encoding="utf-8")
    run_root = settings.runs_dir / task_id
    run_root.mkdir(parents=True, exist_ok=True)
    (run_root / "player_package.json").write_text(json.dumps({
        "scenario_pack": "flow_stats", "lang": "zh", "events": [], "windows": [], "spikes": [],
        "video": {"uri": "clip.mp4", "duration_s": 60.0, "fps": 25.0, "width": 1280,
                  "height": 720, "n_frames": 1500},
        "budget": {"calls": 0, "calls_budget": 0, "input_tokens": 0, "token_budget": 0},
        "stub_generated": False, "provenance": provenance, "layers": {},
    }, ensure_ascii=False), encoding="utf-8")
    (run_root / "run_log.json").write_text(json.dumps({"summary": summary}), encoding="utf-8")


@pytest.mark.parametrize("mode,provenance,summary_key", [
    ("statistics", "statistics; deterministic ledger; no P0-P6 pipeline stages", "vehicle_count"),
    ("monitoring", "monitoring; deterministic zone events; no P0-P6 pipeline stages", "events"),
])
def test_flow_task_stages_use_ledger_pipeline(client: TestClient, settings: PlatformSettings,
                                              tmp_path: Path, mode: str, provenance: str,
                                              summary_key: str):
    """统计/监测任务的阶段必须来自台账管线，且跑完的旧任务不再"进行中"。

    2026-10-26 用户实测：371 辆车的统计任务已经"结束 完成"，界面阶段条却全停在 running，
    并把 P2–P6 画成"待执行的模型阶段"（它们在这条管线上根本不存在）。
    """
    login(client, *ADMIN)
    video = upload(client, make_video(tmp_path / f"{mode}.mp4", 1.0), f"{mode}.mp4")
    tid = _insert_flow_task(client, video_id=video["id"], mode=mode)
    _write_flow_artifacts(settings, tid, provenance=provenance,
                          summary={summary_key: 371, "stopped_count": 3, "min_stop_s": 3})

    detail = client.get(f"/api/tasks/{tid}", headers=H).json()
    stages = detail["summary"]["stages"]
    assert [k for k in stages] == ["scan", "ledger", "crops", "report", "hud"], \
        "台账管线阶段集合：不得退回 P0–P6"
    assert "P0" not in stages and "P6" not in stages
    for key in ("scan", "ledger", "crops", "report"):
        assert stages[key]["state"] == "done", key
        assert stages[key]["duration_s"] is not None, key
    # 本次没请求 HUD 渲染：已收尾的任务里只能是 skipped，不能是 running/pending
    assert stages["hud"]["state"] == "skipped"
    assert detail["platform"]["mode"] == mode

    from panoptes.platform import conversations, repo
    db = client.app.state.db
    row = repo.get_task(db, session_tenant(client), tid)
    card = conversations.pipeline_card(db, settings, row, "zh")
    assert [s["key"] for s in card["stages"]] == ["scan", "ledger", "crops", "report", "hud"]
    assert card["percent"] == 100, f"四个阶段 done + hud skipped → 全完成：{card['stages']}"
    assert card["mode"] == mode


def session_tenant(client: TestClient) -> str:
    return client.get("/api/auth/session", headers=H).json()["tenant"]["id"]


def test_progress_query_reports_running_state_and_never_returns_null_cards(
        client: TestClient, settings: PlatformSettings, tmp_path: Path):
    """用户问"跑的咋样了"：必须有真实阶段/耗时/用量，且 cards 里不能有 null。

    回归背景：`table_card()` 在没有事件时返回 None，旧代码把它直接拼进 cards；
    前端对 cards 调 `.type` 就抛 "Cannot read properties of null (reading 'type')"。
    """
    login(client, *ADMIN)
    video = upload(client, make_video(tmp_path / "progress.mp4", 1.0), "progress.mp4")
    cid = client.post("/api/conversations", headers=H, json={}).json()["conversation"]["id"]

    # 运行中、还没有 player_package.json：问进度必须回进度卡，不能回"请先上传视频"
    tid = _insert_running_task(client, video_id=video["id"])
    settings.progress_dir.mkdir(parents=True, exist_ok=True)
    (settings.progress_dir / f"{tid}.jsonl").write_text("\n".join([
        json.dumps({"stage": "P0", "state": "running", "ts": 99.5, "note": ""}),
        json.dumps({"stage": "P0", "state": "done", "ts": 99.8, "note": ""}),
        json.dumps({"stage": "P1", "state": "running", "ts": 100.0, "note": ""}),
        json.dumps({"stage": "P1", "state": "done", "ts": 102.0, "note": ""}),
        json.dumps({"stage": "P3P4", "state": "running", "ts": 102.1, "note": ""}),
    ]) + "\n", encoding="utf-8")
    settings.runs_dir.mkdir(parents=True, exist_ok=True)
    run_root = settings.runs_dir / tid
    run_root.mkdir(parents=True, exist_ok=True)
    (run_root / "llm_calls.jsonl").write_text("\n".join([
        json.dumps({"seq": 1, "stage": "P1", "cached": True, "input_tokens": 0, "output_tokens": 0, "ok": True}),
        json.dumps({"seq": 2, "stage": "P3", "cached": False, "input_tokens": 2186, "output_tokens": 190, "ok": True}),
    ]) + "\n", encoding="utf-8")

    r = client.post(f"/api/conversations/{cid}/messages", headers=H,
                    json={"text": "跑的咋样了", "context": {"task_id": tid}})
    assert r.status_code == 201, r.text
    reply = next(m for m in r.json()["messages"] if m["role"] == "assistant")
    cards = reply["payload"]["cards"]
    assert all(isinstance(c, dict) for c in cards), f"cards 里混进了 null：{cards}"
    pipeline = next(c for c in cards if c["type"] == "pipeline")
    assert pipeline["status"] == "running"
    assert pipeline["stage"] == "P3P4"
    assert pipeline["percent"] == 29, "P0/P1 完成、P3P4 运行中 → 2/7"
    assert pipeline["elapsed_s"] is not None
    assert pipeline["cost"]["calls"] == 1
    assert pipeline["cost"]["cached"] == 1
    assert pipeline["cost"]["input_tokens"] == 2186 and pipeline["cost"]["output_tokens"] == 190
    stages = {s["key"]: s for s in pipeline["stages"]}
    assert stages["P0"]["state"] == "done" and stages["P0"]["duration_s"] == 0.3
    assert stages["P3"]["state"] == "running" and stages["P3"]["duration_s"] is None
    text = reply["payload"]["i18n"]["zh"]
    assert "运行中" in text and "P3/P4" in text and "2/7" in text
    assert "请上传视频" not in text

    # 任务页消费的是同一个 platform.progress / summary.stages 口径
    detail = client.get(f"/api/tasks/{tid}", headers=H).json()
    assert detail["platform"]["status"] == "running"
    assert detail["platform"]["elapsed_s"] is not None
    assert detail["summary"]["stages"]["P3"]["state"] == "running"
    assert detail["summary"]["stages"]["P0"]["duration_s"] == 0.3

    # 7/7 完成但任务尚未落终态：必须是"收尾中"，不能是"正在执行 —"
    with (settings.progress_dir / f"{tid}.jsonl").open("a", encoding="utf-8") as f:
        for rec in (
            {"stage": "P2", "state": "done", "ts": 103.0, "note": ""},
            {"stage": "P3P4", "state": "done", "ts": 140.0, "note": ""},
            {"stage": "P5", "state": "done", "ts": 141.0, "note": ""},
            {"stage": "P6", "state": "done", "ts": 142.0, "note": ""},
        ):
            f.write(json.dumps(rec) + "\n")
    r = client.post(f"/api/conversations/{cid}/messages", headers=H,
                    json={"text": "跑的咋样了", "context": {"task_id": tid}})
    assert r.status_code == 201, r.text
    reply = next(m for m in r.json()["messages"] if m["role"] == "assistant")
    text = reply["payload"]["i18n"]["zh"]
    assert "收尾中" in text and "7/7" in text
    assert "正在执行 —" not in text


def test_context_summary_with_no_events_has_no_null_card(client: TestClient, settings: PlatformSettings,
                                                         tmp_path: Path):
    login(client, *ADMIN)
    video = upload(client, make_video(tmp_path / "summary.mp4", 1.0), "summary.mp4")
    cid = client.post("/api/conversations", headers=H, json={}).json()["conversation"]["id"]
    r = client.post(f"/api/conversations/{cid}/messages", headers=H, json={
        "text": "检查有没有异常", "video_id": video["id"], "mode": "scan", "pack": "traffic"})
    tid = r.json()["task_id"]
    wait_task(client, tid)

    r = client.post(f"/api/conversations/{cid}/messages", headers=H,
                    json={"text": "总结一下", "context": {"task_id": tid}})
    assert r.status_code == 201, r.text
    reply = next(m for m in r.json()["messages"] if m["role"] == "assistant")
    cards = reply["payload"]["cards"]
    assert cards and all(isinstance(c, dict) for c in cards)
    assert any(c["type"] == "pipeline" and c["status"] == "succeeded" for c in cards)
    # 扫描任务没有六章报告：不能发一个把用户带到空页面的报告入口
    assert not any(c["type"] == "report" for c in cards)


def test_context_summary_includes_direct_report_entry(client: TestClient, settings: PlatformSettings):
    """分析完成后，对话里必须能直接打开报告，而不是让用户再回历史记录里找。"""
    login(client, *ADMIN)
    session = client.get("/api/auth/session", headers=H).json()
    seeded = _seed_package(settings, client.app.state.db,
                           session["tenant"]["id"], session["user"]["id"],
                           task_id="task_seed_report_entry")
    tid = seeded["task_id"]
    cid = client.post("/api/conversations", headers=H, json={}).json()["conversation"]["id"]

    r = client.post(f"/api/conversations/{cid}/messages", headers=H,
                    json={"text": "总结一下", "context": {"task_id": tid}})
    assert r.status_code == 201, r.text
    reply = next(m for m in r.json()["messages"] if m["role"] == "assistant")
    cards = reply["payload"]["cards"]

    report = next((c for c in cards if c["type"] == "report"), None)
    assert report, f"缺少报告入口卡：{[c.get('type') for c in cards]}"
    assert report["task_id"] == tid
    assert report["href"] == f"report.html?id={tid}"
    assert report["report_langs"] == ["zh"]
    assert report["workbench_href"] == f"analysis.html?id={tid}"

    pipeline = next(c for c in cards if c["type"] == "pipeline")
    assert pipeline["report_ready"] is True
    assert pipeline["report_href"] == f"report.html?id={tid}"


def test_events_disposition_report_append_and_export(client: TestClient, settings: PlatformSettings):
    login(client, *ADMIN)
    session = client.get("/api/auth/session", headers=H).json()
    seeded = _seed_package(settings, client.app.state.db,
                           session["tenant"]["id"], session["user"]["id"])
    tid = seeded["task_id"]

    evs = client.get("/api/events", headers=H).json()["events"]
    ev = next(e for e in evs if e["task_id"] == tid and e["event_id"] == "evt_001")
    assert ev["name_zh"] == "碰撞" and ev["evidence_complete"] is True
    assert ev["href"].startswith("analysis.html")

    r = client.post(f"/api/tasks/{tid}/events/evt_001/disposition", headers=H,
                    json={"action": "review", "note": "值班复核"})
    assert r.status_code == 200, r.text
    assert r.json()["disposition"]["action"] == "review"
    # 非法动作与不存在的事件都必须明确失败
    assert client.post(f"/api/tasks/{tid}/events/evt_001/disposition", headers=H,
                       json={"action": "delete"}).status_code == 400
    assert client.post(f"/api/tasks/{tid}/events/evt_999/disposition", headers=H,
                       json={"action": "review"}).status_code == 404

    detail = client.get(f"/api/tasks/{tid}", headers=H).json()
    assert any(d["event_id"] == "evt_001" and d["action"] == "review" for d in detail["dispositions"])

    table = {"columns": [{"key": "name", "label_zh": "事件", "label_en": "Event"},
                         {"key": "confidence", "label_zh": "置信度", "label_en": "Conf"}],
             "rows": [{"name_zh": "碰撞", "name_en": "Collision", "confidence": 0.9}]}
    r = client.post(f"/api/tasks/{tid}/report/append", headers=H,
                    json={"kind": "table", "title": "候选事件对比", "payload": table})
    assert r.status_code == 201, r.text
    detail = client.get(f"/api/tasks/{tid}", headers=H).json()
    assert len(detail["report_additions"]) == 1

    r = client.get(f"/api/tasks/{tid}/export/evidence", headers=H)
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    import io
    import zipfile
    with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
        names = set(zf.namelist())
    assert {"player_package.json", "report.md"} <= names
    assert any(n.startswith("frames/") for n in names)


def test_pack_override_admin_only_and_audited(client: TestClient):
    login(client, *ADMIN)
    r = client.get("/api/packs", headers=H)
    assert r.status_code == 200 and r.json()["can_write"] is True
    pack = r.json()["packs"][0]
    keep = [pack["event_types"][0]["id"]]

    r = client.patch(f"/api/packs/{pack['id']}", headers=H, json={"enabled_types": keep})
    assert r.status_code == 200, r.text
    fresh = next(p for p in r.json()["packs"] if p["id"] == pack["id"])
    assert fresh["enabled_types"] == keep
    assert fresh["has_override"] is True
    assert r.json()["audit"] and "enabled_types" in r.json()["audit"][0]["detail"]
    # 空列表与未知类型必须拒绝（静默忽略 = 用户以为关掉了）
    assert client.patch(f"/api/packs/{pack['id']}", headers=H,
                        json={"enabled_types": []}).status_code == 400
    assert client.patch(f"/api/packs/{pack['id']}", headers=H,
                        json={"enabled_types": ["nope"]}).status_code == 400

    # 普通成员只读（注册会新建租户并把注册者设为 tenant_admin，所以成员要用管理员建）
    r = client.post("/api/admin/users", headers=H, json={
        "username": "pack_member", "password": "Passw0rd-123", "role": "member"})
    assert r.status_code == 201, r.text
    login(client, "pack_member", "Passw0rd-123")
    assert client.get("/api/packs", headers=H).json()["can_write"] is False
    assert client.patch(f"/api/packs/{pack['id']}", headers=H,
                        json={"enabled_types": keep}).status_code == 403


def test_rerun_creates_independent_task(client: TestClient, tmp_path: Path):
    login(client, *ADMIN)
    video = upload(client, make_video(tmp_path / "rerun.mp4", 1.0))
    task = client.post("/api/tasks", headers=H, json={
        "video_id": video["id"], "mode": "scan", "concern": "第一次"}).json()["task"]
    wait_task(client, task["id"])
    r = client.post(f"/api/tasks/{task['id']}/rerun", headers=H)
    assert r.status_code == 202, r.text
    new = r.json()["task"]
    assert new["id"] != task["id"]
    wait_task(client, new["id"])
    client.post(f"/api/tasks/{new['id']}/cancel", headers=H)


# ---------------------------------------------------------------------------
# 007 · 用户级隔离 / 游客令牌 / 多模型档案 / 台账 / 简化注册
# ---------------------------------------------------------------------------
def test_same_tenant_members_cannot_see_each_other(client: TestClient, tmp_path: Path):
    """同一租户内也按用户隔离：B 看不到 A 的视频、任务与媒体。"""
    a = register(client, "iso_member_a", "同租户")
    video = upload(client, make_video(tmp_path / "iso.mp4"))
    task = client.post("/api/tasks", headers=H,
                       json={"video_id": video["id"], "mode": "scan"}).json()["task"]
    wait_task(client, task["id"])

    login(client, *ADMIN)
    created = client.post("/api/admin/users", headers=H, json={
        "username": "iso_member_b", "password": "Passw0rd-123",
        "tenant_id": a["tenant"]["id"], "role": "member",
    })
    assert created.status_code == 201, created.text

    login(client, "iso_member_b", "Passw0rd-123")
    assert client.get("/api/videos", headers=H).json()["videos"] == []
    assert client.get("/api/tasks", headers=H).json()["tasks"] == []
    for path in (f"/api/tasks/{task['id']}", f"/api/media/{task['id']}",
                 f"/api/tasks/{task['id']}/calls"):
        assert client.get(path, headers=H).status_code == 404, path
    assert client.delete(f"/api/videos/{video['id']}", headers=H).status_code == 404

    login(client, "iso_member_a", "Passw0rd-123")
    assert [v["id"] for v in client.get("/api/videos", headers=H).json()["videos"]] == [video["id"]]
    assert [t["id"] for t in client.get("/api/tasks", headers=H).json()["tasks"]] == [task["id"]]


def test_guest_token_is_single_use_and_isolated(client: TestClient):
    login(client, *ADMIN)
    issued = client.post("/api/admin/guest-tokens", headers=H,
                         json={"label": "演示访客", "ttl_hours": 1})
    assert issued.status_code == 201, issued.text
    body = issued.json()
    token = body["token"]
    assert token.startswith("pg_") and body["guest"]["status"] == "active"
    # 完整令牌与链接只出现一次；列表只给元数据
    listed = client.get("/api/admin/guest-tokens", headers=H).json()["tokens"]
    assert token not in json.dumps(listed, ensure_ascii=False), "列表泄露了完整令牌"

    client.post("/api/auth/logout", headers=H)
    ok = client.post("/api/auth/guest", headers=H, json={"token": token})
    assert ok.status_code == 200, ok.text
    assert ok.json()["guest"] is True
    guest_name = ok.json()["user"]["username"]
    assert guest_name.startswith("guest_")
    assert client.get("/api/videos", headers=H).json()["videos"] == []

    client.post("/api/auth/logout", headers=H)
    again = client.post("/api/auth/guest", headers=H, json={"token": token})
    assert again.status_code == 401
    assert again.json()["error"]["code"] == "guest_token_invalid"

    login(client, *ADMIN)
    listed = client.get("/api/admin/guest-tokens", headers=H).json()["tokens"]
    assert next(g for g in listed if g["username"] == guest_name)["status"] == "used"

    # 吊销另一枚未使用令牌后立即失效
    second = client.post("/api/admin/guest-tokens", headers=H, json={"label": "作废", "ttl_hours": 1}).json()
    assert client.post(f"/api/admin/guest-tokens/{second['guest']['id']}/revoke",
                       headers=H).status_code == 200
    client.post("/api/auth/logout", headers=H)
    revoked = client.post("/api/auth/guest", headers=H, json={"token": second["token"]})
    assert revoked.status_code == 401


def test_model_profiles_multiple_providers_and_vision_gate(client: TestClient, monkeypatch,
                                                           tmp_path: Path):
    """一个用户多份档案；未验证不能提交 analyze；测试通过后才能激活。"""
    register(client, "profiles_user", "档案用户")
    base = {"preset": "custom", "models": ["vision-a"], "fast_model": "vision-a",
            "strong_model": "vision-a"}

    first = client.post("/api/model/profiles", headers=H, json={
        **base, "name": "厂家 A", "base_url": "https://a.invalid/v1", "api_key": "sk-a-1111",
    })
    assert first.status_code == 201, first.text
    p1 = first.json()["profile"]
    assert p1["vision_ok"] is False and p1["is_default"] is True

    # 未验证：analyze 在创建任务前被拒（0 次模型调用）
    vid = upload(client, make_video(tmp_path / "profiles.mp4", 1.0))
    denied = client.post("/api/tasks", headers=H, json={
        "video_id": vid["id"], "mode": "analyze", "model_profile_id": p1["id"],
    })
    assert denied.status_code == 422
    assert denied.json()["error"]["code"] == "model_not_verified"
    assert client.get("/api/tasks", headers=H).json()["tasks"] == []

    # 用桩替换真实带图调用
    from panoptes.platform import modelconfig

    monkeypatch.setattr(modelconfig, "probe_profile", lambda base_url, api_key, models, **kw: {
        "ok": True, "vision_ok": True, "tested_at": "2026-10-20T00:00:00+08:00",
        "models": [{"model": m, "ok": True, "probe": "vision", "latency_ms": 12,
                    "reply": "red"} for m in models],
        "error_code": "", "note": "stub",
    })
    tested = client.post(f"/api/model/profiles/{p1['id']}/test", headers=H)
    assert tested.status_code == 200, tested.text
    assert tested.json()["vision_ok"] is True

    second = client.post("/api/model/profiles", headers=H, json={
        **base, "name": "厂家 B", "base_url": "https://b.invalid/v1", "api_key": "sk-b-2222",
        "models": ["vision-b"], "fast_model": "vision-b", "strong_model": "vision-b",
    })
    assert second.status_code == 201
    p2 = second.json()["profile"]
    assert client.post(f"/api/model/profiles/{p2['id']}/activate", headers=H).status_code == 409

    client.post(f"/api/model/profiles/{p2['id']}/test", headers=H)
    assert client.post(f"/api/model/profiles/{p2['id']}/activate", headers=H).status_code == 200
    listing = client.get("/api/model/profiles", headers=H).json()
    assert listing["active_id"] == p2["id"]
    assert len(listing["profiles"]) == 2
    assert all("api_key" not in p for p in listing["profiles"]), "档案里出现了原始 api_key 字段"
    assert "sk-a-1111" not in json.dumps(listing, ensure_ascii=False)
    assert "sk-b-2222" not in json.dumps(listing, ensure_ascii=False)

    # 改配置后验证失效
    changed = client.put(f"/api/model/profiles/{p2['id']}", headers=H, json={
        "base_url": "https://b2.invalid/v1", "models": ["vision-b"],
        "fast_model": "vision-b", "strong_model": "vision-b",
    })
    assert changed.status_code == 200
    assert changed.json()["profile"]["vision_ok"] is False


def test_task_calls_ledger_survives_failure(client: TestClient, settings: PlatformSettings,
                                            tmp_path: Path):
    """模拟引擎失败前已发生的调用：runner 读台账入库，接口可见每一笔。"""
    login(client, *ADMIN)
    video = upload(client, make_video(tmp_path / "ledger.mp4", 1.0))
    task = client.post("/api/tasks", headers=H,
                       json={"video_id": video["id"], "mode": "scan"}).json()["task"]
    wait_task(client, task["id"])

    run_root = settings.runs_dir / task["id"]
    run_root.mkdir(parents=True, exist_ok=True)
    (run_root / "llm_calls.jsonl").write_text("\n".join([
        json.dumps({"seq": 1, "stage": "P1", "model": "vision-a", "window_start": 0.0,
                    "window_end": 5.0, "fps": 10, "frames": 8, "cached": False,
                    "input_tokens": 1200, "output_tokens": 40, "latency_s": 2.5,
                    "ok": True, "parse_failed": False, "prompt_version": "v-sweep@1"}),
        json.dumps({"seq": 2, "stage": "P2", "model": "vision-a", "window_start": 5.0,
                    "window_end": 6.0, "fps": 10, "frames": 8, "cached": False,
                    "input_tokens": 0, "output_tokens": 0, "latency_s": 0.1,
                    "ok": False, "error": "HTTP 500", "parse_failed": True,
                    "prompt_version": "v-focus@1"}),
    ]), encoding="utf-8")

    usage = client.app.state.runner._ingest_usage(task["id"])
    assert usage == {"calls": 2, "input_tokens": 1200, "output_tokens": 40}
    from panoptes.platform import repo
    repo.update_task(client.app.state.runner.db, task["id"], status="failed",
                     error="模拟 P5 崩溃")

    calls = client.get(f"/api/tasks/{task['id']}/calls", headers=H).json()
    assert calls["totals"] == {"calls": 2, "cached": 0, "failed": 1,
                               "input_tokens": 1200, "output_tokens": 40}
    assert len(calls["calls"]) == 2
    assert calls["calls"][1]["error"] == "HTTP 500"
    assert calls["complete"] is False
    summary = client.get(f"/api/tasks/{task['id']}", headers=H).json()["platform"]
    assert summary["status"] == "failed"


def test_registration_needs_only_username_and_password(client: TestClient):
    r = client.post("/api/auth/register", headers=H,
                    json={"username": "minimal_user", "password": "Passw0rd-123"})
    assert r.status_code == 201, r.text
    assert r.json()["user"]["username"] == "minimal_user"
    assert "email" not in json.dumps(r.json(), ensure_ascii=False).lower()


# ---------------------------------------------------------------------------
# 默认分析模式：有已验证模型就默认全流程，没有才回落扫描
# ---------------------------------------------------------------------------
def test_default_mode_is_analyze_when_model_verified(
        client: TestClient, settings: PlatformSettings, tmp_path: Path):
    login(client, *ADMIN)
    uid = client.get("/api/auth/session", headers=H).json()["user"]["id"]
    client.put("/api/model/config", headers=H, json={
        "preset": "custom", "base_url": "https://default.invalid/v1", "api_key": "sk-default-1",
        "models": ["default-vision"], "fast_model": "default-vision", "strong_model": "default-vision",
    })
    verify_active_profile(settings, uid, ["default-vision"])
    video = upload(client, make_video(tmp_path / "default.mp4", 1.0))

    # 不带 mode：必须落成 analyze（而不是静默降级成 scan）
    r = client.post("/api/tasks", headers=H,
                    json={"video_id": video["id"], "concern": "默认模式"})
    assert r.status_code == 202, r.text
    task = r.json()["task"]
    assert task["platform"]["mode"] == "analyze"
    assert task["platform"]["model"]["fast"] == "default-vision"
    client.post(f"/api/tasks/{task['id']}/cancel", headers=H)

    # 对话附件也必须遵守同一默认规则（不能继续写死 scan）
    cid = client.post("/api/conversations", headers=H, json={}).json()["conversation"]["id"]
    chat = client.post(f"/api/conversations/{cid}/messages", headers=H,
                       json={"text": "默认模式", "video_id": video["id"]})
    assert chat.status_code == 201, chat.text
    chat_tid = chat.json()["task_id"]
    assert chat_tid
    assert client.get(f"/api/tasks/{chat_tid}", headers=H).json()["platform"]["mode"] == "analyze"
    client.post(f"/api/tasks/{chat_tid}/cancel", headers=H)


def test_default_mode_falls_back_to_scan_without_model(
        client: TestClient, settings: PlatformSettings, tmp_path: Path):
    settings.allow_local_gateway = False
    register(client, "default_scan", "无模型单位")
    video = upload(client, make_video(tmp_path / "default_scan.mp4", 1.0))

    # 没有可用模型：默认不能变成必然 422，应如实回落 scan（零 token）
    r = client.post("/api/tasks", headers=H, json={"video_id": video["id"]})
    assert r.status_code == 202, r.text
    task = r.json()["task"]
    assert task["platform"]["mode"] == "scan"
    client.post(f"/api/tasks/{task['id']}/cancel", headers=H)


# ---------------------------------------------------------------------------
# 历史删除（2026-10-20）：记录消失、产物失效、审计保留
# ---------------------------------------------------------------------------
def test_delete_task_removes_history_artifacts_and_direct_links(
        client: TestClient, settings: PlatformSettings, tmp_path: Path):
    from panoptes.platform import repo

    login(client, *ADMIN)
    video = upload(client, make_video(tmp_path / "del.mp4", 1.0), "del.mp4")
    task = client.post("/api/tasks", headers=H, json={
        "video_id": video["id"], "mode": "scan"}).json()["task"]
    tid = task["id"]
    wait_task(client, tid)
    db = client.app.state.db
    session = client.get("/api/auth/session", headers=H).json()

    run_root = settings.runs_dir / tid
    progress = settings.progress_dir / f"{tid}.jsonl"
    assert run_root.is_dir() and progress.is_file()
    # 造出任务级内容：台账 / 处置 / 报告追加 / 对话轮次
    repo.replace_llm_calls(db, task_id=tid, tenant_id=session["tenant"]["id"],
                           user_id=session["user"]["id"], entries=[{
                               "seq": 1, "stage": "P1", "model": "m", "cached": False,
                               "input_tokens": 100, "output_tokens": 10, "ok": True,
                           }])
    repo.upsert_disposition(db, tenant_id=session["tenant"]["id"], task_id=tid,
                            event_id="evt_1", action="review", note="", actor="admin",
                            user_id=session["user"]["id"])
    repo.add_report_append(db, tenant_id=session["tenant"]["id"], task_id=tid, kind="table",
                           title="对比", payload={"rows": [{"a": 1}]}, created_by="admin")
    cid = client.post("/api/conversations", headers=H, json={}).json()["conversation"]["id"]
    repo.add_message(db, conversation_id=cid, tenant_id=session["tenant"]["id"],
                     user_id=session["user"]["id"], role="assistant", kind="turn",
                     task_id=tid, payload={"video_name": video["name"], "mode": "scan"})

    r = client.delete(f"/api/tasks/{tid}", headers=H)
    assert r.status_code == 200, r.text
    assert r.json()["artifacts_removed"] is True

    # 历史、详情、产物、媒体、台账、导出、重跑一律不可见/不可用
    assert all(t["id"] != tid for t in client.get("/api/tasks", headers=H).json()["tasks"])
    for path in (f"/api/tasks/{tid}", f"/api/media/{tid}",
                 f"/api/tasks/{tid}/artifact/player_package.json",
                 f"/api/tasks/{tid}/calls", f"/api/tasks/{tid}/export/evidence"):
        assert client.get(path, headers=H).status_code == 404, path
    assert client.post(f"/api/tasks/{tid}/rerun", headers=H).status_code == 404

    # 磁盘与库里的任务级内容都被清掉；任务行只留墓碑，审计仍在
    assert not run_root.exists() and not progress.exists()
    for table in ("llm_calls", "event_dispositions", "report_appends"):
        row = db.one(f"SELECT COUNT(*) AS n FROM {table} WHERE task_id = ?", (tid,))
        assert row["n"] == 0, table
    tomb = repo.get_task(db, session["tenant"]["id"], tid, session["user"]["id"],
                         include_deleted=True)
    assert tomb and tomb["deleted_at"]
    assert repo.get_task(db, session["tenant"]["id"], tid, session["user"]["id"]) is None
    assert db.one("SELECT 1 FROM audit WHERE action = 'task_delete' AND target = ?", (tid,))

    # 对话里不能继续展开已删任务；原始视频仍留在资料库
    conv = client.get(f"/api/conversations/{cid}", headers=H).json()
    assert any("不存在" in (m.get("text") or "") for m in conv["messages"])
    assert any(v["id"] == video["id"] for v in client.get("/api/videos", headers=H).json()["videos"])


def test_delete_active_task_requires_cancel_first(client: TestClient, tmp_path: Path):
    login(client, *ADMIN)
    video = upload(client, make_video(tmp_path / "active.mp4", 1.0), "active.mp4")
    tid = _insert_running_task(client, video_id=video["id"])
    r = client.delete(f"/api/tasks/{tid}", headers=H)
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "task_active"
    assert client.get(f"/api/tasks/{tid}", headers=H).status_code == 200


def test_delete_conversation_removes_messages_and_is_scoped(client: TestClient):
    login(client, *ADMIN)
    cid = client.post("/api/conversations", headers=H, json={}).json()["conversation"]["id"]
    assert client.post(f"/api/conversations/{cid}/messages", headers=H,
                       json={"text": "你好"}).status_code == 201

    # 同租户的另一个账号不能删（与"不存在"不可区分）
    register(client, "conv_other", "同租户")
    login(client, "conv_other", "Passw0rd-123")
    assert client.delete(f"/api/conversations/{cid}", headers=H).status_code == 404

    login(client, *ADMIN)
    r = client.delete(f"/api/conversations/{cid}", headers=H)
    assert r.status_code == 200, r.text
    assert client.get(f"/api/conversations/{cid}", headers=H).status_code == 404
    assert all(c["id"] != cid for c in client.get("/api/conversations", headers=H).json()["conversations"])
    row = client.app.state.db.one("SELECT COUNT(*) AS n FROM messages WHERE conversation_id = ?", (cid,))
    assert row["n"] == 0
    assert client.app.state.db.one(
        "SELECT 1 FROM audit WHERE action = 'conversation_delete' AND target = ?", (cid,))


def test_login_attempts_are_rate_limited_per_ip(client: TestClient, settings: PlatformSettings):
    settings.login_rate_per_min = 2
    settings.login_rate_burst = 2
    for _ in range(2):
        r = client.post("/api/auth/login", headers=H,
                        json={"username": "nobody", "password": "wrong-password"})
        assert r.status_code == 401
    r = client.post("/api/auth/login", headers=H,
                    json={"username": "nobody", "password": "wrong-password"})
    assert r.status_code == 429, r.text
    assert r.headers.get("Retry-After")


def test_account_locks_after_repeated_failures(client: TestClient, settings: PlatformSettings):
    settings.login_rate_per_min = 1000
    settings.login_rate_burst = 1000
    settings.login_max_failures = 2
    for _ in range(2):
        r = client.post("/api/auth/login", headers=H,
                        json={"username": ADMIN[0], "password": "wrong-password"})
        assert r.status_code == 401
    # 即使这次口令正确，窗口内失败次数已达上限，也必须先拒绝（防在线爆破）。
    r = client.post("/api/auth/login", headers=H,
                    json={"username": ADMIN[0], "password": ADMIN[1]})
    assert r.status_code == 429, r.text


def test_https_session_cookie_is_secure(client: TestClient, settings: PlatformSettings):
    settings.trust_proxy_headers = True
    r = client.post("/api/auth/login", headers={**H, "X-Forwarded-Proto": "https"},
                    json={"username": ADMIN[0], "password": ADMIN[1]})
    assert r.status_code == 200, r.text
    cookie = r.headers.get("set-cookie", "")
    assert "Secure" in cookie
    assert "HttpOnly" in cookie


def test_internal_sources_are_not_served_as_static(client: TestClient):
    assert client.get("/web/server.py").status_code == 404
    assert client.get("/web/README.md").status_code == 404
    assert client.get("/web/tools/smoke.py").status_code == 404
    assert client.get("/web/package.json").status_code == 404
    assert client.get("/docs/README.md").status_code == 404
    page = client.get("/web/index.html")
    assert page.status_code == 200
    csp = page.headers["Content-Security-Policy"]
    assert "script-src 'self' 'nonce-" in csp
    nonce = csp.split("'nonce-", 1)[1].split("'", 1)[0]
    assert f'nonce="{nonce}"' in page.text
    assert page.headers["X-Content-Type-Options"] == "nosniff"
