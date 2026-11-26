/* ============================================================================
   提交分析任务（契约真值：specs/003-platform-backend/contracts/api.md §2 · §3 · §7）
   为什么这一页这样写：
     · 本页做的是**写操作**（上传视频 / 提交任务 / 取消任务），端点只在 api 模式
       （003 平台后端）存在；dev（web/server.py 只读预览）与 demo（静态样例）下渲染
       "不可用"的诚实态——绝不伪造上传成功、提交成功（宪法 Principle V）。
     · 默认选中「全流程分析」：只要账号已有配置且通过多模态测试的模型，视频就该真正
       进入 P0–P6 分析（会调模型、会产生费用）；没有可用模型时才回落「扫描分析」，
       并把当前模式、费用与耗时写在界面上（成本知情，不静默降级）。
     · 资产信息一律读服务端的 ffprobe 实测字段并原样显示（契约 §2：不信容器时长），
       本页不推导、不换算、不四舍五入改写。
     · 进行中任务卡只解决"提交后不迷路"：阶段进度取 platform.progress；权威视图是
       task.html（任务事实由服务端推导，前台只显示）。
   ========================================================================== */
import { t, registerDict, LANG } from "../i18n.js?v=20261028a";
import {
  ApiError, Store, canWrite, cancelTask, deleteVideo, getModelConfig, lifecycleLabel,
  listPacks, listTasks, listVideos, listModelProfiles, submitTask, uploadVideo,
} from "../api.js?v=20261118d";
import { fmtDuration, fmtInt, fmtRelative } from "../format.js";
import { bar, card, empty, esc, icon, kv, notice, pageHead, pill } from "../ui.js";

