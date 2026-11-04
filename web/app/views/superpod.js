/* ============================================================================
   016 并行分析（superpod）运行详情
   - 列表：最近运行（状态/模式/成本/覆盖）
   - 详情：任务图、worker 成本、覆盖账本、降级、结论/冲突、tile 目标
   纪律：
   - 覆盖只读账本，"未覆盖"绝不渲染成"没有事件"；
   - 降级与缺口同屏，`succeeded` 与 `partial` 用不同色；
   - 无 CRS 的卫星结果必须显示"仅像素坐标"声明条；
   - 阶段顺序由后端 `FLOW_STAGE_ORDER` 决定，本文件不复制阶段表。
   ========================================================================== */
import { t, LANG, registerDict } from "../i18n.js?v=20261028a";
import {
  Store, listSuperpodRuns, getSuperpodRun, getSuperpodTasks, getSuperpodCoverage,
  getSuperpodBaseline, getSuperpodCapabilities, cancelSuperpodRun,
  createSuperpodRun, uploadImage, listVideos,
} from "../api.js?v=20261028a";
import { icon, esc, notice, card, stat, pill } from "../ui.js";

registerDict({
  zh: {
    "sp.title": "并行分析",
    "sp.sub": "片段粗扫 → 窗口细看 → 证据合并；产物是事实源",
    "sp.empty": "还没有并行分析运行。用下面的表单提交视频或卫星影像。",
    "sp.how.1": "视频：L0 免费信号先覆盖全片（零模型调用），未覆盖区间会显式列出，不写成“没有事件”。",
    "sp.how.2": "影像：全局概览 → 重叠 tile 并行检测 → 候选 tile 视觉复核；没有检测器时由视觉模型按 tile 抽样。",
    "sp.how.3": "每个结论带模型原话与测量，冲突双方保留；成本明细、覆盖账本与降级原因同屏可见。",
    "sp.new": "新建并行分析",
    "sp.newHint": "视频按片段并行粗扫；卫星/航拍影像按 tile 并行扫描，再由视觉模型复核候选。",
    "sp.mediaKind": "输入类型",
    "sp.video": "视频",
    "sp.image": "卫星 / 航拍影像",
    "sp.chooseVideo": "选择已有视频",
    "sp.noVideos": "还没有视频：请先到对话页上传视频，或切换为影像。",
    "sp.uploadHint": "到对话页上传视频后再回来；本页负责提交与查看运行。",
    "sp.imageFile": "影像文件",
    "sp.imageHint": "支持 GeoTIFF/TIFF/PNG/JPEG/WebP/BMP；像素上限由部署配置决定，无 CRS 时只输出像素坐标。",
    "sp.question": "要找什么",
    "sp.questionPh": "例如：找港口里的船；或：粗扫这段视频里值得细看的时间段",
    "sp.modeLabel": "分析模式",
    "sp.modeScan": "粗扫（scan）",
    "sp.modeFocus": "聚焦（focus）",
    "sp.detector": "批量检测器",
    "sp.detectorNone": "不使用（视觉模型抽样扫描 tile）",
    "sp.detectorYolox": "YOLOX-S（COCO 街景兜底，结果标 partial）",
    "sp.detectorUnavailable": "YOLOX 权重不在本机；请先运行 scripts/fetch_smallmodel.sh",
    "sp.vision": "视觉复核",
    "sp.visionHint": "关闭后只跑确定性扫描；没有检测器又没有视觉时不会扫描任何 tile。",
    "sp.advanced": "并发池（可选）",
    "sp.perceptionWorkers": "感知 worker（0=自动）",
    "sp.visionWorkers": "视觉 worker",
    "sp.submit": "提交并行分析",
    "sp.submitting": "提交中…",
    "sp.uploadingImage": "上传影像 {pct}%",
    "sp.imageReady": "影像已上传：{name}（{w}×{h}px）",
    "sp.needMedia": "请选择视频或上传影像。",
    "sp.needQuestion": "写一句要找什么，再提交。",
    "sp.created": "已受理：{run}（{status}）",
    "sp.submitFailed": "提交失败：{reason}",
    "sp.run": "运行",
    "sp.mode": "模式",
    "sp.status": "状态",
    "sp.cost": "成本",
    "sp.coverage": "已细看",
    "sp.opened": "打开",
    "sp.tasks": "任务图",
    "sp.node": "节点",
    "sp.kind": "类型",
    "sp.worker": "Worker",
    "sp.state": "状态",
    "sp.duration": "耗时",
    "sp.degradations": "降级与缺口",
    "sp.none": "无",
    "sp.claims": "结论",
    "sp.conflicts": "冲突（双方保留，未消解前最高 suspected）",
    "sp.targets": "目标列表",
    "sp.tileGrid": "切片覆盖热区",
    "sp.noTargets": "本次没有候选目标（不等于画面中没有目标，见覆盖账本）",
    "sp.pixelsOnly": "无 CRS/仿射：仅输出父图像素坐标，不可与其它影像比较",
    "sp.unscanned": "未覆盖区间（不等于“没有事件”）",
    "sp.boundary": "能力边界",
    "sp.cancel": "取消运行",
    "sp.cancelled": "已请求取消",
    "sp.plan": "计划",
    "sp.created": "提交时间",
    "sp.boundary.throughput": "并发受真实网关吞吐与租户配额约束，不是无限并发",
    "sp.boundary.accuracy": "不承诺全场景准确率；结果按场景包与评测集分层声明",
    "sp.boundary.frame": "帧级 fan-out 默认关闭，只在有子问题/ROI/触发器时启用",
    "sp.baseline": "同预算基线",
    "sp.baselineMissing": "尚未登记基线：不能宣称加速",
    "sp.indexStale": "索引与产物不一致（以产物为准）",
    "sp.note": "说明",
    "sp.st.done": "已完成",
    "sp.st.partial": "部分完成",
    "sp.st.failed": "失败",
    "sp.st.cancelled": "已取消",
  },
  en: {
    "sp.title": "Parallel analysis",
    "sp.sub": "Segment scan → window review → evidence merge; artifacts are the source of truth",
    "sp.empty": "No parallel-analysis runs yet. Submit a video or satellite image with the form below.",
    "sp.how.1": "Video: free L0 signals cover the whole clip first (zero model calls); unscanned intervals are listed explicitly, never written as “nothing happened”.",
    "sp.how.2": "Image: global overview → overlapping tiles in parallel → vision review of candidates; without a detector the vision model samples tiles.",
    "sp.how.3": "Every claim keeps model quotes and measurements; conflicting evidence is retained; costs, coverage and degradations are shown together.",
    "sp.new": "New parallel analysis",
    "sp.newHint": "Videos are scanned segment by segment; satellite/aerial rasters are scanned tile by tile and the vision model reviews candidates.",
    "sp.mediaKind": "Input type",
    "sp.video": "Video",
    "sp.image": "Satellite / aerial image",
    "sp.chooseVideo": "Choose an existing video",
    "sp.noVideos": "No videos yet: upload one on the chat page, or switch to image input.",
    "sp.uploadHint": "Upload a video on the chat page, then return here to submit and inspect runs.",
    "sp.imageFile": "Image file",
    "sp.imageHint": "GeoTIFF/TIFF/PNG/JPEG/WebP/BMP; the pixel limit is deployment-configured. Without CRS only pixel coordinates are reported.",
    "sp.question": "What to find",
    "sp.questionPh": "e.g. find boats in the harbour; or scan this video for segments worth a closer look",
    "sp.modeLabel": "Analysis mode",
    "sp.modeScan": "Scan",
    "sp.modeFocus": "Focus",
    "sp.detector": "Batch detector",
    "sp.detectorNone": "None (the vision model samples tiles)",
    "sp.detectorYolox": "YOLOX-S (COCO street fallback; result is partial)",
    "sp.detectorUnavailable": "YOLOX weights are missing; run scripts/fetch_smallmodel.sh first",
    "sp.vision": "Vision review",
    "sp.visionHint": "Off means deterministic scanning only; with neither a detector nor vision no tile is scanned.",
    "sp.advanced": "Concurrency pools (optional)",
    "sp.perceptionWorkers": "Perception workers (0=auto)",
    "sp.visionWorkers": "Vision workers",
    "sp.submit": "Submit parallel analysis",
    "sp.submitting": "Submitting…",
    "sp.uploadingImage": "Uploading image {pct}%",
    "sp.imageReady": "Image uploaded: {name} ({w}×{h}px)",
    "sp.needMedia": "Choose a video or upload an image.",
    "sp.needQuestion": "Describe what to find before submitting.",
    "sp.created": "Accepted: {run} ({status})",
    "sp.submitFailed": "Submit failed: {reason}",
    "sp.run": "Run",
    "sp.mode": "Mode",
    "sp.status": "Status",
    "sp.cost": "Cost",
    "sp.coverage": "Fine-viewed",
    "sp.opened": "Open",
    "sp.tasks": "Task graph",
    "sp.node": "Node",
    "sp.kind": "Kind",
    "sp.worker": "Worker",
    "sp.state": "State",
    "sp.duration": "Duration",
    "sp.degradations": "Degradations and gaps",
    "sp.none": "None",
    "sp.claims": "Claims",
    "sp.conflicts": "Conflicts (both kept; at most suspected until resolved)",
    "sp.targets": "Targets",
    "sp.tileGrid": "Tile coverage grid",
    "sp.noTargets": "No candidate target (this does not mean the image has none; see the coverage ledger)",
    "sp.pixelsOnly": "No CRS/affine: parent-pixel coordinates only, not comparable across images",
    "sp.unscanned": "Unscanned intervals (not “nothing happened”)",
    "sp.boundary": "Capability boundaries",
    "sp.cancel": "Cancel run",
    "sp.cancelled": "Cancellation requested",
    "sp.plan": "Plan",
    "sp.created": "Submitted",
    "sp.boundary.throughput": "Concurrency is bounded by real gateway throughput and tenant quota; it is not unlimited",
    "sp.boundary.accuracy": "No all-scenario accuracy is promised; results are declared per pack and evaluation set",
    "sp.boundary.frame": "Frame-level fan-out is off by default; it runs only with a sub-question, ROI and trigger",
    "sp.baseline": "Same-budget baseline",
    "sp.baselineMissing": "No baseline registered: no speed-up may be claimed",
    "sp.indexStale": "Index and artifacts disagree (artifacts win)",
    "sp.note": "Notes",
    "sp.st.done": "Succeeded",
    "sp.st.partial": "Partial",
    "sp.st.failed": "Failed",
    "sp.st.cancelled": "Cancelled",
  },
});

