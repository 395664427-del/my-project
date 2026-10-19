/* ============================================================================
   场景包工作台（US7 / FR-040–045）
   真值来源：`listPacks()` ← GET /api/packs（server.packs_payload ← 引擎 panoptes.scenario.loader）。
   本页的三条边界（都是"契约未到就不假装"的写法）：
     · 启停**只写本机浏览器**（localStorage）：不改引擎包、不影响服务端；真正生效的范围与
       审批流由 006 定义，审计字段（操作者 / 时间 / 前后值）以 003 为准（FR-041/043）。
     · 参数只读展示：006 未定义参数变更语义（审批流 / 版本语义），因此不摆可编辑输入框（FR-042/058）。
     · 拷问口径：缺字段就标注缺字段（FR-050），缺数据就说明原因（FR-059），不填占位数字。
   ========================================================================== */
import { t, registerDict, LANG } from "../i18n.js";
import { icon, pill, dotPill, card, notice, empty, kv, bar, pageHead, esc } from "../ui.js";
import { listPacks, Store } from "../api.js";

registerDict({
  zh: {
    "packs.title": "场景包工作台",
    "packs.sub": "事件类型启停、判据参数与双语字段覆盖（包定义真值来自引擎）",
    "packs.boundary": "本页的启停变更<b>只写本机浏览器</b>（<span class=\"mono\">panoptes.packs.overrides</span>）：<b>不</b>改动引擎场景包，也<b>不</b>影响任何服务端行为。真正生效的范围与审批流由 <b>006（场景包扩展）</b> 定义，审计字段（操作者 / 时间 / 前后值）以 <b>003 后端契约</b> 为准——本机「变更记录」只是预览。",
    "packs.src.engine": "引擎真值",
    "packs.kv.id": "包 ID",
    "packs.kv.version": "版本",
    "packs.kv.types": "事件类型",
    "packs.kv.signals": "免费信号（L0 / L4）",
    "packs.kv.prompts": "提示词版本引用",
    "packs.kv.gt": "GT 回归集",
    "packs.kv.domain": "领域词表",
    "packs.kv.anchor": "实体锚定词表",
    "packs.kv.none": "未声明",
    "packs.notProvided": "载荷未提供该字段",
    "packs.types.title": "事件类型（{n}）",
    "packs.types.hint": "每个类型给出中英双份名称与处置指引（宪法 Principle VII）；右侧开关为本机预览变更。",
    "packs.types.offN": "本机已停用 {n} 项",
    "packs.types.core": "核心类型",
    "packs.types.label": "分级",
    "packs.types.state": "本机状态",
    "packs.types.on": "已启用",
    "packs.types.off": "已停用",
    "packs.types.offNote": "本机已停用：历史任务中的该类型事件保留可见并标注「已停用」（FR-045）；新任务不再检出该类型（仅当 006/003 落地后为真）。",
    "packs.types.engineNote": "引擎包内没有事件类型启停字段，故默认全部启用；本机覆盖是唯一来源。",
    "packs.switchAria": "启停「{name}」",
    "packs.guidance": "处置指引（双语）",
    "packs.fieldMissing.zh": "该字段暂无中文版本",
    "packs.fieldMissing.en": "该字段暂无英文版本",
    "packs.confirm.on": "确认启用该类型？",
    "packs.confirm.off": "确认停用该类型？",
    "packs.impact.off": "禁用后新任务不再检出该类型；历史任务中的该类型事件保留可见并标注已停用（FR-045）。",
    "packs.impact.on": "启用后，新任务将再次检出该类型。",
    "packs.scope.local": "生效范围：只写本机浏览器（localStorage），服务端不变；真正的启停生效与审批流由 006/003 定义（FR-041/043）。",
    "packs.confirm.yesOn": "确认启用",
    "packs.confirm.yesOff": "确认停用",
    "packs.done.on": "已在本机启用「{name}」，前后值与时间已记入变更记录。",
    "packs.done.off": "已在本机停用「{name}」，前后值与时间已记入变更记录。",
    "packs.storeFail": "本机存储不可用（浏览器隐私模式？）：本次变更<b>未</b>写入。",
    "packs.reload.done": "已重新拉取引擎场景包。",
    "packs.bi.title": "双语字段覆盖",
    "packs.bi.num": "{c}/{t} 字段",
    "packs.bi.count": "覆盖计数",
    "packs.bi.hint": "口径 = 事件类型的中英字段（名称 / 处置指引 × 中英）。宪法 Principle IV：缺一即为回归（FR-046/051）。",
    "packs.bi.ok": "本包 0 缺译",
    "packs.bi.missing": "缺译：{list}",
    "packs.signals.title": "免费信号（L0 / L4）",
    "packs.signals.params": "参数",
    "packs.signals.none": "本包未声明免费信号。",
    "packs.signal.kind.frame_diff": "帧间差分",
    "packs.signal.kind.measure": "测量",
    "packs.signal.kind.rule": "规则",
    "packs.signal.kind.motion_stat": "运动统计",
    "packs.params.title": "参数与判据",
    "packs.params.thresholds": "阈值（thresholds）",
    "packs.params.criteria": "L4 测量判据（measure_criteria）",
    "packs.params.col.name": "参数名",
    "packs.params.col.value": "当前值",
    "packs.params.col.unit": "单位",
    "packs.params.col.desc": "说明",
    "packs.params.col.src": "来源",
    "packs.params.src.pack": "包内常量",
    "packs.params.readonly": "只读展示：006 尚未定义参数变更语义（审批流 / 版本快照 vs 全局版本线），因此<b>不</b>提供可编辑输入框——摆一个改不动的输入框比不摆更糟（FR-044/058）。",
    "packs.params.missing": "数据面载荷只给「参数名 + 当前值」：取值范围 / 默认值 / 双语说明 需 006 场景包契约补齐，未到就不显示（不用占位数字顶替，FR-042 待契约）。",
    "packs.params.note": "说明文案由前台登记（引擎包未提供描述字段）；数值与「来源」列来自引擎包常量。",
    "packs.params.unregistered": "未登记（引擎新增参数，前台尚未登记说明）",
    "packs.audit.title": "变更记录（本机）",
    "packs.audit.hint": "记录启停变更的操作者 / 时间 / 前后值，存在本机 <span class=\"mono\">panoptes.packs.audit</span>；审计字段以 003 契约为准，本表只是本地预览记录。",
    "packs.audit.col.at": "时间",
    "packs.audit.col.who": "操作者",
    "packs.audit.col.change": "变更",
    "packs.audit.actor": "本地预览用户",
    "packs.audit.from": "前",
    "packs.audit.to": "后",
    "packs.audit.scope": "只写本机",
    "packs.audit.reset": "恢复本机默认",
    "packs.audit.resetConfirm": "确认清除本机启停覆盖？记录<b>保留</b>，并追加一条「恢复默认」。",
    "packs.audit.resetOk": "已恢复本机默认：事件类型全部按引擎包启用。",
    "packs.audit.empty": "本机暂无变更记录。",
    "packs.empty.title": "读不到场景包",
    "packs.empty.hint": "数据面没有返回任何场景包，原因见下方「数据源说明」（数据面自报原文）。引擎侧一有包，本页自动列出。",
    "packs.srcNotes.title": "数据源说明（数据面自报，原文，未翻译）",
    "packs.errors.title": "请求错误（原文）",
  },
  en: {
    "packs.title": "Scenario pack workbench",
    "packs.sub": "Event-type switches, criteria parameters and bilingual field coverage (pack truth comes from the engine)",
    "packs.boundary": "Switches on this page are written <b>to this browser only</b> (<span class=\"mono\">panoptes.packs.overrides</span>): they <b>do not</b> touch the engine pack and <b>do not</b> affect any server behaviour. Real enforcement scope and the approval flow are defined by <b>006 (scenario-pack extension)</b>, and audit fields (actor / time / before-after) follow the <b>003 backend contract</b> — the local change log below is a preview only.",
    "packs.src.engine": "Engine truth",
    "packs.kv.id": "Pack ID",
    "packs.kv.version": "Version",
    "packs.kv.types": "Event types",
    "packs.kv.signals": "Free signals (L0 / L4)",
    "packs.kv.prompts": "Prompt version refs",
    "packs.kv.gt": "GT regression set",
    "packs.kv.domain": "Domain terms",
    "packs.kv.anchor": "Anchor vocabulary",
    "packs.kv.none": "not declared",
    "packs.notProvided": "not provided by the payload",
    "packs.types.title": "Event types ({n})",
    "packs.types.hint": "Every type carries both names and both guidance texts (Principle VII); the switch on the right is a local preview change.",
    "packs.types.offN": "{n} disabled on this browser",
    "packs.types.core": "Core type",
    "packs.types.label": "Level",
    "packs.types.state": "Local state",
    "packs.types.on": "Enabled",
    "packs.types.off": "Disabled",
    "packs.types.offNote": "Disabled on this browser: past tasks keep this type's events visible and mark them disabled (FR-045); new tasks will stop detecting it (true once 006/003 lands).",
    "packs.types.engineNote": "The engine pack has no enable flag for event types, so everything defaults to enabled; local overrides are the only source of change.",
    "packs.switchAria": "Toggle \"{name}\"",
    "packs.guidance": "Disposition guidance (bilingual)",
    "packs.fieldMissing.zh": "No Chinese version for this field",
    "packs.fieldMissing.en": "No English version for this field",
    "packs.confirm.on": "Enable this event type?",
    "packs.confirm.off": "Disable this event type?",
    "packs.impact.off": "Once disabled, new tasks no longer detect this type; past tasks keep those events visible and marked as disabled (FR-045).",
    "packs.impact.on": "Once enabled, new tasks will detect this type again.",
    "packs.scope.local": "Scope: written to this browser only (localStorage); the server is untouched. Real enforcement and the approval flow are defined by 006/003 (FR-041/043).",
    "packs.confirm.yesOn": "Confirm enable",
    "packs.confirm.yesOff": "Confirm disable",
    "packs.done.on": "Enabled \"{name}\" on this browser; before/after and time recorded in the change log.",
    "packs.done.off": "Disabled \"{name}\" on this browser; before/after and time recorded in the change log.",
    "packs.storeFail": "Local storage unavailable (private browsing?): this change was <b>not</b> saved.",
    "packs.reload.done": "Scenario packs re-read from the engine.",
    "packs.bi.title": "Bilingual field coverage",
    "packs.bi.num": "{c}/{t} fields",
    "packs.bi.count": "Coverage",
    "packs.bi.hint": "Scope = event-type fields (name / guidance × zh/en). Principle IV: one missing translation is a regression (FR-046/051).",
    "packs.bi.ok": "no missing field in this pack",
    "packs.bi.missing": "Missing: {list}",
    "packs.signals.title": "Free signals (L0 / L4)",
    "packs.signals.params": "Params",
    "packs.signals.none": "This pack declares no free signal.",
    "packs.signal.kind.frame_diff": "Frame diff",
    "packs.signal.kind.measure": "Measurement",
    "packs.signal.kind.rule": "Rule",
    "packs.signal.kind.motion_stat": "Motion stats",
    "packs.params.title": "Parameters & criteria",
    "packs.params.thresholds": "Thresholds",
    "packs.params.criteria": "L4 measure criteria",
    "packs.params.col.name": "Parameter",
    "packs.params.col.value": "Current value",
    "packs.params.col.unit": "Unit",
    "packs.params.col.desc": "Description",
    "packs.params.col.src": "Source",
    "packs.params.src.pack": "Pack constant",
    "packs.params.readonly": "Read-only: 006 has not defined parameter-change semantics yet (approval flow; per-task snapshot vs global version line), so there are <b>no</b> editable inputs — a dead input box would be worse than none (FR-044/058).",
    "packs.params.missing": "The payload carries name + current value only: range / default / bilingual description need the 006 pack contract; nothing is shown until then (no placeholder numbers, FR-042 pending contract).",
    "packs.params.note": "Descriptions are registered by the front end (the engine pack carries no description field); values and the Source column come from engine pack constants.",
    "packs.params.unregistered": "Not registered (new engine parameter, no UI description yet)",
    "packs.audit.title": "Change log (this browser)",
    "packs.audit.hint": "Records actor / time / before-after for switches, stored in <span class=\"mono\">panoptes.packs.audit</span> on this machine; audit fields follow the 003 contract — this table is a local preview record only.",
    "packs.audit.col.at": "Time",
    "packs.audit.col.who": "Actor",
    "packs.audit.col.change": "Change",
    "packs.audit.actor": "Local preview user",
    "packs.audit.from": "from",
    "packs.audit.to": "to",
    "packs.audit.scope": "this browser only",
    "packs.audit.reset": "Reset local state",
    "packs.audit.resetConfirm": "Clear the local enable/disable overrides? The log is <b>kept</b> and a \"reset\" entry is appended.",
    "packs.audit.resetOk": "Local overrides cleared: every event type follows the engine pack again.",
    "packs.audit.empty": "No local change yet.",
    "packs.empty.title": "Cannot read scenario packs",
    "packs.empty.hint": "The data plane returned no pack. The reasons are listed in the data-source notes below (verbatim). Packs appear here automatically once the engine has them.",
    "packs.srcNotes.title": "Data-source notes (verbatim from the data plane, untranslated)",
    "packs.errors.title": "Request errors (verbatim)",
  },
});

