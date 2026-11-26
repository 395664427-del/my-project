/* ============================================================================
   数据访问层（唯一允许与后端说话的地方）
   三种模式，同一套数据形状（契约：specs/003-platform-backend/contracts/api.md §8）：
     · api  —— 003 平台后端（FastAPI）：登录态、上传、任务、模型配置全部可用
     · dev  —— `web/server.py` 只读预览数据面（读 runs/ 真实产物，无鉴权与写入）
     · demo —— `web/demo/*.json` 静态样例（无需任何服务即可开页）
   纪律（FR-058）：视图只消费本层给的对象，不自己读文件、不自己算判定/测量结论。
   ========================================================================== */
import { videoName } from "./format.js";
import { LANG } from "./i18n.js?v=20261028a";

const HEALTH = "/api/health";   // 站点根绝对路径（页面在 /web/ 下，相对路径会解析成 /web/api/...）
const DEMO = new URL("../demo/", import.meta.url);

/** 后端错误：code 与 message 都由服务端按语言协商给出，页面直接展示 message */
export class ApiError extends Error {
  constructor({ code, message, status, requestId, path }) {
    super(message || code || "request failed");
    this.name = "ApiError";
    this.code = code || "unknown";
    this.status = status || 0;
    this.requestId = requestId || "";
    this.path = path || "";
  }
}

const _STORE_KEY = "__VIDEO ARTS_API_STORE__";
export const Store = (globalThis[_STORE_KEY] ||= {
  mode: "unknown",          // api | dev | demo
  origin: "",               // 数据面地址
  session: null,            // {user, tenant, role, lang, capabilities}（api 模式）
  tasks: [],
  task: null,               // 当前任务详情（含包/日志/报告）
  taskLang: "",             // 该详情是按哪个界面语言取的（切语言要重取）
  packs: null,
  packsPayload: null,
  notes: [],
  errors: [],
  updatedAt: null,
  lastError: null,
});

// 语言头与界面语言严格对齐：服务端按 Accept-Language 协商错误消息等文案，
// 若交给浏览器默认，切到 EN 后仍会收到中文报错（FR-032/034）。
const HEADERS = () => ({ "X-Panoptes-Client": "web", "Accept-Language": LANG });

export async function req(path, { method = "GET", body, form, timeout = 20000, raw = false, headers = {} } = {}) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeout);
  try {
    const init = { method, signal: ctrl.signal, cache: "no-store", credentials: "same-origin", headers: { ...HEADERS(), ...headers } };
    if (form) init.body = form;                       // FormData：浏览器自带 boundary，不能手写 Content-Type
    else if (body !== undefined) {
      init.headers["Content-Type"] = "application/json";
      init.body = JSON.stringify(body);
    }
    let r;
    try {
      r = await fetch(path, init);
    } catch (e) {
      throw new ApiError({
        code: "unreachable", status: 0, path,
        message: LANG === "en"
          ? `Cannot reach the data plane (${e && e.message ? e.message : e})`
          : `无法连接数据面（${e && e.message ? e.message : e}）`,
      });
    }
    const rid = r.headers.get("X-Request-Id") || "";
    if (raw) {
      if (!r.ok) throw new ApiError({ code: "http_" + r.status, message: `HTTP ${r.status}`, status: r.status, requestId: rid, path });
      return r;
    }
    let data = null;
    try { data = await r.json(); } catch { /* 无体或非 JSON */ }
    if (!r.ok) {
      const err = (data && data.error) || {};
      throw new ApiError({
        code: err.code || "http_" + r.status,
        message: err.detail_zh || err.detail_en || err.message || `HTTP ${r.status}`,
        detailZh: err.detail_zh || "",
        detailEn: err.detail_en || "",
        details: err.details || null,
        status: r.status,
        requestId: err.request_id || rid,
        path,
      });
    }
    return data;
  } finally {
    clearTimeout(timer);
  }
}

export async function getJson(url, { timeout = 8000 } = {}) {
  const r = await fetch(url, { cache: "no-store", credentials: "same-origin", signal: AbortSignal.timeout(timeout) });
  if (!r.ok) throw new Error(`HTTP ${r.status}`);
  return r.json();
}

/** 检索空间视图底图（spec 010）：只读投影，不在前端重算坐标。 */
export async function getIndexSpace() {
  return req("/api/index/space", { timeout: 20000 });
}

/** 查询点亮：与 /api/search 同源打分，额外返回每条记录的余弦与查询落位。 */
export async function searchSpace(payload) {
  return req("/api/search/space", { method: "POST", body: payload, timeout: 60000 });
}

/** 探测数据面；失败则退回静态样例（两条路径都在页面上写明，不静默） */
export async function boot() {
  Store.errors = [];
  try {
    const h = await getJson(HEALTH, { timeout: 4000 });
    if (h && h.platform) {
      Store.mode = "api";
      Store.origin = h.origin || location.origin;
      Store.notes = h.notes || [];
      Store.updatedAt = new Date().toISOString();
      Store.session = await session().catch(() => null);
      return Store.mode;
    }
    if (h && h.ok) {
      Store.mode = "dev";
      Store.origin = h.origin || "";
      Store.notes = h.notes || [];
      Store.updatedAt = new Date().toISOString();
      return Store.mode;
    }
    throw new Error("health not ok");
  } catch (e) {
    Store.mode = "demo";
    Store.lastError = String(e && e.message ? e.message : e);
    Store.notes = [
      "未连上数据面（平台后端或 web/server.py 均未运行），已退回设计目录的静态样例数据。",
      "样例数据 = jilin 真实 L0 + 示例模型层，逐层标注，可直接体验全部页面。",
    ];
  }
  return Store.mode;
}

