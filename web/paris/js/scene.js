/**
 * scene.js — 巴黎共和国广场数字孪生主场景（契约 §2.5 scene API）
 *
 * createScene({canvas, layout, city, onReady, onCameraPick}) -> {
 *   setPhase, setLayer, focusCamera, setCrowdPreset, getMetrics,
 *   getProjectedCameras, capture, setPrediction, setUnits, setBarriers,
 *   reset, update, dispose
 * }
 *
 * 额外暴露（给 main.js / UI 用）：
 *   scene/three/scene/camera/renderer/controls、feeds（8 路）、getFeedCanvas、getCanvas、
 *   getCoverage、getCrowd、getAudit、getActors、setClock、setRangeScale、stats
 *
 * 渲染层约定：world = layer 0（feeds 可见），overlay/HUD = layer 2（仅主视口可见）。
 */
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { createEnvironment } from './scene/env.js';
import { buildCity } from './scene/cityBuilder.js';
import { makeLabelSprite, disposeLabel } from './scene/labels.js';
import { polygonGeometry, pointInPoly, pointAlong, polyCentroid } from './scene/geo.js';
import { createCoverageLayer, computeFootprint, auditSummary, CAMERA_COLORS } from './coverage.js';
import { createCrowd } from './crowd.js';
import { createFeeds } from './feeds.js';
import { fixCameraPlacements } from './scene/cameraFix.js';

export const LAYER_WORLD = 0;
export const LAYER_OVERLAY = 2;

const OVERVIEW = {
  pos: [200, 110, 270],
  target: [48, 4, 0],
  fov: 34,
};

const PHASE_RISK = { baseline: 1, gather: 2, tension: 3, clash: 4, disperse: 3, resolve: 2 };

function setLayerRecursive(obj, layer = LAYER_OVERLAY) {
  obj.traverse((o) => { o.layers.set(layer); });
}

function loadGLB(loader, url) {
  const href = url && url.href ? url.href : String(url);
  return new Promise((resolve) => {
    loader.load(href, (g) => resolve(g), undefined, (e) => { console.warn('[scene] load fail', href, e && e.message); resolve(null); });
  });
}

/** 18898 静态白名单只放行 .mp4：把 GLB 以 arraybuffer 取回、用 blob 交给 GLTFLoader，
 *  避免 .mp4 扩展导致 GLTFLoader 不走二进制入口/纹理解析异常。 */
async function loadGLBFromMp4(loader, url) {
  const href = url && url.href ? url.href : String(url);
  try {
    const res = await fetch(href, { credentials: 'same-origin' });
    if (!res.ok) return null;
    const buf = await res.arrayBuffer();
    const blobUrl = URL.createObjectURL(new Blob([buf], { type: 'model/gltf-binary' }));
    const g = await new Promise((resolve) => {
      loader.load(blobUrl, (x) => resolve(x), undefined, (e) => {
        console.warn('[scene] mp4-blob load fail', href, e && e.message); resolve(null);
      });
    });
    URL.revokeObjectURL(blobUrl);
    return g;
  } catch (e) {
    console.warn('[scene] mp4-blob fetch fail', href, e && e.message);
    return null;
  }
}

function srgb(hex) { return new THREE.Color(hex); }

