# Implementation Plan: 深度分析引擎（Opsis P0-P6 管线）

**Branch**: `001-pipeline-engine` | **Date**: 2026-10-19 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/001-pipeline-engine/spec.md`

## Summary

把设计文档 §2 的实战方法论固化为可重复运行的 P0-P6 引擎：**输入一个视频文件，输出事件 JSON + AR 标注视频 + 证据链报告**。形态为 CLI（M1 PoC），后续由 002 挂到 openjiuwen agent 运行时、由 003 包成服务。

技术路线的三个要点：

1. **两路信号 + 注意力阶梯**：L0 免费信号（帧差、SSIM 去冗）全量先行导航 → L1 滑窗粗筛 → L2 聚焦审问 → L3 ROI 放大 → L4 定量测量收口。档位升级由 Gap 触发器驱动，不跳档。
2. **零 token 测量做最终裁决**：模板匹配/相位相关/间隙扫描给出位移与间隙曲线；「碰撞 = 冲击型转折 + 间隙归零」是唯一能把"疑似接触"定型为"碰撞"的判据（消解设计文档教训 11 的画面重叠歧义）。
3. **诚实降级贯穿**：预算断路器超限按固定链让步并写进报告；解析失败不得当作"无事故"；检测不到必须附对照组有效性证明。

## Technical Context

**Language/Version**: Python 3.11+（本机 3.13 可用）

**Primary Dependencies**: `opencv-python`（帧差/模板匹配/相位相关）、`numpy`、`Pillow`（帧内时间戳叠加/contact sheet）、`requests`（OpenAI 兼容 HTTP 客户端）、`pydantic`（数据模型与 schema 校验）、`PyYAML`（场景包与 gt_v2）、`jsonschema`（事件 JSON 校验）；外部可执行依赖 `ffmpeg`/`ffprobe`。CLI 用标准库 `argparse`（不引入额外框架）。

**Storage**: M1 为文件系统——产物目录（事件 JSON、标注视频、contact sheet、报告）+ 窗口缓存（JSON）。对象存储与任务库是 003 的事。

**Testing**: `pytest`；L0/L4 纯本地计算必须确定性可测（同一输入同一输出，宪法「质量门」）；模型调用以录制回放（fixture）方式做离线测试，避免测试消耗 token。

**Target Platform**: macOS / Linux 开发机（本地 CPU 跑 L0/L4）；产物与运行记录须可在无 GPU 环境复现。

**Project Type**: Single project（Python 包 + CLI）

**Performance Goals**: 60s 视频 P1 初筛阶段 ≤3 min；单条视频端到端 ≤15 min（优化后 5-6 min）；模型调用量相对"无 L0 全片滑窗"基线下降 ≥70%

**Constraints**: 单次模型调用 ≤45 帧、≤640px、JPEG q72；默认预算 ≤40 次调用与 ≤400K 输入 token 每分钟视频；免费信号先行（L0 必须先于任何模型调用执行）；凭证仅运行时入内存

**Scale/Scope**: 种子集 5 段视频（30-48s，1280×720，24-30fps）为 M1 验收基线；设计目标支持到 300s 视频；>10min 长视频的完整分段实现不在本轮

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| 原则 | 本 spec 如何满足 | 门禁证据 |
|------|----------------|---------|
| **I. 证据链优先** (NON-NEGOTIABLE) | 事件 JSON 强制 `evidence.{frames,measurement,model_quotes}` 三字段；三元组不全者不得进报告正文；L4 未完成前禁止定型碰撞，只能"疑似"；实体强制"方位+颜色+车型"锚定；测量结论覆盖冲突的模型口供 | FR-028/029/030/032；SC-006/007/014；`contracts/event.schema.json` 的 required 约束 |
| **II. 免费信号先行** | L0 帧差全量覆盖 + SSIM 去冗默认开启，且**先于任何模型调用**；L4 与 P3 网络调用并行；免费信号产物结构上不带定性字段 | FR-007/012/026；SC-004；`signals/` 模块无 verdict 字段（结构保证） |
| **III. 通用模型优先** | 全程只调通用多模态大模型，无专用模型；档位沿 L0→L1→L2→L3→L4 由 Gap 触发器推进不跳档 | FR-019/021；SC 无"专用模型"引入 |
| **IV. 双语完备** (NON-NEGOTIABLE) | 场景包 schema 强制中英双字段（事件名/严重度/处置指引）；报告分中文版/英文版同源出；CLI 提供语言参数 | FR-052；SC-009 |
| **V. 诚实降级** (NON-NEGOTIABLE) | 降级链固定且每次降级写进报告；解析失败识别为失败而非"无事故"；低置信度/伪影/跳过阶段进"已知局限"；措辞限于"初步线索/建议人工复核" | FR-038/040/043/046；SC-008/013 |
| **VI. 对照组与回归纪律** | 初筛强制插入对照窗（2 未命中 + 1 已命中）产出假阳率基线；提示词带版本号且报告引用；解析遵循否定优先 | FR-009/041/043；SC-005 |
| **VII. 场景包边界** | 管线骨架不内联领域参数；事件清单/提示词模板/L4 判据/阈值全部从场景包读取；V-gap 以"间距变化"模板 + 领域名词注入实现 | FR-017/044/053；`scenario/packs/` 为唯一领域参数落点 |
| **VIII. 凭证与密钥纪律** | 凭证读取收拢在 `llm/credentials.py` 单点、仅入内存；日志与产物脱敏 | FR-050/051；提交前密钥扫描 |

**结论：无违反项，Complexity Tracking 为空。**

## Project Structure

### Documentation (this feature)

```text
specs/001-pipeline-engine/
├── plan.md              # 本文件
├── research.md          # 阶段 0：技术调研与决策（含被否决方案）
├── data-model.md        # 阶段 1：数据模型（VideoProfile/Window/Candidate/Event/Evidence/Measurement/Report…）
├── quickstart.md        # 阶段 1：怎么跑、怎么验收
├── contracts/           # 阶段 1：CLI 契约 + 事件 JSON schema + 报告结构 + 场景包 schema
│   ├── cli.md
│   ├── event.schema.json
│   ├── report.md
│   └── scenario-pack.schema.json
└── tasks.md             # 阶段 2（$speckit-tasks 产出）
```

### Source Code (repository root)

```text
src/panoptes/
├── cli.py                    # CLI 入口：视频 / 关切 / 场景包 / 预算 / 输出目录 / 报告语言
├── config.py                 # 运行配置（预算阈值、并发、缓存目录、路径）
├── models/                   # 数据模型（pydantic）：VideoProfile, AnalysisPlan, Window,
│                             #   FreeSignalResult, Candidate, GapTrigger, Measurement,
│                             #   Evidence, Event, Entity, Report, BudgetLedger
├── llm/
│   ├── credentials.py        # 凭证单点读取（仅内存，永不落盘；宪法 VIII）
│   ├── client.py             # OpenAI 兼容调用 + 并发 + 指数退避重试 + 载荷封顶
│   ├── routing.py            # 快/强两级模型路由
│   └── cache.py              # 缓存键（视频 hash + 窗区间 + fps + 宽度 + 提示词版本）
├── prompts/
│   ├── registry.py           # 提示词版本注册与获取（v-sweep / v-gap / v-track / v-verify）
│   └── versions/             # 各版本提示词模板（含领域名词注入位、伪影排歧条款）
├── media/
│   ├── probe.py              # P0/T1：ffprobe 探测 + 解码实测帧数 + 音轨/黑帧
│   ├── transcode.py          # 标准化转码 + 转码后逐帧一致性校验
│   └── frames.py             # T2：抽帧 + 帧内时间戳叠加 + SSIM 去冗 + 载荷封顶
├── signals/                  # 免费信号（零 token）——结构上不含事件定性字段
│   ├── frame_diff.py         # T4：帧间差分突变榜（L0）
│   ├── ssim_dedup.py         # SSIM 关键帧去冗（L0）
│   ├── track.py              # T5：模板匹配质心跟踪 → 位移/速度曲线（L4）
│   ├── phase_correlate.py    # T6：相位相关相对位移（背景基准去抖）（L4）
│   └── gap_scan.py           # T6：像素边界扫描 → 间隙-时间曲线（L4）
├── pipeline/
│   ├── orchestrator.py       # P0→P6 编排 + 并行调度（P3 ∥ P4）
│   ├── budget.py             # 预算断路器 + 降级链 + 账簿
│   ├── parse.py              # 模型输出解析：JSON 优先 → 宽词表否定优先；截断=解析失败
│   ├── window_call.py        # 单窗调用封装（载荷/缓存/计量/解析的唯一入口）
│   ├── p0_profile.py         # 素材体检 + 分析策略生成
│   ├── p1_sweep.py           # 广域初筛（双路信号 + 强制对照窗）
│   ├── p2_focus.py           # 聚焦审问 + 三选一决策 + Gap 触发器判据
│   ├── p3_continuity.py      # 连续性校验（单次调用 ≤90 帧，超限降 fps）
│   ├── p4_measure.py         # 定量验证（并行于 P3）+ 碰撞/险情/正常判据
│   ├── p5_annotate.py        # 事件定型 + AR 标注渲染 + contact sheet（T7）
│   └── p6_report.py          # 报告生成（六章 + 降级记录 + 双语；T8）
├── scenario/
│   ├── loader.py             # 场景包加载与校验（按 schema）
│   ├── schema.py             # 场景包结构（含强制中英双字段）
│   └── packs/traffic.py      # 交通包实例（事件清单/严重度/L0 信号/提示词模板/L4 判据/阈值）
└── i18n/
    └── strings.py            # 双语文案与事件类型名映射（宪法 IV）

