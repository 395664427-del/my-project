/* ============================================================================
   S5 分析报告 · 原型 prototypes/report.html
   - 左章节目录 + 右侧报告纸（双 lockup：九问百目 Panoptes）
   - 六章节：执行摘要 / 事件时间线 / 逐事件证据链 / 已知局限 / 参数与成本 / 人工复核建议
   - 双语版本：**一次运行只产出一版报告语言**（--lang 决定）。界面可以切，
     但产物原文不翻译——页面把这件事说清楚，不假装有另一版。
   - 数据同源：报告页与事件卡/工作台读同一份观影包与平台记录（FR-032）
   ========================================================================== */
import { t, LANG, registerDict } from "../i18n.js?v=20261028a";
import { coverageCardHtml } from "../reasoning.js?v=20261118f";
import { getTask, getTaskAgentRun, setDisposition, artifactUrl, evidenceExportUrl, framesBase, canWrite } from "../api.js?v=20261118d";
import { icon, esc, notice, sparkline, mdToHtml, localizeText, localizeDesc } from "../ui.js?v=20261120a";
import { mountAgentEvidence } from "../evidence.js?v=20261120a";
import { autoSlot as trSlot, mountPending, mountTranslation } from "../translate.js?v=20261121c";

registerDict({
  zh: {
    "report.title": "分析报告",
    "report.sub": "六章证据链报告 · 与事件卡同源",
    "report.pick": "选择任务",
    "report.noTasks": "还没有任务。回到欢迎页上传视频开始分析。",
    "report.toc": "报告目录",
    "report.langVersion": "报告语言版本",
    "report.langArtifact": "产物语言：{lang}",
    "report.langNote": "报告一次运行产出中英两版；切换界面语言即切换阅读的版本，原文不做机器翻译。",
    "report.singleLang": "该产物只有{lang}版（旧任务或单语产物）。可在此按需机器翻译整篇，原文随时可切回。",
    "report.translateDoc": "翻译整篇（机器翻译）",
    "report.translateSkip": "整篇翻译未启动：正文已是界面语言，或「实时翻译」开关已关闭。原文保持不变。",
    "report.exportMd": "导出 Markdown",
    "report.exportBundle": "导出证据包",
    "report.docSub": "视频异常事件分析报告 · 初步线索，建议人工复核",
    "report.s1": "1 · 执行摘要",
    "report.s2": "2 · 事件时间线",
    "report.s3": "3 · 逐事件证据链",
    "report.s4": "4 · 已知局限",
    "report.s5": "5 · 参数与成本",
    "report.s6": "6 · 人工复核建议",
    "report.summary": "本次对 {dur} 的片段完成分析，检出 {n} 起候选事件（{m} 起证据完整）。本报告为初步线索，结论需结合人工复核，不构成责任认定。",
    "report.summaryEmpty": "本次对 {dur} 的片段完成分析，未检出达到阈值的候选事件。未检出不等于确认安全：阴性对照与遮挡情况见「已知局限」。",
    "report.evidenceComplete": "证据完整",
    "report.evidencePartial": "证据不齐",
    "report.chipLang": "{lang}版 · v{ver}",
    "report.tlStart": "事件进入观测窗",
    "report.tlContact": "接触/冲突时刻",
    "report.tlEnd": "事件结束",
    "report.jump": "回跳证据卡 ↗",
    "report.frames": "关键帧序列（点击回跳时刻）",
    "report.measure": "测量数值与曲线",
    "report.method": "方法：{m}",
    "report.noMeasure": "该事件没有 L4 定量测量；未完成测量一律标「疑似」。",
    "report.voice": "模型原话",
    "report.noVoice": "该事件没有模型原话（免费信号层候选，未进入模型审问）。",
    "report.voiceMeta": "模型：{model} · 提示词版本：{prompt}",
    "report.noLimits": "本次运行没有登记已知局限。",
    "report.limitControl": "阴性对照不可用：假阳率基线不可信（宪法 Principle VI）。",
    "report.limitDegrade": "预算断路器触发 {n} 次降级，降级阶段已在阶段条与参数章节登记。",
    "report.limitStub": "本产物由桩模型客户端生成（零演示），不代表真实模型效果。",
    "report.stubBanner": "警告：这是桩模型生成的演示报告（零 token），不代表真实模型效果，不能作为事故结论。",
    "report.scanBanner": "本次只跑了免费信号扫描（零 token，未调用模型），不判定事故；要识别碰撞/险情请提交全流程分析。",
    "report.kPack": "场景包 / 版本",
    "report.kPrompt": "提示词版本",
    "report.kCalls": "模型调用次数",
    "report.kTok": "输入 / 输出 token",
    "report.kTime": "耗时",
    "report.kCost": "调用 / 预算",
    "report.rec": "建议值班人员回看事件时间窗片段，并结合现场规则复核候选事件；本报告为辅助线索，不构成事故责任认定。复核结论可在证据卡登记，操作者与时间将被追溯记录。",
    "report.actReview": "建议人工复核",
    "report.actFalse": "标记误报",
    "report.actDone": "标记已复核",
    "report.dispoNone": "尚未登记处置结论",
    "report.dispoNow": "当前处置：{v}",
    "report.dispoOk": "已登记：{v}",
    "report.dispoFail": "处置登记失败",
    "report.additions": "附录 · 对话并入的对比表",
    "report.raw": "报告原文（Markdown）",
    "report.noRaw": "本次运行没有 report.md（扫描分析只产出观影包）；上面六章由观影包与平台记录渲染。",
    "report.viewDoc": "完整报告",
    "report.viewCards": "证据视图",
    "report.viewMeta": "完整报告是本次运行的 Markdown 正文；证据视图保留可点击帧、测量曲线与处置入口。",
    "report.footer": "内容由 AI 生成，关键事件请结合人工复核 · 报告与事件卡数据同源",
    "report.notFound": "任务不存在，或不属于当前账号。",
    "report.noArtifact": "该任务还没有产物（排队/运行中）。报告完成后再来。",
    "report.backWorkbench": "打开证据工作台",
    "report.backLibrary": "返回报告库",
    "report.chartUnavailable": "测量曲线不可用（没有 gap_series）。",
    "report.evTime": "时间",
    "report.evConf": "置信度",
    "report.evSubject": "涉事实体",
    "report.conclusionLabel": "结论",
    "report.categoryLegacy": "旧产物未含事故类别；重新分析后显示具体分类。",
    "report.legacyCategory": "该报告由旧版本生成，事件结论缺少事故类别/当事方；重新分析后生成带分类的新报告（原报告不覆盖）。",
    "report.task": "任务",
    "report.noEvents": "本片段未检出达到阈值的候选事件",
    "report.noEventsHint": "未检出不等于确认安全：阴性对照与遮挡情况见「已知局限」。",
    "report.agentRun.title": "Agent 执行轨迹",
    "report.agentRun.none": "该任务由提交页直接创建（没有经过对话），所以没有 Agent 轨迹；报告内容是场景包的默认事件检测，不是对你提问的回答。",
    "report.agentRun.noneFlow": "这次统计/监测任务创建于改版前，没有留下 Agent 运行记录；台账与报告仍然有效，只是没有对话轨迹。",
    "report.agentRun.noneFlowHint": "从现在起，对话页发起的统计/监测任务都会记录步骤与终态。",
    "report.flowBanner": "统计任务：结论在逐车台账与报告里，没有事件列表（未检出候选事件不适用）。",
    "report.flowBannerZone": "监测任务：结论是闯入事件时间线与巡检记录，0 起也是实测结果。",
    "report.agentRun.ask": "到对话页用 Agent 重新提问",
    "report.agentRun.intent": "意图",
    "report.agentRun.level": "档位",
    "report.agentRun.goal": "目标",
    "report.agentRun.runId": "运行记录",
    "report.agentRun.status": "计划状态",
    "report.agentRun.step": "计划步骤",
    "report.agentRun.pending": "待执行",
    "report.agentRun.done": "已完成",
    "report.agentRun.failed": "失败",
    "report.agentRun.note": "计划已确认；实际执行由既有 P0–P6 管线承接，阶段进度见上方报告与工作台。",
    "report.agentRun.degraded": "降级",
    "report.agentRun.openChat": "回到这次对话",
  },
  en: {
    "report.title": "Report",
    "report.sub": "Six-chapter evidence report · same source as event cards",
    "report.pick": "Pick a task",
    "report.noTasks": "No tasks yet. Go back to Welcome, upload a video and start an analysis.",
    "report.toc": "Contents",
    "report.langVersion": "Report language",
    "report.langArtifact": "Artifact language: {lang}",
    "report.langNote": "Each run writes both a Chinese and an English report; switching the UI language switches which version you read, with no machine translation of the source text.",
    "report.singleLang": "This artifact only has a {lang} version (legacy or single-language run). You can machine-translate the whole document here; the original is always one click away.",
    "report.translateDoc": "Translate the whole document (machine translation)",
    "report.translateSkip": "Whole-document translation was not started: the text is already in the interface language, or the live-translation switch is off. The original is unchanged.",
    "report.exportMd": "Export Markdown",
    "report.exportBundle": "Export bundle",
    "report.docSub": "Video anomaly analysis report · Preliminary lead, human review recommended",
    "report.s1": "1 · Executive summary",
    "report.s2": "2 · Event timeline",
    "report.s3": "3 · Evidence chain",
    "report.s4": "4 · Known limitations",
    "report.s5": "5 · Parameters & cost",
    "report.s6": "6 · Human review",
    "report.summary": "The {dur} clip was analyzed; {n} candidate event(s) were detected, {m} with complete evidence. This report is a preliminary lead requiring human review; it is not a liability determination.",
    "report.summaryEmpty": "The {dur} clip was analyzed; no candidate event reached the threshold. “Not detected” is not proof of safety; see Known limitations for control windows and occlusion.",
    "report.evidenceComplete": "Evidence complete",
    "report.evidencePartial": "Evidence incomplete",
    "report.chipLang": "{lang} · v{ver}",
    "report.tlStart": "Event enters the observation window",
    "report.tlContact": "Contact / conflict moment",
    "report.tlEnd": "Event ends",
    "report.jump": "Back to evidence card ↗",
    "report.frames": "Key frames (click to jump)",
    "report.measure": "Measurements & curve",
    "report.method": "Method: {m}",
    "report.noMeasure": "No L4 measurement for this event; unmeasured events stay “suspected”.",
    "report.voice": "Model voice",
    "report.noVoice": "No model voice (free-signal candidate, not sent to the model).",
    "report.voiceMeta": "Model: {model} · Prompt: {prompt}",
    "report.noLimits": "No known limitation was registered in this run.",
    "report.limitControl": "Negative control unavailable: the false-positive baseline is not reliable (Principle VI).",
    "report.limitDegrade": "The budget breaker degraded {n} time(s); degraded stages are recorded in the stage bar and this chapter.",
    "report.limitStub": "This artifact was produced by the stub model client (zero-token demo), not real model output.",
    "report.stubBanner": "Warning: this is a stub-generated demo report (zero token), not real model output, and must not be used as an accident conclusion.",
    "report.scanBanner": "This run only executed the free-signal scan (zero token, no model calls) and cannot conclude an accident. Submit a full analysis to detect collisions/near misses.",
    "report.kPack": "Pack / version",
    "report.kPrompt": "Prompt version",
    "report.kCalls": "Model calls",
    "report.kTok": "Input / output tokens",
    "report.kTime": "Duration",
    "report.kCost": "Calls / budget",
    "report.rec": "Recommend the duty officer review the event windows against on-site rules. This report is an assisting lead, not a liability determination; dispositions are audited with operator and time.",
    "report.actReview": "Request human review",
    "report.actFalse": "Mark false positive",
    "report.actDone": "Mark reviewed",
    "report.dispoNone": "No disposition recorded",
    "report.dispoNow": "Current disposition: {v}",
    "report.dispoOk": "Recorded: {v}",
    "report.dispoFail": "Failed to record disposition",
    "report.additions": "Appendix · comparison tables merged from chat",
    "report.raw": "Raw report (Markdown)",
    "report.noRaw": "No report.md in this run (scan produces only the player package); the six chapters above are rendered from the package and platform records.",
    "report.viewDoc": "Full report",
    "report.viewCards": "Evidence view",
    "report.viewMeta": "The full report is this run's Markdown body; the evidence view keeps clickable frames, measurement curves and disposition controls.",
    "report.footer": "AI-generated; critical events require human review · Report shares data with the evidence card",
    "report.notFound": "The task does not exist or belongs to another account.",
    "report.noArtifact": "This task has no artifacts yet (queued/running). Come back when the report is ready.",
    "report.backWorkbench": "Open evidence workbench",
    "report.backLibrary": "Back to reports",
    "report.chartUnavailable": "Measurement curve unavailable (no gap_series).",
    "report.evTime": "Time",
    "report.evConf": "Confidence",
    "report.evSubject": "Subject",
    "report.conclusionLabel": "Conclusion",
    "report.categoryLegacy": "Legacy artifact has no accident category; re-run analysis to show the specific classification.",
    "report.legacyCategory": "This report was produced by an older version and lacks the accident category/parties. Re-run analysis to generate a classified report (the original is not overwritten).",
    "report.task": "Task",
    "report.noEvents": "No candidate event reached the threshold",
    "report.noEventsHint": "“Not detected” is not proof of safety; see Known limitations for control windows and occlusion.",
    "report.agentRun.title": "Agent execution",
    "report.agentRun.none": "This task was created directly from the submit page (not through chat), so it has no Agent trace. The report is the pack's default event detection, not an answer to your question.",
    "report.agentRun.noneFlow": "This statistics/monitoring run was created before the agent entry existed and left no run record. The ledger and report are still valid; only the conversation trace is missing.",
    "report.agentRun.noneFlowHint": "From now on, statistics/monitoring runs started in chat record their steps and final status.",
    "report.flowBanner": "Statistics run: the conclusions live in the per-vehicle ledger and report; there is no event list (“no candidate event” does not apply).",
    "report.flowBannerZone": "Monitoring run: the conclusions are the intrusion timeline and patrol record; zero intrusions is a measured result.",
    "report.agentRun.ask": "Ask again through the agent in chat",
    "report.agentRun.intent": "Intent",
    "report.agentRun.level": "Level",
    "report.agentRun.goal": "Goal",
    "report.agentRun.runId": "Run record",
    "report.agentRun.status": "Plan status",
    "report.agentRun.step": "Planned steps",
    "report.agentRun.pending": "Pending",
    "report.agentRun.done": "Done",
    "report.agentRun.failed": "Failed",
    "report.agentRun.note": "The plan was confirmed; execution is carried by the existing P0–P6 pipeline. See the report and workbench for stage progress.",
    "report.agentRun.degraded": "Degraded",
    "report.agentRun.openChat": "Back to this conversation",
  },
});

