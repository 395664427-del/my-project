/**
 * collab.js · 多镜协作链（真实素材模式）
 *
 * 这不是“再放一段 agent 文案”，而是把协作过程显式画出来：
 *   哪一路先发现 → 请求哪一路 → 为什么换镜 → 时间码/置信度 → 盲区后由哪一路重捕获
 * 每条 handoff 都能点进对应相机画面；右侧保留现有 Agent 研判/建议。
 */
const $ = (s, r = document) => r.querySelector(s);
const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));

function camMeta(cam, manifest) {
  const m = manifest?.cameras;
  if (Array.isArray(m)) return m.find((c) => c.id === cam) || null;
  return m?.[cam] || null;
}
function shortCam(cam, manifest) {
  const c = camMeta(cam, manifest);
  const l = c?.label || c?.name || cam;
  return String(l).split('·')[0].trim() || cam.toUpperCase();
}
function roleOf(cam, manifest) {
  const c = camMeta(cam, manifest);
  const l = c?.zone || c?.name || (typeof c?.label === 'string' ? c.label : '');
  const parts = String(l).split('·');
  return parts.length > 1 ? parts.slice(1).join('·').trim() : (l || '镜头');
}

export async function mountCollab(opts = {}) {
  const {
    ui,
    manifestUrl = 'data/real/cameras.json',
    fallbackUrl = 'data/real/cameras.lead.json',
    getT = () => 0,
    getPhase = () => 'baseline',
    clockAt = () => '',
  } = opts;
  const load = (u) => fetch(u, { cache: 'no-cache' }).then((r) => (r.ok ? r.json() : null)).catch(() => null);
  let manifest = await load(manifestUrl);
  if (!manifest) manifest = await load(fallbackUrl);
  if (!manifest) return null;

  const host = document.getElementById('threatCard');
  if (!host) return null;

  const card = document.createElement('section');
  card.className = 'card collab';
  card.id = 'collabCard';
  card.innerHTML = `
    <div class="card-h collab-h">
      <div class="ch-l"><i class="cl-dot"></i><h3>多镜协作链</h3><span class="collab-badge">REAL</span></div>
      <span class="mono collab-clock" id="collabClock">—</span>
    </div>
    <div class="collab-sub" id="collabSub">同一事件 · 多路交叉验证后再升级结论</div>
    <div class="collab-chain" id="collabChain"></div>
    <div class="collab-why" id="collabWhy"></div>
    <div class="collab-value"><b>价值</b> 单镜漏检 ↓ · 交叉验证误报 ↓ · 盲区可预测 · 轨迹连续 · 处置提前</div>
    <div class="collab-logic">协作过程：① 单镜发现局部异常 → ② 请求相邻/长焦镜 → ③ 按时间码与外观对齐 → ④ 多源一致才升级/调度</div>
    <div class="collab-src">画面：公开新闻/现场素材（演示引用） · 覆盖/轨迹：数字孪生空间索引</div>`;
  host.insertAdjacentElement('afterend', card);

  const chain = card.querySelector('#collabChain');
  const why = card.querySelector('#collabWhy');
  const sub = card.querySelector('#collabSub');
  const clock = card.querySelector('#collabClock');
  let handoffs = (manifest.handoffs || []).slice().sort((a, b) => a.t - b.t).map((h) => ({ ...h, why: h.why || h.reason || '', conf: h.conf ?? h.confidence }));
  if (!handoffs.length) handoffs = [{ t: 0, from: 'cam-02', to: 'cam-03', why: '多路在线，等待事件触发' }];

  function renderChain() {
    const first = handoffs[0]?.from;
    chain.innerHTML = (first ? `<button class="collab-node" data-cam="${esc(first)}" title="首个触发镜头">
        <span class="cn-id">${esc(shortCam(first, manifest))}</span>
        <span class="cn-role">${esc(roleOf(first, manifest))}</span>
        <span class="cn-t mono">触发</span>
      </button><i class="collab-arrow">→</i>` : '') + handoffs.map((h, i) => {
      const active = getT() >= h.t && (i === handoffs.length - 1 || getT() < handoffs[i + 1].t);
      return `<button class="collab-node ${active ? 'is-active' : ''}" data-cam="${esc(h.to)}" title="${esc(h.why)}">
        <span class="cn-id">${esc(shortCam(h.to, manifest))}</span>
        <span class="cn-role">${esc(roleOf(h.to, manifest))}</span>
        <span class="cn-t mono">${esc(clockAt(h.t) || '')}</span>
      </button>${i < handoffs.length - 1 ? '<i class="collab-arrow">→</i>' : ''}`;
    }).join('');
    chain.querySelectorAll('.collab-node').forEach((b) => b.addEventListener('click', () => {
      try { ui.openCamera?.(b.dataset.cam); } catch (e) { /* noop */ }
    }));
    const t = getT();
    const current = handoffs.filter((h) => h.t <= t).slice(-1)[0];
    const next = handoffs.find((h) => h.t > t);
    if (current) {
      sub.textContent = `同一事件 · ${shortCam(current.from, manifest)} → ${shortCam(current.to, manifest)} 交叉验证`;
      why.innerHTML = `<b>为什么这样换镜：</b>${esc(current.why)}${current.conf ? ` <span class="mono">· 置信度 ${Number(current.conf).toFixed(2)}</span>` : ''}`;
    } else {
      sub.textContent = '8 路在线 · 自动巡检中，尚未触发跨镜复核';
      why.innerHTML = '<b>协作前置：</b>边缘只报“局部异常”，中心 Agent 先找第二路独立视角，避免单镜误报直接升级。';
    }
    clock.textContent = t >= 0 ? (clockAt(t) || '') : '';
  }

  const emitted = new Set();
  function emitCollabMessages() {
    const t = getT();
    for (const h of handoffs) {
      if (t < h.t || emitted.has(h.t)) continue;
      emitted.add(h.t);
      const text = h.t <= 150
        ? `${shortCam(h.from, manifest)} 全景发现异常，中心 Agent 请求 ${shortCam(h.to, manifest)} 第二视角复核；跨镜时间码对齐后才升级结论。`
        : h.t <= 260
          ? `${shortCam(h.from, manifest)} 发现目标进入遮挡区；${shortCam(h.to, manifest)} 补位/回拉，先用相邻镜预测重现位置，再决定是否升 L4。`
          : `${shortCam(h.from, manifest)} 与 ${shortCam(h.to, manifest)} 完成同一目标重识别（置信度 ${Number(h.conf || .8).toFixed(2)}）；多镜证据合并，处置链继续。`;
      try { ui.pushAgentMessage?.({ source: 'center', cam: h.to, text, time: clockAt(h.t) || '' }); } catch (e) { /* noop */ }
    }
  }
  renderChain();
  const timer = setInterval(() => { renderChain(); emitCollabMessages(); }, 500);
  // 允许外部销毁（演示切换/测试）
  card.__dispose = () => clearInterval(timer);
  return { card, render: renderChain, manifest };
}
