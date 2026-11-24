# -*- coding: utf-8 -*-
"""Archify: openjiuwen 缺陷三图（架构定位 / 分布树 / 时间线）。
Typed JSON IR -> 原子校验 -> 自包含 HTML（内联 CSS/JS，暗色马卡龙规范）。
"""
import json, os, re, html

OUT = "deliverables/openjiuwen-diagrams-2026-11-23"
os.makedirs(OUT + "/ir", exist_ok=True)

BG, PANEL, NODE, NODE_HOVER = "#0e0f13", "#16181f", "#1b1d27", "#21252f"
TEXT, DIM, BORDER = "#e8e9ed", "#9aa0ad", "#2a2e3a"
PINK, MINT, PURPLE, BLUE, YELLOW, PEACH = "#f7a8c4", "#8fd9c0", "#c4b5f0", "#a8d8f0", "#f5e6a8", "#f7c8a8"
SEV_COLOR = {"P0": PINK, "P1": YELLOW, "P2": BLUE}
FONT = '"Noto Sans SC","PingFang SC","Microsoft YaHei",-apple-system,"Segoe UI",sans-serif'

def esc(s):
    return html.escape(str(s), quote=True)

def has_cn(s):
    return bool(re.search(r"[\u4e00-\u9fff]", s))

# ---------------------------------------------------------------- 缺陷数据
DEFECTS = [
 dict(id="S1", sev="P0", mod="主循环", title="触顶错误文本当正常答案返回",
      where="react_agent.py:1332",
      defect="ReActAgent 达到 max_iterations 时不抛异常，返回 {\"output\":\"Max iterations reached without completion\",\"result_type\":\"error\"}——错误散文与正常答案共用同一个 output 字段，仅靠 result_type 区分。",
      impact="2026-11-19 真实 run_537338a5f09cfc65：旧子串判断失配，错误串流入 claim/独立复核，用户看到莫名其妙的「未通过复核命题」。",
      fix="harness/runtime.py:635-654（050）：同时检查 result_type==\"error\" 与两种措辞；回退最后一次真实模型内容，否则抛 BudgetExceeded。",
      suggest="触顶抛类型化异常，或返回结构化 status + 已收集的部分结果；错误散文不得进入 output；result_type 取值集合写进公开契约并承诺兼容。"),
 dict(id="S2", sev="P0", mod="Schema 生成", title="Any 参数生成无 type schema，工具静默废掉",
      where="type_schema_extractor.py:50 / callable_schema_extractor.py:241",
      defect="Any 被映射为空 schema {}，生成的参数说明没有 type；additionalProperties=false。模型无从构造参数，注册与运行均不报警。",
      impact="T183（commit c22c7db，11-17）：zoom.roi、measure.track_pair/entity_pair 从未成功执行，MINERVA 空间题必然失败。11-23 本机复现确证 schema 无 type。",
      fix="工具注解由 Any 改为 dict/list，生成 {\"type\":\"object\"}/{\"type\":\"array\"}（commit c22c7db）。",
      suggest="Any 映射为带说明的宽松 schema，或注册期发出 warning；校验侧对无 type 字段放行任意值；文档明示「Any 参数对模型不可见」。"),
 dict(id="S3", sev="P0", mod="工具执行", title="同步工具在事件循环上执行：假并行+阻塞+取消失效",
      where="function.py:82-85 / ability_manager.py:518",
      defect="ability_manager.execute 用 asyncio.gather 宣称并行，但 LocalFunction.invoke 对同步函数直接在事件循环调用函数体：同轮工具实际串行，循环被阻塞，steering/超时取消全部失效。",
      impact="050 §1.3 取证：plain ReAct 路径并行从未生效；解码/检测数秒内整个系统卡住；长视频吞吐被锁死。",
      fix="session/runtime.py:1541-1593：_ParallelLocalFunction 子类 + asyncio.to_thread + Semaphore 有界并发（049/051，11-21 提交）。plain ReAct 路径仍串行（如实）。",
      suggest="同步函数一律 await asyncio.to_thread(...) 或 executor 执行；修复前在文档明确「同步工具会阻塞事件循环」。"),
 dict(id="S4", sev="P0", mod="资源管理", title="全局工具注册表无会话隔离",
      where="runner.py:749 / tool_manager.py:43-47",
      defect="Runner.resource_mgr 是类级全局单例，工具按 card.id 存全局 dict；重复 id 直接 raise ValueError(\"already exist tool\")；get_tool 不按 session 收窄。",
      impact="多租户并发同名工具：第二个 run 注册失败，或先结束 run 的 remove_tool 与仍在运行的 run 竞态。",
      fix="harness/runtime.py:420-421：每 run 唯一 card id panoptes.{run_id}.{name} + 结束清理（011，10-27）。",
      suggest="资源注册表按 session/agent 作用域隔离，或提供 run-scoped 注册 API；重复 id 行为写进契约。"),
 dict(id="S5", sev="P0", mod="日志", title="默认 INFO 日志把 prompt/工具结果写盘",
      where="core/common/logging/default/constant.py:6-22",
      defect="DEFAULT_INNER_LOG_CONFIG：level=INFO、output=[console,file]、log_path=./logs/、propagate=True；INFO 级打印完整 prompt 与工具结果。",
      impact="logs/logs/run/jiuwen.log 实测 2.5MB/26,433 行，2026-11-23 仍在写入；注册噪声重复 1,384–1,446 次。多租户隐私/合规风险。",
      fix="harness/runtime.py:55-65 configure_sdk_logging()：导入 agent 前压到 ERROR + 仅 console + 禁 propagate（011 定型）。对加载顺序敏感。",
      suggest="默认 WARNING、默认不写文件；prompt/工具内容永不进 INFO，需显式 debug 开关 + 脱敏；注册日志降 DEBUG 并去重。"),
 dict(id="S6", sev="P0", mod="Web 工具", title="fetch 无 SSRF 防护 + jina 回退外发 URL + 厂商白名单 typo",
      where="harness/tools/web_tools.py:1429 / 1344-1347 / 88-90",
      defect="① _fetch_webpage_sync 对任意 URL requests.get，无内网/元数据地址/协议/重定向校验；② 401/403/429 时自动把完整 URL 转发 https://r.jina.ai/{url}（可能含签名令牌）；③ 内置 no_proxy 硬编码华为内网 IP 10.155.97.247，且 .myhuaweicloud.coms 拼写错误致绕过失效。",
      impact="模型驱动 URL 可被提示注入指使打内网（SSRF）；②③ 为 11-23 本次审计新发现，此前零记录。",
      fix="general_tools.py 自研受控抓取（公网/端口/重定向/体积/超时收口），平台永不用 SDK fetch（011，10-27）。",
      suggest="默认 SSRF 闸（拒私网/链路本地/元数据地址、限协议与重定向）；jina 回退显式 opt-in 并告知 URL 外发；删除厂商私有配置、修正 typo。安全项建议私有披露。"),
 dict(id="S7", sev="P0", mod="工具执行", title="被包装的 async 工具返回未 await 协程 → pickle 崩溃",
      where="function.py:82-85 → ability_manager.py:654 → checkpointer/persistence.py:78",
      defect="invoke 只按 iscoroutinefunction(self._func) 判断；同步 wrapper 包 async 体时返回协程对象，原始 result 进入会话状态，checkpointer pickle 序列化崩溃：cannot pickle 'coroutine' object。",
      impact="049：给 async 工具加策略/预算包装（标准集成动作）即整轮崩溃，错误难懂。",
      fix="harness/policy.py:137-142：保形包装——原工具 async 则 wrapper 必须 async。",
      suggest="invoke 检测到返回值是 coroutine 时要么 await、要么立即抛清晰错误，不要让 pickle 在下游背锅。"),
 dict(id="S8", sev="P1", mod="主循环与结果契约", title="最终结果不含 usage，成本审计默认失明",
      where="react_agent.py invoke 结果 / AFTER_MODEL_CALL 回调",
      defect="Runner.run_agent 最终 dict 只有 output/result_type；用量只在流式 chunk 与 AFTER_MODEL_CALL 的 response.usage_metadata 上。",
      impact="002 真实复跑：P2 agent token 一直记 0（commit f5c1bc1，10-21）。",
      fix="harness/runtime.py:348-382：注册 AFTER_MODEL_CALL 回调累计 input/output；取不到保持 available=False，不伪造 0。",
      suggest="invoke 结果附带聚合 usage（input/output/calls）——计费与预算系统的硬需求。"),
 dict(id="S9", sev="P1", mod="模型客户端", title="重试语义双客户端不一致 + 默认 3 次重试、无输出上限",
      where="llm/schema/config.py:35 / openai_model_client.py:133 / inference_affinity_model_client.py:542",
      defect="max_retries 默认 3：OpenAI 客户端传给 OpenAI SDK（重试语义，最多 4 次尝试）；亲和客户端用 range(max_retries)（尝试语义，0=一次不发）。同一字段两种语义；max_tokens 默认无上限。",
      impact="成本/时延放大；「未调用」被伪装成模型失败（与我们 011/052 自研客户端踩过的坑同形）。语义不一致为本次审计新发现。",
      fix="harness/runtime.py:384-395：显式 max_retries=2 + max_tokens 2000/8192。",
      suggest="统一语义（建议 attempts=retries+1）；默认 retries≤1；文档写明每个客户端的解释；要求显式 max_tokens。"),
 dict(id="S10", sev="P1", mod="上下文引擎", title="ContextEngine 默认无上限 + 默认 token 计数器不准/依赖网络",
      where="context_engine/schema/config.py:51-55 / token/tiktoken_counter.py:34-38",
      defect="窗口/轮次上限默认全 None=不限制；TiktokenCounter 对非 OpenAI 模型一律回退 cl100k_base（计数失真），tiktoken.get_encoding 首次使用需联网下载 BPE。",
      impact="050 §1.3：主循环每轮 10–45s 且随上下文增长；离线/代理受限环境可能失败或挂起。",
      fix="自研 VisualWorkingMemory + 分层折叠/窗口策略（045/047/049/054），绕开默认引擎。",
      suggest="提供安全默认窗口策略；计数器按模型族适配或允许离线 encoding；文档明确默认计数器误差边界。"),
 dict(id="S11", sev="P1", mod="会话存储", title="会话状态 pickle 序列化 + 全局 Runner 残留",
      where="checkpointer/persistence.py:78,574 / inmemory.py:396,445 / runner.py:1058",
      defect="checkpointer 默认 create_serializer(\"pickle\")；GLOBAL_RUNNER 持有会话直到显式 Runner.release(session_id)。",
      impact="持久化状态落在共享/不可信存储时，反序列化即任意代码执行面；漏调 release 内存持续增长。本次审计新发现。",
      fix="harness/runtime.py:554-558：_run_coro finally 中 Runner.release（异常被吞，无观测出口）。",
      suggest="JSON-safe 序列化或至少文档级安全警告 + 可选安全 serde；会话 TTL 自动回收；release 失败可观测。"),
 dict(id="S12", sev="P1", mod="Schema 校验", title="严格校验无归一化，错误信息不透明",
      where="core/common/utils/schema_utils.py:24",
      defect="format_with_schema 直接 pydantic DynamicModel 硬校验，无 coercion/归一层；报错是 pydantic 原文（ValidationError [189001] ...），模型读不懂、难自纠。",
      impact="T182（commit d96b608）：真实模型输出形态稍有出入，16/16 次调用全被拒、零观测；053 DynamicModel 错误。",
      fix="session/runtime.py:1519-1538 _normalize_tool_envelope_inputs：模型边界归一（flat→envelope、整数→维度等），053 增强。",
      suggest="提供可选宽松归一模式（字符串数字→int、flat→envelope 等常见形态）；校验错误转成模型可执行的结构化提示。"),
 dict(id="S13", sev="P1", mod="主循环与结果契约", title="危险默认值：max_iterations=5、无墙钟预算",
      where="react_agent.py:168",
      defect="max_iterations 默认 5，对工具密集型 agent 极易触顶；无原生墙钟预算/进度感知停止。触顶即掉进 S1 的毒答案。",
      impact="024 期固定 130s 墙钟跑不完 411s 视频（T183）；复杂任务默认 5 轮不够。",
      fix="HarnessBudget + LoopThread.submit(timeout=...) + 墙钟随视频时长伸缩（commit c22c7db）。",
      suggest="默认值调高或要求显式配置；提供原生 wall-clock 与「无进展 N 轮」停止钩子。"),
 dict(id="S14", sev="P2", mod="工具接口", title="@tool 返回 Tool 对象，标准包装破坏注册",
      where="core/foundation/tool/tool.py / runner 注册校验",
      defect="@tool 返回 LocalFunction（Tool 子类）；functools.wraps 包装降级成 function → Runner 报 expected Tool, got function；schema 靠签名生成，*args/**kwargs 包装让参数对模型不可见。",
      impact="每个集成方加中间件都要踩坑，只能改私有内部。",
      fix="harness/runtime.py:444-449：替换私有 fn._func，保留 Tool 类型与已生成 schema；policy.py:139-140 用 functools.wraps 保留原签名。",
      suggest="提供官方「中间件/包装」API，保留 Tool 类型与 schema；文档说明签名约束。"),
 dict(id="S15", sev="P2", mod="Runner 门面", title="Runner 强依赖常驻事件循环，无同步门面",
      where="core/runner/runner.py",
      defect="Runner.run_agent 为 async 且依赖常驻 asyncio 事件循环；同步 Web 框架必须自建循环线程。",
      impact="接入成本高；超时取消与同步工具互相纠缠（见 S3）。",
      fix="harness/runtime.py:68-110 LoopThread：专用守护线程 + run_coroutine_threadsafe（002，10-20）。",
      suggest="提供 run_agent_sync 或托管循环选项。"),
 dict(id="S16", sev="P2", mod="Schema 生成", title="schema 映射有损：多类型 Optional 失真、nullable 非标准",
      where="type_schema_extractor.py:60-79",
      defect="多类型 Optional[Union[...]] 被映射为 {\"type\":\"object\"}（信息丢失）；nullable:true 是 OpenAPI 方言而非标准 JSON Schema。",
      impact="模型拿到的参数说明书质量下降；严格校验器可能忽略 nullable。本次审计新发现。",
      fix="规避：平台工具不使用该注解形态。",
      suggest="用 anyOf + 标准 type/null 表达；nullable 改为 JSON Schema 标准写法。"),
]
with open(OUT + "/defects.json", "w", encoding="utf-8") as f:
    json.dump(DEFECTS, f, ensure_ascii=False, indent=1)

