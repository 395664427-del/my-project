/* ============================================================================
   main.js — 启动编排（ui-shell）
   顺序：读数据 → mount UI → 兜底场景/视频 → 首屏接入 → 动态接入真模块 → 跑故事线
   真模块缺失/报错时不阻塞界面：一律退到 js/mock.js，并在 window.__PARIS__ 标明。
   ========================================================================== */

import { createUI } from './ui.js?v=audio11';
import {
  createMockScene, createMockFeeds, createMockAgent, createMockAudio,
  clockAt, PHASES, STORY_TOTAL,
} from './mock.js';

const PARAMS = new URLSearchParams(location.search);
const DEBUG_T = PARAMS.has('t') ? Number(PARAMS.get('t')) : null;
const SKIP_INTRO = PARAMS.get('intro') === '0';
const FORCE_MOCK = PARAMS.get('mock') === '1';
const NO_AUTO_MODAL = PARAMS.get('modal') === '0'; // 截图/彩排：不自动弹相机主监看
const START_SPEED = Number(PARAMS.get('speed') || 1) || 1;

const runtime = {
  layout: null, city: null, story: null, audioManifest: null,
  ui: null, scene: null, feeds: null, agent: null, audio: null,
  mockScene: null, mockFeeds: null, mockAgent: null,
  sceneReal: false, feedsReal: false, agentReal: false, audioReal: false,
  playing: true, speed: START_SPEED, muted: false,
  t: 0, phaseIndex: 0, errors: [], startedAt: Date.now(),
  introDone: false,
};

const MODULES = { scene: null, feeds: null, agent: null, audio: null };

window.__PARIS__ = {
  ready: false,
  runtime,
  modules: MODULES,
  ui: null, scene: null, feeds: null, agent: null, audio: null,
  errors: runtime.errors,
  setTime(sec) {
    const a = runtime.agent;
    if (a?.seek) a.seek(sec);
    else if (a?.jumpTo) a.jumpTo(sec);
    runtime.t = sec;
  },
  getState() {
    return {
      sceneReal: runtime.sceneReal, feedsReal: runtime.feedsReal,
      agentReal: runtime.agentReal, audioReal: runtime.audioReal,
      t: currentT(), phase: currentPhase(), speed: runtime.speed, muted: runtime.muted,
      errors: runtime.errors.slice(),
    };
  },
};

/* --------------------------------------------------------------- 工具 */
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));

function trackError(where, err) {
  const msg = err && err.message ? err.message : String(err);
  runtime.errors.push({ at: Date.now(), where, message: msg, stack: (err && err.stack) ? String(err.stack).split('\n').slice(0,4).join(' | ') : '' });
  console.warn(`[paris] ${where}:`, err);
  if (runtime.errors.length <= 2) {
    runtime.ui?.toast?.(`${where} 降级：${msg.slice(0, 46)}`, 'bad');
  }
}

async function loadJSON(path, fallback = null) {
  try {
    const res = await fetch(path, { cache: 'no-store' });
    if (!res.ok) throw new Error(`${path} HTTP ${res.status}`);
    return await res.json();
  } catch (err) {
    if (fallback !== null) return fallback;
    throw err;
  }
}

async function tryImport(path) {
  for (let attempt = 0; attempt < 2; attempt += 1) {
    try {
      return await import(path);
    } catch (err) {
      if (attempt === 0) { await sleep(700); continue; }
      console.info(`[paris] ${path} 未就绪，使用 mock`, err?.message || err);
      return null;
    }
  }
  return null;
}

/* --------------------------------------------------------------- 启动 */
boot().catch((err) => {
  trackError('启动', err);
  showFatal(err);
});

