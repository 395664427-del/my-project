# Research: `047-long-video-tiered-context`

## R1. MPEG-PS 伪装 `.mp4` 与重封装后的 VFR 实测真相
- **实测对象**：`/Users/jameswang/Desktop/videoTest` 中 22 段 `HGN-DVR03_*` / `KVN-DVR03_*`（30 min，704×576）以及 `130_4K...mp4`（15 min，1920×1012，12fps）。
- **观察结果**：
  1. 22 段原始文件封装全部为 `format_name=mpeg`（MPEG-PS），流头 `avg_frame_rate=25/1`、`nb_frames=None`、`stream.duration=1799.98–1800.12s`，实测包 `pts_time` 间隔约 `0.109–0.127s`（≈ 8.5fps VFR）；6 段 `KVN-*` 携带损坏 `mp2` 音轨（大量 `[mp2 @ ...] Header missing`）。
  2. `panoptes.media.probe._parse_fps()` 优先取 `avg_frame_rate=25/1`，导致 `n_frames / fps` 将 30 分钟算成 `612.04s`（2.94× 错位）。
  3. 即便经 `ffmpeg -c:v copy -an -movflags +faststart` 转为真实 MP4（实测 `HGN 113 PC 1` 前 30s：`format=mov,mp4,...`、`nb_frames=256`、`avg_frame_rate=11520000/1350169≈8.532fps`、`duration=30.003756s`），流依然明确带有 `avg != r_frame_rate` 的 **VFR** 性质。
