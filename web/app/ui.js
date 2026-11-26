/* ============================================================================
   UI 基元：图标与小组件（返回 HTML 字符串，视图直接拼装）
   图标语言：1.3px 描边、圆端、currentColor（与设计稿 v3 一致，全部内联 SVG，无 CDN）
   ========================================================================== */
import { t } from "./i18n.js?v=20261028a";

export const esc = (s) =>
  String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

/** 引擎写入的双语标记 `[[zh]]…[[/zh]][[en]]…[[/en]]` 按界面语言取一侧。
 *  报告页/任务页直接渲染事件字段时必须走这里，否则用户会看到原始标记。 */
export function localizeText(text, lang = "zh") {
  let s = String(text ?? "");
  s = s.replace(/\[\[zh\]\]([\s\S]*?)\[\[\/zh\]\]\s*\[\[en\]\]([\s\S]*?)\[\[\/en\]\]/g,
    (_, zh, en) => (lang === "zh" ? zh : en));
  s = s.replace(/\[\[zh\]\]([\s\S]*?)\[\[\/zh\]\]/g, (_, zh) => (lang === "zh" ? zh : ""));
  s = s.replace(/\[\[en\]\]([\s\S]*?)\[\[\/en\]\]/g, (_, en) => (lang === "zh" ? "" : en));
  if (lang !== "zh") {
    s = s.replace(/连续过程：/g, "Continuous: ")
      .replace(/；测量结论：/g, "; Measurement: ")
      .replace(/；窗口动态：/g, "; Review: ");
  }
  return s.trim();
}

/** 实体描述写成 `中文 / English`；按语言取一侧，避免英文界面夹中文。 */
export function localizeDesc(desc, lang = "zh") {
  const s = String(desc ?? "");
  if (!s.includes(" / ")) return s;
  const [zh, en] = s.split(" / ");
  return lang === "zh" ? zh : en;
}

/** 模型原话带 `[zh]`/`[en]` 前缀；只显示当前语言那条。 */
export function localizeQuote(quote, lang = "zh") {
  const s = String(quote ?? "");
  if (s.startsWith("[zh]")) return lang === "zh" ? s.slice(4).trim() : "";
  if (s.startsWith("[en]")) return lang === "en" ? s.slice(4).trim() : "";
  return localizeText(s, lang);
}

