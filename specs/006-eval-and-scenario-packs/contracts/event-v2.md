# 事件 JSON v2：原语字段与 v1 兼容

**适用**：`events.json` / `player_package.json` 中的事件对象
（001 契约 `specs/001-pipeline-engine/contracts/event.schema.json` 的加法升级）

## 1. 为什么需要 v2

001 的事件 `type` 只有 4 个传输层取值：
`collision | scratch | near_miss | abnormal_stop`。

006 的扶梯/政务包需要表达跌倒、静止滞留、越界、密度、遗留物等事件。
继续把领域事件硬塞进 4 个值，会让评测与报告无法区分类型，违反 FR-023 与
Principle VII 的"通用原语"要求。

## 2. 新增字段（全部加法）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `event_type_id` | string | v2 事件必填 | 场景包内稳定 id（如 `collision`、`fall`、`crowd_gathering`） |
| `primitive` | enum | v2 事件必填 | 9 类通用原语之一 |
| `type` | string | 是 | 兼容字段：v2 中等于 `event_type_id`；v1 中为旧 4 值 |

`primitive` 枚举：

```text
contact | fall | stationary | intrusion | direction | density |
object_appearance | fire_water | occlusion_change
```

其他字段（`label`、`severity`、`t_*`、`entities`、`evidence`、双语名称/指引、
`limitations`、`contradictions`）语义不变。

## 3. v1 → v2 兼容读取

读取 v1 事件时（无 `event_type_id`/`primitive`）：

| 旧 `type` | `event_type_id` | `primitive` | 备注 |
|---|---|---|---|
| `collision` | `collision` | `contact` | |
| `scratch` | `scratch` | `contact` | |
| `abnormal_stop` | `abnormal_stop` | `stationary` | |
| `near_miss` | `near_miss` | `null`（未知） | 险情是 `label`，不是原语；旧数据无法可靠推导原语，留空并在评测中单列，不得猜成 `contact` |

读取器必须：

- 不丢弃旧字段；
- 在输出/评测中把推导来源标为 `derived_from_type`（仅内部，不写回产物）；
- 遇到未知旧 `type` 时明确失败，不得映射为 `contact` 或"无事件"。

## 4. 写入规则（v2）

- `event_type_id` 来自场景包 `event_types[].id`；
- `primitive` 来自该事件类型的 `primitive`；
- `type = event_type_id`（兼容字段）；
- `name_zh/en`、`guidance_zh/en` 来自场景包；
- `label` 来自场景包事件类型（event/near_miss）；
- `evidence` 三元组与 `state` 规则不变（Principle I）。

## 5. 消费者迁移

| 消费者 | 迁移 |
|---|---|
| `p5_annotate.solidify` | 用 `label=event` + `primitive=contact` 判定接触类；不再依赖 `EventType` 枚举；`near_miss` 不因 primitive 为空而被误判为接触类 |
| `p6_report` | 类型名优先 `name_zh/en`；缺省时用 primitive 的双语名 |
| `web/app` 事件卡 | 使用 `name_zh/en` 与 `primitive`；`type` 仅作旧数据兜底 |
| 评测 normalizer | 优先 `primitive`；无则按上表推导；`label` 归一为 event/near_miss |
| 001 事件 schema | 升 v2；旧 v1 文件仍可读；`type` 不再是封闭 4 值枚举 |

## 6. 版本与拒绝规则

- `schema_version` 从 `1.0` 升为 `2.0`；读取器同时接受 1.x。
- 写 v2 时必须同时有 `event_type_id` 与 `primitive`；缺一即校验失败。
- `primitive` 不在 9 类枚举 → 校验失败。
- 不得把 `near_miss` 当作 primitive；它是 `label`。
- 任何映射失败必须报错，不得静默当作"无事件"（Principle V）。
