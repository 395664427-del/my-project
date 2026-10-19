# 契约：命令行接口（CLI）

**Feature**: 001-pipeline-engine | **Spec**: [../spec.md](../spec.md)（FR-054、FR-045、FR-047、FR-050/051）| **Plan**: [../plan.md](../plan.md)（`src/panoptes/cli.py`，argparse）

本文件是引擎对使用者与下游（spec 002 agent 运行时、spec 003 后端）的**命令行契约**：命令面、退出码、通道约定、产物布局与机器可读输出。字段级数据结构见 [event.schema.json](event.schema.json) 与 [../data-model.md](../data-model.md)；报告内容结构见 [report.md](report.md)。

---

## 1. 命令面

```
panoptes analyze <video> [--concern TEXT] [--pack NAME]
                         [--budget-calls N] [--budget-tokens N]
                         [--out DIR] [--lang zh|en]
                         [--concurrency N] [--cache-dir DIR] [--no-cache] [--seed N]

panoptes scan <video> [--pack NAME] [--pack-path FILE] [--out DIR] [--lang zh|en]
                      [--video-uri URI] [--fast-frames]

panoptes packs | audit | doctor
panoptes --version
panoptes analyze --help
```

### 1.0 子命令一览

| 子命令 | 是否调用模型 | 产物 | 用途 |
|------|------|------|------|
| `analyze` | 是（受预算断路器约束） | 事件 JSON / 标注视频 / 六章报告 / 运行记录 / **观影包** | 完整深析（P0–P6） |
| `scan` | **否**（零 token、不读凭证） | **观影包**（模型层状态为 `pending`） | 「扫描分析」：先给免费信号全景（L0，覆盖 100% 时长），用于预览、选片与成本预估（宪法 Principle II 的可执行形态） |
| `packs` | 否 | stdout | 列出内置场景包 |
| `audit` | 否 | stdout | 双语缺翻检测（宪法 Principle IV 的可执行证明） |
| `doctor` | 否 | stdout | 环境自检（依赖 / 凭证存在性 / 场景包 / 双语） |

`scan` 的退出码与 `analyze` 语义一致（`0` 成功、`2` 输入不可解码）；其 `#PANOPTES_SUMMARY` 行含
`{"cmd":"scan","calls":0,...}`，便于流水线断言"这一次真的没花钱"。

### 1.0.1 契约导出

观影包契约由模型生成（模型是源、JSON Schema 是产物，避免前后端各自漂移）：

```
python -m panoptes.contracts [--out DIR]      # 默认写入 specs/001-pipeline-engine/contracts/
```

`tests/unit/test_player_package.py` 会断言磁盘上的 `player-package.schema.json` 与模型生成结果一致，
并断言一次真实构建的观影包能通过该 schema 校验。

### 1.1 位置参数

| 参数 | 类型 | 必填 | 说明 |
|------|------|------|------|
| `<video>` | 路径 | 是 | 待分析视频文件。**不支持目录**、不支持多文件（批量由 `eval/harness/run_seed.py` 承担，T092）。 |

### 1.2 选项（spec FR-054 规定的六项 + 运行控制项）

| 选项 | 类型 | 默认 | 说明 |
|------|------|------|------|
| `--concern TEXT` | string | 空 | 用户关切文本（如"分析有没有交通事故"）。作为 P1 初筛的**加权因子**与 P2 的附加提示词段落注入，**不替换**系统提示词模板（FR-010）。例：`--concern "关注低速接触与倒车贴靠"` |
| `--pack NAME` | string | `traffic` | 场景包 id（`scenario/packs/`）。M1 仅交付交通包一个实例（spec Assumptions）。加载失败/校验不通过 → 退出码 5（FR-053、T030） |
| `--budget-calls N` | int ≥ 0 | 40 | 预算上限：调用次数 **每分钟视频**（FR-045） |
| `--budget-tokens N` | int ≥ 0 | 400000 | 预算上限：输入 token **每分钟视频**（FR-045） |
| `--out DIR` | 路径 | `runs/` | 产物根目录；实际产物落在 `DIR/<video_hash>/`（见 §4） |
| `--lang zh\|en` | enum | `zh` | 报告语言（FR-039）。**只影响 P6 渲染层**：提示词模板语言与报告语言解耦，故切换语言重跑时全部窗口命中缓存、新增模型调用数 = 0（SC-011） |
| `--concurrency N` | int ≥ 1 | 3 | 模型调用并发度（FR-048 默认 3-4）。配置项可被 CLI 覆盖（T013） |
| `--cache-dir DIR` | 路径 | `.eval-cache/windows/` | 窗口缓存根目录（FR-047、T017） |
| `--no-cache` | flag | 关闭 | 本次运行禁用缓存读（仍可写）；用于回归对比与"缓存是否掩盖问题"的排查 |
| `--seed N` | int | 由 `source_sha256` + `run_id` 派生 | 对照窗抽样等随机行为的种子（research.md 决策 14：保证可复现） |

