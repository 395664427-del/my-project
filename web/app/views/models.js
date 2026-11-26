/* ============================================================================
   模型与接入（US：003 契约 §7 模型配置 / §5 API Key）
   本页三条纪律（都写在界面上，不靠注释自证）：
     · 密钥永不回显：读接口只回掩码（§7.5），所以输入框永远是空的——留空 = 沿用已存值。
       不把密钥读回浏览器，是宪法 Principle VIII 的显式边界，不是"懒得做回填"。
     · 连通性测试是**真实调用**：会花掉极少的钱，所以按钮旁必须写明费用；
       反过来，预览模式（mode ≠ api）下本页不渲染表单、不发任何写请求——不伪造成功。
     · 四来源只显示不重算：source 的解析优先级由后端唯一实现（§7.2），本页只把用户看的信息说清。
   ========================================================================== */
import { t, registerDict, LANG } from "../i18n.js?v=20261028a";
import { icon, pill, dotPill, card, notice, empty, kv, pageHead, esc } from "../ui.js";
import {
  Store, canWrite, getModelPresets, getModelConfig, saveModelConfig, clearModelConfig, restoreModelConfig,
  getDeploymentProfile,
  testModel, listAvailableModels, listKeys, createKey, revokeKey, req,
  listModelProfiles, createModelProfile, updateModelProfile, deleteModelProfile,
  testModelProfile, activateModelProfile,
} from "../api.js?v=20261125a";

