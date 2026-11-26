/* ============================================================================
   外壳：顶栏 + 左栏（导航 / 会话）+ 导航抽屉 + 视图挂载
   005 原型（prototypes/welcome · chat · history · analysis · report · packs · settings）落地：
   - 默认 app 布局：62px 毛玻璃顶栏 + 216px 全局左导航 + 主区（任务/报告/事件/配置）
   - chat 布局：56px 顶栏 + 252px 会话栏（同一套全局导航 + 最近会话）+ 对话流
   - bare 布局：沉浸页（证据工作台 / 报告阅读），顶部上下文条负责回任务/报告库
   - 所有入口读同一份 APP_NAV；页面通过 navActive 声明自己属于哪个一级入口

   登录态（Store.session）在 api 模式下是**服务端真值**（/api/auth/session）：
   未登录 → 转登录页；已登录 → 显示账号、租户、模型来源与退出入口。
   dev/demo 模式没有后端，不显示账号、也不假装登录，只在徽章里说清数据来源。
   ========================================================================== */
import { t, LANG, setLang, toggleLang, audit, auditDom, registerDict } from "./i18n.js?v=20261028a";
import { translationOn, setTranslationOn, translateInto } from "./translate.js?v=20261121c";
import {
  Store,
  boot,
  logout,
  listConversations,
  deleteConversation,
  updatePrefs,
} from "./api.js?v=20261118d";
import { icon, esc, notice } from "./ui.js";

const LOGO = "./assets/logo.png?v=20261124f";
const MARK = "./assets/mark-light.png?v=20261124f";
const PET = {
  idle: "./assets/pet/idle.webp?v=20261124h",
  blink: "./assets/pet/blink.webp?v=20261124h",
  wave: "./assets/pet/wave.webp?v=20261124h",
  tilt: "./assets/pet/tilt.webp?v=20261124h",
  watch: "./assets/pet/watch.webp?v=20261124h",
  work: "./assets/pet/work.webp?v=20261124h",
  slack: "./assets/pet/slack.webp?v=20261124h",
  cheer: "./assets/pet/cheer.webp?v=20261124h",
  dance: "./assets/pet/dance.webp?v=20261124h",
  sing: "./assets/pet/sing.webp?v=20261124h",
  joke: "./assets/pet/joke.webp?v=20261124h",
};

// 每个状态的 2 帧小循环：[帧名, 停留 ms]。复用现有姿态，不补中间帧；
// 眨眼帧停留很短（150ms），抬手/回正成对出现。
const PET_LOOPS = {
  idle:  [["idle", 1800], ["blink", 150]],
  watch: [["watch", 1500], ["blink", 150]],
  work:  [["work", 1300], ["watch", 700]],
  slack: [["slack", 1600], ["idle", 800]],
  tilt:  [["tilt", 1200], ["idle", 800]],
  cheer: [["cheer", 900], ["wave", 700]],
  wave:  [["wave", 800], ["idle", 700]],
};

