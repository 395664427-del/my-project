/* ============================================================================
   鉴权页视图：登录 / 注册（视觉基准 design.md §8.1 · 双语 US4/FR-046/047/049）
   纪律（本文件是"看得见的诚实"的一部分）：
   - 本地只做**校验**（存在性 / 格式 / 一致性）；口令一律提交给 003 后端，
     **绝不写入 localStorage、不进 URL、不进日志**（会话只落在 HttpOnly Cookie 里）。
   - 平台后端在跑（Store.mode === "api"）：真实登录 / 注册，成功后进控制台；
     失败就把服务端已本地化的原因原样显示——不假装成功，也不吞掉原因。
   - 平台后端不在（dev/demo）：如实说明"没有后端"，给预览入口，而不是伪造登录。
   - 每个可见字符串（含隐藏态：校验错误、密码强度、SSO 说明、忘记密码提示）
     都有 zh + en 两份，key 前缀 auth.，i18n audit() 缺翻数必须为 0。
   - 语言切换即时生效（重渲染，不整页重载），未提交的表单内容与显隐状态保留（FR-047）。
   ========================================================================== */
import { t, LANG, toggleLang, registerDict } from "../i18n.js?v=20261027a";
import { icon, esc, notice } from "../ui.js";
import { Store, boot, login as apiLogin, register as apiRegister, guestLogin, ApiError } from "../api.js?v=20261027a";