registerDict({
  zh: {
    "models.title": "模型与接入",
    "models.sub": "模型来源、网关凭证与对外 API Key（读写走 003 平台后端契约 §7 / §5）",
    "models.mode.api": "平台后端（api）",
    "models.mode.dev": "本机预览数据面（dev）",
    "models.mode.demo": "静态样例（demo）",
    "models.secA": "A · 模型配置",
    "models.secA.lead": "先管理模型档案（可多份、多厂家），再点「测试」验证多模态；只有验证通过的档案能用于全流程分析",
    "models.deploy.title": "部署形态与能力边界",
    "models.deploy.kind": "形态",
    "models.deploy.residency": "数据驻留",
    "models.deploy.offline": "离线",
    "models.deploy.sync": "同步策略",
    "models.deploy.central": "需要中心/联网的能力",
    "models.deploy.yes": "是",
    "models.deploy.no": "否",
    "models.pf.title": "模型档案",
    "models.pf.lead": "一个账号可以保存多份档案（不同厂家/网关/模型）；任务与对话可以选择本次使用哪一份。",
    "models.pf.add": "新增档案",
    "models.pf.empty": "还没有自有档案：全流程分析会使用系统默认（如果已配置并验证）。",
    "models.pf.name": "档案名",
    "models.pf.models": "模型",
    "models.pf.vision": "多模态验证",
    "models.pf.verified": "已验证",
    "models.pf.unverified": "未验证",
    "models.pf.default": "默认",
    "models.pf.test": "测试",
    "models.pf.testing": "测试中…",
    "models.pf.activate": "设为默认",
    "models.pf.edit": "编辑",
    "models.pf.delete": "删除",
    "models.pf.deleteConfirm": "确认删除这份档案？历史版本仍保留在下方「密钥保管」里。",
    "models.pf.deleteOk": "确认删除",
    "models.pf.save": "保存档案",
    "models.pf.saving": "保存中…",
    "models.pf.cancel": "取消",
    "models.pf.keyPh": "API Key（编辑时留空 = 沿用已存值）",
    "models.pf.testFee": "测试会对快/强模型各发起一次真实带图调用（有微不足道的费用）。",
    "models.pf.testOk": "测试通过：快/强模型均接受图像输入。",
    "models.pf.testBad": "测试未通过：该档案不能用于全流程分析。",
    "models.pf.needTest": "未验证：先测试通过，才能设为默认或用于全流程分析。",
    "models.pf.system": "系统默认",
    "models.pf.systemNote": "系统默认由平台管理员在「系统管理」里维护；这里只显示它是否已验证。",
    "models.caps.lead": "能力学习状态来自档案的 capabilities（测试时学习并由服务端持久化）；只展示服务端结果，不推断。",
    "models.caps.none": "能力未学习（测试后由服务端给出）",
    "models.caps.thinking": "thinking 字段",
    "models.caps.thinking.auto": "自动探测",
    "models.caps.thinking.yes": "支持",
    "models.caps.thinking.no": "不支持",
    "models.caps.effort": "reasoning_effort 字段",
    "models.caps.effortY": "支持",
    "models.caps.effortN": "未声明",
    "models.preset.pending": "待核实",
    "models.preset.pendingNote": "base_url 与模型 ID 留空：预设不提供猜测值。请填写端点、拉取可用模型并带图测试后再用于全流程分析。",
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
    "models.src.local.d": "正在使用宿主提供的凭证：进程环境变量 VIDEO ARTS_GATEWAY_BASE_URL / _API_KEY，或本机 Kimi Code CLI 配置（仅当平台开启 allow_local_gateway 时可用）；平台不回显它的任何字符。",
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
    "models.vault.title": "密钥如何保存",
    "models.vault.lead": "下面四条都是后端事实（字段见右下方核对区），不是宣传语；每条都能在接口响应里找到对应字段。",
    "models.vault.enc1.t": "① 加密入库",
    "models.vault.enc1.d": "密钥先用 Fernet（AES-128-CBC + HMAC）加密，再把密文写进数据库；加密密钥在 var/secret.key（权限 0600，不进版本库）。会话签名用另一把密钥，轮换凭证密钥不会把所有人踢下线。",
    "models.vault.enc2.t": "② 接口只回掩码，元数据可见",
    "models.vault.enc2.d": "任何读接口只回掩码（•••• + 后 4 位）。管理页只有系统默认那一份：管理员看不到你的密钥，但能看到元数据（网关地址、模型清单、是否含密钥、更新时间、密钥指纹）。这不是对主机管理员的防御——能读到 var/secret.key 的人可以解开已存密钥（见④）。密钥不落任何<b>持久</b>存储：localStorage / Cookie / URL 都没有（登录态 Cookie 只含会话令牌，不含配置密钥）；表单里粘贴的 Key 只存在当前页面的内存里，刷新即消失。",
    "models.vault.enc3.t": "③ 按用户隔离",
    "models.vault.enc3.d": "配置按用户各自保存：同一租户内也互不可见、互不覆盖。你自己配了就用你的，没配才用系统默认。",
    "models.vault.enc4.t": "④ 不丢的条件",
    "models.vault.enc4.d": "配置跨重启保留；升级后用 panoptes.platform doctor 可以逐条验证已存密钥仍可解密——读不出来的会被点名，不会静默。但 var/secret.key 与 var/platform.db 必须一起备份：只丢密钥文件会让已存密钥无法解密，那种情况下本页会明确要求你重新填写，而不是假装正常。",
    "models.vault.facts": "当前实例的保全事实（服务端字段，原文）",
    "models.vault.scheme": "加密方案",
    "models.vault.fingerprint": "加密密钥指纹",
    "models.vault.keyFile": "密钥文件",
    "models.vault.fpNote": "换过密钥文件时指纹会变，可用来核对备份里的密钥文件与当前实例是不是同一把。",
    "models.vault.scope": "保存范围",
    "models.vault.scopePerUser": "按用户（每个账号各自一份）",
    "models.vault.encrypted": "加密状态",
    "models.vault.encryptedYes": "已加密入库",
    "models.vault.encryptedNo": "未加密（服务端上报 encrypted=false）",
    "models.vault.notReported": "服务端未上报",
    "models.vault.readable": "已存密钥可解密",
    "models.vault.readableYes": "可解密",
    "models.vault.readableNo": "不可读",
    "models.vault.readableNoWhy": "服务端未给出具体原因（readable=false）",
    "models.vault.readableReason.keyMissing": "加密密钥文件不在（var/secret.key 丢失）",
    "models.vault.readableReason.keyChanged": "加密密钥文件已被更换",
    "models.vault.readableReason.other": "服务端给出的原因代码：{code}",
    "models.vault.readableNext": "请重新填写 API Key；历史版本里可能还留着上一版，可先尝试恢复。",
    "models.vault.unreadable": "已存密钥无法解密：{reason}。{next}",
    "models.vault.fpMissing": "指纹为空：读不到密钥文件，加密状态异常，请检查 var/secret.key。",
    "models.vault.fpPending": "本账号还没有保存过配置，加密密钥文件尚未生成（首次保存配置时创建，备份动作也会创建它）。",
    "models.vault.noVault": "服务端未返回 vault 块（后端版本可能较旧）：上面四条是契约 §7.6 的口径，未能与本实例核对。",
    "models.vault.badge": "已加密保存",
    "models.vault.badgeInstance": "本实例已启用加密",
    "models.vault.savedAt": "保存于",
    "models.vault.savedBy": "保存者",
    "models.vault.owner": "配置属主",
    "models.vault.history.title": "历史版本（最近 {n} 条）",
    "models.vault.history.lead": "每次实质变更（换 Key / 换网关 / 换模型）都会把被覆盖的那一版留在下面；历史里同样只存密文与元数据，接口不回显任何密钥内容。",
    "models.vault.history.col.at": "时间",
    "models.vault.history.col.label": "显示名",
    "models.vault.history.col.fast": "快模型",
    "models.vault.history.col.strong": "强模型",
    "models.vault.history.col.hasKey": "是否含密钥",
    "models.vault.history.col.current": "是否当前",
    "models.vault.history.hasKey": "含密钥",
    "models.vault.history.hasKeyNo": "不含密钥",
    "models.vault.history.current": "当前",
    "models.vault.history.confirmH": "确认恢复这一版？",
    "models.vault.history.confirmB": "恢复会把当前配置换成这一版；当前版本会另存为历史，可再切回。",
    "models.vault.history.restore": "恢复此版本",
    "models.vault.history.restoring": "恢复中…",
    "models.vault.history.restored": "已恢复 {at} 的版本。",
    "models.vault.history.noRestore": "平台未开启版本恢复（restore_supported=false）：本表只读。",
    "models.vault.history.unlabeled": "未命名",
    "models.form.hasUserRead": "已保存（不可读）",
    "models.form.key.phUnreadable": "已存密钥不可读：请重新填写",
    "models.form.title": "自有配置",
    "models.form.lead": "填网关地址 + API Key → 模型列表自动获取、快/强自动选好 → 保存。预设只提供默认值，一切仍可手改。",
    "models.form.preset": "服务商预设",
    "models.form.base": "网关地址（base_url）",
    "models.form.base.ph": "https://example.com/v1",
    "models.form.base.req": "网关地址不能为空（custom 预设需要你填写完整的 OpenAI 兼容地址）。",
    "models.form.key": "API Key",
    "models.form.key.phNew": "粘贴你的 API Key（如 sk-…）",
    "models.form.key.phSaved": "已保存 {hint}；留空 = 沿用已存值",
    "models.form.key.note": "密钥加密入库、接口永不回显（契约 §7.5/§7.6）：输入框不回填已存密钥，留空表示沿用。加密挡住的是「数据库或备份被拿走就能直接拿去用」；它挡不住「能读到本机 var/secret.key 的人」——平台必须用这份密钥去调模型，所以密钥文件与数据库要一起保管。",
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
    "models.doctor.btn": "一键诊断",
    "models.doctor.running": "诊断中…（最多一次真实 /models 请求）",
    "models.doctor.title": "连接诊断",
    "models.doctor.dns": "域名解析",
    "models.doctor.ssrf": "安全闸",
    "models.doctor.gateway": "网关凭证/可达",
    "models.doctor.models": "模型清单",
    "models.doctor.ok": "未发现阻断问题",
    "models.doctor.bad": "存在阻断问题",
    "models.doctor.remedy": "怎么办",
    "models.test.fee": "两个测试按钮都会真实发起一次极小调用（有微不足道的费用）；不点就不会产生调用。注意：本表单的测试只做连通性诊断，不改变档案验证状态——要让档案可用于全流程分析，请用上方档案表的「测试」。",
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
    "models.auto.lead": "只需填网关地址与 API Key：模型列表自动拉取、快/强模型自动选好，无需手工配置（仍可手改）。",
    "models.auto.fetching": "正在自动获取模型列表…",
    "models.auto.ok": "已自动获取 {n} 个模型并填好快/强模型（可手改）。",
    "models.auto.failed": "自动获取失败：{note} 可手动填写模型，或点「拉取可用模型」重试。",
    "models.auto.unsupported": "该网关不支持 /models 列表：请手动填写模型 ID。",
    "models.auto.needKey": "填写 API Key 后自动获取模型列表。",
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
    "models.saveEnable": "保存并启用",
    "models.single.title": "模型配置（一套 · 全员共用）",
    "models.single.lead": "只需填网关 URL 与 API Key：模型列表自动获取、快/强自动建议。点「保存并启用」后全体用户共用这套配置。",
    "models.single.shared": "全员共用",
    "models.single.secLead": "一套共享模型配置：管理员填 URL + API Key，模型列表自动获取，保存并启用后全员共用",
    "models.single.tiers": "高级：快/强模型（已自动建议，一般无需修改）",
    "models.single.userNotice": "模型由管理员统一配置，本账号无需单独配置；当前生效配置见下方。",
    "models.single.userEmpty": "尚未配置模型：请联系管理员在本页完成配置（填 URL + API Key，模型列表自动获取）。",
    "models.enable.pending": "保存并验证中…",
    "models.enable.verified": "已验证并设为默认",
    "models.enable.visionMissing": "已保存·缺视觉",
    "models.enable.visionMissingNote": "该模型不接受图像：聊天可手动选用此档案，全流程分析需换视觉模型后重测。",
    "models.enable.failed": "保存或验证失败",
    "models.enable.failedHint": "可点上方「一键诊断」定位根因，或修改配置后重测。",
    "models.enable.retest": "重测",
    "models.key.stored": "已存密钥 {hint}（留空=沿用）",
    "models.chips.manual": "手动录入（与自动获取同等可用）",
    "models.chips.title": "点选模型（自动获取）",
    "models.chips.search": "搜索模型…",
    "models.chips.noMatch": "没有匹配的模型",
  },
  en: {
    "models.title": "Models & access",
    "models.sub": "Model sources, gateway credentials and integration API keys (reads/writes go through the 003 backend contract §7 / §5)",
    "models.mode.api": "Platform backend (api)",
    "models.mode.dev": "Local preview data plane (dev)",
    "models.mode.demo": "Static samples (demo)",
    "models.secA": "A · Model configuration",
    "models.deploy.title": "Deployment profile & capability limits",
    "models.deploy.kind": "Profile",
    "models.deploy.residency": "Data residency",
    "models.deploy.offline": "Offline",
    "models.deploy.sync": "Sync policy",
    "models.deploy.central": "Requires central/network",
    "models.deploy.yes": "Yes",
    "models.deploy.no": "No",
    "models.secA.lead": "Manage model profiles first (multiple providers allowed), then run “Test” to prove multimodal support; only verified profiles can be used for full analysis",
    "models.pf.title": "Model profiles",
    "models.pf.lead": "One account can keep several profiles (different providers, gateways, models); tasks and chat can choose which one to use.",
    "models.pf.add": "New profile",
    "models.pf.empty": "No personal profile yet: full analysis will use the system default (if configured and verified).",
    "models.pf.name": "Profile name",
    "models.pf.models": "Models",
    "models.pf.vision": "Multimodal check",
    "models.pf.verified": "Verified",
    "models.pf.unverified": "Unverified",
    "models.pf.default": "Default",
    "models.pf.test": "Test",
    "models.pf.testing": "Testing…",
    "models.pf.activate": "Make default",
    "models.pf.edit": "Edit",
    "models.pf.delete": "Delete",
    "models.pf.deleteConfirm": "Delete this profile? Previous revisions remain under “Key custody” below.",
    "models.pf.deleteOk": "Confirm delete",
    "models.pf.save": "Save profile",
    "models.pf.saving": "Saving…",
    "models.pf.cancel": "Cancel",
    "models.pf.keyPh": "API key (leave blank when editing to keep the stored one)",
    "models.pf.testFee": "The test makes one real image call per fast/strong model (a negligible cost).",
    "models.pf.testOk": "Test passed: both fast and strong models accept image input.",
    "models.pf.testBad": "Test failed: this profile cannot be used for full analysis.",
    "models.pf.needTest": "Unverified: test it before making it default or using it for full analysis.",
    "models.pf.system": "System default",
    "models.pf.systemNote": "The system default is maintained by the platform administrator in Administration; this page only shows whether it is verified.",
    "models.caps.lead": "Capability learning comes from the profile's capabilities (learned during tests and persisted by the server); the server's result is displayed, never inferred.",
    "models.caps.none": "Capabilities not learned yet (reported by the server after a test)",
    "models.caps.thinking": "thinking field",
    "models.caps.thinking.auto": "Auto-probe",
    "models.caps.thinking.yes": "Supported",
    "models.caps.thinking.no": "Not supported",
    "models.caps.effort": "reasoning_effort field",
    "models.caps.effortY": "Supported",
    "models.caps.effortN": "Not declared",
    "models.preset.pending": "Pending verification",
    "models.preset.pendingNote": "base_url and model IDs are empty: the preset supplies no guessed values. Fill in the endpoint, fetch available models and run the vision test before using it for full analysis.",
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
    "models.src.local.d": "Using host-provided credentials: the process environment (VIDEO ARTS_GATEWAY_BASE_URL / _API_KEY) or the local Kimi Code CLI config (only when the platform enables allow_local_gateway); the platform echoes none of it.",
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
    "models.vault.title": "How keys are stored",
    "models.vault.lead": "The four points below are backend facts (fields listed in the check block further down), not marketing lines; each one maps to a field in the API response.",
    "models.vault.enc1.t": "① Encrypted at rest",
    "models.vault.enc1.d": "The key is encrypted with Fernet (AES-128-CBC + HMAC) before the ciphertext is written to the database; the vault key lives in var/secret.key (mode 0600, not in version control). Session signing uses a different key, so rotating the credential key does not sign everyone out.",
    "models.vault.enc2.t": "② Interface returns masks only; metadata is visible",
    "models.vault.enc2.d": "Every read endpoint returns only a mask (•••• plus the last 4 characters). The admin page holds the system default only: an administrator cannot see your key, but can see metadata (gateway URL, model list, whether a key is stored, update time, vault key fingerprint). This is not a defence against the host administrator — whoever can read var/secret.key can decrypt stored keys (see ④). The key is kept in no <b>persistent</b> storage: not in localStorage, cookies or a URL (the session cookie carries only the session token, never the configuration key); a key pasted into the form lives only in this page's memory and disappears on reload.",
    "models.vault.enc3.t": "③ Isolated per user",
    "models.vault.enc3.d": "Configuration is stored per user: inside the same tenant it stays invisible and unoverwritten across accounts. Your own config is used when you have one; only otherwise does the system default apply.",
    "models.vault.enc4.t": "④ What it takes not to lose it",
    "models.vault.enc4.d": "The configuration survives restarts; after an upgrade, `panoptes.platform doctor` re-checks every stored key by trying to decrypt it — anything unreadable is named, never passed over in silence. But var/secret.key and var/platform.db must be backed up together: losing only the key file makes stored keys undecryptable, and this page then asks you to re-enter them instead of pretending everything is fine.",
    "models.vault.facts": "Vault facts for this instance (server fields, verbatim)",
    "models.vault.scheme": "Scheme",
    "models.vault.fingerprint": "Vault key fingerprint",
    "models.vault.keyFile": "Key file",
    "models.vault.fpNote": "The fingerprint changes when the key file is replaced, which is how you check whether a backup holds the same key file this instance uses.",
    "models.vault.scope": "Scope",
    "models.vault.scopePerUser": "Per user (one per account)",
    "models.vault.encrypted": "Encryption",
    "models.vault.encryptedYes": "encrypted at rest",
    "models.vault.encryptedNo": "not encrypted (server reported encrypted=false)",
    "models.vault.notReported": "not reported by the server",
    "models.vault.readable": "Stored key decryptable",
    "models.vault.readableYes": "decryptable",
    "models.vault.readableNo": "unreadable",
    "models.vault.readableNoWhy": "the server gave no specific reason (readable=false)",
    "models.vault.readableReason.keyMissing": "the encryption key file is gone (var/secret.key missing)",
    "models.vault.readableReason.keyChanged": "the encryption key file has been replaced",
    "models.vault.readableReason.other": "reason code from the server: {code}",
    "models.vault.readableNext": "Enter the API key again; a previous version may still be in the history below, which you can try restoring first.",
    "models.vault.unreadable": "The stored key cannot be decrypted: {reason}. {next}",
    "models.vault.fpMissing": "Empty fingerprint: the key file cannot be read — the vault is in a bad state, check var/secret.key.",
    "models.vault.fpPending": "This account has no saved configuration yet, so the vault key file has not been created (it is created on the first save, and by a backup run).",
    "models.vault.noVault": "The server returned no vault block (backend may be older): the four points above come from contract §7.6 and could not be checked against this instance.",
    "models.vault.badge": "Saved encrypted",
    "models.vault.badgeInstance": "Encryption enabled on this instance",
    "models.vault.savedAt": "Saved at",
    "models.vault.savedBy": "Saved by",
    "models.vault.owner": "Owner",
    "models.vault.history.title": "History (latest {n})",
    "models.vault.history.lead": "Every material change (key / gateway / models) keeps the version it replaced below; history stores ciphertext and metadata only, and the API never echoes any key content.",
    "models.vault.history.col.at": "Time",
    "models.vault.history.col.label": "Label",
    "models.vault.history.col.fast": "Fast model",
    "models.vault.history.col.strong": "Strong model",
    "models.vault.history.col.hasKey": "Has key",
    "models.vault.history.col.current": "Current",
    "models.vault.history.hasKey": "has key",
    "models.vault.history.hasKeyNo": "no key",
    "models.vault.history.current": "current",
    "models.vault.history.confirmH": "Restore this version?",
    "models.vault.history.confirmB": "Restoring replaces the current configuration with this version; the current one is kept in the history, so you can switch back.",
    "models.vault.history.restore": "Restore this version",
    "models.vault.history.restoring": "Restoring…",
    "models.vault.history.restored": "Restored the version from {at}.",
    "models.vault.history.noRestore": "Version restore is disabled on this platform (restore_supported=false): this table is read-only.",
    "models.vault.history.unlabeled": "unlabeled",
    "models.form.hasUserRead": "Saved (unreadable)",
    "models.form.key.phUnreadable": "stored key unreadable: please enter it again",
    "models.form.title": "Own configuration",
    "models.form.lead": "Enter the gateway URL + API key → the model list is fetched and fast/strong picked automatically → save. Presets only supply defaults; everything stays editable.",
    "models.form.preset": "Provider preset",
    "models.form.base": "Gateway URL (base_url)",
    "models.form.base.ph": "https://example.com/v1",
    "models.form.base.req": "The gateway URL cannot be empty (the custom preset expects a full OpenAI-compatible URL).",
    "models.form.key": "API key",
    "models.form.key.phNew": "Paste your API key (e.g. sk-…)",
    "models.form.key.phSaved": "Saved {hint}; leave blank to keep it",
    "models.form.key.note": "Keys are stored encrypted and never echoed by the API (contract §7.5/§7.6): this field is never prefilled, and leaving it blank keeps the stored value. What the encryption stops is “whoever takes the database or a backup can use the key straight away”; what it does not stop is “whoever can read var/secret.key on this host” — the platform needs that file to call your models, so the key file and the database must be kept together.",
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
    "models.doctor.btn": "Diagnose",
    "models.doctor.running": "Diagnosing… (at most one real /models request)",
    "models.doctor.title": "Connection diagnosis",
    "models.doctor.dns": "DNS resolution",
    "models.doctor.ssrf": "Security gate",
    "models.doctor.gateway": "Gateway credentials/reach",
    "models.doctor.models": "Model list",
    "models.doctor.ok": "No blocking issue found",
    "models.doctor.bad": "Blocking issue found",
    "models.doctor.remedy": "Remedy",
    "models.test.fee": "Both test buttons make one real minimal call (a negligible cost); if you never press them, no call happens. Note: tests in this form only diagnose connectivity and do not verify the profile — use “Test” in the profile table above to make a profile usable for full analysis.",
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
    "models.auto.lead": "Just enter the gateway URL and API key: the model list is fetched automatically and fast/strong models are picked for you — no manual model setup (still editable).",
    "models.auto.fetching": "Fetching the model list automatically…",
    "models.auto.ok": "Fetched {n} models and auto-filled fast/strong (editable).",
    "models.auto.failed": "Auto-fetch failed: {note} Enter models manually, or retry with “Pull available models”.",
    "models.auto.unsupported": "This gateway does not support the /models list: enter model IDs manually.",
    "models.auto.needKey": "Enter an API key to fetch the model list automatically.",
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
    "models.saveEnable": "Save & enable",
    "models.single.title": "Model configuration (one setup, shared by all)",
    "models.single.lead": "Just enter the gateway URL and API key: the model list is fetched automatically and fast/strong are suggested. After “Save & enable”, all users share this configuration.",
    "models.single.shared": "Shared by all users",
    "models.single.secLead": "One shared model configuration: the administrator enters URL + API key, the model list is auto-fetched, and everyone shares it once saved and enabled",
    "models.single.tiers": "Advanced: fast/strong models (auto-suggested; usually no change needed)",
    "models.single.userNotice": "Models are configured centrally by the administrator; no per-account setup is needed. The effective configuration is shown below.",
    "models.single.userEmpty": "No model configured yet: ask your administrator to complete setup on this page (URL + API key, model list auto-fetched).",
    "models.enable.pending": "Saving & verifying…",
    "models.enable.verified": "Verified & set as default",
    "models.enable.visionMissing": "Saved, vision missing",
    "models.enable.visionMissingNote": "This model rejects images: chat can select this profile manually; full-pipeline analysis needs a vision model, then retest.",
    "models.enable.failed": "Saving or verification failed",
    "models.enable.failedHint": "Use “Diagnose” above to find the root cause, or edit the configuration and retest.",
    "models.enable.retest": "Retest",
    "models.key.stored": "Stored key {hint} (leave blank to reuse)",
    "models.chips.manual": "Manual entry (equally valid)",
    "models.chips.title": "Pick models (auto-fetched)",
    "models.chips.search": "Search models…",
    "models.chips.noMatch": "No matching models",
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
let EDIT_ID = "";        // 主表单当前编辑的档案 id（随 DRAFT 跨重挂保留；空 = 新建）
let S = null;            // 本次挂载的状态，每次 view() 重建

/* ---------- 小工具 ---------- */
const parseModels = (raw) =>
  [...new Set(String(raw ?? "").split(/[\n,;，；]+/).map((s) => s.trim()).filter(Boolean))];
const modelId = (m) => (typeof m === "string" ? m : String((m && (m.id || m.name || m.model)) || ""));
const presetLabel = (p) => (LANG === "zh" ? p.label_zh || p.label_en || p.id : p.label_en || p.label_zh || p.id);
const escOr = (v, fallback) => (v === undefined || v === null || v === "" ? fallback : esc(String(v)));
const faint = () => `<span class="faint">${esc(t("models.eff.notSet"))}</span>`;

/** 自动获取到的模型 id（S.avail 由 doPull 与 autoFetchModels 表单分支写入） */
const availIds = () => (((S.avail && S.avail.data && S.avail.data.models) || []).map(modelId).filter(Boolean));
/** 快/强下拉的候选 = 已选列表 ∪ 自动获取列表（保序去重）；校验仍以已选列表为准 */
function formModelIds() {
  const union = parseModels(S.form.models);
  for (const id of availIds()) if (!union.includes(id)) union.push(id);
  return union;
}
/** 409 model_not_verified：激活被拒（未验证）——归入"缺视觉"而非硬失败 */
const isNotVerified = (e) => !!e && (e.code === "model_not_verified" || e.status === 409);

/* ---------- 一套共享配置（镜像形态，2026-11-26 收敛） ----------
   allow_user_config=false 时产品面退化为「管理员配一套、全员共用」：
   管理员的主表单直接写系统档案（scope=system，走既有 create/update→test→activate），
   普通用户只读生效状态。后端解析/加密/SSRF/验证机制一律不变，只是不再暴露多档案的复杂性。
   开关来自服务端策略（presets.allow_user_config），前端不自行推断权限。 */
const singleMode = () => !!S && (S.presets || {}).allow_user_config === false;
const isAdmin = () => !!(Store.session && Store.session.capabilities && Store.session.capabilities.admin);
/** 单配置模式下唯一的配置实体 = 系统默认档案（GET /api/model/config 的 system_default） */
const singleProfile = () => (S.config && S.config.system_default) || null;

/** 能力学习状态（056 T031/T035）：只展示服务端持久化的 capabilities
    （supports_thinking: auto|yes|no；supports_reasoning_effort: bool），不推断、不本地探测。 */
function capsChips(c) {
  const caps = c && typeof c === "object" ? c : null;
  if (!caps || !Object.keys(caps).length) return `<span class="faint">${esc(t("models.caps.none"))}</span>`;
  const th = String(caps.supports_thinking || "auto");
  const thKey = { auto: "models.caps.thinking.auto", yes: "models.caps.thinking.yes", no: "models.caps.thinking.no" }[th] || "models.caps.thinking.auto";
  const thTone = th === "yes" ? "green" : th === "no" ? "grey" : "blue";
  const out = [pill(`${esc(t("models.caps.thinking"))}: ${esc(t(thKey))}`, thTone)];
  if (caps.supports_reasoning_effort === true) out.push(pill(`${esc(t("models.caps.effort"))}: ${esc(t("models.caps.effortY"))}`, "green"));
  else if (caps.supports_reasoning_effort === false) out.push(pill(`${esc(t("models.caps.effort"))}: ${esc(t("models.caps.effortN"))}`, "grey"));
  return out.join(" ");
}

/** huawei-maas 预设（056）：base_url/模型 ID 留空待核实——按语言展示服务端 notes 原文，
    不猜默认值；服务端没给 notes 时才用本页兜底文案。 */
function presetPendingHtml(pr) {
  const notes = LANG === "zh" ? (pr.notes_zh || pr.notes_en || "") : (pr.notes_en || pr.notes_zh || "");
  return `<div style="margin-top:10px;">${notice(`
    <div class="row row-gap wrap">${pill(esc(t("models.preset.pending")), "amber")}
      <span class="hint-ink">${esc(notes || t("models.preset.pendingNote"))}</span></div>`, "warn")}</div>`;
}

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
    listModelProfiles().then((d) => { S.profiles = d || {}; }).catch((e) => { S.errs.profiles = e; }),
  ]);
}

