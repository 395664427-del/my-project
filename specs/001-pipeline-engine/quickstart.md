# 快速上手：从零跑通深析引擎（Quickstart）

**Feature**: 001-pipeline-engine | **Spec**: [spec.md](spec.md) | **Plan**: [plan.md](plan.md) | **契约**: [contracts/cli.md](contracts/cli.md)

本文目标是"**照做就能跑通并自查**"。所有命令在仓库根目录（`AIVideoPlatform/`）执行。

> 说明：本文件是 Phase 1 设计产物。仓库当前的 `src/panoptes/` 是空的包骨架——按 [tasks.md](tasks.md) 的 Phase 1（T001-T005）→ Phase 2（T006-T031）→ Phase 3（T032-T038）实现后，本文的命令即可原样跑通（T097 要求实现完成后按本文校订一遍）。

---

## 1. 环境前置

| 项 | 要求 | 检查命令 |
|----|------|---------|
| Python | **3.11+**（本机 3.13 可用） | `python3 --version` |
| ffmpeg / ffprobe | 在 PATH 中（P0 体检、抽帧、标注渲染依赖） | `ffmpeg -version \| head -1`；`ffprobe -version \| head -1` |
| 磁盘 | 每段种子视频一次运行约需 200-500MB（帧证据 + 标注视频 + 缓存） | `df -h .` |
| 模型网关 | OpenAI 兼容网关可达；**凭证由 `llm/credentials.py` 运行时单点读入内存**（T014、宪法 VIII）。凭证不写入仓库、不出现在任何命令中 | 见 §6.1 |
| 种子视频 | `eval/videos/` 下 5 段 mp4（git-lfs 管理） | `git lfs pull && ls -lh eval/videos/` |

种子集（`eval/seed/gt_v2.yaml`）技术档案，供对照：

| 文件 | 帧数 | fps | 分辨率 | 有效时长 |
|------|------|-----|--------|---------|
| `car_into_truck_hood.mp4` | 873 | 29 | 1280×720 | 30.103s |
| `motorcycle_into_van.mp4` | 1133 | 30 | 1280×720 | 37.767s |
| `van_lane_change_rear_end.mp4` | 1440 | 30 | 1280×720 | 48.000s |
| `jilin_tonghua_rear_end.mp4` | 1022 | 24 | 1280×720 | 42.583s |
| `highway_multicar_pileup.mp4` | 902 | 30 | 1280×720 | 30.067s |

---

## 2. 安装

```bash
cd /Users/jameswang/Desktop/AIVideoPlatform

# 1) 建虚拟环境（仓库已有 .venv 则可跳过）
python3 -m venv .venv && source .venv/bin/activate

# 2) 安装引擎与开发依赖（opencv-python / numpy / Pillow / requests / pydantic / PyYAML / jsonschema / pytest）
pip install -e ".[dev]"

# 3) 依赖自检（T005）
python -c "import cv2, numpy, PIL, requests, pydantic, yaml, jsonschema; print('deps ok', cv2.__version__)"
ffmpeg -version | head -1
panoptes --version        # 打印包版本 + 事件 JSON schema_version
```

安装失败速查：

| 现象 | 处置 |
|------|------|
| `panoptes: command not found` | 没有激活 venv，或 `pip install -e .` 未执行（`[project.scripts]` 未注册） |
| `ImportError: cv2` | `opencv-python` 未装或架构不匹配（本机为 arm64） |
| `ffmpeg: command not found` | `brew install ffmpeg`（macOS）/ `apt-get install ffmpeg`（Linux） |

---

## 3. 首次运行

### 3.1 单段视频（推荐先跑 jilin——困难样本，也是 M1 验收硬线）

```bash
panoptes analyze eval/videos/jilin_tonghua_rear_end.mp4 \
  --concern "分析有没有交通事故，关注低速接触与倒车贴靠" \
  --pack traffic --lang zh
```

**预期输出（stdout 摘要形态，逐行说明见 [contracts/cli.md](contracts/cli.md) §3.1）**

```
九问百目 · Panoptes 深析引擎 v…｜场景包 traffic@…｜提示词 v-sweep@… / v-gap@… / v-track@…
视频 jilin_tonghua_rear_end.mp4（1280x720 @24fps，1022 帧 = 42.583s，无音轨）
P0 体检        ok    …（容器时长与帧数/fps 差异 0.000s）
L0 免费信号    ok    …  突变榜 N 点｜SSIM 去冗 50→11 帧
P1 广域初筛    ok    …  21 窗｜候选 N｜对照窗 2 未命中 + 1 已命中
P2 聚焦审问    ok    …  升级/判险情/否决 三选一
P3 连续性校验  ok    …  8fps 单次调用（≤90 帧）
P4 定量测量    ok    …  （与 P3 重叠执行）
P5 定型与标注  ok    …  事件 N（疑似 M）｜标注视频 + contact sheet
P6 报告        ok    …  六章齐全｜降级 K 次
结论：检出 …
产物：runs/<video_hash>/{…}
#PANOPTES_SUMMARY {…}
```

