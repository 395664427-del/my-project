# Validation: 视频/大图并行分析（Video Agent Superpod）

**Date**: 2026-10-30 | **Spec**: [spec.md](./spec.md) | **Plan**: [plan.md](./plan.md)

> **结论（不可夸大）**：**未验证（not release-ready）**。
> 本规格的代码、契约与 fixture 级验证已完成；真实长视频、真实卫星影像的**目标召回/精度**
> 与真实模型消融**尚未评测**。除本文件"已验证"一节列出的条目外，任何"更快/更准"
> 的表述都不得对外使用（FR-051 / SC-001/013/014 provisional）。

## 1. 已执行的门禁

| 门禁 | 命令 | 结果 |
|---|---|---|
| Lint | `ruff check src tests` | 通过（0 error） |
| 016 单测/契约/集成 | `pytest tests/unit/test_superpod_*.py tests/unit/test_geo_*.py tests/contract/test_superpod_*.py tests/integration/test_superpod*.py -q` | 147 passed |
| 全量单测 | `pytest tests/unit -q` | 通过（含既有 V15 断言更新为 `>=15`） |
| 前端冒烟 | `python web/tools/smoke.py` | 24 页全部渲染，零控制台报错，双语无缺翻 |
| 契约 | 7 个 JSON Schema 正/负样例 + pydantic 双守门 | 通过 |
| 平台链路 | `tests/integration/test_superpod_api.py`（真子进程） | 通过 |
| 平台图像入口 | `tests/integration/test_superpod_image_platform.py`（上传→受理→真子进程→详情） | 6 passed |

## 2. 实测数字（fixture，不是产品性能承诺）

**池扩展**（`scripts/superpod_pool_bench.py`，60s 320×240 testsrc，5 个 L1 片段）：

| 感知线程 | 墙钟 | status |
|---|---|---|
| 1 | 0.418s | succeeded |
| 2 | 0.268s | succeeded |
| 4 | 0.232s | succeeded |
| 8 | 0.205s | succeeded |

结论只用于**默认池大小**：本机 2 线程即接近拐点，4/8 收益递减（解码主导）。fixture 太短，
不足以外推 1 小时视频；不得据此宣称加速比。

**串行基线**（`scripts/superpod_baseline.py --kind serial_012`）：status=succeeded，
墙钟 0.32s（6s 视频），`recall_at_k=null`（无标注）。

**粗扫**（`panoptes superpod run`，60s 视频，零模型调用）：`coverage.by_scope.video.fine_pct=100`，
成本 `0.0 exact`，`index_reuse=off（no_index_manifest）`。

## 2.1 真实卫星影像实测（2026-10-30）

**影像**（Maxar Open Data，CC-BY-NC-4.0；只落在本机 `var/satellite/`，不进仓库）：

| 场景 | 目录号 | 日期 | 像素/GSD | CRS | 实际裁剪 | tile |
|---|---|---|---|---|---|---|
| Adıyaman 城区（震前） | `10300500D8F90C00` | 2023-01-18 | 0.305 m 栅格 / 0.47 m 原生 | EPSG:32637 | 12000×9408（112.9MP） | 320（768px，20% 重叠） |
| Lahaina 火灾后港口 | `10300100EB15FF00` | 2023-08-12 | 0.305 m 栅格 / 0.52 m 原生 | EPSG:32604 | 3200×3600（11.5MP） | 30 |

测试机：macOS 27.0.1 arm64，14 CPU，48 GB；视觉模型 `deepseek-v4.1-flash`（真实网关）。

**A. 修复前的 tile 读取（同一幅 112.9MP）**：旧 `read_block` 每次打开并解码整图。

| 感知线程 | 320 tiles 墙钟 |
|---|---|
| 1 | 266.6s |
| 2 | 145.3s |
| 4 | 76.9s |
| 8 | 39.0s |

**B. 修复后**：`RasterReader` 共享一次 `load()`，首块 0.85s，之后 320 块共 **0.098s**
（≈3254 tiles/s）。慢的是推理，不再是 I/O。

**C. 产品级扫描**（`panoptes superpod run --image --detector yolox --no-vision`，320 tiles）：

| 感知线程 | 引擎 `actual.wall_s` | 合并后目标 | 说明 |
|---|---|---|---|
| 1 | 15.8s | 407 | `user` 115s：OpenCV 内部已多线程 |
| 2 | 14.7s | 407 | |
| 4 | 12.9s | 407 | |
| 8 | 11.6s | 407 | 仅 1.36×，吞吐受推理端多核饱和限制 |

