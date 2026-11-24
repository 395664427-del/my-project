# Contract: 能力对等矩阵（057 FR-016 / 011 FR-053）

**规则**: 矩阵 MUST 反映真实实现状态；未实现标 `unavailable`，不得只写文档宣称对等（宪法 V/FR-053）。parity.py 代码态为权威，本表是其投影模板。

| 核心操作 | Web | CLI | REST API | MCP | 限制/备注 |
|---|---|---|---|---|---|
| agent_chat（统一 agent 入口） | ✅ | ✅ | ✅ /api/agent/chat | ✅ agent_chat（057 新增） | 同一 core.handle_turn；effort 投影 |
| investigate（多视频） | ✅ | ✅ | ✅ /api/agent/investigate | ✅ investigate（057 新增） | ≤8 路 |
| upload_video | ✅ | ✅ | ✅ POST /api/videos | ✅ upload_video（057 新增，确认） | 格式矩阵 056 |
| get_task_progress | ✅ | ✅ | ✅ /api/tasks/{id}/progress | ✅ get_task_progress（057 新增） | 异步 |
| search_videos | ✅ | ✅ | ✅ /api/search | ✅ search_videos | 词法+视觉 |
| get_video/get_task/get_report | ✅ | ✅ | ✅ | ✅ | 租户收窄 |
| get_evidence/get_claims | ✅ | — | ✅ | ✅ | 证据三元组 |
| get_capabilities/list_packs | ✅ | ✅ | ✅ | ✅ | live registry |
| start_analysis（写） | ✅ | ✅ | ✅ POST /api/tasks | ✅ confirmation_required | 一次性令牌 |
| confirm_analysis（写） | ✅ | ✅ | ✅ actions/confirm | ✅ confirm_analysis | 原子兑换 |
| resources/read（证据帧） | ✅ | — | ✅ media-token | ✅（057 新增） | 短时 token |
| OAuth 2.1 鉴权 | — | — | ❌ unavailable | ❌ unavailable | 后置；API Key v1 |
| A2A message/send | — | — | ✅ /api/a2a | （A2A 独立） | card 与 MCP 对等 |

**验收**：单测断言矩阵每格与真实路由/工具注册一致；新增能力未实现时矩阵标 unavailable（不得宣称）；check_i18n 矩阵展示双语。