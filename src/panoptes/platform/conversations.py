"""对话编排（005 原型 S2/S3）。

**这里的"agent"是确定性的编排器，不是又一个付费模型**：它把平台已有的事实
（任务生命周期、阶段进度、观影包事件、测量与处置）组织成对话里的产出卡。
这样做有三个理由：

1. **不臆造**：对话里出现的每个数字都来自任务产物（FR-058），编排器不写"看起来像分析"的话；
2. **不多花钱**：聊天本身不产生模型调用；真正的分析花费仍在任务里，预算可见；
3. **状态只有一份**：产出卡在**读取时**按任务当前状态展开，不在消息里存快照——
   否则任务跑完了、对话里还停在"排队中"，两个界面各说各话。

消息表只存两类：`user`（用户原话与附件）与 `turn`（一次分析回合，`task_id` 指向任务）。
`turn` 在读取时展开为：确认语 + 管线足迹卡 →（完成后）结果语 + 事件卡 + 表格卡。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..agent.assistant import Reply, conversation_history
from . import artifacts, repo
from .config import PlatformSettings
from .db import Database, now_iso
from .security import gen_id

# ---------------------------------------------------------------------------
# 双语文案（服务端生成；与 messages.py 同一纪律：可见字符串必须中英成对）
# ---------------------------------------------------------------------------
TEXT = {
    "ack_analyze": {
        "zh": "已接收视频《{name}》，正在按「{pack}」场景包做全流程分析。管线进度如下：",
        "en": "Video “{name}” received. Running the full pipeline with the “{pack}” pack. Progress:",
    },
    "ack_scan": {
        "zh": "已接收视频《{name}》，正在跑零 token 的扫描分析（P0 体检 + L0 免费信号）。注意：扫描不调用模型，只给候选时刻，不判定事故。进度如下：",
        "en": "Video “{name}” received. Running the zero-token scan (P0 check + L0 free signals). Note: a scan calls no model, only flags candidate moments; it does NOT conclude an accident. Progress:",
    },
    "ack_superpod": {
        "zh": "已接收视频《{name}》，并行分析已入队：L0 免费信号先覆盖全片，片段级粗扫并行执行，只有高价值窗口才调视觉模型。运行详情在「并行分析」页。进度如下：",
        "en": "Video “{name}” received. Parallel analysis is queued: L0 free signals cover the whole clip first, segment scans run in parallel, and only high-value windows call the vision model. Run details live on the Parallel analysis page. Progress:",
    },
    "done_scan": {
        "zh": "扫描完成（零 token，未调用模型）：免费信号只给出候选时刻，不判定事故。要识别碰撞/险情，请把模式切到「全流程（调用模型）」后重新提交——那才会产生事件、证据和报告。",
        "en": "Scan complete (zero token, no model calls): free signals only flag candidate moments and do not conclude an accident. Switch to “Full (model calls)” and submit again to get events, evidence, and a report.",
    },
    "done": {
        "zh": "分析完成：共 {n} 起候选事件（{m} 起证据完整）。证据链如下，可在 AR 工作台查看逐帧与测量曲线。",
        "en": "Analysis complete: {n} candidate event(s), {m} with complete evidence. Open the AR workbench for frames and measurement curves.",
    },
    "done_empty": {
        "zh": "分析完成：本片段未检出达到阈值的候选事件。未检出不等于确认安全——阴性对照与画面遮挡情况见报告「已知局限」。",
        "en": "Analysis complete: no candidate event reached the threshold. “Not detected” is not proof of safety; see Known limitations in the report for control windows and occlusion.",
    },
    "failed": {
        "zh": "分析失败：{reason}。已产生的部分产物保留在任务目录中；可以重试或先只跑扫描分析。",
        "en": "Analysis failed: {reason}. Partial artifacts remain in the task directory; you can retry or run a scan-only pass first.",
    },
    "canceled": {
        "zh": "任务已取消：引擎在阶段边界终止，已产生的部分产物保留在任务目录中。",
        "en": "Canceled: the engine stopped at a stage boundary; partial artifacts remain in the task directory.",
    },
    "queued": {
        "zh": "任务已排队（第 {n} 位），等待执行位。下面的阶段条会随进度实时更新，不需要刷新页面。",
        "en": "Queued at position {n} for a worker slot. The stage bar below updates live; no need to refresh.",
    },
    "running": {
        "zh": "正在执行 {stage}（{done}/{total} 阶段完成，已用 {elapsed}）。阶段条每 2 秒自动更新，不需要刷新页面。",
        "en": "Running {stage} ({done}/{total} stages complete, {elapsed} elapsed). The stage bar updates every 2 seconds; no refresh needed.",
    },
    "finishing": {
        "zh": "引擎正在收尾（{done}/{total} 阶段完成，已用 {elapsed}），产物马上落盘。",
        "en": "Engine is wrapping up ({done}/{total} stages complete, {elapsed} elapsed); artifacts are being written.",
    },
    "progress_intro": {
        "zh": "这个任务的实时状态如下（来自任务进度文件与逐笔调用台账，不是推测）：",
        "en": "Here is the live state of this task (from the progress file and per-call ledger, not a guess):",
    },
    "progress_status": {
        "zh": "当前：{state} · 阶段 {stage} · {done}/{total} 完成 · 已用 {elapsed} · 真实调用 {calls} 次 · 输入 {inp} / 输出 {out} token。",
        "en": "Now: {state} · stage {stage} · {done}/{total} complete · {elapsed} elapsed · {calls} live call(s) · input {inp} / output {out} tokens.",
    },
    "progress_none": {
        "zh": "这个对话里还没有可查询的任务。先上传一段视频，我会创建任务并实时汇报阶段进度。",
        "en": "There is no task to check in this conversation yet. Upload a video and I will create one and report stage progress live.",
    },
    "stub_note": {
        "zh": "⚠️ 这是桩模型生成的演示产物（零 token），不代表真实模型效果，不能作为事故结论。",
        "en": "⚠️ This is a stub-generated demo artifact (zero token), not real model output, and must not be used as an accident conclusion.",
    },
    "state_queued": {"zh": "排队中", "en": "queued"},
    "state_running": {"zh": "运行中", "en": "running"},
    "state_finishing": {"zh": "收尾中", "en": "finishing"},
    "state_succeeded": {"zh": "已完成", "en": "succeeded"},
    "state_failed": {"zh": "失败", "en": "failed"},
    "state_canceled": {"zh": "已取消", "en": "canceled"},
    "need_video": {
        "zh": "我需要一段视频才能开始。请上传视频（或从资料库选取），并在指令里说明要检查什么——例如“检查有没有车辆碰撞”。",
        "en": "I need a video to start. Upload one (or pick from the library) and say what to check — e.g. “look for vehicle collisions”.",
    },
    "chat_no_model": {
        "zh": "当前账号还没有可用的模型配置，所以我还不能回答自由提问。请先在「模型与接入」添加并测试一个模型；如果只是要分析视频，也可以直接上传——扫描模式不需要调用模型。",
        "en": "No usable model is configured for this account yet, so I cannot answer free-form questions. Add and test a model in “Models & Access” first; to analyze a video, you can also upload it directly — scan mode does not call a model.",
    },
    "chat_failed": {
        "zh": "模型调用失败，暂时无法回答：{reason}。这不是分析结论，也没有创建任务；请检查模型配置后重试。",
        "en": "The model call failed, so I cannot answer right now: {reason}. This is not an analysis result and no task was created; check the model configuration and try again.",
    },
    "context_summary": {
        "zh": "当前任务共 {n} 起候选事件（{m} 起证据完整）。你可以让我打开 AR 工作台、查看报告，或对某起事件做处置。",
        "en": "This task has {n} candidate event(s), {m} with complete evidence. I can open the AR workbench, the report, or record a disposition.",
    },
    "context_export": {
        "zh": "证据包已准备：包含观影包、报告、事件 JSON、关键帧与 AR 标注视频（存在的产物才会打包）。",
        "en": "Evidence bundle ready: package, report, events JSON, key frames and the AR-annotated video (only artifacts that exist are included).",
    },
    "context_review": {
        "zh": "要登记哪种处置结论？处置会写入审计（操作者与时间可追溯），不会覆盖原始分析结果。",
        "en": "Which disposition should I record? It is audited with operator and time; the original analysis is never overwritten.",
    },
    "disposition_done": {
        "zh": "已登记：{label}。操作者与时间已写入审计；原始分析结果未被修改。",
        "en": "Recorded: {label}. Operator and time were written to the audit log; the original analysis is unchanged.",
    },
    "ack_stats": {
        "zh": "已收到《{name}》：将执行交通流统计（确定性逐车台账 + HUD 标注视频，零大模型调用，场景包 {pack}）。",
        "en": "Received {name}: running traffic-flow statistics (deterministic per-vehicle ledger + stats HUD video, zero LLM calls, pack {pack}).",
    },
    "stats.recipe.done": {
        "zh": "统计完成：共 {count} 辆（{by_class}），其中 {stopped} 辆停车 ≥{min_stop_s}s。报告：{report_url}；标注视频：{video_url}",
        "en": "Statistics done: {count} vehicles ({by_class}), {stopped} stopped ≥{min_stop_s}s. Report: {report_url}; annotated video: {video_url}",
    },
    "stats.class.car": {"zh": "汽车", "en": "car"},
    "stats.class.bus": {"zh": "公交", "en": "bus"},
    "stats.class.truck": {"zh": "卡车", "en": "truck"},
    "stats.class.motorcycle": {"zh": "摩托车", "en": "motorcycle"},
    "stats.class.bicycle": {"zh": "自行车", "en": "bicycle"},
    "ack_zone": {
        "zh": "已收到《{name}》：将执行区域闯入监测（确定性区域判定 + 滞留事件时间线{zone_note}，场景包 {pack}）。",
        "en": "Received {name}: running zone intrusion monitoring (deterministic zone containment + event timeline{zone_note}, pack {pack}).",
    },
    "zone.recipe.done": {
        "zh": "监测完成：闯入事件 {events} 起（高风险 {train_risk}、疑似 {train_suspect}），最长滞留 {max_dwell}s。报告：{report_url}；标注视频：{video_url}",
        "en": "Monitoring done: {events} intrusion event(s) ({train_risk} high risk, {train_suspect} suspected), longest dwell {max_dwell}s. Report: {report_url}; annotated video: {video_url}",
    },
    "zone.ack.zone_default": {
        "zh": "；未提供区域，将使用包默认示例区域",
        "en": "; no zone provided, the pack default example zone will be used",
    },
}


DISPOSITION_LABELS = {
    "review": {"zh": "建议人工复核", "en": "Human review requested"},
    "false_positive": {"zh": "误报", "en": "False positive"},
    "reviewed": {"zh": "已复核", "en": "Reviewed"},
}

#: 事件处置动作白名单（服务端校验，前端不自造）
DISPOSITION_ACTIONS = tuple(DISPOSITION_LABELS)

#: 产出卡的静态标签（前端也有同一份字典，服务端给出可直接渲染的双语）
TABLE_COLUMNS = [
    {"key": "name", "label_zh": "事件", "label_en": "Event", "align": "left", "sort": "text"},
    {"key": "window", "label_zh": "时间窗", "label_en": "Window", "align": "left", "sort": "text"},
    {"key": "severity", "label_zh": "严重度", "label_en": "Severity", "align": "left", "sort": "text"},
    {"key": "confidence", "label_zh": "置信度", "label_en": "Confidence", "align": "right", "sort": "number"},
    {"key": "action", "label_zh": "建议处置", "label_en": "Suggested action", "align": "left", "sort": "text"},
]


def t(key: str, lang: str, **kw: Any) -> str:
    pair = TEXT.get(key, {})
    text = pair.get("en" if lang == "en" else "zh", "")
    try:
        return text.format(**kw)
    except (KeyError, ValueError):
        return text


def pair(key: str, **kw: Any) -> dict:
    return {"zh": t(key, "zh", **kw), "en": t(key, "en", **kw)}


def _fmt_time(seconds: float | None) -> str:
    if seconds is None:
        return "—"
    s = max(0.0, float(seconds))
    return f"{int(s // 60):02d}:{s % 60:05.2f}"


def _window(ev: dict) -> str:
    a, b = ev.get("t_start"), ev.get("t_end")
    if a is None:
        return "—"
    return _fmt_time(a) if b is None or b == a else f"{_fmt_time(a)}–{_fmt_time(b)}"


def _elapsed_text(seconds: float | None) -> str:
    """墙钟耗时的短格式；没有开始时间就说"—"，不猜。"""
    if seconds is None:
        return "—"
    total = max(0, int(round(float(seconds))))
    if total < 60:
        return f"{total}s"
    return f"{total // 60}m {total % 60:02d}s"


def _stage_text(stage: str) -> str:
    if stage == "P3P4":
        return "P3/P4"
    return stage or "—"


def _status_text(status: str, lang: str) -> str:
    key = f"state_{status}"
    if key in TEXT:
        return t(key, lang)
    return status or "—"


def _progress_line(task: dict, pipeline: dict, lang: str) -> str:
    """一句可核对的进度事实：阶段、完成数、墙钟耗时、真实调用与 token。"""
    stages = pipeline.get("stages") or []
    done = sum(1 for s in stages if s.get("state") in ("done", "skipped"))
    cost = pipeline.get("cost") or {}
    if pipeline.get("stage"):
        stage = _stage_text(pipeline.get("stage", ""))
    elif task.get("status") == "running":
        stage = t("state_finishing", lang)
    else:
        stage = "—"
    return t(
        "progress_status", lang,
        state=_status_text(task.get("status", ""), lang),
        stage=stage,
        done=done, total=len(stages),
        elapsed=_elapsed_text(pipeline.get("elapsed_s")),
        calls=cost.get("calls", 0),
        inp=cost.get("input_tokens", 0),
        out=cost.get("output_tokens", 0),
    )


_PROGRESS_WORDS = (
    "进度", "进展", "跑到", "咋样", "怎么样", "状态", "在跑", "还要多久",
    "好了吗", "完成了", "status", "progress", "how's it going", "how is it going",
    "how long", "still running",
)


def _asks_progress(text: str) -> bool:
    lowered = (text or "").lower()
    return any(word in lowered for word in _PROGRESS_WORDS)


_RESULT_WORDS = (
    "结果", "总结", "报告", "结论", "发现", "摘要", "汇总",
    "result", "summary", "report", "finding", "conclusion",
)

_VIDEO_WORDS = (
    "视频", "监控", "画面", "录像", "片段", "clip", "video", "footage",
)
_ACTION_WORDS = (
    "分析", "检查", "检测", "识别", "看一下", "看看", "查一下", "找一下",
    "analyz", "check", "detect", "inspect", "find", "look for",
)
#: 通用知识/联网检索意图：即使句子里有“视频/分析”，也不该弹“上传视频”卡。
_EXTERNAL_WORDS = (
    "搜索", "搜一下", "搜一搜", "查资料", "新闻", "最新进展", "趋势", "研究", "论文",
    "什么是", "介绍一下", "官网", "维基", "百度百科",
    "search", "news", "latest", "trend", "research", "what is", "wikipedia",
)


def _asks_results(text: str) -> bool:
    lowered = (text or "").lower()
    return any(word in lowered for word in _RESULT_WORDS)


def _looks_like_analysis_intent(text: str) -> bool:
    """是否在**要求分析一段具体视频**（而不是在聊“分析”这个概念）。

    必须同时出现“视频对象”和“动作”，否则“你最喜欢的分析场景是什么”也会弹上传卡——
    这正是首版把闲聊又变成催上传的原因。
    """
    lowered = (text or "").lower()
    if any(word in lowered for word in _EXTERNAL_WORDS):
        return False
    return (any(word in lowered for word in _VIDEO_WORDS)
            and any(word in lowered for word in _ACTION_WORDS))


def _ask_card() -> dict:
    return {
        "type": "ask",
        "question_zh": "先从哪一步开始？",
        "question_en": "Where should we start?",
        "options": [
            {"id": "upload_video", "label_zh": "上传视频", "label_en": "Upload a video"},
            {"id": "browse_library", "label_zh": "从资料库选择", "label_en": "Pick from library"},
        ],
    }


def _task_facts(task: dict, pipeline: dict, events: list[dict], lang: str) -> str:
    """把任务事实压成一段可注入提示的纯文本（**只允许模型引用这里出现的数字**）。"""
    stages = pipeline.get("stages") or []
    done = sum(1 for s in stages if s.get("state") in ("done", "skipped"))
    cost = pipeline.get("cost") or {}
    lines = [
        f"task_id: {task.get('id', '')}",
        f"status: {_status_text(task.get('status', ''), 'en' if lang == 'en' else 'zh')}",
        f"stage: {_stage_text(pipeline.get('stage', '')) if pipeline.get('stage') else '—'}",
        f"progress: {done}/{len(stages)}",
        (f"model calls: {cost.get('calls', 0)}; input tokens: {cost.get('input_tokens', 0)}; "
         f"output tokens: {cost.get('output_tokens', 0)}"),
        f"events: {len(events)} total; "
        f"{sum(1 for e in events if e.get('evidence_complete'))} with complete evidence",
    ]
    for ev in events[:6]:
        name = ev.get("name_en") if lang == "en" else ev.get("name_zh")
        lines.append(
            f"- {name or ev.get('name_zh') or ev.get('name_en') or 'event'}"
            f" | window: {ev.get('window') or '—'}"
            f" | severity: {ev.get('severity') or '—'}"
            f" | confidence: {ev.get('confidence') if ev.get('confidence') is not None else '—'}"
            f" | evidence_complete: {'yes' if ev.get('evidence_complete') else 'no'}"
            f" | state: {ev.get('state') or '—'}"
        )
        rationale = str(ev.get("rationale") or "").strip()
        if rationale:
            lines.append(f"  rationale: {rationale[:400]}")
        guidance = str(ev.get("guidance_zh" if lang == "zh" else "guidance_en") or "").strip()
        if guidance:
            lines.append(f"  guidance: {guidance[:300]}")
    return "\n".join(lines)


def _chat_message(reply, lang: str, cards: list[dict] | None = None) -> dict:
    """把 `assistant.Reply` 落成一条普通 assistant 消息（带模型/用量元信息）。"""
    return {
        "id": gen_id("m_"),
        "role": "assistant", "kind": "reply",
        "created_at": now_iso(),
        "text": reply.text,
        "payload": {"chat": reply.meta(), "cards": cards or []},
    }


def _used_any(reply, names: set[str]) -> bool:
    """这次回复是否真的调用了指定工具（用于"进度/结果必须查工具"的守卫）。"""
    return any(str(t.get("tool") or "") in names
               for t in (getattr(reply, "tool_trace", None) or []))


def _try_chat(chat, *, text: str, history: list[dict], task_facts: str):
    """调用自由对话；任何异常都收敛为一条可展示的失败，不把 500 抛给用户。"""
    if not chat:
        return None
    try:
        return chat(text=text, history=history, task_facts=task_facts)
    except Exception as exc:  # 网络之外的意外（配置/历史读取）也要如实失败
        from ..llm.credentials import redact

        return Reply(ok=False, reason="failed", error=redact(str(exc))[:200])


# ---------------------------------------------------------------------------
# 任务事实 → 产出卡
# ---------------------------------------------------------------------------
def _task_and_package(db: Database, settings: PlatformSettings, task_id: str,
                      tenant_id: str, user_id: str = "") -> tuple[dict | None, dict | None, Path | None]:
    sql = "SELECT * FROM tasks WHERE id = ? AND tenant_id = ? AND deleted_at IS NULL"
    params: list[str] = [task_id, tenant_id]
    if user_id:
        # 会话上下文里的 task_id 来自客户端；同租户成员也不能借此读到别人的任务事实。
        sql += " AND user_id = ?"
        params.append(user_id)
    task = db.one(sql, tuple(params))
    if not task:
        return None, None, None
    task = dict(task)
    run_dir = artifacts.find_package(settings.runs_dir / task_id)[0]
    pkg = artifacts._read_json(run_dir / "player_package.json") if run_dir else None
    return task, pkg, run_dir


def _fill_durations(stages: list[dict], progress: dict) -> list[dict]:
    """产物里缺的阶段耗时，用进度文件的起止时间补齐（不估算、只取已观测值）。"""
    started = progress.get("stage_started") or {}
    ended = progress.get("stage_ended") or {}
    for item in stages:
        if item.get("duration_s") is not None:
            continue
        key = item.get("key")
        source = "P3P4" if key in ("P3", "P4") else key
        t0, t1 = started.get(source), ended.get(source)
        if t0 is not None and t1 is not None:
            try:
                item["duration_s"] = round(float(t1) - float(t0), 3)
            except (TypeError, ValueError):
                pass
    return stages


def _scan_stages(progress: dict, pkg: dict | None) -> list[dict]:
    """扫描只有两步：P0 媒体体检 + L0 全片逐帧免费信号。

    以前扫描任务也画 P0–P6 七步，P2–P6 永远 pending，用户会以为模型在跑但没结果。
    这里返回真实的两步，并把 L0 的"逐帧、全片 100%、零 token"写进描述。
    """
    raw = progress.get("stages") or {}
    notes = progress.get("stage_notes") or {}
    layers = (pkg or {}).get("layers") or {}
    out: list[dict] = []
    for key in ("P0", "L0"):
        state = raw.get(key)
        if key == "P0" and not state and pkg and pkg.get("video"):
            state = "done"
        if key == "L0" and not state and layers.get("l0", {}).get("state") == "measured":
            state = "done"
        started_ts = (progress.get("stage_started") or {}).get(key)
        ended_ts = (progress.get("stage_ended") or {}).get(key)
        duration = None
        if started_ts is not None and ended_ts is not None:
            try:
                duration = round(float(ended_ts) - float(started_ts), 3)
            except (TypeError, ValueError):
                duration = None
        out.append({
            "key": key,
            "state": state or "pending",
            "duration_s": duration,
            "parallel": False,
            "note": notes.get(key) or ("逐帧帧差 · 全片 100% · 零 token" if key == "L0" else ""),
        })
    return out


def pipeline_card(db: Database, settings: PlatformSettings, task: dict, lang: str) -> dict:
    """阶段事实 + 实时用量：**有产物以产物为准，没产物才用进度文件**。

    运行中 `tasks` 行的 token/calls 还是 0（入库在任务结束后），所以这里从引擎逐笔台账
    读取实时值；用户看到的是"真的在跑、跑到哪、已经花了多少"，而不是一个静止的空阶段条。
    """
    progress = artifacts.progress_of(task, settings.progress_dir)
    run_root = settings.runs_dir / task["id"]
    found_dir = artifacts.find_package(run_root)[0]
    # 运行中还没有 player_package.json，但台账已经写在 run_root 下；不能因为"没产物"
    # 就把实时 token 用量一起丢掉。
    run_dir = found_dir or (run_root if run_root.is_dir() else None)
    pkg = artifacts._read_json(run_dir / "player_package.json") if run_dir else None
    mode = task.get("mode", "scan")
    if mode == "scan":
        ordered = _scan_stages(progress, pkg)
    elif artifacts.is_flow_mode(mode):
        # 统计/监测型任务：阶段真值来自进度 JSONL（scan→ledger→crops→report→hud）。
        # 以前这里落到 P0–P6 分支，对话卡上永远显示"七步待执行"，与任务"完成"自相矛盾。
        flow = artifacts.flow_stages(mode, progress)
        ordered = [{"key": k, **flow[k]} for k in artifacts.flow_order(mode)]
    else:
        if pkg:
            stages = artifacts.derive_stages(pkg, artifacts._read_json(run_dir / "run_log.json"))
        else:
            stages = artifacts.progress_to_stages(progress.get("stages") or {}, progress)
        ordered = [{"key": k, **stages.get(k, {"state": "pending", "duration_s": None})}
                   for k in ("P0", "P1", "P2", "P3", "P4", "P5", "P6")]
        ordered = _fill_durations(ordered, progress)
    done = sum(1 for s in ordered if s.get("state") in ("done", "skipped"))
    usage = artifacts.task_usage(task, run_dir)
    queue_position = repo.queued_before(db, task["tenant_id"], task["id"]) if task["status"] == "queued" else 0
    plan = (pkg or {}).get("plan") or progress.get("plan") or {}
    report_langs = artifacts.report_langs(run_dir) if run_dir else []
    report_lang = str((pkg or {}).get("lang") or task.get("lang") or "zh")
    if not report_langs and artifacts.report_available(run_dir):
        report_langs = [report_lang]
    return {
        "type": "pipeline",
        "task_id": task["id"],
        "status": task["status"],
        "mode": mode,
        "stub_generated": bool((pkg or {}).get("stub_generated")),
        "stages": ordered,
        "percent": round(100 * done / max(1, len(ordered))),
        "stage": progress.get("stage", "") if not pkg else "",
        "stage_note": progress.get("note", ""),
        "elapsed_s": artifacts.elapsed_seconds(task),
        "updated_ts": progress.get("updated_ts"),
        "queue_position": queue_position,
        "plan": plan,
        "pipeline": progress.get("pipeline") or {},
        "stage_usage": artifacts.stage_usage(run_dir),
        "spikes": len((pkg or {}).get("spikes") or []),
        "windows": len((pkg or {}).get("windows") or []),
        "cost": {"calls": usage.get("calls", 0), "cached": usage.get("cached"),
                 "input_tokens": usage.get("input_tokens", 0),
                 "output_tokens": usage.get("output_tokens", 0),
                 "calls_budget": (pkg or {}).get("budget", {}).get("calls_budget", 0)},
        "model": {"source": task.get("model_source", ""), "label": task.get("model_label", "")},
        "text_lang": (pkg or {}).get("lang", task.get("lang", "")),
        "report_ready": bool(report_langs),
        "report_langs": report_langs,
        "report_lang": report_lang,
        "report_href": f"report.html?id={task['id']}",
        "workbench_href": f"analysis.html?id={task['id']}",
        "href": f"analysis.html?id={task['id']}",
    }


def _event_action(ev: dict, disposition: dict | None) -> dict:
    if disposition:
        action = disposition.get("action", "")
        return {
            "zh": DISPOSITION_LABELS.get(action, {}).get("zh", action),
            "en": DISPOSITION_LABELS.get(action, {}).get("en", action),
            "done": True,
        }
    state = ev.get("state", "")
    evidence = ev.get("evidence") or {}
    frames = evidence.get("frames") or []
    measurement = evidence.get("measurement") or {}
    if not frames and not measurement:
        return {"zh": "证据不齐 · 待补帧", "en": "Evidence incomplete · need frames", "done": False}
    if state == "suspected" or ev.get("human_review"):
        return {"zh": "建议人工复核", "en": "Human review recommended", "done": False}
    return {"zh": "查看证据", "en": "Review evidence", "done": False}


def event_cards(db: Database, settings: PlatformSettings, task: dict, pkg: dict, lang: str) -> list[dict]:
    dispositions = {d["event_id"]: d for d in repo.list_dispositions(db, task["tenant_id"], task["id"])}
    reportable = set(pkg.get("reportable_event_ids") or [])
    non_reportable = set(pkg.get("non_reportable_event_ids") or [])
    text_lang = pkg.get("lang", "")
    out = []
    for ev in pkg.get("events") or []:
        evidence = ev.get("evidence") or {}
        frames = [f for f in (evidence.get("frames") or []) if isinstance(f, str)]
        measurement = evidence.get("measurement") or {}
        complete = bool(frames and measurement) or bool(ev.get("reached_level") in ("L4", "L3b"))
        eid = ev.get("event_id", "")
        disp = dispositions.get(eid)
        action = _event_action(ev, disp)
        out.append({
            "type": "event",
            "task_id": task["id"],
            "event_id": eid,
            "name_zh": ev.get("name_zh") or ev.get("type", ""),
            "name_en": ev.get("name_en") or ev.get("type", ""),
            "category_zh": ev.get("category_zh", ""),
            "category_en": ev.get("category_en", ""),
            "category_code": ev.get("category_code", ""),
            "severity": ev.get("severity", ""),
            "label": ev.get("label", ""),
            "t_start": ev.get("t_start"),
            "t_end": ev.get("t_end"),
            "t_contact_est": ev.get("t_contact_est"),
            "window": _window(ev),
            "confidence": ev.get("confidence"),
            "state": ev.get("state", ""),
            "text_lang": text_lang,
            "rationale": ev.get("rationale", ""),
            "guidance_zh": ev.get("guidance_zh", ""),
            "guidance_en": ev.get("guidance_en", ""),
            "limitations": ev.get("limitations") or [],
            "entities": [{"role": e.get("role", ""), "desc": e.get("desc", "")}
                         for e in (ev.get("entities") or [])],
            "frames": frames[:8],
            "measurement": {
                "method": measurement.get("method", ""),
                "verdict": measurement.get("verdict", ""),
                "gap_px_end": measurement.get("gap_px_end"),
                "confidence": measurement.get("confidence"),
            } if measurement else None,
            "evidence_complete": complete,
            "suspected": ev.get("state") == "suspected",
            "reportable": eid in reportable,
            "non_reportable": eid in non_reportable,
            "action": action,
            "disposition": disp,
            "href": f"analysis.html?id={task['id']}&event={eid}",
        })
    return out


def table_card(db: Database, settings: PlatformSettings, task: dict, pkg: dict, lang: str) -> dict | None:
    events = event_cards(db, settings, task, pkg, lang)
    if not events:
        return None
    rows = []
    for ev in events:
        rows.append({
            "event_id": ev["event_id"],
            "name_zh": ev["name_zh"],
            "name_en": ev["name_en"],
            "window": ev["window"],
            "severity": ev["severity"],
            "confidence": ev["confidence"],
            "action_zh": ev["action"]["zh"],
            "action_en": ev["action"]["en"],
            "href": ev["href"],
        })
    return {
        "type": "table",
        "task_id": task["id"],
        "title_zh": "候选事件对比",
        "title_en": "Candidate events",
        "columns": TABLE_COLUMNS,
        "rows": rows,
        "sample": bool(pkg.get("stub_generated")),
        "text_lang": pkg.get("lang", ""),
    }


def report_card(task: dict, pkg: dict | None, run_dir: Path | None) -> dict | None:
    """分析完成后的报告入口卡。

    只有**真实存在的报告产物**才发这张卡：扫描任务没有六章报告，失败/运行中也没有，
    不能用一个按钮把用户带到空页面。报告语言取产物语言（提交时已由指令决定）。
    """
    if task.get("mode") == "scan" or not pkg:
        return None
    if not artifacts.report_available(run_dir):
        return None
    report_lang = str(pkg.get("lang") or task.get("lang") or "zh")
    report_langs = artifacts.report_langs(run_dir) or [report_lang]
    return {
        "type": "report",
        "task_id": task["id"],
        "mode": task.get("mode", ""),
        "report_langs": report_langs,
        "report_lang": report_lang,
        "text_lang": report_lang,
        "href": f"report.html?id={task['id']}",
        "workbench_href": f"analysis.html?id={task['id']}",
        "export_href": f"/api/tasks/{task['id']}/export/evidence",
    }


def turn_messages(db: Database, settings: PlatformSettings, turn: dict, lang: str) -> list[dict]:
    """把一条 `turn` 消息展开成对话里的 assistant 消息序列（读取时展开）。"""
    task, pkg, _run_dir = _task_and_package(
        db, settings, turn["task_id"], turn["tenant_id"], turn.get("user_id", ""))
    if not task:
        missing = {"zh": "这次分析的任务记录已不存在（可能已从历史记录中删除）。",
                   "en": "The task for this turn no longer exists (it may have been deleted from History)."}
        return [{
            "id": f"{turn['id']}:missing", "role": "assistant", "kind": "text",
            "created_at": turn["created_at"], "text": missing.get(lang, missing["zh"]),
            "payload": {"i18n": missing},
        }]
    mode = task["mode"]
    pack = task["pack"]
    video_name = (turn.get("payload") or {}).get("video_name") or task["id"]
    zone_note = (turn.get("payload") or {}).get("zone_note") or ""
    ack_key = ("ack_stats" if mode == "statistics"
               else "ack_zone" if mode == "monitoring"
               else "ack_superpod" if mode == "superpod"
               else "ack_analyze" if mode == "analyze" else "ack_scan")
    if mode == "monitoring":
        ack_text = t("ack_zone", lang, name=video_name, pack=pack, zone_note=zone_note)
        ack_i18n = pair("ack_zone", name=video_name, pack=pack, zone_note=zone_note)
    else:
        ack_text = t(ack_key, lang, name=video_name, pack=pack)
        ack_i18n = pair(ack_key, name=video_name, pack=pack)
    pipeline = pipeline_card(db, settings, task, lang)

    out = [{
        "id": f"{turn['id']}:ack",
        "role": "assistant",
        "kind": "turn-ack",
        "created_at": turn["created_at"],
        "text": ack_text,
        "payload": {"i18n": ack_i18n, "cards": [pipeline]},
    }]
    turn_payload = turn.get("payload") or {}
    if mode == "superpod" and turn_payload.get("run_id"):
        # 016：spr_* 不是深度推理 run；前端据此渲染「打开并行分析」直链，
        # 不套推理工作台/AR HUD。
        out[0]["payload"]["mode"] = "superpod"
        out[0]["payload"]["run_id"] = turn_payload["run_id"]

    status = task["status"]
    if status == "failed":
        out.append({
            "id": f"{turn['id']}:result",
            "role": "assistant", "kind": "turn-result", "created_at": turn["created_at"],
            "text": t("failed", lang, reason=task.get("error") or "—"),
            "payload": {"i18n": pair("failed", reason=task.get("error") or "—")},
        })
        return out

    if status != "succeeded" or not pkg:
        done = sum(1 for s in pipeline["stages"] if s.get("state") in ("done", "skipped"))
        if status == "running" and mode in ("statistics", "monitoring"):
            # 013/014：确定性任务运行中同样保留 ack 口径声明（进度由 pipeline 卡承载）。
            # 2026-10-25 实测竞态：submit 先于 turn 落库，任务快启就会命中 running 分支，
            # 把“区域闯入监测”ack 顶成“引擎正在收尾（0/7…）”，同一操作两次端到端文案不一致。
            pass
        elif status == "running":
            stage_key = pipeline.get("stage", "")
            if not stage_key or done >= len(pipeline["stages"]):
                text_key = "finishing"
                stage_text = ""
            else:
                text_key = "running"
                stage_text = _stage_text(stage_key)
            out[0]["text"] = t(text_key, lang, stage=stage_text,
                               done=done, total=len(pipeline["stages"]),
                               elapsed=_elapsed_text(pipeline.get("elapsed_s")))
            out[0]["payload"]["i18n"] = pair(
                text_key, stage=stage_text,
                done=done, total=len(pipeline["stages"]),
                elapsed=_elapsed_text(pipeline.get("elapsed_s")))
        elif status == "queued" and mode not in ("statistics", "monitoring"):
            # 013/014：确定性任务排队时保留 ack 口径声明（不替换成通用排队文案）
            out[0]["text"] = t("queued", lang, n=pipeline.get("queue_position") or 1)
            out[0]["payload"]["i18n"] = pair("queued", n=pipeline.get("queue_position") or 1)
        elif status == "canceled":
            out[0]["text"] = t("canceled", lang)
            out[0]["payload"]["i18n"] = pair("canceled")
        return out

    if mode == "statistics":
        # 013：统计任务完成回统计摘要（不套"事件完成/未检出事件"措辞）
        from pathlib import Path as _Path

        from .artifacts import _read_json

        run_log = _read_json(_Path(_run_dir) / "run_log.json") if _run_dir else None
        s = (run_log or {}).get("summary") or {}
        by_class = " / ".join(
            f"{t(f'stats.class.{k}', lang)} {v}"
            for k, v in (s.get("by_class") or {}).items())
        text = t("stats.recipe.done", lang, count=s.get("vehicle_count", 0),
                 by_class=by_class or "—", stopped=s.get("stopped_count", 0),
                 min_stop_s=s.get("min_stop_s", 3),
                 report_url=f"/api/tasks/{task['id']}/artifact/report.md",
                 video_url=f"/api/media/{task['id']}/artifact/video_annotated.mp4")
        report = report_card(task, pkg, _run_dir)
        out.append({
            "id": f"{turn['id']}:result", "role": "assistant", "kind": "turn-result",
            "created_at": turn["created_at"], "text": text,
            "payload": {"i18n": {"zh": text, "en": text},
                        "cards": [report] if report else []},
        })
        return out

    if mode == "monitoring":
        # 014：监测任务完成回事件时间线摘要（不套"统计/事件检出"措辞）
        from pathlib import Path as _Path

        from .artifacts import _read_json

        run_log = _read_json(_Path(_run_dir) / "run_log.json") if _run_dir else None
        s = (run_log or {}).get("summary") or {}
        text = t("zone.recipe.done", lang, events=s.get("events", 0),
                 train_risk=s.get("train_risk", 0), train_suspect=s.get("train_suspect", 0),
                 max_dwell=s.get("max_dwell_s", 0),
                 report_url=f"/api/tasks/{task['id']}/artifact/report.md",
                 video_url=f"/api/media/{task['id']}/artifact/video_annotated.mp4")
        report = report_card(task, pkg, _run_dir)
        out.append({
            "id": f"{turn['id']}:result", "role": "assistant", "kind": "turn-result",
            "created_at": turn["created_at"], "text": text,
            "payload": {"i18n": {"zh": text, "en": text},
                        "cards": [report] if report else []},
        })
        return out

    if mode == "scan":
        report = report_card(task, pkg, _run_dir)
        out.append({
            "id": f"{turn['id']}:result",
            "role": "assistant", "kind": "turn-result", "created_at": turn["created_at"],
            "text": t("done_scan", lang),
            "payload": {"i18n": pair("done_scan"), "cards": [report] if report else []},
        })
        return out

    events = event_cards(db, settings, task, pkg, lang)
    complete = sum(1 for e in events if e["evidence_complete"])
    if events:
        text = t("done", lang, n=len(events), m=complete)
        i18n = pair("done", n=len(events), m=complete)
    else:
        text = t("done_empty", lang)
        i18n = pair("done_empty")
    if pkg.get("stub_generated"):
        text = f"{text} {t('stub_note', lang)}"
        i18n = {
            "zh": f"{i18n['zh']} {t('stub_note', 'zh')}",
            "en": f"{i18n['en']} {t('stub_note', 'en')}",
        }
    report = report_card(task, pkg, _run_dir)
    cards: list[dict] = ([report] if report else []) + list(events)
    table = table_card(db, settings, task, pkg, lang)
    if table:
        cards.append(table)
    out.append({
        "id": f"{turn['id']}:result",
        "role": "assistant", "kind": "turn-result", "created_at": turn["created_at"],
        "text": text, "payload": {"i18n": i18n, "cards": cards},
    })
    return out


def expand_messages(db: Database, settings: PlatformSettings, messages: list[dict], lang: str) -> list[dict]:
    """把历史消息展开成前端可直接渲染的形状（`turn` → 多条 assistant 消息）。"""
    out: list[dict] = []
    for m in messages:
        if m.get("kind") == "turn":
            out.extend(turn_messages(db, settings, m, lang))
        else:
            payload = m.get("payload") or {}
            if isinstance(payload.get("cards"), list):
                # 历史数据里可能存过 null 卡（旧版 table_card 的返回值）；读取时清掉。
                # 管线卡是**任务事实的快照**，读取时按当前任务重新展开——否则扫描任务会
                # 永远停在旧的 P0–P6 七步/旧状态，和新的 P0+L0 口径打架。
                cards = []
                for c in payload["cards"]:
                    if not isinstance(c, dict):
                        continue
                    if c.get("type") == "pipeline" and c.get("task_id"):
                        task = db.one(
                            "SELECT * FROM tasks WHERE id = ? AND tenant_id = ? AND deleted_at IS NULL",
                            (c["task_id"], m.get("tenant_id", "")),
                        )
                        if task:
                            cards.append(pipeline_card(db, settings, dict(task), lang))
                        # 任务已删除：不再展示它的管线快照，避免“历史里删了、对话里还活着”
                        continue
                    cards.append(c)
                payload = {**payload, "cards": cards}
            out.append({
                "id": m["id"], "role": m["role"], "kind": m.get("kind", "text"),
                "created_at": m["created_at"], "text": m.get("text", ""),
                "task_id": m.get("task_id", ""),
                "payload": payload,
            })
    return out


# ---------------------------------------------------------------------------
# 无附件消息：确定性回复（不调用模型）
# ---------------------------------------------------------------------------
def reply_without_task(db: Database, settings: PlatformSettings, text: str,
                       tenant_id: str, context: dict, lang: str,
                       conversation_id: str = "", current_message_id: str = "",
                       chat=None, user_id: str = "") -> list[dict]:
    """没有新视频时，基于当前视图上下文回答。

    分工：
    - **确定性动作**（进度 / 导出 / 处置 / 任务摘要）不走进模型：这些是平台事实与写操作，
      模型既不该改写数字，也不该替用户做处置；
    - **自由提问 / 闲聊**才走 `chat`（由 `assistant.answer` 提供），并注入任务事实；
    - 模型不可用或调用失败时如实说明，并回退到确定性的上传引导；绝不假装开始分析。

    进度查询必须先于"有没有产物"判断：任务运行中还没有 `player_package.json`，
    但用户问"跑到哪了"时，回复必须是进度事实，而不是"请先上传视频"。
    """
    task_id = str((context or {}).get("task_id") or "")
    lowered = (text or "").lower()
    progress_query = _asks_progress(text)
    history = (conversation_history(db, conversation_id, before_id=current_message_id)
               if conversation_id and chat else [])

    if task_id:
        task, pkg, run_dir = _task_and_package(db, settings, task_id, tenant_id, user_id)
        if task:
            pipeline = pipeline_card(db, settings, task, lang)
            events = event_cards(db, settings, task, pkg, lang) if pkg else []
            complete = sum(1 for e in events if e["evidence_complete"])
            facts = _task_facts(task, pipeline, events, lang) if chat else ""

            if progress_query or not pkg:
                cards: list[dict] = [pipeline]
                table = table_card(db, settings, task, pkg, lang) if pkg else None
                if table:
                    cards.append(table)
                # 进度问题也交给 agent：它必须调用 get_task_status 才能回答；
                # 没调用工具或运行失败时，退回确定性进度卡（数字仍然只来自任务事实）。
                reply = _try_chat(chat, text=text, history=history, task_facts=facts)
                if reply and reply.ok and _used_any(reply, {"get_task_status", "get_task_events"}):
                    return [_chat_message(reply, lang, cards=cards)]
                i18n = {
                    "zh": f"{t('progress_intro', 'zh')} {_progress_line(task, pipeline, 'zh')}",
                    "en": f"{t('progress_intro', 'en')} {_progress_line(task, pipeline, 'en')}",
                }
                return [_assistant("progress_intro", {"i18n": i18n, "cards": cards}, lang)]

            if any(k in lowered for k in ("导出", "export", "证据包")):
                payload = {
                    "i18n": pair("context_export"),
                    "cards": [{"type": "export", "task_id": task_id,
                               "href": f"/api/tasks/{task_id}/export/evidence"}],
                }
                return [_assistant("context_export", payload, lang)]
            if any(k in lowered for k in ("复核", "误报", "review", "false positive")):
                # 上下文里带了事件就用它；只带任务且只有一个事件时，用那个事件（不猜多选）
                event_id = str((context or {}).get("event_id") or "")
                if not event_id and len(events) == 1:
                    event_id = events[0]["event_id"]
                payload = {
                    "i18n": pair("context_review"),
                    "cards": [{
                        "type": "ask", "task_id": task_id, "event_id": event_id,
                        "question_zh": "要登记哪种处置结论？",
                        "question_en": "Which disposition should I record?",
                        "options": [
                            {"id": "review", "label_zh": "建议人工复核", "label_en": "Request human review"},
                            {"id": "false_positive", "label_zh": "标记误报", "label_en": "Mark false positive"},
                            {"id": "reviewed", "label_zh": "标记已复核", "label_en": "Mark reviewed"},
                        ],
                    }],
                }
                return [_assistant("context_review", payload, lang)]

            summary = _summary_reply(db, settings, task, pipeline, events, complete, pkg, lang,
                                     run_dir=run_dir)
            reply = _try_chat(chat, text=text, history=history, task_facts=facts)
            requires_tool = _asks_results(text)
            if (reply and reply.ok
                    and (not requires_tool
                         or _used_any(reply, {"get_task_events", "get_task_status"}))):
                cards: list[dict] = []
                if _used_any(reply, {"get_task_events", "get_task_status", "get_task_report"}):
                    cards = [pipeline]
                    report = report_card(task, pkg, run_dir)
                    if report:
                        cards.append(report)
                    table = table_card(db, settings, task, pkg, lang)
                    if table:
                        cards.append(table)
                return [_chat_message(reply, lang, cards=cards)]
            if requires_tool or not chat or not reply:
                return [summary]
            # 自由回答失败时仍给出可核对的任务事实，但明确说明模型没回答成功
            reason = getattr(reply, "error", "") or "—"
            summary["text"] = f"{t('chat_failed', lang, reason=reason)}\n\n{summary['text']}"
            return [summary]

    # 没有任务上下文时不要把“最新进展/状态”直接短路成“没有任务”：
    # 用户可能在问外部信息，也可能想查最近任务。统一交给 agent；它可以调用
    # list_my_tasks / web_search，再决定是回答还是给出上传引导。
    ask = _ask_card()
    reply = _try_chat(chat, text=text, history=history, task_facts="")
    if reply and reply.ok:
        cards = [ask] if _looks_like_analysis_intent(text) else []
        return [_chat_message(reply, lang, cards=cards)]
    if reply and reply.reason == "no_model":
        return [_assistant_text(t("chat_no_model", lang),
                                {"i18n": pair("chat_no_model"), "cards": [ask]})]
    if reply:  # 有模型但调用失败
        cards = [ask] if _looks_like_analysis_intent(text) else []
        return [_assistant_text(t("chat_failed", lang, reason=reply.error or "—"),
                                {"i18n": pair("chat_failed", reason=reply.error or "—"),
                                 "cards": cards})]
    return [_assistant("need_video", {"i18n": pair("need_video"), "cards": [ask]}, lang)]


def _summary_reply(db: Database, settings: PlatformSettings, task: dict, pipeline: dict,
                   events: list[dict], complete: int, pkg: dict, lang: str,
                   run_dir: Path | None = None) -> dict:
    cards = [pipeline]
    report = report_card(task, pkg, run_dir)
    if report:
        cards.append(report)
    table = table_card(db, settings, task, pkg, lang)
    if table:
        cards.append(table)
    payload = {
        "i18n": pair("context_summary", n=len(events), m=complete),
        "cards": cards,
    }
    return _assistant("context_summary", payload, lang)


def _assistant_text(text: str, payload: dict) -> dict:
    return {
        "id": gen_id("m_"),
        "role": "assistant", "kind": "reply",
        "created_at": now_iso(),
        "text": text,
        "payload": payload,
    }


def _assistant(key: str, payload: dict, lang: str) -> dict:
    return {
        "id": gen_id("m_"),
        "role": "assistant", "kind": "reply",
        "created_at": now_iso(),
        "text": t(key, lang),
        "payload": payload,
    }


def disposition_label(action: str, lang: str) -> str:
    return DISPOSITION_LABELS.get(action, {}).get("en" if lang == "en" else "zh", action)


def parse_payload(raw: str) -> dict:
    try:
        return json.loads(raw) if raw else {}
    except (TypeError, ValueError):
        return {}