/* ---------- 表单（草稿是唯一写入侧真值，DOM 只是它的投影） ---------- */
function seedForm() {
  if (DRAFT) { S.form = { ...DRAFT }; S.editId = EDIT_ID; return; }
  // 一套共享配置：直接以系统默认档案播种（管理员编辑的就是全员用的那套）。
  if (singleMode()) {
    const sp = singleProfile();
    S.editId = EDIT_ID = sp ? sp.id : "";
    S.form = sp ? {
      preset: sp.preset || "custom",
      base_url: sp.base_url || "",
      api_key: "",       // 永远空：接口不回显密钥，留空 = 沿用已存值（契约 §7.3）
      models: (sp.models || []).map(modelId).filter(Boolean).join("\n"),
      fast: sp.fast_model || "",
      strong: sp.strong_model || "",
      kind: sp.kind || "openai",
    } : { preset: "custom", base_url: "", api_key: "", models: "", fast: "", strong: "", kind: "openai" };
    normalizeForm();
    return;
  }
  // 真正生效的是档案（resolve 只读档案）：优先用"用户默认档案"播种，主保存按钮随之走档案路径。
  const def = ((S.profiles && S.profiles.profiles) || []).find((p) => p.scope === "user" && p.is_default);
  if (def) {
    S.editId = EDIT_ID = def.id;
    S.form = {
      preset: def.preset || "",
      base_url: def.base_url || "",
      api_key: "",       // 永远空：接口不回显密钥，留空 = 沿用已存值（契约 §7.3）
      models: (def.models || []).map(modelId).filter(Boolean).join("\n"),
      fast: def.fast_model || "",
      strong: def.strong_model || "",
      kind: def.kind || (presetById(def.preset) || {}).kind || "openai",
    };
    normalizeForm();
    return;
  }
  S.editId = EDIT_ID = "";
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

/** 显示名：后端落库时把预设名固定成 `label_zh`（`_write_config`），英文界面会因此露出中文名。
    只在"存下来的名字正好等于该预设自己的中/英名"时按当前语言重取（预设目录来自后端接口）；
    自定义名字一字不改——不猜、也不覆盖用户自己填的东西。 */
function displayName(label, presetId) {
  const pr = presetById(presetId);
  if (pr && label && (label === pr.label_zh || label === pr.label_en)) return presetLabel(pr);
  return label || (pr ? presetLabel(pr) : "");
}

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
  S.test = null; S.avail = null; S.doctor = null;      // 换网关后旧的"连通"结论不再代表当前配置，留着会误导
  // 提示贴在表单里（而不是页顶）：用户刚动的就是这个下拉，说明要跟它待在一起
  S.msg = { tone: "", inline: true, html: esc(t("models.form.switched", { name: pr ? presetLabel(pr) : id })) };
  normalizeForm();
  draw();
}

/* ---------- 区块渲染 ---------- */
/* ---------- 多模型档案（007） ---------- */
function pfEmptyForm() {
  const pr = firstPreset();
  const ids = pr ? (pr.models || []).map(modelId).filter(Boolean) : [];
  return {
    id: "", name: "", preset: pr ? pr.id : "custom",
    base_url: pr ? pr.base_url || "" : "", api_key: "",
    models: ids.join("\n"), fast: tierId(pr, "fast") || ids[0] || "",
    strong: tierId(pr, "strong") || ids[0] || "",
  };
}

function pfPresetOptions(cur) {
  const presets = (S.presets && S.presets.presets) || [];
  const unknown = cur && !presets.some((p) => p.id === cur);
  return `${unknown ? `<option value="${esc(cur)}" selected>${esc(cur)}</option>` : ""}
    ${presets.map((p) => `<option value="${esc(p.id)}" ${p.id === cur ? "selected" : ""}>${esc(presetLabel(p))}</option>`).join("")}`;
}

