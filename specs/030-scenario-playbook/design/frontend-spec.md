# 前端规格 · 场景 Playbook Studio（030）

> **状态**：设计规格（2026-11-04）· 对应页面 `web/playbook.html`（**演示数据，未接任何 `/api/playbooks/*`**）
> **写入边界**：本文件是 030 前端唯一交付物；本任务未修改 `web/`、`src/`，未 `git add/commit`。
> **事实基线**（本规格逐条对照过，不是推测）：
> - `web/playbook.html`（25 行）、`web/app/views/playbook.js`（569 行）、`web/app/playbook.css`（217 行）
> - `specs/030-scenario-playbook/spec.md`（US1–US7 / FR-013·027·028 / SC-004）、`plan.md`
> - `specs/030-scenario-playbook/design/design.md`（§3 / §3.6–3.10 / §5）
> - `specs/030-scenario-playbook/contracts/packflow.schema.json`、`node-descriptor.schema.json`（**真实字段名的唯一来源**）
> - `src/panoptes/scenario/playbooks/builtin/*.yaml`（6 份真实 IR）、`src/panoptes/agent/playbook/{validate,lint,execute,errors}.py`（真实 `Issue` / `RunTrace` 结构）
> - `web/app/shell.js`、`proto.css`、`flow.js`/`flow.css`（023 既有交互）、`ui.js`、`tokens.css`、`harmony.css`、`api.js`、`i18n.js`
> - `web/tools/smoke.py`（自检与出图口径）
>
> **诚实边界（本规格反复强调）**：`/api/playbooks/*` **不存在**；`playbook_versions`（V21）**未建**；`agent/playbook/trace.py` **未建**；当前页面所有流程、版本、数据集、成本、准确率均为**写死的演示数据**。
> 本规格描述的是**要建成的界面契约**，不是"已接后端"的现状。第 15 节逐项给出「已实现 / 待建」。

---

## 0. 术语与本规格的读法

| 词 | 本规格里的含义 | DOM 前缀 |
|---|---|---|
| 三视图 | 作者（Author）/ 值班（Duty）/ 审计（Audit），共享同一份 RunTrace（US6） | `pb-view-*` |
| 区域 | 页面固定分区（顶栏/左栏/画布/检查器/输入坞/抽屉） | `pb-*`（沿用现有 CSS 命名） |
| 组件 | 可独立渲染、有数据来源与状态机的单元 | `data-pb="<组件>"` |
| 物化面（后端） | `pipeline`（编译）/ `workflow`（解释 DAG）/ `agent`（策略骨架）（FR-016） | 不进 UI，映射见下条 |
| 页面模式（UI） | 页面上的三面：`pipeline` / `agent` / `knowledge`（design §3.6）。与后端物化面**不是一一对应**：`knowledge` 是设计演示面（知识库属 031 候选，spec §3.8 已声明） | `mode` |
| 上限 | `claim_ceiling ∈ {confirmed, suspected, observation}`（FR-011） | 只读徽章 |

**约定**：本节所有 CSS class 都以 `pb-` 开头并落在 `web/app/playbook.css`；所有字符串走 `t("pb.*")`；所有焦点/键盘行为按 §11；所有数字若来自演示数据必须带 `示例` 芯片（§13）。

**组件树（目标态，一次渲染完成，事件用委托）**

```
body
└─ #app                              ← shell.mount() 注入（不改 shell）
   ├─ header.topbar                  ← 全局顶栏（shell.js，本页不改）
   ├─ div.app-shell
   │  ├─ nav.side-nav#sideNav        ← 全局左导航（nav-collapsed 由 shell 管）
   │  └─ main.main#view
   │     ├─ div.pb-pagehead          ← C01 页面顶栏（包 / 版本 / 成熟度 / 操作）
   │     └─ div.pb-shell[data-pb="shell"]
   │        ├─ aside.pb-rail         ← C02 + 知识源块
   │        ├─ section.pb-center
   │        │  ├─ div.pb-modebar     ← C04
   │        │  ├─ div.pb-canvas-head ← 画布局部信息（节点数/层数/缩放/回放/校验时间）
   │        │  ├─ div.pb-canvas#pbCanvas ← C05/C06/C07 + C16 trace overlay
   │        │  ├─ div.pb-legend      ← C07
   │        │  └─ div.pb-dock        ← C18 + C17
   │        └─ aside.pb-panel        ← C08–C15
   ├─ aside.pb-drawer#pbDrawer       ← C13 数据集抽屉（overlay）
   ├─ div.pb-toast#pbToast           ← C19
   └─ div.pb-trace-drawer#pbTrace    ← C16 审计视图（overlay）
```

---

## 1. 页面与路由

### 1.1 页面身份

| 项 | 值 | 现状 |
|---|---|---|
| 文件 | `web/playbook.html` | 已存在（25 行） |
| 挂载 | `mount({ view, active: "packs.html" })` | ✅ 现状（左导航高亮「场景包」） |
| 布局 | `app`（62px 毛玻璃顶栏 + 216px 全局左导航 + 主区） | ✅ 现状 |
| 页面标题 | 页面内 `h1` 是唯一标题；`ctx.setTitle()` 仍调用但顶栏标题被 `harmony.css:.topbar:not(.chat-topbar) .topbar-titles{display:none}` 隐藏 | ✅ 一致（`body.keep-title` 不加） |
| 样式加载顺序 | `tokens.css → app.css → proto.css → harmony.css → playbook.css` | ✅ 现状 |
| 打开方式 | **必须 HTTP**：`python3 web/server.py 8010` → `/web/playbook.html`；`file://` 会因 ES module CORS 失败 | ✅ 现状（HTML 注释已写） |
| 入口链接 | **当前无任何页面链接到本页**（`APP_NAV` 无此项，`packs.js` 无链接） | ⚠️ 待建，见 §15 G-01 |

**入口收敛（建议，不在本任务写入）**：在 `web/app/views/packs.js` 每个包卡片上加「查看 Playbook →」按钮，跳 `playbook.html?pack=<pack_id>`；不新增 `APP_NAV` 一级入口（避免"技能包"和"场景包"两个一级项互相打架）。

### 1.2 query 参数契约

| 参数 | 类型 / 取值 | 默认 | 语义 | 非法值处理 |
|---|---|---|---|---|
| `pack` | `[a-z][a-z0-9_]{2,31}`（IR `pack_id` 同款正则） | 首个可用包 | 选中的技能包 | 忽略并 `replaceState` 清掉，`pb-toast.warn` 提示 `pb.err.badParam` |
| `flow` | `pack_id.flow_name`（IR `flow_id`：`^[a-z][a-z0-9_]*\.[a-z][a-z0-9_]*$`） | 该包唯一 flow | 选中的 Playbook | 同上 |
| `version` | `^\d+\.\d+\.\d+$`（IR `version`） | 该 flow 的 `status` 最新版（published > shadow > draft） | **查看**指定版本 | 回退默认版并 toast；**不静默切到别的 flow** |
| `mode` | `pipeline` \| `agent` \| `knowledge` | `pipeline` | 物化面切换（§3.4） | 回 `pipeline` |
| `tab` | `explain` \| `edit` \| `validate` \| `dataset` \| `tools` \| `version` | `explain` | 右检查器 tab | 回 `explain` |
| `node` | `^[a-z][a-z0-9_]*$`（IR `nodes[].id`） | 该面默认节点 | 选中节点 | 清空选择，检查器显示空态 |
| `run` | `run_[A-Za-z0-9]{6,}`（RunTrace id；也接受 `task_id`） | 无 | 进入运行视图（trace overlay 打开） | 关闭 overlay，`pb-toast.warn`：`pb.err.runNotFound` |
| `demo` | `0` \| `1` | 自动探测 | 强制演示 / 强制真实（§13） | 忽略 |

**深链接语义（关键）**：`pack+flow+version+mode+node` 必须能还原"某人在评审某个版本的某个节点"这一完整上下文。刷新后：
1. 先按 `pack`/`flow` 拉 IR（真实模式）或命中演示数据（演示模式）；
2. 再按 `version` 拉该版本 IR（**版本不同 → 图不同**，不能只换徽章）；
3. 再按 `mode` 选面（同一 IR 的三面语义一致，图结构可能不同，见 §3.4）；
4. 最后按 `node` 选中；节点在该版本/该面不存在 → 清空选中但**保留其它参数**（不要整页重置）。

### 1.3 URL 同步规则

| 交互 | 历史行为 | 写入的参数 |
|---|---|---|
| 首次加载归一化（补默认值、清非法值） | `history.replaceState` | 全部（保证可复制） |
| 切包 / 切 flow | `history.pushState`（**可后退**） | `pack`、`flow`；清 `version`、`node`、`run` |
| 切版本 | `replaceState`（避免每版一条历史） | `version`；若 `node` 不在新版本则清 `node` |
| 切模式 | `replaceState` | `mode`；`node` 改为该面默认节点 |
| 切 tab / 选节点 | **不写 URL**（高频，写会把历史刷满） | — |
| 进入运行视图 | `pushState` | `run` |
| 关闭运行视图 | `replaceState` | 删 `run` |

> 为什么不把 `tab`/`node` 写进 URL：作者在评审时会大量点节点，`pushState` 会让浏览器后退变成"退回上一个节点"，破坏"后退=回上一个包"的心智。需要分享"某节点"时用 §3.9 的锚点按钮显式生成带 `tab`+`node` 的链接。

### 1.4 刷新恢复（不做本地草稿持久化）

- **可以从 URL 恢复的**：包/flow/版本/模式/选中节点/运行。
- **不持久化的**：未应用的补丁、diff 预览、harness 作业。刷新后这些状态**必须消失**，并提示 `pb.state.reloadLost`（"未应用的修改没有保存"，仅在检测到刷新前有 pending 时……无法检测，因此改为：**刷新后永远不假装有 pending**）。
- **不写 localStorage**：除 shell 已有的 `panoptes.navCollapsed` / `panoptes.motion` / `panoptes.lang` 外，本页不新增存储键。理由：版本/补丁是多人共享的租户状态，本地草稿会造成"我以为改了"的错觉（宪法 V 诚实降级）。

---

## 2. 布局区域

### 2.1 区域表

| # | 区域 | DOM | 尺寸（≥1320px） | 滚动 | 备注 |
|---|---|---|---|---|---|
| A | 全局顶栏 | `header.topbar` | h = `--topbar-h` = 62px | — | shell.js；含 nav-toggle（§2.4） |
| B | 全局左导航 | `nav.side-nav` | w = `--side-nav-w` = 212px；收起后 `display:none` | 自身 | shell.js；本页不改 |
| C | **页面顶栏** | `div.pb-pagehead` | 高自适应 ≈ 56–64px（≤1320 折两行） | 不滚 | h1+sub + 包徽章 + **版本选择** + 成熟度 + Claim 上限 + 操作组 + demo 徽章 |
| D | 左包栏 | `aside.pb-rail` | w = 220px（≤1320 → 210px），h = shell 内 100% | `overflow:auto` | 6 个包 + 知识源块 |
| E | 中画布列 | `section.pb-center` | `minmax(0,1fr)` | 列不滚，内部各区各自处理 | flex 纵向 |
| E1 | 模式条 | `div.pb-modebar` | h ≈ 37px | 不滚 | 三段切换 + 一句说明（≤1320 隐藏说明） |
| E2 | 画布头 | `div.pb-canvas-head` | h ≈ 32px | 不滚 | 画布局部：节点/层数、缩放、回放指示、最近校验时间（**版本选择上移到 C，避免两处版本控件打架**） |
| E3 | 画布 | `div.pb-canvas` | flex:1（≥340px） | **`overflow:auto`**（现为 hidden） | SVG 舞台 + trace overlay |
| E4 | 图例 | `div.pb-legend` | h ≈ 26px | 不滚 | 6 类色点 + 知识源计数 |
| E5 | 输入坞 | `div.pb-dock` | 高自适应（composer 96–140px + 状态行 20px） | 不滚 | 固定在 shell 底部 |
| F | 右检查器 | `aside.pb-panel` | w = 360px（≤1320 → 340px） | `panel-body` 内滚 | 标题 + tabs + body |
| G | 数据集抽屉 | `aside.pb-drawer#pbDrawer` | w = 420px（`max-width:92vw`），右侧滑入 | 内部 | overlay，`Escape` 关闭 |
| H | trace 抽屉 | `aside.pb-trace-drawer#pbTrace` | w = 460px（`max-width:96vw`） | 内部 | overlay，三视图共用（§7） |
| I | toast 容器 | `div.pb-toast#pbToast` | `position:fixed; right:20px; bottom:20px` | — | 最多 3 条，6s 自动消失 |

### 2.2 `.pb-shell` 尺寸与高度

现状（**要改**）：

```css
.pb-shell{grid-template-columns:220px minmax(0,1fr) 360px;
  height:calc(100vh - var(--topbar-h,62px) - 140px);min-height:620px;}
```

`140px` 是手调常数（≈ app-shell 上内边距 20 + 页面头 ~54 + main gap 16 + main 下内边距 48）。它在 1440×1180 下刚好，但：
- 页面头按钮换行（宽度 < ~1180 时 5 个按钮 + h1 会挤）→ 头部变高 → 整页出现纵向滚动，底部输入坞被推到折叠线以下；
- 视口高 720 时 `100vh-202 = 518 < min-height:620` → shell 撑到 620，页面必然滚动 100px。

**目标写法**（保持零构建，纯 CSS）：

```css
.pb-shell{
  --pb-rail-w:220px; --pb-panel-w:360px;
  display:grid; grid-template-columns:var(--pb-rail-w) minmax(0,1fr) var(--pb-panel-w);
  height:calc(100vh - var(--topbar-h) - var(--pb-pagehead-h, 56px) - 24px);
  min-height:520px; overflow:hidden;
}
@media (max-width:1320px){.pb-shell{--pb-rail-w:210px;--pb-panel-w:340px;}}
```

约束：`.pb-pagehead` 必须在窄屏**不换行**（操作组用图标 + `title`，≤1100 只留图标）；高度由 `pb-pagehead-h` 变量固定，不用魔法数。

### 2.3 滚动归属（必须唯一）

| 容器 | `overflow` | 说明 |
|---|---|---|
| `body` | `auto`（≥1024 时页面不应滚） | 目标：≥1024 视口内页面零滚动，全部在区域内部滚 |
| `.pb-rail` | `auto` | 包多时自己滚 |
| `.pb-panel-body` | `auto` | 检查器内容最长的 tab 是「校验」与「数据集」 |
| `.pb-canvas` | `auto` | **改**：现为 `hidden`，60 节点会裁切 |
| `.pb-drawer` / `.pb-trace-drawer` | `auto`（内部 body） | overlay |

**禁止**嵌套双滚动：画布内不要再套一层 `.pb-canvas-inner{overflow:auto}`。

### 2.4 响应式断点（沿用项目既有断点，不新造）

| 视口 | 变化 | 来源 |
|---|---|---|
| ≥1321 | 230/1fr/360 三列；模式说明 1 行；图例全量 | — |
| ≤1320 | 左栏 210、右栏 340；`.pb-mode-note` `display:none`（省空间） | 现有 `playbook.css` |
| ≤1180 | **右检查器改为底部 tabs**：`.pb-panel{position:static;width:100%}`，tabs 横排在画布下方，body 限制 `max-height:38vh` | 新增（对齐 `proto.css` 的 1180 降级思路） |
| ≤1024 | 左包栏折叠为 `<select class="pb-packsel">`（画布上方一行），画布获得整行 | 新增 |
| ≤900 | 全局左导航与 `#btnNavToggle` 由 `proto.css` 隐藏（汉堡抽屉接管）；`.app-shell{padding:16px 16px 0}`；页面头操作组只剩图标 | 既有 |
| ≤700 | 顶栏再收拢（`.topbar .brand-lockup/.divider/.subtitle/#shellChips` 隐藏）；`.pb-shell` 变单列，画布 `min-height:360px`；输入坞 `textarea` 2 行、模型按钮只留芯片 | 既有 + 新增 |

**左导航收缩（§3.10 设计要求，已实现于 shell）**：`#btnNavToggle`（深色 `panel` 图标，`proto.css:.nav-toggle`）+ `body.nav-collapsed .side-nav{display:none}` + `localStorage["panoptes.navCollapsed"]`。本页**不重复实现**，只要保证 `.pb-shell` 用 `100vh - topbar` 而不是写死像素，收缩后画布宽度自适应即可。

### 2.5 视觉纪律（沿用 design.md §3.7 + 项目令牌）

- 页面壳/左栏/右检查器：`tokens.css` 变量（`--surface`、`--line`、`--ink-*`、`--sh-1`）。
- 画布舞台：浅色 archify 调色板（`--pb-bg #F6F7FA`、节点白、1.5px 连线、14px 圆角），**已定义在 `.pb-shell` 作用域内**，不外泄。
- 马卡龙语义色：`free=#E892B0`、`measurement=#4FAE96`、`semantics=#8B7BD8`、`knowledge/agent异步=#5B9BD5`、`claim/policy=#C9A23A`。**禁止**新增裸色值；要加色先进 `playbook.css` 的 `--pb-*` 段。
- 暗色画布版（prototype 早期）**不做**，避免"暗色孤岛"。

---

## 3. 组件清单

> 通用约定（适用于全部组件）：
> - **不用框架**：每个组件导出 `renderX(state) → html` 与 `wireX(root, state, actions)`；canvas/panel 重绘时**只重绘自己的容器**，不要整页 `innerHTML`（现状 `renderAll()` 会重绘整页并重绑全部 listener，是后续 bug 温床，见 §15 G-05）。
> - **事件**：统一 `root.addEventListener("click", handler)` 委托 + `data-pb-action="<verb>"`；键盘事件在 §11 统一处理。禁止在每次 render 后 `querySelectorAll(...).forEach(el=>el.onclick=...)`。
> - **数据来源**只允许三类：`IR`（Playbook IR）、`TRACE`（RunTrace）、`EVAL`（EvalResult）+ 纯 UI 本地状态（`UI`）。**任何组件不得自己拼业务结论**。
> - **加载/空/错**三态用统一壳：`pb-state`（§9）。

---

### C01 顶栏操作条 `pb-pagehead`

| 项 | 内容 |
|---|---|
| 用途 | 页面唯一顶栏：**包 / 版本 / 成熟度 / Claim 上限 / 操作**（五件事都在这条上，避免与画布头重复） |
| 数据来源 | `IR`（`display_name`、`provenance`、`claim_ceiling`、`version`）、`UI`（`dirty`、`permission`）、`EVAL`（最近一次评测是否有 GT） |
| 字段 | `flow.display_name.{zh,en}`、`flow.pack_id`、`flow.version`、`flow.provenance.{source,confidence,gt_ref}`、`flow.claim_ceiling`、`session.capabilities.playbook_publish` |
| DOM | `div.pb-pagehead`<br>`├─ div.pb-ph-titles > h1 + div.sub`<br>`└─ div.pb-ph-controls`<br>&nbsp;&nbsp;&nbsp;`├─ button.pb-packchip[data-pb-action=open-packs]`（当前包，点击回左栏/`packs.html`）<br>&nbsp;&nbsp;&nbsp;`├─ span.pb-versal`（内嵌 C03 的 `select#pbVersel` + `span#pbVersionNote`）<br>&nbsp;&nbsp;&nbsp;`├─ span.pb-badge.maturity`（草稿/影子/已发布/自动/无GT）<br>&nbsp;&nbsp;&nbsp;`├─ span.pb-badge.ceiling`（Claim 上限）<br>&nbsp;&nbsp;&nbsp;`├─ div.pb-ph-actions > button.pb-act[data-pb-action=validate/dryrun/eval/publish/rollback]`<br>&nbsp;&nbsp;&nbsp;`└─ span.pb-badge.demo`（§13） |
| 状态 | `idle` / `validating` / `job-running` / `dirty` / `forbidden` |
| 事件 | `validate`（→ §5 R6）、`dryrun`（R7）、`eval`（R8，打开抽屉）、`publish`（R9，弹确认） |
| API | `POST /api/playbooks/{flow_id}/validate`、`.../dry-run`、`.../versions/{version}/publish`、`POST /api/playbooks/{flow_id}/evals` |
| 空/加载/错误/降级 | 无 IR → 按钮全部 `disabled` 且 `title=t("pb.state.empty")`；`permission!="author"` → 编辑/发布按钮 `disabled` + `title=t("pb.state.forbidden")`（**不是隐藏**，要让人看见"为什么不能点"）；请求失败 → 按钮回 `idle` + `pb-toast.bad` |
| i18n | `pb.verify` `pb.trial` `pb.dataset` `pb.publish` `pb.maturity.*` `pb.state.demoBadge` |
| 门禁文案 | 发布按钮在 lint 有 error 时 `disabled`，`title` 显示 `t("pb.publish.blocked",{n})`：`还有 {n} 个错误未修复` |

