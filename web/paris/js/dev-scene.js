/**
 * dev-scene.js — three-scene 自测台（不是正式入口；正式入口 index.html 由 ui-shell/Lead 收口）
 * 目标：只用 data/layout.json + data/city.json + people.glb / paris(_fallback).glb 跑通
 *   8 路画面 · 覆盖/盲区/重叠 · 200+ 人 · 点击相机 · 截图
 */
import { createScene } from './scene.js';

const $ = (id) => document.getElementById(id);
const errBox = $('err');
const ERRORS = [];
function showError(msg) {
  ERRORS.push(String(msg));
  errBox.style.display = 'block';
  errBox.textContent = ERRORS.slice(-6).join('\n\n');
  document.title = 'ERR: ' + String(msg).slice(0, 120);
}
window.addEventListener('error', (e) => showError((e.message || e.error) + ' @ ' + (e.filename || '') + ':' + (e.lineno || 0)));
window.addEventListener('unhandledrejection', (e) => showError('promise: ' + (e.reason && (e.reason.stack || e.reason.message) || e.reason)));

const LAYER_DEFS = [
  ['coverage', '覆盖'], ['blind', '盲区'], ['overlap', '重叠'], ['heat', '热力'],
  ['prediction', '预测'], ['police', '警力'], ['panels', '浮窗'], ['labels', '标签'], ['crowd', '人群'],
];
const PHASES = [
  ['baseline', '日常'], ['gather', '聚集'], ['tension', '对峙'],
  ['clash', '冲突'], ['disperse', '扩散'], ['resolve', '收拢'],
];

const Q = new URLSearchParams(location.search);
const OPT = {
  quality: Q.get('quality') || 'mid',
  crowdCount: +(Q.get('crowd') || 280),
  glb: Q.get('glb') !== '0',
  feeds: Q.get('feeds') !== '0',
};

