/* ============================================================================
   S8 设置 · 原型 prototypes/settings.html
   - 语言与本地化（个人设置 → 租户默认 → 浏览器；写回账户）
   - 显示与动效（动效开关持久化；浅色主题如实说明）
   - 账号与租户（身份、角色、租户、配额；自助改资料未接入就直说）
   - 数据源模式（api / dev / demo 三模式如实说明，部署决定，成员不可切换）
   - 通知偏好：本版本未接入（原型留了入口，这里不画假开关）
   ========================================================================== */
import { t, LANG, setLang, registerDict } from "../i18n.js?v=20261028a";
import { Store, logout, updatePrefs } from "../api.js?v=20261118d";
import { esc } from "../ui.js";
import { motionPref, setMotionPref, petTaskPref, setPetTaskPref } from "../shell.js?v=20261124h";

registerDict({
  zh: {
    "settings.title": "设置",
    "settings.sub": "语言、动效、账号与显示偏好 · 即时保存到账户",
    "settings.gLang": "语言与本地化",
    "settings.gDisplay": "显示与动效",
    "settings.gAccount": "账号与租户",
    "settings.gData": "数据源模式",
    "settings.gNotify": "通知偏好",
    "settings.lang": "默认语言",
    "settings.langSub": "界面语言按 当前用户设置 → 租户默认 → 浏览器语言 顺序取用",
    "settings.langZh": "中文（简体）",
    "settings.langZhSub": "Simplified Chinese",
    "settings.langEn": "English",
    "settings.langEnSub": "English (US)",
    "settings.langMiss": "某界面文案缺译时显式标注「未提供该语言版本」，不静默回退到另一种语言。",
    "settings.display": "显示与动效",
    "settings.motion": "界面动效",
    "settings.motionSub": "卡片浮起、切换过渡等微动效；关闭后保持静态",
    "settings.petTask": "百目机器人 · 任务页桌宠",
    "settings.petTaskSub": "分析进行时在对话页右下角显示机器人与进展播报；关闭后不再出现",
    "settings.theme": "界面主题",
    "settings.themeSub": "当前为浅色；暗色主题版本规划中，暂不提供",
    "settings.lightOnly": "浅色",
    "settings.account": "账号与租户",
    "settings.role": "角色",
    "settings.tenant": "租户 / 组织",
    "settings.quota": "配额档位",
    "settings.quotaValue": "{used} / {quota} 次调用",
    "settings.quotaUnlimited": "不限额（已用 {used} 次）",
    "settings.edit": "编辑资料",
    "settings.editNote": "本版本未提供自助修改资料；请联系租户管理员。",
    "settings.pw": "修改口令",
    "settings.pw.old": "当前口令",
    "settings.pw.new": "新口令（至少 8 位）",
    "settings.pw.submit": "确认修改",
    "settings.pw.cancel": "取消",
    "settings.pw.ok": "口令已更新，其他设备已退出登录。",
    "settings.pw.fail": "修改失败",
    "settings.storageQuota": "存储配额",
    "settings.maxTasks": "并发任务上限",
    "settings.unlimited": "不限",
    "settings.logout": "退出登录",
    "settings.data": "当前数据源模式",
    "settings.dataNote": "api = 已连接平台后端，数据来自你的租户；dev = 只读预览数据面；demo = 静态样例。模式由部署环境决定，普通成员不可切换。",
    "settings.mode.api": "api · 平台后端",
    "settings.mode.dev": "dev · 只读预览",
    "settings.mode.demo": "demo · 静态样例",
    "settings.notify": "通知偏好",
    "settings.notifySub": "邮件 / webhook / 浏览器通知",
    "settings.notifyPlanned": "通知与推送尚未接入本版本；这里不放置不能生效的开关。",
    "settings.saved": "已保存",
    "settings.langFailed": "语言偏好保存失败（界面已切换，账户偏好未写入）",
    "settings.role.platform_admin": "平台管理员",
    "settings.role.tenant_admin": "租户管理员",
    "settings.role.member": "成员",
    "settings.localOnly": "本浏览器",
  },
  en: {
    "settings.title": "Settings",
    "settings.sub": "Language, motion, account & display · saved to your account",
    "settings.gLang": "Language & locale",
    "settings.gDisplay": "Display & motion",
    "settings.gAccount": "Account & tenant",
    "settings.gData": "Data source",
    "settings.gNotify": "Notifications",
    "settings.lang": "Default language",
    "settings.langSub": "Fallback order: personal setting → tenant default → browser language",
    "settings.langZh": "Chinese (Simplified)",
    "settings.langZhSub": "简体中文",
    "settings.langEn": "English",
    "settings.langEnSub": "English (US)",
    "settings.langMiss": "Missing strings are labeled explicitly; the UI never silently falls back to another language.",
    "settings.display": "Display & motion",
    "settings.motion": "Motion",
    "settings.motionSub": "Subtle card lift and transitions; off keeps everything static",
    "settings.petTask": "Panoptes · Task-page pet",
    "settings.petTaskSub": "Show the robot and progress updates at the chat corner while analyzing; off hides it",
    "settings.theme": "Theme",
    "settings.themeSub": "Light only; a dark theme is planned and not available yet",
    "settings.lightOnly": "Light",
    "settings.account": "Account & tenant",
    "settings.role": "Role",
    "settings.tenant": "Tenant / org",
    "settings.quota": "Quota",
    "settings.quotaValue": "{used} / {quota} calls",
    "settings.quotaUnlimited": "Unlimited (used {used})",
    "settings.edit": "Edit profile",
    "settings.editNote": "Self-service profile editing is not available in this version; contact your tenant admin.",
    "settings.pw": "Change password",
    "settings.pw.old": "Current password",
    "settings.pw.new": "New password (min 8 chars)",
    "settings.pw.submit": "Change",
    "settings.pw.cancel": "Cancel",
    "settings.pw.ok": "Password updated; other devices have been signed out.",
    "settings.pw.fail": "Change failed",
    "settings.storageQuota": "Storage quota",
    "settings.maxTasks": "Max concurrent tasks",
    "settings.unlimited": "Unlimited",
    "settings.logout": "Sign out",
    "settings.data": "Current data source",
    "settings.dataNote": "api = connected backend, data from your tenant; dev = read-only preview; demo = static sample. Mode is set by the deployment; members cannot switch it.",
    "settings.mode.api": "api · platform backend",
    "settings.mode.dev": "dev · read-only preview",
    "settings.mode.demo": "demo · static sample",
    "settings.notify": "Notifications",
    "settings.notifySub": "Email / webhook / browser notifications",
    "settings.notifyPlanned": "Notifications are not integrated in this version; no non-functional switches are shown.",
    "settings.saved": "Saved",
    "settings.langFailed": "Failed to save the language preference (UI switched, account preference was not written)",
    "settings.role.platform_admin": "Platform admin",
    "settings.role.tenant_admin": "Tenant admin",
    "settings.role.member": "Member",
    "settings.localOnly": "This browser",
  },
});

