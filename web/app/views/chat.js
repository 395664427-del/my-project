/* ============================================================================
   S3 对话主控台 · 原型 prototypes/chat.html
   - 左栏会话（shell 渲染）、中央对话流、底部混合输入
   - 产出卡：管线足迹 / 事件结果 / 候选事件对比表 / 多轮追问
   - 任务进行中每 2s 静默刷新（只重绘对话流，不动输入框；用户上翻时不抢滚动）
   - 纪律：闲聊/平台问答由后端调用**用户选定的模型档案**回答；进度/事件/导出/处置
     仍是确定性事实，所有数字来自任务产物，前端不计算
   ========================================================================== */
import { t, LANG, registerDict } from "../i18n.js?v=20261028a";
import { autoSlot, mountPending, translateNeeded } from "../translate.js?v=20261121c";
import {
  req,
  Store,
  getConversation,
  agentChat,
  confirmAgentPlan,
  confirmAgentAction,
  answerMessage,
  uploadVideo,
  appendReport,
  listVideos,
  canWrite,
  CHAT_POLL_MS,
  getAgentRun,
  getReasoningTrace,
} from "../api.js?v=20261125a";
import { mountModelPicker, readPick } from "../model-picker.js?v=20261125b";
import { icon, esc, notice } from "../ui.js";
import {
  cardHtml,
  answerCard,
  formatAnswerMarkdown,
  pickI18n,
  sortTable,
  tableToCsv,
  downloadCsv,
} from "../cards.js?v=20261120a";
import { renderUISpec } from "../a2ui.js?v=20261120a";
import { reasoningTraceHtml, normalizeCoverage, mergedSeconds } from "../reasoning.js?v=20261118f";
import { mountComposerVideoChip } from "../video-poster.js?v=20261118f";
import { createReasoningWorkbench } from "../reasoning-workbench.js?v=20261119a";
import { createSessionWorkbench } from "../session.js?v=20261118a";
import { petTaskPref, createPetLoop, petGreetingKey, petAffinity, addPetAffinity, petTitleKey, petAffinityTask, setPetAffinityTask } from "../shell.js?v=20261124h";

registerDict({
  zh: {
    "chat.newTitle": "新对话",
    "chat.sub": "上传视频分析，或直接提问",
    "chat.ph": "描述分析需求，可拖入视频，或直接提问…",
    "chat.effort.label": "勘查投入度",
    "chat.effort.medium": "Medium · 快速",
    "chat.effort.high": "High · 深度",
    "chat.effort.max": "Max · 极致",
    "chat.effort.mediumHint": "快速轻度取证：聚焦主波峰，适合简短提问与初筛",
    "chat.effort.highHint": "默认深度取证：全片雷达 + 高密细看 + 局部放大核实",
    "chat.effort.maxHint": "极致全量勘查：更密抽帧、全波峰核查与多轮深度验证，耗时更长",
    "chat.mode.auto": "自动判档",
    "chat.mode.autoHint": "默认：Agent 按提示词、题型与视频索引状态决定快答还是多轮取证",
    "chat.mode.analysis": "视频分析",
    "chat.mode.deep": "深度推理",
    "chat.mode.analysisHint": "默认：抽帧观察，或按需走事件分析管线",
    "chat.mode.deepHint": "多轮取证，较慢；不替代事件分析/报告",
    "chat.mode.statistics": "交通流统计",
    "chat.mode.statisticsHint": "逐车台账+HUD 标注视频；确定性管线，零大模型调用",
    "chat.mode.monitoring": "区域监测",
    "chat.mode.monitoringHint": "敏感区域闯入事件时间线+列车裁决；固定机位，需区域定义",
    "chat.mode.superpod": "并行分析",
    "chat.mode.superpodHint": "片段粗扫 → 窗口细看；需要视频附件，运行详情在并行分析页",
    "chat.openSuperpod": "打开并行分析",
    "chat.mode.mismatch": "请求深度推理，本轮实际走 {mode}",
    "chat.mode.pipeline": "事件分析管线",
    "chat.upload": "上传视频",
    "chat.uploadShort": "添加视频",
    "chat.dropTitle": "松开以附加视频",
    "chat.dropSub": "任意常见视频格式 · 可一次拖入多路（最多 16 路）",
    "chat.execDetails": "执行与取证详情",
    "chat.pack": "场景包",
    "chat.model": "模型档案",
    "chat.model.default": "默认模型",
    "chat.model.hint": "选择本次对话使用的模型档案；只有已验证多模态的档案会出现在这里",
    "chat.model.none": "没有已验证多模态的模型档案；将使用服务端默认，画面观察可能降级。",
    "chat.model.system": "系统",
    "chat.sendHint": "Enter 发送 · Shift+Enter 换行",
    "chat.loadFailed": "会话加载失败",
    "chat.notFound": "会话不存在，或不属于当前账号。",
    "chat.onlyVideo": "当前引擎只处理视频文件；图片输入尚未接入。",
    "chat.needText": "写一句要检查什么，再发送。",
    "chat.merged": "已并入报告",
    "chat.mergeFailed": "并入报告失败",
    "chat.exportFailed": "导出失败",
    "chat.polling": "任务进行中：阶段条会自动更新，不需要刷新页面。",
    "chat.attach": "已附加视频",
    "chat.video.current": "当前视频",
    "chat.video.play": "点击播放视频",
    "chat.video.close": "关闭视频",
    "chat.video.hint": "沿用本会话已发送的视频；可切换，不必重复上传",
    "chat.video.unknown": "视频 {id}",
    "chat.uploading": "上传中 {pct}%",
    "chat.dispDone": "已登记",
    "chat.askNoEvent": "该任务还没有可处置的事件（或事件不唯一）。打开 AR 工作台选择具体事件。",
    "chat.noMessages": "这个会话还没有消息。",
    "chat.offline": "当前未连接平台后端（{mode}），发送不会创建任务。",
    "chat.cardsSource": "产出卡数据来自任务产物与平台记录，界面不计算。",
    "chat.goingHistory": "打开历史记录选择已有视频",
    "chat.thinking": "正在思考…",
    "chat.generatedBy": "耗时 {s}s · {tok} tok",
    "chat.reactMeta": "已完成 {n} 步工具取证 · 耗时 {s}s · {tok} tok",
    "usage.turns": "{n} 轮",
    "usage.steps": "{n} 步取证",
    "usage.title": "本会话模型用量（只统计真实模型轮次，确定性回答不计）",
    "usage.input": "输入",
    "usage.output": "输出",
    "usage.calls": "模型轮次",
    "usage.total": "合计",
    "pet.task.queued": "已受理，排队等待调度",
    "pet.task.running": "正在全片勘查…",
    "pet.task.runningSteps": "正在局部核实 · 第 {n} 步",
    "pet.task.done": "分析完成",
    "pet.task.doneSteps": "分析完成 · {n} 步取证 · {s}s",
    "pet.task.partial": "有步骤未复核，请看结论局限",
    "pet.task.failed": "这轮没跑成，可以重试",
    "pet.task.queued2": "踮脚等轮到我～",
    "pet.task.running2": "正在逐帧核对，别走开",
    "pet.quip.many": "翻了 {n} 个窗口，眼睛都看花啦",
    "pet.quip.fast": "速战速决，收工！",
    "pet.quip.done1": "这轮帧帧都过了一遍～",
    "pet.quip.done2": "证据都留在记录里，随时可查",
    "pet.quip.done3": "百目出品，帧帧有据",
    "pet.hint.followup": "要细看哪一段，直接说秒数或丢张截图",
    "pet.hint.review": "未复核步骤请看结论局限",
    "pet.hint.retry": "调整后可以再跑一轮",
    "pet.sleep": "打盹中…点我一下就醒",
    "pet.task.avatarTitle": "查看推理工作台",
    "pet.task.close": "收起播报",
    "pet.pat": "摸头～",
    "pet.cheer": "真棒！",
    "pet.tickle": "哈哈，肚子痒～",
    "pet.outfit.road": "道路勘查",
    "pet.outfit.rail": "铁路值守",
    "pet.outfit.indoor": "室内巡查",
    "pet.outfit.stats": "流量统计",
    "pet.outfit.watch": "区域监测",
    "pet.party.dance": "跳一段！",
    "pet.party.sing": "哼一段小曲～",
    "pet.party.joke": "说段相声逗逗你",
    "pet.party.cheer": "干得漂亮！",
    "pet.party.wave": "你好呀！",
    "chat.trace": "Agent 轨迹 · {n} 步",
    "chat.chain.route": "路由判定",
    "chat.chain.plan": "本轮取证计划",
    "chat.chain.confirm": "需确认",
    "chat.chain.budget": "取证预算",
    "chat.chain.evidence": "实际取证",
    "chat.chain.answer": "回答",
    "chat.chain.estCalls": "≈{n} 次调用（预估）",
    "chat.chain.frames": "{n} 帧",
    "chat.chain.citeCount": "引用 {n} 条",
    "chat.fallback": "ReAct 不可用，已回退单次回答：{reason}",
    "chat.taskbar.label": "当前任务",
    "chat.taskbar.videoAnalysis": "视频分析",
    "chat.taskbar.reasoning": "深度推理",
    "chat.taskbar.workbench": "打开工作台",
    "chat.taskbar.report": "查看报告",
    "chat.taskbar.running": "分析中",
    "chat.taskbar.queued": "排队中",
    "chat.taskbar.cancelling": "取消中",
    "chat.taskbar.degraded": "降级完成",
    "chat.taskbar.cancelled": "已取消",
    "chat.taskbar.done": "已完成",
    "chat.taskbar.failed": "失败",
    "chat.openReasoning": "推理工作台",
    "chat.openDossier": "案卷工作台",
    "chat.dossierTitle": "调查会话案卷 · Session Dossier",
    "chat.dossierClose": "收起工作台",
    "chat.dossierBadge": "取证进展 · 已完成 {rev} 步",
    "chat.arHud": "AR HUD",
    "chat.arHudNoRun": "还没有可显示 AR HUD 的深度推理运行。",
    "chat.planConfirmed": "计划已确认，任务 {task} 已提交。",
    "chat.planUnavailable": "计划已确认，但当前没有可执行的任务：{reason}",
    "chat.planConfirmFailed": "确认失败：{reason}",
    "chat.planDone": "计划已执行完成",
    "chat.planRunning": "计划执行中",
    "chat.planFailed": "计划执行失败",
    "chat.viewReport": "查看报告",
    "chat.thinking.liveTitle": "正在分析视频并收集证据…",
    "chat.thinking.completedTitle": "思考与取证过程",
    "chat.thinking.stepsCount": "{n} 步",
    "chat.thinking.elapsed": "已用 {s}s",
    "chat.thinking.uploadingStage": "正在上传视频（{pct}%）",
    "chat.thinking.dispatchStage": "正在调度 Agent 与视觉工具…",
    "chat.thinking.doneStatus": "已完成",
    // 055 US1（T013/T014）/062：多视频附件（≤16 路）与逐源覆盖/未提交声明
    "chat.attachLimit": "最多附加 {max} 路视频，其余 {n} 个已忽略",
    "chat.attachRemove": "移除附件",
    "chat.attachCount": "{n} 路视频",
    "chat.uploadingMulti": "上传中 {i}/{n} · {pct}%",
    "chat.uploadResume": "检测到未完成的上传，从已传分片续传：{name}",
    "chat.thinking.uploadingStageMulti": "正在上传视频 {i}/{n}（{pct}%）",
    "chat.uploadFailedFile": "「{name}」上传失败：{reason}",
    "chat.unsubmittedTitle": "以下视频未提交勘查（计入未看覆盖）：",
    "chat.unsubmittedDecl": "因并发/预算上限未提交，计入未看覆盖",
    "chat.sourceCoverageTitle": "逐源覆盖",
    "chat.region.fused": "融合事件 {n}",
    "chat.region.corroboration": "独立佐证 {n}",
    "chat.region.gaps": "区域缺口 {n}",
    "chat.cov.measured": "测量",
    "chat.cov.sampled": "抽样",
    "chat.cov.failed": "取证失败",
    "chat.srcStatus.pending": "待执行",
    "chat.srcStatus.running": "勘查中",
    "chat.srcStatus.completed": "已完成",
    "chat.srcStatus.partial": "部分完成",
    "chat.srcStatus.failed": "失败",
    "chat.srcStatus.cancelled": "已取消",
  },
  en: {
    "chat.newTitle": "New conversation",
    "chat.sub": "Upload a video to analyze, or just ask",
    "chat.ph": "Describe the request, drag in a video, or just ask…",
    "chat.effort.label": "Investigation effort",
    "chat.effort.medium": "Medium · Fast",
    "chat.effort.high": "High · Thorough",
    "chat.effort.max": "Max · Exhaustive",
    "chat.effort.mediumHint": "Fast lightweight pass: focuses on primary peaks for quick triage",
    "chat.effort.highHint": "Default thorough pass: full-clip radar + dense inspection + ROI zoom",
    "chat.effort.maxHint":
      "Exhaustive deep pass: denser sampling, all-peak verification and deeper review (longer)",
    "chat.mode.auto": "Auto",
    "chat.mode.autoHint":
      "Default: the agent decides between a fast answer and multi-round evidence from your prompt, question type and the video's index status",
    "chat.mode.analysis": "Video analysis",
    "chat.mode.deep": "Deep reasoning",
    "chat.mode.analysisHint": "Default: frame sampling, or the event analysis pipeline",
    "chat.mode.deepHint": "Multi-round evidence, slower; not a substitute for event analysis/reports",
    "chat.mode.statistics": "Traffic flow stats",
    "chat.mode.statisticsHint": "Per-vehicle ledger + HUD video; deterministic, zero LLM calls",
    "chat.mode.monitoring": "Zone monitoring",
    "chat.mode.monitoringHint": "Intrusion timeline + train adjudication; fixed camera, zone required",
    "chat.mode.superpod": "Parallel analysis",
    "chat.mode.superpodHint":
      "Segment scan → window review; needs a video attachment; run details live on the parallel-analysis page",
    "chat.openSuperpod": "Open parallel analysis",
    "chat.mode.mismatch": "Deep reasoning requested; this turn ran {mode}",
    "chat.mode.pipeline": "Event analysis pipeline",
    "chat.upload": "Upload video",
    "chat.uploadShort": "Attach video",
    "chat.dropTitle": "Drop video to attach",
    "chat.dropSub": "Any common video format · drop multiple videos at once (up to 16)",
    "chat.execDetails": "Execution details",
    "chat.pack": "Pack",
    "chat.model": "Model profile",
    "chat.model.default": "Default model",
    "chat.model.hint":
      "Choose the model profile for this conversation; only profiles with a passing multimodal test are listed",
    "chat.model.none":
      "No model profile has passed the multimodal test; the server default is used and frame observation may degrade.",
    "chat.model.system": "System",
    "chat.sendHint": "Enter to send · Shift+Enter for a new line",
    "chat.loadFailed": "Failed to load the conversation",
    "chat.notFound": "The conversation does not exist or belongs to another account.",
    "chat.onlyVideo": "The engine accepts video only; image input is not integrated yet.",
    "chat.needText": "Describe what to check before sending.",
    "chat.merged": "Merged into report",
    "chat.mergeFailed": "Failed to merge into report",
    "chat.exportFailed": "Export failed",
    "chat.polling": "Task running: the stage bar updates automatically; no refresh needed.",
    "chat.attach": "Video attached",
    "chat.video.current": "Current video",
    "chat.video.play": "Play video",
    "chat.video.close": "Close video",
    "chat.video.hint": "Reuse a video already sent in this conversation; switch without re-uploading",
    "chat.video.unknown": "Video {id}",
    "chat.uploading": "Uploading {pct}%",
    "chat.dispDone": "Recorded",
    "chat.askNoEvent": "No single event to dispose. Open the AR workbench and pick one.",
    "chat.noMessages": "No messages yet in this conversation.",
    "chat.offline": "The platform backend is not connected ({mode}); sending will not create a task.",
    "chat.cardsSource": "Cards come from task artifacts and platform records; the UI does not compute.",
    "chat.goingHistory": "Open history to pick an existing video",
    "chat.thinking": "Thinking…",
    "chat.generatedBy": "{s}s · {tok} tok",
    "chat.reactMeta": "{n} evidence step(s) · {s}s · {tok} tok",
    "usage.turns": "{n} turn(s)",
    "usage.steps": "{n} evidence step(s)",
    "usage.title": "Session model usage (real model turns only; deterministic answers excluded)",
    "usage.input": "Input",
    "usage.output": "Output",
    "usage.calls": "Model turns",
    "usage.total": "Total",
    "pet.task.queued": "Accepted, waiting in queue",
    "pet.task.running": "Scanning the video…",
    "pet.task.runningSteps": "Verifying details · step {n}",
    "pet.task.done": "Analysis complete",
    "pet.task.doneSteps": "Done · {n} evidence steps · {s}s",
    "pet.task.partial": "Some steps unreviewed; check the limitations",
    "pet.task.failed": "This run failed; you can retry",
    "pet.task.queued2": "Waiting my turn on tiptoe~",
    "pet.task.running2": "Checking frame by frame — hang tight",
    "pet.quip.many": "Checked {n} windows — eyes wide open",
    "pet.quip.fast": "Quick and clean, case closed!",
    "pet.quip.done1": "Every frame got a look this round~",
    "pet.quip.done2": "Evidence stays in the record, ready to check",
    "pet.quip.done3": "Panoptes checked every frame",
    "pet.hint.followup": "Want a closer look? Tell me the timestamp or drop a frame",
    "pet.hint.review": "Check the limitations for unreviewed steps",
    "pet.hint.retry": "Adjust and run another round",
    "pet.sleep": "Napping… tap me to wake up",
    "pet.task.avatarTitle": "Open reasoning workbench",
    "pet.task.close": "Hide update",
    "pet.pat": "Pat pat~",
    "pet.cheer": "Well done!",
    "pet.tickle": "Hehe, that tickles!",
    "pet.outfit.road": "Road duty",
    "pet.outfit.rail": "Rail watch",
    "pet.outfit.indoor": "Indoor patrol",
    "pet.outfit.stats": "Flow counting",
    "pet.outfit.watch": "Zone watch",
    "pet.party.dance": "Let's dance!",
    "pet.party.sing": "Humming a tune~",
    "pet.party.joke": "A standup joke for you",
    "pet.party.cheer": "Looking great!",
    "pet.party.wave": "Hi there!",
    "chat.trace": "Agent trace · {n} steps",
    "chat.chain.route": "Routing",
    "chat.chain.plan": "Evidence plan",
    "chat.chain.confirm": "needs confirmation",
    "chat.chain.budget": "Evidence budget",
    "chat.chain.evidence": "Evidence taken",
    "chat.chain.answer": "Answer",
    "chat.chain.estCalls": "≈{n} calls (est.)",
    "chat.chain.frames": "{n} frames",
    "chat.chain.citeCount": "{n} citations",
    "chat.fallback": "ReAct unavailable; fell back to a single completion: {reason}",
    "chat.taskbar.label": "Current task",
    "chat.taskbar.videoAnalysis": "Video analysis",
    "chat.taskbar.reasoning": "Deep reasoning",
    "chat.taskbar.workbench": "Open workbench",
    "chat.taskbar.report": "View report",
    "chat.taskbar.running": "Analyzing",
    "chat.taskbar.queued": "Queued",
    "chat.taskbar.cancelling": "Cancelling",
    "chat.taskbar.degraded": "Degraded",
    "chat.taskbar.cancelled": "Cancelled",
    "chat.taskbar.done": "Completed",
    "chat.taskbar.failed": "Failed",
    "chat.openReasoning": "Reasoning workbench",
    "chat.openDossier": "Session dossier",
    "chat.dossierTitle": "Investigation Session Dossier",
    "chat.dossierClose": "Collapse",
    "chat.dossierBadge": "Progress · {rev} step(s)",
    "chat.arHud": "AR HUD",
    "chat.arHudNoRun": "No deep-reasoning run is available for the AR HUD yet.",
    "chat.planConfirmed": "Plan confirmed; task {task} submitted.",
    "chat.planUnavailable": "Plan confirmed, but no task was created: {reason}",
    "chat.planConfirmFailed": "Confirmation failed: {reason}",
    "chat.planDone": "Plan executed",
    "chat.planRunning": "Plan running",
    "chat.planFailed": "Plan failed",
    "chat.viewReport": "View report",
    "chat.thinking.liveTitle": "Analyzing video & gathering evidence…",
    "chat.thinking.completedTitle": "Thinking & evidence process",
    "chat.thinking.stepsCount": "{n} steps",
    "chat.thinking.elapsed": "{s}s",
    "chat.thinking.uploadingStage": "Uploading video ({pct}%)",
    "chat.thinking.dispatchStage": "Dispatching agent & vision tools…",
    "chat.thinking.doneStatus": "Completed",
    // 055 US1 (T013/T014): multi-video attachments (≤8) and per-source coverage / unsubmitted declaration
    "chat.attachLimit": "At most {max} videos can be attached; {n} extra file(s) ignored",
    "chat.attachRemove": "Remove attachment",
    "chat.attachCount": "{n} videos",
    "chat.uploadingMulti": "Uploading {i}/{n} · {pct}%",
    "chat.uploadResume": "Resuming an unfinished upload from received chunks: {name}",
    "chat.thinking.uploadingStageMulti": "Uploading video {i}/{n} ({pct}%)",
    "chat.uploadFailedFile": "Upload failed for \"{name}\": {reason}",
    "chat.unsubmittedTitle": "These videos were not submitted (counted as unseen coverage):",
    "chat.unsubmittedDecl": "Not submitted due to concurrency/budget caps; counted as unseen coverage",
    "chat.sourceCoverageTitle": "Per-source coverage",
    "chat.region.fused": "{n} fused event(s)",
    "chat.region.corroboration": "{n} independent corroboration(s)",
    "chat.region.gaps": "{n} region gap(s)",
    "chat.cov.measured": "Measured",
    "chat.cov.sampled": "Sampled",
    "chat.cov.failed": "Failed",
    "chat.srcStatus.pending": "Pending",
    "chat.srcStatus.running": "Investigating",
    "chat.srcStatus.completed": "Completed",
    "chat.srcStatus.partial": "Partial",
    "chat.srcStatus.failed": "Failed",
    "chat.srcStatus.cancelled": "Cancelled",
  },
});

