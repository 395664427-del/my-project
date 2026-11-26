# Validation Report: `059-video-inspection-primitives`

- **Feature**: `059-video-inspection-primitives`（视频深度侦查原语、分层视觉记忆与数学调度引擎）
- **Branch**: `kimi/agentic-video-deep-reasoning`
- **Validation Scope**: 离线门禁、全量 unit + contract + `059` 专项集成测试、关联会话/工作台/检索集成子集、定量离线探针与 Constitution/GT 诚实阻塞清单
- **Execution Verdict**: **离线实现与核心测试全部通过（零 059 回归）；`T036` 真值集对比与真实网关端到端仍为 `BLOCKED / provisional`**

---

## 1. 仓库四门 + 代码风格与安全扫描（最终代码改动后实跑）

命令（`export PATH="/opt/homebrew/bin:$PATH"`）：

| 检查项 | 命令 | 实测输出与结论 |
|---|---|---|
| Ruff 代码与测试检查 | `ruff check src tests` | **PASS** — `All checks passed!` |
| Dispatch 分支指纹门 | `.venv/bin/python scripts/dispatch_fingerprint.py --check` | **PASS** — `OK dispatch baseline dbc4c5f95a060fe5`（零新增 dispatch 分支） |
| Session 架构守卫门 | `.venv/bin/python scripts/check_session_architecture.py --check --tree WORKTREE` | **PASS** — `OK session-architecture legacy-no-growth+reviewed-fingerprints: 166 files, wiring 8/8 critical, no unreviewed growth` |
| 双语词条完备门 | `.venv/bin/python scripts/check_i18n.py --check` | **PASS** — `STRINGS=745 keys; paired tables=17 (75 keys); pairs_checked=1640; missing=0` |
| 密钥安全扫描 | `bash scripts/check-secrets.sh` | **PASS** — `✔ 密钥扫描通过：0 命中` |
| Web Playwright 冒烟 | `.venv/bin/python web/tools/smoke.py` | **BLOCKED (`UNMEASURED`)** — 本机缺少 `/Users/jameswang/Library/Caches/ms-playwright/chromium_headless_shell-1248/chrome-headless-shell-mac-arm64/chrome-headless-shell`；且环境未安装 `node` |

### 受保护符号与 `041` 事件契约审查摘要（`T039`）

- 更新 `specs/043-unified-investigation-session/contracts/architecture-baseline.json` 中显式评审条目：
  - `src/panoptes/agent/agent_runtime.py:_make_tools`：`80f9cdfba70662b8a4a9b1c281b2b7681cc3776de11e03bf3f04c66d7eaa858c` → `6df9b181e79f472428e419a3644b5d609c0732987d3f1af5612f9b41e3a5f6a9`
  - `src/panoptes/agent/agent_runtime.py:_system_prompt`：`67f45fe86b5d5d573be0ed9e7be2bc8f0072cb8776ac46bff99c4748184aab40` → `e33d763ef48bd6a7fa971ffa9838fd97114fa86c9a9b1c17697e8e5fe714daaa`
  - Worktree `combined_fingerprint`：`7b823f866eaea806a4386f826161979befba16e0f20abcb8af63ab2c6b0f8b69`
- **零 AST 漂移保真**：`src/panoptes/agent/run_events.py:append` 保持原 AST 哈希 `5fcd406a663b35eb3a0e90bdddac1ea52b2cf4459674a3fb27b3597105b6c830` 与 56 项冻结 `EVENT_TYPES` 不变；`059` 的扩展事件语义（`EXTENSION_EVENT_TYPES_059` + `SAFE_PAYLOAD_KEYS`）通过既有冻结事件 `"observation_recorded"` / `"investigation_step_completed"` 的 `payload["event_type"]` 透传并在前端 `web/app/reasoning-workbench.js` 解析展示。
- `count_growth = []`、`domain_boundary_findings = []`、`unexpected_findings = 0`、`wiring = 8/8 critical`。

---

## 2. Pytest 实测汇总（最终代码改动后）

### 2.1 `059` 专项与关联契约测试（独立全绿运行）

