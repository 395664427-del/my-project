/**
 * crowd.js — 人群模拟（200–300 人）+ 程序化/GLB 部件实例化 + 旗帜/烟雾/投掷物
 *
 * - 每人一个状态机：walk / gather / confront / run / fall / disperse / police
 * - 移动：路径跟随 + 目标点 steering + 邻域分离（4m 空间哈希）
 * - 部件：people.glb 就绪 → 按部件建 InstancedMesh；否则程序化胶囊人（头/躯干/腿/臂 4 个 IM）
 * - 输出：getActors()（id/pos/state/variant/heading/speed）给 feeds 投影检测框；
 *         getCrowdMetrics() 给 scene/agent（总人数/区域人数/密度/速度/奔跑/倒地）
 * - 冲突阶段可见推搡/投掷/倒地/烟雾，不做血腥表现
 */
import * as THREE from 'three';
import { pointInPoly, pointAlong, mulberry32 } from './scene/geo.js';
import { mergeGeometries } from 'three/addons/utils/BufferGeometryUtils.js';

const CLOTHES = ['#2B3340', '#3A3F4A', '#5A4A3A', '#7A3B32', '#2F4A6B', '#4C5A4A', '#6E6257', '#8C6B4F', '#454B57', '#6B3E4E', '#39424E', '#8A8578'];
const SKIN = ['#E3B08A', '#D79A72', '#B87A55', '#8C5A3C', '#EFC6A6'];
const POLICE_CLOTH = '#1E3A6E';

const PHASES = ['baseline', 'gather', 'tension', 'clash', 'disperse', 'resolve'];

function zoneKindIndex(layout) {
  const kinds = ['gather', 'clash', 'exit', 'metro', 'public', 'monument'];
  const out = {};
  for (const z of layout.zones || []) out[z.id] = kinds.indexOf(z.kind) >= 0 ? kinds.indexOf(z.kind) : 4;
  return out;
}

