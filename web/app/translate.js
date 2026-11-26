/* ============================================================================
   运行时翻译 · 客户端控制器（对齐 DeepSeek Harness 的 cot-translation）

   为什么需要它：本平台的**主路径**是产物层原生双语（`answer.text={zh,en}`、
   报告一次产出 `report.zh.md`/`report.en.md`），切换语言零延迟、零调用。
   但仍有三类文本只有一种语言：模型原话、旧版产物正文、用户自己输入的文字。
   这里给它们一条兜底通道：调 `/api/translate` 现翻，**原文永远保留**。

   与 DSH `ReasoningTranslation` 对齐的工程约束（逐条对应，不自己发明）：
     1. 按空行切**段落**，段落再按 `maxTextChars` 切**片段**（保留空白、不切碎代理对）；
     2. 只翻**已完成**的片段，还在流式增长中的尾巴保留原文；
     3. **串行**发请求、逐片段缓存、增量重绘（译文边到边显示）；
     4. `AbortController`：切语言 / 卸载组件 / 关闭视图 → 取消在途请求；
     5. 失败**保留原文**并给重试，绝不把失败渲染成"已翻译"；
     6. 原文与译文是**两个视图**，可随时切回，不是覆盖。
   ========================================================================== */
import { LANG } from "./i18n.js?v=20261028a";
import { esc } from "./ui.js?v=20261120a";

export const DEFAULT_MAX_CHARS = 4000;

/** 实时翻译总开关（2026-11-20 起默认关，仅用户在顶栏手动打开才启用）。关掉后不挂任何控件、不发任何请求。 */
const SWITCH_KEY = "panoptes.translate";
export function translationOn() {
  try {
    return localStorage.getItem(SWITCH_KEY) === "on";
  } catch {
    return false;
  }
}
export function setTranslationOn(on) {
  try {
    localStorage.setItem(SWITCH_KEY, on ? "on" : "off");
  } catch {
    /* 隐私模式下 localStorage 可能不可用：本次会话仍按内存值生效 */
  }
  _on = !!on;
}
let _on = translationOn();
export const translationEnabled = () => _on;

const _isHigh = (c) => c >= 0xd800 && c <= 0xdbff;

/**
 * 切分：段落（空行分隔）→ 片段（≤ maxChars）。
 * 保留原始空白与段落分隔符，避免把 Markdown 结构翻坏。
 * @param {string} text 原文
 * @param {boolean} running 尾巴是否还在增长（增长中的片段不翻）
 * @param {number} maxChars 单次请求上限
 * @returns {{text:string, suffix:string, complete:boolean}[]}
 */
export function fragments(text, running, maxChars = DEFAULT_MAX_CHARS) {
  const out = [];
  const src = String(text ?? "");
  const separator = /\r?\n(?:[\t ]*\r?\n)+/g;
  let start = 0;
  for (;;) {
    const m = separator.exec(src);
    let remaining = src.slice(start, m ? m.index : src.length);
    while (remaining.length > maxChars) {
      let cut = maxChars;
      if (_isHigh(remaining.charCodeAt(cut - 1))) cut -= 1; // 不切碎代理对（按码点判断）
      const ws = remaining.slice(0, cut).search(/\s+\S*$/);
      if (ws > 0) cut = ws; // 尽量在词边界切
      const piece = remaining.slice(0, cut);
      remaining = remaining.slice(cut);
      const suffix = (remaining.match(/^\s+/) || [""])[0];
      remaining = remaining.slice(suffix.length);
      out.push({ text: piece, suffix, complete: true });
    }
    out.push({ text: remaining, suffix: m ? m[0] : "", complete: m !== null || !running });
    if (m === null) break;
    start = m.index + m[0].length;
  }
  return out;
}

/**
 * 全局并发闸：同时最多 2 个翻译请求。
 * 为什么需要：会话列表一次会有几十个标题要翻，不限并发会瞬间超过服务端限流
 * （实测 80 个请求 → 后续全部 429，连聊天里的译文都跟着失败）。
 */
const MAX_INFLIGHT = 2;
let _inflight = 0;
const _waiting = [];

function _acquire() {
  if (_inflight < MAX_INFLIGHT) {
    _inflight += 1;
    return Promise.resolve();
  }
  return new Promise((resolve) => _waiting.push(resolve));
}

