/* ============================================================================
   双速模型可观测（US6 / FR-036–039）
   真值来源：`getObservability()` ← GET /api/observability（server.observability ← 逐窗 run_log + 观影包）。
   三条纪律：
     · 通道归属是**推断值**：数据面按提示词版本推断（v-sweep/v-gap → 快，v-track → 慢），
       该声明必须原样露出（FR-038：不得用估算值冒充实测）。
     · 分位数 / 失败数一律取数据面的聚合字段；前台**不重算**，只画 samples[] 的原值序列（FR-058）。
     · 无数据时给"暂无调用数据" + 最后更新时间 + 为什么（零 token 的 scan 不产生调用）。
   ========================================================================== */
import { t, registerDict, LANG } from "../i18n.js?v=20261028a";
import { icon, pill, dotPill, card, notice, empty, kv, pageHead, sparkline, esc } from "../ui.js";
import { getObservability, Store } from "../api.js?v=20261028a";

registerDict({
  zh: {
    "obs.title": "双速模型可观测",
    "obs.sub": "快通道与慢通道的调用次数、时延实测与解析失败（口径与窗口在页内标注）",
    "obs.scope.title": "统计范围",
    "obs.scope.global": "近期全局",
    "obs.scope.global.desc": "runs/ 下全部观影包（数据面聚合）",
    "obs.scope.task": "当前任务",
    "obs.scope.unavailable": "逐任务视图需 003 契约提供逐任务聚合；本页不本地重算分位数，故该视图待契约就位（FR-037 的降级呈现）。",
    "obs.window": "统计窗口（数据面字段 <span class=\"mono\">window</span>，原文）",
    "obs.generated": "数据面生成时间",
    "obs.rule": "归属规则（数据面推断）：<span class=\"mono\">v-sweep</span> / <span class=\"mono\">v-gap</span> → 快通道，<span class=\"mono\">v-track</span> → 慢通道；表内未覆盖的版本记入「未归属」。",
    "obs.channel.fast": "快通道",
    "obs.channel.fast.desc": "滑窗初筛与间隙触发（v-sweep / v-gap）",
    "obs.channel.strong": "慢通道（强模型）",
    "obs.channel.strong.desc": "轨迹与连续性校验（v-track）",
    "obs.channel.other": "未归属通道",
    "obs.channel.other.desc": "提示词版本不在数据面的归属表内（明细见下方逐版本表）",
    "obs.kpi.calls": "调用次数",
    "obs.kpi.parseFail": "解析失败",
    "obs.kpi.p50": "p50 时延",
    "obs.kpi.p95": "p95 时延",
    "obs.kpi.max": "max 时延",
    "obs.kpi.min": "min 时延",
    "obs.kpi.tokens": "含 token 记录的调用",
    "obs.noChannelData": "该通道没有记录：数据面的 by_channel 里没有这一项。",
    "obs.noAgg": "无分位数",
    "obs.noMetric": "有调用记录但缺 <span class=\"mono\">latency_s</span>：时延统计不可用——不估算、不插值（FR-039）。",
    "obs.notes.title": "统计口径与归属声明（数据面原文）",
    "obs.notes.lead": "以下声明由数据面（<span class=\"mono\">web/server.py</span>）给出：原文展示、不随界面语言翻译；FR-038 要求把「通道归属按提示词版本推断」写清。",
    "obs.prompt.table": "逐提示词版本明细",
    "obs.col.prompt": "提示词版本",
    "obs.col.calls": "调用数",
    "obs.col.parseFail": "解析失败",
    "obs.col.tokens": "含 token",
    "obs.prompt.none": "数据面没有逐提示词版本的聚合（by_prompt 为空）。",
    "obs.prompt.missing": "该版本只有记录、没有时延值（latency_s 全空），故不显示分位数。",
    "obs.spark.title": "逐窗时延分布",
    "obs.spark.lead": "折线 = 数据面 <span class=\"mono\">samples[]</span> 的逐窗原值（按任务分组、组内按窗口起始时刻排序）；分位数与失败数一律取数据面聚合字段，前台不重算。",
    "obs.spark.seq": "图示 {n} 个窗口",
    "obs.spark.peak": "红点 = 该任务序列峰值（图示标记，不构成统计结论）",
    "obs.spark.noLatency": "该任务的样本没有 latency_s：只能画基线，画不出曲线。",
    "obs.spark.versions": "涉及版本",
    "obs.models.title": "模型使用",
    "obs.col.model": "模型",
    "obs.col.runs": "覆盖任务数",
    "obs.models.note": "计数口径：数据面把 run_log 与观影包 <span class=\"mono\">stats.models_used</span> 的登记逐条累加（同一任务在两处登记会被计两次）；权威模型字段待 003。",
    "obs.models.none": "数据面未登记模型（零 token 的 scan 不调模型）。",
    "obs.cacheNote": "缓存命中的窗口不产生调用，故不在样本内（见上方声明第 2 条）。",
    "obs.parseNote": "解析失败 ≠ 未命中：这是与 FR-069 同一条纪律。",
    "obs.empty.title": "暂无调用数据",
    "obs.empty.hint": "先跑一次 <span class=\"mono\">panoptes analyze</span>。零 token 的 <span class=\"mono\">panoptes scan</span> 只产出免费信号层（L0），不产生任何模型调用——面板为空是「还没跑过 analyze」，不是面板故障。",
    "obs.lastAt": "最后更新时间",
    "obs.diag.title": "数据源说明（数据面自报，原文，未翻译）",
    "obs.diag.errors": "请求错误（原文）",
    "obs.mode.dev": "数据面：本机 runs/（实测产物）",
    "obs.mode.demo": "数据面不可达：示例数据源",
  },
  en: {
    "obs.title": "Dual-speed model observability",
    "obs.sub": "Calls, measured latency and parse failures for the fast and slow channels (basis and window labelled in-page)",
    "obs.scope.title": "Scope",
    "obs.scope.global": "Recent, all tasks",
    "obs.scope.global.desc": "Every package under runs/ (aggregated by the data plane)",
    "obs.scope.task": "Current task",
    "obs.scope.unavailable": "Per-task figures need per-task aggregates from the 003 contract; this page never recomputes percentiles locally, so the per-task view waits for that contract (FR-037, explicit degradation).",
    "obs.window": "Statistical window (data-plane <span class=\"mono\">window</span> field, verbatim)",
    "obs.generated": "Data-plane generated at",
    "obs.rule": "Attribution rule (inferred by the data plane): <span class=\"mono\">v-sweep</span> / <span class=\"mono\">v-gap</span> → fast, <span class=\"mono\">v-track</span> → slow; versions outside this table land under “unmapped”.",
    "obs.channel.fast": "Fast channel",
    "obs.channel.fast.desc": "Coarse sweep and gap trigger (v-sweep / v-gap)",
    "obs.channel.strong": "Slow channel (strong model)",
    "obs.channel.strong.desc": "Tracking and continuity checks (v-track)",
    "obs.channel.other": "Unmapped channel",
    "obs.channel.other.desc": "Prompt versions outside the data-plane mapping table (see the per-version table below)",
    "obs.kpi.calls": "Calls",
    "obs.kpi.parseFail": "Parse failures",
    "obs.kpi.p50": "p50 latency",
    "obs.kpi.p95": "p95 latency",
    "obs.kpi.max": "max latency",
    "obs.kpi.min": "min latency",
    "obs.kpi.tokens": "Calls with token counts",
    "obs.noChannelData": "No records for this channel: it is absent from the data-plane by_channel list.",
    "obs.noAgg": "no percentiles",
    "obs.noMetric": "Records exist but <span class=\"mono\">latency_s</span> is missing: latency statistics are unavailable — no estimation, no interpolation (FR-039).",
    "obs.notes.title": "Measurement basis & attribution (verbatim from the data plane)",
    "obs.notes.lead": "The statements below come from the data plane (<span class=\"mono\">web/server.py</span>): shown verbatim, not translated with the UI; FR-038 requires the “channel attribution inferred from prompt versions” disclosure to be visible.",
    "obs.prompt.table": "Per prompt version",
    "obs.col.prompt": "Prompt version",
    "obs.col.calls": "Calls",
    "obs.col.parseFail": "Parse-failed",
    "obs.col.tokens": "With tokens",
    "obs.prompt.none": "The data plane returned no per-prompt aggregation (by_prompt is empty).",
    "obs.prompt.missing": "This version has records but no latency values (latency_s all null), so no percentiles are shown.",
    "obs.spark.title": "Per-window latency distribution",
    "obs.spark.lead": "The line plots raw <span class=\"mono\">samples[]</span> values from the data plane (grouped per task, sorted by window start inside a task); percentiles and failure counts always come from data-plane aggregates — the front end never recomputes them.",
    "obs.spark.seq": "{n} windows plotted",
    "obs.spark.peak": "red dot = series peak (plot marker only, not a statistic)",
    "obs.spark.noLatency": "This task's samples carry no latency_s: only a baseline can be drawn, not a curve.",
    "obs.spark.versions": "Versions involved",
    "obs.models.title": "Models used",
    "obs.col.model": "Model",
    "obs.col.runs": "Covered tasks",
    "obs.models.note": "Counting basis: the data plane adds up every entry in run_log and package <span class=\"mono\">stats.models_used</span> (a task listing the same model twice counts twice); the authoritative model field awaits 003.",
    "obs.models.none": "The data plane registered no model (a zero-token scan calls no model).",
    "obs.cacheNote": "Cached windows produce no call and are therefore absent from the samples (see statement 2 above).",
    "obs.parseNote": "Parse failure ≠ miss: the same discipline as FR-069.",
    "obs.empty.title": "No call data",
    "obs.empty.hint": "Run <span class=\"mono\">panoptes analyze</span> once first. A zero-token <span class=\"mono\">panoptes scan</span> only produces the free-signal layer (L0) and makes no model call — an empty panel means “analyze has not run yet”, not a broken panel.",
    "obs.lastAt": "Last updated",
    "obs.diag.title": "Data-source notes (verbatim from the data plane, untranslated)",
    "obs.diag.errors": "Request errors (verbatim)",
    "obs.mode.dev": "Data plane: local runs/ (measured artifacts)",
    "obs.mode.demo": "Data plane unreachable: sample data source",
  },
});

