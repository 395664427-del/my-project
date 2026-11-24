/* ============================================================================
   S2 主控台欢迎页（纯 Agent 视频调查入口）
   - 极简聚焦布局：品牌标识 + 核心复合输入框（视频附件 / 拖拽上传 / 三档投入度 / 模型档案）
   - 发送后交由统一 Agent（/api/agent/chat）202 异步受理并进入实时取证对话页（chat.html）
   - 未连平台后端（dev/demo）时诚实提示，不假装可提交
   ========================================================================== */
import { t, registerDict } from "../i18n.js?v=20261028a";
import { Store, listModelProfiles, uploadVideo, agentChat, canWrite } from "../api.js?v=20261119b";
import { icon, esc } from "../ui.js";
import { mountComposerVideoChip } from "../video-poster.js?v=20261118f";

registerDict({
  zh: {
    "welcome.hero": "Video Arts，看清每一帧",
    "welcome.sub": "上传视频并描述调查目标，Agent 自主多尺度取证并沉淀可回溯证据链。",
    "welcome.ph": "描述需要排查或统计的目标，可随时拖入视频文件，或直接提问…",
    "welcome.effort.label": "勘查投入度",
    "welcome.effort.medium": "Medium · 快速",
    "welcome.effort.high": "High · 深度",
    "welcome.effort.max": "Max · 极致",
    "welcome.effort.mediumTitle": "快速轻度取证：聚焦主波峰，适合简短提问与初筛",
    "welcome.effort.highTitle": "默认深度取证：全片雷达 + 高密细看 + 局部放大核实",
    "welcome.effort.maxTitle": "极致全量勘查：更密抽帧、全波峰核查与多轮深度验证（耗时更长）",
    "welcome.model": "模型",
    "welcome.model.default": "默认模型",
    "welcome.model.title": "选择本次对话使用的模型档案；只有已验证多模态的档案会出现在这里",
    "welcome.model.none": "没有已验证多模态的模型档案；将使用服务端默认，画面观察可能降级。",
    "welcome.model.system": "系统",
    "welcome.upload": "上传视频",
    "welcome.uploadShort": "添加视频",
    "welcome.dropTitle": "松开以附加视频",
    "welcome.dropSub": "支持任意常见视频格式（MP4/MKV/WebM/AVI/MPEG-PS 等），能否解析由服务端判定",
    "welcome.shortcutHint": "支持拖入视频 · Enter 发送 · Shift+Enter 换行",
    "welcome.disclaimer": "内容由 AI 生成，关键事件请结合证据帧人工复核",
    "pet.state.idle": "待机中",
    "pet.state.watch": "专注看视频",
    "pet.state.work": "工作中",
    "pet.state.slack": "摸鱼中",
    "pet.state.tilt": "好奇中",
    "pet.state.cheer": "为你鼓劲",
    "pet.state.wave": "打招呼",
    "welcome.offline": "当前未连接平台后端（{mode}），可以浏览界面，但发送不会创建任务。",
    "welcome.onlyVideo": "当前引擎只处理视频文件；图片输入尚未接入。",
    "welcome.needText": "请先写一句要检查什么，再发送。",
    "welcome.uploading": "上传中 {pct}%",
    "welcome.uploadFailed": "上传失败",
    "welcome.sendFailed": "发送失败",
    "welcome.attach": "已选择视频",
    "welcome.video.play": "点击预览视频",
    "welcome.status.uploading": "正在上传视频（{pct}%），完成后自动进入实时分析…",
    "welcome.status.dispatching": "正在调度 Agent 分析引擎，即将跳转查看实时推理过程…",
    "welcome.status.redirecting": "已创建分析任务，正在进入实时进度视图…",
  },
  en: {
    "welcome.hero": "Video Arts, see every frame",
    "welcome.sub": "Upload a video and describe your investigation goal — multi-scale evidence, traced to every frame.",
    "welcome.ph": "Describe what to inspect, verify, or quantify — drop a video anywhere or ask directly…",
    "welcome.effort.label": "Investigation effort",
    "welcome.effort.medium": "Medium · Fast",
    "welcome.effort.high": "High · Thorough",
    "welcome.effort.max": "Max · Exhaustive",
    "welcome.effort.mediumTitle": "Fast lightweight pass: focuses on primary peaks for quick triage",
    "welcome.effort.highTitle": "Default thorough pass: full-clip radar + dense inspection + ROI zoom",
    "welcome.effort.maxTitle": "Exhaustive deep pass: denser sampling, all-peak verification and deeper review (longer)",
    "welcome.model": "Model",
    "welcome.model.default": "Default model",
    "welcome.model.title": "Choose the model profile for this conversation; only profiles with a passing multimodal test are listed",
    "welcome.model.none": "No model profile has passed the multimodal test; the server default is used and frame observation may degrade.",
    "welcome.model.system": "System",
    "welcome.upload": "Upload video",
    "welcome.uploadShort": "Attach video",
    "welcome.dropTitle": "Drop video to attach",
    "welcome.dropSub": "Any common video format (MP4/MKV/WebM/AVI/MPEG-PS…); the server decides decodability",
    "welcome.shortcutHint": "Drop a video anywhere · Enter to send · Shift+Enter for new line",
    "welcome.disclaimer": "AI-generated; verify critical findings against frame evidence",
    "pet.state.idle": "Standby",
    "pet.state.watch": "Watching video",
    "pet.state.work": "Working",
    "pet.state.slack": "Slacking off",
    "pet.state.tilt": "Curious",
    "pet.state.cheer": "Cheering you on",
    "pet.state.wave": "Saying hi",
    "welcome.offline": "The platform backend is not connected ({mode}). You can browse, but sending will not create a task.",
    "welcome.onlyVideo": "The current engine only accepts video; image input is not integrated yet.",
    "welcome.needText": "Describe what to check before sending.",
    "welcome.uploading": "Uploading {pct}%",
    "welcome.uploadFailed": "Upload failed",
    "welcome.sendFailed": "Send failed",
    "welcome.attach": "Video selected",
    "welcome.video.play": "Preview video",
    "welcome.status.uploading": "Uploading video ({pct}%), then opening live analysis…",
    "welcome.status.dispatching": "Dispatching agent investigation; opening live thinking view…",
    "welcome.status.redirecting": "Task accepted, entering live conversation view…",
  },
});

