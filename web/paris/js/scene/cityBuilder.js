/**
 * cityBuilder.js — city.json（或程序化兜底）→ 浅色建筑模型 / 路面 / 广场 / 树 / 街道家具
 * 性能：建筑、屋顶、道路、铺装全部合并到少量 BufferGeometry（draw call 个位数）；
 *       树用 InstancedMesh；街道家具按颜色合并。
 * 同时产出「遮挡体索引」，给 coverage.js 做线段-建筑遮挡测试（含空间哈希预筛）。
 */
import * as THREE from 'three';
import { mergeGeometries } from 'three/addons/utils/BufferGeometryUtils.js';
import { polyCentroid, polyBBox, roadCorridor, densify, mulberry32 } from './geo.js';

const PALETTE = {
  limestone: '#E8E0D2',
  limestone2: '#DED3C2',
  limestone3: '#E3DACB',
  modern: '#D9DCE0',
  roof: '#8C9298',
  roofDark: '#7C838A',
  roofLight: '#9AA0A6',
  road: '#B9BDC2',
  roadDark: '#AEB2B7',
  sidewalk: '#D9D2C5',
  plaza: '#D8CFC0',
  grass: '#6F8F5E',
  water: '#7FA8C9',
  stone: '#CFC6B8',
  stoneDark: '#B9AE9E',
  trunk: '#8A7A66',
  canopy: '#6F8F5E',
  metal: '#9AA3AB',
  brand: '#0A59F7',
  danger: '#E84026',
  warn: '#ED6F21',
  ok: '#64BB5C',
  canvas: '#E7E1D6',
  red: '#B8452F',
};

function hexColor(hex, rnd, variance = 0.05) {
  const c = new THREE.Color(hex);
  if (rnd) {
    const k = 1 + (rnd() - 0.5) * 2 * variance;
    c.multiplyScalar(k);
    c.r = Math.min(1, c.r); c.g = Math.min(1, c.g); c.b = Math.min(1, c.b);
  }
  return c;
}

/** 累积非索引三角面（建筑/屋顶用；每个三角独立法线） */
class MeshAccum {
  constructor() { this.pos = []; this.col = []; this.idx = null; }
  tri(ax, ay, az, bx, by, bz, cx, cy, cz, color, outward) {
    // 保证几何法线朝 outward
    const e1x = bx - ax, e1y = by - ay, e1z = bz - az;
    const e2x = cx - ax, e2y = cy - ay, e2z = cz - az;
    let nx = e1y * e2z - e1z * e2y;
    let ny = e1z * e2x - e1x * e2z;
    let nz = e1x * e2y - e1y * e2x;
    if (outward && nx * outward[0] + ny * outward[1] + nz * outward[2] < 0) {
      const tx = bx, ty = by, tz = bz; bx = cx; by = cy; bz = cz; cx = tx; cy = ty; cz = tz;
    }
    this.pos.push(ax, ay, az, bx, by, bz, cx, cy, cz);
    for (let i = 0; i < 3; i++) this.col.push(color.r, color.g, color.b);
  }
  quad(a, b, c, d, color, outward) {
    this.tri(a[0], a[1], a[2], b[0], b[1], b[2], c[0], c[1], c[2], color, outward);
    this.tri(a[0], a[1], a[2], c[0], c[1], c[2], d[0], d[1], d[2], color, outward);
  }
  geometry() {
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.Float32BufferAttribute(this.pos, 3));
    g.setAttribute('color', new THREE.Float32BufferAttribute(this.col, 3));
    g.computeVertexNormals();
    g.computeBoundingSphere();
    return g;
  }
  get triCount() { return this.pos.length / 9; }
}

/** 累积索引原语（街道家具用） */
class PartAccum {
  constructor() { this.geos = []; }
  add(geo, color, matrix) {
    const g = geo.clone();
    if (matrix) g.applyMatrix4(matrix);
    const n = g.attributes.position.count;
    const c = new Float32Array(n * 3);
    const col = color instanceof THREE.Color ? color : new THREE.Color(color);
    for (let i = 0; i < n; i++) { c[i * 3] = col.r; c[i * 3 + 1] = col.g; c[i * 3 + 2] = col.b; }
    g.setAttribute('color', new THREE.BufferAttribute(c, 3));
    if (!g.attributes.uv) g.setAttribute('uv', new THREE.BufferAttribute(new Float32Array(n * 2), 2));
    this.geos.push(g);
    return this;
  }
  geometry() {
    if (!this.geos.length) return null;
    const g = mergeGeometries(this.geos, false);
    this.geos.forEach((x) => x.dispose());
    this.geos = [];
    if (g) { g.computeBoundingSphere(); g.computeVertexNormals(); }
    return g;
  }
}

