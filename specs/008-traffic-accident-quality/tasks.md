---
description: "交通事故端到端识别质量提升的任务清单"
---

# Tasks: 交通事故端到端识别质量提升

**Input**: 设计文档来自 `/specs/008-traffic-accident-quality/`

**Prerequisites**: [plan.md](plan.md)（必需）· [spec.md](spec.md)（必需）· [research.md](research.md) · [data-model.md](data-model.md) · [contracts/](contracts/) · [quickstart.md](quickstart.md)

**Tests**: 包含测试。仓库宪法要求本地信号必须有确定性单测，schema 变更必须有契约测试，两个关键样本必须有回归测试；测试与实现同批完成。

**Organization**: 任务按用户故事分组；共享感知底座完成后，每个故事可独立实现、测试与演示。

## Format: `[ID] [P?] [Story] Description`

- **[P]**: 可并行（不同文件、不依赖未完成任务）
- **[Story]**: `[US1]`–`[US6]`；Setup、Foundational、Polish 阶段不带故事标签
- 每条任务都给出确切文件路径

## Path Conventions

单项目结构：`src/panoptes/`、`tests/`、`web/app/`、`eval/`、`var/models/`、`specs/008-traffic-accident-quality/`。

---

## Phase 1: Setup（共享基础设施）

**Purpose**: 增加可选感知运行时、配置/CLI/双语脚手架、模型清单模板与契约测试骨架。

- [x] T001 在 `pyproject.toml` 与 `README.md` 增加可选 `perception` extra（`onnxruntime>=1.18`；GPU 安装单独说明），并保证未安装模型时包仍可导入
- [x] T002 创建 `src/panoptes/perception/__init__.py` 包骨架；未安装 ONNX 模型时仍可导入
- [x] T003 [P] 添加 `var/models/manifest.yaml` 模板（model_id/version/task/path/sha256/license/source/input_size/class_map/status），并在 `.gitignore` 忽略 `var/models/*.onnx`
- [x] T004 [P] 在 `src/panoptes/config.py` 增加感知默认值：设备（auto/cpu/cuda）、采样 fps、检测输入尺寸、最大 track 数、top-K 候选、二遍回扫上限、ROI 裁决开关
- [x] T005 [P] 在 `src/panoptes/cli.py` 增加参数骨架：`--scene-route`、`--calibration`、`--perception`、`--model-manifest`、`--second-pass`、`--roi-adjudication`；解析并写入 `RunConfig`，暂不改变行为
- [x] T006 [P] 在 `src/panoptes/i18n/strings.py` 与 `web/app/i18n.js` 增加相机模式、场景类型、标定状态、测量有效性、无效原因、碰撞后证据的双语键
- [x] T007 [P] 在 `tests/contract/test_perception_contracts.py` 增加 `scene-profile.schema.json`、`perception-evidence.schema.json`、`model-manifest.schema.json`、`benchmark-manifest.schema.json` 的契约测试骨架

**Checkpoint**: 包可导入、CLI 帮助可见新参数、配置可加载、无模型权重也能跑 schema 测试。

---

## Phase 2: Foundational（阻塞性前置）

**Purpose**: 共享数据模型、schema、场景包参数、模型清单加载器与本地感知/测量核心。所有用户故事依赖本阶段。

**⚠️ CRITICAL**: 本阶段完成前，任何用户故事都不能开始集成。

### 数据模型与兼容

- [x] T008 在 `src/panoptes/models/scene.py` 实现 `SceneProfile`（route_id、camera_mode、scene_type、day_night、lens、width、height、calibration_status、confidence、degraded、source、notes）
- [x] T009 [P] 在 `src/panoptes/models/evidence.py` 增加 `MeasurementValidity`、`InvalidReason`、`PostImpactCue`，以及 `Measurement` 加法字段（`validity`、`invalid_reason`、`track_ids`、`metric_gap_min_m`、`metric_gap_end_m`、`ttc_min_s`、`pet_s`、`metric_valid`、`track_coverage`、`identity_distinct`、`post_impact_cue`）
- [x] T010 在 `src/panoptes/perception/types.py` 实现 `RoadUserTrack`、`RoadUserFrame`、`TrackQuality`、`CalibrationProfile`、`MeasurementEvidence`，并从 `src/panoptes/models/scene.py` 导入 `SceneProfile`
- [x] T011 在 `src/panoptes/models/event.py` 增加 `PerceptionSummary` 与 `Event.perception`，落实 v3 confirmed 规则（有效测量 + 冲击 + 碰撞后证据 + 证据三元组）
- [x] T012 在 `src/panoptes/models/player_package.py` 增加 `perception` 层与 `PackageBoxTrack.track_id/class/source/quality`，包版本升到 1.1
- [x] T013 更新 `specs/001-pipeline-engine/contracts/event.schema.json` 到 v3（包含 006 的 `event_type_id`/`primitive`，是 v2 的超集）、`player-package.schema.json` 到 1.1；读取器兼容 v1/v2 与 1.0
- [x] T014 在 `src/panoptes/scenario/schema.py` 增加 `SceneRouteSpec`、`PerceptionSpec`、`CalibrationSpec`，带校验与向后兼容默认值
- [x] T015 在 `src/panoptes/scenario/packs/traffic.py` 增加场景路由（固定路口/固定高速/车载/PTZ/夜间/鱼眼/通用）、11 类路用户、测量与二遍阈值

