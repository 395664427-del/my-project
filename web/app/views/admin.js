/* ============================================================================
   系统管理（仅 platform_admin）
   契约真值：specs/003-platform-backend/contracts/api.md §7.4（管理员端点）、
   §7.5（凭证纪律）、§8（接线：视图只用 api.js，不自己 fetch）。

   三条纪律（决定本文件的写法，不是风格问题）：
     1. 权限只认服务端自报的 `Store.session.capabilities.admin`：为假就渲染一块明确的
        说明（含当前账号与角色），**不隐藏、不伪造数据**。界面不渲染 ≠ 放开权限——
        服务端仍逐个 /api/admin/* 接口校验角色；反过来界面也不把"藏按钮"当权限控制。
     2. 模式不满足（`Store.mode !== "api"`）就说"本地预览模式不可用"：dev（web/server.py）
        与 demo（静态样例）都没有 /api/admin/*，此时**一个数据视窗都不画**（摆样例数字等于骗人）。
     3. 密钥只回掩码（§7.5）：本页没有任何"查看密钥"路径；导入/保存成功后拿到的仍只是掩码，
        所以文案里反复写明"留空=沿用""只回掩码"，避免管理员误以为读不回来是自己的操作问题。
   ========================================================================== */
import { t, registerDict, LANG } from "../i18n.js?v=20261028a";
import { icon, pill, card, notice, empty, kv, pageHead, esc } from "../ui.js";
import { mount } from "../shell.js?v=20261028a";
import {
  Store, canWrite, ApiError,
  adminGetModel, adminSaveModel, adminImportLocal, adminTestModel, adminBackupVault,
  adminListUsers, adminCreateUser, adminUpdateUser,
  listModelProfiles, testModelProfile, activateModelProfile,
  adminListGuestTokens, adminCreateGuestToken, adminRevokeGuestToken,
  adminListInvites, adminIssueInvite, adminRevokeInvite,
  adminListTenants, adminUpdateTenant,
  adminAudit, adminGetSettings, adminSaveSettings,
} from "../api.js?v=20261124h";