**参数校验规则**：`--budget-calls/--budget-tokens` 为 0 表示"不允许任何模型调用"（合法，用于离线冒烟：管线跑到 P1 前的免费信号即停）；负数或非整数 → 退出码 2。`--lang` 仅接受 `zh`/`en`（宪法 IV：M1 只交付中英双语）。

**预算量级提示（务必先读）**：阈值口径是"每分钟视频"，因此对 M1 种子集这类 **30-48s 短片**，默认上限实际只有 **20-32 次调用**；而设计文档 §8 实测"42.6s 视频全流程 ≈30 次调用"（≈42 次/分钟），**已贴近或略超默认上限**。因此默认预算下跑种子集会**预期地**触发 1 次左右降级（先把 fps 降一档再继续）。这是 FR-045 与设计文档实测成本之间的口径差，不是缺陷；需要更宽裕的手工调试空间时显式提高 `--budget-calls`（详见 §6.4）。

### 1.3 版本与帮助

- `panoptes --version`：输出包版本与**事件 JSON 契约版本**（`schema_version`），供下游兼容性判断。
- 全部选项必须出现在 `--help` 中，且帮助文本中英双语（宪法 IV：面向用户的可见字符串无缺翻）。

---

## 2. 退出码语义

| 码 | 名称 | 含义 | 产物状态 |
|----|------|------|---------|
| `0` | 成功 | 分析完成并产出三类交付物。**含"未检出事件"**——未检出也是成功结论（但须附带对照基线与配置有效性，宪法 V/VI） | 完整 |
| `1` | 内部错误 | 未分类异常（bug）。必须带 traceback 摘要与 `run_id`，便于复现 | 可能不存在 |
| `2` | 用法错误 | 参数非法/缺参/未知选项/`<video>` 不存在 | 无 |
| `3` | 输入不可解码或不受支持 | 无视频流、零帧、文件损坏、首末全黑无有效内容、**超出 M1 能力（>300s）**。必须给出明确失败原因；**不得**报"无事故"（Edge Case「损坏/异常输入」、FR-002） | 无（允许只写 `run_log.json`） |
| `4` | 网关/凭证不可用 | 凭证读取失败、网关不可达、认证被拒（FR-050：凭证仅运行时入内存）。stderr 必须脱敏（FR-051） | 允许停在 P0/P1 |
| `5` | 场景包加载或校验失败 | 包不存在、schema 校验失败（含**双语缺一**）、悬空引用（FR-052/053、T030） | 无 |
| `6` | 预算耗尽（部分完成） | 降级链末端仍不足，保留已完成阶段结论；未完成阶段在报告中标记"因预算未执行"（FR-046、Edge Case） | **部分**（三类交付物均产出，`run_log.json.partial = true`） |
| `7` | 解析全失败 | 全部模型响应无法解析（结构化失败 + 重试失败 + 宽词表失败），结论不可信（FR-043、SC-013）。**绝不等于"无事故"** | 部分（事件 JSON 可为空 `events: []`，报告须写明解析失败） |
| `8` | 运行被中断 | 收到 SIGINT/SIGTERM（Ctrl-C）。已完成窗口已写缓存，可直接重跑续跑（FR-047） | 部分 |

