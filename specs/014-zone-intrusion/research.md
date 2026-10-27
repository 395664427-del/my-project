# Research: 014 高价值区域闯入监测场景包

> Phase 0 产物。所有决策均来自本仓库已验证的原型实测（三段真实印尼铁路视频）与既有 013/001/008 资产，无外部依赖引入。

## R1. 场景包档位：新增 `analysis_mode="monitoring"`，而非复用 `statistics`

- **Decision**: `ScenarioPack.analysis_mode` 枚举增加 `"monitoring"`；平台编排新增分发分支（与 013 的 `statistics` 完全同构）。
- **Rationale**: 监测型任务的产物形态（事件时间线 + 风险分级）、失败语义（缺区域定义即失败）、报告模板（巡检记录 vs 统计口径）都与统计型不同。塞进 `statistics` 会让统计管线携带多边形语义与事件分支。
- **Alternatives considered**: 复用 `statistics` + 包驱动措辞 —— 被否，产物契约（`has.*`、payload）与报告骨架将出现包名 if/else 分叉，违反宪法 VII 精神；复用 collision 事件管线 —— 被否，P0–P6 语义完全不匹配。

## R2. 区域定义的存储与传播

- **Decision**: 区域多边形随**任务参数**传播（任务 payload 携带 `zones: [{name, polygon}]`）；另建 `zone_presets` 表（`tenant_id + user_id + video_id + name + polygon + params`）支持按机位复用。预设 API 挂 `/api/videos/{video_id}/zones`。
- **Rationale**: 任务参数是判定输入，必须可复算（写进 run_log 与台账）；预设是复用便利，按租户+用户+机位三维隔离（FR-015）。
- **Alternatives considered**: 把预设写进场景包 JSON —— 被否，包是全局代码资产，不能携带租户数据（宪法 VII + 租户隔离）；只在 UI 临时传参不落库 —— 被否，US1 验收要求"保存为预设、下次复用"。

## R3. 区域判定几何：底部中心点 + 射线法，迟滞与合并为包参数

- **Decision**: 采用 bbox 底部中心点 `(x+w/2, y+h)` 做多边形包含判定（地面脚点，符合透视）；`cv2.pointPolygonTest` 同语义的纯函数实现（射线法），便于无 OpenCV 依赖的单测。迟滞 ≥2 次命中、间隔 ≤2 采样合并、滞留 ≥3.0s，全部进 `ZoneSpec`。
- **Rationale**: 原型实测：中心点判定会把"人站在区域边缘、上半身在多边形外"误判出区；脚点稳定。迟滞 2 次 + 合并 2 采样在 v2/v3 上滤掉了全部单帧植被误检。
- **Alternatives considered**: bbox 全含/交比判定 —— 被否，远场小框对多边形边界抖动敏感，实测脚点最稳；提高检测置信阈值滤误检 —— 被否，会连带滤掉真实远场行人（conf 0.19–0.35 段）。

## R4. 列车在场：免费信号提议 + 大模型逐区间三态裁决

- **Decision**: `signals/train_presence.py` 用 MOG2 前景占比（≥0.08）+ 最大块宽比（≥0.35）+ 持续 ≥2s + 预热期跳过（≥2s）提议候选区间；`agent/zone_adjudication.py` 逐区间送峰值帧给大模型，JSON 三态裁决：`confirmed` / `rejected` / `unreviewed`（网关不可用、响应为空、**截断**都归 unreviewed——宪法 V：截断必须识别为解析失败）。
- **Rationale**: 原型双向验证：v1 真列车确认（附原话），v2/v3 手持镜头平移误报被否决（附原话）。单靠占比阈值不可行（基线波动 0.03–0.25）。
- **Alternatives considered**: 训练/引入列车检测专有模型 —— 被否，宪法 III 要求先论证通用方案不可行，而"免费信号提议 + VLM 有界裁决"已实测达成 100% 裁决正确（SC-008 初值集）；D-FINE 11 类权重落地后可自然升级，届时走参数/模型变更回归流程。
- **坑位记录**: 峰值帧必须取区间内 `peak_fg` 最高帧送审；区间尾端可能才是列车真正进场时刻（本原型集未出现，但保留"区间两端帧可选第二审"的参数位）。