/* ---------- 文案（zh / en 成对；中文为主识别，英文为地道文案而非直译） ---------- */
registerDict({
  zh: {
    "auth.lang.aria": "切换语言：中 / EN",
    "auth.brand.sub": "跨模态视频异常事件分析指挥中心",
    "auth.value.evidence.t": "证据链可复看",
    "auth.value.evidence.d": "关键帧、测量曲线与模型原话三元组逐条留存，每条结论都能自己复核",
    "auth.value.free.t": "免费信号先行",
    "auth.value.free.d": "零 token 的信号层先扫全片，模型预算只花在可疑片段上",
    "auth.value.boundary.t": "疑似不定型，不越界",
    "auth.value.boundary.d": "未完成定量测量的候选一律标「疑似」，界面不替你做定性结论",
    "auth.copyright": "© 2026 Panoptes · 九问百目视频异常事件分析平台",

    "auth.login.title": "欢迎登录",
    "auth.login.sub": "登录你的 Panoptes 账号，进入分析指挥中心",
    "auth.f.account": "账号",
    "auth.ph.account": "用户名",
    "auth.f.password": "密码",
    "auth.ph.password": "请输入密码",
    "auth.login.remember": "记住我",
    "auth.login.forgot": "忘记密码？",
    "auth.forgot.note": "密码找回<b>尚未实现</b>：请联系平台管理员重置（命令行 <span class=\"mono\">python -m panoptes.platform reset-password &lt;账号&gt; &lt;新口令&gt;</span>）。",
    "auth.login.submit": "登录",
    "auth.login.or": "或",
    "auth.sso": "企业 SSO 单点登录",
    "auth.sso.note": "企业 SSO <b>尚未实现</b>：平台当前是本地账号 + 口令（按钮为禁用态，不假装可用）。",
    "auth.login.noAccount": "还没有账号？",
    "auth.login.gotoSignup": "立即注册",
    "auth.guest.title": "游客一次性令牌",
    "auth.guest.note": "由平台管理员签发，只能成功使用一次。打开管理员给的链接会自动登录；也可以把令牌粘贴到这里。",
    "auth.guest.ph": "pg_…（一次性令牌）",
    "auth.guest.btn": "用游客令牌进入",
    "auth.guest.invalid": "令牌无效、已使用、已过期或已被吊销，请向管理员索取新的令牌。",

    "auth.signup.title": "创建账号",
    "auth.signup.sub": "只需要用户名和密码；姓名、组织可以以后补充",
    "auth.f.username": "用户名",
    "auth.ph.username": "3–64 位字母、数字或 _ . - @",
    "auth.f.name": "姓名（选填）",
    "auth.ph.name": "你的姓名",
    "auth.f.org": "组织 / 公司（选填）",
    "auth.ph.org": "组织名称",
    "auth.f.invite": "邀请码（选填）",
    "auth.ph.invite": "组织邀请码",
    "auth.invite.note": "邀请码 = 目标租户的 id。填了就加入既有租户，<b>留空则新建一个属于你自己的租户</b>，你将成为该租户管理员。",
    "auth.workspace.note": "平台<b>暂不发送邮件</b>，所以注册不要求邮箱。你的视频、任务和模型配置<b>只有你自己能看到</b>；同一租户的成员也不会看到彼此的内容。",
    "auth.f.pwd": "设置密码",
    "auth.ph.pwd": "至少 8 位，含字母与数字",
    "auth.pwd.rule": "强度按长度与字符种类估算，仅供参考；密码只提交给平台后端，不会被保存在浏览器。",
    "auth.strength.weak": "弱",
    "auth.strength.medium": "中",
    "auth.strength.strong": "强",
    "auth.signup.submit": "创建账号",
    "auth.signup.haveAccount": "已有账号？",
    "auth.signup.gotoLogin": "直接登录",

    "auth.pwd.show": "显示密码",
    "auth.pwd.hide": "隐藏密码",
    "auth.err.required": "请填写{field}",
    "auth.err.accountFormat": "用户名只能包含字母、数字与 _ . - @，长度 3–64 位",
    "auth.err.username": "用户名需为 3–64 位，只能包含字母、数字与 _ . - @",
    "auth.err.pwdRule": "密码至少 8 位，且需同时含字母与数字",
    "auth.err.invite": "邀请码不含空格，且不超过 64 个字符",
    "auth.err.summary": "有 {n} 处需要修正，请检查标红的字段。",

    "auth.preview.title": "没有连上平台后端，这次提交不会真正登录。",
    "auth.preview.detail": "没有建立会话、没有写入令牌，也没有把口令保存到浏览器。要真正登录，请先启动平台后端并刷新本页。",
    "auth.preview.enter": "以预览身份进入控制台 →",

    /* ---- 真实登录（平台后端就位时生效）---- */
    "auth.busy": "正在提交…",
    "auth.server.failed": "登录失败",
    "auth.server.failedSignup": "注册失败",
    "auth.server.hint": "如果反复失败，请联系平台管理员核对账号状态。",
    "auth.server.askey": "完整密钥只在签发时展示一次，这里不做任何持久化。",
  },
  en: {
    "auth.lang.aria": "Switch language: Chinese / English",
    "auth.brand.sub": "Cross-modal video anomaly event analysis command center",
    "auth.value.evidence.t": "Evidence you can re-check",
    "auth.value.evidence.d": "Key frames, measurement curves and the model's own words are kept as a triad — every claim can be verified",
    "auth.value.free.t": "Free signals go first",
    "auth.value.free.d": "The zero-token signal layer sweeps the whole clip; model budget is spent only on suspicious windows",
    "auth.value.boundary.t": "Suspected stays suspected",
    "auth.value.boundary.d": "Candidates without quantitative measurement are always labelled \u201csuspected\u201d — the interface never states a conclusion for you",
    "auth.copyright": "© 2026 Panoptes · Video anomaly event analysis platform",

    "auth.login.title": "Welcome back",
    "auth.login.sub": "Sign in to your Panoptes account to enter the analysis command center",
    "auth.f.account": "Account",
    "auth.ph.account": "Username",
    "auth.f.password": "Password",
    "auth.ph.password": "Enter your password",
    "auth.login.remember": "Remember me",
    "auth.login.forgot": "Forgot password?",
    "auth.forgot.note": "Password recovery is <b>not implemented yet</b>: ask the platform administrator to reset it (CLI: <span class=\"mono\">python -m panoptes.platform reset-password &lt;user&gt; &lt;new-password&gt;</span>).",
    "auth.login.submit": "Sign in",
    "auth.login.or": "OR",
    "auth.sso": "Enterprise SSO",
    "auth.sso.note": "Enterprise SSO is <b>not implemented yet</b>: the platform currently uses local accounts with passwords (the button is disabled rather than pretending to work).",
    "auth.login.noAccount": "No account yet?",
    "auth.login.gotoSignup": "Sign up",
    "auth.guest.title": "One-time guest token",
    "auth.guest.note": "Issued by the platform administrator; it can be used successfully only once. Opening the admin-provided link signs you in automatically, or paste the token here.",
    "auth.guest.ph": "pg_… (one-time token)",
    "auth.guest.btn": "Enter with guest token",
    "auth.guest.invalid": "The token is invalid, already used, expired, or revoked. Ask the administrator for a new one.",

    "auth.signup.title": "Create account",
    "auth.signup.sub": "Only a username and password are required; name and organization can be added later",
    "auth.f.username": "Username",
    "auth.ph.username": "3–64 letters, digits or _ . - @",
    "auth.f.name": "Full name (optional)",
    "auth.ph.name": "Your name",
    "auth.f.org": "Organization / Company (optional)",
    "auth.ph.org": "Organization name",
    "auth.f.invite": "Invite code (optional)",
    "auth.ph.invite": "Organization invite code",
    "auth.invite.note": "The invite code is the target <b>tenant id</b>. With one you join that tenant; <b>leave it empty to create your own tenant</b> and become its administrator.",
    "auth.workspace.note": "The platform <b>does not send email yet</b>, so registration does not require an email address. Your videos, tasks and model profiles are <b>visible only to you</b>; members of the same tenant cannot see each other's content.",
    "auth.f.pwd": "Set password",
    "auth.ph.pwd": "At least 8 characters, letters and digits",
    "auth.pwd.rule": "Strength is estimated from length and character classes and is indicative only; the password is sent to the backend and never stored in the browser.",
    "auth.strength.weak": "Weak",
    "auth.strength.medium": "Medium",
    "auth.strength.strong": "Strong",
    "auth.signup.submit": "Create account",
    "auth.signup.haveAccount": "Already have an account?",
    "auth.signup.gotoLogin": "Sign in",

    "auth.pwd.show": "Show password",
    "auth.pwd.hide": "Hide password",
    "auth.err.required": "{field} is required",
    "auth.err.accountFormat": "Usernames may contain letters, digits and _ . - @ only, 3–64 characters",
    "auth.err.username": "The username must be 3–64 characters using letters, digits and _ . - @ only",
    "auth.err.pwdRule": "The password needs at least 8 characters and must include letters and digits",
    "auth.err.invite": "The invite code must contain no spaces and at most 64 characters",
    "auth.err.summary": "{n} field(s) need fixing — please check the highlighted ones.",

    "auth.preview.title": "The platform backend is not reachable, so this submission will not sign you in.",
    "auth.preview.detail": "No session was created, no token was written, and no password was stored in the browser. To really sign in, start the platform backend and reload this page.",
    "auth.preview.enter": "Enter the console as a preview visitor →",

    /* ---- Real sign-in (active when the platform backend is running) ---- */
    "auth.busy": "Submitting…",
    "auth.server.failed": "Sign-in failed",
    "auth.server.failedSignup": "Sign-up failed",
    "auth.server.hint": "If this keeps failing, ask the platform administrator to check your account.",
    "auth.server.askey": "The full key is shown once at issuance and is never persisted here.",
  },
});