registerDict({
  zh: {
    "admin.title": "系统管理",
    "admin.sub": "平台管理员：系统模型、用户、租户、审计与系统设置",
    "admin.boundary": "本页所有写操作直连 <span class=\"mono\">/api/admin/*</span>（服务端按 <span class=\"mono\">platform_admin</span> 校验角色）。界面不做本地伪造：读不到就说读不到，失败就把服务端已本地化的 message 原样展示（含 request_id）。",

    // 模式门（dev / demo）
    "admin.mode.title": "本地预览模式不可用",
    "admin.mode.body": "系统管理页对接的是 003 平台后端的 <span class=\"mono\">/api/admin/*</span>（按 <span class=\"mono\">platform_admin</span> 角色校验）。当前页面没有连上平台后端，因此这里<b>不渲染任何数据视窗</b>——不摆样例数字、不做假开关。",
    "admin.mode.howto": "启动方式：<span class=\"mono\">python -m panoptes.platform serve</span>。本机数据面 <span class=\"mono\">web/server.py</span> 是只读预览，没有 /api/admin/*。",
    "admin.mode.current": "当前模式",
    "admin.mode.api": "api（平台后端）",
    "admin.mode.dev": "dev（本地数据面 web/server.py，只读预览）",
    "admin.mode.demo": "demo（静态样例，未连任何服务）",
    "admin.mode.origin": "数据面地址",
    "admin.mode.notes": "数据面自报说明（原文，未翻译）",
    "admin.reprobe": "重新探测数据面",

    // 权限门
    "admin.gate.needTitle": "需要平台管理员权限",
    "admin.gate.needBody": "本页是平台运营面（系统模型 / 用户 / 租户 / 审计 / 系统设置），只对 <span class=\"mono\">platform_admin</span> 开放。服务端对每个 <span class=\"mono\">/api/admin/*</span> 接口独立校验角色——界面不渲染不等于权限放开；反之，界面也不把「隐藏按钮」当权限控制。",
    "admin.gate.account": "当前账号",
    "admin.gate.role": "当前角色",
    "admin.gate.tenant": "当前租户",
    "admin.gate.anon": "未登录",
    "admin.gate.roles": "角色口径（契约 §1）：platform_admin（跨租户运维）/ tenant_admin（租户管理员）/ member（成员）。",
    "admin.gate.askAdmin": "需要管理权限请联系平台管理员。",
    "admin.gate.login": "当前未登录（或会话已过期）：请先在登录页登录平台管理员账号，再回到本页。",
    "admin.gate.cap": "登录态能力位（服务端自报）",

    // 通用
    "admin.reload": "重新加载",
    "admin.err": "操作失败：{v}",
    "admin.errMeta": "错误码 {code} · HTTP {status} · request_id {rid}",
    "admin.rid": "request_id：{v}",
    "admin.saved": "已保存。",
    "admin.noChange": "没有改动，未提交。",
    "admin.on": "开",
    "admin.off": "关",
    "admin.yes": "是",
    "admin.no": "否",
    "admin.actions": "操作",
    "admin.src.user": "用户自有配置",
    "admin.src.system": "系统默认",
    "admin.src.local": "本机 CLI 网关",
    "admin.src.none": "未配置",
    "admin.enabled.on": "启用",
    "admin.enabled.off": "停用",
    "admin.lang.zh": "中文",
    "admin.lang.en": "English",
    "admin.role.platform_admin": "平台管理员",
    "admin.role.tenant_admin": "租户管理员",
    "admin.role.member": "成员",
    "admin.listFail": "列表加载失败：{v}",

    // 页内二级标签
    "admin.tab.model": "系统模型",
    "admin.tab.users": "用户",
    "admin.tab.guests": "游客令牌",
    "admin.tab.invites": "邀请",
    "admin.tab.tenants": "租户",
    "admin.tab.audit": "审计",
    "admin.tab.settings": "系统设置",

    // 游客令牌
    "admin.guest.title": "游客一次性令牌",
    "admin.guest.lead": "每枚令牌只能成功登录一次，可设 1–168 小时有效期；兑换后自动创建独立游客工作区，其他用户（含管理员）看不到其内容。",
    "admin.guest.label": "标签",
    "admin.guest.labelPh": "例如：客户演示",
    "admin.guest.ttl": "有效期",
    "admin.guest.hours": "{n} 小时",
    "admin.guest.issue": "签发令牌",
    "admin.guest.issued": "已签发：完整令牌与登录链接只显示这一次，请立即发给访客。",
    "admin.guest.copy": "复制登录链接",
    "admin.guest.copied": "已复制",
    "admin.guest.list": "已签发令牌",
    "admin.guest.empty": "还没有签发过游客令牌。",
    "admin.guest.col.label": "标签",
    "admin.guest.col.user": "游客账号",
    "admin.guest.col.created": "签发时间",
    "admin.guest.col.expires": "有效期至",
    "admin.guest.col.status": "状态",
    "admin.guest.status.active": "可用",
    "admin.guest.status.used": "已使用",
    "admin.guest.status.expired": "已过期",
    "admin.guest.status.revoked": "已吊销",
    "admin.guest.revoke": "吊销",
    "admin.guest.revokeConfirm": "确认吊销这枚未使用的令牌？",
    "admin.guest.issuedOk": "令牌已签发。",

    // 邀请凭证（056 US4 / FR-023）
    "admin.invite.title": "邀请凭证",
    "admin.invite.lead": "每枚邀请只能成功兑换一次：兑换者按凭证上的角色加入目标租户（在注册页「邀请码」一栏填入）。可设 1–168 小时有效期；服务端只存哈希，完整令牌仅签发时展示一次。",
    "admin.invite.tenant": "目标租户",
    "admin.invite.tenantPh": "租户 ID（留空 = 管理员自己的租户）",
    "admin.invite.tenantHint": "留空 = 落到管理员自己的租户。邀请只能授予 member / tenant_admin，不可授予 platform_admin。",
    "admin.invite.role": "兑换后角色",
    "admin.invite.label": "标签",
    "admin.invite.labelPh": "例如：客户演示",
    "admin.invite.ttl": "有效期",
    "admin.invite.hours": "{n} 小时",
    "admin.invite.issue": "签发邀请",
    "admin.invite.issued": "已签发：完整令牌只显示这一次，请立即发给受邀人。",
    "admin.invite.copy": "复制令牌",
    "admin.invite.copied": "已复制",
    "admin.invite.list": "已签发邀请",
    "admin.invite.empty": "还没有签发过邀请。",
    "admin.invite.col.label": "标签",
    "admin.invite.col.tenant": "租户",
    "admin.invite.col.role": "角色",
    "admin.invite.col.created": "签发时间",
    "admin.invite.col.expires": "有效期至",
    "admin.invite.col.status": "状态",
    "admin.invite.col.user": "兑换账号",
    "admin.invite.status.active": "可用",
    "admin.invite.status.used": "已使用",
    "admin.invite.status.expired": "已过期",
    "admin.invite.status.revoked": "已吊销",
    "admin.invite.revoke": "吊销",
    "admin.invite.revokeConfirm": "确认吊销这枚未使用的邀请？",
    "admin.invite.issuedOk": "邀请已签发。",
    "admin.invite.count": "{n} 枚邀请",
    "admin.invite.serverNote": "服务端说明（原文，未翻译）",
    "admin.invite.createdBy": "签发人",

    // A. 系统模型配置
    "admin.model.profilesTitle": "系统模型档案与多模态验证",
    "admin.model.profilesLead": "系统默认也必须先通过带图测试，否则普通用户提交全流程分析会被拒绝（422 model_not_verified）。",
    "admin.model.profilesEmpty": "还没有系统档案：用下方表单保存一次系统默认后，这里会出现可测试的档案。",
    "admin.model.profileTest": "测试",
    "admin.model.profileActivate": "设为系统默认",
    "admin.model.profileDefault": "系统默认",
    "admin.model.profileVerified": "已验证",
    "admin.model.profileUnverified": "未验证",
    "admin.model.currentTitle": "当前系统默认（只回掩码）",
    "admin.model.currentEmpty": "尚未配置系统默认模型。此时普通用户只能用自有配置或本机 CLI 网关；三者都没有时 <span class=\"mono\">mode=analyze</span> 的任务会被拒（422 model_not_configured，契约 §7.2）。",
    "admin.model.kv.preset": "服务商预设",
    "admin.model.kv.label": "显示名",
    "admin.model.kv.kind": "协议（kind）",
    "admin.model.kv.baseUrl": "Base URL",
    "admin.model.kv.apiKey": "API Key（掩码）",
    "admin.model.kv.models": "模型清单",
    "admin.model.kv.fast": "快模型（fast）",
    "admin.model.kv.strong": "强模型（strong）",
    "admin.model.masked": "密钥只以掩码形式回显（<span class=\"mono\">••••</span> + 后 4 位）：页面拿不到明文，也不提供「查看密钥」。",
    "admin.model.allowUser": "允许用户自配模型",
    "admin.model.allowSystem": "允许用户改用系统默认模型",
    "admin.model.allowNote": "这两位的写入口在「系统设置」分区（同一份 /api/admin/settings）。",
    "admin.model.localTitle": "本机 Kimi Code CLI 网关",
    "admin.model.local.available": "可用",
    "admin.model.local.unavailable": "不可用",
    "admin.model.local.base": "网关地址",
    "admin.model.local.source": "来源",
    "admin.model.local.note": "服务端说明（原文，未翻译）",
    "admin.model.local.why": "作为兜底来源（<span class=\"mono\">source=local</span>）仅当服务端设了 <span class=\"mono\">VIDEO ARTS_ALLOW_LOCAL_GATEWAY=1</span> 时生效（契约 §7.2 第 3 优先级）。",
    "admin.model.importBtn": "读取本机 Kimi Code CLI 配置",
    "admin.model.importDesc": "经引擎的<b>凭证单点</b>（<span class=\"mono\">llm/credentials.py</span>）读取本机 CLI 网关配置，并<b>加密入库</b>：一次性搬进系统默认，之后跑任务不再依赖本机 CLI。读取过程不回显明文，也不进日志。",
    "admin.model.importOk": "已读取并加密入库；下面是刷新后的系统默认（仍只回掩码）。",
    "admin.model.importCustom": "未知网关：已按自定义（custom）建档，快/强模型名为空。请在上方表单填写模型名，或到「模型与接入」拉取可用模型并带图测试——平台不猜厂商模型名。",
    "admin.model.importing": "读取中…",
    "admin.model.formTitle": "写入系统默认",
    "admin.model.f.preset": "服务商预设",
    "admin.model.preset.fromServer": "预设来自服务端（<span class=\"mono\">GET /api/admin/model → presets</span>，与 §7.1 同一份数据）：只作默认值，任何字段都可覆盖。",
    "admin.model.preset.static": "服务端没有回带 <span class=\"mono\">presets</span>，本页暂时回落到契约 §7.1 内置预设 id 的静态快照；服务端一给出清单就会自动改用它（预设改动不需要改前端）。",
    "admin.model.preset.kind": "预设协议",
    "admin.model.preset.base": "预设默认 Base URL",
    "admin.model.preset.customBase": "留空 = 由你填（OpenAI 兼容）",
    "admin.model.preset.needsKey": "需要 API Key",
    "admin.model.preset.noKey": "不需要",
    "admin.model.preset.models": "预设模型清单",
    "admin.model.preset.notes": "预设说明（服务端，按语言）",
    "admin.model.insecure": "安全提示：平台仍在用<b>默认管理员口令</b>（未设 <span class=\"mono\">VIDEO ARTS_ADMIN_PASSWORD</span>）。默认口令是公开可知的——请尽快改掉；改掉后这条提示会自动消失。",
    "admin.model.f.baseUrl": "Base URL（可留空）",
    "admin.model.f.baseUrlPh": "留空 = 沿用预设默认",
    "admin.model.f.apiKey": "API Key（可留空）",
    "admin.model.f.apiKeyPh": "留空 = 沿用已存值",
    "admin.model.f.models": "模型清单（逗号分隔，可留空）",
    "admin.model.f.modelsPh": "deepseek-v4.1-flash, glm-5.3-flash",
    "admin.model.f.fast": "快模型（fast_model，必填）",
    "admin.model.f.strong": "强模型（strong_model，必填）",
    "admin.model.f.needFast": "快模型是契约必填字段（fast_model）。",
    "admin.model.f.needStrong": "强模型是契约必填字段（strong_model）。",
    "admin.model.saveBtn": "保存系统默认",
    "admin.model.saveOk": "已写入系统默认；上方摘要已刷新（密钥仍只回掩码）。",
    "admin.model.testBtn": "测试连通性",
    "admin.model.testWarn": "会真实发起一次极小调用（有微不足道的费用）——不是干跑，也不是本地校验。",
    "admin.model.testWho": "测试对象：上面表单里的 <b>快模型</b> 与该表单凭证；表单未填时用当前系统默认。",
    "admin.model.testAdhoc": "这个按钮只做单模型连通性诊断，<b>不改变档案的验证状态</b>；要让系统默认可用于全流程分析，请用上方档案表的「测试」（快/强各一次带图调用）。",
    "admin.model.testNeedModel": "请先在表单里填快模型（或先保存系统默认），再测试连通性。",
    "admin.model.testOk": "连通正常：<b>{model}</b> · {ms} ms · 回复：{reply}",
    "admin.model.testFail": "连通失败：{v}",
    "admin.model.testing": "测试中…",
    "admin.model.credTitle": "凭证纪律（契约 §7.5）",
    "admin.model.cred.1": "自配 API Key 要跨重启保留，因此<b>加密入库</b>：Fernet 加密，密钥文件 <span class=\"mono\">var/secret.key</span>（权限 0600，.gitignore 覆盖）。",
    "admin.model.cred.2": "这类密钥<b>永不</b>出现在任何响应 / 日志 / 产物里；读接口只回掩码（•••• + 后 4 位）。",
    "admin.model.cred.3": "错误信息经 <span class=\"mono\">redact()</span> 脱敏后再返回。",
    "admin.model.cred.4": "平台网关凭证只经环境变量注入（<span class=\"mono\">VIDEO ARTS_GATEWAY_BASE_URL / VIDEO ARTS_GATEWAY_API_KEY</span>），不落库、不进镜像、不进日志。",
    "admin.model.cred.5": "任务执行时凭证以环境变量传给引擎子进程，子进程结束即消失。",

    // 凭证保全（§7.6）
    "admin.vault.title": "凭证保全（加密保存 · 不丢 · 说得清）",
    "admin.vault.pill": "逐用户加密",
    "admin.vault.missing": "服务端未上报凭证保全状态（<span class=\"mono\">vault</span> 字段缺失）：这里不显示任何猜测值。老的平台后端需要升级。",
    "admin.vault.encrypted": "加密落库",
    "admin.vault.encryptedYes": "是（每个用户的 Key 各自加密保存）",
    "admin.vault.encryptedNo": "否",
    "admin.vault.scheme": "加密方案",
    "admin.vault.keyFp": "加密密钥指纹",
    "admin.vault.keyFile": "密钥文件",
    "admin.vault.scope": "作用域",
    "admin.vault.scopeHint": "逐用户：每个用户自己的 Key 单独加密保存；一个人改配置不影响别人。",
    "admin.vault.history": "历史版本数",
    "admin.vault.historyCap": "（每作用域上限 {n}）",
    "admin.vault.backups": "备份数",
    "admin.vault.fpMissing": "（密钥文件尚未生成）",
    "admin.vault.fpHint": "换过密钥文件时指纹会变——用它核对备份里的密钥是不是现在用的这一把。",
    "admin.vault.limits": "保护边界（不夸大）：加密保存防的是「数据库或备份被单独拿走就能直接用密钥」；它<b>不</b>防「能读到本机密钥文件的人」——平台必须能解密才能去调模型。",
    "admin.vault.noteLabel": "备份备注（可选）",
    "admin.vault.noteDefault": "管理员手动备份",
    "admin.vault.notePh": "例如：升级前、换密钥前",
    "admin.vault.backupBtn": "立即备份",
    "admin.vault.backingUp": "备份中…",
    "admin.vault.backupDesc": "做的是 <span class=\"mono\">platform.db</span> 与 <span class=\"mono\">secret.key</span> 的<b>成对</b>一致性快照：库用 SQLite 在线备份 API 取（不信文件拷贝），密钥文件按 0600 写出。",
    "admin.vault.backupOk": "已生成备份 <b>{name}</b>（文件：{files}）。",
    "admin.vault.backupNoKey": "注意：这份备份不含 secret.key —— 只还原它会让已存密钥全部无法解密。",
    "admin.vault.listTitle": "备份清单（{n}）",
    "admin.vault.noPrune": "平台不自动删除旧备份（删备份不可逆，交给你决定）",
    "admin.vault.empty": "还没有备份，建议先做一次（库与加密密钥必须成对）。",
    "admin.vault.col.name": "名称",
    "admin.vault.col.at": "时间",
    "admin.vault.col.size": "大小",
    "admin.vault.col.files": "文件",
    "admin.vault.col.fp": "密钥指纹",
    "admin.vault.col.key": "含密钥",
    "admin.vault.col.owner": "用户",
    "admin.vault.col.scope": "作用域",
    "admin.vault.col.label": "标签",
    "admin.vault.keyYes": "含密钥",
    "admin.vault.keyNo": "不含密钥",
    "admin.vault.keyNoWarn": "这份备份不含加密密钥：只还原它会让已存密钥全部无法解密",
    "admin.vault.fpDiffers": "与当前密钥指纹不同：这份备份里是另一把密钥",
    "admin.vault.unreadable": "这些用户的已存 API Key <b>已无法解密</b>（加密密钥文件被换过或丢失）。丢失无法挽回，他们需要在「模型与接入」重新填写；平台不会假装正常。",
    "admin.vault.unreadableKeep": "平台不会替他们清掉旧值：旧密文仍然留在库里（我们不删除用户数据），只是解不开。",
    "admin.vault.ownerSystem": "（系统默认配置）",
    "admin.vault.unreadableWho": "读不出来的配置 {n} 条：{v}",
    "admin.vault.restore": "恢复提醒：还原时 <span class=\"mono\">platform.db</span> 与 <span class=\"mono\">secret.key</span> 必须<b>成对</b>；只还原库等于所有已存密钥作废。",
    "admin.preset.huoshan": "火山方舟（火山云）",
    "admin.preset.kimi-code": "Kimi Code CLI 托管后端",
    "admin.preset.deepseek": "DeepSeek（官方）",
    "admin.preset.zhipu": "智谱（BigModel）",
    "admin.preset.dashscope": "阿里云百炼（DashScope）",
    "admin.preset.custom": "自定义 OpenAI 兼容",

    // B. 用户管理
    "admin.users.title": "用户管理",
    "admin.users.newTitle": "新建用户",
    "admin.users.f.username": "用户名（3–32 位：A–Z a–z 0–9 _ . -）",
    "admin.users.f.password": "初始密码",
    "admin.users.f.displayName": "显示名（可留空）",
    "admin.users.f.role": "角色",
    "admin.users.f.tenant": "租户 ID（可留空）",
    "admin.users.tenantHint": "留空 = 落到<b>管理员自己的租户</b>（服务端已定案：不会凭空造出租户，也不会跨租户）。创建后请以列表里的 tenant_name 为准。",
    "admin.users.createBtn": "创建用户",
    "admin.users.createOk": "已创建用户 {name}。",
    "admin.users.needUser": "请填用户名。",
    "admin.users.needPass": "请填初始密码。",
    "admin.users.edit": "编辑",
    "admin.users.close": "收起",
    "admin.users.save": "保存更改",
    "admin.users.savedOk": "已保存 {name} 的改动。",
    "admin.users.f.newPassword": "重置密码（留空 = 不改）",
    "admin.users.self": "当前登录账号",
    "admin.users.rolesNote": "角色口径：platform_admin（跨租户运维）/ tenant_admin（租户管理员）/ member（成员）。",
    "admin.users.editHint": "只有改动过的字段会被提交（显示名清空即提交空值；密码留空则不动）。",
    "admin.users.f.storageQuota": "存储配额（字节，0 = 不限）",
    "admin.users.f.maxTasks": "并发任务上限（0 = 不限）",
    "admin.users.quotaHint": "存储配额与并发任务上限都是非负整数，0 = 不限；只提交改动过的字段。",
    "admin.users.quotaBad": "存储配额与并发任务上限必须是非负整数（0 = 不限）。",
    "admin.users.empty": "没有任何用户。",
    "admin.users.langLabel": "默认语言",
    "admin.col.username": "用户名",
    "admin.col.displayName": "显示名",
    "admin.col.role": "角色",
    "admin.col.tenant": "租户",
    "admin.col.enabled": "状态",
    "admin.col.lang": "默认语言",
    "admin.col.createdAt": "创建时间",
    "admin.col.modelSource": "模型来源",
    "admin.col.taskCount": "任务数",
    "admin.col.actions": "操作",
    "admin.users.count": "{n} 个账号",

    // C. 租户
    "admin.tenants.title": "租户",
    "admin.tenants.sub": "跨租户运营视图；调用配额 0 = 不限（契约 §4）",
    "admin.tenants.quotaNote": "调用配额 <b>0 = 不限</b>（契约 §4）。配额耗尽时提交返回 429 <span class=\"mono\">quota_exceeded</span>，且<b>不产生任何模型调用</b>。",
    "admin.tenants.save": "保存",
    "admin.tenants.savedOk": "已保存租户「{name}」的改动。",
    "admin.tenants.empty": "没有任何租户。",
    "admin.tenants.quotaLabel": "调用配额（0 = 不限）",
    "admin.tenants.nameLabel": "名称",
    "admin.tenants.langLabel": "默认语言",
    "admin.tenants.editHint": "只有改动过的字段会被提交。调用配额必须是非负整数（<b>0 = 不限</b>）；负数会被服务端拒（400），所以这里先做本地校验。默认语言取自列表载荷（服务端现在回带 <span class=\"mono\">default_lang</span>），显示的是真值。",
    "admin.tenants.quotaBad": "调用配额必须是非负整数（0 = 不限）：负数会被服务端拒（400）。",
    "admin.col.name": "名称",
    "admin.col.userCount": "用户数",
    "admin.col.quota": "调用配额（0 = 不限）",
    "admin.col.used": "已用调用",

    // D. 审计
    "admin.audit.title": "审计日志",
    "admin.audit.sub": "追加式记录；租户不可修改或删除（契约 §7.4）",
    "admin.audit.note": "审计为<b>追加式</b>（append-only）：本页只读，没有编辑与删除入口；服务端同样没有修改 / 删除接口——「租户不可修改或删除」是契约条款，不是界面省略。",
    "admin.audit.filter": "按 action 过滤",
    "admin.audit.limit": "条数",
    "admin.audit.reload": "重新加载",
    "admin.audit.empty": "该条件下没有审计条目。",
    "admin.audit.actionsHint": "action 选项优先用服务端回带的 action 全集（<span class=\"mono\">GET /api/admin/audit → actions</span>）；该字段缺失时才由已加载条目去重推导。引擎侧新增 action 不需要改前端。",
    "admin.audit.serverNote": "服务端说明（原文，未翻译）",
    "admin.audit.count": "共 {n} 条",
    "admin.col.ts": "时间",
    "admin.col.actor": "操作者",
    "admin.col.action": "动作",
    "admin.col.target": "对象",
    "admin.col.result": "结果",
    "admin.col.detail": "详情",
    "admin.col.requestId": "请求 ID",

    // E. 系统设置
    "admin.settings.title": "系统设置",
    "admin.settings.sub": "开关与数值的写入口：/api/admin/settings（PATCH）",
    "admin.set.allowUserConfig": "允许用户自配模型",
    "admin.set.allowUserConfig.d": "关掉后普通用户不能再配自己的模型（/api/model/config 的写入被拒），只能用系统默认或本机网关。",
    "admin.set.allowSystemModels": "允许用户改用系统默认模型",
    "admin.set.allowSystemModels.d": "关掉后用户不能把自己的任务切到系统默认模型（source=system），必须自备凭证。",
    "admin.set.allowLocalGateway": "允许本机 CLI 网关兜底",
    "admin.set.allowLocalGateway.d": "开（且服务端 VIDEO ARTS_ALLOW_LOCAL_GATEWAY=1）时才允许落到 source=local；共享部署建议关闭。",
    "admin.set.defaultLang": "平台默认语言",
    "admin.set.defaultLang.d": "语言协商的最后一档：?lang= → Accept-Language → 用户默认 → 租户默认 → 平台默认。",
    "admin.set.maxUploadMb": "单文件上传上限（MB）",
    "admin.set.maxUploadMb.d": "超过该值的上传被拒（413）；服务端默认 4096（VIDEO ARTS_MAX_UPLOAD_MB）。",
    "admin.set.taskConcurrency": "任务并发数",
    "admin.set.taskConcurrency.d": "同时运行的分析任务上限；超出的任务在队列里等（status=queued），不丢任务。",
    "admin.settings.savedOk": "已保存「{field}」。",
    "admin.settings.saveBtn": "保存",
    "admin.settings.immediate": "开关点一下即生效（立即 PATCH 单字段）；数值项填好后点「保存」。",
    "admin.settings.unitMb": "MB",
    "admin.settings.rangeBad": "请填一个 ≥ 0 的整数。",
    "admin.set.allowHosts": "模型地址白名单",
    "admin.set.allowHosts.d": "逗号分隔主机名（小写，不含协议/路径/端口）。免重启生效，API 与 worker 一致。",
    "admin.set.allowHosts.empty": "留空 = 允许任意公网模型地址（私网/环回仍被拒绝）。这会放宽 SSRF 防护，生产建议填写具体主机名。",
  },
  en: {
    "admin.title": "System administration",
    "admin.sub": "Platform admin: system model, users, tenants, audit and system settings",
    "admin.boundary": "Every write on this page goes straight to <span class=\"mono\">/api/admin/*</span> (the server role-checks <span class=\"mono\">platform_admin</span>). The UI fakes nothing: if a read fails it says so, and a failure shows the server's already-localised message verbatim (with its request_id).",

    "admin.mode.title": "Unavailable in local preview mode",
    "admin.mode.body": "This page drives the 003 platform backend (<span class=\"mono\">/api/admin/*</span>, role-checked as <span class=\"mono\">platform_admin</span>). No platform backend is reachable here, so <b>no data view is rendered</b> — no sample numbers, no fake switches.",
    "admin.mode.howto": "Start it with <span class=\"mono\">python -m panoptes.platform serve</span>. The local data plane <span class=\"mono\">web/server.py</span> is a read-only preview and has no /api/admin/*.",
    "admin.mode.current": "Current mode",
    "admin.mode.api": "api (platform backend)",
    "admin.mode.dev": "dev (local data plane web/server.py, read-only preview)",
    "admin.mode.demo": "demo (static samples, no service attached)",
    "admin.mode.origin": "Data-plane origin",
    "admin.mode.notes": "Data-plane notes (verbatim, untranslated)",
    "admin.reprobe": "Re-probe the data plane",

    "admin.gate.needTitle": "Platform administrator required",
    "admin.gate.needBody": "This is the platform operations surface (system model / users / tenants / audit / system settings) and it is open to <span class=\"mono\">platform_admin</span> only. The server role-checks every <span class=\"mono\">/api/admin/*</span> endpoint on its own — not rendering the UI is not a permission grant, and conversely the UI never treats \"hidden buttons\" as access control.",
    "admin.gate.account": "Current account",
    "admin.gate.role": "Current role",
    "admin.gate.tenant": "Current tenant",
    "admin.gate.anon": "not signed in",
    "admin.gate.roles": "Role model (contract §1): platform_admin (cross-tenant operations) / tenant_admin (tenant administrator) / member.",
    "admin.gate.askAdmin": "Ask a platform administrator if you need management rights.",
    "admin.gate.login": "Not signed in (or the session expired): sign in with a platform-admin account on the login page, then come back here.",
    "admin.gate.cap": "Session capabilities (self-reported by the server)",

    "admin.reload": "Reload",
    "admin.err": "Failed: {v}",
    "admin.errMeta": "code {code} · HTTP {status} · request_id {rid}",
    "admin.rid": "request_id: {v}",
    "admin.saved": "Saved.",
    "admin.noChange": "Nothing changed; nothing submitted.",
    "admin.on": "ON",
    "admin.off": "OFF",
    "admin.yes": "yes",
    "admin.no": "no",
    "admin.actions": "Actions",
    "admin.src.user": "User's own config",
    "admin.src.system": "System default",
    "admin.src.local": "Local CLI gateway",
    "admin.src.none": "Not configured",
    "admin.enabled.on": "Enabled",
    "admin.enabled.off": "Disabled",
    "admin.lang.zh": "中文",
    "admin.lang.en": "English",
    "admin.role.platform_admin": "Platform admin",
    "admin.role.tenant_admin": "Tenant admin",
    "admin.role.member": "Member",
    "admin.listFail": "List request failed: {v}",

    "admin.tab.model": "System model",
    "admin.tab.users": "Users",
    "admin.tab.guests": "Guest tokens",
    "admin.tab.invites": "Invites",
    "admin.tab.tenants": "Tenants",
    "admin.tab.audit": "Audit",
    "admin.tab.settings": "System settings",

    "admin.guest.title": "One-time guest tokens",
    "admin.guest.lead": "Each token can sign in successfully once and is valid for 1–168 hours. Redemption creates an isolated guest workspace; other users (including administrators) cannot see its content.",
    "admin.guest.label": "Label",
    "admin.guest.labelPh": "e.g. customer demo",
    "admin.guest.ttl": "Lifetime",
    "admin.guest.hours": "{n} hours",
    "admin.guest.issue": "Issue token",
    "admin.guest.issued": "Issued: the full token and sign-in link are shown once — send them to the guest now.",
    "admin.guest.copy": "Copy sign-in link",
    "admin.guest.copied": "Copied",
    "admin.guest.list": "Issued tokens",
    "admin.guest.empty": "No guest token has been issued yet.",
    "admin.guest.col.label": "Label",
    "admin.guest.col.user": "Guest account",
    "admin.guest.col.created": "Issued at",
    "admin.guest.col.expires": "Expires at",
    "admin.guest.col.status": "Status",
    "admin.guest.status.active": "Active",
    "admin.guest.status.used": "Used",
    "admin.guest.status.expired": "Expired",
    "admin.guest.status.revoked": "Revoked",
    "admin.guest.revoke": "Revoke",
    "admin.guest.revokeConfirm": "Revoke this unused token?",
    "admin.guest.issuedOk": "Token issued.",

    "admin.invite.title": "Invite credentials",
    "admin.invite.lead": "Each invite can be redeemed successfully once: the redeemer joins the target tenant with the credential's role (entered in the “Invite code” field on the sign-up page). Valid for 1–168 hours; the server stores only a hash and the full token is shown once at issuance.",
    "admin.invite.tenant": "Target tenant",
    "admin.invite.tenantPh": "Tenant ID (empty = the administrator's own tenant)",
    "admin.invite.tenantHint": "Empty = the administrator's own tenant. Invites can only grant member / tenant_admin, never platform_admin.",
    "admin.invite.role": "Role on redemption",
    "admin.invite.label": "Label",
    "admin.invite.labelPh": "e.g. customer demo",
    "admin.invite.ttl": "Lifetime",
    "admin.invite.hours": "{n} hours",
    "admin.invite.issue": "Issue invite",
    "admin.invite.issued": "Issued: the full token is shown once — send it to the invitee now.",
    "admin.invite.copy": "Copy token",
    "admin.invite.copied": "Copied",
    "admin.invite.list": "Issued invites",
    "admin.invite.empty": "No invite has been issued yet.",
    "admin.invite.col.label": "Label",
    "admin.invite.col.tenant": "Tenant",
    "admin.invite.col.role": "Role",
    "admin.invite.col.created": "Issued at",
    "admin.invite.col.expires": "Expires at",
    "admin.invite.col.status": "Status",
    "admin.invite.col.user": "Redeemed by",
    "admin.invite.status.active": "Active",
    "admin.invite.status.used": "Used",
    "admin.invite.status.expired": "Expired",
    "admin.invite.status.revoked": "Revoked",
    "admin.invite.revoke": "Revoke",
    "admin.invite.revokeConfirm": "Revoke this unused invite?",
    "admin.invite.issuedOk": "Invite issued.",
    "admin.invite.count": "{n} invites",
    "admin.invite.serverNote": "Server note (verbatim, untranslated)",
    "admin.invite.createdBy": "Issued by",

    "admin.model.profilesTitle": "System profiles & multimodal verification",
    "admin.model.profilesLead": "The system default must also pass the image test; otherwise ordinary users' full-analysis submissions are refused (422 model_not_verified).",
    "admin.model.profilesEmpty": "No system profile yet: save a system default with the form below and a testable profile will appear here.",
    "admin.model.profileTest": "Test",
    "admin.model.profileActivate": "Make system default",
    "admin.model.profileDefault": "System default",
    "admin.model.profileVerified": "Verified",
    "admin.model.profileUnverified": "Unverified",
    "admin.model.currentTitle": "Current system default (masked only)",
    "admin.model.currentEmpty": "No system default yet. Without one, ordinary users can only rely on their own config or the local CLI gateway; with none of the three, <span class=\"mono\">mode=analyze</span> submissions are refused (422 model_not_configured, contract §7.2).",
    "admin.model.kv.preset": "Provider preset",
    "admin.model.kv.label": "Display label",
    "admin.model.kv.kind": "Protocol (kind)",
    "admin.model.kv.baseUrl": "Base URL",
    "admin.model.kv.apiKey": "API key (masked)",
    "admin.model.kv.models": "Model list",
    "admin.model.kv.fast": "Fast model",
    "admin.model.kv.strong": "Strong model",
    "admin.model.masked": "The key is echoed as a mask only (<span class=\"mono\">••••</span> + last 4): the page never receives the plaintext, and there is no \"reveal key\" anywhere.",
    "admin.model.allowUser": "Users may configure their own model",
    "admin.model.allowSystem": "Users may fall back to system models",
    "admin.model.allowNote": "Both are written in the System settings tab (same /api/admin/settings payload).",
    "admin.model.localTitle": "Local Kimi Code CLI gateway",
    "admin.model.local.available": "Available",
    "admin.model.local.unavailable": "Unavailable",
    "admin.model.local.base": "Gateway URL",
    "admin.model.local.source": "Source",
    "admin.model.local.note": "Server note (verbatim, untranslated)",
    "admin.model.local.why": "It only acts as a fallback source (<span class=\"mono\">source=local</span>) when the server sets <span class=\"mono\">VIDEO ARTS_ALLOW_LOCAL_GATEWAY=1</span> (contract §7.2, priority 3).",
    "admin.model.importBtn": "Read the local Kimi Code CLI config",
    "admin.model.importDesc": "Reads the local CLI gateway config through the engine's <b>single credential entry point</b> (<span class=\"mono\">llm/credentials.py</span>) and <b>stores it encrypted</b>: a one-off migration into the system default, after which runs no longer depend on the local CLI. The plaintext is never echoed and never logged.",
    "admin.model.importOk": "Imported and stored encrypted; the refreshed system default is below (still masked).",
    "admin.model.importCustom": "Unknown gateway: a custom profile was created with empty fast/strong model names. Fill in model names in the form above, or fetch available models and run the vision test under Models & Access — the platform does not guess vendor model names.",
    "admin.model.importing": "Reading…",
    "admin.model.formTitle": "Write the system default",
    "admin.model.f.preset": "Provider preset",
    "admin.model.preset.fromServer": "Presets come from the server (<span class=\"mono\">GET /api/admin/model → presets</span>, the same data as §7.1): they only supply defaults and every field can be overridden.",
    "admin.model.preset.static": "The server did not return <span class=\"mono\">presets</span>, so this page falls back to a static snapshot of the contract §7.1 built-in ids; as soon as the server provides the list it is used automatically (preset changes need no front-end change).",
    "admin.model.preset.kind": "Preset protocol",
    "admin.model.preset.base": "Preset default Base URL",
    "admin.model.preset.customBase": "empty = you fill it (OpenAI-compatible)",
    "admin.model.preset.needsKey": "API key required",
    "admin.model.preset.noKey": "no",
    "admin.model.preset.models": "Preset model list",
    "admin.model.preset.notes": "Preset notes (server, per language)",
    "admin.model.insecure": "Security: the platform is still using the <b>default administrator password</b> (<span class=\"mono\">VIDEO ARTS_ADMIN_PASSWORD</span> is unset). That default is publicly known — change it as soon as possible; this warning disappears once you do.",
    "admin.model.f.baseUrl": "Base URL (optional)",
    "admin.model.f.baseUrlPh": "empty = the preset default",
    "admin.model.f.apiKey": "API key (optional)",
    "admin.model.f.apiKeyPh": "empty = keep the stored value",
    "admin.model.f.models": "Model list (comma separated, optional)",
    "admin.model.f.modelsPh": "deepseek-v4.1-flash, glm-5.3-flash",
    "admin.model.f.fast": "Fast model (fast_model, required)",
    "admin.model.f.strong": "Strong model (strong_model, required)",
    "admin.model.f.needFast": "fast_model is a required contract field.",
    "admin.model.f.needStrong": "strong_model is a required contract field.",
    "admin.model.saveBtn": "Save system default",
    "admin.model.saveOk": "System default written; the summary above was refreshed (the key stays masked).",
    "admin.model.testBtn": "Test connectivity",
    "admin.model.testWarn": "This makes one real, tiny call (a negligible cost) — it is neither a dry run nor a local check.",
    "admin.model.testWho": "What is tested: the <b>fast model</b> and credentials from the form above; when the form is empty, the current system default.",
    "admin.model.testAdhoc": "This button only diagnoses one model's connectivity and <b>does not change the profile's verification state</b>; to make the system default usable for full analysis, use “Test” in the profile table above (one image call each for fast and strong).",
    "admin.model.testNeedModel": "Fill in the fast model (or save a system default first) before testing connectivity.",
    "admin.model.testOk": "Reachable: <b>{model}</b> · {ms} ms · reply: {reply}",
    "admin.model.testFail": "Connectivity failed: {v}",
    "admin.model.testing": "Testing…",
    "admin.model.credTitle": "Credential discipline (contract §7.5)",
    "admin.model.cred.1": "Self-configured API keys must survive restarts, so they are <b>stored encrypted</b>: Fernet, key file <span class=\"mono\">var/secret.key</span> (mode 0600, covered by .gitignore).",
    "admin.model.cred.2": "Such keys <b>never</b> appear in any response / log / artifact; read endpoints return a mask only (•••• + last 4).",
    "admin.model.cred.3": "Error messages go through <span class=\"mono\">redact()</span> before they are returned.",
    "admin.model.cred.4": "Platform gateway credentials are injected via environment variables only (<span class=\"mono\">VIDEO ARTS_GATEWAY_BASE_URL / VIDEO ARTS_GATEWAY_API_KEY</span>): never in the DB, the image, or the logs.",
    "admin.model.cred.5": "During a run, credentials are passed to the engine subprocess as environment variables and vanish when it exits.",

    "admin.vault.title": "Credential safeguarding (encrypted · nothing lost · explained)",
    "admin.vault.pill": "encrypted per user",
    "admin.vault.missing": "The server did not report vault status (no <span class=\"mono\">vault</span> field): nothing guessed is shown here. An older platform backend needs an upgrade.",
    "admin.vault.encrypted": "Stored encrypted",
    "admin.vault.encryptedYes": "yes (every user's key is encrypted on its own)",
    "admin.vault.encryptedNo": "no",
    "admin.vault.scheme": "Encryption scheme",
    "admin.vault.keyFp": "Encryption key fingerprint",
    "admin.vault.keyFile": "Key file",
    "admin.vault.scope": "Scope",
    "admin.vault.scopeHint": "Per user: each user's own key is encrypted separately; one person's change never touches another's.",
    "admin.vault.history": "History versions",
    "admin.vault.historyCap": "(keeps {n} per scope)",
    "admin.vault.backups": "Backups",
    "admin.vault.fpMissing": "(no key file generated yet)",
    "admin.vault.fpHint": "The fingerprint changes when the key file is replaced — use it to check that a backup holds the same key you are using now.",
    "admin.vault.limits": "Protection boundary (not overstated): encryption stops a stolen database or backup from being usable on its own; it does <b>not</b> stop someone who can read the key file on this machine — the platform must be able to decrypt in order to call models.",
    "admin.vault.noteLabel": "Backup note (optional)",
    "admin.vault.noteDefault": "Manual admin backup",
    "admin.vault.notePh": "e.g. before upgrade, before key rotation",
    "admin.vault.backupBtn": "Back up now",
    "admin.vault.backingUp": "Backing up…",
    "admin.vault.backupDesc": "Makes a <b>paired</b> consistent snapshot of <span class=\"mono\">platform.db</span> and <span class=\"mono\">secret.key</span>: the database is taken with SQLite's online backup API (never a file copy) and the key file is written 0600.",
    "admin.vault.backupOk": "Backup <b>{name}</b> created (files: {files}).",
    "admin.vault.backupNoKey": "Note: this backup does not include secret.key — restoring it alone leaves every stored key undecryptable.",
    "admin.vault.listTitle": "Backups ({n})",
    "admin.vault.noPrune": "Old backups are never pruned automatically (deleting is irreversible — that call is yours)",
    "admin.vault.empty": "No backup yet — make one now (the database and the encryption key must be paired).",
    "admin.vault.col.name": "Name",
    "admin.vault.col.at": "Time",
    "admin.vault.col.size": "Size",
    "admin.vault.col.files": "Files",
    "admin.vault.col.fp": "Key fingerprint",
    "admin.vault.col.key": "Key included",
    "admin.vault.col.owner": "User",
    "admin.vault.col.scope": "Scope",
    "admin.vault.col.label": "Label",
    "admin.vault.keyYes": "key included",
    "admin.vault.keyNo": "no key",
    "admin.vault.keyNoWarn": "This backup has no encryption key: restoring it alone leaves every stored key undecryptable",
    "admin.vault.fpDiffers": "Differs from the current key fingerprint: this backup holds a different key",
    "admin.vault.unreadable": "These users' stored API keys <b>can no longer be decrypted</b> (the encryption key file was replaced or lost). The loss cannot be undone — they must fill their key in again under Models &amp; Access; the platform will not pretend everything is fine.",
    "admin.vault.unreadableKeep": "The platform will not clear those values for them: the old ciphertext stays in the database (we never delete user data) — it simply cannot be decrypted.",
    "admin.vault.ownerSystem": "(system default config)",
    "admin.vault.unreadableWho": "Unreadable entries: {n} · {v}",
    "admin.vault.restore": "Restore reminder: <span class=\"mono\">platform.db</span> and <span class=\"mono\">secret.key</span> must be restored <b>as a pair</b>; restoring the database alone voids every stored key.",
    "admin.preset.huoshan": "Volcano Ark",
    "admin.preset.kimi-code": "Kimi Code CLI managed backend",
    "admin.preset.deepseek": "DeepSeek (official)",
    "admin.preset.zhipu": "Zhipu (BigModel)",
    "admin.preset.dashscope": "Alibaba Bailian (DashScope)",
    "admin.preset.custom": "Custom OpenAI-compatible",

    "admin.users.title": "User management",
    "admin.users.newTitle": "Create user",
    "admin.users.f.username": "Username (3–32 chars: A–Z a–z 0–9 _ . -)",
    "admin.users.f.password": "Initial password",
    "admin.users.f.displayName": "Display name (optional)",
    "admin.users.f.role": "Role",
    "admin.users.f.tenant": "Tenant ID (optional)",
    "admin.users.tenantHint": "Left empty, the user lands in the <b>administrator's own tenant</b> (settled server-side: no tenant is invented and nothing crosses tenants). After creating, trust tenant_name in the list.",
    "admin.users.createBtn": "Create user",
    "admin.users.createOk": "Created user {name}.",
    "admin.users.needUser": "Enter a username.",
    "admin.users.needPass": "Enter an initial password.",
    "admin.users.edit": "Edit",
    "admin.users.close": "Collapse",
    "admin.users.save": "Save changes",
    "admin.users.savedOk": "Saved the changes for {name}.",
    "admin.users.f.newPassword": "Reset password (empty = keep)",
    "admin.users.self": "current session",
    "admin.users.rolesNote": "Role model: platform_admin (cross-tenant operations) / tenant_admin (tenant administrator) / member.",
    "admin.users.editHint": "Only changed fields are submitted (clearing the display name submits an empty value; an empty password leaves it untouched).",
    "admin.users.f.storageQuota": "Storage quota (bytes, 0 = unlimited)",
    "admin.users.f.maxTasks": "Max running tasks (0 = unlimited)",
    "admin.users.quotaHint": "Storage quota and max running tasks are non-negative integers; 0 = unlimited. Only changed fields are submitted.",
    "admin.users.quotaBad": "Storage quota and max running tasks must be non-negative integers (0 = unlimited).",
    "admin.users.empty": "No users.",
    "admin.users.langLabel": "Default language",
    "admin.col.username": "Username",
    "admin.col.displayName": "Display name",
    "admin.col.role": "Role",
    "admin.col.tenant": "Tenant",
    "admin.col.enabled": "State",
    "admin.col.lang": "Default language",
    "admin.col.createdAt": "Created",
    "admin.col.modelSource": "Model source",
    "admin.col.taskCount": "Tasks",
    "admin.col.actions": "Actions",
    "admin.users.count": "{n} accounts",

    "admin.tenants.title": "Tenants",
    "admin.tenants.sub": "Cross-tenant operations view; call quota 0 = unlimited (contract §4)",
    "admin.tenants.quotaNote": "Call quota <b>0 = unlimited</b> (contract §4). Once exhausted, submissions return 429 <span class=\"mono\">quota_exceeded</span> and <b>no model call is made at all</b>.",
    "admin.tenants.save": "Save",
    "admin.tenants.savedOk": "Saved the changes for tenant \"{name}\".",
    "admin.tenants.editHint": "Only changed fields are submitted. Call quota must be a non-negative integer (<b>0 = unlimited</b>); negatives are refused by the server (400), so this page validates locally first. The default language comes from the list payload (the server now returns <span class=\"mono\">default_lang</span>) and is shown as the real value.",
    "admin.tenants.quotaBad": "Call quota must be a non-negative integer (0 = unlimited): negatives are refused by the server (400).",
    "admin.tenants.empty": "No tenants.",
    "admin.tenants.quotaLabel": "Call quota (0 = unlimited)",
    "admin.tenants.nameLabel": "Name",
    "admin.tenants.langLabel": "Default language",
    "admin.col.name": "Name",
    "admin.col.userCount": "Users",
    "admin.col.quota": "Call quota (0 = unlimited)",
    "admin.col.used": "Calls used",

    "admin.audit.title": "Audit log",
    "admin.audit.sub": "Append-only records; tenants cannot modify or delete them (contract §7.4)",
    "admin.audit.note": "The audit log is <b>append-only</b>: this page is read-only with no edit or delete entry point, and the server exposes no update / delete endpoint either — \"tenants cannot modify or delete\" is a contract clause, not a UI omission.",
    "admin.audit.filter": "Filter by action",
    "admin.audit.limit": "Rows",
    "admin.audit.reload": "Reload",
    "admin.audit.empty": "No audit entries under this filter.",
    "admin.audit.actionsHint": "Action options prefer the server's full action set (<span class=\"mono\">GET /api/admin/audit → actions</span>); only when that field is missing are they derived by de-duplicating the loaded entries. New actions added by the engine need no front-end change.",
    "admin.audit.serverNote": "Server note (verbatim, untranslated)",
    "admin.audit.count": "{n} entries",
    "admin.col.ts": "Time",
    "admin.col.actor": "Actor",
    "admin.col.action": "Action",
    "admin.col.target": "Target",
    "admin.col.result": "Result",
    "admin.col.detail": "Detail",
    "admin.col.requestId": "Request ID",

    "admin.settings.title": "System settings",
    "admin.settings.sub": "Where switches and numbers are written: /api/admin/settings (PATCH)",
    "admin.set.allowUserConfig": "Allow users to configure their own model",
    "admin.set.allowUserConfig.d": "Turn it off and ordinary users can no longer save their own model (/api/model/config writes are refused); they can only use the system default or the local gateway.",
    "admin.set.allowSystemModels": "Allow users to fall back to system models",
    "admin.set.allowSystemModels.d": "Turn it off and users cannot point their tasks at the system default (source=system); they must bring their own credentials.",
    "admin.set.allowLocalGateway": "Allow the local CLI gateway as a fallback",
    "admin.set.allowLocalGateway.d": "Only when this is on and the server sets VIDEO ARTS_ALLOW_LOCAL_GATEWAY=1 can resolution land on source=local; keep it off on shared deployments.",
    "admin.set.defaultLang": "Platform default language",
    "admin.set.defaultLang.d": "The last fallback of language negotiation: ?lang= → Accept-Language → user default → tenant default → platform default.",
    "admin.set.maxUploadMb": "Max upload size (MB)",
    "admin.set.maxUploadMb.d": "Uploads above this are refused (413); the server default is 4096 (VIDEO ARTS_MAX_UPLOAD_MB).",
    "admin.set.taskConcurrency": "Task concurrency",
    "admin.set.taskConcurrency.d": "How many analyses run at once; extra tasks wait in the queue (status=queued) and none are dropped.",
    "admin.settings.savedOk": "Saved \"{field}\".",
    "admin.settings.saveBtn": "Save",
    "admin.settings.immediate": "Switches apply on click (an immediate single-field PATCH); number fields save with the Save button.",
    "admin.settings.unitMb": "MB",
    "admin.settings.rangeBad": "Enter an integer ≥ 0.",
    "admin.set.allowHosts": "Model URL allowlist",
    "admin.set.allowHosts.d": "Comma-separated hostnames (lowercase, no scheme/path/port). Takes effect without restart, consistent across API and worker.",
    "admin.set.allowHosts.empty": "Empty = allow any public model URL (private/loopback still rejected). This relaxes SSRF protection; set explicit hostnames in production.",
  },
});

