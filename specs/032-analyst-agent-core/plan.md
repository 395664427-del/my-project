# Implementation Plan: 有身份的勘查循环（勘查员 Agent 核心）

**Branch**: `032-analyst-agent-core` | **Date**: 2026-11-09 | **Spec**: [spec.md](./spec.md)

**Input**: Feature specification from `/specs/032-analyst-agent-core/spec.md`

## Summary

把"看视频"从**代码驱动的传送带**改成**一个带身份的勘查循环**：单一可变状态承载一次勘查，五个转移（决定 / 执行 / 并入 / 判定 / 作答）构成循环，执行是唯一外部 I/O；在其上补齐角色（五元组）、十二个原语、四层记忆（含晋升与撤回）、覆盖平账、软预算与独立复核。

技术路径不新建系统，而是**把已有的"眼睛"接上"人"**：

- **复用**：`agent/eyes.py`（六种看法）、`agent/eyes_tools.py`（场景策略与钳窗）、`perception/engine.py`（真测量）、`perception/mot.py`（跟踪）、`evidence/`（观测与记忆）、`platform/`（任务、鉴权、迁移）、`llm/`（网关、缓存、台账）。
- **改造**：`agent/agent_runtime.py:277` 的三次取证硬上限、`eyes_tools.clamp_window` 对 `scan` 的截断、`eyes.py` 的固定 12 帧、`platform/agent_api.py:610` 的 `history=None`、`agent_runtime.py:43` 丢弃的 `ToolSpec.boundary`。
- **新增**：`agent/loop/`（状态、五转移、不变量、投影）、`agent/roles/`（角色目录与六段式渲染）、`agent/jobs/`（可恢复作业）、原语工具薄层、`investigations` 相关表与端点。
- **对齐既有**：`reasoning/controller.py` 从"深推理主路径"降级为"管线型 Recipe"；`mode=deep` 与 `mode=auto` 走同一个循环，只是预算档与工具子集不同。

**关键约束**：不改 P0–P6 行为（FR-065/SC-012）；角色与流程是平台资产，场景包只注入词汇与判据（宪法 VII）；任何上限必须可见、可解释、可申请扩张（本项目对"不要带任何边界"的工程定义）。

## Technical Context

**Language/Version**: Python >= 3.11（本机运行 3.13 / 3.14）

**Primary Dependencies**: 不新增外部依赖。复用 `pydantic>=2.6`（状态与契约模型）、`opencv-python`（帧提取）、既有 `panoptes.agent` / `panoptes.perception` / `panoptes.evidence` / `panoptes.platform` / `panoptes.llm`。作业模型复用既有任务队列与 SQLite，不引入新 broker。

**Storage**: SQLite + 现有迁移体系（新增 V22）。新增：`investigations`、`investigation_steps`、`findings`、`entities`、`coverage_snapshots`（或状态内嵌 JSON + 索引列）、`investigation_jobs`。扩展：`observations`（补 thought/action/superseded_by）、`memory_summaries`（按事件粒度写，替代整片字符串）。不新建离线建库表（出范围）。

**Testing**: pytest（`tests/unit`、`tests/contract`、`tests/integration`）。三类新测试：①六条不变量的性质测试（对随机状态序列断言）；②失败分支注入（超时 / 截断 / 重复调用 / 不变量违反）；③契约测试（JSON Schema 校验 + 端点）。

**Target Platform**: Linux 服务器 + 边缘盒子（离线可运行，不依赖云 API；无视觉档案时降级为仅目录 / 仅检索）。

**Project Type**: 单仓库 Python 库 + CLI + Web 服务（既有结构，零构建前端）

**Performance Goals**: 20 分钟视频、开放问题，**5 分钟内**给出 ≤3 条候选（SC-001，首值 provisional）；首句进度事件在建档等待开始后 **5 秒内**可见（SC-014）；同视频二次勘查的边际帧消耗显著低于首次（无硬阈值，由 kill 检查点标定）。

**Constraints**: 不引入静默截断——所有上限必须经 Governor 且返回剩余量（FR-014/046）；"未看 ∪ 取证失败"非空时禁止"未发现异常"（FR-040）；测量只允许一个实现（FR-022）；时间基准唯一（FR-058/059）；既有 P0–P6 事件数与测量值零差异（SC-012）。

