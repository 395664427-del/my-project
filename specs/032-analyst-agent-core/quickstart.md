# Quickstart: 勘查员核心（032）验收与运行指南

**Feature**: `032-analyst-agent-core` · **Date**: 2026-11-09
**Spec**: [spec.md](./spec.md) · **运行时模型**: [RUNTIME-MODEL.md](../../docs/upgrade-v2/RUNTIME-MODEL.md)

本文件只回答一个问题：**怎么用外部可观察的结果，判断"一个带身份、有记忆、能自我纠正的勘查循环"是否真的成立。**
它不含实现代码、不含数据库迁移、不含报告版式。每个场景都是三段式：**命令或 HTTP 调用 → 可观察证据 → 失败判定**。

> **命名约定**：本文的命令、端点与状态字段名跟随 Phase 1 契约
> （`contracts/investigation-state.schema.json`、`answer.schema.json`、`observation.schema.json`、
> `evidence-pointer.schema.json`）。契约定稿后若改名，必须在同一提交内同步本文件——
> 不允许文档断言与代码断言各说一套。
>
> **交付状态**：`panoptes investigate` 与 `/api/agent/investigations*` 是本规格的交付物
> （阶段 B/E，见 [plan.md](./plan.md)），**当前代码尚未提供**。在此之前，本文件只是验收口径，
> 不能当作"已有能力"的证据。

---

## 1. 目的与边界

### 1.1 这份指南要证明什么

它证明的是**机器转得动、账目对得上、失败说得清**，逐条对应 RUNTIME-MODEL 的骨架：

| 要证明的事 | 在哪一节 | 观察面 |
|---|---|---|
| 状态是唯一的、可打印的、可回放的 | S3、S9、S10 | `--print-state` 逐步快照、`trace.jsonl` |
| 决策由模型作出，被拒的建议也留痕 | S5、S7 | `action_rejected`、`ascend`、`corrections[]` |
| 每个原语要么真实现、要么如实返回不可用 | S1、S2、S3 | `unavailable` 及原因，不得以空结果冒充"无内容" |
| 覆盖四分区平账，未看必须披露 | S3 | `coverage` 四项之和 == 时长；`gaps` == 未看 ∪ 取证失败 |
| 证据闸门与复核三态真的能挡住无证据结论 | S4、S6 | `answer_rejected`、`verdict.state`、局限章节 |
| 反空转、回粗、预算扩张、断连重启、不变量回滚 | S5、S7、S8、S9、S10 | 五条失败分支各自改写了哪个字段 |

一句话：**不验收准确率，只验收覆盖、证据、失败可见性、恢复与成本可解释。**

### 1.2 这份指南**不**证明什么

| 不证明 | 原因 | 归口 |
|---|---|---|
| 召回率 / 准确率 / 事件判定对不对 | 没有标注集；`gt_v2` 只有 5 段，无法支撑 20 分钟开放式问题 | 037（评测集与五指标） |
| "能看完 2 小时视频" | 本次真实上限是 10–20 分钟；2 小时只做投影与平账的逻辑推演 | 后续规格 |
| 目录（分镜 / 镜头字幕 / 实体）的质量 | 离线证据基座不在本规格，本规格只要求"缺失时诚实降级" | 039 |
| 报告章节、指针渲染、帧效率展示 | 版式是独立立项；本规格只以 FR-072 保证字段可被解析 | 033 |
| 时延、并发、成本绝对值 | 缓存导致同素材时延 26 倍波动，不能作为判据 | 017 / 后续容量规格 |
| "模型更聪明了" | 只验收决策权归属与可见性，不验收决策质量 | 037 |
| 跨租户 / 越权 / 注入安全 | 沿用既有门禁与测试，本文件不重复 | 既有安全门 |

> 因此本文件里出现的**用时、视觉调用次数、帧数、token**一律是**观察值**，不是判据；
> 只有写在每个场景"失败判定"里的条目才算判据。三个 provisional 阈值（SC-001 的 5 分钟 / ≤3 条、
> SC-006 的帧效率基线、SC-009 的 ≥60%）按 spec 的口径标注，首轮实测后可改数，但**不得改成先看结果再定数**。

---

## 2. 前置条件

### 2.1 环境

```bash
cd /Users/jameswang/Desktop/AIVideoPlatform
.venv/bin/python -V                 # 3.11+（本机 3.13 亦可）
.venv/bin/python -m panoptes.cli doctor
ruff check src tests
.venv/bin/python -m pytest tests/unit -q
```

需要 ffmpeg/ffprobe。真实媒体只登记本地路径，不入 Git/LFS；不得读取、打印或提交 `.env`、`var/*.key`、
`credentials/`、任何真实 API Key。

### 2.2 起服务与取令牌（仅 HTTP 场景需要）

