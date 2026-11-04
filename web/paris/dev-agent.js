/**
 * dev-agent.js · Agent 自测台（不依赖 scene.js / feeds.js / audio.js）
 *
 * 用 mock 的 getMetrics / getDetections / capture 跑完 8:20，检查：
 * 流式文案、数字一致性、跨镜关联、风险升级、预测、建议矩阵、证据、报告、指令路由。
 * 真实接入时只替换 mock 依赖，agent.js 不改。
 */

import { createAgent } from './js/agent.js';

const $ = (id) => document.getElementById(id);
const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const nowSec = () => (typeof performance !== 'undefined' ? performance.now() : Date.now()) / 1000;

const TTS_IDS = new Set(['brief', 'gather', 'tension', 'clash', 'disperse', 'resolve', 'report', 'ack_dispatch', 'ack_lockdown', 'ack_blindspot', 'ack_replay', 'welcome', 'risk_l4', 'evacuate', 'closing']);
const CAM_WEIGHTS = {
  gather: { 'cam-02': 0.40, 'cam-03': 0.35, 'cam-08': 0.15, 'cam-01': 0.10 },
  clash: { 'cam-02': 0.35, 'cam-03': 0.40, 'cam-08': 0.20, 'cam-04': 0.05 },
  exit: { 'cam-04': 0.50, 'cam-03': 0.45, 'cam-05': 0.05 },
  metro: { 'cam-08': 0.60, 'cam-03': 0.30, 'cam-01': 0.10 },
  north: { 'cam-01': 0.60, 'cam-02': 0.30, 'cam-07': 0.10 },
  south: { 'cam-05': 0.65, 'cam-04': 0.20, 'cam-06': 0.15 },
  west: { 'cam-07': 0.50, 'cam-06': 0.40, 'cam-05': 0.10 },
};
const SHARES = {
  baseline: { gather: 0.30, clash: 0, exit: 0.18, metro: 0.17, north: 0.15, south: 0.12, west: 0.08 },
  gather: { gather: 0.74, clash: 0.03, exit: 0.10, metro: 0.05, north: 0.04, south: 0.02, west: 0.02 },
  faceoff: { gather: 0.46, clash: 0.34, exit: 0.08, metro: 0.05, north: 0.04, south: 0.02, west: 0.01 },
  clash: { gather: 0.28, clash: 0.34, exit: 0.18, metro: 0.08, north: 0.06, south: 0.04, west: 0.02 },
  disperse: { gather: 0.18, clash: 0.07, exit: 0.34, metro: 0.18, north: 0.12, south: 0.07, west: 0.04 },
  resolved: { gather: 0.40, clash: 0, exit: 0.20, metro: 0.16, north: 0.12, south: 0.08, west: 0.04 },
};

const logLines = [];
function log(line) {
  const t = new Date().toLocaleTimeString('zh-CN', { hour12: false });
  logLines.push(`${t} ${line}`);
  if (logLines.length > 200) logLines.shift();
  const el = $('log');
  if (el) { el.textContent = logLines.slice(-80).join('\n'); el.scrollTop = el.scrollHeight; }
}

const layout = await fetch('./data/layout.json').then((r) => r.json());
const story = await fetch('./data/story.json').then((r) => r.json());

// ------------------------------------------------------------------ mock world

const mock = {
  phase: 'baseline',
  phaseAt: nowSec(),
  preset: story.segments[0].crowd,
  fromPersons: story.segments[0].crowd.persons,
  persons: story.segments[0].crowd.persons,
  lastMetrics: null,
  detections: {},
  sceneLog: [],
  audioLog: [],
  captureCount: 0,
  blindDeployed: false,
  rampSec: 5,
  units: [],
  barriers: [],
  simClock: '18:20:00',
  clock: '18:20:00',
};

function crowdTarget() {
  return (mock.preset && mock.preset.persons) || 62;
}

function mockMetrics() {
  const t = nowSec();
  const ramp = clamp((t - mock.phaseAt) / Math.max(0.2, mock.rampSec), 0, 1);
  const ease = ramp * ramp * (3 - 2 * ramp);
  const base = mock.fromPersons + (crowdTarget() - mock.fromPersons) * ease;
  const noise = Math.sin(t * 1.7) * 0.008 + Math.sin(t * 0.43) * 0.012;
  mock.persons = Math.max(0, Math.round(base * (1 + noise)));
  const preset = mock.preset || story.segments[0].crowd;
  const share = SHARES[preset.state] || SHARES.baseline;
  const counts = {};
  let used = 0;
  for (const [z, s] of Object.entries(share)) {
    if (z === 'clash') continue;
    counts[z] = Math.round(mock.persons * s);
    used += counts[z];
  }
  counts.clash = Math.max(0, mock.persons - used);
  if (preset.state === 'faceoff' || preset.state === 'clash') {
    counts.clash = Math.max(counts.clash, Math.round(mock.persons * (share.clash || 0)));
  }
  const core = preset.coreAreas || {};
  const zones = {};
  for (const z of ['gather', 'clash', 'exit']) {
    if (core[z] > 0) zones[z] = +(counts[z] / core[z]).toFixed(2);
  }
  const density = +Math.max(0.45 + mock.persons / 1200, ...Object.values(zones)).toFixed(2);
  const running = clamp((preset.running || 0) + Math.sin(t * 0.9) * 0.008, 0, 0.85);
  const m = {
    persons: mock.persons,
    density,
    risk: preset.state === 'clash' ? 'L4' : preset.state === 'faceoff' ? 'L3' : preset.state === 'gather' ? 'L2' : 'L1',
    runningRatio: running,
    flags: preset.flags || 0,
    smoke: preset.smoke || 0,
    fallen: preset.fallen || 0,
    police: preset.police || 0,
    zoneCounts: counts,
    zoneDensities: zones,
    coverage: (() => {
      const audit = polyArea(layout.meta?.auditPoly) || 27776;
      const blindSum = (layout.blindSpots || []).reduce((n, b) => n + (b.area || polyArea(b.poly) || 0), 0);
      const deployed = mock.blindDeployed ? ((layout.blindSpots || []).find((b) => b.id === 'B-02')?.area || 120) : 0;
      const blindPct = +clamp(((blindSum - deployed) / audit) * 100, 0, 100).toFixed(1);
      return { coveredPct: +clamp(100 - blindPct - 8, 55, 96).toFixed(1), overlapPct: 21, blindPct };
    })(),
  };
  mock.lastMetrics = m;
  return m;
}