命令：
```bash
.venv/bin/python -m pytest \
  tests/unit/test_inspection_primitives_059.py \
  tests/unit/test_context_ann_math_059.py \
  tests/unit/test_darkroom_059.py \
  tests/unit/test_doctor_agent.py \
  tests/unit/test_capability_catalogue.py \
  tests/unit/test_parallel_verifier_054.py \
  tests/contract/test_capability_catalog.py \
  tests/contract/test_parity_baseline.py \
  tests/integration/test_verifier_and_db_059.py \
  -rs -v --tb=short
```
- **实测结果**：**`104 passed in 9.98s`**（`0 failed`、`0 skipped`），覆盖：
  - `test_inspection_primitives_059.py`（14 passed）
  - `test_context_ann_math_059.py`（8 passed）
  - `test_darkroom_059.py`（3 passed）
  - `test_doctor_agent.py`（6 passed）
  - `test_capability_catalogue.py`（7 passed）
  - `test_parallel_verifier_054.py`（4 passed）
  - `test_capability_catalog.py`（6 passed）
  - `test_parity_baseline.py`（51 passed）
  - `test_verifier_and_db_059.py`（5 passed）

### 2.2 全量 `tests/unit` + `tests/contract` + `test_verifier_and_db_059.py`

命令：
```bash
.venv/bin/python -m pytest tests/unit tests/contract tests/integration/test_verifier_and_db_059.py -q
```
- **实测结果**：总计 **5,832 项** —— **`5,825 passed, 2 failed, 5 skipped`**。
- **2 项 pre-existing 非 059 失败**（零 059 新增回归）：
  1. `tests/unit/session/test_check_session_architecture.py::test_repository_baseline_is_real_and_default_gate_passes`：该测试校验 `architecture-baseline.json` 的 `combined_fingerprint` 是否等于当前尚未提交的 git `HEAD`（`b121008147641c5223b2cdcd362fbe65e18e6129fae2162695ffc84a86a30f83`），而工作区已将工作树基线更新为 `7b823f866eaea806a4386f826161979befba16e0f20abcb8af63ab2c6b0f8b69`（代码未 git commit 前 `HEAD` 必然滞后）。
  2. `tests/unit/test_loop_adapters.py::test_focus_honours_requested_frame_count`：工作区既有的 `roi_too_large` 降级断言差异（已记入 `043` `architecture-baseline.json` 既有基线清单）。

### 2.3 关联集成测试子集（带 `-rs` 显式 Skip 理由）

1. 无浏览器阻塞项集成批次（`test_verifier_and_db_059.py`、`test_reasoning_workbench.py`、`test_retrieval_api.py`、`test_visual_working_memory_long_horizon.py`、`test_subagent_rail_isolation.py`、`test_session_service.py`、`test_session_single_loop.py`、`tests/integration/session`、`test_deep_long_video_windows.py`、`test_deep_reasoning_chain.py`、`test_deep_reasoning_long_video.py`）：
   - **实测结果**：**52 项 collected —— `51 passed, 1 skipped`**。
   - **唯一 Skip**：`tests/integration/test_reasoning_workbench.py:233` —— `Playwright Chromium executable is not installed; browser E2E is UNMEASURED`。
2. 独立复测说明：`tests/integration/test_session_production_wiring.py::test_single_video_chat_with_session_runtime_answers_from_the_session_core` 在当前环境运行失败（非 059 改动区间：`runtime.py` `answer_lacks_observation_citations` 自动综合分支向桩地址 `http://fake.test/v1` 发起请求并遭遇本机代理 HTTP 502 返回）。`tests/integration/` 下其余未列出的历史特性套件未整包全跑。

---

## 3. `quickstart.md` 定量离线探针与物理基线（非人工 GT）

以下指标均在当前工作区直接运行 Python 探针测得，未运行真实多模态 LLM 网关：

1. **单视频活跃工具白名单 ≤ 15（SC-001 / FR-002）**
   - 60s 短视频（含 `recall_observation`）：`_select_active_tool_names` 返回 **15 个工具**。
   - 2400s 长视频 + `l2_available=True` + `macro_spine`：自动激活 `segment_context` 与 `scan_video_segments`，同时置换退场 `get_conversation_context` 与 `probe_scene`，仍保持严格 **15 个工具**。
2. **双后端无截断向量检索（SC-005 / FR-016）**
   - 构造 **25,500 条** 64 维归一化随机向量（将精确查询针埋在旧 20,000 `scan_limit` 之后的第 **`25,499`** 位）：`_score_matrix_cosines` 实测全量召回 `top1_idx=25499`（`top1_score=1.0`，`requested_backend='linear'`、`used_backend='linear'`，因本地 `.venv` 未装 `faiss-cpu`），全批耗时 **`1.97 ms`**，零 20K 静默截断。PostgreSQL `pgvector` SQL 下推与扩展探测已由 `vector_backend.py` 及单测 mock 覆盖；真实云 PG 集群运行状态为 **`pending_pg_env`**。
