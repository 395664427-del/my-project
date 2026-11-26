# Agent 交接任务书：公安图侦视频测试、竞品双屏实录与素材补充实战指南

**交接日期：** 2026-11-26  
**目标仓库：** `/Users/jameswang/Desktop/AIVideoPlatform`  
**核心品牌口径：** 平台名 **Video Arts** ｜ 执行 Agent 名 **九问百目机器人** ｜ 五项大白话技能 **被动「留证」 / Q「初筛」 / W「细查」 / E「记忆」 / R「联查」**

---

## 0. 你接手什么活？（一句话任务目标）

上一位 Agent 已经完成了业务叙事提炼、12 页汇报 PPT、交互式演练沙盘以及本地 5 类可控测试素材归集。  
**接下来由你接手推进“真机测试 + 素材补强 + 同框对比录屏 + 证据回填”**：

1. **补齐测试视频**：基于现成 `var/police_demo_kit/`，按需补充真实长监控 / 公开高点长流 / 脏监控副本 / 协同团队准备 4 机位自拍；
2. **真机跑通五条考题赛道（`REC-01` ~ `REC-05`）**：在本地 `Video Arts` 与竞品官方入口（**豆包 / DeepSeek 等**）上，**用同一段视频、一模一样的提示词**真实跑一遍并记录客观表现；
3. **产出无剪辑双屏对比录屏 & 证据台账**：留存双方界面操作、耗时、报错、幻觉瞎编 vs 证据跳帧全过程；
4. **把实测对比成果回填更新**进交互沙盘和汇报 PPT（替换现有的“模拟推演对照”）。

---

## 1. 绝对不可违背的四条红线（开始干活前先读死）

1. **凭证与仓库隐私红线**：
   - **严禁读取、打印、截图或外传**：`.env`、`var/secret.key`、`var/jwt.key`、`var/media.key`、`credentials/`、`oauth/`、任何真实 API Key 或鉴权 Header。
   - **禁止 `git add -A`**：仓库工作区当前存在其他并行特性分支的改动，提交或整理文件只动自己产出的范围，不碰无关源码和 `.gitignore` 规则。
