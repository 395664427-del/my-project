/* ============================================================================
   技能包工作流 · Playbook Studio（030 设计页）
   - 三种模式：确定性流程 / Agent 动态业务流 / 知识库 + 工具
   - 中心：分层 SVG DAG（复用 023 flow.css 的 fnode/fedge 语言）
   - 右栏：检查器（解释 / 修改 / 校验 / 数据集 / 工具）
   - 设计原型：演示数据，不接执行器。
   ========================================================================== */
import { t, registerDict } from "../i18n.js?v=20261028a";
import { icon, esc } from "../ui.js";
import {
  listPlaybooks, getPlaybook, getVersions, validatePlaybook,
  startHarness, getHarnessJob, applyHarnessJob, cancelHarnessJob,
} from "./playbook/api.js?v=20261104h";

registerDict({
  zh: {
    "pb.title": "技能包工作流",
    "pb.sub": "处理逻辑 · 工具调用 · 判断与决策 · 知识库 / 数据集验证",
    "pb.verify": "验证",
    "pb.trial": "试跑",
    "pb.dataset": "数据集评测",
    "pb.publish": "发布",
    "pb.generate": "从文档/视频生成工作流",
    "pb.packs": "技能包",
    "pb.knowledge": "知识源",
    "pb.docs": "文档",
    "pb.videos": "视频",
    "pb.chunks": "索引片段",
    "pb.inspector": "检查器",
    "pb.mode.pipeline": "确定性流程",
    "pb.mode.agent": "Agent 动态",
    "pb.mode.knowledge": "知识库 + 工具",
    "pb.tab.explain": "解释",
    "pb.tab.edit": "修改",
    "pb.tab.validate": "校验",
    "pb.tab.dataset": "数据集",
    "pb.tab.tools": "工具",
    "pb.tab.version": "版本",
    "pb.why": "为什么现在做",
    "pb.done": "做完的标准",
    "pb.fail": "失败怎么办",
    "pb.runAll": "运行全部 12 段",
    "pb.preview": "预览 diff",
    "pb.apply": "应用并重跑校验",
    "pb.proto": "设计原型 · 示例数据 · 未接执行器",
    "pb.pipelineNote": "确定性管线：测量收口，confirmed 只能来自测量 / 证据路径。",
    "pb.agentNote": "Agent 动态业务流：计划、工具、知识检索在运行时组合；bounded replan ≤3。",
    "pb.knowledgeNote": "知识库 + 工具：文档/视频建索引，检索后生成草稿流程并匹配工具。",
    "pb.datasetHint": "正/负/边界样本批量跑；没有 GT 只能标未验证。",
    "pb.toolHint": "按问题/场景/能力匹配工具；未注册工具不给“假节点”。",

    /* harness（真实模式）：阶段 / 状态行 / 补丁面板 / 错误码 */
    "pb.stage.read_ir": "读取 IR",
    "pb.stage.generate_patch": "生成补丁",
    "pb.stage.validate": "校验",
    "pb.stage.dry_run": "dry-run",
    "pb.stage.diff": "diff",
    "pb.agent.idle": "Agent 空闲 · 当前 {v} · 发送指令后后台迭代",
    "pb.agent.running": "Agent 后台迭代中 · {done}/{total} · {stage} · 不阻塞切版本",
    "pb.agent.runningNoSteps": "Agent 后台迭代中 · 等待后端返回阶段 · 不阻塞切版本",
    "pb.agent.patch": "补丁已生成 · {n} 条修改 · 切到「修改」查看 diff",
    "pb.agent.patchHere": "补丁已生成 · {n} 条修改 · 待确认应用",
    "pb.agent.noop": "没有解析出可应用的修改 · 不写“已修改”",
    "pb.agent.error": "失败：{msg}",
    "pb.agent.canceled": "已取消作业 · 指令已保留",
    "pb.agent.applying": "应用中… 提交补丁并产出新版本",
    "pb.agent.applied": "已应用 {v} · 画布已刷新",
    "pb.agent.openEdit": "查看补丁",
    "pb.agent.retry": "重试",
    "pb.agent.cancel": "取消",
    "pb.agent.otherFlow": "（作业属于 {flow}）",
    "pb.agent.nonblocking": "不阻塞切版本 / 看别的节点",
    "pb.agent.statusIdle": "空闲",
    "pb.agent.statusRunning": "运行中",
    "pb.agent.statusPatch": "待确认",
    "pb.agent.statusError": "错误",
    "pb.agent.statusCanceled": "已取消",
    "pb.agent.statusApplying": "应用中",
    "pb.agent.statusApplied": "已应用",
    "pb.version.hint": "切换版本只影响查看；未应用的补丁会保留，不会因切版本/切包重新生成。",
    "pb.version.job": "Agent 后台作业",
    "pb.version.noJob": "本次会话还没有 harness 作业。",
    "pb.version.autoCopy": "harness 自动创建的租户草稿（内置只读，副本读接口仍优先内置）",
    "pb.version.harnessBase": "harness 作业的当前草稿基准",
    "pb.version.harnessBaseShort": "harness 基准",
    "pb.version.shadowed": "该 flow_id 与内置同名：读接口仍优先返回内置版本，刷新页面会回到内置 IR；本次应用结果以 apply 响应为准（不会假装已持久化）。",
    "pb.version.unreadable": "该版本暂不可读（内置同名副本：读接口优先返回内置版本）",
    "pb.version.current": "当前 {v} · {status}",
    "pb.edit.running": "Agent 后台迭代中… 读取 IR → 生成补丁 → 校验 → dry-run → diff",
    "pb.edit.waiting": "已提交指令，等待后端返回作业…",
    "pb.edit.failed": "生成补丁失败",
    "pb.edit.summary": "摘要",
    "pb.edit.ops": "待应用的修改 · {n} 条",
    "pb.edit.diff": "语义 diff",
    "pb.edit.risk": "高风险改动（点“应用”即确认，后端会写审计）",
    "pb.edit.issues": "校验问题",
    "pb.edit.errors": "{n} 阻断",
    "pb.edit.warnings": "{n} 警告",
    "pb.edit.applyBusy": "应用中…",
    "pb.edit.cancel": "取消作业",
    "pb.edit.retry": "重试（同一指令）",
    "pb.edit.canceled": "作业已取消；这句话保留着，可原样重试。",
    "pb.edit.noop": "后端返回的 ops 为空：没有解析出可应用的修改，不写“已修改”。",
    "pb.edit.hint": "聊天改的是 IR，不是代码；Agent 在后台生成补丁，应用前先看语义 diff，应用后自动校验。",
    "pb.edit.otherFlow": "这是 {flow} 的未应用补丁；当前查看的是另一条流程。",
    "pb.edit.applyFailed": "应用失败：{msg}",
    "pb.edit.applied": "harness 应用补丁",
    "pb.edit.base": "基于 v{v}",
    "pb.edit.proposed": "候选 v{v}",
    "pb.edit.empty": "还没有 harness 作业 · 在下方输入一句修改指令（例：把最后的报告步骤改成需要人工确认）",
    "pb.edit.noFlow": "当前没有可改的真实流程（API 不可用或未选包）。",
    "pb.cancelConfirm": "作业仍在运行，确定取消？已开始的模型调用费用不会退回。",
    "pb.composer.scope": "当前流程",
    "pb.composer.scopeTitle": "补丁范围：当前 Playbook（scope=flow）",
    "pb.composer.modelDefault": "模型：默认",
    "pb.composer.modelTitle": "模型档案未接入本页（由租户默认档案决定）",
    "pb.composer.ph": "描述你想修改的流程，例：把最后的报告步骤改成需要人工确认",
    "pb.composer.send": "发送",
    "pb.composer.attach": "上下文附件未接入",
    "pb.composer.voice": "语音输入未接入",
    "pb.op.rename": "重命名",
    "pb.op.set": "设置",
    "pb.op.add": "新增",
    "pb.op.remove": "删除",
    "pb.op.reorder": "重排",
    "pb.field.checkpoint": "人工确认",
    "pb.field.label": "显示名",
    "pb.field.when": "执行条件",
    "pb.field.order": "执行顺序",
    "pb.field.layer": "层级",
    "pb.field.operator": "执行者",
    "pb.field.model_tier": "模型档位",
    "pb.field.model_max_calls": "最大调用",
    "pb.field.model_max_frames": "最大帧数",
    "pb.field.acceptance": "验收标准",
    "pb.field.rationale": "理由",
    "pb.field.on_failure_action": "失败处置",
    "pb.field.params": "参数",
    "pb.err.model_not_configured": "未配置模型，无法用自然语言改流程；到模型页配置后再试。",
    "pb.err.invalid_patch": "补丁非法，后端已整批拒绝（绝不半应用）。",
    "pb.err.playbook_stale_draft": "版本已被修改（或正在看旧版）；刷新到最新草稿后重新生成补丁。",
    "pb.err.job_in_flight": "同一流程已有未完成的作业，先完成或取消它。",
    "pb.err.rate_limited": "请求过于频繁（模型调用限流），稍后再试。",
    "pb.err.model_error": "模型网关失败，作业未产出补丁。",
    "pb.err.forbidden": "当前账号没有改流程的权限。",
    "pb.err.not_found": "流程或作业不存在（或不属于当前账号）。",
    "pb.err.timeout": "30 秒内未完成；作业可能仍在后台运行，可重试或稍后查看。",
    "pb.err.network": "网络请求失败。",
    "pb.err.job_not_applicable": "作业不可应用：基础版本已过期或状态不对。",
    "pb.err.job_expired": "作业已过期。",
    "pb.err.job_already_applied": "该作业已应用过；想再改一版请重新生成补丁。",
    "pb.err.high_risk_confirmation_required": "命中高风险改动，需要显式确认后才能应用。",
    "pb.err.precondition_required": "缺少 If-Match 语义哈希，无法安全应用。",
    "pb.err.job_not_cancellable": "作业已结束，无法取消。",
    "pb.err.version_not_increasing": "新版本号必须大于当前最大版本。",
    "pb.err.version_mismatch": "版本号与作业候选版本不一致。",
    "pb.err.invalid_input": "请求参数不合法。",
    "pb.err.invalid_response": "后端返回的作业信封无法解析。",
  },
  en: {
    "pb.title": "Skill workflow",
    "pb.sub": "Logic · tools · judgement · knowledge base / dataset validation",
    "pb.verify": "Validate",
    "pb.trial": "Dry run",
    "pb.dataset": "Dataset eval",
    "pb.publish": "Publish",
    "pb.generate": "Generate from docs/videos",
    "pb.packs": "Skill packs",
    "pb.knowledge": "Knowledge",
    "pb.docs": "Docs",
    "pb.videos": "Videos",
    "pb.chunks": "Chunks",
    "pb.inspector": "Inspector",
    "pb.mode.pipeline": "Deterministic",
    "pb.mode.agent": "Agent dynamic",
    "pb.mode.knowledge": "Knowledge + tools",
    "pb.tab.explain": "Explain",
    "pb.tab.edit": "Edit",
    "pb.tab.validate": "Validate",
    "pb.tab.dataset": "Dataset",
    "pb.tab.tools": "Tools",
    "pb.tab.version": "Versions",
    "pb.why": "Why now",
    "pb.done": "Done when",
    "pb.fail": "On failure",
    "pb.runAll": "Run all 12 clips",
    "pb.preview": "Preview diff",
    "pb.apply": "Apply & re-check",
    "pb.proto": "Design prototype · sample data · no executor",
    "pb.pipelineNote": "Deterministic pipeline: measurement closes the claim; confirmed only from measurement/evidence.",
    "pb.agentNote": "Agent dynamic flow: plan, tools and knowledge retrieval composed at runtime; bounded replan ≤3.",
    "pb.knowledgeNote": "Knowledge + tools: index docs/videos, retrieve, then draft the flow and match tools.",
    "pb.datasetHint": "Run positive/hard-negative/edge clips in batch; without GT it stays unverified.",
    "pb.toolHint": "Match tools by question/scene/capability; unregistered tools never become fake nodes.",

    /* harness (real mode): stages / status line / patch panel / error codes */
    "pb.stage.read_ir": "Read IR",
    "pb.stage.generate_patch": "Generate patch",
    "pb.stage.validate": "Validate",
    "pb.stage.dry_run": "Dry run",
    "pb.stage.diff": "Diff",
    "pb.agent.idle": "Agent idle · {v} · send an instruction to iterate in the background",
    "pb.agent.running": "Agent running · {done}/{total} · {stage} · switching versions is non-blocking",
    "pb.agent.runningNoSteps": "Agent running · waiting for backend stages · switching versions is non-blocking",
    "pb.agent.patch": "Patch ready · {n} change(s) · open Edit to inspect the diff",
    "pb.agent.patchHere": "Patch ready · {n} change(s) · awaiting confirmation",
    "pb.agent.noop": "No applicable change derived · not reported as modified",
    "pb.agent.error": "Failed: {msg}",
    "pb.agent.canceled": "Job canceled · instruction kept",
    "pb.agent.applying": "Applying… committing the patch and creating a version",
    "pb.agent.applied": "Applied {v} · canvas refreshed",
    "pb.agent.openEdit": "View patch",
    "pb.agent.retry": "Retry",
    "pb.agent.cancel": "Cancel",
    "pb.agent.otherFlow": " (job belongs to {flow})",
    "pb.agent.nonblocking": "switching versions or inspecting other nodes is non-blocking",
    "pb.agent.statusIdle": "Idle",
    "pb.agent.statusRunning": "Running",
    "pb.agent.statusPatch": "Patch ready",
    "pb.agent.statusError": "Error",
    "pb.agent.statusCanceled": "Canceled",
    "pb.agent.statusApplying": "Applying",
    "pb.agent.statusApplied": "Applied",
    "pb.version.hint": "Switching versions only changes the view; an unapplied patch is kept and is never regenerated by switching.",
    "pb.version.job": "Agent background job",
    "pb.version.noJob": "No harness job in this session yet.",
    "pb.version.autoCopy": "Tenant draft auto-created by harness (builtin stays read-only; reads still prefer builtin)",
    "pb.version.harnessBase": "Current draft base of the harness job",
    "pb.version.harnessBaseShort": "harness base",
    "pb.version.shadowed": "This flow_id equals a builtin Playbook: the read endpoint still prefers the builtin version, so a page reload shows the builtin IR again. The applied result is taken from the apply response (we do not pretend it was persisted).",
    "pb.version.unreadable": "This version is not readable yet (builtin shadow: reads prefer the builtin version)",
    "pb.version.current": "Now {v} · {status}",
    "pb.edit.running": "Agent running in the background… read IR → generate patch → validate → dry-run → diff",
    "pb.edit.waiting": "Instruction submitted; waiting for the job envelope…",
    "pb.edit.failed": "Patch generation failed",
    "pb.edit.summary": "Summary",
    "pb.edit.ops": "Pending changes · {n}",
    "pb.edit.diff": "Semantic diff",
    "pb.edit.risk": "High-risk changes (clicking Apply confirms them; backend writes an audit record)",
    "pb.edit.issues": "Validation issues",
    "pb.edit.errors": "{n} blocking",
    "pb.edit.warnings": "{n} warning(s)",
    "pb.edit.applyBusy": "Applying…",
    "pb.edit.cancel": "Cancel job",
    "pb.edit.retry": "Retry (same instruction)",
    "pb.edit.canceled": "Job canceled; the instruction is kept so you can resend it.",
    "pb.edit.noop": "Backend returned empty ops: no applicable change was derived; not reported as modified.",
    "pb.edit.hint": "Chat edits the IR, not code; the agent generates a patch in the background, you inspect the semantic diff before applying, and validation re-runs after.",
    "pb.edit.otherFlow": "This is an unapplied patch for {flow}; you are viewing another flow.",
    "pb.edit.applyFailed": "Apply failed: {msg}",
    "pb.edit.applied": "Applied by harness",
    "pb.edit.base": "Based on v{v}",
    "pb.edit.proposed": "Proposed v{v}",
    "pb.edit.empty": "No harness job yet · type one instruction below (e.g. make the final report step require human confirmation)",
    "pb.edit.noFlow": "No real flow to edit (API unavailable or no pack selected).",
    "pb.cancelConfirm": "The job is still running. Cancel it? Model calls already started are still billed.",
    "pb.composer.scope": "This flow",
    "pb.composer.scopeTitle": "Patch scope: this playbook (scope=flow)",
    "pb.composer.modelDefault": "Model: default",
    "pb.composer.modelTitle": "Model profiles are not wired into this page (tenant default profile is used)",
    "pb.composer.ph": "Describe the flow change, e.g. make the final report step require human confirmation",
    "pb.composer.send": "Send",
    "pb.composer.attach": "Context attachments are not wired yet",
    "pb.composer.voice": "Voice input is not wired yet",
    "pb.op.rename": "Rename",
    "pb.op.set": "Set",
    "pb.op.add": "Add",
    "pb.op.remove": "Remove",
    "pb.op.reorder": "Reorder",
    "pb.field.checkpoint": "Human confirmation",
    "pb.field.label": "Display label",
    "pb.field.when": "Condition",
    "pb.field.order": "Order",
    "pb.field.layer": "Layer",
    "pb.field.operator": "Operator",
    "pb.field.model_tier": "Model tier",
    "pb.field.model_max_calls": "Max calls",
    "pb.field.model_max_frames": "Max frames",
    "pb.field.acceptance": "Acceptance",
    "pb.field.rationale": "Rationale",
    "pb.field.on_failure_action": "On failure",
    "pb.field.params": "Params",
    "pb.err.model_not_configured": "No model configured; configure one on the Models page before editing in natural language.",
    "pb.err.invalid_patch": "Invalid patch; the backend rejected the whole batch (never partially applied).",
    "pb.err.playbook_stale_draft": "The version changed (or you are viewing an old draft); reload the latest draft and regenerate the patch.",
    "pb.err.job_in_flight": "This flow already has an unfinished job; finish or cancel it first.",
    "pb.err.rate_limited": "Too many requests (model rate limit); try again later.",
    "pb.err.model_error": "Model gateway failed; the job produced no patch.",
    "pb.err.forbidden": "This account is not allowed to edit flows.",
    "pb.err.not_found": "Flow or job not found (or not owned by this account).",
    "pb.err.timeout": "Not finished within 30s; the job may still run in the background — retry or check later.",
    "pb.err.network": "Network request failed.",
    "pb.err.job_not_applicable": "Job cannot be applied: base version outdated or status mismatch.",
    "pb.err.job_expired": "Job expired.",
    "pb.err.job_already_applied": "This job was already applied; generate a new patch to change again.",
    "pb.err.high_risk_confirmation_required": "High-risk changes require explicit confirmation before applying.",
    "pb.err.precondition_required": "Missing If-Match semantic hash; refusing to apply blindly.",
    "pb.err.job_not_cancellable": "The job already finished and cannot be canceled.",
    "pb.err.version_not_increasing": "The new version must be greater than the current maximum.",
    "pb.err.version_mismatch": "Version does not match the job's proposed version.",
    "pb.err.invalid_input": "Invalid request parameters.",
    "pb.err.invalid_response": "The job envelope returned by the backend could not be parsed.",
  },
});

