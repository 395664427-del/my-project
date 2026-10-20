/* ============================================================================
   检索结果视图：时间轴视图（默认）/ 地图视图（无位置元数据时如实说明）
   对应规格：US3 / FR-003（条目字段）·FR-004（一键转分析）·FR-005（双视图）
            ·FR-006（空态与放宽建议）·FR-007（任务内范围）·FR-008（状态保持）
   诚实边界：本页的匹配是**对已加载产物做关键词过滤**，不是语义检索；
            相似度分数由 004 定义，此处标注为「关键词命中（非相似度）」。
   ========================================================================== */
import { t, registerDict, LANG } from "../i18n.js";
import { listTasks, Store } from "../api.js?v=20261020j";
import { fmtClock, fmtRelative } from "../format.js";
import { esc, icon, pill, card, empty, notice, pageHead, kv } from "../ui.js";

registerDict({
  zh: {
    "sr.title": "检索",
    "sr.sub": "在已分析产物内检索片段",
    "sr.modeText": "以文搜视频",
    "sr.modeImage": "以图搜视频",
    "sr.modeVideo": "以视频搜视频",
    "sr.placeholder": "描述画面，例如：低速剐蹭 疑似接触",
    "sr.go": "检索",
    "sr.scope": "范围",
    "sr.scopeAll": "全部任务",
    "sr.scopeTask": "任务内",
    "sr.view.timeline": "时间轴视图",
    "sr.view.map": "地图视图",
    "sr.results": "{n} 条命中",
    "sr.result.score": "关键词命中（非相似度）",
    "sr.result.source": "来源",
    "sr.result.open": "打开该时刻",
    "sr.result.analyze": "对此片段发起分析",
    "sr.result.frames": "帧引用",
    "sr.empty": "没有命中",
    "sr.emptyHint": "试试：换措辞（同义词）、改用其它检索模态、或清除任务范围限制。",
    "sr.relax": "放宽建议",
    "sr.relax1": "换成更朴素的词（如「车 碰」而不是「追尾剐蹭」）",
    "sr.relax2": "把范围放宽到全部任务",
    "sr.relax3": "改用事件类型名（碰撞 / 险情 / 异常停车）",
    "sr.map.none": "本批结果没有位置元数据，地图视图不可用",
    "sr.map.noneHint": "位置字段尚未接入（摄像机点位 / 经纬度属 004 检索子系统）。按 FR-005，无位置元数据时必须明确说明，不得显示空白地图。",
    "sr.map.when": "当结果带位置元数据时，此处显示空间聚合视图",
    "sr.analyze.note": "「对此片段发起分析」<b>尚未接线</b>（检索→任务联动属 004）；本页提供跳转到该时刻与复制时间范围。",
    "sr.analyze.copied": "已复制时间范围",
    "sr.kw.hint": "匹配范围：事件类型名、实体锚定描述、模型原话、报告片段标题。",
    "sr.img.hint": "以图搜需要先由 004 建立索引（本预览无索引可查）。",
  },
  en: {
    "sr.title": "Search",
    "sr.sub": "Find clips inside analysed artifacts",
    "sr.modeText": "Text-to-video",
    "sr.modeImage": "Image-to-video",
    "sr.modeVideo": "Video-to-video",
    "sr.placeholder": "Describe the scene, e.g. low-speed scrape suspected contact",
    "sr.go": "Search",
    "sr.scope": "Scope",
    "sr.scopeAll": "All tasks",
    "sr.scopeTask": "In task",
    "sr.view.timeline": "Timeline view",
    "sr.view.map": "Map view",
    "sr.results": "{n} hits",
    "sr.result.score": "keyword hit (not a similarity score)",
    "sr.result.source": "Source",
    "sr.result.open": "Open at this moment",
    "sr.result.analyze": "Analyse this clip",
    "sr.result.frames": "Frame refs",
    "sr.empty": "No hits",
    "sr.emptyHint": "Try different wording (synonyms), another retrieval mode, or clear the task scope.",
    "sr.relax": "Relaxation suggestions",
    "sr.relax1": "Use plainer words (e.g. 'car hit' instead of 'rear-end scrape')",
    "sr.relax2": "Widen the scope to all tasks",
    "sr.relax3": "Search by event type name (collision / near-miss / abnormal stop)",
    "sr.map.none": "This result set has no location metadata; the map view is unavailable",
    "sr.map.noneHint": "Location fields are provided by 003/004 (camera site / lat-lon). Per FR-005, absence must be stated explicitly — never show an empty map.",
    "sr.map.when": "When results carry location metadata, a spatial aggregation view appears here",
    "sr.analyze.note": "The submit API behind 'Analyse this clip' is defined by 003; this preview only offers jumping to the moment and copying the time range.",
    "sr.analyze.copied": "Time range copied",
    "sr.kw.hint": "Match scope: event type names, entity anchoring descriptions, model quotes, report section titles.",
    "sr.img.hint": "Image search needs an index built by 004 (this preview has no index).",
  },
});

