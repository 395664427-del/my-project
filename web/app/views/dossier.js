/* ============================================================================
   055 T048 区域案卷视图（US5 · FR-020–026）
   - 多视频选择（≤8）→ 统一 Agent 入口异步受理（202 + 轮询，长视频不 120s 同步阻塞）
   - 运行终态后取 investigation_id → POST /api/regions/fuse（确定性归约，零模型调用）
   - 渲染：墙钟时间线 / 融合事件（结论三态 + 独立佐证计数 + 证据三元组）/
     跨源候选（恒「外观相似≠身份确认」）/ 逐源六分区覆盖 / 区域缺口 / 未解释时段 /
     成本双账 / 已知局限（缺三元组事件只进局限，不进正文）
   - 只读入口：?investigation=<id> → GET /api/regions/dossier/{id}；可重新融合
   纪律：
   - 候选关联恒显式「非身份确认」红线；缺字段不伪造渲染（null 显示"未知"，不当 0）；
   - 后端未就绪的字段（逐源覆盖/成本）如实标注"未提供"，不冒充已覆盖/零成本。
   ========================================================================== */
import { t, registerDict, LANG } from "../i18n.js?v=20261028a";
import {
  Store, listVideos, listRegionGroups, getRegionDossier, fuseRegion,
  createConversation, getConversation, agentChat, getAgentRun, cancelReasoningRun,
} from "../api.js?v=20261123a";
import { esc, icon, pill, card, notice, pageHead } from "../ui.js";