/* ------------------------------------------------------------------ 本机存储 */
const LS_OVERRIDES = "panoptes.packs.overrides";
const LS_AUDIT = "panoptes.packs.audit";

function readOverrides() {
  try {
    const v = JSON.parse(localStorage.getItem(LS_OVERRIDES) || "null");
    return v && typeof v === "object" ? v : {};
  } catch {
    return {};
  }
}
function writeOverrides(o) {
  try {
    localStorage.setItem(LS_OVERRIDES, JSON.stringify(o));
    return true;
  } catch {
    return false;
  }
}
function readAudit() {
  try {
    const v = JSON.parse(localStorage.getItem(LS_AUDIT) || "null");
    return Array.isArray(v) ? v : [];
  } catch {
    return [];
  }
}
function pushAudit(entry) {
  const list = readAudit();
  list.push(entry);
  try {
    localStorage.setItem(LS_AUDIT, JSON.stringify(list));
    return true;
  } catch {
    return false;
  }
}
const typeEnabled = (ov, packId, typeId) => {
  const o = (ov[packId] || {})[typeId];
  return o ? !!o.enabled : true;               // 引擎包无启停字段 → 默认启用
};
const packKey = (pk) => `${pk.id}@${pk.version}`;
const nameOf = (spec, id) => (LANG === "zh" ? spec.name_zh : spec.name_en) || spec.name_zh || spec.name_en || id;
const ago = (s) => (LANG === "zh" ? `${s} 前` : `${s} ago`);