/* ---------- 常量 ---------- */
/* 深色渐变底用深色版组合标（品牌规范 §5：浅色版只放亮底、深色版只放深底，绝不错配）。
   放在 web/assets 内随静态站点发布；容器镜像只拷 web/，不能再引用仓库里的 docs/。 */
const LOGO = "./assets/logo-dark.png";
const CONSOLE = "index.html";           // 预览入口（真实登录态由 003 后端决定）
const EMAIL_RE = /^[^\s@]+@[^\s@]+\.[A-Za-z]{2,}$/;

const VALUES = [
  ["evidence", "layers"],
  ["free", "spike"],
  ["boundary", "shield"],
];

/* ---------- 左：品牌面板 ---------- */
function brandPanel() {
  return `
  <section class="brand-panel">
    <img class="lockup" src="${LOGO}" alt="${esc(t("brand.name"))} · ${esc(t("brand.en"))}">
    <h2 class="headline">${esc(t("brand.slogan"))}</h2>
    <div class="slogan">${esc(t("auth.brand.sub"))}</div>
    <div class="values">
      ${VALUES.map(([k, ic]) => `
      <div class="value">
        <span class="b">${icon(ic, { size: 14 })}</span>
        <div>
          <div class="vt">${esc(t(`auth.value.${k}.t`))}</div>
          <div class="vd">${esc(t(`auth.value.${k}.d`))}</div>
        </div>
      </div>`).join("")}
    </div>
    <div class="brand-foot">${esc(t("auth.copyright"))}</div>
  </section>`;
}