function pfFormBody() {
  const f = S.pf;
  const busy = !!S.pfBusy;
  const rows = (S.profiles && S.profiles.profiles) || [];
  const msg = S.pfMsg ? `<div style="margin:10px 0;">${notice(S.pfMsg.html, S.pfMsg.tone)}</div>` : "";
  const test = S.pfTest && S.pfTest.data;
  const testBox = S.pfTest && S.pfTest.pending
    ? `<div class="mdl-res"><div class="h">${esc(t("models.pf.testing"))} · <span class="mono">${esc(S.pfTest.id)}</span></div></div>`
    : (test ? `<div class="mdl-res ${test.ok ? "ok" : "bad"}">
        <div class="h">${esc(test.ok ? t("models.pf.testOk") : t("models.pf.testBad"))}</div>
        <div class="hint" style="margin-top:6px;">${(test.models || []).map((m) =>
          `<span class="tag-mono">${esc(m.model)} · ${m.ok ? "✓" : "✗"}${m.latency_ms != null ? ` · ${esc(String(m.latency_ms))}ms` : ""}</span>`).join(" ")}</div>
        ${(test.models || []).filter((m) => !m.ok).map((m) =>
          `<div class="hint" style="margin-top:4px;">${esc(m.model)}：${esc(m.error_code || "")} ${esc(String(m.error || m.note || "").slice(0, 180))}</div>`).join("")}
      </div>` : "");
  const list = rows.length ? `<div class="cfg-tblwrap"><table class="tbl">
      <thead><tr>
        <th>${esc(t("models.pf.name"))}</th><th>${esc(t("models.pf.models"))}</th>
        <th>${esc(t("models.pf.vision"))}</th><th class="r"></th>
      </tr></thead><tbody>
      ${rows.map((p) => `<tr>
        <td><b>${esc(p.name || p.label || p.preset)}</b>
          ${p.is_default ? `<span class="pill ok" style="margin-left:6px;">${esc(t("models.pf.default"))}</span>` : ""}
          ${p.preset === "huawei-maas" ? `<span class="pill warn" style="margin-left:6px;">${esc(t("models.preset.pending"))}</span>` : ""}
          <div class="hint mono">${esc(p.base_url)}</div></td>
        <td class="mono">${esc(p.fast_model)}${p.strong_model && p.strong_model !== p.fast_model ? ` / ${esc(p.strong_model)}` : ""}
          <div class="hint" style="margin-top:4px;">${capsChips(p.capabilities)}</div></td>
        <td>${p.vision_ok
          ? `<span class="pill ok">${esc(t("models.pf.verified"))}</span>`
          : `<span class="pill warn">${esc(t("models.pf.unverified"))}</span>`}</td>
        <td class="r">
          <button class="btn sm" data-act="pf-test" data-id="${esc(p.id)}">${esc(t("models.pf.test"))}</button>
          <button class="btn sm" data-act="pf-default" data-id="${esc(p.id)}" ${p.vision_ok ? "" : "disabled"}
            title="${esc(t("models.pf.needTest"))}">${esc(t("models.pf.activate"))}</button>
          <button class="btn sm" data-act="pf-edit" data-id="${esc(p.id)}">${esc(t("models.pf.edit"))}</button>
          ${S.pfDelete === p.id
            ? `<div class="hint" style="margin-bottom:5px;">${esc(t("models.pf.deleteConfirm"))}</div>
               <button class="btn sm danger" data-act="pf-del-ok" data-id="${esc(p.id)}">${esc(t("models.pf.deleteOk"))}</button>
               <button class="btn sm" data-act="pf-del-cancel">${esc(t("common.cancel"))}</button>`
            : `<button class="btn sm" data-act="pf-del" data-id="${esc(p.id)}">${esc(t("models.pf.delete"))}</button>`}
        </td></tr>`).join("")}
      </tbody></table></div>`
    : `<div class="hint-ink">${esc(t("models.pf.empty"))}</div>`;
  const capsLead = `<div class="hint" style="margin-top:8px;">${esc(t("models.caps.lead"))}</div>`;

  const sys = S.profiles && S.profiles.system_profile;
  const sysLine = sys ? `<div class="hint" style="margin-top:8px;">${esc(t("models.pf.system"))}：
      <b>${esc(sys.name || sys.label || sys.preset)}</b> · ${esc(sys.fast_model)} ·
      ${sys.vision_ok ? `<span class="pill ok">${esc(t("models.pf.verified"))}</span>` : `<span class="pill warn">${esc(t("models.pf.unverified"))}</span>`}
      <div class="hint" style="margin-top:4px;">${capsChips(sys.capabilities)}</div>
      <div class="hint">${esc(t("models.pf.systemNote"))}</div></div>` : "";

  if (!f) {
    return `${msg}${list}${capsLead}${testBox}${sysLine}
      <div class="mdl-actions"><button class="btn primary" data-act="pf-new">${icon("plus", { size: 14 })}${esc(t("models.pf.add"))}</button></div>`;
  }

  const ids = parseModels(f.models);
  const pfPending = f.preset === "huawei-maas" ? presetPendingHtml(presetById(f.preset) || { id: "huawei-maas" }) : "";
  return `${msg}${pfPending}
    <div class="mdl-grid">
      <label class="field"><span>${esc(t("models.pf.name"))}</span>
        <input id="pfName" type="text" value="${esc(f.name)}" autocomplete="off" spellcheck="false"></label>
      <label class="field"><span>${esc(t("models.form.preset"))}</span>
        <select id="pfPreset">${pfPresetOptions(f.preset)}</select></label>
      <label class="field full"><span>${esc(t("models.form.base"))}</span>
        <input id="pfBase" type="text" value="${esc(f.base_url)}" placeholder="${esc(t("models.form.base.ph"))}" autocomplete="off" spellcheck="false"></label>
      <label class="field full"><span>${esc(t("models.form.key"))}</span>
        <input id="pfKey" type="password" value="${esc(f.api_key)}" placeholder="${esc(t("models.pf.keyPh"))}" autocomplete="new-password">
        <span class="hint">${esc(t("models.form.key.note"))}</span></label>
      <div class="hint full" id="pfAutoStatus" style="margin-top:2px;"></div>
      <label class="field full"><span>${esc(t("models.form.models"))}</span>
        <textarea id="pfModels" rows="4" spellcheck="false">${esc(f.models)}</textarea>
        <span class="hint">${esc(t("models.auto.lead"))}</span></label>
      <label class="field"><span>${esc(t("models.form.fast"))}</span>
        <input id="pfFast" type="text" value="${esc(f.fast)}" list="pfModelsList" autocomplete="off">
        <datalist id="pfModelsList">${ids.map((id) => `<option value="${esc(id)}">`).join("")}</datalist></label>
      <label class="field"><span>${esc(t("models.form.strong"))}</span>
        <input id="pfStrong" type="text" value="${esc(f.strong)}" list="pfModelsList" autocomplete="off"></label>
    </div>
    <div class="mdl-actions">
      <button class="btn primary" data-act="pf-save" ${busy ? "disabled" : ""}>${esc(busy ? t("models.pf.saving") : t("models.pf.save"))}</button>
      <button class="btn sm" data-act="pf-cancel">${esc(t("models.pf.cancel"))}</button>
      <span class="spacer"></span>
      <span class="hint">${esc(t("models.pf.testFee"))}</span>
    </div>
    ${testBox}`;
}

function profilesCard() {
  const body = S.errs.profiles
    ? notice(`${esc(t("models.load.config"))}：${errHtml(S.errs.profiles)}`, "bad")
    : pfFormBody();
  return card(esc(t("models.pf.title")), `<div class="hint-ink">${esc(t("models.pf.lead"))}</div>${body}`);
}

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

