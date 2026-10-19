/* ============================================================================
   外壳：顶栏 + 左导航 + 横幅 + 视图挂载
   所有页面共用一份 chrome，视图只负责 #view 里的内容（避免 15 份重复顶栏）。

   登录态（Store.session）在 api 模式下是**服务端真值**（/api/auth/session）：
   未登录 → 转登录页；已登录 → 顶栏显示账号与租户，管理员多一项「系统管理」。
   dev/demo 模式没有后端，不显示账号、也不假装登录，只在横幅里说清数据来源。
   ========================================================================== */
import { t, LANG, setLang, toggleLang, audit, auditDom } from "./i18n.js";
import { Store, boot, logout } from "./api.js";
import { icon, esc, notice } from "./ui.js";

const LOGO = "../docs/branding/assets/light-logo.png";

export const NAV = [
  { group: "nav.group.work" },
  { path: "index.html", key: "nav.overview", icon: "search" },
  { path: "submit.html", key: "nav.submit", icon: "upload" },
  { path: "tasks.html", key: "nav.tasks", icon: "table" },
  { path: "events.html", key: "nav.events", icon: "alert", needsTask: true },
  { path: "report.html", key: "nav.reports", icon: "report", needsTask: true },
  { group: "nav.group.config" },
  { path: "models.html", key: "nav.models", icon: "cpu" },
  { path: "packs.html", key: "nav.packs", icon: "pack" },
  { path: "observability.html", key: "nav.observability", icon: "gauge" },
  { path: "settings.html", key: "nav.settings", icon: "settings" },
];

/** 仅平台管理员可见的导航项（权限判定用服务端 capabilities.admin，不在前端自造规则） */
const ADMIN_NAV = { path: "admin.html", key: "nav.admin", icon: "shield" };

export const qs = (name, def = "") => new URLSearchParams(location.search).get(name) || def;

function navHtml(active, taskId) {
  const items = [...NAV];
  if (Store.session?.capabilities?.admin) {
    items.splice(items.findIndex((i) => i.group === "nav.group.config") + 0, ADMIN_NAV);
  }
  return items.map((item) => {
    if (item.group) return `<div class="hint" style="padding:10px 12px 4px;">${t(item.group)}</div>`;
    const on = item.path === active;
    const href = item.path + (item.needsTask && taskId ? `?id=${encodeURIComponent(taskId)}` : "");
    return `<a href="${href}" class="${on ? "on" : ""}">
      <span class="ico">${icon(item.icon, { size: 16 })}</span>${t(item.key)}</a>`;
  }).join("");
}

function accountHtml() {
  const s = Store.session;
  if (Store.mode !== "api") {
    return `<span class="dot-pill"><span class="dot dashed"></span>${esc(t("shell.noBackend"))}</span>`;
  }
  if (!s) return "";
  const who = esc(s.user.display_name || s.user.username);
  const tenant = esc(s.tenant?.name || "");
  const model = s.capabilities?.model_source;
  const modelTone = model && model !== "none" ? "ok" : "warn";
  return `
    <span class="dot-pill" title="${esc(t("shell.accountTitle"))}">
      <span class="dot ok"></span>${who} · ${tenant}
    </span>
    <span class="dot-pill"><span class="dot ${modelTone}"></span>${esc(t("shell.modelSource"))}：${esc(t(`model.source.${model || "none"}`))}</span>
    <button class="btn ghost" id="btnLogout">${esc(t("shell.logout"))}</button>`;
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
    <span id="shellAccount" class="row" style="gap:8px;"></span>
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
 * @param {boolean} opts.public 公开页（不需要登录态）：只有登录/注册页会用到
 */
export async function mount({ view, active, title = "", subtitle = "", taskId = qs("id"), public: isPublic = false }) {
  document.getElementById("app").innerHTML = shellHtml(active, taskId, title, subtitle);
  const main = document.getElementById("view");
  const chips = document.getElementById("shellChips");
  const account = document.getElementById("shellAccount");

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

  // 平台后端在跑但没登录 → 转登录页并记住来路（只在 api 模式这么做；
  // dev/demo 是设计预览，不该被登录页挡住）
  if (Store.mode === "api" && !Store.session && !isPublic) {
    location.href = `login.html?next=${encodeURIComponent(active)}`;
    return;
  }

  renderChips(chips);
  account.innerHTML = accountHtml();
  const out = document.getElementById("btnLogout");
  if (out) {
    out.onclick = async () => {
      out.disabled = true;
      await logout();
      location.href = "login.html";
    };
  }

  const ctx = {
    main,
    taskId,
    mode: Store.mode,
    session: Store.session,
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
    main.innerHTML = notice(`${esc(t("state.renderFailed"))}：${esc(err && err.message ? err.message : String(err))}
      <div class="hint" style="margin-top:6px;">${esc(t("state.errorHint"))}</div>`, "bad");
    console.error(err);
  }
  // i18n 自检：DOM 里有取不到译文的 key 就在界面上说出来（不静默）
  const bad = auditDom(main);
  if (bad.length) {
    main.insertAdjacentHTML("beforeend",
      notice(`${esc(t("state.i18nSelfCheck"))}：${bad.length} ${esc(t("state.i18nBadKeys"))}（<span class="mono">${esc(bad.slice(0, 6).join(", "))}</span>）`, "warn"));
  }
}

function renderChips(el) {
  const chips = [];
  if (Store.mode === "api") {
    // api 模式：数据来自平台后端，写清"这是真实数据"，不要沿用"示例数据"字样误导
    chips.push(`<span class="dot-pill"><span class="dot ok"></span>${esc(t("common.platformData"))}</span>`);
    // 顶栏只放**短标签**，完整说明放进 title（服务端给的原因可能很长，会把顶栏挤爆）
    const warn = (Store.notes || []).find((n) => n.includes("默认管理员口令"));
    if (warn) {
      chips.push(`<span class="dot-pill" title="${esc(warn)}">
        <span class="dot warn"></span>${esc(t("shell.warnDefaultPassword"))}</span>`);
    }
    const recovered = (Store.notes || []).find((n) => n.includes("标记为失败"));
    if (recovered) {
      chips.push(`<span class="dot-pill" title="${esc(recovered)}">
        <span class="dot warn"></span>${esc(t("shell.warnRecovered"))}</span>`);
    }
  } else if (Store.mode === "dev") {
    chips.push(`<span class="dot-pill"><span class="dot ok"></span>${esc(t("common.measured"))} · runs/</span>`);
  } else {
    chips.push(`<span class="dot-pill"><span class="dot dashed"></span>${esc(t("common.demoData"))}</span>`);
  }
  // 自检徽章：缺翻与**重复定义**都报（重复会让"改一处不生效"）
  const a = audit();
  const dups = a.duplicates ? a.duplicates.length : 0;
  chips.push(`<span class="dot-pill"><span class="dot ${a.ok && !dups ? "ok" : "bad"}"></span>
    ${esc(t("state.i18nBadge"))} ${a.missing.length} · ${dups}</span>`);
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
