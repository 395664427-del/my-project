/* ============================================================================
   012 深推理：取证轨迹与覆盖卡片
   - 每轮展示“看了哪里 / 看了几帧 / 填了几个槽位 / 花了多少”
   - 覆盖卡片区分细看 / 仅索引 / 未查看；未查看不会被说成“没有发生”
   - 三色覆盖条借鉴 duty 原型的 coverage-track 形态：比例条只做展示，
     精确区间仍以文字读数为准（与 010 空间视图“显示量必须同时给原始值”同纪律）
   - 只渲染后端返回的结构化字段，前端不计算结论
   ========================================================================== */
import { t, LANG, registerDict } from "./i18n.js?v=20261028a";
import { esc, icon } from "./ui.js";

registerDict({
  zh: {
    "reason.title": "深推理轨迹",
    "reason.round": "第 {n} 轮",
    "reason.rounds": "{n} 轮",
    "reason.windows": "窗口 {n} 个",
    "reason.frames": "{n} 帧",
    "reason.calls": "{n} 次调用",
    "reason.slots": "槽位 {filled}/{total}",
    "reason.termination": "终止：{reason}",
    "reason.none": "本次没有深推理轨迹。",
    "reason.coverage.title": "证据覆盖",
    "reason.coverage.fine": "细看",
    "reason.coverage.index": "仅索引",
    "reason.coverage.unscanned": "未查看",
    "reason.coverage.seconds": "{n} 秒 / {ranges} 段",
    "reason.coverage.sufficient": "证据足够",
    "reason.coverage.insufficient": "证据不足（未看全不代表没有）",
    "reason.coverage.indexVersion": "索引版本",
    "reason.citation": "引用 {n} 条",
  },
  en: {
    "reason.title": "Deep reasoning trace",
    "reason.round": "Round {n}",
    "reason.rounds": "{n} round(s)",
    "reason.windows": "{n} window(s)",
    "reason.frames": "{n} frame(s)",
    "reason.calls": "{n} call(s)",
    "reason.slots": "slots {filled}/{total}",
    "reason.termination": "Terminated: {reason}",
    "reason.none": "No deep-reasoning trace for this run.",
    "reason.coverage.title": "Evidence coverage",
    "reason.coverage.fine": "Watched",
    "reason.coverage.index": "Index only",
    "reason.coverage.unscanned": "Unviewed",
    "reason.coverage.seconds": "{n} s / {ranges} range(s)",
    "reason.coverage.sufficient": "Sufficient evidence",
    "reason.coverage.insufficient": "Insufficient (unviewed is not 'absent')",
    "reason.coverage.indexVersion": "Index version",
    "reason.citation": "{n} citation(s)",
  },
});

const TERMINATION = {
  sufficient: ["证据足够", "Sufficient evidence"],
  budget: ["预算触顶", "Budget exhausted"],
  low_gain: ["新增证据不足", "Low marginal gain"],
  oscillation: ["候选来回摆动", "Candidate oscillation"],
  failed: ["执行失败", "Failed"],
  cancelled: ["已取消", "Cancelled"],
};

function terminationLabel(reason) {
  const pair = TERMINATION[reason] || [reason || "—", reason || "—"];
  return LANG === "en" ? pair[1] : pair[0];
}

export function mergeTimeRanges(ranges) {
  const rows = Array.isArray(ranges) ? ranges : [];
  const spans = rows
    .map((row) => [
      Number(row.start_s ?? row.t_start ?? 0),
      Number(row.end_s ?? row.t_end ?? 0),
    ])
    .filter(([a, b]) => Number.isFinite(a) && Number.isFinite(b) && b > a)
    .sort((x, y) => x[0] - y[0] || x[1] - y[1]);
  const merged = [];
  for (const [a, b] of spans) {
    if (merged.length && a <= merged[merged.length - 1][1] + 1e-6) {
      merged[merged.length - 1][1] = Math.max(merged[merged.length - 1][1], b);
    } else {
      merged.push([a, b]);
    }
  }
  return merged;
}

export function mergedSeconds(ranges) {
  const seconds = mergeTimeRanges(ranges).reduce(
    (sum, [a, b]) => sum + Math.max(0, b - a),
    0,
  );
  return Math.round(seconds * 10) / 10;
}

function rangesText(ranges) {
  const rows = Array.isArray(ranges) ? ranges : [];
  return t("reason.coverage.seconds", {
    n: mergedSeconds(rows), ranges: rows.length,
  });
}

/* 覆盖数据有两个世代：v1（answer.reasoning.coverage：scanned_ranges/unscanned_ranges）
   与 v2（answer.coverage_v2：ranges/gaps + evidence_status，2026-10-25 §6.1 起）。
   这里统一归一成 v1 形状供条形/图例/链路条消费；两处都没有时原样返回（可能为空）。 */
