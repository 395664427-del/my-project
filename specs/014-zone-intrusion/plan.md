# Implementation Plan: 高价值区域闯入监测场景包（区域判定 + 滞留事件 + 列车在场裁决）

**Branch**: `014-zone-intrusion` | **Date**: 2026-10-24 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/014-zone-intrusion/spec.md`

## Summary

把已离线原型验证的"高价值区域闯入监测"产品化为**第五个场景包 `zone_intrusion`**：用户在帧上划定敏感区域多边形（可存为机位预设）→ 确定性小模型管线（全片采样 → 6×6 切片人员检测 + 跟踪 → 区域包含状态机 → 滞留事件化 → 逐事件取证截图）→ 列车在场两级判定（免费信号提议 → 大模型逐区间三态裁决）→ 区域标注 HUD 视频（复用产物白名单 `video_annotated.mp4` 与播放源切换）→ 双语巡检记录（事件时间线 + 口径 + 局限）→ 011 聊天 Recipe 路由 → GT 评测门。不做事故定性，不碰 P0–P6 语义。全部默认参数来自三段真实铁路视频原型实测（v1 真列车被确认、v2/v3 手持误报被否决、滞留事件 13.0–14.5s 稳定检出；CPU 检测 48–68s/段）。

## Technical Context

**Language/Version**: Python 3.11+（引擎与平台），前端零构建（原生 ES Module 多页）

**Primary Dependencies**: FastAPI、onnxruntime/cv2.dnn（现有 L1 检测资产）、ffmpeg、Pydantic（场景包 schema）、pytest

**Storage**: SQLite（任务 + 区域预设，WAL）+ 本地/对象存储（视频、标注视频、帧、报告，按租户/用户隔离键）

**Testing**: pytest（unit/contract/integration）；区域判定/风险分级纯函数必须有同输入同输出单测（宪法质量门）

**Target Platform**: 本地/容器 CPU 推理（macOS 开发 + docker compose 部署）

**Performance Goals**: ≤5 分钟 720p–1080p 端到端 ≤4× 视频时长（原型实测 ≈3.2×：2fps 采样 + 6×6 切片检测为主耗时）；SC-003

**Constraints**: 主线零 token（大模型仅列车裁决与可疑事件复核，≤3 区间 + ≤3 事件次调用/任务）；确定性可复算（同参数重跑事件时间线逐行一致）；事件数字只来自确定性管线，大模型不生成事件、不计数；固定机位前提

**Scale/Scope**: 单段 ≤30 分钟固定机位视频；单任务数十事件量级；区域预设按机位×租户复用

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| 原则 | 判定 | 说明 |
|------|------|------|
| I 证据链优先 | PASS（口径变体） | 监测任务**不产事故定性**，不产事故事件三元组；替代口径：每起闯入事件 = 帧区间（进入/离开时刻）+ 截图证据（裁剪 + 全景帧）+ 可复算判定参数（FR-005/006/011）；列车裁决记录模型原话与峰值帧（FR-007）。报告无"我觉得"式结论，不做责任认定（产品红线天然满足） |
| II 免费信号先行 | PASS | 主线全部零 token 本地计算（检测/跟踪/多边形判定/运动块列车信号）；大模型只在区间裁决有界介入。原型实证：免费信号在固定机位下有效提议列车区间，在手持素材上误报由裁决兜底——两级设计正是本原则的落地 |
| III 通用模型优先 | 需论证（见 Complexity Tracking） | 全片人员检测跟踪由通用 VLM 承担在成本与一致性上均不可行（每任务 300+ 次视觉调用）；复用现有 L1 小模型资产（与 001/008/013 同构），VLM 仅做区间级确认/否决与可疑事件复核 |
| IV 双语完备 | PASS | 巡检记录 zh/en、HUD 文案与横幅 zh/en、聊天回话双语；复用 013 内置 CJK 字体方案（OFL 许可，随仓库分发） |
| V 诚实降级 | PASS | FR-012 失败路径（权重缺失/超限/缺区域 → 任务失败并说明，禁止空事件冒充"无闯入"）；FR-007 裁决三态（未复核→"疑似"不冒充确认、被否决→不挂状态）；远场最小可检高度与 ID 碎片化写入报告"已知局限" |
| VI 对照组与回归纪律 | PASS | zone_intrusion GT v1 + 事件级召回/精确率对比表门（US5）；滞留/命中/切片参数与检测器变更必须附对比表 |
| VII 场景包边界 | PARTIAL（见 Complexity Tracking） | 区域定义/滞留阈值/列车判据/风险分级/词汇/GT 全部落包；平台小改：`ScenarioPack.analysis_mode` 枚举增加 `monitoring` 值 + 编排分发分支 + 区域预设存储——与前轮 `statistics` 同性质的"新增能力档位"，非领域逻辑写入骨架 |
| VIII 凭证与密钥纪律 | PASS | 无新增密钥；网关调用走既有封装；裁决留痕只含模型标识与回答，不含凭证 |
| IX 不以内部阶段/档位拒绝 | PASS | zone_intrusion Recipe + 能力声明；"闯入/围栏/敏感区域"意图被执行而非降级为抽样看几帧；缺区域定义时引导补齐或明示默认区域，不静默兜底 |

## Complexity Tracking

> **Fill ONLY if Constitution Check has violations that must be justified**

| Violation | Why Needed | Simpler Alternative Rejected Because |
|-----------|------------|--------------------------------------|
| III：使用 L1 小模型确定性管线做全片人员检测跟踪，而非通用 VLM | 全片逐帧人员判定需 300+ 次视觉推理/任务且帧间不一致；原型实测小模型管线 3.2× 实时、可复算、零 token | VLM 抽样估计违反 SC-002（确定性）与 FR-011（可复算台账）；VLM 保留在区间裁决与可疑事件复核，各司其职 |
| VII：`analysis_mode` 增加 `monitoring` 枚举值 + 编排分发分支 + 区域预设存储 | 监测型任务在产物形态（事件时间线而非逐车台账）、风险分级语义、失败路径上与 statistics/collision 不同，需独立档位；区域预设是新的持久实体 | 塞进 statistics 会让统计管线携带事件分支与多边形语义，违反"管线骨架不随领域重写"；枚举扩展 + 一张预设表是最小平台改动，领域差异仍全在包内 |
| VII（续）：免费信号列车判据入包（signals/ 模块 + 包参数） | 判据阈值（前景占比/块宽比/时长）是领域参数，但运动块提取是通用能力 | 把阈值硬编码进 signals 模块会让 015+ 场景无法复用；模块收通用信号、阈值由包注入（与 013 的 StatisticsSpec 同模式） |

## Target Architecture

### 模块落点（全部为真实仓库路径）

```text
src/panoptes/
├── scenario/
│   ├── schema.py                 # ScenarioPack.analysis_mode 增加 "monitoring"；
│   │                             #   新增 ZoneSpec（多边形采样密度/切片参数/最小命中/最小滞留/
│   │                             #   合并间隔/列车信号阈值/风险容差/双语词汇），全部带实测默认值
│   └── packs/
│       └── zone_intrusion.py     # 新包：区域闯入监测（沿用 flow_stats.py 的模块化包声明模式）
├── perception/
│   └── zone.py                   # 纯函数：底部中心点含判定（射线法）→ 区域段（迟滞+合并）→
│                                 #   事件与列车区间的风险分级（±容差区间相交）；无 IO，确定性单测
├── signals/
│   └── train_presence.py         # 免费信号：MOG2 前景占比 + 最大块宽比 → 候选列车区间
│                                 #   （预热期跳过；阈值由 ZoneSpec 注入；只提议不定性）
├── pipeline/
│   ├── zone_pipeline.py          # 监测编排：probe→采样扫描（切片检测+跟踪）→区域状态机→
│   │                             #   列车信号→区间裁决→截图（裁剪+全景对）→双语巡检记录→
│   │                             #   run_dir 产物（frames/ + report.*.md + video_annotated.mp4
│   │                             #   + run_log.json + player_package.json 最小诚实包）
│   └── render_zone_video.py      # 区域 HUD 渲染（原型固化）：多边形高亮/人框三色/列车横幅/
│                                 #   事件计数；文案走 i18n，zh 用内置 CJK 字体（复用 _load_font）
├── agent/
│   ├── recipes/builtin.py        # 注册 zone_intrusion Recipe：口径声明 + 区域要求 + 成本/耗时预期
│   ├── zone_adjudication.py      # 区间级裁决（镜像 stats_adjudication）：JSON 三态解析、
│   │                             #   截断识别为失败、留痕结构；视觉调用走 fast 模型路由
│   └── planning.py               # 监测类意图（闯入/围栏/敏感区域/入侵/铁路沿线/禁区/zone/perimeter）路由
├── i18n/strings.py               # 监测报告/任务/HUD/横幅双语字符串（同批 zh/en）
├── eval/
│   └── zone_intrusion.py         # gt_v1 评测：事件级召回/精确率（±1s 区间对齐）/分区域误报数/
│                                 #   列车裁决正确率
├── cli.py                        # `panoptes zone` 子命令（--video --zones-json --pack --lang --no-hud）
│                                 #   与 `panoptes eval zone-intrusion` 子命令
platform/（src/panoptes/platform/）
├── tasks.py                      # TaskRunner 分发 mode="monitoring" → zone_pipeline（异步、进度、取消）
├── app.py                        # mode 校验 + monitoring 包默认；任务 payload 带 zones
├── db.py / migrations.py         # zone_presets 表（tenant_id+user_id+video_id+name+polygon+params）
├── agent_api.py                  # 聊天 mode="monitoring" 分支（镜像 statistics 桥）
├── conversations.py              # 监测 ack/完成回话文案（本地 TEXT 同批 zh/en）
└── artifacts.py                  # 沿用白名单：video_annotated.mp4 / frames/ / report.*.md /
                                  #   run_log.json / player_package.json —— 零改动
