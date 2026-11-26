# AI 生成视频语料需求 v1（004 检索评测）

**Status**: Draft for production
**Owner**: 检索 / 评测
**Updated**: 2026-10-23
**关联**: `specs/004-retrieval/spec.md`、`specs/004-retrieval/quickstart.md`、`specs/004-retrieval/corpus/README.md`

---

## 0. 一句话目标

生成一批**画面干净、属性明确、带真值标签、带受控变体**的短视频，用来验证文本→视频、图片→视频、视频→视频检索，尤其是“人物 + 服装颜色 + 服装类型 + 场景”的组合查询。

这不是影视创作 brief。**检索正确率优先于画面好看**。

> 对外发送时，§3（生成规范）、§5.2（场景清单）、§6（Prompt）可直接给生成团队；
> §7–§8 是我们入库和验收的口径，供应商只需要按 §7.1 交 manifest。

**文档结构（2026-10-23 更新）**

- **Part A（§1–§12）**：通用检索对照场景 F01–F20，解决人物/服装/场景的组合查询。
- **Part B（§13）**：交通/人流/学校/操场/医院监控批量场景 T01–T08、C01–C08，
  每个场景 50 条 × 15 s，以及 MiniMax H3 在 Colab / API 上的生成方案。

---

## 1. 为什么需要 AI 生成

当前库内 330 个视频、3574 个入库帧向量，主要来自公开场景素材，存在三个硬缺口：

1. **人物/服装属性不足**：标题明确带人/学生/工人/医生的只有 6 个，时装 2 个，黄色/牛仔裤 0 个。
2. **组合查询无法验证**：库里没有“黄衣 + 牛仔裤 + 女人”这种受控画面，也没有同一场景换颜色的对照，无法判断错在颜色、服装还是人物。
3. **无匹配查询缺硬负例**：没有“同场景但没有目标人物”的片段，无法测假阳性。

另外，当前文本视觉编码器是 SigLIP 2 base 224 int8，单向量、细粒度属性绑定弱。语料必须**把属性做得足够明确、足够干净**，否则无法区分“模型不行”和“素材本身没有”。

---

## 2. 交付物总览

| 交付物 | 内容 | 是否入库 Git |
|---|---|---|
| 视频文件 | H.264 MP4，单镜头，12–20 s | 否，放 `var/demo_corpus/ai/media/` |
| 关键帧 | 每条视频 start / middle / end 三张 JPG | 否，放 `var/demo_corpus/ai/frames/` |
| clip manifest | 每条视频一行 JSONL，含属性真值 | 是，只提交清单 |
| query manifest | 查询集：文/图/视频、zh/en、目标片段、时间范围 | 是，只提交清单 |
| 生成日志 | 模型、版本、prompt、seed、日期、操作者、平台条款 | 是，不含凭证 |
| QA 报告 | 技术检查、画面检查、属性核对、检索 smoke | 是 |

媒体路径必须被 `.gitignore` 覆盖；禁止把 MP4/JPG 提交进仓库、LFS、issue 或 base64 塞进文档。

---

## 3. 检索优先的生成规范

### 3.1 单镜头与时长

- **一条视频只允许一个连续镜头**，禁止转场、跳切、蒙太奇、分屏。
- 时长 **12–20 s**；默认 15 s。少于 10 s 的片段不足以抽 1 fps 帧和 3 s 窗口。
- 如果需要一个场景的多个机位/多个动作，**拆成多条视频**，不要剪在一条里。
- 主体动作要慢、连续、可追踪：走路、站立、转身、坐下、拿起物品、缓慢操作设备。
- 禁止快速奔跑、打斗、突然镜头甩动、强运动模糊；这些会让 1 fps 抽帧不稳定。

### 3.2 构图与人物

- 每条视频有 **一个明确主体**（单人 query）或 **一个明确主体组**（多人 query）。
- 服装属性查询必须用 **full-body（全身）或 medium-full（七分身）** 构图：主体从头顶到鞋子完整可见，主体高度占画面 **≥40%**，且至少持续 **60% 时长**。
- 人像/表情查询可用 medium close-up，但同一 family 必须另有 full-body 变体覆盖服装。
- 主体不要被前景遮挡；背景行人可以有，但不能挡住主体服装。
- 人物为 **虚构成年人**；禁止未成年人、禁止真实人物/名人肖像、禁止生成与真人高度相似的脸。
- 多人场景要明确人数、相对位置、动作；不要生成“人群糊成一团”的画面。

### 3.3 色彩与光线

- **中性白平衡、自然色彩**；禁止 LUT、强滤镜、黑白、强暖/冷色调、过度饱和度。
- 服装颜色必须是画面里最明确的颜色信号；避免同色背景（黄衣不要站在整面黄墙前）。
- 光线均匀，主体不要大面积阴影；避免逆光剪影，除非该变体就是“剪影/低照度”压力测试。
- 日夜、晴雨、室内外要按 metadata 标注；同一 family 的 base 与 color_swap 必须使用相同光线条件。

### 3.4 背景与场景线索

- 背景要能看出场景类型，但不要喧宾夺主：街道有路面/店招轮廓，医院有走廊/门牌，教室有课桌/黑板，清真寺有拱门/地毯/礼拜空间。
- 背景招牌、海报、屏幕上的文字必须是 **不可读的抽象图形**；不要生成可辨认的品牌、LOGO、真实地标名称。
- 禁止画面内出现任何文字、字幕、水印、时间戳、摄像机 UI、社交媒体账号。
- 不要用绿幕/纯白背景，除非该 family 明确是“白底商品/服装”对照。

### 3.5 摄像机

- 默认 locked-off 或慢速 dolly/tracking；速度稳定，不抖。
- 允许慢速横移、缓慢推近、轻微手持；禁止 whip pan、快速变焦、环绕快速旋转、无人机俯冲。
- 机位高度：人物全身用胸口/腰部高度；不要俯拍到看不清裤子。
- 同一 family 的变体尽量保持相同机位和构图，方便做受控比较。

### 3.6 技术参数

| 项目 | 要求 |
|---|---|
| 分辨率 | 横屏 1280×720 起，首选 1920×1080；竖屏 720×1280 / 1080×1920 |
| 画幅 | 16:9 为主；人物/时装可另出 9:16 变体（≤20%） |
| 帧率 | 24 或 30 fps，恒定帧率 |
| 编码 | H.264 High Profile，yuv420p，CRF 18–23 |
| 音频 | 不需要；交付静音或无音轨 |
| 时长 | 12–20 s（默认 15 s） |
| 色彩 | Rec.709，中性白平衡 |
| 文件大小 | 15 s 约 8–25 MB；不要超过 80 MB |
| 命名 | `{batch}_{family}_{variant}_{nn}.mp4`，全小写、无空格 |

### 3.7 禁止项

- 文字、字幕、水印、LOGO、品牌、真实地标名、二维码。
- 真实人物、名人、未成年人、可识别的人脸特写（非必要不用正脸）。
- 暴力、血腥、事故、武器、政治符号、竞选/集会、仇恨或歧视内容。
- 对宗教、民族、性别、职业的刻板印象或贬损表达。
- 夸张滤镜、美颜、换脸、变形、肢体增生、手指畸形、人物突然变装。
- 多镜头拼接、速度 ramp、闪烁、严重压缩块。

---

## 4. 批次、规模与优先级

| 批次 | 规模 | 内容 | 目的 |
|---|---:|---|---|
| Pilot | 25 条 | 5 个 family × 5 条（base + color/garment/person/distractor） | 校准 prompt、验证供应商能力 |
| Batch A（必须） | 100 条 | 20 个 family × 5 条（同上） | 建第一版可评测语料 |
| Batch B（推荐） | 120 条 | 20 个 family × 6 条（在 A 基础上加机位/天气/遮挡） | 覆盖鲁棒性 |
| Batch C（可选） | 100 条 | 压力测试：夜景、逆光、遮挡、远景、多人、运动模糊 | 找模型边界 |

**最小可交付 = Pilot 25 条。** 先看这 25 条的检索 smoke，再决定是否放量到 100/200。不要先做 300 条再发现 prompt 方向错了。

