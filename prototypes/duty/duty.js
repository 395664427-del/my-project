/* ============================================================================
   值班员视角原型 · 共享脚本（零构建，可直接 file:// 打开）
   - 图标：与 web/app/ui.js 同一套线性路径（stroke 1.3）
   - 双语：中文写在 DOM 里，英文写在 data-en / data-en-ph / data-en-title；切换只换文本
   - 视图：值班员 / 专家（body.expert），状态：body[data-state]
   ========================================================================== */
const PATHS = {
  search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/>',
  video: '<rect x="3" y="5" width="18" height="14" rx="3"/><path d="m10 9 5 3-5 3Z"/>',
  alert: '<path d="M12 4.5 21 19H3Z"/><path d="M12 10v4M12 16.5h.01"/>',
  report: '<path d="M6 3h8l5 5v13H6Z"/><path d="M14 3v5h5"/><path d="M9 13h6M9 17h4"/>',
  play: '<path d="M8 5v14l11-7Z" fill="currentColor" stroke="none"/>',
  pause: '<path d="M9 5v14M15 5v14"/>',
  prev: '<path d="M19 20 9 12l10-8Z"/>', next: '<path d="M5 20 15 12 5 4Z"/>',
  chevL: '<path d="m14 6-6 6 6 6"/>', chevR: '<path d="m10 6 6 6-6 6"/>', chevD: '<path d="m6 10 6 6 6-6"/>',
  arrowR: '<path d="M5 12h13m-5-6 6 6-6 6"/>',
  check: '<path d="m5 13 4 4 10-10"/>', x: '<path d="M6 6l12 12M18 6 6 18"/>',
  plus: '<path d="M12 5v14M5 12h14"/>', minus: '<path d="M6 12h12"/>',
  eye: '<path d="M2.5 12S6 6.5 12 6.5 21.5 12 21.5 12S18 17.5 12 17.5 2.5 12 2.5 12Z"/><circle cx="12" cy="12" r="2.8"/>',
  shield: '<path d="M12 3.5 19 6v6c0 4.2-3 7.2-7 8.5-4-1.3-7-4.3-7-8.5V6Z"/><path d="m9 12 2.2 2.2L15.5 10"/>',
  clock: '<circle cx="12" cy="12" r="8"/><path d="M12 8v4.5l3 2"/>',
  filter: '<path d="M4 6h16M7 12h10M10 18h4"/>',
  layers: '<path d="m12 3 8 4.5-8 4.5-8-4.5Z"/><path d="m4 12 8 4.5 8-4.5M4 16.5 12 21l8-4.5"/>',
  info: '<circle cx="12" cy="12" r="8"/><path d="M12 11v5M12 8h.01"/>',
  cpu: '<rect x="7" y="7" width="10" height="10" rx="2"/><path d="M4 10h3M4 14h3M17 10h3M17 14h3M10 4v3M14 4v3M10 17v3M14 17v3"/>',
  sparkle: '<path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8Z"/>',
  history: '<path d="M4 12a8 8 0 1 0 8-8 8 8 0 0 0-6.9 4"/><path d="M4 4v4h4"/><path d="M12 8v4.5l3 2"/>',
  menu: '<path d="M4 6h16M4 12h16M4 18h16"/>',
  bell: '<path d="M18 8a6 6 0 0 0-12 0c0 7-3 9-3 9h18s-3-2-3-9"/><path d="M13.7 21a2 2 0 0 1-3.4 0"/>',
  send: '<path d="M5 12h14M13 6l6 6-6 6"/>',
  mic: '<rect x="9" y="2" width="6" height="12" rx="3"/><path d="M5 10a7 7 0 0 0 14 0"/><path d="M12 19v3"/>',
  chat: '<path d="M21 11.5a8.4 8.4 0 0 1-8.5 8.5 8.5 8.5 0 0 1-3.8-.9L3 21l1.9-5.7A8.4 8.4 0 0 1 4 11.5 8.5 8.5 0 0 1 12.5 3 8.4 8.4 0 0 1 21 11.5Z"/>',
  file: '<path d="M6 3h8l5 5v13H6Z"/><path d="M14 3v5h5"/>',
  download: '<path d="M12 4v11m0 0 4-4m-4 4-4-4M5 20h14"/>',
  user: '<circle cx="12" cy="8.5" r="3.5"/><path d="M5 20c1.2-3.5 4-5.2 7-5.2s5.8 1.7 7 5.2"/>',
  ruler: '<path d="M3 17 17 3l4 4L7 21Z"/><path d="m7 13 2 2M10 10l2 2M13 7l2 2"/>',
  crosshair: '<circle cx="12" cy="12" r="8"/><path d="M12 2v5M12 17v5M2 12h5M17 12h5"/>',
  wave: '<path d="M3 12h3l2-6 4 12 3-9 2 3h4"/>',
  target: '<circle cx="12" cy="12" r="8"/><circle cx="12" cy="12" r="4"/><circle cx="12" cy="12" r="1" fill="currentColor"/>',
  scale: '<path d="M12 4v16M5 20h14M6 8h12"/><path d="m6 8-3 6a3 3 0 0 0 6 0Zm12 0-3 6a3 3 0 0 0 6 0Z"/>',
  flag: '<path d="M5 21V4M5 4h11l-2 4 2 4H5"/>',
  thumbUp: '<path d="M7 11v9H4v-9Zm0 0 4-7a2 2 0 0 1 3 2l-1 4h5a2 2 0 0 1 2 2.3l-1.2 6A2 2 0 0 1 16.8 20H7"/>',
  thumbDown: '<path d="M7 13V4H4v9Zm0 0 4 7a2 2 0 0 0 3-2l-1-4h5a2 2 0 0 0 2-2.3l-1.2-6A2 2 0 0 0 16.8 4H7"/>',
  grid: '<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/>',
  camera: '<path d="M3 8a2 2 0 0 1 2-2h2l1.5-2h7L17 6h2a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2Z"/><circle cx="12" cy="13" r="3.5"/>',
  edit: '<path d="M4 20h4L19 9l-4-4L4 16Z"/><path d="m13 7 4 4"/>',
  lock: '<rect x="4.5" y="10" width="15" height="10" rx="2.5"/><path d="M8 10V7.5a4 4 0 0 1 8 0V10"/>',
  car: '<path d="M19 17h2c.6 0 1-.4 1-1v-3c0-.9-.7-1.7-1.5-1.9C18.7 10.6 16 10 16 10s-1.3-1.4-2.2-2.3c-.5-.4-1.1-.7-1.8-.7H5c-.6 0-1.1.4-1.4.9l-1.4 2.9C1.4 11.2 1 12.1 1 13v3c0 .6.4 1 1 1h2"/><circle cx="7" cy="17" r="2"/><circle cx="17" cy="17" r="2"/>',
  factory: '<path d="M2 20a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2V8l-7 5V8l-7 5V4a2 2 0 0 0-2-2H4a2 2 0 0 0-2 2Z"/>',
  package: '<path d="m16.5 9.4-9-5.19M21 16V8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16z"/><polyline points="3.27 6.96 12 12.01 20.73 6.96"/><line x1="12" y1="22.08" x2="12" y2="12"/>',
  school: '<path d="M22 10v6M2 10l10-5 10 5-10 5z"/><path d="M6 12v5c3 3 9 3 12 0v-5"/>',
  hospital: '<rect width="18" height="18" x="3" y="3" rx="2"/><path d="M12 8v8M8 12h8"/>',
  activity: '<path d="M22 12h-4l-3 9L9 3l-3 9H2"/>',
  signal: '<path d="M2 20h.01"/><path d="M7 20v-4"/><path d="M12 20v-8"/><path d="M17 20V4"/>',
  terminal: '<polyline points="4 17 10 11 4 5"/><line x1="12" y1="19" x2="20" y2="19"/>',
};