function mockDetections(camId) {
  const m = mock.lastMetrics || mockMetrics();
  const preset = mock.preset || story.segments[0].crowd;
  let count = 0;
  for (const [zone, zoneCount] of Object.entries(m.zoneCounts)) {
    const w = CAM_WEIGHTS[zone]?.[camId] || 0;
    if (w > 0) count += zoneCount * w;
  }
  count = Math.max(0, Math.round(count));
  const dets = [{ kind: 'crowd', count, conf: 0.92, label: `crowd ${count}` }];
  // 人物小框（真实位置投影的替身，仅用于视觉/证据裁切）
  for (let i = 0; i < Math.min(6, Math.ceil(count / 18)); i++) {
    dets.push({
      kind: 'person',
      conf: 0.86 + i * 0.01,
      label: `person ${(0.86 + i * 0.01).toFixed(2)}`,
      box: [0.12 + (i * 0.13) % 0.7, 0.42 + (i % 3) * 0.1, 0.05, 0.16],
    });
  }
  const st = preset.state;
  if (st === 'faceoff' && camId === 'cam-02') {
    dets.push({ kind: 'throw', conf: 0.72, label: 'throw 0.72', box: [0.38, 0.32, 0.16, 0.24] });
    dets.push({ kind: 'throw', conf: 0.68, label: 'throw 0.68', box: [0.44, 0.36, 0.14, 0.2] });
    dets.push({ kind: 'throw', conf: 0.64, label: 'throw 0.64', box: [0.52, 0.33, 0.12, 0.18] });
  }
  if (st === 'clash') {
    if (camId === 'cam-02') {
      dets.push({ kind: 'throw', conf: 0.81, label: 'throw 0.81', box: [0.36, 0.30, 0.18, 0.26] });
      dets.push({ kind: 'throw', conf: 0.77, label: 'throw 0.77', box: [0.46, 0.34, 0.14, 0.2] });
      dets.push({ kind: 'smoke', conf: 0.76, label: 'smoke 0.76', box: [0.55, 0.24, 0.22, 0.30] });
      dets.push({ kind: 'smoke', conf: 0.72, label: 'smoke 0.72', box: [0.3, 0.28, 0.18, 0.24] });
    }
    if (camId === 'cam-04') {
      dets.push({ kind: 'fall', conf: 0.78, label: 'fall 0.78', box: [0.42, 0.46, 0.16, 0.18] });
    }
    if (camId === 'cam-08') {
      dets.push({ kind: 'risk', conf: 0.71, label: 'risk 0.71', box: [0.18, 0.34, 0.2, 0.3] });
    }
  }
  mock.detections[camId] = dets;
  return dets;
}

// ------------------------------------------------------------------ capture

const sceneCanvas = document.createElement('canvas');
sceneCanvas.width = 960;
sceneCanvas.height = 540;
const sctx = sceneCanvas.getContext('2d');

function polyArea(poly) {
  if (!Array.isArray(poly) || poly.length < 3) return 0;
  let a = 0;
  for (let i = 0; i < poly.length; i++) {
    const [x1, z1] = poly[i];
    const [x2, z2] = poly[(i + 1) % poly.length];
    a += x1 * z2 - x2 * z1;
  }
  return Math.abs(a) / 2;
}

function pseudo(seed) {
  let s = seed % 2147483647;
  if (s <= 0) s += 2147483646;
  return () => (s = (s * 16807) % 2147483647) / 2147483647;
}