registerDict({
  zh: {
    "dossier.title": "区域案卷",
    "dossier.sub": "多路联合勘查：墙钟时间线 · 融合事件 · 跨源候选 · 逐源覆盖 · 成本双账；不做身份确认",
    "dossier.pick": "选择视频（至少两段，最多 8 路）",
    "dossier.query": "可选：区域问题（如“这个区域有没有异常/闯入/拥堵”）",
    "dossier.run": "开始区域勘查",
    "dossier.running": "勘查进行中…",
    "dossier.needTwo": "请至少选择两段视频。",
    "dossier.dev": "当前是只读/演示数据面，区域勘查需要平台后端。",
    "dossier.failed": "调查失败：{reason}",
    "dossier.timeline": "墙钟时间线",
    "dossier.links": "跨源候选（外观相似≠身份确认）",
    "dossier.gaps": "区域覆盖缺口",
    "dossier.unexplained": "未解释时段",
    "dossier.limits": "已知局限",
    "dossier.noTimeline": "没有已分析事件；这不等于“无异常”。",
    "dossier.noLinks": "没有检索到跨视频候选；这不等于不存在关联。",
    "dossier.redline": "候选关联只代表外观相似，不能用于身份确认或责任认定（candidate_only=true / identity_claim=false）。",
    "dossier.alignment": "对齐方式",
    "dossier.time": "时间",
    "dossier.video": "视频",
    "dossier.event": "事件",
    "dossier.group": "区域组（可选）",
    "dossier.groupNone": "不指定（临时源集合）",
    "dossier.groupHint": "选择已登记的区域组后，融合使用该组的拓扑边与机位登记；未登记拓扑不硬拒（unknown）。",
    "dossier.effort": "勘查投入度",
    "dossier.effort.medium": "Medium · 快速",
    "dossier.effort.high": "High · 深度",
    "dossier.effort.max": "Max · 极致",
    "dossier.effortHint": "投入度投影预算/密度/并发；长视频走异步受理 + 轮询，不会 120s 同步超时。",
    "dossier.defaultQuery": "这个区域这几路画面里有没有异常？请给出区域级联合结论。",
    "dossier.phase.accept": "受理中…",
    "dossier.phase.poll": "勘查进行中（{status}，已等 {s}s）；异步轮询，无需刷新。",
    "dossier.phase.fuse": "确定性融合中（零模型调用）…",
    "dossier.cancel": "取消运行",
    "dossier.cancelled": "已请求取消；运行终态以服务端为准。",
    "dossier.pollTimeout": "轮询超过 {min} 分钟仍未终态；运行 {run} 可能仍在后台继续，可到对话页查看。",
    "dossier.noSession": "本次运行没有产生统一勘查会话（缺 investigation_id），区域融合不可用；以下为后端如实返回的区域摘要，不伪造融合事件。",
    "dossier.openChat": "打开对话",
    "dossier.loadExisting": "读取已有案卷",
    "dossier.investigationId": "勘查 ID（investigation_…）",
    "dossier.load": "读取",
    "dossier.refuse": "重新融合",
    "dossier.readonly": "只读投影（GET /api/regions/dossier）",
    "dossier.status.answered": "已回答",
    "dossier.status.partial": "部分完成",
    "dossier.status.degraded": "降级",
    "dossier.degradedNote": "没有已分析产物；时间线为空不代表没有异常。",
    "dossier.fused": "融合事件",
    "dossier.noFused": "没有已融合事件；这不等于“没有异常”（见局限与覆盖缺口）。",
    "dossier.independent": "独立佐证",
    "dossier.corroborations": "佐证来源",
    "dossier.nonIndependent": "非独立",
    "dossier.independentFlag": "独立",
    "dossier.track.measurement": "测量轨",
    "dossier.track.semantic": "语义轨",
    "dossier.evidence": "证据三元组",
    "dossier.frames": "证据帧",
    "dossier.measurement": "测量",
    "dossier.quotes": "模型原话",
    "dossier.noMeasurement": "无测量",
    "dossier.noQuotes": "无模型原话",
    "dossier.noFrames": "无证据帧",
    "dossier.tripletOk": "三元组齐备",
    "dossier.tripletMissing": "缺证据三元组",
    "dossier.missingTriplet": "缺三元组事件（只进局限，不进正文）",
    "dossier.stale": "已过期 stale",
    "dossier.staleHint": "时钟/拓扑修正后依赖结论标 stale（版本+1）；重新融合可刷新。",
    "dossier.reach": "拓扑可达",
    "dossier.cameras": "机位",
    "dossier.wallRange": "墙钟区间",
    "dossier.localRange": "本路区间",
    "dossier.notAligned": "未做墙钟对齐",
    "dossier.candidateOnly": "恒候选：candidate_only=true / identity_claim=false / 需人工复核；外观相似≠身份确认。",
    "dossier.calibrated": "未标定（calibrated=false，omni_v1 非 re-ID 空间）",
    "dossier.skipped": "跳过",
    "dossier.skipped.embedding_unusable": "向量不可用（不当“不像”）",
    "dossier.skipped.below_similarity_floor": "低于相似度下限",
    "dossier.skipped.no_appearance_embeddings": "无外观向量",
    "dossier.similarity": "余弦相似度",
    "dossier.coverage": "逐源覆盖（六分区）",
    "dossier.coverageEmpty": "后端未提供逐源覆盖（字段未就绪）；不以 0 冒充，也不把“未提供”写成“未覆盖”。",
    "dossier.part.inspected": "细看",
    "dossier.part.sampled": "抽样",
    "dossier.part.indexed": "仅索引",
    "dossier.part.unseen": "未看",
    "dossier.part.failed": "失败",
    "dossier.part.not_applicable": "不适用",
    "dossier.cost": "成本双账（模型调用 + 本地计算）",
    "dossier.costParent": "父",
    "dossier.costChildren": "逐源",
    "dossier.costEmpty": "后端未提供成本账（字段未就绪）；未知维度保持 null，不以 0 冒充。",
    "dossier.cost.model_calls": "模型调用",
    "dossier.cost.input_tokens": "输入 token",
    "dossier.cost.output_tokens": "输出 token",
    "dossier.cost.cpu_s": "CPU 秒",
    "dossier.cost.wall_s": "墙钟秒",
    "dossier.cost.decoded_frames": "解码帧",
    "dossier.cost.storage_bytes": "存储字节",
    "dossier.cost.balance_state": "余额状态",
    "dossier.cost.queue_wall_s": "排队墙钟秒",
    "dossier.unknown": "未知（null）",
    "dossier.balance.within_limit": "限额内",
    "dossier.balance.near_limit": "接近限额",
    "dossier.balance.exhausted": "已耗尽",
    "dossier.balance.unknown": "未知",
    "dossier.gapKind.unsubmitted": "未提交",
    "dossier.gapKind.child_failed": "子勘查失败",
    "dossier.gapKind.no_artifacts": "无产物",
    "dossier.independentKept": "不合并的独立事件",
    "dossier.zeroModelCalls": "确定性融合归约：零模型调用（model_calls=0）。",
    "dossier.summaryTitle": "区域摘要（后端如实返回）",
    "dossier.sourceCount": "源数",
    "dossier.fusedCount": "融合事件",
    "dossier.confirmedCount": "确认",
    "dossier.corroborationTotal": "独立佐证合计",
    "dossier.staleCount": "过期",
    "dossier.fuseFailed": "融合失败：{reason}；已尝试读取只读案卷。",
    "dossier.needInvestigation": "请填写勘查 ID。",
    "dossier.needSources": "无法重新融合：缺源集合。请选择区域组，或先运行一次勘查。",
    "dossier.maxSources": "最多选择 8 路；超出部分请分批提交（后端对 >8 路会显式声明未提交，不静默丢弃）。",
    "dossier.align.shared": "shared · 共享时基",
    "dossier.align.measured": "measured · 实测偏移",
    "dossier.align.unknown": "unknown · 未知",
    "dossier.verdict.confirmed": "确认",
    "dossier.verdict.suspected": "疑似",
    "dossier.verdict.unreviewed": "未复核",
    "dossier.reach.possible": "可能",
    "dossier.reach.rejected": "拒绝",
    "dossier.reach.unknown": "未知",
    "dossier.runFailed": "勘查失败：{reason}",
    "dossier.acceptFailed": "受理失败：{reason}",
    "dossier.source": "源",
    "dossier.status": "状态",
    "dossier.frameRef": "帧引用",
    "dossier.uncertainty": "不确定度",
    "dossier.declaration": "声明",
    "dossier.camera": "机位",
    "dossier.wallTime": "墙钟时刻",
    "dossier.localTime": "本路时刻",
    "dossier.version": "版本",
  },
  en: {
    "dossier.title": "Region dossier",
    "dossier.sub": "Multi-camera joint investigation: wall-clock timeline · fused events · cross-source candidates · per-source coverage · cost double ledger; no identity confirmation",
    "dossier.pick": "Select videos (at least two, up to 8)",
    "dossier.query": "Optional: region question (e.g. any anomaly/intrusion/congestion here?)",
    "dossier.run": "Run region investigation",
    "dossier.running": "Investigating…",
    "dossier.needTwo": "Select at least two videos.",
    "dossier.dev": "The read-only/demo data plane is active; region investigation needs the platform backend.",
    "dossier.failed": "Investigation failed: {reason}",
    "dossier.timeline": "Wall-clock timeline",
    "dossier.links": "Cross-source candidates (appearance ≠ identity)",
    "dossier.gaps": "Region coverage gaps",
    "dossier.unexplained": "Unexplained periods",
    "dossier.limits": "Known limitations",
    "dossier.noTimeline": "No analyzed events; this is not a 'no anomaly' conclusion.",
    "dossier.noLinks": "No cross-video candidates found; this is not proof of no relationship.",
    "dossier.redline": "Candidate links are appearance similarity only; they cannot be used for identity or fault determination (candidate_only=true / identity_claim=false).",
    "dossier.alignment": "Alignment",
    "dossier.time": "Time",
    "dossier.video": "Video",
    "dossier.event": "Event",
    "dossier.group": "Region group (optional)",
    "dossier.groupNone": "None (ad-hoc source set)",
    "dossier.groupHint": "With a registered group, fusion uses its topology edges and camera registrations; unregistered topology is never hard-rejected (unknown).",
    "dossier.effort": "Effort",
    "dossier.effort.medium": "Medium · fast",
    "dossier.effort.high": "High · deep",
    "dossier.effort.max": "Max · exhaustive",
    "dossier.effortHint": "Effort projects budget/density/concurrency; long videos are accepted async (202) and polled, never a 120s synchronous block.",
    "dossier.defaultQuery": "Any anomalies across these cameras in this region? Give a region-level joint conclusion.",
    "dossier.phase.accept": "Accepting…",
    "dossier.phase.poll": "Investigation running ({status}, {s}s elapsed); async polling, no refresh needed.",
    "dossier.phase.fuse": "Deterministic fusion (zero model calls)…",
    "dossier.cancel": "Cancel run",
    "dossier.cancelled": "Cancellation requested; the terminal state is authoritative on the server.",
    "dossier.pollTimeout": "Polling exceeded {min} minutes without a terminal state; run {run} may still continue in the background — see the conversation.",
    "dossier.noSession": "This run produced no unified investigation session (investigation_id missing); region fusion is unavailable. Below is the region summary exactly as returned by the backend — no fabricated fused events.",
    "dossier.openChat": "Open conversation",
    "dossier.loadExisting": "Load existing dossier",
    "dossier.investigationId": "Investigation ID (investigation_…)",
    "dossier.load": "Load",
    "dossier.refuse": "Re-fuse",
    "dossier.readonly": "Read-only projection (GET /api/regions/dossier)",
    "dossier.status.answered": "Answered",
    "dossier.status.partial": "Partial",
    "dossier.status.degraded": "Degraded",
    "dossier.degradedNote": "No analyzed artifacts; an empty timeline does not mean there are no anomalies.",
    "dossier.fused": "Fused events",
    "dossier.noFused": "No fused events; this is not a 'no anomaly' conclusion (see limitations and coverage gaps).",
    "dossier.independent": "Independent corroboration",
    "dossier.corroborations": "Corroborations",
    "dossier.nonIndependent": "Non-independent",
    "dossier.independentFlag": "Independent",
    "dossier.track.measurement": "Measurement track",
    "dossier.track.semantic": "Semantic track",
    "dossier.evidence": "Evidence triplet",
    "dossier.frames": "Frames",
    "dossier.measurement": "Measurement",
    "dossier.quotes": "Model quotes",
    "dossier.noMeasurement": "No measurement",
    "dossier.noQuotes": "No model quotes",
    "dossier.noFrames": "No evidence frames",
    "dossier.tripletOk": "Triplet complete",
    "dossier.tripletMissing": "Evidence triplet missing",
    "dossier.missingTriplet": "Events missing the triplet (limitations only, never in the body)",
    "dossier.stale": "Stale",
    "dossier.staleHint": "Clock/topology corrections mark dependent conclusions stale (version+1); re-fuse to refresh.",
    "dossier.reach": "Reachability",
    "dossier.cameras": "Cameras",
    "dossier.wallRange": "Wall-clock range",
    "dossier.localRange": "Local range",
    "dossier.notAligned": "No wall-clock alignment",
    "dossier.candidateOnly": "Always candidate: candidate_only=true / identity_claim=false / human review required; appearance similarity is not identity confirmation.",
    "dossier.calibrated": "Uncalibrated (calibrated=false; omni_v1 is not a re-ID space)",
    "dossier.skipped": "Skipped",
    "dossier.skipped.embedding_unusable": "Embedding unusable (not 'dissimilar')",
    "dossier.skipped.below_similarity_floor": "Below similarity floor",
    "dossier.skipped.no_appearance_embeddings": "No appearance embeddings",
    "dossier.similarity": "Cosine similarity",
    "dossier.coverage": "Per-source coverage (six partitions)",
    "dossier.coverageEmpty": "The backend did not provide per-source coverage (field not ready); not faked as 0, and 'not provided' is not written as 'uncovered'.",
    "dossier.part.inspected": "Inspected",
    "dossier.part.sampled": "Sampled",
    "dossier.part.indexed": "Indexed only",
    "dossier.part.unseen": "Unseen",
    "dossier.part.failed": "Failed",
    "dossier.part.not_applicable": "N/A",
    "dossier.cost": "Cost double ledger (model calls + local compute)",
    "dossier.costParent": "Parent",
    "dossier.costChildren": "Per source",
    "dossier.costEmpty": "The backend did not provide the cost ledger (field not ready); unknown dimensions stay null, never faked as 0.",
    "dossier.cost.model_calls": "Model calls",
    "dossier.cost.input_tokens": "Input tokens",
    "dossier.cost.output_tokens": "Output tokens",
    "dossier.cost.cpu_s": "CPU s",
    "dossier.cost.wall_s": "Wall s",
    "dossier.cost.decoded_frames": "Decoded frames",
    "dossier.cost.storage_bytes": "Storage bytes",
    "dossier.cost.balance_state": "Balance state",
    "dossier.cost.queue_wall_s": "Queue wall s",
    "dossier.unknown": "Unknown (null)",
    "dossier.balance.within_limit": "Within limit",
    "dossier.balance.near_limit": "Near limit",
    "dossier.balance.exhausted": "Exhausted",
    "dossier.balance.unknown": "Unknown",
    "dossier.gapKind.unsubmitted": "Not submitted",
    "dossier.gapKind.child_failed": "Child failed",
    "dossier.gapKind.no_artifacts": "No artifacts",
    "dossier.independentKept": "Independent events kept (not merged)",
    "dossier.zeroModelCalls": "Deterministic fusion reducer: zero model calls (model_calls=0).",
    "dossier.summaryTitle": "Region summary (exactly as returned by the backend)",
    "dossier.sourceCount": "Sources",
    "dossier.fusedCount": "Fused events",
    "dossier.confirmedCount": "Confirmed",
    "dossier.corroborationTotal": "Total independent corroboration",
    "dossier.staleCount": "Stale",
    "dossier.fuseFailed": "Fusion failed: {reason}; tried the read-only dossier instead.",
    "dossier.needInvestigation": "Enter an investigation ID.",
    "dossier.needSources": "Cannot re-fuse: no source set. Select a region group, or run an investigation first.",
    "dossier.maxSources": "Select at most 8 sources; submit the rest in another batch (the backend explicitly declares >8 sources as unsubmitted, never silently dropped).",
    "dossier.align.shared": "shared · shared timebase",
    "dossier.align.measured": "measured · measured offset",
    "dossier.align.unknown": "unknown · unknown",
    "dossier.verdict.confirmed": "Confirmed",
    "dossier.verdict.suspected": "Suspected",
    "dossier.verdict.unreviewed": "Unreviewed",
    "dossier.reach.possible": "Possible",
    "dossier.reach.rejected": "Rejected",
    "dossier.reach.unknown": "Unknown",
    "dossier.runFailed": "Investigation failed: {reason}",
    "dossier.acceptFailed": "Acceptance failed: {reason}",
    "dossier.source": "Source",
    "dossier.status": "Status",
    "dossier.frameRef": "Frame ref",
    "dossier.uncertainty": "Uncertainty",
    "dossier.declaration": "Declaration",
    "dossier.camera": "Camera",
    "dossier.wallTime": "Wall clock",
    "dossier.localTime": "Local time",
    "dossier.version": "Version",
  },
});