// ---------------------------------------------------------------------------
// 登录态（仅 api 模式有真值；dev/demo 返回 null，页面据此提示"未接线"）
// ---------------------------------------------------------------------------
export async function session() {
  if (Store.mode !== "api") return null;
  Store.session = await req("/api/auth/session");
  return Store.session;
}

export async function login(username, password) {
  const r = await req("/api/auth/login", { method: "POST", body: { username, password } });
  Store.session = r;
  return r;
}

export async function register(fields) {
  const r = await req("/api/auth/register", { method: "POST", body: fields });
  Store.session = r;
  return r;
}

/** 一次性游客令牌兑换（007）。令牌只能成功使用一次；失败统一为 guest_token_invalid。 */
export async function guestLogin(token) {
  const r = await req("/api/auth/guest", { method: "POST", body: { token } });
  Store.session = r;
  return r;
}

export async function logout() {
  try { await req("/api/auth/logout", { method: "POST" }); } finally { Store.session = null; }
}

export async function updatePrefs(patch) {
  const r = await req("/api/auth/prefs", { method: "PATCH", body: patch });
  if (Store.session) Store.session.lang = r.lang;
  return r;
}

// ---------------------------------------------------------------------------
// 任务与产物（三种模式同形状）
// ---------------------------------------------------------------------------
export async function listTasks({ force = false } = {}) {
  if (Store.tasks.length && !force) return Store.tasks;
  const url = Store.mode === "demo" ? new URL("tasks.json", DEMO).href : "/api/tasks";
  const data = await getJson(url);
  Store.tasks = data.tasks || [];
  if (data.notes) Store.notes = [...Store.notes, ...data.notes];
  Store.updatedAt = new Date().toISOString();
  return Store.tasks;
}

export async function getTask(id, { force = false } = {}) {
  // 语言必须走 `?lang=`，不能只靠 Accept-Language：服务端协商顺序是
  // `?lang=` > 账号偏好 > 租户默认 > Accept-Language，切语言后账号偏好
  // 还没写回（updatePrefs 是异步的）时会读到旧语言的报告版本。
  if (Store.task && Store.task.id === id && Store.taskLang === LANG && !force) {
    return Store.task;
  }
  const url = Store.mode === "demo"
    ? new URL(`task-${id}.json`, DEMO).href
    : `/api/tasks/${encodeURIComponent(id)}?lang=${encodeURIComponent(LANG)}`;
  const data = await getJson(url, { timeout: 15000 });
  Store.task = data;
  Store.taskLang = LANG;
  return data;
}

export async function getPacksPayload({ force = false } = {}) {
  if (Store.packsPayload && !force) return Store.packsPayload;
  const url = Store.mode === "demo" ? new URL("packs.json", DEMO).href : "/api/packs";
  try {
    const data = await getJson(url);
    Store.packsPayload = data;
    Store.packs = data.packs || [];
    // 服务端在 notes 里写了"读不到场景包的原因"，必须带到界面（丢掉它就等于把原因藏了）
    if (data.notes) Store.notes = [...Store.notes, ...data.notes];
  } catch (e) {
    Store.packsPayload = { packs: [], can_write: false, audit: [], notes: [`packs: ${e.message}`] };
    Store.packs = [];
    Store.errors.push(`packs: ${e.message}`);
  }
  return Store.packsPayload;
}

export async function listPacks({ force = false } = {}) {
  const d = await getPacksPayload({ force });
  return d.packs || [];
}

/** 观测数据（双速通道）：api/dev 由数据面聚合逐窗时延与模型；demo 用静态快照 */
export async function getObservability({ force = false } = {}) {
  const url = Store.mode === "demo" ? new URL("observability.json", DEMO).href : "/api/observability";
  try {
    return await getJson(url);
  } catch (e) {
    Store.errors.push(`observability: ${e.message}`);
    // 兜底形状必须与数据面真实形状一致（含 by_prompt / models_used），否则界面要写两套取值逻辑
    return { samples: [], by_prompt: [], by_channel: [], models_used: [],
             window: "未知（数据面不可用）", notes: [] };
  }
}

// -- 平台写入能力（仅 api 模式）------------------------------------------------
export const canWrite = () => Store.mode === "api";

export async function listVideos({ mediaKind = "video" } = {}) {
  const d = await req(`/api/videos?media_kind=${encodeURIComponent(mediaKind)}`);
  return d.videos || [];
}

/** 上传卫星/航拍栅格（016 平台图像入口）；返回媒体行（含尺寸/CRS 元数据）。 */
export function uploadImage(file, { onProgress } = {}) {
  const form = new FormData();
  form.append("file", file);
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/superpod/images");
    xhr.withCredentials = true;
    xhr.setRequestHeader("X-Panoptes-Client", "web");
    xhr.upload.onprogress = (e) => {
      if (onProgress && e.lengthComputable) onProgress(Math.round((e.loaded / e.total) * 100));
    };
    xhr.onload = () => {
      let data = null;
      try { data = JSON.parse(xhr.responseText); } catch { /* 忽略 */ }
      if (xhr.status >= 200 && xhr.status < 300) {
        resolve(Object.assign({}, data.media, { notes: data.notes || [] }));
      } else {
        reject(new ApiError({
          code: (data && data.error && data.error.code) || "http_" + xhr.status,
          message: (data && data.error && data.error.message) || `HTTP ${xhr.status}`,
          status: xhr.status,
          requestId: data && data.error ? data.error.request_id : "",
        }));
      }
    };
    xhr.onerror = () => reject(new ApiError({
      code: "unreachable",
      message: LANG === "en" ? "Upload interrupted: the data plane is unreachable" : "上传中断：无法连接数据面",
    }));
    xhr.send(form);
  });
}

