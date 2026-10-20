# 贡献指南 · Contributing

本仓库是**规格驱动（SDD）**的视频异常分析平台。动手前先读：

1. [项目宪法](.specify/memory/constitution.md)（不可协商条款）
2. [架构入口](docs/architecture.md)
3. 对应的 `specs/NNN-*/spec.md` 与 `plan.md`

## 本地开发

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -e ".[dev,storage,agent,redis]"
# 或使用锁定依赖（推荐）：uv sync --frozen --all-extras
```

`storage` 是 S3/MinIO、`agent` 是 openjiuwen ReAct、`redis` 是多副本共享限流。只做单元测试时
可以少装 extras，但**不要让 CI 静默跳过 agent 测试**。修改依赖后运行 `uv lock`，并把
`uv.lock` 的 diff 一起提交。

### 必跑门禁

```bash
ruff check src tests
pytest tests/unit tests/integration tests/contract -q
python web/tools/smoke.py          # 前端 14 页冒烟（零控制台错误 + 双语缺翻 0）
./scripts/check-secrets.sh        # 工作区密钥扫描
```

提交前不要运行 `git add -A`：仓库里有设计稿、原型、截图和本地 `deploy/.env`，必须按主题分组审查。

## 代码边界

| 文件/目录 | 职责 | 不要放什么 |
|---|---|---|
| `platform/app.py` | HTTP 语义、认证、语言协商、错误形状 | 新增长段业务逻辑或裸 SQL |
| `platform/repo.py` | 所有 SQL 与租户/用户过滤 | HTTP 概念（Request/Response） |
| `platform/tasks.py` / `worker.py` | 队列、租约、子进程执行 | 模型/提示词细节 |
| `platform/modelconfig.py` | 模型档案、解析、连通性测试、端点安全 | 领域事件词汇 |
| `platform/agent_runtime.py` | openjiuwen 对话 ReAct、只读工具、回退 | 写操作、任意文件/命令执行 |
| `pipeline/` | P0–P6 确定性管线 | 多租户/HTTP/存储逻辑 |
| `scenario/packs/` | 领域事件、阈值、提示词、双语字段 | 平台级安全策略 |

新增领域能力优先改场景包，不改 P0–P6 骨架（宪法 Principle VII）。

## 安全规则（硬性）

- 凭证只运行时注入内存：不打印、不写日志/报告/产物、不提交。
- 新增任何用户可控 URL（模型端点、webhook、回调）都必须过 SSRF 校验：
  只允许 http(s)、生产只允许 HTTPS、拒绝私网/环回/链路本地/保留地址、禁用重定向。
- 新增任何资源端点都必须同时带 `tenant_id + user_id` 过滤；跨用户/跨租户与不存在同形 404。
- 新增任何面向用户的字符串必须同批补 zh/en；缺翻即回归。
- 新增任何写操作必须审计，且不得把写操作直接暴露成 ReAct 工具。
- 生产配置必须通过 `create_app()` 的 fail-fast：默认管理员口令、`PANOPTES_COOKIE_SECURE=never`、
  允许 HTTP/私网模型端点都会拒绝启动。

## 规格流程

`$speckit-specify` → `$speckit-clarify`（可选）→ `$speckit-plan` → `$speckit-tasks` →
`$speckit-analyze` → `$speckit-implement`。

- 002 Agent 运行时目前是**部分实现**：只有对话 ReAct + 证据帧视觉工具；Opsis/Skopos 阶段内
  ReAct 尚未落地。不要把它写成“M2 完成”。
- 提示词、模型、管线参数变更必须附 `gt_v2` 回归对比表（宪法 Principle VI）。

## 提交与 PR

- 一个提交只做一件事；提交信息写“做了什么 + 为什么”。
- PR 必须填写 `.github/PULL_REQUEST_TEMPLATE.md` 的宪法检查与测试证据。
- 不在 PR 中提交 `.env`、`*.key`、`*.pem`、`var/`、`runs/`、`logs/`、截图中的真实凭证。
- 破坏性 API 变更走 `/api/v2`，并保留至少 6 个月重叠期。
