/* ============================================================================
   外壳：顶栏 + 左栏（导航 / 会话）+ 导航抽屉 + 视图挂载
   005 原型（prototypes/welcome · chat · history · analysis · report · packs · settings）落地：
   - 默认 app 布局：62px 毛玻璃顶栏 + 216px 左导航 + 主区（历史/事件/辅助页）
   - chat 布局：56px 顶栏 + 252px 会话栏 + 对话流（欢迎/对话）
   - bare 布局：无左栏，页面自带栏（报告目录 / 场景包列表 / 设置分组）
   - 无左栏页面通过顶栏菜单按钮打开导航抽屉，任何页面都能到任何页面

   登录态（Store.session）在 api 模式下是**服务端真值**（/api/auth/session）：
   未登录 → 转登录页；已登录 → 显示账号、租户、模型来源与退出入口。
   dev/demo 模式没有后端，不显示账号、也不假装登录，只在徽章里说清数据来源。
   ========================================================================== */
import { t, LANG, setLang, toggleLang, audit, auditDom, registerDict } from "./i18n.js";
import { Store, boot, logout, listConversations, deleteConversation, updatePrefs } from "./api.js?v=20261020j";
import { icon, esc, notice } from "./ui.js";

const LOGO = "./assets/logo.png";
const MASCOT = "./assets/mascot.png";

registerDict({
  zh: {
    "shell.newChat": "新建对话",
    "shell.back": "返回",
    "nav.chatHome": "对话主控台",
    "nav.history": "历史记录",
    "shell.nav.assistant": "助理",
    "shell.nav.experts": "专家 · 场景包 · 技能",
    "shell.nav.patrol": "定时巡检",
    "shell.nav.library": "资料库",
    "shell.nav.more": "更多",
    "shell.nav.planned": "规划中",
    "shell.rail.today": "今天",
    "shell.rail.yesterday": "昨天",
    "shell.rail.earlier": "更早",
    "shell.rail.empty": "还没有会话。发第一条指令后，会话会出现在这里。",
    "shell.rail.more": "更多",
    "shell.rail.delete": "删除会话",
    "shell.rail.deleteConfirm": "删除这个会话？消息不可恢复；分析任务仍保留在历史记录。",
    "shell.rail.deleteYes": "删除",
    "shell.rail.deleteNo": "取消",
    "shell.rail.deleteFailed": "删除会话失败",
    "shell.status.running": "进行中",
    "shell.status.queued": "排队中",
    "shell.status.done": "已完成",
    "shell.status.failed": "失败",
    "shell.status.canceled": "已取消",
    "shell.menu.history": "历史记录",
    "shell.menu.events": "事件",
    "shell.menu.packs": "场景包工作台",
    "shell.menu.models": "模型与接入",
    "shell.menu.admin": "系统管理",
    "shell.menu.settings": "设置",
    "shell.menu.logout": "退出登录",
    "shell.mode.api": "平台数据",
    "shell.mode.dev": "只读预览",
    "shell.mode.demo": "示例数据",
    "shell.model": "模型",
    "shell.tenant": "租户",
    "shell.guest": "未登录",
    "shell.mascotAlt": "九问百目吉祥物",
  },
  en: {
    "shell.newChat": "New chat",
    "shell.back": "Back",
    "nav.chatHome": "Chat console",
    "nav.history": "History",
    "shell.nav.assistant": "Assistant",
    "shell.nav.experts": "Experts · Packs · Skills",
    "shell.nav.patrol": "Scheduled patrol",
    "shell.nav.library": "Library",
    "shell.nav.more": "More",
    "shell.nav.planned": "planned",
    "shell.rail.today": "Today",
    "shell.rail.yesterday": "Yesterday",
    "shell.rail.earlier": "Earlier",
    "shell.rail.empty": "No conversations yet. Your first message appears here.",
    "shell.rail.more": "More",
    "shell.rail.delete": "Delete conversation",
    "shell.rail.deleteConfirm": "Delete this conversation? Messages cannot be recovered; analysis tasks stay in History.",
    "shell.rail.deleteYes": "Delete",
    "shell.rail.deleteNo": "Cancel",
    "shell.rail.deleteFailed": "Failed to delete conversation",
    "shell.status.running": "Running",
    "shell.status.queued": "Queued",
    "shell.status.done": "Done",
    "shell.status.failed": "Failed",
    "shell.status.canceled": "Canceled",
    "shell.menu.history": "History",
    "shell.menu.events": "Events",
    "shell.menu.packs": "Scenario packs",
    "shell.menu.models": "Models & access",
    "shell.menu.admin": "Admin",
    "shell.menu.settings": "Settings",
    "shell.menu.logout": "Sign out",
    "shell.mode.api": "Platform data",
    "shell.mode.dev": "Read-only preview",
    "shell.mode.demo": "Sample data",
    "shell.model": "Model",
    "shell.tenant": "Tenant",
    "shell.guest": "Not signed in",
    "shell.mascotAlt": "Panoptes mascot",
  },
});

