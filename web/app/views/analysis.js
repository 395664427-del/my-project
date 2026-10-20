/* ============================================================================
   S4 AR 分析工作台 · 原型 prototypes/analysis.html
   - P0–P6 阶段条（事实来自产物；运行中用进度文件，且**不编造耗时**）
   - 三模式（实时播放 / 逐帧分析 / 扫描分析）→ 复用观演台内核 player.js
   - 右侧证据三元组：关键帧序列 / 测量曲线与数值 / 模型原话
   - 一键处置（建议人工复核 / 误报 / 已复核 / 导出证据），处置写审计、不改原始分析
   ========================================================================== */
import { t, LANG, registerDict } from "../i18n.js";
import { Store, getTask, setDisposition, evidenceExportUrl, mediaUrl, framesBase, canWrite, taskCalls } from "../api.js?v=20261020j";
import { icon, esc, notice, sparkline, card } from "../ui.js";
import { pipelineDetailsHtml } from "../cards.js?v=20261020j";
import { createPlayer } from "../player.js";

registerDict({
  zh: {
    "analysis.title": "AR 证据工作台",
    "analysis.mode.play": "实时播放",
    "analysis.mode.frame": "逐帧分析",
    "analysis.mode.scan": "扫描分析",
    "analysis.evidence": "证据三元组",
    "analysis.frames": "关键帧序列",
    "analysis.framesHint": "点击跳转时刻",
    "analysis.measure": "测量数值与曲线",
    "analysis.measureMethod": "方法：{m}",
    "analysis.measureNone": "该事件没有 L4 定量测量（未完成测量时一律标「疑似」）。",
    "analysis.voice": "模型原话",
    "analysis.voiceMeta": "模型：{model} · 提示词版本：{prompt}",
    "analysis.voiceNone": "该事件没有模型原话（免费信号层候选，未进入模型审问）。",
    "analysis.evTime": "时间",
    "analysis.evConf": "置信度",
    "analysis.evSubject": "涉事实体",
    "analysis.evidenceComplete": "证据完整",
    "analysis.evidencePartial": "证据不齐",
    "analysis.suspected": "疑似",
    "analysis.actReview": "建议人工复核",
    "analysis.actFalse": "标记误报",
    "analysis.actDone": "标记已复核",
    "analysis.actExport": "导出证据",
    "analysis.dispo.now": "当前处置：{v}",
    "analysis.dispo.none": "尚未登记处置结论",
    "analysis.dispo.ok": "已登记：{v}（已写入审计）",
    "analysis.calls.title": "逐笔模型调用（token 台账）",
    "analysis.calls.lead": "每次真实调用（含失败与缓存命中）都来自引擎台账；不是前端估算。",
    "analysis.calls.preview": "预览/演示数据面不提供逐笔调用台账；启动平台后端后，这里会显示真实调用、token 与时延。",
    "analysis.calls.empty": "本次任务没有模型调用记录（扫描分析零 token）。",
    "analysis.calls.totals": "合计：{calls} 次实调 · 缓存 {cached} 次 · 失败 {failed} 次 · 输入 {inp} / 输出 {out} token",
    "analysis.calls.stage": "阶段",
    "analysis.calls.model": "模型",
    "analysis.calls.window": "窗口",
    "analysis.calls.tokens": "输入/输出",
    "analysis.calls.latency": "时延",
    "analysis.calls.cache": "缓存",
    "analysis.calls.result": "结果",
    "analysis.calls.hit": "缓存命中",
    "analysis.calls.live": "实调",
    "analysis.calls.failed": "失败",
    "analysis.calls.parseFail": "解析失败",
    "analysis.calls.ok": "成功",
    "analysis.dispo.fail": "处置登记失败",
    "analysis.noEvents": "本片段未检出达到阈值的候选事件",
    "analysis.noEventsHint": "未检出不等于确认安全；阴性对照与遮挡情况见报告「已知局限」。",
    "analysis.running": "任务仍在运行：阶段条会随进度更新，完成后自动刷新。",
    "analysis.stub": "这是桩模型生成的演示产物（零 token），不代表真实模型效果，不能作为事故结论。",
    "analysis.scanOnly": "本次只跑了免费信号扫描（零 token，未调用模型），不判定事故；要识别碰撞/险情请提交全流程分析。",
    "analysis.live.running": "运行中 · {stage} · {done}/{total} 阶段 · 已用 {elapsed} · 调用 {calls} 次 · 输入 {inp} token · 每 2 秒更新",
    "analysis.live.generic": "运行中 · {done}/{total} 阶段 · 已用 {elapsed} · 调用 {calls} 次 · 输入 {inp} token · 每 2 秒更新",
    "analysis.live.finishing": "收尾中 · {done}/{total} 阶段 · 已用 {elapsed} · 调用 {calls} 次 · 输入 {inp} token",
    "analysis.live.queued": "排队第 {n} 位 · 每 2 秒更新",
    "analysis.exec.title": "执行过程",
    "analysis.exec.lead": "阶段事实、预算决策与真实模型调用都来自引擎进度和台账；不是前端估算。",
    "analysis.exec.total": "已用 {elapsed} · 真实调用 {calls} 次 · 缓存 {cached} 次 · 输入 {inp} / 输出 {out} token",
    "analysis.exec.queued": "排队中 · 前面还有 {n} 个任务",
    "analysis.exec.empty": "还没有引擎进度事件；任务开始后会逐条追加。",
    "analysis.exec.start": "开始",
    "analysis.exec.ended": "结束",
    "analysis.exec.state.running": "进行中",
    "analysis.exec.state.done": "完成",
    "analysis.exec.state.failed": "失败",
    "analysis.exec.state.skipped": "跳过",
    "analysis.exec.state.pending": "等待",
    "analysis.exec.state.decision": "决策",
    "analysis.exec.render": "P5 渲染",
    "analysis.exec.stageCalls": "{n} 次调用",
    "analysis.exec.stageCached": "缓存 {n} 次",
    "analysis.exec.p0": "{w}×{h} · {frames} 帧 · {dur}；窗口 {win}s / 步长 {stride}s",
    "analysis.exec.p0NoPlan": "{w}×{h} · {frames} 帧 · {dur}",
    "analysis.exec.p1": "{windows} 个窗口 · {candidates} 个候选 · {spikes} 个突变；解析失败 {parse}",
    "analysis.exec.p2": "{candidates} 个候选 → 升档 {escalated} · 险情 {near} · 拒绝 {rejected}",
    "analysis.exec.p34": "连续校验 {continuity} 例 · 定量测量 {measured} 例{measure}",
    "analysis.exec.measureUnavailable": "（L4 不可用）",
    "analysis.exec.p5": "定型 {events} 起事件，其中 {reportable} 起可进入报告",
    "analysis.exec.renderDone": "标注视频：{annotated} · 关键帧大图：{sheet}",
    "analysis.exec.p6": "报告与产物已落盘（{langs} 种语言）",
    "analysis.exec.l0": "全片免费信号：{spikes} 个突变 · 覆盖 {coverage}s · 耗时 {elapsed}",
    "analysis.exec.end": "退出码 {exit} · {events} 起事件 · 真实调用 {calls} 次 · 输入 {inp} / 输出 {out} token · 总耗时 {elapsed}",
    "analysis.exec.preflight": "前置预算闸门",
    "analysis.exec.checkpoint": "阶段前预算检查",
    "analysis.exec.degrade": "{step}（{before} → {after}）",
    "analysis.exec.exhausted": "降级链已用尽，后续按最小配置继续；成本可能仍超预算",
    "analysis.exec.budgetUsage": "已用 {calls}/{callBudget} 次调用 · {tokens}/{tokenBudget} token",
    "analysis.exec.preflightUsage": "预计 {est} 次调用 / 额度 {budget} 次",
    "analysis.exec.step.reduce_fps": "降低抽帧率",
    "analysis.exec.step.grow_window": "加大窗口长度",
    "analysis.exec.step.drop_continuity": "跳过 P3 连续校验",
    "analysis.exec.latestCall": "最近调用",
    "analysis.exec.yes": "是",
    "analysis.exec.no": "否",
    "analysis.failed": "任务失败：{reason}",
    "analysis.noPackage": "还没有产物：排队或运行中。这里只显示生命周期事实，不画假证据。",
    "analysis.eventPick": "事件",
    "analysis.textLang": "产物文字语言：{lang}",
    "analysis.export": "导出证据包（zip）",
    "analysis.task": "任务",
    "analysis.backHistory": "历史记录",
    "analysis.notFound": "任务不存在，或不属于当前账号。",
    "analysis.dispo.audit": "处置会写入审计（操作者与时间可追溯），不覆盖原始分析结果。",
  },
  en: {
    "analysis.title": "AR evidence workbench",
    "analysis.mode.play": "Live play",
    "analysis.mode.frame": "Frame step",
    "analysis.mode.scan": "Scan",
    "analysis.evidence": "Evidence triad",
    "analysis.frames": "Key-frame sequence",
    "analysis.framesHint": "Click to jump",
    "analysis.measure": "Measurements & curve",
    "analysis.measureMethod": "Method: {m}",
    "analysis.measureNone": "This event has no L4 measurement (unmeasured events stay “suspected”).",
    "analysis.voice": "Model voice",
    "analysis.voiceMeta": "Model: {model} · Prompt: {prompt}",
    "analysis.voiceNone": "No model voice for this event (free-signal candidate, not sent to the model).",
    "analysis.evTime": "Time",
    "analysis.evConf": "Confidence",
    "analysis.evSubject": "Subject",
    "analysis.evidenceComplete": "Evidence complete",
    "analysis.evidencePartial": "Evidence incomplete",
    "analysis.suspected": "Suspected",
    "analysis.actReview": "Request human review",
    "analysis.actFalse": "Mark false positive",
    "analysis.actDone": "Mark reviewed",
    "analysis.actExport": "Export evidence",
    "analysis.dispo.now": "Current disposition: {v}",
    "analysis.dispo.none": "No disposition recorded",
    "analysis.dispo.ok": "Recorded: {v} (audited)",
    "analysis.calls.title": "Per-call model ledger (tokens)",
    "analysis.calls.lead": "Every real call (including failures and cache hits) comes from the engine ledger, not from UI estimates.",
    "analysis.calls.preview": "The preview/demo data plane has no per-call ledger. Run the platform backend to see real calls, tokens and latency.",
    "analysis.calls.empty": "No model calls in this task (scan analysis is zero-token).",
    "analysis.calls.totals": "Total: {calls} live calls · {cached} cached · {failed} failed · input {inp} / output {out} tokens",
    "analysis.calls.stage": "Stage",
    "analysis.calls.model": "Model",
    "analysis.calls.window": "Window",
    "analysis.calls.tokens": "In / out",
    "analysis.calls.latency": "Latency",
    "analysis.calls.cache": "Cache",
    "analysis.calls.result": "Result",
    "analysis.calls.hit": "cached",
    "analysis.calls.live": "live",
    "analysis.calls.failed": "failed",
    "analysis.calls.parseFail": "parse failed",
    "analysis.calls.ok": "ok",
    "analysis.dispo.fail": "Failed to record disposition",
    "analysis.noEvents": "No candidate event reached the threshold",
    "analysis.noEventsHint": "“Not detected” is not proof of safety; see Known limitations for control windows and occlusion.",
    "analysis.running": "The task is still running: the stage bar updates and the page refreshes when it finishes.",
    "analysis.stub": "This is a stub-generated demo artifact (zero token), not real model output, and must not be used as an accident conclusion.",
    "analysis.scanOnly": "This run only executed the free-signal scan (zero token, no model calls) and cannot conclude an accident. Submit a full analysis to detect collisions/near misses.",
    "analysis.live.running": "Running · {stage} · {done}/{total} stages · {elapsed} elapsed · {calls} live call(s) · input {inp} tokens · updates every 2s",
    "analysis.live.generic": "Running · {done}/{total} stages · {elapsed} elapsed · {calls} live call(s) · input {inp} tokens · updates every 2s",
    "analysis.live.finishing": "Finishing · {done}/{total} stages · {elapsed} elapsed · {calls} live call(s) · input {inp} tokens",
    "analysis.live.queued": "Queue position {n} · updates every 2s",
    "analysis.exec.title": "Execution",
    "analysis.exec.lead": "Stage facts, budget decisions and real model calls come from the engine progress file and ledger, not UI estimates.",
    "analysis.exec.total": "{elapsed} elapsed · {calls} live calls · {cached} cached · input {inp} / output {out} tokens",
    "analysis.exec.queued": "Queued · {n} task(s) ahead",
    "analysis.exec.empty": "No engine progress events yet; rows appear as the task advances.",
    "analysis.exec.start": "Start",
    "analysis.exec.ended": "End",
    "analysis.exec.state.running": "running",
    "analysis.exec.state.done": "done",
    "analysis.exec.state.failed": "failed",
    "analysis.exec.state.skipped": "skipped",
    "analysis.exec.state.pending": "pending",
    "analysis.exec.state.decision": "decision",
    "analysis.exec.render": "P5 render",
    "analysis.exec.stageCalls": "{n} call(s)",
    "analysis.exec.stageCached": "{n} cached",
    "analysis.exec.p0": "{w}×{h} · {frames} frames · {dur}; window {win}s / stride {stride}s",
    "analysis.exec.p0NoPlan": "{w}×{h} · {frames} frames · {dur}",
    "analysis.exec.p1": "{windows} windows · {candidates} candidates · {spikes} spikes; {parse} parse failures",
    "analysis.exec.p2": "{candidates} candidates → {escalated} escalated · {near} near misses · {rejected} rejected",
    "analysis.exec.p34": "{continuity} continuity case(s) · {measured} measured{measure}",
    "analysis.exec.measureUnavailable": " (L4 unavailable)",
    "analysis.exec.p5": "{events} event(s) solidified, {reportable} reportable",
    "analysis.exec.renderDone": "annotated video: {annotated} · contact sheet: {sheet}",
    "analysis.exec.p6": "report and artifacts written ({langs} language version(s))",
    "analysis.exec.l0": "Full-length free signals: {spikes} spikes · {coverage}s covered · {elapsed} elapsed",
    "analysis.exec.end": "exit {exit} · {events} event(s) · {calls} live calls · input {inp} / output {out} tokens · {elapsed} total",
    "analysis.exec.preflight": "Preflight budget gate",
    "analysis.exec.checkpoint": "Pre-stage budget check",
    "analysis.exec.degrade": "{step} ({before} → {after})",
    "analysis.exec.exhausted": "Degradation chain exhausted; continuing at the minimum configuration. Cost may still exceed the budget.",
    "analysis.exec.budgetUsage": "{calls}/{callBudget} calls · {tokens}/{tokenBudget} tokens used",
    "analysis.exec.preflightUsage": "estimated {est} calls / budget {budget} calls",
    "analysis.exec.step.reduce_fps": "reduce sampling fps",
    "analysis.exec.step.grow_window": "grow window length",
    "analysis.exec.step.drop_continuity": "skip P3 continuity check",
    "analysis.exec.latestCall": "Latest call",
    "analysis.exec.yes": "yes",
    "analysis.exec.no": "no",
    "analysis.failed": "Task failed: {reason}",
    "analysis.noPackage": "No artifacts yet (queued or running). Only lifecycle facts are shown; no fake evidence.",
    "analysis.eventPick": "Event",
    "analysis.textLang": "Artifact language: {lang}",
    "analysis.export": "Export evidence bundle (zip)",
    "analysis.task": "Task",
    "analysis.backHistory": "History",
    "analysis.notFound": "The task does not exist or belongs to another account.",
    "analysis.dispo.audit": "Dispositions are audited (operator and time traceable) and never overwrite the original analysis.",
  },
});

