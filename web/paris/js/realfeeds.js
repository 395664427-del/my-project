/**
 * realfeeds.js · 真实公开视频素材的多路摄像头层
 *
 * 职责：把 data/real/cameras.json 里的真实巴黎街头/游行/冲突素材，
 * 以 8 路虚拟摄像头的方式播放、裁剪、叠加检测框与 CCTV HUD；
 * 对外暴露与原 feeds 相同的 getCanvas/getDetections/capture/getMetrics。
 *
 * 重要边界：
 * - 画面是公开新闻/现场素材（演示引用），不是本项目拍摄；
 * - 同一 source + 不同 crop 的 4 路是“同源不同景别”，不是严格几何标定；
 * - 检测框来自预计算的 YOLOX-S（视频分析），行为/事件标签为人工校对/规则，
 *   不是训练出来的暴力识别模型。
 */
const $ = (s, r = document) => r.querySelector(s);
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const num = (v, d = 0) => (Number.isFinite(+v) ? +v : d);

function makeVideo(src) {
  const v = document.createElement('video');
  v.muted = true;
  v.playsInline = true;
  v.loop = true;
  v.preload = 'auto';
  v.crossOrigin = 'anonymous';
  v.src = src;
  v.style.cssText = 'position:fixed;left:-9999px;top:0;width:2px;height:2px;opacity:0;pointer-events:none;';
  document.body.appendChild(v);
  return v;
}

function loadJSON(url) {
  return fetch(url, { cache: 'no-cache' }).then((r) => (r.ok ? r.json() : null)).catch(() => null);
}

/** video-corpus 的 paris-real-cameras/v1 → 本模块的 cameras/sources 结构。 */
function normalizeManifest(m) {
  if (!m || !Array.isArray(m.cameras)) return m;
  const cameras = {};
  const sources = {};
  const base = String(m.clipsBase || 'video/clips/').replace(/^web\/paris\//, '');
  for (const c of m.cameras) {
    const phases = {};
    for (const [ph, f] of Object.entries(c.feeds || {})) {
      if (!f || !f.clip) continue;
      phases[ph] = {
        source: f.clip,
        start: f.start ?? 0,
        end: f.end ?? 20,
        crop: f.crop || [0, 0, 1, 1],
        countable: !/^cam0\d_/.test(f.clip),
        label: `${c.label || c.id} ${c.zone || c.name || ''}`.trim(),
      };
      if (!sources[f.clip]) {
        sources[f.clip] = {
          file: `${base}${f.clip}.mp4`,
          detections: `data/real/detections/${f.clip}.json`,
          mask: [0.03, 0.04],
          duration: 20,
          label: f.label || f.clip,
        };
      }
    }
    cameras[c.id] = { label: `${c.label || c.id} ${c.name || ''}`.trim(), phases };
  }
  return { ...m, cameras, sources, events: m.events || [] };
}

function nearestFrame(frames, t) {
  if (!Array.isArray(frames) || !frames.length) return null;
  let lo = 0, hi = frames.length - 1;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (num(frames[mid].t) < t) lo = mid + 1; else hi = mid;
  }
  const a = frames[Math.max(0, lo - 1)], b = frames[lo];
  return Math.abs(num(a.t) - t) <= Math.abs(num(b.t) - t) ? a : b;
}