const PATHS = {
  search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
  image: '<rect x="3" y="4" width="18" height="16" rx="3"/><circle cx="9" cy="10" r="1.6"/><path d="m4 17 4.5-4.5L13 17l3-3 4 4"/>',
  video: '<rect x="3" y="5" width="18" height="14" rx="3"/><path d="m10 9 5 3-5 3Z"/>',
  frames: '<rect x="3" y="5" width="18" height="14" rx="3"/><path d="M8 9v6M12 9v6M16 9v6"/>',
  scan: '<path d="M4 4v16M12 4v16M20 4v16"/>',
  folder: '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h6a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z"/>',
  list: '<path d="M8 6h13M8 12h13M8 18h13M3.5 6h.01M3.5 12h.01M3.5 18h.01"/>',
  table: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M3 10h18M9 10v10"/>',
  alert: '<path d="M12 4.5 21 19H3Z"/><path d="M12 10v4M12 16.5h.01"/>',
  report: '<path d="M6 3h8l5 5v13H6Z"/><path d="M14 3v5h5"/><path d="M9 13h6M9 17h4"/>',
  pack: '<path d="m12 3 8 4.5v9L12 21l-8-4.5v-9Z"/><path d="m4 7.5 8 4.5 8-4.5M12 12v9"/>',
  gauge: '<path d="M4 18a8 8 0 1 1 16 0"/><path d="m12 14 4-4"/><circle cx="12" cy="15" r="1.2"/>',
  settings: '<path d="M12 15.5a3.5 3.5 0 1 0 0-7 3.5 3.5 0 0 0 0 7Z"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.9l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-2.9 1.2 2 2 0 1 1-4 0 1.7 1.7 0 0 0-2.9-1.2l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1A1.7 1.7 0 0 0 3 15a2 2 0 1 1 0-4 1.7 1.7 0 0 0 1.5-2.6l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1A1.7 1.7 0 0 0 10 4.1a2 2 0 1 1 4 0 1.7 1.7 0 0 0 2.9 1.2l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1A1.7 1.7 0 0 0 21 11a2 2 0 1 1 0 4Z"/>',
  globe: '<circle cx="12" cy="12" r="8"/><path d="M4 12h16M12 4c2.5 3 2.5 13 0 16M12 4c-2.5 3-2.5 13 0 16"/>',
  play: '<path d="M8 5v14l11-7Z" fill="currentColor" stroke="none"/>',
  pause: '<path d="M9 5v14M15 5v14"/>',
  prev: '<path d="M19 20 9 12l10-8Z"/>',
  next: '<path d="M5 20 15 12 5 4Z"/>',
  chevL: '<path d="m14 6-6 6 6 6"/>',
  chevR: '<path d="m10 6 6 6-6 6"/>',
  chevD: '<path d="m6 10 6 6 6-6"/>',
  arrowL: '<path d="M19 12H6m5 6-6-6 6-6"/>',
  arrowR: '<path d="M5 12h13m-5-6 6 6-6 6"/>',
  spike: '<path d="M4 18h3l3-9 3 14 3-11 2 6h2"/>',
  download: '<path d="M12 4v11m0 0 4-4m-4 4-4-4M5 20h14"/>',
  check: '<path d="m5 13 4 4 10-10"/>',
  x: '<path d="M6 6l12 12M18 6 6 18"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  refresh: '<path d="M20 11a8 8 0 1 0-2.3 5.7"/><path d="M20 5v6h-6"/>',
  user: '<circle cx="12" cy="8.5" r="3.5"/><path d="M5 20c1.2-3.5 4-5.2 7-5.2s5.8 1.7 7 5.2"/>',
  lock: '<rect x="4.5" y="10" width="15" height="10" rx="2.5"/><path d="M8 10V7.5a4 4 0 0 1 8 0V10"/>',
  mail: '<rect x="3" y="5.5" width="18" height="13" rx="2.5"/><path d="m4 7 8 6 8-6"/>',
  eye: '<path d="M2.5 12S6 6.5 12 6.5 21.5 12 21.5 12S18 17.5 12 17.5 2.5 12 2.5 12Z"/><circle cx="12" cy="12" r="2.8"/>',
  shield: '<path d="M12 3.5 19 6v6c0 4.2-3 7.2-7 8.5-4-1.3-7-4.3-7-8.5V6Z"/><path d="m9 12 2.2 2.2L15.5 10"/>',
  clock: '<circle cx="12" cy="12" r="8"/><path d="M12 8v4.5l3 2"/>',
  filter: '<path d="M4 6h16M7 12h10M10 18h4"/>',
  pin: '<path d="M12 21s6-5.2 6-10a6 6 0 1 0-12 0c0 4.8 6 10 6 10Z"/><circle cx="12" cy="11" r="2.2"/>',
  layers: '<path d="m12 3 8 4.5-8 4.5-8-4.5Z"/><path d="m4 12 8 4.5 8-4.5M4 16.5 12 21l8-4.5"/>',
  info: '<circle cx="12" cy="12" r="8"/><path d="M12 11v5M12 8h.01"/>',
  upload: '<path d="M12 16V5m0 0L8 9m4-4 4 4M5 19h14"/>',
  clip: '<path d="M9 5h9a2 2 0 0 1 2 2v9M4 8h9a2 2 0 0 1 2 2v9H6a2 2 0 0 1-2-2Z"/>',
  cpu: '<rect x="7" y="7" width="10" height="10" rx="2"/><path d="M4 10h3M4 14h3M17 10h3M17 14h3M10 4v3M14 4v3M10 17v3M14 17v3"/>',
  sparkle: '<path d="M12 4v6M12 14v6M4 12h6M14 12h6"/>',
  trash: '<path d="M5 7h14M9 7V5h6v2M7 7l1 13h8l1-13"/>',
  history: '<path d="M4 12a8 8 0 1 0 8-8 8 8 0 0 0-6.9 4"/><path d="M4 4v4h4"/><path d="M12 8v4.5l3 2"/>',
  menu: '<path d="M4 6h16M4 12h16M4 18h16"/>',
  bell: '<path d="M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.7 21a2 2 0 0 1-3.4 0"/>',
  send: '<path d="M5 12h14M13 6l6 6-6 6"/>',
  mic: '<rect x="9" y="2" width="6" height="12" rx="3"/><path d="M5 10a7 7 0 0 0 14 0"/><path d="M12 19v3"/>',
  book: '<path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20V2H6.5A2.5 2.5 0 0 0 4 4.5v15Z"/><path d="M4 19.5A2.5 2.5 0 0 0 6.5 22H20v-5"/>',
  timer: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  more: '<circle cx="12" cy="5" r="1.6"/><circle cx="12" cy="12" r="1.6"/><circle cx="12" cy="19" r="1.6"/>',
  chat: '<path d="M21 11.5a8.4 8.4 0 0 1-8.5 8.5 8.5 8.5 0 0 1-3.8-.9L3 21l1.9-5.7A8.4 8.4 0 0 1 4 11.5 8.5 8.5 0 0 1 12.5 3 8.4 8.4 0 0 1 21 11.5Z"/>',
  arrowUpRight: '<path d="M7 17 17 7M8 7h9v9"/>',
  arrowUp: '<path d="M12 19V5m0 0-5 5m5-5 5 5"/>',
  panel: '<rect x="3.5" y="4" width="17" height="16" rx="3"/><path d="M9 4v16"/>',
  file: '<path d="M6 3h8l5 5v13H6Z"/><path d="M14 3v5h5"/>',
  grid: '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
};