const TONE = { succeeded: "ok", partial: "warn", failed: "bad", cancelled: "grey" };
const qs = (name) => new URLSearchParams(location.search).get(name) || "";

function statusPill(status) {
  const key = { succeeded: "sp.st.done", partial: "sp.st.partial",
                failed: "sp.st.failed", cancelled: "sp.st.cancelled" }[status] || "sp.status";
  return pill(esc(t(key)), TONE[status] || "grey");
}

function pct(value) {
  if (value === null || value === undefined) return "—";
  return `${Number(value).toFixed(1)}%`;
}

function cost(summary) {
  const row = summary || {};
  if (row.cost_total === null || row.cost_total === undefined) {
    return `${t("sp.cost")}: ${t("sp.none")} (${esc(row.cost_status || "unavailable")})`;
  }
  return `$${Number(row.cost_total).toFixed(4)} (${esc(row.cost_status || "")})`;
}

export async function view(ctx) {
  ctx.setTitle(t("sp.title"), t("sp.sub"));
  const runId = qs("run");
  try {
    if (runId) return await detail(ctx, runId);
    return await list(ctx);
  } catch (err) {
    ctx.main.innerHTML = card(t("sp.title"),
      `<p class="muted">${esc(err && err.message ? err.message : String(err))}</p>`);
  }
}

