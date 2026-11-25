/* ============================================================================
   九问百目 Panoptes · UX v2 Interactive Prototype Controller
   Zero-build vanilla JS · file:// compatible · 100% zh/en live switching
   ============================================================================ */

(() => {
  const I18N = window.PANOPTES_I18N;
  const DATA = window.PANOPTES_DATA;

  const state = {
    lang: localStorage.getItem("panoptes.uxv2.lang") || "zh",
    view: "console",          // console | cases | library | live | settings
    railCollapsed: false,
    stageOpen: true,
    activeCaseId: null,       // null = Console Idle
    activeCamId: null,
    activeFindingId: null,
    gridMode: false,
    hudOn: true,
    playing: false,
    playPct: 22,
    inspTab: "evidence",      // evidence | process | deliverables
    auditMode: false,
    agentFilter: "all",
    swarmBCompleted: false,   // interactive multi-agent handoff demo state
    extraTurns: {},           // { [caseId]: Array<{prompt, headline, detail}> }
    pendingFollowup: false,

    // Idle Composer state
    effort: "high",
    model: "dual",
    attachedClipIds: [],
    attachMenuOpen: false,

    // Secondary views state
    casesTab: "all",          // all | events | reports
    casesFilter: "all",
    eventsFilter: "all",
    casesQuery: "",
    libTab: "clips",          // clips | regions
    searchMode: "text",       // text | image | video
    libQuery: "",
    selectedClipIds: [],
    settingsTab: "skills",    // skills | models | system

    // Modals
    reportModalCaseId: null,
    reportLang: "zh",
    calibModalOpen: false,
    guideModalOpen: false,
  };

  let playTimer = null;
  let toastTimer = null;

  /* --------------------------------------------------------------------------
     Helpers & Icons (clean 1.6px stroke icons)
     -------------------------------------------------------------------------- */
  const t = (key, vars = {}) => {
    const dict = I18N[state.lang] || I18N.zh;
    let s = dict[key] ?? I18N.zh[key] ?? key;
    for (const [k, v] of Object.entries(vars)) s = s.replace(`{${k}}`, String(v));
    return s;
  };
  const loc = (obj) => {
    if (obj == null) return "";
    if (typeof obj === "string") return obj;
    return obj[state.lang] ?? obj.zh ?? obj.en ?? "";
  };
  const esc = (s) =>
    String(s ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");

  const ICONS = {
    panel: `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="18" height="18" rx="3"/><line x1="9" y1="3" x2="9" y2="21"/></svg>`,
    plus: `<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><line x1="12" y1="5" x2="12" y2="19"/><line x1="5" y1="12" x2="19" y2="12"/></svg>`,
    chat: `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M21 11.5a8.38 8.38 0 0 1-8.5 8.5 8.5 8.5 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 8.5-8.5 8.38 8.38 0 0 1 8.5 8.5z"/></svg>`,
    folder: `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/></svg>`,
    search: `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="7"/><line x1="21" y1="21" x2="16.65" y2="16.65"/></svg>`,
    live: `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="2"/><path d="M16.24 7.76a6 6 0 0 1 0 8.49m-8.48-.01a6 6 0 0 1 0-8.49m11.31-2.82a10 10 0 0 1 0 14.14m-14.14 0a10 10 0 0 1 0-14.14"/></svg>`,
    settings: `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9c.26.604.852.997 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/></svg>`,
    video: `<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><rect x="2" y="5" width="14" height="14" rx="2.5"/><path d="m16 10 6-3v10l-6-3Z"/></svg>`,
    send: `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.1" stroke-linecap="round" stroke-linejoin="round"><line x1="12" y1="19" x2="12" y2="5"/><polyline points="5 12 12 5 19 12"/></svg>`,
    play: `<svg width="12" height="12" viewBox="0 0 24 24" fill="currentColor"><polygon points="6 4 20 12 6 20 6 4"/></svg>`,
    pause: `<svg width="12" height="12" viewBox="0 0 24 24" fill="currentColor"><rect x="6" y="4" width="4" height="16"/><rect x="14" y="4" width="4" height="16"/></svg>`,
    grid: `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><rect x="14" y="14" width="7" height="7" rx="1.5"/></svg>`,
    clock: `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><polyline points="12 7 12 12 15.5 14"/></svg>`,
    doc: `<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="8" y1="13" x2="16" y2="13"/><line x1="8" y1="17" x2="13" y2="17"/></svg>`,
    download: `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4"/><polyline points="7 10 12 15 17 10"/><line x1="12" y1="15" x2="12" y2="3"/></svg>`,
    spark: `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9L12 3z"/></svg>`,
    chev: `<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="6 9 12 15 18 9"/></svg>`,
    x: `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/></svg>`,
    layers: `<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><polygon points="12 2 2 7 12 12 22 7 12 2"/><polyline points="2 17 12 22 22 17"/><polyline points="2 12 12 17 22 12"/></svg>`,
    cpu: `<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><rect x="6" y="6" width="12" height="12" rx="2"/><path d="M9 1v3m6-3v3M9 20v3m6-3v3M1 9h3m-3 6h3m16-6h3m-3 6h3"/></svg>`,
  };

  const getCase = (id) => DATA.cases.find((c) => c.id === id) || null;
  const getClip = (id) => DATA.libraryClips.find((c) => c.id === id) || null;

  function showToast(msg) {
    const el = document.getElementById("toast");
    if (!el) return;
    el.textContent = msg;
    el.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove("show"), 2600);
  }

  function stopPlay() {
    state.playing = false;
    clearInterval(playTimer);
    playTimer = null;
  }

  function openCase(caseId, { camId = null, findingId = null } = {}) {
    stopPlay();
    let target = getCase(caseId);
    if (!target) return;
    if (target.redirectTo) target = getCase(target.redirectTo);
    state.view = "console";
    state.activeCaseId = target.id;
    state.stageOpen = true;
    state.gridMode = false;
    state.agentFilter = "all";
    const firstCam = target.cameras[0];
    state.activeCamId = camId && target.cameras.some((c) => c.id === camId) ? camId : firstCam?.id || null;
    const targetFinding =
      (findingId && target.findings?.find((f) => f.id === findingId)) ||
      target.findings?.find((f) => f.camId === state.activeCamId) ||
      target.findings?.[0] ||
      null;
    state.activeFindingId = targetFinding ? targetFinding.id : null;
    const pin = target.cameras
      .find((c) => c.id === state.activeCamId)
      ?.pins?.find((p) => p.id === state.activeFindingId);
    state.playPct = pin ? pin.pct : 24;
    render();
  }

  function openIdleConsole(clipIds = null) {
    stopPlay();
    state.view = "console";
    state.activeCaseId = null;
    state.attachMenuOpen = false;
    if (Array.isArray(clipIds)) state.attachedClipIds = [...clipIds];
    render();
    setTimeout(() => document.getElementById("idleInput")?.focus(), 40);
  }

  function fmtStatusPill(status) {
    const map = {
      confirmed: ["ok", t("evConfirmed")],
      suspected: ["warn", t("evSuspected")],
      unreviewed: ["muted", t("evUnreviewed")],
      candidate: ["purple", t("evCandidate")],
      rejected: ["bad", t("evRejected")],
      partial: ["warn", t("statusPartial")],
      running: ["blue", t("statusRunning")],
      done: ["ok", t("statusDone")],
      legacy: ["muted", t("statusLegacy")],
    };
    const [cls, label] = map[status] || ["muted", status];
    return `<span class="pill ${cls}">${esc(label)}</span>`;
  }

  function scopePill(c) {
    if (c.scale === "legacy") return `<span class="pill muted">${esc(t("scopeLegacy"))}</span>`;
    if (c.scale === "multi-swarm") return `<span class="pill purple">${esc(t("scopeMultiSwarm", { n: c.cameras.length }))}</span>`;
    if (c.scale === "multi-single") return `<span class="pill blue">${esc(t("scopeMultiSingle", { n: c.cameras.length }))}</span>`;
    return `<span class="pill muted">${esc(t("scopeSingle"))}</span>`;
  }

  /* --------------------------------------------------------------------------
     Render Left Rail (Minimal 4-Item Nav + Recent)
     -------------------------------------------------------------------------- */
  function renderRail() {
    const navItems = [
      { id: "console", icon: "chat", label: t("navConsole") },
      { id: "cases", icon: "folder", label: t("navCases"), meta: String(DATA.cases.length) },
      { id: "library", icon: "search", label: t("navLibrary"), meta: String(DATA.libraryClips.length) },
      { id: "live", icon: "live", label: t("navLive"), meta: t("navLiveTag") },
    ];

    const recentHtml = DATA.cases.slice(0, 4)
      .map((c) => {
        const isActive = state.view === "console" && state.activeCaseId === c.id;
        const dotCls =
          c.id === "case-swarm-station" && !state.swarmBCompleted
            ? "live"
            : c.status === "done" || (c.id === "case-swarm-station" && state.swarmBCompleted)
              ? "ok"
              : c.status === "partial"
                ? "warn"
                : "muted";
        const kindTag =
          c.scale === "multi-swarm"
            ? `<span class="recent-kind swarm">${c.cameras.length}×30m</span>`
            : c.scale === "multi-single"
              ? `<span class="recent-kind multi">${c.cameras.length} ${state.lang === "zh" ? "路" : "cams"}</span>`
              : `<span class="recent-kind">1 ${state.lang === "zh" ? "路" : "cam"}</span>`;
        return `
          <button class="recent-item ${isActive ? "active" : ""}" data-open-case="${esc(c.id)}">
            <div class="recent-row">
              <span class="recent-dot ${dotCls}"></span>
              <span class="recent-title">${esc(loc(c.title))}</span>
            </div>
            <div class="recent-sub">${kindTag}<span>${esc(loc(c.updated))}</span></div>
          </button>`;
      })
      .join("");

    return `
      <aside class="rail">
        <div class="rail-top">
          <button class="brand" data-action="go-idle" title="${esc(t("brand"))}">
            <img src="assets/logo.png" alt="${esc(t("brand"))}" onerror="this.style.display='none';this.nextElementSibling.style.display='inline'">
            <span class="brand-fallback" style="display:none">${esc(t("brand"))}</span>
          </button>
          <button class="icon-btn" data-action="toggle-rail" title="Toggle sidebar">${ICONS.panel}</button>
        </div>

        <button class="new-btn" data-action="go-idle">${ICONS.plus}<span>${esc(t("newAnalysis"))}</span></button>

        <nav class="rail-nav">
          ${navItems
            .map(
              (n) => `
            <button class="nav-item ${state.view === n.id ? "active" : ""}" data-nav="${n.id}">
              ${ICONS[n.icon]}<span>${esc(n.label)}</span>
              ${n.meta ? `<span class="nav-meta">${esc(n.meta)}</span>` : ""}
            </button>`
            )
            .join("")}
        </nav>

        <div class="rail-sep"></div>

        <div class="rail-label"><span>${esc(t("recentLabel"))}</span></div>
        <div class="recent-list">${recentHtml}</div>

        <div class="rail-foot">
          <button class="nav-item ${state.view === "settings" ? "active" : ""}" data-nav="settings">
            ${ICONS.settings}<span>${esc(t("navSettings"))}</span>
          </button>
          <div class="rail-user">
            <div class="avatar">J</div>
            <div class="rail-user-meta">
              <div class="rail-user-name">James · Panoptes</div>
              <div class="rail-user-sub">${esc(t("userRole"))}</div>
            </div>
          </div>
        </div>
      </aside>`;
  }

  /* --------------------------------------------------------------------------
     Render Topbar (Whisper-quiet on Idle; Contextual during Active Case)
     -------------------------------------------------------------------------- */
  function renderTopbar() {
    const activeCase = state.view === "console" && state.activeCaseId ? getCase(state.activeCaseId) : null;
    const isQuiet = state.view === "console" && !activeCase;

    let ctxHtml = "";
    if (activeCase) {
      const liveStatus =
        activeCase.id === "case-swarm-station" && state.swarmBCompleted ? "done" : activeCase.status;
      ctxHtml = `
        <span class="topbar-title">${esc(loc(activeCase.title))}</span>
        ${scopePill(activeCase)}
        ${fmtStatusPill(liveStatus)}
      `;
    }

    return `
      <header class="topbar ${isQuiet ? "quiet" : ""}">
        ${
          state.railCollapsed
            ? `<button class="icon-btn" data-action="toggle-rail" title="Open sidebar">${ICONS.panel}</button>`
            : ""
        }
        <div class="topbar-ctx">${ctxHtml}</div>
        <div class="topbar-actions">
          ${
            activeCase
              ? `<button class="btn sm ${state.stageOpen ? "soft" : ""}" data-action="toggle-stage">
                  ${ICONS.layers}<span>${esc(state.stageOpen ? t("toggleStageHide") : t("toggleStageShow"))}</span>
                </button>`
              : ""
          }
          <span class="pill muted">${esc(t("protoBadge"))}</span>
          <button class="btn sm quiet" data-action="open-guide">${ICONS.spark}<span>${esc(t("designGuideBtn"))}</span></button>
          <button class="btn sm" data-action="toggle-lang">${esc(t("langToggle"))}</button>
        </div>
      </header>`;
  }

  /* --------------------------------------------------------------------------
     VIEW 1A: Minimal Console Idle (Video Agent Claude Code)
     -------------------------------------------------------------------------- */
  function renderConsoleIdle() {
    const attached = state.attachedClipIds.map(getClip).filter(Boolean);
    const effortHint =
      state.effort === "medium"
        ? t("effortHintMedium")
        : state.effort === "max"
          ? t("effortHintMax")
          : t("effortHintHigh");

    const attachStripHtml = attached.length
      ? `
      <div class="attach-strip">
        ${attached
          .map(
            (clip) => `
          <div class="attach-chip">
            <img class="attach-thumb" src="${esc(clip.img)}" alt="">
            <div class="attach-info">
              <div class="attach-name">${esc(loc(clip.name))}</div>
              <div class="attach-meta tnum">${esc(clip.dur)}</div>
            </div>
            <button class="attach-rm" data-rm-attach="${esc(clip.id)}" title="Remove">${ICONS.x}</button>
          </div>`
          )
          .join("")}
        ${
          attached.length >= 2
            ? `<button class="attach-region-pill" data-action="open-calib">${ICONS.clock}<span>${esc(t("regionCalibPill"))} (${attached.length})</span></button>`
            : ""
        }
      </div>`
      : "";

    return `
      <div class="idle-stage">
        <div class="idle-wrap">
          <div class="idle-hero">
            <div class="idle-mascot"><img src="assets/mascot.png" alt="${esc(t("brand"))}"></div>
            <div>
              <h1>${esc(t("idleTitle"))}</h1>
              <p>${esc(t("idleSub"))}</p>
            </div>
          </div>

          <div class="composer">
            ${attachStripHtml}
            <textarea id="idleInput" rows="2" placeholder="${esc(t("idlePh"))}"></textarea>
            <div class="composer-bar">
              <div class="attach-menu-wrap">
                <button type="button" class="attach-trigger" data-action="toggle-attach-menu">
                  ${ICONS.video}<span>${esc(t("addVideo"))}</span>
                </button>
                <div class="popover ${state.attachMenuOpen ? "open" : ""}" id="attachPopover">
                  <div class="pop-head">${esc(t("addVideo"))}</div>
                  <button class="pop-item" data-preset-attach="single">
                    ${ICONS.video}
                    <div><div class="pop-item-t">${esc(t("addVideoSingle"))}</div><div class="pop-item-s">${esc(t("addVideoSingleSub"))}</div></div>
                  </button>
                  <button class="pop-item" data-preset-attach="multi3">
                    ${ICONS.layers}
                    <div><div class="pop-item-t">${esc(t("addVideoMulti3"))}</div><div class="pop-item-s">${esc(t("addVideoMulti3Sub"))}</div></div>
                  </button>
                  <button class="pop-item" data-preset-attach="multi4">
                    ${ICONS.spark}
                    <div><div class="pop-item-t">${esc(t("addVideoMulti4"))}</div><div class="pop-item-s">${esc(t("addVideoMulti4Sub"))}</div></div>
                  </button>
                  <div class="pop-sep"></div>
                  <button class="pop-item" data-nav="library">
                    ${ICONS.search}
                    <div><div class="pop-item-t">${esc(t("addVideoPickLib"))}</div><div class="pop-item-s">${esc(t("addVideoPickLibSub"))}</div></div>
                  </button>
                </div>
              </div>

              <div class="seg" role="group" aria-label="${esc(t("effortLabel"))}">
                <button type="button" class="${state.effort === "medium" ? "on" : ""}" data-effort="medium">${esc(t("effortMedium"))}</button>
                <button type="button" class="${state.effort === "high" ? "on" : ""}" data-effort="high">${esc(t("effortHigh"))}</button>
                <button type="button" class="${state.effort === "max" ? "on" : ""}" data-effort="max">${esc(t("effortMax"))}</button>
              </div>

              <div class="composer-spacer"></div>

              <label class="model-pill">
                ${ICONS.cpu}
                <select id="modelSel">
                  <option value="dual" ${state.model === "dual" ? "selected" : ""}>${esc(t("modelDual"))}</option>
                  <option value="fast" ${state.model === "fast" ? "selected" : ""}>${esc(t("modelFast"))}</option>
                </select>
              </label>

              <button type="button" class="send-btn" data-action="send-idle" title="Send">${ICONS.send}</button>
            </div>
          </div>

          <div class="idle-hint">
            <span>${esc(effortHint)}</span>
            <span>${esc(t("idleShortcut"))}</span>
          </div>

          <div class="quick-scales">
            <div class="quick-scales-label">${esc(t("quickScalesLabel"))}</div>
            <div class="scale-row">
              <button class="scale-card" data-open-case="case-single-traffic">
                <div class="scale-card-top">
                  <span class="pill muted">${esc(t("scale1Tag"))}</span>
                </div>
                <div class="scale-card-title">${esc(t("scale1Title"))}</div>
                <div class="scale-card-desc">${esc(t("scale1Desc"))}</div>
              </button>
              <button class="scale-card" data-open-case="case-multi-single">
                <div class="scale-card-top">
                  <span class="pill blue">${esc(t("scale2Tag"))}</span>
                </div>
                <div class="scale-card-title">${esc(t("scale2Title"))}</div>
                <div class="scale-card-desc">${esc(t("scale2Desc"))}</div>
              </button>
              <button class="scale-card" data-open-case="case-swarm-station">
                <div class="scale-card-top">
                  <span class="pill purple">${esc(t("scale3Tag"))}</span>
                </div>
                <div class="scale-card-title">${esc(t("scale3Title"))}</div>
                <div class="scale-card-desc">${esc(t("scale3Desc"))}</div>
              </button>
            </div>
          </div>

          <div class="idle-foot">${esc(t("idleFoot"))}</div>
        </div>
      </div>`;
  }

  /* --------------------------------------------------------------------------
     VIEW 1B: Active Investigation Split Workspace (Chat Left + Stage Right)
     -------------------------------------------------------------------------- */
  function renderActiveWorkspace(c) {
    const isSwarm = c.scale === "multi-swarm";
    const isMulti = c.cameras.length > 1;
    const extras = state.extraTurns[c.id] || [];
    const simDone = isSwarm && state.swarmBCompleted;

    // Effective coverage (improves if follow-up ran on single traffic)
    const cov =
      c.id === "case-single-traffic" && extras.length > 0
        ? { fine: 76, sampled: 24, unseen: 0, gapText: { zh: "全片已覆盖", en: "Full clip covered" } }
        : c.coverage;

    // Multi-Agent Team Orchestration Card (only in Multi-Agent mode)
    let teamCardHtml = "";
    if (isSwarm && c.subagents) {
      const doneCount = c.subagents.filter((a) => a.state !== "running" || simDone).length;
      teamCardHtml = `
        <div class="team-card">
          <div class="team-head">
            ${ICONS.spark}
            <span class="team-head-title">${state.lang === "zh" ? "多 Agent 区域协同" : "Multi-Agent Regional Team"}</span>
            <span class="pill purple">${state.lang === "zh" ? "055 架构形态" : "Spec 055"}</span>
            <span class="team-head-meta tnum">${doneCount}/${c.subagents.length} ${state.lang === "zh" ? "路已完成" : "complete"}</span>
          </div>
          <div class="team-rows">
            ${c.subagents
              .map((ag) => {
                const doneNow = ag.state !== "running" || simDone;
                const dotCls = !doneNow ? "running" : ag.state === "warn" ? "warn" : "done";
                const desc = ag.id === "agB" && simDone ? loc(ag.doneDesc) : loc(ag.desc);
                const covTxt = ag.id === "agB" && simDone ? "100%" : ag.cov;
                const focused = state.activeCamId === ag.camId;
                return `
                  <button class="team-row ${focused ? "focused" : ""}" data-focus-subagent="${esc(ag.id)}" data-cam="${esc(ag.camId)}">
                    <span class="team-row-dot ${dotCls}"></span>
                    <div class="team-row-main">
                      <div class="team-row-top">
                        <span class="team-row-name">${esc(loc(ag.name))}</span>
                        <span class="pill muted">${esc(loc(ag.role))}</span>
                      </div>
                      <div class="team-row-desc">${esc(desc)}</div>
                    </div>
                    <span class="team-row-cov">${esc(covTxt)}</span>
                  </button>`;
              })
              .join("")}
          </div>
          <div class="handoff-bar">
            <span>${ICONS.layers}${esc(loc(simDone ? c.handoff.done : c.handoff.active))}</span>
            ${
              !simDone
                ? `<button class="btn sm primary" data-action="simulate-swarm-b">${esc(t("simulateComplete"))}</button>`
                : ""
            }
          </div>
        </div>`;
    }

    // Collapsible Thinking Card
    const thinkSteps = c.steps || [];
    const thinkHtml = `
      <details class="think-card">
        <summary>
          <span class="recent-dot ${isSwarm && !simDone ? "live" : "ok"}"></span>
          <span>${esc(t("thinkSummary", { steps: thinkSteps.length, dur: c.durationWall }))}</span>
          <span style="margin-left:auto;color:var(--faint);display:inline-flex;">${ICONS.chev}</span>
        </summary>
        <div class="think-body">
          ${thinkSteps
            .map((st) => {
              const runState = st.agent === "agB" && simDone ? "done" : st.state;
              return `
                <div class="think-step">
                  <span class="think-step-dot ${runState === "run" ? "run" : ""}"></span>
                  <span><strong>${esc(loc(st.name))}</strong> — ${esc(loc(st.detail))}</span>
                  <span class="think-step-time tnum">${esc(st.time)}</span>
                </div>`;
            })
            .join("")}
        </div>
      </details>`;

    // Findings rows
    const findingsHtml = (c.findings || [])
      .map((f) => {
        const effStatus = f.statusAfterSim && simDone ? f.statusAfterSim : f.status;
        const effDesc = f.descAfterSim && simDone ? f.descAfterSim : f.desc;
        const effCorr = f.corroboratedAfterSim && simDone ? f.corroboratedAfterSim : f.corroborated;
        return `
          <div class="finding-row">
            <div class="finding-body">
              <div class="finding-head">
                <button class="time-chip" data-seek-finding="${esc(f.id)}" data-cam="${esc(f.camId)}">${esc(f.timeStr)}</button>
                <span class="finding-title">${esc(loc(f.title))}</span>
                ${fmtStatusPill(effStatus)}
                ${effCorr ? `<span class="pill blue">${esc(loc(effCorr))}</span>` : ""}
              </div>
              <div class="finding-desc">${esc(loc(effDesc))}</div>
              ${f.conflict ? `<div class="finding-conflict">${esc(loc(f.conflict))}</div>` : ""}
            </div>
          </div>`;
      })
      .join("");

    // Inline Keyframes (up to 3)
    const kfHtml = (c.findings || []).length
      ? `
      <div class="kf-strip">
        ${c.findings
          .slice(0, 3)
          .map(
            (f) => `
          <button class="kf-card ${state.activeFindingId === f.id ? "active" : ""}" data-seek-finding="${esc(f.id)}" data-cam="${esc(f.camId)}">
            <img src="${esc(f.img)}" alt="">
            <div class="kf-glass">
              <span class="tnum">${esc(f.timeStr)}</span>
              <small>${esc(f.status === "candidate" ? (state.lang === "zh" ? "候选" : "Cand.") : f.status === "confirmed" ? (state.lang === "zh" ? "确认" : "Conf.") : state.lang === "zh" ? "疑似" : "Susp.")}</small>
            </div>
          </button>`
          )
          .join("")}
      </div>`
      : "";

    // Coverage Bar + Honest Limitations
    const covHtml = `
      <div class="cov-block">
        <div class="cov-track">
          <div class="cov-seg-fine" style="width:${cov.fine}%"></div>
          <div class="cov-seg-idx" style="width:${cov.sampled}%"></div>
        </div>
        <div class="cov-meta">
          <div class="cov-legend tnum">
            <span><i class="cov-dot" style="background:var(--brand)"></i>${esc(t("covFine"))} ${cov.fine}%</span>
            <span><i class="cov-dot" style="background:#93B8FD"></i>${esc(t("covSampled"))} ${cov.sampled}%</span>
            ${cov.unseen > 0 ? `<span><i class="cov-dot" style="background:#D0D5DD"></i>${esc(t("covUnseen"))} ${cov.unseen}%</span>` : ""}
          </div>
          ${
            cov.unseen > 0
              ? `<button class="cov-action" data-action="run-gap-followup">${esc(t("covFillAction"))}</button>`
              : ""
          }
        </div>
        ${
          c.scale === "multi-single"
            ? `<div class="honest-note">${esc(t("appearanceNotice"))}</div>`
            : isSwarm
              ? `<div class="honest-note">${state.lang === "zh" ? "进站大厅 D 缺失拍摄时间，已按独立时基（±60s）单独评估；占用人数为估计值，非精确刷卡人数。" : "Concourse D lacks capture timestamps and stays on local timebase (±60s); occupancy values are visual estimates."}</div>`
              : ""
        }
      </div>`;

    // Extra Follow-up Turns
    const extraTurnsHtml = extras
      .map(
        (turn) => `
      <div class="msg-user"><div class="user-bubble">${esc(turn.prompt)}</div></div>
      <div class="msg-agent">
        <div class="answer-card">
          <div class="ans-headline">${turn.headline}</div>
          <p class="ans-lead">${esc(turn.detail)}</p>
        </div>
      </div>`
      )
      .join("");

    const pendingHtml = state.pendingFollowup
      ? `
      <div class="msg-agent">
        <div class="think-card"><summary><span class="recent-dot live"></span><span>${esc(t("thinkRunning"))}</span></summary></div>
      </div>`
      : "";

    const headlineHtml = simDone && c.headlineDone ? loc(c.headlineDone) : loc(c.headline);

    return `
      <div class="split-view ${state.stageOpen ? "" : "stage-hidden"}">
        <!-- LEFT: Clean Conversation Stream -->
        <section class="chat-pane">
          <div class="chat-scroll" id="chatScroll">
            <div class="chat-inner">
              <!-- User Message -->
              <div class="msg-user">
                <div class="user-videos">
                  ${c.cameras
                    .map(
                      (cam) => `
                    <button class="user-vid-chip" data-select-cam="${esc(cam.id)}">
                      <img src="${esc(cam.img)}" alt="">
                      <span>${esc(loc(cam.label))}</span>
                      <small class="tnum">${esc(cam.durStr)}</small>
                    </button>`
                    )
                    .join("")}
                </div>
                <div class="user-bubble">${esc(loc(c.prompt))}</div>
              </div>

              <!-- Agent Response -->
              <div class="msg-agent">
                ${teamCardHtml}
                ${thinkHtml}

                <div class="answer-card">
                  <div class="ans-top">
                    ${fmtStatusPill(simDone ? "done" : c.status)}
                    <span class="pill muted">${esc(t("effortLabel"))}: ${esc(c.effort.toUpperCase())}</span>
                    ${isMulti ? `<button class="btn sm quiet" style="margin-left:auto;height:24px;font-size:11.5px;" data-action="open-calib">${ICONS.clock}<span>${esc(t("calibBtn"))}</span></button>` : ""}
                  </div>
                  <div class="ans-headline">${headlineHtml}</div>
                  <p class="ans-lead">${esc(loc(c.lead))}</p>
                  <div class="finding-list">${findingsHtml}</div>
                  ${kfHtml}
                  ${covHtml}
                  <div class="deliv-bar">
                    <button class="btn sm soft" data-open-report="${esc(c.id)}">${ICONS.doc}<span>${esc(t("openReport"))}</span></button>
                    <button class="btn sm" data-action="toast-export">${ICONS.video}<span>${esc(t("downloadHud"))}</span></button>
                    <button class="btn sm" data-action="toast-export">${ICONS.download}<span>${esc(t("downloadZip"))}</span></button>
                  </div>
                </div>

                <div class="ans-foot-meta tnum">
                  <span>${esc(c.costAudit?.models || "")}</span>
                  <span>·</span>
                  <span>${esc(c.durationWall)}</span>
                </div>
              </div>

              ${extraTurnsHtml}
              ${pendingHtml}
            </div>
          </div>

          <!-- Sticky Follow-up Composer -->
          <div class="chat-composer-wrap">
            <div class="chat-composer-inner">
              <div class="chat-composer">
                <textarea id="followupInput" rows="1" placeholder="${esc(t("followupPh"))}"></textarea>
                <div class="composer-bar" style="margin-top:6px;">
                  <span class="context-tag">${ICONS.video}<span>${esc(t("contextInherited", { n: c.cameras.length }))}</span></span>
                  <div class="composer-spacer"></div>
                  <div class="seg">
                    <button type="button" class="${state.effort === "medium" ? "on" : ""}" data-effort="medium">${esc(t("effortMedium"))}</button>
                    <button type="button" class="${state.effort === "high" ? "on" : ""}" data-effort="high">${esc(t("effortHigh"))}</button>
                    <button type="button" class="${state.effort === "max" ? "on" : ""}" data-effort="max">${esc(t("effortMax"))}</button>
                  </div>
                  <button type="button" class="send-btn" data-action="send-followup">${ICONS.send}</button>
                </div>
              </div>
            </div>
          </div>
        </section>

        <!-- RIGHT: On-Demand Video & Evidence Stage -->
        ${renderEvidenceStage(c)}
      </div>`;
  }

  function renderEvidenceStage(c) {
    const isMulti = c.cameras.length > 1;
    const isSwarm = c.scale === "multi-swarm";
    const simDone = isSwarm && state.swarmBCompleted;
    const activeCam = c.cameras.find((cam) => cam.id === state.activeCamId) || c.cameras[0];
    const activeFinding =
      c.findings?.find((f) => f.id === state.activeFindingId) ||
      c.findings?.find((f) => f.camId === activeCam.id) ||
      c.findings?.[0];

    const stageImg =
      activeFinding && activeFinding.camId === activeCam.id ? activeFinding.img : activeCam.img;

    // SVG AR HUD Boxes
    let hudSvg = "";
    let hudBadge = "";
    if (state.hudOn && activeFinding && activeFinding.camId === activeCam.id && activeFinding.hud) {
      hudSvg = `
        <svg class="hud-svg" viewBox="0 0 100 100" preserveAspectRatio="none">
          ${activeFinding.hud.boxes
            .map(
              (b) => `
            <rect x="${b.x}" y="${b.y}" width="${b.w}" height="${b.h}" rx="1.2"
              fill="${b.color}" fill-opacity="0.10" stroke="${b.color}" stroke-width="0.65" />`
            )
            .join("")}
        </svg>`;
      if (activeFinding.hud.badge) {
        hudBadge = `<div class="glass-badge glass-tr ${activeFinding.hud.badge.tone || ""}">${esc(loc(activeFinding.hud.badge))}</div>`;
      }
    }

    // Timecode readout
    const curSec =
      !state.playing && activeFinding && activeFinding.camId === activeCam.id && activeFinding.t != null
        ? activeFinding.t
        : ((activeCam.durS || 60) * state.playPct) / 100;
    const mm = String(Math.floor(curSec / 60)).padStart(2, "0");
    const ss = curSec < 60 && curSec % 1 !== 0 ? (curSec % 60).toFixed(2).padStart(5, "0") : String(Math.floor(curSec % 60)).padStart(2, "0");
    const curStr = `${mm}:${ss}`;

    // Video Viewport (Single or Multi-cam Grid)
    const viewportHtml =
      state.gridMode && isMulti
        ? `
      <div class="player-grid">
        ${c.cameras
          .map(
            (cam) => `
          <button class="grid-tile ${cam.id === activeCam.id ? "on" : ""}" data-select-cam="${esc(cam.id)}">
            <img src="${esc(cam.img)}" alt="">
            <span class="grid-tile-chip">${esc(loc(cam.label))}</span>
            <span class="grid-tile-status">${esc(loc(cam.clockLabel))}</span>
          </button>`
          )
          .join("")}
      </div>`
        : `
      <div class="player-viewport">
        <img src="${esc(stageImg)}" alt="">
        ${hudSvg}
        <div class="glass-badge glass-tl">${esc(loc(activeCam.label))} · <span class="tnum">${esc(curStr)}</span></div>
        ${hudBadge}
        <div class="glass-controls">
          <button class="play-btn" data-action="toggle-play" aria-label="Play/Pause">${state.playing ? ICONS.pause : ICONS.play}</button>
          <div class="scrub-wrap">
            <div class="scrub-track" id="scrubTrack">
              <div class="scrub-fill" style="width:${state.playPct}%"></div>
            </div>
            <span class="scrub-time tnum">${esc(curStr)} / ${esc(activeCam.durStr)}</span>
          </div>
        </div>
      </div>`;

    // Synchronized Multi-Track / Single-Track Timeline
    const timelineHtml = `
      <div class="timeline-box">
        <div class="tl-head">
          <span>${esc(isMulti ? t("timelineTitleMulti") : t("timelineTitleSingle"))}</span>
          ${isMulti ? `<button class="cov-action" data-action="open-calib">${esc(t("calibBtn"))}</button>` : ""}
        </div>
        <div class="tl-tracks">
          ${c.cameras
            .map((cam) => {
              const isUnknown = cam.clockStatus === "unknown";
              return `
                <div class="tl-track-row">
                  <div class="tl-cam-meta" data-select-cam="${esc(cam.id)}">
                    <span class="tl-cam-name" style="${cam.id === activeCam.id ? "color:var(--brand)" : ""}">${esc(loc(cam.label))}</span>
                    <span class="tl-cam-clk ${isUnknown ? "warn" : ""}">${esc(loc(cam.clockLabel))}</span>
                  </div>
                  <div class="tl-bar" style="${isUnknown ? "background: repeating-linear-gradient(45deg, #ECEFF3, #ECEFF3 6px, #F6F7F9 6px, #F6F7F9 12px);" : ""}">
                    ${(cam.covBands || [])
                      .map((b) => `<div class="tl-cov ${b.type}" style="left:${b.left}%;width:${b.width}%"></div>`)
                      .join("")}
                    ${(cam.pins || [])
                      .map((p) => {
                        const pinKind = p.id === "s2b" && simDone ? "confirmed" : p.kind;
                        const pinLabel = p.id === "s2b" && simDone ? (state.lang === "zh" ? "14:16 确认" : "14:16 Conf.") : loc(p.label);
                        const targetFid = p.id.replace(/b$/, "");
                        const selected = state.activeFindingId === targetFid && state.activeCamId === cam.id;
                        return `<button class="tl-pin ${pinKind} ${selected ? "selected" : ""}" style="left:${p.pct}%" data-seek-finding="${esc(targetFid)}" data-cam="${esc(cam.id)}">${esc(pinLabel)}</button>`;
                      })
                      .join("")}
                  </div>
                </div>`;
            })
            .join("")}
        </div>
        ${
          c.scale === "multi-single"
            ? `<div class="tl-link-note"><span>${state.lang === "zh" ? "跨路外观候选：机位 B (05.2s) ↔ 机位 A (04.3s) · cos 0.87（非身份确认）" : "Appearance candidate: Cam B (05.2s) ↔ Cam A (04.3s) · cos 0.87 (not ID)"}</span></div>`
            : ""
        }
      </div>`;

    // Inspector Body (3 Clean Tabs)
    let inspBodyHtml = "";
    if (state.inspTab === "evidence") {
      const pairHtml = c.crossCandidate
        ? `
        <div class="pair-card">
          <div class="ev-title-row">
            <span class="ev-title">${esc(loc(c.crossCandidate.title))}</span>
            <span class="pill purple tnum">${esc(c.crossCandidate.score)}</span>
          </div>
          <div class="pair-thumbs">
            <div class="pair-thumb-box"><img src="${esc(c.crossCandidate.fromImg)}" alt=""><span class="pair-thumb-cap">${esc(loc(c.crossCandidate.fromLabel))}</span></div>
            <div class="pair-arrow">↔<br>${state.lang === "zh" ? "候选" : "Cand."}</div>
            <div class="pair-thumb-box"><img src="${esc(c.crossCandidate.toImg)}" alt=""><span class="pair-thumb-cap">${esc(loc(c.crossCandidate.toLabel))}</span></div>
          </div>
          <div class="ev-meas">${esc(loc(c.crossCandidate.note))}</div>
        </div>`
        : "";

      inspBodyHtml = `
        ${pairHtml}
        ${(c.findings || [])
          .map((f) => {
            const effStatus = f.statusAfterSim && simDone ? f.statusAfterSim : f.status;
            return `
              <div class="ev-item ${state.activeFindingId === f.id ? "active" : ""}" data-seek-finding="${esc(f.id)}" data-cam="${esc(f.camId)}">
                <img class="ev-thumb" src="${esc(f.img)}" alt="">
                <div class="ev-info">
                  <div class="ev-title-row">
                    <span class="ev-title">${esc(loc(f.title))}</span>
                    ${fmtStatusPill(effStatus)}
                  </div>
                  <div class="ev-quote">${esc(loc(f.quote))}</div>
                  <div class="ev-meas tnum">${esc(loc(f.measurement))}</div>
                </div>
              </div>`;
          })
          .join("")}`;
    } else if (state.inspTab === "process") {
      const stepsFiltered = (c.steps || []).filter(
        (s) => !isSwarm || state.agentFilter === "all" || s.agent === state.agentFilter
      );
      const agentFiltersHtml = isSwarm
        ? `
        <div class="cam-pills">
          <button class="cam-pill ${state.agentFilter === "all" ? "on" : ""}" data-agent-filter="all">${esc(t("allAgents"))}</button>
          <button class="cam-pill ${state.agentFilter === "lead" ? "on" : ""}" data-agent-filter="lead">${esc(t("coordinator"))}</button>
          ${c.subagents
            .map(
              (ag) =>
                `<button class="cam-pill ${state.agentFilter === ag.id ? "on" : ""}" data-agent-filter="${esc(ag.id)}">${esc(loc(ag.name).replace("专员", "").replace(" Agent", ""))}</button>`
            )
            .join("")}
        </div>`
        : `<span style="font-size:11.5px;color:var(--ink-3);">${state.lang === "zh" ? "单一执行循环 · 计划与执行分离" : "Single loop · Planned vs Executed"}</span>`;

      inspBodyHtml = `
        <div class="trace-filter-row">
          ${agentFiltersHtml}
          <label class="toggle-inline">
            <input type="checkbox" id="auditToggle" ${state.auditMode ? "checked" : ""}>
            <span>${esc(t("auditMode"))}</span>
          </label>
        </div>
        ${
          state.auditMode && c.costAudit
            ? `
          <div class="audit-box mono">
            <div><strong>Run:</strong> ${esc(c.costAudit.runId)} · ${esc(t("auditHint"))}</div>
            <div><strong>LLM:</strong> ${esc(c.costAudit.modelCalls)}</div>
            <div><strong>Local:</strong> ${esc(c.costAudit.localCpu)}</div>
          </div>`
            : ""
        }
        <div class="step-list">
          ${stepsFiltered
            .map((st) => {
              const effState = st.agent === "agB" && simDone ? "done" : st.state;
              return `
                <div class="step-item">
                  <div class="step-line"><span class="step-dot ${effState}"></span></div>
                  <div class="step-main">
                    <div class="step-head">
                      <span class="step-name">${esc(loc(st.name))}</span>
                      ${effState === "planned" ? `<span class="pill muted">${state.lang === "zh" ? "未执行" : "Planned"}</span>` : ""}
                      <span class="think-step-time tnum">${esc(effState === "done" && st.time === "LIVE" ? "14:33:02" : st.time)}</span>
                    </div>
                    <div class="step-detail">${esc(loc(st.detail))}</div>
                    ${state.auditMode && st.trace ? `<div class="step-detail mono" style="color:var(--brand);margin-top:3px;">${esc(st.trace)}</div>` : ""}
                  </div>
                </div>`;
            })
            .join("")}
        </div>`;
    } else {
      inspBodyHtml = `
        <div class="deliv-row">
          <div class="deliv-ico">${ICONS.doc}</div>
          <div class="deliv-info">
            <div class="deliv-name">${esc(loc(c.report?.title || c.title))}</div>
            <div class="deliv-sub">${esc(c.report?.version || "v1")} · zh + en</div>
          </div>
          <button class="btn sm soft" data-open-report="${esc(c.id)}">${esc(t("readReport"))}</button>
        </div>
        <div class="deliv-row">
          <div class="deliv-ico">${ICONS.video}</div>
          <div class="deliv-info">
            <div class="deliv-name">${esc(t("downloadHud"))}</div>
            <div class="deliv-sub">MP4 · BBOX + ${state.lang === "zh" ? "覆盖标注" : "Coverage overlay"}</div>
          </div>
          <button class="btn sm" data-action="toast-export">${esc(t("downloadZip").replace("证据包", "下载").replace("Evidence pack", "Download"))}</button>
        </div>
        <div class="deliv-row">
          <div class="deliv-ico">${ICONS.download}</div>
          <div class="deliv-info">
            <div class="deliv-name">${esc(t("downloadZip"))}</div>
            <div class="deliv-sub">${state.lang === "zh" ? "关键证据帧 + 测量 JSON + 041 Trace" : "Keyframes + Measurements JSON + 041 Trace"}</div>
          </div>
          <button class="btn sm" data-action="toast-export">ZIP</button>
        </div>`;
    }

    return `
      <aside class="stage-pane">
        <div class="stage-scroll">
          <div class="player-card">
            <div class="player-head">
              <div class="cam-pills">
                ${c.cameras
                  .map(
                    (cam) => `
                  <button class="cam-pill ${!state.gridMode && cam.id === activeCam.id ? "on" : ""}" data-select-cam="${esc(cam.id)}">
                    <span>${esc(loc(cam.label))}</span>
                  </button>`
                  )
                  .join("")}
              </div>
              <div style="display:flex;align-items:center;gap:5px;">
                ${
                  isMulti
                    ? `<button class="btn sm ${state.gridMode ? "soft" : "quiet"}" data-action="toggle-grid">${ICONS.grid}<span>${esc(state.gridMode ? t("gridOff") : t("gridOn"))}</span></button>`
                    : ""
                }
                <button class="btn sm ${state.hudOn ? "soft" : "quiet"}" data-action="toggle-hud">${esc(state.hudOn ? t("hudOn") : t("hudOff"))}</button>
              </div>
            </div>
            ${viewportHtml}
            ${timelineHtml}
          </div>

          <div class="inspector-card">
            <div class="insp-head">
              <div class="seg">
                <button class="${state.inspTab === "evidence" ? "on" : ""}" data-insp-tab="evidence">${esc(t("tabEvidence"))} (${(c.findings || []).length})</button>
                <button class="${state.inspTab === "process" ? "on" : ""}" data-insp-tab="process">${esc(t("tabProcess"))}</button>
                <button class="${state.inspTab === "deliverables" ? "on" : ""}" data-insp-tab="deliverables">${esc(t("tabDeliverables"))}</button>
              </div>
            </div>
            <div class="insp-body">${inspBodyHtml}</div>
          </div>
        </div>
      </aside>`;
  }

  /* --------------------------------------------------------------------------
     VIEW 2: Unified Cases & Outputs (Cases / Events / Reports)
     -------------------------------------------------------------------------- */
  function renderCasesView() {
    const q = state.casesQuery.trim().toLowerCase();

    let bodyHtml = "";
    if (state.casesTab === "all") {
      const list = DATA.cases.filter((c) => {
        if (state.casesFilter === "single" && c.scale !== "single") return false;
        if (state.casesFilter === "multi" && !c.scale.startsWith("multi")) return false;
        if (state.casesFilter === "legacy" && c.scale !== "legacy") return false;
        if (q && !`${loc(c.title)} ${loc(c.summary)}`.toLowerCase().includes(q)) return false;
        return true;
      });

      bodyHtml = `
        <div class="toolbar-bar">
          <div class="seg">
            <button class="${state.casesFilter === "all" ? "on" : ""}" data-case-filter="all">${esc(t("filterAll"))}</button>
            <button class="${state.casesFilter === "single" ? "on" : ""}" data-case-filter="single">${esc(t("filterSingle"))}</button>
            <button class="${state.casesFilter === "multi" ? "on" : ""}" data-case-filter="multi">${esc(t("filterMulti"))}</button>
            <button class="${state.casesFilter === "legacy" ? "on" : ""}" data-case-filter="legacy">${esc(t("filterLegacy"))}</button>
          </div>
          <input class="search-input" id="casesSearch" value="${esc(state.casesQuery)}" placeholder="${esc(t("searchPh"))}">
        </div>
        <div class="case-list">
          ${list
            .map(
              (c) => `
            <div class="case-card" data-open-case="${esc(c.id)}">
              <div class="case-thumb-stack">
                <img src="${esc(c.cameras[0]?.img || "assets/traffic-contact.jpg")}" alt="">
                ${c.cameras.length > 1 ? `<span class="case-thumb-count">${c.cameras.length} ${state.lang === "zh" ? "路" : "cams"}</span>` : ""}
              </div>
              <div class="case-body">
                <div class="case-top">
                  <span class="case-title">${esc(loc(c.title))}</span>
                  ${scopePill(c)}
                  ${c.scale === "legacy" ? "" : fmtStatusPill(c.id === "case-swarm-station" && state.swarmBCompleted ? "done" : c.status)}
                </div>
                <div class="case-summary">${esc(loc(c.summary))}</div>
                <div class="case-foot tnum">
                  <span class="case-cov-mini">
                    <span>${esc(t("covFine"))} ${c.coverage.fine}%</span>
                    <span class="bar"><i style="width:${c.coverage.fine}%;background:var(--brand)"></i><i style="width:${c.coverage.sampled}%;background:#93B8FD"></i></span>
                  </span>
                  <span>${esc(c.durationWall)}</span>
                  <span>${esc(loc(c.updated))}</span>
                </div>
              </div>
              <button class="btn sm soft" data-open-case="${esc(c.id)}">${esc(t("continueInConsole"))}</button>
            </div>`
            )
            .join("")}
        </div>`;
    } else if (state.casesTab === "events") {
      const list = DATA.events.filter((e) => {
        if (state.eventsFilter !== "all" && e.status !== state.eventsFilter) return false;
        if (q && !`${loc(e.title)} ${loc(e.desc)}`.toLowerCase().includes(q)) return false;
        return true;
      });

      bodyHtml = `
        <div class="toolbar-bar">
          <div class="seg">
            <button class="${state.eventsFilter === "all" ? "on" : ""}" data-ev-filter="all">${esc(t("evFilterAll"))}</button>
            <button class="${state.eventsFilter === "confirmed" ? "on" : ""}" data-ev-filter="confirmed">${esc(t("evConfirmed"))}</button>
            <button class="${state.eventsFilter === "suspected" ? "on" : ""}" data-ev-filter="suspected">${esc(t("evSuspected"))}</button>
            <button class="${state.eventsFilter === "candidate" ? "on" : ""}" data-ev-filter="candidate">${esc(t("evCandidate"))}</button>
            <button class="${state.eventsFilter === "rejected" ? "on" : ""}" data-ev-filter="rejected">${esc(t("evRejected"))}</button>
          </div>
          <input class="search-input" id="casesSearch" value="${esc(state.casesQuery)}" placeholder="${esc(t("searchPh"))}">
        </div>
        <div class="event-grid">
          ${list
            .map(
              (ev) => `
            <div class="event-card" data-jump-event="${esc(ev.caseId)}" data-cam="${esc(ev.camId)}">
              <div class="event-card-img">
                <img src="${esc(ev.img)}" alt="">
                <span class="case-thumb-count tnum">${esc(ev.timeLabel)}</span>
              </div>
              <div class="ev-info">
                <div class="ev-title-row">
                  <span class="ev-title">${esc(loc(ev.title))}</span>
                  ${fmtStatusPill(ev.status)}
                </div>
                <div class="ev-quote">${esc(loc(ev.desc))}</div>
                <div class="ev-meas" style="display:flex;align-items:center;justify-content:space-between;margin-top:8px;">
                  <span>${esc(loc(ev.source))}</span>
                  <span style="color:var(--brand);font-weight:600;">${esc(t("locateInConsole"))}</span>
                </div>
              </div>
            </div>`
            )
            .join("")}
        </div>`;
    } else {
      const reportCases = DATA.cases.filter((c) => c.report);
      bodyHtml = `
        <div class="case-list">
          ${reportCases
            .map(
              (c) => `
            <div class="case-card" data-open-report="${esc(c.id)}">
              <div class="case-thumb-stack">
                <img src="${esc(c.cameras[0].img)}" alt="">
                ${c.cameras.length > 1 ? `<span class="case-thumb-count">${c.cameras.length} ${state.lang === "zh" ? "路" : "cams"}</span>` : ""}
              </div>
              <div class="case-body">
                <div class="case-top">
                  <span class="case-title">${esc(loc(c.report.title))}</span>
                  <span class="pill blue">zh + en</span>
                  <span class="pill muted">${esc(c.report.version)}</span>
                </div>
                <div class="case-summary">${esc(loc(c.summary))}</div>
                <div class="case-foot">
                  <span>${esc(loc(c.updated))}</span>
                  <span>·</span>
                  <span>${esc(c.costAudit?.runId || "")}</span>
                </div>
              </div>
              <button class="btn sm primary" data-open-report="${esc(c.id)}">${esc(t("readReport"))}</button>
            </div>`
            )
            .join("")}
        </div>`;
    }

    return `
      <div class="scroll-page">
        <div class="page-inner">
          <div class="page-head">
            <div>
              <h1>${esc(t("casesTitle"))}</h1>
              <p>${esc(t("casesSub"))}</p>
            </div>
            <div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;">
              <div class="seg">
                <button class="${state.casesTab === "all" ? "on" : ""}" data-cases-tab="all">${esc(t("casesTabAll"))} (${DATA.cases.length})</button>
                <button class="${state.casesTab === "events" ? "on" : ""}" data-cases-tab="events">${esc(t("casesTabEvents"))} (${DATA.events.length})</button>
                <button class="${state.casesTab === "reports" ? "on" : ""}" data-cases-tab="reports">${esc(t("casesTabReports"))} (3)</button>
              </div>
              <button class="btn primary" data-action="go-idle">${ICONS.plus}<span>${esc(t("newAnalysis"))}</span></button>
            </div>
          </div>
          ${bodyHtml}
        </div>
      </div>`;
  }

  /* --------------------------------------------------------------------------
     VIEW 3: Library & Multimodal Search + Region Camera Groups
     -------------------------------------------------------------------------- */
  function renderLibraryView() {
    const q = state.libQuery.trim().toLowerCase();
    const clips = DATA.libraryClips.filter(
      (c) => !q || `${loc(c.name)} ${loc(c.match)} ${c.file}`.toLowerCase().includes(q)
    );

    const contentHtml =
      state.libTab === "clips"
        ? `
      <div class="search-hero">
        <div class="search-bar-row">
          <div class="seg">
            <button class="${state.searchMode === "text" ? "on" : ""}" data-search-mode="text">${esc(t("searchModeText"))}</button>
            <button class="${state.searchMode === "image" ? "on" : ""}" data-search-mode="image">${esc(t("searchModeImage"))}</button>
            <button class="${state.searchMode === "video" ? "on" : ""}" data-search-mode="video">${esc(t("searchModeVideo"))}</button>
          </div>
          <input id="libSearchInput" value="${esc(state.libQuery)}" placeholder="${esc(t("searchBarPh"))}">
          <button class="btn primary sm" data-action="lib-search">${esc(t("searchBtn"))}</button>
          <button class="btn sm quiet" data-action="toast-space">${ICONS.spark}<span>${esc(t("libSpaceBtn"))}</span></button>
        </div>
        <div style="font-size:11.5px;color:var(--faint);">${esc(t("honestCosine"))}</div>
      </div>

      <div class="media-grid">
        ${clips
          .map((clip) => {
            const sel = state.selectedClipIds.includes(clip.id);
            return `
              <div class="media-card ${sel ? "selected" : ""}" data-toggle-clip="${esc(clip.id)}">
                <div class="media-thumb">
                  <img src="${esc(clip.img)}" alt="">
                  <span class="glass-badge glass-tl tnum" style="font-size:10px;">${esc(clip.score)}</span>
                  <span class="media-check">✓</span>
                </div>
                <div class="media-body">
                  <div style="display:flex;align-items:center;justify-content:space-between;gap:6px;">
                    <span class="media-title">${esc(loc(clip.name))}</span>
                    <span class="tnum" style="font-size:11px;color:var(--faint);">${esc(clip.dur)}</span>
                  </div>
                  <div class="media-sub">${esc(loc(clip.match))}</div>
                </div>
              </div>`;
          })
          .join("")}
      </div>`
        : `
      <div class="region-grid">
        ${DATA.regionGroups
          .map(
            (reg) => `
          <div class="region-card">
            <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap;">
              <strong style="font-size:15px;color:var(--brand-ink);">${esc(loc(reg.name))}</strong>
              <span class="pill ${reg.clockBadge.tone}">${esc(loc(reg.clockBadge))}</span>
            </div>
            <p style="margin:0;font-size:12.5px;color:var(--ink-2);line-height:1.6;">${esc(loc(reg.desc))}</p>
            <div class="region-thumbs">
              ${reg.thumbs.map((src) => `<img src="${esc(src)}" alt="">`).join("")}
            </div>
            <div style="display:flex;align-items:center;gap:8px;margin-top:2px;">
              <button class="btn sm primary" data-select-region="${esc(reg.id)}">${esc(t("selectRegionGroup", { n: reg.clipIds.length }))}</button>
              <button class="btn sm soft" data-open-case="${esc(reg.presetCase)}">${esc(t("continueInConsole"))}</button>
            </div>
          </div>`
          )
          .join("")}
      </div>`;

    return `
      <div class="scroll-page">
        <div class="page-inner">
          <div class="page-head">
            <div>
              <h1>${esc(t("libraryTitle"))}</h1>
              <p>${esc(t("librarySub"))}</p>
            </div>
            <div class="seg">
              <button class="${state.libTab === "clips" ? "on" : ""}" data-lib-tab="clips">${esc(t("libTabClips"))}</button>
              <button class="${state.libTab === "regions" ? "on" : ""}" data-lib-tab="regions">${esc(t("libTabRegions"))} (${DATA.regionGroups.length})</button>
            </div>
          </div>
          ${contentHtml}
        </div>
      </div>

      <div class="select-dock ${state.selectedClipIds.length > 0 ? "show" : ""}">
        <span style="font-size:13px;font-weight:600;">${esc(t("selectedCount", { n: state.selectedClipIds.length }))}</span>
        <button class="btn sm quiet" data-action="clear-selection">${esc(t("clearSelection"))}</button>
        <button class="btn sm primary" data-action="bring-selected">${esc(t("bringToConsole"))}</button>
      </div>`;
  }

  /* --------------------------------------------------------------------------
     VIEW 4: Live Duty (Honest 017 Preview)
     -------------------------------------------------------------------------- */
  function renderLiveView() {
    const cams = [
      { img: "assets/cam1.jpg", name: { zh: "站台 A · 北侧", en: "Platform A · North" }, st: { zh: "拥挤预警", en: "Crowding alert" }, tone: "warn" },
      { img: "assets/cam4.jpg", name: { zh: "站台 B · 南侧", en: "Platform B · South" }, st: { zh: "正常", en: "Normal" }, tone: "ok" },
      { img: "assets/rail-clean.jpg", name: { zh: "轨旁通道 C", en: "Corridor C" }, st: { zh: "越线告警", en: "Intrusion" }, tone: "bad" },
      { img: "assets/cam3.jpg", name: { zh: "进站大厅 D", en: "Concourse D" }, st: { zh: "正常", en: "Normal" }, tone: "ok" },
    ];
    return `
      <div class="scroll-page">
        <div class="page-inner">
          <div class="page-head">
            <div>
              <div style="display:flex;align-items:center;gap:8px;">
                <h1>${esc(t("liveTitle"))}</h1>
                <span class="pill warn">017 · ${esc(t("navLiveTag"))}</span>
              </div>
              <p>${esc(t("liveSub"))}</p>
            </div>
            <button class="btn primary" data-open-case="case-swarm-station">${esc(t("escalateToConsole"))}</button>
          </div>
          <div class="honest-note" style="background:var(--h-card);box-shadow:var(--h-sh-1);padding:12px 15px;">
            ${esc(t("liveNote"))}
          </div>
          <div class="region-grid">
            ${cams
              .map(
                (cam) => `
              <div class="media-card" data-open-case="case-swarm-station">
                <div class="media-thumb">
                  <img src="${esc(cam.img)}" alt="">
                  <span class="glass-badge glass-tl">LIVE · ${esc(loc(cam.name))}</span>
                  <span class="glass-badge glass-tr ${cam.tone === "bad" ? "danger" : cam.tone === "warn" ? "warn" : ""}">${esc(loc(cam.st))}</span>
                </div>
              </div>`
              )
              .join("")}
          </div>
        </div>
      </div>`;
  }

  /* --------------------------------------------------------------------------
     VIEW 5: Unified Skills & Settings (Replaces 8 legacy admin/pack pages)
     -------------------------------------------------------------------------- */
  function renderSettingsView() {
    let bodyHtml = "";
    if (state.settingsTab === "skills") {
      bodyHtml = `
        <div class="settings-grid">
          ${DATA.skills
            .map(
              (sk) => `
            <div class="card">
              <div style="display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:6px;">
                <div style="display:flex;align-items:center;gap:7px;">
                  <span class="pill blue mono">${esc(sk.slash)}</span>
                  <h3 style="margin:0;">${esc(loc(sk.name))}</h3>
                </div>
                <span class="pill muted">${esc(loc(sk.tag))}</span>
              </div>
              <p>${esc(loc(sk.desc))}</p>
            </div>`
            )
            .join("")}
        </div>`;
    } else if (state.settingsTab === "models") {
      bodyHtml = `
        <div class="settings-grid">
          <div class="card">
            <h3>${state.lang === "zh" ? "异构双模型配置（已启用独立复核）" : "Heterogeneous Dual-Model Profile (Independent Review On)"}</h3>
            <p style="margin-top:6px;">
              <strong>Fast (Observation):</strong> <span class="mono">deepseek-v4.1-flash</span><br>
              <strong>Strong (Review / Verdict):</strong> <span class="mono">glm-5.3-flash</span><br>
              ${state.lang === "zh" ? "快慢异构使四层独立复核真正生效；单模型部署会自动诚实标注为自审。" : "Distinct fast & strong models enable true independent review; single-model setups honestly disclose self-review."}
            </p>
          </div>
          <div class="card">
            <h3>${state.lang === "zh" ? "双账本用量（模型 + 本地算力）" : "Dual-Ledger Usage (Tokens + Local CPU)"}</h3>
            <p style="margin-top:6px;" class="tnum">
              ${state.lang === "zh" ? "今日分析：3 次案卷 · 48,178 输入 token · 本地 L0/L4 测量 129.7s（零 token）· 未知价格不伪造为 0。" : "Today: 3 cases · 48,178 input tokens · Local L0/L4 CPU 129.7s (0 tokens) · Unknown price never fabricated as $0."}
            </p>
          </div>
        </div>`;
    } else {
      bodyHtml = `
        <div class="settings-grid">
          <div class="card">
            <h3>${state.lang === "zh" ? "隐私与身份红线（宪法 III）" : "Privacy & Identity Red Lines (Constitution III)"}</h3>
            <p style="margin-top:6px;">${state.lang === "zh" ? "跨摄像头目标匹配恒为「外观候选」，系统级禁止人脸建库、生物特征识别及跨会话自然人身份绑定。" : "Cross-camera matching is locked to appearance candidates only. Face databases and cross-session identity binding are strictly disabled."}</p>
          </div>
          <div class="card">
            <h3>${state.lang === "zh" ? "租户隔离与双语偏好" : "Tenant Isolation & Bilingual Preference"}</h3>
            <p style="margin-top:6px;">${state.lang === "zh" ? "所有视频、案卷与跨路子调查均按 tenant_id + user_id 双收窄；报告默认同批产出中英双版。" : "All videos, cases, and sub-investigations enforce tenant_id + user_id isolation; reports output both zh & en."}</p>
          </div>
        </div>`;
    }

    return `
      <div class="scroll-page">
        <div class="page-inner">
          <div class="page-head">
            <div>
              <h1>${esc(t("settingsTitle"))}</h1>
              <p>${esc(t("settingsSub"))}</p>
            </div>
            <div class="seg">
              <button class="${state.settingsTab === "skills" ? "on" : ""}" data-set-tab="skills">${esc(t("setTabSkills"))}</button>
              <button class="${state.settingsTab === "models" ? "on" : ""}" data-set-tab="models">${esc(t("setTabModels"))}</button>
              <button class="${state.settingsTab === "system" ? "on" : ""}" data-set-tab="system">${esc(t("setTabSystem"))}</button>
            </div>
          </div>
          ${bodyHtml}
        </div>
      </div>`;
  }

  /* --------------------------------------------------------------------------
     Modals: Bilingual Report Reader · Clock/Topology · Design Spec Guide
     -------------------------------------------------------------------------- */
  function renderModals() {
    let html = "";

    // 1. Bilingual Report Reader Modal
    if (state.reportModalCaseId) {
      const c = getCase(state.reportModalCaseId);
      if (c && c.report) {
        const rLang = state.reportLang;
        const sections = c.report.sections[rLang] || c.report.sections.zh;
        html += `
          <div class="modal-backdrop open" data-close-modal="report">
            <div class="modal-sheet" onclick="event.stopPropagation()">
              <div class="modal-head">
                <div style="display:flex;align-items:center;gap:8px;">
                  <strong>${esc(t("reportModalTitle"))}</strong>
                  <span class="pill muted">${esc(c.report.version)}</span>
                </div>
                <div style="display:flex;align-items:center;gap:8px;">
                  <div class="seg">
                    <button class="${rLang === "zh" ? "on" : ""}" data-report-lang="zh">${esc(t("reportLangZh"))}</button>
                    <button class="${rLang === "en" ? "on" : ""}" data-report-lang="en">${esc(t("reportLangEn"))}</button>
                  </div>
                  <button class="icon-btn" data-close-modal="report">${ICONS.x}</button>
                </div>
              </div>
              <div class="modal-body">
                <article class="report-doc">
                  <h2>${esc(c.report.title[rLang] || c.report.title.zh)}</h2>
                  <p style="font-size:12px;color:var(--faint);" class="mono">
                    Run ${esc(c.costAudit?.runId || "")} · ${esc(c.cameras.length)} ${rLang === "zh" ? "路视频" : "feed(s)"} · ${esc(c.costAudit?.models || "")}
                  </p>
                  ${sections.map((s) => `<h3>${esc(s.h)}</h3><p>${esc(s.p)}</p>`).join("")}
                  <h3>${rLang === "zh" ? "三、证据清单（每条含帧区间 + 测量 + 原话）" : "3. Evidence Table (Frames + Measurement + Quote)"}</h3>
                  <table class="report-tbl">
                    <thead><tr><th>${rLang === "zh" ? "时间/机位" : "Time / Cam"}</th><th>${rLang === "zh" ? "结论" : "Finding"}</th><th>${rLang === "zh" ? "状态" : "Status"}</th></tr></thead>
                    <tbody>
                      ${(c.findings || [])
                        .map(
                          (f) => `
                        <tr>
                          <td class="mono">${esc(f.timeStr)}</td>
                          <td><strong>${esc(f.title[rLang] || f.title.zh)}</strong><br><span style="color:var(--ink-3);font-size:11.5px;">${esc(f.measurement[rLang] || f.measurement.zh)}</span></td>
                          <td>${fmtStatusPill(f.statusAfterSim && state.swarmBCompleted ? f.statusAfterSim : f.status)}</td>
                        </tr>`
                        )
                        .join("")}
                    </tbody>
                  </table>
                </article>
              </div>
              <div class="modal-foot">
                <button class="btn sm" data-action="toast-export">${ICONS.download}<span>${esc(t("reportExportMd"))}</span></button>
                <div style="display:flex;gap:8px;">
                  <button class="btn sm soft" data-open-case="${esc(c.id)}" data-close-modal="report">${esc(t("continueInConsole"))}</button>
                  <button class="btn sm primary" data-close-modal="report">${esc(t("close"))}</button>
                </div>
              </div>
            </div>
          </div>`;
      }
    }

    // 2. Clock Alignment & Camera Topology Modal
    if (state.calibModalOpen) {
      const c = (state.activeCaseId && getCase(state.activeCaseId)) || getCase("case-swarm-station");
      html += `
        <div class="modal-backdrop open" data-close-modal="calib">
          <div class="modal-sheet narrow" onclick="event.stopPropagation()">
            <div class="modal-head">
              <strong>${esc(t("calibTitle"))}</strong>
              <button class="icon-btn" data-close-modal="calib">${ICONS.x}</button>
            </div>
            <div class="modal-body" style="display:flex;flex-direction:column;gap:14px;">
              <p style="margin:0;font-size:12.5px;color:var(--ink-3);line-height:1.6;">${esc(t("calibSub"))}</p>
              <table class="report-tbl">
                <thead><tr><th>${state.lang === "zh" ? "机位" : "Camera"}</th><th>${state.lang === "zh" ? "对齐状态" : "Alignment"}</th><th>${state.lang === "zh" ? "偏移 (秒)" : "Offset (s)"}</th></tr></thead>
                <tbody>
                  ${c.cameras
                    .map(
                      (cam) => `
                    <tr>
                      <td><strong>${esc(loc(cam.label))}</strong></td>
                      <td><span class="pill ${cam.clockStatus === "unknown" ? "warn" : "ok"}">${esc(loc(cam.clockLabel))}</span></td>
                      <td><input type="text" class="search-input mono" style="min-width:90px;width:96px;height:28px;" value="${cam.offsetS == null ? (state.lang === "zh" ? "未知 (±60)" : "unknown") : cam.offsetS}"></td>
                    </tr>`
                    )
                    .join("")}
                </tbody>
              </table>
              ${
                c.topology
                  ? `
                <div>
                  <div style="font-size:12px;font-weight:600;color:var(--ink);margin-bottom:6px;">${state.lang === "zh" ? "机位通行时间拓扑（跨路可达门控）" : "Camera Travel-Time Topology (Reachability Gate)"}</div>
                  <table class="report-tbl">
                    <tbody>
                      ${c.topology
                        .map(
                          (e) => `
                        <tr>
                          <td>${esc(loc(e.from))} → ${esc(loc(e.to))}</td>
                          <td class="mono">${esc(e.travel)}</td>
                          <td><span class="pill ${e.status === "possible" ? "ok" : "warn"}">${esc(e.status)}</span></td>
                        </tr>`
                        )
                        .join("")}
                    </tbody>
                  </table>
                </div>`
                  : ""
              }
            </div>
            <div class="modal-foot">
              <button class="btn sm quiet" data-close-modal="calib">${esc(t("close"))}</button>
              <button class="btn sm primary" data-action="save-calib">${esc(t("calibApply"))}</button>
            </div>
          </div>
        </div>`;
    }

    // 3. UX Design Proposal & IA Comparison Modal
    if (state.guideModalOpen) {
      const zh = state.lang === "zh";
      html += `
        <div class="modal-backdrop open" data-close-modal="guide">
          <div class="modal-sheet" onclick="event.stopPropagation()">
            <div class="modal-head">
              <div>
                <strong>${esc(t("guideTitle"))}</strong>
                <div style="font-size:11.5px;color:var(--ink-3);margin-top:2px;">${esc(t("guideSub"))}</div>
              </div>
              <button class="icon-btn" data-close-modal="guide">${ICONS.x}</button>
            </div>
            <div class="modal-body">
              <div class="ia-compare">
                <div class="ia-col">
                  <h4>${zh ? "现状：28 页双链路" : "Current: 28 Fragmented Pages"}</h4>
                  <ul>
                    <li>${zh ? "分析任务 vs 勘查案卷分裂" : "Tasks vs Investigations split"}</li>
                    <li>${zh ? "提交页直提与对话割裂" : "Direct Submit vs Chat split"}</li>
                    <li>${zh ? "多视频锁在独立 dossier 页" : "Multi-video locked in Dossier"}</li>
                    <li>${zh ? "两代画布（flow / playbook）并存" : "Duplicate Flow + Playbook"}</li>
                  </ul>
                </div>
                <div class="ia-col">
                  <h4>${zh ? "Qwen4 Max 原型（过繁）" : "Qwen4 Max Draft (Cluttered)"}</h4>
                  <ul>
                    <li>${zh ? "侧栏仍塞满 14 项 + 8 个灰色规划中" : "14 nav items + 8 grey 'planned' pills"}</li>
                    <li>${zh ? "首屏又堆回 8 个能力标签和状态条" : "Regressed minimal idle with 8 chips"}</li>
                    <li>${zh ? "多视频单开巨长页 + 架构流程图" : "Separate multi.html dumping 7 sections"}</li>
                    <li>${zh ? "满屏内部术语（041/ws_A/inv_xxx）" : "Raw internal jargon everywhere"}</li>
                  </ul>
                </div>
                <div class="ia-col best">
                  <h4>${zh ? "UX v2：1 主控台 + 3 极简视图" : "UX v2: 1 Console + 3 Calm Views"}</h4>
                  <ul>
                    <li>${zh ? "侧栏只留 4 项，视觉彻底呼吸" : "Only 4 clean sidebar items"}</li>
                    <li>${zh ? "一屏同闭环：左对话 + 右证据舞台" : "Split chat + on-demand Video Stage"}</li>
                    <li>${zh ? "1 路 → 单 Agent 多路 → 多 Agent 同屏伸缩" : "1-clip → multi-cam → swarm in 1 view"}</li>
                    <li>${zh ? "默认说人话，审计 Trace 一键展开" : "Human copy by default; Audit toggle"}</li>
                  </ul>
                </div>
              </div>

              <h3 style="margin:18px 0 8px;font-size:14px;">${zh ? "28 页完整收敛映射" : "Complete 28-Page Convergence Map"}</h3>
              <table class="report-tbl">
                <thead><tr><th>${zh ? "新一级入口" : "New Primary View"}</th><th>${zh ? "用户心智" : "User Mental Model"}</th><th>${zh ? "收敛的原有页面" : "Absorbed Legacy Pages"}</th></tr></thead>
                <tbody>
                  <tr><td><strong>${zh ? "1. 主控台" : "1. Console"}</strong></td><td>${zh ? "提问、传 1–8 路视频、看证据、追问" : "Ask, drop 1–8 clips, verify & follow up"}</td><td class="mono">index · chat · submit · analysis · task · dossier · superpod</td></tr>
                  <tr><td><strong>${zh ? "2. 案卷与成果" : "2. Cases & Outputs"}</strong></td><td>${zh ? "查历史案卷、事件列表、阅读双语报告" : "Browse cases, events & bilingual reports"}</td><td class="mono">history · tasks · investigations · events · reports · report</td></tr>
                  <tr><td><strong>${zh ? "3. 视频与检索" : "3. Library & Search"}</strong></td><td>${zh ? "搜片段、管区域机位组、一键带入主控台" : "Search frames, manage regions → Console"}</td><td class="mono">search · space · library · 055 regions</td></tr>
                  <tr><td><strong>${zh ? "4. 实时值守" : "4. Live Duty"}</strong></td><td>${zh ? "7×24 实时流告警（告警一键转主控台）" : "24/7 live RTSP alerts → Console"}</td><td class="mono">duty (017 planned)</td></tr>
                  <tr><td><strong>${zh ? "底部 · 技能与设置" : "Footer · Skills & Settings"}</strong></td><td>${zh ? "技能/流程、模型/用量、账号/隐私" : "Skills/flows, models/usage, privacy"}</td><td class="mono">packs · flow · playbook · studio · film · models · observability · settings · admin</td></tr>
                </tbody>
              </table>
            </div>
            <div class="modal-foot">
              <span style="font-size:12px;color:var(--ink-3);">${zh ? "严格遵守宪法 v1.6.0（IX/X/XI/XII）与 HarmonyOS 浅色视觉规范。" : "100% aligned with Constitution v1.6.0 (IX/X/XI/XII) & HarmonyOS Light."}</span>
              <button class="btn sm primary" data-close-modal="guide">${esc(t("close"))}</button>
            </div>
          </div>
        </div>`;
    }

    return html;
  }

  /* --------------------------------------------------------------------------
     Main Render & Event Delegation
     -------------------------------------------------------------------------- */
  function render() {
    document.documentElement.lang = state.lang === "zh" ? "zh-CN" : "en";
    const root = document.getElementById("app");
    let viewportHtml = "";

    if (state.view === "console") {
      const activeCase = state.activeCaseId ? getCase(state.activeCaseId) : null;
      viewportHtml = activeCase ? renderActiveWorkspace(activeCase) : renderConsoleIdle();
    } else if (state.view === "cases") {
      viewportHtml = renderCasesView();
    } else if (state.view === "library") {
      viewportHtml = renderLibraryView();
    } else if (state.view === "live") {
      viewportHtml = renderLiveView();
    } else if (state.view === "settings") {
      viewportHtml = renderSettingsView();
    }

    root.innerHTML = `
      <div class="app ${state.railCollapsed ? "rail-collapsed" : ""}">
        ${renderRail()}
        <div class="main-wrap">
          ${renderTopbar()}
          <div class="viewport">${viewportHtml}</div>
        </div>
      </div>
      ${renderModals()}
      <div class="toast" id="toast"></div>`;

    bindDynamicInputs();
  }

  function bindDynamicInputs() {
    const idleInput = document.getElementById("idleInput");
    if (idleInput) {
      idleInput.addEventListener("keydown", (e) => {
        if (e.key === "Enter" && !e.shiftKey) {
          e.preventDefault();
          submitIdle();
        }
      });
    }
    const followInput = document.getElementById("followupInput");
    if (followInput) {
      followInput.addEventListener("keydown", (e) => {
        if (e.key === "Enter" && !e.shiftKey) {
          e.preventDefault();
          submitFollowup(followInput.value.trim());
        }
      });
    }
    const modelSel = document.getElementById("modelSel");
    if (modelSel) {
      modelSel.addEventListener("change", () => {
        state.model = modelSel.value;
      });
    }
    const auditToggle = document.getElementById("auditToggle");
    if (auditToggle) {
      auditToggle.addEventListener("change", () => {
        state.auditMode = auditToggle.checked;
        render();
      });
    }
    const casesSearch = document.getElementById("casesSearch");
    if (casesSearch) {
      casesSearch.addEventListener("input", (e) => {
        state.casesQuery = e.target.value;
        render();
        const next = document.getElementById("casesSearch");
        if (next) { next.focus(); next.setSelectionRange(next.value.length, next.value.length); }
      });
    }
    const libSearch = document.getElementById("libSearchInput");
    if (libSearch) {
      libSearch.addEventListener("input", (e) => {
        state.libQuery = e.target.value;
        render();
        const next = document.getElementById("libSearchInput");
        if (next) { next.focus(); next.setSelectionRange(next.value.length, next.value.length); }
      });
    }
    const scrub = document.getElementById("scrubTrack");
    if (scrub) {
      scrub.addEventListener("click", (e) => {
        const rect = scrub.getBoundingClientRect();
        state.playPct = Math.max(0, Math.min(100, Math.round(((e.clientX - rect.left) / rect.width) * 100)));
        render();
      });
    }
  }

  function submitIdle() {
    const n = state.attachedClipIds.length;
    if (n >= 4 || state.attachedClipIds.some((id) => id.startsWith("v_st"))) {
      openCase("case-swarm-station");
    } else if (n >= 2) {
      openCase("case-multi-single");
    } else {
      openCase("case-single-traffic");
    }
  }

  function submitFollowup(customPrompt = "") {
    const c = state.activeCaseId ? getCase(state.activeCaseId) : null;
    if (!c || state.pendingFollowup) return;
    const sim = c.followupSim;
    const prompt = customPrompt || (sim ? loc(sim.prompt) : "");
    if (!prompt) return;

    state.pendingFollowup = true;
    render();
    const sc = document.getElementById("chatScroll");
    if (sc) sc.scrollTop = sc.scrollHeight;

    setTimeout(() => {
      state.pendingFollowup = false;
      if (!state.extraTurns[c.id]) state.extraTurns[c.id] = [];
      state.extraTurns[c.id].push({
        prompt,
        headline: sim ? loc(sim.headline) : state.lang === "zh" ? "已完成定向追问取证并沿用当前会话覆盖账本。" : "Targeted follow-up completed using current session coverage ledger.",
        detail: sim ? loc(sim.detail) : "",
      });
      render();
      const sc2 = document.getElementById("chatScroll");
      if (sc2) sc2.scrollTop = sc2.scrollHeight;
      showToast(t("toastFollowupDone"));
    }, 850);
  }

  /* Global Click Delegation */
  document.addEventListener("click", (e) => {
    // Close attach menu when clicking outside
    if (state.attachMenuOpen && !e.target.closest(".attach-menu-wrap")) {
      state.attachMenuOpen = false;
      render();
      return;
    }

    const closeModal = e.target.closest("[data-close-modal]");
    if (closeModal) {
      const m = closeModal.dataset.closeModal;
      if (m === "report") state.reportModalCaseId = null;
      if (m === "calib") state.calibModalOpen = false;
      if (m === "guide") state.guideModalOpen = false;
      if (!e.target.closest("[data-open-case]")) {
        render();
        return;
      }
    }

    const openReport = e.target.closest("[data-open-report]");
    if (openReport) {
      e.stopPropagation();
      state.reportModalCaseId = openReport.dataset.openReport;
      state.reportLang = state.lang;
      render();
      return;
    }

    const reportLang = e.target.closest("[data-report-lang]");
    if (reportLang) {
      state.reportLang = reportLang.dataset.reportLang;
      render();
      return;
    }

    const nav = e.target.closest("[data-nav]");
    if (nav) {
      stopPlay();
      state.view = nav.dataset.nav;
      state.attachMenuOpen = false;
      render();
      return;
    }

    const openCaseEl = e.target.closest("[data-open-case]");
    if (openCaseEl) {
      openCase(openCaseEl.dataset.openCase);
      return;
    }

    const jumpEvent = e.target.closest("[data-jump-event]");
    if (jumpEvent) {
      openCase(jumpEvent.dataset.jumpEvent, { camId: jumpEvent.dataset.cam });
      return;
    }

    const seekFinding = e.target.closest("[data-seek-finding]");
    if (seekFinding) {
      const c = getCase(state.activeCaseId);
      state.activeFindingId = seekFinding.dataset.seekFinding;
      if (seekFinding.dataset.cam) state.activeCamId = seekFinding.dataset.cam;
      state.gridMode = false;
      state.stageOpen = true;
      const pin = c?.cameras
        ?.find((cam) => cam.id === state.activeCamId)
        ?.pins?.find((p) => p.id === state.activeFindingId || p.id === state.activeFindingId + "b");
      if (pin) state.playPct = pin.pct;
      render();
      return;
    }

    const focusSub = e.target.closest("[data-focus-subagent]");
    if (focusSub) {
      state.activeCamId = focusSub.dataset.cam;
      state.agentFilter = focusSub.dataset.focusSubagent;
      state.gridMode = false;
      state.stageOpen = true;
      render();
      return;
    }

    const selCam = e.target.closest("[data-select-cam]");
    if (selCam) {
      state.activeCamId = selCam.dataset.selectCam;
      state.gridMode = false;
      const c = getCase(state.activeCaseId);
      const firstF = c?.findings?.find((f) => f.camId === state.activeCamId);
      if (firstF) state.activeFindingId = firstF.id;
      render();
      return;
    }

    const effortBtn = e.target.closest("[data-effort]");
    if (effortBtn) {
      state.effort = effortBtn.dataset.effort;
      render();
      return;
    }

    const inspTab = e.target.closest("[data-insp-tab]");
    if (inspTab) {
      state.inspTab = inspTab.dataset.inspTab;
      render();
      return;
    }

    const agFilter = e.target.closest("[data-agent-filter]");
    if (agFilter) {
      state.agentFilter = agFilter.dataset.agentFilter;
      render();
      return;
    }

    const casesTab = e.target.closest("[data-cases-tab]");
    if (casesTab) { state.casesTab = casesTab.dataset.casesTab; render(); return; }
    const caseFilter = e.target.closest("[data-case-filter]");
    if (caseFilter) { state.casesFilter = caseFilter.dataset.caseFilter; render(); return; }
    const evFilter = e.target.closest("[data-ev-filter]");
    if (evFilter) { state.eventsFilter = evFilter.dataset.evFilter; render(); return; }
    const libTab = e.target.closest("[data-lib-tab]");
    if (libTab) { state.libTab = libTab.dataset.libTab; render(); return; }
    const searchMode = e.target.closest("[data-search-mode]");
    if (searchMode) { state.searchMode = searchMode.dataset.searchMode; render(); return; }
    const setTab = e.target.closest("[data-set-tab]");
    if (setTab) { state.settingsTab = setTab.dataset.setTab; render(); return; }

    const toggleClip = e.target.closest("[data-toggle-clip]");
    if (toggleClip) {
      const id = toggleClip.dataset.toggleClip;
      if (state.selectedClipIds.includes(id)) {
        state.selectedClipIds = state.selectedClipIds.filter((x) => x !== id);
      } else {
        state.selectedClipIds = [...state.selectedClipIds, id];
      }
      render();
      return;
    }

    const selReg = e.target.closest("[data-select-region]");
    if (selReg) {
      const reg = DATA.regionGroups.find((r) => r.id === selReg.dataset.selectRegion);
      if (reg) {
        state.selectedClipIds = [...reg.clipIds];
        render();
      }
      return;
    }

    const presetAttach = e.target.closest("[data-preset-attach]");
    if (presetAttach) {
      const p = presetAttach.dataset.presetAttach;
      if (p === "single") state.attachedClipIds = ["v_camA"];
      if (p === "multi3") state.attachedClipIds = ["v_camA", "v_camB", "v_camC"];
      if (p === "multi4") state.attachedClipIds = ["v_stA", "v_stB", "v_stC", "v_stD"];
      state.attachMenuOpen = false;
      render();
      return;
    }

    const rmAttach = e.target.closest("[data-rm-attach]");
    if (rmAttach) {
      state.attachedClipIds = state.attachedClipIds.filter((id) => id !== rmAttach.dataset.rmAttach);
      render();
      return;
    }

    const actionEl = e.target.closest("[data-action]");
    if (!actionEl) return;
    const act = actionEl.dataset.action;

    if (act === "toggle-rail") { state.railCollapsed = !state.railCollapsed; render(); }
    else if (act === "toggle-stage") { state.stageOpen = !state.stageOpen; render(); }
    else if (act === "toggle-lang") {
      state.lang = state.lang === "zh" ? "en" : "zh";
      localStorage.setItem("panoptes.uxv2.lang", state.lang);
      render();
    }
    else if (act === "go-idle") { openIdleConsole(); }
    else if (act === "toggle-attach-menu") { state.attachMenuOpen = !state.attachMenuOpen; render(); }
    else if (act === "send-idle") { submitIdle(); }
    else if (act === "send-followup") {
      const val = document.getElementById("followupInput")?.value.trim() || "";
      submitFollowup(val);
    }
    else if (act === "run-gap-followup") { submitFollowup(); }
    else if (act === "toggle-grid") { state.gridMode = !state.gridMode; render(); }
    else if (act === "toggle-hud") { state.hudOn = !state.hudOn; render(); }
    else if (act === "toggle-play") {
      if (state.playing) {
        stopPlay();
        render();
      } else {
        state.playing = true;
        render();
        playTimer = setInterval(() => {
          state.playPct = (state.playPct + 2) % 100;
          const fill = document.querySelector(".scrub-fill");
          if (fill) fill.style.width = `${state.playPct}%`;
        }, 350);
      }
    }
    else if (act === "simulate-swarm-b") {
      state.swarmBCompleted = true;
      state.activeCamId = "stB";
      state.activeFindingId = "s2";
      render();
      showToast(t("simulatedDoneToast"));
    }
    else if (act === "open-calib") { state.calibModalOpen = true; render(); }
    else if (act === "save-calib") {
      state.calibModalOpen = false;
      render();
      showToast(t("toastCalibSaved"));
    }
    else if (act === "open-guide") { state.guideModalOpen = true; render(); }
    else if (act === "clear-selection") { state.selectedClipIds = []; render(); }
    else if (act === "bring-selected") {
      const n = state.selectedClipIds.length;
      const ids = [...state.selectedClipIds];
      state.selectedClipIds = [];
      openIdleConsole(ids);
      showToast(t("toastBrought", { n }));
    }
    else if (act === "toast-export") { showToast(t("toastExported")); }
    else if (act === "toast-space") { showToast(t("toastSpacePreview")); }
    else if (act === "lib-search") { render(); }
  });

  /* Support deep-link URL params for clean QA & screenshots (?view=..., ?case=..., ?lang=en) */
  const params = new URLSearchParams(location.search);
  if (params.get("lang") === "en" || params.get("lang") === "zh") state.lang = params.get("lang");
  if (params.get("view")) state.view = params.get("view");
  if (params.get("case")) openCase(params.get("case"));
  else if (params.get("guide") === "1") { state.guideModalOpen = true; render(); }
  else render();
})();
