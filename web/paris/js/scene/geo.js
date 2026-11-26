/**
 * geo.js — 2D (XZ) 几何工具 / 多边形 / 道路走廊 / 三角化
 * 世界坐标约定（契约 §2.1）：X = 东，Z = 南，Y = 上；所有平面多边形是 [x, z] 数组。
 * 纯函数，无 three 依赖之外的状态，可在 coverage / cityBuilder / crowd 复用。
 */
import * as THREE from 'three';

export const EPS = 1e-9;

export function polyBBox(poly) {
  let minX = Infinity, minZ = Infinity, maxX = -Infinity, maxZ = -Infinity;
  for (let i = 0; i < poly.length; i++) {
    const x = poly[i][0], z = poly[i][1];
    if (x < minX) minX = x;
    if (x > maxX) maxX = x;
    if (z < minZ) minZ = z;
    if (z > maxZ) maxZ = z;
  }
  return { minX, minZ, maxX, maxZ, w: maxX - minX, h: maxZ - minZ };
}

export function bboxOverlap(a, b) {
  return !(a.maxX < b.minX || b.maxX < a.minX || a.maxZ < b.minZ || b.maxZ < a.minZ);
}

export function polyArea(poly) {
  let s = 0;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    s += poly[j][0] * poly[i][1] - poly[i][0] * poly[j][1];
  }
  return Math.abs(s) * 0.5;
}

export function polyCentroid(poly) {
  let cx = 0, cz = 0, a = 0;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const cross = poly[j][0] * poly[i][1] - poly[i][0] * poly[j][1];
    a += cross;
    cx += (poly[j][0] + poly[i][0]) * cross;
    cz += (poly[j][1] + poly[i][1]) * cross;
  }
  if (Math.abs(a) < EPS) {
    const b = polyBBox(poly);
    return [(b.minX + b.maxX) / 2, (b.minZ + b.maxZ) / 2];
  }
  a *= 0.5;
  return [cx / (6 * a), cz / (6 * a)];
}

/** 射线法：点是否在多边形内（边界不保证，足够用于栅格/足迹判定） */
export function pointInPoly(poly, x, z) {
  let inside = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const xi = poly[i][0], zi = poly[i][1];
    const xj = poly[j][0], zj = poly[j][1];
    if ((zi > z) !== (zj > z) && x < ((xj - xi) * (z - zi)) / (zj - zi + EPS) + xi) {
      inside = !inside;
    }
  }
  return inside;
}

export function pointInAny(polys, x, z) {
  for (let i = 0; i < polys.length; i++) if (pointInPoly(polys[i], x, z)) return i;
  return -1;
}

function orient(ax, az, bx, bz, cx, cz) {
  return (bx - ax) * (cz - az) - (bz - az) * (cx - ax);
}

export function segSegIntersect(ax, az, bx, bz, cx, cz, dx, dz) {
  const d1 = orient(cx, cz, dx, dz, ax, az);
  const d2 = orient(cx, cz, dx, dz, bx, bz);
  const d3 = orient(ax, az, bx, bz, cx, cz);
  const d4 = orient(ax, az, bx, bz, dx, dz);
  if (((d1 > 0 && d2 < 0) || (d1 < 0 && d2 > 0)) && ((d3 > 0 && d4 < 0) || (d3 < 0 && d4 > 0))) return true;
  // 共线/端点接触
  const on = (px, pz, qx, qz, rx, rz) =>
    Math.min(px, qx) - 1e-6 <= rx && rx <= Math.max(px, qx) + 1e-6 &&
    Math.min(pz, qz) - 1e-6 <= rz && rz <= Math.max(pz, qz) + 1e-6;
  if (Math.abs(d1) < 1e-9 && on(cx, cz, dx, dz, ax, az)) return true;
  if (Math.abs(d2) < 1e-9 && on(cx, cz, dx, dz, bx, bz)) return true;
  if (Math.abs(d3) < 1e-9 && on(ax, az, bx, bz, cx, cz)) return true;
  if (Math.abs(d4) < 1e-9 && on(ax, az, bx, bz, dx, dz)) return true;
  return false;
}

/** 线段是否穿过（或落入）多边形 —— 遮挡测试核心 */
export function segHitsPoly(poly, ax, az, bx, bz, bbox) {
  const box = bbox || polyBBox(poly);
  if (Math.max(ax, bx) < box.minX || Math.min(ax, bx) > box.maxX) return false;
  if (Math.max(az, bz) < box.minZ || Math.min(az, bz) > box.maxZ) return false;
  if (pointInPoly(poly, ax, az)) return true;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    if (segSegIntersect(ax, az, bx, bz, poly[j][0], poly[j][1], poly[i][0], poly[i][1])) return true;
  }
  return false;
}

