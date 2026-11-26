# openJiuwen SDK 致命问题盘点与上报建议

**Date**: 2026-11-23
**SDK 版本**: openjiuwen `0.1.11`（`.venv` 实测，包元数据 Repository = `https://gitcode.com/openJiuwen/agent-core.git`）
**范围**: 002 → 054 各批次修复的 bug 中，根因在 openjiuwen SDK 侧的问题；逐条对照 SDK 源码与真实运行记录核实。
**方法**: 只读取证 `specs/*/validation.md`、git 提交、`src/panoptes/agent/**` 中的 workaround 注释，再到
`.venv/lib/python3.13/site-packages/openjiuwen/` 源码逐行核对，关键行为附本机最小复现。
**纪律**: 严格区分「SDK 缺陷」与「我们自己的实现 bug」（§4 澄清清单，防止向上游误报）；
无独立 GT，本文不宣称任何准确率结论。

---

## 0. 结论速览：报漏了什么

**核心事实：截至本文，仓库中没有任何一份向 openJiuwen 上游正式提交的问题报告。**
所有 SDK 缺陷都以「本地 workaround + 代码注释 / commit message / spec 验证记录」的形式被消化掉了。
用户可见的故障修好了，但 SDK 侧的根因从未被系统性上报——这就是「报漏」。

按「此前留痕程度」分三档：

| 档 | 含义 | 问题编号 |
|---|---|---|
| **A. 有专门记录但从未上报** | spec/commit 里写清了根因，只差向上游提 issue | S1、S3、S5、S6(SSRF 部分)、S8、S9(默认重试部分) |
| **B. 只埋在代码注释/提交里，无专门问题记录** | 极易被后续维护者当成普通适配忽略 | S2、S4、S7、S12、S13、S14、S15 |
| **C. 本次审计新发现，此前零记录** | 连本地文档都没写过，是真正的「漏网」 | S6(jina 外发/白名单 typo)、S9(双客户端重试语义不一致)、S10(token 计数器)、S11(pickle 序列化) |

### 问题总表（按严重度）

| # | 严重度 | 问题（英文标题供上游 issue 用） | 首次暴露 | 本地修复位置 | 此前留痕 |
|---|---|---|---|---|---|
| S1 | **P0** | Iteration-cap error string returned as normal `output` | 050（2026-11-19 真实 run） | `harness/runtime.py:635-654` | A |
| S2 | **P0** | `Any`-annotated tool params generate typeless schema → tools silently unusable | T183（2026-11-17 MINERVA 锚点） | 工具注解改 `dict`/`list`（commit `c22c7db`） | B |
| S3 | **P0** | Sync tools run on the event loop: fake parallelism + loop blocking + uncancellable | 050 §1.3 | `session/runtime.py:1541-1593` 子类化 `LocalFunction` | A |
| S4 | **P0** | Global tool registry without session/run isolation | 并发装配期（043 阶段） | `harness/runtime.py:420-421` 每 run 唯一 card id | B |
| S5 | **P0** | Default INFO logging writes prompts/tool results to disk | 002/003 接入期 | `harness/runtime.py:55-65` 导入前压日志 | A |
| S6 | **P0** | Web fetch: no SSRF guard + URL exfiltration via jina fallback + vendor no_proxy typo | 002 通用工具设计期 | `general_tools.py` 自研受控抓取，不用 SDK fetch | A/C |
| S7 | **P0** | Wrapped async tools return un-awaited coroutine → `cannot pickle 'coroutine' object` crash | 049 | `harness/policy.py:137-142` async 保形包装 | B |
| S8 | P1 | Final invoke result carries no usage; tokens only via callback | 002（2026-10-21） | `harness/runtime.py:348-382` AFTER_MODEL_CALL 累计 | A |
| S9 | P1 | Inconsistent retry semantics across model clients; default 3 retries, no output cap | 043/052 | `harness/runtime.py:384-395` 显式限额 | A/C |
| S10 | P1 | ContextEngine unlimited by default; tiktoken counter wrong for non-OpenAI models / needs network | 050 §1.3 / 047 | 自研 VisualWorkingMemory（045/047/049/054） | C |
| S11 | P1 | Session state pickled; global runner retains sessions until explicit release | 本次审计 | `harness/runtime.py:554-558` finally release | C |
| S12 | P1 | Strict schema validation without coercion; opaque pydantic errors | T182 / 053 | `session/runtime.py:1519-1538` 边界归一 | B |
| S13 | P1 | Dangerous defaults: `max_iterations=5`, no wall-clock budget | 024/049 | HarnessBudget + LoopThread 超时 | B |
| S14 | P2 | `@tool` returns Tool object; `functools.wraps` breaks registration; private `_func` patching required | 002/049 | `harness/runtime.py:444-449` | B |
| S15 | P2 | Runner requires a resident asyncio loop; no sync facade | 002 | `harness/runtime.py:68-110` LoopThread | B |
| S16 | P2 | Lossy schema mapping: multi-type Optional → `{"type":"object"}`; non-standard `nullable` | 本次审计 | 规避（不用该形态注解） | C |

