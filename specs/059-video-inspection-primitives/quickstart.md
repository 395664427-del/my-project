# Quickstart: 059 视频深度侦查原语、分层视觉记忆与数学调度引擎 — 验证指引

**Plan**: [plan.md](plan.md) | **Contracts**: [contracts/](contracts/) | **Data Model**: [data-model.md](data-model.md)
**纪律**: 每完成一个 Wave 必须跑全仓库四门与对应单测；涉及 `_make_tools`/`_system_prompt` 指纹变更必须在确认 `count_growth=0` 后显式评审写入 `043 architecture-baseline.json`；未过独立 GT 集前不得宣称准确率，指标一律标 `provisional`。

---

## 0. 仓库四门硬校验（每 Wave 必跑）

```bash
ruff check src tests
python scripts/dispatch_fingerprint.py --check          # 必须维持 dbc4c5f95a060fe5（零新调度分支）
python scripts/check_session_architecture.py --check --tree WORKTREE
python scripts/check_i18n.py --check                    # missing=0
bash scripts/check-secrets.sh                           # 0 命中
```

---

## 1. Wave 1 / US1 前置 · 工具契约与声明式提示词验证

```bash
pytest tests/unit/test_inspection_primitives_059.py -k "contract or prompt or measure_gap or fps" -q
```

**期望**：
- `TOOL_SPECS` / `inspect_video_window` 签名 / Schema 100% 对齐，显式 `fps=8.0` 在 ≥8s 窗保持 `pool_fps >= 8.0`；
- `measure_gap_window(video_id=vid_b)` 读 `vid_b` 而非 `eyes_video`，抽帧 >=2fps；
- `_select_active_tool_names` 对任意单视频时长返回值均 **<= 15**；
- `check_session_architecture.py --check --tree WORKTREE` 零 `fixed_prompt_tool_sequence`、零新增 `*Planner`/`*Writer`。

---

## 2. Wave 2 / US1–US3 · 真逐帧、倒放裁判安全、动态抠图、测距与书签

```bash
pytest tests/unit/test_inspection_primitives_059.py tests/integration/test_verifier_and_db_059.py -q
```

**期望**：
- VFR 流 `frame_step=1` 帧间隔对齐 `056 pts_us` `TimeBase`（误差 `< 0.05s`）；
- `order="reverse"` 返回逆序 `[REV]` 帧，而 `verify.py` 在 `review_payloads` 内读取规范正序帧，正确倒序因果不被误杀；
- `Track-Following Zoom`（`target_handle` + 无检测器 CSRT/LK 兜底）保持移动目标在视场内，标清 SD（宽 ≤720）禁止整帧 6×6 切片；
- `measure_geometry_window` 对无标定/远景高 Jacobian 误差严格置 `metric_valid=False`；
- 历史不含 `bookmarks` 的 `WorkingSet` 快照可正常反序列化；`mark_moment` 不在 `_PARALLEL_READ_TOOLS` 中；`inspect_video_window(bookmark_id=...)` 带 `purpose="verify"` 穿透 `M-3` 门并写入 `refines` 边；第 2 轮 `recall_observation` 命中 DB `observations` 且跨租户同形 404。

---

## 3. Wave 3 / US4–US5 · 1M 上下文挂载卸载、L0 双盲区、双后端 ANN 与数学边界

```bash
pytest tests/unit/test_context_ann_math_059.py -q
```

**期望**：
- L0 长跨度静态差分捕获遮挡期间遗留包裹；L0 声学/ASR 严格区分三态 `audio_present / audio_absent / asr_unavailable`；
- `segment_context(action="unmount")` 从后续请求移除卸载段（041 Trace 与 DB 完整保留）；单次请求活跃上下文 <= 128K（绝无累计输入 Token 硬熔断）；
- ≥25,000 向量条目在 SQLite（`faiss/linear`）与 PostgreSQL（`pgvector` 适配层）均无 20K 截断漏召回；
- `unknown` 跨机位时钟传播系数 `alpha == 0.0`；OSD 时钟锚点清晰输出；
- SPRT 启用相关折减且缺物理覆盖绝不否定停机；Claim `withdrawn` 触发信念细胞熵重置。

---

## 4. Wave 4 / US6 · 数字暗房（物理优先、条件神经与隐私/阶梯防线）

```bash
pytest tests/unit/test_darkroom_059.py -q
```

**期望**：
- 低亚像素位移流（`< 0.15px`）短路退回 `Lucky Frame + CLAHE`；微抖动多帧流执行 `L_phys` 无重影并在 4s 超时与 `_record_local_work` 内受控返回；
- `PANOPTES_DARKROOM_MODE=physical` 时请求 `enhance="neural"` 诚实返 `sr_model_unavailable`；人脸恢复插件加载直接被拒（宪法 III）；
- `classify_evidence_tier(tool="zoom", enhance="neural")` 返 `visual_aid`，`supersedes_lower_density` 绝不允许覆写原生 `l2_dense`/`l3_zoom`；测量/掩码/ReID 拒绝消费增强图；`verify.py` 以 `raw_frames` 为锚。
- *GT 门控*：未完成 20–30 例真实模糊 OCR/目标辨识独立 GT 净提升评测前，禁止将 `PANOPTES_DARKROOM_MODE` 默认值改为 `neural`。