function insetPoly(poly, k) {
  const [cx, cz] = polyCentroid(poly);
  return poly.map((p) => [cx + (p[0] - cx) * k, cz + (p[1] - cz) * k]);
}

function addPrism(acc, poly, y0, y1, color, topColor) {
  const [cx, cz] = polyCentroid(poly);
  for (let i = 0; i < poly.length; i++) {
    const a = poly[i], b = poly[(i + 1) % poly.length];
    const mx = (a[0] + b[0]) / 2 - cx, mz = (a[1] + b[1]) / 2 - cz;
    acc.quad(
      [a[0], y0, a[1]], [b[0], y0, b[1]], [b[0], y1, b[1]], [a[0], y1, a[1]],
      color, [mx, 0, mz]
    );
  }
  // 顶盖：以质心扇形三角化（城市 block 多边形是凸四边形，足够）
  for (let i = 0; i < poly.length; i++) {
    const a = poly[i], b = poly[(i + 1) % poly.length];
    acc.tri(cx, y1, cz, a[0], y1, a[1], b[0], y1, b[1], topColor || color, [0, 1, 0]);
  }
}

function addMansard(acc, poly, yBase, h, color) {
  const top = insetPoly(poly, 0.86);
  const yTop = yBase + h;
  for (let i = 0; i < poly.length; i++) {
    const a = poly[i], b = poly[(i + 1) % poly.length];
    const c = top[(i + 1) % poly.length], d = top[i];
    const cx = (a[0] + b[0] + c[0] + d[0]) / 4, cz = (a[1] + b[1] + c[1] + d[1]) / 4;
    let nx = cx, nz = cz;
    const [gx, gz] = polyCentroid(poly);
    nx -= gx; nz -= gz;
    acc.quad([a[0], yBase, a[1]], [b[0], yBase, b[1]], [c[0], yTop, c[1]], [d[0], yTop, d[1]], color, [nx, 0.35, nz]);
  }
  for (let i = 0; i < top.length; i++) {
    const a = top[i], b = top[(i + 1) % top.length];
    const [gx, gz] = polyCentroid(top);
    acc.tri(gx, yTop, gz, a[0], yTop, a[1], b[0], yTop, b[1], color, [0, 1, 0]);
  }
}

function polygonGeometrySafe(poly, y, uvScale = 1) {
  try {
    const contour = poly.map((p) => new THREE.Vector2(p[0], p[1]));
    const faces = THREE.ShapeUtils.triangulateShape(contour, []);
    if (!faces.length) return null;
    const pos = [], uv = [], idx = [];
    poly.forEach((p) => { pos.push(p[0], y, p[1]); uv.push(p[0] * uvScale, p[1] * uvScale); });
    faces.forEach((f) => idx.push(f[0], f[1], f[2]));
    const g = new THREE.BufferGeometry();
    g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
    g.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2));
    g.setIndex(idx);
    g.computeVertexNormals();
    return g;
  } catch (e) {
    return null;
  }
}

