# 九问百目 · Jiuwen Panoptes — AI 视频异常事件分析通用平台

> 中文名「九问百目」：「九问」承 openJiuwen 之问，「百目」即百眼——多路相机、多个 agent，每一眼都在看。
> 英文名 **Panoptes**（帕诺普提斯）：希腊语「百眼者」，「百目」的希腊语本尊；与 Jiuwen 家族神话命名风一致（JiuwenSwarm/Symbiosis）。
> Slogan：**A hundred eyes on every frame.** 百目所视，纤毫毕现。

> **BS 架构 · 多用户 · 对外 API · 中英双语** 的通用视频分析平台（v1.2）：上传视频提要求 → Agent 自主完成"体检 → 初筛 → 聚焦 → 校验 → 定量验证 → AR 标注 → 报告"；支持**以文搜视频 / 以图搜视频 / 以视频搜视频**；全栈 Docker 部署。
> **双语硬规则**：UI 每个可见字符串与 agent 产物（事件名/处置指引/报告）均中英双份，页内即时切换；品牌双语并排——中文语境「九问百目」，英文语境 **Panoptes**。
> 技术路线：通用多模态大模型（deepseek-v4.1-flash / GLM-5.3-flash，OpenAI 兼容）+ Agent 编排，**不用视频专有模型**；后台 openjiuwen，前台视觉分析指挥中心（风格对标 MetroGuard 并超越）。

## 项目定位

分析视频中**无需提问就该被发现的异常事件**：交通事故、违停、逆行、抛洒物、路面障碍、扶梯上小孩无人监管、大件行李、老人摔倒等，按行业场景包扩展（政务/工地/校园/医疗/消防/园区/零售…）。
与"视频问答"类工作（如港大 VideoAgent）的本质区别：**主动巡检式事件检测 + 跨模态检索**——输出不是一段回答，而是事件时刻 + 类型 + 证据链 + 标注视频，且分析产物自动进入可检索索引。

- 完整方案文档：[docs/视频异常事件分析Agent平台方案.md](docs/视频异常事件分析Agent平台方案.md)（**v1.2**：BS 平台形态 / 识别-聚焦-验证范式 / 升级阶梯 L0-L4 / 场景包+行业全景 / 重叠≠接触教训 / 时延预算）
- 架构图：[docs/diagrams/platform-architecture.html](docs/diagrams/platform-architecture.html) · 流程图：[docs/diagrams/agent-analysis-workflow.html](docs/diagrams/agent-analysis-workflow.html)
- 品牌视觉 / Logo 定稿：[docs/branding/品牌视觉-Logo.md](docs/branding/品牌视觉-Logo.md)（「盾中之眼」浅 SaaS 蓝白 / 深 MetroGuard 成对，含透明底、独立图形标与 light/dark 自动切换用法，资产在 `docs/branding/assets/`）
- 界面视觉：[docs/design/界面视觉规范-openJiuwen风格.md](docs/design/界面视觉规范-openJiuwen风格.md)（对标 openJiuwen 蓝紫配色/字体/组件 token）· 门户首页原型 `docs/design/portal-prototype.html`（默认中文可切英文）
- 视觉体系系统分析：[docs/design/视觉体系系统分析-openJiuwen与华为系.md](docs/design/视觉体系系统分析-openJiuwen与华为系.md)（openJiuwen 全站实测 + 华为云对照 + HarmonyOS 规范溯源，含色彩/字体/组件/布局/质感与 Panoptes 适配映射）
- 控制台工作台设计原型（SDD 留痕）：[specs/005-command-center/design/design.md](specs/005-command-center/design/design.md)（首屏布局分区 + openJiuwen token 映射 + US/FR 需求映射 + 设计图，原型副本与截图同目录）
- 方法论原型：`~/Desktop/AIVIDEOTEST`（5 段真实事故视频的完整分析实战，jilin 两次低速碰撞的定位过程是核心方法论来源）

## 目录结构