const ORDER = ["P0", "P1", "P2", "P3", "P4", "P5", "P6"];

function fmtTime(s) {
  if (s == null) return "—";
  const v = Math.max(0, Number(s));
  return `${String(Math.floor(v / 60)).padStart(2, "0")}:${(v % 60).toFixed(2).padStart(5, "0")}`;
}
function frameSeconds(path) {
  const m = String(path).match(/f_(\d+)_(\d+)s/);
  if (!m) return null;
  return Number(m[1]) + Number(`0.${m[2]}`);
}
function stageBar(stages) {
  const map = stages || {};
  return ORDER.map((k, i) => {
    const st = map[k] || { state: "pending" };
    const state = ["done", "running", "failed", "skipped", "pending"].includes(st.state) ? st.state : "pending";
    const mark = state === "done" ? "✓" : state === "failed" ? "!" : state === "skipped" ? "–" : String(i);
    const dur = st.duration_s != null ? `<span class="hint" style="display:block;font-size:9.5px;">${st.duration_s.toFixed(1)}s</span>` : "";
    const lineCls = state === "done" && ["done", "skipped"].includes(map[ORDER[i + 1]]?.state) ? "done"
      : state === "done" ? "active" : "";
    return `<div class="pstage ${state}"><span class="dot">${mark}</span><span class="k">${k}</span>${dur}</div>
      ${i < ORDER.length - 1 ? `<span class="stage-line ${lineCls}"></span>` : ""}`;
  }).join("");
}

