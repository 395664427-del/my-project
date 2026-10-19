/* ============================================================================
   设置（US8 / FR-053–056）
   四项各自的口径：
     · 动效：motionPref()/setMotionPref()（shell.js）——切换立即生效并持久化（FR-054），
       首次访问默认尊重系统「减少动态效果」（FR-055）；OFF 时信息不缺失（FR-056）。
     · 语言：setLang() + 重挂（不整页重载），保持当前页面参数（FR-047/048）。
     · 数据源：只显示与探测，不伪造；重新探测 = boot() + 重挂。
     · 显示偏好：三项**只读**展示并写明为什么不能改（spec 注记待澄清）——不做假开关（FR-044 同纪律）。
   ========================================================================== */
import { t, registerDict, LANG, setLang, audit } from "../i18n.js";
import { mount, motionPref, setMotionPref } from "../shell.js";
import { Store, boot, listTasks } from "../api.js";
import { icon, pill, card, notice, kv, pageHead, esc } from "../ui.js";

registerDict({
  zh: {
    "settings.title": "设置",
    "settings.sub": "语言、动效与显示偏好（偏好只存本机浏览器）",
    "settings.appearance": "外观与动效",
    "settings.motion.t": "动效（Motion）",
    "settings.motion.d": "关闭后停止一切非必要动效（过渡、脉冲、自动轮播、自动滚动）；信息与操作能力不减，数据刷新属于数据变化、不受影响（FR-053/056）。",
    "settings.motion.srcSaved": "本机偏好：<b>{v}</b>（键 <span class=\"mono\">panoptes.motion</span>）",
    "settings.motion.srcSystem": "本机未设置偏好 → 跟随系统「减少动态效果」。系统当前声明：{v}",
    "settings.motion.on": "开",
    "settings.motion.off": "关",
    "settings.motion.sysYes": "是（系统请求减少动效）",
    "settings.motion.sysNo": "否（系统未声明）",
    "settings.motion.saved": "已保存到本机偏好并立即生效。",
    "settings.motion.note": "默认值口径：首次访问尊重系统偏好，系统未声明时默认开（FR-055）；偏好先于渲染应用，不会「先播动效再切换」（FR-054）。",
    "settings.lang.t": "界面语言",
    "settings.lang.d": "切换立即生效：重挂当前视图（不整页重载），保持当前页面与参数（FR-047）；默认语言按「用户偏好 → 浏览器语言」解析（FR-048）。",
    "settings.lang.current": "当前界面语言：<b>{v}</b>",
    "settings.lang.zh": "中文",
    "settings.lang.en": "English",
    "settings.data.title": "数据源",
    "settings.data.mode": "当前模式",
    "settings.data.modeDev": "本地数据面（dev）：读 runs/ 下的真实产物",
    "settings.data.modeDemo": "静态样例（demo）：设计目录的示例数据源",
    "settings.data.origin": "数据面地址",
    "settings.data.runs": "runs/ 任务数",
    "settings.data.updated": "最后成功探测",
    "settings.data.reprobe": "重新探测",
    "settings.data.probing": "探测中…",
    "settings.data.done": "已重新探测数据面并重挂当前页。",
    "settings.data.note": "数据面是只读预览服务（<span class=\"mono\">web/server.py</span>）：直接读 runs/ 产物，无登录与权限判定。",
    "settings.data.notePlatform": "数据面是<b>平台后端</b>（FastAPI）：本页的账号、视频、任务、模型配置都由它提供，并按租户隔离。",
    "settings.data.taskErr": "任务列表拉取失败：{v}",
    "settings.srcNotes": "数据源说明（数据面自报，原文，未翻译）",
    "settings.errors": "请求错误（原文）",
    "settings.display.title": "显示偏好",
    "settings.display.theme": "主题",
    "settings.display.themeV": "浅色 v3（主蓝 #0A59F7 / 品牌紫 #7326FF）",
    "settings.display.density": "密度",
    "settings.display.densityV": "标准（桌面优先）",
    "settings.display.unit": "单位",
    "settings.display.unitV": "像素（平台输出像素量）",
    "settings.display.readonly": "只读",
    "settings.display.note": "三项均为<b>只读</b>：暗色指挥中心版、密度与物理单位标定都依赖后续澄清（spec 注记；物理单位需 003/004 给出标定来源）。未定之前不摆开关、不显示未标定的 m / m·s⁻¹（宪法 Principle III）。",
    "settings.store.title": "本机偏好存储",
    "settings.store.note": "下列键存在本机浏览器（<span class=\"mono\">localStorage</span>）。<b>语言偏好</b>已改为服务端持久化（平台模式）；动效开关属界面偏好，刻意留在本机。",
    "settings.store.empty": "本机暂无偏好键（全部使用默认值）。",
    "settings.store.valEmpty": "（空）",
    "settings.audit.title": "界面自检",
    "settings.audit.keys": "已注册文案 key",
    "settings.audit.missing": "缺翻（zh/en 任一侧为空）",
    "settings.audit.ok": "0 缺翻",
    "settings.audit.hint": "口径与 FR-051/077 一致：扫描全部已注册字典的中英两侧；有缺翻时页面顶部同时出现告警，且缺翻 key 会以 key 原文显形（不静默留空）。",
    "settings.audit.fail": "{n} 个 key 缺翻译：",
    "settings.notSet": "未设置",
  },
  en: {
    "settings.title": "Settings",
    "settings.sub": "Language, motion and display preferences (stored in this browser only)",
    "settings.appearance": "Appearance & motion",
    "settings.motion.t": "Motion",
    "settings.motion.d": "When off, every non-essential animation stops (transitions, pulses, auto-rotation, auto-scroll); no information or capability is lost, and data refreshes keep working because they are data changes, not motion (FR-053/056).",
    "settings.motion.srcSaved": "Local preference: <b>{v}</b> (key <span class=\"mono\">panoptes.motion</span>)",
    "settings.motion.srcSystem": "No local preference yet → follows the system “reduce motion” setting. System currently declares: {v}",
    "settings.motion.on": "ON",
    "settings.motion.off": "OFF",
    "settings.motion.sysYes": "yes (system asks for reduced motion)",
    "settings.motion.sysNo": "no (system declares nothing)",
    "settings.motion.saved": "Saved to this browser and applied immediately.",
    "settings.motion.note": "Default rule: first visit respects the system preference, defaulting to ON when the system declares nothing (FR-055); the preference is applied before rendering, so nothing plays first and then switches off (FR-054).",
    "settings.lang.t": "Interface language",
    "settings.lang.d": "Switching takes effect immediately by re-mounting the current view (no full reload), keeping the current page and its parameters (FR-047); the default language resolves as “user preference → browser language” (FR-048).",
    "settings.lang.current": "Current interface language: <b>{v}</b>",
    "settings.lang.zh": "中文",
    "settings.lang.en": "English",
    "settings.data.title": "Data source",
    "settings.data.mode": "Mode",
    "settings.data.modeDev": "Local data plane (dev): reads real artifacts under runs/",
    "settings.data.modeDemo": "Static samples (demo): the design folder's sample data source",
    "settings.data.origin": "Data-plane origin",
    "settings.data.runs": "Tasks under runs/",
    "settings.data.updated": "Last successful probe",
    "settings.data.reprobe": "Re-probe",
    "settings.data.probing": "Probing…",
    "settings.data.done": "Re-probed the data plane and re-mounted this page.",
    "settings.data.note": "The data plane is a read-only preview service (<span class=\"mono\">web/server.py</span>): it reads artifacts from runs/, with no login or authorization checks.",
    "settings.data.notePlatform": "The data plane is the <b>platform backend</b> (FastAPI): it provides accounts, videos, tasks and model config for this page, isolated per tenant.",
    "settings.data.taskErr": "Task list request failed: {v}",
    "settings.srcNotes": "Data-source notes (verbatim from the data plane, untranslated)",
    "settings.errors": "Request errors (verbatim)",
    "settings.display.title": "Display preferences",
    "settings.display.theme": "Theme",
    "settings.display.themeV": "Light v3 (brand blue #0A59F7 / brand purple #7326FF)",
    "settings.display.density": "Density",
    "settings.display.densityV": "Standard (desktop first)",
    "settings.display.unit": "Units",
    "settings.display.unitV": "Pixels (the platform reports pixel quantities)",
    "settings.display.readonly": "Read-only",
    "settings.display.note": "All three are <b>read-only</b>: the dark command-centre theme, density and physical-unit calibration all await clarification (spec notes; physical units need a calibration source from 003/004). Until then: no switches and no uncalibrated m / m·s⁻¹ (Principle III).",
    "settings.store.title": "Local preference storage",
    "settings.store.note": "These keys live in this browser (<span class=\"mono\">localStorage</span>). The <b>language preference</b> is now persisted server-side (platform mode); the motion switch is a UI preference and deliberately stays local.",
    "settings.store.empty": "No local preference key yet (all defaults in use).",
    "settings.store.valEmpty": "(empty)",
    "settings.audit.title": "Interface self-check",
    "settings.audit.keys": "Registered copy keys",
    "settings.audit.missing": "Missing translations (either zh or en empty)",
    "settings.audit.ok": "0 missing",
    "settings.audit.hint": "Same scope as FR-051/077: every registered dictionary is scanned on both the zh and en side; when something is missing the top bar warns too, and the key itself shows as raw text instead of a silent blank.",
    "settings.audit.fail": "{n} keys without a translation:",
    "settings.notSet": "not set",
  },
});

