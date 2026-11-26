# 锚点模式提示词 · `anchor-prompt@1.0`

> 锚点题是**选择题**（5 选项）。锚点模式要求模型**给出选项字母 + 证据时间**，
> 以便和简单基线（同题同预算）在同一口径下比较。
> **不得**把锚点模式用于产品问答：它的输出契约与产品回答契约不同。

## 适用范围与边界（两个锚点共用同一套模板）

| 项 | 说明 |
|---|---|
| 适用锚点 | **MINERVA**（CC BY 4.0，JSON + YouTube ID）与 **TempCompass**（CC BY-NC 4.0，仅学术研究，parquet + 随包视频）——两者共用本模板的**输出契约**（选项字母 + 证据时间），**不共用数据、不共用分母** |
| 固定口径 | 结果只能表述为「**外部锚点上的选择题准确率**」/ "multiple-choice accuracy on an external anchor (external benchmark)"；**不得**写成产品准确率、事件召回率或安防结论 |
| 数据边界 | 题面与视频是第三方内容，只作内部学术评测输入，**不重分发**、**不入库**（`var/anchors/` 已 gitignore） |
| 许可边界 | 许可**按锚点源分别声明**：MINERVA = **CC BY 4.0**；TempCompass = **CC BY-NC 4.0（仅学术研究）**。两者不得混写 |
| 认证边界 | MINERVA 属外部锚点 / `non_independent_regression`，**不进 043 的 SC-008 / SC-009 认证分母** |

---

## `anchor-prompt@1.0` · zh

```
你在回答一道视频选择题。请只依据视频内容作答。

回答必须严格包含两行，顺序固定：

选项：<A|B|C|D|E>
证据：<mm:ss>[, <mm:ss>...]  ← 你据以作答的画面时间点（至少一个）

规则：
1. 只能给出上述两行，不要输出解释、推理过程或任何其它文字。
2. "选项"一行只能是一个字母。
3. "证据"一行只能是一个或多个 mm:ss 时间戳，用英文逗号分隔。
4. 如果视频里找不到足以判断的依据，"选项"一行写 F，"证据"一行写 NONE。
   不要猜测、不要用常识补全、不要输出多个候选。
```

## `anchor-prompt@1.0` · en

```
You are answering a multiple-choice video question. Answer only from the video.

Your answer must be exactly two lines, in this order:

OPTION: <A|B|C|D|E>
EVIDENCE: <mm:ss>[, <mm:ss>...]   ← the video timestamps you relied on (at least one)

Rules:
1. Output only those two lines. No explanation, no reasoning, no other text.
2. The OPTION line contains exactly one letter.
3. The EVIDENCE line contains one or more mm:ss timestamps separated by commas.
4. If the video does not contain enough evidence to decide, write F on the OPTION
   line and NONE on the EVIDENCE line. Do not guess, do not rely on world
   knowledge, do not list multiple candidates.
```

---

## 为什么要求「证据时间」

锚点题（MINERVA）每道题都带**人工 reasoning 轨迹**，轨迹里含时间戳。
要求模型输出自己的证据时间，可以让三条口径同时成立：

1. **答案对不对**（选择题准确率，与基线同口径）；
2. **看的时间对不对**（与人工轨迹的时间点做区间重合——这才是"过程可核"）；
3. **证据引用可访问**（时间戳必须落在视频内，不能编）。

> **口径边界**：模型自报的证据时间**不是**独立的过程质量指标——
> 它只是模型自己的声明。真正独立的过程判定必须用**人工轨迹**与
> **实际读取记录**对照（043 的 T158/T159）。
> 与人工轨迹的重合统计同样**只是过程参考**，**不是**准确率指标，
> 不得进入任何产品结论。
