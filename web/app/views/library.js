/* 库视频播放页：检索命中片段后跳到这里，并在 t 秒处定位。
   只读已授权的 /api/videos/{id}/stream；不做任何转码或本地缓存。 */
import { t, registerDict, LANG } from "../i18n.js?v=20261028a";
import { Store, listVideos } from "../api.js?v=20261028a";
import { esc, card, empty, pageHead } from "../ui.js";

registerDict({
  zh: {
    "lib.title": "视频片段",
    "lib.sub": "库视频按检索命中的时刻定位",
    "lib.notFound": "找不到这个视频",
    "lib.notFoundHint": "视频可能已删除，或不属于当前账号。",
    "lib.meta": "时长 {duration} · {w}×{h} · {fps} fps",
    "lib.openSearch": "用这个视频检索相似片段",
    "lib.note": "播放器直接读取受权媒体流；片段时刻来自索引记录，不是重新识别的结论。",
  },
  en: {
    "lib.title": "Video clip",
    "lib.sub": "Library video positioned at the retrieved moment",
    "lib.notFound": "Video not found",
    "lib.notFoundHint": "It may have been deleted or belong to another account.",
    "lib.meta": "Duration {duration} · {w}×{h} · {fps} fps",
    "lib.openSearch": "Search for similar clips with this video",
    "lib.note": "The player reads the authorised media stream directly; the timestamp comes from the index record, not from a new analysis.",
  },
});

const fmt = (value) => {
  const total = Math.max(0, Math.floor(Number(value) || 0));
  return `${Math.floor(total / 60)}:${String(total % 60).padStart(2, "0")}`;
};

export async function view(ctx) {
  ctx.setTitle(t("lib.title"), t("lib.sub"));
  const params = new URLSearchParams(location.search);
  const id = params.get("id") || "";
  const at = Math.max(0, Number(params.get("t") || 0) || 0);
  let video = null;
  if (Store.mode === "api" && id) {
    try {
      const videos = await listVideos();
      video = videos.find((item) => item.id === id) || null;
    } catch { video = null; }
  }
  if (!video) {
    ctx.main.innerHTML = pageHead(t("lib.title"), t("lib.sub"))
      + empty(t("lib.notFound"), t("lib.notFoundHint"), "info");
    return;
  }
  const meta = t("lib.meta", {
    duration: fmt(video.duration_s), w: video.width || "—", h: video.height || "—",
    fps: video.fps ? Number(video.fps).toFixed(2) : "—",
  });
  ctx.main.innerHTML = `
    ${pageHead(esc(video.name || t("lib.title")), esc(meta))}
    ${card("", `
      <video id="lib-video" controls playsinline preload="metadata"
        style="width:100%;max-height:72vh;background:#000;border-radius:10px;"
        src="/api/videos/${encodeURIComponent(video.id)}/stream"></video>
      <div class="row wrap" style="gap:10px;margin-top:12px;align-items:center;">
        <span class="hint">${esc(t("lib.note"))}</span>
        <div class="spacer"></div>
        <a class="btn sm" href="search.html?mode=video&video_id=${encodeURIComponent(video.id)}">${esc(t("lib.openSearch"))}</a>
      </div>`)}`;
  const player = ctx.main.querySelector("#lib-video");
  if (player) {
    player.addEventListener("loadedmetadata", () => {
      if (at > 0 && Number.isFinite(player.duration)) {
        player.currentTime = Math.min(at, Math.max(0, player.duration - 0.2));
      }
    }, { once: true });
  }
}
