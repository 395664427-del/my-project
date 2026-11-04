/* ============================================================================
   观演台内核（可复用组件）：一个视频 + 一条时间轴 + 三个镜头
     · play  实时播放（AR HUD）
     · frame 逐帧分析（胶片条 + 当帧读数 + ±3s 逐帧曲线）
     · scan  扫描分析（L0 全景 + 窗口矩阵 + 梯级路径 + 对照窗 + 成本）
   数据全部来自**观影包**（contracts/player-package.schema.json）；本组件不判定、不插值、不估算。
   单一时间基准：S.t 是唯一时钟，其它视图（HUD/时间轴/读数/证据）都由它派生。

   与设计稿的对齐（design.md §8.1/§8.2）在此处落地为可运行实现；
   与设计稿的**三处刻意偏离**已在 design-web.md 记录并给出理由：
     ① 框的标签写「目标N · 方位+颜色+类别」而不是「P1 · …」（P1 是事件优先级，不是框的属性；平台无检测模型）
     ② 测量值一律像素（平台无单应/尺度标定，写 m/m·s⁻¹ 属于编造物理量）
     ③ 不画无身份含义的运动尾迹；L4 测量目标写「测量目标 A/B」并注明不代表事故当事人
   ========================================================================== */
import { t, registerDict } from "./i18n.js?v=20261028a";
import { fmtClock, fmtClockMs } from "./format.js";
import { esc, icon, notice, kv } from "./ui.js";

registerDict({
  zh: {
    "player.hero.hint": "AR HUD 只画契约里有的东西：实体框（已绑定描述）或 L4 测量目标、间隙线来自测量曲线、接触高亮来自接触时刻估计",
    "player.plate": "胶片条",
    "player.frame.stepKeys": "← / → 逐帧，Shift 加速十倍",
    "player.hud.toggle": "HUD",
    "player.track.measureTarget": "测量目标",
    "player.hud.measureLegend": "A/B = L4 用于测间隙的两个目标（自动选取，不代表事故当事人）；连线 = 两目标间隙",
    "player.hud.noBoxes": "本任务没有可绘制的目标框（L4 未产出轨迹）",
    "player.hud.legacyBoxes": "旧版 L4 轨迹未校准到原视频，重新分析后可显示目标框",
    "player.noEventShort": "无事件",
    "player.scan.noWindow": "本任务没有扫描窗（模型层未执行）",
    "player.scan.controlRow": "对照窗",
    "player.scan.latencyNote": "逐窗时延（未命中缓存的窗口）",
    "player.evidence.hint": "① 帧 ② 测量 ③ 模型原话——三元组缺一即只进「已知局限」",
    "player.frame.parseFailedShort": "解析失败",
    "player.stage.playError": "浏览器无法播放该媒体（编码或网络问题）",
  },
  en: {
    "player.hero.hint": "The AR HUD draws only what the contract provides: entity boxes (when bound to a description) or L4 measurement targets, the gap line from the measured curve, contact from the estimated contact moment",
    "player.plate": "Filmstrip",
    "player.frame.stepKeys": "← / → step one frame, Shift for ten",
    "player.hud.toggle": "HUD",
    "player.track.measureTarget": "Measurement target",
    "player.hud.measureLegend": "A/B = the two targets L4 used to measure the gap (auto-selected; not an identification of the parties); line = their gap",
    "player.hud.noBoxes": "No drawable target boxes (L4 produced no tracks)",
    "player.hud.legacyBoxes": "Legacy L4 tracks are not aligned to the source video; re-run analysis to show boxes",
    "player.noEventShort": "No event",
    "player.scan.noWindow": "No scan windows in this artifact (model layers not executed)",
    "player.scan.controlRow": "Control windows",
    "player.scan.latencyNote": "Per-window latency (non-cached windows)",
    "player.evidence.hint": "① frames ② measurement ③ model quotes — miss one and it only lands under Known Limitations",
    "player.frame.parseFailedShort": "parse failure",
    "player.stage.playError": "The browser cannot play this media (codec or network)",
  },
});

/* ------------------------------------------------------------------ 工具 */
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const FPS = (pkg) => pkg.video.fps;
const DUR = (pkg) => pkg.video.duration_s;
const frameNo = (pkg, tt) => Math.round(tt * FPS(pkg));

function medMad(values) {
  const v = (values || []).filter((x) => isFinite(x));
  if (!v.length) return { med: 0, mad: 1 };
  const sorted = [...v].sort((a, b) => a - b);
  const med = sorted[Math.floor(sorted.length / 2)];
  const dev = sorted.map((x) => Math.abs(x - med)).sort((a, b) => a - b);
  return { med, mad: Math.max(1e-6, 1.4826 * dev[Math.floor(dev.length / 2)]) };
}

/** 可绘制的框轨迹：事件实体框优先；实体没绑定框时，用同事件的 L4 测量轨迹补位。
 *
 * L4 轨迹的 role 是「目标1 / 目标2」这类中性标签，模型给出的实体描述通常不会同名。
 * 这里**不猜**谁是谁：框照画，但标签只写 T1/T2 + 「L4 轨迹」，实体归属仍以文字证据为准。
 */
function annotationTracks(pkg) {
  const out = [];
  const measurements = pkg.measurements || [];
  // 旧产物没有 annotation_space：事件实体框是 640px 小模型工作帧坐标，需换算回源视频
  const legacyEntityScale = pkg.annotation_space === "source"
    ? 1 : (Number(pkg.video?.width) || 640) / 640;
  for (const e of pkg.events || []) {
    const bound = [];
    for (const ent of e.entities || []) {
      const raw = ent.bbox_track || [];
      const rows = legacyEntityScale === 1 ? raw : raw.map(([t, x, y, w, h]) => [
        t, x * legacyEntityScale, y * legacyEntityScale,
        w * legacyEntityScale, h * legacyEntityScale,
      ]);
      if (rows.length) {
        bound.push({ ev: e, role: ent.role, desc: ent.desc || "", rows, source: "entity" });
      }
    }
    if (bound.length) { out.push(...bound); continue; }
    for (const m of measurements) {
      const linked = m.event_id
        ? m.event_id === e.event_id
        : Math.abs(Number(m.t_start) - e.t_start) <= 0.2 && Math.abs(Number(m.t_end) - e.t_end) <= 0.2;
      if (!linked) continue;
      for (const bt of m.box_tracks || []) {
        // 旧产物的框轨迹是测量工作帧坐标，直接叠加会画到错误位置；宁可不出框
        if (bt.space !== "source") continue;
        const fps = Number(bt.fps) > 0 ? Number(bt.fps) : 1;
        const t0 = Number(bt.t0_s) || 0;
        const rows = (bt.boxes || []).map((box, i) => [t0 + i / fps, ...box]);
        if (rows.length) {
          out.push({
            ev: e, role: bt.role || "", desc: "", rows, source: "measurement",
            track_id: bt.track_id ?? null,
            class_name: bt.class || bt.class_name || "",
            detector: bt.source === "detector",
          });
        }
      }
    }
  }
  return out;
}