const DISPO = ["review", "false_positive", "reviewed"];

// 055 US1（FR-001/003）/062：单轮附加视频上限，与后端 MAX_CHILDREN=16 同口径；
// 超出部分在界面显式声明忽略，不静默丢弃。
const MAX_ATTACH_VIDEOS = 16;

function fmtBytes(n) {
  if (!n) return "";
  return n > 1024 * 1024 ? `${(n / 1024 / 1024).toFixed(1)} MB` : `${Math.max(1, Math.round(n / 1024))} KB`;
}
function fmtDur(s) {
  if (s == null) return "";
  const m = Math.floor(s / 60),
    sec = Math.floor(s % 60);
  return `${String(m).padStart(2, "0")}:${String(sec).padStart(2, "0")}`;
}

/**
 * 取回答正文并判断**是否缺当前界面语言**。
 * 服务端回答是 `{zh,en}` 双份；只有单侧（旧记录、降级路径、单语模型输出）时才需要翻译。
 */
function pickI18nAuto(payload, fallback = "") {
  const i = payload?.i18n;
  const want = LANG === "en" ? "en" : "zh";
  const other = LANG === "en" ? "zh" : "en";
  // 052 T1：后端单语回答会把原文同时写进 zh/en（同文双份），只查字段非空
  // 判不出"缺当前语言版"——必须检测实际语种（中文回答在英文界面要触发翻译）。
  if (i && typeof i === "object" && i[want]) {
    const text = String(i[want]);
    return { text, needsTranslation: translateNeeded(text) };
  }
  const text = String((i && (i[other] || i.zh || i.en)) || fallback || "");
  return { text, needsTranslation: !!text.trim() && translateNeeded(text) };
}

/** 052 T1：answer.text 是否已有"当前界面语言"的可用版本（非空且语种匹配）。 */
function currentLangTextOk(textObj) {
  if (!textObj || typeof textObj !== "object") return false;
  const want = String(textObj[LANG === "en" ? "en" : "zh"] || "");
  return !!want.trim() && !translateNeeded(want);
}

