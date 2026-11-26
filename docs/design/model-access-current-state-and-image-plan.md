# 模型接入配置：现状系统性梳理 + 镜像形态简化设计

**日期**: 2026-11-26 · **状态**: 现状审计（含本机/容器实测）+ 设计提案（未动代码）
**触发**: 镜像分发形态要求「用户自己配置、无系统默认配置」，配置体验必须收敛到
**URL + API Key + 模型列表自动获取**，简单易用。
**关联**: [model-onboarding-autoflow.md](model-onboarding-autoflow.md)（2026-11-25 已实现的一键化）、
056 US3（模型接入契约）、060（模型参数兼容）。

> **v2 收敛（2026-11-26，用户拍板，已实施）**：不做多用户多套档案的复杂形态，
> **退化为「一套共享配置」**——管理员填一次 URL + API Key，模型列表自动获取，
> 保存并启用后全员共用。§7/§8 的多档案简化提案作废，以 §10 为准。
> 后端解析/加密/SSRF/验证机制零改动；改的是部署默认值 + 前端产品面。

## 0. Abstract (EN)

The platform already has a single server-side resolution chain (explicit profile > user default >
system default > local gateway > none), Fernet-encrypted key storage, an SSRF gate on every exit,
gateway `/models` auto-discovery with a 300s cache, real image-probe verification, and a
"URL + Key → auto-fetch → Save & enable" one-click UI (shipped 2026-11-25, browser E2E passed).
The Docker image ships **zero credentials and zero model profiles** — a fresh install is empty by
construction. What remains for the "user-configured, no system default" image product is:
removing deployment-specific leftovers (a hardcoded dedicated-gateway preset, bootstrap admin
defaults, vendor-specific fallback model names), adding first-run guidance, and collapsing the
models page to a single card for newcomers. This document maps the current state with measured
evidence from both the local process and the running container, then proposes the minimal change
set. No code was modified.

---

## 1. 一页结论

1. **后端机制已经齐了**：唯一解析入口 `modelconfig.resolve()`、加密库、SSRF 闸、`/models`
   自动拉取、带图真实验证、免重启生效——全部在位且有契约测试。
2. **前端一键化已经落地**（2026-11-25，commit `3483a33`）：填 URL+Key → 600ms 防抖自动拉模型 →
   芯片勾选 + 快/强自动建议 → 「保存并启用」一个按钮串 保存→带图测试→激活，三态诚实显示。
   浏览器 E2E 已通过（056 validation §US3）。
3. **镜像本身是干净的**：不含任何 Key、不含任何模型档案；全新安装后库是空的，
   必须有人（管理员或用户）在 UI 里配置。这一点**已经符合**「没有系统默认配置」的要求。
4. **但代码里有三处部署残留/默认值**会在通用镜像里造成困惑或安全隐患（§6）：
   专属网关预设写死、引导管理员默认用户名/口令/租户名、厂商兜底模型名。
5. **体验缺口不在机制而在编排**：新用户首屏没有「三步接入」引导；模型页对首次用户信息过载；
   旧 `PUT /api/model/config` 死路仍保留。这些是本次设计要收口的（§7–§8）。

---

## 2. 配置数据流：一张图看懂

```
                        ┌────────────────────────────────────────────────┐
                        │              配置从哪里来（四个来源）             │
                        └────────────────────────────────────────────────┘
 ① 用户档案（DB model_profiles, scope=user）      ← 用户在「模型与接入」页填 URL+Key 保存
 ② 系统档案（DB model_profiles, scope=system）    ← 管理员在「系统管理」页填（可选，镜像出厂为空）
 ③ 平台环境变量 PANOPTES_GATEWAY_BASE_URL/_API_KEY ← 仅运行时内存，不落库（容器编排可注入，当前 compose 未注入）
 ④ 本机 CLI 配置 ~/.kimi-code/config.toml 等       ← 引擎凭证单点读取（容器内不存在；仅本机开发有意义）

                        ┌────────────────────────────────────────────────┐
                        │   唯一解析入口 modelconfig.resolve()            │
                        │   优先级：显式档案 > ① > ② > ③/④ > none        │
                        │   每个出口都过 SSRF 闸 validate_endpoint()      │
                        └────────────────────────────────────────────────┘
                                   │                    │
                 聊天/ReAct（API 进程内）        全流程分析（worker 子进程）
                 resolve() → Gateway 对象        resolve() → resolved.child_env()
                 请求级 model_override 覆盖       注入 PANOPTES_GATEWAY_BASE_URL/_API_KEY
                 （聊天页选的具体模型）            引擎 llm/credentials.get_gateway() 读取
                                   │                    │
                        ┌────────────────────────────────────────────────┐
                        │  密钥纪律：Fernet 加密入库（var/secret.key）      │
                        │  接口只回掩码；日志经 redact()；审计不落密钥      │
                        └────────────────────────────────────────────────┘
```