registerDict({
  zh: {
    "shell.newChat": "新建对话",
    "shell.translateOn": "实时翻译",
    "shell.translateHint": "打开时：缺少当前界面语言的内容自动机器翻译（原文可一键切回）。关闭后只显示原文。",
    "shell.back": "返回",
    "nav.duty": "值班台",
    "nav.chatHome": "主控台",
    "nav.history": "分析任务",
    "nav.superpod": "并行分析",
    "nav.filmStudio": "电影叙事",
    "nav.investigations": "勘查案卷",
    "nav.region": "区域登记",
    "nav.dossier": "区域案卷",
    "nav.group.workspace": "专项工具",
    "nav.group.demo": "演示",
    "nav.demoParis": "巴黎 · 多路视频演示",
    "shell.nav.moreTools": "更多工具与配置",
    "shell.rail.recent": "最近会话",
    "shell.nav.planned": "规划中",
    "shell.nav.assistant": "助理",
    "shell.nav.experts": "专家 · 场景包 · 技能",
    "shell.nav.patrol": "定时巡检",
    "shell.nav.library": "资料库",
    "shell.nav.more": "更多",
    "shell.menu.more": "导航菜单",
    "shell.rail.today": "今天",
    "shell.rail.yesterday": "昨天",
    "shell.rail.earlier": "更早",
    "shell.rail.empty": "还没有会话。发第一条指令后，会话会出现在这里。",
    "shell.rail.more": "更多",
    "shell.rail.delete": "删除会话",
    "shell.rail.deleteConfirm": "删除这个会话？消息不可恢复；分析任务仍保留在「分析任务」页。",
    "shell.rail.deleteYes": "删除",
    "shell.rail.deleteNo": "取消",
    "shell.rail.deleteFailed": "删除会话失败",
    "shell.status.running": "进行中",
    "shell.status.queued": "排队中",
    "shell.status.done": "已完成",
    "shell.status.failed": "失败",
    "shell.status.canceled": "已取消",
    "shell.menu.history": "分析任务",
    "shell.menu.events": "事件",
    "shell.menu.reports": "报告库",
    "shell.menu.packs": "场景包",
    "shell.menu.models": "模型与接入",
    "shell.menu.observability": "可观测性",
    "shell.menu.admin": "系统管理",
    "shell.menu.settings": "设置",
    "shell.menu.logout": "退出登录",
    "shell.menu.changePwd": "默认管理员口令未修改 · 前往设置",
    "shell.nav.toggle": "收起 / 展开导航",
    "shell.mode.api": "平台数据",
    "shell.mode.dev": "只读预览",
    "shell.mode.demo": "示例数据",
    "shell.model": "模型",
    "shell.tenant": "租户",
    "shell.guest": "未登录",
    "shell.mascotAlt": "百目机器人 · Video Arts 助手机器人",
    "pet.name": "百目机器人",
    "pet.title.junior": "见习探员",
    "pet.title.field": "正式探员",
    "pet.title.senior": "资深探员",
    "pet.title.chief": "百目长官",
    "pet.greeting.morning": "早上好，今天也帮你盯着帧",
    "pet.greeting.afternoon": "下午好，有什么要查的？",
    "pet.greeting.evening": "晚上好，开工",
    "pet.greeting.night": "夜深了，我先替你看着",
  },
  en: {
    "shell.newChat": "New chat",
    "shell.translateOn": "Auto-translate",
    "shell.translateHint":
      "When on, content missing your UI language is machine-translated automatically (original always one click away). When off, only the original is shown.",
    "shell.back": "Back",
    "nav.duty": "Duty",
    "nav.chatHome": "Console",
    "nav.history": "Tasks",
    "nav.superpod": "Parallel analysis",
    "nav.filmStudio": "Film narrative",
    "nav.investigations": "Investigations",
    "nav.region": "Region registration",
    "nav.dossier": "Region dossier",
    "nav.group.workspace": "Tools",
    "nav.group.demo": "Demos",
    "nav.demoParis": "Paris · Multi-camera demo",
    "shell.nav.moreTools": "More tools & settings",
    "shell.rail.recent": "Recent chats",
    "shell.nav.assistant": "Assistant",
    "shell.nav.experts": "Experts · Packs · Skills",
    "shell.nav.patrol": "Scheduled patrol",
    "shell.nav.library": "Library",
    "shell.nav.more": "More",
    "shell.menu.more": "Navigation menu",
    "shell.rail.today": "Today",
    "shell.rail.yesterday": "Yesterday",
    "shell.rail.earlier": "Earlier",
    "shell.rail.empty": "No conversations yet. Your first message appears here.",
    "shell.rail.more": "More",
    "shell.rail.delete": "Delete conversation",
    "shell.rail.deleteConfirm":
      "Delete this conversation? Messages cannot be recovered; analysis tasks stay on the Tasks page.",
    "shell.rail.deleteYes": "Delete",
    "shell.rail.deleteNo": "Cancel",
    "shell.rail.deleteFailed": "Failed to delete conversation",
    "shell.status.running": "Running",
    "shell.status.queued": "Queued",
    "shell.status.done": "Done",
    "shell.status.failed": "Failed",
    "shell.status.canceled": "Canceled",
    "shell.menu.history": "Tasks",
    "shell.menu.events": "Events",
    "shell.menu.reports": "Reports",
    "shell.menu.packs": "Scenario packs",
    "shell.menu.models": "Models & access",
    "shell.menu.observability": "Observability",
    "shell.menu.admin": "Admin",
    "shell.menu.settings": "Settings",
    "shell.menu.logout": "Sign out",
    "shell.menu.changePwd": "Default admin password active · Update in Settings",
    "shell.nav.toggle": "Collapse / expand navigation",
    "shell.mode.api": "Platform data",
    "shell.mode.dev": "Read-only preview",
    "shell.mode.demo": "Sample data",
    "shell.model": "Model",
    "shell.tenant": "Tenant",
    "shell.guest": "Not signed in",
    "shell.mascotAlt": "Panoptes · Video Arts assistant robot",
    "pet.name": "Panoptes",
    "pet.title.junior": "Junior Scout",
    "pet.title.field": "Field Scout",
    "pet.title.senior": "Senior Scout",
    "pet.title.chief": "Chief Panoptes",
    "pet.greeting.morning": "Morning — watching the frames for you",
    "pet.greeting.afternoon": "Good afternoon — what should we check?",
    "pet.greeting.evening": "Good evening, let's get to work",
    "pet.greeting.night": "Late night — I'll keep watch",
  },
});