async function boot() {
  /* 1. 数据 */
  const [layout, city, story, audioManifest] = await Promise.all([
    loadJSON('./data/layout.json', { cameras: [], blindSpots: [], paths: [], zones: [], storyZones: {} }),
    loadJSON('./data/city.json', null),
    loadJSON('./data/story.json', null),
    loadJSON('./data/audio.json?v=audio11', null),
  ]);
  runtime.layout = layout;
  runtime.city = city;
  runtime.story = story;
  runtime.audioManifest = audioManifest;
  runtime.realEvents = [];
  fetch('data/real/events.json').then((r) => r.ok ? r.json() : null).then((j) => {
    if (j && Array.isArray(j.events)) runtime.realEvents = j.events;
  }).catch(() => {});

  /* 2. UI 外壳（先挂起来，保证任何模块失败界面都完整） */
  const ui = createUI({
    layout, story, city,
    getDetections: (camId) => currentFeeds()?.getDetections?.(camId) || [],
    getCapture: (camId) => capture(camId),
    getCameraBrief: (camId) => cameraBrief(camId),
  });
  runtime.ui = ui;
  window.__PARIS__.ui = ui;
  ui.mount();
  ui.setStatus({ camsOnline: '8/8', edge: '8/8', center: '在线', latency: 42 });
  ui.setMuted(false);

  /* 3. 兜底场景 + 8 路视频（同步，先让画面活起来） */
  try {
    const fallbackCanvas = document.getElementById('scene-fallback');
    runtime.mockScene = createMockScene({
      canvas: fallbackCanvas, layout, city,
      getClock: () => ui.getState().clock,
    });
    runtime.scene = runtime.mockScene;
    ui.setSceneReady(false);
    syncLayerChips();
    runtime.mockFeeds = createMockFeeds({
      layout,
      metricsProvider: () => runtime.mockScene?.getMetrics() || { persons: 60, density: .2, risk: 0 },
      clockProvider: () => ui.getState().clock || clockAt(currentT()),
    });
    runtime.feeds = runtime.mockFeeds;
    // 浮窗预览由主循环按帧镜像
    ui.setProjected(runtime.scene.getProjectedCameras?.() || []);
  } catch (err) {
    trackError('兜底渲染', err);
  }

  /* 4. 首屏接入（同时并行加载真模块） */
  const imports = FORCE_MOCK
    ? Promise.resolve([null, null, null, null, null, null])
    : Promise.all([
      tryImport('./scene.js?v=audio11'),
      tryImport('./feeds.js?v=audio11'),
      tryImport('./agent.js?v=audio11'),
      tryImport('./audio.js?v=audio11'),
      tryImport('./realfeeds.js?v=audio11'),
      tryImport('./collab.js?v=audio11'),
    ]);
  if (PARAMS.get('intro') === 'hold') ui.setIntroHold(true);
  if (SKIP_INTRO) ui.skipIntro();
  const introP = ui.runIntro();
  const [sceneMod, feedsMod, agentMod, audioMod, realfeedsMod, collabMod] = await imports;
  MODULES.scene = sceneMod; MODULES.feeds = feedsMod; MODULES.agent = agentMod; MODULES.audio = audioMod;
  MODULES.realfeeds = realfeedsMod; MODULES.collab = collabMod;
  window.__PARIS__.modules = MODULES;

  /* 5. 三维场景（异步，失败保持白模） */
  const sceneTask = (async () => {
    let ok = await initScene(sceneMod).catch((err) => { trackError('三维场景', err); return false; });
    if (!ok && sceneMod) {
      await sleep(1200);
      ok = await initScene(sceneMod).catch((err) => { trackError('三维场景(重试)', err); return false; });
    }
    return ok;
  })();

  await introP;
  runtime.introDone = true;

  /* 6. 音频 + Agent（在场景可用性未知时也能启动） */
  await initAudio(audioMod);
  sceneTask.then((ok) => {
    ui.markIntroCheck('scene', !!ok);
    const total = (runtime.layout.cameras || []).length || 8;
    if (ok) {
      const wired = wireSceneFeeds(runtime.scene);
      runtime.feedsOnline = wired;
      ui.setStatus({ camsOnline: `${wired}/${total}` });
      ui.setFeedOnline(wired >= total ? '全部在线' : `${wired}/${total} 在线`, wired >= total ? 'ok' : 'warn');
      ui.setMetricsSource('live');
    } else {
      runtime.feedsOnline = total;
      ui.setStatus({ camsOnline: `${total}/${total}` });
      ui.setFeedOnline('全部在线', 'ok');
      ui.setMetricsSource('estimate');
      ui.setSceneStatus('mock');
      ui.setSceneReady(false);
    }
  });

  // 真实素材多镜层：优先于合成 feeds；失败则保留合成场景
  await sceneTask.catch(() => false);
  await initRealFeeds(realfeedsMod);
  await initCollab(collabMod);

  await initAgent(agentMod);

  /* 7. 调试参数 */
  if (DEBUG_T != null && Number.isFinite(DEBUG_T)) {
    try {
      if (runtime.agent?.seek) runtime.agent.seek(DEBUG_T);
      else if (runtime.agent?.jumpTo) runtime.agent.jumpTo(DEBUG_T);
      runtime.t = DEBUG_T;
    } catch (err) { trackError('跳转', err); }
  }
  if (START_SPEED !== 1) {
    runtime.speed = START_SPEED;
    try { runtime.agent?.setSpeed?.(START_SPEED); } catch (err) { /* noop */ }
    ui.setPresenterState({ speed: START_SPEED });
  }
  startAgent();

  /* 8. 主循环 + 交互 */
  requestAnimationFrame(loop);
  bindGlobal();
  bindPresenter();
  bindAudioUnlock();
  window.__PARIS__.ready = true;
  console.info('[paris] ready ·', runtime.agentReal ? 'real agent' : 'mock agent', '·', runtime.sceneReal ? 'real scene' : 'mock scene');
  ui.toast('指挥台已就绪 · 推演数据', 'ok');
  setTimeout(() => {
    try {
      const s = runtime.audio?.state?.();
      if (s && !s.unlocked && !s.muted) ui.toast('点击页面任意处开启语音播报', 'warn');
    } catch (e) { /* noop */ }
  }, 2600);
}

/* --------------------------------------------------------------- 场景 */
async function initScene(mod) {
  if (!mod?.createScene) return false;
  const canvas = document.getElementById('scene-canvas');
  try {
    const scene = await mod.createScene({
      canvas,
      layout: runtime.layout,
      city: runtime.city,
      onReady: () => {},
      onCameraPick: (camId) => runtime.ui?.openCamera?.(camId),
      showFeeds: false, // 8 路已由 realfeeds 接管，避免第二个 WebGL context + atlas 空转
    });
    if (!scene || typeof scene.getMetrics !== 'function') throw new Error('createScene 返回值不完整');
    runtime.mockScene?.dispose?.();
    runtime.mockScene = null;
    runtime.scene = scene;
    runtime.sceneReal = true;
    runtime.ui.setSceneReady(true);
    runtime.ui.setSceneStatus('ready');   // 真实三维场景已接管 → 不再显示加载提示
    window.__PARIS__.scene = scene;
    try { scene.setPhase?.(currentPhase().id); } catch (e) { /* noop */ }
    // 相机浮窗由 DOM 层负责（#cam-overlays）；关掉场景内的重复面板，避免同一路画面出现两次
    try { scene.setLayer?.('panels', false); } catch (e) { /* noop */ }
    syncLayerChips();
    return true;
  } catch (err) {
    runtime.ui?.setSceneReady(false);
    runtime.scene = runtime.mockScene;
    throw err;
  }
}

function wireSceneFeeds(scene) {
  if (!scene) return 0;
  const camList = runtime.layout.cameras || [];
  let wired = 0;
  for (const cam of camList) {
    const cv = scene.getFeedCanvas?.(cam.id) || scene.getCanvas?.(cam.id) || scene.feeds?.getCanvas?.(cam.id);
    if (cv) {
      try { runtime.ui.setFeedCanvas(cam.id, cv); wired++; } catch (e) { /* noop */ }
    }
  }
  if (wired > 0) {
    try { runtime.mockFeeds?.dispose?.(); } catch (e) { /* noop */ }
    runtime.mockFeeds = null;
    runtime.feeds = {
      getCanvas: (id) => scene.getFeedCanvas?.(id) || scene.getCanvas?.(id) || null,
      getDetections: (id) => {
        try { return scene.getDetections?.(id) || []; } catch (e) { return []; }
      },
      update: () => {},
      capture: (id) => { try { return scene.capture?.(id) || ''; } catch (e) { return ''; } },
      dispose: () => {},
    };
    runtime.feedsReal = true;
  }
  return wired;
}


