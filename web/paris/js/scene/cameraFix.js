/**
 * cameraFix.js — 相机挂点自动「让遮挡物」修正
 *
 * BD TOPO 真实建筑里，有若干台相机的吸附点落在建筑体内或紧贴墙面（前方 1–3m 就是 17m 高的立面），
 * 结果 feeds 画面是一面墙、广场覆盖 0%。这里做**显式、可报告**的修正：
 *   1) 沿视线方向前移，直到前方 26m 无遮挡（推得越近越好）；
 *   2) 若前移无解，抬高到遮挡物檐口以上；
 *   3) 都不行就保留原坐标并在报告里标记 blocked。
 * 报告（getCameraFix）给 Lead 回填 data/layout.json，不在静默里改数据。
 */
import { pointInPoly } from './geo.js';

function inBuilding(occluders, x, z, y) {
  let hit = null;
  if (!occluders) return null;
  occluders.query(x, z, x + 0.01, z + 0.01, (item) => {
    if (item.height > y && pointInPoly(item.poly, x, z)) { hit = item; return false; }
  });
  return hit;
}

function forward(cam, out = {}) {
  const yaw = (cam.yaw * Math.PI) / 180;
  const pitch = (cam.pitch * Math.PI) / 180;
  const cp = Math.cos(pitch);
  out.fx = Math.sin(yaw) * cp;
  out.fy = Math.sin(pitch);
  out.fz = -Math.cos(yaw) * cp;
  return out;
}

/** 前方第一个遮挡物（沿射线按相机实际俯角下降） */
export function firstBlocker(cam, occluders, maxDist = 36, step = 2) {
  const f = forward(cam);
  const h = cam.pos[1];
  const host = inBuilding(occluders, cam.pos[0], cam.pos[2], h + 0.3);
  if (host) return { d: 0, height: host.height, host: true, item: host };
  for (let t = step; t <= maxDist; t += step) {
    const y = h + f.fy * t;
    if (y <= 1.2) break;
    const b = inBuilding(occluders, cam.pos[0] + f.fx * t, cam.pos[2] + f.fz * t, y);
    if (b) return { d: t, height: b.height, item: b };
  }
  return null;
}

export function fixCameraPlacements(cameras, occluders, opts = {}) {
  const minBlock = opts.minBlock || 6;
  const focus = opts.focus || [50, 0];
  const liftMax = opts.liftMax == null ? 8 : opts.liftMax;   // 只允许抬升 ≤8m
  const allowPush = opts.allowPush === true;
  const allowReposition = opts.allowReposition === true;
  const report = [];
  const out = cameras.map((cam) => {
    const block = firstBlocker(cam, occluders, opts.scan || 40);
    if (!block || block.d > minBlock) {
      report.push({ id: cam.id, label: cam.label, fixed: false, reason: block ? 'far-block' : 'clear', from: cam.pos });
      return cam;
    }
    // 朝广场中心的水平方向（相机本该朝这个方向）
    const f = forward(cam);
    let dx = focus[0] - cam.pos[0], dz = focus[1] - cam.pos[2];
    const dl = Math.hypot(dx, dz);
    let ux = dx / dl, uz = dz / dl;
    if (dl < 30) { ux = f.fx; uz = f.fz; }
    const h = cam.pos[1];
    const dFocus = Math.hypot(focus[0] - cam.pos[0], focus[1] - cam.pos[2]);

    // 1) 沿「朝广场」方向前移（默认关闭：Lead 要求禁止 push，只有显式 allowPush 才用）
    for (let t = 4; allowPush && t <= Math.max(30, dFocus - 12); t += 3) {
      const pos = [cam.pos[0] + ux * t, h, cam.pos[2] + uz * t];
      if (inBuilding(occluders, pos[0], pos[2], h + 0.3)) continue;
      const test = { ...cam, pos };
      const test2 = { ...cam, pos: [pos[0] + ux * 6, h, pos[2] + uz * 6] };
      const use = inBuilding(occluders, test2.pos[0], test2.pos[2], h + 0.3) ? test : test2;
      if (!firstBlocker(use, occluders, 30)) {
        report.push({ id: cam.id, label: cam.label, fixed: true, type: 'push', from: cam.pos.slice(), to: use.pos.map((v) => Math.round(v * 10) / 10), blockedAt: block.d, blockHeight: Math.round(block.height * 10) / 10 });
        return use;
      }
    }
    // 2) 抬高 + 保持原瞄准点（等价于「装高一点、往下压」），≤ liftMax
    const aimD = Math.max(18, Math.abs(h / Math.tan((cam.pitch * Math.PI) / 180)));
    for (let up = 2; up <= liftMax; up += 2) {
      const h2 = h + up;
      const pitch2 = -(Math.atan2(h2, aimD) * 180) / Math.PI;
      const pos = [cam.pos[0], h2, cam.pos[2]];
      if (inBuilding(occluders, pos[0], pos[2], h2 + 0.3)) continue;
      const test = { ...cam, pos, pitch: +pitch2.toFixed(1) };
      if (!firstBlocker(test, occluders, 34)) {
        report.push({ id: cam.id, label: cam.label, fixed: true, type: 'lift', from: cam.pos.slice(), to: pos.map((v) => Math.round(v * 10) / 10), pitch: test.pitch, blockedAt: block.d, blockHeight: Math.round(block.height * 10) / 10 });
        return test;
      }
    }
    // 3) 兜底：退到广场边缘（离中心 55m）朝中心看（默认关闭）
    for (let r = 55; allowReposition && r >= 25; r -= 5) {
      const pos = [focus[0] + ux * r, Math.max(h, 10), focus[1] + uz * r];
      if (inBuilding(occluders, pos[0], pos[2], pos[1] + 0.3)) continue;
      const yaw = (Math.atan2(focus[0] - pos[0], -(focus[1] - pos[2])) * 180) / Math.PI;
      const pitch = -(Math.atan2(pos[1], Math.hypot(focus[0] - pos[0], focus[1] - pos[2])) * 180) / Math.PI * 0.55;
      const test = { ...cam, pos, yaw: +yaw.toFixed(1), pitch: +pitch.toFixed(1) };
      if (!firstBlocker(test, occluders, 34)) {
        report.push({ id: cam.id, label: cam.label, fixed: true, type: 'reposition', from: cam.pos.slice(), to: pos.map((v) => Math.round(v * 10) / 10), pitch: test.pitch, yaw: test.yaw });
        return test;
      }
    }
    report.push({ id: cam.id, label: cam.label, fixed: false, reason: 'no-clear-candidate', d: block.d, height: block.height, from: cam.pos });
    return cam;
  });
  return { cameras: out, report };
}