/** 欢迎页左栏（原型 welcome：助理 / 专家·场景包·技能 / 定时巡检 / 资料库 / 更多） */
export const NAV = [
  { path: "index.html", key: "shell.nav.assistant", icon: "sparkle" },
  { path: "packs.html", key: "shell.nav.experts", icon: "pack" },
  { path: "#", key: "shell.nav.patrol", icon: "timer", planned: true },
  { path: "history.html", key: "shell.nav.library", icon: "book" },
  { path: "models.html", key: "shell.nav.more", icon: "more" },
];

/** 应用左栏（原型 history：概览/检索 · 历史 · 事件 · 报告 · 场景包 · 设置） */
const APP_NAV = [
  { path: "index.html", key: "nav.chatHome", icon: "chat" },
  { path: "history.html", key: "nav.history", icon: "history" },
  { path: "events.html", key: "nav.events", icon: "alert" },
  { path: "report.html", key: "nav.reports", icon: "report", needsTask: true },
  { path: "packs.html", key: "nav.packs", icon: "pack" },
  { group: true, key: "nav.group.config" },
  { path: "models.html", key: "nav.models", icon: "cpu" },
  { path: "observability.html", key: "nav.observability", icon: "gauge" },
  { path: "settings.html", key: "nav.settings", icon: "settings" },
];

/** 抽屉导航（无左栏页面的完整入口） */
const DRAWER = [
  { path: "index.html", key: "shell.nav.assistant", icon: "sparkle" },
  { path: "history.html", key: "nav.tasks", icon: "history" },
  { path: "events.html", key: "nav.events", icon: "alert" },
  { path: "report.html", key: "nav.reports", icon: "report", needsTask: true },
  { path: "packs.html", key: "nav.packs", icon: "pack" },
  { path: "models.html", key: "nav.models", icon: "cpu" },
  { path: "observability.html", key: "nav.observability", icon: "gauge" },
  { path: "settings.html", key: "nav.settings", icon: "settings" },
];

export const qs = (name, def = "") => new URLSearchParams(location.search).get(name) || def;

const isAdmin = () => !!Store.session?.capabilities?.admin;

function displayName() {
  const s = Store.session;
  return s ? (s.user.display_name || s.user.username || "?") : t("shell.guest");
}
const initial = () => (displayName() || "?").trim().charAt(0).toUpperCase();

function navHref(item, taskId) {
  if (item.planned) return "javascript:void(0)";
  return item.path + (item.needsTask && taskId ? `?id=${encodeURIComponent(taskId)}` : "");
}

function navHtml(active, taskId, { compact = false, items = NAV } = {}) {
  return items.map((item) => {
    if (item.group) return `<div class="group">${esc(t(item.key))}</div>`;
    if (item.planned) {
      return `<a href="javascript:void(0)" title="${esc(t("shell.nav.planned"))}" aria-disabled="true"
        style="opacity:.62;cursor:default;">${icon(item.icon, { size: 17 })}<span>${esc(t(item.key))}</span>
        <span class="tag">${esc(t("shell.nav.planned"))}</span></a>`;
    }
    const on = item.path === active && !compact;
    return `<a href="${navHref(item, taskId)}" class="${on ? "on" : ""}">
      ${icon(item.icon, { size: 17 })}<span>${esc(t(item.key))}</span></a>`;
  }).join("");
}

