/* ============================================================================
   对话产出卡（原型 design.md §13.2）
   类型：pipeline（管线足迹）/ event（事件结果）/ table（候选对比）/ ask（追问）/ export
   数据纪律：所有数值都来自服务端卡片的 payload，本文件**不做任何计算**，
             只做展示与排序（排序是视图行为，不改变数值）。
   ========================================================================== */
import { t, LANG, registerDict } from "./i18n.js?v=20261028a";
import { icon, esc } from "./ui.js";
import { coverageBarHtml, normalizeCoverage } from "./reasoning.js?v=20261118f";

registerDict({
  zh: {
    "card.answer": "回答",
    "card.level": "档位",
    "card.coverage": "证据覆盖",
    "card.citations": "引用",
    "card.seek": "定位",
    "card.questionType": "题型",
    "card.time": "时刻",
    "card.count": "计数",
    "card.eventChain": "事件链",
    "card.observed": "观察到",
    "card.inferred": "推断",
    "card.evidenceSufficient": "证据充分",
    "card.evidenceInsufficient": "证据不足",
    "card.degraded": "有降级",
    "card.selfReviewed": "单模型自审",
    "card.partialVerified": "部分验证（其余未通过复核）",
    "card.followup": "本次只补看此前未查看的区间",
    "card.limit.index_stale": "索引未建或过期，已使用固定窗取证",
    "card.limit.capability_unavailable": "所需能力不可用",
    "card.limit.model_error": "模型调用失败",
    "card.limit.timeout": "模型调用超时",
    "card.limit.parse_error": "模型输出无法解析",
    "card.limit.output_truncated": "模型输出被截断",
    "card.limit.budget_exceeded": "预算触顶",
    "card.limit.budget_exhausted": "本轮取证次数已达上限",
    "card.limit.reopen_budget_exhausted": "补充核查次数已达上限",
    "card.limit.required_subquestion_open": "部分时间段尚待继续核查",
    "card.limit.session_incomplete": "本轮已完成阶段性取证（可继续追问补看剩余片段）",
    "card.limit.agent_observe_failed": "部分画面观察未完成",
    "card.limit.insufficient_track_coverage": "跟踪覆盖不足",
    "card.limitations": "补充说明",
    "card.planTitle": "分析计划",
    "card.planSteps": "步骤",
    "card.estimated": "预计调用 {calls} 次 · {s}s · ${cost}",
    "card.dataBoundary": "数据边界",
    "card.risks": "降级风险",
    "card.confirm": "确认执行",
    "card.cancel": "先不执行",
    "card.confirmed": "已确认，任务已提交",
    "card.noCitations": "本次没有引用（未查看视频或未检索到可引用项）",
    "card.observation": "证据",
    "card.actionConfirm": "确认执行该写操作？",
    "card.actionCancel": "取消",
    "card.actionDone": "已执行",
    "card.actionFailed": "执行失败",
    "card.pipeline": "分析管线",
    "card.calls": "调用",
    "card.tokens": "输入 token",
    "card.queue": "排队第 {n} 位",
    "card.runningNow": "运行中 · {stage}",
    "card.finishing": "收尾中",
    "card.elapsed": "已用 {s}",
    "card.percent": "{n}% 完成",
    "card.updated": "实时进度，每 2 秒更新",
    "card.scanOnly": "扫描 · 零 token",
    "card.scanNote": "扫描只跑免费信号，不调用模型、不判定事故；要识别事故请切到「全流程」重新提交。",
    "card.stub": "桩演示",
    "card.stubNote": "桩模型生成的演示产物，不代表真实模型效果，不能作为事故结论。",
    "card.steps": "执行步骤",
    "card.stage": "阶段",
    "card.status": "状态",
    "card.plan": "分析参数",
    "card.window": "窗口 {s}s",
    "card.stride": "步长 {s}s",
    "card.sampleRate": "{fps}fps 抽帧",
    "card.focus": "聚焦 {fps}fps / {width}px",
    "card.continuity": "连续校验 {fps}fps · ≤{frames} 帧",
    "card.measurement": "测量 {fps}fps",
    "card.parallel": "并行",
    "card.sequential": "顺序",
    "card.stageCalls": "调用 {n} 次",
    "card.stageCached": "缓存 {n}",
    "card.duration": "{s}s",
    "card.durationLabel": "耗时",
    "card.scanPipeline": "扫描管线",
    "card.scanSteps": "扫描模式只有 P0 + L0；没有 P1–P6 模型步骤。",
    "card.frameBasis": "L0 逐帧；P1/P3 按 fps 抽帧后送给模型（不是每一帧都调用模型）。",
    "stage.desc.P0": "媒体体检：容器/实测帧数/时长/分辨率",
    "stage.desc.P1": "滑窗初筛：5s 窗 / 2s 步长，10fps 抽帧",
    "stage.desc.P2": "聚焦审问：候选窗 13fps / 704px，Gap 触发器决策",
    "stage.desc.P2.hazard": "小模型候选的大模型复核（VLM），可否定候选",
    "stage.desc.P3": "连续校验：8fps / ≤90 帧，消除时序伪影",
    "stage.desc.P4": "定量测量：10fps 序列，模板跟踪 + 相位相关 + 间隙扫描（与 P3 并行）",
    "stage.desc.P5": "事件定型与 AR 标注渲染",
    "stage.desc.P6": "六章报告与产物落盘",
    "card.evidenceComplete": "证据完整",
    "card.evidencePartial": "证据不齐",
    "card.suspected": "疑似",
    "card.confidence": "置信度",
    "card.subject": "涉事实体",
    "card.openWorkbench": "打开 AR 证据工作台",
    "card.openReport": "查看报告",
    "card.exportEvidence": "导出证据",
    "card.reportReady": "分析报告已生成",
    "card.reportSub": "结论、场景、事件证据链与定性/定量分析都在报告里；与本次任务产物同源。",
    "card.reportLang": "报告语言：{lang}",
    "card.reportWorkbench": "查看证据工作台",
    "card.sortHint": "点击表头排序",
    "card.exportCsv": "导出 CSV",
    "card.mergeReport": "并入报告",
    "card.sample": "示例数据 · 仅供联调，不代表真实模型效果",
    "card.tableSource": "数值来自任务产物；界面不计算，只排序与导出。",
    "card.asking": "正在询问用户",
    "card.downloadEvidence": "下载证据包",
    "card.listEmpty": "暂无条目",
    "card.metricsTitle": "关键指标",
    "card.framesTitle": "关键证据帧与 BBOX 标注",
    "card.showBoxes": "显示 BBOX 标注",
    "card.hideBoxes": "仅看原图",
    "card.boxesCount": "{n} 个检测框",
    "card.noBoxes": "无检出框",
    "card.openHud": "AR HUD",
  },
  en: {
    "card.answer": "Answer",
    "card.level": "Rung",
    "card.coverage": "Evidence coverage",
    "card.citations": "Citations",
    "card.seek": "Seek",
    "card.questionType": "Question type",
    "card.count": "Count",
    "card.eventChain": "Event chain",
    "card.observed": "Observed",
    "card.inferred": "Inferred",
    "card.evidenceSufficient": "Sufficient evidence",
    "card.evidenceInsufficient": "Insufficient evidence",
    "card.degraded": "Degraded",
    "card.selfReviewed": "Self-reviewed",
    "card.partialVerified": "Partially verified (rest unverified)",
    "card.followup": "This run only covered previously unviewed ranges",
    "card.limit.index_stale": "Index missing or stale; fixed-window fallback used",
    "card.limit.capability_unavailable": "Required capability unavailable",
    "card.limit.model_error": "Model call failed",
    "card.limit.timeout": "Model call timed out",
    "card.limit.parse_error": "Model output could not be parsed",
    "card.limit.output_truncated": "Model output was truncated",
    "card.limit.budget_exceeded": "Budget exhausted",
    "card.limit.budget_exhausted": "Evidence call budget reached for this round",
    "card.limit.reopen_budget_exhausted": "Follow-up verification budget reached",
    "card.limit.required_subquestion_open": "Some intervals still await follow-up inspection",
    "card.limit.session_incomplete": "Partial inspection completed (ask follow-up to inspect remaining intervals)",
    "card.limit.agent_observe_failed": "Some visual observations did not finish",
    "card.limit.insufficient_track_coverage": "Insufficient track coverage",
    "card.limitations": "Known limitations",
    "card.planTitle": "Analysis plan",
    "card.planSteps": "Steps",
    "card.estimated": "Estimated calls: {calls} · {s}s · ${cost}",
    "card.dataBoundary": "Data boundary",
    "card.risks": "Degradation risks",
    "card.confirm": "Confirm execution",
    "card.cancel": "Do not execute",
    "card.confirmed": "Confirmed, task submitted",
    "card.noCitations": "No citations this run (video not examined or no citable items found)",
    "card.observation": "Evidence",
    "card.actionConfirm": "Confirm executing this write action?",
    "card.actionCancel": "Cancel",
    "card.actionDone": "Executed",
    "card.actionFailed": "Execution failed",
    "card.pipeline": "Pipeline",
    "card.calls": "calls",
    "card.tokens": "input tokens",
    "card.queue": "Queue position {n}",
    "card.runningNow": "Running · {stage}",
    "card.finishing": "finishing",
    "card.elapsed": "{s} elapsed",
    "card.percent": "{n}% complete",
    "card.updated": "Live progress, updated every 2s",
    "card.scanOnly": "scan · zero token",
    "card.scanNote": "A scan only runs free signals: no model calls, no accident conclusion. Switch to “Full” and resubmit to detect incidents.",
    "card.stub": "stub demo",
    "card.stubNote": "Stub-generated demo artifact; not real model output and not an accident conclusion.",
    "card.steps": "Execution steps",
    "card.stage": "Stage",
    "card.status": "Status",
    "card.plan": "Analysis parameters",
    "card.window": "window {s}s",
    "card.stride": "stride {s}s",
    "card.sampleRate": "{fps}fps sampling",
    "card.focus": "focus {fps}fps / {width}px",
    "card.continuity": "continuity {fps}fps · ≤{frames} frames",
    "card.measurement": "measurement {fps}fps",
    "card.parallel": "parallel",
    "card.sequential": "sequential",
    "card.stageCalls": "{n} live calls",
    "card.stageCached": "{n} cached",
    "card.duration": "{s}s",
    "card.durationLabel": "Duration",
    "card.scanPipeline": "Scan pipeline",
    "card.framesTitle": "Evidence screenshots & BBOX annotations",
    "card.showBoxes": "Show BBOX overlay",
    "card.hideBoxes": "Raw frames",
    "card.boxesCount": "{n} box(es)",
    "card.noBoxes": "No boxes",
    "card.openHud": "AR HUD",
    "card.scanSteps": "Scan mode only runs P0 + L0; there are no P1–P6 model steps.",
    "card.frameBasis": "L0 is per-frame; P1/P3 sample at their fps before sending frames to the model (not every frame is a model call).",
    "stage.desc.P0": "Media check: container / decoded frames / duration / resolution",
    "stage.desc.P1": "Window sweep: 5s window / 2s stride, 10fps sampling",
    "stage.desc.P2": "Focused query: candidate 13fps / 704px, Gap triggers",
    "stage.desc.P2.hazard": "Large-model review of small-model candidates (VLM); candidates may be rejected",
    "stage.desc.P3": "Continuity check: 8fps / ≤90 frames, removes temporal artifacts",
    "stage.desc.P4": "Quantitative measure: 10fps series, template tracking + phase correlation + gap scan (parallel with P3)",
    "stage.desc.P5": "Event solidification and AR annotation render",
    "stage.desc.P6": "Six-chapter report and artifact write",
    "card.evidenceComplete": "Evidence complete",
    "card.evidencePartial": "Evidence incomplete",
    "card.suspected": "Suspected",
    "card.time": "Time",
    "card.confidence": "Confidence",
    "card.subject": "Subject",
    "card.openWorkbench": "Open AR workbench",
    "card.openReport": "View report",
    "card.exportEvidence": "Export evidence",
    "card.reportReady": "Analysis report ready",
    "card.reportSub": "Conclusions, scene, event evidence chains, and qualitative/quantitative analysis — same source as this task's artifacts.",
    "card.reportLang": "Report language: {lang}",
    "card.reportWorkbench": "Open evidence workbench",
    "card.sortHint": "Click a header to sort",
    "card.exportCsv": "Export CSV",
    "card.mergeReport": "Merge into report",
    "card.sample": "Sample data · integration only, not real model output",
    "card.tableSource": "Values come from task artifacts; the UI does not compute — only sort and export.",
    "card.asking": "Asking user",
    "card.downloadEvidence": "Download evidence bundle",
    "card.listEmpty": "No items",
    "card.metricsTitle": "Key metrics",
  },
});