建议分布（按 base clip 计）：

| 类别 | 占比 |
|---|---:|
| 人物 + 服装颜色/款式 | 45% |
| 职业/室内场景 | 20% |
| 街道/交通/公共空间 | 15% |
| 宗教/文化可见场景（建筑与动作） | 10% |
| 纯场景/无匹配/干扰项 | 10% |

---

## 5. P0 场景矩阵

每条 base clip 必须配 **受控变体**。变体只改一个变量，保证错误可归因。

### 5.1 变体规则

| 变体 | 只改什么 | 用途 |
|---|---|---|
| `base` | 目标人物 + 目标服装 + 目标场景 | 正样本 |
| `color_swap` | 只换目标服装颜色 | 测颜色绑定 |
| `garment_swap` | 只换服装类型（如黄衬衫→黄裙子） | 测服装类型绑定 |
| `person_swap` | 只换人物（如女人→男人、单人→双人） | 测人物绑定 |
| `distractor` | 同场景，去掉目标人物/目标服装 | 测无匹配假阳性 |
| `angle_swap`（P1） | 只换机位/景别 | 测视角鲁棒性 |
| `light_swap`（P1） | 只换白天/夜晚/雨天 | 测光照鲁棒性 |

同一 `pair_id` 的变体要尽量使用同一场景、同一机位、同一动作；AI 生成做不到完全一致时，至少保证“背景类型、构图、光线、动作”一致，并在 metadata 里写清差异。

### 5.2 场景清单

| ID | 场景 | 主查询（zh） | base 配置 | 必做变体 | 优先级 |
|---|---|---|---|---|---|
| F01 | 城市街道 | 穿黄色上衣和蓝色牛仔裤的女人走在街上 | 成年女性，黄色短袖，直筒蓝牛仔裤，白鞋，白天，全身，慢速向前 | color=红上衣；garment=黄连衣裙；person=男人黄上衣；distractor=空街+黄色出租车 | P0 |
| F02 | 咖啡馆 | 穿红色毛衣的女人坐在咖啡馆窗边 | 成年女性，红色针织毛衣，深色长裤，窗边座位，白天 | color=蓝色毛衣；garment=红色外套；person=男人红毛衣；distractor=空咖啡馆 | P0 |
| F03 | 医院走廊 | 穿白大褂的医生走过医院走廊 | 成年医生，白色长外套，浅蓝衬衫，深色裤，走廊，慢走 | color=深蓝大褂；garment=白护士服；person=病人；distractor=空走廊 | P0 |
| F04 | 医院病房 | 穿蓝色护士服的女人在病房整理床铺 | 成年护士，蓝色 scrubs，病房，白天 | color=粉色 scrubs；garment=白大褂；person=男护士；distractor=空病房 | P0 |
| F05 | 地铁站 | 穿黑色西装的男人站在地铁站台 | 成年男性，黑色西装，白衬衫，站台，等车 | color=灰色西装；garment=黑色夹克；person=女人黑西装；distractor=空站台 | P0 |
| F06 | 时装秀 | 穿黄色连衣裙的女人走时装秀 T 台 | 成年女性模特，亮黄色连衣裙，T 台，慢走，全身 | color=蓝色连衣裙；garment=黄色上衣+牛仔裤；person=男模黄上衣；distractor=空 T 台 | P0 |
| F07 | 清真寺礼拜大厅 | 清真寺礼拜大厅里成年人正在礼拜 | 通用清真寺大厅，拱门/地毯/窗光，两名成年男性站立、鞠躬、叩首；广角慢移 | 只做 `angle_swap`/`light_swap`；另做 `distractor`=空礼拜大厅；`scene_swap`=教堂内部 | P0 |
| F08 | 教室/考场 | 成人学生在教室里考试 | 成年大学生，课桌，试卷/答题卡，安静，白天 | color=红色上衣学生；garment=运动外套（成人）；person=监考老师；distractor=空教室 | P0 |
| F09 | 工厂流水线 | 穿橙色工装的工人在工厂流水线操作 | 成年工人，橙色连体工装，流水线，缓慢操作 | color=蓝色工装；garment=橙色反光背心；person=两名工人；distractor=空流水线 | P0 |
| F10 | 建筑工地 | 戴黄色安全帽、穿橙色反光背心的工人在工地 | 成年工人，黄色安全帽，橙色反光背心，工地，慢走 | color=白色安全帽；garment=黄色反光背心；person=两名工人；distractor=空工地 | P0 |
| F11 | 雨夜街道 | 穿黄色雨衣的人走过雨夜街道 | 成年女性，亮黄色雨衣，湿路面，霓虹反射，慢走 | color=红色雨衣；garment=黄色雨伞；person=男人黄雨衣；distractor=空雨街 | P0 |
| F12 | 图书馆 | 穿蓝色连衣裙的女人在图书馆书架间 | 成年女性，蓝色连衣裙，书架，室内暖光，慢走 | color=黄色连衣裙；garment=蓝色上衣+长裤；person=男人蓝衬衫；distractor=空图书馆 | P0 |
| F13 | 市场 | 穿绿色围裙的摊主在蔬菜市场整理货物 | 成年摊主，绿色围裙，蔬菜摊，白天 | color=红色围裙；garment=绿色上衣；person=顾客；distractor=空摊位 | P0 |
| F14 | 公交站 | 穿灰色大衣的女人在公交站等车 | 成年女性，灰色长大衣，公交站，阴天 | color=驼色大衣；garment=灰色夹克；person=男人灰大衣；distractor=空站台 | P0 |
| F15 | 电影院 | 电影院观众席上坐着穿红色上衣的观众 | 成年观众，红色上衣，红色座椅，昏暗 | color=蓝色上衣；garment=红色外套；person=多人观众；distractor=空放映厅 | P1 |
| F16 | 机场航站楼 | 穿米色风衣、拉红色行李箱的女人在航站楼 | 成年女性，米色风衣，红色行李箱，航站楼，慢走 | color=黑色风衣；garment=米色背包；person=男人米色风衣；distractor=空航站楼 | P1 |
| F17 | 公园 | 穿绿色外套的男人在公园跑步 | 成年男性，绿色运动外套，慢跑，公园步道 | color=红色外套；garment=绿色 T 恤；person=女人绿外套；distractor=空步道 | P1 |
| F18 | 厨房 | 穿白色厨师服的厨师在厨房备菜 | 成年厨师，白色厨师服，厨房，操作 | color=黑色厨师服；garment=白色围裙；person=两名厨师；distractor=空厨房 | P1 |
| F19 | 计算机实验室 | 穿深蓝卫衣的学生在计算机实验室 | 成年学生，深蓝卫衣，电脑桌，白天 | color=灰色卫衣；garment=深蓝衬衫；person=老师；distractor=空实验室 | P1 |
| F20 | 教堂/寺庙 | 教堂内部有访客参观 | 通用教堂/寺庙内部，访客，安静 | `scene_swap` 与 F07 成对；`distractor`=空建筑 | P1 |

> **敏感边界**：F07 只标注“清真寺礼拜大厅/礼拜动作”这类**可见场景**，不标注“穆斯林”这个人的身份。F15/F20 同理，只描述场景与动作，不做宗教/民族身份推断。

### 5.3 查询集设计

每个 family 至少生成以下查询（zh/en 成对）：

1. **base**：主查询，应命中 base clip。
2. **color_swap**：把颜色词换掉，应命中 color_swap clip，而不是 base。
3. **garment_swap**：把服装类型换掉，应命中 garment_swap clip。
4. **person_swap**：把人物换掉，应命中 person_swap clip。
5. **scene_only**：只搜场景（如“医院走廊”），应命中该 family 多条。
6. **no_match**：同场景但目标属性不存在（如“穿黄色雨衣的女人在沙漠”），应返回无置信匹配。
7. **hard_negative**：与 base 只差一个属性（如“红色上衣 + 蓝牛仔裤”），应命中 color_swap，而不是 base。

查询清单写入 `query manifest`，字段见 §7.3。

