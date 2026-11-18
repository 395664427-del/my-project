# Implementation Plan: 通用长视频三源唯一时基、五级分层上下文与可进化底座（`047-long-video-tiered-context`）

**Branch**: `047-long-video-tiered-context` (基于 `kimi/agentic-video-deep-reasoning`) | **Date**: 2026-11-18 | **Spec**: [spec.md](./spec.md)  
**Input**: Feature specification from [`specs/047-long-video-tiered-context/spec.md`](./spec.md)

---

## Summary

在 [`043`](../043-unified-investigation-session/spec.md) 与 [`046`](../046-dossier-reducer-closure/spec.md) 已落地的统一 `InvestigationSession` 与 `LongVideoCatalog` 基础设施之上，新增迁移槽 `V33`，分四条主线把通用长视频底座彻底打通：
1. **L0 媒体归一化与三源唯一 `TimeBase`**：修正 [`media/probe.py`](../../src/panoptes/media/probe.py) 与 [`platform/app.py`](../../src/panoptes/platform/app.py#L780-L832) 的容器探测、无损转封、损坏音轨降级和 VFR PTS 建表（激活 `V25 timebases.vfr_json`），全仓废除 `cv2.CAP_PROP_*` 时长计算。
2. **L1 固化缓存接线与跨问题增量复用**：在 [`platform/app.py`](../../src/panoptes/platform/app.py#L3451-L3455) 正式注入 `long_video_catalog_factory`，把 `300s+10s` 分片建档、[`stitch_stage.py`](../../src/panoptes/catalog/stitch_stage.py) 与按七项指纹复用/增量补算接通在线主路，闭合 [`001:T101`](../001-pipeline-engine/tasks.md#L230) 与 [`043:T117–T118`](../043-unified-investigation-session/tasks.md#L227-L228) 的工程实现面，消除 `_reroutes.py` 对 `indoor_public` 的静默改道。
3. **L2–L4 五级分层上下文与历史图像逐出**：建立 `MacroSpineNode` 宏观骨架（<2K tok 常驻）与会话历史图像逐出过滤器，保证定量数字只由 L1 确定性台账提供、多轮原图观察入库后从历史对话上下文逐出仅留指针。
4. **用户纠错局部因果重算 & 持久化审批进化闭环**：扩展 `review.py` + `store.py` 触发 `rule_only_from_l1` 零重解码重算与 `partial_window_recheck`；将 `agent/loop/learning.py` 升级落库到 `V33`（`learning_candidates`, `scene_skill_bindings`），配合脱敏背景签名向相似高匹配视频通过 `SkillUseRail` 推荐已批准的声明式方法卡。

---

## Technical Context

**Language / Version**: Python 3.11+（`src/panoptes/`）+ ES Module 原生 JS（`web/app/`，零构建）  
**Primary Dependencies**: `ffmpeg`/`ffprobe`、`pydantic>=2.6`、`openjiuwen`（`ReActAgent`, `AgentRail`, `ContextEngine`）、`numpy`、`onnxruntime`（本地 YOLOX/Embedder）  
**Storage**: SQLite / PostgreSQL `V33` 迁移表（`long_video_spine_nodes`, `learning_candidates`, `scene_skill_bindings`, `correction_invalidations`）+ 已有 `V25 timebases` / `V30 WorkingSet` / `V31 Trace` + `CatalogStore`/`ArtifactStore` 磁盘产物  
**Testing**: `pytest`（unit / contract / integration）、`ruff check src tests`、`node --check`、架构门禁（`check_session_architecture.py`, `dispatch_fingerprint.py`, `check_i18n.py`, `check-secrets.sh`）  
**Constraints**:
- 不得修改 `core.handle_turn` 的控制流 AST `if` 计数或新增 `handle_turn` 分发分支（守住 `dispatch-baseline.json` `dbc4c5f95a060fe5`）；
- 不得新建第二套执行器或平行状态账本；
- 不得在通用 `agent/`、`catalog/`、`media/` 层写死车站或交通等具体领域词汇（遵循 `DOMAIN_TERMS` 与宪法 VII）。

---

## Constitution Check (Aligned with v1.5.0)

*GATE: Passed pre-research and post-design against `.specify/memory/constitution.md` v1.5.0.*

| 原则 | 检查结果 | 落地机制 |
|---|---|---|
| **I. 证据链优先** | **PASS** | 一切观察/结论仍绑定 `(timebase_version, frame_index, artifact_ref)`；L4 逐出原图但保留物理引用指针，可核验率 100%。 |
| **II. 免费信号先行** | **PASS** | 归一化、三源 PTS 探测、镜头/运动骨架及背景签名优先纯本地零模型调用生成，先压缩候选窗再入小模型与 VLM。 |
| **III. 分层模型** | **PASS** | 测量与定量计数/转移/时长由确定性管线+L1 台账产出；语义解释与复杂问答由统一通用模型完成。 |
| **IV. 双语完备** | **PASS** | 所有新增错误码（超时/降级/重算 diff/学习状态）与能力提示文案同步补齐 `i18n/strings.py` `zh/en`。 |
| **V. 诚实降级** | **PASS** | 损坏音轨标注 `audio_status=dropped_broken`；边界连续性不足保留断裂并标 `uncertain`；L4 未覆盖、截尾或 `indexed` 分区严禁假装已核实。 |
| **VI. 对照与回归纪律** | **PASS** | 真实长片/网关指标保持 `[provisional]`（`SC-007`）；所有局部重算与进化经验效果保留修改前后版本审计对照。 |
| **VII. 场景包边界** | **PASS** | 本特性只建通用长片上下文/时基/纠错/技能进化基础设施，所有业务阈值与状态转移词表留归 `048` 场景包；移除 `_reroutes.py` 越界改道。 |
| **VIII. 凭证与密钥纪律** | **PASS** | 背景视觉特征和学习候选只存租户隔离加密库或局部文件哈希，零密钥落库或入日志。 |
| **IX. 不以内部阶段拒答** | **PASS** | 移除默认隐式拒绝或静默降档替换；超长片给清晰分片计划或明确缺失项 `capability_gap`。 |
| **X. 决策权归属** | **PASS** | 全程走唯一 `InvestigationSession` / `ReActAgent` 循环与 `SkillUseRail` / `ContextBuilder`，`core.handle_turn` 保持零分发扩张。 |
| **XI. 记忆与时间线** | **PASS** | 明确落实 L0–L4 分层权威（L1 台账为定量唯一真相）、L4 历史图片逐出、截尾双算、纠错撤回因果传播及人工审批门控学习队列。 |
| **XII. 轨迹单一事实源** | **PASS** | 建档进度/成本（四维度）、逐出事件、重算事件与激活技能卡版本全数写入 `041` 追加式 `TraceEvent`。 |

---

## Project Structure

### Documentation (this feature)

```text
specs/047-long-video-tiered-context/
├── spec.md
├── checklists/requirements.md
├── plan.md
├── research.md
├── data-model.md
├── quickstart.md
└── contracts/
    ├── timebase-ingest.schema.json
    ├── tiered-context.schema.json
    └── learning-and-recompute.schema.json
```

### Source Code Layout (planned touchpoints)

```text
src/panoptes/
├── media/
│   ├── probe.py                    # Phase 1: 容器嗅探、TimeoutExpired 保护、packet PTS 提取与三源交叉 TimeBase 构建
│   ├── normalize.py                # Phase 1: [NEW] MPEG-PS/TS 无损转封 faststart MP4 + 坏音轨降级与 provenance 留证
│   └── long_video.py               # Phase 2: 接入实测 measured_decode 来源并输出归一化边界声明
├── pipeline/
│   ├── p0_profile.py               # Phase 2: 闭合 001:T101，统一对接分片策略与能力目录最大时长
│   ├── stats_pipeline.py           # Phase 1: 删除 cv2.CAP_PROP_FPS/FRAME_COUNT，消费统一 VideoProfile/TimeBase + 300s 分片
│   └── zone_pipeline.py            # Phase 1: 删除 cv2.CAP_PROP_FPS/FRAME_COUNT，消费统一 VideoProfile/TimeBase + 300s 分片
├── scenario/packs/
│   └── _reroutes.py                # Phase 2: 取消对未知 indoor_public 的静默 zone_intrusion 改道
├── catalog/
│   ├── timebase_stage.py           # Phase 1: 写入 V25 timebases.vfr_json 实测 PTS 与 timebase_source
│   ├── long_video.py               # Phase 2: 集成 stitch_stage 跨分片缝合、截尾标记与增量补算门面
│   ├── spine.py                    # Phase 3: [NEW] L1 → L2 MacroSpineNode（波次/时间桶归约 + 定量权威冻结）
│   └── scene_signature.py          # Phase 5: [NEW] 脱敏背景关键帧视觉指纹生成与高相似视角检索
├── agent/
│   ├── context_tiers.py            # Phase 3: [NEW] 五级上下文装配器与 L4 历史多帧载荷逐出器
│   ├── agent_runtime.py            # Phase 3/5: 注册 L1 台账/L2 骨架只读查询工具；接入 active 场景签名建议卡至 SkillUseRail
│   ├── reasoning/review.py         # Phase 4: 反馈纠错接入 CausalInvalidation（rule_only_from_l1 零重解码重算 vs 局部重查）
│   ├── loop/learning.py            # Phase 5: 持久化桥接至 V33 DB，保留严格 provenance 与状态机不变量
│   └── session/runtime.py          # Phase 3/5: 会话历史图像逐出与 L2/L3 有界注入
├── platform/
│   ├── migrations.py               # Phase 2: 新增 V33（不占用预留给 045 的 V32）
│   ├── app.py                      # Phase 1/2/4/5: 上传归一化转封；注入 long_video_catalog_factory；纠错重算与学习队列 API
│   └── capabilities_api.py         # Phase 2: 统一能力目录声明最大可分析时长与分片退化链
└── i18n/strings.py                 # All Phases: 双语提示/错误码/审计文案内核同步
```