---

## 1. P0 致命问题（逐条证据）

### S1 迭代触顶把错误文本当正常答案返回

- **现象与事故**：2026-11-19 真实 run `run_537338a5f09cfc65`（162s 走廊视频，effort=max）跑满 36 轮后，
  SDK 返回 `{"output": "Max iterations reached without completion", "result_type": "error"}`。
  我们旧判断只匹配 `"maximum iterations"` 子串，与 SDK 实际措辞失配 → **错误串被当正常答案（ok=True）**，
  跳过收尾、流入 claim/独立复核、被否决后排版成「未通过复核命题」呈现给用户。
  一次「预算触顶」被伪装成「调查结论质量问题」，诊断方向完全带偏。
  证据：`specs/050-budget-uplift-honest-delivery/validation.md §1.2`。
- **SDK 根因**：`core/single_agent/agents/react_agent.py:1332` —— 触顶不抛异常、不给结构化错误码，
  而是把一句英文散文塞进与正常答案**同一个 `output` 字段**，仅靠 `result_type` 区分。
  任何按文本消费 `output` 的集成方都会踩中；措辞还是实现细节，随时可能变。
- **本地修复**：050，`harness/runtime.py:635-654` 同时检查 `result_type=="error"` 与两种措辞，
  回退到最后一次真实模型内容，否则抛 `BudgetExceeded`。
- **上游建议**：触顶应抛类型化异常（或返回 `status` 枚举 + 已收集的部分结果），
  **错误散文不得进入 `output`**；`result_type` 的取值集合应写进公开契约并有兼容承诺。
- **最小复现**：`ReActAgentConfig().configure_max_iterations(1)` + 一个必然触发工具调用的 query，
  观察返回 dict 的 `output` 字段。

### S2 `Any` 注解参数生成无 type 的 schema，工具对模型永久不可用

- **现象与事故**：T183（commit `c22c7db`，2026-11-17）——MINERVA 28 分钟空间题上，
  `zoom` 的 `roi`、`measure` 的 `track_pair`/`entity_pair` 用 `Any` 注解，
  SDK schema 生成器产出 `{"description": ..., "default": null}`（**没有 type**）。
  模型无从知道要传什么结构；生产记录中这些工具**从未被执行成功**，空间/位置推理必然失败。
  这类失败是静默的：注册不报警、运行不报错，只是模型「永远不会用这个工具」。
- **SDK 根因**：
  - `core/foundation/tool/utils/type_schema_extractor.py:50`：`Any: {}` —— 映射为空 schema；
  - `core/foundation/tool/utils/callable_schema_extractor.py:241`：`"additionalProperties": has_var_keyword`
    （普通函数为 `false`），参数形状信息缺失时模型侧构造与校验侧都不可靠。