### 2.1 解析优先级（服务端唯一实现，前台只显示 `source`）

`src/panoptes/platform/modelconfig.py:569-657`：

| 优先级 | 来源 | 条件 | 被拦/不可用时 |
|---|---|---|---|
| 0 | 显式指定档案 `profile_id` | 存在、启用、属主匹配（system 需管理员） | **不回退**，直接 `source=none`+原因 |
| 1 | 用户默认档案 | `allow_user_config` 开 | 落到下一级 |
| 2 | 系统默认档案 | `allow_system_models` 开 | 落到下一级 |
| 3 | 本机网关 | `allow_local_gateway` 开；env 优先，其次 CLI 配置 | 落到下一级 |
| 4 | `source=none` | — | 聊天降级提示；analyze 提交 422 |

- 三个策略开关默认全 True（`config.py:275-277`），管理台可改，**库中值覆盖 env 默认**
  （`modelconfig.policy()`，免重启）。
- 聊天入口还有请求级「具体模型」覆盖（`set_model_override`，`modelconfig.py:426-443`）：
  只替换模型名，不改端点/密钥/SSRF 闸；全流程任务在 worker 里按档案快/强执行，不消费该覆盖。
- **每个可用出口都经 `_ssrf_gate`**（`modelconfig.py:538-566`）：被拦 = `source=none`+双语原因，
  与「未配置」同形，调用方无需新增分支。

### 2.2 存储与密钥纪律

| 物 | 位置 | 说明 |
|---|---|---|
| 模型档案（真路径） | DB 表 `model_profiles` | URL/模型清单/快强/验证指纹/能力先验；Key 以 `api_key_enc` 密文存 |
| 旧配置表（死路） | DB 表 `model_configs` | 旧大表单 `PUT /api/model/config` 写这里，但 **resolve 不读它**；056 一键化已把主保存改走档案路径，旧 API 仅兼容保留 |
| 加密密钥 | `var/secret.key`（0600，Fernet） | 与 `jwt.key`/`media.key` 三钥分离；env/`*_KEY_FILE` 注入优先（056 R8） |
| 平台网关 env | `PANOPTES_GATEWAY_BASE_URL/_API_KEY` | 仅内存，不落库（`config.py:280-281`） |
| 本机 CLI 配置 | `~/.kimi-code/config.toml`、`~/.kimi/config.toml` | 只经 `llm/credentials.py` 单点读；多候选必须显式选择，不静默取第一个 |
| 历史版本 | `model_config_history` | 每作用域最多 10 份，密文原样回写可恢复（改错可撤销） |
| 验证状态 | `vision_ok` + `tested_fingerprint` | 指纹=URL+快强+清单+密文；改任何一项旧测试自动失效（`profile_fingerprint`） |
| 能力先验 | `capabilities_json` | thinking 协商学习结果（056/060），**不入指纹**，学习不使视觉测试失效 |

纪律（宪法 VIII）：Key 只写不回显（接口只回掩码）；日志/异常经 `redact()`；
审计只记 URL/模型名不记密钥；vault 备份必须「库+加密密钥」成对。

### 2.3 worker 子进程如何拿到模型

`tasks.py:341-364`：白名单 `child_env()` 只传只读运行配置（**凭证永不在白名单**）；
analyze/superpod 任务先 `_resolve_for_task()`（按任务的 user_id + model_profile_id 走同一 resolve），
再 `env.update(resolved.child_env())` 显式注入网关 env。引擎内 `get_gateway()` env 优先，
于是整条管线（P2/P3/P5/裁决）都用该任务的档案。未配置 → 任务直接 failed 并带双语原因，不静默。

