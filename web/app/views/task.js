/* ============================================================================
   任务详情：P0–P6 阶段条 + 观演台（三镜头）+ AR 证据卡三元组 + 处置流
   对应规格：US1（FR-013~018 时间线与阶段）、US2（FR-020~028 事件卡与证据）、US9（观演台）
   设计基准：design.md §8.1「视频分析工作台」与 §8.2「AR 证据卡与措辞红线」
   ========================================================================== */
import { t, registerDict, LANG } from "../i18n.js?v=20261028a";
import { getTask, listTasks, mediaUrl, Store, statusLabel, lifecycleLabel, taskCalls } from "../api.js?v=20261028a";
import { fmtClock, fmtClockMs, fmtDuration, fmtInt, fmtNum, fmtRelative, videoName } from "../format.js";
import { esc, icon, pill, dotPill, card, notice, empty, kv, pageHead, stageBar, sparkline, localizeText } from "../ui.js";
import { createPlayer } from "../player.js";

registerDict({
  zh: {
    "task.title": "任务详情",
    "task.notFound": "找不到该任务",
    "task.notFoundHint": "任务 id 不存在，或产物目录已被清理。返回任务列表重新选择。",
    "task.crumb": "分析任务",
    "task.live.running": "运行中 · {stage} · {done}/{total} 阶段 · 已用 {elapsed} · 调用 {calls} 次 · 输入 {inp} token",
    "task.live.finishing": "收尾中",
    "task.live.queued": "排队第 {n} 位 · 进度每 2 秒自动更新",
    "task.live.poll": "进度每 2 秒自动更新",
    "task.live.done": "已完成，正在刷新产物…",
    "task.events": "本任务事件",
    "task.noEvents": "本次分析未检出事件",
    "task.flow.noEvents": "统计任务不产出事件结论：结论在逐车台账与报告里",
    "task.flow.noEventsZone": "本次监测未检出闯入事件（时间线为空是实测结果）",
    "task.flow.hint": "台账管线（确定性）：阶段是扫描→台账→截图→报告→标注视频",
    "task.noEventsHint": "「未检出」的可信度取决于对照窗：请看下方「对照窗」结论，证明缺失时不能读作「没有异常」",
    "task.selectEvent": "选择事件查看证据三元组",
    "task.actions": "处置",
    "task.report": "报告与产物",
    "task.openReport": "打开六章报告",
    "task.openAnnotated": "标注视频（烧录版）",
    "task.contactSheet": "关键帧大图",
    "task.meta": "任务元数据",
    "task.video": "视频",
    "task.resolution": "分辨率",
    "task.frames": "实测帧数",
    "task.fps": "帧率",
    "task.duration": "时长（帧数÷fps）",
    "task.container": "容器时长",
    "task.mismatch": "容器与帧数差",
    "task.pack": "场景包",
    "task.generated": "产物时间",
    "task.plan": "分析计划",
    "task.window": "窗口 / 步长",
    "task.budgetEst": "预算估计",
    "task.sampling": "抽帧",
    "task.layers": "数据层状态",
    "task.notes": "产物说明与局限",
    "task.priorityGap": "说明：事件优先级（P1/P2/P3）当前观影包未提供该字段（FR-021 待 001/002 定义），界面因此只显示事件级/险情级与严重度，不猜优先级。",
    "task.frameMissing": "帧文件缺失",
    "task.frameMissingHint": "示例层或未落盘证据帧；真实 analyze 运行会在 frames/ 下产出可打开的帧。",
    "task.noVideo": "无可播放视频",
    "task.artifacts": "产物",
    "task.artifact.package": "观影包",
    "task.artifact.report": "报告",
    "task.artifact.events": "事件 JSON",
    "task.artifact.annotated": "标注视频",
    "task.artifact.contact": "关键帧大图",
    "task.artifact.frames": "证据帧",
    "task.artifact.runlog": "运行记录",
    "task.yes": "有",
    "task.no": "无",
    "task.select": "选中",
    "task.calls": "逐笔模型调用（token 台账）",
    "task.calls.lead": "每一笔真实调用（含失败与缓存命中）都来自引擎台账，不是前端估算。",
    "task.calls.empty": "本次任务没有模型调用记录（扫描分析零 token）。",
    "task.calls.incomplete": "台账可能不完整：任务失败/取消或仍在运行，以下只是已记录的部分。",
    "task.calls.stage": "阶段",
    "task.calls.model": "模型",
    "task.calls.window": "窗口",
    "task.calls.tokens": "输入 / 输出 token",
    "task.calls.latency": "时延",
    "task.calls.cache": "缓存",
    "task.calls.result": "结果",
    "task.calls.hit": "命中",
    "task.calls.miss": "实调",
    "task.calls.parseFail": "解析失败",
    "task.calls.ok": "成功",
    "task.calls.failed": "失败",
    "task.calls.totals": "合计：{calls} 次实调 · 缓存 {cached} 次 · 失败 {failed} 次 · 输入 {inp} / 输出 {out} token",
  },
  en: {
    "task.title": "Task detail",
    "task.notFound": "Task not found",
    "task.notFoundHint": "The task id does not exist, or its artifact folder was cleaned up. Go back to the task list.",
    "task.crumb": "Tasks",
    "task.live.running": "Running · {stage} · {done}/{total} stages · {elapsed} elapsed · {calls} live call(s) · input {inp} tokens",
    "task.live.finishing": "finishing",
    "task.live.queued": "Queue position {n} · progress updates every 2s",
    "task.live.poll": "Progress updates every 2s",
    "task.live.done": "Finished; refreshing artifacts…",
    "task.events": "Events in this task",
    "task.noEvents": "No events found in this run",
    "task.flow.noEvents": "A statistics run has no event verdicts: the conclusions are in the per-vehicle ledger and report",
    "task.flow.noEventsZone": "No intrusion was detected in this run (an empty timeline is a measured result)",
    "task.flow.hint": "Ledger pipeline (deterministic): scan → ledger → crops → report → annotated video",
    "task.noEventsHint": "'Nothing found' depends on the control windows — see the control conclusion below; without it, never read this as 'no anomaly'",
    "task.selectEvent": "Pick an event to see its evidence triple",
    "task.actions": "Disposition",
    "task.report": "Report & artifacts",
    "task.openReport": "Open the six-chapter report",
    "task.openAnnotated": "Burned-in annotated video",
    "task.contactSheet": "Contact sheet",
    "task.meta": "Task metadata",
    "task.video": "Video",
    "task.resolution": "Resolution",
    "task.frames": "Decoded frames",
    "task.fps": "FPS",
    "task.duration": "Duration (frames ÷ fps)",
    "task.container": "Container duration",
    "task.mismatch": "Container vs frames delta",
    "task.pack": "Scenario pack",
    "task.generated": "Artifact time",
    "task.plan": "Analysis plan",
    "task.window": "Window / stride",
    "task.budgetEst": "Budget estimate",
    "task.sampling": "Sampling",
    "task.layers": "Layer states",
    "task.notes": "Artifact notes & limitations",
    "task.priorityGap": "Note: event priority (P1/P2/P3) is not part of the current player package (FR-021 awaits 001/002); the UI therefore shows label + severity only and never guesses a priority.",
    "task.frameMissing": "Frame file missing",
    "task.frameMissingHint": "Sample layer, or evidence frames were not written; a real analyze run writes openable frames under frames/.",
    "task.noVideo": "No playable video",
    "task.artifacts": "Artifacts",
    "task.artifact.package": "Player package",
    "task.artifact.report": "Report",
    "task.artifact.events": "Events JSON",
    "task.artifact.annotated": "Annotated video",
    "task.artifact.contact": "Contact sheet",
    "task.artifact.frames": "Evidence frames",
    "task.artifact.runlog": "Run log",
    "task.yes": "yes",
    "task.no": "no",
    "task.select": "Selected",
    "task.calls": "Per-call model ledger (tokens)",
    "task.calls.lead": "Every real call (including failures and cache hits) comes from the engine ledger, never estimated by the UI.",
    "task.calls.empty": "No model calls in this task (scan analysis is zero-token).",
    "task.calls.incomplete": "The ledger may be incomplete: the task failed/was cancelled or is still running; only recorded entries are shown.",
    "task.calls.stage": "Stage",
    "task.calls.model": "Model",
    "task.calls.window": "Window",
    "task.calls.tokens": "Input / output tokens",
    "task.calls.latency": "Latency",
    "task.calls.cache": "Cache",
    "task.calls.result": "Result",
    "task.calls.hit": "hit",
    "task.calls.miss": "live",
    "task.calls.parseFail": "parse failed",
    "task.calls.ok": "ok",
    "task.calls.failed": "failed",
    "task.calls.totals": "Total: {calls} live calls · {cached} cached · {failed} failed · input {inp} / output {out} tokens",
  },
});

