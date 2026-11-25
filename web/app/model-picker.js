/* ============================================================================
   具体模型选择器（DSH 式）：选"模型"而不是选"厂商档案"。
   - 列表来自 GET /api/model/catalog：各可用档案 × 网关实时 /models（服务端短缓存），
     前端不写死任何模型；换网关/加模型无需改代码。
   - 选择 = {profile_id, model}：profile 决定端点与密钥，model 覆盖本轮快/强模型。
   - 交互：单击 chip 直接出列表，点模型即替换（无搜索框）；弹窗挂 body + fixed
     定位，避免 composer 外层 overflow 裁切。
   - 纪律：未过多模态测试的档案条目置灰（与旧版"只显示已验证档案"同口径）；
     列表拉取失败如实提示，不假装成功；密钥永不经过本模块。
   ========================================================================== */
import { t, LANG, registerDict } from "./i18n.js?v=20261028a";
import { esc, icon } from "./ui.js";
import { getModelCatalog } from "./api.js?v=20261125a";

registerDict({
  zh: {
    "mp.default": "默认模型",
    "mp.title": "选择本次对话使用的具体模型（端点与密钥来自所选档案）",
    "mp.loading": "正在加载模型列表…",
    "mp.failed": "模型列表加载失败",
    "mp.retry": "重试",
    "mp.none": "没有已验证多模态的模型档案；将使用服务端默认，画面观察可能降级。",
    "mp.empty": "没有匹配的模型",
    "mp.unverified": "未验证",
    "mp.unverifiedHint": "该档案尚未通过多模态测试：先到「模型与接入」页测试，通过后才能选择。",
    "mp.vision": "视觉",
    "mp.fast": "快",
    "mp.strong": "强",
    "mp.profileList": "档案清单",
    "mp.refresh": "刷新列表",
    "mp.defaultHint": "沿用档案的快/强模型",
  },
  en: {
    "mp.default": "Default model",
    "mp.title": "Pick the concrete model for this chat (endpoint & key come from the profile)",
    "mp.loading": "Loading model list…",
    "mp.failed": "Failed to load the model list",
    "mp.retry": "Retry",
    "mp.none": "No verified multimodal profile; the server default will be used and visual observation may degrade.",
    "mp.empty": "No matching model",
    "mp.unverified": "Unverified",
    "mp.unverifiedHint": "This profile has not passed the multimodal test: test it under Models & access first.",
    "mp.vision": "vision",
    "mp.fast": "fast",
    "mp.strong": "strong",
    "mp.profileList": "profile list",
    "mp.refresh": "Refresh list",
    "mp.defaultHint": "Keep the profile's fast/strong models",
  },
});

const LS_KEY = "panoptes.modelPick";
const CLIENT_TTL_MS = 60000;
let _catalog = null;
let _catalogAt = 0;
let _pending = null;

export function readPick() {
  try {
    const raw = localStorage.getItem(LS_KEY);
    const p = raw ? JSON.parse(raw) : null;
    return p && typeof p === "object" && p.model ? p : null;
  } catch { return null; }
}
function writePick(p) {
  try {
    if (p) localStorage.setItem(LS_KEY, JSON.stringify(p));
    else localStorage.removeItem(LS_KEY);
  } catch { /* 隐私模式等场景下 localStorage 不可用：选择仅在本次会话内存里生效 */ }
}

export function loadCatalog(force = false) {
  const now = Date.now();
  if (!force && _catalog && now - _catalogAt < CLIENT_TTL_MS) return Promise.resolve(_catalog);
  if (!force && _pending) return _pending;
  _pending = getModelCatalog()
    .then((d) => {
      _catalog = d || { entries: [] };
      _catalogAt = Date.now();
      return _catalog;
    })
    .finally(() => { _pending = null; });
  return _pending;
}

const entryLabel = (e) => (LANG === "zh" ? e.label_zh || e.label_en || e.id : e.label_en || e.label_zh || e.id);
const ctxLabel = (n) => (n >= 1000000 ? `${Math.round(n / 1000000)}M` : n >= 1000 ? `${Math.round(n / 1000)}K` : String(n));

