/* ============================================================================
   模型与接入（US：003 契约 §7 模型配置 / §5 API Key）
   本页三条纪律（都写在界面上，不靠注释自证）：
     · 密钥永不回显：读接口只回掩码（§7.5），所以输入框永远是空的——留空 = 沿用已存值。
       不把密钥读回浏览器，是宪法 Principle VIII 的显式边界，不是"懒得做回填"。
     · 连通性测试是**真实调用**：会花掉极少的钱，所以按钮旁必须写明费用；
       反过来，预览模式（mode ≠ api）下本页不渲染表单、不发任何写请求——不伪造成功。
     · 四来源只显示不重算：source 的解析优先级由后端唯一实现（§7.2），本页只把用户看的信息说清。
   ========================================================================== */
import { t, registerDict, LANG } from "../i18n.js";
import { icon, pill, dotPill, card, notice, empty, kv, pageHead, esc } from "../ui.js";
import {
  Store, canWrite, getModelPresets, getModelConfig, saveModelConfig, clearModelConfig,
  testModel, listAvailableModels, listKeys, createKey, revokeKey,
} from "../api.js";

registerDict({
  zh: {
    "models.title": "模型与接入",
    "models.sub": "模型来源、网关凭证与对外 API Key（读写走 003 平台后端契约 §7 / §5）",
    "models.mode.api": "平台后端（api）",
    "models.mode.dev": "本机预览数据面（dev）",
    "models.mode.demo": "静态样例（demo）",
    "models.secA": "A · 模型配置",
    "models.secA.lead": "顺序：先看当前生效，再看系统默认；需要自备模型时填最后那张表单",
    "models.secB": "B · API Key（对外集成）",
    "models.secB.lead": "供外部系统调用平台接口的长期凭证：列表、签发、吊销（契约 §5）",
    "models.gate.preview": "本地预览模式不可用：当前数据源（{mode}）是只读预览，没有租户上下文，也没有可写入的凭证存储。为避免伪造成功，本区不渲染表单、不发起任何请求。",
    "models.gate.session": "当前会话没有有效登录态，无法读写本租户的模型配置与密钥。",
    "models.gate.tenant": "登录态里没有可用租户上下文（tenant / capabilities 缺失），本区不渲染表单。",
    "models.gate.needs": "需要平台后端：<span class=\"mono\">python -m panoptes.platform serve</span>；启动后本页自动变为可用。",
    "models.gate.canDo": "接入后本区可做的事：",
    "models.gate.can1": "查看当前生效的模型来源（自有 / 系统默认 / 本机网关 / 未配置）与掩码凭证",
    "models.gate.can2": "用服务商预设或自定义网关保存自有配置（base_url / 模型列表 / 快强模型）",
    "models.gate.can3": "真实发起一次极小调用测试连通性，并拉取网关的 /models 列表",
    "models.gate.can4": "查看服务端给出的来源解析说明（为什么落到这个 source）",
    "models.gate.B": "本区管理对外集成的 API Key：列表、签发、吊销；完整密钥只在签发响应里出现一次，之后只能靠掩码识别。",
    "models.gate.mode": "当前模式",
    "models.load.presets": "预设加载失败",
    "models.load.config": "有效配置加载失败",
    "models.load.keys": "密钥列表加载失败",
    "models.src.title": "当前生效",
    "models.src.user": "自有配置",
    "models.src.user.d": "你保存的自有配置优先于系统默认：分析任务会用下面的模型，费用记在你的凭证上。",
    "models.src.system": "系统默认",
    "models.src.system.d": "你尚未保存自有配置，当前使用平台管理员配置的系统默认。",
    "models.src.local": "宿主凭证网关",
    "models.src.local.d": "正在使用宿主提供的凭证：进程环境变量 PANOPTES_GATEWAY_BASE_URL / _API_KEY，或本机 Kimi Code CLI 配置（仅当平台开启 allow_local_gateway 时可用）；平台不回显它的任何字符。",
    "models.src.none": "尚未配置",
    "models.src.none.d": "尚未配置模型，提交全流程分析会被拒绝（扫描分析不需要模型）。",
    "models.eff.preset": "预设",
    "models.eff.base": "网关地址（base_url）",
    "models.eff.kind": "协议（kind）",
    "models.eff.key": "凭证（掩码）",
    "models.eff.keyLocal": "由宿主提供（环境变量或本机 CLI 配置），平台不回显任何字符",
    "models.eff.models": "模型列表",
    "models.eff.fast": "快模型",
    "models.eff.strong": "强模型",
    "models.eff.vision": "视觉能力（预设声明）",
    "models.eff.visionY": "预设声明支持图像输入",
    "models.eff.visionN": "预设未声明图像输入",
    "models.eff.updated": "最后更新",
    "models.eff.disabled": "该配置已停用（enabled=false）：不参与生效判定，不会被使用。",
    "models.eff.notSet": "未配置",
    "models.eff.empty": "服务端未给出 effective 字段：当前没有任何可用的模型来源（等同未配置）。",
    "models.eff.hints": "来源解析说明（服务端原文，未翻译）",
    "models.eff.hintsLead": "上面是后端解析 source 时给出的理由；优先级（自有 → 系统默认 → 本机网关 → 未配置）由后端唯一实现，本页只显示、不重算。",
    "models.sys.title": "系统默认（只读）",
    "models.sys.d": "系统默认由平台管理员配置，所有用户默认使用它。",
    "models.sys.none": "平台管理员尚未配置系统默认。",
    "models.sys.off": "平台当前已关闭系统默认（allow_system_models=false）：即使存在配置也不会被使用。",
    "models.sys.maskNote": "接口只回掩码（•••• + 后 4 位）：密钥加密入库，任何响应与日志都不回显（契约 §7.5）。",
    "models.sys.disabledPill": "已停用",
    "models.form.title": "自有配置",
    "models.form.lead": "选预设 → 填 API Key → 保存。「预设」只提供默认值，网关地址与模型列表都可以手改。",
    "models.form.preset": "服务商预设",
    "models.form.base": "网关地址（base_url）",
    "models.form.base.ph": "https://example.com/v1",
    "models.form.base.req": "网关地址不能为空（custom 预设需要你填写完整的 OpenAI 兼容地址）。",
    "models.form.key": "API Key",
    "models.form.key.phNew": "粘贴你的 API Key（如 sk-…）",
    "models.form.key.phSaved": "已保存 {hint}；留空 = 沿用已存值",
    "models.form.key.note": "密钥加密存储、接口永不回显，见契约 §7.5：输入框不会回填已存密钥，留空表示沿用。",
    "models.form.models": "模型列表（每行一个，也可用逗号分隔）",
    "models.form.models.ph": "deepseek-v4.1-flash\nglm-5.3-flash",
    "models.form.models.note": "默认取自预设的 models[]；保存时去重、去空行，顺序保持你填写的样子。",
    "models.form.models.empty": "模型列表不能为空：至少填一个模型 ID。",
    "models.form.fast": "快模型",
    "models.form.fast.pick": "请选择一个快模型（必须来自上面的模型列表）。",
    "models.form.strong": "强模型",
    "models.form.strongSame": "同上（与快模型相同）",
    "models.form.noModels": "（先填模型列表）",
    "models.form.kindNote": "协议类型 kind 取自预设（当前 {kind}）；本页不单独编辑 kind，避免出现「地址与协议对不上」的配置。",
    "models.form.save": "保存",
    "models.form.saving": "保存中…",
    "models.form.clear": "清除自有配置，改用系统默认",
    "models.form.clearH": "确认清除自有配置？",
    "models.form.clearB": "清除后立即回落到系统默认（若系统默认也未配置，则 source=none）；已提交的任务不受影响，新任务按回落后的来源执行。",
    "models.form.hasUser": "已保存自有配置",
    "models.form.hasUserOff": "已保存（已停用）",
    "models.form.noUser": "尚无自有配置",
    "models.form.off": "平台管理员已关闭用户自有配置（allow_user_config=false）：表单为只读、控件已禁用。要使用自己的模型与凭证，请联系平台管理员。",
    "models.form.switched": "已切换到预设「{name}」：网关地址与模型列表已按该预设回填，API Key 输入框已清空（密钥属于具体服务商，避免用错网关）。",
    "models.form.needKey": "该预设需要 API Key，且未检测到已保存的密钥：请填写后再保存（接口不回显已存密钥，留空等于没有凭证）。",
    "models.form.key.otherPreset": "已存密钥属于预设「{old}」，与当前选择的「{nw}」不同：留空会沿用旧密钥并必然调用失败，请填当前服务商的 API Key。",
    "models.test.btn": "测试连通性",
    "models.test.btnStrong": "测试强模型",
    "models.test.fee": "两个测试按钮都会真实发起一次极小调用（有微不足道的费用）；不点就不会产生调用。",
    "models.test.target": "测试对象",
    "models.test.running": "测试中…（真实调用，最长等 90 秒）",
    "models.test.ok": "连通",
    "models.test.bad": "调用失败",
    "models.test.reply": "模型回复",
    "models.test.noReply": "服务端未返回回复内容。",
    "models.test.errCode": "错误码",
    "models.test.needModel": "先填模型列表并选好快 / 强模型，再点测试。",
    "models.avail.btn": "拉取可用模型",
    "models.avail.running": "拉取中…",
    "models.avail.ok": "服务端 /models 返回 {n} 个模型",
    "models.avail.unsupported": "该网关不支持 /models 列表（服务端 supported=false）：这不是失败，是网关能力边界——请手动填写模型 ID。",
    "models.avail.failed": "拉取失败（服务端 ok=false）：原因见下。",
    "models.avail.none": "服务端返回了空列表：没有可追加的模型。",
    "models.avail.append": "追加到模型列表",
    "models.avail.appended": "已追加 {n} 个新模型到列表。",
    "models.avail.nothing": "没有新模型可追加（返回的 ID 已全部在列表里）。",
    "models.avail.note": "服务端说明（原文）",
    "models.avail.lead": "/models 是 OpenAI 兼容网关的标准列表接口；网关不支持时由服务端明示（supported=false），界面不假装成功。",
    "models.saved": "已保存自有配置并生效：当前来源 {src}。",
    "models.cleared": "已清除自有配置：当前来源回落为 {src}。",
    "models.err.prefix": "操作失败：",
    "models.err.unauthorized": "登录已过期，请重新登录。",
    "models.err.loginLink": "前往登录页",
    "models.err.rid": "request_id",
    "models.keys.title": "API Key（对外集成）",
    "models.keys.lead": "外部系统用 Authorization: Bearer pk_… 调用平台接口，与用户令牌适用同一套租户隔离、配额与限流（契约 §0 / §5）。",
    "models.keys.note": "存储只保留 sha256(key) 与展示用前缀（前 8 位）；使用与吊销都写审计（契约 §5）。",
    "models.keys.escNote": "密钥是凭证：不要贴进工单、聊天记录或代码仓库（宪法 Principle VIII）。",
    "models.keys.empty": "还没有任何 API Key。",
    "models.keys.emptyHint": "签发一个 Key 供集成方使用；完整值只在签发响应里出现一次。",
    "models.keys.col.label": "名称",
    "models.keys.col.prefix": "前缀",
    "models.keys.col.created": "创建时间",
    "models.keys.col.lastUsed": "最近使用",
    "models.keys.col.calls": "调用次数",
    "models.keys.col.status": "状态",
    "models.keys.status.active": "有效",
    "models.keys.status.revoked": "已吊销",
    "models.keys.never": "从未使用",
    "models.keys.unnamed": "未命名",
    "models.keys.count": "共 {n} 个 Key（含已吊销）",
    "models.keys.issue": "签发新 Key",
    "models.keys.issuePending": "签发中…",
    "models.keys.new.label": "名称（label，便于区分集成方）",
    "models.keys.new.ph": "例如：质检流水线 / CI",
    "models.keys.new.ok": "已签发",
    "models.keys.new.once": "完整密钥仅此一次展示，关闭后不可再取回（宪法 Principle VIII）。请立刻保存到你的密钥管理里。",
    "models.keys.new.copy": "复制密钥",
    "models.keys.copyOk": "已复制到剪贴板。",
    "models.keys.copyFail": "复制失败：请手动选中上面的密钥文本复制。",
    "models.keys.dismiss": "我已保存，关闭",
    "models.keys.revoke": "吊销",
    "models.keys.revokePending": "吊销中…",
    "models.keys.revokeH": "确认吊销「{label}」？",
    "models.keys.revokeB": "吊销后立即失效且不可恢复：集成方下一次调用会收到 401，请先替换其配置。",
    "models.keys.revokeOk": "已吊销「{label}」。",
  },
  en: {
    "models.title": "Models & access",
    "models.sub": "Model sources, gateway credentials and integration API keys (reads/writes go through the 003 backend contract §7 / §5)",
    "models.mode.api": "Platform backend (api)",
    "models.mode.dev": "Local preview data plane (dev)",
    "models.mode.demo": "Static samples (demo)",
    "models.secA": "A · Model configuration",
    "models.secA.lead": "Order: what is in effect first, then the system default; fill in the last form only if you want your own model",
    "models.secB": "B · API keys (integration)",
    "models.secB.lead": "Long-lived credentials for external systems: list, issue, revoke (contract §5)",
    "models.gate.preview": "Not available in local preview mode: the current data source ({mode}) is a read-only preview with no tenant context and no credential store to write to. To avoid faking success, this section renders no form and issues no request.",
    "models.gate.session": "This session has no valid sign-in, so the tenant's model configuration and keys cannot be read or written.",
    "models.gate.tenant": "The session carries no usable tenant context (tenant / capabilities missing); no form is rendered here.",
    "models.gate.needs": "Requires the platform backend: <span class=\"mono\">python -m panoptes.platform serve</span>; this page becomes available as soon as it is running.",
    "models.gate.canDo": "Once connected, this section lets you:",
    "models.gate.can1": "See the model source in effect (own / system default / local gateway / not configured) and the masked credential",
    "models.gate.can2": "Save your own configuration from a provider preset or a custom gateway (base_url / model list / fast & strong models)",
    "models.gate.can3": "Run one real minimal call to test connectivity, and pull the gateway's /models list",
    "models.gate.can4": "Read the server's explanation of why this source was chosen",
    "models.gate.B": "This section manages integration API keys: list, issue, revoke; the full key appears only once in the issuance response, after which only the mask identifies it.",
    "models.gate.mode": "Current mode",
    "models.load.presets": "Failed to load presets",
    "models.load.config": "Failed to load the effective configuration",
    "models.load.keys": "Failed to load the key list",
    "models.src.title": "Currently in effect",
    "models.src.user": "Own configuration",
    "models.src.user.d": "Your own configuration takes precedence over the system default: analysis tasks use the models below and bill to your credential.",
    "models.src.system": "System default",
    "models.src.system.d": "You have not saved your own configuration, so the system default configured by the platform administrator is in use.",
    "models.src.local": "Host-provided gateway",
    "models.src.local.d": "Using host-provided credentials: the process environment (PANOPTES_GATEWAY_BASE_URL / _API_KEY) or the local Kimi Code CLI config (only when the platform enables allow_local_gateway); the platform echoes none of it.",
    "models.src.none": "Not configured",
    "models.src.none.d": "No model is configured yet: submitting a full-pipeline analysis will be rejected (scan analysis needs no model).",
    "models.eff.preset": "Preset",
    "models.eff.base": "Gateway URL (base_url)",
    "models.eff.kind": "Protocol (kind)",
    "models.eff.key": "Credential (masked)",
    "models.eff.keyLocal": "Provided by the host (env vars or local CLI config); the platform echoes no characters of it",
    "models.eff.models": "Model list",
    "models.eff.fast": "Fast model",
    "models.eff.strong": "Strong model",
    "models.eff.vision": "Vision (declared by the preset)",
    "models.eff.visionY": "the preset declares image input support",
    "models.eff.visionN": "the preset declares no image input",
    "models.eff.updated": "Last updated",
    "models.eff.disabled": "This configuration is disabled (enabled=false): it takes no part in resolution and will not be used.",
    "models.eff.notSet": "not configured",
    "models.eff.empty": "The server returned no effective block: there is no usable model source at all (equivalent to unconfigured).",
    "models.eff.hints": "Source resolution notes (verbatim from the server, untranslated)",
    "models.eff.hintsLead": "The lines above are the backend's reasons for resolving this source; the priority order (own → system default → local gateway → none) is implemented only in the backend, and this page displays it rather than recomputing it.",
    "models.sys.title": "System default (read-only)",
    "models.sys.d": "The system default is configured by the platform administrator; every user uses it unless they save their own configuration.",
    "models.sys.none": "The platform administrator has not configured a system default.",
    "models.sys.off": "The platform currently disables the system default (allow_system_models=false): even an existing configuration will not be used.",
    "models.sys.maskNote": "The API returns only a mask (•••• plus the last 4 characters): keys are stored encrypted and never echoed in any response or log (contract §7.5).",
    "models.sys.disabledPill": "Disabled",
    "models.form.title": "Own configuration",
    "models.form.lead": "Pick a preset → enter the API key → save. A preset only supplies defaults; both the gateway URL and the model list stay editable.",
    "models.form.preset": "Provider preset",
    "models.form.base": "Gateway URL (base_url)",
    "models.form.base.ph": "https://example.com/v1",
    "models.form.base.req": "The gateway URL cannot be empty (the custom preset expects a full OpenAI-compatible URL).",
    "models.form.key": "API key",
    "models.form.key.phNew": "Paste your API key (e.g. sk-…)",
    "models.form.key.phSaved": "Saved {hint}; leave blank to keep it",
    "models.form.key.note": "Keys are stored encrypted and never echoed by the API (contract §7.5): this field is never prefilled, and leaving it blank keeps the stored value.",
    "models.form.models": "Model list (one per line, or comma-separated)",
    "models.form.models.ph": "deepseek-v4.1-flash\nglm-5.3-flash",
    "models.form.models.note": "Defaults to the preset's models[]; on save the list is de-duplicated and emptied lines dropped, keeping your order.",
    "models.form.models.empty": "The model list cannot be empty: enter at least one model ID.",
    "models.form.fast": "Fast model",
    "models.form.fast.pick": "Pick a fast model (it must come from the model list above).",
    "models.form.strong": "Strong model",
    "models.form.strongSame": "Same as fast model",
    "models.form.noModels": "(fill the model list first)",
    "models.form.kindNote": "Protocol kind comes from the preset (currently {kind}); this page does not edit kind separately, so a URL can never contradict its protocol.",
    "models.form.save": "Save",
    "models.form.saving": "Saving…",
    "models.form.clear": "Clear own configuration, fall back to the system default",
    "models.form.clearH": "Clear your own configuration?",
    "models.form.clearB": "It falls back to the system default immediately (source=none if no system default exists either); tasks already submitted are unaffected, new tasks use the fallback source.",
    "models.form.hasUser": "Own configuration saved",
    "models.form.hasUserOff": "Saved (disabled)",
    "models.form.noUser": "No own configuration yet",
    "models.form.off": "The platform administrator has disabled per-user configuration (allow_user_config=false): this form is read-only and its controls are disabled. Contact the platform administrator to use your own models and credential.",
    "models.form.switched": "Switched to preset “{name}”: the gateway URL and model list were filled in from that preset, and the API key field was cleared (a key belongs to one provider, so it cannot silently follow you to another gateway).",
    "models.form.needKey": "This preset needs an API key and no stored key was detected: enter one before saving (the API never returns stored keys, so leaving it blank means there is no credential).",
    "models.form.key.otherPreset": "The stored key belongs to preset “{old}”, not to the currently selected “{nw}”: leaving it blank would reuse the old key and fail for sure, so enter the current provider's API key.",
    "models.test.btn": "Test connectivity",
    "models.test.btnStrong": "Test strong model",
    "models.test.fee": "Both test buttons make one real minimal call (a negligible cost); if you never press them, no call happens.",
    "models.test.target": "Tested",
    "models.test.running": "Testing… (a real call, up to 90 seconds)",
    "models.test.ok": "Reachable",
    "models.test.bad": "Call failed",
    "models.test.reply": "Model reply",
    "models.test.noReply": "The server returned no reply text.",
    "models.test.errCode": "Error code",
    "models.test.needModel": "Fill the model list and pick the fast / strong model before testing.",
    "models.avail.btn": "Pull available models",
    "models.avail.running": "Pulling…",
    "models.avail.ok": "The server's /models returned {n} models",
    "models.avail.unsupported": "This gateway does not support the /models list (server reported supported=false): that is a capability boundary, not a failure — enter model IDs by hand.",
    "models.avail.failed": "The pull failed (server reported ok=false): see the reason below.",
    "models.avail.none": "The server returned an empty list: nothing to append.",
    "models.avail.append": "Append to the model list",
    "models.avail.appended": "Appended {n} new models to the list.",
    "models.avail.nothing": "Nothing new to append (every returned ID is already in the list).",
    "models.avail.note": "Server note (verbatim)",
    "models.avail.lead": "/models is the standard listing endpoint of OpenAI-compatible gateways; when a gateway does not support it, the server says so (supported=false) and this page does not pretend otherwise.",
    "models.saved": "Own configuration saved and in effect: current source is {src}.",
    "models.cleared": "Own configuration cleared: the current source fell back to {src}.",
    "models.err.prefix": "Operation failed: ",
    "models.err.unauthorized": "Your session has expired; please sign in again.",
    "models.err.loginLink": "Go to sign-in",
    "models.err.rid": "request_id",
    "models.keys.title": "API keys (integration)",
    "models.keys.lead": "External systems call the platform with Authorization: Bearer pk_…, subject to the same tenant isolation, quota and rate limits as user tokens (contract §0 / §5).",
    "models.keys.note": "Storage keeps only sha256(key) and a display prefix (the first 8 characters); both use and revocation are audited (contract §5).",
    "models.keys.escNote": "A key is a credential: never paste it into tickets, chat logs or a code repository (Principle VIII).",
    "models.keys.empty": "No API key yet.",
    "models.keys.emptyHint": "Issue one for your integration; the full value appears only in the issuance response.",
    "models.keys.col.label": "Label",
    "models.keys.col.prefix": "Prefix",
    "models.keys.col.created": "Created",
    "models.keys.col.lastUsed": "Last used",
    "models.keys.col.calls": "Calls",
    "models.keys.col.status": "Status",
    "models.keys.status.active": "Active",
    "models.keys.status.revoked": "Revoked",
    "models.keys.never": "never used",
    "models.keys.unnamed": "unnamed",
    "models.keys.count": "{n} keys in total (including revoked)",
    "models.keys.issue": "Issue new key",
    "models.keys.issuePending": "Issuing…",
    "models.keys.new.label": "Label (to tell integrations apart)",
    "models.keys.new.ph": "e.g. QA pipeline / CI",
    "models.keys.new.ok": "Issued",
    "models.keys.new.once": "The full key is shown once and cannot be retrieved after closing (Principle VIII). Store it in your secret manager now.",
    "models.keys.new.copy": "Copy key",
    "models.keys.copyOk": "Copied to the clipboard.",
    "models.keys.copyFail": "Copy failed: select the key text above and copy it manually.",
    "models.keys.dismiss": "I saved it, close",
    "models.keys.revoke": "Revoke",
    "models.keys.revokePending": "Revoking…",
    "models.keys.revokeH": "Revoke “{label}”?",
    "models.keys.revokeB": "Revocation takes effect immediately and cannot be undone: the integration's next call will get a 401, so update its configuration first.",
    "models.keys.revokeOk": "Revoked “{label}”.",
  },
});

