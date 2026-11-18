/* 检索空间视图（spec 010）：二维投影只做方向感，点亮强度是真实 768 维余弦。
   投影坐标不参与排序；前 N 名与检索列表同源（服务端复用同一次打分）。 */
import { t, registerDict, LANG } from "../i18n.js?v=20261028a";
import { Store, getIndexSpace, searchSpace } from "../api.js?v=20261118d";
import { esc, pageHead, empty } from "../ui.js";

registerDict({
  zh: {
    "sp.title": "检索空间",
    "sp.sub": "文本、图片、视频帧、事件与报告段落同处一个 768 维空间",
    "sp.ask": "输入查询，看它点亮哪些片段",
    "sp.placeholder": "例如：红色毛衣女人 / 夜晚的城市街道",
    "sp.run": "点亮",
    "sp.panorama": "全景",
    "sp.lit": "点亮",
    "sp.legend": "图例",
    "sp.frames": "视频帧",
    "sp.keyframes": "分析关键帧",
    "sp.events": "事件",
    "sp.reports": "报告段落",
    "sp.audio": "语音",
    "sp.audioOff": "音频塔未加载",
    "sp.audioOffHint": "音频模态按能力接口声明为不可用，这里显示 0 个点，不用假数据凑数。",
    "sp.loading": "正在读取投影…",
    "sp.missing": "还没有投影快照",
    "sp.missingHint": "索引已就绪，但还没有为当前账号生成二维投影。",
    "sp.stale": "投影已过期",
    "sp.staleHint": "索引或编码器代际已变化，旧点云不再可信，因此不渲染。",
    "sp.remediation": "重建命令：{cmd}",
    "sp.failed": "空间数据加载失败",
    "sp.empty": "索引里还没有可展示的内容",
    "sp.emptyHint": "先入库视频或跑完一次分析任务，索引建好后这里才有东西。",
    "sp.readoutIdle": "全景：{n} 个向量，{clusters} 个场景团。滚轮缩放，拖拽平移，双击复位。",
    "sp.readout": "{q} · 最高余弦 {max} · 90 分位 {p90} · 余量 {margin} · 命中 {hits} 条",
    "sp.readoutDegraded": "{q} · 当前编码器没有为这批记录建立向量，无法点亮（{reason}）",
    "sp.note": "点的位置是离线二维投影的近似，二维距离不等于相似度，也不参与排序。亮度是 768 维真实余弦相对本条查询 90 分位的提升，并按该查询自身的最佳分离度归一（下限 0.06）：分离度弱的查询整体偏暗。读数里的原始余弦跨查询可比。查询点的落位由最近邻加权近似。",
    "sp.sampled": "已降采样：展示 {shown} / 共 {total} 条（投影按确定性步长抽样）。",
    "sp.projection": "代际 {profile} · 生成于 {at} · 算法 {algo}",
    "sp.noHits": "这条查询没有可定位的命中片段。",
    "sp.jumpHint": "点击标注可跳到该时刻",
  },
  en: {
    "sp.title": "Retrieval space",
    "sp.sub": "Text, images, video frames, events and report passages in one 768-dim space",
    "sp.ask": "Enter a query to see what it lights up",
    "sp.placeholder": "e.g. woman in a red sweater / city street at night",
    "sp.run": "Light up",
    "sp.panorama": "Panorama",
    "sp.lit": "Lit up",
    "sp.legend": "Legend",
    "sp.frames": "Video frames",
    "sp.keyframes": "Analysis keyframes",
    "sp.events": "Events",
    "sp.reports": "Report passages",
    "sp.audio": "Audio",
    "sp.audioOff": "audio tower not loaded",
    "sp.audioOffHint": "Audio is declared unavailable by the capability endpoint, so it shows 0 points instead of fabricated data.",
    "sp.loading": "Reading the projection…",
    "sp.missing": "No projection snapshot yet",
    "sp.missingHint": "The index is ready, but no 2-D projection has been built for this account.",
    "sp.stale": "Projection is stale",
    "sp.staleHint": "The index or encoder generation changed, so the old point cloud is no longer trustworthy and is not rendered.",
    "sp.remediation": "Rebuild with: {cmd}",
    "sp.failed": "Could not load the space data",
    "sp.empty": "Nothing indexed to show yet",
    "sp.emptyHint": "Ingest a video or finish an analysis task, then build the index.",
    "sp.readoutIdle": "Panorama: {n} vectors in {clusters} scene clusters. Scroll to zoom, drag to pan, double-click to reset.",
    "sp.readout": "{q} · top cosine {max} · p90 {p90} · margin {margin} · {hits} hits",
    "sp.readoutDegraded": "{q} · the active encoder has no vectors for these records, so nothing can light up ({reason})",
    "sp.note": "Point positions are an offline 2-D projection: 2-D distance is not similarity and takes no part in ranking. Brightness is the real 768-dim cosine relative to this query's 90th percentile, normalised by the query's own best separation (floor 0.06), so weak queries stay dim overall. The raw cosines in the readout are comparable across queries. The query anchor is a nearest-neighbour approximation.",
    "sp.sampled": "Downsampled: showing {shown} of {total} records (deterministic stride).",
    "sp.projection": "Generation {profile} · built {at} · algorithm {algo}",
    "sp.noHits": "This query has no locatable hits.",
    "sp.jumpHint": "Click a label to seek to that moment",
  },
});

