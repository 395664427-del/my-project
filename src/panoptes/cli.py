"""CLI 入口（FR-054；契约见 specs/001-pipeline-engine/contracts/cli.md）。

约定：
- **stdout** 输出运行摘要（人类可读）；最后一行是 `#PANOPTES_SUMMARY ` 前缀的 JSON，
  便于流水线抓取；
- **stderr** 输出错误与警告；
- 退出码区分失败原因（见 orchestrator 的 EXIT_* 常量）——**不可解码、预算耗尽、
  全部解析失败**必须能被脚本分辨，不能都退成 1。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .config import RunConfig
from .i18n import strings as i18n
from .i18n.langdetect import report_language

EXIT_USAGE = 1
EXIT_BENCH_GATE = 9
#: 能力已声明但内核尚未就绪（032 Phase 2B 之前）。与“用法错误”区分，
#: 便于 CI 与运维判断是参数写错还是功能没到。
EXIT_NOT_READY = 3


def _localized(text: str, lang: str) -> str:
    """CLI 输出也按语言取双语一侧；报告里的 [[zh]]/[[en]] 标记不能漏到终端。"""
    try:
        from .pipeline.report_narrative import localized_text

        return localized_text(text, lang)
    except Exception:  # noqa: BLE001 - CLI 文本降级不能影响分析结果
        return text


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="panoptes",
        description="九问百目 · Jiuwen Panoptes —— 视频异常事件深析引擎（Opsis P0-P6）",
    )
    sub = p.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("analyze", help="分析一段视频：事件 JSON + AR 标注视频 + 证据链报告")
    a.add_argument("video", help="视频文件路径")
    a.add_argument("--concern", default="", help="自然语言关切（作为加权因子注入，不替换系统提示词）")
    a.add_argument("--pack", default="traffic", help="场景包 id（默认 traffic）")
    a.add_argument("--pack-path", default=None, help="自定义场景包文件（YAML/JSON）")
    a.add_argument("--budget-calls", type=int, default=None, help="调用次数上限（默认按每分钟视频口径 + 短片下限）")
    a.add_argument("--budget-tokens", type=int, default=None, help="输入 token 上限")
    a.add_argument("--min-call-budget", type=int, default=None, help="短片调用额度下限")
    a.add_argument("--out", default="runs", help="产物目录（默认 runs/）")
    a.add_argument(
        "--lang",
        choices=["zh", "en"],
        default=None,
        help="报告语言；缺省按 --concern 的语言自动判断，再退回 zh",
    )
    a.add_argument("--strictness", choices=["normal", "strict"], default="normal")
    a.add_argument("--concurrency", type=int, default=None, help="并发调用数（默认 3）")
    a.add_argument("--cache-dir", default=None, help="缓存目录（默认 .eval-cache/）")
    a.add_argument("--no-cache", action="store_true", help="禁用缓存读取（仍会写入）")
    a.add_argument("--no-l0", action="store_true", help="关闭 L0 免费信号（仅用于对照基线实验）")
    a.add_argument("--no-dedup", action="store_true", help="关闭 SSIM 关键帧去冗（对照实验用）")
    a.add_argument("--fast-frames", action="store_true", help="用估算帧数代替精确解码计数（更快，但时间基准精度下降）")
    a.add_argument("--fast-model", default=None, help="快通道模型名（平台按用户/系统配置注入；不得硬编码进业务代码）")
    a.add_argument("--strong-model", default=None, help="强通道模型名（同上）")
    a.add_argument("--progress-file", default=None, help="阶段进度落点（JSONL：{stage,state,ts}），平台用它显示「当前阶段」")
    a.add_argument("--call-log", default=None, help="逐笔模型调用台账（JSONL）；平台用它展示每笔 token，失败任务也保留")
    a.add_argument("--agent-log", default=None, help="agent 运行记录（JSONL）；平台导入 agent_runs/steps/decisions")
    a.add_argument("--agent-decisions", choices=["auto", "off"], default="auto",
                   help="Opsis P2 阶段内裁决：auto=有凭证/SDK 时走 harness，失败回退规则；off=强制规则")
    a.add_argument("--pack-overrides", default=None, help="租户级场景包收紧（JSON 文件或内联 JSON）：{enabled_types,thresholds}")
    # ---- 008 感知链路 ----
    a.add_argument(
        "--scene-route", choices=["fixed", "dashcam", "ptz", "drone", "handheld", "unknown"],
        default=None, help="强制相机模式（默认自动判定：光流+单应内点率）",
    )
    a.add_argument("--calibration", default=None, help="地面单应标定 JSON（控制点 ≥4）；缺失时只做像素测量")
    a.add_argument(
        "--perception", choices=["auto", "on", "off"], default="auto",
        help="感知测量：auto=有模型时启用；on=不可用则如实降级；off=旧模板链路",
    )
    a.add_argument("--model-manifest", default=None, help="模型清单（默认 var/models/manifest.yaml）")
    a.add_argument(
        "--perception-device", choices=["auto", "cpu", "cuda"], default="auto",
        help="感知推理设备；CUDA 不可用时回退 CPU 并在报告标注",
    )
    a.add_argument(
        "--second-pass", choices=["auto", "on", "off"], default="auto",
        help="长视频二遍回扫：auto=长档启用；off=单遍（召回可能下降，报告标注）",
    )
    a.add_argument(
        "--roi-adjudication", choices=["auto", "on", "off"], default="auto",
        help="top-K 候选的 VLM 裁决：auto=有凭证时启用；off=只用本地测量",
    )
    a.add_argument("--quiet", action="store_true")

    e = sub.add_parser("eval", help="分层评测（spec 008 / 006 口径）")
    esub = e.add_subparsers(dest="eval_cmd", required=True)
    b = esub.add_parser("bench", help="跑分层评测清单并执行门禁")
    b.add_argument(
        "--manifest", default="eval/bench/traffic_quality_v1/manifest.yaml",
        help="分层评测清单",
    )
    b.add_argument("--gt", default="eval/seed/gt_v3.yaml", help="GT v3 文件")
    b.add_argument(
        "--predictions-dir", default=None,
        help="回放模式：每个 case_id 一个运行产物的目录（零 token）",
    )
    b.add_argument("--out", default=None, help="评测产物目录（默认 eval/runs/<时间戳>）")
    b.add_argument("--allow-cost", action="store_true", help="真实逐段跑分析（产生费用）")
    b.add_argument("--case", action="append", default=None, help="只跑指定 case_id（可重复）")
    b.add_argument("--quiet", action="store_true")

    d = esub.add_parser("deep", help="深推理评测（012 dr_v1：答案/时序/引用/覆盖/成本）")
    d.add_argument("--cases", default="eval/dr_v1.yaml", help="评测题集（默认 eval/dr_v1.yaml）")
    d.add_argument("--out", default=None, help="输出目录（默认 var/eval/dr_v1/<时间戳>）")
    d.add_argument("--limit", type=int, default=0, help="只跑前 N 题（0 = 全部）")
    d.add_argument("--no-loop", action="store_true", help="消融：单次均匀抽帧，不做有界循环")
    d.add_argument("--no-memory", action="store_true", help="消融：不复用记忆")
    d.add_argument("--no-l0", action="store_true", help="消融：跳过分段/免费信号定位")
    d.add_argument("--allow-cost", action="store_true", help="允许真实模型调用（产生费用）")
    d.add_argument("--json", action="store_true")

    f = esub.add_parser("flow-stats", help="交通流统计评测（013：计数误差/停车 F1/截图可归属率）")
    zsub = esub.add_parser("zone-intrusion",
                           help="区域闯入监测评测（014：事件 P/R（±1s）/分区域误报/列车裁决正确率）")
    zsub.add_argument("--run-dir", required=True, help="监测任务产物目录（含 ledger.json）")
    zsub.add_argument("--gt", default="specs/014-zone-intrusion/gt/zone_intrusion_gt_v1.json",
                      help="GT 文件（zone_intrusion_gt_v1 格式）")
    zsub.add_argument("--tolerance", type=float, default=1.0, help="事件区间对齐容差（秒）")
    zsub.add_argument("--json", action="store_true", help="输出 JSON")
    zsub.add_argument("--lang", choices=["zh", "en"], default="zh")
    f.add_argument("--run-dir", required=True, help="统计任务产物目录（含 report/ledger.json）")
    f.add_argument("--gt", default="specs/013-vehicle-stop-statistics/gt/flow_stats_gt_v1.json",
                   help="GT v1 标签文件")
    f.add_argument("--json", action="store_true")

    ag = sub.add_parser("agent", help="011 统一 Agent：提问/计划/检索/证据/运行记录")
    asub = ag.add_subparsers(dest="agent_cmd", required=True)
    aa = asub.add_parser("ask", help="向统一 Agent 提问（A0–A4 由意图选择）")
    aa.add_argument("text", help="自然语言问题")
    aa.add_argument("--video-id", action="append", default=None, help="绑定视频 id（可重复）")
    aa.add_argument("--conversation-id", default="", help="沿用已有会话（多轮约束）")
    aa.add_argument("--lang", choices=["zh", "en"], default="zh")
    aa.add_argument("--ladder", choices=["A0", "A1", "A2", "A3", "A4"], default="")
    aa.add_argument("--deep", action="store_true",
                    help="强制深推理（分层索引 + 有界取证）；不给定时按意图与问题类型判断")
    aa.add_argument("--no-deep", action="store_true", help="关闭深推理（单轮观察）")
    aa.add_argument("--max-cost-usd", type=float, default=None,
                    help="本次深推理的成本上限（USD）；触顶后如实降级")
    aa.add_argument("--json", action="store_true", help="输出完整 JSON")

    ap = asub.add_parser("plan", help="只生成深度分析计划（不执行）")
    ap.add_argument("text", help="自然语言问题")
    ap.add_argument("--video-id", action="append", default=None)
    ap.add_argument("--pack", default="", help="领域包 id")
    ap.add_argument("--lang", choices=["zh", "en"], default="zh")
    ap.add_argument("--json", action="store_true")

    ac = asub.add_parser("confirm", help="用一次性令牌确认计划")
    ac.add_argument("plan_id")
    ac.add_argument("--token", required=True)
    ac.add_argument("--json", action="store_true")

    asr = asub.add_parser("search", help="检索视频/产物（A1）")
    asr.add_argument("query")
    asr.add_argument("--video-id", action="append", default=None)
    asr.add_argument("--task-id", action="append", default=None)
    asr.add_argument("--modality", choices=["text", "image", "video"], default="text")
    asr.add_argument("--top-k", type=int, default=10)
    asr.add_argument("--lang", choices=["zh", "en"], default="zh")
    asr.add_argument("--json", action="store_true")

    ast = asub.add_parser("status", help="查看任务状态")
    ast.add_argument("task_id")
    ast.add_argument("--follow", action="store_true", help="轮询到终态")
    ast.add_argument("--json", action="store_true")

    aev = asub.add_parser("evidence", help="列出 Observation")
    aev.add_argument("--run-id", default="")
    aev.add_argument("--task-id", default="")
    aev.add_argument("--video-id", default="")
    aev.add_argument("--json", action="store_true")

    acl = asub.add_parser("claims", help="列出 Claim")
    acl.add_argument("--run-id", default="")
    acl.add_argument("--task-id", default="")
    acl.add_argument("--state", default="")
    acl.add_argument("--json", action="store_true")

    arp = asub.add_parser("report", help="打印已有报告")
    arp.add_argument("task_id")
    arp.add_argument("--lang", choices=["zh", "en"], default="zh")

    arun = asub.add_parser("run", help="查看运行记录/复现包")
    arun.add_argument("run_id")
    arun.add_argument("--json", action="store_true")

    atr = asub.add_parser("trace", help="查看深推理取证轨迹（轮次/覆盖/终止原因）")
    atr.add_argument("run_id")
    atr.add_argument("--lang", choices=["zh", "en"], default="zh")
    atr.add_argument("--json", action="store_true")

    asub.add_parser("capabilities", help="列出真实能力清单（含 unknown 质量声明）")
    asub.add_parser("packs", help="列出 011 领域包")
    ar = asub.add_parser("recipes", help="列出声明式 Recipe")
    ar.add_argument("--pack", default="")
    av = asub.add_parser("pack", help="领域包操作")
    vsub = av.add_subparsers(dest="pack_cmd", required=True)
    avv = vsub.add_parser("validate", help="校验 pack manifest")
    avv.add_argument("path")
    aparity = asub.add_parser("parity", help="能力对等矩阵")
    aparity.add_argument("--json", action="store_true")
    asub.add_parser("deployment", help="当前部署 profile 与全部声明")

    sub.add_parser("packs", help="列出内置场景包")
    sub.add_parser("audit", help="双语缺翻检测（宪法 Principle IV 的可执行证明）")
    dp = sub.add_parser("doctor", help="环境自检：外部依赖、凭证、场景包；`doctor agent` 诊断 Agent 链路")
    dp.add_argument("scope", nargs="?", choices=["agent"], default=None,
                    help="agent = 诊断模型/SSRF/视觉/权重/索引/缓存/检索/ASR")
    dp.add_argument("--json", action="store_true", help="输出机器可读 JSON")
    dp.add_argument("--video", default="", help="可选：检查指定视频的索引状态")

    ix = sub.add_parser("index", help="分层时间索引（012）：整片 → 段 → 窗")
    ixsub = ix.add_subparsers(dest="index_cmd", required=True)
    ixs = ixsub.add_parser("segments", help="构建/查看视频的分段索引")
    ixs.add_argument("--video-id", action="append", default=None, help="只处理指定视频（可重复）")
    ixs.add_argument("--rebuild", action="store_true", help="删除旧版本分段后重建")
    ixs.add_argument("--dry-run", action="store_true", help="只计算不写库")
    ixs.add_argument("--json", action="store_true")

    s = sub.add_parser(
        "scan",
        help="扫描分析（P0+L0，零 token、不读凭证）：先给免费信号全景与观影包",
    )
    s.add_argument("video", help="视频文件路径")
    s.add_argument("--pack", default="traffic", help="场景包 id（默认 traffic）")
    s.add_argument("--pack-path", default=None, help="自定义场景包文件（YAML/JSON）")
    s.add_argument("--out", default="runs", help="产物目录（默认 runs/）")
    s.add_argument("--lang", choices=["zh", "en"], default="zh", help="产物语言")
    s.add_argument("--video-uri", default="", help="写入观影包的可播放地址（默认为视频路径）")
    s.add_argument("--fast-frames", action="store_true", help="用估算帧数代替精确解码计数")
    s.add_argument("--progress-file", default=None, help="阶段进度落点（JSONL）")
    s.add_argument("--pack-overrides", default=None, help="租户级场景包收紧（JSON 文件或内联 JSON）")
    s.add_argument("--quiet", action="store_true")

    st = sub.add_parser(
        "stats",
        help="交通流统计（013 flow_stats）：逐车台账 + 双语报告 + 统计 HUD 标注视频",
    )
    st.add_argument("video", help="视频文件路径")
    st.add_argument("--pack", default="flow_stats", help="统计场景包 id（默认 flow_stats）")
    st.add_argument("--pack-path", default=None, help="自定义场景包文件（YAML/JSON）")
    st.add_argument("--out", default="runs", help="产物目录（默认 runs/）")
    st.add_argument("--lang", choices=["zh", "en"], default="zh", help="产物语言")
    st.add_argument("--progress-file", default=None, help="阶段进度落点（JSONL）")
    st.add_argument("--no-hud", dest="render_hud", action="store_false",
                    help="跳过统计 HUD 标注视频渲染（默认渲染）")
    st.add_argument("--adjudicate", action="store_true",
                    help="启用大模型对可疑轨迹对的有界裁决（US4；需网关）")
    st.add_argument("--quiet", action="store_true")

    zn = sub.add_parser(
        "zone",
        help="区域闯入监测（014 zone_intrusion）：区域判定 + 事件时间线 + 列车裁决 + 巡检记录",
    )
    zn.add_argument("video", help="视频文件路径")
    zn.add_argument("--pack", default="zone_intrusion", help="监测场景包 id（默认 zone_intrusion）")
    zn.add_argument("--pack-path", default=None, help="自定义场景包文件（YAML/JSON）")
    zn.add_argument("--out", default="runs", help="产物目录（默认 runs/）")
    zn.add_argument("--lang", choices=["zh", "en"], default="zh", help="产物语言")
    zn.add_argument("--zones-json", default=None,
                    help="区域定义 JSON 文件：[{\"name\", \"polygon\": [[x,y],...]}]（1280×720 标准系）；缺省用包默认示例区域")
    zn.add_argument("--progress-file", default=None, help="阶段进度落点（JSONL）")
    zn.add_argument("--no-hud", dest="render_hud", action="store_false",
                    help="跳过区域 HUD 标注视频渲染（默认渲染）")
    zn.add_argument("--adjudicate", action="store_true",
                    help="启用大模型对候选列车区间的逐区间裁决（US4；需网关）")
    zn.add_argument("--quiet", action="store_true")

    stn = sub.add_parser(
        "station",
        help="站台拥挤与无法上车分析（station_congestion）：占用曲线 + 拥挤分级 + 门态复核 + 标注视频",
    )
    stn.add_argument("video", help="视频文件路径")
    stn.add_argument("--pack", default="station_congestion",
                     help="场景包 id（默认 station_congestion）")
    stn.add_argument("--pack-path", default=None, help="自定义场景包文件（YAML/JSON）")
    stn.add_argument("--out", default="runs", help="产物目录（默认 runs/）")
    stn.add_argument("--lang", choices=["zh", "en"], default="zh", help="产物语言")
    stn.add_argument("--zones-json", default=None,
                     help="候车区定义 JSON 文件：[{\"name\", \"polygon\": [[x,y],...]}]"
                          "（1280×720 标准系，源分辨率会等比换算）")
    stn.add_argument("--camera-label", default="", help="HUD 显示的机位名（默认取文件名）")
    stn.add_argument("--progress-file", default=None, help="阶段进度落点（JSONL）")
    stn.add_argument("--hud", dest="render_hud", action="store_true",
                     help="生成 HUD 标注视频（**默认关闭**：把判定烧进画面等于把答案写进题面，"
                          "评测时不应在素材上打标；仅用于人工复核/演示）")
    stn.add_argument("--no-hud", dest="render_hud", action="store_false",
                     help=argparse.SUPPRESS)
    stn.set_defaults(render_hud=False)
    stn.add_argument("--review", action="store_true",
                     help="启用大模型对最拥挤窗口的门态/列车/载客复核（需网关）")
    stn.add_argument("--max-review-windows", type=int, default=8,
                     help="本轮最多复核多少个拥挤窗口（默认 8）")
    stn.add_argument("--quiet", action="store_true")

    sp = sub.add_parser(
        "superpod",
        help="视频/大图并行分析（016）：片段粗扫 → 窗口细看 → 证据合并",
    )
    spsub = sp.add_subparsers(dest="superpod_cmd", required=True)
    sp_run = spsub.add_parser("run", help="执行一次并行分析")
    sp_run.add_argument("media", help="视频（或 --image 时的栅格）路径")
    sp_run.add_argument("--out", default="runs", help="产物目录（默认 runs/）")
    sp_run.add_argument("--run-id", default="", help="运行 ID（默认按目录名生成 spr_*）")
    sp_run.add_argument("--mode", choices=["scan", "focus", "satellite"], default="scan")
    sp_run.add_argument("--question", default="", help="用户问题（进入计划与提示词）")
    sp_run.add_argument("--granularity", choices=["segment", "3s", "1s", "frame"],
                        default="segment")
    sp_run.add_argument("--budget-calls", type=int, default=240)
    sp_run.add_argument("--budget-tokens", type=int, default=None)
    sp_run.add_argument("--deadline-s", type=int, default=600)
    sp_run.add_argument("--pack", default="generic")
    sp_run.add_argument("--lang", choices=["zh", "en"], default="zh")
    sp_run.add_argument("--progress-file", default=None)
    sp_run.add_argument("--call-log", default=None)
    sp_run.add_argument("--cache-dir", default=None)
    sp_run.add_argument("--fast-model", default=None)
    sp_run.add_argument("--tenant-id", default="cli")
    sp_run.add_argument("--user-id", default="cli")
    sp_run.add_argument("--media-id", default="")
    sp_run.add_argument("--task-id", default=None)
    sp_run.add_argument("--frame-justification", default=None,
                        help="帧级分析的子问题/ROI/触发器（JSON 文件）")
    sp_run.add_argument("--index-manifest", default=None, help="索引清单（JSON 文件）")
    sp_run.add_argument("--pools", default=None,
                        help="池大小（JSON：perception_workers/vision_workers/queue_limit）")
    sp_run.add_argument("--cancel-file", default=None, help="出现该文件即停止派发新节点")
    sp_run.add_argument("--image", action="store_true", help="按栅格（卫星/大图）处理")
    sp_run.add_argument("--image-max-mp", type=float, default=200.0)
    sp_run.add_argument("--detector", choices=["none", "yolox"], default="none",
                        help="tile 批量检测器（yolox 是 COCO 街景兜底，不适合俯视卫星图）")
    sp_run.add_argument("--detector-model", default="var/models/yolox_s.onnx")
    sp_run.add_argument("--detector-conf", type=float, default=0.15)
    sp_run.add_argument("--no-vision", action="store_true",
                        help="只跑确定性检测，不调用视觉模型（用于扫描基线与离线环境）")
    sp_run.add_argument("--dry-run", action="store_true", help="只输出计划，不执行")
    sp_run.add_argument("--json", action="store_true")
    sp_run.add_argument("--quiet", action="store_true")
    sp_trace = spsub.add_parser("trace", help="查看一次运行的计划/任务/覆盖/成本")
    sp_trace.add_argument("out", help="运行目录（含 superpod/）或 superpod/ 目录")
    sp_trace.add_argument("--json", action="store_true")
    sp_base = spsub.add_parser("baseline",
                               help="采集同预算基线（serial_012 / single_pass_12f）")
    sp_base.add_argument("media")
    sp_base.add_argument("--out", required=True)
    sp_base.add_argument("--kind", choices=["serial_012", "single_pass_12f"],
                         default="serial_012")
    sp_base.add_argument("--budget-calls", type=int, default=240)
    sp_base.add_argument("--deadline-s", type=int, default=600)
    sp_base.add_argument("--json", action="store_true")
    sp_eval = spsub.add_parser("eval", help="校验 sp_v1 冻结评测集（不产生真实分数）")
    sp_eval.add_argument("--set", dest="eval_set", default="eval/sp_v1.yaml")
    sp_eval.add_argument("--json", action="store_true")
    sp_cancel = spsub.add_parser("cancel", help="向一次 CLI 直跑写出取消标记")
    sp_cancel.add_argument("out")

    pk = sub.add_parser("pack", help="029 统一扩展契约：安装/列出/加载/软移除/硬清除")
    pks = pk.add_subparsers(dest="pack_cmd", required=True)
    pki = pks.add_parser("install", help="安装一份包制品（仓库外目录，不改平台代码）")
    pki.add_argument("source")
    pki.add_argument("--builtin", action="store_true", help="按内置包安装（允许 entrypoint）")
    pki.add_argument("--json", action="store_true")
    pkl = pks.add_parser("list", help="列出已安装包")
    pkl.add_argument("--json", action="store_true")
    pkld = pks.add_parser("load", help="加载一个已安装包并校验内容哈希")
    pkld.add_argument("pack_id")
    pkld.add_argument("--json", action="store_true")
    pkdp = pks.add_parser("deprecate", help="软移除：保留可用，每次加载给警告")
    pkdp.add_argument("pack_id")
    pkpr = pks.add_parser("purge", help="硬清除：删记录与制品目录")
    pkpr.add_argument("pack_id")

    cap = sub.add_parser("capabilities", help="029 客户版能力目录（对外视图）")
    caps = cap.add_subparsers(dest="cap_cmd", required=True)
    ccat = caps.add_parser("catalog", help="导出客户版能力目录")
    ccat.add_argument("--deployment", default="central")
    ccat.add_argument("--json", action="store_true")
    ccov = caps.add_parser("coverage", help="覆盖度自检：measured / unknown 与原因分布")
    ccov.add_argument("--deployment", default="central")
    ccov.add_argument("--json", action="store_true")

    bd = sub.add_parser("boundary", help="029 能力边界与降级说明")
    bds = bd.add_subparsers(dest="boundary_cmd", required=True)
    bgen = bds.add_parser("gen", help="从结构化注记生成（幂等，可进 CI 比对）")
    bgen.add_argument("--out", default="")
    bgen.add_argument("--meta", default="")

    # 040 电影叙事索引：BUILD 一次（镜头→场景→落库），之后只查询不重扫。
    fm = sub.add_parser(
        "film", help="040 电影叙事索引：建索引（BUILD）/ 查看覆盖与成本")
    fmsub = fm.add_subparsers(dest="film_cmd", required=True)
    fb = fmsub.add_parser("build", help="跑一次 BUILD（镜头切分→场景合并→落库）")
    fb.add_argument("video", help="视频文件路径，或平台视频 id")
    fb.add_argument("--lang", choices=["zh", "en"], default="zh", help="输出语言（默认 zh）")
    fb.add_argument("--db", default="", help="关系库目标（默认取平台配置 db_target）")
    fb.add_argument("--tenant", default="", help="租户 id（CLI 无登录态，默认 cli）")
    fb.add_argument("--user", default="", help="属主 id（默认 cli）")
    fb.add_argument("--no-characters", action="store_true",
                    help="跳过角色环节（不加载检测器/嵌入器；产物里如实标 skipped）")
    fs = fmsub.add_parser("show", help="打印已建索引的覆盖/成本/场景/角色/幕")
    fs.add_argument("video", help="平台视频 id（或本地路径，按路径派生的 id 查）")
    fs.add_argument("--lang", choices=["zh", "en"], default="zh")
    fs.add_argument("--db", default="")
    fs.add_argument("--tenant", default="")
    fs.add_argument("--user", default="")

    # 043 长视频目录：分片 BUILD / 状态 / 取消恢复 / 局部 QUERY。
    lv = sub.add_parser(
        "long-video",
        help="043 长视频目录：分片 BUILD、checkpoint/cancel/resume 与局部 QUERY",
    )
    lvsub = lv.add_subparsers(dest="long_video_cmd", required=True)
    lvb = lvsub.add_parser("build", help="分阶段构建长视频目录 / build a chunked long-video catalog")
    lvb.add_argument("--root", required=True, help="目录状态根路径 / catalog state root")
    lvb.add_argument("--source-id", required=True)
    lvb.add_argument("--content-hash", required=True, help="实际来源 SHA256 / actual source SHA256")
    lvb.add_argument("--duration-s", required=True, type=float)
    lvb.add_argument("--timebase-id", required=True)
    lvb.add_argument("--timebase-version", required=True)
    lvb.add_argument(
        "--duration-origin",
        choices=["measured_decode", "injected_simulation"],
        default="injected_simulation",
        help="缺省只声明注入机制测试，不冒充真实长媒体实测 / simulation is the explicit default",
    )
    lvb.add_argument("--chunk-s", type=float, default=300.0)
    lvb.add_argument("--stages", default="timebase,shots")
    lvb.add_argument("--question-id", default="q_root")
    lvb.add_argument("--build-id", default="")
    lvb.add_argument("--lang", choices=["zh", "en"], default="zh")
    lvb.add_argument("--json", action="store_true")
    for name, help_text in (
        ("status", "读取长任务真实状态 / read durable BUILD status"),
        ("cancel", "取消长任务并保留 checkpoint / cancel while retaining checkpoints"),
        ("resume", "从 checkpoint 恢复长任务 / resume from durable checkpoints"),
    ):
        command = lvsub.add_parser(name, help=help_text)
        command.add_argument("--root", required=True)
        command.add_argument("--build-id", required=True)
        command.add_argument("--lang", choices=["zh", "en"], default="zh")
        command.add_argument("--json", action="store_true")
    lvq = lvsub.add_parser("query", help="只补算缺失窗口/ROI/实体/模态 / scoped incremental QUERY")
    lvq.add_argument("--root", required=True)
    lvq.add_argument("--request-json", required=True, help="IncrementalRequest JSON 文件")
    lvq.add_argument("--build-id", default="")
    lvq.add_argument("--resume", action="store_true")
    lvq.add_argument("--lang", choices=["zh", "en"], default="zh")
    lvq.add_argument("--json", action="store_true")

    # 032 勘查循环：一次可恢复的取证作业（不是一次性的抽帧问答）。
    inv = sub.add_parser(
        "investigate", help="032 勘查循环：模型自主决定看哪里，产出带证据与缺口的答案")
    inv.add_argument("--video", required=True, help="视频 id 或本地路径")
    inv.add_argument("--question", required=True, help="问题原话（开放式问法即可）")
    inv.add_argument("--preset", default="standard",
                     choices=["fast", "standard", "thorough", "unlimited"],
                     help="预算预设；unlimited 需要显式 --ack-estimate")
    inv.add_argument("--ack-estimate", action="store_true",
                     help="选择 unlimited 时确认已知悉预估消耗与剩余额度")
    inv.add_argument("--print-state", action="store_true",
                     help="每步打印状态快照（调试与 quickstart 验收用）")
    inv.add_argument("--trace-json", default="", help="轨迹落盘路径（jsonl）")
    inv.add_argument("--ports", default="auto", choices=["auto", "null"],
                     help="null = 五个端口全桩，用于验证循环本身")
    inv.add_argument("--max-steps", type=int, default=0, help="调试用软上限；0 = 不额外限制")

    return p


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    if args.cmd == "packs":
        return _cmd_packs()
    if args.cmd == "audit":
        return _cmd_audit()
    if args.cmd == "doctor":
        return _cmd_doctor(getattr(args, "scope", None), getattr(args, "json", False),
                           getattr(args, "video", ""))
    if args.cmd == "eval":
        return _cmd_eval(args)
    if args.cmd == "index":
        return _cmd_index(args)
    if args.cmd == "analyze":
        return _cmd_analyze(args)
    if args.cmd == "scan":
        return _cmd_scan(args)
    if args.cmd == "stats":
        return _cmd_stats(args)
    if args.cmd == "zone":
        return _cmd_zone(args)
    if args.cmd == "station":
        return _cmd_station(args)
    if args.cmd == "agent":
        return _cmd_agent(args)
    if args.cmd == "superpod":
        return _cmd_superpod(args)
    if args.cmd == "pack":
        return _cmd_pack(args)
    if args.cmd == "capabilities":
        return _cmd_capabilities(args)
    if args.cmd == "boundary":
        return _cmd_boundary(args)
    if args.cmd == "film":
        return _cmd_film(args)
    if args.cmd == "long-video":
        return _cmd_long_video(args)
    if args.cmd == "investigate":
        return _cmd_investigate(args)
    return EXIT_USAGE


# ---------------------------------------------------------------------------
def _load_pack_overrides(raw: str | None) -> dict:
    """读租户级场景包收紧配置（文件路径或内联 JSON）；读不懂就明确失败。"""
    if not raw:
        return {}
    text = raw
    p = Path(raw)
    if p.is_file():
        text = p.read_text(encoding="utf-8")
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise SystemExit(f"--pack-overrides 不是合法 JSON：{exc}")
    if not isinstance(data, dict):
        raise SystemExit("--pack-overrides 必须是 JSON 对象")
    return data


def _cmd_analyze(args) -> int:
    from .pipeline.orchestrator import run_analysis

    cfg = RunConfig(
        out_dir=Path(args.out),
        lang=args.lang or report_language(args.concern, "zh"),
        pack=args.pack,
        concern=args.concern,
        strictness=args.strictness,
        disable_l0=args.no_l0,
        ssim_dedup=not args.no_dedup,
    )
    if args.budget_calls is not None:
        # 显式指定上限时，禁用短片下限（用户口径优先）
        cfg.min_call_budget = args.budget_calls
        cfg.max_calls_per_minute = args.budget_calls
    if args.budget_tokens is not None:
        cfg.max_input_tokens_per_minute = args.budget_tokens
    if args.min_call_budget is not None:
        cfg.min_call_budget = args.min_call_budget
    if args.concurrency is not None:
        cfg.concurrency = max(1, args.concurrency)
    if args.cache_dir:
        cfg.cache_dir = Path(args.cache_dir)
    if args.pack_path:
        cfg.scenario_pack_path = Path(args.pack_path)
    # 模型名与进度落点：平台注入的运营面参数，不改变引擎默认行为
    if args.fast_model:
        cfg.fast_model = args.fast_model
    if args.strong_model:
        cfg.strong_model = args.strong_model
    if args.progress_file:
        cfg.progress_path = Path(args.progress_file)
    if args.call_log:
        cfg.call_log_path = Path(args.call_log)
    if getattr(args, "agent_log", None):
        cfg.agent_log_path = Path(args.agent_log)
    cfg.agent_decisions = getattr(args, "agent_decisions", "auto") or "auto"
    cfg.pack_overrides = _load_pack_overrides(args.pack_overrides)
    # 008：感知链路参数（只改配置；行为接入在 P0/P4/P5）
    cfg.perception = getattr(args, "perception", "auto") or "auto"
    cfg.perception_device = getattr(args, "perception_device", "auto") or "auto"
    cfg.scene_route = getattr(args, "scene_route", None)
    cfg.second_pass = getattr(args, "second_pass", "auto") or "auto"
    cfg.roi_adjudication = getattr(args, "roi_adjudication", "auto") or "auto"
    if getattr(args, "calibration", None):
        cfg.calibration_path = Path(args.calibration)
    if getattr(args, "model_manifest", None):
        cfg.model_manifest = Path(args.model_manifest)

    print(f"▶ {i18n.t('cli.analyzing', cfg.lang)}: {args.video}")
    result = run_analysis(args.video, cfg, count_frames=not args.fast_frames)

    for note in result.notes:
        if not args.quiet:
            print(f"  · {note}")
    for w in result.warnings:
        print(f"  ⚠️ {_localized(w, cfg.lang)}", file=sys.stderr)

    if result.report is not None:
        r = result.report
        n_rep = len(r.reportable_events)
        print(f"✔ {i18n.t('cli.done', cfg.lang)}")
        print(f"  {i18n.t('cli.out_dir', cfg.lang)}: {result.out_dir}")
        print(f"  {i18n.t('cli.events_found', cfg.lang)}: {len(result.events)}"
              f"（进正文 {n_rep}、仅在局限中登记 {len(result.events) - n_rep}）")
        print(f"  {i18n.t('cost.calls', cfg.lang)}: {r.ledger.calls}/{r.ledger.call_budget}"
              f"  |  {i18n.t('cost.input_tokens', cfg.lang)}: {r.ledger.input_tokens}/{r.ledger.token_budget}")
        if r.ledger.degradations:
            print(f"  {i18n.t('cost.degradations', cfg.lang)}: {len(r.ledger.degradations)} 次"
                  f"（详见报告参数与成本章节）")
        for e in r.reportable_events:
            label = (e.name_en if cfg.lang == "en" else e.name_zh) or i18n.event_type_name(
                e.type.value, cfg.lang
            )
            print(f"    - {e.event_id} {label} "
                  f"{e.t_start:.1f}-{e.t_end:.1f}s "
                  f"[{i18n.state_name(e.state.value, cfg.lang)}] conf={e.confidence:.2f}")
        for e in r.non_reportable_events:
            print(f"    - {e.event_id} （证据不完整，仅在报告「已知局限」中登记）")
        print("  产物: events.json / video_annotated.mp4 / contact_sheet.jpg / "
              "report.md / report.html / run_log.json")

    summary = {
        "exit_code": result.exit_code,
        "out_dir": str(result.out_dir),
        "events": len(result.events),
        "reportable": len(result.report.reportable_events) if result.report else 0,
        "calls": result.report.ledger.calls if result.report else 0,
        "degradations": len(result.report.ledger.degradations) if result.report else 0,
        "error": result.error,
    }
    print("#PANOPTES_SUMMARY " + json.dumps(summary, ensure_ascii=False))

    if result.error:
        print(f"✘ {result.error}", file=sys.stderr)
    return result.exit_code


def _cmd_stats(args) -> int:
    """交通流统计（013）：确定性台账 + 双语报告 + 统计 HUD 标注视频。"""
    from .scenario import loader as scenario_loader
    from .pipeline.stats_pipeline import StatsError, run_statistics

    try:
        pack = scenario_loader.load(args.pack, path=args.pack_path)
    except Exception as exc:  # noqa: BLE001 - 场景包错误要如实回到调用方
        print(f"✘ 场景包加载失败：{exc}", file=sys.stderr)
        return 2
    if pack.analysis_mode != "statistics":
        print(f"✘ 场景包 {pack.id} 不是统计型（analysis_mode={pack.analysis_mode}）",
              file=sys.stderr)
        return 2

    print(f"▶ 交通流统计（确定性，零 token）: {args.video}")
    adjudicator = None
    if args.adjudicate:
        from .agent.stats_adjudication import adjudicate

        def adjudicator(*, rows, tracks, crop_dir, lang):
            model_fn = None
            try:
                from .config import RunConfig
                from .llm.client import LLMClient
                from .llm.credentials import CredentialError, get_gateway

                cfg = RunConfig(out_dir=Path(args.out), lang=lang)
                client = LLMClient(get_gateway(), cfg)
                model = cfg.strong_model

                def model_fn(images, prompt):
                    return client.call_vision(images, prompt, model=model, max_tokens=200)
            except (CredentialError, Exception) as exc:  # noqa: BLE001 - 降级留痕
                print(f"  · 裁决网关不可用（{type(exc).__name__}）：台账照常产出并标注未复核",
                      file=sys.stderr)
            return adjudicate(rows=rows, tracks=tracks, model_fn=model_fn,
                              crop_dir=crop_dir, lang=lang)

    try:
        result = run_statistics(
            args.video,
            out_dir=Path(args.out),
            pack=pack,
            lang=args.lang,
            progress_path=args.progress_file,
            render_hud=args.render_hud,
            adjudicator=adjudicator,
        )
    except StatsError as exc:
        from .i18n import strings as i18n

        if exc.code == "model_missing":
            print(f"✘ {i18n.t('stats.error.model_missing', args.lang, detail=exc.detail)}",
                  file=sys.stderr)
        else:
            print(f"✘ {exc.code}: {exc.detail}", file=sys.stderr)
        print("#PANOPTES_SUMMARY " + json.dumps(
            {"cmd": "stats", "exit_code": 2, "error": exc.code, "detail": exc.detail},
            ensure_ascii=False))
        return 2

    for note in result.notes:
        if not args.quiet:
            print(f"  · {note}")
    s = result.summary
    print("✔ 统计完成（零大模型调用）"
          if args.lang == "zh" else "✔ Statistics finished (zero LLM calls)")
    print(f"  车辆: {s['vehicle_count']}  停车≥{s['min_stop_s']}s: {s['stopped_count']}"
          if args.lang == "zh" else
          f"  vehicles: {s['vehicle_count']}  stopped≥{s['min_stop_s']}s: {s['stopped_count']}")
    print(f"  报告: {Path(args.out) / 'report.md'}  标注视频: {Path(args.out) / 'video_annotated.mp4'}")
    print("#PANOPTES_SUMMARY " + json.dumps({
        "cmd": "stats", "exit_code": 0,
        "out_dir": str(Path(args.out)),
        "summary": s,
        "elapsed_s": round(result.elapsed_s, 1),
        "calls": 0,
    }, ensure_ascii=False))
    return 0


def _cmd_station(args) -> int:
    """站台拥挤与无法上车分析（station_congestion）。"""
    from .pipeline.station_pipeline import StationError, run_station_analysis
    from .scenario import loader as pack_loader

    try:
        pack = pack_loader.load(args.pack, path=args.pack_path)
    except Exception as exc:  # noqa: BLE001 - 明确失败
        print(f"✘ 场景包加载失败：{exc}", file=sys.stderr)
        return 2
    if pack.analysis_mode != "monitoring":
        print(f"✘ 场景包 {pack.id} 不是监测型（analysis_mode={pack.analysis_mode}）",
              file=sys.stderr)
        return 2

    zones: list[dict] = []
    if args.zones_json:
        try:
            zones = json.loads(Path(args.zones_json).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            print(f"✘ --zones-json 读取失败：{exc}", file=sys.stderr)
            return 2
        if not isinstance(zones, list) or not zones:
            print("✘ --zones-json 必须是非空数组", file=sys.stderr)
            return 2

    reviewer = None
    if args.review:
        from .pipeline.station_pipeline import review_windows

        def reviewer(*, windows, video_path, thresholds, lang):  # noqa: ANN001 - 闭包签名
            model_fn = None
            model = ""
            try:
                from .config import RunConfig
                from .llm.client import LLMClient
                from .llm.credentials import get_gateway

                cfg = RunConfig(out_dir=Path(args.out), lang=lang)
                client = LLMClient(get_gateway(), cfg)
                # 视觉调用必须走 fast 模型（strong 模型收 image_url 会 400）
                model = cfg.fast_model

                def model_fn(images, prompt):  # noqa: ANN001 - 注入给复核器
                    return client.call_vision(images, prompt, model=model, max_tokens=300)
            except Exception as exc:  # noqa: BLE001 - 降级留痕
                print(f"  · 复核网关不可用（{type(exc).__name__}）：拥挤窗口按未复核处理",
                      file=sys.stderr)
            out = review_windows(
                windows, video_path=video_path, thresholds=thresholds, lang=lang,
                model_fn=model_fn, max_windows=int(args.max_review_windows))
            out["model"] = model
            return out

    label = args.camera_label or Path(args.video).stem
    print(f"▶ 站台拥挤分析（确定性占用曲线 + 拥挤分级）：{args.video}")
    try:
        run_log = run_station_analysis(
            args.video,
            out_dir=Path(args.out),
            pack=pack,
            lang=args.lang,
            progress_path=args.progress_file,
            render_hud=args.render_hud,
            reviewer=reviewer,
            camera_label=label,
            zones=zones,
        )
    except StationError as exc:
        print(f"✘ {exc.code}: {exc.detail}", file=sys.stderr)
        print("#PANOPTES_SUMMARY " + json.dumps(
            {"cmd": "station", "exit_code": 2, "error": exc.code, "detail": exc.detail},
            ensure_ascii=False))
        return 2

    summary = run_log.get("summary", {})
    if not args.quiet:
        print(f"✔ 分析完成：最高等级 {summary.get('overall_level')}，"
              f"占用峰值 ≈{summary.get('occupancy_peak')}，"
              f"拥挤时段 {summary.get('segments')} 段，"
              f"列车进站候选 {summary.get('train_candidates')} 个，"
              f"模型调用 {run_log.get('calls', 0)} 次")
        print(f"  产物目录：{args.out}")
    print("#PANOPTES_SUMMARY " + json.dumps(
        {"cmd": "station", "exit_code": 0, "out_dir": args.out, "summary": summary,
         "calls": run_log.get("calls", 0), "elapsed_s": run_log.get("elapsed_s", 0)},
        ensure_ascii=False))
    return 0


def _cmd_zone(args) -> int:
    """区域闯入监测（014）：区域判定 + 事件时间线 + 列车裁决 + 巡检记录。"""
    from .pipeline.zone_pipeline import ZoneError, run_zone_monitoring
    from .scenario import loader as pack_loader

    try:
        pack = pack_loader.load(args.pack, path=args.pack_path)
    except Exception as exc:  # noqa: BLE001 - 明确失败
        print(f"✘ 场景包加载失败：{exc}", file=sys.stderr)
        return 2
    if pack.analysis_mode != "monitoring":
        print(f"✘ 场景包 {pack.id} 不是监测型（analysis_mode={pack.analysis_mode}）",
              file=sys.stderr)
        return 2

    zones: list[dict] = []
    used_default_zones = False
    if args.zones_json:
        try:
            zones = json.loads(Path(args.zones_json).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            print(f"✘ --zones-json 读取失败：{exc}", file=sys.stderr)
            return 2
        if not isinstance(zones, list) or not zones:
            print("✘ --zones-json 必须是非空数组", file=sys.stderr)
            return 2
    else:
        # 包默认示例区域（v2 铁路走廊实测值）；报告会声明"未提供区域定义"
        zones = [{"name": "default_zone",
                  "polygon": [[940, 480], [1160, 480], [1160, 220], [940, 220]]}]
        used_default_zones = True
        print("⚠️ 未提供 --zones-json：使用包默认示例区域（结果仅作演示口径）",
              file=sys.stderr)

    print(f"▶ 区域闯入监测（确定性，事件时间线）: {args.video}")
    adjudicator = None
    if args.adjudicate:
        from .agent.zone_adjudication import adjudicate_intervals

        def adjudicator(*, intervals, video_path, fps, lang):
            model_fn = None
            model = ""
            try:
                from .config import RunConfig
                from .llm.client import LLMClient
                from .llm.credentials import CredentialError, get_gateway

                cfg = RunConfig(out_dir=Path(args.out), lang=lang)
                client = LLMClient(get_gateway(), cfg)
                # 视觉调用必须走 fast 模型（research R5：strong 收图 400）
                model = cfg.fast_model

                def model_fn(b64, prompt):
                    return client.call_vision([b64], prompt, model=model, max_tokens=400)
            except (CredentialError, Exception) as exc:  # noqa: BLE001 - 降级留痕
                print(f"  · 裁决网关不可用（{type(exc).__name__}）：区间按未复核处理",
                      file=sys.stderr)
            out = adjudicate_intervals(
                intervals, video_path=video_path, fps=fps, lang=lang,
                model_fn=model_fn,
                max_intervals=pack.zone.max_adjudication_intervals if pack.zone else 3)
            out["model"] = model
            return out

    notes: list[str] = []
    if used_default_zones:
        from .i18n import strings as i18n

        notes.append(i18n.t("zone.limit.no_zones", args.lang))
    try:
        result = run_zone_monitoring(
            args.video,
            zones=zones,
            out_dir=Path(args.out),
            pack=pack,
            lang=args.lang,
            progress_path=args.progress_file,
            render_hud=args.render_hud,
            adjudicator=adjudicator,
        )
    except ZoneError as exc:
        print(f"✘ {exc.code}: {exc.detail}", file=sys.stderr)
        print("#PANOPTES_SUMMARY " + json.dumps(
            {"cmd": "zone", "exit_code": 2, "error": exc.code, "detail": exc.detail},
            ensure_ascii=False))
        return 2

    for note in result.notes:
        if not args.quiet:
            print(f"  · {note}")
    n_conf = sum(1 for e in result.events if e["train_state"] == "confirmed")
    n_susp = sum(1 for e in result.events if e["train_state"] == "suspected")
    max_dwell = max((e["dwell_s"] for e in result.events), default=0.0)
    print("✔ 监测完成" if args.lang == "zh" else "✔ Monitoring finished")
    if args.lang == "zh":
        print(f"  事件: {len(result.events)}（高风险 {n_conf} / 疑似 {n_susp}）  "
              f"最长滞留: {max_dwell:.1f}s  轨迹: {len(result.tracks)}")
    else:
        print(f"  events: {len(result.events)} (high risk {n_conf} / suspected {n_susp})  "
              f"longest dwell: {max_dwell:.1f}s  tracks: {len(result.tracks)}")
    print(f"  报告: {Path(args.out) / 'report.md'}  标注视频: {Path(args.out) / 'video_annotated.mp4'}")
    print("#PANOPTES_SUMMARY " + json.dumps({
        "cmd": "zone", "exit_code": 0,
        "out_dir": str(Path(args.out)),
        "summary": {"events": len(result.events), "train_risk": n_conf,
                    "train_suspect": n_susp, "max_dwell_s": max_dwell,
                    "persons": len(result.tracks)},
        "elapsed_s": round(result.elapsed_s, 1),
        "calls": result.calls,
    }, ensure_ascii=False))
    return 0


def _cmd_scan(args) -> int:
    """扫描分析：零 token 的 P0+L0，产出观影包（模型层如实标 pending）。"""
    from .pipeline.scan import run_scan

    cfg = RunConfig(out_dir=Path(args.out), lang=args.lang, pack=args.pack)
    if args.pack_path:
        cfg.scenario_pack_path = Path(args.pack_path)
    if args.progress_file:
        cfg.progress_path = Path(args.progress_file)
    cfg.pack_overrides = _load_pack_overrides(args.pack_overrides)

    print(f"▶ 扫描分析（免费信号，零 token）: {args.video}")
    result = run_scan(
        args.video,
        cfg,
        count_frames=not args.fast_frames,
        video_uri=args.video_uri,
    )

    for note in result.notes:
        if not args.quiet:
            print(f"  · {note}")
    for w in result.warnings:
        print(f"  ⚠️ {_localized(w, cfg.lang)}", file=sys.stderr)

    summary = {
        "cmd": "scan",
        "exit_code": result.exit_code,
        "out_dir": str(result.out_dir),
        "package": str(result.package_path) if result.package_path else None,
        "spikes": len(result.l0.spikes) if result.l0 else 0,
        "coverage_s": result.l0.coverage_s if result.l0 else 0.0,
        "l0_seconds": round(result.l0_seconds, 3),
        "calls": 0,
        "error": result.error,
    }
    if result.profile is not None and result.l0 is not None:
        print("✔ 扫描完成（未调用任何模型）")
        print(f"  覆盖: {result.l0.coverage_s:.1f}s / {result.profile.duration_s:.1f}s"
              f"  |  突变时刻: {len(result.l0.spikes)} 个")
        for s in sorted(result.l0.spikes, key=lambda x: -x.strength)[:5]:
            print(f"    - t={s.t_s:7.2f}s  帧 {s.frame_index:<6d} 强度 z={s.strength:.2f}")
        print(f"  观影包: {result.package_path}")
    elif result.error:
        print(f"✘ {result.error}", file=sys.stderr)

    print("#PANOPTES_SUMMARY " + json.dumps(summary, ensure_ascii=False))
    return result.exit_code


def _cmd_eval(args) -> int:
    if getattr(args, "eval_cmd", "") == "zone-intrusion":
        from .eval.zone_intrusion import evaluate, evaluate_train_adjudication, load_gt, render_report

        run_dir = Path(args.run_dir)
        ledger_path = run_dir / "ledger.json"
        if not ledger_path.is_file():
            print(f"✘ 找不到 {ledger_path}（监测任务产物需含 ledger.json）", file=sys.stderr)
            return 2
        ledger = json.loads(ledger_path.read_text(encoding="utf-8"))
        gt = load_gt(args.gt)
        result = evaluate(ledger.get("events") or [], gt, tolerance_s=args.tolerance)
        adj = evaluate_train_adjudication(ledger.get("train_intervals") or [], gt)
        if args.json:
            print(json.dumps({"events": result, "train": adj}, ensure_ascii=False, indent=1))
        else:
            print(render_report(result, adj, args.lang))
        return 0
    if getattr(args, "eval_cmd", "") == "flow-stats":
        from .eval.flow_stats import evaluate, load_gt

        run_dir = Path(args.run_dir)
        ledger_path = run_dir / "ledger.json"
        if not ledger_path.is_file():
            print(f"✘ 找不到 {ledger_path}（统计任务产物需含 ledger.json）", file=sys.stderr)
            return 2
        rows = json.loads(ledger_path.read_text(encoding="utf-8"))
        gt = load_gt(args.gt)
        result = evaluate(rows, gt, crop_dir=run_dir / "frames")
        print(json.dumps(result.as_dict(), ensure_ascii=False, indent=1) if args.json
              else f"计数误差: {result.count_errors}\n"
                   f"停车段 F1: {result.stop_f1:.3f}（P {result.stop_precision:.3f} / "
                   f"R {result.stop_recall:.3f}）\n"
                   f"截图可归属率: {result.crop_attribution_rate}")
        for n in result.notes:
            print(f"  · {n}", file=sys.stderr)
        return 0
    if getattr(args, "eval_cmd", "") == "deep":
        from .eval import deep_reasoning

        result = deep_reasoning.run(
            cases_path=args.cases,
            out_dir=args.out,
            limit=args.limit,
            allow_cost=args.allow_cost,
            ablations={
                "no_loop": bool(args.no_loop),
                "no_memory": bool(args.no_memory),
                "no_l0": bool(args.no_l0),
            },
        )
        if args.json:
            _print_json(result)
        else:
            print(result.get("report_md") or "")
            print(f"评测产物: {result.get('out_dir')}")
        status = str(result.get("status") or "")
        return EXIT_BENCH_GATE if (result.get("failures") or status in {"retired", "blocked(no_model_call)"}) else 0
    if getattr(args, "eval_cmd", "") != "bench":
        return EXIT_USAGE
    from .eval import bench

    result = bench.run(
        manifest_path=args.manifest,
        gt_path=args.gt,
        predictions_dir=args.predictions_dir,
        out_dir=args.out,
        allow_cost=args.allow_cost,
        case_filter=args.case,
    )
    if not args.quiet:
        print(result.report_md)
        for err in result.errors:
            print(f"  ⚠️ {err}", file=sys.stderr)
    print(f"评测产物: {result.out_dir}")
    print("#PANOPTES_SUMMARY " + json.dumps({
        "cmd": "eval_bench",
        "out_dir": str(result.out_dir),
        "failures": result.failures,
        "overall": result.metrics.get("overall"),
    }, ensure_ascii=False))
    return EXIT_BENCH_GATE if result.failures else 0


def _cmd_index(args) -> int:
    """构建/查看分层时间索引（012）。不打印任何凭证，只写分段与关键帧。"""
    if getattr(args, "index_cmd", "") != "segments":
        return EXIT_USAGE
    from .platform import repo
    from .retrieval import segment_service

    settings, db, _box, user, tenant = _cli_platform()
    tenant_id, user_id = tenant["id"], user["id"]
    video_ids = [str(v) for v in (args.video_id or []) if str(v)]
    if not video_ids:
        rows = repo.list_videos(db, tenant_id, user_id=user_id)
        video_ids = [str(row.get("id")) for row in rows if row.get("id")]
    results = []
    for video_id in video_ids:
        video = repo.get_video(db, tenant_id, video_id, user_id)
        if not video:
            results.append({"video_id": video_id, "status": "not_found"})
            continue
        result = segment_service.build_index(
            db, settings, tenant_id=tenant_id, user_id=user_id, video=video,
            rebuild=bool(args.rebuild), dry_run=bool(args.dry_run))
        results.append(result)
    payload = {"videos": results}
    if getattr(args, "json", False):
        _print_json(payload)
    else:
        if not results:
            print("没有可索引的视频。")
        for item in results:
            print(f"{item.get('video_id')} · status={item.get('status')} · "
                  f"segments={item.get('segments', 0)} · version={item.get('version', '')}")
            if item.get("error"):
                print(f"  ⚠️ {item['error']}", file=sys.stderr)
    return 0 if all(r.get("status") not in ("failed", "not_found") for r in results) else EXIT_USAGE


def _cmd_packs() -> int:
    from .scenario import loader

    for name in loader.available():
        try:
            p = loader.load(name)
            ids = ", ".join(e.id for e in p.event_types)
            print(f"{name}@{p.version}  {p.name_zh} / {p.name_en}")
            print(f"   事件类型（{len(p.event_types)}）：{ids}")
            print(f"   免费信号（{len(p.free_signals)}）：{', '.join(s.id for s in p.free_signals)}")
            print(f"   提示词：{p.prompts}")
            print(f"   GT 回归集：{p.gt_ref}")
        except Exception as exc:
            print(f"{name}  ⚠️ 加载失败：{exc}", file=sys.stderr)
            return EXIT_USAGE
    return 0


def _cmd_audit() -> int:
    """双语缺翻检测（SC-009 的可执行证明）。"""
    from .i18n import strings
    from .scenario import loader

    result = strings.audit_coverage()
    print(f"i18n 缺翻检测：检查 {result['total']} 项，缺失 {len(result['missing'])} 项")
    for kind, key, lang in result["missing"]:
        print(f"  ✘ [{kind}] {key} 缺 {lang}")

    print()
    total_events = 0
    missing_events = 0
    for name in loader.available():
        pack = loader.load(name)
        for spec in pack.event_types:
            total_events += 1
            for field_name, value in (
                ("name_zh", spec.name_zh), ("name_en", spec.name_en),
                ("guidance_zh", spec.guidance_zh), ("guidance_en", spec.guidance_en),
            ):
                if not (value or "").strip():
                    missing_events += 1
                    print(f"  ✘ [pack:{name}] {spec.id}.{field_name} 缺失")
    print(f"场景包双语字段：检查 {total_events * 4} 项，缺失 {missing_events} 项")
    ok = result["ok"] and missing_events == 0
    print()
    print("✔ 双语完备（缺翻数 = 0）" if ok else "✘ 存在缺翻")
    return 0 if ok else EXIT_USAGE


def _cmd_doctor(scope: str | None = None, as_json: bool = False,
                video_id: str = "") -> int:
    if scope == "agent":
        return _cmd_doctor_agent(as_json=as_json, video_id=video_id)

    import shutil

    problems = 0
    # 外部依赖
    for exe in ("ffmpeg", "ffprobe"):
        path = shutil.which(exe)
        print(f"{'✔' if path else '✘'} {exe}: {path or '未找到'}")
        problems += 0 if path else 1
    # Python 依赖
    for mod in ("cv2", "numpy", "PIL", "requests", "pydantic", "yaml", "jsonschema"):
        try:
            __import__(mod)
            print(f"✔ {mod}")
        except ImportError:
            print(f"✘ {mod}: 未安装")
            problems += 1
    # 凭证（不打印内容）
    from .llm.credentials import CredentialError, get_gateway

    try:
        gw = get_gateway()
        print(f"✔ 模型网关：{gw.base_url}（来源 {gw.source}；凭证不显示）")
    except CredentialError as exc:
        print(f"✘ 模型网关：{exc}")
        problems += 1
    # 场景包
    from .scenario import loader

    for name in loader.available():
        try:
            p = loader.load(name)
            print(f"✔ 场景包 {name}@{p.version}")
        except Exception as exc:
            print(f"✘ 场景包 {name}: {exc}")
            problems += 1
    # 008 感知：模型清单 / 设备 / 许可（不打印路径中的用户目录与任何凭证）
    try:
        from .perception import manifest as manifest_mod

        manifest = manifest_mod.load_manifest()
        if not manifest.models:
            print("⚠️ 感知模型清单为空（var/models/manifest.yaml）——将回退 YOLOX/模板链路")
        for entry in manifest.models:
            print(
                f"{'✔' if entry.status.value == 'available' else '⚠️'} "
                f"感知模型 {entry.model_id}@{entry.version}：{entry.status.value}"
                f" / {entry.license}"
            )
            for note in entry.notes[:2]:
                print(f"    · {note}")
        try:
            import onnxruntime

            print(f"✔ onnxruntime {onnxruntime.__version__}"
                  f"（providers={onnxruntime.get_available_providers()}）")
        except ImportError:
            print("⚠️ onnxruntime 未安装：D-FINE 路径不可用（perception extra）")
    except Exception as exc:  # noqa: BLE001 - doctor 不能因清单损坏中断
        print(f"⚠️ 感知清单检查失败：{type(exc).__name__}")

    # 双语
    from .i18n import strings

    au = strings.audit_coverage()
    print(f"{'✔' if au['ok'] else '✘'} 双语完备性：{au['total']} 项，缺失 {len(au['missing'])}")
    problems += 0 if au["ok"] else 1

    print()
    print("环境就绪" if problems == 0 else f"存在 {problems} 个问题")
    return 0 if problems == 0 else EXIT_USAGE


def _cmd_doctor_agent(*, as_json: bool = False, video_id: str = "") -> int:
    """`panoptes doctor agent`：只读诊断，把静默降级打成缺口。"""
    import json as _json

    from .agent import doctor
    from .platform.config import get_settings

    settings = get_settings()
    db = box = None
    user_id = tenant_id = ""
    try:
        settings, db, box, user, tenant = _cli_platform()
        user_id, tenant_id = str(user.get("id") or ""), str(tenant.get("id") or "")
    except Exception:  # noqa: BLE001 - 配置不全时仍给 config-only 诊断
        db = box = None
    report = doctor.run(settings, db=db, box=box, user_id=user_id,
                        tenant_id=tenant_id, video_id=video_id)
    if as_json:
        print(_json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(doctor.render(report))
    return 0 if report["ok"] else EXIT_USAGE


# ---------------------------------------------------------------------------
# 011 统一 Agent CLI
# ---------------------------------------------------------------------------
def _cli_platform():
    """本地 CLI 的可信上下文：引导管理员 + 其租户（不打印任何凭证）。"""
    from .platform import repo
    from .platform.config import get_settings
    from .platform.db import Database
    from .platform.secrets import SecretBox

    settings = get_settings()
    db = Database(settings.db_target)
    box = SecretBox(settings.secret_key_path)
    user = repo.get_user_by_username(db, settings.bootstrap_admin)
    if not user:
        raise SystemExit("本地平台还没有引导管理员；先启动一次 API 或运行平台初始化")
    tenant = repo.get_tenant(db, user["tenant_id"])
    if not tenant:
        raise SystemExit("引导管理员所属租户不存在")
    return settings, db, box, user, tenant


def _print_json(payload) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2, default=str))


def _cmd_agent(args) -> int:
    from .agent import core, planning, run_record, search_tools
    from .agent.recipes import builtin as recipes_builtin
    from .capabilities.registry import build_registry
    from .evidence import store as evidence_store
    from .interfaces.parity import parity_matrix
    from .packs import loader as pack_loader
    from .platform import repo

    cmd = args.agent_cmd
    if cmd == "pack":
        if args.pack_cmd == "validate":
            try:
                manifest = pack_loader.load_file(args.path)
            except pack_loader.PackError as exc:
                print(f"✘ {exc.code}: {exc.detail}", file=sys.stderr)
                return EXIT_USAGE
            print(f"✔ {manifest.pack_id}@{manifest.version} events={len(manifest.ontology.events)} "
                  f"maturity={manifest.maturity}")
            return 0
        return EXIT_USAGE

    settings, db, box, user, tenant = _cli_platform()
    tenant_id, user_id = tenant["id"], user["id"]
    lang = getattr(args, "lang", "zh")

    if cmd == "packs":
        catalog = pack_loader.pack_catalog(db, tenant_id=tenant_id)
        if getattr(args, "json", False):
            _print_json({"packs": catalog})
        else:
            for pack in catalog:
                name = pack["display_name"].get(lang) or pack["display_name"].get("zh")
                print(f"{pack['pack_id']}@{pack['version']} · {name} · "
                      f"{pack['maturity']} · {pack['event_count']} events")
        return 0

    if cmd == "recipes":
        recipes = (recipes_builtin.recipes_for(args.pack) if args.pack
                   else recipes_builtin.all_recipes())
        if getattr(args, "json", False):
            _print_json({"recipes": [r.model_dump(mode="json") for r in recipes]})
        else:
            for recipe in recipes:
                print(f"{recipe.recipe_id}@{recipe.version} · {recipe.pack_id} · "
                      f"{recipe.maturity} · {len(recipe.steps)} steps")
        return 0

    if cmd == "capabilities":
        from .agent.core import _resolve_model, _snapshot

        resolved, _err = _resolve_model(db, settings, box, user_id=user_id, lang="zh")
        registry = build_registry(settings, model=_snapshot(resolved), db=db, tenant_id=tenant_id)
        payload = registry.capabilities_payload(
            deployment=str(getattr(settings, "deployment_profile", "on_prem")))
        if getattr(args, "json", False):
            _print_json(payload)
        else:
            for cap in payload["capabilities"]:
                name = cap["display_name"].get(lang) or cap["display_name"].get("zh")
                print(f"{cap['capability_id']} · {cap['kind']} · {cap['health']} · "
                      f"quality={cap['quality']['status']} · {name}")
        return 0

    if cmd == "parity":
        _print_json(parity_matrix(settings=settings, surface="cli"))
        return 0

    if cmd == "deployment":
        from .platform import profiles

        _print_json({
            "profile": profiles.active(settings),
            "profiles": profiles.catalog(repo_root=getattr(settings, "repo_root", None)),
        })
        return 0

    if cmd == "search":
        result = search_tools.search(
            db, settings, tenant_id=tenant_id, user_id=user_id, lang=lang,
            query=args.query, modality=args.modality,
            video_ids=args.video_id or [], task_ids=args.task_id or [],
            top_k=args.top_k)
        payload = search_tools.search_payload(result)
        if args.json:
            _print_json(payload)
        else:
            print(f"status={payload['status']} hits={len(payload['hits'])}")
            if payload["status"] == "unavailable":
                print("检索服务不可用；这不等于没有结果。")
            for hit in payload["hits"]:
                print(f"- {hit.get('content_type')} {hit.get('title')} "
                      f"t={hit.get('t_start')} band={hit.get('band')} score={hit.get('score')}")
        return 0

    if cmd == "status":
        import time as _time

        task = repo.get_task(db, tenant_id, args.task_id, user_id)
        if not task:
            print("任务不存在或不属于当前账号", file=sys.stderr)
            return EXIT_USAGE
        while True:
            task = repo.get_task(db, tenant_id, args.task_id, user_id) or task
            if not args.follow or task.get("status") in ("succeeded", "failed", "canceled"):
                break
            _time.sleep(1.0)
        payload = {k: task.get(k) for k in (
            "id", "status", "mode", "pack", "error", "calls", "input_tokens",
            "output_tokens", "created_at", "started_at", "ended_at")}
        if args.json:
            _print_json(payload)
        else:
            print(f"{payload['id']} status={payload['status']} mode={payload['mode']} "
                  f"pack={payload['pack']} calls={payload['calls']} error={payload['error'] or '—'}")
        return 0

    if cmd == "evidence":
        rows = evidence_store.list_observations(
            db, tenant_id, user_id, run_id=args.run_id, task_id=args.task_id,
            video_id=args.video_id)
        if args.json:
            _print_json({"observations": rows})
        else:
            for row in rows:
                summary = (row.get("content") or {}).get("summary") or {}
                print(f"{row['observation_id']} · {row['modality']} · "
                      f"{row['source'].get('type')}:{row['source'].get('id')} · "
                      f"{summary.get(lang) or summary.get('zh')}")
        return 0

    if cmd == "claims":
        rows = evidence_store.list_claims(
            db, tenant_id, user_id, run_id=args.run_id, task_id=args.task_id,
            state=args.state)
        if args.json:
            _print_json({"claims": rows})
        else:
            for row in rows:
                statement = (row.get("statement") or {}).get(lang) or (row.get("statement") or {}).get("zh")
                print(f"{row['claim_id']} · {row['state']} · {statement} · "
                      f"evidence={len(row.get('evidence_ids') or [])}")
        return 0

    if cmd == "report":
        task = repo.get_task(db, tenant_id, args.task_id, user_id)
        if not task:
            print("任务不存在或不属于当前账号", file=sys.stderr)
            return EXIT_USAGE
        run_dir = Path(str(task.get("run_dir") or ""))
        candidates = [run_dir / f"report.{lang}.md", run_dir / "report.md"]
        for path in candidates:
            if path.is_file():
                print(path.read_text(encoding="utf-8", errors="replace"))
                return 0
        print("没有报告产物（任务可能仍在运行，或只是扫描模式）", file=sys.stderr)
        return EXIT_USAGE

    if cmd == "run":
        record = run_record.get(db, tenant_id, user_id, args.run_id)
        if not record:
            print("运行记录不存在或不属于当前账号", file=sys.stderr)
            return EXIT_USAGE
        _print_json(record)
        return 0

    if cmd == "trace":
        record = run_record.get(db, tenant_id, user_id, args.run_id)
        if not record:
            print("运行记录不存在或不属于当前账号", file=sys.stderr)
            return EXIT_USAGE
        trace = (record.get("plan") or {}).get("reasoning")
        if args.json:
            _print_json({"run_id": args.run_id, "trace": trace})
            return 0
        if not trace:
            print("该运行没有深推理轨迹（可能是 A0/A1/A3 或旧记录）。")
            return 0
        from .i18n.strings import termination_name

        print(f"run={args.run_id} type={trace.get('question_type')} "
              f"question={trace.get('question')}")
        coverage = trace.get("coverage") or {}
        print(f"  coverage sufficient={coverage.get('sufficient')} "
              f"scanned={len(coverage.get('scanned_ranges') or [])} "
              f"unscanned={len(coverage.get('unscanned_ranges') or [])} "
              f"index={coverage.get('index_version')}")
        for item in trace.get("rounds") or []:
            print(f"  round {item.get('round_index')} {item.get('action')} "
                  f"frames={item.get('frames_observed')} calls={item.get('vision_calls')} "
                  f"slots={item.get('slot_filled')}/{item.get('slot_total')} "
                  f"{item.get('latency_ms'):.0f}ms")
        for slot in trace.get("slots") or []:
            target = (slot.get("target") or {}).get(lang) or \
                (slot.get("target") or {}).get("zh") or ""
            print(f"  slot {slot.get('slot_id')} {slot.get('status')} {target}")
        termination = trace.get("termination") or {}
        print(f"  termination={termination_name(str(termination.get('reason') or ''), lang)}"
              f"（{termination.get('reason')}）")
        return 0

    if cmd == "confirm":
        try:
            plan = planning.confirm_plan(
                db, tenant_id=tenant_id, user_id=user_id, plan_id=args.plan_id,
                token=args.token, secret=settings.media_secret())
        except Exception as exc:  # noqa: BLE001 - CLI 需要稳定错误码
            print(f"确认失败：{exc}", file=sys.stderr)
            return EXIT_USAGE
        if args.json:
            _print_json({"plan": plan})
        else:
            print(f"✔ 计划 {plan['plan_id']} 已确认（{plan['level']}）")
        return 0

    if cmd in ("ask", "plan"):
        conversation_id = getattr(args, "conversation_id", "") or ""
        if conversation_id:
            conv = repo.get_conversation(db, tenant_id, user_id, conversation_id)
            if not conv:
                print("会话不存在或不属于当前账号", file=sys.stderr)
                return EXIT_USAGE
        else:
            conv = repo.create_conversation(
                db, tenant_id=tenant_id, user_id=user_id, title=args.text[:40])
            conversation_id = conv["id"]
        ladder = "A3" if cmd == "plan" else getattr(args, "ladder", "")
        context: dict = {"pack": getattr(args, "pack", "")}
        if getattr(args, "deep", False):
            context["reasoning"] = "deep"
        elif getattr(args, "no_deep", False):
            context["reasoning"] = "off"
        if getattr(args, "max_cost_usd", None) is not None:
            context["max_cost_usd"] = float(args.max_cost_usd)
        video_ids = list(args.video_id or [])
        session_turn_runner = None
        session_tools: tuple = ()
        runtime_instance = None
        if video_ids:
            from .agent import agent_runtime as agent_runtime_mod
            from .agent import assistant

            prior = assistant.conversation_history(db, conversation_id)
            runtime_instance = agent_runtime_mod.PanoptesAgentRuntime(settings)
            session_turn_runner, session_tools, runtime_error = (
                agent_runtime_mod.try_build_session_turn_runner(
                    runtime_instance, db, settings, box,
                    tenant_id=tenant_id, user_id=user_id,
                    profile_id=str(getattr(args, "profile_id", "") or ""),
                    lang=lang, text=args.text, history=prior,
                    context=dict(context), conversation_id=conversation_id,
                ))
            if runtime_error:
                context["session_runtime_error"] = runtime_error
        try:
            result = core.handle_turn(
                db, settings, box, tenant_id=tenant_id, user_id=user_id,
                conversation_id=conversation_id, text=args.text, lang=lang,
                video_ids=video_ids, context=context,
                requested_ladder=ladder,
                session_turn_runner=session_turn_runner,
                session_tools=session_tools,
            )
        finally:
            if runtime_instance is not None:
                runtime_instance.shutdown()
        if getattr(args, "json", False):
            _print_json(result)
            return 0
        answer = result.get("answer") or {}
        text = (answer.get("text") or {}).get(lang) or (answer.get("text") or {}).get("zh") or ""
        print(f"level={result['ladder']['level']} status={result['status']}")
        if text:
            print(text)
        coverage = (answer.get("evidence_coverage") or {}).get("statement") or {}
        if coverage:
            print(f"证据覆盖：{coverage.get(lang) or coverage.get('zh')}")
        plan = result.get("plan")
        if plan:
            print(f"plan={plan['plan_id']} status={plan['status']} "
                  f"recipe={plan.get('recipe_id')} estimated={plan.get('estimated_cost')}")
        confirmation = result.get("confirmation")
        if confirmation:
            print(f"confirmation_token={confirmation.get('confirmation_token')} "
                  f"expires_in={confirmation.get('expires_in_s')}s")
        return 0

    return EXIT_USAGE


# ---------------------------------------------------------------------------
# 016 视频/大图并行分析
# ---------------------------------------------------------------------------
def _load_json_file(raw: str | None) -> dict | None:
    if not raw:
        return None
    path = Path(raw)
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else json.loads(raw)
    except ValueError as exc:
        raise SystemExit(f"{raw} 不是合法 JSON：{exc}")


def _superpod_vision(model: str | None, call_log: str | None):
    """真实网关适配器：调用仍走 `llm.client`（同一凭证路径），密钥不落产物。"""
    try:
        from .config import RunConfig
        from .llm.calllog import log_call
        from .llm.client import LLMClient
        from .llm.credentials import get_gateway

        cfg = RunConfig(out_dir=Path("."), lang="zh")
        client = LLMClient(get_gateway(), cfg)
        active_model = model or cfg.fast_model

        def call(*, prompt: str, frames_b64: list[str], max_tokens: int = 600) -> dict:
            result = client.call_vision(frames_b64, prompt, model=active_model,
                                        max_tokens=max_tokens)
            log_call(call_log, {
                "purpose": "superpod.vision", "model": result.model,
                "input_tokens": result.input_tokens, "output_tokens": result.output_tokens,
                "latency_s": result.latency_s, "error": result.error,
                "frames": len(frames_b64),
            })
            if result.error:
                raise RuntimeError(result.error)
            return {"text": result.text, "input_tokens": result.input_tokens,
                    "output_tokens": result.output_tokens, "model": result.model,
                    "version": active_model, "amount": None,
                    "latency_ms": int(result.latency_s * 1000)}

        return call
    except Exception as exc:  # noqa: BLE001 - 无网关时诚实降级（粗扫仍可跑）
        print(f"  · 视觉网关不可用（{type(exc).__name__}）：本次只跑确定性粗扫",
              file=sys.stderr)
        return None


def _superpod_tile_detector(model_path: str, conf: float = 0.15):
    """tile 批量检测适配器：每线程一个 `YoloXDetector`（OpenCV Net 不可跨线程共用）。

    **YOLOX 是 COCO 街景兜底，不是卫星/俯视检测器**：在俯视图上常把屋顶/水面反光
    认成 sports ball 等类别。它只用于“有检测器可跑”的链路验证；结果必须由视觉
    复核，不能直接当作目标召回。
    """
    import threading

    from .smallmodel.detector import YoloXDetector

    local = threading.local()

    def _det():
        det = getattr(local, "det", None)
        if det is None:
            det = YoloXDetector(model_path, conf_threshold=conf, vehicles_only=False)
            if not det.available:
                raise RuntimeError(det.error or "YOLOX 权重不可用")
            local.det = det
        return det

    def detect(blocks, tile_ids):
        det = _det()
        out: list[dict] = []
        for block, tile_id in zip(blocks, tile_ids, strict=False):
            for idx, row in enumerate(det.detect(block, t_s=0.0, frame_index=0)):
                x, y, w, h = row.bbox
                out.append({"id": f"{tile_id}-{idx}", "class": row.label,
                            "bbox": [x, y, x + w, y + h], "score": row.confidence})
        return out

    return detect


def _cmd_superpod(args) -> int:
    if args.superpod_cmd == "trace":
        return _superpod_trace(args)
    if args.superpod_cmd == "baseline":
        return _superpod_baseline(args)
    if args.superpod_cmd == "eval":
        return _superpod_eval(args)
    if args.superpod_cmd == "cancel":
        out = Path(args.out)
        target = out / "superpod" / "cancel.request" if (out / "superpod").is_dir() else out / "cancel.request"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("cancel", encoding="utf-8")
        print(f"cancel requested: {target}")
        return 0
    return _superpod_run(args)


def _superpod_run(args) -> int:
    from .agent.superpod.plan import CapabilityGap, PlanBudget, PlanInputs, build_graph
    from .agent.superpod.run import RunOptions, run_superpod

    out_dir = Path(args.out)
    run_id = args.run_id.strip()
    if not run_id:
        stem = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in out_dir.name) or "run"
        run_id = f"spr_{stem}"
    if not run_id.startswith("spr_"):
        run_id = f"spr_{run_id}"
    if len(run_id) < 10:
        run_id = f"{run_id}_run"
    budget = PlanBudget(max_calls=max(1, args.budget_calls),
                        max_input_tokens=args.budget_tokens,
                        deadline_s=max(1, args.deadline_s))
    pools = _load_json_file(args.pools)
    frame_justification = _load_json_file(args.frame_justification)
    index_manifest = _load_json_file(args.index_manifest)
    if args.dry_run:
        if args.image:
            from .geo.raster import read_raster

            duration = 0.0
            try:
                info = read_raster(args.media, max_mp=args.image_max_mp)
                duration = float(info.megapixels)
            except Exception as exc:  # noqa: BLE001
                print(f"✘ {exc}", file=sys.stderr)
                return 2
        else:
            from .media.probe import probe

            try:
                duration = float(probe(args.media, count_frames=False).duration_s)
            except Exception as exc:  # noqa: BLE001
                print(f"✘ 无法读取媒体：{exc}", file=sys.stderr)
                return 2
        try:
            _graph, plan = build_graph(PlanInputs(
                run_id=run_id, duration_s=duration,
                mode="satellite" if args.image else args.mode,
                granularity=args.granularity,
                question=args.question or "扫描全片", budget=budget,
                index_reuse="reuse" if index_manifest else "off",
                index_reuse_reason=None if index_manifest else "no_index_manifest",
                frame_justification=frame_justification,
            ))
        except CapabilityGap as gap:
            print(json.dumps({"capability_gap": gap.as_dict()}, ensure_ascii=False))
            return 0
        print(json.dumps(plan, ensure_ascii=False, indent=2))
        return 0
    vision = None if args.no_vision else _superpod_vision(args.fast_model, args.call_log)
    detector = (_superpod_tile_detector(args.detector_model, args.detector_conf)
                if args.image and args.detector == "yolox" else None)
    detector_meta = ({"model_id": "yolox_s_coco", "domain_match": False,
                      "source": "cli.yolox"} if detector is not None else None)
    options = RunOptions(
        media_path=args.media, out_dir=out_dir, run_id=run_id,
        tenant_id=args.tenant_id, user_id=args.user_id,
        media_id=args.media_id or Path(args.media).name,
        media_kind="image" if args.image else "video",
        mode=args.mode, granularity=args.granularity,
        question=args.question or "扫描全片，列出值得进一步细看的候选片段",
        lang=args.lang, pack_id=args.pack, budget=budget,
        frame_justification=frame_justification, index_manifest=index_manifest,
        vision=vision, detector=detector, detector_meta=detector_meta,
        cache_dir=Path(args.cache_dir) if args.cache_dir else None,
        progress_path=Path(args.progress_file) if args.progress_file else None,
        call_log_path=Path(args.call_log) if args.call_log else None,
        models={"vision": args.fast_model or ""} if args.fast_model else {},
        task_id=args.task_id,
        cancel_file=Path(args.cancel_file) if args.cancel_file else None,
        pool_sizes=pools, max_mp=args.image_max_mp,
    )
    summary = run_superpod(options)
    if not args.quiet:
        cov = summary.get("coverage_summary") or {}
        print(f"✔ {summary.get('status')} run={summary['run_id']} "
              f"cost={summary.get('cost_total')} ({summary.get('cost_status')})")
        print(f"  覆盖: {json.dumps(cov.get('by_scope') or {}, ensure_ascii=False)}")
        for row in summary.get("degradations") or []:
            print(f"  ⚠️ {row.get('code')}: {row.get('detail_zh')}")
        print(f"  产物: {out_dir / 'superpod'}")
    print("#PANOPTES_SUMMARY " + json.dumps(
        {"run_id": summary["run_id"], "status": summary["status"],
         "cost_total": summary.get("cost_total"), "cost_status": summary.get("cost_status"),
         "coverage": summary.get("coverage_summary"), "degradations": summary.get("degradations")},
        ensure_ascii=False))
    from .agent.superpod.contracts import SuperpodRun

    SuperpodRun.model_validate(summary)  # 退出前再验一次契约
    return 0 if summary.get("status") in ("succeeded", "partial") else 2


def _superpod_trace(args) -> int:
    from .agent.superpod.artifacts import RunArtifacts

    out = Path(args.out)
    if out.name == "superpod":
        artifacts = RunArtifacts(out.parent, out.parent.name)
        artifacts.root = out
    else:
        artifacts = RunArtifacts(out, out.name)
    data = artifacts.load()
    replay = artifacts.replay()
    payload = {
        "plan": data["plan"], "summary": data["summary"],
        "tasks": len(data["tasks"]), "results": len(data["results"]),
        "events": len(data["events"]), "conflicts": len(data["conflicts"]),
        "claims": (data["claims"] or {}).get("claims") or [],
        "coverage": data["coverage"], "costs": data["costs"],
        "deterministic_evidence": replay["evidence_ids"],
        "nondeterministic_results": replay["nondeterministic_ids"],
    }
    if args.json:
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0
    summary = data["summary"] or {}
    print(f"run={summary.get('run_id')} status={summary.get('status')} "
          f"plan_hash={summary.get('plan_hash')}")
    print(f"tasks={len(data['tasks'])} results={len(data['results'])} "
          f"conflicts={len(data['conflicts'])} claims={len(payload['claims'])}")
    print(f"cost={summary.get('cost_total')} ({summary.get('cost_status')})")
    for row in (data["coverage"] or {}).get("by_scope", {}).items():
        print(f"  {row[0]}: {json.dumps(row[1], ensure_ascii=False)}")
    for row in summary.get("degradations") or []:
        print(f"  ⚠️ {row.get('code')}: {row.get('detail_zh')}")
    return 0


def _superpod_baseline(args) -> int:
    """同预算基线：serial_012 走同一 L0/L1 代码但并发=1；single_pass 只做一次 12 帧调用。"""
    import time

    from .agent.superpod.plan import PlanBudget
    from .agent.superpod.run import RunOptions, run_superpod
    from .media.frames import extract
    from .media.probe import probe

    if args.kind == "single_pass_12f":
        started = time.monotonic()
        profile = probe(args.media, count_frames=True)
        vision = _superpod_vision(None, None)
        calls, tokens = 0, 0
        text = ""
        if vision is not None:
            frames = extract(args.media, 0.0, profile.duration_s, fps=0.2, max_frames=12)
            try:
                response = vision(prompt="描述这段影像中值得关注的内容。",
                                  frames_b64=frames.b64_jpegs, max_tokens=500)
                calls = 1
                tokens = int(response.get("input_tokens") or 0)
                text = str(response.get("text") or "")[:400]
            except Exception as exc:  # noqa: BLE001
                print(f"  · 基线视觉调用失败：{exc}", file=sys.stderr)
        metrics = {"kind": args.kind, "wall_s": round(time.monotonic() - started, 3),
                   "calls": calls, "input_tokens": tokens,
                   "coverage_pct": 0.0, "recall_at_k": None, "time_error_s": None,
                   "first_evidence_s": None, "sample_text": text,
                   "note_zh": "单次均匀抽帧基线；不覆盖全片，不能当作可否定基线",
                   "note_en": "Single uniform-sample baseline; not full coverage and not negation-eligible"}
    else:
        out = Path(args.out) / args.kind
        options = RunOptions(
            media_path=args.media, out_dir=out, run_id=f"spr_base_{args.kind}"[:40],
            tenant_id="cli", user_id="cli", media_id=Path(args.media).name,
            mode="scan", granularity="segment", question="基线串行粗扫",
            lang="zh", pack_id="generic",
            budget=PlanBudget(max_calls=args.budget_calls, deadline_s=args.deadline_s),
            pool_sizes={"perception_workers": 1, "vision_workers": 1, "queue_limit": 1},
        )
        summary = run_superpod(options)
        metrics = {"kind": args.kind, "wall_s": (summary.get("actual") or {}).get("wall_s"),
                   "calls": (summary.get("actual") or {}).get("calls"),
                   "input_tokens": (summary.get("actual") or {}).get("input_tokens"),
                   "coverage_pct": ((summary.get("coverage_summary") or {})
                                    .get("by_scope", {}).get("segment", {}).get("fine_pct")),
                   "recall_at_k": None, "time_error_s": None,
                   "first_evidence_s": summary.get("first_evidence_at"),
                   "note_zh": "同代码串行基线；fixture 数字不代表真实召回",
                   "note_en": "Serial baseline on the same code path; fixture numbers are not recall claims"}
    Path(args.out).mkdir(parents=True, exist_ok=True)
    target = Path(args.out) / "metrics.json"
    target.write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")
    if args.json:
        print(json.dumps(metrics, ensure_ascii=False, indent=2))
    else:
        print(f"baseline {args.kind}: wall_s={metrics['wall_s']} calls={metrics['calls']} "
              f"-> {target}")
    return 0


def _superpod_eval(args) -> int:
    import yaml

    path = Path(args.eval_set)
    if not path.is_file():
        print(f"✘ 找不到评测集：{path}", file=sys.stderr)
        return 2
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    videos = data.get("videos") or []
    rasters = data.get("rasters") or []
    problems = []
    if len(videos) < 6:
        problems.append(f"videos 需 ≥6 段（当前 {len(videos)}）")
    if not any(float(v.get("duration_s") or 0) >= 1800 for v in videos):
        problems.append("缺少 ≥30 分钟的视频")
    if len(rasters) < 4:
        problems.append(f"rasters 需 ≥4 幅（当前 {len(rasters)}）")
    if not any(r.get("crs") is None for r in rasters):
        problems.append("缺少无 CRS 的栅格")
    payload = {"set": str(path), "version": data.get("version"),
               "videos": len(videos), "rasters": len(rasters),
               "problems": problems, "ok": not problems,
               "note_zh": "只校验结构与覆盖要求；未执行真实评测，不产生分数",
               "note_en": "Structure/coverage checks only; no real evaluation or scores"}
    print(json.dumps(payload, ensure_ascii=False, indent=2) if args.json else
          f"sp_v1: ok={payload['ok']} videos={len(videos)} rasters={len(rasters)} "
          f"problems={problems or 'none'}")
    return 0 if payload["ok"] else 2


# ---------------------------------------------------------------------------
# 029 · 统一扩展契约与能力目录
# ---------------------------------------------------------------------------
def _cmd_pack(args) -> int:
    from .packs import loader

    try:
        _, db, _, _, tenant = _cli_platform()
    except SystemExit as exc:
        print(f"无法打开本地平台：{exc}", file=sys.stderr)
        return EXIT_USAGE

    try:
        if args.pack_cmd == "install":
            result = loader.install_pack(
                args.source, tenant_id=tenant["id"], db=db,
                source_kind="builtin" if getattr(args, "builtin", False) else "external",
            )
            if getattr(args, "json", False):
                _print_json(result)
            else:
                print(f"已安装 {result['pack_id']}@{result['version']}"
                      f"  hash={result['content_hash'][:12]}…  来源={result['source']}")
                if result["warnings"]:
                    print("警告：" + ", ".join(result["warnings"]))
            return 0
        if args.pack_cmd == "list":
            items = loader.list_installed(tenant_id=tenant["id"], db=db)
            if getattr(args, "json", False):
                _print_json(items)
            else:
                if not items:
                    print("（该租户还没有安装任何包）")
                for item in items:
                    flag = " [deprecated]" if item["deprecated"] else ""
                    print(f"{item['pack_id']}@{item['version']}  {item['source']}"
                          f"  {item['maturity']}{flag}")
            return 0
        if args.pack_cmd == "load":
            meta = loader.resolve_pack(args.pack_id, tenant_id=tenant["id"], db=db)
            manifest = meta["manifest"]
            if getattr(args, "json", False):
                _print_json({"pack_id": manifest.pack_id, "version": manifest.version,
                             "event_types": manifest.event_ids(),
                             "tools": manifest.declared_layers(),
                             "warnings": meta["warnings"]})
            else:
                print(f"{manifest.pack_id}@{manifest.version}  {manifest.name.zh} / {manifest.name.en}")
                print(f"  事件类型（{len(manifest.event_types)}）：{', '.join(manifest.event_ids()) or '（无）'}")
                print(f"  工具层：{manifest.declared_layers()}")
                if meta["warnings"]:
                    print("  警告：" + ", ".join(meta["warnings"]))
            return 0
        if args.pack_cmd == "deprecate":
            _print_json(loader.deprecate_pack(args.pack_id, tenant_id=tenant["id"], db=db))
            return 0
        if args.pack_cmd == "purge":
            _print_json(loader.purge_pack(args.pack_id, tenant_id=tenant["id"], db=db))
            return 0
    except loader.PackError as exc:
        print(f"包操作失败：{exc}", file=sys.stderr)
        return EXIT_USAGE
    return EXIT_USAGE


def _cmd_capabilities(args) -> int:
    from .capabilities.catalog import build_catalog
    from .capabilities.registry import build_registry
    from .platform.config import get_settings

    catalog = build_catalog(build_registry(get_settings()),
                            deployment=getattr(args, "deployment", "central"))
    if args.cap_cmd == "catalog":
        if getattr(args, "json", False):
            _print_json(catalog)
        else:
            print(f"能力目录（{catalog['deployment']}）共 {len(catalog['items'])} 项")
            for item in catalog["items"]:
                status = item["quality"]["status"]
                extra = "" if status == "measured" else f"/{item.get('unknown_reason', '')}"
                mark = "" if item.get("applicable", True) else " [不适用]"
                print(f"  {item['capability_id']:38s} {item['health']:12s} "
                      f"{status}{extra}{mark}  {item['cost']['estimate']}{item['cost']['currency']}"
                      f"/{item['cost']['unit']}")
        return 0
    if args.cap_cmd == "coverage":
        coverage = catalog["coverage"]
        if getattr(args, "json", False):
            _print_json(coverage)
        else:
            print(f"合计 {coverage['total']}：measured {coverage['measured']} / "
                  f"unknown {coverage['unknown']}")
            for reason, count in sorted(coverage["unknown_reasons"].items()):
                print(f"  {reason}: {count}")
        return 0
    return EXIT_USAGE


def _cmd_boundary(args) -> int:
    import subprocess

    from .platform.config import get_settings

    repo = Path(get_settings().repo_root)
    cmd = [sys.executable, str(repo / "scripts/gen_boundary_doc.py")]
    if getattr(args, "out", ""):
        cmd += ["--out", args.out]
    if getattr(args, "meta", ""):
        cmd += ["--meta", args.meta]
    return subprocess.call(cmd, cwd=str(repo))


# ---------------------------------------------------------------------------
# 040 电影叙事索引
# ---------------------------------------------------------------------------
#: 运行期失败（解码失败 / BUILD 抛错）。与"用法错误"(1)、"能力未就绪"(3) 区分。
EXIT_RUNTIME = 2


def _film_t(zh: bool, text_zh: str, text_en: str) -> str:
    return text_zh if zh else text_en


def _film_target(raw, *, settings, db, tenant: str, user: str):
    """把 `<video>` 解析成 `(video_id, path|None)`。

    接受两种输入：本地文件（按路径派生稳定 id）或平台视频 id（按 rel_path 定位片源）。
    两者都不成立时返回 `(raw, None)`，由调用方决定是报错（build）还是照常查（show）。
    """
    import hashlib
    from pathlib import Path

    candidate = Path(str(raw)).expanduser()
    if candidate.is_file():
        resolved = candidate.resolve()
        # 先看在库视频里有没有同一份文件：有就用真实 video_id，否则 CLI 建的索引
        # 在 API 里查不到（那是"同一条片两个身份"，比报错更难查）。
        try:
            rows = db.query(
                "SELECT id, rel_path FROM videos WHERE tenant_id = ? AND user_id = ?"
                " AND deleted_at IS NULL AND rel_path != ''", (tenant, user))
            for row in rows:
                try:
                    if (Path(settings.var_dir) / str(row["rel_path"])).resolve() == resolved:
                        return str(row["id"]), resolved
                except OSError:
                    continue
        except Exception:  # noqa: BLE001 - 库不可查时退回路径派生 id
            pass
        digest = hashlib.sha1(str(resolved).encode("utf-8")).hexdigest()[:8]
        stem = "".join(ch for ch in candidate.stem if ch.isalnum())[:24] or "film"
        return f"cli_{stem}_{digest}", resolved
    try:
        from .platform import repo

        row = repo.get_video(db, tenant, str(raw), user) or repo.get_video(db, tenant, str(raw))
    except Exception:  # noqa: BLE001 - 库不可用时按"不是库视频"处理，不假装找到
        row = None
    if row:
        rel = str(row.get("rel_path") or "").strip()
        local = (Path(settings.var_dir) / rel) if rel else None
        return str(row.get("id") or raw), (local if local and local.is_file() else None)
    return str(raw), None


def _cmd_film(args) -> int:
    """`panoptes film build|show`。

    `build` **同步**跑 `film/build.run_build`（CLI 就是要看它跑完并拿到覆盖与成本）；
    `show` 只读 `film_*` 表与 `temporal_segments`，不触发任何计算、不调模型。
    """
    import os

    from .film.store import FilmStore
    from .platform.config import get_settings
    from .platform.db import Database

    lang = str(getattr(args, "lang", "zh") or "zh")
    zh = lang != "en"
    settings = get_settings()
    db = Database(args.db or settings.db_target)
    tenant = (args.tenant or os.environ.get("PANOPTES_CLI_TENANT") or "cli").strip() or "cli"
    user = (args.user or os.environ.get("PANOPTES_CLI_USER") or "cli").strip() or "cli"
    try:
        store = FilmStore(db, tenant_id=tenant, user_id=user)
    except ValueError as exc:  # 空属主直接构造失败，不写无主数据
        print(_film_t(zh, f"属主不合法：{exc}", f"Invalid owner: {exc}"), file=sys.stderr)
        return EXIT_USAGE
    video_id, path = _film_target(args.video, settings=settings, db=db,
                                  tenant=tenant, user=user)
    if args.film_cmd == "show":
        return _film_show(store, video_id, zh=zh)
    return _film_build(store, video_id=video_id, path=path, settings=settings, db=db,
                       tenant=tenant, user=user, zh=zh,
                       skip_characters=bool(getattr(args, "no_characters", False)))


def _film_build(store, *, video_id: str, path, settings, db, tenant: str, user: str,
                zh: bool, skip_characters: bool) -> int:
    """同步跑一次 BUILD，打印预估 → 阶段耗时 → 覆盖 → 成本。"""
    import time

    from .film import params as film_params
    from .film.probe import FilmProbeError, probe_film
    from .platform import film_api as film_api_mod
    from .platform.db import now_iso

    if path is None:
        print(_film_t(
            zh,
            "找不到片源：既不是本地文件，也不是库里能定位到 rel_path 的视频。",
            "Source not found: neither a local file nor a library video with a usable rel_path.",
        ), file=sys.stderr)
        return EXIT_USAGE

    try:
        profile = probe_film(path)
    except FilmProbeError as exc:
        print(_film_t(zh, f"片源无法解码：{exc}", f"Source cannot be decoded: {exc}"),
              file=sys.stderr)
        return EXIT_RUNTIME

    estimate = film_api_mod.estimate_build(profile.duration_s)
    shots = estimate["shots_range"]
    scenes = estimate["scenes_range"]
    tokens = estimate["tokens_in_range"]
    print(_film_t(
        zh,
        (f"片源 {path} ｜ 实测 {profile.duration_s:.1f}s / {profile.width}x{profile.height} "
         f"@ {profile.fps:.3f}fps"),
        (f"Source {path} | measured {profile.duration_s:.1f}s / {profile.width}x{profile.height} "
         f"@ {profile.fps:.3f}fps"),
    ))
    print(_film_t(
        zh,
        (f"[估算，非实测] 镜头 {shots[0]}–{shots[1]} ｜ 场景 {scenes[0]}–{scenes[1]} ｜ "
         f"每场景 {estimate['card_frames_per_scene']} 帧 ｜ VLM 调用 {scenes[0]}–{scenes[1]} 次 ｜ "
         f"墙钟 {estimate['wall_min_range'][0]}–{estimate['wall_min_range'][1]} 分钟 ｜ "
         f"输入 token {tokens[0]:,}–{tokens[1]:,}"),
        (f"[estimate, not measured] shots {shots[0]}-{shots[1]} | scenes {scenes[0]}-{scenes[1]} | "
         f"{estimate['card_frames_per_scene']} frames/scene | VLM calls {scenes[0]}-{scenes[1]} | "
         f"wall {estimate['wall_min_range'][0]}-{estimate['wall_min_range'][1]} min | "
         f"input tokens {tokens[0]:,}-{tokens[1]:,}"),
    ))
    print(_film_t(
        zh,
        (f"[估算口径] {estimate['basis']}；当前 BUILD 只跑零 token 链路"
         f"（镜头/场景/关键帧），场景卡与幕聚类未接入，实际模型调用 "
         f"{estimate['vlm_calls_actual_this_build']} 次。"),
        (f"[basis] {estimate['basis']}; this BUILD runs the zero-token chain only "
         f"(shots/scenes/keyframes). Scene cards and acts are not wired, so actual model "
         f"calls = {estimate['vlm_calls_actual_this_build']}."),
    ))

    if skip_characters:
        detector = embedder = None
        port_notes = ["cli_no_characters: 按 --no-characters 跳过角色环节"]
    else:
        detector, embedder, port_notes = film_api_mod.build_ports(settings)
    for note in port_notes:
        print(_film_t(zh, f"[端口] {note}", f"[ports] {note}"))

    build_args = film_params.build_params()
    started = time.perf_counter()
    try:
        result = film_api_mod.film_build.run_build(
            db,
            video_id=video_id,
            video_path=path,
            tenant_id=tenant,
            user_id=user,
            frame_root=settings.var_dir / "film",
            adaptive=True,
            detector=detector,
            embedder=embedder,
            **build_args.run_build_kwargs(),
        )
    except film_api_mod.film_build.BuildCancelled as exc:
        # 用户取消不是失败：已完成阶段的行保留，退出码 0（脚本可用 summary.status 判断）
        print(_film_t(
            zh,
            f"已取消（阶段 {exc.stage} 之后生效；已完成阶段的行保留，不回滚）。",
            f"Cancelled at stage {exc.stage}; rows from completed stages are kept.",
        ))
        print("#PANOPTES_SUMMARY " + json.dumps(
            {"cmd": "film build", "video_id": video_id, "status": "cancelled",
             "cancelled_at_stage": exc.stage}, ensure_ascii=False))
        return 0
    except Exception as exc:  # noqa: BLE001 - 失败必须落 failed 并返回非 0
        current = store.get_index(video_id) or {}
        coverage = dict(current.get("coverage_json") or {})
        coverage.update({
            "error": {"type": type(exc).__name__, "message": str(exc)[:300]},
            "source": "cli",
            "finished_at": now_iso(),
        })
        try:
            store.upsert_index(
                index_id=str(current.get("index_id") or film_api_mod.index_id_for(video_id)),
                video_id=video_id,
                fingerprint=str(current.get("fingerprint") or "cli"),
                status="failed",
                coverage=coverage,
                cost=current.get("cost_json") or {},
            )
        except Exception as inner:  # noqa: BLE001 - 落库失败也要说，不掩盖原始错误
            print(_film_t(zh, f"失败状态也没能落库：{inner}", f"Failed to persist failure: {inner}"),
                  file=sys.stderr)
        print(_film_t(zh, f"BUILD 失败：{type(exc).__name__}: {exc}",
                      f"BUILD failed: {type(exc).__name__}: {exc}"), file=sys.stderr)
        return EXIT_RUNTIME

    wall = time.perf_counter() - started
    stages = (result.cost or {}).get("cpu_s") or {}
    print(_film_t(
        zh, "阶段耗时（完成后汇总；run_build 没有实时回调，所以不是逐阶段直播）:",
        "Stage timings (aggregated after completion; run_build has no live callback):"))
    for name, seconds in stages.items():
        print(f"  {name:12s} {float(seconds):8.3f}s")

    coverage = result.coverage or {}
    print(_film_t(zh, "覆盖:", "Coverage:"))
    print("  " + _film_t(
        zh,
        (f"镜头 {coverage.get('shots_total', 0)} ｜ 已归属 {coverage.get('shots_attributed', 0)} ｜ "
         f"未处理 {coverage.get('shots_unprocessed', 0)} ｜ 场景 {coverage.get('scenes_total', 0)}"),
        (f"shots {coverage.get('shots_total', 0)} | attributed {coverage.get('shots_attributed', 0)} | "
         f"unprocessed {coverage.get('shots_unprocessed', 0)} | scenes {coverage.get('scenes_total', 0)}"),
    ))
    print("  " + _film_t(
        zh,
        ("角色 " + str(coverage.get("characters_total", 0))
         + " ｜ 低证据 " + str(coverage.get("characters_low_evidence", 0))),
        ("characters " + str(coverage.get("characters_total", 0))
         + " | low-evidence " + str(coverage.get("characters_low_evidence", 0))),
    ))
    stage_status = coverage.get("stage_status") or {}
    if stage_status:
        print("  stage_status: " + ", ".join(f"{k}={v}" for k, v in stage_status.items()))

    cost = result.cost or {}
    print(_film_t(zh, "成本:", "Cost:"))
    print("  " + _film_t(
        zh,
        (f"token 实测 {(cost.get('token') or {}).get('measured', 0)} ｜ "
         f"估算 {(cost.get('token') or {}).get('estimated', 0)} ｜ 本地 CPU "
         f"{sum(float(v) for v in stages.values()):.3f}s"),
        (f"tokens measured {(cost.get('token') or {}).get('measured', 0)} | "
         f"estimated {(cost.get('token') or {}).get('estimated', 0)} | local CPU "
         f"{sum(float(v) for v in stages.values()):.3f}s"),
    ))
    if cost.get("note"):
        print(_film_t(zh, f"  {cost['note']}（原文，未改写）", f"  {cost['note']}"))

    for note in result.notes or []:
        print(_film_t(zh, f"[说明] {note}", f"[note] {note}"))

    print(_film_t(
        zh,
        f"完成：{wall:.1f}s ｜ index_id={film_api_mod.index_id_for(video_id)} ｜ 角色/卡片未接入的部分见上 stage_status",
        f"Done: {wall:.1f}s | index_id={film_api_mod.index_id_for(video_id)}",
    ))
    summary = {
        "cmd": "film build",
        "video_id": video_id,
        "status": "ready",
        "shots": result.shots,
        "scenes": result.scenes,
        "coverage": coverage,
        "cost": cost,
        "wall_s": round(wall, 3),
        "estimate": estimate,
    }
    print("#PANOPTES_SUMMARY " + json.dumps(summary, ensure_ascii=False))
    return 0


def _film_show(store, video_id: str, *, zh: bool) -> int:
    """只读展示：没有索引就说"没有索引"，不拿 0 冒充结论。"""
    index = store.get_index(video_id)
    if not index:
        print(_film_t(
            zh,
            f"没有索引：视频 {video_id} 还没有跑过 BUILD（这不是「没有场景」，是还没有数据）。",
            f"No index: video {video_id} has not been built yet (this is not “no scenes”; "
            f"there is simply no data yet).",
        ))
        print("#PANOPTES_SUMMARY " + json.dumps(
            {"cmd": "film show", "video_id": video_id, "index": None}, ensure_ascii=False))
        return 0

    coverage = index.get("coverage_json") or {}
    cost = index.get("cost_json") or {}
    scenes = store.list_scenes(video_id)
    characters = store.list_characters(video_id)
    try:
        acts = store.db.query(
            "SELECT segment_id FROM temporal_segments WHERE tenant_id = ? AND user_id = ?"
            " AND video_id = ? AND level = 'act'", (store.tenant_id, store.user_id, str(video_id)))
    except Exception:  # noqa: BLE001 - 表不可用时按 0 幕展示并说明
        acts = []

    print(_film_t(zh, f"索引 {index.get('index_id')} ｜ 状态 {index.get('status')}",
                  f"Index {index.get('index_id')} | status {index.get('status')}"))
    print(_film_t(zh, f"指纹 {index.get('fingerprint')}",
                  f"Fingerprint {index.get('fingerprint')}"))
    print(_film_t(zh, f"更新于 {index.get('updated_at')}",
                  f"Updated {index.get('updated_at')}"))
    print(_film_t(
        zh,
        (f"覆盖：镜头 {coverage.get('shots_total', 0)} / 已归属 {coverage.get('shots_attributed', 0)}"
         f" / 未处理 {coverage.get('shots_unprocessed', 0)}；场景 {coverage.get('scenes_total', 0)}；"
         f"角色 {coverage.get('characters_total', 0)}；幕 {len(acts)}"),
        (f"Coverage: shots {coverage.get('shots_total', 0)} / attributed "
         f"{coverage.get('shots_attributed', 0)} / unprocessed {coverage.get('shots_unprocessed', 0)}; "
         f"scenes {coverage.get('scenes_total', 0)}; characters "
         f"{coverage.get('characters_total', 0)}; acts {len(acts)}"),
    ))
    cards = {k: v for k, v in coverage.items() if str(k).startswith("cards_")}
    if cards:
        print("  card_status: " + ", ".join(f"{k.removeprefix('cards_')}={v}"
                                            for k, v in sorted(cards.items())))
    stages = cost.get("cpu_s") or {}
    print(_film_t(
        zh,
        (f"成本：token 实测 {(cost.get('token') or {}).get('measured', 0)} ｜ 估算 "
         f"{(cost.get('token') or {}).get('estimated', 0)} ｜ 本地 CPU "
         f"{sum(float(v) for v in stages.values()):.3f}s"),
        (f"Cost: tokens measured {(cost.get('token') or {}).get('measured', 0)} | estimated "
         f"{(cost.get('token') or {}).get('estimated', 0)} | local CPU "
         f"{sum(float(v) for v in stages.values()):.3f}s"),
    ))
    print(_film_t(
        zh,
        f"场景 {len(scenes)} 条（卡片状态见上）｜ 角色 {len(characters)} 个",
        f"Scenes {len(scenes)} rows | characters {len(characters)}",
    ))
    summary = {
        "cmd": "film show",
        "video_id": video_id,
        "index": {
            "index_id": index.get("index_id"),
            "status": index.get("status"),
            "fingerprint": index.get("fingerprint"),
        },
        "coverage": coverage,
        "cost": cost,
        "scenes": len(scenes),
        "characters": len(characters),
        "acts": len(acts),
    }
    print("#PANOPTES_SUMMARY " + json.dumps(summary, ensure_ascii=False))
    return 0


def _cmd_long_video(args, *, catalog_factory=None) -> int:
    """043 long-video CLI over the same durable facade used by the API.

    Real stage providers are dependency-injected by the embedding application.  The
    standalone CLI has no hidden model fallback: missing providers fail the named
    stage honestly, while tests can inject deterministic chunk handlers.
    """
    from .catalog.long_video import LongVideoCatalog, LongVideoError
    from .catalog.store import CatalogStore
    from .media.long_video import LongVideoSource, source_fingerprint

    def default_factory(arguments, investigation_id):
        return LongVideoCatalog(
            CatalogStore(arguments.root, video_id=getattr(arguments, "source_id", "") or "long_video"),
            investigation_id=investigation_id,
            tenant_id="cli",
            user_id="cli",
        )

    factory = catalog_factory or default_factory
    command = str(getattr(args, "long_video_cmd", "") or "")
    lang = str(getattr(args, "lang", "zh") or "zh")
    try:
        catalog = factory(args, "inv_cli")
        if command == "build":
            source = LongVideoSource(
                source_id=args.source_id,
                content_hash=args.content_hash,
                duration_s=args.duration_s,
                timebase_id=args.timebase_id,
                timebase_version=args.timebase_version,
                duration_origin=args.duration_origin,
            )
            stages = tuple(dict.fromkeys(
                item.strip() for item in str(args.stages or "").split(",") if item.strip()
            ))
            fp = source_fingerprint(
                source,
                tool_versions={stage: "cli-injected@1" for stage in stages},
            )
            catalog.enqueue(
                source=source,
                fingerprint=fp,
                stages=stages,
                chunk_s=args.chunk_s,
                question_id=args.question_id,
                build_id=args.build_id or None,
            )
            result = catalog.run(args.build_id) if args.build_id else catalog.run(
                catalog.status()["build_id"],
            )
        elif command == "status":
            result = catalog.status(args.build_id)
        elif command == "cancel":
            result = catalog.cancel(args.build_id)
        elif command == "resume":
            result = catalog.resume(args.build_id)
        elif command == "query":
            from .catalog.incremental import IncrementalRequest

            raw = json.loads(Path(args.request_json).read_text(encoding="utf-8"))
            result = catalog.query(
                IncrementalRequest.from_scope(raw),
                build_id=args.build_id or None,
                resume=bool(args.resume),
            )
        else:
            return EXIT_USAGE
    except (LongVideoError, OSError, ValueError, KeyError) as exc:
        code = getattr(exc, "code", "long_video_cli_failed")
        message = {
            "source_hash_mismatch": ("来源 hash 与既有 checkpoint 不符；未覆盖旧目录。", "Source hash differs from the checkpoint; the old catalog was not overwritten."),
            "build_not_found": ("找不到该长任务。", "The long-video BUILD was not found."),
            "revision_conflict": ("长任务修订已变化；请先读取最新状态。", "The BUILD revision changed; read the latest state first."),
        }.get(code, ("长视频目录操作失败。", "The long-video catalog operation failed."))
        print(f"✘ {code}: {message[0 if lang == 'zh' else 1]}", file=sys.stderr)
        return EXIT_USAGE
    if getattr(args, "json", False):
        _print_json(result)
    else:
        status = str(result.get("status") or "unknown")
        print((f"长视频目录状态：{status}" if lang == "zh" else f"Long-video catalog status: {status}"))
        print("#PANOPTES_SUMMARY " + json.dumps(result, ensure_ascii=False, default=str))
    return (
        EXIT_RUNTIME
        if str(result.get("status") or "") in {"failed", "partial", "blocked"}
        else 0
    )


def _cmd_investigate(args) -> int:
    """032 勘查循环入口。

    Phase 2B 之前，运行时内核（`agent/loop/transitions.py` 等）尚未落地，这里
    **明确报"未就绪"并给出缺什么**，而不是偷偷回退到旧的一次性抽帧问答——
    宪法 IX 要求"指不出具体缺失时不得拒绝"，反过来也要求"缺什么就说什么"。
    """
    from .agent.loop import PHASE

    try:
        from .agent.loop.cli_bridge import run_investigation  # 由 Phase 2B 的 T032 提供
    except ImportError:
        print(
            "勘查内核尚未就绪（当前阶段 %s）：缺少 agent/loop/cli_bridge.py。\n"
            "已就位的是：契约（loop/schema.py）、包骨架与预算配置。\n"
            "下一步：T018–T032（状态 / 五转移 / 不变量 / 投影）。\n"
            "Investigation kernel not ready (phase %s): missing agent/loop/cli_bridge.py."
            % (PHASE, PHASE),
            file=sys.stderr,
        )
        return EXIT_NOT_READY

    return int(run_investigation(
        video=args.video,
        question=args.question,
        preset=args.preset,
        ack_estimate=bool(args.ack_estimate),
        print_state=bool(args.print_state),
        trace_json=args.trace_json,
        ports=args.ports,
        max_steps=int(args.max_steps or 0),
    ))


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())