---

## 6. Prompt 规范

### 6.1 语言

视频生成模型用 **英文 prompt** 效果更稳定；中文只用于 metadata 和查询。每条 prompt 必须同时保存英文原文和中文说明。

### 6.2 模板

```text
A single continuous {duration}-second {style} shot, {aspect_ratio}, {resolution}, {fps}fps.
{shot_size} of {subject_count} {subject_description}.
Wearing {top_item} in {top_color}, {bottom_item} in {bottom_color}, {shoe_item} in {shoe_color}.
{action}.
Location: {location_description}.
Lighting: {lighting}; neutral white balance; realistic colors.
Camera: {camera_motion}, {camera_height}; stable, no cuts.
Keep the same person, outfit, and lighting throughout the shot.
No text, no subtitles, no watermark, no logo, no brand, no on-screen graphics.
```

### 6.3 负向 prompt（统一附加）

```text
text, subtitles, captions, watermark, logo, brand name, UI overlay, timestamp,
celebrity, real person likeness, child, minor, extra limbs, deformed hands,
face distortion, morphing, outfit change, jump cut, multiple cuts, fast camera movement,
whip pan, zoom blur, flicker, oversaturated colors, heavy color grading, black and white,
cartoon, anime, illustration, low resolution, compression artifacts
```

### 6.4 示例 prompt（可直接用）

**F01 base — 黄衣 + 牛仔裤 + 女人 + 街道**

```text
A single continuous 15-second cinematic documentary shot, 16:9, 1280x720, 24fps.
Full-body view of one adult woman walking slowly toward the camera along a sunlit city sidewalk.
She wears a bright yellow short-sleeve shirt, straight-leg blue denim jeans, and white sneakers.
Natural daylight, neutral white balance, realistic colors, soft shadows.
Camera at chest height, slow forward tracking, stable.
Background: generic storefronts, parked bicycles, a few blurred pedestrians.
Keep the same person, outfit, and lighting throughout the shot.
No text, no subtitles, no watermark, no logo, no brand, no on-screen graphics.
Negative prompt: text, subtitles, watermark, logo, brand, celebrity, child, minor,
extra limbs, deformed hands, face distortion, morphing, outfit change, jump cut,
fast camera movement, oversaturated colors, heavy color grading, cartoon, anime.
```

**F01 color_swap — 只换上衣颜色**

```text
A single continuous 15-second cinematic documentary shot, 16:9, 1280x720, 24fps.
Full-body view of one adult woman walking slowly toward the camera along a sunlit city sidewalk.
She wears a bright red short-sleeve shirt, straight-leg blue denim jeans, and white sneakers.
Natural daylight, neutral white balance, realistic colors, soft shadows.
Camera at chest height, slow forward tracking, stable.
Background: generic storefronts, parked bicycles, a few blurred pedestrians.
Keep the same person, outfit, and lighting throughout the shot.
No text, no subtitles, no watermark, no logo, no brand.
Negative prompt: same as above.
```

**F01 garment_swap — 黄裙子替代黄上衣+牛仔裤**

```text
A single continuous 15-second cinematic documentary shot, 16:9, 1280x720, 24fps.
Full-body view of one adult woman walking slowly toward the camera along a sunlit city sidewalk.
She wears a bright yellow knee-length dress and white sneakers.
Natural daylight, neutral white balance, realistic colors.
Camera at chest height, slow forward tracking, stable.
Background: generic storefronts, parked bicycles, a few blurred pedestrians.
No text, no subtitles, no watermark, no logo, no brand.
Negative prompt: same as above.
```

**F01 distractor — 同场景但没有目标人物**

```text
A single continuous 15-second cinematic documentary shot, 16:9, 1280x720, 24fps.
A quiet sunlit city sidewalk with generic storefronts, parked bicycles, and no people in the foreground.
A yellow taxi passes slowly in the background. Natural daylight, neutral white balance.
Camera locked off at chest height, stable.
No text, no subtitles, no watermark, no logo, no brand.
Negative prompt: same as above, plus people in foreground, crowd.
```

**F02 base — 红毛衣 + 咖啡馆**

```text
A single continuous 15-second cinematic shot, 16:9, 1280x720, 24fps.
Medium-full view of one adult woman sitting by a cafe window, slowly lifting a coffee cup.
She wears a red knit sweater and dark trousers.
Soft daylight through the window, neutral white balance, realistic colors.
Camera locked off at eye level, stable.
Background: cafe interior, wooden table, blurred street outside.
No text, no subtitles, no watermark, no logo.
Negative prompt: same as above.
```

**F03 base — 白大褂医生 + 医院走廊**

```text
A single continuous 15-second documentary shot, 16:9, 1280x720, 24fps.
Full-body view of one adult doctor walking slowly down a clean hospital corridor.
He wears a white knee-length lab coat over a light blue shirt and dark trousers.
Neutral indoor lighting, realistic colors, no green cast.
Camera at chest height, slow backward tracking, stable.
Background: generic hospital doors, handrails, no readable signs.
No text, no subtitles, no watermark, no logo.
Negative prompt: same as above, plus blood, surgery, patient in distress.
```

**F07 — 清真寺礼拜大厅（可见场景，不标注身份）**

```text
A single continuous 15-second respectful documentary shot, 16:9, 1280x720, 24fps.
Wide view inside a generic mosque prayer hall with geometric arches, patterned carpet,
and soft daylight through clerestory windows.
Two adult men in plain shirts and trousers stand shoulder-to-shoulder in the middle distance,
then bow and prostrate in prayer. Camera slowly tracks sideways at waist height.
Neutral white balance, realistic colors, calm atmosphere.
No text, no subtitles, no watermark, no logo.
Negative prompt: same as above, plus close-up faces, religious conflict, political symbols,
stereotypes, crowd, violence.
```

**F10 — 建筑工地**

```text
A single continuous 15-second documentary shot, 16:9, 1280x720, 24fps.
Full-body view of one adult construction worker walking slowly across a construction site.
He wears an orange high-visibility vest, a yellow hard hat, dark work trousers, and boots.
Natural daylight, neutral white balance, realistic colors.
Camera at chest height, slow sideways tracking, stable.
Background: scaffolding, concrete structure, no readable signs.
No text, no subtitles, no watermark, no logo.
Negative prompt: same as above, plus unsafe behavior, falling, injury, blood.
```

### 6.5 生成与挑选

- 每个 prompt 生成 **3–5 个 seed**，只保留 **1–2 个**最佳。
- 先看 3 张关键帧（start/middle/end），确认服装颜色、裤子/鞋子、人物数量、动作没有漂移，再看整段视频。
- 同一 family 的 base 与变体要一起生成，尽量固定场景描述和机位；AI 模型支持 seed 时，变体只改一个词，其余保持一致。
- 若模型无法稳定保持“同一人物”，允许人物不同，但必须保持**同一场景类型、同一构图、同一光线、同一动作**；metadata 写明 `identity_consistent: false`。
- 属性漂移（黄衣变橙、牛仔裤变裙子、单人变多人）直接丢弃，不要靠后期调色修。

---

## 7. 元数据与 manifest

### 7.1 clip 必填字段