/* ---------- 表单零件 ---------- */
/** 带图标装饰的输入行（dashed = 邀请码虚线框；peek = 密码显隐） */
function inputRow({ key, ic, type = "text", ph, ac = "off", dashed = false, peek = false, peekOn = false }) {
  return `
  <div class="ifield ${dashed ? "dashed" : ""}" data-wrap="${key}">
    <span class="ico">${icon(ic, { size: 16 })}</span>
    <input data-key="${key}" id="f-${key}" type="${peekOn ? "text" : type}" placeholder="${esc(ph)}"
      autocomplete="${ac}" spellcheck="false" autocapitalize="off" aria-describedby="e-${key}">
    ${peek ? `<button type="button" class="peek" data-peek="${key}"
      aria-label="${esc(t(peekOn ? "auth.pwd.hide" : "auth.pwd.show"))}">${icon("eye", { size: 16 })}</button>` : ""}
  </div>
  <div class="err" id="e-${key}" aria-live="polite"></div>`;
}

/* ---------- 登录 / 注册表单 ---------- */
function loginForm(state) {
  return `
  <div class="form-row">
    <label for="f-account">${esc(t("auth.f.account"))}</label>
    ${inputRow({ key: "account", ic: "mail", ph: t("auth.ph.account"), ac: "username" })}
  </div>

  <div class="form-row">
    <label for="f-password">${esc(t("auth.f.password"))}</label>
    ${inputRow({
      key: "password", ic: "lock", type: "password", ph: t("auth.ph.password"),
      ac: "current-password", peek: true, peekOn: !!state.peek.password,
    })}
  </div>

  <div class="row-between">
    <label class="remember"><input type="checkbox" data-key="remember">${esc(t("auth.login.remember"))}</label>
    <button type="button" class="linklike" id="forgot">${esc(t("auth.login.forgot"))}</button>
  </div>
  <div class="hint ${state.open.forgot ? "" : "hidden"}" id="forgotNote">${t("auth.forgot.note")}</div>

  <button type="submit" class="btn primary cta">${esc(t("auth.login.submit"))}</button>

  <div class="or">${esc(t("auth.login.or"))}</div>

  <button type="button" class="btn sso" disabled aria-disabled="true">
    ${icon("globe", { size: 16 })}${esc(t("auth.sso"))}
  </button>
  <div class="hint sso-note">${t("auth.sso.note")}</div>

  <div class="guest-box">
    <div class="section-title">${esc(t("auth.guest.title"))}</div>
    <div class="hint">${esc(t("auth.guest.note"))}</div>
    ${inputRow({ key: "guestToken", ic: "lock", ph: t("auth.guest.ph"), dashed: true })}
    <button type="button" class="btn sso" id="guestGo">${icon("lock", { size: 16 })}${esc(t("auth.guest.btn"))}</button>
  </div>

  <div class="alt">${esc(t("auth.login.noAccount"))} <a href="signup.html">${esc(t("auth.login.gotoSignup"))}</a></div>`;
}