**成熟度徽章**（来自 `playbook_versions.status` + 评测状态，**待建字段**）：

| 徽章 | 条件 | 颜色 |
|---|---|---|
| `草稿 draft` | 未发布 | `--warn-bg` |
| `影子 shadow` | `status=shadow`（并行只记差异，FR-036） | `--info-bg`/brand |
| `已发布 assisted` | `status=published` 且 `maturity=assisted` | `--ok-bg` |
| `自动 auto` | `status=published` 且 `maturity=auto`（需 GT 基线） | `--ok-bg` + 实心 |
| `未标注无 GT` | `provenance.gt_ref==""` | `--warn-bg`，**任何情况下不得显示为"已发布-自动"** |

---

### C02 技能包列表 `pb-packlist`

| 项 | 内容 |
|---|---|
| 用途 | 6 个内置包 + 租户装的包的总入口；显示状态点、GT 有无、最近评测 |
| 数据来源 | `GET /api/packs`（029，**已实现**）+ `GET /api/playbooks`（**待建**，给 `playbook_ref` / 版本 / 成熟度） |
| 字段 | `pack.id`、`pack.version`、`pack.name_zh/name_en`、`pack.enabled_types`、`playbook.playbook_ref`、`playbook.current_version`、`playbook.maturity`、`eval.gt_ref`、`eval.last_eval_at` |
| DOM | `aside.pb-rail > div.rail-h + div.pb-pack[data-pack="<pack_id>"][aria-current] > span.ico + span.nm + span.mt + span.st` |
| 状态 | 选中（`.on` + `aria-current="page"`）、无 GT（`.st .dot.o`）、有 GT（`.st .dot.g`）、不可用（`.pb-pack.dis` + `aria-disabled`） |
| 事件 | `select-pack`（→ §5 R2，`pushState`） |
| API | `GET /api/packs`、`GET /api/playbooks` |
| 空/加载/错误/降级 | 骨架 3 行（`.pb-skel`）；空 → `pb-empty` + `pb.pack.empty`；错误 → 就地区块 `.pb-inline-error` + 重试按钮（**不要**把错误塞进 toast 后留空白）；`/api/playbooks` 404 → 包仍可列（来自 `/api/packs`），但每个包右侧显示 `pb.pack.noPlaybook`（"未声明 Playbook"），**不允许**假装有流程 |
| i18n | `pb.packs` `pb.pack.state.*` `pb.pack.gt.has/none` `pb.pack.noPlaybook` `pb.pack.empty` |
| 现状 | `PACKS` 常量写死 6 条、`state` 文案写死（`"已发布 · GT 5 段"` 之类），**且中文硬编码未经 `t()`** → 切英文仍显示中文（§15 G-04） |

**知识源块（左栏下半，`pb-sourceblock`）**：`文档 24 / 视频 254 / 片段 12.4k` —— 这三个数**当前是设计稿数字**，无接口。目标态：接 031（知识库）前**整块隐藏**，或显示 `pb.knowledge.pending`（"知识库未接入"）。**规则：不能显示假数字**（§13）。

---

### C03 版本切换器 `pb-verswitch`

| 项 | 内容 |
|---|---|
| 用途 | 在画布头切换**查看**的版本；显示当前版本状态；声明"切换只影响查看" |
| 数据来源 | `IR`（`version`）、`GET /api/playbooks/{flow_id}/versions`（**待建**：`[{version, semantic_hash, status, maturity, created_at, created_by, changelog_zh/en, review}]`） |
| 字段 | `version`、`status`、`maturity`、`semantic_hash`（短 8 位）、`created_at` |
| DOM | 内嵌在 C01 的 `span.pb-versal` 里：`select.pb-versel#pbVersel` + `span.pb-vnote#pbVersionNote`（`当前 v1.2.0 · 草稿 · a1b2c3d4`） |
| 状态 | `switching`（请求中 `aria-busy`）、`pinned`（有 `run` 在跑时显示 pin 徽章） |
| 事件 | `change`（→ §5 R3）；**不打断**正在跑的作业（§6.7） |
| API | `GET /api/playbooks/{flow_id}?version=`、`GET .../versions` |
| 空/加载/错误/降级 | 只有 1 个版本 → 仍渲染 select 但 `disabled`（让人知道"这版还没历史"）；拉取失败 → 保留当前版本、`select` 只含当前项、`pb-vnote` 显示 `pb.err.versions`；版本 IR 解析失败 → `.pb-canvas` 显示 `pb-state.error` 不渲染半张图 |
| i18n | `pb.ver.viewing` `pb.ver.switchHint` `pb.ver.pin` `pb.ver.status.*` |
| **语义硬规则** | 切版本**只改查看**：①不改变 `run` 的 pin（FR-035/§4）；②不清空 harness 作业；③若 `node` 在新版不存在 → 清 `node` 但保留 `version`；④不允许"看起来切了但图没变"（现状 `report` 徽章靠 `state.version==="1.2"` 硬编码，是假切换，§15 G-03） |

---

### C04 模式切换 `pb-modes`

| 项 | 内容 |
|---|---|
| 用途 | 同一页切换三种物化面：`pipeline`（确定性）/ `agent`（动态）/ `knowledge`（知识库+工具） |
| 数据来源 | `IR`（`nodes[].operator/layer` 决定哪种面可用）、`UI` |
| 字段 | 每面：`label`、`note`、`available`、`reason`（不可用时） |
| DOM | `div.pb-modebar > div.pb-modes > button.pb-mode[data-mode][aria-selected] + span.pb-mode-note#pbModeNote` |
| 状态 | `.on`；不可用态 `.pb-mode:disabled` + `title` 给原因（`pb.mode.unavailable.agent`：`本 Playbook 未声明 agent_policy_ref`） |
| 事件 | `select-mode`（`replaceState`，重置选中节点） |
| API | 同 C03（同一 IR 三面共用一份数据；`mode` 不进 API，只进渲染） |
| 空/加载/错误/降级 | IR 未声明该面 → 按钮禁用而非隐藏；三面共用 `SOP 五问` 字段（design §3.6） |
| i18n | `pb.mode.pipeline/agent/knowledge`（现有 3 键）、`pb.pipelineNote/agentNote/knowledgeNote`（现有）、`pb.mode.unavailable.*` |
| 现状 | 三面各有 8 个**手写演示节点**（`MODES` 常量，含固定 `edges` 数组），与真实 IR 无关；真实 IR 是 6 节点线性链且**无 edges 字段**（§8.1） |

**三面的语义差异（UI 必须体现，不能只换标题）**

| 面 | 图结构 | 关键可视元素 | Claim 上限 |
|---|---|---|---|
| `pipeline` | 分层 DAG（拓扑层横向） | `layer` 色点、`deterministic`、测量节点沉底、`claim.emit` 带上限 | `flow.claim_ceiling` |
| `agent` | 计划骨架 + 虚线回边（replan） | `plan` 节点、工具白名单、`≤N 次` 调用上限、`deviation` 虚线 | **默认 `suspected`**（FR-011） |
| `knowledge` | 来源 → 切分/向量 → 索引/检索 → 草稿 | `候选/未验证` 徽章、`人审` 节点、索引版本与 stale 标 | 草稿不得有上限 |

---

### C05 DAG 画布 `pb-canvas`

| 项 | 内容 |
|---|---|
| 用途 | 把 IR 渲染成分层图；点选节点；叠加 trace 状态 |
| 数据来源 | `IR`（`nodes[]` + `needs[]` 派生的边、拓扑层）+ `TRACE`（节点状态/成本/覆盖/降级） |
| 字段 | `node.id/type/operator/layer/checkpoint/when`、派生 `depth`、`TRACE.results[].{status,error,cost_usd,frames}` |
| DOM | `div.pb-canvas#pbCanvas[role="group"][aria-label=t("pb.canvas.aria")] > svg.pb-svg[viewBox="0 0 W H"] > (g.pb-layerhead + g.pb-edge + g.pb-gnode[role="button"][tabindex][aria-pressed])` |
| 状态 | `empty` / `loading`（骨架） / `ready` / `error` / `degraded`（部分节点 unavailable） / `stale`（版本与索引不一致） |
| 事件 | `select-node`（点击/Enter）、`keydown`（方向键，§11）、`open-run`（双击节点打开该节点 trace 详情） |
| API | `GET /api/playbooks/{flow_id}?version=`；trace 来自 `GET /api/playbooks/{flow_id}/runs/{run_id}` |
| 空/加载/错误/降级 | 空：`pb-empty` + `pb.canvas.empty`（"这个包还没声明 Playbook"）；错误：`.pb-canvas-error` 覆盖层 + 重试；降级：节点保留但加 `.is-unavailable` 斜纹 + 右上角 `!`，**不得从图里删掉**（FR-018 `unavailable` 必须可见） |
| i18n | `pb.canvas.aria` `pb.canvas.empty` `pb.canvas.zoom` `pb.canvas.layer` |
| 尺寸/预算 | `NW=126,NH=64`（沿用）+ 层距 146；≤60 节点见 §12 |
| 现状 | 硬编码 4 列（`col*146`，`viewBox 600×540`）→ **6 层真实 IR 会画出画布**（§15 G-02） |

**渲染规则（必须与后端语义一致）**

1. **边从 `needs` 派生**：对每个 `node.needs[]` 里每个 `dep` 画 `dep → node`；IR **没有 `edges` 字段**（`packflow.schema.json` 已确认）。
2. **层号** = 拓扑深度（无依赖 = 0），同层按 `id` 字典序稳定排序（保证同 IR 两次渲染位置一致，SC-008 的 UI 侧等价）。
3. **层数 ≥4 自动竖排**（复用 023 `flow.js:128-130` 的策略）：横排 6 层必然超宽；竖排后 `viewBox` 高度增长，画布内部滚动。
4. **`when` 非空**的边画虚线 + 标签（`pb.when`：`有列车`）——与 §3.6 的"条件分支"一致。
5. **`order:"soft"`** 的依赖画浅色细虚线（可换序，FR-005）。
6. **不画隐式边**：`inputs` 绑定（`$node.port`）在数据上等价于 `needs`，但若出现"绑定了某节点却没写在 `needs` 里"，UI 只在该节点上加 warning 角标（与 `validate.py:binding_node_missing` 对齐），**不擅自补边**。

---

### C06 节点卡 `pb-node`

| 项 | 内容 |
|---|---|
| 用途 | 图上的最小信息单元：做什么、属于哪层、有没有 checkpoint、跑得怎样 |
| 数据来源 | `IR` + `TRACE` |
| 字段（IR） | `id`、`type`（显示为等宽小字）、`layer`、`operator`、`checkpoint`、`model.tier`、`order`、`params`（关键项） |
| 字段（TRACE） | `status ∈ {ok,degraded,failed,skipped}`、`cost_usd`、`frames`、`error`（短码） |
| DOM（SVG） | `g.pb-gnode[data-node-id][role="button"][tabindex="0"][aria-pressed][aria-label="<title> · <type> · <status>"]`<br>`> rect.fnode.<tone>[.sel][.checkpoint][.is-<status>]`<br>`> circle.pb-dot.<tone>`<br>`> text.fnode-label`（标题，≤14 字截断，`<title>` 补全量）<br>`> text.fnode-sub`（`type`，≤20 字）<br>`> text.fbadge`（badge 行）<br>`> g.pb-node-badges`（右上角小圆点组：checkpoint / 上限 / 状态） |
| badge 优先级 | ①运行态（`failed` 红 `!` / `degraded` 橙 `~` / `skipped` 灰 `–` / `ok` 绿 `✓`）②`checkpoint`（"人工确认"）③`claim_ceiling`（仅 `claim.emit`）④`model.tier`（`fast`/`strong`）⑤`cost_tier`（`zero`/`compute`/`token`） |
| 状态 | 默认 / hover / `.sel`（2px brand 描边 + 4px 光晕）/ `.checkpoint`（虚线描边 6 4）/ `.is-unavailable`（斜纹 + `?`） |
| 事件 | `click` / `Enter` → `select-node`；`dblclick` → `open-run`（有 `run` 时才可用） |
| 空/降级 | `type` 不在节点注册表 → 卡片仍画，右上角 `?` + 检查器解释 `pb.node.unknownType`（"节点类型未注册，执行时会返回 unavailable"）；`params` 缺失不画 badge，**不显示 0** |
| i18n | `pb.node.checkpoint` `pb.node.claimCeiling` `pb.node.unknownType` `pb.node.status.*` |
| 现状 | badge 是 `n.badge` 字符串写死（`"measurement · 1.0s"`），且 `report` 节点 badge 被版本号硬改（§15 G-03）；状态类（`is-ok` 等）**完全没有** |

**为什么卡片放 3 行而不是 6 行**：design §3.1 要求每张卡三行（`rationale` / `acceptance` / `on_failure`）。这 3 个字段是**长文本**（真实 IR 里 `rationale.zh` 一句 20–40 字），塞进 126×64 的卡片必然溢出。**规格决定**：卡片只放"标题 / type / badge"；三问放**检查器解释 tab + hover 浮层**。图的可读性优先于"字段全在图上"（design §3.7 同结论：细节放右栏检查器，不无限加边）。

**hover 浮层 `pb-node-tip`**（可选，指 N 秒后出现，`aria-hidden="true"` 防读屏噪音）：`rationale` 一句 + `acceptance` 一句 + `on_failure.action → report_to`。

---

### C07 边与图例 `pb-edge` / `pb-legend`

| 项 | 内容 |
|---|---|
| 用途 | 表达依赖方向/条件/可换序；图例解释颜色与线型的**语义**（不是装饰） |
| 数据来源 | `IR`（`needs`、`when`、`order`、`layer`） |
| 字段 | `from`、`to`、`when`、`order`、`layer(from)` |
| DOM | `g.pb-edge > path.fedge[.pb-dashed][.pb-soft] + text.pb-edge-label`；`div.pb-legend > span.lg.<tone> ×6 + span.sp + span.pb-source` |
| 线型规则 | 实线实=硬依赖（`order:hard`）；细虚线=可换序（`soft`）；蓝虚线=条件分支或异步/replan（`when` 或 `agent` 面回边） |
| 图例内容 | `free` / `measurement` / `semantics` / `knowledge+agent`（异步）/ `claim` / `policy·unreviewed`；外加一句 `pb.legend.hint`："测量在语义之前；confirmed 只能来自测量路径" |
| 状态 | 选中节点时，其相邻边加 `.hi`（提高不透明度），其余边 `.dim`（0.35）——**不要**把所有边都变淡到看不见 |
| 事件 | 点边 → 选中下游节点（边不是独立可选对象，避免"选中边"这种多余状态） |
| 空/降级 | 无 `needs` 的单节点 IR → 不画边，图例仍显示（图例是语义说明，不是数据） |
| i18n | `pb.legend.*` `pb.legend.hint` |
| 现状 | 图例 6 项已实现（`free/measurement/semantics/claim/report/policy`），**缺 `knowledge/agent`**；右侧 `知识源：24 文档 · 254 视频 · 12.4k 片段` 是假数字（§15 G-04） |

---

### C08 检查器 `pb-inspector` + tabs `pb-tabs`

| 项 | 内容 |
|---|---|
| 用途 | 右栏容器：6 个 tab 共享一个 body，键盘左右切换 |
| 数据来源 | `UI`（`tab`）+ 各 tab 自己的数据 |
| DOM | `aside.pb-panel > div.pb-panel-h（图标+标题+pb-proto 芯片）+ div.pb-tabs[role="tablist"] > button.pb-tab[role="tab"][aria-selected][aria-controls] + div.pb-panel-body#pbPanelBody[role="tabpanel"]` |
| tab 顺序 | 解释 → 修改 → 校验 → 数据集 → 工具 → 版本（与现有实现一致，顺序有语义：先看再改再校验再评测） |
| 状态 | 当前 tab `.on`；某 tab 有 pending（`修改` 有 diff / `校验` 有 error / `数据集` 在跑）→ tab 上挂小圆点 `.pb-tab-dot.bad/.warn/.run` |
| 事件 | `click` / `ArrowLeft/Right`（§11）→ `select-tab`（**不写 URL**） |
| 空/加载/错误 | body 统一壳；`pb-proto` 芯片在真实模式必须改为 `pb.source.real`（"平台数据"），演示模式为 `pb.proto`（现有文案） |
| i18n | `pb.inspector` `pb.tab.*`（6 键，现有） |
| 现状 | tabs 6 个已实现；`pb-proto` 写死 `"设计原型 · 示例数据 · 未接执行器"`，**无真实模式分支** |

---

### C09 解释面板 `pb-explain`

| 项 | 内容 |
|---|---|
| 用途 | SOP 五问的单节点答案 + 证据契约 + 输入输出 + 监控 |
| 数据来源 | `IR`（节点 + flow 级证据契约）+ `TRACE`（该节点最近一次运行摘要，只读） |
| 字段 | `node.title(display_name from registry 或 id)`、`type`、`layer`、`operator`、`rationale.{zh,en}`、`acceptance.{zh,en}`、`on_failure.{action,fallback,report_to,max_retries}`、`when`、`checkpoint`、`model.{tier,deterministic,max_calls,max_frames,tool_allowlist}`、`inputs{port:binding}`、`needs`、`monitoring[]`；flow 级：`evidence_contract.*`、`budgets.*`、`claim_ceiling`、`applicable_scenes.*`、`provenance.*` |
| DOM | `div.pb-explain > div.pb-nodehead(.t+.ty) + div.pb-row2(徽章) + div.pb-kv×5 + div.pb-kv.evidence + div.pb-explain-note` |
| 状态 | 有选中 / 无选中（`pb-empty`："先选一个节点"） |
| 事件 | `jump-scene`（点场景 → 高亮画布上"适用/不适用"说明，暂做滚动到画布顶部即可） |
| API | 无（纯 IR）；若带 `run` → `GET .../runs/{run_id}` 取该节点结果 |
| 空/加载/错误/降级 | `node_id` 不在 IR → `pb-empty` + `pb.node.notInVersion`；`rationale` 为空（lint 会报 `rationale_missing`）→ 显示 `pb.node.missingRationale`（红字"缺：为什么先做这一步"），**不要显示空白** |
| i18n | `pb.why` `pb.done` `pb.fail`（现有）+ `pb.node.needs` `pb.node.order.hard/soft` `pb.node.model` `pb.node.evidence` `pb.node.budget` `pb.node.scene` `pb.node.provenance` `pb.node.missingRationale` `pb.node.notInVersion` |

**字段 → 文案映射（`on_failure` 的中文说法，不要直接印英文枚举）**