function fmtElapsed(seconds) {
  if (seconds == null || !isFinite(seconds)) return "—";
  const total = Math.max(0, Math.round(Number(seconds)));
  return total < 60 ? `${total}s` : `${Math.floor(total / 60)}m ${String(total % 60).padStart(2, "0")}s`;
}
/** 执行时间线的阶段耗时：不足 10s 保留一位小数，避免 0.1s 被四舍五入成 0s。 */
function fmtExecDuration(seconds) {
  if (seconds == null || !isFinite(seconds)) return "—";
  const v = Math.max(0, Number(seconds));
  return v < 10 ? `${v.toFixed(1)}s` : fmtElapsed(v);
}
function fmtCount(n) {
  return Number(n || 0).toLocaleString("en-US");
}

/** 运行中的一行实时事实：当前阶段、完成数、墙钟耗时、真实调用与 token。 */
function liveLine(fresh) {
  const p = fresh.platform || {};
  const st = p.status || "";
  if (!["queued", "running"].includes(st)) return "";
  const isScan = (p.mode || "") === "scan";
  const keys = isScan ? ["P0", "L0"] : ORDER;
  const stages = isScan ? (p.progress?.stages || {}) : (fresh.summary?.stages || {});
  const done = keys.filter((k) => ["done", "skipped"].includes(stages[k]?.state)).length;
  const prog = p.progress || {};
  let stage = prog.stage || "";
  if (stage === "P5_render") stage = "P5";
  if (stage === "P3P4") stage = "P3/P4";
  if (stage === "L0") stage = t("stage.L0", LANG);
  if (["start", "end"].includes(stage)) stage = "";
  if (st === "queued") return t("analysis.live.queued", { n: p.queue_position || 1 });
  const usage = p.usage || {};
  const vars = {
    done, total: keys.length,
    elapsed: fmtElapsed(p.elapsed_s),
    calls: fmtCount(usage.calls || 0),
    inp: fmtCount(usage.input_tokens || 0),
  };
  if (stage) return t("analysis.live.running", { ...vars, stage });
  if (done >= vars.total) return t("analysis.live.finishing", vars);
  return t("analysis.live.generic", vars);
}