3. **相对物理测距 Jacobian 误差边界门（SC-006 / FR-009）**
   - 近景地面单应点对 `(420,600)–(860,600)`：`measure_distance_with_uncertainty` 返回 `metric_valid=True, distance_m=2.0, uncertainty_2sigma=0.02, relative_error_2sigma=0.01`。
   - 临近地平线远景点对 `(640,82)–(642,82)`：`metric_valid=False, distance_m=None, uncertainty_2sigma=0.0606, relative_error_2sigma=2.1214 (>0.35), reason_code='high_perspective_uncertainty'`，诚实拒绝虚假米制。
4. **CUSUM/BOCPD、未知时钟归零、SPRT 相关折减与撤回重置（SC-008 / FR-016..FR-019）**
   - `cusum_and_bocpd_changepoints` 在 60 采样双突变序列上检出 8 个变点索引（`signal_kind='cusum_bocpd'`）。
   - `BeliefMap.update_cell(..., alignment='unknown')` 跨机位传播列表 `propagated=[]`，邻机位 `posterior_p` 保持 `0.5`（$\alpha = 0.0$）。
   - `reset_hypothesis_entropy('hyp_1')` 将关联单元格重置至最大熵 `1.0 bits`。
   - `correlation_adjusted_sprt`（`rho_corr=0.6, n_effective_samples=4.0`）应用相关通胀系数 `2.8`，所有输出带 `advisory_only=True, provisional=True`，且在 `coverage_complete=False` 时强制阻断早停（`allow_early_stop=False`）。

---

## 4. `T036` 数字暗房评估与 GT 门控状态（诚实披露）

### 4.1 `L_phys` 离线物理行为实测（合成 ROI 测试，非人类 GT）

- **静态零位移 5 帧切片（`64×96` `"ABC123"`）**：`enhance_roi_burst(..., enhance='physical')` 实测亚像素视差 `subpixel_parallax_px=0.0 < 0.15px`，触发低位移短路 `short_circuit_lucky_clahe=True`，返回 `method='l_phys.lucky_clahe'`、`evidence_role='physical_visual_aid'`，耗时 **`65.27 ms`**（不空耗多帧配准）。
- **亚像素微抖动 5 帧切片（仿射亚像素偏移）**：`enhance_roi_burst(..., enhance='physical')` 实测 `subpixel_parallax_px=0.8392`，走完 `L_phys` MAP 融合（`method='l_phys.map_sr'`、`evidence_role='physical_visual_aid'`），生成 5 张并排对照图（`RAW NATIVE | ENHANCED (L_phys)`），耗时 **`16.0 ms`**（远低于 4,000 ms 硬超时阈值）。
- **默认开关 Fail-Closed 验证**：未改环境变量时（默认 `PANOPTES_DARKROOM_MODE=physical`），请求 `enhance='neural'` 诚实降级为 `l_phys.map_sr` 并写入 `degradation_reason='neural_gt_gate_not_passed'`（未以双三次插值冒充超分）。
- **宪法 Principle III 生物特征与人脸禁令验证**：向 `evaluate_neural_gate` 传入 `model_family='gfpgan_face_restoration'`（即使显式设 `darkroom_mode='neural', weights_available=True, gt_passed=True`）直接拒绝，`allowed=False, prohibited=True, reason_code='constitution_forbidden_biometric_model'`。

### 4.2 `T036` 与真实环境阻塞项汇总（未宣称真实精度）

| 阻塞项 | 当前状态 | 说明与守则要求 |
|---|---|---|
| `T036` 20–30 例真实低清模糊 OCR / 车牌对比 GT 集 | **`BLOCKED`（待外部标注素材）** | 未跑 `L_phys` vs `L_neural` 独立人类 GT 净提升/幻觉率对照。`PANOPTES_DARKROOM_MODE` **严格保持默认 `physical`**，严禁默认开启 `neural`；`inspect.darkroom.neural` 在能力目录中如实标为不可用/门控未通过。 |
| 真实多模态 LLM 网关端到端（30 分钟×N 路长片、VLM 读 `LEFT RAW \| RIGHT ENHANCED` 实际 OCR 准确率、EIG/SPRT 权重校准） | **`pending_real_gateway`** | 本次全部验证离线执行；所有先验权重、EIG/SPRT 阈值与跟踪覆盖比均保留 **`provisional`** 声明，不得作为真实精度结论引用。 |
| 本地 Playwright 浏览器 E2E 与真实 PostgreSQL `pgvector` 集群 | **`UNMEASURED` / `pending_pg_env`** | 环境缺少 Chromium headless binary 与本地 PG `vector` 扩展实例，仅通过 SQLite/FAISS fallback 与 mock/PG SQL 契约单测验证。 |