| 字段值 | 中文 | English |
|---|---|---|
| `action=retry` | 重试（最多 {max_retries} 次） | Retry (up to {max_retries}) |
| `action=degrade` | 降级并在报告中标注 | Degrade and annotate the report |
| `action=stop` | 停止并如实报告 | Stop and report honestly |
| `action=ask_user` | 需要人确认 | Ask the operator |
| `action=replan` | 有界重规划 | Bounded replan |
| `action` 缺 | **缺失败处置**（红） | Missing failure policy |

---

### C10 修改面板 `pb-edit`

| 项 | 内容 |
|---|---|
| 用途 | 一句话改流程的**对话记录** + 补丁状态；真正的 diff 由 C11 渲染 |
| 数据来源 | `UI`（指令历史、作业状态）+ `PATCH`（`ops[]`、`summary`、`diff[]`） |
| 字段 | `instruction`、`job.{id,status,steps[]}`、`ops[]`、`summary`、`diff[]`、`error` |
| DOM | `div.pb-chat > div.user + div.bot + div.pb-progress? + div.pb-diff?（C11） + div.pb-ops(button.pb-preview + button.pb-apply)` |
| 状态 | `idle` / `running`（显示步骤：读取 IR → 生成补丁 → 校验 → dry-run → diff）/ `patch`（有 ops 待应用）/ `applying` / `error` |
| 事件 | `preview-diff`（打开 C11 全屏对比）、`apply`（§5 R10）、`discard`（清空 ops，需确认） |
| API | `POST .../harness/instructions` → `{job_id}`；轮询 `GET .../harness/jobs/{job_id}` 取 `{patch, issues, dry_run, diff}`；`POST .../harness/jobs/{job_id}/apply`（`If-Match`）才落版本（参考 023 `/api/recipes/{id}/graph/*`） |
| 空/加载/错误/降级 | 空：显示引导 + 3 条示例指令（`pb.edit.examples`）；`running`：非阻塞（可切版本/点节点，§6.7）；失败：保留用户原话 + 红色 `pb.edit.failed` + 重试按钮（重试= 同 `instruction` 再提交，**不复制成两条用户消息**） |
| i18n | `pb.edit.title` `pb.edit.ph` `pb.edit.send` `pb.edit.generating` `pb.edit.patches{n}` `pb.edit.apply` `pb.edit.discard` `pb.edit.failed` `pb.edit.examples` `pb.edit.conflict` `pb.edit.noop` |
| 高风险门 | `ops` 命中 `params` 里的阈值/区域/模型档位（FR-033）→ 应用前弹确认卡：`pb.diff.risk` + 前值/后值 + 需要 `session.user.username` 记录 |

**harness 的错误码（参考 023 `graph/ask`，030 扩展）**

| HTTP | code | UI 处理 |
|---|---|---|
| 422 | `invalid_input`（`text` 空） | 前端先拦（空指令不发送） |
| 422 | `model_not_configured` | `pb.edit.noModel`：`未配置模型，无法用自然语言改流程`+ 链接 `models.html` |
| 422 | `invalid_patch` | `pb.edit.badPatch` + `detail_zh/detail_en` 原文 |
| 403 | `forbidden` | `pb.state.forbidden` |
| 404 | `not_found`（flow 不存在） | `pb.state.notFound` + 回包列表 |
| 模型产出空 ops | 200 但 `ops=[]` | `pb.edit.noop`（"没有解析出可应用的修改"），**不写"已修改"** |

---

### C11 diff 视图 `pb-diff`

| 项 | 内容 |
|---|---|
| 用途 | 把 `ops`/`diff` 渲染成语义变更清单；应用前必须能看懂"改了什么" |
| 数据来源 | `PATCH`（`diff[{kind, step_id, text}]`，023 结构）+ `IR`（取前值） |
| 字段 | `kind ∈ {rename,set,add,remove,reorder}`、`step_id`、`text`、以及前端补的 `before/after` |
| DOM | `div.pb-diff > div.pb-diff-hd（"待应用的修改 · {n} 条"）+ div.pb-diff-row.<kind> > span.k（`rename`/`set`/…）+ code.step_id + div.txt`；两列对比用 `.pb-diff-split`（左 before 右 after） |
| 状态 | `preview`（面板内嵌，最多 6 行 + "展开全部"）/ `full`（overlay 全宽对比）/ `applied`（只读回放） |
| 事件 | `expand`、`toggle-node`（点击 `step_id` → 画布选中该节点） |
| 空/降级 | 无 diff → `pb-empty`（"没有变更"）；`kind` 未知 → 整块标红 `pb.diff.unknownOp` 并**禁用应用**（后端"绝不半应用"，前端也必须整批拒绝） |
| i18n | `pb.diff.title` `pb.diff.kind.*` `pb.diff.before` `pb.diff.after` `pb.diff.expand` `pb.diff.unknownOp` `pb.diff.risk` `pb.diff.riskConfirm` |
| 现状 | `.pb-diff` 是**写死的两行绿色文本**（`+ checkpoint: true` / `+ label: …`），不是真 diff（§15 G-06） |

---

### C12 校验面板 `pb-validate`

| 项 | 内容 |
|---|---|
| 用途 | 展示 `validate.py` + `lint.py` 的**真实结构化问题**；点条目跳到节点 |
| 数据来源 | `POST /api/playbooks/{flow_id}/validate` → `{issues: Issue[], summary:{errors,warnings,nodes}}` |
| 字段（真实） | `Issue{code, severity:error\|warning, zh, en, node_id, port, fix_hint}` |
| DOM | `div.pb-checks > div.pb-check×3（错误/警告/节点）` + `div.pb-issue[data-node-id][data-severity] > span.ico + span(body: <b>zh/en</b>+ 细节) + code（fix_hint 可选） + button.pb-link（"定位"）` |
| 状态 | 未校验（`pb.validate.run` 按钮）/ `validating` / `clean`（0 error，允许发布）/ `blocked`（有 error） / `error`（请求失败） |
| 事件 | `run-validate`、`locate`（选中 `node_id` + 画布滚动到该节点）、`copy-fix`（复制 `fix_hint`） |
| API | `POST .../validate` |
| 空/加载/错误/降级 | 未校验 → 引导按钮 + 一句"发布前必须校验"；零问题 → 绿色 `pb.validate.ok`（"0 error / 0 warning"）**并显示校验时间戳与 ir_hash 前 8 位**（否则"什么时候校验的"无从判断）；请求失败 → `pb.validate.error` + 重试，**不得沿用上次结果** |
| i18n | `pb.validate.title` `pb.validate.errors` `pb.validate.warnings` `pb.validate.nodes` `pb.validate.run` `pb.validate.ok` `pb.validate.blocked` `pb.validate.error` `pb.validate.locate` `pb.validate.stale` |
| 现状 | 写死 `0 错误 / 2 警告 / 7 节点` + 两条手写提示（其中一条"场景 negatives 未声明"恰好对应真实 lint `scene_negatives_missing`，但数字与 rail_intrusion 真实 IR（6 节点、negatives **已声明**）不符 → 演示数据会误导评审（§15 G-07） |

**错误码 → 中文短语（前端只做分组与排序，不重写文案）**：`Issue.zh/en` 由后端给，前端直接用 `LANG` 选一侧；**禁止**前端自己拼"节点 X 缺少 Y"（否则文案与后端漂移，且 FR-038 双语责任被前端拿走）。

---

### C13 数据集面板/抽屉 `pb-dataset`

| 项 | 内容 |
|---|---|
| 用途 | 正/硬负/边界样本批量跑；指标；逐样本下钻；版本对比；**无 GT 必须显式** |
| 数据来源 | `EVAL`（EvalResult）+ `GET /api/playbooks/{flow_id}/evals/{eval_id}`（**待建**） |
| 字段 | `samples[{sample_id, name, group ∈ pos\|hard_neg\|edge, gt_ref, label, duration_s}]`、`items[{sample_id, result ∈ confirmed\|suspected\|rejected\|unreviewed, verified:boolean, metrics{}, cost_usd, wall_s, run_id}]`、`summary{precision, recall, false_pos, coverage, cost_usd, wall_s}`、`compare{baseline_version, delta{}}` |
| DOM（面板） | `div.pb-hint + div.pb-table > div.pb-tr.pb-th + div.pb-tr[data-sample]`；列：样本 / 类型 / 结果 / 准确率 |
| DOM（抽屉） | `aside.pb-drawer#pbDrawer > div.pb-drawer-hd（标题+关闭）+ div.pb-drawer-body（表格 + 指标行 + 版本对比 + 运行按钮）` |
| 状态 | `empty`（无样本）/ `ready` / `running`（进度条 `n/m` + 耗时）/ `done` / `failed` / `unverified`（有样本但无 GT） |
| 事件 | `run-all`（§5 R8）、`open-sample`（打开该样本 trace）、`compare-version`（选基线版本）、`export`（CSV 导出，可选） |
| API | `POST .../evals`（body：`{dataset_id, version, sample_ids?}`）→ `{eval_id}`；`GET .../evals/{eval_id}`；`GET .../evals?version=` |
| 空/加载/错误/降级 | **无 GT（`gt_ref==""` 或 `items[].verified=false`）→ 单元格显示 `pb.dataset.unverified`（"未验证"）灰芯片，禁止显示"通过/✓/100%"**；表头"准确率"列在无 GT 时整列显示 `—`；数据集为空 → `pb.dataset.empty` + 指向 `submit.html`/数据集导入；请求失败 → 保留旧数据并打 `.is-stale` 角标（"数据来自 {time}，本次刷新失败"） |
| i18n | `pb.dataset.title` `pb.dataset.groups.*` `pb.dataset.col.*` `pb.dataset.unverified` `pb.dataset.unlabeled` `pb.dataset.empty` `pb.dataset.stale` `pb.dataset.compare` `pb.dataset.runAll`（现有 `pb.runAll`） |
| 现状 | `SAMPLES` 6 行写死，含 `confirmed/93%/100%` 等**像结论的数字**；表头写"准确率"且给了 `100%` —— 在没有 GT 的场景下这是**必须删掉的展示**（§15 G-08，宪法 V/SC-004） |

---

### C14 工具面板 `pb-tools`

| 项 | 内容 |
|---|---|
| 用途 | 按问题/场景/能力匹配工具；显示工具的能力层、成本、健康；**未注册不给"假节点"** |
| 数据来源 | `GET /api/capabilities/catalog`（029，**已实现**）+ `IR`（`model.tool_allowlist`） |
| 字段（catalog 真实字段） | `capability_id`、`display_name`、`kind`、`modalities`、`tasks`、`deployment`、`cost`、`latency`、`quality{status,benchmark,metric,value,sample_size}`、`constraints`、`fallback`、`license`、`version`、`health`、`applicable`、`unknown_reason ∈ {no_weights,no_baseline,gateway_unavailable,not_evaluated}`、`unavailable_reason{zh,en}`、`alternatives[]` |
| DOM | `div.pb-tool[data-capability] > div.top(.nm+.sc) + div.ly(layer) + div.rs(reason) + button（加入流程/已在白名单）` |
| 匹配分 | **后端暂无匹配接口** → 前端不做本地打分（会把"看起来 94%"变成假精度）。v1 **不建** `tool-match` 接口（没有标注集，分数是假精度），匹配另立 031；当前**整块只展示注册表清单 + 健康 + 缺口原因，不显示百分比** |
| 状态 | `ready` / `unavailable`（`.dis` + 原因）/ `not-applicable`（部署形态不适用 + `alternatives`）/ `unknown-quality`（显示 `unknown_reason` 对应文案，不显示数字） |
| 事件 | `add-to-allowlist`（写入 `model.tool_allowlist`，走 C10 的 patch 流，不直接改 IR）、`open-doc` |
| 空/加载/错误/降级 | 目录 404/失败 → `pb.tools.error`；空 → `pb.tools.empty`；`health=unavailable` → 灰显 + `title=unavailable_reason` |
| i18n | `pb.tools.title` `pb.toolHint`（现有）`pb.tools.add` `pb.tools.inList` `pb.tools.match` `pb.tools.unknown.*`（4 个原因码）`pb.tools.empty` `pb.tools.error` |
| 现状 | `TOOLS` 4 条写死，含 `score 0.94/0.88/0.81/0.76` 与中文 `reason`；"加入流程"按钮**无行为**（§15 G-09） |

---

### C15 版本面板 `pb-version`

| 项 | 内容 |
|---|---|
| 用途 | 版本列表 + 状态 + 变更 + 审批 + 切换入口；同时显示 harness 作业卡片 |
| 数据来源 | `GET .../versions`（**待建**）、`UI`（harness 作业） |
| 字段 | `version`、`label`（v1.2）、`status`、`maturity`、`changelog_zh/en`、`review{by,at,verdict}`、`audit{by,at}`、`semantic_hash` |
| DOM | `div.pb-hint（切换只影响查看） + div.pb-vlist > button.pb-vitem[data-ver][aria-current] > span.top(b + span.pb-vst) + span.note + span.chg`；`div.pb-agentcard`（作业状态，见 C17 的数据） |
| 状态 | 当前 `.on`；`draft` / `shadow` / `published` 三种 `pb-vst` 色；`rollback-available`（published 有多版） |
| 事件 | `select-version`（同 C03 语义）、`publish`、`rollback`（二次确认：`pb.ver.rollbackConfirm`）、`open-audit` |
| API | `GET .../versions`、`POST .../versions/{version}/publish`、`POST .../versions/{version}/rollback` |
| 空/加载/错误/降级 | 单版本 → 显示 1 条 + "还没有历史版本"；失败 → `pb.err.versions`；无权限 → 发布/回滚按钮 `disabled` + `title` |
| i18n | `pb.ver.title` `pb.ver.status.*` `pb.ver.rollback` `pb.ver.rollbackConfirm` `pb.ver.changelog` `pb.ver.review` `pb.ver.audit` `pb.ver.current` `pb.ver.pinHint`（现有 `pb.ver.switchHint` 复用） |
| **必须写清的一句** | `切换版本只影响查看；提交任务时固定当时版本（pin），运行中的任务不换版。`（design §3.9 原文，进 `pb.ver.pinHint`） |

---

### C16 trace overlay `pb-trace`

| 项 | 内容 |
|---|---|
| 用途 | 三视图共享的**同一份 trace**：作者看流程，值班看状态/成本/覆盖，审计看 plan vs actual 与 Claim 证据 |
| 数据来源 | `TRACE`（`RunTrace.as_dict()` **真实结构**：`flow_id/version/ir_hash/claim_ceiling/status/results[]/claims[]/coverage{}/degradations[]`） |
| 字段 | `results[].{node_id,status,error,cost_usd,frames,output_keys}`、`claims[].{id,kind,level,node_id,evidence_refs[],text_zh/text_en}`、`coverage{watched_ranges,unwatched_ranges,fine_ratio,index_only,scope,source}`、`degradations[]` |
| DOM | `div.pb-trace > div.pb-trace-hd（flow · version · ir_hash · status + 三视图切换 tablist）+ div.pb-trace-node[data-node-id]×N + div.pb-trace-coverage + div.pb-trace-claims` |
| 三视图 | `author`（默认：按图顺序列节点）/ `duty`（按时间线列 + 成本/耗时汇总）/ `audit`（plan vs actual + deviation + 未看区间 + 版本 pin） |
| 状态 | `loading` / `running`（轮询刷新，`aria-live="polite"` 只播报状态变化，不播报每次成本刷新）/ `done` / `degraded` / `failed` / `not_found` |
| 事件 | `open`、`close`、`view-switch`、`jump-node`（→ 画布选中）、`jump-claim`（→ 证据锚点，§7.2） |
| API | `GET /api/playbooks/{flow_id}/runs/{run_id}`（**待建**）；事件流 `GET .../runs/{run_id}/events`（**只有显式 `Accept: text/event-stream` 才是 SSE**，否则 JSON 快照；前端轮询时不要带该头） |
| 空/加载/错误/降级 | 无 run → 不渲染 overlay（`run` 参数被清）；trace 缺 `results` → `pb.trace.empty`；`coverage` 空 dict → 显示 `pb.trace.coverageUndeclared`（"未声明覆盖"），**不得按 100% 处理**；`status=degraded` → 顶部橙色条 + `degradations[]` 逐条列出；`failed` → 红色条 + 失败节点高亮 |
| i18n | `pb.trace.title` `pb.trace.view.author/duty/audit` `pb.trace.plan` `pb.trace.actual` `pb.trace.deviation` `pb.trace.cost` `pb.trace.wall` `pb.trace.frames` `pb.trace.calls` `pb.trace.coverage` `pb.trace.watched` `pb.trace.unwatched` `pb.trace.coverageUndeclared` `pb.trace.degraded` `pb.trace.skipped` `pb.trace.empty` `pb.trace.pin` `pb.trace.replay` |
| 硬规则 | ①`unavailable / not_found / degraded / skipped` 四态必须在 trace 与报告里**都可见**（SC-004）；②未看区间必须列成时间段（`12.0–16.0s`），不能只说"部分未看"；③`claim_ceiling` 越级尝试必须作为事件显示（`deviation`）。 |

---

### C17 agent 状态行 `pb-agentline`

| 项 | 内容 |
|---|---|
| 用途 | 输入坞下方一行：后台作业在干什么、到第几步、能不能切版本（非阻塞声明） |
| 数据来源 | `UI`（`harnessJob`）+ `TRACE`（事件序号） |
| 字段 | `job.id`、`job.status ∈ {idle,running,ok,failed,canceled}`、`job.step ∈ {read_ir,patch,validate,dryrun,diff}`、`job.attempt`、`job.message` |
| DOM | `div.pb-agentline#pbAgentLine[role="status"][aria-live="polite"] > span.dot(.run/.ok/.bad) + span.text + button.pb-link（重试/取消）` |
| 状态 | `idle`（`Agent 空闲 · 当前 v1.2`）/ `running`（`Agent 后台迭代中 · 2/4 · 生成补丁`）/ `patch`（`补丁已生成 · 0 error / 2 warning · 切到「修改」查看 diff`）/ `failed`（`失败：model_timeout · 重试`）/ `canceled` |
| 事件 | `retry`、`cancel`、`open-edit`（跳到修改 tab） |
| API | 作业走 `POST .../harness/instructions`；作业取消走 `POST .../harness/jobs/{job_id}/cancel`；运行取消走 `POST .../runs/{run_id}/cancel`（**待建**） |
| 空/降级 | 无作业 → 空闲文案；轮询失败 → `failed` + 重试，**不要一直转圈**（连续 2 次请求失败，或超过 `stalledAfter`（§6.4）无进展 → 判 `stalled`） |
| i18n | `pb.agent.idle` `pb.agent.running` `pb.agent.patch` `pb.agent.failed` `pb.agent.canceled` `pb.agent.step.*`（5 个）`pb.agent.nonblocking` `pb.agent.retry` `pb.agent.cancel` |
| 现状 | 三种状态文案写死；`sendBtn.disabled = state.agent==="running"`（发送后**不能再次发送**，且 1.6s 假延时后自动切 `patch`）；无取消/重试（§15 G-10） |

---

### C18 harness composer `pb-composer`

见 §6（专章）。DOM：

```
div.pb-dock
├─ div.pb-composer-box#pbComposer[data-state]
│  ├─ textarea#pbInstruction[rows="2"][aria-label=t("pb.composer.aria")]
│  ├─ div.pb-composer-chips#pbChips          ← @节点 / 指令历史 chips（可选）
│  └─ div.pb-composer-foot
│     ├─ button.pb-round[data-pb-action=attach][title=pb.composer.attach]   （+）
│     ├─ button.pb-scope[data-pb-action=scope]  工作区内修改 ▾
│     ├─ span.pb-spacer
│     ├─ button.pb-model[data-pb-action=model]  模型档案 + token + Max ▾
│     ├─ button.pb-round[data-pb-action=voice][disabled][title=pb.composer.voice]
│     └─ button.pb-send#pbSend[data-pb-action=send]
└─ div.pb-agentline#pbAgentLine     ← C17
```