function drawCCTV(ctx, w, h, cam, clock, sourceLabel, mask = [0.06, 0.08]) {
  // 台标/字幕遮罩：用深色 HUD 条压住素材上下的新闻字幕/台标
  const mt = Math.round(h * clamp(mask[0], 0, 0.3));
  const mb = Math.round(h * clamp(mask[1], 0, 0.3));
  // 不透明 HUD 条：压住新闻素材的字幕/台标，保留中间真实画面
  if (mt > 0) {
    ctx.fillStyle = '#07111b'; ctx.fillRect(0, 0, w, mt);
    ctx.fillStyle = 'rgba(88,245,166,.35)'; ctx.fillRect(0, mt - 1, w, 1);
  }
  if (mb > 0) {
    ctx.fillStyle = '#07111b'; ctx.fillRect(0, h - mb, w, mb);
    ctx.fillStyle = 'rgba(88,245,166,.22)'; ctx.fillRect(0, h - mb, w, 1);
  }
  const t = clock || '18:20:00';
  ctx.save();
  ctx.font = '600 11px ui-monospace, SFMono-Regular, Menlo, monospace';
  ctx.textBaseline = 'middle';
  ctx.fillStyle = 'rgba(255,255,255,.92)';
  ctx.fillText(cam.label || 'CAM', 10, 14);
  ctx.fillStyle = '#ff5a4e';
  ctx.beginPath(); ctx.arc(w - 58, 14, 4, 0, Math.PI * 2); ctx.fill();
  ctx.fillStyle = 'rgba(255,255,255,.86)';
  ctx.fillText('REC', w - 48, 14);
  ctx.fillStyle = 'rgba(255,255,255,.78)';
  ctx.fillText(t, w - 92, h - 14);
  ctx.fillStyle = 'rgba(255,255,255,.55)';
  ctx.font = '500 9px ui-monospace, SFMono-Regular, Menlo, monospace';
  ctx.fillText(sourceLabel || '公开素材 · 演示引用', 10, h - 14);
  ctx.restore();
}