/* ------------------------------------------------------------------ 常量 */
// 预设清单：**优先用服务端**（GET /api/admin/model → presets，与 §7.1 同一份数据）；
// 只有服务端没回带时才回落到这份「契约 §7.1 内置 id 的静态快照」——快照只是为了在
// 字段缺失时页面不空着，不作为真值来源（预设改动因此不需要改前端）。
const STATIC_PRESET_IDS = ["huoshan", "kimi-code", "deepseek", "zhipu", "dashscope", "custom"];
const ROLES = ["platform_admin", "tenant_admin", "member"];
const LANGS = ["zh", "en"];
const LIMITS = [50, 100, 200, 500];
const TABS = [
  { id: "model", icon: "cpu", key: "admin.tab.model" },
  { id: "users", icon: "user", key: "admin.tab.users" },
  { id: "guests", icon: "lock", key: "admin.tab.guests" },
  { id: "invites", icon: "mail", key: "admin.tab.invites" },
  { id: "tenants", icon: "layers", key: "admin.tab.tenants" },
  { id: "audit", icon: "history", key: "admin.tab.audit" },
  { id: "settings", icon: "settings", key: "admin.tab.settings" },
];

/* ------------------------------------------------------------------ 状态 */
// 单页单实例：ctx 与分区数据放模块级，重挂（换语言/重新探测）时整体重置
let CTX = null;
let S = null;
const freshState = () => ({
  tab: "model",
  msg: null,            // 顶部提示 {tone, html}
  err: {},              // 分区错误：{model, users, guests, invites, tenants, audit, settings}
  model: null,          // GET /api/admin/model
  modelMsg: null,       // 模型分区的行内提示 {tone, html}
  testMsg: null,        // 连通性测试结果
  vaultMsg: null,       // 凭证保全卡的行内提示（备份成功/失败）
  vaultNote: "",        // 备份备注（留空则用默认备注）
  users: null,
  editor: null,         // 正在行内编辑的用户 id
  userMsg: null,        // 行内编辑提示
  guests: null,
  guestIssued: null,    // 刚签发的令牌（只在本次页面生命周期内保留）
  guestMsg: null,
  guestRevoke: "",
  invites: null,
  inviteIssued: null,   // 刚签发的邀请（完整 token 只在本次页面生命周期内保留）
  inviteMsg: null,
  inviteRevoke: "",
  inviteNote: "",       // 服务端列表说明（原文）
  tenants: null,
  audit: { entries: [], loaded: false, limit: 100, action: "", actions: [], note: "" },
  settings: null,
});

