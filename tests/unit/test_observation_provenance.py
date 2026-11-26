from panoptes.agent.reasoning.observe import observe_windows
from panoptes.agent.reasoning.ports import FramePayload, VisionResult


class Vision:
    def extract(self, **kwargs):
        return [FramePayload(t_s=1.0, path="a.jpg"), FramePayload(t_s=2.0, path="b.jpg")]

    def observe(self, **kwargs):
        return VisionResult(ok=True, text="two visible cars", input_tokens=8, output_tokens=3)


def test_one_call_has_one_corroboration_group_and_real_frames() -> None:
    batch = observe_windows(
        Vision(), tenant_id="t", user_id="u", video_id="v",
        windows=[{"start_s": 0.0, "end_s": 4.0}], question="cars", run_id="run_1",
    )
    assert len(batch.observations) == 1
    observation = batch.observations[0]
    assert observation.time.start_s == 1.0
    assert observation.time.end_s == 2.0
    assert len(batch.frame_refs) == 2
    assert len({item.corroboration_group for item in batch.provenance}) == 1
    assert batch.provenance[0].observation_kind == "clip_observation"
    assert batch.provenance[0].model_call_id == batch.model_calls[0].model_call_id
    assert [ref.time_s for ref in batch.frame_refs] == [1.0, 2.0]
