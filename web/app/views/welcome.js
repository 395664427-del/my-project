/* ============================================================================
   S2 主控台欢迎页（纯 Agent 视频调查入口）
   - 极简聚焦布局：品牌标识 + 核心复合输入框（视频附件 / 拖拽上传 / 三档投入度 / 模型档案）
   - 062 扩展（2026-11-26）：多视频附件 ≤16 路，与聊天页同语义（超出显式声明、逐路上传、失败重试不重传）
   - 发送后交由统一 Agent（/api/agent/chat）202 异步受理并进入实时取证对话页（chat.html）
   - 未连平台后端（dev/demo）时诚实提示，不假装可提交
   ========================================================================== */
import { t, registerDict } from "../i18n.js?v=20261028a";
import { Store, uploadVideo, agentChat, canWrite } from "../api.js?v=20261125a";
import { mountModelPicker, readPick } from "../model-picker.js?v=20261125b";
import { icon, esc } from "../ui.js";
import { mountComposerVideoChip } from "../video-poster.js?v=20261118f";
import { createPetLoop, petGreetingKey, petAffinity, petTitleKey } from "../shell.js?v=20261124h";

// 062 扩展（2026-11-26）：首页与聊天页同口径——单轮最多 16 路视频附件。
const MAX_ATTACH_VIDEOS = 16;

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
    "welcome.dropSub": "支持任意常见视频格式（MP4/MKV/WebM/AVI/MPEG-PS 等）· 可一次拖入多路（最多 16 路），能否解析由服务端判定",
    "welcome.shortcutHint": "支持一次拖入多路视频 · Enter 发送 · Shift+Enter 换行",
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
    "welcome.attachCount": "{n} 路视频",
    "welcome.attachLimit": "最多附加 {max} 路视频，其余 {n} 个已忽略",
    "welcome.uploadingMulti": "上传中 {i}/{n} · {pct}%",
    "welcome.uploadResume": "检测到未完成的上传，从已传分片续传：{name}",
    "welcome.uploadFailedFile": "「{name}」上传失败：{reason}",
    "welcome.video.play": "点击预览视频",
    "welcome.status.uploading": "正在上传视频（{pct}%），完成后自动进入实时分析…",
    "welcome.status.uploadingMulti": "正在上传视频（{i}/{n} · {pct}%），完成后自动进入实时分析…",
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
    "welcome.dropSub": "Any common video format (MP4/MKV/WebM/AVI/MPEG-PS…) · drop multiple videos at once (up to 16); the server decides decodability",
    "welcome.shortcutHint": "Drop multiple videos anywhere · Enter to send · Shift+Enter for new line",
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
    "welcome.attachCount": "{n} videos",
    "welcome.attachLimit": "At most {max} videos can be attached; {n} extra file(s) ignored",
    "welcome.uploadingMulti": "Uploading {i}/{n} · {pct}%",
    "welcome.uploadResume": "Resuming an unfinished upload from received chunks: {name}",
    "welcome.uploadFailedFile": "Upload failed for \"{name}\": {reason}",
    "welcome.video.play": "Preview video",
    "welcome.status.uploading": "Uploading video ({pct}%), then opening live analysis…",
    "welcome.status.uploadingMulti": "Uploading videos ({i}/{n} · {pct}%), then opening live analysis…",
    "welcome.status.dispatching": "Dispatching agent investigation; opening live thinking view…",
    "welcome.status.redirecting": "Task accepted, entering live conversation view…",
  },
});

