#!/usr/bin/env python3
"""gt_v2 迁移对比（011 T075）。

比较两件事，**不调用模型**：

1. 旧 `scenario.packs.traffic` 的事件类型是否都被新 `PackManifest` 覆盖（id/双语名/严重度）；
2. 既有运行产物中的 Event v3 经 v4 适配器往返后，核心字段是否保持（id/type/时间/状态/双语名/
   证据帧数/测量是否存在）。

它证明的是“迁移不破坏现有产物与包边界”，不是“模型召回没有下降”。
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path


REPO = Path(__file__).resolve().parents[1]


def _load_packages(root: Path) -> list[Path]:
    return sorted(root.rglob("player_package.json"))


def _display_path(path: Path) -> str:
    """Report a stable path even when the caller passes a root outside the repo.

    ``Path.relative_to`` raises on an unrelated root, and silently swallowing that
    used to turn an actual roundtrip failure into a crash.  Keep repository paths
    relative for readable diffs, but fall back to the absolute path otherwise.
    """

    try:
        return str(path.resolve().relative_to(REPO))
    except (OSError, ValueError):
        return str(path.resolve())


def compare(packages_root: Path, out_path: Path) -> dict:
    from panoptes.models.event import Event
    from panoptes.models.event_v4 import to_v3, to_v4
    from panoptes.packs import loader as pack_loader
    from panoptes.scenario import loader as scenario_loader

    old = scenario_loader.load("traffic")
    new = pack_loader.load("traffic")
    old_types = {spec.id: {"zh": spec.name_zh, "en": spec.name_en, "severity": spec.severity}
                 for spec in old.event_types}
    new_types = {event.id: {"zh": event.display_name.zh, "en": event.display_name.en,
                            "severity": event.severity}
                 for event in new.ontology.events}
    missing = sorted(set(old_types) - set(new_types))
    type_mismatch = []
    for type_id, old_spec in old_types.items():
        spec = new_types.get(type_id)
        if spec and (spec["zh"] != old_spec["zh"] or spec["en"] != old_spec["en"]
                     or spec["severity"] != old_spec["severity"]):
            type_mismatch.append({"type": type_id, "old": old_spec, "new": spec})

    packages = _load_packages(packages_root)
    rows = []
    for path in packages:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for raw in payload.get("events") or []:
            try:
                original = Event.model_validate(raw)
                v4 = to_v4(original, tenant_id="t1", user_id="u1")
                back = to_v3(v4)
            except Exception as exc:  # noqa: BLE001 - 旧产物可能不完整
                rows.append({"path": _display_path(path), "event_id": raw.get("event_id"),
                             "ok": False, "reason": type(exc).__name__})
                continue
            checks = {
                "event_id": back.event_id == original.event_id,
                "type": back.type == original.type,
                "time": abs(back.t_start - original.t_start) < 1e-6
                        and abs(back.t_end - original.t_end) < 1e-6,
                "state": str(back.state.value) == str(original.state.value),
                "name_zh": back.name_zh == original.name_zh,
                "name_en": back.name_en == original.name_en,
                "frames": len(back.evidence.frames) == len(original.evidence.frames),
                "measurement": (back.evidence.measurement is None)
                               == (original.evidence.measurement is None),
            }
            rows.append({"path": _display_path(path),
                         "event_id": original.event_id,
                         "ok": all(checks.values()),
                         "checks": checks})
    failed = [row for row in rows if not row.get("ok")]
    result = {
        "gt_version": "gt_v2",
        "pack": {"old": f"traffic@{old.version}", "new": f"traffic@{new.version}",
                 "old_event_types": len(old_types), "new_event_types": len(new_types),
                 "missing_in_new": missing, "type_mismatch": type_mismatch,
                 "ok": not missing and not type_mismatch},
        "artifacts": {
            "packages": len(packages),
            "events": len(rows),
            "roundtrip_ok": len(rows) - len(failed),
            "roundtrip_failed": len(failed),
            "failures": failed[:20],
        },
        "note": {
            "zh": "只比较包覆盖与 Event v3→v4→v3 往返；不评价模型召回/误报。",
            "en": "Compares pack coverage and Event v3→v4→v3 roundtrip only; not model recall/false positives.",
        },
    }
    # An empty root is not evidence: with no package there is nothing to compare,
    # so `ok=true` would hide a missing run directory (T157).  A package that really
    # contains zero events is separately disclosed as `event_vacuous`; the caller
    # must require a non-empty aggregate rather than silently treating it as proof.
    result["artifacts"]["non_vacuous"] = bool(packages)
    result["artifacts"]["event_vacuous"] = not rows
    result["ok"] = (
        result["pack"]["ok"]
        and result["artifacts"]["non_vacuous"]
        and result["artifacts"]["roundtrip_failed"] == 0
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n",
                        encoding="utf-8")
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs", default=str(REPO / "runs"))
    parser.add_argument("--out", default=str(REPO / "eval/gt_v2_migration.json"))
    args = parser.parse_args(argv)
    result = compare(Path(args.runs), Path(args.out))
    print(json.dumps({"ok": result["ok"], "pack": result["pack"], "artifacts": {
        k: v for k, v in result["artifacts"].items() if k != "failures"}},
        ensure_ascii=False, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