export function normalizeCoverage(answer) {
  const legacy = answer?.reasoning?.coverage || {};
  if (legacy.scanned_ranges || legacy.unscanned_ranges || legacy.level) return legacy;
  const v2 = answer?.coverage_v2;
  if (v2 && v2.scope) {
    const ranges = v2.ranges || [];
    const gaps = v2.gaps || [];
    return {
      level: "coverage_v2",
      scope: v2.scope,
      scanned_ranges: ranges.map((r) => ({ ...r, mode: r.mode, start_s: r.start_s, end_s: r.end_s })),
      unscanned_ranges: gaps.map((g) => ({ ...g, mode: "unscanned", start_s: g.start_s, end_s: g.end_s })),
      watched_frames: ranges.reduce((sum, r) => sum + (Number(r.unique_frame_count) || 0), 0),
      sufficient: v2.evidence_status === "sufficient",
      index_version: (v2.index_versions || []).join(",") || "none",
    };
  }
  const ev = answer?.evidence_coverage || {};
  const windows = ev.observed_windows || answer?.observed_windows || [];
  const covMap = ev.coverage_map || answer?.coverage_map || {};
  const unseen = ev.unseen || answer?.unseen || [];
  if (!windows.length && !unseen.length && !covMap.duration_s) return legacy;
  const scanned = windows.map((w) => ({
    mode: (w.partition === "indexed" || w.partition === "sampled") ? "index_only" : "fine",
    start_s: Number(w.start_s ?? w.t_start ?? 0),
    end_s: Number(w.end_s ?? w.t_end ?? 0),
  }));
  const unscanned = unseen.map((g) => ({
    mode: "unscanned",
    start_s: Number(g.t_start ?? g.start_s ?? 0),
    end_s: Number(g.t_end ?? g.end_s ?? 0),
  }));
  const duration = Number(covMap.duration_s || Math.max(
    0,
    ...scanned.map((r) => r.end_s),
    ...unscanned.map((r) => r.end_s),
  ));
  return {
    level: ev.level || "A2",
    scope: duration > 0 ? { time: { start_s: 0, end_s: duration } } : (ev.scope || {}),
    scanned_ranges: scanned,
    unscanned_ranges: unscanned,
    watched_frames: Number(ev.watched_frames || 0),
    sufficient: ev.sufficient != null ? Boolean(ev.sufficient) : (unscanned.length === 0 && scanned.length > 0),
    statement: ev.statement,
  };
}

export function coverageBarHtml(coverage) {
  if (!coverage || !coverage.level) return "";
  const scopeTime = coverage.scope?.time || {};
  const scanned = coverage.scanned_ranges || [];
  const fine = scanned.filter((row) => row.mode === "fine");
  const index = scanned.filter((row) => row.mode === "index_only");
  const unscanned = coverage.unscanned_ranges || [];
  const rows = [...index, ...fine, ...unscanned];
  if (!rows.length) return "";
  const scopeEnd = Number(scopeTime.end_s);
  const fallbackEnd = Math.max(...rows.map((row) => Number(row.end_s) || 0));
  const end = Number.isFinite(scopeEnd) && scopeEnd > 0 ? scopeEnd : fallbackEnd;
  const scopeStart = Number(scopeTime.start_s);
  const start = Number.isFinite(scopeStart) && scopeStart >= 0 && scopeStart < end
    ? scopeStart : 0;
  const total = end - start;
  if (!(total > 0)) return "";
  const seg = (list, cls) => list.map((row) => {
    const a = Math.max(start, Math.min(end, Number(row.start_s) || 0));
    const b = Math.max(start, Math.min(end, Number(row.end_s) || 0));
    const width = Math.max(0, ((b - a) / total) * 100);
    if (width <= 0) return "";
    return `<span class="${cls}" style="left:${((a - start) / total) * 100}%;width:${width}%"></span>`;
  }).join("");
  const item = (cls, labelKey, list) => `<span class="cov-item"><i class="cov-dot ${cls}"></i>${esc(t(labelKey))} ${esc(rangesText(list))}</span>`;
  return `<div class="cov-bar">
    <div class="cov-track" role="img" aria-label="${esc(t("reason.coverage.title"))}">${seg(index, "cov-index")}${seg(fine, "cov-fine")}</div>
    <div class="cov-legend">${item("fine", "reason.coverage.fine", fine)}${item("index", "reason.coverage.index", index)}${item("unseen", "reason.coverage.unscanned", unscanned)}</div>
  </div>`;
}