async function list(ctx) {
  const live = Store.mode === "api";
  const [runs, videos, caps] = live
    ? await Promise.all([
      listSuperpodRuns(),
      listVideos().catch(() => []),
      getSuperpodCapabilities().catch(() => null),
    ])
    : [[], [], null];
  const yolox = (caps && (caps.detectors || []).find((d) => d.id === "yolox")) || null;
  const rows = runs.map((run) => `
    <tr>
      <td><a href="superpod.html?run=${encodeURIComponent(run.run_id)}">${esc(run.run_id)}</a></td>
      <td>${esc(run.media_kind === "image" ? t("sp.image") : t("sp.video"))}</td>
      <td>${esc(run.mode)}</td>
      <td>${statusPill(run.status)}</td>
      <td>${run.cost_total === null || run.cost_total === undefined ? "—" : "$" + Number(run.cost_total).toFixed(4)}</td>
      <td>${esc(run.created_at || "")}</td>
      <td><a class="btn ghost sm" href="superpod.html?run=${encodeURIComponent(run.run_id)}">${t("sp.opened")}</a></td>
    </tr>`).join("");
  const table = runs.length
    ? `<table class="table">
        <thead><tr><th>${t("sp.run")}</th><th>${t("sp.mediaKind")}</th><th>${t("sp.mode")}</th>
        <th>${t("sp.status")}</th><th>${t("sp.cost")}</th><th>${t("sp.created")}</th><th></th></tr></thead>
        <tbody>${rows}</tbody></table>`
    : `<p class="muted">${t("sp.empty")}</p>`;
  const explain = `<ul>
    <li>${t("sp.how.1")}</li>
    <li>${t("sp.how.2")}</li>
    <li>${t("sp.how.3")}</li>
  </ul>`;
  const form = live ? formCard(videos, yolox) : "";
  ctx.main.innerHTML = `
    <div class="page-head">
      <h1>${esc(t("sp.title"))}</h1>
      <div class="sub">${esc(t("sp.sub"))}</div>
    </div>${form}${card(t("sp.run"), table + explain)}
    <p class="muted">${t("sp.boundary.accuracy")}</p>`;
  if (live) bindForm(ctx, videos);
}