/** 核心一级导航：高频工作流始终可见，避免侧栏拥挤与嵌套滚动。 */
const PRIMARY_NAV = [
  { path: "index.html", key: "nav.chatHome", icon: "chat" },
  { path: "history.html", key: "nav.tasks", icon: "history" },
  { path: "reports.html", key: "nav.reports", icon: "report" },
  { path: "events.html", key: "nav.events", icon: "alert" },
  { path: "search.html", key: "nav.search", icon: "search" },
];

/** 专项工作台与系统配置：在聊天栏收纳于折叠分组，在应用侧栏/抽屉清晰分组展示。 */
const WORKSPACE_NAV = [
  { path: "duty.html", key: "nav.duty", icon: "gauge" },
  { path: "superpod.html", key: "nav.superpod", icon: "layers" },
  { path: "investigations.html", key: "nav.investigations", icon: "folder" },
  // 055 加法：区域登记（T040）与区域案卷（T048）；既有导航项不变。
  { path: "region.html", key: "nav.region", icon: "pin" },
  { path: "dossier.html", key: "nav.dossier", icon: "book" },
  { path: "packs.html", key: "nav.packs", icon: "pack" },
];

const CONFIG_NAV = [
  { path: "models.html", key: "nav.models", icon: "cpu" },
  { path: "observability.html", key: "nav.observability", icon: "spike" },
  { path: "settings.html", key: "nav.settings", icon: "settings" },
];

const DEMO_NAV = [
  { path: "studio.html", key: "nav.filmStudio", icon: "video", demo: true },
  { path: "paris/index.html", key: "nav.demoParis", icon: "sparkle", target: "_blank", demo: true },
];

function configItems() {
  const items = [...CONFIG_NAV];
  if (isAdmin()) items.push({ path: "admin.html", key: "nav.admin", icon: "shield" });
  return items;
}

/** 全量导航列表（抽屉 / 侧栏用）。 */
function navItems() {
  return [
    ...PRIMARY_NAV,
    { group: true, key: "nav.group.workspace" },
    ...WORKSPACE_NAV,
    { group: true, key: "nav.group.config" },
    ...configItems(),
  ];
}

export const qs = (name, def = "") => new URLSearchParams(location.search).get(name) || def;

const isAdmin = () => !!Store.session?.capabilities?.admin;
const hasDefaultPwdWarn = () =>
  Store.mode === "api" && (Store.notes || []).some((n) => String(n).includes("默认管理员口令"));

function displayName() {
  const s = Store.session;
  return s ? s.user.display_name || s.user.username || "?" : t("shell.guest");
}
const initial = () => (displayName() || "?").trim().charAt(0).toUpperCase();

function navLinkHtml(item, active) {
  if (item.group) return `<div class="group">${esc(t(item.key))}</div>`;
  const on = item.path === active;
  const target = item.target ? ` target="${esc(item.target)}" rel="noopener"` : "";
  const demo = item.demo ? `<span class="nav-demo">DEMO</span>` : "";
  return `<a href="${item.path}" data-nav-path="${esc(item.path)}" class="${on ? "on" : ""}"${target}>
    ${icon(item.icon, { size: 16 })}<span>${esc(t(item.key))}</span>${demo}</a>`;
}

function navHtml(active, { items = navItems(), includeDemos = true } = {}) {
  const main = items.map((item) => navLinkHtml(item, active)).join("");
  if (!includeDemos) return main;
  const demoActive = DEMO_NAV.some((d) => d.path === active);
  const demos = DEMO_NAV.map((item) => navLinkHtml(item, active)).join("");
  return `${main}
    <details class="nav-more-group" ${demoActive ? "open" : ""}>
      <summary>${icon("sparkle", { size: 14 })}<span>${esc(t("nav.group.demo"))}</span>${icon("chevR", { size: 13, cls: "nav-more-chev" })}</summary>
      <div class="nav-more-body">${demos}</div>
    </details>`;
}

function railNavHtml(active) {
  const primary = PRIMARY_NAV.map((item) => navLinkHtml(item, active)).join("");
  const secondary = [
    { group: true, key: "nav.group.workspace" },
    ...WORKSPACE_NAV,
    { group: true, key: "nav.group.config" },
    ...configItems(),
    { group: true, key: "nav.group.demo" },
    ...DEMO_NAV,
  ];
  const secondaryActive = secondary.some((item) => !item.group && item.path === active);
  return `${primary}
    <details class="rail-more" id="railMore" ${secondaryActive ? "open" : ""}>
      <summary>${icon("grid", { size: 15 })}<span>${esc(t("shell.nav.moreTools"))}</span>${icon("chevR", { size: 13, cls: "nav-more-chev" })}</summary>
      <div class="rail-more-body">${secondary.map((item) => navLinkHtml(item, active)).join("")}</div>
    </details>`;
}

function drawerHtml(active) {
  return navHtml(active, { items: navItems(), includeDemos: true });
}