## R5. 视觉调用的模型路由：必须走 fast 模型（原型踩坑）

- **Decision**: 裁决的视觉调用用 `RunConfig.fast_model`（管线 P1/P2 同款路由），不用 `strong_model`。
- **Rationale**: 原型实测 `strong_model`（qwen3.7-max）为纯文本模型，收 `image_url` 内容返回 HTTP 400 "Unexpected item type in content"。013 遗留的"VLM 裁决未跑真实网关回归"旧账同源于此——本包在实现时以集成测试钉死该路由。
- **Alternatives considered**: 为 strong 模型配置视觉能力 —— 超出本包范围，属模型配置变更，需回归对比表，不在 014 做。

## R6. 远场行人：确认为边界而非缺陷，参数留升级位

- **Decision**: 保持 2fps 默认采样与 `min_hits=2` 确认门槛；`ZoneSpec` 预留 `sample_fps`（可升 4）与 `tile_grid`（可升 8）参数位，但默认值不改。远场 <10px 间歇检出目标不成轨、不画框、不出事件，报告声明"最小可检高度"。
- **Rationale**: 原型实测：v1 远场人（10–22px）全程仅 1–2 次检出，即使 min_hits=2 也无法成轨——这是检测能力边界，调参不能解决（4fps 只能把 0.5s 位移减半，检不出仍是检不出）。诚实声明优于虚假覆盖。
- **Alternatives considered**: 默认 4fps + 8×8 切片 —— 被否，检测耗时约 2.7×（≈8.6× 实时），违反 SC-003；D-FINE 11 类权重（含更大分辨率输入）落地后重测，走 GT 对比表流程。

## R7. ID 碎片化：v1 如实报告，主体合并后置

- **Decision**: 事件按轨迹区间独立产出；报告"已知局限"声明"同一物理人员可能产生多条轨迹/多起事件"；GT 评测按"事件对"口径。同主体合并（复用 013 VLM 台账裁决思路）列为后续增强。
- **Rationale**: 原型实测 v2 物理上 2–3 人拆成 5 条轨迹。合并需要跨轨迹外观/位置证据链，复杂度高且 013 同类裁决尚未经真实网关回归，不宜在本包叠加。
- **Alternatives considered**: 简单位置接近合并 —— 被否，无外观证据的合并会制造假阳性"同人"结论，违反宪法 I。

## R8. HUD 视频复用产物白名单 `video_annotated.mp4`

- **Decision**: 区域 HUD 视频命名 `video_annotated.mp4`，`run_log.json` 记 `render_hud` 与参数；播放器源切换零改动。
- **Rationale**: 平台 `artifacts.py` 白名单已含该名与 `annotated` 标志，013 已打通分析页源切换 UI；新名字意味着白名单/同步/前端三处改动，无收益。

## R9. 报告与聊天文案的键位规划

- **Decision**: i18n 新增 `_ZONE_STRINGS`（约 30 键）：`zone.ack`（会话确认）、`zone.recipe.done`（完成回话，含事件数/高风险数/最长滞留/回链）、`zone.hud.*`（面板与横幅，含"疑似列车（未确认）"）、`zone.risk.*`（confirmed/suspected/无 三态）、`zone.limit.*`（固定机位/最小可检高度/ID 碎片化声明）。平台 `conversations.py` 本地 TEXT 同步补 `zone.*` 键（013 踩过的坑：该文件有独立 TEXT 与静默空回退）。
- **Rationale**: 宪法 IV 硬约束；013 的键位组织可直接镜像，避免遗漏会话措辞。

## R10. 性能预算与采样参数

- **Decision**: 默认 2fps + 6×6 切片 + conf 0.15；SC-003 定为 ≤4× 实时（原型 3.2×）。优化位（计划阶段不动）：区域带内限制检测、帧内跳过纯天空切片。
- **Rationale**: 原型 48–68s/15–22s（CPU）。6×6 是远场行人检出的实测下限（3×3 全漏）；耗时主要是切片推理。
- **Alternatives considered**: ROI 限制检测为默认 —— 被否，区域外轨迹需记录以支撑"区域外目标不计事件"的对照展示与误检归因；作为可选优化位保留。
