# 11 · NVIDIA VSS（Video Search and Summarization）拆解与借鉴

> 对象：NVIDIA **AI Blueprint for Video Search and Summarization**（VSS）。
> 定位：**参考架构**（reference architecture），不是开箱即用的产品；NVIDIA 自己写明"部署在可信隔离网络，
> 认证/TLS/限流/外网访问由基础设施负责"。
> 来源：`docs.nvidia.com/vss`（2026-11 抓取）、GitHub `NVIDIA-AI-Blueprints/video-search-and-summarization`、
> 以及 `docs/research/01-industry-platforms.md` §4.1 的官方基准摘录。
> 结论：**抄它的"复核范式"，不抄它的"技术栈"。**

---

## 1. 它是什么（三段式）

```
① 实时视频智能（RTVI）            ② 下游分析                ③ Agent 与离线
┌──────────────────────┐    ┌────────────────────┐   ┌──────────────────────┐
│ RT-CV   检测+跟踪      │    │ Behavior Analytics │   │ MCP Agent            │
│ RT-Embed 向量          │───►│  · 轨迹/速度/方向    │──►│  · 视频理解(VLM)      │
│ RT-VLM   字幕/事件     │broker│  · 绊线/ROI/违规    │   │  · 语义检索           │
└──────────────────────┘    │  · violation→incident│   │  · 长视频摘要         │
                            │ Alerts Microservice │   │  · 片段/快照取回       │
                            │  · VLM 复核 + 理由链 │   │  · 事件/告警记录       │
                            └────────────────────┘   └──────────────────────┘
```

- **① RTVI**：DeepStream + TensorRT/Triton；三类微服务 —— `rt-cv`（RT-DETR / Grounding DINO / Sparse4D）、
  `rt-embed`（Cosmos-Embed1）、`rt-vlm`（Cosmos Reason / Qwen3-VL），结果以 **protobuf** 发到
  **Kafka / Redis Streams / MQTT**。
- **② 下游分析**：`behavior-analytics` 消费帧元数据，算轨迹与行为，产出 `nv.Behavior` / `nv.Incident`；
  `alerts` 微服务按 sensorId+时间取回片段，交 **VLM 复核**，结论落 Elasticsearch（可选发 Kafka）。
- **③ Agent**：**MCP** 统一工具面（视频理解、语义检索、摘要、片段取回、分析数据、事件记录），
  并配套 **Agent Skills（agentskills.io 规范）**，让 Claude Code / Codex 这类 harness 直接驱动部署与运维。

---

## 2. 它怎么做的（6 个关键机制）

### 2.1 违规与事件分离：`violation`（每帧）→ `incident`（超时长）

Behavior Analytics 先算四类**违规**（proximity / restricted-area / confined-area / FOV-count），
再用**状态机**累计"持续时长"，超过阈值才升级为 **incident**。

> 与我们 017/018 的 `P01/P02/P09/P12 + 事件生命周期` 是同一范式。它的价值在于**命名与边界很干净**：
> 违规是"瞬时判定"，事件是"持续判定"，两者不混。**建议照抄这个分层命名。**

### 2.2 VLM 复核的三态，且 `rejected` 不产生实时事件流

```
confirmed            → 写入 ES + Kafka + Redis Streams + WebSocket（发出去）
rejected             → 只持久化（标为误报），【不产生实时事件流】
verification-failed  → 原始事件保留，失败原因写入 responseCode/Status（不误判为误报）
```

> 这是全篇**最值得抄的一条**：误报在**源头**掐断，而不是"发出去再让下游过滤"。
> 我们的 017 已有 `verification-failed`，但**没有规定 `refuted` 不进推送队列**——应补。

### 2.3 prompt 三段式：正例清单 + 反例清单 + 场景词表

NVIDIA 官方原话：显式列举正负判据的 prompt，相对泛化 prompt
**"cuts false-positive rates by an order of magnitude"**。

> 我们的 `P2/VLM 判读` 现在多是"有没有异常/是不是持械"这种开放式问句。**应改成三段式模板**，
> 并在 `018` 里把模板作为包资产版本化。

### 2.4 把物理判据编码进 prompt（freeze test）

Near-miss 案例：让 VLM 执行一个**可证伪的几何检验**——
"如果行人站着不动，叉车会不会从他身上开过去？"只有通过才 confirmed。

