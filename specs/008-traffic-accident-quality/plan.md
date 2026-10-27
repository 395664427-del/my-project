# Implementation Plan: 交通事故端到端识别质量提升

**Branch**: `008-traffic-accident-quality` | **Date**: 2026-10-20 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/008-traffic-accident-quality/spec.md`

## Summary

把交通事故识别从"单模型看画面 + 模板匹配跟踪 + 框间距"升级为**六层级联**：

1. **场景路由（P0）**：判定固定/车载/PTZ/无人机/手持、昼夜、镜头与标定状态，选择检测分辨率、跟踪策略、几何方法与阈值；
2. **路用户感知（P4 前置）**：检测并跟踪行人、骑手、自行车、电动车、三轮车、机动车、倒地人员，维护全局 track ID；
3. **几何测量（P4）**：固定机位地平面单应、车载尺度-TTC；输出真实距离/速度/TTC/PET，无法标定时明确"无度量"；
4. **接触验证（P4）**：像素/掩码边界扫描 + 身份可分性 + 跟踪覆盖 + 碰撞后运动学/姿态证据，取代框间距；
5. **时序判据（P4/P5）**：把相对距离、TTC/PET、间隙、加速度、航向、姿态与跟踪质量合成事件判定，区分 confirmed / suspected / near-miss / measurement-invalid；
6. **多模态大模型裁决（P5）**：只对 top-K 候选、用从原生像素裁出的 ROI 三连帧（单张宽 ≤640px）+ 测量表做语义裁决与类型判定，不替代像素测量。

核心不变量：**confirmed collision 必须同时满足"身份可分、跟踪充分、间隙归零、至少一个碰撞后证据、证据三元组齐全"**。白车超车段是硬负样本，摩托车—MPV 碰撞是关键正样本；两者同时进入回归门禁。

技术选型的三个边界：

- **不引入 PyTorch/Ultralytics 运行时**：检测用 D-FINE-S（Apache 2.0）ONNX，跟踪用 ByteTrack/BoT-SORT 算法思想的本地实现，分割用 GrabCut + 像素扫描，姿态用 RTMPose ONNX（可选）；`onnxruntime` 为可选依赖，缺失时回退现有 YOLOX/模板链路并如实降级。
- **不重写 P0–P6 骨架**：新能力以 `perception/` 包 + 场景包参数 + 管线内注入点接入；场景差异（相机模式、类别表、阈值、标定）全部落在 `scenario/packs/traffic.py`。
- **不让大模型做测量**：VLM 只做语义裁决与叙述；测量值与接触判据来自本地几何/像素计算，冲突时以测量为准并并列展示。

## Technical Context

**Language/Version**: Python 3.11+（本机 3.13 可用）；前端维持零构建 ES-module。

**Primary Dependencies**:
- 现有：`opencv-python`、`numpy`、`Pillow`、`pydantic`、`PyYAML`、`jsonschema`、`requests`、`fastapi`；
- 新增可选 extra `perception`：`onnxruntime>=1.18`（CPU）；GPU 部署用 `onnxruntime-gpu`（部署侧选择，不写死 CUDA 版本）；
- **不新增** `torch`、`torchvision`、`ultralytics`、`boxmot`；跟踪器/几何/接触逻辑用 NumPy + OpenCV 实现；
- 模型权重是运行时资产，不进仓库；清单与许可进 `var/models/manifest.yaml`（权重文件 gitignore）。

**Storage**: 文件系统为主——模型清单、标定档案、分层评测清单、运行产物；视频/标注视频/证据帧沿用 003 的对象存储与本地 `runs/` 布局。评测产物沿用 006 的 `eval/runs/`、`eval/baselines/`。

**Testing**: `pytest`。场景路由、跟踪、几何、接触扫描、有效性门、决策规则必须确定性单测（同一输入同一输出）；VLM 裁决用录制回放 fixture，默认零 token；真实基准回归由显式 `--allow-cost` 开启，不进入默认 CI。

**Target Platform**: Linux 服务器（GPU 可选，CPU 可降级）；macOS 开发机；与现有引擎相同的 ffmpeg/ffprobe 环境。

**Project Type**: Single project（`src/panoptes/` + `tests/`），沿用现有 CLI/FastAPI/零构建前端。

**Performance Goals**:
- 60s 视频端到端 ≤10 min（默认并发），p95 ≤15 min；
- 感知阶段（检测+跟踪+几何+接触）GPU ≤2 min/60s，CPU-only ≤5 min/60s；
- 检测采样 10–15 fps，接触掩码只对 top-3 候选对执行，VLM 只对 top-3–5 候选执行；
- token 成本不超过当前基线 1.2 倍，始终受既有预算断路器约束。

**Constraints**:
- 单次 VLM 调用仍 ≤45 帧、≤640px；ROI 裁决用少量从原生像素裁出的裁片（单张宽 ≤640px），不放大整帧载荷；
- 免费/本地感知先于任何模型调用；P3 与 P4 仍并行；
- 模型缺失、GPU 不可用、标定失败、预算超限必须如实降级并写入报告；
- 新增查询与产物遵守 `tenant_id + user_id` / `tenant_id` 隔离；凭证只运行时入内存；
- 事件 JSON/报告遵守证据三元组与双语完备；不做责任认定。

**Scale/Scope**:
- 首发支持固定机位（路口/高速）与车载；PTZ/无人机/手持/鱼眼以"可用但降级"支持；
- 分层评测集 ≥60 段、6 类场景/相机组合、硬负样本 ≥50%；
- 路用户类别 11 类（person/rider/bicycle/e-bike/tricycle/motorcycle/car/van/truck/bus/fallen_person）；
- 目标视频时长 30s–15min；>60s 启用二遍回扫。

**Unresolved clarifications**: 无。D1–D14（[research.md](research.md)）已解决技术选型、几何方法、接触判据、评测口径、许可与降级路径；产品范围假设见 spec 的 Assumptions。

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

| 原则 | 本 plan 如何满足 | 门禁证据 |
|------|------------------|---------|
| **I. 证据链优先** (NON-NEGOTIABLE) | confirmed 事件必须有帧区间 + 测量值 + 模型原话；新增 `measurement.validity`，无效测量不得 confirmed；报告并列展示测量与模型冲突 | FR-011~016、FR-021、FR-028~029；SC-007、SC-010；`contracts/event-v3.md` |
| **II. 免费信号先行** | 场景路由、检测、跟踪、几何、接触扫描全部本地零 token，先于 VLM；P4 与 P3 并行；本地感知失败才降级到模板链路 | FR-001~016；`perception/` 无 VLM 调用；P4 线程模型不变 |
| **III. 通用模型优先** | **受控违反**：引入路用户检测/跟踪/几何等专用感知模型。理由与更简方案否决见 Complexity Tracking；VLM 仍只做语义裁决，不替代测量 | Complexity Tracking；FR-023~026 |
| **IV. 双语完备** (NON-NEGOTIABLE) | 新增场景类型、相机模式、有效性原因、事件状态全部同批补 zh/en；报告按请求语言输出 | FR-022、FR-030；`i18n/strings.py`、`web/app/i18n.js` |
| **V. 诚实降级** | 模型缺失/GPU 不可用/标定失败/预算超限四类路径均有显式状态与报告原因；measurement-invalid 不得写成"未接触/未检出" | FR-003、FR-015~016、FR-027、FR-040；NFR-003 |
| **VI. 对照组与回归纪律** | 白车超车硬负样本 confirmed=0；摩托车—MPV 必须 confirmed；分层评测分场景出指标；变更一键对比 | FR-032~037；SC-001~008、SC-012 |
| **VII. 场景包边界** | 相机模式、场景类型、类别表、检测输入、标定方式、阈值、第二遍参数全部在 `scenario/packs/traffic.py`；P0–P6 不出现交通专用词汇/阈值 | FR-001~004；`scenario/schema.py` 新增 `SceneRouteSpec`/`PerceptionSpec` |
| **VIII. 凭证与密钥纪律** | 模型权重不是密钥；VLM 仍走运行时网关；报告/评测只记录模型名、版本、哈希、许可，不记录 key/base_url 凭证 | FR-039；NFR-002；`model-manifest` 白名单字段 |

**结论：I、II、IV–VIII 满足；III 为受控违反，已登记 Complexity Tracking。** 该违反是 spec 008 的核心：通用 VLM 在 640px/45 帧下无法分辨远场骑手，也无法给出像素级接触/真实距离；不引入专用感知与几何，FR-010~016 无法实现。

**Post-design re-check（Phase 1 后）**：新增字段全部为加法；旧事件/旧场景包/旧前端仍可读；`perception/` 不写领域词；VLM 输入仍受载荷封顶；无新增凭证路径。唯一非纯加法是 `MeasurementVerdict.invalid`：仓库内消费者必须在 Phase 2 同批更新；外部旧消费者按未知枚举降级为 suspected 并提示，不得映射为 `normal`。结论不变。

## Project Structure

### Documentation (this feature)

```text
specs/008-traffic-accident-quality/
├── plan.md              # 本文件
├── research.md          # 阶段 0：场景/检测/跟踪/几何/接触/时序/VLM/评测/许可决策
├── data-model.md        # 阶段 1：场景、轨迹、标定、测量有效性、模型清单、评测用例
├── quickstart.md        # 阶段 1：正样本、硬负样本、降级、基准回归的可执行验收
├── contracts/
│   ├── cli.md                    # 新增 CLI 参数与 eval bench 子命令
│   ├── event-v3.md               # 事件 JSON v3 加法字段与 v1/v2 兼容
│   ├── scene-profile.schema.json # 场景路由产物
│   ├── perception-evidence.schema.json # 轨迹/标定/测量有效性
│   ├── model-manifest.schema.json      # 模型清单（哈希/许可/类别表）
│   ├── benchmark-manifest.schema.json  # 分层评测清单
│   └── report-fields.md          # 报告新增章节与双语字段
└── tasks.md             # 阶段 2（$speckit-tasks 产出）
```

### Source Code (repository root)

```text
src/panoptes/
├── perception/                 # 新增：碰撞感知与测量（不依赖 VLM）
│   ├── __init__.py
│   ├── types.py                # RoadUserTrack/TrackQuality/CalibrationProfile/MeasurementEvidence（SceneProfile 在 models/scene.py）
│   ├── manifest.py             # 模型清单加载、hash 校验、许可白名单、缺失降级
│   ├── scene.py                # 相机模式/场景类型/昼夜/路由选择
│   ├── detector.py             # D-FINE ONNX + tiling + 类别映射；YOLOX 适配兜底
│   ├── mot.py                  # ByteTrack 风格两阶段关联 + Kalman + GMC + 轻量重识别
│   ├── geometry.py             # 地平面单应、尺度-TTC、MetricTrack
│   ├── contact.py              # 掩码/像素边界扫描、身份可分性门、碰撞后证据
│   ├── features.py             # 逐 track-pair 时序特征
│   ├── decision.py             # 有效性判定 + 事件决策规则（确定性）
│   └── roi.py                  # 原生分辨率 ROI 三连帧（VLM 裁决输入）
├── pipeline/
│   ├── p0_profile.py           # + 场景路由，写入 AnalysisPlan.scene_profile
│   ├── p1_sweep.py             # + two_pass 二遍回扫、多候选保留、不强行收窄
│   ├── p4_measure.py           # + 全局跟踪/几何/接触/有效性；模板链路保留为 fallback
│   ├── p5_annotate.py          # + 有效性门；无效测量只能 suspected
│   ├── p6_report.py            # + 场景/标定/测量有效性/冲突章节
│   └── adjudicate.py           # 新增：top-K VLM ROI 裁决与结构化解析
├── prompts/versions/
│   └── v-adjudicate.py         # 新增：ROI 三连帧 + 测量表 + 结构化输出
├── signals/gap_scan.py         # + mask-aware 扫描；框间距仅粗估
├── scenario/
│   ├── schema.py               # + SceneRouteSpec / PerceptionSpec / CalibrationSpec
│   └── packs/traffic.py        # + 场景路由、11 类路用户、阈值、标定、第二遍参数
├── models/
│   ├── scene.py                # 新增：SceneProfile pydantic 模型
│   ├── evidence.py             # + MeasurementValidity / PerceptionEvidence；Measurement 加法字段
│   ├── event.py                # + scene/perception 引用；confirmed 需要有效测量
│   └── player_package.py       # + perception 层、track_id/class/quality
├── config.py                   # + perception 采样/设备/预算默认值（可被场景包覆盖）
└── cli.py                      # + --scene-route/--calibration/--perception；eval bench
web/app/
├── views/report.js             # + 场景/标定/有效性/原因展示
├── views/analysis.js           # + 场景徽章、测量有效性徽章
├── player.js                   # + 检测/跟踪框与 track_id（替代 T1/T2 模板框）
└── i18n.js                     # + 新增双语状态词
tests/
├── unit/perception/
│   ├── test_scene_router.py
│   ├── test_manifest.py
│   ├── test_tracker.py
│   ├── test_geometry.py
│   ├── test_contact.py
│   └── test_decision.py
├── integration/
│   ├── test_perception_pipeline.py
│   ├── test_hard_negative_white_van.py
│   └── test_degradation_paths.py
└── fixtures/perception/        # 标定、轨迹、VLM 录制回放
eval/
├── bench/traffic_quality_v1/
│   └── manifest.yaml           # 60–120 段分层清单（视频在对象存储，不进 git）
├── seed/gt_v3.yaml             # 新增场景/相机/可见度/硬负样本元数据
└── runs/                       # 评测产物（gitignore）
var/models/
├── manifest.yaml               # 模型 id/版本/hash/许可/输入/类别表（进 git）
└── road_user_dfine_s.onnx      # 权重（运行时资产，gitignore）
```

**Structure Decision**: 单项目结构。`perception/` 是新增的独立本地感知层，原因：

- 它与 `smallmodel/`（抛洒物/逆行的 hazard 链路）语义不同：碰撞需要轨迹、几何、接触、有效性，不能复用 hazard 的候选规则；
- 它必须能被确定性单测，且结构上不依赖 LLM/VLM；
- 它把"交通领域参数"挡在 `scenario/packs/` 之外，保持 P0–P6 骨架通用（宪法 VII）。

**不采用的替代结构**：

- 在 `p4_measure.py` 内继续堆模板匹配/框间距逻辑：已被真实案例证明会身份切换和漏跟，且无法单测；
- 新建独立服务/微服务：与现有 CLI/子进程/平台任务模型重复，收益低；
- 直接引入 BoxMOT/Ultralytics：带来 torch/AGPL 与重依赖，违反部署简洁性。

## Cross-Spec Changes (additive, compatibility-preserving)

| 变更 | 位置 | 为什么必须做 | 兼容策略 |
|------|------|--------------|----------|
| 事件新增 `scene` / `perception` 引用；`measurement` 增加 `validity`/`invalid_reason`/`track_ids`/`metric_gap_m`/`ttc_min_s`/`post_impact_cue` | `models/event.py`、`models/evidence.py`、001/006 事件契约 | 报告需要场景、标定、测量有效性；confirmed 需要有效性门 | 全部可选；旧 v1/v2 事件可读；`event.schema.json` 升 v3，`schema_version` 兼容 1.x/2.x |
| `MeasurementVerdict` 增加 `invalid` | `models/evidence.py`、事件 schema | 测量无效不能伪装成 `normal`；必须进入"已知局限" | 旧值不变；旧事件不含 `invalid`；消费者按未知枚举降级为 suspected 并提示 |
| `player_package` 增加 `perception` 层与 `track_id`/`class`/`quality` | `models/player_package.py`、001 观影包契约 | AR HUD 要画检测/跟踪框，且要能解释框来自谁 | 新层可选；旧包无该层时界面显示"待执行"；包版本 1.0 → 1.1 |
| 场景包新增 `scene_routes` / `perception` / `calibration` | `scenario/schema.py`、`scenario/packs/traffic.py` | 场景差异必须落包，不能写死 P0–P6（宪法 VII） | 旧包无这些字段时用默认值；旧字段语义不变 |
| CLI 新增 `--scene-route` / `--calibration` / `--perception` / `eval bench` | `cli.py`、006 评测 CLI | 允许人工覆盖路由、注入标定、关闭感知做对照 | 默认 `auto`，行为与旧版一致（无模型时自动回退） |
| 评测新增 `traffic_quality_v1` 清单与 `gt_v3` 元数据 | `eval/bench/`、`eval/seed/` | 分场景指标与硬负样本回归需要场景/相机/可见度标签 | 006 的 gt_v2 仍只读；gt_v3 为加法版本；006 harness 兼容无新字段的旧 GT |
| 报告新增场景/标定/有效性章节 | `pipeline/p6_report.py`、`web/app/views/report.js` | 用户要能看懂"为什么确认/为什么无效" | 旧事件无新字段时章节省略或写"未提供"，不编造 |

## Phases

### Phase 0 — 契约与地基（阻塞）

- 新增 `models/scene.py`、`perception/types.py`、`perception/manifest.py`；定义 `SceneProfile`、`RoadUserTrack`、`TrackQuality`、`CalibrationProfile`、`MeasurementEvidence`、`MeasurementValidity`。
- 事件/测量模型加法字段；事件 schema v3；观影包 1.1；场景包 schema 新增路由/感知/标定；更新契约文档。
- 模型清单 `var/models/manifest.yaml`：D-FINE-S 路用户、RTMPose（可选）的 id/版本/hash/许可/输入/类别表；缺失/哈希不符的降级路径。
- 场景包交通包新增 4–6 条路由、11 类路用户、阈值与第二遍参数。
- 回归：现有事件/场景包/前端旧产物仍通过测试；旧事件可读并渲染。

**Checkpoint**：`pytest tests/unit tests/contract` 全绿；旧 `gt_v2` 运行产物可加载；schema 可校验旧/新两版。

### Phase 1 — 感知与测量核心（可独立验收）

- `scene.py`：相机运动（中位光流 + 单应内点）、固定/车载/PTZ 判定、昼夜/分辨率降级；场景类型由 `--scene-route` 或包默认，未知时走通用路由并标降级。
- `detector.py`：D-FINE-S ONNX 960 推理、letterbox、类别映射、NMS、tiling（远场小目标）；YOLOX 适配兜底。
- `mot.py`：Kalman + 两阶段关联（高分/低分）+ GMC + 丢失缓冲 + 轻量重识别；全局 track ID；场景切换重置。
- `geometry.py`：地平面单应（4+ 控制点）、重投影误差校验、底边中心映射、速度/加速度/TTC/PET；车载尺度-TTC；无标定返回 `metric_valid=false`。
- `contact.py`：`scan_gap` mask-aware、多行采样、退化标记；身份可分性（框/掩码 IoU、尺度跳变）、跟踪覆盖、碰撞后证据（急减速/偏航/倒地/抛洒物）。
- `features.py` + `decision.py`：逐 track-pair 特征与确定性决策；输出 `measurement-invalid` 原因。
- 单测：合成轨迹（正常超车、同车身份切换、遮挡丢失、倒地、夜间低对比度）覆盖每条规则。

**Checkpoint**：合成/录制夹具上，白车超车段判 measurement-invalid/未接触；摩托车段判 collision；所有拒绝有原因。

### Phase 2 — 管线接入（端到端可用）

- `p0_profile.py`：写入 `AnalysisPlan.scene_profile`；路由失败/未知时降级。
- `p1_sweep.py`：实现 `two_pass`；候选合并保留 top-N 不相交候选；二遍在 L0 尖峰/候选附近提高 fps/宽度；预算不足时标 skipped。
- `p4_measure.py`：用全局 tracker 的 track 对替代 `_seed_pair` + 模板；几何/接触/有效性接入；模板链路保留 fallback；测量宽度 480 → 960/原生 ROI。
- `p5_annotate.py`：确认门改为"有效测量 + 证据三元组 + 碰撞后证据"；无效测量只能 suspected，limitations 写原因。
- `p6_report.py`：新增场景/标定/有效性/冲突章节；结论排序与措辞保持既有产品红线。
- `pipeline/adjudicate.py` + `v-adjudicate@1.0`：top-K 候选、原生 ROI 三连帧、测量表、结构化 JSON；解析失败/低置信度降级。
- `player_package`/前端：新增 perception 层、track_id/class/quality；报告页显示场景、标定、有效性原因；i18n 同批补齐。
- 端到端验收：摩托车—MPV confirmed；白车超车 confirmed=0；无模型/无 GPU/无标定三条降级路径有可见原因。

**Checkpoint**：`panoptes analyze` 在两个关键样本上达到 SC-005；`panoptes doctor` 显示感知模型/设备/标定状态。

### Phase 3 — 分层评测与回归（质量可证明）

- `eval/bench/traffic_quality_v1/manifest.yaml`：60–120 段、6 类场景/相机组合、硬负样本 ≥50%；视频在对象存储，清单进 git。
- `eval/seed/gt_v3.yaml`：新增 scene_type/camera_mode/visibility/hard_negative/parties/measurement_contact 元数据；保留 gt_v2 只读。
- 扩展 006 指标：分场景事件召回/误报/定位/类型/测量有效率/ID switch；硬负样本 confirmed 计数；成本/时延。
- 扩展 006 对比表：分场景表、硬负样本门禁、`measurement-invalid` 单列；关键回归无条件标红。
- 基线：记录当前 5 段 gt_v2 的 legacy 路径作为对照；新链路基线需显式审批。
- 真实回归（显式 `--allow-cost`）：摩托车/白车/4 段 gt_v2；输出对比表。

**Checkpoint**：分层评测产出逐场景表；白车 confirmed=0；摩托车 confirmed 且 ±1s；旧 gt_v2 正样本不退化。

### Phase 4 — 可选增强（按基准缺口决定）

- RTMPose-m ONNX 只对 VRU/疑似倒地 track 运行，提升倒地识别；无模型时回退 bbox 长宽比/垂直运动。
- D-FINE-seg/SAM 2 作为掩码升级（SAM 2 可选、许可核对）；当前 GrabCut+像素扫描不足时启用。
- 轻量时序分类器（GBDT/逻辑回归）在规则到达天花板后评估；训练数据来自分层评测集与授权用户反馈。
- 单目深度（Depth Anything V2 Small，Apache 2.0）仅在车载无标定且 scale-TTC 不足时评估；Base/Large 非商用，不进入生产。
- 多相机融合、实时流、车路协同不在本 plan。

### Phase 5 — 回归硬化（2026-10-21 jilin 回归补充，additive）

**目的**：把一次真实漏检/误分类的修复固化成机制与验收，避免“改完这个视频、下一个视频又错”。

- **结论证据来源**：`p4_measure` 把 L4 选中轨迹对的类别与接触前运动状态写入 `Measurement.pair_labels` / `track_motion`；`scenario/taxonomy` 先按轨迹对定当事方，模型文本/实体仅在无测量时回退；轨迹类别未知写“待定”。对应 FR-041/042。
- **P1 覆盖不变量**：`_ensure_spike_coverage` 在候选合并后检查所有强 L0 突变；未覆盖的补 free 候选；`spike_audit` 写入 `run_log.l0`。对应 FR-043。
- **候选窗边界**：模型窗与含临近强突变的 L0 窗重叠时，前后各最多扩展半个窗；只有模型窗外一个窗以内的强突变可触发；远处突变不得污染 `motion_strength`。对应 FR-044。
- **坐标契约**：`tracks_to_models` 将检测工作帧框换算为源视频像素；播放器包声明 `space=source`；真实帧 golden test 固化落点。对应 FR-047。
- **接触时刻与证据帧**：`t_contact` 优先取框间隙首次归零；证据帧取“起点/接触/终点”。对应 FR-045。
- **配对排序**：接触发生在共同可见窗末尾且随后目标消失的配对降权，避免“驶过擦框”压倒真正被撞车辆。对应 FR-046。
- **任务**：T093~T100；基准用例并入 T080/T099，未跑基准前不继续手调阈值。

### 阶段 → 需求/用户故事映射

| 阶段 | 主要 FR | 用户故事 | 验收 SC |
|---|---|---|---|
| Phase 0 | FR-001~004、FR-009、FR-016、FR-031、FR-038~040 | US1/US2 的契约前提 | NFR-001~003、SC-010/011 |
| Phase 1 | FR-005~018 | US1/US3 | SC-006/007 |
| Phase 2 | FR-019~031 | US1/US2/US4/US5 | SC-005/008/009/010 |
| Phase 3 | FR-032~037 | US6 | SC-001~004/012/013 |
| Phase 4 | 可选增强（姿态/分割/学习模型/深度） | US3 的鲁棒性增强 | SC-001/006 的余量 |
| Phase 5 | FR-041~047（结论证据来源/候选覆盖/坐标/接触时刻/配对） | US1/US2/US4/US5 | SC-014/015；T080 基准复核 |

## Risks & Mitigations

| 风险 | 影响 | 缓解 |
|------|------|------|
| D-FINE 路用户权重尚未微调，首版召回不足 | 关键样本仍漏 | 首版先用 COCO 映射 + 原生 ROI/tiling；并行准备 EBD/OnSiteVRU/自有标注微调；SC-006 不达标则 Phase 3 阻塞 |
| D-FINE 960 ONNX 导出/算子不稳定 | 固定机位远场召回下降 | 回退 640 + 2×2 tiling；以 SC-006 的 VRU 召回为验收，不以输入尺寸为验收 |
| 跟踪器自研复杂度/回归风险 | ID switch 或新漏跟 | 先 ByteTrack 两阶段关联 + GMC，不追求完整 BoT-SORT ReID；合成轨迹单测 + 真实硬样本回归；保留模板 fallback |
| 单应标定依赖人工控制点 | 固定机位无法自动度量 | 包内提供默认标定模板 + `--calibration` 注入；无标定走像素接触 + 明确"无度量"；不伪造米制距离 |
| GrabCut 掩码在夜间/低对比度退化 | 接触扫描无效 | `scan_gap` 退化标记 → measurement-invalid；不把"扫不到"当"贴上"；必要时 Phase 4 升级分割模型 |
| 感知新增 GPU/CPU 时延 | 端到端超 10 min | 检测 10–15 fps、只对候选窗高分辨率、掩码 top-3、VLM top-3–5；CPU 降采样并标降级 |
| 模型许可/供应链 | 无法商用或审计失败 | 只选 Apache/MIT；YOLO11/26 AGPL 不进入生产；manifest 记录 license/hash；上线前法务复核 |
| 评测集不足/过拟合 | 指标虚高 | 分层 + 硬负样本 + holdout 场景；评测集不用于调参；真实用户反馈只经授权入训练 |
| 事件 schema 变更破坏旧前端/评测 | 兼容性回归 | 全部加法字段；旧 v1/v2 可读；旧事件缺字段时报告写"未提供"；契约测试覆盖两版 |
| VLM 在 ROI 裁决中仍幻觉 | 错误类型/叙述 | VLM 不做接触判据；测量冲突时以测量为准并并列展示；低置信度/解析失败降级 |
| 结论分类被模型文本劫持（旁观行人/无关车辆） | 车—车写成车—人，用户无法直接读到事故性质 | 当事方以 `pair_labels` 为准；实体按轨迹类别过滤；无测量/未知写“待定”（FR-041/042，SC-014） |
| 坐标空间/单位漂移（工作帧 vs 源像素） | 掩码切错、HUD 偏位、阈值在错误尺度上校准 | `tracks_to_models` 显式换算；播放器包 `space=source`；真实帧 golden test（FR-047） |
| 模型窗截断物理证据或远处突变污染候选 | 撞击前/后不在测量窗内，或 motion_strength 归因错误 | 强突变覆盖不变量 + `spike_audit`；只允许附近强突变扩展模型窗（FR-043/044，SC-015） |

## Complexity Tracking

> 宪法 Principle III 的受控违反；其余原则无违反。

| Violation | Why Needed | Simpler Alternative Rejected Because |
|-----------|------------|-------------------------------------|
| 引入专用路用户检测/跟踪/几何感知（D-FINE/ByteTrack 风格/单应） | 通用 VLM 在 640px/45 帧下无法分辨远场骑手，也无法给出像素级接触与真实距离；当前失败是身份切换/跟踪丢失/框间距，不是语义理解 | ① 换更大 VLM/只改提示词：仍无测量值，接触判断靠幻觉，成本更高；② 继续模板匹配 + 框间距：已实测白车超车 confirmed、骑手丢失 32/34 帧；③ 只加分割不换跟踪：身份仍会落到同一辆车，间隙仍不可信 |
| 新增可选 `onnxruntime` 依赖（CPU/GPU） | D-FINE/RTMPose 为 ONNX 模型；OpenCV DNN 对 DETR 系列算子支持不足，纯 OpenCV 无法稳定运行 | ① PyTorch/Ultralytics：引入 torch/AGPL 与重依赖，违背部署简洁性与许可边界；② 只保留 YOLOX-S：COCO 类别表缺电动车/三轮车/倒地人员，且小目标召回不足 |

## Phase 0 / Phase 1 产出

- 阶段 0（研究）：[research.md](research.md) —— 场景路由、检测/跟踪、几何、接触、时序、VLM、二遍回扫、评测、许可、降级等 14 项决策与被否决方案。
- 阶段 1（设计）：[data-model.md](data-model.md) · [contracts/](contracts/) · [quickstart.md](quickstart.md)。
- 阶段 2（任务）：`tasks.md`（由 `$speckit-tasks` 生成；本命令不创建）。
