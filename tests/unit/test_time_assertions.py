import pytest

from panoptes.agent.reasoning.assertions import TimeAssertion


def test_bracketed_time_requires_interval_and_evidence() -> None:
    assertion = TimeAssertion.bracketed(
        video_id="v1", start_s=10.0, end_s=11.0, evidence_ids=["obs_1"],
    )
    assert assertion.value_s is None
    assert assertion.error_s == 0.5
    with pytest.raises(ValueError):
        TimeAssertion.bracketed(video_id="v1", start_s=10.0, end_s=10.0,
                                evidence_ids=["obs_1"])


def test_observed_frame_has_explicit_error() -> None:
    assertion = TimeAssertion.observed(video_id="v1", value_s=4.2,
                                       evidence_ids=["obs_1"], frame_interval_s=0.5)
    assert assertion.granularity == "frame"
    assert assertion.error_s == 0.25
    assert assertion.as_dict()["binding_method"] == "observed_frame"