/* 四来源的展示口径（source 的取值与优先级见契约 §7.2；前台不推导、只显示） */
const SOURCE = {
  user: { label: "models.src.user", desc: "models.src.user.d", tone: "blue" },
  system: { label: "models.src.system", desc: "models.src.system.d", tone: "green" },
  local: { label: "models.src.local", desc: "models.src.local.d", tone: "amber" },
  none: { label: "models.src.none", desc: "models.src.none.d", tone: "red" },
};
const srcMeta = (s) => SOURCE[s] || SOURCE.none;
const srcLabel = (s) => t(srcMeta(s).label);

/* 模块级内存（随页面生命周期，不落 localStorage、不进 URL）：
   · DRAFT —— 语言切换会让 shell.js 重挂本视图，草稿不留住就得让用户白填一遍；
   · REVEAL —— 刚签发的完整密钥只能在内存里多留一会儿：重挂时把它丢掉，
     等于用户切一次语言就永久失去这个 Key（契约 §5：完整值仅此一次）。 */
let DRAFT = null;
let REVEAL = null;
let S = null;            // 本次挂载的状态，每次 view() 重建

/* ---------- 小工具 ---------- */
const parseModels = (raw) =>
  [...new Set(String(raw ?? "").split(/[\n,;，；]+/).map((s) => s.trim()).filter(Boolean))];
