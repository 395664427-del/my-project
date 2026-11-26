/**
 * web/paris/js/audio.js — 中文神经 TTS 播放器 + 声呐告警音（audio-tts）
 *
 * 契约 API（docs/CONTRACT.md §2.5）：
 *   createAudio(manifest) -> { speak(idOrText, {interrupt}), alarm(level), setMuted(bool), unlock(), isMuted() }
 * 附加（可选，供集成方使用）：stop() / stopAlarm() / preload(ids) / on(event, cb) /
 *   onSubtitle=fn / onError=fn / textOf(id) / durationOf(id) / has(id) / ids() / state()
 *
 * 设计要点
 *  - **不使用** speechSynthesis / 系统语音（contract §6 明令禁止 macOS say）；只播本地 mp3。
 *  - 清单里没有的 id（或纯文本）不报错：走"字幕档"，按字数估算时长显示字幕，音频静默降级。
 *  - 顺序播放队列；interrupt=true 立刻停当前并清队列（高危播报要抢话）。
 *  - 静音时不出声但仍走字幕时钟，保证时间轴与画面不错位。
 *  - 浏览器自动播放限制：首次用户手势后 unlock()，被拦下的那条在解锁后自动补播（补播不再重复出字幕）。
 *  - 告警音优先用 MetroGuard 的 alert_high / alert_watch 样本（AAC/.mp4，兼容 18898）；
 *    样本不可用时回退 WebAudio 潜艇声呐（低频 ping + 回响 + 双音警笛）。
 *
 * 字幕回调：opts.onSubtitle / api.onSubtitle = fn(text, meta)；另有 window 事件
 *   'paris:subtitle' 与 window.__PARIS__.ui.setSubtitle 兜底，因此 main.js 只传 manifest 也能出字幕。
 */

const DEFAULT_ALARM_VOLUME = 0.8;
const MAX_EST_SECONDS = 14;

/* ---------------------------------------------------------------- 工具 */

function toItems(manifest) {
  const raw = Array.isArray(manifest)
    ? manifest
    : (manifest && (manifest.items || manifest.audio || manifest.list)) || [];
  const out = [];
  for (const it of raw) {
    if (!it || !it.id) continue;
    out.push({
      id: String(it.id),
      text: String(it.text || ''),
      textZh: String(it.text_zh || ''),
      file: String(it.file || ''),
      duration: Number(it.duration) || 0,
      voice: it.voice || '',
      engine: it.engine || '',
      volume: Number(it.volume) || 1,
      kind: it.kind || '',
    });
  }
  return out;
}

/** 没有音频文件时用：中文播报约 4.2 字/秒，再加一点起落。 */
function estimateSeconds(text) {
  const s = String(text || '').replace(/\s+/g, '');
  if (!s) return 1.2;
  return Math.min(MAX_EST_SECONDS, Math.max(1.2, s.length / 4.2 + 0.5));
}

function clamp(x, lo, hi) {
  return Math.min(hi, Math.max(lo, x));
}

function safeCall(fn, ...a) {
  try {
    return fn(...a);
  } catch (e) {
    return undefined; // 回调里的异常不能拖垮播放器
  }
}

/* --------------------------------------------------------- 声呐告警音 */

/**
 * 潜艇声呐式告警总线：低频 ping（下扫）+ 反馈延迟做的渐弱回响 + 双音警笛尾。
 * 全程正弦/三角波 + 低通，避免高频方波那种刺耳感。
 */
function makeAlarmBus(ctx, dest, level) {
  const bus = ctx.createGain();
  bus.gain.value = level;
  bus.connect(dest);

  const tone = ctx.createBiquadFilter();
  tone.type = 'lowpass';
  tone.frequency.value = 2400;
  tone.Q.value = 0.5;
  tone.connect(bus);

  // "回响"：短反馈延迟 + 阻尼低通，模拟水下余响
  const delay = ctx.createDelay(1.2);
  delay.delayTime.value = 0.19;
  const fb = ctx.createGain();
  fb.gain.value = 0.34;
  const damp = ctx.createBiquadFilter();
  damp.type = 'lowpass';
  damp.frequency.value = 1100;
  const wet = ctx.createGain();
  wet.gain.value = 0.45;
  delay.connect(damp);
  damp.connect(fb);
  fb.connect(delay);
  delay.connect(wet);
  wet.connect(tone);

  return { bus, tone, delay, wet };
}