### 2.4 SSRF 闸（简化体验不能绕过的部分）

`validate_endpoint()`（`modelconfig.py:58-142`）：
- 只允许 http(s)；生产（`PANOPTES_ALLOW_INSECURE_MODEL_URLS=0`）只允许 https；
- 禁 URL 内嵌口令；禁重定向（调用方 `allow_redirects=False`）；
- 解析后的所有地址不得是私网/环回/链路本地/保留地址（生产 `PANOPTES_ALLOW_LOCAL_MODEL_URLS=0`）；
- 域名白名单：**DB settings 键 `model_url_allowed_hosts` 覆盖 > env 引导值**，每次调用现读，
  API/worker/ReAct 免重启一致生效（056 T031/R3）；白名单命中跳过私网判断（运维显式信任），
  但管理台填写经 `normalize_allowed_hosts` 护栏：拒 IP/localhost/公共后缀（防 `.com` 级后门）。
- 本机 DNS 代理 fake-IP（198.18.0.0/15）问题有专门诊断：`dns_verdict`/`explain_block`/`diagnose`
  四步（DNS→SSRF→网关凭证→模型清单），双语根因+处置（056 诊断根因化）。

---

## 3. 本地现在到底是怎么搞的（实测，2026-11-26）

| 项 | 实测结果 |
|---|---|
| 运行进程 | `.venv/bin/python -m panoptes.platform serve --port 18898`（pid 3717，SQLite `var/platform.db`） |
| 进程 env | `PANOPTES_MODEL_URL_ALLOWED_HOSTS` 已设（专属网关域名）；`PANOPTES_GATEWAY_BASE_URL/_API_KEY` **未设** |
| DB 系统档案 | 1 条：preset=huoshan，base_url=专属网关 `…volceapi.com/v1`，快=deepseek-v4.1-flash，强=glm-5.3-flash，vision_ok=1，is_default=1（2026-11-23 配置） |
| DB 用户档案 | 无 |
| 旧 model_configs | 1 条 system 行（2026-10-20，历史遗留；resolve 不读） |
| 本机 CLI 配置 | `~/.kimi-code/config.toml` 与 `~/.kimi/config.toml` 均存在（内容未读，凭证纪律）→ `source=local` 兜底可用 |
| CLI 引擎（`panoptes analyze` 等） | **不走 DB**：直接 `llm/credentials.get_gateway()` = env > CLI 配置文件 |

**结论**：本地平台当前实际用的是「DB 系统档案」（管理员此前在 UI 配过），env 与 CLI 只是兜底。
本地开发之所以顺畅，是因为①库里已有配好的系统默认，②本机有 CLI 配置兜底，③白名单 env 已设。
这三件事**镜像里一件都没有**——这正是「本地能跑、镜像要用户自己配」的根源。

## 4. 容器/镜像现在到底是怎么搞的（实测，2026-11-26）

正在运行的 compose 栈（`deploy/compose.yaml`，项目名 panoptes）：api / worker / db(PG16) / redis / minio。

| 项 | 实测结果 |
|---|---|
| api 容器 env | `PANOPTES_GATEWAY_*` **未注入**；`PANOPTES_MODEL_URL_ALLOWED_HOSTS` 已设（56 字符=专属网关域名）；`PANOPTES_ENV=production`；两个 ALLOW_*_MODEL_URLS=0 |
| 容器内 CLI 配置 | 不存在（`/home/panoptes/.kimi*` 均无）→ `source=local` 分支在容器里永远落空 |
| PG 系统档案 | 1 条（管理员 2026-11-25 在 UI 配置，专属网关，vision_ok=1，is_default=1） |
| PG 用户档案 | 8 条（3 个测试用户自配：kimi-k3.1-pro / qwen4-max / hy4 / doubao / m-flash 等，多数 vision_ok=1） |
| 旧 model_configs | 空 |
| settings 表 | 无 model 相关键（白名单走 env 引导值） |
| compose env 锚点 | `x-app-env` **没有** `PANOPTES_GATEWAY_*` 变量；`.env.example` 也没有 → 容器形态从设计上就是「UI 配置入库」 |
| 镜像内容 | Dockerfile COPY src/web/scripts/specs/deploy-profiles；**无任何密钥、无任何模型档案**；migrate 只建表，bootstrap 只建管理员 |
| 生产 fail-fast | `app.py:236-265`：默认引导口令 / Cookie Secure=never / 允许 HTTP 或私网模型端点 → 拒绝启动；多副本禁三钥自动生成 |
| 安装器 | `scripts/install.sh`：预检→随机 .env（不覆盖已存在）→串行构建→等就绪→**一次性打印随机管理员口令**；不配置任何模型（留给 UI） |