export function createCrowd({ layout, peopleGltf = null, scene = null, count = 260, quality = 'high' }) {
  const rnd = mulberry32(0xC0FFEE);
  const group = new THREE.Group();
  group.name = 'crowd';
  const zones = layout.zones || [];
  const paths = layout.paths || [];
  const story = layout.storyZones || {};
  const gatherCenter = story.gatherCenter || [52, 0];
  const clashCenter = story.clashCenter || [62, -16];
  const exitTargets = story.exitTargets || [
    { pathId: 'P3', ratio: 0.62 }, { pathId: 'P1', ratio: 0.23 }, { pathId: 'P5', ratio: 0.15 },
  ];
  const N = Math.max(60, Math.min(320, count));

  let phase = 'baseline';
  let simTime = 0;

  const actors = [];
  for (let i = 0; i < N; i++) {
    actors.push({
      id: 'p' + String(i + 1).padStart(3, '0'),
      x: 0, z: 0, heading: rnd() * 6.28, speed: 1.2, targetX: 0, targetZ: 0,
      state: 'walk', variant: i % 7, cloth: CLOTHES[(i * 7 + 3) % CLOTHES.length],
      skin: SKIN[i % SKIN.length], scale: 0.92 + rnd() * 0.16,
      pathIdx: i % Math.max(1, paths.length), pathT: rnd(), dir: rnd() < 0.5 ? 1 : -1,
      timer: rnd() * 3, phaseT: rnd(), fallP: 0, fallen: false, fallDir: rnd() < 0.5 ? 1 : -1,
      raise: rnd() < 0.25, throwing: false, throwT: 0, flag: i % 37 === 0,
      wobble: rnd() * 6.28, steer: 0.5 + rnd() * 0.6, spawnDelay: rnd() * 0.6,
      isPolice: false, group: i % 2, active: true, walkPhase: rnd() * 6.28,
      lastSpeed: 0, tag: '',
    });
  }
  // 警察：8 人（后续阶段才出现）
  const policeCount = 8;
  for (let i = 0; i < policeCount; i++) {
    const a = {
      id: 'u' + String(i + 1).padStart(2, '0'),
      x: -132 + i * 4, z: -58 + (i % 3) * 6, heading: 0, speed: 1.4,
      targetX: 78, targetZ: -2, state: 'police', variant: 0,
      cloth: POLICE_CLOTH, skin: SKIN[i % SKIN.length], scale: 1.0,
      pathIdx: 0, pathT: 0, dir: 1, timer: 0, phaseT: 0, fallP: 0, fallen: false,
      raise: false, throwing: false, throwT: 0, flag: false, wobble: 0, steer: 1,
      spawnDelay: 0, isPolice: true, group: 0, active: false, walkPhase: rnd() * 6.28,
      lastSpeed: 0, tag: 'police',
    };
    actors.push(a);
  }

  // ---------- 初始分布：地铁口 / 广场 / 南侧 ----------
  const spawnAreas = [
    { x: -40, z: -72, r: 20, w: 0.22 },
    { x: 70, z: 5, r: 42, w: 0.34 },
    { x: 30, z: 62, r: 26, w: 0.2 },
    { x: 40, z: -20, r: 30, w: 0.14 },
    { x: 120, z: 20, r: 22, w: 0.1 },
  ];
  function spawnActor(a) {
    let pick = rnd(), acc = 0, area = spawnAreas[0];
    for (const s of spawnAreas) { acc += s.w; if (pick <= acc) { area = s; break; } }
    const ang = rnd() * 6.28, r = Math.sqrt(rnd()) * area.r;
    a.x = area.x + Math.cos(ang) * r;
    a.z = area.z + Math.sin(ang) * r * 0.8;
    a.heading = rnd() * 6.28;
  }

  // ---------- 部件几何 ----------
  const partMeshes = [];
  let usingGlb = false;
  const disposables = [];

  function buildProceduralParts() {
    const legGeo = new THREE.CylinderGeometry(0.085, 0.07, 0.86, 6);
    legGeo.translate(0, -0.43, 0); // pivot 在髋部
    const armGeo = new THREE.CapsuleGeometry(0.055, 0.44, 3, 6);
    armGeo.translate(0, -0.3, 0);
    const torsoGeo = new THREE.CapsuleGeometry(0.185, 0.34, 4, 8);
    torsoGeo.translate(0, 1.19, 0);
    torsoGeo.scale(1.12, 1, 0.78);
    const headGeo = new THREE.SphereGeometry(0.112, 10, 8);
    headGeo.translate(0, 1.63, 0);

    const mk = (geo, matOpts, cnt) => {
      const mat = new THREE.MeshStandardMaterial({ roughness: 0.86, metalness: 0.02, ...matOpts });
      const im = new THREE.InstancedMesh(geo, mat, cnt);
      im.castShadow = true; im.receiveShadow = true;
      im.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
      im.frustumCulled = false;
      disposables.push(geo, mat);
      return im;
    };
    const leg = mk(legGeo, { color: '#ffffff' }, (N + policeCount) * 2);
    leg.name = 'legs';
    const arm = mk(armGeo, { color: '#ffffff' }, (N + policeCount) * 2);
    arm.name = 'arms';
    const torso = mk(torsoGeo, { color: '#ffffff' }, N + policeCount);
    torso.name = 'torso';
    const head = mk(headGeo, { color: '#ffffff' }, N + policeCount);
    head.name = 'head';
    head.castShadow = false;
    group.add(leg, arm, torso, head);
    partMeshes.push({ kind: 'leg', mesh: leg, count: (N + policeCount) * 2 });
    partMeshes.push({ kind: 'arm', mesh: arm, count: (N + policeCount) * 2 });
    partMeshes.push({ kind: 'torso', mesh: torso, count: N + policeCount });
    partMeshes.push({ kind: 'head', mesh: head, count: N + policeCount });
    return { height: 1.78, mode: 'procedural' };
  }

  function buildGlbArch(gltf) {
  const root = gltf.scene || (gltf.scenes && gltf.scenes[0]);
  if (!root) return null;
  root.updateMatrixWorld(true);
  const archRoots = {};
  root.traverse((o) => {
    if (/^person_/i.test(o.name || '')) archRoots[o.name.replace(/^person_/i, '')] = o;
  });
  const keys = Object.keys(archRoots);
  if (!keys.length) return null;
  // 部件归组：头/发、躯干/髋/配件、左右臂、左右腿（脚并入腿）
  const GROUP_DEFS = [
    { key: 'head', re: /^(head|hair)$/ },
    { key: 'torso', re: /^(torso|hips|accessory)$/ },
    { key: 'armL', re: /^(arm_upper_l|arm_lower_l|hand_l|arm_l)$/, pivot: 'arm_upper_L' },
    { key: 'armR', re: /^(arm_upper_r|arm_lower_r|hand_r|arm_r)$/, pivot: 'arm_upper_R' },
    { key: 'legL', re: /^(leg_upper_l|leg_lower_l|foot_l)$/, pivot: 'leg_upper_L' },
    { key: 'legR', re: /^(leg_upper_r|leg_lower_r|foot_r)$/, pivot: 'leg_upper_R' },
  ];
  const arch = {};
  for (const key of keys) {
    const an = archRoots[key];
    const rootPos = new THREE.Vector3();
    an.getWorldPosition(rootPos);
    const pivots = {};
    an.traverse((o) => { if (o.name) pivots[o.name] = o.getWorldPosition(new THREE.Vector3()).sub(rootPos); });
    const acc = {};
    an.traverse((o) => {
      if (!o.isMesh || !o.geometry) return;
      const nm = (o.name || '').toLowerCase().replace(/_\d+$/, '');
      const gd = GROUP_DEFS.find((g) => g.re.test(nm));
      if (!gd) return;
      const geo = o.geometry.clone();
      geo.applyMatrix4(o.matrixWorld);
      geo.translate(-rootPos.x, -rootPos.y, -rootPos.z);
      ['uv', 'uv1', 'color', 'tangent'].forEach((at) => { if (geo.attributes[at]) geo.deleteAttribute(at); });
      const pv = gd.pivot && pivots[gd.pivot] ? pivots[gd.pivot].clone() : new THREE.Vector3();
      geo.translate(-pv.x, -pv.y, -pv.z);
      const col = (o.material && o.material.color) ? o.material.color : new THREE.Color('#9a9a9a');
      const n = geo.attributes.position.count;
      const arr = new Float32Array(n * 3);
      for (let i = 0; i < n; i++) { arr[i * 3] = col.r; arr[i * 3 + 1] = col.g; arr[i * 3 + 2] = col.b; }
      geo.setAttribute('color', new THREE.BufferAttribute(arr, 3));
      if (!acc[gd.key]) acc[gd.key] = { geos: [], pivot: pv };
      acc[gd.key].geos.push(geo);
    });
    const out = {};
    for (const gk of Object.keys(acc)) {
      const list = acc[gk];
      let merged = list.geos[0];
      if (list.geos.length > 1) {
        merged = mergeGeometries(list.geos, false);
        list.geos.forEach((g) => g.dispose());
      }
      if (!merged) continue;
      merged.computeBoundingSphere();
      out[gk] = { geo: merged, pivot: list.pivot };
    }
    if (Object.keys(out).length) arch[key] = out;
  }
  const ks = Object.keys(arch);
  return ks.length ? { keys: ks, arch } : null;
}

  let partMode = 'procedural';
  let glbArch = null;
  let archMeshes = {};
  if (peopleGltf) {
    glbArch = buildGlbArch(peopleGltf);
    if (glbArch) { usingGlb = true; partMode = 'glb'; }
  }
  if (usingGlb) {
    // 角色原型分配（警/医优先；其余平民在可用原型里轮转）
    const CIV_PREF = ['protester', 'tourist', 'press', 'commuter'];
    const civKeys = CIV_PREF.filter((k) => glbArch.arch[k]);
    const fallbackKeys = glbArch.keys.filter((k) => k !== 'police' && k !== 'medic');
    const pool = civKeys.length ? civKeys : fallbackKeys;
    const policeKey = glbArch.arch.police ? 'police' : pool[0];
    const medicKey = glbArch.arch.medic ? 'medic' : null;
    const archCount = {};
    for (const a of actors) {
      let key;
      if (a.isPolice) key = policeKey;
      else if (medicKey && a.variant % 19 === 5) key = medicKey;
      else key = pool[a.variant % pool.length];
      a.archKey = key;
      a.archIdx = archCount[key] || 0;
      archCount[key] = a.archIdx + 1;
    }
    for (const key of Object.keys(archCount)) {
      const parts = glbArch.arch[key];
      archMeshes[key] = {};
      for (const gk of Object.keys(parts)) {
        const mat = new THREE.MeshStandardMaterial({ vertexColors: true, roughness: 0.86, metalness: 0.02 });
        const im = new THREE.InstancedMesh(parts[gk].geo, mat, archCount[key]);
        im.castShadow = true;
        im.receiveShadow = true;
        im.frustumCulled = false;
        im.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
        im.name = 'glb-' + key + '-' + gk;
        im.userData.arch = key;
        group.add(im);
        disposables.push(parts[gk].geo, mat);
        archMeshes[key][gk] = { mesh: im, pivot: parts[gk].pivot };
        partMeshes.push({ kind: 'glb', mesh: im, arch: key, group: gk });
      }
    }
    console.info('[crowd] people.glb 原型:', pool.join('/'), 'police:', policeKey, 'parts:', partMeshes.length);
  }
  if (!usingGlb) buildProceduralParts();

  // ---------- 旗帜（布面 + 杆，顶点飘动） ----------
  const flagClothGeo = new THREE.PlaneGeometry(1.75, 1.05, 12, 6);
  flagClothGeo.translate(0.88, 3.05, 0);
  const flagVert = /* glsl */`
    uniform float uTime;
    uniform float uPhase;
    uniform vec3 uColor;
    varying vec2 vUv;
    varying float vShade;
    void main(){
      vUv = uv;
      vec3 p = position;
      float w = uv.x;
      float t = uTime * 4.6 + uPhase;
      p.z += (sin(uv.x * 4.2 + t) * 0.20 + sin(uv.x * 9.0 - t * 1.4) * 0.05) * w;
      p.y += sin(uv.x * 3.1 + t * 0.8) * 0.055 * w;
      p.x -= w * w * 0.12;
      vShade = 0.86 + 0.14 * sin(uv.x * 6.0 + t * 0.7);
      gl_Position = projectionMatrix * modelViewMatrix * vec4(p, 1.0);
    }`;
  const flagFrag = /* glsl */`
    uniform vec3 uColor;
    varying vec2 vUv;
    varying float vShade;
    void main(){
      vec3 c = uColor * vShade;
      float stripe = smoothstep(0.48, 0.52, vUv.y);
      c = mix(c, c * 1.12, stripe * 0.35);
      gl_FragColor = vec4(c, 0.97);
      #include <colorspace_fragment>
    }`;
  const flagUniforms = [];
  const flagMeshes = [];
  const flagPoleGeo = new THREE.CylinderGeometry(0.022, 0.03, 3.4, 5);
  flagPoleGeo.translate(0, 1.7, 0);
  const flagPoleMat = new THREE.MeshStandardMaterial({ color: '#8E959C', roughness: 0.6, metalness: 0.3 });
  disposables.push(flagClothGeo, flagPoleGeo, flagPoleMat);
  const flagPole = new THREE.InstancedMesh(flagPoleGeo, flagPoleMat, 12);
  flagPole.castShadow = true;
  flagPole.frustumCulled = false;
  group.add(flagPole);
  const flagColors = ['#D93B3B', '#E8E2D2', '#2B5FA8', '#E05A2B', '#C9A227', '#3E8C5A'];
  for (let i = 0; i < 12; i++) {
    const u = { uTime: { value: 0 }, uPhase: { value: i * 1.7 }, uColor: { value: new THREE.Color(flagColors[i % flagColors.length]) } };
    flagUniforms.push(u);
    const mat = new THREE.ShaderMaterial({ vertexShader: flagVert, fragmentShader: flagFrag, uniforms: u, side: THREE.DoubleSide, transparent: true });
    const mesh = new THREE.Mesh(flagClothGeo, mat);
    mesh.castShadow = true;
    mesh.frustumCulled = false;
    mesh.userData.flagIdx = i;
    group.add(mesh);
    flagMeshes.push(mesh);
    disposables.push(mat);
  }

  // ---------- 投掷物 ----------
  const projGeo = new THREE.BoxGeometry(0.16, 0.13, 0.2);
  const projMat = new THREE.MeshStandardMaterial({ color: '#8A7A66', roughness: 0.9 });
  const projectiles = new THREE.InstancedMesh(projGeo, projMat, 14);
  projectiles.frustumCulled = false;
  projectiles.castShadow = true;
  group.add(projectiles);
  disposables.push(projGeo, projMat);
  const projState = [];
  for (let i = 0; i < 14; i++) {
    projState.push({ active: false, x0: 0, z0: 0, x1: 0, z1: 0, t: 0, dur: 1, h: 2 });
  }

  // ---------- 烟雾 ----------
  const smokeCount = 180;
  const smokeGeo = new THREE.BufferGeometry();
  const sPos = new Float32Array(smokeCount * 3);
  const sSeed = new Float32Array(smokeCount);
  for (let i = 0; i < smokeCount; i++) {
    sPos[i * 3] = clashCenter[0] + (rnd() - 0.5) * 26;
    sPos[i * 3 + 1] = rnd() * 3;
    sPos[i * 3 + 2] = clashCenter[1] + (rnd() - 0.5) * 18;
    sSeed[i] = rnd();
  }
  smokeGeo.setAttribute('position', new THREE.BufferAttribute(sPos, 3));
  smokeGeo.setAttribute('aSeed', new THREE.BufferAttribute(sSeed, 1));
  const smokeMat = new THREE.ShaderMaterial({
    transparent: true, depthWrite: false,
    uniforms: { uTime: { value: 0 }, uOpacity: { value: 0 }, uColor: { value: new THREE.Color('#D9D5CE') } },
    vertexShader: /* glsl */`
      attribute float aSeed;
      uniform float uTime;
      varying float vA;
      void main(){
        vec3 p = position;
        float t = mod(uTime * 0.24 + aSeed, 1.0);
        p.y += t * 16.0;
        p.x += sin(t * 6.0 + aSeed * 9.0) * 4.0 + t * 5.0;
        p.z += cos(t * 5.0 + aSeed * 7.0) * 3.2 + t * 2.0;
        vec4 mv = modelViewMatrix * vec4(p, 1.0);
        gl_PointSize = (46.0 + aSeed * 48.0) * (52.0 / max(1.0, -mv.z));
        vA = (1.0 - t) * smoothstep(0.0, 0.16, t);
        gl_Position = projectionMatrix * mv;
      }`,
    fragmentShader: /* glsl */`
      uniform vec3 uColor; uniform float uOpacity;
      varying float vA;
      void main(){
        vec2 d = gl_PointCoord - 0.5;
        float r = length(d);
        if (r > 0.5) discard;
        float a = smoothstep(0.5, 0.06, r) * vA * uOpacity;
        gl_FragColor = vec4(uColor, a * 0.55);
      }`,
  });
  const smoke = new THREE.Points(smokeGeo, smokeMat);
  smoke.frustumCulled = false;
  group.add(smoke);
  disposables.push(smokeGeo, smokeMat);

  // ---------- 状态机 ----------
  function assignWalk(a) {
    a.state = 'walk';
    const p = paths[a.pathIdx % paths.length];
    if (!p) { a.targetX = 0; a.targetZ = 0; return; }
    a.pathT = (a.pathT + 0.06 + rnd() * 0.12) % 1;
    const [tx, tz] = pointAlong(p.points, a.pathT);
    a.targetX = tx + (rnd() - 0.5) * 6;
    a.targetZ = tz + (rnd() - 0.5) * 6;
  }

  function clusterTarget(a, cx, cz, rx, rz, spread = 1) {
    const ang = rnd() * 6.28;
    const r = Math.sqrt(rnd()) * spread;
    a.targetX = cx + Math.cos(ang) * rx * r;
    a.targetZ = cz + Math.sin(ang) * rz * r;
  }

  function setPhase(p) {
    if (PHASES.indexOf(p) < 0) return;
    phase = p;
    const alive = actors.filter((a) => !a.isPolice && !a.fallen);
    if (p === 'baseline' || p === 'gather') {
      for (const a of actors) { if (a.fallen) { a.fallen = false; a.state = 'walk'; a.fallP = 0; a.throwing = false; } }
    }
    alive.forEach((a, i) => {
      a.throwT = 0;
      if (p === 'baseline') {
        a.state = 'walk';
        assignWalk(a);
        a.speed = 1.05 + rnd() * 0.5;
        a.raise = false;
      } else if (p === 'gather') {
        const isWalker = i % 5 === 0;
        if (isWalker) { assignWalk(a); a.speed = 1.0 + rnd() * 0.4; }
        else {
          a.state = 'gather';
          clusterTarget(a, gatherCenter[0], gatherCenter[1], 14, 10, 1);
          a.speed = 1.15 + rnd() * 0.55;
          a.raise = rnd() < 0.5;
        }
      } else if (p === 'tension') {
        const g = a.group;
        a.state = 'confront';
        const cx = clashCenter[0] + (g === 0 ? -13 : 13);
        const cz = clashCenter[1] + (g === 0 ? 3 : -3);
        clusterTarget(a, cx, cz, 13, 15, 1);
        a.speed = 1.0 + rnd() * 0.5;
        a.raise = rnd() < 0.6;
        a.tag = g === 0 ? 'west' : 'east';
      } else if (p === 'clash') {
        const roll = rnd();
        if (roll < 0.52) {
          a.state = 'confront';
          const g = a.group;
          const cx = clashCenter[0] + (g === 0 ? -8 : 8);
          clusterTarget(a, cx, clashCenter[1] + (g === 0 ? 1 : -1), 9, 12, 1);
          a.speed = 1.1 + rnd() * 0.5;
          a.raise = rnd() < 0.75;
          a.throwing = rnd() < 0.16;
          a.tag = g === 0 ? 'west' : 'east';
        } else if (roll < 0.74) {
          a.state = 'run';
          clusterTarget(a, clashCenter[0], clashCenter[1] + 20, 30, 24, 1);
          a.speed = 3.6 + rnd() * 2.2;
          a.raise = false;
        } else if (roll < 0.9) {
          a.state = 'gather';
          clusterTarget(a, gatherCenter[0] - 6, gatherCenter[1] + 8, 16, 12, 1);
          a.speed = 1.2;
          a.raise = rnd() < 0.4;
        } else {
          a.state = 'fall';
          a.fallen = true;
          a.fallP = 0;
          a.speed = 0;
          a.raise = false;
        }
      } else if (p === 'disperse') {
        const r = rnd();
        let tgt = exitTargets[0];
        if (r > exitTargets[0].ratio) tgt = r > exitTargets[0].ratio + exitTargets[1].ratio ? exitTargets[2] : exitTargets[1];
        const path = paths.find((x) => x.id === tgt.pathId) || paths[0];
        a.state = Math.random() < 0.8 ? 'run' : 'disperse';
        a.speed = a.state === 'run' ? 3.4 + rnd() * 2.2 : 2.0 + rnd() * 1.0;
        a.pathIdx = Math.max(0, paths.indexOf(path));
        const end = path ? path.points[path.points.length - 1] : [120, 0];
        a.targetX = end[0] + (rnd() - 0.5) * 40;
        a.targetZ = end[1] + (rnd() - 0.5) * 40;
        a.raise = false;
        a.throwing = false;
        a.tag = tgt.label || '';
      } else if (p === 'resolve') {
        const r = rnd();
        if (r < 0.2) {
          a.state = 'gather';
          clusterTarget(a, 60, 25, 24, 18, 1);
          a.speed = 1.0;
          a.raise = false;
        } else if (r < 0.26 && !a.fallen) {
          a.state = 'fall';
          a.fallen = true;
          a.fallP = 0;
          a.speed = 0;
        } else {
          a.state = 'disperse';
          a.speed = 1.6 + rnd() * 1.2;
          const path = paths[a.pathIdx % paths.length];
          const end = path ? path.points[path.points.length - 1] : [80, 0];
          a.targetX = end[0];
          a.targetZ = end[1];
          a.raise = false;
        }
      }
    });
    // 警察
    actors.filter((a) => a.isPolice).forEach((a, i) => {
      a.active = p === 'disperse' || p === 'resolve' || p === 'clash';
      if (a.active) {
        a.state = 'police';
        a.targetX = 72 + i * 4;
        a.targetZ = 4 - (i % 3) * 12;
        a.speed = 1.6;
      }
    });
    if (p === 'clash') {
      for (const pr of projState) pr.active = false;
    }
  }

  // ---------- 移动 ----------
  const AVOID = [
    { x: 38.6, z: -1.4, r: 23.5 },   // 纪念碑基座 + 环形水池
    { x: 120, z: 55, r: 4.2 },       // 莫里斯柱
    { x: 125, z: -20, r: 8.5 },      // 咖啡露台
    { x: 155, z: -80, r: 10 },       // 东北脚手架
    { x: 40, z: 95, r: 4.5 },        // 公交站
    { x: -54.9, z: -87.3, r: 4.5 },  // 地铁北口
    { x: 104.8, z: -13.3, r: 4.5 },  // 地铁东口
    { x: 13.4, z: 48, r: 4.5 },      // 地铁南口
  ];

  const grid = new Map();
  const GCELL = 4;
  function keyOf(x, z) { return ((x / GCELL) | 0) + ',' + ((z / GCELL) | 0); }

  function stepMovement(a, dt) {
    let tx = a.targetX, tz = a.targetZ;
    let dx = tx - a.x, dz = tz - a.z;
    let dist = Math.hypot(dx, dz);
    const stopDist = a.state === 'gather' || a.state === 'confront' ? 2.4 : 3.2;
    if (dist < stopDist) {
      a.timer -= dt;
      if (a.timer <= 0) {
        a.timer = 1.2 + rnd() * 3.4;
        if (a.state === 'walk') assignWalk(a);
        else if (a.state === 'gather') clusterTarget(a, gatherCenter[0], gatherCenter[1], 15, 11, 1);
        else if (a.state === 'confront') {
          const g = a.group;
          clusterTarget(a, clashCenter[0] + (g === 0 ? -7 : 7), clashCenter[1], 8, 10, 1);
        } else if (a.state === 'run' || a.state === 'disperse') {
          a.x += (rnd() - 0.5) * 4;
        }
      }
      // 站立轻微漂移
      if (a.state !== 'run') { a.speed = Math.max(0.05, a.speed * 0.98); }
    } else {
      const nx = dx / dist, nz = dz / dist;
      // 朝向
      const want = Math.atan2(nx, nz); // people.glb 面朝 +Z
      let diff = want - a.heading;
      while (diff > Math.PI) diff -= Math.PI * 2;
      while (diff < -Math.PI) diff += Math.PI * 2;
      a.heading += diff * Math.min(1, dt * 6);
      const sp = (a.state === 'confront' ? Math.min(a.speed, 1.1) : a.speed) * a.scale;
      let mx = nx * sp * dt, mz = nz * sp * dt;
      // 对峙推搡：小幅前后
      if (a.state === 'confront') {
        const shove = Math.sin(simTime * 2.6 + a.wobble) * 0.55;
        mx += nx * shove * dt;
        mz += nz * shove * dt;
      }
      a.x += mx; a.z += mz;
      a.lastSpeed = sp;
    }
    // 邻域分离
    const k = keyOf(a.x, a.z);
    let px = 0, pz = 0, n = 0;
    for (let gx = -1; gx <= 1; gx++) {
      for (let gz = -1; gz <= 1; gz++) {
        const arr = grid.get(((a.x / GCELL) | 0) + gx + ',' + (((a.z / GCELL) | 0) + gz));
        if (!arr) continue;
        for (const b of arr) {
          if (b === a) continue;
          const ddx = a.x - b.x, ddz = a.z - b.z;
          const d2 = ddx * ddx + ddz * ddz;
          if (d2 < 2.1 * 2.1 && d2 > 1e-4) {
            const d = Math.sqrt(d2);
            px += (ddx / d) * (2.1 - d) * 0.5;
            pz += (ddz / d) * (2.1 - d) * 0.5;
            n++;
          }
        }
      }
    }
    if (n) { a.x += px * dt * 2.4; a.z += pz * dt * 2.4; }
    for (const c of AVOID) {
      const ddx = a.x - c.x, ddz = a.z - c.z;
      const d = Math.hypot(ddx, ddz);
      if (d < c.r && d > 1e-3) {
        a.x = c.x + (ddx / d) * c.r;
        a.z = c.z + (ddz / d) * c.r;
      }
    }
    a.x = Math.max(-620, Math.min(620, a.x));
    a.z = Math.max(-500, Math.min(500, a.z));
    a.x = Math.max(-620, Math.min(620, a.x));
  }

  // ---------- 渲染更新 ----------
  const dummy = new THREE.Object3D();
  const mPart = new THREE.Matrix4();
  const mLocal = new THREE.Matrix4();
  const q = new THREE.Quaternion();
  const e = new THREE.Euler();
  const v3 = new THREE.Vector3();
  const v3b = new THREE.Vector3();
  const tmpM = new THREE.Matrix4();
  const colorTmp = new THREE.Color();
  const clothColor = new THREE.Color();

  const legMesh = partMeshes.find((p) => p.kind === 'leg')?.mesh;
  const armMesh = partMeshes.find((p) => p.kind === 'arm')?.mesh;
  const torsoMesh = partMeshes.find((p) => p.kind === 'torso')?.mesh;
  const headMesh = partMeshes.find((p) => p.kind === 'head')?.mesh;

  function actorMatrix(a, out) {
    const fall = a.state === 'fall' ? Math.min(1, a.fallP) : 0;
    e.set(-fall * Math.PI * 0.48 * a.fallDir, a.heading, 0, 'YXZ');
    q.setFromEuler(e);
    const y = fall > 0 ? 0.11 * fall : Math.abs(Math.sin(a.walkPhase * 2)) * 0.018;
    out.compose(v3.set(a.x, y, a.z), q, v3b.set(a.scale, a.scale, a.scale));
    return out;
  }

  function updateInstances(dt) {
    const legSwingOn = partMode === 'procedural';
    const hScale = 1;
    for (let i = 0; i < actors.length; i++) {
      const a = actors[i];
      const moving = a.state === 'run' || a.state === 'disperse' || a.state === 'walk' ||
        (a.state === 'police' && a.active) || (a.state === 'gather' && a.lastSpeed > 0.3);
      const amp = a.state === 'run' ? 0.75 : a.state === 'confront' ? 0.14 : 0.42;
      if (moving) a.walkPhase += dt * (a.state === 'run' ? 9 : 5.2);
      else a.walkPhase += dt * 1.1;
      actorMatrix(a, dummy.matrix);
      if (usingGlb) {
        const parts = archMeshes[a.archKey];
        if (!parts) continue;
        const ampG = a.state === 'run' ? 0.8 : a.state === 'confront' ? 0.12 : 0.5;
        const swingG = Math.sin(a.walkPhase) * ampG;
        const swing2G = Math.sin(a.walkPhase + Math.PI) * ampG;
        const raiseG = (a.raise && a.state !== 'run') ? (-1.75 - Math.sin(simTime * 2.2 + a.wobble) * 0.3) : 0;
        for (const gk of Object.keys(parts)) {
          const part = parts[gk];
          if (gk === 'legL' || gk === 'legR') {
            const sw = gk === 'legL' ? swingG : swing2G;
            e.set(sw, 0, 0, 'XYZ');
            q.setFromEuler(e);
            mLocal.compose(part.pivot, q, v3b.set(1, 1, 1));
          } else if (gk === 'armL' || gk === 'armR') {
            const sw = gk === 'armL' ? -swingG : -swing2G;
            const side = gk === 'armL' ? 0.14 : -0.14;
            e.set(raiseG + (raiseG ? 0 : sw * 0.8), 0, side, 'XYZ');
            q.setFromEuler(e);
            mLocal.compose(part.pivot, q, v3b.set(1, 1, 1));
          } else {
            mLocal.identity();
          }
          mPart.multiplyMatrices(dummy.matrix, mLocal);
          part.mesh.setMatrixAt(a.archIdx, mPart);
        }
      } else {
        const swing = Math.sin(a.walkPhase) * amp;
        const swing2 = Math.sin(a.walkPhase + Math.PI) * amp;
        const armRaise = a.raise && a.state !== 'run' ? -1.9 - Math.sin(simTime * 2.4 + a.wobble) * 0.35 : 0;
        // 腿
        mLocal.makeRotationX(swing);
        mLocal.setPosition(0.095, 0.87, 0);
        mPart.multiplyMatrices(dummy.matrix, mLocal);
        legMesh.setMatrixAt(i * 2, mPart);
        mLocal.makeRotationX(swing2);
        mLocal.setPosition(-0.095, 0.87, 0);
        mPart.multiplyMatrices(dummy.matrix, mLocal);
        legMesh.setMatrixAt(i * 2 + 1, mPart);
        // 臂
        e.set(armRaise + (armRaise ? Math.sin(a.walkPhase + 1) * 0.12 : -swing * 0.8), 0, 0.16, 'XYZ');
        q.setFromEuler(e);
        mLocal.compose(v3.set(0.245, 1.46, 0), q, v3b.set(1, 1, 1));
        mPart.multiplyMatrices(dummy.matrix, mLocal);
        armMesh.setMatrixAt(i * 2, mPart);
        e.set(armRaise + (armRaise ? Math.sin(a.walkPhase + 2) * 0.12 : -swing2 * 0.8), 0, -0.16, 'XYZ');
        q.setFromEuler(e);
        mLocal.compose(v3.set(-0.245, 1.46, 0), q, v3b.set(1, 1, 1));
        mPart.multiplyMatrices(dummy.matrix, mLocal);
        armMesh.setMatrixAt(i * 2 + 1, mPart);
        // 躯干/头
        torsoMesh.setMatrixAt(i, dummy.matrix);
        headMesh.setMatrixAt(i, dummy.matrix);
        // 颜色
        clothColor.set(a.isPolice ? POLICE_CLOTH : a.cloth);
        torsoMesh.setColorAt(i, clothColor);
        legMesh.setColorAt(i * 2, colorTmp.set(a.isPolice ? '#1A2740' : '#333A44'));
        legMesh.setColorAt(i * 2 + 1, colorTmp.set(a.isPolice ? '#1A2740' : '#333A44'));
        headMesh.setColorAt(i, colorTmp.set(a.skin));
        armMesh.setColorAt(i * 2, clothColor);
        armMesh.setColorAt(i * 2 + 1, clothColor);
      }
    }
    for (const p of partMeshes) {
      p.mesh.instanceMatrix.needsUpdate = true;
      if (p.mesh.instanceColor) p.mesh.instanceColor.needsUpdate = true;
      p.mesh.visible = true;
    }
    // 旗帜
    let fi = 0;
    for (const a of actors) {
      if (!a.flag || fi >= flagMeshes.length) continue;
      const f = flagMeshes[fi];
      actorMatrix(a, tmpM);
      f.position.set(a.x, 0, a.z);
      f.rotation.y = a.heading;
      f.scale.setScalar(a.scale);
      flagPole.setMatrixAt(fi, tmpM);
      flagUniforms[fi].uTime.value = simTime;
      fi++;
    }
    for (; fi < flagMeshes.length; fi++) {
      flagMeshes[fi].position.set(0, -500, 0);
      flagPole.setMatrixAt(fi, new THREE.Matrix4().makeTranslation(0, -500, 0));
    }
    flagPole.instanceMatrix.needsUpdate = true;
  }

  function updateProjectiles(dt) {
    let count = 0;
    const activeThrows = actors.filter((a) => a.throwing && a.state === 'confront' && !a.fallen);
    for (const a of activeThrows) {
      a.throwT -= dt;
      if (a.throwT <= 0) {
        a.throwT = 0.9 + rnd() * 1.6;
        let pr = projState.find((p) => !p.active);
        if (pr) {
          const target = a.group === 0
            ? [clashCenter[0] - 4 + rnd() * 22, clashCenter[1] + (rnd() - 0.5) * 16]
            : [clashCenter[0] + 26 - rnd() * 22, clashCenter[1] + (rnd() - 0.5) * 16];
          pr.active = true; pr.x0 = a.x; pr.z0 = a.z; pr.x1 = target[0]; pr.z1 = target[1];
          pr.t = 0; pr.dur = 0.9 + rnd() * 0.5; pr.h = 2.6 + rnd() * 1.4;
        }
      }
    }
    const m = new THREE.Matrix4();
    for (let i = 0; i < projState.length; i++) {
      const p = projState[i];
      if (!p.active) { m.makeTranslation(0, -300, 0); projectiles.setMatrixAt(i, m); continue; }
      p.t += dt;
      const k = p.t / p.dur;
      if (k >= 1) { p.active = false; m.makeTranslation(0, -300, 0); projectiles.setMatrixAt(i, m); continue; }
      const x = p.x0 + (p.x1 - p.x0) * k;
      const z = p.z0 + (p.z1 - p.z0) * k;
      const y = Math.sin(k * Math.PI) * p.h + 1.2;
      m.makeTranslation(x, y, z);
      m.multiply(new THREE.Matrix4().makeRotationY(k * 9));
      projectiles.setMatrixAt(i, m);
      count++;
    }
    projectiles.instanceMatrix.needsUpdate = true;
    return count;
  }

  // ---------- 指标 ----------
  const tmpZoneCounts = { gather: 0, clash: 0, exit: 0, metro: 0, public: 0, monument: 0 };
  function getCrowdMetrics() {
    const zoneKinds = zoneKindIndex(layout);
    for (const k in tmpZoneCounts) tmpZoneCounts[k] = 0;
    const byZone = {};
    let running = 0, fallen = 0, speedSum = 0, moving = 0, active = 0;
    const densityCells = new Map();
    for (const a of actors) {
      if (a.isPolice && !a.active) continue;
      active++;
      if (a.state === 'run') running++;
      if (a.state === 'fall') fallen++;
      if (a.lastSpeed > 0.2) { speedSum += a.lastSpeed; moving++; }
      for (const z of zones) {
        if (pointInPoly(z.poly, a.x, a.z)) {
          const kind = z.kind;
          if (tmpZoneCounts[kind] != null) tmpZoneCounts[kind]++;
          byZone[z.id] = (byZone[z.id] || 0) + 1;
          break;
        }
      }
      const gx = Math.floor(a.x / 10), gz = Math.floor(a.z / 10);
      const k = gx + ',' + gz;
      densityCells.set(k, (densityCells.get(k) || 0) + 1);
    }
    let peak = 0, occupied = 0, sum = 0;
    for (const v of densityCells.values()) { peak = Math.max(peak, v); occupied++; sum += v; }
    const densityPeak = +(peak / 100).toFixed(2);
    const densityAvg = +(sum / Math.max(1, occupied) / 100).toFixed(2);
    return {
      total: actors.length,
      active,
      persons: active,
      zoneCounts: tmpZoneCounts,
      zoneCountsById: byZone,
      density: densityPeak,
      densityPeak,
      densityAvg,
      avgSpeed: +(speedSum / Math.max(1, moving)).toFixed(2),
      running,
      fallen,
      throwing: actors.filter((a) => a.throwing && a.state === 'confront').length,
      flags: actors.filter((a) => a.flag).length,
      police: actors.filter((a) => a.isPolice && a.active).length,
    };
  }

  function getActors() {
    return actors.map((a) => ({
      id: a.id,
      pos: [a.x, 0, a.z],
      state: a.state,
      variant: a.variant,
      heading: a.heading,
      speed: a.lastSpeed,
      fallen: a.state === 'fall',
      police: a.isPolice,
      height: (a.state === 'fall' ? 0.7 : 1.78) * a.scale,
      cloth: a.cloth,
    }));
  }

  /** 局部人群簇（给 feeds 画 crowd 框 / 给 agent 做聚集判断） */
  function getClusters(cellSize = 12) {
    const map = new Map();
    for (const a of actors) {
      if (a.isPolice && !a.active) continue;
      const k = Math.floor(a.x / cellSize) + ',' + Math.floor(a.z / cellSize);
      if (!map.has(k)) map.set(k, { x: 0, z: 0, n: 0 });
      const o = map.get(k);
      o.x += a.x; o.z += a.z; o.n++;
    }
    const out = [];
    for (const o of map.values()) {
      if (o.n < 5) continue;
      out.push({ x: o.x / o.n, z: o.z / o.n, count: o.n, radius: 4 + o.n * 0.28 });
    }
    return out.sort((a, b) => b.count - a.count).slice(0, 6);
  }

  // ---------- 初始化 ----------
  for (const a of actors) {
    spawnActor(a);
    a.walkPhase = rnd() * 6.28;
    a.timer = rnd() * 3;
  }
  // 初始沿路径站好
  actors.filter((a) => !a.isPolice).forEach((a) => {
    const p = paths[a.pathIdx % Math.max(1, paths.length)];
    if (p) {
      const [x, z] = pointAlong(p.points, a.pathT * 0.55);
      a.x = x + (rnd() - 0.5) * 10;
      a.z = z + (rnd() - 0.5) * 10;
    }
  });
  setPhase('baseline');

  function rebuildGrid() {
    grid.clear();
    for (const a of actors) {
      if (a.isPolice && !a.active) continue;
      const k = keyOf(a.x, a.z);
      let arr = grid.get(k);
      if (!arr) grid.set(k, (arr = []));
      arr.push(a);
    }
  }

  let smokeOpacity = 0;

  return {
    group,
    actors,
    get phase() { return phase; },
    setPhase,
    setPreset(preset) {
      if (preset === 'baseline' || preset === 'gather' || preset === 'tension' || preset === 'clash' || preset === 'disperse' || preset === 'resolve') setPhase(preset);
    },
    update(dt, t) {
      dt = Math.min(0.06, Math.max(0.001, dt));
      simTime += dt;
      rebuildGrid();
      for (const a of actors) {
        if (a.state === 'fall') {
          if (a.fallP < 1) a.fallP = Math.min(1, a.fallP + dt * 2.6);
          if (a.fallP < 1) continue;
          continue;
        }
        if (a.isPolice && !a.active) continue;
        stepMovement(a, dt);
      }
      // 倒地：倒地者滚动后完全静止
      for (const a of actors) if (a.state === 'fall') { a.speed = 0; a.lastSpeed = 0; }
      updateInstances(dt);
      const throws = updateProjectiles(dt);
      // 烟雾
      const clashOn = phase === 'clash' || phase === 'tension';
      smokeOpacity += ((clashOn ? (phase === 'clash' ? 1 : 0.55) : 0) - smokeOpacity) * Math.min(1, dt * 2.5);
      smokeMat.uniforms.uTime.value = simTime;
      smokeMat.uniforms.uOpacity.value = smokeOpacity;
      smoke.visible = smokeOpacity > 0.02;
      smoke.material.uniforms.uOpacity.value = smokeOpacity;
      for (const u of flagUniforms) u.uTime.value = simTime;
      return { throws, smokeOpacity };
    },
    getActors,
    getCrowdMetrics,
    getClusters,
    getMetrics: getCrowdMetrics,
    setLayerVisible(name, v) {
      if (name === 'crowd') group.visible = v;
      else if (name === 'flags') flagMeshes.forEach((f) => (f.visible = v));
      else if (name === 'smoke') smoke.visible = v && smokeOpacity > 0.02;
    },
    dispose() {
      disposables.forEach((d) => d.dispose && d.dispose());
      group.traverse((o) => {
        if (o.geometry) o.geometry.dispose();
        if (o.material) o.material.dispose();
      });
      group.removeFromParent();
    },
  };
}
