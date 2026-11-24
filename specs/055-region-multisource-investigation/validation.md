# Validation: 055 区域多路视频联合勘查与异常融合

**Date**: 2026-11-24 | **Status**: 离线实现与门禁完成（63/65 任务，T031/T059 BLOCKED）· 真实网关基线/T096 **BLOCKED** · 质量指标全 `provisional`
**Spec**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md) | **Tasks**: [tasks.md](tasks.md)

> 诚实纪律（宪法 V/VI）：fixture/离线测试通过 **不等于** 真实多机位召回结论；独立 GT 采标完成前所有准确率指标 `provisional`；跨源候选恒非身份（`calibrated=False`，omni_v1 非 re-ID 空间）。

## 1. 门禁状态（每次合并前）

| 门 | 结果 | 证据 |
|---|---|---|
| 分发指纹 | ✅ **OK `dbc4c5f95a060fe5` 不变** | core.handle_turn/loop.dispatch/intent_rules git 验证未动；新能力以工具/策略/知识进入 |
| 架构门禁 WORKTREE | ✅ **OK**（163 文件，wiring 8/8，count_growth=0，unexpected_findings=0） | 受指纹符号（_make_tools/mount_agent_api/EVENT_TYPES）加法变化经**显式评审 baseline**（043 architecture-baseline.json reviewed_fingerprint_changes 4 条 055 条目）；region_fusion/region_timeline 经 T047 接线脱离 wiring_gap |
| 双语 i18n | ✅ **missing=0**（697+ 键，1540+ 对） | 后端 STRINGS + 前端 registerDict 成对 |
| 密钥扫描 | ⚠️ 1 处**预存误报**（非 055） | `test_parallel_verifier_054.py:323` 函数名 `topk_` 子串匹配 `pk_` 模式，HEAD 逐字存在、工作树零 diff；055 新增 0 命中 |
| ruff | ✅ 改动文件全过 | |

## 2. 逐 US 离线验证证据

| US | 交付 | 测试证据 |
|---|---|---|
| US1 入口与继承 | chat `video_ids[]` 集合继承（context_video_ids）；三分支 N>1 capability_gap（消除静默取首段）；前端多附件 ≤8 路（多选/拖拽/逐路移除/上传循环/超限提示） | test_chat_multisource.py 5 passed；test_chat_multisource_session.py 1 passed（4 路→同会话→区域投影源计数=4→继承→缩窄=2）；前端浏览器实测多附件/单视频不回归 |
| US2 真实跨源子勘查 | investigate_source 去桩：扁平→NextSourceRequest 适配；_make_child_investigation_provider 经同一会话内核（独立 transport 防父 LoopThread 死锁）；parent_graph 真实 merge_source_graph；子成本投影父六键契约；partial 双语 failure_reason；缺 provider 诚实 failed_ranges | test_investigate_source_real.py 9 passed；test_cross_source_child.py 1 passed（041 父子/root 链接、子真实 inspect_video_window 轨迹、父图并轨含 B 路观察、子命题非 confirmed/body_eligible=False、子账本独立） |
| US3 有界并行+自动融合 | A4 for-each→Semaphore(max_parallel_children) 有界 gather（medium=1/high=2/max=4）+失败隔离+排队审计；每源 effort 分桶+成本双账（未知 null）；compose_dossier 后自动 fuse_region_events 落 V35+region_dossier；frame_cache 七项指纹+命中声明 | test_region_parallel_budget.py 20 passed；-k investigation/dossier/effort 53 passed 零回归 |
| US4 区域元数据+时钟 | regions_api 18 端点（组/机位/拓扑边/标定/reachability/时间线/案卷/fuse）；墙钟时间线三态（未知≠0，±60s）；修正→stale 传播；前端 region.html 登记页 | test_region_clock.py 14 passed；test_regions_api.py 19 passed（含 fuse 真实零模型融合+案卷 schema） |
| US5 融合与案卷 | region_fusion.py 确定性归约器（零模型，model_calls=0）：机位内去重+跨机位墙钟重叠+拓扑门控+独立性计数+confirmed 证据门+缺三元组只进局限；build_region_dossier 双语八段；接进 chat region_dossier_summary + /fuse + A4 自动融合 | test_region_fusion.py 33 passed；test_region_fusion_e2e.py 6 passed（V35 落库 round-trip+双收窄+可追溯率 100%） |
| US6 候选+检索/记忆 | reid_compare 跨源模式（恒候选非身份/calibrated=False/缺向量 skipped）；memory_recall 会话工具（代际门 fail-closed+撤回过滤+出处）；撤回传播到融合事件 stale；检索 camera/site 过滤+写侧元数据修复+回填 | test_reid_candidate.py 7 passed；test_memory_recall_tool.py 12 passed；test_retrieval_region_filter.py 15 passed；-k retrieval/search/indexer 87 passed 零回归 |
| US7 GT+评测 | 多机位独立双标 GT 协议+登记表（blocked 诚实）；provisional 门禁（score_region_fusion 拒绝未认证分数）；三臂融合对照（结构计数 provisional）；eval_region_baseline.py 基线脚本 | test_region_gt_registry.py 11 passed；test_region_compare.py 2 passed |
| 父上下文有界 | build_dossier_view 条目上限恒定（假设≤6/句柄有界），不随源数×时长膨胀；无原始帧/全量快照 | test_region_context_bounded.py 3 passed |