/* ------------------------------------------------------------------ 小工具 */
const errText = (e) => (e && e.message ? String(e.message) : String(e));
const nOr = (v) => (v === null || v === undefined || v === "" ? t("common.none") : String(v));
// id 一律按字符串比较：data-* 属性回读一定是字符串，而服务端可能给数字 id
// （踩过：`S.editor === u.id` 于是 "2" !== 2，行内编辑器点了没反应）
const sameId = (a, b) => String(a ?? "") === String(b ?? "");
const faint = (s) => `<span class="faint">${esc(s)}</span>`;
const roleLabel = (r) => (ROLES.includes(r) ? t(`admin.role.${r}`) : String(r || t("common.none")));
const roleTone = (r) => (r === "platform_admin" ? "blue" : r === "tenant_admin" ? "grey" : "grey");
const langLabel = (v) => (LANGS.includes(v) ? t(`admin.lang.${v}`) : nOr(v));
function srcLabel(m) {
  const k = { user: "admin.src.user", system: "admin.src.system", local: "admin.src.local", none: "admin.src.none" }[m];
  return k ? t(k) : nOr(m);
}
function fmtAt(iso) {
  if (!iso) return t("common.none");
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return String(iso);
  return d.toLocaleString(LANG === "zh" ? "zh-CN" : "en-US", {
    year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit",
  });
}
const boolPill = (v) => (v ? pill(esc(t("admin.on")), "green") : pill(esc(t("admin.off")), "grey"));
const yesNo = (v) => esc(v ? t("admin.yes") : t("admin.no"));

/** 预设清单：服务端优先（`presets`），取不到才回落到静态快照（见常量处注释） */
function presetList(model) {
  const server = model && Array.isArray(model.presets) ? model.presets.filter((p) => p && p.id) : [];
  if (server.length) return { items: server, fromServer: true };
  // 回落项用字典里的双语标签拼出同一形状，后续渲染路径只有一条
  const items = STATIC_PRESET_IDS.map((id) => ({
    id, label_zh: t(`admin.preset.${id}`, "zh"), label_en: t(`admin.preset.${id}`, "en"),
    kind: "", base_url: "", needs_api_key: true, models: [], notes_zh: "", notes_en: "",
  }));
  return { items, fromServer: false };
}
const presetLabel = (p) => (p ? (LANG === "zh" ? (p.label_zh || p.id) : (p.label_en || p.label_zh || p.id)) : "");
const presetById = (items, id) => items.find((p) => sameId(p.id, id)) || null;

/** 预设说明：服务端给了就照服务端的说（含按语言的 notes），没给才坦白这是静态快照 */
function presetNoteHtml(p) {
  const { items, fromServer } = presetList(S.model);
  const cur = p || items[0] || null;
  const srcLine = `<div class="hint" style="margin-top:8px;">${fromServer ? t("admin.model.preset.fromServer") : t("admin.model.preset.static")}</div>`;
  if (!cur) return srcLine;
  const models = (Array.isArray(cur.models) ? cur.models : [])
    .map((m) => (typeof m === "string" ? m : ((m && m.id) || ""))).filter(Boolean);
  const notes = LANG === "zh" ? (cur.notes_zh || cur.notes_en || "") : (cur.notes_en || cur.notes_zh || "");
  return `${kv([
    [esc(t("admin.model.kv.preset")), `<span class="strong">${esc(presetLabel(cur))}</span>`],
    [esc(t("admin.model.preset.kind")), cur.kind ? tag(cur.kind) : faint(t("common.none"))],
    [esc(t("admin.model.preset.base")), cur.base_url
      ? `<span class="mono adm-url">${esc(cur.base_url)}</span>` : faint(t("admin.model.preset.customBase"))],
    [esc(t("admin.model.preset.needsKey")), cur.needs_api_key === false
      ? esc(t("admin.model.preset.noKey")) : esc(t("admin.yes"))],
    [esc(t("admin.model.preset.models")), itemsCell(models)],
  ])}
  ${notes ? `<div class="hint" style="margin-top:8px;">${esc(t("admin.model.preset.notes"))}<br>
    <span class="hint-ink">${esc(notes)}</span></div>` : ""}
  ${srcLine}`;
}

/** 错误提示：ApiError 带上 code / status / request_id（契约 FR-043，给运维定位用） */
function errNote(e) {
  const meta = (e instanceof ApiError && e.code)
    ? `<div class="hint" style="margin-top:6px;">${esc(t("admin.errMeta", LANG, {
        code: e.code, status: e.status || 0, rid: e.requestId || t("common.none"),
      }))}</div>`
    : (e && e.requestId ? `<div class="hint" style="margin-top:6px;">${esc(t("admin.rid", LANG, { v: e.requestId }))}</div>` : "");
  return notice(`${esc(t("admin.err", LANG, { v: errText(e) }))}${meta}`, "bad");
}
const msgHtml = (m) => (m ? `<div class="adm-msg">${notice(m.html, m.tone)}</div>` : "");
const loadingCard = () => card(null, `<div class="hint">${esc(t("common.loading"))}</div>`);
function failCard(e, tab) {
  return card(null, `${errNote(e)}
    <div class="row" style="margin-top:10px;">
      <button class="btn sm" data-act="reload" data-tab="${esc(tab)}">${icon("refresh", { size: 14 })}${esc(t("admin.reload"))}</button>
    </div>`, { hero: true });
}
const tag = (s) => `<span class="tag-mono">${esc(nOr(s))}</span>`;
const numCell = (v) => `<span class="num">${esc(nOr(v))}</span>`;
// enabled 在库里是 INTEGER(0/1)（users/tenants 同）；字段缺失时显示「—」，不假装它是启用的
const statePill = (v) => (v === undefined || v === null
  ? pill(esc(t("common.none")), "grey")
  : v ? pill(esc(t("admin.enabled.on")), "green") : pill(esc(t("admin.enabled.off")), "grey"));
// 模型清单一栏的预填值：**必须**在无值时给空串（占位符负责提示），不能给 "—"
// （踩过：nOr() 会把 undefined 变 "—"，于是"没填模型清单"被当成 [""]→["—"] 提交入库）
const itemsToText = (v) => (Array.isArray(v) ? v.join(", ") : (v === null || v === undefined ? "" : String(v)));
/** 字节数人类可读（备份体积；单位沿用国际写法，中英一致） */
function sizeText(n) {
  const b = Number(n);
  if (!isFinite(b) || b < 0) return t("common.none");
  if (b < 1024) return `${b} B`;
  if (b < 1048576) return `${(b / 1024).toFixed(1)} KB`;
  return `${(b / 1048576).toFixed(1)} MB`;
}
/**
 * `GET /api/admin/settings` 的形状是 `{settings: {...}}`（后端如此），而 api.js 直接返回整包；
 * 这里统一解一次包装——将来 api.js 若改成解包返回，这个函数照样成立（两种形状都认）。
 */
const unwrapSettings = (res) =>
  (res && typeof res === "object" && res.settings && typeof res.settings === "object" ? res.settings : res);
function itemsCell(v) {
  const list = Array.isArray(v) ? v : (v ? String(v).split(",").map((s) => s.trim()).filter(Boolean) : []);
  return list.length ? list.map((x) => `<span class="tag-mono">${esc(x)}</span>`).join(" ") : faint(t("common.none"));
}
function srcPill(m) {
  const k = { user: "admin.src.user", system: "admin.src.system", local: "admin.src.local", none: "admin.src.none" }[m];
  const tone = m === "user" ? "blue" : m === "system" ? "green" : m === "local" ? "amber" : "grey";
  return pill(esc(k ? t(k) : nOr(m)), tone);
}
function resultPill(r) {
  const s = String(r || "").toLowerCase();
  const tone = ["ok", "success", "allowed", "created"].includes(s) ? "green"
    : ["denied", "error", "fail", "failed", "forbidden"].includes(s) ? "red"
      : "grey";
  return pill(esc(nOr(r)), tone);
}
function fmtDetail(d) {
  if (d === null || d === undefined || d === "") return faint(t("common.none"));
  const s = typeof d === "object" ? JSON.stringify(d) : String(d);
  return `<span class="mono adm-detail">${esc(s)}</span>`;
}
/** 顶部提示：直接写 DOM（不回填 HTML），这样失败时表单里已输入的值不会被重绘冲掉 */
function setMsg(tone, html) {
  S.msg = html ? { tone, html } : null;
  const el = CTX && CTX.main.querySelector("#admMsg");
  if (el) el.innerHTML = msgHtml(S.msg);
}
function setSlot(id, m) {                       // 分区内的行内提示槽（同 setMsg 的理由）
  const el = CTX && CTX.main.querySelector(`#${id}`);
  if (el) el.innerHTML = msgHtml(m);
}
/** 凭证保全卡的行内提示：写进 DOM 的同时记进 state（重新渲染时不会丢） */
function setVaultMsg(m) {
  S.vaultMsg = m;
  const el = CTX && CTX.main.querySelector("#admVaultMsg");
  if (el) el.innerHTML = m ? notice(m.html, m.tone) : "";
}

/* ------------------------------------------------------------------ 门（诚实态） */
function modePill() {
  const k = { api: "admin.mode.api", dev: "admin.mode.dev", demo: "admin.mode.demo" }[Store.mode];
  return pill(esc(k ? t(k) : nOr(Store.mode)), Store.mode === "api" ? "green" : "amber");
}

/** mode !== api：dev/demo 都没有 /api/admin/*，不画任何数据视窗 */
function renderModeGate() {
  const notes = Store.notes || [];
  CTX.main.innerHTML = pageHead(esc(t("admin.title")), esc(t("admin.sub"))) + `
    <div class="stack adm-stack">
      ${card(esc(t("admin.mode.title")), `
        ${notice(t("admin.mode.body"), "warn")}
        <div style="height:12px;"></div>
        ${kv([
          [esc(t("admin.mode.current")), modePill()],
          [esc(t("admin.mode.origin")), Store.origin ? `<span class="mono">${esc(Store.origin)}</span>` : faint(t("common.none"))],
        ])}
        <div class="hint" style="margin-top:10px;">${t("admin.mode.howto")}</div>
        ${notes.length ? `<div class="adm-notes" style="margin-top:12px;">
          <div class="hint">${esc(t("admin.mode.notes"))}</div>
          <ul>${notes.map((s) => `<li>${esc(s)}</li>`).join("")}</ul></div>` : ""}`,
      { hero: true, right: `<button class="btn sm" data-act="reboot">${icon("refresh", { size: 14 })}${esc(t("admin.reprobe"))}</button>` })}
    </div>`;
}

/** 权限门：把"为什么看不到"讲清楚（当前账号 / 角色 / 能力位都摆出来，不隐藏不伪造） */
function renderRoleGate(kind) {
  const s = Store.session;
  const u = (s && s.user) || {};
  const caps = (s && s.capabilities) || {};
  const acc = s
    ? `<span class="mono">${esc(u.username || u.id || t("common.none"))}</span>
       ${u.display_name ? `<span class="hint-ink">${esc(u.display_name)}</span>` : ""}`
    : faint(t("admin.gate.anon"));
  const capChips = Object.keys(caps).length
    ? Object.entries(caps).map(([k, v]) => `<span class="tag-mono">${esc(k)}=${esc(String(v))}</span>`).join(" ")
    : faint(t("common.none"));
  CTX.main.innerHTML = pageHead(esc(t("admin.title")), esc(t("admin.sub"))) + `
    <div class="stack adm-stack">
      ${card(esc(t("admin.gate.needTitle")), `
        ${notice(t("admin.gate.needBody"), "warn")}
        <div style="height:12px;"></div>
        ${kv([
          [esc(t("admin.mode.current")), modePill()],
          [esc(t("admin.gate.account")), acc],
          [esc(t("admin.gate.role")), s && s.role ? pill(esc(roleLabel(s.role)), roleTone(s.role)) : faint(t("admin.gate.anon"))],
          [esc(t("admin.gate.tenant")), (s && s.tenant) ? `<span class="mono">${esc(s.tenant.name || s.tenant.id || t("common.none"))}</span>` : faint(t("common.none"))],
          [esc(t("admin.gate.cap")), capChips],
        ])}
        ${kind === "anon" ? `<div style="margin-top:12px;">${notice(esc(t("admin.gate.login")), "dashed")}</div>` : ""}
        <div class="hint" style="margin-top:10px;">${esc(t("admin.gate.roles"))}</div>
        <div class="hint">${esc(t("admin.gate.askAdmin"))}</div>`,
      { hero: true, right: `<button class="btn sm" data-act="reboot">${icon("refresh", { size: 14 })}${esc(t("admin.reprobe"))}</button>` })}
    </div>`;
}

