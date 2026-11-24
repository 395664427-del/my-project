# Quickstart 验证指引: 055 区域多路视频联合勘查

**Feature**: 055 | **依据**: [spec.md](spec.md) US1–US7 / [plan.md](plan.md) / [research.md](research.md) / [data-model.md](data-model.md) / [contracts/](contracts/)
**性质**: 端到端验证/运行指引（实现细节在 tasks.md 与实现阶段）。质量指标在独立多机位 GT 前一律 `provisional`（宪法 VI）。

## 0. 前置

- Python 3.11+，`.venv` 已装依赖；ffmpeg/ffprobe 可用；YOLOX 权重经 `scripts/fetch_smallmodel.sh`（测量轨）。
- 模型网关：异构双档案（fast≠strong，HEAD e0333a6：fast=deepseek-v4.1-flash / strong=glm-5.3-flash）使真实独立复核可用；单档案诚实 partial。
- 本机启动须带 SSRF 白名单（024）：`PANOPTES_MODEL_URL_ALLOWED_HOSTS=<网关主机>`，否则 ReAct 回退。
- 素材：用户 `videoTest` 22 路 LTA 30min + 15min 4K；T096 混合源（road+rail）；合成双路同事件 fixture。
- **密钥纪律**：不读取/打印 `.env`、`var/*.key`、`credentials/`；模型 Key 仅运行时内存。

## 1. 离线门禁（每次合并前，FR-031/SC-009）

```bash
ruff check src tests
.venv/bin/python -m pytest tests/unit -q
.venv/bin/python scripts/dispatch_fingerprint.py --check        # 分发指纹不变，退出 0
.venv/bin/python scripts/check_session_architecture.py --check  # count_growth=0，无第二 Writer/RunStore
.venv/bin/python scripts/check_i18n.py --check                  # missing=0
bash scripts/check-secrets.sh                                   # 0 命中
# 改平台/任务/存储后：
.venv/bin/python -m pytest tests/integration tests/contract -q
python web/tools/smoke.py
```
**期望**：全绿。融合归约器/子会话接线不得触碰 `core.handle_turn`/`loop.dispatch` 冻结符号；不得声明第二权威 Writer/RunStore（架构门禁 `66-80` 会拦）。baseline 更新须显式评审。

## 2. US1 多视频入口与会话继承（P1·MVP）

**独立测试**（契约 `tests/contract/test_chat_multisource.py`）：
```bash
.venv/bin/python -m pytest tests/contract/test_chat_multisource.py -q
```
- 附 4 路本人视频（2 短+2 长）问区域问题 → 会话 `scope.source_ids` 含 4 源，回答逐源覆盖声明。
- 追问无附件 → 继承 4 路集合（`context_video_ids`）；缩到 2 路 → 同会话更新 scope；换无交集新集 → 旧绑定解除 + 失效帧覆盖清空 + 根问题归档（046 FR-006）。
- 提交 10 路 → 前 8 执行，其余 2 路显式「未提交」声明（`unsubmitted_sources`），不静默丢弃。
- monitoring + N 路 + 逐源 zones → 逐源 fan-out（每源本路参数）；缺 zones 源 → `capability_gap`；**断言不再取首段**。
- 混入他人/不存在 ID → 同形 404。

**前端冒烟**：`web/app/views/chat.js` 多选上传（fileInput multiple）→ 一次附 ≤8 路；effort 选择器随请求发送。

## 3. US2 真实跨源子勘查（P1·MVP）

**独立测试**（`tests/integration/test_cross_source_child.py`，本地 HTTP 模拟模型 + 2 路真实视频）：
```bash
.venv/bin/python -m pytest tests/integration/test_cross_source_child.py -q
```
- 父观察 A 路产方向线索 → `investigate_source(B, t±Δ, 子问题)` → 子调查**真实工具轨迹**（非 4 帧桩）+ 覆盖增量；轨迹含父子链接（`parent_investigation_id`/`parent_invocation_id`）。
- 子结论合入父图初始 `suspected/body_eligible=False`；经四层复核晋升；合并态 `agree/conflict/insufficient_evidence`，冲突双方保留。
- 越权源 → 同形 404（`scope_denied`）；父剩余不足 → 执行前拒绝（`subagent_budget_exhausted` 429）；子失败 → `failed_ranges` 进区域覆盖缺口。
- 子预算 ≤ 父剩余×0.5；token 上限按比缩放；父子成本逐调用隔离无串账（051 contextvar）。
- 跨源借框（A 路 track_id 裁 B 路）→ `handle_source_mismatch` 拒绝。

**断言去桩**：`agent_runtime.py:5115-5120` 不再返回 `evidence_graph=None`；`merge_source_graph` 真实执行（parent_graph 非 None）；`multi_reply` 生产有赋值且经 `_coerce_turn_result` 透传。

## 4. US3 有界并行与 N×30min 基线（P1）

**单测**（`tests/unit/`）：并发投影 `max_parallel_children`（medium=1/high=2/max=4）；实际并发 ≤ 投影上限；成本无串账。

**真实基线**（`scripts/eval_region_baseline.py`，需网关，`provisional`）：
```bash
.venv/bin/python scripts/eval_region_baseline.py --sources 4 --min-duration 1800 --effort high --compare serial
```
- 4 路含 ≥1 路 ≥1800s，high 档实跑：实际并发 ≤ 投影上限、排队位置可审计；逐源六分区覆盖完整；父+子成本双账（calls/token/CPU 秒/墙钟），未知维度 null。
- 墙钟 ≤ 投影预算；对串行提速 ≥1.5×（`provisional`，真实网关实测）。
- 同素材重跑指纹匹配 → 帧缓存/分段索引复用命中声明（`CacheLookup.status=match/fingerprint_match`）；**不宣称冷建档零重算复用（属 047）**。
- 结果落 `specs/055/validation.md`（基线表 + 串行对照 + 覆盖分项）。**blocked 诚实**：缺网关/素材时标 BLOCKED，不伪造数字。

