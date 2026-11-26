from panoptes.agent.reasoning.citations import citation_for_observation


def test_citation_uses_authorized_relative_media_urls_not_local_path() -> None:
    citation = citation_for_observation(
        citation_id="cit_1", observation_id="obs_1", video_id="vid 1",
        start_s=12.5, end_s=13.0, frame_path="/private/var/frame.jpg",
    )
    assert citation["stream_url"] == "/api/videos/vid%201/stream#t=12.5"
    assert citation["frame_url"] == "/api/videos/vid%201/frames/12.5"
    assert "/private" not in str(citation)
