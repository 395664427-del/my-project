/**
 * coverage.js — 摄像头地面覆盖 / 重叠 / 盲区（真遮挡，不是手画）
 *
 * 算法（契约 §2.5 + Lead 建议）：
 *  1) 每台相机按 yaw/pitch/fovV/aspect + range 求「地面可视足迹」多边形：
 *     采样视口边界射线，ray-plane 求交；pitch 浅（上边缘朝天空）时用 range 圆盘截断，
 *     不会退化成无限远。
 *  2) 2m 栅格覆盖审计：只统计公共可通行区（city.areas 广场/铺装/绿地 + layout.zones，
 *     扣掉水面/建筑/道路以外），每格把中心点投到相机 NDC 判 |x|,|y|<=1、距离<=range，
 *     再做「线段—建筑多边形」遮挡测试（空间哈希预筛 + 射线高度 vs 建筑高度）。
 *  3) layout.blindSpots 标定的硬盲区强制为盲（来自街具/地下入口等非建筑遮挡体）。
 *  4) 覆盖格 / 重叠格（>=2 路）/ 盲区格（0 路）分别做合并网格 + 边界描边；
 *     盲区做 BFS 连通聚类 + 凸包 + 编号/命名标签。
 *  5) 输出审计数字 {coveredPct, overlapPct, blindPct, areaM2}。
 */
import * as THREE from 'three';
import {
  pointInPoly, polyBBox, clipPolyToRect, convexHull, polygonGeometry,
  segHitsPoly, segPolyTs, mulberry32,
} from './scene/geo.js';
import { makeLabelSprite, disposeLabel } from './scene/labels.js';
import { mergeGeometries } from 'three/addons/utils/BufferGeometryUtils.js';

export const LAYER_OVERLAY = 2;

export const CAMERA_COLORS = [
  '#0A59F7', '#00A0C6', '#7326FF', '#2E7CF6', '#0E8F7E', '#5B6CFF', '#1F6FE8', '#D9822B',
];
const COLORS = {
  camera: CAMERA_COLORS,
  overlap: '#7326FF',
  blind: '#E84026',
  audit: '#7C8899',
};