**约定**
- 退出码是**机器可判的结论等级**：下游（002/003）不得把 `6/7/8` 当成功处理；`7` 不得向用户呈现为"未发现异常"。
- `stderr` 必须打印与该退出码对应的原因与**下一步建议**（如 `提高 --budget-calls 或缩短视频`）。

---

## 3. 通道约定（stdout / stderr）

| 通道 | 内容 | 语言 |
|------|------|------|
| `stdout` | **运行摘要**（人类可读）：视频档案一行、各阶段一行（状态/耗时/调用数/token）、命中窗口与事件一句话、产物路径、总成本与耗时 | `--lang` 指定语言 |
| `stdout`（末行） | **机器可读摘要**：以固定前缀 `#PANOPTES_SUMMARY ` 开头的一行 JSON（见 §3.2），便于管道消费 | 键名固定英文 |
| `stderr` | 错误与警告：失败原因、降级动作、缓存异常、解析失败计数、字段级校验失败信息 | `--lang` 指定语言（键值/代码保留英文） |

**规则**
1. 摘要**不得**输出凭证、完整绝对路径、模型原始响应全文（FR-051）。
2. 警告与降级在 `stderr` 与产物中**同时**出现：`stderr` 是给操作者的即时信号，产物是给审计的留痕（宪法 V："任何降级/跳过/失败路径必须在产物中留下可见痕迹"）。
3. `#PANOPTES_SUMMARY` 行必须**恒存在**（包括失败路径），且其 JSON 与 `<out>/<video_hash>/run_log.json` 的关键字段一致。

### 3.1 运行摘要示例（`--lang zh`，成功）

```
九问百目 · Panoptes 深析引擎 v0.1.0｜场景包 traffic@1.0.0｜提示词 v-sweep@1.0 / v-gap@1.0 / v-track@1.0
视频 jilin_tonghua_rear_end.mp4（1280x720 @24fps，1022 帧 = 42.583s，无音轨）
P0 体检        ok    1.2s   （容器时长与帧数/fps 差异 0.000s）
L0 免费信号    ok    4.8s   突变榜 6 点｜SSIM 去冗 50→11 帧
P1 广域初筛    ok   78.4s   21 窗（3 缓存命中）｜候选 3（免费 1 / 模型 2）｜对照窗 2 未命中 + 1 已命中
P2 聚焦审问    ok   41.0s   候选 3→升级 2 / 判险情 0 / 否决 1｜降级：focus_fps 15→12（预算）
P3 连续性校验  ok   63.2s   2 段（8fps，72/80 帧）
P4 定量测量    ok   18.5s   2 事件（与 P3 重叠 55.1s）
P5 定型与标注  ok   52.7s   2 事件（疑似 0）｜标注视频 42.6s｜contact sheet 12 帧
P6 报告        ok    0.4s   六章齐全｜降级 1 次（详见报告『参数与成本』）
结论：检出 2 起事件（collision×2）｜整体置信度 中｜建议人工复核 2 处
成本：28 次调用｜输入 205,440 token（按分钟计 39.5 次 / 289K token；上限 40 次 / 400K）
产物：runs/9f3c1a2b7d40/{events.json, video_annotated.mp4, contact_sheet.jpg, report.md, report.html, run_log.json}
#PANOPTES_SUMMARY {"run_id":"20261019T2130Z_9f3c1a2b","video_id":"9f3c1a2b7d40","exit_code":0,"events":2,"hazards":0,"calls":28,"input_tokens":205440,"elapsed_s":261.2,"degradations":1,"partial":false}
```

> 示例刻意保留了 1 次降级：42.583s 视频在默认预算（40 次/分钟 ⇒ 约 28 次上限）下会**先降 fps 再继续**，这正是"降级必须声张"的日常形态（宪法 V）。详见 §6.4 的预算校准说明。

### 3.2 `#PANOPTES_SUMMARY` 行字段

| 字段 | 类型 | 说明 |
|------|------|------|
| `run_id` | string | 运行标识（与产物目录、run_log 一致） |
| `video_id` | string | `source_sha256` 前 12 位 |
| `exit_code` | int | 与进程退出码一致 |
| `events` / `hazards` | int | 事件级 / 险情级计数（两级标签分开，宪法「评测契约」） |
| `calls` / `input_tokens` | int | 实际消耗（不含缓存命中） |
| `elapsed_s` | float | 端到端耗时 |
| `degradations` | int | 降级次数（`BudgetLedger.degradations` 长度） |
| `partial` | bool | 是否部分完成（退出码 6/7/8 时为 true） |
| `report` | object | `{"md": "...", "html": "..."}` 产物相对路径 |

