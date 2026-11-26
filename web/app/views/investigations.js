/* ============================================================================
   勘查列表与详情（spec 032 · US1）
   - 左：当前用户的勘查；右：答案（结论/证据/缺口）、覆盖、预算、能力清单
   - 纪律：一切数字来自 /api/investigations*，前端不重算覆盖与成本
   ========================================================================== */
import { Store, req } from "../api.js?v=20261118d";
import { esc } from "../ui.js";
import { createSessionWorkbench } from "../session.js?v=20261118a";

const dict = {
  zh: {
    title: "勘查",
    sub: "模型决定看哪里；未看的地方必须列出来。",
    empty: "还没有勘查或调查会话记录。可在对话页附带视频提问或调用 /api/investigation-sessions。",
    loading: "加载中…",
    claims: "结论",
    gaps: "未覆盖区间",
    coverage: "覆盖",
    budget: "预算",
    caps: "能力清单",
    steps: "步骤",
    model: "模型",
    status: "状态",
    none: "无",
    none_seen: "本页只读；发起勘查请走接口或任务页。",
    evidence: "证据",
    inspected: "细看",
    indexed: "仅索引",
    unknown: "未看",
    failed: "取证失败",
    tokens: "token",
    frames: "帧",
    secs: "秒",
  },
  en: {
    title: "Investigations",
    sub: "The model decides where to look; unwatched spans must be listed.",
    empty: "No investigations or session dossiers yet. Ask with a video in chat or call /api/investigation-sessions.",
    loading: "Loading…",
    claims: "Claims",
    gaps: "Uncovered spans",
    coverage: "Coverage",
    budget: "Budget",
    caps: "Capabilities",
    steps: "Steps",
    model: "Model",
    status: "Status",
    none: "none",
    none_seen: "Read-only page; start an investigation via the API or the task page.",
    evidence: "evidence",
    inspected: "inspected",
    indexed: "indexed",
    unknown: "unwatched",
    failed: "failed",
    tokens: "tokens",
    frames: "frames",
    secs: "s",
  },
};

const fmt = (n, digits = 1) => Number(n ?? 0).toFixed(digits).replace(/\.0$/, "");

