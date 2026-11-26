#!/usr/bin/env python3
"""web/tools/make_demo_api.py —— 把 runs/ 产物导出成 `web/demo/*.json` 静态数据面。

**为什么需要它**：控制台要能在**没有数据面**的环境里打开（例如把整站丢给任意静态服务、
或直接把 web/ 目录发给同事看）。做法不是在前端写一套"假数据分支"，而是把真实的产物
按 `/api/*` 的同一形状导出成静态文件——前端只有一条渲染代码路径，只切换取数地址。

**诚实纪律**：导出的内容与 runs/ 里真实产物逐字节同源（含桩运行的自报标记）。
没有产物时导出空集 + 说明，绝不编造任务。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "web"))
import server  # noqa: E402

DEMO = REPO / "web" / "demo"


def main() -> int:
    DEMO.mkdir(parents=True, exist_ok=True)
    runs = server._run_dirs()
    tasks, notes = [], []
    for d in runs:
        s = server.task_summary(d)
        if s:
            tasks.append(s)
        detail = server.task_detail(d)
        if not detail:
            continue
        # 静态化：视频路径保持仓库相对（demo 模式按站点根解析）；帧引用同理
        (DEMO / f"task-{d.name}.json").write_text(
            json.dumps(detail, ensure_ascii=False, indent=1), encoding="utf-8"
        )
    if not tasks:
        notes.append("runs/ 下暂无观影包：先跑 panoptes scan 或 panoptes analyze。")
    (DEMO / "tasks.json").write_text(
        json.dumps({"tasks": tasks, "notes": notes, "generated_at": server._now()},
                   ensure_ascii=False, indent=1), encoding="utf-8")
    (DEMO / "packs.json").write_text(
        json.dumps(server.packs_payload(), ensure_ascii=False, indent=1), encoding="utf-8")
    (DEMO / "observability.json").write_text(
        json.dumps(server.observability(), ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"✔ web/demo/：{len(tasks)} 个任务 + packs + observability")
    for t in tasks:
        print(f"   · {t['id']}  status={t['status']}  events={t['events']['total']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