const LS_KEYS = ["panoptes.lang", "panoptes.motion", "panoptes.packs.overrides", "panoptes.packs.audit"];
const short = (s, n = 90) => (s.length > n ? `${s.slice(0, n)}…` : s);
const sysReduced = () => window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

function motionSrcHtml() {
  const pref = motionPref();
  const saved = localStorage.getItem("panoptes.motion");
  return saved
    ? t("settings.motion.srcSaved", LANG, { v: pref === "off" ? t("settings.motion.off") : t("settings.motion.on") })
    : t("settings.motion.srcSystem", LANG, { v: sysReduced() ? t("settings.motion.sysYes") : t("settings.motion.sysNo") });
}

function motionRow() {
  const pref = motionPref();
  return `<div class="cfg-set">
    <div>
      <div class="t">${esc(t("settings.motion.t"))}</div>
      <div class="d">${esc(t("settings.motion.d"))}</div>
      <div class="hint" id="motionSrc">${motionSrcHtml()}</div>
      <div class="hint">${esc(t("settings.motion.note"))}</div>
    </div>
    <div class="cfg-set-ctl">
      <button class="switch" id="motionSwitch" role="switch" aria-checked="${pref === "on" ? "true" : "false"}"
        aria-label="${esc(t("settings.motion.t"))}"></button>
      <div class="cfg-swap" id="motionState">${esc(t("settings.motion.t"))}：<span class="mono">${esc(pref === "on" ? t("settings.motion.on") : t("settings.motion.off"))}</span></div>
      <div class="hint" id="motionSaved"></div>
    </div>
  </div>`;
}