const modelId = (m) => (typeof m === "string" ? m : String((m && (m.id || m.name || m.model)) || ""));
const presetLabel = (p) => (LANG === "zh" ? p.label_zh || p.label_en || p.id : p.label_en || p.label_zh || p.id);
const escOr = (v, fallback) => (v === undefined || v === null || v === "" ? fallback : esc(String(v)));
const faint = () => `<span class="faint">${esc(t("models.eff.notSet"))}</span>`;

/** 统一错误反馈：401 先展示服务端原因（它按语言本地化，且会话过期时更精确），
    再补一行"登录已过期"与登录入口——两件事都要说，不能拿其中一条盖掉另一条 */
function errHtml(e) {
  const msg = (e && e.message) || String(e || "");
  const rid = e && e.requestId
    ? `<div class="hint mono" style="margin-top:5px;">${esc(t("models.err.rid"))} ${esc(e.requestId)}</div>` : "";
  if (e && e.status === 401) {
    return `${msg ? `${esc(msg)}<br>` : ""}${esc(t("models.err.unauthorized"))}
      <a href="login.html" style="margin-left:6px;">${esc(t("models.err.loginLink"))}</a>${rid}`;
  }
  return `${esc(msg)}${rid}`;
}
const failMsg = (e) => ({ tone: "bad", html: `${esc(t("models.err.prefix"))} ${errHtml(e)}` });

