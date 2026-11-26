/* 012 Agentic 视频推理工作台：计划、视频、证据与回答共享一个运行事实源。 */
import { t, LANG, registerDict } from "./i18n.js?v=20261028a";
import {
  getAgentRun, getReasoningPlan, getReasoningTrace, getReasoningEvents, getReasoningAnswer,
  listReasoningArtifacts, getReasoningArtifactContent, cancelReasoningRun, correctReasoningRun,
  createReasoningReport, sendReasoningFeedback, getVideoHudBoxes, renderAgentRunHudVideo,
} from "./api.js?v=20261118d";
import { normalizeCoverage } from "./reasoning.js?v=20261118f";
import { answerCard, formatAnswerMarkdown } from "./cards.js?v=20261120a";
import { esc, icon } from "./ui.js";

registerDict({
  zh: {
    "rw.title": "推理工作台", "rw.close": "收起工作台", "rw.wait": "等待服务端事件；不显示估算进度。",
    "rw.plan": "分析计划", "rw.evidence": "证据矩阵", "rw.activity": "执行记录", "rw.answer": "当前回答",
    "rw.report": "同源报告", "rw.coverage": "实际覆盖", "rw.cost": "调用成本", "rw.unknown": "未可核验",
    "rw.cancel": "取消分析", "rw.cancelling": "取消中…", "rw.correct": "纠正并重查",
    "rw.reportBlocked": "该回答没有可引用的证据版本（A0/A2 单轮回答）；报告需基于深度推理结果",
    "rw.correctBlocked": "该运行没有可纠正的推理计划（legacy 运行），无法创建关联重查",
    "rw.correctPh": "指出实体、范围或证据需要怎样修正；该文本只作为待核查输入。",
    "rw.correctSubmit": "创建关联重查", "rw.feedback": "反馈用于后续评审，不会直接修改模型或当成真值。",
    "rw.feedbackPh": "说明误判或缺失，可选择允许进入后续评测审核。",
    "rw.feedbackSubmit": "提交反馈", "rw.feedbackDone": "反馈已记录，等待人工评审。",
    "rw.reportCreate": "基于此回答版本生成报告", "rw.reportVersion": "回答版本 v{n}",
    "rw.noAnswer": "回答尚未形成；可以先查看已提交的取证事件。", "rw.noEvidence": "暂无可发布引用。",
    "rw.noTrace": "轨迹尚未生成，或运行已在取证前失败。", "rw.video": "证据定位",
    "rw.seek": "定位", "rw.frame": "帧", "rw.time": "时间", "rw.mode": "性质", "rw.source": "来源",
    "rw.observed": "观察", "rw.inferred": "推断", "rw.unknownMode": "未知",
    "rw.version": "版本", "rw.historical": "正在查看历史快照；新版本不会覆盖它。",
    "rw.correctionDone": "已创建关联重查，旧回答保持不变。", "rw.failed": "工作台加载失败",
    "rw.reportDone": "报告已固定到来源回答 v{n}。", "rw.noCost": "费用未知不等于免费。",
    "rw.negationYes": "当前覆盖允许在声明范围内否定", "rw.negationNo": "覆盖不足，不能把未检出说成没有",
    "rw.status.queued": "已受理", "rw.status.running": "取证中", "rw.status.cancelling": "取消中",
    "rw.status.completed": "执行完成", "rw.status.degraded": "完成（有降级）", "rw.status.failed": "执行失败",
    "rw.status.cancelled": "已取消", "rw.status.awaiting_confirmation": "等待确认", "rw.status.waiting_index": "等待索引",
    "rw.evidence.pending": "证据待形成", "rw.evidence.sufficient": "证据充分（仍建议复核）",
    "rw.evidence.insufficient": "证据不足", "rw.evidence.contradicted": "证据存在冲突",
    "rw.event.run_accepted": "任务已受理", "rw.event.plan_created": "任务图已创建",
    "rw.event.task_started": "开始执行", "rw.event.round_started": "开始新一轮取证",
    "rw.event.locate_completed": "候选时段已定位", "rw.event.observation_recorded": "观察证据已提交",
    "rw.event.model_call_completed": "模型调用已入账", "rw.event.link_completed": "证据关联已完成",
    "rw.event.assess_completed": "充分性评估已完成", "rw.event.answer_snapshot_ready": "回答快照已提交",
    "rw.event.run_completed": "运行完成", "rw.event.run_degraded": "运行降级完成",
    "rw.event.run_failed": "运行失败", "rw.event.run_cancelled": "运行已取消",
    "rw.event.cancellation_requested": "已请求取消", "rw.event.user_correction_recorded": "用户纠正已记录",
    "rw.event.artifact_ready": "派生证据产物已就绪", "rw.event.feedback_recorded": "反馈已记录",
    "rw.event.plan_updated": "任务图已更新", "rw.event.cost_updated": "调用成本已更新",
    "rw.event.answer_ready": "回答已就绪",
    "rw.artifacts": "派生证据产物", "rw.artifact.table": "数据表", "rw.artifact.frame": "证据叠加帧",
    "rw.artifact.preview": "查看", "rw.artifact.csv": "导出 CSV",
    "rw.artifact.overlay": "显示叠加", "rw.artifact.raw": "仅看原帧",
    "rw.template.general": "通用调查报告", "rw.template.traffic": "交通专业报告",
    "rw.correctionActiveDone": "已在当前运行上触发计划重查，未受影响节点保留。",
    "rw.reportTab": "推理报告", "rw.reportTitle": "视频深度推理报告",
    "rw.question": "问题", "rw.assessment": "充分性评估", "rw.chain": "事件链",
    "rw.rounds": "取证轮次", "rw.round": "第 {n} 轮", "rw.roundWins": "窗口 {n}",
    "rw.roundSlots": "槽位 {filled}/{total}", "rw.noRound": "没有轮次记录",
    "rw.hudLabel": "AR HUD · 取证区间与引用时刻", "rw.hudLegend": "细看 / 仅索引 / 未查看",
    "rw.hudFine": "细看", "rw.hudIndex": "仅索引", "rw.hudGap": "未查看",
    "rw.hudNone": "本次没有可标注的区间。",
    "rw.hudObs": "观察区间", "rw.obsCount": "次观察",
    "rw.obsDetail": "观察明细（看了哪一段、看到了什么）",
    "rw.obsNone": "本次运行没有可展示的观察明细。",
    "rw.obsNow": "此刻位于观察区间：{span} · {text}",
    "rw.obsNoneNow": "此刻不在观察区间",
    "rw.hudBoxesUnavailable": "正在加载或未检出本地小模型检测框；HUD 如实标注已看区间与引用时刻。",
    "rw.hudBoxesReady": "本地小模型检测框已就绪（{method}，{n} 帧含框）",
    "rw.hudBoxesMissing": "本地小模型权重未就绪，HUD 仅标注已看区间与引用时刻，不画虚构框。",
    "rw.hudBoxesEmpty": "小模型已完成扫描，采样帧未检出目标，不画虚构框。",
    "rw.hudBoxesLoading": "正在用零 token 本地小模型补齐检测框…",
    "rw.hudBoxesShow": "显示 BBOX 框",
    "rw.hudBoxesHide": "隐藏 BBOX 框",
    "rw.hudExport": "生成 AR HUD 视频",
    "rw.hudExporting": "正在渲染 HUD…",
    "rw.hudPreviewRendered": "查看已渲染 HUD 视频",
    "rw.hudPreviewOriginal": "切回实时矢量 HUD",
    "rw.hudDownload": "下载 HUD MP4",
    "rw.keyframes": "关键证据帧截图与 BBOX 标注",
    "rw.keyframesEmpty": "暂未缓存关键证据帧。",
    "rw.boxesCount": "{n} 框",
    "rw.noBoxes": "无框",
    "rw.usage": "实际用量", "rw.budget": "预算", "rw.termination": "终止原因",
    "rw.costUnknown": "费用未上报", "rw.evidenceCount": "{n} 条引用",
    "rw.count": "计数", "rw.limitations": "已知局限", "rw.syncHint": "深推理为同步 A2 运行；轮次来自运行记录，不依赖任务事件。",
    "rw.reportLocalHint": "报告由当前回答与运行轨迹即时汇总；固定报告仍可基于回答快照生成。",
    "rw.degradation": "降级",
    "rw.revBadge": "[REV] 倒放",
    "rw.rawVsEnhanced": "原生 vs 暗房辅助对比",
    "rw.enhancedPhys": "物理增强 l_phys（对照原帧）",
    "rw.enhancedNeural": "神经增强 l_neural（辅助读图，非原生真值）",
    "rw.reverseBadge": "倒放 [REV]",
    "rw.bookmarks": "调查书签锚点",
    "rw.bookmarkOpen": "待复核",
    "rw.bookmarkResolved": "已核销",
    "rw.event.bookmark_marked": "已标记可疑书签",
    "rw.event.bookmark_resolved": "已完成书签回看核销",
    "rw.event.segment_mounted": "已挂载长片分段上下文",
    "rw.event.segment_unmounted": "已卸载长片分段上下文",
    "rw.event.darkroom_enhanced": "已执行数字暗房辅助对比",
    "rw.event.belief_map_updated": "时空信念地图已更新",
  },
  en: {
    "rw.title": "Reasoning workbench", "rw.close": "Collapse workbench", "rw.wait": "Waiting for server events; no estimated progress is shown.",
    "rw.plan": "Analysis plan", "rw.evidence": "Evidence matrix", "rw.activity": "Execution log", "rw.answer": "Current answer",
    "rw.report": "Same-source report", "rw.coverage": "Actual coverage", "rw.cost": "Call cost", "rw.unknown": "Unavailable",
    "rw.cancel": "Cancel analysis", "rw.cancelling": "Cancelling…", "rw.correct": "Correct and recheck",
    "rw.reportBlocked": "This answer has no citable evidence version (A0/A2 single pass); reports need a deep-reasoning result",
    "rw.correctBlocked": "This run has no correctable plan (legacy run); cannot create a linked recheck",
    "rw.correctPh": "Describe the entity, scope or evidence correction. This remains unverified input until checked.",
    "rw.correctSubmit": "Create linked recheck", "rw.feedback": "Feedback is reviewed later; it does not directly change the model or become truth.",
    "rw.feedbackPh": "Describe an error or omission for subsequent evaluation review.",
    "rw.feedbackSubmit": "Submit feedback", "rw.feedbackDone": "Feedback recorded for human review.",
    "rw.reportCreate": "Generate report from this answer version", "rw.reportVersion": "Answer version v{n}",
    "rw.noAnswer": "No answer yet; committed evidence events are still available.", "rw.noEvidence": "No publishable citations yet.",
    "rw.noTrace": "The trace is not ready, or execution failed before evidence collection.", "rw.video": "Evidence locator",
    "rw.seek": "Seek", "rw.frame": "Frame", "rw.time": "Time", "rw.mode": "Mode", "rw.source": "Source",
    "rw.observed": "Observed", "rw.inferred": "Inferred", "rw.unknownMode": "Unknown",
    "rw.version": "Version", "rw.historical": "Viewing an immutable historical snapshot; newer answers do not overwrite it.",
    "rw.correctionDone": "A linked recheck was created; the previous answer is unchanged.",
    "rw.failed": "Failed to load workbench", "rw.reportDone": "Report pinned to source answer v{n}.",
    "rw.noCost": "Unknown cost does not mean free.", "rw.negationYes": "Coverage permits negation within the stated scope",
    "rw.negationNo": "Coverage is insufficient; not detected does not mean absent",
    "rw.status.queued": "Accepted", "rw.status.running": "Collecting evidence", "rw.status.cancelling": "Cancelling",
    "rw.status.completed": "Execution completed", "rw.status.degraded": "Completed with degradation", "rw.status.failed": "Execution failed",
    "rw.status.cancelled": "Cancelled", "rw.status.awaiting_confirmation": "Awaiting confirmation", "rw.status.waiting_index": "Waiting for index",
    "rw.evidence.pending": "Evidence pending", "rw.evidence.sufficient": "Sufficient evidence (review still advised)",
    "rw.evidence.insufficient": "Insufficient evidence", "rw.evidence.contradicted": "Conflicting evidence",
    "rw.event.run_accepted": "Run accepted", "rw.event.plan_created": "Task graph created",
    "rw.event.task_started": "Execution started", "rw.event.round_started": "Evidence round started",
    "rw.event.locate_completed": "Candidate intervals located", "rw.event.observation_recorded": "Observation committed",
    "rw.event.model_call_completed": "Model call accounted", "rw.event.link_completed": "Evidence linked",
    "rw.event.assess_completed": "Sufficiency assessed", "rw.event.answer_snapshot_ready": "Answer snapshot committed",
    "rw.event.run_completed": "Run completed", "rw.event.run_degraded": "Run completed with degradation",
    "rw.event.run_failed": "Run failed", "rw.event.run_cancelled": "Run cancelled",
    "rw.event.cancellation_requested": "Cancellation requested", "rw.event.user_correction_recorded": "User correction recorded",
    "rw.event.artifact_ready": "Derived evidence artifact ready", "rw.event.feedback_recorded": "Feedback recorded",
    "rw.event.plan_updated": "Task graph updated", "rw.event.cost_updated": "Call cost updated",
    "rw.event.answer_ready": "Answer ready",
    "rw.artifacts": "Derived artifacts", "rw.artifact.table": "Data table", "rw.artifact.frame": "Annotated frame",
    "rw.artifact.preview": "Inspect", "rw.artifact.csv": "Export CSV",
    "rw.artifact.overlay": "Show overlay", "rw.artifact.raw": "Raw frame",
    "rw.template.general": "General investigation", "rw.template.traffic": "Traffic professional",
    "rw.correctionActiveDone": "Planned recheck triggered on active run; unaffected nodes preserved.",
    "rw.reportTab": "Reasoning report", "rw.reportTitle": "Video deep-reasoning report",
    "rw.question": "Question", "rw.assessment": "Sufficiency assessment", "rw.chain": "Event chain",
    "rw.rounds": "Evidence rounds", "rw.round": "Round {n}", "rw.roundWins": "{n} window(s)",
    "rw.roundSlots": "slots {filled}/{total}", "rw.noRound": "No rounds recorded",
    "rw.hudLabel": "AR HUD · analyzed ranges and citation times", "rw.hudLegend": "Watched / index only / unviewed",
    "rw.hudFine": "Watched", "rw.hudIndex": "Index only", "rw.hudGap": "Unviewed",
    "rw.hudNone": "No analyzable ranges for this run.",
    "rw.hudObs": "Observed ranges", "rw.obsCount": "observation(s)",
    "rw.obsDetail": "Observation details (what range was watched, what was seen)",
    "rw.obsNone": "No observation details for this run.",
    "rw.obsNow": "Playhead inside observation: {span} · {text}",
    "rw.obsNoneNow": "Playhead outside observed ranges",
    "rw.hudBoxesUnavailable": "Local detector boxes unavailable or empty; HUD shows verified watched ranges and citation timestamps without fabricated boxes.",
    "rw.hudBoxesReady": "Local detector boxes ready ({method}, {n} frame(s) with boxes)",
    "rw.hudBoxesMissing": "Local small-model weights unavailable; HUD marks observed ranges and timestamps without drawing fake boxes.",
    "rw.hudBoxesEmpty": "Local detector scanned sampled frames with 0 detections; no fabricated boxes drawn.",
    "rw.hudBoxesLoading": "Scanning sampled frames with zero-token local detector…",
    "rw.hudBoxesShow": "Show BBOX",
    "rw.hudBoxesHide": "Hide BBOX",
    "rw.hudExport": "Render AR HUD video",
    "rw.hudExporting": "Rendering HUD…",
    "rw.hudPreviewRendered": "Preview rendered HUD MP4",
    "rw.hudPreviewOriginal": "Live SVG HUD",
    "rw.hudDownload": "Download HUD MP4",
    "rw.keyframes": "Key evidence screenshots & BBOX",
    "rw.keyframesEmpty": "No keyframe screenshots cached yet.",
    "rw.boxesCount": "{n} box(es)",
    "rw.noBoxes": "No boxes",
    "rw.usage": "Actual usage", "rw.budget": "Budget", "rw.termination": "Termination",
    "rw.costUnknown": "Cost not reported", "rw.evidenceCount": "{n} citation(s)",
    "rw.count": "Count", "rw.limitations": "Known limitations", "rw.syncHint": "Deep reasoning is a synchronous A2 run; rounds come from the run record, not task events.",
    "rw.reportLocalHint": "This report is assembled from the current answer and trace; a pinned report can still be generated from the answer snapshot.",
    "rw.degradation": "Degradation",
    "rw.revBadge": "[REV]",
    "rw.rawVsEnhanced": "RAW vs ENHANCED comparison",
    "rw.enhancedPhys": "Physical darkroom l_phys (cross-check RAW)",
    "rw.enhancedNeural": "Neural darkroom l_neural (visual aid only, non-authoritative)",
    "rw.reverseBadge": "[REV]",
    "rw.bookmarks": "Investigation bookmarks",
    "rw.bookmarkOpen": "Open",
    "rw.bookmarkResolved": "Resolved",
    "rw.event.bookmark_marked": "Visual bookmark pinned",
    "rw.event.bookmark_resolved": "Visual bookmark revisited",
    "rw.event.segment_mounted": "Segment context mounted",
    "rw.event.segment_unmounted": "Segment context unmounted",
    "rw.event.darkroom_enhanced": "Darkroom visual aid generated",
    "rw.event.belief_map_updated": "Belief map updated",
  },
});