function icon(name, size = 16, stroke = 1.4) {
  return `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor"
    stroke-width="${stroke}" stroke-linecap="round" stroke-linejoin="round">${PATHS[name] || PATHS.info}</svg>`;
}

/** <i data-i="name" data-s="16"></i> → svg */
function hydrateIcons(root = document) {
  root.querySelectorAll("i[data-i]").forEach((el) => {
    el.outerHTML = icon(el.dataset.i, Number(el.dataset.s || 16), Number(el.dataset.w || 1.4));
  });
}

/* ---------------- 双语 ---------------- */
let LANG = localStorage.getItem("duty.lang") || "zh";
function applyLang(root = document) {
  document.documentElement.lang = LANG === "en" ? "en" : "zh-CN";
  root.querySelectorAll("[data-en]").forEach((el) => {
    if (el.dataset.zh == null) el.dataset.zh = el.innerHTML;
    el.innerHTML = LANG === "en" ? el.dataset.en : el.dataset.zh;
  });
  root.querySelectorAll("[data-en-ph]").forEach((el) => {
    if (el.dataset.zhPh == null) el.dataset.zhPh = el.placeholder;
    el.placeholder = LANG === "en" ? el.dataset.enPh : el.dataset.zhPh;
  });
  root.querySelectorAll("[data-en-title]").forEach((el) => {
    if (el.dataset.zhTitle == null) el.dataset.zhTitle = el.title;
    el.title = LANG === "en" ? el.dataset.enTitle : el.dataset.zhTitle;
  });
  hydrateIcons(root);
}
function toggleLang() {
  LANG = LANG === "en" ? "zh" : "en";
  localStorage.setItem("duty.lang", LANG);
  applyLang();
}