# ---------------------------------------------------------------- 图 1 IR：架构
W1_NODES = [
 ("w1", "ToolPolicy 保形包装", "修复 S7·S14"), ("w2", "工具并行执行子类", "修复 S3 · 子类化 invoke"),
 ("w3", "参数边界归一", "修复 S12"), ("w4", "每 run 唯一 card id", "修复 S4"),
 ("w5", "导入前日志压制", "修复 S5"), ("w6", "usage 回调累计", "修复 S8"),
 ("w7", "显式重试/输出上限", "修复 S9"), ("w8", "HarnessBudget 墙钟预算", "修复 S1·S13"),
 ("w9", "自研受控抓取", "替代 S6"), ("w10", "LoopThread 常驻循环", "修复 S15"),
 ("w11", "视觉工作记忆折叠", "替代 S10 · VWM"), ("w12", "会话显式释放", "缓解 S11 · finally"),
]
S1_NODES = [
 ("s4", "工具 schema 生成器", "type_schema_extractor.py:50", [("S2", "P0"), ("S16", "P2")]),
 ("s5", "SchemaUtils 校验", "schema_utils.py:24", [("S12", "P1")]),
 ("s2", "工具并行执行器", "ability_manager.py:518", [("S3", "P0")]),
 ("s1", "ReActAgent 主循环", "react_agent.py:1332 / 168", [("S1", "P0"), ("S8", "P1"), ("S13", "P1")]),
 ("s8", "模型客户端 ×2", "config.py:35 / affinity:542", [("S9", "P1")]),
 ("s7", "ContextEngine/计数器", "config.py:51-55", [("S10", "P1")]),
 ("s12", "@tool 装饰器/Runner", "tool.py / runner.py", [("S14", "P2"), ("S15", "P2")]),
 ("s6", "全局工具注册表", "tool_manager.py:43-47", [("S4", "P0")]),
 ("s3", "本地工具调用", "function.py:82-85", [("S3", "P0"), ("S7", "P0")]),
 ("s10", "日志系统", "constant.py:6-22", [("S5", "P0")]),
 ("s9", "会话存档 pickle", "persistence.py:78", [("S11", "P1")]),
 ("s11", "网页抓取工具", "web_tools.py:1429 / 1346", [("S6", "P0")]),
]
arch_ir = {
    "type": "architecture", "locale": "zh-CN",
    "title": "openjiuwen 缺陷定位架构图",
    "scope": "视频分析平台对话/调查链路 · openjiuwen 0.1.11 · S1–S16 缺陷位置与本地补丁对应",
    "nodes": [], "edges": [], "boundaries": ["我们的平台（我们的代码）", "我们的适配层 harness · 12 个补丁（我们的代码）",
                                              "openjiuwen SDK 0.1.11（缺陷位置）", "外部"],
}
COLX = [60 + i * 250 for i in range(6)]  # w=232 gap=18
for i, (nid, lab, sub) in enumerate(W1_NODES):
    r, c = divmod(i, 6)
    arch_ir["nodes"].append(dict(id=nid, label=lab, sub=sub, kind="workaround",
                                 x=COLX[c], y=230 + r * 122, w=232, h=104))
