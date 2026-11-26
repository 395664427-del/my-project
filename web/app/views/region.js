/* ============================================================================
   055 T040 区域登记页（US4 · FR-015/016/017/018/019）
   - 区域组 CRUD（name_zh/en 双语必填）+ 机位成员登记（camera_id + video_id）
   - 拓扑通行边登记（from/to/min_pass_s/max_pass_s）+ reachability 门控预览
   - 时钟标定登记（alignment/offset_s/uncertainty_s/offset_source；unknown⇒offset 空）
   - 墙钟时间线预览（POST /api/regions/timeline）
   纪律：
   - 登记的是元数据，不是分析结论；未知时钟偏移绝不渲染成 0；
   - 一切判定（reachability/对齐三态）来自后端，前端不重算；
   - 缺字段不伪造渲染；错误直出服务端双语 message。
   ========================================================================== */
import { t, LANG, registerDict } from "../i18n.js?v=20261028a";
import {
  Store, listVideos,
  listRegionGroups, createRegionGroup, getRegionGroup, updateRegionGroup, deleteRegionGroup,
  addRegionCamera, removeRegionCamera,
  listRegionEdges, createRegionEdge, updateRegionEdge, deleteRegionEdge,
  regionReachability,
  listRegionCalibrations, createRegionCalibration, updateRegionCalibration,
  regionTimeline,
} from "../api.js?v=20261123a";
import { esc, icon, pill, card, notice, pageHead } from "../ui.js";