---

### C19 toast / 空态 / 错误态 `pb-toast` / `pb-state`

| 项 | 内容 |
|---|---|
| 用途 | 统一的四类反馈，避免每个面板自己写一套 |
| DOM | `div.pb-toast#pbToast > div.pb-toastitem.<tone>(icon + text + button.pb-toastx)`；`div.pb-state.<kind> > i + h3 + p + button` |
| kind | `loading`（骨架/转圈，`aria-busy="true"`）、`empty`、`error`、`forbidden`、`degraded`、`unavailable`、`not_found` |
| 事件 | toast 可带一个动作（`retry` / `locate` / `undo`）；`Escape` 关最上层 toast |
| 规则 | ①同一个错误**只报一次**（不要面板里一个、toast 一个、状态行一个）；②错误必须带 `request_id`（若有）供排障（§9.2）；③toast 不遮挡输入坞（放在 `bottom:96px`，或检测 dock 高度） |

---

### C20 Claim 证据锚点 `pb-claim`

| 项 | 内容 |
|---|---|
| 用途 | 报告/trace 里每条 Claim 可点，跳到"帧区间 + 测量值 + 模型原话 + 未看区间"（US6-2 / FR-028） |
| 数据来源 | `TRACE.claims[].evidence_refs[]` + 报告产物 |
| 字段 | `claim.id`、`claim.kind`、`claim.level`、`claim.node_id`、`evidence_refs[{kind:frame\|measurement\|quote\|coverage, uri, t0, t1, value, quote_zh/quote_en}]` |
| DOM | `button.pb-claim[data-claim-id][data-node-id] > span.lv（confirmed/suspected/observation）+ span.txt + span.jump`；跳转目标 `section#pbEvidence`（帧缩略图 + 播放器定位 `t0` + 测量卡 + 原话块） |
| 状态 | 有证据（可点）/ 无证据（`disabled` + `pb.claim.noEvidence`，**红字**，不是隐藏） |
| 事件 | `jump` → 打开证据抽屉并定位帧；带 `offset` 的导航（上一帧/下一帧） |
| API | `GET /api/tasks/{task_id}/artifact/{name}`（**已实现**，受权媒体）；帧走 `/api/media/{task_id}/frames/{name}`（已实现） |
| 空/降级 | 证据帧不存在 → 占位图 + `pb.claim.frameMissing`（"帧不可用"，**不要**用别的帧顶替）；`quote` 为空 → 只显示测量，不编话 |
| i18n | `pb.claim.jump` `pb.claim.frame` `pb.claim.measure` `pb.claim.quote` `pb.claim.coverage` `pb.claim.noEvidence` `pb.claim.frameMissing` `pb.claim.level.*` |
| 现状 | **完全未实现**：页面无 Claim 概念，报告页也没有可点回 Playbook 的锚点（§15 G-11） |

---

## 4. 页面状态机

### 4.1 状态变量（唯一真相源：`state`）

```js
const state = {
  // 路由镜像（可被 URL 还原，变化时同步 replaceState/pushState）
  pack: "",            // IR.pack_id
  flowId: "",          // IR.flow_id
  version: "",         // "1.2.0"（IR.version；注意：现有演示数据用 "1.2" 两位，真实 IR 是三位）
  mode: "pipeline",    // pipeline | agent | knowledge
  tab: "explain",      // explain | edit | validate | dataset | tools | version
  selectedNode: "",    // IR.nodes[].id
  runId: "",           // RunTrace id（URL: run）

  // 数据（只读，来自网络）
  ir: null,            // 当前版本 IR
  versions: [],        // [{version,status,maturity,semantic_hash,changelog,review}]
  trace: null,         // RunTrace.as_dict()
  evalResult: null,    // EvalResult
  issues: null,        // Issue[]

  // 本地交互态（不进 URL，不持久化）
  dirty: false,        // 有未应用的 ops / 未保存的手改
  pendingOps: [],      // 待应用补丁
  diff: [],            // 预览 diff
  harnessJob: null,    // {id, status, step, attempt, startedAt, error}
  history: [],         // 指令历史（本次会话，最多 20 条）
  datasetId: "",       // 当前数据集
  drawer: "",          // "" | dataset | evidence | ""
  permission: "viewer",// viewer | author | reviewer | admin
  demo: false,         // §13
  error: null,         // {code, message, requestId?}
  busy: {},            // {validate:false, dryrun:false, eval:false, publish:false}
};
```

### 4.2 状态 × 迁移表

| 当前 | 事件 | 目标 | 副作用 |
|---|---|---|---|
| `loading` | IR 拉取成功 | `ready`（或 `dirty` 若 URL 带 pending？**不带**） | 渲染画布/检查器；`replaceState` 补默认值 |
| `loading` | 404 | `notFound` | `pb-state.not_found` + 回包列表按钮 |
| `loading` | 403 | `forbidden` | `pb-state.forbidden`；保留页面骨架不渲染数据 |
| `loading` | 网络/500 | `error` | `pb-state.error` + 重试；**不进入演示模式**（§13） |
| `ready` | 切节点/切 tab | `ready` | 只重绘检查器 + 画布高亮 |
| `ready` | 切版本 | `switching` → `ready` | 保留 `harnessJob`；`runId` 不变（pin） |
| `ready` | 提交指令 | `jobRunning` | `dirty=false` 保持；输入框清空；**页面其它区域仍可交互** |
| `jobRunning` | ops 返回且非空 | `diffPending` | `pendingOps`/`diff` 落 state；tab 小圆点 `.warn` |
| `jobRunning` | ops 为空 | `ready` | `pb.edit.noop`；**不置 dirty** |
| `jobRunning` | 失败/超时 | `ready` + 作业 `failed` | 状态行显示重试；原话保留 |
| `jobRunning` | 用户取消 | `ready` | 作业 `canceled`；`dirty` 不变 |
| `diffPending` | 应用补丁成功 | `ready` | 自动跑 `validate` → `issues`；`dirty=false`；刷新 `ir`/`versions`（若产生新草稿版本） |
| `diffPending` | 应用失败（422 `invalid_patch`） | `diffPending` | 保留 ops；整批拒绝提示；**不得部分生效** |
| `diffPending` | 丢弃 | `ready` | 清 `pendingOps`/`diff`（需确认） |
| `ready` | 手改节点属性（P3 才做） | `dirty` | 输入坞提示"有未应用的修改" |
| `ready` | 校验 | `validating` → `ready` | `issues`/`summary` 落 state；发布按钮 enable/disable |
| `ready` | dry-run | `busy.dryrun` → `ready` | 显示计划估算（成本/帧/调用），**零 token** |
| `ready` | 跑数据集 | `evalRunning` | 抽屉打开；进度 `n/m`；可关闭抽屉但作业继续 |
| `evalRunning` | 完成 | `ready` | `evalResult` 落 state；无 GT → 全部标"未验证" |
| `ready` | 发布 | `publishing` → `ready(published)` | 需要 permission≥reviewer + lint 0 error；写审计 |
| `ready(published)` | 回滚 | `publishing` → `ready` | 只影响新任务（FR-035） |
| 任意 | 权限不足的操作 | 原状态 | 按钮 `disabled` + `title`；**不发请求** |
| 任意 | 后端 `degraded`（如 edge 无语义层） | `ready` + `degraded` 标记 | 顶部/节点上的降级标；语义节点 `unavailable` |

### 4.3 互斥与优先级（实现约束）

1. `jobRunning` **不阻塞**：切版本、切 tab、选节点、滚画布、关抽屉都必须可用（design §3.9 原文"后台迭代不阻塞切版本"）。只有 `send` 按钮与"再次提交"被禁用（同一时刻最多 1 个 harness 作业，§6.5）。
2. `validating` / `busy.dryrun` / `publishing` 期间**同一动作**不可重入（按钮 `aria-busy` + `disabled`），其它动作不受影响。
3. `dirty && pendingOps.length` 同时存在 → `dirty` 是"手改未提交"，`pendingOps` 是"补丁未应用"，二者都要提示；应用补丁前若 `dirty` → 先提示会覆盖手改（`pb.edit.conflict`）。
4. 页内只有一个 `selectedNode`；切换 `mode` 时若当前节点不在该面 → 回落该面默认节点（现状 `MODES[mode].selected` 的行为保留）。
5. `runId` 存在时画布进入**回放模式**：节点状态来自 `trace`，不显示 `dirty/diff` 相关标（回放是只读）。

### 4.4 切版本 / 运行中 pin（FR-035，最容易写错的一条）

| 场景 | 允许 | 行为 |
|---|---|---|
| 没有运行中的任务 | ✅ | 切版本 = 换 IR；`node` 失效则清空 |
| 有 `runId`（已完成的 run） | ✅ | 切版本后画布退出回放，回到"看另一个版本"；`run` 参数保留可点回 |
| 有**运行中**任务（`trace.status` 未终态） | ✅（查看） | **只切查看**；顶栏版本控件旁显示 `pb.ver.pin`："运行中任务固定在 v1.1.0（提交时 pin），切换不影响它" |
| 想对运行中任务换版本 | ❌ | 按钮禁用 + 提示"回滚/换版只影响新任务"（spec US7-3） |
| 提交新任务 | — | 请求体**必须**带 `version` + `ir_hash`（前端从当前 IR 取），不允许"用服务端最新版"这种隐式行为 |

---

## 5. 交互 → API 矩阵

> 图例：🟢 已实现并可直接用；🟡 已实现但需扩展字段；🔴 待建（本特性必须新增）。
> 所有 `/api/playbooks/*` 均 🔴；`web/server.py`（dev/demo 数据面）对这些路径一律 404，因此**演示模式是当前唯一可跑形态**。
> **端点以 [contracts/playbook-api.md](../contracts/playbook-api.md) 为准（30 个）。** 早期草稿里的 `graph/ask|apply`、`/eval`、`/{flow_id}/publish|rollback`、`runs/{run_id}` 已统一改为 harness / evals / versions / runs。

| # | 交互 | 请求 | 触发点 | 成功后 | 失败态 |
|---|---|---|---|---|---|
| R1 | 打开页面 | 🟢 `GET /api/health`、🟢 `GET /api/packs`、🔴 `GET /api/playbooks`、🔴 `GET /api/playbooks/{flow_id}?version=`、🟢 `GET /api/auth/session`（api 模式） | 首屏 | 渲染包列表 + 默认包 IR | health 失败 → 演示模式（§13）；packs 失败 → 左栏错误块；playbooks 404 → 包可列但标"未声明 Playbook" |
| R2 | 切包 | 🔴 `GET /api/playbooks?pack_id=<pack_id>`（取首条 flow） | 左栏点击 | `pushState`；清 `version/node/run`；重置 tab=explain | 保留旧包并 toast；**不要清空成白屏** |
| R3 | 切版本 | 🔴 `GET /api/playbooks/{flow_id}?version=` | 选择器 | `replaceState`；重绘图；`run` pin 提示 | 保留当前版本 + `pb.err.versions` |
| R4 | 点节点 | 无（纯前端） | 画布点击/键盘 | 选中 + 检查器 explain；相邻边高亮 | 节点不存在 → 清空选中 |
| R5 | 发指令 | 🔴 `POST /api/playbooks/{flow_id}/harness/instructions` body `{instruction, base_version, base_semantic_hash?, scope?}` → `{job_id}` | 输入坞 | 收 `{ops,diff,summary}` → `diffPending` | `model_not_configured`/`invalid_patch`/超时（§6.5） |
| R6 | 轮询作业 | 🔴 `GET /api/playbooks/{flow_id}/harness/jobs/{job_id}`（阶段/补丁/diff；1s→3s 退避） | 提交后 1s 起 | 更新步骤/状态；终态停轮询 | 连续 2 次失败 → `stalled`，给重试 |
| R7 | 看 diff | 🔴 `GET /api/playbooks/{flow_id}/diff?from=&to=`（跨版本）或本地 `diff`（同版本补丁） | 修改 tab / C11 | 渲染语义 diff | 失败 → 只显示 ops 文本 |
| R8 | 应用补丁 | 🔴 `POST /api/playbooks/{flow_id}/harness/jobs/{job_id}/apply` + `If-Match` body `{confirm_high_risk}` | 应用按钮 | 返回 `{graph, diff}`；自动跑 R9 | 422 `invalid_patch`（整批拒绝）；409 `playbook_stale_draft`（有人先改了 → 提示重新生成补丁） |
| R9 | 校验 | 🔴 `POST /api/playbooks/{flow_id}/validate` body `{ir \| version}` | 顶栏"验证"/校验 tab | `issues[]` + summary；发布门禁刷新 | 失败 → `pb.validate.error`，保留上次结果并标 stale |
| R10 | dry-run | 🔴 `POST /api/playbooks/{flow_id}/dry-run` body `{version, task_id?}` | 顶栏"试跑" | 计划估算（节点顺序/帧数/调用数/预估成本，**零 token**） | `budget_exceeded` 预估 → 红字；失败 → toast |
| R11 | 跑数据集 | 🔴 `POST /api/playbooks/{flow_id}/evals` body `{dataset_id, version, sample_ids?}` → `{eval_id}`；🔴 `GET .../evals/{eval_id}` | 数据集 tab / 抽屉 | 进度 → 指标；无 GT 全标未验证 | `insufficient_gt` / `forbidden`；失败保留旧结果标 stale |
| R12 | 发布 | 🔴 `POST /api/playbooks/{flow_id}/versions/{version}/publish` body `{maturity, review_note?}` | 顶栏"发布" | 版本状态变 `published`；审计记录 | lint error → 403/422 + 具体 issues；无权限 → 403 |
| R13 | 回滚 | 🔴 `POST /api/playbooks/{flow_id}/versions/{version}/rollback` | 版本 tab | 新任务走旧版；运行中不动 | 同上 |
| R14 | 取消运行 | 🔴 `POST /api/playbooks/{flow_id}/runs/{run_id}/cancel`（body `{}` + `Idempotency-Key`） | trace 抽屉 / 状态行 | `canceled`；已完成的确定性结果保留（FR-020） | 已终态 → 409，提示已结束 |
| R15 | 点 Claim 跳证据 | 🟢 `GET /api/media/{task_id}/frames/{name}`、🟢 `GET /api/tasks/{task_id}/artifact/{name}` | Claim 按钮 | 定位帧/测量/原话 | 帧缺失 → 占位 + `pb.claim.frameMissing` |
| R16 | 工具匹配 | 🟢 `GET /api/capabilities/catalog?deployment=central\|edge`（**已实现**）；🔴 匹配分：v1 不建该接口 | 工具 tab | 列工具 + 健康 + 缺口原因 | 匹配接口未建 → **不显示分数**（只列注册表） |
| R17 | 看版本列表 | 🔴 `GET /api/playbooks/{flow_id}/versions` | 版本 tab | 列表 + 状态 + 变更 | 失败 → 只显示当前版本 |
| R18 | 保存手改（P3） | 🔴 `PUT .../draft`（`If-Match`）→ `POST .../validate` | 属性面板保存 | 同 R8 | 同 R8 |

**不新开接口的三条纪律**：
1. 手改属性 → 走 `PUT .../draft`（`If-Match`）+ `POST .../validate`；harness 补丁才走 `harness/jobs/{id}/apply`。**不新增 `PATCH /nodes/{id}`**，避免两套写路径。
2. 取消运行 → `POST .../runs/{run_id}/cancel`；harness 作业取消 → `POST .../harness/jobs/{job_id}/cancel`。两者语义不同，不互相复用。
3. 帧/产物 → 复用 `/api/media/*`、`/api/tasks/*/artifact/*`（已实现，带鉴权）。**不要**为 Playbook 单开媒体通道。

---

## 6. harness composer 规格（输入坞）

> 定位（design §3.10）：**不是普通聊天**，是工作流 harness 的前端 —— 指令 → IR 补丁（`rename/set/add/remove/reorder`）→ 校验/dry-run → 版本。不直接改代码、不直接改执行逻辑（FR-013）。

### 6.1 键盘与多行

| 键 | 行为 |
|---|---|
| `Enter` | 发送（`preventDefault`，不插入换行） |
| `Shift+Enter` | 插入换行（`\n`） |
| `Cmd/Ctrl+Enter` | 发送（与 Enter 等价，照顾习惯） |
| `Esc` | 若作业运行中 → 取消弹窗；否则清空输入（两次 Esc 才是清空，防误触） |
| `ArrowUp`（输入为空且光标在首行） | 调出上一条指令历史（最多 20 条） |
| `Tab` | 正常移出（**不做** Tab 补全，避免和画布节点遍历冲突） |

- `textarea` 自增高：`min-height:38px; max-height:120px`（现为 90px）；超过 `max-height` 内部滚动。
- 发送后**不清空历史**，清空 `textarea`，并把指令推入 `state.history`（最多 20 条）。

### 6.2 底栏控件（现为纯视觉占位，须显式标注）

| 控件 | 现状 | 目标 | 未接时的表现 |
|---|---|---|---|
| `+` 添加上下文 | 无行为 | 打开资源选择（视频/文档/节点） | `disabled` + `title=pb.composer.attachPending`（"上下文附件未接入"） |
| `工作区内修改` 作用域 | 无行为 | 限定 patch 范围（当前 flow / 全工作区） | 保留但点击给 toast `pb.composer.scopePending`；**默认值必须是"当前 Playbook"**，不写"工作区内修改"这种会误导的大范围 |
| 模型档案 `DeepSeek-V4.1-Flash · 1017 · Max` | 无行为 | 🟢 `GET /api/model/profiles`（**已实现**，见 `platform/app.py:2667`）取 `model_profile_id` + 显示名；未配置 → 显示 `默认` | 显示 `—`/`默认`，**不写死具体模型名与 token 数**（现状写死 `DeepSeek-V4.1-Flash` + `1017`，是假数据，§15 G-12） |
| 语音 | 无行为 | 未接 | `disabled` + `title=pb.composer.voicePending` |
| 发送 | 有行为（1.6s 假作业） | 走真实 `harness/instructions` + 作业轮询 | — |

### 6.3 发送后的作业流程（后端 5 步 → 前端 5 行状态）

```
[1 读取 IR] → [2 生成补丁] → [3 校验] → [4 dry-run] → [5 diff]
```

- 状态行（C17）逐行点亮：`1` 在请求发出后立即 `on`；`2` 收到首个进度事件（或 200 返回）`on`；`3/4` 若后端一次返回全部结果则**同时**点亮并在结束后折叠成"已完成 5/5"；`5` 表示 `diff` 已可看 → 自动切 `tab=edit`（`pb.agent.patch`）。
- **不得伪造进度**：后端返回作业的 `steps[]`；未返回的阶段不得点亮，**不能**用 `setTimeout` 假装走完（现状 `setTimeout(1600)` 必须删）。

### 6.4 轮询与退避（当作业异步时）

| 参数 | 值 | 说明 |
|---|---|---|
| 首次延迟 | 1000 ms | 提交后立刻查一次也是可以的，但先给后端 1s |
| 退避 | 1s → 1.5s → 2s → 3s，**上限 3s** | 指数退避但封顶，避免长任务变"5 分钟才刷新" |
| 停止条件 | `status ∈ {succeeded,failed,canceled}` 或 `after_seq` 无变化且超过 `stalledAfter=120s` | 前者终态，后者判 `stalled` |
| 并发 | **同一时刻最多 1 个 harness 作业**；最多 1 个进行中的 `eval` | 见 §12.3 |
| 失败重试 | 网络/5xx：连续 2 次失败 → 停轮询 + `retry` 按钮（手动）；**不自动无限重试** | 4xx 不重试 |
| 切版本 | poller **不受影响**（poller 归 `harnessJob.id` 管，不读当前 `version`） | 这是"非阻塞"的实现要点 |

