/* ============================================================================
   小工具：时间/数字格式化
   纪律：时间基准一律是**秒（绝对视频时间）**，换算口径 = 帧号 ÷ 实测 fps（宪法「技术栈」）。
        这里不读容器时长，也不做四舍五入到整秒。
   ========================================================================== */

/** mm:ss.SS（播放器读数用，精确到 10ms） */
export function fmtClock(s, { ms = 2 } = {}) {
  if (s == null || !isFinite(s)) return "—";
  const m = Math.floor(s / 60);
  const rest = s - m * 60;
  const width = ms === 3 ? 6 : 5;
  return `${String(m).padStart(2, "0")}:${rest.toFixed(ms).padStart(width, "0")}`;
}
/** mm:ss.SSS（证据链/接触时刻用） */
export const fmtClockMs = (s) => fmtClock(s, { ms: 3 });
/** 时长人类可读：3.2s / 1m04s / 12m */
export function fmtDuration(s) {
  if (s == null || !isFinite(s)) return "—";
  if (s < 60) return `${s.toFixed(s < 10 ? 1 : 0)}s`;
  const m = Math.floor(s / 60), r = Math.round(s - m * 60);
  return `${m}m${String(r).padStart(2, "0")}s`;
}
export const fmtInt = (n) => (n == null ? "—" : Number(n).toLocaleString("en-US"));
export function fmtPct(a, b) {
  if (!b) return "—";
  return `${Math.round((a / b) * 100)}%`;
}
export function fmtNum(v, digits = 1) {
  if (v == null || !isFinite(v)) return "—";
  return Number(v).toFixed(digits);
}
/** 相对时间（产物新鲜度；FR-062 要求标注"最后更新时间"） */
export function fmtRelative(iso, lang = "zh") {
  if (!iso) return "—";
  const t = new Date(iso).getTime();
  if (!isFinite(t)) return iso;
  const dt = (Date.now() - t) / 1000;
  const table = lang === "zh"
    ? [[60, (v) => `${Math.round(v)} 秒前`], [3600, (v) => `${Math.round(v / 60)} 分钟前`],
       [86400, (v) => `${Math.round(v / 3600)} 小时前`], [Infinity, (v) => `${Math.round(v / 86400)} 天前`]]
    : [[60, (v) => `${Math.round(v)}s ago`], [3600, (v) => `${Math.round(v / 60)}m ago`],
       [86400, (v) => `${Math.round(v / 3600)}h ago`], [Infinity, (v) => `${Math.round(v / 86400)}d ago`]];
  for (const [limit, fn] of table) if (dt < limit) return fn(dt);
  return iso;
}
/** 从 run id / 视频路径取可读名 */
export function videoName(p) {
  if (!p) return "—";
  return p.split("/").pop();
}