function fmtClock(s) {
  if (s == null) return "—";
  const v = Math.max(0, Number(s));
  return `${String(Math.floor(v / 60)).padStart(2, "0")}:${(v % 60).toFixed(2).padStart(5, "0")}`;
}
function fmtDur(s) {
  if (s == null) return "—";
  const v = Math.max(0, Math.round(Number(s)));
  return `${String(Math.floor(v / 60)).padStart(2, "0")}:${String(v % 60).padStart(2, "0")}`;
}
function frameSeconds(path) {
  const m = String(path).match(/f_(\d+)_(\d+)s/);
  return m ? Number(m[1]) + Number(`0.${m[2]}`) : null;
}
const sevClass = (s) => (s === "high" ? "high" : s === "medium" ? "medium" : "low");
const sevLabel = (s) => t(`sev.${sevClass(s)}`);
const eventCategory = (ev) => (LANG === "en" ? ev.category_en : ev.category_zh)
  || (LANG === "en" ? ev.name_en : ev.name_zh) || ev.type;
const hasCategory = (ev) => !!(LANG === "en" ? ev.category_en : ev.category_zh);

export async function view(ctx) {
  if (!ctx.taskId) {
    // 报告列表已经是独立页面；旧链接/旧书签统一回报告库，避免两个「报告列表」。
    location.replace("reports.html");
    return;
  }

  let detail;
  try { detail = await getTask(ctx.taskId, { force: true }); } catch {
    ctx.main.innerHTML = notice(esc(t("report.notFound")), "bad");
    return;
  }
  const summary = detail.summary || {};
  const pkg = detail.pkg || null;
  const platform = detail.platform || {};
  const events = pkg?.events || [];
  // 结论横幅与报告正文同序：已确认碰撞 → 疑似碰撞 → 险情。
  const conclusionRank = (ev) => (
    ev.type === "collision" ? (ev.state === "confirmed" ? 0 : 1) : 2
  );
  const conclusionEvents = [...events].sort(
    (a, b) => conclusionRank(a) - conclusionRank(b) || (a.t_start || 0) - (b.t_start || 0),
  );
  const dispositions = new Map((detail.dispositions || []).map((d) => [d.event_id, d]));
  const additions = detail.report_additions || [];
  const videoName = summary.video?.name || ctx.taskId;
  const artifactLang = pkg?.lang || platform.text_lang || summary.text_lang || "zh";
  // 服务端按界面语言优先返回 report.{lang}.md；缺失才回退产物语言版。
  // 导出链接必须指向**实际显示的那一版**，否则会出现"看到英文、导出中文"。
  const reportLangs = detail.report?.langs || summary.report_langs || [];
  const reportLang = detail.report?.lang || (reportLangs.includes(LANG) ? LANG : artifactLang);
  const reportFile = reportLangs.length
    ? (reportLangs.includes(reportLang) ? `report.${reportLang}.md` : "report.md")
    : "report.md";
  // 只有「该产物没有界面语言那一版」且「实际显示的正文不是界面语言」时才需要
  // 运行时翻译兜底（旧产物/单语产物）。reportLang 是服务端实际送达的语言
  // （legacy report.md 时即产物语言 artifactLang）；同语言正文不显示整篇翻译
  // 按钮——否则点击后 mountTranslation 因语言守卫返回 null，按钮却已移除，
  // 表现为"按钮消失、点了没反应"。
  const reportNeedsTranslation = !!detail.report?.md && !reportLangs.includes(LANG)
    && reportLang !== LANG;
  const artifactLangName = artifactLang === "en" ? t("common.langEn") : t("common.langZh");
  const dur = fmtDur(summary.video?.duration_s);
  const complete = events.filter((e) => e.evidence?.measurement || ["L4", "L3b"].includes(e.reached_level)).length;
  const stats = pkg?.stats || {};
  const budget = pkg?.budget || {};
  const calls = budget.calls ?? summary.cost?.calls ?? 0;
  const callsBudget = budget.calls_budget ?? summary.cost?.calls_budget ?? 0;
  const promptVers = (stats.prompt_versions_used || []).filter(Boolean);
  const models = (stats.models_used || []).filter(Boolean);
  const layers = pkg?.layers || {};
  const pkgVersion = (String(pkg?.scenario_pack || "").split("@")[1]) || pkg?.package_version || "—";
  const pkgName = String(pkg?.scenario_pack || "—").split("@")[0];
  // 报告 Markdown 里的图片是相对产物目录的 `frames/x.jpg`；网页端要换成受权媒体地址
  const reportFrameSrc = (src) => src.startsWith("frames/")
    ? `${framesBase({ id: ctx.taskId })}${encodeURIComponent(src.slice("frames/".length))}`
    : src;

  ctx.setTitle(`${t("report.title")} · ${videoName}`, `${t("report.task")} ${ctx.taskId}`);

  const contextBar = () => `<div class="context-bar">
    <div class="crumbs">
      <a href="history.html">${esc(t("nav.tasks"))}</a><span class="sep">/</span>
      <a href="reports.html">${esc(t("nav.reports"))}</a><span class="sep">/</span>
      <span class="now">${esc(videoName)}</span>
    </div>
    <div class="spacer"></div>
    <div class="actions">
      <a class="btn sm ghost" href="search.html">${icon("search", { size: 14 })}${esc(t("nav.search"))}</a>
      <a class="btn sm" href="analysis.html?id=${encodeURIComponent(ctx.taskId)}">${esc(t("report.backWorkbench"))}</a>
      <a class="btn sm ghost" href="reports.html">${esc(t("report.backLibrary"))}</a>
    </div>
  </div>`;

  if (!pkg) {
    ctx.main.innerHTML = contextBar() + notice(esc(t("report.noArtifact")), "warn") +
      `<div class="panel"><div class="bd empty-state"><div class="big-ic">${icon("report", { size: 22 })}</div>
        <h3>${esc(t("report.noArtifact"))}</h3>
        <p><a href="analysis.html?id=${encodeURIComponent(ctx.taskId)}">${esc(t("report.backWorkbench"))}</a></p></div></div>`;
    return;
  }

  function limitationHtml() {
    const out = [];
    const control = layers.control || {};
    if (control.state === "failed") out.push(control.note || t("report.limitControl"));
    for (const ev of events) for (const l of ev.limitations || []) out.push(localizeText(l, LANG));
    if ((budget.degradations || []).length) out.push(t("report.limitDegrade", { n: budget.degradations.length }));
    if (pkg.stub_generated) out.push(t("report.limitStub"));
    return out.length
      ? out.map((x) => `<div class="limit-box"><span class="d"></span><span>${esc(x)}</span></div>`).join("")
      : `<div class="hint">${esc(t("report.noLimits"))}</div>`;
  }

  function eventBlock(ev) {
    const measurement = (pkg.measurements || []).find((m) => m.event_id === ev.event_id) || null;
    const perception = ev.perception || null;
    const invalid = perception?.measurement_validity === "invalid";
    const frames = (ev.evidence?.frames || []).filter((f) => typeof f === "string").slice(0, 5);
    const evComplete = !!ev.evidence?.measurement || ["L4", "L3b"].includes(ev.reached_level);
    const disp = dispositions.get(ev.event_id);
    return `<div class="evidence-card panel" style="margin-top:12px;">
      <div class="bd" style="padding:16px;">
        <div class="event-head">
          <span class="sev ${sevClass(ev.severity)}">${esc(sevLabel(ev.severity))}</span>
          <span class="event-title">${esc(eventCategory(ev))}</span>
          <span class="evidence-chip ${evComplete ? "" : "warn"}">${esc(evComplete ? t("report.evidenceComplete") : t("report.evidencePartial"))}</span>
          ${disp ? `<span class="evidence-chip warn">${esc(t(`disp.${disp.action}`))}</span>` : ""}
          <a class="link" style="margin-left:auto;" href="analysis.html?id=${encodeURIComponent(ctx.taskId)}&event=${encodeURIComponent(ev.event_id)}">${esc(t("report.jump"))}</a>
        </div>
        <div class="conclusion-line"><span class="k">${esc(t("report.conclusionLabel"))}</span><b>${esc(eventCategory(ev))}</b></div>
        ${hasCategory(ev) ? "" : `<div class="hint" style="margin-top:4px;">${esc(t("report.categoryLegacy"))}</div>`}
        ${perception ? `<div class="meta-row" style="margin-top:6px;">
          <span><span class="k">${esc(t("perception.validity"))}</span><b>${esc(t(`perception.validity.${perception.measurement_validity}`))}</b></span>
          <span><span class="k">${esc(t("perception.scene"))}</span><b>${esc(t(`perception.camera_mode.${perception.camera_mode}`))} · ${esc(t(`perception.scene_type.${perception.scene_type}`))} · ${esc(t(`perception.calibration.${perception.calibration_status}`))}</b></span>
          ${perception.track_ids?.length ? `<span><span class="k">${esc(t("perception.trackIds"))}</span><b>#${perception.track_ids.join(" / #")}</b></span>` : ""}
        </div>` : ""}
        ${invalid ? `<div class="notice bad" style="margin-top:8px;">${esc(t("perception.measurementInvalid"))} — ${esc(t("perception.measurementInvalidHint", { reason: t(`perception.invalid.${perception.invalid_reason}`) }))}</div>` : ""}
        <div class="meta-row">
          <span><span class="k">${esc(t("report.evTime"))}</span><b>${esc(fmtClock(ev.t_start))}–${esc(fmtClock(ev.t_end))}</b></span>
          <span><span class="k">${esc(t("report.evConf"))}</span><b>${ev.confidence != null ? Number(ev.confidence).toFixed(2) : "—"}</b></span>
          ${(ev.entities || []).length ? `<span><span class="k">${esc(t("report.evSubject"))}</span><b>${esc((ev.entities || []).map((x) => localizeDesc(x.desc, LANG)).join(" / "))}</b></span>` : ""}
        </div>
        <div style="margin-top:12px;font-size:12.5px;font-weight:600;color:var(--ink);">${esc(t("report.frames"))}</div>
        <div class="frame-strip">
          ${frames.map((f) => {
            const name = String(f).split("/").pop();
            return `<a class="frame-thumb" href="analysis.html?id=${encodeURIComponent(ctx.taskId)}&event=${encodeURIComponent(ev.event_id)}">
              <img loading="lazy" alt="" src="${framesBase({ id: ctx.taskId })}${encodeURIComponent(name)}"
                onerror="this.parentNode.style.display='none'">
              <span class="t">${esc(fmtClock(frameSeconds(name) ?? ev.t_start))}</span></a>`;
          }).join("")}
          ${frames.length ? "" : `<div class="hint">${esc(t("report.noMeasure"))}</div>`}
        </div>
        <div style="margin-top:12px;font-size:12.5px;font-weight:600;color:var(--ink);">${esc(t("report.measure"))}</div>
        ${measurement
          ? `<div class="hint" style="margin-top:3px;">${esc(t("report.method", { m: measurement.method || "—" }))}</div>
             ${sparkline(measurement.gap_series?.values || [], { w: 620, h: 72 })}
             <div class="measure-row">
               <span>gap_end ${measurement.gap_px_end != null ? Number(measurement.gap_px_end).toFixed(1) + " px" : "—"}</span>
               <span>confidence ${measurement.confidence != null ? Number(measurement.confidence).toFixed(2) : "—"}</span>
               <span>${esc(measurement.verdict || "")}</span>
               ${perception ? `<span>${esc(t(`perception.validity.${perception.measurement_validity}`))}</span>` : ""}</div>`
          : `<div class="hint" style="margin-top:3px;">${esc(t("report.noMeasure"))}</div>`}
        <div style="margin-top:12px;font-size:12.5px;font-weight:600;color:var(--ink);">${esc(t("report.voice"))}</div>
        ${ev.rationale ? `<p style="font-style:italic;">${esc(localizeText(ev.rationale, LANG))}</p>${trSlot(localizeText(ev.rationale, LANG))}` : `<div class="hint" style="margin-top:4px;">${esc(t("report.noVoice"))}</div>`}
        ${ev.rationale ? `<div class="hint" style="margin-top:6px;">${esc(t("report.voiceMeta", {
          model: models.length ? models.join(", ") : "—",
          prompt: promptVers.length ? promptVers.join(", ") : "—",
        }))}</div>` : ""}
      </div></div>`;
  }

  const honestyBanner = pkg?.stub_generated
    ? notice(esc(t("report.stubBanner")), "bad")
    : (platform.mode === "scan" ? notice(esc(t("report.scanBanner")), "warn")
      : (platform.mode === "monitoring" ? notice(esc(t("report.flowBannerZone")), "warn")
        : (platform.mode === "statistics" ? notice(esc(t("report.flowBanner")), "warn") : "")));
  const legacyBanner = events.length && events.every((ev) => !hasCategory(ev))
    ? notice(esc(t("report.legacyCategory")), "warn") : "";

  ctx.main.innerHTML = `
  ${contextBar()}
  ${honestyBanner}
  ${legacyBanner}
  <div id="agentRun"></div>
  <div id="agentEvidence"></div>
  <div class="report-switch">
    <div class="seg" id="reportViewSeg">
      <button data-view="doc" class="on">${esc(t("report.viewDoc"))}</button>
      <button data-view="cards">${esc(t("report.viewCards"))}</button>
    </div>
    <div class="grow"></div>
    <a class="btn sm" href="${artifactUrl(ctx.taskId, reportFile)}">${esc(t("report.exportMd"))}</a>
    <a class="btn sm primary" href="${evidenceExportUrl(ctx.taskId)}">${icon("download", { size: 14 })}${esc(t("report.exportBundle"))}</a>
  </div>
  <div class="hint" style="margin:-2px 0 12px;">${esc(t("report.viewMeta"))}</div>
  ${reportNeedsTranslation ? `<div class="tr-doc-switch">
    <span class="hint">${esc(t("report.singleLang", { lang: artifactLangName }))}</span>
    <span id="reportTrSlot"></span>
  </div>` : ""}
  <div id="docView" class="report-paper report-doc">${detail.report?.md
    ? mdToHtml(detail.report.md, { resolveSrc: reportFrameSrc })
    : `<div class="hint">${esc(t("report.noRaw"))}</div>`}</div>
  <div id="cardsView" hidden>
  <div class="report-layout">
    <aside class="report-toc">
      <div class="label">${esc(t("report.toc"))}</div>
      <a href="#s1" class="on">${esc(t("report.s1"))}</a>
      <a href="#s2">${esc(t("report.s2"))}</a>
      <a href="#s3">${esc(t("report.s3"))}</a>
      <a href="#s4">${esc(t("report.s4"))}</a>
      <a href="#s5">${esc(t("report.s5"))}</a>
      <a href="#s6">${esc(t("report.s6"))}</a>
      ${additions.length ? `<a href="#appendix">${esc(t("report.additions"))}</a>` : ""}
      <div class="divider-h"></div>
      <div class="hint" style="margin-bottom:8px;">${esc(t("report.langVersion"))}</div>
      <div class="chip-row" style="margin-top:0;">
        <span class="badge ok">${esc(t("report.langArtifact", { lang: artifactLangName }))}</span>
      </div>
      <div class="hint" style="margin-top:8px;">${esc(t("report.langNote"))}</div>
    </aside>

    <section class="report-paper" id="paper">
      <div class="doc-head">
        <div>
          <div class="name">九问百目 <span>Panoptes</span></div>
          <div class="sub">${esc(t("report.docSub"))}</div>
          <div class="sub">${esc(videoName)} · ${esc(ctx.taskId)}</div>
        </div>
        <div style="display:flex;gap:8px;flex-wrap:wrap;">
          <a class="btn" href="${artifactUrl(ctx.taskId, reportFile)}">${esc(t("report.exportMd"))}</a>
          <a class="btn primary" href="${evidenceExportUrl(ctx.taskId)}">${icon("download", { size: 14 })}${esc(t("report.exportBundle"))}</a>
        </div>
      </div>

      <div id="s1" style="margin-top:22px;">
        <h2>${esc(t("report.s1"))}</h2>
        <div class="chip-row">
          ${events.length ? `<span class="sev ${sevClass(conclusionEvents[0].severity)}">${esc(sevLabel(conclusionEvents[0].severity))}</span>` : ""}
          <span class="badge ${complete === events.length && events.length ? "ok" : "idle"}">${esc(t("report.evidenceComplete"))} ${complete}/${events.length}</span>
          <span class="badge idle">${esc(t("report.chipLang", { lang: artifactLangName, ver: pkgVersion }))}</span>
        </div>
        ${events.length ? `<div class="conclusion-banner"><span>${esc(t("report.conclusionLabel"))}</span><b>${esc([...new Set(conclusionEvents.map(eventCategory))].join("  /  "))}</b></div>` : ""}
        <p>${esc(events.length
          ? t("report.summary", { dur, n: events.length, m: complete })
          : t("report.summaryEmpty", { dur }))}</p>
      </div>

      <div id="s2">
        <h2>${esc(t("report.s2"))}</h2>
        <div class="timeline">
          ${events.length ? events.flatMap((ev) => {
            const mid = ev.t_contact_est ?? ev.t_start;
            return [`<div class="tl-row"><div class="t">${esc(fmtClock(ev.t_start))}</div>
                <div class="line"><i style="left:0"></i></div><div class="d">${esc(t("report.tlStart"))}</div></div>`,
              `<div class="tl-row"><div class="t">${esc(fmtClock(mid))}</div>
                <div class="line"><i class="hot" style="left:50%"></i></div>
                <div class="d hot">${esc(eventCategory(ev))} · ${esc(t("report.tlContact"))}</div></div>`,
              `<div class="tl-row"><div class="t">${esc(fmtClock(ev.t_end))}</div>
                <div class="line"><i style="right:0"></i></div><div class="d">${esc(t("report.tlEnd"))}</div></div>`];
          }).join("") : `<div class="hint">${esc(t("report.noEvents"))}</div>`}
        </div>
      </div>

      <div id="s3">
        <h2>${esc(t("report.s3"))}</h2>
        ${events.length ? events.map(eventBlock).join("") : `<div class="hint">${esc(t("report.noEventsHint"))}</div>`}
      </div>

      <div id="s4">
        <h2>${esc(t("report.s4"))}</h2>
        ${limitationHtml()}
      </div>

      <div id="s5">
        <h2>${esc(t("report.s5"))}</h2>
        <div class="param-grid">
          <div class="param-cell"><div class="k">${esc(t("report.kPack"))}</div><div class="v">${esc(pkgName)} v${esc(pkgVersion)}</div></div>
          <div class="param-cell"><div class="k">${esc(t("report.kPrompt"))}</div><div class="v">${esc(promptVers.join(", ") || "—")}</div></div>
          <div class="param-cell"><div class="k">${esc(t("report.kCalls"))}</div><div class="v">${calls}</div></div>
          <div class="param-cell"><div class="k">${esc(t("report.kTok"))}</div><div class="v">${budget.input_tokens ?? summary.cost?.input_tokens ?? 0} / ${budget.output_tokens ?? "—"}</div></div>
          <div class="param-cell"><div class="k">${esc(t("report.kTime"))}</div><div class="v">${esc(fmtDur(stats.end_to_end_s ?? stats.total_duration_s))}</div></div>
          <div class="param-cell"><div class="k">${esc(t("report.kCost"))}</div><div class="v">${calls} / ${callsBudget || "—"}</div></div>
        </div>
      </div>

      <div id="s6">
        <h2>${esc(t("report.s6"))}</h2>
        <div class="review-box">
          <p style="margin:0;">${esc(t("report.rec"))}</p>
          <div class="hint" style="margin-top:10px;" id="dispoNow"></div>
          <div class="event-actions">
            <button class="btn primary" data-dispo="review">${esc(t("report.actReview"))}</button>
            <button class="btn" data-dispo="false_positive">${esc(t("report.actFalse"))}</button>
            <button class="btn" data-dispo="reviewed">${esc(t("report.actDone"))}</button>
          </div>
        </div>
      </div>

      ${additions.length ? `<div id="appendix"><h2>${esc(t("report.additions"))}</h2>
        ${additions.map((a) => `<div class="panel" style="margin-top:10px;"><div class="hd"><h3>${esc(a.title || "—")}</h3>
          <span class="hint">${esc(a.created_by || "")} · ${esc(a.created_at || "")}</span></div>
          <div class="bd table-scroll">${additionsTable(a.payload)}</div></div>`).join("")}</div>` : ""}

      <div style="margin-top:24px;">
        <details>
          <summary style="cursor:pointer;font-size:13px;font-weight:600;color:var(--ink-2);">${esc(t("report.raw"))}</summary>
          <div style="margin-top:10px;">${detail.report?.md
            ? `<div class="rp-raw">${mdToHtml(detail.report.md, { resolveSrc: reportFrameSrc })}</div>`
            : `<div class="hint">${esc(t("report.noRaw"))}</div>`}</div>
        </details>
      </div>

      <div style="margin-top:22px;padding-top:14px;border-top:1px solid var(--line);font-size:11.5px;color:var(--faint);">${esc(t("report.footer"))}</div>
    </section>
  </div>
  </div>`;
  mountAgentRun(document.getElementById("agentRun"), ctx.taskId, platform.mode || "");
  mountAgentEvidence(document.getElementById("agentEvidence"), ctx.taskId);

  // 模型原话等"只有一种语言"的文本：挂上可切回的译文视图（幂等）。
  mountPending(ctx.main);

  // 单语产物（旧报告只有 report.md）：给整篇正文一个按需翻译入口。
  // 用同一个控制器串行分片翻译，原文随时可切回；失败保留原文并给重试。
  if (reportNeedsTranslation) {
    const host = ctx.main.querySelector("#reportTrSlot");
    if (host) {
      const docText = String(detail.report?.md || "");
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "btn sm";
      btn.textContent = t("report.translateDoc");
      host.appendChild(btn);
      btn.addEventListener("click", () => {
        const wrap = document.createElement("div");
        host.appendChild(wrap);
        // 原文是 Markdown 源码：译文也走同一套 mdToHtml，图片相对路径按产物目录解析。
        // initial:"translated" 现在会真正启动翻译（不再只切视图把原文标成译文）。
        const inst = mountTranslation(wrap, {
          text: docText,
          initial: "translated",
          render: (md) => mdToHtml(md, { resolveSrc: reportFrameSrc }),
        });
        if (!inst) {
          // 语言守卫判定正文已是界面语言、或"实时翻译"总开关关闭：如实说明，
          // 不留"按钮消失却没反应"的空壳，也不把原文标成机器翻译。
          wrap.remove();
          btn.remove();
          const note = document.createElement("span");
          note.className = "hint";
          note.textContent = t("report.translateSkip");
          host.appendChild(note);
          return;
        }
        btn.remove();
      }, { once: true });
    }
  }

  // ---- 完整报告 / 证据视图 ----
  const docView = ctx.main.querySelector("#docView");
  const cardsView = ctx.main.querySelector("#cardsView");
  const hasDoc = !!detail.report?.md;
  const viewSeg = ctx.main.querySelector("#reportViewSeg");
  const setView = (view) => {
    const showDoc = view === "doc" && hasDoc;
    docView.hidden = !showDoc;
    cardsView.hidden = showDoc;
    viewSeg?.querySelectorAll("[data-view]").forEach((b) => {
      b.classList.toggle("on", b.dataset.view === (showDoc ? "doc" : "cards"));
    });
  };
  viewSeg?.addEventListener("click", (e) => {
    const b = e.target.closest("[data-view]");
    if (b) setView(b.dataset.view);
  });
  setView(hasDoc ? "doc" : "cards");

  // 处置（作用于第一个事件；多事件时到工作台选择具体事件）
  const dispoEl = ctx.main.querySelector("#dispoNow");
  function refreshDispo() {
    const ev = events[0];
    const d = ev ? dispositions.get(ev.event_id) : null;
    dispoEl.textContent = d ? t("report.dispoNow", { v: t(`disp.${d.action}`) }) : t("report.dispoNone");
    return ev;
  }
  refreshDispo();
  ctx.main.querySelectorAll("#s6 [data-dispo]").forEach((b) => {
    b.onclick = async () => {
      const ev = events[0];
      if (!ev) return;
      if (!canWrite()) { ctx.notice(esc(t("report.dispoFail")), "warn"); return; }
      b.disabled = true;
      try {
        const r = await setDisposition(ctx.taskId, ev.event_id, b.dataset.dispo);
        dispositions.set(ev.event_id, r.disposition);
        refreshDispo();
        ctx.notice(esc(t("report.dispoOk", { v: t(`disp.${b.dataset.dispo}`) })), "ok");
      } catch (err) {
        b.disabled = false;
        ctx.notice(`${esc(t("report.dispoFail"))}：${esc(err && err.message ? err.message : String(err))}`, "bad");
      }
    };
  });

  // 目录高亮
  const links = Array.from(ctx.main.querySelectorAll(".report-toc a"));
  const sections = links.map((a) => ctx.main.querySelector(a.getAttribute("href"))).filter(Boolean);
  const onScroll = () => {
    let idx = 0;
    sections.forEach((s, i) => { if (s.getBoundingClientRect().top < 140) idx = i; });
    links.forEach((a, i) => a.classList.toggle("on", i === idx));
  };
  window.addEventListener("scroll", onScroll, { passive: true });
  onScroll();
}

