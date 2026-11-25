# Implementation Plan: 视频深度侦查原语、分层视觉记忆与数学调度引擎（`059`）

**Branch**: `059-video-inspection-primitives`（规格分支名；沿仓库单工作树惯例，当前 git 工作分支 `kimi/agentic-video-deep-reasoning`，不另建分支） | **Date**: 2026-11-25 | **Spec**: [spec.md](spec.md)
**Input**: Feature specification from `/specs/059-video-inspection-primitives/spec.md`（6 US / 28 FR / 9 SC；42 Tasks；承接 `058 P0` 止血）

---

## Summary

在 [058-single-agent-video-workspace](../058-single-agent-video-workspace/spec.md) 完成 P0 止血、保住单视频 **≤15 工具** KV Cache 前缀稳定及唯一 `InvestigationSession` 循环的前提下，分 4 个演进波次交付完整侦查原语、1M 上下文分层引擎与严谨的数学/物理算子：
1. **Wave 1 · P0 遗留与工具契约清零**（US1 前半部分）：对齐 `specs.py` / `eyes_tools.py`、`measure_gap_window` 补全 `video_id` + ≥2fps、`eyes.py:774` 移除显式 `fps` 暗降、`detect_window` 双出 `xywh/xyxy`、声明式合规 `_system_prompt` 与 `EVENT_TYPES`/i18n 补齐。
2. **Wave 2 · 核心侦查原语上线**（US1 后半 + US2 + US3）：① `TimeBase` 驱动原生 `frame_step>=1` 与等弧长重采样；② `order="reverse"` 倒放（`[REV]` 水印 + `verify.py` 规范正序兼容）；③ `Track-Following Zoom`（1€ Filter + 无检测器 CSRT/光流兜底 + SD 切片红线）；④ `measure_geometry_window`（同纵深 + Jacobian 误差门）；⑤ `mark_moment` + `inspect_video_window(bookmark_id=...)`（`WorkingSet.bookmarks=()` 向后兼容、`M-3` 门穿透）+ DB 跨轮 `recall_observation` + `storage_objects` 去重归档。
3. **Wave 3 · 1M 分层上下文、L0 多通道与数学调度**（US4 + US5）：L0 静态长跨度 SSIM 差分 + 音频/ASR 三态、`catalog/` 分布式锁冷建档、`SubagentRail` 取消 0.5 衰减、`segment_context(action="mount|unmount")` 物理卸载（≤128K 甜点，无累计 Token 硬限）、双后端 ANN（SQLite-FAISS / PG-`pgvector`）、未知时钟 `alpha=0` + OSD/分屏锚、CUSUM/BOCPD + 只读 EIG `TaskPlanningRail` + 相关折减 SPRT + 撤回熵重置 + 前端工作台更新。
4. **Wave 4 · 数字暗房与 GT 门控**（US6）：新建 `src/panoptes/darkroom/`（6 维诊断 → 低位移短路门 → 残差门控 MAP `L_phys` ≤4s 超时与 `_record_local_work` 双轨计时 → 双轨拼接图 + `verify.py` 原帧锚定 + `classify_evidence_tier` 禁神经超分越级 + 宪法 III 禁人脸恢复）；完成 20–30 例真实模糊 OCR 对照 GT 后再开放 `L_neural`。

---

## Technical Context

