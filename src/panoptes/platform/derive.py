"""任务事实的推导（**纯函数、只用标准库**）。

为什么单独一个模块、且不许 import 引擎：这段逻辑有**两个调用方**——
零依赖预览数据面 `web/server.py`（可能在没有 venv 的机器上跑）与 003 平台后端。
放两份必然会漂移（同一个任务在两个界面上显示成两种状态），所以放在这里单点维护。

推导纪律（两条都踩过坑）：
- **先坏后好**：失败 → 跳过 → 已完成 → 待执行，顺序反了会把"跑挂"显示成"已完成"；
- **对照层不参与阶段成败**：对照窗未标定是**质量事实**，不是"P1 阶段失败"。
"""

from __future__ import annotations

from typing import Any

#: 阶段耗时在 run_log/观影包里的键名 → 界面阶段的映射（P3 与 P4 是并行执行的）
_STAGE_DURATION_KEYS = {
    "P0": ["P0"],
    "P1": ["P1"],
    "P2": ["P2"],
    "P3": ["P3", "P3P4_parallel"],
    "P4": ["P4", "P3P4_parallel"],
    "P5": ["P5", "P5_render"],
    "P6": ["P6"],
}

#: 阶段 ← 哪些层的状态能决定这一阶段的成败。
#: **刻意不把 control 层映射进来**（未标定是质量事实，不是阶段失败）。
_STAGE_LAYERS = {
    "P1": ["l0", "sweep"],
    "P2": ["focus"],
    "P4": ["measure"],
    "P5": ["events"],
}
#: 没有层可依据的阶段，用"产物是否存在"判断
_STAGE_ALWAYS_DONE = {"P0", "P3", "P6"}

#: scan 模式（仅 P0+L0）的阶段名与 P0–P6 不同，单独给一张表
SCAN_STAGE_KEYS = {"P0", "L0"}


def derive_stages(pkg: dict, run_log: dict | None = None) -> dict:
    """把 `stats.stage_durations_s` + 层状态 + 跳过登记，推导成 P0–P6 的阶段状态。"""
    durations = dict((pkg.get("stats") or {}).get("stage_durations_s") or {})
    skipped = set(((pkg.get("budget") or {}).get("skipped_stages") or []))
    layers = pkg.get("layers") or {}
    has_artifact = {
        "P0": bool(pkg.get("video")) and bool(pkg.get("plan")),
        "P3": "P3P4_parallel" in durations or "P3" in durations,
        "P6": "P6" in durations,
    }
    stages: dict[str, dict] = {}
    for stage, keys in _STAGE_DURATION_KEYS.items():
        dur = None
        for k in keys:
            if k in durations:
                dur = (dur or 0.0) + float(durations[k])
        mapped = _STAGE_LAYERS.get(stage, [])
        layer_states = {layer: layers.get(layer, {}).get("state") for layer in mapped}

        state, note = "pending", ""
        failed = [layer for layer, s in layer_states.items() if s == "failed"]
        skipped_layers = [layer for layer, s in layer_states.items() if s == "skipped"]
        measured = [layer for layer, s in layer_states.items() if s == "measured"]
        if failed:
            state = "failed"
            note = next((layers.get(layer, {}).get("note", "") for layer in failed), "")
        elif stage in skipped or skipped_layers:
            state = "skipped"
            note = "因预算降级跳过（见参数与成本）"
        elif (dur is not None and dur > 0) or measured or has_artifact.get(stage):
            state = "done"
        stages[stage] = {
            "state": state,
            "duration_s": None if dur is None else round(dur, 3),
            "parallel": stage in ("P3", "P4") and "P3P4_parallel" in durations,
            "note": note or ("待执行（模型层未跑）" if state == "pending" and mapped else ""),
        }
    return stages


#: 状态说明的两种语言（面向用户的文案，宪法 Principle IV）
_STATUS_TEXT = {
    "l0_only": {
        "zh": "仅跑了免费信号层（panoptes scan）；模型层待执行——这不等于「没有异常」",
        "en": "Only the free-signal layer ran (panoptes scan); the model layers are still pending — this does NOT mean “nothing happened”",
    },
    "control_uncalibrated": {
        "zh": "对照窗未标定：本条视频的假阳率基线不可信，「未检出」的可信度依据缺失（Principle VI）",
        "en": "Control windows uncalibrated: this video has no trustworthy false-positive baseline, so a “nothing found” verdict lacks its credibility basis (Principle VI)",
    },
    "layers_failed": {
        "zh": "存在失败的层：见各层说明，结论需谨慎",
        "en": "Some layers failed: see each layer's note; treat the conclusion with care",
    },
    "degraded": {
        "zh": "预算断路器触发了降级或跳阶段（见参数与成本）",
        "en": "The budget circuit breaker degraded or skipped stages (see Parameters & Cost)",
    },
    "none_found": {
        "zh": "分析完成，未检出事件——请结合对照窗与配置有效性判断（Principle VI）",
        "en": "Analysis finished with no events found — judge it together with control windows and config validity (Principle VI)",
    },
}