/** 紫色斜线（重叠区用斜线，和盲区红斜线区分开） */
function makeOverlapHatch() {
  const c = document.createElement('canvas');
  c.width = c.height = 64;
  const ctx = c.getContext('2d');
  ctx.strokeStyle = '#7326FF';
  ctx.lineWidth = 1.9;
  for (let i = -64; i < 128; i += 26) {
    ctx.beginPath(); ctx.moveTo(i, 64); ctx.lineTo(i + 64, 0); ctx.stroke();
  }
  const t = new THREE.CanvasTexture(c);
  t.wrapS = t.wrapT = THREE.RepeatWrapping;
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

/* ---------------- 相机基向量 ---------------- */
export function cameraBasis(cam) {
  const yaw = (cam.yaw * Math.PI) / 180;
  const pitch = (cam.pitch * Math.PI) / 180;
  const cp = Math.cos(pitch);
  const f = new THREE.Vector3(Math.sin(yaw) * cp, Math.sin(pitch), -Math.cos(yaw) * cp);
  const r = new THREE.Vector3(f.z, 0, -f.x).normalize();
  if (r.lengthSq() < 1e-6) r.set(1, 0, 0);
  const u = new THREE.Vector3().crossVectors(r, f).normalize();
  const fovV = (cam.fovV * Math.PI) / 180;
  return {
    f, r, u,
    tanV: Math.tan(fovV / 2),
    tanH: Math.tan(fovV / 2) * (cam.aspect || 16 / 9),
    pos: new THREE.Vector3(cam.pos[0], cam.pos[1], cam.pos[2]),
    range: cam.range || 60,
  };
}

/**
 * 视口边界采样 → 地面足迹多边形（XZ）。
 * 上边缘朝天空时用 range 圆盘截断；返回 {poly, corners, degenerate}
 */
export function computeFootprint(cam, rangeScale = 1) {
  const bs = cameraBasis(cam);
  const range = bs.range * rangeScale;
  const h = bs.pos.y;
  const R = Math.sqrt(Math.max(0.25, range * range - h * h));
  const pts = [];
  const corners = [];
  const N = 8;
  const dirs = [];
  // 上边 (v=+1)：u -1→+1；右边；下边 (v=-1)；左边
  for (let i = 0; i < N; i++) { const u = -1 + (2 * i) / N; dirs.push([u, 1]); }
  for (let i = 0; i < N; i++) { const v = 1 - (2 * i) / N; dirs.push([1, v]); }
  for (let i = 0; i < N; i++) { const u = 1 - (2 * i) / N; dirs.push([u, -1]); }
  for (let i = 0; i < N; i++) { const v = -1 + (2 * i) / N; dirs.push([-1, v]); }

  const resolve = (u, v) => {
    const d = new THREE.Vector3()
      .copy(bs.f)
      .addScaledVector(bs.r, u * bs.tanH)
      .addScaledVector(bs.u, v * bs.tanV)
      .normalize();
    if (d.y < -1e-4) {
      const t = -bs.pos.y / d.y;
      if (t <= range) {
        return [bs.pos.x + d.x * t, bs.pos.z + d.z * t];
      }
    }
    // 射程圆盘截断（射线打到天空/超距）
    const hl = Math.hypot(d.x, d.z) || 1;
    return [bs.pos.x + (d.x / hl) * R, bs.pos.z + (d.z / hl) * R];
  };

  for (const [u, v] of dirs) pts.push(resolve(u, v));
  corners.push(resolve(-1, 1), resolve(1, 1), resolve(1, -1), resolve(-1, -1));

  // 去掉相邻重复点（极浅 pitch 时可能出现同点）
  const out = [];
  for (const p of pts) {
    const prev = out[out.length - 1];
    if (!prev || Math.hypot(p[0] - prev[0], p[1] - prev[1]) > 0.15) out.push(p);
  }
  if (out.length > 2 && Math.hypot(out[0][0] - out[out.length - 1][0], out[0][1] - out[out.length - 1][1]) < 0.15) out.pop();
  return { poly: out, corners, range, R, basis: bs };
}

/** 单个地面点是否在相机视锥内（NDC 测试 + 距离） */
export function pointInCameraView(bs, x, y, z, range) {
  const dx = x - bs.pos.x, dy = y - bs.pos.y, dz = z - bs.pos.z;
  const vz = dx * bs.f.x + dy * bs.f.y + dz * bs.f.z;
  if (vz <= 0.3) return false;
  const vx = dx * bs.r.x + dz * bs.r.z;
  const vy = dx * bs.u.x + dy * bs.u.y + dz * bs.u.z;
  if (Math.abs(vx) / vz > bs.tanH) return false;
  if (Math.abs(vy) / vz > bs.tanV) return false;
  if (dx * dx + dy * dy + dz * dz > range * range) return false;
  return true;
}

/* ---------------- 遮挡 ---------------- */
function makeOcclusionTest(camPos, occluders, ignoreSet) {
  return (tx, tz) => {
    const ax = camPos[0], az = camPos[2];
    let blocked = false;
    occluders.query(ax, az, tx, tz, (item) => {
      if (ignoreSet && ignoreSet.has(item.id)) return;
      const b = item.bbox;
      if (Math.max(ax, tx) < b.minX || Math.min(ax, tx) > b.maxX) return;
      if (Math.max(az, tz) < b.minZ || Math.min(az, tz) > b.maxZ) return;
      if (!segHitsPoly(item.poly, ax, az, tx, tz, b)) return;
      const ts = segPolyTs(item.poly, ax, az, tx, tz);
      if (!ts.length) {
        // 起点在建筑内（相机贴墙安装）→ 忽略
        if (pointInPoly(item.poly, ax, az)) return;
        return;
      }
      for (const t of ts) {
        const y = camPos[1] * (1 - t); // 射线在交点处的高度（目标是地面）
        if (y < item.height) { blocked = true; return false; }
      }
    });
    return blocked;
  };
}

/* ---------------- 斜线填充贴图 ---------------- */
function makeHatchTexture(color = '#E84026', size = 64, lineW = 2.4, gap = 22) {
  const c = document.createElement('canvas');
  c.width = size; c.height = size;
  const ctx = c.getContext('2d');
  ctx.strokeStyle = color;
  ctx.lineWidth = lineW;
  ctx.lineCap = 'butt';
  for (let i = -size; i < size * 2; i += gap) {
    ctx.beginPath();
    ctx.moveTo(i, size);
    ctx.lineTo(i + size, 0);
    ctx.stroke();
  }
  const tex = new THREE.CanvasTexture(c);
  tex.wrapS = tex.wrapT = THREE.RepeatWrapping;
  tex.colorSpace = THREE.SRGBColorSpace;
  tex.anisotropy = 4;
  return tex;
}

/* ---------------- 栅格工具 ---------------- */
function boundarySegments(grid, nx, nz, ox, oz, cell) {
  const segs = [];
  const has = (ix, iz) => ix >= 0 && iz >= 0 && ix < nx && iz < nz && grid[ix + iz * nx] === 1;
  for (let iz = 0; iz < nz; iz++) {
    for (let ix = 0; ix < nx; ix++) {
      if (grid[ix + iz * nx] !== 1) continue;
      const x0 = ox + ix * cell, x1 = x0 + cell;
      const z0 = oz + iz * cell, z1 = z0 + cell;
      if (!has(ix, iz - 1)) segs.push([x0, z0, x1, z0]);
      if (!has(ix, iz + 1)) segs.push([x0, z1, x1, z1]);
      if (!has(ix - 1, iz)) segs.push([x0, z0, x0, z1]);
      if (!has(ix + 1, iz)) segs.push([x1, z0, x1, z1]);
    }
  }
  return segs;
}

function segmentsGeometry(segs, y) {
  const pos = [];
  for (const s of segs) pos.push(s[0], y, s[1], s[2], y, s[3]);
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
  return g;
}

function cellsToQuads(cells, nx, ox, oz, cell) {
  const quads = [];
  for (const idx of cells) {
    const ix = idx % nx, iz = (idx / nx) | 0;
    quads.push([ox + ix * cell, oz + iz * cell, ox + (ix + 1) * cell, oz + (iz + 1) * cell]);
  }
  return quads;
}

function labelLoopAnchors(cellList, nx, ox, oz, cell) {
  // 最大内切近似：离质心最近的格子中心
  let cx = 0, cz = 0;
  for (const idx of cellList) {
    const ix = idx % nx, iz = (idx / nx) | 0;
    cx += ox + (ix + 0.5) * cell; cz += oz + (iz + 0.5) * cell;
  }
  cx /= cellList.length; cz /= cellList.length;
  return [cx, cz];
}

/**
 * @param {object} p {layout, city, rangeScale, cellSize, y}
 */
export function createCoverageLayer({ layout, city, rangeScale = 1, water = [] }) {
  const group = new THREE.Group();
  group.name = 'coverage';
  const cell = 2.0;
  const cameras = layout.cameras || [];
  const zones = (layout.zones || []).filter((z) => z.poly && z.poly.length > 2);
  const blindSpots = (layout.blindSpots || []).filter((b) => b.poly && b.poly.length > 2);

  // ---------- 审计域：真实广场 polygon（layout.meta.plazaPoly） ----------
  // 分母 = 广场面积（约 14,441 ㎡）；人行道/道路只画覆盖足迹，不进入分母。
  // 审计域优先 auditPoly（真实广场+人行区拟合的旋转矩形，约 27,766㎡）
  const plazaPoly = (layout.meta && (layout.meta.auditPoly || layout.meta.plazaPoly))
    || ((city && (city.areas || []).find((a) => a.kind === 'plaza')) || {}).poly
    || null;
  const domainPolys = plazaPoly ? [plazaPoly] : [[[-120, -80], [120, -80], [120, 80], [-120, 80]]];
  const auditScopeText = layout.meta && layout.meta.auditPoly ? 'audit-poly' : plazaPoly ? 'plaza-poly' : 'fallback-rect';
  let bx = polyBBox(domainPolys.flat());
  bx.minX -= 8; bx.minZ -= 8; bx.maxX += 8; bx.maxZ += 8;
  const nx = Math.ceil((bx.maxX - bx.minX) / cell);
  const nz = Math.ceil((bx.maxZ - bx.minZ) / cell);
  const ox = bx.minX, oz = bx.minZ;
  const N = nx * nz;

  const walk = new Uint8Array(N);
  const forced = new Uint8Array(N);
  const count = new Uint8Array(N);
  const mask = new Uint16Array(N);
  const camCells = cameras.map(() => []);
  const waterPolys = water.slice();

  let walkable = 0;
  const rnd = mulberry32(7);

  function buildWalkable(occluders, isBuilding) {
    for (let iz = 0; iz < nz; iz++) {
      for (let ix = 0; ix < nx; ix++) {
        const idx = ix + iz * nx;
        const x = ox + (ix + 0.5) * cell, z = oz + (iz + 0.5) * cell;
        let inDomain = false;
        for (const p of domainPolys) { if (pointInPoly(p, x, z)) { inDomain = true; break; } }
        if (!inDomain) continue;
        if (waterPolys.some((p) => pointInPoly(p, x, z))) continue;
        if (isBuilding && isBuilding(x, z)) continue;
        walk[idx] = 1;
        walkable++;
        if (blindSpots.some((b) => pointInPoly(b.poly, x, z))) forced[idx] = 1;
      }
    }
  }

  // ---------- 3D 图层容器 ----------
  const layers = {};
  function makeLayer(name) {
    const g = new THREE.Group();
    g.name = 'coverage-' + name;
    layers[name] = g;
    group.add(g);
    return g;
  }
  const gCover = makeLayer('coverage');
  const gOverlap = makeLayer('overlap');
  const gBlind = makeLayer('blind');
  const gLabels = makeLayer('labels');
  const gAudit = makeLayer('audit');

  const fillMats = [];
  const footMeshes = cameras.map((cam, i) => {
    const color = new THREE.Color(COLORS.camera[i % COLORS.camera.length]);
    const mat = new THREE.MeshBasicMaterial({
      color, transparent: true, opacity: 0.0, depthWrite: false,
      side: THREE.DoubleSide, blending: THREE.NormalBlending,
    });
    fillMats.push(mat);
    const mat2 = new THREE.LineBasicMaterial({ color, transparent: true, opacity: 0.5, depthWrite: false, toneMapped: false });
    const mesh = new THREE.Mesh(new THREE.BufferGeometry(), mat);
    mesh.name = 'coverage-' + cam.id;
    mesh.renderOrder = 8;
    const line = new THREE.LineLoop(new THREE.BufferGeometry(), mat2);
    line.renderOrder = 9;
    const cone = new THREE.LineSegments(new THREE.BufferGeometry(),
      new THREE.LineBasicMaterial({ color, transparent: true, opacity: 0, depthWrite: false, toneMapped: false }));
    cone.renderOrder = 10;
    gCover.add(mesh); gCover.add(line); gCover.add(cone);
    return { mesh, line, cone, mat, mat2, cam };
  });

  // 重叠
  const overlapMat = new THREE.MeshBasicMaterial({
    color: COLORS.overlap, transparent: true, opacity: 0.0, depthWrite: false, side: THREE.DoubleSide,
  });
  const overlapMesh = new THREE.Mesh(new THREE.BufferGeometry(), overlapMat);
  overlapMesh.renderOrder = 11;
  const overlapMat2 = new THREE.LineBasicMaterial({ color: COLORS.overlap, transparent: true, opacity: 0.72, depthWrite: false, toneMapped: false });
  const overlapLine = new THREE.LineSegments(new THREE.BufferGeometry(), overlapMat2);
  overlapLine.renderOrder = 12;
  const overlapHatchTex = makeOverlapHatch();
  const overlapHatchMat = new THREE.MeshBasicMaterial({ map: overlapHatchTex, transparent: true, opacity: 0.10, depthWrite: false, side: THREE.DoubleSide, color: 0xffffff });
  const overlapHatch = new THREE.Mesh(new THREE.BufferGeometry(), overlapHatchMat);
  overlapHatch.renderOrder = 11.5;
  gOverlap.add(overlapMesh); gOverlap.add(overlapLine); gOverlap.add(overlapHatch);

  // 盲区
  const hatchTex = makeHatchTexture('#E84026', 64, 2.6, 21);
  const blindMat = new THREE.MeshBasicMaterial({
    color: COLORS.blind, transparent: true, opacity: 0.045, depthWrite: false, side: THREE.DoubleSide,
  });
  const blindHatchMat = new THREE.MeshBasicMaterial({
    map: hatchTex, transparent: true, opacity: 0.22, depthWrite: false, side: THREE.DoubleSide,
    color: 0xffffff, blending: THREE.NormalBlending,
  });
  const blindMesh = new THREE.Mesh(new THREE.BufferGeometry(), blindMat);
  const blindHatch = new THREE.Mesh(new THREE.BufferGeometry(), blindHatchMat);
  blindMesh.renderOrder = 13; blindHatch.renderOrder = 14;
  const blindMat2 = new THREE.LineBasicMaterial({ color: COLORS.blind, transparent: true, opacity: 0.78, depthWrite: false, toneMapped: false });
  const blindLine = new THREE.LineSegments(new THREE.BufferGeometry(), blindMat2);
  blindLine.renderOrder = 15;
  gBlind.add(blindMesh); gBlind.add(blindHatch); gBlind.add(blindLine);

  // 审计范围虚线
  const auditMat = new THREE.LineDashedMaterial({ color: COLORS.audit, dashSize: 6, gapSize: 5, transparent: true, opacity: 0.5, depthWrite: false, toneMapped: false });
  const auditLine = new THREE.LineSegments(new THREE.BufferGeometry(), auditMat);
  auditLine.renderOrder = 7;
  gAudit.add(auditLine);

  let labelSprites = [];
  let footprints = [];
  let audit = null;
  let selected = null;
  let time = 0;
  let scale = rangeScale;
  let lastOccluders = null;
  let lastIsBuilding = null;

  function clearGroup(g, keep = 0) {
    for (let i = g.children.length - 1; i >= keep; i--) {
      const c = g.children[i];
      g.remove(c);
      c.geometry && c.geometry.dispose();
    }
  }

  function computeAll(occluders, isBuilding) {
    lastOccluders = occluders; lastIsBuilding = isBuilding;
    // 重置
    count.fill(0); mask.fill(0);
    walk.fill(0); forced.fill(0);
    for (const a of camCells) a.length = 0;
    walkable = 0;
    footprints = [];
    labelSprites.forEach(disposeLabel);
    labelSprites = [];
    clearGroup(gLabels);
    clearGroup(gAudit);

    buildWalkable(occluders, isBuilding);

    // ---- 每台相机的足迹 ----
    footprints = cameras.map((cam) => computeFootprint(cam, scale));

    // ---- 每台相机遮挡器忽略集（贴墙安装的宿主建筑） ----
    const camIgnore = cameras.map((cam) => {
      const set = new Set();
      if (!occluders) return set;
      occluders.query(cam.pos[0], cam.pos[2], cam.pos[0] + 0.01, cam.pos[2] + 0.01, (item) => {
        if (pointInPoly(item.poly, cam.pos[0], cam.pos[2])) set.add(item.id);
      });
      return set;
    });

    // ---- 逐格覆盖 ----
    for (let i = 0; i < cameras.length; i++) {
      const cam = cameras[i];
      const bs = footprints[i].basis;
      const range = footprints[i].range;
      const test = occluders ? makeOcclusionTest(cam.pos, occluders, camIgnore[i]) : () => false;
      const bbf = polyBBox(footprints[i].poly);
      const ix0 = Math.max(0, Math.floor((bbf.minX - ox) / cell));
      const ix1 = Math.min(nx - 1, Math.floor((bbf.maxX - ox) / cell));
      const iz0 = Math.max(0, Math.floor((bbf.minZ - oz) / cell));
      const iz1 = Math.min(nz - 1, Math.floor((bbf.maxZ - oz) / cell));
      const bit = 1 << i;
      for (let iz = iz0; iz <= iz1; iz++) {
        for (let ix = ix0; ix <= ix1; ix++) {
          const idx = ix + iz * nx;
          if (!walk[idx]) continue;
          const x = ox + (ix + 0.5) * cell, z = oz + (iz + 0.5) * cell;
          if (!pointInCameraView(bs, x, 0.05, z, range)) continue;
          if (test(x, z)) continue;
          count[idx] = Math.min(9, count[idx] + 1);
          mask[idx] |= bit;
          camCells[i].push(idx);
        }
      }
    }

    // 标定盲区强制为盲
    for (let idx = 0; idx < N; idx++) {
      if (!walk[idx]) continue;
      if (forced[idx]) { count[idx] = 0; mask[idx] = 0; }
    }

    // 重新整理每台相机的格集合（去掉被强制盲的）
    for (let i = 0; i < camCells.length; i++) {
      camCells[i] = camCells[i].filter((idx) => (mask[idx] & (1 << i)) !== 0);
    }

    // ---- 覆盖填充 / 描边 ----
    footMeshes.forEach((fm, i) => {
      const fp = footprints[i];
      const y = 0.14 + i * 0.002;
      fm.mesh.geometry.dispose();
      fm.mesh.geometry = polygonGeometry(fp.poly, y, 1);
      fm.line.geometry.dispose();
      const pts = fp.poly.map((p) => new THREE.Vector3(p[0], y + 0.02, p[1]));
      fm.line.geometry = new THREE.BufferGeometry().setFromPoints(pts);
      // 视锥线：相机 → 四角
      const seg = [];
      const cs = fp.corners;
      for (let k = 0; k < 4; k++) {
        seg.push(cameras[i].pos[0], cameras[i].pos[1], cameras[i].pos[2], cs[k][0], 0.2, cs[k][1]);
      }
      for (let k = 0; k < 4; k++) {
        const a = cs[k], b = cs[(k + 1) % 4];
        seg.push(a[0], 0.2, a[1], b[0], 0.2, b[1]);
      }
      fm.cone.geometry.dispose();
      const cg = new THREE.BufferGeometry();
      cg.setAttribute('position', new THREE.Float32BufferAttribute(seg, 3));
      fm.cone.geometry = cg;
    });

    // ---- 重叠 ----
    const overlapCells = [];
    for (let idx = 0; idx < N; idx++) if (walk[idx] && count[idx] >= 2) overlapCells.push(idx);
    const ovGrid = new Uint8Array(N);
    for (const idx of overlapCells) ovGrid[idx] = 1;
    overlapMesh.geometry.dispose();
    overlapMesh.geometry = quadsToGeo(cellsToQuads(overlapCells, nx, ox, oz, cell), 0.165, 1 / 7);
    overlapLine.geometry.dispose();
    overlapLine.geometry = segmentsGeometry(boundarySegments(ovGrid, nx, nz, ox, oz, cell), 0.17);
    overlapHatch.geometry.dispose();
    overlapHatch.geometry = quadsToGeo(cellsToQuads(overlapCells, nx, ox, oz, cell), 0.168, 1 / 5.2);

    // ---- 盲区 ----
    const blindCells = [];
    const blindGrid = new Uint8Array(N);
    for (let idx = 0; idx < N; idx++) if (walk[idx] && count[idx] === 0) { blindCells.push(idx); blindGrid[idx] = 1; }
    blindMesh.geometry.dispose();
    blindMesh.geometry = new THREE.BufferGeometry();
    blindLine.geometry.dispose();
    blindLine.geometry = new THREE.BufferGeometry();
    blindHatch.geometry.dispose();
    blindHatch.geometry = new THREE.BufferGeometry();

    // ---- 广场外的手工标定盲区（不进审计分母，只做可视化 + 标签） ----
    const externalBlind = [];
    for (const b of blindSpots) {
      const cx = b.poly.reduce((s2, p) => s2 + p[0], 0) / b.poly.length;
      const cz = b.poly.reduce((s2, p) => s2 + p[1], 0) / b.poly.length;
      if (pointInPoly(domainPolys[0], cx, cz)) continue;
      externalBlind.push(b);
      const g = polygonGeometry(b.poly, 0.2, 1 / 5.6);
      const m = new THREE.Mesh(g, blindHatchMat);
      m.renderOrder = 14;
      gBlind.add(m);
      const g2 = polygonGeometry(b.poly, 0.195, 1);
      const m2 = new THREE.Mesh(g2, blindMat);
      m2.renderOrder = 13;
      gBlind.add(m2);
      const sp = makeLabelSprite(b.id + ' ' + b.name, {
        sub: `${b.area || Math.round(clusterAreaOf(b.poly))}㎡ · ${(b.reason || '').slice(0, 18)}`,
        color: COLORS.blind, worldHeight: 3.2, fontSize: 40,
      });
      sp.position.set(cx, 6.0, cz);
      gLabels.add(sp);
      labelSprites.push(sp);
    }

    // ---- 审计域外边界 ----
    const domGrid = new Uint8Array(N);
    for (let idx = 0; idx < N; idx++) if (walk[idx]) domGrid[idx] = 1;
    const auditGeo = segmentsGeometry(boundarySegments(domGrid, nx, nz, ox, oz, cell), 0.125);
    const seg2 = auditGeo.attributes.position.array;
    const pos = [];
    for (let i = 0; i < seg2.length; i += 6) {
      // 只保留「外边界」：两侧只有一侧是 walkable 的边天然都是边界，这里全部保留但把内部洞也画成虚线
      pos.push(seg2[i], seg2[i + 1], seg2[i + 2], seg2[i + 3], seg2[i + 4], seg2[i + 5]);
    }
    auditGeo.dispose();
    const ag = new THREE.BufferGeometry();
    ag.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
    auditLine.geometry.dispose();
    auditLine.geometry = ag;
    auditLine.computeLineDistances();

    // ---- BFS 盲区聚类 ----
    const comp = new Int32Array(N).fill(-1);
    const clusters = [];
    const stack = [];
    for (let idx = 0; idx < N; idx++) {
      if (!walk[idx] || count[idx] !== 0 || comp[idx] >= 0) continue;
      const cid = clusters.length;
      const cells = [];
      stack.length = 0; stack.push(idx); comp[idx] = cid;
      while (stack.length) {
        const cur = stack.pop();
        cells.push(cur);
        const ix = cur % nx, iz = (cur / nx) | 0;
        const nb = [
          ix > 0 ? cur - 1 : -1, ix < nx - 1 ? cur + 1 : -1,
          iz > 0 ? cur - nx : -1, iz < nz - 1 ? cur + nx : -1,
        ];
        for (const n2 of nb) {
          if (n2 < 0 || comp[n2] >= 0) continue;
          if (!walk[n2] || count[n2] !== 0) continue;
          comp[n2] = cid;
          stack.push(n2);
        }
      }
      clusters.push({ cells, area: cells.length * cell * cell });
    }

    // 命名（layout.blindSpots 命中）
    const named = clusters.map((cl) => {
      const [ax, az] = labelLoopAnchors(cl.cells, nx, ox, oz, cell);
      let best = null;
      for (const b of blindSpots) {
        if (pointInPoly(b.poly, ax, az)) { best = b; break; }
      }
      if (!best) {
        // 用格中心命中率补一次
        let hit = null;
        for (const b of blindSpots) {
          let n = 0;
          for (const idx of cl.cells) {
            const ix = idx % nx, iz = (idx / nx) | 0;
            if (pointInPoly(b.poly, ox + (ix + 0.5) * cell, oz + (iz + 0.5) * cell)) n++;
          }
          if (n > cl.cells.length * 0.3) { hit = b; break; }
        }
        best = hit;
      }
      return best;
    });

    const usedNames = new Set(named.filter(Boolean).map((b) => b.id));
    let auto = 1;
    const clusterOut = clusters.map((cl, i) => {
      const b = named[i];
      const [ax, az] = labelLoopAnchors(cl.cells, nx, ox, oz, cell);
      let id = b ? b.id : null;
      if (!id) {
        do { id = 'B-' + String(blindSpots.length + auto).padStart(2, '0'); auto++; } while (usedNames.has(id));
        usedNames.add(id);
      }
      // 凸包
      const pts = [];
      for (const idx of cl.cells) {
        const ix = idx % nx, iz = (idx / nx) | 0;
        pts.push([ox + ix * cell, oz + iz * cell], [ox + (ix + 1) * cell, oz + (iz + 1) * cell]);
      }
      const hull = convexHull(pts);
      return {
        id, name: b ? b.name : '自动识别盲区', reason: b ? b.reason : '多相机视锥/遮挡叠加后未被覆盖',
        areaM2: Math.round(cl.area), cells: cl.cells.length, hull,
        center: [Math.round(ax * 10) / 10, Math.round(az * 10) / 10], matched: !!b,
        severe: cl.area > 320,
      };
    }).sort((a, b) => b.areaM2 - a.areaM2);

    // 盲区显示：命名的 layout.blindSpots 才铺红/斜线；自动聚类只画红色描边 + 编号，
    // 这样广场主体（铺装/纪念碑/人群）不会被大片红色盖住。
    {
      const fillGeos = [];
      const hatchGeos = [];
      const linePos = [];
      for (const cl of clusterOut) {
        if (!cl.hull || cl.hull.length < 3) continue;
        for (let i = 0; i < cl.hull.length; i++) {
          const a = cl.hull[i], b = cl.hull[(i + 1) % cl.hull.length];
          linePos.push(a[0], 0.19, a[1], b[0], 0.19, b[1]);
        }
        if (!cl.matched) continue;
        const g1 = polygonGeometry(cl.hull, 0.182, 1);
        const g2 = polygonGeometry(cl.hull, 0.186, 1 / 9);
        if (g1) fillGeos.push(g1);
        if (g2) hatchGeos.push(g2);
      }
      if (fillGeos.length) {
        const m1 = mergeGeometries(fillGeos, false) || fillGeos[0];
        blindMesh.geometry.dispose(); blindMesh.geometry = m1;
        fillGeos.forEach((g) => { if (g !== m1) g.dispose(); });
      }
      if (hatchGeos.length) {
        const m2 = mergeGeometries(hatchGeos, false) || hatchGeos[0];
        blindHatch.geometry.dispose(); blindHatch.geometry = m2;
        hatchGeos.forEach((g) => { if (g !== m2) g.dispose(); });
      }
      const lg = new THREE.BufferGeometry();
      lg.setAttribute('position', new THREE.Float32BufferAttribute(linePos, 3));
      blindLine.geometry.dispose(); blindLine.geometry = lg;
    }

    // 盲区标签（面积大的优先，最多 8 个）
    for (const cl of clusterOut.slice(0, 8)) {
      const sprite = makeLabelSprite(cl.id + ' ' + cl.name, {
        sub: `${cl.areaM2}㎡ · ${cl.reason.slice(0, 18)}`,
        color: COLORS.blind, worldHeight: 3.4, fontSize: 40,
      });
      sprite.position.set(cl.center[0], 6.2, cl.center[1]);
      gLabels.add(sprite);
      labelSprites.push(sprite);
    }

    // 重叠区标签
    if (overlapCells.length) {
      let cx = 0, cz = 0;
      for (const idx of overlapCells) {
        const ix = idx % nx, iz = (idx / nx) | 0;
        cx += ox + (ix + 0.5) * cell; cz += oz + (iz + 0.5) * cell;
      }
      cx /= overlapCells.length; cz /= overlapCells.length;
      const ovLabel = makeLabelSprite('重叠覆盖 · 重点区', {
        sub: `${(overlapCells.length * cell * cell / 1000).toFixed(1)}k ㎡ · ≥2 路同时可见`,
        color: COLORS.overlap, worldHeight: 3.6, fontSize: 40,
      });
      ovLabel.position.set(cx, 5.2, cz);
      gLabels.add(ovLabel);
      labelSprites.push(ovLabel);
    }

    // ---- 审计数字 ----
    const total = walkable;
    const coveredN = walkCellsWhere(walk, count, (c) => c >= 1);
    const overlapN = overlapCells.length;
    const blindN = blindCells.length;
    const pct = (n) => (total ? Math.max(0, Math.min(100, (n / total) * 100)) : 0);
    audit = {
      scope: auditScopeText,
      cellSize: cell,
      totalCells: total,
      areaM2: Math.round(total * cell * cell),
      coveredCells: coveredN,
      overlapCells: overlapN,
      blindCells: blindN,
      coveredPct: +pct(coveredN).toFixed(1),
      overlapPct: +pct(overlapN).toFixed(1),
      blindPct: +pct(blindN).toFixed(1),
      clusters: clusterOut,
      perCamera: cameras.map((cam, i) => ({
        id: cam.id, label: cam.label,
        areaM2: Math.round(camCells[i].length * cell * cell),
        pct: +pct(camCells[i].length).toFixed(1),
        footprintAreaM2: Math.round(Math.abs(polyAreaXZ(footprints[i].poly))),
        range: Math.round(footprints[i].range),
      })),
      rangeScale: scale,
      externalBlind: externalBlind.map((b) => ({ id: b.id, name: b.name, areaM2: b.area || Math.round(polyAreaXZ(b.poly)), reason: b.reason })),
      computedAt: Date.now(),
    };

    setSelected(selected);
    return audit;
  }

  function quadsToGeo(quads, y, uvScale) {
    const pos = [], uv = [];
    for (const q of quads) {
      const [x0, z0, x1, z1] = q;
      pos.push(x0, y, z0, x0, y, z1, x1, y, z1, x0, y, z0, x1, y, z1, x1, y, z0);
      uv.push(x0 * uvScale, z0 * uvScale, x0 * uvScale, z1 * uvScale, x1 * uvScale, z1 * uvScale,
        x0 * uvScale, z0 * uvScale, x1 * uvScale, z1 * uvScale, x1 * uvScale, z0 * uvScale);
    }
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
    g.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2));
    g.computeVertexNormals();
    g.computeBoundingSphere();
    return g;
  }

  function walkCellsWhere(walkArr, cnt, fn) {
    let n = 0;
    for (let i = 0; i < N; i++) if (walkArr[i] && fn(cnt[i])) n++;
    return n;
  }

  function clusterAreaOf(poly) { return polyAreaXZ(poly); }

  function polyAreaXZ(poly) {
    let s = 0;
    for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) s += poly[j][0] * poly[i][1] - poly[i][0] * poly[j][1];
    return s * 0.5;
  }

  function setSelected(camId) {
    selected = camId;
    footMeshes.forEach((fm, i) => {
      const on = camId && fm.cam.id === camId;
      const anySel = !!camId;
      fm.mat.opacity = on ? 0.085 : 0;
      fm.mat2.opacity = on ? 1 : anySel ? 0.28 : 0.78;
      fm.cone.material.opacity = on ? 0.55 : 0;
      fm.line.visible = !anySel || on;
    });
  }

  function setLayerVisible(name, v) {
    if (name === 'coverage') gCover.visible = v;
    else if (name === 'blind') gBlind.visible = v;
    else if (name === 'overlap') gOverlap.visible = v;
    else if (name === 'labels') gLabels.visible = v;
  }

  return {
    group,
    get audit() { return audit; },
    get footprints() { return footprints; },
    get selected() { return selected; },
    computeAll,
    setRangeScale(k) {
      scale = Math.max(0.4, Math.min(6, k || 1));
      if (lastOccluders) computeAll(lastOccluders, lastIsBuilding);
      return audit;
    },
    setSelected,
    setLayerVisible,
    update(t) {
      time = t;
      if (selected) {
        const fm = footMeshes.find((f) => f.cam.id === selected);
        if (fm) {
          const k = 0.5 + 0.5 * Math.sin(t * 2.4);
          fm.mat.opacity = 0.07 + k * 0.06;
          fm.mat2.opacity = 0.75 + k * 0.25;
          fm.cone.material.opacity = 0.35 + k * 0.3;
        }
      }
      if (overlapMat) overlapMat.opacity = 0.0;
    },
    /** 供点击拾取：返回 {camId, t}（射线与地面足迹求交） */
    pick(raycaster) {
      const p = new THREE.Vector3();
      const plane = new THREE.Plane(new THREE.Vector3(0, 1, 0), 0);
      if (!raycaster.ray.intersectPlane(plane, p)) return null;
      for (let i = 0; i < footprints.length; i++) {
        if (pointInPoly(footprints[i].poly, p.x, p.z)) return { camId: cameras[i].id, distance: raycaster.ray.origin.distanceTo(p) };
      }
      return null;
    },
    dispose() {
      labelSprites.forEach(disposeLabel);
      labelSprites = [];
      group.traverse((o) => {
        if (o.geometry) o.geometry.dispose();
        if (o.material) {
          if (o.material.map) o.material.map.dispose();
          o.material.dispose();
        }
      });
      hatchTex.dispose();
      overlapHatchTex.dispose();
      group.removeFromParent();
    },
  };
}

/** 审计域外轮廓（给场景标签用） */
export function auditBounds(audit) { return audit ? audit.bounds : null; }

/** 给 UI/Agent 的摘要文案 */
export function auditSummary(audit) {
  if (!audit) return '';
  return `覆盖 ${audit.coveredPct}% · 重叠 ${audit.overlapPct}% · 盲区 ${audit.blindPct}% · 审计面积 ${(audit.areaM2 / 10000).toFixed(2)} 万㎡`;
}
