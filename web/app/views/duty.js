/* ============================================================================
   值班台（S-Duty）· 017 在线视频运行时 O0 的前端最小视图
   - 版式/配色沿用 tokens.css / app.css / proto.css / harmony.css（浅色控制台）
   - 视频一律嵌在白卡片里：卡片外的 chrome 全是浅色，玻璃片压住画面
   - 数据：优先 `/api/live/*`；未连后端或 401 时用 DEMO 并显式标注
   - 与全站一致：右侧「指令」抽屉仍在；本视图内再给一个"就地提问"入口（同一 agentChat 契约）
   ========================================================================== */
import { t, LANG, registerDict } from "../i18n.js?v=20261028a";
import { Store, agentChat, getConversation } from "../api.js?v=20261118d";
import { icon, esc } from "../ui.js";

registerDict({
  zh: {
    "duty.title": "值班台",
    "duty.sub": "实时值守 · 告警复核 · 证据留痕",
    "duty.bar.live": "实时值班",
    "duty.bar.sync": "同步",
    "duty.bar.refresh": "刷新",
    "duty.kpi.online": "在线机位",
    "duty.kpi.queue": "待处置",
    "duty.kpi.queueSub": "高危 {n}",
    "duty.kpi.gap": "今日覆盖缺口",
    "duty.kpi.cost": "今日 VLM",
    "duty.wall": "机位矩阵",
    "duty.wall.empty": "还没有接入相机。到「设置 → 相机」登记 RTSP 地址后，这里会自动出现画面。",
    "duty.wall.tip": "点机位看大画面",
    "duty.wall.count": "{n} 路 · {on} 在线 · {gap} 缺口",
    "duty.queue": "待处置",
    "duty.queue.empty": "当前没有待处置告警。",
    "duty.ev": "证据",
    "duty.ev.pick": "从右侧队列选一条告警，查看它的片段、裁片与物理事实。",
    "duty.ev.facts": "物理事实",
    "duty.ev.cover": "覆盖声明",
    "duty.ev.quote": "模型原话",
    "duty.ev.unverified": "未复核",
    "duty.ev.dwell": "滞留",
    "duty.ev.zone": "区域",
    "duty.ev.dir": "方向",
    "duty.act.ack": "确认并派单",
    "duty.act.reject": "标记误报",
    "duty.online": "在线",
    "duty.offline": "离线",
    "duty.degraded": "画面异常",
    "duty.acked": "已确认，已生成工单",
    "duty.rejected": "已标记误报，静默 10 分钟",
    "duty.hint": "J/K 切换 · Space 证据 · Enter 确认 · Esc 误报",
    "duty.disclaimer": "辅助线索，不作为执法/处分依据",
    "duty.sev.high": "高危",
    "duty.sev.mid": "中",
    "duty.sev.low": "低",
    "duty.tier.auto": "A · 可自动判定",
    "duty.tier.review": "B · 需人工确认",
    "duty.tier.hint": "C · 仅提示",
    "duty.badge.ready": "证据就绪",
    "duty.grid.std": "标准",
    "duty.grid.big": "放大",
    "duty.clip": "前 10s · 触发 · 后 10s",
    "duty.crops": "中央凹裁片",
    "duty.crops.pending": "裁片待生成",
    "duty.ask.title": "向 Agent 提问",
    "duty.ask.ph": "问这条告警：为什么判滞留 / 起草结论…",
    "duty.ask.send": "发送",
    "duty.ask.thinking": "Agent 正在读取证据…",
    "duty.ask.offline": "未连接平台后端，提问不会发送（当前为演示数据）。",
    "duty.ask.fail": "提问失败",
    "duty.ask.q1": "为什么判为滞留？",
    "duty.ask.q2": "起草处置结论",
    "duty.ask.q3": "这条之前出现过吗？",
    "duty.demo.chip": "示例数据 · 未接实时接口",
    "duty.demo.tip": "本页用内置演示机位与告警；/api/live/* 尚未实现（017 后端未动），不连真实摄像头。",
    "duty.meta.tier": "档位",
    "duty.meta.state": "状态",
    "duty.meta.verified": "复核",
    "duty.globalAsk": "全局指令",
    "duty.stage.live": "实时画面",
    "duty.stage.back": "回到告警",
    "duty.cam.info": "机位信息",
    "duty.cam.device": "设备",
    "duty.cam.fps": "主码流",
    "duty.cam.res": "分辨率",
    "duty.cam.cov": "今日覆盖",
    "duty.cam.prims": "启用原语",
    "duty.cam.none": "该机位当前没有命中原语。",
  },
  en: {
    "duty.title": "Duty console",
    "duty.sub": "Live watch · alert review · evidence trail",
    "duty.bar.live": "On watch",
    "duty.bar.sync": "synced",
    "duty.bar.refresh": "Refresh",
    "duty.kpi.online": "Cameras online",
    "duty.kpi.queue": "Pending",
    "duty.kpi.queueSub": "{n} high",
    "duty.kpi.gap": "Coverage gap today",
    "duty.kpi.cost": "VLM today",
    "duty.wall": "Camera wall",
    "duty.wall.empty": "No cameras yet. Register an RTSP source under Settings → Cameras.",
    "duty.wall.tip": "Click a tile for the full view",
    "duty.wall.count": "{n} cams · {on} online · {gap} gap",
    "duty.queue": "Pending",
    "duty.queue.empty": "No pending alerts.",
    "duty.ev": "Evidence",
    "duty.ev.pick": "Pick an alert on the right to see its clip, crops and measurements.",
    "duty.ev.facts": "Measurements",
    "duty.ev.cover": "Coverage",
    "duty.ev.quote": "Model quote",
    "duty.ev.unverified": "Not verified",
    "duty.ev.dwell": "Dwell",
    "duty.ev.zone": "Zone",
    "duty.ev.dir": "Heading",
    "duty.act.ack": "Acknowledge",
    "duty.act.reject": "False positive",
    "duty.online": "Online",
    "duty.offline": "Offline",
    "duty.degraded": "Degraded",
    "duty.acked": "Acknowledged · ticket created",
    "duty.rejected": "Marked false positive · silenced 10 min",
    "duty.hint": "J/K move · Space evidence · Enter ack · Esc false positive",
    "duty.disclaimer": "Preliminary leads only; not for enforcement or disciplinary use",
    "duty.sev.high": "High",
    "duty.sev.mid": "Med",
    "duty.sev.low": "Low",
    "duty.tier.auto": "A · auto-decidable",
    "duty.tier.review": "B · needs review",
    "duty.tier.hint": "C · hint only",
    "duty.badge.ready": "Evidence ready",
    "duty.grid.std": "Standard",
    "duty.grid.big": "Large",
    "duty.clip": "pre 10s · trigger · post 10s",
    "duty.crops": "Foveal crops",
    "duty.crops.pending": "crops pending",
    "duty.ask.title": "Ask the agent",
    "duty.ask.ph": "Ask about this alert: why dwell / draft…",
    "duty.ask.send": "Send",
    "duty.ask.thinking": "Agent is reading the evidence…",
    "duty.ask.offline": "Backend not connected; the question is not sent (demo data).",
    "duty.ask.fail": "Ask failed",
    "duty.ask.q1": "Why is this a dwell?",
    "duty.ask.q2": "Draft a disposition",
    "duty.ask.q3": "Was this seen before?",
    "duty.demo.chip": "Sample data · live API not connected",
    "duty.demo.tip": "Built-in demo cameras and alerts; /api/live/* is not implemented yet (017 backend pending).",
    "duty.meta.tier": "Tier",
    "duty.meta.state": "State",
    "duty.meta.verified": "Review",
    "duty.globalAsk": "Global command",
    "duty.stage.live": "Live view",
    "duty.stage.back": "Back to alert",
    "duty.cam.info": "Camera",
    "duty.cam.device": "Device",
    "duty.cam.fps": "Main stream",
    "duty.cam.res": "Resolution",
    "duty.cam.cov": "Coverage today",
    "duty.cam.prims": "Primitives",
    "duty.cam.none": "No primitive hit on this camera right now.",
  },
});

