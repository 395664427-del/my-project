/* 证据推理工作台的可点击原型逻辑；不调用真实模型或外部处置系统。 */
(function () {
  "use strict";

  const RUN = {
    id: "A-1042",
    durationSec: 372,
    coverage: {
      fineStart: 90,
      fineEnd: 110,
      indexEnd: 260
    },
    answer: {
      elapsedSec: 32.4,
      fastCalls: 4,
      strongCalls: 3,
      inputTokens: "34.2K",
      outputTokens: "7.1K",
      cost: "¥1.28"
    },
    reviewKey: "duty.prototype.review.A-1042"
  };

  const FRAME_TIMES = [95, 102.3, 106];
  let setRunState;
  let currentState = "answer";
  let currentFrameSec = 102.3;
  let playbackTimer = null;
  let toastTimer = null;
  let correctionRun = DutyRun.get().correction.status === "running";

  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));

  function formatTime(totalSec, milliseconds = false) {
    const safe = Math.max(0, Number(totalSec) || 0);
    const minutes = Math.floor(safe / 60);
    const seconds = Math.floor(safe % 60);
    const base = `${String(minutes).padStart(2, "0")}:${String(seconds).padStart(2, "0")}`;
    if (!milliseconds) return base;
    const ms = Math.round((safe - Math.floor(safe)) * 1000);
    return `${base}.${String(ms).padStart(3, "0")}`;
  }

  function formatDuration(totalSec) {
    const safe = Math.max(0, Math.round(totalSec));
    if (safe < 60) return `${safe}s`;
    const minutes = Math.floor(safe / 60);
    const seconds = safe % 60;
    return seconds ? `${minutes}m${String(seconds).padStart(2, "0")}s` : `${minutes}m00s`;
  }

  function showToast(message) {
    const toast = $("#prototypeToast");
    if (!toast) return;
    toast.textContent = message;
    toast.classList.add("show");
    window.clearTimeout(toastTimer);
    toastTimer = window.setTimeout(() => toast.classList.remove("show"), 3600);
  }

  function isReviewed() {
    return Boolean(DutyRun.get().review);
  }

  function bindRunNumbers() {
    const fineSeconds = RUN.coverage.fineEnd - RUN.coverage.fineStart;
    const indexSeconds = RUN.coverage.indexEnd;
    const unseenSeconds = RUN.durationSec - RUN.coverage.indexEnd;
    const totalCalls = RUN.answer.fastCalls + RUN.answer.strongCalls;
    const values = {
      fineDuration: formatDuration(fineSeconds),
      indexDuration: formatDuration(indexSeconds),
      unseenDuration: formatDuration(unseenSeconds),
      fineRange: `${formatTime(RUN.coverage.fineStart)}–${formatTime(RUN.coverage.fineEnd)}`,
      indexRange: `00:00–${formatTime(RUN.coverage.indexEnd)}`,
      unseenRange: `${formatTime(RUN.coverage.indexEnd)}–${formatTime(RUN.durationSec)}`,
      answerElapsed: `${RUN.answer.elapsedSec.toFixed(1)}s`,
      answerElapsedLong: `${RUN.answer.elapsedSec.toFixed(1)} 秒`,
      answerCalls: `${totalCalls} 次模型调用`,
      answerFast: `${RUN.answer.fastCalls} 次`,
      answerStrong: `${RUN.answer.strongCalls} 次`,
      answerFastStrong: `${RUN.answer.fastCalls} 次快 / ${RUN.answer.strongCalls} 次强`,
      answerTotalCalls: `${totalCalls} 次`,
      answerTokens: `${RUN.answer.inputTokens} / ${RUN.answer.outputTokens}`,
      answerCost: RUN.answer.cost
    };
    Object.entries(values).forEach(([key, value]) => {
      $$(`[data-bind="${key}"]`).forEach((node) => { node.textContent = value; });
    });

    const fineLeft = RUN.coverage.fineStart / RUN.durationSec * 100;
    const fineWidth = fineSeconds / RUN.durationSec * 100;
    const indexWidth = RUN.coverage.indexEnd / RUN.durationSec * 100;
    const unseenWidth = unseenSeconds / RUN.durationSec * 100;
    $$("[data-coverage='fine']").forEach((node) => {
      node.style.left = `${fineLeft}%`;
      node.style.width = `${fineWidth}%`;
      node.title = `细看 ${values.fineRange} · ${values.fineDuration}`;
    });
    $$("[data-coverage='index']").forEach((node) => {
      node.style.left = "0%";
      node.style.width = `${indexWidth}%`;
      node.title = `索引 ${values.indexRange} · ${values.indexDuration}（含细看）`;
    });
    $$("[data-coverage='unseen']").forEach((node) => {
      node.style.left = `${indexWidth}%`;
      node.style.width = `${unseenWidth}%`;
      node.title = `未查看 ${values.unseenRange} · ${values.unseenDuration}`;
    });
  }

  function paneIntro(title, description, badge, badgeClass = "grey") {
    return `<div class="pane-intro"><div><h3>${title}</h3><p>${description}</p></div>${badge ? `<span class="badge ${badgeClass}">${badge}</span>` : ""}</div>`;
  }

  function emptyPane(symbol, title, description) {
    return `<div class="empty-inspector"><div class="empty-symbol">${symbol}</div><b>${title}</b><p>${description}</p></div>`;
  }

  function taskNode(number, title, detail, route, status, statusLabel) {
    const labels = { done: "已提交", running: "进行中", pending: "待执行", skipped: "未执行" };
    return `<div class="task-node ${status}">
      <span class="node-marker">${String(number).padStart(2, "0")}</span>
      <div><div class="node-title">${title}</div><div class="node-detail">${detail}</div>${route ? `<div class="node-route">路由与增益：${route}</div>` : ""}</div>
      <span class="node-state">${statusLabel || labels[status] || status}</span>
    </div>`;
  }

  function evidenceRow(id, type, typeClass, title, copy, validity, seek, actionTab) {
    let action = "";
    if (seek != null) action = `<button class="btn sm ghost" type="button" data-seek="${seek}">查看原帧</button>`;
    else if (actionTab) action = `<button class="btn sm ghost" type="button" data-open-tab="${actionTab}">查看假设</button>`;
    return `<div class="evidence-row">
      <span class="evidence-id">${id}</span>
      <div><div class="evidence-title">${title}<span class="badge ${typeClass} evidence-type">${type}</span></div><div class="evidence-copy">${copy}</div>${validity ? `<div class="evidence-validity">有效性边界：${validity}</div>` : ""}</div>
      ${action ? `<div class="evidence-action">${action}</div>` : ""}
    </div>`;
  }

  function renderTask(state) {
    let badge = "等待确认";
    let nodes;
    let note = "节点按证据需求动态执行；简单问题可以一步结束，强模型不是必经阶段。";
    if (state === "plan") {
      nodes = [
        taskNode(1, "解析目标与证据边界", "确认两个子问题、覆盖声明和回答约束。", "用户确认后才创建运行。", "pending", "待确认"),
        taskNode(2, "建立全片轻量索引", "定位候选目标与时段，不直接形成事件结论。", "先用低成本信号收窄需要细看的范围。", "pending"),
        taskNode(3, "细看候选时段", "只有索引发现候选后才执行，提交原帧、轨迹和测量有效性。", "按候选时段分配小模型与帧预算。", "pending"),
        taskNode(4, "竞争解释与充分性检查", "仍有歧义时才调用更强复核；不足则明确未知或建议补证。", "以证据增益决定是否继续，而非固定升档。", "pending")
      ];
    } else if (state === "live") {
      badge = correctionRun ? "v2 取证中" : "第 2/3 轮";
      nodes = [
        taskNode(1, correctionRun ? "复核反馈与目标冲突" : "解析目标与证据边界", "目标、范围和覆盖约束已写入本次运行。", "已确认计划，未把反馈直接作为真值。", "done"),
        taskNode(2, "建立全片轻量索引", "已提交 00:00–04:20 的索引覆盖。", "获得候选时段，后半段仍未查看。", "done"),
        taskNode(3, correctionRun ? "重新绑定目标并补取证据" : "细看候选时段", correctionRun ? "正在重新检查目标身份，原 v1 结论保持暂停。" : "正在细看 01:34–01:46，当前只有 E1 已提交。", "等待可引用证据，不提前生成接触结论。", "running"),
        taskNode(4, "竞争解释与充分性检查", "尚未开始；只有证据达到检查条件才执行。", "可能输出支持、反证或未知，不保证得到确定结论。", "pending")
      ];
    } else if (state === "answer") {
      badge = "回答 v1 已生成";
      nodes = [
        taskNode(1, "解析目标与证据边界", "形成两个子问题和四个证据槽位。", "用户确认后执行。", "done"),
        taskNode(2, "建立全片轻量索引", "提交 00:00–04:20 索引，标记 04:20–06:12 未查看。", "把细看范围收窄到 20 秒。", "done"),
        taskNode(3, "目标跟踪与关键时段细看", "提交 E1 时间锚点、E2 投影测量和关键帧。", "小模型完成候选与轨迹，强模型复核仍有歧义的片段。", "done"),
        taskNode(4, "竞争解释与充分性检查", "保留 H1/H2/H3，发布“疑似”而非“已接触”。", "独立接触证据不足，Answer Gate 要求人工复核。", "done"),
        taskNode(5, "对向机位补证", "当前没有可用对向机位，未执行。", "覆盖缺口保留为未知，不用推测补齐。", "skipped", "无可用输入")
      ];
    } else {
      badge = "v2 尚未执行";
      nodes = [
        taskNode(1, "登记用户反馈", "反馈与 v1 回答分开保存，原结论暂停发布。", "反馈不是真值，也未进入评测数据集。", "done"),
        taskNode(2, "重新绑定目标", "核对白色 MPV 与左转黑色 SUV 的身份冲突。", "需要新的原帧和轨迹证据。", "pending"),
        taskNode(3, "补看 01:38–01:46", "同时检验目标绑定错误和投影重叠解释。", "根据新证据决定继续、修改或撤回。", "pending"),
        taskNode(4, "生成独立 v2 回答", "重新通过覆盖、证据充分性和假前提检查。", "未执行前不得显示 v2 结论。", "pending")
      ];
      note = "纠错会创建新计划和新版本；不会直接覆盖旧回答。";
    }
    return paneIntro("动态任务图", "只显示当前阶段的节点、依赖、路由原因与证据增益。", badge, state === "live" ? "info" : "grey") + `<div class="task-list">${nodes.join("")}</div>` + `<div class="pane-note">${note} 此处不展示模型隐式思维链。</div>`;
  }

  function renderEvidence(state) {
    if (state === "plan") {
      return paneIntro("证据槽位", "计划阶段只有待填槽位，没有可引用证据。", "0 条已提交") + emptyPane("00", "尚未开始取证", "确认计划后，原帧、测量、覆盖和未知会按提交时间出现在这里；不会提前显示 01:35 或 01:42 的结果。");
    }
    if (state === "live") {
      const rows = [
        evidenceRow("E1", "观察", "info", "当前索引范围内的时间锚点", "01:35 已提交目标入镜证据，可回查原帧。", "“首次”只对当前索引范围成立。", 95),
        evidenceRow("—", "待提交", "grey", "候选时段细看尚未完成", "01:34–01:46 正在处理，暂不支持接触或排除接触的结论。", "未提交内容不能进入回答。")
      ];
      return paneIntro("已提交证据", "进行中结果与可引用证据严格分开。", "1 条可引用", "info") + `<div class="evidence-list">${rows.join("")}</div>`;
    }
    if (state === "revised") {
      const rows = [
        evidenceRow("V1", "历史", "grey", "原时间锚点与投影测量已冻结", "保留用于和新目标、新证据对照，不自动继承到 v2。", "目标绑定存在争议，原推断暂停发布。", 102.3),
        evidenceRow("F1", "用户反馈", "warn", "目标可能绑定错误", "这是待验证的新线索，不是“未接触”的已经证实结论。", "需要重新取证；未进入评测留出集。")
      ];
      return paneIntro("历史证据与新反馈", "v1 证据保留，v2 尚未产生。", "等待重新取证", "warn") + `<div class="evidence-list">${rows.join("")}</div>`;
    }
    const rows = [
      evidenceRow("E1", "观察", "info", "当前索引范围内首次入镜", "01:35 白色 MPV 首次出现在已索引画面中。", "不能外推为整段视频或现实中的绝对首次。", 95),
      evidenceRow("E2", "观察＋测量", "info", "01:42.300 图像投影重叠", "目标区域投影测量为 0.0px，持续约 1.25s。", "单目投影、阴影和遮挡；不等于物理间隙或接触。", 102.3),
      evidenceRow("I1", "推断", "warn", "疑似变道刮擦", "E2 与姿态变化提供支持，但 H2/H3 仍未排除。", "只能作为疑似线索，需人工复核。", null, "hypotheses"),
      evidenceRow("U1", "未知", "grey", "接触、损伤、责任与未查看区间", "没有对向机位；04:20–06:12 未查看。", "未查看不等于没有；不能作责任认定。")
    ];
    return paneIntro("证据化回答", "每条观察、推断和未知都可追溯到原帧或覆盖声明。", "4 条", "info") + `<div class="evidence-list">${rows.join("")}</div>` + `<div class="pane-note">细看 <b data-bind="fineDuration">20s</b>；索引 <b data-bind="indexDuration">4m20s</b>（含细看）；未查看 <b data-bind="unseenDuration">1m52s</b>。所有数字由同一运行数据计算。</div>`;
  }

  function hypothesisTable(rows) {
    return `<p class="calibration-note">当前没有适用的可靠性校准，不显示概率或伪精确分数。“未排除”表示仍需证据，不表示假设成立。</p><div class="hypothesis-wrap"><table class="ach-table hypothesis-table"><thead><tr><th style="width:22%;">竞争解释</th><th style="width:15%;">当前状态</th><th style="width:32%;">现有支持或反证</th><th>未知与下一步</th></tr></thead><tbody>${rows.map((row) => `<tr><td><b>${row[0]}</b></td><td><span class="badge ${row[2]}">${row[1]}</span></td><td class="support">${row[3]}</td><td class="unknown">${row[4]}</td></tr>`).join("")}</tbody></table></div>`;
  }

  function renderHypotheses(state) {
    if (state === "plan") {
      return paneIntro("竞争解释", "在证据提交前不预设哪个解释会胜出。", "尚未评估") + emptyPane("H?", "尚未形成可评估假设", "系统会在候选证据出现后保留多个解释，并记录支持、反证和未知。");
    }
    if (state === "live") {
      return paneIntro("竞争解释", "当前只收集证据，不发布排除或确认结论。", "收集中", "info") + hypothesisTable([
        ["H1 · 变道刮擦", "收集中", "info", "候选投影关系正在细看，尚不能引用。", "等待完整关键帧与测量有效性。"],
        ["H2 · 正常交错未接触", "收集中", "grey", "尚无足够反证。", "需要独立接触证据或更清楚视角。"],
        ["H3 · 阴影或视差伪影", "收集中", "grey", "阴影与单目视角是已知风险。", "需要标定信息或替代机位。"]
      ]);
    }
    if (state === "revised") {
      return paneIntro("纠错后的假设集", "用户反馈新增调查方向，但不会自动变成事实。", "v2 待取证", "warn") + hypothesisTable([
        ["H1 · v1 变道刮擦", "暂停发布", "warn", "原 E2 仍保留为历史证据。", "目标身份有争议，需重新绑定后再评估。"],
        ["H4 · 目标绑定错误", "用户反馈·待验证", "grey", "当前只有用户反馈，没有独立证据。", "回看原帧、轨迹与目标 ID，不能只改文案。"]
      ]);
    }
    return paneIntro("竞争解释与证据充分性", "支持、反证和未知并列展示，不输出未校准概率。", "回答 v1 · 待复核", "warn") + hypothesisTable([
      ["H1 · 变道刮擦", "有支持·待复核", "warn", "E2 投影重叠与姿态变化提供支持。", "阴影遮挡未排除；缺少独立接触证据。"],
      ["H2 · 正常交错未接触", "未排除", "grey", "现有反证不足，不能因投影重叠而排除。", "需要更清楚机位、连续帧或现场信息。"],
      ["H3 · 阴影或视差伪影", "未排除", "grey", "异常区域存在阴影，单目投影有压缩风险。", "缺少标定与独立视角，不能宣称已排除。"]
    ]);
  }

  function auditMetrics(items) {
    return `<div class="audit-metrics">${items.map((item) => `<div class="audit-metric"><span>${item[0]}</span><b>${item[1]}</b></div>`).join("")}</div>`;
  }

  function auditLog(items) {
    return `<ul class="audit-log">${items.map((item) => `<li${item[2] ? ` id="${item[2]}" hidden` : ""}><time${item[2] ? ' id="reviewAuditTime"' : ""}>${item[0]}</time><span${item[2] ? ' id="reviewAuditText"' : ""}>${item[1]}</span></li>`).join("")}</ul>`;
  }

  function renderAudit(state) {
    const totalCalls = RUN.answer.fastCalls + RUN.answer.strongCalls;
    let metrics;
    let entries;
    let badge;
    if (state === "plan") {
      badge = "预算待确认";
      metrics = [["预计耗时", "20–40 秒"], ["模型调用上限", "7 次"], ["实际成本", "待计量"], ["人工复核", "未开始"]];
      entries = [["T+00.0s", "分析计划已生成，等待用户确认；尚未发生模型调用。"]];
    } else if (state === "live") {
      badge = "实时账本";
      metrics = [["当前耗时", "14.2 秒"], ["快 / 强模型", "2 次 / 0 次"], ["Token", "计量中"], ["当前成本", "计量中"]];
      entries = [["T+00.0s", correctionRun ? "v2 计划已确认，反馈仍待证据验证。" : "计划已确认，运行已创建。"], ["T+08.2s", "轻量索引提交 00:00–04:20；未查看区间已登记。"], ["T+14.2s", "细看进行中；尚未生成回答。"]];
    } else if (state === "revised") {
      badge = "v1 冻结 · v2 未开始";
      metrics = [["v1 耗时", `${RUN.answer.elapsedSec.toFixed(1)} 秒`], ["v1 模型调用", `${totalCalls} 次`], ["v2 调用", "0 次"], ["评测数据集", "未提交"]];
      entries = [["当前", "用户反馈已记录，v1 回答暂停发布。"], ["待执行", "重新绑定目标、补取证据并生成独立 v2；未自动进入留出集。"]];
    } else {
      badge = "回答 v1 · 演示账本";
      metrics = [["总推理耗时", `${RUN.answer.elapsedSec.toFixed(1)} 秒`], ["快 / 强模型", `${RUN.answer.fastCalls} 次 / ${RUN.answer.strongCalls} 次`], ["总模型调用", `${totalCalls} 次`], ["演示成本", RUN.answer.cost]];
      entries = [
        ["T+00.0s", "计划确认，创建运行与证据槽位。"],
        ["T+08.2s", "提交索引覆盖 00:00–04:20。"],
        ["T+24.6s", "提交细看覆盖 01:30–01:50，共 20 秒。"],
        ["T+32.4s", "生成回答 v1：疑似碰擦；Answer Gate 要求人工复核。"],
        ["待记录", "人工复核后在这里追加意见；不执行自动结案或外部推送。", "reviewAuditEntry"]
      ];
    }
    return paneIntro("运行与人工审计", "模型调用、覆盖、回答状态和人工动作来自同一运行记录。", badge, "grey") + auditMetrics(metrics) + auditLog(entries) + `<div class="pane-note">原型中的耗时、Token 和成本均为演示数据，不是真实计费。审计展示系统行动与人工操作，不包含模型隐式思维链。</div>`;
  }

  function renderInspector(state) {
    $("#tab-task").innerHTML = renderTask(state);
    $("#tab-evidence").innerHTML = renderEvidence(state);
    $("#tab-hypotheses").innerHTML = renderHypotheses(state);
    $("#tab-audit").innerHTML = renderAudit(state);
  }

  function activateInspectorTab(tabId, focus = false) {
    const button = $(`[data-inspector-tab="${tabId}"]`);
    if (!button) return;
    $$("[data-inspector-tab]").forEach((node) => {
      const active = node === button;
      node.classList.toggle("active", active);
      node.setAttribute("aria-selected", String(active));
      node.tabIndex = active ? 0 : -1;
    });
    $$(".reasoning-pane").forEach((pane) => {
      const active = pane.id === `tab-${tabId}`;
      pane.classList.toggle("active", active);
      pane.hidden = !active;
    });
    if (focus) button.focus();
  }

  function updateTimelineAria(sec) {
    const timeline = $("#timelineTrack");
    if (!timeline) return;
    timeline.setAttribute("aria-valuenow", String(Math.round(sec)));
    timeline.setAttribute("aria-valuetext", `${formatTime(sec, true)}，共 ${formatTime(RUN.durationSec)}`);
  }

  function seekTime(sec, announce = false) {
    const nearest = FRAME_TIMES.reduce((best, value) =>
      Math.abs(value - sec) < Math.abs(best - sec) ? value : best, FRAME_TIMES[0]);
    currentFrameSec = nearest;
    const firstFrame = nearest === 95;
    const finalFrame = nearest === 106;
    const img = $("#mainFrameImg");
    if (img) {
      img.src = firstFrame ? "assets/frame-a.jpg" : "assets/frame-b.jpg";
      img.alt = firstFrame ? "01:35 当前索引范围内首次入镜证据帧" : `${formatTime(nearest)} 投影关系证据帧`;
    }
    $("#hudTime").textContent = formatTime(nearest, true);
    $("#playerTime").textContent = `${formatTime(nearest)} / ${formatTime(RUN.durationSec)}`;
    $("#timelineCursor").style.left = `${nearest / RUN.durationSec * 100}%`;
    $("#boxMoto").style.display = firstFrame ? "none" : "block";
    $("#boxMpv").style.display = firstFrame ? "none" : "block";
    const mpvTag = $("#boxMpv .ar-tag");
    const motoTag = $("#boxMoto .ar-tag");
    if (mpvTag) mpvTag.textContent = "目标 A：白色 MPV";
    if (motoTag) motoTag.textContent = finalFrame ? "目标 B：摩托车（分离后）" : "目标 B：摩托车（投影重叠）";
    $$("[data-seek]").forEach((node) => {
      const active = Math.abs(Number(node.dataset.seek) - nearest) < 0.2;
      node.classList.toggle("active", active);
      if (node.classList.contains("kframe-item")) node.setAttribute("aria-pressed", String(active));
    });
    updateTimelineAria(nearest);
    if (announce) showToast(`已定位到 ${formatTime(nearest, true)}；当前为原型关键帧。`);
  }

  function renderMonitor(state) {
    const stageMode = $("#stageMode");
    const stageHint = $("#stageHint");
    const stageEvidenceState = $("#stageEvidenceState");
    stopPlayback();
    if (state === "plan") {
      $("#mainFrameImg").src = "assets/frame-a.jpg";
      $("#mainFrameImg").alt = "原始素材预览，尚未开始取证";
      $("#hudTime").textContent = "--:--.---";
      $("#playerTime").textContent = `00:00 / ${formatTime(RUN.durationSec)}`;
      $("#timelineCursor").style.left = "0%";
      $("#boxMpv").style.display = "none";
      $("#boxMoto").style.display = "none";
      stageMode.textContent = "SOURCE PREVIEW";
      stageHint.textContent = "原始素材预览 · 未开始取证";
      stageEvidenceState.textContent = "等待计划确认";
      $$("[data-coverage='unseen']").forEach((node) => {
        node.style.left = "0%";
        node.style.width = "100%";
        node.title = "尚未开始取证，当前没有覆盖";
      });
      updateTimelineAria(0);
      return;
    }
    if (state === "live") {
      seekTime(95);
      stageMode.textContent = "ANALYZING";
      stageHint.textContent = correctionRun ? "纠错后重新取证 · v2 计划" : "仅显示已提交证据";
      stageEvidenceState.textContent = correctionRun ? "正在重新绑定目标" : "关键时段细看中";
      return;
    }
    seekTime(102.3);
    stageMode.textContent = state === "revised" ? "V1 EVIDENCE" : "EVIDENCE FRAME";
    stageHint.textContent = state === "revised" ? "v1 历史证据 · 原结论暂停发布" : "图像投影测量 · 非物理接触定论";
    stageEvidenceState.textContent = state === "revised" ? "等待重新取证" : "回答 v1 · 待人工复核";
  }

  function renderReviewState() {
    const reviewed = isReviewed();
    const record = reviewed ? DutyRun.get().review : null;
    document.body.classList.toggle("is-reviewed", reviewed);
    $$("[data-review-button-label]").forEach((node) => {
      node.textContent = reviewed ? "查看复核记录" : "人工复核";
    });
    const hero = $(".hero-conclusion");
    if (hero) hero.classList.toggle("confirmed", reviewed);
    const heroBadge = $("#heroReviewBadge");
    if (heroBadge) {
      heroBadge.textContent = reviewed ? "疑似碰擦 · 人工已复核" : "疑似碰擦 · 待人工复核";
      heroBadge.classList.toggle("warn", !reviewed);
      heroBadge.classList.toggle("ok", reviewed);
    }
    const machineState = $("#machineReviewState");
    if (machineState) machineState.textContent = correctionRun ? "v1 历史回答 · v2 未完成" : (reviewed ? "人工已复核 · 待交接" : "机器分析完成 · 待人工复核");
    if (currentState === "answer" && !correctionRun) {
      $("#stageEvidenceState").textContent = reviewed ? "人工已复核 · 待交接" : "回答 v1 · 待人工复核";
      $("#runStateLabel").textContent = reviewed ? "回答 v1 · 人工已复核 · 待交接" : "回答 v1 · 待人工复核";
    }
    const reviewAudit = $("#reviewAuditEntry");
    if (reviewAudit) {
      reviewAudit.hidden = !reviewed;
      if (reviewed) {
        $("#reviewAuditText").textContent = `人工复核：同意按疑似事件交接${record && record.note ? `；备注：${record.note}` : ""}。未执行外部推送。`;
        const reviewTime = $("#reviewAuditTime");
        if (reviewTime) {
          const date = record && record.reviewedAt ? new Date(record.reviewedAt) : null;
          reviewTime.textContent = date && !Number.isNaN(date.getTime()) ? date.toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit", second: "2-digit" }) : "已记录";
        }
      }
    }
  }

  function renderState(state) {
    currentState = state;
    const labels = {
      plan: "计划待确认 · 尚未取证",
      live: correctionRun ? "v2 重新取证中" : "取证中 · 仅显示已提交结果",
      answer: correctionRun ? "当前为 v1 历史回答 · v2 未完成" : "回答 v1 · 待人工复核",
      revised: "反馈已记录 · v1 暂停发布"
    };
    $("#runStateLabel").textContent = labels[state] || state;
    document.body.dataset.correction = correctionRun ? "active" : "inactive";
    const liveTitle = $("#liveTitle");
    const liveSubtitle = $("#liveSubtitle");
    const liveAction = $("#liveAction");
    if (correctionRun) {
      liveTitle.textContent = "正在按反馈重新取证";
      liveSubtitle.textContent = "v2 计划 · 第 1/3 轮 · 尚未形成新回答";
      liveAction.textContent = "正在重新绑定目标，并回看 01:38–01:46；用户反馈尚未作为真值。";
    } else {
      liveTitle.textContent = "正在多轮深度取证";
      liveSubtitle.textContent = "第 2/3 轮 · 已耗时 14.2s · 尚未形成回答";
      liveAction.textContent = "正在细看 01:34–01:46；只有已提交证据会进入回答。";
    }
    const reportLabel = $("#reportLinkLabel");
    if (reportLabel) reportLabel.textContent = correctionRun ? "查看 v1 历史报告" : "查看分析报告";
    renderInspector(state);
    bindRunNumbers();
    renderMonitor(state);
    renderReviewState();
    activateInspectorTab(state === "answer" ? "evidence" : "task");
  }

  function startAnalysis() {
    DutyRun.startNew(DutyRun.get().prompt);
    correctionRun = false;
    setRunState("live");
    showToast("演示：计划已确认，进入取证状态；未调用真实模型。");
  }

  function beginCorrection(text) {
    const fallback = "纠错：01:42 的目标不是白色 MPV，而是左转黑色 SUV。请重新绑定目标并取证。";
    const correction = (text || $("#chatInput").value || DutyRun.get().correction.text || fallback).trim();
    $("#correctionText").textContent = correction;
    $("#chatInput").value = correction;
    correctionRun = false;
    DutyRun.setCorrection("pending", correction);
    setRunState("revised");
    showToast("反馈已记录，待重新取证；未覆盖原回答，也未进入评测数据集。");
  }

  function startReinvestigation() {
    correctionRun = true;
    DutyRun.setCorrection("running");
    setRunState("live");
    showToast("演示：已创建 v2 重新取证计划，用户反馈仍待证据验证。");
  }

  function appendFollowup(text) {
    const host = $("#answerFollowups");
    const item = document.createElement("div");
    item.className = "followup-item";
    const question = document.createElement("b");
    question.textContent = `追问：${text}`;
    const response = document.createElement("div");
    response.textContent = "已记录。真实运行时会先检查现有证据是否足够，再决定直接回答或创建新的取证计划；本原型未调用模型。";
    item.append(question, response);
    host.appendChild(item);
    showToast("追问已记录（原型未调用真实模型）。");
  }

  function sendChat() {
    const input = $("#chatInput");
    const text = input.value.trim();
    if (!text) {
      input.focus();
      showToast("请先输入追问或纠错内容。 ");
      return;
    }
    if (/纠错|误报|不是|错误|重新绑定|目标.*(?:改|换)/.test(text)) {
      beginCorrection(text);
      return;
    }
    if (currentState !== "answer") {
      showToast("请先完成当前取证，或在演示状态中切换到“回答”。 ");
      return;
    }
    appendFollowup(text);
    input.value = "";
  }

  function openReviewGate() {
    if (currentState !== "answer" || correctionRun) {
      showToast(correctionRun ? "v2 尚未完成，当前不能复核历史回答。 " : "当前还没有可复核的回答。 ");
      return;
    }
    if (isReviewed()) {
      activateInspectorTab("audit");
      $("#inspectorCard").scrollIntoView({ behavior: "smooth", block: "nearest" });
      showToast("复核意见已记录在审计页；本原型未执行外部推送。 ");
      return;
    }
    const dialog = $("#reviewDialog");
    $("#reviewAck").checked = false;
    $("#confirmReviewBtn").disabled = true;
    dialog.showModal();
  }

  function confirmReview() {
    const ack = $("#reviewAck");
    if (!ack.checked) return;
    const note = $("#reviewNote").value.trim();
    DutyRun.recordReview(note);
    const auditTime = $("#reviewAuditTime");
    const auditText = $("#reviewAuditText");
    if (auditTime) auditTime.textContent = formatTime(new Date().getHours() * 3600 + new Date().getMinutes() * 60 + new Date().getSeconds());
    if (auditText) auditText.textContent = `人工复核：同意按疑似事件交接${note ? `；备注：${note}` : ""}。未执行外部推送。`;
    $("#reviewDialog").close();
    renderReviewState();
    activateInspectorTab("audit");
    showToast("复核意见已记录，状态转为“待交接”；未自动结案或推送。 ");
  }

  function requestMoreEvidence() {
    $("#reviewDialog").close();
    $("#chatInput").value = "现有证据不足，请补充取证后再回答。";
    $("#chatInput").focus();
    showToast("已填入补充取证请求，尚未改变机器结论。 ");
  }

  function resetDemo() {
    DutyRun.reset();
    correctionRun = false;
    window.location.href = "investigate.html?s=answer";
  }

  function stopPlayback() {
    if (playbackTimer) window.clearInterval(playbackTimer);
    playbackTimer = null;
    const playButton = $("#playButton");
    if (playButton) {
      playButton.dataset.playing = "0";
      playButton.setAttribute("aria-label", "播放关键帧序列");
      playButton.innerHTML = '<svg width="15" height="15" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M8 5v14l11-7Z"/></svg>';
    }
  }

  function togglePlayback() {
    if (currentState === "plan") {
      showToast("计划尚未确认，当前只有素材预览。 ");
      return;
    }
    if (playbackTimer) {
      stopPlayback();
      return;
    }
    const button = $("#playButton");
    button.dataset.playing = "1";
    button.setAttribute("aria-label", "暂停关键帧序列");
    button.innerHTML = '<svg width="15" height="15" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="M6 5h4v14H6Zm8 0h4v14h-4Z"/></svg>';
    let index = Math.max(0, FRAME_TIMES.indexOf(currentFrameSec));
    playbackTimer = window.setInterval(() => {
      index += 1;
      if (index >= FRAME_TIMES.length) {
        stopPlayback();
        return;
      }
      seekTime(FRAME_TIMES[index]);
    }, 1100);
  }

  function handleTimelineKey(event) {
    const keys = ["ArrowLeft", "ArrowRight", "Home", "End"];
    if (!keys.includes(event.key)) return;
    event.preventDefault();
    if (currentState === "plan") return;
    if (event.key === "Home") seekTime(FRAME_TIMES[0], true);
    else if (event.key === "End") seekTime(FRAME_TIMES[FRAME_TIMES.length - 1], true);
    else {
      const delta = event.key === "ArrowRight" ? 5 : -5;
      seekTime(Math.min(RUN.durationSec, Math.max(0, currentFrameSec + delta)), true);
    }
  }

  function bindEvents() {
    $$("[data-inspector-tab]").forEach((button) => {
      button.addEventListener("click", () => activateInspectorTab(button.dataset.inspectorTab));
      button.addEventListener("keydown", (event) => {
        if (!["ArrowLeft", "ArrowRight"].includes(event.key)) return;
        event.preventDefault();
        const tabs = $$("[data-inspector-tab]");
        const current = tabs.indexOf(button);
        const delta = event.key === "ArrowRight" ? 1 : -1;
        const next = tabs[(current + delta + tabs.length) % tabs.length];
        activateInspectorTab(next.dataset.inspectorTab, true);
      });
    });
    $$("[data-seek]").forEach((button) => {
      button.addEventListener("click", (event) => {
        event.stopPropagation();
        seekTime(Number(button.dataset.seek), true);
      });
    });
    $$("[data-open-tab]").forEach((button) => {
      button.addEventListener("click", () => {
        activateInspectorTab(button.dataset.openTab);
        $("#inspectorCard").scrollIntoView({ behavior: "smooth", block: "nearest" });
      });
    });
    // 页签内容会随状态重建，动态按钮使用事件委托。
    $("#inspectorCard").addEventListener("click", (event) => {
      const seekButton = event.target.closest("[data-seek]");
      if (seekButton) {
        event.stopPropagation();
        seekTime(Number(seekButton.dataset.seek), true);
        return;
      }
      const tabButton = event.target.closest("[data-open-tab]");
      if (tabButton) activateInspectorTab(tabButton.dataset.openTab);
    });
    $$("[data-insert]").forEach((button) => {
      button.addEventListener("click", () => {
        const input = $("#chatInput");
        input.value = `${button.dataset.insert} `;
        input.focus();
        showToast("已插入指令前缀，请补充具体要求；原型未执行真实框选。 ");
      });
    });
    $$("[data-review-seek]").forEach((button) => {
      button.addEventListener("click", () => {
        $("#reviewDialog").close();
        seekTime(Number(button.dataset.reviewSeek), true);
        activateInspectorTab("evidence");
      });
    });
    $("#timelineTrack").addEventListener("click", (event) => {
      if (currentState === "plan") return;
      const rect = event.currentTarget.getBoundingClientRect();
      const sec = (event.clientX - rect.left) / rect.width * RUN.durationSec;
      seekTime(sec, true);
    });
    $("#timelineTrack").addEventListener("keydown", handleTimelineKey);
    $("#playButton").addEventListener("click", togglePlayback);
    $("#sendChatBtn").addEventListener("click", sendChat);
    $("#chatInput").addEventListener("keydown", (event) => {
      if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) {
        event.preventDefault();
        sendChat();
      }
    });
    $("#reviewAck").addEventListener("change", (event) => {
      $("#confirmReviewBtn").disabled = !event.target.checked;
    });
    $("#confirmReviewBtn").addEventListener("click", confirmReview);
    $("#moreEvidenceBtn").addEventListener("click", requestMoreEvidence);
  }

  function init() {
    window.seekTime = seekTime;
    window.startAnalysis = startAnalysis;
    window.beginCorrection = beginCorrection;
    window.startReinvestigation = startReinvestigation;
    window.openReviewGate = openReviewGate;
    window.sendChat = sendChat;
    window.resetDemo = resetDemo;
    window.switchInspectorTab = activateInspectorTab;
    const params = new URLSearchParams(location.search);
    const queryPrompt = params.get("q");
    if (queryPrompt) DutyRun.setPrompt(queryPrompt);
    const run = DutyRun.get();
    correctionRun = run.correction.status === "running";
    $("#userQueryCard").textContent = run.prompt;
    if (run.correction.text) $("#correctionText").textContent = run.correction.text;
    bindRunNumbers();
    Duty.boot("investigate");
    bindEvents();
    setRunState = Duty.initState(run.state, (state) => {
      DutyRun.setState(state);
      renderState(state);
    });
    if (params.get("correction") === "1") beginCorrection();
    else if (params.get("review") === "1") openReviewGate();
    if (params.has("correction") || params.has("review")) {
      const url = new URL(location.href);
      url.searchParams.delete("correction");
      url.searchParams.delete("review");
      history.replaceState(null, "", url);
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init, { once: true });
  } else {
    init();
  }
})();