/** 建筑多边形 → 遮挡体（供 coverage 使用），带空间哈希 */
export function createOccluderIndex(items, cell = 40) {
  if (!items || !items.length) {
    return { items: [], bbox: { minX: -700, minZ: -560, maxX: 700, maxZ: 560 }, query() {} };
  }
  let minX = Infinity, minZ = Infinity, maxX = -Infinity, maxZ = -Infinity;
  for (const it of items) {
    minX = Math.min(minX, it.bbox.minX); maxX = Math.max(maxX, it.bbox.maxX);
    minZ = Math.min(minZ, it.bbox.minZ); maxZ = Math.max(maxZ, it.bbox.maxZ);
  }
  const nx = Math.max(1, Math.ceil((maxX - minX) / cell) + 1);
  const nz = Math.max(1, Math.ceil((maxZ - minZ) / cell) + 1);
  const cells = new Array(nx * nz);
  for (let i = 0; i < items.length; i++) {
    const b = items[i].bbox;
    const x0 = Math.max(0, Math.floor((b.minX - minX) / cell));
    const x1 = Math.min(nx - 1, Math.floor((b.maxX - minX) / cell));
    const z0 = Math.max(0, Math.floor((b.minZ - minZ) / cell));
    const z1 = Math.min(nz - 1, Math.floor((b.maxZ - minZ) / cell));
    for (let z = z0; z <= z1; z++) {
      for (let x = x0; x <= x1; x++) {
        const k = x + z * nx;
        (cells[k] || (cells[k] = [])).push(i);
      }
    }
  }
  const stamp = new Int32Array(items.length).fill(-1);
  let st = 0;
  return {
    items,
    bbox: { minX, minZ, maxX, maxZ },
    /** 遍历线段可能穿过的遮挡体（去重） */
    query(ax, az, bx, bz, cb) {
      st++;
      const x0 = Math.max(0, Math.floor((Math.min(ax, bx) - minX) / cell));
      const x1 = Math.min(nx - 1, Math.floor((Math.max(ax, bx) - minX) / cell));
      const z0 = Math.max(0, Math.floor((Math.min(az, bz) - minZ) / cell));
      const z1 = Math.min(nz - 1, Math.floor((Math.max(az, bz) - minZ) / cell));
      for (let z = z0; z <= z1; z++) {
        for (let x = x0; x <= x1; x++) {
          const arr = cells[x + z * nx];
          if (!arr) continue;
          for (let i = 0; i < arr.length; i++) {
            const id = arr[i];
            if (stamp[id] === st) continue;
            stamp[id] = st;
            if (cb(items[id], id) === false) return;
          }
        }
      }
    },
  };
}

/**
 * @returns {{group:THREE.Group, occluders:object, stats:object, landmark:THREE.Object3D|null}}
 */