registerDict({
  zh: {
    "submit.title": "提交分析任务",
    "submit.sub": "上传视频 → 选参数 → 提交；本页只保证「提交后不迷路」，权威视图是任务详情页",
    "submit.page.refresh": "重新读取",

    // —— 非 api 模式（dev / demo）的诚实态：没有写端点就说没有，不摆一个点了没反应的上传框 ——
    "submit.na.title": "本地预览模式不可用（需要平台后端）",
    "submit.na.body": "本页是写操作页（上传视频、提交任务、取消任务），这些端点只由 003 平台后端（api 模式）提供。当前数据面是只读预览 / 静态样例，因此这里不渲染上传框，也不会伪造「上传成功」。",
    "submit.na.envTitle": "当前环境",
    "submit.na.mode": "数据源模式",
    "submit.na.modeDev": "只读预览数据面（web/server.py，读 runs/ 下的真实产物）",
    "submit.na.modeDemo": "静态样例（web/demo/*.json，无需任何服务）",
    "submit.na.origin": "数据面地址",
    "submit.na.probe": "探测方式",
    "submit.na.needed": "缺失端点",
    "submit.na.howto": "平台后端起来后本页自动可用：api.js 用 /api/health 的 platform:true 判定模式（§8），页面代码不动。",
    "submit.na.whatTitle": "后端就位后本页能做什么",
    "submit.na.cap1": "上传视频，并按 ffprobe 解码实测展示时长 / 帧率 / 分辨率 / 帧数",
    "submit.na.cap2": "扫描分析：零 token，不需要模型凭证，先给免费信号全景",
    "submit.na.cap3": "全流程分析：调用模型，会产生费用，耗时更长",
    "submit.na.cap4": "看到排队 / 运行中的任务与阶段进度，并可取消",
    "submit.na.readonlyTitle": "现在可以先看这些",
    "submit.na.readonlyNote": "只读页面照常工作；数据面缺失时它们会退回示例数据并在页面上明确标注来源。",

    // —— 登录态 / 权限提示 ——
    "submit.guard.login": "未登录（或会话已失效）：提交会被 401 拒绝。登录后本页自动可用。",
    "submit.guard.loginAction": "去登录",
    "submit.guard.noSubmit": "当前账号无提交权限（会话里的 capabilities.can_submit = false）；请联系租户管理员。",

    // —— 模型就绪 ——
    "submit.model.title": "模型就绪",
    "submit.model.src.user": "用户自有配置",
    "submit.model.src.system": "系统默认",
    "submit.model.src.local": "本机 CLI 网关",
    "submit.model.src.none": "未配置",
    "submit.model.source": "配置来源",
    "submit.model.provider": "服务商",
    "submit.model.fast": "快模型",
    "submit.model.strong": "强模型",
    "submit.model.baseUrl": "接口地址",
    "submit.model.keyHint": "密钥（掩码）",
    "submit.model.hints": "服务端说明（原文，未翻译）",
    "submit.model.useNote": "全流程分析（analyze）使用上面的模型；扫描分析（scan）一次模型都不调用。",
    "submit.model.missingTitle": "尚未配置模型",
    "submit.model.missingBody": "只能提交扫描分析（零 token）；全流程分析会被拒绝（422 model_not_configured）。",
    "submit.model.missingAction": "去配置模型",
    "submit.model.manage": "模型配置",
    "submit.model.noneCard": "当前没有生效的模型配置（来源 = none）：扫描分析照常可用，全流程分析会被服务端拒绝。",
    "submit.model.vision": "多模态验证",
    "submit.model.verified": "已验证（带图测试通过）",
    "submit.model.unverified": "未验证（不能提交全流程分析）",
    "submit.blockedUnverified": "当前模型档案还没有通过多模态测试：请到「模型与接入」测试通过后再提交全流程分析，或先用扫描分析。",
    "submit.model.err": "读取模型配置失败：{v}",
    "submit.model.unknown": "未知来源",

    // —— 上传 ——
    "submit.upload.title": "上传视频",
    "submit.upload.drop": "把视频拖到这里，或点击选择文件",
    "submit.upload.accept": "选择器只列 video/*；服务端以 ffprobe 实测校验，单文件上限由 VIDEO ARTS_MAX_UPLOAD_MB 控制（默认 4096 MB）。",
    "submit.upload.pick": "选择文件",
    "submit.upload.busy": "上传中 {pct}%",
    "submit.upload.done": "上传完成，已登记为视频资产",
    "submit.upload.measured": "实测信息（服务端 ffprobe）",
    "submit.upload.measuredNote": "时长与帧率取自 ffprobe 解码实测，不采信容器元数据（契约 §2）；本页原样显示，不改写、不四舍五入。",
    "submit.upload.dropHint": "请把文件拖到上传框内——拖到别处不会上传。",
    "submit.upload.empty": "空文件：没有内容可上传。",

    // —— 视频资产 ——
    "submit.assets.title": "已上传视频资产",
    "submit.assets.empty": "还没有视频资产",
    "submit.assets.emptyHint": "先上传一个视频（同一租户的资产也在这里；跨租户不可见，FR-004/005）。",
    "submit.assets.col.pick": "分析输入",
    "submit.assets.col.name": "名称",
    "submit.assets.col.duration": "实测时长",
    "submit.assets.col.res": "分辨率 / 帧率",
    "submit.assets.col.size": "大小",
    "submit.assets.col.created": "创建时间",
    "submit.assets.col.tasks": "引用任务",
    "submit.assets.col.action": "操作",
    "submit.assets.picked": "本次分析的输入",
    "submit.assets.pick": "选为本次分析的输入",
    "submit.assets.delete": "删除",
    "submit.assets.deleteConfirm": "删除「{name}」？",
    "submit.assets.deleteBody": "删除后同时失效其媒体地址（FR-039），不可恢复。",
    "submit.assets.deleteRefs": "该资产已被 {n} 个任务引用：这些任务的产物页将无法再播放原视频。",
    "submit.assets.deleteYes": "确认删除",
    "submit.assets.deleteNo": "取消",
    "submit.assets.note": "列表来自 GET /api/videos；时长/帧率/分辨率都是服务端实测字段，本页不做二次换算。",
    "submit.assets.more": "只显示前 {n} 条（其余请在任务列表页查看）。",

    // —— 分析参数 ——
    "submit.params.title": "分析参数",
    "submit.params.concern": "关切（自由文本，可选）",
    "submit.params.concernPlaceholder": "分析有没有交通事故",
    "submit.params.concernNote": "作为加权因子注入，不替换系统提示词与场景包（FR-017）。",
    "submit.params.pack": "场景包",
    "submit.params.packDefault": "默认（服务端选择）",
    "submit.params.packEmpty": "读不到场景包列表：不指定 pack，由服务端用默认包。",
    "submit.params.packNote": "场景包定义事件清单、严重度与提示词版本（只读引用，不在前台复制）。",
    "submit.params.model": "模型档案",
    "submit.params.modelAuto": "自动（默认档案）",
    "submit.params.modelNote": "只有通过多模态测试的档案能用于全流程分析；未验证档案会被服务端拒绝。",
    "submit.params.modelUnverified": "（未验证）",
    "submit.params.strictness": "严格度",
    "submit.params.strict.normal": "标准",
    "submit.params.strict.normalNote": "引擎默认档位：不发散、不额外收紧阈值。",
    "submit.params.strict.strict": "严格",
    "submit.params.strict.strictNote": "全线阈值收紧一档（不改档位），可能带来更多「疑似」与更多模型调用。",
    "submit.params.lang": "报告语言",
    "submit.params.langNote": "报告语言优先跟随「关切」文本：中文指令出中文报告，英文指令出英文报告；关切留空时使用这里的选择。",
    "submit.params.langZh": "中文",
    "submit.params.langEn": "English",
    "submit.params.mode": "模式（二选一）",

    // —— 模式语义：费用差异必须写在选项上 ——
    "submit.mode.scan": "扫描分析",
    "submit.mode.analyze": "全流程分析",
    "submit.mode.scanBadge": "零 token",
    "submit.mode.analyzeBadge": "会产生费用",
    "submit.mode.scanNote": "零 token、不需要模型凭证：先给出免费信号全景（P0+L0），一次模型都不调用。",
    "submit.mode.analyzeNote": "会调用模型、会产生费用，耗时明显更长（需要模型凭证）。",
    "submit.mode.scanWhy": "当前账号没有已验证模型：先跑零成本免费信号。",
    "submit.mode.analyzeWhy": "默认选中：模型已验证，提交后直接跑完整 P0–P6 分析（会调用模型并产生费用）。",
    "submit.mode.costWarn": "提醒：全流程分析会调用模型并产生费用；扫描分析零 token。",

    // —— 提交 ——
    "submit.go": "提交分析任务",
    "submit.submitting": "提交中…",
    "submit.needVideo": "请先上传或选中一个视频资产。",
    "submit.blockedModel": "未配置模型：全流程分析会被拒绝，请改用扫描分析或先配置模型。",
    "submit.blockedModelUnknown": "读不到模型配置（见上方提示）：先在模型配置页确认，或改用扫描分析。",
    "submit.blockedPerm": "当前账号无提交权限（见上方提示）。",
    "submit.summary": "将提交：{v}",

    // —— 失败块（服务端 message 已本地化，直接展示；code 与请求标识用于排障） ——
    "submit.err.title": "操作失败",
    "submit.err.hint.modelNotConfigured": "服务端没有可用模型配置：先配置模型，或改用扫描分析（零 token）。",
    "submit.err.hint.quotaExceeded": "租户配额已耗尽：本次提交没有产生任何模型调用（FR-006 / SC-007）。",
    "submit.err.hint.rateLimited": "触发限流：稍后重试（服务端会给建议等待时间）。",
    "submit.err.hint.videoUnreadable": "视频不可解析：请换一个文件（该文件不会被登记为资产，FR-014）。",
    "submit.err.hint.tooLarge": "文件超过上传上限（VIDEO ARTS_MAX_UPLOAD_MB，默认 4096 MB）。",
    "submit.err.hint.notFound": "目标不存在，或不属于当前租户（两者按 FR-005 不可区分）。",
    "submit.err.hint.unauthorized": "未认证或会话已失效：请重新登录。",
    "submit.err.hint.unreachable": "连不上数据面：确认平台后端已启动、网络可达。",
    "submit.err.hint.generic": "服务端拒绝：按错误码与原因处理后可重试。",
    "submit.err.requestId": "请求标识",
    "submit.err.login": "去登录",

    // —— 进行中的任务（只做"提交后不迷路"） ——
    "submit.active.title": "进行中的任务",
    "submit.active.empty": "当前没有排队或运行中的任务。",
    "submit.active.hint": "本卡只用于「提交后不迷路」：阶段与进度以任务详情页为准（服务端推导的任务事实）。",
    "submit.active.open": "打开任务详情",
    "submit.active.cancel": "取消",
    "submit.active.cancelConfirm": "取消「{name}」？",
    "submit.active.cancelBody": "取消后不再产生新的模型调用（FR-019）；已产出的产物去留按保留策略处理。",
    "submit.active.cancelYes": "确认取消",
    "submit.active.cancelNo": "不取消",
    "submit.active.queue": "队列位次 {n}",
    "submit.active.stage": "当前阶段",
    "submit.active.refresh": "刷新",
    "submit.active.poll": "每 {s} 秒自动刷新",
    "submit.active.pollStopped": "自动刷新已停止（连续 {n} 次失败）：{v}",

    // —— 生命周期文案兜底（核心字典当前没有 task.life.*，见 lifeLabel() 的说明） ——
    "submit.life.queued": "排队中",
    "submit.life.running": "运行中",
    "submit.life.succeeded": "已成功",
    "submit.life.failed": "已失败",
    "submit.life.canceled": "已取消",

    // —— 单位符号（与 common.unit.px 同口径：符号本身不翻译，但必须走字典以便自检） ——
    "submit.unit.b": "B",
    "submit.unit.kb": "KB",
    "submit.unit.mb": "MB",
    "submit.unit.gb": "GB",
  },
  en: {
    "submit.title": "Submit an analysis task",
    "submit.sub": "Upload → set parameters → submit; this page only keeps you oriented — the task detail page is authoritative",
    "submit.page.refresh": "Reload",

    "submit.na.title": "Not available in local preview (platform backend required)",
    "submit.na.body": "This page performs writes (upload a video, submit a task, cancel a task), and those endpoints exist only on the 003 platform backend (api mode). The current data plane is read-only preview / static samples, so no upload box is rendered and nothing is faked as \"uploaded\".",
    "submit.na.envTitle": "Current environment",
    "submit.na.mode": "Data-source mode",
    "submit.na.modeDev": "Read-only preview data plane (web/server.py, reads real artifacts under runs/)",
    "submit.na.modeDemo": "Static samples (web/demo/*.json, no service needed)",
    "submit.na.origin": "Data-plane origin",
    "submit.na.probe": "Probe",
    "submit.na.needed": "Missing endpoints",
    "submit.na.howto": "Once the platform backend is up this page works automatically: api.js decides the mode from /api/health returning platform:true (§8), and no page code changes.",
    "submit.na.whatTitle": "What this page will do once the backend is up",
    "submit.na.cap1": "Upload a video and show duration / fps / resolution / frame count measured by ffprobe decoding",
    "submit.na.cap2": "Scan analysis: zero token, no model credentials, free-signal overview first",
    "submit.na.cap3": "Full-pipeline analysis: calls models, incurs cost, takes longer",
    "submit.na.cap4": "See queued / running tasks with stage progress, and cancel them",
    "submit.na.readonlyTitle": "Available right now",
    "submit.na.readonlyNote": "The read-only pages keep working; without a data plane they fall back to sample data and label the source on the page.",

    "submit.guard.login": "Not signed in (or the session expired): submissions will be rejected with 401. This page works as soon as you sign in.",
    "submit.guard.loginAction": "Sign in",
    "submit.guard.noSubmit": "This account may not submit (capabilities.can_submit = false in the session); ask your tenant admin.",

    "submit.model.title": "Model readiness",
    "submit.model.src.user": "Your own config",
    "submit.model.src.system": "System default",
    "submit.model.src.local": "Local CLI gateway",
    "submit.model.src.none": "Not configured",
    "submit.model.source": "Config source",
    "submit.model.provider": "Provider",
    "submit.model.fast": "Fast model",
    "submit.model.strong": "Strong model",
    "submit.model.baseUrl": "Base URL",
    "submit.model.keyHint": "API key (masked)",
    "submit.model.hints": "Server notes (verbatim, untranslated)",
    "submit.model.useNote": "Full-pipeline analysis (analyze) uses the models above; scan analysis (scan) calls no model at all.",
    "submit.model.missingTitle": "No model configured yet",
    "submit.model.missingBody": "Only scan analysis (zero token) can be submitted; full-pipeline analysis will be rejected (422 model_not_configured).",
    "submit.model.missingAction": "Configure a model",
    "submit.model.manage": "Model settings",
    "submit.model.noneCard": "No effective model config (source = none): scan analysis still works, full-pipeline analysis is rejected by the server.",
    "submit.model.vision": "Multimodal check",
    "submit.model.verified": "Verified (image test passed)",
    "submit.model.unverified": "Unverified (full analysis blocked)",
    "submit.blockedUnverified": "The selected model profile has not passed the multimodal test. Test it in “Models & Access” before full analysis, or use scan analysis.",
    "submit.model.err": "Failed to read the model config: {v}",
    "submit.model.unknown": "Unknown source",

    "submit.upload.title": "Upload a video",
    "submit.upload.drop": "Drop a video here, or click to choose a file",
    "submit.upload.accept": "The picker lists video/* only; the server validates by ffprobe decoding. The per-file limit is VIDEO ARTS_MAX_UPLOAD_MB (default 4096 MB).",
    "submit.upload.pick": "Choose file",
    "submit.upload.busy": "Uploading {pct}%",
    "submit.upload.done": "Upload complete — registered as a video asset",
    "submit.upload.measured": "Measured values (server-side ffprobe)",
    "submit.upload.measuredNote": "Duration and fps come from real ffprobe decoding, never from container metadata (contract §2); shown as-is, never rewritten or rounded.",
    "submit.upload.dropHint": "Drop the file inside the upload box — dropping elsewhere uploads nothing.",
    "submit.upload.empty": "Empty file: there is nothing to upload.",

    "submit.assets.title": "Uploaded video assets",
    "submit.assets.empty": "No video assets yet",
    "submit.assets.emptyHint": "Upload one to start (assets of your tenant appear here; cross-tenant assets never do, FR-004/005).",
    "submit.assets.col.pick": "Input",
    "submit.assets.col.name": "Name",
    "submit.assets.col.duration": "Measured duration",
    "submit.assets.col.res": "Resolution / FPS",
    "submit.assets.col.size": "Size",
    "submit.assets.col.created": "Created",
    "submit.assets.col.tasks": "Referenced by",
    "submit.assets.col.action": "Actions",
    "submit.assets.picked": "Input for this run",
    "submit.assets.pick": "Use as the input for this run",
    "submit.assets.delete": "Delete",
    "submit.assets.deleteConfirm": "Delete \"{name}\"?",
    "submit.assets.deleteBody": "Deleting also invalidates its media URLs (FR-039) and cannot be undone.",
    "submit.assets.deleteRefs": "{n} task(s) reference it: their artifact pages will no longer play the original video.",
    "submit.assets.deleteYes": "Delete",
    "submit.assets.deleteNo": "Cancel",
    "submit.assets.note": "The list comes from GET /api/videos; duration / fps / resolution are measured server-side fields, never re-derived here.",
    "submit.assets.more": "Showing the first {n} entries (the rest live on the task list page).",

    "submit.params.title": "Analysis parameters",
    "submit.params.concern": "Concern (free text, optional)",
    "submit.params.concernPlaceholder": "Look for traffic accidents",
    "submit.params.concernNote": "Injected as a weighting factor; it never replaces the system prompt or the scenario pack (FR-017).",
    "submit.params.pack": "Scenario pack",
    "submit.params.packDefault": "Default (server decides)",
    "submit.params.packEmpty": "Pack list unavailable: no pack is sent and the server uses its default.",
    "submit.params.packNote": "The pack defines the event list, severities and prompt versions (read-only reference, never copied into the UI).",
    "submit.params.model": "Model profile",
    "submit.params.modelAuto": "Automatic (default profile)",
    "submit.params.modelNote": "Only profiles that passed the multimodal test can run full analysis; unverified profiles are rejected by the server.",
    "submit.params.modelUnverified": " (unverified)",
    "submit.params.strictness": "Strictness",
    "submit.params.strict.normal": "Normal",
    "submit.params.strict.normalNote": "Engine default rung: no extra tightening, no extra spreading.",
    "submit.params.strict.strict": "Strict",
    "submit.params.strict.strictNote": "Tightens every threshold by one notch (no rung change); may produce more \"suspected\" items and more model calls.",
    "submit.params.lang": "Report language",
    "submit.params.langNote": "The report language follows the concern text when present: Chinese instruction → Chinese report, English → English. This choice is used when the concern is empty.",
    "submit.params.langZh": "中文",
    "submit.params.langEn": "English",
    "submit.params.mode": "Mode (pick one)",

    "submit.mode.scan": "Scan analysis",
    "submit.mode.analyze": "Full-pipeline analysis",
    "submit.mode.scanBadge": "zero token",
    "submit.mode.analyzeBadge": "incurs cost",
    "submit.mode.scanNote": "Zero token, no model credentials: produces the free-signal overview first (P0+L0) and calls no model at all.",
    "submit.mode.analyzeNote": "Calls models, incurs cost, and takes much longer (needs model credentials).",
    "submit.mode.scanWhy": "No verified model on this account: run the zero-cost free signals first.",
    "submit.mode.analyzeWhy": "Selected by default: the model is verified, so the task runs the full P0–P6 analysis (calls models and incurs cost).",
    "submit.mode.costWarn": "Note: full-pipeline analysis calls models and incurs cost; scan analysis is zero-token.",

    "submit.go": "Submit analysis task",
    "submit.submitting": "Submitting…",
    "submit.needVideo": "Upload or select a video asset first.",
    "submit.blockedModel": "No model configured: full-pipeline analysis will be rejected — switch to scan, or configure a model first.",
    "submit.blockedModelUnknown": "Model config unreadable (see the notice above): confirm on the model settings page, or switch to scan analysis.",
    "submit.blockedPerm": "This account may not submit (see the notice above).",
    "submit.summary": "Will submit: {v}",

    "submit.err.title": "Request failed",
    "submit.err.hint.modelNotConfigured": "No usable model config on the server: configure a model first, or switch to scan analysis (zero token).",
    "submit.err.hint.quotaExceeded": "Tenant quota exhausted: this submission produced no model calls at all (FR-006 / SC-007).",
    "submit.err.hint.rateLimited": "Rate limited: retry shortly (the server suggests a wait time).",
    "submit.err.hint.videoUnreadable": "Video not decodable: try another file (it was not registered as an asset, FR-014).",
    "submit.err.hint.tooLarge": "File exceeds the upload limit (VIDEO ARTS_MAX_UPLOAD_MB, default 4096 MB).",
    "submit.err.hint.notFound": "The target does not exist, or belongs to another tenant (indistinguishable by FR-005).",
    "submit.err.hint.unauthorized": "Not authenticated or the session expired: sign in again.",
    "submit.err.hint.unreachable": "Cannot reach the data plane: check that the platform backend is running and reachable.",
    "submit.err.hint.generic": "Rejected by the server: fix the cause and retry.",
    "submit.err.requestId": "Request id",
    "submit.err.login": "Sign in",

    "submit.active.title": "Tasks in progress",
    "submit.active.empty": "Nothing queued or running right now.",
    "submit.active.hint": "This card only keeps you oriented; stages and progress are authoritative on the task detail page (server-derived task facts).",
    "submit.active.open": "Open task detail",
    "submit.active.cancel": "Cancel",
    "submit.active.cancelConfirm": "Cancel \"{name}\"?",
    "submit.active.cancelBody": "No further model calls will be made (FR-019); artifacts already produced are kept or dropped per the retention policy.",
    "submit.active.cancelYes": "Cancel it",
    "submit.active.cancelNo": "Keep it",
    "submit.active.queue": "Queue position {n}",
    "submit.active.stage": "Current stage",
    "submit.active.refresh": "Refresh",
    "submit.active.poll": "Auto-refreshes every {s}s",
    "submit.active.pollStopped": "Auto-refresh stopped after {n} consecutive failures: {v}",

    "submit.life.queued": "Queued",
    "submit.life.running": "Running",
    "submit.life.succeeded": "Succeeded",
    "submit.life.failed": "Failed",
    "submit.life.canceled": "Canceled",

    "submit.unit.b": "B",
    "submit.unit.kb": "KB",
    "submit.unit.mb": "MB",
    "submit.unit.gb": "GB",
  },
});

