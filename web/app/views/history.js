/* ============================================================================
   S6 历史记录 · 原型 prototypes/history.html
   - 4 张统计卡（全部/已完成/分析中/失败降级）
   - 状态分段筛选 + 场景包 + 时间范围 + 检索
   - 任务表格（状态/任务·视频/场景包/事件/成本/耗时/提交时间/操作）+ 分页
   - "重新分析/重试"调用后端 rerun（原任务不变，产物各自独立）
   ========================================================================== */
import { t, LANG, registerDict } from "../i18n.js?v=20261028a";
import { Store, listTasks, listPacks, rerunTask, deleteTask, canWrite } from "../api.js?v=20261118d";
import { icon, esc, notice } from "../ui.js";

registerDict({
  zh: {
    "history.title": "分析任务",
    "history.sub": "每次分析的状态、结论与产物；完成后可直接打开报告",
    "history.newTask": "新建分析",
    "history.reports": "报告库",
    "history.viewWorkbench": "证据工作台",
    "history.stat.all": "全部任务",
    "history.stat.done": "已完成",
    "history.stat.run": "分析中",
    "history.stat.fail": "失败 / 已降级",
    "history.f.all": "全部",
    "history.f.done": "已完成",
    "history.f.run": "分析中",
    "history.f.fail": "失败",
    "history.f.pack": "场景包：全部",
    "history.f.time": "全部时间",
    "history.f.7d": "近 7 天",
    "history.f.30d": "近 30 天",
    "history.f.search": "检索任务名 / 视频",
    "history.col.status": "状态",
    "history.col.task": "任务 / 视频",
    "history.col.pack": "场景包",
    "history.col.events": "事件",
    "history.col.cost": "模型调用",
    "history.col.time": "耗时",
    "history.col.date": "提交时间",
    "history.col.action": "操作",
    "history.st.done": "已完成",
    "history.st.run": "分析中",
    "history.st.queued": "排队中",
    "history.st.fail": "失败",
    "history.st.canceled": "已取消",
    "history.degraded": "降级",
    "history.suspected": "{n} 疑似",
    "history.viewReport": "查看报告",
    "history.reanalyze": "重新分析",
    "history.viewProgress": "查看进度",
    "history.viewFail": "查看原因",
    "history.retry": "重试",
    "history.page": "显示 {a}–{b} 条，共 {n} 条",
    "history.empty": "还没有任务",
    "history.emptyHint": "回到主控台，上传一段视频并用一句话描述要检查什么。",
    "history.noMatch": "没有符合筛选条件的任务",
    "history.offline": "当前未连接平台后端（{mode}），历史记录可能来自预览数据。",
    "history.rerunFailed": "重新提交失败",
    "history.rerunOk": "已提交新任务：{id}",
    "history.runningFor": "进行中 {d}",
    "history.delete": "删除",
    "history.deleteConfirm": "删除这条记录与产物？不可恢复；原始视频保留在资料库。",
    "history.deleteYes": "确认删除",
    "history.deleteNo": "取消",
    "history.deleteFailed": "删除失败",
    "history.deleteOk": "已删除任务 {id}",
    "history.deleteRunning": "任务仍在运行，请先取消，到达终态后再删除。",
  },
  en: {
    "history.title": "Tasks",
    "history.sub": "Status, conclusion and artifacts of every analysis; open the report when it is ready",
    "history.newTask": "New analysis",
    "history.reports": "Reports",
    "history.viewWorkbench": "Evidence workbench",
    "history.stat.all": "All tasks",
    "history.stat.done": "Completed",
    "history.stat.run": "Analyzing",
    "history.stat.fail": "Failed / Fallback",
    "history.f.all": "All",
    "history.f.done": "Done",
    "history.f.run": "Running",
    "history.f.fail": "Failed",
    "history.f.pack": "Pack: All",
    "history.f.time": "All time",
    "history.f.7d": "Last 7 days",
    "history.f.30d": "Last 30 days",
    "history.f.search": "Search task / video",
    "history.col.status": "Status",
    "history.col.task": "Task / Video",
    "history.col.pack": "Pack",
    "history.col.events": "Events",
    "history.col.cost": "Model calls",
    "history.col.time": "Duration",
    "history.col.date": "Submitted",
    "history.col.action": "Actions",
    "history.st.done": "Done",
    "history.st.run": "Analyzing",
    "history.st.queued": "Queued",
    "history.st.fail": "Failed",
    "history.st.canceled": "Canceled",
    "history.degraded": "Fallback",
    "history.suspected": "{n} suspected",
    "history.viewReport": "View report",
    "history.reanalyze": "Re-analyze",
    "history.viewProgress": "Progress",
    "history.viewFail": "Why failed",
    "history.retry": "Retry",
    "history.page": "Showing {a}–{b} of {n}",
    "history.empty": "No tasks yet",
    "history.emptyHint": "Go back to Console, upload a video and describe what to check.",
    "history.noMatch": "No task matches the filters",
    "history.offline": "The platform backend is not connected ({mode}); this may be preview data.",
    "history.rerunFailed": "Failed to resubmit",
    "history.rerunOk": "New task submitted: {id}",
    "history.runningFor": "Running {d}",
    "history.delete": "Delete",
    "history.deleteConfirm": "Delete this record and its artifacts? This cannot be undone; the source video stays in the library.",
    "history.deleteYes": "Confirm delete",
    "history.deleteNo": "Cancel",
    "history.deleteFailed": "Delete failed",
    "history.deleteOk": "Deleted task {id}",
    "history.deleteRunning": "The task is still running. Cancel it first, then delete it once it reaches a final state.",
  },
});