function drawCctv(canvas, w, h, camId) {
  const ctx = canvas.getContext('2d');
  const cam = (layout.cameras || []).find((c) => c.id === camId) || { label: camId.toUpperCase(), name: '', zone: '' };
  const dets = mock.detections[camId] || mockDetections(camId);
  const count = dets.find((d) => d.kind === 'crowd')?.count || 0;
  const rnd = pseudo(Number(String(camId).replace(/\D/g, '')) * 7919 + 13);

  // 天空 + 远景
  const sky = ctx.createLinearGradient(0, 0, 0, h);
  sky.addColorStop(0, '#F3E7D3');
  sky.addColorStop(0.45, '#E8DCC8');
  sky.addColorStop(0.46, '#C9C4BC');
  sky.addColorStop(1, '#9FA3A7');
  ctx.fillStyle = sky;
  ctx.fillRect(0, 0, w, h);

  // 奥斯曼立面
  for (let i = 0; i < 7; i++) {
    const bw = w / 7;
    const bh = h * (0.24 + rnd() * 0.12);
    ctx.fillStyle = i % 2 ? '#DED3C2' : '#E8E0D2';
    ctx.fillRect(i * bw, h * 0.28 - bh, bw + 1, bh);
    ctx.fillStyle = '#8C9298';
    ctx.fillRect(i * bw, h * 0.28 - bh - 8, bw + 1, 8);
    ctx.fillStyle = 'rgba(120,110,96,.35)';
    for (let r = 0; r < 3; r++) for (let c = 0; c < 2; c++) {
      ctx.fillRect(i * bw + 8 + c * (bw / 2.4), h * 0.28 - bh + 10 + r * 16, 8, 11);
    }
  }

  // 地面
  const g = ctx.createLinearGradient(0, h * 0.42, 0, h);
  g.addColorStop(0, '#D8CFC0');
  g.addColorStop(1, '#B9BDC2');
  ctx.fillStyle = g;
  ctx.fillRect(0, h * 0.42, w, h * 0.58);

  // 树 / 灯
  for (let i = 0; i < 5; i++) {
    const x = w * (0.08 + i * 0.2);
    ctx.fillStyle = '#6F8F5E';
    ctx.beginPath(); ctx.arc(x, h * 0.42, 10, 0, Math.PI * 2); ctx.fill();
    ctx.fillStyle = '#6B5B4B';
    ctx.fillRect(x - 1, h * 0.42, 2, 16);
  }

  // 人群点阵
  const dots = clamp(Math.round(count / 3.2), 3, 150);
  for (let i = 0; i < dots; i++) {
    const x = w * (0.18 + rnd() * 0.64);
    const y = h * (0.5 + rnd() * 0.34);
    const r = 2 + rnd() * 2.2;
    ctx.fillStyle = ['#2F3A45', '#5B4A3F', '#3E4A56', '#7A6A57', '#2E4258'][Math.floor(rnd() * 5)];
    ctx.beginPath(); ctx.arc(x, y, r, 0, Math.PI * 2); ctx.fill();
  }

  // 检测框
  ctx.lineWidth = Math.max(2, w / 360);
  ctx.font = `${Math.round(w / 52)}px -apple-system, 'PingFang SC', sans-serif`;
  for (const d of dets) {
    if (!d.box) continue;
    const [bx, by, bw, bh] = d.box;
    const x = bx * w, y = by * h, ww = bw * w, hh = bh * h;
    const danger = ['throw', 'fall', 'smoke', 'risk'].includes(d.kind);
    ctx.strokeStyle = danger ? '#FF4D3D' : '#67E8A8';
    ctx.strokeRect(x, y, ww, hh);
    const label = danger ? `${d.kind.toUpperCase()} ${d.conf.toFixed(2)}` : `${d.kind} ${d.conf.toFixed(2)}`;
    ctx.fillStyle = danger ? '#FF4D3D' : '#67E8A8';
    const tw = ctx.measureText(label).width + 8;
    ctx.fillRect(x, y - 14, tw, 14);
    ctx.fillStyle = '#08131F';
    ctx.fillText(label, x + 4, y - 3);
  }

  // 暗角 + 噪点
  const v = ctx.createRadialGradient(w / 2, h / 2, h * 0.25, w / 2, h / 2, h * 0.8);
  v.addColorStop(0, 'rgba(0,0,0,0)');
  v.addColorStop(1, 'rgba(0,0,0,.30)');
  ctx.fillStyle = v;
  ctx.fillRect(0, 0, w, h);
  for (let i = 0; i < w * h / 900; i++) {
    ctx.fillStyle = `rgba(255,255,255,${rnd() * 0.05})`;
    ctx.fillRect(rnd() * w, rnd() * h, 1, 1);
  }

  // HUD
  ctx.fillStyle = 'rgba(0,0,0,.42)';
  ctx.fillRect(0, 0, w, 26);
  ctx.fillStyle = '#E8F0FF';
  ctx.font = `600 ${Math.round(w / 60)}px 'SF Mono', Menlo, monospace`;
  ctx.fillText(`${cam.label} · ${cam.name || cam.zone || ''}`, 10, 17);
  ctx.textAlign = 'right';
  ctx.fillStyle = '#FF6B5B';
  ctx.fillText('● REC', w - 10, 17);
  ctx.textAlign = 'left';
  ctx.fillStyle = 'rgba(0,0,0,.42)';
  ctx.fillRect(0, h - 26, w, 26);
  ctx.fillStyle = '#E8F0FF';
  const stamp = `${mock.clock || mock.simClock} · ${cam.zone || ''} · SIMULATION`;
  ctx.fillText(stamp, 10, h - 8);
  ctx.textAlign = 'right';
  ctx.fillStyle = '#9FE8C0';
  ctx.fillText(`edge count ${count}`, w - 10, h - 8);
  ctx.textAlign = 'left';
}

function mockCapture(camId) {
  mock.captureCount += 1;
  drawCctv(sceneCanvas, sceneCanvas.width, sceneCanvas.height, camId);
  log(`capture(${camId}) #${mock.captureCount}`);
  return sceneCanvas.toDataURL('image/jpeg', 0.82);
}

const scene = {
  setPhase(phaseId) {
    mock.phase = phaseId;
    mock.sceneLog.push(`setPhase:${phaseId}`);
    log(`scene.setPhase(${phaseId})`);
  },
  setCrowdPreset(preset, opts) {
    // mock 世界直接切到目标人数：真实 scene 自己做过渡动画，mock 不做 ramp，
    // 否则高速演示时「段首 3 秒」只走了 0.1 秒真实时间，数字会明显偏低。
    mock.preset = preset;
    mock.fromPersons = preset.persons;
    mock.persons = preset.persons;
    mock.phaseAt = nowSec();
    mock.sceneLog.push(`setCrowdPreset:${preset.state}`);
    log(`scene.setCrowdPreset(state=${preset.state} persons=${preset.persons} flags=${preset.flags} fallen=${preset.fallen})`);
  },
  setLayer(name, on) { mock.sceneLog.push(`setLayer:${name}:${on}`); log(`scene.setLayer(${name}, ${on})`); },
  focusCamera(camId) { mock.sceneLog.push(`focusCamera:${camId}`); log(`scene.focusCamera(${camId})`); },
  setUnits(units) { mock.units = units; if (units.some((u) => u.kind === 'pole')) mock.blindDeployed = true; mock.sceneLog.push(`setUnits:${units.length}`); log(`scene.setUnits(${units.length}) ${units.map((u) => `${u.id}${u.status === 'onsite' ? '✓' : `(${u.etaMin}m)`}`).join(' ')}`); },
  setBarriers(list) { mock.barriers = list; mock.sceneLog.push(`setBarriers:${list.length}`); log(`scene.setBarriers(${list.length}) ${list.map((b) => b.id).join(',')}`); },
  reset() { mock.sceneLog.push('reset'); log('scene.reset()'); },
};

