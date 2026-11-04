/* ============================================================================
   S7 场景包工作台 · 原型 prototypes/packs.html
   - 左：行业包列表（真值来自引擎 loader；未实现的行业包只标「规划中」，不画假包）
   - 右：事件类型启停（租户级，写后端 + 审计）、参数只读、变更审计
   - 纪律：启停只影响**新提交**的任务；参数不提供任意键写入；非管理员只读
   ========================================================================== */
import { t, LANG, registerDict } from "../i18n.js?v=20261028a";
import { Store, getPacksPayload, updatePack, canWrite } from "../api.js?v=20261028a";
import { icon, esc, notice } from "../ui.js";

registerDict({
  zh: {
    "packs.title": "场景包工作台",
    "packs.sub": "选择行业场景包与参数版本 · 变更仅对新任务生效",
    "packs.active": "当前启用",
    "packs.recommended": "默认推荐",
    "packs.liveNote": "进行中的任务仍使用提交时选定的包版本，变更不会回溯影响。",
    "packs.planned": "更多行业包规划中",
    "packs.plannedNote": "扶梯安全 / 周界防范 / 仓储通道属于 M6 场景包扩展；当前引擎只注册了已列出的包，界面不展示不可运行的假包。",
    "packs.evTypes": "事件类型与处置指引",
    "packs.evTypesSub": "启停该类型是否纳入新任务分析；处置指引供值班参考",
    "packs.readonly": "非管理员只读 · 变更需管理员权限",
    "packs.readonlyNote": "当前账号没有场景包写权限；下面的开关只展示现状。",
    "packs.hType": "事件类型",
    "packs.hSev": "严重度",
    "packs.hAction": "处置指引",
    "packs.hOn": "启用",
    "packs.sev.high": "高",
    "packs.sev.medium": "中",
    "packs.sev.low": "低",
    "packs.params": "分析参数（{pack}）",
    "packs.paramsSub": "值来自引擎场景包 schema；参数只读，界面不提供任意键写入，也不编造范围与物理单位",
    "packs.param.source": "来源：{s}",
    "packs.audit": "变更审计",
    "packs.auditTime": "时间",
    "packs.auditWho": "操作者",
    "packs.auditField": "变更",
    "packs.auditNone": "还没有变更记录",
    "packs.saveOk": "已保存：新任务生效",
    "packs.saveFail": "保存失败",
    "packs.saving": "保存中…",
    "packs.offline": "当前未连接平台后端（{mode}），启停不可保存。",
    "packs.noPacks": "引擎没有返回任何场景包",
    "packs.noPacksHint": "检查引擎安装与 PYTHONPATH；界面不会用示例包顶替。",
    "packs.overrideBy": "上次修改：{who} · {when}",
    "packs.engineNote": "参数与事件清单来自引擎（panoptes.scenario.loader）；界面只读。",
    "packs.workflow": "工作流画布",
  },
  en: {
    "packs.title": "Scenario packs",
    "packs.sub": "Choose an industry pack & parameter version · changes apply to new tasks only",
    "packs.active": "Active",
    "packs.recommended": "Recommended",
    "packs.liveNote": "Running tasks keep the pack version chosen at submission; changes do not affect them retroactively.",
    "packs.planned": "More industry packs planned",
    "packs.plannedNote": "Escalator / perimeter / warehouse packs belong to M6. The engine currently registers only the packs listed; the UI does not show packs that cannot run.",
    "packs.evTypes": "Event types & handling guidance",
    "packs.evTypesSub": "Enable whether a type enters new-task analysis; guidance is for duty staff",
    "packs.readonly": "Read-only for non-admin · changes need admin",
    "packs.readonlyNote": "This account cannot write pack settings; the switches below only show the current state.",
    "packs.hType": "Event type",
    "packs.hSev": "Severity",
    "packs.hAction": "Handling guidance",
    "packs.hOn": "On",
    "packs.sev.high": "High",
    "packs.sev.medium": "Medium",
    "packs.sev.low": "Low",
    "packs.params": "Analysis parameters ({pack})",
    "packs.paramsSub": "Values come from the engine pack schema; parameters are read-only — no arbitrary key writes, no invented ranges or physical units",
    "packs.param.source": "Source: {s}",
    "packs.audit": "Change audit",
    "packs.auditTime": "Time",
    "packs.auditWho": "Operator",
    "packs.auditField": "Change",
    "packs.auditNone": "No changes recorded",
    "packs.saveOk": "Saved: applies to new tasks",
    "packs.saveFail": "Failed to save",
    "packs.saving": "Saving…",
    "packs.offline": "The platform backend is not connected ({mode}); toggles cannot be saved.",
    "packs.noPacks": "The engine returned no scenario packs",
    "packs.noPacksHint": "Check the engine installation and PYTHONPATH; the UI will not substitute sample packs.",
    "packs.overrideBy": "Last change: {who} · {when}",
    "packs.engineNote": "Parameters and event lists come from the engine (panoptes.scenario.loader); the UI is read-only.",
    "packs.workflow": "Workflow canvas",
  },
});