const lx = (obj) => (obj && (obj[LANG] || obj.zh || obj.en)) || "";
const ALIGN_TONE = { shared: "ok", measured: "ok", unknown: "warn" };
const STATUS_TONE = { confirmed: "ok", suspected: "warn", unreviewed: "grey" };
const VERDICT_TONE = { possible: "ok", rejected: "bad", unknown: "grey" };
const DOSSIER_STATUS_TONE = { answered: "ok", partial: "warn", degraded: "bad" };
const PARTITIONS = ["inspected", "sampled", "indexed", "unseen", "failed", "not_applicable"];
const COST_FIELDS = ["model_calls", "input_tokens", "output_tokens", "cpu_s", "wall_s",
  "decoded_frames", "storage_bytes", "balance_state"];
const POLL_MS = 3000;
const POLL_LIMIT_MS = 40 * 60 * 1000; // 长视频上限：40 分钟轮询，超时如实声明（后台可能仍在跑）
const MAX_SOURCES = 8;

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function alignPill(alignment) {
  const key = `dossier.align.${alignment}`;
  const label = t(key) === key ? String(alignment || "—") : t(key);
  return pill(esc(label), ALIGN_TONE[alignment] || "grey");
}

function statusPill(status) {
  const key = `dossier.status.${status}`;
  const label = t(key) === key ? String(status || "—") : t(key);
  return pill(esc(label), DOSSIER_STATUS_TONE[status] || "grey");
}