const NW = 126;
const NH = 64;

const MODES = {
  pipeline: {
    label: "pb.mode.pipeline",
    note: "pb.pipelineNote",
    layers: ["输入/知识", "免费信号 / 感知 / 测量", "语义 / Agent", "证据 / 报告"],
    selected: "dwell",
    nodes: [
      { id: "input", title: "视频输入", type: "video.input", col: 0, y: 250, tone: "free", badge: "free · tool",
        why: "先确定时长与时基", done: "可解码、时长已知", fail: "停止，不进入模型调用" },
      { id: "scan", title: "全片扫描", type: "perception.scan", col: 1, y: 90, tone: "free", badge: "2fps · 6×6 · 0 token",
        why: "免费信号先覆盖 100% 时长", done: "每个检测有帧号与时间", fail: "标覆盖缺失，停止" },
      { id: "track", title: "人员建轨", type: "perception.track", col: 1, y: 250, tone: "measurement", badge: "measurement · track",
        why: "横穿只有 1–5s，先建轨才能测停留", done: "轨迹合并后 ≤10 条", fail: "降级，标未复核" },
      { id: "dwell", title: "区域停留", type: "measure.zone_dwell", col: 1, y: 410, tone: "measurement", badge: "measurement · 1.0s",
        why: "先测停留，再让模型判语义，避免编造", done: "事件有进入/离开时间 + 帧区间", fail: "测量无效就标注无效" },
      { id: "train_gate", title: "列车三态", type: "vlm.judge", col: 2, y: 160, tone: "semantics", badge: "semantics · fast",
        why: "列车在场改变处置含义；免费信号先提议", done: "confirmed/rejected/unreviewed + 原话", fail: "降级为 unreviewed" },
      { id: "unreviewed", title: "未复核", type: "constant", col: 2, y: 420, tone: "policy", badge: "unreviewed",
        why: "无列车/裁决失败时保留不确定", done: "报告明确写未复核", fail: "—" },
      { id: "claim", title: "Claim 输出", type: "claim.emit", col: 3, y: 120, tone: "claim", badge: "上限 suspected",
        why: "没有证据不发 Claim", done: "帧/测量/原话或显式缺口", fail: "停止并落报告" },
      { id: "report", title: "双语报告", type: "report.compose", col: 3, y: 380, tone: "report", badge: "含覆盖与局限",
        why: "只消费已绑定证据的 Claim", done: "未复核区间与口径可见", fail: "模板回退" },
    ],
    edges: [
      ["input", "scan", ""], ["scan", "track", ""], ["track", "dwell", ""],
      ["dwell", "train_gate", ""], ["train_gate", "claim", "有列车"],
      ["train_gate", "unreviewed", "无列车", true], ["unreviewed", "report", "", true],
      ["claim", "report", ""],
    ],
  },
  agent: {
    label: "pb.mode.agent",
    note: "pb.agentNote",
    layers: ["目标", "规划", "工具 / 知识", "执行 / 重规划 / 判断 / 回答"],
    selected: "tool_match",
    nodes: [
      { id: "goal", title: "用户目标", type: "goal", col: 0, y: 190, tone: "free", badge: "open question",
        why: "先明确要回答什么", done: "问题可判读、有场景", fail: "追问或返回能力缺口" },
      { id: "plan", title: "计划", type: "agent.plan", col: 1, y: 190, tone: "agent", badge: "plan skeleton",
        why: "先计划再看，避免乱翻", done: "窗口/工具/预算可检查", fail: "回退启发式计划" },
      { id: "tool_match", title: "工具匹配", type: "capability.route", col: 2, y: 110, tone: "agent", badge: "match score",
        why: "按场景/能力匹配工具，不凭空发明", done: "每个工具带能力与理由", fail: "返回 capability_gap" },
      { id: "knowledge", title: "知识检索", type: "knowledge.search", col: 2, y: 280, tone: "knowledge", badge: "docs · video RAG",
        why: "先查知识库/历史证据", done: "带出处与时间范围", fail: "标无知识，不编造" },
      { id: "inspect", title: "窗口取证", type: "inspector.window", col: 3, y: 80, tone: "semantics", badge: "≤3 次 · 12 帧",
        why: "只看声明窗口，不推断全片", done: "证据帧 + 原话 + 覆盖", fail: "标 unavailable / 降级" },
      { id: "replan", title: "重规划", type: "agent.replan", col: 3, y: 220, tone: "policy", badge: "bounded ≤3",
        why: "覆盖不足/冲突时才重看", done: "记录 plan_revised", fail: "停止并如实说" },
      { id: "judge", title: "判断", type: "claim.judge", col: 3, y: 340, tone: "claim", badge: "最高 suspected",
        why: "结论分级，不越级", done: "有/没有/疑似 + 未看时段", fail: "标不确定" },
      { id: "answer", title: "回答", type: "answer.compose", col: 3, y: 460, tone: "report", badge: "覆盖声明",
        why: "把看到的和没看到的都说清", done: "引用窗口/知识/工具", fail: "模板回退" },
    ],
    edges: [
      ["goal", "plan", ""], ["plan", "tool_match", ""], ["plan", "knowledge", "", true],
      ["tool_match", "inspect", ""], ["knowledge", "inspect", "", true],
      ["inspect", "judge", ""], ["judge", "answer", ""],
      ["inspect", "replan", "", true], ["replan", "plan", "", true],
    ],
  },
  knowledge: {
    label: "pb.mode.knowledge",
    note: "pb.knowledgeNote",
    layers: ["来源", "切分 / 向量", "索引 / 检索", "工具 / 草稿"],
    selected: "search",
    nodes: [
      { id: "docs", title: "文档库", type: "docs.ingest", col: 0, y: 100, tone: "knowledge", badge: "24 份 · PDF/Word",
        why: "先把 SOP/说明变成可检索知识", done: "每段带出处/页码", fail: "标解析失败，不静默丢" },
      { id: "videos", title: "视频库", type: "video.rag", col: 0, y: 250, tone: "knowledge", badge: "254 段 · 片段索引",
        why: "视频也是知识源，不止分析对象", done: "片段/时间戳/场景标签", fail: "标未索引" },
      { id: "chunk", title: "切分", type: "doc.chunk", col: 1, y: 100, tone: "knowledge", badge: "按标题/条款",
        why: "保持条款边界，避免切碎语义", done: "chunk 带来源锚点", fail: "跳过坏文件并报告" },
      { id: "embed", title: "向量化", type: "index.embed", col: 1, y: 250, tone: "knowledge", badge: "多模态向量",
        why: "文本/视频帧同一检索空间", done: "记录编码器版本", fail: "标索引不可用" },
      { id: "index", title: "索引", type: "index.build", col: 2, y: 100, tone: "knowledge", badge: "12.4k chunks",
        why: "检索需要可寻址片段", done: "版本/覆盖率可查", fail: "stale 标过期" },
      { id: "search", title: "检索", type: "knowledge.search", col: 2, y: 360, tone: "knowledge", badge: "top-k · 出处",
        why: "先取证据，再生成流程", done: "每条 hit 带出处/时间", fail: "标无命中，不编造" },
      { id: "tool_match", title: "工具匹配", type: "capability.route", col: 3, y: 100, tone: "agent", badge: "score + reason",
        why: "按检索到的场景匹配工具", done: "工具能力/成本/层可见", fail: "返回缺口" },
      { id: "draft", title: "草稿工作流", type: "flow.draft", col: 3, y: 360, tone: "semantics", badge: "候选 · 人审",
        why: "生成 IR 数据，不生成代码", done: "可校验 + dry-run", fail: "标草稿，不自动发布" },
    ],
    edges: [
      ["docs", "chunk", ""], ["videos", "embed", ""], ["chunk", "index", ""], ["embed", "index", ""],
      ["index", "search", ""], ["search", "tool_match", ""], ["search", "draft", ""], ["tool_match", "draft", ""],
    ],
  },
};