**Language/Version**: Python 3.11+（引擎、感知与后端）；零构建 Vanilla ES Modules 前端（[web/app/reasoning-workbench.js](../../web/app/reasoning-workbench.js)）
**Primary Dependencies**: OpenCV（`cv2.findTransformECC`, 密集/稀疏光流, 可选 contrib `TrackerCSRT`；缺 contrib 优雅退回 LK 光流+模板）、NumPy、Pillow、Pydantic v2（`SessionContractModel`）、FastAPI；可选检索 `faiss-cpu`/`sqlite-vec`（SQLite 单机）或 PostgreSQL `pgvector`（`056` 多副本生产），缺失均优雅降级分批计算；零强绑新外部云 API 权重
**Storage**: **零新 DB 迁移槽（保留 `V38` 空闲）**——复用 `V30 investigation_working_sets`（向后兼容 `WorkingSet.bookmarks: tuple = ()`）、`observations`、`agent_run_events`、`storage_objects`（SHA-256 去重 + TTL + `056` 配额）、`V25 timebases`、`index_vectors` + 双后端 ANN
**Testing**: `pytest tests/unit tests/contract`；四门 `scripts/dispatch_fingerprint.py --check`、`scripts/check_session_architecture.py --check --tree WORKTREE`、`scripts/check_i18n.py --check`、`bash scripts/check-secrets.sh`；真实长片与 20–30 例模糊 OCR GT 对照门
**Target Platform**: Linux / macOS 本地开发机 & `docker compose` 容器化多副本部署（华为云 ECS + RDS PG + OBS）
**Project Type**: 后端 Agent 工具引擎 + 感知/暗房库 + 检索层 + 零构建工作台前端（`src/panoptes/`、`web/`、`tests/`）
**Performance Goals**: 单视频并发读窗口 3–4 路、工作活跃上下文稳控 **≤128K tokens**（软阈值 ≤256K）、物理 `L_phys` 单次硬上限 4s、ANN 检索消除 `20000` 静默截断（实测墙钟/提升率统一在 GT 采集前标 `provisional`）
**Constraints**: ① 严守 `fixed_prompt_tool_sequence` 门禁（`_system_prompt` 不写顺序 SOP）；② 严禁新增 `*Planner`/`*Writer`/第二执行循环；③ 单视频活跃基础工具 **≤15**；④ 禁累计输入 Token 硬停（`054 FR-008`）；⑤ 禁人脸恢复与生物特征识别；⑥ 禁 `neural_visual_aid` 越级覆盖原生观测或入测量/ReID；⑦ 所有新串中英双语 & 跨租户同形 404
**Scale/Scope**: 30–120 分钟单路 / N×30 分钟多路视频，≥25,000 帧向量条目检索无截断；6 US / 28 FR / 9 SC / 42 Tasks；预计修改约 18 个既有文件、新建约 6 个模块与 6 组测试

---

## Constitution Check

*GATE: Pre-Design & Post-Design Evaluation against [Constitution v1.6.0](../../.specify/memory/constitution.md) + [specs/_registry/README.md](../_registry/README.md).*

| 原则 | 门禁要求 | `059` 满足机制（FR/Contract 证据） | 判定 |
|---|---|---|---|
| **I 证据链优先** | 三元组结论、重叠≠接触、测量优先模型 | `measure_geometry_window` 基于像素/单应做定量测量；`darkroom` 产出仅辅助读图不覆写测量与原图核验；书签回看建立正式 `refines` 边（FR-009, FR-011, FR-023） | **PASS** |
| **II 免费信号先行** | L0 零 Token 100% 覆盖先行 | L0 增量扩展长跨度 SSIM 静态变化 + 声学能量 + CUSUM/BOCPD，全片零模型开销先于视觉工具调用（FR-013, FR-017） | **PASS** |
| **III 分层模型 & 隐私** | 判别式测量 vs 通用语义；严禁生物特征建库 | `measure_geometry_window`、`Track-Following` CSRT、MAP `L_phys` 全归确定性局部运算；明文禁止人脸恢复模型（GFPGAN/CodeFormer 等）与人脸生物特征比对（FR-022） | **PASS** |
| **IV 双语完备** | 所有用户可见串/错误/描述 zh/en 同步 | 工具契约、错误码（`metric_uncalibrated`/`sr_model_unavailable`）、前端徽章成对新增，`check_i18n missing=0`（FR-025, SC-009） | **PASS** |
| **V 诚实降级** | 失败不装成功、缺标定不编造 | 无标定返 `metric_valid=False`；极远景 $2\sigma_d/d > 0.35$ 拒米制；缺音轨/ASR/超分权重返三态与显式不可用码；低位移码流短路明示（FR-009, FR-013, FR-021, FR-022） | **PASS** |
| **VI 对照组与回归** | P1 对照窗、提示词版本化、无独立 GT 不宣称准确率 | `motion_map` P1 强制插入 2 随机未命中 + 1 命中对照窗；`eyes@reverse` / `darkroom` 提示词版本化；`L_neural` 先过 20–30 例真实对比 GT 方默认开；未标 GT 前全标 `provisional`（FR-017, FR-022） | **PASS** |
| **VII 场景包边界** | 域差异只进 packs | 侦查原语、`mark_moment`、暗房与物理测距保持100% 领域中立（SD 切片门仅看图像像素分辨率阈值，不硬编码领域词汇） | **PASS** |
| **VIII 凭证纪律** | 无明文密钥 | 全新增模块零触碰 API Key / DB 密钥落日志；`check-secrets.sh` 0 命中（SC-009） | **PASS** |
| **IX 不以阶段拒绝任务** | 不靠阶段/档位拒只读观测、不建第二入口 | 工具统一在单一对话 Harness 暴露，受明确预算/灰度开关透明门控与替代提示，不以意图拒绝深挖（FR-002, FR-028） | **PASS** |
| **X 唯一执行循环** | 不分裂执行循环、遵守门禁基线 | 零 `*Planner`/`*Writer`/第二主循环；`_system_prompt` 禁用 SOP 顺序词过 `fixed_prompt_tool_sequence`；EIG 只进只读 `PlanningRail`；`dispatch_fingerprint` 保持零改，`_make_tools`/`_system_prompt` 显式评审入 `043` baseline（FR-006, FR-018, SC-009） | **PASS** |
| **XI 记忆与时间线** | 多层上下文权威、L4 逐出、纠错撤回因果传播 | L0–L4 分层 + `segment_context(unmount)` 真正卸载出活跃消息窗 + `recall_observation` 接 DB 跨轮恢复 + `withdrawn` 触发信念细胞熵重置 + `WorkingSet.bookmarks=()` 向后兼容（FR-010, FR-012, FR-015, FR-019） | **PASS** |
| **XII 轨迹单一事实源** | 041 唯一追加账本、取消/失败留账 | 挂载卸载绝不删 041 历史；所有新行为/暗房/挂载动作预先入白名单 `run_events.EVENT_TYPES`（FR-015, FR-024） | **PASS** |
| **技术栈约束** | Python/FastAPI/PG+SQLite/零构建前端 | 兼容 SQLite（单机 FAISS）与 PG（`056` `pgvector` 多副本 + `RESUME_LEADER`）；前端保持零构建 JS；不引入违宪技术栈（FR-014, FR-016, FR-026） | **PASS** |
| **性能与成本双记** | 模型与本地 CPU/解码/存储同时入账、无累计 Token 硬顶 | 逐帧/CSRT/倒放/暗房全走 `_record_local_work` 记账 + 超时限流；只控单次请求上下文窗口水位于 128K，严守 `054 FR-008` 不设累计 Token 硬上限（FR-015, FR-020） | **PASS** |
| **媒体与时基校准** | `pts_us` `TimeBase` 唯一校准 | `frame_step=1` / 倒放 / `Track-Following Zoom` / 多帧融合统一消费 `056` 三源实测 `TimeBase` 与 `SourceFrameLocator`（FR-003） | **PASS** |
| **Registry 注册表** | 先登记后落目录、迁移槽不冲突 | 已于 `specs/_registry/README.md` 登记 `059` 及三项新术语；零新迁移槽（保留 `V38` 空闲） | **PASS** |

