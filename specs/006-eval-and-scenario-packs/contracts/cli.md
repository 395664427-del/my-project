# CLI 契约：评测与场景包（006）

**入口**：`python -m panoptes.cli eval …` / `python -m panoptes.cli packs …`
（安装后为 `panoptes eval …` / `panoptes packs …`）

**通用约定**

- `stdout` 输出人类可读摘要；最后一行是 `#PANOPTES_EVAL ` + JSON 摘要，便于 CI 抓取。
- `stderr` 输出错误与警告。
- 退出码：
  - `0` 成功
  - `1` 用法/参数错误
  - `2` GT 或场景包校验失败
  - `3` 运行不完整（预算/中断/视频失败）
  - `4` 配置失灵（阳性对照未检出 / L0 未先行）
  - `5` 不可比（GT/pack/口径不同且未 `--force-incomparable`）
  - `6` 密钥/安全策略拒绝
- 所有写入原子化：先写 `.tmp` 再 `os.replace`，不产生半截 JSON。
- 任何真实模型运行必须显式 `--allow-cost`；否则只允许 `--runner fixture`。
- `--lang zh|en` 控制人类可读报告；JSON 始终同时含 `label_zh/label_en`。
- **不得**把 API key、base_url 凭证、环境变量值写入任何产物或日志。

---

## 1. `panoptes eval run`

```bash
panoptes eval run \
  --gt eval/seed/gt_v2.yaml \
  --pack traffic@1.0 \
  [--out eval/runs] \
  [--repeats 2] \
  [--runner subprocess|fixture] \
  [--fixtures tests/fixtures/eval/<case>] \
  [--baseline <baseline_id>] \
  [--allow-cost] \
  [--lang zh|en] \
  [--cache-dir .eval-cache] \
  [--no-cache] \
  [--max-videos N]

# 无 GT 冒烟（单段样本；不产出指标）
panoptes eval run --smoke --pack elevator@1.0 --video eval/videos/<sample>.mp4 \
  --allow-cost --out eval/runs
```

**行为**

1. 加载并校验 GT（版本、索引、视频文件、两级标签）。`--smoke` 时不得传 `--gt`，
   且必须传 `--video`。
2. 加载 `pack@version`；若包 `status=unevaluated` 且无 GT → 只允许 `--smoke`，
   正常 `eval run` 拒绝（退出码 2）。
3. 对每个视频、每个 repeat：
   - `subprocess`：调用 `python -m panoptes.cli analyze <video> --out <run_dir>/videos/<alias>/<n> --call-log … --progress-file … --pack …`；
   - `fixture`：从 `--fixtures` 读取对应视频的 `events.json` / `run_log.json` / `llm_calls.jsonl`。
4. 归一化预测、匹配、计算指标、对照标定、配置指纹。
5. 写 `eval/runs/<run_id>/eval_run.json`，状态为 `complete|incomplete|config_failure`。
   `--smoke` 写 `status=complete`、`pack_status=unevaluated`、`gt_version=null`、`metrics=[]`。
6. 若提供 `--baseline` 且运行 complete（非 smoke），自动生成 `comparison.json/md`。

**输出摘要示例**

```json
{"run_id":"eval_20261020_ab12","status":"complete","pack":"traffic@1.0",
 "gt_version":"gt_v2","videos":5,"event_recall":0.75,"false_events_per_minute":0.0,
 "fingerprint":"a1b2c3d4e5f60718","cost":{"calls":37,"input_tokens":182400},
 "comparison":"eval/runs/eval_20261020_ab12/comparison.md"}
```

**拒绝条件**

- `--allow-cost` 缺失且 runner=subprocess → 退出码 6，不启动任何模型调用。
- GT `status != approved` → 退出码 2。
- GT 视频文件缺失 → 退出码 2。
- pack 不存在/校验失败 → 退出码 2。
- `--repeats < 2` 且用于基线审批 → 警告；对比表标"基线无重复"。

---

## 2. `panoptes eval compare`

```bash
panoptes eval compare \
  --baseline <run_id|path> \
  --candidate <run_id|path> \
  [--out <dir>] \
  [--lang zh|en] \
  [--force-incomparable]
```

**行为**

- 加载两次 `eval_run.json`；默认只允许 `complete`。
- 比较 `pack@version`、`gt_version`、匹配门限、噪声口径、环境；
  不一致 → 退出码 5，除非 `--force-incomparable`（此时报告顶部写警示）。