407 个目标中 `car 152 / person 150 / bottle 15 / broccoli 12 / bus 10 / truck 9 / bird 8 / sheep 8`：
YOLOX 是 COCO 街景模型，俯视图上有明显误报（`bottle/broccoli/sheep`），**不是卫星检测器**。

**D. 纯视觉找船**（Lahaina 港口 16 个 tile，逐 tile 问“是否有船、几艘”）：

| 视觉并发 | 墙钟 | 首次命中 | 正面 tile | 输入/输出 token |
|---|---|---|---|---|
| 1 | 39.0s | 5.6s | 9/16 | 8672 / 2289 |
| 2 | 17.3s | 3.6s | 9/16 | 8672 / 2406 |
| 4 | 8.6s | 2.2s | 9/16 | 8672 / 2328 |
| 8 | 5.2s | 2.2s | 9/16 | 8672 / 2329 |

单 tile 视觉调用 2.5–6.9s，约 550 input tokens；同一 tile 两次计数会从 5 变 6，**计数不是精确值**。
在确认有船的水面 tile 上，模型稳定给出“约 6 艘”并指出位置，与人工查看一致。

**E. 产品级“检测器候选 → 视觉复核”**（Lahaina 港口 30 tiles，YOLOX 门控）：
11 次视觉调用、8.9s、23 个合并目标（`car 11 / pizza 3 / sports ball 2 / broccoli 2 …`）。
视觉在其中一个水面 tile 上看到约 6 艘船，但船**没有进入结构化目标列表**——YOLOX 没有把船
检成候选。修复后该配置标记 `status=partial` + `degradation=detector_unverified`，
不再用 `succeeded` 暗示“已搜完且无目标”。无检测器且**无视觉**时 30/30 tile 为 `unscanned`、
`partial`，这是正确行为；有视觉时按 tile 顺序抽样（受预算限制），不会零候选直接结束。

**E2. 真实无 CRS 影像**：同一港口裁片去掉 GeoTIFF 标签（JPEG）后运行，
`affine=null/crs=null`，`detections.json.geo_unavailable_reason=missing_affine_and_crs`，
所有 `geo=null`；23 个 YOLOX 目标仍带父图像素坐标。

**F. 能看到什么（真实模型原话摘录）**：
- 港口水面 tile：可见 5–6 个白色小目标，形态与船只/尾迹一致，分布于左中、中上、中下、右上、右下。
- 城区停车场 tile：中部偏右有成排车辆，估计约 120 辆；同一 tile 上 YOLOX 只检出少量车辆，召回明显不足。
- 城区 tile：建筑、道路、翻耕农田、施工/物料堆；模型能区分“建筑群/农田/道路/堆放区”。
- 火灾后焦土 tile：模型描述为“干旱矿区/施工场地”，**没有识别出烧毁区域**；不得据此宣称烧毁识别。

**结论**：真实 GeoTIFF 的读取、切片、并发、坐标回填与视觉调用已跑通；扫描吞吐与找船延迟有实测数字；
但**目标召回没有 GT**，YOLOX 不能作为卫星检测器，VLM 计数不稳定，火灾/损毁语义未验证。
这些数字是单机单次样本，不是性能承诺。

**G. 平台图像入口（2026-10-30，真实子进程）**：

- `POST /api/superpod/images` 上传 520×360 PNG：返回 `media_kind=image`、
  `media_meta.geo_reference=false`；该媒体**不出现**在默认 `/api/videos` 列表，
  只在 `?media_kind=image` 中可见。
- `POST /api/superpod/runs`（`media_kind=image`, `detector=yolox`, `vision=false`）：
  202 返回 `granularity=tile`、`estimated.tiles≥1`；任务子进程以
  `--image --detector yolox --no-vision` 执行并成功收尾。
- 产物：`summary.media_kind=image`、`status=partial`、`degradation=detector_unverified`、
  `versions.models.detector=yolox_s_coco`；`tiles.jsonl` 非空；
  `detections.json.geo_unavailable_reason=missing_affine_and_crs`。
- 拒绝对照：影像以 `mode=scan` 提交 → 422 `media_kind_mismatch`；`detector=none` 且
  `vision=false` → 422 `capability_gap`；`vision=true` 但无多模态档案 → 422 `capability_gap`
  并给 `vision=false` 替代路径；伪造 TIFF → 422 `image_unreadable`。