function fmtWhen(iso) {
  const d = new Date(iso);
  if (!isFinite(d.getTime())) return esc(iso || "—");
  return esc(d.toLocaleString(LANG === "zh" ? "zh-CN" : "en-US", { hour12: false }));
}

/* ------------------------------------------------------------------ 参数登记
   引擎包只有「参数名 → 数值」；单位与说明由前台登记（页内已声明这一点）。 */
const PARAM_META = {
  window_s_short: { unit: "s", zh: "短片扫描窗长度（≤ 长视频阈值时使用）", en: "Scan window length for short clips (≤ long-video threshold)" },
  stride_s_short: { unit: "s", zh: "短片扫描窗步长", en: "Scan window stride for short clips" },
  fps_short: { unit: "fps", zh: "短片抽帧率", en: "Frame sampling rate for short clips" },
  window_s_long: { unit: "s", zh: "长片扫描窗长度", en: "Scan window length for long clips" },
  stride_s_long: { unit: "s", zh: "长片扫描窗步长", en: "Scan window stride for long clips" },
  fps_long: { unit: "fps", zh: "长片抽帧率", en: "Frame sampling rate for long clips" },
  long_video_threshold_s: { unit: "s", zh: "长片判定阈值（超过即切长片分档）", en: "Long-clip threshold (above this the long-clip profile applies)" },
  focus_fps: { unit: "fps", zh: "P2 聚焦审问抽帧率", en: "Frame rate for P2 focus review" },
  focus_width: { unit: "px", zh: "P2 聚焦审问送入模型的画面宽度", en: "Frame width sent to the model during P2 focus review" },
  focus_pad_s: { unit: "s", zh: "聚焦窗前后留白", en: "Padding around the focus window" },
  continuity_pad_s: { unit: "s", zh: "P3 连续性校验前后留白", en: "Padding around P3 continuity checking" },
  continuity_fps: { unit: "fps", zh: "P3 连续性校验抽帧率", en: "Frame rate for P3 continuity checking" },
  continuity_max_frames: { unit: "frames", zh: "P3 连续性校验单次最大帧数", en: "Maximum frames per P3 continuity check" },
  low_confidence: { unit: "ratio", zh: "低置信度阈值（间隙触发器用）", en: "Low-confidence threshold (gap trigger)" },
  gap_zero_tol: { unit: "px", zh: "间隙归零容忍：间隙 ≤ 该值视为接触的必要条件", en: "Gap-zero tolerance: gap ≤ this value is a necessary condition for contact" },
  shrink_ratio: { unit: "ratio", zh: "险情判据：间隙最小收缩比例", en: "Near-miss criterion: minimum gap shrink ratio" },
  impact_k: { unit: "×", zh: "冲击型转折的稳健倍数（k·MAD）", en: "Impact-turn robust multiplier (k·MAD)" },
  impact_min_delta: { unit: "px", zh: "冲击型转折的最小变化量", en: "Minimum change for an impact turn" },
};