/* ------------------------------------------------------------------ 小工具 */
const sec = (v) => (v === null || v === undefined || !isFinite(v) ? "—" : `${Number(v).toFixed(2)} s`);
const int = (v) => (v === null || v === undefined || !isFinite(v) ? "—" : String(Math.round(v)));
const hasAgg = (c) => c && c.n !== undefined && c.latency_p50 !== undefined;

const CHANNEL_ORDER = ["fast", "strong", "other"];
const channelMeta = (k) => ({
  fast: { title: t("obs.channel.fast"), desc: t("obs.channel.fast.desc"), icon: "sparkle", tone: "blue" },
  strong: { title: t("obs.channel.strong"), desc: t("obs.channel.strong.desc"), icon: "cpu", tone: "grey" },
  other: { title: t("obs.channel.other"), desc: t("obs.channel.other.desc"), icon: "info", tone: "amber" },
}[k] || { title: k, desc: "", icon: "info", tone: "grey" });

const noteList = (items) => `<ul style="margin:6px 0 0;padding-left:18px;">${items.map((s) => `<li>${esc(s)}</li>`).join("")}</ul>`;

function diagBlock() {
  const notes = Store.notes || [];
  const errors = Store.errors || [];
  if (!notes.length && !errors.length) return "";
  return `<div class="cfg-notes">
    ${notes.length ? `<div class="hint">${esc(t("obs.diag.title"))}</div>${noteList(notes)}` : ""}
    ${errors.length ? `<div class="hint" style="margin-top:8px;">${esc(t("obs.diag.errors"))}</div>${noteList(errors)}` : ""}
  </div>`;
}

