/* ============================================================================
   S4 AR 分析工作台 · 原型 prototypes/analysis.html
   - P0–P6 阶段条（事实来自产物；运行中用进度文件，且**不编造耗时**）
   - 三模式（实时播放 / 逐帧分析 / 扫描分析）→ 复用观演台内核 player.js
   - 右侧证据三元组：关键帧序列 / 测量曲线与数值 / 模型原话
   - 一键处置（建议人工复核 / 误报 / 已复核 / 导出证据），处置写审计、不改原始分析
   ========================================================================== */
import { t, LANG, registerDict } from "../i18n.js?v=20261028a";
import { Store, getTask, setDisposition, evidenceExportUrl, mediaUrl, framesBase, canWrite, taskCalls, getTaskAgentRun, artifactUrl } from "../api.js?v=20261118d";
import { icon, esc, notice, sparkline, card, localizeText, localizeDesc } from "../ui.js?v=20261120a";
import { pipelineDetailsHtml } from "../cards.js?v=20261120a";
import { createPlayer } from "../player.js?v=20261028a";
import { mountAgentEvidence } from "../evidence.js";

registerDict({
  zh: {
    "analysis.title": "AR 证据工作台",
    "analysis.mode.play": "实时播放",
    "analysis.mode.frame": "逐帧分析",
    "analysis.mode.scan": "扫描分析",
    "analysis.src.annotated": "标注视频（统计 HUD）",
    "analysis.src.original": "原始视频",
    "analysis.evidence": "证据三元组",
    "analysis.frames": "关键帧序列",
    "analysis.framesHint": "点击跳转时刻",
    "analysis.measure": "测量数值与曲线",
    "analysis.measureMethod": "方法：{m}",
    "analysis.measureUnbound": "L4 测量对象由小模型自动选取，尚未绑定到事件当事人；曲线只描述这两个目标的相对运动，画面中的「测量目标 A/B」不代表事故当事方。",
    "analysis.gapMin": "最小间隙",
    "analysis.gapEnd": "终点间隙",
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
    "analysis.conclusionLabel": "结论",
    "analysis.categoryLegacy": "旧产物未含事故类别；重新分析后显示具体分类。",
    "analysis.actReview": "建议人工复核",
    "analysis.actFalse": "标记误报",
    "analysis.actDone": "标记已复核",
    "analysis.actExport": "导出证据",
    "analysis.openReport": "打开分析报告",
    "analysis.taskList": "任务列表",
    "analysis.reportPending": "报告将在分析完成后生成",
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
    "analysis.agentPlan": "Agent 计划与进度",
    "analysis.agentPlan.none": "该任务没有 Agent 计划记录（旧任务或直接提交的任务）。",
    "analysis.agentPlan.status": "计划状态",
    "analysis.agentPlan.step": "步骤",
    "analysis.agentPlan.pending": "待执行",
    "analysis.agentPlan.done": "已完成",
    "analysis.agentPlan.failed": "失败",
    "analysis.agentPlan.note": "计划已确认；实际执行由既有 P0–P6 管线承接，阶段进度见上方执行条。",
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
    // 台账管线（013/014）阶段产出：只报引擎实测计数
    "analysis.exec.statsScan": "采样 {samples} 帧 · 车辆轨迹 {tracks} 条 · 素材 {dur}",
    "analysis.exec.zoneScan": "采样 {samples} 帧 · 素材 {dur}",
    "analysis.exec.statsLedger": "车辆 {vehicles} 辆 · 有停车段 {stopped} 辆 · 大模型复核 {calls} 次",
    "analysis.exec.zoneLedger": "闯入事件 {events} 起 · 人员轨迹 {tracks} 条 · 列车区间 {train} 段",
    "analysis.exec.flowCrops": "取证截图 {crops} 张{calls}",
    "analysis.exec.flowCalls": " · 大模型裁决 {calls} 次",
    "analysis.exec.flowReport": "中英双语报告各一份",
    "analysis.exec.flowHudDone": "标注视频已生成",
    "analysis.exec.flowHudFailed": "标注渲染失败（{reason}），台账与报告仍有效",
    "analysis.flow.banner": "统计任务只产出逐车台账与报告，不做事件结论；完成度看台账摘要。",
    "analysis.flow.bannerZone": "监测任务只产出闯入事件时间线与巡检记录，不做事故结论。",
    "analysis.flow.zeroEvents": "本次监测未检出闯入事件（时间线为空是实测结果，不是渲染失败）",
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
    "analysis.src.annotated": "Annotated video (stats HUD)",
    "analysis.src.original": "Original video",
    "analysis.evidence": "Evidence triad",
    "analysis.frames": "Key-frame sequence",
    "analysis.framesHint": "Click to jump",
    "analysis.measure": "Measurements & curve",
    "analysis.measureMethod": "Method: {m}",
    "analysis.measureUnbound": "The L4 measurement targets are auto-selected and are not yet bound to the event parties; the curve only describes these two targets. “Measurement target A/B” in the video is not an identification of the parties.",
    "analysis.gapMin": "Minimum gap",
    "analysis.gapEnd": "Final gap",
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
    "analysis.conclusionLabel": "Conclusion",
    "analysis.categoryLegacy": "Legacy artifact has no accident category; re-run analysis to show the specific classification.",
    "analysis.actReview": "Request human review",
    "analysis.actFalse": "Mark false positive",
    "analysis.actDone": "Mark reviewed",
    "analysis.actExport": "Export evidence",
    "analysis.openReport": "Open analysis report",
    "analysis.taskList": "Task list",
    "analysis.reportPending": "The report is generated when analysis finishes",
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
    "analysis.exec.statsScan": "{samples} sampled frames · {tracks} vehicle tracks · {dur} of source",
    "analysis.exec.zoneScan": "{samples} sampled frames · {dur} of source",
    "analysis.exec.statsLedger": "{vehicles} vehicles · {stopped} with stop segments · {calls} model adjudications",
    "analysis.exec.zoneLedger": "{events} intrusions · {tracks} person tracks · {train} train intervals",
    "analysis.exec.flowCrops": "{crops} evidence crops{calls}",
    "analysis.exec.flowCalls": " · {calls} model adjudications",
    "analysis.exec.flowReport": "bilingual report (zh + en)",
    "analysis.exec.flowHudDone": "annotated video rendered",
    "analysis.exec.flowHudFailed": "render failed ({reason}); ledger and report remain valid",
    "analysis.flow.banner": "A statistics run yields a per-vehicle ledger and a report — no event verdicts; completion is shown by the ledger summary.",
    "analysis.flow.bannerZone": "A monitoring run yields an intrusion timeline and a patrol record — no incident verdicts.",
    "analysis.flow.zeroEvents": "No intrusion was detected in this run (an empty timeline is a measured result, not a render failure)",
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
    "analysis.agentPlan": "Agent plan & progress",
    "analysis.agentPlan.none": "This task has no Agent plan record (legacy task or direct submission).",
    "analysis.agentPlan.status": "Plan status",
    "analysis.agentPlan.step": "Steps",
    "analysis.agentPlan.pending": "Pending",
    "analysis.agentPlan.done": "Done",
    "analysis.agentPlan.failed": "Failed",
    "analysis.agentPlan.note": "The plan was confirmed; execution is carried by the existing P0–P6 pipeline. See the execution bar above for stage progress.",
  },
});