const TERMINAL = new Set(["completed", "degraded", "failed", "cancelled"]);
const EVENTS = ["run_accepted", "plan_created", "plan_updated", "task_started", "round_started",
  "locate_completed", "observation_recorded", "model_call_completed", "cost_updated", "link_completed",
  "assess_completed", "answer_snapshot_ready", "answer_ready", "run_completed", "run_degraded", "run_failed",
  "run_cancelled", "cancellation_requested", "user_correction_recorded", "artifact_ready", "feedback_recorded",
  "bookmark_marked", "bookmark_resolved", "segment_mounted", "segment_unmounted", "darkroom_enhanced", "belief_map_updated"];
const textOf = (value) => typeof value === "string" ? value : value?.[LANG] || value?.zh || value?.en || "";
const clock = (value) => `${Math.floor(Number(value || 0) / 60)}:${String(Math.floor(Number(value || 0) % 60)).padStart(2, "0")}`;

/* initialSeek：宿主页（如聊天页的引用“定位”）传入秒数，首轮数据渲染完成后定位播放器。 */
export function createReasoningWorkbench(host, { runId, fallback = null, videoId = "", focusHud = false, onClose, onOpenRun, onUpdate, initialSeek = 0 }) {
  let state = {
    run: null, plan: null, trace: null, snapshot: null, artifacts: [],
    artifactDetails: {}, report: null, events: [], noticeText: "",
    feedbackRecorded: false, fallback, videoId,
    hudData: null, hudFetchedFor: "", hudLoading: false,
    hudVideoUrl: "", hudVideoError: "",
  };
  let pendingSeek = Math.max(0, Number(initialSeek) || 0);
  let pendingHud = !!focusHud;
  let showHudBoxes = true;
  let previewHudVideo = false;
  const viewTrace = () => state.snapshot?.trace || state.trace;
  const deepAnswer = () => state.snapshot?.answer || state.fallback?.answer || null;
  const deepTrace = () => viewTrace() || state.fallback?.answer?.reasoning_trace
    || state.fallback?.answer?.reasoning || null;
  const deepCoverage = () => normalizeCoverage(deepAnswer()) || deepTrace()?.coverage || null;
  const deepCitations = () => deepTrace()?.citations || deepAnswer()?.citations || [];
  const deepRounds = () => deepTrace()?.rounds || [];
  const resolveVideoId = () => (
    state.videoId
    || state.plan?.task?.video_ids?.[0]
    || deepAnswer()?.hud_tracks?.video_id
    || deepAnswer()?.evidence_frames?.[0]?.video_id
    || deepCoverage()?.scope?.video_ids?.[0]
    || deepAnswer()?.evidence_coverage?.scope?.video_ids?.[0]
    || deepCitations()?.[0]?.locator?.source_id
    || deepCitations()?.[0]?.video_id
    || ""
  );
  const activeHudData = () => state.hudData || deepAnswer()?.hud_tracks || null;
  const hasHudContext = () => !!(
    deepRounds().length
    || deepAnswer()?.reasoning_trace
    || (deepAnswer()?.observations?.length || 0) > 0
    || (deepAnswer()?.evidence_frames?.length || 0) > 0
    || (deepCitations()?.length || 0) > 0
    || (activeHudData()?.frames?.length || 0) > 0
    || deepCoverage()
  );
  const isDeep = () => hasHudContext();
  const citeTime = (citation) => Number(citation?.time_s ?? citation?.locator?.time ?? 0);

  function cleanCoverageText(text) {
    const coverage = deepCoverage();
    const gaps = coverage?.unscanned_ranges || coverage?.gaps || [];
    if (gaps.length) return text;
    return String(text || "")
      .replace(/但?覆盖(范围)?(被标记为)?不(充分|足)[，,。]?/g, "")
      .replace(/coverage (is )?insufficient[,.]?/ig, "");
  }
  let source = null;
  let eventTimer = null;
  let disposed = false;
  let refreshing = false;
  let queued = false;
  let selectedVersion = 0;
  let selectedNode = "";
  let selectedArtifactId = "";
  let showOverlay = true;
  let reportTemplate = "general_investigation";
  let activeTab = "evidence";
  let lastSeekTime = 0;

  async function refresh() {
    if (disposed || refreshing) { queued = true; return; }
    refreshing = true;
    try {
      const lastSeq = state.events.length ? state.events[state.events.length - 1].seq : 0;
      const [detail, planData, traceData, artifacts, eventsData] = await Promise.all([
        getAgentRun(runId), getReasoningPlan(runId), getReasoningTrace(runId),
        listReasoningArtifacts(runId), getReasoningEvents(runId, lastSeq),
      ]);
      if (disposed) return;
      state.run = detail.reasoning_run;
      state.plan = planData.plan;
      state.trace = traceData.trace;
      state.artifacts = artifacts.items || [];
      if (Array.isArray(eventsData?.items) && eventsData.items.length) {
        const merged = new Map(state.events.map((x) => [x.seq, x]));
        for (const item of eventsData.items) {
          if (item && item.type !== "heartbeat") merged.set(item.seq, item);
        }
        state.events = [...merged.values()].sort((a, b) => a.seq - b.seq).slice(-100);
      }
      if (state.events.some((e) => e.type === "feedback_recorded")) state.feedbackRecorded = true;
      if (!selectedVersion) selectedVersion = state.run.current_answer_version || 0;
      if (selectedVersion > state.run.current_answer_version) selectedVersion = state.run.current_answer_version;
      state.snapshot = selectedVersion ? (await getReasoningAnswer(runId, selectedVersion)).snapshot : null;
      const liveVideo = host.querySelector("video");
      const preservedTime = (liveVideo && liveVideo.currentTime > 0) ? liveVideo.currentTime : lastSeekTime;
      render(preservedTime);
      if (pendingSeek > 0) {
        const target = pendingSeek;
        pendingSeek = 0;
        seek(target);
      }
      if (pendingHud) {
        pendingHud = false;
        requestAnimationFrame(() => {
          host.querySelector(".rw-video-wrap")?.scrollIntoView({ block: "start", behavior: "smooth" });
        });
      }
      if (TERMINAL.has(state.run.execution_status)) {
        source?.close();
        source = null;
        onUpdate?.(state.run);
      }
    } catch (error) {
      if (!disposed) {
        host.innerHTML = `<div class="rw-error">${esc(t("rw.failed"))}: ${esc(error.message || String(error))}</div>`;
      }
    } finally {
      refreshing = false;
      if (queued && !disposed) { queued = false; setTimeout(refresh, 150); }
    }
  }

  function connect() {
    // 契约（T112）：EventSource 按规范自动带 Accept: text/event-stream；
    // 普通 fetch 不带该头会拿到 JSON 快照（agent_api 的 /events 分支），
    // 所以这里不要改成 fetch + 自定义头。
    source?.close();
    source = new EventSource(`/api/agent/runs/${encodeURIComponent(runId)}/events`);
    const queueRefresh = () => {
      clearTimeout(eventTimer);
      eventTimer = setTimeout(() => { if (!disposed) refresh(); }, 120);
    };
    const receive = (event) => {
      try {
        const item = JSON.parse(event.data);
        if (item.type === "heartbeat") return;
        state.events = [...state.events.filter((x) => x.seq !== item.seq), item].sort((a, b) => a.seq - b.seq).slice(-100);
        queueRefresh();
        if (["run_completed", "run_degraded", "run_failed", "run_cancelled"].includes(item.type)) {
          source?.close(); source = null;
        }
      } catch { queueRefresh(); }
    };
    EVENTS.forEach((type) => source.addEventListener(type, receive));
    source.onerror = () => { /* EventSource reconnects with Last-Event-ID; waiting text stays honest. */ };
  }

  function statusPill() {
    const run = state.run;
    if (!run) return "";
    const bad = ["failed", "cancelled"].includes(run.execution_status);
    const warn = !TERMINAL.has(run.execution_status) || run.execution_status === "degraded";
    return `<span class="pill ${bad ? "red" : warn ? "amber" : "green"}">${esc(t(`rw.status.${run.execution_status}`))}</span>`;
  }

  function evidenceStatus() {
    const traceStatus = deepTrace()?.evidence_status;
    if (["sufficient", "insufficient", "contradicted"].includes(traceStatus)) {
      return traceStatus;
    }
    if (deepAnswer()?.reasoning?.status === "sufficient") return "sufficient";
    return state.run?.evidence_status || "pending";
  }

  function degradationCodes() {
    return (deepTrace()?.degradations || [])
      .map((item) => item?.code || item?.reason || "")
      .filter(Boolean);
  }

  function roundParts(round, index) {
    // trace@2 的轮次是嵌套结构（locate/observe/assess）；早期快照是扁平字段。
    // 两种都读——否则数据明明在快照里，界面却显示“第 N 轮 · 0 帧 · 0 calls”的假空。
    const locate = round.locate || {};
    const observe = round.observe || {};
    const assess = round.assess || {};
    const windows = locate.candidate_windows || round.candidate_windows || [];
    const observations = observe.observations || round.observations || [];
    const frames = observe.frames_observed ?? round.frames_observed ?? 0;
    const calls = (observe.model_call_ids || []).length || Number(round.vision_calls || 0);
    return {
      index,
      windows,
      observations,
      frames,
      calls,
      filled: assess.slot_filled ?? round.slot_filled ?? 0,
      total: assess.slot_total ?? round.slot_total ?? 0,
      action: round.action || "observe",
      reason: assess.reason || "",
      latency: round.latency_ms,
    };
  }

  function obsTimes(observation) {
    const times = (observation.frame_refs || []).map((f) => Number(f.time_s)).filter(Number.isFinite);
    if (!times.length) return "";
    const start = Math.min(...times);
    const end = Math.max(...times);
    return start === end ? clock(start) : `${clock(start)}–${clock(end)}`;
  }

  function deepRoundRows() {
    return deepRounds().map((round, index) => {
      const r = roundParts(round, index);
      const wins = r.windows.map((w) => `${clock(w.start_s)}–${clock(w.end_s)}`).join(" · ");
      // 每轮观察摘要：让人看出“这轮到底看到了什么”，而不是只有计数。
      const obsRows = r.observations.map((obs) => {
        const text = textOf(obs.content) || String(obs.raw_quote || "").slice(0, 160);
        const frames = (obs.frame_refs || []).length;
        return `<div class="rw-round-obs"><span class="mono">${esc(obsTimes(obs) || "—")}</span>
          <span class="rw-mode">${esc(obs.observation_kind || "observe")}</span>
          <span class="hint">${frames} ${esc(t("rw.frame"))}</span>
          <span class="rw-round-obs-text">${esc(text.slice(0, 220))}</span></div>`;
      }).join("");
      return `<div class="rw-round">
        <div><b>${esc(t("rw.round", { n: Number(round.round_index ?? r.index + 1) }))}</b>
          <span class="rw-mode">${esc(r.action)}</span>
          ${r.reason ? `<span class="hint">${esc(r.reason)}</span>` : ""}</div>
        <div class="hint">${esc(t("rw.roundWins", { n: r.windows.length }))}${wins ? ` · ${esc(wins)}` : ""}
          · ${r.frames} ${esc(t("rw.frame"))}
          · ${r.calls} calls
          · ${esc(t("rw.roundSlots", { filled: r.filled, total: r.total }))}
          · ${Math.round(Number(r.latency || 0))}ms</div>
        ${obsRows}
      </div>`;
    }).join("");
  }

  function roundsHtml() {
    const rounds = deepRounds();
    return `<section class="rw-section"><div class="rw-section-head"><b>${esc(t("rw.rounds"))}</b><span>${rounds.length}</span></div>
      <div class="rw-rounds">${deepRoundRows() || `<div class="rw-empty">${esc(t("rw.noRound"))}</div>`}</div></section>`;
  }

  function deepObservations() {
    // 优先摊平 deep rounds；统一 InvestigationSession 答案直接读 answer.observations / observed_windows。
    const out = [];
    deepRounds().forEach((round) => {
      const observe = round.observe || {};
      (observe.observations || round.observations || []).forEach((obs) => {
        const times = (obs.frame_refs || []).map((f) => Number(f.time_s)).filter(Number.isFinite);
        out.push({
          observation_id: obs.observation_id,
          kind: obs.observation_kind || "observe",
          start: times.length ? Math.min(...times) : null,
          end: times.length ? Math.max(...times) : null,
          frames: (obs.frame_refs || []).length,
          summary: (textOf(obs.content) || String(obs.raw_quote || ""))
          .replace(/\*{1,3}|#{1,3}\s?/g, "").replace(/\s+/g, " ").trim(),
        });
      });
    });
    if (!out.length) {
      const sessionObs = deepAnswer()?.observations || state.trace?.observations || [];
      sessionObs.forEach((obs, idx) => {
        const ev = obs?.evidence || {};
        const win = obs?.window || ev.window || obs?.typed_payload?.window || {};
        const rawTimes = [
          ...(Array.isArray(obs?.timestamps) ? obs.timestamps : []),
          ...(Array.isArray(ev?.timestamps) ? ev.timestamps : []),
        ].map((p) => Number(typeof p === "object" && p !== null ? p.t : p)).filter(Number.isFinite);
        const w0 = win.t_start != null ? Number(win.t_start) : (rawTimes.length ? Math.min(...rawTimes) : null);
        const w1 = win.t_end != null ? Number(win.t_end) : (rawTimes.length ? Math.max(...rawTimes) : w0);
        const sf = obs?.source_frames || ev.source_frames || [];
        const rawSum = textOf(obs?.summary || ev.summary || obs?.typed_payload?.summary || "")
          || `${ev.kind || obs?.kind || "observe"}`;
        out.push({
          observation_id: ev.id || obs?.observation_id || `obs_${idx + 1}`,
          kind: String(ev.kind || obs?.observation_kind || "observe"),
          start: Number.isFinite(w0) ? w0 : null,
          end: Number.isFinite(w1) ? w1 : null,
          frames: Math.max(sf.length, rawTimes.length, Number(obs?.acquired_frame_count || 0)),
          order: String(obs?.frame_order || obs?.order || ev.frame_order || ev.order || "forward"),
          evidenceRole: String(obs?.evidence_role || ev.evidence_role || ""),
          darkroomMethod: String(obs?.darkroom_method || ev.darkroom_method || ""),
          summary: String(rawSum).replace(/\*{1,3}|#{1,3}\s?/g, "").replace(/\s+/g, " ").trim(),
        });
      });
    }
    if (!out.length) {
      const wins = deepAnswer()?.evidence_coverage?.observed_windows || deepCoverage()?.scanned_ranges || [];
      wins.forEach((w, idx) => {
        const w0 = Number(w.t_start ?? w.start_s);
        const w1 = Number(w.t_end ?? w.end_s);
        if (!Number.isFinite(w0) || !Number.isFinite(w1)) return;
        out.push({
          observation_id: `win_${idx + 1}`,
          kind: w.mode || "observe",
          start: w0,
          end: w1,
          frames: Number(w.unique_frame_count || 0),
          summary: `${clock(w0)}–${clock(w1)}`,
        });
      });
    }
    return out;
  }

  /* 覆盖/观察条带的位置换算：视频时长优先，无时长时用覆盖区间口径。 */
  function timelineSpan() {
    const coverage = deepCoverage() || {};
    const ranges = coverage.scanned_ranges || (coverage.ranges || []);
    const scoped = coverage.scope?.time || {};
    const end = Number(scoped.end_s)
      || Math.max(1, ...ranges.map((row) => Number(row.end_s) || 0),
        ...deepObservations().map((obs) => obs.end || 0),
        ...deepCitations().map((c) => citeTime(c) || 0));
    const start = Number(scoped.start_s) || 0;
    return { start, end, span: Math.max(0.001, end - start) };
  }

  /* AR HUD：对齐既有 AR 证据工作台的形态——视频上只放左下角小信息板
     （等宽小字、单行省略，不拉横幅、不铺长文），条带与引用刻度全部落在
     视频下方时间轴里，避免遮挡画面内容。 */
  function hudHtml() {
    const coverage = deepCoverage() || {};
    const ranges = coverage.scanned_ranges || (coverage.ranges || []);
    const gaps = coverage.unscanned_ranges || (coverage.gaps || []).map((gap) => ({ ...gap, mode: "unscanned" }));
    const rows = [...ranges, ...gaps];
    const citations = deepCitations();
    const observations = deepObservations();
    if (!rows.length && !citations.length && !observations.length) {
      return `<div class="rw-hud rw-hud-empty">${esc(t("rw.hudNone"))}</div>`;
    }
    const frames = Number(coverage.watched_frames || 0)
      || rows.reduce((sum, row) => sum + (Number(row.unique_frame_count) || 0), 0)
      || observations.reduce((sum, obs) => sum + obs.frames, 0);
    const meta = `${frames} ${t("rw.frame")} · ${observations.length} ${t("rw.obsCount")}`;
    return `<div class="rw-hud">
      <div class="rw-hud-panel">
        <div class="rw-hud-row"><span class="mono" id="rwHudMeta" data-base="${esc(meta)}">t=--.-s · ${esc(meta)}</span></div>
        <div class="rw-hud-row"><span class="rw-hud-nowtxt" id="rwHudNow">—</span></div>
        <div class="rw-hud-row rw-hud-legend">
          <span><i class="fine"></i>${esc(t("rw.hudFine"))}</span>
          <span><i class="index"></i>${esc(t("rw.hudIndex"))}</span>
          <span><i class="gap"></i>${esc(t("rw.hudGap"))}</span>
          <span><i class="obs"></i>${esc(t("rw.hudObs"))}</span></div>
      </div>
    </div>`;
  }

  function deepBookmarks() {
    const byId = new Map();
    const lists = [
      state.trace?.bookmarks,
      state.plan?.bookmarks,
      deepAnswer()?.bookmarks,
      state.run?.bookmarks,
    ];
    for (const arr of lists) {
      if (!Array.isArray(arr)) continue;
      for (const bm of arr) {
        if (!bm || typeof bm !== "object") continue;
        const bid = String(bm.bookmark_id || "").trim();
        if (!bid) continue;
        byId.set(bid, {
          bookmark_id: bid,
          t_start: Number(bm.t_start ?? 0),
          t_end: Number(bm.t_end ?? bm.t_start ?? 0),
          status: String(bm.status || "open"),
          priority: String(bm.priority || "high"),
          note: String(bm.note || ""),
        });
      }
    }
    for (const evt of state.events || []) {
      const p = evt?.payload || {};
      const evKind = p.event_type || evt.type;
      const bid = String(p.bookmark_id || "").trim();
      if (!bid) continue;
      if (evKind === "bookmark_marked") {
        const prev = byId.get(bid) || {};
        byId.set(bid, {
          bookmark_id: bid,
          t_start: Number(p.t_start ?? prev.t_start ?? 0),
          t_end: Number(p.t_end ?? prev.t_end ?? 0),
          status: prev.status === "resolved" ? "resolved" : "open",
          priority: String(p.priority || prev.priority || "high"),
          note: String(p.note || prev.note || ""),
        });
      } else if (evKind === "bookmark_resolved") {
        const prev = byId.get(bid) || { bookmark_id: bid, t_start: 0, t_end: 0, priority: "high", note: "" };
        byId.set(bid, { ...prev, status: "resolved" });
      }
    }
    return [...byId.values()];
  }

  /* 时间轴：覆盖条带（细看/仅索引/未查看）+ 观察条带 + 书签锚点 + 引用刻度 + 播放头，
     与 AR 证据工作台的时间轴同构，不占用画面。 */
  function timelineHtml() {
    const { start, span } = timelineSpan();
    const pos = (value) => Math.max(0, Math.min(100, ((Number(value) - start) / span) * 100));
    const coverage = deepCoverage() || {};
    const rows = [
      ...(coverage.scanned_ranges || coverage.ranges || []),
      ...(coverage.unscanned_ranges || (coverage.gaps || []).map((gap) => ({ ...gap, mode: "unscanned" }))),
    ];
    const band = (row) => {
      const a = pos(row.start_s);
      const b = pos(row.end_s);
      const mode = row.mode === "index_only" ? "index" : row.mode === "unscanned" ? "gap" : "fine";
      return `<span class="rw-tl-band ${mode}" data-start="${Number(row.start_s) || 0}" data-end="${Number(row.end_s) || 0}" style="left:${a}%;width:${Math.max(0.3, b - a)}%"></span>`;
    };
    const obsBands = deepObservations()
      .filter((obs) => obs.start != null && obs.end != null)
      .map((obs) => {
        const a = pos(obs.start);
        const b = pos(obs.end);
        return `<span class="rw-tl-obsband" data-obs="${esc(obs.observation_id)}" data-start="${obs.start}" data-end="${obs.end}" style="left:${a}%;width:${Math.max(0.5, b - a)}%"></span>`;
      }).join("");
    const bookmarks = deepBookmarks();
    const bmMarkers = bookmarks.map((bm) => {
      const st = bm.status === "resolved" ? t("rw.bookmarkResolved") : t("rw.bookmarkOpen");
      return `<button class="rw-marker rw-bookmark-marker ${esc(bm.status)}" style="left:${pos(bm.t_start)}%"
        data-time="${Number(bm.t_start) || 0}" data-video-time="${Number(bm.t_start) || 0}"
        title="${esc(`${bm.bookmark_id} [${st}] ${clock(bm.t_start)}–${clock(bm.t_end)} ${bm.note}`)}"></button>`;
    }).join("");
    const citations = deepCitations();
    const markers = citations.map((c) => `<button class="rw-marker" style="left:0"
      data-time="${citeTime(c)}" data-video-time="${citeTime(c)}" title="${esc(clock(citeTime(c)))}"></button>`).join("");
    return `<div class="rw-timeline" id="rwTimeline">
      <div class="rw-tl-bands">${rows.map(band).join("")}</div>
      <div class="rw-tl-obs">${obsBands}</div>
      ${bmMarkers}
      ${markers}
      <span class="rw-tl-head" data-tl-head></span>
    </div>`;
  }

  function hudStatusNote() {
    if (state.hudLoading) return t("rw.hudBoxesLoading");
    const hud = activeHudData();
    if (!hud) return t("rw.hudBoxesUnavailable");
    if (hud.detector_available === false) return t("rw.hudBoxesMissing");
    const boxed = (hud.frames || []).filter((f) => Array.isArray(f.boxes) && f.boxes.length > 0).length;
    if (boxed > 0) return t("rw.hudBoxesReady", { method: hud.method || "YOLOX-S", n: boxed });
    return t("rw.hudBoxesEmpty");
  }

  function nonOverlappingTags(boxes, maxTags = 5) {
    const sorted = [...(boxes || [])]
      .filter((ov) => Array.isArray(ov?.bbox) && ov.bbox.length === 4)
      .sort((a, b) => Number(b.confidence || 0) - Number(a.confidence || 0));
    const placed = [];
    const chosen = [];
    for (const ov of sorted) {
      const [x, y] = ov.bbox.map(Number);
      if (!Number.isFinite(x) || !Number.isFinite(y)) continue;
      if (placed.some((p) => Math.abs(p.x - x) < 0.14 && Math.abs(p.y - y) < 0.08)) continue;
      placed.push({ x, y });
      chosen.push(ov);
      if (chosen.length >= maxTags) break;
    }
    return chosen;
  }

  function resolvedGalleryFrames(videoId = resolveVideoId()) {
    const hud = activeHudData();
    const hudFrames = Array.isArray(hud?.frames) ? hud.frames : [];
    const rawCands = Array.isArray(deepAnswer()?.evidence_frames) && deepAnswer().evidence_frames.length
      ? deepAnswer().evidence_frames
      : deepCitations()
        .filter((c) => c?.frame_url || c?.locator?.frame_url || (videoId && (c?.time_s ?? c?.locator?.time) != null))
        .map((c, idx) => {
          const ts = Number(c.time_s ?? c.locator?.time ?? 0);
          return {
            frame_id: c.citation_id || `cite_${idx}`,
            video_id: videoId,
            t_s: ts,
            frame_url: c.frame_url || c.locator?.frame_url || `/api/videos/${encodeURIComponent(videoId)}/frames/${ts.toFixed(2)}s.jpg`,
            accessible: true,
            overlays: Array.isArray(c.overlays) ? c.overlays : [],
          };
        });
    const combined = [...rawCands, ...hudFrames.map((hf, idx) => ({
      frame_id: `hud_${idx}`,
      video_id: videoId,
      t_s: Number(hf.t_s || 0),
      frame_url: hf.frame_url || (videoId ? `/api/videos/${encodeURIComponent(videoId)}/frames/${Number(hf.t_s || 0).toFixed(2)}s.jpg` : ""),
      accessible: true,
      overlays: Array.isArray(hf.boxes) ? hf.boxes : [],
    }))].filter((f) => f && f.frame_url && f.accessible !== false);
    const deduped = [];
    const seen = new Set();
    for (const item of combined.sort((a, b) => Number(a.t_s || 0) - Number(b.t_s || 0))) {
      const ts = Number(item.t_s || 0);
      const bucket = Math.round(ts * 2);
      if (seen.has(bucket) || deduped.some((prev) => Math.abs(prev.t_s - ts) < 0.6)) continue;
      seen.add(bucket);
      deduped.push({ ...item, t_s: ts });
    }
    return deduped.slice(0, 8).map((f) => {
      const ts = Number(f.t_s || 0);
      let overlays = Array.isArray(f.overlays) ? f.overlays : [];
      if (!overlays.length && hudFrames.length) {
        const nearest = hudFrames.reduce((best, cand) => (
          !best || Math.abs(Number(cand.t_s) - ts) < Math.abs(Number(best.t_s) - ts) ? cand : best
        ), null);
        if (nearest && Math.abs(Number(nearest.t_s) - ts) <= 0.85 && Array.isArray(nearest.boxes)) {
          overlays = nearest.boxes;
        }
      }
      return { ...f, t_s: ts, overlays };
    });
  }

  function frameStageOverlayHtml(overlays) {
    if (!showHudBoxes || !Array.isArray(overlays) || !overlays.length) return "";
    const rects = overlays.map((ov) => {
      const b = Array.isArray(ov?.bbox) ? ov.bbox.map(Number) : [];
      if (b.length !== 4 || b.some((n) => !Number.isFinite(n))) return "";
      const [x, y, w, h] = b;
      if (w <= 0 || h <= 0) return "";
      return `<rect x="${x}" y="${y}" width="${w}" height="${h}" fill="rgba(56,189,248,0.14)" stroke="#38BDF8" stroke-width="2.2" vector-effect="non-scaling-stroke"/>`;
    }).filter(Boolean).join("");
    const tags = nonOverlappingTags(overlays, 4).map((ov) => {
      const b = Array.isArray(ov?.bbox) ? ov.bbox.map(Number) : [];
      if (b.length !== 4 || b.some((n) => !Number.isFinite(n))) return "";
      const [x, y] = b;
      const below = y < 0.14;
      const lbl = ov?.track_id ? `#${ov.track_id} ${ov.label || "object"}` : (ov?.label || "object");
      const conf = Number(ov?.confidence || 0);
      return `<span class="rw-box-tag${below ? " below" : ""}" style="position:absolute;left:${(x * 100).toFixed(2)}%;top:${(y * 100).toFixed(2)}%">${esc(lbl)}${conf > 0 ? ` ${conf.toFixed(2)}` : ""}</span>`;
    }).filter(Boolean).join("");
    return rects ? `<div class="rw-hud-boxlayer" style="position:absolute;inset:0;pointer-events:none;z-index:2;overflow:hidden;"><svg class="rw-hud-boxes" viewBox="0 0 1 1" preserveAspectRatio="none" style="position:absolute;inset:0;width:100%;height:100%;display:block;">${rects}</svg><div class="rw-hud-tags" style="position:absolute;inset:0;pointer-events:none;">${tags}</div></div>` : "";
  }

  function keyframeGalleryHtml(videoId = resolveVideoId()) {
    const frames = resolvedGalleryFrames(videoId);
    if (!frames.length) {
      return state.hudLoading
        ? `<div class="rw-empty">${esc(t("rw.hudBoxesLoading"))}</div>`
        : `<div class="rw-empty">${esc(t("rw.keyframesEmpty"))}</div>`;
    }
    return `<div class="rw-gallery-grid">${frames.map((f) => {
      const boxCount = f.overlays.length;
      return `<div class="rw-gallery-card">
        <div class="rw-gallery-stage">
          <img src="${esc(f.frame_url)}" alt="${esc(clock(f.t_s))}" loading="lazy">
          ${frameStageOverlayHtml(f.overlays)}
        </div>
        <div class="rw-gallery-foot">
          <span class="mono">${esc(clock(f.t_s))} · <span class="${boxCount ? "ok" : "hint"}">${esc(boxCount ? t("rw.boxesCount", { n: boxCount }) : t("rw.noBoxes"))}</span></span>
          <button type="button" class="btn sm" data-seek="${f.t_s}">${esc(t("rw.seek"))}</button>
        </div>
      </div>`;
    }).join("")}</div>`;
  }

  function videoHtml() {
    const videoId = resolveVideoId();
    if (!videoId) return "";
    const citations = deepCitations();
    const deep = isDeep();
    const observations = deep ? deepObservations() : [];
    const obsList = observations.map((obs) => {
      const span = obs.start != null && obs.end != null
        ? (obs.start === obs.end ? clock(obs.start) : `${clock(obs.start)}–${clock(obs.end)}`) : "—";
      const revBadge = obs.order === "reverse"
        ? `<span class="pill amber">${esc(t("rw.reverseBadge"))}</span>`
        : "";
      const isDarkroom = obs.evidenceRole === "physical_visual_aid" || obs.evidenceRole === "neural_visual_aid" || Boolean(obs.darkroomMethod);
      const drKey = (obs.evidenceRole === "neural_visual_aid" || String(obs.darkroomMethod || "").includes("neural"))
        ? "rw.enhancedNeural"
        : "rw.enhancedPhys";
      const drBadge = isDarkroom ? `<span class="pill">${esc(t(drKey))}</span>` : "";
      return `<div class="rw-obs-row"><span class="mono rw-obs-time">${esc(span)}</span>
        <span class="rw-mode">${esc(obs.kind)}</span>${revBadge}${drBadge}
        <span class="hint">${obs.frames} ${esc(t("rw.frame"))}</span>
        <span class="rw-obs-text">${esc(obs.summary.slice(0, 260))}</span>
        ${obs.start != null ? `<button class="btn sm" data-seek="${obs.start}">${esc(t("rw.seek"))}</button>` : ""}</div>`;
    }).join("");
    const bookmarks = deep ? deepBookmarks() : [];
    const bmStrip = bookmarks.length
      ? `<div class="rw-obs-list"><div class="rw-obs-head"><b>${esc(t("rw.bookmarks"))}</b><span class="hint">${bookmarks.length}</span></div>
        ${bookmarks.map((bm) => `<div class="rw-obs-row"><span class="mono rw-obs-time">${esc(clock(bm.t_start))}–${esc(clock(bm.t_end))}</span>
          <span class="pill ${bm.status === "resolved" ? "green" : "amber"}">${esc(t(bm.status === "resolved" ? "rw.bookmarkResolved" : "rw.bookmarkOpen"))}</span>
          <span class="rw-obs-text">${esc(bm.note || bm.bookmark_id)}</span>
          <button class="btn sm" data-seek="${Number(bm.t_start) || 0}">${esc(t("rw.seek"))}</button></div>`).join("")}</div>`
      : "";
    const videoSrc = (previewHudVideo && state.hudVideoUrl)
      ? state.hudVideoUrl
      : `/api/videos/${encodeURIComponent(videoId)}/stream`;
    return `<section class="rw-section"><div class="rw-section-head"><b>${esc(t("rw.video"))}</b><span class="hint mono">${esc(videoId)}</span></div>
      <div class="rw-video-wrap" style="position:relative;overflow:hidden;">
        <video class="rw-video" controls preload="metadata" src="${esc(videoSrc)}"></video>
        <div class="rw-hud-boxlayer" id="rwHudBoxLayer" style="position:absolute;left:0;top:0;width:100%;height:100%;pointer-events:none;z-index:2;overflow:hidden;" hidden>
          <svg class="rw-hud-boxes" id="rwHudSvg" viewBox="0 0 1 1" preserveAspectRatio="none" style="position:absolute;inset:0;width:100%;height:100%;display:block;"></svg>
          <div class="rw-hud-tags" id="rwHudTags" style="position:absolute;inset:0;pointer-events:none;"></div>
        </div>
        ${deep ? hudHtml() : ""}
      </div>
      <div class="rw-hud-toolbar">
        <span class="hint" id="rwHudStatusNote">${esc(hudStatusNote())}</span>
        <div class="rw-hud-toolbar-actions">
          <button type="button" class="btn sm" data-toggle-rw-boxes>${esc(t(showHudBoxes ? "rw.hudBoxesHide" : "rw.hudBoxesShow"))}</button>
          <button type="button" class="btn sm" id="rwExportHudVideo">${esc(t("rw.hudExport"))}</button>
          ${state.hudVideoUrl ? `<button type="button" class="btn sm" data-toggle-preview-hud>${esc(t(previewHudVideo ? "rw.hudPreviewOriginal" : "rw.hudPreviewRendered"))}</button>
            <a class="btn sm" href="${esc(state.hudVideoUrl)}" download="hud_${esc(runId)}.mp4">${esc(t("rw.hudDownload"))}</a>` : ""}
        </div>
      </div>
      ${state.hudVideoError ? `<div class="rw-error">${esc(state.hudVideoError)}</div>` : ""}
      ${deep ? timelineHtml() : `<div class="rw-timeline" id="rwTimeline">${citations.map((c) => `<button class="rw-marker" style="left:0" data-time="${citeTime(c)}" data-video-time="${citeTime(c)}" title="${esc(clock(citeTime(c)))}"></button>`).join("")}</div>`}
      <div class="rw-gallery" id="rwKeyframesWrap">
        <div class="rw-section-head" style="margin-bottom:6px;"><b>${esc(t("rw.keyframes"))}</b><span class="hint">${resolvedGalleryFrames(videoId).length}</span></div>
        <div id="rwGalleryBody">${keyframeGalleryHtml(videoId)}</div>
      </div>
      ${deep ? bmStrip : ""}
      ${deep ? `<div class="rw-obs-list"><div class="rw-obs-head"><b>${esc(t("rw.obsDetail"))}</b><span class="hint">${observations.length}</span></div>
        ${obsList || `<div class="rw-empty">${esc(t("rw.obsNone"))}</div>`}</div>` : ""}</section>`;
  }

  function planHtml() {
    const nodes = state.plan?.nodes || [];
    const fallbackNode = nodes.length === 1 && nodes[0].node_id === "node_observe"
      && nodes[0].status === "pending";
    if ((!nodes.length || fallbackNode) && deepRounds().length) return roundsHtml();
    return `<section class="rw-section"><div class="rw-section-head"><b>${esc(t("rw.plan"))}</b><span class="hint mono">${esc(state.run?.plan_version || "")}</span></div>
      <div class="rw-graph">${nodes.map((node, index) => `<button class="rw-node ${selectedNode === node.node_id ? "on" : ""}" data-node="${esc(node.node_id)}">
        <span class="rw-node-index">${index + 1}</span><span><b>${esc(node.kind)}</b><small>${esc(node.capability_id || node.node_id)}</small></span>
        <span class="rw-node-status">${esc(node.status)}</span></button>`).join("")}</div>
      ${(state.plan?.task?.analysis_rules || []).map((rule) => `<div class="rw-rule"><b>${esc(rule.kind)}</b> · ${esc(rule.text)}<code>${esc(JSON.stringify(rule.parameters))}</code></div>`).join("")}</section>`;
  }

  function evidenceHtml() {
    const trace = deepTrace();
    const citations = deepCitations();
    const claims = trace?.claims || deepAnswer()?.claims || [];
    if (!citations.length) return `<div class="rw-empty">${esc(t("rw.noEvidence"))}</div>`;
    return `<section class="rw-section"><div class="rw-section-head"><b>${esc(t("rw.evidence"))}</b><span>${citations.length}</span></div>
      <div class="rw-table-wrap"><table class="rw-table"><thead><tr><th>${esc(t("rw.time"))}</th><th>${esc(t("rw.mode"))}</th><th>${esc(t("rw.source"))}</th><th></th></tr></thead>
      <tbody>${citations.map((c) => {
        const claim = claims.find((x) => (x.citation_ids || []).includes(c.citation_id));
        const mode = claim?.state === "unverified" ? "inferred" : "observed";
        return `<tr><td class="mono">${esc(clock(citeTime(c)))}</td><td><span class="rw-mode ${mode}">${esc(t(`rw.${mode}`))}</span></td>
          <td class="mono">${esc(c.observation_id)}</td><td><button class="btn sm" data-seek="${citeTime(c)}">${esc(t("rw.seek"))}</button></td></tr>`;
      }).join("")}</tbody></table></div></section>`;
  }

  function coverageHtml() {
    const coverage = deepCoverage();
    if (!coverage) return "";
    const ranges = coverage.scanned_ranges || (coverage.ranges || []);
    const gaps = coverage.unscanned_ranges || (coverage.gaps || []).map((gap) => ({ ...gap, mode: "unscanned" }));
    const rows = [...ranges, ...gaps];
    if (!rows.length) return "";
    const eligible = coverage.negation_eligible ?? coverage.sufficient;
    const modeLabel = (mode) => t(mode === "fine" ? "rw.hudFine"
      : mode === "index_only" || mode === "index" ? "rw.hudIndex" : "rw.hudGap");
    return `<section class="rw-section"><div class="rw-section-head"><b>${esc(t("rw.coverage"))}</b><span class="pill ${eligible ? "green" : "amber"}">${esc(t(eligible ? "rw.negationYes" : "rw.negationNo"))}</span></div>
      <div class="rw-coverage-list">${rows.map((r) => `<div class="rw-coverage-row"><span class="rw-coverage-dot ${r.mode === "index" ? "index_only" : esc(r.mode)}"></span><span class="mono">${esc(clock(r.start_s))}–${esc(clock(r.end_s))}</span><span>${esc(modeLabel(r.mode))}</span><span class="hint">${r.unique_frame_count || 0} ${esc(t("rw.frame"))}${r.effective_fps ? ` · ${Number(r.effective_fps).toFixed(2)} fps` : ""}</span></div>`).join("")}</div></section>`;
  }

  function overlaySvg(overlays) {
    if (!showOverlay || !Array.isArray(overlays) || !overlays.length) return "";
    const shapes = overlays.map((ov) => {
      const stroke = ov.mode === "observed" ? "#16a34a" : ov.mode === "inferred" ? "#d97706" : "#64748b";
      const label = `${textOf(ov.label)} (${ov.mode || "unknown"})`;
      const g = ov.geometry || {};
      const shape = g.shape || ov.kind || "";
      const coords = Array.isArray(g.coordinates) ? g.coordinates.map(Number) : [];
      if (shape === "bbox") {
        if (coords.length === 4) {
          const [x, y, w, h] = coords;
          return `<g><rect x="${x}" y="${y}" width="${Math.max(0.01, w)}" height="${Math.max(0.01, h)}" fill="none" stroke="${stroke}" stroke-width="0.008"/><text x="${x}" y="${Math.max(0.04, y - 0.01)}" fill="${stroke}" font-size="0.035">${esc(label)}</text></g>`;
        }
        if (Array.isArray(g.bbox) && g.bbox.length === 4) {
          const [x1, y1, x2, y2] = g.bbox.map(Number);
          return `<g><rect x="${x1}" y="${y1}" width="${Math.max(0.01, x2 - x1)}" height="${Math.max(0.01, y2 - y1)}" fill="none" stroke="${stroke}" stroke-width="0.008"/><text x="${x1}" y="${Math.max(0.04, y1 - 0.01)}" fill="${stroke}" font-size="0.035">${esc(label)}</text></g>`;
        }
      }
      if ((shape === "polygon" || shape === "polyline" || shape === "trajectory") && coords.length >= 4) {
        const pairs = [];
        for (let i = 0; i + 1 < coords.length; i += 2) pairs.push(`${coords[i]},${coords[i + 1]}`);
        const tag = shape === "polygon" ? "polygon" : "polyline";
        return `<g><${tag} points="${pairs.join(" ")}" fill="none" stroke="${stroke}" stroke-width="0.008"/><text x="${coords[0]}" y="${Math.max(0.04, coords[1] - 0.01)}" fill="${stroke}" font-size="0.035">${esc(label)}</text></g>`;
      }
      if (shape === "point" && coords.length >= 2) {
        return `<g><circle cx="${coords[0]}" cy="${coords[1]}" r="0.015" fill="${stroke}"/><text x="${coords[0]}" y="${Math.max(0.04, coords[1] - 0.02)}" fill="${stroke}" font-size="0.035">${esc(label)}</text></g>`;
      }
      return "";
    }).join("");
    return `<svg class="rw-overlay-svg" viewBox="0 0 1 1" preserveAspectRatio="none">${shapes}</svg>`;
  }

  function artifactDetailHtml(item) {
    const content = state.artifactDetails[item.artifact_id];
    if (!content) return "";
    if (item.kind === "data_table") {
      const cols = content.columns || [];
      const rows = content.rows || [];
      return `<div class="rw-artifact-detail">
        <div class="rw-section-head"><span class="mono">${esc(item.artifact_id)} · v${item.artifact_version}</span>
          <button class="btn sm" data-artifact-csv="${esc(item.artifact_id)}">${esc(t("rw.artifact.csv"))}</button></div>
        <div class="rw-table-wrap"><table class="rw-table"><thead><tr>${cols.map((c) => `<th>${esc(textOf(c.label) || c.key)}</th>`).join("")}</tr></thead>
        <tbody>${rows.map((r) => `<tr>${cols.map((c) => `<td class="mono">${esc(String(r[c.key] ?? ""))}</td>`).join("")}</tr>`).join("")}</tbody></table></div></div>`;
    }
    if (item.kind === "annotated_frame") {
      return `<div class="rw-artifact-detail">
        <div class="rw-section-head"><span class="mono">${esc(item.artifact_id)} · v${item.artifact_version}</span>
          <button class="btn sm" id="rwToggleOverlay">${esc(t(showOverlay ? "rw.artifact.raw" : "rw.artifact.overlay"))}</button></div>
        <div class="rw-frame-stage">
          <img src="${esc(content.source_frame_url || "")}" alt="${esc(t("rw.artifact.frame"))}" class="rw-frame-img">
          ${overlaySvg(content.overlays || [])}
        </div></div>`;
    }
    return "";
  }

  function artifactsHtml() {
    if (!state.artifacts.length) return "";
    const selected = state.artifacts.find((a) => a.artifact_id === selectedArtifactId) || state.artifacts[0];
    return `<section class="rw-section"><div class="rw-section-head"><b>${esc(t("rw.artifacts"))}</b><span>${state.artifacts.length}</span></div>
      <div class="rw-artifact-list">${state.artifacts.map((a) => `<div class="rw-artifact-item">
        <div><b>${esc(a.kind === "annotated_frame" ? t("rw.artifact.frame") : t("rw.artifact.table"))}</b> <span class="hint mono">(${esc(a.artifact_id)} · v${a.artifact_version})</span></div>
        <button class="btn sm" data-artifact-id="${esc(a.artifact_id)}" data-artifact-version="${a.artifact_version}">${esc(t("rw.artifact.preview"))}</button>
      </div>`).join("")}</div>
      ${selected ? artifactDetailHtml(selected) : ""}</section>`;
  }

  // 报告要引用"证据版本"（快照），纠正要引用"计划版本"；legacy/A0/A2 运行两者都没有，
  // 按钮若可点只会拿到 report_source_invalid / plan_changed（2026-11-01 用户实测）。
  const canReport = () => Number(state.run?.current_answer_version || 0) >= 1;
  const canCorrect = () => {
    const v = String(state.run?.plan_version || "");
    return !!v && v !== "legacy";
  };

  function answerHtml() {
    const answer = deepAnswer();
    const versions = state.plan?.answer_snapshots || [];
    const versionSelect = versions.length ? `<select id="rwVersion" aria-label="${esc(t("rw.version"))}">${versions.map((v) => `<option value="${v.answer_version}" ${v.answer_version === selectedVersion ? "selected" : ""}>v${v.answer_version}</option>`).join("")}</select>` : "";
    if (!answer) return `<section class="rw-section"><div class="rw-section-head"><b>${esc(t("rw.answer"))}</b></div><div class="rw-empty">${esc(t("rw.noAnswer"))}</div></section>`;
    const actions = isDeep()
      ? `<div class="rw-actions"><button class="btn sm primary" data-report-tab>${icon("report", { size: 13 })}${esc(t("rw.reportTab"))}</button></div>`
      : `<div class="rw-actions">
        <select id="rwTemplate" aria-label="${esc(t("rw.report"))}">
          <option value="general_investigation" ${reportTemplate === "general_investigation" ? "selected" : ""}>${esc(t("rw.template.general"))}</option>
          <option value="traffic_professional" ${reportTemplate === "traffic_professional" ? "selected" : ""}>${esc(t("rw.template.traffic"))}</option>
        </select>
        <button class="btn sm primary" id="rwReport" ${canReport() ? "" : "disabled"} title="${esc(canReport() ? "" : t("rw.reportBlocked"))}">${icon("report", { size: 13 })}${esc(t("rw.reportCreate"))}</button>
      </div>
      ${canReport() ? "" : `<div class="notice warn">${esc(t("rw.reportBlocked"))}</div>`}`;
    return `<section class="rw-section"><div class="rw-section-head"><b>${esc(t("rw.answer"))}</b>${versionSelect}</div>
      ${selectedVersion !== state.run.current_answer_version ? `<div class="notice warn">${esc(t("rw.historical"))}</div>` : ""}
      ${state.noticeText ? `<div class="notice ok">${esc(state.noticeText)}</div>` : ""}
      ${answerCard({ ...answer, type: "answer", level: answer.level || "A2" }, { compact: true })}
      ${actions}
      ${state.report ? `<div class="rw-report"><b>${esc(textOf(state.report.title))} · v${state.report.report_version}</b><p class="hint">${esc(t("rw.reportDone", { n: state.report.source_answer_version }))}</p>
        ${(state.report.statements || []).map((s) => `<div class="rw-report-statement"><span class="rw-mode ${s.mode}">${esc(s.mode)}</span>${esc(textOf(s.text))}</div>`).join("")}
        ${(state.report.limitations || []).map((x) => `<p class="hint">${esc(textOf(x))}</p>`).join("")}</div>` : ""}</section>`;
  }

  function reportHtml() {
    const answer = deepAnswer();
    const trace = deepTrace() || {};
    const interpretation = answer?.interpretation || {};
    const chain = interpretation.chain || trace.chain || [];
    const question = trace.question || state.plan?.task?.goal || "";
    const questionType = trace.question_type || state.run?.question_type || "";
    const status = evidenceStatus();
    const budget = answer?.reasoning?.budget || {};
    const cost = trace.cost || answer?.reasoning?.cost || {};
    const limits = [
      ...(answer?.limitations || []),
      ...(trace.degradations || []).map((item) => item?.code || item?.reason || ""),
    ].filter(Boolean);
    const uniqueLimits = [...new Set(limits)];
    const chainHtml = chain.map((node) => {
      const label = node.label_zh || node.label_en
        ? { zh: node.label_zh || node.label_en, en: node.label_en || node.label_zh }
        : (node.label || node.text || "");
      const kind = node.kind === "inferred" ? "inferred" : "observed";
      return `<div class="rw-chain-node"><span class="rw-mode ${kind}">${esc(t(`rw.${kind}`))}</span>
        <span class="mono">${esc(clock(node.t_s ?? node.time_s))}</span>
        <span>${esc(textOf(label))}</span></div>`;
    }).join("");
    const assessmentNote = textOf(answer?.assessment?.note || "");
    return `<section class="rw-section rw-report-doc">
      <div class="rw-section-head"><b>${esc(t("rw.reportTitle"))}</b><span class="pill ${status === "sufficient" ? "green" : "amber"}">${esc(t(`rw.evidence.${status}`))}</span></div>
      <div class="hint">${esc(t("rw.question"))}：${esc(textOf(question) || "—")} · ${esc(questionType || "—")} · ${trace.rounds?.length || 0} ${esc(t("rw.rounds"))}</div>
      <div class="rw-report-block"><h4>${esc(t("rw.answer"))}</h4><div class="rw-answer-text ans-conclusion">${formatAnswerMarkdown(cleanCoverageText(textOf(answer?.text || "")))}</div></div>
      ${assessmentNote ? `<div class="rw-report-block"><h4>${esc(t("rw.assessment"))}</h4><p class="hint">${esc(assessmentNote)}</p></div>` : ""}
      ${interpretation.time_s != null || interpretation.count_value != null ? `<div class="rw-report-block"><h4>${esc(t("rw.mode"))}</h4><p class="hint">
        ${interpretation.time_s != null ? `${esc(t("rw.time"))} ${esc(clock(interpretation.time_s))}` : ""}
        ${interpretation.count_value != null ? ` · ${esc(t("rw.count"))} ${esc(String(interpretation.count_value))}` : ""}
      </p></div>` : ""}
      ${chainHtml ? `<div class="rw-report-block"><h4>${esc(t("rw.chain"))}</h4><div class="rw-chain">${chainHtml}</div></div>` : ""}
      <div class="rw-report-block"><h4>${esc(t("rw.keyframes"))}</h4><div id="rwReportFrames">${keyframeGalleryHtml()}</div></div>
      <div class="rw-report-block"><h4>${esc(t("rw.coverage"))}</h4>${coverageHtml()}</div>
      ${deepRounds().length ? `<div class="rw-report-block"><h4>${esc(t("rw.rounds"))}</h4><div class="rw-rounds">${deepRoundRows()}</div></div>` : ""}
      <div class="rw-report-block"><h4>${esc(t("rw.evidence"))}</h4>${evidenceHtml()}</div>
      ${uniqueLimits.length ? `<div class="rw-report-block"><h4>${esc(t("rw.limitations"))}</h4>${uniqueLimits.map((item) => `<p class="hint">${esc(textOf(item))}</p>`).join("")}</div>` : ""}
      <div class="rw-report-block"><h4>${esc(t("rw.usage"))}</h4><p class="hint">
        ${esc(t("rw.budget"))}：${budget.rounds ?? "?"} 轮 / ${budget.max_frames ?? "?"} 帧 / ${budget.max_vision_calls ?? "?"} calls ·
        ${esc(t("rw.usage"))}：${cost.call_count || cost.calls || 0} calls / ${cost.vision_call_count || 0} vision /
        ${cost.input_tokens || 0}+${cost.output_tokens || 0} tokens
        ${cost.amount_status === "unavailable" ? ` · ${esc(t("rw.costUnknown"))}` : (cost.amount != null ? ` · ${esc(String(cost.amount))} ${esc(cost.currency || "")}` : "")}
      </p></div>
      <p class="hint">${esc(t("rw.reportLocalHint"))}</p>
    </section>`;
  }

  function activityHtml() {
    if (!state.events.length && deepRounds().length) {
      return roundsHtml();
    }
    const rows = [...state.events].reverse().slice(0, 18);
    return `<section class="rw-section"><div class="rw-section-head"><b>${esc(t("rw.activity"))}</b><span class="hint">#${state.run?.last_event_seq || 0}</span></div>
      <div class="rw-events">${rows.map((e) => {
        const evType = e.payload?.event_type || e.type;
        const evLabel = t(`rw.event.${evType}`) === `rw.event.${evType}` ? String(evType).replaceAll("_", " ") : t(`rw.event.${evType}`);
        return `<div class="rw-event"><span class="mono">${e.seq}</span><span>${esc(evLabel)}</span><small>${e.round_index ? `R${e.round_index}` : ""}</small></div>`;
      }).join("") || `<div class="rw-empty">${esc(t("rw.wait"))}</div>`}</div></section>`;
  }

  function render(currentTime = null) {
    if (!state.run) return;
    const cost = state.run.cost || {};
    const liveVideo = host.querySelector("video");
    const prevFeedback = host.querySelector("#rwFeedback")?.value || "";
    const prevCorrection = host.querySelector("#rwCorrection")?.value || "";
    const correctHidden = host.querySelector("#rwCorrectForm") ? host.querySelector("#rwCorrectForm").hidden : true;
    const ev = evidenceStatus();
    const degs = degradationCodes();
    const targetTime = currentTime != null && currentTime > 0
      ? currentTime
      : ((liveVideo && liveVideo.currentTime > 0) ? liveVideo.currentTime : lastSeekTime);
    host.innerHTML = `<div class="rw-head"><div><div class="rw-title">${icon("eye", { size: 16 })}${esc(t("rw.title"))}</div><div class="hint mono">${esc(runId)}</div></div>
      <button class="icon-btn" id="rwClose" title="${esc(t("rw.close"))}">${icon("x", { size: 15 })}</button></div>
      <div class="rw-status">${statusPill()}<span class="pill ${ev === "sufficient" ? "green" : ev === "contradicted" ? "red" : "amber"}">${esc(t(`rw.evidence.${ev}`))}</span><span class="hint">v${state.run.current_answer_version}</span>${degs.length ? `<span class="hint">${esc(t("rw.degradation"))}: ${esc(degs.join(", "))}</span>` : ""}</div>
      <div class="rw-tabs"><button data-tab="evidence" class="${activeTab === "evidence" ? "on" : ""}">${esc(t("rw.evidence"))}</button><button data-tab="activity" class="${activeTab === "activity" ? "on" : ""}">${esc(t("rw.activity"))}</button><button data-tab="report" class="${activeTab === "report" ? "on" : ""}">${esc(t("rw.reportTab"))}</button></div>
      <div class="rw-body">${videoHtml()}${planHtml()}${activeTab === "report" ? reportHtml() : activeTab === "evidence" ? evidenceHtml() + artifactsHtml() + coverageHtml() : activityHtml()}${activeTab === "report" ? "" : answerHtml()}
        <section class="rw-section"><div class="rw-section-head"><b>${esc(t("rw.cost"))}</b><span>${cost.call_count || 0} calls</span></div>
          <div class="hint">${cost.amount_status === "unavailable" ? `${esc(t("rw.unknown"))} · ${esc(t("rw.noCost"))}` : `${cost.amount} ${cost.currency}`}</div></section>
        <section class="rw-section rw-human"><button class="btn sm" id="rwCorrectToggle">${esc(t("rw.correct"))}</button>
          <div id="rwCorrectForm" ${correctHidden ? "hidden" : ""}><textarea id="rwCorrection" rows="3" placeholder="${esc(t("rw.correctPh"))}" ${canCorrect() ? "" : "disabled"}>${esc(prevCorrection)}</textarea><button class="btn sm primary" id="rwCorrectSubmit" ${canCorrect() ? "" : "disabled"} title="${esc(canCorrect() ? "" : t("rw.correctBlocked"))}">${esc(t("rw.correctSubmit"))}</button>${canCorrect() ? "" : `<div class="hint" style="margin-top:6px;">${esc(t("rw.correctBlocked"))}</div>`}</div>
          <p class="hint">${esc(t("rw.feedback"))}</p><textarea id="rwFeedback" rows="2" placeholder="${esc(t("rw.feedbackPh"))}">${esc(prevFeedback)}</textarea><button class="btn sm" id="rwFeedbackSubmit">${esc(state.feedbackRecorded ? t("rw.feedbackDone") : t("rw.feedbackSubmit"))}</button></section>
      </div><div class="rw-foot">${!TERMINAL.has(state.run.execution_status) && state.run.execution_status !== "cancelling" ? `<button class="btn sm" id="rwCancel">${esc(t("rw.cancel"))}</button>` : ""}<span class="hint">${esc(isDeep() ? t("rw.syncHint") : t("rw.wait"))}</span></div>`;
    const video = host.querySelector("video");
    if (video && targetTime > 0) {
      video.dataset.seekTime = String(targetTime);
      const apply = () => { try { video.currentTime = targetTime; } catch {} };
      apply();
      if (video.readyState < 1) {
        video.addEventListener("loadedmetadata", apply, { once: true });
        video.addEventListener("canplay", apply, { once: true });
      }
    }
    if (video) video.addEventListener("loadedmetadata", positionMarkers);
    if (video) {
      // 播放联动：HUD 顶部“此刻”条随播放头更新，并按真实视频绘制区对齐实时 BBOX 矢量框。
      const syncHudNow = () => {
        updateHudNow(video.currentTime);
        renderHudBoxes(video.currentTime);
      };
      video.addEventListener("timeupdate", syncHudNow);
      video.addEventListener("seeked", syncHudNow);
      video.addEventListener("loadedmetadata", syncHudNow);
      syncHudNow();
    }
    const vidForHud = resolveVideoId();
    if (vidForHud) ensureHudBoxes(vidForHud);
    bind();
  }

  function renderHudBoxes(currentTime) {
    const layer = host.querySelector("#rwHudBoxLayer");
    const svg = host.querySelector("#rwHudSvg");
    const tags = host.querySelector("#rwHudTags");
    const wrap = host.querySelector(".rw-video-wrap");
    const video = host.querySelector("video");
    if (!layer || !svg || !tags || !wrap || !video) return;
    if (!showHudBoxes || previewHudVideo) {
      layer.hidden = true;
      svg.innerHTML = "";
      tags.innerHTML = "";
      return;
    }
    const cw = wrap.clientWidth;
    const ch = wrap.clientHeight;
    const vw = video.videoWidth || cw;
    const vh = video.videoHeight || ch;
    if (cw > 0 && ch > 0 && vw > 0 && vh > 0) {
      const scale = Math.min(cw / vw, ch / vh);
      const rw = vw * scale;
      const rh = vh * scale;
      layer.style.left = `${(cw - rw) / 2}px`;
      layer.style.top = `${(ch - rh) / 2}px`;
      layer.style.width = `${rw}px`;
      layer.style.height = `${rh}px`;
    }
    const frames = activeHudData()?.frames || [];
    if (!frames.length) {
      layer.hidden = true;
      return;
    }
    const tCur = Number(currentTime) || 0;
    let best = null;
    let bestDiff = Infinity;
    for (const f of frames) {
      const d = Math.abs(Number(f.t_s) - tCur);
      if (d < bestDiff) { bestDiff = d; best = f; }
    }
    if (!best || bestDiff > 1.25 || !Array.isArray(best.boxes) || !best.boxes.length) {
      layer.hidden = true;
      svg.innerHTML = "";
      tags.innerHTML = "";
      if (tCur >= 0 && (!best || bestDiff > 2.5)) {
        maybeFetchNearbyHudBoxes(tCur);
      }
      return;
    }
    const rects = best.boxes.map((ov) => {
      const b = Array.isArray(ov?.bbox) ? ov.bbox.map(Number) : [];
      if (b.length !== 4 || b.some((n) => !Number.isFinite(n))) return "";
      const [x, y, w, h] = b;
      if (w <= 0 || h <= 0) return "";
      return `<rect x="${x}" y="${y}" width="${w}" height="${h}" fill="rgba(56,189,248,0.14)" stroke="#38BDF8" stroke-width="2.2" vector-effect="non-scaling-stroke"/>`;
    }).filter(Boolean).join("");
    const labels = nonOverlappingTags(best.boxes, 6).map((ov) => {
      const b = Array.isArray(ov?.bbox) ? ov.bbox.map(Number) : [];
      if (b.length !== 4 || b.some((n) => !Number.isFinite(n))) return "";
      const [x, y] = b;
      const below = y < 0.12;
      const lbl = ov?.track_id ? `#${ov.track_id} ${ov.label || "object"}` : (ov?.label || "object");
      const conf = Number(ov?.confidence || 0);
      return `<span class="rw-box-tag${below ? " below" : ""}" style="position:absolute;left:${(x * 100).toFixed(2)}%;top:${(y * 100).toFixed(2)}%">${esc(lbl)}${conf > 0 ? ` ${conf.toFixed(2)}` : ""}</span>`;
    }).filter(Boolean).join("");
    svg.innerHTML = rects;
    tags.innerHTML = labels;
    layer.hidden = !rects;
  }

  let nearbyCooldownAt = 0;
  let nearbyBusy = false;

  async function maybeFetchNearbyHudBoxes(tCur) {
    const videoId = resolveVideoId();
    const now = Date.now();
    if (!videoId || nearbyBusy || disposed || (now - nearbyCooldownAt) < 1600) return;
    if (activeHudData()?.detector_available === false) return;
    nearbyCooldownAt = now;
    nearbyBusy = true;
    try {
      const probeTimes = [Math.max(0, tCur), Math.max(0, tCur + 0.8), Math.max(0, tCur + 1.6)];
      const extra = await getVideoHudBoxes(videoId, { times: probeTimes, maxFrames: 4 });
      if (disposed || !extra || !Array.isArray(extra.frames)) return;
      const base = activeHudData() || {
        schema_version: "panoptes.hud_tracks@1",
        video_id: videoId,
        detector_available: extra.detector_available,
        method: extra.method,
        frames: [],
      };
      const byTime = new Map((base.frames || []).map((f) => [Number(f.t_s).toFixed(2), f]));
      for (const f of extra.frames) {
        if (f && f.t_s != null) byTime.set(Number(f.t_s).toFixed(2), f);
      }
      state.hudData = {
        ...base,
        detector_available: extra.detector_available ?? base.detector_available,
        method: extra.method || base.method,
        frames: [...byTime.values()].sort((a, b) => Number(a.t_s) - Number(b.t_s)),
      };
      const liveVid = host.querySelector("video");
      if (liveVid) renderHudBoxes(liveVid.currentTime || 0);
    } catch {
      // ignore transient probe errors
    } finally {
      nearbyBusy = false;
    }
  }

  async function ensureHudBoxes(videoId) {
    const existing = activeHudData();
    const hasFrames = existing && Array.isArray(existing.frames) && existing.frames.length > 0;
    if (hasFrames || state.hudLoading || state.hudFetchedFor === videoId || disposed) return;
    state.hudFetchedFor = videoId;
    state.hudLoading = true;
    const noteEl = host.querySelector("#rwHudStatusNote");
    if (noteEl) noteEl.textContent = hudStatusNote();
    try {
      const liveVid = host.querySelector("video");
      const galleryTimes = resolvedGalleryFrames(videoId).map((f) => Number(f.t_s)).filter(Number.isFinite);
      const rawTimes = [
        Number(liveVid?.currentTime || lastSeekTime || 0),
        ...galleryTimes,
        ...deepCitations().map((c) => citeTime(c)).filter(Number.isFinite),
        ...deepObservations().flatMap((o) => [o.start, o.end]).filter(Number.isFinite),
      ];
      const uniqueTimes = [];
      for (const ts of rawTimes) {
        if (!uniqueTimes.some((prev) => Math.abs(prev - ts) < 0.5)) uniqueTimes.push(ts);
        if (uniqueTimes.length >= 16) break;
      }
      const data = await getVideoHudBoxes(videoId, { times: uniqueTimes, maxFrames: 16 });
      if (disposed) return;
      state.hudData = data;
    } catch {
      if (disposed) return;
    } finally {
      state.hudLoading = false;
    }
    const statusNode = host.querySelector("#rwHudStatusNote");
    if (statusNode) statusNode.textContent = hudStatusNote();
    const galleryBody = host.querySelector("#rwGalleryBody");
    if (galleryBody) {
      galleryBody.innerHTML = keyframeGalleryHtml(videoId);
      galleryBody.querySelectorAll("[data-seek]").forEach((btn) => { btn.onclick = () => seek(btn.dataset.seek); });
    }
    const countNode = host.querySelector("#rwKeyframesWrap .rw-section-head .hint");
    if (countNode) countNode.textContent = String(resolvedGalleryFrames(videoId).length);
    const rptFrames = host.querySelector("#rwReportFrames");
    if (rptFrames) {
      rptFrames.innerHTML = keyframeGalleryHtml(videoId);
      rptFrames.querySelectorAll("[data-seek]").forEach((btn) => { btn.onclick = () => seek(btn.dataset.seek); });
    }
    const liveVid = host.querySelector("video");
    if (liveVid) renderHudBoxes(liveVid.currentTime || 0);
  }

  function updateHudNow(currentTime) {
    const tText = `t=${(Number(currentTime) || 0).toFixed(1)}s`;
    const metaNode = host.querySelector("#rwHudMeta");
    if (metaNode) {
      metaNode.textContent = metaNode.dataset.base
        ? `${tText} · ${metaNode.dataset.base}` : tText;
    }
    // 播放头（时间轴内）
    const video = host.querySelector("video");
    const duration = Number(video?.duration || 0);
    const head = host.querySelector("[data-tl-head]");
    if (head && duration > 0) {
      head.style.left = `${Math.max(0, Math.min(100, (Number(currentTime) || 0) / duration * 100))}%`;
      head.hidden = false;
      positionMarkers();
    }
    // 左下角面板第二行：单行省略的当前观察摘要（长文留在下方观察明细里，不挡画面）
    const node = host.querySelector("#rwHudNow");
    const observations = deepObservations().filter((obs) => obs.start != null && obs.end != null);
    if (node) {
      const tol = 1.0;  // 播放头落在观察区间内（±1s 容差，与风险判定的时间口径一致）
      const hit = observations.find((obs) =>
        currentTime >= obs.start - tol && currentTime <= obs.end + tol);
      if (!hit) {
        node.textContent = observations.length ? t("rw.obsNoneNow") : "";
        node.title = "";
      } else {
        const span = hit.start === hit.end ? clock(hit.start) : `${clock(hit.start)}–${clock(hit.end)}`;
        node.textContent = `观察 ${span} · ${hit.summary}`;
        node.title = hit.summary;
      }
    }
    host.querySelectorAll(".rw-tl-obsband").forEach((band) => {
      const hit = observations.find((obs) =>
        currentTime >= obs.start - 1.0 && currentTime <= obs.end + 1.0);
      band.classList.toggle("on", !!hit && band.dataset.obs === hit.observation_id);
    });
  }

  function positionMarkers() {
    const video = host.querySelector("video");
    const duration = Number(video?.duration || 0);
    if (!duration) return;
    const pct = (value) => `${Math.max(0, Math.min(100, (Number(value) || 0) / duration * 100))}%`;
    host.querySelectorAll(".rw-marker").forEach((marker) => {
      marker.style.left = pct(marker.dataset.videoTime);
    });
    // 条带与引用刻度统一按视频时长定位（渲染时按覆盖口径的百分比只是兜底）
    host.querySelectorAll(".rw-tl-band, .rw-tl-obsband").forEach((band) => {
      const start = Number(band.dataset.start) || 0;
      const end = Math.max(start, Number(band.dataset.end) || 0);
      band.style.left = pct(start);
      band.style.width = `max(0.3%, ${Math.max(0, end - start) / duration * 100}%)`;
    });
  }

  function seek(seconds) {
    const switchedTab = activeTab !== "evidence";
    activeTab = "evidence";
    const target = Math.max(0, Number(seconds) || 0);
    lastSeekTime = target;
    if (switchedTab) render(target);
    const video = host.querySelector("video");
    if (video) {
      video.dataset.seekTime = String(target);
      const apply = () => {
        try { video.currentTime = target; } catch {}
        renderHudBoxes(target);
      };
      apply();
      if (video.readyState < 1) {
        video.addEventListener("loadedmetadata", apply, { once: true });
        video.addEventListener("canplay", apply, { once: true });
      }
      video.focus();
    }
  }

  async function action(button, fn) {
    button.disabled = true;
    try { await fn(); } catch (error) { host.querySelector(".rw-foot")?.insertAdjacentHTML("beforeend", `<span class="rw-error">${esc(error.message || String(error))}</span>`); }
    finally { button.disabled = false; }
  }

  function bind() {
    host.querySelector("#rwClose").onclick = onClose;
    host.querySelectorAll("[data-seek]").forEach((button) => { button.onclick = () => seek(button.dataset.seek); });
    host.querySelectorAll("[data-tab]").forEach((button) => { button.onclick = () => { activeTab = button.dataset.tab; render(); }; });
    host.querySelectorAll("[data-report-tab]").forEach((button) => {
      button.onclick = () => { activeTab = "report"; render(); };
    });
    host.querySelectorAll("[data-node]").forEach((button) => {
      button.onclick = () => { selectedNode = button.dataset.node; if (selectedNode.includes("observe")) seek(viewTrace()?.citations?.[0]?.time_s || 0); render(host.querySelector("video")?.currentTime || 0); };
    });
    const version = host.querySelector("#rwVersion");
    if (version) version.onchange = () => { selectedVersion = Number(version.value); state.report = null; refresh(); };
    const tpl = host.querySelector("#rwTemplate");
    if (tpl) tpl.onchange = () => { reportTemplate = tpl.value; };
    host.querySelectorAll("[data-artifact-id]").forEach((button) => {
      button.onclick = () => action(button, async () => {
        const id = button.dataset.artifactId;
        const ver = button.dataset.artifactVersion || "";
        selectedArtifactId = id;
        if (!state.artifactDetails[id]) {
          state.artifactDetails[id] = await getReasoningArtifactContent(id, ver);
        }
        render(host.querySelector("video")?.currentTime || 0);
      });
    });
    host.querySelectorAll("[data-artifact-csv]").forEach((button) => {
      button.onclick = () => {
        const id = button.dataset.artifactCsv;
        const content = state.artifactDetails[id];
        if (!content) return;
        const cols = content.columns || [];
        const lines = [
          cols.map((c) => JSON.stringify(textOf(c.label) || c.key)).join(","),
          ...(content.rows || []).map((r) => cols.map((c) => JSON.stringify(r[c.key] ?? "")).join(",")),
        ];
        const blob = new Blob(["\ufeff" + lines.join("\n")], { type: "text/csv;charset=utf-8" });
        const a = document.createElement("a");
        a.href = URL.createObjectURL(blob);
        a.download = `${id}.csv`;
        a.click();
        URL.revokeObjectURL(a.href);
      };
    });
    const toggleOv = host.querySelector("#rwToggleOverlay");
    if (toggleOv) toggleOv.onclick = () => { showOverlay = !showOverlay; render(host.querySelector("video")?.currentTime || 0); };
    host.querySelectorAll("[data-toggle-rw-boxes]").forEach((btn) => {
      btn.onclick = () => {
        showHudBoxes = !showHudBoxes;
        const vid = host.querySelector("video");
        render(vid?.currentTime || 0);
      };
    });
    const exportHud = host.querySelector("#rwExportHudVideo");
    if (exportHud) exportHud.onclick = () => action(exportHud, async () => {
      state.hudVideoError = "";
      exportHud.textContent = t("rw.hudExporting");
      const videoId = resolveVideoId();
      try {
        const res = await renderAgentRunHudVideo(runId, videoId ? { video_id: videoId } : {});
        if (res?.ok && res?.hud_video_url) {
          state.hudVideoUrl = res.hud_video_url;
          previewHudVideo = true;
          render(host.querySelector("video")?.currentTime || 0);
        } else {
          state.hudVideoError = textOf(res?.message || res?.reason || "HUD render failed");
          render(host.querySelector("video")?.currentTime || 0);
        }
      } catch (err) {
        state.hudVideoError = err?.message || String(err);
        render(host.querySelector("video")?.currentTime || 0);
      }
    });
    host.querySelectorAll("[data-toggle-preview-hud]").forEach((btn) => {
      btn.onclick = () => {
        previewHudVideo = !previewHudVideo;
        render(host.querySelector("video")?.currentTime || 0);
      };
    });
    const cancel = host.querySelector("#rwCancel");
    if (cancel) cancel.onclick = () => action(cancel, async () => { await cancelReasoningRun(runId); refresh(); });
    const correctToggle = host.querySelector("#rwCorrectToggle");
    if (correctToggle) {
      if (!canCorrect()) {
        correctToggle.disabled = true;
        correctToggle.title = t("rw.correctBlocked");
      } else {
        correctToggle.onclick = () => { const form = host.querySelector("#rwCorrectForm"); form.hidden = !form.hidden; };
      }
    }
    const correctBtn = host.querySelector("#rwCorrectSubmit");
    if (correctBtn) correctBtn.onclick = () => action(correctBtn, async () => {
      const text = host.querySelector("#rwCorrection").value.trim();
      if (!text) return;
      const result = await correctReasoningRun(runId, { expected_plan_version: state.run.plan_version,
        kind: "evidence", text, requested_action: "recheck" });
      host.querySelector("#rwCorrection").value = "";
      if (result.run?.run_id && result.run.run_id !== runId) {
        state.noticeText = t("rw.correctionDone");
        onUpdate?.(result.run);
        onOpenRun?.(result.run.run_id);
      } else {
        state.noticeText = t("rw.correctionActiveDone");
        connect();
        await refresh();
        onUpdate?.(result.run);
      }
    });
    const fbBtn = host.querySelector("#rwFeedbackSubmit");
    if (fbBtn) fbBtn.onclick = () => action(fbBtn, async () => {
      const text = host.querySelector("#rwFeedback").value.trim();
      if (!text) return;
      await sendReasoningFeedback(runId, { target_type: "run", target_id: runId, rating: null, text, allow_eval_use: true });
      state.feedbackRecorded = true;
      host.querySelector("#rwFeedback").value = "";
      fbBtn.textContent = t("rw.feedbackDone");
    });
    const report = host.querySelector("#rwReport");
    if (report) report.onclick = () => action(report, async () => {
      const result = await createReasoningReport(runId, { source_answer_version: selectedVersion, template_id: reportTemplate });
      state.report = result.report; render();
    });
  }

  const onWindowResize = () => {
    const vid = host.querySelector("video");
    if (vid && !disposed) renderHudBoxes(vid.currentTime || 0);
  };
  if (typeof window !== "undefined") window.addEventListener("resize", onWindowResize);
  host.classList.add("reason-workbench");
  connect();
  refresh();
  return {
    refresh,
    seek,
    destroy() {
      disposed = true;
      clearTimeout(eventTimer);
      if (typeof window !== "undefined") window.removeEventListener("resize", onWindowResize);
      source?.close();
      source = null;
      host.innerHTML = "";
    },
  };
}
