# 探针测试台 RUNBOOK（probe harness）

这套文档把 2026-11-22 → 2026-11-25 的 6×2 硬探针实验抽象成**可复用流程**：
给定「一个视频目录 + 一组要求」，可以按与历史完全相同的协议跑一轮、审计、对比、出报告。

> 一句话边界：**本测试台只测“能不能交付、稳不稳、多快多贵”，不测准确率。**
> 这些素材没有人工唯一真值标注，单模型或双模型复核都不构成独立 GT。

---

## 1. 输入契约

| 输入 | 形式 | 说明 |
|---|---|---|
| 视频目录 | 本地目录（mp4/mov/mkv/avi/webm/ts…） | 先按**平台库里的 `videos.name`** 匹配（不一定等于文件名）；匹配不到就 `resolve --ingest` 上传 |
| 要求 | 文本 → 写进 suite 的 `requirements` + 每个 case 的 `prompts` | 要求必须落成**逐条可回答的问题**，不是“分析一下这个视频” |
| 协议 | suite `protocol` | `effort / mode / langs / timeout_s / poll_s`，默认与历史一致：`high / auto / zh+en / 2400s / 5s` |
| 基线（可选） | 任一历史产物目录 | 支持三种布局，见 §7 |

**要求 → prompt 的硬规则**（历史 6 条就是这样写的）：

1. **一次只问一个可判定的观察点**：有没有红/粉上衣、有没有人举手机、几点几秒、画面左/中/右。
2. **允许否定**：明确写“看不清就直说看不清，不要猜”，否则模型会编。
3. **不看的东西要说清**：“只看观众席，不看比赛”“只看 26–31s 的碰撞窗口”。
4. **中英不是逐字翻译**：两种语言都要能独立回答同一观察点，句式可以不同，但问的秒数/位置/对象必须一致。
5. **不要预设答案**：不写“请确认有人闯红灯”，写“有没有人闯红灯，给出秒数”。
6. **偏心/离散素材要用窗口问题**：`9.0–12.5s 器械是否出画` 比“有没有异常”可判得多。

---

## 2. 六个阶段

```bash
# 0) 起草：扫描目录，生成 suite 骨架（离线，不需要服务）
.venv/bin/python scripts/probe.py init \
    --dir /path/to/clips --out /tmp/suite.json --langs zh en

#   然后填 case.prompts.zh / case.prompts.en（文件名或内联文本），
#   填 requirements / protocol / out_dir；参考
#   scripts/probe_suite/suites/hard-6x2/suite.json

# 1) 解析：文件名 → 平台 video_id（缺的用 --ingest 上传，只上传一次两语言复用）
.venv/bin/python scripts/probe.py resolve --suite /tmp/suite.json --ingest

# 2) 自检：服务/鉴权/视频/prompt 指纹；--doctor 额外跑 panoptes doctor agent
.venv/bin/python scripts/probe.py preflight --suite /tmp/suite.json \
    --doctor --ensure-service

# 3) 执行：默认串行、可 resume；--repeat 2 做稳定性；--canary-timeout 兜“平台卡死”
.venv/bin/python scripts/probe.py run --suite /tmp/suite.json \
    --repeat 2 --max-minutes 240 --canary-timeout 1200

# 4) 审计：只读质量门，--strict 有 blocker 退出码 1
.venv/bin/python scripts/probe.py audit --run var/probe/hard-6x2 --strict

# 5) 对比：与任意历史批次比，自动识别三种产物布局
.venv/bin/python scripts/probe.py compare \
    --baseline var/hard/runs --new var/probe/hard-6x2 \
    --suite /tmp/suite.json
```

产物（每批一个目录）：

```
var/probe/<batch>/
  manifest.json            # 协议、prompt 指纹、用例矩阵、起止时间
  cases/<key>.md           # 最终答案原文
  cases/<key>.json         # 指标 + 质量门 + 状态 + 成本 + trace id
  cases/<key>.run.json     # /api/agent/runs/{id} 原始视图（成本/降级/计划）
  cases/<key>.trace.json   # 043 追加式 Trace 原文
  cases/<key>.events.json  # run 事件快照
  summary.json / SUMMARY.md
  AUDIT.md                 # 质量门审计
  DIFF.md / DIFF.json      # compare 产出（写到 --new 目录）
  .lock                    # 单飞锁
```