export function uploadVideo(file, { onProgress, onResume } = {}) {
  // 062：大文件自动分片（断点续传）；小文件保持单请求（下方原路径零变化）。
  if (file.size > CHUNK_THRESHOLD) return uploadVideoChunked(file, { onProgress, onResume });
  const form = new FormData();
  form.append("file", file);
  // 进度只在浏览器支持 XHR 上传事件时可得；fetch 无上传进度，故这里用 XHR（仍走同一端点）
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", "/api/videos");
    xhr.withCredentials = true;
    xhr.setRequestHeader("X-Panoptes-Client", "web");
    xhr.upload.onprogress = (e) => {
      if (onProgress && e.lengthComputable) onProgress(Math.round((e.loaded / e.total) * 100));
    };
    xhr.onload = () => {
      let data = null;
      try { data = JSON.parse(xhr.responseText); } catch { /* 忽略 */ }
      if (xhr.status >= 200 && xhr.status < 300) {
        // 服务端的上传说明（例如"时长取自 ffprobe 解码实测"）必须带到界面，不能丢
        resolve(Object.assign({}, data.video, { notes: data.notes || [] }));
      }
      else reject(new ApiError({
        code: (data && data.error && data.error.code) || "http_" + xhr.status,
        message: (data && data.error && data.error.message) || `HTTP ${xhr.status}`,
        status: xhr.status,
      }));
    };
    xhr.onerror = () => reject(new ApiError({
      code: "unreachable",
      message: LANG === "en" ? "Upload interrupted: the data plane is unreachable" : "上传中断：无法连接数据面",
    }));
    xhr.send(form);
  });
}

export const deleteVideo = (id) => req(`/api/videos/${encodeURIComponent(id)}`, { method: "DELETE" });

// ---- 062：分片上传（>64MiB 自动走分片；断点续传 + 逐片重试）----
// 契约：specs/062-large-upload-16-sources/contracts/chunked-upload.md。
// 小文件保持原单请求路径（零变化）；所有入口经 uploadVideo 自动路由。
const CHUNK_THRESHOLD = 64 * 1024 * 1024;
const RESUME_KEY = "panoptes.upload.resume";

function _readResume(file) {
  try {
    const raw = JSON.parse(localStorage.getItem(RESUME_KEY) || "null");
    if (raw && raw.name === file.name && raw.size === file.size
        && raw.lastModified === file.lastModified) return raw;
  } catch { /* 损坏即弃 */ }
  return null;
}
function _writeResume(file, sess) {
  try {
    localStorage.setItem(RESUME_KEY, JSON.stringify({
      id: sess.id, name: file.name, size: file.size, lastModified: file.lastModified,
    }));
  } catch { /* 隐私模式等场景不可写则放弃跨刷新续传 */ }
}
function _clearResume() {
  try { localStorage.removeItem(RESUME_KEY); } catch { /* ignore */ }
}

/** 单片 PUT（原始字节，非 multipart）；XHR 才有上传进度。 */
function _putChunk(uploadId, index, blob, onProgress) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("PUT", `/api/videos/uploads/${encodeURIComponent(uploadId)}/chunks/${index}`);
    xhr.withCredentials = true;
    for (const [k, v] of Object.entries(HEADERS())) xhr.setRequestHeader(k, v);
    xhr.setRequestHeader("Content-Type", "application/octet-stream");
    xhr.upload.onprogress = (e) => {
      if (onProgress && e.lengthComputable) onProgress(Math.round((e.loaded / e.total) * 100));
    };
    xhr.onload = () => {
      let data = null;
      try { data = JSON.parse(xhr.responseText); } catch { /* 忽略 */ }
      if (xhr.status >= 200 && xhr.status < 300) resolve(data || {});
      else reject(new ApiError({
        code: (data && data.error && data.error.code) || "http_" + xhr.status,
        message: (data && data.error && data.error.message) || `HTTP ${xhr.status}`,
        status: xhr.status,
      }));
    };
    xhr.onerror = () => reject(new ApiError({
      code: "unreachable",
      message: LANG === "en" ? "Upload interrupted: the data plane is unreachable" : "上传中断：无法连接数据面",
    }));
    xhr.send(blob);
  });
}