/** 某条轨迹在 t 时刻的最近一行；轨道之外不画（不插值、不外推） */
function boxesAt(tracks, tt) {
  const out = [];
  for (const tr of tracks) {
    const rows = tr.rows;
    if (!rows.length) continue;
    const spacing = rows.length > 1 ? (rows[rows.length - 1][0] - rows[0][0]) / (rows.length - 1) : 0.04;
    let best = null, bd = 1e9;
    for (const r of rows) { const d = Math.abs(r[0] - tt); if (d < bd) { bd = d; best = r; } }
    if (!best || bd > Math.max(0.06, spacing * 1.5)) continue;
    out.push({ ...tr, box: best });
  }
  return out;
}

function targetLetter(index) {
  return index >= 0 && index < 26 ? String.fromCharCode(65 + index) : String(index + 1);
}

function boxLabel(tr, lang) {
  if (tr.source === "measurement") {
    // 008 感知轨迹：显示类别与 track ID；旧模板轨迹仍只显示 A/B。
    if (tr.detector && (tr.class_name || tr.track_id)) {
      const cls = tr.class_name ? String(tr.class_name).replace(/_/g, " ") : t("player.track.measureTarget", lang);
      return `${cls}${tr.track_id ? ` #${tr.track_id}` : ""}`;
    }
    const m = /(\d+)/.exec(tr.role || "");
    const letter = m ? targetLetter(Number(m[1]) - 1) : "";
    return `${t("player.track.measureTarget", lang)}${letter ? ` ${letter}` : ""}`;
  }
  return tr.desc ? `${tr.role} · ${tr.desc}` : tr.role;
}

/** 间隙值：优先取测量的间隙曲线（idx 由测量帧率换算） */
function gapAt(pkg, eventId, tt) {
  const m = (pkg.measurements || []).find((x) => x.event_id === eventId && x.gap_series);
  if (!m) return null;
  const s = m.gap_series;
  if (s.values && s.values.length) {
    const i = Math.round((tt - s.t_start_s) / s.t_step_s);
    return i >= 0 && i < s.values.length ? s.values[i] : null;
  }
  if (s.envelope) {
    const i = Math.floor((tt - s.t_start_s) / s.envelope.bucket_s);
    return i >= 0 && i < s.envelope.max.length ? s.envelope.max[i] : null;
  }
  return null;
}

