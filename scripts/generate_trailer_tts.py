#!/usr/bin/env python3
"""
Generate High-Adrenaline Cinematic Trailer Voiceover for Jiuwen Panoptes.
Fast, commanding, sweet female voice designed to wake up a distracted audience in a room.
"""

import subprocess
from pathlib import Path

TRAILER_SCRIPT = [
    {
        "id": 1,
        "text": "请放下手机，看一眼大屏幕！全国数以亿计的监控摄像头日夜流淌，但绝大多数重大险情，发生时，根本无人察觉！",
        "dur": 7.5
    },
    {
        "id": 2,
        "text": "把监控直接丢给多模态大模型？两辆车离了五米远，影子一重叠，它就高喊严重车祸！钱烧了几十万，全是谎言与假象！",
        "dur": 8.5
    },
    {
        "id": 3,
        "text": "九问百目·Panoptes！拒绝任何猜想！毫米级像素掩码，死磕物理接触。间隙不归零，绝不虚报；一旦归零，毫秒定案！",
        "dur": 10.0
    },
    {
        "id": 4,
        "text": "更无需人工提问！高速抛洒物、逆行变道、突发事故，全天候主动狙击！一句话、一张图，从海量视频洪流中，秒级抓出真相！",
        "dur": 10.0
    },
    {
        "id": 5,
        "text": "百目所视，纤毫毕现。九问百目，赋予每一路摄像头看懂世界的神明之眼！",
        "dur": 7.5
    }
]

def main():
    out_dir = Path("remotion_showcase/public/trailer_audio")
    out_dir.mkdir(parents=True, exist_ok=True)

    print("================================================================")
    print("🔥 正在生成【影院预告片级·震撼叫醒全场】甜美高穿透力女声配音...")
    print("================================================================")

    edge_tts_bin = Path(".venv/bin/edge-tts")
    parts = []

    for item in TRAILER_SCRIPT:
        seg_id = item["id"]
        seg_file = out_dir / f"trailer_seg{seg_id}.mp3"
        print(f"-> 正在合成第 {seg_id} 段: \"{item['text'][:25]}...\"")

        # High-energy, crisp delivery: rate +12%, pitch +3Hz
        cmd = [
            str(edge_tts_bin),
            "--voice", "zh-CN-XiaoxiaoNeural",
            "--rate", "+12%",
            "--pitch", "+3Hz",
            "--text", item["text"],
            "--write-media", str(seg_file)
        ]
        subprocess.run(cmd, check=True)
        parts.append(seg_file)

    concat_list = out_dir / "concat_trailer.txt"
    with open(concat_list, "w", encoding="utf-8") as f:
        for p in parts:
            f.write(f"file '{p.name}'\n")

    full_track = out_dir / "trailer_voice_full.mp3"
    cmd_mux = [
        "ffmpeg", "-y", "-f", "concat", "-safe", "0",
        "-i", str(concat_list),
        "-codec:a", "libmp3lame", "-qscale:a", "2",
        str(full_track)
    ]
    subprocess.run(cmd_mux, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if concat_list.exists():
        concat_list.unlink()

    # Copy to public for Remotion
    import shutil
    shutil.copyfile(full_track, Path("remotion_showcase/public/trailer_voice.mp3"))

    print(f"✓ 影院预告片女声配音合成成功: {full_track.resolve()}")

if __name__ == "__main__":
    main()