const audio = {
  speak(id) { if (id) { mock.audioLog.push(id); if (!TTS_IDS.has(id)) log(`audio.speak 非法 id: ${id}`); } },
  alarm(level) { mock.audioLog.push(`alarm:${level}`); log(`audio.alarm(${level})`); },
  setMuted() {},
  isMuted() { return true; },
  unlock() {},
};

function showSubtitle(text) {
  const el = $('subtitle');
  if (!el || !text) return;
  el.textContent = text;
  el.classList.add('show');
  clearTimeout(showSubtitle._t);
  showSubtitle._t = setTimeout(() => el.classList.remove('show'), 4200);
}

function showToast(text) { log(`[toast] ${text}`); }

const ui = { setSubtitle: showSubtitle, toast: showToast };

// ------------------------------------------------------------------ main agent

const agent = createAgent({
  layout,
  story,
  getMetrics: mockMetrics,
  getDetections: mockDetections,
  capture: mockCapture,
  audio,
  ui,
  scene,
  stream: { minMs: 20, maxMs: 38, chunkMin: 2, chunkMax: 5 },
});

// ------------------------------------------------------------------ DOM helpers

const feed = $('feed');
const bubbles = new Map();
const counters = { messages: 0, chunks: 0 };
let latestPrediction = null;
let latestReport = null;
const recItems = new Map();
const evidenceItems = new Map();

function sourceLabel(s) {
  return s === 'edge' ? '边缘 · YOLOX-S/CSRNet-lite' : s === 'center' ? '中心 Agent · DeepSeek V4.1 Flash（fast）' : s === 'reply' ? '指令回执' : s;
}

function riskClass(level) {
  return level === 'L4' ? 'l4' : level === 'L3' ? 'l3' : level === 'L2' ? 'l2' : 'l1';
}

function ensureBubble(msg) {
  let el = bubbles.get(msg.id);
  if (el) return el;
  el = document.createElement('div');
  el.className = 'msg ' + (msg.historical ? 'history' : msg.type === 'alert' ? 'alert' : msg.type === 'reply' ? 'reply' : msg.source === 'edge' ? 'edge' : 'center');
  const meta = document.createElement('div');
  meta.className = 'meta';
  const src = document.createElement('b');
  src.textContent = sourceLabel(msg.source);
  meta.appendChild(src);
  const add = (txt) => { const s = document.createElement('span'); s.textContent = txt; meta.appendChild(s); };
  if (msg.historical) add('历史回放');
  if (msg.camera) add(`CAM ${String(msg.camera).replace(/^CAM-?/i, '')}`);
  add(msg.simClock || '');
  add(`置信度 ${Number(msg.confidence || 0).toFixed(2)}`);
  if (msg.estimated) add('EST');
  const body = document.createElement('div');
  body.className = 'txt';
  const span = document.createElement('span');
  const cursor = document.createElement('span');
  cursor.className = 'cursor';
  body.append(span, cursor);
  el.append(meta, body);
  feed.appendChild(el);
  bubbles.set(msg.id, { el, span, cursor });
  return bubbles.get(msg.id);
}

function feedNearBottom() {
  return feed.scrollHeight - feed.scrollTop - feed.clientHeight < 90;
}

agent.on('message', (ev) => {
  const auto = feedNearBottom();
  const b = ensureBubble(ev);
  counters.chunks += 1;
  b.span.textContent = ev.partial || '';
  if (ev.done) {
    counters.messages += 1;
    b.cursor.remove();
    $('msgCount').textContent = `${counters.messages} 条`;
    $('streamStat').textContent = `${counters.chunks} 片段 / ${counters.messages} 条`;
  }
  if (auto) feed.scrollTop = feed.scrollHeight;
});

agent.on('tts', (ev) => {
  showSubtitle(ev.subtitle || ev.text);
  log(`tts(${ev.id}) ${TTS_IDS.has(ev.id) ? '' : '非法 id'}`);
});

agent.on('metrics', (ev) => {
  mock.simClock = ev.simClock;
  mock.clock = ev.simClock;
  $('clock').textContent = ev.simClock;
  $('mPersons').textContent = ev.persons;
  $('mDensity').textContent = Number(ev.density).toFixed(2);
  $('mCoverage').textContent = `${Math.round(ev.coverage.coveredPct)}% / ${Math.round(ev.coverage.blindPct)}%`;
  $('mZones').textContent = `${ev.zoneCounts.gather || 0}/${ev.zoneCounts.clash || 0}/${ev.zoneCounts.exit || 0}`;
  $('elapsed').textContent = `${fmt(ev.elapsed ?? ev.t)} / 8:20`;
  $('segPill').textContent = ev.zoneCounts ? `${ev.persons} 人` : '—';
  updateSegs(ev.elapsed);
});

agent.on('segment', (ev) => {
  $('phasePill').textContent = ev.segment.phaseLabel || ev.segment.name;
  $('segPill').textContent = ev.segment.name;
  safeDrawCams();
});

agent.on('risk', (ev) => {
  const p = $('riskPill');
  p.textContent = `${ev.level} ${ev.label || ''}`;
  p.className = 'pill ' + riskClass(ev.level);
});

agent.on('alert', (ev) => {
  const p = $('riskPill');
  p.textContent = `${ev.level} ${ev.level === 'L4' ? '紧急' : ev.level === 'L3' ? '警戒' : '注意'}`;
  p.className = 'pill ' + riskClass(ev.level);
  log(`ALERT ${ev.level} ${ev.camera || ''} ${ev.title || ''}`);
});

agent.on('prediction', (ev) => {
  latestPrediction = ev;
  renderPrediction(ev);
});

agent.on('recommendation', (ev) => {
  for (const item of ev.items || []) recItems.set(item.id, { ...item, simClock: ev.simClock });
  renderRecs();
});

