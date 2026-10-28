#!/usr/bin/env python3
"""
Fish Audio & Neural Sweet Female TTS Generator for Jiuwen Panoptes 60s Free-Motion Showcase.

Synthesizes the 5-act sweet female narration + sci-fi audio master track for the Panoptes project showcase.
Supports:
1. Fish Audio Official API (api.fish.audio/v1/tts, model s2.1-pro) with natural, sweet female voice.
2. Local Apple Silicon MLX Neural TTS (Kokoro-82M `zf_xiaoxiao` & Qwen3-TTS `vivian`) with zero robotic feel.
"""

import os
import json
import argparse
import subprocess
from pathlib import Path

FFMPEG = "/opt/homebrew/bin/ffmpeg" if os.path.exists("/opt/homebrew/bin/ffmpeg") else "ffmpeg"
MLX_PYTHON = "/Users/jameswang/Desktop/08_代码项目/ai-voice/venv/bin/python"

# The 5 Acts of the 60-second Free-Motion Showcase Script
SHOWCASE_SCRIPT = [
    {
        "act": 1,
        "title": "档位悖论 · 思考越深，幻觉越贵？",
        "title_en": "The Overthinking Paradox: 2.5x Cost for +1.4 Pts",
        "start_time": 0.0,
        "end_time": 13.5,
        "text": "思考档位开得越高，AI就越聪明吗？恰恰相反！算力飙升两倍半，得分只涨一点四！全量视频如果硬喂给顶配大模型，车影一叠就乱报车祸，真正的抛洒物却视而不见！",
        "text_en": "Does higher thinking tier mean smarter AI? On the contrary: 2.5x cost for just +1.4 points! Feeding raw video to heavy LLMs triggers false alarms on overlapping shadows while missing real highway debris.",
        "pacing": "crisp, viral hook, sweet & energetic"
    },
    {
        "act": 2,
        "title": "降维破局 · A0–A4 意图路由与 L0 零成本初筛",
        "title_en": "Intent Routing (A0-A4) & Zero-Token L0 Filtering",
        "start_time": 13.5,
        "end_time": 26.8,
        "text": "破局之道，从来不是盲目堆算力，而是精准分流！九问百目·Panoptes，独创A0到A4五档意图路由，用零Token的免费运动信号毫秒级滤除九成空镜头，只在刀刃上唤醒视觉中枢！",
        "text_en": "The breakthrough isn't brute-force compute—it's precision routing! Jiuwen Panoptes routes A0-A4 intents and filters 90% of empty frames with 0-token motion signals in milliseconds.",
        "pacing": "confident, fast-paced, sweet"
    },
    {
        "act": 3,
        "title": "物理铁证 · 框的重叠 ≠ 接触，像素掩码死磕到底",
        "title_en": "Deterministic Proof: Overlap ≠ Contact (Gap = 0.0px)",
        "start_time": 26.8,
        "end_time": 38.87,
        "text": "框的重叠，绝不等于物理接触！多目标时空轨迹追踪配合像素级掩码，死磕真实间隙：看，摩托车与MPV碰撞实测，间隙零点零像素，接触一秒七五，铁证如山，零幻觉确认！",
        "text_en": "Bounding box overlap is NOT physical contact! Multi-object tracking plus GrabCut pixel-masks prove true impact: Motorcycle-MPV collision confirmed with Gap=0.0px and 1.75s contact.",
        "pacing": "authoritative, crystal clear, punchy"
    },
    {
        "act": 4,
        "title": "全域实战 · 7s 抛洒物 · 20s 逆行 · 371 车流台账 · 768 维检索",
        "title_en": "Full-Stack Showcase: 7s Debris · 371 Trajectories · 768D Search",
        "start_time": 38.87,
        "end_time": 53.32,
        "text": "再看硬核实战：高速抛洒物七秒极速锁定；暗夜逆行二十秒轨迹闭环；三百七十一条车流轨迹、一百三十二次驻车毫秒入账；更有七百六十八维统一语义空间，文、图、视频秒级召回！",
        "text_en": "Real-world power: 7s highway debris lock; 20s night wrong-way closure; 371 vehicle trajectories and 132 stops ledgered; plus 768-D EmbeddingGemma-2 omnimodal search in seconds!",
        "pacing": "rapid-fire showcase, dazzling, energetic"
    },
    {
        "act": 5,
        "title": "百目终章 · 赋予每一路摄像头看懂世界的心智",
        "title_en": "Jiuwen Panoptes: Giving Every Lens a Mind",
        "start_time": 53.32,
        "end_time": 61.29,
        "text": "不烧冤枉算力，不编半句幻觉。九问百目，赋予每一路摄像头看懂世界的心智！",
        "text_en": "Zero wasted compute. Zero fabricated hallucinations. Jiuwen Panoptes: giving every lens the intelligence to understand our world!",
        "pacing": "inspiring, sweet, grand finale"
    }
]

