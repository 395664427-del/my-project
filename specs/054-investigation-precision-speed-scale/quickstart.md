# Quickstart: 054 勘查精准度、提速、零空转与 30 分钟+ 长视频修复 验证指南

**适用对象**: 执行编码与测试回归的 AI 模型或工程师  
**前置条件**: 本机 `.venv/bin/python` 可用；严禁读取/打印 `.env`、`var/*.key`、`api_key*`；严禁 `git add -A`。

验证分三层：**离线 TDD 单测（每批必跑）→ 仓库硬门禁（合并前必跑）→ 真实网关前后对照实跑（验收必跑）**。三层不可互相替代（宪法 V/VI）。

---

## 1. 离线确定性单测（逐批 TDD 验收）

每完成一个 User Story，立即运行对应新测试 + 相关既有测试：

```bash
# Foundational + US1（零空转死循环 + 无失忆折叠 + [NEG] 纠偏 + compression 同步）
.venv/bin/python -m pytest \
  tests/unit/test_invariants_054.py \
  tests/unit/test_spin_loop_and_vwm_054.py \
  tests/unit/test_budget_rail_unification_053.py \
  tests/unit/test_runtime_ergonomics_053.py -q

# US2（CoverageCube 瘦身 + detail="high" + zoom 归一化 ROI 容错）
.venv/bin/python -m pytest \
  tests/unit/test_workingset_and_vision_054.py \
  tests/unit/session/ -q

# US3（KV Cache 前缀恒等 + 工具裁剪 + ToolMessage 去 dossier_view + used 继承 + unknown_balance）
.venv/bin/python -m pytest \
  tests/unit/test_kv_cache_and_budget_054.py \
  tests/unit/session/test_stop_policy.py -q

# US4（并发裁判 + Top-K 防帧饥饿 + 诚实模糊句保护 + 裁判入 BudgetLedger）
.venv/bin/python -m pytest \
  tests/unit/test_parallel_verifier_054.py \
  tests/unit/session/test_evidence_synthesis_051.py -q

# US5（long_30m 分桶 + 分时段 L0 + 顺序接触表 + 长片门禁 + 分片并发粗筛工具）
.venv/bin/python -m pytest \
  tests/unit/test_long_video_scale_054.py -q
```

### 新增测试文件断言清单

| 测试文件 | 必验核心断言 |
|---|---|
| `tests/unit/test_invariants_054.py` | `HarnessBudget.max_input_tokens == 0`、`max_output_tokens == 0`；`_session_contract` `budget_limits.input_tokens is None`、`output_tokens is None`（**严禁设 token 硬上限**） |
| `tests/unit/test_spin_loop_and_vwm_054.py` | ① `BudgetExceeded` 后额外空转轮数 `== 0`；② `_fold_tool_message_text` 对真实 462 字含前导套话观测输出真实 `win=42.0-45.8s` 且保留目标关键词“外卖”；③ 10 条普通 `inspected` 观察 `pinned_negative_count == 0`；④ 折叠后 `WorkingSet.compression.applied is True` 且同 revision 不重复刷 `context_budget_folded` |
| `tests/unit/test_workingset_and_vision_054.py` | ① 50 条×32 帧观测写入 `WorkingSet` 后 `len(state_json) < 300 KB`、50 次写库总耗时 `< 3s`、历史旧快照 100% 兼容反序列化；② `>45s` `dense_frames(max_frames=24)` 维持 `detail="high"` 且单批载荷 `<= 7 MB`；③ 省略 `coordinate_space` 的 `[0..1]` `{x,y,w,h}` `zoom` 成功并标 `inferred=True`，越界/极小/≥92% 全画幅仍拒签且顶层透出 `roi_*` 错误码 |
| `tests/unit/test_kv_cache_and_budget_054.py` | ① 5 轮 ReAct `messages[0]` SHA-256 100% 恒等；② 单视频轮次注册工具数 `<= 16`、wire 描述较 `19,656` 字缩减 `>= 55%`，提及检索/联网/任务时按需放开；③ 成功 `_tool_response` 不再重复内嵌 `dossier_view`；④ 重入首步轻量索引无倒灌；⑤ 跨轮正确累加 `used`；⑥ 仅无限额维度 `None` 时 `StopPolicy` 不锁死重入 |
| `tests/unit/test_parallel_verifier_054.py` | ① 6 条命题并发 mock 0.3s 总耗时 `< 0.75s` 且归并顺序确定性一致、单条失败隔离；② 16 条观测下每条命题绑定 `<= 4` 条高相关观测、每窗裁判帧数 `>= 6`；③ 诚实模糊/看不清句在单模型下不触发 `not_independent` 重入，强否定仍保守；④ `verifier_judge` 真实消耗进入 `BudgetLedger` 且 `review_cost_proof()` 归因非空 |
| `tests/unit/test_long_video_scale_054.py` | ① `duration_bucket_for(1800.0) == "long_30m"` 且双处墙钟限额一致；② 1800s 合成信号前段强噪+1450s 局部突发必检出 1450s；③ 顺序接触表抽帧产物与时间戳精确一致；④ 1800s 提示词无短片规则冲突、单块 60s 细看不通过 `coarse_filtered_ok`；⑤ `scan_video_segments` 注册在 `TOOL_SPECS` 并经单环 041 Trace + `BudgetLedger` 记账 |