- 覆盖测试：`tests/integration/test_superpod_image_platform.py`（6 条）；
  无检测器 + 视觉时逐 tile 抽样的引擎用例见
  `test_superpod_satellite.py::test_satellite_without_detector_uses_vision_sweep`。

## 3. 已验证（fixture / 契约级）

- **L0 覆盖 100% 且不可跳过**：预算=1 时 `L0.scan` 仍 `done`，后续节点 `skipped(budget_exceeded)`
  （`test_superpod_l0.py`、`test_superpod_scan.py`）。
- **覆盖代数**：并集、最弱等级、逐机位不合并、fine 必须有真实帧、unscanned 不得计帧、
  否定必须有负发现（`test_superpod_coverage.py`、契约负样例）。
- **图校验**：唯一 L0 根、L1 ≤2fps/≤30 帧、L2 3–5s、L3 三字段、子范围不得越界、无环
  （`test_superpod_graph.py`、`test_superpod_windows.py`）。
- **计划与估算**：`plan_hash` 稳定、scan 模式 calls=0、帧级缺依据返回 `capability_gap` + 替代路径
  （`test_superpod_budget.py`、`test_superpod_windows.py`）；EWMA 延迟画像已落盘
  （`latency_profile.json`，预估/实测差异写 `costs.json.estimate_delta`）。
- **调度**：准入降档固定顺序（L3 → L2 → fps）、预算不超支、deadline 停止派发、取消不派发新节点、
  hedge 只在 p95 + 空闲 ≥50% 时克隆一次（`test_superpod_scheduler.py`、`test_superpod_hedge.py`、
  `test_superpod_straggler.py`）。
- **合并**：去重按 worker 版本 + 输入摘要、冲突双方保留且未消解最高 `suspected`、
  `confirmed` 需 fine 覆盖 +（测量或 ≥2 独立证据）+ 原话、缓存命中不算独立证据
  （`test_superpod_merge.py`）。
- **卫星**：512–1024px + 20% 重叠、覆盖全图、父图坐标、tile 片段并集融合、剩余重复率 0、
  无 CRS 时 `geo=null`、>上限显式拒绝（`test_geo_tiling.py`、`test_geo_merge.py`、
  `test_superpod_satellite.py`、`test_superpod_satellite_memory.py`）。
- **平台**：`POST/GET /api/superpod/runs`、`/tasks`、`/coverage`、`/capabilities`、
  `/baseline`（缺基线 404 + 具体缺口）、`cancel`；跨租户/不存在同形 404；
  引擎子进程写产物、平台收尾回填索引（`test_superpod_api.py`、`test_superpod_security.py`）。
- **对话入口**：`mode=superpod` 直接建任务 + 写 RunRecord（`superpod.scan.v1` Recipe 步骤）+ 运行索引，
  再入队；关闭开关时 409 `superpod_disabled`。
- **可复现**：确定性 worker 证据集在重放与重跑间一致（`test_superpod_replay*.py`）。
- **双语**：新增运行状态/错误/降级/覆盖/成本/能力边界文案全部 zh/en；`i18n.audit_coverage`
  与前端 smoke 缺翻 0。

## 4. 未验证（必须如实保留）

1. **真实网关**：tile 级提示词已用真实网关跑过（§2.1 D/F）；**视频窗口/帧级提示词**的解析率、
   限流与成本仍未测。真实调用会花钱，默认脚本不发调用。
2. **真实长视频**：测试用 12s/30s/60s/90s fixture；**1 小时 25fps** 的 p95、内存、技时未测，
   SC-001/SC-013 仍是 provisional。
3. **真实召回/时序误差**：`eval/sp_v1.yaml` 只有结构与 6+4 条登记，没有标注；`recall_at_k`
   与 `time_error_s` 全部为 `null`。真实卫星图也没有目标级 GT；YOLOX 的 407 个目标不能当召回。
4. **gt_v2 回归**：本轮未跑；任何 worker/提示词/模型/参数变更在合并前必须补对比表（FR-062）。
5. **消融**：`scripts/superpod_ablate.py` 已提供四组对照，但未在真实模型下跑；因此
   **不能**声明"并行/协调器/批处理带来质量提升"。
6. **性能承诺**：SC-005（≤70% 利用率）、SC-014（tile p95）仍无正式 p95 样本；§2.1 是单机单次
   真实影像数字，不能外推为 SLA。
7. **卫星真实影像**：已测两幅真实 GeoTIFF（Maxar，含仿射/CRS，112.9MP/11.5MP）与同一裁片的
   真实无 CRS JPEG；**未测**：8K 全流程、多波段/压缩 COG 变体、DOTA 类卫星检测器、目标级 GT。