/** 分片上传：init（或续传旧会话）→ 逐片 PUT（3 次重试 + 状态对齐）→ complete。 */
export async function uploadVideoChunked(file, { onProgress, onResume } = {}) {
  let sess = null;
  const saved = _readResume(file);
  if (saved) {
    try {
      const st = await req(`/api/videos/uploads/${encodeURIComponent(saved.id)}`, { timeout: 15000 });
      if (st.upload && st.upload.status === "uploading" && st.upload.total_size === file.size) {
        sess = st.upload;
        if (onResume) onResume(sess);
      }
    } catch { /* 会话不存在/过期则重新发起 */ }
  }
  if (!sess) {
    const init = await req("/api/videos/uploads", {
      method: "POST", body: { filename: file.name, total_size: file.size }, timeout: 20000,
    });
    sess = init.upload;
    _writeResume(file, sess);
  }
  const chunkSize = sess.chunk_size;
  const totalChunks = sess.total_chunks;
  const received = new Set(sess.received_chunks || []);
  const report = () => { if (onProgress) onProgress(Math.round((received.size / totalChunks) * 100)); };
  report();
  for (let i = 0; i < totalChunks; i += 1) {
    if (received.has(i)) continue;
    const start = i * chunkSize;
    const blob = file.slice(start, Math.min(file.size, start + chunkSize));
    let ok = false;
    let lastErr = null;
    for (let attempt = 0; attempt < 3 && !ok; attempt += 1) {
      try {
        const r = await _putChunk(sess.id, i, blob, (pct) => {
          if (onProgress) onProgress(Math.round(((received.size + pct / 100) / totalChunks) * 100));
        });
        (r.received_chunks || []).forEach((x) => received.add(x));
        ok = true;
      } catch (e) {
        lastErr = e;
        // 终态/限额类错误不可重试，直接上抛（服务端消息已双语）。
        if (e.status === 404 || e.status === 410 || e.status === 413
            || e.code === "too_many_uploads") throw e;
        await new Promise((r) => setTimeout(r, 500 * Math.pow(3, attempt)));
        // 对齐状态：上一次尝试可能已成功落盘。
        try {
          const st = await req(`/api/videos/uploads/${encodeURIComponent(sess.id)}`, { timeout: 15000 });
          (st.upload.received_chunks || []).forEach((x) => received.add(x));
          if (received.has(i)) ok = true;
        } catch { /* 状态也拿不到则按失败重试 */ }
      }
    }
    if (!ok) throw lastErr || new ApiError({ code: "unreachable", message: "chunk upload failed" });
    report();
  }
  // complete 含装配 + 归一化，大文件可能数分钟（NFR-002）：给足 30 分钟。
  const done = await req(`/api/videos/uploads/${encodeURIComponent(sess.id)}/complete`, {
    method: "POST", body: {}, timeout: 1800000,
  });
  _clearResume();
  return Object.assign({}, done.video, { notes: done.notes || [] });
}

export async function submitTask(payload) {
  const d = await req("/api/tasks", { method: "POST", body: payload, timeout: 30000 });
  return d.task;
}

export async function cancelTask(id) {
  return req(`/api/tasks/${encodeURIComponent(id)}/cancel`, { method: "POST" });
}

/** 删除历史任务（服务端同时清理产物/台账；任务运行中会被拒绝，需先取消） */
export async function deleteTask(id) {
  const d = await req(`/api/tasks/${encodeURIComponent(id)}`, { method: "DELETE" });
  Store.tasks = (Store.tasks || []).filter((t) => t.id !== id);
  if (Store.task && Store.task.id === id) Store.task = null;
  return d;
}

export const artifactUrl = (id, name) =>
  `/api/tasks/${encodeURIComponent(id)}/artifact/${encodeURIComponent(name)}`;

// -- API Key（US3）------------------------------------------------------------
export async function listKeys() {
  const d = await req("/api/keys");
  return d.keys || [];
}
export const createKey = (label) => req("/api/keys", { method: "POST", body: { label } });
export const revokeKey = (id) => req(`/api/keys/${encodeURIComponent(id)}`, { method: "DELETE" });

// -- 模型配置（003 §7）--------------------------------------------------------
export async function getModelPresets() {
  return req("/api/model/presets");
}
export async function getModelConfig() {
  return req("/api/model/config");
}
export const saveModelConfig = (cfg) => req("/api/model/config", { method: "PUT", body: cfg });
export const clearModelConfig = () => req("/api/model/config", { method: "DELETE" });
/** 恢复某一历史版本的配置（密钥密文原样回写，平台不解密、不回显） */
export const restoreModelConfig = (historyId) =>
  req("/api/model/config/restore", { method: "POST", body: { history_id: historyId } });
/** 连通性自测：真实发起 1 次极小调用（会略微产生费用），页面必须把这一点写出来 */
export const testModel = (cfg) => req("/api/model/test", { method: "POST", body: cfg, timeout: 90000 });
export const listAvailableModels = (q) => {
  const p = new URLSearchParams(Object.entries(q || {}).filter(([, v]) => v !== undefined && v !== null && v !== ""));
  return req(`/api/model/available?${p.toString()}`, { timeout: 30000 });
};
/** 具体模型目录（DSH 式选模型）：各可用档案 × 网关实时 /models，服务端短缓存 */
export const getModelCatalog = () => req("/api/model/catalog", { timeout: 30000 });

// -- 多模型档案（007）--------------------------------------------------------
export const listModelProfiles = (scope = "user") =>
  req(`/api/model/profiles${scope === "system" ? "?scope=system" : ""}`);
export const createModelProfile = (profile) =>
  req("/api/model/profiles", { method: "POST", body: profile });
export const updateModelProfile = (id, profile) =>
  req(`/api/model/profiles/${encodeURIComponent(id)}`, { method: "PUT", body: profile });
export const deleteModelProfile = (id) =>
  req(`/api/model/profiles/${encodeURIComponent(id)}`, { method: "DELETE" });
/** 测试会真实调用快/强模型各一次（有微不足道的费用），页面必须写明 */
export const testModelProfile = (id) =>
  req(`/api/model/profiles/${encodeURIComponent(id)}/test`, { method: "POST", timeout: 120000 });
export const activateModelProfile = (id) =>
  req(`/api/model/profiles/${encodeURIComponent(id)}/activate`, { method: "POST" });