function paramRow(name, value) {
  const m = PARAM_META[name];
  const unit = m ? m.unit : "—";
  const desc = m ? (LANG === "zh" ? m.zh : m.en) : t("packs.params.unregistered");
  const val = typeof value === "number" ? String(value) : JSON.stringify(value);
  return `<tr>
    <td><span class="tag-mono">${esc(name)}</span></td>
    <td class="r"><span class="cfg-vnum">${esc(val)}</span></td>
    <td><span class="muted">${esc(unit)}</span></td>
    <td><span class="hint-ink">${esc(desc)}</span></td>
    <td>${pill(t("packs.params.src.pack"), "grey")}</td>
  </tr>`;
}

function paramTable(title, pairs) {
  if (!pairs.length) return "";
  return `<div class="cfg-sub">${esc(title)}</div>
  <div class="cfg-tblwrap"><table class="tbl">
    <thead><tr>
      <th data-i18n="packs.params.col.name">${esc(t("packs.params.col.name"))}</th>
      <th class="r" data-i18n="packs.params.col.value">${esc(t("packs.params.col.value"))}</th>
      <th data-i18n="packs.params.col.unit">${esc(t("packs.params.col.unit"))}</th>
      <th data-i18n="packs.params.col.desc">${esc(t("packs.params.col.desc"))}</th>
      <th data-i18n="packs.params.col.src">${esc(t("packs.params.col.src"))}</th>
    </tr></thead>
    <tbody>${pairs.map(([k, v]) => paramRow(k, v)).join("")}</tbody>
  </table></div>`;
}