function ping(bus, ctx, t, f0, f1, dur, gain) {
  const env = ctx.createGain();
  env.gain.setValueAtTime(0.0001, t);
  env.gain.exponentialRampToValueAtTime(Math.max(0.0002, gain), t + 0.014);
  env.gain.exponentialRampToValueAtTime(0.0001, t + dur);
  env.connect(bus.tone);
  env.connect(bus.delay);

  const o = ctx.createOscillator();
  o.type = 'sine';
  o.frequency.setValueAtTime(f0, t);
  o.frequency.exponentialRampToValueAtTime(Math.max(20, f1), t + dur * 0.85);
  o.connect(env);
  o.start(t);
  o.stop(t + dur + 0.05);

  // 低频体感（笔记本喇叭听不到极低频，它只负责"厚"）
  const sub = ctx.createOscillator();
  sub.type = 'sine';
  sub.frequency.setValueAtTime(f0 * 0.5, t);
  sub.frequency.exponentialRampToValueAtTime(Math.max(18, f1 * 0.5), t + dur * 0.8);
  const subEnv = ctx.createGain();
  subEnv.gain.setValueAtTime(0.0001, t);
  subEnv.gain.exponentialRampToValueAtTime(Math.max(0.0002, gain * 0.45), t + 0.02);
  subEnv.gain.exponentialRampToValueAtTime(0.0001, t + dur * 0.75);
  sub.connect(subEnv);
  subEnv.connect(bus.tone);
  sub.start(t);
  sub.stop(t + dur);
}

function sirenTone(bus, ctx, t, freq, dur, gain) {
  const lp = ctx.createBiquadFilter();
  lp.type = 'lowpass';
  lp.frequency.setValueAtTime(1600, t);
  lp.frequency.linearRampToValueAtTime(2200, t + dur * 0.4);
  lp.frequency.linearRampToValueAtTime(1200, t + dur);
  lp.connect(bus.tone);

  const env = ctx.createGain();
  const a = Math.min(0.03, dur * 0.2);
  env.gain.setValueAtTime(0.0001, t);
  env.gain.exponentialRampToValueAtTime(Math.max(0.0002, gain), t + a);
  env.gain.setValueAtTime(Math.max(0.0002, gain), t + dur * 0.72);
  env.gain.exponentialRampToValueAtTime(0.0001, t + dur);
  env.connect(lp);

  const o = ctx.createOscillator();
  o.type = 'triangle';
  o.frequency.setValueAtTime(freq, t);
  o.frequency.linearRampToValueAtTime(freq * 1.035, t + dur * 0.5);
  o.frequency.linearRampToValueAtTime(freq, t + dur);
  o.connect(env);
  o.start(t);
  o.stop(t + dur + 0.03);
}

/** 等级归一化：3/L3/warn → L3；4/L4/critical → L4；其它 → '' */
function normalizeAlarmLevel(level) {
  const raw = String(level == null ? '' : level).toUpperCase();
  if (raw === '4' || raw === 'L4' || raw === 'CRITICAL' || raw === 'DANGER') return 'L4';
  if (raw === '3' || raw === 'L3' || raw === 'WARN' || raw === 'WARNING') return 'L3';
  return '';
}

/**
 * 自检专用：把声呐告警渲染进任意 AudioContext（含 OfflineAudioContext），返回时长秒数。
 * 不参与正常播放路径；smoke_audio.html 用它把 L3/L4 离线渲染成波形做峰值/频谱校验。
 */
export function renderAlarm(ctx, dest, level, gain = DEFAULT_ALARM_VOLUME) {
  const key = normalizeAlarmLevel(level);
  if (!key || !ctx || !dest) return 0;
  const bus = makeAlarmBus(ctx, dest, gain);
  return scheduleAlarm(ctx, bus, key);
}

/** 排程 L3（警戒，约 2.6s）/ L4（危急，约 3.3s），返回总时长（秒）。 */
function scheduleAlarm(ctx, bus, key) {
  const t0 = ctx.currentTime + 0.03;

  if (key !== 'L4') {
    ping(bus, ctx, t0, 212, 148, 1.15, 0.5);
    ping(bus, ctx, t0 + 0.62, 190, 136, 1.05, 0.3);
    [523.25, 392.0, 523.25, 392.0].forEach((f, i) =>
      sirenTone(bus, ctx, t0 + 1.22 + i * 0.3, f, 0.29, 0.115));
    return 2.6;
  }

  ping(bus, ctx, t0, 168, 104, 1.35, 0.62);
  ping(bus, ctx, t0 + 0.55, 168, 104, 1.25, 0.42);
  ping(bus, ctx, t0 + 1.12, 142, 92, 1.2, 0.3);
  [622.25, 466.16, 659.25, 493.88, 622.25, 466.16].forEach((f, i) =>
    sirenTone(bus, ctx, t0 + 1.3 + i * 0.28, f, 0.27, 0.15));
  return 3.35;
}

/* ------------------------------------------------------------- 播放器 */

