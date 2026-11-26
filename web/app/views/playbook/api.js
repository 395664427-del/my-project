/* 030 Playbook 前端 API 适配层（读 + harness 写）。
   纪律：
   - 同源 cookie，不把 token 放 URL/日志；
   - 错误按嵌套信封 {error:{code,...}} 抛 ApiError，调用方按 code 渲染；
   - 只有 harness 写操作（指令 / 应用 / 取消）会带 body：写请求统一带
     `Content-Type: application/json` 与 `X-Panoptes-Client: web`；
   - 没有后端时由 playbook.js 回退到示例数据并显示徽章，绝不伪造“已接后端”。
*/

export class ApiError extends Error {
  constructor(code, status, payload) {
    super(code || `http_${status}`);
    this.code = code || `http_${status}`;
    this.status = status;
    this.payload = payload || null;
    this.zh = payload?.error?.detail_zh || payload?.error?.message || "";
    this.en = payload?.error?.detail_en || payload?.error?.message || "";
  }
}

async function request(path, { method = "GET", body = null, headers = {} } = {}) {
  const lang = (document.documentElement.lang || "zh").toLowerCase().startsWith("en") ? "en" : "zh";
  const init = {
    method,
    credentials: "same-origin",
    headers: { Accept: "application/json", "Accept-Language": lang === "en" ? "en" : "zh-CN", ...headers },
  };
  if (body != null) {
    init.headers["Content-Type"] = "application/json";
    init.headers["X-Panoptes-Client"] = "web";
    init.body = JSON.stringify(body);
  }
  const res = await fetch(path, init);
  const text = await res.text();
  let payload = null;
  try { payload = text ? JSON.parse(text) : null; } catch { payload = { raw: text }; }
  if (!res.ok) {
    throw new ApiError(payload?.error?.code || `http_${res.status}`, res.status, payload);
  }
  return payload;
}

export async function listPlaybooks() {
  return request("/api/playbooks?limit=100&include_builtin=true");
}

export async function getPlaybook(flowId, version = "") {
  const q = new URLSearchParams({ view: version ? "version" : "published", include_graph: "true" });
  if (version) q.set("version", version);
  return request(`/api/playbooks/${encodeURIComponent(flowId)}?${q.toString()}`);
}

export async function getVersions(flowId) {
  return request(`/api/playbooks/${encodeURIComponent(flowId)}/versions`);
}

export async function validatePlaybook(flowId) {
  return request(`/api/playbooks/${encodeURIComponent(flowId)}/validate`, {
    method: "POST",
    body: {},
  });
}

export async function getPlaybookText(flowId, lang = "zh") {
  const res = await fetch(`/api/playbooks/${encodeURIComponent(flowId)}/text?lang=${lang}`, {
    credentials: "same-origin",
    headers: { Accept: "text/plain", "Accept-Language": lang },
  });
  if (!res.ok) throw new ApiError(`http_${res.status}`, res.status, null);
  return res.text();
}

/* ---------- harness：一句话改 IR（契约 §7） ---------- */

function flowPath(flowId, suffix = "") {
  return `/api/playbooks/${encodeURIComponent(flowId)}${suffix}`;
}

function jobPath(flowId, jobId, suffix = "") {
  return flowPath(flowId, `/harness/jobs/${encodeURIComponent(jobId)}${suffix}`);
}

/** 创建租户草稿（当前页面不直接调用；留给后续“从技能包新建流程”）。 */
export async function createDraft(packId) {
  return request("/api/playbooks", {
    method: "POST",
    body: { pack_id: packId },
  });
}

/**
 * 发起“一句话改 IR”作业。
 * 契约 §7.0.1：instruction 必填；base_version / base_semantic_hash 防“看着旧稿说新话”。
 * 返回可能是 `{job, poll_after_ms, lang}`，也可能是扁平的作业信封（调用方统一归一）。
 */
export async function startHarness(flowId, { instruction, baseVersion = "", baseSemanticHash = "", scope = "flow" } = {}) {
  const body = { instruction, scope };
  if (baseVersion) body.base_version = baseVersion;
  if (baseSemanticHash) body.base_semantic_hash = baseSemanticHash;
  return request(flowPath(flowId, "/harness/instructions"), { method: "POST", body });
}

/** 读作业状态 / 补丁 / diff（轮询用；只读，不重启阶段）。 */
export async function getHarnessJob(flowId, jobId) {
  const q = new URLSearchParams({ include_ops: "true", include_diff: "true", include_validation: "true" });
  return request(jobPath(flowId, jobId, `?${q.toString()}`));
}

/**
 * 应用补丁并产出新版本（契约 §7.3）。
 * `If-Match` 必须是 job.base_semantic_hash：它是乐观锁，不是可选装饰。
 * 高风险改动需 `confirmHighRisk: true`（与 body.confirm_high_risk 等价）。
 */
export async function applyHarnessJob(flowId, jobId, { confirmHighRisk = false, semanticHash = "" } = {}) {
  const headers = {};
  if (semanticHash) headers["If-Match"] = `"${String(semanticHash).replace(/"/g, "")}"`;
  if (confirmHighRisk) headers["X-Playbook-Confirm"] = "1";
  return request(jobPath(flowId, jobId, "/apply"), {
    method: "POST",
    body: { confirm_high_risk: !!confirmHighRisk },
    headers,
  });
}

/** 取消作业（契约 §7.4）：只停未开始的阶段，已花的钱保留。 */
export async function cancelHarnessJob(flowId, jobId, reason = "") {
  const body = {};
  if (reason) body.reason = reason;
  return request(jobPath(flowId, jobId, "/cancel"), { method: "POST", body });
}

/** 跨版本语义 diff（契约 §7.0.5 同构；当前页面用于手改/回放，暂未接按钮）。 */
export async function getDiff(flowId, from, to) {
  const q = new URLSearchParams({ from, to });
  return request(flowPath(flowId, `/diff?${q.toString()}`));
}