function drawerHtml(active, taskId) {
  const items = [...DRAWER];
  if (isAdmin()) items.push({ path: "admin.html", key: "nav.admin", icon: "shield" });
  return items.map((item) => {
    const on = item.path === active;
    return `<a href="${navHref(item, taskId)}" class="${on ? "on" : ""}">
      ${icon(item.icon, { size: 17 })}<span>${esc(t(item.key))}</span></a>`;
  }).join("");
}

function accountMenuHtml() {
  const s = Store.session;
  const admin = isAdmin() ? `<a href="admin.html">${icon("shield", { size: 15 })}${esc(t("shell.menu.admin"))}</a>` : "";
  const model = s?.capabilities?.model_source || "none";
  return `
    <div class="menu-head">
      <div class="who">${esc(displayName())}</div>
      <div class="sub">${esc(s?.tenant?.name || "")}${s?.tenant?.name ? " · " : ""}${esc(t("shell.model"))}：${esc(t(`model.source.${model}`))}</div>
    </div>
    <a href="history.html">${icon("history", { size: 15 })}${esc(t("shell.menu.history"))}</a>
    <a href="events.html">${icon("alert", { size: 15 })}${esc(t("shell.menu.events"))}</a>
    <a href="packs.html">${icon("pack", { size: 15 })}${esc(t("shell.menu.packs"))}</a>
    <a href="models.html">${icon("cpu", { size: 15 })}${esc(t("shell.menu.models"))}</a>
    <a href="settings.html">${icon("settings", { size: 15 })}${esc(t("shell.menu.settings"))}</a>
    ${admin}
    <div class="menu-sep"></div>
    <button class="menu-item" id="btnLogout">${icon("x", { size: 15 })}${esc(t("shell.menu.logout"))}</button>`;
}

function topbarHtml({ active, taskId, title, subtitle, chat = false }) {
  return `
  <header class="topbar ${chat ? "chat-topbar" : ""}">
    ${chat ? "" : `<button class="btn back-btn" id="btnBack" title="${esc(t("shell.back"))}" aria-label="${esc(t("shell.back"))}">${icon("arrowL", { size: 15 })}<span>${esc(t("shell.back"))}</span></button>`}
    <button class="icon-btn" id="btnMenu" title="${esc(t("shell.menu.more"))}" aria-label="menu">${icon("menu", { size: 17 })}</button>
    <a class="brand-lockup" href="index.html"><img src="${LOGO}" alt="${esc(t("brand.name"))}"></a>
    <div class="divider"></div>
    <div>
      <div class="title" id="shellTitle">${title || esc(t("brand.name"))}</div>
      <div class="subtitle" id="shellSub">${subtitle || esc(t("brand.slogan"))}</div>
    </div>
    <div class="spacer"></div>
    <div class="topbar-actions">
      ${chat ? `<button class="btn ghost" id="btnNewChat">${icon("plus", { size: 14 })}${esc(t("shell.newChat"))}</button>` : ""}
      <span id="shellChips" class="row" style="gap:7px;"></span>
      <button class="lang-btn" id="btnLang">中文 / EN</button>
      <div class="avatar-wrap">
        <div class="avatar" id="avatarBtn" role="button" tabindex="0" aria-label="account">${esc(initial())}</div>
        <div class="menu-pop" id="avatarMenu">${accountMenuHtml()}</div>
      </div>
    </div>
  </header>`;
}