**Post-Design Gate 结论**：**16 项全 PASS**，无宪法冲突或 Complexity Tracking 例外项；所有受 `check_session_architecture.py` 指纹保护的符号变更仅限 `_make_tools` / `_system_prompt`（及必要时的 `HarnessRuntime.run`），提交前强制以 `count_growth=0` 显式评审更新 `specs/043-unified-investigation-session/contracts/architecture-baseline.json`。

---

## Project Structure

### Documentation (`specs/059-video-inspection-primitives/`)

```text
specs/059-video-inspection-primitives/
├── spec.md                                   # 规格（6 US / 28 FR / 9 SC）
├── checklists/requirements.md                # 规格质检清单（100% PASS）
├── plan.md                                   # 本文件（Constitution Check 16 项 PASS）
├── research.md                               # Phase 0：R1–R11 代码级核查 + U1–U4 未决项
├── data-model.md                             # Phase 1：零新迁移扩展模型 + <=15 工具清单 + 存储配额治理
├── quickstart.md                             # Phase 1：Wave 1–4 验证命令与门禁检查清单
├── contracts/
│   ├── visual-primitives.schema.json         # 工具参数 / Bookmark / Geometry / Darkroom JSON Schema
│   └── tool-surface-and-verifier.md          # 门禁 / 裁判 / 阶梯 / 缓存 / 运维收敛规范
└── tasks.md                                  # Phase 2：42 项分波次 executable 任务（T001–T042）
```

### Source Code (repository root)

