/* ============================================================================
   检索结果视图（004）
   - 数据只走 /api/search；不在前端复制过滤或相似度算法（005 FR-058）。
   - 三种模式：文本 / 图片 / 视频；能力由 /api/search/capabilities 决定。
   - 视觉命中返回视频级 groups + 片段级 clip hits；片段可跳到库视频时刻或任务分析页。
   - 诚实边界：stub 只做关键词检索；SigLIP 2 的分数是视觉余弦，不能写成概率。
   ========================================================================== */
import { t, registerDict, LANG } from "../i18n.js?v=20261028a";
import {
  Store, listTasks, listVideos, uploadVideo, searchRecords, searchCapabilities,
  indexVideo, videoIndexStatus,
} from "../api.js?v=20261118d";
import { fmtClock, fmtRelative } from "../format.js";
import { esc, icon, pill, card, empty, notice, pageHead } from "../ui.js";

registerDict({
  zh: {
    "sr.title": "检索",
    "sr.sub": "用文字、图片或视频，在已分析产物与视频素材里找片段",
    "sr.modeText": "以文搜视频",
    "sr.modeImage": "以图搜视频",
    "sr.modeVideo": "以视频搜视频",
    "sr.placeholder": "描述你要找的内容，例如：穿红色毛衣和牛仔裤的人 / 白色面包车 碰撞",
    "sr.go": "检索",
    "sr.loading": "检索中…",
    "sr.scope": "范围",
    "sr.scopeAll": "全部任务与素材",
    "sr.scopeTask": "任务内",
    "sr.results": "{n} 条片段命中",
    "sr.groups": "视频级命中",
    "sr.groupHits": "{n} 个片段",
    "sr.groupOpen": "打开视频",
    "sr.groupTask": "打开分析",
    "sr.score": "相关度",
    "sr.scoreKind.lexical": "关键词检索（非语义相似度）",
    "sr.scoreKind.visual": "视觉余弦（SigLIP 2）",
    "sr.scoreKind.fused": "关键词 + 视觉融合排序",
    "sr.band.strong": "强命中",
    "sr.band.weak": "弱命中",
    "sr.state.confirmed": "已确认",
    "sr.state.suspected": "疑似",
    "sr.basis": "命中依据",
    "sr.basis.lexical": "词法",
    "sr.basis.omni": "视觉",
    "sr.fresh": "索引更新于 {when} · 待处理 {pending} · 代际 {gen}",
    "sr.cap.semantic": "当前视觉编码器：{model}（{quantization}，768 维）。文本/图片/视频帧在同一空间比较；分数是余弦相似度，不是概率。",
    "sr.similarNotSame": "相似度只用于排序：相似不等于同一目标；跨视频候选关联只作线索。",
    "sr.location": "点位",
    "sr.noLocation": "无位置元数据",
    "sr.degraded": "当前只有关键词检索：语义/视觉通道未加载（omni degraded）。结果只代表文本命中，不代表跨模态相似度。",
    "sr.unavailable": "检索 API 不可用：当前数据面是 {mode}。检索需要平台后端（003）。",
    "sr.mode.unavailable": "{mode} 尚未加载对应编码器，当前不可用。",
    "sr.idle.head": "开始检索",
    "sr.idle.title": "用一句话描述你要找的画面",
    "sr.idle.desc": "支持场景、人物外观、行为描述；也可以切到「以图搜视频」，或先把素材入库。",
    "sr.idle.ex1": "穿红毛衣的人",
    "sr.idle.ex2": "站台滞留超过 10 秒",
    "sr.idle.ex3": "白色面包车 碰撞",
    "sr.idle.ex4": "雨天的落客区",
    "sr.empty": "没有命中",
    "sr.empty.no_match": "没有找到与查询匹配的已索引内容。",
    "sr.empty.all_below_threshold": "有候选，但相关度都低于展示阈值。",
    "sr.empty.filters_excluded_all": "过滤条件把全部候选都排除了。",
    "sr.relax": "放宽建议",
    "sr.result.open": "打开分析",
    "sr.result.report": "打开报告",
    "sr.result.play": "播放该片段",
    "sr.result.analyze": "对此片段发起分析",
    "sr.clip": "视频片段",
    "sr.reportChunk": "报告段落",
    "sr.event": "事件",
    "sr.frame": "关键帧",
    "sr.library": "库视频",
    "sr.analyze.note": "会在提交页预填视频与时间范围；分析仍需重新走完整判读与验证阶梯。",
    "sr.noTime": "该条目没有片段时刻，只能打开来源报告。",
    "sr.error": "检索失败",
    "sr.more": "加载更多",
    "sr.map": "地图视图",
    "sr.map.none": "本批结果没有位置元数据，地图视图不可用。",
    "sr.map.note": "位置字段（摄像机点位/经纬度）尚未进入索引；按 FR-005 如实说明，不显示空白地图。",
    "sr.timeline": "时间轴视图",
    "sr.space": "空间视图",
    "sr.image.pick": "选择查询图片",
    "sr.image.note": "图片只在本次查询中编码，不落库；主体越大、背景越干净，命中越稳。",
    "sr.image.preview": "查询图片",
    "sr.video.pick": "上传查询视频",
    "sr.video.choose": "或选择已上传视频",
    "sr.video.note": "查询视频会先抽帧，再与库中帧比较；不会创建分析任务。",
    "sr.video.uploading": "查询视频上传中 {pct}%",
    "sr.video.ready": "查询视频：{name}",
    "sr.library.title": "视频素材入库（不要求是交通事故）",
    "sr.library.note": "上传街头、医院、学校、考场、工厂、影院等任意视频；后台按 1 fps 抽帧并写入视觉索引，之后可用文字/图片/视频检索。",
    "sr.library.pick": "选择视频并建立索引",
    "sr.library.uploading": "上传中 {pct}%",
    "sr.library.indexing": "索引中：已写入 {indexed}/{expected} 帧…",
    "sr.library.done": "索引完成：{indexed} 帧，采样 {fps} fps。现在可以用这个视频做“以视频搜视频”，也可以直接用文字/图片搜它。",
    "sr.library.failed": "索引失败：{error}",
    "sr.library.ready": "已入库视频",
    "sr.library.needEncoder": "视觉编码器未加载，暂不能把普通视频入库；文本检索仍可用。",
    "sr.matchedQuery": "查询视频命中 {t}",
    "sr.video.layers": "视频查询分层",
    "sr.layer.frames": "帧集",
    "sr.layer.native_video": "原生视频",
    "sr.layer.event": "事件",
    "sr.layer.ok": "可用",
    "sr.layer.unavailable": "不可用",
    "sr.layer.skipped": "跳过",
  },
  en: {
    "sr.title": "Search",
    "sr.sub": "Find clips in analysed artifacts and video assets by text, image or video",
    "sr.modeText": "Text-to-video",
    "sr.modeImage": "Image-to-video",
    "sr.modeVideo": "Video-to-video",
    "sr.placeholder": "Describe what you are looking for, e.g. a person in a red sweater and jeans, or white van collision",
    "sr.go": "Search",
    "sr.loading": "Searching…",
    "sr.scope": "Scope",
    "sr.scopeAll": "All tasks and assets",
    "sr.scopeTask": "In task",
    "sr.results": "{n} clip hits",
    "sr.groups": "Video-level hits",
    "sr.groupHits": "{n} clips",
    "sr.groupOpen": "Open video",
    "sr.groupTask": "Open analysis",
    "sr.score": "Relevance",
    "sr.scoreKind.lexical": "keyword search (not semantic similarity)",
    "sr.scoreKind.visual": "visual cosine (SigLIP 2)",
    "sr.scoreKind.fused": "keyword + visual fusion",
    "sr.band.strong": "Strong",
    "sr.band.weak": "Weak",
    "sr.state.confirmed": "Confirmed",
    "sr.state.suspected": "Suspected",
    "sr.basis": "Matched by",
    "sr.basis.lexical": "Lexical",
    "sr.basis.omni": "Visual",
    "sr.fresh": "Index updated {when} · pending {pending} · generation {gen}",
    "sr.cap.semantic": "Visual encoder: {model} ({quantization}, 768-d). Text, images and video frames share one space; scores are cosine similarities, not probabilities.",
    "sr.similarNotSame": "Similarity is for ranking only: similar is not the same target; cross-video candidate links are leads, not identity.",
    "sr.location": "Location",
    "sr.noLocation": "No location metadata",
    "sr.degraded": "Keyword search only: the semantic/visual channels are not loaded (omni degraded). Results are text matches, not cross-modal similarity.",
    "sr.unavailable": "The search API is unavailable: this data plane is {mode}. Search requires the platform backend (003).",
    "sr.mode.unavailable": "{mode} has no encoder loaded and is unavailable.",
    "sr.idle.head": "Start searching",
    "sr.idle.title": "Describe the footage in one sentence",
    "sr.idle.desc": "Scene, appearance or behaviour all work. You can also switch to image search, or index your clips first.",
    "sr.idle.ex1": "person in a red sweater",
    "sr.idle.ex2": "dwell on the platform over 10 s",
    "sr.idle.ex3": "white van collision",
    "sr.idle.ex4": "drop-off area on a rainy day",
    "sr.empty": "No hits",
    "sr.empty.no_match": "No indexed content matches this query.",
    "sr.empty.all_below_threshold": "Candidates exist, but all scored below the display threshold.",
    "sr.empty.filters_excluded_all": "The filters excluded every candidate.",
    "sr.relax": "Relaxation suggestions",
    "sr.result.open": "Open analysis",
    "sr.result.report": "Open report",
    "sr.result.play": "Play this clip",
    "sr.result.analyze": "Analyse this clip",
    "sr.clip": "Video clip",
    "sr.reportChunk": "Report section",
    "sr.event": "Event",
    "sr.frame": "Keyframe",
    "sr.library": "Library video",
    "sr.analyze.note": "Prefills the video and time range on the submit page; the clip still goes through the full verification ladder.",
    "sr.noTime": "This entry has no clip timing; open its source report instead.",
    "sr.error": "Search failed",
    "sr.more": "Load more",
    "sr.map": "Map view",
    "sr.map.none": "This result set has no location metadata; the map view is unavailable.",
    "sr.map.note": "Location fields (camera site / lat-lon) are not in the index yet. Per FR-005 this is stated explicitly, never shown as an empty map.",
    "sr.timeline": "Timeline view",
    "sr.space": "Space view",
    "sr.image.pick": "Choose query image",
    "sr.image.note": "The image is encoded for this query only and is not stored. A larger subject and cleaner background give more stable hits.",
    "sr.image.preview": "Query image",
    "sr.video.pick": "Upload query video",
    "sr.video.choose": "Or choose an uploaded video",
    "sr.video.note": "The query video is sampled into frames and compared with indexed frames; it does not create an analysis task.",
    "sr.video.uploading": "Uploading query video {pct}%",
    "sr.video.ready": "Query video: {name}",
    "sr.library.title": "Add a video to the searchable library (not limited to traffic)",
    "sr.library.note": "Upload any street, hospital, school, exam, factory or cinema video. The backend samples 1 fps and writes visual index records; afterwards you can search it by text, image or video.",
    "sr.library.pick": "Choose a video and build its index",
    "sr.library.uploading": "Uploading {pct}%",
    "sr.library.indexing": "Indexing: {indexed}/{expected} frames written…",
    "sr.library.done": "Index complete: {indexed} frames at {fps} fps. You can use this video as a video query, or search it by text/image.",
    "sr.library.failed": "Indexing failed: {error}",
    "sr.library.ready": "Indexed videos",
    "sr.library.needEncoder": "The visual encoder is not loaded, so ordinary videos cannot be indexed yet; text search still works.",
    "sr.matchedQuery": "Query video matched at {t}",
    "sr.video.layers": "Video query layers",
    "sr.layer.frames": "Frames",
    "sr.layer.native_video": "Native video",
    "sr.layer.event": "Event",
    "sr.layer.ok": "available",
    "sr.layer.unavailable": "unavailable",
    "sr.layer.skipped": "skipped",
  },
});

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

