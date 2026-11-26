# 提交切分方案（2026-11-17）

> 目的：把 `/speckit-analyze` 的结论与"生产接线"主线落到**可回滚、可审计、可并行**的提交序列上。
> 依据：宪法 Development Workflow「按主题分组；设计稿/截图/原型不要和代码混在一个提交」、
> `AGENTS.md`「不要 `git add -A`」「工作区可能同时有其他会话在写」。
> 状态：`59a330f` 已把 041/043 主体入库（**单提交快照，主题未分组**）；`a1336f1` + `71ac653` 已提交
> 本轮 analyze 产出与派生二进制保护。

---

## 0. 先说结论：原计划的 8 个 commit 已不适用

analyze 阶段我建议"把 23k 行未提交改动按 8 个主题拆分"。**执行时情况已变**：

- 并发会话在 09:30 把 041/043 主体一次性提交为 `59a330f`
  （`snapshot(041/043): run-trace 与 InvestigationSession 半切换快照（未完成）`，521 files / +166,515）。
- 因此"拆分"不再是"要不要拆"，而是"**要不要重写历史**"。

### 审计结论（`59a330f`）

| 检查项 | 结果 |
|---|---|
| 密钥 / `.env` / `var/secret.key` | ✅ 无。唯一命中 `specs/041-.../examples/invalid/unsafe-nested-secret.json` 是**负例 fixture**，内容为 `"api_key": "synthetic-not-a-credential"` |
| `node_modules` / `.coverage` / `var/` / `__pycache__` / `.DS_Store` | ✅ 均未入库 |
| 新包完整性 | ✅ `src/panoptes/agent/session/` 34 文件、`src/panoptes/evidence/` 11 文件全部入库，无残留未跟踪 |
| 单文件体积 | ✅ 最大 `traceability.json` 5,042 行，无异常大文件 |
| 主题分组 | ❌ **混合了 041/043/evidence/eval/skills/docs/web/tests**（违反 AGENTS.md 纪律） |
| 提交信息诚实度 | ✅ 明确标注"半切换快照（未完成）"，未谎称完成 |

### 决定：**不重写历史**

理由：① 有并发会话在工作树里活动，rebase 会丢失他人未提交的工作；
② `59a330f` 已有明确诚实标注（"半切换快照（未完成）"），重写收益低于风险；
③ 回滚粒度的真实需求是"**未来**每次提交可独立回滚"，而非"重切历史"。

**替代措施**：从本次提交起执行 §2 的主题分组纪律，并在 `AGENTS.md` 登记 `59a330f` 为"041/043 基线快照"。

---

## 1. 本轮已提交（已完成）

| commit | 主题 | 文件 |
|---|---|---|
| `a1336f1` | **chore(git)** 忽略电影 v2 运行期派生产物 | `.gitignore`（新增 `var_v2/`、`web/film-data/frames/`） |
| `71ac653` | **spec(043)** 追加 T170–T176 + 状态单一来源 | `specs/043/{tasks,spec,validation,plan}.md`、`traceability.json`、`scripts/check_session_traceability.py`、`tests/unit/session/test_traceability.py` |

**`a1336f1` 阻止的真实事故**：`var_v2/`（2,483 个 JPEG / 37MB）与 `web/film-data/frames/`（398 个 JPEG / 6.5MB）
在 `.gitignore` 生效前**未被忽略**，一旦 `git add -A` 就会把 44MB 派生二进制永久写进 Git 历史。

---

## 2. 剩余工作面的提交切分

### 2.1 电影线（040 叙事索引 + Studio 前端）— 当前工作区 36 项

> 这条线**不属于 043 接线主线**，且可能仍被并发会话修改。**建议由该会话自行按下列分组提交，不要由本线代提。**

| # | 主题 | 文件清单 | 说明 |
|---|---|---|---|
| F1 | `feat(film)`: 叙事内核（构建/角色/分镜/帧/存储） | `src/panoptes/film/{build,characters,frames,shot_split,store}.py`、`src/panoptes/film/{narrative,qa}.py` | 纯源码 |
| F2 | `feat(film)`: 构建与校准脚本 | `scripts/{run_film_build,rebuild_film_characters,recalibrate_film_shots,eval_film_index,import_film_index_to_platform,film_studio_server}.py` | 纯源码 |
| F3 | `test(film)`: 单元与评测门 | `tests/unit/film/`（4 改 + 9 新：`test_appearance_boxes`/`test_eval_gates`/`test_film_qa`/`test_frame_cache_key`/`test_import_preserves_cost`/`test_narrate_prompt`/`test_narrative_spine`/`test_shot_rate_calibration`） | 纯测试 |
| F4 | `feat(web)`: 电影 Studio 前端 | `web/film.html`、`web/studio.html`、`web/app/views/studio.js`、`web/.prettierignore`、`web/film-data/*.json`（2 个索引，480KB） | 前端与索引登记 |
| F5 | `docs(film)`: 规格与证据 | `specs/040-film-narrative-index/{eval-2026-11-10.md,validation.md}`、`docs/upgrade-v2/evidence/studio/`（4 文件 / 1.3MB 截图） | **截图单独一提交**，不与代码混提 |

