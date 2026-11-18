/* ============================================================================
   视频首帧缩略图与发送区预览卡片共用工具
   - 发送前在浏览器本地通过 <video> + <canvas> 抽取首帧（不走网络）
   - 若编码格式暂不可本地解码，安全降级为暗底视频图标，不卡死交互
   ========================================================================== */

const _posterCache = new WeakMap();

export function extractVideoPoster(file) {
  if (!file || typeof document === "undefined" || typeof URL === "undefined") {
    return Promise.resolve("");
  }
  const cached = _posterCache.get(file);
  if (cached) return cached;

  const task = new Promise((resolve) => {
    let url = "";
    try {
      url = URL.createObjectURL(file);
    } catch {
      resolve("");
      return;
    }
    const video = document.createElement("video");
    video.muted = true;
    video.playsInline = true;
    video.preload = "auto";
    let settled = false;
    let timer = null;

    const finish = (dataUrl) => {
      if (settled) return;
      settled = true;
      if (timer) clearTimeout(timer);
      video.removeAttribute("src");
      try { video.load(); } catch {}
      try { URL.revokeObjectURL(url); } catch {}
      resolve(dataUrl || "");
    };

    const captureFrame = () => {
      if (settled) return;
      const vw = Number(video.videoWidth || 0);
      const vh = Number(video.videoHeight || 0);
      if (!vw || !vh) {
        finish("");
        return;
      }
      try {
        const scale = Math.min(1, 480 / Math.max(vw, vh));
        const cw = Math.max(1, Math.round(vw * scale));
        const ch = Math.max(1, Math.round(vh * scale));
        const canvas = document.createElement("canvas");
        canvas.width = cw;
        canvas.height = ch;
        const ctx = canvas.getContext("2d");
        if (!ctx) {
          finish("");
          return;
        }
        ctx.drawImage(video, 0, 0, cw, ch);
        finish(canvas.toDataURL("image/jpeg", 0.84));
      } catch {
        finish("");
      }
    };

    timer = setTimeout(() => finish(""), 2500);
    video.addEventListener("error", () => finish(""), { once: true });
    video.addEventListener("loadeddata", () => {
      if (settled) return;
      const dur = Number(video.duration || 0);
      const target = Number.isFinite(dur) && dur > 0.3 ? Math.min(0.15, dur * 0.05) : 0;
      if (target > 0.02 && Number.isFinite(target)) {
        video.addEventListener("seeked", captureFrame, { once: true });
        try {
          video.currentTime = target;
        } catch {
          captureFrame();
        }
      } else {
        captureFrame();
      }
    }, { once: true });
    video.src = url;
  });

  _posterCache.set(file, task);
  return task;
}

export function openLocalVideoPreview(file, { closeLabel = "Close", closeIconHtml = "×" } = {}) {
  if (!file || typeof document === "undefined" || typeof URL === "undefined") return;
  const objUrl = URL.createObjectURL(file);
  const overlay = document.createElement("div");
  overlay.className = "video-modal-backdrop";
  overlay.innerHTML = `<div class="video-modal-inner">
    <button type="button" class="icon-btn video-modal-close" aria-label="${closeLabel}">${closeIconHtml}</button>
    <video controls autoplay playsinline src="${objUrl}"></video>
  </div>`;
  document.body.appendChild(overlay);
  const close = () => {
    overlay.querySelector("video")?.pause();
    overlay.remove();
    try { URL.revokeObjectURL(objUrl); } catch {}
    document.removeEventListener("keydown", onKey);
  };
  const onKey = (e) => { if (e.key === "Escape") close(); };
  overlay.addEventListener("click", (e) => { if (e.target === overlay) close(); });
  overlay.querySelector(".video-modal-close").onclick = close;
  document.addEventListener("keydown", onKey);
}

export function mountComposerVideoChip(
  host,
  file,
  {
    metaText = "",
    playTitle = "",
    removeTitle = "",
    closeLabel = "Close",
    videoIconHtml = "",
    playIconHtml = "",
    closeIconHtml = "×",
    esc = (s) => String(s ?? ""),
    onRemove = () => {},
  } = {},
) {
  if (!host) return;
  if (!file) {
    host.style.display = "none";
    host.innerHTML = "";
    return;
  }
  host.style.display = "flex";
  const sub = [file.name || "video", metaText].filter(Boolean).join(" · ");
  host.innerHTML = `<div class="composer-video-chip" title="${esc(sub)}">
    <button type="button" class="composer-video-thumb" aria-label="${esc(playTitle || file.name || "video")}">
      <span class="composer-video-fallback">${videoIconHtml}</span>
      <img class="composer-video-img" alt="${esc(file.name || "video")}" hidden>
      <span class="composer-video-play" aria-hidden="true">${playIconHtml}</span>
    </button>
    <div class="composer-video-info">
      <div class="composer-video-name">${esc(file.name || "video")}</div>
      ${metaText ? `<div class="composer-video-meta">${esc(metaText)}</div>` : ""}
    </div>
    <button type="button" class="composer-video-drop" id="dropAttach" aria-label="${esc(removeTitle || "Remove")}" title="${esc(removeTitle || "Remove")}">×</button>
  </div>`;
  const chipEl = host.querySelector(".composer-video-chip");
  const thumbBtn = host.querySelector(".composer-video-thumb");
  const dropBtn = host.querySelector("#dropAttach");
  if (thumbBtn) {
    thumbBtn.onclick = () => openLocalVideoPreview(file, { closeLabel, closeIconHtml });
  }
  if (dropBtn) {
    dropBtn.onclick = (e) => {
      e.stopPropagation();
      onRemove();
    };
  }
  const imgEl = host.querySelector(".composer-video-img");
  extractVideoPoster(file).then((dataUrl) => {
    if (!dataUrl || !imgEl || !chipEl?.isConnected) return;
    imgEl.onload = () => {
      imgEl.hidden = false;
      thumbBtn?.classList.add("has-poster");
    };
    imgEl.src = dataUrl;
  }).catch(() => {});
}