const PACKS = [
  { name: "交通碰撞", id: "traffic", meta: "traffic · 事件", state: "已发布 · GT 5 段", dot: "g", on: false },
  { name: "公路抛洒物", id: "road_debris", meta: "road_debris · 快速", state: "快速链路 · 无 GT", dot: "o", on: false },
  { name: "逆行", id: "wrong_way", meta: "wrong_way · 快速", state: "快速链路 · 无 GT", dot: "o", on: false },
  { name: "交通流统计", id: "flow_stats", meta: "flow_stats · 台账", state: "已发布 · GT 待补", dot: "g", on: false },
  { name: "区域闯入", id: "zone_intrusion", meta: "zone_intrusion · 监测", state: "已发布 · GT 待补", dot: "g", on: false },
  { name: "铁路侵入", id: "rail_intrusion", meta: "rail_intrusion · 监测", state: "编辑中 · 无 GT", dot: "o", on: true },
];

const TOOLS = [
  { name: "measure.zone_dwell", layer: "measurement", score: 0.94, reason: "区域停留 + 轨迹输入匹配" },
  { name: "vlm.judge", layer: "semantics", score: 0.88, reason: "列车三态裁决；需要 fast 模型" },
  { name: "knowledge.search", layer: "knowledge", score: 0.81, reason: "历史巡检记录/铁路 SOP" },
  { name: "report.compose", layer: "report", score: 0.76, reason: "双语报告；引用证据与覆盖" },
];

const SAMPLES = [
  ["路口 42s", "正样本", "confirmed", "100%"],
  ["铁路 19s", "正样本", "suspected", "93%"],
  ["手持晃动", "硬负样本", "rejected", "100%"],
  ["夜间车灯", "边界", "suspected", "未验证"],
  ["植被遮挡", "边界", "unreviewed", "未验证"],
  ["站台 180s", "正样本", "confirmed", "91%"],
];

const VERSIONS = [
  { id: "1.2", label: "v1.2", status: "草稿", tone: "draft",
    note: "报告步骤增加人工确认；列车三态仍 suspected", changes: ["+ report.checkpoint", "+ 人工确认"] },
  { id: "1.1", label: "v1.1", status: "影子", tone: "shadow",
    note: "当前生产影子；报告无人工确认", changes: ["基线链路"] },
  { id: "1.0", label: "v1.0", status: "已发布", tone: "published",
    note: "初始发布链路", changes: ["初始链路"] },
];

const state = {
  mode: "pipeline", selected: "dwell", tab: "explain",
  version: "1.2", agent: "idle", lastInstruction: "",
  flowId: "", issues: null, dataSource: "demo",
  /* harness：真实作业与补丁。`agent` 仍是粗状态，细粒度看 `job.steps[]`。 */
  job: null, patch: null, diff: null, harnessError: "", applying: false,
  applyError: "", appliedVersion: "", versionError: "",
};

const DATA = { real: false, current: null, flow: null };

/* ============================ harness 小工具 ============================ */

const STAGES = ["read_ir", "generate_patch", "validate", "dry_run", "diff"];
const HARNESS_TIMEOUT_MS = 30000;
const POLL_DELAYS = [1000, 2000, 3000];
const OP_KINDS = new Set(["rename", "set", "add", "remove", "reorder"]);

let pollTimer = null;
let pollToken = 0;
/* 每个 flow 只允许一次「内置→租户草稿」的 409 自愈，避免把别人后来的新草稿当旧稿改。 */
const autoCopyRecovered = new Set();

function isEn() {
  return (document.documentElement.lang || "zh").toLowerCase().startsWith("en");
}

/** 双语对象/字符串取当前语言的一侧；都不给时返回 fallback。 */
function pick(obj, fallback = "") {
  if (obj == null) return fallback;
  if (typeof obj === "string") return obj;
  if (typeof obj !== "object") return String(obj);
  const v = isEn() ? (obj.en || obj.zh) : (obj.zh || obj.en);
  return v || fallback;
}

function stageLabel(name) {
  const key = `pb.stage.${name}`;
  const tr = t(key);
  return tr === key ? name : tr;
}

function fieldLabel(field) {
  const key = `pb.field.${String(field || "").replace(/\./g, "_")}`;
  const tr = t(key);
  return tr === key ? String(field || "") : tr;
}

function opLabel(kind) {
  if (!OP_KINDS.has(kind)) return String(kind || "?");
  return t(`pb.op.${kind}`);
}

function fmtVal(value) {
  if (value === null || value === undefined) return "—";
  if (typeof value === "boolean") return value ? "true" : "false";
  if (typeof value === "string") return value;
  if (typeof value === "object") return pick(value) || JSON.stringify(value);
  return String(value);
}

/** 错误 → 当前语言的一句话：优先后端 detail，其次本地码表，最后 code。 */
function errorText(err) {
  if (!err) return t("pb.edit.failed");
  const detail = isEn() ? (err.en || err.zh) : (err.zh || err.en);
  if (detail) return detail;
  const code = err.code || "";
  const key = `pb.err.${code}`;
  const tr = t(key);
  if (tr !== key) return tr;
  return code || err.message || t("pb.edit.failed");
}

/** 作业信封归一：兼容 `{job:{...}, ops, diff}`（契约）与扁平信封（前端任务书）。 */
function firstNonEmptyArray(...lists) {
  for (const list of lists) if (Array.isArray(list) && list.length) return list;
  for (const list of lists) if (Array.isArray(list)) return list;
  return [];
}

function firstNonEmptyObject(...objs) {
  for (const obj of objs) {
    if (obj && typeof obj === "object" && !Array.isArray(obj) && Object.keys(obj).length) return obj;
  }
  for (const obj of objs) if (obj && typeof obj === "object" && !Array.isArray(obj)) return obj;
  return null;
}

function normalizeJob(payload) {
  if (!payload || typeof payload !== "object") return null;
  const raw = payload.job && typeof payload.job === "object" ? payload.job : payload;
  const patch = firstNonEmptyObject(raw.patch, payload.patch);
  const job = { ...raw };
  job.steps = firstNonEmptyArray(raw.steps, payload.steps);
  job.ops = firstNonEmptyArray(raw.ops, patch && patch.ops, payload.ops);
  job.summary = raw.summary || (patch && patch.summary) || payload.summary || null;
  job.diff = firstNonEmptyObject(raw.diff, payload.diff);
  job.issues = firstNonEmptyArray(
    raw.issues, payload.issues,
    raw.validation && raw.validation.issues,
    payload.validation && payload.validation.issues,
  );
  job.high_risk = firstNonEmptyArray(raw.high_risk, job.diff && job.diff.high_risk, payload.high_risk);
  job.proposed_version = raw.proposed_version || payload.proposed_version || "";
  job.job_id = raw.job_id || payload.job_id || "";
  job.flow_id = raw.flow_id || payload.flow_id || "";
  job.patch = patch && Array.isArray(patch.ops) && patch.ops.length ? patch
    : (job.ops.length || job.summary ? { ops: job.ops, summary: job.summary } : null);
  return job;
}

function jobSteps(job) {
  const raw = Array.isArray(job?.steps) ? job.steps : [];
  return STAGES.map((name) => {
    const hit = raw.find((s) => (s.name || s.stage || s.step) === name);
    const st = String(hit?.status || "pending").toLowerCase();
    return {
      name,
      status: st === "done" || st === "ok" ? "succeeded" : st,
      latency: Number(hit?.latency_ms || 0),
    };
  });
}

function jobProgress(job) {
  const steps = jobSteps(job);
  const done = steps.filter((s) => s.status === "succeeded" || s.status === "skipped").length;
  const running = steps.find((s) => s.status === "running");
  const failed = steps.find((s) => s.status === "failed");
  const cursor = running || failed || steps.find((s) => s.status === "pending") || steps[steps.length - 1];
  return { steps, done, total: steps.length, running, failed, cursor, hasSteps: Array.isArray(job?.steps) && job.steps.length > 0 };
}

function opsOf() {
  if (state.patch && Array.isArray(state.patch.ops)) return state.patch.ops;
  if (state.job && Array.isArray(state.job.ops)) return state.job.ops;
  return [];
}

function highRiskPaths() {
  const list = (state.diff && Array.isArray(state.diff.high_risk) && state.diff.high_risk.length ? state.diff.high_risk : null)
    || (state.job && Array.isArray(state.job.high_risk) ? state.job.high_risk : null)
    || [];
  return list.map((x) => (typeof x === "string" ? x : (x?.path || pick(x)))).filter(Boolean);
}