/** 逐笔模型调用台账（007） */
export async function taskCalls(taskId) {
  return req(`/api/tasks/${encodeURIComponent(taskId)}/calls`);
}

// -- 管理员（平台管理员角色）--------------------------------------------------
export const adminGetModel = () => req("/api/admin/model");
export const adminSaveModel = (cfg) => req("/api/admin/model", { method: "PUT", body: cfg });
export const adminImportLocal = () => req("/api/admin/model/import-local", { method: "POST" });
export const adminTestModel = (cfg) => req("/api/admin/model/test", { method: "POST", body: cfg, timeout: 90000 });
/** 立刻做一次「库 + 加密密钥」的一致性快照（两者必须成对） */
export const adminBackupVault = (note = "") =>
  req("/api/admin/vault/backup", { method: "POST", body: { note } });

// -- 游客一次性令牌（007，platform_admin）------------------------------------
export async function adminListGuestTokens() {
  const d = await req("/api/admin/guest-tokens");
  return d.tokens || [];
}
export const adminCreateGuestToken = (label = "", ttlHours = 24) =>
  req("/api/admin/guest-tokens", { method: "POST", body: { label, ttl_hours: ttlHours } });
export const adminRevokeGuestToken = (id) =>
  req(`/api/admin/guest-tokens/${encodeURIComponent(id)}/revoke`, { method: "POST" });

// -- 邀请凭证（056 US4 / FR-023，platform_admin）------------------------------
/** 邀请列表：整包返回 `{invites, note}`（与 adminAudit 同一口径：note 是服务端
 *  「只存哈希、完整令牌仅签发时出现一次」的声明，不能丢）。status ∈ active/used/revoked/expired。 */
export async function adminListInvites() {
  const d = await req("/api/admin/invites");
  return { invites: (d && d.invites) || [], note: (d && d.note) || "" };
}
/** 签发邀请：body {tenant_id?, role?(member|tenant_admin，默认 member), label?, expires_hours?(1–168，默认 24)}。
 *  完整 token **仅此次响应返回**（服务端只存哈希），页面必须一次性展示、不落任何持久存储。 */
export const adminIssueInvite = (payload) =>
  req("/api/admin/invites", { method: "POST", body: payload });
export const adminRevokeInvite = (id) =>
  req(`/api/admin/invites/${encodeURIComponent(id)}/revoke`, { method: "POST" });

export async function adminListUsers() {
  const d = await req("/api/admin/users");
  return d.users || [];
}
export const adminCreateUser = (u) => req("/api/admin/users", { method: "POST", body: u });
export const adminUpdateUser = (id, patch) =>
  req(`/api/admin/users/${encodeURIComponent(id)}`, { method: "PATCH", body: patch });

export async function adminListTenants() {
  const d = await req("/api/admin/tenants");
  return d.tenants || [];
}
export const adminUpdateTenant = (id, patch) =>
  req(`/api/admin/tenants/${encodeURIComponent(id)}`, { method: "PATCH", body: patch });

/** 审计：**整包返回** `{entries, actions, note}`。
 *
 * 为什么不只回 entries：服务端还给了 `actions`（action 全集）与 `note`（追加式不可改的声明）。
 * 只回 entries 会让页面被迫从"当前这几条"去推筛选选项——条目数小于全集时下拉会缺项，
 * 那种缺失不会报错，只会让管理员以为"没有这类操作"。
 */
export async function adminAudit({ limit = 100, action = "" } = {}) {
  const p = new URLSearchParams({ limit: String(limit) });
  if (action) p.set("action", action);
  const d = await req(`/api/admin/audit?${p.toString()}`);
  return {
    entries: Array.isArray(d) ? d : (d.entries || []),
    actions: (d && d.actions) || [],
    note: (d && d.note) || "",
  };
}

/** 平台设置：服务端形状是 `{settings:{…}}`，这里解一层包装，页面直接拿设置本体 */
export async function adminGetSettings() {
  const d = await req("/api/admin/settings");
  return (d && d.settings) || d || {};
}
export const adminSaveSettings = (patch) => req("/api/admin/settings", { method: "PATCH", body: patch });

// ---------------------------------------------------------------------------
/** 媒体地址：走数据面代理（带 Range）；demo 用包里的相对路径 */
export function mediaUrl(task) {
  if (!task) return "";
  if (Store.mode !== "demo") return `/api/media/${encodeURIComponent(task.id)}`;
  const uri = task.video?.uri || task.pkg?.video?.uri || "";
  if (!uri) return "";
  return uri.startsWith("/") ? uri : `/${uri}`;
}

export function framesBase(task) {
  if (Store.mode !== "demo") return `/api/media/${encodeURIComponent(task.id)}/frames/`;
  return `/runs/${encodeURIComponent(task.id)}/frames/`;   // demo 模式的证据帧若不在仓库里就由 onerror 兜底
}

/** 顶部横幅：把"数据从哪来、哪些是示例"讲清楚（FR-074）
 *
 * 三种模式的横幅**必须不同**：api 模式的数据来自平台后端（真实、有鉴权、有租户），
 * dev 模式是只读预览（无鉴权），demo 模式全是静态样例。共用一句话会让用户以为
 * "平台数据没登录也能看"或者反过来以为"登录了却还是样例数据"。
 */
