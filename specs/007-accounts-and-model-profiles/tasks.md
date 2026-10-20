# Tasks: 账号、模型档案与用量台账

**Input**: [spec.md](spec.md) · [plan.md](plan.md)

## Phase 1 — 数据层与迁移

- [X] T001 `db.py` 新增 `guest_tokens`、`model_profiles`、`llm_calls` 表与索引；`tasks.model_profile_id` 幂等迁移；`model_configs` → `model_profiles` 复制。
- [X] T002 `repo.py`：用户过滤的 video/task 查询；游客令牌 CRUD 与原子兑换；档案 CRUD/默认切换/验证标记；台账写入/查询。
- [X] T003 `modelconfig.py`：`Resolved.profile_id/vision_ok`；按 id 解析；快/强模型批量测试与指纹；档案掩码视图。

## Phase 2 — 后端能力

- [X] T004 `app.py`：所有内容端点按 `p.user_id` 收窄；API Key 按用户。
- [X] T005 `app.py`：`POST /api/auth/guest` 兑换、`/api/admin/guest-tokens` 签发/列表/吊销；审计；双语错误。
- [X] T006 `app.py`：`GET/POST /api/model/profiles`、`PUT/DELETE /{id}`、`POST /{id}/test`、`POST /{id}/activate`；admin 可管理 system 作用域。
- [X] T007 提交任务/对话消息接受 `model_profile_id`，保存到任务；analyze 未验证拒绝（`model_not_verified`）。
- [X] T008 `tasks.py`：按任务档案解析凭证；子进程 `--call-log`；结束后/异常时读台账入库并更新用量（失败也保留）。
- [X] T009 `GET /api/tasks/{id}/calls` 返回逐笔记录与汇总；`/api/health` 声明 `email: false`。

## Phase 3 — 前端

- [X] T010 `auth.js`：注册只要求用户名+密码（姓名/组织可选）、移除必填邮箱/条款；登录页游客令牌入口与 `?guest=` 自动兑换。
- [X] T011 `models.js`：档案列表（厂家、模型、验证状态、默认）、新增/编辑/测试/设为默认/删除；未验证提示与提交门禁说明。
- [X] T012 `chat.js`/`submit.js`：选择本次档案（默认/自建）；显示在任务提交参数中。
- [X] T013 `admin.js`：游客令牌签发（标签/有效期）、列表状态、吊销、复制登录链接。
- [X] T014 `task.js`：逐笔 token 台账表格（阶段/模型/窗口/token/时延/缓存/错误）。
- [X] T015 `api.js` 与 i18n：新增端点封装与中英文案。

## Phase 4 — 验证

- [X] T016 单测：台账写入、令牌哈希/单次、档案指纹失效。
- [X] T017 集成：同租户双用户隔离、游客兑换两次、多档案切换、未验证拒绝、失败台账。
- [X] T018 跑 `pytest -q`；启动 18898，浏览器检查登录/注册/模型/任务页。

## Dependencies

- T002/T003 依赖 T001；T004-T009 依赖 T002/T003；T010-T015 依赖 T005-T009；T016-T018 最后。