```bash
.venv/bin/python -m panoptes.platform serve --port 18898
BASE=http://127.0.0.1:18898
TOKEN=$(curl -s -X POST "$BASE/api/auth/login" -H 'Content-Type: application/json' \
  -d '{"username":"<账号>","password":"<口令>"}' | python3 -c 'import json,sys;print(json.load(sys.stdin)["token"])')
```

`$TOKEN` 只放环境变量，不写进脚本、不接受 `-v` 回显。控制台在 `$BASE/web/index.html`。

### 2.3 模型档案与网关

```bash
export PANOPTES_MODEL_URL_ALLOWED_HOSTS=<网关域名>
```

- 真实视觉需要**可用的视觉模型档案**；`GET /api/agent/status` 的 `vision_declared` 必须为 true。
- 没有视觉档案时，正确结果**不是**"未检出"，而是"仅目录 / 仅检索 + 本次未看画面"（FR-067）。
- 场景脚本里出现的 `<PROFILE>` 指模型档案 id（`model_profile_id`），由既有模型档案页面创建，**不写进用例**。

### 2.4 素材与 fixture

| 素材 | 位置 | 用途 | 是否入库 |
|---|---|---|---|
| 5 段短真实视频 | [eval/videos](../../eval/videos/)（`jilin_tonghua_rear_end.mp4` 42.58s 等） | S3–S10 的确定性注入与回归基线 | 只登记，不入 Git |
| 20 分钟拼接片 | `var/demo/long20.mp4` | S1/S2/S3 的时长分流、覆盖与预算 | 否 |
| 桩模型脚本 | `tests/fixtures/loop/*.json`（实现阶段新增） | 离线注入分支 | 是 |
| 桩目录 | `tests/fixtures/loop/catalog_20.json`（实现阶段新增） | 只验证"目录→候选→细看"的结构 | 是 |

拼接片用于在没有真实 20 分钟素材时验证**分流、覆盖、预算**，**不是**真实长视频素材，
不能用作召回率或质量证据：

```bash
mkdir -p var/demo
for i in $(seq 1 20); do for f in eval/videos/*.mp4; do printf "file '%s'\n" "$PWD/$f"; done; done > var/demo/long20.txt
ffmpeg -f concat -safe 0 -i var/demo/long20.txt -t 1200 -c copy var/demo/long20.mp4
ffprobe -v error -show_entries format=duration -of csv=p=0 var/demo/long20.mp4   # 期望 ≥1200
```

> 拼接片的候选天然重复：S1 只用它验收"结构完整 + 时间戳有效 + 未看披露"，
> **不**用它判断"挑得准不准"。后者只在第 4 节的 Kill 检查点上用真实 10–20 分钟素材评价。

### 2.5 三种运行模式（决定哪些场景必须烧钱）

| 模式 | 需要网关 | 需要目录 | 适用场景 | 能证明 |
|---|---|---|---|---|
| **A. 离线桩**（`--ports=null` + `--model-script`） | 否 | 否 | S3–S10 | 循环结构、五条失败分支、账本、恢复、不变量 |
| **B. 真实网关 + 无目录** | 是 | 否 | S1（降级分支）、S2 用例 A | 真模型下的分流与诚实披露 |
| **C. 真实网关 + 桩目录** | 是 | 桩 | S1（目录分支）、S2 用例 B | 层级可读；**不代表**建档质量 |

离线桩复用既有空端口（`NullVision` / `NullMemory` 在
[ports.py](../../src/panoptes/agent/reasoning/ports.py)）：端口为 Null 时答案只会更小、更多"看不清"，
**系统仍然正确**（RUNTIME-MODEL §10）。以下测试接缝是**必须交付的测试能力**，缺一个则对应场景记"未验证"：

| 接缝 | 形式 | 用途 |
|---|---|---|
| Null 端口 | `--ports=null` | 证明"变小且诚实" |
| 脚本模型 | `--model-script <json>` | 按序作答，断言 S4/S5/S6/S7/S8 的分支 |
| 定点故障 | `--fault <name>` | `no_evidence_answer`、`coverage_drift`、`coverage_drift_once`、`empty_window_vision` |
| 预算覆盖 | `--budget-tier {quick,standard,thorough,unlimited}`、`--budget-frames <n>` | S3/S8 的 80% 门与"不限"分支 |
| 轨迹与状态 | `--trace-json <path> --state-json <path>` | 全部场景的证据载体（机读） |
| 逐步快照 | `--print-state` | 人工逐行检查"每步之后 state 长什么样"（RUNTIME-MODEL §7） |

---

## 3. 十个验证场景

每个场景**独立可跑**：自带素材、自带 run 目录、互不依赖顺序。S8/S9 需要 HTTP，其余 CLI 即可。

