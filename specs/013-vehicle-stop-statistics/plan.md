# Implementation Plan: 交通流统计场景包（全视频逐车计数与停车统计）

**Branch**: `013-vehicle-stop-statistics` | **Date**: 2026-10-24 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/013-vehicle-stop-statistics/spec.md`

## Summary

把已离线原型验证的"全视频逐车计数与停车统计"产品化为**第四个场景包 `flow_stats`**：确定性小模型管线（全片采样 → 检测 + 车辆/行人双跟踪 → 停车判定 → 逐车台账 + 截图）→ 双语台账报告（复用报告画廊/frames 产物契约）→ 统计 AR HUD 标注视频（复用播放源切换）→ 011 聊天 Recipe 路由 → GT 评测门。不做事件定性，不碰 P0–P6 事故判定语义。全部默认参数来自 184s 道口片段实测（371 轨迹/132 停车，端到端约 4 分钟）。

## Technical Context

**Language/Version**: Python 3.11+（引擎与平台），前端零构建（原生 ES Module 多页）

**Primary Dependencies**: FastAPI、onnxruntime/cv2.dnn（现有 L1 检测资产）、ffmpeg、Pydantic（场景包 schema）、pytest

**Storage**: SQLite（任务，WAL）+ 本地/对象存储（视频、标注视频、帧、报告，按租户/用户隔离键）

**Testing**: pytest（unit/contract/integration）；确定性纯函数必须有同输入同输出单测（宪法质量门）

**Target Platform**: 本地/容器 CPU 推理（macOS 开发 + docker compose 部署）

**Project Type**: 单仓多组件（引擎 src/panoptes + 平台 src/panoptes/platform + 零构建 web）

**Performance Goals**: 184s 1080p 级端到端 ≤6 min（原型实测 ≈4 min：扫描 ≈200s + HUD 渲染/编码 ≈40s）；2fps 采样 + 3×3 切片检测

**Constraints**: 零 token 主线（大模型仅 P4 可选裁决，≤30 次调用/任务）；确定性可复算（同参数重跑台账逐行一致）；台账数字只来自确定性管线，大模型不生成计数

**Scale/Scope**: 单段 ≤30 分钟固定机位视频；单任务数百轨迹量级

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| 原则 | 判定 | 说明 |
|------|------|------|
| I 证据链优先 | PASS（口径变体） | 统计任务**不产事件定性**，故不产事件三元组；替代口径：台账每行 = 帧区间 + 截图证据 + 可复算统计（FR-004/005/006），HUD 数字为台账的确定性推导。报告无"我觉得"式结论，不做责任认定（产品红线天然满足） |
| II 免费信号先行 | PASS | 主线全部是零 token 本地计算（检测/跟踪/几何规则）；大模型只在 P4 有界介入，且不扫描全片 |
| III 通用模型优先 | 需论证（见 Complexity Tracking） | 逐帧数车由通用 VLM 承担在成本与计数一致性上均不可行；复用现有 L1 小模型资产（与 001/008 同构），VLM 仅做可疑轨迹对的有界裁决 |
| IV 双语完备 | PASS | 报告 zh/en、任务/意图文案双语；HUD 面板文案经 i18n 双语（zh 渲染需内置 CJK 字体，随仓库分发 OFL 许可字体） |
| V 诚实降级 | PASS | FR-007 已知局限章节、FR-008 失败路径（权重缺失→任务失败并说明，禁止空台账冒充"未检出"）、FR-013 裁决降级标注"未经复核" |
| VI 对照组与回归纪律 | PASS | flow_stats GT v1 + 三指标对比表门（FR-015/US5）；阈值/检测器/跟踪参数变更必须附对比表 |
| VII 场景包边界 | PARTIAL（见 Complexity Tracking） | 统计阈值/口径/词汇/GT 全部落包；但需平台小改：`ScenarioPack.analysis_mode` 枚举增加 `statistics` 值 + 编排分发分支——这是"新增能力档位"，不是领域逻辑写入骨架 |
| VIII 凭证与密钥纪律 | PASS | 无新增密钥；网关调用走既有封装 |
| IX 不以内部阶段/档位拒绝 | PASS | flow_stats Recipe + 能力声明；"数车/停车"意图被执行而非降级为抽样；更浅请求如实标注覆盖范围 |

## Complexity Tracking

> **Fill ONLY if Constitution Check has violations that must be justified**

| Violation | Why Needed | Simpler Alternative Rejected Because |
|-----------|------------|-------------------------------------|
| III：使用 L1 小模型确定性管线做全片统计，而非通用 VLM | 全片逐帧计数需 300+ 次视觉推理/任务：成本爆炸且帧间计数不一致（原型已实测确定性管线的可复算优势） | VLM 抽样估计违反 FR-002（非抽样口径）与 SC-005（可复算）；VLM 保留在 P4 做有界裁决，恰好各司其职 |
| VII：`analysis_mode` 增加 `statistics` 枚举值 + 编排分发分支 | 统计型任务在产物形态（台账而非事件）、失败语义、报告模板上与 collision/hazard 不同，需独立档位 | 把统计塞进 collision/hazard 会让事件管线携带非事件分支，违反"管线骨架不随领域重写"的精神；枚举扩展是最小平台改动，领域差异仍全在包内 |

## Target Architecture

### 模块落点（全部为真实仓库路径）

```text
src/panoptes/
├── scenario/
│   ├── schema.py                 # ScenarioPack.analysis_mode 增加 "statistics"；
│   │                             #   新增 StatisticsSpec（速度阈值/最短停车时长/碎段合并间隔/
│   │                             #   确认轨迹门槛/计数口径/双语词汇），全部带实测默认值
│   └── packs/
│       └── flow_stats.py         # 新包：交通流统计（沿用 traffic.py 的模块化包声明模式）
├── perception/
│   └── stats.py                  # 纯函数台账构建：检出点序列→停车段（阈值判定+碎段合并）→
│                                 #   台账行（编号/类别/出现区间/停车段/确认门槛）；无 IO，确定性单测
├── pipeline/
│   ├── stats_pipeline.py         # 统计编排：probe→采样扫描（切片检测+车辆/行人双跟踪）→
│   │                             #   台账→原始分辨率裁图→双语报告→run_dir 产物（frames/ + report.*.md
│   │                             #   + player_package.json 最小诚实包）
│   └── render_stats_video.py     # 统计 HUD 渲染（原型 v3 固化）：框插值/两态分色/行人框/
│                                 #   左下角统计面板；文案走 i18n，zh 用内置 CJK 字体（PIL）
├── agent/
│   ├── recipes.py                # builtin 注册 flow_stats Recipe：计划=口径声明+成本/耗时预期
│   └── planning.py               # 统计类意图（计数/停车/台账/多少辆车/stop count）→ flow_stats 路由
├── i18n/strings.py               # 统计报告/任务/HUD 双语字符串（同批 zh/en）
├── eval/
│   └── flow_stats.py             # gt_v1 评测：分车型计数误差 / 停车段 F1（±1s 对齐）/ 截图可归属率
├── cli.py                        # `panoptes eval flow-stats` 子命令
platform/（src/panoptes/platform/）
├── tasks.py                      # TaskRunner 分发 mode="statistics" → stats_pipeline（异步、进度、取消）
└── app.py                        # _task_payload 对 statistics 任务复用 pkg 分支（has.* 与清单集成）
web/app/views/analysis.js         # 播放源切换已落地（本轮），纳入本 spec 验收
specs/013-vehicle-stop-statistics/gt/flow_stats_gt_v1.json   # 首段 GT（纯标签，媒体不入 Git）
```

### 核心数据形态（内联 data-model）

- **台账行**：`{vehicle_id, class, first_seen_s, last_seen_s, duration_s, detections, avg_conf, stopped, stop_segments:[{start_s,end_s,duration_s}], total_stop_s, crop, stop_crop?, reviewed_by?, review_note?}` —— 与原型 ledger.json 同构（已验证）。
- **停车段判定**（包参数化）：相邻采样质心位移 ≤ `speed_ratio`（默认 0.10）× bbox 对角线/秒；间隔 < `merge_gap_s`（默认 2.0s）的碎段合并；时长 ≥ `min_stop_s`（默认 3.0s）成立；确认轨迹 ≥ `min_hits`（2）且 ≥ `min_dets`（3）。
- **报告产物**：`report.zh.md` / `report.en.md` / `report.md`（=请求语言版）+ `run_log.json`（参数/耗时/口径声明）+ `frames/` 截图 —— 全部命中现有产物白名单与同步体系。
- **GT v1**：`{video_sha256, vehicles:[{class, first_seen_s, last_seen_s, stop_segments:[...]}], notes}`，版本化，修订留痕。

### 集成不变量

- 平台产物白名单（`artifacts.ARTIFACTS` + `frames/` 前缀）**不改**；统计产物必须只用现有契约名。
- 大模型裁决只消费小模型挑出的可疑轨迹对证据帧；台账数字的生成路径永不经过大模型。
- 任务/产物/播放全部沿用租户+用户隔离键；离线导入路径（本轮原型所用）在能力上线后废弃。

## Delivery Phases

- **Delivery P0 — 包与确定性台账（US1 地基）**：schema 扩展 + flow_stats 包 + perception/stats.py 纯函数 + 确定性单测。
- **Delivery P1 — 统计任务端到端（US1）**：stats_pipeline + 平台分发 + 双语报告 + 截图画廊验收 + 失败路径。
- **Delivery P2 — 统计 HUD 标注视频（US2）**：render_stats_video 固化 + 播放源切换验收 + HUD/台账一致性。
- **Delivery P3 — 聊天入口（US3）**：Recipe + 意图路由 + 回链，宪法 IX 测试。
- **Delivery P4 — 有界裁决（US4）**：可疑对挑选 + 结构化裁决 + 留痕 + 降级。
- **Delivery P5 — 评测门（US5）**：GT v1 + eval 命令 + 对比表门；基线入库。