---

## 3. 协议必须钉死

两批结果要能比，下面这些必须一致，否则 `compare` 会标「不可比」：

| 项 | 历史值 | 备注 |
|---|---|---|
| 视频 | 同一 `video_id` | 同一文件重新上传会得到新 id，等于换素材，不可比 |
| prompt | 原文 + sha | suite 里存 `prompt_sha`；基线有 `prompt` 原文时自动算 sha 比对 |
| effort / mode | `high` / `auto` | 换档位就是换系统，不能混比 |
| 语言 | zh + en 分开出结果 | 中英答案分别统计，不合并 |
| 提交方式 | `Prefer: respond-async` + 轮询 | 同步请求会掩盖排队/长任务行为 |
| 轮询间隔 | 5s | 与历史一致；太密会打爆会话限流 |

`run` 会自动把协议写进 `manifest.json`；`compare` 读两边 prompt 指纹并逐条标注。

---

## 4. 指标口径

每次运行采集：

- **交付**：`status`（completed/degraded/failed/timeout）、`execution_status`、正文长度、`核心结论/Direct Answer` 正文长度、是否截断。
- **成本/速度**：墙钟（从提交到终态）、模型调用次数、输入/输出 token、`calls`。
- **过程**：`tool_calls`（routing.tools 数）、`agent_run_events` 按 trace_id 的事件计数（planned/executed/revised/observed…）、降级码。
- **内容形态**：秒数集合（用于跨次一致性）、诚实性词（未看/看不清/疑似/复核…）计数。
- **稳定性**（`--repeat ≥2`）：状态集合、结论有无、字数范围、秒数集合 Jaccard。

**中位耗时按语言分别给**，不给“总体平均”——zh/en 的分布本来就不同。

---

## 5. 质量门（blocker 会失败，warn 只提示）

| gate | 级别 | 触发条件 | 为什么有这条 |
|---|---|---|---|
| `lead_empty` | blocker | 有 `## 核心结论 / ## Direct Answer` 但正文 < 20 字符 | 2026-11-23 空标题缺陷：卡片首屏空白 |
| `missing_lead_heading` | warn | 完全没有结论小节 | 交付形态退化，先提示 |
| `promise_as_answer` | blocker | 正文以「我会/我将去复核」「I'll re-check…」开头且总量 < 600 字符 | 过程话被当成终稿（2026-11-23 dashcam_en / esd_zh） |
| `false_positive_answered` | blocker | `execution_status` 是 completed/answered，但正文命中上两条 | 诚实性假阳性：系统说“已答复”，用户看到的是“我准备去查” |
| `no_answer` | blocker | 答案为空 | 网关/模型失败被吞 |
| `timeout` | blocker | 超过 `timeout_s` 仍未终态 | 不能把“还在跑”当完成 |
| `failed` | blocker | 运行终态 failed | — |
| `short_answer` | warn | 正文 < `expect.min_chars`（默认 400） | 可读性下限，按场景可调 |
| `answer_truncated` | warn | 结尾是冒号/逗号、`**` 或代码围栏未闭合、无终止标点 | 历史出现过 900 字符硬切 |
| `degraded` | warn | 运行降级 | 降级本身不是错，但必须被看见 |

`expect` 可按 case 覆盖：`{"lead_conclusion": true, "min_chars": 600, "min_lead_chars": 40}`。

**审计通过 ≠ 结论正确**：它只证明“有正文、有结论、不是过程话、终态一致”。

---

## 6. 操作纪律（都是踩过的坑）

1. **不要在批次运行中重启服务**。平台会把运行中的轮次如实标 failed；`service restart` 会先检查
   `var/probe/*/.lock`，有活锁就拒绝。
2. **不要同时跑两个批次到同一目录**。`run` 用 `.lock` 单飞；并发写同一 key 会互相覆盖。
   要并发就分目录、分 suite，且 `max_concurrency` 目前固定 1（平台侧并发会让成本账串账）。
3. **超时不要静默重试**。同一批次内超时记为 `timeout` 并保留已拿到的正文；换一次运行是**新样本**，
   用 `--repeat` 或手动重跑，不能覆盖原产物。