export function view(ctx) {
  const L = () => (Store.lang === "en" ? "en" : "zh");
  const t = (k) => dict[L()][k] || dict.zh[k] || k;
  const state = { items: [], current: null, detail: null, sessionWorkbench: null };

  ctx.main.innerHTML = `
    <div class="page-head">
      <div>
        <h1>${esc(t("title"))}</h1>
        <p class="inv-muted">${esc(t("sub"))}</p>
      </div>
      <div class="inv-muted">${esc(t("none_seen"))}</div>
    </div>
    <div class="inv-grid">
      <div class="inv-list" id="inv-list"><div class="inv-empty">${esc(t("loading"))}</div></div>
      <div id="inv-detail"><div class="inv-empty">${esc(t("empty"))}</div></div>
    </div>`;

  const listEl = ctx.main.querySelector("#inv-list");
  const detailEl = ctx.main.querySelector("#inv-detail");

  function renderList() {
    if (!state.items.length) {
      listEl.innerHTML = `<div class="inv-empty">${esc(t("empty"))}</div>`;
      return;
    }
    listEl.innerHTML = state.items.map((it) => {
      const title = it._kind === "session"
        ? (it.goal?.[L()] || it.goal?.zh || it.goal?.en || it.investigation_id)
        : (it.video_id || it.investigation_id || "—");
      const sub = it._kind === "session"
        ? `Session · r${esc(String(it.working_set_revision ?? 0))}`
        : `${esc(it.role_id || "")} · v${esc(String(it.state_version ?? 1))}`;
      return `
      <div class="inv-item ${it.investigation_id === state.current ? "active" : ""}"
           data-id="${esc(it.investigation_id)}" data-kind="${esc(it._kind || "legacy")}">
        <div><strong>${esc(String(title || "—").slice(0, 48))}</strong></div>
        <div class="inv-muted">
          <span class="inv-badge">${esc(it.status)}</span>
          ${sub}
        </div>
        <div class="inv-muted">${esc(it.as_of || it.created_at || "")}</div>
      </div>`;
    }).join("");
    listEl.querySelectorAll(".inv-item").forEach((el) => {
      el.addEventListener("click", () => select(el.dataset.id, el.dataset.kind));
    });
  }

  function spanLines(items, label, extra) {
    if (!items || !items.length) return `<div class="inv-muted">${esc(t("none"))}</div>`;
    return items.map((s) => {
      const a = fmt(s.t_start), b = fmt(s.t_end);
      const tail = extra ? ` · ${esc(extra(s))}` : "";
      return `<div class="inv-muted">${esc(label)} ${a}–${b}${t("secs")}${tail}</div>`;
    }).join("");
  }

  function renderDetail() {
    const d = state.detail;
    if (!d) {
      detailEl.innerHTML = `<div class="inv-empty">${esc(t("empty"))}</div>`;
      return;
    }
    const answer = d.answer || {};
    const cov = d.coverage || answer.coverage || {};
    const budget = d.budget || {};
    const dims = budget.dims || {};
    const claims = (answer.claims || []).map((c) => `
      <div class="inv-claim">
        <div><strong>${esc(c.statement_zh || "")}</strong></div>
        <div class="inv-muted">${esc(c.statement_en || "")}</div>
        <div class="inv-muted">
          <span class="inv-badge">${esc(c.kind)}</span>
          <span class="inv-badge">${esc(c.status)}</span>
          ${fmt(c.t_start)}–${fmt(c.t_end)}${t("secs")} ·
          ${esc(t("evidence"))} ${(c.evidence || []).length}
        </div>
      </div>`).join("") || `<div class="inv-muted">${esc(t("none"))}</div>`;

    const gaps = (answer.gaps || []).map((g) => `
      <div class="inv-muted">${esc(g.kind)} ${fmt(g.t_start)}–${fmt(g.t_end)}${t("secs")}
        ${g.reason_zh ? "· " + esc(g.reason_zh) : ""}</div>`).join("")
      || `<div class="inv-muted">${esc(t("none"))}</div>`;

    const caps = (d.capabilities || []).map((c) => `
      <div class="inv-muted"><span class="inv-badge">${esc(c.status)}</span>
        <code>${esc(c.op)}</code>${c.note ? " · " + esc(c.note) : ""}</div>`).join("");

    const steps = (d.steps || []).map((s) => `
      <div class="inv-muted">#${esc(String(s.step_seq))} ${esc(s.phase)} ${esc(s.op || "")}
        ${s.decision}${s.rejection_code ? " · " + esc(s.rejection_code) : ""}</div>`).join("")
      || `<div class="inv-muted">${esc(t("none"))}</div>`;

    detailEl.innerHTML = `
      <div class="page-card">
        <div class="inv-kv">
          <div class="inv-muted">${esc(t("status"))}</div><div>${esc(d.status)}</div>
          <div class="inv-muted">${esc(t("model"))}</div>
          <div>${esc((d.model && d.model.label) || "—")}</div>
          <div class="inv-muted">id</div><div><code>${esc(d.investigation_id)}</code></div>
        </div>
      </div>
      <div class="page-card">
        <h3>${esc(t("claims"))}</h3>${claims}
      </div>
      <div class="page-card">
        <h3>${esc(t("coverage"))}</h3>
        <div class="inv-muted">${fmt(cov.accounted_s)} / ${fmt(cov.duration_s)}${t("secs")}</div>
        ${spanLines(cov.inspected, t("inspected"), (s) => s.precision)}
        ${spanLines(cov.indexed, t("indexed"), (s) => s.source)}
        ${spanLines(cov.unknown, t("unknown"))}
        ${spanLines(cov.failed, t("failed"), (s) => s.reason_code)}
      </div>
      <div class="page-card">
        <h3>${esc(t("gaps"))}</h3>${gaps}
      </div>
      <div class="page-card">
        <h3>${esc(t("budget"))}</h3>
        <div class="inv-muted">
          ${esc(budget.preset || "")} ·
          ${esc(t("tokens"))} ${fmt((dims.tokens || {}).used, 0)}/${fmt((dims.tokens || {}).total, 0)} ·
          ${esc(t("frames"))} ${fmt((dims.frames || {}).used, 0)}/${fmt((dims.frames || {}).total, 0)}
        </div>
      </div>
      <div class="page-card"><h3>${esc(t("caps"))}</h3>${caps}</div>
      <div class="page-card"><h3>${esc(t("steps"))}</h3>${steps}</div>`;
  }

  async function select(id, kind = "legacy") {
    state.current = id;
    renderList();
    state.sessionWorkbench?.destroy();
    state.sessionWorkbench = null;
    if (kind === "session") {
      state.sessionWorkbench = createSessionWorkbench(detailEl, {
        sessionId: id,
        request: req,
        lang: L(),
      });
      await state.sessionWorkbench.load();
      return;
    }
    detailEl.innerHTML = `<div class="inv-empty">${esc(t("loading"))}</div>`;
    try {
      const [detail, answer] = await Promise.all([
        req(`/api/investigations/${encodeURIComponent(id)}`),
        req(`/api/investigations/${encodeURIComponent(id)}/answer`).catch(() => null),
      ]);
      state.detail = { ...detail, answer: (answer && answer.answer) || null };
      renderDetail();
    } catch (err) {
      detailEl.innerHTML = `<div class="inv-empty">${esc(String(err.message || err))}</div>`;
    }
  }

  (async () => {
    try {
      const [sessionsRes, legacyRes] = await Promise.all([
        req("/api/investigation-sessions?limit=50").catch(() => ({ items: [] })),
        req("/api/investigations?limit=50").catch(() => ({ items: [] })),
      ]);
      const sessionItems = (sessionsRes.items || []).map((it) => ({ ...it, _kind: "session" }));
      const legacyItems = (legacyRes.items || []).map((it) => ({ ...it, _kind: "legacy" }));
      state.items = [...sessionItems, ...legacyItems];
      renderList();
      if (state.items.length) select(state.items[0].investigation_id, state.items[0]._kind);
    } catch (err) {
      listEl.innerHTML = `<div class="inv-empty">${esc(String(err.message || err))}</div>`;
    }
  })();

  return { destroy() { state.sessionWorkbench?.destroy(); } };
}
