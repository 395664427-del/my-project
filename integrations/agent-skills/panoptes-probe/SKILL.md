---
name: panoptes-probe
description: >-
  Reproducible bilingual regression probes for a Panoptes video-analysis platform.
  Turns a video directory plus verification questions into a frozen suite, preflights
  service/auth/videos, runs async investigation chats with resume and a canary
  timeout, audits deliverability gates (empty lead conclusion, promise-as-answer,
  falsely marked answered), diffs against a baseline, and reports stability / latency /
  cost. Use when asked to rerun the 6x2 hard probes, regression-test a platform build,
  or compare two probe batches. 触发：跑探针、回归测试、重测平台、对比批次、视频问答稳定性。
license: Proprietary
compatibility: Python 3.11+ and network access to the platform API. Vendored scripts are stdlib-only; video upload additionally needs `requests`.
metadata:
  author: panoptes
  version: "1.0.0"
---

# Panoptes probe harness（视频问答回归测试台）

把一个视频目录 + 一组可判定问题，跑成一批**可审计、可对比、可复现**的探针结果。

**它测什么**：能不能交付（有正文/有结论/不是过程话/终态一致）、稳不稳（同题同素材多次运行）、
多快多贵（墙钟、calls、token）、跨 build 的差异。

**它不测什么**：准确率。素材没有人工唯一真值标注，单模型或双模型复核都不构成独立 GT。
任何“结论对不对”都必须回到人工复核；报告里必须保留这条口径。

运行脚本在本 skill 目录的 `scripts/` 下。下文用 `PROBE` 代指：

```bash
PROBE="python3 <本 skill 目录>/scripts/probe.py"
```

## 先读（按需）

| 场景 | 读什么 |
|---|---|
| 完整方法论、质量门口径、历史批次结论 | `references/RUNBOOK.md` |
| 部署到云端 / CI / 另一台机器 | `references/CLOUD.md` |
| 只想立刻跑一轮 | 本文件下面的 Quickstart |

## Quickstart（4 步）

```bash
# 1) 目录 + 问题 -> suite 骨架（离线；--prompt-zh/--prompt-en 可统一填同一问题）
$PROBE init --dir /data/clips --out /tmp/suite.json --langs zh en \
  --prompt-zh "有没有人摔倒？给出秒数，看不清就说看不清。" \
  --prompt-en "Did anyone fall? Give the seconds; say so if unclear."

# 2) 解析素材身份：按平台库 name 匹配，匹配不到就上传（只传一次，中英复用）
$PROBE resolve --suite /tmp/suite.json --ingest

# 3) 起飞前自检：服务/鉴权/视频/prompt 指纹；本机可用 --doctor --ensure-service
$PROBE preflight --suite /tmp/suite.json

# 4) 执行（默认串行、可 resume；repeat 2 才有稳定性结论；首例当金丝雀）
$PROBE run --suite /tmp/suite.json --repeat 2 --canary-timeout 1200
```

产物在 `out_dir`（默认 `var/probe/<name>`）：`cases/<key>.{md,json,run.json,trace.json,events.json}`、
`summary.json`、`SUMMARY.md`、`AUDIT.md`。跑完先看 `AUDIT.md`。

## 常用分支

| 目标 | 命令 |
|---|---|
| 只跑某几条 / 某语言 | `run --suite S --case 01_red --lang zh` |
| 断点续跑 | 默认 resume；重跑超时/失败用同一命令 |
| 只看质量门，不改产物 | `audit --run DIR --strict`（有 blocker 退出码 1） |
| 与历史批次比 | `compare --baseline OLD --new NEW --suite S` |
| 重算 summary/audit | `collect --run DIR --suite S` |
| 改完 harness 自检 | `selftest`（假平台，不调模型） |
| 看矩阵/指纹（不联网） | `plan --suite S` |

`compare` 自动识别三种历史产物布局（`cases/<key>.json`、`<key>.json`、`<key>/meta.json`），
并逐条检查 prompt 指纹；指纹不同会标“不可比”。

## 从“要求”到 suite 的硬规则

1. **一次只问一个可判定观察点**：有没有红/粉上衣、有没有举手机、第几秒、画面左/中/右。
2. **允许否定**：写明“看不清就直说看不清，不要猜”。
3. **说清不看的范围**：“只看观众席，不看比赛”“只看 26–31s 碰撞窗口”。
4. **中英各自可独立回答**：问的秒数/位置/对象必须一致，句式不必逐字对应。
5. **不预设答案**：写“有没有人闯红灯，给出秒数”，不写“请确认有人闯红灯”。
6. **离散/偏心证据用窗口问题**：“9.0–12.5s 器械是否出画”比“有没有异常”可判得多。

