/* ============================================================================
   概览 / 检索首屏：四类检索入口平级置顶 + 最近任务
   对应规格：US3 / FR-001·002（入口与约束）、FR-006（空态）、FR-008（状态保持）
   设计基准：design.md §4 需求映射（分区 C 四张平级入口卡）
   ========================================================================== */
import { t, registerDict, LANG } from "../i18n.js?v=20261028a";
import { listTasks, Store, statusLabel } from "../api.js?v=20261118d";
import { fmtDuration, fmtInt, fmtRelative } from "../format.js";
import { esc, icon, pill, stat, card, notice, pageHead, dotPill } from "../ui.js";

registerDict({
  zh: {
    "ov.hero": "今天要看哪段视频？",
    "ov.heroSub": "四类检索平级可用；也可以直接提交一段新视频做分析。",
    "ov.entry.text": "以文搜视频",
    "ov.entry.textDesc": "用自然语言描述画面，命中片段",
    "ov.entry.image": "以图搜视频",
    "ov.entry.imageDesc": "上传截图，匹配相似片段",
    "ov.entry.video": "以视频搜视频",
    "ov.entry.videoDesc": "上传片段，检索相似事件场景",
    "ov.entry.intask": "任务内检索",
    "ov.entry.intaskDesc": "限定在某个任务的产物内查找",
    "ov.entry.available": "可用",
    "ov.entry.pending": "待接入 004",
    "ov.search.placeholder": "描述你要找的画面，例如：白色面包车倒车时剐蹭",
    "ov.search.go": "检索",
    "ov.search.constraint": "输入约束（大小 / 格式）以 003 契约为准；当前为本地预览，检索在已分析产物内做关键词匹配。",
    "ov.upload.hint": "选择文件（本地预览不会上传：入库与匹配由 004 定义）",
    "ov.upload.choose": "选择文件",
    "ov.intask.pick": "选择一个任务",
    "ov.recent": "最近任务",
    "ov.recentEmpty": "还没有任务产物",
    "ov.stat.tasks": "任务总数",
    "ov.stat.events": "事件总数",
    "ov.stat.suspected": "其中疑似",
    "ov.stat.pending": "待执行模型层",
    "ov.quick": "快捷入口",
    "ov.quick.tasks": "全部任务",
    "ov.quick.events": "事件视图",
    "ov.quick.packs": "场景包工作台",
    "ov.quick.obs": "双速模型可观测",
  },
  en: {
    "ov.hero": "Which video do you want to look at?",
    "ov.heroSub": "All four retrieval modes are peers; you can also submit a new video for analysis.",
    "ov.entry.text": "Text-to-video",
    "ov.entry.textDesc": "Describe the scene in natural language",
    "ov.entry.image": "Image-to-video",
    "ov.entry.imageDesc": "Upload a frame, match similar clips",
    "ov.entry.video": "Video-to-video",
    "ov.entry.videoDesc": "Upload a clip, find similar event scenes",
    "ov.entry.intask": "In-task search",
    "ov.entry.intaskDesc": "Search inside one task's artifacts",
    "ov.entry.available": "available",
    "ov.entry.pending": "awaits 004",
    "ov.search.placeholder": "Describe the scene, e.g. white van scraping while reversing",
    "ov.search.go": "Search",
    "ov.search.constraint": "Input constraints (size / format) follow the 003 contract; this local preview matches keywords inside already-analysed artifacts.",
    "ov.upload.hint": "Pick a file (local preview does not upload; ingestion & matching are defined by 004)",
    "ov.upload.choose": "Choose file",
    "ov.intask.pick": "Pick a task",
    "ov.recent": "Recent tasks",
    "ov.recentEmpty": "No artifacts yet",
    "ov.stat.tasks": "Tasks",
    "ov.stat.events": "Events",
    "ov.stat.suspected": "of which suspected",
    "ov.stat.pending": "Model layers pending",
    "ov.quick": "Shortcuts",
    "ov.quick.tasks": "All tasks",
    "ov.quick.events": "Events",
    "ov.quick.packs": "Scenario packs",
    "ov.quick.obs": "Dual-speed observability",
  },
});