/* --------------------------------------------------------- 真实素材多镜 */
async function initRealFeeds(mod) {
  if (!mod?.createRealFeeds) return false;
  const mk = (url) => mod.createRealFeeds({
    layout: runtime.layout,
    manifestUrl: url,
    getClock: currentClock,
    getT: currentT,
    getPhase: () => currentPhase().id,
    phaseStart: () => currentPhase().start,
  }).catch((err) => { trackError('真实素材', err); return null; });
  let feeds = await mk('data/real/cameras.json');
  if (!feeds) feeds = await mk('data/real/cameras.lead.json');
  if (!feeds) return false;
  runtime.realFeeds = feeds;
  runtime.feeds = feeds;
  runtime.feedsReal = true;
  runtime.realfeedsActive = true;
  const total = (runtime.layout.cameras || []).length || 8;
  for (const cam of (runtime.layout.cameras || [])) {
    try { runtime.ui.setFeedCanvas(cam.id, feeds.getCanvas(cam.id)); } catch (e) { /* noop */ }
  }
  // 数字孪生只留空间索引：覆盖/盲区/预测；合成人群与假警力退出
  try { runtime.scene?.setLayer?.('crowd', false); } catch (e) { /* noop */ }
  try { runtime.scene?.setLayer?.('flags', false); } catch (e) { /* noop */ }
  try { runtime.scene?.setLayer?.('police', false); } catch (e) { /* noop */ }
  try { runtime.scene?.setLayer?.('heat', false); } catch (e) { /* noop */ }
  // 3D 里不再放低模假车/假人：人和车全部来自真实画面；空间索引只保留建筑/道路/树/覆盖
  try {
    const root = runtime.scene?.scene;
    const vehicles = root?.getObjectByName?.('VEHICLES');
    if (vehicles) vehicles.visible = false;
  } catch (e) { /* noop */ }
  try { runtime.ui.setStatus({ camsOnline: `${total}/${total}` }); } catch (e) { /* noop */ }
  try { runtime.ui.setFeedOnline('真实素材 · 8/8 在线', 'ok'); } catch (e) { /* noop */ }
  try { runtime.ui.setFeedFps('640×360 · 10.0 fps · REAL'); } catch (e) { /* noop */ }
  try { runtime.ui.setMetricsSource('live'); } catch (e) { /* noop */ }
  try { runtime.ui.setSceneStatus('ready'); } catch (e) { /* noop */ }
  document.body.classList.add('real-mode');
  const badge = document.getElementById('realBadge');
  if (badge) badge.hidden = false;
  const fh = document.getElementById('fhSub');
  if (fh) fh.textContent = '8 路 · 真实公开素材 · 边缘 YOLOX-S 检测';
  const eyebrow = document.querySelector('.vp-eyebrow');
  if (eyebrow) eyebrow.textContent = '空间索引 · 数字孪生';
  const sim = document.querySelector('.bb-sim');
  if (sim) sim.textContent = '真实素材演示 · 非真实监控 · 公开新闻引用';
  console.info('[paris] real feeds ·', total, 'cameras · manifest', feeds.manifest?.scenario || '');
  return true;
}

async function initCollab(mod) {
  if (!mod?.mountCollab || !runtime.feedsReal) return false;
  try {
    runtime.collab = await mod.mountCollab({
      ui: runtime.ui,
      manifestUrl: 'data/real/cameras.json',
      fallbackUrl: 'data/real/cameras.lead.json',
      getT: currentT,
      getPhase: () => currentPhase().id,
      clockAt,
    });
    return !!runtime.collab;
  } catch (err) {
    trackError('多镜协作链', err);
    return false;
  }
}

/* --------------------------------------------------------------- 音频 */
async function initAudio(mod) {
  if (!mod?.createAudio) {
    runtime.audio = createMockAudio();
    return;
  }
  try {
    runtime.audio = mod.createAudio(runtime.audioManifest || { items: [] });
    runtime.audioReal = true;
    runtime.audio?.setMuted?.(runtime.muted);
  } catch (err) {
    trackError('音频', err);
    runtime.audio = createMockAudio();
  }
}

/* --------------------------------------------------------------- Agent */
async function initAgent(mod) {
  const hooks = {
    layout: runtime.layout,
    story: runtime.story,
    getMetrics: () => currentMetrics(),
    getDetections: (camId) => currentFeeds()?.getDetections?.(camId) || [],
    capture: (camId) => capture(camId),
    audio: {
      speak: (...a) => runtime.audio?.speak?.(...a),
      alarm: (...a) => runtime.audio?.alarm?.(...a),
      playSfx: (...a) => runtime.audio?.playSfx?.(...a),
      setAmbience: (...a) => runtime.audio?.setAmbience?.(...a),
      startChaos: (...a) => runtime.audio?.startChaos?.(...a),
      stopChaos: (...a) => runtime.audio?.stopChaos?.(...a),
    },
    ui: subscriptionUI(),
    scene: sceneProxy(),
  };
  if (mod?.createAgent) {
    try {
      const agent = await withTimeout(Promise.resolve(mod.createAgent(hooks)), 15000);
      if (agent && typeof agent.start === 'function') {
        runtime.agent = agent;
        runtime.agentReal = true;
        bindAgentEvents(agent);
        window.__PARIS__.agent = agent;
        return;
      }
      throw new Error('createAgent 返回值不完整');
    } catch (err) {
      trackError('Agent 引擎', err);
    }
  }
  // 兜底：mock agent
  runtime.mockAgent = createMockAgent({
    layout: runtime.layout, story: runtime.story,
    getMetrics: hooks.getMetrics, getDetections: hooks.getDetections,
    capture: hooks.capture, audio: hooks.audio, ui: hooks.ui, scene: sceneProxy(),
  });
  runtime.agent = runtime.mockAgent;
  window.__PARIS__.agent = runtime.mockAgent;
  bindAgentEvents(runtime.mockAgent, true);
}