/* ------------------------------------------------------------------ 壳与分区调度 */
function tabBarHtml() {
  return `<div class="adm-tabs" role="tablist">${TABS.map((x) => `
    <button class="adm-tab ${S.tab === x.id ? "on" : ""}" role="tab" aria-selected="${S.tab === x.id}"
      data-act="tab" data-tab="${x.id}">
      <span class="ico">${icon(x.icon, { size: 15 })}</span>${esc(t(x.key))}</button>`).join("")}</div>`;
}
function renderShell() {
  CTX.main.innerHTML = pageHead(esc(t("admin.title")), esc(t("admin.sub")),
    `<span class="dot-pill"><span class="dot ok"></span>${esc(t("admin.role.platform_admin"))}</span>`) +
    `<div class="stack adm-stack">
      ${notice(t("admin.boundary"), "dashed")}
      ${tabBarHtml()}
      <div id="admMsg">${msgHtml(S.msg)}</div>
      <div id="admBody"></div>
    </div>`;
}
function renderBody() {
  const el = CTX.main.querySelector("#admBody");
  if (el) el.innerHTML = bodyHtml();
}
function bodyHtml() {
  if (S.tab === "model") return S.model ? modelTab() : (S.err.model ? failCard(S.err.model, "model") : loadingCard());
  if (S.tab === "users") return S.users ? usersTab() : (S.err.users ? failCard(S.err.users, "users") : loadingCard());
  if (S.tab === "guests") return S.guests ? guestsTab() : (S.err.guests ? failCard(S.err.guests, "guests") : loadingCard());
  if (S.tab === "invites") return S.invites ? invitesTab() : (S.err.invites ? failCard(S.err.invites, "invites") : loadingCard());
  if (S.tab === "tenants") return S.tenants ? tenantsTab() : (S.err.tenants ? failCard(S.err.tenants, "tenants") : loadingCard());
  if (S.tab === "audit") return S.audit.loaded ? auditTab() : (S.err.audit ? failCard(S.err.audit, "audit") : loadingCard());
  if (S.tab === "settings") return S.settings ? settingsTab() : (S.err.settings ? failCard(S.err.settings, "settings") : loadingCard());
  return "";
}
async function loadTab(id) {
  S.err[id === "audit" ? "audit" : id] = null;
  try {
    if (id === "model") S.model = await adminGetModel();
    else if (id === "users") S.users = await adminListUsers();
    else if (id === "guests") S.guests = await adminListGuestTokens();
    else if (id === "invites") {
      await reloadInvites();
      // 租户下拉需要清单：没加载过就顺带取一次；取不到也不阻塞签发（表单回退手填 ID）
      if (!S.tenants) S.tenants = await adminListTenants().catch(() => null);
    }
    else if (id === "tenants") S.tenants = await adminListTenants();
    else if (id === "audit") await loadAudit();
    else if (id === "settings") S.settings = unwrapSettings(await adminGetSettings());
  } catch (e) {
    S.err[id] = e;
  }
}
async function selectTab(id) {
  S.tab = id;
  S.msg = null;
  renderShell();
  renderBody();                                  // 先出 loading / 错误态
  const loaded = { model: !!S.model, users: !!S.users, guests: !!S.guests, invites: !!S.invites, tenants: !!S.tenants, audit: S.audit.loaded, settings: !!S.settings }[id];
  if (!loaded && !S.err[id]) await loadTab(id);
  if (S.tab === id) renderBody();
}

/**
 * 审计取数：**服务端优先**。
 * 后端 `GET /api/admin/audit` 回 `{entries, actions, note}`（actions = 去重后的 action 全集）。
 * 但 api.js 的 `adminAudit()` 目前只 `return d.entries`，把 actions/note 丢在了那层——
 * 不改 api.js 的前提下，这里两者都认：拿到对象就用服务端的 actions，只拿到数组才回落到
 * 「从已加载条目去重推导」。（api.js 改成 `return d` 后本函数无需再动。）
 */
async function fetchAudit({ limit, action }) {
  const res = await adminAudit({ limit, action });
  if (Array.isArray(res)) return { entries: res, actions: [], note: "" };
  return {
    entries: Array.isArray(res && res.entries) ? res.entries : [],
    actions: Array.isArray(res && res.actions) ? res.actions : [],
    note: (res && typeof res.note === "string") ? res.note : "",
  };
}

async function loadAudit() {
  const { limit, action } = S.audit;
  const { entries, actions, note } = await fetchAudit({ limit, action });
  S.audit.entries = entries;
  S.audit.loaded = true;
  if (actions.length) {
    S.audit.actions = actions.slice().sort();      // 服务端给了全集：直接用
  } else if (!action) {
    // 回落：只从**未过滤**的结果里推导，并与已知选项取并集（过滤后的结果集不含其他 action，
    // 单次覆盖会让下拉选项「越点越少」）
    const seen = new Set([...S.audit.actions, ...entries.map((e) => e.action).filter(Boolean)]);
    S.audit.actions = [...seen].sort();
  }
  if (note) S.audit.note = note;
}

/* ------------------------------------------------------------------ A. 系统模型配置 */
function modelTab() {
  const m = S.model || {};
  // 默认管理员口令是服务端自报的布尔（顶层字段），只在为真时提醒——不猜、不本地推导
  const insecure = m.insecure_default_admin
    ? `<div class="adm-msg">${notice(t("admin.model.insecure"), "warn")}</div>` : "";
  return `<div class="stack adm-stack">
    ${insecure}
    ${modelSummaryCard(m)}
    ${systemProfilesCard(m)}
    ${modelLocalCard(m)}
    <div class="adm-cols">${modelFormCard(m)}${modelCredCard()}</div>
    ${vaultCard(m.vault)}
  </div>`;
}

function modelSummaryCard(m) {
  const sys = m.system || null;
  const rows = sys ? [
    [esc(t("admin.model.kv.preset")), sys.preset ? tag(sys.preset) : faint(t("common.none"))],
    [esc(t("admin.model.kv.label")), esc(nOr(sys.label))],
    [esc(t("admin.model.kv.kind")), tag(sys.kind)],
    [esc(t("admin.model.kv.baseUrl")), sys.base_url ? `<span class="mono adm-url">${esc(sys.base_url)}</span>` : faint(t("common.none"))],
    [esc(t("admin.model.kv.apiKey")), sys.api_key_hint ? tag(sys.api_key_hint) : faint(t("common.none"))],
    [esc(t("admin.model.kv.models")), itemsCell(sys.models)],
    [esc(t("admin.model.kv.fast")), tag(sys.fast_model)],
    [esc(t("admin.model.kv.strong")), tag(sys.strong_model)],
    [esc(t("admin.model.allowUser")), boolPill(m.allow_user_config)],
    [esc(t("admin.model.allowSystem")), boolPill(m.allow_system_models)],
  ] : [];
  return card(esc(t("admin.model.currentTitle")),
    // 这条文案自带 <span class="mono">，是静态字典串（不是动态数据），因此不 esc，否则会把标签当文本显示
    sys ? `${kv(rows)}<div class="hint" style="margin-top:10px;">${t("admin.model.masked")}</div>`
      : notice(t("admin.model.currentEmpty"), "dashed"),
    { hero: true, right: sys ? pill(esc(t("admin.src.system")), "green") : pill(esc(t("admin.src.none")), "grey") });
}

function systemProfilesCard(m) {
  const rows = Array.isArray(m.profiles) ? m.profiles : [];
  const body = rows.length ? `<div class="cfg-tblwrap"><table class="tbl">
      <thead><tr><th>${esc(t("admin.model.kv.label"))}</th><th>${esc(t("admin.model.kv.fast"))}</th>
        <th>${esc(t("admin.model.profileVerified"))}</th><th class="r"></th></tr></thead>
      <tbody>${rows.map((p) => `<tr>
        <td><b>${esc(p.name || p.label || p.preset)}</b>
          ${p.is_default ? `<span class="pill ok" style="margin-left:6px;">${esc(t("admin.model.profileDefault"))}</span>` : ""}
          <div class="hint mono">${esc(p.base_url)}</div></td>
        <td class="mono">${esc(p.fast_model)}${p.strong_model !== p.fast_model ? ` / ${esc(p.strong_model)}` : ""}</td>
        <td>${p.vision_ok ? pill(esc(t("admin.model.profileVerified")), "green") : pill(esc(t("admin.model.profileUnverified")), "amber")}</td>
        <td class="r">
          <button class="btn sm" data-act="model-profile-test" data-id="${esc(p.id)}">${esc(t("admin.model.profileTest"))}</button>
          <button class="btn sm" data-act="model-profile-activate" data-id="${esc(p.id)}" ${p.vision_ok ? "" : "disabled"}>${esc(t("admin.model.profileActivate"))}</button>
        </td></tr>`).join("")}</tbody></table></div>`
    : notice(esc(t("admin.model.profilesEmpty")), "dashed");
  return card(esc(t("admin.model.profilesTitle")),
    `<div class="hint" style="margin-bottom:10px;">${esc(t("admin.model.profilesLead"))}</div>${body}
     <div id="admModelMsg" class="adm-slot"></div>`, { hero: true });
}

function modelLocalCard(m) {
  const lc = m.local || {};
  const avail = !!lc.available;
  return card(esc(t("admin.model.localTitle")), `
    ${kv([
      [esc(t("admin.model.local.available")), avail ? pill(esc(t("admin.model.local.available")), "green") : pill(esc(t("admin.model.local.unavailable")), "grey")],
      [esc(t("admin.model.local.base")), lc.base_url ? `<span class="mono adm-url">${esc(lc.base_url)}</span>` : faint(t("common.none"))],
      [esc(t("admin.model.local.source")), lc.source ? tag(lc.source) : faint(t("common.none"))],
    ])}
    <div class="hint" style="margin-top:10px;">${t("admin.model.importDesc")}</div>
    <div class="hint">${t("admin.model.local.why")}</div>
    ${lc.note ? `<div class="adm-notes" style="margin-top:10px;">
      <div class="hint">${esc(t("admin.model.local.note"))}</div>
      <div class="hint-ink">${esc(lc.note)}</div></div>` : ""}
    <div id="admModelMsg" class="adm-slot"></div>`,
  { right: `<button class="btn sm" data-act="model-import">${icon("download", { size: 14 })}${esc(t("admin.model.importBtn"))}</button>` });
}

function modelFormCard(m) {
  const sys = m.system || {};
  const { items } = presetList(m);
  const ids = items.map((p) => p.id);
  // 当前（或服务端）预设若不在清单里：补一项，别让保存悄悄改掉它
  const extra = [sys.preset, m.preset].filter((x) => x && !ids.includes(x));
  const all = items.concat([...new Set(extra)].map((id) => ({ id, label_zh: id, label_en: id })));
  const sel = all.find((p) => sameId(p.id, sys.preset)) || all[0] || null;
  const opts = all.map((p) => `<option value="${esc(p.id)}" ${sel && sameId(p.id, sel.id) ? "selected" : ""}>${esc(presetLabel(p))}</option>`).join("");
  return card(esc(t("admin.model.formTitle")), `
    <div class="adm-form">
      <label class="field"><span>${esc(t("admin.model.f.preset"))}</span>
        <select id="fPreset" data-act="model-preset">${opts}</select></label>
      <label class="field"><span>${esc(t("admin.model.f.baseUrl"))}</span>
        <input id="fBase" type="text" spellcheck="false" placeholder="${esc(t("admin.model.f.baseUrlPh"))}" value="${esc(sys.base_url || "")}"></label>
      <label class="field"><span>${esc(t("admin.model.f.apiKey"))}</span>
        <input id="fKey" type="password" autocomplete="new-password" placeholder="${esc(t("admin.model.f.apiKeyPh"))}"></label>
      <label class="field"><span>${esc(t("admin.model.f.models"))}</span>
        <input id="fModels" type="text" spellcheck="false" placeholder="${esc(t("admin.model.f.modelsPh"))}" value="${esc(itemsToText(sys.models))}"></label>
      <label class="field"><span>${esc(t("admin.model.f.fast"))}</span>
        <input id="fFast" type="text" spellcheck="false" value="${esc(sys.fast_model || "")}"></label>
      <label class="field"><span>${esc(t("admin.model.f.strong"))}</span>
        <input id="fStrong" type="text" spellcheck="false" value="${esc(sys.strong_model || "")}"></label>
    </div>
    <div class="adm-notes" style="margin-top:12px;" id="fPresetNote">${presetNoteHtml(sel)}</div>
    <div class="row row-gap wrap" style="margin-top:12px;">
      <button class="btn primary" data-act="model-save">${icon("check", { size: 14 })}${esc(t("admin.model.saveBtn"))}</button>
      <button class="btn" data-act="model-test">${icon("sparkle", { size: 14 })}${esc(t("admin.model.testBtn"))}</button>
    </div>
    <div style="margin-top:10px;">${notice(t("admin.model.testWarn"), "warn")}</div>
    <div id="admTestMsg" class="adm-slot">
      ${S.testMsg ? notice(S.testMsg.html, S.testMsg.tone) : ""}</div>
    <div class="hint" style="margin-top:8px;">${t("admin.model.testWho")}</div>
    <div class="hint" style="margin-top:6px;">${t("admin.model.testAdhoc")}</div>`);
}

function modelCredCard() {
  return card(esc(t("admin.model.credTitle")), `
    <ul class="adm-ul">
      <li>${t("admin.model.cred.1")}</li>
      <li>${t("admin.model.cred.2")}</li>
      <li>${t("admin.model.cred.3")}</li>
      <li>${t("admin.model.cred.4")}</li>
      <li>${t("admin.model.cred.5")}</li>
    </ul>`,
  { right: `<span class="hint">${icon("shield", { size: 15 })}</span>` });
}

/* ---------- 凭证保全（多用户的硬要求：加密保存 + 不丢失 + 说得清，契约 §7.6） ---------- */
/**
 * 读不出来的那条配置该显示谁：**看服务端的 `is_system`，不猜字符串**。
 * 后端约定：系统作用域的行 `is_system=true` 且 `owner=""`（接口不带任何语言的文案，
 * 标签一律由前端按语言出）；`owner` 为空又不是系统行 = 异常数据，显示「—」而不是硬编一个身份。
 */
const ownerLabel = (row) => {
  const r = row || {};
  if (r.is_system) return t("admin.vault.ownerSystem");
  return r.owner ? String(r.owner) : t("common.none");
};
/**
 * 这一块的纪律：
 *   · 只把服务端自报的字段摆出来（scheme / 指纹 / 密钥文件 / 历史条数 / 备份清单 / 读不出来的清单），
 *     不为"看起来更整齐"补任何默认值——vault 缺失时整块降级为一句"服务端未上报"。
 *   · 指纹是**可核对**的东西（不是装饰）：它换过就说明密钥文件被换过，这是"备份里那把还是不是现在这把"
 *     唯一能被运维验证的说法，所以指纹旁边必须写清楚用途。
 *   · `unreadable` 非空 = 已经丢数据了：必须醒目、必须说"无法挽回、要重填"、也必须说清
 *     "平台不替用户清旧值（旧密文仍在库里）"——否则会被误读成"平台偷偷删了配置"。
 *   · 备份是"库 + 密钥"成对快照：分开还原等于作废，这句话在区块里常驻，不藏在 tooltip 里。
 */
function vaultCard(v) {
  if (!v || typeof v !== "object") {
    // 老后端没有 vault：不显示 undefined、不猜默认值，直说没上报
    return card(esc(t("admin.vault.title")), notice(t("admin.vault.missing"), "dashed"),
      { id: "admVault", right: pill(esc(t("admin.vault.pill")), "grey") });
  }
  const backups = Array.isArray(v.backups) ? v.backups : [];
  const unread = Array.isArray(v.unreadable) ? v.unreadable : [];
  // 清单优先：它有 is_system，能给出正确的标签；只有它缺失时才回落到纯名字数组
  const unreadNames = [...new Set(unread.length
    ? unread.map(ownerLabel)
    : (Array.isArray(v.unreadable_users) ? v.unreadable_users : []).map((o) => (o ? String(o) : t("common.none"))))];
  const fp = v.key_fingerprint
    ? `<span class="mono">${esc(v.key_fingerprint)}</span>`
    : faint(t("admin.vault.fpMissing"));

  const unreadBlock = unread.length ? `<div style="margin-bottom:14px;">${notice(`${t("admin.vault.unreadable")}
      <div style="margin-top:10px;">
        <table class="tbl">
          <thead><tr>
            <th>${esc(t("admin.vault.col.owner"))}</th>
            <th>${esc(t("admin.vault.col.scope"))}</th>
            <th>${esc(t("admin.vault.col.label"))}</th>
            <th>${esc(t("admin.vault.col.at"))}</th>
          </tr></thead>
          <tbody>${unread.map((r) => `<tr>
            <td><span class="mono adm-user">${esc(ownerLabel(r))}</span></td>
            <td>${esc(nOr(r.scope))}</td>
            <td>${r.label ? esc(r.label) : faint(t("common.none"))}</td>
            <td><span class="mono adm-ts">${esc(fmtAt(r.saved_at))}</span></td>
          </tr>`).join("")}</tbody>
        </table>
      </div>
      <div class="hint" style="margin-top:8px;">${esc(t("admin.vault.unreadableKeep"))}</div>`, "bad")}</div>` : "";

  const rows = backups.map((b) => `<tr>
    <td><span class="mono adm-user">${esc(nOr(b.name))}</span>
      ${b.note ? `<div class="hint">${esc(b.note)}</div>` : ""}</td>
    <td><span class="mono adm-ts">${esc(fmtAt(b.created_at))}</span></td>
    <td>${esc(sizeText(b.size_bytes))}</td>
    <td>${(Array.isArray(b.files) ? b.files : []).map((f) => `<span class="tag-mono">${esc(f)}</span>`).join(" ")
      || faint(t("common.none"))}</td>
    <td>${b.key_fingerprint ? `<span class="mono">${esc(b.key_fingerprint)}</span>` : faint(t("common.none"))}
      ${b.key_fingerprint && v.key_fingerprint && !sameId(b.key_fingerprint, v.key_fingerprint)
        ? `<div class="hint" style="color:var(--danger-ink);">${esc(t("admin.vault.fpDiffers"))}</div>` : ""}</td>
    <td>${b.key_included
      ? pill(esc(t("admin.vault.keyYes")), "green")
      : `${pill(esc(t("admin.vault.keyNo")), "red")}
         <div class="hint" style="color:var(--danger-ink);">${esc(t("admin.vault.keyNoWarn"))}</div>`}</td>
  </tr>`).join("");

  return card(esc(t("admin.vault.title")), `
    ${unreadBlock}
    ${kv([
      [esc(t("admin.vault.encrypted")), v.encrypted === false ? pill(esc(t("admin.vault.encryptedNo")), "red")
        : pill(esc(t("admin.vault.encryptedYes")), "green")],
      [esc(t("admin.vault.scheme")), v.scheme ? tag(v.scheme) : faint(t("common.none"))],
      [esc(t("admin.vault.keyFp")), fp],
      [esc(t("admin.vault.keyFile")), v.key_file ? `<span class="mono adm-url">${esc(v.key_file)}</span>` : faint(t("common.none"))],
      [esc(t("admin.vault.scope")), `${v.scope ? tag(v.scope) : faint(t("common.none"))}
        <div class="hint" style="margin-top:4px;">${esc(t("admin.vault.scopeHint"))}</div>`],
      [esc(t("admin.vault.history")), numCell(v.history_count)
        + (v.history_keep ? `<span class="hint"> ${esc(t("admin.vault.historyCap", LANG, { n: v.history_keep }))}</span>` : "")],
      [esc(t("admin.vault.backups")), numCell(v.backup_count !== undefined ? v.backup_count : backups.length)
        + (unreadNames.length ? ` <span class="hint">${esc(t("admin.vault.unreadableWho", LANG, { n: unreadNames.length, v: unreadNames.join("、") }))}</span>` : "")],
    ])}
    <div class="hint" style="margin-top:10px;">${esc(t("admin.vault.fpHint"))}</div>
    <div class="hint">${t("admin.vault.limits")}</div>
    <div class="row row-gap wrap" style="margin-top:14px;align-items:flex-end;">
      <label class="field" style="min-width:260px;flex:1;"><span>${esc(t("admin.vault.noteLabel"))}</span>
        <input id="vaultNote" type="text" maxlength="120" placeholder="${esc(t("admin.vault.notePh"))}"
          value="${esc(S.vaultNote || t("admin.vault.noteDefault"))}"></label>
      <button class="btn primary" data-act="vault-backup">
        ${icon("download", { size: 14 })}<span data-label>${esc(t("admin.vault.backupBtn"))}</span></button>
      <span class="hint" style="flex-basis:100%;">${t("admin.vault.backupDesc")}</span>
    </div>
    <div id="admVaultMsg" class="adm-slot">
      ${S.vaultMsg ? notice(S.vaultMsg.html, S.vaultMsg.tone) : ""}</div>
    <div class="row" style="margin-top:16px;align-items:baseline;gap:8px;">
      <span class="section-title">${esc(t("admin.vault.listTitle", LANG, { n: backups.length }))}</span>
      <span class="spacer"></span>
      <span class="hint">${esc(t("admin.vault.noPrune"))}</span>
    </div>
    ${backups.length
      ? `<div class="adm-scroll"><table class="tbl">
          <thead><tr>
            <th>${esc(t("admin.vault.col.name"))}</th>
            <th>${esc(t("admin.vault.col.at"))}</th>
            <th>${esc(t("admin.vault.col.size"))}</th>
            <th>${esc(t("admin.vault.col.files"))}</th>
            <th>${esc(t("admin.vault.col.fp"))}</th>
            <th>${esc(t("admin.vault.col.key"))}</th>
          </tr></thead>
          <tbody>${rows}</tbody></table></div>`
      : notice(esc(t("admin.vault.empty")), "dashed")}
    <div style="margin-top:12px;">${notice(t("admin.vault.restore"), "warn")}</div>`,
  { id: "admVault", hero: true, right: pill(esc(t("admin.vault.pill")), "blue") });
}