- **本次审计复现**（2026-11-23，本机 0.1.11 实测）：

  ```python
  @tool
  def zoom_demo(frame: int, roi: Any = None) -> str: ...
  # card.input_params 实测输出：
  # {"type":"object","properties":{
  #    "frame":{"type":"integer",...},
  #    "roi":{"description":"region of interest","default": null}},   ← 无 type
  #  "additionalProperties":false,...}
  ```

  诚实说明：裸 flat 传值在本版本可通过校验（空 schema 不拒值）；T183 生产中的「传了也被拒」
  发生在会话信封 schema 形态下。**核心致命点是 schema 无 type → 模型无法可靠构造参数 → 工具静默废掉**，
  这一点复现确证。
- **本地修复**：注解改 `dict`/`list`（生成 `{"type":"object"}`/`{"type":"array"}`），见 commit `c22c7db`。
- **上游建议**：`Any` 至少映射为带说明的宽松 schema 并在注册期 **warning**；
  文档明确「`Any` 参数对模型不可见」；校验侧对无 type 字段放行任意值。

### S3 同步工具直接在事件循环上执行：假并行 + 阻塞循环 + 取消失效

- **现象与事故**：050 §1.3 取证——SDK `ability_manager.execute` 用 `asyncio.gather` 宣称并行执行同轮多工具，
  但 `LocalFunction.invoke` 对同步函数**直接在事件循环里调用函数体**。后果三连：
  1. 同轮多工具实际串行（plain ReAct 路径并行从未生效）；
  2. 同步工具（视频解码/检测动辄数秒）阻塞整个循环——steering、回调、心跳全部停摆；
  3. 墙钟超时 `future.cancel()` 无法打断正在循环上跑的同步体，「到点杀」变成「到点等」。
  对 30 分钟级视频调查，工具墙钟是主导成本，这个缺陷直接决定吞吐上限。
- **SDK 根因**：`core/foundation/tool/function/function.py:82-85`（`else: res = self._func(**inputs)`）
  + `core/single_agent/ability_manager.py:518`（`asyncio.gather`）。
- **本地修复**：049/051 子类化 `_ParallelLocalFunction`（`session/runtime.py:1541-1593`），
  同步体经 `asyncio.to_thread` + Semaphore 有界并发；**plain ReAct 路径至今仍串行**（050 §3 T014 如实记录）。
- **上游建议**：同步函数一律 `await asyncio.to_thread(...)`（或 executor）；
  在文档中明确「同步工具会阻塞事件循环」直到修复。这是几行代码的修复，收益巨大。

### S4 全局工具注册表无会话/运行隔离，并发多租户必然冲突

- **现象与风险**：`Runner.resource_mgr` 是**类级全局单例**（`core/runner/runner.py:749`），
  工具按 `card.id` 存进全局 dict；重复 id 直接 `raise ValueError("already exist tool ...")`
  （`core/runner/resources_manager/tool_manager.py:43-47`），且 `get_tool` 不按 session 收窄。
  多租户平台并发跑两个 run、工具同名时：要么第二个 run 注册失败，要么先结束 run 的
  `remove_tool` 清理与仍在运行的 run 竞态。**没有隔离就没有并发安全**。
- **勘误**：我们 `harness/runtime.py:420` 的注释写的是「同名覆盖」，实测 SDK 行为是**重复即报错**，
  不是静默覆盖——冲突形态更正，但「必须按 run 命名空间化」的结论不变。
- **本地修复**：每次运行唯一 card id `panoptes.{run_id}.{name}` + 结束清理（`harness/runtime.py:420-421, 535-539`）。
- **上游建议**：资源注册表按 session/agent 作用域隔离，或至少提供 run-scoped 注册 API；
  重复 id 的行为（报错/覆盖）写进契约。

### S5 默认 INFO 日志把 prompt/工具结果写进宿主磁盘

- **现象与风险**：SDK 默认日志配置 `level=INFO`、`output=["console","file"]`、`log_path="./logs/"`、
  `propagate=True`（`core/common/logging/default/constant.py:6-22`），且 INFO 级会打印完整 prompt 与工具结果。
  对多租户平台这是**用户数据/凭证泄露面**：任何集成方只要没在导入前改配置，用户视频问题、
  工具返回（可能含敏感画面描述）就落盘到服务 CWD。