/** null/undefined → 「未知（null）」；绝不以 0 冒充。 */
function costCell(value, field = "") {
  if (value === null || value === undefined) return `<span class="muted">${esc(t("dossier.unknown"))}</span>`;
  if (field === "balance_state") {
    const key = `dossier.balance.${value}`;
    return esc(t(key) === key ? String(value) : t(key));
  }
  return esc(String(value));
}

function partitionCell(value) {
  if (value === null || value === undefined) return "—";
  if (typeof value === "number") return `${value}s`;
  if (typeof value === "object") {
    const s = value.seconds ?? value.s;
    const p = value.percent ?? value.pct;
    if (s != null && p != null) return `${s}s · ${p}%`;
    if (s != null) return `${s}s`;
    if (p != null) return `${p}%`;
    return "—";
  }
  return esc(String(value));
}

/** 证据帧引用：只渲染真实存在的字段，缺字段不伪造。 */
function frameRef(f, index) {
  if (!f || typeof f !== "object") return `${t("dossier.frameRef")} #${index + 1}`;
  const parts = [];
  const video = f.source_video_id || f.video_id || "";
  const camera = f.source_camera_id || f.camera_id || "";
  if (video) parts.push(video);
  if (camera) parts.push(camera);
  const t0 = f.t_start ?? f.t ?? f.time_s;
  const t1 = f.t_end;
  if (t0 != null) parts.push(t1 != null ? `${t0}–${t1}s` : `${t0}s`);
  if (f.frame != null) parts.push(`frame ${f.frame}`);
  if (f.path || f.url) parts.push(String(f.path || f.url).split("/").pop());
  return parts.length ? parts.join(" · ") : `${t("dossier.frameRef")} #${index + 1}`;
}

function measurementHtml(m) {
  if (!m || typeof m !== "object" || !Object.keys(m).length) {
    return `<span class="muted">${esc(t("dossier.noMeasurement"))}</span>`;
  }
  const entries = Object.entries(m).slice(0, 8).map(([k, v]) => {
    const val = v !== null && typeof v === "object" ? JSON.stringify(v).slice(0, 120) : String(v);
    return `<span class="mono hint">${esc(k)}=${esc(val)}</span>`;
  });
  return entries.join(" · ");
}

function eventHtml(e) {
  const name = LANG === "en" ? (e.name_en || e.name_zh) : (e.name_zh || e.name_en);
  const evidence = e.evidence || {};
  const frames = Array.isArray(evidence.frames) ? evidence.frames : [];
  const quotes = Array.isArray(evidence.model_quotes) ? evidence.model_quotes : [];
  const measurement = evidence.measurement;
  const tripletOk = frames.length > 0 && measurement && quotes.length > 0;
  const wall = e.wall_start || e.wall_end
    ? `${esc(e.wall_start || "?")} → ${esc(e.wall_end || "?")}`
    : `<span class="muted">${esc(t("dossier.notAligned"))}</span>`;
  const cors = (e.corroborations || []).map((c) => {
    const trackKey = `dossier.track.${c.track}`;
    const track = t(trackKey) === trackKey ? String(c.track || "—") : t(trackKey);
    const ind = c.independent
      ? pill(esc(t("dossier.independentFlag")), "ok")
      : pill(esc(t("dossier.nonIndependent")), "warn");
    const reason = c.non_independent_reason ? ` · ${esc(c.non_independent_reason)}` : "";
    return `<div class="hint">· <span class="mono">${esc(c.source_video_id || "")}</span>
      ${c.source_camera_id ? `(${esc(c.source_camera_id)})` : ""} · ${esc(track)} · ${ind}${reason}
      ${c.source_event_ref ? ` · <span class="mono">${esc(c.source_event_ref)}</span>` : ""}</div>`;
  }).join("");
  const reachKey = `dossier.reach.${e.reachability_verdict}`;
  const reachLabel = t(reachKey) === reachKey ? String(e.reachability_verdict || "unknown") : t(reachKey);
  return `<div style="border:1px solid var(--line);border-radius:10px;padding:12px;margin-bottom:10px;">
    <div class="row wrap" style="gap:8px;align-items:center;">
      <b>${esc(name || e.fused_event_id || "")}</b>
      <span class="mono hint">${esc(e.event_type || "")}</span>
      ${pill(esc(t(`dossier.verdict.${e.status}`) === `dossier.verdict.${e.status}` ? String(e.status || "—") : t(`dossier.verdict.${e.status}`)), STATUS_TONE[e.status] || "grey")}
      ${pill(`${esc(t("dossier.independent"))} ×${esc(String(e.independent_corroboration_count ?? 0))}`, "grey")}
      ${e.stale ? pill(esc(t("dossier.stale")), "warn") : ""}
      ${tripletOk ? pill(esc(t("dossier.tripletOk")), "ok") : pill(esc(t("dossier.tripletMissing")), "warn")}
    </div>
    <div class="hint" style="margin-top:6px;">
      ${esc(t("dossier.cameras"))}: <span class="mono">${esc((e.camera_ids || []).join(", ") || "—")}</span>
      · ${esc(t("dossier.wallRange"))}: ${wall}
      · ±${esc(String(e.uncertainty_s ?? 0))}s
      · ${esc(t("dossier.reach"))}: ${pill(esc(reachLabel), VERDICT_TONE[e.reachability_verdict] || "grey")}
      · v${esc(String(e.version ?? 1))}
    </div>
    <div style="margin-top:8px;">
      <div class="sub-label">${esc(t("dossier.evidence"))}</div>
      <div class="hint">${esc(t("dossier.frames"))} (${frames.length}): ${frames.length
        ? frames.slice(0, 6).map((f, i) => `<span class="mono">${esc(frameRef(f, i))}</span>`).join(" · ")
        : esc(t("dossier.noFrames"))}</div>
      <div class="hint">${esc(t("dossier.measurement"))}: ${measurementHtml(measurement)}</div>
      <div class="hint">${esc(t("dossier.quotes"))}: ${quotes.length
        ? quotes.map((q) => `<div style="margin:2px 0 2px 10px;">“${esc(String(q))}”</div>`).join("")
        : esc(t("dossier.noQuotes"))}</div>
    </div>
    ${cors ? `<div style="margin-top:6px;"><div class="sub-label">${esc(t("dossier.corroborations"))}</div>${cors}</div>` : ""}
    ${e.stale ? `<div class="hint" style="margin-top:6px;">${esc(t("dossier.staleHint"))}</div>` : ""}
  </div>`;
}