> 前缀拼写固定为 `#PANOPTES_SUMMARY`（ASCII 大写 + 下划线），不可本地化——它是机器接口，不是用户可见文案。

---

## 4. 产物布局

```
<out>/                                  # 默认 runs/
└── <video_hash>/                       # = VideoProfile.video_id（source_sha256 前 12 位）
    ├── events.json                     # 事件 JSON（contracts/event.schema.json，包装对象形态）
    ├── player_package.json             # **观影包**（contracts/player-package.schema.json）：
    │                                   #   前台观演台（实时播放+AR HUD / 逐帧分析 / 扫描分析）的单一数据产物
    ├── video_annotated.mp4             # H.264 AR 标注视频（FR-033、T069）
    ├── contact_sheet.jpg               # 关键帧 contact sheet 大图（FR-034、T070）
    ├── report.md                       # 六章证据链报告（Markdown，--lang 语言）
    ├── report.html                     # 同一 Report 对象的 HTML 渲染（T079）
    ├── run_log.json                    # 运行记录（机器可读，见 §5）
    ├── frames/                         # 证据帧（events.json 的 evidence.frames 引用）
    │   └── evt_003/f_012.jpg
    └── archive/                        # 历史运行归档（同名产物被覆盖前移入，见下）
        └── <prev_run_id>/{events.json, report.md, ...}
```

**目录纪律**
1. **必需文件**：上表前 7 个（`events.json`、`player_package.json`、`video_annotated.mp4`、`contact_sheet.jpg`、`report.md`、`report.html`、`run_log.json`）。SC-001 的"三类交付物（事件 JSON、H.264 标注视频、六章报告）"由其中五项承载，`run_log.json` 是可观测契约（FR-049），`player_package.json` 是前台契约（005 FR-064…FR-075）。**`scan` 子命令只产出 `player_package.json`**（模型层状态 `pending`，其余文件不产出）。
2. **重跑不互相覆盖**：写新产物前，若目标文件已存在，先整体移入 `archive/<prev_run_id>/`，再把 `run_log.json` 的 `archived_prev_run` 指向前一次 `run_id`（T037："多次运行不互相覆盖且可重跑"）。
3. **并发保护**：同一 `<video_hash>` 的两次运行同时写同一 `--out` 属未定义行为；并发批量运行必须用不同 `--out`（T092 的 harness 按视频分目录）。
4. `--out` 下的产物与缓存目录均属运行产物，已被仓库 `.gitignore` 覆盖（`runs/`、`outputs/`、`.eval-cache/`）。
5. **路径脱敏**：产物内一律记录文件名与 hash，不记录输入文件的绝对路径（FR-051；`VideoProfile.source_name` 口径）。

---

## 5. `run_log.json`（机器可读运行记录）

