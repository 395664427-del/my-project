"""把一次运行的产物归一成评测预测。"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path


@dataclass
class Prediction:
    event_id: str
    type: str
    state: str
    t_start: float
    t_end: float
    t_contact_est: float | None
    confidence: float
    validity: str = "unknown"
    invalid_reason: str | None = None
    track_ids: list[int] = field(default_factory=list)
    scene_type: str = "unknown"
    camera_mode: str = "unknown"
    id_switch_suspects: int = 0

    @property
    def t_center(self) -> float:
        return (self.t_start + self.t_end) / 2.0

    @property
    def confirmed(self) -> bool:
        return self.state == "confirmed"

    @property
    def invalid(self) -> bool:
        return self.validity == "invalid"

    @property
    def is_collision(self) -> bool:
        return self.type in ("collision", "scratch") and not self.invalid


def load_predictions(run_dir: str | Path) -> list[Prediction]:
    run_dir = Path(run_dir)
    payload = json.loads((run_dir / "events.json").read_text(encoding="utf-8"))
    perception = {}
    p_path = run_dir / "perception.json"
    if p_path.exists():
        perception = json.loads(p_path.read_text(encoding="utf-8"))
    scene = perception.get("scene") or {}
    id_switches = sum(
        int((t.get("quality") or {}).get("id_switch_suspects") or 0)
        for t in perception.get("tracks") or []
    )
    out: list[Prediction] = []
    for ev in payload.get("events") or []:
        m = (ev.get("evidence") or {}).get("measurement") or {}
        p = ev.get("perception") or {}
        out.append(
            Prediction(
                event_id=str(ev.get("event_id") or ""),
                type=str(ev.get("type") or ""),
                state=str(ev.get("state") or ""),
                t_start=float(ev.get("t_start") or 0.0),
                t_end=float(ev.get("t_end") or 0.0),
                t_contact_est=ev.get("t_contact_est"),
                confidence=float(ev.get("confidence") or 0.0),
                validity=str(m.get("validity") or p.get("measurement_validity") or "unknown"),
                invalid_reason=m.get("invalid_reason") or p.get("invalid_reason"),
                track_ids=list(m.get("track_ids") or p.get("track_ids") or []),
                scene_type=str(p.get("scene_type") or scene.get("scene_type") or "unknown"),
                camera_mode=str(p.get("camera_mode") or scene.get("camera_mode") or "unknown"),
                id_switch_suspects=id_switches,
            )
        )
    return out
