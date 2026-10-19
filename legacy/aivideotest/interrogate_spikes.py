#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""争议时段 15fps 专项审问（召回优先提示词）+ 阳性对照组"""
import os, sys, time, base64, subprocess, tempfile
sys.path.insert(0, "/Users/jameswang/Desktop/AIVIDEOTEST")
from validate_balanced import BASE_URL, API_KEY, MODELS, ask as _ask_raw, parse_verdict
import requests
from PIL import Image, ImageDraw, ImageFont

RECALL_PROMPT = """你是交通事故审核员，风格：宁严勿漏。这是 {W} 秒交通视频按时间顺序的连续帧（左上角黄色为片段内秒数）。
请逐段审视，特别检查：任何车辆碰撞/刮擦/接触；车辆突然停止或减速；车距骤变；姿态突变（甩尾/侧翻/偏移）；部件脱落；人员倒地；车辆偏离正常轨迹。
只要发现任何可疑迹象，输出两行：第1行=（时间戳+现象，≤30字）；第2行=判定：有事故
完全没有任何可疑迹象才输出：第1行=全程正常；第2行=判定：无事故"""

CASES = [
    # (视频, 起点, 时长, 说明, 预期)
    ("videos/car_into_truck_hood.mp4", 19.8, 2.6, "对照组·已知撞击(20.8-21.3s)", "有"),
    ("videos/jilin_tonghua_rear_end.mp4", 38.2, 2.6, "jilin 全片最大突变 39.2s", "?"),
    ("videos/jilin_tonghua_rear_end.mp4", 27.0, 4.0, "jilin 突变 28/30s", "?"),
    ("videos/jilin_tonghua_rear_end.mp4", 21.6, 2.6, "jilin 突变 22.6s", "?"),
    ("videos/jilin_tonghua_rear_end.mp4", 3.6, 2.6, "jilin 突变 4.6s", "?"),
    ("videos/highway_multicar_pileup.mp4", 2.8, 2.6, "pileup 突变 3.8s", "?"),
    ("videos/highway_multicar_pileup.mp4", 14.2, 2.8, "pileup 突变 15.2s", "?"),
    ("videos/highway_multicar_pileup.mp4", 9.6, 2.6, "pileup 突变 10.6s", "?"),
    ("videos/highway_multicar_pileup.mp4", 17.4, 3.0, "pileup 突变 18.4/21.4s", "?"),
]

def frames15(video, start, dur, fps=15, w=512):
    from PIL import ImageFont
    with tempfile.TemporaryDirectory() as td:
        subprocess.run(["ffmpeg","-y","-ss",f"{start:.3f}","-t",f"{dur:.3f}","-i",video,
                        "-vf",f"fps={fps},scale={w}:-2","-q:v","10",os.path.join(td,"f_%03d.jpg")],
                       check=True, capture_output=True)
        font = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", 20)
        out = []
        for i, f in enumerate(sorted(x for x in os.listdir(td) if x.endswith(".jpg"))):
            img = Image.open(os.path.join(td, f)).convert("RGB")
            d = ImageDraw.Draw(img)
            d.rectangle([4,4,92,30], fill=(0,0,0))
            d.text((9,7), f"t={i/fps:.1f}s", fill=(255,255,0), font=font)
            import io
            b = io.BytesIO(); img.save(b, "JPEG", quality=80)
            out.append(base64.b64encode(b.getvalue()).decode())
        return out

def ask_recall(model, b64, dur):
    content = [{"type":"image_url","image_url":{"url":f"data:image/jpeg;base64,{x}"}} for x in b64]
    content.append({"type":"text","text":RECALL_PROMPT.replace("{W}", f"{dur:.0f}")})
    body = {"model":model,"messages":[{"role":"user","content":content}],
            "max_tokens":200,"temperature":0,"thinking":{"type":"disabled"}}
    for attempt in range(3):
        try:
            r = requests.post(f"{BASE_URL}/chat/completions", json=body, timeout=240,
                              headers={"Authorization": f"Bearer {API_KEY}"})
            r.raise_for_status(); break
        except requests.exceptions.RequestException as e:
            if attempt == 2: raise
            time.sleep(5*(attempt+1))
    msg = r.json()["choices"][0]["message"]
    return (msg.get("content") or "[空]"), r.json().get("usage", {})

model = MODELS["fast"]
print(f"模型: {model} | 15fps 专项审问（召回优先）+ truck_hood 对照组\n")
results = []
for video, start, dur, note, expect in CASES:
    b64 = frames15(video, start, dur)
    text, usage = ask_recall(model, b64, dur)
    v = parse_verdict(text)
    ok = "" if expect == "?" else ("✅" if (expect == "有") == v else "❌不符合预期")
    print(f"[{note}] {start}-{start+dur:.1f}s ({len(b64)}帧) → {'🚨有事故' if v else '无事故'} {ok}")
    print(f"   {text.replace(chr(10), ' | ')[:180]}\n")
    results.append((note, v))
    time.sleep(1)

print("===== 结论 =====")
ctrl = results[0][1]
print(f"对照组 truck_hood 15fps: {'检出 ✅（说明 15fps 审问配置有效）' if ctrl else '未检出 ❌（配置问题！）'}")
others = [r for _, r in results[1:]]
print(f"争议时段 8 段：{sum(others)} 段检出 / {len(others)} 段")