### 本地感知与测量

- [x] T016 在 `src/panoptes/perception/manifest.py` 实现模型清单加载、sha256 校验、许可白名单、缺失/哈希不符/加载失败状态，以及无密钥日志
- [x] T017 在 `src/panoptes/perception/scene.py` 实现确定性相机模式/场景路由分类器（中位光流、单应内点率、运动稳定性）并输出 `SceneProfile`
- [x] T018 在 `src/panoptes/perception/detector.py` 实现 D-FINE ONNX 路用户检测适配（letterbox、类别映射、NMS、tiling 钩子）与 YOLOX 兜底
- [x] T019 在 `src/panoptes/perception/mot.py` 实现 ByteTrack 风格跟踪：Kalman、两阶段关联、GMC、轨迹生命周期、全局 `TrackStore`、`previous_track_id` 与轻量重识别
- [x] T020 在 `src/panoptes/perception/geometry.py` 实现地平面单应、重投影校验、底边中心映射、速度/加速度/TTC/PET 与 scale-TTC
- [x] T021 在 `src/panoptes/signals/gap_scan.py` 扩展 mask-aware 扫描带、多行采样与退化标记（`no_content`/`low_contrast`/`band_empty`）
- [x] T022 在 `src/panoptes/perception/contact.py` 实现像素/掩码接触扫描：分别对每个 track 跑 GrabCut、身份可分、跟踪覆盖、尺度跳变与碰撞后证据
- [x] T023 在 `src/panoptes/perception/features.py` 实现逐 track-pair 时序特征（相对距离、TTC/PET、间隙、速度/加速度、航向、长宽比、跟踪质量）
- [x] T024 在 `src/panoptes/perception/decision.py` 实现确定性有效性与事件决策（invalid → collision → near-miss → normal），置信度由覆盖/身份/证据数计算
- [x] T025 在 `src/panoptes/perception/roi.py` 实现原生像素 ROI 裁片（单张宽 ≤640px；接触前/接触时/接触后）

### 基础测试

- [x] T026 [P] 在 `tests/unit/perception/test_manifest.py` 与 `tests/unit/perception/test_scene_router.py` 测试清单加载与场景路由
- [x] T027 [P] 在 `tests/unit/perception/test_tracker.py` 测试关联、丢失缓冲、重识别、`previous_track_id` 与场景切换重置
- [x] T028 [P] 在 `tests/unit/perception/test_geometry.py` 测试单应校验、米制换算、TTC/PET 与 scale-TTC
- [x] T029 [P] 在 `tests/unit/perception/test_contact.py` 测试间隙扫描、退化标记、身份可分、覆盖与碰撞后证据
- [x] T030 [P] 在 `tests/unit/perception/test_decision.py` 测试 invalid/collision/near-miss/normal、置信度公式与阈值从场景包读取
- [x] T031 [P] 在 `tests/unit/perception/test_detector.py` 测试类别映射、letterbox、NMS、tiling 合并与 YOLOX 兜底

**Checkpoint**: `pytest tests/unit/perception tests/contract -q` 全绿；不依赖网络与真实模型权重。

---

## Phase 3: User Story 1 - 不提示也能确认明显碰撞（Priority: P1）🎯 MVP

**Goal**: 把感知/测量核心接入 P0/P4/P5，使清晰的摩托车—MPV 碰撞在零提示下 confirmed，且测量有效、证据三元组齐全。

**Independent Test**: 运行 `panoptes analyze motorcycle_into_van.mp4 --concern "分析有没有交通事故" --perception on`；断言 `state=confirmed`、`type=collision`、接触时刻在 GT ±1s、测量有效、≥3 张证据帧、模型原话非空。