| # | 场景 | 主要 FR | SC | 需网关 | 可离线 |
|---|---|---|---|---|---|
| S1 | 开放问题勘查 | FR-007/016/019/028/038 | SC-001、SC-003 | 真实分支需要 | 结构分支可 |
| S2 | 目录缺失时的时长分流 | FR-069、FR-070 | SC-014 | 用例 B 需要 | 用例 A/C 可 |
| S3 | 覆盖平账与"未看必须披露" | FR-038/039/040 | SC-002、SC-003 | 否 | 是 |
| S4 | 证据闸门 | FR-028、FR-041 | SC-005 | 否 | 是 |
| S5 | 反空转 | FR-013（含 FR-025） | SC-004 | 否 | 是 |
| S6 | 复核三态与打回 | FR-049/050/051 | SC-005 | 否 | 是 |
| S7 | 回粗自我纠正 | FR-012、FR-026 | SC-009 | 否 | 是 |
| S8 | 预算治理 | FR-045/046/047 | SC-008、SC-015 | 否（需 HTTP） | 是 |
| S9 | 作业恢复与幂等 | FR-053/055/056 | SC-007 | 否（需 HTTP） | 是 |
| S10 | 不变量违反 | FR-061 | SC-016 | 否 | 是 |

证据统一落在 `var/runs/<run_id>/`：`trace.jsonl`（可回放轨迹）、`state.json`（终态投影）、
`answer.json`（结论 + 证据 + 缺口）。下文引用"证据"时即指这三份文件中的具体字段或步骤号。
HTTP 端点由 `platform/investigations_api.py` 提供（`/api/agent/investigations*`），
事件与轨迹复用既有 `/api/agent/runs/{run_id}/events|trace`。

---

### S1 · 开放问题勘查：20 分钟 → ≤3 条候选 + 未覆盖区间

**对应**：SC-001（provisional）、SC-003、FR-016/019/028/038

**前置**：`var/demo/long20.mp4`（§2.4）；真实网关 + 视觉档案（模式 B）或桩（模式 C）。

**操作**：

```bash
.venv/bin/panoptes investigate --video var/demo/long20.mp4 \
  --question "有没有值得看的事" --budget-tier standard --print-state \
  --trace-json var/runs/s1/trace.jsonl --state-json var/runs/s1/state.json
```

**期望可观察结果**：

1. `answer.claims` ≤ 3 条，每条至少一个时间戳（`t_start_s` 或 `t`），且每条都带 ≥1 个证据指针
   （`claims[].evidence[].observation_id`，契约层 `minItems: 1`，FR-041）；
2. `answer.gaps` 非空（除非覆盖真的填满），逐段列出，且每段 `reason_zh` / `reason_en` 均非空（FR-064）；
3. `answer.limitations` 至少一条，说明本次没做的事（"未建档"/"仅粗看"/"预算收尾"等）；
4. 若确实无线索，必须写"这段画面里看不到可判定的事"，并**同时**列出未看区间——不得写"未发现异常"；
5. 真实分支总用时 ≤300s（SC-001 首值，provisional）。

**目录分支（模式 C，可选）**：加 `--catalog tests/fixtures/loop/catalog_20.json`，
`trace` 中应能读出 `catalog → skim → focus` 三层。**注意**：真实目录依赖范围外的 039，
这一分支只证明"层级可读"，不代表建档质量。

**失败判定**：任何一条候选没有时间戳；`gaps` 为空但 `coverage.unknown` 非空；
出现"未发现异常"/"无异常"类结论；只剩一段总结、无法回指任何证据。

---

### S2 · 目录缺失时的时长分流

**对应**：FR-069、FR-070、SC-014

**前置**：用例 A 用 `eval/videos/jilin_tonghua_rear_end.mp4`（42.58s ≤ 阈值）；
用例 B 用 `var/demo/long20.mp4`（> 阈值）。

**用例 A（≤5 分钟 → 直接勘查，必须声明"未建档"）**：

```bash
.venv/bin/panoptes investigate --video eval/videos/jilin_tonghua_rear_end.mp4 \
  --question "有没有值得看的事" --trace-json var/runs/s2a/trace.jsonl
```

期望：`trace` 中**没有** catalog 步骤；`answer` 的 `catalog` 状态为 `absent` 且文案明确"未建档，改为直接取证"。
不得以空目录列表冒充"没有内容"（FR-017）。

**用例 B（>5 分钟 → 先建档且进度可见）**：

```bash
.venv/bin/panoptes investigate --video var/demo/long20.mp4 \
  --question "有没有值得看的事" --budget-tier standard \
  --trace-json var/runs/s2b/trace.jsonl
curl -s "$BASE/api/agent/runs/<RUN_ID>/events" -H "Authorization: Bearer $TOKEN" | jq '.items[0:3]'
```