**结论**：容器里模型配置**完全由 DB 驱动**（用户档案 / 管理员配的系统档案），没有 env 兜底、
没有 CLI 兜底。当前容器里的系统默认是测试时人工配的，**不是镜像自带的**。全新镜像安装后：
- 管理员登录 → 不配系统默认也可以；
- 每个用户自己在「模型与接入」填 URL+Key → 保存并启用 → 聊天/分析可用；
- 谁都不配 → 只能零 token 扫描，analyze 提交 422 `model_not_configured`，聊天如实提示未配置。

这与「镜像上来用户自己配置、没有系统默认」的目标**结构上一致**；要收口的是残留默认值与首跑引导（§6–§8）。

---

## 5. 现有 UI 与 API 盘点（简化设计的地基）

### 5.1 用户页「模型与接入」（`web/models.html` + `web/app/views/models.js`，2127 行）

已实现的一键化流程（056，2026-11-25）：

1. 预设下拉（可选，8 个预设）→ 自动带出 base_url（可改）；
2. URL / Key 输入停手 **600ms 防抖** → `GET /api/model/available`（用表单当前值，保存前不落任何东西）；
3. 成功 → **可搜索芯片勾选器** + 快/强下拉自动建议（快=flash/lite/mini/haiku 首项，强=pro/max/plus 首项，
   无匹配=首项；`suggest_roles` 只是默认值不是能力断言）；**不覆盖用户已选**（仅空时播种）；
4. 失败/不支持 → 状态行给根因，手动文本框自动展开，**手动录入与自动获取同等可用**；
5. 「保存并启用」一个按钮：档案 create/update → `POST /profiles/{id}/test`（快/强各一次真实带图极小调用，
   学习 thinking 能力）→ 通过则 `activate`；三态芯片：已验证✓ / 缺视觉⚠（聊天可用、全流程需换视觉模型）/
   失败✗（根因+处置+重测）；**验证失败不撤销保存**；
6. 辅助：一键诊断（doctor 四步面板）、单模型测试、已存密钥掩码芯片（留空=沿用）、
   档案列表（编辑/测试/设默认/删除）、历史版本恢复、对外集成 API Key 签发。

### 5.2 管理员页（`web/admin.html` + `admin.js`）

系统默认档案表单 + 档案表（**系统默认也必须过带图测试**，否则普通用户 analyze 被 422 拒）；
「读取本机配置」一键导入（经引擎凭证单点，加密入库，不回显）；三个策略开关；
模型 URL 白名单（DB 覆盖免重启）；vault 状态/备份。

### 5.3 聊天/首屏模型选择（`web/app/model-picker.js`）

DSH 式「选模型而不是选厂商」：`GET /api/model/catalog` = 各可用档案 × 网关实时 `/models`
（300s 短缓存；网关不支持时回落档案自存清单并标 `source=profile`）；
显示元数据来自 `model_catalog.json` + 管理设置 `model_catalog_meta` 覆盖（换网关/加模型不改代码）；
**只有已验证多模态的档案/模型可选**，未验证置灰并提示先去测试；无任何已验证档案时芯片禁用并如实提示。

### 5.4 API 面（`app.py:3056-3411` + 管理员面）

