/* ============================================================================
   S2 欢迎首页（空对话态）· 原型 prototypes/welcome.html
   - 吉祥物问候、分类 tab、推荐能力、推荐提问、大输入框（视频附件 + 场景包 + 模式）
   - 发送后：交给统一 Agent（/api/agent/chat）→ 跳转对话主控台（S3）
   - 不能再直接建任务：否则“有多少行人”会被当成默认事件检测，绕过意图/计划/证据链
   - 未连平台后端（dev/demo）时**不假装能提交**：发送按钮禁用并说明原因
   ========================================================================== */
import { t, LANG, registerDict } from "../i18n.js?v=20261028a";
import { Store, listPacks, listModelProfiles, uploadVideo, agentChat, canWrite } from "../api.js?v=20261118d";
import { icon, esc, notice } from "../ui.js";
import { mountComposerVideoChip } from "../video-poster.js?v=20261118f";

registerDict({
  zh: {
    "welcome.hero": "九问百目，看清每一帧",
    "welcome.sub": "上传视频巡检异常事件，或直接提问；证据链自动留痕。",
    "welcome.cat.security": "巡检安防",
    "welcome.cat.transit": "交通场站",
    "welcome.cat.fire": "消防通道",
    "welcome.cat.perimeter": "周界防范",
    "welcome.cap.find": "上传视频找异常",
    "welcome.cap.crowd": "画面人数观察（抽样帧）",
    "welcome.cap.wrongway": "逆行检测",
    "welcome.cap.block": "通道占用",
    "welcome.cap.perimeter": "周界越界扫描",
    "welcome.ph": "描述要检查的视频，可拖入视频，或直接提问…",
    "welcome.mode.auto": "自动判档",
    "welcome.mode.analysis": "视频分析",
    "welcome.mode.deep": "深度推理",
    "welcome.mode.title": "点击切换：自动判档（默认）/ 视频分析 / 深度推理",
    "welcome.mode.analysisTitle": "视频分析：单轮抽帧或事件管线，不自动升级深推理",
    "welcome.mode.deepTitle": "深度推理：多轮取证，较慢；不替代事件分析/报告",
    "welcome.pack": "场景包",
    "welcome.pack.auto": "自动推荐",
    "welcome.pack.title": "场景包决定事件类型、阈值与提示词",
    "welcome.model": "模型",
    "welcome.model.default": "默认模型",
    "welcome.model.title": "选择本次对话使用的模型档案；只有已验证多模态的档案会出现在这里",
    "welcome.model.none": "没有已验证多模态的模型档案；将使用服务端默认，画面观察可能降级。",
    "welcome.model.system": "系统",
    "welcome.upload": "上传视频",
    "welcome.mic": "语音输入",
    "welcome.mic.off": "语音输入尚未接入（不在本版本承诺内）",
    "welcome.suggest.title": "可以这样问",
    "welcome.q1": "检查这段视频有没有车辆碰撞或刮蹭",
    "welcome.q2": "看一下画面里有多少行人",
    "welcome.q3": "找出逆行或异常停车的片段",
    "welcome.disclaimer": "内容由 AI 生成，关键事件请结合人工复核",
    "welcome.offline": "当前未连接平台后端（{mode}），可以浏览界面，但发送不会创建任务。",
    "welcome.onlyVideo": "当前引擎只处理视频文件；图片输入尚未接入。",
    "welcome.needText": "请先写一句要检查什么，再发送。",
    "welcome.uploading": "上传中 {pct}%",
    "welcome.uploadFailed": "上传失败",
    "welcome.sendFailed": "发送失败",
    "welcome.attach": "已选择视频",
    "welcome.video.play": "点击预览视频",
    "welcome.start": "开始",
    "welcome.pack.only": "当前内置：{name} v{version}",
    "welcome.signedAs": "已登录：{user} · {tenant}",
    "welcome.status.uploading": "正在上传视频（{pct}%），完成后自动进入实时分析…",
    "welcome.status.dispatching": "正在调度 Agent 分析引擎，即将跳转查看实时推理过程…",
    "welcome.status.redirecting": "已创建分析任务，正在进入实时进度视图…",
  },
  en: {
    "welcome.hero": "Panoptes, see every frame",
    "welcome.sub": "Upload a video for anomaly inspection, or just ask; the evidence chain is recorded automatically.",
    "welcome.cat.security": "Security patrol",
    "welcome.cat.transit": "Transit station",
    "welcome.cat.fire": "Fire lane",
    "welcome.cat.perimeter": "Perimeter",
    "welcome.cap.find": "Find anomalies in video",
    "welcome.cap.crowd": "Pedestrian count (sampled frames)",
    "welcome.cap.wrongway": "Wrong-way detection",
    "welcome.cap.block": "Lane blockage",
    "welcome.cap.perimeter": "Perimeter breach scan",
    "welcome.ph": "Describe the video to check, drag in a video, or just ask…",
    "welcome.mode.auto": "Auto",
    "welcome.mode.analysis": "Video analysis",
    "welcome.mode.deep": "Deep reasoning",
    "welcome.mode.title": "Click to switch: auto (default) / video analysis / deep reasoning",
    "welcome.mode.analysisTitle": "Video analysis: single observation pass or the event pipeline; no automatic deep reasoning",
    "welcome.mode.deepTitle": "Deep reasoning: multi-round evidence, slower; not a substitute for event analysis/reports",
    "welcome.pack": "Pack",
    "welcome.pack.auto": "auto-recommended",
    "welcome.pack.title": "The pack defines event types, thresholds and prompts",
    "welcome.model": "Model",
    "welcome.model.default": "Default model",
    "welcome.model.title": "Choose the model profile for this conversation; only profiles with a passing multimodal test are listed",
    "welcome.model.none": "No model profile has passed the multimodal test; the server default is used and frame observation may degrade.",
    "welcome.model.system": "System",
    "welcome.upload": "Upload video",
    "welcome.mic": "Voice input",
    "welcome.mic.off": "Voice input is not integrated in this version",
    "welcome.suggest.title": "Try asking",
    "welcome.q1": "Check this video for vehicle collisions or scratches",
    "welcome.q2": "Look at how many pedestrians are visible in the frame",
    "welcome.q3": "Find wrong-way driving or abnormal stops",
    "welcome.disclaimer": "AI-generated; critical events require human review",
    "welcome.offline": "The platform backend is not connected ({mode}). You can browse, but sending will not create a task.",
    "welcome.onlyVideo": "The current engine only accepts video; image input is not integrated yet.",
    "welcome.needText": "Describe what to check before sending.",
    "welcome.uploading": "Uploading {pct}%",
    "welcome.uploadFailed": "Upload failed",
    "welcome.sendFailed": "Send failed",
    "welcome.attach": "Video selected",
    "welcome.video.play": "Preview video",
    "welcome.start": "Start",
    "welcome.pack.only": "Built-in: {name} v{version}",
    "welcome.signedAs": "Signed in: {user} · {tenant}",
    "welcome.status.uploading": "Uploading video ({pct}%), then opening live analysis…",
    "welcome.status.dispatching": "Dispatching agent investigation; opening live thinking view…",
    "welcome.status.redirecting": "Task accepted, entering live conversation view…",
  },
});