function formCard(videos, yolox) {
  const options = videos.length
    ? videos.map((v) => `<option value="${esc(v.id)}">${esc(v.name || v.id)}</option>`).join("")
    : `<option value="">${esc(t("sp.noVideos"))}</option>`;
  const yoloxDisabled = !(yolox && yolox.available);
  return card(t("sp.new"), `
    <div class="sub-form" id="spForm">
      <div class="sub-field">
        <div class="sub-label">${t("sp.mediaKind")}</div>
        <div class="seg" id="spKind" role="group" aria-label="${esc(t("sp.mediaKind"))}">
          <button type="button" data-kind="video" class="on">${t("sp.video")}</button>
          <button type="button" data-kind="image">${t("sp.image")}</button>
        </div>
        <div class="hint">${t("sp.newHint")}</div>
      </div>
      <div id="spVideoPane" class="sub-field">
        <label class="sub-label" for="spVideo">${t("sp.chooseVideo")}</label>
        <select id="spVideo" ${videos.length ? "" : "disabled"}>${options}</select>
        <div class="hint">${videos.length ? t("sp.uploadHint") : t("sp.noVideos")}</div>
      </div>
      <div id="spImagePane" class="sub-field" hidden>
        <label class="sub-label" for="spImage">${t("sp.imageFile")}</label>
        <input type="file" id="spImage" accept=".tif,.tiff,.png,.jpg,.jpeg,.webp,.bmp">
        <div class="hint" id="spImageState">${t("sp.imageHint")}</div>
      </div>
      <div class="sub-field">
        <label class="sub-label" for="spQuestion">${t("sp.question")}</label>
        <textarea id="spQuestion" rows="2" placeholder="${esc(t("sp.questionPh"))}"></textarea>
      </div>
      <div class="sub-cols" id="spVideoOptions">
        <div class="sub-field">
          <label class="sub-label" for="spMode">${t("sp.modeLabel")}</label>
          <select id="spMode">
            <option value="scan">${t("sp.modeScan")}</option>
            <option value="focus">${t("sp.modeFocus")}</option>
          </select>
        </div>
        <div class="sub-field">
          <div class="sub-label">${t("sp.vision")}</div>
          <label class="hint"><input type="checkbox" id="spVision" checked> ${t("sp.vision")}</label>
        </div>
      </div>
      <div class="sub-cols" id="spImageOptions" hidden>
        <div class="sub-field">
          <label class="sub-label" for="spDetector">${t("sp.detector")}</label>
          <select id="spDetector">
            <option value="none">${t("sp.detectorNone")}</option>
            <option value="yolox" ${yoloxDisabled ? "disabled" : ""}>${t("sp.detectorYolox")}</option>
          </select>
          <div class="hint">${yoloxDisabled ? t("sp.detectorUnavailable") : t("sp.imageHint")}</div>
        </div>
        <div class="sub-field">
          <div class="sub-label">${t("sp.vision")}</div>
          <label class="hint"><input type="checkbox" id="spImageVision" checked> ${t("sp.vision")}</label>
          <div class="hint">${t("sp.visionHint")}</div>
        </div>
      </div>
      <details>
        <summary class="sub-label">${t("sp.advanced")}</summary>
        <div class="sub-cols" style="margin-top:10px;">
          <div class="sub-field">
            <label class="sub-label" for="spPerception">${t("sp.perceptionWorkers")}</label>
            <input type="number" id="spPerception" min="0" max="32" placeholder="0">
          </div>
          <div class="sub-field">
            <label class="sub-label" for="spVisionWorkers">${t("sp.visionWorkers")}</label>
            <input type="number" id="spVisionWorkers" min="1" max="32" placeholder="4">
          </div>
        </div>
      </details>
      <div class="sub-foot">
        <div class="hint" id="spFormMsg"></div>
        <button class="btn" type="button" id="spSubmit">${t("sp.submit")}</button>
      </div>
    </div>`);
}