export function icon(name, { size = 16, stroke = 1.3, cls = "" } = {}) {
  const d = PATHS[name] || PATHS.info;
  return `<svg class="${cls}" width="${size}" height="${size}" viewBox="0 0 24 24" fill="none"
    stroke="currentColor" stroke-width="${stroke}" stroke-linecap="round" stroke-linejoin="round">${d}</svg>`;
}

/* ---------- 组件 ---------- */
export const pill = (text, tone = "grey", extra = "") =>
  `<span class="pill ${tone}" ${extra}>${text}</span>`;

export const dotPill = (text, tone = "grey") =>
  `<span class="dot-pill"><span class="dot ${tone}"></span>${text}</span>`;

export const card = (title, body, { right = "", hero = false, id = "", pad = true } = {}) => `
  <section class="card ${hero ? "hero" : ""}" ${id ? `id="${id}"` : ""}>
    ${title ? `<div class="hd"><h3>${title}</h3>${right}</div>` : ""}
    <div class="${pad ? "bd" : ""}">${body}</div>
  </section>`;

export const stat = (k, v, { small = false, tone = "" } = {}) =>
  `<div class="stat"><div class="k">${k}</div><div class="v ${small ? "small" : ""} ${tone}">${v}</div></div>`;

export const notice = (html, tone = "") => `<div class="notice ${tone}">${html}</div>`;

export const empty = (text, hint = "", iconName = "info") => `
  <div class="empty"><div class="ico-wrap">${icon(iconName, { size: 22 })}</div>
  <div>${text}</div>${hint ? `<div class="hint" style="margin-top:6px;">${hint}</div>` : ""}</div>`;

export const kv = (rows) => `
  <table class="kv">${rows
    .filter(Boolean)
    .map(([k, v]) => `<tr><td class="k">${k}</td><td class="v">${v}</td></tr>`)
    .join("")}</table>`;

export const bar = (value, max, { tone = "", label = "" } = {}) => {
  const pct = max ? Math.max(0, Math.min(100, Math.round((value / max) * 100))) : 0;
  return `<div class="bar ${tone}"><span style="width:${pct}%"></span></div>
    ${label ? `<div class="hint" style="margin-top:5px;">${label}</div>` : ""}`;
};

export const pageHead = (title, sub = "", right = "") => `
  <div class="page-head"><h1>${title}</h1>${sub ? `<div class="sub">${sub}</div>` : ""}
  <div class="spacer"></div>${right}</div>`;

/** 台账管线（013 流量统计 / 014 区域监测）的阶段键与顺序。
 *  顺序以服务端给的对象键序为准，这里只是缺键时的回退，避免前端自成一套。 */
const FLOW_ORDER = ["scan", "ledger", "crops", "report", "hud"];
const isFlowStage = (k) => FLOW_ORDER.includes(k);