用时预期：单条 30-48s 视频端到端 **5-15 min**（优化后 5-6 min，SC-003）；首次运行无缓存，是最慢的一次。可以先去喝杯水。

### 3.2 改参数

```bash
# 收紧预算（用于体验"诚实降级"：降 fps → 加大窗长 → 砍连续性校验，逐条写进报告）
panoptes analyze eval/videos/highway_multicar_pileup.mp4 --budget-calls 8 --budget-tokens 60000

# 指定输出根目录与并发
panoptes analyze eval/videos/motorcycle_into_van.mp4 --out outputs/m1 --concurrency 4
```

### 3.3 产物里都有什么

```
runs/<video_hash>/
├── events.json          # 事件 JSON（契约：contracts/event.schema.json）
├── video_annotated.mp4  # H.264 AR 标注视频（实体框/角色标签或测量目标 A/B/接触高亮/帧内时间戳；不画尾迹）
├── contact_sheet.jpg    # 关键帧 contact sheet 大图
├── report.md            # 六章证据链报告（Markdown）
├── report.html          # 同源 HTML
├── run_log.json         # 运行记录（机器可读，成本/降级/缓存/窗口全在这）
├── frames/              # 证据帧
└── archive/             # 历史运行（同名产物被覆盖前移入，见 cli.md §4）
```

打开方式：`open runs/<video_hash>/report.html`（macOS）或直接看 `report.md`；标注视频用任意播放器打开（H.264）；`events.json` 可用 `python -m json.tool` 美化查看。

---

## 4. 看运行记录与缓存

### 4.1 运行记录

```bash
python -m json.tool runs/<video_hash>/run_log.json | head -80

# 只看成本与降级
python - <<'PY'
import json,glob
log=json.load(open(glob.glob('runs/*/run_log.json')[-1]))
print('退出码', log['exit_code'], '| 部分完成', log['partial'])
print('调用', log['cache']['hits'], '缓存命中 /', log['cache']['misses'], '实际调用')
print('降级:', [(d['seq'], d['action'], d['stage']) for d in log['degradations']])
print('各阶段:', [(s['stage'], s['status'], round(s['elapsed_s'],1)) for s in log['stages']])
print('对照窗:', log['control_windows']['false_positive_baseline'])
PY
```

要点：`windows[]` 覆盖**全部**窗口（含缓存命中），所以"调用数 = 非缓存窗口数"可逐窗核对（FR-049）。

### 4.2 缓存

```bash
ls .eval-cache/windows/<video_hash>/ | wc -l      # 已缓存的窗口数
panoptes analyze eval/videos/jilin_tonghua_rear_end.mp4 --no-cache   # 本次禁用缓存读（用于排查）
```

- 缓存键 = 视频 hash + 窗区间 + fps + 宽度 + 提示词版本（+ JPEG 质量 + 载荷模式，见 [research.md](research.md) 决策 8）。
- **同参数重跑 ⇒ 新增调用数应为 0**（SC-011）。若重跑仍产生调用，先看 `run_log.json.cache`：`misses > 0` 说明键分量变了（例如提示词版本或 fps 被改过）。
- 想强制重判某个窗口：删掉对应的单个缓存 JSON 文件即可，其余窗口仍复用。

---

## 5. 切换报告语言

```bash
panoptes analyze eval/videos/jilin_tonghua_rear_end.mp4 --lang en   # 英文报告
```

- 只影响 P6 渲染层：**提示词模板语言与报告语言解耦**，因此这次运行会**全部命中缓存**（`cache.hits` = 窗口数，新增调用 0）。中英两版数据同源（FR-039）。
- 报告里的事件名、严重度、处置指引、实体描述、章节标题均取双语字段；**模型原话不翻译**（原样引用并标注语言）。
- 缺翻即报错（不会用原文填充）——若见到缺翻错误，说明 `i18n/strings.py` 或场景包少了某语言字段（宪法 IV）。

---

## 6. 常见失败与排查

### 6.1 凭证 / 网关（退出码 4）