| 端点 | 作用 |
|---|---|
| `GET /api/model/presets` | 预设目录 + 策略开关 + configured |
| `GET/POST /api/model/profiles`，`PUT/DELETE /{id}` | 档案 CRUD（user/system 双作用域，租户+属主收窄，跨用户同形 404） |
| `POST /api/model/profiles/{id}/test` | 快/强真实带图测试，写验证指纹 + 能力学习 |
| `POST /api/model/profiles/{id}/activate` | 设默认；**未验证 409 拒绝** |
| `GET /api/model/available` | 拉网关 `/models`（可带 profile_id 用已存密钥）+ 快/强建议 |
| `GET /api/model/catalog` | 聊天模型选择器目录（实时+缓存） |
| `POST /api/model/test` / `POST /api/model/doctor` | 单模型探测 / 四步连接诊断 |
| `GET/PUT/DELETE /api/model/config`，`POST /config/restore` | **旧路径**（写 model_configs，resolve 不读）；仅兼容保留 |
| `GET/PUT /api/admin/model`，`POST /admin/model/import-local` | 系统默认 + 本机导入 |
| `PATCH /api/admin/settings` | 策略开关 + `model_url_allowed_hosts` + `model_catalog_meta` |

提交闸：`POST /api/tasks` analyze 模式未配置 422 `model_not_configured`、未验证 422 `model_not_verified`
（`app.py:1588-1592`）；提交页对应有「去配置模型」链接（`submit.js:442-443`）。

---

## 6. 与「镜像 = 用户自配、无系统默认」的差距清单

| # | 差距 | 证据 | 影响 | 级别 |
|---|---|---|---|---|
| G1 | **专属网关预设写死在代码里**：`huoshan-gateway` 预设的 base_url 是本部署专属网关域名 | `modelconfig.py:244-260` | 通用镜像用户看到一个不属于自己的网关预设，困惑且暴露部署信息 | P0 |
| G2 | **引导管理员默认值硬编码**：默认用户名/租户名/口令写在源码 | `config.py:540-542` | 生产 fail-fast 已拒默认口令、安装器已随机化，但默认用户名/租户名仍是部署残留；development 形态直接可用默认口令 | P0 |
| G3 | **厂商兜底模型名**：`DEFAULT_FAST_MODEL/DEFAULT_STRONG_MODEL` 写死两个厂商模型 | `src/panoptes/config.py:44-45` | 档案快/强为空时 resolve 会填这两个名字——对别的网关是无效模型名；保存路径已改「列表首项」兜底，但 resolve/CLI 兜底仍是厂商名 | P1 |
| G4 | **首跑无引导**：新装镜像用户登录后，聊天页只说「没有已验证档案」，没有「三步接入你的模型」行动卡；模型页首屏同时摆 有效配置/系统默认/大表单/档案列表/API Key/历史 多张卡 | `model-picker.js:22`、`models.js view()` | 首次用户不知道去哪、填什么；与「简单易用」目标差最后一公里 | P0 |
| G5 | **旧死路仍在**：`doSave`（PUT /api/model/config）按钮路径保留，写了不影响聊天/分析 | `models.js:1685-1709`、056 validation §一键化 | 用户/二次开发者可能误用；应弃用或重定向 | P1 |
| G6 | **本机网关分支在容器里永远落空但仍参与解析与文案** | `modelconfig._from_local`、compose 无 CLI 文件 | source 展示多一种无意义可能；镜像形态可显式 `PANOPTES_ALLOW_LOCAL_GATEWAY=0` 收干净 | P2 |
| G7 | 系统默认机制默认开启且管理台鼓励配置 | `_POLICY_DEFAULTS`、admin.js | 与「无系统默认」的产品口径需要明确决策：**机制保留（企业形态可选），镜像出厂为空、首跑不引导配系统默认**（现状已满足出厂为空） | 决策项 |

**已经满足的**（不需要改）：镜像不含密钥/档案；全新库为空；用户自配路径完整且一键化；
密钥只写不回显；SSRF/生产安全门；免重启生效；双语；探测失败手动同等可用。

---

## 7. 简化设计：URL + API Key + 模型列表自动获取

### 7.1 产品口径（建议拍板）

- **镜像出厂零模型配置**。系统默认机制保留为企业可选项，但首跑引导一律指向「配置你自己的模型」。
- 用户视角只有两个输入框：**网关 URL、API Key**。模型列表自动获取；快/强自动建议；一个按钮完成。
- 预设只是「帮你填 URL 的快捷方式」，不是必需步骤；任何 OpenAI 兼容端点走 custom 同等可用。
- 探测是便利不是保证：`/models` 不支持/失败 → 手动填模型名，效果完全一样。
- 能力不靠名字猜：视觉/thinking 一律靠保存后的真实带图测试学习（已有机制，不动）。