function issuesOf() {
  return (state.job && Array.isArray(state.job.issues)) ? state.job.issues : [];
}

/** diff 的语义文本：优先后端 `text_zh/text_en`，缺了才从结构里拼（绝不编造 before/after）。 */
function semanticDiffText(diff) {
  if (!diff) return "";
  if (Array.isArray(diff)) return diff.map((x) => (typeof x === "string" ? x : pick(x))).filter(Boolean).join("\n");
  if (typeof diff === "string") return diff;
  const text = pick({ zh: diff.text_zh, en: diff.text_en });
  if (text) return text;
  const lines = [];
  // 后端（agent/playbook/patch.py::diff）给的是 entries[]：每条已带 text_zh/text_en。
  (diff.entries || []).forEach((entry) => {
    const line = pick({ zh: entry?.text_zh, en: entry?.text_en });
    if (line) {
      lines.push(line);
      return;
    }
    const nodeId = entry?.node_id || "";
    const field = entry?.field || "";
    lines.push(`${nodeId}${field ? `.${field}` : ""}: ${fmtVal(entry?.before)} → ${fmtVal(entry?.after)}`);
  });
  const nodes = diff.nodes || {};
  (nodes.added || []).forEach((n) => {
    const id = n.node_id || n.id || "";
    lines.push(`+ ${id}${n.type ? ` (${n.type})` : ""}`);
  });
  (nodes.removed || []).forEach((n) => {
    const id = typeof n === "string" ? n : (n.node_id || n.id || "");
    lines.push(`- ${id}`);
  });
  (nodes.reordered || []).forEach((n) => {
    lines.push(`~ ${Array.isArray(n) ? n.join(" → ") : (typeof n === "string" ? n : JSON.stringify(n))}`);
  });
  (nodes.changed || []).forEach((c) => {
    (c.fields || []).forEach((f) => {
      lines.push(`${c.node_id}.${f.path}: ${fmtVal(f.before)} → ${fmtVal(f.after)}`);
    });
  });
  (diff.flow || []).forEach((line) => lines.push(typeof line === "string" ? line : pick(line)));
  return lines.join("\n");
}

/** ops 一行的人话：中文 op 名 + 节点 + 字段/值。 */
function opText(op) {
  if (!op || typeof op !== "object") return String(op || "");
  const kind = op.op || op.kind || "";
  const nodeId = op.node_id || op.id || op.node?.id || "";
  if (kind === "rename") {
    const label = pick(op.label) || pick(op.label_zh ? { zh: op.label_zh, en: op.label_en } : null);
    return `${nodeId} → ${label || "—"}`;
  }
  if (kind === "set") {
    const field = op.field || "";
    const value = fmtVal(op.value);
    const human = field === "checkpoint" ? `${fieldLabel(field)} = ${value}` : `${fieldLabel(field)} (${field}) = ${value}`;
    return `${nodeId} · ${human}`;
  }
  if (kind === "add") {
    const n = op.node || {};
    return `${n.id || nodeId || "?"}${n.type ? ` (${n.type})` : ""}${n.label ? ` · ${pick(n.label)}` : ""}`;
  }
  if (kind === "remove") return nodeId || "?";
  if (kind === "reorder") {
    const order = Array.isArray(op.order) ? op.order : [];
    return order.join(" → ");
  }
  return `${kind} ${nodeId}`.trim();
}

function jobErrorText(job) {
  const e = job?.error || job?.failure || null;
  if (e) return errorText({ code: e.code || job?.status || "", zh: e.detail_zh || e.zh, en: e.detail_en || e.en });
  if (job?.detail_zh || job?.detail_en) return errorText({ code: job.code || "", zh: job.detail_zh, en: job.detail_en });
  return t("pb.edit.failed");
}

function jobBelongsHere(job) {
  return !job?.flow_id || !state.flowId || job.flow_id === state.flowId;
}

function stopPolling() {
  pollToken += 1;
  if (pollTimer) {
    window.clearTimeout(pollTimer);
    pollTimer = null;
  }
}

/** 把作业写进 state（不判断终态）。 */
function applyJobToState(job) {
  state.job = job;
  state.patch = job.patch || null;
  state.diff = job.diff || null;
  if (String(job.status || "").toLowerCase() !== "failed") state.harnessError = "";
}

/**
 * 处理作业状态。返回 true 表示已到终态（不用再轮询）。
 * 只信后端 `status` / `steps[]`，不按时间假装阶段完成。
 */
function handleJobStatus(job) {
  const status = String(job?.status || "").toLowerCase();
  if (status === "failed" || status === "expired") {
    state.agent = "error";
    state.harnessError = jobErrorText(job);
    state.patch = null;
    state.diff = null;
    return true;
  }
  if (status === "canceled" || status === "cancelled") {
    state.agent = "canceled";
    state.patch = null;
    state.diff = null;
    return true;
  }
  if (status === "applied") {
    state.agent = "patch";
    state.appliedVersion = job.applied_version || "";
    return true;
  }
  if (status === "succeeded" || status === "completed" || status === "done") {
    state.agent = "patch";
    if (jobBelongsHere(job)) state.tab = "edit";
    return true;
  }
  state.agent = "running";
  return false;
}

function failHarness(err) {
  stopPolling();
  state.agent = "error";
  state.harnessError = errorText(err);
  state.applyError = "";
  state.appliedVersion = "";
  if (DATA.real) state.tab = "edit";   // 失败时把原因和重试摊在「修改」面板里，不只留一行状态
  renderAll();
}

/* ---------------------- 真实 harness：提交 / 轮询 / 应用 ---------------------- */

function bumpPatch(version) {
  const m = /^(\d+)\.(\d+)\.(\d+)$/.exec(String(version || ""));
  if (!m) return "";
  return `${m[1]}.${m[2]}.${Number(m[3]) + 1}`;
}

/**
 * 发起作业。内置 flow 第一次被 harness 使用时，后端会先把内置 IR 复制成租户草稿
 * （版本号 +1），于是「用户看到的 v1.0.0」在服务端已经变成 v1.0.1，首调会 409 stale。
 * 这里只在这种**可证明是自动复制**的情形（服务端回报的当前版本正好是内置版本 +1）
 * 重试一次，用的是服务端回报的 current_version / current_semantic_hash——
 * 不是把别人的新草稿当自己的旧稿硬改。其它 409 原样抛给用户。
 */
async function startHarnessWithRecovery(flowId, text) {
  const baseVersion = state.version || DATA.flow?.version || "";
  const baseSemanticHash = DATA.current?.semantic_hash || "";
  try {
    return await startHarness(flowId, {
      instruction: text,
      baseVersion,
      baseSemanticHash,
    });
  } catch (err) {
    const details = err?.payload?.error?.details || {};
    const currentVersion = String(details.current_version || "");
    const autoCopied = DATA.current?.source === "builtin"
      && !state.appliedVersion
      && !autoCopyRecovered.has(flowId)
      && currentVersion
      && bumpPatch(baseVersion) === currentVersion;
    if (err.code !== "playbook_stale_draft" || !autoCopied) throw err;
    autoCopyRecovered.add(flowId);
    return startHarness(flowId, {
      instruction: text,
      baseVersion: currentVersion,
      baseSemanticHash: String(details.current_semantic_hash || ""),
    });
  }
}

/**
 * 作业的 base_version / base_semantic_hash 就是服务端「当前草稿」。
 * 后端为内置 flow 自动建副本时，版本号会 +1；不把基准同步回来，下一次指令必然 409。
 * 只同步基准与沙盒版本列表，不改画布 IR（画布仍显示它真正读到的 IR）。
 */
function syncHarnessBase(payload, job) {
  if (!job || !job.base_version) return;
  const base = String(job.base_version);
  const hash = String(job.base_semantic_hash || payload?.semantic_hash || "");
  if (!VERSIONS.some((v) => v.id === base)) {
    VERSIONS.unshift({
      id: base,
      label: `v${base}`,
      status: "draft",
      tone: "draft",
      note: t(payload?.draft_created ? "pb.version.autoCopy" : "pb.version.harnessBase"),
      changes: [t("pb.version.harnessBaseShort")],
    });
  }
  state.version = base;
  DATA.current = { ...(DATA.current || {}), version: base, semantic_hash: hash, status: "draft" };
}

async function runInstruction(text) {
  const flowId = state.flowId;
  stopPolling();
  state.agent = "running";
  state.job = null;
  state.patch = null;
  state.diff = null;
  state.harnessError = "";
  state.applyError = "";
  state.appliedVersion = "";
  state.applying = false;
  if (!flowId) {
    failHarness({ code: "not_found", status: 404 });
    return;
  }
  renderAll();
  try {
    const payload = await startHarnessWithRecovery(flowId, text);
    const job = normalizeJob(payload);
    if (!job || !job.status) throw { code: "invalid_response", status: 0 };
    syncHarnessBase(payload, job);
    applyJobToState(job);
    const terminal = handleJobStatus(job);
    if (terminal) {
      renderAll();
      return;
    }
    renderAll();
    if (!job.job_id) throw { code: "invalid_response", status: 0 };
    scheduleJobPoll(flowId, job.job_id);
  } catch (err) {
    failHarness(err);
  }
}

/* 轮询：1s → 2s → 3s（封顶），30s 超时；页面隐藏暂停；连续 2 次网络/5xx 才判失败。 */
function scheduleJobPoll(flowId, jobId) {
  stopPolling();
  const token = pollToken;
  let startedAt = Date.now();
  let delayIdx = 0;
  let failures = 0;

  const tick = async () => {
    pollTimer = null;
    if (token !== pollToken) return;
    if (document.hidden) {
      // 页面隐藏时暂停轮询，也不把隐藏时间算进 30s 停滞判定。
      const hiddenAt = Date.now();
      const resume = () => {
        document.removeEventListener("visibilitychange", resume);
        startedAt += Date.now() - hiddenAt;
        if (token === pollToken) pollTimer = window.setTimeout(tick, 100);
      };
      document.addEventListener("visibilitychange", resume);
      return;
    }
    if (Date.now() - startedAt > HARNESS_TIMEOUT_MS) {
      failHarness({ code: "timeout", status: 0 });
      return;
    }
    let payload;
    try {
      payload = await getHarnessJob(flowId, jobId);
    } catch (err) {
      if (token !== pollToken) return;
      if (err.status >= 400 && err.status < 500) { failHarness(err); return; }
      failures += 1;
      if (failures >= 2) { failHarness(err); return; }
      pollTimer = window.setTimeout(tick, POLL_DELAYS[POLL_DELAYS.length - 1]);
      return;
    }
    if (token !== pollToken) return;
    failures = 0;
    const job = normalizeJob(payload);
    if (!job || !job.status) { failHarness({ code: "invalid_response", status: 0 }); return; }
    applyJobToState(job);
    const terminal = handleJobStatus(job);
    if (terminal) {
      stopPolling();
      renderAll();
      return;
    }
    renderAgentLine();
    if (state.tab === "edit") renderPanel();
    delayIdx = Math.min(delayIdx + 1, POLL_DELAYS.length - 1);
    pollTimer = window.setTimeout(tick, POLL_DELAYS[delayIdx]);
  };

  pollTimer = window.setTimeout(tick, POLL_DELAYS[0]);
}

function retryLastInstruction() {
  if (!state.lastInstruction || state.agent === "running" || state.applying) return;
  runInstruction(state.lastInstruction);
}