### Implementation for User Story 1

- [x] T032 [US1] 在 `src/panoptes/models/profile.py` 给 `AnalysisPlan` 增加 `scene_profile`，并在 `src/panoptes/pipeline/p0_profile.py` 调用场景路由；把路由/降级原因写入 plan
- [x] T033 [US1] 在 `src/panoptes/pipeline/p4_measure.py` 用感知链路替换种子/模板主路径：候选窗 960 解码、检测/跟踪、track 对、几何、接触、决策；模板链路保留为显式 fallback
- [x] T034 [US1] 新增 `src/panoptes/pipeline/perception_artifact.py` 写 `perception.json`（场景/标定/轨迹/测量），并在 `src/panoptes/pipeline/orchestrator.py` 调用
- [x] T035 [US1] 更新 `src/panoptes/pipeline/p5_annotate.py` 确认门：confirmed 必须有有效测量、冲击、碰撞后证据、身份可分与完整证据三元组
- [x] T036 [US1] 更新 `src/panoptes/pipeline/verdict.py` 与 `src/panoptes/pipeline/collision_evidence.py` 消费新的 `MeasurementEvidence` 字段，不改变既有文本证据规则
- [x] T037 [US1] 在 `tests/integration/test_perception_pipeline.py` 与 `tests/fixtures/perception/motorcycle_into_van/` 增加正样本集成测试；断言 confirmed、±1s、有效测量与证据三元组
- [x] T038 [US1] 在 `src/panoptes/pipeline/orchestrator.py` 与 `src/panoptes/models/report.py` 给 `run_log.json` 增加感知阶段/模型/设备/路由/有效性字段
- [x] T039 [US1] 在 `src/panoptes/pipeline/player_package.py` 输出 `perception` 层（轨迹/框/质量/有效性）
- [x] T040 [US1] 在 `specs/008-traffic-accident-quality/validation-positive.md` 记录正样本运行与证据核对

**Checkpoint**: US1 独立可用；正样本 confirmed，`perception.json` 显示两条不同轨迹。

---

## Phase 4: User Story 2 - 不再把超车/透视重叠误报为碰撞（Priority: P1）

**Goal**: 白车超车段不得出现 confirmed collision；无效测量必须写“无法判定”，不得写“未接触”。

**Independent Test**: 运行白车夹具；断言 confirmed collision 数为 0，且任何无效测量都有具体 `invalid_reason` 与报告局限。

### Implementation for User Story 2

- [x] T041 [US2] 在 `src/panoptes/perception/decision.py` 固化身份可分/跟踪覆盖/尺度跳变阈值与原因码；阈值从 `src/panoptes/scenario/packs/traffic.py` 读取
- [x] T042 [US2] 更新 `src/panoptes/pipeline/p5_annotate.py`：`validity=invalid` 只能产出 suspected/measurement-invalid，绝不能 confirmed
- [x] T043 [US2] 更新 `src/panoptes/pipeline/report_narrative.py` 与 `src/panoptes/i18n/strings.py`：无效原因显示“测量无效，无法判定”，不得显示“未接触/无事故”
- [x] T044 [US2] 在 `tests/integration/test_hard_negative_white_van.py` 与 `tests/fixtures/perception/white_van_overtake/` 增加白车硬负样本集成测试；断言 0 个 confirmed collision
- [x] T045 [US2] 在 `tests/unit/perception/test_decision.py` 增加合成身份切换、尺度跳变、低覆盖用例
- [x] T046 [US2] 在 `src/panoptes/pipeline/orchestrator.py` 与 `src/panoptes/eval/normalize.py` 增加 `confirmed_with_invalid_measurement` 计数；通过运行的该值必须为 0
- [x] T047 [US2] 在 `src/panoptes/i18n/strings.py` 与 `web/app/i18n.js` 增加无效原因双语标签，并在 `tests/unit/test_i18n.py` 断言无缺翻

**Checkpoint**: 白车样本 0 个 confirmed；无效测量在中英文报告中都写“无法判定”。

---

## Phase 5: User Story 3 - 小目标、电动车、倒地骑手能检出（Priority: P2）

**Goal**: 检出并跟踪行人、骑手、自行车、电动车、三轮车、摩托车与倒地人员；短遮挡后可恢复；夜间/低分辨率诚实降级。

**Independent Test**: 运行 30 段 VRU 夹具；统计 VRU 检测召回与倒地骑手进入测量比例，断言满足 SC-006 阈值。