### 7.2 首跑流程（新用户，空库）

```
注册/登录 → 首屏（chat/welcome）出现行动卡：
┌──────────────────────────────────────────────────────┐
│  接入你的模型（约 1 分钟）                              │
│  ① 网关 URL   [https://…/v1            ]              │
│  ② API Key    [••••••••••••••••••••••  ]              │
│     模型列表自动获取中… → 已获取 12 个（可展开勾选）     │
│  [ 保存并启用 ]                                        │
│  常见提供商：火山方舟 / 智谱 / 百炼 / DeepSeek / 自定义   │
│  （点选只帮你填 URL；密钥永远只写不回显）                │
└──────────────────────────────────────────────────────┘
保存并启用 → 后台自动带图测试 → ✓ 已验证：回到首屏直接提问
                             → ⚠ 缺视觉：给「换视觉模型」处置
                             → ✗ 失败：根因+怎么办+重测（不撤销保存）
```

- 这张卡**复用现有 models.js 的表单逻辑与端点**（autoFetch/doSaveEnable/classifyTest），
  不新增后端端点；实现上是 welcome/chat 空态挂一个精简组件 + 跳转模型页锚点两条路。
- 模型页本身对首次用户收敛为**单卡**：URL+Key+自动列表+保存并启用；
  档案列表/历史/API Key/有效配置详情折叠到「高级与管理」区（老用户功能不减）。
- 快/强选择默认隐藏（自动建议已覆盖），展开「高级」才可见——用户不需要理解快/强。

### 7.3 错误处置表（内联双语，已有 doctor 字段支撑）

| 症状 | 根因码 | 处置 |
|---|---|---|
| 401/403 | model_auth_failed | Key 是否属于该网关/是否过期；保存后不回显，重新粘贴 |
| 连接失败/DNS | model_unreachable / dns_fail | 查网络/代理/域名拼写；离线环境需可达解析 |
| 被安全闸拒 | model_url_blocked | 生产只收公网 HTTPS；fake-IP 代理 → 管理台白名单加该域名（免重启） |
| /models 404/405 | supported=false | 手动填模型名，用「测试连通性」真实验证 |
| 带图失败纯文本成功 | model_vision_missing | 换视觉模型（本平台分析依赖多模态） |
| 激活被拒 409 | model_not_verified | 先通过带图测试再启用 |

### 7.4 验收口径（沿用 056 一键化设计稿并补镜像项）

1. 全新镜像安装 → 新用户从空库到「聊天可用」**≤3 次点击**（填两项→保存并启用）；
2. 探测失败路径与成功路径同等可用；任何失败有根因+处置；
3. 密钥全程只写、掩码、不落日志；无重启生效；zh/en 同批；
4. 镜像内 `grep` 不到专属网关域名/默认口令/厂商兜底模型名（G1–G3 收口后）；
5. 门禁：dispatch 指纹 / 架构 / i18n / secrets 全绿；契约测试覆盖首跑三态。

---

## 8. 最小改动清单（提案，未动代码）

### P0（镜像发布前必须）

| # | 改动 | 位置 | 说明 |
|---|---|---|---|
| T1 | 移除 `huoshan-gateway` 专属预设（或改为管理台可配置预设，settings KV `model_presets` 覆盖） | `modelconfig.py:244-260` | 通用镜像只留通用厂商预设+custom；本部署需要时经管理台加回，不改代码 |
| T2 | 引导管理员去默认化：镜像/安装器形态强制随机用户名外的口令（已有）+ 默认用户名/租户名改为安装器生成或首跑设置；development 保留便利但界面如实警示 | `config.py:540-542`、`install.sh` | 不破坏现有库（bootstrap 已存在则不动） |
| T3 | 首跑行动卡：welcome/chat 空态「接入你的模型」精简组件（复用现有端点与编排）+ 模型页首次用户单卡模式 | `welcome.js`/`chat.js`/`models.js` | 零新后端端点；i18n 同批 |
| T4 | 镜像形态 compose 锚点显式 `PANOPTES_ALLOW_LOCAL_GATEWAY=0`（容器无 CLI 配置，收干净 source 展示） | `compose.yaml x-app-env` | 本机开发不受影响 |