/* ------------------------------------------------------------------ B. 用户管理 */
function usersTab() {
  const list = S.users || [];
  return `<div class="stack adm-stack">${newUserCard()}${usersListCard(list)}</div>`;
}

function roleOptions(sel) {
  return ROLES.map((r) => `<option value="${esc(r)}" ${sel === r ? "selected" : ""}>${esc(roleLabel(r))}</option>`).join("");
}
function langOptions(sel) {
  return LANGS.map((l) => `<option value="${esc(l)}" ${sel === l ? "selected" : ""}>${esc(langLabel(l))}</option>`).join("");
}

function newUserCard() {
  return card(esc(t("admin.users.newTitle")), `
    <div class="adm-form">
      <label class="field"><span>${esc(t("admin.users.f.username"))}</span><input id="nUsername" type="text" spellcheck="false" autocomplete="off"></label>
      <label class="field"><span>${esc(t("admin.users.f.password"))}</span><input id="nPassword" type="password" autocomplete="new-password"></label>
      <label class="field"><span>${esc(t("admin.users.f.displayName"))}</span><input id="nDisplay" type="text" autocomplete="off"></label>
      <label class="field"><span>${esc(t("admin.users.f.role"))}</span><select id="nRole">${roleOptions("member")}</select></label>
      <label class="field"><span>${esc(t("admin.users.f.tenant"))}</span><input id="nTenant" type="text" spellcheck="false" autocomplete="off"></label>
    </div>
    <div class="row" style="margin-top:12px;">
      <button class="btn primary" data-act="user-create">${icon("plus", { size: 14 })}${esc(t("admin.users.createBtn"))}</button>
    </div>
    <div class="hint" style="margin-top:8px;">${t("admin.users.tenantHint")}</div>
    <div class="hint">${esc(t("admin.users.rolesNote"))}</div>`);
}

function usersListCard(list) {
  const rows = list.map((u) => userRow(u)).join("");
  const head = ["admin.col.username", "admin.col.displayName", "admin.col.role", "admin.col.tenant",
    "admin.col.enabled", "admin.col.lang", "admin.col.createdAt", "admin.col.modelSource", "admin.col.taskCount"]
    .map((k) => `<th>${esc(t(k))}</th>`).join("") + `<th class="r">${esc(t("admin.col.actions"))}</th>`;
  return card(esc(t("admin.users.title")),
    list.length
      ? `<div class="adm-scroll"><table class="tbl">
          <thead><tr>${head}</tr></thead><tbody>${rows}</tbody></table></div>`
      : empty(esc(t("admin.users.empty")), "", "user"),
    { right: pill(esc(t("admin.users.count", LANG, { n: list.length })), "grey") });
}

function userRow(u) {
  const me = Store.session && Store.session.user
    && (sameId(Store.session.user.id, u.id) || sameId(Store.session.user.username, u.username));
  const editing = sameId(S.editor, u.id);
  const row = `<tr class="${editing ? "adm-row-on" : ""}">
    <td><span class="mono adm-user">${esc(u.username || u.id)}</span>
      ${me ? `<div class="hint">${esc(t("admin.users.self"))}</div>` : ""}</td>
    <td>${u.display_name ? esc(u.display_name) : faint(t("common.none"))}</td>
    <td>${pill(esc(roleLabel(u.role)), roleTone(u.role))}</td>
    <td>${u.tenant_name ? esc(u.tenant_name) : faint(t("common.none"))}
      ${u.tenant_id ? `<div class="hint mono">${esc(u.tenant_id)}</div>` : ""}</td>
    <td>${u.enabled ? pill(esc(t("admin.enabled.on")), "green") : pill(esc(t("admin.enabled.off")), "grey")}</td>
    <td>${esc(langLabel(u.lang))}</td>
    <td><span class="mono adm-ts">${esc(fmtAt(u.created_at))}</span></td>
    <td>${srcPill(u.model_source)}</td>
    <td>${numCell(u.task_count)}</td>
    <td class="r nowrap">
      <button class="btn sm" data-act="user-toggle" data-id="${esc(u.id)}" data-on="${u.enabled ? "1" : "0"}">${esc(u.enabled ? t("admin.enabled.off") : t("admin.enabled.on"))}</button>
      <button class="btn sm" data-act="user-edit" data-id="${esc(u.id)}">${esc(editing ? t("admin.users.close") : t("admin.users.edit"))}</button>
    </td>
  </tr>`;
  if (!editing) return row;
  // 行内编辑：只提交"改动过的字段"，避免用空值覆盖（显示名清空是有意改动，故按原值比较）
  return row + `<tr class="adm-editrow"><td colspan="10">
    <div class="adm-edit">
      <label class="field"><span>${esc(t("admin.col.displayName"))}</span>
        <input id="uDisplay" type="text" value="${esc(u.display_name || "")}"></label>
      <label class="field"><span>${esc(t("admin.col.role"))}</span><select id="uRole">${roleOptions(u.role)}</select></label>
      <label class="field"><span>${esc(t("admin.users.langLabel"))}</span><select id="uLang">${langOptions(u.lang)}</select></label>
      <label class="field"><span>${esc(t("admin.users.f.newPassword"))}</span>
        <input id="uPass" type="password" autocomplete="new-password"></label>
      <label class="field"><span>${esc(t("admin.users.f.storageQuota"))}</span>
        <input id="uStorage" class="adm-num" type="number" min="0" step="1" value="${esc(u.storage_quota_bytes ?? 0)}"></label>
      <label class="field"><span>${esc(t("admin.users.f.maxTasks"))}</span>
        <input id="uMaxTasks" class="adm-num" type="number" min="0" step="1" value="${esc(u.max_running_tasks ?? 0)}"></label>
      <div class="adm-edit-act">
        <button class="btn primary sm" data-act="user-save" data-id="${esc(u.id)}">${esc(t("admin.users.save"))}</button>
        <button class="btn sm" data-act="user-edit" data-id="${esc(u.id)}">${esc(t("common.cancel"))}</button>
      </div>
    </div>
    <div class="hint" style="margin-top:8px;">${esc(t("admin.users.editHint"))}</div>
    <div class="hint">${esc(t("admin.users.quotaHint"))}</div>
    <div id="admUserMsg" class="adm-slot"></div>
  </td></tr>`;
}

/* ------------------------------------------------------------------ C. 租户 */
function guestStatusPill(status) {
  const tone = { active: "green", used: "blue", expired: "grey", revoked: "red" }[status] || "grey";
  return pill(esc(t(`admin.guest.status.${status}`)), tone);
}

function guestsTab() {
  const list = S.guests || [];
  const issued = S.guestIssued ? notice(`
    <div class="title">${esc(t("admin.guest.issued"))}</div>
    <div class="mono" style="margin-top:8px;word-break:break-all;">${esc(S.guestIssued.token || "")}</div>
    <div class="mono" style="margin-top:6px;word-break:break-all;">${esc(new URL(S.guestIssued.login_url || "", location.origin).href)}</div>
    <div style="margin-top:8px;"><button class="btn sm" data-act="guest-copy">${icon("clip", { size: 14 })}${esc(t("admin.guest.copy"))}</button></div>`,
  "warn") : "";
  const rows = list.length ? `<div class="cfg-tblwrap" style="margin-top:12px;"><table class="tbl">
      <thead><tr>
        <th>${esc(t("admin.guest.col.label"))}</th>
        <th>${esc(t("admin.guest.col.user"))}</th>
        <th>${esc(t("admin.guest.col.created"))}</th>
        <th>${esc(t("admin.guest.col.expires"))}</th>
        <th>${esc(t("admin.guest.col.status"))}</th>
        <th class="r"></th>
      </tr></thead><tbody>
      ${list.map((g) => `<tr>
        <td>${esc(g.label || t("common.none"))}</td>
        <td class="mono">${esc(g.username || "")}<div class="hint">${esc(g.tenant_name || "")}</div></td>
        <td class="mono">${esc(fmtAt(g.created_at))}</td>
        <td class="mono">${esc(fmtAt(g.expires_at))}</td>
        <td>${guestStatusPill(g.status)}</td>
        <td class="r">${g.status === "active"
          ? (S.guestRevoke === g.id
            ? `<button class="btn sm" data-act="guest-revoke-ok" data-id="${esc(g.id)}">${esc(t("admin.guest.revokeConfirm"))}</button>
               <button class="btn sm" data-act="guest-revoke-cancel">${esc(t("common.cancel"))}</button>`
            : `<button class="btn sm" data-act="guest-revoke" data-id="${esc(g.id)}">${esc(t("admin.guest.revoke"))}</button>`)
          : ""}</td>
      </tr>`).join("")}
      </tbody></table></div>`
    : `<div class="hint-ink" style="margin-top:12px;">${esc(t("admin.guest.empty"))}</div>`;
  return card(esc(t("admin.guest.title")), `
    <div class="hint-ink">${esc(t("admin.guest.lead"))}</div>
    ${msgHtml(S.guestMsg)}
    <div class="mdl-grid" style="margin-top:12px;">
      <label class="field"><span>${esc(t("admin.guest.label"))}</span>
        <input id="guestLabel" type="text" placeholder="${esc(t("admin.guest.labelPh"))}" autocomplete="off"></label>
      <label class="field"><span>${esc(t("admin.guest.ttl"))}</span>
        <select id="guestTtl">${[1, 6, 24, 72, 168].map((h) =>
          `<option value="${h}" ${h === 24 ? "selected" : ""}>${esc(t("admin.guest.hours", LANG, { n: h }))}</option>`).join("")}</select></label>
    </div>
    <div class="mdl-actions">
      <button class="btn primary" data-act="guest-issue">${icon("plus", { size: 14 })}${esc(t("admin.guest.issue"))}</button>
    </div>
    ${issued}
    <div class="section-title" style="margin-top:16px;">${esc(t("admin.guest.list"))}</div>
    ${rows}`, { hero: true });
}

/* ------------------------------------------------------------------ C2. 邀请凭证（056 US4） */
// 镜像游客令牌的签发/列表/吊销交互；差异：邀请带目标租户与角色，兑换入口是注册页「邀请码」。
function inviteStatusPill(status) {
  const tone = { active: "green", used: "blue", expired: "grey", revoked: "red" }[status] || "grey";
  return pill(esc(t(`admin.invite.status.${status}`)), tone);
}

/** 租户选择：优先用已加载的租户清单（loadTab 顺带取）；取不到就回退手填租户 ID，不阻塞签发 */
function inviteTenantControl() {
  const tenants = Array.isArray(S.tenants) ? S.tenants : [];
  if (!tenants.length) {
    return `<input id="inviteTenant" type="text" spellcheck="false" autocomplete="off" placeholder="${esc(t("admin.invite.tenantPh"))}">`;
  }
  const mine = Store.session && Store.session.tenant ? String(Store.session.tenant.id || "") : "";
  const sel = tenants.some((x) => sameId(x.id, mine)) ? mine : String(tenants[0].id || "");
  return `<select id="inviteTenant">${tenants.map((x) =>
    `<option value="${esc(x.id)}" ${sameId(x.id, sel) ? "selected" : ""}>${esc(x.name || x.id)}</option>`).join("")}</select>`;
}

/** 列表里的租户一栏：清单里有名字就给名字 + ID，没有就只给 ID（不猜名字） */
function inviteTenantCell(tid) {
  const hit = (Array.isArray(S.tenants) ? S.tenants : []).find((x) => sameId(x.id, tid));
  return hit && hit.name
    ? `${esc(hit.name)}<div class="hint mono">${esc(tid)}</div>`
    : `<span class="mono">${esc(nOr(tid))}</span>`;
}

function invitesTab() {
  const list = S.invites || [];
  const issued = S.inviteIssued ? notice(`
    <div class="title">${esc(t("admin.invite.issued"))}</div>
    <div class="mono" style="margin-top:8px;word-break:break-all;">${esc(S.inviteIssued.token || "")}</div>
    <div style="margin-top:8px;"><button class="btn sm" data-act="invite-copy">${icon("clip", { size: 14 })}${esc(t("admin.invite.copy"))}</button></div>
    ${S.inviteIssued.notice ? `<div class="hint" style="margin-top:6px;">${esc(t("admin.invite.serverNote"))}<br>
      <span class="hint-ink">${esc(S.inviteIssued.notice)}</span></div>` : ""}`,
  "warn") : "";
  const rows = list.length ? `<div class="cfg-tblwrap" style="margin-top:12px;"><table class="tbl">
      <thead><tr>
        <th>${esc(t("admin.invite.col.label"))}</th>
        <th>${esc(t("admin.invite.col.tenant"))}</th>
        <th>${esc(t("admin.invite.col.role"))}</th>
        <th>${esc(t("admin.invite.col.created"))}</th>
        <th>${esc(t("admin.invite.col.expires"))}</th>
        <th>${esc(t("admin.invite.col.status"))}</th>
        <th class="r"></th>
      </tr></thead><tbody>
      ${list.map((v) => `<tr>
        <td>${esc(v.label || t("common.none"))}
          ${v.created_by ? `<div class="hint">${esc(t("admin.invite.createdBy"))}: ${esc(v.created_by)}</div>` : ""}</td>
        <td>${inviteTenantCell(v.tenant_id)}</td>
        <td>${pill(esc(roleLabel(v.role)), roleTone(v.role))}</td>
        <td class="mono">${esc(fmtAt(v.created_at))}</td>
        <td class="mono">${esc(fmtAt(v.expires_at))}</td>
        <td>${inviteStatusPill(v.status)}
          ${v.status === "used" && v.redeemed_user_id
            ? `<div class="hint mono">${esc(t("admin.invite.col.user"))}: ${esc(v.redeemed_user_id)}</div>` : ""}</td>
        <td class="r">${v.status === "active"
          ? (sameId(S.inviteRevoke, v.id)
            ? `<button class="btn sm" data-act="invite-revoke-ok" data-id="${esc(v.id)}">${esc(t("admin.invite.revokeConfirm"))}</button>
               <button class="btn sm" data-act="invite-revoke-cancel">${esc(t("common.cancel"))}</button>`
            : `<button class="btn sm" data-act="invite-revoke" data-id="${esc(v.id)}">${esc(t("admin.invite.revoke"))}</button>`)
          : ""}</td>
      </tr>`).join("")}
      </tbody></table></div>`
    : `<div class="hint-ink" style="margin-top:12px;">${esc(t("admin.invite.empty"))}</div>`;
  return card(esc(t("admin.invite.title")), `
    <div class="hint-ink">${esc(t("admin.invite.lead"))}</div>
    ${msgHtml(S.inviteMsg)}
    <div class="mdl-grid" style="margin-top:12px;">
      <label class="field"><span>${esc(t("admin.invite.tenant"))}</span>${inviteTenantControl()}</label>
      <label class="field"><span>${esc(t("admin.invite.role"))}</span>
        <select id="inviteRole">${["member", "tenant_admin"].map((r) =>
          `<option value="${esc(r)}">${esc(roleLabel(r))}</option>`).join("")}</select></label>
      <label class="field"><span>${esc(t("admin.invite.label"))}</span>
        <input id="inviteLabel" type="text" placeholder="${esc(t("admin.invite.labelPh"))}" autocomplete="off"></label>
      <label class="field"><span>${esc(t("admin.invite.ttl"))}</span>
        <select id="inviteTtl">${[1, 6, 24, 72, 168].map((h) =>
          `<option value="${h}" ${h === 24 ? "selected" : ""}>${esc(t("admin.invite.hours", LANG, { n: h }))}</option>`).join("")}</select></label>
    </div>
    <div class="hint" style="margin-top:8px;">${esc(t("admin.invite.tenantHint"))}</div>
    <div class="mdl-actions">
      <button class="btn primary" data-act="invite-issue">${icon("plus", { size: 14 })}${esc(t("admin.invite.issue"))}</button>
    </div>
    ${issued}
    ${S.inviteNote ? `<div class="adm-notes" style="margin-top:10px;">
      <div class="hint">${esc(t("admin.invite.serverNote"))}</div>
      <div class="hint-ink">${esc(S.inviteNote)}</div></div>` : ""}
    <div class="section-title" style="margin-top:16px;">${esc(t("admin.invite.list"))}
      <span class="hint" style="margin-left:8px;">${esc(t("admin.invite.count", LANG, { n: list.length }))}</span></div>
    ${rows}`, { hero: true });
}

