# 工业界真实做法调研：通用 Video Agent 平台的厂商与平台能力边界

> 调研主题：边缘侧 YOLO/DETR 只出 box，如何做到「像视频监控值班员一样」的**场景级事件判读**。
> 调研范围：国内安防厂商、海外 VMS/AI 监控产品、云厂商 Video API、边缘 AI 框架与芯片。
> 调研时间：2026-10-31。
> 交叉引用：本文件为 `01-industry-platforms.md`；如存在并行撰写的补充文件，见文末「来源清单 · 关联文件」。

---

## 0. 证据分级与阅读约定

本报告对每一条结论标注证据类型，**请勿把厂商宣称当作第三方实测**：

| 标记 | 含义 | 可信度用法 |
|---|---|---|
| 【官方文档】 | 厂商官方开发者文档 / API Reference / 标准文本，描述的是**系统实际行为** | 可作为能力边界的硬约束 |
| 【厂商宣称】 | 官网、新闻稿、案例页、白皮书中的性能数字 | 只能当作「厂商声称」，需自行验证 |
| 【第三方实测】 | 独立评测机构或媒体实际测试结果 | 最可信，但样本有限 |
| 【未公开】 | 未找到官方或第三方公开数据 | 规划时按「未知/需实测」处理 |

三个贯穿全文的重要提醒：