/** 凭证单元格：能解密才显示掩码；密钥文件换过/丢了就没有可信的掩码可言（不可读） */
function credCell(hint, src) {
  if (vaultUnreadable()) {
    return `${pill(esc(t("models.vault.readableNo")), "red")}
      <span class="hint" style="margin-left:6px;">${esc(vaultReason())}</span>`;
  }
  if (hint) return `<span class="mono">${esc(hint)}</span>`;
  // 宿主凭证（source=local）后端刻意不回显任何字符（连后 4 位也不给：普通成员也会读这个接口），
  // 所以这里不能写"未配置"——那会把"有凭证但不回显"说成"没有凭证"。
  return src === "local" ? `<span class="hint-ink">${esc(t("models.eff.keyLocal"))}</span>` : faint();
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
    [esc(t("models.eff.key")), credCell(eff.api_key_hint, src)],
    [esc(t("models.eff.models")), chips || faint()],
    [esc(t("models.eff.fast")), eff.fast_model ? `<span class="tag-mono">${esc(eff.fast_model)}</span>` : faint()],
    [esc(t("models.eff.strong")), eff.strong_model ? `<span class="tag-mono">${esc(eff.strong_model)}</span>` : faint()],
    visionRow,
  ]) : "";
  return card(esc(t("models.src.title")), `
    <div class="mdl-src ${esc(src)}">
      <div class="row row-gap wrap">
        ${displayName(eff && eff.label, eff && eff.preset) ? `<span class="section-title">${esc(displayName(eff.label, eff.preset))}</span>` : ""}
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
    [esc(t("models.eff.key")), credCell(sys.api_key_hint, "system")],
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

/** vault 块的读取口径集中在这里：页面只消费后端字段，不在前端推导保全结论 */
const vaultOf = () => (S.config && S.config.vault) || null;
/** 已存密钥当前是否可解密（vault.readable=false = 密钥文件换过/丢了，掩码也不可信） */
const vaultUnreadable = () => { const v = vaultOf(); return !!v && v.readable === false; };

/** 不可解密的原因取后端 `readable_reason` 枚举（key_file_missing / key_file_changed），
    页面不推断原因：未知代码原样显示，没有代码就明说"未给出原因"。 */
function vaultReason() {
  const v = vaultOf();
  const code = (v && v.readable_reason) || "";
  if (code === "key_file_missing") return t("models.vault.readableReason.keyMissing");
  if (code === "key_file_changed") return t("models.vault.readableReason.keyChanged");
  return code ? t("models.vault.readableReason.other", { code }) : t("models.vault.readableNoWhy");
}
/** 不可解密时的下一步（短句，给单元格；完整版给表单里的 warn） */
const vaultNext = () => t("models.vault.readableNext");
/** 表单里的醒目告警：原因 + 下一步都由字段/字典给出，不写死"可能" */
const vaultWarn = () => t("models.vault.unreadable", { reason: vaultReason(), next: vaultNext() });

/** 自有配置卡右上角：加密保全徽章 + 保存于/保存者（与"已保存（已停用）"并列） */
function formVaultBadges() {
  const u = (S.config && S.config.user) || null;
  const v = vaultOf();
  const unreadable = vaultUnreadable();
  const off = !!(u && u.enabled === false);
  const own = u
    ? dotPill(esc(t(unreadable ? "models.form.hasUserRead" : off ? "models.form.hasUserOff" : "models.form.hasUser")),
      unreadable ? "bad" : off ? "warn" : "ok")
    : dotPill(esc(t("models.form.noUser")), "grey");
  // 徽章只在真的有自有配置时给出：没有配置就没有"保存于/保存者"可谈
  const badge = u ? pill(esc(t("models.vault.badge")), unreadable ? "amber" : "green") : "";
  // 保存者 = 最后保存者（管理员代改时是管理员、命令行写入时是"命令行"）；属主 = 这份配置归谁。
  // 两者相同就只写一行，避免"同一句话看两遍"（单用户自配是最常见的情形）。
  const sameActor = !v || !v.owner || !v.saved_by || v.owner === v.saved_by;
  const meta = u && v && (v.saved_at || v.saved_by)
    ? `<div class="hint" style="margin-top:5px;">${esc(t("models.vault.savedAt"))}
        <span class="mono">${esc(v.saved_at || "—")}</span>
        · ${esc(t("models.vault.savedBy"))} <span class="mono">${esc(v.saved_by || "—")}</span></div>
      ${sameActor ? "" : `<div class="hint" style="margin-top:3px;">${esc(t("models.vault.owner"))}
        <span class="mono">${esc(v.owner)}</span></div>`}` : "";
  return `<div style="text-align:right;flex-shrink:0;max-width:420px;">
    <div class="row" style="gap:6px;justify-content:flex-end;flex-wrap:wrap;">${badge}${own}</div>${meta}</div>`;
}

/* ---------- ③ 自有配置表单 ---------- */
function formCard() {
  return card(esc(t(singleMode() ? "models.single.title" : "models.form.title")),
    `${S.errs.presets ? `<div style="margin-bottom:12px;">${notice(`${esc(t("models.load.presets"))}：${errHtml(S.errs.presets)}`, "bad")}</div>` : ""}
     ${formBody()}`, { right: singleMode() ? pill(esc(t("models.single.shared")), "blue") : formVaultBadges() });
}

/** 没有预设（或平台关掉 allow_user_config）时表单只读：缺预设就填不出合法的 base_url。
    单配置模式例外：管理员仍可编辑那套共享配置（写系统档案），普通用户不渲染表单。 */
const formAllowed = () => !S.errs.presets && (singleMode() ? isAdmin() : (S.presets || {}).allow_user_config !== false);

const fastOptsHtml = (ids) => ids
  .map((id) => `<option value="${esc(id)}" ${id === S.form.fast ? "selected" : ""}>${esc(id)}</option>`).join("")
  || `<option value="">${esc(t("models.form.noModels"))}</option>`;

const strongOptsHtml = (ids) =>
  `<option value="" ${!S.form.strong ? "selected" : ""}>${esc(t("models.form.strongSame"))}</option>`
  + ids.map((id) => `<option value="${esc(id)}" ${id === S.form.strong ? "selected" : ""}>${esc(id)}</option>`).join("");

/** 只重画两个模型下拉：模型列表 blur 时若整页重画，会把浏览器正在按下的按钮换掉，
    于是"改完列表后的第一次点击"会被吞掉（实测踩到）。 */
function paintModelSelects() {
  const ids = formModelIds();
  const allow = formAllowed();
  for (const [id, html] of [["mfFast", fastOptsHtml(ids)], ["mfStrong", strongOptsHtml(ids)]]) {
    const el = document.getElementById(id);
    if (!el) continue;
    el.innerHTML = html;
    el.disabled = !allow || !ids.length;
  }
}

/* ---------- 芯片选择器（自动获取结果 → 可搜索勾选；手动文本框同等可用） ---------- */
/** 只画芯片按钮列表（搜索输入框不在其中，避免输入时重绘抢焦点） */
function chipListHtml() {
  const q = (S.chipQ || "").trim().toLowerCase();
  const ids = availIds();
  const shown = q ? ids.filter((id) => id.toLowerCase().includes(q)) : ids;
  const sel = parseModels(S.form.models);
  if (!shown.length) return `<span class="hint">${esc(t("models.chips.noMatch"))}</span>`;
  return shown.map((id) => {
    const on = sel.includes(id);
    return `<button type="button" class="btn sm tag-mono${on ? " primary" : ""}" data-act="chip-toggle"
      data-id="${esc(id)}" aria-pressed="${on}">${on ? "✓ " : ""}${esc(id)}</button>`;
  }).join(" ");
}
/** 整块芯片选择器：标题 + 搜索框 + 芯片列表；无探测结果时返回空（手动文本框默认展开） */
function chipsBlockHtml() {
  if (!availIds().length) return "";
  return `<div class="hint" style="margin-bottom:6px;">${esc(t("models.chips.title"))}</div>
    <input id="chipQ" type="text" value="${esc(S.chipQ || "")}" placeholder="${esc(t("models.chips.search"))}"
      autocomplete="off" spellcheck="false" style="margin-bottom:8px;">
    <div id="mfChipList" class="mdl-chips">${chipListHtml()}</div>`;
}
/** 自动获取成功后局部重绘芯片块（不整页 draw，避免抢走正在输入 URL/Key 的焦点） */
function paintChips() {
  const el = document.getElementById("mfChips");
  if (el) el.innerHTML = chipsBlockHtml();
}
/** 搜索时只重绘芯片列表，保留搜索框焦点 */
function paintChipList() {
  const el = document.getElementById("mfChipList");
  if (el) el.innerHTML = chipListHtml();
}

function formBody() {
  const p = S.presets || {};
  const allowed = formAllowed();
  const dis = allowed ? "" : "disabled";
  const busy = !!(S.test && S.test.pending) || !!(S.doctor && S.doctor.pending) || !!S.saving
    || !!(S.enable && S.enable.pending);
  const presets = p.presets || [];
  const cur = S.form.preset;
  const unknown = cur && !presets.some((x) => x.id === cur);
  const opts = [
    unknown ? `<option value="${esc(cur)}" selected>${esc(cur)}</option>` : "",
    ...presets.map((x) => `<option value="${esc(x.id)}" ${x.id === cur ? "selected" : ""}>${esc(presetLabel(x))}</option>`),
  ].join("");
  const ids = formModelIds();
  const fastOpts = fastOptsHtml(ids);
  const strongOpts = strongOptsHtml(ids);
  const hasChips = availIds().length > 0;
  // 快/强两个下拉：单配置模式折叠进「高级」（已自动建议，普通管理员不需要理解快/强）
  const tierFields = `
      <label class="field" for="mfFast"><span data-i18n="models.form.fast">${esc(t("models.form.fast"))}</span>
        <select id="mfFast" ${dis} ${ids.length ? "" : "disabled"}>${fastOpts}</select></label>
      <label class="field" for="mfStrong"><span data-i18n="models.form.strong">${esc(t("models.form.strong"))}</span>
        <select id="mfStrong" ${dis} ${ids.length ? "" : "disabled"}>${strongOpts}</select></label>`;
  const tiersHtml = singleMode()
    ? `<details class="field full" id="mfTiers"><summary class="hint" style="cursor:pointer;">${esc(t("models.single.tiers"))}</summary>
        <div class="mdl-grid" style="margin-top:6px;">${tierFields}</div></details>`
    : tierFields;
  // 已存密钥提示：编辑档案时取该档案的掩码，否则取旧自有配置的掩码（留空 = 沿用）；
  // 单配置模式下唯一实体是系统默认档案。
  const editPf = S.editId ? (singleMode()
      ? (singleProfile() && singleProfile().id === S.editId ? singleProfile() : null)
      : (((S.profiles && S.profiles.profiles) || []).find((x) => x.id === S.editId) || null)) : null;
  const stored = singleMode() ? singleProfile() : ((S.config && S.config.user) || null);
  const storedHint = (editPf && editPf.api_key_hint) || (stored && stored.api_key_hint) || "";
  const unreadable = vaultUnreadable();
  const keyPh = unreadable ? t("models.form.key.phUnreadable")
    : storedHint ? t("models.form.key.phSaved", { hint: storedHint })
      : t("models.form.key.phNew");
  const storedKeyChip = storedHint && !unreadable
    ? `<div style="margin-top:5px;"><span class="tag-mono">${esc(t("models.key.stored", { hint: storedHint }))}</span></div>` : "";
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
    <div class="hint-ink">${esc(t(singleMode() ? "models.single.lead" : "models.form.lead"))}</div>
    ${allowed ? "" : `<div style="margin-top:10px;">${notice(esc(t("models.form.off")), "warn")}</div>`}
    ${unreadable ? `<div style="margin-top:10px;">${notice(esc(vaultWarn()), "warn")}</div>` : ""}
    ${S.msg && S.msg.inline ? `<div style="margin-top:10px;">${notice(S.msg.html, S.msg.tone)}</div>` : ""}
    ${cur === "huawei-maas" ? presetPendingHtml(presetById(cur) || { id: "huawei-maas" }) : ""}
    <div class="mdl-grid">
      <label class="field" for="mfPreset"><span data-i18n="models.form.preset">${esc(t("models.form.preset"))}</span>
        <select id="mfPreset" ${dis}>${opts}</select></label>
      <label class="field" for="mfBase"><span data-i18n="models.form.base">${esc(t("models.form.base"))}</span>
        <input id="mfBase" type="text" value="${esc(S.form.base_url)}" placeholder="${esc(t("models.form.base.ph"))}"
          autocomplete="off" spellcheck="false" ${dis}></label>
      <label class="field full" for="mfKey"><span data-i18n="models.form.key">${esc(t("models.form.key"))}</span>
        <input id="mfKey" type="password" value="${esc(S.form.api_key)}" placeholder="${esc(keyPh)}"
          autocomplete="new-password" spellcheck="false" ${dis}>
        ${storedKeyChip}
        <span class="hint">${esc(t("models.form.key.note"))}</span></label>
      <div class="hint full" id="mfAutoStatus" style="margin-top:2px;"></div>
      <div class="field full"><span data-i18n="models.form.models">${esc(t("models.form.models"))}</span>
        <div id="mfChips">${chipsBlockHtml()}</div>
        <details id="mfManual" ${hasChips ? "" : "open"} style="margin-top:6px;">
          <summary class="hint" style="cursor:pointer;">${esc(t("models.chips.manual"))}</summary>
          <textarea id="mfModels" rows="4" placeholder="${esc(t("models.form.models.ph"))}" spellcheck="false" ${dis}
            style="margin-top:6px;">${esc(S.form.models)}</textarea>
        </details>
        <span class="hint">${esc(t("models.auto.lead"))}</span></div>
      ${tiersHtml}
    </div>
    <div class="hint" style="margin-top:8px;">${esc(t("models.form.kindNote", { kind }))}</div>
    <div class="mdl-actions">
      ${singleMode() ? "" : `<button class="btn sm" data-act="test-fast" ${dis || busy ? "disabled" : ""}>
        ${icon("sparkle", { size: 14 })}${esc(t("models.test.btn"))}</button>
      <button class="btn sm" data-act="test-strong" ${dis || busy ? "disabled" : ""}>${esc(t("models.test.btnStrong"))}</button>`}
      <button class="btn sm" data-act="doctor" ${dis || busy ? "disabled" : ""}>
        ${icon("sparkle", { size: 14 })}${esc(t("models.doctor.btn"))}</button>
      <button class="btn sm" data-act="pull" ${dis || busy ? "disabled" : ""}>
        ${icon("list", { size: 14 })}${esc(t("models.avail.btn"))}</button>
      <span class="spacer"></span>
      <button class="btn primary" data-act="save-enable" ${dis || busy ? "disabled" : ""}>
        ${esc(S.enable && S.enable.pending ? t("models.enable.pending") : t("models.saveEnable"))}</button>
    </div>
    <div class="mdl-fee">${icon("alert", { size: 13 })}<span>${esc(t("models.test.fee"))}</span></div>
    ${enableRes()}
    ${testRes()}
    ${doctorRes()}
    ${availRes()}
    ${singleMode() ? "" : `<div class="mdl-actions">
      <button class="btn sm" data-act="clear-open" ${dis || busy ? "disabled" : ""}>
        ${icon("trash", { size: 14 })}${esc(t("models.form.clear"))}</button>
    </div>`}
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
    ${msg ? `<div style="margin-top:6px;">${notice(esc(msg), "bad")}</div>` : ""}
    ${d.root_cause_zh || d.root_cause_en ? `<div style="margin-top:6px;">${notice(esc(LANG === "zh" ? d.root_cause_zh : d.root_cause_en), "bad")}</div>` : ""}
    ${d.remedy_zh || d.remedy_en ? `<div class="hint" style="margin-top:6px;">${esc(t("models.doctor.remedy"))}：${esc(LANG === "zh" ? d.remedy_zh : d.remedy_en)}</div>` : ""}</div>`;
}

/** 一键连接诊断：DNS→安全闸→网关凭证/可达→模型清单，逐步判定+处置（056 诊断根因化） */
async function doDoctor() {
  S.msg = null;
  S.doctor = { pending: true };
  draw();
  const payload = {};
  if (S.form.preset) payload.preset = S.form.preset;
  if (S.form.base_url.trim()) payload.base_url = S.form.base_url.trim();
  if (S.form.api_key) payload.api_key = S.form.api_key;
  const ms = [S.form.fast, S.form.strong].filter(Boolean);
  if (ms.length) payload.models = ms;
  try {
    S.doctor = { data: (await req("/api/model/doctor", { method: "POST", body: payload, timeout: 60000 })) || {} };
  } catch (e) {
    S.doctor = { err: e };
  }
  draw();
}