**Scale/Scope**: 单次勘查最多 3 条正文结论、5 条复核、12 原语、3 个角色；单视频最多 2 小时；账本按用户隔离，目录可同视频共享但需版本校验。

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| 原则 | 判定 | 依据 |
|---|---|---|
| **I 证据链优先** | ✅ PASS | FR-041 要求每条结论有可解析证据指针（区间 + 观测标识 + 来源）；FR-028 无证据拒绝作答；FR-042 测量与视觉冲突必须并列。比现行"对话只加覆盖声明"更严 |
| **II 免费信号先行** | ⚠️ 条件通过 | 循环是模型驱动的，若不约束，模型可能第一手就调视觉。**落地约束**：T1 首轮必须注入一个零 token 动作（`motion_map` 或 `catalog`）并留痕；实现时由 `decide` 的首轮钩子强制，不靠提示词自觉。见 research R11 |
| **III 分层模型** | ✅ PASS | 测量端口只返回数值与有效性（FR-022），角色只产出语义；`ask_verifier` 只读证据不产出测量。判据仍在包内（宪法 VII） |
| **IV 双语完备** | ⚠️ 条件通过 | FR-064 要求角色名 / 拒绝原因 / 扩张理由 / 缺口说明双语。**落地约束**：`answer.schema.json` 与状态枚举的中英文在 schema 层设为必填，缺一即契约测试失败，不依赖人工自觉 |
| **V 诚实降级** | ✅ PASS | 这是本规格内核：四类覆盖分区（FR-038）、失败即"取证失败"（FR-043）、三态裁决（FR-029）、回滚不产出结论（FR-061） |
| **VI 对照组与回归纪律** | ⚠️ 条件通过 | 本规格**不承诺准确率**（无 GT）。**落地约束**：①SC-012 回归以"事件数 / 测量值 / 类型"为比对字段，**不得用时延**（缓存导致同视频 26 倍波动）；②Kill 检查点（10 段）作为架构可证伪门；③任何提示词或模型变更必须附对比表 |
| **VII 场景包边界** | ✅ PASS | 角色、流程、停止判据是平台资产（FR-002）；包只提供事件类型、判据文本、领域词表、阈值。FR-066 明确不要求包改写 |
| **VIII 凭证与密钥纪律** | ✅ PASS | 状态与轨迹不落提示词原文与密钥；投影只携带事实与指针。沿用既有 `SecretBox` 与脱敏 |
| **IX 不以档位拒绝任务** | ✅ PASS | 无档位闸门；预算是软治理且用户可覆盖为"不限"（FR-045）；只对"未知能力"返回具体缺口 |

**门禁结论**：无阻塞项。两个条件项（II、IV）已在 research 中给出**代码层**的落法，不依赖自觉；一个条件项（VI）用 Kill 检查点 + 回归字段定义收口。

## Post-Design Constitution Re-check

Phase 1 产出（data-model + 6 份 JSON Schema + quickstart）完成后逐条复核：

| 原则 | 复核结论 |
|---|---|
| **II 免费信号先行** | `investigation-state.schema.json` 把 `free_signal_passed` 设为 `running` 状态的必要条件；首轮无零 token 动作的状态非法，契约层即拒绝 |
| **IV 双语** | `answer.schema.json` 对 `kind=failed` 的缺口强制 `reason_code + reason_zh/reason_en` 三者齐全（文案由 i18n 从原因码生成，不由模型自由写），对 `corrections[]` 强制 `reason_zh/reason_en`，角色与状态枚举亦为双语必填；缺一即校验失败 |
| **I 证据链** | `answer.schema.json` 对 `claims[].evidence` 设 `minItems: 1`；`evidence-pointer.schema.json` 要求 `observation_id` 必须指向 state 内存在的观测（交叉校验由 quickstart S4 覆盖） |
| **V 诚实降级** | `observation.schema.json` 的 `degraded` 与 `coverage.failed` 为封闭枚举；无"未检出"这一取值 |
| **VI 回归** | quickstart 显式声明"不验收准确率"，并把 Kill 检查点与 P0–P6 差异比对写成可执行场景；避免无 GT 时夸大 |
| **VII 包边界** | 角色目录不含任何行业词；包只通过 `pack` 字段注入词表与判据，schema 不做领域枚举 |

**结论**：设计阶段无新增违反项。

## Project Structure

### Documentation (this feature)