- 生成 `comparison.json` + `comparison.md`；不重新分析视频。
- 回归判定按 [research.md D5](../research.md#d5-重复运行与回归-vs-波动)：
  关键回归无条件标红；其余按噪声带 + 最小效应量。

**输出摘要示例**

```json
{"baseline":"eval_…","candidate":"eval_…","comparable":true,
 "regressions":1,"improvements":2,"within_noise":3,
 "comparison":"eval/runs/eval_…/comparison.md"}
```

---

## 3. `panoptes eval baseline approve`

```bash
panoptes eval baseline approve \
  --run <run_id|path> \
  --reviewer <name> \
  [--note "评审说明"] \
  [--set-current]
```

**行为**

- 运行必须 `complete`，且包含全部种子视频与配置指纹。
- 写入 `eval/baselines/index.json`；同一 `pack@version + gt_version` 默认只保留一个 current；
  `--set-current` 显式替换，旧基线保留为历史。
- 打印 `baseline_id` 与 `fingerprint`。

**拒绝**

- 运行不完整/配置失灵 → 退出码 3/4。
- 重复 `run_id` 已登记 → 幂等返回已有条目（不重复写）。

---

## 4. `panoptes eval gt validate`

```bash
panoptes eval gt validate --gt eval/seed/gt_v3.yaml [--index eval/seed/index.json]
```

**行为**

- 校验 GT schema、版本唯一性、approved 审批字段、视频技术档案、事件/险情两级标签、
  修订四要素、`t_end > t_start`、`t_contact_est` 合法性。
- 输出错误列表，路径使用 JSON Pointer（如 `/videos/3/events/0/t_end`）。
- 退出码 0/2。

---

## 5. `panoptes eval gt approve`

```bash
panoptes eval gt approve \
  --proposal eval/seed/gt_v3.yaml \
  --reviewer <name> \
  [--run] \
  [--allow-cost] \
  [--runner fixture --fixtures <case>]
```

**行为**

- 校验 proposal 为 `draft` 且修订四要素齐全。
- 批准：写入 `index.json`（status=approved、批准人/时间），文件保持不可变。
- `--run`：批准后立即对当前包跑一次种子回归，产出 `eval_run.json` 与
  `comparison.json/md`（GT 版本归因）；真实运行同样要求 `--allow-cost`。
- 不 `--run` 时只批准，打印建议的回归命令（不静默跳过；由调用者明确选择）。

---

## 6. `panoptes packs validate`

```bash
panoptes packs validate --file path/to/pack.yaml \
  [--base traffic@1.0] [--registry var/packs/index.json]
```

**校验**

- schema、双语必填、事件 id 唯一、primitive 在注册表、悬空 prompt/L0/L4/GT 引用、
  阈值类型/范围、`status` 与 `gt_ref` 一致性、`extends` 守卫。
- 错误输出 `[{path, code, message_zh, message_en}]`。
- 退出码 0/2。

---

## 7. `panoptes packs register`

```bash
panoptes packs register --file path/to/pack.yaml \
  [--packs-dir var/packs] [--registered-by <name>]
```

**行为**

- 先执行 `validate`；失败不写任何文件。
- 原子写入 `<packs-dir>/<id>@<version>.yaml` 与 `<packs-dir>/index.json`。
- 同 `id@version` 已存在：内容 sha256 相同 → 幂等；不同 → 拒绝（退出码 2）。
- `extends` 守卫按 [data-model.md §6.5](../data-model.md#65-扩展守卫)。
- 输出 `registry_entry` 摘要。

---

## 8. `panoptes packs list`

```bash
panoptes packs list [--packs-dir var/packs] [--json]
```

列出内置 + 外部包：`id@version`、状态、事件类型数、GT 引用、文件/来源。
`--json` 输出 `PackageRegistryEntry[]`。

---

## 9. 退出码与 CI 用法

```bash
# 零 token 指标回归（PR 必跑）
panoptes eval run --runner fixture --fixtures tests/fixtures/eval/case_a \
  --gt eval/seed/gt_v2.yaml --pack traffic@1.0 --out /tmp/eval
panoptes eval compare --baseline tests/fixtures/eval/baseline \
  --candidate /tmp/eval/<run_id> --out /tmp/eval

# 真实种子回归（需要凭证与预算；显式授权）
panoptes eval run --gt eval/seed/gt_v2.yaml --pack traffic@1.0 \
  --repeats 2 --allow-cost --out eval/runs
```

CI 必须检查：

- `eval_run.status == complete`
- `comparison.comparable == true`
- `comparison.regressions` 中无 `severity=critical`
- `invalid_predictions == 0`（或评审明确接受并记录）