1. **「准确率 98%」这类数字在安防行业几乎无法横向比较**，因为评测集定义、告警去重规则、摄像头样本、时间窗口各不相同。第三方评测机构 IPVM 与国内验收实践都明确指出这一点（[IPVM](https://ipvm.com/)、[甲方验收方法论](https://ai.betvsys.com/m/view.php?aid=865)）。
2. **多数厂商的「视频结构化」输出的是「目标 + 属性 + 预定义行为标签」，不是自然语言描述的事件。** 真正的自由文本事件描述目前只有 VLM 路线能给出（见第 4 节）。
3. **「实时」在不同产品里指的东西不同**：有的指检测延迟，有的指告警推送延迟。真实值班场景关心的是**从事件发生到值班员看到可判断画面**的端到端时间。

---

## 1. 结论速览（先看这 12 条）

1. **AWS 已经把「云端流式视频分析」这条路关掉了**：`Streaming Video` 与 `Bulk Image Analysis` 自 **2026-04-30 起不再对新客户开放**【官方文档】([Rekognition availability changes](https://docs.aws.amazon.com/rekognition/latest/dg/rekognition-availability-changes.html))。工业界重心已明确转向「边缘结构化 + 边缘/中心 VLM 复核」。
2. **Google Cloud Video Intelligence API 已进入弃用期**：2026-09-14 正式弃用，**2027-09-14 关闭**，官方建议迁移到 Gemini 系列【官方文档】([deprecations](https://docs.cloud.google.com/video-intelligence/docs/deprecations?hl=zh-tw))。
3. **AWS Rekognition 的「分段模型」是最值得抄的工程范式**：它把「连续多帧命中同一个标签」聚合成一个带 `StartTimestampMillis / EndTimestampMillis / DurationMillis` 的**区间**，而不是逐帧刷屏【官方文档】([Rekognition FAQ](https://aws.amazon.com/rekognition/faqs/))。
4. **NVIDIA VSS 把「VLM 复核」做成了独立微服务，并给了明确的判定词表**：`confirmed / rejected / verification-failed`，其中 `rejected` **不产生实时事件流**——这就是「误报在源头被掐掉」的正确姿势【官方文档】([Alerting Service](https://docs.nvidia.com/vss/3.2.1/warehouse-docs/alerting-service.html))。
5. **VLM 复核确实能把误报打掉一个数量级，但前提是 prompt 里显式写正负判据**——NVIDIA 官方原话是相对泛化 prompt「cuts false-positive rates by an order of magnitude」【官方文档】([Alerting Service](https://docs.nvidia.com/vss/latest/warehouse-docs/alerting-service.html))。
6. **Verkada 的 fighting detection 在第三方实测中基本失效**：5 次真实打斗只报警 1 次，且要连续扭打约 20 秒；出拳、挥械、摔人**零报警**【第三方实测】([IPVM](https://ipvm.com/reports/verkada-ceo-touts-fighting-detection))。这是全报告最硬的反面证据。
7. **「精神病人持大棒」「轻生跳桥」这类场景，在工业界现有产品里基本没有成熟对应物**——最接近的是 VLM 开集检测 + 自然语言告警（Ambient.ai Pulsar、Verkada AI-Powered Alerts、旷视魔方零样本智能体），且全部**没有公开准确率**。
8. **国内「视频结构化」有国标 schema 可对齐**：`GB/T 44297-2024《公共安全视频图像信息数据项》` 定义了 21 类基础数据项、427 个有效数据项，含「关注运动目标」「关注目标区域」「相关事件信息」「目标特征向量信息」【官方文档】([标准信息平台](https://std.samr.gov.cn/search/orgOthers?q=%E8%A7%86%E9%A2%91%E5%9B%BE%E5%83%8F%E4%BF%A1%E6%81%AF%E6%99%BA%E8%83%BD%E5%88%86%E6%9E%90%E4%B8%8E%E5%85%B1%E4%BA%AB%E5%BA%94%E7%94%A8%E6%8A%80%E6%9C%AF%E5%9B%BD%E5%AE%B6%E5%B7%A5%E7%A8%8B%E5%AE%9E%E9%AA%8C%E5%AE%A4))。
9. **ReID/以图搜人在国内是合规高压区**：《人脸识别技术应用安全管理办法》要求人脸信息**原则上不得通过互联网对外传输**（第 8 条），10 万人即需向省级网信部门备案（第 15 条）【官方文档】([中国政府网](https://www.gov.cn/zhengce/zhengceku/202503/content_7016075.htm))。ReID 的跨摄追踪是**持续跟踪同一个人**，合规敏感度高于一次性比对。
10. **国内厂商已在做「大小模型协同」，且已有商品化的边缘盒子形态**：旷视魔方智能体分析盒明确写了「CV 小模型实时分析结果送至智能体做二次业务分析」，八核 + 72T@INT4，支持 32 路 1080P【厂商宣称】([旷视官网](https://www.megvii.com/agent/product/mofang))。**这与我们要做的架构几乎一致。**
11. **华为盘古 CV 的视频推理能力目前是「离线/容器化」的，不是 API**：`Pangu-CV-事件检测-2.1.0` 等模型「视频推理不支持通过 API 进行调用」，结果需登录容器查日志【官方文档】([ModelArts 文档](https://docs.hcsoecology.huaweicloud.com/zh-cn/usermanual/pangulm/pangulm_04_0095.html))。这是重要的**能力边界**。
12. **云厂商 Video API 基本都是「批量/异步」范式**（AWS StartSegmentDetection、Azure Upload Video、GCP annotate 都是长任务），真正流式的只有 AWS（且已对新客户关闭）和 GCP streaming（且已宣布弃用）。**这直接证明「事件触发式判读」必须放在边缘或用自建流式管道。**

---

## 2. 特别议题一：云厂商「分段模型」机制（对我们设计「事件触发式判读」最有参考价值）

### 2.1 AWS Rekognition Segment API —— 分段与聚合规则（逐条摘录）

**输入**【官方文档】([Using the Amazon Rekognition Segment API](https://docs.aws.amazon.com/rekognition/latest/dg/segment-api.html))：

```json
{
  "Video": { "S3Object": { "Bucket": "test_files", "Name": "test_file.mp4" } },
  "SegmentTypes": ["TECHNICAL_CUES", "SHOT"],
  "Filters": {
    "TechnicalCueFilter": {
      "MinSegmentConfidence": 90,
      "BlackFrame": { "MaxPixelThreshold": 0.1, "MinCoveragePercentage": 95 }
    },
    "ShotFilter": { "MinSegmentConfidence": 60 }
  }
}
```

**两类分段类型**【官方文档】([Detecting video segments in stored video](https://docs.aws.amazon.com/rekognition/latest/dg/segments.html))：

| 类型 | 枚举值 | 语义 |
|---|---|---|
| `TECHNICAL_CUE` | `BlackFrames`、`ColorBars`、`OpeningCredits`、`EndCredits`、`StudioLogo`、`Slate`、`Content` | 技术线索/节目结构。`Content` 指「正片内容」，其余都不算 Content |
| `SHOT` | — | 镜头。定义：「同一相机连续拍摄、时空连续的一组画面」 |

**关键规则（可直接迁移的设计）**：

1. **硬切点定位、软过渡被剔除**【官方文档】([segments.html](https://docs.aws.amazon.com/rekognition/latest/dg/segments.html))：
   > "A shot detection is marked at the exact frame where there is a hard cut to a different camera. **If there is a soft transition from one camera to another, Amazon Rekognition Video omits the transition.** This ensures that shot start and end times don't include sections without actual content."

   → **对我们**：我们的「事件区间」也应明确「过渡期不计入」，避免把事件时长算虚。

2. **黑帧必须无音频才算技术线索**【官方文档】([segments.html](https://docs.aws.amazon.com/rekognition/latest/dg/segments.html))：
   > "Black frames with audio (such as fade outs or voiceovers) are considered as content and not returned."

   → **对我们**：这是「有事件正在发生时不许静默」的等价思想——存在有效信号时不能被判为「无事件」。

3. **黑帧的可调参数是「像素亮度上限 + 覆盖帧比例」**：`MaxPixelThreshold`（像素亮度上限，如 0.1）与 `MinCoveragePercentage`（一帧中多少比例的像素需满足该亮度，如 95）。**这是「阈值可调」的典型形态：不是调模型置信度，而是调「什么样的画面算空」。**

4. **输出同时给三种时间表示**【官方文档】([segment-api.html](https://docs.aws.amazon.com/rekognition/latest/dg/segment-api.html))：`DurationMillis / StartTimestampMillis / EndTimestampMillis`、SMPTE 时码 `hh:mm:ss:frame`（丢帧用 `hh:mm:ss;frame`）、帧号 `StartFrameNumber / EndFrameNumber / DurationFrames`（帧索引从 0 开始）。

5. **每个分段带独立置信度**：`TechnicalCueSegment.Confidence`、`ShotSegment.Confidence`（示例中 Shot 置信度 99.998）。置信度是**分段级**而非帧级——这正是「把连续帧聚合成一个可判断对象」的做法。

6. **置信度阈值可按类型分别设置**：`TechnicalCueFilter.MinSegmentConfidence=90` 与 `ShotFilter.MinSegmentConfidence=60` 可以不同。→ **对我们**：不同事件类型用不同置信度门限，应当是一等配置项，而不是全局阈值。

### 2.2 AWS 标签聚合规则（**「连续多帧 → 一个区间」的官方定义**）

这是本报告对我们最有直接价值的一段规则【官方文档】([Amazon Rekognition FAQ](https://aws.amazon.com/rekognition/faqs/))：

> "When label results are organized by timestamps, each label will be returned **every time** Amazon Rekognition Video detects that label in the video timeline. For example, if 'Dog' is detected at 2000ms and 4000ms, Amazon Rekognition Video will return **2 label entries** for 'Dog'... When label results are organized by video segments, Amazon Rekognition Video returns **the video segment for when a label is detected across multiple consecutive frames**. A video segment is defined by a **start timestamp, an end timestamp, and a duration**. For example, if 'Dog' is detected in 2 consecutive frames at 2000ms and 4000ms, Amazon Rekognition Video will return **1 label entry** for 'Dog' with start timestamp 2000ms, end timestamp 4000ms, and duration 2000ms."

**可直接落地的聚合规则**：

```
输入：逐帧标签 (frame_index, label, confidence)
输出：标签区间列表 (label, start_ms, end_ms, duration_ms, max/mean_confidence, hit_frames)

规则 A（去重）：同一 label 在**不连续**帧上出现 → 拆成多个独立条目（时间戳模式）
规则 B（聚合）：同一 label 在**连续**帧上出现 → 合并为一个区间（分段模式）
规则 C（裁剪）：区间只覆盖命中帧的范围，不向前后扩张到未命中的帧
规则 D（置信度）：区间置信度独立于单帧置信度（建议同时保留 max 与 mean）
```

**我们项目里对应的现状与建议**：本项目 AGENTS.md 记录当前实现为「实测抛洒物约 7s、逆行约 20s」的小模型链路（YOLOX-S ONNX + 大模型复核）。这与上面的分段模型是一致的，**但需要补齐的是「连续帧 → 区间」的显式数据结构**：目前 7s/20s 是端到端延迟，不等于「事件在时间轴上的持续时长」。建议在事件表里把 `start_ts / end_ts / duration / hit_frames / max_conf / mean_conf` 作为一等字段，这既对齐 AWS/国标，也是后续做「事件密度」「值班员回溯」的基础。

### 2.3 AWS 流式视频事件（Streaming Video Events）—— 已被关门的流式范式

**架构**【官方文档】([Working with streaming video events](https://docs.aws.amazon.com/rekognition/latest/dg/streaming-video.html))：
`Kinesis Video Streams` → `StreamProcessor` → 结果写入 `S3` + `SNS` 通知；人脸搜索结果写入 `Kinesis Data Stream`。
- `ConnectedHomeSettings` 用于「人 / 包裹 / 宠物」检测；`FaceSearchSettings` 用于人脸库检索。
- **明确的能力边界**【官方文档】([streaming-video-detect-labels](https://docs.aws.amazon.com/rekognition/latest/dg/streaming-video-detect-labels.html))：
  > "Amazon Rekognition Video detects the presence of a person in the video, **but does not detect whether the person is a specific individual**."
- 流式 Label Detection 支持 `MinConfidence`（默认 50），文档建议「想提高精确度就调高、想提高查全率就调低」【官方文档】([streaming-labels-detection](https://docs.aws.amazon.com/zh_cn/rekognition/latest/dg/streaming-labels-detection.html))。
- 停止时机由 `StopSelector` 的 `MaxDuration` 决定；定价页说明单次事件最多分析 **120 秒**视频【官方文档】([Rekognition pricing](https://aws.amazon.com/rekognition/pricing/))。

**关键状态**【官方文档】([availability changes](https://docs.aws.amazon.com/rekognition/latest/dg/rekognition-availability-changes.html)）：
> "Streaming Video and Bulk Image Analysis features will no longer be available to new customers, **effective April 30, 2026**... No action is required for accounts that have used these features within the last 12 months."

→ **这是全报告最重要的「路线信号」**：AWS 主动关闭了「云端全量流式视频分析」，只保留「事件驱动的短片段分析」（stored video / 按需拉片）。**工业界共识已从「云端持续分析」转为「边缘持续分析 + 事件触发时调用重模型复核」。** 我们的架构方向与之一致。

**成本锚点**【官方文档】([Rekognition pricing](https://aws.amazon.com/rekognition/pricing/))：

| 项 | 单价 | 备注 |
|---|---|---|
| Streaming Label Detection | **$0.00817 / 分钟** | 按每 5 秒一块计费 |
| Stored Video Label Detection | **$0.10 / 分钟** |  |
| Stored Video Shot Detection | **$0.05 / 分钟** | |
| Stored Video Content Moderation | **$0.10 / 分钟** |  |
| Free Tier | 12 个月内 **60 分钟/月** | 覆盖 Label Detection、Face Detection/Search、Person Pathing 等 |

> 对比启示：stored 分析比 streaming **贵 12 倍**。如果误把「全量视频」送云端做标签/分镜，成本会爆炸；而「边缘出事件 → 只把 5~20 秒片段送云端复核」的成本可控。这就是「事件触发式判读」的经济学依据。

### 2.4 Azure AI Video Indexer —— 场景 / 镜头 / 关键帧的三级切分

**场景（Scene）**【官方文档】([scene-shot-keyframe-detection-insight](https://learn.microsoft.com/en-us/Azure/azure-video-indexer/scene-shot-keyframe-detection-insight))：
- 场景 = 「由一系列语义相关的连续镜头构成的一个事件」。
- 切分依据：**连续镜头之间的色彩一致性（color coherence）**。
- **限制：「视频必须至少包含 3 个场景」** 才适用该能力。

**镜头（Shot）**：
- 依据「相邻帧色彩方案及其他视觉特征的**突变与渐变**」检测。
- **镜头之间可能有空隙（过渡帧），这些帧不属于任何镜头**。

**关键帧（Keyframe）**：
- 依据**美学属性**（如对比度、稳定性）挑选代表性帧；每个镜头给出 `keyFrames[]` 列表，含 `thumbnailId / start / end / duration`。

**镜头类型（Editorial Shot Type）**——纯基于**第一个关键帧**：
- 景别：`Wide`（全身）/ `Medium`（上半身+脸）/ `Close up`（主要为脸）/ `Extreme close-up`（人脸充满画面）。
- 位置与场景：`Left face` / `Center face` / `Right face` / `Indoor` / `Outdoor`。
- 附加：`Two shots`（两张中景人脸）/ `Multiple faces`（多于两张）。

**可直接借鉴的分层**：`场景（语义事件段）> 镜头（视觉连续段）> 关键帧（代表帧）` 这套三级结构，和 AWS 的 `Content > Shot > Keyframe` 是同构的。**对我们的价值**：我们的「事件」应挂在「时间轴区间」上，VLM 复核时只需喂「事件区间内的关键帧 + 前后缓冲帧」，而不是整段视频——这同时降延迟、降成本、降幻觉。

**其他 Insight（媒体域，非安防域）**：`Observed People Detection`（带 bbox 与时间戳的人员轨迹）、`Matched Person`（观测人员与人脸关联，带置信度）、`Detected Clothing`、`Featured Clothing`、`Object Detection`（跨帧复现识别）、`Black Frame Detection`、`Rolling Credits`、`Slate`、`Textual Logo`、`OCR`。

> **边界提醒**：Azure Video Indexer 明确面向**媒体/内容库**场景（影视、新闻、版权审核），不是实时安防。文档中未见端到端延迟承诺，**未见官方单视频价格数字**【未公开】。

### 2.5 Google Cloud Video Intelligence API —— 已被弃用的参考实现

**状态**【官方文档】([Video Intelligence API deprecations](https://docs.cloud.google.com/video-intelligence/docs/deprecations?hl=zh-tw))：
- `Video Intelligence API`：**弃用日 2026-09-14，停用日 2027-09-14**，官方建议迁移到 **Gemini 系列模型**。
- 名人识别（Celebrity Recognition）：2024-09-16 弃用，2025-09-16 后不可用。

**能力（值得参考的分层粒度）**【官方文档】([Video Intelligence 文档](https://docs.cloud.google.com/video-intelligence/docs?hl=zh-cn) / [feature-person-detection](https://docs.cloud.google.com/video-intelligence/docs/feature-person-detection?hl=zh-cn)）：
- `LABEL_DETECTION`：对象 / 地点 / 活动 / 动物 / 商品，标签可挂在 **video-level / shot-level / frame-level** 三种粒度上。
- `OBJECT_TRACKING`：逐实例 bbox。
- `PERSON_DETECTION`：人体 bbox + **身体部位 landmark**（`nose`、`left_shoulder`、`right_shoulder` 等）+ **服装颜色与服装类型**。
- `SHOT_CHANGE_DETECTION`、`EXPLICIT_CONTENT_DETECTION`、`SPEECH_TRANSCRIPTION`、`TEXT_DETECTION`。

> **对我们的价值**：`LABEL_DETECTION` 的**三级时间粒度（整片 / 镜头 / 帧）**是很好的 schema 参考。Google 把「镜头」作为一等公民，Azure 同理。
> **对 Google 的价值**：Google 弃用专用 Video API、改推通用 Gemini，说明**通用多模态模型在很多场景正在替代专用视觉 API**。这跟我们「边缘小模型 + 大模型复核」的大方向一致，但反过来也提醒我们：**不能把平台建立在任何单一云厂商的专用 API 上**。

---

## 3. 特别议题二：「视频结构化 / 视频摘要」在安防行业到底是什么形态

### 3.1 行业里的「结构化」不是自然语言

**定义（官方口径）**【官方文档】([《闵行区视频数据资源建设管理实施细则》](https://zwgk.shmh.gov.cn/mh-xxgk-cms/website/mh_xxgk/xxgk_qsjj_bmwj_bbmf/content/5c4c8c22-8831-4ab8-bcb5-1eeb69f9c884.htm))：
> "视频结构化数据是指通过**时空分割、特征提取、对象识别**等手段处理视频的**帧、镜头、场景**，提取语义及物理信息（如人、车属性及运动轨迹等），**按语义关系组织**并转化为计算机和人类可理解的文本或图形信息。"

**结构化内容四大类**【行业协会口径】([中国安全防范产品行业协会](https://m.21csp.com.cn/N_11375087.Html) / [赛迪网](https://www.ccidnet.com/zn/39393.jhtml))：

| 类别 | 典型字段 |
|---|---|
| **人员** | 脸部精准定位、脸部特征提取与比对、性别、年龄范围、大概身高、衣着（上衣/裤子/裙子/鞋/帽/围巾/腰带）、配饰（眼镜/墨镜）、携带物（单肩包/双肩包/手提包/拉杆箱/雨伞）、发饰、步履形态、交通工具 |
| **车辆** | 车牌、品牌、颜色、车型、子品牌、年款、车贴、车饰物、驾驶员人脸、安全带、是否打手机 |
| **物品 / 非机动车 / 骑车人** | 结构标签、衣着、机动车颜色、朝向、车上人数、有无打伞 |
| **行为** | 越界、徘徊、停留/逗留、聚集、遗留、区域入侵、方向异常 |

> **结论**：行业里的「视频结构化」= **目标 + 属性 + 预定义行为标签 + 轨迹**。它**不是**「精神病人持大棒」「轻生倾向」这种带语义判断的事件描述。这是我们要做而工业界传统产品做不到的**那一层**。

**行业给出的两个硬指标**【行业协会口径】([m.21csp.com.cn](https://m.21csp.com.cn/N_11375087.Html))：
- **检索速度**：约一千小时高清视频 → 百万量级目标图库，查找一个嫌疑人 **1 秒内**完成；千万量级图库**数秒内**。
- **存储压缩**：结构化后的人员检索信息 + 目标数据 **不到原视频的 2%**；车辆与行为 **均不到 1%**。

### 3.2 国标 schema：`GB/T 44297-2024`（对齐模板）

【官方文档】([标准信息公共服务平台](https://std.samr.gov.cn/search/orgOthers?q=%E8%A7%86%E9%A2%91%E5%9B%BE%E5%83%8F%E4%BF%A1%E6%81%AF%E6%99%BA%E8%83%BD%E5%88%86%E6%9E%90%E4%B8%8E%E5%85%B1%E4%BA%AB%E5%BA%94%E7%94%A8%E6%8A%80%E6%9C%AF%E5%9B%BD%E5%AE%B6%E5%B7%A5%E7%A8%8B%E5%AE%9E%E9%AA%8C%E5%AE%A4)) / ([标准解读](http://mp.weixin.qq.com/s?__biz=Mzg3MDg5Njc4OA==&mid=2247508391&idx=1&sn=ee86a344803104a41225b20113296b30))：

- 标准号 `GB/T 44297-2024`，**2024-08-23 发布即实施**，推荐性国标，归口公安部。
- 起草单位 15 家：公安部第三研究所、**浙江宇视、海康威视、华为、大华**、视频图像信息智能分析与共享应用技术国家工程实验室、**北京旷视**、东方网力、高新兴、中国电信等。
- **21 类基础数据项，技术验证阶段筛出 427 个有效数据项**；2024 年版新增**智慧型分析数据项 58 个**（含行为识别、环境感知等）。

**与「事件判读」最相关的 21 类数据项（节选）**：
`数据项表关系 / 摄像机信息 / 视频图像信息系统·平台信息 / 设备状态信息 / **视频片段信息** / 图像信息 / 文件对象信息 / **视频图像关注人员对象信息** / **关注机动车对象信息** / **关注非机动车对象信息** / **关注物品对象信息** / **关注场景对象信息** / **视频图像相关事件信息** / **关注目标区域信息** / **关注运动目标信息** / 订阅信息 / 订阅通知信息 / **目标特征向量信息** / 数据组织库信息 / 图像信息参考列表实时比对信息 / 参考列表实时比对通告信息`

- **命名法**：`名称 = (限定词_) + 对象类词 + 特性词 + 表示词`。
- **标识符**：数据项中文名每个汉字的**汉语拼音首字母**；重复时加 `01~99` 后缀（如 `SXJBZ` = 摄像机标识）。
- **表示格式**：`c/n` 定长自然数、`d4/d6/d8/d14/d18` 日期型、`c/n .. ` 可变长区间、`bn` 二进制（可 base64）、`..ul` 不定长文本。
- **数据项描述六要素**：序号、名称、标识符、表示格式、说明、引用的数据元。
- 新增代码表：`D.10` 摄像机安全能力级别代码、`D.20` 视频图像分析类型代码。

> **对我们的直接价值**：`关注运动目标信息` + `关注目标区域信息` + `相关事件信息` + `目标特征向量信息` 这四项，正好就是我们边缘侧需要的：**track（运动目标）、ROI（区域规则）、event（事件）、embedding（ReID/检索特征）**。**建议我们的 `src/panoptes/` 事件与目标模型直接对齐 GB/T 44297-2024 的数据项命名与标识符**，这将直接降低与国内安防系统（公安、城管、物业）对接的成本。

**相关新国标（检索方向，2026-05-01 实施）**【官方文档】([std.samr.gov.cn](https://std.samr.gov.cn/search/orgOthers?q=%E8%A7%86%E9%A2%91%E5%9B%BE%E5%83%8F%E4%BF%A1%E6%81%AF%E6%99%BA%E8%83%BD%E5%88%86%E6%9E%90%E4%B8%8E%E5%85%B1%E4%BA%AB%E5%BA%94%E7%94%A8%E6%8A%80%E6%9C%AF%E5%9B%BD%E5%AE%B6%E5%B7%A5%E7%A8%8B%E5%AE%9E%E9%AA%8C%E5%AE%A4))：

| 标准号 | 名称 | 实施日期 |
|---|---|---|
| `GB/T 46344.3-2025` | 公共安全视频图像分析系统 第3部分：视频图像增强技术要求 | 2026-05-01 |
| `GB/T 46344.4-2025` | 公共安全视频图像分析系统 第4部分：**视频图像检索技术要求** | 2026-05-01 |
| `GB/T 46362-2025` | 公共安全视频图像信息综合应用系统技术要求 | 2026-05-01 |
| `GB/T 46363-2025` | 公共安全视频图像信息综合应用服务接口技术要求 | 2026-05-01 |
| `GB/T 46359-2025` | 公共安全视频图像信息综合应用服务接口测试规范 | 2026-05-01 |

### 3.3 厂商实际输出的 schema 举例

**海康威视 ISAPI 事件 JSON**【官方文档】([全景目标识别报警事件 JSON](https://open.hikvision.com/hardware/v2/JSON%E6%96%87%E4%BB%B6/EVENT_JSON_TargetCapture.html))：

```
Target[].recognitionType : enum [human, face, vehicle, plate, nonMotor]
Target[].TargetInfo.Region[].x / y : float, 归一化 0.000~1.000
Target[].TargetInfo.Property[] : { description: enum[jacketColor, trousersColor, ageGroup, gender, glass, ...], value }
```
AI 开放平台结果回传回调类型：`COMM_UPLOAD_AIOP_VIDEO` / `COMM_UPLOAD_AIOP_PICTURE` / `COMM_UPLOAD_AIOP_POLLING_SNAP` / `COMM_UPLOAD_AIOP_POLLING_VIDEO`【官方文档】([AI 开放平台](https://open.hikvision.com/docs/docId?productId=5cda567cf47ae80dd41a54b3&tagPath=%E6%99%BA%E8%83%BD%E5%BA%94%E7%94%A8-AI%E5%BC%80%E6%94%BE%E5%B9%B3%E5%8F%B0&version=%2F16e18c75bd644f1dbf9e8301d6fc9b73))。
→ **形态**：目标类别 + 归一化 bbox + **枚举型属性**。**没有自由文本事件描述**。

**海康云眸停车事件 payload**【官方文档】([海康云眸文档](https://help.hikyun.com/document/1689126926428671/1639364208383429/0))：`root{basic{ipV4Address, macAddress, dateTime, UUID, continue}, payload{CameraInfo{monitorID, description}, PlateInfo{plateNo, plateType, plateColor, confidence, direction}, VehicleInfo{vehicleType, vehicleColor, VehicleLogoInfo{...}}}}`。
→ **形态**：事件 = 固定字段族 + UUID 幂等键 + `continue` 续报标志。**「续报标志」正是「同一事件持续上报直到结束」的工程化表达，值得抄。**

**行业 PoC 交付模板（真实项目口径）**【厂商资料】([魁卓科技](http://kuizhuokj.com/?a=index&aid=13828&c=View&m=home))：

```json
{
  "video_metadata": { "video_id": "CAM_CITY_021_20260914_001", "resolution": "1920x1080",
                      "frame_rate": 25, "anonymized": true },
  "slice_info": { "slice_id": "SLICE_004", "start_timestamp": "00:01:15.200",
                  "end_timestamp": "00:01:25.200", "keyframe_indices": [1880,1890,1900] },
  "annotations": [{
    "track_id": "TRK_PED_0089", "category": "pedestrian",
    "bounding_box": { "x":420, "y":310, "width":85, "height":210 },
    "attributes": { "gender":"male", "age_group":"adult", "carrying":"backpack" },
    "action_labels": [ { "action_type":"loitering", "start_frame":1880, "end_frame":2000, "confidence":0.98 } ]
  }]
}
```
验收指标同页给出：**标注框 IoU ≥ 0.85**；**行为标签起止时间戳误差 ≤ ±2 帧**。
→ **形态**：`video_metadata / slice_info / annotations[]` 三段式，`slice_info` 就是「时间段 + 关键帧索引」，与 AWS 的 segment + keyframe 同构。

---

## 4. 特别议题四：海外产品对 LLM/VLM 的使用方式

### 4.1 NVIDIA VSS（最完整、最值得抄的参考架构）

**两层结构**【官方文档】([VSS Blueprint Architecture](https://docs.nvidia.com/vss/2.3.0/content/architecture.html) / [build.nvidia.com/spark/vss](https://build.nvidia.com/spark/vss))：

```
Ingestion Pipeline（离线/批量/直播皆可）
  ├─ 切片：视频切成 chunk（"typically a few seconds or a few minutes"）
  ├─ 抽帧：每 chunk 采有限帧（示例：30 秒 chunk 采 8 帧）
  ├─ 视频 embedding（TensorRT 视觉编码器）
  ├─ VLM caption（支持 VILA 1.5 / GPT-4o；可挂自定义 VLM）
  ├─ 可选：Riva ASR 转写（16kHz 单声道）
  └─ 可选：CV 元数据叠加到帧上一起喂 VLM
Retrieval Pipeline
  ├─ CA-RAG（Context-Aware RAG）：chunk caption 聚合成整段摘要
  ├─ 向量库（NeMo Retriever Embedding NIM 加速 caption 文本 embedding）
  ├─ Graph-RAG：LLM（Llama 3.1 / GPT-4o）把 caption 转成节点/边写入图数据库
  └─ 检索后经 NeMo reranking → LLM 生成答案
```

**V3 之后的组件化（更贴近我们的架构）**【官方文档】([build.nvidia.com/spark/vss](https://build.nvidia.com/spark/vss) / [NVIDIA dev blog](https://developer.nvidia.com/blog/?p=86011))：

| 层 | 微服务 |
|---|---|
| 实时视频智能 | `rt-vlm`（dense captioning + incidents）、`rt-embed`（video/image/text embeddings）、`rt-cv`（2D 检测+跟踪）、`rt-cv-3d`（RT-DETR + 多视角 3D 跟踪 → 融合 BEV） |
| 视频 I/O | `vios`（RTSP/ONVIF/Milestone 接入、录制、回放） |
| 告警 | `alert`（VLM 告警校验、实时告警生成、按需片段校验） |
| 长视频摘要 | `video-summarization`（VLM → 带时间戳 caption + 结构化事件检测 + 聚合摘要，REST） |
| 路由 | `sdrc`（流分发与路由控制器） |
| 下游分析 | `analytics/behavior-analytics`（空间 AI 分析、事件检测）、`analytics/video-analytics-api` |
| Agent | `services/agent`（MCP 工具接口：VLM 理解、语义检索、摘要、片段检索） |

**模型选型（V3）**：`Cosmos3 Nano Reasoner`（VLM）+ `Nemotron 3.5 Lightning 30B A3B`（LLM）+ `Qwen3-VL-30B-A3B-Thinking-FP8` / `gpt-oss-120b`【官方文档】([NGC vss-alert-verification 容器页](https://catalog.ngc.nvidia.com/orgs/nvidia/vss-core/containers/vss-alert-verification/))。

**「Alert Verification」—— 这是我们要抄的核心**【官方文档】([Alert Verification Workflow](https://docs.nvidia.com/vss/3.0.0/vssnext-docs/3.0.0/agent-workflow-alert-verification.html) / [Alerting Service](https://docs.nvidia.com/vss/3.2.1/warehouse-docs/alerting-service.html))：

```
CV 检测（Grounding DINO，开集，阈值默认 0.5）
  → 规则引擎生成候选告警（nv.Incident / nv.Behavior）
  → VLM 复核：按 sensorId + timestamp + end 取回片段
  → 解析为判定词表：
       confirmed         → 写入 Elasticsearch + Kafka(mdx-vlm-alerts) + Redis Streams + WebSocket
       rejected          → 仅持久化（标注为误报），【不产生实时事件流】
       verification-failed → 原始事件保留，原因记入 verificationResponseCode / Status
  → info 块：{ verdict, reasoning, videoSource, verificationResponseCode,
               verificationResponseStatus, primaryObjectId, prediction_class_id,
               prediction_label, prediction_answer, video_description }
```

**三个设计细节值得逐条抄**【官方文档】([Alerting Service](https://docs.nvidia.com/vss/3.2.1/warehouse-docs/alerting-service.html))：

1. **`rejected` 不发实时事件**——「误报在源头被掐断」，而不是「发出去再让下游过滤」。这直接决定了值班员不会被无效告警淹没。
2. **`verification-failed` 是独立第三态**，不把「复核失败」误判成「误报」。这对我们同样重要：复核服务超时应降级为「存疑待人工」，而不是丢弃或误杀。
3. **prompt 必须显式写正负判据**。NVIDIA 原话：
   > "A prompt that explicitly enumerates positive criteria ('a worker without a hard hat or high-vis vest') and negative criteria ('ignore people behind glass walls or on monitors') **cuts false-positive rates by an order of magnitude** vs. a generic 'is anyone unsafe?' prompt."
   → **对我们的直接指导**：每个事件类型的复核 prompt 应是「正例清单 + 反例清单 + 场景词汇表」三段式，而不是一句「有没有异常」。

**NVIDIA 的 Near Miss 案例（几何判定式复核）**【官方文档】([Alerting Service](https://docs.nvidia.com/vss/latest/warehouse-docs/alerting-service.html)）：
> "The verification prompt asks Cosmos Reason 2 to apply a geometric **'freeze test'**: if the pedestrian had stood still, would the forklift have driven through their position? Only events that pass the freeze test are confirmed as Near Misses; the rest are rejected."

→ 这是「把物理判据编码进 prompt」的高级形态：**不是让 VLM「判断危险」，而是让它执行一个可证伪的几何/运动学检验**。对我们的「逆行」「抱大件上扶梯」「精神病人持大棒」这类事件，应优先寻找这种**可形式化的判据**（如「运动方向与扶梯运行方向是否相反且接触时间 > T」），让 VLM 只做「判据是否被满足」的确认，而不是自由发挥。

**性能数字（可作为容量规划参考）**【官方文档】([RT-CV Performance](https://docs.nvidia.com/vss/3.2.1/performance-rt-cv.html) / [NVIDIA dev blog](https://developer.nvidia.com/blog/transform-video-into-instantly-searchable-actionable-intelligence-with-ai-agents-and-skills))：

| 指标 | 数值 | 条件 |
|---|---|---|
| Agentic search 并发流数 | **33 路**（原记 330，系博客 AI 摘要把表格里的 33/0.079 抄成 330/0.79；以正文表格为准） | 单张 H100 |
| 摄入延迟 | **0.079 s** | 同上 |
| 检索延迟 | **2.24 s** | 同上 |
| Alert verification 并发流数 | **147 路** | 单张 H100 |
| 校验延迟 | **1.01 s** | 同上 |
| RT-CV 单卡最大并发 1080p 流 | 按 GPU 表（RT-DETR ResNet50 / EfficientViT-L2 / Grounding DINO） | 1080p / H.264 / 30 FPS / FP16 / TensorRT / 开跟踪器 |
| 3D Profile 端到端延迟（p50） | RTX 6000 PRO SE：48+22 → **70 ms**；IGX Thor：**138 ms**；DGX Spark：**101 ms** | 4 路 / 30FPS 或 15FPS |

> **规划建议**：把「**VLM 复核延迟 ≈ 1 s**」和「**CV 实时延迟 < 100 ms**」作为两级预算。我们的 7s/20s 端到端延迟需要拆解为：边缘检测延迟、事件聚合等待窗口、VLM 复核排队、结果投递。只有这样才能定位瓶颈。

### 4.2 BriefCam —— VIDEO SYNOPSIS 与「LLM 的使用」

**先纠正一个普遍误解**：网络上的「Video2X」指的是一个**开源视频超分辨率/插帧工具**（FFmpeg + Real-ESRGAN/RIFE），**与 BriefCam 无关**。BriefCam 的核心技术是 **VIDEO SYNOPSIS®**【官方文档】([BriefCam 官网](http://briefcam.com) / [BriefCam About](https://www.briefcam.com/company/about/))。

**VIDEO SYNOPSIS 是什么**：来自希伯来大学 Shmuel Peleg 教授团队（2008 年创立）的专利技术——**把数小时监控视频中的多个事件按各自原始时间戳叠加渲染到单帧上**，形成「浓缩摘要」，可按目标类型与属性过滤。【官方文档】([BriefCam](http://briefcam.com)、[NICE 2009 合作公告](https://www.briefcam.com/company/press-releases/briefcam-adds-nice-systems-as-technology-partner))
→ **形态判断**：这是**渲染级**的摘要（把画面压缩到一张图），**不是**语义级摘要（生成文字描述）。它解决的是「事后快速审阅」，不是「值班判读」。

**BriefCam 的能力矩阵**【官方文档】([briefcam.com](http://briefcam.com))：

| 能力 | 说明 |
|---|---|
| Person Attributes | 上下装颜色等人物特征 |
| Color | 任意目标颜色组合 |
| Class | 人 / 车 / 光照变化 / 动物 |
| Custom Class | 自定义类（制服人员、4 轮车），**需 Linux 版引擎** |
| Face Recognition | 从已有视频或照片中提取人脸做「in the wild」匹配（watchlist） |
| LPR | 任意摄像头车牌识别（无需专用 LPR 授权） |
| People Counting | 区域内人数、排队、人流、占用率 |
| Appearance Similarity | 以相似属性找人/车（ReID 类能力） |
| VIDEO SYNOPSIS | 专利摘要 |

**架构形态（重要）**：BriefCam 是 **VMS 插件型**（XProtect 等）+ 独立引擎形态；**架构选项含 Standalone / Multi-site & Standalone**；分析引擎为 **Linux 版**；**依赖 NVIDIA GPU**【第三方实测】([rfp.wiki 评测](http://www.rfp.wiki/retail-ecommerce/retail-loss-prevention-software/briefcam)：「Requires NVIDIA GPU processing capacity and strong video quality to sustain accuracy at scale」)；**按摄像头计费**，大规模部署成本高。

**LLM/VLM 使用**：本次检索**未发现** BriefCam 公开宣称使用 LLM/VLM 做判读或摘要——其「摘要」是 VIDEO SYNOPSIS 渲染式。**其「Video2X」与 LLM 无关**。这一点对我们很重要：**不要被「视频摘要」这个词误导**。

**BriefCam 的现实归属**：现属 Milestone Systems / Canon Group 体系。Milestone 的 AI 路线中，**BriefCam 承担「离线隔离部署（air-gapped）版的 AI Search」**【厂商资料】([techedgeai](https://techedgeai.com/milestone-systems-unveils-enterprise-grade-generative-ai-tools-for-video-surveillance/))。

### 4.3 Milestone Systems（Hafnia VLM）—— 垂直领域 VLM + 按次付费

【厂商资料】([Security Systems News](https://digital.securitysystemsnews.com/articles/milestone-systems-launches-vision-language-model-vlm-/) / [Scoop 全文](https://business.scoop.co.nz?p=256595/) / [techedgeai](https://techedgeai.com/milestone-systems-unveils-enterprise-grade-generative-ai-tools-for-video-surveillance/))：

- **Hafnia VLM** 建立在 **NVIDIA Cosmos Reason** 之上，**专攻交通理解**；在 **75,000 小时**真实世界视频上微调（数据来自欧洲或美国，用 NVIDIA Cosmos Curator 预处理）。
- 两个产品：**XProtect Video Summarization**（生成式 AI 插件，把视频片段转成结构化文本摘要；**按 prompt 计费**，插件本身免费下载）+ **VLMaaS**（HTTPS API，按调用付费）。
- 能力：转结构化文本摘要 / **按内容搜索摘要（而非时间戳或人工打标）** / 书签与过滤 / **与现有 XProtect 事件和规则联动，基于特定告警自动触发摘要** / 过滤无关运动和噪声。
- **主权 VLM**：US / EU 区域分别部署微调模型（GDPR、EU AI Act 合规考虑）。
- 效果数字【厂商宣称】：「早期反馈显示视频摘要可降低值班员**告警疲劳最多 30%**」；相对基座模型「**流向与方向正确率提升 19.4%**，**告警校验准确率提升 4.4%**」（内部测试）。

> **对我们的启示**：
> 1. **「摘要」的正确触发方式是「由已有告警/规则触发」，不是让值班员主动提问**——这正是我们的「事件触发式判读」。
> 2. **按 prompt 计费而非按时长计费**，与「只有事件才调大模型」的成本模型一致。
> 3. **「主权 VLM」是合规刚需**，国内对应「私有化部署 + 本地模型」，我们应把 LLM/VLM 做成可替换组件（对接兼容 OpenAI 协议即可）。

### 4.4 Avigilon（Motorola）—— 自然语言告警 + 视频流上可搜

【厂商资料】([TECHx Media 访谈](https://techxmedia.com/en/motorola-solutions-ai-video-security-integrated-platforms))：
- **Avigilon Visual Alerts**：本地部署（on-prem），引入**自然语言搜索 + 生成式 AI** 到视频安全工作流。
- 「允许控制室用日常语言查询系统，而不是依赖预定义规则或固定分析」。
- **关键能力：不仅作用于录像，也作用于实时视频流**（文中称为市场首批提供 live video streaming 的能力之一）。

**Avigilon 的传统基石：自学习分析**【厂商资料】([Self-Learning Video Analytics](https://www.ptpcomm.com/safetech/solutions/self-learning-video-analytics.htm) / [Avigilon AI Video Analytics](https://aerowavetech.com/avigilon-ai-video-analytics))：
- **嵌入在摄像头端**（最高 5K / 16 MP）。
- **Teach-by-Example**：用户对告警准确性给反馈，**不是降灵敏度来压误报，而是训练设备提升判定准确度**。
- 能力：Appearance Search（跨摄像头按外观找人/车）、Unusual Activity Detection（异常速度/位置/行为，**无预定义规则**）、Focus of Attention（界面自动聚焦最值得看的画面）。
- 平台：**Unity（本地）/ Alta（云原生）** 双线，API 不同。

**第三方对 Avigilon 的批评（务必记录）**【厂商竞品资料，需谨慎对待】([lumana.ai](https://www.lumana.ai/blog/is-there-a-system-better-than-avigilon-for-real-time-threat-detection))：
> "Avigilon's analytics center on **recognizing objects rather than understanding behavior**... object-focused analytics generate excessive false positives in complex environments."

→ 这是**竞品宣传**，不构成实测结论。但与 IPVM 对 Verkada 的实测方向一致：**「目标级」分析难以避免「场景级」误报**，因为它不理解意图。这正是我们要做「值班员级」判读的根本原因。

### 4.5 Verkada —— 自然语言检索 + 告警灵敏度滑杆（全报告最有工程价值的设计）

【厂商资料】([AI-Powered Search](https://www.verkada.com/blog/ai-powered-search/) / [AI-Powered Alerts](https://uk-sales@verkada.com/blog/introducing-ai-powered-alerts/) / [Open Platform Updates](https://www.verkada.com/blog/open-platform-updates-september-2026))：

**检索（Search）**：
- 「不再受预定义属性列表限制，用户可输入自由文本（queries）」。
- 实现：**公开的多模态（LLM+LV）基座模型**做「文本-图像直接对比」（把相关图文拉近、无关推远）；**自研模型**在查询前预先处理客户视频（**缓存**），使得查询时不需要再把视频跑一遍基座模型。
- 能力边界（厂商自承）：「因为基座模型基于互联网公开数据训练，**结果可能仍不准确、不当或冒犯**」→ 因此内置 **query moderation**（查询审核）防止滥用。
- 查询示例：`person holding Louis Vuitton bag`、`person operating a forklift`、`person not wearing a medical mask`、`orange truck with white and blue letters at the north entrance`。

**告警（Alerts）—— 「灵敏度滑杆 + 预计日告警量」是最值得抄的误报控制 UI**：
- 用户用日常语言定义告警（如 `person carrying crates and not wearing a safety vest`）。
- **创建告警时，直接根据该摄像头的历史数据展示「预计每天会产生多少条告警」**。
- **一个滑杆调节语义宽严**：往「More Precise」→ 更少但更准的告警；往「More Broad」→ 更多但更宽的告警。厂商示例：同一查询，滑杆右端显示 **271 条/天**，左端显示 **3 条/天**。

> **对我们的直接启示**：把「误报控制」从「置信度阈值」升级为「**语义宽严 + 基于历史数据的预期告警量**」。后者是可解释、可交互、可验收的；置信度阈值对值班员是不可解释的。**建议在我们的告警配置里加一个「预估日告警量」预估器**（用本地历史事件分布即可算），并作为配置向导的一部分。

**架构与带宽**【厂商资料】([VSaaS 市场报告](https://verkada.com/blog/leading-cloud-video-security/))：
- 混合云：摄像头端分析 + 设备本地存储 + 云端集中管理与附加分析。
- **稳态带宽：每路摄像头约 20~50 Kbps**。无 NVR / 服务器 / VPN。
- 2025 Omdia 数据：Verkada 2024 年全球 VSaaS 份额第一（市场 $797M）。【厂商引用第三方数据】

**Catalyst：Verkada MCP（2026-09，私有 beta）**【厂商资料】([Open Platform Updates](https://www.verkada.com/blog/open-platform-updates-september-2026))：
- 官方 MCP，把 Command 接到 Claude / ChatGPT / Gemini；用自然语言编排工作流（如「每天 8 点分析仓库各摄像头最新缩略图，找出空货架并列出位置」）。
- **注意**：这里的能力是「LLM 调 API」，**不是「LLM 看视频」**——做的是「拉缩略图 → 让 LLM 看图 → 产出报告」。这个区分很重要。

**Verkada fighting detection 的反面证据（必读）**【第三方实测】([IPVM](https://ipvm.com/reports/verkada-ceo-touts-fighting-detection))：

| 现象 | 实测结果 |
|---|---|
| 真实打斗（对峙→互殴→扭打→倒地） | **5 次仅 1 次报警**，且需**连续扭打约 20 秒** |
| 出拳、挥械、把人摔倒在地 | **零报警** |
| 战斗前兆（面对面对峙、推搡、举拳） | **完全未检出** |
| 延迟特征 | 必须长时间身体纠缠才有通知；短暂动态冲突无通知 |
| 技术本质 | 「**不是一个理解暴力的模型，而是一个粗略的姿态匹配滤波器**」——它不追踪运动、不识别动能暴力 |

IPVM 的判断：
> "It failed because it does not track motion or recognize kinetic violence. It behaves as a **static pose-matching filter tuned to avoid false positives by ignoring dynamic combat**."

补充事实：该功能 **2026-02 以 beta 形式发布**，仅支持搭载 **Ambarella CV72** 摄像头的机型；IPVM 于 **2026-08** 实测，Verkada 至今未回应。

> **这是本报告对我们最重要的一条反面证据**：**「为了压误报而把判定收紧成姿态/几何规则」会系统性地漏掉「动作型」事件**。暴力、持械、抛洒、跌倒都属于动作型事件。我们的设计必须显式区分：
> - **静态判据类**事件（穿没穿安全衣、区域滞留、是否戴安全帽）→ 判据可形式化，误报低。
> - **动态判据类**事件（打斗、持械挥舞、抛洒物、跳桥）→ 判据难形式化，**必须依赖「运动 + 时序」而非单帧姿态**，且**不要为了压误报而过度收紧**。
>
> 换言之：**误报控制不能只靠「调严判据」，必须靠「分层复核 + 可接受的漏报取舍显式化」**。

### 4.6 Ambient.ai Pulsar —— 开集 VLM 直接跑在边缘

【厂商资料】([TMCnet 新闻稿](https://www.tmcnet.com/usubmit/2025/11/19/10293511.htm) / [Global Security Mag](https://www.globalsecuritymag.com/ambient-ai-unveils-pulsar.html) / [Summify 深度访谈](https://summify.io/discover/building-the-see-something-say-something-ai-for-every-camera))：

- **Pulsar**：**边缘优化的推理型 VLM**，2025-11 GA。厂商称在 **100 万小时**合规企业视频上训练，**每天处理 50 万小时以上**视频。
- 厂商宣称「在物理安防场景下的前沿模型推理表现**超过 OpenAI GPT-5 与 Google Gemini 2.5 Pro**，效率最高 **50×**」——**这是厂商宣称，无第三方复现，须谨慎对待**。
- 四个关键能力：
  1. **Always-On Edge Reasoning**：感知跑在边缘（NVIDIA 基础设施的边缘一体机），减少云成本、延迟、带宽。
  2. **Open-Set Detection**：**识别无限种行为与威胁，包括从未显式训练过的**（如未授权进入、尾随）。
  3. **Contextual Intent Recognition**：语言与视觉融合，区分「良性活动」与「真实风险」。
  4. **Scalable Agentic Autonomy**：推理分布到边缘设备。
- 产品：**Agentic Video Wall**（动态突出最值得看的流）、**Activity Notifications**（**用开集自然语言定义事件或场景**，实时上下文感知通知）、**Semantic Search**（自然语言查询归档）、**Agentic Investigations**（早期预览：「告诉我是什么导致了这场火灾？」）。
- 商业效果【厂商宣称】：**误报降低最多 95%**，**80% 的告警在 1 分钟内被处理**。
- **隐私设计**【厂商资料】([Summify](https://summify.io/discover/building-the-see-something-say-something-ai-for-every-camera))：**明确不做人脸识别**；信号来自「行为与上下文而非身份」；保留 **24/7 人工复核低置信度告警**；**hard negative mining** 用运营反馈持续改进模型；**边缘 GPU + 云协同**。

> **对我们的启示**：
> - **「开集 + 自然语言定义事件」= 零样本智能体**，这正是我们要覆盖「精神病人持大棒」「轻生跳桥」这类长尾事件的路径。
> - **「低置信度告警走人工复核 + hard negative mining 回流」是闭环**，我们应在架构里预留「复核结果回流训练」通道。
> - **Ambient 的「边缘推理 + 不做人脸」路线与国内合规形势更契合**，比海外人脸 ReID 路线更适合作为国内落地参考。

### 4.7 Actuate —— 纯云、事件驱动、面向远程监控中心（ARC/CMS）

【厂商资料】([actuate.ai](https://actuate.ai/) / [Fire Detection 发布](https://actuate.ai/?p=8735/) / [CIO Bulletin 专访](https://www.ciobulletin.com/magazine/actuate-threat-detection-systems) / [Airframe 第三方分析](https://www.airframe.ai/product/actuate-ai/analysis))：

- **纯云、无需现场硬件**：接现有摄像头或 VMS 出流，输出实时告警。目标客户是 **Central Monitoring Station (CMS) / Alarm Receiving Center (ARC) / GSOC / MSP**。
- 核心技术：**多模型处理**（"processes video through multiple models, effectively minimizing false positive alarms more than any single-model"）——**这与 NVIDIA 的「小模型触发 + VLM 复核」是同一思路**。
- **Video Verification AI**：只在**防盗报警触发后**才做视频确认，**成本降低 60%**，操作员可分析 **10 倍**视频量。→ **这就是「事件触发式判读」的纯粹形态**。
- 能力集：枪械检测、入侵、拥挤、**滑倒跌倒**、**火/烟检测（2025-04 发布）**、PPE、占用率、人流。
- 误报数字：**误报降低 95%+**【厂商宣称，未公开评测方法】。
- **第三方评价（重要且克制）**【第三方分析】([Airframe](https://www.airframe.ai/product/actuate-ai/analysis))：
  > "Metrics are reported in partner materials; **methodology and the reporting period are not fully disclosed** (for example, baseline definitions of 'alert'). Outcomes are likely contingent on camera placement, motion rule configuration, operator workflows, and the specific mix of sites."
  > "in some configurations, the vendor received **still images** for bandwidth reduction and pulled higher-resolution streams for advanced analytics."

→ 这是一条对我们极其重要的**成本/带宽工程结论**：**「边缘/网关先出静态图 + 关键帧做粗筛，命中后才拉高分辨率流做精细分析」** 是被工业界验证过的降本路径，比「全流上云」或「全流本地跑 VLM」都现实。

### 4.8 其他海外产品的 LLM/VLM 使用情况（速览）

| 产品 | LLM/VLM 使用方式 | 关键边界 |
|---|---|---|
| **Nx Witness** | 本身不做 LLM；靠 **Nx Metadata SDK 插件**接入第三方 AI。插件跑在 media server 内，**需自行评估 CPU 余量**【厂商资料】([forasoft 集成指南](https://forasoft.com/blog/article/integrate-video-analytics-with-surveillance)) | 是「生态型」平台，不是「自带 AI 型」 |
| **Genetec** | Security Center SaaS 在 2026-02 加入 **AI 驱动的自然语言搜索、时间线预览、轨迹分析**【第三方汇总】([pmarketresearch](https://pmarketresearch.com/?p=2410693)) | 走平台集成路线 |
| **Milestone XProtect** | Video Summarization + AI Search + Video Anonymization；VLMaaS【厂商资料】([Scoop](https://business.scoop.co.nz?p=256595/)) | on-prem 版由 BriefCam 承载 |
| **Motorola / Avigilon** | Visual Alerts（on-prem 自然语言 + 生成式 AI，支持实时流）【厂商资料】([techxmedia](https://techxmedia.com/en/motorola-solutions-ai-video-security-integrated-platforms)) | 需 certified integrator |
| **Verkada** | AI-Powered Search / Alerts + Catalyst MCP【厂商资料】([verkada.com/blog](https://www.verkada.com/blog/ai-powered-search/)) | MCP 是「LLM 调 API」，非「LLM 看视频」 |
| **Pelco（Motorola）** | **Smart Analytics**：10 类目标行为事件，对接 VideoXpert / Genetec / Milestone；**ONVIF Profile M**；Elevate 应用层【厂商资料】([pelco.com](https://www.pelco.com/products/smart-analytics)) | **仍是目标/行为级，不含 LLM**；Pelco 主打 ONVIF 开放平台与 NDAA 合规 |
| **CVEDIA** | 无 LLM，但有**一键上报误检/漏检**用于模型迭代【厂商资料】([cvedia.com](https://cvedia.com/products/nx-witness)) | 单服务器最多 60 路；有 Armed Person / Fallen Person 检测 |
| **BriefCam** | **未发现 LLM/VLM 宣称**；核心是 VIDEO SYNOPSIS 渲染式摘要 | 按摄像头计费 + 依赖 NVIDIA GPU |

---

## 5. 国内厂商逐个分析

### 5.1 海康威视（观澜大模型）

**技术体系**【官方文档】([《海康观澜大模型白皮书(2026版)》新闻](https://www.hikvision.com/cn/NewsEvents/Newsroom/2026/2026-07-16) / [白皮书 PDF](https://webassets.hikvision.com/asset/400c079f19d343cda0b4d1239540a8c1.pdf) / [百度百科词条](https://baike.baidu.com/item/%E6%B5%B7%E5%BA%B7%E8%A7%82%E6%BE%9C%E5%A4%A7%E6%A8%A1%E5%9E%8B%E7%99%BD%E7%9A%AE%E4%B9%A6/68768962))：

- 四层结构：**基础大模型 → 垂类大模型 → 大模型产品 → 行业应用**。
- 基础大模型三类：**物联感知大模型**（视觉/光纤/音频/X光/毫米波）、**多模态大模型**（自然语言驱动的万物检测与识别、图文搜索、端到端推理）、**语言大模型**（面向专业智能体）。
- 规模【厂商宣称】：**90+ 垂直行业、2000+ 场景、600+ 智能化解决方案、上千款大模型软硬件产品**。
- **「多、快、准、省」** 四个维度中与我们最相关的是：
  - **准**：`周界防范误报率降低 90% 以上`、`工业微孔缺陷检出率 99.99%`、`安检场景 X 光检出率 97% 以上`、`主动视觉作业监管违章识别准确率提升至 95% 以上`【厂商宣称】。
  - **省**：`端边云三层协同架构支持按需部署——简单场景端侧解决无需全量上云，复杂任务端边云协同`；`通过大小模型协同技术适配前后端多种类型硬件设备`【厂商宣称】。
  - **推理优化**：`模型结构优化、模型压缩、知识蒸馏、Token 优化`。
- **多模态智慧摄像机**【厂商资料】([中国网报道](https://big5.china.com.cn/gate/big5/iot.china.com.cn/content/2026-07/20/content_43463665.shtml))：**内置 20 亿参数多模态大模型，集成 26T 算力**，「用户只需语言下达指令」。→ **这是「摄像机内置 VLM + 自然语言指令」的商用形态**。
- **枪球联动（双视角）**【厂商宣称】：全景镜头检测到目标 → 联动球机变倍观察 → **大模型对抓拍图片做分析复核** → 特殊作业场景违章识别准确率提升至 95% 以上；某钢铁厂案例**误报率下降 99.45%**。
  → **这几乎就是我们想要的范式：大模型只看「高价值裁剪图」，不看全帧。**

**交通场景案例（山西高速）**【厂商资料】([官方案例页](https://www.hikvision.com/cn/NewsEvents/SuccessStories/focus/shangxigaosu/))：

| 指标 | 数值 | 性质 |
|---|---|---|
| 事件类别 | 12 类交通事件（抛洒物、行人、违停、逆行、拥堵、抛锚等） | — |
| 平均检测准确率 | **98%** | 【厂商宣称】 |
| 逆行检准率 | **21.05% → 100%** | 【厂商宣称】 |
| 车辆抛锚检准率 | **80% → 100%** | 【厂商宣称】 |
| 告警时效 | 异常 **5 秒内**推送至指挥中心大屏；人工 **5 分钟内**处置 | 【厂商宣称】 |
| 告警量 | 一天实时分析预警 **600+ 条** | 【厂商宣称】 |
| 整体效果 | 效率提升 **80%+**，次生事故降低约 **30%** | 【厂商宣称】 |

> **重要警示**：客户原话是「**之前我们的系统对逆行的识别准确率比较低，大量异常要靠人工复核**」、「**由于逆行的误报比较多，等我们人工筛查发现时…导致连环剐蹭**」。这说明**传统小模型方案在该场景的误报率高到不可用**——这正是我们要用 VLM 复核解决的痛点。
> **同时也要看到**：逆行检准率从 21% 直接跳到 100%，这个跨度本身**很可疑**（100% 意味着零漏报零误报，在真实交通流中不现实）。**规划时应按「厂商宣称」处理，必须自行在真实点位复测。**

**AI 开放平台**【官方文档】([ai.hikvision.com](https://ai.hikvision.com/home))：基于观澜大模型开发场景化算法，**支持云边端多种部署方式**；算法生产（训练）+ 0 代码可视化**算法编排平台**（调整算法分析逻辑、在线测试、定制业务算法应用）；覆盖 9 大行业。
→ **「算法编排」是关键**：把「检测 → 规则 → 复核 → 上报」编排成可视化流程，说明工业界确实在把流水线当成可配置产品。

**能力边界（明确）**：
- ISAPI 输出为**枚举型属性 + 归一化 bbox**，无自由文本事件描述。
- 「视频结构化」是**目标/属性/预定义行为**层面，不是语义事件层面。
- 大模型事件检测以**专用服务器 + 专用算法包**形态交付，不是通用 API。

### 5.2 大华股份（星汉大模型）

**体系**【厂商资料】([PR Newswire 总裁访谈](https://www.prnasia.com/story/535131-1.shtml))：L 系列（语言）、**M 系列（多模态，推动 AI 从「对象识别」走向「场景理解」）**、V 系列（视觉，万物识别）。
> 厂商举例说明了 M 系列的差异：「在餐厅场景中，食物掉落后又被捡起放回盘中，原来 AI 只能看动作并不能判断有无违规，但大模型可以理解完整过程，并判断其属于不合规行为。」
→ **这正是我们要的「场景级/过程级」判读**，并且是国产厂商已在讲的概念。

**星汉大模型 2.0（智能交通）**【厂商资料】([荷兰交通展新闻](https://www.dahuatech.com/news/info/1201.html?page=4))：
- 实现「**感知—分析—决策—控制**」智能闭环；融合实时视频、交通流数据与**法规知识**。
- **融合法规知识**这一点对我们非常关键：**「逆行」「违停」不是纯视觉概念，而是「视觉 + 场景语义 + 法规知识」的联合判定**。
- 雷视融合 2.0：雷达+视频融合，单雷达速度准确率 **98% → 99.9%**；AI 自动校准将设备调试时间 **30 分钟 → 不足 5 分钟**。

**TB9000 智能视频分析服务器（交通事件检测）**【厂商资料】([安博会实测报道](http://mp.weixin.qq.com/s?__biz=MzA5NDEwMjgzNw==&mid=2651439486&idx=1&sn=1e123648e0e6fd780f513230f9e9e8e2&chksm=8a4200b6bf5cfd1c1792f1a851b536ce0c46eb6ee31c04a88787519885de43c189b092b4726a#rd))：

| 能力 | 描述 | 性质 |
|---|---|---|
| 事件库 | 车辆违停、逆行、拥堵、异常闯入等 **20+ 类** | — |
| 多模态融合 | 视觉特征 + 文本描述对齐，理解上下文（如「如何造成拥堵」） | — |
| 文搜功能 | 通过文本描述快速定位视频中特定事件 | 【厂商宣称】 |
| 定位精度 | **时空上下文建模，将交通事件定位误差压缩至 0.5 米以内** | 【厂商宣称】 |
| 轨迹还原 | 宁波交管项目实现**厘米级轨迹还原** | 【厂商宣称】 |
| 秒级上报 | 隧道内/高架均可过车留痕与异常事件秒级上报 | 【厂商宣称】 |
| 抗干扰 | 强光/逆光/恶劣天气/低光照下目标特征不丢失 | 【厂商宣称】 |
| 语义区分 | 能判「机动车侧翻」，而传统算法无法区分追尾/正面碰撞/其他 | 【厂商宣称】 |
| 误报压降 | 高速公路事件检测**无效报警压降达 70%**，处置由分钟级→秒级 | 【厂商宣称】 |

> **对我们的价值**：「**大模型理解「前因后果」而非只判现象**」+「**融合法规知识**」+「**多模态（图像+文本）对齐**」这三点，是我们要做「逆行/违停/抛洒物」等「有法规语义的事件」时最应该借鉴的思路。
> **能力边界**：TB9000 是**专用硬件服务器 + 专用算法**，文案搜索是「文本描述定位事件」而非通用 VQA。

### 5.3 商汤（SenseNova-Vision）

【厂商资料】([商汤官网新闻](https://sensetime.com/cn/news/51170760/) / [新京报](https://www.bjnews.com.cn/detail/1784770833129738.html) / [第三方测评汇总](https://freeai.help/blog/yi-ge-7b-mo-xing-gan-diao-le_zh))：

- **2026-07-13 全面开源** SenseNova-Vision「理解生成统一视觉大模型」。核心理念：「所有经典视觉任务（目标检测、图像分割、深度预测、3D 重建）由此实现原生统一」，「**用语言直接定义新视觉任务**」。
- 开源物：
  - 代码 `github.com/OpenSenseNova/SenseNova-Vision`（Apache 2.0）
  - 权重 `huggingface.co/sensenova/SenseNova-Vision-7B-MoT`（**CC BY-NC 4.0 —— 仅限非商用！**）
  - 语料 `SenseNova-Vision-Corpus-50M`（5000 万条指令-响应对）
  - 论文 `arxiv.org/pdf/2607.06560`
- **第三方整理的公开成绩**（对比 COCO / Cityscapes / 分割 / 深度等公开集）：

| 任务 | SenseNova-Vision | 备注 |
|---|---|---|
| COCO 检测 | **53.7** | 领先通用视觉模型 |
| Cityscapes 语义分割 | **71.2** | — |
| 指代分割 | **81.3** | — |
| NYUv2 深度 δ1 | **98.1** | — |
| 通用分割 mIoU | **48.8 / 64.0** | **落后于 X-SAM** |
| MMMU（通用多模态） | **0.42** | **低于底座 Bagel 的 0.55**（因向视觉特化） |

> **诚实的结论**：模型在「结构化视觉理解」上确实强，但**通用分割与通用多模态推理存在明确取舍**，且**这些数字来自第三方对公开 benchmark 的整理，不是安防视频事件评测**。它**不能**直接支撑「视频事件检测准确率」的任何结论。
> **对商业化的风险**：权重 **CC BY-NC 4.0（禁止商用）**，做商业产品必须获得额外授权。**这是采购/自研选型时必须先解决的问题。**

**视频分析赛道地位**【厂商宣称】([商汤官网](https://sensetime.com/cn/news/51170760/))：「连续十年蝉联中国视觉 AI 市场份额第一，并在 **2025 年首次登顶视频分析赛道全球市场份额第一及亚太第一**」——引用第三方市场数据，原始报告未直接查证。

**绝影 / SenseCore**：绝影为安防/城市治理方向的算法与平台；SenseCore 商汤大装置提供「训推一体」AI 云（SSP 算力池、AI 云计算、AI 云存储），支持国产异构算力与 K8s。
> **边界**：本次检索**未找到**绝影或 SenseCore 的**公开 API 文档级**视频结构化 schema 与端到端延迟承诺。相关数字多为市场地位宣称。

### 5.4 华为（好望 / 盘古 CV / 华为云 VI）

**盘古 CV 大模型矩阵**【官方文档】([华为云 ModelArts 文档](https://support.huaweicloud.com/usermanual-pangulm/pangulm_04_0243.html))：

| 模型 | 任务 | 部署 |
|---|---|---|
| `Pangu-CV-物体检测-S-V3` | 全目标检测（积水、占道经营、人员离岗、动植物、工业缺陷） | 全量微调 / 在线推理 / **边缘推理**，1 卡起训 1 卡部署 |
| `Pangu-CV-目标跟踪-V3` | 检测+提取+识别+跟踪 | 同上 |
| `Pangu-CV-万物检测-V2` | 已知 + **未知类别**泛化；3 亿模型 1 卡、44 亿 2 卡 | 同上 |
| `Pangu-CV-视觉交互检测-V3` | **开集训练，支持文本提示或视觉提示检测任意目标**，可检测未见类别 | 同上 |
| `Pangu-CV-异常检测-V3` | 闭集 + 开集两版；闭集用自研 PanguFormer + 多教师蒸馏；**开集基于工业大一统预训练 + CLIP 泛化能力，零样本可用** | 同上 |

→ **`视觉交互检测-V3` 是最接近「自然语言定义检测」的国产模型**，与 NVIDIA VSS 用 Grounding DINO 的位置完全对应。

**视频推理的部署形态（关键边界）**【官方文档】([创建 CV 大模型部署任务](https://docs.hcsoecology.huaweicloud.com/zh-cn/usermanual/pangulm/pangulm_04_0095.html))：
- 支持视频推理的模型：`Pangu-CV-目标跟踪-2.1.0`、`物体检测-S-2.1.0`、`物体检测-N-2.1.0`、`**异常检测-2.1.0**`、`**事件检测-2.1.0**`、`实例分割-2.1.0`。
- **「视频推理不支持通过 API 进行调用」**——需在部署任务环境变量中设 `ADDRS` 传 RTSP 地址，**推理结果需登录容器用 `docker ps` 查日志获取**。
- 边缘推理卡：**D310P**（D910B3 推理**不支持视频流**）。
- 部署方式：云上部署 / **边缘部署**（选边缘池、自定义 CPU/内存/Ascend 卡数量、实例数）。

> **明确边界**：华为的 CV 大模型视频推理目前是「**部署任务 + 读日志**」的工程化形态，**不是可编程 API**。如果我们要集成华为作为复核后端，需要自建一层封装。

**华为云盘古 AI 视频服务 AVS**【厂商资料】([盘古大模型 AVS 方案页](https://pangu.huaweicloud.com/gallery/solutions/pangu/avs.html))：
- **100+ 自研核心算法**，覆盖智慧园区、明厨亮灶、城市治理、应急管理、交通、水务、智慧零售。
- **准确度升级**：`盘古 CV 大模型 Inside 改造 100+ AI 视频算法`；举例——**烟火检测误报降低 10 倍**，**人数统计精度提升 10%**。
- **性能**：`昇腾 310p 并发处理路数可达 T4 的 1.5 倍，最高单卡 65 路`。
- **边云协同**：「将算力下沉至边缘，降低视频数据传输的带宽和处理压力……同时云上算法的更新可以同步到边缘节点，实现算法在线升级」。
- **视频解译场景**（最接近我们要做的事）：
  > 「交互自然，全域分析：**无需预设，用户任意输入语句，平台检索出结果。用户输入命令，平台对全域摄像头进行整体 AI 分析并输出报告。还能够主动上报并描述所发生的事件。**」
  > 「开箱即用的万物理解，无需额外训练的自定义标签……用户基于自身业务诉求可以添加自定义标签且**在预训练的大模型基础上无需额外训练**。」
  > 「**高性价比的推理性能，小样本的敏捷训练**：和常规视觉万物检测大模型相比，**视频解译大模型单卡推理性能能到其百倍水平**……单个视频解译大模型约等于 100 个小模型同时跑推理。」
  > 「用户如果想进一步提升精度，**仅需要在平台进行检索结果正负反馈**，敏捷快速的对目标场景进行训练、提升精度。」
- 图像场景承诺：「**不存储用户数据，内存态推理后立即销毁**」。

> **这是国内厂商中最接近我们目标形态的产品描述**：「任意输入语句 → 全域检索」「主动上报并描述事件」「自定义标签免训练」「正负反馈敏捷训练」。
> **但**：这些是**方案页宣称**，未找到开发者文档级的 API 契约、延迟数字、评测集说明。**采购前必须索要 API 文档与实测。**

**好望商城 / 华为好望（商业侧）**：本次检索未获得「好望」侧视频事件 API 的公开技术文档细节，**未公开**。

**云鼎矿山行业大模型（基于盘古 38B）**【厂商资料】([闪电新闻](https://iapp.shxrmtzx.com/share/YS05Ny00NTIzNDk3Mw.html))：边缘端宣称实现「高精度—低算力—强实时」，可在低照度、粉尘遮挡、弱网断网环境实时识别风险并告警；**兴隆庄煤矿稳定运行超 18 个月，报警准确率 95% 以上，监控覆盖率 100%**【厂商宣称】。→ 这是国产「端侧大模型 + 弱网实时告警」的可行性信号，但同样缺评测方法。

### 5.5 旷视（Construction 虎图 / 魔方 / 鸿图）

**AIoT 产品体系**【官方文档】([megvii.com](https://www.megvii.com))：智慧建筑操作系统「旷视盘古」、人脸识别门禁「旷视神行」、**智能分析盒「旷视魔方」**、AIoT 智能服务器「旷视幻方」、计算应用一体机「旷视鸿图」、智能网络摄像机；底层是自研 AI 生产力平台 **Brain++**（MegEngine 算法 + MegCompute 算力 + MegData 数据）。

**「旷视魔方智能体分析盒」——本报告认为这是国内最接近我们目标形态的公开产品**【厂商资料】([megvii.com/agent/product/mofang))：

| 维度 | 内容 |
|---|---|
| **核心形态** | 边缘侧高性能视觉 AI **大模型分析产品**，内置大模型智能体服务；**私有化部署**（基于 MegCube-B5Z32-411） |
| **技术范式** | 内置 **VLM 大模型**（动态适配任意场景视频分析，无需算法训练）+ **零样本智能体**（用户自定义检测算法，**支持 Prompt 微调**） |
| **两种分析模式** | **「是否判断模式」用于事件检测**；**「属性提取模式」用于结构化输出** |
| **处理方式** | **视频抽帧分析**；智能事件结果**实时上报或以报告形式上报** |
| **开放接口** | **WSAPI / WEBAPI 完全开放**，支持 HTTP/WS 告警上报、GB28181 视频推送 |
| **利旧** | 支持 RTSP 接入原有摄像头，H.264/H.265 |
| **图片分析 API** | 支持单图智能体解析，**可用于大小模型协同** |
| **算力与并发** | 八核处理器 + **72T@INT4**；**最高支持 32 路 1080P 视频流分析** |
| **大小模型协同** | 「单一设备可同时运行 CV 小模型和大模型，**小模型实时分析的结果可以送至智能体做二次业务分析**」 |
| **上报形态** | 「实时推送单 AI 事件分析结果，**或生成日报总结上报**，方便中心侧进行二次业务过滤与监管」 |

**产品文档里明确承认的客户痛点**（这段话基本就是我们的问题陈述）：
> 「长尾适配周期长——行业长尾需求泛化，传统 AI 算法需训练，场景适配周期长、成本高」
> 「新需求需二次开发——数据格式固化，无法按业务需求定制结构化结果」
> 「人工介入成本高——如已有小模型由于工勘不适配或复杂场景下模型能力不足而带来较多重复的误报信息」

> **结论**：**「小模型实时检测 → 结果送智能体二次业务分析 → 输出『是否判断』或『属性提取』两种结构 → HTTP/WS 实时上报或日报汇总」**，就是我们想要的三段式架构，旷视已经把它做成了商品。
> **不足**：
> 1. **32 路 1080P 明确定位为「非实时监管的自动化安全巡检场景」**（厂商原文：「完美契合**非实时**监管的自动化安全巡检场景需求」）→ **不能假设它能支撑 32 路的实时事件判读**，实时并发能力需实测。
> 2. **未公开任何准确率/误报率数字与评测集**。
> 3. 「零样本」的 VLM 在**长尾事件上的实际准确率未知**。

**其他信息**：旷视为 `GB/T 44297-2024` 起草单位之一【官方文档】([标准信息平台](https://std.samr.gov.cn/search/orgOthers?q=%E8%A7%86%E9%A2%91%E5%9B%BE%E5%83%8F%E4%BF%A1%E6%81%AF%E6%99%BA%E8%83%BD%E5%88%86%E6%9E%90%E4%B8%8E%E5%85%B1%E4%BA%AB%E5%BA%94%E7%94%A8%E6%8A%80%E6%9C%AF%E5%9B%BD%E5%AE%B6%E5%B7%A5%E7%A8%8B%E5%AE%9E%E9%AA%8C%E5%AE%A4))。「Construction 虎图」本次检索**未获取**公开技术文档，**未公开**。

### 5.6 云从 / 格灵深瞳 / 宇视

- **宇视**：为 `GB/T 44297-2024` 起草单位之一【官方文档】([标准信息平台](https://std.samr.gov.cn/search/orgOthers?q=%E8%A7%86%E9%A2%91%E5%9B%BE%E5%83%8F%E4%BF%A1%E6%81%AF%E6%99%BA%E8%83%BD%E5%88%86%E6%9E%90%E4%B8%8E%E5%85%B1%E4%BA%AB%E5%BA%94%E7%94%A8%E6%8A%80%E6%9C%AF%E5%9B%BD%E5%AE%B6%E5%B7%A5%E7%A8%8B%E5%AE%9E%E9%AA%8C%E5%AE%A4))；产品线覆盖前端采集、边缘计算与中心平台（AIoT）。
- **云从、格灵深瞳**：本次检索**未获取**到公开开发者文档级的视频结构化 schema、事件检测 API 或评测数字。行业整理文章提及两者在行为分析/客流统计方向有算法优势【第三方整理】([网经社](https://www.100ec.cn/brand/2629367.html))，但**无可核验的一手技术资料**。
> **诚实结论**：这三家在本次调研中**没有可引用的公开技术证据**。若要评估，需走厂商直接沟通或 POC。

### 5.7 国内云厂商视频 API

| 厂商 | 产品 | 输出粒度 / schema | 关键边界 |
|---|---|---|---|
| **腾讯云** | 视频处理 MPS【官方文档】([产品功能](https://cloud.tencent.com/document/api/460/36402)) | 智能识别：**人脸识别 / 语音识别 / 文字识别 / 帧标签识别 / 片头片尾识别**；帧标签覆盖**人物、风景、人造物、建筑、动植物、食物等 9 大类**，**支持在标签体系基础上自定义标签（迁移学习）**；智能分析：**分类识别（19 大类，需定制费）/ 视频标签（取前 5 项）/ 智能封面 / 智能审核** | **ROI 智能识别当前仅支持直播流**（离线需联系官方）；**面向内容与直播，不是安防事件** |
| **腾讯云** | VITA 视频理解【厂商资料】([腾讯云开发者](https://developer.cloud.tencent.com/article/2694906?policyId=1004)) | 分镜拆解输出：**时间范围 / 画面元素 / 详细描述 / 镜头景别 / 拍摄方式 / 拍摄角度**；视觉输入统一放缩到 **448×448**；单次最高支持 **600MB** 视频；长视频处理性能较传统提升 **10 倍以上** | **媒体域**；非实时安防 |
| **阿里云** | 视觉智能开放平台 VIAPI【官方文档】([API 概览](https://help.aliyun.com:443/zh/viapi/developer-reference/api-overview)) | `DetectVideoIPCObject`（视频目标检测）；视频理解 `videorecog`：`GenerateVideoCover`、`DetectVideoShot`（镜头切分点）、`RecognizeVideoCastCrewList`（OCR）、`SplitVideoParts`（**按镜头和主题多维度拆条并摘要描述，返回边界时间点**）、`EvaluateVideoQuality`；视频分割 `SegmentVideoBody`（人像 mask 序列）；人体分析：检测/姿态/人流统计/行为识别 | 内容域；**未见实时流式事件接口说明** |
| **百度智能云** | 视频内容分析【官方文档】([ai.baidu.com/tech/video/vca](https://ai.baidu.com/tech/video/vca/)) | 输出**场景、公众人物、地点、实体、关键词**等结构化标签；智能封面；精彩视频分析（场景切分 + 音频特征 → 高光时刻） | **支持公有云 API / 私有化本地部署 / 混合云**；支持**自定义分析模板、自定义库、自定义标签**；**未见安防事件级 schema** |
| **华为云** | 视频智能分析服务 VIAS + 盘古 AVS【厂商资料】([盘古 AVS](https://pangu.huaweicloud.com/gallery/solutions/pangu/avs.html)) | 100+ 自研算法；**视频解译**支持任意语句全域检索 + 主动上报事件描述 + 自定义标签免训练 + 正负反馈敏捷训练 | **API 契约与延迟未公开** |

> **整体判断**：国内云厂商的视频 API **几乎全部是「内容理解/媒体」范式**，面向的是内容库、封面、审核、剪辑，而非「实时安防事件」。**我们不应指望国内公有云 Video API 提供实时事件判读能力**；这类能力要么在厂商的私有化安防平台里（海康/大华/华为好望/旷视魔方），要么得自建。

---

## 6. 海外 VMS / AI 监控产品能力矩阵（速览）

| 产品 | 任务类型 | 技术范式 | 实时 / 延迟 | 开放词汇 / 自然语言 | 多摄关联 | 误报控制 | 公开准确率 |
|---|---|---|---|---|---|---|---|
| **BriefCam** | 检测/分类/检索/摘要/统计 | VIDEO SYNOPSIS 渲染式摘要 + 深度学习检索 + 规则告警 | 事后审阅为主；告警可实时 | 属性能筛（颜色/类别），**无自由文本** | Appearance Similarity（外观相似，ReID 类）；LPR | 属性筛选、规则告警 | **未公开**；第三方评价「检测精度依赖配置与基线」【第三方】([rfp.wiki](http://www.rfp.wiki/retail-ecommerce/retail-loss-prevention-software/briefcam)) |
| **Avigilon (Motorola)** | 检测/分类/异常/搜索 | 摄像头端自学习 + teach-by-example；Visual Alerts 用 VLM 生成文本告警 | 摄像头端实时；Visual Alerts 支持实时流 | **是**（Visual Alerts，自然语言 + 生成式解释 + 置信度） | **Appearance Search**（跨摄外观检索） | teach-by-example 反馈训练；Focus of Attention 排序 | **未公开**（第三方页面称「误报最多降 90%、准确率提升 80%+」，**来源可疑，未采信**） |
| **Verkada** | 检测/搜索/告警/时间线 | 基座多模态模型 + 自研预计算模型（缓存） | 混合云；带宽 20~50 Kbps/路 | **是**（AI-Powered Search / Alerts） | AI-Powered Unified Timeline（地图式跨摄轨迹） | **灵敏度滑杆 + 预计日告警量**；query moderation | 误报降 95%、80% 告警 1 分钟内处理【厂商】；**fighting detection 实测失效**【第三方】 |
| **Nx Witness** | 检测/计数/事件（插件） | 第三方插件（Nx Metadata SDK / REST） | 插件在 media server 内，取决于硬件 | 取决于插件 | 取决于插件 | 取决于插件 | **未公开** |
| **Genetec** | 检测/搜索/轨迹（平台集成） | 生态插件 + 2026 自然语言搜索 | 平台级 | 2026-02 起自然语言搜索【第三方汇总】 | 轨迹分析 | 取决于集成 | **未公开** |
| **Aimetis (Senstar)** | 运动/追踪/遗留/PTZ/入侵 | 经典背景建模 + 轮廓分割 + 规则 | 实时；Analysis FPS 可低于录制帧率 | **无** | 弱（无 ReID） | **Motion Mask / Alarm Mask 双区域**、9 种算法可调、最小像素尺寸、背景学习时长等【厂商】 | **未公开**；IPVM 指出「默认参数几乎不漏报但容忍误报」【第三方】([IPVM](https://ipvm.com/reports/aimetiss-video-analytic-optimization-examined)) |
| **Ambient AI** | 开集事件/推理/摘要/检索 | **边缘推理型 VLM（Pulsar）**，开集 | 边缘实时 | **是**（Activity Notifications 自然语言定义事件；Semantic Search） | 跨摄事件线索串联（Agentic Investigations） | 24/7 人工复核低置信度告警；hard negative mining | 误报降 95%【厂商】；**「超 GPT-5/Gemini 2.5 Pro」为厂商宣称，无第三方复现** |
| **Actuate** | 入侵/枪械/人群/跌倒/火烟/PPE/占用 | **多模型串联 + 纯云 + 事件触发** | 实时；视频确认仅在报警后触发 | 无 | 弱（无跨摄 ReID） | 多模型融合；灵敏度阈值；**降本 60%** | 误报降 95%+【厂商，方法学未公开】 |
| **EagleEye AI** | 云端 AI 监控 | **未公开**（仅第三方市场表提及） | 未公开 | 未公开 | 未公开 | 未公开 | **未公开** |
| **JCI / Tyco** | — | **未公开**（仅第三方市场表提及） | — | — | — | — | **未公开** |
| **Pelco (Motorola)** | 分类/行为/占用 | **10 类目标行为事件**，对接 VideoXpert/Genetec/Milestone，ONVIF Profile M | 实时 | **无 LLM** | 无 | 场景遮罩 + 配置工具 | **未公开**；第三方实测发现 Uniview 相机对停放车辆误报频发【第三方】([IPVM](https://s.ipvm.com/uploads/embedded_file/3a4ce5a424abb7651f908b17296c728024cb1789415aba6e2e4cadd34a9dae99/08556688-34c8-48d5-bc01-22a2aa8a674d.pdf)) |
| **Veeson** | 货架/出入口/结账行为 | 专用零售 CV | 实时 | 无 | 无（**明确不用人脸识别**） | — | **未公开** |
| **SensAI** | — | **本次检索未获取有效信息** | — | — | — | — | **未公开** |
| **DeepSeaAI** | — | **检索结果全部指向同名但无关的公司**（荷兰海事优化 DeepSea / MBARI 深海视频 Python 包）。**该产品未找到公开技术文档** | — | — | — | — | **未公开** |

---

## 7. 平台 / 开发框架

| 框架 | 范式 | 实时能力 | 开放词汇 | 输出与集成 | 关键边界 |
|---|---|---|---|---|---|
| **NVIDIA VSS** | VLM + LLM + RAG（CA-RAG / Graph-RAG）+ DeepStream CV | **RT-CV 端到端 < 100 ms**（RTX 6000 PRO SE，4 路）；告警复核 **1.01 s**；检索 **2.24 s** | **是**（Grounding DINO 开集 + 自然语言） | 微服务化（`rt-cv / rt-vlm / rt-embed / alert / vios / video-summarization / sdrc / analytics`），Kafka/ES/Redis/WebSocket | **Jetson Orin NX 8GB 跑不满 30 FPS**（RT-DETR ResNet50 1080p FP16，trtexec 峰值约 29 inf/s，流水线 21~24 FPS）；**不在官方验证平台清单**；AGX Orin 容器需 **48GB 磁盘** |
| **NVIDIA DeepStream** | GStreamer + TensorRT + 跟踪 + 消息总线 | 单 Jetson Orin 可 30+ 路 1080p（ResNet 级模型）；L4 68 路 H.264 / 81 路 H.265 @1080p30；DeepStream 9.2：RTX PRO 6000 SE **1524 fps**、L40S **1114 fps**（PeopleNet 2.6.3 + tracker，约 50 / 37 路 @30fps，10fps 时约 3 倍） | 通过 Grounding DINO / TAO 接入 | `nvstreammux / nvinfer / nvtracker / nvdsosd / nvmsgconv+nvmsgbroker` | **NVDEC 数量是硬瓶颈**（单 RTX 3070 仅 1 个 NVDEC → 约 12~14 路封顶）；`batched-push-timeout` 必须配成 `1000000/max_fps` |
| **Intel DL Streamer** | GStreamer + OpenVINO（CPU/GPU/NPU） | 单条 `gst-launch` 命令起流水线；支持多流多传感器（Mux/demux 数十路 RTSP + LiDAR + 雷达点云） | **是**：`gvagenai` 可跑 MiniCPM-V / CLIP / Whisper；2026.0 新增**开放词汇检测**与 **VLM Alerts** 样例 | **GstAnalytics** 元数据标准（可与其他 GStreamer 工具互通）；`gvametapublish` 直发 MQTT / Kafka | MIT 许可；main 分支标注为 unstable，生产需用 Release 版；`gvamotiondetect` 等已并入 `gstvideoanalytics` |
| **Intel Geti** | 训练/标注/导出平台 | — | — | 可导出 ONNX/OpenVINO IR 给 DL Streamer | 与 DL Streamer 是「训练端 ↔ 部署端」关系 |
| **AWS Rekognition** | 检测 + 分段（技术线索/镜头） | 异步批处理为主；流式已对新客户关闭 | **无**（固定标签集；Custom Labels 需自行训练） | `StartSegmentDetection` / `GetSegmentDetection`，SMPTE 时码 + 帧号 | **流式与批量图像分析 2026-04-30 起不对新客户开放** |
| **Azure AI Video Indexer** | 30+ 模型（视觉+音频） | 异步（Upload + Get Video Index） | 有限（OCR + 标签） | 场景/镜头/关键帧三级 JSON；可 `includeSummarizedInsights=false` | 面向媒体库；**官方未见单价与端到端延迟** |
| **GCP Video Intelligence** | 标签/跟踪/场景切换/转写 | 异步 + 流式 | 无 | video/shot/frame 三级标签 | **2026-09-14 弃用，2027-09-14 关闭** |
| **阿里云 VIAPI** | 目标检测/镜头切分/拆条摘要/人体 | 异步 | 无 | 镜头切分点、拆条边界 + 摘要 | 内容域 |
| **百度智能云 VCA** | 标签/封面/高光 | 异步；支持私有化 | 支持自定义模板与自定义库 | 结构化标签 | 内容域 |
| **腾讯云 MPS / VITA** | 智能识别/分镜拆解 | 异步 + 直播（ROI） | 无 | 分镜结构（时间范围/元素/描述/景别/运镜/角度） | 内容与直播域 |

---

## 8. 边缘硬件与「端云协同」的工业界实际形态

### 8.1 结论先行：**「边缘结构化 + 事件触发的大模型复核」是压倒性共识**

证据链：
1. **AWS 关闭云端流式分析**（2026-04-30 起对新客户关闭）【官方文档】([availability changes](https://docs.aws.amazon.com/rekognition/latest/dg/rekognition-availability-changes.html))。
2. **AWS 关闭 Google 也弃用专用 Video API** → 专用云端视频分析不被看好【官方文档】([GCP deprecations](https://docs.cloud.google.com/video-intelligence/docs/deprecations?hl=zh-tw))。
3. **海康**：端边云三层协同，「简单场景端侧解决无需全量上云，复杂任务端边云协同」【厂商宣称】([白皮书](https://webassets.hikvision.com/asset/400c079f19d343cda0b4d1239540a8c1.pdf))。
4. **华为**：盘古 AVS「将算力下沉至边缘……云上算法更新同步到边缘节点」【厂商宣称】([盘古 AVS](https://pangu.huaweicloud.com/gallery/solutions/pangu/avs.html))。
5. **Ambient.ai**：Always-On Edge Reasoning【厂商宣称】([tmcnet](https://www.tmcnet.com/usubmit/2025/11/19/10293511.htm))。
6. **Verkada**：混合云，摄像头端分析，20~50 Kbps/路【厂商宣称】([verkada](https://verkada.com/blog/leading-cloud-video-security/))。
7. **Actuate**：纯云，但**事件触发**（仅在报警后做视频确认，成本降 60%）【厂商宣称】([CIO Bulletin](https://www.ciobulletin.com/magazine/actuate-threat-detection-systems))。
8. **旷视魔方**：单设备同时跑小模型 + 大模型，小模型结果送智能体二次分析【厂商宣称】([megvii](https://www.megvii.com/agent/product/mofang))。

### 8.2 硬件档位（2026-10 价目，供选型参考）

| 器件 | 算力 | 功耗 | 价格 | 适用 |
|---|---|---|---|---|
| **Hailo-8 (M.2)** | **26 TOPS INT8** | 2.4~3.3 W typ / 8.65 W TDP | **$169** 模块 / $191.25 套件（Mouser） | CNN 视觉、多路检测；**on-chip memory 架构面向 CNN 规模** |
| Hailo-8L (M.2) | 13 TOPS INT8 | 1.4~1.9 W typ / 6.6 W TDP | $85 | 单模型头 @30fps |
| **Hailo-10H (M.2)** | **40 TOPS INT4 / 20 TOPS INT8** | 2.5 W typ | $238.75 套件，4 GB LPDDR4 | **生成式负载**（LLM/VLM/diffusion）；带直连 DDR |
| **Jetson Orin Nano Super** | 67 sparse / 33 dense INT8 TOPS | 7~25 W | **$399** 开发套件（**2026-07 涨价最高 101%，原 $249**） | 单路/双路、延迟优先 |
| **Jetson AGX Thor** | **2,070 FP4 TOPS** | — | **$5,499** 开发套件（原 $3,499） | 高端边缘 |
| **RK3588**（瑞芯微） | 主控 NPU + M.2 扩展 | — | 边缘盒子整机 **¥2299 起**（朗锐 AIC-8311），4/8/16/32 路盒 **¥2999 起**（博瓦） | 信创/国产化、整机方案 |
| RK3588 + DEEPX DX-M1M | 合计 **31 TOPS** | — | — | 实测 **YOLOv5s 454.3 fps，RK3588 CPU 仅 2.75%** |
| RK3588 + Hailo-8 | 合计 **32 TOPS** | — | — | 实测 **YOLOv8s 84.7 fps，CPU 10.05%** |
| **瑞芯微 RV1126B / RK3576 / RK182X** | 3 TOPS / 6 TOPS / NPU+2.5~5GB DRAM | — | — | RV1126B 支持 **2B 以内大模型**；RK182X 支持 **3B/7B LLM 与多模态本地部署**（PCIe 2.0 / USB 3.0） |
| **华为昇腾 310P** | — | — | — | 盘古 AVS 宣称并发达 T4 的 **1.5 倍**，最高单卡 **65 路**【厂商宣称】 |

来源：【第三方汇总】([forasoft 边缘 AI 选型](https://www.forasoft.com/blog/article/edge-ai-video-surveillance-architecture-2026)、[瑞芯微算力卡实测](https://www.52solution.com/news/80063533)、[Hailo-8 vs 10H](https://www.geniatech.com/hailo-8-vs-hailo-10h/)、[瑞芯微官网](https://www.rock-chips.com/))。

> **Hailo-8 vs Hailo-10H 的关键结论**（【第三方分析】([geniatech](https://www.geniatech.com/hailo-8-vs-hailo-10h/))）：Hailo-10H 的 40 TOPS 是 **INT4** 口径，Hailo-8 的 26 TOPS 是 **INT8** 口径；换算到同一精度后 **Hailo-10H 的 INT8 等效性能低于 Hailo-8**。Hailo-8 的片上存储架构为 CNN 规模视觉模型设计，**实际跑不动 LLM**；Hailo-10H 的直连 DDR 才是为 LLM/VLM 设计的。
> **对我们的意义**：**「边缘小模型」与「边缘大模型」在硬件上是两套完全不同的选型**。想跑 VLM 复核，要么走云端/中心，要么上 Hailo-10H / Jetson Thor / 昇腾这类带足够内存的方案。

### 8.3 端到端延迟的实测数据（务必注意口径差异）

| 场景 | 延迟 | 来源与口径 |
|---|---|---|
| DeepStream + YOLO11，8 路 RTSP，Jetson Orin NX 16GB | **15~20 秒**（用户未调优）；NVIDIA 工程师建议 `batched-push-timeout = 1000000/max_fps`、用高功耗模式 | 【第三方实测】([NVIDIA 论坛](https://forums.developer.nvidia.com/t/jetson-orin-nx-16gb-deepstream-7-1-ultralytics-yolo11-20-25-second-latency-between-the-source-rtsp-feeds-and-the-processed-output/352357)) |
| DeepStream 调优后（Orin NX + 工业相机，MAXN 模式） | **约 147 ms** 端到端（glass-to-glass 双秒表实测） | 【厂商自测】([oppila](https://www.oppila.in/blog/nvidia-deepstream-jetson-orin-nx-astroptix-orin-super-low-latency-vision-ai)) |
| VSS 3D Profile 行为分析 E2E（p50） | RTX 6000 PRO SE **70 ms**；DGX Spark **101 ms**；IGX Thor **138 ms** | 【官方文档】([3D Profile](https://docs.nvidia.com/vss/3.2.0/warehouse-docs/3D-profile.html)) |
| VSS Agentic search | 摄入 **0.079 s** / 检索 **2.24 s**（单 H100，33 路并发；博客 AI 摘要曾误写成 0.79 s / 330 路） | 【官方文档】([NVIDIA dev blog](https://developer.nvidia.com/blog/transform-video-into-instantly-searchable-actionable-intelligence-with-ai-agents-and-skills)) |
| VSS Alert verification | **1.01 s**（单 H100，147 路并发） | 同上 |
| VLM 单次推理（采样帧） | **约 150 ms 或更多 / 采样帧**；「**绝不要把 VLM 放进逐帧路径**，用采样帧 + 小延迟队列」 | 【第三方】([forasoft](https://www.forasoft.com/blog/article/real-time-video-processing-with-ai-best-practices?hl=en-US)) |
| 边缘 CV 推理延迟基准 | YOLOv11m@640：RTX 4090/L40S **~8 ms**（8~16 路@30fps）；Jetson Orin **~40 ms**（1~2 路）；Intel Xeon+OpenVINO **~80 ms**（1 路@15fps） | 【第三方】([forasoft](https://www.forasoft.com/blog/article/real-time-video-processing-with-ai-best-practices?hl=en-US)) |
| 海康山西高速 | 异常 **5 秒内**推送指挥中心 | 【厂商宣称】([案例页](https://www.hikvision.com/cn/NewsEvents/SuccessStories/focus/shangxigaosu/)) |
| 本项目现状 | 抛洒物约 **7 s**、逆行约 **20 s** | 本项目 AGENTS.md 内部实测 |

> **延迟口径警告**：147 ms 是「单路 + 工业相机直连 + 调优后」的**检测管道**延迟；7s/20s 是**包含事件聚合、VLM 复核、结果投递**的**端到端**延迟。**两者不是同一量纲，不能直接比较。** 规划时必须把延迟拆成四段预算：`边缘检测 → 事件聚合窗口 → VLM 复核排队 → 结果投递`。
> **逆行 20s 明显偏慢**，按 NVIDIA 数据（复核 1.01 s）推断，瓶颈大概率在**事件聚合等待窗口**或**复核排队**，应优先排查这两段。

---

## 9. 特别议题三：ReID / 以图搜人在国内安防的合规现状

### 9.1 法规与标准清单

| 依据 | 关键条款 | 来源 |
|---|---|---|
| **《人脸识别技术应用安全管理办法》**（网信办 + 公安部令第 19 号） | 2024-09-30 审议通过，2025-03-13 公布，**2025-06-01 施行** | [中国政府网](https://www.gov.cn/zhengce/zhengceku/202503/content_7016075.htm) |
| 备案公告 | 2025-05-30 发布；存量达 10 万人者须在 **2025-07-14 前**完成备案；线上系统 `https://grxxbh.cacdtsc.cn` | [中国网信网](https://www.cac.gov.cn/2025-05/30/c_1750315544241157.htm) |
| **《公共安全视频图像信息系统管理条例》** | 地方政府文件引用的上位依据 | [闵行区实施细则](https://zwgk.shmh.gov.cn/mh-xxgk-cms/website/mh_xxgk/xxgk_qsjj_bmwj_bbmf/content/5c4c8c22-8831-4ab8-bcb5-1eeb69f9c884.htm) |
| `GB/T 44297-2024` | 数据项 schema（21 类 / 427 项） | [标准信息平台](https://std.samr.gov.cn/search/orgOthers?q=%E8%A7%86%E9%A2%91%E5%9B%BE%E5%83%8F%E4%BF%A1%E6%81%AF%E6%99%BA%E8%83%BD%E5%88%86%E6%9E%90%E4%B8%8E%E5%85%B1%E4%BA%AB%E5%BA%94%E7%94%A8%E6%8A%80%E6%9C%AF%E5%9B%BD%E5%AE%B6%E5%B7%A5%E7%A8%8B%E5%AE%9E%E9%AA%8C%E5%AE%A4) |
| `GB 35114` / `GA/T 1788.1-.2-2021` / `GA/T 1756-2020` | 公共安全视频监控联网信息安全要求 / 公安视频图像信息系统安全技术要求 / 公安视频监控人像人脸识别应用技术要求 | [标准信息平台](https://std.samr.gov.cn/search/orgOthers?q=%E8%A7%86%E9%A2%91%E5%9B%BE%E5%83%8F%E4%BF%A1%E6%81%AF%E6%99%BA%E8%83%BD%E5%88%86%E6%9E%90%E4%B8%8E%E5%85%B1%E4%BA%AB%E5%BA%94%E7%94%A8%E6%8A%80%E6%9C%AF%E5%9B%BD%E5%AE%B6%E5%B7%A5%E7%A8%8B%E5%AE%9E%E9%AA%8C%E5%AE%A4) |
| `GB/T 38662-2020` | 人脸识别系统技术要求（性能、安全、活体检测） | 第三方检测机构引用 |

### 9.2 对 ReID / 跨摄追踪的具体约束

**第 8 条（存储与传输）**【官方文档】([办法全文](https://www.gov.cn/zhengce/zhengceku/202503/content_7016075.htm))：
> "除法律、行政法规另有规定或者取得个人单独同意外，人脸信息应当**存储于人脸识别设备内，不得通过互联网对外传输**。除法律、行政法规另有规定外，人脸信息的保存期限不得超过实现处理目的所必需的最短时间。"

**第 9 条（PIPIA）**：应用人脸识别前须做**个人信息保护影响评估**并记录，报告与处理记录**至少保存 3 年**；处理目的/方式变化或发生重大安全事件时须**重新评估**。

**第 10 条（非唯一验证）**：存在其他非人脸识别方式时，**不得将人脸识别作为唯一验证方式**；个人不同意时应提供其他合理便捷方式。

**第 13 条（区域限制）**：公共场所安装人脸识别设备应「为维护公共安全所必需」，**依法合理确定人脸信息采集区域，并设置显著提示标识**；**不得在宾馆客房、公共浴室、公共更衣室、公共卫生间等公共场所的私密空间内部安装**。

**第 15 条（10 万备案）**：存储数量达 10 万人之日起 **30 个工作日内**向所在地**省级以上网信部门**备案。

**第 19 条（术语）**：
- 「**验证个人身份**」= 一对一比对（1:1）。
- 「**辨识特定个人**」= 一对多比对（1:N）。
→ **这是判断合规义务的关键分界**。

### 9.3 对我们平台的直接含义（这节最重要）

1. **「以图搜人」（1:N）与 ReID 跨摄追踪（1:N 持续跟踪）风险等级相同，且 ReID 更高**——ReID 是「持续跟踪特定个人」，本身就是「辨识特定个人」；1:1 活体核验反而是较低风险的场景。
2. **跨摄 ReID 必然要求特征向量跨设备传输或集中存储** → 与第 8 条「人脸信息不得通过互联网对外传输」直接冲突。**因此国内版产品必须提供「ReID 关闭/可选/仅本地」开关。**
3. **建议的合规分级设计**：
   - **L0 无身份层**：只用外观属性（颜色、衣着、行为）与空间几何 → 合规风险最低，**应作为默认形态**。
   - **L1 站内 ReID**：特征向量不出站点（存于本地边缘设备），只在**同一站点内**做跨摄关联 → 需 PIPIA + 显著标识 + 不跨互联网。
   - **L2 跨站点人脸检索**：需 PIPIA、达到 10 万需备案、需最小必要与告知同意、需单独授权。
   > Ambient.ai 明确「**不做人脸识别**、信号来自行为与上下文而非身份」【厂商资料】([Summify](https://summify.io/discover/building-the-see-something-say-something-ai-for-every-camera))，正是 L0 路线；这在国际与国内都是最稳妥的默认。
4. **我们列的事件里，「精神病人持大棒」「轻生倾向跳桥」这类涉及对**特定个人**的判断与持续跟踪的，即使技术上做得到，也必须做成 L0（行为/姿态/意图描述）+ 可选 L1（站内跨摄）**，并把「不存储人脸特征向量」作为默认承诺写进产品设计。
5. **别把「以图搜人」当卖点写成默认能力**。国内市场的现实是：合规成本 > 技术收益。**「站内跨摄、不出网、可关闭」是可写进方案的合规叙事**。

### 9.4 ReID 技术本身的真实天花板（公开 benchmark）

**关键提醒**：以下是**学术 benchmark**，真实安防场景的数字要低得多（遮挡、光照、衣着变化、跨时段）。

| 数据集 | 方法 | Rank-1 | mAP | 来源 |
|---|---|---|---|---|
| **MARS**（视频 ReID） | NLAM（时空注意力） | **86.3%** | — | [MDPI Applied Sciences](https://www.mdpi.com/2076-3417/10/15/5385/html) |
| **MARS** | DFML（弱监督 tracklet） | 63.91% | — | [Lacuna 论文页](https://lacuna.tiptreesystems.com/work/weakly-supervised-tracklet-person-re-identification-by-deep-feature-wise-mutual/wrk_6e5500ab3f2283980bd704f230b56d) |
| **MARS** | CCM（无监督 + 全局网络约束） | **65.3%** | 41.2% | [UCR VCG 论文 PDF](https://vcg.ece.ucr.edu/sites/g/files/rcwecm2661/files/2020-12/Exploiting_Global_Camera_Network_Constraints_for_Unsupervised_Video_Person_Reidentification_Revised_Version.pdf) |
| **MARS** | TAUDL（无监督 tracklet 关联） | 32.9% | 23.9% | [arXiv 1809.02874](https://arxiv.org/pdf/1809.02874) |
| **DukeMTMC-VideoReID** | NLAM | **95.0%** | 94.5% | [MDPI](https://www.mdpi.com/2076-3417/10/15/5385/html) |
| **DukeMTMC-VideoReID** | CCM | 76.5% | 68.7% | [UCR VCG](https://vcg.ece.ucr.edu/sites/g/files/rcwecm2661/files/2020-12/Exploiting_Global_Camera_Network_Constraints_for_Unsupervised_Video_Person_Reidentification_Revised_Version.pdf) |

> **结论**：无监督跨摄 ReID 在标准集上 **rank-1 仅 65% 左右**（CCM），距离「工程可用」还有明显距离。真实场景更差。
> **但**——CCM 的核心思想值得借鉴：**引入「全局相机网络约束」（回路一致性 + 传递推断）能显著提升跨摄匹配**【UCR VCG】。回路一致性的意思是：若 A@cam1 = B@cam2，则必须存在 C@cam3 同时匹配两者，否则该匹配不可靠。
> → **对我们的价值**：跨摄关联（如「校园门口出现的人 → 出现在封闭场所」）不应只靠 ReID 向量相似度，**应加入拓扑/时序约束**（可达性：两处之间是否在时间上可达；回路一致性：是否有多路证据互证）。这既提升准确率，也降低误报。

---

## 10. 误报控制机制的横向汇总（工业界实际做法）

| 机制 | 具体做法 | 代表产品 | 证据 |
|---|---|---|---|
| **置信度阈值** | 最低置信度过滤，**按类型分别设置** | AWS（`MinSegmentConfidence` 技术线索 90 / 镜头 60；`MinConfidence` 默认 50） | 【官方文档】([segment-api](https://docs.aws.amazon.com/rekognition/latest/dg/segment-api.html)、[streaming-labels-detection](https://docs.aws.amazon.com/zh_cn/rekognition/latest/dg/streaming-labels-detection.html)) |
| **连续帧聚合（去重）** | 连续命中合并为一个时间区间 | AWS（`SEGMENT` 模式 vs `TIMESTAMP` 模式） | 【官方文档】([Rekognition FAQ](https://aws.amazon.com/rekognition/faqs/)) |
| **置信度分级 + 独立「校验失败」态** | `confirmed` / `rejected` / `verification-failed` | NVIDIA VSS | 【官方文档】([Alerting Service](https://docs.nvidia.com/vss/3.2.1/warehouse-docs/alerting-service.html)) |
| **语义宽严滑杆 + 预计告警量** | 创建告警时显示「预计每天 N 条」，用滑杆调宽严 | Verkada（示例：3 条/天 ~ 271 条/天） | 【厂商】([AI-Powered Alerts](https://uk-sales@verkada.com/blog/introducing-ai-powered-alerts/)) |
| **双区域遮罩（运动区 vs 告警区）** | Motion Mask（哪里检测）与 Alarm Mask（哪里报警）分离，且 Alarm Mask ⊆ Motion Mask | Aimetis | 【官方文档】([Aimetis Symphony](https://www.aimetis.com/webhelp/symphony/v6/en/Video_Analytics/About_Video_Analytics.htm)) |
| **分析帧率与录制帧率分离** | Analysis FPS 独立可调（25fps 录制也可低帧率分析以省 CPU） | Aimetis | 【官方文档】([同上](https://www.aimetis.com/webhelp/symphony/v6/en/Video_Analytics/About_Video_Analytics.htm)) |
| **Teach-by-Example 反馈训练** | 用户标注对/错 → 训练设备，而不是降灵敏度 | Avigilon | 【厂商】([Self-Learning](https://www.ptpcomm.com/safetech/solutions/self-learning-video-analytics.htm)) |
| **正负反馈检索训练** | 检索结果的正负反馈用于敏捷微调 | 华为盘古 AVS；商汤 SenseNova-Vision（Corpus-50M） | 【厂商】([盘古 AVS](https://pangu.huaweicloud.com/gallery/solutions/pangu/avs.html)) |
| **自学习「什么是正常」** | 学每个场景的正常模式，标定异常 | Avigilon（Unusual Activity Detection）、DeepSeaAI（未核实） | 【厂商】([aerowavetech](https://aerowavetech.com/avigilon-ai-video-analytics)) |
| **规则引擎 + 事件配置** | 区域、方向、时段、持续时长、计数阈值 | 海康 AI 开放平台「算法编排」；Aimetis Rule | 【官方文档】([海康 AI 开放平台](https://open.hikvision.com/docs/docId?productId=5cda567cf47ae80dd41a54b3&tagPath=%E6%99%BA%E8%83%BD%E5%BA%94%E7%94%A8-AI%E5%BC%80%E6%94%BE%E5%B9%B3%E5%8F%B0)) |
| **多模型融合去误报** | 多个模型交叉验证，比单模型误报少 | Actuate | 【厂商】([actuate.ai](https://actuate.ai/)) |
| **人工复核低置信度 + hard negative mining** | 24/7 人工复核，运营反馈回流训练 | Ambient.ai；CVEDIA（一键上报误检/漏检） | 【厂商】([Summify](https://summify.io/discover/building-the-see-something-say-something-ai-for-every-camera)、[cvedia](https://cvedia.com/products/nx-witness)) |
| **查询审核（moderation）** | 自然语言检索加审核层，防止滥用与不当结果 | Verkada | 【厂商】([AI-Powered Search](https://www.verkada.com/blog/ai-powered-search/)) |
| **检测粒度降噪（静默被拒绝的告警）** | `rejected` 不进实时事件流 | NVIDIA VSS | 【官方文档】([Alerting Service](https://docs.nvidia.com/vss/latest/warehouse-docs/alerting-service.html)) |
| **「冻结测试」类可证伪判据** | 把物理判据编码进 prompt，而非让模型自由判断 | NVIDIA VSS（Near Miss） | 【官方文档】([同上](https://docs.nvidia.com/vss/latest/warehouse-docs/alerting-service.html)) |
| **Prompt 正负判据清单** | 显式列出正例与反例，误报降一个数量级 | NVIDIA VSS | 【官方文档】([同上](https://docs.nvidia.com/vss/latest/warehouse-docs/alerting-service.html)) |

> **对我们最有启发的三条**：
> 1. **VSS 的三态判定 + 静默拒绝**（误报在源头掐断，而不是下游过滤）。
> 2. **Verkada 的「预计日告警量 + 语义宽严滑杆」**（把不可解释的阈值变成可解释的量）。
> 3. **NVIDIA 的「可证伪判据 prompt」**（尤其是「冻结测试」这种几何/运动学判据）——这是把「值班员的判断逻辑」编码进系统的正确方式，比「让 VLM 判断是否异常」可靠得多。

---

## 11. 开放词汇 / 自然语言查询能力横向汇总

| 能力层级 | 实现方式 | 产品 | 成熟度 |
|---|---|---|---|
| **固定属性筛选** | 颜色、类别、衣着、车辆类型 | BriefCam、Avigilon Appearance Search、Nx Witness（插件） | 成熟 |
| **自由文本 → 图像/视频检索** | CLIP 类基座 + 预计算缓存 | **Verkada** | 商用，厂商承认「结果可能不准确/不当」 |
| **自由文本 → 告警定义** | 同一模型反向用于告警 | **Verkada AI-Powered Alerts**（带灵敏度滑杆） | 商用 |
| **自然语言搜索（平台级）** | VLM 生成文本描述后索引 | Milestone AI Search；Genetec（2026-02） | 商用 |
| **自然语言 → 检测目标（开集）** | Grounding DINO / CLIP 类 | NVIDIA VSS；Intel DL Streamer（2026.0 新增 open-vocabulary 样例）；**华为 `Pangu-CV-视觉交互检测-V3`** | 可用 |
| **自然语言 → 零样本事件智能体** | VLM + Prompt | **旷视魔方零样本智能体**；**华为盘古「视频解译」**；**Ambient.ai Activity Notifications** | 商用/方案宣称 |
| **自然语言 → 实时全域检索 + 主动上报事件** | 多模态编码器 + 大模型 | **华为盘古 AVS 视频解译**（方案宣称） | 方案宣称，无公开 API 契约 |
| **用语言定义新视觉任务** | 生成式统一模型 | **商汤 SenseNova-Vision**（"用语言直接定义新视觉任务"） | 开源（权重禁商用） |
| **VLM 生成告警文字解释** | VLM 复核 + 文本解释 | Avigilon Visual Alerts；NVIDIA VSS（`info.reasoning` / `video_description`） | 商用 |
| **图搜图 / 以图搜视频** | 视觉 embedding | 百度智能云「多模态搜索」；CLIP + 向量库 | 成熟，但受合规约束（见第 9 节） |

> **我们要覆盖的「找所有穿红衣服的人」属于第一档（固定属性筛选）**——工业界早在 2010 年代就有（BriefCam 的 Color 筛选、Avigilon Appearance Search）。**真正难的是第二档：「找出所有精神异常且持有大棒的人」**，因为这需要开集检测 + 意图判断 + 长尾泛化。目前只有 Verkada / Ambient / 旷视魔方 / 华为解译 这四条路线，且**全部没有公开准确率**。

---

## 12. 多摄像头关联能力横向汇总

| 产品 | 能力 | 技术 | 边界 |
|---|---|---|---|
| **Verkada** | AI-Powered Unified Timeline：地图式跨摄轨迹 | 外观 embedding + 时空 | 商用 |
| **Avigilon** | Appearance Search：跨摄按外观找人/车 | 摄像头端自学习 embedding | 商用；**不做人脸也能跨摄**，合规友好 |
| **BriefCam** | Appearance Similarity | 外观相似度 | 商用 |
| **NVIDIA DeepStream 9.1** | **Multi-View 3D Tracking（MV3DT）**：标定多相机下**跨相机一致 ID** + 融合 BEV | 3D 检测 + 多视角几何 | **需要标定**（9.1 新增 AutoMagicCalib 自动标定） |
| **NVIDIA VSS `rt-cv-3d`** | 同上，输出融合 BEV | — | 同上 |
| **AWS Rekognition** | Person Tracking（people pathing）：**单视频内**轨迹 | 检测 + 跟踪 | **不跨摄像头** |
| **Alibaba/Baidu/Tencent** | 未见跨摄关联的公开 API | — | — |
| **国内安防（海康/大华/华为/旷视）** | 轨迹还原、跨摄像头追踪（公安网侧） | 特征向量 + GIS | **多在「公安联网」专网内**，非通用 API；国标 `GB/T 44297-2024` 的「目标特征向量信息」正是为此设计 |

> **对我们最关键的判断**：**跨摄关联在海外主要靠「外观 embedding」（合规友好、无需人脸），在国内则常常隐含「人脸特征」**（合规敏感）。**建议我们以「外观特征 + 拓扑/时序约束」为主路线**，并借鉴 CCM 的**全局网络约束（回路一致性 + 传递推断）**【UCR VCG 论文】来提升匹配可靠性，同时天然规避人脸合规问题。

---

## 13. 对我们架构的关键启示（行动项）

### 13.1 架构层面（5 条）

1. **维持「边缘小模型 + 大模型复核」的两级结构，但把复核升级为「三态判定服务」**。
   参照 NVIDIA VSS：`confirmed / rejected / verification-failed`，其中 `rejected` **不进实时事件流**、`verification-failed` **保留原始事件待人工**。这需要我们的复核结果 schema 从 `bool` 改为三态枚举 + `reasoning` + `verificationResponseCode`。
   → 落地位置：`src/panoptes/` 的复核链与事件表。

2. **引入「分段（Segment）」作为一等数据结构，取代「时间戳 + 置信度」的扁平事件**。
   参照 AWS：`start_ts / end_ts / duration / hit_frames / max_conf / mean_conf`，并对齐 `GB/T 44297-2024` 的「视频片段信息」「关注运动目标信息」「关注目标区域信息」「相关事件信息」四项数据项。
   → 这是让「逆行 20s」变成「可分析的区间」的前提。

3. **复核 prompt 必须写成「正例清单 + 反例清单 + 场景词汇表」三段式，并尽可能编码可证伪判据**。
   NVIDIA 数据：显式正负判据相对泛化 prompt **误报降一个数量级**；「冻结测试」是范式。
   → 我们的「精神病人持大棒」「抱大件箱子上扶梯」都应先尝试形式化：例如扶梯类 = 「人体包围盒与扶梯运行带的 IoU > 0.6 且持续 > 2s 且携带物包围盒宽度 > 0.4 人体宽度」，VLM 只确认「携带物是否确实是箱包」。**让模型做可证伪的确认，而不是做开放式的危险判断。**

4. **区分「静态判据事件」与「动态判据事件」，用不同的误报/漏报取舍策略**。
   IPVM 的 Verkada 实测证明：**为压误报而把判据收紧成姿态规则，会系统性漏掉动作型事件**（打斗、持械、抛洒、跌倒）。
   → 建议：为每个事件类型标注 `event_kind: static | dynamic`，动态类**默认放宽判据 + 提高召回**，并单独记录其漏报率，不与静态类共用同一个「准确率」指标。

5. **不要把平台绑定在单一云厂商的专用 Video API 上**。
   AWS 流式已关闭、Google 已弃用、Azure 是媒体域。**云厂商只应作为「可选的 VLM 复核后端」**，通过兼容 OpenAI 协议接入，主链路自建。

### 13.2 误报控制层面（3 条）

6. **给每个事件类型做「预计日告警量」预估器**，并在配置向导里展示 + 提供语义宽严滑杆（Verkada 模式）。
   → 用本地历史事件分布即可算，不需要云端。

7. **建立「复核结果回流」闭环**：误报/漏报一键上报 → 沉淀 hard negative → 定期微调或更新 prompt。
   这是 Ambient.ai 与 CVEDIA 的共同做法，且是长期拉开差距的地方。

8. **用「事件密度 + 冷却窗口 + 幂等键」做工程级去重**。
   AWS 的「连续帧 → 一个区间」+ 海康云眸的 `UUID` + `continue`（续报标志）是三种可直接借用的模式。

### 13.3 合规层面（2 条）

9. **默认关闭人脸 ReID，做成 L0（行为/外观）/ L1（站内不出网）/ L2（跨站检索）三级可选**。
   依据《人脸识别技术应用安全管理办法》第 8/9/10/13/15 条；并把 PIPIA 作为 L1/L2 的强制前置。
   → 参照 Ambient.ai「不做人脸识别」的隐私设计，这也是国内最稳妥的默认叙事。

10. **事件描述一律避免「谁是、谁是精神病人」这类身份/属性推断，改为「可观测行为 + 场景 + 置信度」**。
    例如输出「一名成年男性在校园门口持长杆状物体站立 42 秒（行为判定，不含身份结论）」，而不是「疑似精神病人持大棒」。
    → 这既降低合规风险，也降低 VLM 幻觉与冒犯风险（Verkada 自己就承认基座模型会产生「不准确、不当或冒犯」的结果）。

### 13.4 不应该写进规划的能力（明确排除）

| 能力 | 为什么不能写 |
|---|---|
| 「实时识别暴力打斗」 | IPVM 实测 Verkada 5 次真实打斗仅 1 次报警，出拳/挥械/摔人零报警。**VLM 复核能改善但无法保证；且误报控制与召回存在根本张力** |
| 「实时识别轻生倾向跳桥」 | 工业界无任何公开实现或评测；需行为 + 意图 + 场景语义，误报极高（路人看风景即触发）。**只能作为「人工复核队列」而非自动告警** |
| 「跨摄像头人脸追踪」 | 违反第 8 条（不得通过互联网对外传输），且需 10 万备案 + PIPIA |
| 「端到端 < 1s 完成全链路判读」 | 工业界实测：VLM 复核约 1s 本身；海康山西高速是 **5 秒**推送；NVIDIA 检索是 **2.24s**。**1s 只有在「纯 CV 事件」上可达** |
| 「开放场景事件准确率 98%」 | 该数字来自海康山西高速案例【厂商宣称】，样本、时长、去重规则均未公开，**不能作为规划依据** |
| 「用商汤 SenseNova-Vision 做商用产品」 | 权重 **CC BY-NC 4.0（禁商用）**，须单独授权 |

---

## 14. 公开准确率的可信度评估

### 14.1 厂商宣称数字一览（全部标注为不可直接采信）

| 数字 | 来源 | 性质 | 缺口 |
|---|---|---|---|
| 海康：12 类交通事件平均检测准确率 **98%**；逆行 21.05%→**100%** | [山西高速案例](https://www.hikvision.com/cn/NewsEvents/SuccessStories/focus/shangxigaosu/) | 【厂商宣称】 | 无评测集、无时长、无去重规则；「100%」在真实交通流中不现实 |
| 海康：周界误报率降 **90%+**；工业微孔检出 **99.99%**；X 光安检 **97%+**；作业违章识别 **95%+** | [观澜白皮书](https://webassets.hikvision.com/asset/400c079f19d343cda0b4d1239540a8c1.pdf) | 【厂商宣称】 | 场景定义与数据集未公开 |
| 海康：枪球联动某钢铁厂误报率降 **99.45%** | [中国网](https://big5.china.com.cn/gate/big5/iot.china.com.cn/content/2026-07/20/content_43463665.shtml) | 【厂商宣称】 | 同上 |
| 大华：高速公路无效报警压降 **70%** | [PR Newswire](https://www.prnasia.com/story/535131-1.shtml) | 【厂商宣称】 | 绝对值未公开（降的是百分比，不是绝对误报数） |
| 大华：工业跑冒滴漏少量样本准确率 **>95%** | [工博会报道](https://www.dahuatech.com/news/info/1262.html) | 【厂商宣称】 | 样本量未公开 |
| 大华：单雷达速度准确率 98%→**99.9%** | [Intertraffic](https://www.dahuatech.com/news/info/1201.html?page=4) | 【厂商宣称】 | 与视频事件检测无关 |
| 华为云盘古 AVS：烟火检测误报降 **10 倍**；人数统计精度 **+10%** | [盘古 AVS](https://pangu.huaweicloud.com/gallery/solutions/pangu/avs.html) | 【厂商宣称】 | 相对值，无绝对数 |
| 华为云鼎矿山：报警准确率 **95%+** | [闪电新闻](https://iapp.shxrmtzx.com/share/YS05Ny00NTIzNDk3Mw.html) | 【厂商宣称】 | 场景特殊性强 |
| Ambient.ai：误报降 **95%**；**80%** 告警 1 分钟内处理；推理超 GPT-5/Gemini 2.5 Pro，效率 50× | [tmcnet](https://www.tmcnet.com/usubmit/2025/11/19/10293511.htm) | 【厂商宣称】 | 无第三方复现；「超 GPT-5」无公开 benchmark |
| Actuate：误报降 **95%+**；确认成本降 **60%** | [CIO Bulletin](https://www.ciobulletin.com/magazine/actuate-threat-detection-systems) / [Airframe](https://www.airframe.ai/product/actuate-ai/analysis) | 【厂商宣称】 | **第三方明确指出「方法学与统计周期未披露，基线告警定义不明」** |
| Milestone：告警疲劳降 **30%**；流向方向正确率 **+19.4%**；告警校验准确率 **+4.4%** | [Scoop](https://business.scoop.co.nz?p=256595/) / [techedgeai](https://techedgeai.com/milestone-systems-unveils-enterprise-grade-generative-ai-tools-for-video-surveillance/) | 【厂商宣称/内部测试】 | 内部测试，无外部复现 |
| 华为云鼎：视觉应用每矿年创效 **400 万元** | [闪电新闻](https://iapp.shxrmtzx.com/share/YS05Ny00NTIzNDk3Mw.html) | 【厂商宣称】 | 归因不明 |

### 14.2 第三方实测数字（最可信）

| 发现 | 结论 | 来源 |
|---|---|---|
| **Verkada fighting detection 5 次打斗仅 1 次报警**，需连续扭打 ~20s；出拳/挥械/摔人零报警；本质是静态姿态匹配滤波器 | **该功能在真实暴力场景基本不可用** | [IPVM](https://ipvm.com/reports/verkada-ceo-touts-fighting-detection) |
| Uniview 固定与 PTZ 相机**对停放车辆频繁误报**（~50ft 与 ~190ft 处），夜间同样；Hikvision TandemVu 对停放车辆误报极少但 bbox 不一致导致同一车辆反复出事件 | **「同一目标反复出事件」是真实存在的工程问题**，需 bbox/事件稳定性约束 | [IPVM 实测 PDF](https://s.ipvm.com/uploads/embedded_file/3a4ce5a424abb7651f908b17296c728024cb1789415aba6e2e4cadd34a9dae99/08556688-34c8-48d5-bc01-22a2aa8a674d.pdf) |
| Aimetis 默认参数「几乎不漏报，但容忍误报」 | **误报治理是「调参」问题，不是「换模型」问题** | [IPVM](https://ipvm.com/reports/aimetiss-video-analytic-optimization-examined) |
| Actuate 指标来自合作方材料，方法学与统计周期未公开，结果依赖摄像头布点、动规配置、运营流程 | **所有「降 95%」类数字都受基线定义支配** | [Airframe](https://www.airframe.ai/product/actuate-ai/analysis) |
| IPVM 评测 Hikvision TandemVu vs Uniview Dual Lens PTZ：部分遮挡人员被漏检 | **遮挡仍是硬边界** | [IPVM PDF](https://s.ipvm.com/uploads/embedded_file/3a4ce5a424abb7651f908b17296c728024cb1789415aba6e2e4cadd34a9dae99/08556688-34c8-48d5-bc01-22a2aa8a674d.pdf) |

### 14.3 行业通用的验收方法论（应写进我们的验收标准）

**第三方给出的评估框架**【第三方】([Smart Security & AI Surveillance Insights Hub](https://www.zgsxgt.com/news/Video_AI/Video_Analytics_SW/How_to_test_an_intelligent_video_monitoring_platform_for_false_alarms.html))：

| 指标 | 计算 | 决策价值 |
|---|---|---|
| **Alert precision** | 正确可行动告警 ÷ 全部被评估告警 | 告警队列中值得看的比例 |
| **Event recall** | 被检出的合规事件 ÷ 全部合规事件 | 必抓事件抓到了多少 |
| **Nuisance alerts per camera-hour** | 不可行动通知 ÷ 有效监控摄像头小时 | 相对覆盖面的额外工作量 |
| **Alert latency** | 从约定事件触发到通知送达 | 是否支持及时干预 |

**三类错误必须分开统计**（原文）：`Detection error`（把枝叶/反光当成目标）、`Operational nuisance`（检测正确但按策略无需响应）、`Missed event`（真实事件未告警）。

**测试方法要点**（对我们做 POC 直接可用）：
- 先定**可测试的事件定义**（目标类、区域、方向、时段、最短持续时长、允许的例外）；「可疑活动」这种不可测。
- 样本集必须含**正样本 + 负样本 + 昼夜 + 现场真实摄像头画面**（不是供应商演示视频），双方书面确认。
- **先建 ground truth**（独立复核标记真实事件），不能只看平台产出的片段——否则永远发现不了漏报。
- **阈值冻结后必须在未用于调参的素材上评测**；允许每家有一段**固定的调参数据集**，然后冻结配置换评测集。
- 报告**原始事件数**而不只是比率。
- 分母用「有效监控摄像头小时」，停机时长单独披露，**静默停机必须算作可用性失败**。

**国内甲方验收实践**【厂商资料】([倍特威视](https://ai.betvsys.com/m/view.php?aid=865)：
> 「验收时看到的『准确率 99%』，通常出自供应商的实验室样本库，不等于你现场的真实表现。」
> 「误报伤体验，漏报伤安全。两者不能用一个『准确率』打包带过。」
> 建议按区域风险分级设定验收线：**高风险区（动火、危化品、配电）对漏报零容忍、检出率要求最高；一般生产区平衡；低风险辅助区以控误报优先。**

> **行动建议**：把上面这套指标体系直接搬进我们的 `eval/` 体系（项目已有 `eval/` 与 `.eval-cache/` 目录），并按**事件类型分级**（静态 vs 动态、静态判据 vs 动态判据）分别设定验收线。同时引入 IPVM 那种**「同一目标反复出事件」的稳定性指标**（bbox 一致性 / 事件去重率），这是国内厂商普遍不报但值班员最痛的指标。

---

## 15. 能力边界总表：哪些能力是真的，哪些是想象

| 我们想要的场景 | 工业界现状 | 可达性判断 | 建议方案 |
|---|---|---|---|
| 精神病人持大棒在校园门口 | 无公开实现。Closest：Ambient 开集 VLM、旷视零样本智能体、华为解译 | **部分可达，但不可承诺准确率** | 形式化判据（大件长杆状物 + 校园门口 ROI + 静止/徘徊）+ VLM 确认「是否真为长杆状物」+ 人工复核队列；**不承诺自动处置** |
| 封闭场所人员尾随 | Verkada AI-Powered Alerts 支持自然语言尾随告警；Ambient 明确列 tailgating | **可达（作为开集事件）** | 需两目标 + 距离/时序判据（第二人进入第一人通过区域的时间窗），属**动态判据**，误报高 |
| 轻生倾向跳桥 | **无任何公开实现** | **不可承诺** | 只做「高风险区域 + 危险姿态/翻越 + 长时间静止」的候选提示，走人工复核；**不做自动告警** |
| 暴力事件 | Verkada 实测基本失效 | **高风险，不可承诺** | 参照 NCC/CMU 暴力检测数据集做**专项评测**；明确「宁可漏报不可误报」或反之的取舍并写入产品 |
| 地铁人员逆行 | 海康山西高速逆行检准率宣称 21%→100%；大华逆行在 20+ 事件库内 | **可达（传统 CV 就够）** | 方向向量 + 区域几何 + 时序；注意「逆行」在不同场景定义不同（须配合流向配置） |
| 抱大件箱子上扶梯 | 无直接公开案例 | **可达（形式化判据强）** | 人体与扶梯带 IoU + 携带物尺寸比 + 持续时长，VLM 只确认「携带物类型」；**反例清单必须包含「推婴儿车」「拉行李箱」** |
| 火焰 | 华为云盘古宣称烟火误报降 10 倍；Actuate 2025-04 发布火烟检测；海康多模态相机 | **可达（但工业界普遍承认烟/火误报高）** | 火焰可多模态确认（可见火焰 + 温升/烟）；**注意与消防系统联动需专业认证** |
| 高速抛洒物 | 海康山西高速 12 类事件之一；大华 TB9000 强调塑料袋反光干扰 | **可达** | 需时序（静止路面上出现）+ 小目标检测 + 隧道出入口光照突变鲁棒性；本项目已有 7s 实测 |
| 异常停车 | 海康/大华违停均在事件库；传统算法成熟 | **可达（最成熟的一类）** | 区域 + 持续时长 + 车型 |
| 车流 / 人流统计 | 成熟；华为云盘古宣称人数统计精度 +10% | **可达** | 注意遮挡与密集场景；商汤 SenseNova-Vision 的超稠密分割可参考 |

---

## 16. 来源清单（按主题）

### 云厂商 / 平台文档
- AWS Rekognition Segment API — https://docs.aws.amazon.com/rekognition/latest/dg/segment-api.html
- AWS Rekognition Segments（技术线索/镜头定义） — https://docs.aws.amazon.com/rekognition/latest/dg/segments.html
- AWS Rekognition 特性可用性变更（流式 2026-04-30 关闭） — https://docs.aws.amazon.com/rekognition/latest/dg/rekognition-availability-changes.html
- AWS Rekognition 流式视频事件 — https://docs.aws.amazon.com/rekognition/latest/dg/streaming-video.html
- AWS Rekognition 流式标签检测 — https://docs.aws.amazon.com/rekognition/latest/dg/streaming-video-detect-labels.html
- AWS Rekognition 流式标签检测（中文，含 MinConfidence） — https://docs.aws.amazon.com/zh_cn/rekognition/latest/dg/streaming-labels-detection.html
- AWS Rekognition FAQ（**标签聚合规则**） — https://aws.amazon.com/rekognition/faqs/
- AWS Rekognition 定价 — https://aws.amazon.com/rekognition/pricing/
- Azure AI Video Indexer 场景/镜头/关键帧 — https://learn.microsoft.com/en-us/Azure/azure-video-indexer/scene-shot-keyframe-detection-insight
- Azure Video Indexer 场景镜头关键帧（Gist 存档） — https://gist.github.com/EllaMartinez1981/azure-docs/blob/d559a1e5ad9488c964f083dbe24c77c184b4d271/articles/azure-video-indexer/scenes-shots-keyframes.md
- GCP Video Intelligence 弃用 — https://docs.cloud.google.com/video-intelligence/docs/deprecations?hl=zh-tw
- GCP Video Intelligence API 文档 — https://docs.cloud.google.com/video-intelligence/docs?hl=zh-cn
- GCP Video Intelligence REST 参考 — https://cloud.google.com/video-intelligence/docs/reference/rest/?hl=zh-CN
- 腾讯云视频处理 MPS 产品功能 — https://cloud.tencent.com/document/api/460/36402
- 腾讯云 VITA 视频理解技术详解 — https://developer.cloud.tencent.com/article/2694906
- 阿里云 VIAPI API 概览 — https://help.aliyun.com/zh/viapi/developer-reference/api-overview
- 百度智能云视频内容分析 — https://ai.baidu.com/tech/video/vca/

### NVIDIA / Intel
- NVIDIA VSS Blueprint 架构 — https://docs.nvidia.com/vss/2.3.0/content/architecture.html
- NVIDIA VSS 官方蓝图页（微服务清单） — https://build.nvidia.com/spark/vss
- NVIDIA VSS Alerting Service（**三态判定**） — https://docs.nvidia.com/vss/3.2.1/warehouse-docs/alerting-service.html
- NVIDIA VSS Alerting Service（prompt 调优/冻结测试） — https://docs.nvidia.com/vss/latest/warehouse-docs/alerting-service.html
- NVIDIA VSS Alert Verification Workflow — https://docs.nvidia.com/vss/3.0.0/vssnext-docs/3.0.0/agent-workflow-alert-verification.html
- NVIDIA VSS RT-CV 性能（**并发流数/平台限制**） — https://docs.nvidia.com/vss/3.2.1/performance-rt-cv.html
- NVIDIA VSS 3D Profile 延迟表 — https://docs.nvidia.com/vss/3.2.0/warehouse-docs/3D-profile.html
- NVIDIA VSS Agentic Search / Alert Verification 性能 — https://developer.nvidia.com/blog/transform-video-into-instantly-searchable-actionable-intelligence-with-ai-agents-and-skills
- NVIDIA 开发者博客：VSS 视频摘要 Agent — https://developer.nvidia.com/blog/?p=86011
- NGC vss-alert-verification 容器与模型清单 — https://catalog.ngc.nvidia.com/orgs/nvidia/vss-core/containers/vss-alert-verification/
- NVIDIA DeepStream on Jetson Orin NX 延迟实测（第三方） — https://www.oppila.in/blog/nvidia-deepstream-jetson-orin-nx-astroptix-orin-super-low-latency-vision-ai
- NVIDIA 开发者论坛：Orin NX 15~20s 延迟排查 — https://forums.developer.nvidia.com/t/jetson-orin-nx-16gb-deepstream-7-1-ultralytics-yolo11-20-25-second-latency-between-the-source-rtsp-feeds-and-the-processed-output/352357
- DeepStream vs GStreamer（多路吞吐） — https://inferensys.com/differences/private-rag-vs-fully-local-ai-architectures/edge-ai-inference-hardware-platforms/nvidia-deepstream-vs-gstreamer
- DeepStream 多路 RTSP / NVDEC 瓶颈 — https://industrialmonitordirect.com/blogs/knowledgebase/scaling-deepstream-rtsp-pipelines-nvdec-capacity-and-gpu-sizing
- Intel DL Streamer 官方文档 — https://docs.openedgeplatform.intel.com/dev/edge-ai-libraries/dlstreamer/
- Intel DL Streamer 2026.0 Release Notes（**开放词汇检测 / VLM Alerts**） — https://docs.openedgeplatform.intel.com/2026.1/edge-ai-libraries/dl-streamer/release-notes.html
- Intel DL Streamer GitHub — https://github.com/intel/dlstreamer

### 国内厂商
- 海康观澜大模型白皮书（2026版）PDF — https://webassets.hikvision.com/asset/400c079f19d343cda0b4d1239540a8c1.pdf
- 海康《海康观澜大模型白皮书》发布新闻 — https://www.hikvision.com/cn/NewsEvents/Newsroom/2026/2026-07-16
- 海康 AI 开放平台 — https://ai.hikvision.com/home
- 海康 AI 开放平台 SDK 文档 — https://open.hikvision.com/docs/docId?productId=5cda567cf47ae80dd41a54b3
- 海康 ISAPI 全景目标识别事件 JSON — https://open.hikvision.com/hardware/v2/JSON%E6%96%87%E4%BB%B6/EVENT_JSON_TargetCapture.html
- 海康云眸 停车场事件上报 — https://help.hikyun.com/document/1689126926428671/1639364208383429/0
- 海康 山西高速案例（**12 类事件 98%**） — https://www.hikvision.com/cn/NewsEvents/SuccessStories/focus/shangxigaosu/
- 中国网：观澜多模态智慧摄像机 20 亿参数 / 26T 算力 — https://big5.china.com.cn/gate/big5/iot.china.com.cn/content/2026-07/20/content_43463665.shtml
- 大华 星汉大模型 2.0 / Intertraffic — https://www.dahuatech.com/news/info/1201.html?page=4
- 大华 总裁访谈（**无效报警压降 70%**） — https://www.prnasia.com/story/535131-1.shtml
- 大华 TB9000 交通事件检测实测报道 — http://mp.weixin.qq.com/s?__biz=MzA5NDEwMjgzNw==&mid=2651439486&idx=1&sn=1e123648e0e6fd780f513230f9e9e8e2
- 大华 工业 AI 创新实践（跑冒滴漏 >95%） — https://www.dahuatech.com/news/info/1262.html
- 商汤 SenseNova-Vision 发布 — https://sensetime.com/cn/news/51170760/
- 新京报：SenseNova-Vision 开源 — https://www.bjnews.com.cn/detail/1784770833129738.html
- 第三方测评整理：SenseNova-Vision benchmark 与开源协议 — https://freeai.help/blog/yi-ge-7b-mo-xing-gan-diao-le_zh
- 华为云 ModelArts：CV 大模型训练流程与选型（**视觉交互检测-V3 / 异常检测-V3**） — https://support.huaweicloud.com/usermanual-pangulm/pangulm_04_0243.html
- 华为云 ModelArts：创建 CV 大模型部署任务（**视频推理不支持 API**） — https://docs.hcsoecology.huaweicloud.com/zh-cn/usermanual/pangulm/pangulm_04_0095.html
- 华为云盘古 AI 视频服务 AVS — https://pangu.huaweicloud.com/gallery/solutions/pangu/avs.html
- 云鼎矿山行业大模型（华为盘古 38B） — https://iapp.shxrmtzx.com/share/YS05Ny00NTIzNDk3Mw.html
- 旷视官网 AIoT 产品体系 — https://www.megvii.com
- **旷视魔方智能体分析盒（两种分析模式 / 大小模型协同 / 32 路）** — https://www.megvii.com/agent/product/mofang
- 视频结构化（行业定义与四大类） — https://baike.baidu.com/item/%E8%A7%86%E9%A2%91%E7%BB%93%E6%9E%84%E5%8C%96/23582398
- 中国安全防范产品行业协会：视频结构化描述与存储压缩 — https://m.21csp.com.cn/N_11375087.Html
- 赛迪网：视频结构化三类内容 — https://www.ccidnet.com/zn/39393.jhtml
- 视频理解 PoC 交付 JSON 模板与验收指标 — http://kuizhuokj.com/?a=index&aid=13828&c=View&m=home

### 海外产品
- BriefCam 官网（VIDEO SYNOPSIS） — http://briefcam.com
- BriefCam About / 历史（希伯来大学 Shmuel Peleg） — https://www.briefcam.com/company/about/
- BriefCam × NICE 技术合作（2009） — https://www.briefcam.com/company/press-releases/briefcam-adds-nice-systems-as-technology-partner
- BriefCam 第三方评测（rfp.wiki） — http://www.rfp.wiki/retail-ecommerce/retail-loss-prevention-software/briefcam
- Avigilon 自学习分析（teach-by-example） — https://www.ptpcomm.com/safetech/solutions/self-learning-video-analytics.htm
- Avigilon AI Video Analytics 介绍 — https://aerowavetech.com/avigilon-ai-video-analytics
- Motorola Avigilon Visual Alerts（实时流 + 自然语言） — https://techxmedia.com/en/motorola-solutions-ai-video-security-integrated-platforms
- **Verkada AI-Powered Search（自由文本 + moderation）** — https://www.verkada.com/blog/ai-powered-search/
- **Verkada AI-Powered Alerts（灵敏度滑杆 + 预计日告警量）** — https://uk-sales@verkada.com/blog/introducing-ai-powered-alerts/
- Verkada VSaaS 市场份额与混合云架构 — https://verkada.com/blog/leading-cloud-video-security/
- Verkada Catalyst MCP（2026-09） — https://www.verkada.com/blog/open-platform-updates-september-2026
- **IPVM：Verkada fighting detection 实测（关键反面证据）** — https://ipvm.com/reports/verkada-ceo-touts-fighting-detection
- IPVM：Aimetis 视频分析调优（默认参数偏保守） — https://ipvm.com/reports/aimetiss-video-analytic-optimization-examined
- IPVM：Hikvision TandemVu vs Uniview 实测 PDF — https://s.ipvm.com/uploads/embedded_file/3a4ce5a424abb7651f908b17296c728024cb1789415aba6e2e4cadd34a9dae99/08556688-34c8-48d5-bc01-22a2aa8a674d.pdf
- Aimetis Symphony 视频分析（Motion/Alarm Mask、VE 许可） — https://www.aimetis.com/webhelp/symphony/v6/en/Video_Analytics/About_Video_Analytics.htm
- **Ambient.ai Pulsar 发布（边缘推理 VLM）** — https://www.tmcnet.com/usubmit/2025/11/19/10293511.htm
- Ambient.ai Pulsar 摘要 — https://www.globalsecuritymag.com/ambient-ai-unveils-pulsar.html
- Ambient.ai 深度访谈（不做人脸 / 人工复核闭环） — https://summify.io/discover/building-the-see-something-say-something-ai-for-every-camera
- Actuate 官网（误报 95%+） — https://actuate.ai/
- Actuate 火烟检测发布 — https://actuate.ai/?p=8735/
- Actuate CIO Bulletin 专访（**确认后成本降 60%**） — https://www.ciobulletin.com/magazine/actuate-threat-detection-systems
- Actuate 第三方分析（**方法学未披露**） — https://www.airframe.ai/product/actuate-ai/analysis
- Milestone Hafnia VLM / Video Summarization — https://digital.securitysystemsnews.com/articles/milestone-systems-launches-vision-language-model-vlm-/
- Milestone VLM 全文新闻稿（75,000 小时 / 30% 告警疲劳） — https://business.scoop.co.nz?p=256595/
- Milestone 生成式 AI 三件套（19.4% / 4.4% 提升） — https://techedgeai.com/milestone-systems-unveils-enterprise-grade-generative-ai-tools-for-video-surveillance/
- Pelco Smart Analytics（10 类行为 / ONVIF Profile M） — https://www.pelco.com/products/smart-analytics
- CVEDIA Nx Witness 插件（一键上报误检漏检） — https://cvedia.com/products/nx-witness
- VMS 集成面对比表（Milestone / Genetec / Avigilon / Nx / 云 VMS） — https://forasoft.com/blog/article/integrate-video-analytics-with-surveillance
- 2026 全球 AI 视频分析软件市场汇总 — https://pmarketresearch.com/?p=2410693
- AI 视频分析平台横评（13 家，BriefCam 评价） — https://www.appintent.com/software/ai/computer-vision/security

### 合规与标准
- **《人脸识别技术应用安全管理办法》全文** — https://www.gov.cn/zhengce/zhengceku/202503/content_7016075.htm
- 网信办：人脸识别技术应用备案公告 — https://www.cac.gov.cn/2025-05/30/c_1750315544241157.htm
- 法治日报 / 央视网 办法解读 — http://www.legaldaily.com.cn/Village_ruled_by_law/content/2025-03/24/content_9154603.html
- **全国标准信息公共服务平台（GB/T 44297-2024 等）** — https://std.samr.gov.cn/search/orgOthers?q=%E8%A7%86%E9%A2%91%E5%9B%BE%E5%83%8F%E4%BF%A1%E6%81%AF%E6%99%BA%E8%83%BD%E5%88%86%E6%9E%90%E4%B8%8E%E5%85%B1%E4%BA%AB%E5%BA%94%E7%94%A8%E6%8A%80%E6%9C%AF%E5%9B%BD%E5%AE%B6%E5%B7%A5%E7%A8%8B%E5%AE%9E%E9%AA%8C%E5%AE%A4
- GB/T 44297-2024 数据项详解（21 类 / 427 项） — https://plusstd.com/1676117353.html
- GB/T 44297-2024 实施解读（**新增 58 个智慧型分析数据项**） — http://mp.weixin.qq.com/s?__biz=Mzg3MDg5Njc4OA==&mid=2247508391&idx=1&sn=ee86a344803104a41225b20113296b30
- 上海市闵行区视频数据资源建设管理实施细则（**结构化数据官方定义**） — https://zwgk.shmh.gov.cn/mh-xxgk-cms/website/mh_xxgk/xxgk_qsjj_bmwj_bbmf/content/5c4c8c22-8831-4ab8-bcb5-1eeb69f9c884.htm

### 学术 / ReID
- TAUDL：无监督 ReID by Tracklet Association（arXiv 1809.02874） — https://arxiv.org/pdf/1809.02874
- CCM：无监督跨视角一致性匹配（UCR VCG PDF） — https://vcg.ece.ucr.edu/sites/g/files/rcwecm2661/files/2020-12/Exploiting_Global_Camera_Network_Constraints_for_Unsupervised_Video_Person_Reidentification_Revised_Version.pdf
- NLAM：视频 ReID 时空注意力（MDPI） — https://www.mdpi.com/2076-3417/10/15/5385/html
- DFML：弱监督 tracklet ReID — https://lacuna.tiptreesystems.com/work/weakly-supervised-tracklet-person-re-identification-by-deep-feature-wise-mutual/wrk_6e5500ab3f2283980bd704f230b56d

### 边缘硬件与工程实践
- Edge AI Camera 2026 选型与价格（Hailo / Jetson） — https://www.forasoft.com/blog/article/edge-ai-video-surveillance-architecture-2026
- 实时视频处理延迟基准（YOLO/Jetson/OpenVINO） — https://www.forasoft.com/blog/article/real-time-video-processing-with-ai-best-practices?hl=en-US
- Hailo-8 vs Hailo-10H 精度口径分析 — https://www.geniatech.com/hailo-8-vs-hailo-10h/
- 瑞芯微 AI 算力卡实测（RK3588 + Hailo-8 / DEEPX） — https://www.52solution.com/news/80063533
- 瑞芯微产品中心（RV1126B / RK3576 / RK182X） — https://www.rock-chips.com/
- GPU 每摄像头吞吐参考 — https://eurokommerz.at/blog/gpu-server-for-video-analytics
- DeepStream 多路视频分析教程（版本矩阵） — https://wiki.juxitech.com/tutorials/jetson-agx-orin/deepstream
- 深学科技（边缘智算魔盒，大小模型协同） — https://deep-learn.com/

### 评测方法论
- 智能视频监控平台误报测试方法（**precision/recall/nuisance per camera-hour**） — https://www.zgsxgt.com/news/Video_AI/Video_Analytics_SW/How_to_test_an_intelligent_video_monitoring_platform_for_false_alarms.html
- AI 视频分析准确率与误报率验收方法（甲方视角） — https://ai.betvsys.com/m/view.php?aid=865
- IPVM 官网（第三方评测索引） — https://ipvm.com/

---

## 17. 未查到 / 未公开的问题（诚实清单）

以下内容本次调研**未能找到可信来源**，报告中一律写「未公开」而未推测：

1. **BriefCam 的「Video2X」到底是什么**——公开网络上「Video2X」是同名的开源超分工具，与 BriefCam 无关。BriefCam 的核心技术是 VIDEO SYNOPSIS®，**未发现其使用 LLM/VLM 的公开证据**。BriefCam 内部是否有代号 Video2X 的组件，未查到。
2. **国内主流安防厂商的公开 API 级「视频结构化」schema 全集**——海康有 ISAPI 事件 JSON（目标+属性），但完整字段表、以及大华/华为/商汤的等价文档均未公开。
3. **海康「观澜大模型事件检测」的公开 API 契约、延迟承诺、评测集定义**——白皮书只有效果宣称。
4. **商汤绝影 / SenseCore 的开发者文档级 schema 与延迟**。
5. **云从、格灵深瞳、宇视的一手技术文档**（事件 schema、延迟、评测）。宇视仅确认为国标起草单位。
6. **旷视「Construction 虎图」的技术资料**。
7. **所有厂商的「事件级」准确率与误报率的可比数据**——包括海康山西高速 98%、大华 70%、Ambient 95%、Actuate 95%。这些数字的基线定义、样本量、评测时长、去重规则均未公开，**不可横向比较**。
8. **Azure Video Indexer 的官方单价与端到端延迟承诺**。
9. **EagleEye AI、Johnson Controls / Tyco 的技术文档**——本次仅在第三方市场汇总表中见到条目名。
10. **SensAI 的有效信息**——本次检索未返回可用资料。
11. **DeepSeaAI 作为「视频分析产品」的公开资料**——检索命中的均为同名无关公司（荷兰海事优化 / MBARI 深海视频 Python 包）。
12. **Veeson 的多摄关联能力**——有第三方指出其「不使用人脸识别，限制基于身份的 ReID 场景」，但未找到官方技术文档确认其跨摄能力边界。
13. **Intel Geti 在视频分析中的具体指标**（是否有端到端延迟基准）——只确认了其作为「训练端」与 DL Streamer 的关系。
14. **华为云盘古「视频解译」的公开 API 契约、延迟与实测准确率**——目前只有方案页宣称（单卡性能达常规万物检测大模型百倍、任意语句全域检索）。
15. **「10 万人备案」后实践中，海康/大华等实际备案与合规口径**——仅查到网信办的备案公告与《个人信息保护影响评估》要求，未查到厂商或监管的实操指引。
16. **跨摄 ReID 在真实安防视频（非学术数据集）上的准确率**——所有可查数字均来自学术 benchmark（Market/MARS/DukeMTMC），真实场景更低但无公开量化。
17. **「轻生倾向」「精神病人持械」是否有任何厂商做过公开评测**——未查到任何一家。

---

*报告完成时间：2026-10-31。所有 URL 于该日可访问。未标注证据类型的陈述均已尽量给出来源；标记为【厂商宣称】的数字请勿直接写入对外材料或验收标准。*

---
---

# 第二轮独立调研（独立采集通道 · 交叉校验与硬数字补充）

> 采集时间：2026-10-31。本节由**另一条独立采集链路**完成（DuckDuckGo HTML via reader 代理 + 厂商页面/PDF/官方文档直取），
> 目的是对前 17 节做**交叉校验**：哪些结论互相印证、哪些数字口径不同、哪些硬指标是前文没有的。
> 与上文相同的结论不再重复论证，只补**新增的一手数字与可直接引用的官方基准**。

## 18. 交叉校验结论（先给差异，再给补充）

### 18.1 两份调研互相印证的部分

| 结论 | 前文出处 | 本轮独立证据 |
|---|---|---|
| 工业界是"检测全量 + 大模型复核"的漏斗，不是全量 VLM | §1、§10、§13 | NVIDIA VSS 官方架构文档明确 Alerts Microservice 用 VLM 做**三态复核**（[arch](https://docs.nvidia.com/vss/latest/content/architecture.html)） |
| 海康"误报率降低 90% 以上" | §5 | 海康官网 2025-03-11 原文（[链接](https://www.hikvision.com/cn/NewsEvents/Newsroom/2025/2025-03-11/)） |
| 大小模型协同是主流 | §8、§13 | 百度"视觉一检 / 多模态二检"、海康"大小模型协同"、Actuate"multiple models"三处独立出现 |
| 云厂商 Video API 是批处理范式、不能当值班员 | §1、§6 | GCP/AWS/Azure 定价页全部按"视频分钟"计费，无并发/延迟承诺（§22） |
| 所有厂商事件级准确率不可横向比较 | §14、§17 | 本轮复核后结论相同：**没有一家公布测试集、FAR/PD 定义、去重规则** |

### 18.2 需要修正/加注的两处

1. **AWS Rekognition Streaming 的"价格仍挂着、可用性已变"**：前文（§1 第 1 条）引用官方文档称 Streaming Video / Bulk Image Analysis 自 2026-04-30 起对新客户关闭。本轮抓取 [AWS Rekognition 定价页](https://aws.amazon.com/rekognition/pricing/)（2026-10-31）时，**Streaming video events 仍标价 $0.00817/分钟**并附计费示例。
   → 结论应表述为："**定价仍公开，但新客户可用性受限**，采购前必须核实区域与账号资格"。两者并不矛盾，但引用时不能只说价格。
2. **Ambient 的 95% 有明确限定语**：官网原文是 "in some cases automatically clearing 95% of door sensor alerts"（**部分场景、门磁类告警**），不是"整体误报率下降 95%"。前文若概括为"Ambient 95%"需加此限定。

### 18.3 本轮新增的、前文未覆盖的硬数字（下文逐条给源）

- 海康：周界检测纵深 **5–20 m → 5–65 m**；三目机型 400 万像素/百米纵深；球机 **200 m 以上**；高速 **1500 路日均 1000+ 次事件**；山西高速 **12 类事件 / 日均 600+ 警情 / 98% / 5 秒推送 / 事故率 -46%**；森林防火 **无效告警 -94%、人工研判 -95.5%**；万华园区 **3000+ 点位**。
- 大华：**8000+ 细分场景**；煤矿传送带 **80% → 93%**，矿下"正确报警率" **≥85%**。
- 依图：最少正例样本 **-75%**，新算法上线"天级"。
- 百度：**40B** 交通多模态大模型 + 蒸馏 **8B/2B**；佛开高速日间 **>95%**；京雄高速 **>95% 且人工介入 -50%**。
- 华为好望：算法**按路明码标价 ¥399–¥4500/路**（6 个真实 SKU，见 §20.6）。
- Ambient：行业基线误报率 **>98%**；预定义事件 **150+**；Agentic Video Walls **每 60 秒只呈现 1 个焦点事件**。
- NVIDIA：RT-CV **50 路/卡（H100, RT-DETR）**、Grounding DINO **仅 6 路**；RT-VLM **51 路告警 / 33 路描述**，切片 E2E **3.6 s**；**60 分钟视频 → 108 s**。
- 云：GCP 标签 **$0.10/min**、物体追踪 **$0.15/min**；AWS 流式 **$0.00817/min** vs 存档 **$0.10/min**（**12 倍价差**）；Azure 视频 **$0.045/0.09/0.15/min**。

---

## 19. 中国厂商：把"语义"做成可交付物的四种形态

### 19.1 海康威视：四层全栈，且给了最完整的规模数字

**体系**（官方，2026-07-16）：观澜 = "基础大模型（物联感知 / 多模态 / 语言）—垂类大模型—大模型产品—行业应用"四层；覆盖 **90+ 行业、2000+ 场景、600+ 解决方案、上千款**大模型软硬件产品。
关键表述："**从单纯解析视觉场景，到能够理解场景语义的智能转变**"（大模型一体化平台页），并把 DeepSeek 的"语言理解、知识推理、**工具调用与协同**"与观澜的感知能力并列——这是国内厂商对"感知模型 + 认知模型分工"最清晰的官方描述。

**可引用的规模/效果数字**：

| 场景 | 数字 | 证据 |
|---|---|---|
| 周界 | 误报率 **↓90%+**；纵深 **5–20 m → 5–65 m**；小目标"更小像素可检出" | B（[官网](https://www.hikvision.com/cn/NewsEvents/Newsroom/2025/2025-03-11/)） |
| 高速（山西） | **12 类**事件；日均 **600+** 警情；准确率 **98%**；**5 s** 推送；事故率 **-46%**、次生 **-30%** | B（[官网](https://www.hikvision.com/cn/NewsEvents/Newsroom/2026/2026-07-16/)） |
| 森林防火（张家港） | 无效告警 **-94%**；人工研判工作量 **-95.5%** | B（同上） |
| 化工（万华蓬莱） | **3000+** 视频点位，滴漏/液位/烟雾/火焰/表计 | B（同上） |
| 平台 | **200+** 功能应用、**300+** 常见算法；3 万+ 硬件型号、800+ 协议 | B（[官网](https://www.hikvision.com/cn/NewsEvents/Newsroom/2025/2025-03-20/)） |

**误报治理的具体手法（官方原话，比"用了大模型"有用得多）**：
- 抛洒物："不再受困于**树影、水渍、标线、标牌**等干扰"；
- 停车："精准区分**标牌、缓行车辆、施工车辆**，基于**车辆停留时长、位置偏离车道线**的动态特征综合判断"；
- 架构："基于 **Transformer** 架构的模型…更强的全局特征提取能力和**上下文建模**能力"；
- 融合："雷视一体机…毫米波雷达秒级初检 → 大模型**决策级融合**"。
（[海康 2025-03-05 报道](https://www.toutiao.com/article/7478206355153682983/)，B/C）

**最诚实的一句话（建议直接引进我们的立项材料）**：
> "以一条布设了 **1500 路**摄像机的高速路段来举例，传统算法**日均能感知 1000 余次事件**，如何减少其中无效的事件，降低人工复核的工作量…将是提升高速公路运营效率的关键。"

→ 即：**在 1500 路规模下，"检测"早已不是瓶颈，"判读 + 复核"才是**。

### 19.2 大华：把"无需规则配置"当成卖点

星汉大模型（2023-10 发布，2025-03 升级 2.0）官方五点优势中，三条直接对应场景语义：
1. "具备**理解复杂行为**的能力，实现从感知解析、简单认知升级到复杂认知理解业务"（点名"流程合规、暴力抛物"）；
2. "**自动理解功能和场景，无需规则配置**，解决小模型方法核验规则繁琐费力的问题"；
3. "**大小模型协同部署**，实现大模型系统算力成本可控"；
4. 长尾："设备漏油检测…现在通过**图像和文本提示**即可实现"。
（[大华官网](https://www.dahuatech.com/news/info/1062.html)，B）

落地数字（媒体专访，C）：煤矿**传送带大块物体检测/跑偏**准确率 **80% → 93%**；矿下高温/差光照环境"**正确报警率 ≥85%**"。([36 氪](https://m.36kr.com/p/3353169306809217))

> 注意口径差异：这里给的是"正确报警率"（precision 类），不是"检出率"。工业界更愿意报 precision，因为**误报直接等于人力成本**。

### 19.3 商汤 / 依图：把 Agent 写进产品定义

**商汤方舟 VL**：官方把痛点定义为"交互方式单一化、**泛化场景看不懂**、**复杂场景误报高**、大模型应用难上手"；解法是"用 **Agent 技术**把需求描述转为具象指令" + "视觉-语言多模态大模型（图文对比/文本理解生成/交错图文理解）" + "**少量正负样例 + 提示词**一键生成模型"。
交付指标：12345 工单分拨 **10 倍+**，"经**二次复核**准确率超 **90%**"。([产品页](https://www.sensefoundry.cn/product/2.html)，B)

**依图天问 4.5**：强调"**场景关系理解**""小目标""无人机视角"；发布"**小明智能体**"——"一句话任务需求 → 自动拆解为**多条件算法布控任务**"；工程指标：最少正例样本 **-75%**、迭代"分钟级"、上线"天级"；宣称"**零样本生成算法**"。
([依图新闻](https://www.yitutech.com/cn/news/%E5%A4%A9%E9%97%AE%E5%A4%A7%E6%A8%A1%E5%9E%8B%E5%86%8D%E5%8D%87%E7%BA%A7%EF%BC%8C%E4%B8%8D%E4%BB%85%E8%83%BD%E2%80%9C%E7%9C%8B%E2%80%9D%E6%87%82%E8%A7%86%E9%A2%91%EF%BC%8C%E6%9B%B4%E8%83%BD%E5%BF%AB%E9%80%9F%E5%AE%9E%E7%8E%B0%E5%B0%8F%E7%9B%AE%E6%A0%87%E8%AF%86%E5%88%AB%E3%80%81%E5%9C%BA%E6%99%AF%E5%85%B3%E7%B3%BB%E7%90%86%E8%A7%A3)，B)

> 这两家共同的启示：**"一句话 → 布控任务"的能力，本质是"自然语言 → 检测器/规则/prompt 的组合"，而不是端到端 VLM。** 这正是我们要做的"意图→计划"层。

### 19.4 宇视 / 旷视 / 云从：能力边界

- **宇视梧桐 2.0**：融合 NLP + 视频特征 + 语音，支持**自然语言检索视频**（官方例："河边钓鱼的人"）；另有 AI ISP 路线（猎光 2.0）宣称 ≤0.0001 lux 成像。([宇视](https://cn.uniview.com/About_Us/News/News_Media/202408/820405_140493_0.htm)，B)
- **旷视**：盘古为"AIoT 视图综合应用平台"（楼宇园区），人脸/人体/车辆识别 + 边缘算法引擎。([盘古文档](https://pangu-docs.megvii-inc.com/220/)，C) 事件语义的公开技术文档**未找到**。
- **云从**：从容大模型 + 训推一体机。([产品页](https://cloudwalk.com/product/index/id/21)) 视频事件语义路线与指标**未找到公开数据**。

### 19.5 云厂商：不做安防，做媒资

| 厂商 | 产品 | 真实能力 | 结论 |
|---|---|---|---|
| 腾讯云 | 视图 AI / 媒体智能 | 视频质检（抖动/低光照/过曝/花屏）、智能修复、横竖屏转换、擦除填充 | **媒资生产**，非事件告警（[链接](https://www.tencentcloud.com/solutions/aimedia?lang=zh)） |
| 阿里云 | 视图计算 VEC | 边缘节点下沉、GB/T28181 接入、达摩院 **15 大类 / 200+ 原子化能力**做结构化；数百毫秒直播延迟、秒级回看 | **结构化 + 上云**，事件判读需自建（[链接](https://www.aliyun.com/product/vs)） |
| 百度智能云 | 公路事件检测一体机 | **40B** 交通多模态 + 蒸馏 **8B/2B**/视觉轻量；"一检快扫 → 二检研判"；边缘/中心一体机/算法授权 | 三家云里**唯一**把"事件判读"做成产品的（[链接](https://d.youth.cn/newtech/202608/t20260824_16831265.htm)） |

百度案例的**误报治理写法值得逐句抄**：
- 传统算法会把"**警车停在应急车道处理事故**"判成"异常停车导致拥堵"——大模型用"车道结构 + 通行状态 + 参与者行为"纠正；
- 部署形态支持"在原有系统上**增加实时检测或告警复核能力**"——把"复核"当独立可售能力；
- 实测（自称）：佛开高速日间 **>95%**；京雄高速加复核后 **>95%** 且**人工介入 -50%**。

### 19.6 华为好望：算法商城把"事件"变成 SKU（本轮最有商业价值的表）

| 算法 | 价格 | 供应商 |
|---|---|---|
| 高空抛物智能检测（SDC D 系列） | **¥999 / 路** | 英特灵达 |
| 阳光厨房四合一检测 | **¥1,650 / 路** | 安徽水天 |
| 路内泊车高位视频识别 | **¥4,500 / 路** | 桂林金铱星 |
| 水尺识别 | **¥3,800 / 路** | 武汉倍特威视 |
| 智慧城管·无照经营游商 | **¥2,000 / 路** | 考拉悠然 |
| 倒地检测（不含调测） | **¥399 / 路** | 北博厦门 |

（[华为好望商城](https://marketplace.huaweicloud.com/markets/holosensstore/index.html)，A（实时报价页））

> 三点判断：
> 1. **长尾事件在工业界是"一个一个买算法"，不是"一个大模型通吃"**；
> 2. 价格带宽 **¥399–¥4500/路**，正好覆盖"简单状态判断（倒地）"到"复杂轨迹推断（抛物溯源到楼层）"的难度梯度；
> 3. 我们的 `scenario/packs/` 应该能直接映射到这种报价单元。

---

## 20. 国际厂商：两条"AI-native"路线，别混为一谈

### 20.1 BriefCam（Milestone 产品线）：时间压缩，不是语义理解

briefcam.com 301 到 `milestonesys.com/products/briefcam/`，页脚 "Copyright © 2026 Milestone Systems A/S" —— 品牌已并入 Milestone。
产品分四档：Investigator（执法/文件）、Rapid Review（最快回看）、Protect（调查+告警+看板）、Insights（多站点）。
能力：**VIDEO SYNOPSIS**、场景过滤器（区域/路径/越线）、热力图（活动/停留/常见路径/背景变化）、全局过滤（类别/属性/方向/速度）、外观相似检索、人脸（可选）、车牌、跨摄搜索、**基于规则的告警**、自定义类别、人数/群体/拥挤。
（[产品页](https://www.milestonesys.com/products/briefcam/)，A/B）

→ **无任何官方材料提到 VLM/基础模型**。它卖的是"24 小时压成几分钟"和属性检索。

### 20.2 Avigilon（Motorola Solutions）：自学习异常检测，能报"异常"不能报"持棍"

官方 14 页视频分析指南原文（A 级）：
- **UAD/UMD**："**learns what a scene typically looks like** to detect and flag activity that deviates"；覆盖 "faster speeds / unusual locations / unusual time of day / velocity / **sound**"；
- Unity 分析为 "**self-learning**"，配 **Focus of Attention** 界面做复核；
- **Appearance Search**："As you search, Appearance Search **learns what you are looking for**"（查询即标注，相关性反馈）；
- Alta（云）侧另有人脸、车牌、人群/物体、PPE。
（[PDF](https://www.avigilon.com/fs/documents/Unity-and-Alta-guide.pdf)，A；[Alta](https://www.avigilon.com/alta)，B）

→ 这是**无规则 novelty detection**：零配置、可覆盖未知异常，但**不可解释、不可定向**。它能说"unusual"，说不出"持棍"。

### 20.3 Genetec / Milestone / Axis：平台层明确不自建语义

- **Citigraf** = 多源（枪声/ALPR/VMS/RMS）融合的**城市级态势与决策支持**，客户是 RTCC（[链接](https://www.genetec.com/products/operations/citigraf)）。语义发生在**数据融合层**，不在像素层。
- **XProtect** = 平台 + **MIP SDK** 第三方分析生态（[SDK 文档](https://doc.developer.milestonesys.com/mipsdk/gettingstarted/intro_analytics.html)）+ Extensions 商城（[链接](https://www.milestonesys.com/products/xprotect-extensions/)）。
- **AXIS Object Analytics** = **预装、免费、边缘**；detect/classify/track/count 人车；场景=区域/越线/停留/徘徊/违停（[链接](https://www.axis.com/products/axis-object-analytics)）。
  → 它定义了行业的**地板价：基础检测已经免费**。我们只能卖"语义"。

### 20.4 Ambient.ai：低误报的真正来源是"跨模态上下文"，不是更大的 VLM

官方叙事（B）：
- 定义 Agentic Physical Security：系统"**perceives, reasons, assesses and responds**"，四步循环"each cycle **learning and compounding**"；
- 明确用 **"Reasoning vision-language models read scenes in context"**；"This is not automation…**agentic**"；
- 产品三层：Reasoning AI Platform / Ambient Foundation（AI-native VMS）/ Threat Detection / Access Intelligence。

**降误报的六个机制（每条都能被我们直接复制）**：
1. **重定义问题**：企业 GSOC 的 "false alarm rate **north of 98%**"——几乎每个告警都是死路。
2. **跨模态相关**："Correlating **PACS door events with live video** validates access alarms, exposes tailgating in real time, and can **automatically clear most nuisance door sensor alerts**"；"in some cases automatically clearing **95% of door sensor alerts**"。
3. **多信号汇聚才升级**："When multiple signals converge (forced-open alarm **plus** door-line crossing on video), the **confidence score spikes** and the alert stays."
4. **上下文改写同一物体**：厨房的刀 = "authorized kitchen activity"；大堂的刀 = "weapon brandished" 高危升级。徘徊 → 出现喷漆罐 → 自动改为 "graffiti tagging" → 出现面罩+撬棍 → "break-in tools detected"。**告警是随时间演化重新分类的。**
5. **隐私设计**：不用人脸/生物特征，靠 **trajectory / posture / dwell time / location** 等行为签名识别蒙面人。
6. **规模化调度**：**Agentic Video Walls 每 60 秒只呈现 1 个焦点事件**；运维 pin/dislike 让 agent "gets sharper"；自然语言取证（"show me a person carrying a laptop at the front door yesterday afternoon"）+ click-to-track 跨摄生成时间线 + 一键生成 case narrative。
（[博客](https://www.ambient.ai/blog/slash-false-alarms-ai-security-systems)；[Foundation](https://www.ambient.ai/products/ambient-foundation)；[Agentic](https://www.ambient.ai/agentic-physical-security)）

**公开数字**：98%（行业基线，其口径）、95%（门磁告警自动清除，**some cases**）、**150+** 预定义事件、**60 s/焦点事件**、VMS 许可仅占 5 年 TCO 的 **20–30%**。
**未公开**：每路成本、GPU 用量、召回率、人审比例绝对值。

### 20.5 Actuate：同样是"AI-native"，但它是多模型集成 + 固定类目

- 主页标题即 "**Reduce False Positives By 95%+**"；正文："AI processes video through **multiple models**, effectively minimizing false positive alarms **more than any single-model**"。
- 按**摄像头订阅**，四档（Classic/Pro/Premium），"不参与价格叠加"；目标客户 **CMS / ARC / GSOC / MSP**（第三方监控中心）。
- 分析清单是**封闭类目**：Intruder Low/High Res、Loitering、Line Crossing、Vehicle Logo、Crowd、Gun、Slip & Fall、Fire、PPE——**无自然语言定义事件**。
- 工程细节：**Dynamic Slicing**（不降采样高分辨率流，保住检测距离）、去鱼眼畸变、摄像机健康监测（模糊/偏转/遮挡/离线）、Scene Change Detection。
- 价格：动态报价表，正文只有 "as little as a bag of chips per month"，**未找到公开单价**。
（[主页](https://actuate.ai/)；[定价页](https://actuate.ai/pricing/)）

> **这是本报告最重要的一个反直觉发现**：两家都能宣称 95%，但 **Actuate 根本不用 VLM**。
> 说明"AI-native 安防"是个营销品类，不是技术路线；**"95% 降误报"这个指标本身无法区分技术代际**。

### 20.6 其余厂商一行定位

| 厂商 | 定位 | 语义边界 | 源 |
|---|---|---|---|
| Verkada | 混合云 VMS | 强项是 **freeform text 检索**人/车，不是实时语义告警 | [blog](https://www.verkada.com/blog/ai-powered-search/) |
| Vaidio | AI 视觉平台 | **30–35 个固定**分析项；取证"数千小时 <2 秒"（宣称） | [platform](https://www.vaidio.ai/platform) |
| IntelliVision | 分析套件 | 人车检测计数/区域入侵/ALPR 等固定类目 | [链接](https://www.intelli-vision.com/intelligent-video-analytics/) |
| Eagle Eye | 云 VMS + Bridges | 云 VMS 为底座，分析靠生态 | [链接](https://www.een.com/video-analytics/) |
| Oosto | 人脸识别 | 以 **watchlist 人脸**为核心，非行为语义 | [链接](https://oosto.com/homepage/) |
| Sprinx | 交通 AID | 高速/隧道/桥梁事件检测 + 交通数据，**跑在 Axis 相机上** | [traffix.ai](https://sprinx.ai/products/traffix-ai/) |

---

## 21. NVIDIA VSS：目前唯一给出"完整 agent 架构 + 官方基准数字"的参考实现

### 21.1 三层架构（v3.3.0，官方文档原文）

| 层 | 组件 | 职责 |
|---|---|---|
| **Real-Time Video Intelligence** | **RT-CV** | DeepStream + **RT-DETR / Grounding DINO / Sparse4D**：检测、分类、多目标跟踪 |
| | **RT-Embedding** | **Cosmos-Embed1**：视频/图像/文本语义向量 |
| | **RT-VLM** | **Cosmos Reason 1/2、Qwen3-VL**：caption、incident、anomaly |
| **Downstream Analytics** | **Behavior Analytics** | 跨相机跟踪，算 **speed / direction / trajectory**；空间事件（tripwire、ROI 进出）；按**可配置规则**（proximity / restricted zones / confined areas）生成 incident |
| | **Alerts Microservice** | 按告警时间戳**回取视频片段** → **VLM 验证真实性** → **confirmed / rejected / unverified** + **reasoning trace** → Elasticsearch（可选 Kafka） |
| **Agent / Offline** | 顶层 agent | **MCP** 统一调用：VLM 理解、embedding 检索、长视频摘要、片段检索 |

（[Architecture](https://docs.nvidia.com/vss/latest/content/architecture.html)，A）

**五个官方参考工作流**：Q&A+报告、**Alert Verification（CV 产生告警 → VLM 复核降误报）**、Real-Time Alerts（VLM 连续看流）、Video Search（embedding）、Long Video Summarization（分块 + caption 聚合）。

> 与我们的对应关系：**RT-CV ≈ 我们的 L1 小模型；Behavior Analytics ≈ 我们的几何/状态机；Alerts Microservice ≈ 我们的 P2 三态裁决；Agent ≈ 我们的 A2/A3。** 这不是巧合，是同一问题的收敛解。

### 21.2 官方基准（VSS 3.2，1080p@30fps，FP16，TensorRT）——本报告最硬的一组数字

**RT-CV 单卡最大并发路数（含跟踪）**

| GPU | RT-DETR (ResNet50) | RT-DETR (EfficientViT/L2) | Grounding DINO |
|---|---|---|---|
| H100 | **50**（avg 408 ms / p95 901 ms） | 11 | **6** |
| RTX Pro 6000 SE | 29 | 17 | 5 |
| L40S | 15 | 4 | 3 |
| DGX Spark | 5 | 3 | 1 |
| AGX Thor | 4 | 3 | 1 |

官方附注：生产部署留 **10–15% 余量**。

**RT-VLM 单卡并发（Cosmos3 Nano Reasoner，FP8，vLLM；10 s 切片 / 80 帧 / 448×448 / 7,840 vision tokens）**

| 模式 | H100 最大路数 | 切片 E2E 均值 | p95 |
|---|---|---|---|
| Alerting（OSL=1，只出 Yes/No） | **51** | **3.6 s** | 4.95 s |
| Captioning（OSL=100） | 33 | 4.78 s | 6.44 s |

**长视频文件处理（H100，单请求）**：60 min → **108 s**（告警）/ **131 s**（描述）。

（[RT-CV perf](https://docs.nvidia.com/vss/appendix/performance/microservices/rt-cv-performance.md)；[RT-VLM perf](https://docs.nvidia.com/vss/appendix/performance/microservices/rt-vlm-performance.md)，A）

**三条工程推论**：
1. **开放词汇检测不能用于全量**：GDINO 6 路 vs RT-DETR 50 路（**1/8**）。开放词汇只能做候选帧复核。
2. **VLM 必须被触发**：1000 路全量 10 s 判读 ≈ 20 张 H100，商业不可行；触发率压到 3% 则 <1 张卡。
3. **"1 小时视频 2 分钟出结论"是可实现的**（108 s），但"1000 路 × 24 h 全量深看"不可实现。**宣传口径必须区分这两件事。**

### 21.3 边缘与生态

- 参考 profile：数据中心 GPU / **DGX Spark / IGX Thor / AGX Thor / Jetson AGX Orin** / Helm-K8s；全流程可离线、无数据出域；本地 NIM 需 **NVIDIA AI Enterprise** 许可。
- 官方强调"**swap VLMs and LLMs without rebuilding services**"——**模型可替换是架构要求**。
- 组件分工：**DeepStream**（流处理/多路解码/批推理/跟踪）、**TAO**（微调/剪枝/量化）、**Metropolis**（平台叙事 + 微服务）、**Cosmos-Reason**（Physical AI 推理 VLM）、**NIM**（容器化推理）。
（[Edge](https://docs.nvidia.com/vss/appendix/additional-deployments/edge-deployment)；[DeepStream](https://developer.nvidia.com/deepstream-sdk)；[TAO](https://developer.nvidia.com/tao-toolkit)；[Cosmos](https://www.nvidia.com/en-us/ai/cosmos/)）

---

## 22. 云厂商：能力边界清晰，定价可核（本轮亲测页面价格）

### 22.1 Google Cloud Video Intelligence（按视频分钟，向上取整；每月前 1000 分钟免费）

| 能力 | USD/分钟 |
|---|---|
| Label detection | **0.10**（量价 0.09 / 0.08） |
| Shot detection | 0.05 |
| Object tracking | **0.15** |
| Person / Face detection | 0.10 |
| Text / Logo detection | 0.15 |
| Speech transcription | 0.048 |
| Explicit content | 0.10 |

（[定价页](https://cloud.google.com/products/video-intelligence/pricing)，A）

### 22.2 AWS Rekognition Video

| 能力 | 价格 |
|---|---|
| **Streaming video events**（KVS 触发，单事件最多 120 s） | **$0.00817/分钟** |
| Stored：Label Detection | $0.10/分钟 |
| Stored：Shot Detection | $0.05/分钟 |
| Stored：Content Moderation | $0.10/分钟 |
| 免费额度 | 12 个月 / 每月 60 分钟 |

（[定价页](https://aws.amazon.com/rekognition/pricing/)，A）

> **12 倍价差**（流式 0.00817 vs 存档 0.10）是云厂商在用价格引导"**本地触发、只送短片段上云**"——与 VSS 的"触发式 VLM"是同一个经济学。
> 但如 §18.2 所述，Streaming 对新客户的可用性已受限，**价格不能当作可用性证据**。

### 22.3 Azure AI Video Indexer（按输入分钟）

| 预设 | USD/分钟 |
|---|---|
| Basic / Standard / Advanced **Audio** | 0.0126 / 0.024 / 0.04 |
| Basic / Standard / Advanced **Video** | **0.045 / 0.09 / 0.15** |
| Video modification（转码/人脸遮罩） | 0.01 |
| 免费试用 | 网页 10 h / API 40 h |

（[定价页](https://azure.microsoft.com/en-us/pricing/details/video-indexer/)，A）

### 22.4 能力边界（三家一致）

| 维度 | GCP VI | AWS Rekognition Video | Azure VI |
|---|---|---|---|
| 定位 | 内容理解（标签/镜头/追踪/文字） | 审核 + 人脸/轨迹 + 流式事件 | **媒体索引**（语音/说话人/OCR/关键词） |
| 行为语义 | 无 | 无 | 无 |
| 实时告警 | 非主打 | 有（可用性受限） | 非主打 |
| ROI/多帧确认/三态/复核工作流 | **全无** | **全无** | **全无** |
| 计费单位 | 视频分钟 | 视频分钟/图片张 | 视频分钟 |

→ 云 API 是**"眼睛的租用"**，不是**"值班员"**。把云当眼睛可以，当值班员不行。

---

## 23. 横向对比（第二轮视角：按"语义从哪来"分类）

| 语义来源 | 代表 | 优点 | 硬伤 |
|---|---|---|---|
| **A. 预定义类目检测**（目标+属性+规则） | Axis AOA、IntelliVision、华为好望商城、BriefCam、Vaidio、Actuate | 便宜、稳定、可解释、边缘可跑 | 覆盖不了新事件，每个事件都要单独立项 |
| **B. 自学习异常检测**（novelty） | Avigilon UMD/UAD | 零配置、能发现未知异常 | 只会说"unusual"，不可定向、不可解释 |
| **C. 行为规则引擎**（轨迹/区域/时长/越线） | NVIDIA Behavior Analytics、BriefCam 场景过滤、Actuate Loitering | 精确、低误报 | 只能表达"可几何化"的事件（尾随、逆行、滞留都还行；持棍、轻生不行） |
| **D. VLM 上下文推理** | Ambient、海康文搜/观澜、商汤 VL、依图天问、百度 40B、NVIDIA RT-VLM | 能处理开放语义与上下文（刀在厨房 vs 大堂） | 贵、慢、不可解释、需 prompt 工程与评测 |
| **E. 跨模态上下文** | Ambient（PACS+视频）、海康（雷达+视频）、Genetec（多源融合） | **降误报性价比最高** | 依赖客户已有系统与数据打通 |
| **F. 人工运营** | 所有 | 兜底、处理长尾 | 成本线性增长，注意力会衰减 |

**工业界的真实组合永远是 D+E+C+A+F**：A/C 做全量筛，E 做上下文提纯，D 做疑难裁决，F 兜底。

---

## 24. 对「通用 video agent」的 5 条结论（第二轮独立得出，与 §13 互为补充）

### 结论 1：把"级联"写进产品定义，并公开"VLM 调用率"这个指标
硬约束：H100 上 VLM 51 路（10 s 粒度）、GDINO 6 路、RT-DETR 50 路。
→ 产品叙事应是"**每 100 路每小时只花 N 次 VLM 调用**"，而不是"每路每秒都看懂"。
→ 建议对外披露三个数：**触发率、VLM 调用次数/小时、VLM 覆盖率**。这是把工程真相变成信任资产。

### 结论 2：上下文源比模型参数更值得投入
Ambient 95% 来自 PACS+视频；海康来自雷达+视频；百度来自车道结构+通行状态。
→ 我们缺的不是更强的 VLM，而是**班次表/施工计划/门禁/工单/GIS/历史频次**这些"非视频上下文"。
→ 最高性价比的下一步：给 agent 增加**时间上下文（班次/课表/时刻表）**与**历史频次上下文（该点位该时段的事件基线）**。前者直接解决"地铁逆行是不是演练""校园持棍是不是保安"，后者直接给"异常于常态"提供先验。

### 结论 3：三态裁决 + 理由链 + 落库，是已经被工业验证的正确设计
NVIDIA Alerts Microservice = confirmed/rejected/unverified + reasoning trace → Elasticsearch；我们的 P2 = confirmed/rejected/unreviewed + 原话 + 落库。
→ 差别只在命名与工程完备度。**应把它固化为产品契约**（外部可获得、可审计、可回放），并补上 NVIDIA 有的"verification-failed"这一态（我们缺"验证失败"与"未复核"的区分）。

### 结论 4：交付物必须是"复核队列 + 覆盖声明"，KPI 用"人工复核量下降"
证据：海康"人工研判 -95.5%"、百度"人工介入 -50%"、Ambient"60 s 一个焦点事件"、Avigilon"Focus of Attention"、商汤"经二次复核"。
→ 报告不是终点，**复核队列才是**。覆盖声明（细看/仅索引/未查看）必须默认出现在每份报告顶部——这正是我们 012 已做的设计，应提升为对外差异化卖点。

### 结论 5：长尾用"场景包 + 文本定义 + 少量样本"，并按"事件类型 × 路数"报价
证据：华为好望 ¥399–4500/路（6 个真实 SKU）、依图样本 -75%、商汤少样本+提示词、海康自定义文本预警+在线微调、Actuate 四档订阅。
→ 每个 pack 应包含五件套：**自然语言事件定义 / 免费触发条件 / VLM 判据（含反例）/ 标定参数 / 交付模板**。
→ 并补一个"**一句话新增事件**"入口（文本 → 判据 prompt → 少量样例校准 → 落 pack），这是对标海康/依图/商汤的必备能力，也是我们相对纯 CV 厂商的差异点。

---

## 25. 第二轮补充：诚实清单（本轮仍未查到）

| 想知道 | 状态 |
|---|---|
| 海康/大华事件检测的 FAR（次/小时/路）与 PD 原始测试集 | **未找到公开数据**（只有"降低 90%""准确率 98%"这类无基线口径） |
| 海康周界相机最小检出像素（二手称 20px→10px） | 官网只写"更小像素"；具体数值仅见[知乎转载](https://zhuanlan.zhihu.com/p/29606373034)（C），未在官网核实 |
| Ambient 每路成本 / GPU 用量 / 人审比例绝对值 | **未找到公开数据** |
| Actuate 每路单价 | **未找到公开数据**（动态报价表） |
| BriefCam 单机并发路数 / GPU 配置 | **未找到公开数据**（只给 Husky 一体机型号） |
| Avigilon UMD 的误报率/灵敏度量化 | **未找到公开数据**（仅定性） |
| 云视频 API 的按路并发配额上限 | **未找到公开数据**（按分钟计费，无并发承诺） |
| 任何厂商对"持棍/尾随/跳桥/逆行/抱箱上扶梯"的公开评测 | **未找到公开数据** ← 这既是能力边界，也是我们自建评测集的理由 |

---

## 26. 第二轮补充 URL 清单

**中国厂商**
1. 海康《观澜大模型白皮书（2026 版）》— https://www.hikvision.com/cn/NewsEvents/Newsroom/2026/2026-07-16/
2. 海康 视觉大模型周界摄像机 — https://www.hikvision.com/cn/NewsEvents/Newsroom/2025/2025-03-11/
3. 海康 大模型一体化平台 — https://www.hikvision.com/cn/NewsEvents/Newsroom/2025/2025-03-20/
4. 海康 新一代事件检测系列（交通）— https://www.toutiao.com/article/7478206355153682983/
5. 海康 AI 开放平台 — https://ai.hikvision.com/open-ability
6. 文搜超脑（百科）— https://baike.baidu.com/item/%E6%96%87%E6%90%9C%E8%B6%85%E8%84%91/68649375
7. 大华 星汉大模型 — https://www.dahuatech.com/news/info/1062.html
8. 大华 36 氪专访（煤矿 80%→93%）— https://m.36kr.com/p/3353169306809217
9. 大华 巨灵 AI 开放平台 — https://ai.dahuatech.com/
10. 商汤 SenseFoundry VL — https://www.sensefoundry.cn/product/2.html
11. 依图 天问 4.5 — https://www.yitutech.com/cn/news/%E5%A4%A9%E9%97%AE%E5%A4%A7%E6%A8%A1%E5%9E%8B%E5%86%8D%E5%8D%87%E7%BA%A7%EF%BC%8C%E4%B8%8D%E4%BB%85%E8%83%BD%E2%80%9C%E7%9C%8B%E2%80%9D%E6%87%82%E8%A7%86%E9%A2%91%EF%BC%8C%E6%9B%B4%E8%83%BD%E5%BF%AB%E9%80%9F%E5%AE%9E%E7%8E%B0%E5%B0%8F%E7%9B%AE%E6%A0%87%E8%AF%86%E5%88%AB%E3%80%81%E5%9C%BA%E6%99%AF%E5%85%B3%E7%B3%BB%E7%90%86%E8%A7%A3
12. 宇视 梧桐-2 — https://cn.uniview.com/About_Us/News/News_Media/202408/820405_140493_0.htm
13. 旷视 盘古 — https://pangu-docs.megvii-inc.com/220/
14. 云从 从容 — https://cloudwalk.com/product/index/id/21
15. 华为好望商城（按路报价）— https://marketplace.huaweicloud.com/markets/holosensstore/index.html
16. 腾讯云 视图 AI — https://www.tencentcloud.com/solutions/aimedia?lang=zh
17. 阿里云 视图计算 VEC — https://www.aliyun.com/product/vs
18. 百度 公路事件检测一体机 — https://d.youth.cn/newtech/202608/t20260824_16831265.htm

**国际厂商**
19. Milestone BriefCam — https://www.milestonesys.com/products/briefcam/
20. Avigilon 视频分析指南 PDF — https://www.avigilon.com/fs/documents/Unity-and-Alta-guide.pdf
21. Avigilon Alta — https://www.avigilon.com/alta
22. Genetec Citigraf — https://www.genetec.com/products/operations/citigraf
23. Milestone MIP SDK analytics — https://doc.developer.milestonesys.com/mipsdk/gettingstarted/intro_analytics.html
24. Milestone XProtect extensions — https://www.milestonesys.com/products/xprotect-extensions/
25. AXIS Object Analytics — https://www.axis.com/products/axis-object-analytics
26. Ambient Agentic Physical Security — https://www.ambient.ai/agentic-physical-security
27. Ambient 误报治理长文 — https://www.ambient.ai/blog/slash-false-alarms-ai-security-systems
28. Ambient Foundation — https://www.ambient.ai/products/ambient-foundation
29. Ambient AI-native VMS — https://www.ambient.ai/ai-native-video-management
30. Ambient Threat Detection — https://www.ambient.ai/products/ambient-threat-detection
31. Actuate 主页 — https://actuate.ai/
32. Actuate 定价 — https://actuate.ai/pricing/
33. Verkada AI search — https://www.verkada.com/blog/ai-powered-search/
34. Vaidio Platform — https://www.vaidio.ai/platform
35. IntelliVision — https://www.intelli-vision.com/intelligent-video-analytics/
36. Eagle Eye — https://www.een.com/video-analytics/
37. Oosto — https://oosto.com/homepage/
38. Sprinx traffix.ai — https://sprinx.ai/products/traffix-ai/

**NVIDIA**
39. VSS Blueprint GitHub — https://github.com/NVIDIA-AI-Blueprints/video-search-and-summarization
40. VSS Architecture — https://docs.nvidia.com/vss/latest/content/architecture.html
41. VSS RT-CV 性能 — https://docs.nvidia.com/vss/appendix/performance/microservices/rt-cv-performance.md
42. VSS RT-VLM 性能 — https://docs.nvidia.com/vss/appendix/performance/microservices/rt-vlm-performance.md
43. VSS 边缘部署 — https://docs.nvidia.com/vss/appendix/additional-deployments/edge-deployment
44. DeepStream — https://developer.nvidia.com/deepstream-sdk
45. TAO — https://developer.nvidia.com/tao-toolkit
46. Metropolis — https://developer.nvidia.com/metropolis
47. Metropolis Microservices — https://developer.nvidia.com/metropolis-microservices
48. NVIDIA Cosmos — https://www.nvidia.com/en-us/ai/cosmos/

**云厂商**
49. GCP Video Intelligence 定价 — https://cloud.google.com/products/video-intelligence/pricing
50. AWS Rekognition 定价 — https://aws.amazon.com/rekognition/pricing/
51. Azure AI Video Indexer 定价 — https://azure.microsoft.com/en-us/pricing/details/video-indexer/
52. Azure AI Video Indexer 概览 — https://learn.microsoft.com/en-us/azure/azure-video-indexer/video-indexer-overview

---

*第二轮完成时间：2026-10-31。本节所有数字均可在上述链接中回溯；标注 B/C 的为厂商宣称或媒体报道，不得直接写入验收标准。*