function _release() {
  _inflight -= 1;
  const next = _waiting.shift();
  if (next) {
    _inflight += 1;
    next();
  }
}

async function _limited(fn) {
  await _acquire();
  try {
    return await fn();
  } finally {
    _release();
  }
}

/** 一次翻译请求；`signal` 支持取消。 */
export async function translateText({ text, target, source = "", provider = "" }, signal) {
  const body = { text, target_language: target };
  if (source) body.source_language = source;
  if (provider) body.provider = provider;
  const ctrl = new AbortController();
  const onAbort = () => ctrl.abort();
  if (signal) {
    if (signal.aborted) ctrl.abort();
    else signal.addEventListener("abort", onAbort, { once: true });
  }
  try {
    // 单次请求上限由服务端给（capabilities），这里 60s 覆盖长段落
    const timer = setTimeout(() => ctrl.abort(), 60000);
    try {
      const r = await _limited(() =>
        fetch("/api/translate", {
          method: "POST",
          signal: ctrl.signal,
          credentials: "same-origin",
          headers: {
            "Content-Type": "application/json",
            "X-Panoptes-Client": "web",
            "Accept-Language": LANG,
          },
          body: JSON.stringify(body),
        }),
      );
      const data = await r.json().catch(() => null);
      if (!r.ok) {
        const err = (data && data.error) || {};
        const e = new Error(err.message || `HTTP ${r.status}`);
        e.code = err.code || `http_${r.status}`;
        e.status = r.status;
        // 429 是**平台限流**不是翻译失败：等一下重试一次，避免把内容区标成"翻译失败"。
        if (r.status === 429) {
          await new Promise((res) => setTimeout(res, 1500));
          return translateText({ text, target, source, provider }, signal);
        }
        throw e;
      }
      return data || {};
    } finally {
      clearTimeout(timer);
    }
  } finally {
    if (signal) signal.removeEventListener("abort", onAbort);
  }
}

/**
 * 一个视图的翻译生命周期控制器（DSH `ReasoningTranslation` 的等价物）。
 * 串行处理片段、缓存译文、增量发布、可取消。
 */
export class LiveTranslation {
  constructor({ target, maxChars = DEFAULT_MAX_CHARS, translate = translateText, publish = () => {} } = {}) {
    this.target = target || (LANG === "en" ? "en" : "zh");
    this.maxChars = maxChars;
    this._translate = translate;
    this._publish = publish;
    this._parts = [];
    this._cache = new Map();
    this._pending = false;
    this._failed = null;
    this._ctrl = new AbortController();
  }

  get disposed() {
    return this._ctrl.signal.aborted;
  }

  /** 采用当前原文；新增的已完成片段会排队翻译。 */
  update(text, running = false) {
    this._parts = fragments(text, running, this.maxChars);
    this._emit();
    void this._run();
  }

  retry() {
    this._failed = null;
    void this._run();
  }

  dispose() {
    this._ctrl.abort();
  }

  _emit() {
    if (this.disposed) return;
    const text = this._parts
      .map((p) => {
        const body = p.complete ? (this._cache.get(p.text) ?? p.text) : p.text;
        return body + p.suffix;
      })
      .join("");
    this._publish({
      text,
      pending: this._pending,
      failed: this._failed,
      done:
        !this._pending &&
        this._parts.every((p) => !p.complete || p.text.trim() === "" || this._cache.has(p.text)),
    });
  }

  async _run() {
    if (this._pending || this._failed || this.disposed) return;
    let next = this._parts.find((p) => p.complete && p.text.trim() !== "" && !this._cache.has(p.text));
    if (!next) return;
    this._pending = true;
    this._emit();
    try {
      while (next) {
        const r = await this._translate({ text: next.text, target: this.target }, this._ctrl.signal);
        if (this.disposed) return;
        const translated = typeof r === "string" ? r : ((r && r.text) ?? "");
        if (!String(translated).trim()) {
          // 空译文不能当成"翻译成功"（会把原文替换成空白）。
          const e = new Error("empty translation");
          e.code = "translation_invalid_response";
          throw e;
        }
        this._cache.set(next.text, translated);
        this._emit();
        next = this._parts.find((p) => p.complete && p.text.trim() !== "" && !this._cache.has(p.text));
      }
    } catch (e) {
      if (!this.disposed) this._failed = (e && (e.code || e.message)) || "translation_failed";
    } finally {
      this._pending = false;
      this._emit();
    }
  }
}