function subscriptionUI() {
  const target = runtime.ui;
  // 透明代理：agent 可以直接使用 ui.js 的全部方法（含 showReport/captureFallback）；
  // 只在截图彩排模式（?modal=0）下拦截「自动弹出的相机主监看」，用户点击不受影响。
  return new Proxy(target, {
    get(obj, prop) {
      if (prop === 'openCamera') {
        return (id) => { if (!NO_AUTO_MODAL) obj.openCamera(id); };
      }
      const v = obj[prop];
      return typeof v === 'function' ? v.bind(obj) : v;
    },
    set(obj, prop, val) { obj[prop] = val; return true; },
  });
}

let focusBackTimer = null;
function focusBriefly(camId) {
  // 真实素材模式：空间索引保持全景，不被故事线的单镜聚焦拉近
  if (document.body.classList.contains('real-mode')) return;
  try { currentScene()?.focusCamera?.(camId); } catch (e) { /* noop */ }
  clearTimeout(focusBackTimer);
  focusBackTimer = setTimeout(() => {
    try { currentScene()?.focusCamera?.(null); } catch (e) { /* noop */ }
  }, 4200);
}

function sceneProxy() {
  return {
    setPhase: (p) => { try { currentScene()?.setPhase?.(p); } catch (e) { /* noop */ } },
    setLayer: (n, b) => { try { currentScene()?.setLayer?.(n, b); } catch (e) { /* noop */ } },
    focusCamera: (id) => (id ? focusBriefly(id) : (() => { clearTimeout(focusBackTimer); try { currentScene()?.focusCamera?.(null); } catch (e) { /* noop */ } })()),
    setCrowdPreset: (p) => { try { currentScene()?.setCrowdPreset?.(p); } catch (e) { /* noop */ } },
    setPrediction: (p) => { try { currentScene()?.setPrediction?.(p); } catch (e) { /* noop */ } },
    setUnits: (u) => { try { currentScene()?.setUnits?.(u); } catch (e) { /* noop */ } },
    setBarriers: (b) => { try { currentScene()?.setBarriers?.(b); } catch (e) { /* noop */ } },
    getMetrics: () => currentScene()?.getMetrics?.() || {},
    getHotspot: () => {
      try { return currentScene()?.getHotspot?.() || currentScene()?.projectWorld?.(62, -16) || null; } catch (e) { return null; }
    },
    capture: (id) => capture(id),
  };
}

function bindAgentEvents(agent, isMock = false) {
  if (!agent?.on) return;
  const ui = runtime.ui;
  const safe = (fn) => (...a) => { try { fn(...a); } catch (err) { trackError('Agent 事件', err); } };

  agent.on('message', safe((m) => ui.pushAgentMessage(m)));
  if (!isMock) {
    // 真实 agent 的 alert/evidence/recommendation/prediction/tts 已经直接调 ui.*，
    // 这里只接它没有直接落 UI 的 message 流与报告，避免重复渲染。
    agent.on('report', safe((r) => { if (r?.html) ui.showReport(r); }));
    agent.on('end', safe(() => { runtime.playing = false; ui.setPresenterState({ playing: false }); }));
    return;
  }
  agent.on('alert', safe((e) => {
    ui.showAlert({ ...e, screen: e?.screen || sceneProxy().getHotspot() });
    if (e?.level >= 3) runtime.audio?.alarm?.('L' + e.level);
  }));
  agent.on('evidence', safe((e) => ui.showEvidence(e)));
  agent.on('recommendation', safe((r) => ui.showRecommendation(r)));
  agent.on('prediction', safe((p) => {
    ui.showPrediction(p);
    if (p?.text) ui.setSubtitle(p.text);
  }));
  agent.on('tts', safe((t) => {
    const text = t?.text || t?.sentence || '';
    if (text) ui.setSubtitle(text);
    if (t?.id) runtime.audio?.speak?.(t.id);
    else if (text) runtime.audio?.speak?.(text);
  }));
  agent.on('report', safe((r) => {
    if (r?.html) { ui.showReport(r); return; }
    ui.showReport({
      summary: r?.text,
      data: {
        id: 'RPT-DEMO',
        clockStart: '18:20:00',
        clockEnd: r?.time || ui.getState().clock,
        evidence: (ui.getState().evidence ? [ui.getState().evidence] : []),
        timeline: [],
        limitations: ['本报告为推演数据，非真实监控画面。'],
      },
    });
  }));
  agent.on('action', safe((a) => handleAction(a)));
  agent.on('state', safe(() => { /* presenter 同步由主循环做 */ }));
}

function handleAction(a) {
  if (!a) return;
  const type = a.type || a.action;
  const sc = sceneProxy();
  if (type === 'focus' && a.cam) sc.focusCamera(a.cam);
  else if (type === 'dispatch') sc.setUnits([{ id: a.unit || 'U-07', x: -120, z: -30 }]);
  else if (type === 'barrier') sc.setBarriers([{ zone: a.zone || 'Z4' }]);
  else if (type === 'blindspot') sc.setLayer('blind', true);
  else if (type === 'replay') runtime.ui.openCamera(a.cam || 'cam-03');
  else if (type === 'prediction' && a.rows) runtime.ui.showPrediction({ rows: a.rows });
}

function syncLayerChips() {
  document.querySelectorAll('.layer-chip').forEach((chip) => {
    const name = chip.dataset.layer;
    if (!name || name === 'overlays') return;
    try { currentScene()?.setLayer?.(name, chip.classList.contains('on')); } catch (e) { /* noop */ }
  });
}

