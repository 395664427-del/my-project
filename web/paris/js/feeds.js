/**
 * feeds.js — 8 路同源虚拟摄像头（3D 场景 → CCTV 画面）
 *
 * 性能策略（Lead 建议）：
 *  - 第二个隐藏 WebGLRenderer（2560×720 atlas = 4×2 格，每格 640×360），
 *    `setViewport/setScissor` 一次 pass 渲染 8 台相机；阴影贴图每 tick 只更新一次。
 *  - 每 tick 把 atlas 的 8 个格子 `drawImage` 到 8 个 2D `<canvas>`（GPU 加速拷贝），
 *    在 2D 上叠 CCTV 风格（噪声/暗角/时间戳/REC/信号格）+ 检测框。
 *  - 3D 场景内浮窗用「面板 atlas」CanvasTexture（1 张纹理，8 个面板用 UV 取格），
 *    避免 8 张 640×360 纹理上传。
 *  - 主视口不参与 feeds 渲染；feed 相机只用 layer 0（不含覆盖层/标签/浮窗）。
 *  - 检测框由 crowd 的真实 3D 位置（脚点/头点）投影，允许轻微抖动/漏检/误检。
 */
import * as THREE from 'three';

const ATLAS_COLS = 4;
const ATLAS_ROWS = 2;
const CELL_W = 640;
const CELL_H = 360;
const PANEL_W = 256;
const PANEL_H = 144;

const RISK_KINDS = new Set(['throw', 'fall', 'run']);

function hash2(a, b) {
  let h = (a * 374761393 + b * 668265263) >>> 0;
  h = (h ^ (h >>> 13)) * 1274126177;
  return ((h ^ (h >>> 16)) >>> 0) / 4294967296;
}

function makeNoiseCanvas(size = 128) {
  const c = document.createElement('canvas');
  c.width = c.height = size;
  const ctx = c.getContext('2d');
  const img = ctx.createImageData(size, size);
  for (let i = 0; i < size * size; i++) {
    const v = 128 + (Math.random() - 0.5) * 170;
    img.data[i * 4] = v; img.data[i * 4 + 1] = v; img.data[i * 4 + 2] = v;
    img.data[i * 4 + 3] = 34;
  }
  ctx.putImageData(img, 0, 0);
  return c;
}

function makeVignetteCanvas(w, h) {
  const c = document.createElement('canvas');
  c.width = w; c.height = h;
  const ctx = c.getContext('2d');
  const g = ctx.createRadialGradient(w / 2, h / 2, h * 0.28, w / 2, h / 2, h * 0.86);
  g.addColorStop(0, 'rgba(0,0,0,0)');
  g.addColorStop(0.72, 'rgba(0,0,0,0.10)');
  g.addColorStop(1, 'rgba(0,0,0,0.34)');
  ctx.fillStyle = g;
  ctx.fillRect(0, 0, w, h);
  // 轻微扫描线
  ctx.globalAlpha = 0.05;
  ctx.fillStyle = '#000';
  for (let y = 0; y < h; y += 3) ctx.fillRect(0, y, w, 1);
  return c;
}