function pickLabel(p) {
  if (!p) return t("mp.default");
  return (LANG === "zh" ? p.label_zh || p.label_en : p.label_en || p.label_zh) || p.model;
}

/** 把选择性挂到宿主元素（composer 里的 chip 容器）。返回 { getPick, refresh }。 */
export function mountModelPicker(host, { onChange } = {}) {
  let pick = readPick();
  let entries = [];
  let state = "loading"; // loading | ok | failed | none
  let open = false;

  // 同一页面只允许一个弹窗：视图重挂（切语言/切会话）时清掉上一份
  document.querySelectorAll("body > .mp-pop").forEach((n) => n.remove());
  const ac = new AbortController();

  host.classList.add("model-picker");
  host.innerHTML = `
    <button type="button" class="mp-chip" aria-haspopup="listbox" aria-expanded="false" title="${esc(t("mp.title"))}">
      ${icon("cpu", { size: 12 })}<span class="mp-label">${esc(pickLabel(pick))}</span>${icon("chevD", { size: 11 })}
    </button>`;
  const chip = host.querySelector(".mp-chip");
  const pop = document.createElement("div");
  pop.className = "mp-pop";
  pop.hidden = true;
  pop.innerHTML = `
    <div class="mp-bar">
      <button type="button" class="btn sm mp-refresh" title="${esc(t("mp.refresh"))}">${icon("refresh", { size: 12 })}</button>
    </div>
    <div class="mp-list" role="listbox"></div>`;
  document.body.appendChild(pop);
  const list = pop.querySelector(".mp-list");

  function paintChip() {
    host.querySelector(".mp-label").textContent = pickLabel(pick);
    chip.disabled = state === "none";
    chip.title = state === "none" ? t("mp.none") : t("mp.title");
  }

  function rowHtml(e) {
    const sel = pick && pick.model === e.id && (pick.profile_id || "") === (e.profile_id || "");
    const badges = [];
    if (e.vision === true) badges.push(`<span class="mp-badge ok">${esc(t("mp.vision"))}</span>`);
    if (e.context) badges.push(`<span class="mp-badge">${esc(ctxLabel(e.context))}</span>`);
    if (e.tier === "fast" || e.fast) badges.push(`<span class="mp-badge">${esc(t("mp.fast"))}</span>`);
    if (e.tier === "strong" || e.strong) badges.push(`<span class="mp-badge">${esc(t("mp.strong"))}</span>`);
    if (e.source === "profile") badges.push(`<span class="mp-badge dim">${esc(t("mp.profileList"))}</span>`);
    const dis = !e.verified;
    const note = (LANG === "zh" ? e.note_zh : e.note_en) || "";
    const title = dis ? t("mp.unverifiedHint") : note ? `${e.id} · ${e.provider} — ${note}` : `${e.id} · ${e.provider}`;
    return `<button type="button" role="option" aria-selected="${sel}" class="mp-row${sel ? " sel" : ""}${dis ? " dis" : ""}"
      data-model="${esc(e.id)}" data-profile="${esc(e.profile_id || "")}" ${dis ? "disabled" : ""}
      title="${esc(title)}">
      <span class="mp-rowmain">
        <span class="mp-rowlabel">${esc(entryLabel(e))}</span>
        <span class="mp-badges">${badges.join("")}${note ? `<span class="mp-badge warn">⚠</span>` : ""}${dis ? `<span class="mp-badge warn">${esc(t("mp.unverified"))}</span>` : ""}</span>
      </span>
      <span class="mp-rowsub mono">${esc(e.id)}${e.provider ? ` · ${esc(e.provider)}` : ""}</span>
    </button>`;
  }

  function paintList() {
    if (state === "loading") { list.innerHTML = `<div class="mp-state">${esc(t("mp.loading"))}</div>`; return; }
    if (state === "failed") {
      list.innerHTML = `<div class="mp-state bad">${esc(t("mp.failed"))}
        <button type="button" class="btn sm mp-retry">${esc(t("mp.retry"))}</button></div>`;
      return;
    }
    const verified = entries.filter((e) => e.verified);
    const rest = entries.filter((e) => !e.verified);
    const ordered = [...verified, ...rest];
    list.innerHTML = `
      <button type="button" class="mp-row${!pick ? " sel" : ""}" data-model="" data-profile="">
        <span class="mp-rowmain"><span class="mp-rowlabel">${esc(t("mp.default"))}</span></span>
        <span class="mp-rowsub">${esc(t("mp.defaultHint"))}</span>
      </button>
      ${ordered.map(rowHtml).join("") || `<div class="mp-state">${esc(t("mp.empty"))}</div>`}`;
  }

  function place() {
    // fixed 定位：优先 chip 上方右对齐；上方放不下就放下方；左右钳进视口
    const r = chip.getBoundingClientRect();
    const vw = window.innerWidth, vh = window.innerHeight;
    const w = Math.min(340, vw - 16);
    pop.style.width = `${w}px`;
    pop.hidden = false;
    const h = Math.min(pop.offsetHeight, 400);
    const left = Math.min(Math.max(8, r.right - w), vw - w - 8);
    let top = r.top - 8 - h;
    if (top < 8) top = Math.min(r.bottom + 8, vh - h - 8);
    pop.style.left = `${left}px`;
    pop.style.top = `${Math.max(8, top)}px`;
  }

  function setOpen(v) {
    open = v;
    chip.setAttribute("aria-expanded", String(v));
    if (v) { paintList(); place(); }
    else pop.hidden = true;
  }

  async function refresh(force = false) {
    state = "loading"; paintChip(); if (open) { paintList(); place(); }
    try {
      const d = await loadCatalog(force);
      entries = (d && d.entries) || [];
      state = entries.some((e) => e.verified) ? "ok" : "none";
      // 已存选择失效（档案被删/未验证/模型下线）→ 诚实回落到默认，不静默沿用幽灵模型
      if (pick && !entries.some((e) => e.verified && e.id === pick.model && (e.profile_id || "") === (pick.profile_id || ""))) {
        pick = null; writePick(null);
        if (onChange) onChange(null);
      }
    } catch {
      state = "failed";
    }
    paintChip(); if (open) { paintList(); place(); }
  }

  chip.onclick = () => setOpen(!open);
  pop.querySelector(".mp-refresh").onclick = () => refresh(true);
  list.onclick = (ev) => {
    const retry = ev.target.closest(".mp-retry");
    if (retry) return refresh(true);
    const row = ev.target.closest(".mp-row");
    if (!row || row.disabled) return;
    const model = row.getAttribute("data-model") || "";
    const profileId = row.getAttribute("data-profile") || "";
    if (!model) {
      pick = null;
    } else {
      const e = entries.find((x) => x.id === model && (x.profile_id || "") === profileId);
      if (!e || !e.verified) return;
      pick = { model, profile_id: profileId || "", label_zh: e.label_zh || "", label_en: e.label_en || "", provider: e.provider || "" };
    }
    writePick(pick);
    paintChip();
    setOpen(false);
    if (onChange) onChange(pick);
  };
  const guard = () => {
    // 视图已重挂（host 不在文档里）→ 自清理，避免 body 弹窗与监听器泄漏
    if (!host.isConnected) { ac.abort(); pop.remove(); return true; }
    return false;
  };
  document.addEventListener("mousedown", (ev) => {
    if (guard()) return;
    if (open && !host.contains(ev.target) && !pop.contains(ev.target)) setOpen(false);
  }, { signal: ac.signal });
  document.addEventListener("keydown", (ev) => {
    if (guard()) return;
    if (open && ev.key === "Escape") setOpen(false);
  }, { signal: ac.signal });
  window.addEventListener("scroll", () => { if (guard()) return; if (open) place(); }, { capture: true, signal: ac.signal });
  window.addEventListener("resize", () => { if (guard()) return; if (open) place(); }, { signal: ac.signal });

  paintChip();
  refresh();
  return { getPick: () => pick, refresh };
}