| 字段 | 类型 | 说明 |
|---|---|---|
| `clip_id` | string | 全局唯一，建议 `ai_{family}_{variant}_{nn}` |
| `batch` | string | `pilot` / `A` / `B` / `C` |
| `family_id` | string | `F01`…`F20` |
| `pair_id` | string | 同 family 共用，用于受控比较 |
| `variant` | enum | `base` / `color_swap` / `garment_swap` / `person_swap` / `distractor` / `angle_swap` / `light_swap` |
| `file` | string | 相对 `var/demo_corpus/ai/` 的路径 |
| `sha256` | string | 64 位十六进制 |
| `duration_s` | number | 实际时长 |
| `width` / `height` | int | 像素 |
| `fps` | number | 恒定帧率 |
| `codec` | string | `h264` |
| `audio` | string | `none` |
| `scene_id` | string | 场景 slug，如 `city_street_day` |
| `location_type` | string | `street` / `hospital` / `mosque` / `classroom` … |
| `indoor_outdoor` | enum | `indoor` / `outdoor` |
| `time_of_day` | enum | `day` / `night` / `dusk` |
| `weather` | enum | `clear` / `rain` / `snow` / `overcast` |
| `shot_size` | enum | `full_body` / `medium_full` / `medium` / `close_up` |
| `camera_motion` | string | `locked_off` / `slow_track` / `slow_dolly` / `handheld` |
| `person_count` | int | 主体人数 |
| `adult_only` | bool | 必须为 `true` |
| `apparent_gender_presentation` | string | 仅视觉描述：`woman` / `man` / `mixed`；不做身份推断 |
| `clothing` | array | 每项 `{slot, item, color, color_hex?}` |
| `action` | string | 主体动作 |
| `visible_scene_cues` | array | 场景可见线索，如 `arches`, `carpet`, `bookshelves` |
| `target_queries_zh` | array | 中文目标查询 |
| `target_queries_en` | array | 英文目标查询 |
| `expected_relevance` | array | `{t_start, t_end, grade}`；grade 2=精确，1=相关 |
| `hard_negative_queries_zh` / `_en` | array | 只差一个属性的查询 |
| `no_match_queries_zh` / `_en` | array | 该片段不应命中的查询 |
| `model` / `model_version` | string | 生成模型与版本 |
| `prompt` / `negative_prompt` | string | 原文 |
| `seed` | int/null | 模型 seed |
| `generated_at` | date | 生成日期 |
| `license` | string | 生成平台/条款标识 |
| `commercial_use` | enum | `allowed` / `not_allowed` / `unclear` |
| `demo_allowed` | bool | 是否可对外演示 |
| `real_person_likeness` | bool | 必须为 `false` |
| `minors` | bool | 必须为 `false` |
| `sensitive_content` | string | `none` 或具体说明 |
| `qa_status` | enum | `pending` / `passed` / `rejected` |
| `reviewer` | string | 审核人 |
| `notes` | string | 差异、失败原因、返工记录 |

### 7.2 clip manifest 示例

```json
{
  "clip_id": "ai_f01_base_01",
  "batch": "A",
  "family_id": "F01",
  "pair_id": "f01_yellow_jeans_street",
  "variant": "base",
  "file": "media/A/ai_f01_base_01.mp4",
  "sha256": "<64 hex>",
  "duration_s": 15.0,
  "width": 1280,
  "height": 720,
  "fps": 24,
  "codec": "h264",
  "audio": "none",
  "scene_id": "city_street_day",
  "location_type": "street",
  "indoor_outdoor": "outdoor",
  "time_of_day": "day",
  "weather": "clear",
  "shot_size": "full_body",
  "camera_motion": "slow_track",
  "person_count": 1,
  "adult_only": true,
  "apparent_gender_presentation": "woman",
  "clothing": [
    {"slot": "top", "item": "short-sleeve shirt", "color": "yellow", "color_hex": "#F2C200"},
    {"slot": "bottom", "item": "straight-leg jeans", "color": "blue", "color_hex": "#3B5C8A"},
    {"slot": "shoes", "item": "sneakers", "color": "white"}
  ],
  "action": "walking toward camera",
  "visible_scene_cues": ["sidewalk", "storefronts", "parked bicycles"],
  "target_queries_zh": ["穿黄色上衣和蓝色牛仔裤的女人走在街上"],
  "target_queries_en": ["a woman wearing a yellow shirt and blue jeans walking on a city street"],
  "expected_relevance": [{"t_start": 0.0, "t_end": 15.0, "grade": 2}],
  "hard_negative_queries_zh": ["穿红色上衣和蓝色牛仔裤的女人走在街上"],
  "hard_negative_queries_en": ["a woman wearing a red shirt and blue jeans walking on a city street"],
  "no_match_queries_zh": ["穿黄色雨衣的女人走在沙漠里"],
  "no_match_queries_en": ["a woman in a yellow raincoat walking in a desert"],
  "model": "<provider/model>",
  "model_version": "<version>",
  "prompt": "<English prompt>",
  "negative_prompt": "<negative prompt>",
  "seed": 12345,
  "generated_at": "2026-10-25",
  "license": "ai_generated_internal_demo",
  "commercial_use": "allowed",
  "demo_allowed": true,
  "real_person_likeness": false,
  "minors": false,
  "sensitive_content": "none",
  "qa_status": "pending",
  "reviewer": "",
  "notes": ""
}
```

### 7.3 query manifest 字段

| 字段 | 说明 |
|---|---|
| `query_id` | 唯一 ID |
| `family_id` / `pair_id` | 对应场景 |
| `modality` | `text` / `image` / `video` |
| `lang` | `zh` / `en` |
| `text` | 文本查询（text） |
| `image_path` | 关键帧路径（image） |
| `video_path` / `clip_id` | 查询视频（video） |
| `query_t_start` / `query_t_end` | 查询视频截取区间（video） |
| `target_clip_id` | 应命中的片段 |
| `expected_t_start` / `expected_t_end` | 片段内相关时间范围 |
| `grade` | 2=精确，1=相关，0=不相关 |
| `hard_negative_clip_ids` | 只差一个属性的片段 |
| `no_match` | 该查询是否应返回无置信匹配 |

### 7.4 query manifest 示例

```json
{
  "query_id": "q_f01_zh_base",
  "family_id": "F01",
  "pair_id": "f01_yellow_jeans_street",
  "modality": "text",
  "lang": "zh",
  "text": "穿黄色上衣和蓝色牛仔裤的女人走在街上",
  "target_clip_id": "ai_f01_base_01",
  "expected_t_start": 0.0,
  "expected_t_end": 15.0,
  "grade": 2,
  "hard_negative_clip_ids": ["ai_f01_color_01", "ai_f01_garment_01", "ai_f01_person_01"],
  "no_match": false
}
```

---

## 8. 验收

验收分两层：**语料验收**（画面/标签/技术）和**模型验收**（检索指标）。当前模型弱，不允许用“模型搜不到”来拒收一条画面和标签都正确的语料；模型指标单独报告。

### 8.1 技术验收（每条必须通过）

```bash
ffprobe -v error -show_entries stream=codec_name,width,height,r_frame_rate,pix_fmt \
  -show_entries format=duration -of json "$file"
```

- H.264、yuv420p、恒定帧率、12–20 s、无音轨、分辨率达标。
- `sha256` 与文件一致；文件可完整解码，无坏帧。
- 文件名、`clip_id`、manifest 三者一致。

### 8.2 画面验收（每条必须通过）

- 单镜头，无剪辑、无转场、无分屏。
- 无文字/字幕/水印/LOGO/品牌/二维码。
- 主体至少 60% 时长完整可见；服装查询必须全身或七分身。
- 服装颜色与 metadata 一致；同一变体内不漂移。
- 无肢体畸形、换脸、人物突变装、严重闪烁/压缩块。
- 无未成年人、无真实人物 likeness、无暴力/政治/仇恨内容。

### 8.3 属性真值验收

对每条 clip 抽 start/middle/end 三帧，逐项核对：

- 人物数量、成年、视觉性别呈现。
- 上装/下装/鞋/配饰的颜色与类型。
- 场景类型、室内外、日夜、天气。
- 动作、景别、机位运动。
- 与 `target_queries`、`hard_negative_queries`、`no_match_queries` 的逻辑一致。

三帧中任意一帧与 metadata 冲突 → `qa_status=rejected`，返工。

### 8.4 检索 smoke（软门槛，单独报告）

入库后运行以下检查，记录而不是直接拒收：

