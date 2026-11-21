/* ============================================================================
   事件视图：按事件级/险情级分组 + 证据不完整独立分区 + 低置信度/伪影登记
   对应规格：US2 / FR-020·021（结构）·FR-022（三元组分区的硬要求）·FR-023（疑似不定型）
            ·FR-026（低置信度/伪影/跳过必须可见）·FR-028（时间口径一致）
   ========================================================================== */
import { t, registerDict, LANG } from "../i18n.js?v=20261028a";
import { autoSlot as trSlot, mountPending } from "../translate.js?v=20261121c";
import { listTasks, getTask, listAlerts, transitionAlert, alertFeedback, proposeAgentAction, confirmAgentAction } from "../api.js?v=20261118d";
import { actionCard } from "../cards.js?v=20261120a";
import { fmtClock, fmtClockMs, fmtNum } from "../format.js";
import { esc, icon, pill, card, empty, notice, pageHead } from "../ui.js";

registerDict({
  zh: {
    "eps.title": "事件",
    "eps.sub": "跨任务事件视图（含证据完整性与疑似标识）",
    "eps.filter.all": "全部",
    "eps.filter.event": "事件级",
    "eps.filter.nearMiss": "险情级",
    "eps.filter.suspected": "疑似",
    "eps.filter.incomplete": "证据不完整",
    "eps.filter.limited": "低置信度 / 伪影",
    "eps.group.main": "证据齐备（进入报告正文）",
    "eps.group.incomplete": "证据不完整（仅在报告「已知局限」中登记）",
    "eps.group.limited": "低置信度 / 伪影嫌疑 / 被跳过",
    "eps.empty": "没有符合筛选条件的事件",
    "eps.emptyHint": "换一个筛选，或先跑一次 panoptic analyze；只跑了 scan 的任务不会有事件。",
    "eps.noTasks": "还没有产物",
    "eps.badges": "标识",
    "eps.reportLimitations": "查看报告「已知局限」",
    "eps.openTask": "打开任务与证据",
    "eps.loading": "正在读取各任务事件…",
    "eps.lowConf": "低置信度（< 0.5）",
    "eps.artifact": "伪影嫌疑",
    "eps.frameCount": "{n} 帧证据",
    "eps.quotesMissing": "无模型原话",
    "eps.measureMissing": "无测量",
    "eps.alerts": "人工复核队列",
    "eps.alertsSub": "高风险 / 低置信度预警必须人工复核；系统不以自动结论替代。",
    "eps.noAlerts": "当前没有待复核预警。",
    "eps.ack": "确认收到",
    "eps.falsePositive": "标记误报",
    "eps.resolve": "标记解决",
    "eps.alertUpdated": "预警状态已更新：{status}",
    "eps.alertFailed": "预警更新失败：{reason}",
    "eps.exportEvidence": "导出证据",
    "eps.disposition": "登记处置",
    "eps.actionProposed": "已生成写操作确认卡；确认后才会执行。",
    "eps.actionFailed": "写操作失败：{reason}",
    "eps.actionDone": "写操作已执行。",
  },
  en: {
    "eps.title": "Events",
    "eps.sub": "Cross-task event view with evidence completeness and suspected flags",
    "eps.filter.all": "All",
    "eps.filter.event": "Event level",
    "eps.filter.nearMiss": "Near-miss",
    "eps.filter.suspected": "Suspected",
    "eps.filter.incomplete": "Incomplete evidence",
    "eps.filter.limited": "Low confidence / artifacts",
    "eps.group.main": "Complete evidence (enters report body)",
    "eps.group.incomplete": "Incomplete evidence (Known Limitations only)",
    "eps.group.limited": "Low confidence / artifact-suspected / skipped",
    "eps.empty": "No events match the filter",
    "eps.emptyHint": "Change the filter, or run panoptes analyze first; scan-only tasks never contain events.",
    "eps.noTasks": "No artifacts yet",
    "eps.badges": "Flags",
    "eps.reportLimitations": "Open report 'Known Limitations'",
    "eps.openTask": "Open task & evidence",
    "eps.loading": "Loading events from all tasks…",
    "eps.lowConf": "Low confidence (< 0.5)",
    "eps.artifact": "Artifact suspected",
    "eps.frameCount": "{n} evidence frames",
    "eps.quotesMissing": "no model quotes",
    "eps.measureMissing": "no measurement",
    "eps.alerts": "Human review queue",
    "eps.alertsSub": "High-risk / low-confidence alerts require human review; automated conclusions are not a substitute.",
    "eps.noAlerts": "No alerts awaiting review.",
    "eps.ack": "Acknowledge",
    "eps.falsePositive": "Mark false positive",
    "eps.resolve": "Resolve",
    "eps.alertUpdated": "Alert updated: {status}",
    "eps.alertFailed": "Alert update failed: {reason}",
    "eps.exportEvidence": "Export evidence",
    "eps.disposition": "Record disposition",
    "eps.actionProposed": "A confirmation card was created; nothing runs until you confirm.",
    "eps.actionFailed": "Write action failed: {reason}",
    "eps.actionDone": "Write action executed.",
  },
});