function timelineHtml(items, unaligned = []) {
  const rows = (items || []).map((it) => `<tr>
    <td class="mono">${esc(it.source_camera_id || it.source_video_id || "")}</td>
    <td class="mono">${it.local_t_start != null ? `${esc(String(it.local_t_start))}–${esc(String(it.local_t_end ?? "?"))}s` : "—"}</td>
    <td class="mono">${it.wall_start || it.wall_end
      ? `${esc(it.wall_start || "?")} → ${esc(it.wall_end || "?")}`
      : `<span class="muted">${esc(t("dossier.notAligned"))}</span>`}</td>
    <td>${alignPill(it.alignment)}</td>
    <td class="mono">±${esc(String(it.uncertainty_s ?? "—"))}s</td>
    <td class="hint">${esc(lx(it))}</td>
  </tr>`).join("");
  const un = (unaligned || []).map((u) =>
    `<div class="hint">· <span class="mono">${esc(u.source_id || u.camera_id || "")}</span> — ${esc(lx(u))}</div>`).join("");
  return `${(items || []).length ? `<table class="table">
    <thead><tr><th>${esc(t("dossier.camera"))}</th><th>${esc(t("dossier.localTime"))}</th>
    <th>${esc(t("dossier.wallTime"))}</th><th>${esc(t("dossier.alignment"))}</th>
    <th>${esc(t("dossier.uncertainty"))}</th><th>${esc(t("dossier.declaration"))}</th></tr></thead>
    <tbody>${rows}</tbody></table>` : `<div class="hint">${esc(t("dossier.noTimeline"))}</div>`}
    ${un ? `<div style="margin-top:8px;">${un}</div>` : ""}`;
}

function candidateHtml(c) {
  if (c.skipped_reason) {
    const key = `dossier.skipped.${c.skipped_reason}`;
    const label = t(key) === key ? c.skipped_reason : t(key);
    return `<div class="hint" style="margin-bottom:8px;">
      ${pill(esc(t("dossier.skipped")), "grey")}
      <span class="mono">${esc(c.from_camera || "?")} → ${esc(c.to_camera || "?")}</span> · ${esc(label)}</div>`;
  }
  const reachKey = `dossier.reach.${c.reachability_verdict}`;
  const reachLabel = t(reachKey) === reachKey ? String(c.reachability_verdict || "unknown") : t(reachKey);
  return `<div class="hint" style="margin-bottom:8px;">
    <span class="mono">${esc(c.from_camera || "?")} → ${esc(c.to_camera || "?")}</span>
    ${c.from_track_id || c.to_track_id ? ` · <span class="mono">${esc(c.from_track_id || "")} ↔ ${esc(c.to_track_id || "")}</span>` : ""}
    · ${esc(t("dossier.similarity"))}: <b>${esc(Number(c.similarity ?? 0).toFixed(3))}</b> (${esc(c.score_kind || "cosine_similarity")})
    · ${pill(esc(reachLabel), VERDICT_TONE[c.reachability_verdict] || "grey")}
    <div class="hint">${esc(t("dossier.calibrated"))}</div>
  </div>`;
}

function costCellsHtml(account) {
  const a = account || {};
  return COST_FIELDS.map((k) => `<td>${costCell(a[k], k)}</td>`).join("");
}

function costHtml(cost) {
  const c = cost || {};
  const parent = c.parent || {};
  const children = Array.isArray(c.children) ? c.children : [];
  const allUnknown = COST_FIELDS.every((k) => parent[k] === null || parent[k] === undefined) && !children.length;
  const head = COST_FIELDS.map((k) => `<th>${esc(t(`dossier.cost.${k}`))}</th>`).join("");
  if (allUnknown) {
    return `<div class="hint">${esc(t("dossier.costEmpty"))}</div>
      ${c.queue_wall_s != null ? `<div class="hint">${esc(t("dossier.cost.queue_wall_s"))}: ${esc(String(c.queue_wall_s))}</div>` : ""}`;
  }
  return `<table class="table">
    <thead><tr><th>${esc(t("dossier.source"))}</th>${head}</tr></thead>
    <tbody>
      <tr><td>${esc(t("dossier.costParent"))}</td>${COST_FIELDS.map((k) => `<td>${costCell(parent[k], k)}</td>`).join("")}</tr>
      ${children.map((ch) => `<tr><td class="mono">${esc(ch.source_id || "")}</td>${costCellsHtml(ch.account)}</tr>`).join("")}
    </tbody></table>
    ${c.queue_wall_s != null ? `<div class="hint" style="margin-top:6px;">${esc(t("dossier.cost.queue_wall_s"))}: ${esc(String(c.queue_wall_s))}</div>` : ""}`;
}

function coverageHtml(coverage) {
  const cov = coverage || {};
  const perSource = Array.isArray(cov.per_source) ? cov.per_source : [];
  if (!perSource.length) return `<div class="hint">${esc(t("dossier.coverageEmpty"))}</div>`;
  const head = PARTITIONS.map((p) => `<th>${esc(t(`dossier.part.${p}`))}</th>`).join("");
  const rows = perSource.map((s) => {
    const parts = s.partitions || {};
    const cells = PARTITIONS.map((p) => `<td class="mono">${partitionCell(parts[p])}</td>`).join("");
    const st = String(s.status || "partial");
    const stTone = { completed: "ok", partial: "warn", failed: "bad" }[st] || "grey";
    const decl = lx({ zh: s.failure_declaration_zh, en: s.failure_declaration_en });
    return `<tr><td class="mono">${esc(s.source_id || "")}</td>
      <td>${pill(esc(st), stTone)}</td>${cells}
      <td class="hint">${esc(decl)}</td></tr>`;
  }).join("");
  return `<table class="table">
    <thead><tr><th>${esc(t("dossier.source"))}</th><th>${esc(t("dossier.status"))}</th>${head}<th>${esc(t("dossier.declaration"))}</th></tr></thead>
    <tbody>${rows}</tbody></table>`;
}