/* ------------------------------------------------------------------ 卡片 */
function scopeCard(obs) {
  return card(esc(t("obs.scope.title")), `
    <div class="row row-gap wrap">
      <span class="pill blue">${esc(t("obs.scope.global"))}</span>
      <span class="hint">${esc(t("obs.scope.global.desc"))}</span>
      <span class="spacer"></span>
      <span class="pill dashed" aria-disabled="true">${esc(t("obs.scope.task"))}</span>
    </div>
    <div class="hint" style="margin-top:8px;">${esc(t("obs.scope.unavailable"))}</div>
    ${kv([
      [t("obs.window"), obs.window ? `<span class="hint-ink">${esc(obs.window)}</span>` : `<span class="faint">${esc(t("common.none"))}</span>`],
      [t("obs.generated"), obs.generated_at ? `<span class="mono">${esc(obs.generated_at)}</span>` : `<span class="faint">${esc(t("common.none"))}</span>`],
    ])}`, { hero: true });
}

function channelCard(c) {
  const meta = channelMeta(c.channel);
  const ok = hasAgg(c);
  const body = !c.present
    ? empty(esc(t("obs.noChannelData")), "", "gauge")
    : `<div class="cfg-kpis">
        <div class="cfg-kpi"><div class="k">${esc(t("obs.kpi.calls"))}</div><div class="v">${esc(int(c.n))}</div></div>
        <div class="cfg-kpi"><div class="k">${esc(t("obs.kpi.parseFail"))}</div><div class="v">${esc(int(c.parse_failed))}</div></div>
      </div>
      ${ok ? kv([
        [t("obs.kpi.p50"), `<span class="cfg-vnum">${esc(sec(c.latency_p50))}</span>`],
        [t("obs.kpi.p95"), `<span class="cfg-vnum">${esc(sec(c.latency_p95))}</span>`],
        [t("obs.kpi.max"), `<span class="cfg-vnum">${esc(sec(c.latency_max))}</span>`],
        [t("obs.kpi.min"), `<span class="cfg-vnum">${esc(sec(c.latency_min))}</span>`],
        [t("obs.kpi.tokens"), `<span class="mono">${esc(int(c.calls_with_tokens))}</span>`],
      ]) : `<div style="margin-top:10px;">${notice(t("obs.noMetric"), "dashed")}</div>`}`;
  return card(
    `<span class="cfg-chan-hd"><span class="ico-wrap">${icon(meta.icon, { size: 16 })}</span>
      <span><span class="t">${esc(meta.title)}</span><span class="s" style="display:block;">${esc(meta.desc)}</span></span></span>`,
    body,
    { right: ok ? pill(esc(t("common.measured")), "green") : pill(esc(t("obs.noAgg")), "grey") });
}