### Implementation for User Story 3

- [x] T048 [US3] 在 `src/panoptes/perception/detector.py` 实现 11 类路用户映射与 COCO fallback；未知类别必须报告，不得静默丢弃
- [x] T049 [US3] 在 `src/panoptes/perception/detector.py` 与 `src/panoptes/perception/roi.py` 增加候选窗 tiling 与原生 ROI 高分辨率检测
- [x] T050 [US3] 在 `src/panoptes/perception/mot.py` 增加遮挡重识别与 `previous_track_id` 关联；测试短暂消失/重现
- [x] T051 [US3] 在 `src/panoptes/perception/contact.py` 增加倒地线索（bbox 长宽比塌缩、垂直运动、停止），并在 `src/panoptes/perception/pose.py` 增加可选 RTMPose ONNX 适配
- [x] T052 [US3] 在 `src/panoptes/perception/scene.py` 与 `src/panoptes/perception/decision.py` 增加夜间/低分辨率/雨雾降级；降低置信度，禁止输出“无事故”
- [x] T053 [US3] 在 `var/models/manifest.yaml` 与 `docs/perception-models.md` 增加路用户模型条目、微调来源与许可说明
- [x] T054 [US3] 在 `tests/integration/test_vru_perception.py` 与 `tests/fixtures/perception/vru/` 增加 VRU 集成夹具/测试
- [x] T055 [US3] 在 `specs/008-traffic-accident-quality/validation-vru.md` 记录 VRU 召回与倒地骑手进入测量比例

**Checkpoint**: VRU 类别可见、倒地骑手短遮挡后仍能进入测量、夜间/低分辨率运行有降级标注。

---

## Phase 6: User Story 4 - 长视频、多事件、场景多样不再互相干扰（Priority: P2）

**Goal**: 实现二遍回扫与多候选保留，长视频多事件不丢不并；场景切换不产生假碰撞。

**Independent Test**: 运行含 ≥2 起事件的长视频夹具；断言事件召回 ≥85%、输出两个独立事件、区间不合并、场景切换无假事件。

### Implementation for User Story 4

- [x] T056 [US4] 在 `src/panoptes/pipeline/p0_profile.py` 与 `src/panoptes/pipeline/p1_sweep.py` 实现 `two_pass`：围绕 L0 尖峰/候选做高 fps、高分辨率二遍回扫
- [x] T057 [US4] 在 `src/panoptes/pipeline/p1_sweep.py` 保留 top-N 不相交候选，明确合并规则，停止收窄到最强 L0 尖峰
- [x] T058 [US4] 在 `src/panoptes/perception/mot.py` 与 `src/panoptes/pipeline/p1_sweep.py` 增加场景切换检测与跟踪重置
- [x] T059 [US4] 在 `src/panoptes/pipeline/orchestrator.py` 与 `src/panoptes/models/budget.py` 记录 `second_pass_skipped` 与预算原因
- [x] T060 [US4] 在 `tests/integration/test_long_video_events.py` 增加长视频/多事件集成测试
- [x] T061 [US4] 在 `tests/unit/perception/test_scene_cuts.py` 增加场景切换不产生假事件的合成测试
- [x] T062 [US4] 在 `specs/008-traffic-accident-quality/validation-long-video.md` 记录长视频事件召回与事件分离

**Checkpoint**: 长视频输出两个独立事件；场景切换不产生 confirmed 碰撞。

---

## Phase 7: User Story 5 - 报告能解释“为什么确认、为什么疑似”（Priority: P2）

**Goal**: 增加 top-K ROI 裁决与报告字段（场景路由、标定、测量有效性、冲突、局限），让证据在中英文下都可复核。

**Independent Test**: 对 confirmed 与 invalid 两类事件生成报告；断言场景/标定/有效性/原因/关键帧/测量表/模型原话齐全，invalid 不被写成“未接触”。

### Implementation for User Story 5