export async function view(ctx) {
  ctx.setTitle(t("nav.chatHome"), "");
  const mode = Store.mode;
  const live = canWrite();

  let attach = null;
  // 049：纯 Agent Harness 入口——仅保留三档勘查投入度（默认 High）与模型选择。
  const EFFORTS = ["medium", "high", "max"];
  const savedEffort = String(localStorage.getItem("panoptes.effort") || "").toLowerCase();
  let effortLevel = EFFORTS.includes(savedEffort) ? savedEffort : "high";
  let profileId = localStorage.getItem("panoptes.modelProfile") || "";
  let profiles = [];

  ctx.main.innerHTML = `
  <div class="welcome-stage" id="welcomeStage">
    <div class="welcome-drop-overlay" id="dropOverlay" aria-hidden="true">
      <div class="welcome-drop-box">
        ${icon("upload", { size: 26 })}
        <div class="t">${esc(t("welcome.dropTitle"))}</div>
        <div class="s">${esc(t("welcome.dropSub"))}</div>
      </div>
    </div>
    <div class="welcome-wrap">
      <div class="welcome-hero">
        <div class="hero-robot"><img src="${esc(ctx.robot || ctx.mascot)}" alt="${esc(t("shell.mascotAlt"))}"><span class="pet-state" id="petState" data-state="idle"></span></div>
        <div class="welcome-hero-copy">
          <h1>${esc(t("welcome.hero"))}</h1>
          <p>${esc(t("welcome.sub"))}</p>
        </div>
      </div>

      <div class="big-composer" id="drop">
        <div id="attachChips" class="composer-chips" style="display:none;"></div>
        <textarea id="welcomeText" rows="2" placeholder="${esc(t("welcome.ph"))}"></textarea>
        <div class="composer-toolbar">
          <button type="button" class="attach-btn" id="pickVideo" title="${esc(t("welcome.upload"))}">
            ${icon("upload", { size: 15 })}<span>${esc(t("welcome.uploadShort"))}</span>
          </button>
          <input type="file" id="fileInput" accept="video/*,.mp4,.m4v,.mov,.mkv,.webm,.avi,.flv,.wmv,.asf,.mpg,.mpeg,.m2v,.ts,.m2ts,.mts,.3gp,.3g2,.ogv,.rm,.rmvb,.vob,.f4v,.divx" class="sr-only">
          <div class="seg" id="effortSeg" role="group" aria-label="${esc(t("welcome.effort.label"))}">
            <button type="button" data-effort="medium" title="${esc(t("welcome.effort.mediumTitle"))}">${esc(t("welcome.effort.medium"))}</button>
            <button type="button" data-effort="high" class="on" title="${esc(t("welcome.effort.highTitle"))}">${esc(t("welcome.effort.high"))}</button>
            <button type="button" data-effort="max" title="${esc(t("welcome.effort.maxTitle"))}">${esc(t("welcome.effort.max"))}</button>
          </div>
          <div class="spacer"></div>
          <label class="pack-chip" title="${esc(t("welcome.model.title"))}">
            ${icon("cpu", { size: 13 })}
            <select id="modelSelect" class="model-select" disabled aria-label="${esc(t("welcome.model.title"))}">
              <option value="">${esc(t("welcome.model.default"))}</option>
            </select>
          </label>
          <button type="button" class="send-btn round" id="sendBtn" title="${esc(t("common.send"))}">${icon("arrowUp", { size: 17 })}</button>
        </div>
        <div class="upload-progress" id="up" style="display:none;"><i style="width:0%"></i></div>
        <div class="welcome-live-status" id="welcomeStatus" hidden>
          <span class="typing"><i></i><i></i><i></i></span>
          <span id="welcomeStatusText"></span>
        </div>
      </div>

      <div class="welcome-meta-row">
        <span class="welcome-effort-note" id="welcomeEffortNote">${esc(t("welcome.effort.highTitle"))}</span>
        <span class="welcome-shortcut">${esc(t("welcome.shortcutHint"))}</span>
      </div>

      <div class="welcome-foot">
        ${esc(t("welcome.disclaimer"))}
        ${!live ? `<div class="hint" style="margin-top:8px;">${esc(t("welcome.offline", { mode }))}</div>` : ""}
      </div>
    </div>
  </div>`;

  const stage = ctx.main.querySelector("#welcomeStage");
  const ta = ctx.main.querySelector("#welcomeText");
  const chips = ctx.main.querySelector("#attachChips");
  const up = ctx.main.querySelector("#up");
  const upBar = up.querySelector("i");
  const fileInput = ctx.main.querySelector("#fileInput");
  const effortSeg = ctx.main.querySelector("#effortSeg");
  const effortNote = ctx.main.querySelector("#welcomeEffortNote");

  // 主视觉机器人：多状态机（待机 / 看视频 / 工作 / 摸鱼 / 好奇 / 鼓劲 + 眨眼微动作），
  // 状态标签实时显示在机器人下方；减弱动态时只停在待机帧。
  const heroImg = ctx.main.querySelector(".hero-robot img");
  const statePill = ctx.main.querySelector("#petState");
  const petFrames = ctx.pet;
  if (heroImg && petFrames) {
    const reducedMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    Object.values(petFrames).forEach((src) => { const pre = new Image(); pre.src = src; });

    const STATES = {
      idle:  { labelKey: "pet.state.idle",  weight: 24 },
      watch: { labelKey: "pet.state.watch", weight: 24 },
      work:  { labelKey: "pet.state.work",  weight: 22 },
      slack: { labelKey: "pet.state.slack", weight: 14 },
      tilt:  { labelKey: "pet.state.tilt", weight: 8 },
      cheer: { labelKey: "pet.state.cheer", weight: 8 },
    };
    let current = "idle";
    let macroTimer = null;
    let blinkTimer = null;

    const render = (name) => {
      heroImg.src = petFrames[name];
      if (statePill) {
        const key = STATES[name] ? STATES[name].labelKey : "pet.state.wave";
        statePill.textContent = t(key);
        statePill.dataset.state = name;
      }
    };
    const pickMacro = () => {
      const entries = Object.entries(STATES);
      const total = entries.reduce((sum, [, v]) => sum + v.weight, 0);
      let r = Math.random() * total;
      for (const [name, v] of entries) { r -= v.weight; if (r <= 0) return name; }
      return "idle";
    };

    const scheduleBlink = () => {
      if (reducedMotion) return;
      blinkTimer = setTimeout(() => {
        const prev = current;
        heroImg.src = petFrames.blink;
        blinkTimer = setTimeout(() => {
          heroImg.src = petFrames[prev];
          scheduleBlink();
        }, 150);
      }, 2600 + Math.random() * 2200);
    };

    const runMacro = () => {
      current = pickMacro();
      render(current);
      macroTimer = setTimeout(runMacro, 3000 + Math.random() * 3000);
    };

    // 预留：真实任务/会话状态可通过此入口强制切换（如运行中 → work/watch）。
    ctx.setPetState = (name) => {
      if (!petFrames[name]) return;
      current = name;
      render(name);
    };

    if (reducedMotion) {
      render("idle");
    } else {
      heroImg.src = petFrames.wave;
      if (statePill) { statePill.textContent = t("pet.state.wave"); statePill.dataset.state = "wave"; }
      setTimeout(() => { runMacro(); scheduleBlink(); }, 1200);
    }

    const robotCol = ctx.main.querySelector(".hero-robot");
    robotCol?.addEventListener("mouseenter", () => {
      if (reducedMotion) return;
      heroImg.src = petFrames.wave;
      if (statePill) { statePill.textContent = t("pet.state.wave"); statePill.dataset.state = "wave"; }
    });
    robotCol?.addEventListener("mouseleave", () => {
      if (reducedMotion) return;
      render(current);
    });
  }

  function setEffort(next, { persist = false } = {}) {
    const lvl = EFFORTS.includes(next) ? next : "high";
    effortLevel = lvl;
    if (persist) localStorage.setItem("panoptes.effort", lvl);
    effortSeg.querySelectorAll("button[data-effort]").forEach((btn) => {
      const on = btn.dataset.effort === lvl;
      btn.classList.toggle("on", on);
      btn.setAttribute("aria-pressed", on ? "true" : "false");
    });
    if (effortNote) {
      effortNote.textContent = t(`welcome.effort.${lvl}Title`);
    }
  }
  effortSeg.addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-effort]");
    if (btn) setEffort(btn.dataset.effort, { persist: true });
  });
  setEffort(effortLevel);

  function autosize() {
    ta.style.height = "auto";
    ta.style.height = Math.min(220, Math.max(54, ta.scrollHeight)) + "px";
  }
  ta.addEventListener("input", () => {
    autosize();
    ctx.setPetState?.(ta.value.trim() ? "work" : "idle");
  });

  function renderAttach() {
    const size = attach && attach.size ? `${(attach.size / 1024 / 1024).toFixed(1)} MB` : "";
    mountComposerVideoChip(chips, attach, {
      metaText: size,
      playTitle: t("welcome.video.play"),
      removeTitle: t("common.delete") || "Remove",
      closeLabel: t("common.close") || "Close",
      videoIconHtml: icon("video", { size: 18 }),
      playIconHtml: icon("play", { size: 11 }),
      closeIconHtml: icon("x", { size: 16 }),
      esc,
      onRemove: () => {
        attach = null;
        if (fileInput) fileInput.value = "";
        renderAttach();
        ctx.setPetState?.(ta.value.trim() ? "work" : "idle");
      },
    });
  }

  function pickFile(file) {
    if (!file) return;
    // 056 US1：任意视频容器受理——能否解码由服务端验证，不再前端扩展名白名单。
    if (/^image\//.test(file.type)) {
      ctx.notice(esc(t("welcome.onlyVideo")), "warn");
      return;
    }
    attach = file;
    renderAttach();
    ctx.setPetState?.("watch");
    ta.focus();
  }
  ctx.main.querySelector("#pickVideo").onclick = () => fileInput.click();
  fileInput.onchange = () => pickFile(fileInput.files?.[0]);

  let dragDepth = 0;
  stage.addEventListener("dragenter", (e) => {
    e.preventDefault();
    dragDepth += 1;
    stage.classList.add("is-dragging");
  });
  stage.addEventListener("dragover", (e) => {
    e.preventDefault();
  });
  stage.addEventListener("dragleave", (e) => {
    e.preventDefault();
    dragDepth = Math.max(0, dragDepth - 1);
    if (dragDepth === 0) stage.classList.remove("is-dragging");
  });
  stage.addEventListener("drop", (e) => {
    e.preventDefault();
    dragDepth = 0;
    stage.classList.remove("is-dragging");
    pickFile(e.dataTransfer?.files?.[0]);
  });

  const modelSelect = ctx.main.querySelector("#modelSelect");
  function renderModelOptions() {
    if (!profiles.length) {
      modelSelect.innerHTML = `<option value="">${esc(t("welcome.model.default"))}</option>`;
      modelSelect.disabled = true;
      modelSelect.title = t("welcome.model.none");
      return;
    }
    modelSelect.innerHTML = `<option value="">${esc(t("welcome.model.default"))}</option>` +
      profiles.map((p) => `<option value="${esc(p.id)}" ${p.id === profileId ? "selected" : ""}>
        ${esc(p.name || p.label || p.preset || p.id)}</option>`).join("");
    modelSelect.disabled = false;
  }
  if (Store.mode === "api") {
    listModelProfiles().then((d) => {
      profiles = ((d && d.profiles) || []).filter((p) => p.vision_ok);
      const system = d && d.system_profile;
      if (system && system.id && system.vision_ok && !profiles.some((p) => p.id === system.id)) {
        profiles = [...profiles, {
          ...system,
          name: `${t("welcome.model.system")} · ${system.name || system.label || system.preset || system.id}`,
        }];
      }
      if (profileId && !profiles.some((p) => p.id === profileId)) {
        profileId = "";
        localStorage.removeItem("panoptes.modelProfile");
      }
      renderModelOptions();
    }).catch(() => { profiles = []; renderModelOptions(); });
  } else {
    renderModelOptions(); // dev/demo：没有真实模型档案，保持默认并禁用选择
  }
  modelSelect.onchange = () => {
    profileId = modelSelect.value;
    if (profileId) localStorage.setItem("panoptes.modelProfile", profileId);
    else localStorage.removeItem("panoptes.modelProfile");
  };

  const send = ctx.main.querySelector("#sendBtn");
  const sendHtml = send.innerHTML;
  const statusBox = ctx.main.querySelector("#welcomeStatus");
  const statusText = ctx.main.querySelector("#welcomeStatusText");
  const setStatus = (msg) => {
    if (!statusBox || !statusText) return;
    if (!msg) { statusBox.hidden = true; statusText.textContent = ""; return; }
    statusText.textContent = msg;
    statusBox.hidden = false;
  };
  const setBusy = (on) => {
    send.disabled = on;
    send.innerHTML = on ? `<span class="typing"><i></i><i></i><i></i></span>` : sendHtml;
    ctx.main.querySelector("#pickVideo").disabled = on;
    up.style.display = on && attach ? "block" : "none";
    if (!on) setStatus("");
  };

  async function doSend() {
    const text = ta.value.trim();
    if (!text) { ta.focus(); ctx.notice(esc(t("welcome.needText")), "warn"); return; }
    if (!live) { ctx.notice(esc(t("welcome.offline", { mode })), "warn"); return; }
    setBusy(true);
    try {
      let videoId = "";
      if (attach) {
        setStatus(t("welcome.status.uploading", { pct: 0 }));
        const v = await uploadVideo(attach, {
          onProgress: (pct) => {
            up.style.display = "block";
            upBar.style.width = pct + "%";
            up.title = t("welcome.uploading", { pct });
            setStatus(t("welcome.status.uploading", { pct }));
          },
        });
        videoId = v.id;
      }
      setStatus(t("welcome.status.dispatching"));
      // 统一入口：带视频首条消息立即 202 异步受理并跳入对话页展示实时取证进度。
      const res = await agentChat({
        text,
        video_ids: videoId ? [videoId] : [],
        mode: "auto",
        effort: effortLevel,
        respond_async: Boolean(videoId),
        model_profile_id: profileId || undefined,
        context: {},
      }, { asyncVideo: Boolean(videoId) });
      const convId = res.conversation?.id || res.messages?.[0]?.conversation_id || "";
      if (!convId) throw new Error("agent returned no conversation");
      setStatus(t("welcome.status.redirecting"));
      location.href = `chat.html?id=${encodeURIComponent(convId)}&effort=${encodeURIComponent(effortLevel)}`;
    } catch (err) {
      setBusy(false);
      up.style.display = "none";
      const where = err && err.path ? `（${err.path}）` : "";
      ctx.notice(`${esc(t("welcome.sendFailed"))}：${esc(err && err.message ? err.message : String(err))}${where}
        ${err && err.requestId ? `<span class="mono"> · ${esc(err.requestId)}</span>` : ""}`, "bad");
    }
  }
  send.onclick = doSend;
  ta.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); doSend(); }
  });
  ta.focus();
}