async function applyPendingJob() {
  const job = state.job;
  if (!job || !job.job_id || state.applying) return;
  if (state.agent === "running") return;      // 作业还没成功，不能应用
  const ops = opsOf();
  if (!ops.length) return;                    // 没有补丁就不假装应用
  const flowId = job.flow_id || state.flowId;
  state.applying = true;
  state.applyError = "";
  state.harnessError = "";
  renderAll();
  try {
    const risks = highRiskPaths();
    // 高风险路径已在面板里逐条摊开；点击“应用”即显式确认（后端写 high_risk_confirmed 审计）。
    const payload = await applyHarnessJob(flowId, job.job_id, {
      confirmHighRisk: risks.length > 0,
      semanticHash: job.base_semantic_hash || DATA.current?.semantic_hash || "",
    });
    const version = payload?.version || job.proposed_version || "";
    state.job = { ...job, status: "applied", applied_version: version || job.applied_version || "" };
    state.patch = null;
    state.diff = payload?.diff || job.diff || null;
    state.appliedVersion = version;
    state.applying = false;
    state.agent = "idle";
    state.tab = "explain";
    try {
      await selectRealFlow(flowId);
    } catch (err) {
      // 版本已产出，但读取接口刷新失败：如实说，不假装已刷新（下面仍尽量用 apply 响应的 IR）。
      state.applyError = t("pb.edit.applyFailed", { msg: errorText(err) });
    }
    seedVersionFromApply(payload, job);
    renderAll();
  } catch (err) {
    state.applying = false;
    state.agent = "patch";     // 保留补丁，允许改完再试
    state.applyError = errorText(err);
    renderAll();
  }
}

async function cancelPendingJob() {
  const job = state.job;
  if (!job || !job.job_id) return;
  try {
    const payload = await cancelHarnessJob(job.flow_id || state.flowId, job.job_id);
    stopPolling();
    const canceled = normalizeJob(payload);
    state.job = canceled && canceled.job_id ? canceled : { ...job, status: "canceled" };
    state.agent = "canceled";
    state.patch = null;
    state.diff = null;
    state.harnessError = "";
    state.applyError = "";
    renderAll();
  } catch (err) {
    if (err.status === 409 || err.code === "job_not_cancellable") {
      // 作业可能已结束：拉一次真状态，别把“已结束”写成“取消成功”。
      try {
        const payload = await getHarnessJob(job.flow_id || state.flowId, job.job_id);
        const fresh = normalizeJob(payload);
        if (fresh && fresh.status) {
          applyJobToState(fresh);
          if (handleJobStatus(fresh)) { stopPolling(); renderAll(); return; }
        }
      } catch { /* fall through */ }
    }
    state.applyError = errorText(err);
    renderAll();
  }
}

function sendInstruction() {
  const input = document.getElementById("pbInstruction");
  const text = (input?.value || "").trim();
  if (!text) return;

  if (DATA.real) {
    if (state.agent === "running" || state.applying) return;
    state.lastInstruction = text;
    if (input) input.value = "";
    runInstruction(text);
    return;
  }

  // 演示模式：保留原来的 1.6s 模拟（页面徽章已标明“未接执行器”）。
  if (state.agent === "running") return;
  state.lastInstruction = text;
  state.agent = "running";
  if (input) input.value = "";
  renderAgentLine();
  window.setTimeout(() => {
    state.agent = "patch";
    state.tab = "edit";
    renderAgentLine();
    renderPanel();
  }, 1600);
}


/* 真实 IR → 画布。只做布局/取字段，不改变 IR 语义；没有字段就写「未声明」。 */
const NODE_TITLE = {
  "video.input": "视频输入",
  "time.scope": "时间范围",
  "l0.motion": "全片扫描",
  "detect.objects": "目标检测",
  "measure.gap": "间隙测量",
  "evidence.bind": "证据绑定",
  "claim.emit": "Claim 输出",
  "report.compose": "双语报告",
  "human.confirm": "人工确认",
};

/* 真实 IR → 原型风格的四段横向 DAG：输入/知识 → 免费信号/感知/测量 → 语义/Agent → 证据/报告。
   位置只影响画布，不写入 IR；同段内上下错开，避免一条直线。 */
function modeFromIR(flow) {
  const nodes = flow.nodes || [];
  const counts = {};
  const list = nodes.map((n, index) => {
    const col = Math.min(3, Math.floor((index * 4) / Math.max(1, nodes.length)));
    const row = (counts[col] = (counts[col] ?? -1) + 1);
    const tone = n.type === "claim.emit" ? "claim"
      : n.type === "report.compose" ? "report"
      : n.checkpoint ? "policy"
      : n.layer === "measurement" ? "measurement"
      : n.layer === "semantics" ? "semantics" : "free";
    return {
      id: n.id,
      type: n.type,
      title: pick(n.label) || NODE_TITLE[n.type] || (String(n.type).startsWith("skill.") ? "技能执行" : n.id),
      tone,
      badge: n.checkpoint ? "checkpoint · 人工确认"
        : n.substeps?.length ? `${n.layer || "free"} · +${n.substeps.length}步`
        : `${n.layer || "free"} · ${n.operator || "tool"}`,
      why: n.rationale?.zh || n.rationale?.en || "未声明",
      done: n.acceptance?.zh || n.acceptance?.en || "未声明",
      fail: n.on_failure
        ? `${n.on_failure.action || "stop"}${n.on_failure.report_to ? " → " + n.on_failure.report_to : ""}`
        : "未声明",
      x: 16 + col * 150,
      y: 62 + row * 128,
      col,
      substeps: n.substeps || [],
    };
  });
  const edges = [];
  nodes.forEach((n) => (n.needs || []).forEach((need) => {
    edges.push([need, n.id, n.order === "soft" ? "soft" : "", !!n.when || n.order === "soft"]);
  }));
  return {
    nodes: list,
    edges,
    layers: ["输入 / 知识", "免费信号 / 感知 / 测量", "语义 / Agent", "证据 / 报告"],
    selected: defaultSelected({ nodes: list }),
    note: "pb.pipelineNote",
  };
}

function versionTone(status) {
  return status === "published" ? "published" : status === "shadow" ? "shadow" : "draft";
}

async function selectRealFlow(flowId) {
  const detail = await getPlaybook(flowId);
  const flow = detail.ir;
  MODES.pipeline = modeFromIR(flow);
  VERSIONS.length = 0;
  let items = [];
  try {
    const payload = await getVersions(flowId);
    items = payload.items || [];
  } catch { items = []; }
  if (!items.length) {
    items = [{ version: flow.version, status: detail.status, maturity: detail.maturity }];
  }
  items.forEach((v) => VERSIONS.push({
    id: v.version,
    label: `v${v.version}`,
    status: v.status || detail.status || "draft",
    tone: versionTone(v.status || detail.status),
    note: `${v.maturity || detail.maturity || "draft"} · ${v.source || detail.source || ""}`,
    changes: [v.changelog?.zh || v.changelog?.en || (v.version === flow.version ? "当前读取版本" : "历史版本")],
  }));
  state.flowId = flowId;
  state.version = flow.version;
  state.selected = defaultSelected(MODES.pipeline);
  state.issues = null;
  state.versionError = "";
  state.dataSource = "real";
  DATA.real = true;
  DATA.current = detail;
  DATA.flow = flow;
  PACKS.forEach((p) => { p.on = p.flowId === flowId; });
}

async function selectRealVersion(version) {
  const detail = await getPlaybook(state.flowId, version);
  MODES.pipeline = modeFromIR(detail.ir);
  state.selected = defaultSelected(MODES.pipeline);
  DATA.current = detail;
  DATA.flow = detail.ir;
}

/**
 * 应用成功后用 apply 响应的 `ir` / `version` 兜底刷新画布。
 * 读取接口若还没解析到新草稿，画布也不能继续显示旧 IR——所以以 apply 响应为准；
 * 响应里没有 `ir` 就什么都不改（只依赖 selectRealFlow，不编造 IR）。
 */
function seedVersionFromApply(payload, job) {
  const version = payload?.version || "";
  if (!version) return;
  if (!VERSIONS.some((v) => v.id === version)) {
    VERSIONS.unshift({
      id: version,
      label: `v${version}`,
      status: payload?.status || "draft",
      tone: versionTone(payload?.status || "draft"),
      note: `${payload?.status || "draft"} · harness ${job?.job_id || ""}`.trim(),
      changes: [pick(job?.summary, t("pb.edit.applied"))],
    });
  }
  state.version = version;
  if (payload?.ir) {
    MODES.pipeline = modeFromIR(payload.ir);
    state.selected = MODES.pipeline.nodes[0]?.id || state.selected;
    DATA.flow = payload.ir;
    DATA.current = {
      ...(DATA.current || {}),
      version,
      semantic_hash: payload.semantic_hash || "",
      status: payload.status || "draft",
      ir: payload.ir,
    };
  }
}

/** 切版本：真实模式要真的调读取接口；失败就退回原版本并如实说明，不做“看起来切了”。 */
async function changeVersion(version) {
  const previous = state.version;
  if (!version || version === previous) return;
  state.versionError = "";
  if (DATA.real && state.flowId) {
    try {
      await selectRealVersion(version);
    } catch (err) {
      console.info("version load failed", err?.code || err);
      state.versionError = t("pb.version.unreadable");
      renderAll();
      return;
    }
  }
  state.version = version;
  renderAll();
  syncHeader();
}

async function loadRealData(wantedPack) {
  try {
    const payload = await listPlaybooks();
    const items = (payload.items || []).filter((it) => it.flow_id);
    if (!items.length) return false;
    PACKS.length = 0;
    items.forEach((it) => PACKS.push({
      id: it.pack_id || it.flow_id,
      flowId: it.flow_id,
      name: it.display_name?.zh || it.flow_id,
      meta: `${it.node_count || 0} 节点 · ${it.source === "builtin" ? "内置" : "租户"}`,
      state: `${it.status || "draft"} · ${it.maturity || "draft"}`,
      dot: it.status === "published" ? "ok" : it.status === "shadow" ? "warn" : "",
      on: false,
    }));
    const chosen = PACKS.find((p) => p.id === wantedPack) || PACKS[0];
    if (!chosen) return false;
    chosen.on = true;
    await selectRealFlow(chosen.flowId);
    return true;
  } catch (err) {
    console.info("[playbook] API unavailable, demo mode:", err?.code || err);
    return false;
  }
}

function syncHeader() {
  const proto = document.getElementById("pbProto");
  if (proto) {
    proto.textContent = DATA.real ? "真实 IR" : t("pb.proto");
    proto.classList.toggle("pb-live", DATA.real);
  }
  const title = document.getElementById("pbCanvasTitle");
  if (title && DATA.flow) title.textContent = `${DATA.flow.display_name?.zh || state.flowId} · 处理链路`;
  const cap = document.getElementById("pbCap");
  if (cap && DATA.flow) cap.innerHTML = `Claim 上限 <b>${esc(DATA.flow.claim_ceiling)}</b>`;
  const source = document.getElementById("pbSource");
  if (source) source.textContent = DATA.real
    ? "知识源未接入 · 本页不伪造检索结果"
    : "知识源：24 文档 · 254 视频 · 12.4k 片段";
}

function nodeOf(id) {
  return (MODES[state.mode]?.nodes || []).find((n) => n.id === id) || null;
}

function pos(node) {
  return { x: node.x ?? (8 + node.col * 146), y: node.y };
}

function defaultSelected(mode) {
  return mode?.nodes?.find((node) => node.substeps?.length)?.id || mode?.nodes?.[0]?.id || "";
}

function nodeHeight(node) {
  return NH + (node?.substeps?.length ? node.substeps.length * 13 + 8 : 0);
}

function shortText(value, limit = 14) {
  const text = String(value || "");
  return text.length > limit ? `${text.slice(0, limit - 1)}…` : text;
}

function edgePath(a, b) {
  const pa = pos(a);
  const pb = pos(b);
  const ha = nodeHeight(a);
  const hb = nodeHeight(b);
  if (Math.abs(pa.x - pb.x) < 2) {
    const x = pa.x + NW / 2;
    const y1 = pa.y + ha;
    const y2 = pb.y;
    return `M ${x} ${y1} C ${x} ${y1 + 26}, ${x} ${y2 - 26}, ${x} ${y2}`;
  }
  const x1 = pa.x + NW;
  const y1 = pa.y + ha / 2;
  const x2 = pb.x;
  const y2 = pb.y + hb / 2;
  return `M ${x1} ${y1} C ${x1 + 34} ${y1}, ${x2 - 34} ${y2}, ${x2} ${y2}`;
}