const MOD = ["sp.frames", "sp.keyframes", "sp.events", "sp.reports"];
const MODV = ["--faint", "--brand-2", "--warn", "--ok"];
const LO = 0.35, HI = 0.78;

/* 「中文 · English」按界面语言取一段 */
function pick(text) {
  const raw = String(text || "");
  if (!raw.includes("·")) return raw;
  const parts = raw.split("·");
  return (LANG === "en" ? parts[1] || parts[0] : parts[0]).trim();
}

function resolve(root, name, fallback) {
  const el = document.createElement("span");
  el.style.cssText = `position:absolute;left:-9999px;color:var(${name})`;
  root.appendChild(el);
  const value = getComputedStyle(el).color;
  el.remove();
  return value && value !== "rgba(0, 0, 0, 0)" ? value : fallback;
}

export async function view(ctx) {
  ctx.setTitle(t("sp.title"), t("sp.sub"));
  const shell = document.createElement("div");
  shell.className = "space-view";
  shell.innerHTML = `
    ${pageHead(t("sp.title"), t("sp.sub"))}
    <div class="card" id="space-controls">
      <label class="form-label" for="space-q">${esc(t("sp.ask"))}</label>
      <div class="row wrap" style="gap:8px;align-items:center;">
        <input class="form-control" id="space-q" type="search" autocomplete="off"
          placeholder="${esc(t("sp.placeholder"))}" style="flex:1 1 320px;min-width:0;">
        <button class="btn btn-primary" id="space-go" type="button">${esc(t("sp.run"))}</button>
        <button class="btn" id="space-pano" type="button">${esc(t("sp.panorama"))}</button>
      </div>
    </div>
    <p class="hint" id="space-readout" aria-live="polite"></p>
    <div id="space-stage" style="position:relative;">
      <canvas id="space-canvas" role="img" aria-label="${esc(t("sp.sub"))}"></canvas>
      <div class="tooltip" id="space-tip" role="tooltip" hidden></div>
      <p class="sr-only" id="space-desc"></p>
    </div>
    <div class="row wrap" id="space-legend" style="gap:14px;margin:10px 0 6px;"></div>
    <p class="hint" id="space-note"></p>
    <p class="hint" id="space-meta"></p>
  `;
  ctx.main.replaceChildren(shell);

  const stage = shell.querySelector("#space-stage");
  const canvas = shell.querySelector("#space-canvas");
  const readout = shell.querySelector("#space-readout");
  const legend = shell.querySelector("#space-legend");
  const note = shell.querySelector("#space-note");
  const metaLine = shell.querySelector("#space-meta");
  const input = shell.querySelector("#space-q");
  const tip = shell.querySelector("#space-tip");

  if (Store.mode !== "api") {
    stage.remove();
    readout.innerHTML = empty(t("sp.failed"), t("sp.missingHint"), "info");
    return;
  }

  let payload = null;
  try {
    payload = await getIndexSpace();
  } catch (err) {
    stage.remove();
    readout.innerHTML = empty(t("sp.failed"), esc(err.message || ""), "alert-triangle");
    return;
  }

  if (!payload || payload.status !== "ok") {
    stage.remove();
    const status = payload && payload.status;
    const title = status === "stale" ? t("sp.stale") : t("sp.missing");
    const hint = status === "stale" ? t("sp.staleHint") : t("sp.missingHint");
    const fix = payload && payload.remediation
      ? `<p class="hint">${esc(t("sp.remediation", { cmd: payload.remediation }))}</p>`
      : "";
    readout.innerHTML = empty(title, hint, "alert-triangle") + fix;
    return;
  }

  const points = payload.points || [];
  if (!points.length) {
    stage.remove();
    readout.innerHTML = empty(t("sp.empty"), t("sp.emptyHint"), "info");
    return;
  }

  /* ---------- 渲染 ---------- */
  const canvasCtx = canvas.getContext("2d");
  const N = points.length;
  let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
  for (const p of points) {
    if (p[1] < minX) minX = p[1];
    if (p[1] > maxX) maxX = p[1];
    if (p[2] < minY) minY = p[2];
    if (p[2] > maxY) maxY = p[2];
  }
  const cxw = (minX + maxX) / 2, cyw = (minY + maxY) / 2;
  const half = Math.max(maxX - minX, maxY - minY) / 2 || 1;
  const nx = new Float32Array(N), ny = new Float32Array(N);
  for (let i = 0; i < N; i++) {
    nx[i] = (points[i][1] - cxw) / half;
    ny[i] = (points[i][2] - cyw) / half;
  }

  let W = 0, H = 0, DPR = 1, k = 1, panX = 0, panY = 0;
  let cur = -1, anim = 1, raf = 0, scores = null, anchor = null, hits = [];
  const SX = new Float32Array(N), SY = new Float32Array(N), VALS = new Float32Array(N);
  const reduced = matchMedia("(prefers-reduced-motion: reduce)").matches;
  let C = {};

  function palette() {
    C = {
      s1: resolve(shell, "--brand", "#0A59F7"),
      mods: MODV.map((v) => resolve(shell, v, "#98A2B3")),
      fg: resolve(shell, "--ink", "#1D2433"),
      muted: resolve(shell, "--ink-3", "#667085"),
      bg: resolve(shell, "--surface", "#FFFFFF"),
      font: getComputedStyle(shell).fontFamily || "system-ui, sans-serif",
    };
  }
  palette();

  const counts = [0, 0, 0, 0, 0];
  const indexByRecord = new Map();
  for (let i = 0; i < N; i++) {
    counts[Math.min(4, points[i][3])] = (counts[Math.min(4, points[i][3])] || 0) + 1;
    indexByRecord.set(points[i][0], i);
  }

  function size() {
    const w = Math.max(240, Math.round(stage.getBoundingClientRect().width));
    if (w === W && H) return;
    W = w;
    H = Math.min(620, Math.max(320, Math.round(W * 0.66)));
    DPR = Math.min(2, window.devicePixelRatio || 1);
    canvas.width = Math.round(W * DPR);
    canvas.height = Math.round(H * DPR);
    canvas.style.height = `${H}px`;
    draw();
  }

  function prepare() {
    VALS.fill(0);
    if (!scores || !scores.size) return;
    const values = Float32Array.from(points, (p) => (scores.has(p[0]) ? scores.get(p[0]) / 100 : 0)).sort();
    const p90 = values[Math.floor(values.length * 0.9)];
    const max = values[values.length - 1];
    const denom = Math.max(0.06, max - p90);
    for (let i = 0; i < N; i++) {
      if (!scores.has(points[i][0])) continue;
      const raw = (scores.get(points[i][0]) / 100 - p90) / denom;
      VALS[i] = Math.pow(raw < 0 ? 0 : raw > 1 ? 1 : raw, 1.6);
    }
  }

  /* 标注与检索结果一一对应：同一查询下，空间里的前 N 名就是列表前 N 名。
     亮度仍按每条记录的原始余弦，两者的排序口径不同（列表按片段去重后排序）。 */
  function marked(count) {
    const out = [];
    for (const hit of hits) {
      const index = indexByRecord.get(hit.record_id);
      if (index !== undefined && !out.includes(index)) out.push(index);
      if (out.length >= count) break;
    }
    if (out.length) return out;
    if (!scores) return [];
    return points
      .map((p, i) => [i, scores.get(p[0]) || 0])
      .sort((a, b) => b[1] - a[1])
      .slice(0, count)
      .map(([i]) => i);
  }

  function labelPill(text, X, Y) {
    const w = canvasCtx.measureText(text).width;
    canvasCtx.globalAlpha = 0.82;
    canvasCtx.fillStyle = C.bg;
    canvasCtx.fillRect(X - w / 2 - 4, Y - 11, w + 8, 14);
    canvasCtx.globalAlpha = 0.95;
    canvasCtx.fillStyle = C.muted;
    canvasCtx.textAlign = "center";
    canvasCtx.fillText(text, X, Y);
  }

  function draw() {
    if (!W) return;
    const base = Math.min(W, H) / 2.12;
    const eased = reduced ? 1 : anim * anim * (3 - 2 * anim);
    canvasCtx.setTransform(DPR, 0, 0, DPR, 0, 0);
    canvasCtx.clearRect(0, 0, W, H);
    canvasCtx.font = `11px ${C.font}`;

    for (let i = 0; i < N; i++) {
      SX[i] = W / 2 + panX + nx[i] * base * k;
      SY[i] = H / 2 + panY + ny[i] * base * k;
    }

    for (let m = 0; m < 5; m++) {
      canvasCtx.fillStyle = cur >= 0 ? C.muted : C.mods[m];
      canvasCtx.globalAlpha = cur >= 0 ? 0.16 : 0.55;
      canvasCtx.beginPath();
      for (let i = 0; i < N; i++) {
        if (points[i][3] !== m) continue;
        const X = SX[i], Y = SY[i];
        if (X < -6 || Y < -6 || X > W + 6 || Y > H + 6) continue;
        canvasCtx.rect(X - 1.5, Y - 1.5, 3, 3);
      }
      canvasCtx.fill();
    }
    canvasCtx.globalAlpha = 1;

    const near = cur >= 0 ? marked(8).map((i) => [SX[i], SY[i]]) : [];
    const seen = [];
    canvasCtx.textAlign = "center";
    for (const c of payload.clusters || []) {
      const X = W / 2 + panX + ((c.x - cxw) / half) * base * k;
      const Y = H / 2 + panY + ((c.y - cyw) / half) * base * k;
      const text = pick(c.label).slice(0, 18);
      const bw = canvasCtx.measureText(text).width + 8;
      if (X < bw / 2 || X > W - bw / 2 || Y < 14 || Y > H - 6) continue;
      if (near.some((n) => Math.abs(n[0] - X) < bw / 2 + 24 && Math.abs(n[1] - Y) < 18)) continue;
      const box = { x: X - bw / 2, y: Y - 11, w: bw, h: 14 };
      if (seen.some((p) => !(box.x > p.x + p.w || box.x + box.w < p.x || box.y > p.y + p.h || box.y + box.h < p.y))) continue;
      seen.push(box);
      labelPill(text, X, Y);
    }
    canvasCtx.globalAlpha = 1;

    if (cur < 0 || eased < 0.01) return;

    const ranked = marked(10);
    const bx = anchor ? W / 2 + panX + ((anchor[0] - cxw) / half) * base * k : null;
    const by = anchor ? H / 2 + panY + ((anchor[1] - cyw) / half) * base * k : null;

    if (bx !== null) {
      canvasCtx.strokeStyle = C.s1;
      canvasCtx.lineWidth = 1;
      for (let h = 0; h < ranked.length; h++) {
        canvasCtx.globalAlpha = (0.26 - h * 0.022) * eased;
        canvasCtx.beginPath();
        canvasCtx.moveTo(bx, by);
        canvasCtx.lineTo(SX[ranked[h]], SY[ranked[h]]);
        canvasCtx.stroke();
      }
      canvasCtx.globalAlpha = 1;
    }

    for (let b = 0; b < 6; b++) {
      const lo = b / 6, hi = (b + 1) / 6;
      canvasCtx.beginPath();
      let any = false;
      for (let i = 0; i < N; i++) {
        const v = VALS[i];
        if (v < 0.03 || v < lo || (b < 5 && v >= hi)) continue;
        const X = SX[i], Y = SY[i];
        if (X < -6 || Y < -6 || X > W + 6 || Y > H + 6) continue;
        const rad = (1.8 + b * 0.7) * (0.6 + 0.4 * eased);
        canvasCtx.moveTo(X + rad, Y);
        canvasCtx.arc(X, Y, rad, 0, 6.283185);
        any = true;
      }
      if (any) {
        canvasCtx.fillStyle = C.s1;
        canvasCtx.globalAlpha = (0.38 + b * 0.12) * eased;
        canvasCtx.fill();
      }
    }
    canvasCtx.globalAlpha = 1;

    if (bx !== null) {
      const grad = canvasCtx.createRadialGradient(bx, by, 0, bx, by, 30);
      grad.addColorStop(0, C.s1);
      grad.addColorStop(1, "rgba(0,0,0,0)");
      canvasCtx.fillStyle = grad;
      canvasCtx.globalAlpha = 0.3 * eased;
      canvasCtx.beginPath();
      canvasCtx.arc(bx, by, 30, 0, 6.283185);
      canvasCtx.fill();
      canvasCtx.globalAlpha = eased;
      canvasCtx.strokeStyle = C.s1;
      canvasCtx.lineWidth = 1.6;
      canvasCtx.beginPath();
      canvasCtx.arc(bx, by, 7, 0, 6.283185);
      canvasCtx.stroke();
      canvasCtx.beginPath();
      canvasCtx.moveTo(bx - 13, by); canvasCtx.lineTo(bx - 4, by);
      canvasCtx.moveTo(bx + 4, by); canvasCtx.lineTo(bx + 13, by);
      canvasCtx.moveTo(bx, by - 13); canvasCtx.lineTo(bx, by - 4);
      canvasCtx.moveTo(bx, by + 4); canvasCtx.lineTo(bx, by + 13);
      canvasCtx.stroke();
      canvasCtx.globalAlpha = 1;
    }

    canvasCtx.textAlign = "left";
    const placed = [];
    for (const i of marked(6)) {
      const X = SX[i], Y = SY[i];
      if (X < 0 || Y < 8 || X > W || Y > H) continue;
      const name = pick(payload.titles[points[i][6]] || "").slice(0, 15);
      const w = canvasCtx.measureText(name).width + 10;
      const box = { x: X + 8, y: Y - 15, w, h: 15 };
      if (placed.some((p) => !(box.x > p.x + p.w || box.x + box.w < p.x || box.y > p.y + p.h || box.y + box.h < p.y))) continue;
      placed.push(box);
      canvasCtx.globalAlpha = 0.92 * eased;
      canvasCtx.fillStyle = C.fg;
      canvasCtx.fillText(name, X + 11, Y - 3);
    }
    canvasCtx.globalAlpha = 1;
  }

  function setLegend() {
    const swatch = (color, border) =>
      `<span style="display:inline-flex;align-items:center;gap:6px;">` +
      `<span style="width:8px;height:8px;border-radius:50%;` +
      (border ? `border:1px solid ${border}` : `background:${color}`) + `"></span></span>`;
    legend.innerHTML = MOD.map((key, i) =>
      `<span class="hint">${swatch(C.mods[i])}${esc(t(key))} ${counts[i].toLocaleString(LANG === "en" ? "en-US" : "zh-CN")}</span>`
    ).join("") +
      `<span class="hint" title="${esc(t("sp.audioOffHint"))}">${swatch("", C.muted)}${esc(t("sp.audio"))} 0 · ${esc(t("sp.audioOff"))}</span>` +
      `<span class="hint">${swatch(C.s1)}${esc(t("sp.lit"))}</span>`;
    note.textContent = t("sp.note");
    const projection = payload.projection || {};
    const bits = [t("sp.projection", {
      profile: projection.profile_id || "—",
      at: projection.created_at || "—",
      algo: projection.algo || "—",
    })];
    if (projection.sampled) {
      bits.push(t("sp.sampled", {
        shown: projection.point_count, total: projection.source_count || projection.point_count,
      }));
    }
    metaLine.textContent = bits.join(" · ");
  }

  function panorama() {
    cur = -1;
    scores = null;
    anchor = null;
    hits = [];
    anim = 1;
    tip.hidden = true;
    readout.textContent = t("sp.readoutIdle", {
      n: payload.projection.point_count.toLocaleString(LANG === "en" ? "en-US" : "zh-CN"),
      clusters: (payload.clusters || []).length,
    });
    draw();
  }

  async function runQuery(text) {
    const query = String(text || "").trim();
    if (!query) return;
    readout.textContent = t("sp.loading");
    let result;
    try {
      result = await searchSpace({
        modality: "text", text: query, top_k: 10, lang: LANG,
      });
    } catch (err) {
      readout.textContent = `${t("sp.failed")} · ${err.message || ""}`;
      return;
    }
    if (!result || result.status) {
      // 服务端返回的是空/过期状态（不是检索结果）
      readout.textContent = result && result.status === "stale" ? t("sp.stale") : t("sp.missing");
      return;
    }
    const block = result.space || {};
    if (block.degraded) {
      readout.textContent = t("sp.readoutDegraded", {
        q: query, reason: block.degraded_reason || "—",
      });
      return;
    }
    scores = new Map((block.scores || []).map(([rid, value]) => [rid, value]));
    anchor = block.anchor || null;
    hits = (result.hits || []).map((hit) => hit);
    prepare();
    cur = 0;
    anim = 0;
    cancelAnimationFrame(raf);
    const start = performance.now();
    const step = (now) => {
      anim = Math.min(1, (now - start) / 420);
      draw();
      if (anim < 1) raf = requestAnimationFrame(step);
    };
    if (reduced) { anim = 1; draw(); } else { raf = requestAnimationFrame(step); }

    const stats = block.stats || {};
    readout.textContent = t("sp.readout", {
      q: query,
      max: Number(stats.max || 0).toFixed(3),
      p90: Number(stats.p90 || 0).toFixed(3),
      margin: Number(stats.margin || 0).toFixed(3),
      hits: hits.length,
    }) + (hits.length ? ` · ${t("sp.jumpHint")}` : ` · ${t("sp.noHits")}`);
  }

  shell.querySelector("#space-go").addEventListener("click", () => runQuery(input.value));
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); runQuery(input.value); }
  });
  shell.querySelector("#space-pano").addEventListener("click", panorama);

  /* 点击标注附近的命中点 → 跳到播放器对应时刻 */
  canvas.addEventListener("click", (e) => {
    if (!hits.length) return;
    const rect = canvas.getBoundingClientRect();
    const mx = e.clientX - rect.left, my = e.clientY - rect.top;
    const ranked = marked(6);
    for (const i of ranked) {
      if (Math.hypot(SX[i] - mx, SY[i] - my) <= 12) {
        const recordId = points[i][0];
        const hit = hits.find((item) => item.record_id === recordId)
          || hits.find((item) => item.video_id === points[i][5] && item.t_start === points[i][4])
          || hits[0];
        if (hit && hit.video_id) {
          const at = hit.t_start || 0;
          location.href = `library.html?id=${encodeURIComponent(hit.video_id)}&t=${encodeURIComponent(at)}`;
        }
        return;
      }
    }
  });

  let drag = null;
  canvas.addEventListener("pointerdown", (e) => {
    drag = { x: e.clientX, y: e.clientY, px: panX, py: panY };
    canvas.setPointerCapture(e.pointerId);
  });
  canvas.addEventListener("pointermove", (e) => {
    if (drag) {
      panX = drag.px + (e.clientX - drag.x);
      panY = drag.py + (e.clientY - drag.y);
      draw();
      return;
    }
    if (cur < 0) return;
    const rect = canvas.getBoundingClientRect();
    const mx = e.clientX - rect.left, my = e.clientY - rect.top;
    let best = -1, bestD = 90;
    for (let i = 0; i < N; i++) {
      const dx = SX[i] - mx, dy = SY[i] - my;
      const dd = dx * dx + dy * dy;
      if (dd < bestD) { bestD = dd; best = i; }
    }
    if (best >= 0) {
      const point = points[best];
      const score = scores ? scores.get(point[0]) : null;
      tip.hidden = false;
      tip.textContent = `${pick(payload.titles[point[6]] || "")}`
        + (point[4] ? ` · t=${Number(point[4]).toFixed(1)}s` : "")
        + (score !== null && score !== undefined ? ` · ${(score / 100).toFixed(3)}` : "");
      tip.style.left = `${Math.min(W - tip.offsetWidth - 8, Math.max(8, mx + 12))}px`;
      tip.style.top = `${Math.min(H - tip.offsetHeight - 8, Math.max(8, my - tip.offsetHeight - 10))}px`;
    } else {
      tip.hidden = true;
    }
  });
  const stop = () => { drag = null; };
  canvas.addEventListener("pointerup", stop);
  canvas.addEventListener("pointercancel", stop);
  canvas.addEventListener("pointerleave", () => { tip.hidden = true; });
  canvas.addEventListener("dblclick", () => { k = 1; panX = 0; panY = 0; draw(); });
  canvas.addEventListener("wheel", (e) => {
    e.preventDefault();
    const rect = canvas.getBoundingClientRect();
    const mx = e.clientX - rect.left - W / 2, my = e.clientY - rect.top - H / 2;
    const nk = Math.min(14, Math.max(0.7, k * Math.exp(-e.deltaY * 0.0015)));
    const r = nk / k;
    panX = mx - (mx - panX) * r;
    panY = my - (my - panY) * r;
    k = nk;
    draw();
  }, { passive: false });

  new ResizeObserver(() => size()).observe(stage);
  size();
  setLegend();
  panorama();

  const preset = new URLSearchParams(location.search).get("q");
  if (preset) {
    input.value = preset;
    await runQuery(preset);
  }
}