/** 阶段条：状态与耗时都来自观影包。
 *  碰撞任务用 P0–P6（P3P4 并行档拆成两格）；hazard 任务用 P0/L0/L1/P2/P6，
 *  因为 P1/P3/P4/P5 在 hazard 链路里根本没有执行，不能显示成"已完成"；
 *  统计/监测任务用台账管线的五个阶段——画成 P0–P6 会让跑完的任务看起来还没跑。 */
export function stageBar(stages, lang) {
  const keys = Object.keys(stages || {});
  if (keys.some(isFlowStage)) {
    const order = keys.filter(isFlowStage);
    const cells = order.map((k, i) => {
      const st = stages?.[k] || { state: "pending" };
      const state = ["done", "running", "failed", "skipped", "pending"].includes(st.state) ? st.state : "pending";
      const cue = state === "done" ? "done" : state === "running" ? "active"
        : state === "failed" ? "failed" : state === "skipped" ? "skipped" : "";
      const mark = state === "done" ? "✓" : state === "failed" ? "!" : state === "skipped" ? "–" : String(i);
      const dur = st.duration_s != null ? `<div class="hint">${st.duration_s.toFixed(1)}s</div>` : "";
      const conn = i < order.length - 1
        ? `<span class="conn ${stages?.[order[i + 1]]?.state === "done" && state === "done" ? "done"
            : state === "done" ? "partial" : ""}"></span>` : "";
      return `<div class="node"><span class="cue ${cue}">${mark}</span>
        <span class="nm ${cue}">${t(`stage.flow.${k}`, lang)}</span>${dur}</div>${conn}`;
    }).join("");
    return `<div class="stages">${cells}</div>`;
  }
  const hazard = !!stages && ("L1" in stages || ("L0" in stages && !("P1" in stages)));
  const order = hazard
    ? ["P0", "L0", "L1", "P2", "P6"]
    : ["P0", "P1", "P2", "P3", "P4", "P5", "P6"];
  const cells = order.map((k, i) => {
    const st = stages?.[k] || { state: "pending" };
    const cue = st.state === "done" ? "done" : st.state === "active" ? "active"
      : st.state === "failed" ? "failed" : st.state === "skipped" ? "skipped" : "";
    const mark = st.state === "done" ? "✓" : st.state === "failed" ? "!" : st.state === "skipped" ? "–" : String(i);
    const dur = st.duration_s != null ? `<div class="hint">${st.duration_s.toFixed(1)}s</div>` : "";
    const conn = i < order.length - 1
      ? `<span class="conn ${stages?.[order[i + 1]]?.state === "done" && st.state === "done" ? "done"
          : st.state === "done" ? "partial" : ""}"></span>` : "";
    return `<div class="node"><span class="cue ${cue}">${mark}</span>
      <span class="nm ${cue}">${t(`stage.${k}`, lang)}</span>${dur}</div>${conn}`;
  }).join("");
  return `<div class="stages">${cells}</div>`;
}

/** 迷你折线（证据曲线/成本柱都用它；数据为空时画基线而不是假曲线） */
export function sparkline(values, { w = 300, h = 64, color = "var(--brand)", marker = true } = {}) {
  const vals = (values || []).filter((v) => isFinite(v));
  if (!vals.length) {
    return `<svg class="curve" style="height:${h}px" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none">
      <line x1="0" y1="${h - 4}" x2="${w}" y2="${h - 4}" stroke="var(--grid)" stroke-width="1"/></svg>`;
  }
  const min = Math.min(...vals), max = Math.max(...vals);
  const span = max - min || 1;
  const X = (i) => (i / Math.max(1, vals.length - 1)) * w;
  const Y = (v) => h - 5 - ((v - min) / span) * (h - 12);
  const d = vals.map((v, i) => `${i ? "L" : "M"}${X(i).toFixed(1)} ${Y(v).toFixed(1)}`).join(" ");
  const peak = vals.indexOf(max);
  return `<svg class="curve" style="height:${h}px" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none">
    <line x1="0" y1="${Y(max).toFixed(1)}" x2="${w}" y2="${Y(max).toFixed(1)}" stroke="var(--grid)" stroke-width="1"/>
    <path d="${d}" fill="none" stroke="${color}" stroke-width="1.6"/>
    ${marker ? `<circle cx="${X(peak).toFixed(1)}" cy="${Y(max).toFixed(1)}" r="3.2" fill="var(--danger)"/>` : ""}
  </svg>`;
}

