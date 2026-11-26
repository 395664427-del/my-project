# T-20261110-02 · 阶段 0 真实轨迹证据（Video Agent Loop）

**日期**：2026-11-10（通宵执行）
**环境**：真实模型网关（火山方舟 `*.volceapi.com`，档案 `deepseek-v4.1-flash`，vision=1）；
平台验收副本 `var/acceptance/`（`platform.db` + 密钥副本 + 媒体副本，均不入 Git）。
**判定口径**：只评「像不像人在看」——是否默认进入同一条循环、是否有粗看→定位→精看、
是否列出未看区间、是否把「没看」说成「没有」。**不评**行业召回/准确率。

## 结论表

| ID | 素材 | 问题 | 结果 | 轨迹 |
|---|---|---|---|---|
| T-road | `jilin_tonghua_rear_end.mp4` 42.58s | 到底有没有碰 | **通过**：A2 / `executed=agent_loop`；motion_map 全片 0–42.6s（峰值 23.29s）→ dense_frames 21.5–25.5s → scan 全片；41.7s；回答给时刻、平台 near_miss 记录与未细看区间；建议全流程而不是自动当成功 | `trace-road.json` |
| T-rail | `30feb…mp4` 19.29s | 有没有人上轨 | **通过**：A2 / `agent_loop`；motion_map 全片（峰值 12.19s）→ scan 0–19.3s → dense/zoom 11–19s；28.4s；未澄清、未误跑 traffic 报告；列出未细看 8–9s；建议轨道全流程 | `trace-rail.json` |
| T-film | 小城之春 1948 · 10min 切片（60–660s） | 主要人物和关系 | **通过（观察级）**：motion_map 全片 → scan 600s → 24 次取证（12 个 dense/zoom + 4 个 scan + 2 次 OCR），136.1s；明确“没有对白字幕、未做音频识别、不编台词”；关系只写同场共现/互动形态；不给身份；建议电影叙事索引 | `trace-film.json` |
| T-multi | 两段同路口视频 | 白车是否同一线索 | **blocked（不通过，未勾成通过）**：默认判定 A4 计划待确认（36.7ms，无执行）；A4 真实子执行器本卡未合并。证据见 `blocked-multi.json`；033 已记录 dossier 重复铁路事件、缺公路子事件 | `trace-multi.json` |

## 代码主路径（本卡）

- `agent/loop/runtime.py`（新增）是唯一控制面：
  - `should_use_agent_loop()`：有视频、单视频、非纯检索/元数据/显式报告 → `agent_loop`；
    A0/A1 只留给无视频或纯检索；A3/A4 只留给显式报告/多视频/写操作。
  - `for_video()`：取证预算 = 视频时长比例 × 用户档位，下限 4 次
    （1 次全片 `motion_map` + 至少 3 次 scan/dense/zoom），上限可配。
  - `note_coverage()` / `unseen()` / `not_fine()` / `answer_footer()`：每次工具调用即时写
    六分区覆盖图；回答末尾由确定性代码列出「未看/未细看区间」，不依赖模型记忆。
- `agent/core.py`：删除 `_deep_decision` 按题型选择 deep/单轮/ReAct 的主路径；
  `handle_turn` 有视频默认调同一个 `observe_agent`。显式异步深推理（无 observe_agent）
  仍走 012 控制器以维持 `reasoning.trace@2` 契约，但不在默认聊天主路径。
- `agent/agent_runtime.py`：每次取证工具调用后写 `working_set`；下一轮提示词只给
  覆盖图 + 目标，不重塞历史像素；预算与提示词读同一个数。
- `agent/memory.py`：`coverage/unseen/not_fine/evidence_budget` 随 assistant 消息落库/读取。
- `agent/composer.py`：A2 覆盖声明带 `unseen` 与 `coverage_map`。
- `agent/doctor.py`：缺能力印 `capability_gap`（gateway/vision/weights/index/…），不静默 A0。
- `agent/eyes_tools.py`：`motion_map` 不再被场景窗口上限截断（零 token 的全片定位必须可用）。
- `platform/config.py`：`PANOPTES_AGENT_LOOP`、`*_EVIDENCE_CALLS_PER_MINUTE/FLOOR/CAP`。

## 复现

```bash
# 1) 单元/契约/属性测试（完整输出必须落文件）
.venv/bin/python -m pytest tests/unit tests/contract tests/property -q -o addopts="" \
  > docs/upgrade-v2/evidence/acceptance/T-20261110-02/pytest-final.log 2>&1
echo "EXIT:$?" >> docs/upgrade-v2/evidence/acceptance/T-20261110-02/pytest-final.log

# 2) 真实轨迹（读取 var/acceptance；不打印密钥）
.venv/bin/python scripts/t20261110_02_trace.py --case road
.venv/bin/python scripts/t20261110_02_trace.py --case rail
.venv/bin/python scripts/t20261110_02_trace.py --case film   # 需先准备 10min 切片 v_2b40980048c87e75
.venv/bin/python scripts/t20261110_02_trace.py --case multi
```

T-film 切片准备（素材在仓库外，切片/DB 行在已忽略的 `var/acceptance/`）：

```bash
mkdir -p var/acceptance/uploads/t_4595b265729b0b22/u_aea06b77ab58b4e2/v_film10
ffmpeg -ss 60 -t 600 -i "/Users/jameswang/Desktop/公版电影/小城之春.1948.彩色修复.国产公版.mp4" \
  -c copy var/acceptance/uploads/t_4595b265729b0b22/u_aea06b77ab58b4e2/v_film10/film10.mp4
# 再用 repo.create_video(...) 登记 v_2b40980048c87e75（600s/24fps/1280x720）
```

## 边界（不得夸大）

- 这是观察级轨迹，不是事件定性；T-road 的「没看到接触」**不等于**「没有接触」，
  回答本身已声明抽样可能漏掉 1–2 帧的擦碰，并建议全流程测量。
- 单次真实网关样本，不是召回率/准确率结论。
- T-multi 明确 blocked，A4 真实子执行器仍未接。
- 电影切片只做画面观察；无 ASR/对白，人物身份未确认。
- 显式 `mode=deep` + `Prefer: respond-async` 仍由 012 有界控制器执行（trace@2 契约），
  默认聊天主路径不经过它。