4. **`--resume` 只看终态**：已完成的 case 跳过；`timeout`/`failed` 会重跑（想要保留就换目录）。
5. **网关白名单**：`PANOPTES_MODEL_URL_ALLOWED_HOSTS` 必须带上网关域名，否则 ReAct 静默回退成
   单次回答，测到的不是同一套系统。`preflight --doctor` 的 `blocked` 会直接失败。
6. **凭证**：只从 token 文件 / 环境变量 / 平台 bootstrap 账号读，不写进仓库、不进产物、不打印。
7. **总时长兜底**：`--max-minutes` 到点后不再启动新 case，已完成的照常落盘；报告里会看到未跑项。
8. **首例当金丝雀**：`--canary-timeout`（默认 1200s）只约束**第一个真正执行的 case**；到点仍无终态就
   中止整批并返回码 2。平台卡死（异步轮不落终态、run 记录 404、模型网关卡住）时，这一步会在
   20 分钟内止损，而不是把剩余用例一起耗掉。
9. **改 harness 先自检**：`probe selftest` 用假平台覆盖 happy path / 过程话 / 对比 / 金丝雀超时四条路径，
   不调模型、不连真服务；改完 `scripts/probe_suite/` 先跑它再上真批次。

---

## 7. 与历史产物兼容

`compare` / `audit` 自动识别三种布局：

| 布局 | 例子 | 字段适配 |
|---|---|---|
| 本测试台 | `<run>/cases/<key>.json` + `.md` | 原生 |
| 2026-11-23 重测 | `<run>/<key>.json` + `.md` | `chars` / `execution_status` 直读 |
| 2026-11-22 基线 | `<run>/<key>/meta.json` + `answer.md` | `answer_chars→chars`、`exec→execution_status`、`prompt→sha` |

所以可以直接跑：

```bash
.venv/bin/python scripts/probe.py compare \
    --baseline var/hard/runs --new var/hard/probe3 \
    --suite scripts/probe_suite/suites/hard-6x2/suite.json
```

2026-11-25 用它对 probe3 复算：12/12 可比，blocker 0→6，与当时人工判读完全一致
（3 条空结论 + 2 条过程话，其中 1 条还落成 `answered`）。

---

## 8. 历史批次索引（这套协议的来源）

| 批次 | 目录 | 时间 | 结果要点 |
|---|---|---|---|
| 基线 | `var/hard/runs` | 11-22 | 12 条全部有正文；作为速度/形态基线 |
| probe2 | `var/hard/probe2` | 11-23 09:39 | 3 条空结论；esd_en 网关 931s 降级 |
| probe3 | `var/hard/probe3` | 11-23 10:48 | 3 条空结论 + 2 条过程话（含 1 条假 `answered`）；zh 中位 +30%，en 中位 −7% |

每次的详细对比在各自目录的 `DIFF.md`。

---

## 9. 下一次“给目录 + 要求”时的固定动作

1. `probe init` 出骨架 → 按 §1 规则把要求写成 zh/en prompts（中英各自可独立回答）。
2. 确认素材身份：优先复用库里已有 `video_id`；新素材先 `resolve --ingest` 再记录到 `manifest`。
3. `preflight --doctor --ensure-service` 必须 `ok`（否则先修环境，不要带病跑）。
4. `run --repeat 2`（至少两条样本才能谈稳定性）；样例规模大时用 `--max-minutes` 分段。
5. `audit --strict` 看 blocker；有 blocker 先修系统，不要拿这种结果录视频/写结论。
6. `compare --baseline <上一批>` 出 `DIFF.md`；报告里固定写「这是可交付性/稳定性对比，不是准确率」。
7. 交付时同时给：`SUMMARY.md`、`AUDIT.md`、`DIFF.md`、`summary.json`，以及**未验证项清单**。

---

## 10. 命令速查

```bash
probe init     --dir D --out S.json [--langs zh en] [--limit N]
probe plan     --suite S.json                     # 离线看矩阵/指纹
probe resolve  --suite S.json [--ingest]
probe preflight--suite S.json [--doctor] [--ensure-service] [--allowed-hosts H]
probe run      --suite S.json [--case ID]... [--lang zh] [--repeat N]
               [--out DIR] [--no-resume] [--max-minutes M] [--fail-fast]
probe collect  --run DIR [--suite S.json]
probe audit    --run DIR [--suite S.json] [--strict] [--write]
probe compare  --baseline DIR --new DIR [--suite S.json] [--out FILE]
probe service  status|start|restart|stop [--suite S.json] [--yes] [--timeout S]
probe selftest                                  # 假平台离线自检，改完 harness 先跑它
```

