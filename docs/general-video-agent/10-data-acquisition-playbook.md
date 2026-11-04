# 10 · 数据获取执行手册（VIRAT 申请 + 场地自拍）

> 目的：把"要数据"变成"这周就能拿到"。两条线并行——**A 线 VIRAT（公开但需签协议）**、
> **B 线 场地自拍（拿不到公开数据的 7 个场景只能靠它）**。
> 核查日期 2026-10-31。所有 URL 均为当日可达。

---

## A 线 · VIRAT 数据集

### A1. 先说结论（官网文档已过时）

官网 `docs/VIRAT_Video_Dataset_Download_Instruction_Release2.pdf` 还写着 2011 年的 **MIDAS 客户端**流程，
**MIDAS 早已停用**。当前真实情况（本次实测）：

- 数据托管在 **Kitware Data** 公共集合，**文件可直接下载**（HTTP 206，无需登录）；
- 但**使用受《VIRAT Video Dataset Protection Agreement》约束**——正确做法是**签署协议 + 邮件备案**，
  留下合规记录，然后下载。

### A2. 三个入口

| 用途 | URL |
|---|---|
| 协议 PDF（要签的） | `https://viratdata.org/resources/VIRAT-Video-Data-Set-Protection-Agreement-1-4-11.pdf` |
| 数据集（Release 2.0） | `https://data.kitware.com/#collection/56f56db28d777f753209ba9f/folder/56f57e748d777f753209bed6` |
| 联系邮箱 / 邮件列表 | `viratdata@public.kitware.com` ／ `http://public.kitware.com/mailman/listinfo/viratdata` |

### A3. 步骤（30 分钟能做完，等回信 1–3 个工作日）

1. **下载并签署协议**：打印 → 单位名称 + 签字人 + 职务 + 日期 + 盖章（如有）→ 扫描 PDF。
2. **发邮件**到 `viratdata@public.kitware.com`（模板见 A4），附签署件。
3. **同时订阅邮件列表**（可选，用于接收版本更新）。
4. 收到确认后，从 A2 的集合下载（或直接按 A5 的文件清单拉）。

### A4. 邮件模板（英文，直接可用）

```
Subject: VIRAT Video Dataset Protection Agreement — signed request (Your Organization)

Dear VIRAT team,

We are <单位英文名>, currently building an internal research prototype for
surveillance video analytics (event detection and scene understanding).

We would like to use the VIRAT Video Dataset Release 2.0 for non-commercial
research and internal evaluation.

Attached is the signed VIRAT Video Dataset Protection Agreement.

Intended use:
- internal algorithm development and evaluation only;
- no redistribution of the dataset or derived media;
- no attempt to extract privacy-sensitive information;
- results will be reported only in aggregate / anonymized form.

Signatory: <姓名>, <职务>, <单位>, <地址>
Contact: <邮箱>

We would appreciate confirmation and any download instructions.

Best regards,
<姓名>
```

> 如果是公司主体，建议用**公司邮箱**、写清法人主体；部分机构会要求单位盖章。

### A5. 数据清单与体积（实测）

| 目录 | 内容 | 体积 |
|---|---|---|
| `zipfiles/` | 11 个文件，`videos-00.zip` **14.16 GB** + `videos-01…` 若干（合计 **37.67 GB**） | 37.67 GB |
| `annotations-and-docs.zip` | 全部标注 + 官方文档 | **41 MB** |
| `homographies/` | 34 个文件（约 17 个场景 × txt+png），**3×3 单应矩阵 img→world** | 9 MB |
| `annotations/` | 987 个文件：`*.events.txt`、`*.objects.txt`、`*.mapping.txt` | 302 MB（解压后） |

**我已下载并存放在 `var/datasets/virat/` 的部分**（小文件，合规风险最低）：

```
var/datasets/virat/
├── annotations-and-docs.zip          # 39 MB 原始包
├── annotations/                      # 987 个标注文件
├── homographies/                     # 34 个单应文件（含 README）
└── docs/                             # 官方文档（含协议说明、格式说明）
```

**视频（37 GB）建议等协议签完再下**——它是"使用行为"，不是"浏览"。

### A6. 为什么 VIRAT 对我们价值最高

| VIRAT 提供 | 对应我们的缺口 |
|---|---|
| **固定机位 HD（屋顶俯拍）、8.5 小时、11 个室外场景** | 最接近"园区/道路/停车场"的真实视角（`00` G2/G7） |
| `objects.txt`：**逐帧目标框 + 轨迹 ID** | 跟踪器评测（ID 稳定性）、原语（滞留/越线/方向）的 GT |
| `events.txt`：**12 类事件 + 起止帧 + 事件框**（装货/卸货/开车门/上下车/搬运/奔跑/进出场所…） | 事件级定位评测；"Person carrying an object" ≈ 我们的 P11 `carry` |
| `homographies/`：**img→world 单应**（3×3，`[xw,yw,zw]'=H[x,y,1]'`） | **米制标定**——直接补 `perception/geometry.py` 的地面平面测量验证 |
| `mapping.txt`：事件↔目标** | 事件归因（是哪个人/哪辆车） |

> 注意：单应说明写着 "Roughly estimated"，用于**相对测量**可以，**不要当精密标定**；
> 我们的报告里要标注"标定来源与精度"（宪法 V）。

---

## B 线 · 场地自拍（7 个场景只能靠它）

### B1. 去哪拍：四个选项，按"拿到速度"排序

