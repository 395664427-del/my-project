# Quickstart: 057 MCP 对外接口服务化 — 验证指引

**Plan**: [plan.md](plan.md) | **Contracts**: [contracts/](contracts/) | **Data Model**: [data-model.md](data-model.md)
**纪律**: 官方 SDK 互通可离线测（mcp 已锁定）；真实外部客户端联调缺环境 BLOCKED 诚实；不宣称未实现对等能力（FR-053）。

## 0. 前置

```bash
uv sync --extra interop          # 核实 mcp/a2a-sdk 安装态（U1，已锁定非新依赖）
ruff check src tests
python scripts/dispatch_fingerprint.py --check     # dbc4c5f9 不变（057 零冻结符号编辑）
python scripts/check_i18n.py --check               # missing=0
```

## 1. US1 传输与协议合规（MVP）

```bash
pytest tests/contract/test_mcp_tools.py -q          # 协议方法/门控/治理
pytest tests/integration/test_mcp_interop.py -q     # 官方 ClientSession 全链路
```
**期望**: 官方 MCP 客户端经 Streamable-HTTP/stdio 完成 initialize（协议协商+session）→tools/list→tools/call→resources/read；禁用诚实 capability_unavailable；**mount_agent_api 与分发三模块零改动**（check_session_architecture --check count_growth=0）。

## 2. US2 工具覆盖与单一事实源

```bash
pytest tests/contract/test_mcp_tools.py -k 'agent_chat or investigate or upload or confirm or rugpull' -q
```
**期望**: agent_chat 与 REST /api/agent/chat 同参数同权限→语义/错误码一致（同一 core.handle_turn）；investigate 多视频；upload_video 入库；写工具 confirmation_required + 一次性令牌（二次失败）；expected_hash 不匹配 -32004；工具→服务缝映射无复制逻辑。

## 3. US3 鉴权/隔离/限流

```bash
pytest tests/contract/test_mcp_tools.py -k 'auth or isolation or ratelimit' -q
```
**期望**: A 的 key 访问 B 的资源→同形 404；超 key/tenant 桶→429+Retry-After；无效/吊销 key 统一 401；审计 mcp_call 每调用；日志/响应无 key 明文。

## 4. US4 Resources/双语/对等

```bash
pytest tests/contract/test_mcp_tools.py -k 'resource or parity or bilingual' -q
python scripts/check_i18n.py --check
```
**期望**: resources/read 视频/报告/证据帧经短时 token 取真实内容（租户隔离）；工具描述 zh/en 成对 missing=0；对等矩阵未实现项标 unavailable（单测断言与真实注册一致）。

## 5. US5 异步/互通/红队

```bash
pytest tests/integration/test_mcp_interop.py -q     # 官方 SDK 全链路
pytest tests/security/test_mcp_redteam.py -q        # ≥20 类（SC-021）
```
**期望**: 长 analysis 异步受理 + progress 可查（不同步阻塞数分钟）；官方 ClientSession 互通通过；红队 ≥20 类（越权/跨租户/注入/rug-pull/确认绕过/限流/资源穿越/协议异常）被拦截或诚实拒绝；取消/失败留账。

## 6. US6 A2A/CLI（P3）

```bash
panoptes mcp list-tools                # stdio 自检（若实现）
panoptes mcp call search_videos --query '…'
```
**期望**: A2A card 能力与 MCP 对等矩阵一致；CLI stdio 自检可用；OAuth 未实现如实声明。

## 7. 收口门禁（每次合并前）

```bash
ruff check src tests
pytest tests/unit tests/contract tests/security -q
python scripts/dispatch_fingerprint.py --check                    # 不变
python scripts/check_session_architecture.py --check --tree WORKTREE  # count_growth=0
python scripts/check_i18n.py --check                              # missing=0
bash scripts/check-secrets.sh                                     # 0 新增
```
validation.md 逐 US 落证据；U1–U5 核实/BLOCKED 诚实；对等矩阵真实状态；不宣称准确率。