function renderGraph() {
  const mode = MODES[state.mode];
  const byId = Object.fromEntries(mode.nodes.map((n) => [n.id, n]));
  const layers = mode.vertical
    ? mode.layers.map((label, i) => `<text class="pb-layer" x="8" y="${46 + i * 70 + 20}">${esc(label)}</text>`).join("")
    : mode.layers.map((label, i) => {
      const x = 16 + i * 150;
      return `<text class="pb-layer" x="${x}" y="18">${esc(label)}</text>` +
        (i ? `<line class="pb-layer-line" x1="${x - 9}" y1="26" x2="${x - 9}" y2="300"/>` : "");
    }).join("");
  const edges = mode.edges.map(([from, to, label, dashed]) => {
    const a = byId[from];
    const b = byId[to];
    if (!a || !b) return "";
    const pa = pos(a);
    const pb = pos(b);
    const mx = (pa.x + NW + pb.x) / 2;
    const my = (pa.y + pb.y + NH) / 2;
    return `<path class="fedge ${dashed ? "pb-dashed" : ""}" d="${edgePath(a, b)}" marker-end="url(#pbArrow)"/>` +
      (label ? `<text class="pb-edge-label" x="${mx - 8}" y="${my - 5}">${esc(label)}</text>` : "");
  }).join("");
  const nodes = mode.nodes.map((n) => {
    const p = pos(n);
    const h = nodeHeight(n);
    const sel = state.selected === n.id ? "sel" : "";
    // 演示稿才画“v1.2 的报告节点带人工确认”；真实模式只信 IR 的 checkpoint 字段。
    const badge = !DATA.real && n.id === "report" && state.version === "1.2" ? "checkpoint · 人工确认" : n.badge;
    const subs = (n.substeps || []).map((sub, index) =>
      `<text class="pb-substep-line" x="${p.x + 12}" y="${p.y + 57 + index * 13}">· ${esc(shortText(pick(sub.name) || sub.id, 15))}</text>`
    ).join("");
    return `<g class="pb-gnode" data-node-id="${esc(n.id)}">
      <rect class="fnode ${esc(n.tone)} ${sel}" x="${p.x}" y="${p.y}" width="${NW}" height="${h}" rx="14"/>
      <circle class="pb-dot ${esc(n.tone)}" cx="${p.x + 11}" cy="${p.y + 19}" r="3"/>
      <text class="fnode-label" x="${p.x + 20}" y="${p.y + 24}">${esc(n.title)}</text>
      <text class="fnode-sub" x="${p.x + 11}" y="${p.y + 43}">${esc(n.type)}</text>
      ${subs}
      <text class="fbadge" x="${p.x + 11}" y="${p.y + h - 7}">${esc(badge)}</text>
    </g>`;
  }).join("");
  const maxX = Math.max(0, ...mode.nodes.map((n) => (n.x ?? (8 + n.col * 146)) - 8)) + NW + 24;
  const maxY = Math.max(0, ...mode.nodes.map((n) => n.y + nodeHeight(n))) + 24;
  return `<svg class="pb-svg" viewBox="0 0 ${Math.max(320, maxX)} ${Math.max(220, maxY)}" role="img" aria-label="workflow">
    <defs><marker id="pbArrow" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="6.5" markerHeight="6.5" orient="auto">
      <path d="M0,0 L8,4 L0,8" fill="currentColor"/></marker></defs>
    ${layers}${edges}${nodes}
  </svg>`;
}

function packRail() {
  return PACKS.map((p) => `
    <div class="pb-pack ${p.on ? "on" : ""}" data-pack="${esc(p.id)}">
      <span class="ico">${icon("pack", { size: 14 })}</span>
      <span style="min-width:0;">
        <span class="nm">${esc(p.name)}</span>
        <span class="mt">${esc(p.meta)}</span>
      </span>
      <span class="st"><span class="dot ${p.dot}"></span>${esc(p.state.split(" · ")[0])}<br>${esc(p.state.split(" · ")[1] || "")}</span>
    </div>`).join("");
}

function tabsHtml() {
  const tabs = [
    ["explain", "pb.tab.explain", "info"],
    ["edit", "pb.tab.edit", "chat"],
    ["validate", "pb.tab.validate", "shield"],
    ["dataset", "pb.tab.dataset", "table"],
    ["tools", "pb.tab.tools", "cpu"],
    ["version", "pb.tab.version", "history"],
  ];
  return tabs.map(([id, key, ic]) => `<button class="pb-tab ${state.tab === id ? "on" : ""}" data-tab="${id}">
    ${icon(ic, { size: 12 })}${esc(t(key))}</button>`).join("");
}

function explainHtml(node) {
  if (!node) return `<div class="pb-empty">先选一个节点</div>`;
  const mode = MODES[state.mode];
  return `
    <div class="pb-nodehead">
      <div class="t">${esc(node.title)}</div>
      <div class="ty">${esc(node.type)}</div>
    </div>
    <div class="pb-row2"><span class="pb-badge ${node.tone === "measurement" ? "b" : node.tone === "semantics" ? "p" : node.tone === "claim" ? "r" : node.tone === "report" ? "g" : ""}">${esc(node.tone)}</span>
      <span class="pb-badge">${esc(node.badge)}</span></div>
    <div class="pb-kv"><b>${esc(t("pb.why"))}</b><span>${esc(node.why)}</span></div>
    <div class="pb-kv"><b>${esc(t("pb.done"))}</b><span>${esc(node.done)}</span></div>
    <div class="pb-kv"><b>${esc(t("pb.fail"))}</b><span>${esc(node.fail)}</span></div>
    ${node.substeps?.length ? `<div class="pb-substeps"><b>内部步骤（${node.substeps.length}）</b>
      ${node.substeps.map((sub) => `<div class="pb-substep">
        <span class="s-nm">${esc(pick(sub.name) || sub.id)}</span>
        <span class="s-why">${esc(pick(sub.why) || "未声明")}</span>
      </div>`).join("")}</div>` : ""}
    <div class="pb-explain-note">${esc(t(mode.note))}</div>`;
}

/* 演示模式：保留原来的 1.6s 模拟（不接执行器，徽章已标注）。 */
function editHtmlDemo() {
  const instruction = state.lastInstruction || "把最后的报告步骤改成需要人工确认";
  const running = state.agent === "running";
  return `
    <div class="pb-chat">
      <div class="user">${esc(instruction)}</div>
      <div class="bot">${running
        ? "Agent 后台迭代中… 读取 IR → 生成补丁 → 校验"
        : "已生成 2 条补丁，并重跑校验：<b>0 error / 2 warning</b>"}</div>
      ${running
        ? `<div class="pb-progress"><i></i><span>后台任务运行中 · 不阻塞你切版本 / 看别的节点</span></div>`
        : `<div class="pb-diff"><span class="m">report:</span><br><span class="add">+ checkpoint: true</span><br><span class="add">+ label: 出报告（需人工确认）</span></div>
           <div class="pb-ops"><button class="btn sm">${esc(t("pb.preview"))}</button><button class="btn sm primary">${esc(t("pb.apply"))}</button></div>`}
    </div>
    <div class="pb-hint">聊天改的是 IR，不是代码；Agent 在后台生成补丁，应用前先看语义 diff，应用后自动校验。</div>`;
}

function stageBar(progress) {
  if (!progress.hasSteps) return "";
  return `<div class="pb-stagerow">${progress.steps.map((s, i) => {
    const cls = s.status === "succeeded" || s.status === "skipped" ? "on"
      : s.status === "running" ? "run"
      : s.status === "failed" ? "bad" : "";
    const tip = `${stageLabel(s.name)} · ${s.status}${s.latency ? ` · ${s.latency}ms` : ""}`;
    return `<span class="pb-stage ${cls}" title="${esc(tip)}">${i + 1} ${esc(stageLabel(s.name))}</span>`;
  }).join("")}</div>`;
}

function opsRowsHtml(ops) {
  return ops.map((op) => {
    const kind = op?.op || op?.kind || "?";
    return `<div class="pb-edit-op ${esc(kind)}">
      <span class="k">${esc(opLabel(kind))}</span>
      <span class="n">${esc(opText(op))}</span>
    </div>`;
  }).join("");
}

function issuesHtml(issues) {
  if (!issues.length) return "";
  const rows = issues.slice(0, 8).map((i) => {
    const sev = String(i.severity || i.level || "warning").toLowerCase();
    const bad = sev === "error" || sev === "blocking";
    const text = pick({ zh: i.zh || i.detail_zh || i.message_zh, en: i.en || i.detail_en || i.message_en })
      || i.code || "";
    return `<div class="pb-edit-issue ${bad ? "err" : "warn"}">
      <span class="sev">${bad ? "!" : "?"}</span>
      <span><b>${esc(i.node_id || i.code || "")}</b> ${esc(text)}</span>
    </div>`;
  }).join("");
  return `<div class="pb-edit-issues"><div class="hd">${esc(t("pb.edit.issues"))}</div>${rows}</div>`;
}

function editHtmlReal() {
  const instruction = state.lastInstruction || "";
  const job = state.job;
  const running = state.agent === "running";
  const canceled = state.agent === "canceled";
  const failed = state.agent === "error";
  const applying = state.applying;
  const ops = opsOf();
  const progress = jobProgress(job);
  const summary = state.patch?.summary || job?.summary || null;
  const issues = issuesOf();
  const errorCount = issues.filter((i) => ["error", "blocking"].includes(String(i.severity || i.level || "").toLowerCase())).length;
  const warnCount = issues.length - errorCount;
  const risks = highRiskPaths();
  const diffText = semanticDiffText(state.diff);
  const applied = String(job?.status || "").toLowerCase() === "applied";
  const hasPatch = !!job && !!ops.length && !running && !failed && !canceled && !applied;
  const retryBtn = state.lastInstruction
    ? `<button class="btn sm" data-pb-action="retry">${esc(t("pb.edit.retry"))}</button>` : "";

  const runningBlock = running
    ? `<div class="bot">${esc(progress.hasSteps ? t("pb.edit.running") : t("pb.edit.waiting"))}</div>
       ${stageBar(progress)}
       <div class="pb-progress"><i></i><span>${esc(t("pb.agent.nonblocking"))}</span>
         ${job?.job_id ? `<button class="pb-link" data-pb-action="cancel">${esc(t("pb.agent.cancel"))}</button>` : ""}</div>`
    : "";

  const errorBlock = failed
    ? `<div class="pb-edit-error"><b>${esc(t("pb.edit.failed"))}</b> ${esc(state.harnessError || "")}</div>
       <div class="pb-ops"><button class="btn sm primary" data-pb-action="retry">${esc(t("pb.edit.retry"))}</button></div>`
    : "";

  const canceledBlock = canceled
    ? `<div class="pb-edit-note">${esc(t("pb.edit.canceled"))}</div>
       <div class="pb-ops">${retryBtn}</div>`
    : "";

  const patchBlock = hasPatch
    ? `<div class="bot">
         <b>${esc(pick(summary, t("pb.edit.summary")))}</b>
         <div class="pb-edit-meta">
           ${job.base_version ? esc(t("pb.edit.base", { v: job.base_version })) : ""}
           ${job.proposed_version ? ` · ${esc(t("pb.edit.proposed", { v: job.proposed_version }))}` : ""}
           · ${esc(t("pb.edit.ops", { n: ops.length }))}
         </div>
       </div>
       <div class="pb-diff">
         <div class="pb-diff-hd">${esc(t("pb.edit.ops", { n: ops.length }))}</div>
         ${opsRowsHtml(ops)}
         ${diffText ? `<div class="pb-diff-hd">${esc(t("pb.edit.diff"))}</div><pre class="pb-edit-difftext">${esc(diffText)}</pre>` : ""}
       </div>
       ${risks.length ? `<div class="pb-edit-risk"><b>${esc(t("pb.edit.risk"))}</b><span>${esc(risks.join(" · "))}</span></div>` : ""}
       ${issues.length ? `<div class="pb-edit-meta">${esc(t("pb.edit.errors", { n: errorCount }))} · ${esc(t("pb.edit.warnings", { n: warnCount }))}</div>` : ""}
       ${issuesHtml(issues)}
       ${state.applyError ? `<div class="pb-edit-error">${esc(t("pb.edit.applyFailed", { msg: state.applyError }))}</div>` : ""}
       <div class="pb-ops">
         <button class="btn sm primary" data-pb-action="apply" ${applying ? "disabled" : ""}>
           ${esc(applying ? t("pb.edit.applyBusy") : t("pb.apply"))}
         </button>
         <button class="btn sm" data-pb-action="cancel" ${applying ? "disabled" : ""}>${esc(t("pb.edit.cancel"))}</button>
       </div>`
    : "";

  const noopBlock = job && !running && !failed && !canceled && !applied && !ops.length
    ? `<div class="pb-edit-note">${esc(t("pb.edit.noop"))}</div>`
    : "";

  const appliedBlock = applied
    ? `<div class="pb-edit-note">${esc(t("pb.agent.applied", { v: job.applied_version || state.appliedVersion || "" }))}</div>`
    : "";

  const emptyBlock = !job && !running && !failed
    ? `<div class="pb-empty">${esc(t("pb.edit.empty"))}</div>`
    : "";

  const otherFlowBlock = job && !jobBelongsHere(job)
    ? `<div class="pb-edit-note">${esc(t("pb.edit.otherFlow", { flow: job.flow_id }))}</div>`
    : "";

  return `
    <div class="pb-chat">
      ${instruction ? `<div class="user">${esc(instruction)}</div>` : ""}
      ${otherFlowBlock}${runningBlock}${errorBlock}${canceledBlock}${patchBlock}${noopBlock}${appliedBlock}${emptyBlock}
    </div>
    <div class="pb-hint">${esc(t("pb.edit.hint"))}</div>`;
}