```
AIVideoPlatform/
├── .specify/                 # ★ Spec Kit：宪法、模板、脚本（SDD 骨架）
├── .zcode/skills/speckit-*   # ★ 用 $speckit-* 调用的 SDD 技能（zcode 集成）
├── specs/                    # ★ 规格库：00N = MN（见 specs/README.md 路线图）
│   ├── 001-pipeline-engine/  #   M1 深析引擎（Opsis P0-P6）——开发中
│   └── 002..006-*/           #   M2-M6 规格（plan/tasks 按 spec-kit 纪律在动手前生成）
├── src/panoptes/             # ★ 实现：models / media / signals / llm / prompts / pipeline / scenario / i18n
├── tests/                    # 单元（L0/L4 确定性）+ 集成（桩客户端，零 token）
├── eval/                     # 种子评测集：videos/（git-lfs）+ seed/gt_v2.yaml
├── legacy/aivideotest/       # 冻结的方法论原型脚本（M1 重构来源，含重构纪律）
├── docs/                     # 方案文档 + 架构/流程图 + 品牌视觉 + 界面视觉规范
├── notes/                    # 调研笔记、精读笔记
└── references/               # 第三方对标项目（只读；不入库，来源见 SOURCES.md）
```

## 开发方式：Spec-Driven Development

本仓库使用 **GitHub Spec Kit**。规格先行、代码随后；宪法（[`.specify/memory/constitution.md`](.specify/memory/constitution.md)）是不可协商条款，8 条原则涵盖证据链优先、免费信号先行、通用模型优先、双语完备、诚实降级、对照组与回归、场景包边界、凭证纪律。

```bash
# 在 ZCode 里按顺序使用（$ 前缀）
$speckit-specify    # 写需求（用户故事 + FR + SC）
$speckit-clarify    # 可选：消歧
$speckit-plan       # 出实现方案（含 Constitution Check 逐条对齐）
$speckit-tasks      # 拆任务
$speckit-analyze    # 可选：交叉一致性检查
$speckit-implement  # 执行
```

引擎怎么跑（M1 形态为 CLI）：

```bash
uv venv .venv --python 3.13 && uv pip install --python .venv/bin/python -e ".[dev]"
.venv/bin/python -m panoptes.cli doctor    # 环境自检（ffmpeg/依赖/凭证/双语，不显示凭证内容）
.venv/bin/python -m panoptes.cli packs     # 场景包一览
.venv/bin/python -m panoptes.cli audit     # 双语缺翻检测（应报 0）
.venv/bin/python -m panoptes.cli scan eval/videos/jilin_tonghua_rear_end.mp4   # 扫描分析：P0+L0，零 token
.venv/bin/python -m panoptes.cli analyze eval/videos/jilin_tonghua_rear_end.mp4 \
    --concern "分析有没有交通事故" --lang zh
.venv/bin/python -m panoptes.contracts     # 由模型生成观影包 JSON Schema（contracts/player-package.schema.json）
```

> ⚠️ `analyze` 会调用真实模型网关并**产生费用**（42.6s 视频全流程 ≈30 次调用，实测参考见方案文档 §8）。
> `scan` 不读凭证、不发一次模型调用：只跑 P0 体检 + L0 免费信号（覆盖 100% 时长），产出可播放的**观影包**，
> 模型层如实标 `pending`——"先给免费结论，再决定要不要花钱"（宪法 Principle II 的可执行形态）。
> 想先零成本验证链路：`pytest tests/integration`（桩客户端，不消耗 token）。

### 前台观演台原型（在线播放 / AR HUD / 逐帧分析 / 扫描分析）

```bash
python3 specs/005-command-center/design/serve.py     # 本地预览服务（支持 HTTP Range，必要时）
# 打开 http://127.0.0.1:8000/specs/005-command-center/design/console-player.html
python3 specs/005-command-center/design/shot_player.py --lang en   # 无头浏览器出图 + 零报错自检
```

