# Interface Contracts: 014 区域闯入监测

> 本包新增/触碰的全部对外接口。既有契约（任务生命周期、产物白名单、媒体授权、限流豁免）不变，此处只列增量与字段级约定。

## 1. CLI

### `panoptes zone`

```text
panoptes zone --video PATH [--pack zone_intrusion] [--lang zh|en]
              [--zones-json PATH] [--no-hud] [--adjudicate] [--out DIR]
```

- `--zones-json`：`[{"name": "...", "polygon": [[x,y],...], "params": {...}}]`；缺省时取包默认示例区域并在报告声明"未提供区域定义"（不静默冒充）。
- 退出码：0 成功；2 参数/包校验失败；3 `StatsError` 同构错误（`model_missing` / `video_too_long` / `zones_missing` / `render_failed`，诚实失败，宪法 V）。
- stdout 进度行与 013 `stats` 同风格（▶ / · 前缀）。

### `panoptes eval zone-intrusion`

```text
panoptes eval zone-intrusion --run-dir DIR --gt PATH
```

- GT 版本守卫：`version != zone_intrusion_gt_v1` → 拒绝并说明。
- 输出：事件级召回/精确率（±1s 区间对齐）、分区域误报数、列车裁决正确率；JSON + 人读表。

## 2. Platform API（增量）

### 任务创建（既有 `POST /api/tasks`，mode 扩展）

```json
{
  "video_id": "…", "mode": "monitoring", "pack": "zone_intrusion", "lang": "zh",
  "zones": [{"name": "track_corridor", "polygon": [[340,720], …], "params": {}}]
}
```

- `mode=monitoring` 未提供 `zones` → 422 `invalid_input`（detail="zones"），与既有校验同形。
- 响应/状态轮询/取消：与既有任务契约完全一致；产物 `has` 标志新增 `annotated`（复用白名单，无新字段名）。

### 区域预设

```text
GET    /api/videos/{video_id}/zones           # 列表（租户+用户隔离）
POST   /api/videos/{video_id}/zones           # 创建 {name, polygon, params?}
DELETE /api/videos/{video_id}/zones/{zone_id} # 删除
```

- 校验：polygon ≥3 顶点、坐标在帧尺寸内；同 `(user, video, name)` 重复 → 409。
- 越权/不存在：同形 404（FR-015，与全站一致）。

## 3. 聊天（`POST /api/agent/chat`，mode 扩展）

- 请求 `mode: "monitoring"`（与既有 `"analysis" / "deep" / "statistics"` 并列）。
- 行为（镜像 statistics 桥）：创建 `mode=monitoring` 任务 → 会话 ack（`zone.ack`，含区域要求说明）→ 完成回话（`zone.recipe.done`，含事件数/高风险数/最长滞留 + 报告与标注视频回链）。
- 缺区域：ack 明示"未提供区域，将使用默认示例区域"或引导补画（FR-013，不静默兜底）。
- 措辞键位：zh/en 同批落 `i18n/strings.py` 与 `conversations.py` 本地 TEXT（两处都要，013 踩坑）。

## 4. 能力声明（`/api/capabilities`）

新增条目（按部署档案如实声明，宪法 V/IX）：

```json
{
  "id": "zone_intrusion.monitoring.v1",
  "title": {"zh": "区域闯入监测", "en": "Zone intrusion monitoring"},
  "preconditions": {"zh": "固定机位；≤30 分钟；需区域定义", "en": "Fixed camera; ≤30 min; zone polygon required"},
  "recipe_id": "zone_intrusion.watch.v1"
}
```

- 列车判据标注为"初值"；未验证场景（夜间/雨雾）在 preconditions 与报告局限中如实声明。
