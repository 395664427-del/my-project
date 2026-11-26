/* 三页共享的演示运行记录：只保存原型状态，不调用模型或外部处置系统。 */
(function () {
  "use strict";

  const KEY = "duty.prototype.run.A-1042";
  const LEGACY_REVIEW_KEY = "duty.prototype.review.A-1042";
  const STATES = new Set(["plan", "live", "answer", "revised"]);
  const CORRECTION_STATES = new Set(["none", "pending", "running"]);
  const DEFAULT_PROMPT = "画面左侧的白色 MPV 第一次出现是几分几秒？它之后有没有和黄色外卖摩托车发生接触碰撞？";
  const DEFAULT_RUN = {
    runId: "A-1042",
    state: "answer",
    prompt: DEFAULT_PROMPT,
    answerVersion: "v1",
    correction: { status: "none", text: "" },
    review: null,
    updatedAt: null
  };
  const RUN = {
    id: "A-1042",
    durationSec: 372,
    fineStart: 90,
    fineEnd: 110,
    indexEnd: 260,
    elapsedSec: 32.4,
    fastCalls: 4,
    strongCalls: 3,
    inputTokens: "34.2K",
    outputTokens: "7.1K",
    cost: "¥1.28"
  };
  let memoryRun = null;

  const clone = (value) => JSON.parse(JSON.stringify(value));

  function normalize(raw) {
    const source = raw && typeof raw === "object" ? raw : {};
    const correction = source.correction && typeof source.correction === "object" ? source.correction : {};
    return {
      ...clone(DEFAULT_RUN),
      ...source,
      runId: RUN.id,
      state: STATES.has(source.state) ? source.state : DEFAULT_RUN.state,
      prompt: typeof source.prompt === "string" && source.prompt.trim() ? source.prompt : DEFAULT_PROMPT,
      answerVersion: "v1",
      correction: {
        status: CORRECTION_STATES.has(correction.status) ? correction.status : "none",
        text: typeof correction.text === "string" ? correction.text : ""
      },
      review: source.review && typeof source.review === "object" ? source.review : null
    };
  }

  function get() {
    let stored = null;
    try {
      stored = JSON.parse(localStorage.getItem(KEY) || "null");
    } catch (_) {
      stored = memoryRun;
    }
    const run = normalize(stored || memoryRun || DEFAULT_RUN);
    if (!run.review) {
      try {
        const legacyReview = JSON.parse(localStorage.getItem(LEGACY_REVIEW_KEY) || "null");
        if (legacyReview) run.review = legacyReview;
      } catch (_) { /* 无存储权限时使用内存状态。 */ }
    }
    memoryRun = clone(run);
    return run;
  }

  function save(raw) {
    const run = normalize({ ...raw, updatedAt: new Date().toISOString() });
    memoryRun = clone(run);
    try {
      localStorage.setItem(KEY, JSON.stringify(run));
      if (run.review) localStorage.setItem(LEGACY_REVIEW_KEY, JSON.stringify(run.review));
      else localStorage.removeItem(LEGACY_REVIEW_KEY);
    } catch (_) { /* 无存储权限时仍保留当前标签页状态。 */ }
    window.dispatchEvent(new CustomEvent("duty:run-change", { detail: clone(run) }));
    return run;
  }

  function update(patch) {
    return save({ ...get(), ...patch });
  }

  function setState(state) {
    if (!STATES.has(state)) return get();
    return update({ state });
  }

  function setPrompt(prompt) {
    return update({ prompt: String(prompt || "").trim() || DEFAULT_PROMPT });
  }

  function startNew(prompt) {
    return save({
      ...clone(DEFAULT_RUN),
      state: "plan",
      prompt: String(prompt || "").trim() || DEFAULT_PROMPT
    });
  }

  function setCorrection(status, text = "") {
    if (!CORRECTION_STATES.has(status)) return get();
    const current = get();
    return update({
      correction: {
        status,
        text: String(text || current.correction.text || "").trim()
      }
    });
  }

  function recordReview(note) {
    const review = {
      decision: "handover",
      reviewedAt: new Date().toISOString(),
      note: String(note || "").trim()
    };
    return update({ review });
  }

  function reset() {
    try {
      localStorage.removeItem(KEY);
      localStorage.removeItem(LEGACY_REVIEW_KEY);
    } catch (_) { /* no-op */ }
    memoryRun = null;
    return save(DEFAULT_RUN);
  }

  function getCoverage(run) {
    if (run.state === "plan") return { fine: 0, index: 0, unseen: RUN.durationSec };
    if (run.state === "live") return { fine: 0, index: RUN.indexEnd, unseen: RUN.durationSec - RUN.indexEnd };
    return { fine: RUN.fineEnd - RUN.fineStart, index: RUN.indexEnd, unseen: RUN.durationSec - RUN.indexEnd };
  }

  function getView(raw) {
    const run = raw ? normalize(raw) : get();
    const correctionStatus = run.correction.status;
    const reviewed = Boolean(run.review);
    const hasV1 = run.state === "answer" || run.state === "revised" || correctionStatus !== "none";
    let label = "回答 v1 · 待人工复核";
    let tone = "warn";
    let reportLabel = "回答 v1 · 待人工复核";

    if (run.state === "plan") {
      label = "计划待确认 · 尚未取证";
      tone = "info";
      reportLabel = "报告未生成";
    } else if (run.state === "live") {
      label = correctionStatus === "running" ? "v2 重新取证中 · v1 仅作历史记录" : "取证中 · 尚未形成回答";
      tone = "agent";
      reportLabel = correctionStatus === "running" ? "v1 历史报告 · v2 未完成" : "报告未生成";
    } else if (run.state === "revised") {
      label = "反馈已记录 · v1 暂停发布";
      tone = "warn";
      reportLabel = "v1 历史报告 · 等待 v2 取证";
    } else if (correctionStatus !== "none") {
      label = "回答 v1 · v2 尚未完成";
      tone = "warn";
      reportLabel = "v1 历史报告 · v2 未完成";
    } else if (reviewed) {
      label = "回答 v1 · 人工已复核 · 待交接";
      tone = "ok";
      reportLabel = "回答 v1 · 人工已复核 · 待交接";
    }

    return {
      ...run,
      reviewed,
      hasV1,
      correctionStatus,
      label,
      tone,
      reportLabel,
      canReview: run.state === "answer" && correctionStatus === "none",
      coverage: getCoverage(run)
    };
  }

  function subscribe(callback) {
    const localHandler = (event) => callback(getView(event.detail));
    const storageHandler = (event) => {
      if (event.key === KEY || event.key === LEGACY_REVIEW_KEY) callback(getView());
    };
    window.addEventListener("duty:run-change", localHandler);
    window.addEventListener("storage", storageHandler);
    return () => {
      window.removeEventListener("duty:run-change", localHandler);
      window.removeEventListener("storage", storageHandler);
    };
  }

  window.DutyRun = {
    KEY,
    LEGACY_REVIEW_KEY,
    RUN,
    get,
    getView,
    getCoverage,
    setState,
    setPrompt,
    startNew,
    setCorrection,
    recordReview,
    reset,
    subscribe
  };
})();