function langRow() {
  return `<div class="cfg-set">
    <div>
      <div class="t">${esc(t("settings.lang.t"))}</div>
      <div class="d">${esc(t("settings.lang.d"))}</div>
      <div class="hint">${t("settings.lang.current", LANG, { v: LANG === "zh" ? "中文" : "English" })}</div>
    </div>
    <div class="cfg-set-ctl">
      <div class="cfg-radio" role="radiogroup" aria-label="${esc(t("settings.lang.t"))}">
        <button class="btn ${LANG === "zh" ? "on" : ""}" role="radio" aria-checked="${LANG === "zh"}"
          data-act="lang" data-lang="zh">${esc(t("settings.lang.zh"))}</button>
        <button class="btn ${LANG === "en" ? "on" : ""}" role="radio" aria-checked="${LANG === "en"}"
          data-act="lang" data-lang="en">${esc(t("settings.lang.en"))}</button>
      </div>
    </div>
  </div>`;
}

function dataCard(tasks, taskErr) {
  const dev = Store.mode === "dev";
  const n = tasks ? tasks.length : null;
  const notes = Store.notes || [];
  const errors = Store.errors || [];
  const diag = (notes.length || errors.length || taskErr)
    ? `<div class="cfg-notes" style="margin-top:12px;">
        ${notes.length ? `<div class="hint">${esc(t("settings.srcNotes"))}</div>
          <ul style="margin:6px 0 0;padding-left:18px;">${notes.map((s) => `<li>${esc(s)}</li>`).join("")}</ul>` : ""}
        ${errors.length ? `<div class="hint" style="margin-top:8px;">${esc(t("settings.errors"))}</div>` : ""}
        ${taskErr ? `<div class="hint" style="margin-top:8px;">${esc(t("settings.data.taskErr", LANG, { v: taskErr }))}</div>` : ""}
      </div>` : "";
  return card(esc(t("settings.data.title")), `
    ${kv([
      [t("settings.data.mode"), `${dev ? pill(esc("dev"), "blue") : pill(esc("demo"), "amber")}
        <span class="hint-ink">${esc(t(dev ? "settings.data.modeDev" : "settings.data.modeDemo"))}</span>`],
      [t("settings.data.origin"), Store.origin ? `<span class="mono">${esc(Store.origin)}</span>` : `<span class="faint">${esc(t("settings.notSet"))}</span>`],
      [t("settings.data.runs"), n === null ? `<span class="faint">${esc(t("common.none"))}</span>` : `<span class="num strong">${n}</span>`],
      [t("settings.data.updated"), Store.updatedAt ? `<span class="mono">${esc(Store.updatedAt)}</span>` : `<span class="faint">${esc(t("common.none"))}</span>`],
    ])}
    <div class="hint" style="margin-top:10px;">${t(Store.mode === "api" ? "settings.data.notePlatform" : "settings.data.note")}</div>
    ${diag}`,
  { right: `<button class="btn sm" id="reprobe">${icon("refresh", { size: 14 })}${esc(t("settings.data.reprobe"))}</button>` });
}