registerDict({
  zh: {
    "region.title": "区域登记",
    "region.sub": "相机组 · 机位成员 · 拓扑通行边 · 时钟标定 · 墙钟时间线",
    "region.dev": "当前是只读/演示数据面；区域登记需要平台后端（登录后可用）。",
    "region.intro": "这里登记的是元数据：哪些机位属于同一区域、机位间怎么走、各路的钟差多少。未知时钟偏移不当 0；缺拍摄时间的源在时间线里显式标 unknown。",
    "region.staleNote": "修正拓扑边或时钟标定后，依赖的融合结论会标 stale（版本+1），零重解码重算。",
    "region.groups": "区域组",
    "region.groupCreate": "创建区域组",
    "region.groupEdit": "修改区域组",
    "region.nameZh": "中文名（必填）",
    "region.nameEn": "英文名（必填）",
    "region.nameZhPh": "如：通化站台区",
    "region.nameEnPh": "e.g. Tonghua station area",
    "region.siteId": "站点 ID（可选）",
    "region.create": "创建",
    "region.save": "保存",
    "region.cancelEdit": "取消编辑",
    "region.noGroups": "还没有区域组。先创建一个，再登记机位成员。",
    "region.select": "选择",
    "region.selected": "当前",
    "region.delete": "删除",
    "region.edit": "编辑",
    "region.actions": "操作",
    "region.deleteGroupConfirm": "删除该区域组？依赖的融合结论会标 stale。",
    "region.members": "机位成员",
    "region.cameraId": "机位 ID（必填）",
    "region.cameraIdPh": "如：cam_platform_1",
    "region.videoId": "绑定视频（可选）",
    "region.videoNone": "不绑定媒体",
    "region.displayNameZh": "显示名·中（可选）",
    "region.displayNameEn": "显示名·英（可选）",
    "region.addMember": "登记机位",
    "region.noMembers": "还没有机位成员。登记机位后才能建拓扑边与按组构建时间线。",
    "region.removeMemberConfirm": "移除该机位成员？",
    "region.camera": "机位",
    "region.video": "视频",
    "region.displayName": "显示名",
    "region.edges": "拓扑通行边",
    "region.edgeHint": "登记机位间的通行时间窗口（秒）。跨源接力判定用它门控；未登记拓扑不硬拒（unknown，非 rejected）。",
    "region.fromCamera": "起点机位",
    "region.toCamera": "终点机位",
    "region.minPass": "最短通行（秒，必填）",
    "region.maxPass": "最长通行（秒，可选）",
    "region.confidence": "置信度（可选，默认 0.8）",
    "region.edgeSource": "来源",
    "region.edgeSource.manual": "人工登记",
    "region.edgeSource.measured": "实测",
    "region.addEdge": "登记边",
    "region.editEdge": "修正边",
    "region.noEdges": "还没有拓扑边。",
    "region.edgeVersion": "版本",
    "region.selfLoop": "起点与终点不能相同（禁自环）。",
    "region.minMax": "最短通行不能大于最长通行，且不能为负。",
    "region.needMembers": "先登记机位成员，再登记拓扑边。",
    "region.needFromTo": "请选择起点与终点机位。",
    "region.reach": "接力判定预览（reachability）",
    "region.reachHint": "输出 possible / rejected / unknown 与 trace；未登记边 → unknown（非 rejected）。",
    "region.elapsed": "实际经过（秒）",
    "region.checkReach": "判定",
    "region.verdict": "判定",
    "region.verdict.possible": "可能接力",
    "region.verdict.rejected": "拒绝（时间不符）",
    "region.verdict.unknown": "未知",
    "region.trace": "追溯",
    "region.calibrations": "时钟标定",
    "region.calVideo": "选择视频",
    "region.calHint": "unknown ⇒ 偏移必须为空（不当 0，按 ±60s 扩窗）；measured 需偏移+不确定度（或锚点对推导）；shared 声明共享时基（偏移 0）。",
    "region.alignment": "对齐状态",
    "region.align.shared": "shared · 共享时基",
    "region.align.measured": "measured · 实测偏移",
    "region.align.unknown": "unknown · 未知",
    "region.offsetSource": "偏移来源",
    "region.os.manual": "manual · 人工登记",
    "region.os.anchor": "anchor · 锚点实测",
    "region.os.unknown": "unknown · 未知",
    "region.offset": "偏移（秒）",
    "region.offsetUnknownPh": "unknown 时必须为空",
    "region.uncertainty": "不确定度（秒）",
    "region.basisZh": "依据·中（可选）",
    "region.basisEn": "依据·英（可选）",
    "region.anchorFrom": "锚点 A（毫秒）",
    "region.anchorTo": "锚点 B（毫秒）",
    "region.addCal": "登记标定",
    "region.editCal": "修正标定",
    "region.noCals": "该视频还没有标定记录；时间线将按 unknown 处理（显式声明，不伪造偏移）。",
    "region.calUnknownOffset": "unknown 对齐的偏移必须为空（未知≠0）。",
    "region.calSharedOffset": "shared 对齐的偏移必须为 0 或空。",
    "region.calMeasuredNeed": "measured 需要偏移与不确定度，或提供锚点对由后端推导。",
    "region.calAnchorNeed": "anchor 来源需要两个锚点值（毫秒）。",
    "region.supersedes": "取代",
    "region.timeline": "墙钟时间线预览",
    "region.timelineHint": "用已登记的标定把各源投影到墙钟；缺拍摄时间/标定的源显式 unknown（±60s 扩窗），不伪造偏移 0。",
    "region.timelineGroup": "区域组（可选）",
    "region.timelineGroupNone": "不按组（仅显式选择的视频）",
    "region.timelineSources": "显式选择视频（可与组叠加）",
    "region.buildTimeline": "构建时间线",
    "region.timelineMethod": "口径",
    "region.localTime": "本路时刻",
    "region.wallTime": "墙钟时刻",
    "region.uncertaintyCol": "不确定度",
    "region.declaration": "声明",
    "region.noTimeline": "没有可投影的源（组内未绑定媒体，或未选择视频）。",
    "region.unaligned": "未对齐源（显式声明）",
    "region.needName": "中英文名都必填。",
    "region.needCameraId": "机位 ID 必填。",
    "region.needVideo": "请选择视频。",
    "region.needMinPass": "请填写最短通行时间（秒）。",
    "region.needElapsed": "请填写实际经过时间（秒）。",
    "region.needSources": "请选择区域组或至少一段视频。",
    "region.failed": "操作失败：{reason}",
    "region.saved": "已保存。",
    "region.created": "已创建。",
    "region.deleted": "已删除。",
    "region.staleMarked": "修正已传播：{n} 条依赖融合结论标 stale（版本+1）。",
    "region.busy": "提交中…",
    "region.group": "区域组",
    "region.site": "站点",
    "region.createdAt": "创建时间",
    "region.boundVideo": "绑定媒体",
    "region.noBoundVideo": "未绑定（无时间线投影）",
    "region.wallUnaligned": "未做墙钟对齐",
    "region.cameraFallback": "机位 ID 缺省，用视频 ID 兜底",
  },
  en: {
    "region.title": "Region registration",
    "region.sub": "Camera groups · members · topology pass-time edges · clock calibrations · wall-clock timeline",
    "region.dev": "The read-only/demo data plane is active; region registration needs the platform backend (sign in first).",
    "region.intro": "This page registers metadata: which cameras belong to one region, how objects travel between them, and each camera's clock offset. Unknown offsets are never treated as 0; sources without capture time are explicitly marked unknown in the timeline.",
    "region.staleNote": "Editing a topology edge or clock calibration marks dependent fused conclusions stale (version+1) and recomputes with zero re-decoding.",
    "region.groups": "Region groups",
    "region.groupCreate": "Create region group",
    "region.groupEdit": "Edit region group",
    "region.nameZh": "Chinese name (required)",
    "region.nameEn": "English name (required)",
    "region.nameZhPh": "e.g. Tonghua station area",
    "region.nameEnPh": "e.g. Tonghua station area",
    "region.siteId": "Site ID (optional)",
    "region.create": "Create",
    "region.save": "Save",
    "region.cancelEdit": "Cancel edit",
    "region.noGroups": "No region groups yet. Create one, then register camera members.",
    "region.select": "Select",
    "region.selected": "Current",
    "region.delete": "Delete",
    "region.edit": "Edit",
    "region.actions": "Actions",
    "region.deleteGroupConfirm": "Delete this region group? Dependent fused conclusions will be marked stale.",
    "region.members": "Camera members",
    "region.cameraId": "Camera ID (required)",
    "region.cameraIdPh": "e.g. cam_platform_1",
    "region.videoId": "Bound video (optional)",
    "region.videoNone": "No media bound",
    "region.displayNameZh": "Display name · zh (optional)",
    "region.displayNameEn": "Display name · en (optional)",
    "region.addMember": "Register camera",
    "region.noMembers": "No camera members yet. Register members before creating topology edges or group timelines.",
    "region.removeMemberConfirm": "Remove this camera member?",
    "region.camera": "Camera",
    "region.video": "Video",
    "region.displayName": "Display name",
    "region.edges": "Topology pass-time edges",
    "region.edgeHint": "Register the pass-time window (seconds) between cameras. Cross-source relay verdicts are gated by it; unregistered topology is never hard-rejected (unknown, not rejected).",
    "region.fromCamera": "From camera",
    "region.toCamera": "To camera",
    "region.minPass": "Min pass (s, required)",
    "region.maxPass": "Max pass (s, optional)",
    "region.confidence": "Confidence (optional, default 0.8)",
    "region.edgeSource": "Source",
    "region.edgeSource.manual": "Manual",
    "region.edgeSource.measured": "Measured",
    "region.addEdge": "Register edge",
    "region.editEdge": "Edit edge",
    "region.noEdges": "No topology edges yet.",
    "region.edgeVersion": "Version",
    "region.selfLoop": "From and to must differ (no self-loops).",
    "region.minMax": "Min pass cannot exceed max pass and cannot be negative.",
    "region.needMembers": "Register camera members before creating topology edges.",
    "region.needFromTo": "Select both from and to cameras.",
    "region.reach": "Relay verdict preview (reachability)",
    "region.reachHint": "Outputs possible / rejected / unknown with a trace; no registered edge → unknown (not rejected).",
    "region.elapsed": "Elapsed (s)",
    "region.checkReach": "Check",
    "region.verdict": "Verdict",
    "region.verdict.possible": "Possible relay",
    "region.verdict.rejected": "Rejected (time mismatch)",
    "region.verdict.unknown": "Unknown",
    "region.trace": "Trace",
    "region.calibrations": "Clock calibrations",
    "region.calVideo": "Select video",
    "region.calHint": "unknown ⇒ offset must be empty (never 0; ±60s window expansion); measured needs offset + uncertainty (or an anchor pair to derive it); shared declares a shared timebase (offset 0).",
    "region.alignment": "Alignment",
    "region.align.shared": "shared · shared timebase",
    "region.align.measured": "measured · measured offset",
    "region.align.unknown": "unknown · unknown",
    "region.offsetSource": "Offset source",
    "region.os.manual": "manual · human registration",
    "region.os.anchor": "anchor · anchor measurement",
    "region.os.unknown": "unknown · unknown",
    "region.offset": "Offset (s)",
    "region.offsetUnknownPh": "must be empty for unknown",
    "region.uncertainty": "Uncertainty (s)",
    "region.basisZh": "Basis · zh (optional)",
    "region.basisEn": "Basis · en (optional)",
    "region.anchorFrom": "Anchor A (ms)",
    "region.anchorTo": "Anchor B (ms)",
    "region.addCal": "Register calibration",
    "region.editCal": "Edit calibration",
    "region.noCals": "No calibration for this video; the timeline treats it as unknown (explicit declaration, no fabricated offset).",
    "region.calUnknownOffset": "Offset must be empty for unknown alignment (unknown ≠ 0).",
    "region.calSharedOffset": "Offset must be 0 or empty for shared alignment.",
    "region.calMeasuredNeed": "measured requires offset and uncertainty, or an anchor pair for the backend to derive them.",
    "region.calAnchorNeed": "anchor source requires both anchor values (ms).",
    "region.supersedes": "Supersedes",
    "region.timeline": "Wall-clock timeline preview",
    "region.timelineHint": "Projects each source onto wall clock using registered calibrations; sources without capture time/calibration are explicitly unknown (±60s expansion), never a fabricated offset 0.",
    "region.timelineGroup": "Region group (optional)",
    "region.timelineGroupNone": "No group (explicit videos only)",
    "region.timelineSources": "Explicit videos (may combine with a group)",
    "region.buildTimeline": "Build timeline",
    "region.timelineMethod": "Method",
    "region.localTime": "Local time",
    "region.wallTime": "Wall clock",
    "region.uncertaintyCol": "Uncertainty",
    "region.declaration": "Declaration",
    "region.noTimeline": "No sources to project (no media bound in the group, or no videos selected).",
    "region.unaligned": "Unaligned sources (explicit declarations)",
    "region.needName": "Both Chinese and English names are required.",
    "region.needCameraId": "Camera ID is required.",
    "region.needVideo": "Select a video.",
    "region.needMinPass": "Enter the minimum pass time (s).",
    "region.needElapsed": "Enter the elapsed time (s).",
    "region.needSources": "Select a region group or at least one video.",
    "region.failed": "Operation failed: {reason}",
    "region.saved": "Saved.",
    "region.created": "Created.",
    "region.deleted": "Deleted.",
    "region.staleMarked": "Correction propagated: {n} dependent fused conclusions marked stale (version+1).",
    "region.busy": "Submitting…",
    "region.group": "Region group",
    "region.site": "Site",
    "region.createdAt": "Created",
    "region.boundVideo": "Bound media",
    "region.noBoundVideo": "Not bound (no timeline projection)",
    "region.wallUnaligned": "No wall-clock alignment",
    "region.cameraFallback": "Camera ID missing; video ID used as fallback",
  },
});