function doctorRes() {
  const r = S.doctor;
  if (!r) return "";
  if (r.pending) return `<div class="mdl-res"><div class="h">${esc(t("models.doctor.running"))}</div></div>`;
  if (r.err) {
    return `<div class="mdl-res bad"><div class="h">${esc(t("models.doctor.title"))}</div>
      <div style="margin-top:6px;">${errHtml(r.err)}</div></div>`;
  }
  const d = r.data || {};
  const rows = (d.steps || []).map((s) => {
    const label = t("models.doctor." + s.id) || s.id;
    const text = LANG === "zh" ? s.zh : s.en;
    const remedy = LANG === "zh" ? s.remedy_zh : s.remedy_en;
    return `<div style="margin-top:6px;">
      <span class="tag-mono">${esc(label)}</span> <span class="tag-mono">${esc(s.status)}</span>
      <div class="${s.status === "fail" ? "hint-ink" : "hint"}" style="margin-top:2px;">${esc(text || "")}</div>
      ${remedy && s.status !== "ok" ? `<div class="hint" style="margin-top:2px;">${esc(t("models.doctor.remedy"))}：${esc(remedy)}</div>` : ""}
    </div>`;
  }).join("");
  return `<div class="mdl-res ${d.ok ? "ok" : "bad"}">
    <div class="h">${esc(d.ok ? t("models.doctor.ok") : t("models.doctor.bad"))} · ${esc(t("models.doctor.title"))}</div>
    ${rows}</div>`;
}

/** 保存并启用的状态芯片：pending / verified / vision_missing / failed 四态如实呈现。
    验证失败不撤销保存（凭证与列表已落库）；缺视觉给出"聊天可手动选、全流程需视觉"的处置。 */