export function createAudio(manifest, options) {
  const opts = Object.assign({}, options || {});
  const items = toItems(manifest);
  const byId = new Map(items.map((it) => [it.id, it]));

  const listeners = { subtitle: [], error: [], speak: [], alarm: [], state: [] };
  function emit(name, payload) {
    const arr = listeners[name];
    if (arr) for (const fn of arr) safeCall(fn, payload);
  }

  /* ---- 元素缓存 ---- */
  const cache = new Map();
  const cacheSize = clamp(Number(opts.cacheSize) || 24, 4, 64);

  function baseURL() {
    if (opts.baseURL) return String(opts.baseURL);
    try {
      return document.baseURI || location.href;
    } catch (e) {
      return '';
    }
  }
  function urlOf(item) {
    if (!item || !item.file) return '';
    try {
      return new URL(item.file, baseURL()).href;
    } catch (e) {
      return item.file;
    }
  }
  /* ---- MetroGuard 告警样本（搬迁） ---- */
  const SFX_FILES = {
    L4: 'assets/audio/sfx/alert_high.mp4',
    L3: 'assets/audio/sfx/alert_watch.mp4',
  };
  // 一次性现场 SFX（警笛/玻璃碎/瓶子/闪光弹/对讲机/垃圾桶/PA哔）
  const ONE_SHOT_SFX = {
    siren: 'assets/audio/sfx/siren_wail.mp3',
    glass: 'assets/audio/sfx/glass_break.mp3',
    bottle: 'assets/audio/sfx/bottle_smash.mp3',
    flashbang: 'assets/audio/sfx/flashbang.mp3',
    radio: 'assets/audio/sfx/radio_click.mp3',
    trash: 'assets/audio/sfx/trash_roll.mp3',
    command: 'assets/audio/sfx/alert_command.mp3',
    pahorn: 'assets/audio/sfx/pa_horn.mp3',
  };
  // 环境音床（循环，按 phase 切换）
  const AMB_FILES = {
    baseline: 'assets/audio/amb/amb_baseline.mp3',
    protest: 'assets/audio/amb/amb_protest.mp3',
    riot: 'assets/audio/amb/amb_riot.mp3',
  };
  const AMB_LEVEL = { baseline: 0.55, protest: 0.75, riot: 0.9 };
  const sfxCache = new Map();
  let sfxTimer = null;
  const ambCache = new Map();
  let ambCurrent = null;
  let ambFadeTimer = null;
  let pendingAmb = null;
  let lastSfx = '';
  let chaosActive = false;
  let chaosPending = false;
  let chaosEndTimer = null;
  let chaosSirenTimer = null;
  let chaosImpactTimer = null;

  function sfxUrl(key) {
    const f = SFX_FILES[key];
    if (!f) return '';
    try { return new URL(f, baseURL()).href; } catch (e) { return f; }
  }

  function getSfx(key) {
    if (!SFX_FILES[key] || typeof Audio !== 'function') return null;
    if (sfxCache.has(key)) return sfxCache.get(key);
    try {
      const el = new Audio(sfxUrl(key));
      el.preload = 'auto';
      el.volume = clamp(alarmGainVal * volume, 0, 1);
      el.addEventListener('error', () => { sfxCache.delete(key); }, { once: true });
      sfxCache.set(key, el);
      return el;
    } catch (e) {
      return null;
    }
  }

  function preloadSfx() {
    Object.keys(SFX_FILES).forEach((k) => {
      const el = getSfx(k);
      if (el && typeof el.load === 'function') { try { el.load(); } catch (e) { /* noop */ } }
    });
  }

  function playSfxAlarm(key) {
    if (!unlocked) return false;
    const el = getSfx(key);
    if (!el) return false;
    try {
      el.pause();
      el.currentTime = 0;
      el.loop = true;
      el.muted = muted;
      el.volume = clamp(alarmGainVal * volume, 0, 1);
      const p = el.play();
      if (p && typeof p.catch === 'function') p.catch(() => {});
      if (sfxTimer) clearTimeout(sfxTimer);
      const dur = key === 'L4' ? 4.6 : 2.1;
      sfxTimer = setTimeout(() => { stopSfxAlarm(); }, dur * 1000);
      return true;
    } catch (e) {
      return false;
    }
  }

  function stopSfxAlarm() {
    if (sfxTimer) { clearTimeout(sfxTimer); sfxTimer = null; }
    for (const el of sfxCache.values()) {
      try { el.pause(); el.loop = false; el.currentTime = 0; } catch (e) { /* noop */ }
    }
  }

  /* ---- 冲突段持续混乱层（3–8s 随机撞击；警笛 15–23s 再来一次） ---- */
  function playChaosImpact() {
    if (!chaosActive) return;
    const roll = Math.random();
    const key = roll < 0.40 ? 'glass' : roll < 0.70 ? 'bottle' : roll < 0.85 ? 'trash' : 'flashbang';
    const ranges = { glass: [0.5, 0.86], bottle: [0.42, 0.78], trash: [0.38, 0.68], flashbang: [0.32, 0.66] };
    const [lo, hi] = ranges[key] || [0.4, 0.8];
    playOneShot(key, { volume: lo + Math.random() * (hi - lo) });
  }

  function scheduleChaosImpact() {
    if (!chaosActive) return;
    const delay = 3000 + Math.random() * 5000;
    chaosImpactTimer = setTimeout(() => {
      if (!chaosActive) return;
      playChaosImpact();
      scheduleChaosImpact();
    }, delay);
  }

  function scheduleChaosSiren(first = false) {
    if (!chaosActive) return;
    const delay = first ? 0 : 15000 + Math.random() * 8000;
    chaosSirenTimer = setTimeout(() => {
      if (!chaosActive) return;
      playOneShot('siren', { volume: 0.32 + Math.random() * 0.22 });
      scheduleChaosSiren(false);
    }, delay);
  }

  function startChaos() {
    if (chaosActive) return;
    if (!unlocked) { chaosPending = true; return; }
    chaosActive = true;
    if (chaosEndTimer) clearTimeout(chaosEndTimer);
    chaosEndTimer = setTimeout(() => stopChaos(), 118000);
    scheduleChaosSiren(true);
    scheduleChaosImpact();
    emit('state', api.state());
  }

  function stopChaos() {
    chaosPending = false;
    if (!chaosActive) return;
    chaosActive = false;
    if (chaosEndTimer) { clearTimeout(chaosEndTimer); chaosEndTimer = null; }
    if (chaosSirenTimer) { clearTimeout(chaosSirenTimer); chaosSirenTimer = null; }
    if (chaosImpactTimer) { clearTimeout(chaosImpactTimer); chaosImpactTimer = null; }
    emit('state', api.state());
  }

  /* ---- 一次性现场 SFX ---- */
  function getOneShot(key) {
    const f = ONE_SHOT_SFX[key];
    if (!f || typeof Audio !== 'function') return null;
    if (sfxCache.has('one_' + key)) return sfxCache.get('one_' + key);
    try {
      const el = new URL(f, baseURL()).href;
      const a = new Audio(el);
      a.preload = 'auto';
      a.addEventListener('error', () => console.warn('[sfx] file failed', key, el), { once: true });
      sfxCache.set('one_' + key, a);
      return a;
    } catch (e) { return null; }
  }

  function playOneShot(key, opts) {
    if (!unlocked) { console.warn('[sfx] not unlocked yet', key); return false; }
    if (muted) return false;
    const o = opts || {};
    const el = getOneShot(key);
    if (!el) return false;
    try {
      el.pause();
      el.currentTime = 0;
      el.loop = !!o.loop;
      el.volume = clamp((o.volume != null ? o.volume : 0.7) * volume, 0, 1);
      const p = el.play();
      lastSfx = key;
      if (p && typeof p.catch === 'function') p.catch((e) => console.warn('[sfx] play failed', key, e?.name || e));
      return true;
    } catch (e) { return false; }
  }

  function stopOneShot(key) {
    const el = sfxCache.get('one_' + key);
    if (el) { try { el.pause(); el.loop = false; el.currentTime = 0; } catch (e) {} }
  }

  /* ---- 环境音床（交叉淡入淡出） ---- */
  function getAmb(key) {
    const f = AMB_FILES[key];
    if (!f || typeof Audio !== 'function') return null;
    if (ambCache.has(key)) return ambCache.get(key);
    try {
      const el = new Audio(new URL(f, baseURL()).href);
      el.loop = true;
      el.preload = 'auto';
      el.addEventListener('error', () => console.warn('[ambience] file failed', key, el.src), { once: true });
      el.volume = 0;
      ambCache.set(key, el);
      return el;
    } catch (e) { return null; }
  }

  function setAmbience(key) {
    if (!key || key === ambCurrent) return;
    if (!unlocked) { pendingAmb = key; return; }
    if (ambFadeTimer) { clearInterval(ambFadeTimer); ambFadeTimer = null; }
    const prev = ambCurrent ? ambCache.get(ambCurrent) : null;
    const next = getAmb(key);
    ambCurrent = key;
    if (!next) return;
    try {
      next.muted = muted;
      next.volume = 0;
      const p = next.play();
      if (p && typeof p.catch === 'function') p.catch((e) => console.warn('[ambience] play failed', key, e?.name || e));
    } catch (e) { console.warn('[ambience] play throw', e); }
    const target = (AMB_LEVEL[key] || 0.4) * volume;
    const fromPrev = prev ? Number(prev.volume) : 0;
    const fromNext = 0;
    const steps = 30; // ~1.5s crossfade at 50ms tick
    let i = 0;
    ambFadeTimer = setInterval(() => {
      i++;
      const k = i / steps;
      try {
        if (prev) prev.volume = clamp(fromPrev * (1 - k), 0, 1);
        next.volume = clamp(target * k, 0, 1);
      } catch (e) {}
      if (i >= steps) {
        if (ambFadeTimer) { clearInterval(ambFadeTimer); ambFadeTimer = null; }
        if (prev) { try { prev.pause(); } catch (e) {} }
      }
    }, 50);
  }

  function getEl(item) {
    if (!item || !item.file) return null;
    const hit = cache.get(item.id);
    if (hit) return hit;
    if (typeof Audio !== 'function') return null;
    let el;
    try {
      el = new Audio();
      el.preload = 'auto';
      el.src = urlOf(item);
    } catch (e) {
      return null;
    }
    if (cache.size >= cacheSize) {
      const oldest = cache.keys().next().value;
      const dead = cache.get(oldest);
      if (dead) {
        try {
          dead.pause();
          dead.removeAttribute('src');
        } catch (e) {
          /* noop */
        }
      }
      cache.delete(oldest);
    }
    cache.set(item.id, el);
    return el;
  }

  /* ---- 状态 ---- */
  let muted = false;
  let unlocked = false;
  let ctx = null;
  let master = null;          // 告警总线终点（受静音控制）
  let alarmBus = null;
  let alarmLevel = null;
  let alarmStopAt = 0;
  let currentJob = null;
  let queue = [];
  let pumping = false;
  let pendingReplay = null;   // 被自动播放策略拦下的请求
  const volume = clamp(Number(opts.volume) || 1, 0, 2);
  const alarmGainVal = clamp(Number(opts.alarmVolume) || DEFAULT_ALARM_VOLUME, 0, 2);

  /* ---- 字幕 / 错误 ---- */
  function subtitle(text, meta) {
    const payload = {
      text: text || '',
      id: (meta && meta.id) || '',
      kind: (meta && meta.kind) || 'tts',
      duration: (meta && meta.duration) || 0,
    };
    const fn = opts.onSubtitle || api.onSubtitle;
    if (typeof fn === 'function') safeCall(fn, payload.text, payload);
    emit('subtitle', payload);
    try {
      if (typeof window !== 'undefined' && typeof window.dispatchEvent === 'function'
        && typeof CustomEvent === 'function') {
        window.dispatchEvent(new CustomEvent('paris:subtitle', { detail: payload }));
      }
    } catch (e) {
      /* noop */
    }
    // 兜底：集成方只传了 manifest 时，直接借 ui 的 setSubtitle
    if (typeof fn !== 'function') {
      const uiFn = globalThis.__PARIS__ && globalThis.__PARIS__.ui && globalThis.__PARIS__.ui.setSubtitle;
      if (typeof uiFn === 'function') safeCall(uiFn, payload.text);
    }
  }

  function fail(reason, meta) {
    const payload = Object.assign({ reason: String(reason || 'audio-error') }, meta || {});
    const fn = opts.onError || api.onError;
    if (typeof fn === 'function') safeCall(fn, payload);
    emit('error', payload);
    return payload;
  }

  /* ---- AudioContext ---- */
  function ensureCtx() {
    if (ctx) return ctx;
    const AC = globalThis.AudioContext || globalThis.webkitAudioContext;
    if (!AC) return null;
    try {
      ctx = new AC({ latencyHint: 'interactive' });
      master = ctx.createGain();
      master.gain.value = muted ? 0 : 1;
      master.connect(ctx.destination);
    } catch (e) {
      ctx = null;
      master = null;
      fail('audio-context-failed', {});
    }
    return ctx;
  }

  function resumeCtx() {
    if (!ctx) return Promise.resolve(false);
    if (ctx.state === 'running') return Promise.resolve(true);
    try {
      const p = ctx.resume();
      if (p && typeof p.then === 'function') {
        return p.then(() => ctx.state === 'running').catch(() => false);
      }
    } catch (e) {
      /* noop */
    }
    return Promise.resolve(false);
  }

  /* ---- 自动播放解锁 ---- */
  const UNLOCK_EVENTS = ['pointerdown', 'keydown', 'touchstart', 'click'];
  let unlockArmed = false;
  function armUnlock() {
    if (unlockArmed) return;
    unlockArmed = true;
    if (typeof window === 'undefined' || typeof window.addEventListener !== 'function') return;
    const handler = () => {
      UNLOCK_EVENTS.forEach((ev) => window.removeEventListener(ev, handler, true));
      unlockArmed = false;
      unlock().then((ok) => {
        if (ok && pendingReplay) {
          const job = pendingReplay;
          pendingReplay = null;
          job.__replay = true; // 补播：只出声，不再重复推字幕
          enqueue(job, null);
        }
      });
    };
    UNLOCK_EVENTS.forEach((ev) => window.addEventListener(ev, handler, true));
  }

  /** 首次用户手势后调用：恢复 AudioContext 并播一帧静音，解除自动播放限制。 */
  function unlock() {
    if (unlocked) return Promise.resolve(true);
    const c = ensureCtx();
    const prime = () => {
      try {
        const frames = Math.max(1, Math.floor(ctx.sampleRate * 0.02));
        const b = ctx.createBuffer(1, frames, ctx.sampleRate);
        const s = ctx.createBufferSource();
        s.buffer = b;
        s.connect(master);
        s.start();
      } catch (e) {
        /* noop */
      }
      unlocked = true;
      preloadSfx();
      Object.keys(ONE_SHOT_SFX).forEach((k) => getOneShot(k));
      Object.keys(AMB_FILES).forEach((k) => getAmb(k));
      if (pendingAmb) { const k = pendingAmb; pendingAmb = null; setAmbience(k); }
      if (chaosPending) { chaosPending = false; startChaos(); }
      emit('state', api.state());
      return true;
    };
    if (!c) {
      unlocked = true; // 没有 WebAudio 也放行：HTMLAudio 在手势里仍可能播得动
      emit('state', api.state());
      return Promise.resolve(true);
    }
    return resumeCtx().then(() => prime()).catch(() => {
      unlocked = true;
      return true;
    });
  }

  /* ---- 告警 ---- */
  function stopAlarm() {
    const had = alarmLevel;
    alarmLevel = null;
    alarmStopAt = 0;
    stopSfxAlarm();
    if (ctx && alarmBus) {
      try {
        alarmBus.bus.gain.cancelScheduledValues(ctx.currentTime);
        alarmBus.bus.gain.setTargetAtTime(0.0001, ctx.currentTime, 0.02);
      } catch (e) {
        /* noop */
      }
      alarmBus = null;
    }
    if (had) emit('alarm', { level: had, stopped: true });
  }

  /* ---- 等待原语（可被 stop() 打断） ---- */
  function sleep(ms, job) {
    return new Promise((resolve) => {
      const id = setTimeout(() => {
        if (job) job.__detach = null;
        resolve('ended');
      }, Math.max(0, ms));
      if (job) {
        job.__detach = () => {
          clearTimeout(id);
          job.__detach = null;
          resolve('interrupted');
        };
      }
    });
  }

  function waitEl(el, job) {
    return new Promise((resolve) => {
      let done = false;
      const finish = (reason) => {
        if (done) return;
        done = true;
        el.removeEventListener('ended', onEnded);
        el.removeEventListener('error', onError);
        if (job) job.__detach = null;
        resolve(reason);
      };
      const onEnded = () => finish('ended');
      const onError = () => finish('error');
      el.addEventListener('ended', onEnded);
      el.addEventListener('error', onError);
      if (job) {
        job.__detach = (reason) => {
          try {
            el.pause();
            el.currentTime = 0;
          } catch (e) {
            /* noop */
          }
          finish(reason || 'interrupted');
        };
      }
    });
  }

  /* ---- 播放单条 ---- */
  async function playJob(job) {
    const { item, text } = job;
    const durHint = (item && item.duration) || estimateSeconds(text);
    const say = !job.__replay; // 补播不重复推字幕

    if (muted) {
      if (say) subtitle((item && item.textZh) || text, { id: job.id, duration: durHint });
      emit('speak', { id: job.id, text, spoken: false, reason: 'muted' });
      await sleep(durHint * 1000, job);
      if (say) subtitle('');
      return { id: job.id, spoken: false, reason: 'muted' };
    }

    const el = item && item.file ? getEl(item) : null;
    if (!el) {
      // 没有音频（清单缺文件 / 未生成）：字幕档降级，不打断演示
      if (item && item.file) fail('audio-missing', { id: job.id });
      if (say) subtitle((item && item.textZh) || text, { id: job.id, duration: durHint });
      emit('speak', { id: job.id, text, spoken: false, reason: 'no-file' });
      await sleep(durHint * 1000, job);
      if (say) subtitle('');
      return { id: job.id, spoken: false, reason: 'no-file' };
    }

    if (say) subtitle((item && item.textZh) || text, { id: job.id, duration: durHint });
    try {
      el.volume = clamp((item ? item.volume : 1) * volume, 0, 1);
      el.currentTime = 0;
    } catch (e) {
      /* noop */
    }

    const waitP = waitEl(el, job);
    try {
      const p = el.play();
      if (p && typeof p.catch === 'function') await p;
    } catch (err) {
      const name = (err && err.name) || '';
      if (name === 'NotAllowedError' || /user gesture/i.test(String(err && err.message))) {
        if (!pendingReplay) pendingReplay = job; // 解锁后补播
        armUnlock();
        await sleep(durHint * 1000, job);
        if (say) subtitle('');
        return { id: job.id, spoken: false, reason: 'autoplay-blocked' };
      }
      if (job.__detach) {
        const detach = job.__detach;
        job.__detach = null;
        detach('error');
      }
      fail(name || 'play-failed', { id: job.id });
      if (say) subtitle('');
      emit('speak', { id: job.id, text, spoken: false, reason: name || 'play-failed' });
      return { id: job.id, spoken: false, reason: name || 'play-failed' };
    }

    const how = await waitP;
    if (say) subtitle('');
    if (how === 'error') {
      fail('audio-decode-error', { id: job.id });
      emit('speak', { id: job.id, text, spoken: false, reason: 'decode-error' });
      return { id: job.id, spoken: false, reason: 'decode-error' };
    }
    emit('speak', { id: job.id, text, spoken: how === 'ended', reason: how });
    return { id: job.id, spoken: how === 'ended', reason: how };
  }

  /* ---- 队列 ---- */
  function stop() {
    // 清队列：未开播的立刻以 dropped 结束，避免 await speak() 挂住
    const dropped = queue;
    queue = [];
    for (const job of dropped) {
      job.__detach = null;
      if (job.resolve) job.resolve({ id: job.id, spoken: false, reason: 'dropped' });
    }
    const job = currentJob;
    if (job && typeof job.__detach === 'function') {
      const d = job.__detach;
      job.__detach = null;
      d('interrupted');
    }
  }

  async function pump() {
    if (pumping) return;
    pumping = true;
    try {
      while (queue.length) {
        const job = queue.shift();
        currentJob = job;
        let result;
        try {
          result = await playJob(job);
        } catch (err) {
          if (job.__detach) {
            const d = job.__detach;
            job.__detach = null;
            d('error');
          }
          fail((err && err.message) || 'play-exception', { id: job.id });
          result = { id: job.id, spoken: false, reason: 'exception' };
        }
        currentJob = null;
        if (job.resolve) job.resolve(result);
      }
    } finally {
      pumping = false;
    }
  }

  function enqueue(job, speakOpts) {
    if (!job.resolve) {
      job.promise = new Promise((res) => { job.resolve = res; });
    }
    if (speakOpts && speakOpts.interrupt) stop();
    queue.push(job);
    pump();
    return job.promise;
  }

  /* ---- 公开 API ---- */
  const api = {
    onSubtitle: typeof opts.onSubtitle === 'function' ? opts.onSubtitle : null,
    onError: typeof opts.onError === 'function' ? opts.onError : null,
    onAlarm: null,

    /**
     * speak('tension') / speak('任意文本', {interrupt:true})
     * 返回 Promise<{id, spoken, reason}>；被打断时 reason='interrupted'，被清队时 'dropped'。
     */
    speak(idOrText, speakOpts) {
      const so = Object.assign({ interrupt: false }, speakOpts || {});
      const key = idOrText == null ? '' : String(idOrText);
      const item = byId.get(key) || null;
      const text = item ? item.text : key;
      if (!text) return Promise.resolve({ id: item ? item.id : '', spoken: false, reason: 'empty' });
      const job = {
        id: item ? item.id : '',
        item,
        text,
        resolve: null,
        promise: null,
        __detach: null,
        __replay: false,
      };
      return enqueue(job, so);
    },

    /** 高危告警：'L3' 警戒 / 'L4' 危急（优先 MetroGuard 样本，WebAudio 兜底） */
    alarm(level) {
      const key = normalizeAlarmLevel(level);
      if (!key) {
        fail('bad-alarm-level', { level: String(level) });
        return { level: '', played: false, duration: 0 };
      }
      if (muted) {
        emit('alarm', { level: key, played: false, reason: 'muted' });
        return { level: key, played: false, duration: 0 };
      }
      // 优先搬 MetroGuard 的真实告警样本；失败再走 WebAudio 声呐
      if (playSfxAlarm(key)) {
        const dur = key === 'L4' ? 4.6 : 2.1;
        alarmLevel = key;
        alarmStopAt = Date.now() + dur * 1000;
        emit('alarm', { level: key, played: true, duration: dur, source: 'metroguard' });
        if (typeof api.onAlarm === 'function') safeCall(api.onAlarm, { level: key, duration: dur, source: 'metroguard' });
        return { level: key, played: true, duration: dur, source: 'metroguard' };
      }
      const c = ensureCtx();
      if (!c) {
        emit('alarm', { level: key, played: false, reason: 'no-audio-context' });
        return { level: key, played: false, duration: 0 };
      }
      if (c.state !== 'running') resumeCtx();
      try {
        if (alarmBus) { // 上一声还没散：把余音收掉，避免叠成噪音
          alarmBus.bus.gain.cancelScheduledValues(c.currentTime);
          alarmBus.bus.gain.setTargetAtTime(0.0001, c.currentTime, 0.03);
          alarmBus = null;
        }
        alarmBus = makeAlarmBus(c, master, alarmGainVal * volume);
        const dur = scheduleAlarm(c, alarmBus, key);
        alarmLevel = key;
        alarmStopAt = Date.now() + dur * 1000;
        emit('alarm', { level: key, played: true, duration: dur });
        if (typeof api.onAlarm === 'function') safeCall(api.onAlarm, { level: key, duration: dur });
        return { level: key, played: true, duration: dur };
      } catch (e) {
        fail((e && e.message) || 'alarm-failed', { level: key });
        return { level: key, played: false, duration: 0 };
      }
    },

    setMuted(next) {
      muted = !!next;
      if (muted) {
        stop();
        stopAlarm();
        stopChaos();
      }
      if (master && ctx) {
        try {
          master.gain.setTargetAtTime(muted ? 0 : 1, ctx.currentTime, 0.02);
        } catch (e) {
          master.gain.value = muted ? 0 : 1;
        }
      }
      for (const el of cache.values()) {
        try {
          el.muted = muted;
        } catch (e) {
          /* noop */
        }
      }
      for (const el of ambCache.values()) {
        try { el.muted = muted; } catch (e) {}
      }
      emit('state', api.state());
      return muted;
    },

    isMuted() {
      return muted;
    },

    unlock,

    stop,

    stopAlarm,

    /** 一次性现场 SFX：siren/glass/bottle/flashbang/radio/trash/command/pahorn */
    playSfx(key, opts) { return playOneShot(key, opts); },
    startChaos() { startChaos(); },
    stopChaos() { stopChaos(); },

    /** 停掉某个一次性 SFX（如警笛提前结束） */
    stopSfx(key) { stopOneShot(key); },

    /** 切换环境音床：baseline / protest / riot，自动交叉淡入 */
    setAmbience(key) { setAmbience(key); },

    /** 当前环境床 */
    ambience() { return ambCurrent; },

    /** 预取音频，减少首播延迟（首屏 3 秒接入动画期间调用） */
    preload(ids) {
      const list = Array.isArray(ids) && ids.length ? ids : items.map((i) => i.id);
      for (const id of list) {
        const el = getEl(byId.get(String(id)));
        if (el && typeof el.load === 'function') {
          try {
            el.load();
          } catch (e) {
            /* noop */
          }
        }
      }
      return list.length;
    },

    on(event, cb) {
      if (listeners[event] && typeof cb === 'function') listeners[event].push(cb);
      return api;
    },

    off(event, cb) {
      const arr = listeners[event];
      if (!arr) return api;
      const i = arr.indexOf(cb);
      if (i >= 0) arr.splice(i, 1);
      return api;
    },

    textOf(id) {
      const it = byId.get(String(id));
      return it ? it.text : '';
    },

    durationOf(id) {
      const it = byId.get(String(id));
      return it ? it.duration || estimateSeconds(it.text) : 0;
    },

    has(id) {
      return byId.has(String(id));
    },

    ids() {
      return items.map((i) => i.id);
    },

    /** 调试 / 自检快照 */
    state() {
      return {
        muted,
        unlocked,
        pending: queue.length,
        current: currentJob ? currentJob.id || '(text)' : null,
        alarm: alarmLevel,
        alarmRemainingMs: Math.max(0, alarmStopAt - Date.now()),
        alarmSource: alarmLevel ? 'metroguard/fallback' : '',
        ambience: ambCurrent || '',
        lastSfx,
        chaos: chaosActive,
        items: items.length,
        voice: items[0] ? items[0].voice : '',
        engine: items[0] ? items[0].engine : '',
        contextState: ctx ? ctx.state : 'none',
      };
    },

    dispose() {
      stop();
      stopAlarm();
      stopSfxAlarm();
      stopChaos();
      if (ambFadeTimer) { clearInterval(ambFadeTimer); ambFadeTimer = null; }
      for (const el of ambCache.values()) {
        try { el.pause(); el.removeAttribute('src'); } catch (e) {}
      }
      ambCache.clear();
      for (const el of cache.values()) {
        try {
          el.pause();
          el.removeAttribute('src');
        } catch (e) {
          /* noop */
        }
      }
      cache.clear();
      queue = [];
      pendingReplay = null;
      if (ctx && typeof ctx.close === 'function') {
        try {
          ctx.close();
        } catch (e) {
          /* noop */
        }
      }
      ctx = null;
      master = null;
      alarmBus = null;
    },
  };

  return api;
}

export default createAudio;
