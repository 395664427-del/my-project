# 云端 / CI 移植指南（panoptes-probe）

本 skill 只依赖 Python 3.11+ 标准库和平台 HTTP API；**不需要源码仓库、不需要本机 GPU、不需要数据库**。
上传视频时额外需要 `requests`（可选；只读复用已有 video_id 时不需要）。

---

## 1. 安装到运行时

把整个 skill 目录放到运行时的 skills 目录：

| 运行时 | 目录 |
|---|---|
| DeepSeek Harness | `$DSH_HOME/skills/panoptes-probe/`（默认 `~/.dsh/skills/`） |
| Claude Code | `<project>/.claude/skills/panoptes-probe/` 或 `~/.claude/skills/` |
| 其他 agentskills.io 兼容客户端 | 见该客户端的 skills 目录约定 |
| CI / 容器 | 任意固定路径，例如 `/opt/panoptes-probe/`，调用其 `scripts/probe.py` |

安装后自检：

```bash
python3 /opt/panoptes-probe/scripts/probe.py --help
python3 /opt/panoptes-probe/scripts/probe.py selftest   # 假平台，不调模型，约 10s
```

`selftest` 通过说明脚本完整、路径无关；它不验证真实平台。

---

## 2. 环境变量

| 变量 | 必需 | 说明 |
|---|---|---|
| `PANOPTES_BASE_URL` | 是（或 `--base-url`） | 平台根地址，如 `https://panoptes.example.com`；不能指向需要改写路径的反代（脚本直接拼 `/api/...`） |
| `PANOPTES_SESSION_TOKEN` | 二选一 | 平台会话 JWT（`panoptes_session` 的值） |
| `PANOPTES_SESSION_FILE` | 二选一 | 存放 token 的文件路径（推荐由密钥管理挂载并轮换） |
| `PANOPTES_USERNAME` + `PANOPTES_PASSWORD` | 可选 | 用账号密码登录；密码只从环境读，不落盘 |
| `PANOPTES_REPO_ROOT` | 可选 | 有源码仓库时用于 bootstrap 鉴权 / `doctor`；云端一般不需要 |
| `PANOPTES_PROBE_DB` | 可选 | 覆盖 `--db`，指向可读的 `platform.db` 才有事件计数 |

鉴权顺序：token 文件 → env token → suite 的 `platform.username`+`PANOPTES_PASSWORD` → 本机 bootstrap 账号
（仅当 Python 能 `import panoptes`）。401 会自动重认证一次；token 过期请换 token 源，不要复用旧 token。

**租户/权限**：token 决定可见的视频与任务。CI 建议用只读服务账号：

- 只复用库里已有 `video_id`：不需要上传权限；
- 需要上传：账号必须对该租户有写权限，且存储配额足够；
- 不同租户的 `video_id` 不通用，换环境要重新 `resolve`。

---

## 3. 云端会缺什么（都能优雅降级）

| 能力 | 无仓库/无 DB 时 |
|---|---|
| `preflight --doctor` | 自动跳过（明确返回 `skipped`），其余检查照常 |
| `event_counts`（planned/executed/revised…） | 为空；需要时用 `--db` 指向只读 DB |
| `service start/restart` | 只用于本机；远端 base_url 会拒绝，不要在 CI 里用 |
| 录屏成片 | 不在本 skill 范围；先 `audit --strict` 无 blocker 再录 |

`status`、成本、token、正文、质量门、稳定性、对比**全部来自 HTTP**，不依赖本地文件。

---

## 4. CI 模板

```bash
#!/usr/bin/env bash
set -euo pipefail

SKILL=/opt/panoptes-probe
SUITE=/work/suite.json
OUT=/work/probe-runs/$(date +%Y%m%d-%H%M%S)

# 首轮（或换素材）：目录 -> suite -> 解析
python3 "$SKILL/scripts/probe.py" init \
  --dir /work/clips --out "$SUITE" --langs zh en \
  --prompt-zh "有没有人摔倒？给出秒数，看不清就说看不清。" \
  --prompt-en "Did anyone fall? Give the seconds; say so if unclear."
python3 "$SKILL/scripts/probe.py" resolve --suite "$SUITE" --ingest

# 自检（失败即退出；doctor 不在云端跑）
python3 "$SKILL/scripts/probe.py" preflight --suite "$SUITE" --db ""

# 跑批：首例 20 分钟不终态就中止（退出码 2），总时长 4 小时封顶
python3 "$SKILL/scripts/probe.py" run --suite "$SUITE" \
  --out "$OUT" --repeat 2 --canary-timeout 1200 --max-minutes 240

# 质量门：有 blocker 让流水线红
python3 "$SKILL/scripts/probe.py" audit --run "$OUT" --strict

# 有基线时对比
python3 "$SKILL/scripts/probe.py" compare \
  --baseline /work/probe-runs/baseline --new "$OUT" --suite "$SUITE"
```

退出码：`0` 无 blocker；`1` 至少一个 case 有 blocker / 运行失败；`2` 用法、环境或
金丝雀中止（平台不健康）。CI 建议对 `2` 单独告警：这是“环境坏了”，不是“被测系统回归”。

### 容器片段

```dockerfile
FROM python:3.12-slim
COPY panoptes-probe /opt/panoptes-probe
RUN pip install --no-cache-dir requests   # 只有需要上传视频时才要
ENTRYPOINT ["python3", "/opt/panoptes-probe/scripts/probe.py"]
```

```bash
docker run --rm -v /data/clips:/clips:ro -v /data/runs:/runs \
  -e PANOPTES_BASE_URL -e PANOPTES_SESSION_FILE \
  panoptes-probe run --suite /clips/suite.json --out /runs/x
```

---

## 5. 容量与限流

- **串行执行**：一次一个 case（平台侧并发会让成本账串账），12 条探针通常 35–40 分钟；
  `--max-minutes` 必设，避免测试卡死拖住 CI。
- **轮询 5s**：与历史口径一致；调密会打爆会话限流（登录也有 IP 限流）。
- **单条超时**：suite `timeout_s` 默认 2400s；云端建议配合 `--canary-timeout 1200`。
- **成本**：每次运行会真实调用模型；`summary.json` 里按 case 记录 calls/输入/输出 token，
  可用它做预算告警。不要为了“凑一条好结果”反复重跑同一素材。

---

## 6. 安全与数据

- **不要**把 token 写进 suite、命令行历史、日志或报告；只用环境变量/挂载文件。
- 报告正文是模型对**真实监控素材**的描述，可能含敏感信息：产物目录按内部数据处理，不进公共制品库。
- 上传的视频会进入平台对象存储与租户库；测试素材用完应清理（平台删除接口），不要留跨租户副本。
- 不要在 CI 日志里 `cat` 完整答案；需要排障时打印长度、状态、质量门码即可。

---

## 7. 移植验收清单

- [ ] `probe --help` 正常，`probe selftest` 通过
- [ ] `preflight` 报 `ok`，`videos.missing` 为空，prompt 指纹符合基线
- [ ] 首例在 `canary-timeout` 内终态；产物含 `cases/*.md/json/run.json/trace.json`
- [ ] `audit --strict` 结果与预期一致（已知缺陷应稳定复现，不是偶发）
- [ ] `compare` 能读旧基线；prompt 指纹一致（否则标“不可比”）
- [ ] 报告带“不是准确率”的口径声明与未验证项清单