- **实证**：本仓 `logs/logs/run/jiuwen.log` 至今 2.5MB / 26,433 行，**2026-11-23 上午仍在写入**；
  其中 "Registered parser/connector..." 注册噪声重复 **1,384–1,446 次**（每次装配重复注册并刷日志）。
  本次审计的最小复现脚本（未调用任何日志配置）一 import 就在 console 刷出 20 行 INFO——默认行为确证。
- **本地修复**：`configure_sdk_logging()` 在导入 agent 前压到 ERROR + 仅 console + 禁 propagate
  （`harness/runtime.py:55-65`、`agent_runtime.py:14-15`）。注意这是**时序敏感的 workaround**：
  任何先于它 import openjiuwen 的代码路径都会漏配。
- **上游建议**：默认 WARNING、默认不写文件、prompt/工具内容永不进 INFO（需要专门的 debug 开关 + 脱敏）；
  注册类日志降为 DEBUG 且去重。

### S6 Web 抓取工具：无 SSRF 防护 + jina 回退外发目标 URL + 内置厂商白名单 typo

三条独立缺陷，都在 `harness/tools/web_tools.py`：

1. **无 SSRF 收口**（`WebFetchWebpageTool._fetch_webpage_sync`，`:1429` 起）：
   `requests.get(任意 url)`，无内网 IP/元数据地址（169.254.169.254）/端口/协议校验，默认跟随重定向。
   模型驱动的 URL 意味着提示注入可以直接指挥 agent 打内网。
   我们因此**弃用 SDK fetch**，自研受控抓取（`general_tools.py:12` 明确记录原因）。
2. **jina 回退外发 URL（本次审计新发现，此前零记录）**（`:1344-1347`）：
   目标站返回 401/403/429 时，SDK 自动改走 `https://r.jina.ai/{url}` ——
   **把完整目标 URL（可能含签名 token、内部路径、查询参数）发给第三方服务**。
   这是一条隐蔽的数据外发通道：抓取失败不仅没降级，反而扩大了泄露面。
3. **内置 no_proxy 默认值带厂商内网 IP 与 typo（本次审计新发现）**（`:88-90`）：
   `"127.0.0.1,.huawei.com,localhost,local,.local,10.155.97.247,.myhuaweicloud.coms"` ——
   硬编码华为内网地址；`.myhuaweicloud.coms` 是 `.myhuaweicloud.com` 的拼写错误，
   导致预期 bypass 失效。开源包不应携带厂商私有网络配置。
- **上游建议**：fetch 增加可配置 SSRF 闸（默认拒绝私网/链路本地/元数据地址、限制协议与重定向）；
  jina 回退必须显式 opt-in 并告知 URL 会外发；删除内置厂商 no_proxy，typo 修正。

### S7 被包装的 async 工具返回未 await 的协程 → pickle 崩溃整轮运行

- **现象与事故**：049 记录——给工具加策略/预算包装时，若把 `async def` 工具包成同步 wrapper，
  SDK 不会 await 返回的协程，最终触发 `cannot pickle 'coroutine' object`，整轮运行崩溃且错误难懂。
  「给工具加中间件」是几乎所有严肃集成都会做的事，这个坑的命中率极高。
- **SDK 根因链**：
  - `function.py:82-85` 只按 `iscoroutinefunction(self._func)` 判断——同步 wrapper 包 async 体时判否，
    直接调用拿到协程对象；
  - `ability_manager.py:654` 把**原始 result 对象**与 `ToolMessage(content=str(result))` 一起返回，
    原始协程进入会话状态；
  - checkpointer 用 pickle 序列化（`core/session/checkpointer/persistence.py:78`、`inmemory.py:396`）→ 崩溃。
- **本地修复**：`harness/policy.py:137-142`——原工具是 async 时 wrapper 必须保形为 async。
- **上游建议**：invoke 检测到返回值是 coroutine 时要么 await、要么立即抛清晰错误
  （「tool returned a coroutine; wrap async tools with async wrappers」），不要让 pickle 在下游背锅。

