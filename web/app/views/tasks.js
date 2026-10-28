/* ============================================================================
   分析任务列表（历史记录）：US1 / FR-010·011·012·019
   状态、成本、事件数都来自任务摘要（服务端推导）；不显示任何"权限"暗示（预览模式无鉴权）
   ========================================================================== */
import { t, registerDict, LANG } from "../i18n.js?v=20261027a";
import { listTasks, Store, statusLabel, banner } from "../api.js?v=20261027a";
import { fmtClock, fmtDuration, fmtInt, fmtPct, fmtRelative } from "../format.js";
import { esc, icon, pill, stat, card, empty, notice, pageHead } from "../ui.js";

registerDict({
  zh: {
    "tasks.filter.all": "全部",
    "tasks.filter.completed": "已完成",
    "tasks.filter.l0Only": "待执行模型层",
    "tasks.filter.partial": "降级 / 部分完成",
    "tasks.searchPlaceholder": "按视频名或任务 id 过滤…",
    "tasks.col.status": "状态",
    "tasks.col.task": "任务 / 视频",
    "tasks.col.time": "耗时 / 生成时间",
    "tasks.col.action": "操作",
    "tasks.stat.total": "全部任务",
    "tasks.stat.done": "已完成",
    "tasks.stat.pending": "待执行模型层",
    "tasks.stat.partial": "降级 / 部分",
    "tasks.eventsCell": "{n} 起 · {s} 疑似",
    "tasks.costCell": "{calls} / {budget} 次 · {tok} tok",
    "tasks.l0Only": "仅免费信号",
    "tasks.empty": "还没有分析产物",
    "tasks.emptyHint": "先在命令行跑一次：panoptes scan <video>（零 token）或 panoptes analyze <video>",
    "tasks.emptyHintPlatform": "到「提交分析」上传一段视频即可：扫描分析（scan）零 token、不需要模型；全流程分析（analyze）会调用模型并产生费用。",
    "tasks.sortHint": "按产物时间倒序",
    "tasks.spikesWindows": "{s} 突变 · {w} 窗",
    "tasks.refresh": "重新读取产物",
    "tasks.stubHint": "该产物的模型层由桩客户端生成（零 token 演示）",
  },
  en: {
    "tasks.filter.all": "All",
    "tasks.filter.completed": "Completed",
    "tasks.filter.l0Only": "Model layers pending",
    "tasks.filter.partial": "Degraded / partial",
    "tasks.searchPlaceholder": "Filter by video name or task id…",
    "tasks.col.status": "Status",
    "tasks.col.task": "Task / video",
    "tasks.col.time": "Duration / created",
    "tasks.col.action": "Action",
    "tasks.stat.total": "All tasks",
    "tasks.stat.done": "Completed",
    "tasks.stat.pending": "Model layers pending",
    "tasks.stat.partial": "Degraded / partial",
    "tasks.eventsCell": "{n} · {s} suspected",
    "tasks.costCell": "{calls} / {budget} calls · {tok} tok",
    "tasks.l0Only": "free signal only",
    "tasks.empty": "No analysis artifacts yet",
    "tasks.emptyHint": "Run once from the CLI: panoptes scan <video> (zero token) or panoptes analyze <video>",
    "tasks.emptyHintPlatform": "Go to “Submit analysis” and upload a video: scan analysis costs zero tokens and needs no model; full analysis calls models and incurs cost.",
    "tasks.sortHint": "Newest artifact first",
    "tasks.spikesWindows": "{s} spikes · {w} windows",
    "tasks.refresh": "Re-read artifacts",
    "tasks.stubHint": "Model layers were produced by the stub client (zero-token demo)",
  },
});

const statusTone = (s) => ({ completed: "green", l0_only: "amber", partial: "grey", failed: "red" }[s] || "grey");

