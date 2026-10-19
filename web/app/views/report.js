/* ============================================================================
   分析报告：六章节 + 章节目录 + 语言版本与导出
   对应规格：US5 / FR-029（六章覆盖）·FR-030（中英两版与标示）·FR-031（品牌双 lockup）
            ·FR-032（与事件卡同源）·FR-033（措辞红线）·FR-034（导航与导出）·FR-035（回跳）
   诚实边界：本预览只展示**已产出那一版**报告（`--lang` 决定）；切另一语言需要重跑（缓存命中，零新调用）。
   ========================================================================== */
import { t, registerDict, LANG } from "../i18n.js";
import { listTasks, getTask, Store } from "../api.js";
import { fmtDuration, fmtRelative, videoName } from "../format.js";
import { esc, icon, pill, card, empty, notice, pageHead, mdToHtml } from "../ui.js";

registerDict({
  zh: {
    "rp.title": "分析报告",
    "rp.sub": "六章证据链报告（与事件卡同源）",
    "rp.pick": "选择任务",
    "rp.chapters": "章节目录",
    "rp.lang": "报告语言",
    "rp.langValue": "本版为{lang}版",
    "rp.langNote": "切换语言需要重跑（panoptes analyze --lang en），缓存命中、零新调用；预览里只展示已产出那一版。",
    "rp.export": "导出",
    "rp.downloadMd": "下载 Markdown",
    "rp.downloadHtml": "下载 HTML",
    "rp.noReport": "该任务没有报告",
    "rp.noReportHint": "scan 只产出观影包与免费信号；报告需要跑完整分析：panoptes analyze <video>",
    "rp.sameSource": "同源声明：本报告与事件卡、时间线、观影包来自同一次运行的同一份数据（FR-032）。",
    "rp.limitationsJump": "定位到「已知局限」",
    "rp.raw": "原始 Markdown",
    "rp.backToTask": "回到任务与证据",
    "rp.chapterMissing": "报告缺少章节：{names}",
    "rp.redlineOk": "措辞红线检查：报告中未出现责任认定类表述（FR-033）。",
    "rp.redlineBad": "⚠️ 报告中出现疑似责任认定表述，需要人工复核措辞：{hits}",
    "rp.zh": "中文",
    "rp.en": "英文",
  },
  en: {
    "rp.title": "Analysis report",
    "rp.sub": "Six-chapter evidence report (same source as event cards)",
    "rp.pick": "Pick a task",
    "rp.chapters": "Chapters",
    "rp.lang": "Report language",
    "rp.langValue": "This is the {lang} version",
    "rp.langNote": "Switching language requires a re-run (panoptes analyze --lang en) — cache hits, zero new calls; this preview shows the produced version only.",
    "rp.export": "Export",
    "rp.downloadMd": "Download Markdown",
    "rp.downloadHtml": "Download HTML",
    "rp.noReport": "This task has no report",
    "rp.noReportHint": "scan only produces the player package and free signal; a report needs a full run: panoptes analyze <video>",
    "rp.sameSource": "Single source: this report, the event cards, the timeline and the player package all come from the same run (FR-032).",
    "rp.limitationsJump": "Jump to 'Known Limitations'",
    "rp.raw": "Raw Markdown",
    "rp.backToTask": "Back to task & evidence",
    "rp.chapterMissing": "Report is missing chapters: {names}",
    "rp.redlineOk": "Wording red line: no liability-attribution wording found (FR-033).",
    "rp.redlineBad": "⚠️ Possible liability wording found; review the phrasing: {hits}",
    "rp.zh": "Chinese",
    "rp.en": "English",
  },
});

const CHAPTERS = [
  { key: "executive_summary", zh: "执行摘要", en: "Executive Summary" },
  { key: "timeline", zh: "事件时间线", en: "Event Timeline" },
  { key: "evidence_chains", zh: "逐事件证据链", en: "Per-Event Evidence Chains" },
  { key: "limitations", zh: "已知局限", en: "Known Limitations" },
  { key: "params_and_cost", zh: "参数与成本", en: "Parameters & Cost" },
  { key: "human_review", zh: "人工复核建议", en: "Human Review Recommendations" },
];
// 产品红线词（只做"提示人工复核"，不做自动判定；FR-033）
const REDLINE = ["责任认定", "认定责任", "全责", "主责", "次要责任", "肇事方", "负有责任"];