function appShellHtml(opts) {
  return `${topbarHtml(opts)}
  <div class="app-shell">
    ${opts.sideNav ? `<nav class="side-nav" id="sideNav">${navHtml(opts.active, opts.taskId, { items: APP_NAV })}</nav>` : ""}
    <main class="main" id="view"></main>
  </div>
  <div class="nav-backdrop" id="navBackdrop"></div>
  <aside class="nav-drawer" id="navDrawer">
    <div class="rail-brand"><img src="${LOGO}" alt=""><span class="ver">v1.0</span><span class="spacer"></span>
      <button class="icon-btn" id="btnDrawerClose" style="width:30px;height:30px;">${icon("x", { size: 15 })}</button></div>
    ${drawerHtml(opts.active, opts.taskId)}
  </aside>`;
}

function convRailHtml(mode) {
  return `
  <aside class="conv-rail" id="convRail">
    <div class="rail-brand">
      <img src="${LOGO}" alt="">
      <span class="ver">v1.0</span>
      <span class="spacer"></span>
      <button class="lang-btn" id="railLang" style="height:30px;padding:0 11px;font-size:12.5px;">中文 / EN</button>
    </div>
    <button class="rail-new" id="railNew">${icon("plus", { size: 16 })}${esc(t("shell.newChat"))}</button>
    ${mode === "full" ? `<div class="rail-nav" id="railNav">${navHtml("index.html", "", { compact: true })}
      <a href="history.html">${icon("history", { size: 17 })}<span>${esc(t("shell.menu.history"))}</span></a>
      <a href="events.html">${icon("alert", { size: 17 })}<span>${esc(t("shell.menu.events"))}</span></a>
      <a href="settings.html">${icon("settings", { size: 17 })}<span>${esc(t("shell.menu.settings"))}</span></a>
      ${isAdmin() ? `<a href="admin.html">${icon("shield", { size: 17 })}<span>${esc(t("shell.menu.admin"))}</span></a>` : ""}
    </div>
    <div class="rail-sep"></div>` : ""}
    <div id="railConvs" class="stack" style="gap:2px;"></div>
    <div class="rail-user">
      <div class="avatar" style="width:34px;height:34px;border-radius:11px;font-size:12px;">${esc(initial())}</div>
      <div style="flex:1;min-width:0;">
        <div class="who">${esc(displayName())}</div>
        <div class="sub">${esc(Store.session?.tenant?.name || t("shell.mode." + (Store.mode === "api" ? "api" : Store.mode === "dev" ? "dev" : "demo")))}</div>
      </div>
      <button class="icon-btn" id="railMenu" style="width:30px;height:30px;">${icon("more", { size: 15 })}</button>
    </div>
  </aside>`;
}

function chatShellHtml(opts) {
  return `${topbarHtml({ ...opts, chat: true })}
  <div class="chat-shell">
    ${convRailHtml(opts.rail)}
    <main class="chat-main" id="view"></main>
  </div>
  <div class="nav-backdrop" id="navBackdrop"></div>
  <aside class="nav-drawer" id="navDrawer">
    <div class="rail-brand"><img src="${LOGO}" alt=""><span class="ver">v1.0</span><span class="spacer"></span>
      <button class="icon-btn" id="btnDrawerClose" style="width:30px;height:30px;">${icon("x", { size: 15 })}</button></div>
    ${drawerHtml(opts.active, opts.taskId)}
  </aside>`;
}

/** 会话删除的二次确认：只记录哪一条处于确认态，不弹 window.confirm */
let railConfirmId = "";