```jsonc
{
  "schema_version": "1.0",
  "run_id": "20261019T2130Z_9f3c1a2b",
  "video_id": "9f3c1a2b7d40",
  "source_name": "jilin_tonghua_rear_end.mp4",
  "started_at": "2026-10-19T21:30:04Z",
  "finished_at": "2026-10-19T21:34:25Z",
  "elapsed_s": 261.2,
  "exit_code": 0,
  "partial": false,
  "lang": "zh",
  "pack_ref": { "pack_id": "traffic", "pack_version": "1.0.0" },
  "config_fingerprint": "…",                       // 006 对比表归因用
  "models": { "fast": "…", "strong": "…" },        // 从配置读取（T016，不硬编码）
  "prompt_versions_used": ["v-sweep@1.0", "v-gap@1.0", "v-track@1.0"],  // FR-041/FR-037
  "video_profile": { "decoded_frame_count": 1022, "fps": 24.0,
                     "container_duration_s": 42.583333, "effective_duration_s": 42.583333,
                     "duration_discrepancy_s": 0.0, "audio_present": false },   // FR-001/002/SC-012
  "stages": [ { "stage": "P0", "status": "ok", "elapsed_s": 1.2, "calls": 0,
                "input_tokens": 0, "output_tokens": 0, "notes": "" }, … ],       // FR-049
  "windows": [ { "window_id": "w_0001", "kind": "hit", "t_start": 4.0, "t_end": 9.0,
                 "fps": 10, "width_px": 512, "prompt_version": "v-sweep@1.0",
                 "frames_in": 50, "frames_out": 11, "parse_status": "parsed_json",
                 "hit": true, "cache_hit": false, "latency_s": 38.4,
                 "input_tokens": 7420, "output_tokens": 96 }, … ],
  "control_windows": { "random_miss": [...], "already_hit": [...],
                       "false_positive_baseline": { "numerator": 0, "denominator": 2, "value": 0.0 },
                       "validity": { "proven": true, "evidence_ref": "gt_v2:truck_hood" } },   // FR-009/021
  "candidates": [ { "candidate_id": "cand_0007", "source": "model_sweep",
                    "decision": "escalate", "gap_triggers": [ { "code": "overlap_ambiguity",
                    "action": "escalate", "current_level": "L2", "target_level": "L3a" } ] }, … ],
  "measurements": [ { "event_id": "evt_003", "method": "phase_correlate",
                      "verdict": "collision", "elapsed_s": 9.1, "degraded": [] }, … ],          // FR-025/028
  "degradations": [ { "seq": 1, "action": "reduce_fps", "trigger_reason": "…",
                      "params_before": {"focus_fps": 15}, "params_after": {"focus_fps": 12},
                      "stage": "P2", "effective": true }, … ],                                 // FR-046/SC-008
  "skipped_stages": [],                                                                        // Edge Case
  "cache": { "hits": 3, "misses": 18, "dir": ".eval-cache/windows/" },                          // FR-047/SC-011
  "payload_stats": { "max_frames": 45, "max_width_px": 640, "quality": 72, "violations": 0 },    // SC-010
  "parse_failures": [ { "window_id": "w_0012", "reason": "truncated" } ],                       // FR-043/SC-013
  "limitations": ["small_sample_control_baseline"],                                             // 宪法 V
  "archived_prev_run": null
}
```

**约定**
1. `run_log.json` 是**唯一权威的机器可读运行记录**：报告中"参数与成本"章节的数据必须逐条取自本文件（不得另算，SC-008 的对账基础）。
2. `windows[]` 覆盖全部窗口（含缓存命中与失败窗口），使"调用数 = 非缓存窗口数"可核对。
3. 新增字段只允许追加（下游必须容忍未知键）；既有字段语义变更需提升 `schema_version`。

---

## 6. 与下游的约定

- **spec 002（agent 运行时）**：把 `panoptes analyze` 当作唯一确定性兜底路径；agent 路径失败时回退到本 CLI 并如实上报（不得伪造成功）。
- **spec 003（后端）**：以 `--out` 指定任务目录，读 `run_log.json` 判任务状态；退出码 6/7/8 必须映射为"部分完成/不可信"，不得映射为"无事件"。
- **spec 005（前台）**：展示三元组 = `player_package.json`（观演台/播放器：曲线、窗口、候选、测量、事件、对照、成本）+ `report.md/html`（六章报告）+ `video_annotated.mp4`（烧录版证据视频）；中文/英文切换对应 `--lang` 重跑（缓存命中，零新调用）。
  前台**不得**自行拼装 `run_log.json` + `events.json` 做时间轴对齐——观影包已经把"同一时间基准"的成果固化在一份产物里（005 FR-058）。观演台原型的消费方式见 `specs/005-command-center/design/design-player.md`。
  前置条件：媒体服务必须支持 HTTP Range，否则浏览器无法定位视频（实测：`python3 -m http.server` 不支持，`video.seekable` 为 `[0,0]`，画面永远停在第 0 秒）。
- **spec 006（评测）**：`eval/harness/run_seed.py` 批量调用本 CLI，消费 `run_log.json`、`events.json` 与 `eval/seed/gt_v2.yaml` 产出六项指标与对比表。