agent.on('evidence', (ev) => {
  evidenceItems.set(ev.id, ev);
  renderEvidence();
  $('evCount').textContent = `${evidenceItems.size} 张`;
});

agent.on('action', (ev) => {
  if (ev.status === 'done') log(`action ✓ ${ev.kind}${ev.camera || ev.unit || ev.layer || ev.id ? ` ${ev.camera || ev.unit || ev.layer || ev.id}` : ''}`);
});

agent.on('report', (ev) => {
  latestReport = ev;
  $('btnReport').disabled = false;
  log(`report ${ev.id} evidence=${ev.evidenceCount}`);
});

agent.on('end', () => {
  $('runState').textContent = '已结束';
  showToast('推演结束：报告已生成');
});

agent.on('jump', () => {
  for (const b of document.querySelectorAll('.msg .cursor')) b.remove();
  log(`jump → ${agent.getState().segmentId}`);
});

// ------------------------------------------------------------------ render

function fmt(sec) {
  const s = Math.max(0, Math.floor(sec));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, '0')}`;
}

function renderPrediction(p) {
  $('predSub').textContent = `${p.simClock || ''} · 置信度 ${Number(p.confidence).toFixed(2)}`;
  const order = ['east', 'north', 'south'];
  $('pred').innerHTML = (p.exits || []).map((e, i) => `
    <div class="exit ${order[i] || ''}">
      <span>${e.label}</span>
      <div class="bar"><i style="width:${clamp(e.ratio, 0, 100)}%"></i></div>
      <span class="num">${e.ratio}% · ${e.etaMin}′<br><span class="muted">${e.density} 人/㎡</span></span>
    </div>`).join('');
  $('predBasis').textContent = `当前 ${p.persons} 人 · ${p.dispersing} 人 10 分钟内离场 · 瓶颈 ${p.bottleneck?.label || '—'} ${p.bottleneck?.density ?? '—'} 人/㎡ / ${p.bottleneck?.etaMin ?? '—'} 分钟`;
}

function renderRecs() {
  const items = [...recItems.values()];
  $('recSub').textContent = `${items.length} 项`;
  if (!items.length) return;
  const groups = [
    ['immediate', '即时 · 止损 / 防外溢'],
    ['shortTerm', '短期 · 警力 / 限流 / 取证'],
    ['midTerm', '中期 · 补盲 / 护栏 / 复盘'],
  ];
  $('recs').innerHTML = groups.map(([key, label]) => {
    const list = items.filter((i) => i.horizon === key);
    if (!list.length) return '';
    return `<div class="rec-group"><h4>${label}</h4>${list.map((i) => `
      <div class="rec">
        <div class="t"><span>${i.title}</span><span class="muted">置信 ${Number(i.confidence).toFixed(2)}</span></div>
        <div class="r">${i.rationale}</div>
        <div class="x">副作用：${i.sideEffects || '—'} · ${i.eta} · ${i.owner}</div>
      </div>`).join('')}</div>`;
  }).join('');
}

function renderEvidence() {
  const items = [...evidenceItems.values()].slice(-6);
  $('evs').innerHTML = items.map((e) => `
    <div class="ev" title="${e.title}" data-ev="${e.id}">
      <img src="${e.dataURL || ''}" alt="${e.title}">
      <div class="cap"><b>${e.title}</b><span>${e.camera}<br>${e.simClock}</span></div>
    </div>`).join('') || '<div class="muted small">暂无证据图。</div>';
  for (const el of document.querySelectorAll('.ev')) {
    el.addEventListener('click', () => {
      const item = evidenceItems.get(el.dataset.ev);
      if (item?.dataURL) {
        const w = window.open('', '_blank');
        if (w) w.document.write(`<body style="margin:0;background:#111"><img src="${item.dataURL}" style="width:100%;display:block"><div style="color:#fff;font:13px -apple-system;padding:8px 12px">${item.camera} · ${item.simClock} · ${item.title} · 置信度 ${Number(item.confidence).toFixed(2)} · SIMULATION</div></body>`);
      }
    });
  }
}

const camCanvases = new Map();
function initCams() {
  const wrap = $('cams');
  wrap.innerHTML = '';
  for (const cam of layout.cameras || []) {
    const d = document.createElement('div');
    d.className = 'cam-mini';
    const c = document.createElement('canvas');
    c.width = 320; c.height = 180;
    const s = document.createElement('span');
    s.textContent = cam.label;
    d.append(c, s);
    wrap.appendChild(d);
    camCanvases.set(cam.id, c);
  }
}

function safeDrawCams() {
  for (const [camId, canvas] of camCanvases) {
    drawCctv(canvas, canvas.width, canvas.height, camId);
  }
}

function updateSegs(elapsed) {
  const segEls = document.querySelectorAll('.seg');
  segEls.forEach((el) => {
    const start = Number(el.dataset.start);
    const dur = Number(el.dataset.dur);
    const local = clamp(elapsed - start, 0, dur);
    el.classList.toggle('active', elapsed >= start && elapsed < start + dur);
    const bar = el.querySelector('.bar i');
    if (bar) bar.style.width = `${(local / dur) * 100}%`;
  });
}

function initSegs() {
  const segs = agent.getTimeline().getSegments();
  $('segs').innerHTML = segs.map((s) => `
    <div class="seg" data-id="${s.id}" data-start="${s.start}" data-dur="${s.duration}" title="${s.name} ${s.start}–${s.end}s">
      ${s.index + 1}. ${s.name}<div class="bar"><i></i></div>
    </div>`).join('');
  for (const el of document.querySelectorAll('.seg')) {
    el.addEventListener('click', () => agent.jumpTo(el.dataset.id));
  }
}

// ------------------------------------------------------------------ controls

$('btnStart').onclick = () => {
  $('runState').textContent = '运行中';
  agent.start();
  safeDrawCams();
};
$('btnPause').onclick = () => { agent.pause(); $('runState').textContent = '已暂停'; };
$('btnReset').onclick = () => {
  agent.reset();
  mock.fromPersons = mock.persons = story.segments[0].crowd.persons;
  mock.preset = story.segments[0].crowd;
  mock.phaseAt = nowSec();
  bubbles.clear();
  feed.innerHTML = '';
  counters.messages = 0;
  counters.chunks = 0;
  $('msgCount').textContent = '0 条';
  $('streamStat').textContent = '—';
  $('evs').innerHTML = '<div class="muted small">暂无证据图。</div>';
  evidenceItems.clear();
  recItems.clear();
  latestReport = null;
  $('recs').innerHTML = '<div class="muted small">等待 recommendation 事件。</div>';
  $('pred').innerHTML = '';
  $('predBasis').textContent = '—';
  $('runState').textContent = '未启动';
  log('reset');
};
function applyMockRampForSpeed(v) {
  mock.rampSec = v >= 20 ? 0.7 : v >= 8 ? 2 : 5;
}
$('speed').onchange = () => {
  const v = Number($('speed').value);
  agent.setSpeed(v);
  applyMockRampForSpeed(v);
  $('speedPill').textContent = `${v}×`;
};
applyMockRampForSpeed(8);
$('btnClash').onclick = () => { agent.jumpTo('clash'); $('speed').value = '2'; agent.setSpeed(2); applyMockRampForSpeed(2); $('speedPill').textContent = '2×'; };
$('btnReport').onclick = () => {
  if (!latestReport) {
    const r = agent.generateReport();
    latestReport = r;
  }
  openReport(latestReport?.html || '');
};
$('btnCmd').onclick = runCommand;
$('cmdInput').onkeydown = (e) => { if (e.key === 'Enter') runCommand(); };

async function runCommand() {
  const input = $('cmdInput');
  const text = input.value.trim();
  if (!text) return;
  input.value = '';
  const t0 = performance.now();
  const res = await agent.command(text);
  log(`command(${JSON.stringify(text)}) → ${res.intent} · ${Math.round(performance.now() - t0)}ms · actions=${res.actions.length}`);
  if (res.tts) log(`command tts=${res.tts}`);
}

function initChips() {
  const shortcuts = agent.getShortcuts();
  $('chips').innerHTML = shortcuts.map((s) => `<span class="chip" data-text="${s.text}">${s.label}</span>`).join('');
  for (const el of document.querySelectorAll('.chip')) {
    el.addEventListener('click', () => { $('cmdInput').value = el.dataset.text; runCommand(); });
  }
}

// ------------------------------------------------------------------ report modal

function openReport(html) {
  $('reportFrame').srcdoc = html;
  $('reportModal').classList.add('show');
}
window.__dev = {
  agent,
  mock,
  lastSelftestReport: null,
  reportPrint() { if (latestReport) alert('请在报告预览内点「打印 / 导出 PDF」（报告页自带按钮）。'); },
  reportDownload() { if (latestReport) latestReport.download('download'); },
  closeReport() { $('reportModal').classList.remove('show'); },
};

agent.on('report', (ev) => { latestReport = ev; });

// ------------------------------------------------------------------ self test

const checkState = new Map();
function setCheck(id, pass, detail, pending = false) {
  checkState.set(id, { pass, detail, pending });
  renderChecks();
}
function renderChecks() {
  const rows = [...checkState.entries()].map(([id, c]) => {
    const st = c.pending ? 'pending' : c.pass ? 'pass' : 'fail';
    return `<div class="check"><span class="st ${st}">${st === 'pass' ? 'PASS' : st === 'fail' ? 'FAIL' : '……'}</span><span class="d"><b>${id}</b> ${c.detail || ''}</span></div>`;
  }).join('');
  $('checks').innerHTML = rows || '<div class="muted small">运行「一键自测」后显示。</div>';
  const vals = [...checkState.values()].filter((c) => !c.pending);
  const fails = vals.filter((c) => !c.pass).length;
  $('checkSummary').textContent = vals.length ? `${vals.length - fails} / ${vals.length} 通过${fails ? ` · ${fails} 项失败` : ''}` : '—';
  $('checkSummary').className = 'summary-line ' + (vals.length && !fails ? 'pass' : fails ? 'fail' : '');
  $('checkStat').textContent = vals.length ? `${vals.length - fails}/${vals.length}` : '未运行';
}

function evaluateCollected(C) {
  const results = [];
  const add = (id, pass, detail) => results.push({ id, pass, detail });

  add('时长 / 分段', story.segments.length === 6 && story.meta.duration === 500,
    `segments=${story.segments.length} duration=${story.meta.duration}s beats=${story.segments.reduce((n, s) => n + s.beats.length, 0)}`);

  const allMsgs = C.messages;
  const uniqueMsgs = new Set(C.messages.map((m) => m.id)).size;
  add('研判条数', allMsgs.length >= 50 && uniqueMsgs === allMsgs.length,
    `messages=${allMsgs.length} unique=${uniqueMsgs}, chunks=${C.chunks}, maxChunk=${C.maxChunk}`);
  add('流式分片 2–5 字', C.maxChunk <= 5 && C.chunks > allMsgs.length * 3, `chunks=${C.chunks} maxChunk=${C.maxChunk}`);

  const badShapes = C.messageMeta.filter((m) => !m.source || m.confidence == null || m.camera === undefined || !('evidenceRef' in m));
  add('消息字段 source/camera/confidence/evidenceRef', badShapes.length === 0, `异常 ${badShapes.length} 条`);

  const tokenLeft = C.messages.filter((m) => /\{\{|\bNaN\b|undefined|\[object Object\]/.test(m.text));
  add('模板 token 全部解析', tokenLeft.length === 0 && C.missingTokens.length === 0,
    `残留=${tokenLeft.length} missingTokens=[${C.missingTokens.join(',')}]${tokenLeft.length ? ` 例：${tokenLeft[0].text.slice(0, 90)}` : ''}`);

  const badTts = C.tts.filter((x) => !TTS_IDS.has(x.id));
  add('TTS 只用契约 id', badTts.length === 0 && C.tts.length >= 6, `ids=${[...new Set(C.tts.map((x) => x.id))].join(',')}`);

  const clashAlerts = C.alerts.filter((a) => a.segmentId === 'clash' || (a.simClock >= '18:46' && a.segmentId == null));
  add('冲突阶段 ≥2 高危告警', clashAlerts.filter((a) => a.level === 'L4').length >= 2, `L4 alerts=${clashAlerts.filter((a) => a.level === 'L4').length}`);

  const evCount = C.evidence.length;
  add('证据图 ≥3', evCount >= 3, `evidence=${evCount} · capture=${C.captureCount}`);
  const evZoom = C.evidence.filter((e) => e.zoom && e.dataURL);
  const highRiskEv = C.evidence.filter((e) => e.severity === 'L3' || e.severity === 'L4');
  add('证据图自动放大 + 可截图', evZoom.length >= 3 && highRiskEv.every((e) => e.zoom && e.dataURL),
    `zoom+dataURL=${evZoom.length}/${evCount}（高危 ${highRiskEv.length} 张全部放大）`);
  const evAlerts = C.alerts.filter((a) => a.evidence);
  add('高危告警携带 evidence', evAlerts.length >= 2 && evAlerts.every((a) => a.evidence?.id), `alerts with evidence=${evAlerts.length}`);

  const preds = C.predictions;
  const last = preds[preds.length - 1];
  const sum = last ? last.exits.reduce((n, e) => n + e.ratio, 0) : 0;
  add('预测：3 出口比例合计 100%', last && Math.abs(sum - 100) <= 2, `ratios=${last ? last.exits.map((e) => `${e.ratio}%`).join('/') : '—'} sum=${sum}`);
  add('预测：ETA / 瓶颈密度有值', last && last.exits.every((e) => e.etaMin > 0 && e.density > 0) && last.bottleneck?.density > 0,
    last ? last.exits.map((e) => `${e.label} ${e.etaMin}min ${e.density}人/㎡`).join('；') : '—');
  const ratioSigs = new Set(preds.map((p) => p.exits.map((e) => e.ratio).join(',')));
  add('预测随状态变化', ratioSigs.size >= 2, `不同比例组合=${ratioSigs.size}`);

  const recs = [...new Map(C.recommendations.flatMap((r) => (r.items || []).map((i) => [i.id, i]))).values()];
  const horizons = new Set(recs.map((r) => r.horizon));
  const missingFields = recs.filter((r) => !r.rationale || !r.risk || !r.eta || !r.owner || !r.sideEffects);
  add('建议矩阵三档齐全', horizons.has('immediate') && horizons.has('shortTerm') && horizons.has('midTerm'),
    `horizons=${[...horizons].join(',')} items=${recs.length}`);
  add('建议字段 rationale/risk/eta/owner/sideEffects', missingFields.length === 0, `缺字段=${missingFields.length}`);

  const riskLevels = C.riskLevels;
  add('风险 L1→L4 升级', riskLevels.includes('L1') && riskLevels.includes('L2') && riskLevels.includes('L3') && riskLevels.includes('L4'),
    `levels=${riskLevels.join('→')}`);

  const report = C.reports[C.reports.length - 1];
  const html = report?.html || '';
  const reportOk = !!report && /^<!doctype html>/i.test(html.trim()) && /<style>/.test(html)
    && /data:image\//.test(html) && /SIMULATION/.test(html) && /局限声明/.test(html)
    && /覆盖与盲区/.test(html) && (html.match(/<figure class="ev"/g) || []).length >= 3;
  add('报告 payload html 为完整文档', reportOk,
    `report=${report?.id || '—'} doctype=${/^<!doctype html>/i.test(html.trim())} style=${/<style>/.test(html)} dataURL=${/data:image\//.test(html)} evidenceImgs=${(html.match(/<figure class="ev"/g) || []).length} html=${html.length}B`);

  const mismatch = C.numericMismatch;
  add('文案数字与 metrics 一致', mismatch.length === 0, `偏差 ${mismatch.length} 条${mismatch.length ? `（例：${mismatch[0].detail}）` : ''}`);

  const cmd = C.commands;
  add('指令：预测 / 为什么 / 封闭+医疗', cmd.length >= 3 && cmd.every((c) => /\d/.test(c.text)),
    cmd.map((c) => `${c.intent}:${c.text.split('\n')[0].slice(0, 26)}…`).join(' | '));
  add('指令动作真实下发 scene', C.sceneAfterCommands >= 3, `scene calls=${C.sceneAfterCommands}`);
  add('指令耗时 0.6–2s', cmd.every((c) => c.ms >= 550 && c.ms <= 2400), cmd.map((c) => `${c.ms}ms`).join(','));

  add('跳段：jumpTo(clash) 生效', C.jump?.segmentId === 'clash' && C.jump?.presetState === 'clash',
    `segment=${C.jump?.segmentId} preset=${C.jump?.presetState}`);
  add('跳段 backfill 4–6 条历史研判', (C.jump?.backfill ?? 0) >= 4 && C.replayMessages >= 4,
    `backfilled=${C.jump?.backfill} replayCards=${C.replayMessages}`);
  add('跳段恢复证据卡', C.replayEvidence >= 1, `replayEvidence=${C.replayEvidence}`);

  return results;
}