### 6.5 失败、取消、重试

| 情形 | UI | 数据 |
|---|---|---|
| `model_not_configured` | `pb.edit.noModel` + 去 `models.html` 的链接 | 指令保留在历史 |
| `invalid_patch` | `pb.edit.badPatch` + 后端 `detail_zh/detail_en` | 指令保留，可改词重发 |
| `timeout`（前端 30s 超时） | `pb.agent.failed` + 重试 | 允许重试（`Idempotency-Key` 复用，防重复扣费） |
| 用户取消 | 状态行 `canceled`；若已产生 ops → **丢弃**并提示 | 清 `pendingOps` |
| `playbook_stale_draft`（409） | "版本已被他人修改，请重新生成补丁" | 清 `pendingOps`，不自动重试 |

### 6.6 指令历史

- 只存在内存（`state.history`，≤20 条），**不落 localStorage**。
- `ArrowUp` 逐条回溯，`ArrowDown` 前进；输入框非空时不触发。
- 历史条目在被点击后填入输入框（不直接发送）。

### 6.7 非阻塞声明（必须可见）

- 输入坞状态行固定显示一句（在 `running` 时）：`pb.agent.nonblocking`："后台迭代中，不阻塞切版本 / 看别的节点"。
- 运行中切版本 → 版本选择器下方出现一次性 toast `pb.ver.nonblockingToast`："已切到查看 v1.1.0；后台作业仍在 v1.2.0 上继续"。

### 6.8 禁用条件（穷举）

| 条件 | 禁用对象 | 提示 key |
|---|---|---|
| 无 IR（未选包/加载失败） | `send`、`+`、模型、作用域 | `pb.composer.disabled.noflow` |
| `permission == viewer` | `send`（可看不可改） | `pb.composer.disabled.permission` |
| 已有 `harnessJob.status == "running"` | `send` | `pb.composer.disabled.running` |
| `input.value.trim() == ""` | `send` | —（按钮置灰，不弹提示） |
| 运行中任务 + 试图改其版本 | 版本/回滚按钮 | `pb.ver.pin` |
| 演示模式 | `send`（**不假装能改**） | `pb.composer.disabled.demo`："演示数据不能修改流程" |
| 网络离线（`navigator.onLine === false`） | `send` | `pb.composer.disabled.offline` |

---

## 7. 三视图共享 trace（作者 / 值班 / 审计）

### 7.1 视图差异（同一份数据，不同投影）

| 视图 | 面向 | 首屏内容 | 允许的写操作 | 数据切片 |
|---|---|---|---|---|
| 作者 `author` | 平台/交付工程师 | 图 + 每节点"为什么/标准/失败"（C09）+ trace 状态点 | 改流程（C10/C11）、校验、dry-run | `results[]` 按**拓扑序** |
| 值班 `duty` | 值班员 | 运行状态条（运行中/已完成/降级）+ 逐节点时间线 + 成本/耗时汇总 + 未看区间 | 取消运行、看证据 | `results[]` 按**时间序**，`coverage` 置顶 |
| 审计 `audit` | 审计/复核 | `ir_hash` + `version` + `pin` + plan vs actual + `deviations[]` + 每条 Claim 证据 + 未看区间 + 谁在何时发布 | __只读__ | `plan_recorded/plan_executed/plan_revised/deviation` + `claims[]` |

**硬约束（SC-004）**：四类事实在三视图里**都必须可见**，不允许"只在审计视图里能看到降级"：
`unavailable`（节点不可用）、`not_found`（找不到输入/证据）、`degraded`（降级执行）、`skipped`（分支跳过）。
实现：`results[]` 里每个非 `ok` 状态在画布节点 + trace 列表 + 报告三处都有标记；三视图只是**排序与详略不同**。

### 7.2 Claim → 帧 / 测量 / 原话 的跳转契约

一条 Claim 的证据锚点（`evidence_refs[]`）固定四种：

| kind | 载荷 | UI 跳转 |
|---|---|---|
| `frame` | `{uri, t0, t1?}` | 打开证据抽屉 → 播放器 `seek(t0)` + 缩略图；带 `t1` 时高亮区间 |
| `measurement` | `{name, value, unit, method, t0}` | 抽屉内测量卡（值 + 方法 + 时间）；**必须显示 `method`**（如 `bbox_gap_pixel_heuristic`），否则"测量"无法复核 |
| `quote` | `{quote_zh, quote_en, model, t0}` | 原话块，按 `LANG` 取一侧（用 `ui.localizeQuote`） |
| `coverage` | `{watched_ranges, unwatched_ranges, fine_ratio}` | 时间轴条：绿色=看过、灰色=仅索引、斜纹=未看；**未看区间必须列出具体秒数** |

跳转入口统一为 `data-pb-action="jump-claim"` + `data-claim-id`；实现从 `trace.claims` 或报告 HTML 的 `<button class="pb-claim">` 都能触发（报告页可复用同一函数 `openEvidence(claimId)`，导出到 `web/app/playbook-anchor.js`，避免报告页重写一遍）。

### 7.3 未看区间与降级的可见性规则

1. **未看区间**：`coverage.unwatched_ranges` 为数组时，渲染为 `12.0–16.0s（4.0s）`；为空数组 → 显示"全片已看"（灰色小字，不是绿勾，因为 `scope` 可能只是 `window_only`）。
2. **`scope=window_only`**：必须显示 `pb.trace.scopeWindow`："仅声明窗口，未覆盖全片"（与 022/024 的 `coverage.scope` 语义一致）。
3. **`coverage` 缺键** → `pb.trace.coverageUndeclared`（"未声明覆盖"），**绝不显示 100%**。
4. **降级**：`degradations[]` 每条渲染为一行（含节点 id + 原因码），并在报告摘要顶部出现"本次运行有 N 处降级"的提示条。
5. **冲突**：`monitoring.conflicts` 里声明的冲突（如 `measurement_vs_model`）若在 trace 出现 → 并列显示双方结论，**不合并成一条**（宪法 I）。

---

## 8. 数据映射（IR / RunTrace / EvalResult → UI）

### 8.1 IR → 画布 / 检查器

| IR 字段（真实 schema） | 去向 | 渲染规则 |
|---|---|---|
| `flow_id` / `version` / `pack_id` | 页面顶栏（C01）、URL、版本选择（C03） | `flow_id` 显示为 `pack_id.flow_name`；`version` 三位（`1.2.0`） |
| `display_name.{zh,en}` | 页面 h1、画布头、包列表 | 按 `LANG` 取一侧；**不做 `中文 / English` 拼接** |
| `description.{zh,en}` | 页面 sub | ≤2 行 `-webkit-line-clamp:2` |
| `applicable_scenes.{scene_types,camera_modes,day_night}` | 解释 tab 的"场景"块 | 列表 chips；`day_night` 显示 白天/夜间/任意 |
| `applicable_scenes.negatives[]` / `example_questions[]` | 解释 tab + 校验提示 | 空数组 → 红字 `pb.node.missingNegatives`（对应 lint `scene_negatives_missing`） |
| `inputs[]/outputs[]`（`IOSpec{name,type,required,default}`） | 解释 tab 的"输入/输出" | `type` 用等宽字；`required=false` 加"可选" |
| `nodes[]` | 画布节点（C06） | 见 §8.2 |
| `nodes[].needs[]` | **边**（不是 `edges` 字段——IR 没有） | 拓扑分层，见 C05 渲染规则 |
| `nodes[].inputs{port:binding}` | 解释 tab、绑定错误 | `$node.port` 渲染为 `← node.port` 的只读链接（点击选中上游节点） |
| `nodes[].rationale/acceptance/on_failure` | 解释 tab 三问（C09） | 缺 → 红字"缺：…"，不显示空白 |
| `nodes[].layer/operator/checkpoint/order/when` | 节点卡色点/badge + 检查器 | `layer` 决定色点；`operator=human` 加"人"图标 |
| `nodes[].model{tier,deterministic,context,tool_allowlist,max_calls,max_frames}` | 解释 tab 的"模型与预算" | `deterministic=false` 必须显示"非确定性"标（FR-021） |
| `evidence_contract{claim_kinds,required_evidence,min_coverage,fine_coverage_for_confirmed,negative_findings}` | 解释 tab（flow 级）+ Claim 节点 | `min_coverage` 映射 5 档中文：无/仅索引/细看/全片 |
| `budgets{max_cost_usd,max_wall_s,max_frames,max_calls}` | 解释 tab + dry-run 对比 | 进度条：已用/上限；超限红 |
| `monitoring{progress,coverage,conflicts,stop_conditions}` | 解释 tab（flow 级）+ trace 分组 | `progress` 项渲染为事件名列表（`node.started` 等） |
| `claim_ceiling` | 画布头徽章 + Claim 节点 | `confirmed` 黄底实心；`suspected` 黄描边；`observation` 灰 |
| `provenance{source,confidence,gt_ref,known_limits[]}` | 解释 tab + 页头 | `gt_ref==""` → `未标注/无 GT` 徽章（**影响成熟度上限**：只能 draft/shadow） |

### 8.2 RunTrace → 节点状态 / 成本 / 覆盖 / 降级

| RunTrace 字段（`execute.py` 的真实结构） | UI |
|---|---|
| `status ∈ ok\|degraded\|failed` | trace 抽屉顶部条 + 画布整体描边（`failed` 不把整图染红，只在状态条 + 失败节点上标） |
| `flow_id/version/ir_hash/claim_ceiling` | trace 头部四元组（`ir_hash` 显示前 8 位，hover 显示全量） |
| `results[].node_id` | 匹配画布节点；**匹配不到**（IR 变了）→ trace 里单列"未在图中"分组，不丢弃 |
| `results[].status ∈ ok\|degraded\|failed\|skipped` | 节点角标 + trace 行图标；`degraded` 橙、`skipped` 灰、`failed` 红 |
| `results[].error`（短码） | trace 行右侧等宽小字 + `title` 全量；映射中文：`unavailable/timeout/parse_error/budget_exceeded/cancelled/not_found` |
| `results[].cost_usd` / `.frames` | 节点卡 hover 浮层 + 值班视图汇总；累计成本显示 `$0.42 / $1.00 预算` |
| `results[].output_keys[]` | trace 行展开："产出 3 个输出：events, coverage, claims"（**只列 key，不渲染假内容**） |
| `claims[]` | Claim 列表（C20）；`level` 与 `claim_ceiling` 比较，越级 → 红标"越级" |
| `coverage{}` | 覆盖条 + 未看区间列表（§7.3） |
| `degradations[]` | 降级条 + 报告提示 |
| （待建）`plan_recorded / plan_executed / plan_revised / deviation` 事件 | 审计视图的 plan vs actual 表；未建成 → 该区块显示 `pb.trace.planPending`（"计划回放未接入"），**不画假曲线** |

**状态合并规则**（避免"三处说法不一致"）：节点角标、trace 行、报告三处状态**只能来自 `results[].status`**，前端不得自行推断（例如 `error=="timeout"` 仍显示 `failed`，不要自作聪明改成 `degraded`）。

### 8.3 EvalResult → 指标 / 逐样本 / 版本对比

**EvalResult 目标结构（待建，前端按此消费）**

```json
{
  "eval_id": "eval_...", "flow_id": "...", "version": "1.2.0",
  "data_set": {"id": "...", "name_zh": "...", "name_en": "...", "gt_ref": "", "sample_count": 12},
  "status": "queued|running|done|failed",
  "items": [{"sample_id": "s1", "name": "路口 42s", "group": "pos|hard_neg|edge",
             "gt_ref": "", "gt_available": false,
             "result": "confirmed|suspected|rejected|unreviewed",
             "verified": false, "metrics": {}, "cost_usd": 0.42, "wall_s": 61.2, "run_id": "run_..."}],
  "summary": {"precision": null, "recall": null, "false_positive": null,
              "coverage": {"unwatched_ranges": []}, "cost_usd": 0.0, "wall_s": 0},
  "compare": {"baseline_version": "1.1.0", "delta": {}},
  "notes_zh": ["无人工标注 GT，指标不可计算"], "notes_en": ["No human GT; metrics are not computable"]
}
```

**映射规则（每条都是防"假装已验证"）**

| 字段 | UI | 规则 |
|---|---|---|
| `gt_available=false` 或 `gt_ref==""` | 结果列显示 `未标注`；"准确率"列显示 `—` | **禁止**出现 `100%` / `✓` / 绿色 |
| `verified=false` | 行尾 `未验证` 灰芯片 | 即使 `result=confirmed` 也不代表"判对了" |
| `metrics={}` | 指标区显示 `pb.dataset.noMetrics`（"未计算指标"） | 不显示 0.0 |
| `summary.precision=null` | 显示 `—` 而不是 `0.0`（`0.0` 会被读成"准确率 0"） | 用 `??` 而非 `\|\|` |
| `compare.delta` 缺 | 版本对比整块隐藏 | 不显示"提升 0%" |
| `notes_zh/en` | 抽屉顶部提示条 | 后端给的原话直接展示（双语按 `LANG`） |
| `status=running` | 进度 `n/m` + 最近一条 notes | 未完成不显示部分指标（避免"跑一半就 100%"） |
| 逐样本点击 | 打开该 `run_id` 的 trace | 无 `run_id` → 不设可点态 |

**"通过"这个词的禁用清单**（写进代码 review checklist）：无 GT 时禁止渲染 `pass / 通过 / 达标 / 准确率 / 召回率 / 误报率` 任何正数值；只允许 `未标注 / 未验证 / 不适用 / 待标注`。

---

## 9. 状态与文案（loading / empty / error / forbidden / degraded / unavailable / not_found）

### 9.1 七态矩阵（组件 × 状态）

| 状态 | 触发 | 视觉 | 文案 key | 必须提供 | 禁止 |
|---|---|---|---|---|---|
| `loading` | 首次加载 / 切包 / 切版本 | 骨架（`pb-skel` 3 行）+ 画布半透明 | `pb.state.loading` | 可感知的区域骨架（不要全屏 spinner） | 空白页 |
| `empty` | 包没有 Playbook / 数据集 0 样本 / 无指令历史 | `pb-empty`（图标 + 一句 + 一个主操作） | `pb.state.empty.*` | 下一步动作（去 `packs.html` 声明 / 导入数据） | 只写"暂无数据" |
| `error` | 网络失败、5xx、JSON 解析失败 | `pb-state.error` 块 + 重试 + `request_id` | `pb.state.error` + 具体 code | 重试按钮；错误码可复制 | 吞错、只弹 toast 留白屏 |
| `forbidden` | 403 / 无编辑权限 | `pb-state.forbidden`；编辑类控件 `disabled` 但**可见** | `pb.state.forbidden` | "联系租户管理员"或"以只读查看" | 隐藏按钮让人找不到功能 |
| `degraded` | `trace.status=degraded` / edge 无语义层 | 橙色提示条 + 节点橙角标 | `pb.state.degraded` | 哪些节点降级、降级后结论等级 | 把降级写成"未检出" |
| `unavailable` | 节点类型未注册 / 模型缺失 / 能力不可用 | 节点斜纹 + `?`；工具灰显 | `pb.state.unavailable` | 原因码 + 替代路径（`alternatives[]`） | 显示成 `not_found` |
| `not_found` | 404：flow/version/run 不存在 | `pb-state.not_found` + 回列表 | `pb.state.not_found` | 返回入口 | 自动跳转到别的包 |

### 9.2 错误信封渲染（统一一处）

平台后端的错误体（`api.js` 已解析）：

```json
{"error":{"code":"invalid_patch","detail_zh":"…","detail_en":"…","details":{…},"request_id":"…"}}
```

前端统一渲染为：

```
div.pb-state.error
├─ h3  错误标题（按 code 映射到 pb.err.<code>；未知 code → 显示 code 原文）
├─ p    detail_zh / detail_en（按 LANG 取一侧，缺则取另一侧）
├─ code request_id: 7f3a…（可复制）
└─ div.actions  [重试] [复制错误信息]
```

映射表（code → 标题 key，**未知 code 不猜**）：

| code | http | 标题 key | 文案（zh） |
|---|---|---|---|
| `unreachable` | 0 | `pb.err.unreachable` | 无法连接数据面 |
| `model_not_configured` | 422 | `pb.err.noModel` | 未配置模型，无法用自然语言改流程 |
| `invalid_patch` | 422 | `pb.err.badPatch` | 补丁不合法，整批未应用 |
| `invalid_input` | 422 | `pb.err.badInput` | 请求参数不合法 |
| `playbook_stale_draft` | 409 | `pb.err.stale` | 版本已被他人修改，请重新生成补丁 |
| `budget_exceeded` | 422/409 | `pb.err.budget` | 预算不足，已停止 |
| `forbidden` | 403 | `pb.err.forbidden` | 没有权限执行该操作 |
| `not_found` | 404 | `pb.err.notFound` | 对象不存在（可能已被删除或跨租户） |
| `model_error` / `timeout` / `parse_error` | 5xx | `pb.err.model` | 模型调用失败，已如实标注 |
| 其它 | — | `pb.err.unknown` | 未知错误（{code}） |

**三条纪律**
1. **同一条错误只渲染一次**：就近区域 `pb-state.error` 优先，toast 只报"动作失败"这类瞬时反馈。
2. **不伪造**：任何失败都不得回落到演示数据（§13）；也不得把 `failed` 显示成 `done`。
3. `detail_zh/detail_en` 是**后端权威文案**，前端不再翻译、不再二次拼装。

---

## 10. i18n 键表（`pb.*`）

### 10.1 现状（必须先说清楚）

- `playbook.js` 已注册 **34 个** `pb.*` 键（`pb.title` … `pb.toolHint`），**但只覆盖页面壳文案**。
- 节点标题/`type`/`badge`/`why`/`done`/`fail`、包名与状态、版本说明、样本表、工具名与理由、输入坞模型名 —— **全部是硬编码中文**，切 EN 后仍显示中文。
- 真实 IR 本身就是双语的（`display_name.{zh,en}`、`rationale.{zh,en}`…），所以**目标态不需要给这些数据加 i18n 键**，只需要按 `LANG` 取一侧（§8.1）。i18n 键只负责**界面文案**。

### 10.2 现有 34 键（`✅` = 已实现；标记的问题见 §15）

