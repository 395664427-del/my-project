# Implementation Plan: 车站站台精细客流分析场景包（`048-station-passenger-analytics`）

**Branch**: `048-station-passenger-analytics` (基于 `kimi/agentic-video-deep-reasoning`) | **Date**: 2026-11-18 | **Spec**: [spec.md](./spec.md)  
**Input**: Feature specification from [`specs/048-station-passenger-analytics/spec.md`](./spec.md)

---

## Summary

严格遵循宪法 `v1.5.0` 原则 VII 与 X，**不占新数据库迁移槽（复用 `V15/V25/V30/V33` 与 `ArtifactStore`）、零改动 `InvestigationSession` 与 `ReActAgent` 主循环、零核心域分支污染**，在 `047` 长视频底座之上构建三组领域通用纯算子 + 声明式站台场景包：
1. **通用纯测量算子层（`src/panoptes/perception/` + `src/panoptes/smallmodel/`）**：
   - `zone_transfer.py`：双区（Buffer A ↔ Door B）有向轨道转移与门态波次切分纯函数状态机（兼容 `0.2–0.5s` 短穿越与源分辨率自适应换算）；
   - `dwell_censoring.py`：截尾感知等待时长分布计算器（完整样本均值/中位数/P90/最大值 + 左/右/断裂截尾单列）；
   - `track_attribute.py` + `smallmodel/attributes.py`：离线可插拔、非生物识别的轨道级多帧三态属性投票器（`male / female / undeterminable`），严格履行最小像素高度、置信裕度与隐私关闭门控。
2. **声明式场景包与技能卡（`src/panoptes/scenario/packs/station_passenger.py` + `playbooks/builtin/station_passenger.yaml`）**：
   - 把站台缓冲阈值、双开门映射、坐姿行人域参数、四证据滞留提示与隐私默认开关全数封入包参数与声明式 `SkillCard`，经既有 [`SkillUseRail`](../../src/panoptes/agent/harness/rails/skill_rail.py) 与 `047` 进化推荐流自动加载。
3. **双语报告、HUD 与独立人类 GT 评测脚本**：产出波次/截尾/男女三态双语报告段落、A/B 门区及计数器 AR HUD 渲染器，以及面向上 `videoTest` 样本的独立人工双标评测跑者（正式 GT 完成前维持 `[provisional]`）。

---

## Technical Context

**Language / Version**: Python 3.11+（引擎、感知与报告）+ ES Module 原生 JS（`web/` 工作台只读卡片/预设渲染）  
**Primary Dependencies**: `047` 长视频三源时基与 L0–L4 分层上下文设施、`opencv-python`、`numpy`、`onnxruntime`（YOLOX + 可选合规匿名属性 ONNX 权重）、`pydantic>=2.6`、`ffmpeg`（HUD 渲染）  
**Storage**: 无新 DB 表；配置存于 `V15 zone_presets`、波次骨架存于 `047 V33 long_video_spine_nodes`、个体等待明细存于 `ArtifactStore`、反馈重算与进化经验复用 `047 V33` 表  
**Testing**: `pytest`（unit / contract / integration）、`ruff check src tests`、`check_session_architecture.py`、`dispatch_fingerprint.py --check`、`check_i18n.py --check`、`check_pack_entrypoints.py`  
**Constraints**:
- 严格遵守 `scripts/check_session_architecture.py` `DOMAIN_TERMS` 红线：通用核心包（`agent/`, `catalog/`, `platform/`）中绝不新增任何车站/列车条件分支；
- 属性分类小模型权重严禁提交仓库，必须支持许可白名单检查与缺失时全量诚实降级 `undeterminable`；
- 真实精度指标在人类双标 GT 采标完成前一律标记 `[provisional]`。

---

## Constitution Check (Aligned with v1.5.0)

*GATE: Passed pre-research and post-design against `.specify/memory/constitution.md` v1.5.0.*

