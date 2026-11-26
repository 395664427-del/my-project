/* 040 电影叙事索引 · 工作台视图（shell 内）
   ---------------------------------------------------------------
   数据：/api/film/index?film=<id> 与 /api/film/ask（见 scripts/film_studio_server.py）。
   纪律：没有索引就显示「索引未就绪」，不渲染演示数据；模型不可用时如实说，
   引用必须可点回具体场景行。 */

const PAGE = 60;
const CARD = { ok: "已出卡", parse_failed: "解析失败", unreviewed: "未出卡",
               low_evidence: "证据不足", degraded_skipped: "降级跳过" };
/* 本地 studio 工具的 film id ↔ 平台 video_id；平台端点使用后者。 */
const FILM_VIDEO = { qczg: "v_qczg", xcw: "v_xcw", lsj: "v_lsj" };
const VIDEO_FILM = Object.fromEntries(
  Object.entries(FILM_VIDEO).map(([film, video]) => [video, film]));
const fmt = (s) => {
  const t = Math.round(s);
  return `${Math.floor(t / 3600)}:${String(Math.floor(t % 3600 / 60)).padStart(2, "0")}:${String(t % 60).padStart(2, "0")}`;
};

const CSS = `
.fs-ask{background:#fff;border-radius:14px;padding:12px;margin-bottom:14px;box-shadow:0 1px 2px rgba(16,24,40,.06)}
.fs-ask textarea{width:100%;min-height:56px;border:1px solid rgba(16,24,40,.12);border-radius:10px;padding:9px;font:inherit;resize:vertical}
.fs-row{display:flex;gap:8px;align-items:center;margin-top:8px;flex-wrap:wrap}
.fs-go{padding:8px 16px;border:0;border-radius:10px;background:#0A59F7;color:#fff;font-weight:600;cursor:pointer}
.fs-go[disabled]{opacity:.5;cursor:default}
.fs-hint{color:#667085;font-size:11.5px}
.fs-ans{background:#fff;border-radius:14px;padding:14px;margin-bottom:14px;display:none}
.fs-ans h3{margin:0 0 6px;font-size:13px}
.fs-ans pre{white-space:pre-wrap;margin:0;font:inherit}
.fs-cites{display:flex;flex-wrap:wrap;gap:6px;margin-top:10px}
.fs-cite{background:#E9F0FE;color:#0A59F7;border-radius:999px;padding:3px 9px;font-size:11.5px;cursor:pointer}
.fs-ev{display:flex;gap:8px;margin-top:10px;flex-wrap:wrap}
.fs-ev img{width:150px;border-radius:8px;border:1px solid rgba(16,24,40,.1)}
.fs-kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(130px,1fr));gap:9px;margin-bottom:12px}
.fs-kpi{background:#fff;border-radius:12px;padding:9px 11px;box-shadow:0 1px 2px rgba(16,24,40,.05)}
.fs-kpi b{display:block;font-size:18px;font-variant-numeric:tabular-nums}
.fs-kpi span{color:#667085;font-size:11px}
.fs-rel{background:#fff;border-radius:14px;padding:12px 14px;margin-bottom:14px}
.fs-rel text{font-size:10px;fill:#475467}
.fs-rel .lg{font-size:10px;fill:#98A2B3}
.fs-tbl-wrap{overflow-x:auto;border-radius:12px}
.fs-tbl{border-collapse:collapse;width:100%;min-width:1120px;background:#fff;border-radius:12px}
.fs-tbl td:nth-child(7){max-width:520px}
.fs-tbl .fs-card{white-space:nowrap}
.fs-tbl th,.fs-tbl td{padding:6px 9px;border-bottom:1px solid rgba(16,24,40,.07);text-align:left;vertical-align:top}
.fs-tbl th{background:#EEF1F6;font-size:12px;position:sticky;top:0}
.fs-tbl td img{width:96px;border-radius:6px;display:block}
.fs-tbl .m{font-family:ui-monospace,Menlo,monospace;font-size:11.5px}
.fs-inf{background:#E9F0FE;color:#0A59F7;font-size:10px;padding:1px 5px;border-radius:999px;margin-left:3px}
.fs-st{font-size:11.5px;color:#2E7D32}
.fs-chip{border:1px solid rgba(16,24,40,.16);background:#fff;color:#344054;border-radius:999px;
  padding:3px 12px;font-size:12px;cursor:pointer}
.fs-chip.on{background:#0A59F7;border-color:#0A59F7;color:#fff}
.fs-anno{position:relative;width:96px;border-radius:6px;overflow:hidden;display:block;background:#0F172A}
.fs-anno img{width:100%;display:block}
.fs-anno svg{position:absolute;inset:0;width:100%;height:100%;pointer-events:none}
.fs-anno rect{fill:none;stroke:#E84026;stroke-width:2;vector-effect:non-scaling-stroke}
`;

