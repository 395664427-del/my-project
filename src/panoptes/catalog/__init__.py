"""BUILD 目录（033 · P1 · T023–T025）——**框架层，不执行真实 stage**。

分工：

- `quality.py`：四个质量门（时基漂移 <1 帧、镜头覆盖 100%、轨迹连续率、OCR 置信
  中位数）+ `gate()` 汇总；无内部依赖，时间戳工具也放这里避免子模块互相 import；
- `stages.py`：阶段幂等键 `stage_key`、`StageStatus/StageRecord`、`should_run`
  （ready+同键跳过 / failed 可重试 / stale 重跑）、`run_stage`（纯内存，失败必落
  failed 且保留 error）；
- `store.py`：`CatalogStore` 负责 `var/catalog/<video_id>/catalog.json` 的原子读写、
  `catalog_version`、逐 stage 状态、质量报告与阶段级覆盖。

**边界（别夸大）**：这里没有 ffmpeg、没有检测/跟踪/OCR/ASR、没有模型调用；真正的
stage 实现在 T026–T031 接线。本包只保证"能不能跳过、失败怎么记、坏文件怎么办"。
"""

from .quality import (
    CHECK_NAMES,
    OCR_CONFIDENCE,
    SHOT_COVERAGE,
    TIMEBASE_DRIFT,
    TRACK_CONTINUITY,
    QualityCheck,
    QualityReport,
    check_ocr_confidence,
    check_shot_coverage,
    check_timebase_drift,
    check_track_continuity,
    gate,
    utc_now,
)
from .stages import (
    STAGE_KEY_DOMAIN,
    STAGE_KEY_LEN,
    Clock,
    GateFn,
    StageRecord,
    StageRun,
    StageStatus,
    coerce_status,
    run_stage,
    should_run,
    stage_key,
)
from .store import (
    CATALOG_FILENAME,
    DOC_SCHEMA,
    CatalogCorruptError,
    CatalogDoc,
    CatalogError,
    CatalogStore,
)

__all__ = [
    "CATALOG_FILENAME",
    "CHECK_NAMES",
    "Clock",
    "DOC_SCHEMA",
    "GateFn",
    "OCR_CONFIDENCE",
    "SHOT_COVERAGE",
    "STAGE_KEY_DOMAIN",
    "STAGE_KEY_LEN",
    "TIMEBASE_DRIFT",
    "TRACK_CONTINUITY",
    "CatalogCorruptError",
    "CatalogDoc",
    "CatalogError",
    "CatalogStore",
    "QualityCheck",
    "QualityReport",
    "StageRecord",
    "StageRun",
    "StageStatus",
    "check_ocr_confidence",
    "check_shot_coverage",
    "check_timebase_drift",
    "check_track_continuity",
    "coerce_status",
    "gate",
    "run_stage",
    "should_run",
    "stage_key",
    "utc_now",
]