/* ---------------- 左导航 ---------------- */
const NAV = [
  { id: "home", href: "home.html", i: "grid", zh: "值班台", en: "Duty desk" },
  { id: "investigate", href: "investigate.html", i: "chat", zh: "调查", en: "Investigate" },
  { id: "review", href: "home.html#queue", i: "flag", zh: "待我复核", en: "My reviews", count: 3 },
  { id: "handover", href: "handover.html", i: "handoff", zh: "处置与交接", en: "Dispose & hand over" },
  { id: "search", href: "#", i: "search", zh: "检索", en: "Search" },
];
const NAV2 = [
  { id: "reports", href: "report.html", i: "report", zh: "报告库", en: "Reports" },
  { id: "cameras", href: "#", i: "camera", zh: "点位与视频", en: "Cameras & videos" },
];

function renderNav(active) {
  const host = document.getElementById("nav");
  if (!host) return;
  const item = (n) => `<a class="item ${n.id === active ? "on" : ""}" href="${n.href}" title="${n.zh}" data-en-title="${n.en}">
      <i data-i="${n.i}" data-s="17"></i><span data-en="${n.en}">${n.zh}</span>
      ${n.count ? `<em class="count">${n.count}</em>` : ""}</a>`;
  host.innerHTML = `
    <div class="logo"><img src="assets/logo.png" alt="九问百目 Panoptes"></div>
    <button class="new" onclick="DutyRun.startNew('');location.href='investigate.html?s=plan'"><i data-i="plus" data-s="16"></i><span data-en="New investigation">新建调查</span></button>
    ${NAV.map(item).join("")}
    <div class="sec" data-en="Library">资料</div>
    ${NAV2.map(item).join("")}
    <div class="me"><div class="avatar">王</div>
      <div class="who stack"><b style="font-size:13px;" data-en="Wang · Duty officer">王工 · 值班员</b>
      <small class="faint" style="font-size:11.5px;" data-en="Day shift 08:00–16:00">早班 08:00–16:00</small></div></div>`;
}

/* ---------------- 视图与状态 ---------------- */
function initView() {
  const expert = localStorage.getItem("duty.view") === "expert";
  document.body.classList.toggle("expert", expert);
  document.querySelectorAll("[data-view]").forEach((b) => {
    b.classList.toggle("on", (b.dataset.view === "expert") === expert);
    b.onclick = () => {
      localStorage.setItem("duty.view", b.dataset.view);
      initView();
    };
  });
}