/** 服务端卡片里的双语字段：{zh,en} 或 {name_zh,name_en} */
export function pick(obj, zhKey, enKey, fallback = "") {
  if (!obj) return fallback;
  const v = LANG === "en" ? obj[enKey] : obj[zhKey];
  return v ?? obj[zhKey] ?? fallback;
}

export function pickI18n(payload, fallback = "") {
  const i = payload?.i18n;
  if (!i) return fallback;
  return (LANG === "en" ? i.en : i.zh) || i.zh || fallback;
}

const SEV = { high: "high", medium: "medium", low: "low" };
const sevLabel = (s) => t(`sev.${SEV[s] || "low"}`);

export function stageLabel(key) {
  return t(`stage.${key}`, LANG);
}

/** 台账管线（013 流量统计 / 014 区域监测）的阶段键：与 P0–P6 完全无关。
 *  读到这些键就按台账管线的名字与说明渲染，绝不画成"碰撞管线的七个阶段"。 */
const FLOW_STAGE_KEYS = ["scan", "ledger", "crops", "report", "hud"];
export const isFlowStage = (key) => FLOW_STAGE_KEYS.includes(key);
export const isFlowCard = (card) =>
  (card?.stages || []).some((s) => isFlowStage(s?.key))
  || ["statistics", "monitoring"].includes(card?.mode || "");

function stageName(key, hazard = false) {
  if (hazard && key === "P2") return t("stage.P2.hazard", LANG);
  return isFlowStage(key) ? t(`stage.flow.${key}`, LANG) : t(`stage.${key}`, LANG);
}

function stageDesc(key, hazard = false) {
  if (hazard && key === "P2") return t("stage.desc.P2.hazard", LANG);
  return isFlowStage(key) ? t(`stage.desc.flow.${key}`, LANG) : t(`stage.desc.${key}`, LANG);
}

function statusText(status) {
  return {
    queued: t("task.life.queued", LANG),
    running: t("task.life.running", LANG),
    succeeded: t("task.life.succeeded", LANG),
    failed: t("task.life.failed", LANG),
    canceled: t("task.life.canceled", LANG),
  }[status] || status || "";
}

function fmtElapsed(seconds) {
  if (seconds == null || !isFinite(seconds)) return "—";
  const total = Math.max(0, Math.round(Number(seconds)));
  return total < 60 ? `${total}s` : `${Math.floor(total / 60)}m ${String(total % 60).padStart(2, "0")}s`;
}

/* ------------------------------------------------------------------ 管线 */
export function pipelineCard(card) {
  const stages = card.stages || [];
  const done = stages.filter((s) => ["done", "skipped"].includes(s.state)).length;
  const total = stages.length || 7;
  const live = card.status === "running" ? "" : card.status === "failed" ? "bad" : "ok";
  const cost = card.cost || {};
  const costBits = [];
  if (cost.calls != null) costBits.push(`${t("card.calls", LANG)} ${cost.calls}${cost.calls_budget ? "/" + cost.calls_budget : ""}`);
  if (cost.input_tokens) costBits.push(`${t("card.tokens", LANG)} ${cost.input_tokens}`);
  costBits.push(`${done}/${total}`);
  const liveBits = [];
  if (card.status === "running") {
    let raw = card.stage || (stages.find((s) => s.state === "running") || {}).key || "";
    if (raw === "P5_render") raw = "P5";
    if (["start", "end"].includes(raw)) raw = "";
    const label = raw === "P3P4" ? `${stageLabel("P3")}/${stageLabel("P4")}`
      : (raw ? stageName(raw) : (done >= total ? t("card.finishing") : statusText("running")));
    liveBits.push(t("card.runningNow", { stage: label }));
    liveBits.push(t("card.elapsed", { s: fmtElapsed(card.elapsed_s) }));
    liveBits.push(t("card.percent", { n: card.percent ?? Math.round((100 * done) / total) }));
    liveBits.push(t("card.updated"));
  } else if (card.status === "queued") {
    liveBits.push(t("card.queue", { n: card.queue_position || 1 }));
  }
  const rows = [];
  stages.forEach((s, i) => {
    const state = ["done", "running", "failed", "skipped", "pending"].includes(s.state) ? s.state : "pending";
    const mark = state === "done" ? "✓" : state === "failed" ? "!" : state === "skipped" ? "–" : String(i);
    rows.push(`<div class="pstage ${state}"><span class="dot">${mark}</span>
      <span class="k">${esc(stageName(s.key || ""))}</span></div>`);
    if (i < stages.length - 1) {
      const next = stages[i + 1]?.state;
      const cls = state === "done" && ["done", "skipped"].includes(next) ? "done" : state === "done" ? "active" : "";
      rows.push(`<span class="stage-line ${cls}"></span>`);
    }
  });
  const flow = isFlowCard(card);
  const flowTitle = card.mode === "monitoring" ? "card.flowMonitoring" : "card.flowStatistics";
  return `<div class="oc-card" data-card="pipeline" data-task-id="${esc(card.task_id || "")}">
    <div class="pipeline-head">
      <span class="live ${live}"></span>
      <span class="label">${esc(t(card.mode === "scan" ? "card.scanPipeline" : flow ? flowTitle : "card.pipeline", LANG))} · ${esc(statusText(card.status))}</span>
      ${card.mode === "scan" ? `<span class="evidence-chip">${esc(t("card.scanOnly", LANG))}</span>` : ""}
      ${flow ? `<span class="evidence-chip">${esc(t("card.flowNote", LANG))}</span>` : ""}
      ${card.stub_generated ? `<span class="evidence-chip warn">${esc(t("card.stub", LANG))}</span>` : ""}
      <span class="cost">${esc(costBits.join(" · "))}</span>
    </div>
    <div class="stage-track">${rows.join("")}</div>
    ${liveBits.length ? `<div class="hint pipeline-live" style="margin-top:8px;">${esc(liveBits.join(" · "))}</div>` : ""}
    ${pipelineDetailsHtml(card, { open: true })}
    ${card.status === "succeeded" ? `<div class="event-actions" style="margin-top:10px;">
      ${card.report_ready ? `<a class="btn primary" href="${esc(card.report_href || `report.html?id=${encodeURIComponent(card.task_id)}`)}">
        ${icon("report", { size: 14 })}${esc(t("card.openReport", LANG))}</a>` : ""}
      <a class="btn ${card.report_ready ? "" : "primary"}" href="${esc(card.workbench_href || `analysis.html?id=${encodeURIComponent(card.task_id)}`)}">
        ${esc(t("card.reportWorkbench", LANG))}</a>
      <a class="btn ghost" href="/api/tasks/${encodeURIComponent(card.task_id)}/export/evidence">${esc(t("card.exportEvidence", LANG))}</a>
    </div>` : ""}
    ${card.stub_generated ? `<div class="hint" style="margin-top:8px;color:var(--danger);">${esc(t("card.stubNote", LANG))}</div>` : ""}
  </div>`;
}

