# 控制台前台（web/）

九问百目 · Jiuwen Panoptes 的**指挥中心前台实现**：零构建、多页、中英双语、直接消费引擎真实产物。
本轮按 `specs/005-command-center/design/prototypes/` 的 **agentic 对话优先** 定稿重做：
首屏即对话入口，历史 / AR 工作台 / 报告 / 场景包 / 设置由对话卡或顶栏按需调出。

设计基准见 [`../specs/005-command-center/design/design.md`](../specs/005-command-center/design/design.md)，
IA 与用户旅程见 [`ia-map.md`](../specs/005-command-center/design/ia-map.md)，
可运行实现的设计留痕见 [`design-web.md`](../specs/005-command-center/design/design-web.md)，
观演台内核见 [`design-player.md`](../specs/005-command-center/design/design-player.md)。

## 跑起来

```bash
# ① 平台后端（推荐）：登录 / 多租户 / 任务 / 对话 / 模型配置
.venv/bin/python -m panoptes.platform serve --port 18898
# 打开 http://127.0.0.1:18898/web/index.html

# ② 只读预览数据面（无登录）：直接读 runs/ 里的真实产物 + 媒体 Range
python3 web/server.py 8000
# 打开 http://127.0.0.1:8000/web/index.html

# ③ 没有数据面：任意静态服务也能开（走 web/demo/ 的静态样例）
python3 -m http.server 8000        # 注意：不支持 Range，视频逐帧会受限
```

平台模式下的账号与模型（007）：

- 自助注册只要求**用户名 + 密码**；姓名/组织可选，平台暂不发送邮件。
- 管理员在「系统管理 → 游客令牌」签发一次性登录链接；每枚令牌只能成功兑换一次。
- 「模型与接入 → 模型档案」可保存多份不同厂家的档案；每份档案要先点「测试」通过快/强模型带图验证，才能用于全流程分析。
- 视频、任务、报告与模型配置按**用户**隔离：同租户成员也互不可见。
- 任务/AR 工作台底部的「逐笔模型调用」显示每次调用的 token、时延与缓存命中，失败任务也保留已发生用量。

没有产物时先跑一次零 token 的扫描（免费信号层是真实计算）：

```bash
.venv/bin/python -m panoptes.cli scan eval/videos/jilin_tonghua_rear_end.mp4
.venv/bin/python -m panoptes.cli analyze eval/videos/jilin_tonghua_rear_end.mp4   # 完整分析（会花钱）
.venv/bin/python web/tools/make_demo_run.py        # 零 token 桩运行，产出全量产物供前端联调
.venv/bin/python web/tools/make_demo_api.py        # 把 runs/ 导出成 web/demo/ 静态数据面
```

## 页面（按原型 S0–S8）

| # | 页面 | 文件 | 说明 |
|---|---|---|---|
| S0 | 登录 | `login.html` | 左品牌氛围 + 右表单；真登录（平台模式） |
| S1 | 注册 | `signup.html` | 姓名/工作邮箱/组织/邀请码/密码强度/条款；真注册 |
| S2 | 欢迎首页 | `index.html` | 吉祥物、分类 tab、推荐能力、大输入框（视频附件 + 场景包 + 扫描/全流程）、推荐提问 |
| S3 | 对话主控台 | `chat.html?id=` | 左会话栏 + 对话流；管线足迹卡 / 事件卡 / 候选事件对比表 / 多轮追问；表格排序、导出 CSV、并入报告 |
| S4 | AR 证据工作台 | `analysis.html?id=` | 上下文条（任务/工作台/报告互跳）、P0–P6 阶段条、三模式（实时/逐帧/扫描）、证据三元组、一键处置、导出证据包 |
| S5 | 报告库 | `reports.html` | 只列真实存在报告的已完成任务；按场景包/关键词筛选，直接打开报告、回工作台或导出 |
| S6 | 报告详情 | `report.html?id=` | 左目录 + 报告纸；六章节、已知局限、参数与成本、人工复核、并入的对比表、原文；顶部可回报告库/工作台 |
| S7 | 分析任务 | `history.html` | 统计卡、状态/场景包/时间筛选、任务表、分页、重新分析；完成后主操作直达报告 |
| S8 | 场景包工作台 | `packs.html` | 包列表、事件类型启停（管理员、写后端 + 审计）、参数只读、变更审计 |
| S9 | 设置 | `settings.html` | 语言（写回账户）、动效、账号与租户、数据源模式、通知（未接入如实说明） |
| — | 事件 | `events.html` | 跨任务事件；证据齐备 / 不完整 / 低置信度三分区（原有能力） |
| — | 模型与接入 | `models.html` | 模型来源、预设、用户自配密钥（加密保存 + 历史回滚） |
| — | 系统管理 | `admin.html` | 租户/用户/审计/凭证保全/备份 |
| — | 双速可观测 | `observability.html` | 快/慢通道时延与调用、口径声明 |
| — | 提交分析 | `submit.html` | 批量/直连提交入口（对话入口之外的备用路径） |

