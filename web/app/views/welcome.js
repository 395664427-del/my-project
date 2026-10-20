/* ============================================================================
   S2 欢迎首页（空对话态）· 原型 prototypes/welcome.html
   - 吉祥物问候、分类 tab、推荐能力、推荐提问、大输入框（视频附件 + 场景包 + 模式）
   - 发送后：建会话 → 建任务 → 跳转对话主控台（S3），由 agent 在对话里推进
   - 未连平台后端（dev/demo）时**不假装能提交**：发送按钮禁用并说明原因
   ========================================================================== */
import { t, LANG, registerDict } from "../i18n.js";
import { Store, listPacks, uploadVideo, createConversation, postMessage, canWrite } from "../api.js?v=20261020j";
import { icon, esc, notice } from "../ui.js";

registerDict({
  zh: {
    "welcome.hero": "九问百目，看清每一帧",
    "welcome.sub": "上传视频巡检异常事件，或直接提问；证据链自动留痕。",
    "welcome.cat.security": "巡检安防",
    "welcome.cat.transit": "交通场站",
    "welcome.cat.fire": "消防通道",
    "welcome.cat.perimeter": "周界防范",
    "welcome.cap.find": "上传视频找异常",
    "welcome.cap.crowd": "人流密度分析",
    "welcome.cap.wrongway": "逆行检测",
    "welcome.cap.block": "通道占用",
    "welcome.cap.perimeter": "周界越界扫描",
    "welcome.cap.search": "事件检索",
    "welcome.ph": "描述要检查的视频，可拖入视频，或直接提问…",
    "welcome.pack": "场景包",
    "welcome.pack.auto": "自动推荐",
    "welcome.mode.scan": "扫描分析（零 token）",
    "welcome.mode.analyze": "全流程分析（调用模型）",
    "welcome.mode.title": "扫描分析先跑免费信号；全流程分析会调用你配置的模型并产生费用",
    "welcome.upload": "上传视频",
    "welcome.mic": "语音输入",
    "welcome.mic.off": "语音输入尚未接入（不在本版本承诺内）",
    "welcome.suggest.title": "可以这样问",
    "welcome.q1": "检查这段视频有没有车辆碰撞或刮蹭",
    "welcome.q2": "统计通道的人流密度并标出拥堵时段",
    "welcome.q3": "找出逆行或异常停车的片段",
    "welcome.disclaimer": "内容由 AI 生成，关键事件请结合人工复核",
    "welcome.offline": "当前未连接平台后端（{mode}），可以浏览界面，但发送不会创建任务。",
    "welcome.onlyVideo": "当前引擎只处理视频文件；图片输入尚未接入。",
    "welcome.needText": "请先写一句要检查什么，再发送。",
    "welcome.uploading": "上传中 {pct}%",
    "welcome.uploadFailed": "上传失败",
    "welcome.sendFailed": "发送失败",
    "welcome.attach": "已选择视频",
    "welcome.start": "开始",
    "welcome.pack.only": "当前内置：{name} v{version}",
    "welcome.signedAs": "已登录：{user} · {tenant}",
  },
  en: {
    "welcome.hero": "Panoptes, see every frame",
    "welcome.sub": "Upload a video for anomaly inspection, or just ask; the evidence chain is recorded automatically.",
    "welcome.cat.security": "Security patrol",
    "welcome.cat.transit": "Transit station",
    "welcome.cat.fire": "Fire lane",
    "welcome.cat.perimeter": "Perimeter",
    "welcome.cap.find": "Find anomalies in video",
    "welcome.cap.crowd": "Crowd density",
    "welcome.cap.wrongway": "Wrong-way detection",
    "welcome.cap.block": "Lane blockage",
    "welcome.cap.perimeter": "Perimeter breach scan",
    "welcome.cap.search": "Event search",
    "welcome.ph": "Describe the video to check, drag in a video, or just ask…",
    "welcome.pack": "Pack",
    "welcome.pack.auto": "auto-recommended",
    "welcome.mode.scan": "Scan (zero token)",
    "welcome.mode.analyze": "Full analysis (model calls)",
    "welcome.mode.title": "Scan runs free signals first; full analysis calls your configured model and incurs cost",
    "welcome.upload": "Upload video",
    "welcome.mic": "Voice input",
    "welcome.mic.off": "Voice input is not integrated in this version",
    "welcome.suggest.title": "Try asking",
    "welcome.q1": "Check this video for vehicle collisions or scratches",
    "welcome.q2": "Measure crowd density in the passage and mark peak periods",
    "welcome.q3": "Find wrong-way driving or abnormal stops",
    "welcome.disclaimer": "AI-generated; critical events require human review",
    "welcome.offline": "The platform backend is not connected ({mode}). You can browse, but sending will not create a task.",
    "welcome.onlyVideo": "The current engine only accepts video; image input is not integrated yet.",
    "welcome.needText": "Describe what to check before sending.",
    "welcome.uploading": "Uploading {pct}%",
    "welcome.uploadFailed": "Upload failed",
    "welcome.sendFailed": "Send failed",
    "welcome.attach": "Video selected",
    "welcome.start": "Start",
    "welcome.pack.only": "Built-in: {name} v{version}",
    "welcome.signedAs": "Signed in: {user} · {tenant}",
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
  { key: "welcome.cap.search", fill: "welcome.q2" },
];

export async function view(ctx) {
  ctx.setTitle(t("brand.name"), t("brand.slogan"));
  const mode = Store.mode;
  const live = canWrite();

  let packs = [];
  try { packs = await listPacks(); } catch { /* 无包时下面如实说明 */ }
  const pack = packs?.[0] || null;
  const packName = pack ? (LANG === "en" ? pack.name_en : pack.name_zh) : t("welcome.pack.auto");

  let cat = "security";
  let attach = null;
  // 默认走全流程分析；只有当前账号还没有“已配置且通过多模态测试”的模型时才回落扫描
  let analyze = !!ctx.session?.capabilities?.can_submit_analyze;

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
        <button class="pack-chip" id="packChip" title="${esc(t("welcome.mode.title"))}">
          ${icon("pack", { size: 13 })}${esc(t("welcome.pack"))}：${esc(pack ? `${packName} v${pack.version}` : t("welcome.pack.auto"))}
        </button>
        <button class="pack-chip" id="modeChip" title="${esc(t("welcome.mode.title"))}">
          ${icon("gauge", { size: 13 })}<span id="modeText">${esc(t(analyze ? "welcome.mode.analyze" : "welcome.mode.scan"))}</span>
        </button>
        <button class="icon-btn" id="micBtn" title="${esc(t("welcome.mic.off"))}" aria-disabled="true">${icon("mic", { size: 16 })}</button>
        <button class="send-btn round" id="sendBtn" title="${esc(t("common.send"))}">${icon("send", { size: 17 })}</button>
      </div>
      <div class="upload-progress" id="up" style="display:none;"><i style="width:0%"></i></div>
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
    if (!attach) { chips.style.display = "none"; chips.innerHTML = ""; return; }
    chips.style.display = "flex";
    const size = attach.size ? `${(attach.size / 1024 / 1024).toFixed(1)} MB` : "";
    chips.innerHTML = `<span class="chip">${icon("video", { size: 13 })}${esc(attach.name)}
      <span class="hint">${esc(size)}</span><span class="x" id="dropAttach">×</span></span>`;
    ctx.main.querySelector("#dropAttach").onclick = () => { attach = null; renderAttach(); };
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

  const modeChip = ctx.main.querySelector("#modeChip");
  modeChip.onclick = () => {
    analyze = !analyze;
    ctx.main.querySelector("#modeText").textContent = t(analyze ? "welcome.mode.analyze" : "welcome.mode.scan");
  };

  const send = ctx.main.querySelector("#sendBtn");
  const sendHtml = send.innerHTML;
  const setBusy = (on) => {
    send.disabled = on;
    // 纯文本首句现在会调用模型（闲聊/平台问答），给一个可见的思考态，
    // 否则用户会以为按钮没反应；上传附件时进度条仍在下方单独显示。
    send.innerHTML = on ? `<span class="typing"><i></i><i></i><i></i></span>` : sendHtml;
    ctx.main.querySelector("#pickVideo").disabled = on;
    up.style.display = on && attach ? "block" : "none";
  };

  async function doSend() {
    const text = ta.value.trim();
    if (!text) { ta.focus(); ctx.notice(esc(t("welcome.needText")), "warn"); return; }
    if (!live) { ctx.notice(esc(t("welcome.offline", { mode })), "warn"); return; }
    setBusy(true);
    try {
      let videoId = "";
      if (attach) {
        const v = await uploadVideo(attach, {
          onProgress: (pct) => {
            up.style.display = "block";
            upBar.style.width = pct + "%";
            up.title = t("welcome.uploading", { pct });
          },
        });
        videoId = v.id;
      }
      const created = await createConversation("");
      const convId = created.conversation.id;
      await postMessage(convId, {
        text,
        video_id: videoId,
        mode: analyze ? "analyze" : "scan",
        pack: pack?.id || "traffic",
      });
      location.href = `chat.html?id=${encodeURIComponent(convId)}`;
    } catch (err) {
      setBusy(false);
      up.style.display = "none";
      ctx.notice(`${esc(err && err.message ? err.message : String(err))}
        ${err && err.requestId ? `<span class="mono"> · ${esc(err.requestId)}</span>` : ""}`, "bad");
    }
  }
  send.onclick = doSend;
  ta.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); doSend(); }
  });
}
