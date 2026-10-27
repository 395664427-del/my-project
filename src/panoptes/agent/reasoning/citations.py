"""Safe, authorized media locators; local filesystem paths never leave the server."""
from __future__ import annotations

from urllib.parse import quote


def citation_for_observation(*, citation_id: str, observation_id: str, video_id: str,
                             start_s: float, end_s: float | None = None,
                             frame_path: str = "") -> dict:
    del frame_path  # retained in the private Observation, deliberately not serialized here
    encoded = quote(str(video_id), safe="")
    timestamp = max(0.0, float(start_s))
    return {
        "citation_id": citation_id, "observation_id": observation_id, "video_id": video_id,
        "time_s": timestamp, "time_end_s": end_s,
        "stream_url": f"/api/videos/{encoded}/stream#t={timestamp:g}",
        "frame_url": f"/api/videos/{encoded}/frames/{timestamp:g}", "accessible": True,
    }