function bindForm(ctx, videos) {
  const root = ctx.main.querySelector("#spForm");
  if (!root) return;
  const $ = (sel) => root.querySelector(sel);
  const kindSeg = $("#spKind");
  const videoPane = $("#spVideoPane");
  const imagePane = $("#spImagePane");
  const videoOptions = $("#spVideoOptions");
  const imageOptions = $("#spImageOptions");
  const detector = $("#spDetector");
  const imageState = $("#spImageState");
  let kind = "video";
  let uploaded = null;
  const setKind = (next) => {
    kind = next === "image" ? "image" : "video";
    kindSeg.querySelectorAll("button[data-kind]").forEach((btn) => {
      btn.classList.toggle("on", btn.dataset.kind === kind);
      btn.setAttribute("aria-pressed", btn.dataset.kind === kind ? "true" : "false");
    });
    videoPane.hidden = kind !== "video";
    videoOptions.hidden = kind !== "video";
    imagePane.hidden = kind !== "image";
    imageOptions.hidden = kind !== "image";
    $("#spFormMsg").textContent = "";
  };
  kindSeg.addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-kind]");
    if (btn) setKind(btn.dataset.kind);
  });
  $("#spImage").addEventListener("change", () => {
    uploaded = null;
    imageState.textContent = t("sp.imageHint");
  });
  const submit = $("#spSubmit");
  submit.onclick = async () => {
    const question = $("#spQuestion").value.trim();
    if (!question) {
      ctx.notice(t("sp.needQuestion"), "warn");
      return;
    }
    const pool = {};
    const perception = Number($("#spPerception").value || 0);
    const visionWorkers = Number($("#spVisionWorkers").value || 0);
    if (perception > 0) pool.perception_workers = perception;
    if (visionWorkers > 0) pool.vision_workers = visionWorkers;
    submit.disabled = true;
    const msg = $("#spFormMsg");
    try {
      let payload;
      if (kind === "image") {
        let file = $("#spImage").files[0];
        if (!file && uploaded) {
          // 已上传过则复用，不重复上传
          payload = { media_kind: "image", media_id: uploaded.id };
        } else if (!file) {
          ctx.notice(t("sp.needMedia"), "warn");
          submit.disabled = false;
          return;
        } else {
          msg.textContent = t("sp.uploadingImage", { pct: 0 });
          uploaded = await uploadImage(file, {
            onProgress: (pct) => { msg.textContent = t("sp.uploadingImage", { pct }); },
          });
          imageState.textContent = t("sp.imageReady", {
            name: uploaded.name || file.name,
            w: uploaded.width || "?",
            h: uploaded.height || "?",
          });
          file = null;
          // 上传后清空 input，避免二次提交时重复上传同一文件
          $("#spImage").value = "";
          payload = { media_kind: "image", media_id: uploaded.id };
        }
        payload = Object.assign(payload, {
          mode: "scan",
          question,
          vision: $("#spImageVision").checked,
          detector: detector.value || "none",
          pool_sizes: pool,
        });
      } else {
        const videoId = $("#spVideo").value;
        if (!videoId) {
          ctx.notice(t("sp.needMedia"), "warn");
          submit.disabled = false;
          return;
        }
        payload = {
          media_kind: "video", video_id: videoId, mode: $("#spMode").value,
          question, vision: $("#spVision").checked, pool_sizes: pool,
        };
      }
      msg.textContent = t("sp.submitting");
      const result = await createSuperpodRun(payload);
      ctx.notice(t("sp.created", { run: result.run_id, status: result.status }), "ok");
      location.href = `superpod.html?run=${encodeURIComponent(result.run_id)}`;
    } catch (err) {
      submit.disabled = false;
      msg.textContent = t("sp.submitFailed", {
        reason: err && err.message ? err.message : String(err),
      });
      ctx.notice(msg.textContent, "bad");
    }
  };
  setKind("video");
}