const PAGE_SIZE = 10;

function fmtDate(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const p = (n) => String(n).padStart(2, "0");
  return `${p(d.getMonth() + 1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}
function fmtDur(sec) {
  if (sec == null || !isFinite(sec)) return "—";
  const s = Math.max(0, Math.round(sec));
  return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
}
function durationOf(task) {
  const p = task.platform || {};
  if (!p.started_at) return null;
  const end = p.ended_at ? new Date(p.ended_at) : new Date();
  const start = new Date(p.started_at);
  if (Number.isNaN(start.getTime())) return null;
  return Math.max(0, (end - start) / 1000);
}

function statusOf(task) {
  const s = task.platform?.status || "";
  if (s === "succeeded") return "done";
  if (s === "failed" || s === "canceled") return "fail";
  if (s === "queued" || s === "running") return "run";
  // 预览数据面没有生命周期：用产物口径兜底
  const a = task.status || "";
  if (a === "failed") return "fail";
  if (a === "completed" || a === "partial" || a === "l0_only") return "done";
  return "run";
}

export async function view(ctx) {
  ctx.setTitle(t("history.title"), t("history.sub"));
  let tasks = [];
  let packs = [];
  try { tasks = await listTasks({ force: true }); } catch { tasks = []; }
  try { packs = await listPacks({ force: true }); } catch { packs = []; }
  const packName = (id) => {
    const key = String(id || "").split("@")[0];
    const p = packs.find((x) => x.id === key);
    return p ? (LANG === "en" ? p.name_en : p.name_zh) : (key || "—");
  };

  let filter = "all";
  let packFilter = "";
  let range = "all";
  let q = "";
  let page = 1;
  let confirmDelete = "";

  ctx.main.innerHTML = `
  <div class="page-head-v3">
    <div><h1>${esc(t("history.title"))}</h1><div class="sub">${esc(t("history.sub"))}</div></div>
    <div class="row" style="gap:8px;">
      <a class="btn" href="reports.html">${icon("report", { size: 15 })}${esc(t("history.reports"))}</a>
      <a class="btn primary" href="index.html">${icon("plus", { size: 15 })}${esc(t("history.newTask"))}</a>
    </div>
  </div>
  <div class="stat-grid" id="stats"></div>
  <div class="filter-bar">
    <div class="seg" id="seg">
      ${["all", "done", "run", "fail"].map((k) => `<button data-f="${k}" class="${k === "all" ? "on" : ""}">${esc(t(`history.f.${k}`))}</button>`).join("")}
    </div>
    <div class="grow"></div>
    <select id="packSel"><option value="">${esc(t("history.f.pack"))}</option>
      ${packs.map((p) => `<option value="${esc(p.id)}">${esc(LANG === "en" ? p.name_en : p.name_zh)}</option>`).join("")}
    </select>
    <select id="rangeSel">
      <option value="all">${esc(t("history.f.time"))}</option>
      <option value="7d">${esc(t("history.f.7d"))}</option>
      <option value="30d">${esc(t("history.f.30d"))}</option>
    </select>
    <input class="filter-search" id="q" placeholder="${esc(t("history.f.search"))}">
  </div>
  <div class="panel">
    <div class="table-scroll"><table class="history-table">
      <thead><tr>
        <th>${esc(t("history.col.status"))}</th><th>${esc(t("history.col.task"))}</th>
        <th>${esc(t("history.col.pack"))}</th><th>${esc(t("history.col.events"))}</th>
        <th>${esc(t("history.col.cost"))}</th><th>${esc(t("history.col.time"))}</th>
        <th>${esc(t("history.col.date"))}</th><th>${esc(t("history.col.action"))}</th>
      </tr></thead>
      <tbody id="rows"></tbody>
    </table></div>
    <div class="pager"><span id="pageInfo"></span><div class="pages" id="pages"></div></div>
  </div>`;

  const statsEl = ctx.main.querySelector("#stats");
  const rowsEl = ctx.main.querySelector("#rows");

  function filtered() {
    const now = Date.now();
    return tasks.filter((task) => {
      const st = statusOf(task);
      if (filter !== "all" && st !== filter) return false;
      if (packFilter && task.scenario_pack !== packFilter) return false;
      if (range !== "all") {
        const days = range === "7d" ? 7 : 30;
        const ts = new Date(task.platform?.created_at || task.created_at || 0).getTime();
        if (now - ts > days * 86400000) return false;
      }
      if (q) {
        const hay = `${task.id} ${task.video?.name || ""} ${packName(task.scenario_pack)}`.toLowerCase();
        if (!hay.includes(q.toLowerCase())) return false;
      }
      return true;
    });
  }

  function renderStats() {
    const counts = { all: tasks.length, done: 0, run: 0, fail: 0 };
    tasks.forEach((task) => { counts[statusOf(task)] += 1; });
    statsEl.innerHTML = `
      <div class="stat-card"><div class="label">${esc(t("history.stat.all"))}</div><div class="value">${counts.all}</div></div>
      <div class="stat-card"><div class="label">${esc(t("history.stat.done"))}</div><div class="value ok">${counts.done}</div></div>
      <div class="stat-card"><div class="label">${esc(t("history.stat.run"))}</div><div class="value warn">${counts.run}</div></div>
      <div class="stat-card"><div class="label">${esc(t("history.stat.fail"))}</div><div class="value bad">${counts.fail}</div></div>`;
  }

  function rowHtml(task) {
    const st = statusOf(task);
    const label = { done: t("history.st.done"), run: task.platform?.status === "queued" ? t("history.st.queued") : t("history.st.run"), fail: task.platform?.status === "canceled" ? t("history.st.canceled") : t("history.st.fail") }[st];
    const cls = { done: "done", run: "run", fail: "fail" }[st];
    const events = task.events || { total: 0, suspected: 0 };
    const evTxt = events.total
      ? `${events.total}${events.suspected ? ` <span class="faint">(${esc(t("history.suspected", { n: events.suspected }))})</span>` : ""}`
      : "—";
    const dur = durationOf(task);
    // 扫描分析本来就只跑 P0/L0（status=l0_only），那不是降级；只有 analyze 才谈降级
    const degraded = (task.cost?.degradations || 0) > 0
      || (task.platform?.mode === "analyze" && ["partial", "l0_only"].includes(task.status));
    const name = task.video?.name || task.scenario_pack || task.id;
    const high = task.events?.severity?.high || 0;
    const hasReport = st === "done" && !!(task.has?.report || (task.report_langs || []).length);
    const primary = st === "fail" ? t("history.viewFail")
      : st === "run" ? t("history.viewProgress")
        : hasReport ? t("history.viewReport") : t("history.viewWorkbench");
    const primaryHref = hasReport
      ? `report.html?id=${encodeURIComponent(task.id)}`
      : `analysis.html?id=${encodeURIComponent(task.id)}`;
    const second = st === "fail" ? t("history.retry") : t("history.reanalyze");
    return `<tr>
      <td><span class="status-pill ${cls}"><span class="d"></span>${esc(label)}</span></td>
      <td class="tname"><a href="analysis.html?id=${encodeURIComponent(task.id)}">${esc(name)}</a> <span class="vid">· ${esc(task.id)}</span>
        ${high ? `<span class="sev high" style="margin-left:6px;height:18px;padding:0 6px;">${esc(t("sev.high"))}</span>` : ""}
        ${degraded ? `<span class="badge idle" style="margin-left:6px;">${esc(t("history.degraded"))}</span>` : ""}</td>
      <td>${esc(packName(task.scenario_pack))}</td>
      <td>${evTxt}</td>
      <td>${task.cost?.calls != null ? `${task.cost.calls}${task.cost.calls_budget ? "/" + task.cost.calls_budget : ""}` : "—"}</td>
      <td>${dur != null ? (st === "run" ? esc(t("history.runningFor", { d: fmtDur(dur) })) : fmtDur(dur)) : "—"}</td>
      <td class="faint">${esc(fmtDate(task.platform?.created_at || task.created_at || task.generated_at))}</td>
      <td class="row-actions">
        ${confirmDelete === task.id ? `
          <div class="del-confirm">
            <span>${esc(t("history.deleteConfirm"))}</span>
            <div class="del-confirm-btns">
              <button class="link danger" data-del-ok="${esc(task.id)}">${esc(t("history.deleteYes"))}</button>
              <button class="link muted" data-del-no="${esc(task.id)}">${esc(t("history.deleteNo"))}</button>
            </div>
          </div>` : `
          <a class="link" href="${primaryHref}">${esc(primary)}</a>
          ${hasReport ? `<a class="link muted" href="analysis.html?id=${encodeURIComponent(task.id)}">${esc(t("history.viewWorkbench"))}</a>` : ""}
          ${st !== "run" ? `<button class="link muted" data-rerun="${esc(task.id)}">${esc(second)}</button>` : ""}
          ${st !== "run" ? `<button class="link muted danger-hover" data-del="${esc(task.id)}">${esc(t("history.delete"))}</button>` : ""}`}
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
      rowsEl.innerHTML = `<tr><td colspan="8"><div class="empty-state">
        <div class="big-ic">${icon("history", { size: 22 })}</div>
        <h3>${esc(tasks.length ? t("history.noMatch") : t("history.empty"))}</h3>
        <p>${esc(tasks.length ? "" : t("history.emptyHint"))}</p></div></td></tr>`;
    } else {
      rowsEl.innerHTML = slice.map(rowHtml).join("");
    }
    ctx.main.querySelector("#pageInfo").textContent = t("history.page", { a: total ? start + 1 : 0, b: Math.min(start + PAGE_SIZE, total), n: total });
    const pager = ctx.main.querySelector("#pages");
    pager.innerHTML = pages <= 1 ? "" : Array.from({ length: pages }, (_, i) =>
      `<span class="${i + 1 === page ? "on" : ""}" data-page="${i + 1}">${i + 1}</span>`).join("");
  }

  ctx.main.addEventListener("click", async (e) => {
    const seg = e.target.closest("[data-f]");
    if (seg) {
      filter = seg.dataset.f; page = 1;
      ctx.main.querySelectorAll("#seg button").forEach((b) => b.classList.toggle("on", b.dataset.f === filter));
      render();
      return;
    }
    const pg = e.target.closest("[data-page]");
    if (pg) { page = Number(pg.dataset.page); render(); return; }

    const del = e.target.closest("[data-del]");
    if (del) { confirmDelete = del.dataset.del; render(); return; }
    const delNo = e.target.closest("[data-del-no]");
    if (delNo) { confirmDelete = ""; render(); return; }
    const delOk = e.target.closest("[data-del-ok]");
    if (delOk) {
      if (!canWrite()) { ctx.notice(esc(t("history.offline", { mode: Store.mode })), "warn"); return; }
      const id = delOk.dataset.delOk;
      const task = tasks.find((x) => x.id === id);
      if (task && statusOf(task) === "run") {
        ctx.notice(esc(t("history.deleteRunning")), "warn");
        return;
      }
      delOk.disabled = true;
      try {
        await deleteTask(id);
        tasks = tasks.filter((x) => x.id !== id);
        confirmDelete = "";
        ctx.notice(esc(t("history.deleteOk", { id })), "ok");
        render();
      } catch (err) {
        confirmDelete = "";
        ctx.notice(`${esc(t("history.deleteFailed"))}：${esc(err && err.message ? err.message : String(err))}`, "bad");
        render();
      }
      return;
    }

    const rerun = e.target.closest("[data-rerun]");
    if (rerun) {
      if (!canWrite()) { ctx.notice(esc(t("history.offline", { mode: Store.mode })), "warn"); return; }
      rerun.disabled = true;
      try {
        const task = await rerunTask(rerun.dataset.rerun);
        location.href = `analysis.html?id=${encodeURIComponent(task.id)}`;
      } catch (err) {
        rerun.disabled = false;
        ctx.notice(`${esc(t("history.rerunFailed"))}：${esc(err && err.message ? err.message : String(err))}`, "bad");
      }
    }
  });

  ctx.main.querySelector("#packSel").onchange = (e) => { packFilter = e.target.value; page = 1; render(); };
  ctx.main.querySelector("#rangeSel").onchange = (e) => { range = e.target.value; page = 1; render(); };
  const qEl = ctx.main.querySelector("#q");
  let qt = null;
  qEl.oninput = () => { clearTimeout(qt); qt = setTimeout(() => { q = qEl.value.trim(); page = 1; render(); }, 160); };

  if (!tasks.length) ctx.notice(esc(t("history.emptyHint")), "warn");
  render();
}
