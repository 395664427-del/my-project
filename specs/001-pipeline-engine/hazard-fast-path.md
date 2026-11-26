# 公路风险快速链路（hazard fast path）

> 状态：**已实现并本机实跑**（2026-10-21）。本文只描述新增的快速链路，
> 不把 P0–P6 碰撞管线说成已被替代；两条链路按场景包的 `analysis_mode` 分派。

## 1. 为什么单独开一条链路

碰撞管线用 Gap 触发器与 L4 位移/间隙测量收口；抛洒物、逆行没有"接触瞬间"，
把事件硬塞进碰撞测量会得到无意义结论。快速链路保留同一套诚实规则
（零 token 先跑、三元组证据、双语、预算、降级、六章报告），但证据链换成：

```
P0 体检 → L0 免费信号 → L1 小模型候选 → P2 大模型复核 → P6 六章报告
```

小模型只负责**找候选 + 留证据帧**，大模型负责**复核/分类/写描述**，并且允许
否定小模型（误报是预期内的）。

## 2. 场景包契约

`ScenarioPack` 新增：

- `analysis_mode: "collision" | "hazard"`（默认 collision；hazard 必须启用小模型）
- `smallmodel: SmallModelSpec | None`

`SmallModelSpec` 的字段（全部有默认值，场景包按领域覆盖）：

| 字段 | 含义 |
|---|---|
| `engine` | `auto / yolox / motion / bright` |
| `model_path` | YOLOX-S ONNX 路径（默认 `var/models/yolox_s.onnx`） |
| `sample_fps` / `width` | 小模型采样率与工作宽度 |
| `camera_mode` | `auto / fixed / dashcam` |
| `roi` | 归一化检测区域 `x1,y1,x2,y2` |
| `min/max_area_ratio` | 前景/白块面积过滤 |
| `persist_s` | 抛洒物候选最短持续时间 |
| `wrong_way_angle_deg` | 固定机位方向反转阈值 |
| `approach_growth` / `approach_window_s` | 车载/夜间车灯逼近阈值 |
| `bright_threshold` | 夜间亮斑阈值 |

内置包：

| 包 | 事件 | 小模型策略 | GT |
|---|---|---|---|
| `road_debris@1.0` | `debris_spill` / `road_obstacle` | 固定机位 MOG2 + 白色面状物 | `eval/hazard/gt_debris.yaml` |
| `wrong_way@1.0` | `wrong_way` | 夜间亮斑 + 车载快速逼近；固定机位可切方向规则 | `eval/hazard/gt_wrongway.yaml` |

## 3. 小模型实现

`src/panoptes/smallmodel/`：

- `detector.py`：YOLOX-S ONNX（OpenCV DNN，不需要 torch）、MOG2 背景差分、
  白色面状物检测、夜间亮斑检测。ONNX 原始输出的 stride 顺序是
  `[32,16,8]`（与常见导出相反），已在 `_decode_yolox` 固定并加单测。
- `tracker.py`：IOU + 质心贪心跟踪，保留跨帧轨迹作为证据。
- `hazard.py`：规则层——抛洒物（新出现、随后静止、不落在车辆框内）、
  逆行（固定机位方向反转 / 车载快速逼近），输出带截图与指标的候选。

权重不随仓库提交：

```bash
scripts/fetch_smallmodel.sh
# → var/models/yolox_s.onnx（YOLOX-S COCO，约 35MB，校验 SHA256）
```

权重缺失时 `YoloXDetector.available=False`，报告写"小模型不可用"，
不会写成"小模型未发现异常"。

## 4. 大模型复核

`v-hazard@1.0` 提示词要求：

- 输入：候选摘要 + 4 张带小模型框的证据帧 + 至多 2 张裁剪；
- 输出：严格 JSON，含 `is_hazard`、`type_id`、时间、置信度、
  中英双语描述/周边/可能来源/采信理由；
- 小模型框可能是车灯、反光、路面标线或镜头污点，允许并鼓励否定；
- 缺一种语言时用候选的双语模板补齐，并在 `filled_from_candidate` 中登记。

报告中的"模型原话"带 `[zh]`/`[en]`，渲染时按语言只显示一侧；
`[[zh]]…[[en]]…` 标记用于 rationale/limitations 的逐段双语。

## 5. 本机实测（2026-10-21）

真实网关：`deepseek-v4.1-flash`（系统档案，已通过带图测试）。

| 场景 | 视频 | 端到端 | 模型调用 | 输入/输出 token | 结果 |
|---|---|---:|---:|---|---|
| 抛洒物（EN） | 7.0s 固定机位 CCTV | **7.1–7.2s** | 1 | 2006 / 410–467 | 1 个确认事件 4.12–7.0s，conf 0.75–0.85 |
| 逆行（EN） | 16.0s 夜间车载 | **20.4s** | 2 | 4055 / — | 候选 0–4.9s 被排除（车灯反光）；10.88–12.8s 确认，conf 0.60–0.75 |
| 抛洒物（ZH） | 同上 | **6.7–11.1s** | 1 | 2006 / — | 1 个确认事件，中文六章报告 |
| 逆行（ZH） | 同上 | **19.9s** | 2 | 4055 / — | 1 个确认、1 个排除，中文六章报告 |

