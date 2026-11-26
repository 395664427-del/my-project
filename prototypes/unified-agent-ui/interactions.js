/* ============================================================================
   统一 Agent 界面 · 原型交互层（生产级展示口径）
   - 页面转场：淡出 160ms 再跳转；reduced-motion 直跳
   - 语言切换：__i18n（文本节点级词典，含 placeholder / title）
   - 筛选：runs（单/多/历史）· events（四态+历史）· reports（产物类型）
     筛选后同步更新计数与空状态；kind 推断与语言无关
   - tab：workbench / multi 右栏与执行拓扑，面板带进场动效
   - 检索模式：placeholder + 模态说明联动
   - 发起页：effort 三档 → EffortProfile 预览联动；多视频工作集切换
   - URL 预设态（QA / 深链）：?lang=en&filter=multi&tab=wb-plan&effort=max&multi=1
   纪律：不伪造后端响应；注入文案全部走词典；数值口径来自 049/050
   ========================================================================== */
(function () {
  "use strict";
  var I = window.__i18n;
  var reduce = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  function t(zh) { return I ? I.t(zh) : zh; }
  function refresh() { if (I) I.refresh(); }

  /* ---------- 页面转场 ---------- */
  document.addEventListener("click", function (e) {
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    var a = e.target.closest ? e.target.closest("a[href]") : null;
    if (!a) return;
    var href = a.getAttribute("href");
    if (!href || href.charAt(0) === "#" || a.target === "_blank" || /^https?:/i.test(href)) return;
    if (reduce) return;
    e.preventDefault();
    document.body.classList.add("page-leave");
    setTimeout(function () { location.href = href; }, 160);
  });

  /* ---------- 语言 ---------- */
  var lb = document.getElementById("langBtn");
  if (lb && I) lb.addEventListener("click", function () { I.setLang(I.lang() === "en" ? "zh" : "en"); });

  /* ---------- tab ---------- */
  function bindTabs(seg) {
    seg.addEventListener("click", function (e) {
      var b = e.target.closest("button");
      if (!b || !seg.contains(b) || !b.getAttribute("data-panel")) return;
      seg.querySelectorAll("button").forEach(function (x) { x.classList.toggle("on", x === b); });
      var scope = seg.closest(".card") || document;
      scope.querySelectorAll("[data-panel-body]").forEach(function (p) {
        p.classList.toggle("hidden", p.id !== b.getAttribute("data-panel"));
      });
      refresh();
    });
  }
  document.querySelectorAll(".seg[data-tabs]").forEach(bindTabs);

  /* ---------- 计数与空状态 ---------- */
  function setCount(id, n, zhTpl) {
    var el = document.getElementById(id);
    if (!el) return;
    var zh = zhTpl.replace("{n}", String(n));
    el.setAttribute("data-zh", zh);
    el.textContent = t(zh);
  }
  function setEmpty(key, shown) {
    var el = document.querySelector('[data-filter-empty="' + key + '"]');
    if (el) el.classList.toggle("hidden", shown > 0);
  }

  /* ---------- 筛选 ---------- */
  function evKind(card) {
    if (card.classList.contains("legacy")) return "legacy";
    var v = card.querySelector(".verdict");
    if (!v) return "unreviewed";
    if (v.classList.contains("confirmed")) return "confirmed";
    if (v.classList.contains("suspected")) return "suspected";
    if (v.classList.contains("rejected")) return "rejected";
    return "unreviewed";
  }
  var FILTERS = {
    "run-kind": {
      sel: ".run-table tbody tr",
      kind: function (tr) { return tr.getAttribute("data-kind") || (tr.classList.contains("legacy-row") ? "legacy" : "single"); },
      after: function (shown, total) {
        var el = document.getElementById("runs-count");
        if (el) {
          var zh = "显示 {a}–{b} 条，共 {n} 条".replace("{a}", shown ? "1" : "0").replace("{b}", String(shown)).replace("{n}", String(total));
          el.setAttribute("data-zh", zh);
          el.textContent = t(zh);
        }
        setEmpty("run-kind", shown);
      }
    },
    "ev-kind": {
      sel: ".ev-card", kind: evKind,
      after: function (shown) { setCount("events-count", shown, "{n} 条事件"); setEmpty("ev-kind", shown); }
    },
    "rp-kind": {
      sel: ".run-table tbody tr, [data-rp-feat]",
      kind: function (el) { return el.getAttribute("data-kind") || "agent"; },
      after: function (shown) { setCount("reports-count", shown, "{n} 份报告"); setEmpty("rp-kind", shown); }
    }
  };
  function applyFilter(seg, val) {
    seg.querySelectorAll("button").forEach(function (x) { x.classList.toggle("on", (x.getAttribute("data-val") || "all") === val); });
    var key = seg.getAttribute("data-filter");
    if (key === "sr-mode") {
      var input = document.querySelector(".filter-bar .filter-search");
      var ph = { text: "描述你要找的画面，例如：白色面包车倒车时剐蹭", image: "上传截图匹配相似片段（示例态）", video: "上传片段检索相似事件场景（示例态）" }[val];
      var hint = document.getElementById("sr-hint");
      var hints = {
        text: "文本模态：词法 + 视觉 RRF 融合；命中给片段级时间窗。",
        image: "图像模态：查询图与帧同一嵌入空间；余弦是相似度，不是概率。",
        video: "视频模态：抽帧入库后跨模态检索；相邻片段合并、过短补到 1s。"
      };
      if (input && ph) { input.setAttribute("data-ph-zh", ph); input.setAttribute("placeholder", t(ph)); }
      if (hint) { var hz = hints[val] || hints.text; hint.setAttribute("data-zh", hz); hint.textContent = t(hz); }
      refresh();
      return;
    }
    if (key === "vs-src") {
      var up = val === "upload";
      var multiOn = !document.getElementById("vs-multi").classList.contains("hidden");
      document.getElementById("vs-upload").classList.toggle("hidden", !up);
      document.getElementById("vs-single").classList.toggle("hidden", up || multiOn);
      document.getElementById("vs-add").classList.toggle("hidden", up || multiOn);
      document.getElementById("vs-multi").classList.toggle("hidden", up || !multiOn);
      return;
    }
    var cfg = FILTERS[key];
    if (!cfg) return;
    var rows = document.querySelectorAll(cfg.sel);
    var shown = 0;
    rows.forEach(function (r) {
      var ok = val === "all" || cfg.kind(r) === val;
      r.classList.toggle("hidden", !ok);
      if (ok) shown++;
    });
    if (cfg.after) cfg.after(shown, rows.length);
    refresh();
  }
  document.querySelectorAll(".seg[data-filter]").forEach(function (seg) {
    seg.addEventListener("click", function (e) {
      var b = e.target.closest("button");
      if (!b || !seg.contains(b)) return;
      applyFilter(seg, b.getAttribute("data-val") || "all");
    });
  });

  /* ---------- 发起页：effort 三档 → EffortProfile 预览 ---------- */
  var EFFORT = {
    medium: {
      hint: "快速轻度取证：聚焦主波峰，适合简短提问与初筛",
      budget: "32 调用 · 24 轮 · 8m 墙钟",
      sampling: "L0 雷达 0.5–1fps · 单窗 24s · 并发 2 窗",
      gate: "短片细看 ≥50% · 拦截早退 ≤1 次"
    },
    high: {
      hint: "默认深度取证：全片雷达 + 高密细看 + 局部放大核实",
      budget: "64 调用 · 48 轮 · 16m 墙钟",
      sampling: "L0 雷达 1–2fps · 单窗 32s · 并发 4 窗",
      gate: "短片细看 ≥85% · 拦截早退 ≤3 次"
    },
    max: {
      hint: "极致全量勘查：更密抽帧、全波峰核查与多轮深度验证，耗时更长",
      budget: "128 调用 · 96 轮 · 50m 墙钟",
      sampling: "L0 雷达 2fps · 单窗 45s · 并发 4 窗 + 分块子调查",
      gate: "短片细看 ≥95% · 拦截早退 ≤5 次"
    }
  };
  function applyEffort(level) {
    var segs = document.querySelectorAll("[data-effort-seg]");
    if (!segs.length) return;
    segs.forEach(function (seg) {
      seg.querySelectorAll("button").forEach(function (x) { x.classList.toggle("on", x.getAttribute("data-effort") === level); });
    });
    var p = EFFORT[level] || EFFORT.high;
    var set = function (id, zh) { var el = document.getElementById(id); if (el) { el.setAttribute("data-zh", zh); el.textContent = t(zh); } };
    document.querySelectorAll(".effort-hint").forEach(function (el) { el.setAttribute("data-zh", p.hint); el.textContent = t(p.hint); });
    set("pv-effort", "effort = " + level);
    set("pv-budget", p.budget);
    set("pv-sampling", p.sampling);
    set("pv-gate", p.gate);
    refresh();
  }
  document.querySelectorAll("[data-effort-seg]").forEach(function (seg) {
    seg.addEventListener("click", function (e) {
      var b = e.target.closest("button");
      if (b && b.getAttribute("data-effort")) applyEffort(b.getAttribute("data-effort"));
    });
  });

  /* ---------- 主控台：首屏 ↔ 对话态 ---------- */
  var wInput = document.getElementById("w-input");
  var pendingTarget = "single";
  function showState(name) {
    ["state-welcome", "state-chat-single", "state-chat-multi"].forEach(function (id) {
      var el = document.getElementById(id);
      if (el) el.classList.toggle("hidden", id !== name);
    });
    window.scrollTo({ top: 0, behavior: "auto" });
  }
  document.querySelectorAll(".suggest-row, .ex-chips .sr-ex").forEach(function (ch) {
    ch.addEventListener("click", function () {
      pendingTarget = ch.getAttribute("data-target") || "single";
      if (wInput) {
        wInput.value = (I && I.lang() === "en") ? (ch.getAttribute("data-q-en") || ch.getAttribute("data-q")) : ch.getAttribute("data-q");
        wInput.focus();
      }
    });
  });
  document.querySelectorAll(".cap-chip").forEach(function (ch) {
    ch.addEventListener("click", function () {
      if (!wInput) return;
      wInput.value = (I && I.lang() === "en") ? (ch.getAttribute("data-q-en") || ch.getAttribute("data-q")) : ch.getAttribute("data-q");
      wInput.focus();
    });
  });
  function sendWelcome() {
    var q = wInput && wInput.value.trim();
    if (pendingTarget === "multi") {
      var um = document.getElementById("u-text-multi");
      if (um && q) um.textContent = q;
      showState("state-chat-multi");
    } else {
      var us = document.getElementById("u-text-single");
      if (us && q) us.textContent = q;
      showState("state-chat-single");
    }
  }
  var wSend = document.getElementById("w-send");
  if (wSend) wSend.addEventListener("click", sendWelcome);
  if (wInput) wInput.addEventListener("keydown", function (e) {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); sendWelcome(); }
  });
  document.querySelectorAll(".new-chat").forEach(function (b) {
    b.addEventListener("click", function () { pendingTarget = "single"; if (wInput) wInput.value = ""; showState("state-welcome"); });
  });
  document.querySelectorAll(".fu-chip").forEach(function (ch) {
    ch.addEventListener("click", function () {
      var sec = ch.closest("section");
      var ta = sec && sec.querySelector(".chat-input");
      if (ta) {
        ta.value = (I && I.lang() === "en") ? (ch.getAttribute("data-q-en") || ch.getAttribute("data-q")) : ch.getAttribute("data-q");
        ta.focus();
      }
    });
  });
  document.querySelectorAll("#state-chat-single .send-btn, #state-chat-multi .send-btn").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var sec = btn.closest("section");
      var ta = sec.querySelector(".chat-input");
      var q = ta && ta.value.trim();
      if (!q) return;
      var flow = sec.querySelector(".chat-flow-inner");
      var msg = document.createElement("div");
      msg.className = "msg-user";
      msg.innerHTML = '<div class="bubble"><div class="text"></div></div>';
      msg.querySelector(".text").textContent = q;
      var ack = document.createElement("div");
      ack.className = "notice dashed";
      var az = "已受理 · 运行记录落库 · 工作台实时可读（示例态）";
      ack.setAttribute("data-zh", az);
      ack.textContent = t(az);
      flow.appendChild(msg);
      flow.appendChild(ack);
      ta.value = "";
      refresh();
      msg.scrollIntoView({ behavior: reduce ? "auto" : "smooth", block: "end" });
    });
  });

  /* ---------- 发起页：多视频工作集 ---------- */
  function setMulti(on) {
    var single = document.getElementById("vs-single");
    var multi = document.getElementById("vs-multi");
    var add = document.getElementById("vs-add");
    var up = document.getElementById("vs-upload");
    if (!single || !multi) return;
    var uploadOn = up && !up.classList.contains("hidden");
    single.classList.toggle("hidden", on || uploadOn);
    multi.classList.toggle("hidden", !on || uploadOn);
    if (add) add.classList.toggle("hidden", on || uploadOn);
    var ws = document.getElementById("pv-ws");
    if (ws) { var wz = on ? "3 路视频 · 3 工作集 · 一本覆盖账" : "1 路视频 · 单工作集"; ws.setAttribute("data-zh", wz); ws.textContent = t(wz); }
    refresh();
  }
  var vsAdd = document.getElementById("vs-add");
  if (vsAdd) vsAdd.addEventListener("click", function () { setMulti(true); });

  /* ---------- URL 预设态（QA / 深链） ---------- */
  var q = new URLSearchParams(location.search);
  if (q.get("still") === "1") document.documentElement.setAttribute("data-motion", "off");
  var instant = q.get("still") === "1";
  if (q.get("lang") === "en" && I && I.lang() !== "en") I.setLang("en", instant);
  if (q.get("lang") === "zh" && I && I.lang() !== "zh") I.setLang("zh", instant);
  if (q.get("effort")) applyEffort(q.get("effort"));
  if (q.get("multi") === "1") setMulti(true);
  if (q.get("filter")) {
    var seg = document.querySelector(".seg[data-filter]");
    if (seg) applyFilter(seg, q.get("filter"));
  }
  if (q.get("state") === "single") showState("state-chat-single");
  if (q.get("state") === "multi") showState("state-chat-multi");
  if (q.get("tab")) {
    var btn = document.querySelector('.seg[data-tabs] button[data-panel="' + q.get("tab") + '"]');
    if (btn) btn.click();
  }
})();