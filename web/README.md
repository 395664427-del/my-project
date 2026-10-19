# 控制台前台（web/）

九问百目 · Jiuwen Panoptes 的**指挥中心前台实现**：零构建、多页、中英双语、直接消费引擎真实产物。
设计基准见 [`../specs/005-command-center/design/design.md`](../specs/005-command-center/design/design.md)，
实现性设计留痕见 [`design-web.md`](../specs/005-command-center/design/design-web.md)，
观演台（播放 / AR HUD / 逐帧 / 扫描）的设计论证见 [`design-player.md`](../specs/005-command-center/design/design-player.md)。

## 跑起来

三种数据模式，同一套渲染路径——**页面上永远写着当前数据从哪来**：

```bash
# ① 真平台（推荐）：网关 + 多用户 + 任务队列 + 模型配置 + 受权媒体
.venv/bin/python -m panoptes.platform serve        # 默认 127.0.0.1:8080
# 打开 http://127.0.0.1:8080/web/index.html（首次启动自动建管理员 jamespang）

# ② 只读预览数据面：直接读 runs/ 里的真实产物 + 媒体 Range（无需 venv）
python3 web/server.py 8000
# 打开 http://127.0.0.1:8000/web/index.html

# ③ 连静态服务都不用：走 web/demo/ 的静态样例数据
python3 -m http.server 8000        # 注意：不支持 Range，视频逐帧会受限
```

模式由 `app/api.js` 探测 `/api/health` 决定：返回 `platform:true` → `api`；返回 `ok:true` → `dev`（只读预览）；
都探测不到 → `demo`（静态样例）。**写操作只在 `api` 模式可用**，其余模式下页面会明说"本地预览不可用"而不是伪造成功。

没有产物时先跑一次零 token 的扫描（免费信号层是真实计算）：

```bash
.venv/bin/python -m panoptes.cli scan eval/videos/jilin_tonghua_rear_end.mp4
.venv/bin/python -m panoptes.cli analyze eval/videos/jilin_tonghua_rear_end.mp4   # 完整分析（会花钱）
.venv/bin/python web/tools/make_demo_run.py        # 零 token 桩运行，产出全量产物供前端联调（产物自报家门）
.venv/bin/python web/tools/make_demo_api.py        # 把 runs/ 导出成 web/demo/ 静态数据面
```

## 页面

| 页面 | 文件 | 说明 |
|---|---|---|
| 登录 / 注册 | `login.html` / `signup.html` | 本地校验 + **真实登录/注册**（api 模式）；无后端时如实说明并给预览入口。未登录访问控制台会被转到登录页并记住来路 |
| 提交分析 | `submit.html` | 拖拽上传（进度条）→ 实测信息 → 关切/场景包/严格度/语言/模式（scan 零 token / analyze 会产生费用）→ 提交后跳任务详情；进行中任务可就地取消 |
| 模型与接入 | `models.html` | 当前生效来源（自有/系统/本机/未配置）+ 自有配置表单（预设→Key→快/强模型）+ 连通性自测 + 可用模型拉取 + API Key 签发/吊销 |
| 系统管理 | `admin.html` | 仅平台管理员：系统模型（含「读取本机 Kimi Code CLI 配置」）、用户、租户与配额、审计、系统设置 |
| 概览 / 检索 | `index.html` | 四类检索入口平级置顶 + 最近任务 + 统计 |
| 检索结果 | `search.html` | 时间轴视图；地图视图在无位置元数据时按 FR-005 明确说明不可用 |
| 任务列表 | `tasks.html` | 状态/事件/成本/耗时 + 筛选与搜索 |
| 任务详情 | `task.html?id=` | P0–P6 阶段条 + 观演台（三镜头）+ AR 证据卡三元组 + 处置入口 + 元数据与层状态 |
| 事件 | `events.html` | 跨任务；证据齐备 / 证据不完整 / 低置信度伪影 三分区 |
| 报告 | `report.html?id=` | 六章节 + 章节目录 + 原样 Markdown 导出 + 措辞红线自检提示 |
| 场景包工作台 | `packs.html` | 事件类型启停（本地 + 审计痕迹）、参数只读、双语字段覆盖计数 |
| 双速可观测 | `observability.html` | 快/慢通道时延与调用、逐提示词版本明细、口径声明 |
| 设置 | `settings.html` | 语言、动效开关（持久化 + 尊重系统偏好）、数据源状态 |

## 架构要点

- **零构建**：页面壳只做 `import` + 挂载；无打包、无 CDN、无第三方运行时依赖（宪法技术约束 / FR-057）。
- **只有一个文件与后端说话**：`app/api.js`。三种模式（`api` / `dev` / `demo`）**同一形状、同一渲染路径**，
  视图里没有任何 `fetch`，也没有第二套取值逻辑。
- **任务级事实由服务端推导**，前端只显示——推导函数只有一份：
  `src/panoptes/platform/derive.py`（纯标准库），平台后端与零依赖预览数据面**共用**（早先两份实现会漂移，
  同一个任务在两条路径下显示成两种状态，已收敛）。
- **登录态是真的**：会话在 HttpOnly Cookie 里（前端读不到、也拿不到令牌），
  写操作另带 `X-Panoptes-Client: web` 头（简单 CSRF 防护）；顶栏显示账号/租户/模型来源，管理员多一项「系统管理」。
- **观演台内核** `app/player.js`：HUD、四层带统一时间轴、逐帧读数（含"是否进入模型视野"）、扫描窗口矩阵与梯级路径、对照窗、成本与降级。数据全部来自观影包，不判定、不插值、不估算。
- **双语完备**：`app/i18n.js` 是唯一字典，顶栏常驻"双语 0 缺翻"自检徽章；缺翻元素会在页面上被点名。

## 自检

```bash
python3 web/tools/smoke.py                     # ① 只读预览：11 页渲染 + 零控制台报错 + 双语无缺翻 + 出图
.venv/bin/python web/tools/smoke_platform.py   # ② 真平台：真登录（填表单）/ 真上传 / 真任务（scan）/ 15 页 + 出图
.venv/bin/python -m pytest tests -q            # 153 项：引擎 + 数据面 + 平台后端
```

> `smoke_platform.py` 用 `.venv` 起平台与引擎，浏览器部分交给系统 python3 的 playwright
> （`web/tools/browser_check.py`）——两个解释器的编译扩展不通用，不能混在一个进程里。
> 匿名访问鉴权页时那次 `/api/auth/session` 的 401 是**预期内**的，脚本显式列出而不隐藏；
> 其余任何控制台报错都会让自检失败。

## 边界（诚实登记）

- 鉴权、多租户、任务队列、媒体受权**已由 003 后端提供**（`src/panoptes/platform/`），本目录只消费其契约
  （契约见 [`../specs/003-platform-backend/contracts/api.md`](../specs/003-platform-backend/contracts/api.md)）。
  仍未接入：检索索引与处置回写（004）、报告 PDF 导出。
- 检索当前是"已加载产物内的关键词过滤"，**不是语义检索**（004 未接入），页面已写明。
- 测量数值一律**像素**；物理单位需要 003/004 的标定来源，未标定前不显示 `m` / `m·s⁻¹`。
- 事件优先级（P1/P2/P3）字段当前观影包未提供（FR-021 待澄清），界面**不猜**、显式说明。
- **产物语言**：报告/观影包的语言在提交时确定。用中文跑的任务在英文界面里打开时，页面顶部如实标注
  「产物文字是中文、界面是英文，引用原文不翻译」——不重跑、也不假翻译。