| 键 | zh | en | 状态 |
|---|---|---|---|
| `pb.title` | 技能包工作流 | Skill workflow | ✅ |
| `pb.sub` | 处理逻辑 · 工具调用 · 判断与决策 · 知识库 / 数据集验证 | Logic · tools · judgement · knowledge base / dataset validation | ✅ |
| `pb.verify` | 验证 | Validate | ✅ |
| `pb.trial` | 试跑 | Dry run | ✅ |
| `pb.dataset` | 数据集评测 | Dataset eval | ✅ |
| `pb.publish` | 发布 | Publish | ✅ |
| `pb.generate` | 从文档/视频生成工作流 | Generate from docs/videos | ✅（能力属 031/作者化，见 §15） |
| `pb.packs` | 技能包 | Skill packs | ✅ |
| `pb.knowledge` | 知识源 | Knowledge | ✅ |
| `pb.docs` | 文档 | Docs | ✅ |
| `pb.videos` | 视频 | Videos | ✅ |
| `pb.chunks` | 索引片段 | Chunks | ✅ |
| `pb.inspector` | 检查器 | Inspector | ✅ |
| `pb.mode.pipeline` | 确定性流程 | Deterministic | ✅ |
| `pb.mode.agent` | Agent 动态 | Agent dynamic | ✅ |
| `pb.mode.knowledge` | 知识库 + 工具 | Knowledge + tools | ✅ |
| `pb.tab.explain` | 解释 | Explain | ✅ |
| `pb.tab.edit` | 修改 | Edit | ✅ |
| `pb.tab.validate` | 校验 | Validate | ✅ |
| `pb.tab.dataset` | 数据集 | Dataset | ✅ |
| `pb.tab.tools` | 工具 | Tools | ✅ |
| `pb.tab.version` | 版本 | Versions | ✅ |
| `pb.why` | 为什么现在做 | Why now | ✅ |
| `pb.done` | 做完的标准 | Done when | ✅ |
| `pb.fail` | 失败怎么办 | On failure | ✅ |
| `pb.runAll` | 运行全部 12 段 | Run all 12 clips | ✅（**数字 12 要改成 `{n}` 插值**） |
| `pb.preview` | 预览 diff | Preview diff | ✅ |
| `pb.apply` | 应用并重跑校验 | Apply & re-check | ✅ |
| `pb.proto` | 设计原型 · 示例数据 · 未接执行器 | Design prototype · sample data · no executor | ✅ |
| `pb.pipelineNote` | 确定性管线：测量收口，confirmed 只能来自测量 / 证据路径。 | Deterministic pipeline: measurement closes the claim; confirmed only from measurement/evidence. | ✅ |
| `pb.agentNote` | Agent 动态业务流：计划、工具、知识检索在运行时组合；bounded replan ≤3。 | Agent dynamic flow: plan, tools and knowledge retrieval composed at runtime; bounded replan ≤3. | ✅ |
| `pb.knowledgeNote` | 知识库 + 工具：文档/视频建索引，检索后生成草稿流程并匹配工具。 | Knowledge + tools: index docs/videos, retrieve, then draft the flow and match tools. | ✅ |
| `pb.datasetHint` | 正/负/边界样本批量跑；没有 GT 只能标未验证。 | Run positive/hard-negative/edge clips in batch; without GT it stays unverified. | ✅ |
| `pb.toolHint` | 按问题/场景/能力匹配工具；未注册工具不给"假节点"。 | Match tools by question/scene/capability; unregistered tools never become fake nodes. | ✅ |

### 10.3 新增键（`＋`），按区域分组

**A. 状态 / 数据来源**

| 键 | zh | en |
|---|---|---|
| `pb.state.loading` | 正在加载… | Loading… |
| `pb.state.reloadLost` | 未应用的修改不会保留；刷新后请重新生成补丁。 | Unapplied changes are not kept; regenerate the patch after reload. |
| `pb.state.empty.pack` | 这个包还没有 Playbook。 | This pack has no Playbook yet. |
| `pb.state.empty.node` | 先在左侧选一个节点。 | Pick a node on the canvas first. |
| `pb.state.empty.dataset` | 还没有数据集样本。 | No dataset samples yet. |
| `pb.state.error` | 加载失败 | Failed to load |
| `pb.state.forbidden` | 没有编辑权限（可以只读查看） | No edit permission (read-only) |
| `pb.state.degraded` | 本次运行有降级 | This run degraded |
| `pb.state.unavailable` | 不可用 | Unavailable |
| `pb.state.not_found` | 对象不存在 | Not found |
| `pb.state.retry` | 重试 | Retry |
| `pb.state.copyError` | 复制错误信息 | Copy error |
| `pb.state.demoBadge` | 示例数据 | Sample data |
| `pb.state.demoTip` | 本页当前是演示数据：流程/版本/指标均为构造，不代表任何真实任务。 | This page uses sample data: flow, versions and metrics are constructed, not from a real task. |
| `pb.state.real` | 平台数据 | Platform data |
| `pb.state.demoForced` | 已按 `?demo=1` 强制使用示例数据 | Sample data forced by `?demo=1` |

**B. 包列表 / 版本**

| 键 | zh | en |
|---|---|---|
| `pb.pack.gt.has` | GT {n} 段 | GT {n} clips |
| `pb.pack.gt.none` | 无 GT | No GT |
| `pb.pack.noPlaybook` | 未声明 Playbook | No Playbook declared |
| `pb.pack.empty` | 没有可用技能包 | No skill packs |
| `pb.pack.unavailable` | 包不可用 | Pack unavailable |
| `pb.ver.viewing` | 正在查看 {v} | Viewing {v} |
| `pb.ver.switchHint` | 切换版本只影响查看；任务提交时固定当时版本。 | Switching only changes the view; tasks pin the version at submit time. |
| `pb.ver.pin` | 运行中任务固定在 {v}（提交时 pin） | Running task is pinned to {v} |
| `pb.ver.pinHint` | 运行中的任务不换版；换版/回滚只影响新任务。 | Running tasks keep their version; switch/rollback affects new tasks only. |
| `pb.ver.nonblockingToast` | 已切到查看 {v}；后台作业仍在 {job} 上继续。 | Now viewing {v}; the background job continues on {job}. |
| `pb.ver.status.draft` | 草稿 | Draft |
| `pb.ver.status.shadow` | 影子 | Shadow |
| `pb.ver.status.published` | 已发布 | Published |
| `pb.ver.status.deprecated` | 已弃用 | Deprecated |
| `pb.ver.changelog` | 变更 | Changes |
| `pb.ver.review` | 评审 | Review |
| `pb.ver.audit` | 审计 | Audit |
| `pb.ver.rollback` | 回滚到此版本 | Roll back to this version |
| `pb.ver.rollbackConfirm` | 回滚只影响新任务，运行中的任务保持原版本。确认回滚到 {v}？ | Rollback affects new tasks only. Roll back to {v}? |
| `pb.ver.hash` | 语义哈希 {h} | Semantic hash {h} |

**C. 模式 / 画布 / 节点 / 图例**

| 键 | zh | en |
|---|---|---|
| `pb.mode.unavailable.agent` | 本 Playbook 未声明 agent_policy_ref，Agent 面不可用 | No agent_policy_ref declared; the agent face is unavailable |
| `pb.mode.unavailable.knowledge` | 知识库未接入，本面仅作设计演示 | Knowledge base not connected; design-only |
| `pb.canvas.aria` | Playbook 流程图，{n} 个节点；用方向键移动，Enter 选中 | Playbook graph, {n} nodes; arrow keys to move, Enter to select |
| `pb.canvas.empty` | 这个版本没有节点 | This version has no nodes |
| `pb.canvas.zoom.fit` | 适应画布 | Fit |
| `pb.canvas.zoom.100` | 100% | 100% |
| `pb.canvas.layer` | 第 {n} 层 | Layer {n} |
| `pb.canvas.truncated` | 节点数 {n} 超过 60，已折叠其余节点 | {n} nodes exceed 60; the rest are collapsed |
| `pb.node.checkpoint` | 人工确认 | Human confirm |
| `pb.node.claimCeiling` | 上限 {c} | Ceiling {c} |
| `pb.node.unknownType` | 节点类型未注册，执行时会返回 unavailable | Node type is not registered; execution returns unavailable |
| `pb.node.notInVersion` | 该节点不在当前版本 | Node not in this version |
| `pb.node.missingRationale` | 缺：为什么先做这一步 | Missing: why this step runs now |
| `pb.node.missingAcceptance` | 缺：做完的标准 | Missing: acceptance criteria |
| `pb.node.missingFailure` | 缺：失败处置 | Missing: failure policy |
| `pb.node.missingNegatives` | 缺：不适用条件（negatives） | Missing: negatives |
| `pb.node.needs` | 依赖 | Depends on |
| `pb.node.order.hard` | 硬依赖 | Hard |
| `pb.node.order.soft` | 可换序 | Reorderable |
| `pb.node.model` | 模型与预算 | Model & budget |
| `pb.node.deterministic` | 确定性 | Deterministic |
| `pb.node.nondeterministic` | 非确定性 | Non-deterministic |
| `pb.node.evidence` | 证据契约 | Evidence contract |
| `pb.node.budget` | 预算 | Budget |
| `pb.node.scene` | 适用场景 | Applicable scenes |
| `pb.node.provenance` | 来源与局限 | Provenance & limits |
| `pb.node.status.ok` | 完成 | Done |
| `pb.node.status.degraded` | 降级 | Degraded |
| `pb.node.status.failed` | 失败 | Failed |
| `pb.node.status.skipped` | 跳过 | Skipped |
| `pb.legend.free` | 免费信号 | Free signal |
| `pb.legend.measurement` | 测量 | Measurement |
| `pb.legend.semantics` | 语义 | Semantics |
| `pb.legend.knowledge` | 知识 / 异步 | Knowledge / async |
| `pb.legend.claim` | Claim | Claim |
| `pb.legend.policy` | 策略 / 未复核 | Policy / unreviewed |
| `pb.legend.hint` | 测量在语义之前；confirmed 只能来自测量路径 | Measurement precedes semantics; confirmed only from measurement |

**D. 修改 / diff / 校验**

| 键 | zh | en |
|---|---|---|
| `pb.edit.title` | 用一句话改流程 | Change the flow in one sentence |
| `pb.edit.ph` | 例如：把报告步骤改成需要人工确认；说明第 3 步为什么在测量之后 | e.g. make the report step require human confirmation; justify why step 3 follows measurement |
| `pb.edit.send` | 发送（Enter） | Send (Enter) |
| `pb.edit.generating` | Agent 后台迭代中… | Agent is working in the background… |
| `pb.edit.patches` | 已生成 {n} 条补丁 | {n} changes generated |
| `pb.edit.apply` | 应用并重跑校验 | Apply & re-check |
| `pb.edit.discard` | 丢弃补丁 | Discard changes |
| `pb.edit.discardConfirm` | 丢弃这些未应用的补丁？ | Discard these unapplied changes? |
| `pb.edit.failed` | 生成补丁失败 | Failed to generate changes |
| `pb.edit.examples` | 试试：「把报告步骤改成需要人工确认」/「删除最后的报告步骤」 | Try: "make the report step require confirmation" / "remove the final report step" |
| `pb.edit.noModel` | 未配置模型，无法用自然语言改流程 | No model configured; natural-language edits are unavailable |
| `pb.edit.badPatch` | 补丁不合法，整批未应用 | The patch is invalid; nothing was applied |
| `pb.edit.noop` | 没有解析出可应用的修改 | No applicable change was derived |
| `pb.edit.conflict` | 有未应用的手改，应用补丁会覆盖它们 | You have unapplied manual edits; applying the patch will overwrite them |
| `pb.diff.title` | 待应用的修改 · {n} 条 | Pending changes · {n} |
| `pb.diff.before` | 修改前 | Before |
| `pb.diff.after` | 修改后 | After |
| `pb.diff.kind.rename` | 改名 | Rename |
| `pb.diff.kind.set` | 改字段 | Set field |
| `pb.diff.kind.add` | 新增 | Add |
| `pb.diff.kind.remove` | 删除 | Remove |
| `pb.diff.kind.reorder` | 调序 | Reorder |
| `pb.diff.unknownOp` | 含未知操作，不能应用 | Contains an unknown operation; cannot apply |
| `pb.diff.risk` | 高风险改动：{f} 将从 {a} 改为 {b} | High-risk change: {f} from {a} to {b} |
| `pb.diff.riskConfirm` | 该改动影响确认门槛/区域/模型档位，确认并记录审计？ | This change affects thresholds/regions/model tier. Confirm and audit? |
| `pb.validate.title` | 校验结果 | Validation |
| `pb.validate.errors` | 错误 | Errors |
| `pb.validate.warnings` | 警告 | Warnings |
| `pb.validate.nodes` | 节点 | Nodes |
| `pb.validate.run` | 运行校验 | Run validation |
| `pb.validate.ok` | 0 error / 0 warning | 0 error / 0 warning |
| `pb.validate.blocked` | 还有 {n} 个错误未修复，不能发布 | {n} errors remain; publishing is blocked |
| `pb.validate.error` | 校验请求失败 | Validation request failed |
| `pb.validate.locate` | 定位 | Locate |
| `pb.validate.stale` | 结果来自 {t}，本次刷新失败 | Result from {t}; refresh failed |
| `pb.validate.checkedAt` | 校验于 {t} · {h} | Checked {t} · {h} |

**E. 数据集 / 工具 / trace / Claim**

| 键 | zh | en |
|---|---|---|
| `pb.dataset.title` | 数据集评测 | Dataset evaluation |
| `pb.dataset.groups.pos` | 正样本 | Positive |
| `pb.dataset.groups.hard_neg` | 硬负样本 | Hard negative |
| `pb.dataset.groups.edge` | 边界 | Edge case |
| `pb.dataset.col.sample` | 样本 | Sample |
| `pb.dataset.col.group` | 类型 | Group |
| `pb.dataset.col.result` | 结果 | Result |
| `pb.dataset.col.acc` | 准确率 | Accuracy |
| `pb.dataset.unverified` | 未验证 | Unverified |
| `pb.dataset.unlabeled` | 未标注 | Unlabeled |
| `pb.dataset.noMetrics` | 未计算指标（无 GT） | Metrics not computed (no GT) |
| `pb.dataset.stale` | 数据来自 {t}，本次刷新失败 | Data from {t}; refresh failed |
| `pb.dataset.compare` | 与 {v} 对比 | vs {v} |
| `pb.dataset.runAll` | 运行全部 {n} 段 | Run all {n} clips |
| `pb.dataset.running` | 运行中 {i}/{n} | Running {i}/{n} |
| `pb.dataset.notes` | 后端说明 | Notes |
| `pb.tools.title` | 工具匹配 | Tool matching |
| `pb.tools.add` | 加入白名单 | Add to allowlist |
| `pb.tools.inList` | 已在白名单 | In allowlist |
| `pb.tools.match` | 匹配度 {s}% | Match {s}% |
| `pb.tools.empty` | 能力目录为空 | Capability catalog is empty |
| `pb.tools.error` | 能力目录加载失败 | Failed to load the capability catalog |
| `pb.tools.unknown.no_weights` | 无权重 | No weights |
| `pb.tools.unknown.no_baseline` | 无基线 | No baseline |
| `pb.tools.unknown.gateway_unavailable` | 网关不可用 | Gateway unavailable |
| `pb.tools.unknown.not_evaluated` | 未评测 | Not evaluated |
| `pb.trace.title` | 运行记录 | Run trace |
| `pb.trace.view.author` | 作者视图 | Author |
| `pb.trace.view.duty` | 值班视图 | Duty |
| `pb.trace.view.audit` | 审计视图 | Audit |
| `pb.trace.plan` | 计划 | Plan |
| `pb.trace.actual` | 实际 | Actual |
| `pb.trace.planPending` | 计划回放未接入 | Plan replay not connected |
| `pb.trace.deviation` | 偏离 | Deviation |
| `pb.trace.cost` | 成本 | Cost |
| `pb.trace.wall` | 耗时 | Wall time |
| `pb.trace.frames` | 帧数 | Frames |
| `pb.trace.calls` | 调用 | Calls |
| `pb.trace.coverage` | 覆盖 | Coverage |
| `pb.trace.watched` | 已看 | Watched |
| `pb.trace.unwatched` | 未看 | Unwatched |
| `pb.trace.coverageUndeclared` | 未声明覆盖 | Coverage not declared |
| `pb.trace.scopeWindow` | 仅声明窗口，未覆盖全片 | Declared window only; not whole-video |
| `pb.trace.degraded` | 降级 {n} 处 | {n} degradations |
| `pb.trace.empty` | 这个运行还没有节点记录 | This run has no node records yet |
| `pb.trace.pin` | 固定在 {v} · {h} | Pinned to {v} · {h} |
| `pb.trace.cancel` | 取消运行 | Cancel run |
| `pb.claim.jump` | 查看证据 | View evidence |
| `pb.claim.frame` | 帧 | Frame |
| `pb.claim.measure` | 测量 | Measurement |
| `pb.claim.quote` | 模型原话 | Model quote |
| `pb.claim.coverage` | 覆盖 | Coverage |
| `pb.claim.noEvidence` | 无证据引用（不可点） | No evidence reference |
| `pb.claim.frameMissing` | 帧不可用 | Frame unavailable |
| `pb.claim.level.confirmed` | 已确认 | Confirmed |
| `pb.claim.level.suspected` | 疑似 | Suspected |
| `pb.claim.level.observation` | 观察 | Observation |

**F. agent 状态行 / composer / toast / a11y**

| 键 | zh | en |
|---|---|---|
| `pb.agent.idle` | Agent 空闲 · 当前 {v} | Agent idle · {v} |
| `pb.agent.running` | Agent 后台迭代中 · {i}/{n} · {step} | Agent working · {i}/{n} · {step} |
| `pb.agent.patch` | 补丁已生成 · {e} error / {w} warning | Changes ready · {e} errors / {w} warnings |
| `pb.agent.failed` | 失败：{code} | Failed: {code} |
| `pb.agent.canceled` | 已取消 | Canceled |
| `pb.agent.step.read` | 读取 IR | Read IR |
| `pb.agent.step.patch` | 生成补丁 | Generate changes |
| `pb.agent.step.validate` | 校验 | Validate |
| `pb.agent.step.dryrun` | dry-run | Dry run |
| `pb.agent.step.diff` | diff | Diff |
| `pb.agent.nonblocking` | 后台迭代中，不阻塞切版本 / 看别的节点 | Working in the background; switching versions and inspecting nodes stay available |
| `pb.agent.retry` | 重试 | Retry |
| `pb.agent.cancel` | 取消 | Cancel |
| `pb.composer.aria` | 用一句话修改流程 | Change the flow in one sentence |
| `pb.composer.ph` | 描述你想修改的流程（Enter 发送 / Shift+Enter 换行） | Describe the change (Enter to send / Shift+Enter for a new line) |
| `pb.composer.attach` | 添加上下文 | Add context |
| `pb.composer.attachPending` | 上下文附件未接入 | Context attachments are not connected |
| `pb.composer.scope` | 当前 Playbook | Current Playbook |
| `pb.composer.scopePending` | 作用域选择未接入 | Scope selection is not connected |
| `pb.composer.model` | 模型档案 | Model profile |
| `pb.composer.modelDefault` | 默认 | Default |
| `pb.composer.voice` | 语音输入 | Voice input |
| `pb.composer.voicePending` | 语音输入未接入 | Voice input is not connected |
| `pb.composer.send` | 发送 | Send |
| `pb.composer.disabled.noflow` | 先选一个 Playbook | Pick a Playbook first |
| `pb.composer.disabled.permission` | 只读：没有编辑权限 | Read-only: no edit permission |
| `pb.composer.disabled.running` | 有一个后台作业在跑 | A background job is running |
| `pb.composer.disabled.demo` | 演示数据不能修改流程 | Sample data cannot be edited |
| `pb.composer.disabled.offline` | 当前离线 | Offline |
| `pb.toast.applied` | 已应用补丁 | Changes applied |
| `pb.toast.validated` | 校验完成 | Validation finished |
| `pb.toast.evalStarted` | 数据集评测已开始 | Dataset evaluation started |
| `pb.toast.published` | 已发布 {v} | Published {v} |
| `pb.toast.rolledBack` | 已回滚到 {v} | Rolled back to {v} |
| `pb.toast.canceled` | 运行已取消 | Run canceled |
| `pb.toast.failed` | 操作失败：{code} | Action failed: {code} |
| `pb.a11y.canvas` | 流程图区域 | Graph region |
| `pb.a11y.node` | 节点 {id}，{status}，按 Enter 查看 | Node {id}, {status}, press Enter |
| `pb.a11y.tabs` | 检查器标签 | Inspector tabs |
| `pb.a11y.close` | 关闭 | Close |
| `pb.a11y.demoBadge` | 当前页面使用示例数据 | This page uses sample data |

**G. 错误码标题（§9.2）**

