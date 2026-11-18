/* 043 T062/T064/T155 support: read-only Investigation Session workbench.
 *
 * Zero-build and dependency-free by design.  API access is injected so T062 can
 * supply the real req() adapter later; tests can inject fixtures without a
 * service.  Fixture/offline mode is always visible.  This module never invents
 * trace events, coverage, costs, delivery validation, or download references.
 * 041 owns Trace reads; this file deliberately does not guess a /trace endpoint.
 */

export const STATUS_LABELS = Object.freeze({
  zh: Object.freeze({
    planned: "已计划（未执行）",
    executed: "已执行",
    rejected: "已拒绝",
    failed: "失败",
    partial: "进行中或部分完成",
    unknown: "未知",
  }),
  en: Object.freeze({
    planned: "Planned (not executed)",
    executed: "Executed",
    rejected: "Rejected",
    failed: "Failed",
    partial: "In progress or partial",
    unknown: "Unknown",
  }),
});

export const STRINGS = Object.freeze({
  zh: {
    title: "调查会话工作台",
    offline: "OFFLINE · 注入的离线假数据；未连接或写入真实服务。",
    online: "只读 API 投影；实际状态与校验由服务端提供。",
    loading: "正在读取会话投影…",
    apiMissing: "Session API（T062）尚未接线；没有加载或伪造数据。",
    loadFailed: "会话读取失败；未用假数据替代。",
    lang: "EN",
    session: "Session · 会话",
    trace: "Trace · 轨迹",
    claim: "Claim · 结论",
    evidence: "Evidence · 证据",
    coverage: "Coverage · 覆盖",
    budget: "Budget · 预算",
    delivery: "Delivery · 交付",
    status: "状态",
    revision: "修订",
    asOf: "截至",
    goal: "目标",
    traceRef: "Trace 引用",
    plannedCount: "计划事件",
    executedCount: "实际完成事件",
    noTrace: "没有已提交轨迹；planned 不计入实际完成。",
    noClaims: "没有可展示的 Claim。",
    noEvidence: "没有可展示的 Observation / Measurement。",
    noCoverage: "没有覆盖观测；未看不等于没有。",
    noBudget: "没有成本记录；未知成本不等于免费。",
    noDelivery: "没有交付项。",
    why: "理由",
    budgetLeft: "预算余额",
    coverageDelta: "覆盖增量",
    evidenceCount: "证据引用",
    observations: "观测",
    measurements: "测量",
    citations: "引用",
    actualFrames: "实际帧点",
    maxGap: "最大采样空洞",
    semantic: "语义处理",
    measurementValidity: "测量有效性",
    used: "已用",
    limit: "上限",
    remaining: "余额",
    unknownValue: "未知（不是 0）",
    entries: "实际成本条目",
    dimensions: "成本维度",
    required: "必需",
    optional: "可选",
    validation: "真实校验",
    checkedAt: "校验时间",
    errors: "错误码",
    missingReason: "缺失原因",
    alternative: "可执行替代",
    download: "下载已校验产物",
    noDownload: "未交付或未通过校验，不提供下载。",
    rawStatus: "原始状态",
    notExecuted: "未执行 / 不计入完成",
    yes: "通过",
    no: "未通过",
    none: "无",
    kind: "类型",
    invocation: "调用",
    event: "事件",
    claimRevision: "Claim 修订",
    sourceFrame: "源帧",
    timestamps: "时间戳",
    roi: "ROI / 对象",
    modality: "模态",
    offlineShort: "OFFLINE",
  },
  en: {
    title: "Investigation Session workbench",
    offline: "OFFLINE · Injected offline fixtures; no real service was contacted or modified.",
    online: "Read-only API projection; actual state and validation come from the server.",
    loading: "Loading the session projection…",
    apiMissing: "The Session API (T062) is not wired; no data was loaded or fabricated.",
    loadFailed: "Session loading failed; fixtures were not substituted.",
    lang: "中文",
    session: "Session",
    trace: "Trace",
    claim: "Claims",
    evidence: "Evidence",
    coverage: "Coverage",
    budget: "Budget",
    delivery: "Delivery",
    status: "Status",
    revision: "Revision",
    asOf: "As of",
    goal: "Goal",
    traceRef: "Trace ref",
    plannedCount: "Planned events",
    executedCount: "Actually completed events",
    noTrace: "No committed trace; planned events do not count as completed work.",
    noClaims: "No Claims to display.",
    noEvidence: "No Observations / Measurements to display.",
    noCoverage: "No coverage observations; unwatched does not mean absent.",
    noBudget: "No cost entries; unknown cost does not mean free.",
    noDelivery: "No delivery items.",
    why: "Why",
    budgetLeft: "Budget left",
    coverageDelta: "Coverage delta",
    evidenceCount: "Evidence refs",
    observations: "Observations",
    measurements: "Measurements",
    citations: "Citations",
    actualFrames: "Actual timestamps",
    maxGap: "Maximum sampling gap",
    semantic: "Semantic processing",
    measurementValidity: "Measurement validity",
    used: "Used",
    limit: "Limit",
    remaining: "Remaining",
    unknownValue: "Unknown (not 0)",
    entries: "Actual cost entries",
    dimensions: "Cost dimensions",
    required: "required",
    optional: "optional",
    validation: "Real validation",
    checkedAt: "Checked at",
    errors: "Error codes",
    missingReason: "Missing reason",
    alternative: "Actionable alternative",
    download: "Download validated artifact",
    noDownload: "Not delivered or not validated; no download is offered.",
    rawStatus: "Raw status",
    notExecuted: "Not executed / excluded from completion",
    yes: "pass",
    no: "not passed",
    none: "none",
    kind: "Kind",
    invocation: "Invocation",
    event: "Event",
    claimRevision: "Claim revision",
    sourceFrame: "Source frame",
    timestamps: "Timestamps",
    roi: "ROI / targets",
    modality: "Modality",
    offlineShort: "OFFLINE",
  },
});

