/**
 * js/story.js · 巴黎·共和国广场 演示时间轴播放器
 *
 * 契约：createTimeline(story, handlers) -> {
 *   start(), pause(), reset(), jumpTo(target), setSpeed(x),
 *   advance(dt), tick(), getState(), getSegments(), getBeats(),
 *   on(event, cb), off(event, cb), dispose()
 * }
 *
 * 设计约束：
 * - 不依赖 DOM；用 performance.now()/Date.now() 计时，可被测试注入 now()。
 * - 播放按真实 elapsed 推进（不是按帧计数），速度倍率只影响推进速率。
 * - beat.t 是「相对段首秒」，播放器统一换算成绝对秒 absT。
 * - 跳段/快进不补发跳过的 beat（演示需要"，避免刷屏），但会广播 segment 变化。
 * - 演示时钟：18:20:00 → 19:18:00，500 秒真实时间映射 58 分钟剧情时间（clockScale 6.96）。
 */

const DAY_START_RE = /^(\d{1,2}):(\d{2})(?::(\d{2}))?$/;

export function formatMMSS(sec) {
  const s = Math.max(0, Math.floor(Number(sec) || 0));
  const m = Math.floor(s / 60);
  return `${m}:${String(s % 60).padStart(2, '0')}`;
}

export function formatClock(storySeconds, meta = {}) {
  const scale = Number(meta.clockScale) || 6.96;
  const m = DAY_START_RE.exec(String(meta.clockStart || '18:20:00'));
  const base = m ? (+m[1]) * 3600 + (+m[2]) * 60 + (m[3] ? +m[3] : 0) : 18 * 3600 + 20 * 60;
  let total = base + Math.max(0, Number(storySeconds) || 0) * scale;
  total = total % 86400;
  const h = Math.floor(total / 3600);
  const mi = Math.floor((total % 3600) / 60);
  const se = Math.floor(total % 60);
  return `${String(h).padStart(2, '0')}:${String(mi).padStart(2, '0')}:${String(se).padStart(2, '0')}`;
}

export function formatClockShort(storySeconds, meta = {}) {
  return formatClock(storySeconds, meta).slice(0, 5);
}

function num(v, d) {
  const n = Number(v);
  return Number.isFinite(n) ? n : d;
}

function normalizeSegments(story) {
  const raw = Array.isArray(story?.segments) ? story.segments : [];
  let cursor = 0;
  return raw.map((seg, i) => {
    const duration = Math.max(1, num(seg.duration, 0));
    const start = Number.isFinite(Number(seg.start)) ? Number(seg.start) : cursor;
    cursor = start + duration;
    const beats = (Array.isArray(seg.beats) ? seg.beats : [])
      .map((b, bi) => ({
        ...b,
        beatIndex: bi,
        t: Math.max(0, num(b.t, 0)),
        absT: start + Math.max(0, num(b.t, 0)),
      }))
      .sort((a, b) => a.absT - b.absT || a.beatIndex - b.beatIndex);
    return { ...seg, start, duration, end: start + duration, index: i, beats };
  });
}