const CATS = [
  { id: "security", key: "welcome.cat.security", prompts: ["welcome.q3", "welcome.q1", "welcome.q2"] },
  { id: "transit", key: "welcome.cat.transit", prompts: ["welcome.q2", "welcome.q3", "welcome.q1"] },
  { id: "fire", key: "welcome.cat.fire", prompts: ["welcome.q2", "welcome.q1", "welcome.q3"] },
  { id: "perimeter", key: "welcome.cat.perimeter", prompts: ["welcome.q3", "welcome.q1", "welcome.q2"] },
];

const CAPS = [
  { key: "welcome.cap.find", fill: "welcome.q1" },
  { key: "welcome.cap.crowd", fill: "welcome.q2" },
  { key: "welcome.cap.wrongway", fill: "welcome.q3" },
  { key: "welcome.cap.block", fill: "welcome.q1" },
  { key: "welcome.cap.perimeter", fill: "welcome.q3" },
];

export async function view(ctx) {
  ctx.setTitle(t("nav.chatHome"), t("brand.slogan"));
  const mode = Store.mode;
  const live = canWrite();

  let packs = [];
  try { packs = await listPacks(); } catch { /* 无包时下面如实说明 */ }
  const pack = packs?.[0] || null;
  const packName = pack ? (LANG === "en" ? pack.name_en : pack.name_zh) : t("welcome.pack.auto");

  let cat = "security";
  let attach = null;
  // 首页单按钮切换：默认视频分析，点击一次进入深度推理，再点回视频分析。
  // 默认 auto：让 Agent 按提示词与视频状态判档（首页只保留这一个开关）
  let reasoningMode = "auto";
  let profileId = localStorage.getItem("panoptes.modelProfile") || "";
  let profiles = [];

  ctx.main.innerHTML = `
  <div class="welcome-wrap">
    <div class="welcome-hero">
      <div class="mascot"><img src="${esc(ctx.mascot)}" alt="${esc(t("shell.mascotAlt"))}"></div>
      <div>
        <h1>${esc(t("welcome.hero"))}</h1>
        <p>${esc(t("welcome.sub"))}</p>
      </div>
    </div>
    <div class="cat-tabs" id="cats">
      ${CATS.map((c) => `<button class="cat-tab ${c.id === cat ? "on" : ""}" data-cat="${c.id}">${esc(t(c.key))}</button>`).join("")}
    </div>
    <div class="cap-pills" id="caps">
      ${CAPS.map((c) => `<button class="cap-pill" data-fill="${c.fill}">${icon("sparkle", { size: 13 })}${esc(t(c.key))}</button>`).join("")}
    </div>

    <div class="big-composer" id="drop">
      <textarea id="welcomeText" rows="1" placeholder="${esc(t("welcome.ph"))}"></textarea>
      <div id="attachChips" class="composer-chips" style="display:none;"></div>
      <div class="row">
        <button class="icon-btn" id="pickVideo" title="${esc(t("welcome.upload"))}">${icon("plus", { size: 17 })}</button>
        <input type="file" id="fileInput" accept="video/*" class="sr-only">
        <div style="flex:1;"></div>
        <button class="pack-chip" id="modeChip" type="button" aria-pressed="false"
          title="${esc(t("welcome.mode.title"))}">
          ${icon("eye", { size: 13 })}<span id="modeText">${esc(t("welcome.mode.analysis"))}</span>
        </button>
        <button class="pack-chip" id="packChip" title="${esc(t("welcome.pack.title"))}">
          ${icon("pack", { size: 13 })}${esc(t("welcome.pack"))}：${esc(pack ? `${packName} v${pack.version}` : t("welcome.pack.auto"))}
        </button>
        <label class="pack-chip" title="${esc(t("welcome.model.title"))}">
          ${icon("cpu", { size: 13 })}
          <select id="modelSelect" class="model-select" disabled aria-label="${esc(t("welcome.model.title"))}">
            <option value="">${esc(t("welcome.model.default"))}</option>
          </select>
        </label>
        <button class="icon-btn" id="micBtn" title="${esc(t("welcome.mic.off"))}" aria-disabled="true">${icon("mic", { size: 16 })}</button>
        <button class="send-btn round" id="sendBtn" title="${esc(t("common.send"))}">${icon("send", { size: 17 })}</button>
      </div>
      <div class="upload-progress" id="up" style="display:none;"><i style="width:0%"></i></div>
      <div class="welcome-live-status" id="welcomeStatus" hidden>
        <span class="typing"><i></i><i></i><i></i></span>
        <span id="welcomeStatusText"></span>
      </div>
    </div>

    <div class="suggest-list" id="suggests"></div>
    <div class="welcome-foot">
      ${esc(t("welcome.disclaimer"))}
      ${!live ? `<div class="hint" style="margin-top:8px;">${esc(t("welcome.offline", { mode: mode }))}</div>` : ""}
    </div>
  </div>`;

  const ta = ctx.main.querySelector("#welcomeText");
  const suggests = ctx.main.querySelector("#suggests");
  const chips = ctx.main.querySelector("#attachChips");
  const up = ctx.main.querySelector("#up");
  const upBar = up.querySelector("i");
  const fileInput = ctx.main.querySelector("#fileInput");
  const modeChip = ctx.main.querySelector("#modeChip");

  const MODE_CYCLE = ["auto", "analysis", "deep"];
  function renderMode() {
    const deep = reasoningMode === "deep";
    modeChip.innerHTML = `${icon(deep ? "sparkle" : reasoningMode === "auto" ? "cpu" : "eye", { size: 13 })}
      <span id="modeText">${esc(t(`welcome.mode.${reasoningMode}`))}</span>`;
    modeChip.style.background = deep || reasoningMode === "auto" ? "rgba(10,89,247,.10)" : "";
    modeChip.style.color = deep || reasoningMode === "auto" ? "var(--brand)" : "";
    modeChip.title = t(reasoningMode === "auto" ? "welcome.mode.title"
      : reasoningMode === "deep" ? "welcome.mode.deepTitle" : "welcome.mode.analysisTitle");
    modeChip.setAttribute("aria-pressed", deep ? "true" : "false");
  }
  modeChip.onclick = () => {
    reasoningMode = MODE_CYCLE[(MODE_CYCLE.indexOf(reasoningMode) + 1) % MODE_CYCLE.length];
    renderMode();
  };
  renderMode();

  function renderSuggests() {
    const c = CATS.find((x) => x.id === cat) || CATS[0];
    suggests.innerHTML = c.prompts.map((k) =>
      `<button class="suggest-item" data-fill="${k}"><span>${esc(t(k))}</span>${icon("arrowUpRight", { size: 15, cls: "go" })}</button>`
    ).join("");
  }
  renderSuggests();

  ctx.main.querySelector("#cats").addEventListener("click", (e) => {
    const b = e.target.closest("[data-cat]");
    if (!b) return;
    cat = b.dataset.cat;
    ctx.main.querySelectorAll("#cats .cat-tab").forEach((x) => x.classList.toggle("on", x.dataset.cat === cat));
    renderSuggests();
  });
  ctx.main.addEventListener("click", (e) => {
    const b = e.target.closest("[data-fill]");
    if (b) {
      ta.value = t(b.dataset.fill);
      ta.focus();
    }
  });

  function autosize() {
    ta.style.height = "auto";
    ta.style.height = Math.min(180, ta.scrollHeight) + "px";
  }
  ta.addEventListener("input", autosize);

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
      },
    });
  }

  function pickFile(file) {
    if (!file) return;
    if (!/^video\//.test(file.type) && !/\.(mp4|mov|mkv|avi|webm|m4v)$/i.test(file.name)) {
      ctx.notice(esc(t("welcome.onlyVideo")), "warn");
      return;
    }
    attach = file;
    renderAttach();
  }
  ctx.main.querySelector("#pickVideo").onclick = () => fileInput.click();
  fileInput.onchange = () => pickFile(fileInput.files?.[0]);
  const drop = ctx.main.querySelector("#drop");
  ["dragover", "dragenter"].forEach((ev) => drop.addEventListener(ev, (e) => {
    e.preventDefault(); drop.style.borderColor = "rgba(10,89,247,.45)";
  }));
  ["dragleave", "drop"].forEach((ev) => drop.addEventListener(ev, (e) => {
    e.preventDefault(); drop.style.borderColor = "";
  }));
  drop.addEventListener("drop", (e) => pickFile(e.dataTransfer?.files?.[0]));
  ctx.main.querySelector("#micBtn").onclick = () => ctx.notice(esc(t("welcome.mic.off")), "warn");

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
    renderModelOptions();  // dev/demo：没有真实模型档案，保持默认并禁用选择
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
    // 纯文本首句现在会调用模型（闲聊/平台问答），给一个可见的思考态，
    // 否则用户会以为按钮没反应；上传附件时进度条仍在下方单独显示。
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
        mode: reasoningMode,
        respond_async: Boolean(videoId),
        model_profile_id: profileId || undefined,
        context: pack ? { pack: pack.id } : {},
      }, { asyncDeep: reasoningMode === "deep", asyncVideo: Boolean(videoId) });
      const convId = res.conversation?.id || res.messages?.[0]?.conversation_id || "";
      if (!convId) throw new Error("agent returned no conversation");
      setStatus(t("welcome.status.redirecting"));
      location.href = `chat.html?id=${encodeURIComponent(convId)}&mode=${encodeURIComponent(reasoningMode)}`;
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
}
