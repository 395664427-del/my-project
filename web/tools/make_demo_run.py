#!/usr/bin/env python3
"""web/tools/make_demo_run.py —— 用**桩模型客户端**跑一次完整分析，产出前端联调用的全量产物。

为什么需要它：
- 真实 `analyze` 会花钱，而前端的任务详情/事件/报告三页需要 run_log、events.json、report.md、
  frames/、video_annotated.mp4 齐备才能真跑通——桩客户端（tests/fixtures/stubs.py）可以在**零 token**下产出同样的形状；
- 免费信号层（L0 曲线、突变榜、覆盖时长）是**真实计算**的（本地解码，与是否用桩无关），
  所以前端的曲线、时间轴、逐帧面板看到的都是真数据；被桩替换的只有"模型判读"那一层。

**诚实纪律**：桩产出的产物必须在产物里自报家门——本脚本会在 `player_package.json` 与 `run_log.json`
里写入一条醒目的 `notes`，界面（任务详情「产物说明与局限」）会把它显示出来：
    「本产物由桩模型客户端生成（零 token 演示），用于前端联调，不代表真实模型效果。」

用法：
    .venv/bin/python web/tools/make_demo_run.py                       # 默认 jilin 种子视频
    .venv/bin/python web/tools/make_demo_run.py eval/videos/xxx.mp4
    .venv/bin/python web/tools/make_demo_run.py --keep-cache      # 保留缓存（快，但观测面板会缺数据）
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO / "tests"))          # fixtures.stubs

STUB_MARK = "⚠️ 本产物由桩模型客户端生成（零 token 演示），用于前端联调，不代表真实模型效果。"


def main() -> int:
    video = sys.argv[1] if len(sys.argv) > 1 else "eval/videos/jilin_tonghua_rear_end.mp4"
    video_path = REPO / video
    if not video_path.is_file():
        print(f"✘ 视频不存在：{video_path}")
        return 2

    from fixtures.stubs import StubLLMClient  # noqa: PLC0415

    from panoptes.config import RunConfig  # noqa: PLC0415
    from panoptes.pipeline.orchestrator import run_analysis  # noqa: PLC0415

    # 专用缓存目录并**每次清空**：否则第二次跑全命中缓存，产物里就没有逐窗调用时延/调用记录，
    # 「双速模型可观测」面板会诚实地显示"暂无调用数据"（那不是面板坏了，是缓存生效了）。
    # 真实运行相反：请保留缓存以省钱。
    demo_cache = REPO / ".eval-cache-demo"
    if demo_cache.exists() and "--keep-cache" not in sys.argv:
        shutil.rmtree(demo_cache)
    cfg = RunConfig(out_dir=REPO / "runs", lang="zh", pack="traffic",
                    concern="分析有没有交通事故", cache_dir=demo_cache)
    print(f"▶ 桩运行：{video}（零 token；缓存目录 {demo_cache.name} 已清空）")
    # 传**仓库相对路径**：产物里的 uri 会被前端当播放地址用，绝对路径既泄漏家目录结构，
    # 也违背"产物不记录输入绝对路径"的契约（cli.md 路径脱敏 / FR-051）。
    rel = str(video_path.relative_to(REPO))
    result = run_analysis(rel, cfg, client=StubLLMClient())
    if result.error:
        print(f"✘ {result.error}")
        return 1
    print(f"  产物目录：{result.out_dir.relative_to(REPO)}")
    print(f"  事件：{len(result.events)} 起（进正文 {len(result.report.reportable_events) if result.report else 0}）")
    if result.report:
        print(f"  调用：{result.report.ledger.calls}/{result.report.ledger.call_budget}（桩：未产生真实费用）")

    # ---- 如实标注桩来源（产物级 marker，界面会显示） ----
    for name in ("player_package.json", "run_log.json"):
        p = result.out_dir / name
        if not p.exists():
            continue
        data = json.loads(p.read_text(encoding="utf-8"))
        notes = data.setdefault("notes", [])
        if STUB_MARK not in notes:
            notes.insert(0, STUB_MARK)
        data["stub_generated"] = True
        p.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"  已写入桩来源标注：{STUB_MARK}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