for i, (nid, lab, where, badges) in enumerate(S1_NODES):
    r, c = divmod(i, 6)
    arch_ir["nodes"].append(dict(id=nid, label=lab, sub=where, kind="sdk", badges=badges,
                                 x=COLX[c], y=545 + r * 215, w=232, h=170))
arch_ir["nodes"] += [
 dict(id="browser", label="用户浏览器 / 聊天页", kind="entry", x=60, y=60, w=240, h=70),
 dict(id="api", label="平台 API", sub="/api/agent/chat", kind="service", x=380, y=60, w=260, h=70),
 dict(id="core", label="agent 核心", sub="路由 / 会话 / 诚实门", kind="service", x=720, y=60, w=300, h=70),
 dict(id="gateway", label="模型网关", sub="OpenAI 兼容 HTTPS", kind="network", x=1310, y=1030, w=232, h=80),
 dict(id="jina", label="r.jina.ai 第三方", sub="S6 外发通道", kind="external", x=1040, y=1030, w=240, h=80),
 dict(id="disk", label="宿主磁盘 ./logs/", sub="S5 默认落盘", kind="store", x=700, y=1030, w=220, h=80),
]
E = lambda a, b, lab, pts, style="solid", color=None, **kw: dict(
    frm=a, to=b, label=lab, points=pts, style=style, color=color, **kw)