端到端均 <30s。VLM 复核真实引用了证据帧中的白板/车灯与连续帧变化；
逆行候选在中文报告里明确写"画面模糊，无法完全排除车灯或反光误报，置信度中等"。

## 6. 证据与产物

每个确认事件：

- `frames/*.jpg`：带小模型框与时间戳的证据帧，文件名形如
  `debris_spill_00_f_0004_41s.jpg`（平台媒体面与证据包只收集 `frames/`，前端据此解析时刻）；
  裁剪与 contact sheet 仍放 `smallmodel/`，仅作诊断，不进媒体面；
- `video_annotated.mp4`：确认候选的框烧进视频（被排除的候选不画）；
- `player_package.json`：`layers` 为 `l0/sweep(skipped)/focus/measure/events/control`,
  阶段集合 `plan.stages = ["P0","L0","L1","P2","P6"]`；
- `report.{md,html}` + `report.{zh,en}.{md,html}`：六章双语；
- `run_log.json`：`hazard.smallmodel`、`hazard.reviews`（含拒绝理由）、
  `latency`（smallmodel/review/total）。

报告版式（面向读者的结论优先结构）：

1. **明确结论**：一句话给出事件类型（如碰撞/异常停车/逆行/抛洒物）、判定状态
   （已确认/疑似/未检出）和依据；没有命中时明确写“未发现达到阈值的事件”，
   并列出**检查范围**与**未检出**类型——不能只写“发现险情”而看不出到底是什么；
2. **结论速览表**：分析结论、判定状态、检查范围、未检出、关键时段、画面位置、
   证据等级、置信度、事件/险情计数、建议动作；
3. **一句话结论**：用大白话说明“什么时间、什么位置、发生了什么”；
4. **场景表**：视频参数、机位、光照/天气、道路场景、小模型参数；
5. **事件时间线**：编号、时间、类型、画面位置、事件性质、状态/置信度；
6. **逐事件证据链**：一句话结论 → 关键帧截图 → 证据链表 → 定性分析表 →
   定量指标表 → 大模型复核表 → 模型原话；
7. 已知局限、参数与成本、人工复核建议（表格）。

“检查范围/未检出”来自场景包启用的 `event_types`（报告对象
`Report.checked_event_types`），报告层不写死交通词汇。历史任务可用
`scripts/rerender_hazard_reports.py` 重排（同时支持 hazard 与碰撞管线），
不重新调用模型。

定量指标来自 `Measurement.metrics`（旧产物回退解析 `notes` 中的 JSON），
报告渲染只输出表格，不把原始 JSON 倒进正文。

**报告语言**：`concern`（用户指令）能判定中/英文时，以指令语言为准；
无指令或无法判定才回退到界面/请求语言。平台在 `POST /api/tasks` 建任务时
写入任务语言，CLI 的 `--lang` 缺省也走同一规则。

**耗时口径**：`cost.end_to_end` 是引擎墙钟（从入口到产物落盘），
`cost.stage_sum` 是已注册阶段之和；两者都进报告。P6 覆盖报告生成与产物落盘，
不再只算 `events.json` 的写入时间。旧产物没有端到端字段时只显示阶段合计。

## 7. 测试

```bash
pytest tests/unit/test_hazard_packs.py \
       tests/unit/test_smallmodel_detector.py \
       tests/integration/test_hazard_pipeline.py -q
panoptes audit          # 双语缺翻 0
```

覆盖：包注册与 hazard 模式约束、YOLOX 解码顺序、白板检测、双语标记替换、
端到端（桩 VLM）确认/拒绝/无候选、运行记录与观影包层状态。

## 8. 已知边界（不掩盖）

- **只实现了快速档**：30 秒内短片、小模型候选 + 1–2 次 VLM 复核。
  3–5 分钟的事故深度分析仍走既有 `traffic` P0–P6 链路；其召回问题见
  `specs/002-agent-runtime/validation-2026-10-20.md`。
- **多摄像头轨迹/作案路径推演未实现**：没有跨相机标定、ReID、时空对齐数据面；
  不能把单相机逆行检测说成多摄像头推演。
- **抛洒物只覆盖固定机位**：车载视角下背景差分不可靠，`hazard.py` 明确不启用
  抛洒物候选并在报告里写"未冒充已筛查"。
- **YOLOX 是 COCO 通用检测器**：不识别"抛洒物"类别；抛洒物靠背景差分/白块规则，
  YOLOX 只用于车辆跟踪与排除车辆框内的前景。
- **夜间逆行依赖车灯**：只有车灯、无清晰车身时，结论必须保持"疑似"；
  真实固定机位方向判定需要标定车道方向，当前用轨迹主方向估计。
- **小模型权重未提交**：部署环境必须运行 `scripts/fetch_smallmodel.sh`；
  否则车辆检测降级，报告会如实登记。
- 测试视频来自公开网络，仅本机评估/演示，不随仓库分发。

## 9. 客户演示视频

本机生成（真实平台、真实任务、真实模型调用）：

- `runs/demo_recordings/Panoptes_RoadSafety_Demo_EN.mp4`（34s）
- `runs/demo_recordings/Panoptes_RoadSafety_Demo_ZH.mp4`（34s）

两段都覆盖：任务列表 → 抛洒物任务（P0/L0/L1/P2/P6 + 证据卡）→ 六章报告 →
逆行任务 → 逆行报告。
