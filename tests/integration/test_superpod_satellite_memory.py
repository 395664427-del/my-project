"""大图内存与拒绝：8K 可跑；>200MP 或超限显式拒绝并说明。"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from panoptes.agent.superpod.plan import PlanBudget
from panoptes.agent.superpod.run import RunOptions, run_superpod
from panoptes.geo.raster import RasterError, read_raster

pytestmark = pytest.mark.integration


def _image(path: Path, width: int, height: int) -> str:
    Image.fromarray(np.full((height, width, 3), 32, dtype=np.uint8)).save(path)
    return str(path)


def test_oversized_raster_is_rejected_with_reason(tmp_path):
    path = _image(tmp_path / "big.png", 2000, 1200)
    with pytest.raises(RasterError) as exc:
        read_raster(path, max_mp=1.0)
    assert exc.value.code == "media_too_large"
    assert exc.value.detail_zh and exc.value.detail_en


def test_run_refuses_oversized_raster_and_still_writes_summary(tmp_path):
    path = _image(tmp_path / "big.png", 2000, 1200)
    summary = run_superpod(RunOptions(
        media_path=path, out_dir=tmp_path / "run", run_id="spr_big0001",
        tenant_id="t", user_id="u", media_id="big", media_kind="image",
        mode="satellite", question="目标", lang="zh", pack_id="generic",
        budget=PlanBudget(max_calls=4, deadline_s=60), max_mp=1.0))
    assert summary["status"] == "failed"
    assert summary["error"]["code"] == "media_too_large"
    assert (tmp_path / "run" / "superpod" / "summary.json").is_file()


def test_eight_k_metadata_reads_without_oom(tmp_path):
    path = _image(tmp_path / "8k.png", 7680, 4320)
    info = read_raster(path)
    assert info.width == 7680 and info.height == 4320
    assert info.megapixels < 200