function editHtml() {
  return DATA.real ? editHtmlReal() : editHtmlDemo();
}

function agentStatusChip() {
  if (state.applying) return { label: t("pb.agent.statusApplying"), tone: "draft" };
  if (state.agent === "running") return { label: t("pb.agent.statusRunning"), tone: "draft" };
  if (state.agent === "patch") return { label: t("pb.agent.statusPatch"), tone: "shadow" };
  if (state.agent === "error") return { label: t("pb.agent.statusError"), tone: "published" };
  if (state.agent === "canceled") return { label: t("pb.agent.statusCanceled"), tone: "published" };
  return { label: t("pb.agent.statusIdle"), tone: "published" };
}

function versionHtmlDemo() {
  const agentLabel = state.agent === "running" ? "运行中" : state.agent === "patch" ? "待确认" : "空闲";
  const agentTone = state.agent === "running" ? "draft" : state.agent === "patch" ? "shadow" : "published";
  return `
    <div class="pb-hint">切换版本只影响查看；任务提交时固定当时版本，运行中不换版。</div>
    <div class="pb-vlist">
      ${VERSIONS.map((v) => `<button class="pb-vitem ${state.version === v.id ? "on" : ""}" data-ver="${v.id}">
        <span class="top"><b>${esc(v.label)}</b><span class="pb-vst ${v.tone}">${esc(v.status)}</span></span>
        <span class="note">${esc(v.note)}</span>
        <span class="chg">${esc(v.changes.join(" · "))}</span>
      </button>`).join("")}
    </div>
    <div class="pb-agentcard">
      <div class="hd">Agent 后台任务<span class="pb-vst ${agentTone}">${agentLabel}</span></div>
      <div class="steps">
        <span class="${state.agent !== "idle" ? "on" : ""}">1 读取 IR</span>
        <span class="${state.agent !== "idle" ? "on" : ""}">2 生成补丁</span>
        <span class="${state.agent === "patch" ? "on" : ""}">3 校验</span>
        <span class="${state.agent === "patch" ? "on" : ""}">4 dry-run</span>
      </div>
      <div class="pb-hint">${state.agent === "running" ? "后台迭代中，不阻塞你切版本 / 看别的节点。" : state.agent === "patch" ? "补丁已生成，切到「修改」查看 diff。" : "在下方输入框下达修改指令。"}</div>
    </div>`;
}

function versionHtml() {
  if (!DATA.real) return versionHtmlDemo();
  const job = state.job;
  const chip = agentStatusChip();
  const progress = jobProgress(job);
  const summary = job?.summary || null;
  return `
    <div class="pb-hint">${esc(t("pb.version.hint"))}</div>
    <div class="pb-vlist">
      ${VERSIONS.map((v) => `<button class="pb-vitem ${state.version === v.id ? "on" : ""}" data-ver="${v.id}">
        <span class="top"><b>${esc(v.label)}</b><span class="pb-vst ${v.tone}">${esc(v.status)}</span></span>
        <span class="note">${esc(v.note)}</span>
        <span class="chg">${esc(v.changes.join(" · "))}</span>
      </button>`).join("")}
    </div>
    <div class="pb-agentcard">
      <div class="hd">${esc(t("pb.version.job"))}<span class="pb-vst ${chip.tone}">${esc(chip.label)}</span></div>
      ${job
        ? `<div class="pb-edit-meta">${esc(job.job_id || "")}${job.base_version ? ` · ${esc(t("pb.edit.base", { v: job.base_version }))}` : ""}${job.proposed_version ? ` · ${esc(t("pb.edit.proposed", { v: job.proposed_version }))}` : ""}${job.applied_version ? ` · ${esc(t("pb.agent.applied", { v: job.applied_version }))}` : ""}</div>
           ${stageBar(progress)}
           ${summary ? `<div class="pb-hint">${esc(pick(summary))}</div>` : ""}
           ${state.harnessError ? `<div class="pb-edit-error">${esc(state.harnessError)}</div>` : ""}
           ${state.appliedVersion ? `<div class="pb-hint">${esc(t("pb.agent.applied", { v: state.appliedVersion }))}</div>` : ""}
           ${state.appliedVersion && DATA.current?.source === "builtin" ? `<div class="pb-edit-note">${esc(t("pb.version.shadowed"))}</div>` : ""}`
        : `<div class="pb-hint">${esc(t("pb.version.noJob"))}</div>`}
    </div>`;
}

function validateHtml() {
  if (state.issues) {
    const c = state.issues.counters || {};
    const issues = state.issues.issues || [];
    const nodes = DATA.flow?.nodes?.length || 0;
    return `
    <div class="pb-checks">
      <div class="pb-check"><b style="color:var(--ok-ink)">${c.errors || 0}</b>错误</div>
      <div class="pb-check"><b style="color:var(--warn-ink)">${c.warnings || 0}</b>警告</div>
      <div class="pb-check"><b>${nodes}</b>节点</div>
    </div>
    ${issues.length
      ? issues.slice(0, 6).map((i) => `<div class="pb-issue"><span class="ico">!</span><span><b>${esc(i.node_id || i.code)}</b> ${esc(i.zh || i.en || i.code)}</span></div>`).join("")
      : `<div class="pb-hint">没有阻断问题；发布门禁仍需评测/评审。</div>`}
    <div class="pb-hint">来源：${esc(state.issues.source || "")} · publishable=${state.issues.publishable ? "true" : "false"} · ${esc(state.issues.version || "")}</div>`;
  }
  return `
    <div class="pb-checks">
      <div class="pb-check"><b style="color:var(--ok-ink)">0</b>错误</div>
      <div class="pb-check"><b style="color:var(--warn-ink)">2</b>警告</div>
      <div class="pb-check"><b>7</b>节点</div>
    </div>
    <div class="pb-issue"><span class="ico">!</span><span><b>示例数据。</b>接入后端后这里显示真实 validate 结果。</span></div>`;
}

function datasetHtml() {
  return `
    <div class="pb-hint">${esc(t("pb.datasetHint"))}</div>
    <div class="pb-table">
      <div class="pb-tr pb-th"><span>样本</span><span>类型</span><span>结果</span><span>准确率</span></div>
      ${SAMPLES.map((r) => `<div class="pb-tr"><span>${esc(r[0])}</span><span>${esc(r[1])}</span><span>${esc(r[2])}</span><span>${esc(r[3])}</span></div>`).join("")}
    </div>
    <div class="pb-metarow"><span>覆盖 93%</span><span>成本 $0.42</span><span>v1.1 86%</span></div>
    <button class="btn sm primary" style="width:100%;margin-top:6px;">${esc(t("pb.runAll"))}</button>`;
}

function toolsHtml() {
  return `
    <div class="pb-hint">${esc(t("pb.toolHint"))}</div>
    ${TOOLS.map((tool) => `<div class="pb-tool">
      <div class="top"><span class="nm">${esc(tool.name)}</span><span class="sc">${Math.round(tool.score * 100)}%</span></div>
      <div class="ly">${esc(tool.layer)}</div>
      <div class="rs">${esc(tool.reason)}</div>
      <button class="btn sm">加入流程</button>
    </div>`).join("")}`;
}

function renderPanel() {
  const node = nodeOf(state.selected);
  const body = state.tab === "explain" ? explainHtml(node)
    : state.tab === "edit" ? editHtml()
    : state.tab === "validate" ? validateHtml()
    : state.tab === "dataset" ? datasetHtml()
    : state.tab === "version" ? versionHtml()
    : toolsHtml();
  const host = document.getElementById("pbTabs");
  const bodyHost = document.getElementById("pbPanelBody");
  if (host) host.innerHTML = tabsHtml();
  if (bodyHost) bodyHost.innerHTML = body;
  document.querySelectorAll("[data-tab]").forEach((el) => {
    el.onclick = () => { state.tab = el.dataset.tab; renderPanel(); };
  });
  document.querySelectorAll("[data-ver]").forEach((el) => {
    el.onclick = () => changeVersion(el.dataset.ver);
  });
  // harness 面板里的动作（应用 / 取消 / 重试）统一在这里绑定。
  document.querySelectorAll("#pbPanelBody [data-pb-action]").forEach((el) => {
    el.onclick = (e) => {
      e.preventDefault();
      const act = el.dataset.pbAction;
      if (act === "apply") applyPendingJob();
      else if (act === "cancel") cancelPendingJob();
      else if (act === "retry") retryLastInstruction();
    };
  });
}

function bindAgentActions(el) {
  el.querySelectorAll("[data-pb-action]").forEach((btn) => {
    btn.onclick = (e) => {
      e.preventDefault();
      const act = btn.dataset.pbAction;
      if (act === "cancel") cancelPendingJob();
      else if (act === "retry") retryLastInstruction();
      else if (act === "open-edit") { state.tab = "edit"; renderAll(); }
    };
  });
}

