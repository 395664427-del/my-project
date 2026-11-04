/* ============================================================================
   全局指令窗格（design.md §13.1）
   业务视图（历史 / AR 工作台 / 报告 / 场景包 / 设置）右侧可折叠抽屉：
   - 默认收为窄把手，展开 380px，主视图不被挤占
   - 会话与上下文跟随：发指令时自动携带 {task_id, event_id, page}，用户不用重复 @
   - 与对话主控台共用同一套 Agent 入口/会话/消息/产出卡；不绕过意图与档位
   ========================================================================== */
import { t, LANG, registerDict } from "./i18n.js?v=20261028a";
import { Store, listConversations, createConversation, getConversation, agentChat } from "./api.js?v=20261028a";
import { icon, esc } from "./ui.js";
import { cardHtml, pickI18n } from "./cards.js?v=20261028a";

registerDict({
  zh: {
    "drawer.handle": "指令",
    "drawer.title": "全局指令",
    "drawer.sub": "上下文：{ctx}",
    "drawer.ctx.none": "当前页面",
    "drawer.ctx.task": "任务 {id}",
    "drawer.ctx.event": "事件 {id}",
    "drawer.ph": "在当前视图下指令；上下文会自动带上…",
    "drawer.send": "发送",
    "drawer.empty": "可以直接问：总结当前任务、导出证据包、登记处置结论。",
    "drawer.noBackend": "未连接平台后端（{mode}），指令不会发送。",
    "drawer.fail": "发送失败",
    "drawer.loadFail": "指令会话加载失败",
    "drawer.uploadHint": "需要上传视频请到对话主控台。",
    "drawer.planPending": "已生成待确认计划，确认前不会创建任务。",
    "drawer.openChat": "到对话页确认",
  },
  en: {
    "drawer.handle": "Ask",
    "drawer.title": "Global command",
    "drawer.sub": "Context: {ctx}",
    "drawer.ctx.none": "Current view",
    "drawer.ctx.task": "Task {id}",
    "drawer.ctx.event": "Event {id}",
    "drawer.ph": "Command this view; context is attached automatically…",
    "drawer.send": "Send",
    "drawer.empty": "Try: summarise this task, export the evidence bundle, or record a disposition.",
    "drawer.noBackend": "The platform backend is not connected ({mode}); commands are not sent.",
    "drawer.fail": "Send failed",
    "drawer.loadFail": "Failed to load the command conversation",
    "drawer.uploadHint": "Use the chat console to upload a video.",
    "drawer.planPending": "A plan is awaiting confirmation; no task runs before you confirm.",
    "drawer.openChat": "Confirm in chat",
  },
});

const KEY = "panoptes.drawerConv";

function contextLabel(context) {
  if (context.event_id) return t("drawer.ctx.event", { id: context.event_id });
  if (context.task_id) return t("drawer.ctx.task", { id: context.task_id });
  return t("drawer.ctx.none");
}

async function ensureConversation() {
  const saved = localStorage.getItem(KEY);
  const convs = await listConversations();
  if (saved && convs.some((c) => c.id === saved)) return saved;
  const created = await createConversation(t("drawer.title"));
  const id = created.conversation.id;
  localStorage.setItem(KEY, id);
  return id;
}

export function mountDrawer(ctx, { context = {} } = {}) {
  const handle = document.createElement("button");
  handle.className = "cmd-handle";
  handle.title = t("drawer.handle");
  handle.innerHTML = `${icon("chat", { size: 14 })}<span>${esc(t("drawer.handle"))}</span>`;

  const drawer = document.createElement("aside");
  drawer.className = "drawer";
  drawer.innerHTML = `
    <div class="hd">
      <div><div class="t">${esc(t("drawer.title"))}</div>
        <div class="ctx">${esc(t("drawer.sub", { ctx: contextLabel(context) }))}</div></div>
      <div class="spacer" style="flex:1;"></div>
      <button class="icon-btn" id="drawerClose" style="width:30px;height:30px;">${icon("x", { size: 15 })}</button>
    </div>
    <div class="flow" id="drawerFlow">
      <div class="empty-state" style="padding:24px 8px;"><p>${esc(t("drawer.empty"))}</p></div>
    </div>
    <div class="foot">
      <div class="composer-box">
        <textarea class="composer-input" id="drawerInput" rows="1" placeholder="${esc(t("drawer.ph"))}"></textarea>
        <div class="composer-row">
          <span class="hint" style="font-size:11px;">${esc(t("drawer.uploadHint"))}</span>
          <button class="send-btn round" id="drawerSend" style="width:34px;height:34px;">${icon("send", { size: 15 })}</button>
        </div>
      </div>
    </div>`;
  document.body.appendChild(handle);
  document.body.appendChild(drawer);

  const flow = drawer.querySelector("#drawerFlow");
  const input = drawer.querySelector("#drawerInput");
  let convId = "";
  let busy = false;

  const open = async (on) => {
    drawer.classList.toggle("on", on);
    if (on && !convId) await load();
  };
  handle.onclick = () => open(!drawer.classList.contains("on"));
  drawer.querySelector("#drawerClose").onclick = () => open(false);

  function render(messages) {
    if (!messages.length) {
      flow.innerHTML = `<div class="empty-state" style="padding:24px 8px;"><p>${esc(t("drawer.empty"))}</p></div>`;
      return;
    }
    flow.innerHTML = messages.map((m) => {
      if (m.role === "user") {
        return `<div class="msg-user"><div class="bubble plain">${esc(m.text)}</div></div>`;
      }
      const cards = (m.payload?.cards || []).map((c) => cardHtml(c)).join("");
      const text = pickI18n(m.payload, m.text);
      return `<div class="msg-agent"><div class="agent-avatar">${icon("eye", { size: 13 })}</div>
        <div class="agent-body">${text ? `<div class="agent-text">${esc(text)}</div>` : ""}${cards}</div></div>`;
    }).join("");
    flow.scrollTop = flow.scrollHeight;
  }

  async function load() {
    if (Store.mode !== "api") {
      flow.innerHTML = `<div class="empty-state"><p>${esc(t("drawer.noBackend", { mode: Store.mode }))}</p></div>`;
      return;
    }
    try {
      convId = await ensureConversation();
      const d = await getConversation(convId);
      render(d.messages || []);
    } catch (err) {
      flow.innerHTML = `<div class="empty-state"><p>${esc(t("drawer.loadFail"))}：${esc(err && err.message ? err.message : String(err))}</p></div>`;
    }
  }

  async function send() {
    const text = input.value.trim();
    if (!text || busy) return;
    if (Store.mode !== "api") { ctx.notice(esc(t("drawer.noBackend", { mode: Store.mode })), "warn"); return; }
    busy = true;
    try {
      if (!convId) convId = await ensureConversation();
      const res = await agentChat({ text, conversation_id: convId, context });
      const d = await getConversation(convId);
      render(d.messages || []);
      input.value = "";
      if (res.result?.requires_confirmation) {
        ctx.notice(`${esc(t("drawer.planPending"))}
          <a href="chat.html?id=${encodeURIComponent(convId)}">${esc(t("drawer.openChat"))}</a>`, "warn");
      }
    } catch (err) {
      ctx.notice(`${esc(t("drawer.fail"))}：${esc(err && err.message ? err.message : String(err))}`, "bad");
    } finally {
      busy = false;
    }
  }
  drawer.querySelector("#drawerSend").onclick = send;
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); }
  });
  return { open, load };
}