`probe run` 的退出码：`0` 无 blocker；`1` 至少一个 case 有 blocker/运行失败；`2` 用法/环境错误。

---

## 11. 本测试台自身的验证记录（2026-11-25）

| 验证 | 命令 | 结果 |
|---|---|---|
| 离线自检 | `probe selftest` | 4/4 通过：happy path、过程话门、compare、金丝雀超时 |
| 历史回放审计 | `probe audit --run var/hard/probe3 --suite …hard-6x2/suite.json` | 12 条，6 个 blocker（3 空结论 + 2 过程话，其中 esd_zh 另有假 `answered`），与人工判读一致 |
| 历史回放对比 | `probe compare --baseline var/hard/runs --new var/hard/probe3` | 12/12 可比；blocker 0→6；总墙钟 2040.8s→2138.2s；自动标出 zh 中位 164.2→201.5s、en 196.7→151.8s |
| 真服务自检 | `probe preflight --suite …hard-6x2/suite.json` | ok；bootstrap 鉴权；12 个 video_id 全部命中；库内 579 段 |
| 真服务金丝雀 | `probe run --case 01_basketball --lang zh --canary-timeout 420` | 该轮在 18898 的 058 开发态上 423s 未终态（仍在发模型请求），按设计中止整批、写 `timeout` 产物、退出码 2。**这不是回归结论**：目标是另一会话的在改代码 |
| 上传解析 + 真跑 | `probe resolve --ingest` 上传 2s 测试片，再 `probe run` | 61.0s completed、1001 字符、4 次调用、0 个质量门；事件计数 planned 5 / executed 4 / revised 9；跑完已删测试视频 |

> 真服务跑全量前，先在目标 build 上跑 **首例 + `--canary-timeout`**：如果首例 20 分钟内不终态，
> 说明平台/网关不健康，不要拿剩下的用例去烧时间和预算。

---

## 12. 与“录屏成片”的关系

本测试台只负责**测**：跑批次、审计交付形态、对比、出报告。录屏/配音/成片仍是
`var/tts/hard_driver.py`、`hard_chat_rec.py`、`hard_result_rec.py`、`hard_compress.py`、
`hard_narrate.py`、`hard_relayout.py`、`hard_package.py` 这条既有链路。

规矩只有一条：**先 `probe audit --strict` 无 blocker，再录**。历史教训是拿“空结论/过程话”的
批次直接录，视频交付后才发现卡片是空的。

---

## 13. 作为 Agent Skill 交付（云端移植）

整套测试台已打包成 agentskills.io 兼容的 `panoptes-probe` skill，源文件与构建方式：

```
docs/probe-suite/skill/SKILL.md          # skill 入口（何时用、纪律、命令）
docs/probe-suite/skill/CLOUD.md          # 云端/CI：鉴权、环境变量、降级、容器
docs/probe-suite/skill/example-6x2/      # 通用模板（不含本机历史 video_id）
scripts/build_probe_skill.py             # 打包 + --check + --install
integrations/agent-skills/panoptes-probe/  # 生成产物（勿手改）
```

```bash
python3 scripts/build_probe_skill.py             # 重新打包
python3 scripts/build_probe_skill.py --check     # CI 防漂移（tests/unit/test_probe_skill_packaging.py 同口径）
python3 scripts/build_probe_skill.py --install ~/.dsh/skills/panoptes-probe
python3 scripts/build_probe_skill.py --archive   # dist/panoptes-probe-<version>.zip（确定性 zip，供云端上传）
```

云端只需要：Python 3.11+、`PANOPTES_BASE_URL`、`PANOPTES_SESSION_TOKEN`（或文件）。
没有仓库/DB 时 `doctor` 跳过、`event_counts` 留空，其余指标全部来自 HTTP；
`service` 子命令仅限本机开发，远端 `--ensure-service` 会明确拒绝。

已验证：把 skill 复制到 `/tmp` 用**系统 Python（无 venv、无仓库）**跑 `selftest` 通过；
用 env token + `PANOPTES_BASE_URL` 从 `/tmp` 对真实服务 `preflight` 通过（事件计数如实为空）；
装到 `~/.dsh/skills/` 后能直接 `audit` 历史 probe3 并复现 6 个 blocker。