/** 执行步骤与参数（对话卡与分析工作台共用；数据全部来自服务端卡片）。 */
export function pipelineDetailsHtml(card, { open = true } = {}) {
  const stages = card.stages || [];
  const usage = card.stage_usage || {};
  const pipeline = card.pipeline || {};
  const p = Object.keys(pipeline).length ? pipeline : (card.plan || {});
  const hazard = Array.isArray(p.stages) && p.stages.includes("L1");
  const bits = [];
  if (p.window_s != null) bits.push(t("card.window", { s: p.window_s }));
  if (p.stride_s != null) bits.push(t("card.stride", { s: p.stride_s }));
  if (p.fps != null) bits.push(t("card.sampleRate", { fps: p.fps }));
  if (p.width != null) bits.push(`${p.width}px`);
  if (p.focus_fps != null) bits.push(t("card.focus", { fps: p.focus_fps, width: p.focus_width || "—" }));
  if (p.continuity_fps != null) bits.push(t("card.continuity", { fps: p.continuity_fps, frames: p.continuity_max_frames || "—" }));
  if (p.measurement_fps != null) bits.push(t("card.measurement", { fps: p.measurement_fps }));
  if (p.concurrency != null) bits.push(`${t("card.parallel")} ×${p.concurrency}`);

  const rows = stages.map((s) => {
    const state = ["done", "running", "failed", "skipped", "pending"].includes(s.state) ? s.state : "pending";
    const u = usage[s.key] || {};
    const parallel = s.parallel || ["P3", "P4"].includes(s.key);
    const dur = s.duration_s != null ? fmtElapsed(s.duration_s) : "—";
    const cost = [];
    if (u.calls) cost.push(t("card.stageCalls", { n: u.calls }));
    if (u.cached) cost.push(t("card.stageCached", { n: u.cached }));
    if (u.input_tokens || u.output_tokens) cost.push(`${u.input_tokens || 0}/${u.output_tokens || 0} tok`);
    return `<tr>
      <td class="mono">${esc(s.key || "")}</td>
      <td>${esc(stageName(s.key || "", hazard))}
        ${parallel ? `<span class="evidence-chip">${esc(t("card.parallel", LANG))}</span>` : ""}
        <div class="hint" style="margin-top:2px;">${esc(stageDesc(s.key || "", hazard))}</div></td>
      <td><span class="pill ${state === "done" ? "green" : state === "running" ? "blue" : state === "failed" ? "red" : "grey"}">${esc(t(`stage.state.${state}`, LANG))}</span></td>
      <td class="mono">${esc(dur)}</td>
      <td class="hint">${esc(cost.join(" · ") || "—")}</td>
    </tr>`;
  }).join("");

  return `<details class="pipeline-details" ${open ? "open" : ""}>
    <summary>${esc(t("card.steps", LANG))}</summary>
    ${bits.length ? `<div class="hint" style="margin:6px 0 8px;">${esc(bits.join(" · "))}</div>` : ""}
    ${stages.length ? `<div class="cfg-tblwrap"><table class="tbl">
      <thead><tr><th>${esc(t("card.stage", LANG))}</th><th>${esc(t("card.steps", LANG))}</th>
        <th>${esc(t("card.status", LANG))}</th><th>${esc(t("card.durationLabel", LANG))}</th><th>${esc(t("card.calls", LANG))}</th></tr></thead>
      <tbody>${rows}</tbody></table></div>` : ""}
    ${card.mode === "scan" ? `<div class="hint" style="margin-top:6px;">${esc(t("card.scanSteps", LANG))}</div>` : ""}
    ${isFlowCard(card) ? `<div class="hint" style="margin-top:6px;">${esc(t("card.flowNote", LANG))}</div>` : ""}
    <div class="hint" style="margin-top:6px;">${esc(t("card.frameBasis", LANG))}</div>
  </details>`;
}

/* ------------------------------------------------------------------ 事件 */
export function eventCard(card, { hrefBase = "" } = {}) {
  const sev = SEV[card.severity] || "low";
  const frames = (card.frames || []).slice(0, 5);
  const complete = !!card.evidence_complete;
  const textLang = card.text_lang && card.text_lang !== LANG;
  const entity = (card.entities || []).map((e) => e.desc).filter(Boolean).join(" / ");
  const href = card.href || `${hrefBase}analysis.html?id=${encodeURIComponent(card.task_id)}&event=${encodeURIComponent(card.event_id)}`;
  const frameHtml = frames.length ? `<div class="evidence-inline">${frames.map((f) => {
    const name = String(f).split("/").pop();
    return `<img loading="lazy" alt="" src="/api/media/${encodeURIComponent(card.task_id)}/frames/${encodeURIComponent(name)}"
      onerror="this.style.display='none'">`;
  }).join("")}</div>` : "";
  const disp = card.disposition;
  const dispChip = disp && disp.action
    ? `<span class="evidence-chip warn">${esc(t(`disp.${disp.action}`, LANG))}</span>`
    : "";
  const langName = card.text_lang === "en" ? t("common.langEn", LANG) : t("common.langZh", LANG);
  const uiName = LANG === "en" ? t("common.langEn", LANG) : t("common.langZh", LANG);
  return `<div class="oc-card" data-card="event" data-task-id="${esc(card.task_id || "")}" data-event-id="${esc(card.event_id || "")}">
    <div class="event-head">
      <span class="sev ${sev}">${esc(sevLabel(sev))}</span>
      <span class="event-title">${esc(pick(card, "category_zh", "category_en", pick(card, "name_zh", "name_en", card.event_id)))}</span>
      <span class="evidence-chip ${complete ? "" : "warn"}">${esc(complete ? t("card.evidenceComplete", LANG) : t("card.evidencePartial", LANG))}</span>
      ${card.suspected ? `<span class="evidence-chip warn">${esc(t("card.suspected", LANG))}</span>` : ""}
      ${dispChip}
    </div>
    <div class="meta-row">
      <span><span class="k">${esc(t("card.time", LANG))}</span> <b>${esc(card.window || "—")}</b></span>
      <span><span class="k">${esc(t("card.confidence", LANG))}</span> <b>${card.confidence != null ? Number(card.confidence).toFixed(2) : "—"}</b></span>
      ${entity ? `<span><span class="k">${esc(t("card.subject", LANG))}</span> <b>${esc(entity)}</b></span>` : ""}
    </div>
    ${card.rationale ? `<p class="event-summary">${esc(card.rationale)}</p>
      ${textLang ? `<div class="hint" style="margin-top:6px;">${esc(t("task.textLang.warn", LANG, { lang: langName, ui: uiName }))}</div>` : ""}` : ""}
    ${frameHtml}
    <div class="event-actions">
      <a class="btn primary" href="${esc(href)}">${esc(t("card.openWorkbench", LANG))}</a>
      <a class="btn" href="report.html?id=${encodeURIComponent(card.task_id)}">${esc(t("card.openReport", LANG))}</a>
      <a class="btn ghost" href="/api/tasks/${encodeURIComponent(card.task_id)}/export/evidence">${esc(t("card.exportEvidence", LANG))}</a>
    </div>
  </div>`;
}