const ORDER = ["P0", "P1", "P2", "P3", "P4", "P5", "P6"];
//: 台账管线（013 流量统计 / 014 区域监测）的阶段顺序；顺序以服务端对象键序为准
const FLOW_ORDER = ["scan", "ledger", "crops", "report", "hud"];
let HAZARD = false;
/** 当前任务的模式（平台任务行给出）：stats/zone 任务没有 P0–P6 阶段，
 *  阶段条、执行行、步骤表都必须换一套词汇（2026-10-26 用户实测："跑完还显示进行中"）。 */
let MODE = "analyze";
const isFlowMode = (m = MODE) => m === "statistics" || m === "monitoring";
const freshFreshMode = (fresh) =>
  fresh?.platform?.mode || fresh?.summary?.platform?.mode || MODE;
function flowKeys(stages) {
  const keys = Object.keys(stages || {});
  const order = keys.filter((k) => FLOW_ORDER.includes(k));
  return order.length ? order : (isFlowMode() ? FLOW_ORDER : []);
}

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
/** 严重度用可读分级，不再把内部 P1/P2/P3 当结论展示。 */
function sevName(s) {
  return t(`sev.${s === "high" ? "high" : s === "medium" ? "medium" : "low"}`);
}
/** 后端生成的事故类别；旧产物没有该字段时退回事件名，并提示重跑。 */
function eventCategory(ev) {
  return (LANG === "en" ? ev.category_en : ev.category_zh)
    || (LANG === "en" ? ev.name_en : ev.name_zh) || ev.type;
}
function hasCategory(ev) {
  return !!(LANG === "en" ? ev.category_en : ev.category_zh);
}
function stageBar(stages) {
  const map = stages || {};
  const order = map.L1 || (map.L0 && !map.P1) ? ["P0", "L0", "L1", "P2", "P6"] : ORDER;
  return order.map((k, i) => {
    const st = map[k] || { state: "pending" };
    const state = ["done", "running", "failed", "skipped", "pending"].includes(st.state) ? st.state : "pending";
    const mark = state === "done" ? "✓" : state === "failed" ? "!" : state === "skipped" ? "–" : String(i);
    const dur = st.duration_s != null ? `<span class="hint" style="display:block;font-size:9.5px;">${st.duration_s.toFixed(1)}s</span>` : "";
    const lineCls = state === "done" && ["done", "skipped"].includes(map[order[i + 1]]?.state) ? "done"
      : state === "done" ? "active" : "";
    return `<div class="pstage ${state}"><span class="dot">${mark}</span><span class="k">${k}</span>${dur}</div>
      ${i < order.length - 1 ? `<span class="stage-line ${lineCls}"></span>` : ""}`;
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
  const flow = isFlowMode(p.mode || "");
  const keys = isScan ? ["P0", "L0"] : flow ? flowKeys(fresh.summary?.stages) : ORDER;
  const stages = isScan || flow ? (p.progress?.stages || {}) : (fresh.summary?.stages || {});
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
  if (HAZARD && key === "P2") return t("stage.P2.hazard", LANG);
  if (FLOW_ORDER.includes(key)) return t(`stage.flow.${key}`, LANG);
  const label = t(`stage.${key}`, LANG);
  return label === `stage.${key}` ? key : label;
}

/** 阶段产出的**结构化事实** → 当前语言的一句话；缺字段就退回引擎原文。 */
function stageFactText(key, ev) {
  const f = ev.facts || {};
  const has = (k) => f[k] != null;
  // 台账管线（013/014）：只报引擎写入的实测计数；没有结构化事实就退回引擎原文
  if (key === "scan" && has("samples")) {
    const base = { samples: fmtCount(f.samples), dur: fmtExecDuration(f.duration_s) };
    return MODE === "monitoring"
      ? t("analysis.exec.zoneScan", base)
      : t("analysis.exec.statsScan", { ...base, tracks: fmtCount(f.vehicle_tracks) });
  }
  if (key === "ledger" && (has("vehicles") || has("events"))) {
    return MODE === "monitoring"
      ? t("analysis.exec.zoneLedger", {
        events: fmtCount(f.events), tracks: fmtCount(f.tracks),
        train: fmtCount(f.train_intervals),
      })
      : t("analysis.exec.statsLedger", {
        vehicles: fmtCount(f.vehicles), stopped: fmtCount(f.stopped),
        calls: fmtCount(f.calls),
      });
  }
  if (key === "crops" && has("crops")) {
    return t("analysis.exec.flowCrops", {
      crops: fmtCount(f.crops),
      calls: f.calls ? t("analysis.exec.flowCalls", { calls: fmtCount(f.calls) }) : "",
    });
  }
  if (key === "report" && has("langs")) {
    return t("analysis.exec.flowReport");
  }
  if (key === "hud" && has("hud")) {
    return f.hud === "rendered"
      ? t("analysis.exec.flowHudDone")
      : t("analysis.exec.flowHudFailed", { reason: String(f.hud).replace(/^failed:\s*/, "") });
  }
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
  return localizeText(ev.note || "", LANG) || (t(`stage.desc.${key}`, LANG) === `stage.desc.${key}`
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
  return localizeText(ev.note || "", LANG);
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

/** 台账管线的阶段条：状态与耗时都取自归一后的进度事实（含旧任务的兼容归一）。 */
function flowStageBar(progress, stages) {
  const raw = (progress && Object.keys(progress.stages || {}).length)
    ? progress.stages : null;
  const started = progress?.stage_started || {};
  const ended = progress?.stage_ended || {};
  return flowKeys(stages || raw || {}).map((k, i, arr) => {
    const st = stages?.[k] || {};
    const state = raw?.[k] || st.state || "pending";
    const shown = ["done", "running", "failed", "skipped", "pending"].includes(state) ? state : "pending";
    const mark = shown === "done" ? "✓" : shown === "failed" ? "!" : shown === "skipped" ? "–" : String(i);
    // 耗时优先用归一后的阶段事实（stages），退回进度文件的实测起止
    let dur = st.duration_s != null ? Number(st.duration_s) : null;
    if (dur == null && started[k] != null && ended[k] != null) dur = ended[k] - started[k];
    const durHtml = dur != null
      ? `<span class="hint" style="display:block;font-size:9.5px;">${dur.toFixed(1)}s</span>` : "";
    return `<div class="pstage ${shown}"><span class="dot">${mark}</span>
      <span class="k">${esc(t("stage.flow." + k, LANG))}</span>${durHtml}</div>
      ${i < arr.length - 1 ? `<span class="stage-line ${shown === "done" ? "done" : ""}"></span>` : ""}`;
  }).join("");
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
  const flow = isFlowMode(p.mode || "");
  const prog = p.progress || {};
  const raw = prog.stages || {};
  let ordered;
  if (flow) {
    // 台账管线：有序阶段来自服务端 summary.stages（mode 感知），键序即执行顺序
    const sv = s.stages || {};
    ordered = flowKeys(sv).map((k) => ({ key: k, ...(sv[k] || { state: "pending", duration_s: null }) }));
  } else if (isScan) {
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
    const planStages = prog.plan?.stages || fresh.pkg?.plan?.stages || [];
    const order = planStages.includes("L1")
      ? ["P0", "L0", "L1", "P2", "P6"]
      : ["P0", "P1", "P2", "P3", "P4", "P5", "P6"];
    ordered = order.map((k) => {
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
  try { detail = await getTask(taskId, { force: true });
    HAZARD = !!(detail.pkg?.plan?.stages || []).includes("L1");
    MODE = detail.platform?.mode || detail.summary?.platform?.mode || "analyze";
  } catch (err) {
    ctx.main.innerHTML = notice(esc(t("analysis.notFound")), "bad");
    return;
  }
  const summary = detail.summary || {};
  const platform = detail.platform || summary.platform || {};
  const pkg = detail.pkg || null;
  // 画面源：产物里有标注视频（AR HUD 已烧录）时默认播标注版，可切回原始视频；
  // URL 参数 `src=original|annotated` 显式选择（切换即整页重载，播放器重建，原型从简）。
  const hasAnnotated = !!(summary.has && summary.has.annotated);
  const srcParam = new URLSearchParams(location.search).get("src");
  const useAnnotated = hasAnnotated && srcParam !== "original";
  const videoSrc = useAnnotated
    ? artifactUrl(ctx.taskId, "video_annotated.mp4")
    : mediaUrl({ id: taskId });
  const stages = summary.stages || {};
  const videoName = summary.video?.name || taskId;
  ctx.setTitle(`${t("analysis.title")} · ${videoName}`, `${t("analysis.task")} ${taskId}`);

  const contextBar = () => `<div class="context-bar">
    <div class="crumbs">
      <a href="history.html">${esc(t("nav.tasks"))}</a><span class="sep">/</span>
      <span class="now">${esc(videoName)}</span><span class="sep">/</span>
      <span class="now">${esc(t("analysis.title"))}</span>
    </div>
    <div class="spacer"></div>
    <div class="actions">
      <a class="btn sm ghost" href="search.html">${icon("search", { size: 14 })}${esc(t("nav.search"))}</a>
      <a class="btn sm ghost" href="history.html">${esc(t("analysis.taskList"))}</a>
      ${summary.has?.report
        ? `<a class="btn sm primary" href="report.html?id=${encodeURIComponent(taskId)}">${icon("report", { size: 14 })}${esc(t("analysis.openReport"))}</a>`
        : `<span class="hint">${esc(t("analysis.reportPending"))}</span>`}
    </div>
  </div>`;

  const events = (pkg?.events || []).slice();
  let selectedId = new URLSearchParams(location.search).get("event") || events[0]?.event_id || "";
  const dispositions = new Map((detail.dispositions || []).map((d) => [d.event_id, d]));
  let player = null;

  const dispoLabel = (action) => t(`disp.${action}`, LANG);

  function selectedEvent() {
    return events.find((e) => e.event_id === selectedId) || events[0] || null;
  }

  /** 打开事件时定位到碰撞/最小间隙时刻，而不是候选窗起点——
   *  L4 种子可能落在窗中段，停在 0.05s 会看不到任何框。 */
  function eventFocusTime(ev) {
    if (!ev) return 0;
    if (ev.t_contact_est != null) return ev.t_contact_est;
    const m = (pkg?.measurements || []).find((x) => x.event_id === ev.event_id);
    const gs = m?.gap_series;
    if (gs?.values?.length) {
      let best = 0;
      for (let i = 1; i < gs.values.length; i++) {
        if (gs.values[i] < gs.values[best]) best = i;
      }
      return (gs.t_start_s ?? ev.t_start) + best * (gs.t_step_s ?? 0.1);
    }
    return ev.t_start + 0.05;
  }

  function renderAside() {
    const ev = selectedEvent();
    const aside = ctx.main.querySelector("#aside");
    if (!aside) return;
    if (!ev) {
      // 台账管线（统计/监测）本来就不产出事件：套"未检出候选事件"会让用户以为分析漏了。
      const flow = isFlowMode();
      const title = flow
        ? (MODE === "monitoring" ? t("analysis.flow.zeroEvents") : t("analysis.flow.banner"))
        : t("analysis.noEvents");
      const hint = flow
        ? (MODE === "monitoring" ? t("analysis.flow.bannerZone") : t("analysis.noEventsHint"))
        : t("analysis.noEventsHint");
      aside.innerHTML = `<div class="evidence-card panel"><div class="bd empty-state" style="padding:26px 16px;">
        <div class="big-ic">${icon(flow ? "table" : "search", { size: 22 })}</div>
        <h3>${esc(title)}</h3><p>${esc(hint)}</p></div></div>
        ${summary.has?.report ? `<a class="btn primary" href="report.html?id=${encodeURIComponent(taskId)}">${icon("report", { size: 14 })}${esc(t("analysis.openReport"))}</a>` : ""}
        <a class="btn ghost" href="${evidenceExportUrl(taskId)}">${icon("download", { size: 14 })}${esc(t("analysis.export"))}</a>`;
      return;
    }
    const complete = !!ev.evidence?.measurement || ["L4", "L3b"].includes(ev.reached_level);
    const disp = dispositions.get(ev.event_id);
    const frames = (ev.evidence?.frames || []).filter((f) => typeof f === "string").slice(0, 5);
    const measurement = (pkg.measurements || []).find((m) => m.event_id === ev.event_id) || ev.evidence?.measurement || null;
    const gap = measurement?.gap_series?.values || [];
    const unboundTracks = !!measurement?.box_tracks?.length
      && !(ev.entities || []).some((e) => (e.bbox_track || []).length);
    const perception = ev.perception || null;
    const invalid = perception?.measurement_validity === "invalid";
    const stats = pkg.stats || {};
    const models = (stats.models_used || []).filter(Boolean);
    const prompts = (stats.prompt_versions_used || []).filter(Boolean);
    const textLang = pkg.lang && pkg.lang !== LANG;

    aside.innerHTML = `
      <div class="evidence-card panel"><div class="bd" style="padding:18px;">
        <div class="event-head">
          <span class="sev ${ev.severity === "high" ? "high" : ev.severity === "medium" ? "medium" : "low"}">${esc(sevName(ev.severity))}</span>
          <span class="event-title">${esc(eventCategory(ev))}</span>
          <span class="evidence-chip ${complete ? "" : "warn"}">${esc(complete ? t("analysis.evidenceComplete") : t("analysis.evidencePartial"))}</span>
          ${ev.state === "suspected" ? `<span class="evidence-chip warn">${esc(t("analysis.suspected"))}</span>` : ""}
        </div>
        <div class="conclusion-line"><span class="k">${esc(t("analysis.conclusionLabel"))}</span><b>${esc(eventCategory(ev))}</b></div>
        ${hasCategory(ev) ? "" : `<div class="hint" style="margin-top:4px;">${esc(t("analysis.categoryLegacy"))}</div>`}
        ${perception ? `<div class="meta-row" style="margin-top:6px;">
          <span><span class="k">${esc(t("perception.validity"))}</span><b>${esc(t(`perception.validity.${perception.measurement_validity}`))}</b></span>
          <span><span class="k">${esc(t("perception.scene"))}</span><b>${esc(t(`perception.camera_mode.${perception.camera_mode}`))} · ${esc(t(`perception.calibration.${perception.calibration_status}`))}</b></span>
          ${perception.track_ids?.length ? `<span><span class="k">${esc(t("perception.trackIds"))}</span><b>#${perception.track_ids.join(" / #")}</b></span>` : ""}
        </div>` : ""}
        ${invalid ? `<div class="notice bad" style="margin-top:8px;">${esc(t("perception.measurementInvalid"))} — ${esc(t("perception.measurementInvalidHint", { reason: t(`perception.invalid.${perception.invalid_reason}`) }))}</div>` : ""}
        <div class="meta-row">
          <span><span class="k">${esc(t("analysis.evTime"))}</span><b>${esc(eventWindow(ev))}</b></span>
          <span><span class="k">${esc(t("analysis.evConf"))}</span><b>${ev.confidence != null ? Number(ev.confidence).toFixed(2) : "—"}</b></span>
        </div>
        ${(ev.entities || []).length ? `<div class="hint" style="margin-top:8px;">${esc(t("analysis.evSubject"))}：${esc((ev.entities || []).map((e) => localizeDesc(e.desc, LANG)).join(" / "))}</div>` : ""}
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
        ${measurement && measurement.method !== "smallmodel_track" ? sparkline(gap, { w: 300, h: 64 }) : ""}
        ${measurement ? `<div class="measure-row">
          ${measurement.method !== "smallmodel_track" ? `<span>${esc(t("analysis.gapMin"))} ${measurement.gap_px_min != null ? `${Number(measurement.gap_px_min).toFixed(1)} px` : "—"}</span>
          <span>${esc(t("analysis.gapEnd"))} ${measurement.gap_px_end != null ? `${Number(measurement.gap_px_end).toFixed(1)} px` : "—"}</span>` : ""}
          <span>confidence ${measurement.confidence != null ? Number(measurement.confidence).toFixed(2) : "—"}</span>
          <span>${esc(measurement.verdict || "")}</span>
          ${perception ? `<span>${esc(t(`perception.validity.${perception.measurement_validity}`))}</span>` : ""}</div>
          ${measurement.notes ? `<div class="hint" style="margin-top:8px;">${esc(localizeText(measurement.notes, LANG))}</div>` : ""}
          ${unboundTracks ? `<div class="hint" style="margin-top:8px;">${esc(t("analysis.measureUnbound"))}</div>` : ""}` : `<div class="hint" style="margin-top:8px;">${esc(t("analysis.measureNone"))}</div>`}
      </div></div>

      <div class="evidence-card panel voice-card"><div class="bd" style="padding:16px;">
        <h4>${esc(t("analysis.voice"))}</h4>
        ${ev.rationale ? `<p>${esc(localizeText(ev.rationale, LANG))}</p>` : `<p class="hint" style="font-style:normal;">${esc(t("analysis.voiceNone"))}</p>`}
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
    : isFlowMode(platform.mode || "")
      ? flowStageBar(platform.progress, stages)
      : stageBar(stages);

  ctx.main.innerHTML = `
  ${contextBar()}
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
      ${isFlowMode(platform.mode || "")
        ? `<div class="notice warn">${esc(t(MODE === "monitoring" ? "analysis.flow.bannerZone" : "analysis.flow.banner"))}</div>` : ""}
      ${platform.status === "running" || platform.status === "queued"
        ? `<div class="notice warn">${esc(t("analysis.running"))}</div>` : ""}
      ${platform.status === "failed" ? `<div class="notice bad">${esc(t("analysis.failed", { reason: platform.error || summary.status_note || "—" }))}</div>` : ""}
      ${!pkg && platform.status !== "failed" ? `<div class="notice warn">${esc(t("analysis.noPackage"))}</div>` : ""}
      <div id="analysis-calls"></div>
      <div id="analysis-agent-plan"></div>
      <div id="analysis-agent-evidence"></div>
    </section>
    <aside class="workbench-aside" id="aside"></aside>
  </div>`;
  mountAgentEvidence(document.getElementById("analysis-agent-evidence"), ctx.taskId);
  mountAgentPlan(document.getElementById("analysis-agent-plan"), ctx.taskId);

  if (events.length > 1) {
    // 多事件时给一个紧凑选择器（原型单事件；多事件不能藏在 URL 里猜）
    const bar = document.createElement("div");
    bar.className = "mode-tabs";
    bar.style.marginTop = "-4px";
    bar.innerHTML = `<span class="hint" style="align-self:center;">${esc(t("analysis.eventPick"))}</span>` +
      events.map((ev) => `<button class="mode-tab ${ev.event_id === selectedId ? "on" : ""}" data-event="${esc(ev.event_id)}">
        <span class="sev ${ev.severity === "high" ? "high" : ev.severity === "medium" ? "medium" : "low"}" style="height:18px;padding:0 6px;">${esc(sevName(ev.severity))}</span>
        <span class="ev-cat">${esc(eventCategory(ev))}</span></button>`).join("");
    ctx.main.querySelector(".workbench-main").insertBefore(bar, ctx.main.querySelector("#playerHost"));
    bar.addEventListener("click", (e) => {
      const b = e.target.closest("[data-event]");
      if (!b) return;
      selectedId = b.dataset.event;
      bar.querySelectorAll("[data-event]").forEach((x) => x.classList.toggle("on", x === b));
      renderAside();
      const ev = events.find((e) => e.event_id === selectedId);
      if (ev && player) player.seek(eventFocusTime(ev));
    });
  }

  renderAside();

  if (hasAnnotated) {
    // 标注/原始画面源切换：有标注产物才出现（原始视频是 P6 测量场景的底片）
    const srcBar = document.createElement("div");
    srcBar.className = "mode-tabs";
    srcBar.style.marginTop = "-4px";
    srcBar.innerHTML =
      `<button class="mode-tab ${useAnnotated ? "on" : ""}" data-src="annotated">${esc(t("analysis.src.annotated"))}</button>` +
      `<button class="mode-tab ${useAnnotated ? "" : "on"}" data-src="original">${esc(t("analysis.src.original"))}</button>`;
    ctx.main.querySelector(".workbench-main").insertBefore(srcBar, ctx.main.querySelector("#playerHost"));
    srcBar.addEventListener("click", (e) => {
      const b = e.target.closest("[data-src]");
      if (!b || b.classList.contains("on")) return;
      const u = new URL(location.href);
      u.searchParams.set("src", b.dataset.src);
      location.href = u.href;
    });
  }

  if (pkg) {
    const host = ctx.main.querySelector("#playerHost");
    player = createPlayer(host, {
      pkg,
      videoUrl: videoSrc,
      framesBase: framesBase({ id: taskId }),
      lang: LANG,
      initialTime: eventFocusTime(selectedEvent()),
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
        HAZARD = !!(fresh.pkg?.plan?.stages || []).includes("L1");
        MODE = freshFreshMode(fresh);
        const st = fresh.platform?.status;
        const freshPlatform = fresh.platform || {};
        const bar = document.getElementById("stagebar");
        if (bar) {
          bar.innerHTML = freshPlatform.mode === "scan"
            ? scanStageBar(freshPlatform.progress)
            : isFlowMode(freshPlatform.mode || "")
              ? flowStageBar(freshPlatform.progress, fresh.summary?.stages || {})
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

async function mountAgentPlan(host, taskId) {
  if (!host || !taskId) return;
  let run = null;
  try { run = (await getTaskAgentRun(taskId)).run; } catch { run = null; }
  if (!run) {
    host.innerHTML = `<div class="hint">${esc(t("analysis.agentPlan.none"))}</div>`;
    return;
  }
  const plan = run.plan || {};
  const planned = plan.steps || [];
  const actual = new Map((run.steps || []).map((s) => [s.step_id, s]));
  const rows = planned.map((step) => {
    const done = actual.get(step.id);
    const status = done?.status || step.status || "pending";
    const label = status === "succeeded" || status === "degraded"
      ? t("analysis.agentPlan.done")
      : status === "failed" ? t("analysis.agentPlan.failed") : t("analysis.agentPlan.pending");
    return `<div class="hint" style="margin-top:4px;">· <span class="mono">${esc(step.id)}</span>
      · ${esc(step.use || "")} · ${esc(label)}${done?.error_code ? ` · ${esc(done.error_code)}` : ""}</div>`;
  }).join("");
  host.innerHTML = `<div class="card pad">
    <div class="row"><b>${icon("report", { size: 14 })} ${esc(t("analysis.agentPlan"))}</b></div>
    <div class="hint" style="margin-top:6px;">${esc(t("analysis.agentPlan.status"))}：
      <span class="mono">${esc(plan.status || run.plan?.status || "—")}</span>
      · ${esc(String(plan.level || run.plan?.level || ""))}</div>
    ${rows || `<div class="hint">${esc(t("analysis.agentPlan.none"))}</div>`}
    ${rows ? `<div class="hint" style="margin-top:8px;color:var(--faint);">${esc(t("analysis.agentPlan.note"))}</div>` : ""}
  </div>`;
}