/* ------------------------------------------------------------------ 片段 */
const severityPill = (s) => {
  const key = `ev.severity.${s === "high" || s === "medium" || s === "low" ? s : "medium"}`;
  const tone = s === "high" ? "red" : s === "medium" ? "amber" : "grey";
  return pill(esc(t(key)), tone);
};
const labelPill = (l) => pill(esc(t(l === "near_miss" ? "ev.label.nearMiss" : "ev.label.event")), "grey");
const yesNo = (b) => (b ? t("packs.types.on") : t("packs.types.off"));

function guidanceBlock(spec) {
  const zh = (spec.guidance_zh || "").trim();
  const en = (spec.guidance_en || "").trim();
  const cell = (lang, text, tag) => `<div>
      <div class="lang">${esc(tag)}</div>
      ${text ? `<p>${esc(text)}</p>` : pill(esc(t(`packs.fieldMissing.${lang}`)), "amber")}
    </div>`;
  const zhCell = cell("zh", zh, t("common.zh"));
  const enCell = cell("en", en, t("common.en"));
  // 当前界面语言在前，另一语言在后（双语都在，只是主次随语言走）
  return `<div class="cfg-dual">${LANG === "zh" ? zhCell + enCell : enCell + zhCell}</div>`;
}

function typeCard(pk, spec, ov, state) {
  const on = typeEnabled(ov, pk.id, spec.id);
  const confirming = state.confirm && state.confirm.packId === pk.id && state.confirm.typeId === spec.id;
  const next = confirming ? state.confirm.next : !on;
  const missingBi = ["name_zh", "name_en", "guidance_zh", "guidance_en"].filter((k) => !String(spec[k] || "").trim());
  const primary = LANG === "zh" ? (spec.name_zh || spec.id) : (spec.name_en || spec.id);
  const secondary = LANG === "zh" ? (spec.name_en || "") : (spec.name_zh || "");
  return `
  <section class="card cfg-etype ${on ? "" : "off"}">
    <div class="hd">
      <div>
        <h2>${esc(primary)}<span class="en">${esc(secondary)}</span></h2>
        <div class="cfg-tags">
          <span class="tag-mono">${esc(spec.id)}</span>
          ${severityPill(spec.severity)}
          ${labelPill(spec.label)}
          <span class="hint">${esc(t("packs.types.core"))}：<span class="mono">${esc(spec.core_type || spec.id)}</span></span>
          ${missingBi.length ? pill(`${t("packs.bi.missing", LANG, { list: missingBi.join(", ") })}`, "amber") : ""}
        </div>
      </div>
      <div class="cfg-etype-side">
        <div class="hint">${esc(t("packs.types.state"))}</div>
        <button class="switch" role="switch" aria-checked="${on ? "true" : "false"}"
          data-act="toggle" data-type="${esc(spec.id)}"
          aria-label="${esc(t("packs.switchAria", LANG, { name: nameOf(spec, spec.id) }))}"></button>
        ${on ? pill(esc(t("packs.types.on")), "green") : pill(esc(t("packs.types.off")), "dashed")}
      </div>
    </div>
    <div class="bd">
      <div class="hint" style="margin-bottom:2px;">${esc(t("packs.guidance"))}</div>
      ${guidanceBlock(spec)}
      ${!on ? `<div class="hint" style="margin-top:10px;">${esc(t("packs.types.offNote"))}</div>` : ""}
      ${confirming ? `
      <div class="cfg-confirm">
        <div class="h">${esc(t(next ? "packs.confirm.on" : "packs.confirm.off"))} · ${esc(nameOf(spec, spec.id))}</div>
        <div class="b">${t(next ? "packs.impact.on" : "packs.impact.off")}</div>
        <div class="b">${t("packs.scope.local")}</div>
        <div class="acts">
          <button class="btn sm primary" data-act="ok">${esc(t(next ? "packs.confirm.yesOn" : "packs.confirm.yesOff"))}</button>
          <button class="btn sm" data-act="cancel">${esc(t("common.cancel"))}</button>
        </div>
      </div>` : ""}
    </div>
  </section>`;
}

function signalsBody(pk) {
  const sigs = pk.free_signals || [];
  if (!sigs.length) return empty(esc(t("packs.signals.none")), "", "sparkle");
  return `<div class="stack cfg-stack">${sigs.map((s) => {
    const kindKey = `packs.signal.kind.${s.kind}`;
    const kindLabel = t(kindKey) === kindKey ? s.kind : t(kindKey);
    const params = s.params && Object.keys(s.params).length
      ? Object.entries(s.params).map(([k, v]) => `<span class="tag-mono">${esc(k)}=${esc(String(v))}</span>`).join(" ")
      : `<span class="hint">${esc(t("packs.kv.none"))}</span>`;
    return `<div>
      <div class="row row-gap wrap">
        <span class="tag-mono">${esc(s.id)}</span>${pill(esc(kindLabel), "blue")}
      </div>
      <div class="hint" style="margin-top:5px;">${esc(t("packs.signals.params"))}：${params}</div>
    </div>`;
  }).join("")}</div>`;
}

