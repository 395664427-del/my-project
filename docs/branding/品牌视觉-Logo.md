# 品牌视觉・Logo 定稿（九问百目 / Panoptes）

> ⚠️ **已被取代（2026-11-24）**：本文件记录旧品牌「九问百目 / Panoptes」的历史规范，仅作存档。当前生效品牌为 **Video Arts**，定稿标识与资产见 `video-arts/` 目录；旧品牌历史概念对照见 `video-arts-concepts/`。

> 状态：
>
> **已定稿**
>
> （2026-10-19 选定「盾中之眼」浅 / 深成对母版）。
> 资产目录：
>
> `docs/branding/assets/`
>
> ；设计底稿：
>
> `.creative-design/panoptes-logo/brief.md`
>
> ；画布 Workspace：
>
> `cws_59037522014492418`
>
> （
>
> `/deliverables/panoptes-logo/final`
>
> ）。
> 早期未中选原型归档于 
>
> `docs/branding/archive/`
>
> ，仅备查，不得用于正式场景。

## 1. 品牌事实（逐字，不可改写）



| 项      | 内容                                        |
| ------ | ----------------------------------------- |
| 中文名    | 九问百目                                      |
| 英文名    | Panoptes（希腊语「百眼者」，阿耳戈斯・帕诺普提斯）             |
| Slogan | A hundred eyes on every frame.（百目所视，纤毫毕现） |
| 产品     | BS 架构 AI 视频异常事件分析通用平台，主动巡检式事件检测 + 跨模态检索   |
| 品牌母语题  | 多路相机、多个 agent，每一眼都在看；全视、守护、可信赖            |

## 2. 定稿造型：盾中之眼（Shield + All-Seeing Eye）



* **盾**：继承 MetroGuard / CityGuard 同源守护盾形语言；浅色版圆润收尖、稳重亲和，深色版更修长挺拔、有指挥中心气势。

* **一只全视眼**：盾内嵌**单只**杏仁形全视眼 + 圆瞳孔，表达 Panoptes「全视」。

* **密恐红线**：禁止小眼阵列、小点阵列、满屏像素 / 方块堆砌（v1 候选因此废弃）。

* 双语锁定：图形在左，中文「九问百目」为主识别、英文「Panoptes」从属，同一左对齐基线。

### 浅色版・SaaS 蓝白（亮背景）



![浅色组合标](assets/light-logo.jpg)

### 深色版・MetroGuard 指挥中心（深背景）



![深色组合标](assets/dark-logo.jpg)

## 3. 资产清单（`docs/branding/assets/`）



| 文件               | 形态 / 尺寸                      | 适用背景     | 用途                   |
| ---------------- | ---------------------------- | -------- | -------------------- |
| `light-logo.jpg` | 浅色组合标（白底，裁紧横版 1882×827）      | 亮 / 浅色背景 | 官网、登录页、文档、SaaS 界面亮区  |
| `dark-logo.jpg`  | 深色组合标（深蓝渐变底，裁紧横版 1704×714）   | 深 / 暗色背景 | 指挥中心、大屏、控制台、深色启动页    |
| `light-logo.png` | 浅色组合标 **透明底**（裁紧横版 1882×827） | 亮 / 浅色背景 | 放到任意浅色 / 彩色浅底，无白边    |
| `dark-logo.png`  | 深色组合标 **透明底**（裁紧横版 1704×714） | 深 / 暗色背景 | 放到任意深色面板 / 渐变底，无黑底   |
| `mark-light.png` | 无文字**图形标**（透明 1024²）         | 亮 / 浅色背景 | favicon、头像、折叠导航、加载图标 |
| `mark-dark.png`  | 无文字**图形标**（透明 1024²）         | 深 / 暗色背景 | 深色下的 favicon、头像、折叠导航 |

> 组合标已按内容边界裁紧为横版，四周留均衡安全边距，无多余空白；透明 PNG 已经确定性抠图并在白 / 品牌蓝 / 深底上验收：无残底、无白边、瞳孔与盾线完整。

## 4. 色板（定稿锚点实测，并列前端规范值）

### 浅色 SaaS 版（实测自 `light-logo.jpg`）



| 角色    | 实测色值      | 前端规范值     | 用途                 |
| ----- | --------- | --------- | ------------------ |
| 主蓝    | `#2C88F7` | `#1677FF` | 盾描边、瞳孔、英文 Panoptes |
| 盾浅填充  | `#D6E5F6` | `#E8F1FF` | 盾内轻填充              |
| 中文墨蓝黑 | `#1D3B63` | `#1D2939` | 「九问百目」主字标          |
| 背景    | `#FFFFFF` | `#FFFFFF` | 纯白                 |

### 深色指挥中心版（实测自 `dark-logo.jpg`，延续 MetroGuard/CityGuard）



| 角色             | 实测色值                   | 前端规范值                                       | 用途               |
| -------------- | ---------------------- | ------------------------------------------- | ---------------- |
| 品牌青（渐变描边 / 英文） | `#42D0FA`              | `#4A9EFF → #5AD7F7`（MetroGuard 青 `#3FE0FF`） | 盾 / 眼描边、Panoptes |
| 中文白            | `#EAF1FE`              | `#EAF0FA`                                   | 「九问百目」主字标        |
| 画布深蓝黑          | `#040A22 → #05163D` 径向 | `#0A1226`（更深 `#060A14`）                     | 页面 / 承托背景        |

界面状态色（**不进 Logo 主标**，仅指挥中心事件分级）：高危 `#FF6E76`、预警 `#FF9900`、正常 `#2ED3A0`、智能体紫 `#A98CFF`。

## 5. 随背景自动切换（light /dark）

核心规则：**浅色版只放亮底，深色版只放深底，绝不错配**—— 浅色墨字放深底会看不见，深色白字放白底会看不见。由主题决定显示哪一张。

### 5.1 手动主题切换（`data-theme`）



```
<img class="brand-logo logo-light" src="assets/light-logo.png" alt="九问百目 Panoptes">
<img class="brand-logo logo-dark"  src="assets/dark-logo.png"  alt="九问百目 Panoptes">
```



```
.brand-logo { display: none; height: 40px; width: auto; }
:root[data-theme="light"] .logo-light,
:root:not([data-theme]) .logo-light { display: inline-block; }
:root[data-theme="dark"]  .logo-dark  { display: inline-block; }
```

### 5.2 跟随系统 prefers-color-scheme（无手动主题时）



```
.logo-light { display: inline-block; }
.logo-dark  { display: none; }
@media (prefers-color-scheme: dark) {
  .logo-light { display: none; }
  .logo-dark  { display: inline-block; }
}
```

### 5.3 小尺寸 /favicon

导航栏折叠、浏览器标签、头像只用无文字图形标，并同样按主题换 `mark-light.png` / `mark-dark.png`；低于 24px 时只保留盾眼、不出现文字。

## 6. 使用规则与待办



* 安全区：Logo 四周净空不小于盾宽的 1/2，不得贴边、不得拉伸变形、不得改色或加投影 / 发光到主标上。

* 渐变只存在于深色展示版；正式印刷 / 单色场景需另出纯色平面版、黑色单色版、白色反白版（待派生）。

* 商标注册前核查 Panoptes 重名（见 `notes/命名决策记录.md`）。