export async function view(ctx) {
  ctx.setTitle(t("nav.chatHome"), "");
  const mode = Store.mode;
  const live = canWrite();

  // 062 扩展：附件由单 File 改为数组（≤MAX_ATTACH_VIDEOS=16 路）；N=1 时与旧单附件流程同构。
  let attachFiles = [];
  // 已上传成功的 File→video id 缓存：部分失败后重试不重复上传（与聊天页同语义）。
  const uploadedFileIds = new Map();
  // 049：纯 Agent Harness 入口——仅保留三档勘查投入度（默认 High）与模型选择。
  const EFFORTS = ["medium", "high", "max"];
  const savedEffort = String(localStorage.getItem("panoptes.effort") || "").toLowerCase();
  let effortLevel = EFFORTS.includes(savedEffort) ? savedEffort : "high";
  let modelPick = readPick();
  let profileId = (modelPick && modelPick.profile_id) || "";
  let modelId = (modelPick && modelPick.model) || "";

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
        <div class="hero-robot"><img src="${esc(ctx.robot || ctx.mascot)}" alt="${esc(t("pet.name"))}"><span class="pet-name">${esc(t("pet.name"))}</span><span class="pet-title" id="petTitle"></span><span class="pet-state" id="petState" data-state="idle"></span></div>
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
          <input type="file" id="fileInput" accept="video/*,.mp4,.m4v,.mov,.mkv,.webm,.avi,.flv,.wmv,.asf,.mpg,.mpeg,.m2v,.ts,.m2ts,.mts,.3gp,.3g2,.ogv,.rm,.rmvb,.vob,.f4v,.divx" multiple class="sr-only">
          <div class="seg" id="effortSeg" role="group" aria-label="${esc(t("welcome.effort.label"))}">
            <button type="button" data-effort="medium" title="${esc(t("welcome.effort.mediumTitle"))}">${esc(t("welcome.effort.medium"))}</button>
            <button type="button" data-effort="high" class="on" title="${esc(t("welcome.effort.highTitle"))}">${esc(t("welcome.effort.high"))}</button>
            <button type="button" data-effort="max" title="${esc(t("welcome.effort.maxTitle"))}">${esc(t("welcome.effort.max"))}</button>
          </div>
          <div class="spacer"></div>
          <div class="pack-chip model-picker" id="modelPicker" title="${esc(t("mp.title"))}"></div>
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
    const petLoop = createPetLoop(heroImg, petFrames);
    const titleEl = ctx.main.querySelector("#petTitle");
    if (titleEl) titleEl.textContent = t(petTitleKey(petAffinity()));

    const render = (name) => {
      current = name;
      petLoop.start(name);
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

    const runMacro = () => {
      current = pickMacro();
      render(current);
      macroTimer = setTimeout(runMacro, 3000 + Math.random() * 3000);
    };

    // 预留：真实任务/会话状态可通过此入口强制切换（如运行中 → work/watch）。
    ctx.setPetState = (name) => {
      if (!petFrames[name]) return;
      render(name);
    };

    if (reducedMotion) {
      render("idle");
    } else {
      render("wave");
      if (statePill) { statePill.textContent = t(petGreetingKey()); statePill.dataset.state = "wave"; }
      setTimeout(() => { runMacro(); }, 2500);
    }

    const robotCol = ctx.main.querySelector(".hero-robot");
    robotCol?.addEventListener("mouseenter", () => {
      if (reducedMotion) return;
      petLoop.start("wave");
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
    chips.innerHTML = "";
    if (!attachFiles.length) {
      chips.style.display = "none";
      return;
    }
    chips.style.display = "flex";
    if (attachFiles.length > 1) {
      const count = document.createElement("span");
      count.className = "hint";
      count.style.alignSelf = "center";
      count.textContent = t("welcome.attachCount", { n: attachFiles.length });
      chips.appendChild(count);
    }
    attachFiles.forEach((file) => {
      // 每路一个独立宿主：mountComposerVideoChip 会整体重写宿主 innerHTML，
      // 多附件不能共用一个宿主（会互相覆盖）——与聊天页同实现。
      const wrap = document.createElement("div");
      chips.appendChild(wrap);
      const size = file.size ? `${(file.size / 1024 / 1024).toFixed(1)} MB` : "";
      mountComposerVideoChip(wrap, file, {
        metaText: size,
        playTitle: t("welcome.video.play"),
        removeTitle: t("common.delete") || "Remove",
        closeLabel: t("common.close") || "Close",
        videoIconHtml: icon("video", { size: 18 }),
        playIconHtml: icon("play", { size: 11 }),
        closeIconHtml: icon("x", { size: 16 }),
        esc,
        onRemove: () => {
          attachFiles = attachFiles.filter((f) => f !== file);
          uploadedFileIds.delete(file);
          if (fileInput) fileInput.value = "";
          renderAttach();
          ctx.setPetState?.(ta.value.trim() ? "work" : "idle");
        },
      });
      // chip 模板自带固定 id=dropAttach；多附件时避免重复 id（事件已绑定，摘掉 id 不影响行为）。
      wrap.querySelector("#dropAttach")?.removeAttribute("id");
    });
  }

  function pickFiles(files) {
    const list = Array.from(files || []);
    if (!list.length) return;
    let rejected = 0;
    let overflow = 0;
    for (const file of list) {
      // 056 US1：任意视频容器受理——能否解码由服务端验证，不再前端扩展名白名单。
      if (/^image\//.test(file.type)) {
        rejected += 1;
        continue;
      }
      // 去重按 name+size（同一文件重复选择/拖入不叠加）。
      if (attachFiles.some((f) => f.name === file.name && f.size === file.size)) continue;
      // 062 FR-008：超出上限显式声明「已忽略」，不静默丢弃（055 语义）。
      if (attachFiles.length >= MAX_ATTACH_VIDEOS) {
        overflow += 1;
        continue;
      }
      attachFiles.push(file);
    }
    if (rejected) ctx.notice(esc(t("welcome.onlyVideo")), "warn");
    if (overflow) {
      ctx.notice(esc(t("welcome.attachLimit", { max: MAX_ATTACH_VIDEOS, n: overflow })), "warn");
    }
    renderAttach();
    if (attachFiles.length) ctx.setPetState?.("watch");
    ta.focus();
  }
  ctx.main.querySelector("#pickVideo").onclick = () => fileInput.click();
  fileInput.onchange = () => {
    pickFiles(fileInput.files);
    // 重置 value：移除后重新选择同一文件也能触发 change。
    fileInput.value = "";
  };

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
    pickFiles(e.dataTransfer?.files);
  });

  // DSH 式具体模型选择：列表 = 各可用档案 × 网关实时 /models（服务端目录接口）。
  const modelPickerHost = ctx.main.querySelector("#modelPicker");
  if (Store.mode === "api") {
    mountModelPicker(modelPickerHost, {
      onChange: (p) => {
        modelPick = p;
        profileId = (p && p.profile_id) || "";
        modelId = (p && p.model) || "";
      },
    });
  } else {
    modelPickerHost.innerHTML = `<button type="button" class="mp-chip" disabled title="${esc(t("mp.none"))}">
      ${icon("cpu", { size: 12 })}<span class="mp-label">${esc(t("mp.default"))}</span>${icon("chevD", { size: 11 })}</button>`;
  }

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
    up.style.display = on && attachFiles.length ? "block" : "none";
    if (!on) setStatus("");
  };

  async function doSend() {
    const text = ta.value.trim();
    if (!text) { ta.focus(); ctx.notice(esc(t("welcome.needText")), "warn"); return; }
    if (!live) { ctx.notice(esc(t("welcome.offline", { mode })), "warn"); return; }
    setBusy(true);
    try {
      // 附件逐个上传（总进度 = 已完成文件 + 当前文件百分比）；任一路失败不清空附件，
      // 已成功的记入 uploadedFileIds，重试不重复上传（与聊天页同语义）。
      const batch = [...attachFiles];
      const videoIds = [];
      if (batch.length) {
        const total = batch.length;
        setStatus(total === 1
          ? t("welcome.status.uploading", { pct: 0 })
          : t("welcome.status.uploadingMulti", { i: 1, n: total, pct: 0 }));
        for (let i = 0; i < total; i += 1) {
          const file = batch[i];
          let id = uploadedFileIds.get(file);
          if (!id) {
            let v;
            try {
              v = await uploadVideo(file, {
                onResume: () => {
                  ctx.notice(esc(t("welcome.uploadResume", { name: file.name || "" })), "info");
                },
                onProgress: (pct) => {
                  const overall = Math.round(((i + pct / 100) / total) * 100);
                  up.style.display = "block";
                  upBar.style.width = overall + "%";
                  up.title = total === 1
                    ? t("welcome.uploading", { pct })
                    : t("welcome.uploadingMulti", { i: i + 1, n: total, pct });
                  setStatus(total === 1
                    ? t("welcome.status.uploading", { pct })
                    : t("welcome.status.uploadingMulti", { i: i + 1, n: total, pct }));
                },
              });
            } catch (err) {
              // 错误信息带上文件名，便于定位是哪一路失败。
              if (err && typeof err === "object") {
                err.message = t("welcome.uploadFailedFile", {
                  name: file.name || "",
                  reason: err.message || String(err),
                });
              }
              throw err;
            }
            id = v.id;
            uploadedFileIds.set(file, id);
          }
          videoIds.push(id);
        }
        upBar.style.width = "100%";
      }
      setStatus(t("welcome.status.dispatching"));
      // 统一入口：带视频首条消息立即 202 异步受理并跳入对话页展示实时取证进度。
      const res = await agentChat({
        text,
        video_ids: videoIds,
        mode: "auto",
        effort: effortLevel,
        respond_async: Boolean(videoIds.length),
        model_profile_id: profileId || undefined,
        model: modelId || undefined,
        context: {},
      }, { asyncVideo: Boolean(videoIds.length) });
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