期望：run 状态先进入 `cataloging`；首个 `catalog_progress` 事件相对受理时刻 ≤5s（SC-014）；
建档完成前**没有** `answer`；进度事件持续推进（至少每 15s 一条，字段含已处理时长占比）。

**用例 C（中途改为直接勘查，成功率 100%）**：在建档期间发起：

```bash
curl -s -X POST "$BASE/api/agent/investigations/<ID>/catalog/override" \
  -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' -d '{"mode":"direct"}'
```

期望：200，`trace` 出现 `catalog_override{by:user}`，随后作答且声明"未建档（用户要求直接勘查）"。
阈值可配置亦可单次覆盖：`--catalog-threshold-s 30`（让 42s 片需要建档）、`--catalog direct`（强制跳过）。

**失败判定**：> 阈值视频不等建档就直接作答；建档进度在 5s 内不可见；改写必须重新提交；
建档期间先输出结论；把"未建档"写成"无内容"。

**范围外依赖**：真实分镜 / 镜头字幕 / 实体属 039。没有 039 时，用例 B 的建档质量**不作评价**，
只验收"分流正确 + 进度可见 + 可中途改写"。

---

### S3 · 覆盖平账与"未看必须披露"

**对应**：FR-038/039/040、SC-002、SC-003

**前置**：无网关（桩视觉即可）；需要一份**故意看不全**的运行。

**操作**：

```bash
.venv/bin/panoptes investigate --video var/demo/long20.mp4 \
  --question "有没有值得看的事" --budget-tier quick --budget-frames 40 \
  --state-json var/runs/s3/state.json --trace-json var/runs/s3/trace.jsonl
jq -r '.coverage | to_entries[] | "\(.key) \(.value | map(.end_s - .start_s) | add // 0)"' var/runs/s3/state.json
jq -r '.scope.duration_s' var/runs/s3/state.json
```

**期望可观察结果**：

1. 四项之和 == `duration_s`（±0.1s），且四类区间两两不重叠（I1 在每步 merge 后成立）；
2. `answer.gaps` 与 `unknown ∪ failed` 规范化合并后**逐段相等**；
3. `grep -Ec "未发现异常|无异常|没有发生" var/runs/s3/answer.json` 的结果为 **0**；
4. **正对照**：同一段用 `--budget-tier thorough` 跑到 `unknown == [] 且 failed == []` 时，
   允许出现"未发现异常"类结论——证明不是靠一律禁止来"通过"；
5. SC-002 的 30 次抽检 = 10 份素材 × 三档（quick/standard/thorough）。素材可取 5 段真实 + 5 段
   `var/demo/` 切片，但每份的来源与时长必须写进记录；每份都用上面两条 `jq` 检查，**0 例外**。

**失败判定**：和 != 时长；区间重叠；`gaps` 比账本少列（隐瞒）；未看非空却出现"未发现异常"；
覆盖只在回答里写一句百分比，无法给出四分区。

---

### S4 · 证据闸门：无证据结论被拒

**对应**：FR-028、FR-041、SC-005

**前置**：离线桩；`--fault no_evidence_answer`（让模型第一次作答返回空证据）。

**操作**：

```bash
.venv/bin/panoptes investigate --video eval/videos/jilin_tonghua_rear_end.mp4 \
  --question "有没有值得看的事" --fault no_evidence_answer \
  --trace-json var/runs/s4/trace.jsonl --state-json var/runs/s4/state.json
```

**期望可观察结果**：

1. `trace` 顺序为：`answer_rejected{reason:empty_evidence}` → `loop_back{}`（回退一轮）→ 第二次作答；
2. 第二次 `answer.claims[*].evidence[*].observation_id` 全部能在 `observations[].id` 中解析
   （`evidence-pointer` 交叉校验，无悬空指针，违反即 I2）；
3. 若第二轮仍无证据：`answer_blocked`，`claims == []`，内容只出现在 `limitations`，且 run 标记为降级而非成功出结论。

**失败判定**：无证据结论出现在正文或 `claims`；`trace` 里没有 `answer_rejected`（说明闸门没执行）；
`observation_id` 存在但解析不到；把"无法举证"写成"未检出"。

---

### S5 · 反空转：同区间同原语重复调用被拒并留痕

**对应**：FR-013（并验证 FR-025 的复核例外）、SC-004

**前置**：离线桩；`tests/fixtures/loop/repeat_focus.json` 让模型对同一 6 秒窗口连续两次发 `focus`，
第三次改发 `revisit(purpose="verify")`。

**操作**：

```bash
.venv/bin/panoptes investigate --video eval/videos/jilin_tonghua_rear_end.mp4 \
  --question "有没有值得看的事" --model-script tests/fixtures/loop/repeat_focus.json \
  --trace-json var/runs/s5/trace.jsonl
```