function signupForm(state) {
  return `
  <div class="form-row">
    <label for="f-acct">${esc(t("auth.f.username"))}</label>
    ${inputRow({ key: "acct", ic: "user", ph: t("auth.ph.username"), ac: "username" })}
  </div>

  <div class="form-row">
    <label for="f-name">${esc(t("auth.f.name"))}</label>
    ${inputRow({ key: "name", ic: "user", ph: t("auth.ph.name"), ac: "name" })}
  </div>

  <div class="form-row">
    <label for="f-org">${esc(t("auth.f.org"))}</label>
    ${inputRow({ key: "org", ic: "pack", ph: t("auth.ph.org"), ac: "organization" })}
  </div>

  <div class="form-row">
    <label for="f-invite">${esc(t("auth.f.invite"))}</label>
    ${inputRow({ key: "invite", ic: "clip", ph: t("auth.ph.invite"), dashed: true })}
    <div class="hint">${t("auth.invite.note")}</div>
    <div class="hint">${t("auth.workspace.note")}</div>
  </div>

  <div class="form-row">
    <label for="f-pwd">${esc(t("auth.f.pwd"))}</label>
    ${inputRow({
      key: "pwd", ic: "lock", type: "password", ph: t("auth.ph.pwd"),
      ac: "new-password", peek: true, peekOn: !!state.peek.pwd,
    })}
    ${strengthBar(state)}
    <div class="hint">${esc(t("auth.pwd.rule"))}</div>
  </div>

  <button type="submit" class="btn primary cta">${esc(t("auth.signup.submit"))}</button>

  <div class="alt">${esc(t("auth.signup.haveAccount"))} <a href="login.html">${esc(t("auth.signup.gotoLogin"))}</a></div>`;
}

/* ---------- 密码强度（三段条：弱红 / 中琥珀 / 强绿，随输入实时变化） ---------- */
/** 0 空 · 1 弱 · 2 中 · 3 强 */
export function passwordScore(v) {
  if (!v) return 0;
  const classes = [/[a-z]/, /[A-Z]/, /\d/, /[^A-Za-z0-9]/].filter((re) => re.test(v)).length;
  if (v.length >= 10 && classes >= 3) return 3;
  if (v.length >= 8 && classes >= 2) return 2;
  return 1;
}

const SEG = ["", "on-r", "on-a", "on-g"];
const SEG_LABEL = ["", "auth.strength.weak", "auth.strength.medium", "auth.strength.strong"];
const SEG_TONE = ["", "w", "m", "s"];

function strengthBar(state) {
  const s = passwordScore(state.values.pwd || "");
  return `
  <div class="strength" id="strength">
    ${[1, 2, 3].map((n) => `<i class="${n <= s ? SEG[n] : ""}"></i>`).join("")}
    <span class="slabel ${SEG_TONE[s]}">${s ? esc(t(SEG_LABEL[s])) : ""}</span>
  </div>`;
}

/* ---------- 本地校验（存在性 / 格式 / 一致性） ---------- */
function validateLogin(state) {
  const v = state.values;
  const errs = {};
  const acc = (v.account || "").trim();
  if (!acc) errs.account = t("auth.err.required", LANG, { field: t("auth.f.account") });
  else if (acc.includes("@") && !EMAIL_RE.test(acc)) errs.account = t("auth.err.accountFormat");
  if (!v.password) errs.password = t("auth.err.required", LANG, { field: t("auth.f.password") });
  return errs;
}

function validateSignup(state) {
  const v = state.values;
  const errs = {};
  const acct = (v.acct || "").trim();
  if (!acct) errs.acct = t("auth.err.required", LANG, { field: t("auth.f.username") });
  else if (!/^[A-Za-z0-9_.@\-]{3,64}$/.test(acct)) errs.acct = t("auth.err.username");
  const inv = (v.invite || "").trim();
  if (inv && (/\s/.test(inv) || inv.length > 64)) errs.invite = t("auth.err.invite");
  const p = v.pwd || "";
  if (!p) errs.pwd = t("auth.err.required", LANG, { field: t("auth.f.pwd") });
  else if (!(p.length >= 8 && /[A-Za-z]/.test(p) && /\d/.test(p))) errs.pwd = t("auth.err.pwdRule");
  return errs;
}