原型是**可运行**的：真实种子视频 + 真实 L0 免费信号曲线（jilin 实测）+ 三个镜头（播放 HUD / 逐帧读数 /
扫描矩阵）共用一条时间轴；模型层为示例数据，逐层自报家门，可一键切到实测包看"模型层待执行"的真实形态。
设计留痕见 [`design-player.md`](specs/005-command-center/design/design-player.md)。

> ⚠️ **别用 `python3 -m http.server` 预览**：它不响应 `Range`，浏览器拿不到可寻址的媒体流
> （`video.seekable` 为 `[0,0]`），画面会永远停在第 0 秒，逐帧与跳时刻全部失效。`serve.py` 补上单段 Range（206）——
> 这是"在网页上逐帧分析视频"的最低服务要求。

### 控制台前台（`web/`，15 个页面，零构建）

```bash
# ① 真平台（推荐）：一条命令起网关 + 控制台 + 任务队列
.venv/bin/python -m panoptes.platform serve
# 打开 http://127.0.0.1:8080/web/index.html  （默认管理员 jamespang，口令见下方说明）

# ② 只读预览数据面（不装后端，直接读 runs/ 真实产物）
python3 web/server.py 8000                 # 静态 + Range 媒体 + /api/{tasks,packs,observability}
# 打开 http://127.0.0.1:8000/web/index.html

# ③ 连静态服务都不用：走 web/demo/ 的静态样例数据
python3 -m http.server 8000
```

前台**零构建**（原生 ES module，无 CDN、无打包器），三种数据模式（真平台 / 只读预览 / 静态样例）
由 `web/app/api.js` 一个适配层切换，**同一套渲染路径**：切到哪种模式，页面上都会写明当前数据从哪来。

页面：登录、注册、概览与四类检索、检索结果双视图、**提交分析**、任务列表、
**任务详情（阶段条 + 观演台 + 证据三元组 + 处置流）**、事件、报告六章节、**模型与接入**、
场景包工作台、双速模型可观测、设置、**系统管理**（仅平台管理员）。

```bash
python3 web/tools/make_demo_run.py         # 可选：零 token 桩运行，产出全量产物供前端联调（产物自报"桩生成"）
python3 web/tools/make_demo_api.py         # 可选：把 runs/ 导出成 web/demo/ 静态数据面
python3 web/tools/smoke.py                 # 自检①（只读预览）：11 页渲染 + 零控制台报错 + 双语
.venv/bin/python web/tools/smoke_platform.py  # 自检②（真平台）：真登录/真上传/真任务/15 页/双语 + 出图
```

实现说明见 [`web/README.md`](web/README.md)，设计留痕见
[`design-web.md`](specs/005-command-center/design/design-web.md)。

### 平台后端（003：网关 / 多租户 / 任务队列 / 模型配置）

```bash
.venv/bin/python -m panoptes.platform serve      # 起服务（网关 + 控制台静态站点）
.venv/bin/python -m panoptes.platform doctor     # 自检：数据目录/密钥箱/账号/双语/ffprobe/网关
.venv/bin/python -m panoptes.platform list-users # 列出用户、角色、租户、模型来源
.venv/bin/python -m panoptes.platform create-user <用户名> <口令> --role member
.venv/bin/python -m panoptes.platform import-local-model  # 把本机 Kimi Code CLI 网关写为「系统默认模型」（加密入库）
```

- **首次启动**自动建立平台管理员与租户：用户名 `jamespang`，口令取环境变量 `PANOPTES_ADMIN_PASSWORD`，
  未设置时用内置默认值 `Nimei1234`。**已存在则绝不重置口令**；仍在用默认口令时，顶栏与健康接口都会如实提示。