export async function view(ctx) {
  // 没带 id 时**不报错**，而是落到最近一个任务（并改写 URL，便于刷新/分享）；一个产物都没有才给空态
  let id = ctx.taskId;
  if (!id) {
    const tasks = await listTasks();
    if (!tasks.length) {
      ctx.main.innerHTML = empty(t("tasks.empty"), t("tasks.emptyHint"), "table");
      return;
    }
    id = tasks[0].id;
    history.replaceState(null, "", `task.html?id=${encodeURIComponent(id)}`);
  }
  let detail;
  try {
    detail = await getTask(id);
  } catch (e) {
    ctx.main.innerHTML = empty(t("task.notFound"), `${t("task.notFoundHint")}（${esc(e.message)}）`, "alert");
    return;
  }
  const { pkg, summary } = detail;
  const events = (pkg && pkg.events) || [];
  const reportable = new Set((pkg && pkg.reportable_event_ids) || []);
  const video = (pkg && pkg.video) || summary.video || {};
  ctx.setTitle(`${t("task.title")} · ${summary.video.name}`, `${videoName(summary.video.uri)} · ${video.width}×${video.height} · ${fmtDuration(video.duration_s)}`);

  let selected = events[0] || null;
  let player = null;

  const lifeStatus = detail.platform?.status || summary.status;
  const flowMode = ["statistics", "monitoring"].includes(detail.platform?.mode || "")
    ? detail.platform.mode : "";
  const liveStatus = ["queued", "running"].includes(lifeStatus);

  function liveLine(fresh) {
    const p = fresh.platform || {};
    const st = p.status || fresh.summary?.status || "";
    if (!["queued", "running"].includes(st)) return "";
    const prog = p.progress || {};
    const stages = fresh.summary?.stages || {};
    const done = Object.values(stages).filter((s) => ["done", "skipped"].includes(s?.state)).length;
    let stage = prog.stage || "";
    if (stage === "P5_render") stage = "P5";
    if (stage === "P3P4") stage = "P3/P4";
    if (["start", "end"].includes(stage)) stage = "";
    if (st === "queued") return t("task.live.queued", { n: p.queue_position || 1 });
    const usage = p.usage || {};
    const total = 7;
    return t("task.live.running", {
      stage: stage || (done >= total ? t("task.live.finishing") : t("task.life.running")),
      done, total,
      elapsed: fmtDuration(p.elapsed_s),
      calls: fmtInt(usage.calls || 0),
      inp: fmtInt(usage.input_tokens || 0),
    });
  }

  ctx.main.innerHTML = `
    <div>
      <div class="row" style="gap:10px;margin-bottom:10px;">
        <a class="crumb" href="tasks.html">← ${esc(t("task.crumb"))}</a>
        <span class="pill ${summary.status === "completed" ? "green" : summary.status === "l0_only" ? "amber" : "grey"}"
          id="task-status-pill">
          ${esc(t(statusLabel(summary.status)))}</span>
        ${summary.status_note ? `<span class="hint">${esc(summary.status_note)}</span>` : ""}
        <span class="hint" id="task-live">${esc(liveLine(detail))}</span>
      </div>
      ${detail.platform?.text_lang && detail.platform.text_lang !== LANG ? `
      <div class="notice" style="margin-bottom:10px;">
        ${esc(t("task.textLang.warn", {
          lang: esc(detail.platform.text_lang === "zh" ? t("common.langZh") : t("common.langEn")),
          ui: esc(LANG === "zh" ? t("common.langZh") : t("common.langEn")),
        }))}
      </div>` : ""}
      <div id="task-stagebar">${card("", stageBar(summary.stages, LANG), { pad: true })}</div>
    </div>

    <div style="display:grid;grid-template-columns:1fr 372px;gap:18px;align-items:start;">
      <div class="stack" style="gap:14px;">
        <div id="task-player"></div>
        <div id="task-calls"></div>
        <div id="task-artifacts"></div>
        <div id="task-meta"></div>
      </div>
      <aside class="stack" style="gap:14px;" id="task-aside"></aside>
    </div>`;

  /* ------------------------------------------------------------- 观演台 */
  if (pkg) {
    player = createPlayer(document.getElementById("task-player"), {
      pkg,
      videoUrl: detail.video_url || mediaUrl(summary),
      lang: LANG,
    });
  } else {
    document.getElementById("task-player").innerHTML = notice(
      esc(summary.status_note || t("task.noVideo")), "warn");
  }

  /* ------------------------------------------------------- 事件选取与证据 */
  const aside = document.getElementById("task-aside");

  function renderAside() {
    const chips = events.length
      ? `<div class="stack" style="gap:6px;">${events.map((e, i) => {
        const on = selected && e.event_id === selected.event_id;
        const tone = e.label === "near_miss" ? "amber" : "red";
        const stateTone = e.state === "suspected" ? "amber" : "green";
        return `<button class="btn sm" data-ev="${i}" style="justify-content:flex-start;height:auto;padding:8px 10px;
            ${on ? "border-color:rgba(10,89,247,.45);background:var(--info-bg);" : ""}">
            <span class="row" style="gap:6px;flex-wrap:wrap;">
              ${pill(esc(LANG === "zh" ? e.name_zh : e.name_en), tone)}
              ${pill(esc(e.state === "suspected" ? t("ev.state.suspected") : t("ev.state.confirmed")), stateTone, 'class="' + (e.state === "suspected" ? "pill amber dashed" : "") + '"')}
            </span>
            <span class="hint" style="margin-top:4px;">${fmtClock(e.t_start)}–${fmtClock(e.t_end)}
              · ${esc(t("ev.severity." + e.severity))}${reportable.has(e.event_id) ? "" : " · " + esc(t("ev.notReportable"))}</span>
          </button>`;
      }).join("")}</div>`
      : (flowMode === "statistics"
        ? notice(`${t("task.flow.noEvents")}<div class="hint" style="margin-top:6px;">${t("task.flow.hint")}</div>`, "warn")
        : flowMode === "monitoring"
          ? notice(`${t("task.flow.noEventsZone")}<div class="hint" style="margin-top:6px;">${t("task.flow.hint")}</div>`, "warn")
          : notice(`${t("task.noEvents")}<div class="hint" style="margin-top:6px;">${t("task.noEventsHint")}</div>`, "warn"));

    const brand = s => s.replace(/^"|"$/g, "");
    aside.innerHTML = `
      ${card(`${t("task.events")} <span class="pill grey">${events.length}</span>`, chips, {
      right: `<span class="hint">${esc(t("task.selectEvent"))}</span>`,
    })}
      <div id="task-evidence"></div>
      <div id="task-layers"></div>`;

    aside.querySelectorAll("[data-ev]").forEach((btn) => {
      btn.onclick = () => {
        selected = events[parseInt(btn.dataset.ev, 10)];
        if (selected) player.seek(selected.t_start + 0.05);
        renderAside();
      };
    });
    renderEvidence();
    renderLayers();
  }

  function renderEvidence() {
    const host = document.getElementById("task-evidence");
    if (!selected) { host.innerHTML = ""; return; }
    const e = selected;
    const m = (pkg.measurements || []).find((x) => x.event_id === e.event_id)
      || e.evidence?.measurement || null;
    const frames = e.evidence?.frames || [];
    const quotes = e.evidence?.model_quotes || [];
    const isRep = reportable.has(e.event_id);

    const frameStrip = frames.length
      ? `<div class="frames">${frames.slice(0, 5).map((f) => {
        const name = String(f).split("/").pop();
        const url = detail.video_url
          ? `/api/media/${encodeURIComponent(summary.id)}/frames/${encodeURIComponent(name)}`
          : `/specs/005-command-center/design/${f}`;
        return `<div class="frame-th" data-t="${(e.t_start + (e.t_end - e.t_start) * 0.5).toFixed(2)}" title="${esc(name)}"
          onclick="this.dispatchEvent(new CustomEvent('jump',{bubbles:true}))">
          <img src="${url}" alt="${esc(name)}" onerror="this.replaceWith(Object.assign(document.createElement('div'),{className:'hint',style:'padding:8px;text-align:center',textContent:'${esc(t("task.frameMissing"))}'}))">
        </div>`;
      }).join("")}</div>`
      : `<div class="notice warn">${esc(t("ev.framesMissing"))}
          <div class="hint" style="margin-top:4px;">${esc(t("task.frameMissingHint"))}</div></div>`;

    host.innerHTML = `
      ${card(`${t("ev.title")}`, `
        <div class="row wrap" style="gap:6px;margin-bottom:10px;">
          ${pill(esc(LANG === "zh" ? e.name_zh : e.name_en), e.label === "near_miss" ? "amber" : "red")}
          ${pill(esc(e.label === "near_miss" ? t("ev.label.nearMiss") : t("ev.label.event")), e.label === "near_miss" ? "amber" : "red")}
          ${pill(esc(t("ev.severity." + e.severity)), "grey")}
          ${pill(esc(e.state === "suspected" ? t("ev.state.suspected") : t("ev.state.confirmed")),
      e.state === "suspected" ? "amber" : "green")}
          ${pill(esc(e.reached_level || "—"), "blue")}
          ${isRep ? "" : pill(esc(t("ev.notReportable")), "amber")}
        </div>
        ${kv([
      [t("ev.range"), `<span class="mono">${fmtClock(e.t_start)} – ${fmtClock(e.t_end)}</span>`],
      e.t_contact_est != null ? [t("ev.contact"), `<span class="mono">${fmtClockMs(e.t_contact_est)}</span>`] : null,
      [t("ev.confidence"), `<span class="mono">${fmtNum(e.confidence, 2)}</span>`],
      [t("ev.entities"), (e.entities || []).length
        ? (e.entities || []).map((x) => `<div><span class="mono">${esc(x.role)}</span> ${esc(x.desc)}
             ${(x.bbox_track || []).length ? `<span class="hint">（${(x.bbox_track || []).length} 帧框轨迹）</span>` : ""}</div>`).join("")
        : "—"],
    ])}
        <div class="hint" style="margin-top:10px;">${esc(t("task.priorityGap"))}</div>
      `, { right: `<span class="pill grey mono">${esc(e.event_id)}</span>` })}

      ${card(t("ev.frames"), frameStrip, { right: `<span class="hint">${esc(t("ev.framesHint"))}</span>` })}

      ${card(t("ev.measure"), (m && (m.method || m.gap_series || m.dx_series)) ? `
        ${kv([
      [t("ev.method"), `<span class="mono" style="font-size:11px;">${esc(m.method || "—")}</span>`],
      ["verdict", `<span class="mono">${esc(m.verdict || "—")}</span>`],
      [t("ev.gap"), m.gap_px_end != null ? `<span class="mono">${fmtNum(m.gap_px_end)} ${esc(t("common.unit.px"))}</span>` : "—"],
      [t("ev.impact"), m.impact_detected ? esc(t("ev.yes")) : esc(t("ev.no"))],
      [t("ev.confidence"), `<span class="mono">${fmtNum(m.confidence, 2)}</span>`],
    ])}
        ${m.gap_series ? `<div class="hint" style="margin:10px 0 4px;">${esc(t("ev.gapSeries"))}</div>${sparkline(m.gap_series.values || m.gap_series.envelope?.max, { h: 56, color: "#FF9900" })}` : ""}
        ${m.dx_series ? `<div class="hint" style="margin:10px 0 4px;">${esc(t("ev.dxSeries"))}</div>${sparkline(m.dx_series.values || m.dx_series.envelope?.max, { h: 56 })}` : ""}
        <div class="hint" style="margin-top:8px;">${esc(t("ev.unit.pxNote"))}</div>
        ${m.notes ? `<div class="hint" style="margin-top:6px;">${esc(m.notes)}</div>` : ""}
      ` : notice(t("ev.measureMissing"), "warn"), { right: m?.event_id ? `<span class="pill grey mono">${esc(m.event_id)}</span>` : "" })}

      <div class="quote">
        <div class="section-title" style="margin-bottom:8px;">${t("ev.voice")}</div>
        ${quotes.length
        ? quotes.map((q) => `<p>「${esc(q)}」</p>`).join("")
        : `<div class="hint">${esc(t("ev.voiceMissing"))}</div>`}
      </div>

      ${(e.limitations || []).length || (e.contradictions || []).length ? card(t("ev.limitations"),
        `<ul style="margin:0;padding-left:18px;">${[...(e.limitations || []), ...(e.contradictions || [])]
          .map((x) => `<li class="hint" style="margin-bottom:4px;">${esc(localizeText(x, LANG))}</li>`).join("")}</ul>`) : ""}

      ${card(t("task.actions"), `
        <div class="act-grid">
          <button class="btn primary" data-act="review">${esc(t("ev.act.review"))}</button>
          <button class="btn" data-act="fp">${esc(t("ev.act.falsePositive"))}</button>
          <button class="btn" data-act="done">${esc(t("ev.act.reviewed"))}</button>
          <button class="btn ghost" data-act="export">${esc(t("ev.act.export"))}</button>
        </div>
        <div class="hint" style="margin-top:10px;">${esc(t("ev.act.note"))}</div>
        <div id="task-act-msg" style="margin-top:8px;"></div>`)}

      ${e.rationale ? card(t("player.scan.dynamics"), `<div class="hint-ink">${esc(e.rationale)}</div>`) : ""}`;

    // 帧缩略点击 → 跳到该时刻
    host.querySelectorAll(".frame-th").forEach((el) => {
      el.addEventListener("jump", () => player.seek(parseFloat(el.dataset.t)));
    });
    // 处置流：本地只做"提示"，不伪造回写成功
    host.querySelectorAll("[data-act]").forEach((btn) => {
      btn.onclick = () => {
        const key = { review: "review", fp: "falsePositive", done: "reviewed", export: "export" }[btn.dataset.act];
        const box = document.getElementById("task-act-msg");
        if (!box) return;
        box.innerHTML = notice(btn.dataset.act === "export"
          ? "导出入口已就绪（本地产物可下载观影包与报告）；" + esc(t("ev.act.note"))
          : `「${esc(t("ev.act." + key))}」已记录在本页会话中；${esc(t("ev.act.note"))}`, "warn");
      };
    });
  }

  function renderLayers() {
    const host = document.getElementById("task-layers");
    const rows = Object.entries((pkg && pkg.layers) || {}).map(([k, v]) => {
      const tone = { measured: "ok", pending: "warn", failed: "bad", skipped: "grey", sample: "dashed" }[v.state] || "grey";
      return `<div class="row" style="gap:8px;align-items:flex-start;margin-bottom:8px;">
        ${dotPill(esc(t("layer." + k)), tone)}
        <div class="hint" style="flex:1;">${esc(t("lstate." + v.state))}${v.note ? ` · ${esc(v.note)}` : ""}</div></div>`;
    }).join("");
    host.innerHTML = card(t("task.layers"), `<div class="hint" style="margin-bottom:8px;">${esc(t("lstate.pendingNote"))}</div>${rows}`);
  }

  /* --------------------------------------------------------- 产物与元数据 */
  const art = document.getElementById("task-artifacts");
  const has = summary.has;
  const pkgUrl = Store.mode === "dev"
    ? `/api/tasks/${encodeURIComponent(summary.id)}`
    : "/specs/005-command-center/design/player-package-sample.json";
  art.innerHTML = card(t("task.report"), `
    <div class="row wrap" style="gap:10px;">
      ${has.report ? `<a class="btn primary" href="report.html?id=${encodeURIComponent(summary.id)}">${esc(t("task.openReport"))}</a>`
      : `<button class="btn" disabled>${esc(t("task.openReport"))}</button>`}
      ${has.annotated ? `<a class="btn" href="/api/media/${encodeURIComponent(summary.id)}">${esc(t("task.openAnnotated"))}</a>` : ""}
      <a class="btn ghost" href="${pkgUrl}" download="${summary.id}-player-package.json">${esc(t("task.downloadPackage"))}</a>
    </div>
    ${!has.report ? `<div class="hint" style="margin-top:10px;">${esc(detail.notes?.join(" ") || "")}</div>` : ""}
    <div style="height:1px;background:var(--line);margin:12px 0;"></div>
    <div class="row wrap" style="gap:14px;">
      ${[["package", has.package], ["report", has.report], ["events", has.events], ["annotated", has.annotated],
      ["contact", has.contact_sheet], ["frames", has.frames], ["runlog", has.run_log]]
      .map(([k, ok]) => `<span class="hint">${esc(t("task.artifact." + k))}：
          <b style="color:${ok ? "var(--ok-ink)" : "var(--faint)"}">${ok ? esc(t("task.yes")) : esc(t("task.no"))}</b></span>`).join("")}
    </div>`);

  const plan = (pkg && pkg.plan) || {};
  const meta = document.getElementById("task-meta");
  meta.innerHTML = card(t("task.meta"), `
    <div class="g2" style="gap:14px;">
      <div>${kv([
    [t("task.video"), `<span class="mono">${esc(videoName(summary.video.uri))}</span>`],
    [t("task.resolution"), `<span class="mono">${video.width}×${video.height}${video.below_720p ? " ⚠︎" : ""}</span>`],
    [t("task.frames"), `<span class="mono">${fmtInt(video.n_frames)}</span>`],
    [t("task.fps"), `<span class="mono">${video.fps}</span>`],
    [t("task.duration"), `<span class="mono">${fmtDuration(video.duration_s)}</span>`],
    [t("task.container"), `<span class="mono">${video.container_duration_s != null ? fmtDuration(video.container_duration_s) : "—"}</span>`],
    [t("task.mismatch"), `<span class="mono">${video.duration_mismatch_s != null ? fmtNum(video.duration_mismatch_s, 3) + "s" : "—"}</span>`],
  ])}</div>
      <div>${kv([
    [t("task.pack"), `<span class="mono">${esc((pkg && pkg.scenario_pack) || "—")}</span>`],
    [t("task.generated"), fmtRelative((pkg && pkg.generated_at) || summary.generated_at, LANG)],
    [t("task.window"), `<span class="mono">${plan.window_s ?? "—"}s / ${plan.stride_s ?? "—"}s</span>`],
    [t("task.sampling"), `<span class="mono">${plan.fps ?? "—"}fps · ${plan.width ?? "—"}px</span>`],
    [t("task.budgetEst"), `<span class="mono">${plan.budget_calls_est ?? "—"}</span>`],
    [t("task.window"), `<span class="mono">${summary.windows} 窗 · ${summary.spikes} 突变</span>`],
  ])}</div>
    </div>
    ${(detail.notes || []).length ? `<div style="height:1px;background:var(--line);margin:12px 0;"></div>
      <div class="hint">${(detail.notes || []).map(esc).join("<br>")}</div>` : ""}
    ${((pkg && pkg.notes) || []).length ? `<div class="hint" style="margin-top:8px;">${((pkg && pkg.notes) || []).map(esc).join("<br>")}</div>` : ""}`);

  renderAside();
  renderCalls();

  // 运行中：任务页原先只在首次加载时画阶段条，引擎跑到 P3 界面也停在 P0/P1。
  // 这里每 2 秒取一次权威任务状态，只更新阶段条/状态行；终态后整页刷新一次以挂上播放器与报告。
  if (liveStatus) {
    const timer = setInterval(async () => {
      if (document.hidden) return;
      try {
        const fresh = await getTask(id, { force: true });
        const freshLife = fresh.platform?.status || fresh.summary?.status || "";
        const host = document.getElementById("task-stagebar");
        if (host) host.innerHTML = card("", stageBar(fresh.summary?.stages || {}, LANG), { pad: true });
        const liveEl = document.getElementById("task-live");
        if (liveEl) liveEl.textContent = liveLine(fresh);
        const pillEl = document.getElementById("task-status-pill");
        if (pillEl) {
          const key = lifecycleLabel(freshLife) || statusLabel(fresh.summary?.status);
          pillEl.textContent = t(key);
          pillEl.className = `pill ${fresh.summary?.status === "completed" ? "green" : "grey"}`;
        }
        if (!["queued", "running"].includes(freshLife)) {
          clearInterval(timer);
          if (liveEl) liveEl.textContent = t("task.live.done");
          setTimeout(() => location.reload(), 600);
        }
      } catch { /* 网络抖动：下一拍再试 */ }
    }, 2000);
  }

  async function renderCalls() {
    const host = document.getElementById("task-calls");
    if (!host) return;
    try {
      const d = await taskCalls(id);
      const rows = (d.calls || []).map((c) => `<tr>
        <td class="mono">${esc(String(c.seq))}</td>
        <td class="mono">${esc(c.stage || "—")}</td>
        <td class="mono">${esc(c.model || "—")}</td>
        <td class="mono">${c.window_start != null ? `${fmtNum(c.window_start, 2)}–${fmtNum(c.window_end, 2)}s` : "—"}</td>
        <td class="mono">${fmtInt(c.input_tokens)} / ${fmtInt(c.output_tokens)}</td>
        <td class="mono">${c.latency_s != null ? `${fmtNum(c.latency_s, 2)}s` : "—"}</td>
        <td>${c.cached ? esc(t("task.calls.hit")) : esc(t("task.calls.miss"))}</td>
        <td>${!c.ok ? `<span class="pill red">${esc(t("task.calls.failed"))}</span>`
          : c.parse_failed ? `<span class="pill amber">${esc(t("task.calls.parseFail"))}</span>`
            : `<span class="pill green">${esc(t("task.calls.ok"))}</span>`}</td>
      </tr>`).join("");
      const totals = d.totals || {};
      host.innerHTML = card(t("task.calls"), `
        <div class="hint" style="margin-bottom:8px;">${esc(t("task.calls.lead"))}</div>
        ${!d.complete ? `<div style="margin-bottom:8px;">${notice(esc(d.note || t("task.calls.incomplete")), "warn")}</div>` : ""}
        ${rows ? `<div class="cfg-tblwrap"><table class="tbl">
          <thead><tr>
            <th>#</th><th>${esc(t("task.calls.stage"))}</th><th>${esc(t("task.calls.model"))}</th>
            <th>${esc(t("task.calls.window"))}</th><th>${esc(t("task.calls.tokens"))}</th>
            <th>${esc(t("task.calls.latency"))}</th><th>${esc(t("task.calls.cache"))}</th>
            <th>${esc(t("task.calls.result"))}</th>
          </tr></thead><tbody>${rows}</tbody></table></div>
          <div class="hint" style="margin-top:8px;">${esc(t("task.calls.totals", {
            calls: fmtInt(totals.calls), cached: fmtInt(totals.cached), failed: fmtInt(totals.failed),
            inp: fmtInt(totals.input_tokens), out: fmtInt(totals.output_tokens),
          }))}</div>`
          : `<div class="hint-ink">${esc(d.note || t("task.calls.empty"))}</div>`}`);
    } catch (e) {
      host.innerHTML = card(t("task.calls"), notice(esc(e && e.message ? e.message : String(e)), "bad"));
    }
  }
}