async function boot() {
  const t0 = performance.now();
  const [layout, city] = await Promise.all([
    fetch('./data/layout.json').then((r) => r.json()),
    fetch('./data/city.json').then((r) => r.json()).catch((e) => { showError('city.json 读取失败: ' + e.message); return null; }),
  ]);

  const canvas = $('viewport');
  const scene = await createScene({
    canvas, layout, city, preset: 'gather', quality: OPT.quality, crowdCount: OPT.crowdCount, cameraOverride: true, useGlb: OPT.glb, showFeeds: OPT.feeds,
    onCameraPick: (id) => selectCamera(id),
  });
  window.__ds = scene;
  window.__diag = () => diag(scene);

  // ---------- 图层 chips ----------
  const layerBox = $('layer-btns');
  const layerState = { coverage: true, blind: true, overlap: true, heat: false, prediction: true, police: true, panels: true, labels: true, crowd: true };
  for (const [key, label] of LAYER_DEFS) {
    const b = document.createElement('div');
    b.className = 'chip' + (layerState[key] ? ' on' : '');
    b.textContent = label;
    b.onclick = () => {
      layerState[key] = !layerState[key];
      b.classList.toggle('on', layerState[key]);
      scene.setLayer(key, layerState[key]);
    };
    layerBox.appendChild(b);
  }

  // ---------- 阶段 ----------
  const phaseBox = $('phase-btns');
  for (const [key, label] of PHASES) {
    const b = document.createElement('div');
    b.className = 'btn' + (key === 'gather' ? ' pri' : '');
    b.textContent = label;
    b.onclick = () => {
      scene.setPhase(key);
      [...phaseBox.children].forEach((c) => c.classList.remove('pri'));
      b.classList.add('pri');
    };
    phaseBox.appendChild(b);
  }

  // ---------- 8 路视频条 ----------
  const feedBox = $('feeds');
  const slots = {};
  const cams = layout.cameras || [];
  for (const cam of cams) {
    const slot = document.createElement('div');
    slot.className = 'slot';
    slot.innerHTML = `<div class="hd"><span>${cam.label}</span><span class="n">${cam.zone || ''}</span></div>
      <div class="cv"></div>
      <div class="det"><span>检测 <b>0</b></span><span class="k">–</span></div>`;
    feedBox.appendChild(slot);
    const cv = slot.querySelector('.cv');
    const feedCanvas = scene.getFeedCanvas(cam.id);
    if (feedCanvas) cv.appendChild(feedCanvas);
    slot.addEventListener('click', () => selectCamera(cam.id));
    slots[cam.id] = { slot, det: slot.querySelector('.det b'), kind: slot.querySelector('.k') };
  }

  // ---------- 相机 DOM 标签 ----------
  const labelBox = $('labels');
  const labelEls = {};
  for (const cam of cams) {
    const el = document.createElement('div');
    el.className = 'clabel';
    el.innerHTML = `<span class="pin"></span><span class="c">${cam.label}</span><span>${cam.name || ''}</span>`;
    el.addEventListener('click', (e) => { e.stopPropagation(); selectCamera(cam.id); });
    el.style.display = 'none';
    labelBox.appendChild(el);
    labelEls[cam.id] = el;
  }

  let selected = null;
  function selectCamera(id) {
    selected = selected === id ? null : id;
    scene.focusCamera(selected);
    Object.entries(labelEls).forEach(([cid, el]) => el.classList.toggle('on', cid === selected));
    Object.entries(slots).forEach(([cid, s]) => s.slot.classList.toggle('on', cid === selected));
    $('hint-cam').textContent = selected ? cams.find((c) => c.id === selected).label + ' · ' + cams.find((c) => c.id === selected).name : '全局';
    window.__selected = selected;
  }

  $('btn-reset').onclick = () => { selected = null; scene.focusCamera(null); Object.values(labelEls).forEach((el) => el.classList.remove('on')); Object.values(slots).forEach((s) => s.slot.classList.remove('on')); window.__selected = null; };
  $('btn-overview').onclick = () => { selected = null; scene.focusCamera(null); };
  $('btn-shot').onclick = () => {
    const a = document.createElement('a');
    a.href = scene.capture();
    a.download = 'dev-scene-' + Date.now() + '.jpg';
    a.click();
  };

  // ---------- 相机表格 ----------
  function renderTable(audit) {
    const tbl = $('cam-table');
    tbl.innerHTML = (audit.perCamera || []).map((c) => {
      const on = selected === c.id;
      return `<tr class="${on ? 'on' : ''}"><td>${c.label || c.id}</td><td>${c.pct}% · ${(c.areaM2 / 1000).toFixed(1)}k㎡</td></tr>`;
    }).join('');
  }

  // ---------- HUD ----------
  const metrics = scene.getMetrics();
  const audit = scene.getAudit();
  $('audit-scope').textContent = audit.scope;
  $('k-area').textContent = (audit.areaM2 / 10000).toFixed(2) + ' 万㎡';
  $('a-area').textContent = (audit.areaM2 / 10000).toFixed(2) + '万㎡';
  $('k-cov').textContent = audit.coveredPct + '%';
  $('k-ov').textContent = audit.overlapPct + '%';
  $('k-blind').textContent = audit.blindPct + '%';
  $('a-cov').textContent = audit.coveredPct + '%';
  $('a-ov').textContent = audit.overlapPct + '%';
  $('a-blind').textContent = audit.blindPct + '%';
  $('k-bar').style.width = audit.coveredPct + '%';
  renderTable(audit);
  $('build-tag').innerHTML = '<span class="tag">BD TOPO ' + ((scene.city && scene.city.stats.buildings) || 0) + ' 栋</span>';

  const status = $('status');
  function diag(sc) {
    const m = sc.getMetrics();
    const a = sc.getAudit();
    const st = sc.getStats();
    const f = st.feed || {};
    return {
      phase: m.phase, clock: m.clock, fps: m.fps,
      persons: m.persons, density: m.density, running: m.running, fallen: m.fallen,
      coveredPct: a.coveredPct, overlapPct: a.overlapPct, blindPct: a.blindPct, areaM2: a.areaM2,
      perCamera: a.perCamera, clusters: a.clusters.slice(0, 6),
      city: st.city, usingGlb: st.usingGlb, dpr: st.dpr,
      feed: { atlasMs: Math.round(f.atlasMs || 0), detections: f.detections || 0, error: f.error || null },
      detSample: sc.getDetections('cam-03').slice(0, 3),
      errors: ERRORS.slice(0, 4), buildMs: Math.round(window.__buildMs || 0),
    };
  }
  window.__buildMs = performance.now() - t0;

  function updateLabels() {
    const proj = scene.getProjectedCameras();
    for (const p of proj) {
      const el = labelEls[p.id];
      if (!el) continue;
      if (!p.visible) { el.style.display = 'none'; continue; }
      el.style.display = 'flex';
      el.style.left = p.x + 'px';
      el.style.top = (p.y - 6) + 'px';
    }
  }

  function updateHud() {
      const m = scene.getMetrics();
      $('s-fps').textContent = m.fps || '–';
      $('s-persons').textContent = m.persons;
      $('s-cov').textContent = m.coverage.coveredPct + '%';
      $('s-blind').textContent = m.coverage.blindPct + '%';
      $('s-ov').textContent = m.coverage.overlapPct + '%';
      $('s-clock').textContent = m.clock;
      const f = m.feedStats;
      $('s-feed').textContent = f ? Math.round(f.atlasMs) + 'ms' : '–';
      // 视频条检测数
      for (const cam of cams) {
        const dets = scene.getDetections(cam.id);
        const s = slots[cam.id];
        const risk = dets.filter((d) => ['throw', 'fall', 'run'].includes(d.kind)).length;
        const crowd = dets.filter((d) => d.kind === 'crowd').length;
        s.det.textContent = dets.length;
        s.kind.innerHTML = risk ? `<span style="color:#E84026">风险 ${risk}</span>` : crowd ? `<span style="color:#ED6F21">人群 ${crowd}</span>` : '<span style="color:#8A93A0">正常</span>';
      }
      const a = scene.getAudit();
      $('k-cov').textContent = a.coveredPct + '%';
      $('k-ov').textContent = a.overlapPct + '%';
      $('k-blind').textContent = a.blindPct + '%';
      $('k-bar').style.width = a.coveredPct + '%';
      renderTable(a);
      const st = scene.getStats();
      status.textContent = [
        `fps ${m.fps}  dpr ${st.dpr}  city draws≈${st.city ? '1k' : '-'}`,
        `build ${st.city ? st.city.buildings : 0} 栋 · ${st.city ? st.city.trees : 0} 树 · glb ${st.usingGlb ? 'yes' : 'no'}`,
        `persons ${m.persons} / density ${m.density}/㎡ · run ${m.running} fall ${m.fallen}`,
        `feed atlas ${Math.round((st.feed || {}).atlasMs || 0)}ms · det ${(st.feed || {}).detections || 0} · ${(st.feed || {}).error || 'ok'}`,
        `audit ${a.coveredPct}% / ${a.overlapPct}% / ${a.blindPct}% · ${a.areaM2}㎡ · cells ${a.totalCells}`,
        `clusters ${a.clusters.length} · ext ${(a.externalBlind || []).length} · 相机修正 ${(scene.getCameraFix ? scene.getCameraFix().filter((r) => r.fixed).length : 0)}/8`,
        `errors ${ERRORS.length}`,
      ].join('\n');
      document.title = `dev-scene · ${m.persons}人 · 覆盖${a.coveredPct}% · ${m.fps}fps · err${ERRORS.length}`;
  }

  updateLabels();
  updateHud();
  let last = performance.now(), hudAcc = 0, labelAcc = 0;
  function loop(now) {
    const dt = Math.min(0.1, (now - last) / 1000);
    last = now;
    hudAcc += dt; labelAcc += dt;
    if (labelAcc > 0.06) { labelAcc = 0; updateLabels(); }
    if (hudAcc > 0.35) { hudAcc = 0; updateHud(); }
    scene.update(dt);
    requestAnimationFrame(loop);
  }
  requestAnimationFrame(loop);
  window.__ready = true;
  if (window.__autoShot) window.__autoShot(scene);
}

boot().catch((e) => {
  showError((e && e.stack) || e);
  $('status').textContent = '启动失败：' + e;
});