export async function view(ctx) {
  ctx.setTitle(t("eps.title"), t("eps.sub"));
  const only = ctx.taskId;
  ctx.main.innerHTML = card("", `<div class="hint">${esc(t("eps.loading"))}</div>`);

  const tasks = (await listTasks()).filter((x) => !only || x.id === only);
  if (!tasks.length) {
    ctx.main.innerHTML = empty(t("eps.noTasks"), t("common.banner.noData"), "alert");
    return;
  }
  let reviewAlerts = [];
  try {
    reviewAlerts = (await listAlerts({ review: true })).alerts || [];
  } catch { /* 预警数据面不可用时不影响事件列表 */ }

  const rows = [];
  for (const task of tasks) {
    try {
      const detail = await getTask(task.id);
      const reportable = new Set(detail.pkg?.reportable_event_ids || []);
      for (const ev of detail.pkg?.events || []) {
        rows.push({ task, ev, reportable: reportable.has(ev.event_id) });
      }
    } catch { /* 单个任务读失败不影响其它任务 */ }
  }

  const limitedExtra = (r) => (r.ev.confidence ?? 0) < 0.5 || (r.ev.trigger === "artifact_suspected")
    || (r.ev.limitations || []).some((x) => /伪影|artifact/i.test(x));

  let filter = "all";
  const FILTERS = {
    all: () => true,
    event: (r) => r.ev.label === "event",
    nearMiss: (r) => r.ev.label === "near_miss",
    suspected: (r) => r.ev.state === "suspected",
    incomplete: (r) => !r.reportable,
    limited: limitedExtra,
  };

  function alertCard(a) {
    const rec = LANG === "en" ? a.recommendation?.en : a.recommendation?.zh;
    return `<div class="card pad" style="margin-bottom:10px;" data-alert-id="${esc(a.alert_id)}">
      <div class="row wrap" style="gap:8px;">
        ${pill(esc(a.severity), a.severity === "high" ? "red" : "amber")}
        ${pill(esc(a.status), "grey")}
        <span class="mono hint">${esc(a.risk_type || a.alert_id)}</span>
        <span class="hint">${esc(a.assignee || "")}</span>
      </div>
      <div class="hint" style="margin-top:8px;">${esc(rec || "")}</div>
      <div class="row wrap" style="gap:8px;margin-top:10px;">
        <button class="btn sm" data-alert="${esc(a.alert_id)}" data-target="acknowledged">${esc(t("eps.ack"))}</button>
        <button class="btn sm" data-alert="${esc(a.alert_id)}" data-target="false_positive">${esc(t("eps.falsePositive"))}</button>
        <button class="btn sm primary" data-alert="${esc(a.alert_id)}" data-target="resolved">${esc(t("eps.resolve"))}</button>
      </div>
    </div>`;
  }

  function bindActionCard(cardEl) {
    const confirm = cardEl.querySelector('[data-act="confirm-action"]');
    const cancel = cardEl.querySelector('[data-act="cancel-action"]');
    if (confirm) confirm.onclick = async () => {
      confirm.disabled = true;
      try {
        const r = await confirmAgentAction(cardEl.dataset.requestId, cardEl.dataset.token);
        cardEl.innerHTML = `<div class="hint">${esc(t("eps.actionDone"))}</div>`;
        if (r.result?.href) location.href = r.result.href;
        else if (r.result?.task?.id) location.href = `analysis.html?id=${encodeURIComponent(r.result.task.id)}`;
      } catch (err) {
        confirm.disabled = false;
        ctx.notice(esc(t("eps.actionFailed", {
          reason: err && err.message ? err.message : String(err),
        })), "bad");
      }
    };
    if (cancel) cancel.onclick = () => cardEl.remove();
  }

  function render() {
    const list = rows.filter(FILTERS[filter]);
    const main = list.filter((r) => r.reportable && !limitedExtra(r));
    const incomplete = list.filter((r) => !r.reportable);
    const limited = list.filter((r) => r.reportable && limitedExtra(r));

    const cardOf = (r) => {
      const ev = r.ev;
      const flags = [];
      if (ev.state === "suspected") flags.push(pill(esc(t("ev.state.suspected")), "amber"));
      if ((ev.confidence ?? 1) < 0.5) flags.push(pill(esc(t("eps.lowConf")), "amber"));
      if (ev.trigger === "artifact_suspected") flags.push(pill(esc(t("eps.artifact")), "grey"));
      if (!(ev.evidence?.model_quotes || []).length) flags.push(pill(esc(t("eps.quotesMissing")), "grey"));
      if (!ev.evidence?.measurement) flags.push(pill(esc(t("eps.measureMissing")), "grey"));
      const contacts = (ev.entities || []).map((x) => x.desc).join(" · ") || "—";
      return `<div class="card pad" style="margin-bottom:10px;">
        <div class="row wrap" style="gap:8px;">
          ${pill(esc(LANG === "zh" ? ev.name_zh : ev.name_en), ev.label === "near_miss" ? "amber" : "red")}
          ${pill(esc(ev.label === "near_miss" ? t("ev.label.nearMiss") : t("ev.label.event")), "grey")}
          ${pill(esc(t("ev.severity." + ev.severity)), "grey")}
          <span class="mono hint">${fmtClock(ev.t_start)} – ${fmtClock(ev.t_end)}</span>
          ${ev.t_contact_est != null ? `<span class="mono hint">${esc(t("ev.contact"))} ${fmtClockMs(ev.t_contact_est)}</span>` : ""}
          <span class="hint">${esc(t("ev.confidence"))} <b class="mono">${fmtNum(ev.confidence, 2)}</b></span>
          <span class="hint">${esc(t("ev.level"))} <b class="mono">${esc(ev.reached_level || "—")}</b></span>
        </div>
        <div class="hint" style="margin-top:8px;">${esc(contacts)}</div>${trSlot(contacts)}
        ${flags.length ? `<div class="row wrap" style="gap:6px;margin-top:8px;">${flags.join("")}</div>` : ""}
        <div class="row wrap" style="gap:8px;margin-top:10px;">
          <a class="btn sm" href="analysis.html?id=${encodeURIComponent(r.task.id)}">${esc(t("eps.openTask"))}</a>
          <button class="btn sm" data-propose="export_evidence" data-task-id="${esc(r.task.id)}">${esc(t("eps.exportEvidence"))}</button>
          <button class="btn sm" data-propose="disposition" data-task-id="${esc(r.task.id)}" data-event-id="${esc(ev.event_id)}">${esc(t("eps.disposition"))}</button>
          <span class="hint">${esc(r.task.video.name)} · ${esc((ev.evidence?.frames || []).length
        ? t("eps.frameCount", { n: (ev.evidence?.frames || []).length }) : t("ev.framesMissing"))}</span>
        </div>
      </div>`;
    };

    ctx.main.innerHTML = `
      ${pageHead(esc(t("eps.title")), esc(t("eps.sub")))}
      ${card("", `
        <div class="row wrap" style="gap:8px;">
          ${Object.keys(FILTERS).map((k) =>
      `<button class="btn sm ${filter === k ? "primary" : ""}" data-f="${k}">${esc(t("eps.filter." + k))}</button>`).join("")}
          <div class="spacer"></div>
          <span class="hint">${list.length} / ${rows.length}</span>
        </div>`)}
      ${reviewAlerts.length ? card(t("eps.alerts"), `
        <div class="hint" style="margin-bottom:8px;">${esc(t("eps.alertsSub"))}</div>
        ${reviewAlerts.map(alertCard).join("")}`) : ""}
      ${list.length ? `
        ${main.length ? card(t("eps.group.main"), main.map(cardOf).join(""), { right: pill(String(main.length), "green") }) : ""}
        ${incomplete.length ? card(t("eps.group.incomplete"), incomplete.map(cardOf).join(""), { right: pill(String(incomplete.length), "amber") }) : ""}
        ${limited.length ? card(t("eps.group.limited"), limited.map(cardOf).join(""), { right: pill(String(limited.length), "grey") }) : ""}
      ` : empty(esc(t("eps.empty")), esc(t("eps.emptyHint")), "alert")}
      ${only ? `<a class="btn sm ghost" href="events.html">${esc(t("common.all"))}</a>` : ""}`;

    mountPending(ctx.main);

    ctx.main.querySelectorAll("[data-f]").forEach((b) => {
      b.onclick = () => { filter = b.dataset.f; render(); };
    });
    ctx.main.querySelectorAll("[data-propose]").forEach((b) => {
      b.onclick = async () => {
        const action = b.dataset.propose;
        const payload = { task_id: b.dataset.taskId };
        if (action === "disposition") {
          payload.event_id = b.dataset.eventId;
          payload.disposition = "review";
        }
        b.disabled = true;
        try {
          const r = await proposeAgentAction(action, payload);
          const proposal = r.action_request;
          const host = b.closest(".card");
          const wrap = document.createElement("div");
          wrap.innerHTML = actionCard({
            request_id: proposal.request_id,
            token: proposal.confirmation_token,
            action: proposal.action,
            summary: action === "export_evidence"
              ? t("eps.exportEvidence") : t("eps.disposition"),
          });
          host.appendChild(wrap);
          bindActionCard(wrap.querySelector('[data-card="action-confirm"]'));
          ctx.notice(esc(t("eps.actionProposed")), "warn");
        } catch (err) {
          b.disabled = false;
          ctx.notice(esc(t("eps.actionFailed", {
            reason: err && err.message ? err.message : String(err),
          })), "bad");
        }
      };
    });
    ctx.main.querySelectorAll('[data-card="action-confirm"]').forEach(bindActionCard);
    ctx.main.querySelectorAll("[data-alert]").forEach((b) => {
      b.onclick = async () => {
        const id = b.dataset.alert;
        const target = b.dataset.target;
        b.disabled = true;
        try {
          if (target === "false_positive") await alertFeedback(id, "false_positive", "");
          const r = await transitionAlert(id, target, "");
          reviewAlerts = reviewAlerts.filter((x) => x.alert_id !== id);
          ctx.notice(esc(t("eps.alertUpdated", { status: r.alert?.status || target })), "ok");
          render();
        } catch (err) {
          b.disabled = false;
          ctx.notice(esc(t("eps.alertFailed", {
            reason: err && err.message ? err.message : String(err),
          })), "bad");
        }
      };
    });
  }
  render();
}