/* --------------------------------------------------------------- 状态读取 */
function currentScene() { return runtime.scene || runtime.mockScene; }
function currentFeeds() { return runtime.feeds || runtime.mockFeeds; }
/** 单路实时简报：真实检测框 + 当前素材画面 + 人工标注；不伪造人数/行为。 */
function cameraBrief(camId) {
  const cam = (runtime.layout.cameras || []).find((c) => c.id === camId);
  if (!cam) return null;
  const phase = currentPhase();
  const manifestCam = runtime.realFeeds?.manifest?.cameras?.[camId];
  const feed = manifestCam?.phases?.[phase.id];
  const dets = currentFeeds()?.getDetections?.(camId) || [];
  const persons = dets.filter((d) => (d.kind || d.cls) === 'person').length;
  const vehicles = dets.filter((d) => ['car', 'truck', 'bus', 'motorcycle', 'bicycle'].includes(d.kind || d.cls)).length;
  const feedClip = feed?.clip || '';
  const evs = (runtime.realEvents || []).filter((e) => e.camera === camId && e.verified !== false && (!feedClip || e.clip === feedClip));
  const evLabels = [...new Set(evs.map((e) => e.label).filter(Boolean))].slice(0, 3);
  const feedLabel = feed?.label || '';
  const clock = currentClock();
  const riskLabel = phase.threat >= 4 ? '高' : phase.threat >= 3 ? '关注' : '低';
  const observations = [];
  if (feedLabel) observations.push({ k: '画面', v: feedLabel });
  observations.push({ k: '实时框', v: persons ? `${persons} 个 person 可见框${vehicles ? `；${vehicles} 个车辆框` : ''}` : '当前帧未检出稳定 person 框' });
  if (evLabels.length) observations.push({ k: '素材标注', v: `${evLabels.join('；')}（同片段人工目视，非实时模型）` });
  observations.push({ k: '阶段', v: `${phase.name} · ${clock}` });
  const summary = `${cam.label} ${cam.name || ''}：${clock} 处于「${phase.name}」阶段。`
    + (feedLabel ? `画面为「${feedLabel}」；` : '')
    + (persons ? `当前帧检出 ${persons} 个可见 person 框${vehicles ? `、${vehicles} 个车辆框` : ''}。` : '当前帧未检出稳定 person 框。')
    + (evLabels.length ? `本路同片段素材有人工标注：${evLabels.join('、')}。` : '本路当前片段暂无可验证的高危行为标注。');
  const advice = phase.threat >= 4
    ? '保持本路连续录像，交由中心与相邻机位交叉核验；不要仅凭单路画面定性。'
    : '保持本路连续观察；如出现聚集、奔跑或火光，中心将请求相邻机位复核。';
  return {
    camera: camId, label: cam.label, name: cam.name || '', zone: cam.zone || '—', model: cam.model || 'DS-2CD7A47',
    clock, phaseName: phase.name, feedLabel, persons, vehicles, riskLabel, events: evLabels,
    summary, observations, advice,
    limitations: '人数为当前帧可见 YOLOX 框，不是全场人数；行为/事件标签为人工目视标注，不是模型识别；单路画面不能替代多镜交叉核查。',
    sourceNote: '真实画面 · YOLOX-S 实时框 · 人工标注',
  };
}

function currentMetrics() {
  const scene = currentScene()?.getMetrics?.() || {};
  const real = runtime.realFeeds?.getMetrics?.();
  return real ? { ...scene, ...real, coverage: scene.coverage || real.coverage, zoneCounts: scene.zoneCounts || real.zoneCounts } : scene;
}
function currentAgentState() {
  try { return runtime.agent?.getState?.() || {}; } catch (e) { return {}; }
}
function currentT() {
  const st = currentAgentState();
  if (Number.isFinite(st.t)) return st.t;
  if (Number.isFinite(st.elapsed)) return st.elapsed;
  if (Number.isFinite(st.time) && typeof st.time === 'number') return st.time;
  return runtime.t;
}
function currentPhase() {
  const st = currentAgentState();
  const idx = Number.isFinite(st.phaseIndex) ? st.phaseIndex : runtime.phaseIndex;
  return PHASES[clamp(idx, 0, PHASES.length - 1)] || PHASES[0];
}
function currentClock() {
  const st = currentAgentState();
  if (typeof st.clock === 'string' && /^\d{2}:\d{2}:\d{2}$/.test(st.clock)) return st.clock;
  return clockAt(currentT());
}

function capture(camId) {
  camId = normCamId(camId);
  if (!camId) return '';
  if (runtime.feedsReal && runtime.feeds?.capture) {
    try { const s = runtime.feeds.capture(camId); if (s) return s; } catch (e) { /* noop */ }
  }
  if (runtime.sceneReal) {
    try {
      const s = runtime.scene?.capture?.(camId);
      if (s) return s;
    } catch (e) { /* noop */ }
  }
  try {
    const cv = currentFeeds()?.getCanvas?.(camId);
    if (cv && typeof cv.toDataURL === 'function') return cv.toDataURL('image/jpeg', .9);
  } catch (e) { /* tainted canvas */ }
  try { return currentScene()?.capture?.(camId) || ''; } catch (e) { return ''; }
}
function normCamId(v) {
  if (!v) return null;
  const m = String(v).match(/(\d{1,2})/);
  if (!m) return null;
  const n = Number(m[1]);
  return n >= 1 && n <= 8 ? 'cam-0' + n : null;
}

/* --------------------------------------------------------------- 主循环 */
let lastFrame = performance.now();
let lastProj = 0, lastMetrics = 0, lastMeta = 0, lastClock = 0, lastOverlay = 0, lastDbg = 0, lastCandidateAt = 0;
const heldWalk = new Set();
let walkFast = false;
const TOTAL_CAMS = (() => 8)();
const CAM_WEIGHT = { 'cam-01': .11, 'cam-02': .18, 'cam-03': .24, 'cam-04': .15, 'cam-05': .10, 'cam-06': .06, 'cam-07': .05, 'cam-08': .11 };