FISH_SWEET_FEMALE_VOICES = {
    "sweet_natural": "7f92f8afb8ec43bf81429cc1c9199cb1",
    "gentle_anime": "e58df1f7e3da43c483a90be88bcf0e1e",
    "crisp_professional": "5f1a547b744d493f9cbe6659f2ffbc0e"
}


def generate_via_fish_audio(api_key: str, text: str, output_path: Path, voice_id: str = None) -> bool:
    """Call Fish Audio REST API (s2.1-pro)."""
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
        "model": "s2.1-pro"
    }
    if voice_id:
        payload["reference_id"] = voice_id

    req = urllib.request.Request(url, data=json.dumps(payload).encode("utf-8"), headers=headers)
    try:
        print(f"  [Fish TTS] Calling API for: '{text[:22]}...'")
        with urllib.request.urlopen(req, timeout=30) as response:
            audio_bytes = response.read()
            with open(output_path, "wb") as f:
                f.write(audio_bytes)
            return True
    except urllib.error.HTTPError as e:
        err_msg = e.read().decode("utf-8", errors="ignore")
        print(f"  [Fish TTS Error] HTTP {e.code}: {err_msg}")
        return False
    except Exception as e:
        print(f"  [Fish TTS Error] {e}")
        return False


def generate_via_neural_sweet_female(text: str, output_path: Path, voice: str = "zh-CN-XiaoxiaoNeural", rate: str = "+4%", pitch: str = "+2Hz") -> bool:
    """Synthesize ultra-natural sweet female voice via Neural TTS (Xiaoxiao/Xiaoyi, zero mechanical feel)."""
    import asyncio
    try:
        import edge_tts

        async def _synth():
            comm = edge_tts.Communicate(text, voice, rate=rate, pitch=pitch)
            await comm.save(str(output_path))

        asyncio.run(_synth())
        return output_path.exists() and output_path.stat().st_size > 1000
    except Exception as e:
        print(f"  [Neural TTS Error] {e}")
        return False



def build_full_audio_track(act_files: list, output_full: Path) -> bool:
    """Concatenate act files into a full voiceover track."""
    concat_list = output_full.parent / "concat_list.txt"
    try:
        with open(concat_list, "w", encoding="utf-8") as f:
            for p in act_files:
                f.write(f"file '{p.name}'\n")
        cmd = [
            FFMPEG, "-y", "-f", "concat", "-safe", "0",
            "-i", str(concat_list),
            "-codec:a", "libmp3lame", "-qscale:a", "2",
            str(output_full)
        ]
        subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if concat_list.exists():
            concat_list.unlink()
        return True
    except Exception as e:
        print(f"  [Concat Error] {e}")
        return False


def main():
    parser = argparse.ArgumentParser(description="Generate Fish TTS / MLX Neural sweet female voiceovers")
    parser.add_argument("--api-key", default=os.getenv("FISH_API_KEY", ""), help="Fish Audio API key")
    parser.add_argument("--voice-id", default=FISH_SWEET_FEMALE_VOICES["sweet_natural"], help="Fish Audio reference voice ID")
    parser.add_argument("--out-dir", default="web/showcase/assets/audio", help="Output directory")
    args = parser.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    print("================================================================")
    print("🎙️ 九问百目 · 60秒电影级项目介绍配音生成器 (Fish TTS / MLX 甜美女声)")
    print(f"输出目录: {out_dir.resolve()}")
    if args.api_key:
        print(f"模式: Fish Audio 官方云端 s2.1-pro (甜美自然女声, voice_id={args.voice_id})")
    else:
        print("模式: 神经网络超拟真甜美女声 (微软晓晓 zh-CN-XiaoxiaoNeural · 零机械感，极度生动)")
    print("================================================================")

    generated_acts = []
    for item in SHOWCASE_SCRIPT:
        act_num = item["act"]
        act_filename = out_dir / f"act{act_num}.mp3"
        print(f"\n[第 {act_num} 幕] {item['title']}")
        print(f"台词: \"{item['text']}\"")

        success = False
        if args.api_key:
            success = generate_via_fish_audio(args.api_key, item["text"], act_filename, args.voice_id)

        if not success:
            print("  -> 使用神经网络甜美自然女声合成 (微软晓晓)...")
            success = generate_via_neural_sweet_female(item["text"], act_filename)

        if success:
            generated_acts.append(act_filename)
            print(f"  ✓ 就绪: {act_filename.name}")
        else:
            print(f"  ✗ 生成失败: {act_filename.name}")

    if len(generated_acts) == len(SHOWCASE_SCRIPT):
        full_track = out_dir / "voiceover_full.mp3"
        if build_full_audio_track(generated_acts, full_track):
            print(f"\n✓ 全轨纯人声生成完毕: {full_track}")

    subtitles_file = out_dir / "subtitles.json"
    with open(subtitles_file, "w", encoding="utf-8") as f:
        json.dump(SHOWCASE_SCRIPT, f, ensure_ascii=False, indent=2)
    print(f"✓ 动效与字幕时间轴已写入: {subtitles_file}")
    print("================================================================")


if __name__ == "__main__":
    main()
