# 011 发布检查单与回滚预案

## 1. 发布前

- [ ] `ruff check src tests`
- [ ] `pytest tests/unit tests/contract tests/integration -q`
- [ ] `python web/tools/smoke.py`
- [ ] `python scripts/i18n_audit.py`
- [ ] `python web/tools/a11y_audit.py`
- [ ] `python scripts/freeze_agent_baseline.py`（确认 SC-005/015/016 是否仍不足）
- [ ] 任何 prompt/model/pack 参数变更附 `gt_v2` 对比表
- [ ] 迁移只做加法（v6–v10：计划/证据/Claim/路由/包版本/Recipe/运行/预警/反馈/边缘冲突/扩展）

## 2. 部署

1. 备份数据库与对象存储清单；
2. 部署新镜像（API/worker 同版本）；
3. 启动时迁移自动执行；检查 `/api/health/ready`；
4. 检查 `/api/agent/capabilities`：`quality=unknown` 是正常状态，不是故障；
5. 检查 `/api/agent/deployment` 与 profile 声明一致；
6. 冒烟：登录 → A0 提问 → A3 计划 → 确认（有模型时）→ 证据/报告。

## 3. 回滚

- 应用：回滚到上一镜像（数据库向前兼容，保留新增表/列）。
- 包：`POST /api/agent/packs/{pack_id}/rollback` 指定上一版本。
- 计划/动作：未确认的计划不会产生任务；已执行动作不可“撤销”，需按审计记录人工处理。
- 若模型网关故障：保留检索/元数据路径；A2/A3 标注 `capability_unavailable`，不得写成“未检出”。

## 4. 发布后观察

- `agent_run_records`：降级与失败比例；
- `recipe_runs/degradations_json`：预算/超时/解析失败；
- `routing_decisions`：是否有静默替换（应为空）；
- `citation_unresolved` 错误：应阻止发布，不应出现；
- `edge_sync_conflicts`：未解决冲突数。

## 5. 当前未验证项（不得写成已完成）

- 100 条多模态检索查询集、20 条黄金路径任务集（SC-005/015/016）；
- 真实模型网关上的 A3 端到端回归（本地 CI 无凭证）；
- D-FINE 11 类权重、30 段 VRU 召回、真实翻车/同车道追尾正样本；
- 真实边缘节点 24 小时断网与恢复同步；
- MCP/A2A 官方 SDK 互通与多副本 SSE。