---

## 2. P1 高风险问题

### S8 最终结果不含 usage，成本审计默认失明

002 真实复跑发现 P2 agent token 一直记 0（commit `f5c1bc1`，2026-10-21）：
`Runner.run_agent` 的最终 dict 只有 `output`/`result_type`，用量只出现在流式 chunk 与
`AFTER_MODEL_CALL` 回调的 `response.usage_metadata` 上。我们注册回调累计
（`harness/runtime.py:348-382`），拿不到保持 `available=False` 不伪造 0。
**上游建议**：invoke 结果附带聚合 usage（input/output/calls），这是计费与预算系统的硬需求。

### S9 重试语义双客户端不一致 + 默认 3 次重试、无输出上限

- `ModelClientConfig.max_retries` 默认 **3**（`core/foundation/llm/schema/config.py:35`），
  OpenAI 客户端原样传给 OpenAI SDK（`openai_model_client.py:133`）→ 最多 4 次 HTTP 尝试；
  默认 `max_tokens` 无上限 → 供应商侧响应不受限。成本/时延放大，我们在
  `harness/runtime.py:384-395` 显式压到 retries=2 + max_tokens 2000/8192。
- **本次审计新发现**：`inference_affinity_model_client.py:542` 用
  `for attempt in range(self.model_client_config.max_retries)` —— **同一个配置字段，
  在这个客户端里是「总尝试次数」，`max_retries=0` 会一次请求都不发**，把「未调用」伪装成模型失败。
  我们自研 LLMClient 曾在 011/052 踩过同形坑（`llm/client.py:175-178` 已修，那是我们自己的 bug），
  但 SDK 两个客户端语义互相矛盾这一点此前无人记录。
- **上游建议**：统一语义（建议 attempts = retries + 1），默认 retries ≤ 1，文档写明每个客户端的解释。

### S10 ContextEngine 默认无窗口上限；默认 token 计数器不准且依赖网络

- `ContextEngineConfig` 的 `max_context_message_num` / `default_window_message_num` /
  `default_window_round_num` 默认全 `None` = 不限制（`core/context_engine/schema/config.py:51-55`）。
  长调查上下文无限增长直到供应商 400；050 §1.3 实测主循环每轮 10–45s 且随上下文增长。
- 默认 `TiktokenCounter`（`core/context_engine/token/tiktoken_counter.py:34-38`）：
  非 OpenAI 模型一律回退 `cl100k_base`（对 deepseek/GLM 等计数失真），
  且 `tiktoken.get_encoding` 首次使用需联网下载 BPE——离线/代理受限环境会失败或挂起。
- 我们自研 VisualWorkingMemory + 分层折叠（045/047/049/054）绕开，但折叠策略自身的「失忆」风险
  （诊断报告根因 D）是我们策略问题，不归 SDK（见 §4）。
- **上游建议**：给一个安全的默认窗口策略；计数器按模型族适配或允许离线 encoding；
  文档明确默认计数器的误差边界。

### S11 会话状态用 pickle 序列化；全局 Runner 残留会话直到显式 release

- checkpointer 默认 `create_serializer("pickle")`（`persistence.py:78/574`、`inmemory.py:396/445`）。
  持久化状态若落在共享/不可信存储，反序列化即任意代码执行面；pickle 也让状态不可审计、跨语言不可读。
- `GLOBAL_RUNNER` 持有会话，`Runner.release(session_id)` 才清理（`runner.py:1058`）；
  漏调 release（异常路径）→ 内存持续增长。我们在 `_run_coro` finally 里 release 并吞异常
  （`harness/runtime.py:554-558`）——吞异常本身也是无奈：release 失败没有可观测出口。
- **上游建议**：JSON-safe 序列化（或至少文档级安全警告 + 可选安全 serde）；会话 TTL 自动回收；
  release 失败可观测。

### S12 严格 schema 校验无归一化，错误信息不透明

