/* ============================================================================
   A2UI 安全渲染（011 FR-052/087）
   - Agent 只能返回声明式组件（type + props + data_refs + actions），不能返回 HTML/JS
   - 组件类型走 allowlist；未知类型回退到 fallback_text
   - 文本一律 esc()；不执行组件里的任何字符串
   ========================================================================== */
import { esc } from "./ui.js";
import { cardHtml } from "./cards.js?v=20261120a";

export const UI_SPEC_VERSION = "1.0";
export const COMPONENTS = new Set([
  "answer_card", "evidence_card", "search_results", "table",
  "timeline", "confirmation", "dossier", "progress",
  "list", "bullet_list", "metrics", "key_values",
]);

function safeProps(props) {
  if (!props || typeof props !== "object" || Array.isArray(props)) return {};
  const out = {};
  for (const [key, value] of Object.entries(props)) {
    if (typeof value === "string") out[key] = value.slice(0, 4000);
    else if (typeof value === "number" || typeof value === "boolean" || value === null) out[key] = value;
    else if (Array.isArray(value)) out[key] = value.slice(0, 100);
    else if (value && typeof value === "object") out[key] = value;
  }
  return out;
}

export function validateUISpec(spec) {
  if (!spec || typeof spec !== "object") return { ok: false, reason: "not_an_object" };
  if (!/^1\.[0-9]+$/.test(String(spec.ui_spec_version || ""))) {
    return { ok: false, reason: "unsupported_version" };
  }
  if (!Array.isArray(spec.components) || !spec.components.length) {
    return { ok: false, reason: "no_components" };
  }
  for (const component of spec.components) {
    if (!component || typeof component !== "object") return { ok: false, reason: "bad_component" };
    if (!COMPONENTS.has(component.type)) return { ok: false, reason: `unknown_component:${component.type}` };
    if (!/^[a-z][a-z0-9_]*$/.test(String(component.component_id || ""))) {
      return { ok: false, reason: "bad_component_id" };
    }
    if (!Array.isArray(component.data_refs) || !Array.isArray(component.actions)) {
      return { ok: false, reason: "bad_component_shape" };
    }
  }
  return { ok: true };
}

function cardFor(component) {
  const props = safeProps(component.props);
  const base = { ...props };
  switch (component.type) {
    case "answer_card": return { type: "answer", ...base };
    case "evidence_card": return { type: "answer", level: base.level || "A2", ...base };
    case "search_results": return { type: "table", ...base };
    case "table": return { type: "table", ...base };
    case "timeline": return { type: "table", ...base };
    case "confirmation": return { type: "confirmation", ...base };
    case "dossier": return { type: "answer", level: "A4", ...base };
    case "progress": return { type: "pipeline", ...base };
    case "list":
    case "bullet_list": return { type: "list", ...base };
    case "metrics":
    case "key_values": return { type: "metrics", ...base };
    default: return null;
  }
}

/** 渲染声明式 UI；任何非法输入都回退到纯文本，不拼接 HTML。
 *  opts 原样传给 cardHtml（如 { citeSeek } 让带时间戳的引用显示“定位”按钮）。 */
export function renderUISpec(spec, opts = {}) {
  const check = validateUISpec(spec);
  if (!check.ok) {
    const fallback = spec && spec.fallback_text;
    const text = fallback && (fallback.zh || fallback.en) || check.reason;
    return `<div class="hint">${esc(String(text))}</div>`;
  }
  const html = spec.components.map((component) => {
    const card = cardFor(component);
    if (!card) return "";
    const body = cardHtml(card, opts);
    return body ? `<div data-component-id="${esc(component.component_id)}">${body}</div>` : "";
  }).join("");
  if (html) return html;
  const fallback = spec.fallback_text || {};
  return `<div class="hint">${esc(String(fallback.zh || fallback.en || "render_failed"))}</div>`;
}