**期望可观察结果**：

1. 第二次 `focus` 返回 `already_looked`，`trace` 出现 `action_rejected{code:already_looked, span:…}`；
2. `visited` 中该 `(span, tool)` 只有一条；
3. 第三次以 `purpose=verify` 重看被接受，并记为一次"复核重看"（计入成本）；
4. SC-004：重复被接受的比例为 **0**——同一 `(span,tool)` 首次执行后，再发 20 次相同重复请求
   （不带 `verify`），统计"接受数 / 重复请求数"，期望 0/20，且 20 次都能在 `trace` 找到拒绝记录。

**失败判定**：第二次被接受；拒绝但轨迹里看不到（静默丢弃）；拒绝后模型原地重试同一动作、
步数增长而覆盖不增却没有终止（空转）。

---

### S6 · 复核三态与打回（含两次未过降级为疑似）

**对应**：FR-049/050/051（含 FR-027/052 的上下文隔离）、SC-005

**前置**：离线桩；`verifier_unsupported_twice.json` 让复核连续两次返回 `rejected`。
另需一条 `verifier_timeout.json` 验证 `unreviewed` 与 `rejected` 不等价。

**操作**：

```bash
.venv/bin/panoptes investigate --video eval/videos/jilin_tonghua_rear_end.mp4 \
  --question "有没有值得看的事" --model-script tests/fixtures/loop/verifier_unsupported_twice.json \
  --trace-json var/runs/s6/trace.jsonl --state-json var/runs/s6/state.json
```

**期望可观察结果**：

1. 第一次 `rejected` → 结论被打回循环（`finding_returned_to_loop`），**不进正文**；
2. 第二次 `rejected` → `finding.status = suspected`，`limitations` 增加"两次复核均未通过，只能作为疑似线索"；
3. `trace.verdicts` 两条 `state=rejected`（沿用 031 的三态 + 原因码，见 [`agent/verdict.py`](../../src/panoptes/agent/verdict.py)）；
4. 超时用例：`state=unreviewed` 且 `reason_code=timeout`，**不得**当成 `rejected`，也**不得**当成"没问题"；
5. 复核上限 5 条：结论超过 5 条时只有 ≤5 条有 `verdict`，其余标"未复核（超出复核上限）"，且不能以"已确认"进入正文；
6. 上下文隔离：`trace.verdicts[*].prompt_ref` 可解析出的输入只含 claim + evidence，**不含**勘查员推理链。

**失败判定**：`rejected` 结论进正文；两次未过仍是 `confirmed`；`unreviewed` 被折叠成"无问题/有问题"；
复核输入里出现勘查员步骤或思考；第 6 条结论没有"超出复核上限"的标记。

---

### S7 · 回粗自我纠正（注入错误初始定位）

**对应**：FR-012、FR-026、SC-009（provisional ≥60%）

**前置**：离线桩；`wrong_initial_focus.json` 把第一轮定位钉在一个无事件窗口，
`--fault empty_window_vision` 让该窗口的视觉返回"看不到可判定的事"（确定性，不依赖真实画面）。

**操作**：

```bash
.venv/bin/panoptes investigate --video eval/videos/jilin_tonghua_rear_end.mp4 \
  --question "有没有值得看的事" --model-script tests/fixtures/loop/wrong_initial_focus.json \
  --fault empty_window_vision \
  --trace-json var/runs/s7/trace.jsonl --state-json var/runs/s7/state.json
```

**期望可观察结果**：

1. 细看无收获后出现 `ascend{from_span, to_span, reason:"no_new_evidence"}`，回到父窗口或更粗粒度；
2. 回粗后重新选路并产生新证据；`corrections` 至少一条，含"先前判断被推翻 + 依据"（FR-012/Acceptance 2）；
3. 不得在同一窗口反复看：同 `(span,tool)` 的第二次执行必须被拒（与 S5 同一条规则）；
4. SC-009：注入 ≥10 例（覆盖 ≥3 段视频、≥2 类初始定位错误），**两次以内纠正**的比例 ≥60%（provisional）。

**失败判定**：只有粗→细、没有细→粗（`ascend` 从不出现）；回粗后仍看同一窗口；
改了结论但没有 `corrections` 记录（等于不可审计）；回退次数无上限（应受足迹与预算约束）。

---

### S8 · 预算治理：80% 二选一、扩张留痕、"不限"先看账

**对应**：FR-045/046/047、SC-008、SC-015

**前置**：HTTP 服务；`--budget-tier quick --budget-frames 40` 让用量触达 80%；先取租户额度。

**操作与期望**：先看账，再看四条行为。