- **模型配置**（本次新增的运营面，接口契约见
  [`contracts/api.md`](specs/003-platform-backend/contracts/api.md) §7）：
  管理员在「系统管理」里配一次**系统默认**（可一键「读取本机 Kimi Code CLI 配置」并加密入库），
  所有用户零配置即可提交分析；用户要用自己的模型时，在「模型与接入」填一屏（选预设 → 填 Key → 选快/强模型 → 测试连通）；
  解析优先级固定为 **用户自有 > 系统默认 > 本机网关 > 未配置**，由服务端唯一实现。
  内置预设覆盖火山方舟（含 `deepseek-v4.1-flash` 快 / `glm-5.3-flash` 强）、Kimi Code CLI 托管后端、
  DeepSeek、智谱、阿里百炼与自定义 OpenAI 兼容端点。
  **本机现状**：系统默认已配置为「火山方舟（火山云）· `deepseek-v4.1-flash`（快）/ `glm-5.3-flash`（强）」，
  两个模型都用合成测试图做过真实连通与视觉自测（均返回"红色"，1.5-2.0s）；其他用户不配模型即可直接用。
- **任务**：`scan`（P0+L0，零 token，不需模型）与 `analyze`（全流程，调模型并产生费用）两种模式；
  引擎跑在**子进程**里、凭证经环境变量注入（子进程结束即消失）；失败/超时/重启一律落到明确终态并带原因，
  绝不留在"假的运行中"。进度由引擎按阶段写 JSONL，平台只读不改写。
- **凭证纪律**：平台网关凭证只从环境变量来，不落库；用户/系统自配的 API Key 需跨重启保留，
  故 **Fernet 加密入库**（`var/secret.key` 权限 0600，`var/` 已 gitignore），读接口只回掩码、
  本地网关连掩码都不回、日志与审计不含密钥（宪法 Principle VIII 的有界例外，见 `platform/secrets.py`）。
- **多用户与保全**：每个用户一份配置、各自加密、互不可见；密钥分离（凭证加密 `var/secret.key` /
  会话签名 `var/jwt.key`，轮换前者不会把大家踢下线）；误改可撤销（每作用域留 10 个历史版本，
  一键恢复）；`python -m panoptes.platform backup` 把 **`platform.db` + `secret.key` 成对**快照
  （两者必须一起还原，否则已存密钥全部无法解密）；`doctor` 会报加密密钥指纹、备份数与
  "哪条配置已无法解密"。这些事实同时写在「模型与接入」页上，不靠口头约定。
  该快照保全**账号/配置/任务记录**，**不含**上传视频与产物（`var/uploads`、`var/tasks`）——
  那两类请单独做文件级或对象存储备份。


## 路线（详见方案文档 §9）

| 里程碑 | 内容 | 状态 |
|--------|------|------|
| **M1** 引擎 PoC | Opsis P0-P6 管线 + T1-T8 工具 + 免费信号 L0/L4 + 预算断路器（CLI） | 🚧 **开发中**：spec/plan/tasks + 管线端到端跑通 |
| M2 | openjiuwen agent 化：Opsis/Skopos 注册，衔接 Aletheia 第二意见与 Noesis 报告 | 规格就绪 |
| **M3** 平台骨架 | FastAPI 网关（JWT 多用户 + API Key 配额审计）+ 队列 + 受权媒体 + 模型配置 | 🚧 **开发中**：网关/多租户/队列/媒体/模型配置/管理面已落地（26 项集成测试）；对象存储与 docker compose 待做（本地为 SQLite + 文件系统） |
| M4 | 检索子系统：跨模态索引 + 以文/图/视频搜视频 + 误报记忆降权 | 规格就绪 |
| M5 | 指挥中心前台：检索首屏 / 任务时间线 / 场景包工作台 / 地图-时间轴双视图 + 双语 | 规格就绪 + 界面设计原型 |
| M6 | 评测回归 + 场景包扩展：eval_harness（gt_v2）+ 扶梯/政务两个新包 | 规格就绪 |

> 与旧版路线（"M2 服务化 → M3 AR 渲染 → M4 前端 → M5 评测"）的差异：编号已按设计文档 **v1.2 §9** 对齐（M2=agent 化、M3=平台骨架、M4=检索、M5=前台、M6=评测回归）。

### M1 当前能力与已知边界（诚实登记，不掩盖）