export function createFeeds({ renderer: mainRenderer, scene, layout, crowd, onFrame, rangeScale = 1, quality = 'high' }) {
  let crowdRef = crowd;
  const cameras = layout.cameras || [];
  const feeds = cameras.map((cam, i) => {
    const canvas = document.createElement('canvas');
    canvas.width = CELL_W;
    canvas.height = CELL_H;
    canvas.className = 'feed-canvas';
    const ctx = canvas.getContext('2d');
    const camera = new THREE.PerspectiveCamera(cam.fovV || 50, cam.aspect || 16 / 9, 0.4, 4200);
    // 镜头必须在机壳前方 1.6m，否则会看到自己的黑机壳/立杆（CCTV 画面中央黑块）
    const _yaw = (cam.yaw * Math.PI) / 180, _pitch = (cam.pitch * Math.PI) / 180;
    const _fx = Math.sin(_yaw) * Math.cos(_pitch), _fy = Math.sin(_pitch), _fz = -Math.cos(_yaw) * Math.cos(_pitch);
    camera.position.set(cam.pos[0] + _fx * 1.6, cam.pos[1] + _fy * 1.6, cam.pos[2] + _fz * 1.6);
    camera.rotation.order = 'YXZ';
    camera.rotation.x = (cam.pitch * Math.PI) / 180;
    camera.rotation.y = (-cam.yaw * Math.PI) / 180;
    camera.layers.set(0);
    camera.updateMatrixWorld(true);
    return {
      cam, camera, canvas, ctx, detections: [], lastDraw: 0, dropped: false,
      jitterSeed: i * 97 + 13,
    };
  });

  // ---------- atlas 渲染器 ----------
  const atlasCanvas = document.createElement('canvas');
  atlasCanvas.width = ATLAS_COLS * CELL_W;
  atlasCanvas.height = ATLAS_ROWS * CELL_H;
  let atlas = null;
  let atlasError = null;
  try {
    atlas = new THREE.WebGLRenderer({
      canvas: atlasCanvas, antialias: false, alpha: false,
      preserveDrawingBuffer: true, powerPreference: 'high-performance',
      stencil: false, depth: true,
    });
    atlas.setPixelRatio(1);
    atlas.setSize(atlasCanvas.width, atlasCanvas.height, false);
    atlas.outputColorSpace = THREE.SRGBColorSpace;
    if (mainRenderer) {
      atlas.toneMapping = mainRenderer.toneMapping;
      atlas.toneMappingExposure = Math.min(1.0, (mainRenderer.toneMappingExposure || 1.15) * 0.82);
    }
    atlas.setClearColor(0xefe7d8, 1);
    atlas.shadowMap.enabled = quality !== 'low';
    atlas.shadowMap.type = THREE.PCFSoftShadowMap;
    atlas.shadowMap.autoUpdate = false;
  } catch (e) {
    atlasError = e;
    atlas = null;
    console.warn('[feeds] atlas WebGL 不可用，降级为无信号贴图', e);
  }

  // ---------- 面板 atlas（3D 浮窗纹理） ----------
  const panelCanvas = document.createElement('canvas');
  panelCanvas.width = ATLAS_COLS * PANEL_W;
  panelCanvas.height = ATLAS_ROWS * PANEL_H;
  const panelCtx = panelCanvas.getContext('2d');
  const panelTexture = new THREE.CanvasTexture(panelCanvas);
  panelTexture.colorSpace = THREE.SRGBColorSpace;
  panelTexture.minFilter = THREE.LinearFilter;
  panelTexture.magFilter = THREE.LinearFilter;
  panelTexture.generateMipmaps = false;

  const noiseCanvas = makeNoiseCanvas(128);
  const vignette = makeVignetteCanvas(CELL_W, CELL_H);
  const noisePattern = feeds[0].ctx.createPattern(noiseCanvas, 'repeat');

  let selected = null;
  let clockText = '';
  let timeSec = 0;
  let tick = 0;
  let feedAccum = 0;
  let nextCam = 0;
  const stats = { atlasMs: 0, fps: 0, lastTick: 0, detections: 0, renders: 0 };
  const tmpV = new THREE.Vector3();

  // ---------- 渲染一帧 atlas ----------
  function renderAtlas(camList) {
    if (!atlas) return 0;
    const t0 = performance.now();
    if (tick % 2 === 0) atlas.shadowMap.needsUpdate = true;
    for (const f of camList) {
      const idx = feeds.indexOf(f);
      const col = idx % ATLAS_COLS;
      const row = (idx / ATLAS_COLS) | 0;
      const x = col * CELL_W;
      const y = (ATLAS_ROWS - 1 - row) * CELL_H;
      atlas.setViewport(x, y, CELL_W, CELL_H);
      atlas.setScissor(x, y, CELL_W, CELL_H);
      atlas.setScissorTest(true);
      f.camera.updateMatrixWorld(true);
      atlas.render(scene, f.camera);
    }
    const ms = performance.now() - t0;
    stats.atlasMs = ms;
    stats.renders++;
    return ms;
  }

  // ---------- 检测框 ----------
  function projectPoint(f, x, y, z, out) {
    tmpV.set(x, y, z).project(f.camera);
    out.x = tmpV.x; out.y = tmpV.y; out.z = tmpV.z;
    return out;
  }
  const pFoot = { x: 0, y: 0, z: 0 };
  const pHead = { x: 0, y: 0, z: 0 };

  function buildDetections(f, actors) {
    const out = [];
    const cam = f.cam;
    const range = (cam.range || 60) * rangeScale;
    const cosPitch = Math.abs(Math.cos((cam.pitch * Math.PI) / 180));
    let n = 0;
    for (const a of actors) {
      const dx = a.pos[0] - cam.pos[0], dz = a.pos[2] - cam.pos[2];
      const dist = Math.hypot(dx, (a.pos[1] - cam.pos[1]), dz);
      if (dist > range) continue;
      projectPoint(f, a.pos[0], 0.02, a.pos[2], pFoot);
      projectPoint(f, a.pos[0], a.height, a.pos[2], pHead);
      if (pFoot.z > 1 || pHead.z > 1 || pFoot.z < -1 || pHead.z < -1) continue;
      if (pFoot.z < -0.999) continue;
      const x0 = Math.min(pFoot.x, pHead.x), x1 = Math.max(pFoot.x, pHead.x);
      const yTop = Math.min(pFoot.y, pHead.y), yBot = Math.max(pFoot.y, pHead.y);
      if (x1 < -1.05 || x0 > 1.05 || yBot < -1.1 || yTop > 1.1) continue;
      const wPx = Math.abs((x1 - x0) * 0.5 * CELL_W);
      const hPx = Math.abs((yBot - yTop) * 0.5 * CELL_H);
      if (wPx < 2.2 || hPx < 5) continue; // 太远/太小的检测不出
      // 漏检
      if (hash2(f.jitterSeed, n + tick * 7) < 0.045) { n++; continue; }
      const jit = 1.1;
      const jx = (hash2(f.jitterSeed + 3, n) - 0.5) * jit;
      const jy = (hash2(f.jitterSeed + 9, n) - 0.5) * jit;
      let kind = 'person';
      let label = '';
      let conf = Math.max(0.42, Math.min(0.98, 0.96 - dist / (range * 2.1) + (hash2(n, f.jitterSeed) - 0.5) * 0.1));
      if (a.state === 'fall') { kind = 'fall'; conf = 0.72 + hash2(n, 5) * 0.16; }
      else if (a.police) { kind = 'person'; }
      else if (a.state === 'run' && dist < range * 0.6 && hash2(n, f.jitterSeed + 2) < 0.5) { kind = 'run'; conf = 0.68 + hash2(n, 7) * 0.2; }
      else if (a.state === 'confront' && hash2(n, f.jitterSeed + 4) < 0.18) { kind = 'throw'; conf = 0.7 + hash2(n, 11) * 0.2; }
      const box = [
        Math.max(0, (x0 + 1) * 0.5 + jx / CELL_W),
        Math.max(0, (1 - yBot) * 0.5 + jy / CELL_H),
        Math.min(1, (x1 - x0) * 0.5),
        Math.min(1, (yBot - yTop) * 0.5),
      ];
      out.push({
        kind, conf: +conf.toFixed(2), box,
        boxPx: [Math.round(box[0] * CELL_W), Math.round(box[1] * CELL_H), Math.round(box[2] * CELL_W), Math.round(box[3] * CELL_H)],
        label: kind === 'person' ? `person ${conf.toFixed(2)}` : `${kind} ${conf.toFixed(2)}`,
        id: a.id, camId: cam.id, dist: Math.round(dist), simulated: true, ts: Date.now(),
      });
      n++;
      if (out.length > 42) break;
    }

    // 人群簇（世界空间簇 → 屏幕框）
    if (crowdRef && crowdRef.getClusters) {
      for (const cl of crowdRef.getClusters(14).slice(0, 3)) {
        const dist = Math.hypot(cl.x - cam.pos[0], cl.z - cam.pos[2]);
        if (dist > range * 1.05) continue;
        projectPoint(f, cl.x, 0.05, cl.z, pFoot);
        projectPoint(f, cl.x, 1.6, cl.z, pHead);
        if (pFoot.z > 1 || pFoot.z < -0.999) continue;
        const rPx = (cl.radius / (dist * Math.tan((cam.fovV * Math.PI) / 360) * 2)) * CELL_H;
        const cx = (pFoot.x + 1) * 0.5, cy = (1 - pFoot.y) * 0.5;
        const half = Math.max(0.03, rPx / CELL_H);
        const box = [Math.max(0, cx - half), Math.max(0, cy - half * 1.1), Math.min(1, half * 2), Math.min(1, half * 2.2)];
        if (box[2] < 0.02 || box[3] < 0.02) continue;
        out.push({
          kind: 'crowd', conf: +(0.7 + Math.min(0.25, cl.count / 160)).toFixed(2), box,
          boxPx: [Math.round(box[0] * CELL_W), Math.round(box[1] * CELL_H), Math.round(box[2] * CELL_W), Math.round(box[3] * CELL_H)],
          label: `crowd ${cl.count}`, count: cl.count, camId: cam.id, dist: Math.round(dist), simulated: true, ts: Date.now(),
        });
      }
    }

    // 误检
    const fakeN = hash2(f.jitterSeed, tick) < 0.4 ? 1 : 0;
    for (let i = 0; i < fakeN; i++) {
      const bx = hash2(f.jitterSeed + i * 13, tick + 1);
      const by = hash2(f.jitterSeed + i * 29, tick + 3);
      if (bx < 0.12 || bx > 0.86 || by < 0.2 || by > 0.78) continue;
      const box = [bx, by, 0.014, 0.075];
      out.push({
        kind: 'person', conf: +(0.41 + hash2(i, tick) * 0.14).toFixed(2), box,
        boxPx: [Math.round(box[0] * CELL_W), Math.round(box[1] * CELL_H), Math.round(box[2] * CELL_W), Math.round(box[3] * CELL_H)],
        label: 'person ' + (0.41 + hash2(i, tick) * 0.14).toFixed(2),
        id: 'false-' + f.cam.id + '-' + tick, camId: f.cam.id, simulated: true, falsePositive: true, ts: Date.now(),
      });
    }
    // 风险框粗排序：red 优先
    out.sort((a, b) => (RISK_KINDS.has(a.kind) ? -1 : 0) - (RISK_KINDS.has(b.kind) ? -1 : 0) || b.box[3] - a.box[3]);
    f.detections = out;
    return out;
  }

  // ---------- CCTV 叠加 ----------
  const BOX_COLORS = {
    person: 'rgba(86,160,255,.92)',
    crowd: 'rgba(237,111,33,.95)',
    throw: 'rgba(232,64,38,.98)',
    fall: 'rgba(232,64,38,.98)',
    run: 'rgba(232,64,38,.95)',
  };

  function drawCctv(f, actors) {
    const ctx = f.ctx;
    const idx = feeds.indexOf(f);
    const sx = (idx % ATLAS_COLS) * CELL_W;
    const sy = ((idx / ATLAS_COLS) | 0) * CELL_H;
    ctx.save();
    if (atlas && !atlasError) {
      ctx.filter = 'saturate(0.82) contrast(1.08) brightness(1.02)';
      ctx.save();
      ctx.filter = 'contrast(1.12) saturate(1.08) brightness(0.96)';
      ctx.drawImage(atlasCanvas, sx, sy, CELL_W, CELL_H, 0, 0, CELL_W, CELL_H);
      ctx.restore();
      ctx.filter = 'none';
    } else {
      const g = ctx.createLinearGradient(0, 0, 0, CELL_H);
      g.addColorStop(0, '#1B2530'); g.addColorStop(1, '#101820');
      ctx.fillStyle = g; ctx.fillRect(0, 0, CELL_W, CELL_H);
      ctx.fillStyle = 'rgba(255,255,255,.55)';
      ctx.font = '600 16px ui-monospace, Menlo, monospace';
      ctx.fillText('NO SIGNAL', 20, CELL_H / 2);
    }

    // 噪声 + 轻微水平抖动条带
    ctx.globalAlpha = 0.5;
    ctx.fillStyle = noisePattern;
    const ox = Math.floor(hash2(idx, tick) * 128), oy = Math.floor(hash2(idx + 1, tick) * 128);
    ctx.translate(-ox, -oy);
    ctx.fillRect(0, 0, CELL_W + 128, CELL_H + 128);
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.globalAlpha = 1;
    if (tick % 17 === idx % 17) {
      const y = hash2(idx, tick) * CELL_H;
      ctx.globalAlpha = 0.06;
      ctx.fillStyle = '#fff';
      ctx.fillRect(0, y, CELL_W, 2);
      ctx.globalAlpha = 1;
    }
    // 暗角
    ctx.drawImage(vignette, 0, 0);

    // 顶部信息条
    ctx.fillStyle = 'rgba(8,14,22,.34)';
    ctx.fillRect(0, 0, CELL_W, 26);
    ctx.font = '600 12px ui-monospace, Menlo, monospace';
    ctx.fillStyle = 'rgba(255,255,255,.94)';
    ctx.fillText(f.cam.label || f.cam.id.toUpperCase(), 10, 17);
    ctx.font = '500 10px -apple-system, "PingFang SC", sans-serif';
    ctx.fillStyle = 'rgba(255,255,255,.72)';
    ctx.fillText(f.cam.name || '', 78, 17);
    // REC
    const blink = (Math.floor(timeSec * 2) % 2) === 0;
    ctx.fillStyle = blink ? 'rgba(232,64,38,.95)' : 'rgba(232,64,38,.32)';
    ctx.beginPath(); ctx.arc(CELL_W - 74, 13, 4.6, 0, 6.28); ctx.fill();
    ctx.font = '600 10px ui-monospace, Menlo, monospace';
    ctx.fillStyle = 'rgba(255,255,255,.85)';
    ctx.fillText('REC', CELL_W - 64, 17);
    // 信号格
    for (let i = 0; i < 4; i++) {
      ctx.fillStyle = i < 3 ? 'rgba(255,255,255,.85)' : 'rgba(255,255,255,.28)';
      ctx.fillRect(CELL_W - 34 + i * 6, 17 - i * 3, 4, 3 + i * 3);
    }

    // 角标
    ctx.strokeStyle = 'rgba(255,255,255,.55)';
    ctx.lineWidth = 1.4;
    const m = 7, L = 11;
    ctx.beginPath();
    ctx.moveTo(m, m + L); ctx.lineTo(m, m); ctx.lineTo(m + L, m);
    ctx.moveTo(CELL_W - m - L, m); ctx.lineTo(CELL_W - m, m); ctx.lineTo(CELL_W - m, m + L);
    ctx.moveTo(m, CELL_H - m - L); ctx.lineTo(m, CELL_H - m); ctx.lineTo(m + L, CELL_H - m);
    ctx.moveTo(CELL_W - m - L, CELL_H - m); ctx.lineTo(CELL_W - m, CELL_H - m); ctx.lineTo(CELL_W - m, CELL_H - m - L);
    ctx.stroke();

    // 检测框
    for (const d of f.detections) {
      const x = d.box[0] * CELL_W, y = d.box[1] * CELL_H;
      const w = Math.max(2, d.box[2] * CELL_W), h = Math.max(4, d.box[3] * CELL_H);
      const risk = RISK_KINDS.has(d.kind);
      const crowdBox = d.kind === 'crowd';
      ctx.strokeStyle = BOX_COLORS[d.kind] || BOX_COLORS.person;
      ctx.lineWidth = risk ? 2.2 : crowdBox ? 1.9 : 1.15;
      if (d.conf < 0.5) ctx.globalAlpha = 0.55;
      ctx.strokeRect(x + 0.5, y + 0.5, w, h);
      if (risk || crowdBox) {
        ctx.globalAlpha = 1;
        ctx.strokeStyle = BOX_COLORS[d.kind];
        ctx.lineWidth = 1.1;
        // 四角加粗
        const c = Math.min(9, w * 0.3, h * 0.3);
        ctx.beginPath();
        ctx.moveTo(x, y + c); ctx.lineTo(x, y); ctx.lineTo(x + c, y);
        ctx.moveTo(x + w - c, y); ctx.lineTo(x + w, y); ctx.lineTo(x + w, y + c);
        ctx.moveTo(x, y + h - c); ctx.lineTo(x, y + h); ctx.lineTo(x + c, y + h);
        ctx.moveTo(x + w - c, y + h); ctx.lineTo(x + w, y + h); ctx.lineTo(x + w, y + h - c);
        ctx.stroke();
      }
      ctx.globalAlpha = 1;
      // 标签
      const label = d.kind === 'crowd' ? d.label : d.label;
      ctx.font = '600 9.5px ui-monospace, Menlo, monospace';
      const tw = ctx.measureText(label).width + 7;
      const ly = Math.max(0, y - 12);
      ctx.fillStyle = risk ? 'rgba(232,64,38,.92)' : crowdBox ? 'rgba(237,111,33,.92)' : 'rgba(10,20,32,.62)';
      ctx.fillRect(x, ly, tw, 11);
      ctx.fillStyle = '#fff';
      ctx.fillText(label, x + 3.5, ly + 8.4);
    }

    // 底部时间戳
    ctx.fillStyle = 'rgba(8,14,22,.30)';
    ctx.fillRect(0, CELL_H - 20, CELL_W, 20);
    ctx.font = '600 11px ui-monospace, Menlo, monospace';
    ctx.fillStyle = 'rgba(255,255,255,.92)';
    ctx.fillText(clockText || '--:--:--', 10, CELL_H - 6);
    ctx.fillStyle = 'rgba(255,255,255,.55)';
    ctx.fillText(`${f.cam.model || ''}  ${Math.round(1)}×`, 110, CELL_H - 6);
    ctx.textAlign = 'right';
    ctx.fillStyle = 'rgba(255,255,255,.8)';
    ctx.fillText('SIMULATED · 推演', CELL_W - 10, CELL_H - 6);
    ctx.textAlign = 'left';

    // 选中态
    if (selected === f.cam.id) {
      ctx.strokeStyle = 'rgba(255,255,255,.9)';
      ctx.lineWidth = 2;
      ctx.strokeRect(1, 1, CELL_W - 2, CELL_H - 2);
    }
    ctx.restore();
  }

  function drawPanels() {
    feeds.forEach((f, i) => {
      const col = i % ATLAS_COLS;
      const row = (i / ATLAS_COLS) | 0;
      panelCtx.drawImage(f.canvas, 0, 0, CELL_W, CELL_H, col * PANEL_W, row * PANEL_H, PANEL_W, PANEL_H);
    });
    panelTexture.needsUpdate = true;
  }

  function updateOne(f) {
    const actors = crowdRef ? crowdRef.getActors() : [];
    buildDetections(f, actors);
    drawCctv(f, actors);
    f.lastDraw = performance.now();
    stats.detections = feeds.reduce((s, x) => s + x.detections.length, 0);
  }

  function stepFeeds() {
    const t0 = performance.now();
    const all = feeds;
    let list = all;
    // 自适应：首帧全渲，之后若过慢则两帧各渲一半
    if (stats.atlasMs > 55) {
      list = [];
      for (let k = 0; k < 4; k++) list.push(all[(nextCam + k) % all.length]);
      nextCam = (nextCam + 4) % all.length;
    }
    renderAtlas(list);
    for (const f of list) updateOne(f);
    drawPanels();
    tick++;
    const dt = performance.now() - t0;
    stats.lastTick = dt;
    stats.fps = 1000 / Math.max(1, dt + 8);
    if (onFrame) onFrame({ feeds, stats });
  }

  // 首帧立刻渲染一次（保证截图/接入动画有画面）
  if (atlas) {
    try { renderAtlas(feeds); feeds.forEach((f) => updateOne(f)); drawPanels(); } catch (e) { console.warn('[feeds] 首帧渲染失败', e); }
  } else {
    feeds.forEach((f) => { f.ctx.fillStyle = '#101820'; f.ctx.fillRect(0, 0, CELL_W, CELL_H); });
  }

  const byId = {};
  feeds.forEach((f) => { byId[f.cam.id] = f; });

  return {
    feeds,
    get atlasCanvas() { return atlasCanvas; },
    get panelTexture() { return panelTexture; },
    get stats() { return stats; },
    get error() { return atlasError; },
    panelUV(camId) {
      const i = feeds.findIndex((f) => f.cam.id === camId);
      if (i < 0) return [0, 0, 1, 1];
      const col = i % ATLAS_COLS;
      const row = (i / ATLAS_COLS) | 0;
      return [col / ATLAS_COLS, 1 - (row + 1) / ATLAS_ROWS, (col + 1) / ATLAS_COLS, 1 - row / ATLAS_ROWS];
    },
    getCanvas(camId) { return byId[camId] ? byId[camId].canvas : null; },
    setCrowd(c) { crowdRef = c; },
    getDetections(camId) {
      const f = byId[camId];
      return f ? f.detections : [];
    },
    getAllDetections() {
      const o = {};
      feeds.forEach((f) => { o[f.cam.id] = f.detections; });
      return o;
    },
    setSelected(camId) { selected = camId; },
    setClockText(text) { clockText = text; },
    setTime(t) { timeSec = t; },
    renderCamera(camId) {
      const f = byId[camId];
      if (!f) return;
      if (atlas) { renderAtlas([f]); }
      updateOne(f);
      drawPanels();
    },
    capture(camId, type = 'image/jpeg', q = 0.86) {
      const f = byId[camId] || feeds[0];
      if (!f) return '';
      return f.canvas.toDataURL(type, q);
    },
    /** 由 scene 驱动；内部按 feedFps 节流 */
    update(dt, t, feedFps = 8) {
      timeSec = t;
      feedAccum += dt;
      const interval = 1 / Math.max(2, feedFps);
      if (feedAccum >= interval) {
        feedAccum = 0;
        stepFeeds();
      }
    },
    dispose() {
      panelTexture.dispose();
      if (atlas) { atlas.dispose(); }
      feeds.forEach((f) => { f.canvas.width = 1; f.canvas.height = 1; });
    },
  };
}
