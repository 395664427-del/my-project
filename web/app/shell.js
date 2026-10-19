/* ============================================================================
   外壳：顶栏 + 左导航 + 横幅 + 视图挂载
   所有页面共用一份 chrome，视图只负责 #view 里的内容（避免 11 份重复顶栏）。
   ========================================================================== */
import { t, LANG, setLang, toggleLang, audit, auditDom } from "./i18n.js";
import { Store, boot } from "./api.js";
import { icon, esc, notice } from "./ui.js";

const LOGO = "../docs/branding/assets/light-logo.png";

export const NAV = [
  { group: "nav.group.work" },
  { path: "index.html", key: "nav.overview", icon: "search" },
  { path: "tasks.html", key: "nav.tasks", icon: "table" },
  { path: "events.html", key: "nav.events", icon: "alert", needsTask: true },
  { path: "report.html", key: "nav.reports", icon: "report", needsTask: true },
  { group: "nav.group.config" },
  { path: "packs.html", key: "nav.packs", icon: "pack" },
  { path: "observability.html", key: "nav.observability", icon: "gauge" },
  { path: "settings.html", key: "nav.settings", icon: "settings" },
];

export const qs = (name, def = "") => new URLSearchParams(location.search).get(name) || def;

function navHtml(active, taskId) {
  return NAV.map((item) => {
    if (item.group) return `<div class="hint" style="padding:10px 12px 4px;">${t(item.group)}</div>`;
    const on = item.path === active;
    const href = item.path + (item.needsTask && taskId ? `?id=${encodeURIComponent(taskId)}` : "");
    return `<a href="${href}" class="${on ? "on" : ""}">
      <span class="ico">${icon(item.icon, { size: 16 })}</span>${t(item.key)}</a>`;
  }).join("");
}

function shellHtml(active, taskId, title, subtitle) {
  return `
  <header class="topbar">
    <img class="logo" src="${LOGO}" alt="${esc(t("brand.name"))}">
    <div class="divider"></div>
    <div>
      <div class="title" id="shellTitle">${title || esc(t("brand.name"))}</div>
      <div class="subtitle" id="shellSub">${subtitle || esc(t("brand.slogan"))}</div>
    </div>
    <div class="spacer"></div>
    <span id="shellChips" class="row" style="gap:8px;"></span>
    <button class="btn ghost" id="btnLang">${esc(t("common.langSwitch"))}</button>
    <div class="avatar">${esc((LANG === "zh" ? "九" : "P"))}</div>
  </header>
  <div class="shell">
    <nav class="nav">${navHtml(active, taskId)}</nav>
    <main class="main" id="view"></main>
  </div>`;
}

/**
 * 挂载一个视图。
 * @param {object} opts
 * @param {(ctx:object)=>Promise<void>|void} opts.view  视图函数（往 ctx.main 里渲染）
 * @param {string} opts.active  当前页面文件名（用于导航高亮）
 * @param {string} opts.title   顶栏标题（可被视图覆盖）
 */
export async function mount({ view, active, title = "", subtitle = "", taskId = qs("id") }) {
  document.getElementById("app").innerHTML = shellHtml(active, taskId, title, subtitle);
  const main = document.getElementById("view");
  const chips = document.getElementById("shellChips");

  // 语言按钮：切完重挂（保持当前页面与参数）
  document.getElementById("btnLang").onclick = () => {
    toggleLang();
    mount({ view, active, title, subtitle, taskId });
  };
  // 主题/动效偏好先于渲染应用（FR-054：不得先播动效再切换）
  applyMotionPref();
  // 语言解析结果同步到 <html lang>：页面壳里静态写的是 zh-CN，浏览器语言为 en 时首屏会对不上
  setLang(LANG);

  await boot();
  renderChips(chips);

  const ctx = {
    main,
    taskId,
    mode: Store.mode,
    setTitle: (tt, sub) => {
      document.getElementById("shellTitle").textContent = tt || "";
      document.getElementById("shellSub").textContent = sub || "";
      document.title = `${tt || t("brand.name")} · ${t("brand.en")}`;
    },
    notice: (html, tone) => { main.insertAdjacentHTML("afterbegin", notice(html, tone)); },
  };

  try {
    await view(ctx);
  } catch (err) {
    main.innerHTML = notice(`页面渲染失败：${esc(err && err.message ? err.message : String(err))}
      <div class="hint" style="margin-top:6px;">${esc(t("state.errorHint"))}</div>`, "bad");
    console.error(err);
  }
  // i18n 自检：DOM 里有取不到译文的 key 就在界面上说出来（不静默）
  const bad = auditDom(main);
  if (bad.length) {
    main.insertAdjacentHTML("beforeend",
      notice(`双语自检：${bad.length} 个 key 取不到译文（<span class="mono">${esc(bad.slice(0, 6).join(", "))}</span>）`, "warn"));
  }
}

function renderChips(el) {
  const chips = [];
  if (Store.mode === "dev") {
    chips.push(`<span class="dot-pill"><span class="dot ok"></span>${esc(t("common.measured"))} · runs/</span>`);
  } else {
    chips.push(`<span class="dot-pill"><span class="dot dashed"></span>${esc(t("common.demoData"))}</span>`);
  }
  // 自检徽章：缺翻与**重复定义**都报（重复会让"改一处不生效"）
  const a = audit();
  const dups = a.duplicates ? a.duplicates.length : 0;
  chips.push(`<span class="dot-pill"><span class="dot ${a.ok && !dups ? "ok" : "bad"}"></span>
    双语 ${a.missing.length} 缺翻 · ${dups} 重复</span>`);
  el.innerHTML = chips.join("");
}

/** 动效开关（FR-053/054/055）：持久化 + 尊重系统偏好；OFF 时信息不缺失 */
export function motionPref() {
  const saved = localStorage.getItem("panoptes.motion");
  if (saved === "on" || saved === "off") return saved;
  const sys = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  return sys ? "off" : "on";
}
export function setMotionPref(v) {
  localStorage.setItem("panoptes.motion", v === "off" ? "off" : "on");
  applyMotionPref();
}
export function applyMotionPref() {
  document.documentElement.setAttribute("data-motion", motionPref());
}

/** 视图常用：把 main 清空并返回它（链式写 DOM 更省事） */
export function clear(el) { el.innerHTML = ""; return el; }

/** 带兜底的空态渲染：数据面缺失时不白屏 */
export function requireMode(ctx) {
  if (Store.mode === "none") {
    ctx.notice(t("common.banner.noData"), "warn");
    return false;
  }
  return true;
}
