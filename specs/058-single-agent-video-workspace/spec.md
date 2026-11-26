# Spec 058 · 单主脑视频调查工作区（Single-Agent Video Workspace）

> 状态：设计收口 + P0 开发中。本 spec 是「单 agent 多视频整体设计」的唯一权威工程文档，
> 收敛 Gemini 六柱蓝图与仓库已有地基，**不新建第 10 套壳子**。
> 配套：[plan.md](plan.md)（地基映射/P0 清单/P1 链/验证）。
> 审计核实证据见 055 [validation.md](../055-region-multisource-investigation/validation.md) §8 与本 spec §2。

## 1. 问题（已逐条对代码/日志/DB 核实，非推测）

当前多视频两条主路径均不可交付：

- **A4 `/api/agent/investigate`** 走 legacy plain ReAct（[agent_api.py:1244](../../src/panoptes/platform/agent_api.py#L1244)
  → [multi_video.py:292](../../src/panoptes/agent/multi_video.py#L292) `runtime.run`），**绕过 session VWM**。
  真实日志 `var/log/server-055-fix2.log` 三次 `Input exceeds the context limit (1048568 tokens)`
  （21:42:33/21:43:13/21:44:43），被 T067 兜底合成洗成 `ok=True`。055 §8.2 报的
  `in=11640/9267/11337` 只是兜底调用开销，崩溃主循环 ~1M+ token 被记 0。
- **聊天异步路径** `inspect_video_window` 被 `invocation_rejected ×35`（055 §8.3 记录），
  根因是四环浅层 bug 链（签名缺参→提示词教错参→schema 拒绝→错误细节丢弃→摘要空→盲重试），
  非「深层 rail bug」。
- **跨机位融合恒不聚类**：DB 实查 `region_fused_events` 4 条全是
  `subject_key=claim_v_xxx_obs`、`event_type=observation`、`body_eligible=0`。
- **检索面** `vector_json` 暴力扫描 + `scan_limit=20000`（[search.py:411](../../src/panoptes/retrieval/search.py#L411)），
  N=100×30m≈9 万帧时检索前静默裁掉 78%。
- **规模闸** `MAX_CHILDREN=8`（[multisource.py:53](../../src/panoptes/agent/loop/multisource.py#L53)）、
  SubagentRail `budget_fraction=0.5` 几何衰减（[subagent_rail.py:70](../../src/panoptes/agent/harness/rails/subagent_rail.py#L70)）。

完整 12 条坐实清单见 plan.md §2。

## 2. 目标架构（收敛，非推倒）

**唯一单主脑 + 一次编译无限追问的视频工作区 + 无状态并发侦察池 + 可缩放分级上下文 + 外部化案卷板 + 分层案卷**。
六大能力面全部映射到已有地基（plan.md §1 逐条标 exists/activate/new）：

1. **Harness 微内核**：唯一主循环（宪法 X），扁平模型-facing 工具参数（全支持 `video_id`），
   保留内部治理信封（tenant/user/trace/budget/invocation，宪法 X/XII + 租户隔离）。
   硬输入上限 + 反空转熔断 + 双账本（强制读 `cost_entry["usage"]`）。
2. **Video Compiler**：激活 `catalog/` 18 stage + 056 normalize + `perception/` + `signals/`，
   异步产出 L0 时基 / L1 tracklets+行为原语+静物变化+OCR/ASR / L1 二进制 ANN / L2 可缩放骨架。
3. **动态规划**：四阶漏斗 F0 体检→F1 零 Token 广撒网→F2 无状态并发分诊→F3 深挖跨源验证；
   活调查图（Tasks/Hypotheses/Entities/Clues）+ 线索触发分支（向前/向后/横向/强制反证）。
4. **分级上下文 VFS**：强化已有 session VWM（keep_recent + token 阈值折叠 + retraction eviction，
   049 FR-011 已修 223K 爆栈）为三区硬预算（静态前缀 / 焦点 CaseBoard / 物理滑窗）+ L2 三级骨架按需挂载/unmount→阴性声明。
5. **数字暗房**（新建 `darkroom/`）：6 维退化诊断→物理优先 L_phys（最优原生帧 + 多帧亚像素融合 + 暗光/色偏/透视）
   →条件神经 L_neural（BasicVSR++/NAFNet）；双轨溯源，神经图不回灌 ReID/测距。
6. **四维匹配**（新建 `matching/`）：语义 omni_v1 / 专用实例+Part-ReID / 局部 DINOv2+SuperPoint-LightGlue /
   光照感知属性；二进制 Filtered ANN + 轨迹质量加权池化 + k-reciprocal 重排 + 透明分数拆解 + 诚实质量门。

**领域中立**：内核只出中性几何测量；「尾随/交接/踩点/反侦察」等刑侦语义命名与阈值进 `scenario/packs/`（宪法 VII）。

## 3. 功能需求（分期）

### P0 止血（FR-001..012，对应 plan.md §2 坐实清单）
- FR-001 `inspect_video_window` 原生支持 `video_id`；签名↔提示词↔schema 三者对齐（layout/adaptive_dedup 要么实现要么从提示词移除）；roi nullable。
- FR-002 `read_frame_text` 真正按 `video_id` 取片，不静默读第一路。
- FR-003 `scan_video_segments` 发射 `session_observations`，使粗扫结论可进 claim。
- FR-004 `InvocationError("invalid_arguments")` 附精确字段路径+原因；拒绝记 `ok=False`。
- FR-005 `policy._summary` 读 `code/message`（与拒绝载荷同键），摘要不再空。
- FR-006 `detect_window` ToolMessage 净化同时裁 `tracks`（与 detections 同口径）。
- FR-007 `recall_observation` 缓存 detect_window 观察 + 同 obs_id 去重 + 单轮软上限；豁免有界。
- FR-008 迭代触顶不得伪装 `ok=True`；前导语不得成终答；触顶信号诚实 surfaced。
- FR-009 `_reply_usage` 读嵌套 `entry["usage"]["input_tokens"]`；单测用真实 `cost_entry()`。
- FR-010 A4 investigate 切到 T018 合规子执行器（同一 Session 内核 + VWM），杀 legacy 1M 崩溃路径。
- FR-011 跨机位 `subject_key` 共享（实体/区域级，非逐源 claim_id）；阴性发现进覆盖层不落融合事件。
- FR-012 T010 诚实勾选（未实现 fan-out 则取消 [X] 或实现）；清理 test_dbg_055.py / DB 瘦身。

### P1 通电一条完整链（FR-020..027）
- FR-020 catalog BUILD 接线进主链：入库异步编译 L0+L1 tracklets（进出边/最优裁片/粗属性）+ 二进制 ANN（去 20K 截断）+ 单级 spine。
- FR-021 ONE 行为原语族（loitering/reentry，中性几何，按机位自身分布标定，candidate 非 confirmed）。
- FR-022 `dispatch_parallel_inspect` 作为 compound skill（Semaphore 4-6 + LPT），单步 ≤300 字 JSON + 帧指针，原图不进主上下文。
- FR-023 三区硬上下文强化 + 焦点 CaseBoard（dossier/hypothesis/entity 扩展）+ 物理滑窗。
- FR-024 四层案卷：已确认定量事件 / 已锚定视觉候选线索(suspected) / 多假设正反证链 / 覆盖与阴性声明。
- FR-025 取消 SubagentRail 50% 几何衰减，分片独立显式配额。
- FR-026 多轮追问零重解码（七项指纹复用 L0/L1）。
- FR-027 静物增减 + OCR/ASR 通道诚实降级（audio_absent 三态）。

### P2 GT 门控逐个加算子（FR-030..035，一次一个，测出增益才默认开启）
- FR-030 暗房物理多帧融合（静态刚性 ROI 优先）+ 双轨溯源。
- FR-031 专用 OSNet-AIN ReID ONNX，先在 20-30 组真实跨机位 GT 上证明 Rank-1/mAP > omni_v1。
- FR-032 条件 Part-ReID（换装/遮挡失败案例驱动）。
- FR-033 条件局部物证 DINOv2+SuperPoint-LightGlue（唯一微物证）。
- FR-034 条件神经超分 L_neural（仅辅助，enhanced 标注）。
- FR-035 开放词汇/SAM2/RTMPose 按需精算 Provider（激活 providers/ 槽位）。

## 4. 验收标准（重基线，GT 门控，无 GT 不宣称准确率）

- SC-001 P0 后真实 4×30m：**0 次 400 崩溃、0 次 invocation_rejected、token 记账误差 <5%**（对账 calls.jsonl）。
- SC-002 P0 后重测干净基线（token/墙钟/拒绝数），P1 靶子以此为准（**244万是坏基线，不得直接当降幅分母**）。
- SC-003 P1：单路 30m 编译 100% tracklet 覆盖（零 VLM token）；4 路问答产出可点击追溯原帧的结构化线索 + 覆盖声明；案卷正文非空且诚实分层。
- SC-004 P1：行为原语 precision 在真实 SD 素材上**实测报告**（不预设漏斗比）；占用/计数是估计非精确人数。
- SC-005 P2：专用 ReID vs omni_v1 真实 GT Rank-1/mAP 对比报告；暗房多帧融合真实模糊车牌/文字 OCR 提升率；**无提升或高幻觉算子不默认开启**。
- SC-006 每阶段四门绿（dispatch 指纹 / 架构 / i18n / 密钥）；受指纹符号变更显式评审；双语；租户收窄。
- SC-007 100h 端到端推演是**情景推演**，无 GT 不得当产品能力宣称（同宣传片「情景演绎」红线）。

## 5. 宪法护栏（不可违反）

- I 证据三元组（帧+测量+原话）；III 判别式测量 vs 语义；V 诚实降级（失败不写未检出/成功）；
  VI 无独立 GT 不宣称准确率；VII 域规则进 packs；X 唯一执行循环（compound 内批执行，不建第二环）；
  XII 041 append-only 唯一事实源（上下文物理逐出只动 prompt 数组，041/WorkingSet 全保真）。
- 租户隔离：新查询带 tenant_id+user_id；跨用户/不存在同形 404。
- 凭证纪律：Key 只经运行时内存/加密库；日志/报告/测试快照不得明文。
- 绝不 `git add -A`；不提交 .env/var/*.key/credentials。

## 6. 范围外（明确不做）

- 不 wholesale 退役 `agent/loop/`（它装 ledger/timeline/entity_tools/camera_topology/trace_answer 跨视频底座）；只外科手术退死 dispatch/controller 残余。
- 不一次铺 20+ 模型广度（SAM2/RTMPose/GroundingDINO/DINOv2/SuperPoint/SOLIDER/CLIP-ReID/BasicVSR++/NAFNet/Retinexformer/Whisper/PaddleOCR/BoT-SORT/RF-DETR/FAISS/Qdrant/pgvector）；GT 门控逐个加。
- 不建实时 live 链路（017 另 spec）。
- 不放宽任何诚实门来「打破正文空死锁」；修结构（共享 subject_key + 鼓励测量 + anchored-lead 层）让门合法通过。
- 无 GT 不宣称召回/准确率/降误报。