> 这比"判断危险不危险"高级得多：**VLM 不自由发挥，只回答一个可验证的问题**。
> 我们的原语（间隙/TTC/方向/滞留）天然适合这种问法，应在 `018` 全面采用：
> 例："若此人保持当前方向，他会不会在 3 秒内跨过黄线？"、"这个箱子的宽度是否超过扶梯踏板宽度？"

### 2.5 多相机与 3D（Sparse4D + BEV 融合）

VSS 提供 `rt-cv-3d`：多视角 3D 检测 + BEV 融合，用于仓库/工业场景。

> 我们 **019** 的跨镜先做"2D + ReID + 时空门控"，3D 是远期。但 VIRAT 已提供 **img→world 单应**，
> 可以先做**地面平面 2D→米制**，不必上 3D。

### 2.6 Agent 工具面 + Agent Skills

MCP 工具是"能力目录"，Agent Skills 是"运维脚本的封装"，两者都在 CI 里有 eval。

> 我们 011 已有 MCP 最小适配器、harness 工具目录、Recipe；可考虑**兼容 agentskills.io 规范**，
> 让客户/生态用 Claude Code 直接驱动我们的 `panoptes` CLI。这是生态层面值得抄的一手。

---

## 3. 硬约束（决定我们能不能抄）

| 项 | 数字/条件 | 出处 |
|---|---|---|
| RT-VLM 容量 | 单张 H100 上 Cosmos3-Nano **约 51 路**（10 s 切片、告警模式、3.6 s/片） | 官方基准 |
| 开放词表检测 | Grounding DINO 约 **6 路**/H100；RT-DETR 约 **50 路** | 官方基准 |
| 告警复核吞吐 | 单 H100 **147 路并发、1.01 s/次** 复核 | 官方基准 |
| 部署 | Docker Compose 或 **Helm/K8s**；NIM 模型；可信隔离网络 | 官方文档 |

**含义**：VSS 的"每路都跑 VLM"只在**有大量 H100/L40S** 时成立；1000 路全量 VLM ≈ 20 张 H100。
我们做客户现场（边缘盒子、无 GPU 或单卡），**只能走"事件触发 + 裁片复核"**——这也正是我们 017 的路线。

---

## 4. 逐项对照：我们 vs VSS

| 维度 | VSS | 我们（017/018/019 设计） | 判断 |
|---|---|---|---|
| 在线感知 | DeepStream + TRT，GPU 集群 | PyAV/ONNX，边缘盒子 | 它更强，但绑定 NVIDIA 硬件 |
| 事件分层 | violation → incident（时长状态机） | 原语 → 事件（生命周期） | **同构，命名可抄** |
| VLM 定位 | 复核（alerts 微服务） | 复核（P2/裁片路径） | **一致** |
| 三态裁决 | confirmed/rejected/verification-failed | suspected/confirmed/refuted/verification-failed | **我们更细**（多"疑似"） |
| `rejected` 处置 | 不发实时流 | 未规定 | **要补** |
| prompt 设计 | 正负判据 + 可证伪检验 | 多为开放式问句 | **要改** |
| 测量层 | 主要靠 VLM reasoning | **确定性测量（L4）+ 三元组** | **我们更强** |
| 跨相机 | 2D/3D + BEV 融合 | ReID + 时空门控（019） | 它更强，但重 |
| 检索 | RT-Embed + NeMo Retriever | EmbeddingGemma + 词法/视觉 RRF | 各有所长 |
| Agent | MCP + Agent Skills | MCP 最小适配 + harness + Recipe | **Skills 规范可抄** |
| 多租户/审计/双语 | 假定由基础设施提供 | 平台自带 | **我们更强** |
| 离线报告 | 摘要/问答 | P0–P6 六章报告 + AR 视频 | **我们更强** |
| 部署门槛 | GPU + K8s + 多个 NIM | Compose + 边缘盒子 | **我们更轻** |

---

## 5. 值得借鉴的 8 条（按可落地性排序）