- [x] T063 [US5] 在 `src/panoptes/prompts/versions/v_adjudicate.py` 与 `src/panoptes/prompts/registry.py` 增加 `v-adjudicate@1.0`：ROI 三连帧、测量表、结构化 JSON、冲突规则
- [x] T064 [US5] 在 `src/panoptes/pipeline/adjudicate.py` 实现 top-K 候选 ROI 裁决、载荷上限、结构化解析、超时/低置信度降级
- [x] T065 [US5] 在 `src/panoptes/pipeline/orchestrator.py` 与 `src/panoptes/pipeline/p5_annotate.py` 接入裁决结果（模型原话/类型/实体）
- [x] T066 [US5] 在 `src/panoptes/pipeline/p6_report.py` 与 `src/panoptes/pipeline/report_narrative.py` 增加场景/标定、测量有效性、冲突、局限子块
- [x] T067 [US5] 在 `web/app/views/report.js`、`web/app/views/analysis.js`、`web/app/player.js` 渲染场景/有效性徽章、无效原因、米制/像素间隙与 track ID
- [x] T068 [US5] 在 `src/panoptes/i18n/strings.py` 与 `web/app/i18n.js` 增加报告专用双语字符串与状态词
- [x] T069 [US5] 在 `tests/integration/test_report_perception_fields.py` 增加 confirmed 与 invalid 报告集成测试
- [x] T070 [US5] 在 `tests/unit/test_player_package.py` 扩展 `perception` 层、track ID 与旧包回退测试
- [x] T071 [US5] 运行双语报告审计，在 `specs/008-traffic-accident-quality/validation-report.md` 记录结果

**Checkpoint**: 中英文报告都能解释场景/标定/有效性；invalid 测量显式可见；旧事件无新字段也能渲染。

---

## Phase 8: User Story 6 - 质量可证明、变更可回归（Priority: P3）

**Goal**: 在 006 评测框架上建立分层评测集、GT v3 元数据、分场景指标、硬负样本门禁与一键对比。

**Independent Test**: 先跑 fixture 评测，再用 `--allow-cost` 跑真实评测；断言分场景表、白车门禁=0、摩托车 confirmed ±1s、`confirmed_with_invalid_measurement=0`。

### Implementation for User Story 6

- [x] T072 [US6] 创建 `eval/bench/traffic_quality_v1/manifest.yaml`：≥60 段、6 类场景/相机分层、硬负样本 ≥50%、对象存储 URI/hash
- [x] T073 [US6] 创建 `eval/seed/gt_v3.yaml` 并更新 `eval/seed/index.json`，增加 scene_type/camera_mode/visibility/hard_negative/parties/measurement_contact；`gt_v2` 保持只读
- [x] T074 [US6] 在 `src/panoptes/eval/metrics.py` 扩展分场景分组、测量有效率、ID switch 计数与 `confirmed_with_invalid_measurement`
- [x] T075 [US6] 在 `src/panoptes/eval/report.py` 扩展分场景表、硬负样本门禁与无效测量行
- [x] T076 [US6] 在 `src/panoptes/eval/bench.py` 与 `src/panoptes/cli.py` 增加 `panoptes eval bench`，复用 006 的 runner/指纹/基线
- [x] T077 [US6] 在 `src/panoptes/cli.py` 增加评测门禁退出码 9，并在 `tests/integration/test_benchmark_gate.py` 测试
- [x] T078 [US6] 在 `src/panoptes/eval/fingerprint.py` 加入感知模型 id/version/sha256/license 与场景路由参数
- [x] T079 [US6] 在 `tests/integration/test_benchmark_fixture.py` 增加零 token fixture 评测
- [ ] T080 [US6] 用 `--allow-cost` 跑真实基准回归，在 `specs/008-traffic-accident-quality/validation-benchmark.md` 记录对比表
  - **未执行（诚实登记）**：缺 60 段独立语料与 `--allow-cost` 费用授权；fixture 评测与门禁已通过，真实召回数值尚无结论。
- [x] T081 [US6] 在 `specs/006-eval-and-scenario-packs/data-model.md` 与 `eval/seed/README.md` 记录 gt_v3 兼容/迁移

**Checkpoint**: 评测产出分场景指标与门禁；白车=0 confirmed；摩托车=confirmed ±1s。

---

## Phase 9: Polish（横切收尾）

**Purpose**: 可观测性、降级、安全、性能、许可、文档与最终回归。