/* ---------------------------------------------------------------- 常量与工具 */
const MODEL_PAGE = "models.html";   // 模型配置页（该页与导航接线由接线方负责）
const POLL_MS = 6000;               // 进行中任务的轮询周期
const MAX_ASSETS = 50;              // 资产列表只画前 N 条：不做假分页，多出来的指路
const LIFECYCLE = ["queued", "running", "succeeded", "failed", "canceled"];

/** 轮询定时器放模块级：切语言会重挂视图，新的一轮必须能收掉上一轮的定时器。 */
let pollTimer = null;
function stopPoll() { if (pollTimer) { clearInterval(pollTimer); pollTimer = null; } }

/** 取译文；服务端/契约可能给出字典里还没有的枚举值——取不到时回落原文，
 *  绝不在界面上露出裸 key（i18n 的 t() 缺翻时会把 key 原样返回）。 */
function tk(key, raw) {
  const s = t(key);
  return s === key ? String(raw ?? "—") : s;
}

/** 任务生命周期状态（DB 真值）。契约 §3：详情必有 platform 块；列表是"与预览数据面
 *  同形状"，platform 未必带。两种都读：优先 platform.status，其次看 status 本身。 */
function lifeOf(task) {
  const s = (task && task.platform && task.platform.status) || (task && task.status) || "";
  return LIFECYCLE.includes(s) ? s : "";
}

