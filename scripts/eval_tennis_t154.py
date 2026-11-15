"""T154 通用场景验收（网球）：真实网关跑一遍并保存证据。

用法（会花 token）：
    PANOPTES_MODEL_URL_ALLOWED_HOSTS=<gateway-host> \
      .venv/bin/python scripts/eval_tennis_t154.py [--video ~/Downloads/tennis.mp4]

只读约定：不打印任何凭证；响应里的大块 base64 已剔除。
"""

from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
os.environ.setdefault(
    "PANOPTES_MODEL_URL_ALLOWED_HOSTS",
    "st8tp3ajl0df3n8b8l8qu.apigateway-cn-beijing.volceapi.com",
)

from fastapi.testclient import TestClient  # noqa: E402

from panoptes.platform.app import create_app  # noqa: E402
from panoptes.platform.config import get_settings  # noqa: E402

H = {"X-Panoptes-Client": "web", "Accept-Language": "zh"}


def _trim(value, depth: int = 0):
    if depth > 8:
        return "…"
    if isinstance(value, dict):
        return {str(k): _trim(v, depth + 1) for k, v in value.items()
                if str(k) not in ("frames_b64", "image_base64", "api_key", "raw")}
    if isinstance(value, list):
        return [_trim(item, depth + 1) for item in value[:60]]
    if isinstance(value, str) and len(value) > 4000:
        return value[:4000] + "…"
    return value


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--video", default=str(Path.home() / "Downloads" / "tennis.mp4"))
    parser.add_argument("--out", default=str(REPO / "docs/upgrade-v2/evidence/general-tennis-2026-11-11"))
    args = parser.parse_args()
    video = Path(args.video)
    if not video.is_file():
        print(f"missing video: {video}")
        return 2
    settings = get_settings()
    app = create_app(settings)
    client = TestClient(app)
    login = client.post("/api/auth/login", headers=H, json={
        "username": settings.bootstrap_admin,
        "password": settings.bootstrap_password,
    })
    if login.status_code != 200:
        print("login_failed", login.status_code, login.text[:200])
        return 2
    with open(video, "rb") as handle:
        upload = client.post("/api/videos", headers=H,
                             files={"file": (video.name, handle, "video/mp4")})
    if upload.status_code != 201:
        print("upload_failed", upload.status_code, upload.text[:300])
        return 2
    row = upload.json()["video"]
    question = "这段视频是什么球类运动？画面里的两个人各自击打了几次？请给观察记录，看不清就说看不清。"
    started = time.time()
    chat = client.post("/api/agent/chat", headers=H, json={
        "text": question, "video_ids": [row["id"]], "mode": "auto"})
    elapsed = round(time.time() - started, 1)
    if chat.status_code != 201:
        print("chat_failed", chat.status_code, chat.text[:500])
        return 2
    data = _trim(chat.json())
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "run.json").write_text(json.dumps({
        "video": {k: row.get(k) for k in ("id", "name", "duration_s", "width", "height")},
        "question": question, "elapsed_s": elapsed, "response": data,
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    result = data.get("result") or {}
    answer = result.get("answer") or data.get("answer") or {}
    routing = result.get("routing") or data.get("routing") or {}
    lines = [
        "# T154 网球真实网关验收（自动生成）", "",
        f"- 视频：{row.get('name')}（{row.get('duration_s')}s，{row.get('width')}x{row.get('height')}）",
        f"- 问题：{question}", f"- 墙钟：{elapsed}s",
        f"- routing：`{routing.get('schema_version')}` engine={routing.get('engine')} "
        f"legacy={routing.get('legacy_label')} tools={routing.get('tools')}",
        f"- 确认：{routing.get('confirmation')}", "",
        "## 回答（zh）", "", str((answer.get("text") or {}).get("zh") or ""),
        "", "## 局限", "", "\n".join(f"- {item}" for item in answer.get("limitations") or []),
        "", "## 覆盖/工具", "",
        f"- watched_frames：{(answer.get('evidence_coverage') or {}).get('watched_frames')}",
        f"- tool_trace：{[(t.get('tool'), t.get('summary')) for t in (data.get('chat') or {}).get('tool_trace') or []]}",
    ]
    (out_dir / "report.md").write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps({
        "ok": True, "elapsed_s": elapsed,
        "answer_zh": str((answer.get("text") or {}).get("zh") or "")[:1200],
        "tools": routing.get("tools"), "engine": routing.get("engine"),
        "tool_trace": [(t.get("tool"), t.get("summary"))
                       for t in (result.get("chat") or data.get("chat") or {}).get("tool_trace") or []],
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