| # | 借鉴 | 落到哪 | 成本 |
|---|---|---|---|
| 1 | **`refuted` 不进实时推送队列**（只落库+可查询） | 017 补一条 FR；018 生命周期 | 极低 |
| 2 | **VLM 判读 prompt 三段式**（正例/反例/场景词表）并版本化 | 018 包资产 | 低 |
| 3 | **把 VLM 问句改成可证伪判据**（freeze test 模式） | 018 判读模板 | 低 |
| 4 | **violation / incident 两层命名与边界** | 017/018 术语 | 极低 |
| 5 | **观测流用 schema 定义 + 可挂 broker**（protobuf 或 JSON Schema） | 017 契约 | 中 |
| 6 | **MCP 工具面命名对齐**（search/understand/summarize/clip/incidents） | 019/020 与 011 | 中 |
| 7 | **Agent Skills（agentskills.io）兼容**，让外部 harness 驱动我们的 CLI | 长期 | 中 |
| 8 | **地面单应做米制**（不必上 3D），VIRAT 已有 homography | 017/019 | 低 |

---

## 6. 不值得照搬的 5 条

1. **NVIDIA 硬件/NIM 绑定**：客户现场未必有 GPU，必须有 CPU/边缘路径。
2. **十几个微服务 + K8s/Helm**：5–7 人团队运维不动；我们先"单体模块化 + 按进程拆分"。
3. **每路常驻 VLM**：单 H100 约 51 路，成本与采购都不成立；我们走事件触发。
4. **Elasticsearch + Kafka + 图数据库全家桶**：先用 PG + 可选 Redis Streams，上量再换。
5. **"网络可信"假设**：VSS 假定认证/TLS/限流由基础设施负责；我们面向政企必须自带（已有）。

---

## 7. 一句话结论

VSS 证明了我们的**主路线是对的**（两级注意力、VLM 只做复核、违规与事件分离、三态裁决），
并且在**工程严谨度**上给了我们三个可直接抄的细节：**`rejected` 不发、prompt 正负判据、
把物理判据变成 VLM 的可证伪问句**。

但它是一条**重硬件、重运维**的路线；我们的差异化恰在它的弱项上：
**确定性测量 + 证据三元组 + 多租户/审计/双语 + 离线报告闭环 + 轻部署**。
**抄范式，不抄栈。**

---

## 8. 落地记录（2026-11-04）

第一轮只动提示词，不动管线（可回退、可单独评测）：

| 文件 | 改动 | 对应上文 |
|---|---|---|
| `agent/zone_adjudication.py` | `TRAIN_PROMPT` 升 **v-train@2.0**：正例 P1–P3 / 反例 N1–N4 / 反事实检验；解析器改 `_parse_verdict`，把「模型自判证据不足（null）」与「解析失败」分开留痕（`verdict_how`） | §2.3 / §2.4 |
| `scenario/packs/superpod_prompts.py` | 通用 `sub_question` 改为反事实式（先写“什么都没发生”的预期三件事，再只报不符） | §2.4 |
| `agent/scene_guard.py` | 场景四选一收紧为**纯字母**，去掉“可跟 10 字说明”；`max_tokens` 保持 80 作为防截断上限（截断会静默关掉场景路由） | §2.2 闸门/复核分档 |

**实测（真实网关 `deepseek-v4.1-flash`，v-train 1.0 vs 2.0，同一批帧各 13 次）**

- 三态判定完全一致（全部 false，样本里确实没有列车经过），**没有出现准确率变化**——所以不能宣称“提示词改版降误报”。
- 新提示词每次多约 **110 个输出字符**（≈90 → ≈200），换来可回查的 `checks / negative_hit / quote / counterfactual`。
- 真实网关暴露出 2.0 初版的一处歧义：「你还能判断“有车”吗」被模型读成「能判断没有车」。
  已改成「涂黑轨道带后还看得到列车车体吗」，复测输出变为「不能，涂黑后没有车体」。

**结论**：这一轮买到的是**可审计性**，不是准确率。要证明降误报，得先有 GT（`gt_v2` 里没有列车在场标注）。

---

## 9. 第二轮：把范式沉淀成平台基础能力（2026-11-04）

上一轮是三段提示词，**换一个场景就得重写一遍**。这一轮把可复用的部分抽出来：

