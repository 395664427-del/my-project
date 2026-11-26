#!/usr/bin/env python3
"""真实素材交付自测：ffprobe 每个 clip、校验检测/事件/相机 JSON、抽 4 张带框预览图。

产出：
  - 控制台报告 + `web/paris/data/real/selftest.json`
  - `web/paris/docs/shots/real-*.jpg`（带 YOLOX 框与事件标签的预览帧）

用法：
    python web/paris/tools/video/selftest.py
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import cv2

HERE = Path(__file__).resolve()
PARIS = HERE.parents[2]
CLIPS = PARIS / "video" / "clips"
REAL = PARIS / "data" / "real"
SHOTS = PARIS / "docs" / "shots"

W, H = 640, 360
CLASS_COLOR = {0: (60, 120, 250), 1: (80, 200, 120), 2: (240, 170, 60),
               3: (200, 90, 220), 5: (90, 200, 220), 7: (150, 120, 240)}


def ffprobe(path: Path) -> dict:
    cmd = ["ffprobe", "-v", "error", "-print_format", "json",
           "-show_streams", "-show_format", str(path)]
    out = subprocess.run(cmd, capture_output=True, text=True)
    if out.returncode != 0:
        return {"error": out.stderr.strip()[:200]}
    return json.loads(out.stdout)


def check_clips() -> list[dict]:
    rows = []
    for f in sorted(CLIPS.glob("*.mp4")):
        info = ffprobe(f)
        vs = [s for s in info.get("streams", []) if s.get("codec_type") == "video"]
        ads = [s for s in info.get("streams", []) if s.get("codec_type") == "audio"]
        v = vs[0] if vs else {}
        problems = []
        if not vs:
            problems.append("没有视频流")
        if ads:
            problems.append("含音频流")
        if v.get("codec_name") != "h264":
            problems.append(f"编码 {v.get('codec_name')} 非 h264")
        if (v.get("width"), v.get("height")) != (W, H):
            problems.append(f"尺寸 {v.get('width')}x{v.get('height')}")
        dur = float(info.get("format", {}).get("duration") or 0)
        if dur < 7.5:
            problems.append(f"时长 {dur:.1f}s < 8s")
        rows.append({
            "clip": f.stem, "file": f"web/paris/video/clips/{f.name}",
            "bytes": f.stat().st_size, "codec": v.get("codec_name"),
            "size": [v.get("width"), v.get("height")], "fps": v.get("r_frame_rate"),
            "durationS": round(dur, 2), "audioStreams": len(ads),
            "ok": not problems, "problems": problems,
        })
    return rows


def check_detections(clips: list[dict]) -> dict:
    out = {"files": 0, "problems": [], "perClip": []}
    names = {c["clip"] for c in clips}
    for f in sorted((REAL / "detections").glob("*.json")):
        if f.name == "index.json":
            continue
        doc = json.loads(f.read_text())
        out["files"] += 1
        probs = []
        clip = doc.get("clip")
        if clip not in names:
            probs.append(f"clip {clip} 没有对应 mp4")
        frames = doc.get("frames") or []
        if not frames:
            probs.append("frames 为空")
        boxes = [b for fr in frames for b in fr.get("boxes", [])]
        if not boxes and clip not in ("rep_square_aerial",):
            probs.append("没有任何检测框")
        bad = [b for b in boxes if not (0 <= b[0] <= 1 and 0 <= b[1] <= 1
                                        and 0 < b[2] <= 1 and 0 < b[3] <= 1
                                        and b[0] + b[2] <= 1.02 and b[1] + b[3] <= 1.02)]
        if bad:
            probs.append(f"{len(bad)} 个框越界/未归一化")
        tracks = doc.get("tracks") or []
        ids = [t["id"] for t in tracks]
        if len(ids) != len(set(ids)):
            probs.append("track id 重复")
        for t in tracks:
            if t["hits"] != len(t["frames"]):
                probs.append(f"track {t['id']} hits 与 frames 数不一致")
                break
            times = [f["t"] for f in t["frames"]]
            if len(times) != len(set(times)):
                probs.append(f"track {t['id']} 同一时刻被写入多次（一帧只应吃一个检测）")
                break
            if len(times) > len(frames):
                probs.append(f"track {t['id']} 命中数 {len(times)} > 采样帧 {len(frames)}")
                break
        out["perClip"].append({"clip": clip, "frames": len(frames), "boxes": len(boxes),
                               "tracks": len(tracks), "ok": not probs, "problems": probs})
        if probs:
            out["problems"].append({"clip": clip, "problems": probs})
    return out


CAM_IDS = {f"cam-0{i}" for i in range(1, 9)}


def check_events(clips: list[dict]) -> dict:
    doc = json.loads((REAL / "events.json").read_text())
    dur = {c["clip"]: c["durationS"] for c in clips}
    probs = []
    ids = []
    by_kind: dict[str, int] = {}
    for ev in doc["events"]:
        ids.append(ev["id"])
        if ev.get("camera") not in CAM_IDS:
            probs.append(f"{ev['id']}: camera {ev.get('camera')} 不在 cam-01…cam-08")
        if ev["kind"] not in doc.get("kinds", {}):
            probs.append(f"{ev['id']}: kind {ev['kind']} 未在 kinds 中定义")
        by_kind[ev["kind"]] = by_kind.get(ev["kind"], 0) + 1
        if ev["clip"] not in dur:
            probs.append(f"{ev['id']}: clip {ev['clip']} 不存在")
            continue
        if not (0 <= ev["t0"] < ev["t1"] <= dur[ev["clip"]] + 0.6):
            probs.append(f"{ev['id']}: 时间区间 {ev['t0']}–{ev['t1']} 超出 {dur[ev['clip']]}s")
        for t in ev.get("evidenceT", []):
            if not (0 <= t <= dur[ev["clip"]] + 0.6):
                probs.append(f"{ev['id']}: evidenceT {t} 超出时长")
        if not ev.get("note"):
            probs.append(f"{ev['id']}: 缺 note")
        if not (0 <= ev["confidence"] <= 1):
            probs.append(f"{ev['id']}: confidence 越界")
    if len(ids) != len(set(ids)):
        probs.append("事件 id 重复")
    declared = doc.get("stats", {}).get("byKind", {})
    if declared != by_kind:
        probs.append(f"stats.byKind 与实际不符：声明 {declared} / 实际 {by_kind}")
    n_declared = doc.get("stats", {}).get("events")
    if n_declared != len(doc["events"]):
        probs.append(f"stats.events 声明 {n_declared} / 实际 {len(doc['events'])}")
    return {"events": len(doc["events"]), "byKind": by_kind, "problems": probs,
            "notObserved": [x["kind"] for x in doc.get("notObserved", [])]}


def check_cameras(clips: list[dict]) -> dict:
    doc = json.loads((REAL / "cameras.json").read_text())
    ev_ids = {e["id"] for e in json.loads((REAL / "events.json").read_text())["events"]}
    dur = {c["clip"]: c["durationS"] for c in clips}
    phases = [p["id"] for p in doc["phases"]]
    probs = []
    cam_ids = []
    feeds_checked = 0
    for cam in doc["cameras"]:
        cam_ids.append(cam["id"])
        for ph in phases:
            f = cam["feeds"].get(ph)
            if not f:
                probs.append(f"{cam['id']}: 缺 phase {ph}")
                continue
            feeds_checked += 1
            if f["clip"] not in dur:
                probs.append(f"{cam['id']}/{ph}: clip {f['clip']} 不存在")
                continue
            if not (0 <= f["start"] < f["end"] <= dur[f["clip"]] + 0.6):
                probs.append(f"{cam['id']}/{ph}: start/end {f['start']}–{f['end']} 超出 {dur[f['clip']]}s")
            cx, cy, cw, ch = f["crop"]
            if not (0 <= cx < 1 and 0 <= cy < 1 and 0 < cw <= 1 and 0 < ch <= 1
                    and cx + cw <= 1.001 and cy + ch <= 1.001):
                probs.append(f"{cam['id']}/{ph}: crop 越界 {f['crop']}")
    for ho in list(doc["handoffs"]) + list(doc.get("verifyPass", [])):
        if ho["from"] not in cam_ids or ho["to"] not in cam_ids:
            probs.append(f"{ho['id']}: handoff 相机不存在")
        if ho.get("eventId") and ho["eventId"] not in ev_ids:
            probs.append(f"{ho['id']}: eventId {ho['eventId']} 在 events.json 里不存在")
        if ho["evidence"]["clip"] not in dur:
            probs.append(f"{ho['id']}: evidence clip 不存在")
        if not (0 <= ho["t"] <= doc["storyTotalS"]):
            probs.append(f"{ho['id']}: t 超出剧情时长")
    chain = [doc["handoffs"][0]["from"]] + [h["to"] for h in doc["handoffs"]]
    return {"cameras": len(cam_ids), "feeds": feeds_checked, "phases": phases,
            "handoffs": len(doc["handoffs"]), "chain": chain, "problems": probs}


def draw_preview(clip: str, t: float, out: Path, caption: str) -> dict:
    det_path = REAL / "detections" / f"{clip}.json"
    det = json.loads(det_path.read_text())
    frames = det["frames"]
    frame = min(frames, key=lambda f: abs(f["t"] - t))
    cap = cv2.VideoCapture(str(CLIPS / f"{clip}.mp4"))
    cap.set(cv2.CAP_PROP_POS_MSEC, frame["t"] * 1000)
    ok, img = cap.read()
    cap.release()
    if not ok:
        raise SystemExit(f"取帧失败 {clip}@{t}")
    h, w = img.shape[:2]
    for x, y, bw, bh, conf, cls in frame["boxes"]:
        x1, y1 = int(x * w), int(y * h)
        x2, y2 = int((x + bw) * w), int((y + bh) * h)
        color = CLASS_COLOR.get(int(cls), (200, 200, 200))
        cv2.rectangle(img, (x1, y1), (x2, y2), color, 2)
        label = f"{'person' if int(cls) == 0 else det['classNames'].get(str(int(cls)), 'obj')} {conf:.2f}"
        (tw, th), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, 0.42, 1)
        cv2.rectangle(img, (x1, max(0, y1 - th - 5)), (x1 + tw + 6, y1), color, -1)
        cv2.putText(img, label, (x1 + 3, max(10, y1 - 4)), cv2.FONT_HERSHEY_SIMPLEX, 0.42,
                    (10, 14, 20), 1, cv2.LINE_AA)
    # 底部信息条（真实素材 + 检测统计，非生成画面）
    bar = img.copy()
    cv2.rectangle(bar, (0, h - 34), (w, h), (12, 16, 22), -1)
    img = cv2.addWeighted(bar, 0.72, img, 0.28, 0)
    cv2.putText(img, f"{clip}  t={frame['t']:.2f}s  YOLOX-S person={sum(1 for b in frame['boxes'] if int(b[5])==0)}",
                (8, h - 20), cv2.FONT_HERSHEY_SIMPLEX, 0.44, (235, 240, 245), 1, cv2.LINE_AA)
    cv2.putText(img, caption, (8, h - 7), cv2.FONT_HERSHEY_SIMPLEX, 0.4,
                (150, 200, 255), 1, cv2.LINE_AA)
    SHOTS.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(out), img, [int(cv2.IMWRITE_JPEG_QUALITY), 90])
    return {"path": str(out.relative_to(PARIS)), "clip": clip, "t": frame["t"]}


def main() -> int:
    clips = check_clips()
    dets = check_detections(clips)
    evs = check_events(clips)
    cams = check_cameras(clips)

    previews = []
    previews.append(draw_preview("cam02_wide", 2.4, SHOTS / "real-01-cam02-wide-fire.jpg",
                                 "CAM-02 全景 · 起火店面 + CRS 队列（真实检测框）"))
    previews.append(draw_preview("street_crowd_banner", 4.0, SHOTS / "real-02-crowd-march.jpg",
                                 "人群行进 · 本片单帧峰值 21 人（全场最高密度）"))
    previews.append(draw_preview("shield_line_night", 4.0, SHOTS / "real-03-shield-line.jpg",
                                 "夜间警盾线 · 警力线标注 ev-clash-shield-line"))
    previews.append(draw_preview("rep_square_smoke", 1.5, SHOTS / "real-04-square-smoke.jpg",
                                 "共和国广场 · 黑烟柱 + 纪念碑（YOLOX 只给 person 框）"))
    previews.append(draw_preview("rep_square_smoke", 6.0, SHOTS / "real-05-statue-false-positive.jpg",
                                 "真实误报样例 · 玛丽安娜雕像被判为 person 0.87"))

    bad_clips = [c for c in clips if not c["ok"]]
    ok = not bad_clips and not dets["problems"] and not evs["problems"] and not cams["problems"]
    report = {
        "ok": ok,
        "checkedAt": "2026-11-03T02:30:00+08:00",
        "clips": clips,
        "detections": dets,
        "events": evs,
        "cameras": cams,
        "previews": previews,
    }
    (REAL / "selftest.json").write_text(json.dumps(report, ensure_ascii=False, indent=1),
                                        encoding="utf-8")

    print(f"clips        : {len(clips)}  ok={sum(1 for c in clips if c['ok'])}/{len(clips)}")
    for c in bad_clips:
        print(f"  !! {c['clip']}: {c['problems']}")
    print(f"detections   : {dets['files']} files, problems={len(dets['problems'])}")
    for p in dets["problems"]:
        print(f"  !! {p}")
    print(f"events       : {evs['events']}  byKind={evs['byKind']}")
    for p in evs["problems"]:
        print(f"  !! {p}")
    print(f"cameras      : {cams['cameras']} cams / {cams['feeds']} feeds / {cams['handoffs']} handoffs")
    print(f"handoff chain: {' → '.join(cams['chain'])}")
    for p in cams["problems"]:
        print(f"  !! {p}")
    for pv in previews:
        print(f"preview      : {pv['path']}  (t={pv['t']}s)")
    print(f"\n总体: {'PASS' if ok else 'FAIL'}  → data/real/selftest.json")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
