/* 报告视图：只呈现当前运行已经拥有的回答版本、覆盖与人工复核记录。 */
(function () {
  "use strict";
  const $ = (selector) => document.querySelector(selector);

  function setBadge(node, text, tone) {
    node.textContent = text;
    node.className = `badge ${tone}`;
  }

  function renderCoverage(view) {
    const { fine, index, unseen } = view.coverage;
    const duration = DutyRun.RUN.durationSec;
    const fineTrack = $("[data-report-coverage='fine']");
    fineTrack.style.left = `${DutyRun.RUN.fineStart / duration * 100}%`;
    fineTrack.style.width = `${fine / duration * 100}%`;
    $("[data-report-coverage='index']").style.width = `${index / duration * 100}%`;
    $("[data-report-coverage='unseen']").style.width = `${unseen / duration * 100}%`;
    $("#reportFineDuration").textContent = `${fine}s`;
    $("#reportIndexDuration").textContent = `${Math.floor(index / 60)}m${String(index % 60).padStart(2, "0")}s`;
    $("#reportUnseenDuration").textContent = `${Math.floor(unseen / 60)}m${String(unseen % 60).padStart(2, "0")}s`;
  }

  function render(raw) {
    const view = raw && raw.runId ? DutyRun.getView(raw) : DutyRun.getView();
    document.body.dataset.state = view.state;
    document.body.dataset.correction = view.correctionStatus === "none" ? "inactive" : "active";
    setBadge($("#reportRunBadge"), view.hasV1 ? view.reportLabel : "报告未生成", view.hasV1 ? view.tone : "grey");
    $("#reportTopMeta").textContent = view.hasV1 ? `运行 #A-1042 · 回答 v1 · ${view.reviewed ? "人工复核已记录" : "待人工复核"} · 演示数据` : "运行 #A-1042 · 尚未形成回答 · 不生成结论性报告";
    $("#reportPaperMeta").textContent = view.hasV1 ? "编号 #REP-20261024-1042 · 运行 #A-1042 · 回答 v1" : "编号 #REP-20261024-1042 · 运行 #A-1042 · 尚未生成回答";

    document.querySelectorAll(".sec-block, .report-paper-footer").forEach((node) => { node.hidden = !view.hasV1; });
    $(".report-toc").hidden = !view.hasV1;
    $("#reportUnavailable").hidden = view.hasV1;
    $("#reportVersionNotice").hidden = !view.hasV1;
    $("#reportExportButton").disabled = !view.hasV1;
    $("#reportPrintButton").disabled = !view.hasV1;
    if (!view.hasV1) return;

    renderCoverage(view);
    const notice = $("#reportVersionNotice");
    notice.className = "report-version-notice";
    if (view.correctionStatus !== "none" || view.state === "revised") {
      $("#reportVersionText").textContent = "当前是回答 v1 的历史报告。用户纠错已记录，但 v2 尚未完成；本页只能用于版本对照，不能作为重新分析结果或对外发布依据。";
    } else if (view.reviewed) {
      notice.classList.add("ok");
      $("#reportVersionText").textContent = "回答 v1 已记录人工复核，当前状态为“待交接”。复核不等于自动结案，系统没有执行外部推送。";
    } else {
      notice.classList.add("info");
      $("#reportVersionText").textContent = "本报告对应回答 v1，结论是“疑似碰擦”，仍待人工复核。图像投影重叠不等于物理接触，未查看区间不作否定。";
    }

    const reviewRecord = $("#reportReviewRecord");
    reviewRecord.hidden = !view.reviewed;
    if (view.reviewed) {
      const date = new Date(view.review.reviewedAt);
      const time = Number.isNaN(date.getTime()) ? "已记录" : date.toLocaleString("zh-CN", { hour12: false });
      $("#reportReviewText").textContent = `人工复核：同意按疑似事件转入待交接队列。时间：${time}。${view.review.note ? `备注：${view.review.note}。` : "无补充备注。"}未执行外部推送。`;
    }
    const reviewAction = $("#reportReviewAction");
    reviewAction.hidden = !view.canReview;
    reviewAction.textContent = view.reviewed ? "查看复核记录" : "打开人工复核门";
    $("#reportCorrectionAction").hidden = view.correctionStatus !== "none";
    $("#reportDispositionText").textContent = view.reviewed ? "人工复核意见已记录，建议交接时同时调阅对向机位或现场信息；当前不自动确认责任、不定损、不结案。" : "建议先核对关键原帧、覆盖边界与竞争解释；需要时补充对向机位，不要把机器推断直接写成处置事实。";
  }

  function exportReportMarkdown() {
    const view = DutyRun.getView();
    if (!view.hasV1) return false;
    const review = view.reviewed ? `人工已复核，待交接。${view.review.note ? `备注：${view.review.note}` : "无补充备注。"}` : "待人工复核。";
    const markdown = `# 九问百目 · 视频异常事件深度推理报告\n\n` +
      `- 运行：#A-1042\n- 回答版本：v1\n- 状态：${view.reportLabel}\n- 用户问题：${view.prompt}\n\n` +
      `## 1. 执行摘要\n\n当前证据支持“疑似碰擦”，不足以确认物理接触、损伤或责任。\n\n` +
      `## 2. 观察、推断与未知\n\n**观察**：当前索引范围内，白色 MPV 于 01:35 首次入镜；01:42.300 两车区域出现图像投影重叠，画面测量为 0.0px，持续约 1.25s。\n\n**推断**：变道刮擦获得投影重叠与相对姿态变化支持，但阴影遮挡和视角压缩未排除。\n\n**未知**：没有对向机位，04:20–06:12 未查看，不能确认物理接触，也不能否定未查看区间内的事件。\n\n` +
      `## 3. 证据覆盖\n\n- 视频全长：06:12（372 秒）\n- 细看：01:30–01:50（20 秒）\n- 索引：00:00–04:20（260 秒，含细看）\n- 未查看：04:20–06:12（112 秒）\n\n` +
      `## 4. 人工复核\n\n${review}系统未自动结案或执行外部推送。\n\n` +
      `## 5. 演示运行账本\n\n- 耗时：32.4 秒\n- 模型调用：快模型 4 次，强模型 3 次\n- Token：输入 34.2K，输出 7.1K\n- 演示成本：¥1.28\n\n> 本文件由交互原型生成，所有运行指标均为演示数据，不是真实模型结果或计费凭证。\n`;
    const blob = new Blob([markdown], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = "A-1042-answer-v1-report.md";
    document.body.appendChild(link);
    link.click();
    link.remove();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
    return true;
  }

  window.renderReportRun = render;
  window.exportReportMarkdown = exportReportMarkdown;
  DutyRun.subscribe(render);
  render();
})();