/** 平台能力闸门：不是 api 模式 = 本地预览；api 但无会话/无租户 = 登录或租户上下文缺失 */
function gate() {
  if (!canWrite()) return { ok: false, kind: "preview" };
  const s = Store.session;
  if (!s) return { ok: false, kind: "session" };
  if (!s.tenant || !s.capabilities) return { ok: false, kind: "tenant" };
  return { ok: true };
}

/* ---------- 数据加载（三块各取各的，一块失败不影响另外两块） ---------- */
/** force 恒为真：`hints` / `effective.note` / `label` 都是服务端按 Accept-Language **现算**的
    （api.js 每次请求都带当前界面语言），任何跨语言的复用都会把上一次语言的说明留在界面上。
    所以本页不做请求缓存：每次挂载（含切语言重挂）都重新取一遍。 */
async function load({ force = true } = {}) {
  if (!force) return;
  S.errs = {};
  await Promise.all([
    getModelPresets().then((d) => { S.presets = d || {}; }).catch((e) => { S.errs.presets = e; }),
    getModelConfig().then((d) => { S.config = d || {}; }).catch((e) => { S.errs.config = e; }),
    listKeys().then((d) => { S.keys = d || []; }).catch((e) => { S.errs.keys = e; }),
  ]);
}

/* ---------- 表单（草稿是唯一写入侧真值，DOM 只是它的投影） ---------- */
function seedForm() {
  if (DRAFT) { S.form = { ...DRAFT }; return; }
  const c = S.config || {};
  const user = c.user || null;
  const pr = presetById(user && user.preset) || presetById(c.effective && c.effective.preset) || firstPreset();
  const ids = (user && Array.isArray(user.models) && user.models.length ? user.models
    : (c.effective && c.effective.models) || (pr ? (pr.models || []).map(modelId) : [])).map(modelId).filter(Boolean);
  S.form = {
    preset: pr ? pr.id : (user && user.preset) || "",
    // 已存配置优先（用户手改过的 base_url 不该被预设覆盖）；否则用预设默认值
    base_url: (user && user.base_url) || (pr ? pr.base_url || "" : ""),
    api_key: "",       // 永远空：接口不回显密钥，留空 = 沿用已存值（契约 §7.3）
    models: ids.join("\n"),
    fast: (user && user.fast_model) || (c.effective && c.effective.fast_model) || "",
    strong: (user && user.strong_model) || (c.effective && c.effective.strong_model) || "",
    kind: (pr && pr.kind) || (c.effective && c.effective.kind) || "openai",
  };
  normalizeForm();
}
function firstPreset() { return ((S.presets && S.presets.presets) || [])[0] || null; }
function presetById(id) { return id ? ((S.presets && S.presets.presets) || []).find((p) => p.id === id) || null : null; }
/** 快/强模型必须落在模型列表里；越界就回到第一个（不强留幽灵值） */
function normalizeForm() {
  const ids = parseModels(S.form.models);
  if (!ids.includes(S.form.fast)) S.form.fast = ids[0] || "";
  if (S.form.strong && !ids.includes(S.form.strong)) S.form.strong = "";
  DRAFT = { ...S.form };
}
const tierId = (pr, tier) => {
  const m = ((pr && pr.models) || []).find((x) => (x.tier || "") === tier);
  return m ? modelId(m) : "";
};

/** 换预设 = 换服务商：填默认值、清空密钥输入（旧 Key 属于旧网关，留着只会让人以为它生效了） */
function applyPreset(id) {
  const pr = presetById(id);
  S.form.preset = id;
  if (pr) {
    S.form.base_url = pr.base_url || "";               // custom 预设为空：由用户填（必填）
    const ids = (pr.models || []).map(modelId).filter(Boolean);
    if (ids.length) S.form.models = ids.join("\n");
    S.form.kind = pr.kind || S.form.kind || "openai";
    S.form.fast = tierId(pr, "fast") || ids[0] || "";
    S.form.strong = tierId(pr, "strong") || "";
  }
  S.form.api_key = "";
  S.test = null; S.avail = null;      // 换网关后旧的"连通"结论不再代表当前配置，留着会误导
  // 提示贴在表单里（而不是页顶）：用户刚动的就是这个下拉，说明要跟它待在一起
  S.msg = { tone: "", inline: true, html: esc(t("models.form.switched", { name: pr ? presetLabel(pr) : id })) };
  normalizeForm();
  draw();
}

/* ---------- 区块渲染 ---------- */
function sectionHead(titleKey, leadKey) {
  return `<div class="mdl-sec">${icon(titleKey === "models.secA" ? "cpu" : "lock", { size: 15 })}
    <span class="t" data-i18n="${titleKey}">${esc(t(titleKey))}</span>
    <span class="hint" data-i18n="${leadKey}">${esc(t(leadKey))}</span></div>`;
}

function gateBody(section) {
  const g = gate();
  const reason = g.kind === "preview" ? t("models.gate.preview", { mode: Store.mode })
    : g.kind === "session" ? t("models.gate.session") : t("models.gate.tenant");
  const login = g.kind === "session"
    ? `<div style="margin-top:6px;"><a href="login.html">${esc(t("models.err.loginLink"))}</a></div>` : "";
  const extra = section === "A"
    ? `<div class="hint" style="margin-top:12px;">${esc(t("models.gate.canDo"))}</div>
       <ul class="mdl-can">${["models.gate.can1", "models.gate.can2", "models.gate.can3", "models.gate.can4"]
         .map((k) => `<li>${esc(t(k))}</li>`).join("")}</ul>`
    : `<div class="hint-ink" style="margin-top:10px;">${esc(t("models.gate.B"))}</div>`;
  return `${notice(esc(reason) + login, "warn")}
    <div style="margin-top:12px;">${notice(t("models.gate.needs"), "dashed")}</div>
    ${extra}
    <div class="hint" style="margin-top:10px;">${esc(t("models.gate.mode"))}：
      <span class="tag-mono">${esc(Store.mode)}</span></div>`;
}