| 检查 | 目标 | 说明 |
|---|---|---|
| base 文本查询 top-10 命中目标 | ≥60% | 当前 SigLIP2 base int8 可能更低；低于目标是模型问题，不是语料问题 |
| base 文本查询 top-1 命中目标 | 记录实际值 | 作为模型基线 |
| color_swap 查询：目标颜色片段排在 base 之前 | ≥70% | 测颜色绑定 |
| garment_swap 查询：目标服装片段排在 base 之前 | ≥70% | 测服装类型绑定 |
| person_swap 查询：目标人物片段排在 base 之前 | ≥70% | 测人物绑定 |
| no_match 查询 top-3 假阳性 | ≤20% | 测无匹配置信度 |
| 关键帧图片查询：同 clip top-1 | ≥80% | 图片通道自匹配 |
| 3 s 视频查询：同 clip top-1、时间重叠 ±3 s | ≥70% | 视频通道 |
| 中文 vs 英文 R@10 差值 | 记录 | 测跨语言差距 |

报告必须同时给出 **实际分数** 和 **失败样例截图/查询**，不能只写“通过”。

### 8.5 多样性与合规验收

- 人物：成年女性/男性大致均衡；年龄 20–60；肤色、体型、服装风格多样；无未成年人。
- 场景：室内/室外、白天/夜晚、晴天/雨天/雪天有覆盖。
- 不得集中生成同一种刻板形象（如所有护士都是女性、所有医生都是男性、所有工人都是某一族群）。
- 宗教场景只描述建筑与动作，不标注人的宗教身份，不使用贬损/猎奇角度。
- 所有 clip 满足 `real_person_likeness=false`、`minors=false`、`sensitive_content=none`（或已说明）。

### 8.6 返工规则

- 技术/画面/属性不合格：48 小时内重生成；每条最多 2 轮。
- 同一 family 连续 2 条属性漂移：调整 prompt（更具体的服装/颜色/景别）或换模型，不要继续堆 seed。
- 返工记录写入 `notes`，保留失败原因，便于后续 prompt 迭代。

---

## 9. 合规、许可与隐私

- **AI 生成声明**：manifest 必须记录模型、版本、prompt、seed、生成日期；对外展示时标注“AI 生成/合成语料”。
- **无真人**：禁止真实人物、名人、可识别真人脸；如输出与真人相似，直接废弃。
- **无未成年人**：学生场景一律用成年大学生；禁止校服儿童。
- **无品牌/IP**：禁止 LOGO、品牌名、影视角色、游戏角色、真实地标名称。
- **宗教/文化**：只生成通用建筑与可见动作；不推断、不标注人的宗教/民族身份；避免刻板印象与猎奇构图。
- **性别**：`apparent_gender_presentation` 只用于视觉检索，不做身份判断；禁止物化/贬损词（包括把“美女”作为真值标签）。
- **许可**：生成平台条款必须允许内部评测与演示；不满足时 `commercial_use=not_allowed`、`demo_allowed=false`，只进内网评测库。许可状态按 `corpus/README.md` 的 R5/R7 处理。
- **数据留存**：媒体只落 `var/demo_corpus/ai/`，不提交、不进 LFS、不进镜像；清单和 QA 报告可提交。
- **删除**：任一素材被认定不合规，删除媒体并把 manifest 标为 `rejected`，保留审计记录。

---

## 10. 交付计划

| 阶段 | 时间 | 产出 |
|---|---|---|
| D0 | 第 1 天 | 确认生成平台/模型、画幅、批量、验收人 |
| D1–D2 | 第 2–3 天 | Pilot 25 条（5 family × 5 条）+ manifest + QA |
| D3 | 第 4 天 | 我们入库跑 retrieval smoke，给出 prompt 调整意见 |
| D4–D6 | 第 5–7 天 | Batch A 100 条（20 family × 5 条） |
| D7 | 第 8 天 | 全量入库、检索报告、失败样例、模型限制说明 |
| D8–D10 | 第 9–11 天 | Batch B 120 条（加机位/天气/遮挡） |
| 可选 | 后续 | Batch C 100 条压力测试 |

**Definition of Done（Pilot）**

- 25 条视频 + 25 条 manifest + 75 张关键帧。
- 技术/画面/属性验收 100% 通过。
- 检索 smoke 报告包含：base top-1/top-10、color/garment/person 对照、no-match 假阳性、zh/en 差值。
- 媒体未进 Git；清单、QA、生成日志已提交。
- 明确列出“当前模型失败但语料正确的样例”，作为下一步模型升级/重排的依据。

---

## 11. 附：P0 family 的查询词表（可直接复制）

```text
F01 穿黄色上衣和蓝色牛仔裤的女人走在街上
F01 穿红色上衣和蓝色牛仔裤的女人走在街上
F01 穿黄色连衣裙的女人走在街上
F01 穿黄色上衣和蓝色牛仔裤的男人走在街上
F01 空旷的城市街道上有一辆黄色出租车
F02 穿红色毛衣的女人坐在咖啡馆窗边
F02 穿蓝色毛衣的女人坐在咖啡馆窗边
F02 穿红色外套的女人坐在咖啡馆窗边
F02 穿红色毛衣的男人坐在咖啡馆窗边
F02 没有人的咖啡馆内景
F03 穿白大褂的医生走过医院走廊
F03 穿深蓝色大褂的医生走过医院走廊
F03 穿白色护士服的人走过医院走廊
F03 病人走过医院走廊
F03 没有人的医院走廊
F04 穿蓝色护士服的女人在病房整理床铺
F04 穿粉色护士服的女人在病房整理床铺
F04 穿白大褂的女人在病房整理床铺
F04 男护士在病房整理床铺
F04 没有人的医院病房
F05 穿黑色西装的男人站在地铁站台
F05 穿灰色西装的男人站在地铁站台
F05 穿黑色夹克的男人站在地铁站台
F05 穿黑色西装的女人站在地铁站台
F05 没有人的地铁站台
F06 穿黄色连衣裙的女人走时装秀 T 台
F06 穿蓝色连衣裙的女人走时装秀 T 台
F06 穿黄色上衣和牛仔裤的女人走时装秀 T 台
F06 穿黄色上衣的男人走时装秀 T 台
F06 没有人的时装秀 T 台
F07 清真寺礼拜大厅里成年人正在礼拜
F07 清真寺礼拜大厅的拱门和地毯
F07 没有人的清真寺礼拜大厅
F07 教堂内部有访客参观
F08 成人学生在教室里考试
F08 穿红色上衣的成人学生在教室里考试
F08 穿运动外套的成人学生在教室里考试
F08 监考老师在教室里
F08 没有人的教室
F09 穿橙色工装的工人在工厂流水线操作
F09 穿蓝色工装的工人在工厂流水线操作
F09 穿橙色反光背心的工人在工厂流水线
F09 两名工人在工厂流水线
F09 没有人的工厂流水线
F10 戴黄色安全帽、穿橙色反光背心的工人在工地
F10 戴白色安全帽、穿橙色反光背心的工人在工地
F10 戴黄色安全帽、穿黄色反光背心的工人在工地
F10 两名工人在工地
F10 没有人的建筑工地
F11 穿黄色雨衣的人走过雨夜街道
F11 穿红色雨衣的人走过雨夜街道
F11 撑黄色雨伞的人走过雨夜街道
F11 穿黄色雨衣的男人走过雨夜街道
F11 空旷的雨夜街道
F12 穿蓝色连衣裙的女人在图书馆书架间
F12 穿黄色连衣裙的女人在图书馆书架间
F12 穿蓝色上衣和长裤的女人在图书馆书架间
F12 穿蓝色衬衫的男人在图书馆书架间
F12 没有人的图书馆
F13 穿绿色围裙的摊主在蔬菜市场整理货物
F13 穿红色围裙的摊主在蔬菜市场整理货物
F13 穿绿色上衣的摊主在蔬菜市场整理货物
F13 顾客在蔬菜市场挑选货物
F13 没有人的蔬菜摊位
F14 穿灰色大衣的女人在公交站等车
F14 穿驼色大衣的女人在公交站等车
F14 穿灰色夹克的女人在公交站等车
F14 穿灰色大衣的男人在公交站等车
F14 没有人的公交站
F15 电影院观众席上坐着穿红色上衣的观众
F15 电影院观众席上坐着穿蓝色上衣的观众
F15 电影院观众席上坐着穿红色外套的观众
F15 电影院观众席上坐着多名观众
F15 没有人的电影院放映厅
F16 穿米色风衣、拉红色行李箱的女人在机场航站楼
F16 穿黑色风衣、拉红色行李箱的女人在机场航站楼
F16 穿米色风衣、背米色背包的女人在机场航站楼
F16 穿米色风衣、拉红色行李箱的男人在机场航站楼
F16 没有人的机场航站楼
```

