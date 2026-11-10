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

#: "流量统计 / 区域监测"型任务的阶段集合：走的是确定性台账管线，与碰撞管线 P0–P6 无关。
#: 2026-10-26 实测故障：371 辆车的统计任务跑完，界面仍按 P0–P6 画七步 → P2–P6 永远
#: "待执行"、"进行中"永不收尾，用户以为模型还在跑。
FLOW_STAGE_ORDER: dict[str, tuple[str, ...]] = {
    "statistics": ("scan", "ledger", "crops", "report", "hud"),
    "monitoring": ("scan", "ledger", "crops", "report", "hud"),
    # 016 并行分析：L0 免费信号 → 片段粗扫 → 窗口细看 → 帧级验证 → 合并 → 报告。
    # 前端只读这张表，不复制一份（FR-059）。
    "superpod": ("l0", "scan", "focus", "verify", "merge", "report"),
    # 040 电影叙事索引：decode → shots → scenes → characters → cards → acts → assemble。
    # 这条链没有 P0–P6 阶段，任务页按这张表画步子（FR-041 / SC-011）。
    "film": ("decode", "shots", "scenes", "characters", "cards", "acts", "assemble"),
}


def is_flow_mode(mode: str) -> bool:
    return (mode or "") in FLOW_STAGE_ORDER


def flow_order(mode: str) -> tuple[str, ...]:
    """阶段顺序（渲染顺序的唯一来源；前端不得自己复制一份）。"""
    return FLOW_STAGE_ORDER.get(mode or "", ())


def flow_stages(mode: str, progress: dict | None) -> dict[str, dict]:
    """统计/监测型任务的阶段状态（真值来自引擎逐阶段写的进度 JSONL）。

    纪律：
    - 任务**已收尾**时，没有记录的阶段标 `skipped`（未执行）；还在跑时才是 `pending`，
      否则"永远不会开始"和"马上要跑"会被显示成同一个状态。
    - 耗时只取实测的起止时间戳；未结束的阶段不估算（Principle V）。
    """
    prog = progress or {}
    raw = prog.get("stages") or {}
    started = prog.get("stage_started") or {}
    ended = prog.get("stage_ended") or {}
    notes = prog.get("stage_notes") or {}
    finished = bool(prog.get("ended"))
    out: dict[str, dict] = {}
    for key in FLOW_STAGE_ORDER.get(mode or "", ()):
        state = raw.get(key)
        if state not in ("done", "running", "failed", "skipped", "pending"):
            state = "skipped" if finished else "pending"
        t0, t1 = _ts(started.get(key)), _ts(ended.get(key))
        duration = round(t1 - t0, 3) if t0 is not None and t1 is not None and t1 >= t0 else None
        out[key] = {
            "state": state,
            "duration_s": duration,
            "parallel": False,
            "note": str(notes.get(key) or ""),
        }
    return out



def _layer_stage_state(layer: dict | None) -> str:
    state = (layer or {}).get("state")
    if state == "measured":
        return "done"
    if state in ("skipped", "failed", "pending"):
        return state
    return "pending"