2. **版权与数据集使用边界红线**（详见 [08-data-sourcing-plan.md](file:///Users/jameswang/Desktop/AIVideoPlatform/docs/general-video-agent/08-data-sourcing-plan.md)）：
   - **`DukeMTMC` 2019 年因隐私问题被彻底撤权，绝对禁止下载或引用！**
   - `UCF-Crime`、`VIRAT`、`RWF-2000`、`MOT17/20` 等均属 **`dev_research_only`（非商用科研授权）**：仅限内部研发/流程调试使用，**绝不允许作为商用准确率指标对外宣称**，对外正式对比录屏优先用 **`internal_real` + 自拍做脏素材 + `var/mock_scenarios/` 可控模拟靶场**。
   - 凡涉及社会面真实人脸或私家车号牌，对外展示/入录屏前必须实施**局部模糊脱敏**（注意保留实验用的虚拟测试牌或公共非涉密路牌/店招）。
3. **诚实汇报红线（违者直接出局）**：
   - **没有独立人工标注真值集（GT），禁止报“准确率 XX%”**。
   - 平台现阶段**严格定位为“事后离线文件深度取证与复核”**：**禁止**宣称支持“接公安实时摄像头毫秒弹窗报警”（`017` 在线底座代码未落地）。
   - 仓库已自证通用多模态向量（`omni_v1`）跨镜头行人区分度不足（余弦中位 `0.89–0.92`），**禁止**宣称“跨摄像头自动人脸/同一人追凶”，系统必须保持**只标「候选」、由民警点击确认/排除**。
   - 同台对比**禁止挑选偏袒素材或剪掉竞品正常回答**；对手报错/漏帧/胡编必须保留完整原始录屏，并写清 **视频 `SHA256` + 竞品入口名称/版本号 + 测试日期**。
4. **不泄漏核心工程底牌**：
   - 对外只展现可见的业务效果与交付形式（抗脏接片、零算力扫空、局部放大测尺、卡片记忆、人工拍板），不在面向客户材料里暴露内部提示词细节、模型选型组合策略与记忆淘汰源码规则。

---

## 2. 已交接的现成资产全清单（可直接复用，别重复造轮子）

### A. 方案文档与可视化工具（位于 `docs/product/`）

| 文件 | 作用 | 你接下来要怎么用 |
|---|---|---|
| [Video-Arts-九问百目-公安视频侦查Agent交流方案.pptx](file:///Users/jameswang/Desktop/AIVideoPlatform/docs/product/Video-Arts-%E4%B9%9D%E9%97%AE%E7%99%BE%E7%9B%AE-%E5%85%AC%E5%AE%89%E8%A7%86%E9%A2%91%E4%BE%A6%E6%9F%A5Agent%E4%BA%A4%E6%B5%81%E6%96%B9%E6%A1%88.pptx) | 最新 12 页华为浅色风交流版（含《我是刑警》1080p 剧照、7 大痛点地图、HGN 真 4 路实景、5 层靶场方案） | 跑出双屏实录后，视情况将真实录屏截图/对比结果回填进第 10、11 页 |
| [Video-Arts-场景模拟交互沙盘.html](file:///Users/jameswang/Desktop/AIVideoPlatform/docs/product/Video-Arts-%E5%9C%BA%E6%99%AF%E6%A8%A1%E6%8B%9F%E4%BA%A4%E4%BA%92%E6%B2%99%E7%9B%98.html) | 浏览器直开的交互式预演沙盘（内置 S1–S4 可点播靶场视频 & S5 一键复制工单 JSON） | 先用来理解演示节奏；后续将左侧“竞品模拟推演”替换成实测真记录 |
| [Video-Arts-录屏场景与外部采集指南.md](file:///Users/jameswang/Desktop/AIVideoPlatform/docs/product/Video-Arts-%E5%BD%95%E5%B1%8F%E5%9C%BA%E6%99%AF%E4%B8%8E%E5%A4%96%E9%83%A8%E9%87%87%E9%9B%86%E6%8C%87%E5%8D%97.md) | 详述“外行感知牛逼话术”、5 条录屏脚本卡点及结构化 JSON 工单 | 严格按里面 `REC-01` ~ `REC-05` 的提示词与镜头卡点执行录屏 |
| [generate_mock_surveillance.py](file:///Users/jameswang/Desktop/AIVideoPlatform/docs/product/generate_mock_surveillance.py) | 可控模拟监控视频生成器（默认输出 ~1MB 紧凑演练片，`--long-minutes 30` 可一键造半小时长片） | 缺 `30m` 空镜长监控或精准时间靶标时可直接跑它生成，真值在 `var/mock_scenarios/scenario_manifest.json` |
| [prepare_police_demo_kit.py](file:///Users/jameswang/Desktop/AIVideoPlatform/docs/product/prepare_police_demo_kit.py) | 本机分散素材归集与真图拼接衍生脚本 | 如新增素材进库，可参照它更新索引与做脏副本 |
| [公安脱敏测试借用承诺书.md](file:///Users/jameswang/Desktop/AIVideoPlatform/docs/product/%E5%85%AC%E5%AE%89%E8%84%B1%E6%95%8F%E6%B5%8B%E8%AF%95%E5%80%9F%E7%94%A8%E6%89%BF%E8%AF%BA%E4%B9%A6.md) | 单页离场可签的离线脱敏测试协议 | 配合后续真实业务盲测使用 |

### B. 已归位的开箱即测素材包（`var/police_demo_kit/`，全软链接聚合）

先读一遍索引 [KIT_README.md](file:///Users/jameswang/Desktop/AIVideoPlatform/var/police_demo_kit/KIT_README.md) 与结构化真值 [KIT_MANIFEST.json](file:///Users/jameswang/Desktop/AIVideoPlatform/var/police_demo_kit/KIT_MANIFEST.json)，目前 5 个考题目录均已填充好素材：

- `01_dirty_format_and_clock/`：10 种封装脏格式夹具（`avi`/`ts`/`mkv`/`flv`/`3gp`/`asf`/`vob`/`moov_end`）+ **真 HGN 画面人为降质 `360p 8fps` 并加 `+2m15s` 偏快水牌的 `hgn_pc2_dirty_360p_skew2m15s.mp4`**
- `02_false_premise_negative/`：`real_station_180s_normal.mp4`（真实站厅 `180s` 正常人流）+ `mock_hall_false_premise_60s.mp4`（模拟零翻越）+ `dev` 零售常流
- `03_30m_long_memory/`：`real_subway_1800s_pc1.mp4`（真实 `30 分钟` 站台 CCTV）+ `real_traffic_4k_901s.mp4`（`15 分钟` 交通）+ `real_road_traffic_456s.mp4` + `dev` 长偷窃（`2223s`）
- `04_multicam_4way_collab/`：**`4 路 × 30 分钟` 真实同步 `HGN` 机位** + `hgn_4cam_sync_45s_grid.mp4`（4 路同秒拼图）+ 软链接 `mock_shop_4cam/`（商铺 4 路含丢包、错表、阴性对照路）
- `05_micro_contact_and_ocr/`：`real_jilin_tonghua_43s.mp4`（`42.6s` 路口）+ `real_rail_crossing_184s_4k.mp4`（`diff=0` 基准片）+ `mock_micro_scrape_plate_30s.mp4`（`0.6s` 微碰 + 牌照 `苏F·K829A`）

> 另有仓库大素材总目参考：[测试视频库/README.md](file:///Users/jameswang/Desktop/%E6%B5%8B%E8%AF%95%E8%A7%86%E9%A2%91%E5%BA%93/README.md)、[03_深度推理评测集/README.md](file:///Users/jameswang/Desktop/%E6%B5%8B%E8%AF%95%E8%A7%86%E9%A2%91%E5%BA%93/03_%E6%B7%B1%E5%BA%A6%E6%8E%A8%E7%90%86%E8%AF%84%E6%B5%8B%E9%9B%86/README.md)、[DEMO-RUNBOOK-2026-11-02.md](file:///Users/jameswang/Desktop/AIVideoPlatform/docs/general-video-agent/DEMO-RUNBOOK-2026-11-02.md) 与 [10-data-acquisition-playbook.md](file:///Users/jameswang/Desktop/AIVideoPlatform/docs/general-video-agent/10-data-acquisition-playbook.md)。

---

## 3. 本机环境关键事实（少踩坑）

- **Python 虚拟环境**：`/Users/jameswang/Desktop/AIVideoPlatform/.venv/bin/python`（内置 `cv2`、`PIL`、`numpy`、`python-pptx`、`pytest` 等；系统全局 `python3` 未装三方库，请始终用 `.venv`）。
- **音视频写码注意**：本机**未安装**独立 `ffmpeg` / `ffprobe` / `node`；用 OpenCV `cv2.VideoWriter_fourcc(*'avc1')` 可直接硬编标准浏览器兼容的 H.264 `.mp4`；文档转图预览可用 `/opt/homebrew/bin/soffice` + `/opt/homebrew/bin/pdftoppm`。
- **本地平台服务**：当前已探测 `localhost:18898` 有服务端监听，入口 `http://127.0.0.1:18898/web/`（状态自检可访 `/api/agent/status`）。若遇鉴权/网关模型未连，切勿偷翻 key 文件，直接提示用户登录或检查配置状态。

---

## 4. 你的分步执行清单（Step-by-Step Playbook）

### Step 1：先体检我方平台，用 `var/police_demo_kit/` 跑通一轮基准摸底
不要上来就拿外面不知真假的视频瞎测，先拿已有靶场在 `Video Arts` 本地平台真实跑一遍（通过 UI 或 `/api/agent/chat` 正常业务入口）：
1. 确认 `http://127.0.0.1:18898/web/` 可打开，查看当前已激活模型档案（如遇到单模型降级返回 `partial`，如实记录不要强行洗白）；
2. 用 `var/police_demo_kit/` 下 `01`~`05` 每组至少选 1 组核心视频按对应 `frozen_prompts` 实跑并记录：
   - 端到端耗时、中间是否报错/重试、返回是否带截图与时间锚点、假前提是否真的被驳回；
   - `05` 组统计类问题连跑 2 遍确认是否 `diff=0`；
   - **`04` 组跑 4 路时重点盯防检查**：确认系统是否准确区分第 `1..4` 段不串台、是否识别时钟差异、是否如实将纯阴性路/未知路列明且绝不越权认人。
   - 如发现任何实跑 Bug（例如假前提早停白跑很久、多路某个边界失败），**先如实记进缺陷单**，绝不造假。

### Step 2：按缺口定向补充高质量真实素材（按 ROI 优先级）
如果 Step 1 中发现需要**更贴近公开可外播的高清街面视频**，按以下优先级补充，切忌无脑下 `10` 秒网红混剪：
1. **最高优先 · 真实长空镜常流 / `30` 分钟盲测视频（解决 REC-03 与 REC-01 外播授权）**：
   - 如需 `30` 分钟全长控制组压测，可先执行：
     ```bash
     /Users/jameswang/Desktop/AIVideoPlatform/.venv/bin/python docs/product/generate_mock_surveillance.py --long-minutes 30
     ```
   - 如需真实世界户外街景 `30` 分钟片，参考 `08-data-sourcing-plan.md` 公开交通 HLS 流或合法城市固定机位慢直播，**一刀不剪连录 `30 分钟`**（保留完整时间戳，仅限内部对比压测、勿二次打包公开分发）。
2. **高优先 · 真实高点俯拍带框带事件库（`dev` 研发对比用）**：
   - `var/datasets/virat/` 已有全套标注与单应矩阵；如需其 `37.67 GB` 原片，按 [10-data-acquisition-playbook.md](file:///Users/jameswang/Desktop/AIVideoPlatform/docs/general-video-agent/10-data-acquisition-playbook.md) §A 协助用户准备好协议邮件模板，等签完协议即拉取（注意严格归为 `dev`  tier）。
3. **王牌补充 · 输出“4 机位自拍做脏拍摄单”给人类团队**：
   - 由于网购/开源都拿不到**版权 100% 干净又符合中国商铺多路盯防逻辑**的视频，如现有 `HGN` 站台与商铺模拟还不够，请把 `docs/general-video-agent/10-data-acquisition-playbook.md` §B4 拍法细化成针对“商铺周边 4 手机俯拍 20 分钟 + 拿脚本给其中两路叠 `+2m15s / -40s` 错表水印并降成 `360p 8fps`”的可执行拍摄脚本交用户拍摄。

### Step 3：执行同片同题竞品对照测试 & 双屏录屏留存
针对每一个赛道（优先打透最具杀伤力的 **`REC-01 假前提`、`REC-02 微碰测距与重跑、`REC-03 30m 长片追问`、`REC-04 多路错表盯防`、`REC-05 脏格式导入`**）：
1. 建立保存目录 `var/police_demo_kit/benchmark_results/<YYYYMMDD>/`；
2. 对每一条录屏严格建一张元数据记录卡（JSON/Markdown）：
   - `track_id` (`REC-01`..`REC-05`)
   - `video_file` + **`sha256`（完整校验值）** + 时长/分辨率/编码
   - `frozen_prompts`（**两方输入完全一字不差**）
   - `competitor_entry`（如 `豆包网页端/桌面端 版本xxx`、`DeepSeek官网 版本xxx`，精确到年月日）
   - `our_entry`（`Video Arts 本地端口 18898 / 模型档案名 / git commit`）
3. **录屏与观察必填重点**：
   - **豆包 / DeepSeek 侧**：原样录下文件上传校验（是否拒收脏封装/大文件）、抽帧漏看 `≤1.5s` 瞬间、诱导假前提下是否编造时刻、同题重跑计数差异、多路同时丢入是否混线或上下文爆窗报错；
   - **Video Arts × 九问百目侧**：重点录出**业务体感**——① 拖入老格式秒级消化；② 假前提直接推翻与覆盖账本列表；③ 点击结论时间戳播放器**秒跳那一帧** + ROI 局部放大与 `gap` 尺子；④ 多轮追问秒命中书签；⑤ 多路列表上**明确标“候选”、人手点击「确认 / 排除误报」**。

### Step 4：结果回填沙盘与 PPT（用真证据替换模拟占位）
拿到真实测试结论与对照截图/录屏片段后：
1. 在 `var/police_demo_kit/benchmark_results/` 输出一份客观总结《双边盲测对比实录汇总.md》（严格区分哪些比赢了、哪些其实互有胜负甚至发现我方新短板）；
2. 更新 [Video-Arts-场景模拟交互沙盘.html](file:///Users/jameswang/Desktop/AIVideoPlatform/docs/product/Video-Arts-%E5%9C%BA%E6%99%AF%E6%A8%A1%E6%8B%9F%E4%BA%A4%E4%BA%92%E6%B2%99%E7%9B%98.html)：
   - 将左侧目前标注着 `模拟对照 · 待实录替换` 的推演框，升级为**真实跑出来的竞品原文截屏 / 真实录像对比块**（并加上实际评测日期与入口版本标注）；
3. 视实测进展同步微调 PPT 第 10/11 页（使用 `/Users/jameswang/.gemini/antigravity/brain/0535f9e7-7746-41b1-8608-5273cd0f2fdb/scratch/build_ppt.py` 重新生成，并用 LibreOffice + `pdftoppm` 逐页图审确认零错位后覆盖 [Video-Arts-九问百目-公安视频侦查Agent交流方案.pptx](file:///Users/jameswang/Desktop/AIVideoPlatform/docs/product/Video-Arts-%E4%B9%9D%E9%97%AE%E7%99%BE%E7%9B%AE-%E5%85%AC%E5%AE%89%E8%A7%86%E9%A2%91%E4%BE%A6%E6%9F%A5Agent%E4%BA%A4%E6%B5%81%E6%96%B9%E6%A1%88.pptx) 或输出 `v2` 版本）。

---

## 5. 你的工作完成验收标准（Definition of Done）

向用户汇报交卷前，请逐条自检下面 6 项是否全打勾：

- [ ] **基准留痕齐全**：每组对比测试都有 `原视频 SHA256 + 完整提示词 + 测试日期 + 双方入口版本` 台账，无“听说竞品不行”的口头断言。
- [ ] **真机五赛道跑通**：`var/police_demo_kit/` 五条核心赛道至少完成一轮端到端实跑，所有失败与降级原样记录进复盘文档，不瞒报。
- [ ] **双屏实录不偏颇**：竞品侧成功与失败画面均未恶意剪辑；若长视频 needle 题目竞品表现好，如实承认，把对比重心留在证据链、假前提拦截、确定性重跑 `diff=0` 与私有不出域上。
- [ ] **严守隐私与授权**：绝对没有在对外素材或报告里混入 `DukeMTMC`，没有拿 `UCF-Crime` 报商用指标，没有在任何日志/报告中泄露 API Key。
- [ ] **沙盘/PPT 已同步实证**：交互沙盘左侧推演替换成真实对照记录（并摘清模拟标签），PPT 相关页同步反映真实跑通水位。
- [ ] **问题直报无粉饰**：如果在实跑中抓出九问百目本身出现 `zoom` 错帧、耗时过长、假前提未早停或漏看问题，直接附上日志摘要与复现样本路径提给研发修补。