/** 线段与多边形全部交点参数 t（0..1），用于算遮挡高度 */
export function segPolyTs(poly, ax, az, bx, bz) {
  const ts = [];
  const dx = bx - ax, dz = bz - az;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const cx = poly[j][0], cz = poly[j][1];
    const ex = poly[i][0] - cx, ez = poly[i][1] - cz;
    const den = dx * ez - dz * ex;
    if (Math.abs(den) < 1e-9) continue;
    const t = ((cx - ax) * ez - (cz - az) * ex) / den;
    const u = ((cx - ax) * dz - (cz - az) * dx) / den;
    if (t >= 0 && t <= 1 && u >= -1e-6 && u <= 1 + 1e-6) ts.push(t);
  }
  ts.sort((a, b) => a - b);
  return ts;
}

/** 折线 → 等宽道路走廊多边形（斜接，限制尖角） */
export function roadCorridor(line, width) {
  const h = Math.max(0.5, width * 0.5);
  const n = line.length;
  const left = [], right = [];
  for (let i = 0; i < n; i++) {
    const px = line[i][0], pz = line[i][1];
    let nx = 0, nz = 0;
    const segs = [];
    if (i > 0) {
      const dx = px - line[i - 1][0], dz = pz - line[i - 1][1];
      const l = Math.hypot(dx, dz) || 1;
      segs.push([-dz / l, dx / l]);
    }
    if (i < n - 1) {
      const dx = line[i + 1][0] - px, dz = line[i + 1][1] - pz;
      const l = Math.hypot(dx, dz) || 1;
      segs.push([-dz / l, dx / l]);
    }
    for (const s of segs) { nx += s[0]; nz += s[1]; }
    const nl = Math.hypot(nx, nz) || 1;
    nx /= nl; nz /= nl;
    // 斜接长度
    let miter = 1;
    if (segs.length === 2) {
      const dot = Math.max(-0.99, Math.min(0.99, segs[0][0] * segs[1][0] + segs[0][1] * segs[1][1]));
      miter = 1 / Math.max(0.42, Math.sqrt((1 + dot) / 2));
    }
    const ext = h * Math.min(2.4, miter);
    left.push([px + nx * ext, pz + nz * ext]);
    right.push([px - nx * ext, pz - nz * ext]);
  }
  return left.concat(right.reverse());
}

/** Sutherland–Hodgman：多边形裁剪到矩形（用于审计范围） */
export function clipPolyToRect(poly, minX, minZ, maxX, maxZ) {
  let out = poly.map((p) => [p[0], p[1]]);
  const clips = [
    (p) => p[0] >= minX, (p) => p[0] <= maxX,
    (p) => p[1] >= minZ, (p) => p[1] <= maxZ,
  ];
  const inter = [
    (a, b) => [minX, a[1] + ((b[1] - a[1]) * (minX - a[0])) / (b[0] - a[0])],
    (a, b) => [maxX, a[1] + ((b[1] - a[1]) * (maxX - a[0])) / (b[0] - a[0])],
    (a, b) => [a[0] + ((b[0] - a[0]) * (minZ - a[1])) / (b[1] - a[1]), minZ],
    (a, b) => [a[0] + ((b[0] - a[0]) * (maxZ - a[1])) / (b[1] - a[1]), maxZ],
  ];
  for (let c = 0; c < 4; c++) {
    if (!out.length) return [];
    const inside = clips[c], cut = inter[c];
    const next = [];
    for (let i = 0; i < out.length; i++) {
      const cur = out[i], prev = out[(i + out.length - 1) % out.length];
      const ci = inside(cur), pi = inside(prev);
      if (ci) {
        if (!pi) next.push(cut(prev, cur));
        next.push(cur);
      } else if (pi) {
        next.push(cut(prev, cur));
      }
    }
    out = next;
  }
  return out;
}

export function convexHull(points) {
  if (points.length <= 2) return points.map((p) => [p[0], p[1]]);
  const pts = points.map((p) => [p[0], p[1]]).sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  const cross = (o, a, b) => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);
  const lower = [];
  for (const p of pts) {
    while (lower.length >= 2 && cross(lower[lower.length - 2], lower[lower.length - 1], p) <= 0) lower.pop();
    lower.push(p);
  }
  const upper = [];
  for (let i = pts.length - 1; i >= 0; i--) {
    const p = pts[i];
    while (upper.length >= 2 && cross(upper[upper.length - 2], upper[upper.length - 1], p) <= 0) upper.pop();
    upper.push(p);
  }
  lower.pop(); upper.pop();
  const hull = lower.concat(upper);
  return hull.length ? hull : pts;
}