- T182（commit `d96b608`）：真实模型输出自然语言整数/自由文本对象，与封闭 schema 不符时
  **16/16 次工具调用全被拒**，agent 一个画面都看不到。其中契约严格性有我们 043 信封设计的责任（§4），
  但 SDK 侧的问题是：`SchemaUtils.format_with_schema`（`core/common/utils/schema_utils.py:24`）
  直接 pydantic DynamicModel 硬校验，**无任何 coercion/归一层**，报错是 pydantic 原文
  （本次复现：`ValidationError [189001] ... Field required ... Extra ...`），模型读不懂、难以自纠。
- 053 我们在模型边界加 `_normalize_tool_envelope_inputs`（`session/runtime.py:1519-1538`）才消除
  DynamicModel 错误。
- **上游建议**：提供可选的宽松归一模式（字符串数字→int、flat→envelope 等常见形态），
  校验错误转成模型可执行的结构化提示。

### S13 危险默认值：max_iterations=5、无墙钟预算

`ReActAgentConfig.max_iterations` 默认 **5**（`react_agent.py:168`）——对工具密集型 agent 极易触顶，
而触顶的返回形态正是 S1 的毒答案。SDK 无原生墙钟预算/进度感知停止，我们自建
HarnessBudget + `LoopThread.submit(timeout=...)`；又因 S3，超时取消打不断同步工具。
**上游建议**：默认值调高或要求显式配置；提供原生 wall-clock 与「无进展 N 轮」停止钩子。

---

## 3. P2 工效学问题（简列）

- **S14** `@tool` 返回 `LocalFunction`（Tool 子类）而非函数：`functools.wraps` 包装会降级成 function，
  Runner 报 `expected Tool, got function`；只能改私有 `fn._func`（`harness/runtime.py:444-449`）。
  且 schema 靠签名生成，`*args/**kwargs` 包装让参数对模型不可见（`harness/policy.py:139-140`）。
  建议：提供官方「中间件/包装」API，保留 Tool 类型与 schema。
- **S15** Runner 强依赖常驻 asyncio 事件循环，无同步门面；同步 Web 框架必须自建 LoopThread
  （`harness/runtime.py:68-110`）。建议：提供 `run_agent_sync` 或托管循环选项。
- **S16** schema 映射有损：多类型 `Optional[Union[...]]` → `{"type":"object"}`；
  `nullable: true` 是 OpenAPI 方言而非标准 JSON Schema（`type_schema_extractor.py:60-79`）。
- 注册日志噪声（每次装配重复注册 parser/connector 并刷 INFO ×1400+）已并入 S5。

---

## 4. 归因澄清：这些**不是** openJiuwen 的问题（不要向上游报）

以下 bug 虽然发生在 SDK 承载的链路里，但根因在我们自己的实现/配置，列出来防止误报、
也防止上游报告稀释焦点：

| 我们的 bug | 根因 | 修复批次 |
|---|---|---|
| 并行工具成本串账 → `budget_balance_unknown` → 重入锁死 | 共享 `scope.cost_entries` 被先提交者清空 | 051 L0.1（contextvar 隔离） |
| trace 1MiB / 数组 256 上限杀证据 | 我们 041 writer 的安全限值 | 051 L1.1 / T022、052 D9 |
| coverage_cube 累积撞 1MiB → 长视频后半未看 | 我们的冗余派生状态内嵌工具结果 | 诊断报告根因 F（指针化） |
| 交付占位不可履行 / 问题图全有或全无 | 我们的交付契约设计 | 051 L2 |
| `frames:int` 复核读取崩溃 | 我们的载荷类型处理 | 诊断报告根因 G |
| 单模型独立性层不可满足 | 部署配置 fast==strong | 051 L4 A1 豁免 + 054 双模型 |
| 折叠后「失忆」矛盾答案 | 我们 VWM 折叠策略（SDK 只提供机制） | 054 L4 证据驱动综合 |
| `max_retries=0` 零请求 | 我们 LLMClient/RunConfig 语义（SDK 同形 bug 见 S9） | 011 / 052 D8b |
| 480s 墙钟杀 run | 我们 049 预算表 | 050 翻倍 |
| 网关 fake-IP 被 SSRF 误杀 → ReAct 静默回退 | 我们 modelconfig.validate_endpoint + 代理环境 | 024 白名单 |

