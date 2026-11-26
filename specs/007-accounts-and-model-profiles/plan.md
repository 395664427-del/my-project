# Implementation Plan: 账号、模型档案与用量台账

**Branch**: `007-accounts-and-model-profiles` | **Date**: 2026-10-20 | **Spec**: [spec.md](spec.md)

## Summary

在现有 FastAPI 平台（003）与零构建前端（005）上做增量修订，不改引擎方法论。四块改动：

1. **用户级隔离**：所有内容查询把 `user_id` 写入 SQL；`videos`/`tasks` 已有列，无需迁移数据。管理员不穿透内容。
2. **游客令牌**：新增 `guest_tokens` 表与 `/api/auth/guest` 兑换端点；管理员签发/列表/吊销；每枚令牌创建独立租户与随机账号。
3. **模型档案**：新增 `model_profiles` 表替代 `model_configs` 的"一作用域一份"约束；旧表一次性迁移为默认档案；解析优先级改为"指定档案 > 用户默认档案 > 系统默认档案 > 本机网关 > 未配置"；提交 analyze 强制 `vision_ok`。
4. **逐笔台账**：引擎在唯一模型调用入口 `window_call.run_window` 追加 JSONL；平台子进程结束后入库，失败/崩溃也入库；新增查询端点与任务页明细。

## Technical Context

**Language/Version**: Python 3.11+（本机 3.13）
**Primary Dependencies**: FastAPI、SQLite（WAL）、requests、Pillow；现有引擎与前端栈不变
**Storage**: `var/platform.db` 新表 `guest_tokens`、`model_profiles`、`llm_calls`；引擎产物目录新增 `llm_calls.jsonl`
**Testing**: pytest 现有 168 项 + 新增隔离/游客/档案/台账用例；模型测试用 monkeypatch 桩，不消耗 token
**Target Platform**: macOS/Linux 单节点；端口 18898
**Constraints**: 凭证只入内存；密钥加密入库且只回掩码；新增文案双语齐备；旧库幂等迁移
**Scale/Scope**: 单节点演示/试点；档案数量每用户上限 50；台账保留随任务目录

## Constitution Check

| 原则 | 本 plan 如何满足 |
|------|------------------|
| I 证据链优先 | 台账只记录调用事实，不参与事件定性；不改三元组校验 |
| II 免费信号先行 | 不变；scan 仍零 token |
| III 通用模型优先 | 档案只配置通用 OpenAI 兼容多模态端点 |
| IV 双语完备 | 新增错误码/提示全部进 `messages.py` 与前端 dict；测试审计缺翻 |
| V 诚实降级 | 未验证模型拒绝提交；失败任务保留真实用量；邮件/通用分析明确不实现 |
| VI 对照组与回归 | 模型测试结果绑定指纹，改配置即失效；不放松既有回归 |
| VII 场景包边界 | 不改场景包；档案是平台配置 |
| VIII 凭证纪律 | 密钥继续 Fernet 加密、只回掩码；游客令牌只存哈希；台账不含密钥 |

**结论：无违反项。**

## Project Structure

```text
specs/007-accounts-and-model-profiles/
├── spec.md
├── plan.md
├── tasks.md
└── contracts/api.md

src/panoptes/llm/calllog.py            # 新增：线程安全 JSONL 台账
src/panoptes/llm/client.py             # 不变
src/panoptes/pipeline/window_call.py   # 在唯一调用点写台账
src/panoptes/config.py                 # RunConfig.call_log_path
src/panoptes/cli.py                    # --call-log

src/panoptes/platform/db.py            # 新表 + 幂等迁移 + tasks.model_profile_id
src/panoptes/platform/repo.py          # 用户过滤、档案 CRUD、游客令牌、台账
src/panoptes/platform/modelconfig.py   # 档案解析、批量视觉测试、指纹
src/panoptes/platform/tasks.py         # 按档案解析、失败也入库台账
src/panoptes/platform/app.py           # 新端点 + 提交门禁 + 用户过滤
src/panoptes/platform/messages.py      # 新错误/提示双语

web/app/api.js                         # 新端点封装
web/app/views/auth.js                  # 注册简化 + 游客令牌
web/app/views/models.js                # 档案列表/新增/测试/激活/删除
web/app/views/chat.js                  # 对话选择档案
web/app/views/admin.js                 # 游客令牌管理
web/app/views/task.js                  # 逐笔 token 明细
web/app/i18n.js                        # 如有公共文案

tests/unit/test_calllog.py
tests/integration/test_platform_api.py # 扩展
```

## Migration

`Database._init()` 执行 `SCHEMA` 后调用 `_migrate()`：

1. `ALTER TABLE tasks ADD COLUMN model_profile_id TEXT NOT NULL DEFAULT ''`（列不存在时）。
2. 建 `guest_tokens`、`model_profiles`、`llm_calls` 与索引。
3. 若 `model_profiles` 为空且 `model_configs` 有行：把每行复制为 `is_default=1, vision_ok=0` 的档案（id 加前缀），保留 `model_config_history`。

## Validation

- `pytest -q` 全绿（含新增用例）。
- 用 `TestClient` 验证同租户互访 404、游客单次兑换、多档案切换、未验证拒绝、失败台账入库。
- 重启 18898 服务，用真实浏览器检查登录/注册/模型页/任务页；真实模型测试只在用户明确授权时执行（会产生费用）。

## Complexity Tracking

| Violation | Why Needed | Simpler Alternative Rejected Because |
|-----------|------------|-------------------------------------|
| （无） | — | — |