export async function createRealFeeds(opts = {}) {
  const {
    layout,
    manifestUrl = 'data/real/cameras.json',
    getClock = () => '18:20:00',
    getT = () => 0,
    getPhase = () => 'baseline',
    phaseStart = () => 0,
  } = opts;

  let manifest = await loadJSON(manifestUrl);
  if (!manifest || !manifest.cameras) return null;
  manifest = normalizeManifest(manifest);

  const cams = (layout?.cameras || []).map((c) => c.id);
  loadJSON('data/real/events.json').then((d) => { if (d) state.eventData = d; }).catch(() => {});
  const state = {
    manifest,
    phase: getPhase(),
    phaseT0: phaseStart(),
    canvases: new Map(),
    videos: new Map(),
    pools: new Map(),
    metas: new Map(),
    dets: new Map(),
    detData: new Map(),
    eventData: null,
    lastDraw: 0,
    fps: 0,
    disposed: false,
    activeEvents: [],
  };

  // 截证据时的兜底：当前帧如果还没出画面（黑场/解码中），用同一素材的公开预览帧，
  // 不伪造画面，只避免报告里出现黑块。
  const FALLBACKS = {
    'cam-02': 'docs/shots/real-01-cam02-wide-fire.jpg',
    'cam-03': 'docs/shots/real-02-crowd-march.jpg',
    'cam-04': 'docs/shots/real-03-shield-line.jpg',
    'cam-05': 'docs/shots/real-04-square-smoke.jpg',
    'cam-06': 'docs/shots/real-02-crowd-march.jpg',
    'cam-07': 'docs/shots/real-02-crowd-march.jpg',
    'cam-08': 'docs/shots/real-02-crowd-march.jpg',
  };
  const fallbackImgs = new Map();
  // 证据预览兜底：与当前素材同源的公开帧（非生成图），供报告/证据卡在视频未出帧时使用
  const evidencePreviews = (window.__PARIS__ = window.__PARIS__ || {}).evidencePreviews = {};
  for (const [cam, path] of Object.entries(FALLBACKS)) {
    const im = new Image();
    im.onload = () => {
      try {
        const c = document.createElement('canvas'); c.width = 640; c.height = 360;
        const x = c.getContext('2d');
        x.drawImage(im, 0, 0, c.width, c.height);
        x.fillStyle = '#07111b'; x.fillRect(0, c.height - 38, c.width, 38);
        x.fillStyle = 'rgba(255,255,255,.8)'; x.font = '600 10px ui-monospace, Menlo, monospace';
        x.fillText(`${cam.toUpperCase()} · 真实素材证据预览`, 10, c.height - 14);
        evidencePreviews[cam] = c.toDataURL('image/jpeg', 0.9);
      } catch (e) { /* noop */ }
    };
    im.src = path;
  }

  // 每个相机一个 video + canvas；同一 source 允许复用 video 元素但各自时间独立（本演示 clip 短、无重时间）
  for (const cam of cams) {
    const cv = document.createElement('canvas');
    cv.width = 640; cv.height = 360;
    cv.className = 'real-feed-canvas';
    const v = makeVideo('');
    state.canvases.set(cam, cv);
    state.videos.set(cam, v);
    state.metas.set(cam, { cam, label: cam.toUpperCase() });
    const src = FALLBACKS[cam];
    if (src && !fallbackImgs.has(cam)) {
      const im = new Image();
      im.src = src;
      fallbackImgs.set(cam, im);
    }
  }

  function sourceFor(camCfg) {
    const src = manifest.sources?.[camCfg.source] || {};
    return { ...src, id: camCfg.source };
  }

  function camConfig(cam, phase = state.phase) {
    const c = manifest.cameras?.[cam];
    return c?.phases?.[phase] || c?.phases?.baseline || null;
  }

  async function setCamera(cam, phase = state.phase) {
    const cfg = camConfig(cam, phase);
    if (!cfg) return null;
    const src = sourceFor(cfg);
    const file = src.file || '';
    if (!file) return null;
    // 同一 source 共用一个解码器：8 路同源时避免 7 个 video 抢解码，且保证同刻一致
    let entry = state.pools.get(file);
    if (!entry) {
      entry = { file, video: makeVideo(file), start: Infinity, end: -Infinity, phase: null };
      state.pools.set(file, entry);
    }
    const v = entry.video;
    state.videos.set(cam, v);
    if (src.detections && !state.dets.has(cfg.source)) {
      const p = loadJSON(src.detections);
      state.dets.set(cfg.source, p);
      p.then((data) => { if (data) state.detData.set(cfg.source, data); }).catch(() => {});
    }
    const meta = state.metas.get(cam);
    meta.label = cfg.label || src.label || cam.toUpperCase();
    meta.crop = Array.isArray(cfg.crop) && cfg.crop.length === 4 ? cfg.crop : [0, 0, 1, 1];
    meta.mask = src.mask || cfg.mask || [0.03, 0.04];
    meta.source = cfg.source;
    meta.file = file;
    meta.start = num(cfg.start, 0);
    meta.end = num(cfg.end, src.duration || 0) || meta.start + 10;
    meta.countable = cfg.countable !== false;
    meta.phase = phase;
    if (entry.phase !== phase) {
      entry.phase = phase;
      entry.start = meta.start;
      entry.end = meta.end;
      const apply = () => {
        const p = v.play?.();
        const seek = () => { try { v.currentTime = entry.start + 0.02; } catch (e) { /* noop */ } };
        Promise.resolve(p).then(seek).catch(seek);
        setTimeout(seek, 100);
      };
      if (v.readyState >= 1) apply();
      else { v.addEventListener('loadeddata', apply, { once: true }); v.addEventListener('loadedmetadata', apply, { once: true }); }
    } else {
      entry.start = Math.min(entry.start, meta.start);
      entry.end = Math.max(entry.end, meta.end);
    }
    return { cfg, src, meta };
  }

  async function setPhase(phase, t0 = null) {
    if (!phase || phase === state.phase) {
      if (t0 != null) state.phaseT0 = t0;
      return;
    }
    state.phase = phase;
    state.phaseT0 = t0 != null ? t0 : getT();
    for (const e of state.pools.values()) e.phase = null;
    const jobs = [];
    for (const cam of cams) jobs.push(setCamera(cam, phase));
    await Promise.allSettled(jobs);
  }

  function eventBoxes(cam) {
    const t = getT();
    const out = [];
    for (const ev of manifest.events || []) {
      if (!(t >= num(ev.t0) && t <= num(ev.t1))) continue;
      if (ev.cams && !ev.cams.includes(cam)) continue;
      const box = ev.box || (ev.boxes && ev.boxes[cam]);
      if (!box) continue;
      out.push({ ...box, kind: ev.kind || 'risk', label: ev.label || ev.kind || 'RISK', conf: num(ev.conf, 0.8) });
    }
    return out;
  }

  function drawCamera(cam, now) {
    const cv = state.canvases.get(cam);
    const v = state.videos.get(cam);
    const meta = state.metas.get(cam);
    if (!cv || !v || !meta) return;
    const ctx = cv.getContext('2d');
    const w = cv.width, h = cv.height;
    ctx.save();
    ctx.fillStyle = '#08111a'; ctx.fillRect(0, 0, w, h);
    let drect = { x: 0, y: 0, w, h };
    if (v.readyState >= 2 && v.videoWidth) {
      const [cx, cy, cw, ch] = meta.crop;
      const sx = clamp(cx, 0, 1) * v.videoWidth;
      const sy = clamp(cy, 0, 1) * v.videoHeight;
      const sw = clamp(cw, 0.05, 1) * v.videoWidth;
      const sh = clamp(ch, 0.05, 1) * v.videoHeight;
      if (meta.contain) {
        const scale = Math.min(w / sw, h / sh);
        const dw = sw * scale, dh = sh * scale;
        drect = { x: (w - dw) / 2, y: (h - dh) / 2, w: dw, h: dh };
        ctx.fillStyle = '#07111b'; ctx.fillRect(0, 0, w, h);
        try { ctx.drawImage(v, sx, sy, sw, sh, drect.x, drect.y, drect.w, drect.h); } catch (e) { /* noop */ }
      } else {
        try { ctx.drawImage(v, sx, sy, sw, sh, 0, 0, w, h); } catch (e) { /* noop */ }
      }
    } else {
      ctx.fillStyle = '#0b1724'; ctx.fillRect(0, 0, w, h);
      ctx.fillStyle = 'rgba(255,255,255,.35)'; ctx.font = '12px ui-monospace'; ctx.fillText('素材载入中…', 16, h / 2);
    }

    // 检测框：从源片段归一化坐标裁到当前 crop 视口
    const srcId = meta.source;
    const det = state.detData.get(srcId);
    const frames = det?.frames || null;
    const frame = frames ? nearestFrame(frames, v.currentTime || meta.start) : null;
    const [cx, cy, cw, ch] = meta.crop;
    const boxes = [];
    for (const b of (frame?.boxes || [])) {
      const [x, y, bw, bh, conf, cls] = b;
      if (cls != null && cls !== 0) continue; // person
      let nx = (x - cx) / cw, ny = (y - cy) / ch, nw = bw / cw, nh = bh / ch;
      if (nx + nw < 0 || ny + nh < 0 || nx > 1 || ny > 1) continue;
      if (meta.contain) {
        nx = (drect.x + nx * drect.w) / w; ny = (drect.y + ny * drect.h) / h;
        nw = nw * drect.w / w; nh = nh * drect.h / h;
      }
      boxes.push({ x: nx, y: ny, w: nw, h: nh, conf, cls: 'person' });
    }
    for (const e of (det?.events || [])) {
      if (!(getT() >= num(e.t0) && getT() <= num(e.t1))) continue;
      boxes.push({ x: e.x, y: e.y, w: e.w, h: e.h, conf: e.conf, cls: e.kind || 'event', label: e.label });
    }
    for (const e of eventBoxes(cam)) boxes.push(e);

    for (const b of boxes) {
      const isEvent = b.cls && b.cls !== 'person';
      ctx.strokeStyle = isEvent ? '#ff4d3d' : 'rgba(88, 245, 166, .95)';
      ctx.lineWidth = isEvent ? 2 : 1.4;
      ctx.strokeRect(b.x * w, b.y * h, b.w * w, b.h * h);
      if (isEvent || (b.conf || 0) > 0.55) {
        const label = isEvent ? (b.label || b.cls).slice(0, 14) : `P ${(b.conf || 0).toFixed(2)}`;
        ctx.font = '600 9px ui-monospace, Menlo, monospace';
        const tw = ctx.measureText(label).width + 8;
        const ly = Math.max(2, b.y * h - 14);
        ctx.fillStyle = isEvent ? 'rgba(255,77,61,.92)' : 'rgba(20,32,42,.82)';
        ctx.fillRect(b.x * w, ly, tw, 13);
        ctx.fillStyle = '#fff';
        ctx.fillText(label, b.x * w + 4, ly + 10);
      }
    }

    // 人工校对事件标签（events.json）：只在当前 camera + clip + 时间区间内显示
    const evs = state.eventData?.events || [];
    const curT = v.currentTime || 0;
    let ey = 34;
    for (const ev of evs) {
      if (ev.camera && ev.camera !== cam) continue;
      if (ev.clip && ev.clip !== meta.source) continue;
      if (!(curT >= num(ev.t0) && curT <= num(ev.t1))) continue;
      const label = `${String(ev.kind || 'event').toUpperCase()} ${Number(ev.confidence ?? 0).toFixed(2)} · ${ev.label || ''}`;
      ctx.font = '600 10px ui-monospace, Menlo, monospace';
      const tw = Math.min(w - 20, ctx.measureText(label).width + 12);
      ctx.fillStyle = ev.verified === false ? 'rgba(237,111,33,.88)' : 'rgba(255,77,61,.9)';
      ctx.fillRect(10, ey, tw, 16);
      ctx.fillStyle = '#fff';
      ctx.fillText(label, 15, ey + 11);
      ctx.strokeStyle = ev.verified === false ? 'rgba(237,111,33,.9)' : 'rgba(255,77,61,.9)';
      ctx.setLineDash([5, 3]); ctx.lineWidth = 1.2;
      ctx.strokeRect(w * 0.16, h * 0.22, w * 0.42, h * 0.42);
      ctx.setLineDash([]);
      break;
    }

    // 轻微 CCTV 质感：暗角 + 扫描线
    const vg = ctx.createRadialGradient(w / 2, h / 2, h * .35, w / 2, h / 2, h * .85);
    vg.addColorStop(0, 'rgba(0,0,0,0)'); vg.addColorStop(1, 'rgba(0,0,0,.28)');
    ctx.fillStyle = vg; ctx.fillRect(0, 0, w, h);
    ctx.globalAlpha = .05; ctx.fillStyle = '#000';
    for (let y = 0; y < h; y += 4) ctx.fillRect(0, y, w, 1);
    ctx.globalAlpha = 1;
    drawCCTV(ctx, w, h, meta, getClock(), `${meta.label} · 真实素材`, meta.mask);
    ctx.restore();
    meta.boxes = boxes;
  }

  function update(dt = 0) {
    if (state.disposed) return;
    const now = performance.now();
    // 切换相位（由主循环传入 getPhase）
    const ph = getPhase?.();
    if (ph && ph !== state.phase) setPhase(ph, getT()).catch(() => {});
    // 画布 10fps 足够；video 本身 30fps
    if (now - state.lastDraw < 90) return;
    state.lastDraw = now;
    let total = 0;
    for (const cam of cams) {
      const meta = state.metas.get(cam);
      const v = state.videos.get(cam);
      if (v && meta && v.readyState >= 2) {
        const entry = state.pools.get(meta.file);
        if (entry) {
          if (entry.start > 0.3 && v.currentTime < 0.1) {
            if (!entry.retryAt || now - entry.retryAt > 2200) {
              entry.retryAt = now;
              try { v.currentTime = entry.start + 0.02; v.play?.().catch(() => {}); } catch (e) { /* noop */ }
            }
          } else if (v.currentTime > entry.end) {
            try { v.currentTime = entry.start + 0.02; } catch (e) { /* noop */ }
          }
        }
      }
      drawCamera(cam, now);
      total += (meta?.boxes || []).filter((b) => b.cls === 'person').length;
    }
    state.fps = Math.round(1000 / Math.max(90, now - (state._lastFps || now)));
    state._lastFps = now;
    state.lastTotal = total;
  }

  function getDetections(cam) {
    const meta = state.metas.get(cam);
    return (meta?.boxes || []).map((b) => ({
      x: b.x, y: b.y, w: b.w, h: b.h, conf: b.conf,
      label: b.cls === 'person' ? 'person' : (b.label || b.cls), cls: b.cls,
    }));
  }

  function getMetrics() {
    // 只统计 countable 相机；同源 crop 不重复计数
    const counts = [];
    const camStats = {};
    for (const cam of cams) {
      const meta = state.metas.get(cam);
      const boxes = (meta?.boxes || []);
      const persons = boxes.filter((b) => b.cls === 'person').length;
      const events = boxes.filter((b) => b.cls && b.cls !== 'person');
      camStats[cam] = { persons, events: events.length, countable: !!meta?.countable };
      if (meta?.countable) counts.push(persons);
    }
    const max = counts.length ? Math.max(...counts) : 0;
    // 遮挡/边缘截断校正：可见 person 框 × 系数，封顶 620；明确标为估算
    const est = max ? Math.round(clamp(max * 3.4, 20, 620)) : 0;
    const eventLabels = [];
    for (const cam of cams) {
      for (const b of (state.metas.get(cam)?.boxes || [])) {
        if (b.cls && b.cls !== 'person') eventLabels.push(b.label || b.cls);
      }
    }
    return {
      persons: est,
      visiblePersons: max,
      density: +(est / 4200).toFixed(2),
      risk: eventLabels.length ? 4 : (est > 120 ? 3 : est > 40 ? 2 : 1),
      running: eventLabels.filter((x) => /run|奔|逃/.test(x)).length,
      fallen: eventLabels.filter((x) => /fall|倒/.test(x)).length,
      throwing: eventLabels.filter((x) => /throw|投/.test(x)).length,
      police: eventLabels.filter((x) => /police|警/.test(x)).length,
      events: eventLabels.slice(0, 8),
      cameras: camStats,
      source: 'real',
      estimated: true,
    };
  }

  async function capture(cam) {
    const cv = state.canvases.get(cam);
    if (!cv) return '';
    const v = state.videos.get(cam);
    // 等视频真正出帧再截；跳段/切 phase 后立即截证据很容易抓到“素材载入中”
    if (v && v.readyState < 2) {
      await new Promise((resolve) => {
        let done = false;
        const finish = () => { if (done) return; done = true; try { v.removeEventListener('loadeddata', finish); } catch (e) {} resolve(); };
        try { v.addEventListener('loadeddata', finish, { once: true }); } catch (e) { finish(); }
        setTimeout(finish, 1800);
      });
    }
    // 如果相位起点还没 seek 到，先对位再截，避免抓到片段第 0 帧（可能是黑场）
    const meta = state.metas.get(cam);
    const entry = meta ? state.pools.get(meta.file) : null;
    if (entry && v && v.readyState >= 2 && entry.start > 0.3 && v.currentTime < entry.start - 0.2) {
      try { v.currentTime = entry.start + 0.02; } catch (e) { /* noop */ }
      await new Promise((r) => setTimeout(r, 160));
    }
    try { drawCamera(cam, performance.now()); } catch (e) { /* noop */ }
    const ctx = cv.getContext('2d');
    let luma = 255;
    try {
      const d = ctx.getImageData(0, 0, 64, 36).data;
      let sum = 0;
      for (let i = 0; i < d.length; i += 4) sum += (d[i] * 0.299 + d[i + 1] * 0.587 + d[i + 2] * 0.114);
      luma = sum / Math.max(1, d.length / 4);
    } catch (e) { /* noop */ }
    if (luma < 28) {
      const im = fallbackImgs.get(cam);
      if (im && im.complete && im.naturalWidth) {
        try {
          ctx.drawImage(im, 0, 0, cv.width, cv.height);
          // 公开预览帧底部自带 QA 小字，用 CCTV 底栏盖住，避免报告里像调试截图
          ctx.fillStyle = '#07111b'; ctx.fillRect(0, cv.height - 38, cv.width, 38);
          drawCCTV(ctx, cv.width, cv.height, meta, getClock(), `${meta.label} · 证据预览`, [0.04, 0.11]);
        } catch (e) { /* noop */ }
      }
    }
    try { return cv.toDataURL('image/jpeg', 0.9); } catch (e) { return ''; }
  }

  function getCanvas(cam) { return state.canvases.get(cam) || null; }

  function getDebug() {
    return cams.map((cam) => {
      const m = state.metas.get(cam), v = state.videos.get(cam);
      return { cam, start: m?.start, end: m?.end, poolStart: state.pools.get(m?.file)?.start, current: v ? +v.currentTime.toFixed(2) : null,
        ready: v?.readyState, paused: v?.paused, net: v?.networkState, file: (v?.currentSrc || '').split('/').pop(),
        srcAttr: v?.getAttribute('src'), dataFile: v?.dataset?.file, err: v?.error?.code, errMsg: v?.error?.message };
    });
  }

  function dispose() {
    state.disposed = true;
    for (const v of state.videos.values()) { try { v.pause(); v.src = ''; v.remove(); } catch (e) {} }
    state.videos.clear();
  }

  // 初始 phase 装配（不阻塞调用方太久；视频元数据异步）
  await Promise.allSettled(cams.map((cam) => setCamera(cam, state.phase)));

  return {
    setPhase,
    update,
    getCanvas,
    getDetections,
    getMetrics,
    capture,
    getDebug,
    dispose,
    manifest,
    cams,
    get fps() { return state.fps; },
    get activePhase() { return state.phase; },
  };
}
