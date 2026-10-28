#!/usr/bin/env python3
"""
Render 60s 1080p Cinematic Free-Motion MP4 Showcase Video for Jiuwen Panoptes.
Uses Playwright Chromium to render the high-precision HTML5/CSS3/Canvas Free-Motion Stage
and FFmpeg to composite real dynamic AR-annotated video streams + Neural Sweet Female Master Audio!
"""

import os
import subprocess
import threading
import http.server
import socketserver
from pathlib import Path
from playwright.sync_api import sync_playwright

FFMPEG = "/opt/homebrew/bin/ffmpeg" if os.path.exists("/opt/homebrew/bin/ffmpeg") else "ffmpeg"

def capture_highres_acts(slides_dir: Path):
    port = 18992
    handler = http.server.SimpleHTTPRequestHandler
    socketserver.TCPServer.allow_reuse_address = True
    httpd = socketserver.TCPServer(("127.0.0.1", port), handler)
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()

    act_times = [2.0, 16.0, 30.0, 42.0, 56.0]
    paths = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1920, "height": 1080}, device_scale_factor=1)
        page.goto(f"http://127.0.0.1:{port}/web/showcase/index.html", wait_until="networkidle")
        page.wait_for_timeout(800)
        for idx, sec in enumerate(act_times, 1):
            page.evaluate(f"window.panoptesEngine.seekTo({sec})")
            page.wait_for_timeout(500)
            out_p = slides_dir / f"act{idx}.png"
            page.screenshot(path=str(out_p))
            paths.append(out_p)
            print(f"  ✓ Captured 1080p Stage Act {idx}: {out_p.name}")
        browser.close()
    httpd.shutdown()
    return paths