function accountMenuHtml() {
  const s = Store.session;
  const admin = isAdmin()
    ? `<a href="admin.html">${icon("shield", { size: 15 })}${esc(t("shell.menu.admin"))}</a>`
    : "";
  const model = s?.capabilities?.model_source || "none";
  const pwdWarn = hasDefaultPwdWarn()
    ? `<a class="menu-warn" href="settings.html">${icon("alert", { size: 14 })}<span>${esc(t("shell.menu.changePwd"))}</span></a>`
    : "";
  return `
    <div class="menu-head">
      <div class="who">${esc(displayName())}</div>
      <div class="sub">${esc(s?.tenant?.name || "")}${s?.tenant?.name ? " · " : ""}${esc(t("shell.model"))}：${esc(t(`model.source.${model}`))}</div>
    </div>
    ${pwdWarn}
    <a href="models.html">${icon("cpu", { size: 15 })}${esc(t("shell.menu.models"))}</a>
    <a href="observability.html">${icon("spike", { size: 15 })}${esc(t("shell.menu.observability"))}</a>
    <a href="settings.html">${icon("settings", { size: 15 })}${esc(t("shell.menu.settings"))}</a>
    ${admin}
    <div class="menu-sep"></div>
    <button class="menu-item" id="btnLogout">${icon("x", { size: 15 })}${esc(t("shell.menu.logout"))}</button>`;
}

function topbarHtml({ active = "", title, subtitle, chat = false, back = true, sideNav = false }) {
  const isWelcome = active === "index.html";
  const warnDot = hasDefaultPwdWarn()
    ? `<span class="avatar-warn-dot" title="${esc(t("shell.warnDefaultPassword"))}"></span>`
    : "";
  const toggleIcon = chat || sideNav ? "panel" : "menu";
  const toggleTitle = chat || sideNav ? t("shell.nav.toggle") : t("shell.menu.more");
  return `
  <header class="topbar ${chat ? "chat-topbar" : ""} ${isWelcome ? "welcome-topbar" : ""}">
    ${!chat && back ? `<button class="btn back-btn" id="btnBack" title="${esc(t("shell.back"))}" aria-label="${esc(t("shell.back"))}">${icon("arrowL", { size: 15 })}<span>${esc(t("shell.back"))}</span></button>` : ""}
    <button class="icon-btn" id="btnMenu" title="${esc(toggleTitle)}" aria-label="menu">${icon(toggleIcon, { size: 17 })}</button>
    <a class="brand-lockup" href="index.html"><img class="brand-mark" src="${MARK}" alt=""><span class="brand-word">${esc(t("brand.name"))}</span></a>
    <div class="divider"></div>
    <div class="topbar-titles">
      <div class="title" id="shellTitle">${title || esc(t("brand.name"))}</div>
      <div class="subtitle" id="shellSub">${subtitle || ""}</div>
    </div>
    <div class="spacer"></div>
    <div class="topbar-actions">
      ${chat ? `<button class="btn ghost topbar-new-chat" id="btnNewChat">${icon("plus", { size: 14 })}${esc(t("shell.newChat"))}</button>` : ""}
      <span id="shellChips" class="row" style="gap:7px;"></span>
      <button class="lang-btn tr-toggle ${translationOn() ? "on" : ""}" id="btnTranslate"
        title="${esc(t("shell.translateHint"))}" aria-pressed="${translationOn() ? "true" : "false"}">${t("shell.translateOn")}</button>
      <button class="lang-btn" id="btnLang" title="${esc(t("common.langSwitch"))}">${LANG === "en" ? "中文" : "EN"}</button>
      <div class="avatar-wrap">
        <div class="avatar" id="avatarBtn" role="button" tabindex="0" aria-label="account">${esc(initial())}${warnDot}</div>
        <div class="menu-pop" id="avatarMenu">${accountMenuHtml()}</div>
      </div>
    </div>
  </header>`;
}

/** 一级页面靠侧栏导航，不再放「返回」；只有工作台/报告/检索等子页面需要回退。 */
const TOP_LEVEL = new Set([
  "duty.html",
  "history.html",
  "reports.html",
  "events.html",
  "packs.html",
  "models.html",
  "observability.html",
  "settings.html",
  "admin.html",
  "search.html",
  "superpod.html",
  "investigations.html",
]);

function appShellHtml(opts) {
  const active = opts.navActive || opts.active;
  return `${topbarHtml({ ...opts, back: !TOP_LEVEL.has(opts.active) })}
  <div class="app-shell">
    ${opts.sideNav ? `<nav class="side-nav" id="sideNav">${navHtml(active, { items: navItems() })}</nav>` : ""}
    <main class="main" id="view"></main>
  </div>
  <div class="nav-backdrop" id="navBackdrop"></div>
  <aside class="nav-drawer" id="navDrawer">
    <div class="rail-brand"><img class="brand-mark" src="${MARK}" alt=""><span class="brand-word">${esc(t("brand.name"))}</span><span class="spacer"></span>
      <button class="icon-btn" id="btnDrawerClose" style="width:30px;height:30px;">${icon("x", { size: 15 })}</button></div>
    ${drawerHtml(active)}
  </aside>`;
}