---

## 5. 建议（行动清单）

### 5.1 向上游正式上报（最高优先级）

渠道：SDK 包元数据声明的官方仓库 **`https://gitcode.com/openJiuwen/agent-core`** 的 Issue 区
（以 openjiuwen.com 社区入口为准）。建议按此顺序提 7 个 P0 issue（S1→S2→S3→S6→S5→S7→S4），
每个 issue 附：版本 0.1.11、最小复现、生产影响一句话、期望行为。S6 拆成 3 个独立 issue
（SSRF / jina 外发 / no_proxy typo），安全类问题建议走私有披露渠道优先。

**Issue 模板**（中英双语标题，正文可中文）：

```
标题: [P0][react] Iteration-cap returns error prose in `output` field (S1)
版本: openjiuwen 0.1.11 / Python 3.13
复现: <最小脚本，见附录 A>
实际行为: {"output": "Max iterations reached without completion", "result_type": "error"}
期望行为: 类型化异常或结构化 status + 部分结果；错误散文不进 output
生产影响: 错误串被下游当正常答案，污染结论管线（真实事故 run_537338a5f09cfc65）
```

### 5.2 平台侧加固（防止 workaround 被未来改动破坏）

1. **把每个 workaround 钉成「SDK 行为契约测试」**：现有测试大多测我们自己的函数，
   建议新增一组直接打到 SDK 的 canary 测试（升级 SDK 时第一时间报警）：
   - `Any` 参数 schema 必须带 type 或注册期 warning（S2）；
   - 触顶返回必须能被 `result_type` 识别（S1）；
   - 同步工具不得阻塞循环 / 同轮双工具真并发（S3）；
   - 重复 card id 注册行为快照（S4）；
   - 默认日志配置快照：level/output/propagate（S5）；
   - async 工具经同步 wrapper 的返回值形态（S7）。
2. **日志治理**：监控 `logs/logs/run/jiuwen.log` 增长与注册噪声；确认所有 import openjiuwen 的
   入口（含 CLI/脚本/测试）都先过 `configure_sdk_logging()`——当前只有运行时入口做了。
3. **fetch 纪律**：保持「平台永不用 SDK fetch」的边界，并在 code review checklist 里写明原因（S6）。
4. **release 纪律**：`Runner.release` 失败目前被吞异常，建议至少记一条 warning 计数，
   配合进程 RSS 监控防会话残留（S11）。
5. **成本口径**：`usage.available=False` 的比例进 `/api/agent/status` 自检（S8 的持续监测）。

### 5.3 SDK 升级验证清单（0.1.12+ 发布时逐项过）

| 检查项 | 对应问题 | 通过标准 |
|---|---|---|
| 触顶返回形态 | S1 | 异常/结构化 status；我们的双措辞判断可保留为兜底 |
| `Any` schema | S2 | 带 type 或 warning；可考虑恢复 `Any` 注解 |
| 同步工具执行位置 | S3 | to_thread/executor；可考虑撤掉 `_ParallelLocalFunction` 子类 |
| 资源注册表作用域 | S4 | run/session 隔离；可考虑撤掉唯一 card id |
| 默认日志 | S5 | WARNING/不写文件；可简化 configure_sdk_logging |
| fetch SSRF/jina | S6 | 有闸且 jina opt-in；评估是否可复用 SDK fetch |
| 协程返回值 | S7 | await 或清晰报错；policy 保形包装保留为防御 |
| invoke 结果 usage | S8 | 结果含聚合 usage；回调保留为对账 |
| 重试语义 | S9 | 两客户端一致；显式限额保留 |
| 上下文默认窗口 | S10 | 有安全默认；VWM 保留（我们的语义层） |
| serde | S11 | 非 pickle 或有安全选项 |

