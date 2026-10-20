# 架构入口 · Architecture

> 10 分钟看懂系统：组件、数据流、边界、安全与当前完成度。
> 不可协商条款见 [项目宪法](../.specify/memory/constitution.md)；逐项需求见 `specs/`。

## 1. 一张图

```
浏览器（零构建静态站点 /web）
        │  JWT Cookie 或 API Key
        ▼
FastAPI 网关（platform/app.py）
  ├─ 认证 / 租户+用户作用域 / 语言协商 / 错误形状 / 限流
  ├─ 模型档案（platform/modelconfig.py）── SSRF 校验 ──> OpenAI 兼容网关
  ├─ 任务队列（platform/tasks.py / worker.py）── 子进程 ──> P0–P6 引擎（pipeline/）
  ├─ 对象存储（platform/storage.py）── Local / S3(MinIO)
  └─ 对话 ReAct（platform/agent_runtime.py）── 只读平台工具
        │
        ├── PostgreSQL（生产）/ SQLite（开发测试）
        └── Redis（可选，多副本共享限流）
```

## 2. 组件职责

| 组件 | 入口 | 职责 |
|---|---|---|
| 网关 | `platform/app.py` | HTTP 语义、认证、授权、语言协商、错误形状、静态站点 |
| 认证与密钥 | `platform/security.py` | scrypt 口令、JWT、API Key 哈希、媒体 HMAC token |
| 仓储 | `platform/repo.py` | 所有 SQL；租户/用户过滤；审计、任务、用量、模型档案 |
| 任务执行 | `platform/tasks.py`、`worker.py` | DB 租约队列、子进程执行、取消/超时/恢复、租约 fencing |
| 模型配置 | `platform/modelconfig.py` | 预设、解析优先级、连通性/多模态测试、SSRF 防护 |
| 对话 Agent | `platform/agent_runtime.py` | openjiuwen `ReActAgent`；只读工具；证据帧 OCR/VQA；诚实回退 |
| 引擎 | `pipeline/` | P0 素材体检 → P1 广域初筛 → P2 聚焦 → P3/P4 → P5 定型/渲染 → P6 报告 |
| 场景包 | `scenario/` | 事件类型、严重度、阈值、提示词、双语字段；`extend, never rename` |
| 存储 | `platform/storage.py` | Local/S3 双后端；对象键带租户/用户前缀；Range |
| 运维 | `platform/health.py`、`retention.py`、`vault.py`、`__main__.py` | live/ready、GC、备份、迁移、doctor |

## 3. 任务生命周期

```
POST /api/v1/tasks
  → 幂等/指纹去重 + 配额闸门 + 模型多模态门禁
  → tasks(status=queued)
  → worker/内嵌执行器原子领取（租约 60s，心跳 10s）
  → 子进程 panoptes.cli analyze|scan
      → progress JSONL（阶段事实/预算决策）
      → llm_calls.jsonl（逐笔调用台账）
  → 终态 succeeded|failed|canceled
  → 产物清单同步对象存储（失败不伪造可取回）
```

**诚实降级**：任何异常、超时、租约过期、解析失败都落到明确终态并带可读原因；
任务页的“执行过程”来自引擎进度文件与台账，不是前端估算。

## 4. Agent 运行时（当前真实状态）

已实现（对话助手）：

- `ReActAgent` + `Runner` + `tool()`；每次运行唯一 tool card id / session id，`finally` 清理。
- 8 个只读平台工具：上下文、任务状态/事件/报告、视频/任务/场景包列表、证据帧 OCR/VQA。
- 工具白名单 `TOOL_SPECS` / `ROLE_TOOLS["assistant"]`；无写工具、无 bash/filesystem/web。
- 证据帧工具：仅本任务 `frames/`、拒绝路径穿越、按 tenant/user/task 收窄、返回“单帧观察不是结论”。
- 回退：SDK 不可用/失败/空回答 → 单次回答，带 `engine` 与 `fallback_reason`。
- 上限：`agent_max_iterations`、超时、并发信号量。
- 台账：对话回复带 tool trace、耗时、token；任务本身的调用仍在 `llm_calls`。