## 5. US4 区域元数据与时钟对齐（P2）

**单测**（`tests/unit/test_region_clock.py`）+ **契约**（`tests/contract/test_regions_api.py`）：
```bash
.venv/bin/python -m pytest tests/unit/test_region_clock.py tests/contract/test_regions_api.py -q
```
- 4 路带 capture_time → 墙钟时间线三口径误差 <0.1s（SC-004）；每条带源相机/本路时刻/墙钟时刻。
- 1 路缺元数据 → `alignment=unknown`、±60s 扩窗、显式「未做墙钟对齐」，**零伪造偏移 0**。
- 登记 A→B 通行 8s 边 → reachability `possible/rejected/unknown` + trace；未登记拓扑 → unknown（非 rejected）。
- 修正偏移/拓扑 → 依赖结论 `stale=true, version+1`，零重解码重算。
- 区域组/边/标定 CRUD 双收窄 404；unknown 标定 offset_s 非 null → 422。

## 6. US5 区域融合与案卷（P2）

**单测**（`tests/unit/test_region_fusion.py`，确定性 fixture 门）：
```bash
.venv/bin/python -m pytest tests/unit/test_region_fusion.py -q
```
- 合成双路同事件（同 subject_key、墙钟重叠、拓扑可达）→ 1 融合事件 + 独立佐证计数=2；状态按证据门。
- 双路独立事件 → 不合并；一路是另一路副本（同 content_hash/独立组）→ 佐证计数=1 + 非独立声明。
- 缺三元组事件 → 只进局限不进正文（`body_eligible=false`）。
- 未知对齐源对 → 仅候选重叠陈述，禁 confirmed；跨机位 occupancy **不求和**、level **不跨机位比较**。
- 归约器 `model_calls=0`（零模型调用）。

**集成**：区域案卷含墙钟时间线/融合事件/跨源候选/逐源六分区覆盖/区域缺口/未解释时段/局限/成本双账，中英双语完整；每条融合事件可回溯源相机+帧区间+测量/原话（SC-006 可追溯率 100%）。前端 `web/dossier.html` 区域视图走 202+轮询（非 120s 同步）。

## 7. US6 跨源候选与检索/记忆（P3）

```bash
.venv/bin/python -m pytest tests/unit/test_reid_candidate.py tests/contract/test_retrieval_region_filter.py -q
```
- 双路外观记录+向量 → 余弦≥0.6 且拓扑可达 → 候选（`candidate_only=True/identity_claim=False/calibrated=False`）；缺向量 → `skipped/embedding_unusable`（不当「不像」）。
- 按 site_id 检索只返回本区域视频（双收窄）；ingest 路径不再写空元数据；历史回填后过滤有效。
- `memory_recall` 会话工具：代际门 fail-closed（携带真实 index_version）+ 撤回过滤；撤回某跨源结论 → 后续检索/勘查/报告标 stale。

## 8. US7 多机位 GT 与评测闭环（P3）

- GT 登记表（`specs/055/gt/`）：blocked 槽位诚实；独立双标协议（事件 P/R、每分钟误报、时间对齐误差、去重正确率、跨源关联命中）。
- 评测跑者产出「区域融合 vs 逐源独立 vs 无融合基线」对照表（复用 `eval/investigation/` 骨架）。
- **T096 混合源重跑**（road+rail）：公路子事件存在、铁路事件不重复、合并态正确；留 receipt（`docs/upgrade-v2/evidence/acceptance/`）。
- GT 前所有准确率指标 `provisional`，无达标宣称；gold 必须独立（自产只作回归）。

## 9. 父上下文有界（SC-007，跨 US）

- N=8×30min 连续 ≥5 轮追问：父上下文常驻载荷固定上限内（不随源数×时长线性膨胀）；历史原始帧残留 0。
- 子勘查独立 VWM processor + 缩小 token target；父只消费 `build_dossier_view` 投影（条目上限 6/6/8/12/6/12/8）；原始帧/全量 WorkingSet/CoverageCube 快照禁入父上下文。

## 10. 验收汇总

| SC | 验证入口 | 口径 |
|---|---|---|
| 001 入口统一 | §2 契约测试 | 100% 同会话；继承/缩窄/换片通过；不取首段 |
| 002 真实子勘查 | §3 集成 | 真实执行率 100%（无桩）；越权拦截 100%；初始 suspected 100% |
| 003 有界并行基线 | §4 真实跑 | 并发≤投影；墙钟≤预算；提速≥1.5× `provisional` |
| 004 时钟对齐 | §5 单测 | 三口径误差<0.1s；缺元数据 100% unknown |
| 005 融合正确性 | §6 fixture 门 | 去重/不合并/副本声明 100%（fixture）；真实 P/R `provisional` |
| 006 证据可追溯 | §6 集成 | 可追溯率 100%；缺三元组进正文率 0% |
| 007 父上下文有界 | §9 | 固定上限；原始帧残留 0 |
| 008 评测闭环 | §8 | T096 通过；GT 登记表；provisional 纪律 |
| 009 门禁 | §1 | 指纹不变；count_growth=0；双语 missing=0；密钥 0 |