/* ------------------------------------------------------------------ 报告 */
export function reportCard(card) {
  const reportHref = card.href || `report.html?id=${encodeURIComponent(card.task_id)}`;
  const workbenchHref = card.workbench_href || `analysis.html?id=${encodeURIComponent(card.task_id)}`;
  const exportHref = card.export_href || `/api/tasks/${encodeURIComponent(card.task_id)}/export/evidence`;
  const langName = card.report_lang === "en" ? t("common.langEn", LANG) : t("common.langZh", LANG);
  return `<div class="oc-card" data-card="report" data-task-id="${esc(card.task_id || "")}">
    <div class="pipeline-head">
      <span class="live ok"></span>
      <span class="label">${esc(t("card.reportReady", LANG))}</span>
      <span class="evidence-chip">${esc(t("card.reportLang", LANG, { lang: langName }))}</span>
    </div>
    <div class="hint" style="margin-top:8px;">${esc(t("card.reportSub", LANG))}</div>
    <div class="event-actions" style="margin-top:10px;">
      <a class="btn primary" href="${esc(reportHref)}">${icon("report", { size: 14 })}${esc(t("card.openReport", LANG))}</a>
      <a class="btn" href="${esc(workbenchHref)}">${esc(t("card.reportWorkbench", LANG))}</a>
      <a class="btn ghost" href="${esc(exportHref)}">${esc(t("card.exportEvidence", LANG))}</a>
    </div>
  </div>`;
}

/* ------------------------------------------------------------------ 表格 */
export function tableCard(card) {
  const cols = card.columns || [];
  const rows = card.rows || [];
  const head = cols.map((c) => `<th class="${c.align === "right" ? "r" : ""}"
    data-sort-key="${esc(c.key)}" data-sort-type="${esc(c.sort || "text")}">${esc(pick(c, "label_zh", "label_en"))}
    <span class="arrow">↕</span></th>`).join("");
  const body = rows.map((r) => `<tr>${cols.map((c) => {
    const v = r[c.key] ?? "";
    const align = c.align === "right" ? "r" : "";
    if (c.key === "name") {
      const name = pick(r, "name_zh", "name_en", "");
      return `<td class="name"><a href="${esc(r.href || "#")}">${esc(name)}</a></td>`;
    }
    if (c.key === "action") {
      const label = pick(r, "action_zh", "action_en", "");
      return `<td class="${align}">${esc(label)}</td>`;
    }
    if (c.key === "confidence") {
      return `<td class="r">${v === "" || v == null ? "—" : Number(v).toFixed(2)}</td>`;
    }
    return `<td class="${align}">${esc(v)}</td>`;
  }).join("")}</tr>`).join("");
  return `<div class="oc-card" data-card="table" data-task-id="${esc(card.task_id || "")}">
    <div class="table-head">
      ${icon("table", { size: 15 })}<span class="table-title">${esc(pick(card, "title_zh", "title_en"))}</span>
      <span class="hint">${esc(t("card.sortHint", LANG))}</span>
      <span class="spacer"></span>
      <button class="btn sm" data-act="csv">${icon("download", { size: 13 })}${esc(t("card.exportCsv", LANG))}</button>
      <button class="btn sm primary" data-act="merge">${esc(t("card.mergeReport", LANG))}</button>
    </div>
    <div class="table-scroll"><table class="oc-table"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>
    <div class="table-foot">${card.sample ? `<span class="sample-tag">${esc(t("card.sample", LANG))}</span>` : ""}
      ${esc(t("card.tableSource", LANG))}</div>
  </div>`;
}

/** 表头排序：只重排 DOM 行，不改数值 */
export function sortTable(table, key, type, dir) {
  const tbody = table.tBodies[0];
  if (!tbody) return;
  const idx = Array.from(table.tHead.rows[0].cells).findIndex((th) => th.dataset.sortKey === key);
  if (idx < 0) return;
  const rows = Array.from(tbody.rows);
  rows.sort((a, b) => {
    const av = a.cells[idx]?.innerText.trim() || "";
    const bv = b.cells[idx]?.innerText.trim() || "";
    let cmp;
    if (type === "number") cmp = (parseFloat(av) || 0) - (parseFloat(bv) || 0);
    else cmp = av.localeCompare(bv, LANG === "en" ? "en" : "zh");
    return dir === "desc" ? -cmp : cmp;
  });
  rows.forEach((r) => tbody.appendChild(r));
}

export function tableToCsv(card) {
  const cols = card.columns || [];
  const rows = card.rows || [];
  const escCsv = (v) => {
    const s = String(v ?? "");
    return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
  };
  const lines = [cols.map((c) => escCsv(pick(c, "label_zh", "label_en"))).join(",")];
  for (const r of rows) {
    lines.push(cols.map((c) => {
      if (c.key === "name") return escCsv(pick(r, "name_zh", "name_en", ""));
      if (c.key === "action") return escCsv(pick(r, "action_zh", "action_en", ""));
      return escCsv(r[c.key]);
    }).join(","));
  }
  return "\ufeff" + lines.join("\r\n");
}

export function downloadCsv(filename, text) {
  const blob = new Blob([text], { type: "text/csv;charset=utf-8" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 2000);
}

/* ------------------------------------------------------------------ 追问 */
export function askCard(card) {
  const q = LANG === "en" ? card.question_en : card.question_zh;
  const opts = (card.options || []).map((o, i) =>
    `<button class="ask-opt ${i ? "alt" : ""}" data-option="${esc(o.id)}">${esc(LANG === "en" ? o.label_en : o.label_zh)}</button>`).join("");
  return `<div class="oc-card ask-card" data-card="ask" data-task-id="${esc(card.task_id || "")}">
    <div class="agent-meta">${icon("chat", { size: 14 })}<span>${esc(t("card.asking", LANG))}</span></div>
    <div class="ask-q">${esc(q || "")}</div>
    <div class="ask-options">${opts}</div>
  </div>`;
}

export function exportCard(card) {
  return `<div class="oc-card">
    <div class="event-actions" style="margin-top:0;">
      <a class="btn primary" href="${esc(card.href)}">${icon("download", { size: 14 })}${esc(t("card.downloadEvidence", LANG))}</a>
    </div>
  </div>`;
}

/* ------------------------------------------------------- 011 统一 Agent 卡 */
const lx = (obj) => (obj && (obj[LANG] || obj.zh || obj.en)) || "";

const _fmtClock = (value) => {
  const n = Number(value);
  if (!Number.isFinite(n)) return String(value || "");
  const m = Math.floor(Math.max(0, n) / 60);
  const s = Math.max(0, n) % 60;
  return `${m}:${String(Math.floor(s)).padStart(2, "0")}`;
};

const _parseClock = (text) => {
  const raw = String(text || "");
  const clock = raw.match(/(\d{1,2}):(\d{2}(?:\.\d+)?)/);
  if (clock) return Number(clock[1]) * 60 + Number(clock[2]);
  const seconds = raw.match(/(\d+(?:\.\d+)?)\s*(?:秒|s\b)/i);
  return seconds ? Number(seconds[1]) : null;
};

const _cleanCoverageClaim = (text, hasGaps) => {
  if (hasGaps) return text;
  return String(text || "")
    .replace(/但?覆盖(范围)?(被标记为)?不(充分|足)[，,。]?/g, "")
    .replace(/coverage (is )?insufficient[,.]?/ig, "");
};

/* 把 compose 拼在一段里的“时刻/确认 N/事件链/本次只补看/证据覆盖/已知局限”
   拆开；结构化字段仍以 answer.interpretation 为准，文本只做兜底。 */
function _splitAnswerText(text) {
  const normalized = String(text || "")
    .replace(/\s*(时刻[:：])/g, "\n$1")
    .replace(/\s*(确认\s*\d+\s*[人辆个名处只])/g, "\n$1")
    .replace(/\s*(事件链[:：])/g, "\n$1")
    .replace(/\s*(本次只补看)/g, "\n$1")
    .replace(/\s*(证据覆盖[:：])/g, "\n$1")
    .replace(/\s*(已知局限)/g, "\n$1");
  const out = { main: [], time: "", count: "", chain: "", followup: "" };
  for (const raw of normalized.split(/\n+/)) {
    const line = raw.trim();
    if (!line) continue;
    if (/^时刻[:：]/.test(line)) { out.time = line; continue; }
    if (/^确认\s*\d+\s*[人辆个名处只]/.test(line)) { out.count = line; continue; }
    if (/^事件链[:：]/.test(line)) { out.chain = line.replace(/^事件链[:：]\s*/, ""); continue; }
    if (/^本次只补看/.test(line)) { out.followup = line; continue; }
    if (/^证据覆盖[:：]/.test(line) || /^已知局限/.test(line)) continue;
    if (/^termination=/.test(line) || /^index_stale$/.test(line)) continue;
    if (/^覆盖范围被标记/.test(line)) continue;
    out.main.push(raw.replace(/\s+$/, ""));
  }
  return out;
}

function _chainNodes(card, chainText) {
  const structured = card.interpretation?.chain;
  if (Array.isArray(structured) && structured.length) {
    return structured.map((node) => ({
      time: Number(node.t_s ?? node.time_s),
      label: LANG === "en"
        ? (node.label_en || node.label_zh) : (node.label_zh || node.label_en),
      kind: node.kind === "inferred" ? "inferred" : "observed",
    })).filter((node) => node.label);
  }
  return String(chainText || "").split(/\s*(?:→|->)\s*/).map((part) => {
    let text = part.trim();
    if (!text) return null;
    let time = null;
    const clock = text.match(/^(\d{1,2}:\d{2}(?:\.\d+)?)\s*(.*)$/);
    if (clock) {
      time = _parseClock(clock[1]);
      text = clock[2];
    }
    let kind = "observed";
    const kindMatch = text.match(/[（(](观察到|推断|observed|inferred)[）)]\s*$/i);
    if (kindMatch) {
      kind = /推断|inferred/i.test(kindMatch[1]) ? "inferred" : "observed";
      text = text.replace(kindMatch[0], "").trim();
    }
    return text ? { time, label: text, kind } : null;
  }).filter(Boolean);
}

const _limitLabel = (item) => {
  if (item && typeof item === "object") return lx(item) || String(item.code || item.reason || "");
  const raw = String(item || "").trim();
  if (!raw || raw.startsWith("termination=")) return "";
  if (raw.includes("body_eligible=false")) {
    return LANG === "en"
      ? "Some items are pending secondary verification and listed separately below."
      : "部分待核查结论尚未完成独立复核，已在下方单独列出。";
  }
  const parts = raw.replace(/^degradation:\s*/i, "").split(",").map((s) => s.split(":").pop().trim()).filter(Boolean);
  if (parts.length > 1) {
    const mapped = parts.map((code) => {
      const key = `card.limit.${code}`;
      const label = t(key, LANG);
      return label === key ? "" : label;
    }).filter(Boolean);
    if (mapped.length) return [...new Set(mapped)].join("；");
  }
  const code = raw.replace(/^degradation:\s*/i, "").split(":").pop().trim();
  const key = `card.limit.${code}`;
  const label = t(key, LANG);
  return label === key ? raw : label;
};

function _scrubInternalTokens(raw) {
  return String(raw || "")
    .replace(/\[(?:obs|clm|inv|cit|trc|evid)_[a-z0-9_]+\s*(?:\|\s*status=[a-z_]+)?\]\s*/gi, "")
    .replace(/\[clm_[a-z0-9_]+\s*\|\s*status=[a-z_]+\]\s*/gi, "")
    .replace(/\b(?:obs|clm|inv|cit|trc|evid)_[a-z0-9]{4,}\b/gi, "")
    .replace(/\bq_turn_\d+\b/gi, "")
    .replace(/（body_eligible=false）/gi, "")
    .replace(/\(body_eligible=false\)/gi, "");
}

/* 模型常把 **粗体** 跨行书写（≤3 行、不含空行）；行级渲染无法跨行配对，
   先折叠成单行对，避免表格/卡片里出现落单的 ** 残留（2026-11-20）。 */
const _collapseMultilineBold = (text) => String(text || "")
  .replace(/\*\*((?:[^*\n]|\n(?!\n)){1,240}?)\*\*/g,
    (_, inner) => `**${inner.replace(/\s*\n\s*/g, " ").trim()}**`);

const _IMPORTANT_TOPIC_RE = /(?:交通事故|发生.{0,3}事故|疑似事故|碰撞|发生.{0,3}接触|疑似接触|侧面接触|接触瞬间|接触点|接触部位|追尾|追撞|相撞|刮擦|剐蹭|翻车|侧翻|撞击|撞上|主要责任|全责|负主责|高风险|严重违|非法闯入|闯入|越线|逆行|闯红灯|抛洒物|遗撒|明火|起火|火灾|浓烟|烟雾|倒地|跌倒|持械|打架|肢体冲突|危险行为|未让行|未保持安全|未减速|未制动|未通过独立复核|证据缺口|重大不确定|collision|crash|impact|rear-end|sideswipe|T-bone|wrong-way|intrusion|trespass|fire|smoke|fall|primary fault|major fault|high risk|critical finding|hazard|rejected)/i;

const _NEGATED_TOPIC_RE = /(?:没有|未曾|未能|并未|未见|未发现|未发生|未参与|未确认|无明显|无关|并非|不是|不构成|不属于|排除|无)\s*(?:任何|明显|可确认的|可确认|疑似|发生|出现|形成|导致|造成|涉及|存在)?\s*(?:任何|明显|可确认的|可确认|疑似|发生|出现|形成|构成)?\s*(?:交通\s*事故|事故|碰撞|接触|剐蹭|刮擦|追尾|追撞|撞击|危险|风险|异常|受伤|人员下车|火|烟|闯入|违法|冲突)|\b(?:no|not|never|neither|without|non-?existent|did not|didn't|does not|doesn't)\s+(?:any\s+|confirmed\s+|traffic\s+)?(?:accident|collision|crash|impact|contact|injury|hazard|intrusion|fire|smoke)\b/gi;

const _IMPORTANT_TIME_RE = /^(?:t\s*[≈=~]\s*\d+(?:\.\d+)?(?:\s*[–—\-~至]\s*(?:t\s*[≈=~]\s*)?\d+(?:\.\d+)?)?\s*(?:秒|s\b)?|\d+(?:\.\d+)?(?:\s*[–—\-~至]\s*\d+(?:\.\d+)?)?\s*(?:秒|s\b)|\d{1,2}:\d{2}(?:\.\d+)?(?:\s*[–—\-~至]\s*\d{1,2}:\d{2}(?:\.\d+)?)?)$/i;

const _IMPORTANT_STATUS_CELL_RE = /^(?:碰撞|发生碰撞|接触|疑似碰撞|疑似接触|高风险|闯入|逆行|异常|起火|跌倒|confirmed|collision|impact|high risk|intrusion|wrong-way)$/i;

function _isImportantPhrase(rawText, maxLen = 96) {
  const plain = String(rawText || "").replace(/\*\*|==|`/g, "").trim();
  if (!plain || plain.length > maxLen) return false;
  const positiveOnly = plain.replace(_NEGATED_TOPIC_RE, " ").trim();
  if (!positiveOnly) return false;
  return _IMPORTANT_TOPIC_RE.test(positiveOnly);
}