```text
specs/032-analyst-agent-core/
├── plan.md              # 本文件
├── research.md          # Phase 0：13 个设计决策
├── data-model.md        # Phase 1：实体、状态机、覆盖四分区、晋升与撤回
├── quickstart.md        # Phase 1：10 个验证场景 + Kill 检查点 + 回归
├── contracts/           # Phase 1：6 份 JSON Schema + api.md
└── tasks.md             # Phase 2（由 /speckit-tasks 生成）
```

### Source Code (repository root)

```text
src/panoptes/
├── agent/
│   ├── loop/                     # 新增：运行时内核
│   │   ├── state.py              # InvestigationState（唯一可变对象）
│   │   ├── transitions.py        # decide / merge / check / answer（纯函数）
│   │   ├── execute.py            # 唯一 I/O；调用五个端口
│   │   ├── governor.py           # 四维软预算、扩张与知情确认
│   │   ├── invariants.py         # 六条断言 + 回滚重试
│   │   ├── render.py             # state → 提示词视图（投影，非截断）
│   │   └── ascend.py             # 由细回粗
│   ├── roles/                    # 新增：角色目录与六段式
│   │   ├── catalog.py            # 五元组定义（investigator/verifier/examiner）
│   │   ├── prompts/*.py          # 六段式正文
│   │   └── render.py             # 渲染 + 稳定前缀（缓存分界）
│   ├── tools/                    # 新增：原语薄适配层
│   │   ├── catalog.py  skim.py  focus.py  track.py
│   │   ├── measure.py  read_text.py  transcript.py
│   │   ├── revisit.py  ascend.py  verify.py  answer.py
│   │   └── registry.py           # 角色 → 可用原语子集
│   ├── jobs/                     # 新增：可恢复作业
│   │   ├── runner.py             # 快照、续跑、幂等
│   │   └── progress.py           # 进度事件
│   ├── eyes.py                   # 改造：帧数与 fps 参数化
│   ├── eyes_tools.py             # 改造：scan 豁免窗口上限
│   └── agent_runtime.py          # 改造：Gov 取代 3 次上限、boundary 上线、渲染走 roles
├── memory/                       # 新增（或 evidence/ 扩展）：三表读写与压缩
│   ├── events.py  entities.py  observations.py  compress.py  recall.py
├── perception/engine.py          # 复用：暴露窄范围 analyze_scope
├── platform/
│   ├── investigations_api.py     # 新增：勘查端点
│   ├── migrations.py             # V22
│   └── tasks.py                  # 复用：作业队列与恢复
└── cli.py                        # 新增：panoptes investigate / trace

tests/
├── unit/          # 不变量性质测试、投影、预算、ascend
├── contract/      # 6 份 schema + 端点契约
└── integration/   # 失败注入、恢复、回归比对
```

**Structure Decision**: 沿用单仓库既有分层（`agent/` 承载行为、`platform/` 承载接入与持久化、`perception/` 承载确定性测量）。新增 `agent/loop` 与 `agent/roles` 两个内聚包，避免继续在 1400 行的 `agent_runtime.py` 里堆逻辑；原语以薄适配层放在 `agent/tools/`，每个文件只做"取参 → 调端口 → 组载荷"，不复制 `eyes.py` 或 `perception/` 的实现。

## 分期与灰度

六个阶段，每阶段可独立上线并有独立验收。红线：**任何阶段都不得让既有 P0–P6 行为改变**。

| 阶段 | 内容 | 工期 | 上线方式 | 验收 |
|---|---|---|---|---|
| **A 拆墙** | 3 次取证上限改 Governor；`scan` 豁免窗口上限；`eyes` 帧数参数化；`agent_api` 传 history；`boundary` 上线；删死代码（`review.py` 等） | 3–5 天 | 直接上线（纯放宽，可回滚 flag） | 同一问题取证覆盖从 ~36 秒提升；无回归 |
| **B 内核** | `loop/` 五转移 + 六不变量 + 投影 + `panoptes investigate --print-state`；端口全 Null | 2 周 | 影子模式（只跑不对外） | 不变量 100% 成立；五条失败分支均留痕 |
| **C 端口** | catalog（降级版）、skim、track、ascend、measure 换真引擎、memory 三表 | 2–3 周 | 5% → 25% → 100% 灰度 | 覆盖声明一致率 100%；agent 与 P4 测量零矛盾 |
| **D 角色与复核** | 三角色六段式、verifier 独立上下文、证据闸门前移 | 1–2 周 | 按角色灰度 | 无证据结论进正文比例 0 |
| **E 作业化** | 快照、恢复、幂等、进度事件 | 1 周 | 全量（替换同步调用） | 断连完成率 100%；重启不重复计费 |
| **F 收口** | 回归比对、Kill 检查点、文档与能力目录更新 | 1 周 | — | SC-012 零差异；Kill 结果归档 |