export function banner(pkg) {
  const sampleLayers = pkg ? Object.entries(pkg.layers || {}).filter(([, v]) => v.state === "sample").length : 0;
  if (Store.mode === "demo") return { tone: "", kind: "demo", text: "common.banner.demo" };
  if (sampleLayers) return { tone: "warn", kind: "sample", text: "common.banner.sample", n: sampleLayers };
  if (!Store.tasks.length) {
    return Store.mode === "api"
      ? { tone: "warn", kind: "nodata", text: "common.banner.noTask" }
      : { tone: "warn", kind: "nodata", text: "common.banner.noData" };
  }
  return Store.mode === "api"
    ? { tone: "ok", kind: "platform", text: "common.banner.platform" }
    : { tone: "ok", kind: "auth", text: "common.banner.authMissing" };
}

export function statusLabel(status) {
  return {
    // 产物口径（跑完之后的结论质量）
    completed: "tasks.status.completed",
    partial: "tasks.status.partial",
    l0_only: "tasks.status.l0Only",
    failed: "tasks.status.failed",
    // 生命周期口径：还没有产物时，摘要里的 status 就是它（服务端不会编造结论）
    queued: "tasks.status.queued",
    running: "tasks.status.running",
    canceled: "tasks.status.canceled",
  }[status] || "common.none";
}

/** 生命周期状态（平台任务）→ i18n key；预览数据面没有生命周期，返回空串 */
export function lifecycleLabel(status) {
  return {
    queued: "task.life.queued",
    running: "task.life.running",
    succeeded: "task.life.succeeded",
    failed: "task.life.failed",
    canceled: "task.life.canceled",
  }[status] || "";
}

export { videoName };

/* ============================================================================
   对话式主控台（005 S2/S3）
   —— 会话、消息、产出卡、处置、报告追加、证据导出、场景包启停
   ========================================================================== */
export async function listConversations() {
  if (Store.mode !== "api") return [];
  const d = await req("/api/conversations");
  return d.conversations || [];
}

export async function createConversation(title = "") {
  return req("/api/conversations", { method: "POST", body: { title } });
}

export async function getConversation(id) {
  return req(`/api/conversations/${encodeURIComponent(id)}`);
}

export async function patchConversation(id, patch) {
  return req(`/api/conversations/${encodeURIComponent(id)}`, { method: "PATCH", body: patch });
}

export async function deleteConversation(id) {
  return req(`/api/conversations/${encodeURIComponent(id)}`, { method: "DELETE" });
}

export async function postMessage(convId, payload) {
  return req(`/api/conversations/${encodeURIComponent(convId)}/messages`, {
    method: "POST", body: payload, timeout: 60000,
  });
}

export async function answerMessage(convId, messageId, payload) {
  return req(`/api/conversations/${encodeURIComponent(convId)}/messages/${encodeURIComponent(messageId)}/answer`, {
    method: "POST", body: payload,
  });
}

/** 011/012 统一 Agent：深推理与带视频的智能分析异步受理（立即返回 202 进对话看实时步骤），其他保持同步兼容。 */
export async function agentChat(payload, { asyncDeep = false, asyncVideo = false } = {}) {
  const hasVideo = Array.isArray(payload?.video_ids) && payload.video_ids.length > 0;
  const mode = String(payload?.mode || "auto").toLowerCase();
  const useAsync = Boolean(payload?.respond_async)
    || (asyncDeep && mode === "deep")
    || (asyncVideo && hasVideo && ["auto", "analysis", "deep", ""].includes(mode));
  return req("/api/agent/chat", {
    method: "POST", body: payload, timeout: useAsync ? 30000 : 330000,
    headers: useAsync ? { Prefer: "respond-async", "Idempotency-Key": crypto.randomUUID() } : {},
  });
}

const runPath = (runId, suffix = "") => `/api/agent/runs/${encodeURIComponent(runId)}${suffix}`;
export const getReasoningPlan = (runId) => req(runPath(runId, "/plan"));
export const getReasoningTrace = (runId) => req(runPath(runId, "/trace?include_rounds=true"));
export const getReasoningEvents = (runId, after = 0) => req(runPath(runId, `/events?after_seq=${after}`));
export const getReasoningAnswer = (runId, version) => req(runPath(runId, `/answers/${version}`));
export const listReasoningArtifacts = (runId) => req(runPath(runId, "/artifacts"));
export const getReasoningArtifactContent = (artifactId, version = "") =>
  req(`/api/agent/artifacts/${encodeURIComponent(artifactId)}/content${version ? `?artifact_version=${encodeURIComponent(version)}` : ""}`);
export function getVideoHudBoxes(videoId, { times = [], tStart = null, tEnd = null, maxFrames = 16 } = {}) {
  const sp = new URLSearchParams();
  if (Array.isArray(times) && times.length) sp.set("times", times.map((x) => Number(x).toFixed(2)).join(","));
  if (tStart != null) sp.set("t_start", String(tStart));
  if (tEnd != null) sp.set("t_end", String(tEnd));
  if (maxFrames) sp.set("max_frames", String(maxFrames));
  const qs = sp.toString();
  return req(`/api/videos/${encodeURIComponent(videoId)}/hud-boxes${qs ? `?${qs}` : ""}`);
}
export const renderAgentRunHudVideo = (runId, body = {}) =>
  req(runPath(runId, "/hud-video"), { method: "POST", body, timeout: 120000 });