/** ① 当前生效：来源必须一眼可辨（左边框色 + 底色），四来源措辞各说各的事实 */
function effectiveCard() {
  if (S.errs.config) {
    return card(esc(t("models.src.title")), notice(`${esc(t("models.load.config"))}：${errHtml(S.errs.config)}`, "bad"));
  }
  const c = S.config || {};
  const src = c.source || "none";
  const eff = c.effective || null;
  const meta = srcMeta(src);
  const hints = Array.isArray(c.hints) ? c.hints : [];
  const chips = ((eff && eff.models) || []).map((m) => `<span class="tag-mono">${esc(modelId(m))}</span>`).join(" ");
  // 整行为 null 才会被 kv() 的 filter(Boolean) 丢掉；只把值写成 null 会渲染出字面量 "null"
  const visionRow = typeof (eff && eff.vision) === "boolean"
    ? [esc(t("models.eff.vision")), pill(esc(t(eff.vision ? "models.eff.visionY" : "models.eff.visionN")), eff.vision ? "green" : "grey")]
    : null;
  const rows = eff ? kv([
    [esc(t("models.eff.preset")), eff.preset ? `<span class="tag-mono">${esc(eff.preset)}</span>` : faint()],
    [esc(t("models.eff.base")), eff.base_url ? `<span class="mono" style="word-break:break-all;">${esc(eff.base_url)}</span>` : faint()],
    [esc(t("models.eff.kind")), eff.kind ? pill(esc(eff.kind), "grey") : faint()],
    // 宿主凭证（source=local）后端刻意不回显任何字符（连后 4 位也不给：普通成员也会读这个接口），
    // 所以这里不能写"未配置"——那会把"有凭证但不回显"说成"没有凭证"。
    [esc(t("models.eff.key")), eff.api_key_hint ? `<span class="mono">${esc(eff.api_key_hint)}</span>`
      : src === "local" ? `<span class="hint-ink">${esc(t("models.eff.keyLocal"))}</span>` : faint()],
    [esc(t("models.eff.models")), chips || faint()],
    [esc(t("models.eff.fast")), eff.fast_model ? `<span class="tag-mono">${esc(eff.fast_model)}</span>` : faint()],
    [esc(t("models.eff.strong")), eff.strong_model ? `<span class="tag-mono">${esc(eff.strong_model)}</span>` : faint()],
    visionRow,
  ]) : "";
  return card(esc(t("models.src.title")), `
    <div class="mdl-src ${esc(src)}">
      <div class="row row-gap wrap">
        ${eff && eff.label ? `<span class="section-title">${esc(eff.label)}</span>` : ""}
        ${pill(esc(srcLabel(src)), meta.tone)}
        <span class="tag-mono">source=${esc(src)}</span>
      </div>
      <div class="hint-ink" style="margin-top:6px;">${esc(t(meta.desc))}</div>
    </div>
    <div style="margin-top:12px;">${eff ? rows : notice(esc(t("models.eff.empty")), "dashed")}</div>
    ${hints.length ? `<div class="cfg-notes" style="margin-top:12px;">
      <div class="hint">${esc(t("models.eff.hints"))}</div>
      <ul>${hints.map((h) => `<li>${esc(typeof h === "string" ? h : JSON.stringify(h))}</li>`).join("")}</ul>
      <div class="hint" style="margin-top:6px;">${esc(t("models.eff.hintsLead"))}</div>
    </div>` : ""}`,
  { hero: true });
}

/** ② 系统默认：只读展示掩码；enabled=false 明说"存在也不会用"，allow_system_models=false 同理 */
function systemCard() {
  const sys = (S.config && S.config.system) || null;
  const allowSys = !S.presets || S.presets.allow_system_models !== false;
  const off = !!(sys && sys.enabled === false);
  const chips = ((sys && sys.models) || []).map((m) => `<span class="tag-mono">${esc(modelId(m))}</span>`).join(" ");
  const rows = sys ? kv([
    [esc(t("models.eff.preset")), sys.preset ? `<span class="tag-mono">${esc(sys.preset)}</span>` : faint()],
    [esc(t("models.eff.base")), sys.base_url ? `<span class="mono" style="word-break:break-all;">${esc(sys.base_url)}</span>` : faint()],
    [esc(t("models.eff.kind")), sys.kind ? pill(esc(sys.kind), "grey") : faint()],
    [esc(t("models.eff.key")), sys.api_key_hint ? `<span class="mono">${esc(sys.api_key_hint)}</span>` : faint()],
    [esc(t("models.eff.models")), chips || faint()],
    [esc(t("models.eff.fast")), sys.fast_model ? `<span class="tag-mono">${esc(sys.fast_model)}</span>` : faint()],
    [esc(t("models.eff.strong")), sys.strong_model ? `<span class="tag-mono">${esc(sys.strong_model)}</span>` : faint()],
    [esc(t("models.eff.updated")), sys.updated_at ? `<span class="mono">${esc(sys.updated_at)}</span>` : faint()],
  ]) : "";
  return card(esc(t("models.sys.title")), `
    <div class="hint-ink">${esc(t("models.sys.d"))}</div>
    ${allowSys ? "" : `<div style="margin-top:10px;">${notice(esc(t("models.sys.off")), "warn")}</div>`}
    ${off ? `<div style="margin-top:10px;">${notice(esc(t("models.eff.disabled")), "warn")}</div>` : ""}
    <div style="margin-top:12px;">${sys ? rows : notice(esc(t("models.sys.none")), "dashed")}</div>
    <div class="hint" style="margin-top:10px;">${esc(t("models.sys.maskNote"))}</div>`,
  { right: pill(esc(t(off ? "models.sys.disabledPill" : "state.readonly")), off ? "amber" : "grey") });
}

/* ---------- ③ 自有配置表单 ---------- */
function formCard() {
  const u = (S.config && S.config.user) || null;
  const right = u
    ? (u.enabled === false
      ? dotPill(esc(t("models.form.hasUserOff")), "warn")
      : dotPill(esc(t("models.form.hasUser")), "ok"))
    : dotPill(esc(t("models.form.noUser")), "grey");
  return card(esc(t("models.form.title")),
    `${S.errs.presets ? `<div style="margin-bottom:12px;">${notice(`${esc(t("models.load.presets"))}：${errHtml(S.errs.presets)}`, "bad")}</div>` : ""}
     ${formBody()}`, { right });
}

/** 没有预设（或平台关掉 allow_user_config）时表单只读：缺预设就填不出合法的 base_url */
const formAllowed = () => !S.errs.presets && (S.presets || {}).allow_user_config !== false;

const fastOptsHtml = (ids) => ids
  .map((id) => `<option value="${esc(id)}" ${id === S.form.fast ? "selected" : ""}>${esc(id)}</option>`).join("")
  || `<option value="">${esc(t("models.form.noModels"))}</option>`;

const strongOptsHtml = (ids) =>
  `<option value="" ${!S.form.strong ? "selected" : ""}>${esc(t("models.form.strongSame"))}</option>`
  + ids.map((id) => `<option value="${esc(id)}" ${id === S.form.strong ? "selected" : ""}>${esc(id)}</option>`).join("");

/** 只重画两个模型下拉：模型列表 blur 时若整页重画，会把浏览器正在按下的按钮换掉，
    于是"改完列表后的第一次点击"会被吞掉（实测踩到）。 */
function paintModelSelects() {
  const ids = parseModels(S.form.models);
  const allow = formAllowed();
  for (const [id, html] of [["mfFast", fastOptsHtml(ids)], ["mfStrong", strongOptsHtml(ids)]]) {
    const el = document.getElementById(id);
    if (!el) continue;
    el.innerHTML = html;
    el.disabled = !allow || !ids.length;
  }
}