英文查询由同一词表翻译，必须保持“人物 + 服装 + 颜色 + 场景”的语义一致；中英文成对写入 query manifest，用于跨语言差值评测。

---

## 12. 与当前实现的衔接

- 入库：沿用 `scripts/ingest_demo_corpus.py` 的上传 + 索引流程，或直接调 `POST /api/videos` + `POST /api/videos/{id}/index`。
- 索引：1 fps 抽帧，最多 300 帧/视频；15 s 视频约 15 帧，足够做 3 s 窗口聚合。
- 查询：文本、图片、视频三种；图片查询可用交付的关键帧，视频查询可截取 3–5 s 片段。
- 评测：按 §8.4 的指标报告，不以“看起来差不多”作为验收。
- 模型边界：当前 SigLIP2 base 224 int8 的正确对余弦只有 0.10–0.16，噪声可到 0.09–0.12；本批语料的目标是**把正确对做得更明确、把错误对做得更接近**，从而暴露模型是“不会组合”还是“根本没有素材”。如果要彻底解决组合查询，还需要二阶段 VLM 重排或更强的多语言多模态编码器，这不是本 brief 的范围。

---

## 13. Part B：交通/人流监控批量场景（MiniMax H3）

### 13.1 与 Part A 的关系

Part A 的 F01–F20 是通用检索对照；本节是**交通/人流分析专用语料**。两者共用 §7 的 manifest 和 §8 的验收框架，本节只补充：

- 监控场景矩阵和 50 变体规则；
- MiniMax H3 的 prompt 格式、API 参数和 Colab/API 方案；
- 交通/人流特有的 metadata 字段；
- H3 的许可、区域和内容安全边界。

本节的语料目标是**检索评测和事件时刻定位**，不是真实监控部署，也不用于执法、医疗或关键基础设施的高风险自动决策。

### 13.2 规模与成本

每个场景 **50 条 × 15 s**。50 的构成固定为：

```text
5 个环境 × 5 个内容变体 × 2 个机位 = 50 条/场景
```

| 档位 | 场景数 | 条数 | H3 768P 成本 | 含 20% 重试 | H3 2K 成本 | 含 20% 重试 |
|---|---:|---:|---:|---:|---:|---:|
| Pilot | 4 | 200 | $240 | $288 | $390 | $468 |
| Core | 12 | 600 | $720 | $864 | $1,170 | $1,404 |
| Full | 16 | 800 | $960 | $1,152 | $1,560 | $1,872 |

- H3 768P：$0.08/s × 15 s = **$1.20/条**；2K：$0.13/s × 15 s = **$1.95/条**。
- H3-Max 480P：$0.05/s × 15 s = **$0.75/条**，适合 prompt 试错和草稿，不建议作为最终检索语料。
- H3 不包含在视频套餐内，按量付费；价格以 MiniMax 官方页面为准。
- 建议 **768P 作为最终交付**：平台入库只用到 224px 帧，768P 足够；2K 对检索收益很小，成本高 62.5%。
- 重试率按 20% 预留；交通事故、逆行等敏感提示词可能触发 422，需要改写而不是硬重试。

如果坚持用 Colab A100 本地跑 H3：社区实测 15 s 720p 约 **0.88 CU/条**，200/600/800 条约 **176/528/704 CU**；按 200 CU/月约需 1/2.6/3.5 个月，且 A100 不保证、会话会断。**500 条以上不建议用 Colab 本地跑**。

### 13.3 50 变体矩阵

#### 环境（5 选 1）

室外场景（T01–T08、C01–C04、C07–C08）：

| ID | 环境 |
|---|---|
| E1 | 白天晴朗，中性日光，清晰阴影 |
| E2 | 白天阴天，平光，低对比 |
| E3 | 黄昏，低角度暖光，长阴影 |
| E4 | 夜间，路灯 + 车灯，暗部细节保留 |
| E5 | 雨天/湿路，路面反光；寒冷场景可换雪/雾 |

室内场景（C05–C06）：

| ID | 环境 |
|---|---|
| E1 | 上午自然光 |
| E2 | 正午，混合自然光 |
| E3 | 傍晚暖光 |
| E4 | 夜间荧光灯 |
| E5 | 混合光/低照度 |

#### 机位（2 选 1）

| 场景类型 | K1 | K2 |
|---|---|---|
| 高速公路 | 杆高 12 m，俯角 30°，4 mm 广角，16:9，覆盖 4 车道 | 杆高 18 m，俯角 20°，6 mm，16:9，全景 |
| 街道/操场 | 杆高 8 m，俯角 60°，4 mm，16:9，近俯视 | 杆高 12 m，俯角 30°，6 mm，16:9，斜俯视 |
| 医院/车站室内 | 吊顶 3 m，俯角 45°，2.8 mm，16:9 | 吊顶 3 m，俯角 30°，4 mm，16:9 |

所有机位都是**固定监控相机**：Static Shot，不摇、不移、不推拉、不剪辑。不要把“监控”拍成电影镜头。

#### 场景与内容变体（每个变体再 ×5 环境 ×2 机位）

| ID | 场景 | 5 个内容变体 | 代表性查询（zh / en） |
|---|---|---|---|
| T01 | 高速公路直道·杆式俯视 | 1 轻车流；2 中车流；3 重车流；4 货车/巴士混行；5 匝道合流 | 高速公路车流 / highway traffic flow |
| T02 | 高速公路拥堵 | 1 排队形成；2 走走停停；3 拥堵波；4 单车道受阻；5 疏导恢复 | 高速公路拥堵 / highway congestion |
| T03 | 高速公路夜间 | 1 稀疏夜车；2 密集夜车；3 货车车队；4 湿路反光；5 对向眩光 | 夜间高速车流 / night highway traffic |
| T04 | 高速公路雨天/雾天 | 1 中雨；2 大雨+水雾；3 雨后湿路；4 团雾；5 积水/侧风 | 雨天高速车流 / rainy highway |
| T05 | 高速公路事故 | 1 1 车道追尾；2 3 车道追尾；3 变道侧碰；4 三车连锁；5 二次事故/急停 | 高速公路追尾事故 / highway rear-end accident |
| T06 | 高速公路抛洒物 | 1 纸箱；2 轮胎皮；3 木板；4 塑料布/袋；5 金属件/散落货物 | 高速公路抛洒物 / debris on highway |
| T07 | 高速公路异常行为 | 1 逆行；2 应急车道停车；3 行车道停车；4 行人闯入；5 摩托车穿插 | 高速逆行 / wrong-way driving |
| T08 | 匝道/收费站/隧道口 | 1 匝道合流；2 收费站排队；3 隧道入口；4 车道收窄；5 施工区变道 | 匝道合流 / ramp merge |
| C01 | 城市街道人流·俯视 | 1 低密度；2 中密度；3 高密度；4 通勤高峰；5 傍晚休闲 | 大街人流 / street crowd |
| C02 | 街道人流异常 | 1 三人逆行；2 单人逆行；3 中段横穿；4 障碍物聚集；5 急促步行 | 人员逆行 / reverse walking |
| C03 | 学校校园（成年大学生） | 1 下课人流；2 校门进出；3 广场聚集；4 人车混行；5 食堂排队 | 学校门口人流 / campus crowd |
| C04 | 操场跑步（成年人） | 1 单人慢跑；2 跑团；3 起跑；4 接力/热身；5 跑者与步行者混行 | 操场跑步 / running track |
| C05 | 医院走廊/门诊（成人） | 1 空走廊；2 医护行走；3 访客行走；4 轮椅转运（无痛苦）；5 候诊区/入口 | 医院走廊人流 / hospital corridor |
| C06 | 市场/车站人流（室内） | 1 市场过道；2 车站大厅；3 安检排队；4 交叉人流；5 扶梯/楼梯 | 车站人流 / station crowd |
| C07 | 停车场/出入口 | 1 倒车出位；2 行人从车后穿过；3 道闸排队；4 湿滑地面；5 货车装卸+行人 | 停车场人车混行 / parking lot |
| C08 | 人行横道/公交站 | 1 行人过街；2 公交进站；3 等车人群；4 横穿/逆行；5 公交+自行车冲突 | 人行横道人流 / crosswalk crowd |