**纪律**：任何一项行为变化都必须先跑真实网关回归再撤 workaround；撤除顺序按「测试先行、
一次一项、真实重跑验证」执行，不得批量撤。

### 5.4 流程建议

建立「SDK 缺陷台账」制度：今后每给 SDK 打一个 workaround，必须同步在本文登记
（问题/根因行号/复现/上游 issue 链接/状态），**不允许致命问题只活在代码注释里**。
本文即台账 v1；上游 issue 提交后回填链接与状态。

---

## 附录 A：最小复现脚本（本次审计实跑，无敏感数据）

```python
# S2 复现：Any 参数 → 无 type schema（openjiuwen 0.1.11 实测输出见 S2 正文）
from typing import Any
from openjiuwen.core.foundation.tool.tool import tool
import json

@tool
def zoom_demo(frame: int, roi: Any = None) -> str:
    """Zoom demo.

    Args:
        frame: frame index
        roi: region of interest
    """
    return "ok"

print(json.dumps(zoom_demo.card.input_params, ensure_ascii=False))
# 注意：裸 import 即向 console + ./logs/ 刷 INFO 注册日志（S5 的现场证据）
```

```python
# S1 复现思路：max_iterations=1 + 必触发工具的 query
from openjiuwen.core.single_agent.agents.react_agent import ReActAgentConfig
cfg = ReActAgentConfig().configure_max_iterations(1)
# ... 装配一个必然被调用的工具后运行，检查返回 dict：
# {"output": "Max iterations reached without completion", "result_type": "error"}
```

## 附录 B：证据索引

| 证据 | 位置 |
|---|---|
| S1 事故取证 | `specs/050-budget-uplift-honest-delivery/validation.md §1.2`（run_537338a5f09cfc65 / trace run_31ec789aee98b1b7e2a36721） |
| S1 修复 | `src/panoptes/agent/harness/runtime.py:635-654` |
| S2 事故与修复 | commit `c22c7db`（T183，2026-11-17） |
| S2 SDK 根因 | `type_schema_extractor.py:50`、`callable_schema_extractor.py:241` |
| S3 取证 | `specs/050-.../validation.md §1.3`；SDK `function.py:82-85`、`ability_manager.py:518` |
| S3 修复 | `src/panoptes/agent/session/runtime.py:1541-1593`；049 validation（async 保形） |
| S4 SDK 根因 | `runner.py:749`、`tool_manager.py:43-47`；本地 `harness/runtime.py:420-421` |
| S5 SDK 根因 | `core/common/logging/default/constant.py:6-22`；实证 `logs/logs/run/jiuwen.log`（26,433 行，2026-11-23 仍在写） |
| S6 SDK 根因 | `harness/tools/web_tools.py:1429`（无校验）、`:1344-1347`（jina）、`:88-90`（no_proxy）；本地 `general_tools.py:12` |
| S7 根因链 | `function.py:82-85` → `ability_manager.py:654` → `checkpointer/persistence.py:78`；本地 `harness/policy.py:137-142` |
| S8 事故与修复 | commit `f5c1bc1`（002，2026-10-21）；`harness/runtime.py:348-382` |
| S9 SDK 根因 | `llm/schema/config.py:35`、`openai_model_client.py:133`、`inference_affinity_model_client.py:542` |
| S10 SDK 根因 | `context_engine/schema/config.py:51-55`、`token/tiktoken_counter.py:34-38` |
| S11 SDK 根因 | `checkpointer/persistence.py:78/574`、`inmemory.py:396/445`、`runner.py:1058` |
| S12 事故 | commit `d96b608`（T182）；053 validation §3.2；本地 `session/runtime.py:1519-1538` |
| S13 SDK 根因 | `react_agent.py:168`（默认 5） |
| 归因澄清来源 | `docs/diagnostics/2026-11-20-systematic-diagnosis.md`、050/051/052/053/054 validation |

> 本文所有 SDK 行号基于 0.1.11；升级后需重新定位。所有「生产影响」引自既有真实运行取证，
> 本文未新增任何真实网关运行，不构成新的质量结论。