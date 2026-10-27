# Event v4 契约（加法演进与 v3 兼容）

> 目标：让事件从“交通四类 + 固定六章”演进为“pack 定义类型 + 通用测量 + Observation/Claim”，
> 同时保持 Event v3 历史产物、报告与回归可读。**不重命名既有字段，不删除 v3 字段。**

## 1. 版本与兼容

| 版本 | 状态 | 读取 | 写入 |
|---|---|---|---|
| 1.x / 2.x | 历史 | v4 读取器接受 | 不再写入 |
| 3.x | 当前生产 | v4 读取器接受，映射为 v4 视图 | 现有管线继续写 v3，直到 Phase 1 |
| 4.x | 目标 | 新 Agent/证据/报告使用 | Phase 1 起新运行优先写 v4；v3 适配器保留 |

兼容规则：

- 读取器按 `schema_version` 分支；未知字段只允许出现在 `extensions`。
- v4 写入器必须能生成 v3 读取视图（供旧报告/旧前端）；不得要求旧消费者理解新字段。
- 历史运行保留其实际使用的 schema version；不得用最新 schema 重写历史事件。
- 双语字段、证据三元组、测量优先、疑似语义在 v3/v4 中都不可降级。

## 2. v4 事件形状

```json
{
  "schema_version": "4.0",
  "event_id": "evt_01J...",
  "video_id": "v_...",
  "run_id": "run_...",
  "event_type_id": "traffic.collision",
  "type": "collision",
  "primitive": "contact",
  "level": "event",
  "severity": "high",
  "state": "suspected",
  "t_start": 12.2,
  "t_end": 14.8,
  "t_contact_est": 13.1,
  "entities": [
    {"entity_id": "ent_1", "kind": "vehicle", "description": {"zh": "画面左上的白色 MPV", "en": "white MPV at upper left"}}
  ],
  "observations": ["obs_01J..."],
  "measurements": [
    {"measurement_id": "meas_1", "kind": "gap", "value": 0.0, "unit": "m", "validity": "valid"}
  ],
  "claim_id": "claim_01J...",
  "confidence": 0.82,
  "name": {"zh": "碰撞", "en": "Collision"},
  "guidance": {"zh": "建议人工复核", "en": "Recommend human review"},
  "limitations": ["night_low_contrast"],
  "contradictions": [],
  "extensions": {}
}
```

字段说明：

- `event_type_id`：pack 定义的类型 id；`type` 保留为**核心传输类型**（`collision/scratch/near_miss/abnormal_stop` 或 pack 映射的 primitive 类别）。
- `primitive`：通用事件原语（`contact / near_miss / stop / intrusion / threshold_cross / count_anomaly / custom`）。
- `state`：`unverified / suspected / confirmed / refuted`，与 Claim 状态一致。
- `observations[]`：该事件引用的 Observation id；报告/证据卡从这里取引用。
- `measurements[]`：结构化测量（值/单位/有效性），不再把测量塞进自由文本。
- `claim_id`：事件对应的 Claim；v3 兼容视图由 Claim + Observations 合成。
- `name/guidance`：`LocalizedText`，缺一即校验失败。
- `extensions`：pack/租户扩展位；主体字段 `additionalProperties:false`。

## 3. v3 → v4 映射

| v3 字段 | v4 字段 | 规则 |
|---|---|---|
| `type`（4 类枚举） | `type` + `event_type_id` + `primitive` | v3 四类映射到核心 primitive；pack 类型保留原 id |
| `event_type_id`（若有） | `event_type_id` | 原样保留 |
| `evidence.frames[]` | `observations[]`（visual） | 每帧一个 Observation；保留 frame path/time |
| `evidence.measurement` | `measurements[]` + Observation(structured) | 测量有效性、数值、单位进入结构化字段 |
| `evidence.model_quotes[]` | `observations[]`（text/model_quote） | 模型名/提示词版本进 `method` |
| `suspected` | `state` | `true → suspected`；`false → confirmed`（仍需证据门槛） |
| `severity` | `severity` | 由 pack 定义取值 |
| `name_zh/name_en` | `name.zh/name.en` | 适配器合成；缺翻仍失败 |
| `guidance_zh/guidance_en` | `guidance.zh/guidance.en` | 同上 |
| `limitations[]` | `limitations[]` | 不丢失；报告仍展示 |
| `contradictions[]` | `contradictions[]` | 测量优先、并列呈现 |
| `perception` | `extensions.perception` | 作为扩展保留，核心不依赖 |

## 4. v4 → v3 读取视图

旧报告/旧前端需要 v3 形状时：

- `type` 从 `type` 或 `event_type_id` 的核心映射取；
- `evidence.frames` 从 visual Observation 的 `evidence_ref` 合成；
- `evidence.measurement` 从 `measurements[0]` + Observation 合成；
- `evidence.model_quotes` 从 text/model_quote Observation 合成；
- `suspected = (state != confirmed)`；
- `name_zh/name_en`、`guidance_zh/guidance_en` 从 `LocalizedText` 拆出；
- 无法合成的字段留空并在 `limitations` 标注，不得编造。

## 5. 校验规则

1. `schema_version` 匹配 `^4\.[0-9]+$`；读取器接受 `3.x`。
2. `event_id/video_id/run_id` 非空；`event_id` 在本 run 内唯一。
3. `t_start <= t_end`；`t_contact_est` 若存在必须落在区间内。
4. `state=confirmed` 必须绑定至少一个 Claim 且 Claim 证据门槛通过；高风险事件必须 human review。
5. `measurements[].validity=invalid` 时不得 confirmed；测量与模型冲突时测量优先并并列。
6. `name/guidance` 的 zh/en 均非空；缺一即失败。
7. `observations[]` 引用的 Observation 必须存在、同租户/用户、可访问。
8. 禁止身份谓词（`same_person/same_plate/identity_confirmed`）进入事件/Claim；只能 `appearance_similar` + 人工复核。
9. `extensions` 不参与核心判定；下游必须容忍未知键。

## 6. 契约测试

- `tests/contract/test_event_v4.py`：v4 schema 校验、v3→v4→v3 往返、缺失双语失败、confirmed 无 Claim 失败。
- `tests/contract/test_event_v3_compat.py`：5 段 gt_v2 历史事件可读、报告字段不丢。
- `tests/integration/test_evidence_citation.py`：事件→Claim→citation 可解析、受权。
- 回归：迁移前后 `gt_v2` 指标不得劣化；旧报告可打开。