`expect` 可按 case 覆盖默认门：`{"lead_conclusion": true, "min_chars": 600}`。

## 不可谈判的纪律

- **不在批次运行中重启平台**：重启会把在飞轮次如实标 failed。`service restart` 会检查活锁并拒绝。
- **首例金丝雀**：`--canary-timeout`（默认 1200s）到点仍无终态 → 判定平台不健康、中止整批、退出码 2。
  不要绕过它继续烧剩余用例。
- **协议钉死**：同 `video_id`、同 prompt（sha 比对）、`effort`/`mode` 不变、zh/en 分开统计、
  `Prefer: respond-async` + 轮询。换档位/换素材 = 不可比。
- **超时不静默重试**：记为 `timeout` 并保留已有正文；要新样本用 `--repeat` 或换目录。
- **凭证只从环境/文件读**：不写进仓库、不进产物、不打印。
- **不宣称准确率**：本套件的所有数字都是可交付性/稳定性/成本，不是精度。

## 质量门（blocker 会失败）

| gate | 触发 | 含义 |
|---|---|---|
| `lead_empty` | 有结论小节但正文 < 20 字符 | 首屏空白 |
| `promise_as_answer` | “我会/我将去复核”“I'll re-check…”开头且总量 < 600 字符 | 过程话当终稿 |
| `false_positive_answered` | 终态 completed/answered 但正文命中上两条 | 诚实性假阳性 |
| `no_answer` / `timeout` / `failed` | 空正文 / 未终态 / 终态失败 | 不可交付 |
| `short_answer` / `answer_truncated` / `degraded` | 低于 `min_chars` / 疑似截断 / 运行降级 | warn，必须被看见 |

审计通过 ≠ 结论正确：它只证明“有正文、有结论、不是过程话、终态一致”。

## 云端移植

```bash
export PANOPTES_BASE_URL="https://panoptes.example.com"
export PANOPTES_SESSION_TOKEN="<由密钥管理注入>"
python3 <skill>/scripts/probe.py preflight --suite /tmp/suite.json --db ""
```

- base_url 优先级：`--base-url` > `PANOPTES_BASE_URL` > suite 里的 `platform.base_url`。
- 鉴权：`PANOPTES_SESSION_FILE` / `PANOPTES_SESSION_TOKEN` / suite 的
  `platform.username`+`PANOPTES_PASSWORD`；本机有仓库时还可回退 bootstrap 账号。
- 云端通常没有仓库和 `var/platform.db`：`doctor` 自动跳过，`event_counts` 为空，其余指标
  全部来自 HTTP，不受影响；需要事件计数时用 `--db` 指到可读的 DB。
- `service` 子命令只用于本机开发；远端 `--ensure-service` 会明确拒绝，不会尝试部署。
- 安装：把整个 skill 目录复制到运行时的 skills 目录（DSH: `~/.dsh/skills/`；
  Claude Code 等: `.claude/skills/`），或放进 CI 镜像固定路径。详见 `references/CLOUD.md`。

## 故障处理

| 现象 | 处理 |
|---|---|
| 首例 timeout / 批次中止（退出码 2） | 平台或网关不健康。查服务日志/网关，不要连跑剩余用例；修好后 `run` 会 resume |
| `unauthenticated` / 401 | token 过期或指向错环境；换 token 后重跑，不要用旧产物下结论 |
| `capability_gap:model_endpoint` / ReAct 静默回退 | 网关白名单/端点没配好；本机 `preflight --doctor` 会 blocked |
| blocker 集中在 `lead_empty`/`promise_as_answer` | 系统缺陷，先修再录屏/写结论；不要用手工补答案掩盖 |
| `compare` 标“不可比” | prompt 或 video_id 变了；回到同一基线口径再跑 |
| 上传失败 / 无写权限 | 用只读账号复用库里已有 video_id，不要绕过租户隔离 |

## 交付时固定附带

`SUMMARY.md`（逐用例状态/耗时/成本/门）、`AUDIT.md`（blocker/warn）、`DIFF.md`（与基线对比，
如果有基线）、`summary.json`（机器可读），以及**未验证项清单**和“不是准确率”的口径声明。