export const cancelReasoningRun = (runId) => req(runPath(runId, "/cancel"), {
  method: "POST", body: {}, headers: { "Idempotency-Key": crypto.randomUUID() },
});
export const correctReasoningRun = (runId, payload) => req(runPath(runId, "/corrections"), {
  method: "POST", body: payload, headers: { "Idempotency-Key": crypto.randomUUID() }, timeout: 30000,
});
export const createReasoningReport = (runId, payload) => req(runPath(runId, "/reports"), {
  method: "POST", body: payload, headers: { "Idempotency-Key": crypto.randomUUID() }, timeout: 30000,
});
export const sendReasoningFeedback = (runId, payload) => req(runPath(runId, "/feedback"), {
  method: "POST", body: payload, headers: { "Idempotency-Key": crypto.randomUUID() },
});

export async function confirmAgentPlan(planId, token, modelProfileId = "") {
  return req(`/api/agent/plans/${encodeURIComponent(planId)}/confirm`, {
    method: "POST", body: { token, model_profile_id: modelProfileId }, timeout: 60000,
  });
}

export async function getTaskAgentRun(taskId) {
  if (Store.mode !== "api") return { run: null };
  return req(`/api/agent/tasks/${encodeURIComponent(taskId)}/run`, { timeout: 8000 });
}

export async function getAgentRun(runId) {
  return req(`/api/agent/runs/${encodeURIComponent(runId)}`);
}

export async function getDeploymentProfile() {
  return req("/api/agent/deployment", { timeout: 8000 });
}

export async function listAgentCapabilities() {
  return req("/api/agent/capabilities", { timeout: 8000 });
}

export async function listAgentParity() {
  return req("/api/agent/parity", { timeout: 8000 });
}

/** 011 预警队列：高风险/低置信度必须进入人工复核。 */
export async function listAlerts({ review = false, status = "", queue = "" } = {}) {
  if (Store.mode !== "api") return { alerts: [] };
  const q = new URLSearchParams();
  if (review) q.set("review", "1");
  if (status) q.set("status", status);
  if (queue) q.set("queue", queue);
  return req(`/api/alerts${q.toString() ? `?${q}` : ""}`, { timeout: 8000 });
}

export async function transitionAlert(alertId, status, note = "") {
  return req(`/api/alerts/${encodeURIComponent(alertId)}/transition`, {
    method: "POST", body: { status, note },
  });
}

export async function alertFeedback(alertId, verdict, note = "") {
  return req(`/api/alerts/${encodeURIComponent(alertId)}/feedback`, {
    method: "POST", body: { verdict, note },
  });
}

/** 011 证据/Claim 读取（报告/工作台抽屉）。 */
export async function listEvidence(taskId) {
  if (Store.mode !== "api") return { observations: [] };
  return req(`/api/evidence?task_id=${encodeURIComponent(taskId)}`, { timeout: 8000 });
}

export async function listClaims(taskId) {
  if (Store.mode !== "api") return { claims: [] };
  return req(`/api/claims?task_id=${encodeURIComponent(taskId)}`, { timeout: 8000 });
}

export async function investigate(payload) {
  if (Store.mode !== "api") return { status: "unavailable", reason: "dev_mode" };
  return req("/api/agent/investigate", { method: "POST", body: payload, timeout: 120000 });
}

export async function proposeAgentAction(action, payload) {
  return req("/api/agent/actions", { method: "POST", body: { action, payload }, timeout: 20000 });
}

export async function confirmAgentAction(requestId, token) {
  return req(`/api/agent/actions/${encodeURIComponent(requestId)}/confirm`, {
    method: "POST", body: { token }, timeout: 60000,
  });
}

export async function listEvents() {
  if (Store.mode !== "api") return [];
  const d = await req("/api/events");
  return d.events || [];
}

/** 004 检索：文本查询。dev/demo 数据面没有检索 API，调用方必须显式降级。 */
export async function searchRecords(payload) {
  return req("/api/search", { method: "POST", body: payload, timeout: 20000 });
}

/** 004 能力声明：决定哪些入口可用、哪些必须标注不可用。 */
export async function searchCapabilities() {
  return req("/api/search/capabilities", { timeout: 8000 });
}

/** 004 索引状态：expected/indexed/pending/failed，用于诚实展示索引新鲜度。 */
export async function indexStatus(taskId) {
  return req(`/api/index/status?task_id=${encodeURIComponent(taskId)}`);
}

/** 004 P2/P3：任意视频入库（抽帧+视觉编码）。返回 202 后需轮询状态。 */
export async function indexVideo(videoId) {
  return req(`/api/videos/${encodeURIComponent(videoId)}/index`, { method: "POST", timeout: 15000 });
}

export async function videoIndexStatus(videoId) {
  return req(`/api/videos/${encodeURIComponent(videoId)}/index`, { timeout: 8000 });
}

export async function setDisposition(taskId, eventId, action, note = "") {
  return req(`/api/tasks/${encodeURIComponent(taskId)}/events/${encodeURIComponent(eventId)}/disposition`, {
    method: "POST", body: { action, note },
  });
}

export async function appendReport(taskId, title, payload) {
  return req(`/api/tasks/${encodeURIComponent(taskId)}/report/append`, {
    method: "POST", body: { kind: "table", title, payload },
  });
}

export function evidenceExportUrl(taskId) {
  return `/api/tasks/${encodeURIComponent(taskId)}/export/evidence`;
}

export async function updatePack(packId, enabledTypes) {
  return req(`/api/packs/${encodeURIComponent(packId)}`, {
    method: "PATCH", body: { enabled_types: enabledTypes },
  });
}

/** 场景包启停（api 模式才有后端；dev/demo 只读） */
export const canConfigurePacks = () => Store.mode === "api";