/** 生命周期文案：api.js 的 lifecycleLabel() 映射到核心字典的 task.life.*。
 *  注意（实测）：当前 i18n.js 的 CORE 里并没有这几个 key，直接用会露出
 *  "task.life.queued" 这种裸 key。这里做一次运行时兜底——核心有就用核心（接线方补上
 *  字典后自动生效），没有就用本页注册的 submit.life.*。这样做同时避免"核心补上后
 *  本页注册造成重复定义"（重复会让改一处不生效）。 */
function lifeLabel(status) {
  const key = lifecycleLabel(status);
  if (!key) return String(status || "—");
  const s = t(key);
  return s === key ? tk("submit.life." + status, status) : s;
}

/** 字节 → 人类可读。换算只做单位换算，不改位数含义（服务端给的是精确字节数）。 */
function fmtBytes(n) {
  if (n == null || !isFinite(n) || n < 0) return "—";
  const KB = 1024, MB = KB * 1024, GB = MB * 1024;
  if (n < KB) return `${fmtInt(n)} ${t("submit.unit.b")}`;
  if (n < MB) return `${(n / KB).toFixed(1)} ${t("submit.unit.kb")}`;
  if (n < GB) return `${(n / MB).toFixed(n < 10 * MB ? 1 : 0)} ${t("submit.unit.mb")}`;
  return `${(n / GB).toFixed(2)} ${t("submit.unit.gb")}`;
}

/** 服务端错误码 → 本页的补充说明（message 由服务端按语言协商给出，照原样展示）。 */
const CODE_HINT = {
  model_not_configured: "submit.err.hint.modelNotConfigured",
  quota_exceeded: "submit.err.hint.quotaExceeded",
  rate_limited: "submit.err.hint.rateLimited",
  video_unreadable: "submit.err.hint.videoUnreadable",
  too_large: "submit.err.hint.tooLarge",
  file_too_large: "submit.err.hint.tooLarge",
  not_found: "submit.err.hint.notFound",
  unauthorized: "submit.err.hint.unauthorized",
  unreachable: "submit.err.hint.unreachable",
};

/** 失败块：可辨识错误码 + 服务端本地化原因（ApiError.message）+ 请求标识 + 直达动作。
 *  为什么 code 与 message 都显示：message 已按 lang 本地化（FR-042）可直接给用户看，
 *  code 是集成方与排障用的稳定标识；藏起来只会让人截图来问。 */
function errBlock(e) {
  const code = String((e && e.code) || "unknown");
  const status = (e && e.status) || 0;
  let hintKey = CODE_HINT[code];
  if (!hintKey && (status === 401 || status === 403)) hintKey = "submit.err.hint.unauthorized";
  if (!hintKey && status === 404) hintKey = "submit.err.hint.notFound";
  if (!hintKey && status === 413) hintKey = "submit.err.hint.tooLarge";
  if (!hintKey && status === 429) hintKey = "submit.err.hint.rateLimited";
  if (!hintKey) hintKey = "submit.err.hint.generic";

  const actions = [];
  // 契约 §7.2：mode=analyze 被拒时"给出跳转链接"——链接由前台提供（错误体里没有 URL）
  if (code === "model_not_configured") {
    actions.push(`<a class="btn sm" href="${MODEL_PAGE}">${icon("cpu", { size: 14 })}${esc(t("submit.model.missingAction"))}</a>`);
  }
  if (status === 401 || code === "unauthorized") {
    actions.push(`<a class="btn sm" href="login.html">${esc(t("submit.err.login"))}</a>`);
  }
  return `<div class="sub-err">
    <div class="h">${icon("alert", { size: 15 })}${esc(t("submit.err.title"))}</div>
    <div class="b">${esc(t(hintKey))}</div>
    <div class="b">${esc((e && e.message) || "")}</div>
    <div class="mono sub-err-code">${esc(code)}${status ? ` · HTTP ${status}` : ""}</div>
    ${e && e.requestId ? `<div class="hint">${esc(t("submit.err.requestId"))}: <span class="mono">${esc(e.requestId)}</span></div>` : ""}
    ${actions.length ? `<div class="acts">${actions.join("")}</div>` : ""}
  </div>`;
}

/** 非 api 模式（dev 只读预览 / demo 静态样例）：写操作没有端点。
 *  诚实做法是把"为什么不能用、缺什么、怎么才能用"讲清楚，而不是摆一个点了没反应的上传框。 */
function renderUnavailable(ctx) {
  const mode = Store.mode;                       // dev | demo
  const caps = [
    t("submit.na.cap1"), t("submit.na.cap2"), t("submit.na.cap3"), t("submit.na.cap4"),
  ].map((s) => `<li>${esc(s)}</li>`).join("");
  ctx.main.innerHTML = `
    ${pageHead(esc(t("submit.title")), esc(t("submit.sub")))}
    ${notice(`<b>${esc(t("submit.na.title"))}</b>
      <div style="margin-top:6px;">${esc(t("submit.na.body"))}</div>`, "warn")}
    <div class="sub-grid">
      <div class="sub-main">
        ${card(esc(t("submit.na.envTitle")), `
          ${kv([
    [esc(t("submit.na.mode")), `${pill(esc(mode), mode === "demo" ? "amber" : "blue")}
      <span class="hint-ink">${esc(t(mode === "demo" ? "submit.na.modeDemo" : "submit.na.modeDev"))}</span>`],
    [esc(t("submit.na.origin")), Store.origin ? `<span class="mono">${esc(Store.origin)}</span>` : `<span class="faint">${esc(t("common.none"))}</span>`],
    [esc(t("submit.na.probe")), `<span class="mono">GET /api/health → platform:true</span>`],
    [esc(t("submit.na.needed")), `<span class="mono">POST /api/videos · POST /api/tasks · POST /api/tasks/&lt;id&gt;/cancel · GET /api/model/config</span>`],
  ])}
          <div class="hint" style="margin-top:10px;">${esc(t("submit.na.howto"))}</div>`)}
        ${card(esc(t("submit.na.readonlyTitle")), `
          <div class="row wrap" style="gap:8px;">
            <a class="btn sm" href="index.html">${esc(t("nav.chatHome"))}</a>
            <a class="btn sm" href="history.html">${esc(t("nav.tasks"))}</a>
            <a class="btn sm" href="settings.html">${esc(t("nav.settings"))}</a>
          </div>
          <div class="hint" style="margin-top:10px;">${esc(t("submit.na.readonlyNote"))}</div>`)}
      </div>
      <aside class="sub-aside">
        ${card(esc(t("submit.na.whatTitle")), `<ul style="margin:0;padding-left:18px;">${caps}</ul>`)}
      </aside>
    </div>`;
}