/* ---------- 页面骨架 + 交互（登录 / 注册共用） ---------- */
function authPage(root, kind, spec) {
  const titleKey = kind === "login" ? "auth.login.title" : "auth.signup.title";
  const subKey = kind === "login" ? "auth.login.sub" : "auth.signup.sub";
  // 表单内容与显隐状态都放在这里：切换语言重渲染后原样恢复（FR-047）
  const state = { values: {}, checked: {}, peek: {}, open: {}, errors: {},
    notice: spec.guestError ? "guest" : "" };

  const q = (sel) => root.querySelector(sel);
  const el = (key) => root.querySelector(`[data-key="${key}"]`);
  const wrap = (key) => root.querySelector(`[data-wrap="${key}"]`);

  function showError(key, msg) {
    state.errors[key] = msg;
    const e = root.querySelector(`#e-${key}`);
    if (e) { e.textContent = msg; e.classList.add("on"); }
    const w = wrap(key);
    if (w) w.classList.add("bad");
    const i = el(key);
    if (i) i.setAttribute("aria-invalid", "true");
    if (key === "terms") root.querySelector(".terms")?.classList.add("bad");
  }

  function clearError(key) {
    delete state.errors[key];
    const e = root.querySelector(`#e-${key}`);
    if (e) { e.textContent = ""; e.classList.remove("on"); }
    wrap(key)?.classList.remove("bad");
    el(key)?.removeAttribute("aria-invalid");
    if (key === "terms") root.querySelector(".terms")?.classList.remove("bad");
  }

  /** 漆一遍错误（重渲染 / 切换语言后调用） */
  function paintErrors() {
    root.querySelectorAll(".err").forEach((e) => { e.textContent = ""; e.classList.remove("on"); });
    root.querySelectorAll("[data-wrap]").forEach((w) => w.classList.remove("bad"));
    Object.entries(state.errors).forEach(([k, msg]) => showError(k, msg));
  }

  /** 提交成功后的诚实提示（不伪造登录态） */
  function paintPreview() {
    const slot = q("#authNotice");
    if (!slot) return;
    slot.innerHTML = notice(`
      <div class="title">${esc(t("auth.preview.title"))}</div>
      <div class="detail">${esc(t("auth.preview.detail"))}</div>
      <div class="actions"><a class="btn primary" href="${CONSOLE}">${esc(t("auth.preview.enter"))}</a></div>
      <div class="detail mono">python -m panoptes.platform serve</div>`,
    "warn");
  }

  function paintSummary(n) {
    const slot = q("#authNotice");
    if (!slot) return;
    slot.innerHTML = notice(esc(t("auth.err.summary", LANG, { n })), "bad");
  }

  function paintNotice() {
    if (state.notice === "preview") paintPreview();
    else if (state.notice === "invalid") paintSummary(Object.keys(state.errors).length);
    else if (state.notice === "guest") {
      const slot = q("#authNotice");
      if (slot) slot.innerHTML = notice(esc(t("auth.guest.invalid")), "bad");
    } else if (state.notice === "server") { /* 由 paintServer 负责，重渲染后清空 */ }
  }

  async function doGuest() {
    const token = (state.values.guestToken || "").trim();
    if (!token) { el("guestToken")?.focus(); return; }
    if (Store.mode !== "api") {
      state.notice = "preview";
      paintPreview();
      return;
    }
    setBusy(true);
    try {
      await guestLogin(token);
      location.href = nextUrl();
    } catch (err) {
      state.notice = "guest";
      paintNotice();
      console.error("[auth guest]", err);
    } finally {
      setBusy(false);
    }
  }

  /** 强度条实时重画（不重渲染整个表单，避免输入焦点丢失） */
  function refreshStrength() {
    const box = q("#strength");
    if (!box) return;
    const s = passwordScore(state.values.pwd || "");
    box.querySelectorAll("i").forEach((node, idx) => {
      const n = idx + 1;                                  // 三段：第 n 段亮 = 强度 ≥ n
      node.className = n <= s ? SEG[n] : "";
    });
    const label = box.querySelector(".slabel");
    if (label) {
      label.textContent = s ? t(SEG_LABEL[s]) : "";
      label.className = `slabel ${SEG_TONE[s]}`;
    }
  }

  /** 确认密码一致性：只要两栏都有值就即时提示 */
  function checkMatch() {
    const a = state.values.pwd || "";
    const b = state.values.pwd2 || "";
    if (b && a !== b) showError("pwd2", t("auth.err.pwdMatch"));
    else if (state.errors.pwd2) clearError("pwd2");
  }

  function setBusy(on) {
    const btn = q("button[type=submit]");
    if (!btn) return;
    btn.disabled = !!on;
    btn.dataset.label = btn.dataset.label || btn.textContent;
    btn.textContent = on ? t("auth.busy") : btn.dataset.label;
  }

  /** 服务端失败：原样展示它已按语言协商给出的原因（可能含 request id，便于追查） */
  function paintServer(err) {
    const slot = q("#authNotice");
    if (!slot) return;
    const code = err instanceof ApiError ? err.code : "";
    const rid = err instanceof ApiError && err.requestId ? `（request ${esc(err.requestId)}）` : "";
    slot.innerHTML = notice(`
      <div class="title">${esc(t(spec.failTitle))}：${esc(err && err.message ? err.message : String(err))}${rid}</div>
      <div class="detail">${esc(t("auth.server.hint"))}</div>`, "bad");
  }

  /** 登录成功后的去向：只接受同目录的页面名，避免被 next= 参数带到站外（开放重定向） */
  function nextUrl() {
    const raw = new URLSearchParams(location.search).get("next") || "";
    return /^[A-Za-z0-9_\-]+\.html$/.test(raw) ? raw : CONSOLE;
  }

  async function onSubmit(ev) {
    ev.preventDefault();
    state.errors = spec.validate(state);
    paintErrors();
    const keys = Object.keys(state.errors);
    if (keys.length) {
      state.notice = "invalid";
      paintSummary(keys.length);
      el(keys[0])?.focus();                       // 焦点落到第一个出错字段
      return;
    }

    // 没有平台后端：如实说明并给预览入口，**不伪造成登录成功**
    if (Store.mode !== "api") {
      state.notice = "preview";
      paintPreview();
      return;
    }

    setBusy(true);
    try {
      if (kind === "login") {
        await apiLogin(state.values.account.trim(), state.values.password);
      } else {
        await apiRegister({
          username: state.values.acct.trim(),
          password: state.values.pwd,
          display_name: (state.values.name || "").trim(),
          org: (state.values.org || "").trim(),
          invite_code: (state.values.invite || "").trim(),
          lang: LANG,
        });
      }
      // 会话已在 HttpOnly Cookie 里；口令不留在任何浏览器存储中
      location.href = nextUrl();
    } catch (err) {
      state.notice = "server";
      paintServer(err);
      console.error("[auth]", err);
    } finally {
      setBusy(false);
    }
  }

  function wire() {
    q("#langSwitch").onclick = () => { toggleLang(); render(); };   // 即时切换，不整页重载
    q("#authForm").onsubmit = onSubmit;

    root.querySelectorAll("[data-key]").forEach((node) => {
      const key = node.getAttribute("data-key");
      const isCheck = node.type === "checkbox";
      node.addEventListener(isCheck ? "change" : "input", () => {
        if (isCheck) state.checked[key] = node.checked;
        else state.values[key] = node.value;
        if (state.errors[key]) clearError(key);      // 边改边消除旧错误
        if (key === "pwd") { refreshStrength(); checkMatch(); }
        if (key === "pwd2") checkMatch();
        if (state.notice === "invalid") { state.notice = ""; const s = q("#authNotice"); if (s) s.innerHTML = ""; }
      });
      node.addEventListener("blur", () => {          // 离开字段时给即时反馈
        const msg = spec.validate(state)[key];
        if (msg) showError(key, msg); else clearError(key);
      });
    });

    root.querySelectorAll("[data-peek]").forEach((btn) => {
      btn.onclick = () => {
        const key = btn.getAttribute("data-peek");
        state.peek[key] = !state.peek[key];
        render();                                    // 重渲染保留输入值，再回到该字段
        const i = el(key);
        if (i) { i.focus(); i.setSelectionRange?.(i.value.length, i.value.length); }
      };
    });

    const forgot = q("#forgot");
    if (forgot) {
      forgot.onclick = () => {
        state.open.forgot = true;
        q("#forgotNote")?.classList.remove("hidden");
      };
    }

    const guestGo = q("#guestGo");
    if (guestGo) guestGo.onclick = doGuest;
  }

  function render() {
    // 标签页标题也要双语（FR-046）：中文语境「九问百目 Panoptes · 标题」，英文语境「Panoptes · Title」
    document.title = LANG === "zh"
      ? `${t("brand.name")} ${t("brand.en")} · ${t(titleKey)}`
      : `${t("brand.en")} · ${t(titleKey)}`;
    root.innerHTML = `
    <div class="auth">
      ${brandPanel()}
      <section class="form-panel">
        <button type="button" class="btn sm lang" id="langSwitch" aria-label="${esc(t("auth.lang.aria"))}">${
          LANG === "zh" ? "<b>中</b> / EN" : "中 / <b>EN</b>"}</button>
        <div class="inner">
          <h1>${esc(t(titleKey))}</h1>
          <div class="lead">${esc(t(subKey))}</div>
          <div class="notice-slot" id="authNotice" aria-live="polite"></div>
          <form id="authForm" novalidate>${spec.form(state)}</form>
        </div>
      </section>
    </div>`;

    root.querySelectorAll("[data-key]").forEach((node) => {       // 还原未提交的输入（FR-047）
      const key = node.getAttribute("data-key");
      if (node.type === "checkbox") node.checked = !!state.checked[key];
      else node.value = state.values[key] ?? "";
    });
    wire();
    paintErrors();
    paintNotice();
  }

  render();
  return { state, render };
}