function tenantsTab() {
  const list = S.tenants || [];
  if (!list.length) return card(esc(t("admin.tenants.title")), empty(esc(t("admin.tenants.empty")), "", "layers"));
  const head = ["admin.col.name", "admin.col.userCount", "admin.col.taskCount", "admin.col.quota",
    "admin.col.used", "admin.col.lang", "admin.col.enabled", "admin.col.createdAt"]
    .map((k) => `<th>${esc(t(k))}</th>`).join("") + `<th class="r">${esc(t("admin.col.actions"))}</th>`;
  const rows = list.map((x, i) => `<tr>
    <td><label class="field adm-inline"><span class="sr-only">${esc(t("admin.tenants.nameLabel"))}</span>
      <input id="tName-${i}" type="text" value="${esc(x.name || "")}"></label></td>
    <td>${numCell(x.user_count)}</td>
    <td>${numCell(x.task_count)}</td>
    <td><label class="field adm-inline"><span class="sr-only">${esc(t("admin.tenants.quotaLabel"))}</span>
      <input id="tQuota-${i}" class="adm-num" type="number" min="0" step="1" value="${esc(nOr(x.call_quota))}"></label></td>
    <td>${numCell(x.calls_used)}</td>
    <td><label class="field adm-inline"><span class="sr-only">${esc(t("admin.tenants.langLabel"))}</span>
      <select id="tLang-${i}">${langOptions(x.default_lang)}</select></label></td>
    <td>${statePill(x.enabled)}</td>
    <td><span class="mono adm-ts">${esc(fmtAt(x.created_at))}</span></td>
    <td class="r nowrap">
      <button class="btn sm" data-act="tenant-save" data-idx="${i}" data-id="${esc(x.id)}">${esc(t("admin.tenants.save"))}</button>
      ${x.enabled === undefined || x.enabled === null ? ""
        : `<button class="btn sm" data-act="tenant-toggle" data-idx="${i}" data-id="${esc(x.id)}"
             data-on="${x.enabled ? "1" : "0"}">${esc(x.enabled ? t("admin.enabled.off") : t("admin.enabled.on"))}</button>`}
    </td>
  </tr>`).join("");
  return `<div class="stack adm-stack">
    ${card(esc(t("admin.tenants.title")), `
      ${notice(t("admin.tenants.quotaNote"), "dashed")}
      <div class="hint" style="margin-top:8px;">${t("admin.tenants.editHint")}</div>
      <div class="adm-scroll" style="margin-top:12px;"><table class="tbl">
        <thead><tr>${head}</tr></thead><tbody>${rows}</tbody></table></div>`,
      { hero: true, right: pill(esc(t("admin.tenants.sub")), "grey") })}
  </div>`;
}

/* ------------------------------------------------------------------ D. 审计 */
function auditTab() {
  const a = S.audit;
  const acts = a.actions.slice();
  if (a.action && !acts.includes(a.action)) acts.push(a.action);
  const actOpts = [`<option value="">${esc(t("common.all"))}</option>`]
    .concat(acts.map((x) => `<option value="${esc(x)}" ${a.action === x ? "selected" : ""}>${esc(x)}</option>`)).join("");
  const limOpts = LIMITS.map((n) => `<option value="${n}" ${a.limit === n ? "selected" : ""}>${n}</option>`).join("");
  const head = ["admin.col.ts", "admin.col.actor", "admin.col.tenant", "admin.col.action",
    "admin.col.target", "admin.col.result", "admin.col.detail", "admin.col.requestId"]
    .map((k) => `<th>${esc(t(k))}</th>`).join("");
  const rows = a.entries.map((e) => `<tr>
    <td><span class="mono adm-ts">${esc(fmtAt(e.ts))}</span></td>
    <td>${esc(nOr(e.actor))}</td>
    <td class="nowrap">${esc(nOr(e.tenant))}</td>
    <td>${e.action ? tag(e.action) : faint(t("common.none"))}</td>
    <td>${esc(nOr(e.target))}</td>
    <td>${resultPill(e.result)}</td>
    <td>${fmtDetail(e.detail)}</td>
    <td><span class="mono adm-ts">${esc(nOr(e.request_id))}</span></td>
  </tr>`).join("");
  return `<div class="stack adm-stack">
    ${card(esc(t("admin.audit.title")), `
      ${notice(t("admin.audit.note"), "dashed")}
      <div class="row row-gap wrap" style="margin-top:12px;">
        <label class="field adm-inline"><span>${esc(t("admin.audit.filter"))}</span>
          <select id="aAction" data-act="audit-action">${actOpts}</select></label>
        <label class="field adm-inline"><span>${esc(t("admin.audit.limit"))}</span>
          <select id="aLimit" data-act="audit-limit">${limOpts}</select></label>
        <div class="spacer"></div>
        <button class="btn sm" data-act="audit-reload">${icon("refresh", { size: 14 })}${esc(t("admin.audit.reload"))}</button>
      </div>
      <div class="hint" style="margin-top:8px;">${t("admin.audit.actionsHint")}</div>
      ${a.note ? `<div class="adm-notes" style="margin-top:10px;">
        <div class="hint">${esc(t("admin.audit.serverNote"))}</div>
        <div class="hint-ink">${esc(a.note)}</div></div>` : ""}
      <div class="adm-scroll" style="margin-top:12px;">
        ${a.entries.length ? `<table class="tbl">
          <thead><tr>${head}</tr></thead><tbody>${rows}</tbody></table>`
          : empty(esc(t("admin.audit.empty")), "", "history")}
      </div>`,
      { hero: true, right: pill(esc(t("admin.audit.count", LANG, { n: a.entries.length })), "grey") })}
  </div>`;
}

/* ------------------------------------------------------------------ E. 系统设置 */
function settingsTab() {
  const s = S.settings || {};
  const row = (title, desc, ctl) => `<div class="adm-set">
    <div><div class="t">${esc(title)}</div><div class="d">${esc(desc)}</div></div>
    <div class="adm-set-ctl">${ctl}</div></div>`;
  const sw = (field, on, label) => `<button class="switch" role="switch" aria-checked="${on ? "true" : "false"}"
    aria-label="${esc(label)}" data-act="set-toggle" data-field="${field}" data-on="${on ? "1" : "0"}"></button>
    <div class="hint">${esc(on ? t("admin.on") : t("admin.off"))}</div>`;
  return `<div class="stack adm-stack">
    ${card(esc(t("admin.settings.title")), `
      ${notice(esc(t("admin.settings.immediate")), "dashed")}
      <div style="margin-top:14px;">
        ${row(t("admin.set.allowUserConfig"), t("admin.set.allowUserConfig.d"), sw("allow_user_config", !!s.allow_user_config, t("admin.set.allowUserConfig")))}
        ${row(t("admin.set.allowSystemModels"), t("admin.set.allowSystemModels.d"), sw("allow_system_models", !!s.allow_system_models, t("admin.set.allowSystemModels")))}
        ${row(t("admin.set.allowLocalGateway"), t("admin.set.allowLocalGateway.d"), sw("allow_local_gateway", !!s.allow_local_gateway, t("admin.set.allowLocalGateway")))}
        ${row(t("admin.set.defaultLang"), t("admin.set.defaultLang.d"),
          `<select id="sLang" data-act="set-lang">${langOptions(s.default_lang)}</select>`)}
        ${row(t("admin.set.maxUploadMb"), t("admin.set.maxUploadMb.d"),
          `<div class="row row-gap"><input id="sUpload" class="adm-num" type="number" min="0" step="1" value="${esc(nOr(s.max_upload_mb))}">
           <span class="hint">${esc(t("admin.settings.unitMb"))}</span>
           <button class="btn sm" data-act="set-number" data-field="max_upload_mb" data-label="${esc(t("admin.set.maxUploadMb"))}" data-input="sUpload">${esc(t("admin.settings.saveBtn"))}</button></div>`)}
        ${row(t("admin.set.taskConcurrency"), t("admin.set.taskConcurrency.d"),
          `<div class="row row-gap"><input id="sConc" class="adm-num" type="number" min="0" step="1" value="${esc(nOr(s.task_concurrency))}">
           <button class="btn sm" data-act="set-number" data-field="task_concurrency" data-label="${esc(t("admin.set.taskConcurrency"))}" data-input="sConc">${esc(t("admin.settings.saveBtn"))}</button></div>`)}
        ${row(t("admin.set.allowHosts"), t("admin.set.allowHosts.d"),
          `<div style="display:flex;flex-direction:column;gap:7px;width:100%;">
            <textarea id="sHosts" rows="2" style="width:100%;padding:8px 10px;border:1px solid var(--line);border-radius:10px;background:var(--card);color:var(--ink);font-size:12px;">${esc(s.model_url_allowed_hosts || "")}</textarea>
            <div class="hint">${esc(t("admin.set.allowHosts.empty"))}</div>
            <button class="btn sm" data-act="set-hosts" data-label="${esc(t("admin.set.allowHosts"))}">${esc(t("admin.settings.saveBtn"))}</button></div>`)}
      </div>`,
      { hero: true, right: pill(esc(t("admin.settings.sub")), "grey") })}
  </div>`;
}

/* ------------------------------------------------------------------ 事件 */
function formValue(sel) {
  const el = CTX.main.querySelector(sel);
  return el ? String(el.value || "").trim() : "";
}
function modelFormValues() {
  return {
    preset: formValue("#fPreset"),
    base_url: formValue("#fBase"),
    api_key: CTX.main.querySelector("#fKey") ? CTX.main.querySelector("#fKey").value : "",
    models: formValue("#fModels").split(",").map((s) => s.trim()).filter(Boolean),
    fast_model: formValue("#fFast"),
    strong_model: formValue("#fStrong"),
  };
}
const busy = (btn, on) => { if (btn) btn.disabled = on; };

async function onTabOrReload(act, btn) {
  if (act === "tab") { await selectTab(btn.getAttribute("data-tab")); return true; }
  if (act === "reload") {
    const id = btn.getAttribute("data-tab");
    S.err[id] = null;
    if (id === "model") S.model = null;
    if (id === "users") S.users = null;
    if (id === "guests") S.guests = null;
    if (id === "invites") S.invites = null;
    if (id === "tenants") S.tenants = null;
    if (id === "audit") { S.audit.loaded = false; S.audit.entries = []; }
    if (id === "settings") S.settings = null;
    S.tab = id;
    renderBody();
    await loadTab(id);
    if (S.tab === id) renderBody();
    return true;
  }
  return false;
}

async function onModel(act, btn) {
  if (act === "model-import") {
    busy(btn, true);
    setSlot("admModelMsg", null);
    try {
      const r = await adminImportLocal();
      S.model = await adminGetModel();
      renderBody();
      // 056：未知网关 → preset=custom + 空 fast/strong。不猜模型名，明确提示管理员拉取/测试；
      // 服务端 note（含未知网关附注）原文展示，不吞。
      const cfg = (r && r.config) || {};
      const customEmpty = cfg.preset === "custom" && !cfg.fast_model && !cfg.strong_model;
      setSlot("admModelMsg", {
        tone: customEmpty ? "warn" : "ok",
        html: `${esc(t("admin.model.importOk"))}
          ${customEmpty ? `<div style="margin-top:8px;">${notice(esc(t("admin.model.importCustom")), "warn")}</div>` : ""}
          ${r && r.note ? `<div class="hint" style="margin-top:6px;">${esc(t("admin.model.local.note"))}<br>
            <span class="hint-ink">${esc(r.note)}</span></div>` : ""}`,
      });
    } catch (e) {
      // 服务端 message 已本地化（且经 redact()），原样展示，不自己改写
      setSlot("admModelMsg", { tone: "bad", html: `${esc(t("admin.err", LANG, { v: errText(e) }))}
        ${e instanceof ApiError && e.requestId ? `<div class="hint" style="margin-top:6px;">${esc(t("admin.rid", LANG, { v: e.requestId }))}</div>` : ""}` });
    } finally { busy(btn, false); }
    return true;
  }
  if (act === "model-save") {
    const f = modelFormValues();
    if (!f.fast_model) { setSlot("admModelMsg", { tone: "bad", html: esc(t("admin.model.f.needFast")) }); return true; }
    if (!f.strong_model) { setSlot("admModelMsg", { tone: "bad", html: esc(t("admin.model.f.needStrong")) }); return true; }
    busy(btn, true);
    const payload = { preset: f.preset, fast_model: f.fast_model, strong_model: f.strong_model };
    if (f.base_url) payload.base_url = f.base_url;
    if (f.api_key) payload.api_key = f.api_key;          // 留空 = 省略 = 服务端沿用已存值（契约 §7.3）
    if (f.models.length) payload.models = f.models;
    try {
      await adminSaveModel(payload);
      S.model = await adminGetModel();
      renderBody();
      setMsg("ok", esc(t("admin.model.saveOk")));
    } catch (e) {
      setSlot("admModelMsg", { tone: "bad", html: `${esc(t("admin.err", LANG, { v: errText(e) }))}
        ${e instanceof ApiError && e.requestId ? `<div class="hint" style="margin-top:6px;">${esc(t("admin.rid", LANG, { v: e.requestId }))}</div>` : ""}` });
    } finally { busy(btn, false); }
    return true;
  }
  if (act === "model-profile-test") {
    const id = btn.getAttribute("data-id") || "";
    busy(btn, true);
    try {
      const r = await testModelProfile(id);
      S.model = await adminGetModel();
      renderBody();
      const detail = ((r && r.models) || []).map((m) => m.ok
        ? `${esc(m.model)}: ✓${m.latency_ms != null ? ` ${esc(String(m.latency_ms))}ms` : ""}`
        : `${esc(m.model)}: ✗ ${esc(m.error_code || "")} ${esc(String(m.error || m.note || "").slice(0, 180))}`
      ).join("<br>");
      setMsg(r && r.ok ? "ok" : "bad",
        `${esc((r && (r.note || r.error)) || t("admin.model.profileUnverified"))}${detail ? `<div class="hint" style="margin-top:6px;">${detail}</div>` : ""}`);
    } catch (e) {
      setSlot("admModelMsg", { tone: "bad", html: errNote(e) });
    } finally { busy(btn, false); }
    return true;
  }
  if (act === "model-profile-activate") {
    const id = btn.getAttribute("data-id") || "";
    busy(btn, true);
    try {
      await activateModelProfile(id);
      S.model = await adminGetModel();
      renderBody();
      setMsg("ok", esc(t("admin.model.profileDefault")));
    } catch (e) {
      setSlot("admModelMsg", { tone: "bad", html: errNote(e) });
    } finally { busy(btn, false); }
    return true;
  }
  if (act === "vault-backup") {
    // 备注留空就用默认备注（与后端 `body.get("note") or "管理员手动备份"` 的口径一致）
    const input = CTX.main.querySelector("#vaultNote");
    const note = ((input && input.value) || "").trim() || t("admin.vault.noteDefault");
    S.vaultNote = note;
    const label = btn.querySelector("[data-label]");
    busy(btn, true);
    if (label) label.textContent = t("admin.vault.backingUp");   // 进行中态：换字而不是删图标
    setVaultMsg(null);
    try {
      const res = await adminBackupVault(note);
      const b = (res && res.backup) || {};
      S.model = await adminGetModel();                            // 重新拉状态：清单/备份数/指纹都要刷新
      renderBody();
      const files = (Array.isArray(b.files) ? b.files : []).join(", ");
      setVaultMsg({
        tone: b.key_included === false ? "warn" : "ok",
        // 文案里带 <b>，所以只对插值做 esc，不能整串 esc（否则标签会被当文本显示）
        html: `${t("admin.vault.backupOk", LANG, { name: esc(b.name || ""), files: esc(files || t("common.none")) })}
          ${b.key_included === false ? `<div class="hint" style="margin-top:6px;">${esc(t("admin.vault.backupNoKey"))}</div>` : ""}`,
      });
    } catch (e) {
      // 失败不吞：服务端本地化 message + code/status/request_id 一起显示
      setVaultMsg({ tone: "bad", html: errNote(e) });
    } finally {
      busy(btn, false);
      if (label) label.textContent = t("admin.vault.backupBtn");
    }
    return true;
  }
  if (act === "model-test") {
    const f = modelFormValues();
    const sys = (S.model && S.model.system) || {};
    const model = f.fast_model || sys.fast_model || "";
    if (!model) { setSlot("admTestMsg", { tone: "bad", html: esc(t("admin.model.testNeedModel")) }); return true; }
    busy(btn, true);
    setSlot("admTestMsg", { tone: "", html: esc(t("admin.model.testing")) });
    const payload = { preset: f.preset, model };
    if (f.base_url) payload.base_url = f.base_url;
    if (f.api_key) payload.api_key = f.api_key;
    try {
      const r = await adminTestModel(payload);
      S.testMsg = r && r.ok
        ? { tone: "ok", html: t("admin.model.testOk", LANG, { model: esc(r.model || model), ms: esc(nOr(r.latency_ms)), reply: esc(r.reply || "") }) }
        : { tone: "bad", html: t("admin.model.testFail", LANG, { v: esc((r && (r.error || r.error_code)) || "") }) };
      setSlot("admTestMsg", S.testMsg);
    } catch (e) {
      S.testMsg = { tone: "bad", html: `${esc(t("admin.model.testFail", LANG, { v: errText(e) }))}
        ${e instanceof ApiError && e.requestId ? `<div class="hint" style="margin-top:6px;">${esc(t("admin.rid", LANG, { v: e.requestId }))}</div>` : ""}` };
      setSlot("admTestMsg", S.testMsg);
    } finally { busy(btn, false); }
    return true;
  }
  return false;
}