| 现象 | 说明与处置 |
|------|-----------|
| 启动即失败，提示无法读取网关配置 | 凭证由 `llm/credentials.py` 单点读取（T014）。检查本机既有配置文件是否存在且格式未变；**只检查存在性与可解析性，不要打印内容** |
| `401/403` | 网关拒绝。确认使用的是既有可用的网关与 key（与 `legacy/aivideotest/validate_balanced.py` 头部同一范式） |
| 运行中偶发超时 | 引擎本身有指数退避重试（5/10/15s，最多 3 次，FR-048）；连续失败会记入窗口状态，单窗失败不中断整体运行 |

**纪律**：任何排查过程都**不得**打印、复制或提交凭证；日志与产物已脱敏（FR-051、宪法 VIII）。提交前跑一次密钥扫描（T099）。

### 6.2 载荷超限（SC-010）

| 现象 | 处置 |
|------|------|
| 请求被拒绝，提示帧数/宽度超限 | 载荷封顶由引擎内部保证（>45 帧自动减帧、宽度 ≤640px、q72）。出现"拒绝"说明 `AnalysisPlan.frame_payload` 被改坏 → 恢复默认值 |
| 网关写入超时（历史上 >7MB 载荷触发） | 说明减帧未生效或配置放宽了载荷；检查 `run_log.json.payload_stats.violations` 必须为 0 |

### 6.3 解析失败（退出码 7 或窗口级告警）

```bash
python - <<'PY'
import json,glob
log=json.load(open(glob.glob('runs/*/run_log.json')[-1]))
print('解析失败窗口:', log['parse_failures'])
PY
```

- 处置链固定：结构化 JSON → 抽 `{...}` → **重试一次** → 自由文本宽词表（**否定优先**）（FR-042/043）。
- 截断（`finish_reason=length`）与空正文（只有思考内容）**必须**判为解析失败，**不得**判为"无事故"（SC-013）。
- 若退出码为 7：全部响应解析失败，结论不可信；报告中会明确写出，**不要**当作"未检出异常"（宪法 V）。

### 6.4 预算跳闸（退出码 6）

```bash
python - <<'PY'
import json,glob
log=json.load(open(glob.glob('runs/*/run_log.json')[-1]))
print('降级:', [(d['seq'], d['action'], d['trigger_reason'], d['params_before'], '→', d['params_after']) for d in log['degradations']])
print('跳过阶段:', log['skipped_stages'])
PY
```

- 降级链固定顺序：`降 fps → 加大窗长 → 砍连续性校验`（FR-046）；**每次让步都写进报告第五章**（SC-008）。
- 退出码 6 表示"部分完成"：已完成阶段的结论保留，未完成阶段在报告第四章标注"因预算未执行"并给建议。
- 处置：`--budget-calls 60 --budget-tokens 600000` 提高上限，或缩短视频。
- **预算量级提示**：阈值口径是"每分钟视频"，所以 30-48s 短片在默认 `40 次/分钟` 下只有 **20-32 次调用**的额度；而设计文档 §8 实测"42.6s 全流程 ≈30 次调用"（≈42 次/分钟）——**默认阈值偏紧，种子集回归会预期出现 1 次左右降级**（退出码仍为 0，只是报告多一条降级记录）。这是"成本封顶优先"的刻意取舍（宪法 V）；用默认值跑验收时可接受，做人工调试或回归基线时建议显式放宽并记录偏差（T096）。

### 6.5 其他退出码

| 码 | 含义 | 处置 |
|----|------|------|
| 3 | 输入不可解码 / 不受支持 | 检查文件是否损坏、是否含视频流；**>300s 的视频 M1 不支持**（会给出可分析的最大长度提示，Edge Case） |
| 5 | 场景包加载或校验失败 | 包名拼错、schema 不通过、**双语字段缺失**——错误信息会给出字段路径（T030） |
| 8 | 被 Ctrl-C 中断 | 直接同参数重跑：已完成窗口命中缓存，不重复计费（FR-047） |

---

## 7. 跑种子集回归（Phase 11 交付的能力）

```bash
# 对 eval/videos/ 5 段批量运行，汇总检出区间 / GT 命中 / 调用数 / token / 耗时（T092）
python eval/harness/run_seed.py --out runs/seed --lang zh

# 结果落盘（T093）与回归基线（T095）
cat eval/results/m1-baseline.json
```

- **M1 验收硬线（SC-002）**：`jilin_tonghua_rear_end.mp4` 至少检出 1 起事件。未达标时按 T094 处理：**记录能力边界与已尝试档位，写进"当前局限"**，**不得**通过调 GT 或放宽判据凑数。
- 提示词版本 / 模型 / 管线参数任一变更后必须重跑本命令并出对比表（宪法 VI 验收门，否则不予合并）。
- 回归会真实调用模型网关并产生 token 成本；评测预算独立于线上预算（并发沿用默认 3-4）。

---

## 8. 验收检查单（逐条对应 SC-001~SC-014）