function loop(now) {
  const dt = Math.min(.1, (now - lastFrame) / 1000);
  lastFrame = now;

  // 推进时钟（agent 缺失时自己走）
  if (runtime.playing && !runtime.agent) runtime.t = Math.min(STORY_TOTAL, runtime.t + dt * runtime.speed);

  if (heldWalk.size) {
    const f = (heldWalk.has('KeyW') || heldWalk.has('ArrowUp') ? 1 : 0) - (heldWalk.has('KeyS') || heldWalk.has('ArrowDown') ? 1 : 0);
    const r = (heldWalk.has('KeyD') || heldWalk.has('ArrowRight') ? 1 : 0) - (heldWalk.has('KeyA') || heldWalk.has('ArrowLeft') ? 1 : 0);
    if (f || r) { try { currentScene()?.moveBy?.(dt, f, r, walkFast ? 140 : 64); } catch (e) { /* noop */ } }
  }
  try { currentScene()?.update?.(dt); } catch (e) { /* noop */ }
  try { currentFeeds()?.update?.(dt); } catch (e) { /* noop */ }
  try { runtime.agent?.tick?.(dt); } catch (e) { /* noop */ }

  // 相机投影
  if (now - lastProj > 70) {
    lastProj = now;
    try {
      const list = currentScene()?.getProjectedCameras?.();
      if (Array.isArray(list)) runtime.ui.setProjected(list);
    } catch (e) { /* noop */ }
  }

  // 高危证据未触发前，用候选帧填满证据卡（不写报告、不升级）
  if (now - lastCandidateAt > 3500) {
    lastCandidateAt = now;
    updateCandidateEvidence();
  }

  // 浮窗实时画面（5fps 镜像）
  if (now - lastOverlay > 200) {
    lastOverlay = now;
    mirrorOverlays();
  }

  // 指标 + 视频条角标（4Hz）
  if (now - lastMetrics > 260) {
    lastMetrics = now;
    try {
      const m = currentMetrics();
      if (m) runtime.ui.setMetrics(m);
      const online = runtime.feedsOnline || (runtime.layout.cameras || []).length || 8;
      runtime.ui.setStatus({
        clock: currentClock(),
        latency: 36 + Math.round(Math.random() * 14),
        camsOnline: `${online}/${(runtime.layout.cameras || []).length || 8}`,
      });
    } catch (e) { /* noop */ }
  }
  if (now - lastMeta > 420) {
    lastMeta = now;
    const m = currentScene()?.getMetrics?.() || {};
    const persons = m.persons || 0;
    const threat = runtime.ui.getState().threat;
    for (const cam of runtime.layout.cameras || []) {
      const w = CAM_WEIGHT[cam.id] ?? .1;
      const risk = threat >= 3 && (cam.id === 'cam-03' || cam.id === 'cam-02') ? (threat >= 4 ? 4 : 3) : threat >= 2 && cam.id === 'cam-03' ? 1 : 0;
      runtime.ui.setFeedMeta(cam.id, {
        persons: Math.max(0, Math.round(persons * w)),
        risk,
        status: risk >= 4 ? 'bad' : risk >= 2 ? 'warn' : 'ok',
      });
    }
  }

  // 时间轴 / 阶段（4Hz）
  if (now - lastClock > 240) {
    lastClock = now;
    const t = currentT();
    const st = currentAgentState();
    const idx = Number.isFinite(st.phaseIndex) ? st.phaseIndex : phaseIndexAt(t);
    runtime.phaseIndex = idx;
    const ph = PHASES[idx] || PHASES[0];
    runtime.ui.setTimeline({ t, total: STORY_TOTAL, clock: currentClock(), phaseIndex: idx });
    runtime.ui.setPhase({ index: idx, phase: ph, start: 0, t });
    runtime.ui.setAgentThinking(!!st.thinking);
    if (runtime.agentReal && st.playing != null && st.playing !== runtime.playing) {
      runtime.playing = st.playing;
      runtime.ui.setPresenterState({ playing: runtime.playing });
    }
    // 顶栏 8 路点亮对应 agent 状态
    const muted = runtime.muted;
    runtime.ui.setStatus({ muted });
  }

  // QA 可读状态（不参与界面）
  if (now - lastDbg > 1000) {
    lastDbg = now;
    try {
      document.body.dataset.paris = JSON.stringify({
        sceneReal: runtime.sceneReal, feedsReal: runtime.feedsReal, feedsOnline: runtime.feedsOnline,
        agentReal: runtime.agentReal, audioReal: runtime.audioReal,
        t: Math.round(currentT()), clock: currentClock(), phase: currentPhase().id,
        errors: runtime.errors.length,
      });
    } catch (e) { /* noop */ }
  }

  requestAnimationFrame(loop);
}

function phaseIndexAt(t) {
  let acc = 0;
  for (let i = 0; i < PHASES.length; i++) { acc += PHASES[i].dur; if (t < acc) return i; }
  return PHASES.length - 1;
}

async function updateCandidateEvidence() {
  if (!runtime.feedsReal || !runtime.ui?.showEvidenceCandidate) return;
  const st = currentAgentState();
  const evCount = Array.isArray(st.evidence) ? st.evidence.length : (st.evidenceCount || 0);
  if (evCount > 0) return;
  if (currentT() < 50) return;
  const cams = st.cameras || {};
  let best = 'cam-03', bestScore = -1;
  for (const [id, c] of Object.entries(cams)) {
    const score = (c.count || c.persons || 0) + (Array.isArray(c.risks) ? c.risks.length : 0) * 8;
    if (score > bestScore) { bestScore = score; best = id; }
  }
  try {
    const dataURL = await Promise.resolve(capture(best));
    if (dataURL) runtime.ui.showEvidenceCandidate({ camera: best, dataURL, time: currentClock(), note: '边缘异常已缓存 · 中心复核中' });
  } catch (e) { /* noop */ }
}

function mirrorOverlays() {
  const feeds = currentFeeds();
  if (!feeds) return;
  const vp = document.getElementById('viewport');
  if (!vp) return;
  runtime.layout.cameras?.forEach((cam) => {
    const ov = runtime.ui.getOverlayCanvas(cam.id);
    if (!ov) return;
    const node = ov.closest('.cam-ov');
    if (!node || node.classList.contains('is-hidden')) return;
    // 视口之外的浮窗不浪费绘制
    const src = feeds.getCanvas?.(cam.id) || document.getElementById(`feed-cam-${(cam.id.match(/\d+/) || ['1'])[0]}`);
    if (!src || !src.width) return;
    try {
      const g = ov.getContext('2d');
      if (!g) return;
      g.drawImage(src, 0, 0, ov.width, ov.height);
    } catch (e) { /* webgl canvas 跨帧读取失败时静默 */ }
  });
}