export async function view(ctx) {
  ctx.setTitle(t("settings.title"), t("settings.sub"));
  const s = Store.session;
  const user = s?.user || {};
  const tenant = s?.tenant || {};
  const role = user.role || "";
  const mode = Store.mode;
  let motion = motionPref();
  let petTask = petTaskPref();
  const who = user.display_name || user.username || "—";
  const initial = (who || "?").charAt(0).toUpperCase();
  const quota = Number(tenant.call_quota || 0);
  const used = Number(tenant.calls_used || 0);

  ctx.main.innerHTML = `
  <div class="page-head">
    <h1>${esc(t("settings.title"))}</h1>
    <div class="sub">${esc(t("settings.sub"))}</div>
  </div>
  <div class="settings-layout">
    <aside class="settings-nav">
      <a href="#gLang" class="on">${esc(t("settings.gLang"))}</a>
      <a href="#gDisplay">${esc(t("settings.gDisplay"))}</a>
      <a href="#gAccount">${esc(t("settings.gAccount"))}</a>
      <a href="#gData">${esc(t("settings.gData"))}</a>
      <a href="#gNotify">${esc(t("settings.gNotify"))}</a>
    </aside>
    <section class="settings-main">
      <div class="settings-card" id="gLang">
        <h3>${esc(t("settings.lang"))}</h3>
        <div class="sub">${esc(t("settings.langSub"))}</div>
        <div class="radio-cards">
          <div class="radio-card ${LANG === "zh" ? "on" : ""}" data-lang="zh">
            <span class="dot"></span><div><div class="t">${esc(t("settings.langZh"))}</div><div class="s">${esc(t("settings.langZhSub"))}</div></div>
          </div>
          <div class="radio-card ${LANG === "en" ? "on" : ""}" data-lang="en">
            <span class="dot"></span><div><div class="t">${esc(t("settings.langEn"))}</div><div class="s">${esc(t("settings.langEnSub"))}</div></div>
          </div>
        </div>
        <div class="hint" style="margin-top:12px;line-height:1.6;">${esc(t("settings.langMiss"))}</div>
      </div>

      <div class="settings-card" id="gDisplay">
        <h3>${esc(t("settings.display"))}</h3>
        <div class="setting-row">
          <div><div class="t">${esc(t("settings.motion"))}</div><div class="s">${esc(t("settings.motionSub"))}</div></div>
          <button class="switch" id="motion" role="switch" aria-checked="${motion === "on"}"></button>
        </div>
        <div class="setting-row">
          <div><div class="t">${esc(t("settings.petTask"))}</div><div class="s">${esc(t("settings.petTaskSub"))}</div></div>
          <button class="switch" id="petTask" role="switch" aria-checked="${petTask === "on"}"></button>
        </div>
        <div class="setting-row">
          <div><div class="t">${esc(t("settings.theme"))}</div><div class="s">${esc(t("settings.themeSub"))}</div></div>
          <span class="badge idle">${esc(t("settings.lightOnly"))}</span>
        </div>
      </div>

      <div class="settings-card" id="gAccount">
        <h3>${esc(t("settings.account"))}</h3>
        <div style="display:flex;gap:16px;align-items:center;margin-top:14px;">
          <div class="avatar" style="width:56px;height:56px;border-radius:16px;font-size:20px;">${esc(initial)}</div>
          <div><div style="font-size:15px;font-weight:700;color:var(--brand-ink);">${esc(who)}</div>
            <div class="hint" style="margin-top:3px;">${esc(user.username || "—")} · ${esc(role ? t(`settings.role.${role}`) : t("settings.role"))}</div></div>
        </div>
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:14px;margin-top:16px;font-size:13px;">
          <div><div class="hint">${esc(t("settings.tenant"))}</div>
            <div style="color:var(--ink);font-weight:600;margin-top:3px;">${esc(tenant.name || "—")}</div></div>
          <div><div class="hint">${esc(t("settings.quota"))}</div>
            <div style="color:var(--ink);font-weight:600;margin-top:3px;">${esc(quota ? t("settings.quotaValue", { used, quota }) : t("settings.quotaUnlimited", { used }))}</div></div>
        </div>
        <div style="margin-top:18px;display:flex;gap:9px;flex-wrap:wrap;">
          <button class="btn" id="editProfile" title="${esc(t("settings.editNote"))}">${esc(t("settings.edit"))}</button>
          <button class="btn" id="pwToggle">${esc(t("settings.pw"))}</button>
          <button class="btn" id="logout" style="border-color:rgba(255,110,118,.3);color:var(--danger-ink);font-weight:600;">${esc(t("settings.logout"))}</button>
        </div>
        <div id="pwForm" style="display:none;margin-top:14px;display:none;flex-direction:column;gap:9px;max-width:340px;">
          <input id="pwOld" type="password" autocomplete="current-password" placeholder="${esc(t("settings.pw.old"))}" style="padding:9px 11px;border:1px solid var(--line);border-radius:10px;background:var(--card);color:var(--ink);">
          <input id="pwNew" type="password" autocomplete="new-password" placeholder="${esc(t("settings.pw.new"))}" style="padding:9px 11px;border:1px solid var(--line);border-radius:10px;background:var(--card);color:var(--ink);">
          <div style="display:flex;gap:9px;"><button class="btn" id="pwSubmit">${esc(t("settings.pw.submit"))}</button>
          <button class="btn" id="pwCancel">${esc(t("settings.pw.cancel"))}</button></div>
        </div>
      </div>

      <div class="settings-card data-note" id="gData">
        <h3>${esc(t("settings.data"))}</h3>
        <p style="font-size:12.5px;line-height:1.7;margin:8px 0 0;color:var(--ink-2);">${esc(t("settings.dataNote"))}</p>
        <div style="margin-top:10px;"><span class="badge ${mode === "api" ? "ok" : "idle"}">${esc(t(`settings.mode.${mode}`))}</span></div>
      </div>

      <div class="settings-card" id="gNotify">
        <h3>${esc(t("settings.notify"))}</h3>
        <div class="sub">${esc(t("settings.notifySub"))}</div>
        <div class="hint" style="margin-top:10px;line-height:1.6;">${esc(t("settings.notifyPlanned"))}</div>
      </div>
    </section>
  </div>`;

  ctx.main.querySelectorAll("[data-lang]").forEach((el) => {
    el.onclick = async () => {
      const lang = el.dataset.lang;
      if (lang === LANG) return;
      setLang(lang);
      if (Store.mode === "api" && Store.session) {
        try { await updatePrefs({ lang }); } catch (err) {
          ctx.notice(`${esc(t("settings.langFailed"))}：${esc(err && err.message ? err.message : String(err))}`, "warn");
        }
      }
      location.reload();
    };
  });

  const m = ctx.main.querySelector("#motion");
  m.onclick = () => {
    motion = motion === "on" ? "off" : "on";
    setMotionPref(motion);
    m.setAttribute("aria-checked", String(motion === "on"));
  };

  const pet = ctx.main.querySelector("#petTask");
  pet.onclick = () => {
    petTask = petTask === "on" ? "off" : "on";
    setPetTaskPref(petTask);
    pet.setAttribute("aria-checked", String(petTask === "on"));
  };

  ctx.main.querySelector("#editProfile").onclick = () => ctx.notice(esc(t("settings.editNote")), "warn");
  const pwForm = ctx.main.querySelector("#pwForm");
  ctx.main.querySelector("#pwToggle").onclick = () => {
    pwForm.style.display = pwForm.style.display === "none" ? "flex" : "none";
  };
  ctx.main.querySelector("#pwCancel").onclick = () => { pwForm.style.display = "none"; };
  ctx.main.querySelector("#pwSubmit").onclick = async () => {
    const old_password = ctx.main.querySelector("#pwOld").value;
    const new_password = ctx.main.querySelector("#pwNew").value;
    try {
      const r = await fetch("/api/account/password", {
        method: "POST", credentials: "same-origin",
        headers: { "Content-Type": "application/json", "X-Panoptes-Client": "web" },
        body: JSON.stringify({ old_password, new_password }),
      });
      const body = await r.json().catch(() => ({}));
      if (!r.ok) {
        const msg = body && body.error ? (body.error.message || body.error.code) : r.status;
        ctx.notice(`${esc(t("settings.pw.fail"))}：${esc(msg)}`, "warn");
        return;
      }
      ctx.notice(esc(t("settings.pw.ok")), "ok");
      setTimeout(() => location.reload(), 900);
    } catch (err) {
      ctx.notice(`${esc(t("settings.pw.fail"))}：${esc(String(err))}`, "warn");
    }
  };
  ctx.main.querySelector("#logout").onclick = async (e) => {
    e.target.disabled = true;
    await logout();
    location.href = "login.html";
  };

  // 左侧分组高亮
  const links = Array.from(ctx.main.querySelectorAll(".settings-nav a"));
  const onScroll = () => {
    let idx = 0;
    links.forEach((a, i) => {
      const el = ctx.main.querySelector(a.getAttribute("href"));
      if (el && el.getBoundingClientRect().top < 160) idx = i;
    });
    links.forEach((a, i) => a.classList.toggle("on", i === idx));
  };
  window.addEventListener("scroll", onScroll, { passive: true });
  onScroll();
}
