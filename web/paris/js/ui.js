/* ============================================================================
   ui.js — 页面外壳 / 面板 / 交互（契约 §2.5 ui.js API）
   其他模块只通过 createUI() 返回的 API 接触 DOM。
   扩展（非契约，可选）：setPhase / setTimeline / setFeedMeta / setFeedDetections /
   setClock / setAgentThinking / setCommandBusy / setSceneReady / setMuted /
   getOverlayCanvas / on(event) / runIntro / skipIntro
   ========================================================================== */

const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
const pad2 = (n) => String(n).padStart(2, '0');

const THREAT_NAMES = { 1: '常态运行', 2: '异常聚集', 3: '两群对峙', 4: '冲突爆发' };
const THREAT_TRENDS = {
  1: '8 路在线 · 基线人流 60 人',
  2: '密度上升 · 聚集判定 0.83',
  3: '间距 8m · 投掷动作 0.71',
  4: '投掷物 · 烟雾 · 1 人倒地',
};
const PRIO_LABEL = { 1: '立即', 2: '短期', 3: '中期', immediate: '立即', short: '短期', medium: '中期' };
// 3D 视口里默认只显示 4 路主画面，其余在底部视频条里（Alt 点击「画面」chip 可全显）
const PRIMARY_OVERLAY = new Set(['cam-01', 'cam-03', 'cam-08']);
const REAL_OVERLAY = new Set(['cam-01', 'cam-02', 'cam-03', 'cam-04', 'cam-05', 'cam-06', 'cam-07', 'cam-08']);
const SRC_LABEL = { edge: '边缘', center: '中心 Agent', model: 'DeepSeek V4.1 Flash', command: '指挥员', tts: '播报', operator: '指挥员' };