- [x] T082 [P] 在 `src/panoptes/cli.py` 与 `src/panoptes/perception/manifest.py` 给 `panoptes doctor` 增加感知状态（模型/许可/设备/标定）
- [x] T083 [P] 在 `src/panoptes/pipeline/orchestrator.py` 与 `src/panoptes/models/report.py` 给 `run_log.json` 增加感知路由/设备/模型/降级/二遍字段
- [x] T084 [P] 在 `tests/integration/test_perception_tenant_isolation.py` 增加感知产物、评测清单、模型配置的租户隔离测试
- [x] T085 [P] 在 `tests/unit/test_no_secrets.py` 增加日志、报告、运行产物、测试快照的密钥扫描测试
- [x] T086 [P] 在 `tests/integration/test_degradation_paths.py` 增加模型缺失、CPU-only、无效标定、预算耗尽的降级测试
- [x] T087 [P] 在 `tests/integration/test_perception_performance.py` 增加 60s 视频性能测试，记录 GPU/CPU 时延
- [x] T088 [P] 在 `scripts/audit_model_licenses.py` 与 `docs/perception-models.md` 增加许可审计脚本与策略
- [x] T089 [P] 在 `docs/perception-data-policy.md` 记录训练数据授权、脱敏与租户隔离
- [x] T090 更新 `README.md`、`docs/architecture.md`、`AGENTS.md` 的真实状态，不夸大未验证指标
- [x] T091 跑完 quickstart 所有场景，把实际命令/结果写回 `specs/008-traffic-accident-quality/quickstart.md`
- [x] T092 全量回归：`pytest tests/unit tests/integration tests/contract -q`、`ruff check src tests`、`python web/tools/smoke.py`；记录结果
  - 实际结果（2026-10-21）：`ruff check src tests` 全绿；`pytest tests/unit tests/contract -q` 全绿；`pytest tests/integration -q` 全绿（部分 S3/PG 用例按环境 skip）；`python web/tools/smoke.py` 15 页全通过、零控制台报错。

---

## Phase 10: 回归硬化（2026-10-21 jilin 回归补录）

**Purpose**: 把已经落地的防复发机制补成可追踪任务与验收，避免后续重构只看到代码、看不到约束。T093–T098、T100 已在 2026-10-21 实现并通过回归；T099 依赖 T080 的真实分层语料。

- [x] T093 [US5] 在 `src/panoptes/models/evidence.py`、`src/panoptes/pipeline/p4_measure.py`、`src/panoptes/scenario/taxonomy.py` 增加测量轨迹对类别/运动状态（`pair_labels`、`track_motion`），当事方以轨迹对为准、旁观实体过滤、未知写“待定”；`tests/unit/test_taxonomy.py` 覆盖车—车+旁观行人、车—行人、未知类别；`tests/unit/test_p4_pair_context.py` 覆盖 p4 落盘
- [x] T094 [US4] 在 `src/panoptes/pipeline/p1_sweep.py`、`src/panoptes/pipeline/orchestrator.py` 增加强 L0 突变覆盖不变量与自动补窗；`run_log.l0.spike_audit` 记录修复前后覆盖率；`tests/unit/test_candidates.py` 覆盖未覆盖补窗与已覆盖不重复，`tests/integration/test_pipeline_e2e.py` 断言 run_log 审计存在且修复后覆盖率为 1.0
- [x] T095 [US4] 在 `src/panoptes/pipeline/p1_sweep.py` 限制模型窗上下文扩展：只认模型窗外、前后一个窗以内的强突变；远处突变不得污染 `motion_strength`；补前向/后向扩展与桥接回归测试
- [x] T096 [US1] 在 `src/panoptes/perception/mot.py`、`src/panoptes/perception/engine.py` 将检测工作帧框换算为源视频像素，并处理跨候选重识别点排序/去重；`tests/unit/perception/test_tracker.py` 增加源像素 golden test；`tests/unit/test_player_package.py` 断言播放器包 `space=source`
- [x] T097 [US1] 在 `src/panoptes/perception/contact.py`、`src/panoptes/pipeline/p5_annotate.py`、`src/panoptes/pipeline/orchestrator.py` 使 `t_contact_est` 优先取框间隙首次归零，证据帧取起点/接触/终点；`tests/unit/perception/test_contact.py` 覆盖框间隙接触时刻与单帧掩码归零
- [x] T098 [US2] 在 `src/panoptes/perception/features.py` 对“接触发生在共同可见窗末尾、随后目标消失”的配对降权；`tests/unit/perception/test_pair_ranking.py` 覆盖驶过擦框 vs 真正被撞
- [ ] T099 [US6] 把 jilin（旁观行人/行驶撞停放）、摩托车—MPV、白车硬负样本加入 T080 分层基准矩阵，输出分场景对比表；未执行（缺 60 段独立语料与 `--allow-cost` 授权）
- [x] T101 [US1] 新增 `src/panoptes/perception/single_party.py`：单条车辆轨迹的中位速度/航向突变/横向位移/框姿态检测，写 `impact_kind=barrier|rollover`；在 `p4_measure` 的 pair 测量缺失/无效时兜底；`tests/unit/perception/test_single_party.py` 覆盖撞固定物、翻车、直线/停放车负样本
- [x] T102 [US1] 在 `contact.py`/`decision.py` 增加 `sustained_contact` 与追尾几何门禁：只有同车道前后车（横向重叠≥0.40、纵向中心错开≥0.30 倍较大框高）的持续贴零才计入 confirmed；并排挤压/正常超车不得 confirmed；`test_single_party.py` 覆盖两种 impact_kind
- [x] T103 [US1] 在 `engine.py` 修复接触时刻回填：`impact_detected=true` 且 `contact.impact_time_s` 存在时，即使决策初始无 `t_contact_est` 也写入；证据帧/HUD 因此落在撞击时刻
- [x] T104 [US1] 在 `p5_annotate.py` 修复 libx264 奇数高度失败（输出裁到偶数、x/y 分别换算），编码失败删除 0 字节输出；`tests/integration/test_p5_render.py` 用 320×241 源视频回归
- [x] T105 [US1] 重做 AR HUD：单一左下角面板、宽度≤46%、实体描述单行省略；`web/app/player.js`/`app.css` 落地，smoke 与实机截图验证
- [x] T106 [P] 把 2026-10-22 的 P5/单方/追尾/HUD 根因与验证写入 `validation-positive.md`，并同步 `spec.md` FR-048~052、SC-016~018、`data-model.md`
- [x] T100 [P] 把本轮根因/修复/验证写入 `validation-positive.md` §5，并同步到 `spec.md`（FR-041~047、SC-014/015）、`plan.md`、`data-model.md`、`tasks.md`
  - 实际结果（2026-10-21）：`ruff check src tests` 全绿；`pytest tests/unit tests/contract -q` 全绿；`pytest tests/integration -q` 全绿；`python web/tools/smoke.py` 15 页零控制台报错。