const STATUS_GROUPS = Object.freeze({
  planned: new Set([
    "planned",
    "proposed",
    "pending",
    "queued",
    "created",
    "approved",
    "not_executed",
    "awaiting_confirmation",
    "draft",
    "scheduled",
  ]),
  executed: new Set([
    "executed",
    "succeeded",
    "success",
    "completed",
    "complete",
    "answered",
    "delivered",
    "observed",
    "inspected",
    "measured",
    "supported",
    "confirmed",
    "promotable",
    "ready",
    "finished",
    "revised",
  ]),
  rejected: new Set([
    "rejected",
    "late_rejected",
    "unsupported",
    "withdrawn",
    "superseded",
    "cancelled",
    "canceled",
    "falsified",
    "denied",
  ]),
  failed: new Set([
    "failed",
    "failure",
    "error",
    "missing",
    "invalid",
    "timed_out",
    "timeout",
    "artifact_missing",
    "unavailable",
    "blocked",
  ]),
  partial: new Set([
    "partial",
    "degraded",
    "stale",
    "incomplete",
    "executing",
    "running",
    "building",
    "validating",
    "verifying",
    "preprocessing",
    "investigating",
    "suspected",
    "indexed_only",
    "active",
    "open",
    "cancelling",
  ]),
  unknown: new Set([
    "unknown",
    "unreviewed",
    "undecidable",
    "undetermined",
    "undeterminable",
    "not_checked",
    "unwatched",
    "not_applicable",
    "null",
    "none",
    "current",
  ]),
});

const KIND_LABELS = Object.freeze({
  report: { zh: "报告", en: "Report" },
  screenshot: { zh: "截图", en: "Screenshot" },
  screenshots: { zh: "截图", en: "Screenshots" },
  clip: { zh: "片段", en: "Clip" },
  annotation: { zh: "标注", en: "Annotation" },
  list: { zh: "裁剪实例清单", en: "Cropped instance manifest" },
  dossier: { zh: "卷宗", en: "Dossier" },
  observation: { zh: "Observation · 观测", en: "Observation" },
  measurement: { zh: "Measurement · 测量", en: "Measurement" },
});

