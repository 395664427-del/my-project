# references/ 来源清单

`references/` 下的内容为**第三方借鉴资料，只读不修改，不随本仓库分发**（已在 `.gitignore` 中排除）。
本地阅读时按此清单复原；需要更新时用下方命令拉取。

## 对标项目

| 目录 | 上游 | 本地锁定提交 | 用途 |
|------|------|-------------|------|
| `PANDA/` | https://github.com/showlab/PANDA | `$(git -C references/PANDA rev-parse --short HEAD 2>/dev/null)` | NeurIPS 2025 通用 VAD；**代码未放出**（repo 只有 README），方法论对标读 `papers/` |
| `SeeUnsafe/` | https://github.com/ai4ce/SeeUnsafe | `$(git -C references/SeeUnsafe rev-parse --short HEAD 2>/dev/null)` | 交通事故事故分析；借鉴**视觉提示增强**（GroundingDINO+SAM 框选叠加） |
| `ai_video_stream/` | https://github.com/jin38324/ai_video_stream | `$(git -C references/ai_video_stream rev-parse --short HEAD 2>/dev/null)` | MIT；借鉴 SSIM 关键帧去冗、事件分级告警、摘要聚合 |

## 论文

| 文件 | 来源 |
|------|------|
| `papers/PANDA-generalist-vad-2509.26386.pdf` | arXiv 2509.26386（PANDA，NeurIPS 2025） |
| `papers/cascading-multi-agent-vad-2601.06204.pdf` | arXiv 2601.06204（Cascading Multi-Agent VAD） |

## 复原命令

```bash
# 对标项目（浅克隆到 references/）
git clone --depth 1 https://github.com/ai4ce/SeeUnsafe.git references/SeeUnsafe
git clone --depth 1 https://github.com/jin38324/ai_video_stream.git references/ai_video_stream
git clone --depth 1 https://github.com/showlab/PANDA.git references/PANDA
```

> 借鉴边界（设计文档附录 A.2）：只取方法论与工程形态，**不复制代码进 `src/`**；确有复用价值的部件按"重写 + 注释标注来源"处理。