/** 会话栏分组渲染（今天 / 昨天 / 更早） */
function renderRail(convs, activeConvId = "") {
  const host = document.getElementById("railConvs");
  if (!host) return;
  if (!convs.length) {
    host.innerHTML = `<div class="rail-empty">${esc(t("shell.rail.empty"))}</div>`;
    return;
  }
  const dayKey = (iso) => {
    const d = new Date(iso || Date.now());
    return `${d.getFullYear()}-${d.getMonth()}-${d.getDate()}`;
  };
  const today = new Date();
  const yest = new Date(Date.now() - 86400000);
  const groups = [
    [t("shell.rail.today"), (c) => dayKey(c.updated_at) === dayKey(today)],
    [t("shell.rail.yesterday"), (c) => dayKey(c.updated_at) === dayKey(yest)],
    [t("shell.rail.earlier"), (c) => dayKey(c.updated_at) !== dayKey(today) && dayKey(c.updated_at) !== dayKey(yest)],
  ];
  const statusKey = {
    queued: "shell.status.queued", running: "shell.status.running",
    succeeded: "shell.status.done", failed: "shell.status.failed", canceled: "shell.status.canceled",
  };
  host.innerHTML = groups.map(([label, pick]) => {
    const rows = convs.filter(pick);
    if (!rows.length) return "";
    const items = rows.map((c) => {
      const on = c.id === activeConvId;
      const tm = new Date(c.updated_at || Date.now());
      const hhmm = `${String(tm.getHours()).padStart(2, "0")}:${String(tm.getMinutes()).padStart(2, "0")}`;
      const st = statusKey[c.task_status] ? t(statusKey[c.task_status]) : "";
      const meta = st ? `${st} · ${hhmm}` : hhmm;
      const confirming = railConfirmId === c.id;
      return `<div class="rail-item-wrap">
        ${confirming ? `<div class="rail-confirm">
          <div class="rail-confirm-t"><b>${esc(c.title || c.preview || "—")}</b> ${esc(t("shell.rail.deleteConfirm"))}</div>
          <div class="rail-confirm-btns">
            <button class="link danger" data-rail-del-ok="${esc(c.id)}">${esc(t("shell.rail.deleteYes"))}</button>
            <button class="link muted" data-rail-del-no="${esc(c.id)}">${esc(t("shell.rail.deleteNo"))}</button>
          </div>
        </div>` : `<a class="rail-item ${on ? "on" : ""}" href="chat.html?id=${encodeURIComponent(c.id)}">
          <span>${esc(c.title || c.preview || "—")}</span>
          <span class="m"><span class="dotline">${esc(meta)}</span></span>
        </a>
        <button class="rail-del" data-rail-del="${esc(c.id)}" title="${esc(t("shell.rail.delete"))}" aria-label="${esc(t("shell.rail.delete"))}">${icon("trash", { size: 14 })}</button>`}
      </div>`;
    }).join("");
    return `<div class="rail-group">${esc(label)}</div>${items}`;
  }).join("");

  host.onclick = async (e) => {
    const del = e.target.closest("[data-rail-del]");
    if (del) {
      e.preventDefault();
      railConfirmId = del.dataset.railDel;
      renderRail(convs, activeConvId);
      return;
    }
    const no = e.target.closest("[data-rail-del-no]");
    if (no) {
      railConfirmId = "";
      renderRail(convs, activeConvId);
      return;
    }
    const ok = e.target.closest("[data-rail-del-ok]");
    if (!ok) return;
    e.preventDefault();
    ok.disabled = true;
    try {
      await deleteConversation(ok.dataset.railDelOk);
      railConfirmId = "";
      if (activeConvId === ok.dataset.railDelOk) {
        location.href = "index.html";
        return;
      }
      renderRail(convs.filter((c) => c.id !== ok.dataset.railDelOk), activeConvId);
      try { renderRail(await listConversations(), activeConvId); } catch { /* 本地已摘掉 */ }
    } catch (err) {
      railConfirmId = "";
      renderRail(convs, activeConvId);
      const msg = err && err.message ? err.message : String(err);
      host.insertAdjacentHTML("afterbegin", notice(`${esc(t("shell.rail.deleteFailed"))}：${esc(msg)}`, "bad"));
    }
  };
}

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
export function clear(el) { el.innerHTML = ""; return el; }
export function requireMode(ctx) {
  if (Store.mode === "none") { ctx.notice(t("common.banner.noData"), "warn"); return false; }
  return true;
}

