# 巴黎 · 共和国广场 — 多路摄像头 Agentic 视频分析 + 数字孪生

演示入口：主界面 `http://127.0.0.1:8899/index.html` 左侧「演示」→「巴黎 · 多路视频演示（DEMO）」，或直接 `http://127.0.0.1:8899/paris/`（静态站，无需后端）。页面顶栏常驻 `DEMO 演示 · SIMULATION 推演`，并可「← 返回 Video Arts」。
启动：

```bash
cd /Users/jameswang/Desktop/AIVideoPlatform
python3 -m http.server 8899 --directory web
# 打开 http://127.0.0.1:8899/paris/
```

## 与 Video Arts 主视觉一致

- **Logo**：直接复用 `web/assets/logo.png` / `favicon.png`，不再手绘图标；顶栏与报告都加载同一份当前 logo。
- **颜色**：主色 `--brand #0A59F7`、背景 `--h-bg #F1F3F5`、卡片/文字/状态色全部读 `app/tokens.css` 与 `app/harmony.css`，没有另起一套。
- **按钮**：主按钮品牌蓝 / 10px 圆角 / 600 字重；ghost 为淡蓝底无边框；chip 8px；顶栏为 `--h-bg-blur` 毛玻璃，与当前控制台一致。
- **两个入口都可用**：`http://127.0.0.1:8899/paris/`，以及当前控制台的 `http://127.0.0.1:18898/web/paris/`。18898 已放行 `.glb/.mp3` 静态资源，并允许 `connect-src blob:` 让 GLTF 纹理解码；模型桥 8901 也已加入 CSP 白名单。


- **模型对齐**：中心 Agent 统一标注为项目配置 fast 模型 `deepseek-v4.1-flash`（显示 `DeepSeek V4.1 Flash（fast）`），不再出现 Qwen。
- **真实自由问答**：界面上输入自然语言后，经 `tools/chat_server.py` 调项目配置的 `deepseek-v4.1-flash` 实时回答（Key 只在服务端，不进浏览器）；剧本推进/人群预测/报告正文仍是演示脚本，不把一次问答当事件结论。
- **8 路浮窗**：真实模式下默认 8 路全部以浮窗显示在地图上（点「画面」chip 可收起），不再是 3 路。
- **WASD 移动**：鼠标拖拽旋转/滚轮缩放之外，WASD 或方向键前后左右平移，Shift 加速，输入框聚焦或打开相机 modal 时不抢键。
- **每路实时简报**：点开任意一路摄像头，右侧不再只有位置/机型，而是有「本路实时简报」：当前可见 YOLOX 框、当前素材画面、同片段人工标注、阶段/风险、处置建议和口径限制；无稳定目标时明确写「当前帧未检出」，不再空白。可点「生成本路报告」弹出独立报告页，打印/保存 PDF。
- **告警/现场音**：L4 用 MetroGuard `alert_high`、L3 用 `alert_watch`；指令回执前先 `radio_click` PTT 咔哒，再播新的 `ack_*.mp3`；环境床/SFX/法语 PA 都使用本地文件。TTS 仍为 AAC `.mp4`，对讲机/SFX/French 为 `.mp3`；18898 已放行 `.mp3/.wav`。
- **环境床/混乱层**：baseline 0.55 / protest 0.75 / riot 0.9；进入 clash 启动持续混乱（首声警笛 + 每 15–23s 再响；每 3–8s 随机玻璃/瓶子/垃圾桶/闪光弹），离开 clash、暂停、结束自动停。

## 启动

```bash
web/paris/tools/serve_demo.sh
# 打开 http://127.0.0.1:8899/paris/
```

`serve_demo.sh` 会同时起 8899 静态站和 8901 模型桥（只绑 127.0.0.1）。

## 这是什么

一套面向公共安全的“**真实多路视频 + Agentic 跨镜分析**”演示系统；数字孪生只做空间索引（相机在哪/覆盖到哪/哪里被遮挡），核心是 8 路真实素材如何互相验证：

- **真实街区**：IGN BD TOPO V3 的 3522 栋建筑真实轮廓/实测高度、729 段真实道路（车道数/宽度/等级）、38 个广场/公园/水面、2466 棵巴黎真实行道树、République 10 个真实地铁口、375 个 OSM POI；Blender 建模导出 `assets/model/paris.glb`（42.78 MB，570k tris，41 节点）。
- **8 路真实公开素材**：`video/clips/` 15 段巴黎街面/广场/警力线/火光素材（640×360 / 无音频 / 8–14s），由 `js/realfeeds.js` 以 8 路虚拟摄像头播放；检测框来自 **真实 YOLOX-S 推理**（`data/real/detections/`），行为/事件标签为人工校对 + 规则（`data/real/events.json`）。
- **多镜协作链**：`js/collab.js` 把“CAM-02 发现 → CAM-07 复核 → CAM-04 补位 → CAM-03 重捕获”的 handoff 显式画出来；每条带时间码、原因、置信度，点击可打开该路真实画面。单镜不升级，跨镜一致才升级。
- **空间覆盖分析**：每台相机的地面覆盖多边形、建筑遮挡形成的真实盲区、两路以上重叠区；覆盖审计（覆盖/重叠/盲区）实时计算。数字孪生只负责这个空间问题，不与真实画面做几何标定。
- **Agent 研判**：边缘真实 `YOLOX-S` 检测 + 人群估算报异常，中心 Agent（演示规则）做跨镜关联、风险分级、人流预测（去向/比例/ETA/瓶颈密度）、系统性处置建议（即时/短期/中期，带副作用）。
- **证据与报告**：高危自动截取同源证据帧、放大 + 裁切 + 检测框；复盘报告含时间线/证据/处置评估/补盲建议。
- **交互**：值班员可用快捷指令或自然语言下指令（调取/预测/调度/封控/补盲/回放/报告），系统有执行反馈；中文 TTS 播报 + WebAudio 声呐告警。
- **风格**：Video Arts / HarmonyOS 浅色体系，不是深色大屏。