**已实现**：P0 体检与策略分档 · L0 帧差突变榜（全片 100% 覆盖、零 token）· SSIM 关键帧去冗（默认开启，实测 50→9-12 帧）· 含强制对照窗的滑窗初筛 · V-gap 聚焦审问与 Gap 触发器升档 · P3 连续校验（消除时序伪影，含矛盾登记）· P4 定量测量（模板匹配 + 相位相关 + 间隙扫描，与 P3 并行）· AR 标注视频 + contact sheet · 六章证据链报告（中英双语）· 预算断路器与固定降级链 · 结果缓存。

**已定型的实现事实（核验过，与文档表述有出入）**：
- 种子集 5 段视频的容器时长与 `帧数/fps` **完全一致**（差异 0.000s）——设计文档教训 9 的 "30.1s vs 28.6s" 是**内容覆盖时刻**（21.3s 后篷布遮挡），不是元数据缺口。
- legacy 脚本里**没有**帧差/SSIM/模板匹配/相位相关的实现（只留下当时的结果常量），L0/L4 是从零实现并重新基线的：在 jilin 上复核，设计文档点名的四个突变时刻在原始帧差榜上的排名为 1/3/4/20。
- `legacy` 脚本内联 GT 把 motorcycle 记在 24-30s，与权威 `gt_v2` 的 2.0-4.5s 冲突——**以 gt_v2 为唯一评测口径**。

**尚未完成 / 边界**：
- **真实模型端到端效果验证（种子集 5 段回归）尚未运行**——需确认费用后再执行；L0/L4 与全链路已用合成视频 + 桩客户端验证（153 项测试通过）。
- 长视频（>10min）的完整分段分析与时间线合并未实现（P0 只给分段策略决策）。
- 场景包只有交通包一个实例；扶梯/政务包与"通用事件原语"机制属 M6。
- 目标框来自 L4 模板匹配跟踪（本平台不使用专用检测模型），不是检测器输出。

### M3 当前能力与已知边界（诚实登记）

**已实现**：账号口令（scrypt）+ JWT 会话（HttpOnly Cookie，改密/停用即失效）、租户隔离（跨租户一律 404、与不存在不可区分）、
平台管理员 / 租户管理员 / 成员三种角色、API Key 签发（完整值仅一次）- 吊销 - 用量 - 审计、视频上传（ffprobe 解码实测体检，不可解析不登记）、
任务队列（scan 零 token / analyze 全流程）与子进程执行、阶段进度（引擎写 JSONL，平台不推断）、取消、超时、
重启后孤儿任务如实置失败、受权媒体（单段 Range 206，逐帧与跳时刻的前提）、产物下载白名单、
场景包与双速可观测（租户范围）、模型配置（系统默认 / 用户自有 / 本机网关三级解析 + 连通性自测 + 可用模型拉取）、
平台级双语（含语言协商 `?lang=` > `Accept-Language` > 用户 > 租户 > 默认，缺翻数 0）、审计（追加式）、

**尚未完成 / 边界**：
- **对象存储与 docker compose 未做**：本机形态是 SQLite（WAL）+ 本地文件系统（`var/`），一键起栈是"一条命令"而非容器编排。
- **通知/推送未做**：任务状态只能轮询（003 spec 已把推送列为 M5 之后）。
- **SSO / 邮件邀请 / 密码找回未做**：邀请码目前就是租户 id（可作为"加入既有租户"的凭据），没有独立的邀请码管理。
- **配额只做限制与计量，不做结算**：`call_quota = 0` 表示不限；调用次数来自产物里的预算账簿，非逐次实时计量。
- **长视频（>10min）与并发排队策略**：单租户并发上限未做，执行位由 `PANOPTES_TASK_CONCURRENCY` 控制。
- **产物语言**：报告与观影包的语言在**提交时**确定（`--lang`）。用中文跑的任务在英文界面里打开时，
  页面会如实标注"产物文字是中文，界面是英文"，不重跑、不假翻译。

## 对标项目与借鉴点