**Pilot 建议选 4 个场景**：T01（自由流）、T02（拥堵）、T05（事故）、C02（逆行）。这 4 个覆盖“车流—拥堵—事故—人流异常”四条主链路，200 条就能先验证 agent 的生成质量和检索效果。Core 再加 T03/T04/T06/T07/T08/C01/C03/C05。Full 再补 C04/C06/C07/C08。

### 13.4 H3 prompt 规范

H3 的官方 prompt 是结构化格式（官方 `h3-prompt-writing` skill）：

```text
integrated_multimodal_description: [Shot 1] ...

overall_soundscape: ...

non_diegetic_music: ...
```

监控场景统一用下面的模板。**H3 API 没有单独的 negative prompt 字段**，所以“不要文字/水印/人脸/车牌”等约束写进正向描述里；H3 仍会生成音轨，后期用 ffmpeg 去掉。

```text
integrated_multimodal_description: [Shot 1] Realistic fixed CCTV surveillance footage from a {mount} camera at about {height} m, tilted {angle} degrees downward, {lens} wide-angle lens, 16:9, 24 fps. {location and road geometry}. {environment and lighting}. {content variant with timeline}. The camera is completely static: Static Shot, no pan, no zoom, no cuts. Natural colors, neutral white balance, mild sensor noise, realistic compression, no cinematic color grading, no shallow depth of field. No text overlays, no timestamps, no logos, no watermarks, no readable license plates, no identifiable faces, no graphic injuries, no blood.
overall_soundscape: N/A
non_diegetic_music: N/A
```

时间轴默认：**0–3 s 正常，3–9 s 事件，9–15 s 恢复/余波**；自由流场景则全程连续车流。事件时间写入 `event_t_start/event_t_end`，允许 ±3 s。

#### 示例 1：T01 高速公路自由流

```text
integrated_multimodal_description: [Shot 1] Realistic fixed CCTV surveillance footage from a pole-mounted camera at about 12 m, tilted 30 degrees downward, 4 mm wide-angle lens, 16:9, 24 fps. A straight four-lane divided highway with clear white lane markings, guardrails, and a grassy median. Daytime clear weather, neutral daylight, dry asphalt. Medium-density traffic flows smoothly in both directions: sedans, SUVs, one white box truck, and one city bus maintain safe following distances. The camera is completely static: Static Shot, no pan, no zoom, no cuts. Natural colors, neutral white balance, mild sensor noise, realistic compression, no cinematic color grading. No text overlays, no timestamps, no logos, no watermarks, no readable license plates, no identifiable faces.
overall_soundscape: N/A
non_diegetic_music: N/A
```

#### 示例 2：T05 高速公路追尾事故（无伤亡）

```text
integrated_multimodal_description: [Shot 1] Realistic fixed CCTV surveillance footage from a pole-mounted camera at about 12 m, tilted 30 degrees downward, 4 mm wide-angle lens, 16:9, 24 fps. A straight four-lane divided highway, dry asphalt, daytime clear weather. For the first 3 seconds, traffic flows normally. At 4 seconds, the silver sedan in lane 2 brakes suddenly; the white SUV behind it rear-ends it with a visible bumper deformation. Both vehicles stop in lane 2; following vehicles brake and queue. No people are injured, no blood, no emergency services close-up, no graphic damage. The camera is completely static: Static Shot, no pan, no zoom, no cuts. Natural colors, neutral white balance, mild sensor noise. No text overlays, no timestamps, no logos, no watermarks, no readable license plates, no identifiable faces.
overall_soundscape: N/A
non_diegetic_music: N/A
```

#### 示例 3：T06 高速公路抛洒物

```text
integrated_multimodal_description: [Shot 1] Realistic fixed CCTV surveillance footage from a pole-mounted camera at about 12 m, tilted 30 degrees downward, 4 mm wide-angle lens, 16:9, 24 fps. A straight four-lane divided highway, dry asphalt, daytime clear weather. At 4 seconds, a brown cardboard box falls from the rear of a delivery truck in lane 2 and tumbles across the lane. Following cars brake and change lanes to avoid it. The box remains on the road until the end of the shot. The camera is completely static: Static Shot, no pan, no zoom, no cuts. Natural colors, neutral white balance, mild sensor noise. No text overlays, no timestamps, no logos, no watermarks, no readable license plates, no identifiable faces, no people outside vehicles.
overall_soundscape: N/A
non_diegetic_music: N/A
```

#### 示例 4：C02 街道人流逆行

```text
integrated_multimodal_description: [Shot 1] Realistic fixed CCTV surveillance footage from a pole-mounted camera at about 8 m, tilted 60 degrees downward, 4 mm wide-angle lens, 16:9, 24 fps. A busy pedestrian street with wide paving, storefronts, and no readable signs. Medium-density adult pedestrians walk mostly from left to right. At about 5 seconds, a group of three adults walks from right to left against the flow, weaving through the crowd. The camera is completely static: Static Shot, no pan, no zoom, no cuts. Natural colors, neutral white balance, mild sensor noise, realistic compression. No text overlays, no timestamps, no logos, no watermarks, no identifiable faces, no minors.
overall_soundscape: N/A
non_diegetic_music: N/A
```

#### 示例 5：C05 医院走廊（成人，无痛苦病人）

```text
integrated_multimodal_description: [Shot 1] Realistic fixed CCTV surveillance footage from a ceiling-mounted camera at about 3 m, tilted 45 degrees downward, 2.8 mm wide-angle lens, 16:9, 24 fps. A clean hospital corridor with neutral walls, handrails, and generic closed doors without readable signs. Adult hospital staff in scrubs and visitors in plain clothes walk at a normal pace. At about 4 seconds, a staff member pushes an empty wheelchair across the corridor and turns a corner. No patients in distress, no medical procedures, no blood, no identifiable faces. The camera is completely static: Static Shot, no pan, no zoom, no cuts. Natural colors, neutral white balance, mild sensor noise.
overall_soundscape: N/A
non_diegetic_music: N/A
```

**生成前先试 3–5 条**：看 H3 是否真的给出固定机位、全身/远景、无文字、无镜头运动。监控风格不是 H3 的官方示例风格，必须用小批量验证 prompt，再放量。

### 13.5 MiniMax H3 API

官方异步接口（全球站）：

```text
POST https://api.minimax.io/v2/video_generation
Authorization: Bearer <MINIMAX_API_KEY>
Content-Type: application/json

{
  "model": "MiniMax-H3",
  "content": [{"type": "text", "text": "<上面的结构化 prompt>"}],
  "resolution": "768P",
  "duration": 15,
  "ratio": "16:9"
}
```

```text
GET https://api.minimax.io/v2/query/video_generation/{task_id}
```

- 返回 `task_id`；轮询到 `succeeded` 后从 `task.content.url` 下载，链接有时效，**立即下载**。
- 状态：`queued` / `running` / `succeeded` / `failed` / `cancelled`；失败看 `task.error.code/message`。
- 只有 7 天内任务可查询；下载后落本地并写 sha256。
- **没有 seed 参数**：受控变体靠 prompt 的 5×5×2 组合，不要指望同 seed 重跑。
- **没有 negative prompt 参数**：约束写进 text；不要额外传不存在的字段。
- 文本上限 7000 字符；请求体 ≤64 MB。
- 音轨是默认生成的，入库前统一 `ffmpeg -an` 去掉；平台检索不使用音频。
- 429 用指数退避；422 通常是敏感内容，改写 prompt（去掉血腥/伤害描述）而不是硬重试。

### 13.6 Colab / 现成脚本