async function detail(ctx, runId) {
  const [payload, tasksPayload, coveragePayload] = await Promise.all([
    getSuperpodRun(runId), getSuperpodTasks(runId), getSuperpodCoverage(runId),
  ]);
  const run = payload.run || {};
  const summary = payload.summary || {};
  const coverage = (coveragePayload && coveragePayload.coverage) || {};
  const byScope = (summary.coverage_summary || {}).by_scope || coverage.by_scope || {};
  const fine = byScope.segment ? byScope.segment.fine_pct
    : (byScope.tile ? byScope.tile.fine_pct : null);

  const tasks = (tasksPayload && tasksPayload.tasks) || [];
  const taskRows = tasks.slice(0, 200).map((row) => `
    <tr>
      <td><code>${esc(row.node_id)}</code></td>
      <td>${esc(row.kind)}</td>
      <td>${esc(row.worker_id || "—")}</td>
      <td>${esc(row.state)}${row.skip_reason ? " · " + esc(row.skip_reason) : ""}</td>
      <td>${row.started_at && row.finished_at
        ? Math.max(0, (new Date(row.finished_at) - new Date(row.started_at)) / 1000).toFixed(2) + "s"
        : "—"}</td>
    </tr>`).join("");

  const degradations = (summary.degradations || []).map((row) =>
    `<li>${pill(esc(row.code), "warn")} ${esc(LANG === "zh" ? row.detail_zh : row.detail_en)}</li>`
  ).join("") || `<li class="muted">${t("sp.none")}</li>`;

  const unscanned = ((summary.coverage_summary || {}).unscanned || []).slice(0, 50)
    .map((row) => `<li>${esc(row.camera_id || "")} · ${esc(row.scope_kind || "")}
      ${row.t0 !== null && row.t0 !== undefined ? ` · ${Number(row.t0).toFixed(2)}–${Number(row.t1).toFixed(2)}s` : ""}
      · ${esc(row.reason || "not_observed")}</li>`).join("") ||
    `<li class="muted">${t("sp.none")}</li>`;

  const claims = payload.claims || [];
  const claimRows = claims.map((claim) => `
    <li>${pill(esc(claim.status), claim.status === "confirmed" ? "ok" : "warn")}
      ${esc(LANG === "zh" ? claim.statement_zh : claim.statement_en)}
      <span class="muted">${(claim.evidence_result_ids || []).length} ${t("sp.note")}</span></li>`).join("") ||
    `<li class="muted">${t("sp.none")}</li>`;

  const conflicts = payload.conflicts || [];
  const conflictRows = conflicts.map((row) => `
    <li>${pill(esc(row.axis), "warn")} ${esc(row.notes_zh || row.notes_en || "")}
      <span class="muted">a=${esc(row.a_result_id)} b=${esc(row.b_result_id)}</span></li>`).join("");

  const detections = payload.detections;
  const tiles = payload.tiles || [];
  const noCrs = detections && detections.geo_unavailable_reason;
  const targetRows = (detections && detections.detections || []).slice(0, 100).map((row) => `
    <tr><td>${esc(row.class)}</td>
    <td>${(row.bbox || []).map((v) => Number(v).toFixed(0)).join(", ")}</td>
    <td>${row.geo ? esc(row.geo[0]?.crs || "") : "—"}</td>
    <td>${Number(row.score || 0).toFixed(2)}</td></tr>`).join("");

  const baseline = await loadBaseline(runId);
  const baselineText = baseline
    ? `${baseline.length} × ${esc(baseline[0].baseline_kind)}`
    : t("sp.baselineMissing");
  const mediaLabel = (summary.media_kind || run.media_kind) === "image"
    ? t("sp.image") : t("sp.video");

  ctx.main.innerHTML = `
    ${payload.index_stale ? `<div class="notice warn">${t("sp.indexStale")}</div>` : ""}
    ${noCrs ? `<div class="notice warn">${t("sp.pixelsOnly")}</div>` : ""}
    <div class="stats">
      ${stat(t("sp.status"), statusPill(run.status || summary.status))}
      ${stat(t("sp.mediaKind"), mediaLabel, { small: true })}
      ${stat(t("sp.mode"), esc(summary.mode || run.mode || "—"), { small: true })}
      ${stat(t("sp.coverage"), pct(fine))}
      ${stat(t("sp.cost"), cost(summary), { small: true })}
      ${stat(t("sp.baseline"), baselineText, { small: true })}
    </div>
    ${card(t("sp.plan"), `<div class="kv"><span>plan_hash</span><code>${esc(summary.plan_hash || run.plan_hash || "—")}</code></div>
      <div class="kv"><span>index_reuse</span>${esc(summary.index_reuse || "off")}</div>
      <div class="kv"><span>${t("sp.degradations")}</span></div><ul>${degradations}</ul>`)}
    ${card(t("sp.tasks"), `<table class="table"><thead><tr>
      <th>${t("sp.node")}</th><th>${t("sp.kind")}</th><th>${t("sp.worker")}</th>
      <th>${t("sp.state")}</th><th>${t("sp.duration")}</th></tr></thead>
      <tbody>${taskRows || `<tr><td colspan="5" class="muted">${t("sp.none")}</td></tr>`}</tbody></table>`)}
    ${card(t("sp.unscanned"), `<ul>${unscanned}</ul>
      <p class="muted">${t("sp.note")}: ${t("sp.sub")}</p>`)}
    ${card(t("sp.claims"), `<ul>${claimRows}</ul>`)}
    ${conflicts.length ? card(t("sp.conflicts"), `<ul>${conflictRows}</ul>`) : ""}
    ${(tiles || []).length ? card(t("sp.tileGrid"), tileGrid(tiles, detections)) : ""}
    ${detections ? card(t("sp.targets"), (detections.detections || []).length
      ? `<table class="table"><thead><tr><th>class</th><th>bbox (parent px)</th><th>CRS</th><th>score</th></tr></thead>
         <tbody>${targetRows}</tbody></table>`
      : `<p class="muted">${t("sp.noTargets")}</p>`) : ""}
    ${card(t("sp.boundary"), `<ul>
      <li>${t("sp.boundary.throughput")}</li>
      <li>${t("sp.boundary.accuracy")}</li>
      <li>${t("sp.boundary.frame")}</li></ul>`)}
    ${["queued", "planning", "running", "merging"].includes(run.status)
      ? `<button class="btn danger" id="spCancel">${t("sp.cancel")}</button>` : ""}
  `;

  const cancel = ctx.main.querySelector("#spCancel");
  if (cancel) {
    cancel.onclick = async () => {
      cancel.disabled = true;
      try {
        await cancelSuperpodRun(runId);
        ctx.notice(t("sp.cancelled"), "warn");
      } catch (err) {
        cancel.disabled = false;
        ctx.notice(`${t("sp.cancel")}: ${err && err.message ? err.message : err}`, "bad");
      }
    };
  }
  const caps = await getSuperpodCapabilities().catch(() => null);
  if (caps && caps.batching && !caps.batching.supported) {
    // 能力自描述：批处理未启用时如实显示，不假装支持
    ctx.main.insertAdjacentHTML("beforeend", card(t("sp.boundary"),
      `<p class="muted">${esc(LANG === "zh" ? caps.batching.detail_zh : caps.batching.detail_en)}</p>`));
  }
}