export function reasoningTraceHtml(reasoning) {
  if (!reasoning) return "";
  const rounds = reasoning.rounds || [];
  const coverage = reasoning.coverage || {};
  const termination = reasoning.termination || {};
  const rows = rounds.map((round) => {
    // trace@2 轮次是嵌套结构（locate/observe/assess）；旧快照是扁平字段，两种都读。
    const locate = round.locate || {};
    const observe = round.observe || {};
    const assess = round.assess || {};
    const windowsArr = locate.candidate_windows || round.candidate_windows || [];
    const observations = observe.observations || round.observations || [];
    const windows = windowsArr
      .map((w) => `${Number(w.start_s).toFixed(1)}–${Number(w.end_s).toFixed(1)}s`)
      .join(" · ");
    const calls = (observe.model_call_ids || []).length || Number(round.vision_calls || 0);
    // 每轮看了什么：观察时间范围 + 摘要（截断），让“怎么分析的”一眼可见。
    const obsRows = observations.map((obs) => {
      const times = (obs.frame_refs || []).map((f) => Number(f.time_s)).filter(Number.isFinite);
      const span = times.length
        ? (Math.min(...times) === Math.max(...times)
          ? `${Math.min(...times).toFixed(1)}s`
          : `${Math.min(...times).toFixed(1)}–${Math.max(...times).toFixed(1)}s`)
        : "—";
      const content = obs.content;
      const text = (content && (content[LANG] || content.zh || content.en)) || String(obs.raw_quote || "");
      const clean = String(text).replace(/\*{1,3}|#{1,3}\s?/g, "").replace(/\s+/g, " ").trim();
      return `<li class="reason-obs"><span class="mono">${esc(span)}</span>
        · ${esc(obs.observation_kind || "observe")}
        · ${t("reason.frames", { n: (obs.frame_refs || []).length })}
        <div class="hint">${esc(clean.slice(0, 200))}</div></li>`;
    }).join("");
    return `<li>
      <span class="mono">${t("reason.round", { n: Number(round.round_index ?? 1) })}</span>
      · ${esc(round.action || "observe")}
      · ${t("reason.windows", { n: windowsArr.length })}
      <span class="hint">（${esc(windows)}）</span>
      · ${t("reason.frames", { n: observe.frames_observed ?? round.frames_observed ?? 0 })}
      · ${t("reason.calls", { n: calls })}
      · ${t("reason.slots", {
        filled: assess.slot_filled ?? round.slot_filled ?? 0,
        total: assess.slot_total ?? round.slot_total ?? 0,
      })}
      · ${Math.round(Number(round.latency_ms || 0))}ms
      ${obsRows ? `<ul class="reason-obs-list">${obsRows}</ul>` : ""}
    </li>`;
  }).join("");
  const coverageLine = coverage.level
    ? `${coverageBarHtml(coverage)}<div class="hint" style="margin-top:6px;">
        ${esc(t("reason.coverage.title"))}：
        ${esc(t("reason.coverage.fine"))} ${esc(rangesText(
          (coverage.scanned_ranges || []).filter((r) => r.mode === "fine")))}
        · ${esc(t("reason.coverage.index"))} ${esc(rangesText(
          (coverage.scanned_ranges || []).filter((r) => r.mode === "index_only")))}
        · ${esc(t("reason.coverage.unscanned"))} ${esc(rangesText(coverage.unscanned_ranges))}
        · ${esc(coverage.sufficient
          ? t("reason.coverage.sufficient")
          : t("reason.coverage.insufficient"))}
      </div>`
    : "";
  return `<details class="agent-trace">
    <summary>${icon("search", { size: 13 })} ${esc(t("reason.title"))} · ${esc(t("reason.rounds", { n: rounds.length }))}</summary>
    <ul>${rows || `<li>${esc(t("reason.none"))}</li>`}</ul>
    ${coverageLine}
    ${termination.reason ? `<div class="hint" style="margin-top:4px;">${esc(
      t("reason.termination", { reason: terminationLabel(termination.reason) }))}
      <span class="mono">(${esc(termination.reason)})</span></div>` : ""}
  </details>`;
}

export function coverageCardHtml(coverage) {
  if (!coverage || !coverage.level) return "";
  const scanned = coverage.scanned_ranges || [];
  const fine = scanned.filter((row) => row.mode === "fine");
  const index = scanned.filter((row) => row.mode === "index_only");
  return `<div class="card pad" style="margin-bottom:12px;">
    <div class="row"><b>${icon("eye", { size: 14 })} ${esc(t("reason.coverage.title"))}</b>
      <span class="grow"></span>
      <span class="hint mono">${esc(coverage.index_version || "none")}</span></div>
    ${coverageBarHtml(coverage)}
    <div class="hint" style="margin-top:6px;">
      ${esc(t("reason.coverage.fine"))}：${esc(rangesText(fine))}
      · ${esc(t("reason.coverage.index"))}：${esc(rangesText(index))}
      · ${esc(t("reason.coverage.unscanned"))}：${esc(rangesText(coverage.unscanned_ranges))}
    </div>
    <div class="hint" style="margin-top:4px;">
      ${esc(coverage.sufficient
        ? t("reason.coverage.sufficient")
        : t("reason.coverage.insufficient"))}
    </div>
  </div>`;
}