8. **平台图像入口的真实浏览器/S3**：API、任务子进程与平台索引已用 `TestClient` 跑通；
   未在真实浏览器完成"上传 → 提交 → 详情"点击回归，S3 对象存储后端未单独测（本地存储已测）。
9. **帧级 fan-out**：只在合成视频上跑通"带 ROI/子问题/触发器"的路径；真实子问题命中率与成本未测。
10. **多机/多协调器**：v1 明确不做；`hedge` 的多副本去重只在单进程内验证。
11. **视觉计数稳定性**：同一 tile 两次询问会从 5 艘变 6 艘；只能作为疑似/约数，不能当精确计数。

## 5. 与设计的已知偏差

| 偏差 | 原因 | 影响 |
|---|---|---|
| 价格未知不进 `degradations` | 与"`succeeded` 不得带降级"冲突，会让任何未配价目表的运行永远 partial | 由 `cost_status=unavailable` + `unavailable_count` 一等公民声明；data-model §6 已同步 |
| 卫星默认 `union` 融合，不是 NMS | tile 边界把同一目标切成两半，NMS 会丢掉一半导致坐标误差随 tile 放大 | `geo/merge.py` 同时保留 `nms`/`wbf`；契约与测试覆盖三种 |
| T040 的 10 分钟用 90s 片段替代 | 默认 CI 时间预算 | 10 分钟与 1 小时列入本节"未验证"，不得写成已测 |
| 平台卫星图像上传未开放 | 既有 `/api/videos` 只验证视频 | 已由 V17 + `POST /api/superpod/images` 解决；图像不进视频列表，API/子进程有 E2E |
| 图像媒体复用 `videos` 表 | 平台任务/产物/权限都按 `video_id` 关联；新增独立媒体表会扩大改动面 | 用 `media_kind` 区分，所有视频选择器默认 `media_kind=video`；图像只在并行分析页与 `?media_kind=image` 出现 |
| 无检测器时视觉逐 tile 抽样 | 原实现只对“检测器候选”调视觉；没有检测器时零候选会让 `vision=true` 变成不扫描 | 仅当 `detector is None` 时按 tile 顺序抽样（受 `max_calls` 限制）；有检测器仍只复核候选，不绕过成本门控 |
| 对话入口默认 `scan` 粒度 | 聊天没有 ROI 输入，帧级需要显式 `frame_justification` | 显式 `granularity=frame` 缺依据时返回 `capability_gap`，可降级执行 |
| 卫星 tile 读取改为一图一加载 | Pillow 的 TIFF 解码器不支持按 tile 随机读；逐块 `Image.open().crop()` 会重复解码全图 | `RasterReader` 常驻全图内存（200MP 上限内），换取 320 tiles 读取从 267s 降到 0.1s；大图内存占用见 §2.1 |
| 检测器域不匹配记 `detector_unverified` 并降为 `partial` | YOLOX 是 COCO 街景兜底，俯视图误报/漏检严重；`succeeded` 会被误读成“已搜完且无目标” | 结果带双语降级原因与 `versions.models.detector`；`0 命中`不再被当成无目标 |
| 卫星候选视觉提示词新增 `tile_zh/tile_en` | 原 `window_zh` 是视频时间窗语义，对静态切片会问“时间点” | 场景包新增 tile 模板；仍在 `scenario/packs/`，不进引擎 |

## 6. 发布闸门判定（FR-051 / FR-062 / T114）

| 条件 | 状态 |
|---|---|
| SP0 基线已登记 | ✅（本文件 §2，fixture 数字） |
| `gt_v2` 未回归 | ⛔ 未跑 |
| provisional SC（001/013/014）已由真实基线回填 | ⛔ 未回填 |
| 同预算基线与消融已跑（真实模型） | ⛔ 未跑 |
| 真实长视频 | ⛔ 未跑 |
| 真实卫星影像吞吐/延迟 | ✅ 部分（§2.1，两幅 Maxar 影像；单机单次） |
| 平台图像入口（上传→受理→子进程→详情） | ✅（§2.1 G，TestClient；真实浏览器/S3 未测） |
| 真实卫星目标召回 GT | ⛔ 未标注；YOLOX 不是卫星检测器 |

**判定**：**未验证**。016 可以作为内部能力在 `PANOPTES_SUPERPOD=1` 下试用；
**不得**对外宣称"已实现 agentic 视频分析""比串行更快/更准"或给出任何准确率/加速比数字。