function coverageCard(pk) {
  const types = pk.event_types || [];
  const fields = ["name_zh", "name_en", "guidance_zh", "guidance_en"];
  const missing = [];
  for (const s of types) for (const f of fields) if (!String(s[f] || "").trim()) missing.push(`${s.id}.${f}`);
  const total = types.length * fields.length;
  const covered = total - missing.length;
  const label = t(missing.length ? "packs.bi.missing" : "packs.bi.ok", LANG, { list: missing.slice(0, 6).join(", ") });
  return card(esc(t("packs.bi.title")), `
    <div class="row" style="align-items:baseline;gap:8px;">
      <span class="big">${esc(t("packs.bi.num", LANG, { c: covered, t: total }))}</span>
      ${missing.length ? pill(esc(`${missing.length}`), "red") : pill("0", "green")}
    </div>
    <div style="margin-top:10px;">${bar(covered, total || 1, { label: esc(label) })}</div>
    <div class="hint" style="margin-top:8px;">${esc(t("packs.bi.hint"))}</div>`,
  { right: `<span class="hint">${esc(t("packs.bi.count"))}</span>` });
}

function paramsCard(pk) {
  const th = Object.entries(pk.thresholds || {});
  const mc = ["gap_zero_tol", "impact_k", "impact_min_delta", "shrink_ratio"]
    .filter((k) => pk.measure_criteria && pk.measure_criteria[k] !== undefined)
    .map((k) => [k, pk.measure_criteria[k]]);
  return card(esc(t("packs.params.title")), `
    ${notice(t("packs.params.readonly"), "dashed")}
    <div style="height:10px;"></div>
    ${notice(t("packs.params.missing"), "dashed")}
    <div style="margin-top:14px;"></div>
    ${paramTable(t("packs.params.thresholds"), th)}
    ${paramTable(t("packs.params.criteria"), mc)}
    <div class="hint" style="margin-top:12px;">${esc(t("packs.params.note"))}</div>`,
  { right: pill(esc(t("state.readonly")), "grey") });
}

function auditRows() {
  const list = readAudit().slice().reverse();
  if (!list.length) return `<div class="hint">${esc(t("packs.audit.empty"))}</div>`;
  return `<div class="cfg-audit">${list.map((e) => {
    const isReset = e.action === "reset";
    const nm = (LANG === "zh" ? e.name_zh : e.name_en) || e.event_type || "—";
    const change = isReset
      ? `<span class="strong">${esc(t("packs.audit.reset"))}</span>`
      : `<span class="tag-mono">${esc(e.event_type || "")}</span> ${esc(nm)}
         <span class="cfg-arrow">·</span>
         <span class="muted">${esc(t("packs.audit.from"))} ${esc(yesNo(e.from))}</span>
         <span class="cfg-arrow">→</span>
         <span class="strong">${esc(t("packs.audit.to"))} ${esc(yesNo(e.to))}</span>`;
    return `<div class="cfg-audit-row">
      <div class="at">${fmtWhen(e.at)}</div>
      <div>
        <div class="who">${esc(t("packs.audit.actor"))} <span class="faint">· ${esc(e.actor || "local-preview")}</span></div>
        <div class="hint" style="margin-top:3px;">${change}</div>
      </div>
      <div class="meta">${esc(e.pack_id || "")}@${esc(e.pack_version || "")}<div>${esc(t("packs.audit.scope"))}</div></div>
    </div>`;
  }).join("")}</div>`;
}

function auditCard(state) {
  const msg = state.msg ? `<div style="margin-bottom:12px;">${notice(state.msg.html, state.msg.tone)}</div>` : "";
  const confirmReset = state.resetConfirm
    ? `<div style="margin-bottom:12px;">${notice(`${t("packs.audit.resetConfirm")}
        <div class="row row-gap" style="margin-top:10px;">
          <button class="btn sm primary" data-act="reset-ok">${esc(t("common.confirm"))}</button>
          <button class="btn sm" data-act="reset-cancel">${esc(t("common.cancel"))}</button>
        </div>`, "warn")}</div>`
    : "";
  return card(esc(t("packs.audit.title")), `${msg}${confirmReset}${auditRows()}
    <div class="hint" style="margin-top:12px;">${t("packs.audit.hint")}</div>`,
  { right: `<button class="btn sm" data-act="reset-open">${icon("history", { size: 14 })}${esc(t("packs.audit.reset"))}</button>` });
}