function renderAgentLine() {
  const el = document.getElementById("pbAgentLine");
  if (!el) return;
  const btn = document.getElementById("pbSend");

  if (!DATA.real) {
    el.classList.remove("pb-agentline-live");
    const v = VERSIONS.find((x) => x.id === state.version) || VERSIONS[0];
    if (state.agent === "running") {
      el.innerHTML = `<span class="dot run"></span>Agent 后台迭代中 · 2/4 · 读取 IR → 生成补丁 → 校验`;
    } else if (state.agent === "patch") {
      el.innerHTML = `<span class="dot ok"></span>补丁已生成 · 0 error / 2 warning · 切到「修改」查看 diff`;
    } else {
      el.innerHTML = `<span class="dot"></span>Agent 空闲 · 当前 ${esc(v.label)} · 发送指令后后台迭代`;
    }
    if (btn) btn.disabled = state.agent === "running";
    return;
  }

  el.classList.add("pb-agentline-live");
  if (btn) btn.disabled = state.agent === "running" || state.applying;
  const v = VERSIONS.find((x) => x.id === state.version) || VERSIONS[0];
  const job = state.job;
  const progress = jobProgress(job);
  const ops = opsOf();
  const other = job && !jobBelongsHere(job) ? t("pb.agent.otherFlow", { flow: job.flow_id }) : "";

  if (state.applying) {
    el.innerHTML = `<span class="dot run"></span><span class="text">${esc(t("pb.agent.applying"))}</span>`;
    return;
  }
  if (state.appliedVersion) {
    el.innerHTML = `<span class="dot ok"></span><span class="text">${esc(t("pb.agent.applied", { v: state.appliedVersion }))}</span>`;
    return;
  }
  if (state.agent === "running") {
    const stage = progress.running ? stageLabel(progress.running.name)
      : progress.cursor ? stageLabel(progress.cursor.name) : "";
    const text = progress.hasSteps
      ? t("pb.agent.running", { done: progress.done, total: progress.total, stage })
      : t("pb.agent.runningNoSteps");
    el.innerHTML = `<span class="dot run"></span><span class="text">${esc(text)}</span>
      <button class="pb-link" data-pb-action="cancel">${esc(t("pb.agent.cancel"))}</button>`;
    bindAgentActions(el);
    return;
  }
  if (state.agent === "error") {
    el.innerHTML = `<span class="dot bad"></span><span class="text">${esc(t("pb.agent.error", { msg: state.harnessError || "" }))}</span>
      ${state.lastInstruction ? `<button class="pb-link" data-pb-action="retry">${esc(t("pb.agent.retry"))}</button>` : ""}
      <button class="pb-link" data-pb-action="open-edit">${esc(t("pb.agent.openEdit"))}</button>`;
    bindAgentActions(el);
    return;
  }
  if (state.agent === "canceled") {
    el.innerHTML = `<span class="dot"></span><span class="text">${esc(t("pb.agent.canceled"))}</span>
      ${state.lastInstruction ? `<button class="pb-link" data-pb-action="retry">${esc(t("pb.agent.retry"))}</button>` : ""}`;
    bindAgentActions(el);
    return;
  }
  if (state.agent === "patch") {
    if (!ops.length) {
      el.innerHTML = `<span class="dot ok"></span><span class="text">${esc(t("pb.agent.noop"))}</span>`;
      return;
    }
    const patchText = state.tab === "edit"
      ? t("pb.agent.patchHere", { n: ops.length })
      : t("pb.agent.patch", { n: ops.length });
    el.innerHTML = `<span class="dot ok"></span><span class="text">${esc(patchText)}${esc(other)}</span>
      <button class="pb-link" data-pb-action="open-edit">${esc(t("pb.agent.openEdit"))}</button>`;
    bindAgentActions(el);
    return;
  }
  el.innerHTML = `<span class="dot"></span><span class="text">${esc(t("pb.agent.idle", { v: v ? v.label : state.version }))}</span>`;
}

function renderAll() {
  const canvas = document.getElementById("pbCanvas");
  if (canvas) canvas.innerHTML = renderGraph();
  document.querySelectorAll("[data-node-id]").forEach((el) => {
    el.onclick = () => {
      state.selected = el.dataset.nodeId;
      state.tab = "explain";
      renderAll();
    };
  });
  document.querySelectorAll("[data-mode]").forEach((el) => {
    const unsupported = DATA.real && el.dataset.mode !== "pipeline";
    el.disabled = unsupported;
    el.title = unsupported ? "该模式尚未接入真实数据（示例数据不回退冒充）" : "";
    el.classList.toggle("on", el.dataset.mode === state.mode);
    el.onclick = () => {
      if (unsupported) return;
      state.mode = el.dataset.mode;
      state.selected = MODES[state.mode].selected;
      state.tab = "explain";
      renderAll();
    };
  });
  const note = document.getElementById("pbModeNote");
  if (note) note.textContent = t(MODES[state.mode].note);
  const sel = document.getElementById("pbVerSelect");
  if (sel) {
    // 版本列表会在 apply 后刷新（新版本号），选项不能只在首屏渲染一次。
    const want = VERSIONS.map((x) => x.id).join("|");
    if (sel.dataset.pbVersions !== want) {
      sel.innerHTML = VERSIONS.map((x) => `<option value="${esc(x.id)}">${esc(x.label)} · ${esc(x.status)}</option>`).join("");
      sel.dataset.pbVersions = want;
    }
    sel.value = state.version;
    sel.onchange = () => changeVersion(sel.value);
  }
  const v = VERSIONS.find((x) => x.id === state.version) || VERSIONS[0];
  const vnote = document.getElementById("pbVersionNote");
  if (vnote) vnote.textContent = state.versionError || t("pb.version.current", { v: v.label, status: v.status });
  syncHeader();
  renderAgentLine();
  renderPanel();
}

export async function view(ctx) {
  ctx.setTitle(t("pb.title"), t("pb.sub"));
  const wantedPack = new URLSearchParams(window.location.search).get("pack") || "";
  await loadRealData(wantedPack);
  ctx.main.innerHTML = `
  <div class="page-head-v3">
    <div><h1>${esc(t("pb.title"))}</h1><div class="sub">${esc(t("pb.sub"))}</div></div>
    <div class="row" style="gap:6px;">
      <button class="btn sm" id="pbVerify">${icon("check", { size: 13 })}${esc(t("pb.verify"))}</button>
      <button class="btn sm">${icon("play", { size: 13 })}${esc(t("pb.trial"))}</button>
      <button class="btn sm">${icon("layers", { size: 13 })}${esc(t("pb.dataset"))}</button>
      <button class="btn sm">${icon("sparkle", { size: 13 })}${esc(t("pb.generate"))}</button>
      <button class="btn sm primary">${esc(t("pb.publish"))}</button>
    </div>
  </div>

  <div class="pb-shell">
    <aside class="pb-rail">
      <div class="rail-h">${esc(t("pb.packs"))}</div>
      ${packRail()}
      <div class="rail-sep"></div>
      <div class="rail-h">${esc(t("pb.knowledge"))}</div>
      <div class="rail-kv" data-demo-knowledge><span>${esc(t("pb.docs"))}</span><b>24 份</b></div>
      <div class="rail-kv" data-demo-knowledge><span>${esc(t("pb.videos"))}</span><b>254 段</b></div>
      <div class="rail-kv" data-demo-knowledge><span>${esc(t("pb.chunks"))}</span><b>12.4k</b></div>
      <button class="btn sm" style="width:100%;margin-top:6px;">${icon("upload", { size: 12 })}${esc(t("pb.generate"))}</button>
    </aside>

    <section class="pb-center">
      <div class="pb-modebar">
        <div class="pb-modes">
          ${Object.entries(MODES).map(([id, m]) => `<button class="pb-mode ${state.mode === id ? "on" : ""}" data-mode="${id}">${esc(t(m.label))}</button>`).join("")}
        </div>
        <span class="pb-mode-note" id="pbModeNote">${esc(t(MODES[state.mode].note))}</span>
      </div>
      <div class="pb-canvas-head">
        <b id="pbCanvasTitle">铁路侵入 · 处理链路</b>
        <select class="pb-versel" id="pbVerSelect">
          ${VERSIONS.map((v) => `<option value="${v.id}" ${state.version === v.id ? "selected" : ""}>${v.label} · ${v.status}</option>`).join("")}
        </select>
        <span class="pb-vnote" id="pbVersionNote">当前 v1.2 · 草稿</span>
        <span class="pb-cap" id="pbCap">Claim 上限 <b>suspected</b></span>
      </div>
      <div class="pb-canvas" id="pbCanvas">${renderGraph()}</div>
      <div class="pb-legend">
        <span class="lg free">free</span><span class="lg measurement">measurement</span>
        <span class="lg semantics">semantics</span><span class="lg claim">claim</span><span class="lg report">report</span>
        <span class="lg policy">policy / unreviewed</span>
        <span class="sp"></span>
        <span class="pb-source" id="pbSource">知识源：24 文档 · 254 视频 · 12.4k 片段</span>
      </div>
      <div class="pb-dock">
        <div class="pb-composer-box">
          <textarea id="pbInstruction" rows="2" placeholder="${esc(t("pb.composer.ph"))}"></textarea>
          <div class="pb-composer-foot">
            <button class="pb-round" type="button" title="${esc(t("pb.composer.attach"))}" disabled>${icon("plus", { size: 15 })}</button>
            <button class="pb-scope" type="button" title="${esc(t("pb.composer.scopeTitle"))}">${icon("grid", { size: 13 })}${esc(t("pb.composer.scope"))}<span class="pb-caret">⌄</span></button>
            <span class="pb-spacer"></span>
            <button class="pb-model" type="button" title="${esc(t("pb.composer.modelTitle"))}">${esc(t("pb.composer.modelDefault"))}<span class="pb-caret">⌄</span></button>
            <button class="pb-round" type="button" title="${esc(t("pb.composer.voice"))}" disabled>${icon("mic", { size: 15 })}</button>
            <button class="pb-send" id="pbSend" type="button" title="${esc(t("pb.composer.send"))}">${icon("arrowUp", { size: 16 })}</button>
          </div>
        </div>
        <div class="pb-agentline" id="pbAgentLine"></div>
      </div>
    </section>

    <aside class="pb-panel">
      <div class="pb-panel-h">${icon("settings", { size: 13 })}${esc(t("pb.inspector"))}<span class="pb-proto" id="pbProto">${esc(t("pb.proto"))}</span></div>
      <div class="pb-tabs" id="pbTabs"></div>
      <div class="pb-panel-body" id="pbPanelBody"></div>
    </aside>
  </div>`;

  renderAll();
  if (DATA.real) ctx.main.querySelectorAll("[data-demo-knowledge]").forEach((el) => { el.style.display = "none"; });

  const verifyBtn = ctx.main.querySelector("#pbVerify");
  if (verifyBtn) verifyBtn.onclick = async () => {
    if (!DATA.real || !state.flowId) { state.tab = "validate"; renderAll(); return; }
    verifyBtn.disabled = true;
    try {
      state.issues = await validatePlaybook(state.flowId);
      state.tab = "validate";
    } catch (err) {
      state.issues = { publishable: false, counters: { errors: 1, warnings: 0 }, issues: [{ node_id: "", zh: `校验失败：${err.zh || err.code}`, code: err.code }], source: "api" };
      state.tab = "validate";
    } finally {
      verifyBtn.disabled = false;
      renderAll();
    }
  };

  const input = ctx.main.querySelector("#pbInstruction");
  const sendBtn = ctx.main.querySelector("#pbSend");
  if (sendBtn) sendBtn.onclick = sendInstruction;
  if (input) input.onkeydown = (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendInstruction();
      return;
    }
    if (e.key === "Escape") {
      // 运行中先确认再取消；空闲时清空输入（指令历史仍保留 lastInstruction）。
      if (DATA.real && (state.agent === "running" || state.applying)) {
        e.preventDefault();
        if (window.confirm(t("pb.cancelConfirm"))) cancelPendingJob();
      } else if (input.value) {
        e.preventDefault();
        input.value = "";
      }
    }
  };

  ctx.main.querySelectorAll("[data-pack]").forEach((el) => {
    el.onclick = async () => {
      const pack = PACKS.find((p) => p.id === el.dataset.pack);
      if (!pack) return;
      ctx.main.querySelectorAll("[data-pack]").forEach((x) => x.classList.remove("on"));
      el.classList.add("on");
      state.mode = "pipeline";
      state.tab = "explain";
      if (DATA.real && pack.flowId) {
        try { await selectRealFlow(pack.flowId); } catch (err) { console.info("flow load failed", err?.code || err); }
      } else {
        state.selected = "dwell";
      }
      renderAll();
    };
  });
}