function formBody() {
  const p = S.presets || {};
  const allowed = formAllowed();
  const dis = allowed ? "" : "disabled";
  const busy = !!(S.test && S.test.pending) || !!S.saving;
  const presets = p.presets || [];
  const cur = S.form.preset;
  const unknown = cur && !presets.some((x) => x.id === cur);
  const opts = [
    unknown ? `<option value="${esc(cur)}" selected>${esc(cur)}</option>` : "",
    ...presets.map((x) => `<option value="${esc(x.id)}" ${x.id === cur ? "selected" : ""}>${esc(presetLabel(x))}</option>`),
  ].join("");
  const ids = parseModels(S.form.models);
  const fastOpts = fastOptsHtml(ids);
  const strongOpts = strongOptsHtml(ids);
  const stored = (S.config && S.config.user) || null;
  const keyPh = stored && stored.api_key_hint
    ? t("models.form.key.phSaved", { hint: stored.api_key_hint }) : t("models.form.key.phNew");
  const kind = S.form.kind || (presetById(cur) || {}).kind || "openai";
  const confirm = S.clearConfirm
    ? `<div class="cfg-confirm">
        <div class="h">${esc(t("models.form.clearH"))}</div>
        <div class="b">${esc(t("models.form.clearB"))}</div>
        <div class="acts">
          <button class="btn sm primary" data-act="clear-ok" ${dis}>${esc(t("common.confirm"))}</button>
          <button class="btn sm" data-act="clear-cancel">${esc(t("common.cancel"))}</button>
        </div>
      </div>` : "";
  return `
    <div class="hint-ink">${esc(t("models.form.lead"))}</div>
    ${allowed ? "" : `<div style="margin-top:10px;">${notice(esc(t("models.form.off")), "warn")}</div>`}
    ${S.msg && S.msg.inline ? `<div style="margin-top:10px;">${notice(S.msg.html, S.msg.tone)}</div>` : ""}
    <div class="mdl-grid">
      <label class="field" for="mfPreset"><span data-i18n="models.form.preset">${esc(t("models.form.preset"))}</span>
        <select id="mfPreset" ${dis}>${opts}</select></label>
      <label class="field" for="mfBase"><span data-i18n="models.form.base">${esc(t("models.form.base"))}</span>
        <input id="mfBase" type="text" value="${esc(S.form.base_url)}" placeholder="${esc(t("models.form.base.ph"))}"
          autocomplete="off" spellcheck="false" ${dis}></label>
      <label class="field full" for="mfKey"><span data-i18n="models.form.key">${esc(t("models.form.key"))}</span>
        <input id="mfKey" type="password" value="${esc(S.form.api_key)}" placeholder="${esc(keyPh)}"
          autocomplete="new-password" spellcheck="false" ${dis}>
        <span class="hint">${esc(t("models.form.key.note"))}</span></label>
      <label class="field full" for="mfModels"><span data-i18n="models.form.models">${esc(t("models.form.models"))}</span>
        <textarea id="mfModels" rows="4" placeholder="${esc(t("models.form.models.ph"))}" spellcheck="false" ${dis}>${esc(S.form.models)}</textarea>
        <span class="hint">${esc(t("models.form.models.note"))}</span></label>
      <label class="field" for="mfFast"><span data-i18n="models.form.fast">${esc(t("models.form.fast"))}</span>
        <select id="mfFast" ${dis} ${ids.length ? "" : "disabled"}>${fastOpts}</select></label>
      <label class="field" for="mfStrong"><span data-i18n="models.form.strong">${esc(t("models.form.strong"))}</span>
        <select id="mfStrong" ${dis} ${ids.length ? "" : "disabled"}>${strongOpts}</select></label>
    </div>
    <div class="hint" style="margin-top:8px;">${esc(t("models.form.kindNote", { kind }))}</div>
    <div class="mdl-actions">
      <button class="btn sm" data-act="test-fast" ${dis || busy ? "disabled" : ""}>
        ${icon("sparkle", { size: 14 })}${esc(t("models.test.btn"))}</button>
      <button class="btn sm" data-act="test-strong" ${dis || busy ? "disabled" : ""}>${esc(t("models.test.btnStrong"))}</button>
      <button class="btn sm" data-act="pull" ${dis || busy ? "disabled" : ""}>
        ${icon("list", { size: 14 })}${esc(t("models.avail.btn"))}</button>
      <span class="spacer"></span>
      <button class="btn primary" data-act="save" ${dis || busy ? "disabled" : ""}>
        ${esc(S.saving ? t("models.form.saving") : t("models.form.save"))}</button>
    </div>
    <div class="mdl-fee">${icon("alert", { size: 13 })}<span>${esc(t("models.test.fee"))}</span></div>
    ${testRes()}
    ${availRes()}
    <div class="mdl-actions">
      <button class="btn sm" data-act="clear-open" ${dis || busy ? "disabled" : ""}>
        ${icon("trash", { size: 14 })}${esc(t("models.form.clear"))}</button>
    </div>
    ${confirm}`;
}

/** 测试结果：ok/时延/模型/错误都直接来自服务端；错误 message 已按 lang 本地化，原样展示 */
function testRes() {
  const r = S.test;
  if (!r) return "";
  if (r.pending) {
    return `<div class="mdl-res"><div class="h">${esc(t("models.test.running"))} · ${esc(r.target)}</div></div>`;
  }
  if (r.err) {
    return `<div class="mdl-res bad"><div class="h">${esc(t("models.test.bad"))} · <span class="mono">${esc(r.target)}</span></div>
      <div style="margin-top:6px;">${errHtml(r.err)}</div></div>`;
  }
  const d = r.data || {};
  const msg = d.error ? (typeof d.error === "string" ? d.error : d.error.message || JSON.stringify(d.error)) : "";
  return `<div class="mdl-res ${d.ok ? "ok" : "bad"}">
    <div class="h">${esc(d.ok ? t("models.test.ok") : t("models.test.bad"))} ·
      <span class="mono">${esc(d.model || r.target)}</span>
      ${d.latency_ms !== undefined && d.latency_ms !== null
        ? `<span class="mono">${esc(String(d.latency_ms))} ms</span>` : ""}</div>
    <div class="hint" style="margin-top:6px;">${esc(t("models.test.target"))}：<span class="mono">${esc(r.target)}</span></div>
    ${d.reply
      ? `<div class="hint-ink" style="margin-top:6px;">${esc(t("models.test.reply"))}：
          <span class="mono" style="word-break:break-all;">${esc(String(d.reply).slice(0, 500))}</span></div>`
      : `<div class="hint" style="margin-top:6px;">${esc(t("models.test.noReply"))}</div>`}
    ${d.error_code ? `<div class="hint" style="margin-top:6px;">${esc(t("models.test.errCode"))}：
      <span class="tag-mono">${esc(d.error_code)}</span></div>` : ""}
    ${msg ? `<div style="margin-top:6px;">${notice(esc(msg), "bad")}</div>` : ""}</div>`;
}

/** 拉取结果：supported=false 是能力边界（如实说），ok=false 才是失败；两者都不假装成功 */
function availRes() {
  const a = S.avail;
  if (!a) return "";
  if (a.pending) return `<div class="mdl-res"><div class="h">${esc(t("models.avail.running"))}</div></div>`;
  if (a.err) {
    return `<div class="mdl-res bad"><div class="h">${esc(t("models.avail.btn"))}</div>
      <div style="margin-top:6px;">${errHtml(a.err)}</div></div>`;
  }
  const d = a.data || {};
  const note = d.note ? `<div class="hint" style="margin-top:8px;">${esc(t("models.avail.note"))}：${esc(d.note)}</div>` : "";
  if (d.supported === false) {
    return `<div class="mdl-res"><div class="h">${esc(t("models.avail.unsupported"))}</div>${note}
      <div class="hint" style="margin-top:8px;">${esc(t("models.avail.lead"))}</div></div>`;
  }
  if (d.ok === false) {
    return `<div class="mdl-res bad"><div class="h">${esc(t("models.avail.failed"))}</div>${note}</div>`;
  }
  const ids = ((d.models) || []).map(modelId).filter(Boolean);
  if (!ids.length) return `<div class="mdl-res"><div class="h">${esc(t("models.avail.none"))}</div>${note}</div>`;
  return `<div class="mdl-res ok"><div class="h">${esc(t("models.avail.ok", { n: ids.length }))}</div>
    <div class="mdl-chips">${ids.map((id) => `<span class="tag-mono">${esc(id)}</span>`).join("")}</div>
    <div class="mdl-actions plain"><button class="btn sm" data-act="append">
      ${icon("plus", { size: 14 })}${esc(t("models.avail.append"))}</button></div>
    ${note}
    <div class="hint" style="margin-top:8px;">${esc(t("models.avail.lead"))}</div></div>`;
}