/** 阶段键的展示名：P3/P4 并行档合并，P5 渲染是独立子阶段。 */
function execStageLabel(key) {
  if (key === "P3P4") return "P3 / P4";
  if (key === "P5_render") return t("analysis.exec.render", LANG);
  const label = t(`stage.${key}`, LANG);
  return label === `stage.${key}` ? key : label;
}

/** 阶段产出的**结构化事实** → 当前语言的一句话；缺字段就退回引擎原文。 */
function stageFactText(key, ev) {
  const f = ev.facts || {};
  const has = (k) => f[k] != null;
  if (key === "P0" && has("width")) {
    const base = {
      w: f.width, h: f.height, frames: fmtCount(f.frames), dur: fmtExecDuration(f.duration_s),
    };
    // 扫描模式/旧进度没有窗口计划：只报已知的素材体检事实，不显示 "—s"。
    if (f.window_s == null && f.stride_s == null) {
      return t("analysis.exec.p0NoPlan", base);
    }
    return t("analysis.exec.p0", {
      ...base, win: f.window_s ?? "—", stride: f.stride_s ?? "—",
    });
  }
  if (key === "P1" && has("windows")) {
    return t("analysis.exec.p1", {
      windows: fmtCount(f.windows), candidates: fmtCount(f.candidates),
      spikes: fmtCount(f.spikes), parse: fmtCount(f.parse_failures),
    });
  }
  if (key === "P2" && has("candidates")) {
    return t("analysis.exec.p2", {
      candidates: fmtCount(f.candidates), escalated: fmtCount(f.escalated),
      near: fmtCount(f.near_miss), rejected: fmtCount(f.rejected),
    });
  }
  if (key === "P3P4" && Object.keys(f).length) {
    return t("analysis.exec.p34", {
      continuity: fmtCount(f.continuity_cases),
      measured: fmtCount(f.measured),
      measure: f.measure_available === false ? t("analysis.exec.measureUnavailable", LANG) : "",
    });
  }
  if (key === "P5" && has("events")) {
    return t("analysis.exec.p5", { events: fmtCount(f.events), reportable: fmtCount(f.reportable) });
  }
  if (key === "P5_render" && (f.annotated != null || f.contact_sheet != null)) {
    return t("analysis.exec.renderDone", {
      annotated: f.annotated ? t("analysis.exec.yes", LANG) : t("analysis.exec.no", LANG),
      sheet: f.contact_sheet ? t("analysis.exec.yes", LANG) : t("analysis.exec.no", LANG),
    });
  }
  if (key === "P6" && f.report != null) {
    return t("analysis.exec.p6", { langs: fmtCount(f.report_langs || 1) });
  }
  if (key === "L0" && has("spikes")) {
    return t("analysis.exec.l0", {
      spikes: fmtCount(f.spikes), coverage: fmtCount(f.coverage_s), elapsed: fmtExecDuration(f.elapsed_s),
    });
  }
  return ev.note || (t(`stage.desc.${key}`, LANG) === `stage.desc.${key}`
    ? "" : t(`stage.desc.${key}`, LANG));
}

/** 预算降档解释：结构化字段优先，避免英文界面里混入引擎中文说明。 */
function decisionText(ev) {
  const d = ev.decision || {};
  const f = ev.facts || {};
  const phase = d.phase === "preflight"
    ? t("analysis.exec.preflight", LANG) : t("analysis.exec.checkpoint", LANG);
  let text = "";
  if (d.action === "exhausted") {
    text = t("analysis.exec.exhausted", LANG);
  } else if (d.step) {
    const stepKey = `analysis.exec.step.${d.step}`;
    const step = t(stepKey, LANG) === stepKey ? d.step : t(stepKey, LANG);
    text = t("analysis.exec.degrade", { step, before: d.before || "—", after: d.after || "—" });
  }
  let usage = "";
  if (f.calls != null) {
    usage = t("analysis.exec.budgetUsage", {
      calls: fmtCount(f.calls), callBudget: fmtCount(f.call_budget),
      tokens: fmtCount(f.input_tokens), tokenBudget: fmtCount(f.token_budget),
    });
  } else if (f.estimated_calls != null) {
    usage = t("analysis.exec.preflightUsage", {
      est: fmtCount(f.estimated_calls), budget: fmtCount(f.call_budget),
    });
  }
  return { title: phase, text: [text, usage].filter(Boolean).join(" · ") };
}

function execEndText(ev) {
  const f = ev.facts || {};
  if (f.exit_code != null) {
    return t("analysis.exec.end", {
      exit: f.exit_code, events: fmtCount(f.events), calls: fmtCount(f.calls),
      inp: fmtCount(f.input_tokens), out: fmtCount(f.output_tokens),
      elapsed: fmtExecDuration(f.elapsed_s),
    });
  }
  return ev.note || "";
}