### P1（体验收口）

| # | 改动 | 位置 | 说明 |
|---|---|---|---|
| T5 | 兜底模型名去厂商化：`DEFAULT_FAST/STRONG` 置空，resolve 兜底改「档案清单首项」（保存路径已如此）；评估 CLI 引擎影响并同步 | `src/panoptes/config.py:44-45`、`modelconfig.resolve` | 需跑引擎侧回归；宪法 VI 网关切换回归口径 |
| T6 | 弃用旧 `doSave`/PUT 死路：前端按钮移除或重定向到档案路径；API 保留兼容但响应加 deprecation 提示 | `models.js:1685`、`app.py:3302` | 防误用 |
| T7 | 快/强折叠进「高级」；模型页卡片分层（首跑单卡 / 高级管理区） | `models.js formBody/draw` | 功能不减，首屏减负 |

### P2（可选）

- T8 管理台可编辑预设目录（settings KV 覆盖 PRESETS，含 base_url/显示名，不含密钥）；
- T9 URL 输入识别常见厂商主机自动选中预设（`match_preset_by_host` 已有，前端接上即可）；
- T10 自动获取后对候选模型做可选「视觉能力批量探测」（probe-suite 已有工具闭环，`docs/probe-suite/`），
  把 `model_catalog.json` 的 vision 声明从人工维护变实测——注意这是便利功能，默认不花用户 token，需显式点击。

### 不做（明确排除）

- 多协议表单（平台只 OpenAI 兼容一种协议）；
- 后台定时刷新模型列表（按需探测 + 300s 缓存已够）；
- 推理等级/thinking 手填（自动协商学习已覆盖，056/060）；
- 放宽 SSRF/密钥纪律来换「简单」（安全闸是体验的一部分：失败必须给根因，而不是放行）。

---

## 9. 实测证据索引（本报告所有「现状」断言的出处）

- 解析链/SSRF/探测/拉取：`src/panoptes/platform/modelconfig.py`（resolve 569-657、validate_endpoint 58-142、
  list_models 1110-1151、probe/probe_profile 1024-1202、suggest_roles 1087-1107、PRESETS 223-348）。
- 目录与缓存：`src/panoptes/platform/model_catalog.py`（300s TTL、meta 覆盖、verified 门）。
- 凭证单点：`src/panoptes/llm/credentials.py`（env>CLI、多候选显式选择、redact、能力 contextvar）。
- 加密与三钥：`src/panoptes/platform/secrets.py`、`config.py:560-669`、`vault.py`。
- worker 注入：`src/panoptes/platform/tasks.py:40-70,341-364,629-635`。
- API 与提交闸：`src/panoptes/platform/app.py:1588-1592,3056-3411,3416-3479`。
- 生产 fail-fast 与 bootstrap：`app.py:236-278`、`repo.bootstrap_admin`。
- 前端：`web/app/views/models.js`（autoFetch 1886-1956、doSaveEnable 1729-1769、classifyTest 1716-1727、
  formBody 1094-1185）、`web/app/model-picker.js`、`web/app/views/submit.js:442-443`、`admin.js`。
- 镜像/编排/安装：`deploy/Dockerfile`、`deploy/compose.yaml`（x-app-env 无网关变量）、
  `deploy/.env.example`、`scripts/install.sh`、`deploy/installer/README.md`。
- 本机实测：进程 pid 3717 env 检查（只报存在性）；`var/platform.db` 只读查询（不读密文/掩码）。
- 容器实测：`docker exec` 只读查询 PG 档案元数据（不读密文）；api 容器 env 存在性检查；CLI 文件存在性。
- 一键化历史：`docs/design/model-onboarding-autoflow.md`、`specs/056-huawei-cloud-readiness/validation.md`
  §模型接入一键化（commit 3483a33，浏览器 E2E 通过）；060 参数兼容（kimi/minimax thinking/temperature）。

**诚实边界**：本报告是现状审计 + 设计提案，未修改任何代码；§8 全部为待拍板/待实施项。
容器/本机实测只读取非密元数据，未读取任何 API Key、`.env`、CLI 配置内容或密钥文件。

---

## 10. v2 收敛：一套共享配置（2026-11-26 已实施）