/* ---------- ④ API Key ---------- */
function keysCard() {
  const ks = S.keys || [];
  return card(esc(t("models.keys.title")), `
    <div class="hint-ink">${esc(t("models.keys.lead"))}</div>
    ${S.errs.keys ? `<div style="margin-top:10px;">${notice(`${esc(t("models.load.keys"))}：${errHtml(S.errs.keys)}`, "bad")}</div>` : ""}
    ${revealBox()}
    ${revokeBox(ks)}
    <div class="mdl-issue">
      <label class="field" for="mkLabel"><span data-i18n="models.keys.new.label">${esc(t("models.keys.new.label"))}</span>
        <input id="mkLabel" type="text" value="${esc(S.keyLabel)}" placeholder="${esc(t("models.keys.new.ph"))}"
          autocomplete="off"></label>
      <button class="btn primary" data-act="issue" ${S.issuePending ? "disabled" : ""}>
        ${icon("plus", { size: 14 })}${esc(S.issuePending ? t("models.keys.issuePending") : t("models.keys.issue"))}</button>
    </div>
    ${ks.length ? keysTable(ks) : empty(esc(t("models.keys.empty")), esc(t("models.keys.emptyHint")), "lock")}
    <div class="hint" style="margin-top:10px;">${esc(t("models.keys.note"))}</div>
    <div class="hint" style="margin-top:4px;">${esc(t("models.keys.escNote"))}</div>`);
}

/** 完整密钥只在这里出现一次（契约 §5）；用高亮框 + 复制 + "关闭后不可再取回" 三件事说清楚 */
function revealBox() {
  if (!REVEAL) return "";
  return `<div class="mdl-keybox">
    <div class="h">${icon("check", { size: 15 })}${esc(t("models.keys.new.ok"))} ·
      ${esc(REVEAL.label || t("models.keys.unnamed"))}</div>
    <div class="mdl-keyval">${esc(REVEAL.key)}</div>
    <div class="mdl-actions plain">
      <button class="btn sm" data-act="copy">${icon("clip", { size: 14 })}${esc(t("models.keys.new.copy"))}</button>
      <button class="btn sm primary" data-act="dismiss">${esc(t("models.keys.dismiss"))}</button>
    </div>
    <div class="hint" style="margin-top:8px;">${esc(t("models.keys.new.once"))}</div>
    ${S.copyMsg ? `<div class="hint" style="margin-top:6px;">${esc(S.copyMsg)}</div>` : ""}
  </div>`;
}

function revokeBox(ks) {
  if (!S.revokeConfirm) return "";
  const k = ks.find((x) => x.id === S.revokeConfirm);
  if (!k) return "";
  return `<div class="cfg-confirm">
    <div class="h">${esc(t("models.keys.revokeH", { label: k.label || t("models.keys.unnamed") }))}</div>
    <div class="b"><span class="mono">${esc(k.prefix || "")}</span> · ${esc(t("models.keys.revokeB"))}</div>
    <div class="acts">
      <button class="btn sm primary" data-act="revoke-ok" ${S.revokePending ? "disabled" : ""}>
        ${esc(S.revokePending ? t("models.keys.revokePending") : t("common.confirm"))}</button>
      <button class="btn sm" data-act="revoke-cancel">${esc(t("common.cancel"))}</button>
    </div>
  </div>`;
}

function keysTable(ks) {
  return `<div class="cfg-tblwrap"><table class="tbl">
    <thead><tr>
      <th data-i18n="models.keys.col.label">${esc(t("models.keys.col.label"))}</th>
      <th data-i18n="models.keys.col.prefix">${esc(t("models.keys.col.prefix"))}</th>
      <th data-i18n="models.keys.col.created">${esc(t("models.keys.col.created"))}</th>
      <th data-i18n="models.keys.col.lastUsed">${esc(t("models.keys.col.lastUsed"))}</th>
      <th class="r" data-i18n="models.keys.col.calls">${esc(t("models.keys.col.calls"))}</th>
      <th data-i18n="models.keys.col.status">${esc(t("models.keys.col.status"))}</th>
      <th class="r"></th>
    </tr></thead>
    <tbody>${ks.map((k) => `<tr class="${k.revoked_at ? "mdl-rev" : ""}">
      <td>${k.label ? esc(k.label) : `<span class="faint">${esc(t("models.keys.unnamed"))}</span>`}</td>
      <td><span class="tag-mono">${escOr(k.prefix, esc(t("models.eff.notSet")))}</span></td>
      <td><span class="mono">${escOr(k.created_at, "—")}</span></td>
      <td>${k.last_used_at ? `<span class="mono">${esc(k.last_used_at)}</span>`
        : `<span class="faint">${esc(t("models.keys.never"))}</span>`}</td>
      <td class="r"><span class="num">${escOr(k.calls, "0")}</span></td>
      <td>${k.revoked_at
        ? `${pill(esc(t("models.keys.status.revoked")), "red")}
           <div class="hint mono" style="margin-top:3px;">${esc(k.revoked_at)}</div>`
        : pill(esc(t("models.keys.status.active")), "green")}</td>
      <td class="r">${k.revoked_at ? "" : `<button class="btn sm" data-act="revoke" data-id="${esc(k.id)}">
        ${esc(t("models.keys.revoke"))}</button>`}</td>
    </tr>`).join("")}</tbody>
  </table></div>
  <div class="hint" style="margin-top:8px;">${esc(t("models.keys.count", { n: ks.length }))}</div>`;
}

/* ---------- 整体渲染 ---------- */
function draw() {
  const g = gate();
  const modeKey = Store.mode === "api" ? "models.mode.api" : Store.mode === "dev" ? "models.mode.dev" : "models.mode.demo";
  const modeTone = Store.mode === "api" ? "ok" : Store.mode === "dev" ? "blue" : "dashed";
  S.main.innerHTML = `
    ${pageHead(esc(t("models.title")), esc(t("models.sub")),
      `<div class="row row-gap">${dotPill(esc(t(modeKey)), modeTone)}
        <button class="btn sm" data-act="reload">${icon("refresh", { size: 14 })}${esc(t("common.refresh"))}</button></div>`)}
    ${S.msg && !S.msg.inline ? notice(S.msg.html, S.msg.tone) : ""}
    ${g.ok ? sectionHead("models.secA", "models.secA.lead") : ""}
    ${g.ok
      ? `<div class="stack cfg-stack">${effectiveCard()}${systemCard()}${formCard()}</div>`
      : card(esc(t("models.secA")), gateBody("A"))}
    ${g.ok ? sectionHead("models.secB", "models.secB.lead") : ""}
    ${g.ok ? keysCard() : card(esc(t("models.secB")), gateBody("B"))}`;
}

/* ---------- 动作 ---------- */
async function refreshConfig() {
  try { S.config = await getModelConfig() || {}; } catch (e) { S.msg = failMsg(e); }
}

/** 保存前先自检：契约只写了"api_key 省略 = 沿用已存值"，留空的语义必须由界面替用户想清楚 */
function validateSave() {
  const ids = parseModels(S.form.models);
  if (!ids.length) return esc(t("models.form.models.empty"));
  if (!S.form.base_url.trim()) return esc(t("models.form.base.req"));
  if (!S.form.fast || !ids.includes(S.form.fast)) return esc(t("models.form.fast.pick"));
  const pr = presetById(S.form.preset);
  const needsKey = !pr || pr.needs_api_key !== false;
  const stored = (S.config && S.config.user) || null;
  const hasStored = !!(stored && stored.api_key_hint);
  if (needsKey && !S.form.api_key) {
    if (!hasStored) return esc(t("models.form.needKey"));
    if (stored.preset && stored.preset !== S.form.preset) {
      return esc(t("models.form.key.otherPreset", { old: stored.preset, nw: S.form.preset }));
    }
  }
  return "";
}