def _t(key: str, lang: str) -> str:
    row = _STATUS_TEXT.get(key, {})
    return row.get(lang) or row.get("zh") or key


def derive_status(pkg: dict, lang: str = "zh") -> tuple[str, str]:
    """任务级**结论口径**：`completed | partial | l0_only | failed`（生命周期状态另有其事）。

    两类"不完美"必须分开处理（否则会把根本没发生的事说成失败）：
      · **层执行失败** → `partial`，结论需谨慎；
      · **对照窗未标定** → 仍是 `completed`，但说明里必须写清"未检出的可信度依据缺失"。

    `lang` 只影响说明文字（界面语言与产物语言可能不同；说明是平台对用户的解释，
    应当跟随界面语言，而不是跟随产物语言）。
    """
    layers = pkg.get("layers") or {}
    model_layers = [k for k in layers if k not in ("l0", "budget")]
    if model_layers and all(layers[k].get("state") == "pending" for k in model_layers):
        return "l0_only", _t("l0_only", lang)

    control_bad = layers.get("control", {}).get("state") == "failed"
    note = _t("control_uncalibrated", lang) if control_bad else ""
    creditable = [k for k in ("l0", "sweep", "focus", "measure", "events")
                  if layers.get(k, {}).get("state") == "failed"]
    joiner = "；" if lang == "zh" else "; "
    if creditable:
        return "partial", joiner.join(filter(None, [_t("layers_failed", lang), note]))
    if (pkg.get("budget") or {}).get("exhausted") or (pkg.get("budget") or {}).get("skipped_stages"):
        return "partial", joiner.join(filter(None, [_t("degraded", lang), note]))
    if not pkg.get("events"):
        return "completed", joiner.join(filter(None, [_t("none_found", lang), note]))
    return "completed", note


def event_stats(events: list[dict], reportable_ids, non_reportable_ids) -> dict:
    sev = {"high": 0, "medium": 0, "low": 0}
    label = {"event": 0, "near_miss": 0}
    suspected = 0
    for e in events:
        sev[e.get("severity", "medium")] = sev.get(e.get("severity", "medium"), 0) + 1
        label[e.get("label", "event")] = label.get(e.get("label", "event"), 0) + 1
        if e.get("state") == "suspected":
            suspected += 1
    return {
        "total": len(events),
        "suspected": suspected,
        "confirmed": len(events) - suspected,
        "severity": sev,
        "label": label,
        "reportable": len(reportable_ids or []),
        "non_reportable": len(non_reportable_ids or []),
    }


#: 进度文件里的阶段名 → 界面阶段条上的阶段名（P3/P4 并行执行，进度里合成一个 `P3P4`）
_PROGRESS_ALIAS = {"P3P4": ("P3", "P4")}
#: 进度文件里的非阶段条目（起止标记、以及 scan 口径的 L0）
_PROGRESS_SKIP = {"start", "end", "L0", "P5_render"}