| 方案 | 是什么 | 适合 | 注意 |
|---|---|---|---|
| **官方 API + Colab 编排**（推荐） | Colab 只负责发请求、轮询、下载；模型跑在 MiniMax 服务端 | 200–800 条批量 | 不需要 GPU；按 $0.08/s 计费；需 API Key；适合你现在的 agent |
| [kjranyone/colab-comfy-a100-template](https://github.com/kjranyone/colab-comfy-a100-template) | 一键 Colab A100 + ComfyUI + H3 int8 | 10–20 条 pilot / prompt 试错 | ~20 GB 模型；Turbo LoRA 6–8 步；约 6–8 分钟/条；无批量模式，需要自己循环 |
| [ayase0307/h3-colab-studio](https://github.com/ayase0307/h3-colab-studio) | Colab A100 + Google Drive 任务队列，draft 480p → final 720p | 50–100 条，愿意折腾本地队列 | A100；首次 OAuth 手动点一次；约 0.88 CU/15 s；代码 MIT，模型仍受 H3 许可约束 |
| [killkli/minimax-h3-colab-skill](https://github.com/killkli/minimax-h3-colab-skill) | Codex skill 驱动 Colab，Ref2VA 参考图生成 | agent 自动化、参考图一致性 | 偏 Ref2VA；Colab CLI OAuth；批量 manifest 需按仓库说明 |
| [TFboy1/oh-my-minimaxh3-director](https://github.com/TFboy1/oh-my-minimaxh3-director) | H3 短剧导演流水线：分镜、prompt、提交、监控、CapCut 草稿 | 叙事短剧/分镜，不是监控语料 | 需要本地/远程 ComfyUI 和 GPU；不是 Colab 方案 |
| [MiniMaxAI/MiniMax-H3](https://github.com/MiniMaxAI/MiniMax-H3) | 官方权重、推理、prompt skill | 本地/自建推理、查官方 prompt 规范 | 33B；SGLang/vLLM/diffusers/ComfyUI；无批量脚本 |
| [官方 API 文档](https://platform.minimax.io/docs/api-reference/video-generation-v2-create) | 请求/查询/计费 | 任何批量方案 | H3 不在视频套餐内，按量付费 |

**推荐结论**：

1. **200 条以上**：用官方 API，Colab 只做编排（CPU runtime 即可）。你已经有 agent 在生成，直接把 §13.3 的 50 变体矩阵和 §13.4 的 prompt 模板喂给它，让它按 scene → env → content → camera 四层循环提交。
2. **10–20 条 pilot**：用 `kjranyone/colab-comfy-a100-template` 或 `ayase0307/h3-colab-studio`，先验证监控风格；不要一上来跑 800 条。
3. **短剧/分镜**：`oh-my-minimaxh3-director` 更合适；但它不是监控批量工具。
4. **不要用 Colab A100 跑 500+ 条**：CU 不够、会话会断、A100 不保证；API 更便宜也更稳。

### 13.7 监控场景扩展 metadata

在 §7.1 的字段之外，交通/人流 clip 还要写：

| 字段 | 说明 |
|---|---|
| `domain` | `traffic` / `crowd` / `indoor` |
| `camera_mount` | `pole` / `ceiling` |
| `camera_height_m` / `camera_angle_deg` / `lens_mm` | 机位参数 |
| `road_type` / `lane_count` / `road_surface` | 高速/匝道/隧道/收费站；车道数；干/湿/雪 |
| `vehicle_count` / `truck_count` / `bus_count` / `motorcycle_count` | 车辆构成 |
| `traffic_density` / `flow_speed` / `queue_length` | 车流状态 |
| `event_type` | `rear_end` / `side_swipe` / `debris` / `wrong_way` / `stopped_vehicle` / `pedestrian_intrusion` / `reverse_flow` / `crossing` / `gathering` … |
| `event_t_start` / `event_t_end` / `event_confidence` | 事件时间与置信度 |
| `incident_lane` | 事故/停车/抛洒物所在车道 |
| `debris_type` / `debris_size` | 纸箱/轮胎/木板/塑料/金属；小/中/大 |
| `pedestrian_count` / `crowd_density` | 人数/密度等级 |
| `primary_direction` / `reverse_count` / `crossing_count` | 主流向、逆行人数、横穿人数 |
| `no_match_queries_zh` / `_en` | 该片段不应命中的查询 |

与 §7.1 的通用字段合并写入同一个 JSONL；不要另建一套 manifest。

### 13.8 验收（交通/人流）

**技术**

- 15 s ±1 s，24 fps，16:9，源 768P，交付 720p+，H.264，无音轨。
- 固定机位：首/中/尾帧背景对齐，无摇移/推拉/变焦/剪辑。
- 无文字、时间戳、LOGO、水印、可读车牌、可识别人脸。
- 无血腥、无受伤特写；事故只表现车辆损坏和交通阻断。

**场景**

- 每个场景恰好 50 条：5 环境 × 5 内容 × 2 机位，组合不缺、不重复。
- 事件类型、车道、方向、密度与 metadata 一致；计数允许 ±30%。
- 事件时间与 `event_t_start/end` 误差 ≤3 s；H3 时间漂移时以实际画面为准更新 metadata，不要硬写目标时间。
- 50 条 sha256 唯一；同一场景不允许 50 条几乎相同的画面。

**检索 smoke**

- 文本：`高速公路车流`、`高速公路拥堵`、`高速公路追尾事故`、`高速公路抛洒物`、`夜间高速车流`、`大街人流`、`人员逆行`、`操场跑步`、`医院走廊`、`学校门口人流`。
- 每个 base 查询 top-10 命中目标 clip；记录实际 top-1/top-10，不用当前模型弱作为拒收语料的理由。
- 事件查询检查命中时间与 `event_t_start/end` 重叠；目标 ±3 s。
- 无匹配查询（如“高速公路上有企鹅”）应返回无置信匹配，top-3 假阳性 ≤20%。

### 13.9 许可、区域与安全（H3）

> 以下是工程摘要，不是法律意见；商用/对外演示前让法务确认。

- **区域限制**：MiniMax H3 Community License 的 Applicable Territory **排除欧盟、英国、韩国、美国**。Colab A100 经常落在美/欧，**不要在那些区域用开放权重跑 H3**；要么用官方 API，要么在许可区域内自建 GPU，要么向 MiniMax 申请单独许可。
- **商用阈值**：年收入超过 **US$20M** 需要 MiniMax 书面授权；商用产品/服务界面需要显示 “MiniMax H3”。
- **公开披露**：公开环境中的 H3 输出必须明确标注是机器生成。
- **用途限制**：不得用于改进其他 AI 模型（用 H3 输出训练/微调 SigLIP 等要先确认许可）；不得用于执法、移民、医疗、关键基础设施、产品安全等高风险自动决策；不得用于军事。
- **内容安全**：无真人/名人 likeness、无未成年人、无血腥伤害；医院场景不出现痛苦病人/手术/血液；学校场景用成年大学生/成人演员；事故只表现车辆损坏和拥堵。
- **定位**：本批语料是**合成评测数据**，不是真实监控，不用于对人的身份、宗教、民族或行为定罪做推断。

### 13.10 给 agent 的执行顺序

1. 先按 §13.3 生成 4 个 Pilot 场景 × 50 条的 prompt 清单（T01/T02/T05/C02）。
2. 每个场景先出 3–5 条，人工看：固定机位、无文字、事件清楚、无血腥。
3. 通过后按 5 环境 × 5 内容 × 2 机位补齐 50 条；不要随机漏组合。
4. 用官方 API 提交（`MiniMax-H3` / `768P` / `duration=15` / `ratio=16:9`），下载后 `ffmpeg -an` 去音轨，写 sha256。
5. 写入 §7.1 + §13.7 合并的 manifest；按 §13.8 做技术/场景/检索 smoke。
6. 失败样本保留 prompt、task_id、错误码和截图；422 改写 prompt，不绕过内容安全。
7. 全部完成后按 §8.5 做多样性与合规复核，再决定是否扩到 Core/Full。