export function buildCity({ city, layout, quality = 'high' }) {
  const group = new THREE.Group();
  group.name = 'city';
  const rnd = mulberry32(20261017);
  const buildings = (city && city.buildings) || [];
  const roads = (city && city.roads) || [];
  const areas = (city && city.areas) || [];
  const trees = (city && city.trees) || [];
  const pois = (city && city.pois) || (layout && layout.pois) || [];

  // ---------- 地面 ----------
  const groundGeo = new THREE.PlaneGeometry(1750, 1500, 1, 1);
  groundGeo.rotateX(-Math.PI / 2);
  const groundMat = new THREE.MeshStandardMaterial({ color: '#C7C4BA', roughness: 1, metalness: 0 });
  const ground = new THREE.Mesh(groundGeo, groundMat);
  ground.position.y = -0.03;
  ground.receiveShadow = true;
  ground.name = 'ground';
  group.add(ground);

  // ---------- 道路 / 人行道 ----------
  const roadGeos = [];
  const walkGeos = [];
  for (const r of roads) {
    if (!r.line || r.line.length < 2) continue;
    const w = r.width || 16;
    const walk = roadCorridor(r.line, w + 12);
    const gWalk = polygonGeometrySafe(walk, 0.035, 1 / 12);
    if (gWalk) walkGeos.push(gWalk);
    const gRoad = polygonGeometrySafe(roadCorridor(r.line, w), 0.07, 1 / 12);
    if (gRoad) roadGeos.push(gRoad);
  }
  const addMerged = (geos, material, name, y) => {
    if (!geos.length) return null;
    const merged = mergeGeometries(geos, false);
    geos.forEach((g) => g.dispose());
    if (!merged) return null;
    const m = new THREE.Mesh(merged, material);
    m.receiveShadow = true;
    m.position.y = y || 0;
    m.name = name;
    group.add(m);
    return m;
  };
  addMerged(walkGeos, new THREE.MeshStandardMaterial({ color: PALETTE.sidewalk, roughness: 1 }), 'sidewalks');
  addMerged(roadGeos, new THREE.MeshStandardMaterial({ color: PALETTE.road, roughness: 0.96 }), 'roads');

  // ---------- 广场 / 绿地 / 水面 ----------
  const areaMats = {
    plaza: new THREE.MeshStandardMaterial({ color: PALETTE.plaza, roughness: 0.95 }),
    pavement: new THREE.MeshStandardMaterial({ color: PALETTE.sidewalk, roughness: 0.95 }),
    grass: new THREE.MeshStandardMaterial({ color: PALETTE.grass, roughness: 1 }),
    park: new THREE.MeshStandardMaterial({ color: PALETTE.grass, roughness: 1 }),
    water: new THREE.MeshStandardMaterial({ color: PALETTE.water, roughness: 0.22, metalness: 0.1 }),
  };
  const areaGroups = {};
  for (const a of areas) {
    if (!a.poly || a.poly.length < 3) continue;
    const kind = a.kind || 'pavement';
    const y = kind === 'water' ? 0.1 : kind === 'grass' ? 0.08 : 0.055;
    const g = polygonGeometrySafe(a.poly, y, 1 / 10);
    if (!g) continue;
    (areaGroups[kind] || (areaGroups[kind] = [])).push(g);
  }
  for (const kind of Object.keys(areaGroups)) {
    addMerged(areaGroups[kind], areaMats[kind] || areaMats.pavement, 'area-' + kind);
  }

  // ---------- 建筑（合并） ----------
  const bodyAcc = new MeshAccum();
  const roofAcc = new MeshAccum();
  const ocItems = [];
  let heroCount = 0;
  for (const b of buildings) {
    const poly = b.poly;
    if (!poly || poly.length < 3) continue;
    const h = Math.max(3, b.height || 18);
    const kind = b.kind || 'haussmann';
    let base;
    if (kind === 'modern' || kind === 'glass') base = PALETTE.modern;
    else if (kind === 'church') base = '#DCD3C2';
    else if (kind === 'public') base = '#E4DCCD';
    else base = rnd() < 0.42 ? PALETTE.limestone : rnd() < 0.55 ? PALETTE.limestone2 : PALETTE.limestone3;
    const col = hexColor(base, rnd, 0.035);
    addPrism(bodyAcc, poly, 0, h, col);
    if (b.roof > 0.5 && kind !== 'modern' && kind !== 'glass') {
      const rc = hexColor(rnd() < 0.5 ? PALETTE.roof : rnd() < 0.5 ? PALETTE.roofDark : PALETTE.roofLight, rnd, 0.05);
      addMansard(roofAcc, poly, h, b.roof, rc);
    } else if (kind === 'modern' || kind === 'glass') {
      // 现代楼：顶部浅色女儿墙
      addMansard(roofAcc, poly, h, 0.9, hexColor('#C9CDD2', rnd, 0.03));
    }
    if (b.hero) heroCount++;
    ocItems.push({ poly, height: h + (b.roof || 0) * 0.55, bbox: polyBBox(poly), kind, id: b.id });
  }
  const bodyGeo = bodyAcc.geometry();
  const roofGeo = roofAcc.geometry();
  const buildingMat = new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.93, metalness: 0.0 });
  const bodyMesh = new THREE.Mesh(bodyGeo, buildingMat);
  bodyMesh.castShadow = true; bodyMesh.receiveShadow = true; bodyMesh.name = 'buildings';
  group.add(bodyMesh);
  const roofMesh = new THREE.Mesh(roofGeo, buildingMat);
  roofMesh.castShadow = true; roofMesh.receiveShadow = true; roofMesh.name = 'roofs';
  group.add(roofMesh);

  // ---------- 街道家具 / 地标 ----------
  const parts = new PartAccum();
  const M = new THREE.Matrix4();
  const mat4At = (x, y, z, ry = 0, sx = 1, sy = 1, sz = 1) => new THREE.Matrix4()
    .compose(new THREE.Vector3(x, y, z), new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 1, 0), ry), new THREE.Vector3(sx, sy, sz));
  const boxAt = (w, h, d, x, y, z, color, ry = 0) => parts.add(new THREE.BoxGeometry(w, h, d), color, mat4At(x, y, z, ry));
  const cylAt = (r0, r1, h, x, y, z, color, seg = 12) => parts.add(new THREE.CylinderGeometry(r0, r1, h, seg), color, mat4At(x, y, z));

  const metroSigns = [];
  for (const p of pois) {
    const x = p.x, z = p.z, ry = ((p.yaw || 0) * Math.PI) / 180;
    switch (p.kind) {
      case 'monument': {
        cylAt(9.5, 10.2, 1.1, x, 0.55, z, PALETTE.stoneDark, 24);
        cylAt(7.6, 8.2, 0.7, x, 1.35, z, PALETTE.stone, 24);
        boxAt(2.4, 9.6, 2.4, x, 5.6, z, PALETTE.stone, 0.785);
        cylAt(1.5, 1.1, 1.0, x, 11.0, z, PALETTE.stone, 12);
        parts.add(new THREE.SphereGeometry(1.15, 12, 10), PALETTE.stone, mat4At(x, 11.9, z));
        // 基座环柱
        for (let i = 0; i < 8; i++) {
          const a = (i / 8) * Math.PI * 2;
          cylAt(0.5, 0.6, 2.2, x + Math.cos(a) * 8.2, 2.2, z + Math.sin(a) * 8.2, PALETTE.stone);
        }
        break;
      }
      case 'fountain': {
        parts.add(new THREE.TorusGeometry(21, 0.55, 6, 48), PALETTE.stoneDark, mat4At(x, 0.55, z));
        break;
      }
      case 'metro': {
        boxAt(3.2, 2.7, 6.0, x, 1.35, z - 2.4, '#C9C3B6', ry);
        boxAt(1.1, 3.1, 0.9, x + 2.6, 1.55, z + 1.4, '#B9B3A6', ry);
        metroSigns.push([x, z, ry]);
        break;
      }
      case 'kiosk': {
        cylAt(2.0, 2.2, 4.4, x, 2.3, z, '#6E7A6A', 14);
        parts.add(new THREE.SphereGeometry(2.1, 14, 8, 0, Math.PI * 2, 0, Math.PI / 2), '#5E6A5C', mat4At(x, 4.5, z));
        break;
      }
      case 'cafe': {
        for (let i = 0; i < 4; i++) {
          const ox = (i - 1.5) * 4.2;
          cylAt(0.09, 0.09, 2.5, x + ox, 1.25, z, PALETTE.metal, 8);
          parts.add(new THREE.ConeGeometry(2.1, 0.75, 12), i % 2 ? '#E9E2D4' : '#D9CFBC', mat4At(x + ox, 2.7, z));
          boxAt(1.0, 0.06, 1.0, x + ox, 0.85, z + 1.2, '#D6CBB6');
        }
        break;
      }
      case 'scaffold': {
        const w = 16, d = 9;
        for (let i = 0; i <= 4; i++) {
          boxAt(0.16, 12, 0.16, x - w / 2 + (i * w) / 4, 6, z - d / 2, '#B9A66E', 0);
          boxAt(0.16, 12, 0.16, x - w / 2 + (i * w) / 4, 6, z + d / 2, '#B9A66E', 0);
        }
        for (let l = 1; l <= 4; l++) {
          boxAt(w, 0.1, 0.1, x, l * 2.8, z - d / 2, '#B9A66E');
          boxAt(w, 0.1, 0.1, x, l * 2.8, z + d / 2, '#B9A66E');
        }
        boxAt(w, 0.12, d, x, 9.0, z, '#CFC6B4');
        boxAt(w, 12, 0.08, x, 6, z - d / 2 - 0.06, '#DCD5C6');
        break;
      }
      case 'bus': {
        boxAt(7.0, 0.18, 2.2, x, 2.7, z, '#9FA7AE');
        boxAt(0.14, 2.6, 0.14, x - 3.2, 1.3, z - 0.9, '#9FA7AE');
        boxAt(0.14, 2.6, 0.14, x + 3.2, 1.3, z - 0.9, '#9FA7AE');
        boxAt(2.6, 0.9, 0.1, x, 1.4, z + 0.86, '#C6D2DC');
        break;
      }
      case 'police': {
        boxAt(26, 12, 20, x, 6, z, '#DDD6C8', ry);
        boxAt(26.4, 1.0, 20.4, x, 12.4, z, '#8C9298', ry);
        boxAt(26.6, 0.5, 20.6, x, 5.2, z, PALETTE.brand, ry);
        break;
      }
      case 'bench': {
        boxAt(2.0, 0.08, 0.6, x, 0.5, z, '#A98F6F', ry);
        break;
      }
      default: break;
    }
  }
  // 广场长椅 + 灯柱，给空间一点尺度感
  for (let i = 0; i < 14; i++) {
    const a = (i / 14) * Math.PI * 2;
    const bx = -30 + Math.cos(a) * 34, bz = Math.sin(a) * 30;
    boxAt(2.1, 0.1, 0.62, bx, 0.5, bz, '#A98F6F', -a);
    boxAt(0.35, 0.9, 0.35, -30 + Math.cos(a + 0.16) * 42, 0.45, Math.sin(a + 0.16) * 36, '#8E959C');
  }
  const poiGeo = parts.geometry();
  if (poiGeo) {
    const poiMesh = new THREE.Mesh(poiGeo, new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.88, metalness: 0.04 }));
    poiMesh.castShadow = true; poiMesh.receiveShadow = true; poiMesh.name = 'street-furniture';
    group.add(poiMesh);
  }

  // ---------- 树（Instanced） ----------
  let treeMesh = null;
  if (trees.length) {
    const trunkGeo = new THREE.CylinderGeometry(0.16, 0.22, 2.4, 6);
    trunkGeo.translate(0, 1.2, 0);
    const canopyGeo = new THREE.IcosahedronGeometry(2.35, 1);
    canopyGeo.translate(0, 4.5, 0);
    canopyGeo.scale(1, 0.92, 1);
    const trunk = new THREE.InstancedMesh(trunkGeo, new THREE.MeshStandardMaterial({ color: PALETTE.trunk, roughness: 1 }), trees.length);
    const canopy = new THREE.InstancedMesh(canopyGeo, new THREE.MeshStandardMaterial({ color: '#86A46E', roughness: 0.92 }), trees.length);
    trunk.castShadow = true; canopy.castShadow = true; canopy.receiveShadow = true;
    trunk.name = 'tree-trunks'; canopy.name = 'tree-canopies';
    const col = new THREE.Color();
    for (let i = 0; i < trees.length; i++) {
      const t = trees[i];
      const s = (t[2] || 1) * 0.9;
      M.compose(new THREE.Vector3(t[0], 0, t[1]), new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 1, 0), rnd() * 6.28), new THREE.Vector3(s, s * (0.9 + rnd() * 0.25), s));
      trunk.setMatrixAt(i, M);
      canopy.setMatrixAt(i, M);
      col.setHex(0x86a46e).multiplyScalar(0.9 + rnd() * 0.22);
      canopy.setColorAt(i, col);
    }
    trunk.instanceMatrix.needsUpdate = true;
    canopy.instanceMatrix.needsUpdate = true;
    if (canopy.instanceColor) canopy.instanceColor.needsUpdate = true;
    group.add(trunk); group.add(canopy);
    treeMesh = canopy;
  }

  // ---------- 地铁 M 标（品牌蓝小牌，给高空视角一个识别点） ----------
  if (metroSigns.length) {
    const signAcc = new PartAccum();
    for (const [x, z, ry] of metroSigns) {
      signAcc.add(new THREE.CylinderGeometry(0.12, 0.14, 3.2, 6), '#8E959C', mat4At(x, 1.6, z, ry));
      signAcc.add(new THREE.TorusGeometry(0.75, 0.13, 6, 18), PALETTE.brand, mat4At(x, 3.5, z, ry));
    }
    const sg = signAcc.geometry();
    if (sg) {
      const sm = new THREE.Mesh(sg, new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.5, metalness: 0.2 }));
      sm.name = 'metro-signs';
      group.add(sm);
    }
  }

  const occluders = createOccluderIndex(ocItems);

  // 地标目标（镜头聚焦用）
  const landmark = new THREE.Object3D();
  landmark.position.set(-30, 6, 0);
  landmark.name = 'landmark-monument';
  group.add(landmark);

  const stats = {
    buildings: buildings.length,
    heroBuildings: heroCount,
    roads: roads.length,
    areas: areas.length,
    trees: trees.length,
    tris: Math.round((bodyGeo.attributes.position.count + roofGeo.attributes.position.count) / 3 + (trees.length * 20)),
  };

  return {
    group, occluders, stats, landmark,
    setTreesVisible(v) { if (treeMesh) treeMesh.visible = v; const t = group.getObjectByName('tree-trunks'); if (t) t.visible = v; },
    dispose() {
      group.traverse((o) => {
        if (o.isMesh || o.isInstancedMesh) {
          o.geometry && o.geometry.dispose();
          if (o.material && o.material.map) o.material.map.dispose();
          o.material && o.material.dispose();
        }
      });
    },
  };
}