def _ts(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def progress_to_stages(flat: dict, detail: dict | None = None) -> dict:
    """把进度文件的**扁平**阶段映射（`{"P1": "done"}`）规范成与 `derive_stages` **同形状**。

    为什么必须规范：任务还在跑、还没有观影包时，界面只能拿进度文件当阶段来源。
    若直接把扁平映射塞给界面，阶段条读 `stages[k].state` 会拿到 `undefined`——
    状态会静默显示成"待执行"（跑完的阶段看起来像没跑），耗时也无处可取。

    `detail` 是 `progress_from_jsonl` 的完整结果：有阶段起止时间戳时，把**已观测到的**
    耗时填进 `duration_s`；还在跑的阶段不估算耗时（`duration_s=None`），避免把猜测
    当成实测展示（Principle V）。
    """
    detail = detail or {}
    started = detail.get("stage_started") or {}
    ended = detail.get("stage_ended") or {}
    notes = detail.get("stage_notes") or {}
    out: dict[str, dict] = {}
    for key, value in (flat or {}).items():
        if key in _PROGRESS_SKIP:
            continue
        names = _PROGRESS_ALIAS.get(key, (key,))
        # 只认 P0…P6；进度里可能出现的其它名字（如 scan 的 L0）不进阶段条
        for name in names:
            if not (len(name) == 2 and name.startswith("P") and name[1].isdigit()):
                continue
            t0, t1 = _ts(started.get(key)), _ts(ended.get(key))
            duration = round(t1 - t0, 3) if t0 is not None and t1 is not None and t1 >= t0 else None
            out[name] = {
                "state": value if value in ("done", "running", "failed", "skipped", "pending") else "running",
                "duration_s": duration,
                "parallel": key == "P3P4",
                "note": str(notes.get(key) or ""),
                "started_at": t0,
                "updated_at": t1 if t1 is not None else t0,
            }
    return out


def progress_from_jsonl(lines: list[str]) -> dict:
    """把引擎写的进度 JSONL 解析成"当前阶段 + 各阶段状态 + 时间戳 + 执行事件"。

    只认最后一条 `end` 之前的最新状态；文件为空 → 返回空 dict（不得编造阶段）。
    时间戳用于给界面回答"跑了多久、到哪一步"，不做任何未来耗时预测。

    `events` 是给"执行过程"时间线用的**原始事实序列**：每条记录都带阶段、状态、
    时间戳与引擎写的说明；引擎额外写入的 `facts`（阶段产出计数）和 `decision`
    （预算降档等决策）原样保留。界面只渲染这里出现的事实，不根据文件大小、
    调用次数反推阶段——那会把推断当事实展示。
    """
    import json

    stages: dict[str, str] = {}
    stage_started: dict[str, float] = {}
    stage_ended: dict[str, float] = {}
    stage_notes: dict[str, str] = {}
    events: list[dict] = []
    current = ""
    note = ""
    ended = False
    plan: dict | None = None
    pipeline: dict | None = None
    started_ts: float | None = None
    updated_ts: float | None = None
    ended_ts: float | None = None
    end_state = ""
    for raw in lines:
        raw = raw.strip()
        if not raw:
            continue
        try:
            rec = json.loads(raw)
        except ValueError:
            continue
        stage = str(rec.get("stage") or "")
        state = str(rec.get("state") or "")
        if not stage:
            continue
        ts = _ts(rec.get("ts"))
        if ts is not None:
            started_ts = ts if started_ts is None else started_ts
            updated_ts = ts
        if isinstance(rec.get("plan"), dict):
            # P0 完成时引擎把分析计划（窗口/步长/抽帧率）写进进度文件：
            # 运行中还没有 player_package.json 时，界面也能如实展示参数。
            plan = rec["plan"]
        if isinstance(rec.get("pipeline"), dict):
            pipeline = rec["pipeline"]
        stage_note = str(rec.get("note") or "")
        event = {"stage": stage, "state": state, "ts": ts, "note": stage_note}
        if isinstance(rec.get("facts"), dict):
            event["facts"] = rec["facts"]
        if isinstance(rec.get("decision"), dict):
            event["decision"] = rec["decision"]
        if stage != "end" and state in ("done", "failed", "skipped") and ts is not None:
            t0 = stage_started.get(stage)
            if t0 is not None and ts >= t0:
                event["duration_s"] = round(ts - t0, 3)
        if stage == "end":
            ended = True
            ended_ts = ts
            end_state = state
            if state == "failed":
                failed_stage = current or "end"
                stages[failed_stage] = "failed"
                if current and ts is not None:
                    stage_ended[current] = ts
            note = stage_note
            events.append(event)
            continue
        stages[stage] = state
        stage_notes[stage] = stage_note
        if state == "running":
            current = stage
            if ts is not None:
                stage_started.setdefault(stage, ts)
        elif state in ("done", "failed", "skipped", "pending"):
            if ts is not None:
                stage_ended[stage] = ts
            if current == stage and state in ("done", "failed", "skipped"):
                current = ""
        note = stage_note or note
        events.append(event)
    return {
        "stage": current,
        "stages": stages,
        "note": note,
        "ended": ended,
        "end_state": end_state,
        "started_ts": started_ts,
        "updated_ts": updated_ts,
        "ended_ts": ended_ts,
        "stage_started": stage_started,
        "stage_ended": stage_ended,
        "stage_notes": stage_notes,
        "events": events,
        "plan": plan,
        "pipeline": pipeline,
    }