function renderChips(el) {
  if (!el) return;
  const chips = [];
  if (Store.mode === "api") {
    chips.push(`<span class="dot-pill" title="${esc(t("common.banner.platform"))}">
      <span class="dot ok"></span>${esc(t("shell.mode.api"))}</span>`);
    const warn = (Store.notes || []).find((n) => n.includes("默认管理员口令"));
    if (warn) chips.push(`<span class="dot-pill" title="${esc(warn)}"><span class="dot warn"></span>${esc(t("shell.warnDefaultPassword"))}</span>`);
  } else if (Store.mode === "dev") {
    chips.push(`<span class="dot-pill" title="${esc(t("common.banner.authMissing"))}"><span class="dot warn"></span>${esc(t("shell.mode.dev"))}</span>`);
  } else {
    chips.push(`<span class="dot-pill" title="${esc(t("common.banner.demo"))}"><span class="dot warn"></span>${esc(t("shell.mode.demo"))}</span>`);
  }
  const a = audit();
  const dups = a.duplicates ? a.duplicates.length : 0;
  chips.push(`<span class="dot-pill" title="${esc(t("state.i18nBadge"))}">
    <span class="dot ${a.ok && !dups ? "ok" : "bad"}"></span>i18n ${a.missing.length}·${dups}</span>`);
  el.innerHTML = chips.join("");
}

/** 子页面的返回：优先回到来路；直接打开时按页面类型回到合理上级。 */
function goBack(active, taskId) {
  const fallback = active === "report.html"
    ? (taskId ? `analysis.html?id=${encodeURIComponent(taskId)}` : "history.html")
    : active === "analysis.html" || active === "task.html" ? "history.html" : "index.html";

  let ref = null;
  try { ref = document.referrer ? new URL(document.referrer) : null; } catch { ref = null; }
  const sameOrigin = !!ref && ref.origin === location.origin;
  const cameFromAuth = !!ref && /\/(login|signup)\.html$/.test(ref.pathname);
  if (sameOrigin && !cameFromAuth && history.length > 1) {
    history.back();
    return;
  }
  location.href = fallback;
}

function wireCommon({ view, active, title, subtitle, taskId, rail = "full", activeConvId = "", layout }) {
  const remount = () => mount({ view, active, title, subtitle, taskId, rail, convId: activeConvId, layout });
  const switchLang = () => {
    toggleLang();
    // 语言偏好写回账户（api 模式）：否则服务端生成文案仍按旧语言
    if (Store.mode === "api" && Store.session) updatePrefs({ lang: LANG }).catch(() => {});
    remount();
  };
  const langBtn = document.getElementById("btnLang");
  if (langBtn) langBtn.onclick = switchLang;
  const railLang = document.getElementById("railLang");
  if (railLang) railLang.onclick = switchLang;

  const backdrop = document.getElementById("navBackdrop");
  const drawer = document.getElementById("navDrawer");
  const openDrawer = (on) => {
    drawer?.classList.toggle("on", on);
    backdrop?.classList.toggle("on", on);
  };
  const menuBtn = document.getElementById("btnMenu");
  document.getElementById("btnBack")?.addEventListener("click", () => goBack(active, taskId));
  if (layout === "chat") {
    // 聊天页的汉堡按钮按原型折叠会话栏；完整导航在头像菜单与会话栏底部
    menuBtn?.addEventListener("click", () => document.getElementById("convRail")?.classList.toggle("collapsed"));
  } else {
    menuBtn?.addEventListener("click", () => openDrawer(true));
  }
  document.getElementById("btnDrawerClose")?.addEventListener("click", () => openDrawer(false));
  backdrop?.addEventListener("click", () => openDrawer(false));

  const avatarBtn = document.getElementById("avatarBtn");
  const avatarMenu = document.getElementById("avatarMenu");
  const toggleMenu = (on) => avatarMenu?.classList.toggle("on", on);
  avatarBtn?.addEventListener("click", (e) => { e.stopPropagation(); toggleMenu(!avatarMenu.classList.contains("on")); });
  document.addEventListener("click", (e) => {
    if (avatarMenu && !avatarMenu.contains(e.target) && e.target !== avatarBtn) toggleMenu(false);
  });
  const out = document.getElementById("btnLogout");
  if (out) out.onclick = async () => {
    out.disabled = true;
    await logout();
    location.href = "login.html";
  };

  const newChat = () => { location.href = "index.html"; };
  document.getElementById("btnNewChat")?.addEventListener("click", newChat);
  document.getElementById("railNew")?.addEventListener("click", newChat);
  document.getElementById("railMenu")?.addEventListener("click", () => openDrawer(true));

}