---

## Requirements Coverage

| 需求组 | 覆盖任务 |
|---|---|
| FR-001~004（场景路由/记录/降级） | T014、T015、T017、T032、T038、T066、T086 |
| FR-005~009（路用户/跟踪/质量） | T010、T018、T019、T048~T050、T054 |
| FR-010~016（几何/接触/有效性） | T020~T024、T041~T043、T046 |
| FR-017~022（时序/二遍/多候选/证据/状态） | T022~T024、T035、T056~T059、T066 |
| FR-023~027（VLM 裁决） | T063~T065 |
| FR-028~031（报告/双语/版本） | T034、T066~T068、T078 |
| FR-032~037（分层评测/回归） | T072~T080 |
| FR-038~040（租户/凭证/降级） | T084~T086 |
| FR-048~052（单方事故/追尾边界/接触时刻/P5/HUD） | T101~T106 |
| FR-041~047（结论证据来源/候选覆盖/坐标/接触时刻/配对） | T093~T100 |
| NFR-001~003 | T084~T086 |
| US1 独立验收 | T037、T040、T096、T097 |
| US2 独立验收 | T044、T045、T098 |
| US3 独立验收 | T054、T055 |
| US4 独立验收 | T060、T061、T094、T095 |
| US5 独立验收 | T069、T071、T093 |
| US6 独立验收 | T079、T080、T099 |

---

## Dependencies & Execution Order

### Phase Dependencies

- **Setup（Phase 1）**：无依赖；T001/T002 立即开始；T003–T007 可在 T002 后并行。
- **Foundational（Phase 2）**：依赖 Setup；**阻塞所有用户故事**。
- **User Stories（Phase 3–8）**：都依赖 Foundational。US1 是集成主轴；US2/US5 依赖 US1 的 P4/P5 路径；US3 可在 T018–T025 后开始；US4 依赖 US1 的 P4 路径；US6 依赖前面故事与 006 评测框架（Phase B/C）。
- **Polish（Phase 9）**：依赖所有目标故事；T082–T089 可并行。
- **回归硬化（Phase 10）**：依赖 Phase 1/2 的实现；T093–T098、T100 已补录完成；T099 阻塞于 T080 的 60 段独立语料与 `--allow-cost` 授权。

### Within Foundational

1. T008 → T009/T010 → T011 → T012/T013。
2. T014 → T015；T016 → T018；T010 → T019/T020/T025。
3. T020 → T021 → T022；T019 → T023；T020/T022/T023 → T024。
4. T026–T031 在对应模块完成后执行。

### Within Each User Story

