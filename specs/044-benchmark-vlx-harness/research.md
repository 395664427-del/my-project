# Phase 0 Research: 后台竞争结果对比与 Harness 成熟度评估

**Date**: 2026-11-17  
**Feature**: `044-benchmark-vlx-harness`

## R1. 接入位置：评测外挂，而非生产 Provider

- **Decision**: 在现有评测层新增独立 `eval/benchmark` 包和后台 CLI。外部服务只由显式 benchmark runner 调用，不进入 Agent runtime、工具目录、模型档案、能力目录或生产 API。
- **Rationale**: 用户目标是横向评测，不是替代现有系统。独立评测入口可避免形成第二生产执行器，并允许在无真实凭证时独立交付。
- **Alternatives considered**: 注册为 Capability Provider——会模糊生产与评测边界；接入聊天工具——会形成用户可见第二路径；修改现有 ReAct——违反单一执行循环。

## R2. 评分与账本：复用 043，不另建质量框架

- **Decision**: 复用 `ScoreInput`/`score_outcome`、分母守恒、pass 指标、聚类统计、执行协议和 `honest_cost`/attempt JSONL。044 只增加配对、相似度、Harness 审计、报告盲评和外部适配投影。
- **Rationale**: 已有实现已强制语义×证据×推理×轨迹×交付交叉评分，且未知成本为 null。复用可避免两套“严格成功”定义。
- **Alternatives considered**: 新建简化总分——会掩盖证据和路径失败；使用相似度作为准确率——无法判断共同错误。

## R3. 存储：不可变评测产物，无数据库迁移

- **Decision**: 使用版本化 JSON/JSONL 和中英双语 Markdown 产物，存放在被忽略的 `var/eval/benchmark-vlx-harness/`；schema 与冻结输入放 `specs/044-benchmark-vlx-harness/`。不新增表、不改迁移、不建第二 Trace。
- **Rationale**: 043 已允许独立评测使用不可变 JSON/artifact + hash。044 是离线外挂，无需生产查询面。
- **Alternatives considered**: 新建 benchmark 数据表——增加生产耦合和第二事实源；直接修改 043 数据库——会阻塞独立交付。

## R4. 相似度：确定性、分维度、不得冒充语义真值

- **Decision**: 对显式结构化的结论、实体、三类计数（检测/唯一轨迹/候选实体）、状态和时间窗口计算一致/冲突/未知；自由文本仅提供标注为 `lexical_similarity_not_semantic` 的确定性词元重叠。时间使用已有 SourceFrameLocator/规范化媒体时间与半开区间 `[start_s,end_s)`，点事件单独建模；无法对齐时为 null。词元算法固定为 Unicode NFKC + casefold，ASCII 字母/数字连续段为词元，连续 Han 序列转重叠 bigram（单字保留），标点与空白为分隔符，不做单位换算；任一侧无有效词元时相似度为 unknown。
- **Rationale**: 确定性结果可重放且零额外模型成本。没有结构依据时不猜测数量或时间，检测次数与唯一对象数不能混用。
- **Alternatives considered**: 再调一个 LLM 判断相似——会增加成本、非确定性和裁判泄漏；只做整段文本相似或单一 count——会掩盖关键时间、计数与测量差异。

## R5. 真实质量：独立 GT/人工裁决优先于相似度

- **Decision**: 质量报告分别呈现语义、时间、对象/测量、证据、拒答、成本和逐案胜负；回归数据只产观察，独立 GT 或双评裁决才允许质量声明。
- **Rationale**: 高相似可以共同错误，差异也可能来自我方测量优势。
- **Alternatives considered**: 以 VLX 答案作为 gold——会把竞品错误传入我方评分；以我方报告作为 gold——违反独立 GT 原则。

## R6. Harness 审计：只审计我方，逐项硬门

- **Decision**: 消费真实/录制轨迹与报告，按规划、执行、工具、证据、覆盖、测量、生命周期、停止、交付输出 `pass/fail/not_run` 和证据引用；不推导竞品内部 Harness。
- **Rationale**: 竞品公开接口不暴露其内部规划与工具事实。我方成熟度必须由自己的真实轨迹证明。
- **Alternatives considered**: 使用 `reasoning_content` 推断竞品工具链——不是执行事实且可能暴露原始思维链；单一成熟度总分——会隐藏必需项失败。

## R7. 报告专业性：来源隐藏 + 双人独立评审

- **Decision**: 使用统一 rubric，分完整性、证据性、清晰度、局限、交付、双语、遵从性；正式结论需两名独立复核员和追加式 adjudication。
- **Rationale**: 避免文风、长度、品牌熟悉度和确认偏误影响结论。
- **Alternatives considered**: 单评者总分——只能作为观察，不能作为成熟或优势结论；自动文风评分——无法判断证据与遵从性。