> `tasks.html` / `task.html` 保留为跳转页：任务列表 → `history.html`，任务详情 → `analysis.html`。
>
> **一级导航只有一套**：主控台 → 分析任务 → 报告库 → 事件 → 场景包 → 配置（模型/可观测/设置）。
> 聊天栏、应用侧栏、抽屉、账号菜单都读同一份 `APP_NAV`；页面只声明 `navActive`，不再各自维护菜单。
> 用户旅程固定为：主控台提交 → 对话/任务跟踪 → 工作台核证 → 报告库归档 → 报告详情交付。

## 架构要点

- **零构建**：页面壳只做 `import` + 挂载；无打包、无 CDN、无第三方运行时依赖（FR-057）。
- **只有一个文件与后端说话**：`app/api.js`（`api` = 平台后端；`dev` = `web/server.py` 只读数据面；`demo` = 静态样例）。
- **对话产出卡在读取时展开**：`messages` 表只存用户消息与"分析回合"（`task_id`），
  `platform/conversations.py` 在读取时按任务当前状态展开为管线卡 / 事件卡 / 表格卡——
  任务跑完了，对话里不会还停在"排队中"。
- **对话分流**：导出/处置/候选事件表等写操作或确定性卡片由编排器处理；自由提问、进度、事件、报告
  交给 openjiuwen `ReActAgent`（`agent/agent_runtime.py`），它自行调用平台只读工具，回复下方展示
  ReAct 模型、耗时、工具调用数与可展开轨迹。SDK 不可用/失败会如实回退单次回答并标注。真正的分析
  花费仍在任务里，预算可见。
- **任务级事实由服务端推导**（`platform/derive.py`），前端只显示。
- **执行过程可见**：任务页阶段条下方的时间线逐条显示阶段起止/耗时、产出计数、预算降档决策与
  真实调用次数；运行中每 2 秒从 `platform.progress.events` 与引擎台账刷新。扫描模式只显示
  P0+L0，旧任务没有 `events` 时退回阶段条事实，不推算。
- **观演台内核** `app/player.js`：HUD、四层带统一时间轴、逐帧读数、扫描窗口矩阵、对照窗、成本与降级。
- **双语完备**：`i18n.js` 是唯一字典，各视图用 `registerDict()` 追加；顶栏常驻"双语 0 缺翻"自检徽章。
- **全局指令窗格**：`app/drawer.js` 在非聊天业务视图挂右侧抽屉，自动携带当前任务/事件上下文。

## 自检

```bash
python3 web/tools/smoke.py                 # 14 页渲染 + 零控制台报错 + 双语无缺翻 + 出图
.venv/bin/python web/tools/smoke_platform.py --port 8161   # 真登录 / 真上传 / 真任务 / 对话链路 / 16 行页面
.venv/bin/python -m pytest tests -q        # 引擎、数据面与平台测试
```

## 边界（诚实登记）

- 检索已接 004 API：事件/报告文本、任务证据帧与任意入库视频帧走平台索引，前端不做本地关键词过滤。加载 SigLIP 2 时支持**以文/以图/以视频**三种查询，返回视频级 `groups` + 片段级 `clip`；`score_kind` 区分为 `lexical_v1`（词法）、`clip_cosine_v1`（视觉余弦）、`rrf_fused_v2`（融合）。未加载视觉编码器时图片/视频入口按 `/api/search/capabilities` 显示不可用，不得用 stub 冒充视觉相似度。
- **素材入库**：检索页的「视频素材入库」上传任意视频（不要求交通事故），后台按 1 fps 抽帧并编码；入库完成后可用文字/图片/视频检索，片段跳转到 `library.html` 的对应时刻。
- 测量数值一律**像素**；物理单位需要标定来源，未标定前不显示 `m` / `m·s⁻¹`。
- 事件优先级 P1/P2/P3 由严重度映射展示；引擎未提供更细的优先级字段，界面不猜。
- 通知/推送、SSO、密码找回、计费、对象存储与 docker compose 不在本版本；设置页与鉴权页均如实说明。
- 场景包目前只有引擎真实注册的交通包；扶梯/周界/仓储包标「规划中」，**不展示不可运行的假包**。