export async function view(ctx) {
  ctx.setTitle(t("sr.title"), t("sr.sub"));
  const params = new URLSearchParams(location.search);
  let q = params.get("q") || "";
  let mode = params.get("mode") || "text";
  let scope = params.get("id") || "all";
  let viewMode = localStorage.getItem("panoptes.search.view") || "timeline";

  let caps = null;
  let tasks = [];
  let videos = [];
  let hits = [];
  let groups = [];
  let layers = [];
  let freshness = null;
  let noHitReason = null;
  let suggestions = [];
  let nextCursor = null;
  let cursor = "";
  let loading = false;
  let error = "";
  let imageData = "";
  let queryVideo = null;
  let uploadPct = 0;
  let library = null; // {status, indexed, expected, fps, error, name}

  if (Store.mode === "api") {
    try { tasks = await listTasks(); } catch { tasks = []; }
    try { videos = await listVideos(); } catch { videos = []; }
    try { caps = await searchCapabilities(); } catch { caps = null; }
  }
  const requestedVideo = params.get("video_id") || "";
  if (requestedVideo) {
    const found = videos.find((v) => v.id === requestedVideo);
    if (found) { queryVideo = found; if (mode === "text") mode = "video"; }
  }

  const modeStatus = (key) => caps?.modes?.[key]
    || (key === "text" || key === "intask" ? "degraded" : "unavailable");
  const canVisual = modeStatus("image") === "ok" && modeStatus("video") === "ok";
  const scoreKindLabel = (kind) => {
    if (kind === "clip_cosine_v1") return t("sr.scoreKind.visual");
    if (kind === "rrf_fused_v2") return t("sr.scoreKind.fused");
    return t("sr.scoreKind.lexical");
  };

  function syncUrl() {
    const p = new URLSearchParams();
    if (q) p.set("q", q);
    if (mode !== "text") p.set("mode", mode);
    if (scope !== "all") p.set("id", scope);
    history.replaceState(null, "", `${location.pathname}?${p.toString()}`);
  }

  async function refreshVideos() {
    try { videos = await listVideos(); } catch { /* 保留旧列表 */ }
    if (queryVideo) {
      queryVideo = videos.find((v) => v.id === queryVideo.id) || queryVideo;
    }
  }

  async function run({ append = false } = {}) {
    if (Store.mode !== "api") {
      error = t("sr.unavailable", { mode: Store.mode });
      render();
      return;
    }
    if (mode === "text" && !q.trim()) return;
    if (mode === "image" && !imageData) {
      ctx.notice(esc(t("sr.image.pick")), "warn");
      return;
    }
    if (mode === "video" && !queryVideo) {
      ctx.notice(esc(t("sr.video.pick")), "warn");
      return;
    }
    loading = true;
    error = "";
    if (!append) { hits = []; groups = []; layers = []; cursor = ""; }
    render();
    try {
      const payload = {
        modality: mode,
        lang: LANG,
        top_k: 20,
        cursor: append ? cursor : null,
        filters: scope === "all" ? {} : { task_ids: [scope] },
      };
      if (mode === "text") payload.text = q;
      if (mode === "image") payload.image_base64 = imageData;
      if (mode === "video") payload.asset_id = queryVideo.id;
      const data = await searchRecords(payload);
      hits = append ? hits.concat(data.hits || []) : (data.hits || []);
      groups = data.groups || [];
      layers = data.layers || [];
      freshness = data.freshness || freshness;
      noHitReason = data.no_hit_reason || null;
      suggestions = data.suggestions || [];
      nextCursor = data.next_cursor || null;
    } catch (e) {
      error = `${t("sr.error")}：${e?.message || e}`;
    } finally {
      loading = false;
      render();
    }
  }

  async function queryFromFile(file) {
    error = "";
    uploadPct = 0;
    render();
    try {
      const video = await uploadVideo(file, { onProgress: (p) => { uploadPct = p; render(); } });
      await refreshVideos();
      queryVideo = { id: video.id, name: video.name, duration_s: video.duration_s };
      uploadPct = 100;
      await run();
    } catch (e) {
      error = `${t("sr.video.pick")}：${e?.message || e}`;
      render();
    }
  }

  async function indexLibrary(file) {
    if (!canVisual) {
      ctx.notice(esc(t("sr.library.needEncoder")), "warn");
      return;
    }
    library = { status: "uploading", indexed: 0, expected: 0, name: file.name };
    render();
    try {
      const video = await uploadVideo(file, { onProgress: (p) => { uploadPct = p; render(); } });
      library = { status: "indexing", indexed: 0, expected: 0, name: video.name, videoId: video.id };
      render();
      await indexVideo(video.id);
      for (let attempt = 0; attempt < 240; attempt += 1) {
        await sleep(1500);
        const status = await videoIndexStatus(video.id);
        library = {
          status: status.status,
          indexed: status.indexed?.frames || 0,
          expected: status.expected?.frames || 0,
          fps: status.sample_fps,
          error: status.last_error || "",
          name: video.name,
          videoId: video.id,
        };
        render();
        if (status.status === "done" || status.status === "failed") break;
      }
      await refreshVideos();
      if (library.status === "done") queryVideo = { id: video.id, name: video.name };
    } catch (e) {
      library = { ...(library || {}), status: "failed", error: String(e?.message || e) };
      render();
    }
  }

  function titleOf(hit) {
    return hit.title?.[LANG] || hit.title?.[LANG === "zh" ? "en" : "zh"] || hit.content_type;
  }

  function snippetOf(hit) {
    const raw = hit.snippet?.[LANG] || hit.snippet?.[LANG === "zh" ? "en" : "zh"] || "";
    return raw.length > 360 ? `${raw.slice(0, 360).trim()}…` : raw;
  }

  function typeLabel(hit) {
    if (hit.content_type === "event") return t("sr.event");
    if (hit.content_type === "report_chunk") return t("sr.reportChunk");
    if (hit.content_type === "frame") return t("sr.frame");
    return t("sr.clip");
  }

  function hitHref(hit) {
    if (hit.task_id && hit.event_id) {
      return `analysis.html?id=${encodeURIComponent(hit.task_id)}&event=${encodeURIComponent(hit.event_id)}`;
    }
    if (hit.task_id && hit.content_type === "report_chunk") {
      return `report.html?id=${encodeURIComponent(hit.task_id)}`;
    }
    if (hit.task_id) return `analysis.html?id=${encodeURIComponent(hit.task_id)}`;
    if (hit.video_id && hit.t_start !== null && hit.t_start !== undefined) {
      return `library.html?id=${encodeURIComponent(hit.video_id)}&t=${encodeURIComponent(hit.t_start)}`;
    }
    return "";
  }

  function hitCard(hit) {
    const title = titleOf(hit);
    const snippet = snippetOf(hit);
    const time = (hit.t_start !== null && hit.t_start !== undefined)
      ? `${fmtClock(hit.t_start)}${hit.t_end !== null && hit.t_end !== undefined ? " – " + fmtClock(hit.t_end) : ""}`
      : "";
    const thumb = hit.thumb_url
      ? `<img src="${esc(hit.thumb_url)}" alt="" style="width:120px;height:68px;object-fit:cover;border-radius:6px;" loading="lazy">`
      : "";
    const isLibrary = (hit.attributes?.library || [])[0] === "1";
    const state = (hit.attributes?.state || [])[0] || "";
    const stateLabel = state === "confirmed"
      ? t("sr.state.confirmed")
      : state === "suspected" ? t("sr.state.suspected") : "";
    const matched = (hit.attributes?.matched_query_t || [])[0];
    const href = hitHref(hit);
    const isReport = hit.content_type === "report_chunk";
    const isEvent = hit.content_type === "event";
    const linkLabel = isReport ? t("sr.result.report")
      : isEvent ? t("sr.result.open")
        : hit.task_id ? t("sr.result.open") : t("sr.result.play");
    return `<div class="card pad" style="margin-bottom:10px;">
      <div class="row wrap" style="gap:10px;align-items:flex-start;">
        ${thumb}
        <div style="flex:1;min-width:220px;">
          <div class="row wrap" style="gap:8px;">
            ${pill(esc(typeLabel(hit)), hit.content_type === "clip" ? "blue" : "grey")}
            ${isLibrary ? pill(esc(t("sr.library")), "blue") : ""}
            ${stateLabel ? pill(esc(stateLabel), state === "confirmed" ? "green" : "amber") : ""}
            ${pill(esc(hit.band === "strong" ? t("sr.band.strong") : t("sr.band.weak")), hit.band === "strong" ? "green" : "amber")}
            ${time ? `<span class="mono hint">${esc(time)}</span>` : ""}
            <span class="hint">${esc(t("sr.score"))} ${esc(String(hit.score))} · ${esc(scoreKindLabel(hit.score_kind))}</span>
          </div>
          <div class="strong" style="margin-top:8px;">${esc(title)}</div>
          ${snippet ? `<div class="hint" style="margin-top:6px;">${esc(snippet)}</div>` : ""}
          ${matched !== undefined ? `<div class="hint" style="margin-top:6px;">${esc(t("sr.matchedQuery", { t: fmtClock(matched) }))}</div>` : ""}
          <div class="hint" style="margin-top:8px;">
            ${esc(t("sr.basis"))}：${(hit.basis || []).map((b) => esc(t("sr.basis." + b) || b)).join(" · ")}
            ${hit.task_id ? ` · <span class="mono">${esc(hit.task_id)}</span>` : ""}
          </div>
          <div class="hint" style="margin-top:6px;">
            ${esc(t("sr.location"))}：
            ${(hit.attributes?.camera_id || []).length || (hit.attributes?.site_id || []).length
              ? `<span class="mono">${esc([...(hit.attributes?.site_id || []), ...(hit.attributes?.camera_id || [])].join(" / "))}</span>`
              : esc(t("sr.noLocation"))}
          </div>
          <div class="row wrap" style="gap:8px;margin-top:10px;">
            ${href ? `<a class="btn sm" href="${href}">${esc(linkLabel)}</a>` : ""}
          </div>
        </div>
      </div>
    </div>`;
  }

  function groupCard(group) {
    const name = group.name?.[LANG] || group.name?.[LANG === "zh" ? "en" : "zh"] || group.video_id;
    const time = group.best_t_start !== null && group.best_t_start !== undefined
      ? fmtClock(group.best_t_start) : "";
    const href = group.library || !group.task_id
      ? `library.html?id=${encodeURIComponent(group.video_id)}&t=${encodeURIComponent(group.best_t_start ?? 0)}`
      : `analysis.html?id=${encodeURIComponent(group.task_id)}`;
    return `<div class="card pad" style="margin-bottom:10px;">
      <div class="row wrap" style="gap:10px;align-items:flex-start;">
        ${group.thumb_url ? `<img src="${esc(group.thumb_url)}" alt="" style="width:120px;height:68px;object-fit:cover;border-radius:6px;" loading="lazy">` : ""}
        <div style="flex:1;min-width:220px;">
          <div class="row wrap" style="gap:8px;">
            ${pill(esc(group.library ? t("sr.library") : t("sr.event")), group.library ? "blue" : "grey")}
            <span class="hint">${esc(t("sr.groupHits", { n: group.hit_count }))}</span>
            <span class="hint">${esc(t("sr.score"))} ${esc(String(group.score))} · ${esc(scoreKindLabel(group.score_kind))}</span>
            ${time ? `<span class="mono hint">${esc(time)}</span>` : ""}
          </div>
          <div class="strong" style="margin-top:8px;">${esc(name)}</div>
          <div class="row wrap" style="gap:8px;margin-top:10px;">
            <a class="btn sm" href="${href}">${esc(group.library ? t("sr.groupOpen") : t("sr.groupTask"))}</a>
          </div>
        </div>
      </div>
    </div>`;
  }

  function groupsHtml() {
    if (!groups.length) return "";
    return card(t("sr.groups"), groups.map(groupCard).join(""));
  }

  function isIdle() { return mode === "text" && !String(q || "").trim() && !loading && !error; }

  function idleHtml() {
    return `<div class="sr-idle">
      <div class="sr-idle-ico">${icon("search", { size: 22 })}</div>
      <div class="sr-idle-t">${esc(t("sr.idle.title"))}</div>
      <div class="sr-idle-d">${esc(t("sr.idle.desc"))}</div>
      <div class="sr-idle-chips">${["ex1", "ex2", "ex3", "ex4"].map((k) =>
        `<button class="sr-ex" data-ex="${esc(t("sr.idle." + k))}">${esc(t("sr.idle." + k))}</button>`).join("")}</div>
    </div>`;
  }

  function resultsHtml() {
    if (error) return notice(esc(error), "warn");
    if (loading && !hits.length) return notice(esc(t("sr.loading")), "info");
    if (isIdle()) return idleHtml();
    if (!hits.length) {
      const reasonKey = noHitReason ? `sr.empty.${noHitReason}` : "sr.empty.no_match";
      const hints = suggestions.length
        ? `<div class="hint" style="margin-top:8px;">${esc(t("sr.relax"))}：<ul>${suggestions.map((s) => `<li>${esc(s)}</li>`).join("")}</ul></div>`
        : "";
      return empty(esc(t("sr.empty")), `${esc(t(reasonKey))}${hints}`, "search");
    }
    return `${hits.map(hitCard).join("")}
      ${nextCursor ? `<button class="btn" id="sr-more">${esc(t("sr.more"))}</button>` : ""}`;
  }

  function modeControls() {
    if (mode === "text") {
      return `<div class="row wrap" style="gap:10px;">
        <div class="srch" style="flex:1;min-width:280px;">${icon("search", { size: 15 })}
          <input id="sr-q" placeholder="${esc(t("sr.placeholder"))}" value="${esc(q)}"></div>
        <button class="btn primary" id="sr-go">${esc(t("sr.go"))}</button>
      </div>`;
    }
    if (mode === "image") {
      return `<div class="row wrap" style="gap:12px;align-items:center;">
        <label class="btn primary" for="sr-image">${esc(t("sr.image.pick"))}</label>
        <input id="sr-image" type="file" accept="image/*" style="display:none;">
        ${imageData ? `<img src="${esc(imageData)}" alt="" style="width:120px;height:68px;object-fit:cover;border-radius:6px;">` : ""}
        <div class="hint" style="flex:1;min-width:220px;">${esc(t("sr.image.note"))}</div>
      </div>`;
    }
    return `<div class="row wrap" style="gap:10px;align-items:center;">
      <label class="btn primary" for="sr-video">${esc(t("sr.video.pick"))}</label>
      <input id="sr-video" type="file" accept="video/*" style="display:none;">
      <select id="sr-video-existing" style="min-width:220px;">
        <option value="">${esc(t("sr.video.choose"))}</option>
        ${videos.map((v) => `<option value="${esc(v.id)}" ${queryVideo?.id === v.id ? "selected" : ""}>${esc(v.name)}</option>`).join("")}
      </select>
      ${queryVideo ? `<span class="hint">${esc(t("sr.video.ready", { name: queryVideo.name }))}</span>` : ""}
      <button class="btn" id="sr-video-go">${esc(t("sr.go"))}</button>
      <div class="hint" style="flex-basis:100%;">${esc(t("sr.video.note"))}</div>
      ${uploadPct > 0 && uploadPct < 100 ? `<div class="hint">${esc(t("sr.video.uploading", { pct: uploadPct }))}</div>` : ""}
    </div>`;
  }

  function libraryHtml() {
    if (!canVisual) {
      return notice(esc(t("sr.library.needEncoder")), "warn");
    }
    let status = "";
    if (library) {
      if (library.status === "uploading") status = t("sr.library.uploading", { pct: uploadPct });
      else if (library.status === "indexing" || library.status === "pending" || library.status === "running") {
        status = t("sr.library.indexing", { indexed: library.indexed, expected: library.expected || "?" });
      } else if (library.status === "done") {
        status = t("sr.library.done", { indexed: library.indexed, fps: library.fps ?? "1" });
      } else if (library.status === "failed") {
        status = t("sr.library.failed", { error: library.error || "unknown" });
      }
    }
    return `<div class="row wrap" style="gap:10px;align-items:center;">
        <label class="btn" for="sr-library">${esc(t("sr.library.pick"))}</label>
        <input id="sr-library" type="file" accept="video/*" style="display:none;">
        <div class="hint" style="flex:1;min-width:240px;">${esc(t("sr.library.note"))}</div>
      </div>
      ${status ? `<div class="notice ${library?.status === "failed" ? "warn" : "info"}" style="margin-top:10px;">${esc(status)}</div>` : ""}`;
  }

  function render() {
    const disabled = Store.mode !== "api";
    const omni = caps?.spaces?.find((s) => s.space === "omni");
    const semantic = omni?.status === "ok";
    const profile = caps?.profiles?.omni || {};
    ctx.main.innerHTML = `
      ${pageHead(esc(t("sr.title")), esc(t("sr.sub")))}
      ${card("", `
        <div class="row wrap sr-toolbar" style="gap:10px;margin-bottom:12px;">
          <div class="seg">
            ${[["text", "sr.modeText"], ["image", "sr.modeImage"], ["video", "sr.modeVideo"]].map(([k, key]) => {
              const status = modeStatus(k);
              const unavailable = status === "unavailable";
              return `<button class="${k === mode ? "on" : ""}" data-mode="${k}" ${unavailable || disabled ? "disabled" : ""}
                title="${esc(unavailable ? t("sr.mode.unavailable", { mode: t(key) }) : "")}">${esc(t(key))}${unavailable ? " · " + esc(t("sr.layer.unavailable")) : ""}</button>`;
            }).join("")}
          </div>
          <div class="spacer"></div>
          <select id="sr-scope" style="width:200px;" ${disabled ? "disabled" : ""}>
            <option value="all" ${scope === "all" ? "selected" : ""}>${esc(t("sr.scopeAll"))}</option>
            ${tasks.map((x) => `<option value="${esc(x.id)}" ${scope === x.id ? "selected" : ""}>${esc(x.video?.name || x.id)}</option>`).join("")}
          </select>
          <div class="seg">
            ${[["timeline", "sr.timeline"], ["map", "sr.map"]].map(([k, key]) =>
              `<button class="${viewMode === k ? "on" : ""}" data-view="${k}">${esc(t(key))}</button>`).join("")}
          </div>
          <a class="btn sm ghost" href="space.html${q ? `?q=${encodeURIComponent(q)}` : ""}">${esc(t("sr.space"))}</a>
        </div>
        ${modeControls()}
        ${semantic
          ? `<div class="hint" style="margin-top:10px;">${esc(t("sr.cap.semantic", {
              model: profile.model_id || "siglip2", quantization: profile.quantization || "int8",
            }))}</div>`
          : `<div class="hint" style="margin-top:10px;">${esc(t("sr.degraded"))}</div>`}
        ${disabled ? `<div class="hint" style="margin-top:10px;">${esc(t("sr.unavailable", { mode: Store.mode }))}</div>` : ""}
        <div class="hint" style="margin-top:6px;">${esc(t("sr.similarNotSame"))}</div>
        ${freshness ? `<div class="hint" style="margin-top:8px;">${esc(t("sr.fresh", {
          when: fmtRelative(freshness.indexed_at, LANG), pending: freshness.pending_count, gen: freshness.generation,
        }))}</div>` : ""}`)}
      ${card(esc(t("sr.library.title")), libraryHtml())}
      ${groupsHtml()}
      ${viewMode === "map"
        ? card(t("sr.map"), notice(`${esc(t("sr.map.none"))}<div class="hint" style="margin-top:6px;">${esc(t("sr.map.note"))}</div>`, "warn"))
        : card(isIdle() ? t("sr.idle.head") : t("sr.results", { n: hits.length }), resultsHtml())}
      ${layers.length ? card(t("sr.video.layers"), `<div class="row wrap" style="gap:8px;">${layers.map((l) =>
        `<span class="hint">${esc(t("sr.layer." + l.layer) || l.layer)}: ${esc(t("sr.layer." + l.status) || l.status)} (${esc(String(l.hits || 0))})</span>`).join("")}</div>`) : ""}
      <div class="hint" style="margin-top:10px;">${esc(t("sr.analyze.note"))}</div>`;

    const input = ctx.main.querySelector("#sr-q");
    const go = ctx.main.querySelector("#sr-go");
    if (input) input.onkeydown = (e) => {
      if (e.key === "Enter") { q = input.value; cursor = ""; syncUrl(); run(); }
    };
    if (go) go.onclick = () => { q = input.value; cursor = ""; syncUrl(); run(); };
    ctx.main.querySelectorAll("[data-ex]").forEach((b) => {
      b.onclick = () => {
        q = b.dataset.ex; cursor = "";
        if (input) input.value = q;
        syncUrl(); run();
      };
    });
    const scopeEl = ctx.main.querySelector("#sr-scope");
    if (scopeEl) scopeEl.onchange = (e) => { scope = e.target.value; cursor = ""; syncUrl(); run(); };
    ctx.main.querySelectorAll("[data-mode]").forEach((b) => {
      b.onclick = () => {
        mode = b.dataset.mode;
        hits = []; groups = []; layers = []; error = "";
        cursor = ""; syncUrl(); render();
      };
    });
    ctx.main.querySelectorAll("[data-view]").forEach((b) => {
      b.onclick = () => { viewMode = b.dataset.view; localStorage.setItem("panoptes.search.view", viewMode); render(); };
    });
    const image = ctx.main.querySelector("#sr-image");
    if (image) image.onchange = () => {
      const file = image.files?.[0];
      if (!file) return;
      const reader = new FileReader();
      reader.onload = () => { imageData = String(reader.result || ""); q = ""; cursor = ""; run(); };
      reader.readAsDataURL(file);
    };
    const video = ctx.main.querySelector("#sr-video");
    if (video) video.onchange = () => {
      const file = video.files?.[0];
      if (file) queryFromFile(file);
    };
    const existing = ctx.main.querySelector("#sr-video-existing");
    if (existing) existing.onchange = (e) => {
      queryVideo = videos.find((v) => v.id === e.target.value) || null;
      render();
    };
    const videoGo = ctx.main.querySelector("#sr-video-go");
    if (videoGo) videoGo.onclick = () => { cursor = ""; run(); };
    const lib = ctx.main.querySelector("#sr-library");
    if (lib) lib.onchange = () => {
      const file = lib.files?.[0];
      if (file) indexLibrary(file);
    };
    const more = ctx.main.querySelector("#sr-more");
    if (more) more.onclick = () => { cursor = nextCursor || ""; run({ append: true }); };
  }

  if (mode === "text" && q) await run();
  else if (mode === "image" && imageData) await run();
  else if (mode === "video" && queryVideo) await run();
  else render();
}