| 键 | zh | en |
|---|---|---|
| `pb.err.unreachable` | 无法连接数据面 | Cannot reach the data plane |
| `pb.err.noModel` | 未配置模型 | No model configured |
| `pb.err.badPatch` | 补丁不合法 | Invalid patch |
| `pb.err.badInput` | 参数不合法 | Invalid input |
| `pb.err.stale` | 版本已被他人修改 | Version changed by someone else |
| `pb.err.budget` | 预算不足 | Budget exceeded |
| `pb.err.forbidden` | 没有权限 | Forbidden |
| `pb.err.notFound` | 对象不存在 | Not found |
| `pb.err.model` | 模型调用失败 | Model call failed |
| `pb.err.unknown` | 未知错误（{code}） | Unknown error ({code}) |
| `pb.err.badParam` | 链接参数无效，已忽略 | Invalid link parameter, ignored |
| `pb.err.runNotFound` | 找不到该运行记录 | Run not found |
| `pb.err.versions` | 版本列表加载失败 | Failed to load versions |

**键总数**：现有 **34** + 新增 **254** = **288 个 `pb.*` 键**（覆盖本规格出现的全部可见字符串；实施时以本表为准，允许合并同义键但不得缺翻）。
**注册方式**：仍用 `registerDict({zh:{…},en:{…}})` 一次性注册在同一文件（`playbook.js` 顶部），便于 `i18n.audit()` 检查缺翻与重复（重复 key 会让"改一处不生效"）。

---

## 11. 可访问性

### 11.1 键盘交互（必须全部可用）

| 区域 | 键 | 行为 |
|---|---|---|
| 页面 | `Tab` / `Shift+Tab` | 顺序：顶栏操作 → 左包栏 → 模式条 → 版本选择 → 画布（**只进 1 个 tab stop**，roving tabindex）→ 图例 → 输入坞 → 检查器 tabs → 检查器 body |
| 画布 | `Tab` 进入 | 聚焦到上次选中的节点（无则第一个节点） |
| 画布 | `←` / `→` | 沿拓扑层移动（上一列/下一列，同层取最近 y） |
| 画布 | `↑` / `↓` | 同层内上/下一个节点 |
| 画布 | `Home` / `End` | 第一个 / 最后一个节点 |
| 画布 | `Enter` / `Space` | 选中节点（= 点击）；检查器切到"解释" |
| 画布 | `Esc` | 收起 hover 浮层 / 退出画布焦点（回画布容器） |
| 检查器 tabs | `←` / `→` | 切换 tab（`role="tab"` 语义，`aria-selected` 跟随） |
| 输入坞 | `Enter` / `Shift+Enter` / `Esc` / `↑` | §6.1 |
| 抽屉 | `Esc` | 关闭最上层抽屉（先 dataset/trace，后 toast） |
| 全局 | `F6`（可选） | 在"左栏 / 画布 / 检查器 / 输入坞"四区循环焦点 |

**实现要点**：画布节点用 `tabindex="-1"` + 当前节点 `tabindex="0"`（roving），`focus()` 后 `scrollIntoView({block:"nearest", inline:"nearest"})`。SVG `<g>` 的 `focus()` 在各浏览器可用（`tabindex` 必须显式写）。

### 11.2 焦点环

- 全局：`harmony.css` 已有 `:focus-visible{outline:2px solid rgba(10,89,247,.45);outline-offset:2px}`，**沿用**，不要 `outline:none`。
- SVG 节点：`g.pb-gnode:focus-visible rect.fnode{stroke:var(--brand);stroke-width:2.5;filter:drop-shadow(0 0 0 3px var(--h-brand-soft-2))}` —— 因为 SVG 的 `outline` 在部分浏览器不生效。
- 焦点环与 `.sel`（选中）**必须可区分**：选中=2px brand 描边常驻；焦点=外扩 3px 光晕。键盘用户要能同时看出"我选中谁"和"焦点在哪"。

### 11.3 aria 属性清单

| 元素 | 属性 |
|---|---|
| `.pb-canvas` | `role="group"`、`aria-label=t("pb.canvas.aria",{n})`、`aria-busy`（加载中） |
| `g.pb-gnode` | `role="button"`、`tabindex`、`aria-pressed`（是否选中）、`aria-label=t("pb.a11y.node",{id,status})`、`aria-describedby`→ 检查器说明（可选） |
| `.pb-tabs` | `role="tablist"`、`aria-label=t("pb.a11y.tabs")` |
| `.pb-tab` | `role="tab"`、`aria-selected`、`aria-controls="pbPanelBody"`、`id="pbTab-<name>"` |
| `.pb-panel-body` | `role="tabpanel"`、`aria-labelledby="pbTab-<current>"` |
| `.pb-agentline` | `role="status"`、`aria-live="polite"`、`aria-atomic="true"` |
| `.pb-toast` | `role="status"`；错误 toast `role="alert"` |
| 抽屉 | `role="dialog"`、`aria-modal="true"`、`aria-labelledby`、打开时焦点移入首元素，关闭时焦点回到触发按钮 |
| 图标按钮（`pb-round`/`pb-send`/`pb-model`） | 必须有 `aria-label` 或可见文字；`title` 只作补充 |
| 示例徽章 | `title=t("pb.state.demoTip")` + `aria-label=t("pb.a11y.demoBadge")` |
| 隐藏文本 | 用 `.sr-only`（`proto.css` 已有）而非 `display:none` |
| 进度 | `.pb-progress` 加 `role="progressbar"` + `aria-valuenow/max`（若用真进度） |

**已知缺陷（要顺手修）**：`shell.js` 的 `#btnNavToggle` `aria-label="nav"`、`#btnMenu` `aria-label="menu"`——建议改为 `t("shell.nav.toggle")` / `t("shell.menu.more")`（`shell.nav.toggle` 已存在）。**本任务不改 shell**，记入 §15。

### 11.4 对比度（按 WCAG AA，正文 4.5:1 / 大字与图形 3:1）

马卡龙色**不能当文字色**（实测在 `#FFFFFF` 上：`#E892B0` ≈ 2.2:1、`#C9A23A` ≈ 2.4:1、`#4FAE96` ≈ 2.8:1、`#5B9BD5` ≈ 3.0:1、`#8B7BD8` ≈ 3.9:1，均 < 4.5:1）。使用规则：

| 用途 | 允许 | 禁止 |
|---|---|---|
| 节点描边 / 圆点 / 图例色点（图形） | ✅ 马卡龙色（≥3:1 对非文本要求，描边+圆点双编码） | — |
| 图例**文字** | 用 `var(--ink-3)`/`--faint`；色点承担颜色语义 | 用马卡龙色写文字 |
| 状态文字（成功/警告/失败） | `--ok-ink` / `--warn-ink` / `--danger-ink`（tokens 已给深色版） | 用 `--ok/--warn/--danger` 原色写小字 |
| Claim 上限徽章 | `--warn-ink` on `--warn-bg` | 黄字白底 |
| 深色画布（已废弃） | — | 不再新增 |

**必须做的一次性检查**：用浏览器 DevTools 的 contrast 检查过 §10 里每个 `.pb-badge`/`.pb-vst`/`.pb-issue` 组合；新增颜色进 `playbook.css` 时必须同时给出"文字用时取哪个 `-ink` 变量"。

### 11.5 reduced-motion

- 沿用 `shell.motionPref()`：`html[data-motion="off"]`（用户设置）+ `@media (prefers-reduced-motion: reduce)`。
- 必须停的动画：`.pb-agentline .dot.run{animation:pbPulse}`、`.pb-progress i{animation:pbSpin}`、节点 `transition`、抽屉 `transform` 过渡。
- 停用后仍需**状态可见**：脉冲点改为静态色块；旋转改为静态 `⋯` 文本（`aria-live` 仍会播报）。
- CSS 片段（加到 `playbook.css` 末尾）：

```css
html[data-motion="off"] .pb-agentline .dot.run,
html[data-motion="off"] .pb-progress i{animation:none;}
html[data-motion="off"] .pb-svg .fnode{transition:none;}
@media (prefers-reduced-motion: reduce){
  .pb-agentline .dot.run,.pb-progress i{animation:none;}
  .pb-svg .fnode{transition:none;}
}
```

---

## 12. 性能与边界

### 12.1 ≤60 节点布局规则

| 规则 | 值 |
|---|---|
| 层号 | 拓扑深度（`needs` 为空 = 0）；同层按 `id` 排序，保稳定 |
| 方向 | 层数 `≥4` → **竖排**（层往下来，层内横排）；`≤3` → 横排（沿用 023 策略） |
| 节点尺寸 | `NW=126, NH=64`（不改，改则所有截断逻辑失效） |
| 间距 | 层距 `main`：竖排 `NH+24+8=96`；横排 `NW+56=182`。层内距 `cross`：竖排 `NW+56=182`；横排 `NH+24=88` |
| 画布 padding | `PAD=36`（四周） |
| viewBox | `width = max(内容宽, 视口宽)`, `height = max(内容高, 视口高)`；**不再写死 600×540** |
| 超限 | 节点 > 60 → 只渲染前 60（按拓扑序）+ 底部一条 `pb.canvas.truncated` 提示；**不静默截断** |
| 层内 > 8 节点 | 竖排时该层宽 8×182=1456 > 视口 → 画布横向滚动（`overflow:auto` 已改）；不再压缩节点 |

**60 节点的最坏情况估算**：深度 6 层、每层 10 个 → 宽 `10×182+72 ≈ 1892`，高 `6×96+72 ≈ 648`。画布区域（1440 视口 - 210 左栏 - 340 右栏 ≈ 850 宽）→ 需要横向滚动，**可接受**；如果将来要求"一屏放下 60 节点"，必须引入缩放（`zoom.fit`）而不是缩字号。

### 12.2 SVG 渲染预算

| 项 | 预算 | 理由 |
|---|---|---|
| 元素数 | ≤ 60 节点 × ~6 元素 + ≤ 90 边 × 2 ≈ 600 个 DOM 节点 | 超过 ~1500 个 SVG 元素在低端机上开始掉帧 |
| 首次渲染 | ≤ 50 ms（60 节点） | 手写字符串拼接 + 一次 `innerHTML`；**不要**每节点 append |
| 重渲染 | 单次交互 ≤ 16 ms | 切版本/切 tab 才整图重绘；hover/选中只改 class（`el.classList.toggle`），不重建 SVG |
| 滤镜 | 基础节点**不用** `filter:drop-shadow`（现状 `.fnode` 每节点一个阴影，60 节点 = 60 个滤镜，hover 时重绘） | 只在 `.sel` 与 `:hover` 上保留阴影；或整体用一个静态 `filter` 定义复用 |
| 文字 | 节点卡 ≤ 3 条文本；全量文本进 `<title>`（原生 tooltip） | 减少 layout |
| 重排 | `ResizeObserver` 在画布上，`debounce 120ms` | 避免拖窗时狂算 |

### 12.3 轮询并发上限

| 资源 | 上限 | 实现 |
|---|---|---|
| harness 作业 | **1** | 已有作业在跑 → `send` 禁用 |
| 数据集评测 | **1** | 已有评测在跑 → 按钮禁用（可看进度） |
| 并发 fetch | **2**（1 作业 + 1 评测） | 其它请求（版本列表、trace）串行或按需 |
| 轮询间隔 | 1s → 1.5s → 2s → 3s（封顶） | §6.4 |
| 页面隐藏 | `document.hidden` → 暂停轮询，`visibilitychange` 恢复并立即拉一次 | 省电、避免后台刷爆 |
| 单次请求超时 | 作业提交 30s；查询 8s；trace 15s | 与 `api.js` 现有约定一致 |

### 12.4 长 trace 的折叠与虚拟化

| 规模 | 策略 |
|---|---|
| ≤ 40 节点结果 | 全量渲染 |
| 41–200 | 渲染窗口 40 行 + 上下"加载更多"；`content-visibility:auto` + `contain:content` 到 `.pb-trace-node` |
| > 200（长视频/多窗口） | 按节点分组折叠（默认只展开非 `ok` 的节点 + `claim` 节点）；顶部提供"仅看异常 / 仅看 Claim / 全部"过滤器 |
| 时间轴 | 覆盖条用**单条 SVG**（宽度按视口），不按秒生成刻度；>`3600s` 视频只画区间块 |
| 事件流 | `after_seq` 增量渲染，只 append 新行；超过 500 行后丢最旧的 100 行并显示"已折叠更早的 100 条" |

### 12.5 边界条件清单

| 情形 | 处理 |
|---|---|
| `flow_id` 为空 | 不渲染图；`pb.state.empty.pack` |
| `nodes=[]` | 画布空态（不显示图例数据部分） |
| 单节点无 `needs` | 正常（只有 1 个节点） |
| 循环依赖 | `validate.py` 会报 `graph_invalid`；前端渲染**不做拓扑排序兜底**，直接显示错误态（避免画出假图） |
| 节点 id 重复 | 同上，错误态 |
| 超长 `rationale`（>200 字） | 检查器内折叠"展开全文" |
| `version` 两位（`1.2`，演示数据） | URL 规范化时补成三位或原样保留但校验放宽（见 §15 G-13） |
| 视口高度 < 620 | `.pb-shell{min-height:520px}` + 页面滚动；画布 `min-height:340px` |
| 无 `ResizeObserver`（老浏览器） | 回退 `window.onresize` |

---

## 13. demo → real 开关

### 13.1 数据来源三态（沿用项目 `Store.mode`）

| 模式 | 含义 | 本页表现 |
|---|---|---|
| `real` | 平台后端提供 `/api/playbooks/*` | 真实 IR/版本/trace；页头芯片 `pb.state.real`（"平台数据"） |
| `demo` | 无后端或显式强制 | 内置演示数据（§13.3）；页头**必须**显示 `示例数据` 徽章 + `pb.state.demoTip` |
| `partial` | 后端在，但 `/api/playbooks` 尚未上线 | 能列包（`/api/packs`），但每个包显示 `pb.pack.noPlaybook`；**不回退演示流程图** |

### 13.2 探测顺序（确定性，无魔法）

```
1. URL ?demo=1            → demo（强制；用于设计评审/截图；页头追加 pb.state.demoForced）
2. URL ?demo=0            → real（强制；失败就报错，不降级）
3. GET /api/health        → 读 capabilities 数组是否含 "playbooks"
     ├─ 含 "playbooks"    → real
     └─ 不含              → partial（不探测 /api/playbooks，省一次 404）
4. GET /api/playbooks?limit=1（timeout 1500ms）
     ├─ 200 + {items:[...]} → real
     ├─ 404/HTML/网络错误   → demo
5. 以上都失败            → demo
```

`PANOPTES_PLAYBOOK_API` 的职责边界（**重要，防止前端读不到 env 却假装读到了**）：

| 谁读 | 作用 |
|---|---|
| **后端进程**（`web/server.py` 本地预览面 / `platform.app` 生产面） | `PANOPTES_PLAYBOOK_API=0` → `/api/health` 的 `capabilities` **不声明** `"playbooks"`；`=1`（默认）→ 声明。这是唯一开关 |
| **前端** | **不读环境变量**（浏览器没有）；只认 `/api/health` 的 `capabilities` 与 `/api/playbooks` 的响应 |

现状：`web/server.py` 的 `/api/health` 返回 `capabilities: ["tasks","task_detail","media","packs","observability"]`（**已读**），没有 `playbooks` → 本地预览必然走 `partial`/`demo`。要接真实数据，需后端新增 `playbooks` 能力声明与对应路由（本任务不改）。

### 13.3 演示数据契约（只允许一套，且必须与真实 schema 同形）

| 数据 | 来源 | 数量 | 标注 |
|---|---|---|---|
| 6 个包 | 直接映射 `src/panoptes/scenario/playbooks/builtin/*.yaml` 的 `pack_id/display_name` | 6 | 包名不标"示例"（它是真的包名） |
| 每个包的 IR | **用真实 YAML 的字段结构**（`nodes[].needs/rationale/acceptance/on_failure`…）；可只保留 6 节点线性链 | 1 flow/包 | 页头 `示例数据` |
| 版本 | `1.0.0`（published）/`1.1.0`（shadow）/`1.2.0`（draft） | 3 | 版本面板加"示例版本"角标 |
| trace | 只允许"**字段齐全、数值示例**"，且每条 `Claim` 标记 `demo:true`；`coverage.unwatched_ranges` 必须有内容（演示"未看可见"） | 1 | trace 头部 `示例数据` |
| 数据集 | `gt_available:false`、`verified:false`、`summary.precision:null` | 6 样本 | 结果列"未标注"、准确率列 `—` |

**演示数据的两条硬规则**
1. **不得出现像真实结论的数字**：禁止 `准确率 100%`、`confirmed` 满屏、`成本 $0.42` 这种唯一值；演示数字要显示 `示例` 前缀或单位后缀（如 `示例 0.42`）。
2. **请求失败不等于切演示**：进入 `real` 后任何请求失败都走 §9.2 错误态，**绝不**静默换演示数据（否则用户会以为看到了自己的流程）。

### 13.4 徽章位置与持久性

- 位置：`.pb-pagehead` 右侧 + trace 抽屉头部（两处，避免打开抽屉后看不到）。
- 任何 `mode`/`tab`/`version` 切换后徽章**仍在**（由 `state.demo` 单一来源渲染，不由各面板各自判断）。
- 演示模式下 `send` 禁用（§6.8），顶部操作按钮中"发布/回滚"禁用，`验证`/`试跑` 可点击但只作用于演示 IR（提示"示例流程，不落库"）。

---

## 14. 验证清单

> 前提：`python web/tools/smoke.py` 需要本机 playwright 浏览器；**本环境未安装 chromium**（`ms-playwright` 缓存为空，`playwright install` 未执行），因此本次交付**没有新增截图**，视觉验收需在装了浏览器的机器上执行。下表凡写"截图"的，都是**待执行**。

### 14.1 手工验收步骤（真实模式，需后端）

| # | 步骤 | 期望 | 不通过即视为缺陷 |
|---|---|---|---|
| V1 | `GET /web/playbook.html?pack=rail_intrusion` | 左栏选中铁路包；画布 6 节点（`input→scope→skill→evidence→claim→report`）；URL 被补齐为 `?pack=rail_intrusion&flow=rail_intrusion.watch&version=…&mode=pipeline&tab=explain` | 画布是 8 节点演示图 / URL 没补 |
| V2 | 切版本 1.1.0 → 1.2.0 | 图随之变化（若两版结构不同）；`node` 失效则清空；`report` 的 `checkpoint` 只在声明它的版本出现 | 只有徽章变、图没变（现状 G-03） |
| V3 | 在 v1.2.0 点 `report` → 检查器"解释" | 显示三问 + `checkpoint=人工确认` + `on_failure` 的人话（§3 C09 映射表） | 显示空白或缺字段不提示 |
| V4 | 输入坞发「把报告步骤改成需要人工确认」 | 状态行走 5 步（真实事件或一次性终态，**不得假延时**）；出现语义 diff；`应用并重跑校验` 后自动跑校验 | 1.6s 假动画；diff 是写死文本 |
| V5 | 作业运行中切到 v1.1.0、点别的节点 | 都能操作；状态行仍显示"不阻塞"；作业完成后 diff 仍属于 v1.2.0 | 发送后整页卡住 / 切版本打断作业 |
| V6 | 校验一个缺 `rationale` 的流程 | 错误条目含 `rationale_missing`、`node_id`、`fix_hint`；点"定位"选中该节点；发布按钮禁用 | 只显示"校验失败" |
| V7 | 打开数据集（无 GT 包） | 结果列"未标注"、准确率列 `—`、无 `✓`/`100%`；顶部 notes 显示后端原话 | 出现"通过/100%" |
| V8 | 打开 trace（三视图） | 每个节点有状态/成本/帧；`unwatched_ranges` 列出秒数；`degradations` 逐条；审计视图有 pin 与 hash | 未看区间缺失 / 降级只在控制台 |
| V9 | 点报告里一条 Claim | 跳帧 + 测量（含 `method`）+ 原话；帧缺失显示占位 | 跳到空白 / 悄悄用别的帧 |
| V10 | 403 账号打开页 | 只读：编辑/发布禁用且有 title 说明；不发写请求 | 按钮可点但报错 |
| V11 | `?demo=1` | 页头"示例数据"徽章常驻；`send` 禁用；各面板无"假结论"数字 | 徽章丢失 / 能改（假）流程 |
| V12 | 停掉后端（已在 real 后） | 各区块显示错误态 + 重试；**不出现演示数据** | 静默展示演示图 |
| V13 | 只用键盘走完 V3/V4/V6 | 能到画布节点、切换 tab、发送指令；焦点环始终可见 | 键盘卡住 / 焦点丢失（现状切 tab 重建 DOM 会丢焦点） |
| V14 | 1440×900 与 1280×800 | 页面不出现整页滚动；输入坞始终可见；右栏在 ≤1180 变为底部 tabs | 输入坞被推到折叠线下（现状高度魔法数 140px） |