/** 极简 Markdown → HTML（只支持报告用到的：标题/表格/列表/粗体/行内码/引用/图片）
 *  `resolveSrc` 用于把产物里的相对路径（如 `frames/x.jpg`）换成受权媒体地址。 */
export function mdToHtml(md, { resolveSrc = (src) => src } = {}) {
  // 跨行（≤3 行、不含空行）的 **粗体** 对先折叠成单行，行级解析才能配对。
  const normalized = String(md || "").replace(
    /\*\*((?:[^*\n]|\n(?!\n)){1,240}?)\*\*/g,
    (_, inner) => `**${inner.replace(/\s*\n\s*/g, " ").trim()}**`,
  );
  const lines = normalized.split("\n");
  const out = [];
  let inTable = false, inList = false, inFrames = false;
  const closeList = () => { if (inList) { out.push("</ul>"); inList = false; } };
  const closeTable = () => { if (inTable) { out.push("</table>"); inTable = false; } };
  const closeFrames = () => { if (inFrames) { out.push("</div>"); inFrames = false; } };
  const inline = (s) => esc(s)
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<b>$1</b>")
    .replace(/\*([^*\n]+)\*/g, "<i>$1</i>")
    // 落单的 **（截断/笔误）不再以字面星号残留。
    .replace(/\*\*/g, "")
    .replace(/\[([^\]]+)\]\(([^)]+)\)/g, '<a href="$2">$1</a>');
  for (const raw of lines) {
    const line = raw.replace(/\s+$/, "");
    if (!line.trim()) { closeList(); closeTable(); closeFrames(); continue; }
    if (/^-{3,}$/.test(line.trim())) {
      closeList(); closeTable(); closeFrames();
      out.push("<hr>");
      continue;
    }
    const img = line.match(/^!\[([^\]]*)\]\(([^)]+)\)$/);
    if (img) {
      closeList(); closeTable();
      if (!inFrames) { out.push('<div class="md-frames">'); inFrames = true; }
      const alt = esc(img[1]);
      out.push(`<figure><img loading="lazy" alt="${alt}" src="${esc(resolveSrc(img[2]))}"><figcaption>${alt}</figcaption></figure>`);
      continue;
    }
    closeFrames();
    if (/^\|/.test(line)) {
      const cells = line.split("|").slice(1, -1).map((c) => c.trim());
      if (cells.every((c) => /^-{2,}$/.test(c) || !c)) continue;
      if (!inTable) { out.push('<table>'); inTable = true; out.push(`<tr>${cells.map((c) => `<th>${inline(c)}</th>`).join("")}</tr>`); }
      else out.push(`<tr>${cells.map((c) => `<td>${inline(c)}</td>`).join("")}</tr>`);
      continue;
    }
    closeTable();
    const h = line.match(/^(#{1,4})\s+(.*)$/);
    if (h) { closeList(); const lvl = Math.min(4, h[1].length + 2); out.push(`<h${lvl}>${inline(h[2])}</h${lvl}>`); continue; }
    const li = line.match(/^\s*(?:[-*]|\d+\.)\s+(.*)$/);
    if (li) { if (!inList) { out.push("<ul>"); inList = true; } out.push(`<li>${inline(li[1])}</li>`); continue; }
    const bq = line.match(/^>\s?(.*)$/);
    if (bq) {
      closeList();
      const isConclusion = /^\*\*(明确结论|Explicit conclusion)/.test(bq[1]);
      const style = isConclusion
        ? "margin:12px 0;padding:12px 14px;border-left:4px solid var(--danger);background:var(--danger-bg);color:var(--danger-ink);font-size:15px;font-weight:800"
        : "margin:8px 0;padding-left:10px;border-left:3px solid var(--line-2);color:var(--ink-3)";
      out.push(`<blockquote${isConclusion ? ' class="conclusion"' : ""} style="${style}">${inline(bq[1])}</blockquote>`);
      continue;
    }
    out.push(`<p>${inline(line)}</p>`);
  }
  closeList(); closeTable(); closeFrames();
  return out.join("\n");
}