function promptTable(rows) {
  if (!rows.length) return empty(esc(t("obs.prompt.none")), "", "table");
  return `<div class="cfg-tblwrap"><table class="tbl">
    <thead><tr>
      <th data-i18n="obs.col.prompt">${esc(t("obs.col.prompt"))}</th>
      <th class="r" data-i18n="obs.col.calls">${esc(t("obs.col.calls"))}</th>
      <th class="r">p50</th><th class="r">p95</th><th class="r">max</th>
      <th class="r" data-i18n="obs.col.parseFail">${esc(t("obs.col.parseFail"))}</th>
      <th class="r" data-i18n="obs.col.tokens">${esc(t("obs.col.tokens"))}</th>
    </tr></thead>
    <tbody>${rows.map((r) => `<tr>
      <td><span class="tag-mono">${esc(r.prompt_version || "—")}</span></td>
      <td class="r"><span class="num">${esc(int(r.n))}</span></td>
      <td class="r"><span class="mono">${esc(sec(r.latency_p50))}</span></td>
      <td class="r"><span class="mono">${esc(sec(r.latency_p95))}</span></td>
      <td class="r"><span class="mono">${esc(sec(r.latency_max))}</span></td>
      <td class="r">${r.parse_failed === undefined ? `<span class="faint">—</span>`
        : r.parse_failed ? pill(esc(int(r.parse_failed)), "amber") : `<span class="num">0</span>`}</td>
      <td class="r"><span class="num">${esc(int(r.calls_with_tokens))}</span></td>
    </tr>`).join("")}</tbody>
  </table></div>
  ${rows.some((r) => r.latency_p50 === undefined) ? `<div class="hint" style="margin-top:8px;">${esc(t("obs.prompt.missing"))}</div>` : ""}`;
}

function sparkRows(samples) {
  const byTask = new Map();
  for (const s of samples) {
    const k = s.task || "—";
    if (!byTask.has(k)) byTask.set(k, []);
    byTask.get(k).push(s);
  }
  const tasks = [...byTask.entries()];
  return tasks.map(([task, rows]) => {
    const sorted = rows
      .map((r, i) => [r, i])
      .sort((a, b) => {
        const ta = a[0].t_start, tb = b[0].t_start;
        if (ta === null || ta === undefined) return 1;
        if (tb === null || tb === undefined) return -1;
        return ta === tb ? a[1] - b[1] : ta - tb;
      })
      .map(([r]) => r);
    const vals = sorted.map((r) => r.latency_s);
    const finite = vals.filter((v) => isFinite(v));
    const versions = [...new Set(sorted.map((r) => r.prompt_version).filter(Boolean))];
    return `<div class="cfg-spark-row">
      <div>
        <div class="nm">${esc(task)}</div>
        <div class="hint" style="margin-top:4px;">${esc(t("obs.spark.versions"))}：${versions.map((v) => `<span class="tag-mono">${esc(v)}</span>`).join(" ")}</div>
      </div>
      <div>${sparkline(vals, { h: 56 })}
        ${finite.length ? `<div class="hint" style="margin-top:5px;">${esc(t("obs.spark.peak"))}</div>`
          : `<div class="hint" style="margin-top:5px;">${esc(t("obs.spark.noLatency"))}</div>`}
      </div>
      <div class="st">${esc(t("obs.spark.seq", LANG, { n: sorted.length }))}</div>
    </div>`;
  }).join("");
}