## 3. BLOCKED（诚实，需真实网关+素材）

- **T031 N×30min 真实网关基线**：`scripts/eval_region_baseline.py` 就绪（并行臂 effort 投影 + medium 串行对照臂 + 墙钟/调用/token/CPU秒/逐源覆盖/融合计数建账 + provisional + 调参声明）。真实预跑 **BLOCKED exit 2**（`sources_lt_4`）；`real_model_run=false`、`quality_conclusion=null`，**无伪造数字**。SC-003 提速≥1.5× 仅 provisional 参考（两档预算不同，非同预算加速结论）。**素材核实（var/platform.db，2026-11-24）**：无任一用户拥有 ≥4 路且 ≥1 路 ≥1800s 的注册素材——LTA 语料用户（u_aea06b77…）575 路但最长 **1799.94s**（恰低于 1800s long_30m 阈值，属 long 桶）；另一用户仅 1 路 5565s 影片。若用户授权真实网关实跑，可以 LTA ≥4 路（`--min-long-s 1799`）跑近 30min long 桶基线，但非严格 SC-003 long_30m 口径，须如实声明。
- **T059 T096 混合源重跑**：需真实网关 + road+rail 混合素材；离线 fixture 只验机制，不作验收通过声明。033 validation.md:381/458 不通过记录待真实重跑替换。
- **多机位独立 GT 采标**：registry.json 三槽位全 `blocked`；事件级 P/R/每分钟误报/去重正确率/跨源关联命中待独立人工双标（gold 必须独立，自产只作回归）。

## 4. 已知边界（不宣称）

- 跨源外观候选 `calibrated=False`（omni_v1 非 re-ID 空间，040 实测余弦中位 0.887–0.919 高于 0.6 阈值）；专用 ReID 权重/标定属 045 Wing A 后续。
- 融合测量轨 occupancy 是**估计值非精确人数**，逐机位分位数分级，**不跨机位求和/比较 level**。
- 未知时钟对齐源对**不跨机位合并**（仅候选重叠陈述）；缺拓扑边→reachability unknown（非 rejected）。
- 047 五级上下文冷建档复用为软依赖，055 只宣称同指纹帧缓存复用，不宣称跨问题零重算冷建档。
- mock 下子成功路径终态 partial（复核/wrap-up 调用未脚本化）；真实网关下复核正常。
- 并发实测峰值可能低于 effort 上限（HarnessRuntime agent_concurrency=2 信号量）；报告记录实测峰值不外推。

## 5. 预存失败归因（非 055，零归因本变更）

全量 `tests/unit tests/contract` 收口剩 **5 失败，均预存/环境性**：
- `test_memory_limit_reports_honest_failure`（unit+contract ×2）：macOS RLIMIT_AS 语义，期望 memory_limit 实得 timeout；providers/ git 未改，环境性。
- `test_focus_honours_requested_frame_count`：053 T020 roi_too_large 预存（054 validation 已录）。
- `test_snapshot_report_artifact_feedback_and_release`：reasoning report schema 额外字段预存（054 已录）。
- `test_repository_baseline_is_real_and_default_gate_passes`：HEAD vs WORKTREE baseline 断言（提交后消解）。
- 密钥扫描 `topk_` 误报（§1）。

**055 曾引入并已修复的回归**：`test_kv_cache_and_budget_054.py::test_single_video_tool_scoping_trims_irrelevant_tools`——US6 初把 `memory_recall` 加入 base keep，单视频工具线缆 9505 > 054 KV-cache 阈值 8845。修复：`memory_recall` 收窄到多视频会话 keep（跨视频记忆工具本色，与 investigate_source/reid_compare 同口径），单视频记忆仍经 GET `/api/agent/memory/search` 可达；修后该测试转绿，055 测试集 162 全绿。

## 6. 收口状态

**离线实现完成 63/65**（T031 真实基线 / T059 T096 BLOCKED 待网关+素材；T061–T064 Polish 完成）。
- T061 全门禁：dispatch `dbc4c5f9` 不变 / 架构 WORKTREE OK（163 文件 wiring 8/8 count_growth=0）/ i18n missing=0（697 键 1544 对）/ 密钥 0 新增命中 / 055 测试集 162 全绿 / 全量剩 5 预存失败。
- T062 文档：AGENTS.md 055 节已加（真实状态+BLOCKED+不得宣称）。
- T063 注册表：055 状态更新「离线实现与门禁完成」+ 变更日志。
- T064 本文件收口。
- **待用户实跑**：T031 N×30min 真实基线（≥4 路≥1800s 素材+网关，`scripts/eval_region_baseline.py` 就绪）、T059 T096 混合源重跑（网关+road+rail 素材）、多机位独立 GT 采标。