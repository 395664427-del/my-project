# 模型接入一键化设计（DSH 参照）/ Model onboarding auto-flow design

**日期**: 2026-11-25 · **状态**: 已实现并浏览器 E2E 实跑通过（2026-11-25，3483a33）· **参照**: DSH 安装版用户指南
`docs/user/guide/providers.zh.md`（Desktop profile，ASAR 内读取）+ 本仓库 models.js 现状。

## 0. Abstract (EN)

Panoptes already has every backend primitive (probe `/api/model/available`, save, profile
vision-test, activate). The pain is orchestration: six manual steps across two UI regions.
DSH's model page solves the same problem with: write-only keys, catalog-or-probe model
lists (probe = convenience, manual = always available), a searchable checkbox picker,
and "changes apply on next request, no restart". We adopt that shape: **URL + Key →
auto-probe → chip picker with smart fast/strong defaults → one "Save & enable" button
that saves, vision-tests and activates with honest status**. Zero new backend endpoints;
frontend orchestration + two small additive UI affordances. Manual textarea stays as fallback.

## 1. 从 DSH 学到的五条原则（逐条对照）

| # | DSH 做法（providers.zh.md） | panoptes 现状 | 设计采纳 |
|---|---|---|---|
| 1 | 密钥**只写**：保存后只收脱敏描述符；输入框不回填；粘贴整项替换 | 已只写不回显（契约 §7.5/7.6），但无"已存密钥"可见指示 | 加**脱敏芯片**（首五后四，中间≥8 字符打点，同 DSH 口径），让"留空=沿用"看得见 |
| 2 | 模型列表**目录或探测**二选一；探测失败/空 → 手动录入效果完全一样（便利非保证） | 探测结果要手动点"追加"进文本框 | 探测成功 → **可搜索勾选芯片**；失败/空 → 自动露出手动文本框并给根因+处置（doctor 已备） |
| 3 | 探测用**表单当前** URL/协议/密钥；保存前不落任何东西 | doPull 已用表单当前值 ✔ | 保留；改为 **key/URL 变化 debounce 800ms 自动探测** + 手动重试按钮 |
| 4 | 变更**下一次请求生效，不重启** | DB 覆盖免重启 ✔ | 保留 |
| 5 | 排错表：症状→具体处置（401=查密钥；无 /models=手动录入；格式不识别=手动） | doctor 四步已落地 | 探测/保存/验证失败一律内联根因+处置，不再裸"调用失败" |

DSH 另有两条**不采纳**（如实说明）：内置提供商跟随发布列表+十分钟后台刷新（panoptes 无自有模型发布服务，网关列表即真值）；
推理等级/compat 开关表单化（panoptes 的 thinking 协商已自动学习持久化，无需用户手填）。

## 2. 目标流程（用户视角，三步）

```
┌─ 模型接入卡片 ────────────────────────────────────────────┐
│ 网关 URL  [https://…/v1        ]  预设(可选) [火山方舟▾]   │
│ API Key   [••••••••••••••••    ]  ✔ 已存密钥 sk-…a1b2 芯片 │
│                                                          │
│ 模型（自动获取中… / 已获取 12 个 / 失败:根因+处置）         │
│ [搜索____]  [✓glm-5.3-flash] [✓deepseek-v4.1-flash]       │
│             [ doubao-seed-2.1-pro] [ kimi-k2.7-code] …    │
│ 快模型 [glm-5.3-flash▾]  强模型 [glm-5.3▾]  ← 芯片供选     │
│ （探测失败时此处自动换成手动文本框，效果完全一样）           │
│                                                          │
│ [ 保存并启用 ]   状态芯片: 验证中… → 已验证✓ / 缺视觉⚠     │
└──────────────────────────────────────────────────────────┘
```

1. **填 URL + Key**（预设可选；协议固定 openai-completions，panoptes 只此一种）。
   key/URL 停手 800ms → 自动 `GET /api/model/available`（带表单当前 key）。
2. **勾模型**：芯片可搜索、勾选即入列表；快/强下拉由芯片供选，默认建议：
   快=名称含 flash/lite/mini/haiku 之首项，强=含 pro/max/plus 之首项，无匹配=列表首项；
   **建议只是默认值，用户可改**（不猜厂商能力，视觉能力靠第 3 步真实测试学习）。
3. **保存并启用**（一个按钮串既有端点）：
   `saveModelConfig` → `testModelProfile`（真实带图极小调用，学习 thinking/视觉）→
   通过则 `activateModelProfile`；状态芯片如实三态：
   - 已验证✓（可全流程）
   - 缺视觉⚠（聊天可用；全流程分析需视觉模型——给出换模型处置，不假装）
   - 失败✗（根因+处置内联，doctor 一键复查）
   验证失败**不撤销保存**（凭证与列表已落库，改模型再测即可，同 DSH"保存前不落、保存后不撤"）。

## 3. 改动面（最小）

- **后端：零新端点**。available/save/profile-test/activate 全在；可选加法：
  save 响应带 `profile_id`（若尚无）与脱敏描述符字段（public_profile 已有掩码口径则复用）。
- **前端 models.js**：自动探测 debounce + 芯片选择器 + 快/强默认建议 + "保存并启用"编排 +
  已存密钥脱敏芯片 + 失败内联根因（doctor 字段已备）。手动文本框保留为折叠 fallback。
- **i18n**：新增键 zh/en 同批（芯片/状态/建议提示约 12 键）。
- **测试**：契约——自动探测不落脚（保存前无写入）、保存并启用三态、缺视觉不假装、
  跨用户同形 404 不变；单元——默认建议启发式纯函数、debounce 取消旧请求。
- **不做**：多协议表单（panoptes 单协议）、后台定时刷新列表（网关列表按需探测）、
  推理等级手填（自动协商已覆盖）。

## 4. 验收口径

- 新用户从空库到"聊天可用"≤3 次点击（填两项→保存并启用）；全流程可用再加 0 次点击（自动验证）。
- 探测失败路径与成功路径**同等可用**（手动录入不被歧视）。
- 任何失败都有根因+处置；密钥全程只写；无重启。
- 门禁：dispatch/架构/i18n/secrets 全绿；并发会话编辑面不触碰。