def _derive_hazard_stages(pkg: dict, run_log: dict | None) -> dict:
    """hazard 链路：P0 → L0 → L1 小模型 → P2 大模型复核 → P6 报告。

    不能套 P0–P6 碰撞阶段：P1/P3/P4/P5 在这条链路里没有执行，显示成"已完成"
    或"未开始"都会误导用户。阶段集合由 `plan.stages` 声明（引擎写产物，前端只读）。
    """
    durations = dict((pkg.get("stats") or {}).get("stage_durations_s") or {})
    layers = pkg.get("layers") or {}
    hazard = (run_log or {}).get("hazard") or {}
    small = hazard.get("smallmodel") or {}
    reviews = hazard.get("reviews") or []
    out: dict[str, dict] = {
        "P0": {
            "state": "done" if pkg.get("video") and pkg.get("plan") else "pending",
            "duration_s": durations.get("P0"),
            "parallel": False,
            "note": "媒体体检 / media check",
        },
        "L0": {
            "state": _layer_stage_state(layers.get("l0")),
            "duration_s": durations.get("L0"),
            "parallel": False,
            "note": (layers.get("l0") or {}).get("note", ""),
        },
    }
    if "L1_smallmodel" in durations:
        if small.get("available") is False:
            state, note = "failed", "小模型不可用 / small model unavailable"
        else:
            state = "done"
            note = (
                f"{len(small.get('candidates') or [])} 个候选 / "
                f"{len(small.get('candidates') or [])} candidate(s)"
            )
    else:
        state, note = "pending", "小模型未执行 / small model not run"
    out["L1"] = {
        "state": state,
        "duration_s": durations.get("L1_smallmodel"),
        "parallel": False,
        "note": note,
    }
    if not reviews:
        p2_state, p2_note = "skipped", "无候选，未调用大模型 / no candidate, large model not called"
    elif all(r.get("is_hazard") is None for r in reviews):
        p2_state, p2_note = "failed", "复核全部失败 / all reviews failed"
    else:
        confirmed = sum(1 for r in reviews if r.get("is_hazard") is True)
        p2_state = "done"
        p2_note = f"{confirmed}/{len(reviews)} 确认 / confirmed"
    out["P2"] = {
        "state": p2_state,
        "duration_s": durations.get("P2_review"),
        "parallel": False,
        "note": p2_note,
    }
    out["P6"] = {
        "state": "done" if durations.get("P6") else "pending",
        "duration_s": durations.get("P6"),
        "parallel": False,
        "note": "六章报告 / six-chapter report",
    }
    return out


def derive_stages(pkg: dict, run_log: dict | None = None) -> dict:
    """把 `stats.stage_durations_s` + 层状态 + 跳过登记，推导成阶段状态。"""
    plan_stages = (pkg.get("plan") or {}).get("stages") or []
    if "L1" in plan_stages:
        return _derive_hazard_stages(pkg, run_log)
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
    hazard = "L1" in ((detail.get("plan") or {}).get("stages") or [])
    skip = {"start", "end", "P5_render"} if hazard else _PROGRESS_SKIP
    out: dict[str, dict] = {}
    for key, value in (flat or {}).items():
        if key in skip:
            continue
        names = _PROGRESS_ALIAS.get(key, (key,))
        for name in names:
            if hazard:
                if name not in ("P0", "L0", "L1", "P2", "P6"):
                    continue
            elif not (len(name) == 2 and name.startswith("P") and name[1].isdigit()):
                # 碰撞管线只认 P0…P6；L0 不单独进阶段条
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

    # 兼容归一：2026-10-26 之前的 stats/zone 引擎只发 running、不发终态，让已结束的任务
    # 在界面上永远停在"进行中"（与"结束 完成"自相矛盾）。这里用**阶段顺序**这一确凿证据补终态：
    # 后续阶段已经开始 → 先前没收尾的阶段必然已经跑完；整条管线以 done 收尾 → 最后一个阶段也跑完。
    # 任务还在跑（未出现 end）时不动任何状态，避免把运行中的阶段写成已完成（Principle V）。
    stage_order: list[str] = []
    for ev in events:
        name = ev["stage"]
        if name == "end" or name in stage_order:
            continue
        if ev["state"] in ("running", "done", "failed", "skipped"):
            stage_order.append(name)
    for idx, name in enumerate(stage_order):
        if stages.get(name) != "running" or stage_ended.get(name) is not None:
            continue
        if idx < len(stage_order) - 1:
            stages[name] = "done"
            sub = stage_started.get(stage_order[idx + 1])
            if sub is not None:
                stage_ended[name] = sub
        elif ended and end_state == "done":
            stages[name] = "done"
            if ended_ts is not None:
                stage_ended[name] = ended_ts
    if ended and end_state == "done":
        current = ""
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
