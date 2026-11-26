/* ============================================================================
   mock.js — 其他模块未就绪时的兜底实现（ui-shell）
   · createMockScene  : 2.5D 白模城市 + 覆盖/盲区/重叠/路径/警力 + 投影相机
   · createMockFeeds  : 8 路程序化 CCTV 画面（人物/检测框/时间戳）
   · createMockAgent  : 与 story 节拍对齐的推演流（含高危证据/建议/预测）
   · createMockAudio  : 静音占位（真 audio.js 就绪后被替换）
   所有数值都是可控的假数据，界面统一标「推演数据」。
   ========================================================================== */

/* ------------------------------------------------------------------ 时间线 */
export const PHASES = [
  { id: 'baseline', name: '常态', short: '常态', dur: 50, persons: 60, peak: 0.2, risk: 0, threat: 1 },
  { id: 'gather',   name: '聚集', short: '聚集', dur: 90, persons: 186, peak: 1.8, risk: 1, threat: 2 },
  { id: 'tension',  name: '对峙', short: '对峙', dur: 90, persons: 264, peak: 2.4, risk: 3, threat: 3 },
  { id: 'clash',    name: '冲突', short: '冲突', dur: 90, persons: 318, peak: 2.9, risk: 5, threat: 4 },
  { id: 'disperse', name: '扩散', short: '扩散', dur: 90, persons: 232, peak: 1.9, risk: 2, threat: 3 },
  { id: 'resolve',  name: '收拢', short: '收拢', dur: 90, persons: 118, peak: 0.8, risk: 0, threat: 2 },
];
export const STORY_TOTAL = PHASES.reduce((s, p) => s + p.dur, 0); // 500s
export const STORY_START = 18 * 3600 + 20 * 60;                   // 18:20:00
const CLOCK_SPAN = 58 * 60;                                        // 18:20 → 19:18

export function phaseAt(t) {
  let acc = 0;
  for (let i = 0; i < PHASES.length; i++) {
    acc += PHASES[i].dur;
    if (t < acc) return { index: i, phase: PHASES[i], start: acc - PHASES[i].dur, local: t - (acc - PHASES[i].dur) };
  }
  const i = PHASES.length - 1;
  return { index: i, phase: PHASES[i], start: STORY_TOTAL - PHASES[i].dur, local: PHASES[i].dur };
}
export function clockAt(t) {
  const sec = STORY_START + Math.round((Math.max(0, Math.min(STORY_TOTAL, t)) / STORY_TOTAL) * CLOCK_SPAN);
  const h = Math.floor(sec / 3600) % 24, m = Math.floor((sec % 3600) / 60), s = sec % 60;
  const p = (n) => String(n).padStart(2, '0');
  return `${p(h)}:${p(m)}:${p(s)}`;
}

/* ------------------------------------------------------------------ 工具 */
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const lerp = (a, b, t) => a + (b - a) * t;
function rng(seed) {
  let s = seed >>> 0;
  return () => { s = (s * 1664525 + 1013904223) >>> 0; return s / 4294967296; };
}
function hash(str) { let h = 2166136261; for (let i = 0; i < str.length; i++) { h ^= str.charCodeAt(i); h = Math.imul(h, 16777619); } return h >>> 0; }

/* ==========================================================================
   mock scene · 2.5D 白模城市
   ========================================================================== */
