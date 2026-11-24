/**
 * js/agent.js · 边缘小模型 + 中心 Agent 推演引擎
 *
 * 契约（docs/CONTRACT.md §2.5）：
 *   createAgent({layout, story, getMetrics, getDetections, capture, audio, ui, scene})
 *     -> { start, pause, reset, jumpTo, setSpeed, command, getState, on, getState, ... }
 *
 * 设计要点：
 * 1. **所有数字运行时读取**：人数/密度/区域/覆盖来自 getMetrics()，每路人数/风险框来自
 *    getDetections(camId)；story.json 里的 {{token}} 在发声时用当前状态替换。
 *    场景未就绪（getMetrics 返回空）时退回「由 crowd preset 推导的估计值」，并在消息元数据
 *    里标 estimated=true，绝不把估计说成检测结果。
 * 2. 流式输出：每条研判按 2–5 字 / 20–38ms 切块发 `message` 事件（模拟 token 流）。
 * 3. 风险 L1–L4 由状态计算（密度/增速/奔跑/倒地/烟雾/风险框/人群状态/对峙间距），
 *    升级给触发条件与依据，降级有 90s 保持（避免抖动）。
 * 4. 人流预测按 layout.storyZones.exitTargets + 当前人数/速度/密度/封控状态实时计算
 *    5 分钟与 10 分钟的出入口比例、ETA、瓶颈密度。
 * 5. 处置建议分即时/短期/中期，每条含 rationale / risk / eta / owner / sideEffects。
 * 6. 高危事件自动 capture(camId) 取证据图，存入 state.evidence，供证据卡与报告复用。
 * 7. command(text) 走 commands.js 解析，动作真的调用 scene（focusCamera/setLayer/
 *    setUnits/setBarriers），并有 0.6–2s 的「执行中」过程。
 *
 * 事件：on('message'|'alert'|'recommendation'|'prediction'|'evidence'|'report'|'tts'|'action'
 *          |'segment'|'metrics'|'risk'|'command'|'end'|'reset')
 */

import { createTimeline, formatClock } from './story.js';
import { parseCommand, buildActions, renderReceipt, SHORTCUTS } from './commands.js';
import { renderReport, exportReport } from './report.js?v=walk9';

// 与 data/audio.json（15 条）保持一致；story.json 只引用 §4.1 的 11 个主 id，
// 另外 4 个（welcome/risk_l4/evacuate/closing）由 agent 在运行时按场景触发。
const TTS_IDS = new Set([
  'brief', 'gather', 'tension', 'clash', 'disperse', 'resolve', 'report',
  'ack_dispatch', 'ack_lockdown', 'ack_blindspot', 'ack_replay',
  'welcome', 'risk_l4', 'evacuate', 'closing',
  // 现场 PA 法语广播
  'fr_warn_disperse', 'fr_order_projectiles', 'fr_gas_warning', 'fr_evacuate_metro', 'fr_metro_announce',
]);

const RISK_LABEL = { L1: '关注', L2: '注意', L3: '警戒', L4: '紧急' };
const RISK_RANK = { L1: 1, L2: 2, L3: 3, L4: 4 };
const CROWD_STATE_WEIGHT = {
  baseline: 0,
  gather: 0.12,
  faceoff: 0.18,
  clash: 0.26,
  disperse: 0.28,
  resolved: 0,
};
const CROWD_STATE_LABEL = {
  baseline: '日常',
  gather: '聚集',
  faceoff: '对峙',
  clash: '冲突',
  disperse: '外溢',
  resolved: '收拢',
};

const EXIT_CFG = {
  P3: { zone: 'exit', label: '东 · 共和国大道', capacity: 22, throat: 36 },
  P1: { zone: 'north', label: '北 · 地铁北口', capacity: 12, throat: 28 },
  P5: { zone: 'south', label: '南 · 巴士底方向', capacity: 9, throat: 26 },
};

const ZONE_LABEL = {
  east: '东口 · 共和国大道',
  metro: '地铁 B 口（东侧）',
  north: '北 · 地铁北口',
  south: '南侧公交站',
  west: '西侧马让塔大道',
  plaza: '广场中心',
};

const CAM_ZONE = {
  'cam-01': 'north', 'cam-02': 'gather', 'cam-03': 'gather', 'cam-04': 'exit',
  'cam-05': 'south', 'cam-06': 'west', 'cam-07': 'west', 'cam-08': 'metro',
};

// 新街区几何：东侧集结/冲突区由 cam-02/03/08 覆盖，北向地铁北口由 cam-01/02 覆盖，
// 东南疏散口 cam-04，南侧 cam-05，西侧纪念碑 cam-07/06。权重用于 scene 未提供逐路人数时的分摊。
const CAM_WEIGHTS = {
  gather: { 'cam-02': 0.40, 'cam-03': 0.35, 'cam-08': 0.15, 'cam-01': 0.10 },
  clash: { 'cam-02': 0.35, 'cam-03': 0.40, 'cam-08': 0.20, 'cam-04': 0.05 },
  exit: { 'cam-04': 0.50, 'cam-03': 0.45, 'cam-05': 0.05 },
  metro: { 'cam-08': 0.60, 'cam-03': 0.30, 'cam-01': 0.10 },
  north: { 'cam-01': 0.60, 'cam-02': 0.30, 'cam-07': 0.10 },
  south: { 'cam-05': 0.65, 'cam-04': 0.20, 'cam-06': 0.15 },
  west: { 'cam-07': 0.50, 'cam-06': 0.40, 'cam-05': 0.10 },
};

const ZONE_SHARES = {
  baseline: { gather: 0.30, clash: 0, exit: 0.18, metro: 0.17, north: 0.15, south: 0.12, west: 0.08 },
  gather: { gather: 0.74, clash: 0.03, exit: 0.10, metro: 0.05, north: 0.04, south: 0.02, west: 0.02 },
  faceoff: { gather: 0.46, clash: 0.34, exit: 0.08, metro: 0.05, north: 0.04, south: 0.02, west: 0.01 },
  clash: { gather: 0.28, clash: 0.34, exit: 0.18, metro: 0.08, north: 0.06, south: 0.04, west: 0.02 },
  disperse: { gather: 0.18, clash: 0.07, exit: 0.34, metro: 0.18, north: 0.12, south: 0.07, west: 0.04 },
  resolved: { gather: 0.40, clash: 0, exit: 0.20, metro: 0.16, north: 0.12, south: 0.08, west: 0.04 },
};

const DEFAULT_COVERAGE = { coveredPct: 86, overlapPct: 21, blindPct: 9 };
const L4_CONDITIONS = '投掷 ≥2 枚/分钟、倒地 ≥1 人、或烟雾出现，三者任一成立即触发 L4';

// ------------------------------------------------------------------ helpers

const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));
const numOr = (v, d) => (typeof v === 'number' && Number.isFinite(v) ? v : d);
const round = (v, d = 0) => {
  const p = Math.pow(10, d);
  return Math.round((Number(v) + Number.EPSILON) * p) / p;
};
const fmt1 = (v) => (Number.isFinite(Number(v)) ? Number(v).toFixed(1) : '—');
const signed = (v) => (Number(v) > 0 ? `+${Number(v)}` : String(Number(v) || 0));
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function normCam(v) {
  if (v == null) return null;
  const m = String(v).match(/(\d{1,2})/);
  if (!m) return null;
  const n = Number(m[1]);
  return n >= 1 && n <= 8 ? `cam-0${n}` : null;
}
const camLabel = (id) => (id ? id.toUpperCase() : null);

function dist(a, b) {
  if (!a || !b) return 0;
  const dx = (a[0] ?? a.x) - (b[0] ?? b.x);
  const dz = (a[1] ?? a.z) - (b[1] ?? b.z);
  return Math.sqrt(dx * dx + dz * dz);
}

function polyCentroid(poly) {
  if (!Array.isArray(poly) || !poly.length) return [0, 0];
  let sx = 0, sz = 0;
  for (const p of poly) { sx += p[0]; sz += p[1]; }
  return [sx / poly.length, sz / poly.length];
}

function zonePolyArea(poly) {
  if (!Array.isArray(poly) || poly.length < 3) return 0;
  let a = 0;
  for (let i = 0; i < poly.length; i++) {
    const [x1, z1] = poly[i];
    const [x2, z2] = poly[(i + 1) % poly.length];
    a += x1 * z2 - x2 * z1;
  }
  return Math.abs(a) / 2;
}

function safeInvoke(obj, name, ...args) {
  if (!obj || typeof obj[name] !== 'function') return undefined;
  try { return obj[name](...args); } catch (err) { console.warn(`[agent] ${name} failed`, err); }
}

function normalizeRatio(v, fallback = 0) {
  const n = Number(v);
  if (!Number.isFinite(n)) return fallback;
  if (n > 1.5) return clamp(n / 100, 0, 1);
  return clamp(n, 0, 1);
}

// ------------------------------------------------------------------ agent

