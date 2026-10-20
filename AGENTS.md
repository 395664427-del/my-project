# AGENTS.md · 给 AI 编码代理的仓库说明

你是本仓库的编码代理。先读：

1. `.specify/memory/constitution.md`（硬约束）
2. `docs/architecture.md`（边界与数据流）
3. 当前 feature 的 `specs/NNN-*/spec.md`、`plan.md`、`tasks.md`

## 不可违反

- **绝不提交/打印/读取外泄**：`.env`、`var/secret.key`、`var/jwt.key`、`var/media.key`、
  `credentials/`、`oauth/`、任何真实 API Key。不要 `git add -A`。
- **凭证纪律**：模型 Key 只经运行时内存/加密库；日志、审计、报告、测试快照不得出现明文。
- **租户隔离**：新增查询必须同时带 `tenant_id + user_id`（内容）或 `tenant_id`（配置）；
  跨用户/跨租户与不存在同形 404。
- **诚实降级**：失败不得写成“未检出/成功”；agent 回退必须带 `engine` 与原因。
- **双语**：新增用户可见字符串必须同批补 zh/en。
- **场景包边界**：领域词汇/阈值/提示词放 `scenario/packs/`，不要写进 P0–P6 或平台层。

## 修改前检查

```bash
ruff check src tests
pytest tests/unit -q
```

改平台/任务/存储后跑：

```bash
pytest tests/integration tests/contract -q
python web/tools/smoke.py
```

## 当前真实状态（不要夸大）

- 003 平台后端：功能完整，云部署安全门已在本轮补齐（SSRF/登录限流/Cookie/子进程隔离/Compose 收口）。
- 002 Agent 运行时：**部分实现**。已落地对话 ReAct（只读工具、工具轨迹、回退、证据帧 OCR/VQA）；
  **未落地** Opsis/Skopos 阶段内 ReAct、`agent_runs/agent_steps/agent_decisions`、角色工具策略、
  跨轮上下文引擎、任务规划。不要把确定性 P0–P6 管线说成“agent 调度”。
- 004 检索、006 评测：规格阶段。

## 提交前

- 按主题分组；设计稿/截图/原型不要和代码混在一个提交。
- 涉及提示词/模型/管线参数：附 `gt_v2` 回归对比表。
- PR 使用 `.github/PULL_REQUEST_TEMPLATE.md`。