/** 登录页：账号/邮箱 + 密码 + 记住我 + 忘记密码 + 渐变主按钮 + 企业 SSO（禁用说明）+ 去注册 */
export async function loginView(root) {
  await boot();                                   // 先探测数据面：决定是"真登录"还是"诚实预览"
  if (Store.mode === "api" && Store.session) { location.href = "index.html"; return null; }
  // 管理员给的游客链接：自动兑换一次，成功后立刻把令牌从地址栏移除（不留在历史/分享里）
  const guest = new URLSearchParams(location.search).get("guest") || "";
  let guestError = false;
  if (guest && Store.mode === "api") {
    try {
      await guestLogin(guest);
      history.replaceState({}, "", location.pathname);
      location.href = "index.html";
      return null;
    } catch (err) {
      guestError = true;
      history.replaceState({}, "", location.pathname);
      console.error("[auth guest link]", err);
    }
  }
  return authPage(root, "login", {
    form: loginForm, validate: validateLogin, failTitle: "auth.server.failed", guestError,
  });
}

/** 注册页：姓名 / 工作邮箱 / 组织 / 邀请码（虚线框）/ 密码+强度 / 确认密码 / 条款（含产品红线） */
export async function signupView(root) {
  await boot();
  if (Store.mode === "api" && Store.session) { location.href = "index.html"; return null; }
  return authPage(root, "signup", { form: signupForm, validate: validateSignup, failTitle: "auth.server.failedSignup" });
}