function displayCard() {
  return card(esc(t("settings.display.title")), `
    ${kv([
      [t("settings.display.theme"), `<span class="strong">${esc(t("settings.display.themeV"))}</span>`],
      [t("settings.display.density"), `${esc(t("settings.display.densityV"))}`],
      [t("settings.display.unit"), `${esc(t("settings.display.unitV"))}`],
    ])}
    <div style="margin-top:12px;">${notice(t("settings.display.note"), "dashed")}</div>
    <div class="hint" style="margin-top:10px;">${esc(t("ev.unit.pxNote"))}</div>`,
  { right: pill(esc(t("settings.display.readonly")), "grey") });
}

function storeCard() {
  const rows = LS_KEYS.map((k) => {
    const v = localStorage.getItem(k);
    return [k, v === null
      ? `<span class="faint">${esc(t("settings.store.valEmpty"))}</span>`
      : `<span class="mono" style="font-size:11.5px;word-break:break-all;">${esc(short(v))}</span>`];
  });
  return card(esc(t("settings.store.title")), `
    ${kv(rows)}
    <div class="hint" style="margin-top:10px;">${t("settings.store.note")}</div>`);
}

function auditCard() {
  const a = audit();
  return card(esc(t("settings.audit.title")), `
    <div class="cfg-kpis">
      <div class="cfg-kpi"><div class="k">${esc(t("settings.audit.keys"))}</div><div class="v">${a.total}</div></div>
      <div class="cfg-kpi"><div class="k">${esc(t("settings.audit.missing"))}</div>
        <div class="v" style="color:${a.ok ? "var(--ok-ink)" : "var(--danger-ink)"};">${a.ok ? esc(t("settings.audit.ok")) : a.missing.length}</div></div>
    </div>
    ${a.ok ? "" : `<div style="margin-top:12px;">${notice(`${esc(t("settings.audit.fail", LANG, { n: a.missing.length }))}
      <span class="mono">${esc(a.missing.slice(0, 8).join(", "))}</span>`, "warn")}</div>`}
    <div class="hint" style="margin-top:10px;">${esc(t("settings.audit.hint"))}</div>`,
  { right: a.ok ? pill(esc(t("settings.audit.ok")), "green") : pill(String(a.missing.length), "red") });
}

/* ------------------------------------------------------------------ 视图 */
export async function view(ctx) {
  ctx.setTitle(t("settings.title"), t("settings.sub"));
  let tasks = null, taskErr = null;
  try {
    tasks = await listTasks();
  } catch (e) {
    taskErr = String((e && e.message) || e);
  }

  const draw = () => {
    ctx.main.innerHTML = pageHead(esc(t("settings.title")), esc(t("settings.sub"))) + `
      <div class="stack cfg-stack">
        ${card(esc(t("settings.appearance")), motionRow() + langRow())}
        ${dataCard(tasks, taskErr)}
        ${displayCard()}
        ${storeCard()}
        ${auditCard()}
      </div>`;
    const sw = ctx.main.querySelector("#motionSwitch");
    if (sw) sw.onclick = () => {
      const next = motionPref() === "off" ? "on" : "off";
      setMotionPref(next);                     // 立即生效（data-motion）+ 持久化（FR-053/054）
      sw.setAttribute("aria-checked", next === "on" ? "true" : "false");
      const st = ctx.main.querySelector("#motionState");
      if (st) st.innerHTML = `${esc(t("settings.motion.t"))}：<span class="mono">${esc(next === "on" ? t("settings.motion.on") : t("settings.motion.off"))}</span>`;
      const sr = ctx.main.querySelector("#motionSrc");
      if (sr) sr.innerHTML = motionSrcHtml();
      const sv = ctx.main.querySelector("#motionSaved");
      if (sv) sv.textContent = t("settings.motion.saved");
    };
    const rb = ctx.main.querySelector("#reprobe");
    if (rb) rb.onclick = async () => {
      rb.disabled = true;
      rb.textContent = t("settings.data.probing");
      await boot();
      try { await listTasks({ force: true }); } catch { /* 失败原因已在 ctx 里如实显示 */ }
      await mount({ view, active: "settings.html" });   // 重挂：顶栏 chip 与页内数字同步刷新
    };
    ctx.main.onclick = (ev) => {
      const b = ev.target.closest('[data-act="lang"]');
      if (!b) return;
      const lang = b.getAttribute("data-lang");
      if (lang === LANG) return;
      setLang(lang);
      mount({ view, active: "settings.html" });          // 不整页重载（FR-047）
    };
  };
  draw();
}