| 项目 | 现状 | 我们借鉴什么 |
|------|------|-------------|
| [PANDA](https://github.com/showlab/PANDA)（NeurIPS 2025） | ⚠️ 代码未放出（repo 只有 README）；论文已存 papers/ | 场景感知策略规划、异常知识 RAG、chain-of-memory——对应我们的"场景包+Agent 决策点"，是方法论对标 |
| [SeeUnsafe](https://github.com/ai4ce/SeeUnsafe)（AAP 2025） | 代码完整，需配 GroundingDINO+SAM+GPT-4o | **视觉提示增强**：检测框+分割叠加后再给 VLM 看——解决低速角落剐蹭（jilin 事件①型）漏检的强化版 ROI 方案 |
| [ai_video_stream](https://github.com/jin38324/ai_video_stream)（MIT） | 代码完整可跑（vLLM+Qwen2.5-VL） | SSIM 关键帧去冗余、事件分级告警、摘要聚合、WebSocket 推送——P1/P6 的工程雏形 |
| [LAVAD](https://github.com/lucazanella/lavad)（CVPR 2024）*第二梯队* | 代码完整 | caption→异常打分的免训练流程 |
| [AnomalyRuler](https://github.com/Yuchen413/AnomalyRuler)（ECCV 2024）*第二梯队* | 代码完整 | 从正常片段归纳规则——场景包提示词的规则化 |

**差异化定位**（GitHub 调研 2026-10 结论）：完整组合无人做过。我们的独门点：
1. **定量测量通道**（模板匹配位移曲线/相位相关/间隙归零判接触）——学术圈口径是分段 AUC，无人做时刻级定量验证；
2. **证据链报告 + 人工复核建议**（帧 + 测量值 + 模型原话三元组）；
3. **成本断路器与诚实降级**（超限自动降参并把降级写进报告）；
4. **场景包机制**（交通/扶梯/养老各一包：事件清单+提示词版本+GT 回归集）；
5. 国产大模型直连（deepseek-v4.1-flash / GLM-5.3-flash，OpenAI 兼容）。

## 实现载体（2026-10-19 决策，v1.3 修订）

**本仓库承载方案文档 + SDD 规格 + M1 引擎实现**；CityGuard（`~/Desktop/AgenticVideoPlatfrom`）作为 openjiuwen 运行时与组件的**参考底座**（M2 起对接，按 spec 002 的装配契约挂载，不作为本仓库的运行时依赖）：

1. **离线深分析管线 P0-P6** → 已在 `src/panoptes/` 实现为独立可测的引擎；M2 再把它注册为中心上的 Opsis agent（`TOOL_SPECS`/`ROLE_TOOLS` 同款方式），确定性兜底路径保留（符合其 honesty contract）
2. **定量测量工具**（模板匹配位移/相位相关/间隙归零）→ 已实现为 `signals/` 零 token 模块，M2 注册为 Opsis 的零 token tool
3. **AR 标注渲染器** → 已实现为交付物生成模块（标注视频 + 关键帧 contact sheet）
4. **证据链事件 schema** → 已定型为 `models/evidence.py` 三元组 + `contracts/event.schema.json`
5. **低速接触场景 + 困难样本回归** → `eval/seed/gt_v2.yaml` 已并入 AIVIDEOTEST 5 段（含 jilin 负转正的修订史）；场景包按 `extend, never rename` 扩展
6. **场景包机制** → 已实现为 `scenario/`（交通包实例就绪；扶梯/政务包属 M6）

> v1.2 的"不另起代码库"决策已在 v1.3 修订为"本仓库实现 + CityGuard 作参考底座"。原因：v1.2 的产品定位（BS 平台 + 新前台 + API 网关 + 新管线）与 CityGuard 的原型形态差异已大到"改它不如按规格新建"，而 CityGuard 中真正可复用的部分（openjiuwen 运行时模式、embedding 服务、场景 id 词表）通过 spec 002 的装配契约对接，比直接改写更可控。

## 精读笔记约定

`notes/` 下每个对标项目一篇 `<名字>-精读.md`：架构图、可复用部件清单、与 P0-P6 管线的映射、不能用的部分及原因。