export async function view(ctx) {
  ctx.setTitle(t("sr.title"), t("sr.sub"));
  const params = new URLSearchParams(location.search);
  const mode = params.get("mode") || "text";
  let q = params.get("q") || "";
  let scope = params.get("id") || "all";
  let viewMode = localStorage.getItem("panoptes.search.view") || "timeline";
  const tasks = await listTasks();

  function search() {
    const needle = q.trim().toLowerCase();
    if (!needle) return [];
    const out = [];
    for (const task of tasks) {
      if (scope !== "all" && task.id !== scope) continue;
      const evs = (task.detailEvents || []);
      // 事件级匹配：任务摘要里没有完整事件体，这里用摘要 + 任务级关键词
      const haystacks = [
        { where: "task", text: `${task.video.name} ${task.id} ${task.scenario_pack}` },
      ];
      for (const ev of evs) {
        haystacks.push({
          where: "event", ev,
          text: `${ev.name_zh} ${ev.name_en} ${(ev.entities || []).map((e) => e.desc).join(" ")} ${(ev.evidence?.model_quotes || []).join(" ")} ${ev.rationale || ""}`,
        });
      }
      for (const h of haystacks) {
        if (h.text.toLowerCase().includes(needle)) out.push({ task, ...h });
      }
    }
    return out;
  }

  async function run() {
    // 事件体在详情接口里，按需拉取（本地预览数据量小，直接全量拉）
    for (const task of tasks) {
      if (task.detailEvents === undefined) {
        try {
          const detail = await (await import("../api.js")).getTask(task.id);
          task.detailEvents = detail.pkg?.events || [];
        } catch { task.detailEvents = []; }
      }
    }
    const hits = search();
    render(hits);
  }

  function hitCard(h) {
    if (h.where === "task") {
      return `<div class="card pad" style="margin-bottom:10px;">
        ${pill(esc(t("sr.result.source")), "grey")} <span class="strong">${esc(h.task.video.name)}</span>
        <span class="hint">· ${esc(h.task.id)}</span>
        <div style="margin-top:8px;"><a class="btn sm ghost" href="task.html?id=${encodeURIComponent(h.task.id)}">${esc(t("common.viewDetail"))}</a></div>
      </div>`;
    }
    const ev = h.ev;
    const task = h.task;
    return `<div class="card pad" style="margin-bottom:10px;">
      <div class="row wrap" style="gap:8px;">
        ${pill(esc(LANG === "zh" ? ev.name_zh : ev.name_en), ev.label === "near_miss" ? "amber" : "red")}
        ${pill(esc(ev.state === "suspected" ? t("ev.state.suspected") : t("ev.state.confirmed")),
      ev.state === "suspected" ? "amber" : "green")}
        <span class="mono hint">${fmtClock(ev.t_start)} – ${fmtClock(ev.t_end)}</span>
        <span class="hint">${esc(t("sr.result.score"))}</span>
      </div>
      <div class="hint" style="margin-top:8px;">${esc((ev.entities || []).map((e) => e.desc).join(" · ") || "—")}</div>
      <div class="hint" style="margin-top:6px;">${esc(t("sr.result.source"))}：
        <a href="task.html?id=${encodeURIComponent(task.id)}">${esc(task.video.name)}</a>
        （${esc(task.scenario_pack)}）</div>
      <div class="row wrap" style="gap:8px;margin-top:10px;">
        <a class="btn sm" href="task.html?id=${encodeURIComponent(task.id)}">${esc(t("sr.result.open"))}</a>
        <button class="btn sm ghost" data-copy="${ev.t_start}-${ev.t_end}">${esc(t("sr.result.analyze"))}</button>
        <span class="hint">${esc(t("sr.analyze.note"))}</span>
      </div>
    </div>`;
  }

  function render(hits) {
    const timeline = hits.length ? `
      <div class="stack" style="gap:0;">
        ${Object.entries(hits.reduce((a, h) => {
        (a[h.task.id] = a[h.task.id] || { task: h.task, items: [] }).items.push(h);
        return a;
      }, {})).map(([, group]) => `
          <div style="margin-bottom:16px;">
            <div class="row" style="gap:8px;margin-bottom:8px;">
              <span class="section-title">${esc(group.task.video.name)}</span>
              <span class="hint">${esc(group.task.id)} · ${group.items.length} ${esc(t("sr.results", { n: "" }).trim())}</span>
            </div>
            <div class="timeline-list">
              ${group.items.map((h) => h.where === "event" ? `
                <div class="row" style="gap:8px;">
                  <span class="mono hint" style="width:104px;">${fmtClock(h.ev.t_start)}</span>
                  <div style="flex:1;">${hitCard(h)}</div>
                </div>` : `<div class="hint" style="margin-bottom:8px;">${hitCard(h)}</div>`).join("")}
            </div>
          </div>`).join("")}
      </div>` : empty(esc(t("sr.empty")), esc(t("sr.emptyHint")), "search");

    ctx.main.innerHTML = `
      ${pageHead(esc(t("sr.title")), esc(t("sr.sub")))}
      ${card("", `
        <div class="row wrap" style="gap:10px;">
          <div class="srch" style="flex:1;min-width:280px;">${icon("search", { size: 15 })}
            <input id="sr-q" placeholder="${esc(t("sr.placeholder"))}" value="${esc(q)}"></div>
          <select id="sr-scope" style="width:200px;">
            <option value="all" ${scope === "all" ? "selected" : ""}>${esc(t("sr.scopeAll"))}</option>
            ${tasks.map((x) => `<option value="${esc(x.id)}" ${scope === x.id ? "selected" : ""}>${esc(x.video.name)}</option>`).join("")}
          </select>
          <button class="btn primary" id="sr-go">${esc(t("sr.go"))}</button>
        </div>
        <div class="row wrap" style="gap:8px;margin-top:10px;">
          ${[["text", "sr.modeText"], ["image", "sr.modeImage"], ["video", "sr.modeVideo"]].map(([k, key]) =>
        `<button class="btn sm ${mode === k ? "primary" : ""}" data-mode="${k}">${esc(t(key))}</button>`).join("")}
          <div class="spacer"></div>
          ${[["timeline", "sr.view.timeline"], ["map", "sr.view.map"]].map(([k, key]) =>
          `<button class="btn sm ${viewMode === k ? "primary" : ""}" data-view="${k}">${esc(t(key))}</button>`).join("")}
        </div>
        <div class="hint" style="margin-top:10px;">${esc(t("sr.kw.hint"))}</div>`)}
      ${viewMode === "map"
        ? card(t("sr.view.map"), notice(`${esc(t("sr.map.none"))}
            <div class="hint" style="margin-top:6px;">${esc(t("sr.map.noneHint"))}</div>
            <div class="hint" style="margin-top:6px;">${esc(t("sr.map.when"))}</div>`, "warn"))
        : card(t("sr.results", { n: hits.length }), timeline, {
          right: `<button class="btn sm ghost" id="sr-clear">${esc(t("common.filter"))}</button>`,
        })}
      <div class="hint">${esc(t("ov.modeHint"))}${Store.mode === "demo" ? " · " + esc(t("common.banner.demo").replace(/<[^>]+>/g, "")) : ""}</div>`;

    const qInput = ctx.main.querySelector("#sr-q");
    qInput.onkeydown = (e) => { if (e.key === "Enter") { q = qInput.value; history.replaceState(null, "", `?q=${encodeURIComponent(q)}&mode=${mode}`); run(); } };
    ctx.main.querySelector("#sr-go").onclick = () => { q = qInput.value; history.replaceState(null, "", `?q=${encodeURIComponent(q)}&mode=${mode}`); run(); };
    ctx.main.querySelector("#sr-scope").onchange = (e) => { scope = e.target.value; run(); };
    ctx.main.querySelectorAll("[data-mode]").forEach((b) => {
      b.onclick = () => {
        if (b.dataset.mode !== "text") { ctx.notice(`${esc(t("sr.img.hint"))}`, "warn"); return; }
        location.href = `search.html?q=${encodeURIComponent(q)}`;
      };
    });
    ctx.main.querySelectorAll("[data-view]").forEach((b) => {
      b.onclick = () => { viewMode = b.dataset.view; localStorage.setItem("panoptes.search.view", viewMode); render(hits); };
    });
    const clear = ctx.main.querySelector("#sr-clear");
    if (clear) clear.onclick = () => { q = ""; qInput.value = ""; run(); };
    ctx.main.querySelectorAll("[data-copy]").forEach((b) => {
      b.onclick = async () => {
        await navigator.clipboard.writeText(b.dataset.copy).catch(() => { });
        b.textContent = t("sr.analyze.copied");
      };
    });
  }

  await run();
}