export async function view(ctx) {
  ctx.setTitle("电影叙事索引", "Film narrative index");
  ctx.main.innerHTML = `
    <style>${CSS}</style>
    <div class="fs-row" style="margin-bottom:10px">
      <select id="fsFilm" style="padding:5px 8px;border-radius:8px;border:1px solid rgba(16,24,40,.14)">
        <option value="qczg">青春之歌 1959</option>
        <option value="xcw">小城之春 1948</option>
        <option value="lsj">刘三姐 1960（过切修复后）</option>
      </select>
      <span class="fs-hint" id="fsMeta">加载中…</span>
    </div>
    <div class="fs-ask">
      <div class="fs-row" style="margin-bottom:8px">
        <button class="fs-chip on" data-mode="ask">问答</button>
        <button class="fs-chip" data-mode="narrate">解说</button>
        <span class="fs-hint">问答＝就索引提问；解说＝影评式三段解说（含推断标记）</span>
      </div>
      <textarea id="fsQ" placeholder="下达指令，例如：第 3 幕里发生了什么？／找出所有在室内且有两个人出现的场景／第 20 分钟左右在做什么？"></textarea>
      <div class="fs-row"><button class="fs-go" id="fsGo">分析</button><span class="fs-hint" id="fsSt"></span></div>
    </div>
    <div class="fs-ans" id="fsAns"><h3 id="fsAnsTitle">分析结果（引用可点击定位）</h3><pre id="fsAText"></pre>
      <div class="fs-cites" id="fsCites"></div><div class="fs-ev" id="fsEv"></div></div>
    <div class="fs-kpis" id="fsKpis"></div>
    <div class="fs-rel" id="fsRel" style="display:none">
      <h3 style="margin:0 0 6px;font-size:13px">角色关系（仅三类边，权重=共现/同镜头/相邻次数；<b>不含亲缘、动机、身份</b>）</h3>
      <svg id="fsRelSvg" width="100%" height="420" viewBox="0 0 900 420"></svg>
    </div>
    <div class="fs-tbl-wrap"><table class="fs-tbl"><thead><tr><th>帧</th><th>幕</th><th>开始</th><th>时长</th>
      <th>地点（推断）</th><th>在场角色</th><th>在做什么</th><th>卡片</th></tr></thead>
      <tbody id="fsRows"></tbody></table></div>
    <div class="fs-hint" id="fsFoot" style="margin-top:12px"></div>`;

  const $ = (id) => ctx.main.querySelector("#" + id);
  let D = null;
  let ACT_NO = {};
  let SCENE_BY_ID = {};   // act_id → "第N幕"（按时间序 1-based，避免直接显示 id 末四位）
  let shown = PAGE;
  let ASK_MODE = "ask";

  ctx.main.querySelectorAll("[data-mode]").forEach((chip) => {
    chip.onclick = () => {
      ASK_MODE = chip.dataset.mode;
      ctx.main.querySelectorAll("[data-mode]").forEach((item) =>
        item.classList.toggle("on", item === chip));
      $("fsAnsTitle").textContent = ASK_MODE === "narrate"
        ? "影评式解说（含推断）" : "分析结果（引用可点击定位）";
      $("fsGo").textContent = ASK_MODE === "narrate" ? "生成解说" : "分析";
    };
  });

  /* 证据帧 + person 检测框叠加：框坐标是原图像素，按 viewBox 等比缩放；
     鼠标悬停显示置信度。只画检测框，不画人脸/身份。 */
  function frameCell(s) {
    const anno = (s.annotations || [])[0];
    if (!anno || !anno.frame_w || !anno.frame_h) {
      return s.evidence ? `<img src="${s.evidence}" loading="lazy" alt="证据帧">` : "—";
    }
    const frameUrl = anno.frame_url || anno.frame;
    const boxes = (anno.boxes || []).map((b) =>
      `<rect x="${b.x}" y="${b.y}" width="${b.w}" height="${b.h}">` +
      `<title>person · conf ${Number(b.conf || 0).toFixed(2)}</title></rect>`).join("");
    return `<span class="fs-anno"><img src="${frameUrl}" loading="lazy" alt="证据帧">` +
      `<svg viewBox="0 0 ${anno.frame_w} ${anno.frame_h}" preserveAspectRatio="none" ` +
      `aria-hidden="true">${boxes}</svg></span>`;
  }

  function render() {
    if (!D) return;
    const cov = D.coverage || {};
    const tok = (D.cost || {}).token || {};
    const total = D.scenes_total ?? (D.scenes || []).length;
    $("fsMeta").textContent =
      `${D.title || D.video_id || ""} · 数据源：${D.source || "?"} · 指纹 ${D.fingerprint || "—"} · ` +
      `${cov.shots_total || "?"} 镜头 · 共 ${total} 场景（本次返回 ${(D.scenes || []).length}）`;
    ACT_NO = {};
    (D.acts || []).forEach((a, i) => { ACT_NO[a.act_id] = `第${i + 1}幕`; });
    SCENE_BY_ID = {};
    (D.scenes || []).forEach((x) => { SCENE_BY_ID[x.scene_id] = x; });
    $("fsKpis").innerHTML = [
      ["镜头", cov.shots_total], ["场景", (D.scenes || []).length],
      ["角色簇", (D.characters || []).length], ["幕", (D.acts || []).length],
      ["卡片 ok", cov.cards_ok || 0],
      ["token（实测）", (tok.measured_in || tok.measured_out)
        ? `${(tok.measured_in || 0).toLocaleString()}+${(tok.measured_out || 0).toLocaleString()}`
        : "未记录"],
    ].map(([k, v]) => `<div class="fs-kpi"><b>${v ?? "?"}</b><span>${k}</span></div>`).join("");
    const withAnno = D.scenes.some((s) => (s.annotations || []).length > 0);
    $("fsRows").innerHTML = D.scenes.slice(0, shown).map((s) => {
      const st = CARD[s.card_status] || s.card_status;
      return `<tr data-scene="${s.scene_id}"><td>${frameCell(s)}</td>
        <td class="m">${ACT_NO[s.act_id] || "—"}</td>
        <td class="m">${fmt(s.t_start)}</td><td class="m">${Math.round(s.t_end - s.t_start)}s</td>
        <td>${s.place_zh || "—"}${s.place_inferred ? '<span class="fs-inf">推断</span>' : ""}</td>
        <td>${(s.characters || []).join("、") || "—"}</td>
        <td>${s.action_zh || "—"}</td><td class="fs-st fs-card">${st}</td></tr>`;
    }).join("");
    renderRelations();
    $("fsFoot").textContent =
      `${(D.honesty || {}).note || "无对白、无人工 GT；框为 person 检测框，非身份认定"}` +
      ` · 共 ${total} 场景，显示 ${Math.min(shown, D.scenes.length)} 条` +
      (withAnno
        ? " · 红框为 person 检测框（含置信度 tooltip），非身份认定；仅小城之春 1948 已产出检测框"
        : " · 本页无标注框（仅小城之春 1948 已产出 person 检测框）");
  }

  /* 平台载荷 → 页面内部形状（角色对象转标签、annotations 提供 frame_url）。 */
  function adaptPlatform(p) {
    const coverage = (p.index && p.index.coverage) || {};
    const cost = (p.index && p.index.cost) || {};
    return {
      title: p.video_id, video_id: p.video_id, fingerprint: p.index && p.index.fingerprint,
      coverage, cost, acts: p.acts || [], scenes_total: p.scenes_total,
      characters: p.characters || [], honesty: null,
      scenes: (p.scenes || []).map((s) => ({
        ...s,
        characters: (s.characters || []).map((c) =>
          (typeof c === "string" ? c : (c.label_zh || c.character_id || ""))),
        evidence: ((s.annotations || [])[0] || {}).frame_url || "",
      })),
    };
  }

  /* 本地 studio 载荷 → 同一形状（annotations 的 frame 转成 frame_url）。 */
  function adaptLocal(p) {
    return {
      ...p,
      scenes_total: (p.scenes || []).length,
      scenes: (p.scenes || []).map((s) => ({
        ...s,
        annotations: (s.annotations || []).map((a) => ({ ...a, frame_url: a.frame_url || a.frame })),
      })),
    };
  }

  async function populateFilms() {
    const sel = $("fsFilm");
    const fallback = [["qczg", "青春之歌 1959"], ["xcw", "小城之春 1948"],
                      ["lsj", "刘三姐 1960（过切修复后）"]];
    let options = [];
    try {
      const r = await fetch("/api/videos", { credentials: "same-origin" });
      if (r.ok) {
        const data = await r.json();
        const videos = (data.videos || []).slice(0, 30);
        const probes = await Promise.all(videos.map(async (v) => {
          try {
            const res = await fetch(`/api/videos/${encodeURIComponent(v.id)}/film-index?limit=1`,
                                    { credentials: "same-origin" });
            if (!res.ok) return null;
            const payload = await res.json();
            if (!payload.index) return null;
            const film = VIDEO_FILM[v.id];
            return [film || v.id, `${v.name || v.id}（${v.id}）`];
          } catch (e) { return null; }
        }));
        options = probes.filter(Boolean);
      }
    } catch (e) { options = []; }
    if (!options.length) options = fallback;
    sel.innerHTML = options.map(([value, label]) =>
      `<option value="${value}">${label}</option>`).join("");
  }


  function renderRelations() {
    const rels = D.relations || [];
    const chars = D.characters || [];
    const box = $("fsRel");
    if (!rels.length || !chars.length) { box.style.display = "none"; return; }
    box.style.display = "block";
    const W = 900, H = 420, cx = W / 2, cy = H / 2 - 12, R = 150;
    const nodes = chars.slice(0, 20);
    const pos = {};
    nodes.forEach((c, i) => {
      const a = (2 * Math.PI * i) / nodes.length - Math.PI / 2;
      pos[c.character_id] = { x: cx + R * Math.cos(a), y: cy + R * Math.sin(a), label: c.label_zh };
    });
    const maxW = Math.max(...rels.map((r) => r.weight || 1), 1);
    const line = (r) => {
      const a = pos[r.source_id], b = pos[r.target_id];
      if (!a || !b) return "";
      const w = 0.6 + 2.6 * ((r.weight || 1) / maxW);
      const dash = r.rel_type === "SAME_SHOT" ? "4 3" : r.rel_type === "ADJACENT" ? "1.5 3" : "";
      return `<line x1="${a.x.toFixed(1)}" y1="${a.y.toFixed(1)}" x2="${b.x.toFixed(1)}" y2="${b.y.toFixed(1)}"
        stroke="${r.rel_type === "SAME_SHOT" ? "#ED6F21" : r.rel_type === "ADJACENT" ? "#98A2B3" : "#0A59F7"}"
        stroke-width="${w.toFixed(2)}" stroke-dasharray="${dash}" opacity=".55">
        <title>${r.rel_type} ${r.weight}</title></line>`;
    };
    const dot = (id) => {
      const p = pos[id];
      return `<circle cx="${p.x.toFixed(1)}" cy="${p.y.toFixed(1)}" r="7" fill="#0A59F7" opacity=".85"></circle>
        <text x="${(p.x + 11).toFixed(1)}" y="${(p.y + 4).toFixed(1)}">${(p.label || id).slice(0, 10)}</text>`;
    };
    $("fsRelSvg").innerHTML = rels.map(line).join("") + nodes.map((c) => dot(c.character_id)).join("")
      + `<g><line x1="16" y1="400" x2="46" y2="400" stroke="#0A59F7" stroke-width="2"/>
           <text class="lg" x="52" y="404">CO_OCCURS 同场景</text>
         <line x1="160" y1="400" x2="190" y2="400" stroke="#ED6F21" stroke-width="2" stroke-dasharray="4 3"/>
           <text class="lg" x="196" y="404">SAME_SHOT 同镜头</text>
         <line x1="310" y1="400" x2="340" y2="400" stroke="#98A2B3" stroke-width="2" stroke-dasharray="1.5 3"/>
           <text class="lg" x="346" y="404">ADJACENT 相邻场景</text>
         <text class="lg" x="500" y="404">边宽=weight（${rels.length} 条边 / ${nodes.length} 个角色）</text></g>`;
  }

  async function load(film) {
    const videoId = FILM_VIDEO[film] || film;
    $("fsMeta").textContent = "加载索引…";
    let data = null;
    let source = "";
    try {
      const r = await fetch(
        `/api/videos/${encodeURIComponent(videoId)}/film-index?limit=200`,
        { credentials: "same-origin" });
      if (r.ok) {
        const payload = await r.json();
        if (payload.index && Array.isArray(payload.scenes)) {
          data = adaptPlatform(payload);
          source = "平台 API";
        }
      }
    } catch (e) { /* 平台不可用 → 回退本地工具 */ }
    if (!data) {
      try {
        const r = await fetch(`/api/film/index?film=${encodeURIComponent(film)}`,
                              { credentials: "same-origin" });
        if (r.ok) {
          data = adaptLocal(await r.json());
          source = "本地工具（回退）";
        }
      } catch (e) { /* 两边都没有 */ }
    }
    if (!data) {
      D = null;
      $("fsMeta").textContent = "索引未就绪：平台 API 与本地工具都不可用";
      $("fsRows").innerHTML = "";
      $("fsKpis").innerHTML = "";
      return;
    }
    data.source = source;
    D = data;
    shown = PAGE;
    render();
  }

  $("fsFilm").onchange = (e) => load(e.target.value);
  $("fsGo").onclick = async () => {
    const q = $("fsQ").value.trim();
    if (!q) return;
    const btn = $("fsGo");
    btn.disabled = true;
    $("fsSt").textContent = "分析中…（真实模型调用）";
    const film = $("fsFilm").value;
    const videoId = FILM_VIDEO[film] || film;
    let d = null;
    let source = "";
    try {
      const r = await fetch(`/api/videos/${encodeURIComponent(videoId)}/film-index/ask`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        credentials: "same-origin",
        body: JSON.stringify({ question: q, mode: ASK_MODE }),
      });
      if (r.ok) { d = await r.json(); source = "平台 API"; }
    } catch (e) { /* 平台不可用 → 回退本地工具 */ }
    if (!d) {
      try {
        const r = await fetch("/api/film/ask", {
          method: "POST", headers: { "Content-Type": "application/json" },
          credentials: "same-origin",
          body: JSON.stringify({ film, question: q, mode: ASK_MODE }),
        });
        if (r.ok) { d = await r.json(); source = "本地工具"; }
      } catch (e) { d = null; }
    }
    if (!d) {
      $("fsAns").style.display = "block";
      $("fsAText").textContent = "平台 API 与本地工具都不可用。";
      $("fsCites").innerHTML = "";
      $("fsEv").innerHTML = "";
      $("fsSt").textContent = "";
      btn.disabled = false;
      return;
    }
    $("fsAns").style.display = "block";
    $("fsAnsTitle").textContent = (d.mode || ASK_MODE) === "narrate"
      ? "影评式解说（含推断）" : "分析结果（引用可点击定位）";
    $("fsAText").textContent = d.ok ? d.answer : `模型/数据不可用：${d.error || ""}`;
    $("fsCites").innerHTML = (d.citations || []).map((c) => {
      const span = typeof c.t_start === "number"
        ? `${fmt(c.t_start)}–${fmt(c.t_end)}` : `${c.t_start}–${c.t_end}`;
      const sc = SCENE_BY_ID[c.scene_id];
      const label = `${sc ? (ACT_NO[sc.act_id] || "") + " · " : ""}${span}`;
      return `<span class="fs-cite" data-scene="${c.scene_id}">${label}</span>`;
    }).join("");
      $("fsEv").innerHTML = (d.evidence || []).map((u) => `<img src="${u}" alt="证据帧">`).join("");
      ctx.main.querySelectorAll(".fs-cite").forEach((el) => {
        el.onclick = () => {
          const row = ctx.main.querySelector(`tr[data-scene="${el.dataset.scene}"]`);
          if (row) { row.scrollIntoView({ block: "center" }); row.style.background = "#FDF1E6";
            setTimeout(() => { row.style.background = ""; }, 1600); }
        };
      });
      const status = d.ok
        ? `模型 ${d.model} · 上下文 ${d.context_scenes} 场景 · ${d.input_tokens}+${d.output_tokens} token · 引用 ${(d.citations || []).length} 条`
        : `降级：${d.degraded || "error"} · ${d.error || ""}`;
    $("fsSt").textContent = `${status} ｜ 来源：${source}`;
    btn.disabled = false;
  };

  await populateFilms();
  // ?film=xxx 深链：必须在 populateFilms 之后应用，否则选项重建会把选择重置
  const want = new URLSearchParams(location.search).get("film");
  if (want) { const sel = $("fsFilm"); if ([...sel.options].some((o) => o.value === want)) sel.value = want; }
  await load($("fsFilm").value);
  // ?q=xxx 自动提问：既方便分享"这条回答"，也让无浏览器的验收能截到回答区
  const preQ = new URLSearchParams(location.search).get("q");
  if (preQ) { $("fsQ").value = preQ; await $("fsGo").onclick(); }
}