async function doSave() {
  const bad = validateSave();
  if (bad) { S.msg = { tone: "bad", html: bad, inline: true }; return draw(); }
  const payload = {
    preset: S.form.preset,
    base_url: S.form.base_url.trim(),
    kind: S.form.kind || "openai",
    models: parseModels(S.form.models),
    fast_model: S.form.fast,
    strong_model: S.form.strong || S.form.fast,     // "同上" 在选择框里是空串
  };
  if (S.form.api_key) payload.api_key = S.form.api_key;
  S.saving = true; S.msg = null; draw();
  try {
    await saveModelConfig(payload);
    await refreshConfig();
    DRAFT = null;                 // 以服务端确认为准重新播种（手动改过的值已被保存）
    seedForm();
    S.msg = { tone: "ok", html: esc(t("models.saved", { src: srcLabel((S.config || {}).source || "user") })) };
  } catch (e) {
    S.msg = failMsg(e);
  } finally {
    S.saving = false; draw();
  }
}

async function doClear() {
  S.clearConfirm = false; S.saving = true; draw();
  try {
    await clearModelConfig();
    await refreshConfig();
    DRAFT = null; seedForm();
    S.msg = { tone: "ok", html: esc(t("models.cleared", { src: srcLabel((S.config || {}).source || "none") })) };
  } catch (e) {
    S.msg = failMsg(e);
  } finally {
    S.saving = false; draw();
  }
}

async function doTest(which) {
  const target = which === "strong" ? (S.form.strong || S.form.fast) : S.form.fast;
  if (!target) { S.msg = { tone: "warn", inline: true, html: esc(t("models.test.needModel")) }; return draw(); }
  S.msg = null;
  S.test = { pending: true, target };
  draw();
  const payload = { model: target };
  if (S.form.preset) payload.preset = S.form.preset;                     // 自定义网关也要 preset，后端据此选默认 kind
  if (S.form.base_url.trim()) payload.base_url = S.form.base_url.trim();
  if (S.form.api_key) payload.api_key = S.form.api_key;                  // 省略 = 用已存密钥（契约 §7.3）
  try {
    S.test = { target, data: (await testModel(payload)) || {} };
  } catch (e) {
    S.test = { target, err: e };
  }
  draw();
}

async function doPull() {
  S.msg = null;
  S.avail = { pending: true };
  draw();
  const q = {};
  if (S.form.preset) q.preset = S.form.preset;
  if (S.form.base_url.trim()) q.base_url = S.form.base_url.trim();
  if (S.form.api_key) q.api_key = S.form.api_key;
  try {
    S.avail = { data: (await listAvailableModels(q)) || {} };
  } catch (e) {
    S.avail = { err: e };
  }
  draw();
}

function doAppend() {
  const ids = ((S.avail && S.avail.data && S.avail.data.models) || []).map(modelId).filter(Boolean);
  const have = parseModels(S.form.models);
  const add = ids.filter((id) => !have.includes(id));
  if (!add.length) { S.msg = { tone: "", inline: true, html: esc(t("models.avail.nothing")) }; return draw(); }
  S.form.models = [...have, ...add].join("\n");
  normalizeForm();
  S.msg = { tone: "ok", html: esc(t("models.avail.appended", { n: add.length })) };
  draw();
}

async function doIssue() {
  S.msg = null; S.issuePending = true; draw();
  const label = (S.keyLabel || "").trim();
  try {
    const d = await createKey(label);
    REVEAL = { key: (d && d.key) || "", label: (d && d.api_key && d.api_key.label) || label };
    S.keyLabel = "";
    try { S.keys = await listKeys() || []; } catch { /* 列表失败不影响已展示的密钥 */ }
  } catch (e) {
    S.msg = failMsg(e);
  } finally {
    S.issuePending = false; draw();
  }
}

async function doRevoke(id) {
  const k = (S.keys || []).find((x) => x.id === id) || {};
  S.revokeConfirm = null; S.revokePending = true; draw();
  try {
    await revokeKey(id);
    try { S.keys = await listKeys() || []; } catch { /* 列表拉不回来就保留旧列表：不清空、不假装已刷新 */ }
    S.msg = { tone: "ok", html: esc(t("models.keys.revokeOk", { label: k.label || t("models.keys.unnamed") })) };
  } catch (e) {
    S.msg = failMsg(e);
  } finally {
    S.revokePending = false; draw();
  }
}

/** 复制：优先剪贴板 API（127.0.0.1 是安全上下文），失败退回选中+execCommand，并如实报告结果 */
async function doCopy() {
  if (!REVEAL) return;
  let ok = false;
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(REVEAL.key);
      ok = true;
    }
  } catch { ok = false; }
  if (!ok) {
    try {
      const ta = document.createElement("textarea");
      ta.value = REVEAL.key;
      ta.style.position = "fixed";
      ta.style.opacity = "0";
      document.body.appendChild(ta);
      ta.select();
      ok = document.execCommand("copy");
      ta.remove();
    } catch { ok = false; }
  }
  S.copyMsg = ok ? t("models.keys.copyOk") : t("models.keys.copyFail");
  draw();
}

/* ---------- 视图入口 ---------- */
export async function view(ctx) {
  ctx.setTitle(t("models.title"), t("models.sub"));
  S = {
    ctx, main: ctx.main, msg: null, errs: {}, presets: null, config: null, keys: [],
    keyLabel: "", form: DRAFT ? { ...DRAFT } : { preset: "", base_url: "", api_key: "", models: "", fast: "", strong: "", kind: "openai" },
    test: null, avail: null, clearConfirm: false, revokeConfirm: null,
    saving: false, issuePending: false, revokePending: false, copyMsg: "",
  };
  // 事件用属性赋值：view() 可能被"刷新"按钮重复调用，addEventListener 会叠加出双触发
  ctx.main.onclick = onClick;
  ctx.main.oninput = onInput;
  ctx.main.onchange = onChange;
  draw();                                  // 先出骨架：闸门不通过时这里就是终态
  if (!gate().ok) return;                  // 预览/未登录：一个请求都不发
  // 切语言后 shell 会重挂本视图 → 这里强制重取三块数据：hints / effective.note / label
  // 都是服务端按 Accept-Language 现算的，不重取就会停留在上一次语言的说明上（见 load()）。
  await load({ force: true });
  seedForm();
  draw();
}

function onInput(ev) {
  const id = ev.target && ev.target.id;
  if (id === "mfBase") S.form.base_url = ev.target.value;
  else if (id === "mfKey") S.form.api_key = ev.target.value;
  else if (id === "mfModels") S.form.models = ev.target.value;
  else if (id === "mkLabel") S.keyLabel = ev.target.value;
  else return;
  DRAFT = { ...S.form };
}

function onChange(ev) {
  const id = ev.target && ev.target.id;
  if (id === "mfPreset") applyPreset(ev.target.value);
  else if (id === "mfModels") { normalizeForm(); paintModelSelects(); }   // blur 后刷新快/强下拉，且不重建按钮
  else if (id === "mfFast") { S.form.fast = ev.target.value; DRAFT = { ...S.form }; }
  else if (id === "mfStrong") { S.form.strong = ev.target.value; DRAFT = { ...S.form }; }
}

async function onClick(ev) {
  const btn = ev.target.closest("[data-act]");
  if (!btn || !S.main.contains(btn)) return;
  const act = btn.getAttribute("data-act");
  if (act === "reload") return view(S.ctx);   // 重挂本视图：重新探测 + 重取三块数据
  if (act === "save") return doSave();
  if (act === "clear-open") { S.clearConfirm = true; return draw(); }
  if (act === "clear-cancel") { S.clearConfirm = false; return draw(); }
  if (act === "clear-ok") return doClear();
  if (act === "test-fast") return doTest("fast");
  if (act === "test-strong") return doTest("strong");
  if (act === "pull") return doPull();
  if (act === "append") return doAppend();
  if (act === "issue") return doIssue();
  if (act === "copy") return doCopy();
  if (act === "dismiss") { REVEAL = null; S.copyMsg = ""; return draw(); }
  if (act === "revoke") { S.revokeConfirm = btn.getAttribute("data-id"); return draw(); }
  if (act === "revoke-cancel") { S.revokeConfirm = null; return draw(); }
  if (act === "revoke-ok") return doRevoke(S.revokeConfirm);
}