export const esc = (value) =>
  String(value ?? "").replace(
    /[&<>"']/g,
    (char) =>
      ({
        "&": "&amp;",
        "<": "&lt;",
        ">": "&gt;",
        '"': "&quot;",
        "'": "&#39;",
      })[char],
  );

const asArray = (value) => (Array.isArray(value) ? value : []);
const langOf = (lang) => (lang === "en" ? "en" : "zh");
const t = (key, lang) => STRINGS[langOf(lang)][key] ?? key;
const text = (value, lang, fallback = "—") => {
  if (value && typeof value === "object" && !Array.isArray(value)) {
    return String(value[langOf(lang)] ?? value.text?.[langOf(lang)] ?? fallback);
  }
  return value === null || value === undefined || value === "" ? fallback : String(value);
};
const kindText = (kind, lang) => KIND_LABELS[kind]?.[langOf(lang)] ?? String(kind || "—");
const metric = (value, suffix = "", lang = "zh") =>
  value === null || value === undefined
    ? `<span class="sw-unknown">${esc(t("unknownValue", lang))}</span>`
    : `${esc(value)}${esc(suffix)}`;

function rawStatus(item) {
  if (item === null || item === undefined) return "unknown";
  if (typeof item !== "object") return String(item || "unknown").toLowerCase();
  if (item.event_type) {
    const event = String(item.event_type).toLowerCase();
    if (event === "planned" || event === "rejected") return event;
    if (event === "started" || event === "tool_started") return "executing";
    if (event === "finished" || event === "tool_finished") {
      return item.execution_status || item.payload?.execution_status || item.payload?.status || "succeeded";
    }
    return event;
  }
  if (item.execution_status) return String(item.execution_status).toLowerCase();
  if (item.plan_status && !item.execution_status) return String(item.plan_status).toLowerCase();
  return String(
    item.status || item.state || item.semantic_status || item.lookup_status || "unknown",
  ).toLowerCase();
}

export function statusKey(item) {
  const raw = rawStatus(item);
  for (const [key, values] of Object.entries(STATUS_GROUPS)) {
    if (values.has(raw)) return key;
  }
  if (item && typeof item === "object" && item.plan_status === "rejected") return "rejected";
  return "unknown";
}

export function statusLabel(item, lang = "zh") {
  return STATUS_LABELS[langOf(lang)][statusKey(item)];
}

function badge(item, lang, { plannedNote = true } = {}) {
  const key = statusKey(item);
  const raw = rawStatus(item);
  return `<span class="sw-status sw-status-${key}" data-status="${key}" data-raw-status="${esc(raw)}"
    data-execution-fact="${key === "planned" ? "planned" : key === "unknown" ? "unknown" : "actual"}"
    data-executed="${key === "executed" ? "true" : "false"}">${esc(statusLabel(key, lang))}</span>
    <code class="sw-raw" title="${esc(t("rawStatus", lang))}">${esc(raw)}</code>
    ${key === "planned" && plannedNote ? `<small class="sw-planned-note">${esc(t("notExecuted", lang))}</small>` : ""}`;
}

function section(name, title, body, status = null, lang = "zh") {
  return `<section class="sw-card" data-component="${name}">
    <div class="sw-card-head"><h2>${esc(title)}</h2>${status === null ? "" : badge(status, lang)}</div>
    ${body}</section>`;
}

function empty(message) {
  return `<p class="sw-empty">${esc(message)}</p>`;
}

function kv(label, value) {
  return `<div class="sw-kv"><dt>${esc(label)}</dt><dd>${value}</dd></div>`;
}

function traceItems(data) {
  const session = data.session || {};
  const working = data.working_set || session.working_set || {};
  const trace = data.trace || session.trace || working.trace || {};
  return asArray(trace.items || trace.events || data.trace_events || data.events);
}

export function Session(data = {}, lang = "zh") {
  const session = data.session || data;
  const working = data.working_set || session.working_set || {};
  const events = traceItems(data);
  const planned = events.filter((item) => statusKey(item) === "planned").length;
  const executed = events.filter((item) => statusKey(item) === "executed").length;
  const goal = session.goal || working.task_contract?.goal || data.task_contract?.goal;
  const traceRef = session.trace_ref || working.trace_cursor || {};
  const qList = asArray(working.question_graph?.questions);
  const hList = asArray(working.hypothesis_set?.hypotheses);
  const eg = working.entity_graph || {};
  const hasDossier = qList.length || hList.length || eg.tracklets || eg.candidates || eg.entities;
  const dossierHtml = hasDossier
    ? `<div class="sw-meta">
      ${qList.map((q) => `<code>${esc(q.question_id || "")}:${esc(q.status || "")}</code>`).join(" ")}
      ${hList.length ? ` · H:${hList.filter((h) => h.status === "active").length}/${hList.length}` : ""}
      ${(eg.tracklets || eg.candidates || eg.entities)
        ? ` · tracklets=${asArray(eg.tracklets).length} · candidates=${asArray(eg.candidates).length} · entities=${asArray(eg.entities).length}`
        : ""}
    </div>`
    : "";
  const body = `<dl class="sw-grid">
    ${kv(t("goal", lang), esc(text(goal, lang)))}
    ${kv(t("revision", lang), esc(session.working_set_revision ?? working.revision ?? "—"))}
    ${kv(t("asOf", lang), esc(session.as_of || working.as_of || "—"))}
    ${kv(t("traceRef", lang), `<code>${esc(traceRef.trace_id || "—")} · seq=${esc(traceRef.last_seq ?? "—")}</code>`)}
  </dl>
  ${dossierHtml}
  <div class="sw-counts" data-planned-count="${planned}" data-executed-count="${executed}">
    <span>${esc(t("plannedCount", lang))}: <b>${planned}</b></span>
    <span>${esc(t("executedCount", lang))}: <b>${executed}</b></span>
  </div>`;
  return section("session", t("session", lang), body, session.status || working.status, lang);
}

export function Trace(data = {}, lang = "zh") {
  const items = traceItems(data);
  const body = items.length
    ? `<ol class="sw-list sw-trace">${items
        .map((item) => {
          const payload = item.payload || {};
          const invocationId = item.invocation_id || payload.invocation_id || item.call_id;
          return `<li class="sw-row" ${invocationId ? `data-invocation-id="${esc(invocationId)}"` : ""}
      data-event-type="${esc(item.event_type || "unknown")}">
      <div class="sw-row-head"><strong>#${esc(item.seq ?? "—")} ${esc(item.event_type || t("event", lang))}</strong>
        ${badge(item, lang)}</div>
      <div class="sw-meta">${invocationId ? `${esc(t("invocation", lang))} <code>${esc(invocationId)}</code> · ` : ""}
        ${esc(item.occurred_at || item.as_of || "")}</div>
      ${payload.why || item.why ? `<p><b>${esc(t("why", lang))}</b> ${esc(text(payload.why || item.why, lang))}</p>` : ""}
      <div class="sw-meta">${esc(t("budgetLeft", lang))}: <code>${esc(JSON.stringify(payload.budget_left ?? item.budget_left ?? null))}</code>
        · ${esc(t("coverageDelta", lang))}: <code>${esc(JSON.stringify(payload.coverage_delta ?? item.coverage_delta ?? null))}</code></div>
    </li>`;
        })
        .join("")}</ol>`
    : empty(t("noTrace", lang));
  return section("trace", t("trace", lang), body, null, lang);
}

function claimsOf(data) {
  const graph = data.evidence_graph || {};
  return asArray(data.claims || graph.claims || graph.nodes?.claims);
}

export function Claim(data = {}, lang = "zh") {
  const claims = claimsOf(data);
  const body = claims.length
    ? `<ul class="sw-list">${claims
        .map((claim) => {
          const refs = claim.basis_evidence_ids || claim.evidence_ids || claim.evidence || [];
          return `<li class="sw-row" data-claim-id="${esc(claim.claim_id || claim.finding_id || "")}">
      <div class="sw-row-head"><strong>${esc(text(claim.statement || claim.title, lang))}</strong>${badge(claim, lang)}</div>
      <div class="sw-meta">${esc(t("claimRevision", lang))} ${esc(claim.revision ?? "—")}
        · ${esc(t("asOf", lang))} ${esc(claim.as_of || "—")}
        · ${esc(t("evidenceCount", lang))} ${asArray(refs).length}</div>
      ${claim.reason || claim.status_reason ? `<p>${esc(text(claim.reason || claim.status_reason, lang))}</p>` : ""}
    </li>`;
        })
        .join("")}</ul>`
    : empty(t("noClaims", lang));
  return section("claim", t("claim", lang), body, null, lang);
}

function evidenceOf(data) {
  const graph = data.evidence_graph || {};
  const observations = asArray(data.observations || graph.observations).map((item) => ({
    ...item,
    _kind: "observation",
  }));
  const measurements = asArray(data.measurements || graph.measurements).map((item) => ({
    ...item,
    _kind: "measurement",
  }));
  return [...observations, ...measurements];
}

export function Evidence(data = {}, lang = "zh") {
  const evidence = evidenceOf(data);
  const body = evidence.length
    ? `<ul class="sw-list">${evidence
        .map((item) => {
          const refs = item.citations || item.citation_refs || item.raw_artifact_refs || [];
          return `<li class="sw-row" data-evidence-id="${esc(item.observation_id || item.measurement_id || item.evidence_id || "")}">
      <div class="sw-row-head"><strong>${esc(kindText(item._kind, lang))}</strong>${badge(item, lang)}</div>
      <div class="sw-meta"><code>${esc(item.method || item.kind || item.observation_kind || "—")}</code>
        · ${esc(t("citations", lang))} ${asArray(refs).length}
        · ${esc(t("asOf", lang))} ${esc(item.as_of || item.observed_at || "—")}</div>
      ${
        item.validity || item.measurement_validity
          ? `<div>${esc(t("measurementValidity", lang))}:
        ${esc(text(item.validity || item.measurement_validity, lang))}</div>`
          : ""
      }
    </li>`;
        })
        .join("")}</ul>`
    : empty(t("noEvidence", lang));
  return section("evidence", t("evidence", lang), body, null, lang);
}

function coverageOf(data) {
  const coverage = data.coverage || {};
  return asArray(
    coverage.items || coverage.observations || data.coverage_observations || data.coverage_cube?.observations,
  );
}

export function Coverage(data = {}, lang = "zh") {
  const items = coverageOf(data);
  const body = items.length
    ? `<ul class="sw-list">${items
        .map((item) => {
          const timestamps = item.timestamps || item.actual_timestamps || item.source_timestamps || [];
          const semantic = item.semantic_status || item.status || "unknown";
          const roi = item.roi || {};
          const targets = roi.target_entity_ids || item.target_entity_ids || [];
          return `<li class="sw-row" data-coverage-id="${esc(item.coverage_observation_id || item.observation_id || "")}">
      <div class="sw-row-head"><strong>${esc(item.question_id || item.partition || "—")}</strong>
        ${badge({ status: semantic }, lang)}</div>
      <dl class="sw-grid">
        ${kv(t("actualFrames", lang), `<code>${esc(JSON.stringify(timestamps))}</code>`)}
        ${kv(t("maxGap", lang), metric(item.max_gap_s, "s", lang))}
        ${kv(t("modality", lang), esc(item.modality || "—"))}
        ${kv(t("roi", lang), esc([roi.coordinate_space, ...targets].filter(Boolean).join(" · ") || "—"))}
        ${kv(t("semantic", lang), esc(semantic))}
        ${kv(t("measurementValidity", lang), esc(item.measurement_validity || "—"))}
      </dl>
    </li>`;
        })
        .join("")}</ul>`
    : empty(t("noCoverage", lang));
  return section("coverage", t("coverage", lang), body, null, lang);
}

function budgetOf(data) {
  return data.budget || data.budget_ledger || data.working_set?.budget_ledger || {};
}

export function Budget(data = {}, lang = "zh") {
  const budget = budgetOf(data);
  const dimensions = budget.dimensions || budget.limits || budget.dims || budget.totals || {};
  const entries = asArray(budget.entries || budget.cost_entries);
  const rows = Object.entries(dimensions);
  const dimsHtml = rows.length
    ? `<dl class="sw-grid">${rows
        .map(([name, value]) => {
          const dim = value && typeof value === "object" ? value : { used: value };
          const state = dim.used === null || dim.used === undefined ? "unknown" : dim.status || "executed";
          return `<div class="sw-budget-dim" data-budget-dimension="${esc(name)}">
      <div class="sw-row-head"><strong>${esc(name)}</strong>${badge({ status: state }, lang, { plannedNote: false })}</div>
      <div class="sw-meta">${esc(t("used", lang))}: ${metric(dim.used, "", lang)}
        · ${esc(t("limit", lang))}: ${metric(dim.limit ?? dim.total, "", lang)}
        · ${esc(t("remaining", lang))}: ${metric(dim.remaining ?? dim.left, "", lang)}</div>
    </div>`;
        })
        .join("")}</dl>`
    : empty(t("noBudget", lang));
  const entriesHtml = entries.length
    ? `<h3>${esc(t("entries", lang))}</h3><ul class="sw-list">${entries
        .map(
          (entry) =>
            `<li class="sw-row"><div class="sw-row-head"><strong>${esc(entry.entry_id || entry.cost_entry_id || entry.kind || "—")}</strong>
      ${badge(entry, lang)}</div><div class="sw-meta"><code>${esc(entry.capability_id || entry.tool || "—")}</code>
      · ${esc(entry.occurred_at || entry.as_of || "")}</div></li>`,
        )
        .join("")}</ul>`
    : "";
  return section(
    "budget",
    t("budget", lang),
    `<h3>${esc(t("dimensions", lang))}</h3>${dimsHtml}${entriesHtml}`,
    budget.status || null,
    lang,
  );
}

function deliveriesOf(data) {
  const delivery = data.delivery || data.delivery_state || data.working_set?.delivery_state || {};
  return asArray(delivery.items || data.deliveries);
}

export function safeDownloadRef(value) {
  if (typeof value !== "string" || !value.startsWith("/api/") || value.includes("\\") || value.includes("\0"))
    return false;
  if (
    /(?:^|\/)\.\.(?:\/|$)/.test(value) ||
    /[?&](?:[^=]*(?:token|signature|credential|api_key|key)=)/i.test(value)
  )
    return false;
  return true;
}

function validated(item) {
  const value = item.validation || {};
  return (
    item.status === "delivered" &&
    Boolean(item.artifact_refs?.length) &&
    ["exists", "schema_valid", "content_valid", "references_valid", "bilingual_valid"].every(
      (key) => value[key] === true,
    ) &&
    Boolean(value.checked_at) &&
    !asArray(value.error_codes).length
  );
}

export function Delivery(data = {}, lang = "zh") {
  const items = deliveriesOf(data);
  const body = items.length
    ? `<ul class="sw-list">${items
        .map((item) => {
          const valid = validated(item);
          const projectedStatus = item.status === "delivered" && !valid ? "failed" : item.status;
          const validation = item.validation || {};
          const refs = asArray(item.artifact_refs);
          const links = valid
            ? refs
                .map((ref) =>
                  safeDownloadRef(ref.download_ref)
                    ? `<a class="sw-download" data-download-ref="${esc(ref.download_ref)}" href="${esc(ref.download_ref)}">
          ${esc(t("download", lang))} · ${esc(ref.artifact_id)}</a>`
                    : `<span class="sw-warning">${esc(t("noDownload", lang))}</span>`,
                )
                .join(" ")
            : "";
          const checks = ["exists", "schema_valid", "content_valid", "references_valid", "bilingual_valid"]
            .map(
              (key) =>
                `<li><code>${key}</code>: ${validation[key] === true ? esc(t("yes", lang)) : esc(t("no", lang))}</li>`,
            )
            .join("");
          return `<li class="sw-row" data-delivery-id="${esc(item.delivery_id || "")}">
      <div class="sw-row-head"><strong>${esc(text(item.title, lang, kindText(item.kind, lang)))}</strong>${badge(projectedStatus, lang)}</div>
      <div class="sw-meta">${esc(t("kind", lang))}: ${esc(kindText(item.kind, lang))}
        · ${esc(item.requirement === "optional" ? t("optional", lang) : t("required", lang))}</div>
      <details class="sw-validation"><summary>${esc(t("validation", lang))}</summary>
        <ul>${checks}</ul>
        <div>${esc(t("checkedAt", lang))}: ${esc(validation.checked_at || "—")}</div>
        <div>${esc(t("errors", lang))}: <code>${esc(asArray(validation.error_codes).join(", ") || t("none", lang))}</code></div>
      </details>
      ${item.missing_reason ? `<p><b>${esc(t("missingReason", lang))}</b> ${esc(text(item.missing_reason.text || item.missing_reason, lang))}</p>` : ""}
      ${asArray(item.alternatives)
        .map(
          (alt) => `<p><b>${esc(t("alternative", lang))}</b>
        <code>${esc(alt.capability_id || "—")}</code> · ${esc(text(alt.description, lang))}</p>`,
        )
        .join("")}
      <div class="sw-downloads">${valid ? links : esc(t("noDownload", lang))}</div>
    </li>`;
        })
        .join("")}</ul>`
    : empty(t("noDelivery", lang));
  const collection = data.delivery || data.delivery_state || data.working_set?.delivery_state || {};
  const collectionStatus = items.some((item) => item.status === "delivered" && !validated(item))
    ? "failed"
    : collection.status || null;
  return section("delivery", t("delivery", lang), body, collectionStatus, lang);
}

const STYLE = `<style>
  .sw-root{color:var(--h-text-1,#242422);font:14px/1.5 system-ui,sans-serif;display:grid;gap:12px}
  .sw-head,.sw-card-head,.sw-row-head{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}
  .sw-card{border:1px solid var(--h-border,#e8e6e1);border-radius:12px;background:#fff;padding:14px}
  .sw-card h2,.sw-card h3{margin:0 0 8px;font-size:15px}.sw-card p{margin:6px 0}
  .sw-offline{padding:10px 12px;border-radius:9px;background:#fff4d6;color:#694c00;font-weight:650}
  .sw-api{padding:10px 12px;border-radius:9px;background:#f3f1ec;color:#5b5a56}
  .sw-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));gap:8px;margin:8px 0}
  .sw-kv{min-width:0}.sw-kv dt{font-size:12px;color:#6b6a66}.sw-kv dd{margin:2px 0;overflow-wrap:anywhere}
  .sw-list{list-style:none;margin:8px 0 0;padding:0;display:grid;gap:8px}.sw-trace{list-style-position:inside}
  .sw-row{border-top:1px solid #eeeae4;padding-top:9px;min-width:0}.sw-row:first-child{border-top:0}
  .sw-meta,.sw-raw,.sw-planned-note{font-size:12px;color:#6b6a66;overflow-wrap:anywhere}
  .sw-status{display:inline-block;border-radius:999px;padding:2px 8px;font-size:12px;font-weight:650;white-space:nowrap}
  .sw-status-planned,.sw-status-unknown{background:#f3f1ec;color:#5b5a56}.sw-status-executed{background:#e5f4e2;color:#246321}
  .sw-status-rejected,.sw-status-failed{background:#fde9e5;color:#9d2c19}.sw-status-partial{background:#fff0df;color:#8a4b0b}
  .sw-planned-note{display:block}.sw-counts{display:flex;gap:18px;margin-top:10px}.sw-empty{color:#6b6a66}
  .sw-unknown{font-size:12px;color:#8a4b0b}.sw-warning,.sw-downloads{margin-top:7px;color:#8a4b0b}
  .sw-download{display:inline-block;margin:3px 8px 3px 0;color:#9d2c19}.sw-validation{margin-top:7px}
  .sw-lang{cursor:pointer;border:1px solid #ddd7ce;background:#fff;border-radius:8px;padding:5px 10px}
  code{overflow-wrap:anywhere}@media(max-width:640px){.sw-grid{grid-template-columns:1fr}.sw-card{padding:11px}}
</style>`;

export function renderSessionWorkbench(data = {}, { lang = "zh", offline = false, error = "" } = {}) {
  const locale = langOf(lang);
  return `${STYLE}<div class="sw-root" data-offline="${offline ? "true" : "false"}" lang="${locale}">
    <div class="sw-head"><h1>${esc(t("title", locale))}</h1>
      <button type="button" class="sw-lang" id="swLang" data-offline="${offline ? "true" : "false"}">${esc(t("lang", locale))}</button></div>
    <div class="${offline ? "sw-offline" : "sw-api"}" data-offline-banner="${offline ? "true" : "false"}">
      ${esc(offline ? t("offline", locale) : t("online", locale))}</div>
    ${error ? `<div class="sw-offline" role="alert">${esc(error)}</div>` : ""}
    ${Session(data, locale)}${Trace(data, locale)}${Claim(data, locale)}${Evidence(data, locale)}
    ${Coverage(data, locale)}${Budget(data, locale)}${Delivery(data, locale)}
  </div>`;
}

const sessionPath = (id, suffix = "") => `/api/investigation-sessions/${encodeURIComponent(id)}${suffix}`;

/** Load only the endpoints frozen by the 043 API contract. Trace uses 041's injected reader. */
export async function loadSessionData(sessionId, request, { traceLoader = null } = {}) {
  if (!sessionId || typeof request !== "function")
    throw new Error("sessionId and injected request are required");
  const [sessionResult, workingResult, evidenceResult, coverage, budget, delivery] = await Promise.all([
    request(sessionPath(sessionId)),
    request(sessionPath(sessionId, "/working-set")),
    request(sessionPath(sessionId, "/evidence-graph")),
    request(sessionPath(sessionId, "/coverage")),
    request(sessionPath(sessionId, "/budget")),
    request(sessionPath(sessionId, "/deliveries")),
  ]);
  const session = sessionResult?.session || sessionResult || {};
  const working_set = workingResult?.working_set || workingResult || session.working_set || {};
  const evidence_graph = evidenceResult?.evidence_graph || evidenceResult || {};
  const traceRef = session.trace_ref || working_set.trace_cursor || {};
  const trace = traceLoader
    ? await traceLoader(traceRef)
    : session.trace || working_set.trace || { items: [] };
  return { session, working_set, evidence_graph, coverage, budget, delivery, trace: trace || { items: [] } };
}

export function createSessionWorkbench(options = {}) {
  const host = typeof options.host === "string" ? document.querySelector(options.host) : options.host;
  if (!host) throw new Error("a host element is required");
  let currentLang = langOf(options.lang);
  let currentData = options.data || {};
  let currentError = "";
  const offline =
    options.offline !== undefined ? Boolean(options.offline) : Boolean(options.data && !options.request);
  let destroyed = false;

  function render() {
    if (destroyed) return;
    host.innerHTML = renderSessionWorkbench(currentData, { lang: currentLang, offline, error: currentError });
    host
      .querySelector("#swLang")
      ?.addEventListener("click", () => setLang(currentLang === "zh" ? "en" : "zh"));
  }
  function setLang(lang) {
    currentLang = langOf(lang);
    render();
  }
  function setData(data) {
    currentData = data || {};
    currentError = "";
    render();
  }
  async function load() {
    if (options.data && !options.request) {
      currentData = options.data;
      currentError = "";
      render();
      return currentData;
    }
    if (typeof options.request !== "function") {
      currentError = t("apiMissing", currentLang);
      render();
      return null;
    }
    currentError = "";
    host.innerHTML = `${STYLE}<div class="sw-root"><div class="sw-api">${esc(t("loading", currentLang))}</div></div>`;
    try {
      currentData = await loadSessionData(options.sessionId, options.request, {
        traceLoader: options.traceLoader,
      });
    } catch (error) {
      currentData = {};
      currentError = `${t("loadFailed", currentLang)} ${error?.message || error}`;
      render();
      return null;
    }
    render();
    return currentData;
  }
  render();
  return {
    load,
    render,
    setLang,
    setData,
    destroy() {
      destroyed = true;
      host.innerHTML = "";
    },
    get data() {
      return currentData;
    },
    get lang() {
      return currentLang;
    },
    get offline() {
      return offline;
    },
  };
}

/** Shell-compatible adapter. Real wiring remains dependent on T062/T064. */
export function view(ctx = {}) {
  const controller = createSessionWorkbench({
    host: ctx.main || ctx.host,
    sessionId: ctx.sessionId || ctx.investigationId || ctx.params?.id,
    data: ctx.data,
    request: ctx.request,
    traceLoader: ctx.traceLoader,
    lang: ctx.lang,
    offline: ctx.offline,
  });
  controller.load();
  return controller;
}