export async function view(ctx) {
  ctx.setTitle(t("ov.hero"), t("ov.heroSub"));
  const tasks = await listTasks();
  const totals = tasks.reduce((a, x) => {
    a.events += x.events?.total || 0;
    a.suspected += x.events?.suspected || 0;
    return a;
  }, { events: 0, suspected: 0 });

  const entries = [
    { key: "text", icon: "search", tone: "available" },
    { key: "image", icon: "image", tone: "pending" },
    { key: "video", icon: "video", tone: "pending" },
    { key: "intask", icon: "folder", tone: "available" },
  ];

  ctx.main.innerHTML = `
    ${pageHead(esc(t("ov.hero")), esc(t("ov.heroSub")),
    `<a class="btn sm" href="tasks.html">${esc(t("tasks.title"))}</a>`)}

    <div class="g4" id="ov-entries">
      ${entries.map((e) => `
        <div class="entry" data-entry="${e.key}">
          <div class="ico-wrap">${icon(e.icon, { size: 20 })}</div>
          <div class="t">${esc(t("ov.entry." + e.key))}</div>
          <div class="d">${esc(t("ov.entry." + e.key + "Desc"))}</div>
          <div class="go">${icon("arrowR", { size: 15 })}</div>
          <div style="margin-top:10px;">${pill(
      esc(t("ov.entry." + e.tone)), e.tone === "available" ? "blue" : "amber")}</div>
        </div>`).join("")}
    </div>

    <div class="g4">
      ${stat(esc(t("ov.stat.tasks")), fmtInt(tasks.length))}
      ${stat(esc(t("ov.stat.events")), fmtInt(totals.events))}
      ${stat(esc(t("ov.stat.suspected")), fmtInt(totals.suspected))}
      ${stat(esc(t("ov.stat.pending")), fmtInt(tasks.filter((x) => x.status === "l0_only").length))}
    </div>

    <div style="display:grid;grid-template-columns:1fr 320px;gap:16px;align-items:start;">
      ${card(t("ov.recent"), tasks.length ? `
        <table class="tbl"><tbody>
          ${tasks.slice(0, 6).map((x) => `<tr>
            <td style="width:96px;">${pill(esc(t(statusLabel(x.status))),
        x.status === "completed" ? "green" : x.status === "l0_only" ? "amber" : "grey")}</td>
            <td><a href="task.html?id=${encodeURIComponent(x.id)}" class="strong">${esc(x.video.name || x.id)}</a>
              <div class="hint">${esc(x.scenario_pack)} · ${esc(fmtDuration(x.video.duration_s))}
                · ${esc(fmtRelative(x.generated_at, LANG))}</div></td>
            <td style="width:120px;" class="hint">${esc(t("common.count.times", { n: x.events?.total || 0 }))} ${esc(t("tasks.col.events"))}</td>
            <td style="width:70px;" class="r"><a class="btn sm ghost" href="task.html?id=${encodeURIComponent(x.id)}">${esc(t("common.view"))}</a></td>
          </tr>`).join("")}
        </tbody></table>` : notice(t("ov.recentEmpty"), "warn"), { right: `<a class="btn sm" href="tasks.html">${esc(t("tasks.title"))}</a>` })}

      ${card(t("ov.quick"), `
        <div class="stack" style="gap:8px;">
          ${[["tasks.html", "ov.quick.tasks", "table"], ["events.html", "ov.quick.events", "alert"],
      ["packs.html", "ov.quick.packs", "pack"], ["observability.html", "ov.quick.obs", "gauge"]]
      .map(([href, key, ic]) => `<a class="btn" style="justify-content:flex-start;" href="${href}">
              ${icon(ic, { size: 15 })}${esc(t(key))}</a>`).join("")}
        </div>
        <div class="hint" style="margin-top:12px;">${esc(t("ov.modeHint"))}</div>`)}
    </div>`;

  // 以文搜：跳到检索页
  ctx.main.querySelector('[data-entry="text"]').onclick = () => {
    location.href = "search.html";
  };
  // 任务内检索：选任务 → 进事件页并带 id
  ctx.main.querySelector('[data-entry="intask"]').onclick = () => {
    if (!tasks.length) { ctx.notice(t("ov.recentEmpty"), "warn"); return; }
    location.href = `events.html?id=${encodeURIComponent(tasks[0].id)}`;
  };
  // 以图 / 以视频搜：本地预览不做上传，给诚实的说明与检索入口
  for (const key of ["image", "video"]) {
    ctx.main.querySelector(`[data-entry="${key}"]`).onclick = () => {
      ctx.notice(`${esc(t("ov.entry." + key))}：${esc(t("ov.upload.hint"))}
        <div style="margin-top:8px;"><a class="btn sm" href="search.html?mode=${key}">${esc(t("ov.search.go"))}</a></div>`, "warn");
    };
  }
}