/* 演示数据：字段与 contracts/*.schema.json 对齐，仅数值为假 */
const DEMO_CAMS = [
  { id: "cam01", name_zh: "站台黄线-东", name_en: "Platform edge E", fps: 5.0, state: "online",
    primitives: ["P02", "P12"], res: "1920×1080", cov: "100%", clip: 1 },
  { id: "cam02", name_zh: "扶梯下行口", name_en: "Escalator down", fps: 5.0, state: "online",
    primitives: ["P02"], res: "1920×1080", cov: "100%", clip: 2 },
  { id: "cam03", name_zh: "出站闸机", name_en: "Exit gates", fps: 4.8, state: "online",
    primitives: ["P12"], res: "1920×1080", cov: "98.6%", clip: 3 },
  { id: "cam04", name_zh: "站台-西", name_en: "Platform west", fps: 5.0, state: "online",
    primitives: ["P02", "P01"], res: "1280×720", cov: "100%", clip: 4 },
  { id: "cam05", name_zh: "站前落客区", name_en: "Drop-off area", fps: 0, state: "degraded",
    reason_zh: "雨雾 · 画面模糊", reason_en: "rain/fog · blurry", gap: "+3",
    primitives: [], res: "1280×720", cov: "82.1%", clip: 5 },
  { id: "cam06", name_zh: "出入段线", name_en: "Depot line", fps: 5.0, state: "online",
    primitives: ["P12"], res: "1920×1080", cov: "100%", clip: 6 },
];
const DEMO_ALERTS = [
  {
    id: "a1", sev: "high", time: "14:32:05", cam_zh: "站台黄线-东", cam_en: "Platform edge E", clip: 1,
    title_zh: "人员滞留 12.4s（阈值 10s）", title_en: "Person dwell 12.4s (threshold 10s)",
    tier: "auto", verified: true, dwell: "12.4 s",
    zone_zh: "站台临空区", zone_en: "Platform edge", dir: "182° / Δ92°",
    quote_zh: "此人停留在黄线内侧超过 10 秒，无随行人员。", quote_en: "Person stayed inside the yellow line for >10s, no companion.",
    quote_src: "v-dwell@1.0 · qwen3-vl",
    cover: "observed 120s / 5fps / gaps 0s",
  },
  {
    id: "a2", sev: "mid", time: "14:31:40", cam_zh: "扶梯下行口", cam_en: "Escalator down", clip: 2,
    title_zh: "大件行李上扶梯", title_en: "Large baggage on escalator",
    tier: "review", verified: false, dwell: "2.1 s",
    zone_zh: "扶梯入口", zone_en: "Escalator entry", dir: "—",
    quote_zh: "未复核：网关超时（verification-failed）", quote_en: "Not verified: gateway timeout (verification-failed)",
    quote_src: "state=verification-failed",
    cover: "observed 45s / 5fps / gaps 0s",
  },
  {
    id: "a3", sev: "low", time: "14:30:12", cam_zh: "出站闸机", cam_en: "Exit gates", clip: 3,
    title_zh: "尾随进入（疑似）", title_en: "Tailgating (suspected)",
    tier: "hint", verified: false, dwell: "1.2 s",
    zone_zh: "闸机通道", zone_en: "Gate lane", dir: "—",
    quote_zh: "未复核：低置信，仅作线索", quote_en: "Not verified: low confidence, lead only",
    quote_src: "state=suspected",
    cover: "observed 30s / 5fps / gaps 0s",
  },
];