/**
 * 把一个只读文本块挂上「原文 / 译文」切换。
 *
 * @param {HTMLElement} host 容器（会被填满）
 * @param {{text:string, target?:string, source?:string, asHtml?:boolean, initial?:'original'|'translated'}} opts
 */
export function mountTranslation(host, opts = {}) {
  if (!host) return null;
  if (!_on && !opts.force) return null; // 总开关关闭：不挂控件、不发请求
  const text = String(opts.text ?? "");
  const target = opts.target || (LANG === "en" ? "en" : "zh");
  // 目标语言与文本语言相同就别挂控件：翻成自己等于什么都不做。
  if (!text.trim() || _looksLike(text, target)) return null;

  const ctrl = new LiveTranslation({ target });
  // auto：用户开着"实时翻译"，挂上就自动翻并直接显示译文（仍可一键切回原文）。
  const auto = !!opts.auto;
  let view = auto || opts.initial === "translated" ? "translated" : "original";
  let state = { text, pending: false, failed: null, done: false };

  host.innerHTML = `
    <div class="tr-box" data-phase="idle">
      <div class="tr-toolbar">
        <button type="button" class="tr-view on" data-act="original">${esc(_t("tr.viewOriginal"))}</button>
        <button type="button" class="tr-view" data-act="translated">${esc(_t("tr.viewTranslated"))}</button>
        <span class="tr-status" data-role="status"></span>
      </div>
      <div class="tr-body" data-role="body"></div>
      <div class="tr-hint" data-role="hint" hidden>${esc(_t("tr.notice"))}</div>
    </div>`;

  const box = host.querySelector(".tr-box");
  const body = host.querySelector('[data-role="body"]');
  const status = host.querySelector('[data-role="status"]');
  const hint = host.querySelector('[data-role="hint"]');
  const btns = [...host.querySelectorAll(".tr-view")];

  function render() {
    if (!box) return;
    const shown = view === "translated" ? state.text || "" : text;
    // `render` 用于"原文是 Markdown 源码"的场景：翻译结果也要按同一套规则渲染，
    // 否则把 Markdown 当 HTML 插进去会露出 `**`/`#` 这类原始标记。
    if (typeof opts.render === "function") body.innerHTML = opts.render(shown);
    else body.innerHTML = opts.asHtml ? shown : esc(shown);
    box.dataset.phase = state.failed
      ? "failed"
      : state.pending
        ? "running"
        : view === "translated"
          ? "done"
          : "idle";
    btns.forEach((b) => b.classList.toggle("on", b.dataset.act === view));
    if (state.failed) {
      status.innerHTML = `${esc(_t("tr.failed"))} · <button type="button" class="tr-retry" data-act="retry">${esc(_t("tr.retry"))}</button>`;
    } else if (state.pending) {
      status.textContent = _t("tr.running");
    } else if (view === "translated") {
      status.textContent = _t("tr.done");
    } else {
      status.textContent = "";
    }
    hint.hidden = view !== "translated";
  }

  host.addEventListener("click", (e) => {
    const btn = e.target.closest("[data-act]");
    if (!btn) return;
    const act = btn.dataset.act;
    if (act === "original") {
      view = "original";
      render();
    } else if (act === "translated") {
      view = "translated";
      if (!ctrl._parts.length) ctrl.update(text, false);
      render();
      if (state.failed) ctrl.retry();
    } else if (act === "retry") {
      ctrl.retry();
    }
  });

  ctrl._publish = (next) => {
    state = next;
    render();
  };
  render();
  // 自动模式**或** initial:"translated"：挂上就开始翻，不等用户点。
  // 只切视图不翻译会把原文标成"机器翻译"（phase=done 却零请求）——必须真的发请求。
  if (auto || opts.initial === "translated") ctrl.update(text, false);
  return {
    ctrl,
    setText(nextText) {
      ctrl.update(String(nextText ?? ""), false);
    },
    dispose() {
      ctrl.dispose();
      host.innerHTML = "";
    },
  };
}