function _renderInlineMd(raw, { criticalContext = false } = {}) {
  const cleaned = _scrubInternalTokens(raw).replace(/\s{2,}/g, " ").trim();
  const useCriticalTime = Boolean(criticalContext || _isImportantPhrase(cleaned, 400));
  return esc(cleaned)
    .replace(/==(.+?)==/g, '<mark class="ans-em-red">$1</mark>')
    .replace(/\*\*(.+?)\*\*/g, (_, inner) => {
      const important = _isImportantPhrase(inner) || (useCriticalTime && _IMPORTANT_TIME_RE.test(inner.trim()));
      return important ? `<strong class="ans-important">${inner}</strong>` : `<strong>${inner}</strong>`;
    })
    .replace(/`([^`]+)`/g, '<code class="mono">$1</code>')
    // 截断/模型笔误留下的落单 ** 不再以字面星号显示（2026-11-20）。
    .replace(/\*\*/g, "");
}

function _parseListItemAnatomy(rawText) {
  let rest = String(rawText || "").trim();
  let timeBadge = "";
  const timeMatch = rest.match(
    /^(?:\*\*|\[)?((?:\d+(?:\.\d+)?\s*[–—\-~至]\s*\d+(?:\.\d+)?\s*(?:秒|s\b))|(?:\d{1,2}:\d{2}(?:\.\d+)?(?:\s*[–—\-~至]\s*\d{1,2}:\d{2}(?:\.\d+)?)?)|(?:t\s*=\s*\d+(?:\.\d+)?\s*(?:秒|s\b)?)|(?:第\s*\d+\s*[段轮步次](?:[（(][^）)]+[）)])?))(?:\*\*|\])?(?:\s*[：:·—-]|\s+)?(.*)$/i,
  );
  if (timeMatch) {
    timeBadge = timeMatch[1].replace(/\*\*/g, "").trim();
    rest = (timeMatch[2] || "").trim();
  }
  let lead = "";
  let desc = rest;
  const boldColon = rest.match(/^\*\*([^*]{1,42}?)\*\*\s*[：:]\s*(.+)$/);
  if (boldColon) {
    lead = boldColon[1].trim();
    desc = boldColon[2].trim();
  } else {
    const plainColon = rest.match(/^([^：:\n]{2,26})[：:]\s*(.+)$/);
    if (plainColon && !/^https?$/i.test(plainColon[1].trim())) {
      lead = plainColon[1].trim().replace(/\*\*/g, "");
      desc = plainColon[2].trim();
    }
  }
  return { timeBadge, lead, desc, raw: String(rawText || "").trim() };
}

function _renderA2uiList(items, ordered) {
  const parsed = items.map((it) => ({
    ..._parseListItemAnatomy(it.text),
    subitems: it.subitems || [],
  }));
  const structuredCount = parsed.filter((p) => p.timeBadge || p.lead).length;
  const hasSubitems = parsed.some((p) => p.subitems.length > 0);
  const elevate = parsed.length >= 2 && (structuredCount >= 2 || hasSubitems || ordered);
  if (!elevate) {
    const tag = ordered ? "ol" : "ul";
    return `<${tag} class="ans-list ans-list-clean">${parsed.map((p) => {
      const rowCritical = _isImportantPhrase(p.raw, 400);
      const sub = p.subitems.length
        ? `<ul class="ans-a2ui-sublist">${p.subitems.map((s) => `<li>${_renderInlineMd(s, { criticalContext: rowCritical })}</li>`).join("")}</ul>`
        : "";
      return `<li><span>${_renderInlineMd(p.raw, { criticalContext: rowCritical })}</span>${sub}</li>`;
    }).join("")}</${tag}>`;
  }
  return `<div class="ans-a2ui-list" role="list">${parsed.map((p, idx) => {
    const rowCritical = _isImportantPhrase(p.raw, 400);
    const leadImportant = _isImportantPhrase(p.lead);
    const marker = p.timeBadge
      ? `<span class="ans-a2ui-time mono${rowCritical ? " is-important" : ""}">${esc(p.timeBadge)}</span>`
      : ordered
        ? `<span class="ans-a2ui-num${rowCritical ? " is-important" : ""}">${idx + 1}</span>`
        : `<span class="ans-a2ui-dot${rowCritical ? " is-important" : ""}" aria-hidden="true"></span>`;
    const bodyHtml = p.lead
      ? `<div class="ans-a2ui-lead${leadImportant ? " ans-important" : ""}">${_renderInlineMd(p.lead, { criticalContext: rowCritical })}</div>${p.desc ? `<div class="ans-a2ui-desc">${_renderInlineMd(p.desc, { criticalContext: rowCritical })}</div>` : ""}`
      : `<div class="ans-a2ui-desc">${_renderInlineMd(p.desc || p.raw, { criticalContext: rowCritical })}</div>`;
    const subHtml = p.subitems.length
      ? `<ul class="ans-a2ui-sublist">${p.subitems.map((s) => `<li>${_renderInlineMd(s, { criticalContext: rowCritical })}</li>`).join("")}</ul>`
      : "";
    return `<div class="ans-a2ui-item" role="listitem">
      <div class="ans-a2ui-marker">${marker}</div>
      <div class="ans-a2ui-body">${bodyHtml}${subHtml}</div>
    </div>`;
  }).join("")}</div>`;
}

function _renderTableCell(cell, rowCritical) {
  const plain = String(cell || "").trim();
  if (
    plain
    && !plain.includes("**")
    && !plain.includes("==")
    && _IMPORTANT_STATUS_CELL_RE.test(plain)
    && !_NEGATED_TOPIC_RE.test(plain)
  ) {
    return `<span class="ans-important-tag">${esc(plain)}</span>`;
  }
  return _renderInlineMd(cell, { criticalContext: rowCritical });
}

function _renderAnswerBody(lines) {
  const out = [];
  let i = 0;
  const collectList = (ordered) => {
    const mainRe = ordered ? /^\d+[.)、]\s+(.+)$/ : /^[-*•]\s+(.+)$/;
    const subRe = /^\s{2,}[-*•]\s+(.+)$/;
    const items = [];
    while (i < lines.length) {
      const raw = String(lines[i] || "");
      const trimmed = raw.trim();
      const subMatch = raw.match(subRe);
      if (subMatch && items.length) {
        items[items.length - 1].subitems.push(subMatch[1].trim());
        i += 1;
        continue;
      }
      const m = trimmed.match(mainRe);
      if (!m) break;
      items.push({ text: m[1].trim(), subitems: [] });
      i += 1;
    }
    return _renderA2uiList(items, ordered);
  };
  while (i < lines.length) {
    const rawLine = String(lines[i] || "");
    const line = rawLine.trim();
    if (!line) { i += 1; continue; }
    if (line.startsWith("|") && line.endsWith("|")) {
      const tableLines = [];
      while (i < lines.length && String(lines[i] || "").trim().startsWith("|")) {
        tableLines.push(String(lines[i] || "").trim());
        i += 1;
      }
      const rows = tableLines
        .filter((r) => !/^\|[\s:|-]+\|$/.test(r))
        .map((r) => r.replace(/^\||\|$/g, "").split("|").map((c) => c.trim()));
      if (rows.length >= 1) {
        const head = rows[0];
        const body = rows.slice(1);
        out.push(`<div class="table-scroll"><table class="oc-table"><thead><tr>${
          head.map((h) => `<th>${_renderInlineMd(h)}</th>`).join("")
        }</tr></thead>${
          body.length ? `<tbody>${body.map((r) => {
            const rowCritical = _isImportantPhrase(r.join(" "), 400);
            return `<tr>${r.map((c) => `<td>${_renderTableCell(c, rowCritical)}</td>`).join("")}</tr>`;
          }).join("")}</tbody>` : ""
        }</table></div>`);
        continue;
      }
    }
    const headingMatch = line.match(/^(#{1,4})\s+(.+)$/);
    if (headingMatch) {
      out.push(`<h4 class="ans-subhead">${_renderInlineMd(headingMatch[2])}</h4>`);
      i += 1;
      continue;
    }
    if (line.startsWith(">")) {
      const quotes = [];
      while (i < lines.length && String(lines[i] || "").trim().startsWith(">")) {
        quotes.push(String(lines[i] || "").trim().replace(/^>\s?/, ""));
        i += 1;
      }
      out.push(`<blockquote class="ans-callout">${quotes.map((q) => `<div>${_renderInlineMd(q, { criticalContext: _isImportantPhrase(q, 400) })}</div>`).join("")}</blockquote>`);
      continue;
    }
    if (/^[-*•]\s+/.test(line)) {
      out.push(collectList(false));
      continue;
    }
    if (/^\d+[.)、]\s+/.test(line)) {
      out.push(collectList(true));
      continue;
    }
    out.push(`<p>${_renderInlineMd(line, { criticalContext: _isImportantPhrase(line, 400) })}</p>`);
    i += 1;
  }
  return out.join("");
}

export function formatAnswerMarkdown(text) {
  const cleaned = _collapseMultilineBold(_scrubInternalTokens(text));
  const lines = String(cleaned || "").split(/\n+/);
  return _renderAnswerBody(lines);
}

/* opts.citeSeek：引用带时间戳时附“定位”按钮；点击行为由宿主页决定
   （聊天页用它跳推理工作台并定位播放器；不处理该事件的页面不会传此开关）。
   opts.compact：工作台“当前回答”只渲染结论/指标/事件链，覆盖与引用另有专区。 */
export function answerCard(card, opts = {}) {
  const full = card || {};
  const text = _collapseMultilineBold(lx(full.text) || "");
  const interpretation = full.interpretation || {};
  const coverage = normalizeCoverage(full);
  const resolvedCoverage = (coverage && Object.keys(coverage).length) ? coverage : (full.evidence_coverage || {});
  const gaps = resolvedCoverage.unscanned_ranges || resolvedCoverage.gaps || resolvedCoverage.unseen || [];
  const sections = _splitAnswerText(_cleanCoverageClaim(text, gaps.length > 0));
  const chain = _chainNodes(full, sections.chain);
  const time = interpretation.time_s ?? _parseClock(sections.time);
  const timeError = interpretation.time_error_s;
  const parsedCount = String(sections.count || "").match(/(\d+)\s*([人辆个名处只])?/);
  const countValue = interpretation.count_value ?? (parsedCount ? Number(parsedCount[1]) : null);
  const countUnit = (LANG === "en" ? interpretation.count_unit_en : interpretation.count_unit_zh)
    || (parsedCount ? parsedCount[2] : "");
  const explicitStatus = full.evidence_status || full.reasoning?.status;
  const sufficient = full.evidence_status === "sufficient" || full.evidence_status === "insufficient"
    || full.evidence_status === "contradicted"
    ? full.evidence_status === "sufficient"
    : (explicitStatus === "sufficient" || explicitStatus === "insufficient"
      || explicitStatus === "contradicted"
      ? explicitStatus === "sufficient"
      : (full.assessment?.sufficient === true
        || full.evidence_coverage?.sufficient === true
        || resolvedCoverage.sufficient === true));
  const rawDegradations = full.reasoning?.degradations || full.degradations || [];
  const degradationCodes = rawDegradations
    .map((item) => (typeof item === "string" ? item : item?.code || item?.reason || ""))
    .filter((code) => code && !code.startsWith("termination="));
  const selfReviewedOnly = full.self_reviewed_only === true || (
    full.execution_degraded === false
    && full.independent_endorsement === false
    && (full.stop_status === "partial" || full.stop_status === "partial_verified")
  );
  const degraded = full.execution_degraded === false
    ? false
    : (full.reasoning?.status === "degraded" || degradationCodes.length > 0);
  // 051 L3.1: a verified proposition subset coexisting with rejected propositions is
  // partial_verified — still a degradation (never "answered"), but labelled distinctly
  // so users see what was verified instead of a blanket "degraded".
  const partialVerified = full.stop_status === "partial_verified";
  const questionType = full.question_type || full.reasoning_trace?.question_type
    || full.reasoning?.question_type || "";
  const level = full.level || "A2";
  const citations = full.citations || [];
  const limits = [
    ...(full.limitations || []),
    ...degradationCodes,
  ].map(_limitLabel).filter(Boolean);
  const uniqueLimits = [...new Set(limits)];
  const statement = lx(resolvedCoverage.statement) || lx(full.evidence_coverage?.statement);
  const coverageHtml = coverageBarHtml(resolvedCoverage)
    || (statement ? `<div class="hint">${esc(statement)}</div>` : "");
  const citationsHtml = citations.map((c, idx) => {
    const rawLabel = lx(c.label) || "";
    const timeValue = c.time_s ?? c.locator?.time;
    const win = c.window || c.locator?.window;
    const frameUrl = c.frame_url || c.locator?.frame_url || "";
    const thumbHtml = (c.accessible && frameUrl)
      ? `<img class="ans-cite-thumb" src="${esc(frameUrl)}" alt="${esc(rawLabel || `frame-${idx + 1}`)}" loading="lazy">`
      : "";
    const label = (rawLabel && !/^(?:obs|cit|clm)_/i.test(rawLabel))
      ? rawLabel
      : (win && win.t_start != null && win.t_end != null
        ? `${LANG === "en" ? "Clip" : "片段"} ${Number(win.t_start).toFixed(1)}–${Number(win.t_end).toFixed(1)}s`
        : `${t("card.observation", LANG)} #${idx + 1}`);
    const boxCount = Array.isArray(c.overlays) ? c.overlays.length : Number(c.overlay_count || 0);
    const boxPill = boxCount > 0 ? ` · <span class="hint">${esc(t("card.boxesCount", LANG, { n: boxCount }))}</span>` : "";
    const seek = (opts.citeSeek && timeValue != null && Number.isFinite(Number(timeValue)))
      ? ` <button type="button" class="btn sm" data-seek-cite="${Number(timeValue)}">${esc(t("card.seek", LANG))}</button>`
      : "";
    return `<li>${thumbHtml}<span>${esc(label)}</span>${timeValue != null
      ? ` · <span class="mono">${esc(_fmtClock(timeValue))}</span>` : ""}${boxPill}${seek}</li>`;
  }).join("");
  const rawFrames = Array.isArray(full.evidence_frames) && full.evidence_frames.length
    ? full.evidence_frames
    : citations
      .filter((c) => c?.frame_url || c?.locator?.frame_url)
      .map((c, idx) => ({
        frame_id: c.citation_id || `cite_f_${idx}`,
        t_s: Number(c.time_s ?? c.locator?.time ?? 0),
        frame_url: c.frame_url || c.locator?.frame_url,
        accessible: c.accessible !== false,
        overlays: Array.isArray(c.overlays) ? c.overlays : [],
        overlay_count: Array.isArray(c.overlays) ? c.overlays.length : Number(c.overlay_count || 0),
      }));
  const frameGallery = rawFrames.filter((f) => f && f.frame_url && f.accessible !== false).slice(0, 6);
  const anyBoxesInGallery = frameGallery.some((f) => Array.isArray(f.overlays) && f.overlays.length > 0);
  const framesHtml = (!opts.compact && frameGallery.length)
    ? `<div class="ans-frames" data-boxes-hidden="0">
      <div class="ans-frames-head">
        <span class="ans-subhead">${esc(t("card.framesTitle", LANG))} (${frameGallery.length})</span>
        ${anyBoxesInGallery ? `<button type="button" class="btn sm" data-toggle-all-boxes>${esc(t("card.hideBoxes", LANG))}</button>` : ""}
      </div>
      <div class="ans-frame-grid">${frameGallery.map((f) => {
        const overlays = Array.isArray(f.overlays) ? f.overlays : [];
        const rects = overlays.map((ov) => {
          const b = Array.isArray(ov?.bbox) ? ov.bbox.map(Number) : [];
          if (b.length !== 4 || b.some((n) => !Number.isFinite(n))) return "";
          const [x, y, w, h] = b;
          if (w <= 0 || h <= 0) return "";
          return `<rect x="${x}" y="${y}" width="${w}" height="${h}" fill="rgba(56,189,248,0.14)" stroke="#38BDF8" stroke-width="2.2" vector-effect="non-scaling-stroke"/>`;
        }).filter(Boolean).join("");
        const sortedTags = [...overlays]
          .filter((ov) => Array.isArray(ov?.bbox) && ov.bbox.length === 4)
          .sort((a, b) => Number(b.confidence || 0) - Number(a.confidence || 0));
        const placedTags = [];
        const chosenTags = [];
        for (const ov of sortedTags) {
          const [x, y] = ov.bbox.map(Number);
          if (!Number.isFinite(x) || !Number.isFinite(y)) continue;
          if (placedTags.some((p) => Math.abs(p.x - x) < 0.14 && Math.abs(p.y - y) < 0.08)) continue;
          placedTags.push({ x, y });
          chosenTags.push(ov);
          if (chosenTags.length >= 4) break;
        }
        const tags = chosenTags.map((ov) => {
          const b = Array.isArray(ov?.bbox) ? ov.bbox.map(Number) : [];
          if (b.length !== 4 || b.some((n) => !Number.isFinite(n))) return "";
          const [x, y] = b;
          const below = y < 0.14;
          const lbl = ov?.track_id ? `#${ov.track_id} ${ov.label || "object"}` : (ov?.label || "object");
          const conf = Number(ov?.confidence || 0);
          return `<span class="ans-box-tag${below ? " below" : ""}" style="position:absolute;left:${(x * 100).toFixed(2)}%;top:${(y * 100).toFixed(2)}%">${esc(lbl)}${conf > 0 ? ` ${conf.toFixed(2)}` : ""}</span>`;
        }).filter(Boolean).join("");
        const ovLayer = rects
          ? `<div class="ans-frame-ov" style="position:absolute;inset:0;pointer-events:none;"><svg class="ans-frame-svg" viewBox="0 0 1 1" preserveAspectRatio="none" style="position:absolute;inset:0;width:100%;height:100%;display:block;">${rects}</svg>${tags}</div>`
          : "";
        const boxCount = overlays.length;
        const tSec = Number(f.t_s || 0);
        const hudBtn = opts.citeSeek
          ? `<button type="button" class="btn sm" data-seek-hud="${tSec}">${esc(t("card.openHud", LANG))}</button>`
          : "";
        return `<div class="ans-frame-card">
          <div class="ans-frame-stage">
            <img class="ans-frame-img" src="${esc(f.frame_url)}" alt="${esc(_fmtClock(tSec))}" loading="lazy">
            ${ovLayer}
          </div>
          <div class="ans-frame-bar">
            <span class="ans-frame-meta"><b class="mono">${esc(_fmtClock(tSec))}</b>
              <span class="pill ${boxCount ? "green" : ""}">${esc(boxCount ? t("card.boxesCount", LANG, { n: boxCount }) : t("card.noBoxes", LANG))}</span>
            </span>
            <span class="ans-frame-actions">${hudBtn}</span>
          </div>
        </div>`;
      }).join("")}</div>
    </div>` : "";
  const metrics = [];
  if (time != null) {
    metrics.push(`<span class="ans-metric"><b>${esc(t("card.time", LANG))}</b><span>${esc(_fmtClock(time))}${timeError != null
      ? ` <small>±${Number(timeError).toFixed(1)}s</small>` : ""}</span></span>`);
  }
  if (countValue != null) {
    metrics.push(`<span class="ans-metric"><b>${esc(t("card.count", LANG))}</b><span>${esc(String(countValue))}${esc(countUnit)}</span></span>`);
  }
  const chainHtml = chain.length ? `<div class="ans-chain">
    <div class="ans-subhead">${esc(t("card.eventChain", LANG))}</div>
    <ol class="ans-timeline">${chain.map((node) => `
      <li><span class="ans-node ${node.kind}"></span>
        <span class="mono">${node.time != null ? esc(_fmtClock(node.time)) : "—"}</span>
        <span class="ans-chain-label">${esc(node.label)}</span>
        <span class="ans-pill ${node.kind}">${esc(t(node.kind === "inferred" ? "card.inferred" : "card.observed", LANG))}</span>
      </li>`).join("")}</ol></div>` : "";
  return `<div class="oc-card answer-card a2ui-answer" data-card="answer" data-level="${esc(level)}">
    <div class="ans-head">
      <span class="ans-kicker">${icon("eye", { size: 14 })}<span>${esc(t("card.answer", LANG))}</span></span>
      ${questionType ? `<span class="ans-badge">${esc(questionType)}</span>` : ""}
      <span class="ans-badge ${sufficient ? "ok" : "warn"}">${esc(t(sufficient ? "card.evidenceSufficient" : "card.evidenceInsufficient", LANG))}</span>
      ${degraded ? `<span class="ans-badge warn">${esc(t(partialVerified ? "card.partialVerified" : "card.degraded", LANG))}</span>` : (selfReviewedOnly ? `<span class="ans-badge">${esc(t("card.selfReviewed", LANG))}</span>` : "")}
    </div>
    ${sections.main.length ? `<div class="ans-conclusion">${_renderAnswerBody(sections.main)}</div>`
      : (text ? `<div class="ans-conclusion">${_renderAnswerBody(text.split(/\n+/))}</div>` : "")}
    ${metrics.length ? `<div class="ans-metrics">${metrics.join("")}</div>` : ""}
    ${chainHtml}
    ${framesHtml}
    ${sections.followup ? `<div class="ans-followup">${esc(sections.followup)}</div>` : ""}
    ${!opts.compact && coverageHtml ? `<div class="ans-coverage"><div class="ans-subhead">${esc(t("card.coverage", LANG))}</div>${coverageHtml}</div>` : ""}
    ${!opts.compact ? (citations.length
      ? `<details class="agent-trace ans-cites"><summary>${esc(t("card.citations", LANG))} (${citations.length})</summary><ul>${citationsHtml}</ul></details>`
      : `<div class="hint">${esc(t("card.noCitations", LANG))}</div>`) : ""}
    ${!opts.compact && uniqueLimits.length ? `<div class="ans-limits"><div class="ans-subhead">${esc(t("card.limitations", LANG))}</div><ul>${uniqueLimits.map((item) => `<li>${esc(item)}</li>`).join("")}</ul></div>` : ""}
  </div>`;
}

export function planCard(card) {
  const goal = lx(card.goal);
  const steps = (card.steps || []).map((s, i) =>
    `<li><span class="mono">${esc(s.id || s.step_id || `step${i + 1}`)}</span>
      · ${esc(s.use || "")} ${s.checkpoint ? "· checkpoint" : ""}</li>`).join("");
  const cost = card.estimated_cost || {};
  const risks = (card.degradation_risks || []).map((r) => lx(r)).filter(Boolean)
    .map((r) => `<li>${esc(r)}</li>`).join("");
  const boundary = lx(card.data_boundary?.notes);
  return `<div class="oc-card plan-card" data-card="plan" data-plan-id="${esc(card.plan_id || "")}">
    <div class="agent-meta">${icon("report", { size: 14 })}<span>${esc(t("card.planTitle", LANG))} · ${esc(card.level || "")}</span></div>
    ${goal ? `<div class="agent-text">${esc(goal)}</div>` : ""}
    <div class="hint">${esc(t("card.estimated", LANG, {
      calls: cost.calls || 0, s: Math.round(card.estimated_duration_s || 0), cost: cost.amount || 0,
    }))}</div>
    ${steps ? `<div class="hint"><b>${esc(t("card.planSteps", LANG))}</b></div><ul class="hint">${steps}</ul>` : ""}
    ${boundary ? `<div class="hint"><b>${esc(t("card.dataBoundary", LANG))}</b>：${esc(boundary)}</div>` : ""}
    ${risks ? `<div class="hint"><b>${esc(t("card.risks", LANG))}</b></div><ul class="hint">${risks}</ul>` : ""}
  </div>`;
}

export function confirmationCard(card) {
  return `<div class="oc-card confirm-card" data-card="confirmation" data-plan-id="${esc(card.plan_id || "")}">
    <div class="agent-meta">${icon("chat", { size: 14 })}<span>${esc(t("card.planTitle", LANG))}</span></div>
    <div class="event-actions">
      <button class="btn primary" data-act="confirm-plan"
        data-plan-id="${esc(card.plan_id || "")}" data-token="${esc(card.token || "")}">
        ${icon("play", { size: 14 })}${esc(t("card.confirm", LANG))}</button>
      <button class="btn" data-act="cancel-plan">${esc(t("card.cancel", LANG))}</button>
    </div>
    <div class="hint">${esc(card.level || "")} · ${esc(t("card.estimated", LANG, {
      calls: card.estimated_cost?.calls || 0,
      s: Math.round(card.estimated_duration_s || 0),
      cost: card.estimated_cost?.amount || 0,
    }))}</div>
  </div>`;
}

export function actionCard(card) {
  return `<div class="oc-card action-card" data-card="action-confirm"
      data-request-id="${esc(card.request_id || "")}" data-token="${esc(card.token || "")}">
    <div class="agent-meta">${icon("alert", { size: 14 })}<span>${esc(t("card.actionConfirm", LANG))}</span></div>
    <div class="hint">${esc(card.summary || card.action || "")}</div>
    <div class="event-actions" style="margin-top:8px;">
      <button class="btn primary" data-act="confirm-action"
        data-request-id="${esc(card.request_id || "")}" data-token="${esc(card.token || "")}">
        ${esc(t("card.confirm", LANG))}</button>
      <button class="btn" data-act="cancel-action">${esc(t("card.actionCancel", LANG))}</button>
    </div>
  </div>`;
}

export function listCard(card, opts = {}) {
  const title = pick(card, "title_zh", "title_en", "") || card.title || "";
  const items = Array.isArray(card.items) ? card.items : [];
  if (!items.length) {
    return `<div class="oc-card a2ui-list-card" data-card="list">
      ${title ? `<div class="ans-subhead" style="margin-top:0;">${esc(title)}</div>` : ""}
      <div class="hint">${esc(t("card.listEmpty", LANG))}</div>
    </div>`;
  }
  const ordered = Boolean(card.ordered);
  const rows = items.map((item, idx) => {
    const obj = (item && typeof item === "object") ? item : { label: String(item || "") };
    const lead = pick(obj, "label_zh", "label_en", "") || obj.label || obj.title || "";
    const desc = pick(obj, "detail_zh", "detail_en", "") || obj.detail || obj.description || obj.value || "";
    const timeVal = obj.time_s ?? obj.t_s;
    const windowTxt = obj.window || (obj.t_start != null && obj.t_end != null
      ? `${Number(obj.t_start).toFixed(1)}–${Number(obj.t_end).toFixed(1)}s`
      : (timeVal != null && Number.isFinite(Number(timeVal)) ? _fmtClock(timeVal) : ""));
    const badge = pick(obj, "badge_zh", "badge_en", "") || obj.badge || "";
    const tone = ["ok", "warn", "bad"].includes(obj.tone) ? obj.tone : "";
    const seek = (opts.citeSeek && timeVal != null && Number.isFinite(Number(timeVal)))
      ? `<button type="button" class="btn sm" data-seek-cite="${Number(timeVal)}">${esc(t("card.seek", LANG))}</button>`
      : "";
    const rowCritical = _isImportantPhrase(`${lead} ${desc}`, 400);
    const leadImportant = _isImportantPhrase(lead);
    const marker = windowTxt
      ? `<span class="ans-a2ui-time mono${rowCritical ? " is-important" : ""}">${esc(windowTxt)}</span>`
      : ordered
        ? `<span class="ans-a2ui-num${rowCritical ? " is-important" : ""}">${idx + 1}</span>`
        : `<span class="ans-a2ui-dot${rowCritical ? " is-important" : ""}" aria-hidden="true"></span>`;
    return `<div class="ans-a2ui-item" role="listitem">
      <div class="ans-a2ui-marker">${marker}</div>
      <div class="ans-a2ui-body">
        ${lead ? `<div class="ans-a2ui-lead${leadImportant ? " ans-important" : ""}">${_renderInlineMd(lead, { criticalContext: rowCritical })}</div>` : ""}
        ${desc ? `<div class="ans-a2ui-desc">${_renderInlineMd(desc, { criticalContext: rowCritical })}</div>` : ""}
      </div>
      ${(badge || seek) ? `<div class="ans-a2ui-actions">${badge ? `<span class="ans-badge ${tone}">${esc(badge)}</span>` : ""}${seek}</div>` : ""}
    </div>`;
  }).join("");
  return `<div class="oc-card a2ui-list-card" data-card="list">
    ${title ? `<div class="ans-head"><span class="ans-kicker">${icon("table", { size: 14 })}<span>${esc(title)}</span></span></div>` : ""}
    <div class="ans-a2ui-list" role="list">${rows}</div>
  </div>`;
}

export function metricsCard(card) {
  const title = pick(card, "title_zh", "title_en", "") || card.title || t("card.metricsTitle", LANG);
  const items = Array.isArray(card.items) ? card.items : [];
  if (!items.length) return "";
  return `<div class="oc-card a2ui-metrics-card" data-card="metrics">
    <div class="ans-head"><span class="ans-kicker">${icon("eye", { size: 14 })}<span>${esc(title)}</span></span></div>
    <div class="ans-metrics" style="margin-top:0;">${items.map((m) => {
      const label = pick(m, "label_zh", "label_en", "") || m.label || "";
      const val = m.value ?? "—";
      const unit = pick(m, "unit_zh", "unit_en", "") || m.unit || "";
      return `<span class="ans-metric"><b>${esc(label)}</b><span>${esc(String(val))}${unit ? ` <small>${esc(unit)}</small>` : ""}</span></span>`;
    }).join("")}</div>
  </div>`;
}

/** 任意卡片 → HTML */
export function cardHtml(card, opts = {}) {
  if (!card) return "";
  switch (card.type) {
    case "pipeline": return pipelineCard(card);
    case "report": return reportCard(card);
    case "event": return eventCard(card, opts);
    case "table": return tableCard(card);
    case "list": return listCard(card, opts);
    case "metrics": return metricsCard(card);
    case "ask": return askCard(card);
    case "export": return exportCard(card);
    case "answer": return answerCard(card, opts);
    case "plan": return planCard(card);
    case "confirmation": return confirmationCard(card);
    case "action-confirm": return actionCard(card);
    default: return "";
  }
}
