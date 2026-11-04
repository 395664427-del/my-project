/* ============================================================================
   报告库 · 已完成分析的报告归档
   - 只列真实存在报告的记录（has.report / report_langs），不把扫描任务混进来
   - 一行三件事：打开报告（读者视图）、回到证据工作台、导出证据包
   - 与「分析任务」分工：任务页看全过程，报告库只看可交付的报告
   ========================================================================== */
import { t, LANG, registerDict } from "../i18n.js?v=20261028a";
import { listTasks, listPacks, evidenceExportUrl } from "../api.js?v=20261028a";
import { icon, esc, notice } from "../ui.js";

registerDict({
  zh: {
    "reports.title": "报告库",
    "reports.sub": "已完成分析的报告归档 · 结论、证据与导出的统一入口",
    "reports.newTask": "新建分析",
    "reports.stat.all": "报告总数",
    "reports.stat.week": "本周新增",
    "reports.stat.high": "含高风险事件",
    "reports.stat.packs": "覆盖场景包",
    "reports.f.pack": "场景包：全部",
    "reports.f.search": "检索视频 / 任务 ID",
    "reports.col.report": "报告 / 视频",
    "reports.col.pack": "场景包",
    "reports.col.events": "事件",
    "reports.col.lang": "报告语言",
    "reports.col.date": "生成时间",
    "reports.col.action": "操作",
    "reports.events": "{n} 起 · {s} 疑似",
    "reports.high": "{n} 起高风险",
    "reports.noEvents": "未检出事件",
    "reports.lang.both": "中 / 英",
    "reports.lang.zh": "中文",
    "reports.lang.en": "English",
    "reports.open": "打开报告",
    "reports.workbench": "工作台",
    "reports.export": "导出证据",
    "reports.empty": "还没有可查看的报告",
    "reports.emptyHint": "在「主控台」上传视频并完成一次全流程分析后，报告会出现在这里。",
    "reports.noMatch": "没有符合筛选条件的报告",
    "reports.page": "显示 {a}–{b} 条，共 {n} 条",
    "reports.loadFailed": "报告列表加载失败",
  },
  en: {
    "reports.title": "Reports",
    "reports.sub": "Delivered analysis reports · conclusions, evidence and export in one place",
    "reports.newTask": "New analysis",
    "reports.stat.all": "Total reports",
    "reports.stat.week": "This week",
    "reports.stat.high": "With high-severity events",
    "reports.stat.packs": "Scenario packs covered",
    "reports.f.pack": "Pack: all",
    "reports.f.search": "Search video / task ID",
    "reports.col.report": "Report / video",
    "reports.col.pack": "Scenario pack",
    "reports.col.events": "Events",
    "reports.col.lang": "Report language",
    "reports.col.date": "Generated",
    "reports.col.action": "Actions",
    "reports.events": "{n} event(s) · {s} suspected",
    "reports.high": "{n} high-severity",
    "reports.noEvents": "No events detected",
    "reports.lang.both": "ZH / EN",
    "reports.lang.zh": "Chinese",
    "reports.lang.en": "English",
    "reports.open": "Open report",
    "reports.workbench": "Workbench",
    "reports.export": "Export evidence",
    "reports.empty": "No reports to show yet",
    "reports.emptyHint": "Upload a video in Console and finish a full analysis; the report will appear here.",
    "reports.noMatch": "No report matches the filters",
    "reports.page": "Showing {a}–{b} of {n}",
    "reports.loadFailed": "Failed to load reports",
  },
});

const PAGE_SIZE = 12;