**未实现（spec 002 M2 主体）**：

- Opsis/Skopos 的 P0–P6 **阶段内 ReAct** 决策；当前分析仍是确定性管线。
- 持久化 `agent_runs / agent_steps / agent_decisions`。
- 角色注册表（Opsis/Skopos/Aletheia/Noesis）与按角色的工具/模型策略。
- 跨轮上下文引擎、任务规划（`TaskPlanningRail` / 长任务 loop）。
- 场景包作为 agent “技能包”的动态加载；当前场景包只供确定性管线使用。

因此：**不能把当前系统称为“视频分析已由 agent 全链路调度”**。

## 5. 多租户与安全边界

- 认证主体 = 用户令牌、Cookie 或 API Key；三者共享同一套隔离/配额/审计语义。
- 内容查询 SQL 同时带 `tenant_id + user_id`；管理员只看账号/租户/审计元数据，不看他人内容。
- 对象键 `videos/{tenant}/{user}/...`、`tasks/{tenant}/{user}/...`；存储层二次校验前缀。
- 媒体访问经短时 HMAC token，绑定 tenant/user/task/kind/name；对象存储无公共路径。
- 模型端点：用户可控 URL 必须过 SSRF 校验；生产只允许 HTTPS 且拒绝私网/环回/链路本地。
- 引擎子进程只继承最小环境变量白名单；平台 DB/S3/管理员口令不进入子进程。
- 生产 fail-fast：默认管理员口令、`COOKIE_SECURE=never`、允许 HTTP/私网模型端点 → 拒绝启动。

## 6. 部署拓扑

```
Caddy（TLS/安全头）── api ── db(PostgreSQL)
                       ├── redis（限流）
                       ├── minio（对象存储，控制台仅 127.0.0.1）
                       └── worker ── 引擎子进程
```

- `api` 默认只绑 `127.0.0.1:8080`；对外一律经 Caddy。
- `minio` 的 S3 API 不发布到宿主机；应用使用 `minio-init` 创建的桶级用户，不用 root 凭证。
- 容器：非 root、`no-new-privileges`、`cap_drop: ALL`、只读根文件系统（API/worker/migrate/gc）。
- 备份：生产要求 `PANOPTES_BACKUP_PASSPHRASE`，密钥文件加密为 `*.key.enc`。

## 7. 扩展指南

### 新增场景包

1. 在 `src/panoptes/scenario/packs/` 新增 `ScenarioPack`，事件类型必须带 zh/en。
2. 在 `scenario/loader.py` 的 `_BUILTIN` 注册（只增不改名）。
3. 补 L0/L4 判据的确定性单测；用 `gt_v2` 跑回归对比表。
4. 平台层不新增领域词汇；如需新 UI 字段，走结构化 facts。

### 新增平台工具（对话 Agent）

1. 在 `TOOL_SPECS` 声明名称、面向模型的描述、边界、是否只读。
2. 在 `_make_tools` 中实现，并强制 tenant/user 收窄与输入白名单。
3. 仅加入 `ROLE_TOOLS["assistant"]`；写操作必须返回待确认卡片，不得直接执行。
4. 补“无工具调用却引用事实”的反例测试。

### 新增 API 端点

1. `principal_of` / 租户作用域；跨用户统一 404。
2. 错误码加 zh/en；响应带 `lang`。
3. 补契约测试（形状/状态码/隔离）与 OpenAPI 覆盖。
4. 写操作审计；涉及 URL 的过 SSRF；涉及文件的过路径白名单。

## 8. 已知结构债

- `app.py` 仍是路由 + 业务辅助的混合体，后续按 `routers/` + `services/` 拆分。
- 前端零构建、无 ESLint/Prettier 门禁；CSP 已兜底但未做完整 DOM XSS 审计。
- 无 MFA/SSO/密码找回；JWT 72h 无刷新。
- 多副本限流依赖 Redis；未配置时退回进程内。