/** 任务执行过程：引擎逐条写入的阶段事实 + 预算决策 + 运行中的真实调用。 */
function executionHtml(fresh) {
  const p = fresh.platform || {};
  const s = fresh.summary || {};
  const prog = p.progress || {};
  const events = Array.isArray(prog.events) ? prog.events : [];
  const usage = p.usage || {};
  const stageUsage = p.stage_usage || {};
  const status = p.status || s.status || "";
  const rows = [];
  const index = new Map();
  let endEv = null;

  for (const ev of events) {
    if (ev.stage === "start") continue;
    if (ev.stage === "end") { endEv = ev; continue; }
    if (ev.stage === "budget") { rows.push({ kind: "decision", key: "budget", ev }); continue; }
    if (index.has(ev.stage)) {
      // 同一阶段可能先 running 后 done：保留一行，用最新状态覆盖。
      index.get(ev.stage).ev = ev;
    } else {
      const row = { kind: "stage", key: ev.stage, ev };
      index.set(ev.stage, row);
      rows.push(row);
    }
  }

  // 旧任务/演示数据没有 events：退回阶段条的事实，但不再编造阶段说明。
  if (!rows.length) {
    const raw = prog.stages || {};
    const stages = s.stages || {};
    for (const key of Object.keys(raw).length ? Object.keys(raw) : Object.keys(stages)) {
      if (["start", "end", "budget"].includes(key)) continue;
      const st = stages[key] || {};
      rows.push({
        kind: "stage", key,
        ev: {
          stage: key, state: raw[key] || st.state || "pending",
          duration_s: st.duration_s, note: st.note || "",
        },
      });
    }
  }

  const stateTone = {
    done: "green", running: "blue", failed: "red", skipped: "grey",
    pending: "grey", decision: "amber",
  };
  const rowHtml = (row) => {
    const { kind, key, ev } = row;
    if (kind === "decision") {
      const txt = decisionText(ev);
      return `<div class="exec-row decision">
        <span class="exec-dot"></span>
        <div class="exec-body">
          <div class="exec-head"><span class="exec-name">${esc(txt.title)}</span>
            <span class="pill amber">${esc(t("analysis.exec.state.decision", LANG))}</span></div>
          <div class="exec-note">${esc(txt.text)}</div>
        </div></div>`;
    }
    const state = ["done", "running", "failed", "skipped", "pending"].includes(ev.state)
      ? ev.state : "pending";
    const u = key === "P3P4"
      ? ["P3", "P4"].reduce((acc, k) => {
        const x = stageUsage[k] || {};
        acc.calls += x.calls || 0; acc.cached += x.cached || 0; return acc;
      }, { calls: 0, cached: 0 })
      : (stageUsage[key] || {});
    const meta = [];
    if (ev.duration_s != null) meta.push(fmtExecDuration(ev.duration_s));
    if (u.calls) meta.push(t("analysis.exec.stageCalls", { n: fmtCount(u.calls) }));
    if (u.cached) meta.push(t("analysis.exec.stageCached", { n: fmtCount(u.cached) }));
    const note = key === "end" ? execEndText(ev) : stageFactText(key, ev);
    return `<div class="exec-row ${state}${ev.state === "running" ? " current" : ""}">
      <span class="exec-dot"></span>
      <div class="exec-body">
        <div class="exec-head"><span class="exec-name">${esc(key === "end" ? t("analysis.exec.ended", LANG) : execStageLabel(key))}</span>
          <span class="pill ${stateTone[state] || "grey"}">${esc(t(`analysis.exec.state.${state}`, LANG))}</span>
          ${meta.length ? `<span class="hint exec-meta">${esc(meta.join(" · "))}</span>` : ""}</div>
        <div class="exec-note">${esc(note || "")}</div>
      </div></div>`;
  };

  if (endEv) rows.push({ kind: "stage", key: "end", ev: endEv });

  const elapsed = p.elapsed_s != null ? fmtExecDuration(p.elapsed_s) : "—";
  const summary = status === "queued"
    ? t("analysis.exec.queued", { n: p.queue_position || 1 })
    : t("analysis.exec.total", {
      elapsed,
      calls: fmtCount(usage.calls || 0), cached: fmtCount(usage.cached || 0),
      inp: fmtCount(usage.input_tokens || 0), out: fmtCount(usage.output_tokens || 0),
    });

  return `<div class="exec-panel">
    <div class="exec-summary">
      <div><div class="exec-title">${esc(t("analysis.exec.title", LANG))}</div>
        <div class="hint">${esc(t("analysis.exec.lead", LANG))}</div></div>
      <span class="hint exec-total">${esc(summary)}</span>
    </div>
    ${rows.length ? `<div class="exec-list">${rows.map(rowHtml).join("")}</div>`
      : `<div class="hint" style="margin-top:8px;">${esc(t("analysis.exec.empty", LANG))}</div>`}
    <div class="exec-latest" id="exec-latest-call"></div>
  </div>`;
}

/** 扫描只有 P0 + L0；不要把 P2–P6 画成"永远 pending 的模型阶段"。 */
function scanStageBar(progress) {
  const raw = progress?.stages || {};
  const started = progress?.stage_started || {};
  const ended = progress?.stage_ended || {};
  return ["P0", "L0"].map((k, i) => {
    const state = ["done", "running", "failed", "skipped", "pending"].includes(raw[k]) ? raw[k] : "pending";
    const mark = state === "done" ? "✓" : state === "failed" ? "!" : state === "skipped" ? "–" : String(i);
    const dur = started[k] != null && ended[k] != null
      ? `<span class="hint" style="display:block;font-size:9.5px;">${(ended[k] - started[k]).toFixed(1)}s</span>` : "";
    return `<div class="pstage ${state}"><span class="dot">${mark}</span><span class="k">${esc(t("stage." + k, LANG))}</span>${dur}</div>
      ${i === 0 ? `<span class="stage-line ${state === "done" ? "done" : ""}"></span>` : ""}`;
  }).join("");
}

/** 给卡片渲染器准备与对话卡同形状的数据（步骤/参数/阶段用量）。 */
function detailsCard(fresh) {
  const p = fresh.platform || {};
  const s = fresh.summary || {};
  const isScan = (p.mode || "") === "scan";
  const prog = p.progress || {};
  const raw = prog.stages || {};
  let ordered;
  if (isScan) {
    ordered = ["P0", "L0"].map((k) => {
      const t0 = prog.stage_started?.[k];
      const t1 = prog.stage_ended?.[k];
      return {
        key: k, state: raw[k] || "pending", parallel: false,
        duration_s: t0 != null && t1 != null ? Math.round((t1 - t0) * 10) / 10 : null,
      };
    });
  } else {
    const started = prog.stage_started || {};
    const ended = prog.stage_ended || {};
    const durationFor = (k) => {
      const src = (k === "P3" || k === "P4") ? "P3P4" : k;
      const t0 = started[src], t1 = ended[src];
      return t0 != null && t1 != null ? Math.round((t1 - t0) * 10) / 10 : null;
    };
    ordered = ["P0", "P1", "P2", "P3", "P4", "P5", "P6"].map((k) => {
      const st = s.stages?.[k] || { state: "pending", duration_s: null };
      return { key: k, ...st, duration_s: st.duration_s ?? durationFor(k) };
    });
  }
  return {
    type: "pipeline", status: p.status || s.status || "", mode: p.mode || "analyze",
    stages: ordered,
    plan: fresh.pkg?.plan || p.plan || prog.plan || {},
    pipeline: prog.pipeline || {},
    stage_usage: p.stage_usage || {},
    stub_generated: !!(fresh.pkg?.stub_generated || s.stub_generated),
  };
}