function modelsTable(rows) {
  return `<div class="cfg-tblwrap"><table class="tbl">
    <thead><tr>
      <th data-i18n="obs.col.model">${esc(t("obs.col.model"))}</th>
      <th class="r" data-i18n="obs.col.runs">${esc(t("obs.col.runs"))}</th>
    </tr></thead>
    <tbody>${rows.map((m) => `<tr>
      <td><span class="tag-mono">${esc(m.model || "—")}</span></td>
      <td class="r"><span class="num">${esc(int(m.runs))}</span></td>
    </tr>`).join("")}</tbody>
  </table></div>`;
}

/* ------------------------------------------------------------------ 视图 */
export async function view(ctx) {
  ctx.setTitle(t("obs.title"), t("obs.sub"));
  const obs = await getObservability();
  const samples = obs.samples || [];
  const byChannel = obs.by_channel || [];
  const byPrompt = obs.by_prompt || [];
  const models = obs.models_used || obs.by_model || [];   // api.js 的兜底形状用的是 by_model
  const notes = obs.notes || [];
  const present = new Map(byChannel.map((c) => [c.channel, c]));
  const chans = CHANNEL_ORDER
    .filter((k) => k !== "other" || present.has("other"))
    .map((k) => (present.has(k) ? { ...present.get(k), present: true } : { channel: k, present: false }));

  const head = pageHead(esc(t("obs.title")), esc(t("obs.sub")),
    `${dotPill(esc(t(Store.mode === "dev" ? "obs.mode.dev" : "obs.mode.demo")), Store.mode === "dev" ? "ok" : "dashed")}
     <button class="btn sm" id="obsReload" style="margin-left:8px;">${icon("refresh", { size: 14 })}${esc(t("common.refresh"))}</button>`);

  const notesCard = card(esc(t("obs.notes.title")), `
    <div class="hint" style="margin-bottom:8px;">${t("obs.notes.lead")}</div>
    ${notes.length ? notice(noteList(notes), "dashed") : notice(esc(t("obs.empty.title")), "warn")}
    <div class="hint" style="margin-top:10px;">${t("obs.rule")}</div>
    <div class="hint" style="margin-top:6px;">${t("obs.cacheNote")} ${t("obs.parseNote")}</div>`);

  const emptyBlock = `
    ${card(null, `${empty(esc(t("obs.empty.title")), t("obs.empty.hint"), "gauge")}
      <div class="row row-gap wrap" style="justify-content:center;gap:14px;padding-bottom:8px;">
        <span class="hint">${esc(t("obs.lastAt"))}：<span class="mono">${esc(obs.generated_at || Store.updatedAt || "—")}</span></span>
      </div>${diagBlock() ? `<div style="padding:0 12px 12px;">${diagBlock()}</div>` : ""}`, { hero: true })}`;

  const full = `
    <div class="g2" style="align-items:start;">${chans.map(channelCard).join("")}</div>
    ${notesCard}
    ${card(esc(t("obs.prompt.table")), promptTable(byPrompt))}
    ${card(esc(t("obs.spark.title")), `
      <div class="hint" style="margin-bottom:10px;">${t("obs.spark.lead")}</div>
      ${samples.length ? sparkRows(samples) : empty(esc(t("obs.empty.title")), "", "spike")}`)}
    ${card(esc(t("obs.models.title")),
      models.length ? `${modelsTable(models)}<div class="hint" style="margin-top:10px;">${t("obs.models.note")}</div>`
        : `${empty(esc(t("obs.models.none")), "", "cpu")}`)}`;

  const render = () => {
    ctx.main.innerHTML = head + scopeCard(obs) + (samples.length ? full : `${emptyBlock}${notesCard}`);
  };
  render();

  const btn = ctx.main.querySelector("#obsReload");
  if (btn) btn.onclick = async () => {
    btn.disabled = true;
    await view(ctx);          // 重取（本页无缓存，getObservability 每次都会请求）
  };
}