export function createMockScene({ canvas, layout, city, getClock }) {
  const ctx = canvas.getContext('2d');
  const reduceMotion = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const cams = layout?.cameras || [];
  const blindSpots = layout?.blindSpots || city?.blindSpots || [];
  const zones = layout?.zones || [];
  const paths = layout?.paths || [];
  const police = layout?.police?.units || [];
  const storyZones = layout?.storyZones || {};
  const gatherC = storyZones.gatherCenter || [52, 0];
  const clashC = storyZones.clashCenter || [62, -16];

  const state = {
    phase: 0, phaseId: 'baseline', t: 0, speed: 1,
    layers: { coverage: true, blind: true, overlap: true, heat: false, prediction: true, police: false },
    active: null, hovered: null, barriers: [], units: [],
    dpr: 1, w: 0, h: 0,
  };

  const view = { cx: 0, cy: 0, scale: 1, rot: -0.2, k: 0.62 };
  let base = document.createElement('canvas');
  let baseCtx = base.getContext('2d');
  let overlapMask = null;
  let crowd = [];
  let metrics = {
    persons: 60, density: 0.2, risk: 0, coverage: { coveredPct: 86.4, overlapPct: 21.7, blindPct: 9.2 },
    zoneCounts: { gather: 0, clash: 0, exit: 0 },
  };
  let targets = { persons: 60, density: 0.2, risk: 0 };
  let last = performance.now();
  let disposed = false;
  let raf = 0;
  let captureHook = null;

  /* ------------------------------------------------------------ 投影 */
  function project(x, z, y = 0) {
    const c = Math.cos(view.rot), s = Math.sin(view.rot);
    const rx = x * c - z * s;
    const rz = x * s + z * c;
    return [view.cx + rx * view.scale, view.cy + rz * view.scale * view.k - y * view.scale];
  }
  function depth(x, z) { return x * Math.sin(view.rot) + z * Math.cos(view.rot); }
  function camDir(yaw) { const r = (yaw || 0) * Math.PI / 180; return [Math.sin(r), -Math.cos(r)]; }
  function groundPoly(poly) { return poly.map(([x, z]) => project(x, z)); }
  function polyPath(g, pts) { g.beginPath(); pts.forEach(([x, y], i) => (i ? g.lineTo(x, y) : g.moveTo(x, y))); g.closePath(); }

  /* ------------------------------------------------------------ 视图 */
  function computeView() {
    const w = canvas.clientWidth || 1200, h = canvas.clientHeight || 800;
    const span = 640; // 世界可视跨度（米）：广场 + 一圈街区
    const focus = layout?.meta?.focus || layout?.storyZones?.plazaCenter || [50, 0];
    view.cx = 0;
    view.cy = 0;
    view.scale = Math.min(w / (span * 0.96), h / (span * view.k + 150));
    // 让真实广场中心 (50,0) 落在画面中心
    const [ox, oy] = project(focus[0], focus[1], 0);
    view.cx = w * 0.5 - ox;
    view.cy = h * 0.52 - oy;
  }

  /* ------------------------------------------------------------ 底图 */
  function renderBase() {
    const dpr = Math.min(2, window.devicePixelRatio || 1);
    const w = canvas.clientWidth || 1200, h = canvas.clientHeight || 800;
    state.w = w; state.h = h; state.dpr = dpr;
    canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr);
    canvas.style.width = w + 'px'; canvas.style.height = h + 'px';
    computeView();
    base.width = canvas.width; base.height = canvas.height;
    const g = baseCtx;
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.clearRect(0, 0, w, h);

    // 地面
    g.fillStyle = '#ECEAE4';
    g.fillRect(0, 0, w, h);
    // 远景淡影
    const sky = g.createLinearGradient(0, 0, 0, h);
    sky.addColorStop(0, 'rgba(214,224,236,.55)');
    sky.addColorStop(.5, 'rgba(236,234,228,.1)');
    sky.addColorStop(1, 'rgba(222,214,200,.25)');
    g.fillStyle = sky; g.fillRect(0, 0, w, h);

    const areas = city?.areas || [];
    for (const a of areas) {
      const pts = groundPoly(a.poly || []);
      if (!pts.length) continue;
      polyPath(g, pts);
      if (a.kind === 'plaza') g.fillStyle = '#E4DACA';
      else if (a.kind === 'grass' || a.kind === 'park') g.fillStyle = '#D3DFC9';
      else if (a.kind === 'water') g.fillStyle = '#B6CEE2';
      else g.fillStyle = '#E2DFD7';
      g.fill();
      g.strokeStyle = 'rgba(120,108,92,.16)'; g.lineWidth = 1; g.stroke();
    }

    // 道路
    const roads = (city?.roads || []).slice().sort((a, b) => (a.width || 12) - (b.width || 12));
    for (const r of roads) {
      const pts = (r.line || []).map(([x, z]) => project(x, z));
      if (pts.length < 2) continue;
      g.beginPath(); pts.forEach(([x, y], i) => (i ? g.lineTo(x, y) : g.moveTo(x, y)));
      g.lineCap = 'round'; g.lineJoin = 'round';
      g.strokeStyle = r.kind === 'pedestrian' || r.kind === 'footway' ? '#DED9CF' : '#C9C9C6';
      g.lineWidth = Math.max(2, (r.width || 12) * view.scale);
      g.stroke();
    }
    for (const r of roads) {
      if (r.kind === 'footway' || r.kind === 'service') continue;
      const pts = (r.line || []).map(([x, z]) => project(x, z));
      if (pts.length < 2) continue;
      g.beginPath(); pts.forEach(([x, y], i) => (i ? g.lineTo(x, y) : g.moveTo(x, y)));
      g.strokeStyle = 'rgba(255,255,255,.55)';
      g.lineWidth = Math.max(.6, (r.width || 12) * view.scale * .035);
      g.setLineDash([view.scale * 5, view.scale * 6]);
      g.stroke(); g.setLineDash([]);
    }

    // 建筑
    const buildings = (city?.buildings || []).filter((b) => {
      const p = b.poly; if (!p || p.length < 3) return false;
      let minx = 1e9, maxx = -1e9, minz = 1e9, maxz = -1e9;
      for (const [x, z] of p) { minx = Math.min(minx, x); maxx = Math.max(maxx, x); minz = Math.min(minz, z); maxz = Math.max(maxz, z); }
      return maxx > -420 && minx < 420 && maxz > -420 && minz < 420;
    });
    buildings.sort((a, b) => {
      const ca = centroid(a.poly), cb = centroid(b.poly);
      return depth(ca[0], ca[1]) - depth(cb[0], cb[1]);
    });
    const light = [-0.62, -0.78];
    for (const b of buildings) {
      const pts0 = groundPoly(b.poly);
      if (pts0.length < 3) continue;
      const H = (b.height || 16) * view.scale;
      const idHash = hash(b.id || 'b');
      const tone = (idHash % 9) - 4;
      const roofCol = b.kind === 'modern' ? shade(184 + tone, 190 + tone, 197 + tone)
        : b.kind === 'glass' ? shade(160 + tone, 178 + tone, 196 + tone)
        : b.kind === 'church' ? shade(196 + tone, 186 + tone, 168 + tone)
        : shade(142 + tone, 148 + tone, 154 + tone);
      // 可见墙
      const poly = b.poly;
      for (let i = 0; i < poly.length; i++) {
        const a = poly[i], c = poly[(i + 1) % poly.length];
        const ex = c[0] - a[0], ez = c[1] - a[1];
        let nx = ez, nz = -ex;
        const len = Math.hypot(nx, nz) || 1; nx /= len; nz /= len;
        const facing = nx * Math.sin(view.rot) + nz * Math.cos(view.rot);
        if (facing <= 0.02) continue;
        const p1 = project(a[0], a[1]), p2 = project(c[0], c[1]);
        const lit = 0.78 + 0.28 * Math.max(0, nx * light[0] + nz * light[1]) + (b.hero ? .04 : 0);
        g.beginPath();
        g.moveTo(p1[0], p1[1]); g.lineTo(p2[0], p2[1]);
        g.lineTo(p2[0], p2[1] - H); g.lineTo(p1[0], p1[1] - H);
        g.closePath();
        g.fillStyle = shade(206 * lit, 197 * lit, 182 * lit);
        g.fill();
        // 立面层线（窗带暗示）
        if (H > 8 && b.hero) {
          g.strokeStyle = 'rgba(96,84,66,.10)';
          g.lineWidth = .6;
          for (let yl = 6; yl < H - 4; yl += 6 * view.scale) {
            g.beginPath(); g.moveTo(p1[0], p1[1] - yl); g.lineTo(p2[0], p2[1] - yl); g.stroke();
          }
        }
      }
      // 屋顶
      g.beginPath();
      pts0.forEach(([x, y], i) => (i ? g.lineTo(x, y - H) : g.moveTo(x, y - H)));
      g.closePath();
      g.fillStyle = roofCol; g.fill();
      g.strokeStyle = 'rgba(60,58,54,.18)'; g.lineWidth = .8; g.stroke();
      if (b.roof && b.roof > 1.5) {
        g.strokeStyle = 'rgba(255,255,255,.22)'; g.lineWidth = 1;
        g.beginPath(); pts0.forEach(([x, y], i) => (i ? g.lineTo(x, y - H - 1.5) : g.moveTo(x, y - H - 1.5))); g.stroke();
      }
    }

    // 树
    const treeR = Math.max(1.6, 3.1 * view.scale);
    for (const tr of (city?.trees || [])) {
      const [x, z, s = 1] = tr;
      if (x < -420 || x > 420 || z < -420 || z > 420) continue;
      const [px, py] = project(x, z);
      g.beginPath(); g.ellipse(px, py + treeR * .35, treeR * 1.02 * s, treeR * .5 * s, 0, 0, Math.PI * 2);
      g.fillStyle = 'rgba(40,50,34,.14)'; g.fill();
      g.beginPath(); g.arc(px, py - treeR * .2, treeR * .92 * s, 0, Math.PI * 2);
      g.fillStyle = '#7C9A67'; g.fill();
      g.beginPath(); g.arc(px - treeR * .22 * s, py - treeR * .42 * s, treeR * .6 * s, 0, Math.PI * 2);
      g.fillStyle = 'rgba(146,176,122,.85)'; g.fill();
    }

    // 纪念碑 + 水池
    const mon = layout?.pois?.monument || { x: -30, z: 0 };
    const [mx, my] = project(mon.x, mon.z);
    const rr = 15 * view.scale;
    g.beginPath(); g.arc(mx, my, rr, 0, Math.PI * 2); g.fillStyle = 'rgba(127,168,201,.55)'; g.fill();
    g.beginPath(); g.arc(mx, my, rr * .62, 0, Math.PI * 2); g.fillStyle = '#DCD3C3'; g.fill();
    g.beginPath(); g.arc(mx, my, 3.6 * view.scale, 0, Math.PI * 2); g.fillStyle = '#BDB3A2'; g.fill();
    g.fillStyle = '#E7DFD1'; g.fillRect(mx - 2.2 * view.scale, my - 22 * view.scale, 4.4 * view.scale, 22 * view.scale);
    g.fillStyle = '#CFC5B4';
    g.beginPath(); g.arc(mx, my - 22 * view.scale, 2.4 * view.scale, 0, Math.PI * 2); g.fill();

    // 广场中心十字铺装
    const [cx0, cy0] = project(0, 0);
    g.strokeStyle = 'rgba(255,255,255,.3)'; g.lineWidth = 1;
    g.beginPath(); g.arc(cx0, cy0, 92 * view.scale, 0, Math.PI * 2); g.stroke();

    buildOverlap();
  }

  function centroid(poly) {
    let x = 0, z = 0;
    for (const p of poly) { x += p[0]; z += p[1]; }
    return [x / poly.length, z / poly.length];
  }
  function shade(r, g, b) { return `rgb(${clamp(r, 0, 255) | 0},${clamp(g, 0, 255) | 0},${clamp(b, 0, 255) | 0})`; }

  /* 重叠覆盖体 + 覆盖审计：低分辨率栅格（每 6m 一格），几何求交 */
  let coverageStats = { coveredPct: 0, overlapPct: 0, blindPct: 0, areaM2: 0 };
  function buildOverlap() {
    const step = 6;
    const ptsAll = zones.flatMap((z) => z.poly || []);
    let minx = -260, maxx = 300, minz = -220, maxz = 240;
    if (ptsAll.length) {
      minx = 1e9; maxx = -1e9; minz = 1e9; maxz = -1e9;
      for (const [x, z] of ptsAll) { minx = Math.min(minx, x); maxx = Math.max(maxx, x); minz = Math.min(minz, z); maxz = Math.max(maxz, z); }
      const pad = 40;
      minx -= pad; maxx += pad; minz -= pad; maxz += pad;
    }
    const cols = Math.max(8, Math.ceil((maxx - minx) / step));
    const rows = Math.max(8, Math.ceil((maxz - minz) / step));
    const off = document.createElement('canvas');
    off.width = cols; off.height = rows;
    const og = off.getContext('2d');
    const img = og.createImageData(cols, rows);
    let covered = 0, overlap = 0, blind = 0;
    for (let r = 0; r < rows; r++) {
      for (let c = 0; c < cols; c++) {
        const x = minx + (c + .5) * step, z = minz + (r + .5) * step;
        let n = 0;
        for (const cam of cams) {
          const dx = x - cam.pos[0], dz = z - cam.pos[2];
          const dist = Math.hypot(dx, dz);
          if (dist > (cam.range || 55)) continue;
          const [fx, fz] = camDir(cam.yaw);
          const ang = Math.acos(clamp((dx * fx + dz * fz) / (dist || 1), -1, 1));
          const fovH = 2 * Math.atan(Math.tan(((cam.fovV || 48) * Math.PI / 180) / 2) * (cam.aspect || 1.7778));
          if (ang <= fovH / 2) { n++; if (n > 1) break; }
        }
        if (n >= 1) covered++;
        if (n >= 2) overlap++;
        if (n === 0) blind++;
        if (n > 1) { const i = (r * cols + c) * 4; img.data[i] = 92; img.data[i + 1] = 40; img.data[i + 2] = 210; img.data[i + 3] = 150; }
      }
    }
    const totalCells = cols * rows || 1;
    coverageStats = {
      coveredPct: +(covered / totalCells * 100).toFixed(1),
      overlapPct: +(overlap / totalCells * 100).toFixed(1),
      blindPct: +(blind / totalCells * 100).toFixed(1),
      areaM2: Math.round(cols * rows * step * step),
    };
    og.putImageData(img, 0, 0);
    overlapMask = { canvas: off, minx, minz, step, cols, rows };
  }

  /* ------------------------------------------------------------ 覆盖扇形 */
  function coveragePoly(cam) {
    const [x0, y0, z0] = cam.pos;
    const [fx, fz] = camDir(cam.yaw);
    const fovH = 2 * Math.atan(Math.tan(((cam.fovV || 48) * Math.PI / 180) / 2) * (cam.aspect || 1.7778));
    const half = fovH / 2;
    const base = Math.atan2(fz, fx);
    const range = cam.range || 55;
    const pts = [[x0, z0]];
    for (let i = 0; i <= 14; i++) {
      const a = base - half + (half * 2 * i) / 14;
      pts.push([x0 + Math.cos(a) * range, z0 + Math.sin(a) * range]);
    }
    return pts;
  }

  /* ------------------------------------------------------------ 人群 */
  function initCrowd() {
    const rand = rng(20261103);
    crowd = [];
    for (let i = 0; i < 330; i++) {
      const a = rand() * Math.PI * 2, r = 40 + rand() * 170;
      crowd.push({
        x: Math.cos(a) * r, z: Math.sin(a) * r * .8,
        vx: (rand() - .5) * 3, vz: (rand() - .5) * 3,
        tx: 0, tz: 0, phase: rand(), speed: .35 + rand() * .8,
        tone: rand(),
      });
    }
    retargetCrowd(0);
  }
  function retargetCrowd(phaseIdx, t = 0) {
    const rand = rng(1000 + phaseIdx * 37 + Math.floor(t / 8));
    for (const p of crowd) {
      let tx, tz;
      if (phaseIdx === 0) { tx = (rand() - .5) * 300; tz = (rand() - .5) * 220; }
      else if (phaseIdx === 1) { tx = gatherC[0] + (rand() - .5) * 52; tz = gatherC[1] + (rand() - .5) * 54; }
      else if (phaseIdx === 2) {
        const left = rand() < .5;
        tx = (left ? 40 : 70) + (rand() - .5) * 18; tz = -6 + (rand() - .5) * 22;
      } else if (phaseIdx === 3) {
        if (rand() < .22) { tx = 30 + rand() * 110; tz = -60 + rand() * 130; }
        else { tx = clashC[0] + (rand() - .5) * 34; tz = clashC[1] + (rand() - .5) * 30; }
      } else if (phaseIdx === 4) {
        const r = rand();
        if (r < .62) { tx = 260 + rand() * 90; tz = 6 + (rand() - .5) * 70; }
        else if (r < .85) { tx = -20 + (rand() - .5) * 30; tz = -150 - rand() * 60; }
        else { tx = 60 + (rand() - .5) * 40; tz = 200 + rand() * 80; }
      } else { tx = (rand() < .5 ? -20 : 40) + (rand() - .5) * 120; tz = (rand() - .5) * 150; }
      p.tx = tx; p.tz = tz;
    }
  }
  function updateCrowd(dt) {
    const speedUp = [1, .9, 1.1, 1.5, 2.2, .6][state.phase] || 1;
    for (const p of crowd) {
      const dx = p.tx - p.x, dz = p.tz - p.z;
      const d = Math.hypot(dx, dz) || 1;
      if (d > 2.5) {
        const v = (10 + p.speed * 14) * speedUp;
        p.x += (dx / d) * v * dt;
        p.z += (dz / d) * v * dt;
      } else {
        p.x += Math.sin(state.t * .7 + p.phase * 9) * 1.4 * dt;
        p.z += Math.cos(state.t * .6 + p.phase * 7) * 1.2 * dt;
      }
    }
  }

  /* ------------------------------------------------------------ 覆盖层 */
  function drawOverlays(g) {
    const w = state.w, h = state.h;
    g.save();

    // 覆盖
    if (state.layers.coverage) {
      for (const cam of cams) {
        const pts = groundPoly(coveragePoly(cam));
        polyPath(g, pts);
        g.fillStyle = hexA(cam.color || '#0A59F7', .085);
        g.fill();
        g.strokeStyle = hexA(cam.color || '#0A59F7', state.active === cam.id ? .8 : .42);
        g.lineWidth = state.active === cam.id ? 1.6 : 1;
        g.stroke();
      }
    }

    // 盲区
    if (state.layers.blind) {
      for (const b of blindSpots) {
        if (!b.poly) continue;
        const pts = groundPoly(b.poly);
        polyPath(g, pts);
        g.fillStyle = 'rgba(232,64,38,.07)';
        g.fill();
        g.save(); polyPath(g, pts); g.clip();
        g.strokeStyle = 'rgba(232,64,38,.34)'; g.lineWidth = 1;
        const bb = bbox(pts);
        const bh = bb[3] - bb[1], bw = bb[2] - bb[0];
        for (let d = bb[0] - bh; d < bb[2] + bh; d += 8) {
          g.beginPath(); g.moveTo(d, bb[1]); g.lineTo(d + bh, bb[3]); g.stroke();
        }
        g.restore();
        g.strokeStyle = 'rgba(232,64,38,.55)'; g.lineWidth = 1.2; polyPath(g, pts); g.stroke();
        const c = bbox(pts);
        if (b.name) {
          const label = `${b.id} ${b.name}`;
          g.font = '600 9px -apple-system,"PingFang SC",sans-serif';
          const tw = g.measureText(label).width + 10;
          g.fillStyle = 'rgba(255,255,255,.9)';
          roundRect(g, (c[0] + c[2]) / 2 - tw / 2, (c[1] + c[3]) / 2 - 8, tw, 15, 4); g.fill();
          g.fillStyle = '#B8341A'; g.textAlign = 'center'; g.textBaseline = 'middle';
          g.fillText(label, (c[0] + c[2]) / 2, (c[1] + c[3]) / 2 - .5);
        }
      }
    }

    // 重叠
    if (state.layers.overlap && overlapMask) {
      const m = overlapMask;
      const [ox, oy] = project(m.minx, m.minz);
      const [ex, ey] = project(m.minx + m.cols * m.step, m.minz + m.rows * m.step);
      g.save();
      g.globalAlpha = .5;
      g.imageSmoothingEnabled = true;
      g.drawImage(m.canvas, ox, oy, ex - ox, ey - oy);
      g.restore();
    }

    // 区域
    for (const z of zones) {
      if (!z.poly) continue;
      const pts = groundPoly(z.poly);
      polyPath(g, pts);
      const col = z.kind === 'clash' ? '#E84026' : z.kind === 'gather' ? '#7326FF' : z.kind === 'exit' ? '#64BB5C' : '#0A59F7';
      g.fillStyle = hexA(col, .06); g.fill();
      g.strokeStyle = hexA(col, .38); g.lineWidth = 1; g.setLineDash([4, 4]); g.stroke(); g.setLineDash([]);
      const c = bbox(pts);
      g.font = '600 8.5px -apple-system,"PingFang SC",sans-serif';
      g.fillStyle = hexA(col, .85); g.textAlign = 'center'; g.textBaseline = 'bottom';
      g.fillText(z.name, (c[0] + c[2]) / 2, c[1] - 3);
    }

    // 路径 + 预测
    if (state.layers.prediction) {
      const flow = (state.t * 26) % 24;
      for (const p of paths) {
        if (!p.points || p.points.length < 2) continue;
        const pts = p.points.map(([x, z]) => project(x, z));
        g.beginPath(); pts.forEach(([x, y], i) => (i ? g.lineTo(x, y) : g.moveTo(x, y)));
        g.strokeStyle = 'rgba(115,38,255,.42)'; g.lineWidth = 1.4; g.setLineDash([7, 6]);
        g.lineDashOffset = -flow; g.stroke(); g.setLineDash([]);
        const mid = pts[Math.floor(pts.length / 2)];
        const w0 = Math.round((p.weight || .2) * 100);
        g.font = '700 8.5px ui-monospace,Menlo,monospace';
        const t = `${w0}%`;
        const tw = g.measureText(t).width + 8;
        g.fillStyle = 'rgba(255,255,255,.92)'; roundRect(g, mid[0] - tw / 2, mid[1] - 8, tw, 14, 4); g.fill();
        g.fillStyle = '#5B21B6'; g.textAlign = 'center'; g.textBaseline = 'middle';
        g.fillText(t, mid[0], mid[1] - .5);
      }
    }

    // 警力
    if (state.layers.police) {
      for (const u of [...police, ...state.units]) {
        const [x, z] = u.id && u.x !== undefined ? [u.x, u.z] : [0, 0];
        const [px, py] = project(x, z);
        g.beginPath(); g.arc(px, py, 6, 0, Math.PI * 2);
        g.fillStyle = 'rgba(100,187,92,.18)'; g.fill();
        g.beginPath(); g.arc(px, py, 3.2, 0, Math.PI * 2);
        g.fillStyle = '#4C9E45'; g.fill(); g.strokeStyle = '#fff'; g.lineWidth = 1.4; g.stroke();
        g.font = '600 8px -apple-system,"PingFang SC",sans-serif';
        g.fillStyle = '#2E7D32'; g.textAlign = 'left'; g.textBaseline = 'middle';
        g.fillText(u.id, px + 6, py);
      }
    }

    // 人群
    const n = Math.round(lerp(18, crowd.length, 0.28 + (metrics.persons / 340) * .72));
    for (let i = 0; i < Math.min(n, crowd.length); i++) {
      const p = crowd[i];
      const [px, py] = project(p.x, p.z);
      if (px < -20 || px > w + 20 || py < -20 || py > h + 20) continue;
      g.beginPath(); g.arc(px, py, 2.2, 0, Math.PI * 2);
      g.fillStyle = p.tone > .82 ? 'rgba(237,111,33,.75)' : 'rgba(35,42,54,.52)';
      g.fill();
    }

    // 高危热点
    if (state.phase >= 2) {
      const [hx, hy] = project(clashC[0], clashC[1]);
      const pulse = (Math.sin(state.t * 2.2) + 1) / 2;
      g.beginPath(); g.arc(hx, hy, 16 + pulse * 10, 0, Math.PI * 2);
      g.strokeStyle = `rgba(232,64,38,${.34 - pulse * .18})`; g.lineWidth = 1.6; g.stroke();
      g.beginPath(); g.arc(hx, hy, 5, 0, Math.PI * 2);
      g.fillStyle = 'rgba(232,64,38,.8)'; g.fill();
    }

    // 相机安装点
    for (const cam of cams) {
      const [cx, cy] = project(cam.pos[0], cam.pos[2], cam.pos[1]);
      g.beginPath(); g.arc(cx, cy, state.active === cam.id ? 4.2 : 2.8, 0, Math.PI * 2);
      g.fillStyle = state.active === cam.id ? '#0A59F7' : 'rgba(255,255,255,.95)';
      g.fill();
      g.strokeStyle = cam.color || '#0A59F7'; g.lineWidth = 1.6; g.stroke();
    }
    g.restore();
  }

  function bbox(pts) {
    let x0 = 1e9, y0 = 1e9, x1 = -1e9, y1 = -1e9;
    for (const [x, y] of pts) { x0 = Math.min(x0, x); y0 = Math.min(y0, y); x1 = Math.max(x1, x); y1 = Math.max(y1, y); }
    return [x0, y0, x1, y1];
  }
  function roundRect(g, x, y, w, h, r) {
    g.beginPath();
    g.moveTo(x + r, y); g.arcTo(x + w, y, x + w, y + h, r); g.arcTo(x + w, y + h, x, y + h, r);
    g.arcTo(x, y + h, x, y, r); g.arcTo(x, y, x + w, y, r); g.closePath();
  }
  function hexA(hex, a) {
    const h = (hex || '#0A59F7').replace('#', '');
    const n = parseInt(h.length === 3 ? h.split('').map((c) => c + c).join('') : h, 16);
    return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`;
  }

  /* ------------------------------------------------------------ 指标 */
  function phaseTargets(idx) {
    const p = PHASES[idx] || PHASES[0];
    return { persons: p.persons, density: p.peak, risk: p.risk };
  }
  function setPhase(phaseOrIdx) {
    let idx = typeof phaseOrIdx === 'number' ? phaseOrIdx : PHASES.findIndex((p) => p.id === phaseOrIdx);
    if (idx < 0) idx = 0;
    state.phase = idx; state.phaseId = PHASES[idx].id;
    targets = phaseTargets(idx);
    retargetCrowd(idx, state.t);
  }

  /* ------------------------------------------------------------ 主循环 */
  function frame(now) {
    if (disposed) return;
    const dt = Math.min(.1, (now - last) / 1000); last = now;
    state.t += dt * state.speed;
    metrics.persons = lerp(metrics.persons, targets.persons, Math.min(1, dt * .55));
    metrics.density = lerp(metrics.density, targets.density, Math.min(1, dt * .45));
    metrics.risk = lerp(metrics.risk, targets.risk, Math.min(1, dt * .8));
    metrics.coverage.coveredPct = coverageStats.coveredPct + Math.sin(state.t * .05) * .2;
    metrics.coverage.overlapPct = coverageStats.overlapPct + Math.sin(state.t * .07 + 1) * .2;
    metrics.coverage.blindPct = coverageStats.blindPct + Math.sin(state.t * .04 + 2) * .1;
    const zc = { gather: 0, clash: 0, exit: 0 };
    for (const p of crowd) { if (p.x > 20 && p.x < 90 && Math.abs(p.z) < 30) zc.gather++; if (p.x > 40 && p.x < 84 && p.z > -32 && p.z < -2) zc.clash++; if (p.x > 96) zc.exit++; }
    metrics.zoneCounts = zc;
    if (!reduceMotion) updateCrowd(dt);

    const g = ctx;
    g.setTransform(1, 0, 0, 1, 0, 0);
    g.clearRect(0, 0, canvas.width, canvas.height);
    g.drawImage(base, 0, 0);
    g.setTransform(state.dpr, 0, 0, state.dpr, 0, 0);
    drawOverlays(g);
    raf = requestAnimationFrame(frame);
  }

  /* ------------------------------------------------------------ API */
  const api = {
    setPhase,
    setLayer(name, on) { state.layers[name] = !!on; },
    getLayers() { return { ...state.layers }; },
    focusCamera(id) { state.active = id; },
    setCrowdPreset(preset) { const i = PHASES.findIndex((p) => p.id === preset); if (i >= 0) { state.phase = i; targets = phaseTargets(i); retargetCrowd(i, state.t); } },
    setPrediction(pathsIn) { /* mock 已由 layout.paths 表达 */ },
    setUnits(units) { state.units = units || []; },
    setBarriers(list) { state.barriers = list || []; },
    setSpeed(x) { state.speed = x || 1; },
    getMetrics() {
      return {
        persons: Math.round(metrics.persons),
        density: +metrics.density.toFixed(2),
        risk: Math.round(metrics.risk),
        coverage: {
          coveredPct: +metrics.coverage.coveredPct.toFixed(1),
          overlapPct: +metrics.coverage.overlapPct.toFixed(1),
          blindPct: +metrics.coverage.blindPct.toFixed(1),
        },
        zoneCounts: metrics.zoneCounts,
        fps: 60,
      };
    },
    getProjectedCameras() {
      if (!state.w) return [];
      return cams.map((cam) => {
        const [x, y] = project(cam.pos[0], cam.pos[2], (cam.pos[1] || 6) * 1.35);
        const vis = x > 40 && x < state.w - 40 && y > 90 && y < state.h - 10;
        return { id: cam.id, label: cam.label, name: cam.name, zone: cam.zone, x, y, visible: vis, active: state.active === cam.id, priority: cam.priority || 2 };
      }).filter((c) => c.visible);
    },
    projectWorld(x, z) {
      const [px, py] = project(x, z);
      return { x: px / (state.w || 1), y: py / (state.h || 1) };
    },
    getHotspot() {
      const [x, y] = project(clashC[0], clashC[1]);
      return { x: x / (state.w || 1), y: y / (state.h || 1) };
    },
    capture(camId) {
      if (captureHook) { const d = captureHook(camId); if (d) return d; }
      return '';
    },
    setCaptureHook(fn) { captureHook = fn; },
    update(dt) { /* 主循环自带 */ },
    reset() { state.t = 0; metrics.persons = 60; setPhase(0); },
    resize() { renderBase(); },
    dispose() { disposed = true; cancelAnimationFrame(raf); },
  };

  let ro = null;
  if (window.ResizeObserver) {
    ro = new ResizeObserver(() => { if (!disposed) renderBase(); });
    ro.observe(canvas);
  } else {
    window.addEventListener('resize', () => renderBase());
  }
  initCrowd();
  renderBase();
  setPhase(0);
  raf = requestAnimationFrame(frame);
  return api;
}

/* ==========================================================================
   mock feeds · 8 路程序化 CCTV
   ========================================================================== */
export function createMockFeeds({ layout, metricsProvider, clockProvider }) {
  const cams = layout?.cameras || [];
  const feeds = new Map();
  const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const W = 640, H = 360;

  const profiles = {
    'cam-01': { horizon: 150, buildings: 0.9, crowd: 0.55, frame: 'left' },
    'cam-02': { horizon: 138, buildings: 0.6, crowd: 0.95, frame: 'center' },
    'cam-03': { horizon: 146, buildings: 0.8, crowd: 1.0, frame: 'right' },
    'cam-04': { horizon: 142, buildings: 0.7, crowd: 0.8, frame: 'center' },
    'cam-05': { horizon: 152, buildings: 0.95, crowd: 0.5, frame: 'left' },
    'cam-06': { horizon: 148, buildings: 0.6, crowd: 0.35, frame: 'right' },
    'cam-07': { horizon: 150, buildings: 0.85, crowd: 0.3, frame: 'center' },
    'cam-08': { horizon: 132, buildings: 0.4, crowd: 0.7, frame: 'bottom' },
  };

  function build(cam) {
    const canvas = document.getElementById(`feed-cam-${cam.id.replace('cam-', '')}`) ||
      document.getElementById(`feed-cam-${cam.id}`);
    if (!canvas) return null;
    canvas.width = W; canvas.height = H;
    const ctx = canvas.getContext('2d');
    const pf = profiles[cam.id] || profiles['cam-01'];
    const rand = rng(hash(cam.id));
    const people = [];
    for (let i = 0; i < 34; i++) people.push({
      x: rand() * W, y: pf.horizon + 20 + rand() * (H - pf.horizon - 40),
      vx: (rand() - .5) * 26, s: .5 + rand() * .8, tone: rand(), bob: rand() * 6,
    });
    const f = { cam, canvas, ctx, pf, people, boxes: [], shake: 0, rand, lastBox: 0 };
    feeds.set(cam.id, f);
    return f;
  }

  function ensure() { for (const cam of cams) if (!feeds.has(cam.id)) build(cam); }
  ensure();

  function drawSky(ctx, f) {
    const g = ctx.createLinearGradient(0, 0, 0, f.pf.horizon + 30);
    g.addColorStop(0, '#CBD9E8');
    g.addColorStop(.55, '#E3E9EF');
    g.addColorStop(1, '#F1E7D8');
    ctx.fillStyle = g; ctx.fillRect(0, 0, W, f.pf.horizon + 30);
  }

  function drawBuildings(ctx, f) {
    const r = f.rand;
    const base = f.pf.horizon;
    // 远端条带
    let x = -30;
    while (x < W + 30) {
      const w = 26 + r() * 54;
      const h = 54 + r() * 96 * f.pf.buildings;
      ctx.fillStyle = `rgba(${196 + r() * 18 | 0},${190 + r() * 16 | 0},${178 + r() * 14 | 0},${.55 + r() * .3})`;
      ctx.fillRect(x, base - h, w, h);
      // 窗
      ctx.fillStyle = 'rgba(92,86,74,.16)';
      for (let yy = base - h + 8; yy < base - 6; yy += 9) {
        for (let xx = x + 5; xx < x + w - 4; xx += 9) ctx.fillRect(xx, yy, 4, 4);
      }
      x += w + 3;
    }
    // 近端框景建筑
    const L = 100 + r() * 40, R = 90 + r() * 40;
    drawFacade(ctx, 0, base, L, H, '#CFC6B6', '#B9AE9C');
    drawFacade(ctx, W - R, base, R, H, '#D3CABB', '#BCB1A0');
  }

  function drawFacade(ctx, x, top, w, h, c1, c2) {
    const g = ctx.createLinearGradient(x, top, x + w, h);
    g.addColorStop(0, c1); g.addColorStop(1, c2);
    ctx.fillStyle = g; ctx.fillRect(x, top, w, h - top);
    ctx.strokeStyle = 'rgba(70,62,52,.18)'; ctx.lineWidth = 1;
    for (let y = top + 16; y < h; y += 26) { ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(x + w, y); ctx.stroke(); }
    ctx.fillStyle = 'rgba(70,62,52,.12)';
    for (let y = top + 22; y < h - 12; y += 26) {
      for (let xx = x + 10; xx < x + w - 8; xx += 18) ctx.fillRect(xx, y, 9, 13);
    }
  }

  function drawGround(ctx, f) {
    const y0 = f.pf.horizon;
    const g = ctx.createLinearGradient(0, y0, 0, H);
    g.addColorStop(0, '#D5CFC2');
    g.addColorStop(.5, '#DCD6CA');
    g.addColorStop(1, '#CFC7B8');
    ctx.fillStyle = g;
    ctx.fillRect(0, y0, W, H - y0);
    // 铺装透视
    ctx.strokeStyle = 'rgba(120,110,94,.14)'; ctx.lineWidth = 1;
    const vx = W * .5 + (f.cam.id === 'cam-03' ? 90 : f.cam.id === 'cam-07' ? -80 : 0);
    for (let i = -8; i <= 8; i++) {
      ctx.beginPath(); ctx.moveTo(vx + i * 12, y0 + 4); ctx.lineTo(vx + i * 90, H); ctx.stroke();
    }
    for (let i = 1; i < 9; i++) {
      const yy = y0 + Math.pow(i / 9, 1.8) * (H - y0);
      ctx.beginPath(); ctx.moveTo(0, yy); ctx.lineTo(W, yy); ctx.stroke();
    }
    // 远景人群带
    ctx.fillStyle = 'rgba(52,56,64,.16)';
    for (let i = 0; i < 40; i++) {
      const xx = (i * 37 + 13) % W;
      const yy = y0 + 8 + ((i * 53) % 22);
      ctx.fillRect(xx, yy, 2, 5);
    }
  }

  function drawPerson(ctx, x, y, s, tone, walk) {
    const h = 22 * s, w = 7 * s;
    const coat = tone > .82 ? '#2F4A6B' : tone > .62 ? '#3A3B3C' : tone > .38 ? '#5A4438' : '#454B52';
    // 影子
    ctx.beginPath(); ctx.ellipse(x, y + 1, w * .8, 1.8 * s, 0, 0, Math.PI * 2);
    ctx.fillStyle = 'rgba(30,28,24,.22)'; ctx.fill();
    // 腿
    const swing = Math.sin(walk) * 2.1 * s;
    ctx.strokeStyle = '#2C2F35'; ctx.lineWidth = 1.7 * s; ctx.lineCap = 'round';
    ctx.beginPath(); ctx.moveTo(x - 1, y - h * .28); ctx.lineTo(x - 1.4 + swing, y); ctx.stroke();
    ctx.beginPath(); ctx.moveTo(x + 1, y - h * .28); ctx.lineTo(x + 1.4 - swing, y); ctx.stroke();
    // 身体
    ctx.beginPath();
    ctx.moveTo(x - w * .5, y - h * .3);
    ctx.quadraticCurveTo(x - w * .55, y - h * .78, x, y - h * .8);
    ctx.quadraticCurveTo(x + w * .55, y - h * .78, x + w * .5, y - h * .3);
    ctx.closePath();
    ctx.fillStyle = coat; ctx.fill();
    // 头
    ctx.beginPath(); ctx.arc(x, y - h * .88, 2.5 * s, 0, Math.PI * 2);
    ctx.fillStyle = tone > .86 ? '#2A3240' : '#C9B49E'; ctx.fill();
    if (tone > .9) { ctx.fillStyle = '#22303F'; ctx.beginPath(); ctx.arc(x, y - h * .9, 2.6 * s, Math.PI, 0); ctx.fill(); }
  }

  function drawFrame(f, now) {
    const ctx = f.ctx;
    const t = now / 1000;
    const m = metricsProvider ? metricsProvider() : { persons: 120, density: 1, risk: 0 };
    const phase = m.persons > 280 ? 4 : m.persons > 200 ? 3 : m.persons > 140 ? 2 : m.persons > 80 ? 1 : 0;
    ctx.save();
    if (!reduce) { f.shake = Math.sin(t * 8 + f.cam.fovV) * .25; ctx.translate(f.shake, 0); }
    drawSky(ctx, f);
    drawBuildings(ctx, f);
    drawGround(ctx, f);

    const n = Math.round(6 + (m.persons / 330) * 30 * f.pf.crowd);
    for (let i = 0; i < n; i++) {
      const p = f.people[i % f.people.length];
      if (!reduce) {
        p.x += p.vx * .016 * (1 + phase * .12);
        if (p.x < -20) p.x = W + 20;
        if (p.x > W + 20) p.x = -20;
      }
      drawPerson(ctx, p.x, p.y, p.s * (f.cam.id === 'cam-08' ? 1.25 : 1), p.tone, t * 5 + p.bob);
    }

    // 检测框
    f.boxes = [];
    const picks = Math.min(5, n);
    for (let i = 0; i < picks; i++) {
      const p = f.people[(i * 5 + 2) % f.people.length];
      const s = p.s * (f.cam.id === 'cam-08' ? 1.25 : 1);
      const bw = 16 * s, bh = 30 * s;
      const hot = phase >= 3 && i === 0 && (f.cam.id === 'cam-03' || f.cam.id === 'cam-02');
      const kind = hot ? (phase >= 4 ? 'fall' : 'throw') : 'person';
      const conf = hot ? (phase >= 4 ? .76 : .81) : .86 + ((i * 7) % 12) / 100;
      const box = { x: p.x - bw / 2, y: p.y - bh, w: bw, h: bh };
      f.boxes.push({ kind, conf: +conf.toFixed(2), box: [box.x / W, box.y / H, box.w / W, box.h / H], label: kind === 'person' ? `person ${conf.toFixed(2)}` : `${kind} ${conf.toFixed(2)}` });
      const col = hot ? '#FF5A3C' : 'rgba(120,235,255,.92)';
      ctx.strokeStyle = col; ctx.lineWidth = hot ? 2 : 1.2;
      ctx.strokeRect(box.x, box.y, box.w, box.h);
      const label = kind === 'person' ? `person ${conf.toFixed(2)}` : `${kind} ${conf.toFixed(2)}`;
      ctx.font = '600 9px ui-monospace,Menlo,monospace';
      const tw = ctx.measureText(label).width + 6;
      ctx.fillStyle = hot ? '#FF5A3C' : 'rgba(12,32,44,.72)';
      ctx.fillRect(box.x, box.y - 11, tw, 11);
      ctx.fillStyle = hot ? '#fff' : '#9FEDFF';
      ctx.textAlign = 'left'; ctx.textBaseline = 'middle';
      ctx.fillText(label, box.x + 3, box.y - 5.5);
    }
    if (n > 3) {
      const cx = W * .5, cy = f.pf.horizon + 46, bw = 150, bh = 66;
      ctx.strokeStyle = 'rgba(255,255,255,.55)'; ctx.lineWidth = 1.2; ctx.setLineDash([4, 4]);
      ctx.strokeRect(cx - bw / 2, cy - bh / 2, bw, bh); ctx.setLineDash([]);
      ctx.font = '600 9px ui-monospace,Menlo,monospace';
      ctx.fillStyle = 'rgba(255,255,255,.8)'; ctx.textAlign = 'left';
      ctx.fillText(`crowd ${Math.round(m.persons * .35)}`, cx - bw / 2, cy - bh / 2 - 4);
    }

    // 黄昏调色 + 暗角
    ctx.fillStyle = 'rgba(255,186,120,.07)'; ctx.fillRect(0, 0, W, H);
    const vg = ctx.createRadialGradient(W / 2, H / 2, H * .28, W / 2, H / 2, H * .95);
    vg.addColorStop(0, 'rgba(20,16,10,0)'); vg.addColorStop(1, 'rgba(20,16,10,.34)');
    ctx.fillStyle = vg; ctx.fillRect(0, 0, W, H);
    // 噪点
    if (!reduce) {
      ctx.fillStyle = 'rgba(255,255,255,.05)';
      for (let i = 0; i < 26; i++) ctx.fillRect((Math.random() * W) | 0, (Math.random() * H) | 0, 1, 1);
    }

    // HUD
    const clock = clockProvider ? clockProvider() : '18:20:00';
    ctx.textAlign = 'left'; ctx.textBaseline = 'alphabetic';
    ctx.font = '600 10px ui-monospace,Menlo,monospace';
    ctx.fillStyle = 'rgba(255,255,255,.92)';
    ctx.fillText(f.cam.label, 10, 18);
    ctx.font = '500 9px ui-monospace,Menlo,monospace';
    ctx.fillStyle = 'rgba(255,255,255,.7)';
    ctx.fillText(f.cam.name, 10, 31);
    ctx.textAlign = 'right';
    ctx.fillStyle = 'rgba(255,255,255,.85)';
    ctx.fillText('EDGE YOLOX-S', W - 10, 18);
    ctx.fillStyle = 'rgba(255,255,255,.55)';
    ctx.fillText('640×360 · 8fps', W - 10, 31);
    // REC
    ctx.beginPath(); ctx.arc(W - 22, H - 16, 3, 0, Math.PI * 2); ctx.fillStyle = '#FF5A3C'; ctx.fill();
    ctx.textAlign = 'right'; ctx.fillStyle = 'rgba(255,255,255,.9)';
    ctx.fillText('REC', W - 30, H - 12);
    ctx.textAlign = 'left';
    ctx.fillStyle = 'rgba(255,255,255,.92)';
    ctx.fillText(`2026-11-03 ${clock}`, 10, H - 12);
    ctx.restore();
  }

  let now = 0;
  function update(dt) {
    now += dt * 1000;
    for (const f of feeds.values()) {
      // 8 路错帧：每路 4 帧刷新一次
      if (Math.floor(now / 60) % 2 === (hash(f.cam.id) % 2)) drawFrame(f, now);
    }
  }
  // 先画一帧保证证据截图有内容
  for (const f of feeds.values()) drawFrame(f, 0);

  return {
    renderCamera(id) { const f = feeds.get(id); if (f) drawFrame(f, now); },
    getCanvas(id) { return feeds.get(id)?.canvas || null; },
    getDetections(id) { return feeds.get(id)?.boxes || []; },
    setSelected(id) { for (const [k, f] of feeds) f.canvas.style.outline = k === id ? '' : ''; },
    update,
    dispose() { feeds.clear(); },
  };
}

/* ==========================================================================
   mock agent · 节拍推演
   ========================================================================== */
export function createMockAgent({ layout, story, getMetrics, getDetections, capture, audio, ui, scene }) {
  const cams = layout?.cameras || [];
  const listeners = {};
  const emitted = new Set();
  let t = 0, playing = false, speed = 1, started = false;
  let last = performance.now();
  let raf = 0;
  let disposed = false;
  const state = { t: 0, level: 1, phaseIndex: 0, playing: false, speed: 1, clock: clockAt(0) };
  let commandBusy = false;
  let pending = [];

  const ev = (k, d) => { (listeners[k] || []).forEach((cb) => { try { cb(d); } catch (e) { console.warn('[mock agent]', k, e); } }); };

  const metrics = () => (getMetrics ? getMetrics() : { persons: 60, density: .2, risk: 0, coverage: { coveredPct: 86, overlapPct: 21, blindPct: 9 } });
  const camById = (id) => cams.find((c) => c.id === id) || cams[0] || { id: 'cam-01', label: 'CAM-01', name: '—' };
  const msg = (o) => ({ time: o.time || clockAt(o.t || t), ...o });

  const BEATS = [
    { t: 2, type: 'ambience', amb: 'baseline' },
    { t: 3, type: 'message', source: 'edge', cam: 'cam-01',
      text: () => `8 路视频接入完成，边缘推理已启动；基线在场 <b>${metrics().persons}</b> 人，广场均值 ${metrics().density} 人/㎡。` },
    { t: 8, type: 'message', source: 'center', cam: null,
      text: () => '覆盖审计完成：可视覆盖 <span class="hl">86.4%</span>，重叠 21.7%，盲区 9.2%（6 处）。B-01 雕像基座背侧与 B-04 地铁楼梯井建议优先补盲。' },
    { t: 14, type: 'message', source: 'edge', cam: 'cam-08',
      text: () => '地铁 B 口通行量 214 人/5min，低于预警阈值；楼梯井视野受限，已标记盲区 B-04。' },
    { t: 22, type: 'tts', id: 'brief', text: '巴黎共和国广场，八路视频接入完成。边缘分析已启动，中心智能体在线。' },

    { t: 58, type: 'alert', level: 2, name: '异常聚集', trend: '密度 +64% / 5min · 持续 94s', severity: 'warn' },
    { t: 59, type: 'ambience', amb: 'protest' },
    { t: 60, type: 'sfx', sfx: 'command', volume: 0.5 },
    { t: 60, type: 'message', source: 'edge', cam: 'cam-03', severity: 'warn',
      text: () => `CAM-03 东侧集结区人群密度 <b>1.8 人/㎡</b>（+64% / 5min），持续 94s，触发「异常聚集」软告警。` },
    { t: 66, type: 'message', source: 'center', cam: null,
      text: () => '跨 CAM-02/03/08 关联：东侧 3 分钟新增 118 人，识别旗帜 4 面，移动方向指向广场中心。行为判定「聚集」<b>0.83</b>，建议先广播、再前置观察警力。' },
    { t: 70, type: 'recommendation', prio: 1, action: '广播疏导 · 东侧集结区', basis: 'CAM-03 · 聚集 0.83 · 密度 1.8/㎡', risk: '可能引起短时反向移动', eta: '1′' },
    { t: 76, type: 'recommendation', prio: 2, action: '前置观察警力 · 东口 50m', basis: 'CAM-02/04 · 人流朝向共和国大道', risk: '过早显性布警可能激化', eta: '3′' },
    { t: 84, type: 'prediction', text: '预测｜未来 10 分钟 62% 人流沿伏尔泰大道向东溢出，23% 回流地铁 B 口，15% 向南侧公交站。',
      rows: [{ k: '伏尔泰大道 东', p: .62, eta: '4′' }, { k: '地铁 B 口 北', p: .23, eta: '7′' }, { k: '巴士底 南', p: .15, eta: '9′' }] },
    { t: 90, type: 'tts', id: 'gather', text: '注意，广场东侧出现异常聚集，人群密度持续上升，请值班员关注。' },

    { t: 146, type: 'alert', level: 3, name: '两群对峙', trend: '间距 8m · 速度 1.6m/s · 投掷动作', severity: 'warn' },
    { t: 147, type: 'sfx', sfx: 'command', volume: 0.5 },
    { t: 150, type: 'sfx', sfx: 'pahorn', volume: 0.6 },
    { t: 158, type: 'tts', id: 'fr_warn_disperse', text: 'Reculez ! Dispersion immédiate ! On vous demande de quitter la place !' },
    { t: 148, type: 'message', source: 'edge', cam: 'cam-03', severity: 'warn',
      text: () => '检测到推搡动作（行为模型 <b>0.71</b>）；两簇人群间距 <b>8m</b>，相向速度 1.6m/s，已连续 22s。' },
    { t: 154, type: 'message', source: 'center', cam: null, severity: 'warn',
      text: () => '跨 CAM-03/04/08 关联：两簇相向移动，最近间距 8m。行为模型给出「对峙」<span class="hl-warn">0.72</span>。建议先广播、再前置隔离，不建议立即冲入。' },
    { t: 160, type: 'evidence', cam: 'cam-03', kind: '投掷动作', conf: .81,
      text: 'CAM-03 捕捉到疑似投掷动作，右臂后摆 + 物体离手，连续 6 帧。' },
    { t: 166, type: 'recommendation', prio: 1, action: '前置隔离带 · 东口 30m', basis: 'CAM-03/04 · 对峙 0.72 · 间距 8m', risk: '可能激化推搡', eta: '2′' },
    { t: 172, type: 'recommendation', prio: 1, action: '取证组跟进 · 锁定 3 名目标', basis: '边缘检测 person 0.92 ×3', risk: '人群遮挡造成跟丢', eta: '4′' },
    { t: 176, type: 'recommendation', prio: 2, action: '移动布控球 · 补盲 B-02', basis: 'B-02 莫里斯柱背侧 170㎡', risk: '布设期间仍有盲区', eta: '6′' },
    { t: 182, type: 'tts', id: 'tension', text: '警告，东侧人群出现对峙，检测到推搡与投掷动作，风险等级提升至三级。' },

    { t: 232, type: 'alert', level: 4, name: '冲突爆发', trend: '投掷物 · 烟雾 · 1 人倒地', severity: 'bad' },
    { t: 233, type: 'ambience', amb: 'riot' },
    { t: 234, type: 'sfx', sfx: 'glass', volume: 0.7 },
    { t: 238, type: 'sfx', sfx: 'trash', volume: 0.55 },
    { t: 244, type: 'sfx', sfx: 'siren', volume: 0.5 },
    { t: 252, type: 'tts', id: 'fr_order_projectiles', text: 'Lâchez les projectiles ! Reculez, ou nous avançons !' },
    { t: 260, type: 'sfx', sfx: 'flashbang', volume: 0.65 },
    { t: 262, type: 'tts', id: 'fr_gas_warning', text: 'Attention, gaz lacrymogène ! Protégez-vous et reculez !' },
    { t: 268, type: 'sfx', sfx: 'bottle', volume: 0.6 },
    { t: 234, type: 'message', source: 'edge', cam: 'cam-03', severity: 'high',
      text: () => '检测到疑似打击动作（<b>0.84</b>）与烟雾；画面右侧 1 人倒地（fall <span class="hl-bad">0.76</span>），持续 3.2s。' },
    { t: 238, type: 'evidence', cam: 'cam-03', kind: '人员倒地', conf: .76,
      text: 'CAM-03 右侧人行道 1 人倒地，周边 2 人俯身，疑似施救。' },
    { t: 243, type: 'message', source: 'center', cam: null, severity: 'high',
      text: () => '冲突爆发。CAM-03 拍到投掷物，CAM-04 视角出现烟雾；盲区 B-02 有 2 人绕行，疑似迂回。建议医疗 + 抓捕组前置，同步封闭地铁 B 口。' },
    { t: 248, type: 'recommendation', prio: 1, action: 'SAMU 急救 · 东侧人行道', basis: 'cam-03 · fall 0.76 · 倒地 3.2s', risk: '人群推挤影响进场', eta: '3′' },
    { t: 252, type: 'recommendation', prio: 1, action: '封闭地铁 B 口 · 单向限流', basis: 'cam-08 · 通行 214/5min', risk: '出口拥堵外溢', eta: '2′' },
    { t: 256, type: 'recommendation', prio: 2, action: '抓捕组 · 锁定 3 名目标', basis: '跨镜关联 0.72', risk: '识别误差', eta: '5′' },
    { t: 262, type: 'prediction', text: '预测｜冲突后 5 分钟东侧疏散通道密度将达 3.1 人/㎡，建议提前打开 Z3 东侧通道。',
      rows: [{ k: 'Z3 疏散通道', p: .78, eta: '5′' }, { k: '地铁 B 口', p: .42, eta: '6′' }] },
    { t: 270, type: 'tts', id: 'clash', text: '紧急，冲突已经发生，有一人倒地。建议立即调度医疗与处置组，封闭地铁 B 口。' },

    { t: 322, type: 'alert', level: 3, name: '人群外溢', trend: '东 62% / 北 23% / 南 15%', severity: 'warn' },
    { t: 323, type: 'ambience', amb: 'protest' },
    { t: 330, type: 'tts', id: 'fr_evacuate_metro', text: 'Évacuation en cours ! Dirigez-vous vers les sorties, ne courez pas ! La station Bastille est fermée !' },
    { t: 326, type: 'message', source: 'center', cam: null,
      text: () => `人群分裂：东 <b>62%</b> / 北 23% / 南 15%。东口 4 分钟内将达 <b>3.1 人/㎡</b>，预测溢出至共和国大道。` },
    { t: 332, type: 'recommendation', prio: 1, action: '调度最近警力 · U-07', basis: 'CAM-03 · 溢出 62% · ETA 180s', risk: '警力不足需二次调度', eta: '3′' },
    { t: 340, type: 'recommendation', prio: 2, action: '打开东侧疏散通道 Z3', basis: 'cam-04 · 东口密度 3.1/㎡', risk: '分流不均', eta: '1′' },
    { t: 346, type: 'tts', id: 'disperse', text: '人群正在向东侧和北侧移动，预测十分钟内将溢出至共和国大道，请前置隔离。' },

    { t: 414, type: 'alert', level: 2, name: '事态收拢', trend: '2 人受伤 · 3 人被带离', severity: 'ok' },
    { t: 415, type: 'ambience', amb: 'baseline' },
    { t: 418, type: 'message', source: 'center', cam: null,
      text: () => '现场事态受控。伤者 2 名已送医，3 名人员被带离；东口密度回落至 0.9 人/㎡。' },
    { t: 424, type: 'recommendation', prio: 3, action: '生成复盘报告 · 含证据链', basis: '全程 8 路 · 事件 12 条', risk: '证据需人工复核', eta: '2′' },
    { t: 430, type: 'tts', id: 'resolve', text: '现场事态已受控，两名伤者已送医，三名人员被带离。正在生成复盘报告。' },
    { t: 438, type: 'report', text: '复盘报告已生成：含 6 段事件时间线、12 条证据帧、处置评估与补盲建议（B-02 / B-04）。' },
    { t: 438, type: 'sfx', sfx: 'command', volume: 0.55 },
    { t: 439, type: 'tts', id: 'report', text: '复盘报告已生成，包含证据链、处置评估与补盲建议。' },
  ];

  function speak(id, text) {
    ev('tts', { id, text });
  }

  function emit(beat, live = true) {
    const time = clockAt(beat.t);
    switch (beat.type) {
      case 'message': {
        const cp = camById(beat.cam);
        const m = msg({
          t: beat.t, time, source: beat.source === 'edge' ? 'edge' : 'center',
          cam: beat.cam ? cp.label : null, camera: beat.cam,
          conf: beat.source === 'edge' ? .9 + (beat.t % 7) / 100 : .72 + (beat.t % 11) / 100,
          text: typeof beat.text === 'function' ? beat.text() : beat.text,
          severity: beat.severity || null,
        });
        ev('message', m);
        break;
      }
      case 'alert':
        state.level = beat.level;
        ev('alert', { level: beat.level, name: beat.name, trend: beat.trend, severity: beat.severity });
        break;
      case 'evidence': {
        const img = capture ? capture(beat.cam) : '';
        const dets = getDetections ? getDetections(beat.cam) : [];
        const hot = dets.find((d) => d.kind !== 'person') || dets[0] || null;
        const e = {
          id: 'ev-' + beat.t, camera: beat.cam, camLabel: camById(beat.cam).label,
          time, kind: beat.kind, conf: beat.conf, image: img,
          box: hot ? hot.box : [.58, .34, .16, .3],
          detections: dets, note: beat.text,
        };
        ev('evidence', e);
        break;
      }
      case 'recommendation':
        ev('recommendation', { ...beat, time, id: 'r' + beat.t });
        break;
      case 'prediction':
        ev('prediction', { text: beat.text, rows: beat.rows, time });
        break;
      case 'tts':
        speak(beat.id, beat.text);
        break;
      case 'report':
        ev('report', { text: beat.text, time });
        break;
      case 'action':
        if (beat.action?.type === 'focus' && scene?.focusCamera) scene.focusCamera(beat.action.cam);
        break;
      case 'ambience':
        try { audio?.setAmbience?.(beat.amb); } catch (e) { /* noop */ }
        break;
      case 'sfx':
        try { audio?.playSfx?.(beat.sfx, { volume: beat.volume }); } catch (e) { /* noop */ }
        break;
      default: break;
    }
  }

  function flush() {
    for (const b of BEATS) {
      const key = b.t + ':' + b.type;
      if (!emitted.has(key) && b.t <= t) { emitted.add(key); emit(b); }
    }
    state.t = t;
    state.clock = clockAt(t);
    const ph = phaseAt(t);
    state.phaseIndex = ph.index;
    try { scene?.setPhase?.(ph.phase.id); } catch (e) { /* noop */ }
  }

  function tick(dt) {
    if (!playing || disposed) return;
    const nd = Math.min(.5, dt * speed);
    t += nd;
    if (t > STORY_TOTAL) { t = STORY_TOTAL; playing = false; }
    flush();
  }

  function loop(now) {
    if (disposed) return;
    const dt = Math.min(.1, (now - last) / 1000); last = now;
    tick(dt);
    raf = requestAnimationFrame(loop);
  }

  /* 指令解析 */
  const COMMAND_REPLIES = [
    { re: /调取|调阅|打开|看看|cam-?0?(\d)/i, handle(text, m) {
      const num = (text.match(/cam-?0?(\d)/i) || [])[1];
      const cam = cams.find((c) => c.id === `cam-${String(num || 3).padStart(2, '0')}`) || cams[2];
      if (ui?.openCamera) ui.openCamera(cam.id);
      return { text: `已调取 ${cam.label}（${cam.name}）主监看，画面与 3D 场景同源，检测框由真实位置投影。`, actions: [{ type: 'focus', cam: cam.id }] };
    } },
    { re: /预测|人流|溢出|去向|10 ?分钟/i, handle() {
      const rows = [{ k: '伏尔泰大道 东', p: .62, eta: '4′' }, { k: '地铁 B 口 北', p: .23, eta: '7′' }, { k: '巴士底 南', p: .15, eta: '9′' }];
      if (ui?.showPrediction) ui.showPrediction({ rows, text: '预测｜未来 10 分钟 62% 人流沿伏尔泰大道向东溢出，23% 回流地铁 B 口，15% 向南侧公交站。' });
      return { text: '预测已完成：东向 62%（4 分钟到 3.1 人/㎡）、北向 23%、南向 15%。', actions: [{ type: 'prediction', rows }] };
    } },
    { re: /警力|调度|巡逻|BAC/i, handle() {
      if (scene?.setUnits) scene.setUnits([{ id: 'U-07', name: '第 11 区巡逻一组', x: -120, z: -30 }]);
      return { text: '已调度最近警力 U-07（第 11 区巡逻一组），预计 3 分钟到达东口；同步通知 BAC 夜间机动组备勤。', actions: [{ type: 'dispatch', unit: 'U-07' }], tts: 'ack_dispatch' };
    } },
    { re: /地铁|B ?口|封闭|限流/i, handle() {
      return { text: '地铁 B 口已实施单向限流，疏散通道 Z3 已打开；cam-08 通行量预计下降 40%。', actions: [{ type: 'barrier', zone: 'Z4' }], tts: 'ack_lockdown' };
    } },
    { re: /盲区|补盲|标定|盲点/i, handle() {
      return { text: '已标定盲区 B-02（莫里斯柱背侧 170㎡），移动布控球 6 分钟内到位；B-04 楼梯井建议加装低点位。', actions: [{ type: 'blindspot', id: 'B-02' }], tts: 'ack_blindspot' };
    } },
    { re: /报告|复盘|导出|总结/i, handle() {
      if (ui?.toast) ui.toast('复盘报告已生成 · 6 段时间线 / 12 条证据');
      return { text: '复盘报告已生成：含事件时间线、证据帧、处置评估与补盲建议，可在证据面板导出。', actions: [{ type: 'report' }], tts: 'report' };
    } },
    { re: /回放|重放|回看|录像/i, handle() {
      const cam = cams.find((c) => c.id === 'cam-03') || cams[0];
      if (ui?.openCamera) ui.openCamera(cam.id);
      return { text: `正在回放冲突时段关键画面（${cam.label} 18:41:02–18:43:40），已定位 6 个关键帧。`, actions: [{ type: 'focus', cam: cam.id }], tts: 'ack_replay' };
    } },
    { re: /广播|疏导|喊话|疏散/i, handle() {
      if (ui?.setSubtitle) ui.setSubtitle('广播已下发：请向东侧疏散通道有序离场，避免拥挤。');
      return { text: '广播已下发至东侧 3 组定向音柱，文案含中法双语；预计 90 秒内覆盖集结区。', actions: [{ type: 'broadcast' }] };
    } },
  ];

  async function command(text) {
    if (commandBusy) return { text: '上一条指令仍在执行中，请稍候。', actions: [] };
    commandBusy = true;
    await new Promise((r) => setTimeout(r, 680 + Math.random() * 520));
    let result = null;
    for (const c of COMMAND_REPLIES) {
      if (c.re.test(text)) { result = c.handle(text); break; }
    }
    if (!result) result = { text: '已收到指令，正在匹配处置预案；当前可执行：调取镜头 / 人流预测 / 警力调度 / 封闭地铁口 / 标定盲区 / 生成报告。', actions: [] };
    commandBusy = false;
    const time = clockAt(t);
    const m = { time, source: 'command', cam: null, text: result.text };
    ev('message', m);
    if (result.tts) {
      // 手台确认：先 PTT 咔哒一声，再播对讲机质感的 ack
      if (String(result.tts).startsWith('ack_')) {
        try { audio?.playSfx?.('radio', { volume: 0.5 }); } catch (e) {}
      }
      ev('tts', { id: result.tts, text: result.text });
    }
    ev('command', { text, result });
    return result;
  }

  const api = {
    start() {
      if (!started) { started = true; playing = true; state.playing = true; last = performance.now(); raf = requestAnimationFrame(loop); flush(); }
      else { playing = true; state.playing = true; }
    },
    pause() { playing = false; state.playing = false; },
    reset() {
      t = 0; emitted.clear(); state.level = 1; state.t = 0; state.playing = true;
      flush();
    },
    jumpTo(beatId) {
      if (typeof beatId === 'number') { t = clamp(beatId, 0, STORY_TOTAL); emitted.clear(); flush(); return; }
      const ph = PHASES.find((p) => p.id === beatId);
      if (ph) { const idx = PHASES.indexOf(ph); t = PHASES.slice(0, idx).reduce((s, p) => s + p.dur, 0); emitted.clear(); flush(); }
    },
    seek(sec) { t = clamp(sec, 0, STORY_TOTAL); emitted.clear(); flush(); },
    setSpeed(x) { speed = x || 1; state.speed = speed; },
    command,
    tick,
    getState() { return { ...state, t, speed, playing, phase: phaseAt(t).phase.id, phaseIndex: phaseAt(t).index, clock: clockAt(t) }; },
    on(k, cb) { (listeners[k] = listeners[k] || []).push(cb); return () => { listeners[k] = listeners[k].filter((f) => f !== cb); }; },
    dispose() { disposed = true; cancelAnimationFrame(raf); },
  };
  return api;
}

/* ==========================================================================
   mock audio
   ========================================================================== */
export function createMockAudio() {
  let muted = false;
  let last = null;
  return {
    speak(idOrText) { last = { id: idOrText, at: Date.now() }; },
    alarm() { last = { id: 'alarm', at: Date.now() }; },
    setMuted(v) { muted = !!v; },
    unlock() { return true; },
    isMuted() { return muted; },
    last() { return last; },
    dispose() {},
  };
}