- **决策**：
  - 入库统一先做容器探测；非 `mp4`/`mov` 且兼容 H.264/HEVC 时，优先执行无损流拷贝归一化 `-c:v copy -movflags +faststart`；音轨损坏时自动降级 `-an` 并在资产元数据写入 provenance（`source_container`, `remuxed`, `audio_status`）。
  - 时基建立由 `media/probe.py` 读取**数据包级 PTS**（`-show_entries packet=pts_time` 或解码帧 PTS）+ `stream.duration` + `n_frames` 三源交叉校准；发现 VFR 或偏差 `>2%` 时，直接调用既有 [`TimeBase.from_pts_us`](../../src/panoptes/timebase.py#L68-L74) 落库 `V25` [`timebases.vfr_json`](../../src/panoptes/platform/migrations.py#L1975)（该字段早在 `V25` 建表时已预留但此前一直写空 `[]`）。
  - 废除 [`stats_pipeline.py`](../../src/panoptes/pipeline/stats_pipeline.py#L250-L254) 与 [`zone_pipeline.py`](../../src/panoptes/pipeline/zone_pipeline.py#L318-L322) 中对 `cv2.CAP_PROP_FPS / CAP_PROP_FRAME_COUNT` 的直接依赖。

## R2. `LongVideoCatalog` 与在线主链的断裂点与无分叉接线方案
- **观察结果**：[`LongVideoCatalog`](../../src/panoptes/catalog/long_video.py#L94-L140)、[`LongVideoSource`](../../src/panoptes/media/long_video.py#L55-L142)、[`stitch_stage.py`](../../src/panoptes/catalog/stitch_stage.py) 以及 [`agent/jobs/runner.py`](../../src/panoptes/agent/jobs/runner.py) 均已落地且经过单测验证；但 [`platform/app.py`](../../src/panoptes/platform/app.py#L3451-L3455) 调用 `mount_investigations_api(...)` 时未注入 `long_video_catalog_factory`，导致线上默认返回 `503 provider_unavailable`（[`investigations_api.py`](../../src/panoptes/platform/investigations_api.py#L1816-L1818)）。
- **决策**：
  - 在平台组合根显式注入真实 `long_video_catalog_factory`，并把 `chunk_s=300.0` + 10s overlap 与 [`stitch_stage.py`](../../src/panoptes/catalog/stitch_stage.py) 纳入标准冷建档 `BUILD`；
  - 对 `core.handle_turn` 保持**零 AST 分支增长**（守住 `dispatch-baseline.json` `dbc4c5f95a060fe5` 与 `check_session_architecture.py` 指纹）：所有长视频冷建档检查与分层上下文装配封装进 `SessionRuntimeAdapter` / `ContextBuilder` / 工具目录内部，绝不在 `handle_turn` 新增 `if duration > 300:` 分发分支；
  - 同步闭合 `001:T101`（`p0_profile.py` 分段建议 + 统一最大时长策略）与 `scenario/packs/_reroutes.py` 对未知室内场景移除静默改道。

## R3. 五级分层上下文与历史视觉载荷逐出（L0–L4）
- **核心张力**：30 分钟监控 2fps 采样约 3,600 帧；若全部入对话模型会爆掉 Token 预算与延时，若直接写“长段落文字总结”又违背宪法 XI（“摘要不得作为证据，也不得回答多久/多少次”）。
- **决策**：
  - **L0（`TimeBase` + 归一化流）**与 **L1（分片轨迹、区域状态转移与多帧裁片向量库）** 全量存盘，由确定性 Python 算子产出聚合台账接口（如 `query_l1_ledger`），赋予其定量数字的唯一权威；
  - **L2（`MacroSpineNode`）** 按天然活动波次（Wave）或 5 分钟时间桶（TimeBucket）自动归约：每个节点保留起止微秒/秒、关键计数快照、异常旗标与下钻 `artifact_ref`；30 分钟全片常驻在系统上下文 `< 2K tokens`；
  - **L3（`WorkingSet.dossier_view`）** 仅展开当前提问聚焦的波次与活跃假设/实体句柄；
  - **L4（瞬态视觉窗口）** 通过历史消息剪枝器：一旦某步观察帧的 `Observation`（含截图文件 URL、BBOX、模型原话）落入 `EvidenceGraph`，后续轮次构建对话历史时只向模型呈现文本观测 + 可访问截图指针，移除原始 base64 多帧图像块，确保多轮交互图像载荷维持 $O(1)$ 有界上限。

## R4. 纠错局部因果重算机制
- **观察结果**：[`review.py`](../../src/panoptes/agent/reasoning/review.py#L389-L423) 已有 `record_feedback`，[`store.py`](../../src/panoptes/evidence/store.py#L1427) 已有 `withdraw_claim`，[`memory.py`](../../src/panoptes/evidence/memory.py) 已有 `not_withdrawn_sql`。
- **决策**：
  - 纠错分为两类因果图节点：`rule_or_geometry_edit`（区域、停留/门限、聚合参数改动）与 `semantic_rejection`（结论或局部观察误判）；
  - 当仅为 `rule_or_geometry_edit` 且视频哈希、时基与底层检测器版本未变时，系统读取已固化的 L1 原始检测/轨迹缓存，**跳过解码与感知小模型**直接重算区域状态机与聚合账本，生成新版本号摘要并登记 `correction_invalidations`。

## R5. 持久化审批自进化队列与场景背景视觉指纹
- **观察结果**：[`agent/loop/learning.py`](../../src/panoptes/agent/loop/learning.py) 目前为纯内存审计原型，而 [`agent/harness/rails/skill_rail.py`](../../src/panoptes/agent/harness/rails/skill_rail.py) 已实现不可信技能边界、禁用危险键检查与工具白名单过滤。
- **决策**：
  - 新增 V33 持久化表 `learning_candidates` 与 `scene_skill_bindings`，将 `pending_review → approved → active → disabled/withdrawn` 状态机完全持久化并向管理员工作台公开；
  - 为每个入库视频提取背景中值图/低运动关键帧并经已有默认编码器（`google/embeddinggemma-2` `omni_v1` 768 维或配置可用编码器，缺失则显式标 `unavailable`）生成**脱敏背景视角签名**；
  - 新视频入场检索高相似且状态为 `active` 的 `SkillCard` / 先验配置时，仅作为 `AdvisorySkillCard` 经 `SkillUseRail` 注入执行环，同时将技能版本指纹写入 7 项指纹，严格杜绝“无审批自修改”或“直接复用昨天人数结果”。
