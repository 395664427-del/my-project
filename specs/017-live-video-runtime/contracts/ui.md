# UI Contract: 值班台（Live Duty Console）

**Date**: 2026-10-31 | **Spec**: [../spec.md](../spec.md) | **设计**: [../design/frontend.md](../design/frontend.md)

> 零构建静态页 `web/duty.html` + 视图 `web/app/views/duty.js` + 样式 `web/app/duty.css`；
与既有站点共用 `tokens.css / app.css / proto.css`、登录态与 `i18n` 字典（**不新增主题**）。
> 本文只定义**契约**（状态、事件、字段、i18n 键、快捷键、失败态），不定义像素。

---

## 1. 页面与路由

| 路由 | 页面 | 本规格交付 |
|---|---|---|
| `/duty` | 值班台（默认） | ✅ 最小版 |
| `/duty?camera=cam_x` | 聚焦某一路 | ✅ |
| `/studio` | Zone Studio（画布） | ❌ 后续 |
| `/trajectory` | 轨迹沙盘 | ❌ 后续 |

**页面状态**：`loading | ready | empty | degraded | error`
- `empty`：无权相机或未配置站点 → 显示"还没有接入相机"与"去登记"按钮；
- `degraded`：SSE 断开 → 顶部黄条"实时连接中断，正在重连"，列表转为 30 s 轮询；
- `error`：401 → 跳登录；其他 → 顶部红条 + `request_id`。

---

## 2. 区域与数据来源

| 区域 | 数据 | 刷新 |
|---|---|---|
| 左：相机墙 | `GET /api/cameras` + 每路 `live.mjpg` | 相机列表 30 s；画面流式 |
| 右：告警队列 | `GET /api/live/alerts?status=open` + SSE `alert` | SSE 实时 + 60 s 兜底 |
| 中下：证据抽屉 | `GET /api/live/events/{id}` + `clip` | 点击时拉取 |
| 底：状态条 | `GET /api/live/cost?date=today` + 覆盖率 | 60 s |

---

## 3. 交互契约

### 3.1 告警卡片

必含字段（缺一不得渲染）：

| 字段 | 来源 | 空值行为 |
|---|---|---|
| 时间 + 相机名 | `event.t_start`, `camera.name` | — |
| 事件名（双语） | 包词条 `name_zh/name_en` | 回退 `event_type` |
| 严重度色条 | `severity` | 默认 `medium` |
| 一句话摘要 | `summary_zh/en` | 回退"见证据" |
| 证据状态徽标 | `clip_ready`, `state` | `verification-failed` → 灰标"未复核" |
| 处置按钮 | `ack` / `reject` | 权限不足时禁用并提示 |

### 3.2 一键操作

| 操作 | 快捷键 | 请求 | 成功反馈 | 失败反馈 |
|---|---|---|---|---|
| 确认 | `Enter` | `POST /events/{id}/ack` | 卡片移入"处理中"，Toast | Toast + 保留卡片（不丢） |
| 驳回 | `Esc` → 选原因 | `POST /events/{id}/reject` | 卡片消失，Toast"已标误报" | 同上 |
| 打开证据 | `Space` | `GET /events/{id}` | 抽屉展开 | 抽屉内显示错误 |
| 上/下一条 | `J` / `K` | — | 焦点移动 | — |
| 静音 | `M` | 本地 | 图标切换 | — |
| 聚焦相机 | 点击画面 | 设置 `?camera=` | 主视图切换 | — |

**约束**：确认/驳回必须**乐观但可回滚**——先置灰，失败则恢复并提示；不得重复提交（幂等键 = `event_id`）。

### 3.3 证据抽屉

```
[片段播放器 10–30s，可循环]  [6 张中央凹裁片缩略图，可放大]
物理事实：滞留 12.4s ｜ 区域：站台临空区 ｜ 方向：182°（与允许方向差 92°）
覆盖声明：本段观测 120s / 采样 5fps / 断流 0s
模型原话："…（v-climb@1.0, qwen3-vl-plus）"  或  「未复核：网关超时」
```

- 片段未就绪 → 显示"正在生成"，10 s 后自动重试（最多 3 次）；
- 模型未复核 → 灰标签"未复核"，**不得**显示为"无异常"。

### 3.4 相机墙单格

| 状态 | 视觉 | 文案 |
|---|---|---|
| online | 绿点 + 实时画面 + 目标框叠加 | 名称 · fps |
| degraded | 黄点 + 灰化画面 + 原因 | "画面遮挡" |
| offline | 灰块 + 断线图标 | "离线 00:04:12" |
| frozen | 黄点 + 冻结提示 | "画面冻结" |
| 无权限 | 不上屏 | — |

---

## 4. i18n 键（必须成对）

```
duty.title / duty.subtitle
duty.wall.title / duty.wall.empty / duty.wall.permission_denied
duty.queue.title / duty.queue.empty / duty.queue.count
duty.action.ack / duty.action.reject / duty.action.open / duty.action.trace
duty.reject.reason.same_shape / .legit_semantics / .unclear / .other
duty.status.online / .offline / .degraded / .frozen / .occluded / .blurred / .shifted
duty.evidence.facts / duty.evidence.coverage / duty.evidence.quote / duty.evidence.unreviewed
duty.toast.acked / duty.toast.rejected / duty.toast.failed
duty.banner.sse_lost / duty.banner.budget
duty.footer.disclaimer   # "辅助线索，不作为执法/处分依据"
```

**验收**：切换 `?lang=en` 后，页面不得出现中文残留（事件名除外，来自包双语词条）。

---

## 5. 性能与可访问性契约

| 项 | 目标 |
|---|---|
| 首屏可交互 | ≤3 s（局域网，4 路） |
| 单条确认操作 | ≤5 s（含网络） |
| 告警到达渲染 | ≤500 ms（SSE 收到 → DOM 更新） |
| 键盘可达 | 全部操作可用键盘完成；焦点可见 |
| 对比度 | 正文 ≥4.5:1；严重度不仅靠颜色（同时用图标+文字） |
| 大屏 | ≥1920×1080 无横向滚动；4/9/16 宫格自适应 |

---

## 6. 明确的非目标（本规格不做）

- Zone Studio 画布与标定工具（后续规格）；
- 轨迹沙盘与 GIS；
- 案卷中心与报告导出；
- 移动端（仅保证不崩，不做布局适配）；
- 多站点切换（只显示当前站点）。