arch_ir["edges"] = [
 E("browser", "api", "HTTPS", [(300, 95), (380, 95)]),
 E("api", "core", "", [(640, 95), (720, 95)]),
 E("core", "s1", "经补丁层装配（12 个 workaround）", [(801, 130), (801, 600), (810, 600)], "thick",
   label_pos=(801, 497)),
 E("s1", "s2", "同轮工具调用", [(830, 715), (830, 737), (700, 737), (700, 715)], label_pos=(765, 729)),
 E("s2", "s3", "gather 实际串行 [S3]", [(676, 715), (676, 760)], label_pos=(676, 751)),
 E("s3", "s5", "参数校验 [S12]", [(620, 760), (470, 715)], label_pos=(520, 729)),
 E("s12", "s4", "签名→schema [S2]", [(176, 760), (176, 715)]),
 E("s12", "s6", "全局注册 [S4]", [(292, 845), (310, 845)], label_rot=-90),
 E("s1", "s8", "每轮模型调用", [(1042, 630), (1060, 630)], label_rot=-90),
 E("s8", "gateway", "HTTPS", [(1176, 545), (1176, 524), (1566, 524), (1566, 1070), (1542, 1070)]),
 E("s1", "s7", "上下文窗口", [(990, 715), (990, 737), (1426, 737), (1426, 715)]),
 E("s1", "s9", "save_contexts [S11]", [(860, 715), (1176, 760)]),
 E("s11", "jina", "401/403/429 转发完整 URL [S6]", [(1426, 930), (1160, 1030)], "dash", PINK),
 E("s10", "disk", "INFO 默认写盘 [S5]", [(926, 930), (810, 1030)], "dash", YELLOW),
]

# ---------------------------------------------------------------- 图 2 IR：分布树
TREE = {
    "P0 致命 ×7": {
        "主循环 ×1": ["S1"], "Schema 生成 ×1": ["S2"], "工具执行 ×2": ["S3", "S7"],
        "资源管理 ×1": ["S4"], "日志 ×1": ["S5"], "Web 工具 ×1": ["S6"]},
    "P1 高风险 ×6": {
        "主循环与结果契约 ×2": ["S8", "S13"], "模型客户端 ×1": ["S9"],
        "上下文引擎 ×1": ["S10"], "会话存储 ×1": ["S11"], "Schema 校验 ×1": ["S12"]},
    "P2 工效学 ×3": {
        "Schema 生成 ×1": ["S16"], "工具接口 ×1": ["S14"], "Runner 门面 ×1": ["S15"]},
}
D = {d["id"]: d for d in DEFECTS}
tree_ir = {"type": "tree", "locale": "zh-CN", "title": "openjiuwen 缺陷分布树（严重度 → 模块 → 缺陷）",
           "root": {"id": "root", "label": "openjiuwen 缺陷 ×16", "children": []}}
for sev, mods in TREE.items():
    sn = {"id": sev[:2], "label": sev, "children": []}
    for mod, ids in mods.items():
        mn = {"id": sev[:2] + "-" + mod, "label": mod, "children": []}
        for sid in ids:
            mn["children"].append({"id": sid, "label": f"{sid} {D[sid]['title']}", "sub": D[sid]["where"]})
        sn["children"].append(mn)
    tree_ir["root"]["children"].append(sn)

# ---------------------------------------------------------------- 图 3 IR：时间线
tl_ir = {"type": "timeline", "locale": "zh-CN", "title": "缺陷发现与修复时间线（2026-10-20 → 11-23，Asia/Shanghai）",
         "lanes": ["P0 致命", "P1 高风险", "P2 工效学", "本次审计新发现"],
         "events": [
 dict(ts="2026-10-20", lane="P2 工效学", label="002：S14/S15 接口与事件循环补丁", ids=["S14", "S15"]),
 dict(ts="2026-10-21", lane="P1 高风险", label="002：S8 usage 回调（f5c1bc1）", ids=["S8"]),
 dict(ts="2026-10-27", lane="P0 致命", label="011：S4/S5/S6 三个补丁定型", ids=["S4", "S5", "S6"]),
 dict(ts="2026-11-01", lane="P1 高风险", label="024：S13 预算/迭代上限", ids=["S13"]),
 dict(ts="2026-11-17", lane="P0 致命", label="T183：S2 Any schema 修复（c22c7db）", ids=["S2"]),
 dict(ts="2026-11-17", lane="P1 高风险", label="T182：S12 边界归一（d96b608）", ids=["S12"]),
 dict(ts="2026-11-19", lane="P0 致命", label="049：S7 async 保形包装", ids=["S7"]),
 dict(ts="2026-11-19", lane="P0 致命", label="050/051：S1 事故取证+修复 · S3 假并行取证→并行子类", ids=["S1", "S3"], span=3),
 dict(ts="2026-11-21", lane="P1 高风险", label="053：S12 归一增强", ids=["S12"]),
 dict(ts="2026-11-23", lane="本次审计新发现", label="新发现：S6 jina 外发/no_proxy typo · S9 重试语义 · S10 计数器 · S11 pickle · S16 映射失真",
      ids=["S6", "S9", "S10", "S11", "S16"], wide=True),
]}