async function runSelfTest() {
  checkState.clear();
  renderChecks();
  $('checkStat').textContent = '运行中…';
  $('checkSummary').textContent = '自测进行中（30×，约 25s）…';
  log('=== self test start ===');

  // 重置 mock 世界
  mock.preset = story.segments[0].crowd;
  mock.fromPersons = mock.persons = story.segments[0].crowd.persons;
  mock.phaseAt = nowSec();
  mock.captureCount = 0;
  mock.sceneLog.length = 0;
  mock.audioLog.length = 0;
  mock.blindDeployed = false;
  mock.units = [];
  mock.barriers = [];
  mock.rampSec = 0.45;

  const C = {
    messages: [], chunks: 0, maxChunk: 0, messageMeta: [], missingTokens: [],
    tts: [], alerts: [], predictions: [], recommendations: [], evidence: [],
    reports: [], riskLevels: [], numericMismatch: [], commands: [], sceneBeforeCommands: 0, sceneAfterCommands: 0,
    jump: null, captureCount: 0, replayMessages: 0, replayEvidence: 0,
  };
  let lastMessageBasis = null;

  const H = createAgent({
    layout, story,
    getMetrics: mockMetrics,
    getDetections: mockDetections,
    capture: mockCapture,
    audio: { speak() {}, alarm() {}, setMuted() {}, isMuted() { return true; } },
    ui: {},
    scene,
    stream: { minMs: 0, maxMs: 0, chunkMin: 2, chunkMax: 5 },
  });

  H.on('message', (ev) => {
    C.chunks += 1;
    C.maxChunk = Math.max(C.maxChunk, (ev.delta || '').length);
    if (ev.start) {
      lastMessageBasis = ev.basis;
      const snap = H.getState();
      if (ev.basis && snap.metrics) {
        const dp = Math.abs((ev.basis.persons ?? 0) - snap.metrics.persons);
        if (dp > 3) C.numericMismatch.push({ detail: `persons ${ev.basis.persons} vs ${snap.metrics.persons}` });
      }
    }
    if (ev.done) {
      if (ev.historical) C.replayMessages += 1;
      C.messages.push({ id: ev.id, text: ev.text, historical: !!ev.historical });
      C.messageMeta.push({ source: ev.source, camera: ev.camera, confidence: ev.confidence, evidenceRef: ev.evidenceRef });
      if (/\{\{|NaN|undefined/.test(ev.text)) C.numericMismatch.push({ detail: `text: ${ev.text.slice(0, 40)}` });
    }
  });
  H.on('tts', (ev) => C.tts.push(ev));
  H.on('alert', (ev) => C.alerts.push(ev));
  H.on('prediction', (ev) => C.predictions.push(ev));
  H.on('recommendation', (ev) => C.recommendations.push(ev));
  H.on('evidence', (ev) => { C.evidence.push(ev); if (ev.historical) C.replayEvidence += 1; });
  H.on('report', (ev) => C.reports.push(ev));
  H.on('risk', (ev) => { if (!C.riskLevels.includes(ev.level)) C.riskLevels.push(ev.level); });

  H.setSpeed(30);
  const ended = new Promise((res) => H.on('end', res));
  H.start();
  await ended;
  H.flushMessages();
  await sleep(400);
  C.missingTokens = H.getState().missingTokens;
  C.captureCount = mock.captureCount;

  // 指令测试（结束后仍可下指令，状态保留）
  const cmdTexts = ['预测未来十分钟各出口人流', '为什么升到 L4', '封闭东口并派医疗'];
  C.sceneBeforeCommands = mock.sceneLog.length;
  for (const text of cmdTexts) {
    const t0 = performance.now();
    const res = await H.command(text);
    C.commands.push({ text: res.text, intent: res.intent, tts: res.tts, actions: res.actions.length, ms: Math.round(performance.now() - t0) });
  }
  C.sceneAfterCommands = mock.sceneLog.length - C.sceneBeforeCommands;

  // 跳段测试
  const jumpSnap = H.jumpTo('clash');
  await sleep(220);
  C.jump = { segmentId: H.getState().segmentId, presetState: mock.preset.state, backfill: jumpSnap.backfilled || 0 };

  const results = evaluateCollected(C);
  for (const r of results) setCheck(r.id, r.pass, r.detail);
  const fails = results.filter((r) => !r.pass);
  log(`=== self test done: ${results.length - fails.length}/${results.length} pass ===`);
  $('runState').textContent = fails.length ? `自测失败 ${fails.length} 项` : '自测通过';
  $('checkSummary').textContent = `${results.length - fails.length} / ${results.length} 通过${fails.length ? ` · ${fails.length} 项失败` : ''}`;
  // 自测用独立 agent，但共享 mock 世界：结束后把 mock 恢复到主 agent 当前阶段，避免串状态
  const mainState = agent.getState();
  mock.preset = mainState.segment?.crowd || story.segments[0].crowd;
  mock.fromPersons = mainState.metrics?.persons ?? mock.preset.persons;
  mock.persons = mock.fromPersons;
  mock.phaseAt = nowSec();
  mock.detections = {};
  mock.blindDeployed = Object.values(mainState.flags?.blindSpots || {}).some((v) => v === 'deploy' || v === 'dispatch');
  mock.units = mainState.units || [];
  mock.barriers = mainState.barriers || [];
  mock.captureCount = 0;
  mock.rampSec = 5;
  window.__dev.lastSelftestReport = C.reports[C.reports.length - 1]?.html || null;
  H.dispose();
  return results;
}

$('btnSelftest').onclick = async () => {
  $('btnSelftest').disabled = true;
  try { await runSelfTest(); } catch (err) { console.error(err); log(`self test error: ${err.message}`); $('checkSummary').textContent = `自测异常：${err.message}`; }
  $('btnSelftest').disabled = false;
};

// ------------------------------------------------------------------ boot

initSegs();
initCams();
initChips();
safeDrawCams();
setCheck('启动', true, '等待运行：默认 8×，可点「一键自测」。');
log('dev-agent ready · mock metrics / mock scene');

// 首屏自动以 8× 跑起来，方便直接看文案节奏；暂停后可用 presenter 控件。
agent.setSpeed(8);
$('speed').value = '8';
$('speedPill').textContent = '8×';
setTimeout(() => { agent.start(); $('runState').textContent = '运行中'; }, 600);

// cam 缩略图低频刷新
setInterval(() => {
  if (document.hidden) return;
  try { safeDrawCams(); } catch (e) { /* ignore */ }
}, 1600);
