# Contract: 模型接入与网关兼容 API（056 US3）

**Spec**: FR-016–021 / SC-003 | **Research**: R3/R4 | **Data Model**: §2.5/4
007 已交付的档案 CRUD/测试/激活/掩码/属主校验**全部延续不改**；本契约只列加法。

## 1. PATCH /api/admin/settings（变更：允许键集）

新增允许键：`model_url_allowed_hosts`（字符串，逗号分隔主机名）。

- 校验：逐项小写主机名（禁 scheme/path/端口/通配符）；非法 → 422 双语 `invalid_allowed_hosts`。
- 持久化：既有 `settings` KV（repo.put_settings）；审计既有 `admin_settings_update`（全 patch 入审计，hosts 非密钥）。
- **生效语义**：`validate_endpoint` 每次调用读 DB 值覆盖 env 引导默认（R3）——API 进程、独立 worker、ReAct 运行时**免重启**一致生效；DB 键缺失 → env `PANOPTES_MODEL_URL_ALLOWED_HOSTS` 引导值。
- 安全纪律不放宽：生产 https-only、私网/环回/链路本地/保留拒绝、禁重定向、URL 内嵌口令拒绝；白名单命中跳过 IP 检查的既有语义保留（代理 fake-IP 先例），**UI 修改时空值=任意公网放行必须双语安全提示**。
- 前端：admin.js 设置区新增主机名文本域（镜像数值行模式 admin.js:1441-1446）+ 双语说明。

## 2. GET /api/model/presets（变更：目录加法）

新增预设条目：
```json
{ "id": "huawei-maas", "kind": "openai", "needs_api_key": true,
  "label": { "zh": "华为云 MaaS（OpenAI 兼容）", "en": "Huawei Cloud MaaS (OpenAI-compatible)" },
  "base_url": "<待真实文档核实，附验证提示>",
  "models": [ { "id": "<待核实>", "tier": "fast" }, { "id": "<待核实>", "tier": "strong" } ],
  "note": { "zh": "默认值非可用性承诺：保存后请拉取可用模型并带图测试", "en": "Defaults, not availability promises: fetch models and run vision test after saving" } }
```
- ⚠ base_url/模型 ID 以华为官方文档核实后填入（U1）；`_save_profile` 经 PRESET_BY_ID 自动拾取，零处理器改动。
- 既有 7 预设不动（extend, never rename）。

## 3. POST /api/admin/model/import-local（变更：网关无关）

- 按本机配置 host 匹配预设 base_url 主机 → 选对应预设；无匹配 → `custom` + **空 fast/strong**（不猜模型名），响应提示管理员拉取/测试。
- 移除写死的 `preset="huoshan"` 与火山模型名（app.py:3197-3204）。
- `llm/credentials.py`：接受任何含 https base_url+api_key 的 provider section；多匹配返回候选列表供显式选择（不再首匹配）；env 优先与不回显纪律不变。

## 4. 档案能力协商（FR-019，加法）

- `model_profiles.capabilities_json`（V36）：`{"supports_thinking":"auto|yes|no","supports_reasoning_effort":false}`；**不入 profile_fingerprint**（学习不使视觉测试失效）。
- `POST /api/model/profiles/{id}/test`（既有）：平台 probe 探测 thinking 兼容性并把学习结果持久化到 capabilities_json；测试响应加法 `capabilities` 字段。
- `LLMClient`：no→永不发 thinking；yes→恒发；auto→现状探测；学习降级**只丢 thinking，不追加 reasoning_effort**（除非声明支持）。
- 4xx 归因：仅当实际发送了 thinking 且文案匹配才分类能力拒绝；其余 4xx 保持既有不重试+原文脱敏归因（诚实，不盲重试）。
- ⚠ MaaS 真实 400 文案核对前不得宣称兼容（U1）；mock 契约测试覆盖三分支。

## 5. 兜底模型名单一事实源（FR-021）

- `config.py:41-42` 为唯一默认常量源；app.py/tasks.py/__main__.py 散布引用改为导入（约 10 处，纯重构无行为变更）；档案字段为空时按文档化默认链解析（显式 id > 用户默认 > 系统默认 > 本机 env > none，既有）。

## 6. 网关切换回归门（FR-020 / SC-003，宪法 VI）

- 切换生产网关/模型 MUST 跑 `eval/seed/gt_v2.yaml` 种子回归（跑者 `scripts/eval_033_gt.py`，tasks 核实精确入口）出**前后对比表**落 validation.md。
- 真实网关缺失 → BLOCKED exit 诚实（`real_model_run=false`、`quality_conclusion=null`），不得以 fixture 冒充；一切质量指标 provisional。
- 对比表至少：5 段种子 × {事件产出数/确认态/调用数/token/墙钟}，提示词版本落盘（既有机制）。