export async function view(ctx) {
  ctx.setTitle(t("rp.title"), t("rp.sub"));
  const tasks = await listTasks();
  const withReport = tasks.filter((x) => x.has?.report);
  let id = ctx.taskId || (withReport[0]?.id ?? tasks[0]?.id);
  if (!id) {
    ctx.main.innerHTML = empty(t("eps.noTasks"), t("common.banner.noData"), "report");
    return;
  }
  const detail = await getTask(id);
  const md = detail.report?.md || "";
  const pkg = detail.pkg || {};
  const reportLang = pkg.lang === "en" ? "en" : "zh";

  const chaptersFound = CHAPTERS.filter((c) => md.includes(reportLang === "en" ? c.en : c.zh));
  const missing = CHAPTERS.filter((c) => !chaptersFound.includes(c));
  const redlineHits = REDLINE.filter((w) => md.includes(w));

  const html = mdToHtml(md);

  const body = md
    ? `
      <div class="row wrap" style="gap:8px;margin-bottom:12px;">
        ${pill(`${esc(t("rp.lang"))}：${reportLang === "zh" ? esc(t("rp.zh")) : esc(t("rp.en"))}`, "blue")}
        ${pill(`${chaptersFound.length}/6`, missing.length ? "amber" : "green")}
        <span class="hint">${esc(t("rp.sameSource"))}</span>
      </div>
      ${missing.length ? notice(t("rp.chapterMissing", { names: missing.map((c) => reportLang === "en" ? c.en : c.zh).join(" / ") }), "warn") : ""}
      ${redlineHits.length ? notice(t("rp.redlineBad", { hits: redlineHits.join(" / ") }), "warn")
        : `<div class="hint" style="margin-bottom:10px;">${esc(t("rp.redlineOk"))}</div>`}
      <div class="mdnav" style="margin-bottom:12px;">
        ${chaptersFound.map((c) => {
          const title = reportLang === "en" ? c.en : c.zh;
          const anchor = title.replace(/\s+/g, "-");
          return `<a href="#${anchor}" id="nav-${c.key}">${esc(title)}</a>`;
        }).join(`<span class="hint">·</span>`)}
      </div>
      <div class="mdx">${html}</div>
    `
    : notice(`${esc(t("rp.noReport"))}<div class="hint" style="margin-top:6px;">${esc(t("rp.noReportHint"))}</div>`, "warn");

  ctx.main.innerHTML = `
    ${pageHead(esc(t("rp.title")), esc(t("rp.sub")), `
      <div class="row" style="gap:8px;">
        <a class="btn sm ghost" href="task.html?id=${encodeURIComponent(id)}">${esc(t("rp.backToTask"))}</a>
      </div>`)}
    ${card("", `
      <div class="row wrap" style="gap:10px;">
        <label class="row hint" style="gap:6px;margin:0;">${esc(t("rp.pick"))}
          <select id="rp-pick" style="width:280px;">
            ${tasks.map((x) => `<option value="${esc(x.id)}" ${x.id === id ? "selected" : ""}>
              ${esc(x.video.name)}${x.has?.report ? "" : " · " + esc(t("rp.noReport"))}</option>`).join("")}
          </select></label>
        <div class="spacer"></div>
        ${md ? `<button class="btn sm" id="rp-dl-md">${icon("download", { size: 14 })}${esc(t("rp.downloadMd"))}</button>
        <a class="btn sm ghost" href="/api/tasks/${encodeURIComponent(id)}" download="${esc(id)}-player-package.json">${esc(t("task.downloadPackage"))}</a>` : ""}
      </div>
      <div class="hint" style="margin-top:10px;">${esc(t("rp.langNote"))}</div>`)}
    ${card("", body, { right: md ? `<span class="pill grey mono">${esc(videoName(pkg.video?.uri || ""))}</span>` : "" })}`;

  const pick = ctx.main.querySelector("#rp-pick");
  pick.onchange = () => { location.href = `report.html?id=${encodeURIComponent(pick.value)}`; };
  const dl = ctx.main.querySelector("#rp-dl-md");
  if (dl) {
    dl.onclick = () => {
      const blob = new Blob([md], { type: "text/markdown;charset=utf-8" });
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = `${id}-report.md`;
      a.click();
      URL.revokeObjectURL(a.href);
    };
  }
  const lim = ctx.main.querySelector("#nav-limitations");
  if (lim) lim.onclick = () => {
    const title = reportLang === "en" ? "Known Limitations" : "已知局限";
    const el = [...ctx.main.querySelectorAll(".mdx h3")].find((h) => h.textContent.includes(title));
    if (el) el.scrollIntoView({ behavior: "smooth", block: "start" });
  };
}
