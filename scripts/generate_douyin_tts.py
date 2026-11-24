#!/usr/bin/env python3
"""
Generate ultra-natural sweet female voiceover for Douyin tech showcase.
Supports Fish Audio API and neural Edge-TTS (XiaoxiaoNeural - sweet, warm, non-robotic).
"""

import os
import json
import subprocess
from pathlib import Path

DOUYIN_SCRIPT = [
    {
        "segment": 1,
        "title": "黄金开局 · 反常识 Hook",
        "start": 0.0,
        "end": 8.5,
        "text": "你以为给 AI 开最高档、用最贵的视觉大模型看监控，就能看懂事故？错！大模型看视频，开得越贵，越容易想太多！",
    },
    {
        "segment": 2,
        "title": "痛点揭秘 · 数据与翻车现场",
        "start": 8.5,
        "end": 21.0,
        "text": "两辆车正常跟车，影子一叠，大模型张嘴就喊严重车祸；真正掉在路中间的要命抛洒物，它却当成减速带！钱多花了三倍，准确率却被人工完爆。",
    },
    {
        "segment": 3,
        "title": "硬核解法 · 重叠绝不等于接触",
        "start": 21.0,
        "end": 36.5,
        "text": "为什么？因为重叠根本不等于接触！Video Arts 彻底打破这种幻觉：先用免费信号毫秒级初筛，再用像素级掩码死磕物理接触。间隙只要大于零，框贴得再近也绝不误报！",
    },
    {
        "segment": 4,
        "title": "降维打击 · 主动巡检与时空检索",
        "start": 36.5,
        "end": 48.0,
        "text": "更绝的是，根本不需要你提问，逆行、抛洒物、突发险情全天候主动报警；输入雨天白色SUV，统一语义空间秒级召回真相！",
    },
    {
        "segment": 5,
        "title": "结尾点睛 · 科技号召",
        "start": 48.0,
        "end": 56.5,
        "text": "不烧冤枉钱，拒绝假幻觉。Video Arts，赋予每一路摄像头看懂世界的心智！",
    }
]

def synthesize_edge_tts_xiaoxiao(text: str, out_file: Path) -> bool:
    """Use Edge-TTS XiaoxiaoNeural for warm, sweet, completely natural human voice."""
    edge_tts_bin = Path(".venv/bin/edge-tts")
    if not edge_tts_bin.exists():
        edge_tts_bin = Path("/opt/homebrew/bin/edge-tts")

    cmd = [
        str(edge_tts_bin),
        "--voice", "zh-CN-XiaoxiaoNeural",
        "--rate", "+8%",
        "--pitch", "+2Hz",
        "--text", text,
        "--write-media", str(out_file)
    ]
    try:
        subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        return True
    except Exception as e:
        print(f"  [Edge-TTS Error] {e}")
        return False

def synthesize_fish_audio(api_key: str, text: str, out_file: Path, voice_id: str = "7f92f8afb8ec43bf81429cc1c9199cb1") -> bool:
    """Call official Fish Audio REST API."""
    import urllib.request
    import urllib.error
    url = "https://api.fish.audio/v1/tts"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json"
    }
    payload = {
        "text": text,
        "format": "mp3",
        "model": "s2.1-pro",
        "reference_id": voice_id
    }
    req = urllib.request.Request(url, data=json.dumps(payload).encode('utf-8'), headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            with open(out_file, "wb") as f:
                f.write(response.read())
            return True
    except Exception as e:
        print(f"  [Fish Audio Error] {e}")
        return False

def main():
    out_dir = Path("web/showcase/assets/audio_douyin")
    out_dir.mkdir(parents=True, exist_ok=True)

    api_key = os.getenv("FISH_API_KEY", "")
    print("================================================================")
    if api_key:
        print("🎙️ 配音引擎: Fish Audio 官方云端神经网络 TTS (甜美生动女声)")
    else:
        print("🎙️ 配音引擎: 微软自然神经网络语音 (zh-CN-XiaoxiaoNeural · 甜美自然温暖)")
        print("   告别 macOS 内置机械音！设置 FISH_API_KEY 即可直连 Fish Audio。")
    print("================================================================")

    parts = []
    for item in DOUYIN_SCRIPT:
        seg_id = item["segment"]
        seg_file = out_dir / f"douyin_seg{seg_id}.mp3"
        print(f"-> 正在合成第 {seg_id} 段: \"{item['text'][:20]}...\"")

        success = False
        if api_key:
            success = synthesize_fish_audio(api_key, item["text"], seg_file)
        if not success:
            success = synthesize_edge_tts_xiaoxiao(item["text"], seg_file)

        if success:
            parts.append(seg_file)
            print(f"   ✓ 合成成功: {seg_file.name}")
        else:
            print(f"   ✗ 合成失败: {seg_file.name}")

    # Concatenate all parts
    concat_list = out_dir / "concat_list.txt"
    with open(concat_list, "w", encoding="utf-8") as f:
        for p in parts:
            f.write(f"file '{p.name}'\n")

    full_track = out_dir / "douyin_voiceover_full.mp3"
    cmd = [
        "ffmpeg", "-y", "-f", "concat", "-safe", "0",
        "-i", str(concat_list),
        "-codec:a", "libmp3lame", "-qscale:a", "2",
        str(full_track)
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if concat_list.exists():
        concat_list.unlink()

    # Also sync to remotion public
    remotion_public = Path("remotion_showcase/public/voiceover_douyin.mp3")
    remotion_public.parent.mkdir(parents=True, exist_ok=True)
    import shutil
    shutil.copyfile(full_track, remotion_public)

    print(f"\n🎉 甜美自然女声配音全轨生成完毕: {full_track.resolve()}")
    print("================================================================")

if __name__ == "__main__":
    main()