export function createAgent(options = {}) {
  const {
    layout = {},
    story,
    getMetrics,
    getDetections,
    capture,
    audio,
    ui,
    scene,
    now,
    uiMode = 'events',
    stream = {},
    historyWindow: HISTORY_WINDOW = 43.1, // 5 分钟剧情时间（18:20→19:18 压缩 6.96×）
  } = options;

  if (!story || !Array.isArray(story.segments)) {
    throw new Error('[agent] story.json 缺失或格式不正确');
  }

  // 契约里 createAgent 没有 scene 参数，但动作必须真的驱动场景：
  // 同时支持直接传 scene、通过 attachScene() 后挂、或从 ui.scene 兜底。
  let sceneApi = scene || options.world || (ui && ui.scene) || null;
  const metricsSource = () => (typeof getMetrics === 'function' ? getMetrics() : safeInvoke(sceneApi, 'getMetrics'));
  const detectSource = (camId) => (typeof getDetections === 'function' ? getDetections(camId) : safeInvoke(sceneApi, 'getDetections', camId));
  const captureSource = (camId, opts) => (typeof capture === 'function' ? capture(camId, opts) : safeInvoke(sceneApi, 'capture', camId));

  const streamMinMs = numOr(stream.minMs, 20);
  const streamMaxMs = numOr(stream.maxMs, 38);
  const streamChunkMin = numOr(stream.chunkMin, 2);
  const streamChunkMax = numOr(stream.chunkMax, 5);
  const meta = {
    clockStart: story.meta?.clockStart || '18:20:00',
    clockScale: numOr(story.meta?.clockScale, 6.96),
  };
  const scale = meta.clockScale;

  // ---------------- state ----------------
  const state = {
    started: false,
    playing: false,
    ended: false,
    elapsed: 0,
    simClock: formatClock(0, meta),
    segmentId: null,
    segment: null,
    segmentLocal: 0,
    metrics: null,
    prevMetrics: null,
    cameras: {},
    camHistory: [],
    history: [],
    risk: { level: 'L1', score: 0, drivers: [], confidence: 0.9, since: 0, candidate: null, candidateTicks: 0, l4Since: null, peak: 'L1', peakDrivers: [], peakConfidence: 0.9 },
    prediction: null,
    evidence: [],
    evidenceSeq: 0,
    recommendations: { immediate: [], shortTerm: [], midTerm: [] },
    recLog: [],
    units: [],
    barriers: [],
    flags: { metroLockdown: false, evacuated: false, press: false, broadcast: 0, blindSpots: {} },
    lastDispatch: null,
    messages: [],
    timeline: [],
    actionsLog: [],
    beatsSeen: 0,
    actionCount: 0,
    segmentStats: {},
    firstAlertAt: null,
    firstEdgeAlertAt: null,
    firstCenterAt: null,
    firstGatherAt: null,
    firstClashAt: null,
    firstControlAt: null,
    lastAlertAt: null,
    lastAlertLevel: null,
    missingTokens: new Set(),
    report: null,
    reportAt: null,
    backfilledKeys: new Set(),
    jumpInstant: false,
    dirty: true,
    tickAt: 0,
    streamSeq: 0,
    lastLevel: 'L1',
  };

  let disposed = false;
  const listeners = new Map();
  function on(ev, cb) {
    if (typeof cb !== 'function') return () => {};
    if (!listeners.has(ev)) listeners.set(ev, new Set());
    listeners.get(ev).add(cb);
    return () => off(ev, cb);
  }
  function off(ev, cb) {
    const set = listeners.get(ev);
    if (set) set.delete(cb);
  }
  function emit(ev, payload) {
    const set = listeners.get(ev);
    if (set) for (const cb of [...set]) {
      try { cb(payload); } catch (err) { console.error('[agent] listener error', ev, err); }
    }
    const handler = options['on' + ev.charAt(0).toUpperCase() + ev.slice(1)];
    if (typeof handler === 'function') {
      try { handler(payload); } catch (err) { console.error('[agent] handler error', ev, err); }
    }
  }

  const timeline = createTimeline(story, { now });
  const segments = timeline.getSegments();
  const segmentById = new Map(segments.map((s) => [s.id, s]));

  function activeCrowd() {
    return state.segment?.crowd || segments[0]?.crowd || { persons: 60, state: 'baseline' };
  }

  function clockAt(t) {
    return formatClock(t, meta);
  }

  // ---------------- metrics ----------------

  function fallbackPersons(preset, elapsed) {
    const base = numOr(preset.persons, 60);
    // 段内缓慢漂移 ±3%，避免静态数字看起来像贴图
    const drift = 1 + 0.03 * Math.sin(elapsed / 11 + (preset.persons || 0));
    return Math.max(0, Math.round(base * drift));
  }

  function fallbackZoneCounts(persons, preset) {
    const share = ZONE_SHARES[preset.state] || ZONE_SHARES.baseline;
    const out = {};
    const zones = Object.keys(share);
    let acc = 0;
    zones.forEach((zone, i) => {
      if (i === zones.length - 1) out[zone] = Math.max(0, persons - acc);
      else { out[zone] = Math.round(persons * share[zone]); acc += out[zone]; }
    });
    return out;
  }

  function normalizeZoneCounts(rawCounts, persons, preset) {
    const fallback = fallbackZoneCounts(persons, preset);
    if (!rawCounts || typeof rawCounts !== 'object') return fallback;
    const has = (k) => Number.isFinite(Number(rawCounts[k]));
    // 当前 scene 的 zone 口径：Z4 metro = 地铁北口，Z5 public = 南侧公交，Z6 monument = 西侧纪念碑
    const map = { gather: 'gather', clash: 'clash', exit: 'exit', north: 'metro', south: 'public', west: 'monument' };
    const out = { ...fallback };
    let mapped = 0;
    for (const [dest, src] of Object.entries(map)) {
      if (has(src)) { out[dest] = Math.max(0, Math.round(Number(rawCounts[src]))); mapped += 1; }
    }
    if (has('north')) out.north = Math.max(0, Math.round(Number(rawCounts.north)));
    if (has('south')) out.south = Math.max(0, Math.round(Number(rawCounts.south)));
    if (has('west')) out.west = Math.max(0, Math.round(Number(rawCounts.west)));
    // 地铁 B 口（东侧）在 scene 里没有独立 zone，只给一个份额，不用剩余人数硬凑
    const share = (ZONE_SHARES[preset.state] || ZONE_SHARES.baseline).metro;
    out.metro = Math.max(0, Math.min(Math.round(persons * share), persons));
    if (mapped === 0) return fallback;
    // 高倍速演示时人群还没走到集结/冲突区，scene 会返回 gather=clash=0；
    // 此时用 crowd preset 的段内分布兜底，避免文案出现「集结 0 人」自相矛盾。
    const hot = { gather: 1, faceoff: 1, clash: 1, disperse: 1 }[preset.state];
    const shareAll = ZONE_SHARES[preset.state] || ZONE_SHARES.baseline;
    const sceneHot = (out.gather || 0) + (out.clash || 0);
    const expectHot = (shareAll.gather + shareAll.clash) * persons;
    if (hot && sceneHot < expectHot * 0.35) {
      out.gather = Math.max(out.gather || 0, fallback.gather || 0);
      out.clash = Math.max(out.clash || 0, fallback.clash || 0);
    }
    const sum = Object.values(out).reduce((a, b) => a + b, 0);
    if (sum > persons * 1.05) {
      const factor = (persons * 1.02) / sum;
      for (const k of Object.keys(out)) out[k] = Math.round(out[k] * factor);
    }
    return out;
  }

  function auditAreaM2() {
    const poly = layout.meta?.auditPoly;
    if (Array.isArray(poly) && poly.length >= 3) return Math.max(1, zonePolyArea(poly));
    const e = layout.meta?.extent;
    return e && e.w && e.h ? e.w * e.h : 27776;
  }

  function defaultCoverage() {
    const blindSum = (layout.blindSpots || []).reduce((n, b) => n + (b.area || zonePolyArea(b.poly)), 0);
    const blindPct = round(clamp((blindSum / auditAreaM2()) * 100, 0, 100), 1);
    return {
      coveredPct: round(clamp(100 - blindPct - 8, 55, 96), 1),
      overlapPct: DEFAULT_COVERAGE.overlapPct,
      blindPct,
    };
  }

  function normalizeCoverage(cov) {
    const c = cov || {};
    const d = defaultCoverage();
    const read = (v, fb) => {
      const n = Number(v);
      if (!Number.isFinite(n)) return fb;
      return n > 1.2 ? clamp(n, 0, 100) : clamp(n * 100, 0, 100);
    };
    return {
      coveredPct: read(c.coveredPct ?? c.covered, d.coveredPct),
      overlapPct: read(c.overlapPct ?? c.overlap, d.overlapPct),
      blindPct: read(c.blindPct ?? c.blind, d.blindPct),
    };
  }

  function parseCamDetections(camId) {
    let dets;
    try { dets = detectSource(camId); } catch (err) { return null; }
    if (!Array.isArray(dets) || !dets.length) return null;
    let crowd = null;
    let persons = 0;
    const risks = [];
    for (const d of dets) {
      if (!d) continue;
      const kind = String(d.kind || d.type || '').toLowerCase();
      const label = String(d.label || '');
      if (kind === 'crowd' || /crowd/i.test(label)) {
        const n = Number(d.count ?? d.people ?? d.n ?? (label.match(/(\d+)/) || [])[1]);
        if (Number.isFinite(n)) crowd = Math.max(crowd ?? 0, n);
      } else if (kind === 'person' || /person/i.test(kind)) {
        persons += 1;
      }
      if (kind === 'risk' || kind === 'throw' || kind === 'fall' || kind === 'smoke' || kind === 'fight' || d.risk) {
        risks.push({ kind, conf: Number(d.conf ?? d.confidence ?? 0.7), label, box: d.box || null });
      }
    }
    const count = crowd != null ? crowd : persons > 0 ? persons : null;
    if (count == null) return null;
    return { count: Math.max(0, Math.round(count)), risks };
  }

  function deriveCameraCounts(persons, counts) {
    const out = {};
    for (const cam of layout.cameras || []) {
      const id = normCam(cam.id);
      if (!id) continue;
      let total = 0;
      for (const [zone, zoneCount] of Object.entries(counts)) {
        const w = CAM_WEIGHTS[zone]?.[id] || 0;
        if (w > 0) total += (zoneCount || 0) * w;
      }
      out[id] = Math.round(total);
    }
    const sum = Object.values(out).reduce((a, b) => a + b, 0);
    if (sum > 0 && persons > 0) {
      const factor = persons / sum;
      let acc = 0;
      const ids = Object.keys(out);
      ids.forEach((id, i) => {
        if (i === ids.length - 1) out[id] = Math.max(0, persons - acc);
        else { out[id] = Math.round(out[id] * factor); acc += out[id]; }
      });
    }
    return out;
  }

  function readMetrics() {
    let raw = null;
    try { raw = metricsSource(); } catch (err) { console.warn('[agent] getMetrics failed', err); }
    const preset = activeCrowd() || {};
    const estimated = !raw || !Number.isFinite(Number(raw.persons));
    const persons = estimated ? fallbackPersons(preset, state.elapsed) : Math.max(0, Math.round(Number(raw.persons)));
    const counts = normalizeZoneCounts(raw?.zoneCounts, persons, preset);
    const coverage = normalizeCoverage(raw?.coverage);

    const densityRaw = Number(raw?.density);
    const density = Number.isFinite(densityRaw) && densityRaw > 0
      ? densityRaw
      : Math.max(0.04 + persons / 3000, 0.03);

    const readCount = (v, d) => (Number.isFinite(Number(v)) ? Math.max(0, Math.round(Number(v))) : d);
    const running = normalizeRatio(raw?.runningRatio ?? raw?.running, preset.running || 0);
    const flags = readCount(raw?.flags ?? raw?.flagCount, preset.flags || 0);
    const smoke = readCount(raw?.smoke, preset.smoke || 0);
    const fallen = readCount(raw?.fallen ?? raw?.fallenCount, preset.fallen || 0);
    const police = readCount(raw?.police ?? raw?.policeCount, preset.police || 0);

    const zoneDensities = {};
    for (const zone of ['gather', 'clash', 'exit']) {
      const zd = Number(raw?.zoneDensities?.[zone]);
      if (Number.isFinite(zd) && zd > 0) zoneDensities[zone] = zd;
    }

    return {
      persons,
      density,
      coverage,
      zoneCounts: counts,
      zoneDensities,
      running,
      flags,
      smoke,
      fallen,
      police,
      growth5: Number.isFinite(Number(raw?.growth5))
        ? Math.round(Number(raw.growth5))
        : Number.isFinite(Number(raw?.growthPct))
          ? Math.round(Number(raw.growthPct))
          : null,
      sceneRisk: raw?.risk || null,
      estimated,
      source: estimated ? 'estimated' : 'scene',
      at: state.elapsed,
      simClock: state.simClock,
    };
  }

  function readCameras(persons, counts) {
    const cams = {};
    const camList = layout.cameras || [];
    let detected = 0;
    for (const cam of camList) {
      const id = normCam(cam.id);
      if (!id) continue;
      const parsed = parseCamDetections(id);
      if (parsed) detected++;
      cams[id] = {
        id,
        label: cam.label || camLabel(id),
        name: cam.name || '',
        zone: cam.zone || '',
        count: parsed ? parsed.count : null,
        risks: parsed?.risks || [],
        source: parsed ? 'detect' : 'pending',
      };
    }
    const detectedSum = Object.values(cams).reduce((n, c) => n + (c.count || 0), 0);
    const inconsistent = detected >= 3 && persons > 0 && (detectedSum < persons * 0.5 || detectedSum > persons * 1.8);
    if (detected < 3 || inconsistent) {
      const derived = deriveCameraCounts(persons, counts);
      for (const [id, c] of Object.entries(cams)) {
        if (c.count == null || inconsistent) {
          c.count = derived[id] ?? 0;
          c.source = 'estimated';
        }
      }
    }
    // 任何仍未拿到的按 0 处理，避免文本出现 undefined
    for (const c of Object.values(cams)) {
      if (c.count == null) { c.count = 0; c.source = 'estimated'; }
    }
    return cams;
  }

  function densityFor(zone) {
    const m = state.metrics;
    if (!m) return 0.05;
    const zd = m.zoneDensities?.[zone];
    if (Number.isFinite(zd) && zd > 0) return zd;
    const peak = Math.max(0.02, Number(m.density) || 0.05);
    const area = (activeCrowd() || {}).coreAreas?.[zone];
    const count = m.zoneCounts?.[zone];
    if (Number.isFinite(area) && area > 0 && Number.isFinite(count)) {
      // 局部密度可以高于广场峰值，但不能与 UI 显示的 metrics.density 差一个数量级
      return clamp(count / area, peak * 0.6, peak * 3);
    }
    return peak;
  }

  function refreshHistory() {
    const m = state.metrics;
    const h = state.history;
    const last = h[h.length - 1];
    if (last && state.elapsed - last.t < 0.5) return;
    h.push({
      t: state.elapsed,
      persons: m.persons,
      density: m.density,
      zoneCounts: { ...m.zoneCounts },
      cams: Object.fromEntries(Object.entries(state.cameras).map(([k, v]) => [k, v.count])),
      running: m.running,
    });
    if (h.length > 400) h.splice(0, h.length - 400);
    const ch = state.camHistory;
    const lastCam = ch[ch.length - 1];
    if (!lastCam || state.elapsed - lastCam.t >= 1) {
      ch.push({ t: state.elapsed, cams: Object.fromEntries(Object.entries(state.cameras).map(([k, v]) => [k, v.count])) });
      if (ch.length > 200) ch.splice(0, ch.length - 200);
    }
  }

  function computeGrowth5() {
    const m = state.metrics;
    if (Number.isFinite(m.growth5)) return clamp(m.growth5, -95, 115);
    const h = state.history;
    if (h.length < 2) return 0;
    const cur = h[h.length - 1];
    let oldest = h[0];
    for (let i = h.length - 1; i >= 0; i--) {
      if (cur.t - h[i].t >= HISTORY_WINDOW) { oldest = h[i]; break; }
    }
    const age = cur.t - oldest.t;
    if (age < 4) return 0;
    const base = Math.max(1, oldest.persons);
    const raw = (cur.persons - oldest.persons) / base;
    const scaled = raw * (HISTORY_WINDOW / age) * 100;
    return Math.round(clamp(scaled, -95, 115));
  }

  // ---------------- risk ----------------

  function computeRisk() {
    const m = state.metrics;
    const preset = activeCrowd() || {};
    const dGather = densityFor('gather');
    const dClash = densityFor('clash');
    const dExit = densityFor('exit');
    const peak = Math.max(dGather, dClash, dExit, m.density);
    const counts = m.zoneCounts || {};
    const drivers = [];
    let score = 0;
    const add = (key, weight, detail) => {
      if (weight > 0.001) { score += weight; drivers.push({ key, weight: round(weight, 2), detail }); }
    };
    add('density', clamp((peak - 0.05) / 0.5, 0, 1) * 0.14, `峰值密度 ${fmt1(peak)} 人/㎡`);
    add('crowd', clamp((m.persons - 80) / 300, 0, 1) * 0.12, `在场 ${m.persons} 人`);
    add('gather', clamp((counts.gather || 0) / 180, 0, 1) * 0.12, `集结区 ${counts.gather || 0} 人`);
    add('clash', clamp((counts.clash || 0) / 80, 0, 1) * 0.16, `对峙/冲突区 ${counts.clash || 0} 人`);
    add('exit', clamp((counts.exit || 0) / 180, 0, 1) * 0.08, `东口 ${counts.exit || 0} 人`);
    add('growth', clamp((m.growth5 || 0) / 90, 0, 1) * 0.10, `5 分钟 ${signed(m.growth5 || 0)}%`);
    add('running', clamp((m.running - 0.05) / 0.45, 0, 1) * 0.15, `奔跑比例 ${Math.round(m.running * 100)}%`);
    add('flags', clamp((m.flags || 0) / 30, 0, 1) * 0.04, `旗帜 ${m.flags || 0} 面`);
    add('fallen', m.fallen > 0 ? 0.16 : 0, `倒地 ${m.fallen} 人`);
    add('smoke', clamp(m.smoke / 3, 0, 1) * 0.12, `烟雾 ${m.smoke} 处`);
    const riskBoxes = Object.values(state.cameras).reduce((n, c) => n + (c.risks?.length || 0), 0);
    add('throw', riskBoxes > 0 ? clamp(riskBoxes / 6, 0, 1) * 0.06 : 0, `风险框 ${riskBoxes} 个`);
    add('state', CROWD_STATE_WEIGHT[preset.state] || 0, `人群状态 ${CROWD_STATE_LABEL[preset.state] || preset.state}`);
    if (preset.gap != null && preset.gap < 6) add('gap', 0.08, `对峙间距 ${preset.gap}m`);
    score = round(clamp(score, 0, 1), 3);
    const level = score >= 0.75 ? 'L4' : score >= 0.55 ? 'L3' : score >= 0.3 ? 'L2' : 'L1';
    return { level, score, drivers, peak, confidence: clamp(0.72 + score * 0.24, 0.7, 0.96) };
  }

  function applyRisk(nowRisk) {
    const cur = state.risk;
    const curRank = RISK_RANK[cur.level];
    const newRank = RISK_RANK[nowRisk.level];
    let next = cur.level;
    let changed = false;

    if (newRank > curRank) {
      if (cur.candidate === nowRisk.level) cur.candidateTicks += 1;
      else { cur.candidate = nowRisk.level; cur.candidateTicks = 1; }
      const fast = nowRisk.level === 'L4';
      if (cur.candidateTicks >= 2 || fast) {
        next = nowRisk.level;
        changed = true;
        cur.candidate = null;
        cur.candidateTicks = 0;
      }
    } else {
      cur.candidate = null;
      cur.candidateTicks = 0;
      if (newRank < curRank && state.elapsed - cur.since >= 90) {
        next = cur.level === 'L4' ? 'L3' : cur.level === 'L3' ? 'L2' : 'L1';
        changed = true;
      }
    }

    if (changed) {
      const from = cur.level;
      state.lastLevel = next;
      Object.assign(cur, {
        level: next,
        score: nowRisk.score,
        drivers: nowRisk.drivers,
        confidence: nowRisk.confidence,
        since: state.elapsed,
      });
      if (RISK_RANK[next] >= RISK_RANK[cur.peak]) {
        cur.peak = next;
        cur.peakDrivers = nowRisk.drivers.slice();
        cur.peakConfidence = nowRisk.confidence;
      }
      if (next === 'L4' && cur.l4Since == null) cur.l4Since = state.elapsed;
      if (RISK_RANK[next] < RISK_RANK[from]) cur.l4Since = next === 'L4' ? cur.l4Since : null;
      emit('risk', {
        level: next, from, score: nowRisk.score, drivers: nowRisk.drivers,
        confidence: nowRisk.confidence, simClock: state.simClock, t: state.elapsed,
        label: RISK_LABEL[next],
      });
      if (RISK_RANK[next] > RISK_RANK[from]) maybeAutoAlert(next, nowRisk);
    } else {
      cur.score = nowRisk.score;
      cur.drivers = nowRisk.drivers;
      cur.confidence = nowRisk.confidence;
    }
    return cur.level;
  }

  function storyWillAlert(level, windowSec = 6) {
    const seg = state.segment;
    if (!seg) return false;
    const segData = segmentById.get(seg.id) || seg;
    try {
      const all = timeline.getBeats().filter((b) => b.segmentId === seg.id);
      return all.some((b) => b.type === 'alert' && RISK_RANK[b.severity] >= RISK_RANK[level] && b.absT >= state.elapsed - 0.5 && b.absT <= state.elapsed + windowSec);
    } catch { return false; }
  }

  function maybeAutoAlert(level, risk) {
    if (storyWillAlert(level)) return;
    const recentSame = state.lastAlertAt != null && state.lastAlertLevel === level && state.elapsed - state.lastAlertAt < 8;
    if (recentSame) return;
    state.lastAlertAt = state.elapsed;
    state.lastAlertLevel = level;
    const payload = {
      id: `risk-${state.streamSeq++}`,
      level, from: state.lastLevel,
      title: `${level} 风险升级`,
      text: `风险升至 ${level}（${RISK_LABEL[level]}）：${risk.drivers.map((d) => d.detail).join('；')}。置信度 ${risk.confidence.toFixed(2)}。`,
      camera: null, cameraId: null,
      confidence: risk.confidence, drivers: risk.drivers,
      evidence: null, source: 'risk-engine',
      t: state.elapsed, simClock: state.simClock,
    };
    emit('alert', payload);
    safeInvoke(ui, 'showAlert', payload);
    safeInvoke(ui, 'setThreat', level);
    if (level === 'L3' || level === 'L4') safeInvoke(audio, 'alarm', level);
    if (level === 'L4') {
      emit('tts', { id: 'risk_l4', text: '风险等级升至四级，最高级别。所有处置单位进入应急状态。', subtitle: '风险等级升至四级，所有处置单位进入应急状态。', t: state.elapsed, simClock: state.simClock, segmentId: state.segmentId, source: 'tts' });
      safeInvoke(audio, 'speak', 'risk_l4');
      safeInvoke(ui, 'setSubtitle', '风险等级升至四级，所有处置单位进入应急状态。');
    }
    if (state.risk.level === 'L4') safeInvoke(audio, 'setMuted', false);
  }

  // ---------------- prediction ----------------

  function computePrediction() {
    const m = state.metrics || { persons: 0, density: 0, running: 0, zoneCounts: {}, coverage: DEFAULT_COVERAGE };
    const preset = activeCrowd() || {};
    const runF = clamp((m.running - 0.05) / 0.45, 0, 1);
    const dispersing = Math.round(clamp(m.persons * (0.32 + 0.46 * runF), 0, m.persons));
    const exitDens = densityFor('exit');
    const eastPressure = clamp((exitDens - 1.0) / 1.8, 0, 1);
    const targets = (layout.storyZones?.exitTargets || []).slice(0, 3);
    const base = targets.map((t) => numOr(t.ratio, 0.33));
    base[0] = (base[0] || 0.62) * (1 - 0.2 * eastPressure + 0.08 * runF);
    base[1] = (base[1] || 0.23) * (1 + 0.04 * runF);
    base[2] = (base[2] || 0.15) * (1 + 0.1 * runF);
    const baseSum = base.reduce((a, b) => a + b, 0) || 1;
    const ratios10 = base.map((v) => v / baseSum);
    const raw5 = [ratios10[0] * 0.94, ratios10[1] * 1.10, ratios10[2] * 1.06];
    const sum5 = raw5.reduce((a, b) => a + b, 0) || 1;
    const ratios5 = raw5.map((v) => v / sum5);

    const sz = layout.storyZones || {};
    const center = (preset.state === 'disperse' ? (sz.gatherCenter || preset.gatherCenter) : (sz.clashCenter || preset.clashCenter)) || [105, -15];
    const walkSpeed = 0.95 + 1.9 * runF;
    const exits = targets.map((t, i) => {
      const cfg = EXIT_CFG[t.pathId] || { zone: 'east', label: t.label, capacity: 18, throat: 34 };
      const path = (layout.paths || []).find((p) => p.id === t.pathId);
      const gate = path?.points?.[0] || [110, 0];
      const d = dist(center, gate);
      const walkMin = d / Math.max(0.6, walkSpeed * 1.25) / 60;
      const barrierFactor = t.pathId === 'P3' && state.barriers.some((b) => b.zone === 'east') ? 0.82 : 1;
      const capacity = Math.max(4, cfg.capacity * barrierFactor);
      const flow = dispersing * ratios10[i];
      const queueMin = flow / capacity * 0.8;
      const etaMin = clamp(round(walkMin + queueMin, 1), 0.3, 45);
      const count = m.zoneCounts[cfg.zone] || 0;
      const peakQueue = count * 1.1 + flow * 0.9;
      const density = clamp(peakQueue / cfg.throat, 0.2, 3.4);
      return {
        pathId: t.pathId,
        zone: cfg.zone,
        label: cfg.label || t.label,
        ratio: round(ratios10[i] * 100),
        ratio5: round(ratios5[i] * 100),
        persons: Math.round(dispersing * ratios10[i]),
        etaMin,
        eta5: clamp(round((d / Math.max(0.6, walkSpeed * 1.25) / 60) + (dispersing * ratios5[i]) / capacity * 0.65, 1), 0.2, 45),
        density: round(density, 1),
        capacity: round(capacity, 1),
        flowPerMin: round(flow / 10, 1),
        distance: Math.round(d),
      };
    });

    const bottleneck = exits.reduce((a, b) => (b.density > a.density ? b : a), exits[0]);
    const etaBottleneck = clamp(round((bottleneck?.etaMin || 1) * 0.85, 1), 0.5, 12);
    const confidence = clamp(0.9 - Math.abs(runF - 0.5) * 0.2 - (m.estimated ? 0.12 : 0), 0.55, 0.92);

    return {
      at: state.elapsed,
      simClock: state.simClock,
      persons: m.persons,
      runningPct: Math.round(m.running * 100),
      dispersing,
      ratios: { m5: exits.map((e) => e.ratio5), m10: exits.map((e) => e.ratio) },
      exits,
      bottleneck: bottleneck ? { label: bottleneck.label, zone: bottleneck.zone, density: bottleneck.density, etaMin: etaBottleneck } : null,
      confidence: round(confidence, 2),
      basis: {
        persons: m.persons,
        density: round(m.density, 1),
        running: Math.round(m.running * 100),
        exitDensity: round(exitDens, 1),
        metroLockdown: !!state.flags.metroLockdown,
        barrierEast: state.barriers.some((b) => b.zone === 'east'),
        growth5: m.growth5 || 0,
      },
    };
  }

  function refreshPrediction(force = false) {
    if (!force && state.prediction && state.elapsed - state.prediction.at < 1) return state.prediction;
    state.prediction = computePrediction();
    return state.prediction;
  }

  // ---------------- tokens ----------------

  function camTrend(camId) {
    const ch = state.camHistory;
    if (ch.length < 2) return '持平';
    const cur = ch[ch.length - 1];
    let base = ch[0];
    for (let i = ch.length - 1; i >= 0; i--) {
      if (cur.t - ch[i].t >= 20) { base = ch[i]; break; }
    }
    const d = (cur.cams[camId] || 0) - (base.cams[camId] || 0);
    if (d === 0) return '持平';
    return `${d > 0 ? '+' : ''}${d}`;
  }

  function blindDeployed() {
    return Object.values(state.flags.blindSpots).some((v) => v === 'deploy' || v === 'dispatch' || v === 'onsite');
  }

  function riskBoxConf() {
    let best = 0;
    for (const c of Object.values(state.cameras)) {
      for (const r of c.risks || []) best = Math.max(best, Number(r.conf) || 0);
    }
    return best;
  }

  function buildTokens() {
    const m = state.metrics || { persons: 0, density: 0, running: 0, zoneCounts: {}, coverage: DEFAULT_COVERAGE };
    const p = activeCrowd() || {};
    const counts = m.zoneCounts;
    const pred = state.prediction || computePrediction();
    const exits = pred.exits || [];
    const east = exits[0] || { ratio: 62, etaMin: 4, density: 3 };
    const north = exits[1] || { ratio: 23, etaMin: 3, density: 2 };
    const south = exits[2] || { ratio: 15, etaMin: 4, density: 2 };
    const runF = clamp((m.running - 0.05) / 0.45, 0, 1);
    const speed = round(0.9 + 2.2 * m.running, 1);
    const l4dur = state.risk.l4Since != null ? Math.round(state.elapsed - state.risk.l4Since) : 0;
    const etaFor = (unitId, fallbackMin) => {
      const u = state.units.find((x) => x.id === unitId);
      if (!u) return fallbackMin;
      return round(clamp(u.etaMin, 0, 60), 1);
    };
    const gatherToClash = state.firstGatherAt != null && state.firstClashAt != null
      ? round((state.firstClashAt - state.firstGatherAt) * scale / 60, 1) : 0;
    const clashToControl = state.firstClashAt != null && state.firstControlAt != null
      ? round((state.firstControlAt - state.firstClashAt) * scale / 60, 1) : 0;
    const edgeLead = state.firstEdgeAlertAt != null && state.firstCenterAt != null
      ? Math.round(state.firstCenterAt - state.firstEdgeAlertAt) : 0;
    const growth = m.growth5 || 0;
    const cam = (n) => {
      const c = state.cameras[`cam-0${n}`];
      return c ? c.count : 0;
    };
    const camDelta = (n) => camTrend(`cam-0${n}`);
    const riskBoxes = Object.values(state.cameras).reduce((n, c) => n + (c.risks?.length || 0), 0);
    const pOut = state.report?.outcome || p.outcome || { injured: 2, arrested: 3 };

    return {
      clock: state.simClock,
      persons: m.persons,
      dens: fmt1(m.density),
      gather: counts.gather || 0,
      clash: counts.clash || 0,
      exit: counts.exit || 0,
      densGather: fmt1(densityFor('gather')),
      densClash: fmt1(densityFor('clash')),
      densExit: fmt1(densityFor('exit')),
      densNorth: fmt1(densityFor('north')),
      growth5: signed(growth),
      growth5abs: Math.abs(growth),
      running: Math.round(m.running * 100),
      flags: m.flags,
      smoke: m.smoke,
      fallen: m.fallen,
      cov: Math.round((m.coverage || DEFAULT_COVERAGE).coveredPct),
      overlap: Math.round((m.coverage || DEFAULT_COVERAGE).overlapPct),
      blind: Math.round((m.coverage || DEFAULT_COVERAGE).blindPct),
      risk: state.risk.level,
      riskLabel: RISK_LABEL[state.risk.level],
      cam1: cam(1), cam2: cam(2), cam3: cam(3), cam4: cam(4),
      cam5: cam(5), cam6: cam(6), cam7: cam(7), cam8: cam(8),
      cam1Delta: camDelta(1), cam2Delta: camDelta(2), cam3Delta: camDelta(3), cam4Delta: camDelta(4),
      cam5Delta: camDelta(5), cam6Delta: camDelta(6), cam7Delta: camDelta(7), cam8Delta: camDelta(8),
      gap: p.gap != null ? p.gap : '—',
      speed: speed.toFixed(1),
      approach: (speed * 0.8).toFixed(1),
      throwConf: (riskBoxConf() || 0.68 + 0.13 * runF).toFixed(2),
      throwCount: (() => {
        let n = 0;
        for (const c of Object.values(state.cameras)) n = Math.max(n, (c.risks || []).filter((r) => r.kind === 'throw').length);
        return n || Math.max(1, Math.round((p.flags || 0) / 6));
      })(),
      dwell: Math.max(0, Math.round(state.segmentLocal)),
      confGather: clamp(0.72 + Math.min(0.18, growth / 500), 0.7, 0.92).toFixed(2),
      conflictProb: clamp(0.34 + 0.5 * runF + (RISK_RANK[state.risk.level] >= 3 ? 0.1 : 0), 0.3, 0.93).toFixed(2),
      etaEast: fmt1(east.etaMin),
      etaNorth: fmt1(Math.max(0.3, maybeSub(north.etaMin, state.flags.metroLockdown ? 0.5 : 0))),
      etaSouth: fmt1(south.etaMin),
      eastPct: Math.round(east.ratio), northPct: Math.round(north.ratio), southPct: Math.round(south.ratio),
      bottleneckDens: fmt1(pred.bottleneck?.density ?? east.density),
      etaBottleneck: fmt1(pred.bottleneck?.etaMin ?? round(east.etaMin * 0.85, 1)),
      dispersing: pred.dispersing,
      persons10: Math.min(1600, Math.round(m.persons * (1 + growth / 100))),
      l4dur,
      l4gate: state.risk.level === 'L4' ? '已触发 L4，处置已升级。' : '当前未触发。',
      etaU07: fmt1(etaFor('U-07', 3)), etaU12: fmt1(etaFor('U-12', 4)), etaMed: fmt1(etaFor('MED-1', 5)),
      blindAfter: fmt1(clamp(m.coverage.blindPct - blindReducePct(), 0, 100)),
      beats: state.beatsSeen,
      actions: state.actionCount,
      evidenceCount: state.evidence.length,
      minsGatherToClash: gatherToClash || '—',
      minsClashToControl: clashToControl || '—',
      edgeLead: edgeLead || 0,
      b02Area: (() => { const b = (layout.blindSpots || []).find((x) => x.id === 'B-02'); return b ? Math.round(b.area || zonePolyArea(b.poly)) : 120; })(),
      blindPairArea: (layout.blindSpots || []).filter((b) => b.id === 'B-02' || b.id === 'B-04').reduce((n, b) => n + Math.round(b.area || zonePolyArea(b.poly)), 0),
      window: `${clockAt(state.firstAlertAt ?? 0)}–${state.simClock}`,
      flagNote: m.flags > 0 ? `、旗帜 ${m.flags} 面` : '',
      smokeNote: m.smoke > 0 ? `、烟雾 ${m.smoke} 处` : '',
      fallNote: m.fallen > 0 ? `、倒地 ${m.fallen} 人` : '',
      injured: pOut.injured ?? 2,
      arrested: pOut.arrested ?? 3,
      riskBoxes,
    };
  }

  function maybeSub(v, d) { return Number(v) - d; }

  function applyTokens(text, tk) {
    if (!text) return '';
    return String(text).replace(/\{\{\s*([a-zA-Z0-9_]+)\s*\}\}/g, (all, key) => {
      if (!(key in tk)) { state.missingTokens.add(key); return '—'; }
      const v = tk[key];
      return v == null ? '—' : String(v);
    });
  }

  function resolveTokens(text) {
    return applyTokens(text, buildTokens());
  }

  // ---------------- 历史回放（跳段 backfill） ----------------

  function deployedBlindArea() {
    return (layout.blindSpots || []).filter((b) => {
      const v = state.flags.blindSpots[b.id];
      return v === 'deploy' || v === 'dispatch' || v === 'onsite';
    }).reduce((n, b) => n + (b.area || zonePolyArea(b.poly)), 0);
  }

  function blindReducePct() {
    return round((deployedBlindArea() / auditAreaM2()) * 100, 2);
  }

  function historicalMarks() {
    const g = segments.find((x) => x.id === 'gather');
    const c = segments.find((x) => x.id === 'clash');
    const r = segments.find((x) => x.id === 'resolve');
    return {
      firstGather: g ? g.start + 3 : null,
      firstClash: c ? c.start + 1 : null,
      firstControl: r ? r.start + 3 : null,
      firstEdge: g ? g.start + 3 : null,
      firstCenter: g ? g.start + 9 : null,
    };
  }

  /**
   * 历史 beat 的 token：用该 beat 所在段的 crowd preset 还原当时的推演设定，
   * 复用 buildTokens 的全部格式（人数/密度/相机分布/预测/Risk），
   * 这样回放卡片的数字与该时段设定一致，且不会假装是「当前实时数据」。
   */
  function buildHistoricalTokens(beat) {
    const seg = segments.find((x) => x.id === beat.segmentId) || state.segment || segments[0];
    const preset = seg?.crowd || {};
    const persons = Math.max(0, Math.round(numOr(preset.persons, 60)));
    const counts = fallbackZoneCounts(persons, preset);
    const zoneDensities = {};
    for (const z of ['gather', 'clash', 'exit', 'north']) {
      const area = preset.coreAreas?.[z];
      if (area > 0) zoneDensities[z] = round(clamp((counts[z] || 0) / area, 0.02, 6), 2);
    }
    const density = round(clamp(0.05 + persons / 2600, 0.05, 0.4), 2);
    const prevSeg = seg.index > 0 ? segments[seg.index - 1] : null;
    const prevPersons = Math.max(1, numOr(prevSeg?.crowd?.persons, persons));
    const growth5 = prevSeg
      ? Math.round(clamp(((persons - prevPersons) / prevPersons) * 100 * (300 / Math.max(30, seg.duration)), -95, 115))
      : 0;
    const riskMap = {
      faceoff: { 'cam-02': [{ kind: 'throw', conf: 0.72 }, { kind: 'throw', conf: 0.68 }, { kind: 'throw', conf: 0.64 }] },
      clash: {
        'cam-02': [{ kind: 'throw', conf: 0.81 }, { kind: 'throw', conf: 0.77 }, { kind: 'smoke', conf: 0.76 }, { kind: 'smoke', conf: 0.72 }],
        'cam-04': [{ kind: 'fall', conf: 0.78 }],
      },
    };
    const rmap = riskMap[preset.state] || {};
    const camCounts = deriveCameraCounts(persons, counts);
    const prevCamCounts = prevSeg
      ? deriveCameraCounts(numOr(prevSeg.crowd?.persons, persons), fallbackZoneCounts(numOr(prevSeg.crowd?.persons, persons), prevSeg.crowd || {}))
      : camCounts;
    const cams = {};
    for (const cam of layout.cameras || []) {
      const id = normCam(cam.id);
      if (!id) continue;
      cams[id] = {
        id, label: cam.label || camLabel(id), name: cam.name || '', zone: cam.zone || '',
        count: camCounts[id] ?? 0, source: 'estimated',
        risks: (rmap[id] || []).map((r) => ({ ...r, label: `${r.kind} ${r.conf}` })),
      };
    }
    const level = beat.severity && RISK_RANK[beat.severity] ? beat.severity : (preset.state === 'clash' ? 'L4' : preset.state === 'faceoff' ? 'L3' : preset.state === 'gather' ? 'L2' : 'L1');
    const metrics = {
      persons, density,
      coverage: state.metrics?.coverage || DEFAULT_COVERAGE,
      zoneCounts: counts, zoneDensities: {},
      running: clamp(numOr(preset.running, 0), 0, 1),
      flags: numOr(preset.flags, 0), smoke: numOr(preset.smoke, 0),
      fallen: numOr(preset.fallen, 0), police: numOr(preset.police, 0),
      growth5, estimated: true, source: 'story-preset', at: beat.absT, simClock: clockAt(beat.absT),
    };
    const marks = historicalMarks();
    const before = timeline.getBeats().filter((b) => b.absT <= beat.absT + 1e-6);
    const evidenceBefore = before.filter((b) => b.evidence).length;
    const actionBefore = before.reduce((n, b) => n + (b.actions?.length || 0), 0);
    const saved = {
      segment: state.segment, segmentId: state.segmentId, elapsed: state.elapsed, simClock: state.simClock, segmentLocal: state.segmentLocal,
      metrics: state.metrics, cameras: state.cameras, camHistory: state.camHistory, prediction: state.prediction,
      risk: state.risk, flags: state.flags, barriers: state.barriers, units: state.units, evidence: state.evidence,
      beatsSeen: state.beatsSeen, actionCount: state.actionCount,
      firstAlertAt: state.firstAlertAt, firstEdgeAlertAt: state.firstEdgeAlertAt, firstCenterAt: state.firstCenterAt,
      firstGatherAt: state.firstGatherAt, firstClashAt: state.firstClashAt, firstControlAt: state.firstControlAt,
      report: state.report,
    };
    try {
      state.segment = seg;
      state.segmentId = seg.id;
      state.segmentLocal = beat.t;
      state.elapsed = beat.absT;
      state.simClock = clockAt(beat.absT);
      state.metrics = metrics;
      state.cameras = cams;
      state.camHistory = [
        { t: Math.max(0, beat.absT - 25), cams: prevCamCounts },
        { t: beat.absT, cams: camCounts },
      ];
      state.risk = {
        level, score: 0.6, confidence: numOr(beat.confidence, 0.8), since: beat.absT,
        drivers: [{ key: 'historical', detail: `该时段设定：密度 ${fmt1(density)} 人/㎡、奔跑 ${Math.round(metrics.running * 100)}%` }],
        candidate: null, candidateTicks: 0,
        l4Since: level === 'L4' ? beat.absT - 78 : null,
        peak: level, peakDrivers: [], peakConfidence: 0.9,
      };
      state.flags = { metroLockdown: false, evacuated: false, press: false, broadcast: 0, blindSpots: {} };
      state.barriers = [];
      state.units = (layout.police?.units || []).map((u) => ({
        id: u.id, name: u.name, x: u.x, z: u.z, status: 'idle',
        etaMin0: round((u.eta || 180) / 60, 1), etaMin: round((u.eta || 180) / 60, 1),
        kind: u.id.startsWith('MED') ? 'medical' : 'police',
      }));
      state.evidence = saved.evidence.slice(0, evidenceBefore);
      state.beatsSeen = before.length;
      state.actionCount = actionBefore;
      state.firstAlertAt = marks.firstGather;
      state.firstEdgeAlertAt = marks.firstEdge;
      state.firstCenterAt = marks.firstCenter;
      state.firstGatherAt = marks.firstGather;
      state.firstClashAt = marks.firstClash;
      state.firstControlAt = marks.firstControl;
      state.report = null;
      state.prediction = null;
      state.prediction = computePrediction();
      return buildTokens();
    } finally {
      Object.assign(state, saved);
    }
  }

  function historicalRecommendationBackfill(targetAbs) {
    if (state.recLog.length) return null;
    let segIdx = 0;
    for (let i = segments.length - 1; i >= 0; i--) {
      if (targetAbs >= segments[i].start - 1e-6) { segIdx = i; break; }
    }
    const want = new Set([segIdx - 1, segIdx]);
    const scopes = [];
    for (const b of timeline.getBeats()) {
      if (b.absT >= targetAbs || b.type !== 'recommendation') continue;
      const seg = segments.find((x) => x.id === b.segmentId);
      if (!seg || !want.has(seg.index)) continue;
      for (const sc of b.recommendation?.scope || []) {
        if (!scopes.includes(sc)) scopes.push(sc);
      }
    }
    if (!scopes.length) return null;
    return pushRecommendations(scopes.slice(0, 8), { text: '历史节点建议回放：按当前态势重新评估。' }, { historical: true });
  }

  function backfill(targetAbs) {
    const allowed = new Set(['reasoning', 'alert', 'recommendation', 'prediction']);
    const picks = timeline.getBeats()
      .filter((b) => b.absT < targetAbs - 0.05 && allowed.has(b.type))
      .slice(-5);
    let emitted = 0;
    for (const beat of picks) {
      const key = `${beat.segmentId}:${beat.t}`;
      if (state.backfilledKeys.has(key)) continue;
      state.backfilledKeys.add(key);
      let tk = null;
      try { tk = buildHistoricalTokens(beat); } catch (err) { console.warn('[agent] backfill token failed', err); continue; }
      const text = `【历史回放 ${clockAt(beat.absT)}】${applyTokens(beat.text, tk)}`;
      const msg = {
        id: `bf-${++state.streamSeq}`,
        type: beat.type,
        source: beat.source || 'center',
        camera: beat.camera,
        cameraId: normCam(beat.camera),
        confidence: numOr(beat.confidence, 0.8),
        severity: beat.severity || 'L1',
        estimated: true, historical: true, replay: true,
        fullText: text,
        t: beat.absT,
        simClock: clockAt(beat.absT),
        segmentId: beat.segmentId,
        evidenceRef: null,
      };
      state.messages.push(publicMessage(msg));
      emit('message', { ...publicMessage(msg), delta: '', partial: text, done: true, historical: true, replay: true });
      state.timeline.push({ kind: 'replay', t: beat.absT, simClock: clockAt(beat.absT), camera: beat.camera, text, severity: msg.severity });
      emitted += 1;
    }
    if (emitted) safeInvoke(ui, 'toast', `已回放 ${emitted} 条历史研判`);
    restoreBackfillEvidence(targetAbs).catch((err) => console.warn('[agent] backfill evidence failed', err));
    return emitted;
  }

  async function restoreBackfillEvidence(targetAbs) {
    const evBeats = timeline.getBeats().filter((b) => b.absT < targetAbs - 0.05 && b.evidence);
    const spec = evBeats[evBeats.length - 1];
    if (!spec) return null;
    const saved = state.evidence.find((e) => e.t <= targetAbs + 1) || null;
    if (saved) {
      const payload = { ...saved, replay: true, historical: true };
      emit('evidence', payload);
      safeInvoke(ui, 'showEvidence', payload);
      return payload;
    }
    const camId = normCam(spec.evidence.camera) || 'cam-02';
    let dataURL = null;
    try { dataURL = await Promise.resolve(captureSource(camId, { crop: spec.evidence.crop, zoom: spec.evidence.zoom })); } catch { dataURL = null; }
    const payload = {
      id: `ev-replay-${String(++state.evidenceSeq).padStart(2, '0')}`,
      camId,
      camera: camLabel(camId),
      title: `${spec.evidence.title || '历史证据'}（历史节点）`,
      crop: spec.evidence.crop || 'center',
      cropBox: { x: 0.24, y: 0.22, w: 0.52, h: 0.52 },
      zoom: spec.evidence.zoom !== false,
      dataURL,
      severity: spec.severity || 'L3',
      confidence: numOr(spec.confidence, 0.8),
      persons: state.cameras[camId]?.count ?? null,
      risks: (state.cameras[camId]?.risks || []).map((r) => ({ kind: r.kind, conf: r.conf, label: r.label })),
      t: spec.absT,
      simClock: clockAt(spec.absT),
      segmentId: spec.segmentId,
      replay: true, historical: true,
      note: '历史节点 · 当前画面重建，仅用于回放定位',
    };
    state.evidence.push(payload);
    emit('evidence', payload);
    safeInvoke(ui, 'showEvidence', payload);
    return payload;
  }

  // ---------------- streaming messages ----------------

  const streamQueue = [];
  let streamTimer = null;

  function publicMessage(msg) {
    return {
      id: msg.id,
      type: msg.type,
      source: msg.source,
      camera: msg.camera,
      cameraId: msg.cameraId,
      confidence: msg.confidence,
      severity: msg.severity,
      evidenceRef: msg.evidenceRef || null,
      estimated: !!msg.estimated,
      historical: !!msg.historical,
      replay: !!msg.replay,
      text: msg.fullText,
      t: msg.t,
      simClock: msg.simClock,
      segmentId: msg.segmentId,
      basis: msg.basis || null,
    };
  }

  function enqueueMessage(base) {
    const fullText = resolveTokens(base.text || '');
    const msg = {
      id: `msg-${++state.streamSeq}`,
      type: base.type || 'reasoning',
      source: base.source || 'center',
      camera: base.camera || null,
      cameraId: normCam(base.camera),
      confidence: numOr(base.confidence, state.risk.confidence),
      severity: base.severity || state.risk.level,
      estimated: !!state.metrics?.estimated,
      fullText,
      t: state.elapsed,
      simClock: state.simClock,
      segmentId: state.segmentId,
      basis: base.basis || null,
      evidenceRef: base.evidenceRef || null,
    };
    state.messages.push(publicMessage(msg));
    state.timeline.push({ kind: 'message', type: msg.type, t: msg.t, simClock: msg.simClock, camera: msg.camera, source: msg.source, text: fullText, severity: msg.severity, confidence: msg.confidence });
    streamQueue.push(msg);
    pumpStream();
    return msg;
  }

  function pumpStream() {
    if (streamTimer || !streamQueue.length) return;
    const msg = streamQueue[0];
    if (!msg._acc) msg._acc = '';
    if (msg._acc.length >= msg.fullText.length) {
      if (!msg._done) {
        msg._done = true;
        emit('message', { ...publicMessage(msg), delta: '', partial: msg.fullText, done: true });
        if (uiMode === 'api') safeInvoke(ui, 'pushAgentMessage', publicMessage(msg));
      }
      streamQueue.shift();
      scheduleNext(0);
      return;
    }
    if (msg._acc.length === 0) {
      emit('message', { ...publicMessage(msg), delta: '', partial: '', done: false, start: true });
    }
    const span = Math.max(1, streamChunkMax - streamChunkMin + 1);
    const size = streamChunkMin + Math.floor(Math.random() * span);
    const delta = msg.fullText.slice(msg._acc.length, msg._acc.length + size);
    msg._acc += delta;
    const done = msg._acc.length >= msg.fullText.length;
    emit('message', { ...publicMessage(msg), delta, partial: msg._acc, done });
    if (done) {
      msg._done = true;
      streamQueue.shift();
      scheduleNext(0);
      return;
    }
    scheduleNext(streamMinMs + Math.random() * Math.max(1, streamMaxMs - streamMinMs));
  }

  function scheduleNext(ms) {
    // ms <= 0 只表示「尽快」，不做同步排空：同步排空会让所有消息一次涌出。
    // 需要一次性冲掉队列时调用 flushMessages()（测试/结束）。
    const wait = Math.max(0, ms);
    streamTimer = setTimeout(() => { streamTimer = null; pumpStream(); }, wait);
  }

  function flushMessages() {
    if (streamTimer) { clearTimeout(streamTimer); streamTimer = null; }
    while (streamQueue.length) {
      const head = streamQueue.shift();
      if (head._acc == null) head._acc = '';
      head._acc = head.fullText;
      emit('message', { ...publicMessage(head), delta: '', partial: head.fullText, done: true });
      if (uiMode === 'api') safeInvoke(ui, 'pushAgentMessage', publicMessage(head));
    }
  }

  function clearMessageQueue() {
    if (streamTimer) { clearTimeout(streamTimer); streamTimer = null; }
    streamQueue.length = 0;
  }

  // ---------------- TTS / alert / evidence ----------------

  function emitTTS(beat, extraText) {
    const id = beat.tts;
    if (!TTS_IDS.has(id)) {
      console.warn('[agent] 非法 TTS id（只允许 §4.1）:', id);
      return;
    }
    const payload = {
      id,
      text: extraText || beat.text || '',
      subtitle: resolveTokens(extraText || beat.text || ''),
      t: state.elapsed,
      simClock: state.simClock,
      segmentId: state.segmentId,
      source: 'tts',
    };
    emit('tts', payload);
    // 手台确认：先 PTT 咔哒，约 0.28s 后手台确认声再出来
    if (String(id).startsWith('ack_')) {
      try { audio?.playSfx?.('radio', { volume: 0.5 }); } catch (e) {}
      setTimeout(() => { try { audio?.speak?.(id); } catch (e) { /* noop */ } }, 280);
    } else {
      safeInvoke(audio, 'speak', id);
    }
    safeInvoke(ui, 'setSubtitle', payload.subtitle);
    state.timeline.push({ kind: 'tts', id, t: state.elapsed, simClock: state.simClock, text: payload.subtitle });
  }

  function computeCrop(camId) {
    const c = state.cameras[camId];
    const box = c?.risks?.[0]?.box;
    if (Array.isArray(box) && box.length === 4) {
      const [x, y, w, h] = box;
      if (x >= 0 && x <= 1 && y >= 0 && y <= 1 && w > 0 && w <= 1 && h > 0 && h <= 1) {
        const pad = 0.12;
        return {
          x: clamp(x - pad, 0, 0.9),
          y: clamp(y - pad, 0, 0.9),
          w: clamp(w + pad * 2, 0.1, 1),
          h: clamp(h + pad * 2, 0.1, 1),
        };
      }
    }
    return { x: 0.22, y: 0.2, w: 0.56, h: 0.56 };
  }

  async function captureEvidence(spec = {}, beat = null) {
    const camId = normCam(spec.camera || spec.cam) || 'cam-03';
    let dataURL = null;
    if (typeof captureSource === 'function') {
      try {
        dataURL = await Promise.resolve(captureSource(camId, { crop: spec.crop, zoom: spec.zoom }));
      } catch (err) {
        console.warn('[agent] capture failed', camId, err);
      }
    }
    if (!dataURL) {
      // UI 可选地提供占位图（不伪造真实画面，只保证报告有位置）
      dataURL = safeInvoke(ui, 'captureFallback', camId) || null;
    }
    const cam = state.cameras[camId];
    const item = {
      id: `ev-${String(++state.evidenceSeq).padStart(2, '0')}`,
      camId,
      camera: camLabel(camId),
      title: spec.title || '高危证据',
      crop: spec.crop || 'center',
      cropBox: computeCrop(camId),
      zoom: spec.zoom !== false,
      dataURL,
      severity: spec.severity || beat?.severity || state.risk.level,
      confidence: numOr(spec.confidence ?? beat?.confidence, state.risk.confidence),
      persons: cam?.count ?? null,
      risks: (cam?.risks || []).map((r) => ({ kind: r.kind, conf: r.conf, label: r.label })),
      t: beat?.absT ?? state.elapsed,
      simClock: beat?.simClock || state.simClock,
      segmentId: state.segmentId,
    };
    state.evidence.push(item);
    state.timeline.push({ kind: 'evidence', t: item.t, simClock: item.simClock, camera: item.camera, title: item.title, severity: item.severity, confidence: item.confidence });
    emit('evidence', item);
    safeInvoke(ui, 'showEvidence', item);
    return item;
  }

  function storyAlert(beat, text, evidence) {
    const level = beat.severity || state.risk.level;
    state.lastAlertAt = state.elapsed;
    state.lastAlertLevel = level;
    if (RISK_RANK[level] > RISK_RANK[state.risk.level]) {
      Object.assign(state.risk, { level, since: state.elapsed, score: Math.max(state.risk.score, 0.6), confidence: numOr(beat.confidence, state.risk.confidence) });
      if (level === 'L4' && state.risk.l4Since == null) state.risk.l4Since = state.elapsed;
      if (RISK_RANK[level] >= RISK_RANK[state.risk.peak]) {
        state.risk.peak = level;
        state.risk.peakDrivers = state.risk.drivers.slice();
        state.risk.peakConfidence = state.risk.confidence;
      }
      emit('risk', { level, from: state.lastLevel, score: state.risk.score, drivers: state.risk.drivers, confidence: state.risk.confidence, simClock: state.simClock, t: state.elapsed, label: RISK_LABEL[level], source: 'story' });
      state.lastLevel = level;
      safeInvoke(ui, 'setThreat', level);
    }
    const payload = {
      id: `alert-${++state.streamSeq}`,
      level,
      severity: level,
      title: evidence?.title || '高危事件',
      text,
      camera: beat.camera || evidence?.camera || null,
      cameraId: normCam(beat.camera || evidence?.camera),
      confidence: numOr(beat.confidence, state.risk.confidence),
      drivers: state.risk.drivers.slice(),
      evidence: evidence || null,
      evidenceRef: evidence?.id || null,
      source: beat.source || 'center',
      t: beat.absT ?? state.elapsed,
      simClock: beat.simClock || state.simClock,
    };
    emit('alert', payload);
    safeInvoke(ui, 'showAlert', payload);
    safeInvoke(ui, 'setThreat', level);
    if (level === 'L3' || level === 'L4') safeInvoke(audio, 'alarm', level);
    return payload;
  }

  // ---------------- scene actions ----------------

  function zoneGate(zone) {
    const byPath = { east: 'P3', north: 'P1', south: 'P5', west: 'P6' };
    const path = (layout.paths || []).find((p) => p.id === byPath[zone]);
    const pt = path?.points?.[0];
    if (Array.isArray(pt)) return [pt[0], pt[1]];
    if (zone === 'metro') {
      const poi = (layout.pois || []).find((p) => p.id === 'poi-metro-c')
        || (layout.pois || []).find((p) => p.kind === 'metro' && /东口/.test(p.name || ''));
      if (poi) return [poi.x, poi.z];
    }
    return [0, 0];
  }

  function nearestUnit(target) {
    const gate = zoneGate(target || 'east');
    const pool = state.units.filter((u) => u.kind !== 'pole');
    if (!pool.length) return null;
    const idle = pool.filter((u) => u.status === 'idle');
    const candidates = idle.length ? idle : pool;
    return candidates.reduce((best, u) => {
      const d = dist([u.x, u.z], gate);
      if (!best || d < best.d) return { unit: u, d };
      return best;
    }, null)?.unit || null;
  }

  function syncUnits() {
    safeInvoke(sceneApi, 'setUnits', state.units.map((u) => ({
      id: u.id, name: u.name, x: u.x, z: u.z,
      status: u.status, etaMin: round(u.etaMin, 1), kind: u.kind || 'police', target: u.target || null,
    })));
  }

  function syncBarriers() {
    safeInvoke(sceneApi, 'setBarriers', state.barriers.map((b) => ({ id: b.id, label: b.label, x: b.x, z: b.z, zone: b.zone })));
  }

  function dispatchUnit(target = 'east', explicitUnit = null) {
    const gate = zoneGate(target);
    let unit = null;
    if (explicitUnit && explicitUnit !== 'auto') {
      unit = state.units.find((u) => u.id === explicitUnit);
      if (!unit) {
        const cfg = { 'U-07': ['U-07', '第 11 区巡逻一组'], 'U-12': ['U-12', 'BAC 夜间机动组'], 'MED-1': ['MED-1', 'SAMU 急救一组'] }[explicitUnit];
        if (cfg) {
          unit = { id: cfg[0], name: cfg[1], x: layout.police?.station?.[0] ?? -120, z: layout.police?.station?.[1] ?? -30, status: 'idle', etaMin0: 4, kind: explicitUnit === 'MED-1' ? 'medical' : 'police' };
          state.units.push(unit);
        }
      }
    }
    if (!unit) unit = nearestUnit(target);
    if (!unit) return null;
    const d = dist([unit.x, unit.z], gate);
    const eta = clamp(round((unit.etaMin0 || 3) * (0.65 + d / 520), 1), 1, 9);
    unit.status = 'enroute';
    unit.target = target;
    unit.etaMin = eta;
    unit.etaMax = eta;
    state.lastDispatch = { id: unit.id, name: unit.name, etaMin: eta, target };
    syncUnits();
    return state.lastDispatch;
  }

  function addBarrier(a) {
    const id = a.id || `BR-${state.barriers.length + 1}`;
    if (state.barriers.some((b) => b.id === id)) return state.barriers.find((b) => b.id === id);
    const at = a.at || zoneGate(a.zone || 'east');
    const barrier = { id, label: a.label || '隔离带', x: at[0], z: at[1], zone: a.zone || 'east' };
    state.barriers.push(barrier);
    syncBarriers();
    safeInvoke(ui, 'toast', `已布置 ${barrier.label}`);
    return barrier;
  }

  function deployBlindSpot(id = 'B-02', mode = 'deploy') {
    const spot = (layout.blindSpots || []).find((b) => b.id === id) || { id, poly: [] };
    state.flags.blindSpots[id] = mode;
    safeInvoke(sceneApi, 'setLayer', 'blind', true);
    if (mode === 'deploy' || mode === 'dispatch') {
      const c = polyCentroid(spot.poly);
      const poleId = `MP-${id.replace('B-0', '')}`;
      if (!state.units.some((u) => u.id === poleId)) {
        state.units.push({ id: poleId, name: `${id} 移动布控球`, x: c[0], z: c[1], status: 'onsite', etaMin: 0, kind: 'pole' });
        state.units.forEach((u) => { if (u.kind === 'pole') u.etaMin = 0; });
      }
      const pole = state.units.find((u) => u.id === poleId);
      if (pole) { pole.status = 'onsite'; pole.etaMin = 0; }
      syncUnits();
    }
    return spot;
  }

  function applyAction(a) {
    if (!a || !a.kind) return { ok: false };
    switch (a.kind) {
      case 'focusCamera': {
        const id = normCam(a.cam) || normCam(a.camera);
        safeInvoke(sceneApi, 'focusCamera', id);
        // 只有值班员显式「调取」才弹出主监看；自动故事线只切场景焦点，避免打断总览
        if (a.open) safeInvoke(ui, 'openCamera', camLabel(id));
        return { ok: true, camera: camLabel(id) };
      }
      case 'setLayer': {
        safeInvoke(sceneApi, 'setLayer', a.layer, a.on !== false);
        return { ok: true, layer: a.layer, on: a.on !== false };
      }
      case 'setBarriers': {
        if (Array.isArray(a.list)) {
          for (const id of a.list) {
            const b = state.barriers.find((x) => x.id === id);
            if (!b) addBarrier({ id, label: id, zone: 'east' });
          }
        }
        syncBarriers();
        return { ok: true, barriers: state.barriers.length };
      }
      case 'barrier': {
        const b = addBarrier(a);
        return { ok: true, barrier: b.id };
      }
      case 'dispatch': {
        const r = dispatchUnit(a.target || a.zone || 'east', a.unit);
        return { ok: !!r, dispatch: r };
      }
      case 'lockdown': {
        state.flags.metroLockdown = true;
        const gate = zoneGate('metro');
        addBarrier({ id: 'BR-METRO', label: '地铁 B 口 单向限流', at: gate, zone: 'metro' });
        safeInvoke(sceneApi, 'setLayer', 'units', true);
        safeInvoke(ui, 'toast', '地铁 B 口单向限流已生效');
        return { ok: true, lockdown: 'metro-b', mode: a.mode || 'one-way' };
      }
      case 'blindspot': {
        const spot = deployBlindSpot(a.id || 'B-02', a.action || 'deploy');
        return { ok: true, blindspot: spot.id || a.id, mode: a.action || 'deploy' };
      }
      case 'replay': {
        const camId = normCam(a.cam) || 'cam-02';
        const from = state.elapsed + numOr(a.fromSec, -40);
        const to = state.elapsed + numOr(a.toSec, 0);
        safeInvoke(sceneApi, 'focusCamera', camId);
        safeInvoke(ui, 'openCamera', camLabel(camId));
        const payload = { camId, camera: camLabel(camId), from: round(from, 1), to: round(to, 1), fromClock: clockAt(Math.max(0, from)), toClock: clockAt(Math.max(0, to)) };
        safeInvoke(ui, 'toast', `回放 ${payload.camera} ${payload.fromClock}–${payload.toClock}`);
        if (a.open) safeInvoke(ui, 'openCamera', camLabel(camId));
        return payload;
      }
      case 'broadcast': {
        state.flags.broadcast += 1;
        safeInvoke(ui, 'toast', a.text || '现场广播已下发');
        safeInvoke(audio, 'speak', null); // audio.js 自行忽略未知 id，不新造音频
        return { ok: true, broadcast: a.text || '' };
      }
      case 'press': {
        state.flags.press = true;
        safeInvoke(ui, 'toast', '对外口径已生成，见报告媒体口径章节');
        return { ok: true };
      }
      case 'report': {
        const r = generateReport();
        return { ok: true, report: r?.evidenceCount ?? 0 };
      }
      case 'capture': {
        const spec = { camera: a.cam || a.camera, title: a.title || '人工取证', crop: a.crop, zoom: true };
        captureEvidence(spec, null);
        return { ok: true, camera: camLabel(normCam(a.cam)) };
      }
      default:
        return { ok: false, kind: a.kind };
    }
  }

  async function executeActions(actions, metaInfo = {}) {
    const results = [];
    if (!Array.isArray(actions) || !actions.length) return results;
    const source = metaInfo.source || 'story';
    for (const a of actions) {
      emit('action', { ...a, status: 'executing', t: state.elapsed, simClock: state.simClock, source });
      if (metaInfo.delay !== false) await sleep(120 + Math.random() * 240);
      const result = applyAction(a);
      state.actionCount += 1;
      const rec = { ...a, ...(result && typeof result === 'object' ? {} : {}), result, status: 'done', t: state.elapsed, simClock: state.simClock, source };
      results.push(rec);
      state.actionsLog.push(rec);
      state.timeline.push({ kind: 'action', t: state.elapsed, simClock: state.simClock, action: a.kind, label: a.label || a.id || (a.unit ? `${a.unit}→${a.target || ''}` : '') || a.cam || a.layer || '', status: 'done' });
      emit('action', { ...a, status: 'done', result, t: state.elapsed, simClock: state.simClock, source });
    }
    return results;
  }

  // ---------------- recommendations ----------------

  function t(name, fallback = '—') {
    try {
      const tk = buildTokens();
      const v = tk[name];
      return v == null || v === '' ? fallback : String(v);
    } catch { return fallback; }
  }

  const REC_CATALOG = {
    broadcast: { horizon: 'immediate', title: '现场广播分流', action: '向东口/北口/南口广播分流指引，重复 2 遍', eta: '即刻', owner: '现场指挥官' },
    isolate: { horizon: 'immediate', title: '前推隔离带', action: '隔离带前推至 8m，不主动冲入人群', eta: '1–2 分钟', owner: '处置组' },
    hold: { horizon: 'immediate', title: '保持防位不收缩', action: '维持现有隔离带与警力态势，等待人群转向', eta: '持续', owner: '处置组' },
    medical: { horizon: 'immediate', title: '医疗前置', action: 'MED-1 前置至南侧公交站，清出急救通道', eta: '3 分钟', owner: 'SAMU / 医疗组' },
    metrobrief: { horizon: 'immediate', title: '地铁 B 口单向限流', action: '只出不进，打开东侧疏散通道', eta: '2 分钟', owner: '轨道公安' },
    barrierFlow: { horizon: 'immediate', title: '东口蛇形通道', action: '东口布置蛇形护栏，降速分流', eta: '4 分钟', owner: '处置组' },
    preposition: { horizon: 'shortTerm', title: '警力前置', action: 'U-07 前置东口侧翼，U-12 沿共和国大道东向', eta: '3–5 分钟', owner: '指挥中心' },
    metroPrep: { horizon: 'shortTerm', title: '地铁限流预案', action: 'B 口单向限流转入待命，闸机侧加派人手', eta: '5 分钟', owner: '轨道公安' },
    metroHold: { horizon: 'shortTerm', title: '维持单向限流', action: '保持只出不进，至散场结束', eta: '持续', owner: '轨道公安' },
    medicalPrep: { horizon: 'shortTerm', title: '急救待命', action: '急救组在南侧公交站待命，优先清空通道', eta: '3 分钟', owner: 'SAMU' },
    forensics: { horizon: 'shortTerm', title: '取证固化', action: '固化 CAM-02/04/08 证据图，保留原始时间戳', eta: '5 分钟', owner: '取证组' },
    arrest: { horizon: 'shortTerm', title: '抓捕组筛查', action: '沿 B-02 到东口设筛查点，不进入密集区', eta: '6 分钟', owner: '刑侦 / 抓捕组' },
    verify: { horizon: 'shortTerm', title: '核实集会申报', action: '核对组织者身份与申报范围，判断是否超范围', eta: '10 分钟', owner: '治安支队' },
    blindCover: { horizon: 'midTerm', title: '补盲 B-02/B-04', action: '移动布控球 + 固定点位，覆盖莫里斯柱背侧与地铁楼梯井', eta: '下一班', owner: '技防 / 运维' },
    barrierHard: { horizon: 'midTerm', title: '东口永久护栏', action: '蛇形护栏固化，纳入常态大客流方案', eta: '下一预算周期', owner: '市政 / 公安' },
    review: { horizon: 'midTerm', title: '复盘与流程固化', action: '复盘告警到处置的时延，固化取证 SOP', eta: '24 小时内', owner: '指挥中心' },
  };

  function makeRecItem(key) {
    const def = REC_CATALOG[key];
    if (!def) return null;
    const pred = state.prediction || computePrediction();
    const exits = pred.exits || [];
    const east = exits[0] || { ratio: 62, etaMin: 4, density: 3 };
    const north = exits[1] || { ratio: 23, etaMin: 3 };
    const base = {
      id: key,
      horizon: def.horizon,
      title: def.title,
      action: def.action,
      eta: def.eta,
      owner: def.owner,
      confidence: round(clamp(state.risk.confidence - (def.horizon === 'midTerm' ? 0.12 : 0), 0.55, 0.95), 2),
      actions: [],
    };
    switch (key) {
      case 'broadcast':
        return { ...base, rationale: `东口 ${t('exit')} 人、密度 ${t('densExit')} 人/㎡，奔跑 ${t('running')}%，需要通过广播把人群从单口引向三向。`, risk: '广播可能被无视，覆盖只有东侧 3 个扇区', sideEffects: '广播会短时提高移动意愿，需同步物理分流', actions: [{ kind: 'broadcast', text: '现场广播：东口拥堵，请向北侧地铁与南侧公交方向分流。' }] };
      case 'isolate':
        return { ...base, rationale: `对峙间距 ${t('gap')}m，已出现投掷动作（置信度 ${t('throwConf')}）；前推隔离带可把冲突面压到 8m 外。`, risk: '推进过程可能引发推搡，需保留退路', sideEffects: '隔离带会把压力挤向东口，需同时开分流', actions: [{ kind: 'barrier', id: 'BR-ISO', label: '前推隔离带', at: [66, -8], zone: 'east' }] };
      case 'hold':
        return { ...base, rationale: `当前 ${t('persons')} 人、奔跑 ${t('running')}%，主动冲入会让冲突面扩大；保持防位更稳。`, risk: '态势可能继续恶化，需要持续监控', sideEffects: '不介入会让投掷行为持续一段时间', actions: [] };
      case 'medical':
        return { ...base, rationale: `已检出人员蹲扶/疑似倒地（未确认，置信度 ${t('throwConf')}），需在 3 分钟内建立急救通道并核验。`, risk: '救护通道与疏散人流交叉', sideEffects: '急救车停靠会占用南侧一条车道', actions: [{ kind: 'dispatch', unit: 'MED-1', target: 'south' }] };
      case 'metrobrief':
        return { ...base, rationale: `北向地铁 B 口 ${t('cam8')} 人，出现逆向人流；单向限流可避免对冲。`, risk: '限流会把地面人流挤向东口', sideEffects: '地铁入口排队可能延伸到路面，需护栏', actions: [{ kind: 'lockdown', zone: 'metro-b', mode: 'one-way' }] };
      case 'barrierFlow':
        return { ...base, rationale: `东口占 ${t('eastPct')}%，ETA ${t('etaEast')} 分钟；蛇形通道可把冲击速度降到 1m/s 以下。`, risk: '通行速度下降会短时堆积', sideEffects: '堆积期间需人墙引导，否则护栏可能被推倒', actions: [{ kind: 'barrier', id: 'BR-02', label: '东口蛇形通道', at: [104, 0], zone: 'east' }] };
      case 'preposition':
        return { ...base, rationale: `U-07 距东口最近（${t('etaU07')} 分钟），前置可形成可视威慑而不进入人群。`, risk: '警力过早出现可能刺激人群', sideEffects: '占用一个巡逻组，西侧覆盖短时下降', actions: [{ kind: 'dispatch', unit: 'U-07', target: 'east' }] };
      case 'metroPrep':
        return { ...base, rationale: `地铁 B 口 ${t('cam8')} 人且北向占 ${t('northPct')}%，需要提前准备限流。`, risk: '预案启动过早会影响正常通勤', sideEffects: '闸机侧加派人手，短时影响进站效率', actions: [] };
      case 'metroHold':
        return { ...base, rationale: `单向限流后北向占 ${t('northPct')}%，撤限会导致二次对冲。`, risk: '长时间限流引发乘客不满', sideEffects: '站外排队需持续引导', actions: [] };
      case 'medicalPrep':
        return { ...base, rationale: `冲突区距南侧公交站约 90m，急救前置可把响应压到 3 分钟内。`, risk: '急救组暴露在冲突边缘', sideEffects: '占用南侧公交站一条车道', actions: [{ kind: 'dispatch', unit: 'MED-1', target: 'south' }] };
      case 'forensics':
        return { ...base, rationale: `已固化 ${t('evidenceCount')} 张证据图，需保留原始帧与时间戳，避免二次转码。`, risk: '取证与疏散争用通道', sideEffects: '取证组进入冲突边缘需要警力掩护', actions: [{ kind: 'capture', cam: 'cam-02', title: '取证补拍' }] };
      case 'arrest':
        return { ...base, rationale: `B-02 背侧 3 人绕行且无法连续判读，沿东口设筛查点比追入盲区安全。`, risk: '筛查点会加剧东口拥堵', sideEffects: '可能拦下无关人员，需要快速甄别', actions: [{ kind: 'dispatch', unit: 'U-12', target: 'east' }] };
      case 'verify':
        return { ...base, rationale: `当前聚集为单点、旗帜 ${t('flags')} 面，需核实是否超申报范围。`, risk: '核实期间态势可能变化', sideEffects: '需要治安支队人力，短时抽调', actions: [] };
      case 'blindCover':
        return { ...base, rationale: `B-02/B-04 合计 340㎡ 无覆盖，本次盲区绕行无法连续判读。`, risk: '临时布控球供电与回传稳定性有限', sideEffects: '补点只提升判读，不改变既有覆盖多边形', actions: [{ kind: 'blindspot', id: 'B-02', action: 'deploy' }, { kind: 'blindspot', id: 'B-04', action: 'deploy' }] };
      case 'barrierHard':
        return { ...base, rationale: `东口是唯一泄压口，${t('eastPct')}% 人流经此；永久护栏可把蛇形分流固化。`, risk: '固定护栏影响日常通行与应急车辆', sideEffects: '需要市政审批与常态维护', actions: [] };
      case 'review':
        return { ...base, rationale: `本场边缘告警领先中心研判 ${t('edgeLead')}s，冲突到受控 ${t('minsClashToControl')} 分钟，流程有时延可压缩。`, risk: '复盘结论依赖推演数据，需真实案例校验', sideEffects: '占用指挥中心 24 小时内的复盘人力', actions: [] };
      default:
        return null;
    }
  }

  function pushRecommendations(scope, beat, metaInfo = {}) {
    const keys = Array.isArray(scope) && scope.length ? scope : ['broadcast'];
    const items = keys.map(makeRecItem).filter(Boolean);
    if (!items.length) return null;
    for (const item of items) {
      const existing = state.recLog.findIndex((r) => r.id === item.id);
      const record = { ...item, at: state.elapsed, simClock: state.simClock, segmentId: state.segmentId, segment: state.segment?.name || '', text: resolveTokens(beat?.text || '') };
      if (existing >= 0) state.recLog[existing] = record;
      else state.recLog.push(record);
    }
    const grouped = { immediate: [], shortTerm: [], midTerm: [] };
    for (const item of items) grouped[item.horizon].push(item);
    const payload = {
      id: `rec-${state.streamSeq++}`,
      at: state.elapsed,
      simClock: state.simClock,
      segmentId: state.segmentId,
      scope: keys,
      historical: !!metaInfo.historical,
      text: resolveTokens(beat?.text || ''),
      items,
      horizons: grouped,
      basis: {
        persons: (state.metrics || {}).persons || 0,
        density: round((state.metrics || {}).density || 0, 1),
        running: Math.round(((state.metrics || {}).running || 0) * 100),
        risk: state.risk.level,
        prediction: state.prediction ? { east: state.prediction.exits?.[0]?.ratio, etaEast: state.prediction.exits?.[0]?.etaMin } : null,
      },
    };
    state.recommendations = { ...state.recommendations, ...grouped };
    emit('recommendation', payload);
    safeInvoke(ui, 'showRecommendation', payload);
    state.timeline.push({ kind: 'recommendation', t: state.elapsed, simClock: state.simClock, scope: keys, items: items.map((i) => `${i.horizon}:${i.title}`), historical: !!metaInfo.historical });
    return payload;
  }

  // ---------------- prediction events ----------------

  function predictEvent(beat) {
    const pred = refreshPrediction(true);
    const payload = {
      ...pred,
      id: `pred-${++state.streamSeq}`,
      text: resolveTokens(beat?.text || ''),
      kind: beat?.prediction?.kind || 'full',
      camera: beat?.camera || null,
      confidence: numOr(beat?.confidence, pred.confidence),
      segmentId: state.segmentId,
    };
    emit('prediction', payload);
    safeInvoke(ui, 'showPrediction', payload);
    state.timeline.push({
      kind: 'prediction', t: state.elapsed, simClock: state.simClock,
      exits: pred.exits.map((e) => `${e.label} ${e.ratio}% ETA ${e.etaMin}min`),
      bottleneck: pred.bottleneck,
    });
    return payload;
  }

  // ---------------- report ----------------

  function generateReport(beat, opts = {}) {
    const pred = state.prediction || computePrediction();
    const riskPeak = state.segmentStats.__riskPeak || state.risk.level;
    const coverage = state.metrics?.coverage || DEFAULT_COVERAGE;
    const preset = activeCrowd() || {};
    const outcome = preset.outcome || state.report?.outcome || { injured: 2, arrested: 3 };
    const blind = (layout.blindSpots || []).map((b) => ({
      id: b.id, name: b.name, reason: b.reason, area: b.area || Math.round(zonePolyArea(b.poly)),
      covered: !!state.flags.blindSpots[b.id],
      action: state.flags.blindSpots[b.id] || null,
    }));
    const segmentStats = segments.map((seg) => {
      const st = state.segmentStats[seg.id] || {};
      return {
        id: seg.id,
        name: seg.name,
        start: seg.start,
        clock: clockAt(seg.start),
        kpi: seg.kpi,
        actual: {
          personsStart: st.personsStart ?? null,
          personsPeak: st.personsPeak ?? null,
          densityPeak: st.densityPeak != null ? round(st.densityPeak, 1) : null,
          riskPeak: st.riskPeak || null,
          evidence: st.evidence || 0,
          actions: st.actions || 0,
        },
      };
    });
    const data = {
      id: opts.reuseId && state.report ? state.report.id : `RPT-${new Date().toISOString().slice(0, 10).replace(/-/g, '')}-01`,
      generatedAt: new Date().toISOString(),
      scenario: story.meta?.scenario,
      disclaimer: story.meta?.disclaimer,
      clockStart: clockAt(0),
      clockEnd: state.simClock,
      simElapsed: state.elapsed,
      duration: timeline.getState().duration,
      riskPeak,
      riskNow: state.risk.level,
      personsPeak: state.segmentStats.__personsPeak || state.metrics.persons,
      personsNow: state.metrics.persons,
      coverage: {
        coveredPct: Math.round(coverage.coveredPct),
        overlapPct: Math.round(coverage.overlapPct),
        blindPct: Math.round(coverage.blindPct),
        blindBefore: Math.round(coverage.blindPct),
        blindAfter: round(clamp(coverage.blindPct - blindReducePct(), 0, 100), 1),
        blindSpots: blind,
      },
      counters: {
        beats: state.beatsSeen,
        actions: state.actionCount,
        evidence: state.evidence.length,
        alerts: state.timeline.filter((x) => x.kind === 'alert' || (x.kind === 'message' && x.severity === 'L4')).length,
        segments: segments.length,
        messages: state.messages.length,
      },
      evidence: state.evidence.map((e) => ({
        id: e.id, title: e.title, camera: e.camera, camId: e.camId, simClock: e.simClock,
        severity: e.severity, confidence: e.confidence, crop: e.crop, cropBox: e.cropBox,
        // 报告优先用同一素材的公开预览帧；实时截帧在历史回放/切 phase 时可能是黑场
        dataURL: (typeof window !== 'undefined' && window.__PARIS__?.evidencePreviews?.[e.camId]) || e.dataURL,
        persons: e.persons, risks: e.risks, t: e.t,
      })),
      timeline: state.timeline.map((x) => ({ ...x })),
      segments: segmentStats,
      recommendations: state.recLog.map((r) => ({
        id: r.id, horizon: r.horizon, title: r.title, action: r.action,
        rationale: r.rationale, risk: r.risk, sideEffects: r.sideEffects,
        eta: r.eta, owner: r.owner, confidence: r.confidence,
        simClock: r.simClock, segment: r.segment,
      })),
      prediction: {
        simClock: pred.simClock,
        exits: pred.exits.map((e) => ({ label: e.label, ratio: e.ratio, etaMin: e.etaMin, density: e.density, persons: e.persons, capacity: e.capacity })),
        bottleneck: pred.bottleneck,
        confidence: pred.confidence,
        basis: pred.basis,
      },
      units: state.units.filter((u) => u.kind !== 'pole').map((u) => ({ id: u.id, name: u.name, status: u.status, etaMin: round(u.etaMin, 1), target: u.target || null })),
      barriers: state.barriers.map((b) => ({ id: b.id, label: b.label, zone: b.zone })),
      flags: {
        metroLockdown: !!state.flags.metroLockdown,
        evacuate: !!state.flags.evacuated,
        press: !!state.flags.press,
        broadcast: state.flags.broadcast,
        blindSpots: { ...state.flags.blindSpots },
      },
      outcome: { injured: outcome.injured, arrested: outcome.arrested },
      keyMoments: {
        gatheredAt: state.firstGatherAt != null ? clockAt(state.firstGatherAt) : null,
        clashAt: state.firstClashAt != null ? clockAt(state.firstClashAt) : null,
        controlledAt: state.firstControlAt != null ? clockAt(state.firstControlAt) : null,
        edgeLeadSec: state.firstEdgeAlertAt != null && state.firstCenterAt != null ? Math.round(state.firstCenterAt - state.firstEdgeAlertAt) : null,
      },
      limitations: [
        '本报告为演示分析：画面来自公开新闻/现场素材（演示引用），不是本项目拍摄，也不是同一次事件的多机位录像；人群数字为可见检测+遮挡校正的估算，覆盖/轨迹为数字孪生空间索引。',
        '检测为真实 YOLOX-S（5fps）；人群密度为可见框 + 遮挡校正的估算；行为/事件标签为人工校对 + 规则；中心 Agent 的自由问答由项目 fast 模型 DeepSeek V4.1 Flash 实时生成，事件推进/风险/预测/报告正文仍为演示脚本，单条问答不替代事件结论。',
        '所有人数、密度、覆盖率在发文本时从运行时 getMetrics()/getDetections() 读取；场景未就绪时回退为估计值并标注 estimated。',
        '人流预测为基于当前密度/速度/出口容量的短时外推，不构成精确疏散模型；置信度按状态波动给出。',
        '盲区、遮挡与夜间条件会降低判读可靠性；涉及定性的结论均标注疑似/待复核，不替代人工处置与执法判断。',
      ],
      generatedBy: 'agent-story · Video Arts·巴黎 演示',
      tts: 'report',
    };
    state.report = data;
    state.reportAt = state.elapsed;
    const html = renderReport(state);
    const payload = {
      data,
      html,
      evidenceCount: data.evidence.length,
      id: data.id,
      download: (mode) => exportReport(state, { mode: mode || 'download' }),
      print: () => exportReport(state, { mode: 'print' }),
    };
    emit('report', payload);
    state.timeline.push({ kind: 'report', t: state.elapsed, simClock: state.simClock, id: data.id, evidence: data.evidence.length });
    return payload;
  }

  // ---------------- beat handling ----------------

  function applyCrowdPreset(seg, instant = false) {
    if (!seg?.crowd) return;
    state.segment = seg;
    state.segmentId = seg.id;
    state.segmentLocal = 0;
    // 兼容两种 scene 实现：契约里 setCrowdPreset(preset) 收对象；
    // 当前 three-scene 把它当 phase 字符串用，所以再显式 setPhase(id) 兜底，顺序不能反。
    safeInvoke(sceneApi, 'setCrowdPreset', seg.crowd, instant ? { instant: true, reason: 'jump' } : undefined);
    safeInvoke(sceneApi, 'setPhase', seg.id);
    if (!state.segmentStats[seg.id]) {
      state.segmentStats[seg.id] = { personsStart: state.metrics?.persons ?? seg.crowd.persons, personsPeak: 0, densityPeak: 0, riskPeak: 'L1', evidence: 0, actions: 0 };
    }
    emit('segment', { segment: seg, crowd: seg.crowd });
    safeInvoke(ui, 'setPhase', seg);
    // 段切换后立刻刷新一次 metrics，避免高速演示时第一拍仍引用上一段的人数
    tick();
  }

  /** 环境床 + 冲突混乱层：只跟当前 segment 走；跳段也立即同步。 */
  function syncSegmentAudio(seg) {
    if (!seg) return;
    const ambMap = { baseline: 'baseline', resolved: 'baseline', gather: 'protest',
                     faceoff: 'protest', clash: 'riot', disperse: 'protest' };
    const amb = ambMap[seg?.crowd?.state];
    if (amb) { try { audio?.setAmbience?.(amb); } catch (e) {} }
    if (seg?.crowd?.state === 'clash') { try { audio?.startChaos?.(); } catch (e) {} }
    else { try { audio?.stopChaos?.(); } catch (e) {} }
  }

  function onSegment(payload) {
    const seg = payload?.segment;
    if (!seg) return;
    const prev = state.segment;
    if (seg.id === 'resolve' && state.firstControlAt == null) state.firstControlAt = state.elapsed;
    if (prev && prev.id !== seg.id) {
      const st = state.segmentStats[prev.id];
      if (st) st.endedAt = state.elapsed;
    }
    state.segment = seg;
    state.segmentId = seg.id;
    const instant = !!state.jumpInstant;
    state.jumpInstant = false;
    applyCrowdPreset(seg, instant);
    syncSegmentAudio(seg);
  }

  /** 按 beat 实际内容触发 SFX / 法语广播——声音跟着画面事件走，不跟时间硬编码 */
  function onBeatAudio(beat) {
    if (!beat) return;
    const text = String(beat.text || '');
    const sev = beat.severity || '';
    // L4 新告警：指挥中心叮咚
    if (beat.type === 'alert' && sev === 'L4') {
      try { audio?.playSfx?.('command', { volume: 0.55 }); } catch (e) {}
    }
    // 冲突爆发 alert（投掷物/烟雾/火光）：玻璃碎 + 垃圾桶翻倒
    if (beat.type === 'alert' && sev === 'L4' && /投掷物|烟雾|火光|烟柱/.test(text)) {
      try { audio?.playSfx?.('glass', { volume: 0.7 }); } catch (e) {}
      try { audio?.playSfx?.('trash', { volume: 0.5 }); } catch (e) {}
    }
    // 投掷动作 evidence：瓶子砸地
    if (beat.type === 'evidence' && /投掷|扔|抛/.test(text)) {
      try { audio?.playSfx?.('bottle', { volume: 0.55 }); } catch (e) {}
    }
    // 火光/烟柱/闪光：闪光弹闷响
    if (/火光|烟柱|烟雾弹|闪光/.test(text)) {
      try { audio?.playSfx?.('flashbang', { volume: 0.6 }); } catch (e) {}
    }
    // 调度医疗/警力到达：警笛由远及近
    if (beat.type === 'action' && /调度|MED|警力.*到达|U-\d+.*已/.test(text)) {
      try { audio?.playSfx?.('siren', { volume: 0.45 }); } catch (e) {}
    }
    // L3 第一次对峙 alert：PA 警告哔
    if (beat.type === 'alert' && sev === 'L3' && /对峙|推搡|投掷/.test(text)) {
      try { audio?.playSfx?.('pahorn', { volume: 0.55 }); } catch (e) {}
    }
    // 推荐里提到"广播警告/后退"：警察 PA 警告
    if (beat.type === 'recommendation' && /广播警告|后退|dispersion/.test(text)) {
      try { audio?.speak?.('fr_warn_disperse'); } catch (e) {}
    }
    // 推荐里提到"广播疏导/控制投掷侧"：对投掷者喊话
    if (beat.type === 'recommendation' && /广播疏导|投掷侧|控制.*投掷/.test(text)) {
      try { audio?.speak?.('fr_order_projectiles'); } catch (e) {}
    }
    // 推荐里提到"三向广播/疏散/地铁限流"：法语疏散广播
    if (beat.type === 'recommendation' && /三向广播|疏散|地铁.*限流/.test(text)) {
      try { audio?.speak?.('fr_evacuate_metro'); } catch (e) {}
    }
  }

  function onBeat(payload) {
    const beat = payload.beat || payload;
    const seg = payload.segment || state.segment;
    if (!beat) return;
    if (!state.metrics || (payload.absT ?? state.elapsed) - (state.metrics.at ?? 0) > 1) tick();
    state.beatsSeen += 1;
    state.elapsed = Math.max(state.elapsed, payload.absT ?? state.elapsed);
    state.simClock = payload.simClock || formatClock(state.elapsed, meta);
    state.segmentLocal = seg ? Math.max(0, state.elapsed - seg.start) : 0;
    if (beat.actions?.length) {
      // 先执行地图动作，再发文本，保证界面状态和文案一致
      executeActions(beat.actions, { source: 'story', delay: false });
    }
    if (beat.tts) emitTTS(beat);
    onBeatAudio(beat);
    if (beat.type === 'alert' || beat.severity === 'L4') {
      if (beat.severity && RISK_RANK[beat.severity] >= 2 && !state.firstGatherAt) state.firstGatherAt = state.elapsed;
      if (beat.severity === 'L4' && state.firstClashAt == null) state.firstClashAt = state.elapsed;
    }
    if (beat.source === 'edge' && RISK_RANK[beat.severity] >= 2 && state.firstEdgeAlertAt == null) state.firstEdgeAlertAt = state.elapsed;
    if (beat.source === 'center' && beat.camera && RISK_RANK[beat.severity] >= 2 && state.firstCenterAt == null) state.firstCenterAt = state.elapsed;

    const hasEvidence = !!beat.evidence;
    const finish = (evidence) => {
      if (beat.type === 'alert') {
        storyAlert(beat, resolveTokens(beat.text), evidence);
      }
      const msg = enqueueMessage({
        type: beat.type,
        source: beat.source || (beat.camera ? 'edge' : 'center'),
        camera: beat.camera,
        confidence: beat.confidence,
        severity: beat.severity,
        evidenceRef: evidence?.id || null,
        basis: { persons: state.metrics.persons, density: round(state.metrics.density, 1), risk: state.risk.level },
        text: beat.text,
      });
      if (beat.type === 'recommendation') pushRecommendations(beat.recommendation?.scope, beat);
      if (beat.type === 'prediction') predictEvent(beat);
      if (beat.type === 'report' && (!state.report || state.elapsed - (state.reportAt ?? -99) > 1)) generateReport(beat);
    };

    if (hasEvidence) {
      captureEvidence(beat.evidence, beat).then(finish).catch((err) => {
        console.warn('[agent] evidence failed', err);
        finish(null);
      });
    } else {
      finish(null);
    }

    state.dirty = true;
  }

  function onTimelineEnd() {
    state.ended = true;
    state.playing = false;
    stopTick();
    try { audio?.stopChaos?.(); } catch (e) {}
    if (!state.report || state.elapsed - (state.reportAt ?? 0) > 20) generateReport(null, { reuseId: !!state.report });
    flushMessages();
    if (TTS_IDS.has('closing')) {
      emit('tts', { id: 'closing', text: '本次推演结束。所有画面与数据均为推演结果，仅供演示参考。', subtitle: '本次推演结束。所有画面与数据均为推演结果，仅供演示参考。', t: state.elapsed, simClock: state.simClock, segmentId: state.segmentId, source: 'tts' });
      safeInvoke(audio, 'speak', 'closing');
      safeInvoke(ui, 'setSubtitle', '本次推演结束。所有画面与数据均为推演结果，仅供演示参考。');
    }
    emit('end', snapshot());
    safeInvoke(ui, 'setStatus', { playing: false, ended: true });
  }

  // ---------------- tick ----------------

  let tickTimer = null;
  let uiThrottleAt = 0;

  function tick() {
    if (!state.started) return;
    const ts = timeline.getState();
    state.elapsed = ts.elapsed;
    state.simClock = ts.clock;
    state.playing = ts.playing;
    state.segmentLocal = ts.segmentLocal;
    const m = readMetrics();
    state.prevMetrics = state.metrics;
    state.metrics = m;
    state.metrics.growth5 = computeGrowth5();
    state.cameras = readCameras(m.persons, m.zoneCounts);
    refreshHistory();
    refreshPrediction(false);
    const nowRisk = computeRisk();
    applyRisk(nowRisk);

    // 警力 ETA 按剧情时间推进（3 分钟 ≈ 26s 真实时间）
    let unitsChanged = false;
    for (const u of state.units) {
      if (u.status === 'enroute') {
        u.etaMin = Math.max(0, round(u.etaMin - (0.15 * scale) / 60, 2));
        if (u.etaMin <= 0.05) { u.status = 'onsite'; u.etaMin = 0; unitsChanged = true; }
      }
    }
    if (unitsChanged) syncUnits();

    // 峰值统计
    const st = state.segmentStats[state.segmentId];
    if (st) {
      st.personsPeak = Math.max(st.personsPeak || 0, m.persons);
      st.densityPeak = Math.max(st.densityPeak || 0, m.density);
      const rank = RISK_RANK[state.risk.level] || 1;
      if (rank >= (RISK_RANK[st.riskPeak] || 1)) st.riskPeak = state.risk.level;
      st.evidence = state.evidence.length;
      st.actions = state.actionCount;
      state.segmentStats.__personsPeak = Math.max(state.segmentStats.__personsPeak || 0, m.persons);
      if (rank >= (RISK_RANK[state.segmentStats.__riskPeak] || 1)) state.segmentStats.__riskPeak = state.risk.level;
    }

    state.dirty = false;
    emit('metrics', { ...m, risk: state.risk.level, cameras: state.cameras, simClock: state.simClock, t: state.elapsed, elapsed: state.elapsed, progress: timeline.getState().progress, segmentId: state.segmentId });
    if (state.elapsed - uiThrottleAt >= 0.24) {
      uiThrottleAt = state.elapsed;
      safeInvoke(ui, 'setMetrics', { ...m, risk: state.risk.level, zoneCounts: m.zoneCounts, coverage: m.coverage });
      safeInvoke(ui, 'setThreat', state.risk.level);
    }
  }

  function startTick() {
    if (tickTimer) return;
    tickTimer = setInterval(() => {
      if (!state.started) return;
      if (timeline.getState().elapsed === state.tickAt && !state.dirty) return;
      state.tickAt = timeline.getState().elapsed;
      tick();
    }, 150);
  }
  function stopTick() {
    if (tickTimer) { clearInterval(tickTimer); tickTimer = null; }
  }

  // ---------------- public api ----------------

  function buildCommandContext(plan) {
    const tk = buildTokens();
    const camId = plan?.slots?.cam || 'cam-03';
    const cam = state.cameras[camId] || {};
    const nearest = nearestUnit(plan?.slots?.zone || 'east');
    return {
      token: (name) => (name in tk ? tk[name] : '—'),
      tokens: tk,
      layout,
      risk: { ...state.risk, drivers: state.risk.drivers.slice() },
      units: {
        dispatched: state.lastDispatch,
        nearest: nearest ? { id: nearest.id, name: nearest.name, etaMin: round(nearest.etaMin, 1) } : null,
      },
      prediction: state.prediction,
      camera: { label: camLabel(camId), name: cam.name || '', count: cam.count, riskBoxes: cam.risks?.length || 0 },
      evidenceCount: state.evidence.length,
      reportReady: !!state.report,
      blindAfter: tk.blindAfter,
      metrics: state.metrics,
      scenario: story.meta?.scenario,
      outcome: (activeCrowd() || {}).outcome || { injured: 2, arrested: 3 },
      drivers: state.risk.drivers.map((d) => d.detail),
      conditions: L4_CONDITIONS,
      confidence: state.risk.confidence,
      peak: { level: state.risk.peak, drivers: state.risk.peakDrivers.map((d) => d.detail), confidence: state.risk.peakConfidence },
    };
  }

  function snapshot() {
    return {
      started: state.started,
      playing: state.playing,
      ended: state.ended,
      elapsed: state.elapsed,
      t: state.elapsed,
      time: state.elapsed,
      duration: timeline.getState().duration,
      total: timeline.getState().duration,
      progress: timeline.getState().progress,
      speed: timeline.getState().speed,
      simClock: state.simClock,
      clock: state.simClock,
      phaseIndex: state.segment?.index ?? 0,
      phase: state.segment ? { id: state.segment.id, index: state.segment.index, name: state.segment.name, clock: state.segment.clock } : null,
      segment: state.segment,
      segmentId: state.segmentId,
      segmentLocal: state.segmentLocal,
      metrics: state.metrics ? { ...state.metrics, zoneCounts: { ...state.metrics.zoneCounts }, coverage: { ...state.metrics.coverage } } : null,
      risk: { level: state.risk.level, score: state.risk.score, drivers: state.risk.drivers.slice(), confidence: state.risk.confidence, since: state.risk.since, peak: state.risk.peak, peakDrivers: state.risk.peakDrivers.slice() },
      prediction: state.prediction,
      cameras: state.cameras,
      evidence: state.evidence.slice(),
      recommendations: state.recommendations,
      recLog: state.recLog.slice(),
      units: state.units.slice(),
      barriers: state.barriers.slice(),
      flags: { ...state.flags, blindSpots: { ...state.flags.blindSpots } },
      messages: state.messages.slice(),
      timeline: state.timeline.slice(),
      actionsLog: state.actionsLog.slice(),
      report: state.report,
      beatsSeen: state.beatsSeen,
      actionCount: state.actionCount,
      missingTokens: [...state.missingTokens],
      backfilled: state.backfilledKeys.size,
      story: { meta: story.meta, segments },
    };
  }

  const api = {
    start() {
      state.started = true;
      if (!state.metrics) tick();
      timeline.start();
      state.playing = true;
      startTick();
      emit('start', snapshot());
      emit('risk', {
        level: state.risk.level, from: null, score: state.risk.score,
        drivers: state.risk.drivers.slice(), confidence: state.risk.confidence,
        simClock: state.simClock, t: state.elapsed, label: RISK_LABEL[state.risk.level],
        initial: true,
      });
      // 首屏就有预测数据，避免「人流预测」面板空等两分钟
      refreshPrediction(true);
      predictEvent({
        text: '基线预测：未来 10 分钟 东 {{eastPct}}%（ETA {{etaEast}} 分钟）、北 {{northPct}}%（{{etaNorth}}）、南 {{southPct}}%（{{etaSouth}}）；东口瓶颈 {{bottleneckDens}} 人/㎡。',
        confidence: state.prediction.confidence,
        prediction: { kind: 'baseline' },
      });
      return snapshot();
    },
    pause() {
      timeline.pause();
      state.playing = false;
      stopTick();
      emit('pause', snapshot());
      return snapshot();
    },
    reset() {
      clearMessageQueue();
      stopTick();
      state.started = true;
      state.elapsed = 0;
      state.simClock = clockAt(0);
      state.history.length = 0;
      state.camHistory.length = 0;
      state.messages.length = 0;
      state.timeline.length = 0;
      state.actionsLog.length = 0;
      state.evidence.length = 0;
      state.evidenceSeq = 0;
      state.recLog.length = 0;
      state.recommendations = { immediate: [], shortTerm: [], midTerm: [] };
      state.beatsSeen = 0;
      state.actionCount = 0;
      state.segmentStats = {};
      state.units = (layout.police?.units || []).map((u) => ({
        id: u.id, name: u.name, x: u.x, z: u.z, status: 'idle',
        etaMin0: round((u.eta || 180) / 60, 1), etaMin: round((u.eta || 180) / 60, 1), kind: u.id.startsWith('MED') ? 'medical' : 'police',
      }));
      state.barriers = [];
      state.flags = { metroLockdown: false, evacuated: false, press: false, broadcast: 0, blindSpots: {} };
      state.lastDispatch = null;
      state.firstAlertAt = null;
      state.firstEdgeAlertAt = null;
      state.firstCenterAt = null;
      state.firstGatherAt = null;
      state.firstClashAt = null;
      state.firstControlAt = null;
      state.lastAlertAt = null;
      state.lastAlertLevel = null;
      state.risk = { level: 'L1', score: 0, drivers: [], confidence: 0.9, since: 0, candidate: null, candidateTicks: 0, l4Since: null, peak: 'L1', peakDrivers: [], peakConfidence: 0.9 };
      state.prediction = null;
      state.report = null;
      state.reportAt = null;
      state.missingTokens.clear();
      state.backfilledKeys.clear();
      state.jumpInstant = false;
      state.lastLevel = 'L1';
      state.dirty = true;
      syncUnits();
      syncBarriers();
      safeInvoke(sceneApi, 'reset');
      timeline.reset();
      tick();
      emit('reset', snapshot());
      return snapshot();
    },
    jumpTo(target) {
      state.jumpInstant = true;
      const ts = timeline.jumpTo(target);
      if (!ts) return snapshot();
      clearMessageQueue();
      state.elapsed = ts.elapsed;
      state.simClock = ts.clock;
      state.dirty = true;
      tick();
      refreshPrediction(true);
      const backfilled = backfill(ts.elapsed);
      historicalRecommendationBackfill(ts.elapsed);
      // 跳段也要立刻同步环境床/混乱层，不能等下一次 segment 事件
      try {
        const segNow = segments.find((x) => x.id === state.segmentId) || timeline.getState().segment;
        if (segNow) syncSegmentAudio(segNow);
      } catch (e) { /* noop */ }
      // 让右侧预测面板立刻反映目标时段，而不是停留在跳段前的旧数据
      predictEvent({
        text: '当前态势预测：未来 10 分钟 东 {{eastPct}}%（ETA {{etaEast}} 分钟）、北 {{northPct}}%（{{etaNorth}}）、南 {{southPct}}%（{{etaSouth}}）；东口瓶颈 {{bottleneckDens}} 人/㎡。',
        confidence: state.prediction?.confidence,
        prediction: { kind: 'jump' },
      });
      emit('jump', { ...snapshot(), backfilled });
      return snapshot();
    },
    seek(target) {
      return api.jumpTo(target);
    },
    backfill(seconds) {
      return backfill(seconds == null ? timeline.getState().elapsed : Number(seconds) || 0);
    },
    setSpeed(x) {
      const v = timeline.setSpeed(x);
      return v;
    },
    async command(text) {
      state.elapsed = timeline.getState().elapsed;
      state.simClock = timeline.getState().clock;
      if (!state.metrics) tick();
      refreshPrediction(true);
      const plan = parseCommand(text);
      const actions = buildActions(plan, layout);
      emit('command', { raw: text, plan });
      const started = Date.now();
      const results = await executeActions(actions, { source: 'command', delay: true });
      const budget = 600 + Math.random() * 1200;
      const left = budget - (Date.now() - started);
      if (left > 0) await sleep(left);
      // 回执在动作执行后生成，数字引用执行后的状态（例如刚调度的警力 ETA）
      refreshPrediction(true);
      const receipt = renderReceipt(plan, buildCommandContext(plan));
      const finalText = receipt.text;
      enqueueMessage({
        type: 'reply',
        source: 'center',
        camera: plan.slots.cam || null,
        confidence: plan.confidence,
        severity: state.risk.level,
        text: finalText.replace(/\n/g, '\n'),
      });
      if (receipt.tts) emitTTS({ tts: receipt.tts, text: finalText }, finalText);
      safeInvoke(ui, 'toast', `指令已执行：${plan.primary}`);
      return { text: finalText, actions: results, tts: receipt.tts, intent: receipt.intent, plan };
    },
    getState: snapshot,
    getTokens: () => buildTokens(),
    resolveText: resolveTokens,
    generateReport: () => generateReport(null),
    renderReport: () => renderReport(state),
    exportReport: (opts) => exportReport(state, opts),
    flushMessages,
    getTimeline: () => timeline,
    getShortcuts: () => SHORTCUTS,
    attachScene(nextScene) { if (nextScene) sceneApi = nextScene; return !!sceneApi; },
    hasScene: () => !!sceneApi,
    on,
    off,
    dispose() {
      disposed = true;
      try { audio?.stopChaos?.(); } catch (e) {}
      stopTick();
      clearMessageQueue();
      try { audio?.stopChaos?.(); } catch (e) {}
      timeline.dispose();
      listeners.clear();
    },
  };

  timeline.on('segment', onSegment);
  timeline.on('beat', onBeat);
  timeline.on('end', onTimelineEnd);
  timeline.on('play', () => { state.playing = true; if (state.segment?.crowd?.state === 'clash') { try { audio?.startChaos?.(); } catch (e) {} } });
  timeline.on('pause', () => { state.playing = false; try { audio?.stopChaos?.(); } catch (e) {} });
  timeline.on('jump', (ts) => { state.elapsed = ts.elapsed; state.simClock = ts.clock; });

  // 初始化（不自动播放，由 main.js 在接入动画后调用 start）
  state.segment = segments[0];
  state.segmentId = segments[0]?.id;
  if (segments[0]) {
    safeInvoke(sceneApi, 'setPhase', segments[0].id);
    safeInvoke(sceneApi, 'setCrowdPreset', segments[0].crowd);
  }
  state.units = (layout.police?.units || []).map((u) => ({
    id: u.id, name: u.name, x: u.x, z: u.z, status: 'idle',
    etaMin0: round((u.eta || 180) / 60, 1), etaMin: round((u.eta || 180) / 60, 1), kind: u.id.startsWith('MED') ? 'medical' : 'police',
  }));
  tick();

  return api;
}

export default createAgent;
