# 002 真实视频验证记录（2026-10-20）

> 目的：用本机真实视频验证 harness 是否真的在跑，并记录 agent 路径与确定性管线的
> 实际表现。**本记录不做“M2 已完成”的结论**——harness 通过，但事件级召回未达 SC-001。

## 环境

- openjiuwen `0.1.11`，平台 `platform/harness` + `pipeline/agent_stage`
- 网关：火山方舟 OpenAI 兼容端点（`...volceapi.com/v1`），凭证仅运行时读取
- 模型：`deepseek-v4.1-flash`（快档与强档；平台系统档案同配置）
- 数据：`eval/videos/*.mp4`（`gt_v2.yaml` 的 5 段种子）
- 命令（每段视频单独输出目录）：

```bash
python -m panoptes.cli analyze eval/videos/<file>.mp4 \
  --out /tmp/panoptes-real-<name>/analyze --pack traffic --lang zh \
  --fast-model deepseek-v4.1-flash --strong-model deepseek-v4.1-flash \
  --progress-file /tmp/panoptes-real-<name>/progress.jsonl \
  --call-log /tmp/panoptes-real-<name>/llm_calls.jsonl \
  --agent-log /tmp/panoptes-real-<name>/agent_run.jsonl --agent-decisions auto
```

## 结果

| 视频 | GT（事件级） | 本次输出 | 调用/输入 token | P2 agent |
|---|---|---|---|---|
| `jilin_tonghua_rear_end` | 2 起 collision：4.6–5.8s、12.2–14.8s | **0 事件** | 24 / 53,542 | 3 个候选全部 reject |
| `car_into_truck_hood` | 1 起 collision：20.5–22.0s | 1 起 **险情/疑似**：17.7–24.7s | 20 / 41,934（首次） | 2 个候选 escalate |
| `motorcycle_into_van` | 1 起 collision：2.0–4.5s | 1 起 **险情/疑似**：17.0–28.0s | 24 / 65,403 | 2 个候选 escalate |
| `highway_multicar_pileup` | 无 collision（只有 18.0–18.5s 险情） | **0 事件** | 17 / 43,789 | 1 个候选 escalate |
| `van_lane_change_rear_end` | 1 起 collision：20.0–26.0s | 1 起 **险情/疑似**：36.5–43.5s | 29 / 67,709 | 2 个候选 escalate |

负样本（highway）正确为 0 事件；四段正样本都没有按 GT 定型和定位，**SC-001 未通过**。

## Harness 验证（这轮真正通过的部分）

- 5 段视频的 P2 运行均为 `engine_path=openjiuwen.ReActAgent`、`status=succeeded`。
- 每次运行都真实调用了 `get_p2_evidence`，部分运行还调用了 `get_l0_signals` /
  `get_pack_policy` / `get_budget_state`；工具步骤写入了 `agent_run.jsonl`。
- 决策记录包含 `subject/decision/reason/triggers/from_tier/to_tier/evidence`；
  越界/缺证据的裁决会逐候选回退。
- 修复后 P2 用量可经 SDK `AFTER_MODEL_CALL` 回调取得并写入台账：
  `truck2` 3390/603、`moto` 4539/719、`highway` 3242/359、`van` 3412/396。
- 修复多触发器时 `Candidate.trigger` 只存第一个导致“升档不一致”的告警；truck 复跑后告警消失。
- P3 使用 `qwen3.7-max` 时网关返回 400（`Unexpected item type in content`，图像 content
  不被该模型接受）；改用平台档案的 `deepseek-v4.1-flash` 后 P3 成功，报告不再出现
  “P3 解析失败”。**平台任务走档案配置，不会默认用 qwen 强档；本地 CLI 需显式传
  `--strong-model`。**

## 暴露的管线问题（不属于 harness，但阻塞 M1/SC-001）

1. **P1 候选合并丢失 GT 窗口**（van）：
   14 个连续模型命中窗（2.0–48.0s）被 `_merge_group` 合并成一个长候选，随后
   “长候选收窄”只取最强 L0 突变（40.0s），最终候选 36.5–43.5s，GT 20–26s 被丢掉。
   模型在 18–23s、22–27s 已明确说“碰撞”，但候选阶段没有保留这些子窗口。
2. **L4 测量收口把真实碰撞判成正常/险情**（moto、truck）：
   - moto 的 GT 窗 [0,8] 模型判 `contact`，L4 测得 `normal`（gap 176px）→ 事件被丢弃；
   - truck 的 P3 叙事为“遮盖物覆盖挡风玻璃、车速 119→0”，L4 测得 `near_miss`
     （impact=True，gap 224px）→ 只能出“险情/疑似”。
   - `_seed_box` 的左右固定种子跟踪不到碰撞对象/碎片，间隙曲线不可信；需要在测量
     结果里显式标注“跟踪质量不足”，或引入候选 ROI/实体框作为 L4 输入。
3. **jilin 的低严重度碰撞在 P1 完全未命中**（0 个模型命中窗）：与 gt_v2 记录的
   “接触区仅几十像素、10fps 与增强提示词均漏检”一致，需要 L3a ROI 放大 / L3c
   视觉提示或运动特征通道兜底。
4. **48s 视频触发预算降级**（van）：fps 10→6、窗口 5→8s，报告已如实记录；
   但降级发生在 P0 前置，后续召回进一步受损，需要在评测里单独归因。

## 结论

- **Harness 层可以对外说“真的在跑”**：角色装配、工具调用、决策留痕、运行记录、
  token 归因、诚实回退都有真实运行证据。
- **不能说“M2 完成”或“M1 验收线在 agent 路径上保持”**：本次 5 段种子的事件级召回
  未达标。下一步应先修 P1 候选切分与 L4 跟踪质量，再用同一组视频复跑对比。