function gapsHtml(gaps) {
  const list = Array.isArray(gaps) ? gaps : [];
  if (!list.length) return `<div class="hint">—</div>`;
  return list.map((g) => {
    const kindKey = `dossier.gapKind.${g.kind}`;
    const kind = t(kindKey) === kindKey ? String(g.kind || "—") : t(kindKey);
    const range = g.t_start != null ? ` · ${esc(String(g.t_start))}–${esc(String(g.t_end ?? "?"))}s` : "";
    return `<div class="hint" style="margin-bottom:6px;">
      ${pill(esc(kind), "warn")} <span class="mono">${esc(g.source_id || g.camera_id || "")}</span>${range}
      · ${esc(lx({ zh: g.reason_zh, en: g.reason_en }) || g.reason || "")}</div>`;
  }).join("");
}

function unexplainedHtml(periods) {
  const list = Array.isArray(periods) ? periods : [];
  if (!list.length) return `<div class="hint">—</div>`;
  return list.map((u) => {
    const id = u.source_id || u.video_id || u.camera_id || "";
    const t0 = u.start_s ?? u.t_start;
    const t1 = u.end_s ?? u.t_end;
    const note = lx(u) || u.note || "";
    return `<div class="hint">· <span class="mono">${esc(id)}</span> ${t0 != null ? `${esc(String(t0))}–${esc(String(t1 ?? "?"))}s` : ""} ${esc(note)}</div>`;
  }).join("");
}

function limitationsHtml(limitations) {
  const lim = limitations || {};
  const items = Array.isArray(lim[LANG]) ? lim[LANG] : (lim.zh || lim.en || []);
  const missing = Array.isArray(lim.events_missing_triplet) ? lim.events_missing_triplet : [];
  return `${items.length ? items.map((x) => `<div class="hint">· ${esc(String(x))}</div>`).join("") : `<div class="hint">—</div>`}
    ${missing.length ? `<div style="margin-top:8px;">
      <div class="sub-label">${esc(t("dossier.missingTriplet"))}</div>
      ${missing.map((ref) => `<div class="hint mono">· ${esc(String(ref))}</div>`).join("")}</div>` : ""}`;
}

/** 区域案卷主体（fuse 返回的 dossier 或 GET 只读投影，同形状 region-dossier@1）。 */
function dossierHtml(dossier, fusion, { readOnly = false } = {}) {
  const d = dossier || {};
  const status = String(d.status || "partial");
  const allEvents = Array.isArray(d.fused_events) ? d.fused_events : [];
  // 缺三元组/body_eligible=false 的事件绝不进正文（FR-024/SC-006）；只进局限。
  const body = allEvents.filter((e) => e.body_eligible !== false);
  const excluded = allEvents.filter((e) => e.body_eligible === false).map((e) => e.fused_event_id);
  const candidates = Array.isArray(d.cross_source_candidates) ? d.cross_source_candidates : [];
  const kept = Array.isArray(fusion?.independent_events_kept) ? fusion.independent_events_kept : [];
  const missingRefs = [...new Set([...(d.limitations?.events_missing_triplet || []), ...excluded])];
  const lim = { ...(d.limitations || {}), events_missing_triplet: missingRefs };
  return `
    <div class="row wrap" style="gap:8px;align-items:center;margin:10px 0;">
      ${statusPill(status)}
      ${readOnly ? pill(esc(t("dossier.readonly")), "grey") : ""}
      ${d.investigation_id ? `<span class="mono hint">${esc(d.investigation_id)}</span>` : ""}
      ${d.working_set_revision != null ? `<span class="hint">rev ${esc(String(d.working_set_revision))}</span>` : ""}
      ${fusion ? `<span class="hint">${esc(t("dossier.zeroModelCalls"))}</span>` : ""}
    </div>
    ${status === "degraded" ? notice(esc(t("dossier.degradedNote")), "warn") : ""}
    ${card(t("dossier.timeline"), timelineHtml(d.timeline))}
    ${card(t("dossier.fused"), body.length
      ? body.map(eventHtml).join("")
      : `<div class="hint">${esc(t("dossier.noFused"))}</div>`)}
    ${kept.length ? card(t("dossier.independentKept"),
      kept.map((ref) => `<div class="hint mono">· ${esc(String(ref))}</div>`).join("")) : ""}
    ${card(t("dossier.links"), `
      <div class="hint" style="margin-bottom:8px;color:var(--bad);">${esc(t("dossier.redline"))}</div>
      <div class="hint" style="margin-bottom:8px;">${esc(t("dossier.candidateOnly"))}</div>
      ${candidates.length ? candidates.map(candidateHtml).join("") : `<div class="hint">${esc(t("dossier.noLinks"))}</div>`}`)}
    ${card(t("dossier.coverage"), coverageHtml(d.coverage))}
    ${card(t("dossier.gaps"), gapsHtml(d.coverage?.region_gaps))}
    ${card(t("dossier.unexplained"), unexplainedHtml(d.coverage?.unexplained_periods))}
    ${card(t("dossier.cost"), costHtml(d.cost))}
    ${card(t("dossier.limits"), limitationsHtml(lim))}`;
}

/** 无 investigation_id 时的诚实回退：只渲染后端真实返回的区域摘要。 */
function summaryHtml(summary, convId) {
  const s = summary || {};
  const counts = [
    [t("dossier.sourceCount"), s.source_count],
    [t("dossier.fusedCount"), s.fused_event_count],
    [t("dossier.confirmedCount"), s.confirmed_count],
    [t("dossier.corroborationTotal"), s.independent_corroboration_total],
    [t("dossier.staleCount"), s.stale_count],
  ].filter(([, v]) => v !== null && v !== undefined);
  return `${notice(esc(t("dossier.noSession")), "warn")}
    ${card(t("dossier.summaryTitle"), `
      <div class="row wrap" style="gap:8px;margin-bottom:8px;">
        ${counts.map(([k, v]) => pill(`${esc(k)}: ${esc(String(v))}`, "grey")).join("")}
        ${s.dossier_status ? statusPill(s.dossier_status) : ""}
      </div>
      ${timelineHtml(s.timeline_items, s.unaligned_sources)}
      ${convId ? `<div style="margin-top:8px;"><a class="btn sm" href="index.html?id=${encodeURIComponent(convId)}">${esc(t("dossier.openChat"))}</a></div>` : ""}`)}`;
}