const sevClass = (s) => (s === "high" ? "high" : s === "medium" ? "medium" : "low");

export async function view(ctx) {
  ctx.setTitle(t("packs.title"), t("packs.sub"));
  const data = await getPacksPayload({ force: true });
  const packs = data.packs || [];
  let selected = packs[0]?.id || "";
  let busy = false;
  const writable = canWrite() && !!data.can_write;

  if (!packs.length) {
    ctx.main.innerHTML = `<div class="panel"><div class="bd empty-state"><div class="big-ic">${icon("pack", { size: 22 })}</div>
      <h3>${esc(t("packs.noPacks"))}</h3><p>${esc(t("packs.noPacksHint"))}</p>
      ${(data.notes || []).map((n) => `<p class="hint">${esc(n)}</p>`).join("")}</div></div>`;
    return;
  }

  ctx.main.innerHTML = `
  <div class="page-head-v3"><div><h1>${esc(t("packs.title"))}</h1><div class="sub">${esc(t("packs.sub"))}</div></div>
    <div class="row" style="gap:6px;"><a class="btn sm" href="playbook.html">${icon("layers", { size: 13 })}${esc(t("packs.workflow"))}</a></div>
  </div>
  <div class="packs-layout">
    <aside class="packs-rail" id="rail"></aside>
    <section class="stack" style="flex:1;min-width:0;gap:16px;">
      <div class="panel">
        <div class="hd" style="align-items:flex-start;">
          <div><h2>${esc(t("packs.evTypes"))}</h2><div class="hint">${esc(t("packs.evTypesSub"))}</div></div>
          <span class="hint" style="margin-left:auto;">${esc(writable ? "" : t("packs.readonly"))}</span>
        </div>
        <div class="bd" style="padding:8px 16px 14px;" id="evTypes"></div>
      </div>
      <div class="panel">
        <div class="hd"><h2 id="paramsTitle"></h2><span class="hint" style="margin-left:auto;">${esc(t("packs.engineNote"))}</span></div>
        <div class="bd" id="params"></div>
      </div>
      <div class="panel">
        <div class="hd"><h2>${esc(t("packs.audit"))}</h2></div>
        <div class="bd" id="audit"></div>
      </div>
    </section>
  </div>`;

  function pack() { return packs.find((p) => p.id === selected) || packs[0]; }

  function renderRail() {
    ctx.main.querySelector("#rail").innerHTML = packs.map((p) => `
      <div class="pack-card ${p.id === selected ? "on" : ""}" data-pack="${esc(p.id)}">
        <div class="top"><span class="name">${esc(LANG === "en" ? p.name_en : p.name_zh)}</span>
          <span class="ver">v${esc(p.version)}</span></div>
        <div class="desc">${esc(LANG === "en" ? p.description_en : p.description_zh)}</div>
        <div class="badges">
          ${p.id === selected ? `<span class="badge ok">${esc(t("packs.active"))}</span>` : ""}
          ${p.has_override ? `<span class="badge idle">${esc(t("packs.overrideBy", { who: p.override_meta?.updated_by || "—", when: p.override_meta?.updated_at || "—" }))}</span>` : ""}
        </div>
      </div>`).join("") + `
      <div class="pack-note">${esc(t("packs.liveNote"))}</div>
      <div class="pack-card" style="cursor:default;opacity:.72;">
        <div class="top"><span class="name">${esc(t("packs.planned"))}</span><span class="ver">M6</span></div>
        <div class="desc">${esc(t("packs.plannedNote"))}</div>
      </div>`;
    ctx.main.querySelectorAll("[data-pack]").forEach((el) => {
      el.onclick = () => { selected = el.dataset.pack; renderAll(); };
    });
  }

  function renderTypes() {
    const p = pack();
    const host = ctx.main.querySelector("#evTypes");
    host.innerHTML = `
      ${writable ? "" : `<div class="notice warn" style="margin-bottom:10px;">${esc(t("packs.readonlyNote"))}</div>`}
      <div class="pack-table-head"><span>${esc(t("packs.hType"))}</span><span>${esc(t("packs.hSev"))}</span>
        <span>${esc(t("packs.hAction"))}</span><span style="text-align:right;">${esc(t("packs.hOn"))}</span></div>
      ${(p.event_types || []).map((e) => `<div class="event-type-row">
        <div class="nm ${e.enabled ? "" : "off"}">${esc(LANG === "en" ? e.name_en : e.name_zh)}
          <span>${esc(e.id)}</span></div>
        <span class="sev ${sevClass(e.severity)}" style="height:22px;padding:0 9px;border-radius:6px;font-size:11px;font-weight:700;display:inline-flex;align-items:center;">${esc(t(`packs.sev.${e.severity}`))}</span>
        <div class="guide ${e.enabled ? "" : "off"}">${esc(LANG === "en" ? e.guidance_en : e.guidance_zh)}</div>
        <button class="switch" role="switch" aria-checked="${e.enabled}" ${writable ? "" : "disabled"} data-type="${esc(e.id)}"></button>
      </div>`).join("")}`;
    host.querySelectorAll("[data-type]").forEach((sw) => {
      sw.onclick = async () => {
        if (!writable || busy) return;
        const p0 = pack();
        const typeId = sw.dataset.type;
        const enabled = new Set(p0.enabled_types || []);
        if (enabled.has(typeId)) enabled.delete(typeId); else enabled.add(typeId);
        if (!enabled.size) {
          ctx.notice(esc(t("packs.saveFail")) + "：enabled_types", "warn");
          return;
        }
        busy = true;
        sw.setAttribute("aria-checked", String(enabled.has(typeId)));
        try {
          const fresh = await updatePack(p0.id, [...enabled]);
          Object.assign(p0, fresh.packs.find((x) => x.id === p0.id) || p0);
          data.audit = fresh.audit || [];
          ctx.notice(esc(t("packs.saveOk")), "ok");
          renderAll();
        } catch (err) {
          sw.setAttribute("aria-checked", String(!enabled.has(typeId)));
          ctx.notice(`${esc(t("packs.saveFail"))}：${esc(err && err.message ? err.message : String(err))}`, "bad");
        } finally {
          busy = false;
        }
      };
    });
  }

  function renderParams() {
    const p = pack();
    ctx.main.querySelector("#paramsTitle").textContent = t("packs.params", { pack: (LANG === "en" ? p.name_en : p.name_zh) + " v" + p.version });
    const params = p.params || [];
    ctx.main.querySelector("#params").innerHTML = params.length
      ? `<div class="params-grid">${params.map((x) => `<div class="param-card">
          <div class="pk">${esc(x.key)}</div>
          <div class="pv">${esc(x.value)}${x.unit ? `<span class="u">${esc(x.unit)}</span>` : ""}</div>
          <div class="pm">${esc(t("packs.param.source", { s: x.source || "engine" }))}</div>
        </div>`).join("")}</div>`
      : `<div class="hint">${esc(t("packs.paramsSub"))}</div>`;
    ctx.main.querySelector("#params").insertAdjacentHTML("beforeend",
      `<div class="hint" style="margin-top:12px;">${esc(t("packs.paramsSub"))}</div>`);
  }

  function renderAudit() {
    const rows = data.audit || [];
    ctx.main.querySelector("#audit").innerHTML = rows.length ? `
      <div class="audit-row head"><span>${esc(t("packs.auditTime"))}</span><span>${esc(t("packs.auditWho"))}</span>
        <span>${esc(t("packs.auditField"))}</span></div>
      ${rows.map((a) => `<div class="audit-row"><span class="mono">${esc(a.ts)}</span>
        <span>${esc(a.actor || "—")}</span><span>${esc(a.detail || "—")}</span></div>`).join("")}`
      : `<div class="hint">${esc(t("packs.auditNone"))}</div>`;
  }

  function renderAll() { renderRail(); renderTypes(); renderParams(); renderAudit(); }
  renderAll();

  if (!writable) {
    // 只读原因分两种：没有写权限 / 根本没连后端。后者更要紧，单独说。
    if (!canWrite()) ctx.notice(esc(t("packs.offline", { mode: Store.mode })), "warn");
  }
}
