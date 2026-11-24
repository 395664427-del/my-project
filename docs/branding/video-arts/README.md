# Video Arts · 定稿品牌资产（方案 I · 帧叠层）

> 状态：母版已选定（2026-11-24，候选见 `../video-arts-concepts/`）。
> 母题：三层错位帧 + 前层渐变播放块，对应「多片段并行切片、覆盖面累积、视频入口」。
> 配色沿用前端 token，未新增色值。

## 1. 色板锚点（与 `web/app/tokens.css` 一致）

| 角色 | 色值 | 用途 |
| --- | --- | --- |
| 主蓝 | `#0A59F7` | 中层帧描边、渐变起点 |
| 品牌紫 | `#7326FF` | 渐变终点 |
| 浅蓝灰 | `#C9D4E8` | 浅色版后层帧描边 |
| 浅蓝 | `#7CC4FF` | 深色版中层帧描边 |
| 浅紫 | `#B99CFF` | 深色版后层帧描边、渐变终点 |
| 墨色 | `#1D2433` | 浅色版字标 |
| 近白 | `#EAF1FE` | 深色版字标 |
| 深底渐变 | `#0E1B3D → #102A63 → #2A1E63` | 深色组合标背景 |

状态色（红/橙/绿）属事件分级，不进主标。

## 2. 资产清单

| 文件 | 形态 | 用途 |
| --- | --- | --- |
| `mark-light.svg` | 矢量图形标，透明底 | 浅色界面下的头像、折叠导航、favicon 源文件 |
| `mark-dark.svg` | 矢量图形标，透明底 | 深色背景适配版图形标 |
| `logo-light.svg` | 矢量横向组合标，透明底 | 浅色界面顶栏 / 文档主标源文件 |
| `logo-dark.svg` | 矢量横向组合标，深底渐变 | 登录页、指挥中心等深色场景源文件 |
| `mark-light.png` | 透明位图（按内容裁紧，约 699×538） | 浅色图形标工作位图 |
| `mark-dark.png` | 透明位图（按内容裁紧，约 699×538） | 深色图形标工作位图 |
| `light-logo.png` | 1280×480 浅色横向组合标位图（透明底） | 亮背景展示用位图稿 |
| `dark-logo.png` | 1280×480 深色横向组合标位图（深底渐变） | 深背景展示用位图稿 |
| `favicon.png` | 64² 透明位图 | 浏览器标签页 |
| `mascot.png` | 3D 助手机器人，透明底（母版 1092×1162；网页版 481×512） | 欢迎页主视觉、角落常驻助手；安装到 `web/assets/mascot.png`、`web/showcase/assets/img/mascot.png` |
| `render_marks.py` | 栅格化脚本 | 由同一套几何重绘 `mark-*.png`、`favicon.png` 与组合标位图 |
| `install_web_assets.py` | 安装脚本 | 裁紧组合标并拷贝到 `web/assets/`、`web/showcase/assets/img/` |

几何（viewBox 256）：三层错位圆角帧 `128×92`，后层 `(80,64)`、中层 `(64,78)`、前层 `(48,92)`；前层为蓝紫渐变填充块，白色播放三角 `(95,120)/(95,156)/(129,138)`。

## 3. 使用规则

- **明暗配对**：浅色版只放亮底，深色版只放深底，禁止错配；深底版的浅描边放白底会偏淡。
- **安全区**：图形标四周净空不小于前层块高度的 1/2；不得拉伸变形、改色、加投影或发光。
- **最小尺寸**：低于 24px 只保留图形标、不出现字标；16px 下三层帧可简化为两层。
- **组合轴**：图形在左、字标在右，共享中线；字标为几何无衬线，字重 700。
- **顶栏锁标实现**：图形标（`mark-light.png`）与实时 HTML 字标分开渲染，不在小尺寸下使用烘焙宽幅位图，保证字标清晰。
- **吉祥物动效**：机器人待机动画为 CSS `robot-bob` 轻微上下浮动 + 呼吸投影；已适配 `prefers-reduced-motion`，减弱动态时静止显示。多帧行走、逐帧眨眼等留待后续。
- **派生待补**：纯色平面版、黑色单色版、白色反白版；中英文双行锁定版（中文名待定后补）。

## 4. 待拍板 / 未完成

- **中文展示名**：目前控制台仅显示英文 `Video Arts`；中文译名或「英文主标 + 中文副标」双行结构待确认。
- **Slogan（暂定稿，待确认）**：中文「每一眼，都有据可查」/ 英文「Every frame, accounted for.」，已落进 `web/app/i18n.js` 与 `src/panoptes/i18n/strings.py`，定稿后可统一替换。
- **正式生产稿**：当前 SVG 为矢量源；本机缺少可靠的 SVG→PNG 矢量栅格器（ImageMagick 内置渲染器不支持渐变与空描边框），
  位图由 `render_marks.py` 按同一几何用 PIL 绘制。上线前建议在装有 rsvg-convert / Inkscape 的环境从 SVG 重新导出全套位图。
- 商标注册前核查 Video Arts 重名与可用域名。

## 5. 代码侧切换位置（已完成）

展示层已切到 Video Arts：

- 前端文案：`web/app/i18n.js` 的 `brand.*`、各 HTML `<title>`、登录 / 欢迎 / 报告页视图文案；后端文案：`src/panoptes/i18n/strings.py` 的 `brand.name/brand.slogan`、报告页眉页脚、ReAct/助手系统提示词、OpenAPI 标题、CLI 与启动横幅。
- 图像资产：`web/assets/logo.png` / `logo-dark.png` / `mark-light.png` / `favicon.png`；深色图形标另装 `web/showcase/assets/img/mark-dark.png`。品牌图片引用统一带 `?v=20261124b` 缓存戳，避免浏览器沿用旧位图。旧 3D 机器人 `mascot.png` 已无引用，保留在磁盘待确认是否删除。
- 数据库：本机 `var/platform.db` 种子租户 `t_4595b265729b0b22` 已由「九问百目」更新为 `Video Arts`；其余表命中的 `panoptes`/`openjiuwen` 均为保留的工程标识符（包路径、契约版本、引擎名、HTTP 头），非展示文案。
- `tokens.css` 色值与工程标识符不动：Python 包路径 `src/panoptes/`、CLI 命令 `panoptes`、localStorage 键、HTTP 头 `X-Panoptes-Client`、类名 `PanoptesAgentRuntime`、引擎标识 `openjiuwen` 等均保留，改名属破坏性重构，不随本次品牌切换进行。
