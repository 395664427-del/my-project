/* ============================================================================
   011 多视频调查简报（A4）
   - 只读已有分析产物与检索索引；没有产物时明确写“没有已分析事件”
   - 只给外观相似线索，不做身份确认/责任认定
   ========================================================================== */
import { t, registerDict, LANG } from "../i18n.js?v=20261028a";
import { Store, listVideos, investigate } from "../api.js?v=20261118d";
import { esc, icon, pill, card, notice, pageHead } from "../ui.js";

registerDict({
  zh: {
    "dossier.title": "多视频调查",
    "dossier.sub": "统一时间线、外观相似候选、覆盖缺口；不做身份确认或责任认定",
    "dossier.pick": "选择视频（至少两段）",
    "dossier.query": "可选：要找什么（如“白色面包车”）",
    "dossier.run": "开始调查",
    "dossier.running": "调查中…",
    "dossier.needTwo": "请至少选择两段视频。",
    "dossier.dev": "当前是只读/演示数据面，调查需要平台后端。",
    "dossier.failed": "调查失败：{reason}",
    "dossier.timeline": "统一时间线",
    "dossier.links": "外观相似候选（非身份结论）",
    "dossier.gaps": "覆盖缺口",
    "dossier.unexplained": "未解释时段",
    "dossier.limits": "已知局限",
    "dossier.noTimeline": "没有已分析事件；这不等于“无异常”。",
    "dossier.noLinks": "没有检索到跨视频候选；这不等于不存在关联。",
    "dossier.redline": "候选关联只代表外观相似，不能用于身份确认或责任认定。",
    "dossier.alignment": "对齐方式",
    "dossier.time": "时间",
    "dossier.video": "视频",
    "dossier.event": "事件",
    "dossier.score": "分档",
  },
  en: {
    "dossier.title": "Multi-video investigation",
    "dossier.sub": "Unified timeline, appearance-similar candidates and coverage gaps; no identity or fault determination",
    "dossier.pick": "Select videos (at least two)",
    "dossier.query": "Optional: what to look for (e.g. white van)",
    "dossier.run": "Run investigation",
    "dossier.running": "Investigating…",
    "dossier.needTwo": "Select at least two videos.",
    "dossier.dev": "The read-only/demo data plane is active; investigation needs the platform backend.",
    "dossier.failed": "Investigation failed: {reason}",
    "dossier.timeline": "Unified timeline",
    "dossier.links": "Appearance-similar candidates (not identity)",
    "dossier.gaps": "Coverage gaps",
    "dossier.unexplained": "Unexplained periods",
    "dossier.limits": "Known limitations",
    "dossier.noTimeline": "No analyzed events; this is not a 'no anomaly' conclusion.",
    "dossier.noLinks": "No cross-video candidates found; this is not proof of no relationship.",
    "dossier.redline": "Candidate links are appearance similarity only; they cannot be used for identity or fault.",
    "dossier.alignment": "Alignment",
    "dossier.time": "Time",
    "dossier.video": "Video",
    "dossier.event": "Event",
    "dossier.score": "Band",
  },
});

const lx = (obj) => (obj && (obj[LANG] || obj.zh || obj.en)) || "";