function eventWindow(ev) {
  if (ev.t_contact_est != null) return `${fmtTime(ev.t_start)}–${fmtTime(ev.t_end)}`;
  return ev.t_end != null && ev.t_end !== ev.t_start
    ? `${fmtTime(ev.t_start)}–${fmtTime(ev.t_end)}` : fmtTime(ev.t_start);
}

export async function view(ctx) {
  const taskId = ctx.taskId;
  if (!taskId) { location.href = "history.html"; return; }
  let detail;
  try { detail = await getTask(taskId, { force: true }); } catch (err) {
    ctx.main.innerHTML = notice(esc(t("analysis.notFound")), "bad");
    return;
  }
  const summary = detail.summary || {};
  const platform = detail.platform || summary.platform || {};
  const pkg = detail.pkg || null;
  const stages = summary.stages || {};
  const videoName = summary.video?.name || taskId;
  ctx.setTitle(`${t("analysis.title")} · ${videoName}`, `${t("analysis.task")} ${taskId}`);

  const events = (pkg?.events || []).slice();
  let selectedId = new URLSearchParams(location.search).get("event") || events[0]?.event_id || "";
  const dispositions = new Map((detail.dispositions || []).map((d) => [d.event_id, d]));
  let player = null;

  const dispoLabel = (action) => t(`disp.${action}`, LANG);

  function selectedEvent() {
    return events.find((e) => e.event_id === selectedId) || events[0] || null;
  }

  function renderAside() {
    const ev = selectedEvent();
    const aside = ctx.main.querySelector("#aside");
    if (!aside) return;
    if (!ev) {
      aside.innerHTML = `<div class="evidence-card panel"><div class="bd empty-state" style="padding:26px 16px;">
        <div class="big-ic">${icon("search", { size: 22 })}</div>
        <h3>${esc(t("analysis.noEvents"))}</h3><p>${esc(t("analysis.noEventsHint"))}</p></div></div>
        <a class="btn ghost" href="${evidenceExportUrl(taskId)}">${icon("download", { size: 14 })}${esc(t("analysis.export"))}</a>`;
      return;
    }
    const complete = !!ev.evidence?.measurement || ["L4", "L3b"].includes(ev.reached_level);
    const disp = dispositions.get(ev.event_id);
    const frames = (ev.evidence?.frames || []).filter((f) => typeof f === "string").slice(0, 5);
    const measurement = (pkg.measurements || []).find((m) => m.event_id === ev.event_id) || null;
    const gap = measurement?.gap_series?.values || [];
    const stats = pkg.stats || {};
    const models = (stats.models_used || []).filter(Boolean);
    const prompts = (stats.prompt_versions_used || []).filter(Boolean);
    const textLang = pkg.lang && pkg.lang !== LANG;

    aside.innerHTML = `
      <div class="evidence-card panel"><div class="bd" style="padding:18px;">
        <div class="event-head">
          <span class="sev ${ev.severity === "high" ? "high" : ev.severity === "medium" ? "medium" : "low"}">${ev.severity === "high" ? "P1" : ev.severity === "medium" ? "P2" : "P3"}</span>
          <span class="event-title">${esc(LANG === "en" ? ev.name_en || ev.type : ev.name_zh || ev.type)}</span>
          <span class="evidence-chip ${complete ? "" : "warn"}">${esc(complete ? t("analysis.evidenceComplete") : t("analysis.evidencePartial"))}</span>
          ${ev.state === "suspected" ? `<span class="evidence-chip warn">${esc(t("analysis.suspected"))}</span>` : ""}
        </div>
        <div class="meta-row">
          <span><span class="k">${esc(t("analysis.evTime"))}</span><b>${esc(eventWindow(ev))}</b></span>
          <span><span class="k">${esc(t("analysis.evConf"))}</span><b>${ev.confidence != null ? Number(ev.confidence).toFixed(2) : "—"}</b></span>
        </div>
        ${(ev.entities || []).length ? `<div class="hint" style="margin-top:8px;">${esc(t("analysis.evSubject"))}：${esc((ev.entities || []).map((e) => e.desc).join(" / "))}</div>` : ""}
        ${textLang ? `<div class="hint" style="margin-top:8px;">${esc(t("analysis.textLang", { lang: pkg.lang === "en" ? t("common.langEn") : t("common.langZh") }))}</div>` : ""}
      </div></div>

      <div class="evidence-card panel"><div class="bd" style="padding:16px;">
        <div class="row" style="justify-content:space-between;"><h4>${esc(t("analysis.frames"))}</h4>
          <span class="sub">${esc(t("analysis.framesHint"))}</span></div>
        <div class="frame-strip">
          ${frames.length ? frames.map((f, i) => {
            const name = String(f).split("/").pop();
            return `<button class="frame-thumb ${i === 0 ? "on" : ""}" data-frame="${esc(name)}">
              <img loading="lazy" alt="" src="${framesBase({ id: taskId })}${encodeURIComponent(name)}"
                onerror="this.parentNode.style.display='none'">
              <span class="t">${esc(fmtTime(frameSeconds(name) ?? ev.t_start))}</span></button>`;
          }).join("") : `<div class="hint">${esc(t("analysis.measureNone"))}</div>`}
        </div>
      </div></div>

      <div class="evidence-card panel"><div class="bd" style="padding:16px;">
        <div class="row" style="justify-content:space-between;"><h4>${esc(t("analysis.measure"))}</h4>
          <span class="sub">${measurement ? esc(t("analysis.measureMethod", { m: measurement.method || "—" })) : ""}</span></div>
        ${measurement ? sparkline(gap, { w: 300, h: 64 }) : `<div class="hint" style="margin-top:8px;">${esc(t("analysis.measureNone"))}</div>`}
        ${measurement ? `<div class="measure-row">
          <span>gap_end ${measurement.gap_px_end != null ? `${Number(measurement.gap_px_end).toFixed(1)} px` : "—"}</span>
          <span>confidence ${measurement.confidence != null ? Number(measurement.confidence).toFixed(2) : "—"}</span>
          <span>${esc(measurement.verdict || "")}</span></div>` : ""}
      </div></div>

      <div class="evidence-card panel voice-card"><div class="bd" style="padding:16px;">
        <h4>${esc(t("analysis.voice"))}</h4>
        ${ev.rationale ? `<p>${esc(ev.rationale)}</p>` : `<p class="hint" style="font-style:normal;">${esc(t("analysis.voiceNone"))}</p>`}
        ${(ev.rationale || models.length) ? `<div class="meta">${esc(t("analysis.voiceMeta", {
          model: models.length ? models.join(", ") : "—",
          prompt: prompts.length ? prompts.join(", ") : "—",
        }))}</div>` : ""}
      </div></div>

      <div class="evidence-card panel"><div class="bd" style="padding:14px;">
        <div class="hint" style="margin-bottom:8px;">${esc(disp ? t("analysis.dispo.now", { v: dispoLabel(disp.action) }) : t("analysis.dispo.none"))}</div>
        <div class="dispo-grid">
          <button class="btn primary" data-dispo="review">${esc(t("analysis.actReview"))}</button>
          <button class="btn" data-dispo="false_positive">${esc(t("analysis.actFalse"))}</button>
          <button class="btn" data-dispo="reviewed">${esc(t("analysis.actDone"))}</button>
          <a class="btn ghost" href="${evidenceExportUrl(taskId)}">${esc(t("analysis.actExport"))}</a>
        </div>
        <div class="hint" style="margin-top:10px;">${esc(t("analysis.dispo.audit"))}</div>
      </div></div>`;

    aside.querySelectorAll("[data-frame]").forEach((b) => {
      b.onclick = () => {
        const tt = frameSeconds(b.dataset.frame);
        if (tt != null && player) player.seek(tt);
        aside.querySelectorAll(".frame-thumb").forEach((x) => x.classList.toggle("on", x === b));
      };
    });
    aside.querySelectorAll("[data-dispo]").forEach((b) => {
      b.onclick = async () => {
        if (!canWrite()) { ctx.notice(esc(t("analysis.dispo.fail")), "warn"); return; }
        b.disabled = true;
        try {
          const r = await setDisposition(taskId, ev.event_id, b.dataset.dispo);
          dispositions.set(ev.event_id, r.disposition);
          ctx.notice(esc(t("analysis.dispo.ok", { v: dispoLabel(b.dataset.dispo) })), "ok");
          renderAside();
        } catch (err) {
          b.disabled = false;
          ctx.notice(`${esc(t("analysis.dispo.fail"))}：${esc(err && err.message ? err.message : String(err))}`, "bad");
        }
      };
    });
  }

  const modeTabs = ["play", "frame", "scan"].map((k) =>
    `<button class="mode-tab ${k === "play" ? "on" : ""}" data-mode="${k}">${icon(k === "play" ? "video" : k === "frame" ? "frames" : "scan", { size: 14 })}${esc(t(`analysis.mode.${k}`))}</button>`).join("");
  const stagebarHtml = platform.mode === "scan"
    ? scanStageBar(platform.progress)
    : stageBar(stages);

  ctx.main.innerHTML = `
  <div class="workbench">
    <section class="workbench-main">
      <div class="panel stage-bar"><div class="bd" style="padding:13px 18px;">
        <div class="stage-track" id="stagebar">${stagebarHtml}</div>
        <div class="hint" id="analysis-live">${esc(liveLine(detail))}</div>
        <div id="analysis-execution">${executionHtml(detail)}</div>
        <div id="analysis-steps">${pipelineDetailsHtml(detailsCard(detail), { open: true })}</div>
      </div></div>
      <div class="mode-tabs" id="modes">${modeTabs}</div>
      <div class="player-host" id="playerHost"></div>
      ${pkg?.stub_generated ? `<div class="notice bad">${esc(t("analysis.stub"))}</div>` : ""}
      ${!pkg?.stub_generated && platform.mode === "scan"
        ? `<div class="notice warn">${esc(t("analysis.scanOnly"))}</div>` : ""}
      ${platform.status === "running" || platform.status === "queued"
        ? `<div class="notice warn">${esc(t("analysis.running"))}</div>` : ""}
      ${platform.status === "failed" ? `<div class="notice bad">${esc(t("analysis.failed", { reason: platform.error || summary.status_note || "—" }))}</div>` : ""}
      ${!pkg && platform.status !== "failed" ? `<div class="notice warn">${esc(t("analysis.noPackage"))}</div>` : ""}
      <div id="analysis-calls"></div>
    </section>
    <aside class="workbench-aside" id="aside"></aside>
  </div>`;

  if (events.length > 1) {
    // 多事件时给一个紧凑选择器（原型单事件；多事件不能藏在 URL 里猜）
    const bar = document.createElement("div");
    bar.className = "mode-tabs";
    bar.style.marginTop = "-4px";
    bar.innerHTML = `<span class="hint" style="align-self:center;">${esc(t("analysis.eventPick"))}</span>` +
      events.map((ev) => `<button class="mode-tab ${ev.event_id === selectedId ? "on" : ""}" data-event="${esc(ev.event_id)}">
        <span class="sev ${ev.severity === "high" ? "high" : ev.severity === "medium" ? "medium" : "low"}" style="height:18px;padding:0 6px;">${ev.severity === "high" ? "P1" : ev.severity === "medium" ? "P2" : "P3"}</span>
        ${esc(LANG === "en" ? ev.name_en || ev.type : ev.name_zh || ev.type)}</button>`).join("");
    ctx.main.querySelector(".workbench-main").insertBefore(bar, ctx.main.querySelector("#playerHost"));
    bar.addEventListener("click", (e) => {
      const b = e.target.closest("[data-event]");
      if (!b) return;
      selectedId = b.dataset.event;
      bar.querySelectorAll("[data-event]").forEach((x) => x.classList.toggle("on", x === b));
      renderAside();
    });
  }

  renderAside();

  if (pkg) {
    const host = ctx.main.querySelector("#playerHost");
    player = createPlayer(host, {
      pkg,
      videoUrl: mediaUrl({ id: taskId }),
      framesBase: framesBase({ id: taskId }),
      lang: LANG,
    });
    // 观演台自带的镜头切换隐藏，用工作台的三模式统一控制（原型 S4）
    const innerTabs = host.querySelector(".lens-tabs");
    if (innerTabs) innerTabs.style.display = "none";
    ctx.main.querySelectorAll("#modes [data-mode]").forEach((b) => {
      b.onclick = () => {
        ctx.main.querySelectorAll("#modes .mode-tab").forEach((x) => x.classList.toggle("on", x === b));
        player.setLens(b.dataset.mode);
      };
    });
  } else {
    ctx.main.querySelector("#playerHost").innerHTML = "";
    ctx.main.querySelectorAll("#modes .mode-tab").forEach((b) => { b.disabled = true; });
  }

  function renderLatestCall(calls) {
    const host = document.getElementById("exec-latest-call");
    if (!host) return;
    const c = (calls || [])[calls.length - 1];
    if (!c) { host.innerHTML = ""; return; }
    const windowText = c.window_start != null
      ? `${Number(c.window_start).toFixed(1)}–${Number(c.window_end).toFixed(1)}s` : "—";
    const status = !c.ok ? t("analysis.calls.failed")
      : c.parse_failed ? t("analysis.calls.parseFail")
        : c.cached ? t("analysis.calls.hit") : t("analysis.calls.live");
    const tone = !c.ok ? "red" : c.parse_failed ? "amber" : c.cached ? "grey" : "green";
    host.innerHTML = `<span class="hint">${esc(t("analysis.exec.latestCall", LANG))}：</span>
      <span class="mono">${esc(c.stage || "—")} · ${esc(windowText)} · ${c.latency_s != null ? Number(c.latency_s).toFixed(2) + "s" : "—"} · ${Number(c.input_tokens || 0)}/${Number(c.output_tokens || 0)} token</span>
      <span class="pill ${tone}">${esc(status)}</span>`;
  }

  async function renderCalls() {
    const host = ctx.main.querySelector("#analysis-calls");
    if (!host) return;
    // 预览/演示数据面没有 /api/tasks/{id}/calls；不要发一个注定 404 的请求，
    // 也不要把"没有台账接口"显示成"没有调用"。
    if (Store.mode !== "api") {
      renderLatestCall([]);
      host.innerHTML = card(t("analysis.calls.title"),
        `<div class="hint-ink">${esc(t("analysis.calls.preview", LANG))}</div>`);
      return;
    }
    try {
      const d = await taskCalls(taskId);
      renderLatestCall(d.calls || []);
      const totals = d.totals || {};
      const rows = (d.calls || []).map((c) => `<tr>
        <td class="mono">${esc(c.stage || "—")}</td>
        <td class="mono">${esc(c.model || "—")}</td>
        <td class="mono">${c.window_start != null ? `${Number(c.window_start).toFixed(1)}–${Number(c.window_end).toFixed(1)}s` : "—"}</td>
        <td class="mono">${Number(c.input_tokens || 0)} / ${Number(c.output_tokens || 0)}</td>
        <td class="mono">${c.latency_s != null ? `${Number(c.latency_s).toFixed(2)}s` : "—"}</td>
        <td>${c.cached ? esc(t("analysis.calls.hit")) : esc(t("analysis.calls.live"))}</td>
        <td>${!c.ok ? esc(t("analysis.calls.failed"))
          : c.parse_failed ? esc(t("analysis.calls.parseFail")) : esc(t("analysis.calls.ok"))}</td>
      </tr>`).join("");
      host.innerHTML = card(t("analysis.calls.title"), `
        <div class="hint" style="margin-bottom:8px;">${esc(t("analysis.calls.lead"))}</div>
        ${!d.complete && d.note ? `<div class="notice warn" style="margin-bottom:8px;">${esc(d.note)}</div>` : ""}
        ${rows ? `<div class="cfg-tblwrap"><table class="tbl">
          <thead><tr><th>${esc(t("analysis.calls.stage"))}</th><th>${esc(t("analysis.calls.model"))}</th>
            <th>${esc(t("analysis.calls.window"))}</th><th>${esc(t("analysis.calls.tokens"))}</th>
            <th>${esc(t("analysis.calls.latency"))}</th>
            <th>${esc(t("analysis.calls.cache"))}</th><th>${esc(t("analysis.calls.result"))}</th></tr></thead>
          <tbody>${rows}</tbody></table></div>
          <div class="hint" style="margin-top:8px;">${esc(t("analysis.calls.totals", {
            calls: totals.calls || 0, cached: totals.cached || 0, failed: totals.failed || 0,
            inp: totals.input_tokens || 0, out: totals.output_tokens || 0,
          }))}</div>` : `<div class="hint-ink">${esc(d.note || t("analysis.calls.empty"))}</div>`}`);
    } catch (e) {
      host.innerHTML = card(t("analysis.calls.title"), notice(esc(e && e.message ? e.message : String(e)), "bad"));
    }
  }
  renderCalls();

  // 运行中：只重绘阶段条与实时状态行，不重建播放器；完成/失败后整页刷新一次挂上产物。
  if (["queued", "running"].includes(platform.status)) {
    const timer = setInterval(async () => {
      if (document.hidden) return;
      try {
        const fresh = await getTask(taskId, { force: true });
        const st = fresh.platform?.status;
        const freshPlatform = fresh.platform || {};
        const bar = document.getElementById("stagebar");
        if (bar) {
          bar.innerHTML = freshPlatform.mode === "scan"
            ? scanStageBar(freshPlatform.progress)
            : stageBar(fresh.summary?.stages || {});
        }
        const live = document.getElementById("analysis-live");
        if (live) live.textContent = liveLine(fresh);
        const exec = document.getElementById("analysis-execution");
        if (exec) exec.innerHTML = executionHtml(fresh);
        const steps = document.getElementById("analysis-steps");
        if (steps) steps.innerHTML = pipelineDetailsHtml(detailsCard(fresh), { open: true });
        // 台账也是执行过程的一部分：运行中每拍都重读，界面能看到第几笔调用正在发生。
        renderCalls();
        if (st && st !== "queued" && st !== "running") { clearInterval(timer); location.reload(); }
      } catch { /* 网络抖动下次再试 */ }
    }, 2000);
  }
}