for name, ir in (("architecture", arch_ir), ("distribution-tree", tree_ir), ("timeline", tl_ir)):
    with open(f"{OUT}/ir/{name}.json", "w", encoding="utf-8") as f:
        json.dump(ir, f, ensure_ascii=False, indent=1)

# ---------------------------------------------------------------- 校验
report = []
def check(cond, rule, subject, evidence, fix):
    report.append(dict(ok=bool(cond), rule=rule, subject=subject, evidence=evidence, fix=fix))

def rects_overlap(a, b):
    return a["x"] < b["x"] + b["w"] and b["x"] < a["x"] + a["w"] and a["y"] < b["y"] + b["h"] and b["y"] < a["y"] + a["h"]

ns = arch_ir["nodes"]
for i in range(len(ns)):
    for j in range(i + 1, len(ns)):
        if rects_overlap(ns[i], ns[j]):
            check(False, "NODE_OVERLAP", f"{ns[i]['id']}~{ns[j]['id']}", "矩形相交", "调整坐标")
check(True, "NODE_OVERLAP", "architecture", f"{len(ns)} 节点两两无重叠", "-")
for n in ns:
    check(n["label"] and has_cn(n["label"]), "LABEL_CN", n["id"], n["label"], "标签须非空中文")
ids = {n["id"] for n in ns}
for e in arch_ir["edges"]:
    check(e["frm"] in ids and e["to"] in ids, "EDGE_REF", f"{e['frm']}~{e['to']}", "端点存在", "-")
leaves = []
def walk(n):
    if not n.get("children"):
        leaves.append(n)
    for c in n.get("children", []):
        walk(c)
walk(tree_ir["root"])
check(len(leaves) == 16, "TREE_LEAVES", "distribution", f"{len(leaves)} 叶=16 缺陷", "-")
for l in leaves:
    check(has_cn(l["label"]), "LABEL_CN", l["id"], l["label"], "-")
check(len(tl_ir["events"]) == 10, "TL_EVENTS", "timeline", "10 组事件", "-")
fails = [r for r in report if not r["ok"]]
print(f"VALIDATE: {len(report)} checks, {len(fails)} failures")
for r in fails:
    print("  REPAIR:", json.dumps(r, ensure_ascii=False))
if fails:
    raise SystemExit(1)

# ---------------------------------------------------------------- SVG 渲染 helpers
def svg_open(w, h):
    return (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}" '
            f'font-family={esc(FONT)} style="max-width:100%;height:auto">')

def node_svg(n, accent, badge_html="", sub_color=DIM, title_extra=""):
    x, y, w, h = n["x"], n["y"], n["w"], n["h"]
    border = n.get("border", accent)
    bw = n.get("bw", 1.4)
    s = (f'<g class="node" data-id="{n["id"]}" style="cursor:pointer">'
         f'<title>{esc(n["label"])}{title_extra}</title>'
         f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="14" fill="{NODE}" stroke="{border}" stroke-width="{bw}"/>'
         f'<circle cx="{x+16}" cy="{y+18}" r="4" fill="{accent}"/>'
         f'<text x="{x+28}" y="{y+23}" font-size="13.5" font-weight="600" fill="{TEXT}">{esc(n["label"])}</text>')
    if n.get("sub"):
        s += f'<text x="{x+16}" y="{y+44}" font-size="10.5" fill="{sub_color}">{esc(n["sub"])}</text>'
    s += badge_html + "</g>"
    return s

def badges_svg(n):
    if not n.get("badges"):
        return ""
    x, y = n["x"] + 16, n["y"] + 62
    s = ""
    for sid, sev in n["badges"]:
        c = SEV_COLOR[sev]
        s += (f'<rect x="{x}" y="{y}" width="64" height="24" rx="12" fill="{c}"/>'
              f'<text x="{x+32}" y="{y+16}" font-size="11" font-weight="700" fill="#14161c" text-anchor="middle">{sid} {sev}</text>')
        x += 72
        if x > n["x"] + n["w"] - 70:
            x = n["x"] + 16
            y += 30
    return s