跑完 `python eval/harness/run_seed.py --out runs/seed` 后逐条自查。`<vh>` 指 `runs/seed/<video_hash>/`。

| SC | 判据（spec.md 原文口径） | 自查方法 |
|----|------------------------|---------|
| **SC-001** | 5 段视频全部产出三类交付物，成功运行率 5/5 | `ls runs/seed/*/{events.json,video_annotated.mp4,report.md,report.html,run_log.json}` 应命中 5×5；`run_log.json.exit_code == 0` |
| **SC-002** | jilin 至少检出 1 起事件 | `python -m json.tool runs/seed/*jilin*/events.json` 或 harness 汇总里 jilin 的 `events ≥ 1` |
| **SC-003** | 60s 视频 P1 ≤3 min；端到端 ≤15 min | `run_log.json.stages[*].elapsed_s`（P1）与 `elapsed_s`（总）；超限时按 T096 记录偏差原因 |
| **SC-004** | L0 先于任何模型调用；调用数较"关闭 L0 基线"下降 ≥70% | ① `FreeSignalResult.computed_at` < 首个窗口 `created_at`（harness 断言）；② 实际非缓存调用数 vs **全片滑窗基线**（= 由 `AnalysisPlan` 窗长/步长算出的窗数，含贴尾窗）比 ≥70% |
| **SC-005** | 对照窗覆盖率 100%；产出假阳率基线数值 | `run_log.json.control_windows`：`random_miss ≥ 2`、`already_hit == 1`（有命中时）、`false_positive_baseline.denominator == random_miss` |
| **SC-006** | 违规定型 0 例（L4 完成前无 collision） | `events.json` 中 `type in {collision,scratch}` 的事件必须 `suspected == false` 且 `evidence.measurement.verdict == "collision"`；用 `contracts/event.schema.json` 全量校验一次即可（条件分支会拦下违规） |
| **SC-007** | 报告正文事件的证据完备率 100% | 校验 `events.json`：正文事件（`reportable` 派生为真）三元组均非空；报告第三章事件集合 == 该集合；证据不全者出现在第四章 |
| **SC-008** | 降级可追溯率 100% | `run_log.json.degradations` 的每条（`seq`+`action`+`stage`）都能在 `report.md`「参数与成本」章找到 |
| **SC-009** | 双语缺翻数 = 0 | 跑 `i18n.strings` 的缺翻检测函数（T100）；再跑 `--lang en` 一次，比对 `report.md` 与新产物的章节数、事件 id 集合一致 |
| **SC-010** | 载荷合规率 100% | `run_log.json.payload_stats.violations == 0`；抽查 `windows[*].frames_out ≤ 45`、`width_px ≤ 640` |
| **SC-011** | 同参数重跑新增调用数 = 0 | 同命令重跑一次，比对两次 `run_log.json.cache`：第二次 `misses == 0`、`used.calls` 增量 0 |
| **SC-012** | 时长口径一致且差异可见 | `run_log.json.video_profile.duration_discrepancy_s`（种子集应为 0.000）；另用手工构造的"容器时长≠帧数/fps"视频跑一次，须报出差异且 `duration_discrepancy_flagged == true` |
| **SC-013** | 解析失败不误判（截断/空正文 100% 判失败、0% 判无事故） | 单测口径：`pytest -m unit -k parse_failed`（T090，覆盖截断/空正文/括号不平衡三类 fixture） |
| **SC-014** | 实体描述合规率 100%（裸指代 0） | 校验 `events.json`：每个 `entities[*].desc` 以方位词开头（schema pattern 会拦下裸指代）；`pytest -m unit -k entity_anchor`（T072） |

一次性机器校验（事件 JSON 全量）：

```bash
python - <<'PY'
import json,glob
from jsonschema import Draft202012Validator
schema=json.load(open('specs/001-pipeline-engine/contracts/event.schema.json'))
V=Draft202012Validator(schema)
for f in sorted(glob.glob('runs/seed/*/events.json')):
    errs=list(V.iter_errors(json.load(open(f))))
    print(('OK   ' if not errs else 'FAIL '), f, '' if not errs else errs[0].message[:120])
PY
```

---

## 9. 跑测试

```bash
pytest -m unit         # L0/L4 确定性单测、解析器（否定优先/截断）、预算降级、实体锚定、报告六章与红线
pytest -m integration  # 单窗端到端（录制回放 fixture，不消耗 token）
pytest                 # 全量
```

**不消耗 token 是刻意的**：模型交互全部走 `tests/fixtures/` 录制回放（[research.md](research.md) 决策 15）；真实调用只发生在 §7 的种子集回归。密钥扫描（T099）与双语完备扫描（T100）建议在提交前一并跑。