function convRailHtml(opts) {
  const active = opts.navActive || opts.active;
  return `
  <aside class="conv-rail" id="convRail">
    <!-- 品牌与语言切换只在顶栏保留一份；会话栏聚焦高频导航与历史会话 -->
    <button class="rail-new" id="railNew">${icon("plus", { size: 15 })}${esc(t("shell.newChat"))}</button>
    <div class="rail-nav" id="railNav">
      ${railNavHtml(active)}
    </div>
    <div class="rail-sep"></div>
    <div class="rail-group rail-recent-head">${esc(t("shell.rail.recent"))}</div>
    <div id="railConvs" class="stack" style="gap:2px;"></div>
    <div class="rail-user">
      <div class="avatar" style="width:32px;height:32px;border-radius:10px;font-size:12px;">${esc(initial())}</div>
      <div style="flex:1;min-width:0;">
        <div class="who">${esc(displayName())}</div>
        <div class="sub">${esc(Store.session?.tenant?.name || t("shell.mode." + (Store.mode === "api" ? "api" : Store.mode === "dev" ? "dev" : "demo")))}</div>
      </div>
      <a class="icon-btn rail-settings-btn" href="settings.html" title="${esc(t("shell.menu.settings"))}" aria-label="${esc(t("shell.menu.settings"))}">${icon("settings", { size: 15 })}</a>
    </div>
  </aside>`;
}