| 选项 | 场景 | 找谁 | 周期 | 成本 |
|---|---|---|---|---|
| **① 园区/写字楼地下车库** | 逆行、违停、临时停车 | 物业经理 / 园区运营方 | **3–7 天** | 0–2000 元（茶水/场地） |
| **② 产业园围栏/周界** | 闯入、徘徊、翻越 | 园区运营 / 保安公司 | **1–2 周** | 0–3000 元 |
| **③ 商场扶梯口** | 大件行李/婴儿车上扶梯 | 商场运营部（有时需商户配合） | **2–4 周** | 0–5000 元 |
| **④ 学校门口 / 地铁站** | 持械近景、闸机尾随、黄线滞留 | 教育局 / 轨道公司 | **1–3 个月** | 项目制 |

**备选（不用求人）**：

- **租场地**：驾校训练场、仓库、露天停车场，按小时 200–1000 元；适合拍"车辆逆行/停车/大件搬运"；
- **找安防工程商借点位**：他们有现成客户与点位，通常愿意配合做效果验证（还能顺带拿到真实流）；
- **自己园区**：如果公司在写字楼/园区，直接找物业谈，最快。

### B2. 沟通话术（3 句话，不要讲技术）

> "我们在做一套**视频值班助手**，帮物业/园区**自动发现异常**（比如车辆逆行、大件行李上扶梯、有人翻围栏），
> 减少保安盯屏。想借您一个点位**拍 2 小时测试素材**，不接您现有系统、不上传云端、不采集人脸。
> 拍完给您一份**脱敏分析报告**，如果有效，后面可以免费试用。"

要点：**不接系统、不上云、不采人脸、给回馈**。

### B3. 一页承诺书模板（可直接打印）

```
数 据 采 集 与 使 用 承 诺 书

甲方（场地提供方）：____________________
乙方（数据使用方）：____________________

一、采集范围
乙方于 ____年__月__日 在甲方 __________ 点位，使用自有设备拍摄测试视频，
仅覆盖 ____（通道/出入口/围栏/扶梯口），不涉及卫生间、更衣室等私密区域。

二、使用目的
仅用于乙方内部算法研发与测试，不用于任何商业宣传、不对外发布、不向第三方提供。

三、个人信息保护
1. 乙方不对画面中的人脸进行识别、比对或特征提取；
2. 入库前对可识别的人脸做模糊化处理；
3. 不采集音频，不记录车牌与人名的关联。

四、保存与删除
原始素材保存期不超过 90 天；甲方可随时要求乙方删除，乙方应在 5 个工作日内完成并书面确认。

五、回馈
乙方向甲方提供一份脱敏的测试分析报告（不含可识别个人信息）。

甲方（签字/盖章）：____________   日期：________
乙方（签字/盖章）：____________   日期：________
```

### B4. 拍摄 SOP（照着做，一次就能拍够）

| 项 | 要求 |
|---|---|
| **机位** | 高 3–4 m，俯角 15–30°，正对通道/出入口（不要斜 45° 以上，姿态难判） |
| **画质** | 1080p、25 fps、H.264、4 Mbps；关闭数码变焦与美颜 |
| **时长** | 每段 3–5 min；每个场景白天 10 段 + 夜间 5 段 |
| **标定** | 地面放 **1 m 标尺**（或用已知地砖尺寸）；另拍一张正俯视参照图 |
| **正样本** | 逆行 10 次、违停 10 次、大件上梯 10 次（找同事/志愿者配合） |
| **硬负样本** | 正常通行 10 段、工作人员 5 段、施工/保洁 5 段、结伴同行 5 段 |
| **记录** | 点位照片、朝向、焦距、天气、光照、相机型号 |
| **命名** | `site_scene_action_YYYYMMDD_HHMM.mp4`（如 `park_b1_wrongway_20261102_1430.mp4`） |

### B5. 采集后处理（半天）

1. **脱敏**：人脸模糊（`cv2` + 检测器）；车牌同样处理（如入镜）；
2. **入库**：`var/datasets/selfshot/<site>/<scene>/` + `manifest.jsonl`（点位/时间/天气/机位参数/许可）；
3. **标注**：用 `01-primitive-catalog.md` 的判据标"原语级"（滞留秒数/越线时刻/方向角），
   再标"事件级"（起止时间 + 是否真事件 + 分级）；
4. **双人 + 仲裁**，一致性 κ ≥0.7（`07` D2）。

### B6. 两周时间表

| 周 | 动作 | 产出 |
|---|---|---|
| W1 前半 | 联系 3 个候选场地（车库/围栏/扶梯）；发承诺书 | 至少 1 个确认 |
| W1 后半 | 踩点 + 定机位 + 试拍 1 段 | 机位参数确认 |
| W2 前半 | 正式拍摄（白天+夜间） | 每场景 15–30 段 |
| W2 后半 | 脱敏 + 入库 + 标注 + 抽检 | **GT v0 + 第一版 FA/24h** |

---

## C. 两条线的优先级

| 优先级 | 动作 | 为什么 |
|---|---|---|
| **P0（本周）** | VIRAT 协议签署 + 邮件；同时联系地下车库 | 一个解决"标注齐全"，一个解决"场景对口" |
| **P1（下周）** | 下载 VIRAT `annotations + homographies`（已下）+ 试拍 | 先把"米制测量 + 原语 GT"跑通 |
| **P2（两周内）** | 下载 VIRAT 视频（协议签完后） | 37 GB，用于跟踪/事件评测 |
| **P3（一个月）** | 商场扶梯口 / 学校门口 | 周期长，提前启动 |

---

## D. 一条合规提醒

- VIRAT 协议的核心要求是"**不得从数据中提取隐私敏感信息**"；我们的用法（检测/跟踪/事件）符合，
  但**不要**在上面做人脸识别或身份关联实验；
- 自拍素材的承诺书要**留档**；人脸模糊要在**入库前**完成，不是入库后。