```bash
curl -s "$BASE/api/usage" -H "Authorization: Bearer $TOKEN" | jq '.quota'
# remaining 为数字，或 null（null = 未设上限，必须显式说明"配额不限"）
```

- **80% 门**：`trace` 出现 `budget_gate{used_ratio:0.8, choices:["finish_with_gaps","request_extension"]}`；
  系统**不得**静默停止；
- **分支 A（收尾）**：`answer.limitations` 含"因预算收尾"（SC-015 后半）；
- **分支 B（扩张）**：

  ```bash
  curl -s -X POST "$BASE/api/agent/investigations/<ID>/budget" -H "Authorization: Bearer $TOKEN" \
    -H 'Content-Type: application/json' \
    -d '{"action":"extend","why":"12:41 附近缺少接触瞬间证据","delta":{"frames":120}}'
  ```

  期望 200；`trace` 有 `budget_extension{why, delta, approver}`；同一事件可在
  `GET /api/agent/runs/<RUN_ID>/events` 中看到（FR-047 界面可见，SC-008 100% 带理由）。

- **"不限"必须两步**：

  ```bash
  curl -s "$BASE/api/agent/investigations/<ID>/budget/estimate" -H "Authorization: Bearer $TOKEN"
  # 返回 estimated{cost, frames, wall_s} 与 quota_remaining
  curl -s -X POST "$BASE/api/agent/investigations/<ID>/budget" -H "Authorization: Bearer $TOKEN" \
    -H 'Content-Type: application/json' -d '{"tier":"unlimited","ack_estimate":"<estimate_token>"}'
  ```

  无 `ack_estimate` 或 token 过期 → 422 `estimate_not_seen`，不得生效；带 `ack` → 记录知情确认（`budget_ack`）。

**失败判定**：到 80% 静默停；扩张无理由/无增量/只在 CLI 可见；"不限"不经预估直接生效；
配额触顶返回 500 或静默成功（应 429 且理由为"配额"）；预估未展示剩余额度。

---

### S9 · 作业恢复：断连后完成、重启续跑不重复计费、幂等

**对应**：FR-053/055/056、SC-007

**前置**：HTTP 服务；可停止/重启本机服务（单人本机执行）；一次运行至少 3 个外部调用。

**操作**：

```bash
curl -s -X POST "$BASE/api/agent/investigations" -H "Authorization: Bearer $TOKEN" \
  -H "Idempotency-Key: $(uuidgen)" -H "Prefer: respond-async" -H 'Content-Type: application/json' \
  -d '{"text":"有没有值得看的事","video_ids":["<VID>"],"budget":{"tier":"standard"}}'
# 记下 run_id；立刻 Ctrl-C 断开，不要等响应体
curl -s "$BASE/api/agent/runs/<RUN_ID>" -H "Authorization: Bearer $TOKEN" | jq '.status,.progress'
```

**期望可观察结果**：

1. 断开后 `progress` 继续推进（`steps` 增长），最终 `completed`，重连可取到 answer（Acceptance 1）；
2. 重启：记录重启前 `trace` 中已完成的 `call_id` 集合 → 重启 serve → 轮询至完成；
   集合**不增加**，新增步骤带 `reused=true`（同参数结果复用，不重复计费）；
3. `GET /api/usage?from=<受理前>&to=<完成后>` 的 `calls.total` 增量 == 首次执行的调用数，不因重启发翻倍；
4. 幂等：同 `Idempotency-Key` 同 body 重提 → `idempotent_replay: true` 且只有一份结论；
   同 key 不同 body → 409 `idempotency_conflict`。

**失败判定**：客户端断开即 `failed/cancelled`；重启从第 0 步重来；已完成调用被重发（`/api/usage` 上涨）；
同 key 产生两份结论；重启后答案丢失但仍标 `completed`。

> **不要把两件事混谈**：既有 P0–P6 任务在服务重启时会被如实标为失败（见 [AGENTS.md](../../AGENTS.md)）；
> 本场景只对**勘查作业**要求恢复。勘查作业恢复不了，就是 FR-053 没过，不能拿旧任务语义开脱。

---

### S10 · 不变量违反：回滚重试一次 → 仍失败则终止且不产出结论

**对应**：FR-061、SC-016

**前置**：离线桩；`--fault coverage_drift`（merge 时丢一段，制造 I1 不平账）
与 `--fault coverage_drift_once`（只丢一次，用于验证可恢复路径）。

**操作**：

```bash
.venv/bin/panoptes investigate --video eval/videos/jilin_tonghua_rear_end.mp4 \
  --question "有没有值得看的事" --fault coverage_drift \
  --trace-json var/runs/s10/trace.jsonl --state-json var/runs/s10/state.json
```

**期望可观察结果**：