async function onUsers(act, btn) {
  if (act === "user-create") {
    const username = formValue("#nUsername"), password = CTX.main.querySelector("#nPassword") ? CTX.main.querySelector("#nPassword").value : "";
    if (!username) { setMsg("bad", esc(t("admin.users.needUser"))); return true; }
    if (!password) { setMsg("bad", esc(t("admin.users.needPass"))); return true; }
    const payload = { username, password };
    const dn = formValue("#nDisplay"), tid = formValue("#nTenant");
    if (dn) payload.display_name = dn;
    if (formValue("#nRole")) payload.role = formValue("#nRole");
    if (tid) payload.tenant_id = tid;
    busy(btn, true);
    try {
      await adminCreateUser(payload);
      S.users = await adminListUsers();
      renderBody();
      setMsg("ok", esc(t("admin.users.createOk", LANG, { name: username })));
    } catch (e) { setMsg("bad", errNote(e)); } finally { busy(btn, false); }
    return true;
  }
  if (act === "user-toggle") {
    const id = btn.getAttribute("data-id");
    const on = btn.getAttribute("data-on") === "1";
    busy(btn, true);
    try {
      await adminUpdateUser(id, { enabled: on ? 0 : 1 });   // 库里是 INTEGER，服务端也接受布尔
      S.users = await adminListUsers();
      renderBody();
      setMsg("ok", esc(t("admin.saved")));
    } catch (e) { setMsg("bad", errNote(e)); } finally { busy(btn, false); }
    return true;
  }
  if (act === "user-edit") {
    const id = btn.getAttribute("data-id");
    S.editor = sameId(S.editor, id) ? null : id;
    S.userMsg = null;
    renderBody();
    return true;
  }
  if (act === "user-save") {
    const id = btn.getAttribute("data-id");
    const cur = (S.users || []).find((x) => sameId(x.id, id)) || {};
    const patch = {};
    const role = formValue("#uRole"), lang = formValue("#uLang");
    const disp = CTX.main.querySelector("#uDisplay") ? CTX.main.querySelector("#uDisplay").value : "";
    const pass = CTX.main.querySelector("#uPass") ? CTX.main.querySelector("#uPass").value : "";
    if (role && role !== cur.role) patch.role = role;
    if (lang && lang !== cur.lang) patch.lang = lang;
    if (disp !== (cur.display_name || "")) patch.display_name = disp;
    if (pass) patch.password = pass;
    // 056 US4：每用户配额（非负整数，0=不限）。与租户配额同口径：先本地拦非法值，只提交改动过的字段
    const storageRaw = formValue("#uStorage");
    if (storageRaw !== "") {
      const storage = Number(storageRaw);
      if (!Number.isInteger(storage) || storage < 0) { setSlot("admUserMsg", { tone: "bad", html: esc(t("admin.users.quotaBad")) }); return true; }
      if (storage !== Number(cur.storage_quota_bytes || 0)) patch.storage_quota_bytes = storage;
    }
    const maxTasksRaw = formValue("#uMaxTasks");
    if (maxTasksRaw !== "") {
      const maxTasks = Number(maxTasksRaw);
      if (!Number.isInteger(maxTasks) || maxTasks < 0) { setSlot("admUserMsg", { tone: "bad", html: esc(t("admin.users.quotaBad")) }); return true; }
      if (maxTasks !== Number(cur.max_running_tasks || 0)) patch.max_running_tasks = maxTasks;
    }
    if (!Object.keys(patch).length) { setSlot("admUserMsg", { tone: "", html: esc(t("admin.noChange")) }); return true; }
    busy(btn, true);
    try {
      await adminUpdateUser(id, patch);
      S.users = await adminListUsers();
      S.editor = null;
      renderBody();
      setMsg("ok", esc(t("admin.users.savedOk", LANG, { name: cur.username || id })));
    } catch (e) { setSlot("admUserMsg", { tone: "bad", html: errNote(e) }); } finally { busy(btn, false); }
    return true;
  }
  return false;
}

async function onTenants(act, btn) {
  if (act === "tenant-toggle") {
    const id = btn.getAttribute("data-id");
    const on = btn.getAttribute("data-on") === "1";
    busy(btn, true);
    try {
      await adminUpdateTenant(id, { enabled: on ? 0 : 1 });     // 库里是 INTEGER，服务端也接受布尔
      S.tenants = await adminListTenants();
      renderBody();
      setMsg("ok", esc(t("admin.saved")));
    } catch (e) { setMsg("bad", errNote(e)); } finally { busy(btn, false); }
    return true;
  }
  if (act !== "tenant-save") return false;
  const i = btn.getAttribute("data-idx");
  const id = btn.getAttribute("data-id");
  const cur = (S.tenants || [])[Number(i)] || {};
  const patch = {};
  const name = formValue(`#tName-${i}`);
  if (name && name !== cur.name) patch.name = name;
  const quotaRaw = formValue(`#tQuota-${i}`);
  if (quotaRaw !== "") {
    const quota = Number(quotaRaw);
    // 负数/非整数：服务端会 400（call_quota 必须是非负整数），先在本地拦下并说明理由
    if (!Number.isInteger(quota) || quota < 0) { setMsg("bad", esc(t("admin.tenants.quotaBad"))); return true; }
    if (quota !== cur.call_quota) patch.call_quota = quota;
  }
  const lang = formValue(`#tLang-${i}`);
  if (lang && lang !== cur.default_lang) patch.default_lang = lang;
  if (!Object.keys(patch).length) { setMsg("", esc(t("admin.noChange"))); return true; }
  busy(btn, true);
  try {
    await adminUpdateTenant(id, patch);
    S.tenants = await adminListTenants();
    renderBody();
    setMsg("ok", esc(t("admin.tenants.savedOk", LANG, { name: name || cur.name || id })));
  } catch (e) { setMsg("bad", errNote(e)); } finally { busy(btn, false); }
  return true;
}

async function onSettings(act, btn) {
  if (act === "set-toggle") {
    const field = btn.getAttribute("data-field");
    const on = btn.getAttribute("data-on") === "1";
    const label = t({ allow_user_config: "admin.set.allowUserConfig", allow_system_models: "admin.set.allowSystemModels", allow_local_gateway: "admin.set.allowLocalGateway" }[field] || "admin.settings.title");
    busy(btn, true);
    try {
      await adminSaveSettings({ [field]: !on });
      S.settings = unwrapSettings(await adminGetSettings());
      renderBody();
      setMsg("ok", esc(t("admin.settings.savedOk", LANG, { field: label })));
    } catch (e) { setMsg("bad", errNote(e)); } finally { busy(btn, false); }
    return true;
  }
  if (act === "set-number") {
    const field = btn.getAttribute("data-field");
    const label = btn.getAttribute("data-label") || field;
    const input = CTX.main.querySelector(`#${btn.getAttribute("data-input")}`);
    const v = Number(input ? input.value : NaN);
    if (!Number.isInteger(v) || v < 0) { setMsg("bad", esc(t("admin.settings.rangeBad"))); return true; }
    busy(btn, true);
    try {
      await adminSaveSettings({ [field]: v });
      S.settings = unwrapSettings(await adminGetSettings());
      renderBody();
      setMsg("ok", esc(t("admin.settings.savedOk", LANG, { field: label })));
    } catch (e) { setMsg("bad", errNote(e)); } finally { busy(btn, false); }
    return true;
  }
  if (act === "set-hosts") {
    const label = btn.getAttribute("data-label") || "model_url_allowed_hosts";
    const input = CTX.main.querySelector("#sHosts");
    const value = input ? String(input.value || "").trim() : "";
    busy(btn, true);
    try {
      await adminSaveSettings({ model_url_allowed_hosts: value });
      S.settings = unwrapSettings(await adminGetSettings());
      renderBody();
      setMsg("ok", esc(t("admin.settings.savedOk", LANG, { field: label })));
    } catch (e) { setMsg("bad", errNote(e)); } finally { busy(btn, false); }
    return true;
  }
  return false;
}

async function onGuests(act, btn) {
  if (act === "guest-issue") {
    const labelEl = CTX.main.querySelector("#guestLabel");
    const ttlEl = CTX.main.querySelector("#guestTtl");
    const label = ((labelEl && labelEl.value) || "").trim();
    const ttl = Number((ttlEl && ttlEl.value) || 24) || 24;
    busy(btn, true);
    S.guestMsg = null;
    try {
      const res = await adminCreateGuestToken(label, ttl);
      S.guestIssued = res;
      S.guests = await adminListGuestTokens();
      renderBody();
      setMsg("ok", esc(t("admin.guest.issuedOk")));
    } catch (e) {
      S.guestMsg = { tone: "bad", html: errNote(e) };
      renderBody();
    } finally { busy(btn, false); }
    return true;
  }
  if (act === "guest-copy") {
    const link = new URL((S.guestIssued && S.guestIssued.login_url) || "", location.origin).href;
    try {
      await navigator.clipboard.writeText(link);
      setMsg("ok", esc(t("admin.guest.copied")));
    } catch {
      setMsg("warn", `<span class="mono">${esc(link)}</span>`);
    }
    return true;
  }
  if (act === "guest-revoke") { S.guestRevoke = btn.getAttribute("data-id") || ""; renderBody(); return true; }
  if (act === "guest-revoke-cancel") { S.guestRevoke = ""; renderBody(); return true; }
  if (act === "guest-revoke-ok") {
    const id = btn.getAttribute("data-id") || "";
    busy(btn, true);
    try {
      await adminRevokeGuestToken(id);
      S.guestRevoke = "";
      S.guests = await adminListGuestTokens();
      renderBody();
      setMsg("ok", esc(t("admin.guest.revoke")));
    } catch (e) {
      S.guestMsg = { tone: "bad", html: errNote(e) };
      renderBody();
    } finally { busy(btn, false); }
    return true;
  }
  return false;
}

/** 邀请列表取数：api.js 整包返回 {invites, note}；两种形状都认（数组也接受） */
async function reloadInvites() {
  const d = await adminListInvites();
  S.invites = Array.isArray(d) ? d : (d.invites || []);
  S.inviteNote = (d && typeof d.note === "string") ? d.note : "";
}

async function onInvites(act, btn) {
  if (act === "invite-issue") {
    const label = formValue("#inviteLabel");
    const tenant = formValue("#inviteTenant");
    const role = formValue("#inviteRole") || "member";
    const hours = Number(formValue("#inviteTtl")) || 24;
    const payload = { role, expires_hours: hours };
    if (label) payload.label = label;
    if (tenant) payload.tenant_id = tenant;   // 留空 = 服务端落到管理员自己的租户
    busy(btn, true);
    S.inviteMsg = null;
    try {
      const res = await adminIssueInvite(payload);
      S.inviteIssued = res;                   // 完整 token 只留在本次页面生命周期
      await reloadInvites();
      renderBody();
      setMsg("ok", esc(t("admin.invite.issuedOk")));
    } catch (e) {
      S.inviteMsg = { tone: "bad", html: errNote(e) };
      renderBody();
    } finally { busy(btn, false); }
    return true;
  }
  if (act === "invite-copy") {
    const token = (S.inviteIssued && S.inviteIssued.token) || "";
    try {
      await navigator.clipboard.writeText(token);
      setMsg("ok", esc(t("admin.invite.copied")));
    } catch {
      setMsg("warn", `<span class="mono">${esc(token)}</span>`);
    }
    return true;
  }
  if (act === "invite-revoke") { S.inviteRevoke = btn.getAttribute("data-id") || ""; renderBody(); return true; }
  if (act === "invite-revoke-cancel") { S.inviteRevoke = ""; renderBody(); return true; }
  if (act === "invite-revoke-ok") {
    const id = btn.getAttribute("data-id") || "";
    busy(btn, true);
    try {
      await adminRevokeInvite(id);
      S.inviteRevoke = "";
      await reloadInvites();
      renderBody();
      setMsg("ok", esc(t("admin.invite.revoke")));
    } catch (e) {
      S.inviteMsg = { tone: "bad", html: errNote(e) };
      renderBody();
    } finally { busy(btn, false); }
    return true;
  }
  return false;
}

function bind() {
  CTX.main.onclick = async (ev) => {
    const btn = ev.target.closest("[data-act]");
    if (!btn || !CTX.main.contains(btn)) return;
    const act = btn.getAttribute("data-act");
    if (act === "reboot") { busy(btn, true); await mount({ view, active: "admin.html" }); return; }
    if (await onTabOrReload(act, btn)) return;
    if (await onModel(act, btn)) return;
    if (await onUsers(act, btn)) return;
    if (await onGuests(act, btn)) return;
    if (await onInvites(act, btn)) return;
    if (await onTenants(act, btn)) return;
    if (await onSettings(act, btn)) return;
  };
  CTX.main.onchange = async (ev) => {
    const el = ev.target.closest("[data-act]");
    if (!el || !CTX.main.contains(el)) return;
    const act = el.getAttribute("data-act");
    if (act === "audit-limit") { S.audit.limit = Number(el.value) || 100; await reloadAudit(); }
    else if (act === "audit-action") { S.audit.action = el.value; await reloadAudit(); }
    else if (act === "model-preset") {
      // 换预设只更新说明块：不改写表单里已填的 base_url / API Key（避免静默覆盖管理员的输入）
      const note = CTX.main.querySelector("#fPresetNote");
      if (note) note.innerHTML = presetNoteHtml(presetById(presetList(S.model).items, el.value));
    }
    else if (act === "set-lang") { await saveSettingField("default_lang", el.value, t("admin.set.defaultLang")); }
  };
}
async function reloadAudit() {
  S.err.audit = null;
  try { await loadAudit(); } catch (e) { S.err.audit = e; S.audit.loaded = false; }
  if (S.tab === "audit") renderBody();
}
async function saveSettingField(field, value, label) {
  try {
    await adminSaveSettings({ [field]: value });
    S.settings = unwrapSettings(await adminGetSettings());
    renderBody();
    setMsg("ok", esc(t("admin.settings.savedOk", LANG, { field: label })));
  } catch (e) {
    setMsg("bad", errNote(e));
    if (S.settings) renderBody();               // 失败就把控件回滚到服务端真值
  }
}

/* ------------------------------------------------------------------ 视图 */
export async function view(ctx) {
  CTX = ctx;
  S = freshState();
  ctx.setTitle(t("admin.title"), t("admin.sub"));

  // 第一关：模式。dev/demo 都没有 /api/admin/*，此时画数据视窗等于骗人。
  if (!canWrite()) { renderModeGate(); bind(); return; }
  // 第二关：登录态。api 模式下 session 拉不到（401/过期）时也说清楚。
  if (!Store.session) { renderRoleGate("anon"); bind(); return; }
  // 第三关：权限。只认服务端自报的能力位（页面不自己推导角色）。
  if (!Store.session?.capabilities?.admin) { renderRoleGate("role"); bind(); return; }

  renderShell();
  bind();
  await selectTab("model");
}