async function mountAgentRun(host, taskId, mode = "") {
  if (!host || !taskId) return;
  let run = null;
  try { run = (await getTaskAgentRun(taskId)).run; } catch { run = null; }
  if (!run) {
    const flow = mode === "statistics" || mode === "monitoring";
    host.innerHTML = `<div class="notice warn" style="margin-bottom:12px;">
      ${esc(t(flow ? "report.agentRun.noneFlow" : "report.agentRun.none"))}
      ${flow ? `<span class="hint" style="display:block;margin-top:4px;">${esc(t("report.agentRun.noneFlowHint"))}</span>` : ""}
      <a href="chat.html">${esc(t("report.agentRun.ask"))}</a>
    </div>`;
    return;
  }
  const plan = run.plan || {};
  const intent = run.intent || {};
  const goal = plan.goal || {};
  const goalText = goal[LANG] || goal.zh || goal.en || "—";
  const actual = new Map((run.steps || []).map((s) => [s.step_id, s]));
  const steps = (plan.steps || []).map((step) => {
    const done = actual.get(step.id);
    const status = done?.status || step.status || "pending";
    const label = status === "succeeded" || status === "degraded"
      ? t("report.agentRun.done")
      : status === "failed" ? t("report.agentRun.failed") : t("report.agentRun.pending");
    return `<div class="hint" style="margin-top:4px;">· <span class="mono">${esc(step.id)}</span>
      · ${esc(step.use || "")} · ${esc(label)}${done?.error_code ? ` · ${esc(done.error_code)}` : ""}</div>`;
  }).join("");
  const degradations = (run.degradations || []).map((d) =>
    `<div class="hint" style="margin-top:4px;">· ${esc(d.code || "degraded")} · ${esc(d.reason || "")}</div>`).join("");
  const chatHref = run.conversation_id
    ? `<a class="btn sm" href="chat.html?id=${encodeURIComponent(run.conversation_id)}">${esc(t("report.agentRun.openChat"))}</a>`
    : "";
  host.innerHTML = `<div class="card pad" style="margin-bottom:12px;">
    <div class="row"><b>${icon("report", { size: 14 })} ${esc(t("report.agentRun.title"))}</b>
      <span class="grow"></span>${chatHref}</div>
    <div class="hint" style="margin-top:6px;">
      ${esc(t("report.agentRun.intent"))}：<span class="mono">${esc(intent.intent || "—")}</span>
      · ${esc(t("report.agentRun.level"))}：<span class="mono">${esc(plan.level || "—")}</span>
      · ${esc(t("report.agentRun.status"))}：<span class="mono">${esc(plan.status || run.status || "—")}</span>
      · ${esc(t("report.agentRun.runId"))}：<span class="mono">${esc(run.run_id || "—")}</span>
    </div>
    <div class="hint" style="margin-top:6px;">${esc(t("report.agentRun.goal"))}：${esc(goalText)}</div>
    ${steps ? `<div class="hint" style="margin-top:10px;"><b>${esc(t("report.agentRun.step"))}</b></div>${steps}` : ""}
    ${degradations ? `<div class="hint" style="margin-top:10px;"><b>${esc(t("report.agentRun.degraded"))}</b></div>${degradations}` : ""}
    ${steps ? `<div class="hint" style="margin-top:8px;color:var(--faint);">${esc(t("report.agentRun.note"))}</div>` : ""}
  </div>`;
  const coverageHost = document.createElement("div");
  coverageHost.innerHTML = coverageCardHtml(plan.reasoning?.coverage || {});
  if (coverageHost.firstElementChild) host.appendChild(coverageHost.firstElementChild);
}

function additionsTable(payload) {
  const cols = payload?.columns || [];
  const rows = payload?.rows || [];
  if (!cols.length) return `<div class="hint">—</div>`;
  const head = cols.map((c) => `<th class="${c.align === "right" ? "r" : ""}">${esc(LANG === "en" ? c.label_en : c.label_zh)}</th>`).join("");
  const body = rows.map((r) => `<tr>${cols.map((c) => {
    let v = r[c.key] ?? "";
    if (c.key === "name") v = LANG === "en" ? r.name_en : r.name_zh;
    if (c.key === "action") v = LANG === "en" ? r.action_en : r.action_zh;
    if (c.key === "severity") v = sevLabel(v);
    return `<td class="${c.align === "right" ? "r" : ""}">${esc(v)}</td>`;
  }).join("")}</tr>`).join("");
  return `<table class="oc-table"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>`;
}