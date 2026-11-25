/* ============================================================================
   统一 Agent 界面 · 设计原型共享外壳
   - 顶栏 + 改版后的一级导航（所有原型页共用同一份 NAV）
   - 纯静态 classic script：file:// 直接打开可用，不依赖构建链
   - 视觉 100% 复用 web/app 的 tokens/app/proto/harmony，本文件只做结构
   - 诚实边界：未建页面挂「规划中」标签且不可点；全站示例数据
   ========================================================================== */
(function () {
  "use strict";

  var ICONS = {
    chat: '<path d="M21 11.5a8.38 8.38 0 0 1-8.5 8.5 8.5 8.5 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 8.5-8.5 8.38 8.38 0 0 1 8.5 8.5z"/>',
    folder: '<path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/>',
    report: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/><path d="M16 13H8"/><path d="M16 17H8"/>',
    alert: '<path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><path d="M12 9v4"/><path d="M12 17h.01"/>',
    search: '<circle cx="11" cy="11" r="7"/><path d="m21 21-4.3-4.3"/>',
    layers: '<path d="m12 2 10 6-10 6L2 8z"/><path d="m2 14 10 6 10-6"/>',
    video: '<path d="m22 8-6 4 6 4V8z"/><rect x="2" y="6" width="14" height="12" rx="2"/>',
    flow: '<rect x="3" y="3" width="6" height="6" rx="1"/><rect x="15" y="15" width="6" height="6" rx="1"/><path d="M9 6h6a2 2 0 0 1 2 2v7"/><path d="M6 9v6a2 2 0 0 0 2 2h7"/>',
    gauge: '<path d="M12 15l3.5-5.5"/><path d="M20.5 15.5a9 9 0 1 0-17 0"/>',
    cpu: '<rect x="5" y="5" width="14" height="14" rx="2"/><rect x="10" y="10" width="4" height="4"/><path d="M9 2v3M15 2v3M9 19v3M15 19v3M2 9h3M2 15h3M19 9h3M19 15h3"/>',
    spike: '<path d="M3 12h4l3-8 4 16 3-8h4"/>',
    settings: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09a1.65 1.65 0 0 0-1-1.51 1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09a1.65 1.65 0 0 0 1.51-1 1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33h.01a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51h.01a1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82v.01a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/>',
    shield: '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>',
    plus: '<path d="M12 5v14M5 12h14"/>',
    back: '<path d="M19 12H5"/><path d="m12 19-7-7 7-7"/>',
    play: '<path d="m6 4 14 8-14 8z"/>',
    check: '<path d="M20 6 9 17l-5-5"/>',
    x: '<path d="M18 6 6 18M6 6l12 12"/>',
    clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 3"/>',
    eye: '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7-10-7-10-7z"/><circle cx="12" cy="12" r="3"/>',
    zoom: '<circle cx="11" cy="11" r="7"/><path d="m21 21-4.3-4.3"/><path d="M11 8v6M8 11h6"/>',
    send: '<path d="m22 2-7 20-4-9-9-4z"/><path d="M22 2 11 13"/>',
    spark: '<path d="M12 3v3M12 18v3M3 12h3M18 12h3M5.6 5.6l2.1 2.1M16.3 16.3l2.1 2.1M5.6 18.4l2.1-2.1M16.3 7.7l2.1-2.1"/>',
    doc: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6"/>',
    film: '<rect x="2" y="2" width="20" height="20" rx="2.18"/><path d="M7 2v20M17 2v20M2 12h20M2 7h5M2 17h5M17 17h5M17 7h5"/>',
    coin: '<circle cx="12" cy="12" r="9"/><path d="M12 7v10M15 9.5c0-1.4-1.3-2.5-3-2.5s-3 1.1-3 2.5 1.3 2.5 3 2.5 3 1.1 3 2.5-1.3 2.5-3 2.5-3-1.1-3-2.5"/>',
    branch: '<circle cx="6" cy="6" r="3"/><circle cx="6" cy="18" r="3"/><circle cx="18" cy="6" r="3"/><path d="M6 9v6"/><path d="M18 9a9 9 0 0 1-9 9"/>',
    target: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="5"/><circle cx="12" cy="12" r="1"/>',
    upload: '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><path d="m17 8-5-5-5 5"/><path d="M12 3v12"/>',
    lib: '<path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20"/><path d="M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z"/>',
    chevR: '<path d="m9 18 6-6-6-6"/>',
    warn: '<path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><path d="M12 9v4"/><path d="M12 17h.01"/>',
    history: '<path d="M3 3v5h5"/><path d="M3.05 13A9 9 0 1 0 6 5.3L3 8"/><path d="M12 7v5l4 2"/>'
  };

  function icon(name, size) {
    var s = size || 16;
    return '<svg class="ico" width="' + s + '" height="' + s + '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + (ICONS[name] || ICONS.doc) + "</svg>";
  }

  /* 改版后的一级导航。built=false 的条目挂「规划中」，不可点。 */
  var NAV = [
    { group: "主工作流" },
    { href: "console.html", nav: "home", label: "主控台", icon: "chat", built: true, tag: "对话" },
    { href: "runs.html", nav: "runs", label: "勘查案卷", icon: "folder", built: true, tag: "统一列表" },
    { href: "reports.html", nav: "reports", label: "报告库", icon: "report", built: true },
    { href: "events.html", nav: "events", label: "事件库", icon: "alert", built: true },
    { href: "search.html", nav: "search", label: "检索", icon: "search", built: true },
    { group: "专项工具" },
    { href: "#", nav: "superpod", label: "并行分析", icon: "layers", built: false, tag: "接线同检索" },
    { href: "#", nav: "studio", label: "电影叙事", icon: "film", built: false },
    { href: "#", nav: "playbook", label: "技能与流程", icon: "flow", built: false, tag: "flow+playbook" },
    { href: "#", nav: "duty", label: "值班台", icon: "gauge", built: false, tag: "等 017" },
    { group: "配置 · 不改动" },
    { href: "#", nav: "models", label: "模型与接入", icon: "cpu", built: false },
    { href: "#", nav: "observability", label: "可观测性", icon: "spike", built: false },
    { href: "#", nav: "settings", label: "设置", icon: "settings", built: false },
    { href: "#", nav: "admin", label: "系统管理", icon: "shield", built: false }
  ];

  function esc(s) {
    return String(s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  function renderTopbar() {
    var el = document.getElementById("topbar");
    if (!el) return;
    el.innerHTML =
      '<a class="brand-lockup" href="index.html"><img src="../../web/assets/logo.png" alt="九问百目 Panoptes"></a>' +
      '<div class="spacer"></div>' +
      '<div class="proto-search">' + icon("search", 15) + "<span>搜索运行、事件、报告…</span></div>" +
      '<span class="pill amber proto-flag">设计原型 · 示例数据</span>' +
      '<a class="btn ghost sm" href="index.html">' + icon("spark", 14) + "原型导读</a>" +
      '<button class="lang-btn" id="langBtn" aria-pressed="false" title="切换界面语言 / Switch interface language">中文 / EN</button>' +
      '<div class="avatar" title="示例账号">J</div>';
  }

  function renderNav() {
    var el = document.getElementById("sidenav");
    if (!el) return;
    var active = document.body.getAttribute("data-nav") || "";
    var html = "";
    NAV.forEach(function (item) {
      if (item.group) {
        html += '<div class="group">' + esc(item.group) + "</div>";
        return;
      }
      var on = item.nav === active ? " on" : "";
      var tag = item.tag ? '<span class="tag">' + esc(item.tag) + "</span>" : "";
      if (!item.built) {
        html += '<a class="planned" aria-disabled="true" title="目标信息架构中的位置；本原型未建该页">' +
          icon(item.icon, 17) + "<span>" + esc(item.label) + "</span>" +
          '<span class="tag plan-tag">规划中</span></a>';
      } else {
        html += '<a href="' + item.href + '" class="' + on.trim() + '">' +
          icon(item.icon, 17) + "<span>" + esc(item.label) + "</span>" + tag + "</a>";
      }
    });
    html += '<div class="nav-foot">' + icon("warn", 13) +
      "<span>原型仅演示信息架构与投影关系；<br>不连接后端，全部为示例数据。</span></div>";
    el.innerHTML = html;
  }


  /* ---------- WorkBuddy 风格会话轨（console 专用外壳） ---------- */
  function renderRail() {
    var el = document.getElementById("rail");
    if (!el) return;
    var active = document.body.getAttribute("data-nav") || "";
    var nav = "";
    NAV.forEach(function (item) {
      if (item.group) { nav += '<div class="group">' + esc(item.group) + "</div>"; return; }
      if (item.nav === "home") {
        nav += '<a href="console.html" class="' + (active === "home" ? "on" : "") + '">' + icon(item.icon, 16) + "<span>" + esc(item.label) + "</span></a>";
        nav += '<a href="submit.html">' + icon("plus", 16) + "<span>新建勘查</span></a>";
        return;
      }
      if (!item.built) {
        nav += '<a class="planned" aria-disabled="true">' + icon(item.icon, 16) + "<span>" + esc(item.label) + '</span><span class="tag">规划中</span></a>';
      } else {
        nav += '<a href="' + item.href + '" class="' + (item.nav === active ? "on" : "") + '">' + icon(item.icon, 16) + "<span>" + esc(item.label) + "</span></a>";
      }
    });
    var recent =
      '<div class="group">最近</div><div class="wb-recent">' +
      '<a href="console.html?state=single" class="on"><span class="dot run"></span><span class="t">路口到底有没有追尾事故？</span><span class="d">今天 11:42</span></a>' +
      '<a href="console.html?state=multi"><span class="dot warn"></span><span class="t">跨机位案卷：白色 MPV 去了哪？</span><span class="d">今天 10:40</span></a>' +
      '<a href="workbench.html"><span class="dot ok"></span><span class="t">站台拥挤吗？乘客上得了车吗？</span><span class="d">今天 09:15</span></a>' +
      '<a href="workbench.html"><span class="dot ok"></span><span class="t">道口交通流统计</span><span class="d">昨天 16:20</span></a>' +
      '<a href="workbench.html"><span class="dot ok"></span><span class="t">铁路轨道侵入巡检</span><span class="d">昨天 14:05</span></a>' +
      '<a href="runs.html" class="more">查看更多（25）</a></div>' +
    el.innerHTML =
      '<div class="rail-brand"><img src="../../web/assets/logo.png" alt="九问百目 Panoptes"><span class="ver">v2 · 原型</span>' +
      '<span class="rail-icons"><button class="icon-btn" id="langBtn" aria-pressed="false" title="切换界面语言 / Switch interface language" style="width:30px;height:30px;border:0;background:transparent;color:var(--ink-3);font-size:11px;font-weight:600;">EN</button>' +
      '<a class="icon-btn" href="index.html" title="原型导读" style="width:30px;height:30px;display:grid;place-items:center;color:var(--ink-3);border:0;background:transparent;">' + icon("spark", 15) + "</a></span></div>" +
      '<nav class="wb-nav">' + nav + "</nav>" + recent +
      '<div class="rail-foot"><div class="avatar" style="width:30px;height:30px;font-size:12px;">J</div><span class="who">示例账号</span>' +
      '<button class="icon-btn" style="width:30px;height:30px;border:0;background:transparent;color:var(--ink-3);" title="通知">' + icon("alert", 15) + "</button></div>";
    var lb = document.getElementById("langBtn");
    if (lb) lb.textContent = (window.__i18n && window.__i18n.lang() === "en") ? "中" : "EN";
  }
  if (document.body.getAttribute("data-shell") === "rail") renderRail();
  renderTopbar();
  renderNav();
  window.__protoIcon = icon;
})();