**缓存失效**：阶段 D 改身份提示 → `ResultCache`（键含 `prompt_version`）全量失效。必须：①新提示用新版本号，不与旧版本混跑；②发布前预热常用视频；③运维文档写明"那一周会变慢"。见 research R12。

## 风险与 Kill 检查点

| 风险 | 概率 | 影响 | 缓解 |
|---|---|---|---|
| 合并两套循环导致回归 | 高 | 高 | `reasoning/controller.py` 保留一版做 A/B；`mode=deep` 用 flag 切换 |
| 离线目录缺失使 catalog/skim 空转 | 高 | 中 | C 阶段先做"降级版 catalog"（复用 `temporal_segments`）；文档明确"只索引未看画面" |
| 提示词改写让缓存全失效、成本尖峰 | 高 | 中 | 阶段 D 灰度 + 预热；成本按周观测 |
| 不变量在长视频上频繁触发回滚 | 中 | 高 | 回滚前先做快照差分；长视频先压测 2 小时用例 |
| 无 GT 导致"提升"无法证明 | 高 | 高 | Kill 检查点 + 判断力阶梯（并行工作线） |

**Kill 检查点（硬门）**：阶段 C 结束时执行 10 段测试（10 段 10–20 分钟未标注视频，只问"有没有值得看的事"）。

- **≥6 段**产出至少 1 条人工认可候选，且列出未覆盖区间 → 继续；
- **3–5 段** → 缩减范围，只做"特定场景包内的勘查"，不做通用；
- **≤2 段** → 停手，转向素材 / 模型 / 领域匹配问题，不再堆功能。

结果写入 `validation.md` 并在阶段 D 启动前评审。

## 并行工作线：判断力阶梯

架构解决"过程"，不解决"判断"。这条工作线不阻塞 `loop/`，但决定它跑出来有没有意义。全部在**阶段 B 期间并行启动**。

| 层 | 做什么 | 为什么有效 | 工期 |
|---|---|---|---|
| **L1 冲突队列** | 把"测量 vs 视觉 vs OCR"互相矛盾的样本自动入队，只人工看这些 | 冲突是**免费的标注**；覆盖率高、成本≈0 | 3 天 |
| **L2 已排除时段库** | `negative_findings` 从"前提被否定"扩为"已看过且确认无事件"，进目录供后续少看 | 自有案例库，随使用自动增长 | 3 天 |
| **L3 30 段标注** | 10 段长 + 10 段硬负 + 10 段模糊指令，标"哪些时刻值得看" | 唯一真值来源；也是 L1/L2 的校准锚 | 5–10 人日 |
| **L4 离线回放** | 在 30 段上用已知答案跑 20 组策略（阈值/窗口/档位/是否复核/是否回粗） | **有反馈的试错**；在线开放问题只用来发现"该标什么" | 1 周 |

**红线**：不得用无反馈的在线循环当作学习。文档已论证：在错误的层里反复看只会加深错误。

## Complexity Tracking

> 本规格无宪法违反项，无需豁免。以下为**有意增加**的复杂度，逐条说明为何更简方案不够：

| 增加项 | 为什么需要 | 更简方案为什么不够 |
|---|---|---|
| 状态与视图分离（投影层） | 2 小时视频的账本无法整体进上下文 | 直接截断 = 静默说谎，违反原则 V；不截断 = 超上下文 |
| 可恢复作业 | 一次勘查 3–10 分钟，绑定 HTTP 请求必然断 | 同步 + 客户端重试 = 重复计费与重复结论 |
| 六条不变量 + 回滚 | 多原语写同一账本，错误会静默传播 | 只靠单测覆盖不到"跨步骤累积"的错误 |
| 三张记忆表 | 追问无法从整片字符串回答 | 继续用整片摘要 = 每次重看片，成本线性增长 |
| 独立复核角色 | 证据与推理混在一个上下文会自我确认 | 同一上下文自检 = 认同自己的推理 |