### 14.2 `python web/tools/smoke.py`

现状与要求（**三条都必须做，其中两条不在本任务写入范围**）：

| 项 | 现状 | 要求 | 归属 |
|---|---|---|---|
| `PAGES` 是否含 `playbook.html` | ❌ **不含**（18 个页面列表里没有） | 追加 `("playbook.html", "技能包工作流", "#view", False)` | `web/tools/smoke.py`（**不在本任务写入范围**，交 lead/实施者） |
| 裸 key 扫描正则 | 前缀表 `tasks\|eps\|rp\|sr\|ov\|ev\|player\|common\|task\|layer\|lstate\|stage\|nav\|cost\|read\|submit\|models\|admin\|shell\|model`，**不含 `pb`/`flow`** | 增加 `pb`（以及 `flow`），否则 `pb.*` 缺翻扫不出来 | 同上 |
| 浏览器可用性 | ⚠️ 本机 `~/Library/Caches/ms-playwright` **为空**，`smoke.py` 会在 `chromium.launch()` 失败 | 先 `playwright install chromium`（或用 `.venv` 里对应版本） | 环境 |

预期结果：`playbook.html` 出现在表格中、字符数 > 600、状态 ✔、双语切 EN 后无缺翻、无 `pb.*` 裸 key、零 console error。

### 14.3 截图要求

| 项 | 要求 |
|---|---|
| 目录 | `specs/030-scenario-playbook/design/shots/`（**新建**；不要覆盖 `specs/005-command-center/design/shots/`） |
| 必拍（1440×1180, zh） | `pb-default.png`（pipeline 面、选中 `report`）、`pb-agent.png`、`pb-knowledge.png`、`pb-version-switch.png`（v1.1 vs v1.2 对比）、`pb-diff.png`、`pb-validate.png`、`pb-dataset.png`、`pb-trace-author.png`、`pb-trace-audit.png`、`pb-demo-badge.png` |
| 必拍（状态） | `pb-error.png`（断网/500）、`pb-forbidden.png`、`pb-degraded.png`、`pb-empty.png` |
| 必拍（en） | `pb-default-en.png`（验证无中文残留） |
| 必拍（尺寸） | `pb-collapsed.png`（左导航收起）、`pb-900.png`（≤900 单列/抽屉） |
| 落库纪律 | 截图属设计留痕，**不要和代码混在同一个提交**（AGENTS.md 提交规范） |

---

## 15. 「已实现 / 待建」对照表

> 基线：`web/playbook.html`（25 行）+ `web/app/views/playbook.js`（569 行）+ `web/app/playbook.css`（217 行）。
> 图例：✅ 已实现且可用；🟡 有 UI 但数据/交互是假的；❌ 未实现。

### 15.1 逐项对照

| # | 能力 | 现状 | 关键证据 | 差距编号 |
|---|---|---|---|---|
| 1 | 页面文件 + CSS 加载顺序（tokens→app→proto→harmony→playbook） | ✅ | `playbook.html:7-11` | — |
| 2 | 左包栏：6 个包 + 状态点 | 🟡 | `PACKS` 常量 6 条（`playbook.js:180-187`） | G-04 |
| 3 | 左栏知识源块（24 文档 / 254 视频 / 12.4k 片段） | 🟡 假数字 | `:484-486` | G-04 |
| 4 | 三模式切换（确定性 / Agent / 知识库） | 🟡 | `MODES`（`:89-178`），每面 8 节点**手写** | G-02 |
| 5 | SVG 分层 DAG 渲染 | 🟡 | `renderGraph`（`:243-279`）：固定 4 列、`viewBox 600×540` | G-02 |
| 6 | 边：实线 + 条件虚线 | 🟡 | `MODES[*].edges` 写死数组（含 `dashed` 标记） | G-02 |
| 7 | 层标题 + 层分隔线 | ✅ | `:246-250` | — |
| 8 | 节点卡（标题 / type / badge / 色点 / 选中态） | 🟡 | `:262-273`；`.sel` 有，**无运行状态类** | G-03 |
| 9 | 点节点 → 检查器"解释" | ✅ | `:434-440` | — |
| 10 | 图例 6 项 | 🟡 | `:506-512`，缺 `knowledge/agent`；右侧假计数 | G-04 |
| 11 | 检查器 6 个 tab | ✅ | `tabsHtml`（`:293-304`） | G-05（每次重建丢焦点） |
| 12 | 解释面板（三问 + 徽章 + 模式说明） | 🟡 | `explainHtml`（`:306-320`）；无 evidence/budget/model/scene | G-07 |
| 13 | 修改面板（对话 + 进度 + diff + 两按钮） | 🟡 | `editHtml`（`:322-337`）；首次打开就有一条**假用户消息** `:323` | G-06、G-10 |
| 14 | 校验面板（0/2/7 + 2 条 issue） | 🟡 | `validateHtml`（`:363-372`），数字与 rail 真实 IR 不符 | G-07 |
| 15 | 数据集面板（6 行表 + 3 指标 + 运行按钮） | 🟡 | `datasetHtml`（`:374-383`）；`SAMPLES` 含 `100%/93%` | G-08 |
| 16 | 工具面板（4 卡片 + 加入流程） | 🟡 | `toolsHtml`（`:385-394`）；按钮无行为 | G-09 |
| 17 | 版本面板（3 版本 + Agent 作业卡 4 步） | 🟡 | `versionHtml`（`:339-361`） | G-10、G-13 |
| 18 | 版本切换（select + 面板卡片） | 🟡 | `:452-456`、`:411-413`；**只改 `report` 的 badge**（`:265`） | G-03 |
| 19 | "切换只影响查看"提示 | ✅ | `:343` | — |
| 20 | 输入坞：多行 + `+` + 作用域 + 模型 + 语音 + 发送 | 🟡 视觉占位 | `:513-526`；模型名/token 写死 | G-12 |
| 21 | Enter 发送 / Shift+Enter 换行 | ✅ | `:555-557` | — |
| 22 | 作业状态：发送→running→patch | 🟡 假 | `:540-553`：`setTimeout(1600)` | G-10 |
| 23 | agent 状态行（3 态 + 点 + 禁用发送） | 🟡 | `renderAgentLine`（`:416-429`） | G-10 |
| 24 | 示例数据徽章 | 🟡 写死 | `pb.proto`（`:41`）写死文案，无真实/演示分支 | G-14 |
| 25 | `pb.*` i18n（34 键，zh/en） | ✅ 壳文案 / ❌ 数据文案 | `:11-84`；节点/包/样本/工具全硬编码中文 | G-04 |
| 26 | 三模式说明句（`pb.*Note`） | ✅ | `:450-451` | — |
| 27 | 包点击（重置 mode/selected/tab） | 🟡 | `:559-568`；**不切版本、不写 URL** | G-15 |
| 28 | URL query（pack/flow/version/mode/tab/node/run） | ❌ | 全文无 `URLSearchParams` | G-15 |
| 29 | 深链接 / 刷新恢复 | ❌ | 同上 | G-15 |
| 30 | trace overlay（三视图，plan vs actual） | ❌ | 无任何 trace 渲染 | G-16 |
| 31 | Claim → 帧/测量/原话 跳转 | ❌ | 无 Claim 概念 | G-16 |
| 32 | 数据集抽屉 | ❌ | 数据集只在右栏面板内 | G-17 |
| 33 | diff 真渲染（before/after、按 op 分组） | ❌ | `.pb-diff` 两行写死文本（`:333`） | G-06 |
| 34 | 校验结果列表（真实 `Issue` 结构） | ❌ | 两条手写提示 | G-07 |
| 35 | 错误态 / 空态 / 权限态 / 降级态 | ❌ | 只有 `.pb-empty`（`:307`）与 `pb-hint` | G-14 |
| 36 | toast | ❌ | 无 | G-14 |
| 37 | 数据来源探测（`?demo=1` / health capabilities） | ❌ | 无 | G-14 |
| 38 | 事件委托 / 局部重绘 | ❌ | `renderAll()` 整页重绘 + 每次 `querySelectorAll` 重绑（`:431-462`） | G-05 |
| 39 | 键盘可达 + aria | ❌ | 仅 `svg role="img" aria-label="workflow"`（`:274`） | G-18 |
| 40 | 响应式（≤1180 右栏降级 / ≤1024 左栏折叠 / ≤700 单列） | 🟡 | 只有 `@media (max-width:1320px)`（`playbook.css:214-217`） | G-19 |
| 41 | ≤60 节点布局规则 | ❌ | 固定 4 列 + 固定 viewBox | G-02 |
| 42 | 长 trace 折叠/虚拟化 | ❌ | 无 | G-16 |
| 43 | 轮询（1s→3s 退避、并发上限、页面隐藏暂停） | ❌ | 无轮询 | G-10 |
| 44 | 取消运行 / 重试 | ❌ | 无 | G-10 |
| 45 | 权限（作者/评审者/管理员） | ❌ | 无 `ctx.session` 使用 | G-20 |
| 46 | 发布 / 回滚 | ❌ | 按钮无行为（`:474`） | G-20 |
| 47 | 成熟度徽章（draft/shadow/assisted/auto） | ❌ | 画布头只有 Claim 上限（`:503`） | G-20 |
| 48 | 工具真实匹配（`capabilities/catalog`） | ❌ | 写死 4 条 + 假分数 | G-09 |
| 49 | 画布 zoom / fit | ❌ | 无 | G-02 |

**统计**：✅ 7 项 / 🟡 21 项（有壳无数据或只做了一半）/ ❌ 21 项。

### 15.2 现状差距清单（G-01 … G-20，按修复优先级）

| 编号 | 差距 | 影响 | 修复要点 | 优先级 |
|---|---|---|---|---|
| **G-02** | 画布是**固定 4 列 + `viewBox 600×540`**；节点/边来自写死数组，不从 `needs` 派生 | 真实 IR（rail 6 层链、最长 6 层）会**画出画布**；60 节点无法表达 | 改为 §12.1 的拓扑分层 + 动态 viewBox + `needs→edges` | **P0（阻塞真实 IR 上线）** |
| **G-03** | 版本切换是**假切换**：`report` 节点 badge 用 `state.version==="1.2"` 硬改 | 评审会被误导"我看到了版本差异" | 切版本 = 换 IR（§4.4） | **P0** |
| **G-04** | 包名/状态/节点标题/三问/样本/工具/知识源计数**全部硬编码中文**；知识源数字是编的 | 双语不全（宪法 IV）；假数字（宪法 V） | 数据走 IR 的 `{zh,en}`；未接的块隐藏或标"未接入" | **P0** |
| **G-08** | 数据集显示 `准确率 100% / 93%`，但**没有 GT** | 直接违反 SC-004 / 宪法 V（把未验证说成通过） | 无 GT → `未标注` + `—` + `未验证` 芯片（§8.3） | **P0（合规）** |
| **G-10** | 作业是 `setTimeout(1600)` 假动画；无轮询/退避/取消/重试；发送后不能再次发送 | 看起来能用，实际不可用；演示会露馅 | 接真 `harness/instructions` + `harness/jobs/{id}` 轮询 + §6.5 失败 | **P1** |
| **G-05** | `renderAll()` 整页重绘；每次渲染后 `querySelectorAll(...).forEach(el.onclick=)` 重绑 | 切 tab 丢焦点（a11y）、事件泄漏、性能差 | 局部重绘 + 事件委托（§3 通用约定） | **P1** |
| **G-06** | diff 是两行写死文本；无 before/after、无 op 分类 | 应用前看不懂改了什么 | C11 真 diff | **P1** |
| **G-07** | 校验 0/2/7 是假的，且与 rail 真实 IR 冲突（真实 6 节点且已有 negatives） | 评审依据错误 | 接 `validate`/`lint` 的 `Issue[]` | **P1** |
| **G-14** | 无错误/空/权限/降级态，无 toast，无 demo/real 探测，徽章写死 | 断网/403 时白屏或误导 | §9 + §13 | **P1** |
| **G-15** | 0 个 URL 参数；包点击不写历史 | 深链接/刷新恢复全无（本规格 §1 全部失效） | §1.2 / §1.3 | **P1** |
| **G-16** | 无 trace overlay、无 Claim 跳转、无未看区间、无长 trace 折叠 | US6 完全未落地（SC-004 无法验证） | C16 / C20 / §7 | **P1** |
| **G-09** | 工具卡片假分数 + "加入流程"死按钮 | 看起来能配工具 | 只列 `catalog` 真实字段；匹配分待后端 | **P2** |
| **G-12** | 模型名 `DeepSeek-V4.1-Flash` + token `1017` 写死 | 假数据；误导"已接模型" | 显示"默认"或读真实档案 | **P2** |
| **G-13** | 演示版本 `1.2/1.1/1.0` 两位，真实 IR 是三位 `1.0.0` | 校验/对比/URL 匹配会错 | 统一三位 | **P2** |
| **G-17** | 数据集只有右栏面板，无抽屉/无版本对比/无逐样本下钻 | 多列数据挤在 360px | C13 抽屉 | **P2** |
| **G-18** | 键盘/aria/焦点环/对比度/reduced-motion（§11）全未做 | 不可访问；SC 无覆盖 | §11 | **P2** |
| **G-19** | 仅一个 1320 断点；高度用魔法数 `140px` | 1280/900 下输入坞被推下去 | §2.2 / §2.4 | **P2** |
| **G-20** | 无权限模型、发布/回滚/成熟度全是静态文本，按钮无行为 | US7 未落地 | C01/C15 + R12/R13 | **P2** |
| **G-01** | 全站**没有任何入口**链接到 `playbook.html`（`APP_NAV` 无、`packs.js` 无） | 页面是"孤岛"，只能靠手输 URL | 在 `packs.js` 包卡片加"查看 Playbook" | **P1** |
| **G-11** | 报告页与 trace 之间没有 Claim 锚点（`pb-claim`） | FR-028 无法验证 | C20 + 报告页复用 `openEvidence()` | **P1** |

### 15.3 后端依赖（前端无法自证，必须等后端）

| 依赖 | 状态 | 前端影响 |
|---|---|---|
| `GET /api/playbooks`、`/{flow_id}`、`/versions` | ❌ 未实现（`platform/app.py` 无该前缀） | 真实模式整个页面无数据源 |
| `POST /{flow_id}/validate`、`/dry-run` | ❌（`validate.py`/`lint.py` 已能产出 `Issue`，仅缺 HTTP 层） | C12/R9/R10 |
| `POST /{flow_id}/harness/instructions`、`GET /harness/jobs/{id}`、`POST .../apply|cancel` | ❌（`/api/recipes/*` 的 graph/ask|apply ✅ 可作模板） | C10/C11/C18 |
| `{flow_id}/runs/{run_id}`（trace）与 `/events` | ❌；`RunTrace.as_dict()` 已定义；`/api/agent/runs/{id}/events` ✅ 可复用事件面 | C16 |
| `POST /{flow_id}/evals`、`GET /evals/{id}`、`GET .../samples/{sid}` | ❌ | C13 |
| `POST /versions/{version}/publish|rollback|shadow` | ❌；V21 `playbook_versions` 未建（plan T014/T061） | C15/C01 |
| `capabilities` 声明 `playbooks` | ❌（`web/server.py:/api/health` 与平台 health 均无） | §13.2 探测 |
| `model_policy` 在 IR 顶层 | ⚠️ schema 里**没有** flow 级 `model_policy`，只有 `nodes[].model`（spec FR-009 写的是 flow 级） | C09 必须读 `nodes[].model`；flow 级展示留空 |
| `on_failure.condition` | ⚠️ schema 的 `FailurePolicy` **没有** `condition` 字段（spec FR-007 要求 `condition → action`） | C09 只能显示 `action/fallback/report_to/max_retries`；**不要**前端编造 condition 文案 |
| `edges` 字段 | ⚠️ IR 无 `edges`（只有 `needs`） | C05 必须从 `needs` 派生（§8.1） |
| 报告产物中的 Claim 锚点 | ❌ 报告 HTML 未带 `data-claim-id` | C20 需报告模板配合 |

**结论**：本规格的 49 项能力中，**当前可直接复用的只有 7 项**（页面壳与样式顺序、层标题、节点选中、tab 骨架、Enter/Shift+Enter、"切换只影响查看"文案、模式说明句）。其余 42 项：**21 项有壳无数据**（🟡，能看不能用）、**21 项完全未建**（❌）；另有 10 条后端依赖（§15.3）。**不得把本页面描述为"已接入 Playbook 执行"，也不得把演示图的 8 个节点说成真实 IR。**

---

## 附录 A：落地文件清单（实施者按此建，均不在本任务写入范围）

| 文件 | 动作 | 内容 |
|---|---|---|
| `web/app/views/playbook.js` | **重写**（现 569 行） | §0 组件树；`state`（§4.1）；`render*` 分函数；委托事件；`?demo` 探测；i18n 250 键 |
| `web/app/playbook.css` | 扩写（现 217 行） | §2 布局（去魔法数）、§11.5 motion、§12.2 滤镜预算、抽屉/toast/state 样式 |
| `web/app/playbook-model.js` | 新增 | `IR → graph`（`needs→edges`、拓扑分层、layout 计算）、`Issue` 分组、`EvalResult` 归一（纯函数，可单测） |
| `web/app/playbook-api.js` | 新增 | `/api/playbooks/*` 调用 + §13.2 探测 + §6.4 轮询器（含退避/取消/单飞） |
| `web/app/playbook-anchor.js` | 新增 | `openEvidence(claimId)`：报告页与 trace 共用（§7.2） |
| `web/playbook.html` | 微调 | 版本号查询串 `?v=`；保留注释里的启动命令 |
| `web/tools/smoke.py` | 1 行 | `PAGES` 增 `playbook.html`；裸 key 正则加 `pb`（§14.2） |
| `web/app/views/packs.js` | 1 处 | 包卡片加"查看 Playbook →"入口（G-01） |

## 附录 B：组件数 / 章节数

- 组件：**20 个**（C01–C20），另有 1 个新增基础块（`pb-state`，归入 C19）。
- i18n 键：现有 **34** + 新增 **254** = **288**。
- 章节：正文 **§0–§15 共 16 章**（其中 §1–§15 逐条对应任务的 15 项要求，§0 为术语与读法）+ **2 个附录**。
- 交互→API：**18 行**（R1–R18），其中 🟢 现有接口可直接支撑 **4 行**（R4/R6/R14/R15）、🟢+🔴 部分可用的 1 行（R16：目录已实现、匹配分待建）、其余 **13 行**需要新接口。
- 已实现/待建：**49 项**（✅ 7 / 🟡 21 / ❌ 21）+ 后端依赖 **10 条**（§15.3）。