| 模块 | 职责 | 对应 VSS |
|---|---|---|
| `agent/verdict.py` | 三态裁决契约 `confirmed/rejected/unreviewed` + 统一解析（`json`/`bare`/`substring`/`explicit_null`/`truncated`）+ 证据字段 `checks/negative_hit/quote/counterfactual` + `reason_zh` | Alerts 微服务的 verdict + reasoning trace |
| `prompts/criteria.py` | `VerdictCriteria` 声明 → 统一提示词渲染；**零领域词**，构造期拒绝“没有反例”的判据 | alert verification 正例/反例/反事实三段式 |
| `scenario/packs/train_verdict.py` | 列车判据（领域词只允许在这里） | 分类型 prompt |
| `prompts/registry.PromptTemplate.tier` | `gate / verdict / narrative` 三档 + lint | RT-VLM `OSL=1`（51 路/卡）vs 复核（147 路/卡）的成本分档 |

**关键约束（都写成测试）**

- `tests/unit/agent/test_verdict.py`：**“没复核”绝不能变成“否决”**——`explicit_null`、`truncated`、垃圾输出全部落 `unreviewed`；截断优先于内容（半截 JSON 里的 `true` 不作数）。
- `tests/unit/test_verdict_criteria.py`：正例/反例/反事实缺一不可；编号必须完整出现在渲染结果里；渲染器不得出现领域词（宪法 VII）。
- `tests/unit/test_prompt_tiers.py`：每个内置提示词必须声明 tier，且 **gate 档不得要求结构化 JSON**。

**新增一个事件类型的成本**从“写一段提示词 + 再写一个解析器”降为：

1. 在场景包里声明一份 `VerdictCriteria`（正例/反例/反事实 + `field` 名）；
2. 调 `render_prompt()` 拿提示词；
3. 解析统一走 `parse_verdict(raw, key=<field>)`。

管线、报告、审计字段都不用动。

**回归**：`ruff` 全过；`pytest tests/unit` 1136 通过 / 1 失败（`player-package` schema 存量漂移，与本轮无关）；
真实网关复测列车裁决，三态与证据字段均正常（12.8s / 16.5s 两帧，全部 `false` + `checks` + `quote`）。

**还没做的**：`v-hazard`（抛洒物/逆行主路径）尚未迁到判据体系——那是主链路，改动必须先有 GT 回归；
MCP 工具面命名对齐、agentskills.io 兼容仍是待办（见 §5 第 6、7 条）。

---

## 10. 第三轮：031 裁决契约（2026-11-04）

第二轮把范式抽成了模块，但**没有 spec 依据**（违反「规格先于代码」）。第三轮补的是规格与硬约束：

- `specs/031-adjudication-contract/`：5 个用户故事 / 14 FR / 7 SC / 3 份 JSON Schema /
  research（7 个决策）/ data-model / quickstart / tasks(30)。
- 实现落点：
  - `agent/verdict.py`：`parse_mode` + `reason_code` 拆分、7 类失败原因、**判据冲突 → unreviewed**、
    `VerdictRecord`（`attempts` + `consistency`，不一致时 `final_state=null`）、`tier_summary`、
    `Verdict.from_dict`（历史按当时版本读）。
  - `prompts/criteria.py`：判据必填双语、`criteria_id`/`version`、`tier`、
    `RenderedPrompt`（正文 + `criteria_ref`/`prompt_ref`）、闸门档只输出一个词。
  - `scenario/packs/train_verdict.py`：中英双语判据 + `build_gate_criteria()`。
  - `scenario/packs/escalator_verdict.py`：**第二个事件类型，纯判据资产**（SC-003 的证明）。
  - `pipeline/zone_pipeline.py`：报告分开统计「确认/否决/未复核」、显示未复核原因与模型原话、
    缺原话移入「已知局限」。
  - `packs/contract.py` + `packs/loader.py`：manifest 增 `verdict` 块（`criteria_ref` / `tiers`），
    安装期校验判据文件完整（缺反例/缺英文/版本或档位不符 → 拒绝）。
  - `i18n/strings.py`：`verdict.state.*` / `verdict.reason.*` 双语键。
- 新增测试：契约（schema 校验）、故障注入（6 类失败 + 不一致）、报告可追溯、档位结构、
  包安装校验、判据双语与冲突。

**边界（照旧）**：这一轮仍然**不证明准确率**，只证明「失败可见、结论可追溯、判据可插拔」。
真实网关冒烟只用于确认记录结构，不用来宣称降误报。
