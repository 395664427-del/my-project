"""US4 卫星：4K 目标搜索、跨 tile 去重、坐标误差、无 CRS 声明。"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from panoptes.agent.superpod.plan import PlanBudget
from panoptes.agent.superpod.run import RunOptions, run_superpod

pytestmark = pytest.mark.integration


def _image(path: Path, *, crs: str | None = None) -> str:
    img = np.zeros((900, 1400, 3), dtype=np.uint8)
    img[:, :] = (20, 20, 20)
    img[200:300, 700:900] = (250, 250, 250)
    Image.fromarray(img).save(path)
    return str(path)


def _detector(blocks, times):
    out = []
    for block in blocks:
        gray = block.mean(axis=2)
        ys, xs = np.where(gray > 240)
        if len(xs):
            out.append({"class": "object", "score": 0.9,
                        "bbox": [float(xs.min()), float(ys.min()),
                                 float(xs.max()), float(ys.max())]})
    return out


def test_satellite_merges_tile_fragments(tmp_path):
    summary = run_superpod(RunOptions(
        media_path=_image(tmp_path / "scene.png"), out_dir=tmp_path / "run",
        run_id="spr_sat0001", tenant_id="t", user_id="u", media_id="scene",
        media_kind="image", mode="satellite", question="有哪些目标？",
        lang="zh", pack_id="generic", detector=_detector,
        budget=PlanBudget(max_calls=10, deadline_s=60)))
    assert summary["status"] == "succeeded"
    merged = json.loads((tmp_path / "run" / "superpod" / "detections.json").read_text())
    assert merged["raw"] > merged["merged"] >= 1
    assert merged["duplicate_rate"] <= 0.05
    box = merged["detections"][0]["bbox"]
    assert abs(box[0] - 700) <= 1 and abs(box[1] - 200) <= 1
    assert abs(box[2] - 899) <= 1 and abs(box[3] - 299) <= 1
    assert merged["geo_unavailable_reason"] == "missing_affine_and_crs"
    assert merged["detections"][0]["geo"] is None
    coverage = summary["coverage_summary"]["by_scope"]["tile"]
    assert coverage["fine_pct"] == 100.0


def test_satellite_without_detector_is_partial_not_empty_claim(tmp_path):
    summary = run_superpod(RunOptions(
        media_path=_image(tmp_path / "scene.png"), out_dir=tmp_path / "run2",
        run_id="spr_sat0002", tenant_id="t", user_id="u", media_id="scene",
        media_kind="image", mode="satellite", question="有哪些目标？",
        lang="zh", pack_id="generic", budget=PlanBudget(max_calls=10, deadline_s=60)))
    assert summary["status"] == "partial"
    merged = json.loads((tmp_path / "run2" / "superpod" / "detections.json").read_text())
    assert merged["merged"] == 0
    results = [json.loads(line) for line in
               (tmp_path / "run2" / "superpod" / "results.jsonl").read_text().splitlines()]
    assert results and all(row["status"] == "unavailable" for row in results)
    assert all(row["notes_zh"] for row in results)


def test_satellite_entity_class_and_detector_domain_caveat(tmp_path):
    calls = {"n": 0}

    def detector(blocks, _ids):
        calls["n"] += 1
        if calls["n"] > 1:
            return []
        return [{"class": "vehicle", "score": 0.9,
                 "bbox": [10.0, 10.0, 40.0, 30.0]}]

    summary = run_superpod(RunOptions(
        media_path=_image(tmp_path / "scene.png"), out_dir=tmp_path / "run3",
        run_id="spr_sat0003", tenant_id="t", user_id="u", media_id="scene",
        media_kind="image", mode="satellite", question="有哪些车辆？",
        lang="zh", pack_id="generic", detector=detector,
        detector_meta={"model_id": "yolox_s_coco", "domain_match": False},
        budget=PlanBudget(max_calls=10, deadline_s=60)))
    # 检测器域不匹配：不能标 succeeded，也不能把 0 命中当成“没有目标”。
    assert summary["status"] == "partial"
    assert [d["code"] for d in summary["degradations"]] == ["detector_unverified"]
    assert summary["versions"]["models"]["detector"] == "yolox_s_coco"
    merged = json.loads((tmp_path / "run3" / "superpod" / "detections.json").read_text())
    assert merged["detections"][0]["class"] == "vehicle"


def test_satellite_without_detector_uses_vision_sweep(tmp_path):
    """没有批量检测器时，视觉模型是唯一扫描器：不能因“零候选”而一个 tile 都不看。"""
    calls = {"n": 0}

    def vision(*, prompt, frames_b64, max_tokens=600):
        calls["n"] += 1
        return {"text": "画面里有一艘船。", "input_tokens": 10, "output_tokens": 5,
                "model": "stub", "version": "stub@1", "amount": None, "latency_ms": 1}

    summary = run_superpod(RunOptions(
        media_path=_image(tmp_path / "scene.png"), out_dir=tmp_path / "run4",
        run_id="spr_sat0004", tenant_id="t", user_id="u", media_id="scene",
        media_kind="image", mode="satellite", question="有没有船？",
        lang="zh", pack_id="generic", vision=vision,
        budget=PlanBudget(max_calls=10, deadline_s=60)))
    assert calls["n"] > 0, "无检测器时必须走视觉抽样，而不是零候选直接结束"
    results = [json.loads(line) for line in
               (tmp_path / "run4" / "superpod" / "results.jsonl").read_text().splitlines()]
    assert any(row["worker_id"] == "vision.tile_observe" for row in results)
    # 确定性检测器未配置：整体只能是 partial，且降级原因可见。
    assert summary["status"] == "partial"
    assert "unavailable" in [d["code"] for d in summary["degradations"]]