export async function view(ctx) {
  ctx.setTitle(t("tasks.title"), t("tasks.sub"));
  let filter = "all";
  let kw = "";

  async function render() {
    const tasks = await listTasks({ force: true });
    const counts = {
      total: tasks.length,
      completed: tasks.filter((x) => x.status === "completed").length,
      l0_only: tasks.filter((x) => x.status === "l0_only").length,
      partial: tasks.filter((x) => x.status === "partial" || x.status === "failed").length,
    };
    const show = tasks.filter((x) => (filter === "all" ? true : filter === "partial" ? ["partial", "failed"].includes(x.status) : x.status === filter))
      .filter((x) => !kw || `${x.video.name} ${x.id}`.toLowerCase().includes(kw.toLowerCase()));

    const rows = show.map((task) => {
      const ev = task.events || {};
      const stub = task.stub_generated
        ? ` ${pill(esc(t("tasks.stubBadge")), "amber")}` : "";
      const cost = task.cost || {};
      const dur = task.stages?.P6?.duration_s != null
        ? Object.values(task.stages).reduce((a, s) => a + (s.duration_s || 0), 0)
        : null;
      return `<tr>
        <td>${pill(esc(t(statusLabel(task.status))), statusTone(task.status))}</td>
        <td>
          <a href="task.html?id=${encodeURIComponent(task.id)}" class="strong">${esc(task.video.name || task.id)}</a>${stub}
          <div class="hint">${esc(task.id)} · ${task.video.fps ? task.video.fps + "fps" : ""}
            ${task.video.n_frames ? "· " + fmtInt(task.video.n_frames) + " " + esc(t("common.unit.frames")) : ""}</div>
        </td>
        <td class="mono" style="font-size:12px;">${esc(task.scenario_pack || "—")}</td>
        <td>${ev.total
          ? `${pill(String(ev.total), "grey")} <span class="hint">${esc(t("tasks.eventsCell", { n: ev.total, s: ev.suspected }))}</span>
             <div class="hint">${esc(t("tasks.spikesWindows", { s: task.spikes, w: task.windows }))}</div>`
          : `<span class="hint">${esc(t("tasks.noEvents"))}</span>`}</td>
        <td class="mono" style="font-size:12px;">${esc(t("tasks.costCell", {
        calls: fmtInt(cost.calls), budget: fmtInt(cost.calls_budget), tok: fmtInt(cost.input_tokens),
      }))}
          ${cost.degradations ? `<div class="hint">${esc(t("player.cost.degrade"))}: ${cost.degradations}</div>` : ""}</td>
        <td>
          <div class="mono" style="font-size:12px;">${dur != null && dur > 0 ? fmtDuration(dur) : esc(t("tasks.l0Only"))}</div>
          <div class="hint">${esc(fmtRelative(task.generated_at, LANG))}</div>
        </td>
        <td><a class="btn sm ghost" href="task.html?id=${encodeURIComponent(task.id)}">${esc(t("common.viewDetail"))}</a></td>
      </tr>`;
    }).join("");

    const b = banner(null);
    ctx.main.innerHTML = `
      ${pageHead(esc(t("tasks.title")), esc(t("tasks.sub")), `
        <div class="row" style="gap:8px;">
          <span class="hint">${esc(t("common.lastUpdated"))}: ${esc(fmtRelative(Store.updatedAt, LANG))}</span>
          <button class="btn sm" id="tk-refresh">${icon("refresh", { size: 14 })}${esc(t("tasks.refresh"))}</button>
        </div>`)}
      ${b.kind === "nodata" ? notice(t(b.text), "warn") : ""}
      <div class="g4">
        ${stat(esc(t("tasks.stat.total")), counts.total)}
        ${stat(esc(t("tasks.stat.done")), counts.completed)}
        ${stat(esc(t("tasks.stat.pending")), counts.l0_only)}
        ${stat(esc(t("tasks.stat.partial")), counts.partial)}
      </div>
      ${card("", `
        <div class="row wrap" style="gap:8px;margin-bottom:12px;">
          ${["all", "completed", "l0_only", "partial"].map((k) =>
      `<button class="btn sm ${filter === k ? "primary" : ""}" data-f="${k}">${esc(t("tasks.filter." + (k === "l0_only" ? "l0Only" : k)))}</button>`).join("")}
          <div class="spacer"></div>
          <div class="srch" style="min-width:260px;">${icon("search", { size: 15 })}
            <input id="tk-kw" placeholder="${esc(t("tasks.searchPlaceholder"))}" value="${esc(kw)}"></div>
        </div>
        ${show.length ? `<table class="tbl">
          <thead><tr>
            <th>${esc(t("tasks.col.status"))}</th><th>${esc(t("tasks.col.task"))}</th>
            <th>${esc(t("tasks.col.pack"))}</th><th>${esc(t("tasks.col.events"))}</th>
            <th>${esc(t("tasks.col.cost"))}</th><th>${esc(t("tasks.col.time"))}</th>
            <th class="r">${esc(t("tasks.col.action"))}</th>
          </tr></thead><tbody>${rows}</tbody></table>
          <div class="hint" style="margin-top:10px;">${esc(t("tasks.sortHint"))}</div>`
        : empty(esc(kw ? t("state.empty") : t("tasks.empty")),
          kw ? esc(t("state.emptyHint"))
             : esc(Store.mode === "api" ? t("tasks.emptyHintPlatform") : t("tasks.emptyHint")), "table")}
      `)}`;

    ctx.main.querySelectorAll("[data-f]").forEach((btn) => {
      btn.onclick = () => { filter = btn.dataset.f; render(); };
    });
    const kwInput = ctx.main.querySelector("#tk-kw");
    kwInput.oninput = () => { kw = kwInput.value; render(); kwInput.focus(); };
    ctx.main.querySelector("#tk-refresh").onclick = () => render();
  }

  await render();
}