**用户拍板**：「之前搞的是多用户配置多套模型，现在就退化成配置一套模型就行了，别搞太复杂。」

### 10.1 产品口径

- 镜像/容器形态默认 **一套共享配置**：管理员在「模型与接入」页填 **URL + API Key**，
  模型列表自动获取、快/强自动建议（折叠进「高级」），点「保存并启用」→
  自动带图测试 → 通过后全员共用。普通用户**只读**生效状态，无需也不能自配。
- 未配置时诚实提示「请联系管理员配置」；零 token 扫描仍可用。
- 旧的多用户多档案形态**保留为显式选项**（`PANOPTES_ALLOW_USER_CONFIG=1`），不删代码。
- 聊天页模型选择器不变：列出的就是这一套网关的实时模型（`/api/model/catalog`）。

### 10.2 改动面（后端零改动）

| 文件 | 改动 |
|---|---|
| `deploy/compose.yaml` | `x-app-env` 新增 `PANOPTES_ALLOW_USER_CONFIG:-0`、`PANOPTES_ALLOW_LOCAL_GATEWAY:-0`（镜像默认单配置；容器内本无 CLI 兜底） |
| `deploy/.env.example` | 文档化两个开关与单配置口径 |
| `web/app/views/models.js` | `singleMode()`（=服务端 `allow_user_config=false`）时：管理员主表单直接写**系统档案**（`scope=system`，复用既有 create/update→test→activate 与自动拉取编排）；普通用户只读 `singleUserNotice()+effectiveCard()`；隐藏多档案卡/系统卡/vault 卡/单模型测试按钮/清除按钮；快/强折叠进「高级」；新增 7 个 zh/en 配对键 |
| `tests/contract/test_model_single_config.py` | 新增 5 条契约：开关来自服务端、管理员配一套全员 resolve、普通用户自配 403/system 作用域 404、未配置诚实 none、聊天目录只列这一套网关 |

机制复用说明：单配置模式没有新端点、没有新表——「一套配置」就是既有系统默认档案
（`model_profiles` scope=system），`resolve()` 在 `allow_user_config=false` 时跳过用户分支
直达它；SSRF 闸、Fernet 加密、只写不回显、带图验证指纹、免重启生效全部原样。

### 10.3 验证（已跑）

- 新增契约 5/5 绿；模型面 scoped 回归 131 绿（model_access / onboarding / catalog / doctor /
  ssrf_gate / modelconfig_056 / installer / deploy_live_fixes）。
- `node --check` 通过；models.js zh/en 字典 287/287 配对、0 缺翻 0 重复；
  `check_i18n.py --check` 平台 745 键 missing=0；ruff 新测试文件通过。
- **预存失败（如实，非本次引入）**：`tests/integration/test_platform_api.py` 4 条旧
  `PUT /api/model/config` 死路断言在 HEAD 上同样失败（stash 对照确证）——056 一键化把
  resolve 切到档案表后遗留的旧契约，待后续随旧端点弃用一并处理。
- **浏览器 E2E 已跑（2026-11-26，本机 Chrome channel）**：`var/smoke_single/e2e_single_config.py`
  隔离实例（全新库 + 单配置开关 + 本地 mock 网关，零真实 token）全链路通过：
  管理员单卡片（多档案卡/单模型测试按钮消失、快/强折叠）→ 填 URL+Key 自动获取芯片
  （m-flash/m-pro 自动勾选）→ 保存并启用 → 「已验证并设为默认」（后端确证 scope=system、
  is_default、vision_ok=true）→ 普通用户只读提示 + 生效配置（无表单）、会话
  can_submit_analyze=true、聊天目录只列这一套网关；**零 pageerror**。
  截图：`var/smoke_single/01-admin-empty.png` … `04-member-readonly.png`。
  顺带修复：自动获取成功后手动录入框自动收起（需要时仍可展开）。

### 10.4 遗留（不在本次范围，避免复杂化）

- G1 专属网关预设、G2 引导管理员默认用户名/租户名、G3 厂商兜底模型名：
  预设目录受 056「extend, never rename」契约测试保护，清理需同步改契约，另行拍板。
- 首屏「三步接入」行动卡：单配置页已足够简单，首屏引导作为可选后续。