def edge_svg(e, marker="arrow"):
    pts = e["points"]
    d = "M " + " L ".join(f"{p[0]} {p[1]}" for p in pts)
    color = e.get("color") or DIM
    dash = ' stroke-dasharray="6 5"' if e["style"] == "dash" else ""
    wdt = 2.4 if e["style"] == "thick" else 1.5
    s = (f'<g class="edge" data-from="{e["frm"]}" data-to="{e["to"]}">'
         f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{wdt}"{dash} marker-end="url(#{marker})"/>')
    if e["label"]:
        mid = pts[len(pts) // 2]
        lx, ly = (pts[0][0] + pts[-1][0]) / 2, (pts[0][1] + pts[-1][1]) / 2
        if len(pts) > 2:
            lx, ly = mid[0], mid[1] - 8
        if e.get("label_pos"):
            lx, ly = e["label_pos"]
        bw = len(e["label"]) * 11.2 + 12
        lab = (f'<rect x="{lx - bw/2}" y="{ly - 13}" width="{bw}" height="18" rx="6" fill="{BG}" opacity="0.92"/>'
               f'<text x="{lx}" y="{ly}" font-size="11" fill="{color if e.get("color") else DIM}" text-anchor="middle">{esc(e["label"])}</text>')
        if e.get("label_rot"):
            lab = f'<g transform="rotate({e["label_rot"]} {lx} {ly})">{lab}</g>'
        s += lab
    return s + "</g>"

def band_svg(x, y, w, h, label, color):
    return (f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="16" fill="{PANEL}" stroke="{color}" '
            f'stroke-width="1.2" stroke-dasharray="7 6"/>'
            f'<rect x="{x+14}" y="{y-11}" width="{len(label)*12.4+24}" height="22" rx="11" fill="{BG}" stroke="{color}" stroke-width="1"/>'
            f'<text x="{x+26}" y="{y+4}" font-size="12" font-weight="600" fill="{color}">{esc(label)}</text>')

def markers():
    return ('<defs>'
            f'<marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
            f'<path d="M 0 0 L 10 5 L 0 10 z" fill="{DIM}"/></marker>'
            f'<marker id="arrow-pink" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
            f'<path d="M 0 0 L 10 5 L 0 10 z" fill="{PINK}"/></marker>'
            f'<marker id="arrow-yellow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
            f'<path d="M 0 0 L 10 5 L 0 10 z" fill="{YELLOW}"/></marker>'
            '</defs>')

# ---------------------------------------------------------------- 图 1 渲染
def render_arch():
    W, H = 1600, 1150
    s = svg_open(W, H) + markers()
    s += band_svg(40, 20, 1520, 150, "我们的平台（我们的代码）", PINK)
    s += band_svg(40, 200, 1520, 280, "我们的适配层 harness · 12 个补丁（我们的代码）", MINT)
    s += band_svg(40, 510, 1520, 450, "openjiuwen SDK 0.1.11（缺陷位置）", PURPLE)
    s += band_svg(40, 990, 1520, 140, "外部", BLUE)
    for e in arch_ir["edges"]:
        mk = "arrow-pink" if e.get("color") == PINK else ("arrow-yellow" if e.get("color") == YELLOW else "arrow")
        s += edge_svg(e, mk)
    kind_accent = {"entry": PINK, "service": PINK, "workaround": MINT, "sdk": PURPLE,
                   "network": BLUE, "external": PURPLE, "store": MINT}
    for n in arch_ir["nodes"]:
        acc = kind_accent[n["kind"]]
        extra = ""
        if n["kind"] == "sdk":
            sevs = [sev for _, sev in n["badges"]]
            top = "P0" if "P0" in sevs else ("P1" if "P1" in sevs else "P2")
            n = dict(n, border=SEV_COLOR[top], bw=2.2 if top == "P0" else 1.6)
            extra = " · " + " ".join(f"{sid}({sev})" for sid, sev in n["badges"])
        if n["kind"] == "workaround":
            n = dict(n, sub_color=MINT)
        s += node_svg(n, acc, badges_svg(n), sub_color=n.get("sub_color", DIM), title_extra=extra)
    # 统计卡
    s += (f'<g><rect x="1080" y="40" width="460" height="110" rx="14" fill="{NODE}" stroke="{BORDER}"/>'
          f'<text x="1100" y="68" font-size="13" font-weight="700" fill="{TEXT}">16 个缺陷 · 7 个 P0 致命</text>'
          f'<text x="1100" y="92" font-size="11.5" fill="{DIM}">全部已本地 workaround · 上游正式上报 0 项</text>'
          f'<text x="1100" y="114" font-size="11.5" fill="{YELLOW}">P0 粉框 · P1 黄框 · P2 蓝框 · 徽章=缺陷编号</text>'
          f'<text x="1100" y="136" font-size="11.5" fill="{MINT}">绿色节点=我们的补丁（标注修复/替代的缺陷号）</text></g>')
    # 底部说明卡
    s += (f'<g><rect x="60" y="1020" width="600" height="90" rx="14" fill="{NODE}" stroke="{BORDER}"/>'
          f'<text x="80" y="1048" font-size="12" font-weight="600" fill="{TEXT}">S6 两条隐蔽通道（本次审计新发现）</text>'
          f'<text x="80" y="1070" font-size="11" fill="{DIM}">① 401/403/429 → 完整 URL 转发 r.jina.ai（可能含签名令牌）</text>'
          f'<text x="80" y="1090" font-size="11" fill="{DIM}">② no_proxy 内置厂商内网 IP + “.myhuaweicloud.coms” 拼写错误</text></g>')
    return s + "</svg>", W, H

# ---------------------------------------------------------------- 图 2 渲染
def render_tree():
    W, H = 1600, 1060
    s = svg_open(W, H) + markers()
    leaf_h, leaf_gap = 46, 12
    sev_gap = 46
    groups = []
    total = 0
    for sev, mods in TREE.items():
        gh = sum(len(ids) * leaf_h + (len(ids) - 1) * leaf_gap for ids in mods.values()) + (len(mods) - 1) * 18
        groups.append((sev, mods, gh))
        total += gh
    total += sev_gap * (len(groups) - 1)
    y0 = (H - total) / 2
    root_y = H / 2 - 40
    s += (f'<g class="node" data-id="root"><rect x="50" y="{root_y}" width="210" height="80" rx="14" fill="{NODE}" stroke="{TEXT}" stroke-width="1.6"/>'
          f'<text x="155" y="{root_y+34}" font-size="14" font-weight="700" fill="{TEXT}" text-anchor="middle">openjiuwen 缺陷</text>'
          f'<text x="155" y="{root_y+58}" font-size="13" fill="{DIM}" text-anchor="middle">×16 · 上报 0</text></g>')
    cy = y0
    for sev, mods, gh in groups:
        sev_c = SEV_COLOR[sev[:2]]
        sy = cy + gh / 2 - 32
        s += (f'<path d="M 260 {root_y+40} L 300 {root_y+40} L 300 {sy+32} L 340 {sy+32}" fill="none" stroke="{sev_c}" stroke-width="1.6"/>'
              f'<g class="node" data-id="{sev[:2]}"><rect x="340" y="{sy}" width="190" height="64" rx="14" fill="{NODE}" stroke="{sev_c}" stroke-width="2"/>'
              f'<text x="435" y="{sy+38}" font-size="13.5" font-weight="700" fill="{sev_c}" text-anchor="middle">{esc(sev)}</text></g>')
        my = cy
        for mod, ids in mods.items():
            mh = len(ids) * leaf_h + (len(ids) - 1) * leaf_gap
            mcy = my + mh / 2 - 26
            s += (f'<path d="M 530 {sy+32} L 560 {sy+32} L 560 {mcy+26} L 590 {mcy+26}" fill="none" stroke="{sev_c}" stroke-width="1.3" opacity="0.75"/>'
                  f'<g class="node" data-id="{esc(sev[:2]+"-"+mod)}"><rect x="590" y="{mcy}" width="240" height="52" rx="12" fill="{NODE}" stroke="{BORDER}"/>'
                  f'<circle cx="606" cy="{mcy+26}" r="4" fill="{sev_c}"/>'
                  f'<text x="618" y="{mcy+31}" font-size="12.5" font-weight="600" fill="{TEXT}">{esc(mod)}</text></g>')
            ly = my
            for sid in ids:
                d = D[sid]
                s += (f'<path d="M 830 {mcy+26} L 862 {mcy+26} L 862 {ly+leaf_h/2} L 894 {ly+leaf_h/2}" fill="none" stroke="{sev_c}" stroke-width="1.2" opacity="0.6"/>'
                      f'<g class="node" data-id="{sid}"><title>{esc(d["defect"])}</title>'
                      f'<rect x="894" y="{ly}" width="640" height="{leaf_h}" rx="12" fill="{NODE}" stroke="{sev_c}" stroke-width="1.3"/>'
                      f'<rect x="906" y="{ly+11}" width="44" height="24" rx="12" fill="{sev_c}"/>'
                      f'<text x="928" y="{ly+27}" font-size="11.5" font-weight="700" fill="#14161c" text-anchor="middle">{sid}</text>'
                      f'<text x="962" y="{ly+20}" font-size="12.5" font-weight="600" fill="{TEXT}">{esc(d["title"])}</text>'
                      f'<text x="962" y="{ly+37}" font-size="10" fill="{DIM}">{esc(d["where"])}</text></g>')
                ly += leaf_h + leaf_gap
            my += mh + 18
        cy += gh + sev_gap
    return s + "</svg>", W, H

# ---------------------------------------------------------------- 图 3 渲染
def render_timeline():
    W, H = 1600, 1160
    s = svg_open(W, H) + markers()
    from datetime import date
    t0, t1 = date(2026, 10, 20), date(2026, 11, 23)
    span = (t1 - t0).days
    X = lambda ds: 150 + ((date.fromisoformat(ds) - t0).days / span) * 1330
    lanes = tl_ir["lanes"]
    lane_h, lane_y0 = 260, 90
    lane_c = {"P0 致命": PINK, "P1 高风险": YELLOW, "P2 工效学": BLUE, "本次审计新发现": MINT}
    for i, ln in enumerate(lanes):
        y = lane_y0 + i * lane_h
        c = lane_c[ln]
        s += (f'<rect x="40" y="{y}" width="1520" height="{lane_h-14}" rx="14" fill="{PANEL}" stroke="{BORDER}"/>'
              f'<text x="58" y="{y+28}" font-size="13" font-weight="700" fill="{c}">{esc(ln)}</text>')
    for ds in ("2026-10-20", "2026-10-27", "2026-11-01", "2026-11-10", "2026-11-17", "2026-11-23"):
        x = X(ds)
        s += (f'<line x1="{x}" y1="70" x2="{x}" y2="{lane_y0+4*lane_h-20}" stroke="{BORDER}" stroke-width="1" stroke-dasharray="3 5"/>'
              f'<text x="{x}" y="60" font-size="11" fill="{DIM}" text-anchor="middle">{ds[5:]}</text>')
    LINES = {
        "002：S14/S15 接口与事件循环补丁": ["002：S14/S15 接口与", "事件循环补丁"],
        "002：S8 usage 回调（f5c1bc1）": ["002：S8 usage 回调", "（f5c1bc1）"],
        "011：S4/S5/S6 三个补丁定型": ["011：S4/S5/S6 三个", "补丁定型"],
        "024：S13 预算/迭代上限": ["024：S13 预算/迭代上限"],
        "T183：S2 Any schema 修复（c22c7db）": ["T183：S2 Any schema", "修复（c22c7db）"],
        "T182：S12 边界归一（d96b608）": ["T182：S12 边界归一", "（d96b608）"],
        "049：S7 async 保形包装": ["049：S7 async 保形", "包装"],
        "050/051：S1 事故取证+修复 · S3 假并行取证→并行子类": ["050/051：S1 取证+修复", "S3 取证→并行子类"],
        "053：S12 归一增强": ["053：S12 归一增强"],
        "新发现：S6 jina 外发/no_proxy typo · S9 重试语义 · S10 计数器 · S11 pickle · S16 映射失真":
            ["新发现：S6 jina 外发 / no_proxy typo", "S9 重试语义 · S10 计数器 · S11 pickle", "S16 映射失真"],
    }
    placed = {ln: [] for ln in lanes}
    cards = []
    for ev in tl_ir["events"]:
        ln = ev["lane"]
        w = 380 if ev.get("wide") else (200 if ev.get("span") else 168)
        h = 82 if ev.get("wide") else 56
        x = 1180 if ev.get("wide") else min(X(ev["ts"]), 1560 - w - 8)
        row = 0
        while any(r == row and x < px + pw + 8 for (r, px, pw) in placed[ln]):
            row += 1
        placed[ln].append((row, x, w))
        li = lanes.index(ln)
        y = lane_y0 + li * lane_h + 44 + row * 72
        cards.append((ev, ln, x, y, w, h))
    # 先画连接线（置于卡片之下），再画卡片
    for ev, ln, x, y, w, h in cards:
        li = lanes.index(ln)
        c = lane_c[ln]
        cx = min(max(X(ev["ts"]), x + 14), x + w - 14)
        s += (f'<line x1="{cx}" y1="{y}" x2="{cx}" y2="{lane_y0+li*lane_h+16}" stroke="{c}" '
              f'stroke-width="1.2" opacity="0.45"/>')
    for ev, ln, x, y, w, h in cards:
        c = lane_c[ln]
        s += (f'<g class="node" data-id="{esc(ev["ts"]+ev["label"][:6])}"><title>{esc(ev["label"])}</title>'
              f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="12" fill="{NODE}" stroke="{c}" stroke-width="1.5"/>'
              f'<text x="{x+12}" y="{y+19}" font-size="11" font-weight="700" fill="{c}">{ev["ts"][5:]}{"→21" if ev.get("span") else ""}</text>')
        for k, t in enumerate(LINES[ev["label"]]):
            s += f'<text x="{x+12}" y="{y+37+k*15}" font-size="10.5" fill="{TEXT}">{esc(t)}</text>'
        s += "</g>"
    return s + "</svg>", W, H

# ---------------------------------------------------------------- HTML 包装
CSS = f"""
:root{{--bg:{BG};--panel:{PANEL};--node:{NODE};--text:{TEXT};--dim:{DIM};--border:{BORDER}}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--text);font-family:{FONT}}}
.page{{width:1648px;margin:0 auto;padding:24px}}
header{{display:flex;justify-content:space-between;align-items:baseline;margin-bottom:6px}}
h1{{font-size:20px;margin:0;font-weight:700}}
.sub{{color:var(--dim);font-size:12.5px;margin:4px 0 10px}}
.legend{{display:flex;gap:14px;flex-wrap:wrap;font-size:12px;color:var(--dim);margin-bottom:12px}}
.legend span{{display:inline-flex;align-items:center;gap:6px}}
.dot{{width:10px;height:10px;border-radius:5px;display:inline-block}}
.canvas{{background:var(--panel);border:1px solid var(--border);border-radius:18px;padding:16px}}
.node{{transition:opacity .25s}}.edge{{transition:opacity .25s}}
.node:hover rect{{fill:{NODE_HOVER}}}
.dim{{opacity:.18}}
footer{{color:var(--dim);font-size:11.5px;margin-top:10px}}
@media (prefers-reduced-motion: reduce){{.node,.edge{{transition:none}}}}
"""
JS = """
const nodes=[...document.querySelectorAll('.node')],edges=[...document.querySelectorAll('.edge')];
function apply(){
  const m=location.hash.match(/focus=([^&]+)/);
  const id=m?decodeURIComponent(m[1]):null;
  const animOff=new URLSearchParams(location.search).get('anim')==='0';
  if(!id){nodes.forEach(n=>n.classList.remove('dim'));edges.forEach(e=>e.classList.remove('dim'));return;}
  const nb=new Set([id]);
  edges.forEach(e=>{if(e.dataset.from===id)nb.add(e.dataset.to);if(e.dataset.to===id)nb.add(e.dataset.from);});
  nodes.forEach(n=>n.classList.toggle('dim',!nb.has(n.dataset.id)));
  edges.forEach(e=>e.classList.toggle('dim',!(e.dataset.from===id||e.dataset.to===id)));
}
nodes.forEach(n=>n.addEventListener('click',()=>{location.hash='focus='+encodeURIComponent(n.dataset.id);}));
window.addEventListener('hashchange',apply);apply();
"""
def wrap(title, sub, legend, svg, w, h, fname):
    lg = "".join(f'<span><i class="dot" style="background:{c}"></i>{esc(t)}</span>' for t, c in legend)
    doc = f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<title>{esc(title)}</title><style>{CSS}</style></head><body><div class="page">
<header><h1>{esc(title)}</h1><span class="sub">archify · zh-CN · 自包含单文件</span></header>
<div class="sub">{esc(sub)}</div><div class="legend">{lg}</div>
<div class="canvas">{svg}</div>
<footer>交互：点击节点聚焦 · #focus=&lt;id&gt; 高亮关联 · ?anim=0 关闭过渡 · 双击浏览器即开，零外部依赖</footer>
</div><script>{JS}</script></body></html>"""
    with open(f"{OUT}/{fname}", "w", encoding="utf-8") as f:
        f.write(doc)
    print("html:", fname, f"{w}x{h}")

LEG_COMMON = [("P0 致命", PINK), ("P1 高风险", YELLOW), ("P2 工效学", BLUE)]
svg1, w1, h1 = render_arch()
wrap("openjiuwen 缺陷定位架构图", arch_ir["scope"],
     LEG_COMMON + [("我们的补丁", MINT), ("SDK 组件", PURPLE), ("入口/服务", PINK), ("网络/外部", BLUE)],
     svg1, w1, h1, "openjiuwen-bug-architecture.html")
svg2, w2, h2 = render_tree()
wrap("openjiuwen 缺陷分布树", "严重度 → SDK 模块 → 缺陷 · 16 项全部已本地补丁，上游上报 0 项",
     LEG_COMMON + [("叶节点悬停看缺陷详情", DIM)], svg2, w2, h2, "openjiuwen-bug-distribution.html")
svg3, w3, h3 = render_timeline()
wrap("openjiuwen 缺陷发现与修复时间线", "2026-10-20 → 2026-11-23 · Asia/Shanghai · 泳道=严重度 · 含本次审计新发现",
     LEG_COMMON + [("本次审计新发现", MINT)], svg3, w3, h3, "openjiuwen-bug-timeline.html")
print("ALL DONE")