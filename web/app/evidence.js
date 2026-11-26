/* ============================================================================
   011 证据抽屉：报告/工作台共用
   - 数据来自 /api/evidence 与 /api/claims（服务端已按 task+tenant+user 收窄）
   - 只呈现 Observation/Claim 原文与引用；不在前端重算判定
   ========================================================================== */
import { LANG, registerDict } from "./i18n.js?v=20261028a";
import { listEvidence, listClaims } from "./api.js?v=20261118d";
import { esc, icon } from "./ui.js";

registerDict({
  zh: {
    "agent.evidence.title": "Agent 证据与结论",
    "agent.evidence.lead": "Observation 是可引用的事实；Claim 是带状态与引用的结论。未查看/未检索不做否定。",
    "agent.evidence.empty": "该任务还没有 Agent 证据记录（旧任务或未执行 A2/A3）。",
    "agent.evidence.obs": "证据项",
    "agent.evidence.claims": "结论项",
    "agent.evidence.state": "状态",
    "agent.evidence.citations": "引用",
    "agent.evidence.cited": "被引用",
    "agent.evidence.open": "打开工作台",
  },
  en: {
    "agent.evidence.title": "Agent evidence & claims",
    "agent.evidence.lead": "Observations are citable facts; Claims are conclusions with state and citations. Not viewed/searched is never a denial.",
    "agent.evidence.empty": "No Agent evidence for this task yet (legacy task or A2/A3 not run).",
    "agent.evidence.obs": "Observations",
    "agent.evidence.claims": "Claims",
    "agent.evidence.state": "State",
    "agent.evidence.citations": "Citations",
    "agent.evidence.cited": "Cited",
    "agent.evidence.open": "Open workbench",
  },
});

const lx = (obj) => (obj && (obj[LANG] || obj.zh || obj.en)) || "";

export async function mountAgentEvidence(host, taskId) {
  if (!host || !taskId) return;
  let observations = [];
  let claims = [];
  try {
    const [ev, cl] = await Promise.all([listEvidence(taskId), listClaims(taskId)]);
    observations = ev.observations || [];
    claims = cl.claims || [];
  } catch {
    return;
  }
  if (!observations.length && !claims.length) {
    host.innerHTML = `<div class="hint">${esc(LANG === "en"
      ? "No Agent evidence for this task yet (legacy task or A2/A3 not run)."
      : "该任务还没有 Agent 证据记录（旧任务或未执行 A2/A3）。")}</div>`;
    return;
  }
  const cited = new Set(claims.flatMap((c) => c.evidence_ids || []));
  // 纯文本展示位：去掉模型文本里的 markdown 标记，避免 **/==/` 字面残留。
  const plainMd = (s) => String(s || "").replace(/\*\*/g, "").replace(/==/g, "").replace(/`/g, "");
  const obsHtml = observations.slice(0, 40).map((o) => {
    const summary = plainMd(lx(o.content?.summary));
    const frame = o.evidence_ref?.frame_path || "";
    const frameHtml = frame
      ? (frame.startsWith("/")
        ? `<a class="mono" href="${esc(frame)}" target="_blank" rel="noopener">${esc(frame.split("/").pop())}</a>`
        : `<span class="mono">${esc(frame.split("/").pop())}</span>`)
      : "";
    return `<li><span class="mono">${esc(o.observation_id)}</span>
      · ${esc(o.modality || "")} · ${esc(summary)}
      ${frameHtml ? ` · ${frameHtml}` : ""}
      ${cited.has(o.observation_id) ? ` · <b>${esc(LANG === "en" ? "cited" : "被引用")}</b>` : ""}</li>`;
  }).join("");
  const claimsHtml = claims.slice(0, 40).map((c) => {
    const statement = plainMd(lx(c.statement));
    return `<li><span class="mono">${esc(c.claim_id)}</span>
      · <b>${esc(c.state)}</b> · ${esc(statement)}
      · ${esc(LANG === "en" ? "evidence" : "证据")} ${esc(String((c.evidence_ids || []).length))}</li>`;
  }).join("");
  host.innerHTML = `<div class="card pad">
    <div class="row"><b>${icon("eye", { size: 14 })} ${esc(LANG === "en" ? "Agent evidence & claims" : "Agent 证据与结论")}</b></div>
    <div class="hint" style="margin:6px 0 10px;">${esc(LANG === "en"
      ? "Observations are citable facts; Claims carry state and citations."
      : "Observation 是可引用的事实；Claim 是带状态与引用的结论。")}</div>
    ${obsHtml ? `<div class="hint"><b>${esc(LANG === "en" ? "Observations" : "证据项")}</b></div><ul class="hint">${obsHtml}</ul>` : ""}
    ${claimsHtml ? `<div class="hint"><b>${esc(LANG === "en" ? "Claims" : "结论项")}</b></div><ul class="hint">${claimsHtml}</ul>` : ""}
  </div>`;
}