function fmtDate(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const p = (n) => String(n).padStart(2, "0");
  return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

const hasReport = (task) => !!(task?.has?.report || (task?.report_langs || []).length);

function langLabel(task) {
  const langs = (task.report_langs || []).filter(Boolean);
  if (!langs.length && task.text_lang) langs.push(task.text_lang);
  const uniq = [...new Set(langs)];
  if (uniq.includes("zh") && uniq.includes("en")) return t("reports.lang.both");
  if (uniq.includes("en")) return t("reports.lang.en");
  if (uniq.includes("zh")) return t("reports.lang.zh");
  return "—";
}

export async function view(ctx) {
  ctx.setTitle(t("reports.title"), t("reports.sub"));

  let tasks = [];
  let packs = [];
  try { tasks = await listTasks({ force: true }); } catch (err) {
    ctx.main.innerHTML = notice(`${esc(t("reports.loadFailed"))}：${esc(err && err.message ? err.message : String(err))}`, "bad");
    return;
  }
  try { packs = await listPacks({ force: true }); } catch { packs = []; }

  const reports = tasks.filter(hasReport);
  const packName = (id) => {
    const key = String(id || "").split("@")[0];
    const p = packs.find((x) => x.id === key);
    return p ? (LANG === "en" ? p.name_en : p.name_zh) : (key || "—");
  };

  let packFilter = "";
  let q = "";
  let page = 1;

  ctx.main.innerHTML = `
  <div class="page-head-v3">
    <div><h1>${esc(t("reports.title"))}</h1><div class="sub">${esc(t("reports.sub"))}</div></div>
    <div class="row" style="gap:8px;">
      <a class="btn" href="history.html">${esc(t("nav.tasks"))}</a>
      <a class="btn primary" href="index.html">${icon("plus", { size: 15 })}${esc(t("reports.newTask"))}</a>
    </div>
  </div>
  <div class="stat-grid" id="stats"></div>
  <div class="filter-bar">
    <div class="grow"></div>
    <select id="packSel"><option value="">${esc(t("reports.f.pack"))}</option>
      ${packs.map((p) => `<option value="${esc(p.id)}">${esc(LANG === "en" ? p.name_en : p.name_zh)}</option>`).join("")}
    </select>
    <input class="filter-search" id="q" placeholder="${esc(t("reports.f.search"))}">
  </div>
  <div class="panel">
    <div class="table-scroll"><table class="history-table">
      <thead><tr>
        <th>${esc(t("reports.col.report"))}</th>
        <th>${esc(t("reports.col.pack"))}</th>
        <th>${esc(t("reports.col.events"))}</th>
        <th>${esc(t("reports.col.lang"))}</th>
        <th>${esc(t("reports.col.date"))}</th>
        <th>${esc(t("reports.col.action"))}</th>
      </tr></thead>
      <tbody id="rows"></tbody>
    </table></div>
    <div class="pager"><span id="pageInfo"></span><div class="pages" id="pages"></div></div>
  </div>`;

  const statsEl = ctx.main.querySelector("#stats");
  const rowsEl = ctx.main.querySelector("#rows");

  function filtered() {
    return reports.filter((task) => {
      if (packFilter && String(task.scenario_pack || "").split("@")[0] !== packFilter) return false;
      if (q) {
        const hay = `${task.id} ${task.video?.name || ""} ${packName(task.scenario_pack)}`.toLowerCase();
        if (!hay.includes(q.toLowerCase())) return false;
      }
      return true;
    });
  }

  function renderStats() {
    const week = Date.now() - 7 * 86400000;
    const recent = reports.filter((task) => {
      const ts = new Date(task.generated_at || task.platform?.created_at || 0).getTime();
      return Number.isFinite(ts) && ts >= week;
    }).length;
    const high = reports.filter((task) => (task.events?.severity?.high || 0) > 0).length;
    const packCount = new Set(reports.map((task) => String(task.scenario_pack || "").split("@")[0]).filter(Boolean)).size;
    statsEl.innerHTML = `
      <div class="stat-card"><div class="label">${esc(t("reports.stat.all"))}</div><div class="value">${reports.length}</div></div>
      <div class="stat-card"><div class="label">${esc(t("reports.stat.week"))}</div><div class="value ok">${recent}</div></div>
      <div class="stat-card"><div class="label">${esc(t("reports.stat.high"))}</div><div class="value bad">${high}</div></div>
      <div class="stat-card"><div class="label">${esc(t("reports.stat.packs"))}</div><div class="value">${packCount}</div></div>`;
  }

  function rowHtml(task) {
    const id = task.id;
    const name = task.video?.name || task.scenario_pack || id;
    const ev = task.events || {};
    const total = ev.total || 0;
    const suspected = ev.suspected || 0;
    const high = ev.severity?.high || 0;
    const evText = total
      ? `${esc(t("reports.events", { n: total, s: suspected }))}${high ? ` <span class="sev high" style="height:18px;padding:0 6px;margin-left:6px;">${esc(t("reports.high", { n: high }))}</span>` : ""}`
      : `<span class="faint">${esc(t("reports.noEvents"))}</span>`;
    return `<tr>
      <td class="tname"><a href="report.html?id=${encodeURIComponent(id)}" class="strong">${esc(name)}</a>
        <span class="vid">· ${esc(id)}</span></td>
      <td>${esc(packName(task.scenario_pack))}</td>
      <td>${evText}</td>
      <td><span class="badge idle">${esc(langLabel(task))}</span></td>
      <td class="faint">${esc(fmtDate(task.generated_at || task.platform?.created_at))}</td>
      <td class="row-actions">
        <a class="btn sm primary" href="report.html?id=${encodeURIComponent(id)}">${icon("report", { size: 14 })}${esc(t("reports.open"))}</a>
        <a class="btn sm" href="analysis.html?id=${encodeURIComponent(id)}">${esc(t("reports.workbench"))}</a>
        <a class="btn sm ghost" href="${evidenceExportUrl(id)}" title="${esc(t("reports.export"))}" aria-label="${esc(t("reports.export"))}" style="width:30px;padding:0;">${icon("download", { size: 14 })}</a>
      </td>
    </tr>`;
  }

  function render() {
    renderStats();
    const list = filtered();
    const total = list.length;
    const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
    page = Math.min(page, pages);
    const start = (page - 1) * PAGE_SIZE;
    const slice = list.slice(start, start + PAGE_SIZE);
    if (!slice.length) {
      rowsEl.innerHTML = `<tr><td colspan="6"><div class="empty-state">
        <div class="big-ic">${icon("report", { size: 22 })}</div>
        <h3>${esc(reports.length ? t("reports.noMatch") : t("reports.empty"))}</h3>
        <p>${esc(reports.length ? "" : t("reports.emptyHint"))}</p>
        ${reports.length ? "" : `<div style="margin-top:12px;"><a class="btn primary" href="index.html">${esc(t("reports.newTask"))}</a></div>`}
      </div></td></tr>`;
    } else {
      rowsEl.innerHTML = slice.map(rowHtml).join("");
    }
    ctx.main.querySelector("#pageInfo").textContent = t("reports.page", {
      a: total ? start + 1 : 0, b: Math.min(start + PAGE_SIZE, total), n: total,
    });
    ctx.main.querySelector("#pages").innerHTML = pages <= 1 ? "" : Array.from({ length: pages }, (_, i) =>
      `<span class="${i + 1 === page ? "on" : ""}" data-page="${i + 1}">${i + 1}</span>`).join("");
  }

  ctx.main.addEventListener("click", (e) => {
    const pg = e.target.closest("[data-page]");
    if (!pg) return;
    page = Number(pg.dataset.page);
    render();
    window.scrollTo({ top: 0, behavior: "smooth" });
  });

  ctx.main.querySelector("#packSel").onchange = (e) => { packFilter = e.target.value; page = 1; render(); };
  const qEl = ctx.main.querySelector("#q");
  let qt = null;
  qEl.oninput = () => {
    clearTimeout(qt);
    qt = setTimeout(() => { q = qEl.value.trim(); page = 1; render(); }, 160);
  };

  render();
}