function initState(defaultState, onChange) {
  const q = new URLSearchParams(location.search).get("s");
  const set = (s) => {
    document.body.dataset.state = s;
    document.querySelectorAll("[data-set-state]").forEach((b) =>
      b.classList.toggle("on", b.dataset.setState === s));
    const url = new URL(location.href);
    url.searchParams.set("s", s);
    history.replaceState(null, "", url);
    onChange && onChange(s);
  };
  document.querySelectorAll("[data-set-state]").forEach((b) => {
    b.addEventListener("click", () => set(b.dataset.setState));
  });
  set(q || defaultState);
  return set;
}

function boot(active) {
  renderNav(active);
  applyLang();
  initView();
  document.querySelectorAll("[data-act='lang']").forEach((b) => (b.onclick = toggleLang));
}

/* classic script（file:// 下 ES module 会被浏览器拦截），统一挂到 window.Duty */
window.Duty = { icon, hydrateIcons, applyLang, toggleLang, renderNav, initView, initState, boot,
  get LANG() { return LANG; } };

/* ============================================================================
   全局 Agent 语音指挥中枢逻辑注入 (Omnipresent Voice Copilot Engine)
   ========================================================================== */

function injectGlobalCopilot(activePage) {
  if (document.getElementById("globalAgentHub")) return;

  // 上下文判断
  let contextLabel = "正在 7×24h 全局自主巡视";
  let quickPrompts = [
    { text: "切换到工业生产场景", action: "switch_industry_industry" },
    { text: "打开 7×24h 智能巡查大盘", action: "open_radar" },
    { text: "接入 4 号总装线实时监控流", action: "switch_stream_cam04" },
    { text: "帮我复核十字路口车辆碰擦", action: "goto_investigate" },
    { text: "查看六章节结案分析报告", action: "goto_report" },
    { text: "排查沈吉高速是否有抛洒物", action: "run_highway_scan" },
  ];

  if (location.pathname.includes("investigate.html")) {
    contextLabel = "正在观察 01:42 候选证据帧";
    quickPrompts = [
      { text: "跳到 01:42 投影重叠候选帧", action: "seek_102" },
      { text: "回看 01:35 当前索引范围内首次入镜", action: "seek_95" },
      { text: "查看这份分析的报告", action: "goto_report" },
      { text: "纠错：改为左转黑色SUV", action: "switch_revised" },
      { text: "打开人工复核门", action: "confirm_incident" },
    ];
  } else if (location.pathname.includes("report.html")) {
    contextLabel = "正在审阅 #A-1042 六章节报告";
    quickPrompts = [
      { text: "回到 AR 工作台逐帧查验", action: "goto_investigate" },
      { text: "导出标准 Markdown 报告包", action: "export_md" },
      { text: "打印或保存为 PDF", action: "print_pdf" },
      { text: "打开人工复核门", action: "confirm_incident" },
    ];
  }

  // 1. 创建常驻悬浮语音岛
  const hub = document.createElement("div");
  hub.id = "globalAgentHub";
  hub.className = "global-agent-hub";
  hub.title = "点击展开 Agent 语音指挥抽屉，或点击麦克风直接下达指令";
  hub.innerHTML = `
    <div class="agent-hub-avatar">
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M2.5 12S6 6.5 12 6.5 21.5 12 21.5 12S18 17.5 12 17.5 2.5 12 2.5 12Z"/><circle cx="12" cy="12" r="2.8"/></svg>
    </div>
    <div class="voice-wave-wrap">
      <span class="wave-bar"></span>
      <span class="wave-bar"></span>
      <span class="wave-bar"></span>
      <span class="wave-bar"></span>
      <span class="wave-bar"></span>
    </div>
    <div class="agent-hub-text">
      <div class="agent-hub-title">
        <span>Agent 语音对讲指挥中枢</span>
        <span class="agent-hub-context">${contextLabel}</span>
      </div>
      <div class="agent-hub-sub" id="hubSubText">点击麦克风或直接说话，随时指挥调度、调阅证据、生成报告…</div>
    </div>
    <button class="mic-btn-main" id="hubMicBtn" title="按住或点击开始说话">
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><rect x="9" y="2" width="6" height="12" rx="3"/><path d="M5 10a7 7 0 0 0 14 0"/><path d="M12 19v3"/></svg>
    </button>
  `;

  // 2. 创建侧边全局抽屉 (Copilot Drawer)
  const drawerMask = document.createElement("div");
  drawerMask.className = "drawer-mask";
  drawerMask.id = "copilotMask";

  const drawer = document.createElement("aside");
  drawer.className = "copilot-drawer";
  drawer.id = "copilotDrawer";
  drawer.innerHTML = `
    <div class="drawer-hd">
      <div class="row" style="gap:8px;">
        <div class="avatar" style="width:28px;height:28px;font-size:12px;">AI</div>
        <b>九问百目 · Agent 语音指挥中枢</b>
      </div>
      <button class="icon-btn" id="closeDrawerBtn" style="border:0;">
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M6 6l12 12M18 6 6 18"/></svg>
      </button>
    </div>

    <div class="drawer-body" id="drawerBody">
      <div style="background:var(--surface-2);border-radius:12px;padding:12px;font-size:13px;color:var(--ink-2);line-height:1.6;">
        <b>值班员您好！我是您的全局推理智能体。</b><br>
        不论在主台、推理工作台还是报告页，您随时对我说一句，我即可为您定位画面、复核数据、调度任务或生成报告。
      </div>

      <div>
        <div style="font-size:12px;font-weight:700;color:var(--faint);margin-bottom:8px;">常用语音指挥指令：</div>
        <div class="quick-voice-prompts">
          ${quickPrompts.map(p => `<span class="voice-chip" data-act="${p.action}"><svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="display:inline;vertical-align:-1px;"><rect x="9" y="2" width="6" height="12" rx="3"/><path d="M5 10a7 7 0 0 0 14 0"/><path d="M12 19v3"/></svg> ${p.text}</span>`).join("")}
        </div>
      </div>

      <div class="stack" id="copilotMsgList" style="gap:12px;margin-top:10px;">
        <div style="font-size:11.5px;color:var(--faint);text-align:center;">--- 语音对话与指令流水 ---</div>
      </div>
    </div>

    <div style="padding:14px 18px;border-top:1px solid var(--line);background:#fff;display:flex;gap:10px;align-items:center;">
      <input type="text" id="copilotTextInput" placeholder="按住麦克风说话，或键入指挥指令…" style="flex:1;height:38px;border-radius:10px;border:1px solid var(--line-2);padding:0 12px;font-size:13px;outline:none;">
      <button class="mic-btn-main" id="drawerMicBtn" style="width:38px;height:38px;">
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="9" y="2" width="6" height="12" rx="3"/><path d="M5 10a7 7 0 0 0 14 0"/><path d="M12 19v3"/></svg>
      </button>
    </div>
  `;

  document.body.appendChild(hub);
  document.body.appendChild(drawerMask);
  document.body.appendChild(drawer);

  // 交互逻辑绑定
  const openDrawer = () => {
    drawer.classList.add("open");
    drawerMask.classList.add("open");
  };
  const closeDrawer = () => {
    drawer.classList.remove("open");
    drawerMask.classList.remove("open");
  };

  hub.addEventListener("click", (e) => {
    if (e.target.closest("#hubMicBtn")) return; // mic 单独处理
    openDrawer();
  });
  drawerMask.addEventListener("click", closeDrawer);
  document.getElementById("closeDrawerBtn").addEventListener("click", closeDrawer);

  // 语音对讲模拟器（点击麦克风时演示生动的语音识别与智能体执行）
  function triggerVoiceInteraction(customText, customAction) {
    hub.classList.add("listening");
    const subText = document.getElementById("hubSubText");
    subText.innerHTML = `<span style="color:var(--danger);font-weight:700;"><span class="dot danger" style="width:6px;height:6px;display:inline-block;border-radius:50%;background:var(--danger);margin-right:4px;"></span>正在聆听您的指挥…</span>`;

    openDrawer();

    const sampleCommands = [
      { text: "帮我把刚才通化十字路口的碰擦生成六章节报告", action: "goto_report" },
      { text: "跳到 01:42 秒看一下最小间隙", action: "seek_102" },
      { text: "打开人工复核门，核对证据与覆盖边界", action: "confirm_incident" },
      { text: "排查沈吉高速是否有抛洒物", action: "run_highway_scan" }
    ];
    const picked = customText 
      ? { text: customText, action: customAction } 
      : sampleCommands[Math.floor(Math.random() * sampleCommands.length)];

    setTimeout(() => {
      hub.classList.remove("listening");
      subText.innerHTML = `已执行: “${picked.text}”`;

      // 抽屉追加对话流
      const list = document.getElementById("copilotMsgList");
      const userBubble = document.createElement("div");
      userBubble.style.cssText = "align-self:flex-end;background:var(--brand);color:#fff;padding:8px 12px;border-radius:12px 12px 2px 12px;font-size:13px;max-width:85%;";
      userBubble.innerHTML = `<svg width="12" height="12" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" style="display:inline;vertical-align:-1px;margin-right:4px;"><rect x="9" y="2" width="6" height="12" rx="3"/><path d="M5 10a7 7 0 0 0 14 0"/><path d="M12 19v3"/></svg> “${picked.text}”`;
      list.appendChild(userBubble);

      setTimeout(() => {
        const agentBubble = document.createElement("div");
        agentBubble.style.cssText = "align-self:flex-start;background:var(--surface-2);border:1px solid var(--line);color:var(--ink);padding:10px 14px;border-radius:12px 12px 12px 2px;font-size:13px;max-width:90%;line-height:1.5;";

        // 执行动作
        executeAgentAction(picked.action, agentBubble, picked.text);
        list.appendChild(agentBubble);
        document.getElementById("drawerBody").scrollTop = 9999;
      }, 500);
    }, 1200);
  }

  function executeAgentAction(action, bubbleEl, commandText) {
    const text = commandText || "";
    if (action === "switch_industry_industry" || text.includes("工业") || text.includes("产线")) {
      bubbleEl.innerHTML = `<b>已切换行业场景！</b>已为您装配<b>「工业生产与安全制造场景包 v1.5」</b>，切换至 4 号总装产线 RTSP 流，并更新工序漏装与反光服质检判据。`;
      if (typeof window.renderIndustry === "function") window.renderIndustry("industry");
    } else if (action === "switch_industry_logistics" || text.includes("物流") || text.includes("月台")) {
      bubbleEl.innerHTML = `<b>已切换行业场景！</b>已为您装配<b>「智慧仓储与货运物流场景包 v1.3」</b>，切换至 3 号卸货月台 RTSP 流，监控野蛮装卸与防溜木楔。`;
      if (typeof window.renderIndustry === "function") window.renderIndustry("logistics");
    } else if (action === "switch_industry_security" || text.includes("安平") || text.includes("治安") || text.includes("背包")) {
      bubbleEl.innerHTML = `<b>已切换行业场景！</b>已为您装配<b>「公安治安与安平防范场景包 v1.8」</b>，切换至广场球机并提高周界翻越灵敏度。`;
      if (typeof window.renderIndustry === "function") window.renderIndustry("security");
    } else if (action === "open_radar" || text.includes("大盘") || text.includes("巡视") || text.includes("雷达")) {
      bubbleEl.innerHTML = `<b>巡视大盘已开启！</b>正在展示全网 8 路实时流遥测与今日 1,420 次自主排查记录。`;
      if (typeof window.openPatrolRadar === "function") window.openPatrolRadar();
    } else if (action === "switch_stream_cam04" || text.includes("4号") || text.includes("总装")) {
      bubbleEl.innerHTML = `<b>已接入 4 号监控流！</b>正在调阅总装车间 CAM-04 实时视频流（4K/30fps，延时 420ms）。`;
      if (typeof window.selectCamFromModal === "function") window.selectCamFromModal("CAM-04");
    } else if (action === "seek_102") {
      bubbleEl.innerHTML = `<b>已为您调阅！</b>正在将播放器跳转至 <b>01:42.300</b> 候选观察帧；投影重叠不代表物理接触已经成立。`;
      if (typeof window.seekTime === "function") window.seekTime(102);
    } else if (action === "seek_95") {
      bubbleEl.innerHTML = `<b>已定位！</b>正在将画面切至 <b>01:35.000</b>（当前索引范围内的首次入镜锚点）。`;
      if (typeof window.seekTime === "function") window.seekTime(95);
    } else if (action === "goto_report") {
      bubbleEl.innerHTML = `<b>正在打开报告页。</b>页面会按当前运行显示回答版本；若尚未生成回答，也会明确显示空状态。`;
      setTimeout(() => { location.href = "report.html"; }, 1000);
    } else if (action === "goto_investigate") {
      bubbleEl.innerHTML = `<b>正在进入现场！</b>为您调出通化路口接触调查的当前运行与证据工作台……`;
      setTimeout(() => { location.href = "investigate.html"; }, 1000);
    } else if (action === "switch_revised") {
      bubbleEl.innerHTML = `<b>反馈已记录，待重新取证。</b>不会直接把用户说法当成真值，也不会自动撤销原结论。`;
      if (typeof window.beginCorrection === "function") window.beginCorrection(commandText);
      else {
        const btn = document.querySelector('[data-set-state="revised"]');
        if (btn) btn.click();
      }
    } else if (action === "confirm_incident") {
      if (typeof window.openReviewGate === "function") {
        bubbleEl.innerHTML = `<b>已打开人工复核门。</b>请先核对证据与覆盖边界；语音不会直接确认属实、结案或推送。`;
        window.openReviewGate();
      } else if (location.pathname.includes("report.html")) {
        bubbleEl.innerHTML = `<b>正在返回证据工作台。</b>请在人工复核门中核对证据与覆盖边界，未执行结案或外部推送。`;
        setTimeout(() => { location.href = "investigate.html?review=1"; }, 700);
      } else {
        bubbleEl.innerHTML = `<b>需要人工复核。</b>当前页面未接入复核门，未执行结案或外部推送。`;
      }
    } else if (action === "export_md") {
      if (typeof window.exportReportMarkdown === "function" && window.exportReportMarkdown()) {
        bubbleEl.innerHTML = `<b>已生成 Markdown 文件。</b>文件包含当前回答版本、覆盖边界和人工复核状态。`;
      } else {
        bubbleEl.innerHTML = `<b>当前不能导出。</b>回答尚未生成，或当前页面未接入报告导出。`;
      }
    } else if (action === "print_pdf") {
      bubbleEl.innerHTML = `<b>准备打印当前报告页。</b>打印内容仍保留回答版本与复核状态。`;
      window.print();
    } else {
      bubbleEl.innerHTML = `<b>指令已记录。</b>当前为交互原型，未调用真实模型或外部处置系统。`;
    }
  }

  // 绑定麦克风点击
  document.getElementById("hubMicBtn").addEventListener("click", (e) => {
    e.stopPropagation();
    triggerVoiceInteraction();
  });
  document.getElementById("drawerMicBtn").addEventListener("click", () => {
    triggerVoiceInteraction();
  });

  // 绑定快捷口令点击
  drawer.querySelectorAll(".voice-chip").forEach(chip => {
    chip.addEventListener("click", () => {
      triggerVoiceInteraction(chip.innerText.trim(), chip.dataset.act);
    });
  });

  // 键盘回车输入
  const textIn = document.getElementById("copilotTextInput");
  textIn.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && textIn.value.trim()) {
      const val = textIn.value.trim();
      textIn.value = "";
      triggerVoiceInteraction(val, "generic_query");
    }
  });
}

// 扩展 boot 函数
const _oldBoot = boot;
boot = function(active) {
  _oldBoot(active);
  injectGlobalCopilot(active);
};
window.Duty.boot = boot;
