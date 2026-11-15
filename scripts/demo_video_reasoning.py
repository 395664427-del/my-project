"""演示：管理员账号上传多段视频并提问（结果落库，系统里可看日志）。

只做演示与证据采集：不写生产逻辑；问题覆盖场景/计数/动作/属性/否定/文字。
"""

from __future__ import annotations

import json
import time
from pathlib import Path

import requests

from panoptes.platform.config import get_settings

BASE = "http://127.0.0.1:18898"
H = {"X-Panoptes-Client": "web", "Accept-Language": "zh"}
CORPUS = Path("var/demo_corpus")
OUT = Path("docs/upgrade-v2/evidence/demo-2026-11-15")

CASES = [
    ("classroom.mp4", "教室里有哪些人？他们在做什么？画面里有没有人摔倒？"),
    ("factory_assembly.mp4", "画面里在做什么？有没有重复动作？大约重复了几次？"),
    ("hospital_interior.mp4", "这个房间里有人吗？他/她在做什么？"),
    ("fashion_runway.mp4", "这是什么场景？T 台上有几个人在走？"),
    ("tokyo_street.mp4", "街上有哪些人和车？有没有异常情况？"),
    ("red_sweater.mp4", "画面里有没有穿红衣服的人？大概在第几秒？"),
    ("cinema_screening.mp4", "屏幕上在播放什么？观众席有人吗？"),
    ("computer_lab.mp4", "这个房间是什么地方？有几个人？"),
]


def login() -> requests.Session:
    settings = get_settings()
    session = requests.Session()
    response = session.post(f"{BASE}/api/auth/login", headers=H, json={
        "username": settings.bootstrap_admin,
        "password": settings.bootstrap_password,
    }, timeout=30)
    if response.status_code != 200:
        raise SystemExit(f"login failed: {response.status_code} {response.text[:200]}")
    return session


def ensure_video(session: requests.Session, name: str) -> dict:
    listing = session.get(f"{BASE}/api/videos", headers=H, timeout=30).json()
    for row in listing.get("videos") or []:
        if row.get("name") == name:
            return row
    path = CORPUS / name
    if not path.is_file():
        raise SystemExit(f"missing corpus clip: {path}")
    with open(path, "rb") as handle:
        response = session.post(f"{BASE}/api/videos", headers=H,
                                files={"file": (name, handle, "video/mp4")}, timeout=300)
    if response.status_code != 201:
        raise SystemExit(f"upload failed {name}: {response.status_code} {response.text[:200]}")
    return response.json()["video"]


def main() -> int:
    session = login()
    OUT.mkdir(parents=True, exist_ok=True)
    rows = []
    for index, (name, question) in enumerate(CASES, start=1):
        video = ensure_video(session, name)
        started = time.time()
        response = session.post(f"{BASE}/api/agent/chat", headers=H, json={
            "text": question, "video_ids": [video["id"]], "mode": "auto"}, timeout=600)
        elapsed = round(time.time() - started, 1)
        if response.status_code != 201:
            rows.append({"video": name, "question": question, "error": response.text[:300]})
            print(f"[{index}] {name}: ERROR {response.status_code} {response.text[:120]}", flush=True)
            continue
        result = (response.json().get("result") or {})
        answer = result.get("answer") or {}
        routing = result.get("routing") or {}
        chat = result.get("chat") or {}
        text = str((answer.get("text") or {}).get("zh") or "")
        rows.append({
            "video": name, "video_id": video["id"], "duration_s": video.get("duration_s"),
            "question": question, "elapsed_s": elapsed,
            "routing": {k: routing.get(k) for k in ("schema_version", "engine", "tools",
                                                    "legacy_label", "reason_code", "confirmation")},
            "tools": [(t.get("tool"), t.get("summary")) for t in chat.get("tool_trace") or []],
            "answer_zh": text,
            "limitations": answer.get("limitations") or [],
            "coverage": answer.get("evidence_coverage") or {},
            "unseen": answer.get("unseen") or [],
        })
        print(f"[{index}] {name} ({elapsed}s) tools={len(chat.get('tool_trace') or [])}\n"
              f"  Q: {question}\n  A: {text[:500]}\n", flush=True)
    (OUT / "run.json").write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    lines = ["# 多视频推理演示（2026-11-15）", ""]
    for row in rows:
        lines += [f"## {row['video']}（{row.get('duration_s')}s）", "",
                  f"- 问题：{row['question']}",
                  f"- 墙钟：{row.get('elapsed_s')}s；工具：{row.get('tools')}",
                  f"- routing：{json.dumps(row.get('routing'), ensure_ascii=False)}", "",
                  str(row.get('answer_zh') or row.get('error') or '')[:4000], "",
                  "局限：" + "；".join(row.get("limitations") or []), ""]
    (OUT / "report.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"saved -> {OUT}", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
