/* 首页当前案件视图：所有读数来自 DutyRun，不单独维护另一套结论。 */
(function () {
  "use strict";
  const $ = (selector) => document.querySelector(selector);
  const $$ = (selector) => Array.from(document.querySelectorAll(selector));

  function formatDuration(seconds) {
    if (!seconds) return "0s";
    const minutes = Math.floor(seconds / 60);
    const rest = seconds % 60;
    return minutes ? `${minutes}m${String(rest).padStart(2, "0")}s` : `${rest}s`;
  }

  function setBadge(node, text, tone) {
    if (!node) return;
    node.textContent = text;
    node.className = `badge ${tone}`;
  }

  function renderProgress(view) {
    const stage = view.reviewed && view.state === "answer" ? 3 : ({ plan: 0, live: 1, answer: 2, revised: 2 }[view.state]);
    let statuses = ["等待确认", "尚未开始", "未生成", "未开始"];
    if (view.state === "live") {
      statuses = ["计划已确认", view.correctionStatus === "running" ? "v2 重新取证中" : "索引与细看中", view.hasV1 ? "v1 仅作历史记录" : "未生成", "未开始"];
    } else if (view.state === "answer") {
      statuses = ["计划已确认", "覆盖已提交", view.correctionStatus === "none" ? "回答 v1 已生成" : "v1 历史回答", view.reviewed ? "已复核 · 待交接" : "待人工复核"];
    } else if (view.state === "revised") {
      statuses = ["v1 已完成", "等待补充取证", "v1 暂停发布", "等待 v2 结果"];
    }
    $$("#homeRunProgress [data-step]").forEach((item, index) => {
      item.classList.toggle("done", index < stage);
      item.classList.toggle("current", index === stage);
      const status = item.querySelector("[data-step-status]");
      if (status) status.textContent = statuses[index];
    });
  }

  function renderCoverage(view) {
    const { fine, index, unseen } = view.coverage;
    const duration = DutyRun.RUN.durationSec;
    const fineTrack = $("[data-home-coverage='fine']");
    fineTrack.style.left = `${DutyRun.RUN.fineStart / duration * 100}%`;
    fineTrack.style.width = `${fine / duration * 100}%`;
    $("[data-home-coverage='index']").style.width = `${index / duration * 100}%`;
    $("[data-home-coverage='unseen']").style.width = `${unseen / duration * 100}%`;
    $("#homeFineLegend").textContent = view.state === "plan" ? "细看未开始" : (view.state === "live" ? "细看进行中" : `细看 ${formatDuration(fine)}`);
    $("#homeIndexLegend").textContent = index ? `索引 ${formatDuration(index)}${fine ? "（含细看）" : ""}` : "索引未开始";
    $("#homeUnseenLegend").textContent = `未查看 ${formatDuration(unseen)}`;
    const notes = {
      plan: "尚未开始查看视频。计划确认前不展示候选帧、事件结论或报告。",
      live: view.correctionStatus === "running" ? "v2 正在重新绑定目标与补取证据；当前覆盖属于运行进度，v1 结论不能当作新结果。" : "已提交 00:00–04:20 轻量索引；细看尚未完成，当前不能发布接触结论。",
      answer: "结论只在已提交覆盖内成立；04:20–06:12 未查看，不能据此宣称后面没有事件。",
      revised: "当前显示 v1 的覆盖边界。用户反馈仍待重新取证，不会自动成为事实或评测真值。"
    };
    $("#homeCoverageNote").textContent = notes[view.state];
  }

  function renderDisposition(view) {
    const title = $("#homeDispositionTitle");
    const copy = $("#homeDispositionText");
    const work = $("#homeWorkAction");
    if (view.state === "plan") {
      title.textContent = "等待确认分析计划";
      copy.textContent = "先确认目标、证据槽位和调用上限，再开始查看视频。";
      work.textContent = "确认分析计划";
    } else if (view.state === "live") {
      title.textContent = view.correctionStatus === "running" ? "v2 正在重新取证" : "正在建立证据与覆盖";
      copy.textContent = view.correctionStatus === "running" ? "v1 已转为历史回答；v2 尚未形成，不会用用户反馈替代证据。" : "只展示已提交证据，尚未生成事件回答或报告。";
      work.textContent = "查看取证进度";
    } else if (view.state === "revised") {
      title.textContent = "反馈已记录，v1 暂停发布";
      copy.textContent = "下一步是创建独立 v2 计划并重新取证，而不是直接修改原结论。";
      work.textContent = "处理纠错反馈";
    } else if (view.correctionStatus !== "none") {
      title.textContent = "当前仅保留 v1 历史回答";
      copy.textContent = "v2 尚未完成，历史报告只用于对照，不能作为重新分析结果。";
      work.textContent = "查看历史证据";
    } else if (view.reviewed) {
      title.textContent = "人工已复核，等待交接";
      copy.textContent = "复核意见已进入审计记录；系统没有自动结案，也没有执行外部推送。";
      work.textContent = "进入证据审阅";
    } else {
      title.textContent = "疑似碰擦，仍待人工复核";
      copy.textContent = "投影重叠支持候选事件，但物理接触、损伤与责任仍不能由当前画面单独确认。";
      work.textContent = "进入证据审阅";
    }
    work.href = "investigate.html";

    const report = $("#homeReportAction");
    report.hidden = !view.hasV1;
    report.textContent = view.correctionStatus === "none" ? "查看回答 v1 报告" : "查看 v1 历史报告";
    const review = $("#homeReviewAction");
    review.hidden = !view.canReview;
    review.textContent = view.reviewed ? "查看复核记录" : "人工复核";

    const audit = $("#homeAuditLine");
    if (view.state === "plan") audit.textContent = "模型调用 0 次 · 尚未产生回答或报告";
    else if (view.state === "live" && view.correctionStatus === "none") audit.textContent = "当前耗时 14.2s · 快模型 2 次 / 强模型 0 次 · 计量中";
    else audit.textContent = `回答 v1 · ${DutyRun.RUN.elapsedSec.toFixed(1)}s · 快模型 ${DutyRun.RUN.fastCalls} 次 / 强模型 ${DutyRun.RUN.strongCalls} 次 · 演示成本 ${DutyRun.RUN.cost}`;
  }

  function render(raw) {
    const view = raw && raw.runId ? DutyRun.getView(raw) : DutyRun.getView();
    document.body.dataset.state = view.state;
    document.body.dataset.correction = view.correctionStatus === "none" ? "inactive" : "active";
    setBadge($("#homeRunState"), view.label, view.tone);
    $("#homeAnswerVersion").textContent = view.hasV1 ? (view.correctionStatus === "none" ? "回答 v1" : "v1 历史 · v2 未完成") : "尚未生成回答";
    $("#homeRunPrompt").textContent = view.prompt;
    renderProgress(view);
    renderCoverage(view);
    renderDisposition(view);

    const shortLabels = { plan: "计划待确认", live: view.correctionStatus === "running" ? "v2 取证中" : "取证中", answer: view.reviewed ? "待交接" : "待人工复核", revised: "待重新取证" };
    setBadge($("#sideRunState"), shortLabels[view.state], view.tone);
    const reportBadge = $("#sideReportState");
    reportBadge.hidden = !view.hasV1;
    reportBadge.textContent = view.correctionStatus !== "none" ? "v1 历史" : (view.reviewed ? "v1 已复核" : "v1 待复核");
    reportBadge.className = `badge ${view.reviewed ? "ok" : "warn"}`;
  }

  window.renderHomeRun = render;
  DutyRun.subscribe(render);
  render();
})();