function srcNotesBlock() {
  const notes = Store.notes || [];
  const errors = Store.errors || [];
  if (!notes.length && !errors.length) return "";
  const list = (arr) => `<ul>${arr.map((s) => `<li>${esc(s)}</li>`).join("")}</ul>`;
  return `<div class="cfg-notes">
    ${notes.length ? `<div class="hint">${esc(t("packs.srcNotes.title"))}</div>${list(notes)}` : ""}
    ${errors.length ? `<div class="hint" style="margin-top:8px;">${esc(t("packs.errors.title"))}</div>${list(errors)}` : ""}
  </div>`;
}

function packsBody(data, state) {
  const packs = data.packs || [];
  if (!packs.length) {
    return `<div class="stack cfg-stack">
      ${card(null, empty(esc(t("packs.empty.title")), esc(t("packs.empty.hint")), "pack"), { hero: true })
        + (srcNotesBlock() ? `<div style="padding:0 16px 16px;">${srcNotesBlock()}</div>` : "")}
      ${auditCard(state)}
    </div>`;
  }
  const pk = packs[Math.min(state.idx, packs.length - 1)];
  const ov = readOverrides();
  const types = pk.event_types || [];
  const offN = types.filter((s) => !typeEnabled(ov, pk.id, s.id)).length;

  const tabs = packs.map((p, i) => `
    <button class="cfg-tab ${p === pk ? "on" : ""}" data-act="pick" data-idx="${i}">
      <span class="ico-wrap">${icon("pack", { size: 15 })}</span>
      <span><span class="t">${esc(LANG === "zh" ? p.name_zh : p.name_en || p.name_zh)}</span>
      <span class="v">${esc(packKey(p))}</span></span>
    </button>`).join("");

  const prompts = Object.entries(pk.prompts || {});
  const termsZh = pk.domain_terms_zh || (Array.isArray(pk.domain_terms) ? pk.domain_terms : []);
  const termsEn = pk.domain_terms_en || [];
  const anchors = Object.entries(pk.anchor_terms || {});
  const termsCell = (termsZh.length || termsEn.length)
    ? `${termsZh.length ? `<div><span style="font-size:10.5px;color:var(--faint);margin-right:7px;">${esc(t("common.zh"))}</span>
        <span class="hint-ink">${esc(termsZh.join("、"))}</span></div>` : ""}
       ${termsEn.length ? `<div style="margin-top:2px;"><span style="font-size:10.5px;color:var(--faint);margin-right:7px;">${esc(t("common.en"))}</span>
        <span class="hint-ink">${esc(termsEn.join(", "))}</span></div>` : ""}`
    : `<span class="faint">${esc(t("packs.notProvided"))}</span>`;
  const summary = card(null, `
    <div class="row row-gap wrap">
      <span class="section-title" style="font-size:16px;">${esc(LANG === "zh" ? pk.name_zh || pk.id : pk.name_en || pk.id)}</span>
      <span class="hint">${esc(LANG === "zh" ? pk.name_en || "" : pk.name_zh || "")}</span>
      ${pill(esc(packKey(pk)), "blue")}
      ${dotPill(esc(t("packs.src.engine")), "ok")}
    </div>
    ${(pk.description_zh || pk.description_en) ? `<div class="hint-ink" style="margin-top:8px;">
      ${esc(LANG === "zh" ? pk.description_zh || pk.description_en : pk.description_en || pk.description_zh)}</div>` : ""}
    ${kv([
      [esc(t("packs.kv.id")), `<span class="tag-mono">${esc(pk.id)}</span>`],
      [esc(t("packs.kv.version")), `<span class="mono">${esc(pk.version || "—")}</span>`],
      [esc(t("packs.kv.types")), `<span class="num">${types.length}</span>`],
      [esc(t("packs.kv.signals")), `<span class="num">${(pk.free_signals || []).length}</span>`],
      [esc(t("packs.kv.prompts")), prompts.length
        ? prompts.map(([k, v]) => `<span class="tag-mono">${esc(k)} ${esc(v)}</span>`).join(" ")
        : `<span class="faint">${esc(t("packs.kv.none"))}</span>`],
      [esc(t("packs.kv.gt")), pk.gt_ref ? `<span class="mono">${esc(pk.gt_ref)}</span>`
        : `<span class="faint">${esc(t("packs.kv.none"))}</span>`],
      [esc(t("packs.kv.domain")), termsCell],
      anchors.length ? [esc(t("packs.kv.anchor")), anchors
        .map(([k, v]) => `<span class="tag-mono">${esc(k)} × ${Array.isArray(v) ? v.length : 0}</span>`).join(" ")] : null,
    ])}`, { hero: true, id: "cfgSummary" });

  return `<div class="stack cfg-stack">
    <div class="cfg-tabs">${tabs}</div>
    ${summary}
    <div class="g2" style="align-items:start;">
      ${coverageCard(pk)}
      <div class="card">
        <div class="hd"><h3>${esc(t("packs.signals.title"))}</h3></div>
        <div class="bd">${signalsBody(pk)}</div>
      </div>
    </div>
    <div class="cfg-block-title">
      <span class="section-title">${esc(t("packs.types.title", LANG, { n: types.length }))}</span>
      <span class="hint">${esc(t("packs.types.hint"))}</span>
      <span class="spacer"></span>
      ${offN ? pill(esc(t("packs.types.offN", LANG, { n: offN })), "dashed") : ""}
    </div>
    <div class="stack cfg-stack" id="cfgTypes">${types.map((s) => typeCard(pk, s, ov, state)).join("")}</div>
    <div class="hint" style="padding:0 2px;">${esc(t("packs.types.engineNote"))}</div>
    ${paramsCard(pk)}
    <div id="cfgAudit">${auditCard(state)}</div>
  </div>`;
}