async function loadBaseline(runId) {
  try {
    const data = await getSuperpodBaseline(runId);
    return data.baselines || [];
  } catch { return null; }
}

function taskIdOf(runId) {
  return runId && runId.startsWith("spr_") ? `task_${runId.slice(4)}` : runId;
}


/** 切片覆盖热区：每格面积按比例，颜色表示覆盖等级；目标用圆点标在父图坐标上。 */
function tileGrid(tiles, detections) {
  const parentW = Math.max(...tiles.map((t) => (t.x || 0) + (t.w || 1)), 1);
  const parentH = Math.max(...tiles.map((t) => (t.y || 0) + (t.h || 1)), 1);
  const colour = { done: "#2f855a", failed: "#c53030", skipped: "#a0aec0", pending: "#4a5568" };
  const cells = tiles.map((tile) => {
    const left = 100 * (tile.x || 0) / parentW;
    const top = 100 * (tile.y || 0) / parentH;
    const width = 100 * (tile.w || 1) / parentW;
    const height = 100 * (tile.h || 1) / parentH;
    const bg = colour[tile.state] || colour.pending;
    return `<div title="${esc(tile.tile_id)} · ${esc(tile.state)}"
      style="position:absolute;left:${left}%;top:${top}%;width:${width}%;height:${height}%;
      box-sizing:border-box;border:1px solid rgba(255,255,255,.25);background:${bg}33"></div>`;
  }).join("");
  const dots = (detections && detections.detections || []).map((row) => {
    const box = row.bbox || [0, 0, 0, 0];
    const cx = 100 * ((box[0] + box[2]) / 2) / parentW;
    const cy = 100 * ((box[1] + box[3]) / 2) / parentH;
    return `<span style="position:absolute;left:${cx}%;top:${cy}%;width:8px;height:8px;
      margin:-4px 0 0 -4px;border-radius:50%;background:#f6ad55"></span>`;
  }).join("");
  const maxW = Math.min(920, Math.round(620 * parentW / parentH));
  return `<div style="position:relative;width:100%;max-width:${maxW}px;aspect-ratio:${parentW}/${parentH};
    background:#0f1720;border-radius:8px;overflow:hidden;margin:0 auto">${cells}${dots}</div>
    <p class="muted" style="text-align:center">${tiles.length} tiles · ${parentW}×${parentH}px</p>`;
}