export function createTimeline(story, handlers = {}) {
  const meta = {
    clockStart: story?.meta?.clockStart || '18:20:00',
    clockScale: num(story?.meta?.clockScale, 6.96),
  };
  const segments = normalizeSegments(story);
  const beats = [];
  for (const seg of segments) {
    for (const b of seg.beats) {
      beats.push({ ...b, segmentId: seg.id, segmentName: seg.name, segmentIndex: seg.index });
    }
  }
  const total = segments.length ? segments[segments.length - 1].end : 0;

  let elapsed = 0;
  let playing = false;
  let ended = false;
  let speed = 1;
  let cursor = 0;
  let segIndex = -1;
  let lastNow = 0;
  let timer = null;
  let disposed = false;
  const listeners = new Map();

  function on(ev, cb) {
    if (typeof cb !== 'function') return () => {};
    if (!listeners.has(ev)) listeners.set(ev, new Set());
    listeners.get(ev).add(cb);
    return () => off(ev, cb);
  }
  function off(ev, cb) {
    const set = listeners.get(ev);
    if (set) set.delete(cb);
  }
  function emit(ev, payload) {
    const set = listeners.get(ev);
    if (set) for (const cb of [...set]) {
      try { cb(payload); } catch (err) { console.error('[story] listener error', ev, err); }
    }
    const fn = handlers[ev] || handlers['on' + ev.charAt(0).toUpperCase() + ev.slice(1)];
    if (typeof fn === 'function') {
      try { fn(payload); } catch (err) { console.error('[story] handler error', ev, err); }
    }
  }

  function nowMs() {
    if (typeof handlers.now === 'function') return handlers.now();
    if (typeof performance !== 'undefined' && typeof performance.now === 'function') return performance.now();
    return Date.now();
  }

  function segmentIndexAt(t) {
    for (let i = segments.length - 1; i >= 0; i--) {
      if (t >= segments[i].start - 1e-6) return i;
    }
    return segments.length ? 0 : -1;
  }

  function stateSnapshot() {
    const si = segmentIndexAt(elapsed);
    const seg = si >= 0 ? segments[si] : null;
    const local = seg ? Math.max(0, Math.min(seg.duration, elapsed - seg.start)) : 0;
    return {
      elapsed,
      duration: total,
      progress: total > 0 ? Math.min(1, elapsed / total) : 0,
      remaining: Math.max(0, total - elapsed),
      playing,
      ended,
      speed,
      segmentIndex: si,
      segment: seg ? publicSegment(seg) : null,
      segmentLocal: local,
      segmentProgress: seg && seg.duration ? local / seg.duration : 0,
      clock: formatClock(elapsed, meta),
      clockShort: formatClockShort(elapsed, meta),
      beatCursor: cursor,
      beatTotal: beats.length,
      nextBeatIn: beats[cursor] ? Math.max(0, beats[cursor].absT - elapsed) : null,
    };
  }

  function publicSegment(seg) {
    return {
      id: seg.id,
      index: seg.index,
      name: seg.name,
      phaseLabel: seg.phaseLabel,
      start: seg.start,
      duration: seg.duration,
      end: seg.end,
      crowd: seg.crowd,
      kpi: seg.kpi,
      clock: seg.clock,
      beatCount: seg.beats.length,
    };
  }

  function syncSegment(force) {
    const si = segmentIndexAt(elapsed);
    if (si !== segIndex || force) {
      const prev = segIndex >= 0 ? segments[segIndex] : null;
      segIndex = si;
      const seg = si >= 0 ? segments[si] : null;
      if (seg) emit('segment', { segment: publicSegment(seg), previous: prev ? publicSegment(prev) : null, state: stateSnapshot() });
    }
  }

  function fireBeats() {
    let guard = 0;
    while (cursor < beats.length && beats[cursor].absT <= elapsed + 1e-6 && guard++ < 200) {
      const beat = beats[cursor++];
      emit('beat', {
        ...beat,
        beat: { ...beat },
        segment: publicSegment(segments[beat.segmentIndex]),
        simClock: formatClock(beat.absT, meta),
        state: stateSnapshot(),
      });
    }
  }

  function advance(dt) {
    if (disposed || !playing) return stateSnapshot();
    const step = Math.max(0, Number(dt) || 0) * speed;
    if (step <= 0) return stateSnapshot();
    elapsed = Math.min(total, elapsed + step);
    syncSegment(false);
    fireBeats();
    emit('tick', stateSnapshot());
    if (elapsed >= total - 1e-6 && !ended) {
      ended = true;
      playing = false;
      stopLoop();
      emit('end', stateSnapshot());
    }
    return stateSnapshot();
  }

  function tick() {
    if (!playing) return stateSnapshot();
    const t = nowMs();
    const dt = Math.min(0.5, Math.max(0, (t - lastNow) / 1000));
    lastNow = t;
    return advance(dt);
  }

  function startLoop() {
    stopLoop();
    lastNow = nowMs();
    if (typeof handlers.raf === 'function') {
      timer = handlers.raf(tick);
    } else if (typeof requestAnimationFrame === 'function' && handlers.useRaf) {
      const loop = () => { if (!playing) return; tick(); timer = requestAnimationFrame(loop); };
      timer = requestAnimationFrame(loop);
    } else {
      timer = setInterval(tick, 50);
    }
  }

  function stopLoop() {
    if (timer == null) return;
    if (typeof handlers.cancelRaf === 'function') handlers.cancelRaf(timer);
    else if (typeof cancelAnimationFrame === 'function' && handlers.useRaf) cancelAnimationFrame(timer);
    else clearInterval(timer);
    timer = null;
  }

  function start() {
    if (disposed) return stateSnapshot();
    if (ended || elapsed >= total - 1e-6) reset();
    if (playing) return stateSnapshot();
    playing = true;
    ended = false;
    startLoop();
    syncSegment(true);
    emit('play', stateSnapshot());
    return stateSnapshot();
  }

  function pause() {
    if (!playing) return stateSnapshot();
    tick();
    playing = false;
    ended = elapsed >= total - 1e-6;
    stopLoop();
    emit('pause', stateSnapshot());
    return stateSnapshot();
  }

  function reset() {
    stopLoop();
    elapsed = 0;
    playing = false;
    ended = false;
    cursor = 0;
    segIndex = -1;
    emit('reset', stateSnapshot());
    syncSegment(true);
    fireBeats();
    emit('tick', stateSnapshot());
    return stateSnapshot();
  }

  function resolveTarget(target) {
    if (typeof target === 'number' && Number.isFinite(target)) {
      return Math.max(0, Math.min(total, target));
    }
    if (typeof target === 'string') {
      const seg = segments.find((s) => s.id === target || String(s.index + 1) === target);
      if (seg) return seg.start;
      const mmss = target.match(/^(\d{1,2}):(\d{2})$/);
      if (mmss) return Math.max(0, Math.min(total, (+mmss[1]) * 60 + (+mmss[2])));
      return null;
    }
    if (target && typeof target === 'object') {
      const seg = segments.find((s) => s.id === target.segment || s.id === target.segmentId);
      if (seg) {
        const t = num(target.t, num(target.beat, 0));
        return Math.max(0, Math.min(total, seg.start + t));
      }
      if (Number.isFinite(Number(target.seconds))) return Math.max(0, Math.min(total, Number(target.seconds)));
    }
    return null;
  }

  function jumpTo(target) {
    const at = resolveTarget(target);
    if (at == null) return null;
    stopLoop();
    const wasPlaying = playing;
    elapsed = at;
    ended = elapsed >= total - 1e-6;
    cursor = 0;
    while (cursor < beats.length && beats[cursor].absT <= elapsed + 1e-6) cursor++;
    segIndex = -1;
    emit('jump', { ...stateSnapshot(), target, wasPlaying });
    syncSegment(true);
    if (wasPlaying && !ended) { playing = true; startLoop(); }
    else playing = wasPlaying && !ended;
    emit('tick', stateSnapshot());
    return stateSnapshot();
  }

  function setSpeed(x) {
    const v = Number(x);
    if (!Number.isFinite(v) || v <= 0) return speed;
    speed = Math.max(0.1, Math.min(20, v));
    emit('speed', stateSnapshot());
    return speed;
  }

  function dispose() {
    disposed = true;
    playing = false;
    stopLoop();
    listeners.clear();
  }

  const api = {
    start, pause, reset, jumpTo, setSpeed, advance, tick,
    getState: stateSnapshot,
    getSegments: () => segments.map(publicSegment),
    getBeats: () => beats.map((b) => ({ ...b })),
    getCurrentSegment: () => (segIndex >= 0 ? publicSegment(segments[segIndex]) : null),
    formatClock: (t) => formatClock(t, meta),
    on, off, emit,
    dispose,
  };
  // 初始状态广播一次，供 UI 首屏渲染
  syncSegment(true);
  emit('tick', stateSnapshot());
  return api;
}

export default createTimeline;