/** 会话进行中轮询间隔（ms）：只在有 queued/running 任务时轮询 */
export const CHAT_POLL_MS = 2000;

export async function rerunTask(taskId) {
  const d = await req(`/api/tasks/${encodeURIComponent(taskId)}/rerun`, { method: "POST", timeout: 30000 });
  return d.task;
}

/* ---------- 016 并行分析（superpod） ---------- */
export async function listSuperpodRuns({ limit = 50 } = {}) {
  const data = await req(`/api/superpod/runs?limit=${encodeURIComponent(limit)}`, { timeout: 15000 });
  return data.runs || [];
}

/** 受理一次并行分析（视频或已上传的影像）；返回 202 受理摘要。 */
export function createSuperpodRun(payload) {
  return req("/api/superpod/runs", { method: "POST", body: payload, timeout: 30000 });
}

export async function getSuperpodRun(runId) {
  return req(`/api/superpod/runs/${encodeURIComponent(runId)}`, { timeout: 15000 });
}

export async function getSuperpodTasks(runId, { limit = 200, offset = 0 } = {}) {
  return req(`/api/superpod/runs/${encodeURIComponent(runId)}/tasks?limit=${limit}&offset=${offset}`,
    { timeout: 20000 });
}

export async function getSuperpodCoverage(runId) {
  return req(`/api/superpod/runs/${encodeURIComponent(runId)}/coverage`, { timeout: 15000 });
}

export async function getSuperpodBaseline(runId) {
  return req(`/api/superpod/runs/${encodeURIComponent(runId)}/baseline`, { timeout: 15000 });
}

export async function getSuperpodCapabilities() {
  return req("/api/superpod/capabilities", { timeout: 15000 });
}

export async function cancelSuperpodRun(runId) {
  return req(`/api/superpod/runs/${encodeURIComponent(runId)}/cancel`, { method: "POST", body: {} });
}

/* ---------- 055 区域多路（regions）：登记 / 拓扑 / 标定 / 时间线 / 案卷 ----------
   契约：specs/055-region-multisource-investigation/contracts/regions-api.md。
   全部双收窄 404、双语错误由服务端给出；本层只封装请求，不重算判定。 */
export async function listRegionGroups({ limit = 50, offset = 0 } = {}) {
  const d = await req(`/api/regions/groups?limit=${encodeURIComponent(limit)}&offset=${encodeURIComponent(offset)}`);
  return d.items || [];
}
export const createRegionGroup = (payload) =>
  req("/api/regions/groups", { method: "POST", body: payload });
export const getRegionGroup = (groupId) =>
  req(`/api/regions/groups/${encodeURIComponent(groupId)}`);
export const updateRegionGroup = (groupId, patch) =>
  req(`/api/regions/groups/${encodeURIComponent(groupId)}`, { method: "PATCH", body: patch });
export const deleteRegionGroup = (groupId) =>
  req(`/api/regions/groups/${encodeURIComponent(groupId)}`, { method: "DELETE" });
export const addRegionCamera = (groupId, payload) =>
  req(`/api/regions/groups/${encodeURIComponent(groupId)}/cameras`, { method: "POST", body: payload });
export const removeRegionCamera = (groupId, cameraId) =>
  req(`/api/regions/groups/${encodeURIComponent(groupId)}/cameras/${encodeURIComponent(cameraId)}`, { method: "DELETE" });
export async function listRegionEdges(groupId) {
  const d = await req(`/api/regions/groups/${encodeURIComponent(groupId)}/edges`);
  return d.items || [];
}
export const createRegionEdge = (groupId, payload) =>
  req(`/api/regions/groups/${encodeURIComponent(groupId)}/edges`, { method: "POST", body: payload });
export const updateRegionEdge = (edgeId, patch) =>
  req(`/api/regions/edges/${encodeURIComponent(edgeId)}`, { method: "PATCH", body: patch });
export const deleteRegionEdge = (edgeId) =>
  req(`/api/regions/edges/${encodeURIComponent(edgeId)}`, { method: "DELETE" });
/** 跨源接力门控：possible/rejected/unknown + trace；未登记边 → unknown（非 rejected）。 */
export const regionReachability = (payload) =>
  req("/api/regions/reachability", { method: "POST", body: payload });
export async function listRegionCalibrations(videoId = "") {
  const qs = videoId ? `?video_id=${encodeURIComponent(videoId)}` : "";
  const d = await req(`/api/regions/calibrations${qs}`);
  return d.items || [];
}
export const createRegionCalibration = (payload) =>
  req("/api/regions/calibrations", { method: "POST", body: payload });
export const updateRegionCalibration = (calibrationId, patch) =>
  req(`/api/regions/calibrations/${encodeURIComponent(calibrationId)}`, { method: "PATCH", body: patch });
/** 墙钟时间线（group_id 或 source_ids）：逐源 alignment 三态；缺拍摄时间显式 unknown。 */
export const regionTimeline = (payload) =>
  req("/api/regions/timeline", { method: "POST", body: payload, timeout: 30000 });
/** 区域案卷只读投影（region-dossier@1）。 */
export const getRegionDossier = (investigationId, groupId = "") =>
  req(`/api/regions/dossier/${encodeURIComponent(investigationId)}${groupId ? `?group_id=${encodeURIComponent(groupId)}` : ""}`);
/** 确定性融合归约（零模型调用）→ {fusion, dossier}。 */
export const fuseRegion = (payload) =>
  req("/api/regions/fuse", { method: "POST", body: payload, timeout: 60000 });