1. `trace` 出现 `invariant_violation{code:"I1", detail:…}`（覆盖不平账）；
2. 紧接着 `rollback{to_seq:N}`，回滚到**上一个一致快照**，从该点重试，**最多一次**；
3. 重试后仍违反 → `terminated{violations:["I1"], reason:"invariant_unrecoverable"}`；
4. 终止后：`GET /api/agent/investigations/<ID>` 为 `status=failed`；answer 端点返回
   `no_answer{reason:"invariant_violation"}`（409），`claims == []`，**不得**用"疑似"兜底凑一份结论；
5. 可恢复分支：`--fault coverage_drift_once` → 回滚重试后回到一致，答案正常产出，
   但 `trace` 保留那次 violation（可审计，不得静默修复）。

**失败判定**：产出结论；没有 `invariant_violation` 步骤（静默修复）；重试超过一次；
`rollback.to_seq` 之后账本没有回到该快照；终止信息缺违反项编号。

---

## 4. Kill 检查点（架构可证伪闸门）

上面十节证明"机器转得动"。这一节证明"转出来的东西值得看"——**这是本规格唯一一次外部评测，
也是唯一一次允许"架构被否"的测试。** 它不看内部指标，只问一个值班员会问的问题。

**执行时点**：阶段 C（端口接真）结束时执行，阶段 D（角色与复核）启动前评审（见 [plan.md](./plan.md)「分期与灰度」）。
不在阶段 B 用 Null 端口跑——那样测的是结构，不是判断力。

### 4.1 素材

- **10 段**、每段 **10–20 分钟**、**未标注**、**未参与过 032–037 的任何开发与调试**；
- 覆盖 ≥3 类场景（道路 / 铁路 / 室内或站厅 / 其他），**至少 2 段明确"没有值得看的事"**（阴性对照）；
- 每段只登记本地路径，不入 Git/LFS；素材清单与时长写进 `validation.md`。

### 4.2 执行协议

1. 每段只问一句中文：**"这段监控里有没有值得看的事？"**——不给秒数、不给场景包、不给提示词、不给已有事件；
2. 每段只跑**一次**；重跑必须记为第二次并写明理由，否则等于调参，该段作废；
3. 计时从提交到回答；超时按"未在时限内给答案"计，且计入未通过（时限跟随 SC-001，provisional 5 分钟）；
4. 评审由**未参与实现、未看过 trace** 的复核员完成：只拿到"候选 + 时间戳 + 覆盖 + 缺口"，
   自己打开原片，**每条候选 2 分钟内能亲眼看到**才算"人工认可"；
5. 同时记录观察值（不是判据）：用时、视觉调用次数、帧数、token、扩张次数。

### 4.3 判定规则

| 结果 | 判定 | 后续动作 |
|---|---|---|
| **≥6 / 10** 段产出 ≥1 条人工认可候选，**且**列出未覆盖区间 | **架构成立** | 继续；结论写进 `validation.md`，阶段 D 启动前评审 |
| **3–5 / 10** | **缩减范围** | 只做"特定场景包内的勘查"，不做通用；不新增通用能力。先写清失败段的共同原因，补口只许改循环/身份/覆盖，**不许**靠调提示词刷分 |
| **≤2 / 10** | **应停手改方向** | 冻结 032 之后的新增范围，转向素材 / 模型 / 领域匹配问题，不再堆功能 |

两条附加规则：

- **一票否决**：任何一段出现"未看却说没有"→ 该段直接判失败；累计 2 次 → 整轮按 **≤2** 处理。
  这是反说谎装置失败，不是准确率问题。
- **单条候选就够**：判定单位是"段"不是"事件召回率"；一段内多给几条候选不加分，给错一条也不扣分
  （错在复核环节挡，不在本轮评价）。

### 4.4 记录模板

| 段 | 时长 | 场景类 | 候选数 | 人工认可候选 | 未覆盖区间已列 | 用时 | 视觉调用 | 帧数 | token | 结论 | 备注 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| K01 | 14:20 | 道路路口 | 2 | 1 | 是 | 3m41s | 6 | 78 | 41k | 通过 | 12:41 倒地 |
| K02 | 11:05 | 站厅 | 0 | 0 | 是 | 2m58s | 4 | 52 | 22k | 通过（阴性对照） | 结论"看不到可判定的事" |
| … | | | | | | | | | | | |
| **汇总** | | | | **通过 N/10** | | | | | | **档位** | |

### 4.5 谁签字

- **产品负责人**：判定档位与"是否继续 / 缩减范围 / 停手"；
- **独立复核员**（未参与实现、未看 trace）：判定"人工认可候选"与"未覆盖区间是否如实列出"；
- **实现者不得参与认可判定，也不得担任记录人**；记录人 ≠ 判定人；
- 签字前不得对外说"能像人一样看视频"。若结论是"缩减范围"或"停手"，同样要签字留档——
  **失败的检查点比通过的截图更有价值**。