const lx = (obj) => (obj && (obj[LANG] || obj.zh || obj.en)) || "";
const ALIGN_TONE = { shared: "ok", measured: "ok", unknown: "warn" };
const VERDICT_TONE = { possible: "ok", rejected: "bad", unknown: "grey" };

/** 数值解析：空串→null；非法→undefined（调用方据此报错，不发请求）。 */
function numOrNull(raw) {
  const s = String(raw ?? "").trim();
  if (!s) return null;
  const n = Number(s);
  return Number.isFinite(n) ? n : undefined;
}

function alignPill(alignment) {
  const key = `region.align.${alignment}`;
  const label = t(key) === key ? String(alignment || "—") : t(key);
  return pill(esc(label), ALIGN_TONE[alignment] || "grey");
}

export async function view(ctx) {
  ctx.setTitle(t("region.title"), t("region.sub"));
  const live = Store.mode === "api";
  const state = {
    groups: [], videos: [], sel: "", detail: null, edges: [],
    calVideo: "", cals: [], timeline: null, reach: null,
    editing: null, msg: null, busy: "",
    tlGroup: "", tlSources: new Set(),
  };

  if (live) {
    try {
      const [groups, videos] = await Promise.all([
        listRegionGroups(), listVideos().catch(() => []),
      ]);
      state.groups = groups;
      state.videos = videos;
      const preset = new URLSearchParams(location.search).get("group") || "";
      if (preset && groups.some((g) => g.group_id === preset)) state.sel = preset;
      else if (groups.length) state.sel = groups[0].group_id;
      if (state.sel) await loadGroup(state);
      if (videos.length) {
        state.calVideo = videos[0].id;
        await loadCals(state);
      }
    } catch (e) {
      state.msg = { text: t("region.failed", { reason: e?.message || String(e) }), tone: "bad" };
    }
  }

  async function loadGroup(s) {
    const [detail, edges] = await Promise.all([
      getRegionGroup(s.sel), listRegionEdges(s.sel),
    ]);
    s.detail = detail;
    s.edges = edges;
    s.reach = null;
  }
  async function loadCals(s) {
    s.cals = s.calVideo ? await listRegionCalibrations(s.calVideo) : [];
  }
  function fail(e) {
    state.msg = { text: t("region.failed", { reason: e?.message || String(e) }), tone: "bad" };
  }
  function ok(text) { state.msg = { text, tone: "ok" }; }

  function render() {
    if (!live) {
      ctx.main.innerHTML = `${pageHead(esc(t("region.title")), esc(t("region.sub")))}
        ${notice(esc(t("region.dev")), "warn")}
        ${card(t("region.groups"), `<p class="muted">${esc(t("region.intro"))}</p>
          <p class="muted">${esc(t("region.staleNote"))}</p>`)}
        ${card(t("region.edges"), `<p class="muted">${esc(t("region.edgeHint"))}</p>`)}
        ${card(t("region.calibrations"), `<p class="muted">${esc(t("region.calHint"))}</p>`)}
        ${card(t("region.timeline"), `<p class="muted">${esc(t("region.timelineHint"))}</p>`)}`;
      return;
    }
    const msg = state.msg
      ? notice(esc(state.msg.text), state.msg.tone === "ok" ? "ok" : "bad") : "";
    ctx.main.innerHTML = `${pageHead(esc(t("region.title")), esc(t("region.sub")))}
      ${msg}
      <div class="hint" style="margin-bottom:10px;">${esc(t("region.intro"))}</div>
      ${groupsHtml()}
      ${state.sel && state.detail ? membersHtml() : ""}
      ${state.sel && state.detail ? edgesHtml() : ""}
      ${calibrationsHtml()}
      ${timelineHtml()}
      <div class="hint" style="margin-top:10px;">${esc(t("region.staleNote"))}</div>`;
    bind();
  }

  // ---- 区域组 ---------------------------------------------------------------
  function groupsHtml() {
    const ed = state.editing?.kind === "group" ? state.editing : null;
    const rows = state.groups.map((g) => `
      <tr>
        <td>${esc(LANG === "en" ? (g.name_en || g.name_zh) : (g.name_zh || g.name_en))}
          ${g.group_id === state.sel ? pill(esc(t("region.selected")), "ok") : ""}</td>
        <td class="mono">${esc(g.site_id || "—")}</td>
        <td class="mono">${esc(g.created_at || "")}</td>
        <td class="row" style="gap:6px;">
          <button class="btn sm" data-select-group="${esc(g.group_id)}">${esc(t("region.select"))}</button>
          <button class="btn sm ghost" data-edit-group="${esc(g.group_id)}">${esc(t("region.edit"))}</button>
          <button class="btn sm ghost" data-del-group="${esc(g.group_id)}">${icon("trash", { size: 13 })}${esc(t("region.delete"))}</button>
        </td>
      </tr>`).join("");
    const form = `
      <div class="sub-form" id="rgGroupForm" style="margin-top:12px;">
        <div class="sub-label">${esc(ed ? t("region.groupEdit") : t("region.groupCreate"))}</div>
        <div class="sub-cols">
          <div class="sub-field">
            <label class="sub-label" for="rgNameZh">${esc(t("region.nameZh"))}</label>
            <input id="rgNameZh" value="${esc(ed?.name_zh || "")}" placeholder="${esc(t("region.nameZhPh"))}">
          </div>
          <div class="sub-field">
            <label class="sub-label" for="rgNameEn">${esc(t("region.nameEn"))}</label>
            <input id="rgNameEn" value="${esc(ed?.name_en || "")}" placeholder="${esc(t("region.nameEnPh"))}">
          </div>
        </div>
        <div class="sub-field">
          <label class="sub-label" for="rgSite">${esc(t("region.siteId"))}</label>
          <input id="rgSite" value="${esc(ed?.site_id || "")}" placeholder="site_…">
        </div>
        <div class="sub-foot">
          <div class="hint">${esc(t("region.needName"))}</div>
          <div class="row" style="gap:8px;">
            ${ed ? `<button class="btn ghost" type="button" id="rgGroupCancel">${esc(t("region.cancelEdit"))}</button>` : ""}
            <button class="btn primary" type="button" id="rgGroupSubmit" ${state.busy ? "disabled" : ""}>
              ${esc(ed ? t("region.save") : t("region.create"))}</button>
          </div>
        </div>
      </div>`;
    return card(t("region.groups"), `
      ${state.groups.length ? `<table class="table">
        <thead><tr><th>${esc(t("region.group"))}</th><th>${esc(t("region.site"))}</th>
        <th>${esc(t("region.createdAt"))}</th><th>${esc(t("region.actions"))}</th></tr></thead>
        <tbody>${rows}</tbody></table>` : `<p class="muted">${esc(t("region.noGroups"))}</p>`}
      ${form}`);
  }

  // ---- 机位成员 -------------------------------------------------------------
  function membersHtml() {
    const cams = state.detail.cameras || [];
    const videoOptions = [`<option value="">${esc(t("region.videoNone"))}</option>`,
      ...state.videos.map((v) => `<option value="${esc(v.id)}">${esc(v.name || v.id)}</option>`)].join("");
    const rows = cams.map((c) => {
      const video = state.videos.find((v) => v.id === c.video_id);
      return `<tr>
        <td class="mono">${esc(c.camera_id)}</td>
        <td>${c.video_id ? esc(video?.name || c.video_id) : `<span class="muted">${esc(t("region.noBoundVideo"))}</span>`}</td>
        <td>${esc(LANG === "en" ? (c.display_name_en || c.display_name_zh || "—") : (c.display_name_zh || c.display_name_en || "—"))}</td>
        <td><button class="btn sm ghost" data-del-camera="${esc(c.camera_id)}">${icon("trash", { size: 13 })}${esc(t("region.delete"))}</button></td>
      </tr>`;
    }).join("");
    return card(`${t("region.members")} · ${esc(LANG === "en" ? (state.detail.name_en || state.detail.name_zh) : (state.detail.name_zh || state.detail.name_en))}`, `
      ${cams.length ? `<table class="table">
        <thead><tr><th>${esc(t("region.camera"))}</th><th>${esc(t("region.boundVideo"))}</th>
        <th>${esc(t("region.displayName"))}</th><th>${esc(t("region.actions"))}</th></tr></thead>
        <tbody>${rows}</tbody></table>` : `<p class="muted">${esc(t("region.noMembers"))}</p>`}
      <div class="sub-form" id="rgCameraForm" style="margin-top:12px;">
        <div class="sub-cols">
          <div class="sub-field">
            <label class="sub-label" for="rgCamId">${esc(t("region.cameraId"))}</label>
            <input id="rgCamId" placeholder="${esc(t("region.cameraIdPh"))}">
          </div>
          <div class="sub-field">
            <label class="sub-label" for="rgCamVideo">${esc(t("region.videoId"))}</label>
            <select id="rgCamVideo">${videoOptions}</select>
          </div>
        </div>
        <div class="sub-cols">
          <div class="sub-field">
            <label class="sub-label" for="rgCamZh">${esc(t("region.displayNameZh"))}</label>
            <input id="rgCamZh">
          </div>
          <div class="sub-field">
            <label class="sub-label" for="rgCamEn">${esc(t("region.displayNameEn"))}</label>
            <input id="rgCamEn">
          </div>
        </div>
        <div class="sub-foot">
          <div class="hint"></div>
          <button class="btn" type="button" id="rgCamSubmit" ${state.busy ? "disabled" : ""}>${esc(t("region.addMember"))}</button>
        </div>
      </div>`);
  }

  // ---- 拓扑边 + reachability ------------------------------------------------
  function edgesHtml() {
    const cams = (state.detail.cameras || []).map((c) => c.camera_id);
    const ed = state.editing?.kind === "edge" ? state.editing : null;
    const camOptions = (selected) => cams.map((c) =>
      `<option value="${esc(c)}" ${c === selected ? "selected" : ""}>${esc(c)}</option>`).join("");
    const rows = state.edges.map((e) => `
      <tr>
        <td class="mono">${esc(e.from_camera)} → ${esc(e.to_camera)}</td>
        <td>${esc(String(e.min_pass_s))}${e.max_pass_s != null ? `–${esc(String(e.max_pass_s))}` : "+"}s</td>
        <td>${esc(String(e.confidence ?? "—"))}</td>
        <td>${esc(t(`region.edgeSource.${e.source}`) === `region.edgeSource.${e.source}` ? (e.source || "—") : t(`region.edgeSource.${e.source}`))}</td>
        <td>v${esc(String(e.version ?? 1))}</td>
        <td class="row" style="gap:6px;">
          <button class="btn sm ghost" data-edit-edge="${esc(e.edge_id)}">${esc(t("region.edit"))}</button>
          <button class="btn sm ghost" data-del-edge="${esc(e.edge_id)}">${icon("trash", { size: 13 })}</button>
        </td>
      </tr>`).join("");
    const reach = state.reach ? reachHtml(state.reach) : "";
    const noMembers = !cams.length;
    return card(t("region.edges"), `
      <div class="hint" style="margin-bottom:8px;">${esc(t("region.edgeHint"))}</div>
      ${state.edges.length ? `<table class="table">
        <thead><tr><th>${esc(t("region.fromCamera"))} → ${esc(t("region.toCamera"))}</th>
        <th>${esc(t("region.minPass"))} / ${esc(t("region.maxPass"))}</th><th>${esc(t("region.confidence"))}</th>
        <th>${esc(t("region.edgeSource"))}</th><th>${esc(t("region.edgeVersion"))}</th><th>${esc(t("region.actions"))}</th></tr></thead>
        <tbody>${rows}</tbody></table>` : `<p class="muted">${esc(t("region.noEdges"))}</p>`}
      ${noMembers ? `<p class="muted">${esc(t("region.needMembers"))}</p>` : `
      <div class="sub-form" id="rgEdgeForm" style="margin-top:12px;">
        <div class="sub-label">${esc(ed ? t("region.editEdge") : t("region.addEdge"))}</div>
        <div class="sub-cols">
          <div class="sub-field">
            <label class="sub-label" for="rgEdgeFrom">${esc(t("region.fromCamera"))}</label>
            <select id="rgEdgeFrom" ${ed ? "disabled" : ""}>${camOptions(ed?.from_camera || cams[0])}</select>
          </div>
          <div class="sub-field">
            <label class="sub-label" for="rgEdgeTo">${esc(t("region.toCamera"))}</label>
            <select id="rgEdgeTo" ${ed ? "disabled" : ""}>${camOptions(ed?.to_camera || cams[1] || cams[0])}</select>
          </div>
        </div>
        <div class="sub-cols">
          <div class="sub-field">
            <label class="sub-label" for="rgEdgeMin">${esc(t("region.minPass"))}</label>
            <input id="rgEdgeMin" type="number" min="0" step="0.1" value="${ed ? esc(String(ed.min_pass_s ?? "")) : ""}">
          </div>
          <div class="sub-field">
            <label class="sub-label" for="rgEdgeMax">${esc(t("region.maxPass"))}</label>
            <input id="rgEdgeMax" type="number" min="0" step="0.1" value="${ed?.max_pass_s != null ? esc(String(ed.max_pass_s)) : ""}">
          </div>
        </div>
        <div class="sub-cols">
          <div class="sub-field">
            <label class="sub-label" for="rgEdgeConf">${esc(t("region.confidence"))}</label>
            <input id="rgEdgeConf" type="number" min="0" max="1" step="0.05" value="${ed ? esc(String(ed.confidence ?? "")) : ""}" placeholder="0.8">
          </div>
          <div class="sub-field">
            <label class="sub-label" for="rgEdgeSource">${esc(t("region.edgeSource"))}</label>
            <select id="rgEdgeSource">
              <option value="manual" ${ed?.source === "manual" || !ed ? "selected" : ""}>${esc(t("region.edgeSource.manual"))}</option>
              <option value="measured" ${ed?.source === "measured" ? "selected" : ""}>${esc(t("region.edgeSource.measured"))}</option>
            </select>
          </div>
        </div>
        <div class="sub-foot">
          <div class="hint">${esc(t("region.staleNote"))}</div>
          <div class="row" style="gap:8px;">
            ${ed ? `<button class="btn ghost" type="button" id="rgEdgeCancel">${esc(t("region.cancelEdit"))}</button>` : ""}
            <button class="btn" type="button" id="rgEdgeSubmit" ${state.busy ? "disabled" : ""}>${esc(ed ? t("region.save") : t("region.addEdge"))}</button>
          </div>
        </div>
      </div>
      <div class="sub-form" id="rgReachForm" style="margin-top:16px;">
        <div class="sub-label">${esc(t("region.reach"))}</div>
        <div class="hint">${esc(t("region.reachHint"))}</div>
        <div class="sub-cols">
          <div class="sub-field">
            <label class="sub-label" for="rgReachFrom">${esc(t("region.fromCamera"))}</label>
            <select id="rgReachFrom">${camOptions(cams[0])}</select>
          </div>
          <div class="sub-field">
            <label class="sub-label" for="rgReachTo">${esc(t("region.toCamera"))}</label>
            <select id="rgReachTo">${camOptions(cams[1] || cams[0])}</select>
          </div>
        </div>
        <div class="sub-field">
          <label class="sub-label" for="rgReachElapsed">${esc(t("region.elapsed"))}</label>
          <input id="rgReachElapsed" type="number" min="0" step="0.1" placeholder="8">
        </div>
        <div class="sub-foot">
          <div class="hint"></div>
          <button class="btn" type="button" id="rgReachSubmit" ${state.busy ? "disabled" : ""}>${esc(t("region.checkReach"))}</button>
        </div>
        ${reach}
      </div>`}`);
  }

  function reachHtml(r) {
    const verdict = String(r.verdict || "unknown");
    const vkey = `region.verdict.${verdict}`;
    const vlabel = t(vkey) === vkey ? verdict : t(vkey);
    const trace = r.trace_summary || {};
    const edge = trace.edge
      ? `${trace.edge.from_camera || ""} → ${trace.edge.to_camera || ""} [${trace.edge.min_pass_s ?? "?"}${trace.edge.max_pass_s != null ? `–${trace.edge.max_pass_s}` : "+"}s]`
      : "—";
    const window = Array.isArray(trace.allowed_window)
      ? `${trace.allowed_window[0]}–${trace.allowed_window[1]}s`
      : (trace.allowed_window != null ? String(trace.allowed_window) : "—");
    return `<div style="margin-top:10px;">
      ${pill(esc(vlabel), VERDICT_TONE[verdict] || "grey")}
      <span class="mono hint"> ${esc(r.reason_code || "")}</span>
      <div class="hint" style="margin-top:6px;">${esc(t("region.trace"))}:
        offset_s=${trace.offset_s == null ? "unknown" : esc(String(trace.offset_s))} ·
        elapsed_s=${esc(String(trace.elapsed_s ?? r.elapsed_s ?? "—"))} ·
        edge=${esc(edge)} · window=${esc(window)}</div>
      ${r.declaration_zh || r.declaration_en ? `<div class="hint">${esc(lx(r))}</div>` : ""}
    </div>`;
  }

  // ---- 时钟标定 -------------------------------------------------------------
  function calibrationsHtml() {
    const ed = state.editing?.kind === "cal" ? state.editing : null;
    const videoOptions = state.videos.map((v) =>
      `<option value="${esc(v.id)}" ${v.id === state.calVideo ? "selected" : ""}>${esc(v.name || v.id)}</option>`).join("");
    const rows = state.cals.map((c) => `
      <tr>
        <td>${alignPill(c.alignment)}</td>
        <td>${esc(t(`region.os.${c.offset_source}`) === `region.os.${c.offset_source}` ? (c.offset_source || "—") : t(`region.os.${c.offset_source}`))}</td>
        <td class="mono">${c.offset_s == null ? "null" : esc(String(c.offset_s))}</td>
        <td class="mono">${c.uncertainty_s == null ? "—" : `±${esc(String(c.uncertainty_s))}s`}</td>
        <td>v${esc(String(c.version ?? 1))}${c.supersedes ? ` <span class="hint">(${esc(t("region.supersedes"))} ${esc(String(c.supersedes).slice(0, 12))}…)</span>` : ""}</td>
        <td><button class="btn sm ghost" data-edit-cal="${esc(c.calibration_id)}">${esc(t("region.edit"))}</button></td>
      </tr>`).join("");
    const alignment = ed?.alignment || "unknown";
    const offsetSource = ed?.offset_source || "unknown";
    const offsetDisabled = alignment === "unknown";
    return card(t("region.calibrations"), `
      <div class="hint" style="margin-bottom:8px;">${esc(t("region.calHint"))}</div>
      <div class="sub-field" style="max-width:420px;">
        <label class="sub-label" for="rgCalVideo">${esc(t("region.calVideo"))}</label>
        <select id="rgCalVideo" ${state.videos.length ? "" : "disabled"}>${videoOptions || `<option value="">—</option>`}</select>
      </div>
      ${state.calVideo ? (state.cals.length ? `<table class="table" style="margin-top:10px;">
        <thead><tr><th>${esc(t("region.alignment"))}</th><th>${esc(t("region.offsetSource"))}</th>
        <th>${esc(t("region.offset"))}</th><th>${esc(t("region.uncertainty"))}</th>
        <th>${esc(t("region.edgeVersion"))}</th><th>${esc(t("region.actions"))}</th></tr></thead>
        <tbody>${rows}</tbody></table>` : `<p class="muted" style="margin-top:10px;">${esc(t("region.noCals"))}</p>`) : ""}
      ${state.calVideo ? `
      <div class="sub-form" id="rgCalForm" style="margin-top:12px;">
        <div class="sub-label">${esc(ed ? t("region.editCal") : t("region.addCal"))}</div>
        <div class="sub-cols">
          <div class="sub-field">
            <label class="sub-label" for="rgCalAlign">${esc(t("region.alignment"))}</label>
            <select id="rgCalAlign">
              <option value="unknown" ${alignment === "unknown" ? "selected" : ""}>${esc(t("region.align.unknown"))}</option>
              <option value="shared" ${alignment === "shared" ? "selected" : ""}>${esc(t("region.align.shared"))}</option>
              <option value="measured" ${alignment === "measured" ? "selected" : ""}>${esc(t("region.align.measured"))}</option>
            </select>
          </div>
          <div class="sub-field">
            <label class="sub-label" for="rgCalSource">${esc(t("region.offsetSource"))}</label>
            <select id="rgCalSource">
              <option value="unknown" ${offsetSource === "unknown" ? "selected" : ""}>${esc(t("region.os.unknown"))}</option>
              <option value="manual" ${offsetSource === "manual" ? "selected" : ""}>${esc(t("region.os.manual"))}</option>
              <option value="anchor" ${offsetSource === "anchor" ? "selected" : ""}>${esc(t("region.os.anchor"))}</option>
            </select>
          </div>
        </div>
        <div class="sub-cols">
          <div class="sub-field">
            <label class="sub-label" for="rgCalOffset">${esc(t("region.offset"))}</label>
            <input id="rgCalOffset" type="number" step="0.001" ${offsetDisabled ? "disabled" : ""}
              value="${ed?.offset_s != null ? esc(String(ed.offset_s)) : ""}"
              placeholder="${esc(offsetDisabled ? t("region.offsetUnknownPh") : "0.0")}">
          </div>
          <div class="sub-field">
            <label class="sub-label" for="rgCalUnc">${esc(t("region.uncertainty"))}</label>
            <input id="rgCalUnc" type="number" min="0" step="0.1" value="${ed?.uncertainty_s != null ? esc(String(ed.uncertainty_s)) : ""}" placeholder="60">
          </div>
        </div>
        <div class="sub-cols" id="rgCalAnchors" ${offsetSource === "anchor" ? "" : "hidden"}>
          <div class="sub-field">
            <label class="sub-label" for="rgCalAnchorFrom">${esc(t("region.anchorFrom"))}</label>
            <input id="rgCalAnchorFrom" type="number" step="1" value="${ed?.anchor_from_ms != null ? esc(String(ed.anchor_from_ms)) : ""}">
          </div>
          <div class="sub-field">
            <label class="sub-label" for="rgCalAnchorTo">${esc(t("region.anchorTo"))}</label>
            <input id="rgCalAnchorTo" type="number" step="1" value="${ed?.anchor_to_ms != null ? esc(String(ed.anchor_to_ms)) : ""}">
          </div>
        </div>
        <div class="sub-cols">
          <div class="sub-field">
            <label class="sub-label" for="rgCalBasisZh">${esc(t("region.basisZh"))}</label>
            <input id="rgCalBasisZh" value="${esc(ed?.basis_zh || "")}">
          </div>
          <div class="sub-field">
            <label class="sub-label" for="rgCalBasisEn">${esc(t("region.basisEn"))}</label>
            <input id="rgCalBasisEn" value="${esc(ed?.basis_en || "")}">
          </div>
        </div>
        <div class="sub-foot">
          <div class="hint">${esc(t("region.staleNote"))}</div>
          <div class="row" style="gap:8px;">
            ${ed ? `<button class="btn ghost" type="button" id="rgCalCancel">${esc(t("region.cancelEdit"))}</button>` : ""}
            <button class="btn" type="button" id="rgCalSubmit" ${state.busy ? "disabled" : ""}>${esc(ed ? t("region.save") : t("region.addCal"))}</button>
          </div>
        </div>
      </div>` : ""}`);
  }

  // ---- 墙钟时间线 -----------------------------------------------------------
  function timelineHtml() {
    const groupOptions = [`<option value="">${esc(t("region.timelineGroupNone"))}</option>`,
      ...state.groups.map((g) => `<option value="${esc(g.group_id)}" ${g.group_id === (state.tlGroup || state.sel) ? "selected" : ""}>
        ${esc(LANG === "en" ? (g.name_en || g.name_zh) : (g.name_zh || g.name_en))}</option>`)].join("");
    const checks = state.videos.map((v) => `
      <label class="hint" style="display:flex;gap:6px;align-items:center;">
        <input type="checkbox" data-tl-video value="${esc(v.id)}" ${state.tlSources.has(v.id) ? "checked" : ""}>
        <span class="mono">${esc(v.name || v.id)}</span>
        ${v.capture_time ? pill(esc(v.capture_time), "grey") : pill(esc(t("region.align.unknown")), "warn")}
      </label>`).join("");
    const tl = state.timeline;
    let preview = "";
    if (tl) {
      const items = tl.items || [];
      const rows = items.map((it) => `<tr>
        <td class="mono">${esc(it.source_camera_id || it.source_video_id || "")}</td>
        <td class="mono">${it.local_t_start != null ? `${esc(String(it.local_t_start))}–${esc(String(it.local_t_end ?? "?"))}s` : "—"}</td>
        <td class="mono">${it.wall_start || it.wall_end
          ? `${esc(it.wall_start || "?")} → ${esc(it.wall_end || "?")}`
          : `<span class="muted">${esc(t("region.wallUnaligned"))}</span>`}</td>
        <td>${alignPill(it.alignment)}</td>
        <td class="mono">±${esc(String(it.uncertainty_s ?? "—"))}s</td>
        <td class="hint">${esc(lx(it))}${it.camera_id_fallback ? ` · ${esc(t("region.cameraFallback"))}` : ""}</td>
      </tr>`).join("");
      const unaligned = (tl.unaligned_sources || []).map((u) =>
        `<div class="hint">· <span class="mono">${esc(u.source_id || u.camera_id || "")}</span> — ${esc(lx(u))} (±${esc(String(u.uncertainty_s ?? 60))}s)</div>`).join("");
      preview = `
        ${tl.method ? `<div class="hint" style="margin-top:10px;">${esc(t("region.timelineMethod"))}: <span class="mono">${esc(tl.method)}</span></div>` : ""}
        ${items.length ? `<table class="table" style="margin-top:8px;">
          <thead><tr><th>${esc(t("region.camera"))}</th><th>${esc(t("region.localTime"))}</th>
          <th>${esc(t("region.wallTime"))}</th><th>${esc(t("region.alignment"))}</th>
          <th>${esc(t("region.uncertaintyCol"))}</th><th>${esc(t("region.declaration"))}</th></tr></thead>
          <tbody>${rows}</tbody></table>` : `<p class="muted" style="margin-top:8px;">${esc(t("region.noTimeline"))}</p>`}
        ${unaligned ? `<div style="margin-top:8px;"><div class="sub-label">${esc(t("region.unaligned"))}</div>${unaligned}</div>` : ""}
        ${tl.declaration_zh || tl.declaration_en ? `<div class="hint" style="margin-top:6px;">${esc(lx(tl))}</div>` : ""}`;
    }
    return card(t("region.timeline"), `
      <div class="hint" style="margin-bottom:8px;">${esc(t("region.timelineHint"))}</div>
      <div class="sub-field" style="max-width:420px;">
        <label class="sub-label" for="rgTlGroup">${esc(t("region.timelineGroup"))}</label>
        <select id="rgTlGroup">${groupOptions}</select>
      </div>
      <div class="sub-field" style="margin-top:10px;">
        <div class="sub-label">${esc(t("region.timelineSources"))}</div>
        <div class="row wrap" style="gap:10px;">${checks || `<span class="muted">—</span>`}</div>
      </div>
      <div class="sub-foot" style="margin-top:10px;">
        <div class="hint"></div>
        <button class="btn" type="button" id="rgTlSubmit" ${state.busy ? "disabled" : ""}>${icon("clock", { size: 14 })}${esc(t("region.buildTimeline"))}</button>
      </div>
      ${preview}`);
  }

  // ---- 事件绑定 -------------------------------------------------------------
  function bind() {
    const $ = (sel) => ctx.main.querySelector(sel);
    const val = (sel) => ($(sel)?.value ?? "").trim();
    const setMsg = (m) => { state.msg = m; };

    ctx.main.querySelectorAll("[data-select-group]").forEach((b) => {
      b.onclick = async () => {
        state.sel = b.dataset.selectGroup; state.editing = null; state.busy = "select"; render();
        try { await loadGroup(state); } catch (e) { fail(e); }
        state.busy = ""; render();
      };
    });
    ctx.main.querySelectorAll("[data-edit-group]").forEach((b) => {
      b.onclick = () => {
        const g = state.groups.find((x) => x.group_id === b.dataset.editGroup);
        if (g) { state.editing = { kind: "group", ...g }; render(); }
      };
    });
    ctx.main.querySelectorAll("[data-del-group]").forEach((b) => {
      b.onclick = async () => {
        if (!window.confirm(t("region.deleteGroupConfirm"))) return;
        state.busy = "del"; render();
        try {
          await deleteRegionGroup(b.dataset.delGroup);
          state.groups = await listRegionGroups();
          if (state.sel === b.dataset.delGroup) {
            state.sel = state.groups[0]?.group_id || "";
            state.detail = null; state.edges = [];
            if (state.sel) await loadGroup(state);
          }
          ok(t("region.deleted"));
        } catch (e) { fail(e); }
        state.busy = ""; render();
      };
    });
    const groupSubmit = $("#rgGroupSubmit");
    if (groupSubmit) groupSubmit.onclick = async () => {
      const name_zh = val("#rgNameZh"), name_en = val("#rgNameEn"), site_id = val("#rgSite");
      if (!name_zh || !name_en) { setMsg({ text: t("region.needName"), tone: "bad" }); render(); return; }
      state.busy = "group"; render();
      try {
        const ed = state.editing?.kind === "group" ? state.editing : null;
        if (ed) {
          await updateRegionGroup(ed.group_id, { name_zh, name_en, site_id });
          ok(t("region.saved"));
        } else {
          const g = await createRegionGroup({ name_zh, name_en, site_id });
          state.sel = g.group_id;
          ok(t("region.created"));
        }
        state.editing = null;
        state.groups = await listRegionGroups();
        if (state.sel) await loadGroup(state);
      } catch (e) { fail(e); }
      state.busy = ""; render();
    };
    const groupCancel = $("#rgGroupCancel");
    if (groupCancel) groupCancel.onclick = () => { state.editing = null; render(); };

    const camSubmit = $("#rgCamSubmit");
    if (camSubmit) camSubmit.onclick = async () => {
      const camera_id = val("#rgCamId");
      if (!camera_id) { setMsg({ text: t("region.needCameraId"), tone: "bad" }); render(); return; }
      state.busy = "cam"; render();
      try {
        await addRegionCamera(state.sel, {
          camera_id, video_id: val("#rgCamVideo"),
          display_name_zh: val("#rgCamZh"), display_name_en: val("#rgCamEn"),
        });
        await loadGroup(state);
        ok(t("region.created"));
      } catch (e) { fail(e); }
      state.busy = ""; render();
    };
    ctx.main.querySelectorAll("[data-del-camera]").forEach((b) => {
      b.onclick = async () => {
        if (!window.confirm(t("region.removeMemberConfirm"))) return;
        state.busy = "cam"; render();
        try {
          await removeRegionCamera(state.sel, b.dataset.delCamera);
          await loadGroup(state);
          ok(t("region.deleted"));
        } catch (e) { fail(e); }
        state.busy = ""; render();
      };
    });

    const edgeSubmit = $("#rgEdgeSubmit");
    if (edgeSubmit) edgeSubmit.onclick = async () => {
      const ed = state.editing?.kind === "edge" ? state.editing : null;
      const from_camera = ed?.from_camera || val("#rgEdgeFrom");
      const to_camera = ed?.to_camera || val("#rgEdgeTo");
      const min_pass_s = numOrNull(val("#rgEdgeMin"));
      const max_pass_s = numOrNull(val("#rgEdgeMax"));
      const confidence = numOrNull(val("#rgEdgeConf"));
      if (!from_camera || !to_camera) { setMsg({ text: t("region.needFromTo"), tone: "bad" }); render(); return; }
      if (from_camera === to_camera) { setMsg({ text: t("region.selfLoop"), tone: "bad" }); render(); return; }
      if (min_pass_s == null || min_pass_s === undefined || min_pass_s < 0
        || (max_pass_s != null && (max_pass_s === undefined || max_pass_s < min_pass_s))) {
        setMsg({ text: min_pass_s == null ? t("region.needMinPass") : t("region.minMax"), tone: "bad" }); render(); return;
      }
      state.busy = "edge"; render();
      try {
        const payload = { min_pass_s, max_pass_s, source: val("#rgEdgeSource") || "manual" };
        if (confidence != null) payload.confidence = confidence;
        let stale = 0;
        if (ed) {
          const r = await updateRegionEdge(ed.edge_id, payload);
          stale = r?.stale_fused_events || 0;
        } else {
          await createRegionEdge(state.sel, { from_camera, to_camera, ...payload });
        }
        state.edges = await listRegionEdges(state.sel);
        state.editing = null;
        ok(stale ? t("region.staleMarked", { n: stale }) : t(ed ? "region.saved" : "region.created"));
      } catch (e) { fail(e); }
      state.busy = ""; render();
    };
    const edgeCancel = $("#rgEdgeCancel");
    if (edgeCancel) edgeCancel.onclick = () => { state.editing = null; render(); };
    ctx.main.querySelectorAll("[data-edit-edge]").forEach((b) => {
      b.onclick = () => {
        const e = state.edges.find((x) => x.edge_id === b.dataset.editEdge);
        if (e) { state.editing = { kind: "edge", ...e }; render(); }
      };
    });
    ctx.main.querySelectorAll("[data-del-edge]").forEach((b) => {
      b.onclick = async () => {
        state.busy = "edge"; render();
        try {
          const r = await deleteRegionEdge(b.dataset.delEdge);
          state.edges = await listRegionEdges(state.sel);
          const stale = r?.stale_fused_events || 0;
          ok(stale ? t("region.staleMarked", { n: stale }) : t("region.deleted"));
        } catch (e) { fail(e); }
        state.busy = ""; render();
      };
    });

    const reachSubmit = $("#rgReachSubmit");
    if (reachSubmit) reachSubmit.onclick = async () => {
      const elapsed_s = numOrNull(val("#rgReachElapsed"));
      if (elapsed_s == null || elapsed_s === undefined) {
        setMsg({ text: t("region.needElapsed"), tone: "bad" }); render(); return;
      }
      state.busy = "reach"; render();
      try {
        state.reach = await regionReachability({
          group_id: state.sel,
          from_camera: val("#rgReachFrom"), to_camera: val("#rgReachTo"), elapsed_s,
        });
        state.msg = null;
      } catch (e) { fail(e); }
      state.busy = ""; render();
    };

    const calVideo = $("#rgCalVideo");
    if (calVideo) calVideo.onchange = async () => {
      state.calVideo = calVideo.value; state.editing = null; state.busy = "cal"; render();
      try { await loadCals(state); } catch (e) { fail(e); }
      state.busy = ""; render();
    };
    const calAlign = $("#rgCalAlign");
    if (calAlign) calAlign.onchange = () => {
      const offset = $("#rgCalOffset");
      if (offset) {
        offset.disabled = calAlign.value === "unknown";
        if (offset.disabled) offset.value = "";
        offset.placeholder = offset.disabled ? t("region.offsetUnknownPh") : "0.0";
      }
    };
    const calSource = $("#rgCalSource");
    if (calSource) calSource.onchange = () => {
      const anchors = $("#rgCalAnchors");
      if (anchors) anchors.hidden = calSource.value !== "anchor";
    };
    const calSubmit = $("#rgCalSubmit");
    if (calSubmit) calSubmit.onclick = async () => {
      const ed = state.editing?.kind === "cal" ? state.editing : null;
      const alignment = val("#rgCalAlign") || "unknown";
      const offset_source = val("#rgCalSource") || "unknown";
      const offset_s = alignment === "unknown" ? null : numOrNull(val("#rgCalOffset"));
      const uncertainty_s = numOrNull(val("#rgCalUnc"));
      const anchor_from_ms = numOrNull(val("#rgCalAnchorFrom"));
      const anchor_to_ms = numOrNull(val("#rgCalAnchorTo"));
      if (alignment === "unknown" && offset_s != null) {
        setMsg({ text: t("region.calUnknownOffset"), tone: "bad" }); render(); return;
      }
      if (alignment === "shared" && offset_s != null && offset_s !== 0) {
        setMsg({ text: t("region.calSharedOffset"), tone: "bad" }); render(); return;
      }
      if (alignment === "measured"
        && (offset_s == null || offset_s === undefined || uncertainty_s == null || uncertainty_s === undefined)
        && (anchor_from_ms == null || anchor_to_ms == null)) {
        setMsg({ text: t("region.calMeasuredNeed"), tone: "bad" }); render(); return;
      }
      if (offset_source === "anchor" && (anchor_from_ms == null || anchor_to_ms == null)) {
        setMsg({ text: t("region.calAnchorNeed"), tone: "bad" }); render(); return;
      }
      state.busy = "cal"; render();
      try {
        const payload = {
          alignment, offset_source,
          offset_s: offset_s === undefined ? null : offset_s,
          uncertainty_s: uncertainty_s === undefined ? null : uncertainty_s,
          basis_zh: val("#rgCalBasisZh"), basis_en: val("#rgCalBasisEn"),
          anchor_from_ms, anchor_to_ms,
        };
        let stale = 0;
        if (ed) {
          const r = await updateRegionCalibration(ed.calibration_id, payload);
          stale = r?.stale_fused_events || 0;
        } else {
          await createRegionCalibration({ video_id: state.calVideo, ...payload });
        }
        await loadCals(state);
        state.editing = null;
        ok(stale ? t("region.staleMarked", { n: stale }) : t(ed ? "region.saved" : "region.created"));
      } catch (e) { fail(e); }
      state.busy = ""; render();
    };
    const calCancel = $("#rgCalCancel");
    if (calCancel) calCancel.onclick = () => { state.editing = null; render(); };
    ctx.main.querySelectorAll("[data-edit-cal]").forEach((b) => {
      b.onclick = () => {
        const c = state.cals.find((x) => x.calibration_id === b.dataset.editCal);
        if (c) { state.editing = { kind: "cal", ...c }; render(); }
      };
    });

    const tlSubmit = $("#rgTlSubmit");
    if (tlSubmit) tlSubmit.onclick = async () => {
      const group_id = val("#rgTlGroup");
      const source_ids = [...ctx.main.querySelectorAll("[data-tl-video]:checked")].map((x) => x.value);
      if (!group_id && !source_ids.length) {
        setMsg({ text: t("region.needSources"), tone: "bad" }); render(); return;
      }
      state.tlGroup = group_id;
      state.tlSources = new Set(source_ids);
      state.busy = "tl"; render();
      try {
        const body = {};
        if (group_id) body.group_id = group_id;
        if (source_ids.length) body.source_ids = source_ids;
        state.timeline = await regionTimeline(body);
        state.msg = null;
      } catch (e) { fail(e); }
      state.busy = ""; render();
    };
  }

  render();
}