export async function view(ctx) {
  ctx.setTitle(t("dossier.title"), t("dossier.sub"));
  const params = new URLSearchParams(location.search);
  const preset = (params.get("videos") || "").split(",").filter(Boolean);
  const live = Store.mode === "api";
  const state = {
    videos: [], groups: [],
    selected: new Set(preset),
    query: params.get("q") || "",
    groupId: params.get("group") || "",
    effort: ["medium", "high", "max"].includes(params.get("effort")) ? params.get("effort") : "high",
    phase: "idle",           // idle | accept | poll | fuse | done | error
    busy: false,
    runId: "", convId: "", pollStatus: "", elapsed: 0,
    result: null,            // {fusion, dossier}
    readOnly: false,
    investigationId: params.get("investigation") || "",
    summary: null,
    error: "",
    cancelled: false,
    loadId: params.get("investigation") || "",
  };

  if (live) {
    try {
      const [videos, groups] = await Promise.all([
        listVideos().catch(() => []), listRegionGroups().catch(() => []),
      ]);
      state.videos = videos;
      state.groups = groups;
    } catch { /* 列表失败不阻塞页面；选择区如实为空 */ }
  }

  function syncFromDom() {
    state.selected = new Set([...ctx.main.querySelectorAll("[data-video]:checked")].map((x) => x.value));
    const q = ctx.main.querySelector("#dossierQuery");
    if (q) state.query = q.value;
    const g = ctx.main.querySelector("#dossierGroup");
    if (g) state.groupId = g.value;
    const e = ctx.main.querySelector("#dossierEffort");
    if (e) state.effort = e.value;
    const li = ctx.main.querySelector("#dossierLoadId");
    if (li) state.loadId = li.value;
  }

  function render() {
    const busy = state.busy;
    const list = state.videos.length
      ? `<div class="row wrap" style="gap:12px;">${state.videos.map((v) => `
          <label class="hint" style="display:flex;gap:6px;align-items:center;">
            <input type="checkbox" data-video value="${esc(v.id)}" ${state.selected.has(v.id) ? "checked" : ""} ${busy ? "disabled" : ""}>
            <span class="mono">${esc(v.name || v.id)}</span>
            <span>${esc(String(Math.round(v.duration_s || 0)))}s</span>
            ${v.camera_id ? pill(esc(v.camera_id), "grey") : ""}
            ${v.capture_time ? "" : pill(esc(t("dossier.notAligned")), "warn")}
          </label>`).join("")}</div>`
      : `<div class="hint">${esc(t("dossier.pick"))}</div>`;
    const groupOptions = [`<option value="">${esc(t("dossier.groupNone"))}</option>`,
      ...state.groups.map((g) => `<option value="${esc(g.group_id)}" ${g.group_id === state.groupId ? "selected" : ""}>
        ${esc(LANG === "en" ? (g.name_en || g.name_zh) : (g.name_zh || g.name_en))}</option>`)].join("");
    const effortOptions = ["medium", "high", "max"].map((e) =>
      `<option value="${e}" ${state.effort === e ? "selected" : ""}>${esc(t(`dossier.effort.${e}`))}</option>`).join("");
    const phaseLine = state.phase === "accept" ? t("dossier.phase.accept")
      : state.phase === "poll" ? t("dossier.phase.poll", { status: state.pollStatus || "running", s: state.elapsed })
      : state.phase === "fuse" ? t("dossier.phase.fuse") : "";
    const body = state.result
      ? dossierHtml(state.result.dossier, state.result.fusion, { readOnly: state.readOnly })
      : (state.summary ? summaryHtml(state.summary, state.convId) : "");
    ctx.main.innerHTML = `${pageHead(esc(t("dossier.title")), esc(t("dossier.sub")))}
      ${card("", `
        <div class="hint" style="margin-bottom:8px;">${esc(t("dossier.pick"))}</div>
        ${list}
        <div class="row wrap" style="gap:8px;margin-top:12px;">
          <select id="dossierGroup" class="input" style="max-width:260px;" ${busy ? "disabled" : ""} title="${esc(t("dossier.group"))}">${groupOptions}</select>
          <select id="dossierEffort" class="input" style="max-width:180px;" ${busy ? "disabled" : ""} title="${esc(t("dossier.effort"))}">${effortOptions}</select>
          <input id="dossierQuery" class="input" style="flex:1;min-width:240px;" value="${esc(state.query)}" placeholder="${esc(t("dossier.query"))}" ${busy ? "disabled" : ""}>
          <button class="btn primary" id="runDossier" ${busy || !live ? "disabled" : ""}>${icon("search", { size: 14 })}${esc(busy ? t("dossier.running") : t("dossier.run"))}</button>
          ${state.phase === "poll" && state.runId ? `<button class="btn ghost" id="cancelDossier">${esc(t("dossier.cancel"))}</button>` : ""}
        </div>
        <div class="hint" style="margin-top:8px;">${esc(t("dossier.groupHint"))} ${esc(t("dossier.effortHint"))}</div>
        ${phaseLine ? `<div class="hint" style="margin-top:8px;">${icon("timer", { size: 13 })} ${esc(phaseLine)}</div>` : ""}
        ${!live ? `<div class="hint" style="margin-top:8px;">${esc(t("dossier.dev"))}</div>` : ""}
        ${state.error ? `<div class="hint" style="margin-top:8px;color:var(--bad);">${esc(state.error)}</div>` : ""}
      `)}
      ${live ? card(t("dossier.loadExisting"), `
        <div class="row wrap" style="gap:8px;">
          <input id="dossierLoadId" class="input" style="flex:1;min-width:240px;" value="${esc(state.loadId)}" placeholder="${esc(t("dossier.investigationId"))}" ${busy ? "disabled" : ""}>
          <button class="btn" id="loadDossier" ${busy ? "disabled" : ""}>${esc(t("dossier.load"))}</button>
          ${state.result && state.readOnly && state.investigationId ? `<button class="btn" id="refuseDossier" ${busy ? "disabled" : ""}>${esc(t("dossier.refuse"))}</button>` : ""}
        </div>`) : ""}
      <div class="hint" style="margin:10px 0;color:var(--bad);">${esc(t("dossier.redline"))}</div>
      ${body}`;
    bind();
  }

  function bind() {
    ctx.main.querySelectorAll("[data-video]").forEach((x) => {
      x.onchange = () => {
        if (x.checked) state.selected.add(x.value); else state.selected.delete(x.value);
      };
    });
    const q = ctx.main.querySelector("#dossierQuery");
    if (q) q.oninput = () => { state.query = q.value; };
    const g = ctx.main.querySelector("#dossierGroup");
    if (g) g.onchange = () => { state.groupId = g.value; };
    const e = ctx.main.querySelector("#dossierEffort");
    if (e) e.onchange = () => { state.effort = e.value; };
    const li = ctx.main.querySelector("#dossierLoadId");
    if (li) li.oninput = () => { state.loadId = li.value; };
    const run = ctx.main.querySelector("#runDossier");
    if (run) run.onclick = runInvestigation;
    const cancel = ctx.main.querySelector("#cancelDossier");
    if (cancel) cancel.onclick = async () => {
      state.cancelled = true;
      try { await cancelReasoningRun(state.runId); } catch { /* 取消失败如实留在轮询里 */ }
      state.error = t("dossier.cancelled");
      state.busy = false; state.phase = "error"; render();
    };
    const load = ctx.main.querySelector("#loadDossier");
    if (load) load.onclick = () => {
      const id = (state.loadId || "").trim();
      if (!id) { state.error = t("dossier.needInvestigation"); render(); return; }
      state.investigationId = id;
      void loadReadOnly(id);
    };
    const refuse = ctx.main.querySelector("#refuseDossier");
    if (refuse) refuse.onclick = () => void refuseExisting();
  }

  async function loadReadOnly(id) {
    state.busy = true; state.error = ""; state.phase = "fuse"; state.result = null; state.summary = null; render();
    try {
      const dossier = await getRegionDossier(id, state.groupId);
      state.result = { fusion: null, dossier };
      state.readOnly = true;
      state.phase = "done";
    } catch (err) {
      state.error = t("dossier.failed", { reason: err?.message || String(err) });
      state.phase = "error";
    }
    state.busy = false; render();
  }

  async function refuseExisting() {
    const id = state.investigationId;
    if (!id) return;
    const sourceIds = [...new Set((state.result?.dossier?.timeline || [])
      .map((it) => it.source_video_id).filter(Boolean))];
    if (!state.groupId && !sourceIds.length) {
      state.error = t("dossier.needSources");
      render(); return;
    }
    state.busy = true; state.error = ""; state.phase = "fuse"; render();
    try {
      const body = { investigation_id: id };
      if (state.groupId) body.group_id = state.groupId;
      if (sourceIds.length) body.source_ids = sourceIds;
      const r = await fuseRegion(body);
      state.result = { fusion: r.fusion || null, dossier: r.dossier || {} };
      state.readOnly = false;
      state.phase = "done";
    } catch (err) {
      state.error = t("dossier.fuseFailed", { reason: err?.message || String(err) });
      state.phase = "error";
    }
    state.busy = false; render();
  }

  async function runInvestigation() {
    syncFromDom();
    const ids = [...state.selected];
    if (ids.length < 2) { state.error = t("dossier.needTwo"); render(); return; }
    if (ids.length > MAX_SOURCES) {
      // 与后端 MAX_CHILDREN 语义一致：前端先拦 >8，提示分批；不静默丢弃。
      state.error = t("dossier.maxSources");
      render(); return;
    }
    state.busy = true; state.error = ""; state.result = null; state.summary = null;
    state.readOnly = false; state.cancelled = false; state.phase = "accept"; render();
    try {
      // 1) 统一 Agent 入口：异步受理（202），长视频不 120s 同步阻塞。
      const conv = await createConversation(t("dossier.title"));
      state.convId = conv.conversation?.id || conv.id || "";
      const text = state.query.trim() || t("dossier.defaultQuery");
      const res = await agentChat({
        conversation_id: state.convId,
        text,
        video_ids: ids,
        mode: "auto",
        effort: state.effort,
        respond_async: true,
        context: { effort: state.effort },
      }, { asyncVideo: true });
      state.runId = res.run_id || res.run?.run_id || "";
      if (!state.runId) throw new Error(res?.error?.message || "no run_id in 202 response");
      state.phase = "poll"; state.pollStatus = "running"; state.elapsed = 0; render();

      // 2) 轮询运行终态（受理即落记录，运行期间可读）。
      const started = Date.now();
      let terminal = "";
      while (!state.cancelled && ctx.main.isConnected) {
        if (Date.now() - started > POLL_LIMIT_MS) {
          state.error = t("dossier.pollTimeout", { min: POLL_LIMIT_MS / 60000, run: state.runId });
          state.phase = "error"; state.busy = false; render(); return;
        }
        try {
          const d = await getAgentRun(state.runId);
          const status = String(d?.reasoning_run?.execution_status || d?.run?.plan?.status || "");
          state.pollStatus = status || state.pollStatus;
          state.elapsed = Math.round((Date.now() - started) / 1000);
          if (["completed", "degraded", "failed", "cancelled"].includes(status)) { terminal = status; break; }
        } catch { /* 瞬时网络错误：继续轮询，不中断 */ }
        render();
        await sleep(POLL_MS);
      }
      if (state.cancelled || !ctx.main.isConnected) return;
      if (terminal === "failed" || terminal === "cancelled") {
        state.error = t("dossier.runFailed", { reason: terminal });
        state.phase = "error"; state.busy = false; render(); return;
      }

      // 3) 读终态消息 payload → investigation_id（缺则诚实回退区域摘要）。
      let payload = null;
      try {
        const conv = await getConversation(state.convId);
        const msgs = conv.messages || [];
        payload = msgs.find((m) => m.role === "assistant" && m.payload?.run_id === state.runId)?.payload
          || [...msgs].reverse().find((m) => m.role === "assistant" && m.payload)?.payload || null;
      } catch { /* 读不到消息就按无会话处理 */ }
      const invId = String(payload?.investigation_id || payload?.dossier_summary?.investigation_id || "");
      state.summary = payload?.region_dossier_summary || null;
      if (!invId) {
        state.investigationId = "";
        state.phase = "done"; state.busy = false; render(); return;
      }
      state.investigationId = invId;
      state.loadId = invId;

      // 4) 确定性融合（零模型调用）→ {fusion, dossier}。
      state.phase = "fuse"; render();
      const body = { investigation_id: invId, source_ids: ids };
      if (state.groupId) body.group_id = state.groupId;
      try {
        const r = await fuseRegion(body);
        state.result = { fusion: r.fusion || null, dossier: r.dossier || {} };
        state.readOnly = false;
        state.phase = "done";
      } catch (fuseErr) {
        // 融合失败不冒充成功：退只读投影；再失败就如实报错 + 区域摘要。
        try {
          const dossier = await getRegionDossier(invId, state.groupId);
          state.result = { fusion: null, dossier };
          state.readOnly = true;
          state.error = t("dossier.fuseFailed", { reason: fuseErr?.message || String(fuseErr) });
          state.phase = "done";
        } catch {
          state.error = t("dossier.fuseFailed", { reason: fuseErr?.message || String(fuseErr) });
          state.phase = "error";
        }
      }
    } catch (err) {
      state.error = t("dossier.acceptFailed", { reason: err?.message || String(err) });
      state.phase = "error";
    }
    state.busy = false; render();
  }

  render();
  if (state.investigationId && live) await loadReadOnly(state.investigationId);
}