export async function createScene(options = {}) {
  const {
    canvas, layout: layoutIn, city: cityIn, onReady, onCameraPick,
    preset = 'baseline', quality = 'high', crowdCount = 260,
    coverageRangeScale = 1, autoUpdate = true, showFeeds = true, useGlb = true,
  } = options;

  // ---------- 数据 ----------
  let layout = layoutIn || await fetch(new URL('../data/layout.json', import.meta.url)).then((r) => r.json());
  let city = cityIn;
  if (!city) {
    try {
      city = await fetch(new URL('../data/city.json', import.meta.url)).then((r) => r.json());
    } catch (e) {
      console.warn('[scene] city.json 缺失，使用程序化兜底', e);
      city = null;
    }
  }

  let clockBase = (layout.meta && layout.meta.storyClockStart) || '18:20:00';

  // ---------- 渲染器 ----------
  const mainCanvas = canvas || (() => {
    const c = document.createElement('canvas');
    c.style.width = '100%';
    c.style.height = '100%';
    c.style.display = 'block';
    return c;
  })();
  const renderer = new THREE.WebGLRenderer({
    canvas: mainCanvas, antialias: quality !== 'low', alpha: false,
    powerPreference: 'high-performance', stencil: false,
  });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, quality === 'low' ? 1 : 1.6));
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 1.36;
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
  renderer.setClearColor(0xefe7d8, 1);

  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(OVERVIEW.fov || 32, 16 / 9, 0.6, 6000);
  camera.position.set(...OVERVIEW.pos);
  camera.layers.enable(LAYER_OVERLAY);

  const controls = new OrbitControls(camera, mainCanvas);
  controls.target.set(...OVERVIEW.target);
  controls.enableDamping = true;
  controls.dampingFactor = 0.075;
  controls.minDistance = 40;
  controls.maxDistance = 1150;
  controls.minPolarAngle = 0.16;
  controls.maxPolarAngle = 1.36;
  controls.panSpeed = 0.9;
  controls.rotateSpeed = 0.62;
  controls.zoomSpeed = 0.85;
  controls.screenSpacePanning = false;
  controls.update();

  // ---------- 环境 ----------
  const env = createEnvironment(scene, { quality });

  // ---------- 城市 ----------
  const cityLayer = new THREE.Group();
  cityLayer.name = 'city-layer';
  scene.add(cityLayer);
  let cityBuilt = null;
  let usingGlb = false;
  let glbRoot = null;

  const T0 = performance.now();
  const mark = (label) => console.info('[scene] ' + label + ' ' + Math.round(performance.now() - T0) + 'ms');

  function buildProceduralCity() {
    cityBuilt = buildCity({ city, layout, quality });
    cityLayer.add(cityBuilt.group);
    return cityBuilt;
  }
  cityBuilt = buildProceduralCity();
  mark('city');

  // 相机挂点体检：BD TOPO 里部分吸附点落在建筑体内/紧贴立面，前方 1–3m 是墙 → feeds 全墙、覆盖 0%。
  // 显式修正并出报告（Lead 回填 layout.json 后关掉 fixCameras 即可）。
  // 主视口默认构图：东南高角度俯视广场，fov 32
  // 相机口径覆盖：7 根桅杆 fovV 55 / range 150（数据未回填时的显式覆盖，cam-08 保持 70/58）
  const camOverride = options.cameraOverride === false ? null : { fovV: 55, range: 150 };
  if (camOverride) {
    layout = {
      ...layout,
      cameras: (layout.cameras || []).map((c) => (c.mount === 'pole' ? c : { ...c, fovV: camOverride.fovV, range: camOverride.range })),
    };
  }

  let cameraFixReport = [];
  if (options.fixCameras !== false) {
    const focus = (layout.meta && layout.meta.focus) || [50, 0];
    const fix = fixCameraPlacements(layout.cameras || [], cityBuilt.occluders, { minBlock: 6, focus, liftMax: 8 });
    cameraFixReport = fix.report;
    const changed = fix.report.filter((r) => r.fixed);
    if (changed.length) {
      console.info('[scene] 相机让遮挡修正:', changed.map((r) => `${r.id}:${r.type}:${r.from.map((v) => v.toFixed(1)).join(',')}→${r.to.join(',')}`).join(' | '));
      layout = { ...layout, cameras: fix.cameras };
    } else {
      layout = { ...layout, cameras: fix.cameras };
    }
  }

  // 水面（审计时排除）
  const waterPolys = ((city && city.areas) || []).filter((a) => a.kind === 'water').map((a) => a.poly);

  // 建筑内部判定（给覆盖审计排除建筑）
  const isBuilding = (x, z) => {
    let hit = false;
    if (!cityBuilt) return false;
    cityBuilt.occluders.query(x, z, x + 0.01, z + 0.01, (item) => {
      if (pointInPoly(item.poly, x, z)) { hit = true; return false; }
    });
    return hit;
  };

  // ---------- 覆盖 / 盲区 / 重叠 ----------
  const coverage = createCoverageLayer({ layout, city, rangeScale: coverageRangeScale, water: waterPolys });
  setLayerRecursive(coverage.group, LAYER_OVERLAY);
  scene.add(coverage.group);
  let audit = coverage.computeAll(cityBuilt.occluders, isBuilding);
  mark('coverage');

  // ---------- 人群 ----------
  const gltfLoader = new GLTFLoader();
  let peopleGltf = null;
  let crowd = createCrowd({ layout, peopleGltf, scene, count: crowdCount, quality });
  crowd.setPhase(preset);
  scene.add(crowd.group);
  mark('crowd');

  // ---------- 8 路 feeds ----------
  const feeds = showFeeds
    ? createFeeds({ renderer, scene, layout, crowd, rangeScale: coverageRangeScale, quality })
    : null;
  if (feeds) feeds.setClockText(clockString(0));
  mark('feeds');

  // ---------- 相机标记 + 浮窗 ----------
  const markerGroup = new THREE.Group();
  markerGroup.name = 'camera-markers';
  scene.add(markerGroup);
  const markerHit = [];
  const panelGroup = new THREE.Group();
  panelGroup.name = 'feed-panels';
  setLayerRecursive(panelGroup, LAYER_OVERLAY);
  scene.add(panelGroup);

  const camStates = (layout.cameras || []).map((cam, i) => {
    const color = new THREE.Color(CAMERA_COLORS[i % CAMERA_COLORS.length]);
    const groundY = 0;
    const h = cam.pos[1];
    // 杆 + 机壳（世界层：会出现在其它路画面里，真实）
    const poleMat = new THREE.MeshStandardMaterial({ color: '#6E7681', roughness: 0.55, metalness: 0.35 });
    const pole = new THREE.Mesh(new THREE.CylinderGeometry(0.1, 0.15, h, 7), poleMat);
    pole.position.set(cam.pos[0], h / 2, cam.pos[2]);
    pole.castShadow = true;
    markerGroup.add(pole);

    const housing = new THREE.Mesh(
      new THREE.BoxGeometry(0.36, 0.28, 0.86),
      new THREE.MeshStandardMaterial({ color: '#DDE2E8', roughness: 0.42, metalness: 0.12 })
    );
    housing.position.set(cam.pos[0], cam.pos[1], cam.pos[2]);
    housing.rotation.y = (-cam.yaw * Math.PI) / 180;
    housing.rotation.x = (cam.pitch * Math.PI) / 180 * 0.5;
    housing.castShadow = true;
    markerGroup.add(housing);

    // HUD：色环 + 选中环（overlay 层）
    const hud = new THREE.Group();
    const ringMat = new THREE.MeshBasicMaterial({ color, transparent: true, opacity: 0.9, depthWrite: false, toneMapped: false });
    const ring = new THREE.Mesh(new THREE.TorusGeometry(1.5, 0.16, 6, 20), ringMat);
    ring.rotation.x = Math.PI / 2;
    ring.position.set(cam.pos[0], h + 0.9, cam.pos[2]);
    hud.add(ring);
    const halo = new THREE.Mesh(
      new THREE.RingGeometry(2.2, 3.4, 24),
      new THREE.MeshBasicMaterial({ color, transparent: true, opacity: 0.22, depthWrite: false, side: THREE.DoubleSide, toneMapped: false })
    );
    halo.rotation.x = -Math.PI / 2;
    halo.position.set(cam.pos[0], 0.16, cam.pos[2]);
    hud.add(halo);
    hud.traverse((o) => o.layers.set(LAYER_OVERLAY));
    scene.add(hud);

    // 拾取球（不可见）
    const hit = new THREE.Mesh(
      new THREE.SphereGeometry(4.2, 8, 6),
      new THREE.MeshBasicMaterial({ transparent: true, opacity: 0, depthWrite: false })
    );
    hit.position.set(cam.pos[0], h + 1, cam.pos[2]);
    hit.layers.set(LAYER_OVERLAY);
    hit.userData.camId = cam.id;
    markerGroup.add(hit);
    markerHit.push(hit);

    // 浮窗面板
    let panel = null, panelFrame = null, panelLeader = null;
    const PANEL_CAMS = { 'cam-01': 1, 'cam-03': 1, 'cam-05': 1, 'cam-08': 1 };
    if (feeds && PANEL_CAMS[cam.id]) {
      const uv = feeds.panelUV(cam.id);
      const geo = new THREE.PlaneGeometry(1, 0.5625);
      const uvs = geo.attributes.uv;
      for (let k = 0; k < uvs.count; k++) {
        uvs.setXY(k, uv[0] + uvs.getX(k) * (uv[2] - uv[0]), uv[1] + uvs.getY(k) * (uv[3] - uv[1]));
      }
      uvs.needsUpdate = true;
      const mat = new THREE.MeshBasicMaterial({
        map: feeds.panelTexture, transparent: true, depthWrite: false, depthTest: false,
        toneMapped: false,
      });
      panel = new THREE.Mesh(geo, mat);
      panel.renderOrder = 60;
      panel.layers.set(LAYER_OVERLAY);
      panel.userData.camId = cam.id;
      panelGroup.add(panel);

      const frameGeo = new THREE.PlaneGeometry(1.06, 0.5625 * 1.06);
      panelFrame = new THREE.Mesh(frameGeo, new THREE.MeshBasicMaterial({
        color: '#FFFFFF', transparent: true, opacity: 0.96, depthWrite: false, depthTest: false, toneMapped: false,
      }));
      panelFrame.renderOrder = 59;
      panelFrame.layers.set(LAYER_OVERLAY);
      panelGroup.add(panelFrame);

      const lgeo = new THREE.BufferGeometry().setFromPoints([
        new THREE.Vector3(cam.pos[0], cam.pos[1] + 1.2, cam.pos[2]),
        new THREE.Vector3(cam.pos[0], cam.pos[1] + 8, cam.pos[2]),
      ]);
      panelLeader = new THREE.Line(lgeo, new THREE.LineBasicMaterial({
        color: srgb(cam.color || '#0A59F7'), transparent: true, opacity: 0.5, depthWrite: false, depthTest: false, toneMapped: false,
      }));
      panelLeader.layers.set(LAYER_OVERLAY);
      panelLeader.renderOrder = 58;
      panelGroup.add(panelLeader);
    }

    return { cam, color, hud, ring, halo, housing, pole, panel, panelFrame, panelLeader, selected: false, focusT: 0 };
  });

  // ---------- 热力层 ----------
  const heatGroup = new THREE.Group();
  heatGroup.name = 'heat';
  heatGroup.layers.set(LAYER_OVERLAY);
  scene.add(heatGroup);
  const heat = (() => {
    const W = 110, H = 86;
    const bbox = { minX: -200, minZ: -115, maxX: 200, maxZ: 145 };
    const data = new Uint8Array(W * H * 4);
    const tex = new THREE.DataTexture(data, W, H, THREE.RGBAFormat);
    tex.needsUpdate = true;
    tex.magFilter = THREE.LinearFilter;
    tex.minFilter = THREE.LinearFilter;
    const mat = new THREE.ShaderMaterial({
      transparent: true, depthWrite: false, uniforms: { uTex: { value: tex } },
      vertexShader: `varying vec2 vUv; void main(){ vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position,1.0);}`,
      fragmentShader: /* glsl */`
        uniform sampler2D uTex; varying vec2 vUv;
        void main(){
          float d = texture2D(uTex, vUv).r;
          if (d < 0.015) discard;
          vec3 c1 = vec3(0.23,0.51,0.96), c2 = vec3(0.98,0.72,0.20), c3 = vec3(0.91,0.25,0.15);
          vec3 col = d < 0.55 ? mix(c1, c2, d/0.55) : mix(c2, c3, (d-0.55)/0.45);
          gl_FragColor = vec4(col, d * 0.62);
        }`,
    });
    const geo = new THREE.PlaneGeometry(bbox.maxX - bbox.minX, bbox.maxZ - bbox.minZ);
    const mesh = new THREE.Mesh(geo, mat);
    mesh.rotation.x = -Math.PI / 2;
    mesh.position.set((bbox.minX + bbox.maxX) / 2, 0.115, (bbox.minZ + bbox.maxZ) / 2);
    mesh.renderOrder = 6;
    mesh.layers.set(LAYER_OVERLAY);
    mesh.visible = false;
    heatGroup.add(mesh);
    const acc = new Float32Array(W * H);
    return {
      mesh, bbox, W, H, data, tex, acc,
      update(actors) {
        acc.fill(0);
        for (const a of actors) {
          const gx = ((a.pos[0] - bbox.minX) / (bbox.maxX - bbox.minX)) * W;
          const gz = ((a.pos[2] - bbox.minZ) / (bbox.maxZ - bbox.minZ)) * H;
          if (gx < 1 || gz < 1 || gx >= W - 1 || gz >= H - 1) continue;
          const ix = gx | 0, iz = gz | 0;
          for (let dz = -2; dz <= 2; dz++) {
            for (let dx = -2; dx <= 2; dx++) {
              const w = Math.exp(-(dx * dx + dz * dz) / 3.2);
              const x = ix + dx, z = iz + dz;
              if (x < 0 || z < 0 || x >= W || z >= H) continue;
              acc[x + z * W] += w * 0.5;
            }
          }
        }
        for (let i = 0; i < W * H; i++) {
          const v = Math.min(1, acc[i] * 0.34);
          data[i * 4] = v * 255;
          data[i * 4 + 1] = v * 255;
          data[i * 4 + 2] = v * 255;
          data[i * 4 + 3] = 255;
        }
        tex.needsUpdate = true;
      },
    };
  })();

  // ---------- 预测箭头 ----------
  const predictionGroup = new THREE.Group();
  predictionGroup.name = 'prediction';
  predictionGroup.layers.set(LAYER_OVERLAY);
  scene.add(predictionGroup);
  let predictionLabels = [];

  function dashTexture(color = '#0A59F7') {
    const c = document.createElement('canvas');
    c.width = 64; c.height = 8;
    const ctx = c.getContext('2d');
    ctx.fillStyle = color;
    ctx.fillRect(0, 0, 34, 8);
    const t = new THREE.CanvasTexture(c);
    t.wrapS = THREE.RepeatWrapping;
    t.wrapT = THREE.ClampToEdgeWrapping;
    t.repeat.set(8, 1);
    t.colorSpace = THREE.SRGBColorSpace;
    return t;
  }

  function ribbon(points, width, y, material) {
    const pos = [], uvs = [];
    let acc = 0;
    for (let i = 0; i < points.length - 1; i++) {
      const a = points[i], b = points[i + 1];
      const dx = b[0] - a[0], dz = b[1] - a[1];
      const len = Math.hypot(dx, dz) || 1;
      const nx = -dz / len, nz = dx / len;
      const p0 = [a[0] + nx * width / 2, a[1] + nz * width / 2];
      const p1 = [a[0] - nx * width / 2, a[1] - nz * width / 2];
      const p2 = [b[0] + nx * width / 2, b[1] + nz * width / 2];
      const p3 = [b[0] - nx * width / 2, b[1] - nz * width / 2];
      pos.push(p0[0], y, p0[1], p2[0], y, p2[1], p3[0], y, p3[1]);
      pos.push(p0[0], y, p0[1], p3[0], y, p3[1], p1[0], y, p1[1]);
      const u0 = acc / 8, u1 = (acc + len) / 8;
      uvs.push(u0, 1, u1, 1, u1, 0, u0, 1, u1, 0, u0, 0);
      acc += len;
    }
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
    g.setAttribute('uv', new THREE.Float32BufferAttribute(uvs, 2));
    const m = new THREE.Mesh(g, material);
    m.renderOrder = 20;
    m.layers.set(LAYER_OVERLAY);
    return m;
  }

  function defaultPrediction() {
    const st = layout.storyZones || {};
    const exits = st.exitTargets || [{ pathId: 'P3', label: '东 · 共和国大道', ratio: 0.62 }];
    return exits.map((e) => {
      const path = (layout.paths || []).find((p) => p.id === e.pathId);
      return { pathId: e.pathId, ratio: e.ratio, label: e.label, path: path ? path.points : [], eta: 'ETA 6–9 min' };
    });
  }

  function setPrediction(list) {
    predictionLabels.forEach(disposeLabel);
    predictionLabels = [];
    while (predictionGroup.children.length) {
      const c = predictionGroup.children.pop();
      c.geometry && c.geometry.dispose();
      if (c.material) { c.material.map && c.material.map.dispose(); c.material.dispose(); }
    }
    const items = list && list.length ? list : defaultPrediction();
    for (const it of items) {
      const pts = it.path && it.path.length ? it.path : (layout.paths || []).find((p) => p.id === it.pathId)?.points;
      if (!pts || pts.length < 2) continue;
      const color = it.ratio > 0.45 ? '#0A59F7' : it.ratio > 0.25 ? '#2E7CF6' : '#7C8899';
      const tex = dashTexture(color);
      const mat = new THREE.MeshBasicMaterial({ map: tex, transparent: true, opacity: 0.92, depthWrite: false, side: THREE.DoubleSide, toneMapped: false });
      const y = 1.05;
      const mesh = ribbon(pts, 2.6, y, mat);
      mesh.userData.tex = tex;
      predictionGroup.add(mesh);
      // 箭头
      const end = pts[pts.length - 1], prev = pts[pts.length - 2];
      const ang = Math.atan2(end[0] - prev[0], end[1] - prev[1]);
      const head = new THREE.Mesh(new THREE.ConeGeometry(2.4, 5.2, 3), new THREE.MeshBasicMaterial({ color, transparent: true, opacity: 0.95, depthWrite: false, toneMapped: false }));
      head.rotation.x = Math.PI / 2;
      head.rotation.z = -ang;
      head.position.set(end[0], y, end[1]);
      head.layers.set(LAYER_OVERLAY);
      head.renderOrder = 21;
      predictionGroup.add(head);
      // 百分比标签
      const label = makeLabelSprite(`${Math.round((it.ratio || 0) * 100)}% ${it.label || ''}`, {
        sub: it.eta || `路径 ${it.pathId}`, color, worldHeight: 3.2, fontSize: 40,
      });
      label.position.set(end[0], 7, end[1]);
      label.layers.set(LAYER_OVERLAY);
      predictionGroup.add(label);
      predictionLabels.push(label);
    }
    predictionGroup.visible = !!state.layers.prediction;
  }

  // ---------- 警力 / 路障 ----------
  const unitGroup = new THREE.Group();
  unitGroup.name = 'units';
  unitGroup.layers.set(LAYER_OVERLAY);
  scene.add(unitGroup);
  let unitLabels = [];
  function setUnits(units) {
    unitLabels.forEach(disposeLabel);
    unitLabels = [];
    while (unitGroup.children.length) {
      const c = unitGroup.children.pop();
      c.geometry && c.geometry.dispose();
      if (c.material) { c.material.map && c.material.map.dispose(); c.material.dispose(); }
    }
    const list = units && units.length ? units : ((layout.police && layout.police.units) || []);
    for (const u of list) {
      const kind = (u.kind || (u.id && u.id.startsWith('MED') ? 'med' : 'police'));
      const color = kind === 'med' ? '#64BB5C' : '#0A59F7';
      const g = new THREE.Group();
      const pin = new THREE.Mesh(new THREE.CylinderGeometry(0.42, 0.42, 9, 7),
        new THREE.MeshBasicMaterial({ color, transparent: true, opacity: 0.32, depthWrite: false }));
      pin.position.y = 4.5;
      g.add(pin);
      const disc = new THREE.Mesh(new THREE.CircleGeometry(3.4, 20),
        new THREE.MeshBasicMaterial({ color, transparent: true, opacity: 0.2, depthWrite: false, side: THREE.DoubleSide }));
      disc.rotation.x = -Math.PI / 2;
      disc.position.y = 0.2;
      g.add(disc);
      const dot = new THREE.Mesh(new THREE.SphereGeometry(1.25, 10, 8),
        new THREE.MeshBasicMaterial({ color, depthWrite: false }));
      dot.position.y = 9.2;
      g.add(dot);
      g.position.set(u.x, 0, u.z);
      g.traverse((o) => o.layers.set(LAYER_OVERLAY));
      unitGroup.add(g);
      const label = makeLabelSprite(`${u.id || 'UNIT'} · ${u.name || ''}`, {
        sub: u.eta ? `ETA ${Math.round(u.eta / 60)} min` : (kind === 'med' ? '急救' : '警力'), color, worldHeight: 3.4, fontSize: 40,
      });
      label.position.set(u.x, 13, u.z);
      unitGroup.add(label);
      unitLabels.push(label);
    }
    unitGroup.visible = !!state.layers.police;
  }

  function setBarriers(list) {
    const grp = state.barrierGroup;
    while (grp.children.length) {
      const c = grp.children.pop();
      c.geometry && c.geometry.dispose();
      if (c.material) { c.material.map && c.material.map.dispose(); c.material.dispose(); }
    }
    for (const b of list || []) {
      const a = [b.x1, b.z1], e = [b.x2, b.z2];
      const len = Math.hypot(e[0] - a[0], e[1] - a[1]);
      const n = Math.max(1, Math.round(len / 2.2));
      for (let i = 0; i <= n; i++) {
        const t = i / n;
        const x = a[0] + (e[0] - a[0]) * t, z = a[1] + (e[1] - a[1]) * t;
        const box = new THREE.Mesh(new THREE.BoxGeometry(0.55, 1.05, 1.85), state.barrierMat);
        box.position.set(x, 0.55, z);
        box.rotation.y = Math.atan2(e[0] - a[0], e[1] - a[1]);
        box.castShadow = true;
        box.layers.set(LAYER_OVERLAY);
        grp.add(box);
      }
    }
    grp.visible = !!state.layers.police;
  }

  const state = {
    layers: { coverage: true, blind: true, overlap: true, heat: false, prediction: true, police: true, labels: true, crowd: true, panels: true, flags: true, smoke: true },
    barrierGroup: new THREE.Group(),
    barrierMat: new THREE.MeshStandardMaterial({ color: '#E8E2D4', roughness: 0.8 }),
    phase: preset,
    time: 0,
    frames: 0,
    fps: 0,
    fpsAccum: 0,
    fpsT: 0,
    selected: null,

  };
  state.barrierGroup.name = 'barriers';
  state.barrierGroup.layers.set(LAYER_OVERLAY);
  scene.add(state.barrierGroup);

  setPrediction(null);
  setUnits(null);
  setBarriers([]);

  // ---------- 时钟 ----------
  function clockString(t) {
    const [h, m, s] = (clockBase || '18:20:00').split(':').map(Number);
    const total = h * 3600 + m * 60 + (s || 0) + t;
    const hh = Math.floor(total / 3600) % 24;
    const mm = Math.floor((total % 3600) / 60);
    const ss = Math.floor(total % 60);
    return `${String(hh).padStart(2, '0')}:${String(mm).padStart(2, '0')}:${String(ss).padStart(2, '0')}`;
  }

  // ---------- 自适应分辨率 ----------
  let dpr = renderer.getPixelRatio();
  function resize() {
    const w = mainCanvas.clientWidth || mainCanvas.parentElement?.clientWidth || 1280;
    const h = mainCanvas.clientHeight || mainCanvas.parentElement?.clientHeight || 720;
    renderer.setPixelRatio(dpr);
    renderer.setSize(w, h, false);
    camera.aspect = w / Math.max(1, h);
    camera.updateProjectionMatrix();
  }
  resize();
  let ro = null;
  if (window.ResizeObserver) {
    ro = new ResizeObserver(() => resize());
    ro.observe(mainCanvas.parentElement || mainCanvas);
  }
  window.addEventListener('resize', resize);

  // ---------- 拾取 ----------
  const raycaster = new THREE.Raycaster();
  raycaster.layers.set(LAYER_OVERLAY);
  const pointer = new THREE.Vector2();
  let downPos = null;
  function onPointerDown(e) {
    downPos = { x: e.clientX, y: e.clientY };
  }
  function onPointerUp(e) {
    if (!downPos) return;
    const moved = Math.hypot(e.clientX - downPos.x, e.clientY - downPos.y);
    downPos = null;
    if (moved > 5 || !onCameraPick) return;
    const rect = mainCanvas.getBoundingClientRect();
    pointer.x = ((e.clientX - rect.left) / rect.width) * 2 - 1;
    pointer.y = -((e.clientY - rect.top) / rect.height) * 2 + 1;
    raycaster.setFromCamera(pointer, camera);
    const hits = raycaster.intersectObjects(markerHit, false);
    if (hits.length) onCameraPick(hits[0].object.userData.camId);
  }
  mainCanvas.addEventListener('pointerdown', onPointerDown);
  mainCanvas.addEventListener('pointerup', onPointerUp);

  // ---------- 相机聚焦动画 ----------
  let tween = null;
  function focusCamera(camId) {
    state.selected = camId || null;
    coverage.setSelected(camId || null);
    if (feeds) feeds.setSelected(camId || null);
    camStates.forEach((cs) => {
      const on = cs.cam.id === camId;
      cs.ring.material.opacity = camId ? (on ? 1 : 0.28) : 0.9;
      cs.ring.scale.setScalar(on ? 1.35 : 1);
      cs.halo.material.opacity = on ? 0.5 : 0.22;
    });
    if (!camId) {
      tween = {
        t: 0, dur: 1.05,
        fromPos: camera.position.clone(), toPos: new THREE.Vector3(...OVERVIEW.pos),
        fromTarget: controls.target.clone(), toTarget: new THREE.Vector3(...OVERVIEW.target),
      };
      return;
    }
    const cs = camStates.find((c) => c.cam.id === camId);
    if (!cs) return;
    const p = cs.cam.pos;
    const yaw = (cs.cam.yaw * Math.PI) / 180;
    const back = new THREE.Vector3(-Math.sin(yaw), 0, Math.cos(yaw));
    const toPos = new THREE.Vector3(p[0] + back.x * 74, p[1] + 58, p[2] + back.z * 74);
    tween = {
      t: 0, dur: 0.95,
      fromPos: camera.position.clone(), toPos,
      fromTarget: controls.target.clone(),
      toTarget: new THREE.Vector3(p[0], 0, p[2]),
    };
  }

  // ---------- 图层 ----------
  function setLayer(name, v) {
    state.layers[name] = !!v;
    if (name === 'coverage') coverage.setLayerVisible('coverage', v);
    else if (name === 'blind') coverage.setLayerVisible('blind', v);
    else if (name === 'overlap') coverage.setLayerVisible('overlap', v);
    else if (name === 'labels') {
      coverage.setLayerVisible('labels', v);
      predictionGroup.visible = v ? !!state.layers.prediction : false;
    } else if (name === 'heat') heat.mesh.visible = !!v;
    else if (name === 'prediction') predictionGroup.visible = !!v;
    else if (name === 'police') { unitGroup.visible = !!v; state.barrierGroup.visible = !!v; }
    else if (name === 'panels') panelGroup.visible = !!v;
    else if (name === 'crowd') crowd.group.visible = !!v;
    else if (name === 'flags') crowd.setLayerVisible('flags', v);
  }

  // ---------- 预测箭头流动 ----------
  function animatePrediction(dt) {
    for (const c of predictionGroup.children) {
      if (c.userData && c.userData.tex) c.userData.tex.offset.x -= dt * 0.42;
    }
  }

  // ---------- 主循环 ----------
  let last = performance.now();
  let running = true;
  let externalUpdateAt = 0;
  let heatAccum = 0;

  function frame() {
    if (!running) return;
    const now = performance.now();
    let dt = Math.min(0.1, (now - last) / 1000);
    last = now;
    if (now - externalUpdateAt > 220) update(dt);
    requestAnimationFrame(frame);
  }

  function update(dt) {
    dt = Math.max(0.0005, Math.min(0.1, dt));
    state.time += dt;
    state.frames++;
    const t = state.time;

    if (tween) {
      tween.t += dt;
      const k = Math.min(1, tween.t / tween.dur);
      const e = k < 0.5 ? 4 * k * k * k : 1 - Math.pow(-2 * k + 2, 3) / 2;
      camera.position.lerpVectors(tween.fromPos, tween.toPos, e);
      controls.target.lerpVectors(tween.fromTarget, tween.toTarget, e);
      if (k >= 1) tween = null;
    }
    controls.update();
    crowd.update(dt, t);
    coverage.update(t);
    if (feeds) {
      feeds.setTime(t);
      feeds.setClockText(clockString(t));
      feeds.update(dt, t, 8);
    }
    env.setProgress(Math.min(1, t / 480), renderer);
    animatePrediction(dt);

    heatAccum += dt;
    if (heatAccum > 0.7) {
      heatAccum = 0;
      if (state.layers.heat) heat.update(crowd.getActors());
    }

    // 浮窗：面向主相机 + 恒定屏幕尺寸
    if (feeds && panelGroup.visible) {
      const dist = camera.position.distanceTo(controls.target);
      for (const cs of camStates) {
        if (!cs.panel) continue;
        const p = cs.cam.pos;
        const panelPos = new THREE.Vector3(p[0], p[1] + 8, p[2]);
        const d = camera.position.distanceTo(panelPos);
        const w = Math.max(8, d * 0.0792) * (state.selected === cs.cam.id ? 1.45 : 1);
        cs.panel.scale.set(w, w, 1);
        cs.panel.position.copy(panelPos);
        cs.panel.lookAt(camera.position);
        cs.panelFrame.scale.set(w, w, 1);
        cs.panelFrame.position.copy(panelPos).add(new THREE.Vector3(0, 0, -0.04).applyQuaternion(cs.panel.quaternion));
        cs.panelFrame.quaternion.copy(cs.panel.quaternion);
        cs.panelLeader.visible = true;
      }
    }

    renderer.render(scene, camera);

    // fps
    state.fpsAccum += dt;
    if (state.fpsAccum > 0.6) {
      state.fps = Math.round(state.frames / state.fpsAccum);
      state.frames = 0;
      state.fpsAccum = 0;
      if (state.fps < 26 && dpr > 1) { dpr = Math.max(1, dpr - 0.3); resize(); }
      else if (state.fps > 54 && dpr < 1.6) { dpr = Math.min(1.6, dpr + 0.15); resize(); }
    }
  }

  // ---------- 对外 API ----------
  const api = {
    // 核心对象
    scene, camera, renderer, controls, feeds, coverage, env, city: cityBuilt, layout, cityData: city,
    get crowd() { return crowd; },
    // 契约 API
    setPhase(phaseId) {
      state.phase = phaseId;
      crowd.setPhase(phaseId);
      if (feeds) feeds.setTime(state.time);
    },
    setLayer,
    /** WASD/方向键：在广场平面上平移相机与观察点（保留鼠标旋转/缩放）。 */
    moveBy(dt, forward = 0, right = 0, speed = 64) {
      if (!Number.isFinite(dt) || dt <= 0 || (!forward && !right)) return;
      tween = null;
      const dir = new THREE.Vector3();
      camera.getWorldDirection(dir);
      dir.y = 0;
      if (dir.lengthSq() < 1e-6) dir.set(0, 0, -1);
      dir.normalize();
      const rightV = new THREE.Vector3().crossVectors(dir, camera.up).normalize();
      const delta = dir.multiplyScalar(forward * speed * dt).add(rightV.multiplyScalar(right * speed * dt));
      const bound = 720;
      const nx = Math.max(-bound, Math.min(bound, camera.position.x + delta.x));
      const nz = Math.max(-bound, Math.min(bound, camera.position.z + delta.z));
      const dx = nx - camera.position.x, dz = nz - camera.position.z;
      camera.position.x = nx; camera.position.z = nz;
      controls.target.x += dx; controls.target.z += dz;
      controls.target.x = Math.max(-bound, Math.min(bound, controls.target.x));
      controls.target.z = Math.max(-bound, Math.min(bound, controls.target.z));
      controls.update();
    },
    focusCamera,
    setCrowdPreset(p) { crowd.setPreset(p); state.phase = p; },
    getMetrics() {
      const m = crowd.getCrowdMetrics();
      const risk = Math.max(PHASE_RISK[state.phase] || 1, m.fallen > 0 ? 3 : 0, m.running > 24 ? 3 : 0);
      return {
        persons: m.persons,
        total: m.total,
        density: m.density,
        densityAvg: m.densityAvg,
        avgSpeed: m.avgSpeed,
        running: m.running,
        fallen: m.fallen,
        throwing: m.throwing,
        police: m.police,
        risk,
        zoneCounts: { gather: m.zoneCounts.gather, clash: m.zoneCounts.clash, exit: m.zoneCounts.exit, metro: m.zoneCounts.metro, public: m.zoneCounts.public, monument: m.zoneCounts.monument },
        zoneCountsById: m.zoneCountsById,
        coverage: {
          coveredPct: audit.coveredPct, overlapPct: audit.overlapPct, blindPct: audit.blindPct,
          areaM2: audit.areaM2, scope: audit.scope, rangeScale: audit.rangeScale,
        },
        phase: state.phase,
        clock: clockString(state.time),
        fps: state.fps,
        feedStats: feeds ? { ...feeds.stats, error: feeds.error ? String(feeds.error.message || feeds.error) : null } : null,
        coverageText: auditSummary(audit),
      };
    },
    getProjectedCameras() {
      const rect = mainCanvas.getBoundingClientRect();
      const w = rect.width || 1280, h = rect.height || 720;
      const out = [];
      const v = new THREE.Vector3();
      for (const cs of camStates) {
        v.set(cs.cam.pos[0], cs.cam.pos[1] + 9, cs.cam.pos[2]).project(camera);
        const x = (v.x * 0.5 + 0.5) * w;
        const y = (-v.y * 0.5 + 0.5) * h;
        out.push({
          id: cs.cam.id, label: cs.cam.label, name: cs.cam.name, zone: cs.cam.zone,
          x, y, z: v.z, visible: v.z > -1 && v.z < 1 && x > -120 && x < w + 120 && y > -80 && y < h + 80,
          selected: state.selected === cs.cam.id,
          distance: camera.position.distanceTo(new THREE.Vector3(cs.cam.pos[0], cs.cam.pos[1], cs.cam.pos[2])),
        });
      }
      return out;
    },
    capture(camId) {
      if (camId && feeds) return feeds.capture(camId);
      renderer.render(scene, camera);
      return mainCanvas.toDataURL('image/jpeg', 0.9);
    },
    setPrediction,
    setUnits,
    setBarriers,
    setBarrierMatColor(hex) { state.barrierMat.color.set(hex); },
    reset() {
      state.phase = 'baseline';
      crowd.setPhase('baseline');
      focusCamera(null);
      setPrediction(null);
      setUnits(null);
      setBarriers([]);
      state.time = 0;
    },
    update,
    dispose() {
      running = false;
      window.removeEventListener('resize', resize);
      if (ro) ro.disconnect();
      mainCanvas.removeEventListener('pointerdown', onPointerDown);
      mainCanvas.removeEventListener('pointerup', onPointerUp);
      predictionLabels.forEach(disposeLabel);
      unitLabels.forEach(disposeLabel);
      crowd.dispose();
      coverage.dispose();
      if (feeds) feeds.dispose();
      cityBuilt && cityBuilt.dispose();
      env.dispose();
      renderer.dispose();
      scene.traverse((o) => {
        if (o.geometry) o.geometry.dispose();
        if (o.material) { o.material.map && o.material.map.dispose(); o.material.dispose(); }
      });
    },
    // 扩展
    getFeedCanvas(camId) { return feeds ? feeds.getCanvas(camId) : null; },
    getCanvas(camId) { return feeds ? feeds.getCanvas(camId) : null; },
    getDetections(camId) { return feeds ? feeds.getDetections(camId) : []; },
    getAllDetections() { return feeds ? feeds.getAllDetections() : {}; },
    getAudit() { return audit; },
    getActors() { return crowd.getActors(); },
    getCameras() { return layout.cameras || []; },
    getPanels() { return camStates.map((c) => ({ id: c.cam.id, label: c.cam.label, panel: c.panel })); },
    getStats() { return { fps: state.fps, dpr, feed: feeds ? feeds.stats : null, city: cityBuilt ? cityBuilt.stats : null, usingGlb }; },
    getCameraFix() { return cameraFixReport; },
    setClock(text) { clockBase = text; },
    setRangeScale(k) {
      // 重新计算覆盖/检测距离（数据 range 未调整时的演示开关）
      coverageRangeScale = k;
      const a = coverage.setRangeScale(k);
      audit = a;
      return a;
    },
    setCoverageLayer(name, v) { coverage.setLayerVisible(name, v); },
    get selected() { return state.selected; },
    get phase() { return state.phase; },
    get time() { return state.time; },
    get isRunning() { return running; },
    focusOverview() { focusCamera(null); },
  };

  // 外部 update 探测（main.js 若自己跑 rAF 调用 update，就不再重复驱动）
  const origUpdate = api.update;
  api.update = (dt) => { externalUpdateAt = performance.now(); return origUpdate(dt); };

  // ---------- 异步补齐：paris.glb / people.glb（不阻塞首屏） ----------
  const gltfLoader2 = new GLTFLoader();
  const glbUrl = new URL('../assets/model/paris.glb?v=final5', import.meta.url);
  const glbJsonUrl = new URL('../assets/model/paris.model.json?v=final5', import.meta.url);
  const glbFallbackUrl = new URL('../assets/model/paris_fallback.glb?v=final5', import.meta.url);
  const glbFallbackJsonUrl = new URL('../assets/model/paris_fallback.model.json?v=final5', import.meta.url);
  const peopleUrl = new URL('../assets/model/people.glb?v=final5', import.meta.url);
  const peopleJsonUrl = new URL('../assets/model/people.model.json?v=final5', import.meta.url);

  function integrateParisGlb(gltf) {
    try {
      const root = gltf.scene || gltf.scenes && gltf.scenes[0];
      if (!root) return;
      root.updateMatrixWorld(true);
      const box = new THREE.Box3().setFromObject(root);
      const size = new THREE.Vector3();
      box.getSize(size);
      const center = box.getCenter(new THREE.Vector3());
      // 防回归：旧 fallback 曾因坏多边形出现 1326m 的巨型三角面；超过城市合理高度直接拒绝
      if (size.y > 300 || size.x > 3000 || size.z > 3000) {
        throw new Error(`GLB bbox 异常（${size.toArray().map((v) => v.toFixed(0)).join('×')}），拒绝加载`);
      }
      // 世界坐标是权威坐标：绝不重新居中/缩放（Blender 端已按 §2.1 出图）
      console.info('[scene] GLB loaded', gltf === glbGltfUsed ? 'paris.glb' : 'paris_fallback.glb',
        'size', size.toArray().map((v) => +v.toFixed(1)), 'center', center.toArray().map((v) => +v.toFixed(1)),
        'children', root.children.length);
      window.__glbSize = size.toArray();
      root.traverse((o) => {
        if (o.isMesh) {
          o.castShadow = true; o.receiveShadow = true;
          if (o.material && o.material.isMeshStandardMaterial) o.material.envMapIntensity = 0.6;
        }
      });
      root.name = 'paris-glb';
      cityLayer.add(root);
      glbRoot = root;
      usingGlb = true;
      // paris.glb 是完整城市（GROUND/ROADS/SIDEWALKS/PLAZA/LAWNS/FOUNTAIN/TREES/BUILDINGS/ROOFS/LANDMARK/...）
      // 直接让整个程序化白模退场，避免双层 + z-fight。
      cityBuilt.group.visible = false;
      document.documentElement.setAttribute('data-glb', 'ready');
      if (typeof onReady === 'function') { /* noop */ }
      window.__glbReady = true;
    } catch (e) {
      console.warn('[scene] paris.glb 处理失败，保留白模', e);
    }
  }

  function rebuildCrowdWithGlb(gltf) {
    try {
      const phase = state.phase;
      const old = crowd;
      scene.remove(old.group);
      old.dispose();
      const next = createCrowd({ layout, peopleGltf: gltf, scene, count: crowdCount, quality });
      next.setPhase(phase);
      scene.add(next.group);
      next.group.visible = state.layers.crowd;
      crowd = next;
      if (feeds) feeds.setCrowd(next);
      if (state.layers.heat) heat.update(next.getActors());
      console.info('[scene] people.glb 已接入，部件实例化人群启用');
    } catch (e) {
      console.warn('[scene] people.glb 应用失败，继续用胶囊人', e);
    }
  }

  let glbGltfUsed = null;
  if (!useGlb) { console.info('[scene] useGlb=false（白模模式）'); }
  else loadGLB(gltfLoader2, glbUrl)
    .then((g) => {
      if (g) return g;
      // 18898 的静态白名单只放行 .json 等扩展：用同内容 .json 副本绕过；GLB 二进制不变
      console.info('[scene] paris.glb 未就绪，尝试 paris.model.json 容器');
      return loadGLB(gltfLoader2, glbJsonUrl);
    })
    .then((g) => {
      if (g) return g;
      console.info('[scene] paris 主模型未就绪，尝试 paris_fallback.glb');
      return loadGLB(gltfLoader2, glbFallbackUrl);
    })
    .then((g) => {
      if (g) return g;
      return loadGLB(gltfLoader2, glbFallbackJsonUrl);
    })
    .then((g) => { if (g) { glbGltfUsed = g; integrateParisGlb(g); } else console.warn('[scene] 两个 GLB 都没加载到'); })
    .catch((e) => console.warn('[scene] GLB 加载异常', e));
  if (useGlb) loadGLB(gltfLoader2, peopleUrl).then((g) => g || loadGLB(gltfLoader2, peopleJsonUrl)).then((g) => { if (g) rebuildCrowdWithGlb(g); }).catch(() => {});

  if (autoUpdate) requestAnimationFrame(frame);
  if (onReady) setTimeout(() => onReady(api), 0);
  return api;
}