| 原则 | 检查结果 | 落地机制 |
|---|---|---|
| **I. 证据链优先** | **PASS** | 波次判定、上/下车计数与滞留归因全数附带物理帧指针、L1 测量值和 VLM 复核原话；无证据滞留不得入正文。 |
| **II. 免费信号先行** | **PASS** | 门带视觉变化提议波次与运动候选零 token 跑完，先锁帧区间再调用轻量门态确认或滞留原因 VLM。 |
| **III. 分层模型** | **PASS** | 行人框、轨迹、A/B 转移、等待秒数与 `male/female/undeterminable` 三态属性投票全属离线测量层；是否满载/主观滞留原因属语义层；严禁面部身份绑定，低像素必出 `undeterminable`，受 `demographics_enabled` 门控。 |
| **IV. 双语完备** | **PASS** | 新增 `STATION_*` 全部进入 `i18n/strings.py` 中英成对校验（`check_i18n.py`）。 |
| **V. 诚实降级** | **PASS** | 缺 A/B 标定区域、缺属性权重、门态不可判或追踪拥挤断裂，全数显式标注原因并进报告“已知局限”，绝不凑数或混平均。 |
| **VI. 对照与回归纪律** | **PASS** | 新增独立人工双标 GT 评测脚本与 `gt` 清单结构；标注完成前报告所有精度数字标 `[provisional]`。 |
| **VII. 场景包边界** | **PASS** | 站台业务规则、阈值与词表全居 `scenario/packs/station_passenger.py` + `playbooks/builtin/station_passenger.yaml`，零新增核心管线或执行分发。 |
| **VIII. 凭证与密钥纪律** | **PASS** | 离线小模型按运行时配置加载，权重外置且排除提交，接口保持租户+用户 404 隔离。 |
| **IX. 不以内部阶段拒答** | **PASS** | 即使未开性别统计或未划定 A/B 区，仍执行当前可用层级（行人计数与基础驻留）并逐项列明具体缺口。 |
| **X. 决策权归属** | **PASS** | 沿用唯一 `InvestigationSession` / `ReActAgent` 与 `SkillUseRail` 注入能力卡，`core.handle_turn` 保持零新增分支。 |
| **XI. 记忆与时间线** | **PASS** | 波次写入 L2 `MacroSpineNode`，个体等待区分 `complete / left_censored / right_censored`，A/B 区修改走 `047` `rule_only_from_l1` 秒级重算并支持相似站台机位模板进化。 |
| **XII. 轨迹单一事实源** | **PASS** | 所有波次建档、L4 滞留归因抽帧与局部参数重算均追加写入 `041` 唯一轨迹账本。 |

---

## Project Structure

### Documentation (this feature)

```text
specs/048-station-passenger-analytics/
├── spec.md
├── checklists/requirements.md
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
└── contracts/
    └── station-analytics.schema.json
```

### Source Code Layout (planned touchpoints)

```text
src/panoptes/
├── perception/
│   ├── zone_transfer.py            # Phase 1: [NEW] 源分辨率自适应多边形 + A↔B 方向转移与周期波次状态机（零领域硬编码）
│   ├── dwell_censoring.py          # Phase 1: [NEW] 左/右/断裂截尾感知等待时长分布统计（均值/中位数/P90/截尾下界）
│   ├── track_attribute.py          # Phase 2: [NEW] 轨道级多帧前景筛选与三态投票聚合器（male/female/undeterminable）
│   └── manifest.py                 # Phase 2: 登记可插拔属性小模型许可白名单与可用性检查
├── smallmodel/
│   └── attributes.py               # Phase 2: [NEW] 离线确定性行人属性 ONNX 适配器（无权重时优雅返回 model_unavailable）
├── scenario/
│   ├── schema.py                   # Phase 1: 扩展场景包校验 Schema（StationAnalyticsSpec / TransferZoneSpec）
│   ├── packs/
│   │   ├── station_passenger.py    # Phase 1: [NEW] 站台客流场景包声明参数（704x576适配 / 0.3s门线 / 四证据提示）
│   │   ├── _domains.py             # Phase 1: 声明站台领域元信息与推荐映射（不改平台核心）
│   │   └── _task_modes.py          # Phase 1: 关联统计/监测统一能力模式说明
│   └── playbooks/builtin/
│       └── station_passenger.yaml  # Phase 3: [NEW] 声明式 SkillCard 与工作流卡片（供 SkillUseRail 动态加载）
├── pipeline/
│   ├── stats_pipeline.py           # Phase 1/2: 接通通用 zone_transfer / dwell_censoring / 隐私门控属性插件（由 ScenarioPack 参数驱动）
│   └── render_stats_video.py       # Phase 4: 扩展双区门线、实时上/下车计数器及隐私开关控制下的 HUD 标签绘制
├── eval/
│   └── station_passenger.py        # Phase 4: [NEW] 上下车计数、波次边界、等待误差及三态分布离线+双标评测算子
└── i18n/strings.py                 # All Phases: 双语 `STATION_*` 词条与报告表头
scripts/
└── eval_station_passenger.py       # Phase 4: [NEW] CLI 评测脚本（强制带出 provisional 标注直至人类 GT 就绪）
```