def main():
    slides_dir = Path("web/showcase/assets/slides")
    slides_dir.mkdir(parents=True, exist_ok=True)
    out_video = Path("web/showcase/panoptes_showcase_60s.mp4")

    print("================================================================")
    print("🎬 九问百目 · 60s 电影级 Free-Motion 1080p MP4 合成管线 (v2.0)")
    print("================================================================")

    # 1. Capture ultra-sharp 1080p stage base plates from the live Free-Motion web engine
    s1, s2, s3, s4, s5 = capture_highres_acts(slides_dir)

    # Exact durations matching master_audio.mp3 (13.50, 13.30, 12.07, 14.45, 7.97 = 61.29s)
    durations = [13.50, 13.30, 12.07, 14.45, 7.97]
    clips = []

    # Act 1: Dynamic Camera Drift on Act 1 Stage (13.50s)
    c1 = slides_dir / "clip_act1.mp4"
    print("-> 渲染第 1 幕《档位悖论》镜头推进片段 (13.50s)...")
    subprocess.run([
        FFMPEG, "-y", "-loop", "1", "-i", str(s1),
        "-t", str(durations[0]),
        "-vf", "scale=2016:1134,crop=1920:1080:'48+32*sin(t/3)':'27+18*cos(t/3)',fps=30",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "fast", "-crf", "20",
        str(c1)
    ], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    clips.append(c1)

    # Act 2: Dynamic Camera Drift + Laser Sweep on Act 2 Stage (13.30s)
    c2 = slides_dir / "clip_act2.mp4"
    print("-> 渲染第 2 幕《降维破局 A0-A4 & P0-P6》动态片段 (13.30s)...")
    subprocess.run([
        FFMPEG, "-y", "-loop", "1", "-i", str(s2),
        "-t", str(durations[1]),
        "-vf", "scale=2016:1134,crop=1920:1080:'48-32*cos(t/3)':'27+18*sin(t/3)',fps=30",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "fast", "-crf", "20",
        str(c2)
    ], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    clips.append(c2)

    # Act 3: Live PIP Overlay of REAL Motorcycle-MPV Collision AR Video onto Forensic Stage (12.07s)
    c3 = slides_dir / "clip_act3.mp4"
    print("-> 渲染第 3 幕《物理铁证 Overlap≠Contact》实测碰撞视频画中画片段 (12.07s)...")
    moto_vid = Path("web/showcase/assets/real/clip_moto.mp4")
    # In Act 3 screenshot (1920x1080), the video viewport is at x=282, y=266, w=766, h=430
    subprocess.run([
        FFMPEG, "-y",
        "-loop", "1", "-i", str(s3),
        "-stream_loop", "-1", "-i", str(moto_vid),
        "-t", str(durations[2]),
        "-filter_complex",
        "[1:v]scale=766:430[vid];[0:v][vid]overlay=282:266,fps=30[out]",
        "-map", "[out]",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "fast", "-crf", "20",
        str(c3)
    ], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    clips.append(c3)

    # Act 4: Live Multi-Stream 2x2 Showcase Matrix with REAL Debris, Wrong-Way & 371-Vehicle Flow Stats Videos (14.45s)
    c4 = slides_dir / "clip_act4.mp4"
    print("-> 渲染第 4 幕《全域实战四维矩阵》多路真实视频同屏运转片段 (14.45s)...")
    debris_vid = Path("web/showcase/assets/real/clip_debris.mp4")
    wrong_vid = Path("web/showcase/assets/real/clip_wrongway.mp4")
    stats_vid = Path("web/showcase/assets/real/clip_stats.mp4")
    # In Act 4 screenshot (1920x1080), Bento cells media coordinates:
    # Top-left (Debris): x=282, y=342, w=670, h=174
    # Top-right (Wrong-way): x=968, y=342, w=670, h=174
    # Bottom-left (Stats): x=282, y=596, w=670, h=174
    subprocess.run([
        FFMPEG, "-y",
        "-loop", "1", "-i", str(s4),
        "-stream_loop", "-1", "-i", str(debris_vid),
        "-stream_loop", "-1", "-i", str(wrong_vid),
        "-stream_loop", "-1", "-i", str(stats_vid),
        "-t", str(durations[3]),
        "-filter_complex",
        "[1:v]scale=670:174:force_original_aspect_ratio=increase,crop=670:174[v1];"
        "[2:v]scale=670:174:force_original_aspect_ratio=increase,crop=670:174[v2];"
        "[3:v]scale=670:174:force_original_aspect_ratio=increase,crop=670:174[v3];"
        "[0:v][v1]overlay=282:342[tmp1];"
        "[tmp1][v2]overlay=968:342[tmp2];"
        "[tmp2][v3]overlay=282:596,fps=30[out]",
        "-map", "[out]",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "fast", "-crf", "20",
        str(c4)
    ], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    clips.append(c4)

    # Act 5: Grand Finale Cinematic Slow Zoom (7.97s)
    c5 = slides_dir / "clip_act5.mp4"
    print("-> 渲染第 5 幕《百目终章》星海汇聚片段 (7.97s)...")
    subprocess.run([
        FFMPEG, "-y", "-loop", "1", "-i", str(s5),
        "-t", str(durations[4]),
        "-vf", "scale=2016:1134,crop=1920:1080:'48-24*sin(t/2)':'27-16*cos(t/2)',fps=30",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "fast", "-crf", "20",
        str(c5)
    ], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    clips.append(c5)

    # 3. Concatenate all 5 clips
    concat_file = slides_dir / "concat_clips.txt"
    with open(concat_file, "w", encoding="utf-8") as f:
        for c in clips:
            f.write(f"file '{c.name}'\n")

    video_no_audio = slides_dir / "temp_video_silent.mp4"
    subprocess.run([
        FFMPEG, "-y", "-f", "concat", "-safe", "0",
        "-i", str(concat_file), "-c", "copy", str(video_no_audio)
    ], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    # 4. Mux with Master Audio (Neural Sweet Female + Sci-Fi BGM & SFX)
    master_audio = Path("web/showcase/assets/audio/master_audio.mp3")
    print(f"-> 混流最终甜美女声母带音轨: {master_audio}...")
    subprocess.run([
        FFMPEG, "-y",
        "-i", str(video_no_audio),
        "-i", str(master_audio),
        "-c:v", "copy",
        "-c:a", "aac", "-b:a", "192k",
        "-shortest",
        str(out_video)
    ], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    print("================================================================")
    print(f"🎉 16:9 电影级全息介绍成片渲染完成: {out_video.resolve()}")
    print("================================================================")

if __name__ == "__main__":
    main()