/* ------------------------------------------------------------------ 视图 */
export async function view(ctx) {
  ctx.setTitle(t("packs.title"), t("packs.sub"));
  const data = { packs: await listPacks() };
  const state = { idx: 0, confirm: null, msg: null, resetConfirm: false };

  const redrawTypes = () => {
    const pk = (data.packs || [])[Math.min(state.idx, (data.packs || []).length - 1)];
    if (!pk) return;
    const el = ctx.main.querySelector("#cfgTypes");
    if (el) el.innerHTML = (pk.event_types || []).map((s) => typeCard(pk, s, readOverrides(), state)).join("");
  };
  const redrawAudit = () => {
    const el = ctx.main.querySelector("#cfgAudit");
    if (el) el.innerHTML = auditCard(state);
  };
  const redrawAll = () => {
    ctx.main.innerHTML =
      pageHead(esc(t("packs.title")), esc(t("packs.sub")),
        `<button class="btn sm" data-act="reload">${icon("refresh", { size: 14 })}${esc(t("common.refresh"))}</button>`) +
      notice(t("packs.boundary"), "dashed") +
      packsBody(data, state);
    bind();
  };

  function applyToggle(pk, typeId, next) {
    const ov = readOverrides();
    const cur = typeEnabled(ov, pk.id, typeId);
    if (cur === next) { state.confirm = null; redrawTypes(); return; }
    const spec = (pk.event_types || []).find((s) => s.id === typeId) || {};
    const at = new Date().toISOString();
    ov[pk.id] = ov[pk.id] || {};
    ov[pk.id][typeId] = { enabled: next, at };
    const saved = writeOverrides(ov);
    pushAudit({
      at, actor: "local-preview", action: "toggle",
      pack_id: pk.id, pack_version: pk.version, event_type: typeId,
      name_zh: spec.name_zh || "", name_en: spec.name_en || "",
      from: cur, to: next, scope: "local_browser",
    });
    state.confirm = null;
    state.msg = saved
      ? { tone: "ok", html: t(next ? "packs.done.on" : "packs.done.off", LANG, { name: nameOf(spec, typeId) }) }
      : { tone: "bad", html: t("packs.storeFail") };
    redrawTypes();
    redrawAudit();
  }

  function bind() {
    ctx.main.onclick = async (ev) => {
      const btn = ev.target.closest("[data-act]");
      if (!btn || !ctx.main.contains(btn)) return;
      const act = btn.getAttribute("data-act");
      const pk = (data.packs || [])[Math.min(state.idx, (data.packs || []).length - 1)];

      if (act === "reload") {
        data.packs = await listPacks({ force: true });
        state.idx = 0; state.confirm = null;
        state.msg = { tone: "ok", html: t("packs.reload.done") };
        redrawAll();
      } else if (act === "pick") {
        state.idx = Number(btn.getAttribute("data-idx")) || 0;
        state.confirm = null;
        redrawAll();
      } else if (act === "toggle" && pk) {
        const typeId = btn.getAttribute("data-type");
        const cur = typeEnabled(readOverrides(), pk.id, typeId);
        state.confirm = { packId: pk.id, typeId, next: !cur };
        redrawTypes();
      } else if (act === "ok" && pk && state.confirm) {
        applyToggle(pk, state.confirm.typeId, state.confirm.next);
      } else if (act === "cancel") {
        state.confirm = null; redrawTypes();
      } else if (act === "reset-open") {
        state.resetConfirm = true; redrawAudit();
      } else if (act === "reset-cancel") {
        state.resetConfirm = false; redrawAudit();
      } else if (act === "reset-ok" && pk) {
        const ok = writeOverrides({});
        pushAudit({
          at: new Date().toISOString(), actor: "local-preview", action: "reset",
          pack_id: pk.id, pack_version: pk.version, event_type: "", name_zh: "", name_en: "",
          from: null, to: null, scope: "local_browser",
        });
        state.resetConfirm = false;
        state.msg = { tone: ok ? "ok" : "bad", html: ok ? t("packs.audit.resetOk") : t("packs.storeFail") };
        redrawTypes(); redrawAudit();
      }
    };
  }

  redrawAll();
}