/* ------------------------------------------------------------------- 视图 */
export async function view(ctx) {
  ctx.setTitle(t("submit.title"), t("submit.sub"));
  stopPoll();                                    // 重挂（切语言）时先收掉上一轮定时器

  if (!canWrite()) { renderUnavailable(ctx); return; }

  const $ = (sel) => ctx.main.querySelector(sel);

  // 004：从检索命中带入视频与时段；只做表单预填，不把检索相似度当证据。
  const prefill = new URLSearchParams(location.search);
  const preVideo = prefill.get("video_id") || "";
  const preStart = prefill.get("t_start");
  const preEnd = prefill.get("t_end");
  const prefillConcern = (prefill.get("from_search") === "1" && preVideo && preStart !== null && preEnd !== null)
    ? (LANG === "en"
      ? `Re-analysis of the retrieved clip (${preStart}s–${preEnd}s); run the full verification ladder again.`
      : `复检检索命中片段（${preStart}s–${preEnd}s），请重新走完整判读与验证阶梯。`)
    : "";

  const state = {
    model: null, modelErr: null, profiles: [], profileId: "",
    videos: [], videosErr: null,
    packs: [], packId: "",
    selected: preVideo,                          // 本次分析的输入（视频资产 id）
    uploading: false, upPct: 0, upResult: null, upErr: null, dropHint: false,
    confirmDelete: "", delBusy: false, delErr: null,
    concern: prefillConcern, strictness: "normal", reportLang: LANG,
    mode: Store.session?.capabilities?.can_submit_analyze ? "analyze" : "scan",
    submitting: false, submitErr: null,
    active: [], activeLoaded: false, activeFails: 0, activeErr: null,
    confirmCancel: "", cancelBusy: "", cancelErr: null,
  };

  /* ---------------------------------------------------------------- 骨架 */
  ctx.main.innerHTML = `
    ${pageHead(esc(t("submit.title")), esc(t("submit.sub")), `
      <div class="row" style="gap:10px;">
        <span class="hint">${esc(t("common.lastUpdated"))}: <span id="sub-updated">${esc(fmtRelative(Store.updatedAt, LANG))}</span></span>
        <button class="btn sm" id="sub-refresh">${icon("refresh", { size: 14 })}${esc(t("submit.page.refresh"))}</button>
      </div>`)}
    <div class="sub-guards" id="sub-guards"></div>
    <div class="sub-grid">
      <div class="sub-main">
        <div id="sub-model"></div>
        <div id="sub-upload"></div>
        <div id="sub-assets"></div>
        <div id="sub-params"></div>
      </div>
      <aside class="sub-aside">
        <div id="sub-active"></div>
      </aside>
    </div>`;

  /* 文件拖到上传框以外时，浏览器默认会直接打开该文件（页面就丢了）。这里在内容区
     兜住 drag 事件：拖到框内照常上传，拖到别处给一句提示。用属性赋值而非
     addEventListener，重挂时不会叠加监听。 */
  ctx.main.ondragover = (e) => e.preventDefault();
  ctx.main.ondrop = (e) => {
    e.preventDefault();
    if (e.target.closest && e.target.closest("#sub-drop")) return;   // 框内的 drop 由上传区自己处理
    if (state.uploading) return;                                     // 上传中不重绘，免得进度条被抹掉
    state.dropHint = true;
    drawUpload();
  };

  /* ------------------------------------------------------------ 工具与状态 */
  const modelSource = () => {
    if (state.modelErr) return "unknown";
    return (state.model && state.model.source) || "none";
  };
  const canSubmitPerm = () => {
    const caps = Store.session && Store.session.capabilities;
    return !(caps && caps.can_submit === false);
  };
  const videoById = (id) => state.videos.find((v) => v.id === id) || null;

  /** 上传响应（POST /api/videos 的 video）就是这个资产的权威内容：并入列表。
   *  为什么需要它：列表接口若尚未反映刚上传的资产（缓存/最终一致），
   *  「传完了却选不上、按钮还是灰的」是最糟的体验；这里用服务端自己返回的对象补齐，
   *  随后的 GET /api/videos 再对齐一次（下次加载以列表为准）。 */
  function upsertVideo(v) {
    if (!v || !v.id) return;
    const i = state.videos.findIndex((x) => x.id === v.id);
    if (i >= 0) state.videos[i] = v;
    else state.videos.unshift(v);
  }

  /* ------------------------------------------------------------ 模型就绪 */
  function drawModel() {
    const host = $("#sub-model");
    if (!host) return;
    if (state.modelErr) {
      host.innerHTML = card(esc(t("submit.model.title")),
        errBlock(state.modelErr) + `<div class="hint" style="margin-top:8px;">${esc(t("submit.model.err", { v: state.modelErr.message || state.modelErr }))}</div>`,
        { right: `<a class="btn sm ghost" href="${MODEL_PAGE}">${esc(t("submit.model.manage"))}</a>` });
      return;
    }
    const m = state.model || {};
    const src = m.source || "none";
    if (src === "none") {
      host.innerHTML = card(esc(t("submit.model.title")), `
        <div class="hint-ink">${esc(t("submit.model.noneCard"))}</div>
        <div class="hint" style="margin-top:8px;">${esc(t("submit.model.useNote"))}</div>`,
      { right: `<a class="btn sm" href="${MODEL_PAGE}">${icon("cpu", { size: 14 })}${esc(t("submit.model.missingAction"))}</a>` });
      return;
    }
    const eff = m.effective || {};
    const tone = { user: "blue", system: "green", local: "amber" }[src] || "grey";
    const rows = [
      [esc(t("submit.model.source")), pill(esc(tk("submit.model.src." + src, t("submit.model.unknown"))), tone)],
      eff.label ? [esc(t("submit.model.provider")), `<span class="strong">${esc(eff.label)}</span>`] : null,
      eff.fast_model ? [esc(t("submit.model.fast")), `<span class="mono">${esc(eff.fast_model)}</span>`] : null,
      eff.strong_model ? [esc(t("submit.model.strong")), `<span class="mono">${esc(eff.strong_model)}</span>`] : null,
      eff.base_url ? [esc(t("submit.model.baseUrl")), `<span class="mono" style="font-size:11.5px;word-break:break-all;">${esc(eff.base_url)}</span>`] : null,
      eff.api_key_hint ? [esc(t("submit.model.keyHint")), `<span class="mono">${esc(eff.api_key_hint)}</span>`] : null,
      [esc(t("submit.model.vision")), eff.vision_ok
        ? pill(esc(t("submit.model.verified")), "green")
        : pill(esc(t("submit.model.unverified")), "amber")],
    ];
    const hints = (m.hints || []).length
      ? `<div class="hint" style="margin-top:10px;">${esc(t("submit.model.hints"))}</div>
         <ul style="margin:6px 0 0;padding-left:18px;">${(m.hints || []).map((h) => `<li class="hint">${esc(h)}</li>`).join("")}</ul>`
      : "";
    host.innerHTML = card(esc(t("submit.model.title")), `
      ${kv(rows)}
      <div class="hint" style="margin-top:10px;">${esc(t("submit.model.useNote"))}</div>${hints}`,
    { right: `<a class="btn sm ghost" href="${MODEL_PAGE}">${esc(t("submit.model.manage"))}</a>` });
  }

  /** 顶部告警区：模型未配置 / 未登录 / 无提交权限——三条都影响"能不能提交"，必须显眼。 */
  function drawGuards() {
    const host = $("#sub-guards");
    if (!host) return;
    const parts = [];
    if (modelSource() === "none") {
      // 这句话是"能不能提交"的关键约束，只说一次、放在最显眼处（模型卡里就不再重复）
      parts.push(notice(`<b>${esc(t("submit.model.missingTitle"))}</b>
        <div style="margin-top:6px;">${esc(t("submit.model.missingBody"))}</div>
        <div style="margin-top:10px;"><a class="btn sm" href="${MODEL_PAGE}">${icon("cpu", { size: 14 })}${esc(t("submit.model.missingAction"))}</a></div>`, "warn"));
    }
    if (!Store.session) {
      parts.push(notice(`${esc(t("submit.guard.login"))}
        <div style="margin-top:10px;"><a class="btn sm" href="login.html">${esc(t("submit.guard.loginAction"))}</a></div>`, "warn"));
    } else if (!canSubmitPerm()) {
      parts.push(notice(esc(t("submit.guard.noSubmit")), "bad"));
    }
    host.innerHTML = parts.join("");
  }

  /* ---------------------------------------------------------------- 上传 */
  function progressHtml(pct) {
    return `<div class="sub-progress" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="${pct}">
      ${bar(pct, 100)}<div class="hint">${esc(t("submit.upload.busy", { pct }))}</div></div>`;
  }
  const setProgress = (pct) => { const el = $("#sub-up-progress"); if (el) el.innerHTML = progressHtml(pct); };

  function drawUpload() {
    const host = $("#sub-upload");
    if (!host) return;
    const v = state.upResult;
    const busy = state.uploading;
    host.innerHTML = card(esc(t("submit.upload.title")), `
      <div class="sub-drop ${busy ? "disabled" : ""}" id="sub-drop" role="button" tabindex="0"
           aria-label="${esc(t("submit.upload.drop"))}" aria-disabled="${busy ? "true" : "false"}">
        <span class="sub-drop-ico">${icon("upload", { size: 20 })}</span>
        <div class="sub-drop-t">${esc(t("submit.upload.drop"))}</div>
        <div class="hint">${esc(t("submit.upload.accept"))}</div>
        <input type="file" id="sub-file" accept="video/*,.mp4,.m4v,.mov,.mkv,.webm,.avi,.flv,.wmv,.asf,.mpg,.mpeg,.m2v,.ts,.m2ts,.mts,.3gp,.3g2,.ogv,.rm,.rmvb,.vob,.f4v,.divx" hidden>
      </div>
      ${state.dropHint ? `<div class="hint" style="margin-top:8px;">${esc(t("submit.upload.dropHint"))}</div>` : ""}
      <div id="sub-up-progress">${busy ? progressHtml(state.upPct) : ""}</div>
      ${state.upErr ? errBlock(state.upErr) : ""}
      ${v ? `<div class="sub-meas">
        <div class="row" style="gap:8px;margin-bottom:8px;">
          <span class="section-title">${esc(t("submit.upload.measured"))}</span>
          ${pill(esc(t("common.measured")), "green")}
          <span class="hint">${esc(t("submit.upload.done"))}</span>
        </div>
        ${kv([
      [esc(t("submit.assets.col.duration")), `<span class="mono">${esc(fmtDuration(v.duration_s))}</span>`],
      [esc(t("submit.assets.col.res")), `<span class="mono">${esc(v.width)}×${esc(v.height)} · ${esc(v.fps)} fps</span>`],
      [esc(t("common.unit.frames")), `<span class="mono">${esc(fmtInt(v.n_frames))}</span>`],
      [esc(t("submit.assets.col.size")), `<span class="mono">${esc(fmtBytes(v.size_bytes))}</span>`],
    ])}
        <div class="hint" style="margin-top:8px;">${esc(t("submit.upload.measuredNote"))}</div>
      </div>` : ""}`);
    wireUpload();
  }

  function wireUpload() {
    const drop = $("#sub-drop"), input = $("#sub-file");
    if (!drop || !input) return;
    drop.onclick = () => { if (!state.uploading) input.click(); };
    drop.onkeydown = (e) => {
      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); if (!state.uploading) input.click(); }
    };
    drop.ondragover = (e) => { e.preventDefault(); if (!state.uploading) drop.classList.add("over"); };
    drop.ondragleave = () => drop.classList.remove("over");
    drop.ondrop = (e) => {
      e.preventDefault(); drop.classList.remove("over");
      if (state.uploading) return;
      const f = e.dataTransfer && e.dataTransfer.files && e.dataTransfer.files[0];
      if (f) startUpload(f);
    };
    input.onchange = () => {
      const f = input.files && input.files[0];
      input.value = "";                             // 允许再次选同一个文件（否则 change 不再触发）
      if (f) startUpload(f);
    };
  }

  async function startUpload(file) {
    if (!file) return;
    if (!file.size) {                               // 空文件不用打扰服务端
      state.upResult = null;
      state.upErr = new ApiError({ code: "empty_file", message: t("submit.upload.empty") });
      drawUpload();
      return;
    }
    state.uploading = true; state.upPct = 0; state.upErr = null; state.upResult = null; state.dropHint = false;
    drawUpload();
    try {
      const video = await uploadVideo(file, { onProgress: (p) => { state.upPct = p; setProgress(p); } });
      state.upResult = video;
      upsertVideo(video);
      await loadVideos();
      upsertVideo(video);                           // 列表若还没带上它，仍以服务端返回的对象为准
      state.selected = video.id;                    // 刚上传的资产就是这次要分析的输入（少一次点击）
      state.uploading = false;
      drawUpload(); drawAssets(); syncSubmit();
    } catch (e) {
      state.uploading = false;
      state.upErr = e;                              // 失败就如实显示：不写"上传成功"，不写"未检出"
      drawUpload();
    }
  }

  /* ------------------------------------------------------------ 资产列表 */
  function drawAssets() {
    const host = $("#sub-assets");
    if (!host) return;
    const errBanner = state.videosErr ? errBlock(state.videosErr) : "";
    if (state.videosErr && !state.videos.length) {     // 一次都没读到：只报错，不摆空表
      host.innerHTML = card(esc(t("submit.assets.title")), errBanner);
      return;
    }
    const list = state.videos.slice(0, MAX_ASSETS);
    const rows = list.map((v, i) => {
      const on = v.id === state.selected;
      const refs = v.task_count;
      return `<tr class="${on ? "on" : ""}">
        <td><input type="radio" name="sub-vid" id="sub-v${i}" value="${esc(v.id)}" ${on ? "checked" : ""}
             aria-label="${esc(t("submit.assets.pick"))}"></td>
        <td>
          <div class="sub-pickrow">
            <label class="sub-pick" for="sub-v${i}">${esc(v.name || v.id)}</label>
            ${on ? pill(esc(t("submit.assets.picked")), "blue") : ""}
          </div>
          <div class="hint mono" style="word-break:break-all;">${esc(v.id)} · ${esc(v.width)}×${esc(v.height)} · ${esc(v.fps)}fps
            · ${esc(fmtInt(v.n_frames))} ${esc(t("common.unit.frames"))}</div>
        </td>
        <td class="mono nowrap">${esc(fmtDuration(v.duration_s))}</td>
        <td class="mono nowrap">${esc(fmtBytes(v.size_bytes))}</td>
        <td class="nowrap">${esc(fmtRelative(v.created_at, LANG))}</td>
        <td class="mono">${refs == null ? "—" : esc(fmtInt(refs))}</td>
        <td class="r">
          <div class="sub-acts">
            <button class="btn sm ghost" data-del="${esc(v.id)}">${icon("trash", { size: 13 })}${esc(t("submit.assets.delete"))}</button>
          </div>
        </td>
      </tr>`;
    }).join("");

    const del = videoById(state.confirmDelete);
    const confirm = del ? `<div class="sub-confirm">
      <div class="h">${esc(t("submit.assets.deleteConfirm", { name: del.name || del.id }))}</div>
      <div class="b">${esc(t("submit.assets.deleteBody"))}${del.task_count ? `<br>${esc(t("submit.assets.deleteRefs", { n: del.task_count }))}` : ""}</div>
      <div class="acts">
        <button class="btn sm" id="sub-del-yes" ${state.delBusy ? "disabled" : ""}>${esc(t("submit.assets.deleteYes"))}</button>
        <button class="btn sm ghost" id="sub-del-no">${esc(t("submit.assets.deleteNo"))}</button>
      </div>
      ${state.delErr ? errBlock(state.delErr) : ""}
    </div>` : "";

    host.innerHTML = card(esc(t("submit.assets.title")), `
      ${errBanner}
      ${list.length ? `<div class="sub-tblwrap"><table class="tbl">
        <thead><tr>
          <th>${esc(t("submit.assets.col.pick"))}</th>
          <th>${esc(t("submit.assets.col.name"))}</th>
          <th>${esc(t("submit.assets.col.duration"))}</th>
          <th>${esc(t("submit.assets.col.size"))}</th>
          <th>${esc(t("submit.assets.col.created"))}</th>
          <th>${esc(t("submit.assets.col.tasks"))}</th>
          <th class="r">${esc(t("submit.assets.col.action"))}</th>
        </tr></thead><tbody>${rows}</tbody></table></div>
        <div class="hint" style="margin-top:10px;">${esc(t("submit.assets.note"))}
          ${state.videos.length > MAX_ASSETS ? ` ${esc(t("submit.assets.more", { n: MAX_ASSETS }))}` : ""}</div>`
      : empty(esc(t("submit.assets.empty")), esc(t("submit.assets.emptyHint")), "video")}
      ${confirm}`,
    { right: pill(esc(fmtInt(state.videos.length)), "grey") });

    host.querySelectorAll("tbody tr").forEach((tr) => {
      tr.onclick = (e) => {
        if (e.target.closest("[data-del]")) return;         // 删除按钮不触发选中
        const radio = tr.querySelector("input[type=radio]");
        if (!radio || radio.checked) return;
        state.selected = radio.value;
        state.confirmDelete = "";
        drawAssets(); syncSubmit();
      };
    });
    host.querySelectorAll("[data-del]").forEach((btn) => {
      btn.onclick = (e) => {
        e.stopPropagation();
        state.confirmDelete = btn.dataset.del;               // 删除是二次确认，不弹 window.confirm
        state.delErr = null;
        drawAssets();
      };
    });
    const yes = host.querySelector("#sub-del-yes");
    if (yes) yes.onclick = async () => {
      const id = state.confirmDelete;
      if (!id || state.delBusy) return;
      state.delBusy = true; state.delErr = null; drawAssets();
      try {
        await deleteVideo(id);
        if (state.selected === id) state.selected = "";
        if (state.upResult && state.upResult.id === id) state.upResult = null;
        state.confirmDelete = "";
        state.videos = state.videos.filter((x) => x.id !== id);   // 先本地摘掉，再用列表对齐
        await loadVideos();
        state.delBusy = false;
        drawAssets(); drawUpload(); syncSubmit();
      } catch (e) {
        state.delBusy = false; state.delErr = e; drawAssets();
      }
    };
    const no = host.querySelector("#sub-del-no");
    if (no) no.onclick = () => { state.confirmDelete = ""; state.delErr = null; drawAssets(); };
  }

  /* ------------------------------------------------------------ 参数表单 */
  function syncConcern() { const el = $("#sub-concern"); if (el) state.concern = el.value; }

  function drawParams() {
    const host = $("#sub-params");
    if (!host) return;
    syncConcern();                                   // 先在旧 DOM 上取值，再重绘（否则输入会被抹掉）
    const packs = state.packs || [];
    const packOpts = packs.length
      ? [`<option value="">${esc(t("submit.params.packDefault"))}</option>`]
        .concat(packs.map((p) => `<option value="${esc(p.id)}" ${p.id === state.packId ? "selected" : ""}>${
          esc((LANG === "zh" ? p.name_zh : p.name_en) || p.id)}${p.version ? ` · v${esc(p.version)}` : ""}</option>`))
        .join("")
      : `<option value="">${esc(t("submit.params.packDefault"))}</option>`;

    const chip = (attr, value, label, cur) =>
      `<button type="button" class="btn sm ${cur === value ? "on" : ""}" ${attr}="${value}"
         aria-pressed="${cur === value}">${esc(label)}</button>`;

    const strictHint = state.strictness === "strict"
      ? t("submit.params.strict.strictNote") : t("submit.params.strict.normalNote");

    const modes = [
      { id: "scan", badge: t("submit.mode.scanBadge"), tone: "green", note: t("submit.mode.scanNote"),
        why: Store.session?.capabilities?.can_submit_analyze ? "" : t("submit.mode.scanWhy") },
      { id: "analyze", badge: t("submit.mode.analyzeBadge"), tone: "amber", note: t("submit.mode.analyzeNote"),
        why: Store.session?.capabilities?.can_submit_analyze ? t("submit.mode.analyzeWhy") : "" },
    ].map((m) => `<label class="sub-mode ${state.mode === m.id ? "on" : ""}">
        <input type="radio" name="sub-mode" value="${m.id}" ${state.mode === m.id ? "checked" : ""}>
        <span class="sub-mode-hd"><span class="t">${esc(t("submit.mode." + m.id))}</span>${pill(esc(m.badge), m.tone)}</span>
        <span class="d">${esc(m.note)}</span>
        ${m.why ? `<span class="hint">${esc(m.why)}</span>` : ""}
      </label>`).join("");

    host.innerHTML = card(esc(t("submit.params.title")), `
      <div class="sub-form">
        <div class="sub-field">
          <label class="sub-label" for="sub-concern">${esc(t("submit.params.concern"))}</label>
          <textarea id="sub-concern" rows="3" placeholder="${esc(t("submit.params.concernPlaceholder"))}">${esc(state.concern)}</textarea>
          <div class="hint">${esc(t("submit.params.concernNote"))}</div>
        </div>
        <div class="sub-cols">
          <div class="sub-field">
            <label class="sub-label" for="sub-pack">${esc(t("submit.params.pack"))}</label>
            <select id="sub-pack" ${packs.length ? "" : "disabled"}>${packOpts}</select>
            <div class="hint">${esc(packs.length ? t("submit.params.packNote") : t("submit.params.packEmpty"))}</div>
          </div>
          <div class="sub-field">
            <label class="sub-label" for="sub-profile">${esc(t("submit.params.model"))}</label>
            <select id="sub-profile">
              <option value="">${esc(t("submit.params.modelAuto"))}</option>
              ${(state.profiles || []).map((p) => `<option value="${esc(p.id)}" ${p.id === state.profileId ? "selected" : ""}>${
                esc(p.name || p.label || p.preset)}${p.vision_ok ? "" : esc(t("submit.params.modelUnverified"))}</option>`).join("")}
            </select>
            <div class="hint">${esc(t("submit.params.modelNote"))}</div>
          </div>
        </div>
        <div class="sub-cols">
          <div class="sub-field">
            <div class="sub-label">${esc(t("submit.params.strictness"))}</div>
            <div class="sub-radios">
              ${chip("data-strict", "normal", t("submit.params.strict.normal"), state.strictness)}
              ${chip("data-strict", "strict", t("submit.params.strict.strict"), state.strictness)}
            </div>
            <div class="hint">${esc(strictHint)}</div>
          </div>
        </div>
        <div class="sub-field">
          <div class="sub-label">${esc(t("submit.params.lang"))}</div>
          <div class="sub-radios">
            ${chip("data-rlang", "zh", t("submit.params.langZh"), state.reportLang)}
            ${chip("data-rlang", "en", t("submit.params.langEn"), state.reportLang)}
          </div>
          <div class="hint">${esc(t("submit.params.langNote"))}</div>
        </div>
        <div class="sub-field">
          <div class="sub-label">${esc(t("submit.params.mode"))}</div>
          <div class="sub-modes">${modes}</div>
        </div>
        <div id="sub-cost"></div>
        <div class="sub-foot">
          <div class="hint" id="sub-summary"></div>
          <button class="btn primary" id="sub-go">${icon("sparkle", { size: 15 })}${esc(t("submit.go"))}</button>
        </div>
        <div id="sub-submit-msg"></div>
      </div>`);

    const profileSel = host.querySelector("#sub-profile");
    if (profileSel) profileSel.onchange = () => { state.profileId = profileSel.value; syncSubmit(); };
    host.querySelectorAll("[data-strict]").forEach((b) => {
      b.onclick = () => { state.strictness = b.dataset.strict; drawParams(); syncSubmit(); };
    });
    host.querySelectorAll("[data-rlang]").forEach((b) => {
      b.onclick = () => { state.reportLang = b.dataset.rlang; drawParams(); syncSubmit(); };
    });
    host.querySelectorAll("input[name=sub-mode]").forEach((r) => {
      r.onchange = () => { state.mode = r.value; drawParams(); syncSubmit(); };
    });
    const sel = host.querySelector("#sub-pack");
    if (sel) sel.onchange = () => { state.packId = sel.value; syncSubmit(); };
    const ta = host.querySelector("#sub-concern");
    if (ta) ta.oninput = () => { state.concern = ta.value; };
    const go = host.querySelector("#sub-go");
    if (go) go.onclick = doSubmit;
  }

  /** 提交区同步：按钮可用性 + 「将提交什么」摘要 + 费用提醒。
   *  三者都必须与当前选择一致——"按钮亮着但服务端一定拒"是最坏的界面。 */
  function syncSubmit() {
    const btn = $("#sub-go"), sum = $("#sub-summary"), cost = $("#sub-cost");
    if (!btn) return;
    const v = videoById(state.selected);
    let block = "";
    if (!v) block = t("submit.needVideo");
    else if (state.mode === "analyze" && !["user", "system", "local"].includes(modelSource())) {
      block = modelSource() === "unknown" ? t("submit.blockedModelUnknown") : t("submit.blockedModel");
    } else if (state.mode === "analyze" && state.profileId) {
      const chosen = (state.profiles || []).find((p) => p.id === state.profileId);
      if (chosen && !chosen.vision_ok) block = t("submit.blockedUnverified");
    } else if (state.mode === "analyze" && !(state.model && state.model.effective && state.model.effective.vision_ok)) {
      block = t("submit.blockedUnverified");
    } else if (!canSubmitPerm()) block = t("submit.blockedPerm");

    btn.disabled = state.submitting || !!block;
    btn.innerHTML = state.submitting
      ? esc(t("submit.submitting"))
      : `${icon("sparkle", { size: 15 })}${esc(t("submit.go"))}`;

    if (sum) {
      sum.textContent = block || t("submit.summary", {
        v: [
          v ? (v.name || v.id) : "—",
          t("submit.mode." + state.mode),
          state.packId || t("submit.params.packDefault"),
          state.strictness === "strict" ? t("submit.params.strict.strict") : t("submit.params.strict.normal"),
          state.reportLang === "zh" ? t("submit.params.langZh") : t("submit.params.langEn"),
        ].join(" · "),
      });
    }
    // 选了全流程就必须把"会产生费用"摆在按钮旁边（选项里写一次，这里再写一次）
    if (cost) cost.innerHTML = state.mode === "analyze" ? notice(esc(t("submit.mode.costWarn")), "warn") : "";
  }

  function drawSubmitMsg() {
    const host = $("#sub-submit-msg");
    if (!host) return;
    host.innerHTML = state.submitErr ? errBlock(state.submitErr) : "";
  }

  async function doSubmit() {
    const v = videoById(state.selected);
    if (!v || state.submitting) return;
    syncConcern();
    state.submitting = true; state.submitErr = null; syncSubmit(); drawSubmitMsg();
    // 契约 §3：可选字段（concern / pack）空值不发——发空串会被校验判失败的风险没必要承担
    const payload = { video_id: v.id, strictness: state.strictness, mode: state.mode, lang: state.reportLang };
    const concern = (state.concern || "").trim();
    if (concern) payload.concern = concern;
    if (state.packId) payload.pack = state.packId;
    if (state.profileId) payload.model_profile_id = state.profileId;
    try {
      const task = await submitTask(payload);
      location.href = `analysis.html?id=${encodeURIComponent(task.id)}`;   // 成功 → 权威视图（证据工作台）
    } catch (e) {
      state.submitting = false;
      state.submitErr = e;
      syncSubmit(); drawSubmitMsg();
    }
  }

  /* ------------------------------------------------------- 进行中的任务 */
  async function refreshActive({ silent = false } = {}) {
    const host = $("#sub-active");
    if (!silent && host && !state.activeLoaded) {
      host.innerHTML = card(esc(t("submit.active.title")), `<div class="hint">${esc(t("common.loading"))}</div>`);
    }
    try {
      const tasks = await listTasks({ force: true });
      state.active = tasks.filter((x) => ["queued", "running"].includes(lifeOf(x)));
      state.activeLoaded = true; state.activeFails = 0; state.activeErr = null;
      drawActive();
    } catch (e) {
      state.activeFails += 1;
      state.activeErr = e;
      if (state.activeFails >= 3) stopPoll();      // 连续失败就停轮询，留手动刷新（不刷屏、不刷日志）
      drawActive();
    }
  }

  function drawActive() {
    const host = $("#sub-active");
    if (!host) return;
    const list = state.active;
    const rows = list.map((task) => {
      const p = task.platform || {};
      const prog = p.progress || {};
      const stages = prog.stages || {};
      const life = lifeOf(task);
      const vm = task.video || {};
      const name = vm.name || task.id;
      // 阶段进度用服务端的 platform.progress：stage = 当前阶段，stages = 逐阶段状态
      const chips = Object.entries(stages).map(([k, v]) =>
        `<span class="pill ${v === "done" ? "green" : v === "running" ? "blue" : "grey"}">${
          esc(tk("stage." + k, k))} ${esc(tk("stage.state." + v, v))}</span>`).join("");
      // 队列位次：契约 §3 的 platform 块没有定义该字段，服务端给了才显示（没有就不编）
      const queue = p.queue_position != null
        ? pill(esc(t("submit.active.queue", { n: p.queue_position })), "amber") : "";
      const busy = state.cancelBusy === task.id;
      return `<div class="sub-active">
        <div class="sub-active-hd">
          <span class="nm">${esc(name)}</span>
          ${pill(esc(lifeLabel(life)), life === "running" ? "blue" : "amber")}
          ${p.mode ? pill(esc(tk("submit.mode." + p.mode, p.mode)), "grey") : ""}
          ${queue}
        </div>
        <div class="hint mono" style="word-break:break-all;">${esc(task.id)} · ${esc(fmtRelative(p.created_at, LANG))}</div>
        <div class="hint" style="margin-top:4px;">${esc(t("submit.active.stage"))}:
          <span class="mono">${esc(prog.stage || t("common.none"))}</span>${prog.note ? ` · ${esc(prog.note)}` : ""}</div>
        ${chips ? `<div class="sub-stages">${chips}</div>` : ""}
        <div class="acts">
          <a class="btn sm" href="analysis.html?id=${encodeURIComponent(task.id)}">${esc(t("submit.active.open"))}</a>
          <button class="btn sm ghost" data-cancel="${esc(task.id)}" ${busy ? "disabled" : ""}>${esc(t("submit.active.cancel"))}</button>
        </div>
        ${state.confirmCancel === task.id ? `<div class="sub-confirm">
          <div class="h">${esc(t("submit.active.cancelConfirm", { name }))}</div>
          <div class="b">${esc(t("submit.active.cancelBody"))}</div>
          <div class="acts">
            <button class="btn sm" data-cancel-yes="${esc(task.id)}" ${busy ? "disabled" : ""}>${esc(t("submit.active.cancelYes"))}</button>
            <button class="btn sm ghost" data-cancel-no>${esc(t("submit.active.cancelNo"))}</button>
          </div>
        </div>` : ""}
        ${state.cancelErr && state.confirmCancel === task.id ? errBlock(state.cancelErr) : ""}
      </div>`;
    }).join("");

    const pollNote = pollTimer
      ? t("submit.active.poll", { s: Math.round(POLL_MS / 1000) })
      : (state.activeErr ? t("submit.active.pollStopped", { n: state.activeFails, v: state.activeErr.message || state.activeErr }) : "");

    host.innerHTML = card(esc(t("submit.active.title")), `
      ${state.activeErr && !list.length ? errBlock(state.activeErr) : ""}
      ${list.length ? rows : empty(esc(t("submit.active.empty")), "", "clock")}
      <div class="hint" style="margin-top:10px;">${esc(t("submit.active.hint"))}</div>
      ${pollNote ? `<div class="hint">${esc(pollNote)}</div>` : ""}`,
    { right: `<button class="btn sm" id="sub-act-refresh">${icon("refresh", { size: 14 })}${esc(t("submit.active.refresh"))}</button>` });

    host.querySelectorAll("[data-cancel]").forEach((b) => {
      b.onclick = () => { state.confirmCancel = b.dataset.cancel; state.cancelErr = null; drawActive(); };
    });
    host.querySelectorAll("[data-cancel-no]").forEach((b) => {
      b.onclick = () => { state.confirmCancel = ""; state.cancelErr = null; drawActive(); };
    });
    host.querySelectorAll("[data-cancel-yes]").forEach((b) => {
      b.onclick = async () => {
        const id = b.dataset.cancelYes;
        if (!id || state.cancelBusy) return;
        state.cancelBusy = id; state.cancelErr = null; drawActive();
        try {
          await cancelTask(id);
          state.cancelBusy = ""; state.confirmCancel = "";
          await refreshActive();
        } catch (e) {
          state.cancelBusy = ""; state.cancelErr = e; drawActive();
        }
      };
    });
    const rb = host.querySelector("#sub-act-refresh");
    if (rb) rb.onclick = () => { state.activeFails = 0; refreshActive(); };
  }

  /* ---------------------------------------------------------------- 加载 */
  async function loadModel() {
    state.modelErr = null;
    try { state.model = await getModelConfig(); }
    catch (e) { state.model = null; state.modelErr = e; }
    try {
      const d = await listModelProfiles();
      state.profiles = (d && d.profiles) || [];
    } catch (e) {
      state.profiles = [];
      state.modelErr = state.modelErr || e;
    }
  }

  async function loadVideos() {
    state.videosErr = null;
    try {
      const vids = await listVideos();
      // 服务端未约定列表顺序：这里只做展示排序（新的在前），不改任何字段
      state.videos = (vids || []).slice().sort((a, b) =>
        String(b.created_at || "").localeCompare(String(a.created_at || "")));
      if (state.selected && !videoById(state.selected)) state.selected = "";
      if (!state.selected && state.videos.length) state.selected = state.videos[0].id;   // 默认选最新一条
    } catch (e) {
      // 失败时保留上一次已知的列表（可能含刚上传成功的资产），不要把界面清成"什么都没有"
      state.videosErr = e;
    }
  }

  async function loadPacks() {
    const packs = await listPacks();               // listPacks() 自身吞掉错误并记进 Store.errors
    state.packs = packs || [];
    if (!state.packId && state.packs.length) state.packId = state.packs[0].id;           // 默认为第一个包
  }

  async function refreshAll() {
    drawUpload(); drawAssets(); drawParams(); syncSubmit();   // 先用当前状态画一遍（不白屏）
    drawGuards();
    await Promise.all([
      loadModel().then(() => { drawModel(); drawGuards(); }),
      loadVideos().then(() => { drawAssets(); syncSubmit(); }),
      loadPacks().then(() => { drawParams(); syncSubmit(); }),
    ]);
    await refreshActive();
    const up = $("#sub-updated");
    if (up) up.textContent = fmtRelative(Store.updatedAt, LANG);
  }

  const rb = $("#sub-refresh");
  if (rb) rb.onclick = () => { state.activeFails = 0; refreshAll(); };

  /* 轮询：任务状态在服务端推进，本页只做"不迷路"级别的刷新；
     标签页在后台就不发请求（省流量，也让日志干净）。
     先起定时器再首次加载：首次渲染就能显示"每 N 秒自动刷新"这一事实。 */
  stopPoll();
  pollTimer = setInterval(() => {
    if (document.visibilityState === "hidden") return;
    refreshActive({ silent: true });
  }, POLL_MS);

  await refreshAll();
}