/* ============================================================== 组件入口 */
export function createPlayer(host, { pkg, videoUrl = "", framesBase = "", lang = "zh", onTime = null, initialTime = 0 }) {
  const S = { t: clamp(initialTime, 0, DUR(pkg)), lens: "play", hud: true, selCand: null, playing: false, seekTarget: null, videoOk: !!videoUrl, ready: false };
  const hasVideo = !!videoUrl;
  const spikes = pkg.spikes || [];
  const events = pkg.events || [];
  const windows = pkg.windows || [];
  const candidates = pkg.candidates || [];
  const tracks = annotationTracks(pkg);
  const hasLegacyTracks = (pkg.measurements || []).some((m) =>
    (m.box_tracks || []).some((bt) => bt.space !== "source"));

  host.innerHTML = `
    <div class="card hero" id="ply-hero">
      <div class="bd" style="padding:14px 16px 16px;">
        <div class="row" style="gap:10px;margin-bottom:8px;">
          <div class="section-title">${esc(t("player.lens.hint", lang))}</div>
          <div class="spacer"></div>
          <div class="hint" id="ply-clock">—</div>
        </div>
        <div class="stage ${hasVideo ? "" : "idle"}" id="ply-stage">
          ${hasVideo ? `<video id="ply-video" preload="metadata" playsinline></video>
          <video id="ply-grab" preload="auto" muted playsinline
                 style="position:absolute;width:1px;height:1px;opacity:0;left:-10px;top:-10px;"></video>` : ""}
          <div class="hud" id="ply-hud"></div>
          <div class="lens-tabs" id="ply-lens"></div>
        </div>
        <div class="transport" style="margin-top:12px;">
          <button class="btn icon" data-act="prevSpike" title="${esc(t("player.transport.prevSpike", lang))}">${icon("prev", { size: 15 })}</button>
          <button class="btn icon" data-act="prevEvent" title="${esc(t("player.transport.prevEvent", lang))}">${icon("history", { size: 15 })}</button>
          <button class="btn sm" data-act="stepBack">${icon("chevL", { size: 14 })}</button>
          <button class="btn primary" data-act="play" style="min-width:96px;">${icon("play", { size: 15 })}<span id="ply-playtext">${esc(t("player.transport.play", lang))}</span></button>
          <button class="btn sm" data-act="stepFwd">${icon("chevR", { size: 14 })}</button>
          <button class="btn icon" data-act="nextSpike" title="${esc(t("player.transport.nextSpike", lang))}">${icon("next", { size: 15 })}</button>
          <div class="spacer"></div>
          <label class="row hint" style="gap:6px;margin:0;">${esc(t("player.transport.speed", lang))}
            <input type="range" id="ply-speed" min="0.25" max="2" step="0.25" value="1" style="width:96px;">
            <span class="mono" id="ply-speedv">1.00×</span></label>
          <button class="btn sm" data-act="hud" id="ply-hudbtn">${esc(t("player.transport.hudOn", lang))}</button>
        </div>
        <div class="row" style="gap:10px;margin-top:12px;">
          <div class="tc mono" id="ply-tc">00:00.00</div>
          <div class="hint" id="ply-frame">—</div>
          <div class="spacer"></div>
          <div class="hint">${esc(t("player.transport.timeBase", lang))}</div>
        </div>
        <div style="margin-top:10px;">
          <div class="tl" id="ply-tl"><canvas id="ply-tlcanvas"></canvas></div>
          <div class="legend" id="ply-legend"></div>
        </div>
      </div>
    </div>

    <div class="card panel" id="ply-panel-frame"><div class="hd"><h3>${esc(t("player.frame.title", lang))}</h3>
      <span class="hint">${esc(t("player.frame.stepKeys", lang))}</span></div>
      <div class="bd">
        <div class="filmstrip" id="ply-strip"></div>
        <div class="g2" style="gap:16px;margin-top:14px;">
          <div><div class="hint" style="margin-bottom:6px;">${esc(t("player.frame.readout", lang))}</div>
            <div id="ply-readout"></div></div>
          <div><div class="hint" style="margin-bottom:6px;">${esc(t("player.frame.zoom", lang))}</div>
            <canvas class="curve" id="ply-zoom" style="height:132px;"></canvas>
            <div class="hint" id="ply-zoomnote" style="margin-top:6px;"></div></div>
        </div>
      </div>
    </div>

    <div class="card panel" id="ply-panel-scan"><div class="hd"><h3>${esc(t("player.scan.title", lang))}</h3>
      <span class="hint">${esc(t("player.scan.hint", lang))}</span></div>
      <div class="bd" id="ply-scan"></div>
    </div>`;

  const $ = (sel) => host.querySelector(sel);
  const $$ = (sel) => Array.from(host.querySelectorAll(sel));
  const v = $("#ply-video"), grab = $("#ply-grab");

  /* ---------------------------------------------------------------- 时钟 */
  function seek(tt) {
    S.t = clamp(tt, 0, DUR(pkg));
    if (v && v.readyState >= 1) {
      S.seekTarget = S.t;
      try { v.currentTime = S.t; } catch { S.seekTarget = null; }
    }
    paint();
    if (onTime) onTime(S.t);
  }
  function stepFrames(n) {
    if (v && !v.paused) v.pause();
    seek((frameNo(pkg, S.t) + n + 0.5) / FPS(pkg));
  }
  function togglePlay() {
    if (!v) return;
    if (v.paused) v.play().catch(() => { if (S.videoOk) { S.videoOk = false; refreshNotice(); } });
    else v.pause();
  }

  /* ------------------------------------------------------------------ HUD */
  function renderHud() {
    const el = $("#ply-hud");
    if (!S.hud) { el.innerHTML = ""; return; }
    const stage = $("#ply-stage").getBoundingClientRect();
    const vw = (v && v.videoWidth) || pkg.video.width;
    const vh = (v && v.videoHeight) || pkg.video.height;
    const scale = Math.min(stage.width / vw, stage.height / vh);
    const dw = vw * scale, dh = vh * scale;
    const ox = (stage.width - dw) / 2, oy = (stage.height - dh) / 2;
    const P = (x, y) => [ox + x * scale, oy + y * scale];
    const items = boxesAt(tracks, S.t);
    let html = "";
    items.forEach((it, i) => {
      const [x, y, w, h] = it.box.slice(1);
      const [X, Y] = P(x, y), [X2, Y2] = P(x + w, y + h);
      const cls = i % 2 === 0 ? "a" : "b";
      html += `<div class="box ${cls}" style="left:${X}px;top:${Y}px;width:${X2 - X}px;height:${Y2 - Y}px;"></div>`;
      html += `<div class="tag" style="left:${X}px;top:${Y}px;">${esc(boxLabel(it, lang))}</div>`;
    });
    // 测量目标没有绑定到事件当事人时，把“这些框是什么”写在面板里，
    // 避免 T1/T2 之类的编号被误读成事件或责任方。
    const hasMeasurement = items.some((it) => it.source === "measurement");
    // 间隙线（同一事件的两个目标之间）
    const byEv = {};
    items.forEach((it) => { (byEv[it.ev.event_id] = byEv[it.ev.event_id] || []).push(it); });
    for (const [id, arr] of Object.entries(byEv)) {
      if (arr.length < 2) continue;
      const a = arr[0].box, b = arr[1].box;
      const [x1, y1] = P(a[1] + a[3] / 2, a[2] + a[4] / 2);
      const [x2, y2] = P(b[1] + b[3] / 2, b[2] + b[4] / 2);
      const len = Math.hypot(x2 - x1, y2 - y1);
      const ang = (Math.atan2(y2 - y1, x2 - x1) * 180) / Math.PI;
      const gap = gapAt(pkg, id, S.t);
      html += `<div class="gap" style="left:${x1}px;top:${y1}px;width:${len}px;transform:rotate(${ang}deg);transform-origin:0 0;">
        ${gap != null ? `<span class="v">gap ${gap.toFixed(1)}px</span>` : ""}</div>`;
      const ev = arr[0].ev;
      if (ev.t_contact_est != null && Math.abs(S.t - ev.t_contact_est) <= 0.4) {
        const [cx, cy] = P((a[1] + b[1]) / 2 + 60, (a[2] + b[2]) / 2 + 60);
        html += `<div class="contact" style="left:${cx - 45}px;top:${cy - 45}px;width:90px;height:90px;"></div>`;
      }
    }

    // HUD 全部收进左下角一块窄面板：只保留时刻/帧、场景、事件与状态。
    // 之前 time/entities/measurement legend 分散在四角，长文本会把画面左下半遮住。
    const cur = items[0];
    const scene = `${pkg.scenario_pack || ""} · ${pkg.video.width}×${pkg.video.height}`
      + (pkg.video.below_720p ? " · 低于 720p" : "");
    const meta = `t=${fmtClockMs(S.t)}  frame ${frameNo(pkg, S.t)} / ${pkg.video.n_frames}`;
    let panel = `<div class="hud-panel">
      <div class="hud-row"><span class="hud-meta">${esc(meta)}</span><span class="hud-meta">@${esc(String(FPS(pkg)))}fps</span></div>
      <div class="hud-row"><span class="hud-meta hud-scene">${esc(scene)}</span></div>`;
    if (cur) {
      const name = lang === "zh" ? cur.ev.name_zh : cur.ev.name_en;
      const state = cur.ev.state === "suspected" ? t("ev.state.suspected", lang) : t("ev.state.confirmed", lang);
      const entities = (cur.ev.entities || []).map((e) => `${e.role} ${e.desc}`).join(" · ");
      panel += `<div class="hud-row">
        <span class="hud-event">${esc(name)}</span>
        ${cur.ev.reached_level ? `<span class="hud-meta">${esc(cur.ev.reached_level)}</span>` : ""}
        <span class="hud-state ${cur.ev.state === "suspected" ? "susp" : "conf"}">${esc(state)}</span>
      </div>`;
      if (entities) {
        panel += `<div class="hud-entities" title="${esc(entities)}">${esc(entities)}</div>`;
      }
    } else {
      panel += `<div class="hud-row"><span class="hud-event">${esc(t("player.noEvent", lang))}</span></div>`;
    }
    if (hasMeasurement) {
      panel += `<div class="hud-entities" title="${esc(t("player.hud.measureLegend", lang))}">${esc(t("player.hud.measureLegend", lang))}</div>`;
    }
    if (!tracks.length) {
      panel += `<div class="hud-entities">${esc(t(hasLegacyTracks ? "player.hud.legacyBoxes" : "player.hud.noBoxes", lang))}</div>`;
    }
    panel += `</div>`;
    html += panel;
    el.innerHTML = html;
  }

  /* --------------------------------------------------------------- 时间轴 */
  const BANDS = [
    { key: "l0", y: 10, h: 46 },
    { key: "scan", y: 64, h: 26 },
    { key: "cand", y: 98, h: 26 },
    { key: "ev", y: 132, h: 30 },
  ];
  function drawTimeline() {
    const cv = $("#ply-tlcanvas");
    const dpr = window.devicePixelRatio || 1;
    const w = cv.clientWidth, h = cv.clientHeight;
    cv.width = w * dpr; cv.height = h * dpr;
    const g = cv.getContext("2d");
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.clearRect(0, 0, w, h);
    const X = (tt) => 10 + (tt / DUR(pkg)) * (w - 20);
    const band = (k) => BANDS.find((b) => b.key === k);
    g.font = "10px ui-monospace,Menlo,monospace";

    // ① L0
    const sig = (pkg.signals || []).find((s) => s.name === "frame_diff");
    const b0 = band("l0"), y0 = b0.y + 12, hh = b0.h - 14;
    g.fillStyle = "#FBFCFE"; g.fillRect(10, y0, w - 20, hh);
    if (sig) {
      const vals = sig.values && sig.values.length ? sig.values : (sig.envelope ? sig.envelope.max : []);
      const mx = Math.max(1, ...vals);
      const px = (i, n) => 10 + (i / Math.max(1, n - 1)) * (w - 20);
      if (sig.values && sig.values.length) {
        g.beginPath(); g.moveTo(px(0, vals.length), y0 + hh);
        vals.forEach((val, i) => g.lineTo(px(i, vals.length), y0 + hh - (val / mx) * hh));
        g.lineTo(px(vals.length - 1, vals.length), y0 + hh); g.closePath();
        g.fillStyle = "rgba(10,89,247,.13)"; g.fill();
        g.beginPath();
        vals.forEach((val, i) => { const a = px(i, vals.length), b = y0 + hh - (val / mx) * hh; i ? g.lineTo(a, b) : g.moveTo(a, b); });
        g.strokeStyle = "var(--brand)".startsWith("var") ? "#0A59F7" : "var(--brand)";
        g.strokeStyle = "#0A59F7"; g.lineWidth = 1; g.stroke();
      } else if (sig.envelope) {
        const n = sig.envelope.max.length;
        g.fillStyle = "rgba(10,89,247,.2)";
        for (let i = 0; i < n; i++) {
          const x1 = px(i, n), x2 = px(i + 1, n);
          const yA = y0 + hh - (sig.envelope.max[i] / mx) * hh;
          const yB = y0 + hh - (sig.envelope.min[i] / mx) * hh;
          g.fillRect(x1, yA, Math.max(1, x2 - x1), Math.max(1, yB - yA));
        }
      }
      const { med } = medMad(vals);
      const yy = y0 + hh - (med / mx) * hh;
      g.strokeStyle = "#C7CDD8"; g.setLineDash([3, 3]);
      g.beginPath(); g.moveTo(10, yy); g.lineTo(w - 10, yy); g.stroke(); g.setLineDash([]);
    }
    spikes.forEach((s) => {
      const x = X(s.t_s);
      g.strokeStyle = "#0A59F7"; g.lineWidth = 1;
      g.beginPath(); g.moveTo(x, y0 + hh); g.lineTo(x, y0 + hh - 7); g.stroke();
      g.beginPath(); g.moveTo(x - 3, y0 + hh - 7); g.lineTo(x + 3, y0 + hh - 7); g.lineTo(x, y0 + hh - 1);
      g.closePath(); g.fillStyle = "#0A59F7"; g.fill();
    });

    // ② 扫描窗（含对照窗细条与解析失败斜纹）
    const b1 = band("scan");
    g.fillStyle = "#F6F7FA"; g.fillRect(10, b1.y + 2, w - 20, b1.h - 6);
    windows.forEach((win) => {
      const x1 = X(win.t_start), x2 = X(win.t_end);
      if (win.control_role) {
        g.fillStyle = "rgba(46,211,160,.35)";
        g.fillRect(x1, b1.y + b1.h - 9, Math.max(1, x2 - x1), 5);
        return;
      }
      if (win.parse_failed) {
        g.fillStyle = "#FFF1D8"; g.fillRect(x1, b1.y + 2, Math.max(1, x2 - x1), b1.h - 6);
        g.strokeStyle = "#FF9900"; g.setLineDash([2, 2]);
        g.strokeRect(x1 + .5, b1.y + 2.5, Math.max(1, x2 - x1 - 1), b1.h - 7); g.setLineDash([]);
        return;
      }
      g.fillStyle = win.verdict === true ? "rgba(10,89,247,.72)" : "#EDEFF4";
      g.fillRect(x1 + .5, b1.y + 2, Math.max(1, x2 - x1 - 1), b1.h - 6);
    });

    // ③ 候选（含档位与决策）
    const b2 = band("cand");
    candidates.forEach((c) => {
      const x1 = X(c.t_start), x2 = X(c.t_end);
      const col = c.decision === "escalate" ? "#0A59F7" : c.decision === "near_miss" ? "#FF9900" : "#98A2B3";
      g.fillStyle = c.decision === "reject" ? "#F1F3F7" : (c.decision === "escalate" ? "rgba(10,89,247,.14)" : "rgba(255,153,0,.14)");
      g.fillRect(x1, b2.y + 2, Math.max(1, x2 - x1), b2.h - 6);
      g.strokeStyle = col; g.lineWidth = 1;
      g.strokeRect(x1 + .5, b2.y + 2.5, Math.max(1, x2 - x1 - 1), b2.h - 7);
      g.fillStyle = col; g.font = "9.5px ui-monospace,Menlo,monospace"; g.textAlign = "left";
      // 标签**必须夹在可见区内**：窗口从时间原点之前开始（或极端缩放下极窄）时，
      // 直接按 x1+3 写字会被画布左边缘切掉首字符——"reject" 变成 "eject"，
      // 看起来像界面坏了（实测截图里就是这个）。窄到放不下就干脆不写。
      const label = c.decision === "reject" ? "reject" : (c.target_level || "");
      const lx = Math.max(3, x1 + 3);
      if (label && g.measureText(label).width + 4 <= w - lx) {
        g.fillText(label, lx, b2.y + b2.h - 11);
      }
      if (S.selCand === c) { g.strokeStyle = "#0A59F7"; g.lineWidth = 2; g.strokeRect(x1 - 1.5, b2.y + .5, Math.max(1, x2 - x1 + 2), b2.h - 5); }
    });

    // ④ 事件（实线=已确认 / 虚线=待测量；红=事件级 / 橙=险情级）
    const b3 = band("ev");
    events.forEach((e) => {
      const x1 = X(e.t_start), x2 = X(e.t_end);
      const col = e.label === "near_miss" ? "#FF9900" : "#FF6E76";
      g.fillStyle = e.label === "near_miss" ? "rgba(255,153,0,.14)" : "rgba(255,110,118,.14)";
      g.fillRect(x1, b3.y + 2, Math.max(1, x2 - x1), b3.h - 6);
      g.strokeStyle = col; g.lineWidth = 1.4;
      g.setLineDash(e.state === "suspected" ? [4, 3] : []);
      g.strokeRect(x1 + .5, b3.y + 2.5, Math.max(1, x2 - x1 - 1), b3.h - 7);
      g.setLineDash([]);
      if (e.t_contact_est != null) {
        const xc = X(e.t_contact_est);
        g.strokeStyle = "#C63A44"; g.lineWidth = 1.4;
        g.beginPath(); g.moveTo(xc, b3.y + 3); g.lineTo(xc, b3.y + b3.h - 5); g.stroke();
        g.fillStyle = "#C63A44";
        g.beginPath(); g.moveTo(xc - 4, b3.y + b3.h); g.lineTo(xc + 4, b3.y + b3.h); g.lineTo(xc, b3.y + b3.h - 6);
        g.closePath(); g.fill();
      }
      g.fillStyle = col; g.font = "9.5px ui-monospace,Menlo,monospace"; g.textAlign = "left";
      g.fillText(esc((lang === "zh" ? e.name_zh : e.name_en) || "").slice(0, 8), x1 + 3, b3.y + 11);
    });

    // 播放头 + 刻度
    const xp = X(S.t);
    g.strokeStyle = "#191919"; g.lineWidth = 1.4;
    g.beginPath(); g.moveTo(xp, 4); g.lineTo(xp, 170); g.stroke();
    g.fillStyle = "#191919";
    g.beginPath(); g.moveTo(xp - 4, 4); g.lineTo(xp + 4, 4); g.lineTo(xp, 10); g.closePath(); g.fill();
    const nLabels = Math.max(2, Math.floor((w - 20) / 56));
    const raw = DUR(pkg) / nLabels;
    const stepS = [1, 2, 5, 10, 15, 30, 60, 120, 300].find((x) => x >= raw) || 600;
    g.font = "9.5px ui-monospace,Menlo,monospace"; g.fillStyle = "#98A2B3"; g.textAlign = "center";
    for (let tt = 0; tt <= DUR(pkg); tt += stepS) g.fillText(fmtClock(tt), clamp(X(tt), 20, w - 20), 182);
  }

  /* ---------------------------------------------------------------- 图例 */
  function renderLegend() {
    const items = [
      ["rgba(10,89,247,.75)", t("player.legend.hit", lang)],
      ["#EDEFF4", t("player.legend.miss", lang)],
      ["repeating-linear-gradient(45deg,#FFF6E8,#FFF6E8 3px,#FFE7C2 3px,#FFE7C2 6px)", t("player.legend.pf", lang)],
      ["rgba(46,211,160,.35)", t("player.legend.ctl", lang)],
      ["rgba(255,110,118,.2)", t("player.legend.ev", lang)],
      ["rgba(255,153,0,.2)", t("player.legend.nm", lang)],
    ];
    $("#ply-legend").innerHTML = items.map(([bg, label]) =>
      `<span><i style="background:${bg};border:1px solid var(--line-2)"></i>${esc(label)}</span>`).join("")
      + `<span class="hint">${esc(t("player.legend.spike", lang))}</span>`
      + `<span class="hint">${esc(t("player.legend.contact", lang))}</span>`
      + `<span class="hint">${esc(t("player.legend.keys", lang))}</span>`;
  }

  /* ------------------------------------------------------------ 逐帧面板 */
  const thumbs = [];
  async function renderFramePanel() {
    const sig = (pkg.signals || []).find((s) => s.name === "frame_diff");
    const f = frameNo(pkg, S.t);
    const strip = $("#ply-strip");
    if (!thumbs.length) {
      strip.innerHTML = "";
      for (let k = -4; k <= 4; k++) {
        const el = document.createElement("div");
        el.className = "thumb";
        el.innerHTML = `<canvas width="128" height="72"></canvas><span class="lbl"></span><span class="mk hidden"></span>`;
        strip.appendChild(el);
        thumbs.push(el);
      }
    }
    thumbs.forEach((el, i) => {
      const off = i - 4;
      const fi = clamp(f + off, 0, pkg.video.n_frames - 1);
      el.classList.toggle("cur", off === 0);
      el.querySelector(".lbl").textContent = `${fi} · ${(fi / FPS(pkg)).toFixed(2)}s`;
      const mk = el.querySelector(".mk");
      const isSpike = spikes.some((s) => Math.abs(s.frame_index - fi) <= 0);
      const kept = (pkg.kept_frames?.indices || []).includes(fi);
      mk.className = "mk" + (isSpike || kept ? "" : " hidden");
      mk.style.background = isSpike ? "var(--brand)" : "var(--ok)";
      if (hasVideo && S.videoOk) drawThumb(el.querySelector("canvas"), fi);
    });

    const { med, mad } = medMad(sig?.values);
    const idx = sig && sig.values ? clamp(Math.round((S.t - sig.t_start_s) / sig.t_step_s), 0, sig.values.length - 1) : -1;
    const val = idx >= 0 ? sig.values[idx] : null;
    const z = val != null ? (val - med) / mad : null;
    const win = windows.find((w) => !w.control_role && S.t >= w.t_start && S.t < w.t_end);
    const cand = candidates.find((c) => S.t >= c.t_start && S.t < c.t_end);
    const kept = (pkg.kept_frames?.indices || []).includes(f);
    const items = boxesAt(tracks, S.t);
    const rows = [
      [t("player.frame.index", lang), `${f} / ${pkg.video.n_frames}`],
      [t("player.frame.absT", lang), `<span class="mono">${fmtClockMs(S.t)}</span>（= ${f} / ${FPS(pkg)} fps）`],
      [t("player.frame.diff", lang), val != null ? `<span class="mono">${val.toFixed(3)}</span>` : "—"],
      [t("player.frame.z", lang), z != null ? `<span class="mono">${z >= 0 ? "+" : ""}${z.toFixed(2)} σ</span>` : "—"],
      [t("player.frame.kept", lang), kept
        ? `<span style="color:var(--ok-ink)">${esc(t("player.frame.inKept", lang))}</span>`
        : `<span style="color:var(--faint)">${esc(t("player.frame.notKept", lang))}</span>`],
    ];
    if (win) {
      const vd = win.parse_failed ? `<span style="color:var(--warn-ink)">${esc(t("player.frame.parseFailed", lang))}</span>`
        : win.verdict === true ? esc(t("player.frame.verdictHit", lang))
          : win.verdict === false ? esc(t("player.frame.verdictMiss", lang)) : esc(t("player.frame.verdictNone", lang));
      rows.push([t("player.frame.window", lang),
        `${fmtClock(win.t_start)}–${fmtClock(win.t_end)} · ${vd}${win.from_cache ? " " + t("player.frame.cache", lang) : ""}
         <div class="hint" style="margin-top:4px;">${esc((win.text || "").slice(0, 70))}</div>`]);
    } else rows.push([t("player.frame.window", lang), esc(t("player.frame.noWindow", lang))]);
    rows.push([t("player.frame.cand", lang), cand
      ? `${fmtClock(cand.t_start)}–${fmtClock(cand.t_end)} · ${esc(cand.decision || "")} · ${esc(cand.target_level || "")}`
      : esc(t("player.frame.noCand", lang))]);
    rows.push([t("player.frame.boxes", lang), items.length
      ? items.map((it) => `<span class="mono">${esc(boxLabel(it, lang))} [${it.box.slice(1).map((x) => x.toFixed(0)).join(",")}]</span>`).join("<br>")
      : esc(t("player.frame.noBoxes", lang))]);
    $("#ply-readout").innerHTML = kv(rows);
    drawZoom(sig);
    $("#ply-zoomnote").textContent = sig?.downsampled
      ? t("player.frame.noteDs", lang, { b: (sig.envelope?.bucket_s || 0).toFixed(2) })
      : t("player.frame.note", lang);
  }

  let grabBusy = Promise.resolve();
  let grabGen = 0;
  function drawThumb(cv, fi) {
    const gen = ++grabGen;
    grabBusy = grabBusy.then(async () => {
      if (gen !== grabGen - 8 && gen < grabGen - 8) return; // 只画最新一批
      if (gen !== grabGen) return;
      try {
        if (grab.readyState < 1) await new Promise((r) => { grab.addEventListener("loadedmetadata", r, { once: true }); setTimeout(r, 800); });
        grab.currentTime = (fi + 0.5) / FPS(pkg);
        await new Promise((r) => { grab.addEventListener("seeked", r, { once: true }); setTimeout(r, 500); });
        const g = cv.getContext("2d");
        g.drawImage(grab, 0, 0, cv.width, cv.height);
        g.fillStyle = "rgba(0,0,0,.35)"; g.fillRect(0, 0, cv.width, 12);
      } catch { /* 取帧失败就不画，不伪造画面 */ }
    });
    return grabBusy;
  }

  function drawZoom(sig) {
    const cv = $("#ply-zoom");
    const w = cv.clientWidth, h = cv.clientHeight, dpr = window.devicePixelRatio || 1;
    cv.width = w * dpr; cv.height = h * dpr;
    const g = cv.getContext("2d");
    g.setTransform(dpr, 0, 0, dpr, 0, 0);
    g.clearRect(0, 0, w, h);
    g.strokeStyle = "var(--grid)";
    for (let k = 0; k <= 6; k++) { const y = 8 + k * (h - 20) / 6; g.beginPath(); g.moveTo(0, y); g.lineTo(w, y); g.stroke(); }
    if (!sig || !sig.values || !sig.values.length) return;
    const a = S.t - 3, b = S.t + 3;
    const i0 = Math.max(0, Math.floor((a - sig.t_start_s) / sig.t_step_s));
    const i1 = Math.min(sig.values.length - 1, Math.ceil((b - sig.t_start_s) / sig.t_step_s));
    const seg = [];
    let mx = 1;
    for (let i = i0; i <= i1; i++) { const tt = sig.t_start_s + i * sig.t_step_s; seg.push([tt, sig.values[i]]); mx = Math.max(mx, sig.values[i]); }
    const X = (tt) => ((tt - a) / (b - a)) * w;
    const Y = (val) => 8 + (1 - val / mx) * (h - 20);
    g.beginPath();
    seg.forEach(([tt, val], i) => { i ? g.lineTo(X(tt), Y(val)) : g.moveTo(X(tt), Y(val)); });
    g.strokeStyle = "#0A59F7"; g.lineWidth = 1.4; g.stroke();
    spikes.forEach((s) => {
      if (s.t_s < a || s.t_s > b) return;
      g.fillStyle = "#0A59F7";
      g.beginPath(); g.arc(X(s.t_s), h - 10, 3, 0, Math.PI * 2); g.fill();
      g.font = "9.5px ui-monospace,Menlo,monospace";
      g.fillText(`▲ z=${s.strength.toFixed(1)}`, X(s.t_s) + 4, 16);
    });
    g.strokeStyle = "#191919";
    g.beginPath(); g.moveTo(X(S.t), 0); g.lineTo(X(S.t), h); g.stroke();
    g.fillStyle = "var(--faint)";
    g.font = "10px ui-monospace,Menlo,monospace";
    g.fillText(fmtClock(a), 2, h - 3);
    g.fillText(fmtClock(b), w - 46, h - 3);
  }

  /* ------------------------------------------------------------ 扫描面板 */
  function renderScanPanel() {
    const sig = (pkg.signals || []).find((s) => s.name === "frame_diff");
    const vals = sig ? (sig.values?.length ? sig.values : (sig.envelope?.max || [])) : [];
    const mx = Math.max(1, ...vals);
    const path = vals.map((val, i) => `${i ? "L" : "M"}${(i / Math.max(1, vals.length - 1) * 300).toFixed(2)} ${(64 - (val / mx) * 56).toFixed(2)}`).join(" ");
    const spikeLines = spikes.map((s) => {
      const i = sig?.values?.length ? Math.round((s.t_s - sig.t_start_s) / sig.t_step_s)
        : Math.round((s.t_s - (sig?.t_start_s || 0)) / (sig?.envelope?.bucket_s || 1));
      const x = (i / Math.max(1, vals.length - 1)) * 300;
      return `<line x1="${x.toFixed(2)}" y1="6" x2="${x.toFixed(2)}" y2="64" stroke="rgba(10,89,247,.35)" stroke-width="1"/>`;
    }).join("");

    const nHit = windows.filter((w) => !w.control_role && w.verdict === true).length;
    const nMiss = windows.filter((w) => !w.control_role && w.verdict === false).length;
    const nPf = windows.filter((w) => w.parse_failed).length;
    const nC = windows.filter((w) => w.from_cache).length;
    const l0 = pkg.layers?.l0 || {};

    const cells = windows.length ? `<div class="cells" id="ply-cells">${windows.map((w, i) => {
      const cls = w.control_role ? "ctl" : w.parse_failed ? "pf" : w.verdict === true ? "hit" : "none";
      const title = `${fmtClock(w.t_start)}–${fmtClock(w.t_end)} · ${w.verdict === true ? "hit" : w.verdict === false ? "miss" : "parse_failed"} · ${w.latency_s}s · ${w.input_tokens} tok · ${w.prompt_version}${w.control_role ? ` · ${w.control_role}` : ""}`;
      return `<div class="cell ${cls}" data-i="${i}" title="${esc(title)}"></div>`;
    }).join("")}</div>` : `<div class="notice warn">${esc(t("player.scan.pending", lang))}</div>`;

    const LADDER = ["L0", "L1", "L2", "L3a", "L3b", "L3c", "L4"];
    const c = S.selCand || candidates[0] || null;
    S.selCand = c;
    const reached = c && c.target_level ? Math.max(1, LADDER.indexOf(c.target_level)) : 1;
    const ladder = LADDER.map((r, i) => {
      const on = i <= reached;
      const conn = i < LADDER.length - 1
        ? `<div class="arrow ${on && i + 1 <= reached ? "on" : ""}"></div>` : "";
      return `<div class="rung ${on ? "on" : ""}"><div class="d"></div><div class="n">${r}</div></div>${conn}`;
    }).join("");

    const TRIG = {
      gap_approaching_zero: "L3a", overlap_ambiguity: "L3c", small_target_crowded: "L3c",
      signal_disagreement: "L2", low_confidence: "L2", parse_failed: "L2", entity_unclear: "L2",
      artifact_suspected: "L0", user_strictness: "L2",
    };
    const ctl = pkg.control || {};
    const neg = (ctl.windows || []).filter((w) => w.control_role === "negative").length;
    const pos = (ctl.windows || []).filter((w) => w.control_role === "positive").length;
    const legal = c ? (!c.trigger || TRIG[c.trigger] === c.target_level) : true;
    const b = pkg.budget || {};
    const lat = windows.map((w) => w.latency_s || 0);
    const latMax = Math.max(1, ...lat);
    const latBars = windows.length ? `<svg viewBox="0 0 ${Math.max(60, lat.length * 8)} 44" style="width:100%;height:44px">
      ${lat.map((x, i) => {
        const bh = Math.max(1, (x / latMax) * 34);
        return `<rect x="${i * 8 + 1}" y="${40 - bh}" width="6" height="${bh}" rx="1.5"
          fill="${x > 2 ? "rgba(255,153,0,.7)" : "rgba(10,89,247,.55)"}"/>`;
      }).join("")}<line x1="0" y1="40.5" x2="100%" y2="40.5" stroke="var(--line-2)"/></svg>` : "";

    $("#ply-scan").innerHTML = `
      <div class="row" style="gap:10px;align-items:center;margin-bottom:6px;">
        <div class="hint" style="min-width:60px;">${esc(t("player.band.l0", lang))}</div>
        <svg viewBox="0 0 300 70" preserveAspectRatio="none" style="flex:1;height:74px;background:#FCFCFE;border:1px solid var(--line);border-radius:8px">
          <path d="${path}" fill="none" stroke="#0A59F7" stroke-width="0.9"/>${spikeLines}
        </svg>
      </div>
      <div class="hint" style="margin:10px 0 6px;">${esc(t("player.band.scan", lang))}</div>
      ${cells}
      <div class="hint" style="margin-top:8px;">${windows.length
        ? t("player.scan.summary", lang, {
          n: windows.length, h: nHit, m: nMiss, p: nPf, c: nC,
          cov: (pkg.video.duration_s || 0).toFixed(1), dur: (pkg.video.duration_s || 0).toFixed(1), pct: "100",
        })
        : esc(l0.note || "")}</div>
      <div style="height:1px;background:var(--line);margin:14px 0;"></div>
      <div class="g2" style="gap:18px;">
        <div>
          <div class="hint" style="margin-bottom:8px;">${esc(t("player.scan.ladder", lang))}</div>
          <div class="ladder">${ladder}</div>
          <div class="hint" style="margin-top:8px;">${c ? `
            <span style="color:${legal ? "var(--ok-ink)" : "var(--danger-ink)"}">${esc(legal ? t("player.scan.legal", lang) : t("player.scan.illegal", lang))}</span><br>
            ${esc(t("player.scan.trigger", lang))}：<span class="mono">${esc(c.trigger || "—")}</span> ·
            ${esc(t("player.scan.target", lang))}：<span class="mono">${esc(c.target_level || "—")}</span> ·
            ${esc(t("player.scan.conf", lang))}：<span class="mono">${c.confidence != null ? c.confidence.toFixed(2) : "—"}</span><br>
            ${c.dynamics ? `${esc(t("player.scan.dynamics", lang))}：${esc(c.dynamics)}` : ""}
            ${c.reject_reason ? `<br>${esc(t("player.scan.reject", lang))}${esc(c.reject_reason)}` : ""}`
      : esc(t("player.scan.noCand", lang))}</div>
        </div>
        <div>
          <div class="hint" style="margin-bottom:8px;">${esc(t("player.control.title", lang))}</div>
          <div class="row wrap" style="gap:6px;margin-bottom:8px;">
            <span class="pill ${neg >= 2 ? "green" : "amber"}">${esc(t("player.control.negative", lang, { n: neg }))}</span>
            <span class="pill ${pos ? "blue" : "grey"}">${esc(t("player.control.positive", lang, { n: pos }))}</span>
            <span class="pill grey">${esc(t("player.control.baseline", lang))} ${(ctl.false_positive_baseline ?? 0).toFixed(2)}</span>
          </div>
          <div class="hint">${ctl.positive_control_passed == null ? esc(t("player.control.none", lang))
        : ctl.positive_control_passed ? "✔ " + esc(t("player.control.passed", lang)) : "✘ " + esc(t("player.control.failed", lang))}</div>
          <div class="hint" style="margin-top:4px;">${esc(ctl.positive_control_note || "")}</div>
          ${neg < 2 ? `<div class="notice bad" style="margin-top:8px;">${esc(t("player.control.invalid", lang))}</div>` : ""}
          ${(ctl.notes || []).map((n) => `<div class="hint" style="margin-top:4px;">${esc(n)}</div>`).join("")}
        </div>
      </div>
      <div style="height:1px;background:var(--line);margin:14px 0;"></div>
      <div class="g2" style="gap:18px;">
        <div>${kv([
          [t("player.cost.calls", lang), `<span class="mono">${b.calls ?? 0} / ${b.calls_budget ?? 0}</span>`],
          [t("player.cost.tokens", lang), `<span class="mono">${(b.input_tokens ?? 0).toLocaleString()} / ${(b.token_budget ?? 0).toLocaleString()}</span>`],
          [t("player.cost.cache", lang), `<span class="mono">${b.cached_windows ?? 0}</span>`],
        ])}</div>
        <div>
          <div class="hint" style="margin-bottom:4px;">${esc(t("player.scan.latencyNote", lang))}</div>
          ${latBars}
          <div class="hint" style="margin-top:8px;">${esc(t("player.cost.degrade", lang))}</div>
          ${(b.degradations && b.degradations.length)
        ? b.degradations.map((d) => `<div style="margin-bottom:4px;">
              <span class="pill ${d.kind === "payload" ? "grey" : "amber"}">${esc(d.kind === "payload" ? t("player.cost.payload", lang) : t("player.cost.budget", lang))}</span>
              <span class="mono" style="font-size:11.5px;">${esc(d.before)} → ${esc(d.after)}</span>
              <div class="hint">${esc(d.at_stage || "")}｜${esc(d.reason || "")}</div></div>`).join("")
        : `<div class="hint">${esc(t("player.cost.noDegrade", lang))}</div>`}
          <div class="hint" style="margin-top:6px;">${esc(t("player.cost.degradeNote", lang))}</div>
          ${b.floor_applied ? `<div class="notice warn" style="margin-top:8px;">${esc(t("player.cost.floor", lang))}：${esc(b.floor_note || "")}</div>` : ""}
        </div>
      </div>`;

    const cellBox = $("#ply-cells");
    if (cellBox) {
      cellBox.querySelectorAll(".cell").forEach((el) => {
        el.onclick = () => {
          const win = windows[parseInt(el.dataset.i, 10)];
          cellBox.querySelectorAll(".cell").forEach((x) => x.classList.remove("sel"));
          el.classList.add("sel");
          seek(win.t_start + 0.05);
        };
      });
    }
  }

  /* -------------------------------------------------------------- 镜头切换 */
  function renderLensTabs() {
    $("#ply-lens").innerHTML = ["play", "frame", "scan"].map((k) =>
      `<button data-lens="${k}" class="${S.lens === k ? "on" : ""}">${esc(t(`player.lens.${k}`, lang))}</button>`).join("");
    $$("#ply-lens button").forEach((b) => { b.onclick = () => setLens(b.dataset.lens); });
  }
  function setLens(lens) {
    S.lens = lens;
    const f = $("#ply-panel-frame"), s = $("#ply-panel-scan");
    f.classList.toggle("on", lens === "frame");
    s.classList.toggle("on", lens === "scan");
    if (lens === "frame" && v && !v.paused) v.pause();
    renderLensTabs();
    if (lens === "frame") renderFramePanel();
    if (lens === "scan") renderScanPanel();
  }

  /* ---------------------------------------------------------------- 刷新 */
  function paint() {
    $("#ply-tc").textContent = fmtClockMs(S.t);
    $("#ply-frame").textContent = `frame ${frameNo(pkg, S.t)} / ${pkg.video.n_frames} @${FPS(pkg)}fps`;
    $("#ply-playtext").textContent = v && !v.paused ? t("player.transport.pause", lang) : t("player.transport.play", lang);
    drawTimeline();
    renderHud();
    if (S.lens === "frame") renderFramePanel();
    if (S.lens === "scan") renderScanPanel();
  }
  function refreshNotice() {
    const box = $("#ply-notice");
    if (box) box.remove();
    if (!hasVideo) return;
    if (!S.videoOk) {
      $("#ply-hero .bd").insertAdjacentHTML("afterbegin", `<div class="notice warn" id="ply-notice">${esc(t("player.videoFail", lang))}</div>`);
    }
  }

  /* ------------------------------------------------------------- 事件绑定 */
  $$("[data-act]").forEach((btn) => {
    btn.onclick = () => {
      const act = btn.dataset.act;
      if (act === "play") return togglePlay();
      if (act === "stepBack") return stepFrames(-1);
      if (act === "stepFwd") return stepFrames(+1);
      if (act === "prevSpike") { const l = spikes.filter((s) => s.t_s < S.t - 0.05); if (l.length) seek(l[l.length - 1].t_s); return; }
      if (act === "nextSpike") { const n = spikes.find((s) => s.t_s > S.t + 0.05); if (n) seek(n.t_s); return; }
      if (act === "prevEvent") { const l = events.filter((e) => e.t_start < S.t - 0.05); if (l.length) seek(l[l.length - 1].t_start + 0.05); return; }
      if (act === "hud") {
        S.hud = !S.hud;
        $("#ply-hudbtn").textContent = S.hud ? t("player.transport.hudOn", lang) : t("player.transport.hudOff", lang);
        renderHud();
        return;
      }
    };
  });
  $("#ply-speed").oninput = (e) => {
    if (v) v.playbackRate = parseFloat(e.target.value);
    $("#ply-speedv").textContent = parseFloat(e.target.value).toFixed(2) + "×";
  };
  $("#ply-tl").addEventListener("click", (ev) => {
    const r = $("#ply-tl").getBoundingClientRect();
    seek(clamp((ev.clientX - r.left - 10) / (r.width - 20), 0, 1) * DUR(pkg));
  });
  let dragging = false;
  $("#ply-tl").addEventListener("pointerdown", () => { dragging = true; });
  window.addEventListener("pointerup", () => { dragging = false; });
  $("#ply-tl").addEventListener("pointermove", (ev) => {
    if (!dragging) return;
    const r = $("#ply-tl").getBoundingClientRect();
    seek(clamp((ev.clientX - r.left - 10) / (r.width - 20), 0, 1) * DUR(pkg));
  });
  const onKey = (ev) => {
    if (["INPUT", "TEXTAREA", "SELECT"].includes(ev.target.tagName)) return;
    if (ev.code === "Space") { ev.preventDefault(); togglePlay(); }
    else if (ev.key === "ArrowLeft") stepFrames(ev.shiftKey ? -10 : -1);
    else if (ev.key === "ArrowRight") stepFrames(ev.shiftKey ? 10 : 1);
    else if (ev.key === "1") setLens("play"); else if (ev.key === "2") setLens("frame"); else if (ev.key === "3") setLens("scan");
    else if (ev.key === "h" || ev.key === "H") {
      S.hud = !S.hud;
      $("#ply-hudbtn").textContent = S.hud ? t("player.transport.hudOn", lang) : t("player.transport.hudOff", lang);
      renderHud();
    }
  };
  window.addEventListener("keydown", onKey);
  window.addEventListener("resize", () => { drawTimeline(); renderHud(); });

  if (v) {
    v.src = videoUrl;
    if (grab) grab.src = videoUrl;
    v.addEventListener("loadedmetadata", () => {
      S.videoOk = true;
      if (S.t > 0 && Math.abs(v.currentTime - S.t) > 0.05) {
        S.seekTarget = S.t;
        try { v.currentTime = S.t; } catch { S.seekTarget = null; }
      }
      paint();
    });
    v.addEventListener("error", () => { S.videoOk = false; refreshNotice(); });
    v.addEventListener("timeupdate", () => {
      if (S.seekTarget !== null) return;
      if (Math.abs(v.currentTime - S.t) < 0.02) return;
      S.t = clamp(v.currentTime, 0, DUR(pkg));
      paint();
      if (onTime) onTime(S.t);
    });
    v.addEventListener("seeked", () => { S.seekTarget = null; paint(); });
    v.addEventListener("play", paint);
    v.addEventListener("pause", paint);
    refreshNotice();
  }

  /* ---------------------------------------------------------------- 启动 */
  renderLensTabs();
  renderLegend();
  setLens("play");
  paint();
  if (!hasVideo) refreshNotice();

  return {
    seek,
    setLens,
    get time() { return S.t; },
    destroy() {
      window.removeEventListener("keydown", onKey);
      if (v) { v.pause(); v.removeAttribute("src"); v.load(); }
    },
  };
}