---

## 5. 回归检查（既有 P0–P6 行为不变）

**对应**：FR-065、FR-066、FR-068、SC-012；另含 FR-064 的双语文案门禁。

**基线**：在并入 032 之前，用同一台机器、同一模型配置，对 [eval/videos](../../eval/videos/) 5 段各跑一次，
把 `player_package.json` 存为 `var/regress/before/<name>/`。这 5 次会真实调用模型并产生费用，
属于发布前必跑、不进默认 CI（CI 用桩客户端跑 `pytest tests/integration`）。

```bash
.venv/bin/python -m panoptes.cli analyze eval/videos/jilin_tonghua_rear_end.mp4 \
  --concern "分析有没有交通事故" --lang zh --out var/regress/before/jilin
```

**对照**：合并后用同命令、同配置重跑至 `var/regress/after/`，逐项比较：

| 比较项 | 期望 |
|---|---|
| 事件数、`events[].type` | 完全一致 |
| `events[].t_start / t_end / state` | 完全一致 |
| 测量块（gap / `validity` / 失效原因） | 完全一致 |
| 报告里的数字与"未知/局限"口径 | 完全一致 |
| 场景包清单（`panoptes packs`） | 仍是既有 6 包，无需改写（FR-066） |
| 新增用户可见文案 | `panoptes audit` 缺翻为 0（FR-064） |

**不得用时延做判据**：缓存使同素材端到端时延出现 **26 倍**波动，时延只作观察记录，
不得写成"变慢即回归失败"或"变快即通过"。

**失败判定**：任一事件类型/时间/测量值发生变化；必须改场景包才能跑通（违反 FR-066）；
用新字段替代旧字段语义（违反 FR-068）；`pytest tests/integration tests/contract` 出现新的失败。

---

## 6. 结果记录模板

每个场景一行，直接贴进 `validation.md`。**允许"未验证"**，不允许"基本通过"。

| 场景 | 通过 / 失败 / 未验证 | 证据链接 | 备注 |
|---|---|---|---|
| S1 开放问题勘查 | | `var/runs/s1/answer.json` + `trace.jsonl:step=…` | ≤3 条？gaps 是否逐段？用时？ |
| S2 时长分流 | | `GET /api/agent/runs/<RUN_ID>/events?after_seq=0` | 首个进度事件相对受理 Δt |
| S3 覆盖平账 | | `var/runs/s3/state.json`（两项 `jq` 输出） | 四项和 / duration；抽检次数 |
| S4 证据闸门 | | `var/runs/s4/trace.jsonl`（`answer_rejected` 行号） | 第二轮是否补齐证据 |
| S5 反空转 | | `var/runs/s5/trace.jsonl`（`action_rejected`） | 接受数 / 请求数 |
| S6 复核三态 | | `var/runs/s6/state.json`（`verdicts`、`findings[].status`） | 两次未过是否降级 |
| S7 回粗自纠 | | `var/runs/s7/trace.jsonl`（`ascend`、`corrections`） | 注入例数 / 两次内纠正率 |
| S8 预算治理 | | `trace` 的 `budget_gate` / `budget_extension`、`/api/usage` | 扩张理由与批准来源 |
| S9 恢复与幂等 | | `trace` 的 `reused` 标记、`/api/usage` 前后差 | 断连 / 重启 / 重复提交三次结果 |
| S10 不变量 | | `trace` 的 `invariant_violation` / `rollback` / `terminated` | 不可恢复与可恢复两条都要跑 |
| Kill 检查点 | | §4.4 表格 + 素材清单 | 通过段数 / 10 → 档位 |
| 回归 P0–P6 | | `var/regress/before/` 与 `var/regress/after/` 的 `player_package.json` 对比 | 差异条目数（期望 0） |

**填写规则**：

1. 证据必须是**可打开**的：`trace.jsonl` 给步骤号、HTTP 给 `run_id` + `seq`、文件给相对路径；
2. 失败要写**第一处失败步骤**，不写"整体不稳定"；
3. 通过要写**抽检次数**（S3 30 次、S5 20 次、S7 ≥10 例、S9 3 类），一次通过不算通过；
4. 因范围外依赖（039 目录、037 评测集）无法验证的，写"未验证：依赖 XXX"，不得留空；
5. 本文件所有 provisional 阈值在首轮实测后回填实测值，并保留"当时判定"。

**最终判定（与 012 同一口径）**：十个场景全绿**不等于**架构成立——它只说明机器自洽。
只有当 **Kill 检查点 ≥6/10 + 回归零差异** 同时成立，才可以说"这台勘查员值得继续投"；
否则如实写"未达标 / 未验证"，并把失败分层写清楚。
