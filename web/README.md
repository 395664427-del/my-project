# 控制台前台（web/）

九问百目 · Jiuwen Panoptes 的**指挥中心前台实现**：零构建、多页、中英双语、直接消费引擎真实产物。
设计基准见 [`../specs/005-command-center/design/design.md`](../specs/005-command-center/design/design.md)，
实现性设计留痕见 [`design-web.md`](../specs/005-command-center/design/design-web.md)，
观演台（播放 / AR HUD / 逐帧 / 扫描）的设计论证见 [`design-player.md`](../specs/005-command-center/design/design-player.md)。

## 跑起来

```bash
# ① 有数据面（推荐）：直接读 runs/ 里的真实产物 + 媒体 Range
python3 web/server.py 8000
# 打开 http://127.0.0.1:8000/web/index.html

# ② 没有数据面：用任意静态服务也能开（走 web/demo/ 的静态样例数据）
python3 -m http.server 8000        # 注意：不支持 Range，视频逐帧会受限
```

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
| 登录 / 注册 | `login.html` / `signup.html` | 视觉 + 本地校验；鉴权语义由 003 定义（页面明说不可真登录） |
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
- **只有一个文件与后端说话**：`app/api.js`（`dev` = `server.py` 数据面；`demo` = `web/demo/*.json`，同一形状与同一渲染路径）。003 后端就位后只改这一个适配层。
- **任务级事实由服务端推导**（`server.py` 的 `derive_status` / `derive_stages`），前端只显示——避免同一任务在两个界面里显示成两种状态。
- **观演台内核** `app/player.js`：HUD、四层带统一时间轴、逐帧读数（含"是否进入模型视野"）、扫描窗口矩阵与梯级路径、对照窗、成本与降级。数据全部来自观影包，不判定、不插值、不估算。
- **双语完备**：`app/i18n.js` 是唯一字典，顶栏常驻"双语 0 缺翻"自检徽章；缺翻元素会在页面上被点名。

## 自检

```bash
python3 web/tools/smoke.py                 # 11 页渲染 + 零控制台报错 + 双语无缺翻 + 出图
.venv/bin/python -m pytest tests -q        # 引擎与数据面测试
```

## 边界（诚实登记）

- 鉴权、多租户、检索索引、处置回写、报告 PDF 导出都**不在本目录**：分别由 003 / 004 定义，前台只消费契约。
- 检索当前是"已加载产物内的关键词过滤"，**不是语义检索**（004 未接入），页面已写明。
- 测量数值一律**像素**；物理单位需要 003/004 的标定来源，未标定前不显示 `m` / `m·s⁻¹`。
- 事件优先级（P1/P2/P3）字段当前观影包未提供（FR-021 待澄清），界面**不猜**、显式说明。