/* --------------------------------------------------------------- 启动 Agent */
function startAgent() {
  const a = runtime.agent;
  if (!a) return;
  try {
    a.setSpeed?.(runtime.speed);
    a.start?.();
    runtime.playing = true;
    runtime.ui.setPresenterState({ playing: true, speed: runtime.speed });
  } catch (err) { trackError('Agent 启动', err); }
}

/* --------------------------------------------------------------- presenter */
function bindPresenter() {
  const ui = runtime.ui;
  ui.on('presenter', ({ action, index, phase, value }) => {
    const a = runtime.agent;
    switch (action) {
      case 'play':
        runtime.playing = true;
        try { a?.start?.(); } catch (e) { /* noop */ }
        runtime.ui.setPresenterState({ playing: true });
        break;
      case 'pause':
        runtime.playing = false;
        try { a?.pause?.(); } catch (e) { /* noop */ }
        runtime.ui.setPresenterState({ playing: false });
        break;
      case 'jump': {
        const ph = phase || PHASES[index];
        try {
          if (a?.jumpTo) a.jumpTo(ph.id);
          else a?.jumpTo?.(index);
        } catch (e) { trackError('跳段', e); }
        runtime.ui.setPhase({ index, phase: ph });
        runtime.ui.setPresenterState({ playing: true, phaseIndex: index });
        runtime.playing = true;
        break;
      }
      case 'speed':
        runtime.speed = value || 1;
        try { a?.setSpeed?.(runtime.speed); } catch (e) { /* noop */ }
        break;
      case 'reset':
        try { a?.reset?.(); } catch (e) { /* noop */ }
        runtime.ui.resetMessages();
        runtime.t = 0;
        runtime.playing = true;
        runtime.ui.setPresenterState({ playing: true, phaseIndex: 0 });
        runtime.ui.setTimeline({ t: 0, total: STORY_TOTAL, clock: clockAt(0), phaseIndex: 0 });
        runtime.ui.setPhase({ index: 0, phase: PHASES[0] });
        break;
      case 'reconnect':
        location.reload();
        break;
      default: break;
    }
  });

  ui.on('layer', ({ name, on }) => {
    try { currentScene()?.setLayer?.(name, on); } catch (e) { /* noop */ }
  });

  ui.on('camera', (camId) => {
    try { currentScene()?.focusCamera?.(camId); } catch (e) { /* noop */ }
  });

  ui.on('mute', ({ muted }) => setMuted(muted));

  ui.on('fullscreen', () => toggleFullscreen());
}

function setMuted(muted) {
  runtime.muted = !!muted;
  runtime.ui.setMuted(runtime.muted);
  try { runtime.audio?.setMuted?.(runtime.muted); } catch (e) { /* noop */ }
  if (!runtime.muted) {
    try { runtime.audio?.unlock?.(); } catch (e) { /* noop */ }
  }
}

function toggleFullscreen() {
  const d = document;
  if (!d.fullscreenElement) d.documentElement.requestFullscreen?.().catch(() => {});
  else d.exitFullscreen?.().catch(() => {});
}

/* --------------------------------------------------- 真实模型（本地桥） */
// 056 M9：演示桥地址可配（默认本机桥）；云端经 window.PARIS_CHAT_ENDPOINT 覆盖，不再写死随镜像分发。
const CHAT_ENDPOINT = (typeof window !== 'undefined' && window.PARIS_CHAT_ENDPOINT) || 'http://127.0.0.1:8901/chat';

function buildAskContext() {
  const st = runtime.ui?.getState?.() || {};
  const live = currentMetrics();
  const cameras = (runtime.layout.cameras || []).map((c) => {
    const dets = currentFeeds()?.getDetections?.(c.id) || [];
    const persons = dets.filter((d) => (d.kind || d.cls) === 'person').length;
    const vehicles = dets.filter((d) => ['car', 'truck', 'bus', 'motorcycle', 'bicycle'].includes(d.kind || d.cls)).length;
    return { id: c.label || c.id, zone: c.zone || '', visiblePersonBoxes: persons, vehicleBoxes: vehicles, online: true };
  });
  const evs = (runtime.realEvents || []).filter((e) => e.verified !== false).slice(0, 10).map((e) => ({
    camera: (e.camera || '').toUpperCase(), kind: e.kind || '', label: e.label || '',
  }));
  const ev = st.evidence ? { kind: st.evidence.kind, camera: st.evidence.camLabel, time: st.evidence.time, conf: st.evidence.conf } : null;
  return {
    clock: currentClock(), phase: currentPhase().name, phaseId: currentPhase().id,
    activeCamera: st.activeCam || null,
    totalPersons: live.persons,
    totalPersonsNote: '全场合计估算；不等于各路 visiblePersonBoxes 相加',
    metrics: { persons: live.persons, density: live.density, risk: live.risk, visiblePersons: live.visiblePersons, running: live.running, fallen: live.fallen, throwing: live.throwing },
    cameras,
    activeBrief: st.activeCam ? cameraBrief(st.activeCam) : null,
    evidence: ev,
    recentEvents: evs,
  };
}

async function askModel(text) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), 80000);
  try {
    const res = await fetch(CHAT_ENDPOINT, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ message: text, context: buildAskContext() }),
      signal: ctrl.signal,
    });
    const j = await res.json().catch(() => ({}));
    if (!res.ok || !j.ok || !j.text) throw new Error(j.error || `HTTP ${res.status}`);
    return j;
  } finally {
    clearTimeout(timer);
  }
}