function chatShellHtml(opts) {
  // `?id=` 在对话页是会话 id，不是任务 id；报告入口由对话里的当前任务条和工作台/报告卡提供。
  return `${topbarHtml({ ...opts, chat: true })}
  <div class="chat-shell">
    ${convRailHtml(opts)}
    <main class="chat-main" id="view"></main>
  </div>
  <div class="nav-backdrop" id="navBackdrop"></div>
  <aside class="nav-drawer" id="navDrawer">
    <div class="rail-brand"><img class="brand-mark" src="${MARK}" alt=""><span class="brand-word">${esc(t("brand.name"))}</span><span class="spacer"></span>
      <button class="icon-btn" id="btnDrawerClose" style="width:30px;height:30px;">${icon("x", { size: 15 })}</button></div>
    ${drawerHtml(opts.navActive || opts.active)}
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
    [
      t("shell.rail.earlier"),
      (c) => dayKey(c.updated_at) !== dayKey(today) && dayKey(c.updated_at) !== dayKey(yest),
    ],
  ];
  const statusKey = {
    queued: "shell.status.queued",
    running: "shell.status.running",
    succeeded: "shell.status.done",
    failed: "shell.status.failed",
    canceled: "shell.status.canceled",
  };
  host.innerHTML = groups
    .map(([label, pick]) => {
      const rows = convs.filter(pick);
      if (!rows.length) return "";
      const items = rows
        .map((c) => {
          const on = c.id === activeConvId;
          const tm = new Date(c.updated_at || Date.now());
          const hhmm = `${String(tm.getHours()).padStart(2, "0")}:${String(tm.getMinutes()).padStart(2, "0")}`;
          const st = statusKey[c.task_status] ? t(statusKey[c.task_status]) : "";
          const meta = st ? `${st} · ${hhmm}` : hhmm;
          const titleText = c.title || c.preview || "—";
          const isActiveRun = c.task_status === "running" || c.task_status === "queued";
          const stDot = isActiveRun
            ? '<span class="rail-st-dot running" aria-hidden="true"></span>'
            : c.task_status === "failed"
              ? '<span class="rail-st-dot failed" aria-hidden="true"></span>'
              : "";
          const confirming = railConfirmId === c.id;
          return `<div class="rail-item-wrap">
        ${
          confirming
            ? `<div class="rail-confirm">
          <div class="rail-confirm-t"><b>${esc(titleText)}</b> ${esc(t("shell.rail.deleteConfirm"))}</div>
          <div class="rail-confirm-btns">
            <button class="link danger" data-rail-del-ok="${esc(c.id)}">${esc(t("shell.rail.deleteYes"))}</button>
            <button class="link muted" data-rail-del-no="${esc(c.id)}">${esc(t("shell.rail.deleteNo"))}</button>
          </div>
        </div>`
            : `<a class="rail-item ${on ? "on" : ""}" href="chat.html?id=${encodeURIComponent(c.id)}" title="${esc(titleText)}">
          <span class="rail-title" data-rail-title="${esc(titleText)}">${esc(titleText)}</span>
          <span class="m"><span class="dotline">${stDot}${esc(meta)}</span></span>
        </a>
        <button class="rail-del" data-rail-del="${esc(c.id)}" title="${esc(t("shell.rail.delete"))}" aria-label="${esc(t("shell.rail.delete"))}">${icon("trash", { size: 14 })}</button>`
        }
      </div>`;
        })
        .join("");
      return `<div class="rail-group">${esc(label)}</div>${items}`;
    })
    .join("");

  // 会话标题是用户输入，但演示给另一种语言的读者时需要能看懂：
  // 走"就地替换 + title 保留原文"的轻量通道（窄栏放不下完整工具栏）。
  // 进入视口才翻（滚动自动补），没有观察器时退化为"前 20 条"。
  const railTitles = [...host.querySelectorAll(".rail-title")];
  if (_railTrObserver) railTitles.forEach((el) => _railTrObserver.observe(el));
  else
    railTitles.slice(0, 20).forEach((el) => {
      const raw = el.dataset.railTitle || el.textContent || "";
      if (raw) void translateInto(el, raw);
    });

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
      renderRail(
        convs.filter((c) => c.id !== ok.dataset.railDelOk),
        activeConvId,
      );
      try {
        renderRail(await listConversations(), activeConvId);
      } catch {
        /* 本地已摘掉 */
      }
    } catch (err) {
      railConfirmId = "";
      renderRail(convs, activeConvId);
      const msg = err && err.message ? err.message : String(err);
      host.insertAdjacentHTML(
        "afterbegin",
        notice(`${esc(t("shell.rail.deleteFailed"))}：${esc(msg)}`, "bad"),
      );
    }
  };
}

const NAV_KEY = "panoptes.navCollapsed";
function applyNavCollapsed() {
  document.body.classList.toggle("nav-collapsed", localStorage.getItem(NAV_KEY) === "1");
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

/** 按时段返回问候语 i18n 键（morning/afternoon/evening/night）。 */
export function petGreetingKey() {
  const h = new Date().getHours();
  if (h >= 5 && h < 11) return "pet.greeting.morning";
  if (h >= 11 && h < 18) return "pet.greeting.afternoon";
  if (h >= 18 && h < 23) return "pet.greeting.evening";
  return "pet.greeting.night";
}

/**
 * 桌宠帧循环驱动：start(state) 按 PET_LOOPS 两帧轮换；动效关闭时只停在首帧。
 * 返回 start/stop/state，欢迎页与任务页共用。
 */
export function createPetLoop(img, frames) {
  let timer = null;
  let idx = 0;
  let state = null;
  const stop = () => { if (timer) { clearTimeout(timer); timer = null; } };
  const start = (name) => {
    stop();
    state = name;
    idx = 0;
    const seq = PET_LOOPS[name] || [[name, 1200]];
    if (!frames[name]) return;
    if (motionPref() === "off") { img.src = frames[name]; return; }
    const tick = () => {
      const pair = seq[idx % seq.length];
      const f = pair[0];
      const hold = pair[1];
      if (frames[f]) img.src = frames[f];
      idx += 1;
      timer = setTimeout(tick, hold);
    };
    tick();
  };
  return { start, stop, get state() { return state; } };
}
// 任务页桌宠开关：默认开启，独立于动效偏好。
export function petTaskPref() {
  return localStorage.getItem("panoptes.petTask") === "off" ? "off" : "on";
}
export function setPetTaskPref(v) {
  localStorage.setItem("panoptes.petTask", v === "off" ? "off" : "on");
}
// 亲密度：仅本机记录，不上传、不跨用户；按完成任务数累计。
export function petAffinity() {
  return Math.max(0, Number(localStorage.getItem("panoptes.petAffinity")) || 0);
}
export function addPetAffinity(n = 1) {
  localStorage.setItem("panoptes.petAffinity", String(petAffinity() + n));
}
export function petAffinityTask() {
  return localStorage.getItem("panoptes.petAffinityTask") || "";
}
export function setPetAffinityTask(k) {
  localStorage.setItem("panoptes.petAffinityTask", k);
}
export function petTitleKey(affinity) {
  if (affinity >= 30) return "pet.title.chief";
  if (affinity >= 15) return "pet.title.senior";
  if (affinity >= 5) return "pet.title.field";
  return "pet.title.junior";
}
export function clear(el) {
  el.innerHTML = "";
  return el;
}
export function requireMode(ctx) {
  if (Store.mode === "none") {
    ctx.notice(t("common.banner.noData"), "warn");
    return false;
  }
  return true;
}

function renderChips(el) {
  if (!el) return;
  const chips = [];
  // 生产平台态保持顶栏极简：不再常驻"平台数据"调试药丸；默认口令提醒收口到头像角标与账号菜单。
  // dev / demo 预览态仍如实展示来源徽章（诚实边界）。
  if (Store.mode === "dev") {
    chips.push(
      `<span class="dot-pill" title="${esc(t("common.banner.authMissing"))}"><span class="dot warn"></span>${esc(t("shell.mode.dev"))}</span>`,
    );
  } else if (Store.mode !== "api") {
    chips.push(
      `<span class="dot-pill" title="${esc(t("common.banner.demo"))}"><span class="dot warn"></span>${esc(t("shell.mode.demo"))}</span>`,
    );
  }
  /* i18n 自检徽章是开发工具，不是用户内容：默认不渲染，?dev=1 时才出现。 */
  if (new URLSearchParams(location.search).get("dev") === "1") {
    const a = audit();
    const dups = a.duplicates ? a.duplicates.length : 0;
    chips.push(`<span class="dot-pill" title="${esc(t("state.i18nBadge"))}">
      <span class="dot ${a.ok && !dups ? "ok" : "bad"}"></span>i18n ${a.missing.length}·${dups}</span>`);
  }
  el.innerHTML = chips.join("");
  el.style.display = chips.length ? "" : "none";
}

/** 子页面的返回：优先回到来路；直接打开时按页面类型回到合理上级。 */
function goBack(active) {
  const fallback =
    active === "report.html"
      ? "reports.html"
      : active === "analysis.html" || active === "task.html"
        ? "history.html"
        : "index.html";

  let ref = null;
  try {
    ref = document.referrer ? new URL(document.referrer) : null;
  } catch {
    ref = null;
  }
  const sameOrigin = !!ref && ref.origin === location.origin;
  const cameFromAuth = !!ref && /\/(login|signup)\.html$/.test(ref.pathname);
  if (sameOrigin && !cameFromAuth && history.length > 1) {
    history.back();
    return;
  }
  location.href = fallback;
}

/**
 * 会话标题"进入视口才翻译"。
 * 为什么不一次性全翻：会话可能有上百条，全翻会把服务端限流打满（实测 80 请求后全 429，
 * 连聊天正文的译文都跟着失败）。为什么不只翻前 20 条：中文会话可能排在后面，
 * 那样英文界面里仍会露出中文。观察器两者都解决：首屏翻首屏的，滚动再补。
 */
const _railTrObserver =
  typeof IntersectionObserver !== "undefined"
    ? new IntersectionObserver(
        (entries) => {
          entries.forEach((en) => {
            if (!en.isIntersecting) return;
            _railTrObserver.unobserve(en.target);
            const raw = en.target.dataset.railTitle || "";
            if (raw) void translateInto(en.target, raw);
          });
        },
        { rootMargin: "120px" },
      )
    : null;

function wireCommon({
  view,
  active,
  navActive,
  title,
  subtitle,
  taskId,
  rail = "full",
  activeConvId = "",
  layout,
}) {
  const remount = () =>
    mount({ view, active, navActive, title, subtitle, taskId, rail, convId: activeConvId, layout });
  const switchLang = () => {
    toggleLang();
    // 语言偏好写回账户（api 模式）：否则服务端生成文案仍按旧语言
    if (Store.mode === "api" && Store.session) updatePrefs({ lang: LANG }).catch(() => {});
    remount();
  };
  const trBtn = document.getElementById("btnTranslate");
  if (trBtn) {
    trBtn.onclick = () => {
      const next = !translationOn();
      setTranslationOn(next);
      // 关掉时立刻重挂：已挂的翻译控件全部消失、在途请求留在内存里也不会被复用。
      remount();
    };
  }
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
  document.getElementById("btnBack")?.addEventListener("click", () => goBack(active));
  if (layout === "chat") {
    document.body.classList.remove("rail-collapsed");
    // 桌面折叠会话栏；窄屏会话栏被 CSS 隐藏时，按钮打开导航抽屉。
    menuBtn?.addEventListener("click", () => {
      if (window.matchMedia("(max-width: 900px)").matches) {
        openDrawer(true);
      } else {
        const railEl = document.getElementById("convRail");
        const collapsed = railEl?.classList.toggle("collapsed");
        document.body.classList.toggle("rail-collapsed", !!collapsed);
      }
    });
  } else {
    document.body.classList.remove("rail-collapsed");
    const hasSideNav = Boolean(document.getElementById("sideNav"));
    menuBtn?.addEventListener("click", () => {
      if (!hasSideNav || window.matchMedia("(max-width: 900px)").matches) {
        openDrawer(true);
      } else {
        const on = !document.body.classList.contains("nav-collapsed");
        document.body.classList.toggle("nav-collapsed", on);
        localStorage.setItem(NAV_KEY, on ? "1" : "0");
      }
    });
  }
  document.getElementById("btnDrawerClose")?.addEventListener("click", () => openDrawer(false));
  backdrop?.addEventListener("click", () => openDrawer(false));

  const avatarBtn = document.getElementById("avatarBtn");
  const avatarMenu = document.getElementById("avatarMenu");
  const toggleMenu = (on) => avatarMenu?.classList.toggle("on", on);
  avatarBtn?.addEventListener("click", (e) => {
    e.stopPropagation();
    toggleMenu(!avatarMenu.classList.contains("on"));
  });
  avatarBtn?.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      toggleMenu(!avatarMenu.classList.contains("on"));
    }
  });
  document.addEventListener("click", (e) => {
    if (avatarMenu && !avatarMenu.contains(e.target) && e.target !== avatarBtn) toggleMenu(false);
  });
  const out = document.getElementById("btnLogout");
  if (out)
    out.onclick = async () => {
      out.disabled = true;
      await logout();
      location.href = "login.html";
    };

  const newChat = () => {
    location.href = "index.html";
  };
  document.getElementById("btnNewChat")?.addEventListener("click", newChat);
  document.getElementById("railNew")?.addEventListener("click", newChat);
}

/**
 * 挂载一个视图。
 * @param {object} opts
 * @param {(ctx:object)=>Promise<void>|void} opts.view  视图函数（往 ctx.main 里渲染）
 * @param {string} opts.active   当前页面文件名（用于返回逻辑与页面身份）
 * @param {string} [opts.navActive] 导航高亮项；工作台/报告详情用它指向所属的一级入口
 * @param {"app"|"chat"|"bare"} [opts.layout]  布局
 * @param {"full"|"compact"} [opts.rail] 会话栏形态（chat 布局）
 * @param {boolean} [opts.public] 公开页（不需要登录态）
 */
export async function mount({
  view,
  active,
  navActive = "",
  title = "",
  subtitle = "",
  taskId = qs("id"),
  public: isPublic = false,
  layout = "app",
  rail = "full",
  convId = qs("id"),
}) {
  document.body.classList.toggle("chat-page", layout === "chat");
  document.body.classList.toggle("auth-page", false);
  applyMotionPref();
  applyNavCollapsed();
  setLang(LANG);

  // **先取登录态再渲染外壳**：会话栏/头像直接读 Store.session，
  // 若先渲染再 boot，会短暂显示成"未登录"（实测踩到，截图里 N / Not signed in）。
  await boot();

  if (Store.mode === "api" && !Store.session && !isPublic) {
    location.href = `login.html?next=${encodeURIComponent(active)}`;
    return;
  }

  const sideNav = layout === "app";
  const navActiveResolved = navActive || active;
  const html =
    layout === "chat"
      ? chatShellHtml({ active, navActive: navActiveResolved, taskId, title, subtitle, rail })
      : appShellHtml({ active, navActive: navActiveResolved, taskId, title, subtitle, sideNav });
  document.getElementById("app").innerHTML = html;

  const main = document.getElementById("view");
  renderChips(document.getElementById("shellChips"));
  wireCommon({
    view,
    active,
    navActive: navActiveResolved,
    title,
    subtitle,
    taskId,
    rail,
    activeConvId: convId,
    layout,
  });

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
      document.title = `${tt || t("brand.name")}`;
    },
    notice: (h, tone) => {
      main.insertAdjacentHTML("afterbegin", notice(h, tone));
    },
    refreshRail: async (activeId = "") => {
      if (layout !== "chat") return;
      try {
        renderRail(await listConversations(), activeId || convId);
      } catch {
        /* 栏位失败不影响主视图 */
      }
    },
    mascot: PET.idle,
    robot: PET.idle,
    pet: PET,
  };

  // 先渲染会话栏（不等视图），失败也不阻塞
  ctx.refreshRail(convId);

  try {
    await view(ctx);
  } catch (err) {
    main.innerHTML = notice(
      `${esc(t("state.renderFailed"))}：${esc(err && err.message ? err.message : String(err))}
      <div class="hint" style="margin-top:6px;">${esc(t("state.errorHint"))}</div>`,
      "bad",
    );
    console.error(err);
  }
  // 全局指令窗格（design.md §13.1）：聊天主控台之外的业务视图挂右侧抽屉
  if (layout !== "chat") {
    try {
      const { mountDrawer } = await import("./drawer.js");
      mountDrawer(ctx, {
        context: {
          page: active,
          task_id: taskId || "",
          event_id: qs("event"),
        },
      });
    } catch (err) {
      console.warn("command drawer failed:", err);
    }
  }

  const bad = auditDom(main);
  if (bad.length) {
    main.insertAdjacentHTML(
      "beforeend",
      notice(
        `${esc(t("state.i18nSelfCheck"))}：${bad.length} ${esc(t("state.i18nBadKeys"))}（<span class="mono">${esc(bad.slice(0, 6).join(", "))}</span>）`,
        "warn",
      ),
    );
  }
}