export async function view(ctx) {
  if (!ctx.convId) {
    location.href = "index.html";
    return;
  }
  const convId = ctx.convId;
  const live = canWrite();

  let conv = null;
  let messages = [];
  // 055 T013 / 062：附件由单 File 改为数组（≤MAX_ATTACH_VIDEOS=16 路）；N=1 时与旧单附件流程同构。
  let attachFiles = [];
  // 已上传但尚未随消息成功发送的 File→video id 缓存：发送失败重试时不重复上传；
  // 用户移除对应 chip 即放弃该 id（与旧单附件"移除即丢弃"语义一致）。
  const uploadedFileIds = new Map();
  // 049：纯 Agent Harness 单入口——移除旧 6 模式与场景包按钮，仅保留三档勘查投入度（默认 High）。
  const EFFORTS = ["medium", "high", "max"];
  const urlParams = new URLSearchParams(location.search);
  const urlEffort = String(urlParams.get("effort") || "").toLowerCase();
  const savedEffort = String(localStorage.getItem("panoptes.effort") || "").toLowerCase();
  let effortLevel = EFFORTS.includes(urlEffort)
    ? urlEffort
    : EFFORTS.includes(savedEffort)
      ? savedEffort
      : "high";
  let effortInitialized = Boolean(EFFORTS.includes(urlEffort));
  // 会话内已出现的视频：追问默认沿用，用户可在下拉里切换，不必重复上传。
  let conversationVideos = [];
  let activeVideoId = "";
  let lastVideoSig = "";
  const videoMeta = new Map();
  // 只有 Agent 一种入口：用户只选投入度与具体模型（DSH 式，列表来自网关实时 /models）。
  let modelPick = readPick();
  let profileId = (modelPick && modelPick.profile_id) || "";
  let modelId = (modelPick && modelPick.model) || "";
  let busy = false;
  let thinking = false;
  let optimisticStage = null;
  let timer = null;
  let elapsedTimer = null;
  let stick = true;
  let lastRunning = null;
  let lastSig = "";
  const tables = new Map();
  const asks = new Map();
  const merged = new Set();
  const openThinkKeys = new Set();
  const closedRunningThinkKeys = new Set();
  let seq = 0;
  let reasoningWorkbench = null;
  let sessionWorkbench = null;
  let activeReasoningRunId = "";
  let reasoningRestoreClosed = false;
  let petCollapsed = false;
  let petCombo = 0;
  let petComboTimer = null;
  let petParty = false;
  let petPartyTimers = [];
  let petLoop = null;
  let petLastActive = Date.now();
  let petSleeping = false;
  let lastQuipKey = "";
  let petSleepTimer = null;

  ctx.main.classList.add("chat-main");
  ctx.main.innerHTML = `
    <div class="welcome-drop-overlay" id="chatDropOverlay" aria-hidden="true">
      <div class="welcome-drop-box">
        ${icon("upload", { size: 26 })}
        <div class="t">${esc(t("chat.dropTitle"))}</div>
        <div class="s">${esc(t("chat.dropSub"))}</div>
      </div>
    </div>
    <div class="chat-taskbar" id="taskbar" hidden></div>
    <aside id="reasoningWorkbench" aria-label="${esc(t("rw.title"))}" hidden></aside>
    <div class="chat-flow" id="flow">
      <div class="chat-flow-inner" id="flowInner">
        <div class="empty-state"><div class="big-ic">${icon("chat", { size: 24 })}</div>
          <h3>${esc(t("common.loading"))}</h3></div>
      </div>
    </div>
    <div class="chat-pet" id="chatPet" hidden>
      <div class="chat-pet-bubble" id="petBubble" role="status">
        <div class="chat-pet-lines">
          <span class="chat-pet-text" id="petText"></span>
          <span class="chat-pet-hint" id="petHint" hidden></span>
          <span class="chat-pet-follow" id="petFollow" hidden></span>
        </div>
        <button type="button" class="chat-pet-close" id="petBubbleClose" title="${esc(t("pet.task.close"))}" aria-label="${esc(t("pet.task.close"))}">×</button>
      </div>
      <button type="button" class="chat-pet-avatar" id="petAvatar" title="${esc(t("pet.task.avatarTitle"))}" aria-label="${esc(t("pet.task.avatarTitle"))}">
        <img id="petImg" alt="">
        <span class="chat-pet-dot" id="petDot"></span>
        <span class="pet-outfit" id="petOutfit" hidden></span>
      </button>
    </div>
    <div class="chat-foot">
      <div class="chat-foot-inner">
        <div class="composer-box" id="composer">
          <div class="composer-top-meta" id="composerTopMeta">
            <div class="composer-chips" id="chips" style="display:none;"></div>
            <div id="videoContext" class="composer-video-ctx" style="display:none;">
              <span class="hint">${esc(t("chat.video.current"))}</span>
              <label class="chip" title="${esc(t("chat.video.hint"))}">
                ${icon("video", { size: 12 })}
                <select id="videoSelect" class="model-select" aria-label="${esc(t("chat.video.current"))}"></select>
              </label>
            </div>
          </div>
          <textarea class="composer-input" id="input" rows="1" placeholder="${esc(t("chat.ph"))}"></textarea>
          <div class="composer-row">
            <button type="button" class="attach-btn" id="pickVideo" title="${esc(t("chat.upload"))}">
              ${icon("upload", { size: 15 })}<span>${esc(t("chat.uploadShort"))}</span>
            </button>
            <input type="file" id="fileInput" accept="video/*,.mp4,.m4v,.mov,.mkv,.webm,.avi,.flv,.wmv,.asf,.mpg,.mpeg,.m2v,.ts,.m2ts,.mts,.3gp,.3g2,.ogv,.rm,.rmvb,.vob,.f4v,.divx" multiple class="sr-only">
            <div class="seg" id="effortSeg" role="group" aria-label="${esc(t("chat.effort.label"))}">
              <button type="button" data-effort="medium" title="${esc(t("chat.effort.mediumHint"))}">${esc(t("chat.effort.medium"))}</button>
              <button type="button" data-effort="high" class="on" title="${esc(t("chat.effort.highHint"))}">${esc(t("chat.effort.high"))}</button>
              <button type="button" data-effort="max" title="${esc(t("chat.effort.maxHint"))}">${esc(t("chat.effort.max"))}</button>
            </div>
            <div class="spacer"></div>
            <div class="chip model-picker" id="modelPicker" title="${esc(t("mp.title"))}"></div>
            <button type="button" class="send-btn round" id="send" title="${esc(t("common.send"))}">${icon("arrowUp", { size: 17 })}</button>
          </div>
          <div class="upload-progress" id="up" style="display:none;"><i style="width:0%"></i></div>
        </div>
        <div class="chat-foot-meta">
          <span class="hint" id="effortHint">${esc(t("chat.effort.highHint"))}</span>
          <span class="hint chat-send-hint">${esc(t("chat.sendHint"))}</span>
        </div>
        <div class="usage-bar" id="usageBar" hidden></div>
      </div>
    </div>`;

  const flow = ctx.main.querySelector("#flow");
  const inner = ctx.main.querySelector("#flowInner");
  const input = ctx.main.querySelector("#input");
  const chips = ctx.main.querySelector("#chips");
  const up = ctx.main.querySelector("#up");
  const upBar = up.querySelector("i");
  const fileInput = ctx.main.querySelector("#fileInput");
  const sendBtn = ctx.main.querySelector("#send");
  const effortSeg = ctx.main.querySelector("#effortSeg");
  const effortHint = ctx.main.querySelector("#effortHint");
  const videoContext = ctx.main.querySelector("#videoContext");
  const videoSelect = ctx.main.querySelector("#videoSelect");
  const reasoningHost = ctx.main.querySelector("#reasoningWorkbench");

  function closeReasoning() {
    reasoningRestoreClosed = true;
    reasoningWorkbench?.destroy();
    reasoningWorkbench = null;
    sessionWorkbench?.destroy();
    sessionWorkbench = null;
    activeReasoningRunId = "";
    reasoningHost.hidden = true;
    ctx.main.classList.remove("reason-open");
  }

  function openSessionDossier(sessionId, runId = "") {
    if (!sessionId) return;
    reasoningRestoreClosed = false;
    reasoningWorkbench?.destroy();
    reasoningWorkbench = null;
    sessionWorkbench?.destroy();
    sessionWorkbench = null;
    activeReasoningRunId = "";
    reasoningHost.hidden = false;
    ctx.main.classList.add("reason-open");
    reasoningHost.classList.add("reason-workbench");
    reasoningHost.innerHTML = `
      <div class="rw-head">
        <div class="rw-title">${icon("shield", { size: 15 })}<span>${esc(t("chat.dossierTitle"))}</span><span class="mono hint">${esc(sessionId.slice(0, 14))}</span></div>
        <button type="button" class="btn sm ghost" id="swCloseBtn">${esc(t("chat.dossierClose"))}</button>
      </div>
      <div class="rw-body" id="swMount"></div>`;
    reasoningHost.querySelector("#swCloseBtn")?.addEventListener("click", closeReasoning);
    const mountEl = reasoningHost.querySelector("#swMount");
    sessionWorkbench = createSessionWorkbench(mountEl, {
      sessionId,
      request: req,
      lang: LANG,
      traceLoader: async () => {
        if (!runId) return { items: [] };
        const res = await getReasoningTrace(runId).catch(() => null);
        return res?.trace || { items: [] };
      },
    });
    sessionWorkbench.load();
  }

  function openReasoning(runId, opts = {}) {
    if (!runId) return;
    sessionWorkbench?.destroy();
    sessionWorkbench = null;
    const seekTime = Math.max(0, Number(opts.seekTime) || 0);
    const assistantIndex = messages.findIndex(
      (m) =>
        m.role === "assistant" &&
        (m.payload?.run_id === runId || m.payload?.answer?.reasoning_trace?.run_id === runId),
    );
    const fallback = assistantIndex >= 0 ? messages[assistantIndex].payload : null;
    const priorUser =
      assistantIndex > 0
        ? [...messages.slice(0, assistantIndex)]
            .reverse()
            .find((m) => m.role === "user" && (m.payload?.attachments || []).some((a) => a.kind === "video"))
        : null;
    const runVideoId =
      opts.videoId ||
      priorUser?.payload?.attachments?.find((a) => a.kind === "video")?.video_id ||
      priorUser?.payload?.context_video_id ||
      fallback?.answer?.hud_tracks?.video_id ||
      fallback?.answer?.evidence_frames?.[0]?.video_id ||
      fallback?.answer?.citations?.[0]?.locator?.source_id ||
      activeVideoId ||
      "";
    reasoningRestoreClosed = false;
    if (activeReasoningRunId === runId && reasoningWorkbench) {
      if (seekTime > 0 && typeof reasoningWorkbench.seek === "function") {
        reasoningWorkbench.seek(seekTime);
      } else {
        reasoningWorkbench.refresh();
      }
      if (opts.focusHud) {
        requestAnimationFrame(() => {
          reasoningHost
            .querySelector(".rw-video-wrap")
            ?.scrollIntoView({ block: "start", behavior: "smooth" });
        });
      }
      return;
    }
    reasoningWorkbench?.destroy();
    activeReasoningRunId = runId;
    reasoningHost.hidden = false;
    ctx.main.classList.add("reason-open");
    reasoningWorkbench = createReasoningWorkbench(reasoningHost, {
      runId,
      fallback,
      videoId: runVideoId,
      focusHud: !!opts.focusHud,
      onClose: closeReasoning,
      onOpenRun: openReasoning,
      onUpdate: () => {
        load({ silent: true }).catch(() => {});
      },
      initialSeek: seekTime,
    });
  }

  function latestReasoningRunId() {
    for (const m of [...messages].reverse()) {
      const runId =
        m.payload?.run_id ||
        m.payload?.answer?.reasoning_trace?.run_id ||
        m.payload?.answer?.reasoning?.run_id;
      if (runId) return runId;
    }
    return "";
  }

  function videoLabel(videoId) {
    const meta = videoMeta.get(videoId);
    return meta?.name || t("chat.video.unknown", { id: videoId.slice(0, 8) });
  }

  function renderVideoContext() {
    if (!conversationVideos.length) {
      videoContext.style.display = "none";
      return;
    }
    videoContext.style.display = "flex";
    videoSelect.innerHTML = conversationVideos
      .map((video) => `<option value="${esc(video.id)}">${esc(videoLabel(video.id))}</option>`)
      .join("");
    if (!activeVideoId || !conversationVideos.some((video) => video.id === activeVideoId)) {
      activeVideoId = conversationVideos[0].id;
    }
    videoSelect.value = activeVideoId;
  }
  videoSelect.onchange = () => {
    activeVideoId = videoSelect.value;
  };

  async function refreshVideoContext(msgs) {
    const ids = [];
    for (const m of [...msgs].reverse()) {
      if (m.role !== "user") continue;
      for (const a of m.payload?.attachments || []) {
        if (a.kind === "video" && a.video_id && !ids.includes(a.video_id)) {
          ids.push(a.video_id);
        }
      }
    }
    if (ids.some((id) => !videoMeta.has(id))) {
      try {
        const all = await listVideos();
        for (const video of all) videoMeta.set(video.id, video);
      } catch {
        // 名称拿不到时用短 id 兜底；不影响选择与发送。
      }
    }
    const sig = ids.join("|");
    if (sig === lastVideoSig && conversationVideos.length === ids.length) return;
    lastVideoSig = sig;
    conversationVideos = ids.map((id) => ({ id, name: videoMeta.get(id)?.name || "" }));
    renderVideoContext();
  }

  function setEffortLevel(next, { persist = false } = {}) {
    const lvl = EFFORTS.includes(next) ? next : "high";
    effortLevel = lvl;
    if (persist) localStorage.setItem("panoptes.effort", lvl);
    effortSeg.querySelectorAll("button[data-effort]").forEach((btn) => {
      const on = btn.dataset.effort === lvl;
      btn.classList.toggle("on", on);
      btn.setAttribute("aria-pressed", on ? "true" : "false");
    });
    const hintKey = `chat.effort.${lvl}Hint`;
    effortHint.textContent = t(hintKey) === hintKey ? t("chat.effort.highHint") : t(hintKey);
  }
  effortSeg.addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-effort]");
    if (btn) {
      effortInitialized = true;
      setEffortLevel(btn.dataset.effort, { persist: true });
    }
  });
  setEffortLevel(effortLevel);

  flow.addEventListener("scroll", () => {
    stick = flow.scrollHeight - flow.scrollTop - flow.clientHeight < 90;
  });

  function autosize() {
    input.style.height = "auto";
    input.style.height = Math.min(180, input.scrollHeight) + "px";
  }
  input.addEventListener("input", autosize);

  function renderAttach() {
    chips.innerHTML = "";
    if (!attachFiles.length) {
      chips.style.display = "none";
      return;
    }
    chips.style.display = "flex";
    if (attachFiles.length > 1) {
      const count = document.createElement("span");
      count.className = "hint";
      count.style.alignSelf = "center";
      count.textContent = t("chat.attachCount", { n: attachFiles.length });
      chips.appendChild(count);
    }
    attachFiles.forEach((file) => {
      // 每路一个独立宿主：mountComposerVideoChip 会整体重写宿主 innerHTML，
      // 多附件不能共用一个宿主（会互相覆盖）。
      const wrap = document.createElement("div");
      chips.appendChild(wrap);
      const meta = [fmtDur(file.duration_s), fmtBytes(file.size)].filter(Boolean).join(" · ");
      mountComposerVideoChip(wrap, file, {
        metaText: meta,
        playTitle: t("chat.video.play"),
        removeTitle: t("chat.attachRemove"),
        closeLabel: t("chat.video.close"),
        videoIconHtml: icon("video", { size: 18 }),
        playIconHtml: icon("play", { size: 11 }),
        closeIconHtml: icon("x", { size: 16 }),
        esc,
        onRemove: () => {
          attachFiles = attachFiles.filter((f) => f !== file);
          uploadedFileIds.delete(file);
          if (fileInput) fileInput.value = "";
          renderAttach();
        },
      });
      // chip 模板自带固定 id=dropAttach；多附件时避免重复 id（事件已绑定，摘掉 id 不影响行为）。
      wrap.querySelector("#dropAttach")?.removeAttribute("id");
    });
  }

  function pickFiles(files) {
    const list = Array.from(files || []);
    if (!list.length) return;
    let rejected = 0;
    let overflow = 0;
    for (const file of list) {
      // 056 US1：任意视频容器受理——能否解码由服务端验证，不再前端扩展名白名单。
      if (/^image\//.test(file.type)) {
        rejected += 1;
        continue;
      }
      // 去重按 name+size（同一文件重复选择/拖入不叠加）。
      if (attachFiles.some((f) => f.name === file.name && f.size === file.size)) continue;
      if (attachFiles.length >= MAX_ATTACH_VIDEOS) {
        overflow += 1;
        continue;
      }
      attachFiles.push(file);
    }
    if (rejected) ctx.notice(esc(t("chat.onlyVideo")), "warn");
    if (overflow) {
      ctx.notice(esc(t("chat.attachLimit", { max: MAX_ATTACH_VIDEOS, n: overflow })), "warn");
    }
    renderAttach();
  }
  ctx.main.querySelector("#pickVideo").onclick = () => fileInput.click();
  fileInput.onchange = () => {
    pickFiles(fileInput.files);
    // 重置 value：移除后重新选择同一文件也能触发 change。
    fileInput.value = "";
  };
  let chatDragDepth = 0;
  ctx.main.addEventListener("dragenter", (e) => {
    e.preventDefault();
    chatDragDepth += 1;
    ctx.main.classList.add("is-dragging");
  });
  ctx.main.addEventListener("dragover", (e) => {
    e.preventDefault();
  });
  ctx.main.addEventListener("dragleave", (e) => {
    e.preventDefault();
    chatDragDepth = Math.max(0, chatDragDepth - 1);
    if (chatDragDepth === 0) ctx.main.classList.remove("is-dragging");
  });
  ctx.main.addEventListener("drop", (e) => {
    e.preventDefault();
    chatDragDepth = 0;
    ctx.main.classList.remove("is-dragging");
    pickFiles(e.dataTransfer?.files);
  });

  // DSH 式具体模型选择：列表 = 各可用档案 × 网关实时 /models（服务端目录接口）。
  const modelPickerHost = ctx.main.querySelector("#modelPicker");
  if (Store.mode === "api") {
    mountModelPicker(modelPickerHost, {
      onChange: (p) => {
        modelPick = p;
        profileId = (p && p.profile_id) || "";
        modelId = (p && p.model) || "";
      },
    });
  } else {
    modelPickerHost.innerHTML = `<button type="button" class="mp-chip" disabled title="${esc(t("mp.none"))}">
      ${icon("cpu", { size: 12 })}<span class="mp-label">${esc(t("mp.default"))}</span>${icon("chevD", { size: 11 })}</button>`;
  }

  /* ------------------------------------------------------------ 渲染消息 */
  function attachmentHtml(a) {
    const metaObj = a.video_id ? videoMeta.get(a.video_id) || {} : {};
    const durText = fmtDur(a.duration_s ?? metaObj.duration_s);
    const sizeText = fmtBytes(a.size_bytes ?? metaObj.size_bytes);
    const meta = [durText, sizeText].filter(Boolean).join(" · ");
    if (a.video_id) {
      const displayName = a.name || metaObj.name || "video";
      const posterUrl = `/api/videos/${encodeURIComponent(a.video_id)}/frames/0.0s.jpg`;
      return `<div class="attach-poster" data-play-video="${esc(a.video_id)}" role="button" tabindex="0" title="${esc(t("chat.video.play"))}">
        <div class="attach-poster-frame">
          <span class="attach-poster-fallback">${icon("video", { size: 22 })}</span>
          <img class="attach-poster-img" src="${esc(posterUrl)}" alt="${esc(displayName)}">
          <span class="attach-poster-play" aria-hidden="true">${icon("play", { size: 18 })}</span>
          ${durText ? `<span class="attach-poster-dur">${esc(durText)}</span>` : ""}
        </div>
        <div class="attach-poster-foot">
          <div class="name">${esc(displayName)}</div>
          <div class="meta">${esc(meta || t("chat.attach"))}</div>
        </div>
      </div>`;
    }
    return `<div class="attach-card">
      <div class="thumb">${icon("play", { size: 15 })}</div>
      <div style="flex:1;min-width:0;">
        <div class="name">${esc(a.name || metaObj.name || "video")}</div>
        <div class="meta">${esc(meta || t("chat.attach"))}</div>
      </div></div>`;
  }

  function openVideo(videoId) {
    if (!videoId) return;
    const overlay = document.createElement("div");
    overlay.style.cssText =
      "position:fixed;inset:0;z-index:90;background:rgba(8,12,18,.72);display:flex;align-items:center;justify-content:center;padding:24px;";
    overlay.innerHTML = `<div style="position:relative;width:min(1100px,100%);">
      <button type="button" class="icon-btn" aria-label="${esc(t("chat.video.close"))}" style="position:absolute;top:-18px;right:-18px;z-index:1;">${icon("x", { size: 16 })}</button>
      <video controls autoplay playsinline style="display:block;width:100%;max-height:86vh;background:#000;border-radius:10px;" src="/api/videos/${encodeURIComponent(videoId)}/stream"></video>
    </div>`;
    document.body.appendChild(overlay);
    const close = () => {
      overlay.querySelector("video")?.pause();
      overlay.remove();
      document.removeEventListener("keydown", onKey);
    };
    const onKey = (e) => {
      if (e.key === "Escape") close();
    };
    overlay.addEventListener("click", (e) => {
      if (e.target === overlay) close();
    });
    overlay.querySelector("button").onclick = close;
    document.addEventListener("keydown", onKey);
  }

  /* Agent 协同链步骤条（形态借鉴 duty 原型 model-flow）：一次回答的取证路径概览。
     只显示后端下发的结构化字段——判档/预算来自 ladder，实测帧数与区间来自覆盖报告
     （v1 reasoning.coverage 或 v2 coverage_v2，经 normalizeCoverage 归一），
     预估项带“≈（预估）”标注；字段缺失的步骤整步省略，不足两步时不渲染。 */
  function agentChainHtml(payload) {
    const ladder = payload?.ladder || {};
    const intent = payload?.intent || {};
    const reasoning = payload?.answer?.reasoning || {};
    const coverage = normalizeCoverage(payload?.answer) || {};
    const steps = [];
    // 第一步是**路由判定**：谁决定的（auto/显式）、实际走了什么、为什么。
    // 这段文字来自服务端 `routing.reason`，前端不自己编理由。
    const routing = payload?.routing || {};
    const _humanExec = (name) => {
      if (name === "investigation_session") return LANG === "en" ? "Video investigation" : "视频取证会话";
      if (name === "inspect_video_window") return LANG === "en" ? "Frame sampling" : "视频窗口抽帧";
      return name || "";
    };
    if (routing.reason_code) {
      const execName = _humanExec(routing.executed) || (routing.tools || []).map(_humanExec).join("+");
      const policy =
        routing.policy === "auto"
          ? `${t("chat.mode.auto")} → ${execName}`
          : `${
              t(`chat.mode.${routing.requested}`) === `chat.mode.${routing.requested}`
                ? routing.requested
                : t(`chat.mode.${routing.requested}`)
            } → ${execName}`;
      steps.push([t("chat.chain.route"), policy]);
    }
    const plan =
      routing.tools && routing.tools.length
        ? routing.tools
        : (routing.dispatch && routing.dispatch.tools) || [];
    if (plan.length) {
      const counts = new Map();
      plan.forEach((toolName) => {
        const label = _humanExec(toolName);
        counts.set(label, (counts.get(label) || 0) + 1);
      });
      const bits = [...counts.entries()].map(([k, n]) => (n > 1 ? `${k} × ${n}` : k)).join(" · ");
      const needsConfirm =
        routing.confirmation && routing.confirmation.required ? t("chat.chain.confirm") : "";
      steps.push([t("chat.chain.plan"), [bits, needsConfirm].filter(Boolean).join(" · ")]);
    }
    const budget = [];
    const planBudget = routing.budget || {};
    const frames = planBudget.watched_frames || planBudget.frames || ladder.watched_frames;
    const calls = planBudget.calls || ladder.estimated_calls;
    if (frames) budget.push(t("chat.chain.frames", { n: frames }));
    if (calls) budget.push(t("chat.chain.estCalls", { n: calls }));
    if (budget.length) steps.push([t("chat.chain.budget"), budget.join(" · ")]);
    const scanned = coverage.scanned_ranges || [];
    if (coverage.level) {
      const fine = scanned.filter((r) => r.mode === "fine");
      const index = scanned.filter((r) => r.mode === "index_only");
      const taken = [];
      if (coverage.watched_frames) {
        taken.push(t("chat.chain.frames", { n: coverage.watched_frames }));
      }
      if (fine.length) taken.push(`${t("reason.coverage.fine")} ${mergedSeconds(fine)}s/${fine.length}`);
      if (index.length) taken.push(`${t("reason.coverage.index")} ${mergedSeconds(index)}s/${index.length}`);
      if (taken.length) steps.push([t("chat.chain.evidence"), taken.join(" · ")]);
    }
    const cites = (payload?.answer?.citations || []).length;
    if (cites || coverage.level) {
      const answerBits = [];
      if (cites) answerBits.push(t("chat.chain.citeCount", { n: cites }));
      if (coverage.level) {
        answerBits.push(
          coverage.sufficient ? t("reason.coverage.sufficient") : t("reason.coverage.insufficient"),
        );
      }
      if (answerBits.length) steps.push([t("chat.chain.answer"), answerBits.join(" · ")]);
    }
    if (steps.length < 2) return "";
    return `<div class="chain-strip">${steps
      .map(
        ([label, value]) =>
          `<div class="chain-step"><span class="chain-tag">${esc(label)}</span><div class="chain-val">${esc(value)}</div></div>`,
      )
      .join("")}</div>`;
  }

  const ACTIVE_EXEC_STATUSES = new Set(["queued", "running", "cancelling", "waiting_index"]);
  const _cleanThinkText = (s) =>
    String(s || "")
      .replace(/\[?(?:obs|clm|inv|cit|trc|evid|run|tsk|msg|conv|session|hyp)_[A-Za-z0-9_]{3,}\]?/gi, "")
      .replace(/\bq_turn_\d+\b/gi, "")
      .replace(/\s{2,}/g, " ")
      .trim();

  function _collectThinkSteps(m) {
    const pl = m.payload || {};
    const live =
      Array.isArray(pl.progress_steps) && pl.progress_steps.length
        ? pl.progress_steps
        : Array.isArray(pl.thinking_steps)
          ? pl.thinking_steps
          : [];
    if (live.length) {
      return live.map((s) => {
        // 步骤详情是**模型输出**：只有一种语言时也要能翻（实时翻译开着就自动翻）。
        const want = LANG === "en" ? "en" : "zh";
        const other = LANG === "en" ? "zh" : "en";
        const detailRaw = _cleanThinkText(s[`detail_${want}`] || s[`detail_${other}`] || "");
        return {
          status: s.status || "done",
          label: (LANG === "en" ? s.label_en || s.label_zh : s.label_zh || s.label_en) || s.tool || "Step",
          detail: detailRaw,
          detailNeedsTr: !!s[`detail_${other}`] && !s[`detail_${want}`],
          window: s.window || "",
          latencyMs: s.latency_ms,
        };
      });
    }
    const out = [];
    const reason = pl.routing?.reason;
    if (reason && (reason.zh || reason.en)) {
      out.push({
        status: "done",
        label: LANG === "en" ? "Routing & policy decision" : "路由与策略判定",
        detail: _cleanThinkText(LANG === "en" ? reason.en || reason.zh : reason.zh || reason.en),
        window: "",
        latencyMs: null,
      });
    }
    const tools = pl.chat?.tool_trace || pl.answer?.tool_trace || [];
    for (const item of tools) {
      const name = String(item?.tool || "");
      if (!name) continue;
      out.push({
        status: item.ok === false ? "failed" : "done",
        label: name.replace(/_/g, " "),
        detail: _cleanThinkText(item.summary || ""),
        window: "",
        latencyMs: item.latency_ms,
      });
    }
    return out;
  }

  function thinkingProcessHtml(m, isRunning) {
    const pl = m.payload || {};
    const steps = _collectThinkSteps(m);
    if (!isRunning && !steps.length) return "";
    const key = String(m.id || pl.run_id || "msg");
    const isOpen = isRunning ? !closedRunningThinkKeys.has(key) : openThinkKeys.has(key);
    const activeStep = [...steps].reverse().find((s) => s.status === "running") || steps[steps.length - 1];
    const startedIso = pl.started_at || m.created_at || "";
    const startedMs = startedIso ? Date.parse(startedIso) : NaN;
    const elapsedBadge =
      isRunning && Number.isFinite(startedMs)
        ? `<span class="think-pill live" data-elapsed-since="${startedMs}">${(Math.max(0, Date.now() - startedMs) / 1000).toFixed(1)}s</span>`
        : pl.elapsed_ms
          ? `<span class="think-pill">${(Number(pl.elapsed_ms) / 1000).toFixed(1)}s</span>`
          : pl.chat?.latency_ms
            ? `<span class="think-pill">${(Number(pl.chat.latency_ms) / 1000).toFixed(1)}s</span>`
            : "";
    const title = isRunning
      ? activeStep
        ? activeStep.label
        : t("chat.thinking.liveTitle")
      : t("chat.thinking.completedTitle");
    const stepsHtml = steps
      .map((s) => {
        const st = s.status === "running" ? "running" : s.status === "failed" ? "failed" : "done";
        const mark = st === "running" ? "·" : st === "failed" ? "!" : "✓";
        const lat =
          s.latencyMs != null && Number(s.latencyMs) > 0
            ? `<span class="think-step-meta mono">${(Number(s.latencyMs) / 1000).toFixed(1)}s</span>`
            : "";
        return `<div class="think-step">
        <span class="think-step-mark ${st}" aria-hidden="true">${mark}</span>
        <div class="think-step-main">
          <div class="think-step-head"><span>${esc(s.label)}</span>${lat}</div>
          ${s.detail ? `<div class="think-step-detail">${esc(s.detail)}</div>${s.detailNeedsTr ? autoSlot(s.detail) : ""}` : ""}
        </div>
      </div>`;
      })
      .join("");
    const chev = `<span class="think-chevron" aria-hidden="true"><svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="m6 9 6 6 6-6"/></svg></span>`;
    return `<details class="${isRunning ? "think-panel is-running" : "think-accordion"}" data-think-id="${esc(key)}" ${isOpen ? "open" : ""}>
      <summary>
        ${isRunning ? '<span class="think-pulse" aria-hidden="true"></span>' : icon("sparkle", { size: 13 })}
        <span class="think-title">${esc(title)}</span>
        ${steps.length ? `<span class="think-pill">${esc(t("chat.thinking.stepsCount", { n: steps.length }))}</span>` : ""}
        ${elapsedBadge}
        ${chev}
      </summary>
      <div class="think-steps">${stepsHtml || `<div class="hint">${esc(t("chat.thinking.dispatchStage"))}</div>`}</div>
    </details>`;
  }

  /* ------------------------------------------------------------ 055 T014
     逐源覆盖 / N>8 未提交声明 / 案卷区域计数。
     纪律：只渲染后端真实下发的字段；字段未就绪时返回空串，不伪造覆盖与计数。
     兼容路径（加法扩展，见 contracts/chat-multisource-api.md §1 与
     region-dossier.schema.json 的 coverage.per_source 形状）：
     - 未提交源：payload / dossier_summary / answer / scope 的 unsubmitted_sources，
       以及 region_gaps 里 kind=unsubmitted 的条目；
     - 逐源覆盖：answer.coverage_v2.per_source / answer.source_coverages /
       dossier_summary.per_source_coverage / region_dossier.coverage.per_source；
     - 区域计数：dossier_summary 加法的 fused_events / independent_corroboration /
       region_gaps（数值或数组，数组取长度）。 */
  const SOURCE_STATUS_KEYS = {
    pending: "chat.srcStatus.pending",
    running: "chat.srcStatus.running",
    completed: "chat.srcStatus.completed",
    partial: "chat.srcStatus.partial",
    failed: "chat.srcStatus.failed",
    cancelled: "chat.srcStatus.cancelled",
  };
  // 六分区规范名（agent/loop/coverage.py PARTITIONS）；unknown 的旧别名 unseen 兼容。
  const SOURCE_PARTITIONS = [
    ["inspected", "reason.coverage.fine"],
    ["measured", "chat.cov.measured"],
    ["sampled", "chat.cov.sampled"],
    ["indexed", "reason.coverage.index"],
    ["failed", "chat.cov.failed"],
    ["unknown", "reason.coverage.unscanned"],
  ];

  /** 后端双语声明字段（如 reason_zh/reason_en）按当前界面语言取值，缺侧回退另一侧。 */
  function biDecl(obj, base) {
    if (!obj || typeof obj !== "object") return "";
    const want = LANG === "en" ? "en" : "zh";
    const other = want === "en" ? "zh" : "en";
    return String(obj[`${base}_${want}`] || obj[`${base}_${other}`] || "");
  }

  function spanSeconds(r) {
    const a = Number(r?.start_s ?? r?.t_start);
    const b = Number(r?.end_s ?? r?.t_end);
    return Number.isFinite(a) && Number.isFinite(b) && b > a ? b - a : 0;
  }

  /** 分区值兼容三种形态：秒数 / 区间数组 / {seconds_s|duration_s|spans|ranges}。 */
  function partitionSeconds(v) {
    if (v == null) return 0;
    if (typeof v === "number") return Number.isFinite(v) ? Math.max(0, v) : 0;
    if (Array.isArray(v)) return v.reduce((sum, r) => sum + spanSeconds(r), 0);
    if (typeof v === "object") {
      if (typeof v.seconds_s === "number") return Math.max(0, v.seconds_s);
      if (typeof v.duration_s === "number") return Math.max(0, v.duration_s);
      if (Array.isArray(v.spans)) return partitionSeconds(v.spans);
      if (Array.isArray(v.ranges)) return partitionSeconds(v.ranges);
      return spanSeconds(v);
    }
    return 0;
  }

  function unsubmittedSources(payload) {
    const out = [];
    const seen = new Set();
    const push = (id, reason) => {
      const sid = String(id || "");
      if (!sid || seen.has(sid)) return;
      seen.add(sid);
      out.push({ id: sid, reason });
    };
    const lists = [
      payload?.unsubmitted_sources,
      payload?.dossier_summary?.unsubmitted_sources,
      payload?.answer?.unsubmitted_sources,
      payload?.scope?.unsubmitted_sources,
    ];
    for (const list of lists) {
      if (!Array.isArray(list)) continue;
      for (const item of list) {
        if (typeof item === "string") push(item, "");
        else if (item && typeof item === "object") {
          push(item.source_id || item.video_id, biDecl(item, "reason"));
        }
      }
    }
    // 区域融合投影的缺口条目里 kind=unsubmitted 同样是未提交声明。
    const gapLists = [
      payload?.region_gaps,
      payload?.dossier_summary?.region_gaps,
      payload?.answer?.region_gaps,
    ];
    for (const gaps of gapLists) {
      if (!Array.isArray(gaps)) continue;
      for (const g of gaps) {
        if (g && g.kind === "unsubmitted") push(g.source_id || g.video_id, biDecl(g, "reason"));
      }
    }
    return out;
  }

  /** N>8 未提交声明：显式可见（不藏在折叠详情里），双语。 */
  function unsubmittedHtml(payload) {
    const list = unsubmittedSources(payload);
    if (!list.length) return "";
    const rows = list
      .map(
        ({ id, reason }) =>
          `<li>${esc(videoLabel(id))} — ${esc(reason || t("chat.unsubmittedDecl"))}</li>`,
      )
      .join("");
    return `<div class="chat-gen fallback">${esc(t("chat.unsubmittedTitle"))}<ul>${rows}</ul></div>`;
  }

  function perSourceCoverage(payload) {
    const ans = payload?.answer || {};
    const ds = payload?.dossier_summary || {};
    const candidates = [
      ans.coverage_v2?.per_source,
      ans.source_coverages,
      ds.per_source_coverage,
      payload?.region_dossier?.coverage?.per_source,
      ans.region_dossier?.coverage?.per_source,
    ];
    for (const list of candidates) {
      if (Array.isArray(list) && list.length) return list;
    }
    return [];
  }

  /** 逐源六分区覆盖：与既有 coverage 渲染同构（读后端事实，前端不计算结论）。 */
  function sourceCoverageHtml(payload) {
    const rows = perSourceCoverage(payload);
    if (!rows.length) return "";
    const items = rows
      .map((row) => {
        const sid = String(row?.source_id || row?.video_id || "");
        if (!sid) return "";
        const parts = row?.partitions || {};
        const bits = [];
        for (const [name, key] of SOURCE_PARTITIONS) {
          const raw = parts[name] ?? (name === "unknown" ? parts.unseen : undefined);
          const secs = partitionSeconds(raw);
          if (secs > 0) bits.push(`${t(key)} ${secs.toFixed(1)}s`);
        }
        const statusKey = SOURCE_STATUS_KEYS[String(row?.status || "")];
        const statusTxt = statusKey ? t(statusKey) : "";
        const decl = biDecl(row, "failure_declaration");
        return `<div class="chat-gen">${icon("video", { size: 12 })} <b>${esc(videoLabel(sid))}</b>${
          statusTxt ? ` · ${esc(statusTxt)}` : ""
        }${bits.length ? ` · ${esc(bits.join(" · "))}` : ""}${
          decl ? `<div>${esc(decl)}</div>` : ""
        }</div>`;
      })
      .filter(Boolean)
      .join("");
    if (!items) return "";
    return `<div class="agent-trace"><div class="hint">${esc(t("chat.sourceCoverageTitle"))}</div>${items}</div>`;
  }

  /** dossier_summary 加法区域计数：字段缺失的项不显示，不以 0 冒充。 */
  function regionCountsText(ds) {
    if (!ds || typeof ds !== "object") return "";
    const count = (v) =>
      Array.isArray(v) ? v.length : typeof v === "number" && Number.isFinite(v) ? v : null;
    const bits = [];
    const fused = count(ds.fused_events_count ?? ds.fused_events);
    if (fused != null) bits.push(t("chat.region.fused", { n: fused }));
    const corroboration = count(ds.independent_corroboration_count ?? ds.independent_corroboration);
    if (corroboration != null) bits.push(t("chat.region.corroboration", { n: corroboration }));
    const gaps = count(ds.region_gaps_count ?? ds.region_gaps);
    if (gaps != null) bits.push(t("chat.region.gaps", { n: gaps }));
    return bits.join(" · ");
  }

  function messageHtml(m) {
    if (m.role === "user") {
      const atts = m.payload?.attachments || [];
      const mode = m.payload?.mode;
      const eff = m.payload?.effort;
      const badge =
        eff && EFFORTS.includes(eff)
          ? t(`chat.effort.${eff}`)
          : mode && mode !== "auto"
            ? t(`chat.mode.${mode}`) === `chat.mode.${mode}`
              ? mode
              : t(`chat.mode.${mode}`)
            : "";
      return `<div class="msg-user"><div class="bubble ${atts.length ? "" : "plain"}">
        ${atts.length > 1 ? `<div class="user-effort-tag">${esc(t("chat.attachCount", { n: atts.length }))}</div>` : ""}
        ${atts.map(attachmentHtml).join("")}
        ${badge ? `<div class="user-effort-tag">${esc(badge)}</div>` : ""}
        ${m.text ? `<div class="text">${esc(m.text)}</div>${autoSlot(m.text)}` : ""}
      </div></div>`;
    }
    // 服务端历史上曾把 table_card() 的 null 直接拼进 cards；这里过滤掉，
    // 避免一条坏卡片让整次渲染抛 "Cannot read properties of null (reading 'type')"。
    const cards = (m.payload?.cards || []).filter(Boolean);
    // agent 回答同时有 message.text 和 answer 卡；两者都渲染会把同一段回答显示两遍。
    const hasAnswerCard = !!m.payload?.answer || cards.some((c) => c.type === "answer");
    const picked = pickI18nAuto(m.payload, m.text);
    const text = picked.text;
    // 回答**缺当前界面语言**时才翻译（服务端会同时给 zh/en 时不必翻）。
    const answerTr = picked.needsTranslation ? autoSlot(text, 'data-role="answer-tr"') : "";
    const chatMeta = m.payload?.chat;
    let warnHtml = "";
    // 055 T014：N>8 未提交源声明必须显式可见（FR-003 禁静默丢弃）；后端未下发时为空。
    warnHtml += unsubmittedHtml(m.payload);
    let summaryText = "";
    const detailBlocks = [];
    if (chatMeta && chatMeta.model) {
      const secs = Math.max(0.1, (chatMeta.latency_ms || 0) / 1000).toFixed(1);
      const tools = chatMeta.tool_trace || [];
      const totalTools = Number.isFinite(Number(chatMeta.tool_trace_total))
        ? Math.max(tools.length, Number(chatMeta.tool_trace_total))
        : tools.length;
      const isReact = chatMeta.engine === "openjiuwen.ReActAgent";
      const turnTok = (Number(chatMeta.input_tokens) || 0) + (Number(chatMeta.output_tokens) || 0);
      summaryText = isReact
        ? t("chat.reactMeta", { model: chatMeta.model, s: secs, n: totalTools, tok: turnTok })
        : t("chat.generatedBy", {
            model: chatMeta.model,
            s: secs,
            tok: turnTok,
            tokensIn: chatMeta.input_tokens || 0,
            tokensOut: chatMeta.output_tokens || 0,
          });
      if (!isReact && chatMeta.fallback_reason) {
        warnHtml += `<div class="chat-gen fallback">${esc(
          t("chat.fallback", {
            reason: String(chatMeta.fallback_reason).slice(0, 160),
          }),
        )}</div>`;
      }
      if (tools.length && !m.payload?.thinking_steps?.length && !m.payload?.progress_steps?.length) {
        const rows = tools
          .map(
            (x) => `<li><span class="mono">${esc(x.tool || "")}</span>
          · ${esc(String(x.latency_ms ?? 0))}ms${x.summary ? ` · ${esc(_cleanThinkText(x.summary))}` : ""}</li>`,
          )
          .join("");
        detailBlocks.push(
          `<div class="agent-trace"><div class="hint">${esc(t("chat.trace", { n: tools.length }))}</div><ul>${rows}</ul></div>`,
        );
      }
    }
    const chainHtml = agentChainHtml(m.payload);
    const answerObj = m.payload?.answer || {};
    // reasoning 是兼容摘要；reasoning_trace 才有完整轮次/引用/覆盖。
    const reasoning = answerObj.reasoning_trace || answerObj.reasoning;
    const covNorm = normalizeCoverage(answerObj);
    const traceReasoning =
      reasoning && covNorm && (covNorm.scanned_ranges?.length || covNorm.level)
        ? { ...reasoning, coverage: covNorm }
        : reasoning;
    if (chainHtml) detailBlocks.push(chainHtml);
    if (reasoning) detailBlocks.push(reasoningTraceHtml(traceReasoning));
    const runId = m.payload?.run_id || reasoning?.run_id || "";
    const sessionId = m.payload?.investigation_id || m.payload?.routing?.dispatch?.session_id || "";
    const ds = m.payload?.dossier_summary;
    if (ds) {
      detailBlocks.push(
        `<div class="chat-gen">${esc(
          t("chat.dossierBadge", {
            id: String(ds.investigation_id || sessionId).slice(0, 14),
            rev: ds.working_set_revision ?? 0,
            q: `${ds.open_questions ?? 0}/${ds.total_questions ?? 0}`,
            h: ds.active_hypotheses ?? 0,
            t: ds.tracklets ?? 0,
            c: ds.candidate_entities ?? 0,
            e: ds.unique_entities ?? 0,
          }),
        )}</div>`,
      );
    }
    // 055 T014：案卷区域计数与逐源覆盖（后端字段就绪才渲染，未就绪不伪造）。
    const regionCounts = regionCountsText(ds);
    if (regionCounts) detailBlocks.push(`<div class="chat-gen">${esc(regionCounts)}</div>`);
    const sourceCovHtml = sourceCoverageHtml(m.payload);
    if (sourceCovHtml) detailBlocks.push(sourceCovHtml);
    const requestedMode = m.payload?.requested_mode;
    const executedMode = m.payload?.executed_mode;
    if (requestedMode === "deep" && executedMode && executedMode !== "deep") {
      const modeLabel = executedMode === "pipeline" ? t("chat.mode.pipeline") : t("chat.mode.analysis");
      warnHtml += `<div class="chat-gen fallback">${esc(
        t("chat.mode.mismatch", {
          mode: modeLabel,
        }),
      )}</div>`;
    }
    const dossierBtn = sessionId
      ? `<button type="button" class="btn sm" data-open-session="${esc(sessionId)}" data-session-run="${esc(runId)}">${icon("shield", { size: 13 })}${esc(t("chat.openDossier"))}</button>`
      : "";
    let actionsHtml = "";
    let statusPill = "";
    if (runId && m.payload?.mode === "superpod") {
      // superpod 的 run_id 是 spr_*，不属于深度推理运行；不能套推理工作台/AR HUD。
      actionsHtml = `<a class="btn sm ghost" href="superpod.html?run=${encodeURIComponent(runId)}">${icon("eye", { size: 13 })}${esc(t("chat.openSuperpod"))}</a>`;
    } else if (runId) {
      const execStatus = m.payload?.execution_status || "";
      if (execStatus && execStatus !== "completed") {
        statusPill = `<span class="pill ${["failed", "cancelled"].includes(execStatus) ? "red" : "amber"}">${esc(t(`rw.status.${execStatus}`) === `rw.status.${execStatus}` ? execStatus : t(`rw.status.${execStatus}`))}</span>`;
      }
      actionsHtml =
        `<button type="button" class="btn sm ghost" data-open-run="${esc(runId)}">${icon("eye", { size: 13 })}${esc(t("chat.openReasoning"))}</button>` +
        `<button type="button" class="btn sm" data-open-hud="${esc(runId)}">${icon("video", { size: 13 })}${esc(t("chat.arHud"))}</button>` +
        dossierBtn;
    } else if (dossierBtn) {
      actionsHtml = dossierBtn;
    }
    const hasFooterBar = Boolean(statusPill || summaryText || actionsHtml);
    const footerBarHtml = hasFooterBar
      ? `<div class="chat-reason-bar">
          <div class="chat-reason-meta">${statusPill}${summaryText ? `<span class="chat-meta-text">${esc(summaryText)}</span>` : ""}</div>
          ${actionsHtml ? `<div class="chat-reason-actions">${actionsHtml}</div>` : ""}
        </div>`
      : "";
    const detailsHtml = detailBlocks.length
      ? `<details class="exec-details">
          <summary>${icon("info", { size: 13 })}<span>${esc(t("chat.execDetails"))}</span></summary>
          <div class="exec-details-body">${detailBlocks.join("")}</div>
        </details>`
      : "";
    const metaHtml = `${warnHtml}${footerBarHtml}${detailsHtml}`;
    const citeSeek = { citeSeek: !!runId };
    const answerPayload = m.payload?.answer;
    const structuredAnswer =
      !m.payload?.ui_spec &&
      answerPayload &&
      (answerPayload.reasoning_trace ||
        answerPayload.coverage_map ||
        answerPayload.observed_windows ||
        answerPayload.coverage_v2 ||
        answerPayload.text)
        ? answerCard(
            {
              ...answerPayload,
              type: "answer",
              // legacy_label 只给旧卡片样式用；新代码不按档位分支（T146）。
              level: m.payload?.routing?.legacy_label || "A2",
            },
            citeSeek,
          )
        : "";
    // 结构化回答卡：`answer.text` 缺当前语言时，卡片内部会静默回退到另一种语言，
    // 所以这里补一条自动翻译（与正文同一条判断口径；052 T1：同文双份/语种不符都算缺）。
    const structuredAnswerNeedsTr =
      !!structuredAnswer && !currentLangTextOk(answerPayload?.text);
    const cardHtmls = m.payload?.ui_spec
      ? renderUISpec(m.payload.ui_spec, citeSeek)
      : cards
          .filter((c) => c && !(structuredAnswer && c.type === "answer"))
          .map((c) => {
            if (c.type === "table") {
              const key = `t${++seq}`;
              tables.set(key, c);
              return cardHtml(c).replace('data-card="table"', `data-card="table" data-key="${key}"`);
            }
            if (c.type === "ask") {
              const key = `a${++seq}`;
              asks.set(key, c);
              return cardHtml(c).replace(
                'data-card="ask"',
                `data-card="ask" data-key="${key}" data-message-id="${esc(m.id)}"`,
              );
            }
            return cardHtml(c, citeSeek);
          })
          .join("");
    const isRunningMsg = ACTIVE_EXEC_STATUSES.has(m.payload?.execution_status);
    const thinkingHtml = thinkingProcessHtml(m, isRunningMsg);
    const bodyTextHtml =
      text && !hasAnswerCard && !isRunningMsg
        ? `<div class="agent-text ans-conclusion">${formatAnswerMarkdown(text)}</div>${answerTr}`
        : "";
    return `<div class="msg-agent" data-run="${esc(runId)}">
      <div class="agent-avatar">${icon("eye", { size: 15 })}</div>
      <div class="agent-body">
        ${thinkingHtml}
        ${bodyTextHtml}
        ${isRunningMsg ? "" : structuredAnswer}${isRunningMsg || !structuredAnswerNeedsTr ? "" : answerTr}
        ${isRunningMsg ? "" : cardHtmls}
        ${isRunningMsg ? "" : metaHtml}
      </div></div>`;
  }

  /* ---------- 会话用量条（DSH 式）：只统计真实模型轮次的 payload.chat，确定性回答不计 ---------- */
  const fmtTok = (n) => (n >= 1e6 ? `${(n / 1e6).toFixed(1)}M` : n >= 1e4 ? `${(n / 1e3).toFixed(1)}K` : String(n));

  function paintUsage() {
    const bar = ctx.main.querySelector("#usageBar");
    if (!bar) return;
    let turns = 0, steps = 0, tin = 0, tout = 0, lat = 0;
    for (const m of messages) {
      const cm = m.role === "assistant" ? m.payload?.chat : null;
      if (!cm || !cm.model) continue;
      turns += 1;
      tin += Number(cm.input_tokens) || 0;
      tout += Number(cm.output_tokens) || 0;
      lat += Number(cm.latency_ms) || 0;
      const tt = Number(cm.tool_trace_total);
      steps += Number.isFinite(tt) ? Math.max((cm.tool_trace || []).length, tt) : (cm.tool_trace || []).length;
    }
    if (!turns) { bar.hidden = true; return; }
    bar.hidden = false;
    const total = tin + tout;
    const speed = lat > 0 ? Math.round(total / (lat / 1000)) : 0;
    bar.innerHTML = `
      <span class="usage-item" title="${esc(t("usage.title"))}">${icon("gauge", { size: 12 })}
        ${esc(t("usage.turns", { n: turns }))} · ${esc(t("usage.steps", { n: steps }))}${speed ? ` · ${speed} tok/s` : ""}</span>
      <button type="button" class="usage-item usage-tok" title="${esc(t("usage.title"))}">${icon("layers", { size: 12 })} ${fmtTok(total)} tok</button>`;
    bar.querySelector(".usage-tok").onclick = (ev) => showUsagePop(ev.currentTarget, { tin, tout, turns, total });
  }

  function showUsagePop(anchor, u) {
    document.querySelectorAll("body > .usage-pop").forEach((n) => n.remove());
    const pop = document.createElement("div");
    pop.className = "usage-pop";
    const row = (k, v) => `<div class="usage-row"><span>${esc(k)}</span><span class="mono">${esc(v)}</span></div>`;
    pop.innerHTML = `
      <div class="usage-row head"><span>${esc(t("usage.total"))}</span><span class="mono">${u.total.toLocaleString()} tok</span></div>
      ${row(t("usage.input"), `${u.tin.toLocaleString()} tok`)}
      ${row(t("usage.output"), `${u.tout.toLocaleString()} tok`)}
      ${row(t("usage.calls"), String(u.turns))}`;
    document.body.appendChild(pop);
    const r = anchor.getBoundingClientRect();
    const w = 240;
    pop.style.width = `${w}px`;
    const left = Math.min(Math.max(8, r.left + r.width / 2 - w / 2), window.innerWidth - w - 8);
    let top = r.top - 8 - pop.offsetHeight;
    if (top < 8) top = r.bottom + 8;
    pop.style.left = `${left}px`;
    pop.style.top = `${top}px`;
    const close = (ev) => {
      if (!anchor.isConnected || (!pop.contains(ev.target) && ev.target !== anchor)) {
        pop.remove();
        document.removeEventListener("mousedown", close);
      }
    };
    setTimeout(() => document.addEventListener("mousedown", close), 0);
  }

  function renderFlow() {
    paintUsage();
    tables.clear();
    asks.clear();
    seq = 0;
    if (!messages.length && !thinking) {
      inner.innerHTML = `<div class="empty-state"><div class="big-ic">${icon("chat", { size: 24 })}</div>
        <h3>${esc(t("chat.noMessages"))}</h3></div>`;
      renderTaskbar();
      renderTaskPet();
      return;
    }
    const pending = thinking
      ? (() => {
          const st = optimisticStage || {
            label: t("chat.thinking"),
            detail: t("chat.thinking.dispatchStage"),
            startedAtMs: Date.now(),
          };
          return `<div class="msg-agent">
        <div class="agent-avatar">${icon("eye", { size: 15 })}</div>
        <div class="agent-body">
          <details class="think-panel is-running" open>
            <summary>
              <span class="think-pulse" aria-hidden="true"></span>
              <span class="think-title">${esc(st.label)}</span>
              <span class="think-pill live" data-elapsed-since="${st.startedAtMs}">${(Math.max(0, Date.now() - st.startedAtMs) / 1000).toFixed(1)}s</span>
            </summary>
            <div class="think-steps">
              <div class="think-step">
                <span class="think-step-mark running" aria-hidden="true">·</span>
                <div class="think-step-main">
                  <div class="think-step-head"><span>${esc(st.label)}</span></div>
                  ${st.detail ? `<div class="think-step-detail">${esc(st.detail)}</div>` : ""}
                </div>
              </div>
            </div>
          </details>
        </div></div>`;
        })()
      : "";
    inner.innerHTML = messages.map(messageHtml).join("") + pending;
    mountPending(flow);
    flow.querySelectorAll(".attach-poster-img").forEach((img) => {
      if (img.complete && img.naturalWidth > 0) {
        img.closest(".attach-poster-frame")?.classList.add("is-loaded");
      }
    });
    renderTaskbar();
    renderTaskPet();
    syncElapsedTicker();
    if (stick)
      requestAnimationFrame(() => {
        flow.scrollTop = flow.scrollHeight;
      });
  }

  function syncElapsedTicker() {
    const hasElapsed = flow.querySelector("[data-elapsed-since]");
    if (!hasElapsed) {
      if (elapsedTimer) {
        clearInterval(elapsedTimer);
        elapsedTimer = null;
      }
      return;
    }
    if (elapsedTimer) return;
    elapsedTimer = setInterval(() => {
      const nodes = flow.querySelectorAll("[data-elapsed-since]");
      if (!nodes.length) {
        clearInterval(elapsedTimer);
        elapsedTimer = null;
        return;
      }
      const now = Date.now();
      nodes.forEach((el) => {
        const since = Number(el.dataset.elapsedSince);
        if (Number.isFinite(since)) {
          el.textContent = `${Math.max(0, (now - since) / 1000).toFixed(1)}s`;
        }
      });
    }, 500);
  }

  function latestTaskEntry({ onlyTask = false } = {}) {
    for (let i = messages.length - 1; i >= 0; i -= 1) {
      const msg = messages[i];
      if (!onlyTask && msg.role === "assistant") {
        const runId = msg.payload?.run_id || msg.payload?.answer?.reasoning?.run_id || "";
        if (runId) {
          return {
            kind: "reasoning",
            runId,
            requestedMode: msg.payload?.requested_mode || "auto",
            status: msg.payload?.execution_status || "completed",
            answerVersion: msg.payload?.answer_version || 0,
          };
        }
      }
      const cards = (msg.payload?.cards || []).filter(Boolean);
      const report = cards.find((c) => c.type === "report");
      const ev = cards.find((c) => c.type === "event");
      const tb = cards.find((c) => c.type === "table");
      const pipeline = cards.find((c) => c.type === "pipeline");
      const first = report || ev || tb || pipeline;
      if (first?.task_id) return { kind: "task", taskId: first.task_id, report, pipeline, event: ev };
    }
    return null;
  }

  function lastTaskContext() {
    // 对话里不猜"用户指哪个事件"：只带任务；后端仅在任务只有一个事件时才用它，
    // 多事件时追问卡会明确要求去工作台选择（而不是静默处置第一个）。
    const entry = latestTaskEntry({ onlyTask: true });
    return entry ? { task_id: entry.taskId } : {};
  }

  /** 连点彩蛋：短连点先挥手/鼓劲，达到阈值进入跳舞·唱歌·说相声 party 循环。 */
  const PARTY_TRACKS = ["dance", "sing", "joke", "cheer", "wave"];
  const PARTY_LINE_KEY = {
    dance: "pet.party.dance",
    sing: "pet.party.sing",
    joke: "pet.party.joke",
    cheer: "pet.party.cheer",
    wave: "pet.party.wave",
  };
  function petShowFrame(frame, text) {
    const host = ctx.main.querySelector("#chatPet");
    if (!host) return;
    const frames = ctx.pet || {};
    if (frames[frame]) host.querySelector("#petImg").src = frames[frame];
    if (text) host.querySelector("#petText").textContent = text;
    const hintEl = host.querySelector("#petHint");
    if (hintEl) { hintEl.hidden = true; hintEl.textContent = ""; }
    const followEl = host.querySelector("#petFollow");
    if (followEl) { followEl.hidden = true; followEl.textContent = ""; }
    host.classList.remove("is-collapsed");
  }
  function endPetParty() {
    petParty = false;
    petPartyTimers.forEach(clearTimeout);
    petPartyTimers = [];
    ctx.main.querySelector("#chatPet")?.classList.remove("is-party");
    renderTaskPet();
  }
  function startPetParty() {
    petParty = true;
    petCombo = 0;
    petLoop?.stop();
    ctx.main.querySelector("#chatPet")?.classList.add("is-party");
    let idx = 0;
    const step = () => {
      if (!petParty) return;
      const track = PARTY_TRACKS[idx % PARTY_TRACKS.length];
      petShowFrame(track, t(PARTY_LINE_KEY[track]));
      idx += 1;
      petPartyTimers.push(setTimeout(step, 780));
    };
    step();
    petPartyTimers.push(setTimeout(endPetParty, 6500));
  }
  function petZoneOf(e) {
    const avatar = ctx.main.querySelector("#petAvatar");
    if (!avatar) return "head";
    const r = avatar.getBoundingClientRect();
    const y = r.height ? (e.clientY - r.top) / r.height : 0.5;
    if (y < 0.35) return "head";
    if (y < 0.68) return "face";
    return "belly";
  }
  function onPetTap(e) {
    if (petTaskPref() === "off" || petParty) return;
    petSleeping = false;
    petLastActive = Date.now();
    petCombo += 1;
    if (petComboTimer) clearTimeout(petComboTimer);
    petComboTimer = setTimeout(() => { petCombo = 0; }, 2200);
    if (petCombo >= 6) { startPetParty(); return; }
    petLoop?.stop();
    let frame = "wave";
    let line = t("pet.pat");
    if (petCombo === 3) {
      frame = "cheer";
      line = t("pet.cheer");
    } else if (petZoneOf(e) === "face") {
      frame = "cheer";
      line = t("pet.cheer");
    } else if (petZoneOf(e) === "belly") {
      frame = "slack";
      line = t("pet.tickle");
    }
    petShowFrame(frame, line);
    petPartyTimers.push(setTimeout(() => { if (!petParty) renderTaskPet(); }, 1200));
  }

  /** 完成态打趣：步数多 / 速度快 / 普通三档；相邻两次不重复同一句。 */
  function doneQuip(steps, secs) {
    if (steps >= 5) return t("pet.quip.many", { n: steps });
    if (secs && parseFloat(secs) <= 10) return t("pet.quip.fast");
    const pool = ["pet.quip.done1", "pet.quip.done2", "pet.quip.done3"];
    let idx = Math.floor(Math.random() * pool.length);
    if (pool[idx] === lastQuipKey) idx = (idx + 1) % pool.length;
    lastQuipKey = pool[idx];
    return t(lastQuipKey);
  }

  /** 装扮只挂在真实场景/模式上：场景探测域优先，其次本轮模式；取不到不装扮。 */
  const PET_OUTFITS = {
    road: '<path d="M4 14a8 8 0 0 1 16 0Z"/><path d="M3 14h18M12 6V4"/>',
    rail: '<path d="M6 21V4"/><path d="M6 5h11l-3 4 3 4H6"/>',
    indoor: '<path d="M13 4l7 7-3 3-7-7Z"/><path d="M10 7 4 13l3 3 6-6"/>',
    stats: '<rect x="4" y="4" width="16" height="16" rx="2"/><path d="M8 9h8M8 13h5"/>',
    watch: '<path d="M4 15 15 4l3 3L7 18Z"/><path d="M7 18l-3 3M12 15l3 3"/>',
  };
  function petOutfitKind(entry) {
    const meta = activeVideoId ? videoMeta.get(activeVideoId) : null;
    const domain = meta?.media_meta?.scene_probe?.domain || "";
    if (domain === "road_traffic") return "road";
    if (domain === "rail_transit") return "rail";
    if (domain && domain.startsWith("indoor")) return "indoor";
    const mode = entry?.requestedMode || "";
    if (mode === "statistics") return "stats";
    if (mode === "monitoring") return "watch";
    return "";
  }

  /** 任务页桌宠：姿态与播报只取真实任务状态/步数/耗时；无任务或开关关闭时不渲染。 */
  function renderTaskPet() {
    const host = ctx.main.querySelector("#chatPet");
    if (!host) return;
    if (petParty) return;
    if (petTaskPref() === "off") { host.hidden = true; return; }
    const entry = latestTaskEntry();
    if (!entry && !thinking) { host.hidden = true; return; }

    let state = "idle";
    let statusKey = "done";
    if (thinking) { state = "work"; statusKey = "running"; }
    if (entry) {
      if (entry.kind === "reasoning") {
        const st = entry.status || "completed";
        if (["queued", "waiting_index"].includes(st)) { state = "tilt"; statusKey = "queued"; }
        else if (["running", "awaiting_confirmation", "cancelling"].includes(st)) { state = "work"; statusKey = "running"; }
        else if (["degraded", "partial"].includes(st)) { state = "tilt"; statusKey = "partial"; }
        else if (["failed", "cancelled"].includes(st)) { state = "tilt"; statusKey = "failed"; }
        else { state = "cheer"; statusKey = "done"; }
      } else {
        const ps = entry.pipeline?.status || "";
        if (ps === "running" || ps === "queued") { state = "work"; statusKey = ps; }
        else if (ps === "failed") { state = "tilt"; statusKey = "failed"; }
        else { state = "cheer"; statusKey = "done"; }
      }
    }

    // 每完成一个任务记一次亲密度（仅本机），同一任务不重复计。
    if (statusKey === "done" && entry) {
      const affKey = entry.taskId || entry.runId || "";
      if (affKey && affKey !== petAffinityTask()) {
        setPetAffinityTask(affKey);
        addPetAffinity(1);
      }
    }

    let steps = 0;
    let secs = "";
    for (let i = messages.length - 1; i >= 0; i -= 1) {
      const cm = messages[i].payload?.chat;
      if (cm) {
        const tools = cm.tool_trace || [];
        steps = Number.isFinite(Number(cm.tool_trace_total))
          ? Math.max(tools.length, Number(cm.tool_trace_total))
          : tools.length;
        secs = cm.latency_ms ? Math.max(0.1, cm.latency_ms / 1000).toFixed(1) : "";
        break;
      }
    }

    // 活跃状态刷新计时；完成/失败后从此刻起开始计静置。
    if (thinking || statusKey === "running" || statusKey === "queued") {
      petLastActive = Date.now();
      petSleeping = false;
    }

    let text;
    let hint = "";
    let follow = "";
    if (statusKey === "queued") {
      text = Math.random() < 0.5 ? t("pet.task.queued") : t("pet.task.queued2");
    } else if (statusKey === "running") {
      text = steps > 0
        ? t("pet.task.runningSteps", { n: steps })
        : (Math.random() < 0.5 ? t("pet.task.running") : t("pet.task.running2"));
    } else if (statusKey === "partial") {
      text = t("pet.task.partial");
      hint = t("pet.hint.review");
    } else if (statusKey === "failed") {
      text = t("pet.task.failed");
      hint = t("pet.hint.retry");
    } else {
      text = steps > 0 && secs ? t("pet.task.doneSteps", { n: steps, s: secs }) : t("pet.task.done");
      hint = doneQuip(steps, secs);
      follow = t("pet.hint.followup");
    }

    // 静置休眠：非活跃、无 party 时切到 slack 帧，点一下唤醒。
    if (petSleeping && !thinking && statusKey !== "running" && statusKey !== "queued") {
      state = "slack";
      hint = t("pet.sleep");
      follow = "";
    }

    const frames = ctx.pet || {};
    const img = host.querySelector("#petImg");
    if (!petLoop) petLoop = createPetLoop(img, frames);
    if (petSleeping) {
      petLoop.stop();
      if (frames.slack) img.src = frames.slack;
    } else {
      petLoop.start(state);
    }
    img.alt = t("pet.name");
    const avatar = host.querySelector("#petAvatar");
    const titleText = `${t("pet.name")} · ${t(petTitleKey(petAffinity()))}`;
    avatar.title = titleText;
    avatar.setAttribute("aria-label", titleText);
    const dot = host.querySelector("#petDot");
    dot.className =
      "chat-pet-dot " +
      (statusKey === "running" || statusKey === "queued" ? "warn" : statusKey === "failed" ? "bad" : "ok");
    const outfitEl = host.querySelector("#petOutfit");
    const outfit = petOutfitKind(entry);
    if (outfit && PET_OUTFITS[outfit]) {
      outfitEl.hidden = false;
      outfitEl.title = t(`pet.outfit.${outfit}`);
      outfitEl.innerHTML = `<svg viewBox="0 0 24 24" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${PET_OUTFITS[outfit]}</svg>`;
    } else {
      outfitEl.hidden = true;
      outfitEl.innerHTML = "";
    }
    host.querySelector("#petText").textContent = text;
    const hintEl = host.querySelector("#petHint");
    hintEl.hidden = !hint;
    hintEl.textContent = hint || "";
    const followEl = host.querySelector("#petFollow");
    followEl.hidden = !follow;
    followEl.textContent = follow || "";

    // 新一轮运行自动展开播报；完成/失败后允许用户收起。
    if (statusKey === "running" || statusKey === "queued") petCollapsed = false;
    host.classList.toggle("is-collapsed", petCollapsed);
    host.hidden = false;
  }

  /** 对话顶部的任务条：长对话里始终能看到这次分析的工作台/报告入口。 */
  function renderTaskbar() {
    const host = document.getElementById("taskbar");
    if (!host) return;
    const entry = latestTaskEntry();
    if (!entry) {
      host.hidden = true;
      host.innerHTML = "";
      return;
    }
    if (entry.kind === "reasoning") {
      const st = entry.status || "completed";
      const statusKey =
        st === "running" || st === "awaiting_confirmation" || st === "waiting_index"
          ? "running"
          : st === "queued"
            ? "queued"
            : st === "cancelling"
              ? "cancelling"
              : st === "degraded"
                ? "degraded"
                : st === "cancelled"
                  ? "cancelled"
                  : st === "failed"
                    ? "failed"
                    : "done";
      const dot = ["running", "queued", "cancelling", "degraded"].includes(statusKey)
        ? "warn"
        : ["failed", "cancelled"].includes(statusKey)
          ? "bad"
          : "ok";
      host.hidden = false;
      const vidTitle = activeVideoId ? videoLabel(activeVideoId) : "";
      const modeLabel =
        vidTitle ||
        (entry.requestedMode === "deep" ? t("chat.taskbar.reasoning") : t("chat.taskbar.videoAnalysis"));
      host.innerHTML = `
        <span class="dot-pill"><span class="dot ${dot}"></span>${esc(t(`chat.taskbar.${statusKey}`))}</span>
        <span class="taskbar-label" title="${esc(entry.runId)}">${esc(modeLabel)}</span>
        <span class="spacer"></span>
        <button type="button" class="btn sm ghost" data-open-run="${esc(entry.runId)}">${icon("eye", { size: 14 })}${esc(t("chat.openReasoning"))}</button>`;
      return;
    }
    const { taskId, report, pipeline } = entry;
    const ready = !!report || !!pipeline?.report_ready;
    const status = pipeline?.status || (ready ? "succeeded" : "");
    const statusKey =
      status === "running"
        ? "running"
        : status === "queued"
          ? "queued"
          : status === "failed"
            ? "failed"
            : "done";
    const dot =
      statusKey === "running" || statusKey === "queued" ? "warn" : statusKey === "failed" ? "bad" : "ok";
    host.hidden = false;
    host.innerHTML = `
      <span class="dot-pill"><span class="dot ${dot}"></span>${esc(t(`chat.taskbar.${statusKey}`))}</span>
      <span class="hint">${esc(t("chat.taskbar.label"))}</span>
      <span class="mono hint">${esc(taskId)}</span>
      <span class="spacer"></span>
      <a class="btn sm" href="analysis.html?id=${encodeURIComponent(taskId)}">${esc(t("chat.taskbar.workbench"))}</a>
      ${ready ? `<a class="btn sm primary" href="report.html?id=${encodeURIComponent(taskId)}">${icon("report", { size: 14 })}${esc(t("chat.taskbar.report"))}</a>` : ""}`;
  }

  /* ------------------------------------------------------------ 加载 / 轮询 */
  function messageSignature(list) {
    // 轮询时消息**条数**通常不变（同一个 turn 的阶段卡/实时思考步在原地更新），只比条数会漏掉
    // 阶段变化——这里把会变的进度与实时步骤字段纳入签名。
    return JSON.stringify(
      (list || []).map((m) => ({
        id: m.id,
        text: m.text,
        run_id: m.payload?.run_id || "",
        execution_status: m.payload?.execution_status || "",
        answer_version: m.payload?.answer_version || 0,
        progress: (m.payload?.progress_steps || []).map((s) => [s.id, s.status, s.detail_zh, s.latency_ms]),
        thinking_n: (m.payload?.thinking_steps || []).length,
        cards: (m.payload?.cards || []).filter(Boolean).map((c) => ({
          type: c.type,
          status: c.status,
          stage: c.stage,
          percent: c.percent,
          elapsed_s: c.elapsed_s,
          cost: c.cost,
          stages: (c.stages || []).map((s) => [s.key, s.state, s.duration_s]),
        })),
      })),
    );
  }

  // A3 计划卡在消息里是静态快照（plan.status=awaiting_confirmation），确认并执行完后
  // 卡片还挂着"确认执行"按钮，用户看不到结果入口。这里按 run 的实时状态回填卡片。
  const planCardCache = new Map(); // plan_id -> {status, taskId} | null

  async function hydratePlanCards() {
    const cards = [...ctx.main.querySelectorAll('[data-card="confirmation"]')];
    for (const el of cards) {
      const planId = el.dataset.planId || "";
      if (!planId) continue;
      let cached = planCardCache.get(planId);
      if (cached === undefined) {
        const msg = messages.find((m) => {
          const pl = m.payload || {};
          return (pl.plan?.plan_id || pl.confirmation?.plan_id) === planId;
        });
        const runId = msg?.payload?.run_id || "";
        if (!runId) {
          planCardCache.set(planId, null);
          continue;
        }
        try {
          const d = await getAgentRun(runId);
          const run = d?.run || {};
          const status = String(run.status || "");
          cached =
            status && status !== "awaiting_confirmation"
              ? { status, taskId: String(run.task_id || ""), runId }
              : null;
        } catch {
          cached = null;
        }
        planCardCache.set(planId, cached);
      }
      if (!cached) continue;
      const actions = el.querySelector(".event-actions");
      if (!actions) continue;
      const running = ["queued", "running", "cancelling"].includes(cached.status);
      const key =
        cached.status === "failed" ? "chat.planFailed" : running ? "chat.planRunning" : "chat.planDone";
      const dot = cached.status === "failed" ? "bad" : running ? "warn" : "ok";
      actions.innerHTML =
        `<span class="dot-pill"><span class="dot ${dot}"></span>${esc(t(key))}</span>` +
        (cached.taskId
          ? `<a class="btn sm primary" href="report.html?id=${encodeURIComponent(cached.taskId)}">${icon("report", { size: 13 })}${esc(t("chat.viewReport"))}</a>`
          : "") +
        `<button type="button" class="btn sm" data-open-run="${esc(cached.runId)}">${icon("eye", { size: 13 })}${esc(t("chat.openReasoning"))}</button>`;
    }
  }

  async function load({ silent = false } = {}) {
    try {
      const d = await getConversation(convId);
      conv = d.conversation;
      const prevSig = lastSig;
      messages = d.messages || [];
      if (!effortInitialized && messages.length) {
        effortInitialized = true;
        const lastEffort = [...messages]
          .reverse()
          .find((m) => m.role === "user" && EFFORTS.includes(m.payload?.effort))?.payload?.effort;
        if (lastEffort) setEffortLevel(lastEffort);
      }
      await refreshVideoContext(messages);
      lastSig = messageSignature(messages);
      // 用户正在上翻阅读时不抢滚动：renderFlow 内部按 stick 判断
      if (!silent || lastSig !== prevSig) {
        renderFlow();
        hydratePlanCards().catch(() => {});
      }
      ctx.setTitle(conv.title || t("chat.newTitle"), "");
      const hasActiveReasoning = messages.some((m) =>
        ["queued", "running", "cancelling", "awaiting_confirmation", "waiting_index"].includes(
          m.payload?.execution_status,
        ),
      );
      const isRunning = Boolean(d.running || hasActiveReasoning);
      const latestEntry = latestTaskEntry();
      const latestRunMsg =
        latestEntry?.kind === "reasoning"
          ? messages.find((m) => m.payload?.run_id === latestEntry.runId)
          : null;
      const isDeepWorkbenchRun = Boolean(
        latestRunMsg?.payload?.requested_mode === "deep" ||
        latestRunMsg?.payload?.answer?.reasoning_trace ||
        ["queued", "running"].includes(latestRunMsg?.payload?.execution_status),
      );
      if (latestEntry?.kind === "reasoning" && !reasoningRestoreClosed && isDeepWorkbenchRun) {
        if (
          !activeReasoningRunId &&
          (latestRunMsg?.payload?.requested_mode === "deep" || hasActiveReasoning)
        ) {
          openReasoning(latestEntry.runId);
        } else if (activeReasoningRunId && lastSig !== prevSig) {
          reasoningWorkbench?.refresh();
        }
      }
      if (lastRunning !== isRunning) {
        lastRunning = isRunning;
        ctx.refreshRail(convId); // 左栏的"进行中/已完成"跟着任务状态走
      }
      schedule(isRunning, hasActiveReasoning);
      return d;
    } catch (err) {
      if (!silent) {
        inner.innerHTML = notice(
          `${esc(t("chat.loadFailed"))}：${esc(err && err.message ? err.message : String(err))}
          ${err && err.requestId ? `<span class="mono"> · ${esc(err.requestId)}</span>` : ""}`,
          "bad",
        );
      }
      schedule(false);
      throw err;
    }
  }

  function schedule(running, fast = false) {
    if (timer) {
      clearInterval(timer);
      timer = null;
    }
    if (!running) return;
    timer = setInterval(
      () => {
        if (document.hidden) return;
        load({ silent: true }).catch(() => {});
      },
      fast ? 1000 : CHAT_POLL_MS,
    );
  }

  /* ------------------------------------------------------------ 发送 */
  async function doSend() {
    const text = input.value.trim();
    if (!text && !attachFiles.length) {
      input.focus();
      ctx.notice(esc(t("chat.needText")), "warn");
      return;
    }
    if (!live) {
      ctx.notice(esc(t("chat.offline", { mode: Store.mode })), "warn");
      return;
    }
    // “打开/显示 AR HUD”是 UI 指令，不是视频内容问题；不要把 HUD 当成画面里要找的物体。
    if (/AR\s*HUD/i.test(text) && /(打开|显示|切到|切换|看看|标识|工作台|你还是)/i.test(text)) {
      const runId = latestReasoningRunId();
      if (runId) {
        openReasoning(runId, { focusHud: true });
        input.value = "";
        autosize();
        return;
      }
      ctx.notice(esc(t("chat.arHudNoRun")), "warn");
      return;
    }
    if (busy) return;
    busy = true;
    thinking = true;
    stick = true;
    const sendStart = Date.now();
    // 快照本轮要发送的附件：上传期间用户新拖入的文件留到下一轮，不被本轮清空误伤。
    const batch = [...attachFiles];
    optimisticStage = {
      label: batch.length ? t("chat.thinking.uploadingStage", { pct: 0 }) : t("chat.thinking.liveTitle"),
      detail: t("chat.thinking.dispatchStage"),
      startedAtMs: sendStart,
    };
    sendBtn.disabled = true;
    renderFlow();

    // 附件逐个上传（进度可见），再发消息；任一步失败都不清空输入与附件。
    // turnNewIds = 本轮新上传（含上次失败重试复用）的全部 video id，发送时显式携带。
    const turnNewIds = [];
    try {
      if (batch.length) {
        up.style.display = "block";
        const total = batch.length;
        for (let i = 0; i < total; i += 1) {
          const file = batch[i];
          let id = uploadedFileIds.get(file);
          if (!id) {
            let v;
            try {
              v = await uploadVideo(file, {
                onResume: () => {
                  ctx.notice(esc(t("chat.uploadResume", { name: file.name || "" })), "info");
                },
                onProgress: (pct) => {
                  // 总进度 = 已完成文件 + 当前文件百分比；N=1 时与旧单文件口径一致。
                  const overall = Math.round(((i + pct / 100) / total) * 100);
                  upBar.style.width = overall + "%";
                  up.title =
                    total === 1
                      ? t("chat.uploading", { pct })
                      : t("chat.uploadingMulti", { i: i + 1, n: total, pct });
                  optimisticStage = {
                    label:
                      total === 1
                        ? t("chat.thinking.uploadingStage", { pct })
                        : t("chat.thinking.uploadingStageMulti", { i: i + 1, n: total, pct }),
                    detail: file.name || "",
                    startedAtMs: sendStart,
                  };
                  const titleEl = flow.querySelector(".think-panel .think-title");
                  if (titleEl) titleEl.textContent = optimisticStage.label;
                },
              });
            } catch (err) {
              // 部分失败：失败文件与后续文件留在附件列表；已成功的记入 uploadedFileIds，
              // 重试不重复上传。错误信息带上文件名，便于定位是哪一路失败。
              if (err && typeof err === "object") {
                err.message = t("chat.uploadFailedFile", {
                  name: file.name || "",
                  reason: err.message || String(err),
                });
              }
              throw err;
            }
            id = v.id;
            uploadedFileIds.set(file, id);
            videoMeta.set(v.id, v);
          }
          turnNewIds.push(id);
        }
        // 全部上传完成（或重试全部命中缓存）：进度条补满。
        upBar.style.width = "100%";
        // 下拉按选择顺序登记全部新视频；首路作为当前视频（N=1 与旧行为一致）。
        conversationVideos = [
          ...turnNewIds.map((id) => ({ id, name: videoMeta.get(id)?.name || "" })),
          ...conversationVideos.filter((item) => !turnNewIds.includes(item.id)),
        ];
        activeVideoId = turnNewIds[0];
        renderVideoContext();
      }
      optimisticStage = {
        label: t("chat.thinking.liveTitle"),
        detail: t("chat.thinking.dispatchStage"),
        startedAtMs: sendStart,
      };
      renderFlow();
      // 055 FR-001：本轮新上传的全部 id 显式发送（多路进同一会话范围）。
      // 无新上传时沿用旧逻辑：用户切到较旧视频才显式指定，否则交给服务端按会话
      // 继承上一轮完整集合（context_video_ids），避免每条追问重复挂附件卡。
      const targetVideoIds = turnNewIds.length
        ? [...new Set(turnNewIds)]
        : activeVideoId && conversationVideos[0]?.id !== activeVideoId
          ? [activeVideoId]
          : [];
      const hasVideoForTurn = Boolean(turnNewIds.length || activeVideoId || conversationVideos.length > 0);
      const res = await agentChat(
        {
          text,
          video_ids: targetVideoIds,
          conversation_id: convId,
          mode: "auto",
          effort: effortLevel,
          respond_async: hasVideoForTurn,
          model_profile_id: profileId || undefined,
          model: modelId || undefined,
          context: lastTaskContext(),
        },
        { asyncVideo: hasVideoForTurn },
      );
      optimisticStage = null;
      messages = [...messages, ...(res.messages || [])];
      input.value = "";
      autosize();
      // 发送成功才清空本轮附件与上传缓存；上传期间新加的文件保留。
      attachFiles = attachFiles.filter((f) => !batch.includes(f));
      batch.forEach((f) => uploadedFileIds.delete(f));
      if (fileInput) fileInput.value = "";
      renderAttach();
      stick = true;
      thinking = false;
      renderFlow();
      up.style.display = "none";
      upBar.style.width = "0%";
      const runId = res.run_id || res.run?.run_id || res.reasoning?.run_id || res.result?.run?.run_id || "";
      if (runId && res.executed_mode === "deep") {
        openReasoning(runId);
        schedule(true, true);
      } else if (res.execution_status === "running" || res.execution_status === "queued") {
        schedule(true, true);
      }
      await load({ silent: true });
      ctx.refreshRail(convId);
    } catch (err) {
      ctx.notice(
        `${esc(err && err.message ? err.message : String(err))}
        ${err && err.requestId ? `<span class="mono"> · ${esc(err.requestId)}</span>` : ""}`,
        "bad",
      );
    } finally {
      busy = false;
      thinking = false;
      optimisticStage = null;
      sendBtn.disabled = false;
      renderFlow();
    }
  }
  sendBtn.onclick = doSend;
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      doSend();
    }
  });
  flow.addEventListener("keydown", (e) => {
    if (e.key !== "Enter" && e.key !== " ") return;
    const playBtn = e.target.closest("[data-play-video]");
    if (playBtn) {
      e.preventDefault();
      openVideo(playBtn.dataset.playVideo);
    }
  });

  flow.addEventListener(
    "toggle",
    (e) => {
      const det = e.target;
      if (!(det instanceof HTMLDetailsElement)) return;
      const key = det.dataset.thinkId;
      if (!key) return;
      if (det.classList.contains("is-running")) {
        if (det.open) closedRunningThinkKeys.delete(key);
        else closedRunningThinkKeys.add(key);
      } else {
        if (det.open) openThinkKeys.add(key);
        else openThinkKeys.delete(key);
      }
    },
    true,
  );

  /* ------------------------------------------------------------ 卡片交互 */
  ctx.main.querySelector("#taskbar")?.addEventListener("click", (e) => {
    const hudBtn = e.target.closest("[data-open-hud]");
    if (hudBtn) {
      openReasoning(hudBtn.dataset.openHud, { focusHud: true });
      return;
    }
    const runBtn = e.target.closest("[data-open-run]");
    if (runBtn) openReasoning(runBtn.dataset.openRun);
  });

  // 任务页桌宠：气泡收起只隐藏播报；点头像进入对应推理工作台/任务页。
  ctx.main.querySelector("#petBubbleClose")?.addEventListener("click", (e) => {
    e.stopPropagation();
    petCollapsed = true;
    ctx.main.querySelector("#chatPet")?.classList.add("is-collapsed");
  });
  ctx.main.querySelector("#petAvatar")?.addEventListener("click", onPetTap);

  // 静置 4 分钟进入休眠；新一轮运行或点击会唤醒。
  petSleepTimer = setInterval(() => {
    if (petParty || petTaskPref() === "off" || thinking) return;
    const host = ctx.main.querySelector("#chatPet");
    if (!host || host.hidden) return;
    if (Date.now() - petLastActive > 240_000 && !petSleeping) {
      petSleeping = true;
      renderTaskPet();
    }
  }, 30_000);

  flow.addEventListener(
    "load",
    (e) => {
      const img = e.target;
      if (img instanceof HTMLImageElement && img.classList.contains("attach-poster-img")) {
        img.closest(".attach-poster-frame")?.classList.add("is-loaded");
      }
    },
    true,
  );

  flow.addEventListener(
    "error",
    (e) => {
      const img = e.target;
      if (img instanceof HTMLImageElement && img.classList.contains("attach-poster-img")) {
        img.style.display = "none";
        img.closest(".attach-poster-frame")?.classList.remove("is-loaded");
      }
    },
    true,
  );

  flow.addEventListener("click", async (e) => {
    const playBtn = e.target.closest("[data-play-video]");
    if (playBtn) {
      openVideo(playBtn.dataset.playVideo);
      return;
    }
    const hudBtn = e.target.closest("[data-open-hud]");
    if (hudBtn) {
      openReasoning(hudBtn.dataset.openHud, { focusHud: true });
      return;
    }
    const runBtn = e.target.closest("[data-open-run]");
    if (runBtn) {
      openReasoning(runBtn.dataset.openRun);
      return;
    }
    const sessionBtn = e.target.closest("[data-open-session]");
    if (sessionBtn) {
      openSessionDossier(sessionBtn.dataset.openSession, sessionBtn.dataset.sessionRun || "");
      return;
    }
    // 引用“定位”：跳到该消息对应运行的工作台，并把播放器定位到引用时刻
    const citeBtn = e.target.closest("[data-seek-cite]");
    if (citeBtn) {
      const runId = citeBtn.closest(".msg-agent")?.dataset.run || "";
      if (runId) openReasoning(runId, { seekTime: citeBtn.dataset.seekCite });
      return;
    }
    const frameHudBtn = e.target.closest("[data-seek-hud]");
    if (frameHudBtn) {
      const runId = frameHudBtn.closest(".msg-agent")?.dataset.run || "";
      if (runId) openReasoning(runId, { seekTime: frameHudBtn.dataset.seekHud, focusHud: true });
      return;
    }
    const boxToggleBtn = e.target.closest("[data-toggle-all-boxes]");
    if (boxToggleBtn) {
      const wrap = boxToggleBtn.closest(".ans-frames");
      if (wrap) {
        const nextHidden = wrap.dataset.boxesHidden === "1" ? "0" : "1";
        wrap.dataset.boxesHidden = nextHidden;
        boxToggleBtn.textContent = nextHidden === "1" ? t("card.showBoxes") : t("card.hideBoxes");
      }
      return;
    }
    // 表头排序
    const th = e.target.closest("th[data-sort-key]");
    if (th) {
      const table = th.closest("table");
      const cardEl = th.closest('[data-card="table"]');
      const card = tables.get(cardEl?.dataset.key);
      const dir = th.dataset.dir === "asc" ? "desc" : "asc";
      th.dataset.dir = dir;
      sortTable(table, th.dataset.sortKey, th.dataset.sortType, dir);
      return;
    }
    // CSV
    const csvBtn = e.target.closest('[data-act="csv"]');
    if (csvBtn) {
      const cardEl = csvBtn.closest('[data-card="table"]');
      const card = tables.get(cardEl?.dataset.key);
      if (card) downloadCsv(`candidates_${card.task_id}.csv`, tableToCsv(card));
      return;
    }
    // 并入报告
    const mergeBtn = e.target.closest('[data-act="merge"]');
    if (mergeBtn) {
      const cardEl = mergeBtn.closest('[data-card="table"]');
      const card = tables.get(cardEl?.dataset.key);
      if (!card || merged.has(card.task_id)) return;
      mergeBtn.disabled = true;
      try {
        await appendReport(card.task_id, (LANG === "en" ? card.title_en : card.title_zh) || "candidates", {
          columns: card.columns,
          rows: card.rows,
        });
        merged.add(card.task_id);
        mergeBtn.textContent = t("chat.merged");
        mergeBtn.classList.remove("primary");
      } catch (err) {
        mergeBtn.disabled = false;
        ctx.notice(
          `${esc(t("chat.mergeFailed"))}：${esc(err && err.message ? err.message : String(err))}`,
          "bad",
        );
      }
      return;
    }
    // 011 计划确认：确认前不创建任务；确认后才走平台提交
    const confirmBtn = e.target.closest('[data-act="confirm-plan"]');
    if (confirmBtn) {
      const planId = confirmBtn.dataset.planId || "";
      const token = confirmBtn.dataset.token || "";
      if (!planId || !token) return;
      confirmBtn.disabled = true;
      try {
        const r = await confirmAgentPlan(planId, token, profileId || "");
        const cardEl = confirmBtn.closest('[data-card="confirmation"]');
        if (cardEl)
          cardEl.querySelectorAll("button").forEach((b) => {
            b.disabled = true;
          });
        confirmBtn.textContent = t("card.confirmed");
        if (r.task && r.task.id) {
          ctx.notice(esc(t("chat.planConfirmed", { task: r.task.id })), "ok");
        } else if (r.execution) {
          ctx.notice(
            esc(
              t("chat.planUnavailable", {
                reason: r.execution.message || r.execution.reason || "",
              }),
            ),
            "warn",
          );
        }
        await load({ silent: true });
      } catch (err) {
        confirmBtn.disabled = false;
        ctx.notice(
          esc(
            t("chat.planConfirmFailed", {
              reason: err && err.message ? err.message : String(err),
            }),
          ),
          "bad",
        );
      }
      return;
    }
    const cancelBtn = e.target.closest('[data-act="cancel-plan"]');
    if (cancelBtn) {
      const cardEl = cancelBtn.closest('[data-card="confirmation"]');
      if (cardEl)
        cardEl.querySelectorAll("button").forEach((b) => {
          b.disabled = true;
        });
      return;
    }
    // 追问选项
    const opt = e.target.closest("[data-option]");
    if (opt) {
      const cardEl = opt.closest('[data-card="ask"]');
      const card = asks.get(cardEl?.dataset.key);
      const option = opt.dataset.option;
      if (option === "upload_video") {
        fileInput.click();
        return;
      }
      if (option === "browse_library") {
        location.href = "history.html";
        return;
      }
      if (option === "export") {
        location.href = `/api/tasks/${encodeURIComponent(card?.task_id || "")}/export/evidence`;
        return;
      }
      if (!DISPO.includes(option)) return;
      const eventId = card?.event_id || "";
      if (!eventId) {
        ctx.notice(esc(t("chat.askNoEvent")), "warn");
        return;
      }
      opt.disabled = true;
      try {
        const r = await answerMessage(convId, cardEl.dataset.messageId, {
          option,
          task_id: card.task_id,
          event_id: eventId,
        });
        if (r.message) messages = [...messages, r.message];
        await load({ silent: true });
      } catch (err) {
        opt.disabled = false;
        ctx.notice(`${esc(err && err.message ? err.message : String(err))}`, "bad");
      }
    }
  });

  await load();
  input.focus();
}