/** 简单多边形 → 三角化 BufferGeometry（XZ 平面，y 固定） */
export function polygonGeometry(poly, y = 0, uvScale = 1) {
  const contour = poly.map((p) => new THREE.Vector2(p[0], p[1]));
  const faces = THREE.ShapeUtils.triangulateShape(contour, []);
  const pos = [];
  for (const p of poly) pos.push(p[0], y, p[1]);
  const uv = [];
  for (const p of poly) uv.push(p[0] * uvScale, p[1] * uvScale);
  const idx = [];
  for (const f of faces) idx.push(f[0], f[1], f[2]);
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
  g.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2));
  g.setIndex(idx);
  g.computeVertexNormals();
  return g;
}

/** 多组 cell 四边形 → 单个 BufferGeometry（带世界坐标 uv，用于斜线贴图） */
export function quadsGeometry(quads, y = 0, uvScale = 1 / 6, out = null) {
  const pos = out ? out.pos : [];
  const uv = out ? out.uv : [];
  for (let i = 0; i < quads.length; i++) {
    const q = quads[i]; // [x0,z0,x1,z1]
    const x0 = q[0], z0 = q[1], x1 = q[2], z1 = q[3];
    pos.push(x0, y, z0, x0, y, z1, x1, y, z1, x0, y, z0, x1, y, z1, x1, y, z0);
    uv.push(x0 * uvScale, z0 * uvScale, x0 * uvScale, z1 * uvScale, x1 * uvScale, z1 * uvScale,
      x0 * uvScale, z0 * uvScale, x1 * uvScale, z1 * uvScale, x1 * uvScale, z0 * uvScale);
  }
  if (out) return out;
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
  g.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2));
  g.computeVertexNormals();
  return g;
}

/** 折线按间距重采样 */
export function resampleLine(points, spacing, closed = false, inset = 0) {
  return densify(points, spacing, inset);
}

/** 沿折线等距取点（用于树列/道路设施） */
export function densify(points, spacing, inset = 0) {
  const out = [];
  const pts = inset > 0 ? trimLine(points, inset) : points;
  for (let i = 0; i < pts.length - 1; i++) {
    const a = pts[i], b = pts[i + 1];
    const len = Math.hypot(b[0] - a[0], b[1] - a[1]);
    if (len < 1e-6) continue;
    const n = Math.max(1, Math.floor(len / spacing));
    for (let k = 0; k < n; k++) {
      const t = k / n;
      out.push([a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t]);
    }
  }
  out.push(pts[pts.length - 1].slice());
  return out;
}

function trimLine(points, inset) {
  if (points.length < 2) return points;
  const a = points[0], b = points[1];
  const l = Math.hypot(b[0] - a[0], b[1] - a[1]) || 1;
  const s = Math.min(inset, l * 0.45);
  const out = [[a[0] + ((b[0] - a[0]) * s) / l, a[1] + ((b[1] - a[1]) * s) / l]];
  for (let i = 1; i < points.length - 1; i++) out.push(points[i].slice());
  const c = points[points.length - 2], d = points[points.length - 1];
  const l2 = Math.hypot(d[0] - c[0], d[1] - c[1]) || 1;
  const s2 = Math.min(inset, l2 * 0.45);
  out.push([d[0] - ((d[0] - c[0]) * s2) / l2, d[1] - ((d[1] - c[1]) * s2) / l2]);
  return out;
}

/** 折线子段采样（按比例） */
export function pointAlong(points, t) {
  if (!points.length) return [0, 0];
  if (points.length === 1) return points[0].slice();
  let total = 0;
  const segs = [];
  for (let i = 0; i < points.length - 1; i++) {
    const d = Math.hypot(points[i + 1][0] - points[i][0], points[i + 1][1] - points[i][1]);
    segs.push(d);
    total += d;
  }
  let d = Math.max(0, Math.min(1, t)) * total;
  for (let i = 0; i < segs.length; i++) {
    if (d <= segs[i] || i === segs.length - 1) {
      const k = segs[i] > 0 ? d / segs[i] : 0;
      return [
        points[i][0] + (points[i + 1][0] - points[i][0]) * k,
        points[i][1] + (points[i + 1][1] - points[i][1]) * k,
      ];
    }
    d -= segs[i];
  }
  return points[points.length - 1].slice();
}

export function mulberry32(seed) {
  let a = seed >>> 0;
  return function () {
    a |= 0; a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/** 把 yaw/pitch（度，契约 §2.4）转成相机朝向；返回 [fx,fy,fz] */
export function yawPitchForward(yawDeg, pitchDeg) {
  const yaw = (yawDeg * Math.PI) / 180;
  const pitch = (pitchDeg * Math.PI) / 180;
  const cp = Math.cos(pitch);
  return [Math.sin(yaw) * cp, Math.sin(pitch), -Math.cos(yaw) * cp];
}
