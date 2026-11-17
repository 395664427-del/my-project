"""043 T105/T106 scoped pixel and raw artifact readers."""
from __future__ import annotations

from panoptes.agent.roles.artifact_review import ArtifactReviewReader
from panoptes.agent.roles.pixel_review import PixelReviewReader

SHA = "02" * 32


def _frame(index: int, *, eligible: bool = True) -> dict:
    ticks = 90_000 + index * 3_000
    return {
        "source_id": "video_review",
        "stream_index": 0,
        "timebase_id": "tb_review",
        "timebase_version": "pts-v1",
        "presentation_index": index,
        "decode_index": index,
        "pts_ticks": ticks,
        "codec_time_base": {"numerator": 1, "denominator": 90_000},
        "source_start_pts_ticks": 90_000,
        "pts_time_s": ticks / 90_000,
        "normalized_t_s": index / 30,
        "frame_artifact_ref": {"artifact_id": f"frame_{index}", "kind": "source_frame", "sha256": SHA},
        "decode_status": "decoded",
        "seek_measurement_id": None,
        "clock_source": "decoded_pts",
        "calibration_ref": None,
        "estimated": False,
        "estimation_reason": None,
        "boundary_eligible": eligible,
    }


class Resolver:
    def __init__(self, *, wrong_owner: bool = False, eligible: bool = True):
        self.wrong_owner = wrong_owner
        self.eligible = eligible

    def read_evidence(self, *, tenant_id: str, user_id: str, evidence_id: str):
        kind = "measurement" if evidence_id.startswith("mea_") else "frame"
        content = {"source_frames": [_frame(int(evidence_id.rsplit("_", 1)[-1]) if evidence_id[-1].isdigit() else 0, eligible=self.eligible)]}
        if kind == "measurement":
            content["measurement"] = {"value": 1.0, "unit": "px"}
            content["model_quotes"] = [{"text": "synthetic quote", "lang": "en"}]
        return {
            "evidence_id": evidence_id,
            "tenant_id": "other" if self.wrong_owner else tenant_id,
            "user_id": user_id,
            "artifact_ref": {"artifact_id": f"artifact_{evidence_id}", "kind": kind, "sha256": SHA},
            "artifact_sha256": SHA,
            "media_content_sha256": SHA,
            "source_id": "video_review",
            "timestamps": [0.0],
            "content": content,
        }


def test_pixel_reader_returns_real_before_process_after_reads() -> None:
    reader = PixelReviewReader(Resolver())
    neighborhoods = reader.read_before_process_after(
        {"before": ["obs_0"], "process": ["obs_1"], "after": ["obs_2"]},
        tenant_id="tenant_a",
        user_id="user_a",
    )
    assert PixelReviewReader.neighborhoods_complete(neighborhoods)
    assert [read.evidence_id for read in neighborhoods["process"]] == ["obs_1"]
    assert "source_frames" in neighborhoods["before"][0].content
    assert "history" not in neighborhoods["after"][0].content


def test_pixel_reader_rejects_unverified_or_cross_owner_reads() -> None:
    ineligible = PixelReviewReader(Resolver(eligible=False)).read_before_process_after(
        {"before": ["obs_0"], "process": ["obs_1"], "after": ["obs_2"]},
        tenant_id="tenant_a", user_id="user_a",
    )
    assert not PixelReviewReader.neighborhoods_complete(ineligible)
    other = PixelReviewReader(Resolver(wrong_owner=True)).read_before_process_after(
        {"before": ["obs_0"], "process": ["obs_1"], "after": ["obs_2"]},
        tenant_id="tenant_a", user_id="user_a",
    )
    assert other == {"before": [], "process": [], "after": []}


def test_artifact_reader_filters_actual_raw_artifacts() -> None:
    reader = ArtifactReviewReader(Resolver())
    measurements = reader.read_measurements(["mea_1"], tenant_id="tenant_a", user_id="user_a")
    assert len(measurements) == 1
    assert measurements[0].content["measurement"]["value"] == 1.0
    quotes = reader.read_model_quotes(["mea_1"], tenant_id="tenant_a", user_id="user_a")
    assert quotes[0].content["model_quotes"][0]["lang"] == "en"
    assert reader.read_tracks(["mea_1"], tenant_id="tenant_a", user_id="user_a") == []


def test_artifact_reader_rejects_cross_owner() -> None:
    reader = ArtifactReviewReader(Resolver(wrong_owner=True))
    assert reader.read_artifacts(["mea_1"], tenant_id="tenant_a", user_id="user_a") == []
