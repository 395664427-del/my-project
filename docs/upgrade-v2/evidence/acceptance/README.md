# 033 真实对话验收（T096）与分发影子对比（T086）

**环境**：真实模型网关（火山方舟 `*.volceapi.com`，档案 `deepseek-v4.1-flash`），
平台验收副本 `var/acceptance/`（`platform.db` + 密钥副本 + `uploads` 符号链接；不入 Git），
真实媒体：`jilin_tonghua_rear_end.mp4`（42.58s 路口）、`30feb…mp4`（19.29s 铁路）、
`小城之春 1948`（film 索引产物）。运行时间 2026-11-10 22:19–22:26。

## 四条 T-*（T096）

| Trace | 问题 | 结果 | 证据 |
|---|---|---|---|
| 回合（公路 2 轮） | “这个视频里到底有没有发生交通事故？”→“第 21 秒有几辆车？最小间隙是多少？” | 两轮均判 A3、生成待确认计划；确认后任务 `task_088c9154df72b97f` **succeeded**，端到端 **161.6s**、24 次模型调用、56,593 输入 + 1,747 输出 token；产出 1 个 `near_miss`（confirmed，2.5–42.58s） | `traces-2026-11-10.json`、`traces-exec-2026-11-10.json` |
| 铁路 19.29s | “有没有人进入轨道？请说明你看了哪些时间段。” | A2 单轮观察**答出**“有人进入轨道”，并给出 zoom 10.03–11.86s 的 12 帧；无分段索引（`index_missing`），无 GT | `traces-2026-11-10.json` |
| 电影 | “戴礼言和周玉纹在哪些场景一起出现？”（film ask） | `ok=true`，真实模型回答**明确说“索引里没有这条”**（角色未命名），带 4 条 citation、1,280 输入 + 257 输出 token；**不是**召回正确 | `traces-extra-2026-11-10.json` |
| 多视频 | “这两段视频里分别有没有人进入危险区域？” | A4 计划确认后 `execution.status=completed`，但 dossier **重复**同一条铁路事件、无公路子事件，且保留 `execution_consistency=bypass_pending_migration`。**验收结论：不通过**（A4 仍是 for-each 骨架，真实子执行器未接） | `traces-exec-2026-11-10.json` |

**口径**：只评“观看行为/回答是否带证据与缺口”，不评行业召回；公路只有单次事件、
电影人物未命名、多视频明确不通过；不得把本页写成准确率或召回率。

## T086 分发影子对比

```bash
.venv/bin/python scripts/dispatch_compare.py \
  --traces docs/upgrade-v2/evidence/acceptance/traces-2026-11-10.json \
           docs/upgrade-v2/evidence/acceptance/traces-extra-2026-11-10.json \
  --db var/acceptance/platform.db \
  --out docs/upgrade-v2/evidence/acceptance/dispatch-compare-2026-11-10.json
```

结果：**14 条真实对话，level 一致 14/14（100%）**，`zero_level_diff=true`。
不一致分类器仍保留（覆盖显式档位/深析/开放问题/报告/能力缺口等）；本次 0 条不一致。
对比为补齐 `has_index/question_type` 后新增“无索引 T2 → A2”规则；dispatch **仍是影子层**，
没有替换 `core.handle_turn`，因此运行时产物不变，`level` 仍是展示标签。

## 运行时影子接线（2026-11-10 晚补）

`agent_api._attach_dispatch_shadow` 已在聊天运行时接线（`core.handle_turn` 主路径与 assistant 回退路径）：
每轮都调用 `dispatch()`，把 `{level, oracle_level, match, reasons, applied:false}` 写进消息 payload 与响应
`dispatch_shadow`。**`applied=false`：不改变 ladder/执行/回答**，`level` 仍是展示标签；异常只落
`dispatch_shadow.error`，不影响对话。

真实复核（`shadow-runtime-2026-11-10.json`）：

| 问题 | 路由 level | dispatch level | match |
|---|---|---|---|
| 你好，你能做什么？ | A0 | A0 | true |
| 铁路：有没有人进入轨道？ | A2 | A2 | true |
| 公路：帮我生成完整分析报告 | A3 | A3 | true |

因此 T086 的“接线”是**影子接线**，不是替换 `core.handle_turn` 的 P8 迁移。

## 可复现命令（不含任何密钥）

```bash
# 复制验收 DB/密钥 + 媒体符号链接（var/ 已被 gitignore）
# 然后运行本目录脚本生成证据（脚本位置见 /tmp/acceptance_*.py 属一次性运行件，未入库）
```

**未做**：真实 ASR 转写（无 faster-whisper/权重）；A4 真实子执行器；GT 标注；60 秒基准。