/* --------------------------------------------------------------- 全局交互 */
function bindGlobal() {
  const ui = runtime.ui;

  ui.on('ask', async ({ text }) => {
    const pendingId = 'llm-' + Date.now();
    ui.setCommandBusy(true);
    ui.pushAgentMessage({
      id: pendingId, source: 'model', time: currentClock().slice(0, 8),
      text: '<span class="hl">DeepSeek V4.1 Flash 正在研判…</span>', streaming: true,
    });
    try {
      const j = await askModel(text);
      const safeText = String(j.text).replace(/\n/g, '<br>');
      ui.pushAgentMessage({
        id: pendingId, source: 'model', time: currentClock().slice(0, 8),
        text: safeText, done: true, reveal: true,
      });
      const short = String(j.text).replace(/\s+/g, ' ').slice(0, 44);
      ui.setSubtitle(short + (String(j.text).length > 44 ? '…' : ''));
      ui.toast(`DeepSeek V4.1 Flash · ${Number(j.latency_s || 0).toFixed(1)}s`, 'ok');
    } catch (err) {
      ui.pushAgentMessage({
        id: pendingId, source: 'model', time: currentClock().slice(0, 8),
        text: '模型网关暂不可用，已回退本地推演；这不是模型回答。', done: true,
      });
      trackError('模型问答', err);
      ui.toast('DeepSeek 网关不可用，已回退本地', 'bad');
      try {
        const res = await runtime.agent?.command?.(text);
        if (res?.text) ui.pushAgentMessage({ source: 'center', text: res.text, time: currentClock().slice(0, 8) });
      } catch (e) { /* noop */ }
    } finally {
      ui.setCommandBusy(false);
    }
  });

  ui.on('command', async ({ text, source }) => {
    const a = runtime.agent;
    if (!a?.command) { ui.toast('指令通道未就绪', 'bad'); return; }
    ui.setCommandBusy(true);
    try {
      const res = await a.command(text);
      if (res?.text) ui.setSubtitle(res.text);
    } catch (err) {
      trackError('指令执行', err);
      ui.toast('指令执行失败，已回退', 'bad');
    } finally {
      ui.setCommandBusy(false);
    }
  });

  // WASD / 方向键：在广场平面移动相机；输入框/相机 modal 内不抢键
  const walkBlocked = (e) => {
    const t = e.target;
    const tag = (t?.tagName || '').toLowerCase();
    if (tag === 'input' || tag === 'textarea' || tag === 'select' || t?.isContentEditable) return true;
    if (!document.getElementById('camera-modal')?.hidden) return true;
    return false;
  };
  const walkKeys = new Set(['KeyW', 'KeyA', 'KeyS', 'KeyD', 'ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight']);
  document.addEventListener('keydown', (e) => {
    if (walkBlocked(e)) return;
    if (e.code === 'ShiftLeft' || e.code === 'ShiftRight') { walkFast = true; return; }
    if (!walkKeys.has(e.code)) return;
    e.preventDefault();
    heldWalk.add(e.code);
  }, { passive: false });
  document.addEventListener('keyup', (e) => {
    if (e.code === 'ShiftLeft' || e.code === 'ShiftRight') walkFast = false;
    heldWalk.delete(e.code);
  });
  window.addEventListener('blur', () => { heldWalk.clear(); walkFast = false; });

  document.addEventListener('keydown', (e) => {
    const tag = (e.target?.tagName || '').toLowerCase();
    const typing = tag === 'input' || tag === 'textarea' || e.target?.isContentEditable;
    if (e.key === 'Escape') { ui.closeAllModals(); return; }
    if (typing) return;
    const k = e.key.toLowerCase();
    if (k === 'p') { e.preventDefault(); ui.openPresenter(); }
    else if (k === ' ') {
      e.preventDefault();
      runtime.playing = !runtime.playing;
      if (runtime.playing) runtime.agent?.start?.(); else runtime.agent?.pause?.();
      ui.setPresenterState({ playing: runtime.playing });
      ui.toast(runtime.playing ? '继续推演' : '已暂停');
    } else if (k === 'm') {
      e.preventDefault();
      setMuted(!runtime.muted);
    } else if (k === 'f') {
      e.preventDefault();
      toggleFullscreen();
    } else if (/^[1-6]$/.test(k)) {
      e.preventDefault();
      const idx = Number(k) - 1;
      const ph = PHASES[idx];
      if (!ph) return;
      try { runtime.agent?.jumpTo?.(ph.id); } catch (err) { /* noop */ }
      ui.setPhase({ index: idx, phase: ph });
      ui.setPresenterState({ playing: true, phaseIndex: idx });
      runtime.playing = true;
      ui.toast(`跳到阶段 ${idx + 1} · ${ph.name}`);
    }
  });

  document.addEventListener('pointerdown', () => {
    try { runtime.audio?.unlock?.(); } catch (e) { /* noop */ }
  }, { once: true });

  window.addEventListener('resize', () => {
    try { currentScene()?.resize?.(); } catch (e) { /* noop */ }
  });

  window.addEventListener('error', (e) => {
    if (e?.message) trackError('运行时', e.message);
  });
  window.addEventListener('unhandledrejection', (e) => {
    trackError('异步', e.reason?.message || e.reason || 'unknown');
  });

  // 视频条点击已由 ui 内部绑定
}

function bindAudioUnlock() {
  const unlock = () => {
    try { runtime.audio?.unlock?.(); } catch (e) { /* noop */ }
  };
  ['click', 'keydown', 'touchstart'].forEach((ev) => {
    document.addEventListener(ev, unlock, { once: true, passive: true });
  });
}

/* --------------------------------------------------------------- 工具 */
function withTimeout(p, ms) {
  return Promise.race([
    p,
    new Promise((_, rej) => setTimeout(() => rej(new Error(`超时 ${ms}ms`)), ms)),
  ]);
}

function showFatal(err) {
  const box = document.createElement('div');
  box.style.cssText = 'position:fixed;z-index:200;left:50%;top:18px;transform:translateX(-50%);background:#fff;border:1px solid rgba(232,64,38,.3);color:#B8341A;padding:8px 14px;border-radius:10px;font:12px/1.5 -apple-system,sans-serif;box-shadow:0 8px 24px rgba(0,0,0,.12)';
  box.textContent = `启动失败：${err?.message || err}`;
  document.body.appendChild(box);
}