## 关键文件

| 路径 | 说明 |
|---|---|
| `index.html` / `css/paris.css` / `js/ui.js` | 指挥台 UI |
| `js/main.js` | 启动编排、故事线/agent/scene 接线、presenter 快捷键 |
| `js/scene.js` `scene/*` | Three.js 空间索引：街区/相机/覆盖/盲区（不参与视频推理） |
| `js/realfeeds.js` | 8 路真实素材播放、裁剪、CCTV HUD、YOLOX 检测框、事件标签 |
| `js/collab.js` | 多镜协作链：handoff/时间码/置信度/点击看画面/价值说明 |
| `js/crowd.js` | 200+ 人部件实例化、行为状态机 |
| `js/feeds.js` | 旧合成 fallback（真实模式不再使用；`showFeeds:false` 已关闭） |
| `js/agent.js` `story.js` `commands.js` `report.js` | Agent 推演/故事线/指令/报告 |
| `js/audio.js` | TTS 播放、声呐告警、字幕 |
| `video/clips/` | 15 段真实公开素材（演示引用，详见 `docs/REAL-VIDEO-SOURCES.md`） |
| `data/real/cameras.json` | 8 路 × 6 phase 素材编排 + 协作链 handoffs |
| `data/real/detections/` | 真实 YOLOX-S 检测（5fps、归一化框、track） |
| `data/real/events.json` | 31 条人工校对事件（smoke/fire/crowd/police/looting…） |
| `data/real/sources.json` | 素材来源/许可/未采用原因 |
| `data/city.json` | 真实城市数据（BD TOPO + OSM） |
| `data/layout.json` | 8 相机/盲区/路径/区域/覆盖域 |
| `data/story.json` | 6 段故事线（63 beats） |
| `data/audio.json` | 15 条中文播报 |
| `assets/model/paris.glb` | Blender 城市源模型 |
| `assets/audio/*.mp4` | 运行时 AAC 语音（源 mp3 保留） |
| `assets/model/people.glb` / `props.glb` | 人物部件库 / 道具 |
| `docs/CONTRACT.md` | 工程契约（坐标/数据/API/视觉/分工） |
| `docs/DEMO-SCRIPT.md` | 演示脚本 |
| `docs/SYSTEM.md` | 系统架构/治安价值/边界 |
| `docs/RUNBOOK.md` | 现场运行手册/故障恢复 |
| `docs/QA-CHECKLIST.md` | 演示前 QA 清单 |
| `docs/AUDIO-QA.md` | 语音质量报告 |
| `docs/REAL-VIDEO-SOURCES.md` | 真实素材来源/检测参数/诚实边界 |
| `docs/shots/` | UI/场景截图 |

## 数据来源与许可

- IGN BD TOPO V3（Géoplateforme WFS）— Licence Ouverte 2.0
- Ville de Paris「Les arbres」— ODbL
- OpenStreetMap（POI/地铁口/单栋轮廓）— ODbL 1.0，© OpenStreetMap contributors
- 真实视频素材：Bilibili 公开新闻/现场片段（BV1AmnE61EkC、BV1kPH36RExq、BV1vung6zE3d、BV1Jgnj6AEM2、BV1Bzxn64EkZ）；版权归原作者/新闻机构，仅限本机内部演示引用，不下载/不再分发/不商用；逐条见 `data/real/sources.json` 与 `docs/REAL-VIDEO-SOURCES.md`
- 细节见 `data/osm/manifest-bdtopo.json`、`data/osm/README.md`

## 诚实边界

- **画面是真实公开素材**，但 15 段来自 10-17/18 与 10-31 的**不同事件/不同拍摄者**，不是同一次事件多机位；四路同源是同一帧的四个 crop。
- **检测是真实 YOLOX-S**；行为/事件标签是人工校对 + 规则，不是暴力识别模型；`throw` 仅 1 条未验证候选，`fall` 零画面证据；故事里的伤情是推演设定。
- 俯拍万人段检测召回低（远景十几像素），“检测数 0 ≠ 没人”；人数是可见框 + 遮挡校正的**估算**。
- 3D 是依据公开地理数据的**空间索引/近似重建**，未与真实画面做几何标定；不是测绘级实景三维。
- 人流预测是短时外推，不是经过真实数据校准的预测模型；系统为辅助决策。
- TTS 为 Edge 神经 TTS 预渲染（生成阶段联网，成品全本地）；告警音为 WebAudio 合成。

## 演示控制

- `P`：presenter 面板（暂停/跳段/速度/静音/重置）
- `1..6`：跳段（需 presenter 面板或直接快捷键）
- `空格`：暂停/继续；`M`：静音；`F`：全屏
- `?intro=0&modal=0&speed=1` 用于彩排/截图；`?t=250` 可跳时间（agent 不补发历史消息，正式演示建议从 0 播）。