const L = (o, k) => (LANG === "en" ? o[k + "_en"] ?? o[k] : o[k + "_zh"] ?? o[k]);
const clipOf = (i) => `assets/duty-demo/cam${((i - 1) % 6) + 1}.mp4`;

export async function view(ctx) {
  ctx.setTitle(t("duty.title"), t("duty.sub"));

  let cams = DEMO_CAMS, alerts = DEMO_ALERTS, liveApi = false;
  try {
    const [rc, ra] = await Promise.all([
      fetch("/api/cameras", { credentials: "same-origin" }),
      fetch("/api/live/alerts?status=open", { credentials: "same-origin" }),
    ]);
    if (rc.ok) { const j = await rc.json(); if (Array.isArray(j?.items) && j.items.length) { cams = j.items; liveApi = true; } }
    if (ra.ok) { const j = await ra.json(); if (Array.isArray(j?.items) && j.items.length) alerts = j.items; }
  } catch { /* 未连后端：保持 demo */ }

  const st = {
    cams, alerts: [...alerts], sel: 0, big: false,
    mode: "alert",       // alert | cam
    selCam: 0,
    answer: "", asking: false,
  };

  ctx.main.innerHTML = `
    <div class="duty-bar">
      <div class="duty-titles">
        <h1>${esc(t("duty.title"))}</h1>
        <div class="sub">${esc(t("duty.sub"))}</div>
      </div>
      <span class="spacer"></span>
      ${liveApi ? "" : `<span class="bdg warn" title="${esc(t("duty.demo.tip"))}">${esc(t("duty.demo.chip"))}</span>`}
      <span class="live-now"><i></i>${esc(t("duty.bar.live"))}</span>
      <span class="stamp" id="stamp">--:--:--</span>
      <button class="btn sm ghost" id="askGlobal">${icon("chat", { size: 13 })} ${esc(t("duty.globalAsk"))}</button>
      <button class="btn sm ghost" id="refreshBtn" title="${esc(t("duty.bar.refresh"))}">${icon("refresh", { size: 13 })}</button>
    </div>

    <div class="kpis">
      <div class="kpi">
        <div class="ic">${icon("video", { size: 19 })}</div>
        <div class="body"><div class="n" id="k-online">—</div><div class="l">${esc(t("duty.kpi.online"))}</div></div>
      </div>
      <div class="kpi hot">
        <div class="ic">${icon("bell", { size: 19 })}</div>
        <div class="body"><div class="n" id="k-queue">—</div><div class="l" id="k-queue-sub">${esc(t("duty.kpi.queue"))}</div></div>
      </div>
      <div class="kpi warn">
        <div class="ic">${icon("scan", { size: 19 })}</div>
        <div class="body"><div class="n">00:04<small>12s</small></div><div class="l">${esc(t("duty.kpi.gap"))}</div></div>
      </div>
      <div class="kpi">
        <div class="ic">${icon("cpu", { size: 19 })}</div>
        <div class="body"><div class="n">¥0.42</div><div class="l">${esc(t("duty.kpi.cost"))} · 18</div></div>
      </div>
    </div>

    <div class="duty-grid">
      <section class="card">
        <div class="hd">
          <div class="hd-l"><h2>${esc(t("duty.wall"))}</h2><span class="hd-sub" id="wallsub"></span></div>
          <div class="seg" id="gridSeg">
            <button class="${st.big ? "" : "on"}" data-big="0">${esc(t("duty.grid.std"))}</button>
            <button class="${st.big ? "on" : ""}" data-big="1">${esc(t("duty.grid.big"))}</button>
          </div>
        </div>
        <div class="bd"><div class="wall" id="wall"></div></div>
      </section>
      <section class="card">
        <div class="hd"><h2>${esc(t("duty.queue"))}</h2><span class="tag-mono" id="qcount"></span></div>
        <div class="bd"><div class="alist" id="alist"></div></div>
      </section>
    </div>

    <section class="card" id="evcard">
      <div class="hd"><h2 id="evtitle">${esc(t("duty.ev"))}</h2><span class="tag-mono" id="evmeta"></span></div>
      <div class="bd" id="evbody"></div>
    </section>

    <div class="duty-foot">
      <span class="kbd-hint">${esc(t("duty.hint"))}</span>
      <span class="sep"></span>
      <span>${esc(t("duty.disclaimer"))}</span>
      <span class="sep"></span>
      <span id="footline"></span>
    </div>`;

  const $ = (s) => ctx.main.querySelector(s);

  /* ---------- KPI / 顶栏 ---------- */
  function renderKpi() {
    const online = st.cams.filter((c) => (c.state || c.health) === "online").length;
    const high = st.alerts.filter((a) => (a.sev || a.severity) === "high").length;
    $("#k-online").innerHTML = `${online}<small>/ ${st.cams.length}</small>`;
    $("#k-queue").textContent = String(st.alerts.length);
    $("#k-queue-sub").textContent = st.alerts.length
      ? `${t("duty.kpi.queue")} · ${t("duty.kpi.queueSub", { n: high })}`
      : t("duty.kpi.queue");
    const sub = $("#wallsub");
    if (sub) {
      const gap = st.cams.length - online;
      sub.textContent = t("duty.wall.count", { n: st.cams.length, on: online, gap });
    }
  }
  function tick() {
    const d = new Date();
    const p = (n) => String(n).padStart(2, "0");
    const el = $("#stamp");
    if (el) el.textContent = `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
  }

  /* ---------- 机位矩阵 ---------- */
  function renderWall() {
    const wall = $("#wall");
    if (!wall) return;
    wall.className = "wall" + (st.big ? " g4" : "");
    wall.innerHTML = st.cams.map((c, i) => {
      const name = c.name || L(c, "name") || c.camera_id || `CAM-${i + 1}`;
      const state = c.state || c.health || "offline";
      const online = state === "online";
      const fps = Number(c.fps ?? c.fps_actual ?? 0);
      const reason = c.reason_zh || c.reason_en
        ? L({ reason_zh: c.reason_zh, reason_en: c.reason_en }, "reason")
        : t("duty.degraded");
      const id = c.id || c.camera_id || String(i);
      const on = st.mode === "cam" && st.selCam === i;
      return `<div class="tile ${online ? "" : "off"} ${on ? "on" : ""}" data-cam="${i}" title="${esc(name)}">
        <div class="frame">
          <video src="${clipOf(c.clip || i + 1)}" muted loop playsinline autoplay
                 preload="metadata" onerror="this.remove()"></video>
          ${online
            ? `<span class="chip tl"><i class="rec-dot"></i>LIVE</span>
               <span class="chip tr">${fps.toFixed(1)} fps</span>`
            : `<span class="chip tl"><i class="rec-dot" style="background:var(--faint);animation:none"></i>${esc(t("duty.offline"))}</span>
               <span class="chip offchip">⚠ ${esc(reason)}</span>`}
          <span class="chip bl">CAM-${String(i + 1).padStart(2, "0")}</span>
        </div>
        <div class="capbar">
          <span class="nm">${esc(name)}</span>
          <span class="meta">${online ? (c.primitives || []).join(" ") : "gap " + (c.gap || "+1")}</span>
        </div>
      </div>`;
    }).join("") || `<div class="hint">${esc(t("duty.wall.empty"))}</div>`;

    wall.querySelectorAll("[data-cam]").forEach((el) => {
      el.onclick = () => {
        st.selCam = Number(el.dataset.cam);
        st.mode = "cam";
        renderWall(); renderEv();
      };
    });
  }

  /* ---------- 告警队列 ---------- */
  function renderList() {
    const list = $("#alist");
    if (!list) return;
    $("#qcount").textContent = `${st.alerts.length}`;
    list.innerHTML = st.alerts.map((a, i) => {
      const sev = a.sev || a.severity || "mid";
      const tier = a.tier || a.capability_tier || "review";
      const on = st.mode === "alert" && i === st.sel;
      return `<div class="al ${sev} ${on ? "on" : ""}" data-i="${i}" role="button" tabindex="0">
        <div class="r1"><i class="dot"></i><span class="who">${esc(a.time || "")} · ${esc(L(a, "cam") || a.camera_id || "")}</span>
          <span class="sev">${esc(t("duty.sev." + sev))}</span></div>
        <div class="tt">${esc(L(a, "title") || a.event_type || "")}</div>
        <div class="tags">
          ${a.verified
            ? `<span class="bdg ok">✓ ${esc(t("duty.badge.ready"))}</span>`
            : `<span class="bdg bad">${esc(t("duty.ev.unverified"))}</span>`}
          <span class="bdg ghost">${esc(t("duty.tier." + tier))}</span>
          ${a.dwell ? `<span class="bdg ghost">${esc(a.dwell)}</span>` : ""}
        </div>
        <div class="ops">
          <button class="btn sm primary" data-ack="${i}">${esc(t("duty.act.ack"))}</button>
          <button class="btn sm ghost" data-rej="${i}">${esc(t("duty.act.reject"))}</button>
        </div>
      </div>`;
    }).join("") || `<div class="hint">${esc(t("duty.queue.empty"))}</div>`;

    list.querySelectorAll(".al").forEach((el) => {
      el.onclick = (e) => {
        if (e.target.closest("button")) return;
        st.sel = Number(el.dataset.i); st.mode = "alert";
        renderList(); renderWall(); renderEv();
      };
    });
    list.querySelectorAll("[data-ack]").forEach((b) => { b.onclick = (e) => { e.stopPropagation(); doAck(Number(b.dataset.ack)); }; });
    list.querySelectorAll("[data-rej]").forEach((b) => { b.onclick = (e) => { e.stopPropagation(); doReject(Number(b.dataset.rej)); }; });
  }

  /* ---------- 播放器（告警片段 / 实时画面共用） ---------- */
  function stageHtml(src, { recLabel = "REC", chipText = t("duty.clip"), tc = "" } = {}) {
    return `<div class="stage">
      <video class="stagevid" src="${src}" muted loop playsinline autoplay preload="metadata" onerror="this.remove()"></video>
      <div class="s-top">
        <span class="chip">${recLabel === "REC" ? '<i class="rec-dot"></i>' : ""}${esc(recLabel)}</span>
        <span class="clipmsg">${esc(chipText)}</span>
      </div>
      <div class="s-ctl">
        <button class="pp" data-pp aria-label="play/pause">${icon("pause", { size: 10 })}</button>
        <div class="scrub"><i class="seg pre"></i><i class="seg hit"></i><i class="seg post"></i><span class="play"></span></div>
        <span class="tc" data-tc>${esc(tc)}</span>
      </div>
    </div>`;
  }
  function wireStage(scope) {
    const v = scope.querySelector(".stagevid");
    const b = scope.querySelector("[data-pp]");
    if (!v || !b) return;
    const sync = () => { b.innerHTML = icon(v.paused ? "play" : "pause", { size: 10 }); };
    b.onclick = (e) => { e.stopPropagation(); v.paused ? v.play().catch(() => {}) : v.pause(); sync(); };
    v.onclick = () => { v.paused ? v.play().catch(() => {}) : v.pause(); sync(); };
    v.onplay = v.onpause = sync;
    sync();
  }

  /* ---------- 证据区 ---------- */
  function renderEv() {
    const box = $("#evbody"), meta = $("#evmeta"), title = $("#evtitle");
    if (!box) return;

    if (st.mode === "cam") {
      const c = st.cams[st.selCam];
      if (!c) return;
      const name = c.name || L(c, "name") || c.camera_id || `CAM-${st.selCam + 1}`;
      const online = (c.state || c.health) === "online";
      title.textContent = t("duty.stage.live");
      meta.textContent = `CAM-${String(st.selCam + 1).padStart(2, "0")} · ${name}`;
      box.innerHTML = `
        <div class="ev">
          <div>
            <div class="meta">
              <span class="bdg ${online ? "ok" : "warn"}">${esc(online ? t("duty.online") : t("duty.degraded"))}</span>
              <span class="bdg ghost">${esc(c.res || "1920×1080")}</span>
              <button class="btn sm ghost" id="backAlert" style="margin-left:auto">← ${esc(t("duty.stage.back"))}</button>
            </div>
            ${stageHtml(clipOf(c.clip || st.selCam + 1), {
              recLabel: "LIVE", chipText: `${name} · ${Number(c.fps || 0).toFixed(1)} fps`,
            })}
            <div class="crops-head"><span class="lbl">${esc(t("duty.cam.prims"))}</span></div>
            <div class="tags">${(c.primitives || []).length
              ? (c.primitives || []).map((p) => `<span class="bdg ghost">${esc(p)}</span>`).join("")
              : `<span class="hint">${esc(t("duty.cam.none"))}</span>`}</div>
          </div>
          <div class="stack" style="gap:16px">
            <div>
              <div class="crops-head" style="margin-top:0"><span class="lbl">${esc(t("duty.cam.info"))}</span></div>
              <div class="kvs">
                <div class="k">${esc(t("duty.cam.device"))}</div><div class="v">CAM-${String(st.selCam + 1).padStart(2, "0")}</div>
                <div class="k">${esc(t("duty.cam.fps"))}</div><div class="v">${Number(c.fps || 0).toFixed(1)} fps</div>
                <div class="k">${esc(t("duty.cam.res"))}</div><div class="v">${esc(c.res || "1920×1080")}</div>
                <div class="k">${esc(t("duty.cam.cov"))}</div><div class="v">${esc(c.cov || "—")}</div>
              </div>
            </div>
            ${askHtml()}
          </div>
        </div>`;
      box.querySelector("#backAlert").onclick = () => { st.mode = "alert"; renderWall(); renderList(); renderEv(); };
      wireStage(box); wireAsk(box); return;
    }

    const a = st.alerts[st.sel];
    title.textContent = t("duty.ev");
    if (!a) {
      meta.textContent = "";
      box.innerHTML = `<div class="hint">${esc(t("duty.ev.pick"))}</div>`;
      return;
    }
    const tier = a.tier || a.capability_tier || "review";
    meta.textContent = `${a.time || ""} · ${L(a, "cam") || a.camera_id || ""}`;
    box.innerHTML = `
      <div class="ev">
        <div>
          <div class="meta">
            <span class="bdg ghost">${esc(t("duty.meta.tier"))} ${esc(t("duty.tier." + tier))}</span>
            <span class="bdg ${a.verified ? "ok" : "warn"}">${esc(a.verified ? t("duty.badge.ready") : t("duty.ev.unverified"))}</span>
          </div>
          ${stageHtml(clipOf(a.clip || (st.sel % 6) + 1), { tc: `${a.time || "14:32:05"}.0` })}
          <div class="crops-head">
            <span class="lbl">${esc(t("duty.crops"))}</span>
            <span class="cnt">${esc(t("duty.crops.pending"))} · ×6</span>
          </div>
          <div class="crops">${[1, 2, 3, 4, 5, 6].map((n) => `<div class="crop"><i>${n}</i></div>`).join("")}</div>
        </div>
        <div class="stack" style="gap:16px">
          <div>
            <div class="crops-head" style="margin-top:0"><span class="lbl">${esc(t("duty.ev.facts"))}</span></div>
            <div class="kvs">
              <div class="k">${esc(t("duty.ev.dwell"))}</div><div class="v">${esc(a.dwell || "—")}</div>
              <div class="k">${esc(t("duty.ev.zone"))}</div><div class="v">${esc(L(a, "zone") || "—")}</div>
              <div class="k">${esc(t("duty.ev.dir"))}</div><div class="v">${esc(a.dir || "—")}</div>
              <div class="k">${esc(t("duty.ev.cover"))}</div><div class="v">${esc(a.cover || "—")}</div>
            </div>
          </div>
          <div class="quote ${a.verified ? "" : "warnq"}">
            <span class="q-lbl">${esc(t("duty.ev.quote"))}${a.quote_src ? " · " + esc(a.quote_src) : ""}</span>
            ${esc(L(a, "quote") || t("duty.ev.unverified"))}
          </div>
          <div class="row row-gap">
            <button class="btn primary" data-ack-ev>${icon("check", { size: 14 })} ${esc(t("duty.act.ack"))}</button>
            <button class="btn ghost" data-rej-ev>${icon("x", { size: 14 })} ${esc(t("duty.act.reject"))}</button>
          </div>
          ${askHtml()}
        </div>
      </div>`;
    box.querySelector("[data-ack-ev]").onclick = () => doAck(st.sel);
    box.querySelector("[data-rej-ev]").onclick = () => doReject(st.sel);
    wireStage(box); wireAsk(box);
  }

  function askHtml() {
    return `<div class="ask">
      <div class="crops-head" style="margin:0 0 8px"><span class="lbl">${esc(t("duty.ask.title"))}</span></div>
      <div class="ask-row">
        <input id="askInput" type="text" placeholder="${esc(t("duty.ask.ph"))}" autocomplete="off">
        <button class="send" id="askSend">${esc(t("duty.ask.send"))}</button>
      </div>
      <div class="chips">
        ${["q1", "q2", "q3"].map((k) => `<button class="chip-q" data-q="${k}">${esc(t("duty.ask." + k))}</button>`).join("")}
      </div>
      <div class="ans ${st.answer ? "" : "hidden"}" id="askAns">${esc(st.answer)}</div>
    </div>`;
  }
  function wireAsk(scope) {
    const input = scope.querySelector("#askInput");
    const send = scope.querySelector("#askSend");
    if (!input || !send) return;
    const fire = () => ask(input.value.trim());
    send.onclick = fire;
    input.onkeydown = (e) => { if (e.key === "Enter" && !e.shiftKey) { e.stopPropagation(); fire(); } };
    scope.querySelectorAll("[data-q]").forEach((b) => {
      b.onclick = () => { input.value = t("duty.ask." + b.dataset.q); fire(); };
    });
  }

  async function ask(text) {
    if (!text) return;
    const a = st.alerts[st.sel] || {};
    const box = () => $("#askAns");
    st.answer = t("duty.ask.thinking");
    if (box()) { box().classList.remove("hidden"); box().classList.add("pending"); box().textContent = st.answer; }
    if (Store.mode !== "api") {
      st.answer = t("duty.ask.offline");
      if (box()) { box().classList.remove("pending"); box().textContent = st.answer; }
      return;
    }
    try {
      let convId = localStorage.getItem("panoptes.drawerConv") || "";
      const res = await agentChat({ text, context: {
        page: "duty.html", event_id: a.id || "",
        camera_id: st.mode === "cam" ? (st.cams[st.selCam]?.id || "") : (st.selCam || ""),
      }, ...(convId ? { conversation_id: convId } : {}) });
      convId = res?.conversation_id || convId;
      if (convId) localStorage.setItem("panoptes.drawerConv", convId);
      let answer = res?.answer || res?.text || "";
      if (!answer && convId) {
        const d = await getConversation(convId);
        const last = (d.messages || []).filter((m) => m.role !== "user").pop();
        answer = last ? pickText(last) : "";
      }
      st.answer = answer || t("duty.ask.fail");
    } catch (err) {
      st.answer = `${t("duty.ask.fail")}：${err && err.message ? err.message : String(err)}`;
    }
    if (box()) { box().classList.remove("pending"); box().textContent = st.answer; }
  }

  function pickText(m) {
    const p = m.payload || {};
    return p.text || p.answer || (p.zh && p.zh.text) || m.text || "";
  }

  function doAck(i) {
    const a = st.alerts[i];
    if (!a) return;
    fetch(`/api/live/events/${encodeURIComponent(a.id)}/ack`, {
      method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json", "Idempotency-Key": String(a.id) }, body: "{}",
    }).catch(() => {});
    st.alerts.splice(i, 1);
    st.sel = Math.min(st.sel, Math.max(0, st.alerts.length - 1));
    st.answer = "";
    ctx.notice(esc(t("duty.acked")), "ok");
    renderList(); renderEv(); renderKpi();
  }
  function doReject(i) {
    const a = st.alerts[i];
    if (!a) return;
    fetch(`/api/live/events/${encodeURIComponent(a.id)}/reject`, {
      method: "POST", credentials: "same-origin",
      headers: { "Content-Type": "application/json" }, body: JSON.stringify({ reason: "unclear" }),
    }).catch(() => {});
    st.alerts.splice(i, 1);
    st.sel = Math.min(st.sel, Math.max(0, st.alerts.length - 1));
    st.answer = "";
    ctx.notice(esc(t("duty.rejected")), "ok");
    renderList(); renderEv(); renderKpi();
  }

  function renderFoot() {
    const online = st.cams.filter((c) => (c.state || c.health) === "online").length;
    $("#footline").innerHTML = `<span class="mono">${online}/${st.cams.length}</span> ${esc(t("duty.online"))}
      <span class="sep"></span><span class="mono">21 KB/s</span>
      <span class="sep"></span><span class="mono">VLM 18 · ¥0.42</span>
      <span class="sep"></span><span class="mono">${esc(t("duty.bar.sync"))}</span>`;
  }

  /* ---------- 事件绑定 ---------- */
  const globalBtn = $("#askGlobal");
  if (globalBtn) globalBtn.onclick = () => document.querySelector(".cmd-handle")?.click();

  const refreshBtn = $("#refreshBtn");
  if (refreshBtn) refreshBtn.onclick = () => { tick(); renderWall(); renderKpi(); renderFoot(); ctx.notice(esc(t("duty.bar.refresh")), "ok"); };

  ctx.main.querySelectorAll("[data-big]").forEach((b) => {
    b.onclick = () => {
      st.big = b.dataset.big === "1";
      ctx.main.querySelectorAll("[data-big]").forEach((x) => x.classList.toggle("on", x === b));
      renderWall();
    };
  });

  // 键盘：跨重挂载复用同一入口，避免重复绑定
  window.__duty = window.__duty || { bound: false };
  window.__duty.api = {
    move: (d) => {
      if (!st.alerts.length) return;
      st.sel = (st.sel + d + st.alerts.length) % st.alerts.length;
      st.mode = "alert"; renderList(); renderWall(); renderEv();
    },
    ack: () => doAck(st.sel),
    reject: () => doReject(st.sel),
    open: () => document.getElementById("evcard")?.scrollIntoView({ behavior: "smooth", block: "nearest" }),
  };
  if (!window.__duty.bound) {
    document.addEventListener("keydown", (e) => {
      const api = window.__duty?.api;
      if (!api || !document.getElementById("wall")) return;
      const tag = (e.target.tagName || "").toLowerCase();
      if (tag === "input" || tag === "textarea" || e.metaKey || e.ctrlKey) return;
      if (e.key === "j" || e.key === "J") api.move(1);
      else if (e.key === "k" || e.key === "K") api.move(-1);
      else if (e.key === " ") { e.preventDefault(); api.open(); }
      else if (e.key === "Enter") api.ack();
      else if (e.key === "Escape") api.reject();
    });
    window.__duty.bound = true;
  }

  if (window.__duty.timer) clearInterval(window.__duty.timer);
  tick();
  window.__duty.timer = setInterval(tick, 1000);

  renderWall(); renderList(); renderEv(); renderKpi(); renderFoot();
}
