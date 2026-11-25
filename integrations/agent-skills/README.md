# Agent Skills（可移植交付物）

本目录存放**打包后的** Agent Skill，供复制到云端 / CI / 其他符合
[agentskills.io](https://agentskills.io/specification) 的运行时使用。

| Skill | 说明 | 安装 |
|---|---|---|
| `panoptes-probe/` | 视频问答回归测试台（探针批次 / 质量门 / 基线对比） | 复制到运行时的 skills 目录，或 `python3 scripts/build_probe_skill.py --install ~/.dsh/skills/panoptes-probe` |

## 不要直接改这里

`panoptes-probe/` 是**生成产物**，源文件在仓库内：

```
scripts/probe.py
scripts/probe_suite/**.py
docs/probe-suite/RUNBOOK.md
docs/probe-suite/skill/{SKILL.md,CLOUD.md,example-6x2/**}
```

改源文件后重新生成并校验：

```bash
python3 scripts/build_probe_skill.py           # 重新打包
python3 scripts/build_probe_skill.py --check   # CI：与源码不一致则失败
python3 scripts/build_probe_skill.py --install ~/.dsh/skills/panoptes-probe
python3 scripts/build_probe_skill.py --archive   # dist/panoptes-probe-<version>.zip
```

`MANIFEST.json` 记录每个文件的 sha256；`--check` 会报 missing / unexpected / drift。

## 云端使用

见 `panoptes-probe/references/CLOUD.md`：只需要 Python 3.11+、平台地址与 token；
没有源码仓库、没有 `var/platform.db` 也能跑（`doctor` 跳过、事件计数留空，其余指标全走 HTTP）。
