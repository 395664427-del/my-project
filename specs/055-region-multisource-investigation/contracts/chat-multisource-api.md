# Contract: 聊天多源入口与检索/记忆（既有 API 加法扩展）

**Feature**: 055 | **US**: US1（P1）/US6（P3） | **FR**: 001/002/003/004/005/027/028
**原则**: 不新增请求 schema 主字段（chat 已接受 `video_ids[]`）；加法扩展继承/分发/过滤；统一 Agent Harness 入口（宪法 IX），零第二模式。

## 1. `/api/agent/chat` 多源入口（US1）

### 请求（既有字段，复用）
```jsonc
{
  "text": "这个区域这几路画面里有没有异常？",
  "video_ids": ["v_a", "v_b", "v_c", "v_d"],   // 主字段（agent_api.py:1121-1124），≤8 执行
  "video_id": "v_a",                          // 兼容别名（非 list 时回退）
  "conversation_id": "conv_…",
  "mode": "auto",                             // 统一入口，无区域专用模式
  "effort": "high",                           // medium/high/max，投影预算/密度/并发/严格度
  "respond_async": true,
  "model_profile_id": "…",
  "context": {"zones": {"v_c": [...]}, "effort": "high"}  // 逐源区域参数（monitoring）
}
```

### 行为契约
| 场景 | 行为 | FR |
|---|---|---|
| N≤8 路附加 | 全部进入同一 InvestigationSession `scope.source_ids`；逐源覆盖声明 | 001 |
| N>8 | 前 8 执行，其余**显式声明**「因并发/预算上限未提交，计入未看覆盖」（`scope.unsubmitted_sources`），禁静默丢弃 | 003 |
| 追问无附件 | 继承上轮**集合**（扩展 `_last_conversation_video_id`→集合，加法 `context_video_ids`，保留 `context_video_id` 单值兼容） | 002 |
| 显式缩窄 | 同会话更新 `scope.source_ids`+`evidence_policy`（046 FR-006） | 002 |
| 换无交集新集 | 解除旧源绑定 + 清空失效帧覆盖 + 根问题归档 | 002 |
| 混入他人/不存在 ID | 逐个 `repo.get_video` 双收窄 → 同形 404 | 005 |
| monitoring/statistics/superpod + N 路 | **逐源 fan-out**（每源本路 zones/参数，独立任务）或缺参数源 `capability_gap`；**禁取首段**（今天 `video_ids[0]` 静默忽略须修） | 004 |
| 异步受理 | `_accept_async_chat_run` 落 running 记录（`plan.video_ids` 全量）；T098 延迟分支 `len==1` 限制扩展为按源集合判定 | 001 |

### 响应（加法）
- `payload.dossier_summary` 加法区域计数（融合事件数/独立佐证/区域缺口）；`payload.attachments` 逐源；`effort/effort_source` 沿用。
- 逐源覆盖与结论状态（六分区）；N>8 未提交声明双语。
- 异步 202 `{run_id, effort}`；工作台经 `/api/agent/runs/{id}` + trace 读取（受理即落，避免整轮 404）。

## 2. 检索 camera/site 过滤（US6，FR-027）

### `SearchFilters` 加法（`retrieval/models.py:24-34`，extra="forbid"）
```jsonc
{
  "camera_ids": ["cam_1", "cam_2"],   // 新增
  "site_ids": ["site_a"],             // 新增
  "video_ids": [...], "content_types": [...], "time_range": {...}  // 既有
}
```
- `list_records` key→column 循环加 `camera_ids→camera_id`/`site_ids→site_id` 映射（`retrieval/repo.py:437-445`；列 V1 已存在，无需迁移）。
- `search.py` 透传；结果侧 attributes 已投影 camera_id（`search.py:282`）。
- **写侧前置**：indexer 填充 camera_id/site_id（PackageVideo 加法字段或直查 videos 行）+ 历史回填（`backfill_missing`/`reindex_library.py`），否则过滤系统性漏召回、「未命中≠不存在」。
- 区域分组：按 site_id/group 聚合（复用 groups 概念）。

## 3. 跨视频记忆会话工具（US6，FR-028）

### `memory_recall` 注册为会话工具（今天仅 GET API）
- 工具签名（模型面）：`memory_recall(query, kinds?, limit?, video_id?)` → 记忆条目（带出处：哪次勘查/证据指针/版本）。
- **代际门 fail-closed**：携带真实 `index_version`（`memory_recall.py:85-116`）；换编码器/重建后区域记忆整体排除须如实声明。
- **撤回过滤**：`not_withdrawn_sql`（`evidence/memory.py:96-128`）；租户+属主双收窄。
- **撤回传播**：`POST /api/agent/memory/withdraw`（既有）→ 区域融合结论 `stale=true`（FR-019/028），不改写历史审计。

## 4. 跨源外观候选工具（US6，FR-025）

### `reid_compare` 会话工具（复用 `camera_topology.reid_candidates`）
- 多视频会话注册（`agent_runtime.py:1897-1898`，`len(unique_vids)>1` 时 keep）。
- 输出恒 `candidate_only=True/identity_claim=False/requires_human_review=True/calibrated=False`；缺向量→`skipped/embedding_unusable`（不当「不像」）；拓扑 rejected→excluded。
- **禁身份结论**（宪法 III）；omni_v1 非 re-ID 空间，候选不可靠须声明（045 Wing A 后续）。

## 门禁
- 分发指纹不变（新能力以工具进入，避开 `core.handle_turn`/`loop.dispatch` 冻结符号）；架构 count_growth=0；双语 missing=0；密钥 0 命中；同形 404。