export function createUI({ layout, story, city, getDetections, getCapture, getCameraBrief } = {}) {
  const cams = layout?.cameras || [];
  const phases = normalizePhases(story);
  const total = phases.reduce((s, p) => s + (p.dur || 0), 0) || 500;
  const listeners = {};
  const state = {
    activeCam: null,
    evidence: null,
    muted: false,
    presenterOpen: false,
    playing: true,
    speed: 1,
    threat: 1,
    timelineT: 0,
    overlayMode: 'primary',
    lastProjected: [],
    clock: '18:20:00',
    metrics: null,
    introDone: false,
  };

  const el = {};
  const feedCanvas = new Map();
  const ovCanvas = new Map();
  const camNodes = new Map();
  const recoRecords = new Map();
  let camPoll = 0;
  let lastBoxKey = '';

  function on(k, cb) { (listeners[k] = listeners[k] || []).push(cb); return () => { listeners[k] = listeners[k].filter((f) => f !== cb); }; }
  function emit(k, d) { (listeners[k] || []).forEach((cb) => { try { cb(d); } catch (e) { console.warn('[ui]', k, e); } }); }

  function normalizePhases(storyIn) {
    const src = storyIn?.phases || storyIn?.stages || storyIn?.segments;
    if (Array.isArray(src) && src.length) {
      const declared = Number(storyIn?.meta?.duration) || 0;
      const starts = src.map((p, i) => (Number.isFinite(p.start) ? p.start : null));
      const totalDecl = declared || (starts.every((v) => v != null) ? 0 : src.length * 60);
      return src.map((p, i) => {
        let dur = p.dur || p.duration || 0;
        if (!dur && starts[i] != null) {
          const next = starts[i + 1];
          dur = next != null ? Math.max(10, next - starts[i]) : Math.max(10, (declared || totalDecl) - starts[i]);
        }
        if (!dur) dur = Math.round((declared || totalDecl) / src.length) || 60;
        return {
          id: p.id || p.phase || 'p' + i,
          name: p.name || p.short || p.title || '阶段' + (i + 1),
          dur,
        };
      });
    }
    // 兜底：契约 §4 六段
    return [
      { id: 'baseline', name: '常态', dur: 50 },
      { id: 'gather', name: '聚集', dur: 90 },
      { id: 'tension', name: '对峙', dur: 90 },
      { id: 'clash', name: '冲突', dur: 90 },
      { id: 'disperse', name: '扩散', dur: 90 },
      { id: 'resolve', name: '收拢', dur: 90 },
    ];
  }

  /* ------------------------------------------------------------ mount */
  function mount() {
    el.viewport = $('#viewport');
    el.camOverlays = $('#cam-overlays');
    el.feedRow = $('#feedRow');
    el.agentList = $('#agentList');
    el.recoList = $('#recoList');
    el.recoCount = $('#recoCount');
    el.recoEmpty = $('#recoEmpty');
    el.cmdInput = $('#cmdInput');
    el.cmdForm = $('#cmdForm');
    el.cmdSend = $('#cmdSend');
    el.toasts = $('#toasts');
    el.intro = $('#intro');
    el.rail = $('#rail');
    el.presenter = $('#presenter');
    el.bbFill = $('#bbFill');
    el.bbHead = $('#bbHead');
    el.bbTicks = $('#bbTicks');
    el.bbStage = $('#bbStage');
    el.bbSub = $('#bbSub');
    el.bubble = $('#bbWave');
    el.clock = $('#clock');

    buildFeeds();
    buildCameraOverlays();
    mountExtent();
    bindAgentScroll();
    buildTicks();
    buildPresenterStages();
    buildIntroCams();
    bindEvents();
    setThreat(1);
    setFeedFps('640×360 · 8.0 fps');
    startClockMeta();
    return api;
  }

  function mountExtent() {
    const n = $('#vpExtent');
    const ex = layout?.meta?.extent;
    if (!n || !ex) return;
    const w = (Number(ex.w) / 1000).toFixed(2);
    const h = (Number(ex.h) / 1000).toFixed(2);
    n.textContent = `${w} × ${h} km · 2m 栅格`;
  }

  /* ------------------------------------------------------------ 视频条 */
  function camNum(cam) { return (cam.id.match(/\d+/) || ['1'])[0]; }

  function buildFeeds() {
    if (!el.feedRow) return;
    el.feedRow.innerHTML = '';
    cams.forEach((cam) => {
      const tile = document.createElement('button');
      tile.type = 'button';
      tile.className = 'feed-tile';
      tile.dataset.cam = cam.id;
      tile.title = `${cam.label} · ${cam.name}`;
      const num = camNum(cam);
      tile.innerHTML = `
        <span class="feed-slot">
          <canvas id="feed-cam-${num}" width="640" height="360" aria-label="${cam.label} 实时画面"></canvas>
          <span class="feed-cam-tag">${cam.label}</span>
          <span class="feed-status"></span>
          <span class="feed-risk" hidden><svg class="ic"><use href="#i-person"/></svg><b>0</b></span>
        </span>
        <span class="feed-meta">
          <span class="feed-name">${escapeHTML(cam.name || '')}</span>
          <span class="feed-n">0</span>
        </span>`;
      el.feedRow.appendChild(tile);
      const cv = tile.querySelector('canvas');
      feedCanvas.set(cam.id, cv);
      tile.addEventListener('click', () => openCamera(cam.id));
    });
  }

  function setFeedCanvas(camId, canvas) {
    const cur = feedCanvas.get(camId);
    if (!cur || !canvas || cur === canvas) return;
    const num = (camId.match(/\d+/) || ['1'])[0];
    canvas.id = `feed-cam-${num}`;
    canvas.width = canvas.width || 640;
    canvas.height = canvas.height || 360;
    if (cur.parentNode) cur.parentNode.replaceChild(canvas, cur);
    feedCanvas.set(camId, canvas);
  }

  function setFeedMeta(camId, meta = {}) {
    const tile = el.feedRow?.querySelector(`.feed-tile[data-cam="${camId}"]`);
    if (!tile) return;
    const n = tile.querySelector('.feed-n');
    const risk = tile.querySelector('.feed-risk');
    const riskN = risk.querySelector('b');
    const st = tile.querySelector('.feed-status');
    const persons = meta.persons ?? 0;
    if (n) {
      n.textContent = persons;
      n.className = 'feed-n' + (meta.risk >= 4 ? ' bad' : meta.risk >= 2 ? ' warn' : '');
    }
    if (risk) {
      risk.hidden = !(meta.risk > 0);
      risk.classList.toggle('hot', meta.risk >= 4);
      if (riskN) riskN.textContent = meta.risk >= 4 ? 'RISK' : `×${meta.risk}`;
    }
    if (st) {
      st.className = 'feed-status' + (meta.status === 'warn' ? ' warn' : meta.status === 'bad' ? ' bad' : '');
    }
  }

  function setFeedFps(t) { const n = $('#feedFps'); if (n) n.textContent = t; }

  /* ------------------------------------------------------------ 相机浮窗 */
  function buildCameraOverlays() {
    cams.forEach((cam) => {
      const node = document.createElement('div');
      node.className = 'cam-ov is-hidden';
      node.dataset.cam = cam.id;
      node.innerHTML = `
        <i class="cam-anchor"></i>
        <div class="cam-lead"></div>
        <div class="cam-card" role="button" tabindex="0" aria-label="${cam.label} ${escapeHTML(cam.name || '')}">
          <div class="cam-preview">
            <canvas width="160" height="90"></canvas>
            <span class="cam-id">${cam.label}</span>
            <i class="dot ok"></i>
          </div>
          <div class="cam-label"><b>${cam.label}</b><span>${escapeHTML((cam.zone || cam.name || '').split(' · ').slice(-1)[0])}</span></div>
        </div>`;
      el.camOverlays.appendChild(node);
      camNodes.set(cam.id, node);
      const cv = node.querySelector('canvas');
      ovCanvas.set(cam.id, cv);
      node.querySelector('.cam-card').addEventListener('click', () => openCamera(cam.id));
    });
  }

  function isOverlayVisible(camId) {
    if (state.overlayMode === 'off') return false;
    if (state.overlayMode === 'all') return true;
    if (document.body.classList.contains('real-mode')) return REAL_OVERLAY.has(camId);
    return PRIMARY_OVERLAY.has(camId);
  }
  function setCameraOverlays(mode) {
    state.overlayMode = mode || 'primary';
    const chip = el.viewport?.querySelector('.layer-chip[data-layer="overlays"]');
    if (chip) {
      const on = state.overlayMode !== 'off';
      chip.classList.toggle('on', on);
      chip.setAttribute('aria-pressed', String(on));
    }
    setProjected(state.lastProjected);
  }
  function setProjected(list) {
    if (!Array.isArray(list)) return;
    state.lastProjected = list;
    const vw = el.viewport?.clientWidth || 1200;
    const vh = el.viewport?.clientHeight || 800;
    const cardW = 140, cardH = 79 + 16; // 140×79 preview + label
    const placed = [];
    const sorted = list.slice().sort((a, b) => (a.y || 0) - (b.y || 0));
    for (const item of sorted) {
      const node = camNodes.get(item.id);
      if (!node) continue;
      const visible = isOverlayVisible(item.id) && item.visible !== false && Number.isFinite(item.x) && Number.isFinite(item.y);
      node.classList.toggle('is-hidden', !visible);
      if (!visible) continue;
      const x = clamp(item.x, 16, vw - 16);
      const y = clamp(item.y, 26, vh - 10);
      node.style.transform = `translate3d(${x}px, ${y}px, 0)`;
      node.style.zIndex = String(10 + Math.round(y));
      node.classList.toggle('is-active', state.activeCam === item.id);
      // 卡片碰撞：锚点保持真实位置，卡片做横/纵错位
      const card = node.querySelector('.cam-card');
      const desiredLeft = x - cardW / 2;
      const left = clamp(desiredLeft, 8, Math.max(8, vw - 8 - cardW));
      const desiredTop = y - 16 - cardH;
      let top = desiredTop;
      let tries = 0;
      const rectOf = (t) => ({ l: left, t, r: left + cardW, b: t + cardH });
      const hit = (r, p) => !(r.r < p.l || r.l > p.r || r.b < p.t || r.t > p.b);
      let rect = rectOf(top);
      while (placed.some((p) => hit(rect, p)) && tries < 8) {
        tries++;
        top = desiredTop - tries * (cardH + 8);
        if (top < 8) top = desiredTop + Math.ceil(tries / 2) * (cardH + 8);
        rect = rectOf(top);
      }
      top = clamp(top, 8, Math.max(8, vh - 8 - cardH));
      rect = rectOf(top);
      placed.push(rect);
      node.style.setProperty('--oy', `${desiredTop - top}px`);
      node.style.setProperty('--ox', `${left - desiredLeft}px`);
    }
  }

  function getOverlayCanvas(camId) { return ovCanvas.get(camId) || null; }

  /* ------------------------------------------------------------ 顶栏 */
  function setStatus(patch = {}) {
    if (patch.camsOnline != null) $('#statCams').textContent = patch.camsOnline;
    if (patch.edge != null) $('#statEdge').textContent = patch.edge;
    if (patch.center != null) {
      const n = $('#statCenter');
      n.textContent = patch.center;
      n.classList.toggle('is-ok', patch.center === '在线');
    }
    if (patch.latency != null) $('#statLatency').innerHTML = `${patch.latency}<i>ms</i>`;
    if (patch.clock) setClock(patch.clock);
    if (patch.camStates) {
      const bars = $$('#liveBars i');
      bars.forEach((b, i) => {
        const s = patch.camStates[i];
        b.style.background = s === 'off' ? 'rgba(0,0,0,.16)' : s === 'warn' ? 'var(--warn)' : 'var(--ok)';
      });
    }
    if (patch.auditOnline) $('#auditOnline').textContent = patch.auditOnline;
  }

  function setClock(str) {
    state.clock = str;
    if (el.clock) el.clock.textContent = str;
    const lm = $('#legendMeta');
    if (lm) lm.textContent = `日光 · 黄昏 · ${str.slice(0, 5)}`;
    const mm = $('#monTs');
    if (mm) mm.textContent = str;
    const ev = $('#evTime');
    if (ev && state.evidence) ev.textContent = state.evidence.time || str;
  }

  /* ------------------------------------------------------------ 指标 */
  function setMetrics(m) {
    if (!m) return;
    state.metrics = m;
    const p = Math.round(m.persons ?? 0);
    const d = m.density ?? 0;
    const risk = typeof m.risk === 'string'
      ? (parseInt(m.risk.replace(/[^0-9]/g, ''), 10) || 0)
      : Math.round(Number(m.risk) || 0);
    const cov = m.coverage || {};
    setText('#mPersons', p);
    setText('#mDensity', fmt1(d), '<i>/㎡</i>');
    setText('#mRisk', risk);
    setText('#mBlind', cov.blindPct != null ? fmt1(cov.blindPct) : '—', '<i>%</i>');
    const pd = $('#mPersonsD');
    if (pd) {
      const delta = m.personsDelta;
      if (document.body.classList.contains('real-mode')) { pd.textContent = '实时检测 · 估算'; pd.className = 'm-d'; }
      else if (delta) { pd.textContent = `+${delta} / 5min`; pd.className = 'm-d up'; }
    }
    if (document.body.classList.contains('real-mode')) {
      const tr = $('#threatTrend');
      if (tr) tr.textContent = `8 路在线 · 实时检测 ${p} 人（估算）`;
    }
    const dd = $('#mDensityD');
    if (dd) {
      if (d >= 2.5) { dd.textContent = '超过 2.5 阈值'; dd.className = 'm-d bad'; }
      else if (d >= 1.2) { dd.textContent = '高于基线'; dd.className = 'm-d up'; }
      else { dd.textContent = '广场均值'; dd.className = 'm-d'; }
    }
    const rd = $('#mRiskD');
    if (rd) { rd.textContent = risk > 0 ? '追踪中' : '未识别'; rd.className = 'm-d' + (risk >= 3 ? ' bad' : ''); }
    const stamp = $('#auditStamp');
    if (stamp && state.clock) stamp.textContent = state.clock.slice(0, 5) + ' 更新';
    // 审计卡
    if (cov.coveredPct != null) {
      setText('#auditCover', fmt1(cov.coveredPct) + '%');
      const b = $('#barCover'); if (b) b.style.width = clamp(cov.coveredPct, 0, 100) + '%';
    }
    if (cov.overlapPct != null) {
      setText('#auditOverlap', fmt1(cov.overlapPct) + '%');
      const b = $('#barOverlap'); if (b) b.style.width = clamp(cov.overlapPct, 0, 100) + '%';
    }
    if (cov.blindPct != null) {
      setText('#auditBlind', fmt1(cov.blindPct) + '%');
      const b = $('#barBlind'); if (b) b.style.width = clamp(cov.blindPct, 0, 40) + '%';
    }
  }
  function setText(sel, v, suffix = '') {
    const n = $(sel);
    if (!n) return;
    if (n._last === v) return;
    n._last = v;
    n.innerHTML = String(v) + suffix;
  }
  function fmt1(n) { return (Math.round(n * 10) / 10).toFixed(1); }

  /* ------------------------------------------------------------ 威胁 */
  function setThreat(input) {
    let level = 1, name = '', trend = '', delta = '';
    if (typeof input === 'number') level = input;
    else if (typeof input === 'string') level = parseInt(String(input).replace(/\D/g, ''), 10) || 1;
    else if (input && typeof input === 'object') {
      level = Number(input.level ?? input.lv ?? 1) || 1;
      name = input.name || ''; trend = input.trend || ''; delta = input.delta || '';
    }
    level = clamp(level, 1, 4);
    state.threat = level;
    const lv = $('#threatLv');
    if (lv) { lv.textContent = 'L' + level; lv.dataset.lv = String(level); }
    setText('#threatName', name || THREAT_NAMES[level]);
    setText('#threatTrend', trend || THREAT_TRENDS[level]);
    const dd = $('#threatDelta');
    if (dd) {
      dd.textContent = delta || (level >= 4 ? '立即处置' : level === 3 ? '升级' : level === 2 ? '关注' : '稳定');
      dd.className = 'threat-delta' + (level >= 4 ? ' bad' : level >= 2 ? ' up' : '');
    }
    $$('#threatScale i').forEach((n) => n.classList.toggle('on', Number(n.dataset.lv) <= level));
    const card = $('#threatCard');
    if (card) card.classList.toggle('is-alert', level >= 4);
    const tc = $('#threatCard');
    if (tc) tc.dataset.level = String(level);
  }

  /* ------------------------------------------------------------ Agent 流 */
  let msgSeq = 0;
  function pushAgentMessage(raw) {
    if (!raw || !el.agentList) return null;
    const m = typeof raw === 'string' ? { text: raw } : raw;
    const id = m.id || ('m' + (++msgSeq));
    const streaming = m.streaming === true || m.done === false;
    let text = m.partial != null ? m.partial : (m.text || m.body || '');
    if (m.done === true && m.text) text = m.text;
    const time = m.time || m.simClock || m.clock || state.clock.slice(0, 8);
    const source = m.source || (m.cam ? 'edge' : 'center');
    const cam = m.cam || m.camera || null;
    const conf = m.conf ?? m.confidence;
    const severity = normalizeSeverity(m.severity ?? m.sev, m.level);
    let node = el.agentList.querySelector(`[data-mid="${cssEsc(id)}"]`);
    if (node) {
      const body = node.querySelector('.msg-body');
      if (body) body.innerHTML = linkify(text);
      node.classList.toggle('is-typing', !!streaming);
      if (severity) node.className = `msg sev-${severity}` + (streaming ? ' is-typing' : '');
      if (m.reveal) revealMessage(node);
      scrollAgent();
      return node;
    }
    node = document.createElement('div');
    node.className = 'msg' + (severity ? ' sev-' + severity : '') + (streaming ? ' is-typing' : '');
    node.dataset.mid = id;
    node.innerHTML = `
      <div class="msg-head">
        <span class="msg-time">${escapeHTML(time)}</span>
        <span class="src-chip ${(source === 'center' || source === 'model') ? 'is-center' : source === 'command' || source === 'operator' ? 'is-command' : source === 'tts' ? 'is-tts' : ''}">${SRC_LABEL[source] || '边缘'}</span>
        ${cam ? `<span class="cam-chip">${escapeHTML(cam)}</span>` : ''}
        ${conf != null ? `<span class="msg-conf">置信度 ${Number(conf).toFixed(2)}</span>` : ''}
      </div>
      <div class="msg-body">${linkify(text)}</div>`;

    el.agentList.appendChild(node);
    while (el.agentList.children.length > 120) el.agentList.removeChild(el.agentList.firstChild);
    if (m.reveal) revealMessage(node);
    scrollAgent();
    return node;
  }

  let agentStick = true;
  let revealTimer = 0;
  function revealMessage(node) {
    const list = el.agentList;
    if (!list || !node) return;
    const card = list.closest('.agent');
    if (card) card.classList.add('is-answer');
    list.classList.add('is-reveal');
    agentStick = false;
    const top = node.getBoundingClientRect().top - list.getBoundingClientRect().top + list.scrollTop - 6;
    try { list.scrollTo({ top: Math.max(0, top), behavior: 'smooth' }); } catch (e) { list.scrollTop = Math.max(0, top); }
    clearTimeout(revealTimer);
    revealTimer = setTimeout(() => {
      agentStick = true;
      if (card) card.classList.remove('is-answer');
      list.classList.remove('is-reveal');
      scrollAgent(true);
    }, 14000);
  }
  function scrollAgent(force = false) {
    if (!el.agentList) return;
    if (force || agentStick) {
      agentStick = true;
      el.agentList.scrollTop = el.agentList.scrollHeight;
    }
  }
  function bindAgentScroll() {
    const list = el.agentList;
    if (!list || list._bound) return;
    list._bound = true;
    list.addEventListener('scroll', () => {
      const d = list.scrollHeight - list.scrollTop - list.clientHeight;
      agentStick = d < 48;
    }, { passive: true });
  }

  function setAgentThinking(on) {
    const n = $('#agentThinking');
    if (n) n.hidden = !on;
  }
  function resetMessages() {
    if (el.agentList) el.agentList.innerHTML = '';
    msgSeq = 0;
  }

  /* ------------------------------------------------------------ 预测 */
  function showPrediction(pred = {}) {
    if (!pred || !el.agentList) return;
    const srcRows = pred.rows || pred.exits || pred.paths || [];
    const rows = srcRows.map((r) => {
      const raw = r.p ?? r.ratio ?? r.share ?? 0;
      return {
        k: r.k || r.label || r.name || '',
        p: raw > 1 ? raw / 100 : raw,
        eta: r.eta || (r.etaMin != null ? `${r.etaMin}′` : ''),
      };
    });
    const id = pred.id || ('pred-' + (++msgSeq));
    const html = `
      <div class="msg-head">
        <span class="msg-time">${escapeHTML(pred.time || pred.simClock || state.clock.slice(0, 8))}</span>
        <span class="src-chip is-center">中心 Agent</span>
        <span class="cam-chip">预测</span>
        <span class="msg-conf">10min</span>
      </div>
      <div class="msg-body">${linkify(pred.text || '')}</div>
      ${rows.length ? `<div class="msg-pred">${rows.map((r) => `
        <div class="pred-row">
          <span class="pred-k">${escapeHTML(r.k)}</span>
          <span class="pred-bar"><i style="width:${Math.round(r.p * 100)}%"></i></span>
          <span class="pred-v">${Math.round(r.p * 100)}%${r.eta ? ' · ' + escapeHTML(r.eta) : ''}</span>
        </div>`).join('')}</div>` : ''}`;
    let node = el.agentList.querySelector(`[data-mid="${cssEsc(id)}"]`);
    if (node) { node.innerHTML = html; scrollAgent(); }
    else {
      node = document.createElement('div');
      node.className = 'msg';
      node.dataset.mid = id;
      node.innerHTML = html;
      el.agentList.appendChild(node);
      while (el.agentList.children.length > 120) el.agentList.removeChild(el.agentList.firstChild);
      const preds = [...el.agentList.querySelectorAll('.msg')].filter((n) => n.querySelector('.msg-pred'));
      while (preds.length > 3) { preds.shift().remove(); }
      scrollAgent();
    }
    if (pred.text) setSubtitle(pred.text);
  }

  /* ------------------------------------------------------------ 告警 */
  let pulseTimer = 0;
  function showAlert(evt = {}) {
    const level = parseLevel(evt.level ?? evt.severity ?? 3);
    setThreat({ level, name: evt.name || evt.title, trend: evt.trend || evt.text });
    const pulse = $('#vpPulse');
    if (pulse) {
      const pt = evt.screen || evt.point;
      if (pt && Number.isFinite(pt.x) && Number.isFinite(pt.y)) {
        pulse.style.left = (pt.x * 100).toFixed(2) + '%';
        pulse.style.top = (pt.y * 100).toFixed(2) + '%';
      } else {
        pulse.style.left = '52%'; pulse.style.top = '54%';
      }
      pulse.hidden = false;
      pulse.classList.remove('is-in');
      void pulse.offsetWidth;
      pulse.classList.add('is-in');
      clearTimeout(pulseTimer);
      pulseTimer = setTimeout(() => { pulse.hidden = true; }, level >= 4 ? 9000 : 6000);
    }
    if (level >= 4) {
      const tb = $('#threatCard');
      if (tb) { tb.classList.remove('is-flash'); void tb.offsetWidth; tb.classList.add('is-flash'); }
    }
    if (evt.severity === 'bad' || level >= 4) vibrateTop('max');
  }
  function vibrateTop(kind) {
    const s = $('#tbStats');
    if (!s) return;
    s.classList.remove('is-alert');
    void s.offsetWidth;
    s.classList.add('is-alert');
    setTimeout(() => s.classList.remove('is-alert'), 2400);
  }

  /* ------------------------------------------------------------ 证据 */
  function showEvidence(evt = {}) {
    if (!evt) return;
    const camId = normCam(evt.camId || evt.cameraId || evt.camera || evt.cam) || state.activeCam || 'cam-03';
    const camObj = cams.find((c) => c.id === camId);
    const camLabelText = (typeof evt.camera === 'string' && /^CAM/i.test(evt.camera))
      ? evt.camera.toUpperCase()
      : (evt.camLabel || camObj?.label || 'CAM-03');
    const box = normBox(evt.box || evt.cropBox);
    const e = {
      id: evt.id || 'ev-' + Date.now(),
      camera: camId,
      camLabel: camLabelText,
      time: evt.simClock || evt.time || state.clock.slice(0, 8),
      kind: evt.kind || evt.title || evt.type || '高危目标',
      conf: evt.conf ?? evt.confidence ?? null,
      image: evt.image || evt.dataURL || '',
      box,
      detections: Array.isArray(evt.detections) ? evt.detections
        : (Array.isArray(evt.risks) ? evt.risks.map((r) => ({ kind: r.kind, label: r.label || r.kind, conf: r.conf })) : []),
      note: evt.note || evt.crop || '',
    };
    if (!e.image && getCapture) { try { e.image = getCapture(e.camera) || ''; } catch (err) { /* noop */ } }
    state.evidence = e;

    const img = $('#evImg');
    const empty = $('#evEmpty');
    if (img) {
      if (e.image) { img.src = e.image; img.style.display = 'block'; if (empty) empty.hidden = true; }
      else {
        img.removeAttribute('src');
        img.style.display = 'none';
        if (empty) {
          empty.hidden = false;
          const b = empty.querySelector('b'); if (b) b.textContent = '证据帧生成中';
          const sp = empty.querySelector('span'); if (sp) sp.textContent = '已记录事件，等待同源画面回填';
        }
      }
    }
    setText('#evTime', e.time);
    setText('#evKind', e.kind);
    setText('#evCam', e.camLabel);
    setText('#evConf', e.conf != null ? Number(e.conf).toFixed(2) : '—');
    setText('#evDets', e.detections.length ? `${e.detections.length} 个目标` : '1 个目标');
    setText('#evStamp', `${e.camLabel} · ${e.time}`);
    renderBoxes($('#evBoxes'), e.box
      ? [{ box: e.box, label: `${e.kind}${e.conf != null ? ' ' + Number(e.conf).toFixed(2) : ''}`, hot: true }]
      : []);
    const card = $('#evidenceCard');
    if (card) {
      card.classList.remove('is-new', 'is-candidate');
      void card.offsetWidth;
      card.classList.add('is-new');
    }
  }

  /** 高危事件发生前的候选帧：填满证据卡但不写进 state.evidence 的高危链 */
  function showEvidenceCandidate(evt = {}) {
    if (!evt || !evt.dataURL) return;
    if (state.evidence && !state.evidence.candidate) return; // 已有真正高危证据，不覆盖
    const camId = normCam(evt.camera || evt.camId) || 'cam-03';
    const camObj = cams.find((c) => c.id === camId);
    const camLabel = camObj?.label || camId.toUpperCase();
    const e = {
      id: 'cand-' + Date.now(), camera: camId, camLabel,
      time: evt.time || state.clock.slice(0, 8), kind: '候选帧 · 待高危确认',
      conf: null, image: evt.dataURL, box: null, detections: [], note: evt.note || '边缘异常已缓存 · 中心复核中',
      candidate: true,
    };
    state.evidence = e;
    const img = $('#evImg');
    const empty = $('#evEmpty');
    if (img) { img.src = e.image; img.style.display = 'block'; if (empty) empty.hidden = true; }
    setText('#evTime', e.time);
    setText('#evKind', e.kind);
    setText('#evCam', e.camLabel);
    setText('#evConf', '—');
    setText('#evDets', '候选 1 帧');
    setText('#evStamp', `${e.camLabel} · ${e.time} · 候选`);
    renderBoxes($('#evBoxes'), []);
    const card = $('#evidenceCard');
    if (card) card.classList.add('is-candidate');
  }

  function renderBoxes(container, boxes = []) {
    if (!container) return;
    container.innerHTML = '';
    for (const b of boxes) {
      const box = b.box || b;
      if (!Array.isArray(box) || box.length < 4) continue;
      const [x, y, w, h] = box;
      const d = document.createElement('div');
      d.className = 'det-box' + (b.hot || b.kind === 'throw' || b.kind === 'fall' || box[2] > .5 ? ' hot' : '');
      d.style.left = (x * 100) + '%';
      d.style.top = (y * 100) + '%';
      d.style.width = (w * 100) + '%';
      d.style.height = (h * 100) + '%';
      if (b.label && box[3] * 100 > 6) d.innerHTML = `<span>${escapeHTML(b.label)}</span>`;
      container.appendChild(d);
    }
  }

  function openEvidence() {
    const e = state.evidence;
    const modal = $('#evidence-modal');
    if (!modal) return;
    if (!e) { toast('暂无高危证据'); return; }
    $('#evmTitle').textContent = `${e.kind} · ${e.camLabel} · ${e.time}`;
    $('#evmStamp').textContent = '自动截取 · 16:9';
    const img = $('#evmImg');
    if (e.image) { img.src = e.image; img.style.display = 'block'; } else { img.removeAttribute('src'); img.style.display = 'none'; }
    const all = [];
    if (e.box) all.push({ box: e.box, label: e.kind, hot: true });
    (e.detections || []).forEach((d) => { if (Array.isArray(d.box) && d.box.length >= 4) all.push(d); });
    renderBoxes($('#evmBoxes'), all);
    // 2× 裁切
    buildCrop(e);
    // 元数据
    const dl = $('#evmMeta');
    if (dl) {
      const rows = [
        ['事件类型', e.kind],
        ['来源镜头', `${e.camLabel} · ${cams.find((c) => c.id === e.camera)?.zone || '广场'}`],
        ['时间戳', e.time],
        ['置信度', e.conf != null ? Number(e.conf).toFixed(2) : '—'],
        ['检测目标', `${Math.max(1, e.detections.length || all.length)} 个`],
        ['证据来源', '同源 3D 虚拟摄像机'],
      ];
      dl.innerHTML = rows.map(([k, v]) => `<dt>${escapeHTML(k)}</dt><dd>${escapeHTML(String(v))}</dd>`).join('');
    }
    modal.hidden = false;
    document.body.classList.add('is-modal');
  }

  function buildCrop(e) {
    const cropImg = $('#evmCrop');
    const label = $('#evmCropBox');
    if (!cropImg) return;
    const img = $('#evImg');
    const box = e.box || [.55, .3, .2, .35];
    const cx = box[0] + box[2] / 2, cy = box[1] + box[3] / 2;
    let cw = clamp(box[2] * 3.2, .22, .72);
    let ch = cw * 9 / 16;
    const x = clamp(cx - cw / 2, 0, 1 - cw);
    const y = clamp(cy - ch / 2, 0, 1 - ch);
    if (label) label.textContent = `x${(1 / cw).toFixed(1)}`;
    if (!e.image || !img || !img.complete || !img.naturalWidth) { cropImg.removeAttribute('src'); return; }
    const W = 960, H = 540;
    const cv = document.createElement('canvas');
    cv.width = W; cv.height = H;
    const g = cv.getContext('2d');
    g.imageSmoothingQuality = 'high';
    g.drawImage(img, x * img.naturalWidth, y * img.naturalHeight, cw * img.naturalWidth, ch * img.naturalHeight, 0, 0, W, H);
    cropImg.src = cv.toDataURL('image/jpeg', .92);
  }

  function downloadEvidence() {
    const e = state.evidence;
    if (!e || !e.image) { toast('暂无可下载的证据帧'); return; }
    const img = new Image();
    img.onload = () => {
      const W = 1280, H = 720;
      const cv = document.createElement('canvas');
      cv.width = W; cv.height = H;
      const g = cv.getContext('2d');
      g.drawImage(img, 0, 0, W, H);
      // 框
      const all = (e.detections && e.detections.length) ? e.detections : (e.box ? [{ box: e.box, label: e.kind, hot: true }] : []);
      g.lineWidth = 3;
      all.forEach((b) => {
        const [x, y, w, h] = b.box;
        g.strokeStyle = b.hot || b.kind !== 'person' ? '#FF5A3C' : '#FFD166';
        g.strokeRect(x * W, y * H, w * W, h * H);
        const text = b.label || b.kind || 'target';
        g.font = '600 15px -apple-system,"PingFang SC",monospace';
        const tw = g.measureText(text).width + 12;
        g.fillStyle = g.strokeStyle;
        g.fillRect(x * W, y * H - 20, tw, 20);
        g.fillStyle = '#fff';
        g.fillText(text, x * W + 6, y * H - 5);
      });
      // 页脚水印
      g.fillStyle = 'rgba(12,20,32,.78)';
      g.fillRect(0, H - 44, W, 44);
      g.fillStyle = '#fff';
      g.font = '600 17px -apple-system,"PingFang SC",sans-serif';
      g.fillText(`Video Arts · 巴黎公共安全 · ${e.camLabel} · ${e.time} · ${e.kind}`, 18, H - 16);
      g.textAlign = 'right';
      g.fillStyle = 'rgba(255,255,255,.6)';
      g.font = '500 12px ui-monospace,monospace';
      g.fillText('SIMULATION 推演数据', W - 18, H - 16);
      const a = document.createElement('a');
      a.download = `paris-evidence-${e.camLabel}-${e.time.replace(/:/g, '')}.jpg`;
      a.href = cv.toDataURL('image/jpeg', .92);
      a.click();
      toast('证据图已导出');
    };
    img.src = e.image;
  }

  /* ------------------------------------------------------------ 建议 */
  function recoData(item, payload = {}) {
    const prio = prioOf(item.horizon ?? item.priority ?? item.prio ?? payload.priority);
    return {
      prio,
      action: item.title || item.action || '处置动作',
      basis: item.rationale || item.basis || payload.basisText || '当前态势',
      risk: item.risk || (Array.isArray(item.sideEffects) ? item.sideEffects.join('；') : item.sideEffects) || '',
      eta: item.eta || item.etaMin || '',
      conf: item.confidence ?? payload.confidence,
      raw: item,
    };
  }
  function recoMarkup(d) {
    const etaText = d.eta == null || d.eta === '' ? '' : (/[′'’]|min|分/.test(String(d.eta)) ? String(d.eta) : `${d.eta}′`);
    return `
      <div class="reco-h">
        <span class="prio p${d.prio}">${PRIO_LABEL[d.prio] || '建议'}</span>
        <b class="reco-act">${escapeHTML(d.action)}</b>
        <span class="reco-eta">${etaText ? 'ETA ' + escapeHTML(etaText) : ''}</span>
      </div>
      <div class="reco-basis">依据 ${escapeHTML(String(d.basis || '当前态势'))}</div>
      <div class="reco-f">
        <span class="reco-risk">${d.risk ? '副作用：' + escapeHTML(String(d.risk)) : (d.conf != null ? '置信度 ' + Number(d.conf).toFixed(2) : '待评估')}</span>
        <button class="reco-run" type="button">执行</button>
      </div>`;
  }
  function bindReco(node, d) {
    const run = node.querySelector('.reco-run');
    if (!run) return;
    run.addEventListener('click', () => {
      if (run.disabled) return;
      run.disabled = true;
      run.textContent = '下发中…';
      emit('command', { text: d.action, source: 'reco', rec: d.raw });
      setTimeout(() => {
        run.textContent = '已下发';
        run.disabled = true;
        pushAgentMessage({ source: 'command', cam: null, text: `已下发处置：<b>${escapeHTML(d.action)}</b>，等待现场回执。`, time: state.clock.slice(0, 8) });
      }, 900);
    });
  }
  function showRecommendation(payload = {}) {
    if (!el.recoList) return;
    const items = Array.isArray(payload.items) && payload.items.length ? payload.items : [payload];
    items.forEach((item, i) => {
      const d = recoData(item, payload);
      const key = String(item.id || payload.id || ('r' + i));
      const node = recoRecords.get(key);
      if (node) {
        node.dataset.prio = String(d.prio);
        node.innerHTML = recoMarkup(d);
        bindReco(node, d);
        return;
      }
      const n = document.createElement('article');
      n.className = 'reco';
      n.dataset.prio = String(d.prio);
      n.dataset.id = key;
      n.innerHTML = recoMarkup(d);
      bindReco(n, d);
      el.recoList.appendChild(n);
      recoRecords.set(key, n);
    });
    if (el.recoEmpty) el.recoEmpty.hidden = true;
    const count = el.recoList.querySelectorAll('.reco').length;
    if (el.recoCount) el.recoCount.textContent = count;
    while (el.recoList.querySelectorAll('.reco').length > 8) {
      const first = el.recoList.querySelector('.reco');
      recoRecords.delete(first.dataset.id);
      first.remove();
    }
    el.recoList.scrollTop = el.recoList.scrollHeight;
    if (payload.text) setSubtitle(payload.text);
  }

  /* ------------------------------------------------------------ 时间轴/阶段 */
  function setPhase(input = {}) {
    const n = phases.length || 6;
    let index = Number.isFinite(input.index) ? input.index : -1;
    const id = input.id || input.phase?.id || (typeof input.phase === 'string' ? input.phase : null);
    if (index < 0 && id) index = phases.findIndex((p) => p.id === id);
    if (index < 0 && Number.isFinite(input.start)) {
      let acc = 0;
      index = phases.length - 1;
      for (let i = 0; i < phases.length; i++) { if (input.start < acc + phases[i].dur) { index = i; break; } acc += phases[i].dur; }
    }
    if (index < 0) index = 0;
    const ph = input.phase && typeof input.phase === 'object' ? input.phase : (phases[index] || {});
    state.phaseIndex = index;
    setText('#threatStage', `阶段 ${Math.min(index + 1, n)}/${n}`);
    const label = `${Math.min(index + 1, n)}/${n} ${ph.name || phases[index]?.name || ''}`;
    const bb = $('#bbStage');
    if (bb) bb.textContent = label;
    $$('#prStages .pr-stage').forEach((b, i) => b.classList.toggle('on', i === index));
    $$('#bbTicks i').forEach((b, i) => b.classList.toggle('is-done', i <= index));
  }

  function setTimeline({ t = 0, total: tot = total, clock, phaseIndex = 0 } = {}) {
    state.timelineT = t;
    const pct = clamp((t / (tot || total)) * 100, 0, 100);
    if (el.bbFill) el.bbFill.style.width = pct + '%';
    if (el.bbHead) el.bbHead.style.left = pct + '%';
    const tl = $('#bbFill');
    if (tl) tl.style.transition = 'width .4s linear';
    const mf = $('#monFill'), mp = $('#monPlay');
    if (mf) mf.style.width = pct + '%';
    if (mp) mp.style.left = pct + '%';
    if (clock) setClock(clock);
    state.t = t;
    state.phaseIndex = phaseIndex;
  }

  function buildTicks() {
    if (!el.bbTicks) return;
    el.bbTicks.innerHTML = '';
    let acc = 0;
    phases.forEach((p, i) => {
      if (i > 0) {
        const n = document.createElement('i');
        n.style.left = clamp((acc / total) * 100, 0, 100) + '%';
        el.bbTicks.appendChild(n);
      }
      acc += p.dur || 0;
    });
  }

  /* ------------------------------------------------------------ 指令台 */
  function submitCommand(text, source = 'input') {
    text = (text || '').trim();
    if (!text) return;
    pushAgentMessage({ source: 'command', cam: null, text: `<b>${escapeHTML(text)}</b>`, time: state.clock.slice(0, 8) });
    const localExact = /^(调取\s*CAM-\d{2}|预测\s*10\s*分钟人流|调度(?:最近)?警力|封闭(?:地铁口|地铁\s*B\s*口|东口|出口)|补盲(?:\s*B-\d{2})?|回放(?:冲突|冲突时段)?|标定盲区|生成报告|广播疏导)$/i;
    if (source === 'input' && !localExact.test(text)) emit('ask', { text });
    else emit('command', { text, source: source === 'input' ? 'input' : 'chip' });
  }

  function setCommandBusy(busy) {
    if (el.cmdSend) {
      el.cmdSend.disabled = !!busy;
      el.cmdSend.classList.toggle('is-busy', !!busy);
      el.cmdSend.innerHTML = busy
        ? '<svg class="ic"><use href="#i-refresh"/></svg>'
        : '<svg class="ic"><use href="#i-send"/></svg>';
    }
    if (el.cmdInput) el.cmdInput.disabled = !!busy;
    $$('#cmdChips .cmd-chip').forEach((b) => b.classList.toggle('is-busy', !!busy));
  }

  /* ------------------------------------------------------------ 字幕 */
  let subTimer = 0;
  function setSubtitle(text) {
    if (!el.bbSub || text == null || String(text).trim() === '') return;
    el.bbSub.textContent = text;
    el.bbSub.classList.remove('is-new');
    void el.bbSub.offsetWidth;
    el.bbSub.classList.add('is-new');
    if (el.bubble) el.bubble.classList.remove('is-off');
    clearTimeout(subTimer);
    subTimer = setTimeout(() => { if (el.bubble) el.bubble.classList.add('is-off'); }, 4200);
  }

  /* ------------------------------------------------------------ toast */
  function toast(text, kind = 'info') {
    if (!el.toasts) return;
    const n = document.createElement('div');
    n.className = 'toast';
    n.innerHTML = `<i class="dot ${kind === 'bad' ? 'bad' : kind === 'ok' ? 'ok' : 'brand'}"></i><span>${escapeHTML(text)}</span>`;
    el.toasts.appendChild(n);
    setTimeout(() => { n.classList.add('is-out'); setTimeout(() => n.remove(), 220); }, 3400);
  }

  /* ------------------------------------------------------------ 相机 modal */
  function renderCameraBrief(brief) {
    if (!brief) return;
    state.activeBrief = brief;
    const pn = $('#monPersons');
    if (pn) { pn.textContent = String(brief.persons ?? 0); pn.title = '当前帧可见 YOLOX person 框，不是全场人数'; }
    setText('#monRisk', brief.riskLabel || '—');
    setText('#monReportTime', `${brief.clock || state.clock.slice(0, 8)} · ${brief.phaseName || ''}`);
    setText('#monReportSum', brief.summary || '当前时刻本路暂无可用简报。');
    const obs = $('#monReportObs');
    if (obs) {
      obs.innerHTML = (brief.observations || []).map((o) =>
        `<div class="msr-o"><b>${escapeHTML(o.k)}</b><span>${escapeHTML(o.v)}</span></div>`).join('');
    }
    setText('#monReportAdvice', brief.advice || '保持本路连续观察。');
    setText('#monReportSrc', brief.sourceNote || '真实画面 · YOLOX · 人工标注');
    const rb = $('#monReportBtn');
    if (rb && !rb.__bound) {
      rb.__bound = true;
      rb.addEventListener('click', () => openCameraReport(state.activeCam));
    }
  }

  function openCameraReport(camId) {
    const brief = state.activeBrief || (getCameraBrief ? getCameraBrief(camId) : null);
    if (!brief) { toast('本路简报尚未就绪'); return; }
    let logo = '';
    try { logo = new URL('../assets/logo.png?v=20261124f', location.href).href; } catch (e) { /* noop */ }
    const obs = (brief.observations || []).map((o) => `<li><b>${escapeHTML(o.k)}</b>${escapeHTML(o.v)}</li>`).join('');
    const evs = (brief.events || []).map((x) => `<span>${escapeHTML(x)}</span>`).join('');
    const w = window.open('', '_blank', 'width=920,height=1040');
    if (!w) { toast('浏览器拦截了报告窗口'); return; }
    w.document.write(`<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<title>${escapeHTML(brief.label)} · 本路实时简报</title>
<style>
:root{--brand:#0A59F7;--ink:#1D2433;--muted:#667085;--line:rgba(16,24,40,.08);--bg:#F1F3F5}
*{box-sizing:border-box}body{margin:0;background:var(--bg);font:13px/1.7 -apple-system,"PingFang SC","Microsoft YaHei",sans-serif;color:var(--ink)}
.page{max-width:820px;margin:26px auto;background:#fff;border-radius:14px;padding:34px 38px;box-shadow:0 12px 34px rgba(16,24,40,.08)}
header{display:flex;align-items:center;justify-content:space-between;gap:16px;padding-bottom:18px;border-bottom:1px solid var(--line)}
header img{height:32px}header .t{font-size:11px;color:var(--muted);letter-spacing:.06em}
h1{font-size:23px;letter-spacing:-.02em;margin:24px 0 4px}h1 small{font-size:13px;color:var(--muted);font-weight:400;margin-left:8px}
.meta{font-size:12px;color:var(--muted)}section{margin-top:24px}h2{font-size:13px;letter-spacing:.04em;margin:0 0 8px;color:var(--brand)}
.summary{font-size:14px;background:#F6F8FC;border-left:3px solid var(--brand);padding:12px 14px;border-radius:0 8px 8px 0}
ul{margin:0;padding-left:0;list-style:none}li{display:flex;gap:10px;padding:7px 0;border-bottom:1px dashed var(--line);font-size:12.5px}li b{width:58px;flex:none;color:var(--muted);font-weight:500}
.advice{font-size:13px;color:#0A59F7;background:#EAF1FF;border-radius:8px;padding:11px 13px}
.note{font-size:11px;color:var(--muted);line-height:1.8}
.tags span{display:inline-block;margin:2px 5px 2px 0;padding:2px 8px;border-radius:5px;background:#F1F4F9;font-size:11px;color:#475467}
.tools{position:fixed;right:22px;bottom:22px;display:flex;gap:8px}.tools button{height:36px;padding:0 14px;border-radius:9px;border:1px solid var(--line);background:#fff;font:inherit;cursor:pointer}.tools .p{background:var(--brand);color:#fff;border:0}
footer{margin-top:28px;padding-top:12px;border-top:1px solid var(--line);font-size:10.5px;color:var(--muted);display:flex;justify-content:space-between;gap:12px}
@media print{body{background:#fff}.page{box-shadow:none;margin:0;max-width:none;padding:0}.tools{display:none}}
</style></head><body><div class="page">
<header><div><img src="${logo}" alt="Video Arts"></div><div class="t">VIDEO ARTS · 本路实时简报</div></header>
<h1>${escapeHTML(brief.label)} · ${escapeHTML(brief.name || '')}<small>${escapeHTML(brief.phaseName || '')}</small></h1>
<div class="meta">时间 ${escapeHTML(brief.clock || '')}　|　位置 ${escapeHTML(brief.zone || '—')}　|　机型 ${escapeHTML(brief.model || '—')}<br>源：真实画面 · 边缘 YOLOX-S 实时检测 · 素材标注为人工目视</div>
<section><h2>实时摘要</h2><div class="summary">${escapeHTML(brief.summary || '')}</div></section>
<section><h2>本路观察</h2><ul>${obs}</ul></section>
${evs ? `<section><h2>本路素材标注</h2><div class="tags">${evs}</div></section>` : ''}
<section><h2>处置建议</h2><div class="advice">${escapeHTML(brief.advice || '')}</div></section>
<section><h2>口径与限制</h2><p class="note">${escapeHTML(brief.limitations || '')}</p></section>
<footer><span>Video Arts · 巴黎公共安全演示</span><span>${escapeHTML(brief.camera || '')} · ${escapeHTML(brief.clock || '')}</span></footer>
</div><div class="tools"><button class="p" id="rptPrint">打印 / 保存 PDF</button><button id="rptClose">关闭</button></div></body></html>`);
    w.document.close();
    try {
      w.document.getElementById('rptPrint')?.addEventListener('click', () => w.print());
      w.document.getElementById('rptClose')?.addEventListener('click', () => w.close());
    } catch (e) { /* noop */ }
    w.focus();
  }

  function openCamera(camId) {
    camId = normCam(camId) || cams[0]?.id;
    if (!camId) return;
    const cam = cams.find((c) => c.id === camId);
    if (!cam) return;
    const modal = $('#camera-modal');
    if (!modal) return;
    state.activeCam = camId;
    $$('.feed-tile').forEach((t) => t.classList.toggle('is-active', t.dataset.cam === camId));
    camNodes.forEach((n, id) => n.classList.toggle('is-active', id === camId));

    const stage = $('#monCanvas');
    stage.innerHTML = '';
    const cv = feedCanvas.get(camId);
    const slot = el.feedRow?.querySelector(`.feed-tile[data-cam="${camId}"] .feed-slot`);
    if (slot) slot.classList.add('is-out');
    if (cv) {
      stage.appendChild(cv);
      cv.style.width = '100%';
      cv.style.height = '100%';
      cv.style.objectFit = 'cover';
    }
    $('#monCam').textContent = cam.label;
    $('#monName').textContent = cam.name || '';
    $('#monTag').textContent = `实时 · 640×360 · 边缘 YOLOX-S`;
    $('#monZone').textContent = cam.zone || '—';
    $('#monModel').textContent = cam.model || '—';
    const initialBrief = getCameraBrief ? getCameraBrief(camId) : null;
    if (initialBrief) renderCameraBrief(initialBrief);
    else {
      $('#monPersons').textContent = '—';
      $('#monRisk').textContent = state.threat >= 3 ? '高' : state.threat === 2 ? '关注' : '低';
    }
    $('#monHudCam').textContent = cam.label;
    $('#monBoxes').innerHTML = '';
    lastBoxKey = '';
    modal.hidden = false;
    document.body.classList.add('is-modal');
    // 轮询检测框
    clearInterval(camPoll);
    camPoll = setInterval(() => {
      if (modal.hidden) { clearInterval(camPoll); return; }
      const dets = getDetections ? (getDetections(camId) || []) : [];
      const kindOf = (d) => d.kind || d.cls || d.label || 'target';
      const key = dets.map((d) => kindOf(d)).join('|');
      if (key !== lastBoxKey) {
        lastBoxKey = key;
        renderBoxes($('#monBoxes'), dets.map((d) => ({ ...d, kind: kindOf(d), hot: kindOf(d) !== 'person' })));
      }
      const brief = getCameraBrief ? getCameraBrief(camId) : null;
      if (brief) renderCameraBrief(brief);
      const persons = dets.filter((d) => kindOf(d) === 'person').length;
      const pn = $('#monPersons');
      if (pn && !brief) pn.textContent = String(persons);
      const md = $('#monDets');
      if (md) {
        const counts = {};
        dets.forEach((d) => { const k = kindOf(d); counts[k] = (counts[k] || 0) + 1; });
        md.innerHTML = Object.entries(counts).map(([k, v]) => `<div class="ms-det"><span>${escapeHTML(k)}</span><code>×${v}</code></div>`).join('') || '<div class="ms-det"><span>当前帧未检出稳定目标</span><code>—</code></div>';
      }
    }, 420);
    emit('camera', camId);
  }

  function closeCamera() {
    const modal = $('#camera-modal');
    if (!modal || modal.hidden) return;
    modal.hidden = true;
    clearInterval(camPoll);
    const camId = state.activeCam;
    const cv = feedCanvas.get(camId);
    const tile = el.feedRow?.querySelector(`.feed-tile[data-cam="${camId}"] .feed-slot`);
    if (cv && tile) tile.insertBefore(cv, tile.firstChild);
    if (cv) { cv.style.width = ''; cv.style.height = ''; cv.style.objectFit = ''; }
    el.feedRow?.querySelectorAll('.feed-slot.is-out').forEach((n) => n.classList.remove('is-out'));
    state.activeCam = null;
    $$('.feed-tile').forEach((t) => t.classList.remove('is-active'));
    $$('.mon-boxes').forEach((n) => { n.innerHTML = ''; });
    syncModalClass();
  }

  function closeEvidence() {
    const modal = $('#evidence-modal');
    if (modal) modal.hidden = true;
    syncModalClass();
  }
  function closeAllModals() { closeCamera(); closeEvidence(); }
  function syncModalClass() {
    const open = !$('#camera-modal')?.hidden || !$('#evidence-modal')?.hidden;
    document.body.classList.toggle('is-modal', open);
  }

  /* ------------------------------------------------------------ presenter */
  function openPresenter(force) {
    const p = el.presenter;
    if (!p) return;
    state.presenterOpen = force != null ? !!force : p.hidden;
    p.hidden = !state.presenterOpen;
    emit('presenter', { action: 'toggle', open: state.presenterOpen });
  }
  function setPresenterState(patch = {}) {
    if (patch.playing != null) {
      state.playing = !!patch.playing;
      const b = $('#prPlay');
      if (b) b.innerHTML = state.playing
        ? '<svg class="ic ic-sm"><use href="#i-pause"/></svg><span>暂停</span>'
        : '<svg class="ic ic-sm"><use href="#i-play"/></svg><span>继续</span>';
    }
    if (patch.speed != null) {
      state.speed = patch.speed;
      $$('#prSpeed button').forEach((b) => b.classList.toggle('on', Number(b.dataset.speed) === patch.speed));
    }
    if (patch.muted != null) setMuted(patch.muted);
    if (patch.phaseIndex != null) {
      $$('#prStages .pr-stage').forEach((b, i) => b.classList.toggle('on', i === patch.phaseIndex));
    }
  }

  function setMuted(muted) {
    state.muted = !!muted;
    const btn = $('#btnMute');
    if (btn) {
      btn.innerHTML = state.muted
        ? '<svg class="ic"><use href="#i-mute"/></svg>'
        : '<svg class="ic"><use href="#i-volume"/></svg>';
      btn.classList.toggle('is-on', state.muted);
      btn.title = state.muted ? '取消静音 (M)' : '静音 (M)';
    }
    const pm = $('#prMute');
    if (pm) pm.innerHTML = state.muted
      ? '<svg class="ic ic-sm"><use href="#i-mute"/></svg><span>已静音</span>'
      : '<svg class="ic ic-sm"><use href="#i-volume"/></svg><span>静音</span>';
  }

  function buildPresenterStages() {
    const box = $('#prStages');
    if (!box) return;
    box.innerHTML = '';
    phases.forEach((p, i) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'pr-stage';
      b.dataset.index = String(i);
      b.innerHTML = `<b>${i + 1}</b>${escapeHTML(p.name)}`;
      b.addEventListener('click', () => {
        emit('presenter', { action: 'jump', index: i, phase: p });
        setPhase({ index: i, phase: p });
        setPresenterState({ playing: true, phaseIndex: i });
      });
      box.appendChild(b);
    });
  }

  /* ------------------------------------------------------------ 图层 */
  function setLayer(name, on) {
    const chip = el.viewport?.querySelector(`.layer-chip[data-layer="${name}"]`);
    if (chip) { chip.classList.toggle('on', !!on); chip.setAttribute('aria-pressed', String(!!on)); }
  }

  /* ------------------------------------------------------------ 场景降级 */
  function setSceneReady(ready) {
    const real = $('#scene-canvas');
    const fb = $('#scene-fallback');
    if (real) real.hidden = !ready;
    if (fb) fb.hidden = !!ready;
  }
  function setSceneStatus(kind) {
    const deg = $('#vpDegraded');
    const txt = $('#vpDegradedText');
    if (!deg) return;
    // 仅当真实三维场景还没接管时显示；sceneReal 或 GLB 就绪后一律隐藏
    const real = kind === 'scene' || kind === 'ready';
    deg.hidden = real;
    if (!real && txt) txt.textContent = '场景加载中 · 简化模型';
  }
  function setMetricsSource(src) {
    const badge = $('#auditEst');
    const method = $('#auditMethod');
    if (src === 'live') {
      if (badge) badge.hidden = true;
      if (method) method.textContent = '视锥求交 · 实时';
    } else {
      if (badge) { badge.hidden = false; badge.textContent = '估算'; }
      if (method) method.textContent = '几何估算';
    }
  }
  function setFeedOnline(text, state) {
    const n = $('#feedOnline');
    if (n) n.textContent = text;
    const dot = $('#feeds .fh-online .dot');
    if (dot) dot.className = 'dot ' + (state === 'off' ? 'bad' : state === 'warn' ? 'warn' : 'ok');
  }

  /* ------------------------------------------------------------ 首屏接入 */
  function buildIntroCams() {
    const box = $('#introCams');
    if (!box) return;
    box.innerHTML = '';
    cams.forEach((cam, i) => {
      const row = document.createElement('div');
      row.className = 'icam';
      row.dataset.cam = cam.id;
      row.innerHTML = `<i class="iled"></i><b>${cam.label}</b><span>${escapeHTML((cam.name || '').split(' · ')[0])}</span><i>等待</i>`;
      box.appendChild(row);
    });
    const n = $('#introCamCount');
    if (n) n.textContent = `0/${cams.length || 8}`;
  }

  let introResolve = null;
  let introHold = false;
  function setIntroHold(v) { introHold = !!v; }
  function runIntro() {
    const intro = $('#intro');
    if (!intro) return Promise.resolve();
    if (state.introDone) return Promise.resolve();
    return new Promise((resolve) => {
      introResolve = resolve;
      const camRows = $$('#introCams .icam');
      const checks = $$('#introChecks .icheck');
      const bar = $('#introBar');
      const hint = $('#introHint');
      const enter = $('#introEnter');
      const count = $('#introCamCount');
      let camsDone = 0, checksDone = 0, finished = false;
      const totalSteps = camRows.length + checks.length;
      let done = 0;
      const bump = () => { done++; if (bar) bar.style.width = Math.round((done / totalSteps) * 100) + '%'; };

      enter.addEventListener('click', () => finish(true), { once: true });

      const camTimers = [];
      camRows.forEach((row, i) => {
        const tm = setTimeout(() => {
          row.classList.add('on');
          row.querySelector('i:last-child').textContent = '已连接';
          camsDone++;
          if (count) count.textContent = `${camsDone}/${camRows.length}`;
          bump();
          if (camsDone === camRows.length && hint) hint.textContent = '视频通道就绪 · 模型自检中';
        }, 260 + i * 190);
        camTimers.push(tm);
      });
      const checkTimers = [];
      checks.forEach((row, i) => {
        const tm = setTimeout(() => {
          row.classList.add('on');
          const st = row.querySelector('b');
          if (st) st.textContent = ['OK', 'OK', 'OK', 'OK', 'OK'][i] || 'OK';
          checksDone++; bump();
          if (checksDone === checks.length && hint) hint.textContent = '自检完成 · 进入指挥台';
        }, 1100 + i * 240);
        checkTimers.push(tm);
      });

      function finish(byUser) {
        if (finished) return;
        finished = true;
        camTimers.forEach(clearTimeout); checkTimers.forEach(clearTimeout);
        if (bar) bar.style.width = '100%';
        if (enter) enter.disabled = true;
        intro.classList.add('is-out');
        setTimeout(() => { intro.hidden = true; }, 360);
        state.introDone = true;
        if (introResolve) introResolve();
        introResolve = null;
        emit('intro', { byUser: !!byUser });
      }
      // 自动进入：3.2s（彩排模式 ?intro=hold 时保持，等待手动进入）
      if (!introHold) setTimeout(() => finish(false), 3200);
    });
  }
  function skipIntro() {
    const intro = $('#intro');
    if (!intro || state.introDone) return;
    intro.classList.add('is-out');
    setTimeout(() => { intro.hidden = true; }, 200);
    state.introDone = true;
    if (introResolve) { introResolve(); introResolve = null; }
  }
  function markIntroCheck(key, ok = true) {
    const row = $(`#introChecks .icheck[data-k="${key}"]`);
    if (!row) return;
    row.classList.add(ok ? 'on' : 'fail');
    const b = row.querySelector('b');
    if (b) b.textContent = ok ? 'OK' : '降级';
  }

  function captureFallback(camId) {
    try { return (getCapture && getCapture(normCam(camId) || camId)) || ''; } catch (e) { return ''; }
  }
  function bindReportFrame(frame) {
    try {
      const d = frame.contentDocument;
      if (!d) return;
      d.getElementById('rptPrint')?.addEventListener('click', () => { try { frame.contentWindow.print(); } catch (e) { /* noop */ } });
      d.getElementById('rptDownload')?.addEventListener('click', () => exportReportHTML());
      d.getElementById('rptClose')?.addEventListener('click', () => closeReport());
    } catch (e) { /* noop */ }
  }

  function showReport(payload = {}) {
    // 报告优先于相机回放/证据弹窗，避免报告抽屉被 modal 挡住
    try { closeCamera(); closeEvidence(); } catch (e) { /* noop */ }
    state.reportPayload = payload;
    const html = reportHTML(payload);
    state.reportHtml = html;
    const frame = $('#rdFrame');
    if (frame) {
      frame.onload = () => bindReportFrame(frame);
      frame.srcdoc = withReportDisplayCSS(html);
    }
    const d = payload.data || {};
    const range = $('#rdRange');
    if (range) {
      range.textContent = d.clockStart && d.clockEnd ? `${d.clockStart}–${d.clockEnd}` : (d.id || '推演复盘');
    }
    const drawer = $('#reportDrawer');
    if (drawer) drawer.hidden = false;
    document.body.classList.add('has-report');
    toast('复盘报告已生成 · 可导出', 'ok');
    const ev = Array.isArray(d.evidence) ? d.evidence.length : payload.evidenceCount;
    const summary = payload.summary
      || `复盘报告已生成${ev != null ? `：${ev} 条证据` : ''}，含事件时间线、处置评估与补盲建议，可导出 HTML 或打印。`;
    pushAgentMessage({ source: 'center', cam: null, text: summary, id: 'report-' + (d.id || Date.now()), time: state.clock.slice(0, 8) });
    setSubtitle(summary);
  }

  function openReport() {
    const drawer = $('#reportDrawer');
    if (!drawer) return;
    if (!state.reportHtml) {
      const html = reportHTML({ data: { id: null }, pending: true });
      state.reportHtml = html;
      const range = $('#rdRange');
      if (range) range.textContent = '尚未生成';
    }
    const frame = $('#rdFrame');
    if (frame) frame.onload = () => bindReportFrame(frame);
    if (frame && frame.srcdoc !== withReportDisplayCSS(state.reportHtml)) {
      frame.srcdoc = withReportDisplayCSS(state.reportHtml);
    } else if (frame && !frame.srcdoc) {
      frame.srcdoc = withReportDisplayCSS(state.reportHtml);
    }
    drawer.hidden = false;
    document.body.classList.add('has-report');
  }
  function closeReport() {
    const drawer = $('#reportDrawer');
    if (drawer) drawer.hidden = true;
    document.body.classList.remove('has-report');
  }
  function exportReportHTML() {
    const p = state.reportPayload;
    if (p && typeof p.download === 'function') {
      try {
        const r = p.download('download');
        if (r && r.ok !== false) { toast('报告 HTML 已导出'); return; }
      } catch (e) { /* fallthrough */ }
    }
    const html = state.reportHtml;
    if (!html) { toast('暂无可导出的报告', 'bad'); return; }
    const d = (state.reportPayload?.data) || {};
    const name = `Republique-report-${String(d.id || 'demo').replace(/[^A-Za-z0-9_-]/g, '')}.html`;
    try {
      const blob = new Blob([html], { type: 'text/html;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url; a.download = name; a.rel = 'noopener';
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(url), 5000);
      toast('报告 HTML 已导出');
    } catch (err) { toast('导出失败：' + (err?.message || err), 'bad'); }
  }
  function printReport() {
    const p = state.reportPayload;
    if (p && typeof p.print === 'function') {
      try { p.print(); return; } catch (e) { /* fallthrough */ }
    }
    const f = $('#rdFrame');
    try {
      if (f && f.contentWindow) { f.contentWindow.focus(); f.contentWindow.print(); return; }
    } catch (e) { /* fallthrough */ }
    window.print();
  }

  function withReportDisplayCSS(html) {
    // 抽屉里已有导出/打印按钮，隐藏报告正文自带的按钮条（仅显示层，导出仍是原文件）
    const css = '<style>.tools{display:none!important}</style>';
    return html.includes('</head>') ? html.replace('</head>', css + '</head>') : html + css;
  }

  function reportHTML(payload = {}) {
    if (payload.html && /<html[\s>]/i.test(payload.html)) return payload.html;
    if (payload.pending) return pendingReportHTML();
    return buildReportHTML(payload);
  }

  function pendingReportHTML() {
    return `<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>复盘报告 · 待生成</title>
<style>
 body{margin:0;background:#F1F3F5;font:13px/1.7 -apple-system,BlinkMacSystemFont,'PingFang SC','Microsoft YaHei',sans-serif;color:#1A1C1F}
 .wrap{max-width:720px;margin:0 auto;padding:56px 28px}
 .card{background:#fff;border-radius:18px;box-shadow:0 10px 34px rgba(31,45,61,.08);padding:34px 36px}
 h1{font-size:19px;margin:0 0 8px;letter-spacing:-.02em}
 p{color:#4B5563;margin:7px 0;font-size:12.5px}
 .hint{background:#F7F8FA;border-radius:10px;padding:12px 14px;font-size:12px;color:#475467;margin-top:16px}
 .tag{display:inline-block;font-size:10px;color:#A85517;background:#FDF1E6;border-radius:5px;padding:2px 7px;margin-bottom:14px}
</style></head><body><div class="wrap"><div class="card">
<span class="tag">SIMULATION · 推演</span>
<h1>事件复盘报告尚未生成</h1>
<p>本次推演还没有到达复盘节点。报告会在「收拢复盘」阶段自动生成，也可以在下方指令台输入「生成报告」。</p>
<div class="hint">报告内容包含：事件时间线 · 关键证据帧 · 处置评估 · 覆盖与盲区改进建议 · 局限声明。全部数字来自运行时 metrics / detections。</div>
</div></div></body></html>`;
  }

  function buildReportHTML(payload = {}) {
    const d = payload.data || payload || {};
    const esc = escapeHTML;
    const evidence = (Array.isArray(d.evidence) ? d.evidence : []).filter((e) => e && (e.dataURL || e.image)).slice(0, 6);
    const evHTML = evidence.length
      ? evidence.map((e, i) => `
        <figure class="ev">
          <img src="${esc(e.dataURL || e.image)}" alt="证据 ${i + 1}">
          <figcaption><b>${esc(e.title || e.kind || '证据')}</b><span class="mono">${esc(e.camera || e.camLabel || '')} · ${esc(e.simClock || e.time || '')} · ${e.confidence != null ? Number(e.confidence).toFixed(2) : ''}</span></figcaption>
        </figure>`).join('')
      : '<p class="muted">本场未固化高危证据帧。</p>';
    const timeline = Array.isArray(d.timeline) ? d.timeline : [];
    const timeHTML = timeline.length
      ? timeline.slice(0, 22).map((t) => `
        <tr><td class="mono">${esc(t.simClock || t.clock || '')}</td><td>${esc(t.kind || t.type || '')}</td><td>${esc(t.text || t.title || '')}</td></tr>`).join('')
      : '<tr><td colspan="3" class="muted">暂无时间线记录。</td></tr>';
    const recs = Array.isArray(d.recommendations) ? d.recommendations : [];
    const recHTML = recs.length
      ? recs.slice(0, 12).map((r) => `
        <tr><td><span class="prio">${esc(r.horizon === 'immediate' ? '立即' : r.horizon === 'shortTerm' ? '短期' : '中期')}</span></td>
        <td>${esc(r.title || r.action || '')}</td><td class="muted">${esc(r.rationale || '')}</td><td>${esc(r.eta || '')}</td></tr>`).join('')
      : '<tr><td colspan="4" class="muted">本场未生成处置建议。</td></tr>';
    const spots = (d.coverage && Array.isArray(d.coverage.blindSpots)) ? d.coverage.blindSpots : [];
    const spotHTML = spots.length
      ? spots.map((b) => `<tr><td class="mono">${esc(b.id || '')}</td><td>${esc(b.name || '')}</td><td>${esc(b.reason || '')}</td><td class="mono">${b.area || '—'}㎡</td><td>${b.covered ? '已部署' : '待补盲'}</td></tr>`).join('')
      : '<tr><td colspan="5" class="muted">无盲区数据。</td></tr>';
    const limitations = Array.isArray(d.limitations) && d.limitations.length ? d.limitations : [
      '本报告为演示分析：画面来自公开新闻/现场素材（演示引用），不是本项目拍摄；检测为 YOLOX-S，行为/事件标签为人工校对；覆盖/轨迹为数字孪生空间索引。',
      '报告数字在生成时从运行时 metrics / detections 读取，场景未就绪时会显式标注估算。',
    ];
    const cov = d.coverage || {};
    const kpis = [
      ['时间范围', `${d.clockStart || '18:20:00'} – ${d.clockEnd || state.clock}`],
      ['峰值在场', d.personsPeak != null ? `${d.personsPeak} 人` : '—'],
      ['风险峰值', d.riskPeak || '—'],
      ['证据帧', `${evidence.length} 张`],
      ['有效覆盖', cov.coveredPct != null ? `${cov.coveredPct}%` : '—'],
      ['盲区占比', cov.blindPct != null ? `${cov.blindPct}%` : '—'],
    ].map(([k, v]) => `<div class="kpi"><div class="k">${esc(k)}</div><div class="v mono">${esc(v)}</div></div>`).join('');
    return `<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>事件复盘报告 · 巴黎共和国广场</title>
<style>
 :root{--brand:#0A59F7;--danger:#E84026;--warn:#ED6F21;--ok:#64BB5C;--ink:#1A1C1F;--ink2:#4B5563;--muted:#8A94A1;--line:#E6EAEE}
 *{box-sizing:border-box}
 body{margin:0;background:#F1F3F5;color:var(--ink);font:13px/1.65 -apple-system,BlinkMacSystemFont,'PingFang SC','Microsoft YaHei',sans-serif;-webkit-print-color-adjust:exact;print-color-adjust:exact}
 .page{max-width:900px;margin:0 auto;padding:16px 14px 30px}
 .sheet{background:#fff;border-radius:16px;box-shadow:0 10px 34px rgba(31,45,61,.08);overflow:hidden}
 header{padding:22px 26px 16px;border-bottom:1px solid var(--line)}
 .brand{display:flex;align-items:center;gap:8px;font-size:10.5px;color:var(--muted);letter-spacing:.05em}
 .brand i{width:7px;height:7px;border-radius:50%;background:var(--brand);box-shadow:0 0 0 3px rgba(10,89,247,.12)}
 h1{font-size:20px;letter-spacing:-.025em;margin:9px 0 4px}
 .sub{font-size:11px;color:var(--muted)}
 section{padding:16px 26px;border-bottom:1px solid var(--line)}
 section:last-child{border-bottom:0}
 h2{font-size:12px;letter-spacing:.05em;color:var(--ink2);margin:0 0 10px;font-weight:600}
 .kpis{display:grid;grid-template-columns:repeat(3,1fr);gap:8px}
 .kpi{background:#F7F8FA;border-radius:9px;padding:8px 10px}
 .kpi .k{font-size:9.5px;color:var(--muted)}
 .kpi .v{font-size:14px;font-weight:600;margin-top:1px}
 table{width:100%;border-collapse:collapse;font-size:11px}
 th{text-align:left;font-weight:500;color:var(--muted);font-size:9.5px;letter-spacing:.04em;padding:5px 6px;border-bottom:1px solid var(--line)}
 td{padding:6px;border-bottom:1px solid #F1F3F5;vertical-align:top}
 .muted{color:var(--muted)}
 .mono{font-family:ui-monospace,SFMono-Regular,Menlo,monospace}
 .prio{display:inline-block;font-size:9px;font-weight:700;border-radius:3px;padding:0 4px;background:#FDECE8;color:#B8341A}
 .evs{display:grid;grid-template-columns:repeat(3,1fr);gap:9px}
 .ev{margin:0;border:1px solid var(--line);border-radius:9px;overflow:hidden;background:#F7F8FA}
 .ev img{display:block;width:100%;aspect-ratio:16/9;object-fit:cover}
 .ev figcaption{padding:5px 7px;font-size:9px;display:flex;flex-direction:column;gap:1px}
 .ev figcaption b{font-size:10px}
 .ev figcaption span{color:var(--muted);font-size:8.5px}
 ul.limits{margin:0;padding-left:16px;color:var(--ink2);font-size:10.5px;line-height:1.7}
 footer{padding:12px 26px 16px;font-size:9px;color:var(--muted);display:flex;justify-content:space-between;gap:10px}
</style></head><body><div class="page"><div class="sheet">
<header>
 <div class="brand"><i></i>Video Arts · 巴黎公共安全指挥台 · SIMULATION</div>
 <h1>共和国广场 · 事件复盘报告</h1>
 <div class="sub">${esc(d.id || 'RPT')} · 生成于 ${esc(d.clockEnd || state.clock)} · 场景：${esc(d.scenario || '2026-10-17 集会升级事件模式 · 推演复盘')}</div>
</header>
<section><h2>关键指标</h2><div class="kpis">${kpis}</div></section>
<section><h2>事件时间线</h2><table><thead><tr><th style="width:64px">时间</th><th style="width:84px">类型</th><th>事件</th></tr></thead><tbody>${timeHTML}</tbody></table></section>
<section><h2>关键证据</h2><div class="evs">${evHTML}</div></section>
<section><h2>处置评估</h2><table><thead><tr><th style="width:44px">优先级</th><th style="width:150px">动作</th><th>依据</th><th style="width:58px">ETA</th></tr></thead><tbody>${recHTML}</tbody></table></section>
<section><h2>覆盖与盲区改进</h2><table><thead><tr><th style="width:52px">编号</th><th style="width:120px">位置</th><th>原因</th><th style="width:56px">面积</th><th style="width:60px">状态</th></tr></thead><tbody>${spotHTML}</tbody></table></section>
<section><h2>局限声明</h2><ul class="limits">${limitations.map((l) => `<li>${esc(l)}</li>`).join('')}</ul></section>
<footer><span>公开素材演示 · 非真实监控</span><span>Video Arts · 巴黎演示</span></footer>
</div></div></body></html>`;
  }

  /* ------------------------------------------------------------ 事件绑定 */
  function bindEvents() {
    // 图层
    el.viewport?.addEventListener('click', (e) => {
      const chip = e.target.closest('.layer-chip');
      if (!chip) return;
      const name = chip.dataset.layer;
      const on = !chip.classList.contains('on');
      if (name === 'overlays') {
        setCameraOverlays(e.altKey || e.shiftKey ? 'all' : (on ? 'primary' : 'off'));
        return;
      }
      chip.classList.toggle('on', on);
      chip.setAttribute('aria-pressed', String(on));
      emit('layer', { name, on });
    });

    // 视频条
    $('#btnAllCams')?.addEventListener('click', () => {
      openCamera(cams[2]?.id || cams[0]?.id);
    });

    // 证据
    $('#evThumb')?.addEventListener('click', openEvidence);
    $('#evThumb')?.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); openEvidence(); } });
    $('#evZoom')?.addEventListener('click', (e) => { e.stopPropagation(); openEvidence(); });
    $('#evmDl')?.addEventListener('click', downloadEvidence);

    // modal 关闭
    $$('[data-close]').forEach((n) => n.addEventListener('click', () => { closeAllModals(); }));
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') {
        closeAllModals();
        closeReport();
        if (state.presenterOpen) openPresenter(false);
      }
    });

    // 指令
    el.cmdForm?.addEventListener('submit', (e) => {
      e.preventDefault();
      const v = el.cmdInput.value;
      if (!v.trim()) return;
      el.cmdInput.value = '';
      submitCommand(v, 'input');
    });
    $$('#cmdChips .cmd-chip').forEach((b) => {
      b.addEventListener('click', () => {
        const cmd = b.dataset.cmd || b.textContent;
        submitCommand(cmd, 'chip');
      });
    });

    // 报告
    $('#btnReport')?.addEventListener('click', openReport);
    $('#btnReportInline')?.addEventListener('click', openReport);
    $('#rdClose')?.addEventListener('click', closeReport);
    $('#rdExport')?.addEventListener('click', exportReportHTML);
    $('#rdPrint')?.addEventListener('click', printReport);

    // 顶栏
    $('#btnMute')?.addEventListener('click', () => {
      setMuted(!state.muted);
      emit('mute', { muted: state.muted });
    });
    $('#btnFull')?.addEventListener('click', () => emit('fullscreen', {}));
    $('#btnSettings')?.addEventListener('click', () => openPresenter());
    $('#btnPresenter')?.addEventListener('click', () => openPresenter());
    $('#prClose')?.addEventListener('click', () => openPresenter(false));
    $('#prPlay')?.addEventListener('click', () => {
      const playing = !state.playing;
      setPresenterState({ playing });
      emit('presenter', { action: playing ? 'play' : 'pause' });
    });
    $('#prReset')?.addEventListener('click', () => { emit('presenter', { action: 'reset' }); });
    $('#prReconnect')?.addEventListener('click', () => { emit('presenter', { action: 'reconnect' }); });
    $('#prMute')?.addEventListener('click', () => {
      setMuted(!state.muted);
      emit('mute', { muted: state.muted });
    });
    $$('#prSpeed button').forEach((b) => {
      b.addEventListener('click', () => {
        const sp = Number(b.dataset.speed);
        setPresenterState({ speed: sp });
        emit('presenter', { action: 'speed', value: sp });
      });
    });
    // 视频条横向滚轮
    el.feedRow?.addEventListener('wheel', (e) => {
      if (Math.abs(e.deltaY) > Math.abs(e.deltaX)) { el.feedRow.scrollLeft += e.deltaY; e.preventDefault(); }
    }, { passive: false });
  }

  /* ------------------------------------------------------------ 时钟元信息 */
  function startClockMeta() {
    const sub = $('#clockSub');
    if (sub) sub.textContent = '11-03 · 演示时钟';
    const st = $('#monTlStart'), en = $('#monTlEnd');
    if (st) st.textContent = '18:20';
    if (en) en.textContent = '19:18';
  }

  /* ------------------------------------------------------------ 工具 */
  function parseLevel(v) {
    if (typeof v === 'number' && Number.isFinite(v)) return clamp(Math.round(v), 1, 4);
    const n = parseInt(String(v == null ? '' : v).replace(/[^0-9]/g, ''), 10);
    return Number.isFinite(n) && n > 0 ? clamp(n, 1, 4) : 3;
  }
  function normalizeSeverity(sev, level) {
    if (sev) {
      const s = String(sev).toLowerCase();
      if (s === 'high' || s === 'bad' || s === 'critical' || s === 'l4') return 'high';
      if (s === 'warn' || s === 'warning' || s === 'l3') return 'warn';
      if (s === 'info' || s === 'ok' || s === 'l1' || s === 'l2') return '';
    }
    const lv = parseLevel(level);
    return lv >= 4 ? 'high' : lv >= 3 ? 'warn' : '';
  }
  function prioOf(v) {
    if (typeof v === 'number') return clamp(Math.round(v), 1, 3);
    const s = String(v || '').toLowerCase();
    if (s === 'immediate' || s === 'p1' || s === '1') return 1;
    if (s === 'short' || s === 'shortterm' || s === 'p2' || s === '2') return 2;
    return 3;
  }
  function normCam(v) {
    if (v == null) return null;
    const m = String(v).match(/(\d{1,2})/);
    if (!m) return null;
    const n = Number(m[1]);
    return n >= 1 && n <= 8 ? 'cam-0' + n : null;
  }
  function normBox(b) {
    if (!b) return null;
    if (Array.isArray(b) && b.length >= 4) return b.slice(0, 4).map(Number);
    if (typeof b === 'object' && Number.isFinite(b.x)) return [b.x, b.y, b.w ?? b.width, b.h ?? b.height].map(Number);
    return null;
  }
  function escapeHTML(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  }
  function cssEsc(s) { return String(s).replace(/["\\]/g, '\\$&'); }
  function linkify(text) {
    // 只接受内部已写好的 <b>/<span class>，其余转义
    const safe = String(text == null ? '' : text)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
    return safe
      .replace(/&lt;br\s*\/?&gt;/gi, '<br>')
      .replace(/&lt;(\/?)b&gt;/g, '<$1b>')
      .replace(/&lt;span class="(hl|hl-warn|hl-bad)"&gt;/g, '<span class="$1">')
      .replace(/&lt;\/span&gt;/g, '</span>');
  }

  const api = {
    mount, setStatus, pushAgentMessage, showAlert, showEvidence, showEvidenceCandidate, showRecommendation, showPrediction,
    setFeedCanvas, setProjected, setMetrics, setThreat, openCamera, toast, setSubtitle,
    // 扩展
    setPhase, setTimeline, setClock, setFeedMeta, setFeedFps, setAgentThinking, setCommandBusy,
    setMuted, isMuted: () => state.muted, getState: () => state, on,
    setLayer, setSceneReady, setSceneStatus, setMetricsSource, setFeedOnline,
    setCameraOverlays, runIntro, skipIntro, markIntroCheck, setIntroHold,
    setPresenterState, openPresenter, closeAllModals, resetMessages,
    setCameraDetections: (dets) => renderBoxes($('#monBoxes'), (dets || []).map((d) => ({ ...d, hot: d.kind !== 'person' }))),
    getOverlayCanvas,
    openEvidence, downloadEvidence, captureFallback, showReport,
    openReport, closeReport, exportReportHTML, printReport,
    setEvidenceImage: (url) => { const img = $('#evImg'); if (img) img.src = url; },
    setStatusText: (t) => { const n = $('#auditStamp'); if (n) n.textContent = t; },
    get el() { return el; },
  };

  return api;
}
