# Quickstart: 014 区域闯入监测端到端验证

> 实现完成后按本指南验收。前置条件与 013 相同：小模型权重在本机（缺则 `scripts/fetch_smallmodel.sh`）、平台可启动、网关凭证已配置（裁决需要；不可用时走降级路径验证）。

## 0. 质量门（每次改动后）

```bash
ruff check src tests
pytest tests/unit -q
pytest tests/integration tests/contract -q
python web/tools/smoke.py
```

## 1. 纯函数与包（Delivery P0 验收）

```bash
pytest tests/unit/perception/test_zone.py tests/unit/scenario/test_zone_intrusion_pack.py -q
```

预期：多边形包含/迟滞/合并/风险分级纯函数全绿；包加载后能力声明含 `monitoring` 档位与固定机位前提。

## 2. CLI 单视频端到端（US1）

用原型同款铁路视频（或任一固定机位人员视频）：

```bash
cat > /tmp/zones.json <<'EOF'
[{"name": "track_corridor", "polygon": [[300,720],[640,720],[500,420],[380,420]]}]
EOF
panoptes zone --video <rail.mp4> --zones-json /tmp/zones.json --lang zh --out /tmp/zone_run
```

预期：`/tmp/zone_run/` 生成 `report.zh.md`、`report.en.md`、`run_log.json`、`ledger.json`、`video_annotated.mp4`、`frames/`；报告含巡检结论、事件时间线表、逐事件截图、口径与局限；重跑一次 diff `ledger.json` 的事件字段应逐项一致（SC-002）。

诚实失败抽查：改 `--pack` 指向缺权重的环境 → 退出码 3 且错误说明"权重不存在"，不产出空报告。

## 3. 平台任务（US1 + 区域预设）

```bash
pytest tests/integration/test_zone_api.py -q
```

预期覆盖：上传视频 → `POST /api/videos/{id}/zones` 建预设 → 带 `mode=monitoring` + zones 发任务 → 轮询到 `succeeded` → payload `has.report/has.annotated` 为真 → 报告图片走 `/api/media/` 授权通道可加载（限流豁免复用 013）→ 越权读预设/任务 401/404 同形。

## 4. HUD 视频（US2）

打开任务详情页：播放器默认标注视频，区域多边形可见；拖到人员入区段出现红框 + 编号；有已确认列车区间时出现"列车在场"横幅；切换原始视频对照。HUD 事件计数与时间线抽查 10 个时刻一致（SC-004）。

## 5. 聊天入口（US3，宪法 IX）

聊天页第四模式"区域监测"（或直接发送"看下有没有人闯入铁路区域"）：回 ack 确认话术 → 确认后任务创建 → 完成回话回链报告与标注视频；无区域时 ack 明示默认区域或引导补画，不静默。

## 6. 列车裁决三态（US4）

用原型三段视频回归（v1 有列车 / v2 v3 手持晃动无列车）：

```bash
panoptes zone --video v1.mp4 --zones-json /tmp/zones.json --adjudicate --out /tmp/zone_v1
```

预期：v1 区间 `confirmed` 且附模型原话；v2/v3 区间 `rejected` 且事件不挂列车状态；断网（或临时失效凭证）重跑 → 区间 `unreviewed`、事件标"疑似"、报告明示未复核，任务不失败（SC-006/SC-008 初值集）。

## 7. 评测门（US5）

标注首段 GT（`gt/zone_intrusion_gt_v1.json`，格式见 data-model）后：

```bash
panoptes eval zone-intrusion --run-dir /tmp/zone_run --gt specs/014-zone-intrusion/gt/zone_intrusion_gt_v1.json
```

预期：输出事件级召回/精确率（±1s）、分区域误报数、裁决正确率；随后任一阈值变更必须附新旧对比表（宪法 VI 门）。
