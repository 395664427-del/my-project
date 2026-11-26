"""共享测试夹具（003 收口）。

为什么单独一份而不是继续把 `test_platform_api.py` 的本地夹具复制到每个新测试：
新增的契约/存储/租户/媒体用例都需要同一套"真平台 + 真子进程"的起点；
复制会让"一处改了、另一处忘了"变成静默的行为漂移。

现有 `tests/integration/test_platform_api.py` 的本地夹具保持原样（它自带历史上下文），
新测试优先从这里取。
"""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

REPO = Path(__file__).resolve().parents[1]
if str(REPO / "src") not in sys.path:
    sys.path.insert(0, str(REPO / "src"))

from panoptes.platform.app import create_app  # noqa: E402
from panoptes.platform.config import PlatformSettings  # noqa: E402

H = {"X-Panoptes-Client": "web"}
ADMIN = ("jamespang", "Nimei1234")


def platform_settings(tmp_path: Path, **overrides) -> PlatformSettings:
    values = {
        "var_dir": tmp_path / "var",
        "repo_root": REPO,
        "task_concurrency": 1,
        # 旧 A0–A3 契约测试保持确定性；028 的开放探索有独立 E2E 验证。
        "agent_open_exploration": False,
        # T-20261110-02：有视频默认 Agent Loop 是新主路径；这里显式关掉，
        # 让既有的「档位/确定性抽帧」契约测试仍测旧路径。新主路径在
        # tests/unit/test_agent_loop_runtime.py 与真实轨迹里单独验证。
        "agent_loop_enabled": False,
    }
    values.update(overrides)
    return PlatformSettings(**values)


@pytest.fixture()
def settings(tmp_path: Path) -> PlatformSettings:
    return platform_settings(tmp_path)


@pytest.fixture()
def client(settings: PlatformSettings):
    app = create_app(settings)
    with TestClient(app, raise_server_exceptions=False) as c:
        c.app = app
        yield c
    app.state.runner.shutdown()


def login_admin(client: TestClient) -> dict:
    r = client.post("/api/auth/login", json={"username": ADMIN[0], "password": ADMIN[1]}, headers=H)
    assert r.status_code == 200, r.text
    return r.json()


def register_user(client: TestClient, username: str, *, org: str = "", password: str = "Passw0rd-123") -> dict:
    r = client.post("/api/auth/register", headers=H, json={
        "username": username, "password": password, "org": org or f"{username} 的组织",
    })
    assert r.status_code == 201, r.text
    return r.json()


def make_video(path: Path, seconds: float = 2.0) -> Path:
    """生成一段可解码的小视频（真实 ffmpeg）。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i",
         "testsrc=size=320x240:rate=25", "-t", str(seconds), "-pix_fmt", "yuv420p", str(path)],
        check=True,
    )
    return path


def upload_seed_video(client: TestClient, path: Path, name: str = "clip.mp4") -> dict:
    with open(path, "rb") as f:
        r = client.post("/api/videos", headers=H, files={"file": (name, f, "video/mp4")})
    assert r.status_code == 201, r.text
    return r.json()["video"]


def submit_task(client: TestClient, video_id: str, *, mode: str = "scan",
                headers: dict | None = None, **extra) -> dict:
    body = {"video_id": video_id, "mode": mode, **extra}
    r = client.post("/api/tasks", headers=headers or H, json=body)
    assert r.status_code in (200, 202), r.text
    return r.json()["task"]


def wait_task(client: TestClient, task_id: str, timeout: float = 180.0, lang: str = "",
              headers: dict | None = None) -> dict:
    q = f"?lang={lang}" if lang else ""
    deadline = time.time() + timeout
    while time.time() < deadline:
        r = client.get(f"/api/tasks/{task_id}{q}", headers=headers or H)
        assert r.status_code == 200, r.text
        detail = r.json()
        if detail["platform"]["status"] in ("succeeded", "failed", "canceled"):
            return detail
        time.sleep(0.5)
    raise AssertionError(f"任务 {task_id} 在 {timeout}s 内未到终态")