const LOCALES = {
  zh: {
    "tr.viewOriginal": "查看原文",
    "tr.viewTranslated": "查看译文",
    "tr.running": "翻译中…",
    "tr.done": "机器翻译",
    "tr.failed": "翻译失败，已保留原文",
    "tr.retry": "重试",
    "tr.notice": "译文由机器生成，仅用于阅读；证据原话以原文为准。",
  },
  en: {
    "tr.viewOriginal": "View original",
    "tr.viewTranslated": "View translation",
    "tr.running": "Translating…",
    "tr.done": "Machine translation",
    "tr.failed": "Translation failed; the original text is preserved",
    "tr.retry": "Retry",
    "tr.notice":
      "Translations are machine-generated for reading only; evidence quotes stand in the original wording.",
  },
};

const _t = (key) => (LOCALES[LANG] && LOCALES[LANG][key]) || key;

/** 文本是否已经是目标语言（是则不必翻译）。 */
export function _looksLike(text, lang) {
  const raw = String(text || "");
  if (!raw.trim()) return true;
  const cjk = (raw.match(/[\u3400-\u4dbf\u4e00-\u9fff]/g) || []).length;
  const latin = (raw.match(/[A-Za-z]+/g) || []).length;
  if (!cjk && !latin) return true;
  const detected = cjk && !latin ? "zh" : latin && !cjk ? "en" : cjk * 2 >= latin ? "zh" : "en";
  return detected === (lang === "en" ? "en" : "zh");
}

export const translateNeeded = (text) => !_looksLike(text, LANG);

/**
 * 扫描 root 下所有 `[data-tr-text]` 占位并挂上控件。
 * **幂等**：同一个占位重复渲染不会重复发请求（已挂过就跳过）。
 * 目标语言已经是原文语言的占位直接移除（不留空壳）。
 */
export function mountPending(root = document, opts = {}) {
  if (!root || !root.querySelectorAll) return [];
  const out = [];
  root.querySelectorAll("[data-tr-text]").forEach((el) => {
    if (el.dataset.trMounted === "1") return;
    const text = el.getAttribute("data-tr-text") || "";
    if (!translateNeeded(text)) {
      el.remove();
      return;
    }
    el.dataset.trMounted = "1";
    const inst = mountTranslation(el, {
      ...opts,
      text,
      auto: el.dataset.trAuto === "1" || !!opts.auto,
    });
    if (inst) out.push(inst);
    else el.remove();
  });
  return out;
}

/**
 * 自动翻译占位：挂载即翻译并显示译文（用户的"实时翻译"开关打开时）。
 * 与 `slot()` 的区别是带 `data-tr-auto`，`mountPending` 会按自动模式挂载。
 */
export function autoSlot(text) {
  const raw = String(text ?? "");
  if (!_on) return "";
  if (!raw.trim() || !translateNeeded(raw)) return "";
  return `<div class="tr-slot" data-tr-text="${escapeAttr(raw)}" data-tr-auto="1"></div>`;
}

/** 进程内翻译缓存：同一个标题重复渲染不重复请求（服务端另有持久缓存）。 */
const _mem = new Map();

/**
 * 轻量"就地翻译"：直接把元素文本换成译文，`title` 保留原文。
 * 用于**窄容器**（会话列表标题等）——那里放不下完整工具栏，但仍要让另一种语言的
 * 读者看懂。失败一律保留原文，绝不写空串。
 *
 * @param {HTMLElement} el 目标元素
 * @param {string} text 原文
 * @param {{target?: string}} opts
 */
export async function translateInto(el, text, opts = {}) {
  if (!el || !_on) return;
  const raw = String(text ?? "");
  if (!raw.trim() || !translateNeeded(raw)) return;
  const target = opts.target || (LANG === "en" ? "en" : "zh");
  const key = `${target}\u0000${raw}`;
  const hit = _mem.get(key);
  if (hit) {
    if (hit !== raw) {
      el.setAttribute("title", raw);
      el.textContent = hit;
    }
    return;
  }
  try {
    const r = await translateText({ text: raw, target });
    const translated = String(r?.text ?? "");
    if (!translated.trim()) return;
    _mem.set(key, translated);
    if (!el.isConnected) return;
    el.setAttribute("title", raw);
    el.textContent = translated;
  } catch {
    /* 翻译失败：保留原文，不提示（列表里加错误条会盖住标题） */
  }
}

/** 生成一个翻译占位（文本语言与界面语言不同时才需要）。 */
export function slot(text) {
  const raw = String(text ?? "");
  if (!raw.trim() || !translateNeeded(raw)) return "";
  return `<div class="tr-slot" data-tr-text="${escapeAttr(raw)}"></div>`;
}

function escapeAttr(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}
