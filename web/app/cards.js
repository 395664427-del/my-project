/* ============================================================================
   对话产出卡（原型 design.md §13.2）
   类型：pipeline（管线足迹）/ event（事件结果）/ table（候选对比）/ ask（追问）/ export
   数据纪律：所有数值都来自服务端卡片的 payload，本文件**不做任何计算**，
             只做展示与排序（排序是视图行为，不改变数值）。
   ========================================================================== */
import { t, LANG, registerDict } from "./i18n.js";
import { icon, esc } from "./ui.js";

registerDict({
  zh: {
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
    "stage.L0": "L0 免费信号",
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
    "stage.desc.P3": "连续校验：8fps / ≤90 帧，消除时序伪影",
    "stage.desc.P4": "定量测量：10fps 序列，模板跟踪 + 相位相关 + 间隙扫描（与 P3 并行）",
    "stage.desc.P5": "事件定型与 AR 标注渲染",
    "stage.desc.P6": "六章报告与产物落盘",
    "stage.desc.L0": "逐帧帧差 · 全片 100% · 零 token",
    "card.evidenceComplete": "证据完整",
    "card.evidencePartial": "证据不齐",
    "card.suspected": "疑似",
    "card.time": "时间",
    "card.confidence": "置信度",
    "card.subject": "涉事实体",
    "card.openWorkbench": "打开 AR 证据工作台",
    "card.openReport": "查看报告",
    "card.exportEvidence": "导出证据",
    "card.sortHint": "点击表头排序",
    "card.exportCsv": "导出 CSV",
    "card.mergeReport": "并入报告",
    "card.sample": "示例数据 · 仅供联调，不代表真实模型效果",
    "card.tableSource": "数值来自任务产物；界面不计算，只排序与导出。",
    "card.asking": "正在询问用户",
    "card.downloadEvidence": "下载证据包",
  },
  en: {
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
    "stage.L0": "L0 free signals",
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
    "card.scanSteps": "Scan mode only runs P0 + L0; there are no P1–P6 model steps.",
    "card.frameBasis": "L0 is per-frame; P1/P3 sample at their fps before sending frames to the model (not every frame is a model call).",
    "stage.desc.P0": "Media check: container / decoded frames / duration / resolution",
    "stage.desc.P1": "Window sweep: 5s window / 2s stride, 10fps sampling",
    "stage.desc.P2": "Focused query: candidate 13fps / 704px, Gap triggers",
    "stage.desc.P3": "Continuity check: 8fps / ≤90 frames, removes temporal artifacts",
    "stage.desc.P4": "Quantitative measure: 10fps series, template tracking + phase correlation + gap scan (parallel with P3)",
    "stage.desc.P5": "Event solidification and AR annotation render",
    "stage.desc.P6": "Six-chapter report and artifact write",
    "stage.desc.L0": "Per-frame diff · full duration 100% · zero token",
    "card.evidenceComplete": "Evidence complete",
    "card.evidencePartial": "Evidence incomplete",
    "card.suspected": "Suspected",
    "card.time": "Time",
    "card.confidence": "Confidence",
    "card.subject": "Subject",
    "card.openWorkbench": "Open AR workbench",
    "card.openReport": "View report",
    "card.exportEvidence": "Export evidence",
    "card.sortHint": "Click a header to sort",
    "card.exportCsv": "Export CSV",
    "card.mergeReport": "Merge into report",
    "card.sample": "Sample data · integration only, not real model output",
    "card.tableSource": "Values come from task artifacts; the UI does not compute — only sort and export.",
    "card.asking": "Asking user",
    "card.downloadEvidence": "Download evidence bundle",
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
const SEV_LABEL = { high: "P1", medium: "P2", low: "P3" };

export function stageLabel(key) {
  return t(`stage.${key}`, LANG);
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
      : (raw ? stageLabel(raw) : (done >= total ? t("card.finishing") : statusText("running")));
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
      <span class="k">${esc(s.key || "")}</span></div>`);
    if (i < stages.length - 1) {
      const next = stages[i + 1]?.state;
      const cls = state === "done" && ["done", "skipped"].includes(next) ? "done" : state === "done" ? "active" : "";
      rows.push(`<span class="stage-line ${cls}"></span>`);
    }
  });
  return `<div class="oc-card" data-card="pipeline" data-task-id="${esc(card.task_id || "")}">
    <div class="pipeline-head">
      <span class="live ${live}"></span>
      <span class="label">${esc(t(card.mode === "scan" ? "card.scanPipeline" : "card.pipeline", LANG))} · ${esc(statusText(card.status))}</span>
      ${card.mode === "scan" ? `<span class="evidence-chip">${esc(t("card.scanOnly", LANG))}</span>` : ""}
      ${card.stub_generated ? `<span class="evidence-chip warn">${esc(t("card.stub", LANG))}</span>` : ""}
      <span class="cost">${esc(costBits.join(" · "))}</span>
    </div>
    <div class="stage-track">${rows.join("")}</div>
    ${liveBits.length ? `<div class="hint pipeline-live" style="margin-top:8px;">${esc(liveBits.join(" · "))}</div>` : ""}
    ${pipelineDetailsHtml(card, { open: true })}
    ${card.stub_generated ? `<div class="hint" style="margin-top:8px;color:var(--danger);">${esc(t("card.stubNote", LANG))}</div>` : ""}
  </div>`;
}

/** 执行步骤与参数（对话卡与分析工作台共用；数据全部来自服务端卡片）。 */
export function pipelineDetailsHtml(card, { open = true } = {}) {
  const stages = card.stages || [];
  const usage = card.stage_usage || {};
  const pipeline = card.pipeline || {};
  const p = Object.keys(pipeline).length ? pipeline : (card.plan || {});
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
      <td>${esc(t(`stage.${s.key || ""}`, LANG))}
        ${parallel ? `<span class="evidence-chip">${esc(t("card.parallel", LANG))}</span>` : ""}
        <div class="hint" style="margin-top:2px;">${esc(t(`stage.desc.${s.key || ""}`, LANG))}</div></td>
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
      <span class="sev ${sev}">${SEV_LABEL[sev]}</span>
      <span class="event-title">${esc(pick(card, "name_zh", "name_en", card.event_id))}</span>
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

/** 任意卡片 → HTML */
export function cardHtml(card, opts = {}) {
  if (!card) return "";
  switch (card.type) {
    case "pipeline": return pipelineCard(card);
    case "event": return eventCard(card, opts);
    case "table": return tableCard(card);
    case "ask": return askCard(card);
    case "export": return exportCard(card);
    default: return "";
  }
}