export async function view(ctx) {
  ctx.setTitle(t("dossier.title"), t("dossier.sub"));
  const params = new URLSearchParams(location.search);
  const preset = (params.get("videos") || "").split(",").filter(Boolean);
  const query = params.get("q") || "";
  let videos = [];
  let busy = false;
  let result = null;
  let error = "";

  try { videos = Store.mode === "api" ? await listVideos() : []; } catch { videos = []; }

  function render() {
    const selected = new Set([...document.querySelectorAll("[data-video]:checked")].map((x) => x.value));
    const list = videos.length
      ? `<div class="row wrap" style="gap:12px;">${videos.map((v) => `
          <label class="hint" style="display:flex;gap:6px;align-items:center;">
            <input type="checkbox" data-video value="${esc(v.id)}" ${selected.has(v.id) || (preset.includes(v.id) && !busy) ? "checked" : ""}>
            <span class="mono">${esc(v.name || v.id)}</span>
            <span>${esc(String(Math.round(v.duration_s || 0)))}s</span>
          </label>`).join("")}</div>`
      : `<div class="hint">${esc(t("dossier.pick"))}</div>`;
    const body = result ? resultHtml(result) : "";
    ctx.main.innerHTML = `${pageHead(esc(t("dossier.title")), esc(t("dossier.sub")))}
      ${card("", `
        <div class="hint" style="margin-bottom:8px;">${esc(t("dossier.pick"))}</div>
        ${list}
        <div class="row wrap" style="gap:8px;margin-top:12px;">
          <input id="dossierQuery" class="input" style="flex:1;min-width:240px;" value="${esc(query)}" placeholder="${esc(t("dossier.query"))}">
          <button class="btn primary" id="runDossier" ${busy ? "disabled" : ""}>${icon("search", { size: 14 })}${esc(busy ? t("dossier.running") : t("dossier.run"))}</button>
        </div>
        ${Store.mode !== "api" ? `<div class="hint" style="margin-top:8px;">${esc(t("dossier.dev"))}</div>` : ""}
        ${error ? `<div class="hint" style="margin-top:8px;color:var(--bad);">${esc(error)}</div>` : ""}
      `)}
      <div class="hint" style="margin:10px 0;">${esc(t("dossier.redline"))}</div>
      ${body}`;
    const btn = document.getElementById("runDossier");
    if (btn) btn.onclick = run;
  }

  function resultHtml(data) {
    if (data.status !== "ok") {
      return notice(esc(t("dossier.failed", { reason: data.reason || data.status || "—" })), "warn");
    }
    const dossier = data.dossier || {};
    const timeline = data.timeline || {};
    const entries = timeline.entries || [];
    const rows = entries.map((e) => `<tr>
      <td class="mono">${esc(e.wall_clock || `${e.t_start ?? "—"}s`)}</td>
      <td>${esc(e.video_name || e.video_id || "")}</td>
      <td>${esc(lx(e.label))}</td>
      <td>${esc(e.state || "")}</td>
      <td>${esc(e.alignment || "")}</td>
    </tr>`).join("");
    return `${card(t("dossier.timeline"), entries.length ? `
      <div class="hint">${esc(t("dossier.alignment"))}: ${esc(timeline.alignment || "unknown")}</div>
      <table class="table"><thead><tr><th>${esc(t("dossier.time"))}</th><th>${esc(t("dossier.video"))}</th><th>${esc(t("dossier.event"))}</th><th>state</th><th>alignment</th></tr></thead><tbody>${rows}</tbody></table>`
      : `<div class="hint">${esc(t("dossier.noTimeline"))}</div>`)}
      ${card(t("dossier.links"), (dossier.candidate_links || []).length
        ? (dossier.candidate_links || []).map((l) => `<div class="hint" style="margin-bottom:8px;">
            ${pill(esc(l.band || "—"), "grey")} ${esc(lx(l.label))} · ${esc(l.title || l.video_id || "")}
            · ${esc(String(l.score ?? ""))}</div>`).join("")
        : `<div class="hint">${esc(t("dossier.noLinks"))}</div>`)}
      ${card(t("dossier.gaps"), (dossier.coverage_gaps || []).length
        ? (dossier.coverage_gaps || []).map((g) => `<div class="hint">${esc(g.video_id)} · ${esc(g.reason)} · ${esc(lx(g.note))}</div>`).join("")
        : `<div class="hint">—</div>`)}
      ${card(t("dossier.unexplained"), (dossier.unexplained_periods || []).length
        ? (dossier.unexplained_periods || []).map((u) => `<div class="hint">${esc(u.video_id)} · ${esc(String(u.start_s))}–${esc(String(u.end_s))}s</div>`).join("")
        : `<div class="hint">—</div>`)}
      ${card(t("dossier.limits"), (dossier.limitations || []).length
        ? (dossier.limitations || []).map((x) => `<div class="hint">· ${esc(String(x))}</div>`).join("")
        : `<div class="hint">—</div>`)}`;
  }

  async function run() {
    const ids = [...document.querySelectorAll("[data-video]:checked")].map((x) => x.value);
    if (ids.length < 2) { error = t("dossier.needTwo"); render(); return; }
    const q = document.getElementById("dossierQuery")?.value || "";
    busy = true; error = ""; render();
    try {
      result = await investigate({ video_ids: ids, query: q, lang: LANG });
    } catch (e) {
      error = t("dossier.failed", { reason: e?.message || String(e) });
    } finally {
      busy = false;
      render();
    }
  }

  render();
  if (preset.length >= 2 && Store.mode === "api") run();
}