---

## 2. 仓库硬门禁（每次合批后必跑）

```bash
# 1. 全量单元 + 契约测试
.venv/bin/python -m pytest tests/unit tests/contract -q

# 2. 033 分发指纹门禁（必须保持 dbc4c5f95a060fe5 零漂移）
.venv/bin/python scripts/dispatch_fingerprint.py --check

# 3. 双语完备性门禁（必须 missing=0）
.venv/bin/python scripts/check_i18n.py

# 4. 043 架构与受指纹符号门禁（count_growth=0, unexpected_findings=[]）
.venv/bin/python scripts/check_session_architecture.py --check --tree WORKTREE

# 5. 代码规范检查（若环境已装 ruff）
ruff check src tests 2>/dev/null || true
```

> **若 `check_session_architecture.py` 报受指纹符号变更**：
> 仅当变动来自 `plan.md` 明确列出的最小接线（如 `agent_runtime.py:_make_tools`/`_system_prompt` 或 `harness/runtime.py:_build_agent`），确认 `unexpected_findings == []` 且 `count_growth == 0` 后，在 `specs/043-unified-investigation-session/contracts/architecture-baseline.json` 添加 `reviewed_fingerprint_changes` 评审记录并重新运行检查至通过。**严禁**修改 `core.py:handle_turn` 或 `loop/dispatch.py`。

---

## 3. 真实网关前后对照回归（SC-010 · `provisional`）

完成离线门禁后，**先重启本地平台服务加载新代码**，再用相同视频、提示词与 `effort=high` 复跑以下 5 个对照样本，直接对比 2026-11-21 / 2026-11-22 库内基线并写入 `validation.md`：

| 样片（库内已有） | 时长 | 2026-11-21/22 修复前基线（`var/platform.db`） | 修复后核对要点 |
|---|---:|---|---|
| `traffic_crosswalk_120s.mp4`（外卖骑手斜穿，`inv_58fe1b18`） | `120.0s` | 墙钟 `329.4s`（裁判串行 **`142.1s`**）、主循环空转 4 步、折叠丢“外卖”导致重入 | 裁判墙钟显著压降；无折叠失忆重入；一次检出外卖骑手与尾箱 |
| `station_platform_120s.mp4`（大件行李与赶车，`inv_eca450d5`） | `120.0s` | 墙钟 `299.5s`（裁判 `51.4s`）、输入 `662K`（主循环 `549K`）、`WorkingSet` `24.6MB`、`[NEG]=12`、0–86s 漏检 | `[NEG]=0`（非否定窗）；`WorkingSet` `< 2MB`；主循环输入显著下降；不漏前中段 |
| `stream.mp4`（行车记录仪，`inv_2f00f784`） | `31.0s` | 墙钟 `325.6s`（裁判 `61.7s`）、输入 **`814.7K`**（主循环 `657.7K`）、`WorkingSet` `25.8MB`、主循环幻觉“撞上本车” | 主循环输入大幅压缩；无折叠失忆幻觉；`zoom` 零 `roi_coordinate_space_mismatch` |
| `basketball_82s.mp4`（观众席前排红衣/手机，`inv_61dd6a5f`/`inv_6a9c6270`） | `82.5s` | 墙钟 `172–184s`、诚实说“画面模糊看不清”被 `not_independent` 罚重入、偶发缺 usage 锁死重入 | 模糊声明不再触发无效重入；`detail="high"` + `zoom` 看清前排细节 |
| `HGN-DVR03_...mp4`（30 分钟地铁，`inv_f3b4a9c0` / `inv_88a12643`） | `1799.9s` | 墙钟 `530–812s`、空转 **29 轮**、输入 `1.82M–2.05M`（主循环占 `82–91%`）、`WorkingSet` `45–152MB`（Phase-B 锁 `24–85s`）、仅细看 `10.7%` | 空转轮数 `== 0`；Phase-B 落库 `< 5s`；`WorkingSet` 压缩 `> 90%`；覆盖跨越前/中/后多时段而非单簇 10% |

> **诚实声明纪律（宪法 V/VI）**：上述对照样片无独立人类双标 GT，所有效果对比在 `validation.md` 中一律标注为 `provisional` 定性与机制/耗时/成本实测，不得宣称通用准确率百分比。

---

## 4. 交付物收口清单

- [ ] `tests/unit/test_*_054.py` 全部落地并通过
- [ ] 四大仓库门禁全绿（`pytest`、`dispatch_fingerprint`、`check_i18n`、`check_session_architecture`）
- [ ] `specs/054-investigation-precision-speed-scale/validation.md` 落盘（离线单测 + 门禁 + 真实网关前后对照表 + 已知边界）
- [ ] `specs/_registry/README.md` 更新 `054` 状态行与完成日志
- [ ] 代码与测试分主题清晰提交（禁止 `git add -A`）