web/app/views/analysis.js         # 区域绘制：帧上 canvas 多边形编辑 + 预设保存/复用（零构建）
web/app/views/chat.js             # 第四模式按钮"区域监测"（沿用 statistics 按钮模式）
specs/014-zone-intrusion/gt/zone_intrusion_gt_v1.json   # 首段 GT（纯标签，媒体不入 Git）
```

### 核心数据形态（内联 data-model 摘要，详见 data-model.md）

- **闯入事件**：`{event_id, zone, track_id, t_enter_s, t_exit_s, dwell_s, train_state: confirmed|suspected|"", max_conf, max_h_px, crop, context_frame, train_crop?}` —— 与原型 ledger.json 事件同构（已验证）。
- **区域判定**（包参数化）：底部中心点 `(x+w/2, y+h)` 在多边形内；迟滞 ≥`min_hits`（默认 2）；区间间隔 ≤`merge_gap_samples`（默认 2 采样）合并；时长 ≥`min_dwell_s`（默认 3.0s）成立。
- **列车区间**：`{start_s, end_s, peak_fg, peak_frame, state: confirmed|rejected|unreviewed, model_quote, calls}`；风险分级按 ±`risk_tolerance_s`（默认 1.0s）区间相交，遮挡断点不改判定。
- **产物**：`report.zh.md` / `report.en.md` / `report.md` + `run_log.json` + `video_annotated.mp4` + `frames/` —— 全部命中现有产物白名单与同步体系，播放源切换零改动。

### 集成不变量

- 平台产物白名单**不改**（`video_annotated.mp4` 已在列表，HUD 视频直接复用该名与 `annotated` 标志）。
- 大模型只消费免费信号挑出的区间峰值帧（与可疑事件证据帧）；事件数字的生成路径永不经过大模型。
- 视觉调用一律走 fast 模型路由（strong 为纯文本模型，收图 400——原型实测踩坑，写进 research）。
- 任务/产物/区域预设全部沿用租户+用户隔离键；越权与不存在同形 404。

## Delivery Phases

- **Delivery P0 — 包与确定性判定（US1 地基）**：schema 扩展（monitoring + ZoneSpec）+ zone_intrusion 包 + perception/zone.py + signals/train_presence.py 纯函数 + 确定性单测。
- **Delivery P1 — 监测任务端到端（US1）**：zone_pipeline + 平台分发 + 双语巡检记录 + 截图画廊验收 + 失败路径 + 区域预设 API。
- **Delivery P2 — 区域 HUD 标注视频（US2）**：render_zone_video 固化 + 播放源切换验收 + HUD/时间线一致性。
- **Delivery P3 — 聊天入口（US3）**：Recipe + 意图路由 + 区域引导 + 回链，宪法 IX 测试。
- **Delivery P4 — 列车裁决（US4）**：区间裁决 + 三态留痕 + 风险分级 + 降级路径（原型三段视频作为回归集）。
- **Delivery P5 — 评测门（US5）**：GT v1 + eval 命令 + 对比表门；基线入库。