## R8. VLX-VR 调用：有界 SSE 状态机

- **Decision**: 使用现有 `requests` 依赖实现流式客户端；配置 `OM_API_ENDPOINT` 与 `OM_API_KEY` 仅从运行时环境读取。请求路径固定为文档给出的 `/os/v2/vlx/vr/stream` 与 `/os/v2/vlx/vr/stop`，模型固定 `vlx-vr`，首版固定 `temperature=0`、`thinking=true`、`reasoning_effort=medium`；任何参数变化生成新配置代际。禁止重定向、默认不自动重试，限制连接/读取/空闲/总时延、累计响应字节、累计丢弃推理字节、事件数、行宽和答案大小。
- **Rationale**: 外部接口没有幂等键，发送后盲目重试可能重复计费。只有 `delta.content` 进入答案；`reasoning_content` 仅计数并丢弃。空 choices 是内容完成提示，仍须等待 `[DONE]` 才能正常结案。
- **Alternatives considered**: 使用通用 chat completions 客户端——不支持 VLX-VR 专用 SSE/stop；自动重试——可能重复扣费；保存完整 reasoning——违反思维链边界。

## R9. 凭证与网络安全

- **Decision**: 复用 `validate_endpoint` 和 `redact`；要求 HTTPS、禁止 URL 内嵌凭证、禁用重定向、限制响应体。请求/响应 manifest 只保存净化元数据，不保存 Authorization、签名 URL 或原始推理文本。真实网络调用必须显式 `--real`，默认测试零网络。
- **Rationale**: 防止 SSRF、凭证落盘和外部错误响应泄密。
- **Alternatives considered**: 把凭证写入模型档案或 `.env` 文件——本特性不读取或写入这些文件；在 CLI 参数中传 token——会进入进程列表和 shell 历史。

## R10. 私有媒体外发：临时副本 + 限时地址 + 删除

- **Decision**: 定义 `MediaEgressPort`。真实实现仅支持显式配置的 S3 兼容存储：在 `tasks/{tenant}/{user}/{task}/` 下创建一次性外发副本，生成短期 presigned GET，调用结束/取消后删除副本。只保存 URL 的哈希引用与到期时间。LocalStorage、私网/环回地址和无法确认公网 HTTPS 的端点一律阻塞。每次启动和后续外发前必须扫描孤儿副本并重试清理；共享评测产物目录中的持久 quarantine 记录未解决副本，任何 quarantine 未解除前禁止所有新外发，不能仅依赖进程内 `finally`。
- **Rationale**: VLX-VR 要求服务端可读的 video URL；永久公开或长期签名违反最小权限。删除临时副本可使 URL 提前失效，不必删除原始媒体。
- **Alternatives considered**: 永久公开原视频——不可接受；直接使用既有原始媒体 token——当前 token 无单独提前撤销机制且本地服务不一定可被供应商访问；长期 S3 签名——泄露后暴露窗口过长。

## R11. 取消、重试与迟到结果

- **Decision**: 每个 attempt 有本地幂等键和单调状态机。收到公开请求 ID 后，取消必须 best-effort 调用 `/stop`；停止失败单独记录，结果仍隔离。收到响应后不自动重试；需要重试时创建新 attempt 并重新批准成本。
- **Rationale**: 防止重复计费和旧答案覆盖新状态。
- **Alternatives considered**: 复用同一 attempt 重发——无法证明远端只执行一次；只做本地取消——远端可能继续计费。

## R12. L0、公平性与成本

- **Decision**: 真实外部视觉调用前复用 L0 全时覆盖 attestation 与本地成本账本；L0 内容不传给 VLX，也不用于动态选题。双方从同一冻结原始媒体和题面开始，VLX 不读我方报告、索引或历史。
- **Rationale**: 满足宪法 II 并避免我方免费信号成为竞品隐藏答案优势。
- **Alternatives considered**: 将 L0 候选传给 VLX——破坏独立对照；跳过 L0——违反宪法；把供应商未公开内部成本记 0——违反诚实成本门。

## R13. 真实运行边界

- **Decision**: 真实运行需要四项同时成立：轮换后的凭证、实际 endpoint、hash 绑定的预算批准、逐案媒体外发批准。任一缺失返回 `BLOCKED`，离线 SDD/机制测试不受影响。
- **Rationale**: 当前没有可安全使用的 endpoint 和凭证，不能为了演示而真实扣费或外发视频。
- **Alternatives considered**: 使用聊天中暴露的令牌——违反凭证纪律；只跑一条后宣称真实接入完成——单例不能证明质量或成熟度。

## 结论

所有设计层面的 `NEEDS CLARIFICATION` 已解决。真实 endpoint、预算和素材属于运行时批准门，不阻塞离线设计、适配器、评分、审计与模拟流式测试。