function enableRes() {
  const r = S.enable;
  if (!r) return "";
  if (r.pending) return `<div class="mdl-res"><div class="h">${esc(t("models.enable.pending"))}</div></div>`;
  const retest = S.editId
    ? `<div class="mdl-actions plain" style="margin-top:6px;"><button class="btn sm" data-act="enable-retest">${esc(t("models.enable.retest"))}</button></div>` : "";
  if (r.state === "verified") {
    return `<div class="mdl-res ok"><div class="h">${esc(t("models.enable.verified"))}</div></div>`;
  }
  if (r.state === "vision_missing") {
    return `<div class="mdl-res"><div class="h">${esc(t("models.enable.visionMissing"))}</div>
      <div class="hint" style="margin-top:6px;">${esc(t("models.enable.visionMissingNote"))}</div>${retest}</div>`;
  }
  if (r.state === "failed") {
    const e = r.err || {};
    return `<div class="mdl-res bad"><div class="h">${esc(t("models.enable.failed"))}</div>
      <div style="margin-top:6px;">${failMsg(r.err).html}</div>
      ${e.root_cause_zh || e.root_cause_en ? `<div style="margin-top:6px;">${notice(esc(LANG === "zh" ? e.root_cause_zh : e.root_cause_en), "bad")}</div>` : ""}
      ${e.remedy_zh || e.remedy_en ? `<div class="hint" style="margin-top:6px;">${esc(t("models.doctor.remedy"))}：${esc(LANG === "zh" ? e.remedy_zh : e.remedy_en)}</div>` : ""}
      <div class="hint" style="margin-top:6px;">${esc(t("models.enable.failedHint"))}</div>${retest}</div>`;
  }
  return "";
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

/* ---------- ④ 密钥如何保存（说明 + 可核对的保全事实 + 历史版本） ---------- */
function vaultCard() {
  const v = vaultOf();
  const unreadable = vaultUnreadable();
  const items = [["models.vault.enc1.t", "models.vault.enc1.d"], ["models.vault.enc2.t", "models.vault.enc2.d"],
    ["models.vault.enc3.t", "models.vault.enc3.d"], ["models.vault.enc4.t", "models.vault.enc4.d"]]
    .map(([tk, dk]) => `<div style="border:1px solid var(--line);border-radius:var(--r-md);padding:10px 12px;background:var(--surface-3);">
      <div class="strong" style="font-size:12.5px;">${esc(t(tk))}</div>
      <div class="hint-ink" style="margin-top:5px;">${t(dk)}</div></div>`).join("");
  // 说明文字按原样输出：字典字符串由本文件作者维护，可带 <b> / <span class="mono"> 这类标记
  // （与 settings/packs 等页的 notice(t(...)) 同一口径）；标题仍走 esc()。
  const facts = v ? kv([
    [esc(t("models.vault.encrypted")), v.encrypted
      ? pill(esc(t("models.vault.encryptedYes")), "green") : pill(esc(t("models.vault.encryptedNo")), "red")],
    [esc(t("models.vault.scheme")), v.scheme ? `<span class="tag-mono">${esc(v.scheme)}</span>` : faint()],
    [esc(t("models.vault.scope")), v.scope === "per-user"
      ? `<span class="hint-ink">${esc(t("models.vault.scopePerUser"))}</span>` : escOr(v.scope, esc(t("models.eff.notSet")))],
    [esc(t("models.vault.readable")), unreadable
      ? `${pill(esc(t("models.vault.readableNo")), "red")}
         <span class="hint" style="margin-left:6px;">${esc(vaultReason())} ${esc(vaultNext())}</span>`
      : pill(esc(t("models.vault.readableYes")), "green")],
  ]) : "";
  const fp = v ? `<div style="margin-top:12px;">${fpLine(v)}</div>` : "";
  return card(esc(t("models.vault.title")), `
    <div class="hint-ink">${esc(t("models.vault.lead"))}</div>
    <div style="display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px;margin-top:12px;">${items}</div>
    ${v ? "" : `<div style="margin-top:12px;">${notice(esc(t("models.vault.noVault")), "dashed")}</div>`}
    ${v ? `<div class="hint" style="margin-top:14px;">${esc(t("models.vault.facts"))}</div>
      <div style="margin-top:8px;">${facts}</div>${fp}${historyTable(v)}` : ""}`,
  { right: v ? pill(esc(t("models.vault.badgeInstance")), unreadable ? "amber" : "green")
    : pill(esc(t("models.vault.notReported")), "grey") });
}

/** 指纹 + 密钥文件：一行给全，并说明"它可以用来核对备份"。
    密钥文件是**首次加密时才生成**的（SecretBox._load_or_create_key），所以"还没有自有配置"
    时指纹为空属于正常初始化状态——那时给中性说明，不报"异常"（避免在健康实例上虚报故障）。 */
function fpLine(v) {
  const fp = v.key_fingerprint
    ? `<span class="mono">${esc(v.key_fingerprint)}</span>`
    : `<span class="faint">—</span>`;
  const kf = v.key_file ? `<span class="mono">${esc(v.key_file)}</span>` : `<span class="faint">—</span>`;
  const hasConfig = !!(S.config && S.config.user);
  const missing = v.key_fingerprint ? ""
    : `<div style="margin-top:6px;">${notice(esc(t(hasConfig ? "models.vault.fpMissing" : "models.vault.fpPending")),
        hasConfig ? "warn" : "dashed")}</div>`;
  return `<div class="cfg-notes">
    <div class="hint-ink">${esc(t("models.vault.fingerprint"))} ${fp}
      · ${esc(t("models.vault.keyFile"))} ${kf}</div>
    <div class="hint" style="margin-top:5px;">${esc(t("models.vault.fpNote"))}</div>
    ${missing}
  </div>`;
}

/** 恢复的二次确认（与「清除自有配置」「吊销 Key」同一套 inline 确认）：
    恢复是覆盖当前凭证的动作，必须让用户看清"换成哪一版、能不能切回"。 */
function restoreConfirm(hist) {
  if (!S.restoreConfirm) return "";
  const h = hist.find((x) => x.id === S.restoreConfirm);
  if (!h) return "";
  const nm = displayName(h.label, h.preset) || t("models.vault.history.unlabeled");
  return `<div class="cfg-confirm">
    <div class="h">${esc(t("models.vault.history.confirmH"))}</div>
    <div class="b">${esc(t("models.vault.history.confirmB"))}</div>
    <div class="hint" style="margin-top:6px;">${esc(nm)} · <span class="mono">${escOr(h.saved_at, "—")}</span></div>
    <div class="acts">
      <button class="btn sm primary" data-act="restore-ok" ${S.restoring ? "disabled" : ""}>
        ${esc(S.restoring ? t("models.vault.history.restoring") : t("common.confirm"))}</button>
      <button class="btn sm" data-act="restore-cancel">${esc(t("common.cancel"))}</button>
    </div>
  </div>`;
}

/** 历史版本表：只展示元数据（后端连密文都不给接口层），恢复入口按 restore_supported 决定是否画 */
function historyTable(v) {
  const hist = Array.isArray(v.history) ? v.history : [];
  if (!hist.length) return "";
  const rows = hist.map((h) => {
    // 当前那一版给底色：恢复后该条仍在历史里（后端不删用户数据），标出来才不会让人以为没生效
    return `<tr style="${h.is_current ? "background:var(--info-bg)" : ""}">
      <td><span class="mono">${escOr(h.saved_at, "—")}</span></td>
      <td>${displayName(h.label, h.preset) ? esc(displayName(h.label, h.preset)) : `<span class="faint">${esc(t("models.vault.history.unlabeled"))}</span>`}</td>
      <td><span class="tag-mono">${escOr(h.fast_model, "—")}</span></td>
      <td><span class="tag-mono">${escOr(h.strong_model, "—")}</span></td>
      <td>${h.has_key ? pill(esc(t("models.vault.history.hasKey")), "green")
        : pill(esc(t("models.vault.history.hasKeyNo")), "grey")}</td>
      <td>${h.is_current === true ? pill(esc(t("models.vault.history.current")), "blue") : `<span class="faint">—</span>`}</td>
      <td class="r">${v.restore_supported === false ? ""
        : `<button class="btn sm" data-act="restore" data-id="${esc(h.id)}"
            ${S.restoring ? "disabled" : ""}>${esc(t("models.vault.history.restore"))}</button>`}</td>
    </tr>`;
  }).join("");
  return `<div style="margin-top:16px;">
    ${restoreConfirm(hist)}
    <div class="section-title">${esc(t("models.vault.history.title", { n: hist.length }))}</div>
    <div class="hint" style="margin-top:6px;">${esc(t("models.vault.history.lead"))}</div>
    <div class="cfg-tblwrap" style="margin-top:10px;"><table class="tbl">
      <thead><tr>
        <th data-i18n="models.vault.history.col.at">${esc(t("models.vault.history.col.at"))}</th>
        <th data-i18n="models.vault.history.col.label">${esc(t("models.vault.history.col.label"))}</th>
        <th data-i18n="models.vault.history.col.fast">${esc(t("models.vault.history.col.fast"))}</th>
        <th data-i18n="models.vault.history.col.strong">${esc(t("models.vault.history.col.strong"))}</th>
        <th data-i18n="models.vault.history.col.hasKey">${esc(t("models.vault.history.col.hasKey"))}</th>
        <th data-i18n="models.vault.history.col.current">${esc(t("models.vault.history.col.current"))}</th>
        <th class="r"></th>
      </tr></thead>
      <tbody>${rows}</tbody>
    </table></div>
    ${v.restore_supported === false ? `<div style="margin-top:10px;">${notice(esc(t("models.vault.history.noRestore")), "dashed")}</div>` : ""}
  </div>`;
}

/* ---------- 整体渲染 ---------- */
function deploymentCard() {
  const profile = S.deployment?.profile;
  if (!profile) return "";
  const required = (profile.capabilities?.requires_central_for || []);
  return card(esc(t("models.deploy.title")), `
    <div class="row wrap" style="gap:14px;">
      <span class="hint">${esc(t("models.deploy.kind"))}：<b class="mono">${esc(profile.kind || "—")}</b></span>
      <span class="hint">${esc(t("models.deploy.residency"))}：${esc(profile.data_residency || "—")}</span>
      <span class="hint">${esc(t("models.deploy.offline"))}：${esc(profile.offline ? t("models.deploy.yes") : t("models.deploy.no"))}</span>
      <span class="hint">${esc(t("models.deploy.sync"))}：<span class="mono">${esc(profile.sync_policy || "—")}</span></span>
    </div>
    ${required.length ? `<div class="hint" style="margin-top:8px;">${esc(t("models.deploy.central"))}：<span class="mono">${esc(required.join(", "))}</span></div>` : ""}
    <div class="hint" style="margin-top:8px;">${esc((profile.limits || {})[LANG] || (profile.limits || {}).zh || "")}</div>`);
}

/** 单配置模式 · 普通用户：不渲染表单，只说清「谁在配、当前生效什么」 */
function singleUserNotice() {
  const src = (S.config && S.config.source) || "none";
  return notice(esc(t(src === "none" ? "models.single.userEmpty" : "models.single.userNotice")),
    src === "none" ? "warn" : "");
}

function draw() {
  const g = gate();
  const modeKey = Store.mode === "api" ? "models.mode.api" : Store.mode === "dev" ? "models.mode.dev" : "models.mode.demo";
  const modeTone = Store.mode === "api" ? "ok" : Store.mode === "dev" ? "blue" : "dashed";
  S.main.innerHTML = `
    ${pageHead(esc(t("models.title")), esc(t("models.sub")),
      `<div class="row row-gap">${dotPill(esc(t(modeKey)), modeTone)}
        <button class="btn sm" data-act="reload">${icon("refresh", { size: 14 })}${esc(t("common.refresh"))}</button></div>`)}
    ${S.msg && !S.msg.inline ? notice(S.msg.html, S.msg.tone) : ""}
    ${deploymentCard()}
    ${g.ok ? sectionHead("models.secA", singleMode() ? "models.single.secLead" : "models.secA.lead") : ""}
    ${g.ok
      ? (singleMode()
        ? `<div class="stack cfg-stack">${isAdmin() ? formCard() : singleUserNotice()}${effectiveCard()}</div>`
        : `<div class="stack cfg-stack">${profilesCard()}${effectiveCard()}${systemCard()}${formCard()}${vaultCard()}</div>`)
      : card(esc(t("models.secA")), gateBody("A"))}
    ${g.ok ? sectionHead("models.secB", "models.secB.lead") : ""}
    ${g.ok ? keysCard() : card(esc(t("models.secB")), gateBody("B"))}`;
}

/* ---------- 动作 ---------- */
async function refreshConfig() {
  try { S.config = await getModelConfig() || {}; } catch (e) { S.msg = failMsg(e); }
}

/* ---------- 多模型档案动作 ---------- */
async function refreshProfiles() {
  try { S.profiles = await listModelProfiles() || {}; } catch (e) { S.pfMsg = failMsg(e); }
}

function pfNew() {
  S.pf = pfEmptyForm();
  S.pfMsg = null;
  S.pfTest = null;
  S.pfAuto = null;
  draw();
}

function pfEdit(id) {
  const p = ((S.profiles && S.profiles.profiles) || []).find((x) => x.id === id);
  if (!p) return;
  S.pf = {
    id: p.id, name: p.name || p.label || p.preset, preset: p.preset || "custom",
    base_url: p.base_url || "", api_key: "", models: (p.models || []).join("\n"),
    fast: p.fast_model || "", strong: p.strong_model || "",
  };
  S.pfMsg = null;
  S.pfTest = null;
  S.pfAuto = null;
  draw();
  // 编辑已有档案：用已存密钥（profile_id）自动刷新模型列表，无需重填 Key
  if (p.api_key_hint) scheduleAutoFetch("pf");
}

function pfApplyPreset(id) {
  const pr = presetById(id);
  if (!S.pf || !pr) return;
  S.pf.preset = id;
  S.pf.base_url = pr.base_url || "";
  const ids = (pr.models || []).map(modelId).filter(Boolean);
  if (ids.length) S.pf.models = ids.join("\n");
  S.pf.fast = tierId(pr, "fast") || ids[0] || "";
  S.pf.strong = tierId(pr, "strong") || ids[0] || "";
  S.pf.api_key = "";
  draw();
}

async function doPfSave() {
  const f = S.pf;
  if (!f) return;
  const ids = parseModels(f.models);
  if (!f.base_url.trim()) {
    S.pfMsg = { tone: "bad", html: esc(t("models.form.base.req")) }; return draw();
  }
  if (!f.fast || !ids.includes(f.fast)) {
    S.pfMsg = { tone: "bad", html: esc(t("models.form.fast.pick")) }; return draw();
  }
  if (!f.id && !f.api_key.trim()) {
    S.pfMsg = { tone: "bad", html: esc(t("models.form.needKey")) }; return draw();
  }
  const payload = {
    name: f.name.trim(), preset: f.preset, base_url: f.base_url.trim(),
    models: ids, fast_model: f.fast, strong_model: f.strong || f.fast,
  };
  if (f.api_key.trim()) payload.api_key = f.api_key.trim();
  S.pfBusy = true; S.pfMsg = null; draw();
  try {
    const r = f.id ? await updateModelProfile(f.id, payload) : await createModelProfile(payload);
    await refreshProfiles();
    await refreshConfig();
    S.pf = null;
    S.pfBusy = false;
    S.pfMsg = { tone: "ok", html: esc((r && r.notice) || t("models.pf.needTest")) };
    draw();
  } catch (e) {
    S.pfBusy = false;
    S.pfMsg = failMsg(e);
    draw();
  }
}

async function doPfTest(id) {
  if (!id) return;
  S.pfTest = { id, pending: true };
  S.pfMsg = null;
  draw();
  try {
    const r = await testModelProfile(id);
    S.pfTest = { id, data: r };
    await refreshProfiles();
    await refreshConfig();
  } catch (e) {
    S.pfTest = { id, err: e };
    S.pfMsg = failMsg(e);
  }
  draw();
}

async function doPfActivate(id) {
  S.pfMsg = null;
  try {
    await activateModelProfile(id);
    await refreshProfiles();
    await refreshConfig();
    S.pfMsg = { tone: "ok", html: esc(t("models.pf.default")) };
  } catch (e) {
    S.pfMsg = failMsg(e);
  }
  draw();
}

async function doPfDelete(id) {
  S.pfDelete = null;
  S.pfMsg = null;
  try {
    await deleteModelProfile(id);
    await refreshProfiles();
    await refreshConfig();
    if (S.pf && S.pf.id === id) S.pf = null;
    S.pfMsg = { tone: "ok", html: esc(t("models.pf.delete")) };
  } catch (e) {
    S.pfMsg = failMsg(e);
  }
  draw();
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
  // 不可解密时掩码也不能算"已存密钥可用"：留空保存等于留着一条解不开的凭证，必须要求重填
  const hasStored = !!(stored && stored.api_key_hint) && !vaultUnreadable();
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

/** 主保存按钮：保存并启用（档案路径）。save → test（真实带图）→ 通过则 activate；
    验证失败不撤销保存（凭证与列表已落库）；缺视觉/失败内联给处置。
    旧 doSave（PUT /api/model/config）不影响聊天/分析，是死路，主按钮不再走它。 */
/** 三态分类（056 一键化）：vision_ok→verified；全缺视觉→vision_missing；其余→failed 带根因。
    认证/网络失败不是"缺视觉"——混为一谈会把用户引向换模型而不是查 Key。 */
function classifyTest(tr) {
  if (tr && tr.profile && tr.profile.vision_ok) return { state: "verified" };
  const ms = (tr && tr.models) || [];
  const codes = ms.map((m) => m && m.error_code).filter(Boolean);
  if (codes.length && codes.every((c) => c === "model_vision_missing")) return { state: "vision_missing" };
  const first = ms.find((m) => m && !m.ok) || {};
  return { state: "failed", err: {
    code: first.error_code || (tr && tr.error_code) || "model_test_failed",
    message: first.error || (tr && tr.error) || "",
    root_cause_zh: first.root_cause_zh, root_cause_en: first.root_cause_en,
    remedy_zh: first.remedy_zh, remedy_en: first.remedy_en } };
}

async function doSaveEnable() {
  const ids = parseModels(S.form.models);
  const bad = !S.form.base_url.trim() ? t("models.form.base.req")
    : !ids.length ? t("models.form.models.empty")
    : (!S.form.fast || !ids.includes(S.form.fast)) ? t("models.form.fast.pick")
    : (!S.editId && !S.form.api_key.trim()) ? t("models.form.needKey") : "";
  if (bad) { S.msg = { tone: "bad", html: esc(bad), inline: true }; return draw(); }
  const editPf = S.editId ? (singleMode()
      ? (singleProfile() && singleProfile().id === S.editId ? singleProfile() : null)
      : (((S.profiles && S.profiles.profiles) || []).find((x) => x.id === S.editId) || null)) : null;
  const pr = presetById(S.form.preset);
  let host = S.form.base_url.trim();
  try { host = new URL(host).hostname || host; } catch { /* 非合法 URL 时用原文兜底 */ }
  const payload = {
    name: (editPf && editPf.name) || (pr ? presetLabel(pr) : "") || host,
    preset: S.form.preset, base_url: S.form.base_url.trim(),
    models: ids, fast_model: S.form.fast, strong_model: S.form.strong || S.form.fast,
  };
  // 一套共享配置：主保存写系统档案（scope=system，仅管理员可达），全员 resolve 到它。
  if (singleMode()) payload.scope = "system";
  if (S.form.api_key.trim()) payload.api_key = S.form.api_key.trim();
  S.enable = { pending: true }; S.msg = null; draw();
  try {
    const r = S.editId ? await updateModelProfile(S.editId, payload) : await createModelProfile(payload);
    const id = r.profile.id;
    S.editId = EDIT_ID = id;
    try {
      const tr = await testModelProfile(id);
      const st = classifyTest(tr);
      if (st.state === "verified") {
        try { await activateModelProfile(id); S.enable = { state: "verified" }; }
        catch (e3) { S.enable = { state: "failed", err: e3 }; }
      } else S.enable = st;
    } catch (e2) {
      // test 自身抛错（网络等）进 failed；保存已落库，不撤销
      S.enable = { state: "failed", err: e2 };
    }
    await refreshProfiles();
    await refreshConfig();
  } catch (e) {
    S.enable = { state: "failed", err: e };   // 保存本身失败
  } finally {
    draw();
  }
}

/** 重测：对当前编辑档案再跑 testModelProfile，判定与保存并启用一致（通过则 activate） */
async function doEnableRetest() {
  if (!S.editId) return;
  S.enable = { pending: true }; S.msg = null; draw();
  try {
    const tr = await testModelProfile(S.editId);
    const st = classifyTest(tr);
    if (st.state === "verified") {
      try { await activateModelProfile(S.editId); S.enable = { state: "verified" }; }
      catch (e3) { S.enable = { state: "failed", err: e3 }; }
    } else S.enable = st;
  } catch (e) {
    S.enable = { state: "failed", err: e };
  }
  await refreshProfiles();
  await refreshConfig();
  draw();
}

/** 芯片勾选：把该 id 切换进/出模型列表（追加到末尾 / 移除，保持顺序） */
function toggleChip(id) {
  if (!id) return;
  const have = parseModels(S.form.models);
  S.form.models = (have.includes(id) ? have.filter((x) => x !== id) : [...have, id]).join("\n");
  normalizeForm();
  paintModelSelects();
  draw();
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

/* ---------- 自动获取模型（输入 URL+Key 即拉取，无需手工配置模型） ----------
   纪律：只更新模型相关控件与状态行，不整页 draw()——用户正在输入，重绘会抢焦点。
   拉取失败/不支持如实提示（supported=false 是能力边界），不假装成功。 */
function autoTiers(ids, presetId) {
  const pr = presetById(presetId);
  const pf = tierId(pr, "fast");
  const ps = tierId(pr, "strong");
  const flash = ids.find((id) => /flash|lite|turbo|mini/i.test(id));
  const pro = ids.find((id) => /pro|max|plus/i.test(id));
  return {
    fast: (pf && ids.includes(pf) && pf) || flash || ids[0] || "",
    strong: (ps && ids.includes(ps) && ps) || pro || ids[0] || "",
  };
}

function paintAuto(kind) {
  const a = kind === "pf" ? S.pfAuto : S.formAuto;
  const el = document.getElementById(kind === "pf" ? "pfAutoStatus" : "mfAutoStatus");
  if (!el) return;
  if (!a) { el.textContent = ""; return; }
  if (a.pending) { el.textContent = t("models.auto.fetching"); el.style.color = ""; return; }
  if (a.ok) { el.textContent = t("models.auto.ok", { n: a.n }); el.style.color = "var(--ok-ink,#3E8E37)"; return; }
  if (a.unsupported) { el.textContent = t("models.auto.unsupported"); el.style.color = ""; return; }
  el.textContent = t("models.auto.failed", { note: a.note || "" });
  el.style.color = "var(--danger)";
}

function scheduleAutoFetch(kind) {
  if (S.autoTimer) clearTimeout(S.autoTimer);
  S.autoTimer = setTimeout(() => autoFetchModels(kind), 600);
}

async function autoFetchModels(kind) {
  const f = kind === "pf" ? S.pf : S.form;
  if (!f) return;
  const base = (f.base_url || "").trim();
  if (!base) return;
  const key = (f.api_key || "").trim();
  const stored = kind === "pf"
    ? !!(((S.profiles && S.profiles.profiles) || []).find((p) => p.id === f.id) || {}).api_key_hint
    : singleMode()
      ? !!(singleProfile() || {}).api_key_hint
      : !!((S.config && S.config.user) || {}).api_key_hint && !vaultUnreadable();
  if (!key && !stored) {
    if (kind === "pf") S.pfAuto = { unsupported: false, note: "" };
    // 无密钥：不请求，只提示（编辑已有档案时服务端可用已存密钥，走 profile_id）
    if (!(kind === "pf" && f.id)) {
      const el = document.getElementById(kind === "pf" ? "pfAutoStatus" : "mfAutoStatus");
      if (el) { el.textContent = t("models.auto.needKey"); el.style.color = ""; }
      return;
    }
  }
  const q = { base_url: base };
  if (key) q.api_key = key;
  if (kind === "pf" && f.id) q.profile_id = f.id;
  // 单配置模式：编辑共享配置时留空 Key = 沿用系统档案已存密钥（服务端按 profile_id 取，管理员鉴权）
  if (kind === "form" && singleMode() && S.editId) q.profile_id = S.editId;
  if (kind === "pf") S.pfAuto = { pending: true }; else S.formAuto = { pending: true };
  paintAuto(kind);
  let d = null;
  try {
    d = await listAvailableModels(q);
  } catch (e) {
    d = { ok: false, note: (e && e.message) || String(e) };
  }
  // 表单可能已被用户取消/切换：只在同一表单仍在时回填
  const cur = kind === "pf" ? S.pf : S.form;
  if (!cur || (cur.base_url || "").trim() !== base) { paintAuto(kind); return; }
  const ids = ((d && d.models) || []).map(modelId).filter(Boolean);
  if (d && d.ok && ids.length) {
    // 056 一键化设计：自动获取不覆盖用户已选（lead 拍板 2026-11-25）——
    // 模型列表仅空时播种；快/强保留仍在新清单内的已选值，否则才用启发式默认。
    if (!parseModels(cur.models).length) cur.models = ids.join("\n");
    const tiers = autoTiers(ids, cur.preset);
    cur.fast = (cur.fast && ids.includes(cur.fast)) ? cur.fast : tiers.fast;
    cur.strong = (cur.strong && ids.includes(cur.strong)) ? cur.strong : tiers.strong;
    if (kind === "pf") {
      S.pfAuto = { ok: true, n: ids.length };
      const ta = document.getElementById("pfModels");
      if (ta) ta.value = cur.models;
      const fastEl = document.getElementById("pfFast");
      const strongEl = document.getElementById("pfStrong");
      if (fastEl) fastEl.value = cur.fast;
      if (strongEl) strongEl.value = cur.strong;
      const dl = document.getElementById("pfModelsList");
      if (dl) dl.innerHTML = ids.map((id) => `<option value="${esc(id)}">`).join("");
    } else {
      S.formAuto = { ok: true, n: ids.length };
      S.avail = { data: d };   // 芯片选择器与快/强下拉 union 读 S.avail（原 form 分支只写 S.formAuto，未落 S.avail）
      const md = document.getElementById("mfManual");
      if (md) md.open = false; // 自动获取成功 → 收起手动录入（需要时仍可展开，同等可用）
      if (!S.form.fast && d.suggested_fast) S.form.fast = d.suggested_fast;         // 建议仅在空时填，绝不覆盖已选值
      if (!S.form.strong && d.suggested_strong) S.form.strong = d.suggested_strong; // 同上
      normalizeForm();
      DRAFT = { ...S.form };
      const ta = document.getElementById("mfModels");
      if (ta) ta.value = cur.models;
      paintModelSelects();
      paintChips();            // 局部重绘芯片块（不整页 draw，避免抢走正在输入 URL/Key 的焦点）
    }
  } else if (d && d.supported === false) {
    if (kind === "pf") S.pfAuto = { unsupported: true }; else S.formAuto = { unsupported: true };
  } else {
    const note = (d && (d.note || d.error_code)) || "";
    if (kind === "pf") S.pfAuto = { failed: true, note }; else S.formAuto = { failed: true, note };
  }
  paintAuto(kind);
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

/** 恢复历史版本：密文原样回写，平台不解密、不回显（契约 §7.6）。
    恢复成功后必须重新取数并重新播种表单——被覆盖的当前版本会另存为历史，界面得跟上。 */
async function doRestore(id) {
  if (!id) return;
  S.msg = null; S.restoring = id; draw();
  try {
    const r = await restoreModelConfig(id);
    await refreshConfig();
    DRAFT = null; seedForm();                 // 恢复后的配置以服务端为准重新播种
    S.msg = { tone: "ok", html: esc(t("models.vault.history.restored", { at: (r && r.restored_from) || "—" })) };
  } catch (e) {
    S.msg = failMsg(e);
  } finally {
    S.restoring = null; S.restoreConfirm = null; draw();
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
    profiles: null, pf: null, pfBusy: false, pfMsg: null, pfTest: null, pfDelete: null,
    pfAuto: null, formAuto: null, autoTimer: null,
    keyLabel: "", form: DRAFT ? { ...DRAFT } : { preset: "", base_url: "", api_key: "", models: "", fast: "", strong: "", kind: "openai" },
    test: null, avail: null, clearConfirm: false, revokeConfirm: null, restoreConfirm: null, restoring: null,
    editId: EDIT_ID, chipQ: "", enable: null,
    saving: false, issuePending: false, revokePending: false, copyMsg: "",
    deployment: null,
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
  getDeploymentProfile().then((d) => { S.deployment = d; draw(); }).catch(() => {});
  seedForm();
  draw();
}

function onInput(ev) {
  const id = ev.target && ev.target.id;
  // 芯片搜索：只重绘芯片列表、保留搜索框焦点（整页 draw 会换掉输入框、打断连续输入）；不写 DRAFT
  if (id === "chipQ") { S.chipQ = ev.target.value; paintChipList(); return; }
  if (S.pf) {
    if (id === "pfName") S.pf.name = ev.target.value;
    else if (id === "pfBase") { S.pf.base_url = ev.target.value; scheduleAutoFetch("pf"); }
    else if (id === "pfKey") { S.pf.api_key = ev.target.value; scheduleAutoFetch("pf"); }
    else if (id === "pfModels") S.pf.models = ev.target.value;
    else if (id === "pfFast") S.pf.fast = ev.target.value;
    else if (id === "pfStrong") S.pf.strong = ev.target.value;
    else if (id === "mkLabel") S.keyLabel = ev.target.value;
    return;
  }
  if (id === "mfBase") { S.form.base_url = ev.target.value; scheduleAutoFetch("form"); }
  else if (id === "mfKey") { S.form.api_key = ev.target.value; scheduleAutoFetch("form"); }
  else if (id === "mfModels") S.form.models = ev.target.value;
  else if (id === "mkLabel") S.keyLabel = ev.target.value;
  else return;
  DRAFT = { ...S.form };
}

function onChange(ev) {
  const id = ev.target && ev.target.id;
  if (id === "pfPreset") { pfApplyPreset(ev.target.value); scheduleAutoFetch("pf"); return; }
  if (id === "mfPreset") { applyPreset(ev.target.value); scheduleAutoFetch("form"); return; }
  else if (id === "mfModels") { normalizeForm(); paintModelSelects(); }   // blur 后刷新快/强下拉，且不重建按钮
  else if (id === "mfFast") { S.form.fast = ev.target.value; DRAFT = { ...S.form }; }
  else if (id === "mfStrong") { S.form.strong = ev.target.value; DRAFT = { ...S.form }; }
}

async function onClick(ev) {
  const btn = ev.target.closest("[data-act]");
  if (!btn || !S.main.contains(btn)) return;
  const act = btn.getAttribute("data-act");
  if (act === "reload") return view(S.ctx);   // 重挂本视图：重新探测 + 重取三块数据
  if (act === "pf-new") return pfNew();
  if (act === "pf-edit") return pfEdit(btn.getAttribute("data-id"));
  if (act === "pf-cancel") { S.pf = null; S.pfMsg = null; return draw(); }
  if (act === "pf-save") return doPfSave();
  if (act === "pf-test") return doPfTest(btn.getAttribute("data-id"));
  if (act === "pf-default") return doPfActivate(btn.getAttribute("data-id"));
  if (act === "pf-del") { S.pfDelete = btn.getAttribute("data-id"); return draw(); }
  if (act === "pf-del-cancel") { S.pfDelete = null; return draw(); }
  if (act === "pf-del-ok") return doPfDelete(btn.getAttribute("data-id"));
  if (act === "save") return doSave();
  if (act === "save-enable") return doSaveEnable();
  if (act === "chip-toggle") return toggleChip(btn.getAttribute("data-id"));
  if (act === "enable-retest") return doEnableRetest();
  if (act === "clear-open") { S.clearConfirm = true; return draw(); }
  if (act === "clear-cancel") { S.clearConfirm = false; return draw(); }
  if (act === "clear-ok") return doClear();
  if (act === "test-fast") return doTest("fast");
  if (act === "test-strong") return doTest("strong");
  if (act === "doctor") return doDoctor();
  if (act === "pull") return doPull();
  if (act === "append") return doAppend();
  if (act === "issue") return doIssue();
  if (act === "copy") return doCopy();
  if (act === "dismiss") { REVEAL = null; S.copyMsg = ""; return draw(); }
  if (act === "revoke") { S.revokeConfirm = btn.getAttribute("data-id"); return draw(); }
  if (act === "revoke-cancel") { S.revokeConfirm = null; return draw(); }
  if (act === "revoke-ok") return doRevoke(S.revokeConfirm);
  if (act === "restore") { S.restoreConfirm = btn.getAttribute("data-id"); return draw(); }
  if (act === "restore-cancel") { S.restoreConfirm = null; return draw(); }
  if (act === "restore-ok") return doRestore(S.restoreConfirm);
}