- US1：T032 → T033 → T034/T035/T038/T039 → T036 → T037 → T040。
- US2：T041 → T042/T043 → T044/T045/T046 → T047。
- US3：T048 → T049/T050/T051 → T052 → T053 → T054 → T055。
- US4：T056 → T057/T058/T059 → T060/T061 → T062。
- US5：T063 → T064 → T065 → T066 → T067/T068 → T069/T070 → T071。
- US6：T072 → T073 → T074 → T075 → T076 → T077/T078/T079 → T080 → T081。

### User Story Dependencies

- **US1（P1）**：只依赖 Foundational；**MVP**。
- **US2（P1）**：依赖 US1 的 T033/T035（P4/P5 集成）；不依赖 US3–US6。
- **US3（P2）**：依赖 Foundational T018–T025；除端到端夹具外不依赖 US1 集成。
- **US4（P2）**：依赖 US1 的 T032/T033（P0/P4）；不依赖 US3/US5/US6。
- **US5（P2）**：依赖 US1 的 T033/T035 与 US2 的有效性措辞；不依赖 US3/US4。
- **US6（P3）**：依赖 US1/US2 的关键门禁、US3/US4 的分层样本，以及 006 评测框架。

### Parallel Opportunities

- Setup：T003–T007 可并行。
- Foundational：T008 后 T009/T010 可并行；T014/T016 可并行；T010 后 T019/T020/T025 可并行；T026–T031 在模块完成后并行。
- US3 与 US4 可在 Foundational 完成后并行。
- US5 可在 US1/US2 集成稳定后与 US3/US4 并行。
- US6 的清单/GT 工作可与 US3/US4 并行，但最终门禁必须等所有故事完成。

---

## Parallel Example: Foundational Core

```bash
# T008/T009/T010 完成后：
Task: "T014 在 scenario/schema.py 增加 SceneRouteSpec/PerceptionSpec/CalibrationSpec"
Task: "T016 在 perception/manifest.py 实现模型清单加载"
Task: "T019 在 perception/mot.py 实现 ByteTrack 风格跟踪"
Task: "T020 在 perception/geometry.py 实现几何测量"
Task: "T025 在 perception/roi.py 实现 ROI 裁片"
```

## Parallel Example: User Story 3 and 4

```bash
# Foundational 完成后：
Task: "T048–T055 US3 VRU 检测/重识别/倒地/夜间夹具"
Task: "T056–T062 US4 二遍回扫/多候选/场景切换"
```

---

## Implementation Strategy

### MVP First（仅 User Story 1）

1. 完成 Phase 1 Setup。
2. 完成 Phase 2 Foundational——这是最大的一块，阻塞所有故事。
3. 完成 Phase 3 US1。
4. **STOP and VALIDATE**：摩托车样本 confirmed、测量有效、证据三元组齐全。
5. 此时还不能宣称“整体质量提升”；US2/US6 的门禁尚未建立。

### Incremental Delivery

1. Setup + Foundational → 感知核心可用合成夹具测试。
2. US1 → 正样本 confirmed（MVP）。
3. US2 → 白车误报消除。
4. US3 → 电动车/行人/倒地骑手覆盖。
5. US4 → 长视频/多事件。
6. US5 → 报告可解释与双语证据。
7. US6 → 分层评测与回归门禁。
8. Polish → 安全/许可/性能/文档。

### Parallel Team Strategy

- Foundational 可由两人拆分：一人数据模型/schema/场景包，一人检测/跟踪/几何/接触；在 T024 汇合。
- Foundational 完成后：A 负责 US1/US2 集成；B 负责 US3；C 负责 US4；D 负责 US5/US6。
- US6 必须等 US1/US2 稳定后再把指标当结论；否则只是“会跑表”，不是“可回归”。

---

## Notes

- `[P]` 表示不同文件且不依赖未完成任务；编辑同一文件的任务不要并行。
- 感知核心零 token，必须先于任何 VLM 调用（Principle II）。
- 不要为了召回降低 0.5 确认门槛；先修测量有效性与跟踪。
- 不要用框间距当接触；不要把框重叠产生的 `gap_min=0` 当接触。
- 不要让 VLM 裁决覆盖测量；测量优先，冲突并列展示。
- 不提交模型权重、凭证、评测视频或客户数据。
- confirmed 事件必须有帧 + 测量 + 模型原话；无效测量必须在报告中可见。
- Phase 2 模型许可：只用 Apache-2.0/MIT；YOLO11/26 AGPL 与 CC-BY-NC 权重不进入生产。