**必须单独的一条**（与上述无关的另一条线）：

| # | 主题 | 文件 |
|---|---|---|
| F0 | `feat(capacity)`: 容量计算器改用公式与缓存值 | `capacity/build_calculator.py`（+150/−90） |

**纪律**：F1–F5 各自独立可回滚；**禁止**把 `docs/upgrade-v2/evidence/studio/` 与 `src/panoptes/film/` 混提；
**禁止** `git add -A`（`var_v2/`、`web/film-data/frames/` 已被 `.gitignore` 排除，但未跟踪的其他文件仍会被误提）。

### 2.2 043 接线主线 — T170–T176，每任务一提交

> 顺序即依赖（见 `tasks.md` §Dependencies）：**T176 → T170 → T171 → (T172 ∥ T174) → T175**；T173 可并行。

| # | 任务 | 主题 | 主要文件 |
|---|---|---|---|
| S1 | T176 | `chore(043)`: 状态单一来源 + 指纹对提交树 + 分支隔离 | `scripts/check_session_status.py`（新建）、`scripts/check_session_architecture.py` |
| S2 | T170 | `refactor(agent)`: 唯一生产组合根（SessionRuntimeAdapter 进生产装配） | `platform/agent_api.py`、`platform/app.py`、`agent/core.py`、`agent/jobs/runner.py` |
| S3 | T171 | `feat(agent)`: 生产综合链与子问题闭合（使 answered 可达） | `agent/core.py`、`agent/session/{runtime,service,question_tools}.py`、`evidence/adapters.py` |
| S4 | T172 | `feat(agent)`: 四层复核与 typed 否定门接入生产路径 | `agent/session/{review_adjudication,stop,runtime}.py`、`agent/loop/verifier_judge.py`、`evidence/coverage.py` |
| S5 | T174 | `fix(catalog)`: 复用按证据等级过滤（indexed 不得抵消语义缺口） | `catalog/incremental.py`、`agent/session/build.py`、`agent/loop/evidence_units.py` |
| S6 | T173 | `chore(eval)`: 退役旧的四个放水评测器 + 零调用不得写 measured | `eval/deep_reasoning.py`、`eval/bench.py`、`scripts/{eval_evidence_loop,eval_investigation_qa,run_ablation}.py` |
| S7 | T175 | `chore(ci)`: 生产接线门禁（无调用者即判红） | `scripts/check_session_architecture.py` |

**每个 S 提交必须自带**：
1. **会失败的反例测试**（043 约定："每个实现任务先附能失败的反例测试"）——不是"补一个绿的测试"。
2. 门禁证据：`scripts/check_session_architecture.py --check` 与 `scripts/check_session_traceability.py --check` 均绿。
3. `tasks.md` 中对应任务**由 `[ ]` 改为 `[X]`**，且该行状态由脚本重新生成（T176 交付后）。

---

## 3. 提交纪律（从本次起生效）

| # | 规则 | 可判定方式 |
|---|---|---|
| 1 | **禁止 `git add -A`** | 每次提交前人工核对 `git status --short` 与本次主题清单一致 |
| 2 | **一个提交一个主题** | 提交信息首行即主题；跨主题必须拆 |
| 3 | **截图/证据目录单独提交** | `docs/**/evidence/`、`docs/**/shots*/` 不得与 `src/` 同提 |
| 4 | **派生二进制不入库** | `git check-ignore` 对 `var*/`、`web/*/frames/` 生效；提交前 `git diff --cached --stat` 确认无 `.jpg/.mp4/.npz` |
| 5 | **每个 S 提交带反例测试** | 测试必须先红后绿；"补一个绿的测试"不算 |
| 6 | **并发会话用独立分支/worktree** | `git branch --show-current` 与会话名对应；跨会话不共用同一工作区 |
| 7 | **状态计数单一来源** | `tasks.md` 状态行为唯一权威；`spec.md`/`validation.md` 不内嵌数字；`scripts/check_session_traceability.py --check` 判红即阻断 |
| 8 | **提交信息不得夸大** | 未跑真实 GT / 长视频 / 多机位 / 浏览器时，提交信息只写"机制"，不写"通过"或"准确率" |

---

## 4. 当前状态快照（2026-11-17 09:40）

```
HEAD: 71ac653 spec(043): 追加 T170–T176 生产接线与可完成性任务，状态改为单一来源
  a1336f1 chore(git): 忽略电影 v2 运行期派生产物
  59a330f snapshot(041/043): run-trace 与 InvestigationSession 半切换快照（未完成）

未提交：36 项（全部为电影 040 / studio 线 + capacity 线，不属 043 接线主线）
门禁：check_session_architecture --check 绿；check_session_traceability --check 绿（176/91/27）
测试：tests/unit/session 21 passed（含新增计数漂移反例）
```

**下一步唯一主线**：**S1（T176）→ S2（T170）→ S3（T171）**。
S3 完成并证明"默认路径可合法 `answered`"之前，**不开始 T064 cutover / T158–T159 质量评分 / T162 canary 演练**。
