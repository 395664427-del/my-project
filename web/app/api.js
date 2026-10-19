/* ============================================================================
   数据访问层（唯一允许与后端说话的地方）
   两种模式，同一套数据形状：
     · dev  —— `web/server.py` 提供的本地数据面（读 runs/ 真实产物；003 后端就位后替换本层）
     · demo —— `web/demo/*.json` 静态样例（设计目录的观影包导出，无需数据面即可开页）
   纪律（FR-058）：视图只消费本层给的对象，不自己读文件、不自己算判定/测量结论。
   ========================================================================== */
import { videoName } from "./format.js";

const HEALTH = "/api/health";   // 站点根绝对路径（页面在 /web/ 下，相对路径会解析成 /web/api/...）
const DEMO = new URL("../demo/", import.meta.url);

export const Store = {
  mode: "unknown",          // dev | demo | none
  origin: "",               // 数据面地址（dev）
  tasks: [],
  task: null,               // 当前任务详情（含包/日志/报告）
  packs: null,
  notes: [],
  errors: [],
  updatedAt: null,
  lastError: null,
};

async function getJson(url, { timeout = 8000 } = {}) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeout);
  try {
    const r = await fetch(url, { signal: ctrl.signal, cache: "no-store" });
    if (!r.ok) throw new Error(`HTTP ${r.status}`);
    return await r.json();
  } finally {
    clearTimeout(timer);
  }
}

/** 探测数据面；失败则退回静态样例（两条路径都在页面上写明，不静默） */
export async function boot() {
  Store.errors = [];
  try {
    const h = await getJson(HEALTH, { timeout: 4000 });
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
      "未连上本地数据面（web/server.py 未运行），已退回设计目录的静态样例数据。",
      "样例数据 = jilin 真实 L0 + 示例模型层，逐层标注，可直接体验全部页面。",
    ];
  }
  return Store.mode;
}

export async function listTasks({ force = false } = {}) {
  if (Store.tasks.length && !force) return Store.tasks;
  const url = Store.mode === "dev" ? "/api/tasks" : new URL("tasks.json", DEMO).href;
  const data = await getJson(url);
  Store.tasks = data.tasks || [];
  if (data.notes) Store.notes = [...Store.notes, ...data.notes];
  Store.updatedAt = new Date().toISOString();
  return Store.tasks;
}

export async function getTask(id, { force = false } = {}) {
  if (Store.task && Store.task.id === id && !force) return Store.task;
  const url = Store.mode === "dev"
    ? `/api/tasks/${encodeURIComponent(id)}`
    : new URL(`task-${id}.json`, DEMO).href;
  const data = await getJson(url, { timeout: 15000 });
  Store.task = data;
  return data;
}

export async function listPacks({ force = false } = {}) {
  if (Store.packs && !force) return Store.packs;
  const url = Store.mode === "dev" ? "/api/packs" : new URL("packs.json", DEMO).href;
  try {
    const data = await getJson(url);
    Store.packs = data.packs || [];
    // 服务端在 notes 里写了"读不到场景包的原因"，必须带到界面（丢掉它就等于把原因藏了）
    if (data.notes) Store.notes = [...Store.notes, ...data.notes];
  } catch (e) {
    Store.packs = [];
    Store.errors.push(`packs: ${e.message}`);
  }
  return Store.packs;
}

/** 观测数据（双速通道）：dev 由 server.py 聚合 run_log 里的逐窗时延与模型；demo 用静态快照 */
export async function getObservability({ force = false } = {}) {
  const url = Store.mode === "dev" ? "/api/observability" : new URL("observability.json", DEMO).href;
  try {
    return await getJson(url);
  } catch (e) {
    Store.errors.push(`observability: ${e.message}`);
    // 兜底形状必须与数据面真实形状一致（含 by_prompt / models_used），否则界面要写两套取值逻辑
    return { samples: [], by_prompt: [], by_channel: [], models_used: [],
             window: "未知（数据面不可用）", notes: [] };
  }
}

/** 媒体地址：dev 走数据面代理（带 Range），demo 用包里的相对路径 */
export function mediaUrl(task) {
  if (!task) return "";
  if (Store.mode === "dev") return `/api/media/${encodeURIComponent(task.id)}`;
  // demo 模式没有媒体服务：按**站点根**解析视频路径（静态服务从仓库根起时可直接播放；不支持 Range 时逐帧受限）
  const uri = task.video?.uri || task.pkg?.video?.uri || "";
  if (!uri) return "";
  return uri.startsWith("/") ? uri : `/${uri}`;
}

export function framesBase(task) {
  if (Store.mode === "dev") return `/api/media/${encodeURIComponent(task.id)}/frames/`;
  return `/runs/${encodeURIComponent(task.id)}/frames/`;   // demo 模式的证据帧若不在仓库里就由 onerror 兜底
}

/** 顶部横幅：把"数据从哪来、哪些是示例"讲清楚（FR-074） */
export function banner(pkg) {
  const sampleLayers = pkg ? Object.entries(pkg.layers || {}).filter(([, v]) => v.state === "sample").length : 0;
  if (Store.mode === "demo") return { tone: "", kind: "demo", text: "common.banner.demo" };
  if (sampleLayers) return { tone: "warn", kind: "sample", text: "common.banner.sample", n: sampleLayers };
  if (!Store.tasks.length) return { tone: "warn", kind: "nodata", text: "common.banner.noData" };
  return { tone: "ok", kind: "auth", text: "common.banner.authMissing" };
}

export function statusLabel(status) {
  return {
    completed: "tasks.status.completed",
    partial: "tasks.status.partial",
    l0_only: "tasks.status.l0Only",
    failed: "tasks.status.failed",
  }[status] || "common.none";
}

export { videoName };