/**
 * 挂载一个视图。
 * @param {object} opts
 * @param {(ctx:object)=>Promise<void>|void} opts.view  视图函数（往 ctx.main 里渲染）
 * @param {string} opts.active   当前页面文件名（用于导航高亮）
 * @param {"app"|"chat"|"bare"} [opts.layout]  布局
 * @param {"full"|"compact"} [opts.rail] 会话栏形态（chat 布局）
 * @param {boolean} [opts.public] 公开页（不需要登录态）
 */
export async function mount({
  view, active, title = "", subtitle = "", taskId = qs("id"), public: isPublic = false,
  layout = "app", rail = "full", convId = qs("id"),
}) {
  document.body.classList.toggle("chat-page", layout === "chat");
  document.body.classList.toggle("auth-page", false);
  applyMotionPref();
  setLang(LANG);

  // **先取登录态再渲染外壳**：会话栏/头像直接读 Store.session，
  // 若先渲染再 boot，会短暂显示成"未登录"（实测踩到，截图里 N / Not signed in）。
  await boot();

  if (Store.mode === "api" && !Store.session && !isPublic) {
    location.href = `login.html?next=${encodeURIComponent(active)}`;
    return;
  }

  const sideNav = layout === "app";
  const html = layout === "chat"
    ? chatShellHtml({ active, taskId, title, subtitle, rail })
    : appShellHtml({ active, taskId, title, subtitle, sideNav });
  document.getElementById("app").innerHTML = html;

  const main = document.getElementById("view");
  renderChips(document.getElementById("shellChips"));
  wireCommon({ view, active, title, subtitle, taskId, rail, activeConvId: convId, layout });

  const ctx = {
    main,
    taskId,
    convId,
    mode: Store.mode,
    session: Store.session,
    layout,
    setTitle: (tt, sub) => {
      const tEl = document.getElementById("shellTitle");
      const sEl = document.getElementById("shellSub");
      if (tEl) tEl.textContent = tt || "";
      if (sEl) sEl.textContent = sub || "";
      document.title = `${tt || t("brand.name")} · ${t("brand.en")}`;
    },
    notice: (h, tone) => { main.insertAdjacentHTML("afterbegin", notice(h, tone)); },
    refreshRail: async (activeId = "") => {
      if (layout !== "chat") return;
      try { renderRail(await listConversations(), activeId || convId); } catch { /* 栏位失败不影响主视图 */ }
    },
    mascot: MASCOT,
  };

  // 先渲染会话栏（不等视图），失败也不阻塞
  ctx.refreshRail(convId);

  try {
    await view(ctx);
  } catch (err) {
    main.innerHTML = notice(`${esc(t("state.renderFailed"))}：${esc(err && err.message ? err.message : String(err))}
      <div class="hint" style="margin-top:6px;">${esc(t("state.errorHint"))}</div>`, "bad");
    console.error(err);
  }
  // 全局指令窗格（design.md §13.1）：聊天主控台之外的业务视图挂右侧抽屉
  if (layout !== "chat") {
    try {
      const { mountDrawer } = await import("./drawer.js");
      mountDrawer(ctx, { context: {
        page: active,
        task_id: taskId || "",
        event_id: qs("event"),
      } });
    } catch (err) {
      console.warn("command drawer failed:", err);
    }
  }

  const bad = auditDom(main);
  if (bad.length) {
    main.insertAdjacentHTML("beforeend",
      notice(`${esc(t("state.i18nSelfCheck"))}：${bad.length} ${esc(t("state.i18nBadKeys"))}（<span class="mono">${esc(bad.slice(0, 6).join(", "))}</span>）`, "warn"));
  }
}