tests/
├── unit/                     # L0/L4 确定性单测、解析器单测（否定优先、截断识别）、预算降级单测
├── integration/              # 单窗端到端（fixture 回放，不消耗 token）
└── fixtures/                 # 录制回放的模型响应样本
```

**Structure Decision**: 采用单项目结构（`src/panoptes/` + `tests/`）。理由：

- M1 只有"引擎"一个交付物，多项目拆分没有收益；`single project` 是模板的默认且最简选择。
- **`signals/` 独立成层**是刻意的架构约束：免费信号必须能被"结构性地"看出不含定性字段（宪法 II 的可验证性），且 L0/L4 需要确定性单测（宪法「质量门」）。
- **`pipeline/` 与 `prompts/` 分离**：提示词按版本注册（宪法 VI）而非内联在阶段代码里，使"提示词变更 → 跑回归"可操作。
- **`scenario/packs/` 是唯一的领域参数落点**（宪法 VII）：管线代码内出现任何领域名词即为违规，可被评审直接发现。
- 后续 spec 的落点：002 在此结构上加 agent 注册层（不改 `pipeline/`）；003 加 `server/`；005 加仓库根 `web/`（零构建）。

## Complexity Tracking

> 无 Constitution Check 违反项，本节为空。

| Violation | Why Needed | Simpler Alternative Rejected Because |
|-----------|------------|-------------------------------------|
| （无） | — | — |

## Phase 0 / Phase 1 产出

- 阶段 0（研究）：[research.md](research.md) —— 关键技术决策与取舍（帧差算法选型、SSIM 去冗阈值、模板匹配与相位相关的分工、缓存键设计、结构化输出与降级解析策略、提示词版本化方案）。
- 阶段 1（设计）：[data-model.md](data-model.md) · [contracts/](contracts/) · [quickstart.md](quickstart.md)。
- 阶段 2（任务）：[tasks.md](tasks.md)（由 `$speckit-tasks` 生成，按用户故事分组）。