```text
src/panoptes/
├── darkroom/                                 # [NEW] US6：数字暗房（diagnose / l_phys / l_neural_gate / pipeline）
├── media/
│   ├── frames.py                             # [MOD] US1：TimeBase 对齐顺序 grab/retrieve frame_step>=1 + 等弧长接口
│   └── frame_cache.py                        # [MOD] US1/US6：order/frame_step/enhance 缓存键扩展 & darkroom 族隔离
├── signals/
│   └── frame_diff.py                         # [MOD] US4/US5：长跨度静态结构 SSIM 差分 + 双边 CUSUM / BOCPD
├── perception/
│   └── geometry.py                           # [MOD] US2：一阶 Jacobian 单应不确定度 σ_d 传递
├── retrieval/
│   ├── vector_backend.py                     # [NEW] US4：双后端 ANN 抽象（SQLite-FAISS/sqlite-vec vs PG-pgvector）
│   └── search.py                             # [MOD] US4：去 20000 静默截断，切双后端与租户窄过滤
├── agent/
│   ├── roi_tracker.py                        # [NEW] US2：1€ Filter 轨迹平滑 + 双目标并集 + CSRT/光流兜底跟踪
│   ├── roi_focus.py                          # [MOD] US2：TimeBase 对齐 + SD 切片限制 + 对接 roi_tracker
│   ├── eyes.py                               # [MOD] US1/US5：去 adaptive_dedup fps 暗降 + frame_step/reverse + 静态保底等弧长 + P1 对照窗 + OSD/分屏锚
│   ├── eyes_tools.py                         # [MOD] US1/US2/US3：roi_hint / evidence_payload 对齐新原语与 purpose="verify"
│   ├── effort.py                             # [MOD] US6：classify_evidence_tier 降权 neural_visual_aid 防越级覆盖
│   ├── run_events.py                         # [MOD] Global：EVENT_TYPES / SAFE_PAYLOAD_KEYS 白名单增补
│   ├── agent_runtime.py                      # [MOD] All：tool 白名单<=15 / measure_gap修video_id / inspect_video_window(bookmark_id) / mark_moment / measure_geometry_window / segment_context / 声明式 _system_prompt / _record_local_work
│   ├── tools/
│   │   ├── geometry_tool.py                  # [NEW] US2：measure_geometry_window 工具封装
│   │   └── detect.py                         # [MOD] US2：双写 bbox_xywh + bbox_xyxy；SD 切片红线
│   ├── harness/
│   │   ├── specs.py                          # [MOD] All：TOOL_SPECS / ROLE_TOOLS 对齐
│   │   ├── visual_working_memory.py          # [MOD] US3/US4/US5：[OPEN BOOKMARKS] 焦点投影 + segment unmount + 撤回熵重置
│   │   └── rails/
│   │       ├── planning_rail.py              # [MOD] US5：只读 EIG/拟阵 + 相关折减 SPRT 信号投影
│   │       └── subagent_rail.py              # [MOD] US4：取消 0.5 几何衰减改显式分片配额
│   └── session/
│       ├── state.py                          # [MOD] US3：WorkingSet.bookmarks: tuple[VisualBookmark, ...] = ()
│       ├── runtime.py                        # [MOD] US1/US3：_PARALLEL_READ_TOOLS（隔离 mark_moment）、DB recall_observation、reverse/darkroom _review_payloads 兼容、M-3 refines 边
│       ├── verify.py                         # [MOD] US1/US6：规范正序帧 + raw_frames 锚定校验
│       └── store.py / storage_archive.py     # [MOD] US3：关键帧 SHA-256 去重进 storage_objects + TTL + 056 配额预检
├── catalog/long_video.py & stages.py         # [MOD] US4：接异步编译 + 056 分布式锁 + L0 音频/静态汇总進 MacroSpine
├── capabilities/catalog.py & interfaces/parity.py # [MOD] Global：目录与 057 MCP 对等矩阵同步
├── platform/config.py & migrations.py        # [MOD] Global：6 个 PANOPTES_* 特性开关（零新迁移槽 DDL）
├── i18n/strings.py                           # [MOD] Global：中英双语新增键值
web/app/reasoning-workbench.js                # [MOD] Global：[REV] 倒放徽章、RAW vs ENHANCED 辅助标、Bookmark 锚点
tests/
├── unit/test_inspection_primitives_059.py    # [NEW] US1/US2/US3 契约/门禁/逐帧/倒放/1€ Filter/Jacobian/Bookmark
├── unit/test_context_ann_math_059.py         # [NEW] US4/US5 分层卸载/双后端 ANN/静态与声学 L0/SPRT 折减/熵重置
├── unit/test_darkroom_059.py                 # [NEW] US6 L_phys 低位移短路/超时/降权/宪法 III 红线
└── integration/test_verifier_and_db_059.py   # [NEW] Cross：verify.py 正序原帧核验、跨轮 DB recall、跨租户 404
```

## Complexity Tracking

> 无宪法违反项，本表保持为空（零新增执行循环、零新 DB 迁移槽、零 `*Planner`/`*Writer`、单视频常驻工具 ≤15）。

| Violation | Why Needed | Simpler Alternative Rejected Because |
|---|---|---|
| （无） | — | — |
