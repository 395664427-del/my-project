"""Scenario-pack-specific scene reroute declarations, not platform branches."""
from __future__ import annotations


def monitoring_reroute(pack_id: str, domain: str, width: int, height: int) -> dict | None:
    """Return the declared rail/indoor monitoring alternative, or no reroute."""
    if pack_id != "traffic" or domain not in {"rail_transit", "indoor_public"}:
        return None
    width = max(1, int(width or 1280))
    height = max(1, int(height or 720))
    rail_zone = [{
        "name": "track_band_default",
        "polygon": [[0, int(height * 0.42)], [width, int(height * 0.42)],
                    [width, int(height * 0.74)], [0, int(height * 0.74)]],
    }]
    indoor = domain == "indoor_public"
    return {
        "mode": "monitoring",
        "pack": "zone_intrusion" if indoor else "rail_intrusion",
        "zones": ([{"name": "full_frame_default",
                    "polygon": [[0, 0], [width, 0], [width, height], [0, height]]}]
                  if indoor else rail_zone),
    }


__all__ = ["monitoring_reroute"]
