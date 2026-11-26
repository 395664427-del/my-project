#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""平衡版滑窗算法 · 本地验证脚本
与 notebook 方案完全一致：5s 窗 / 2s 步长 / 贴尾窗 / 紧凑两行提示词 / 同一 parse_verdict。
差异仅一处：模型用火山网关的视觉模型（验证算法本身，不占 Colab 积分）。
"""
import os, re, sys, json, glob, time, base64, subprocess, tempfile, io
import requests
from concurrent.futures import ThreadPoolExecutor, as_completed

# ---- 火山网关配置（从本机 kimi-code 配置读取，不打印密钥）----
_cfg = open(os.path.expanduser("~/.kimi-code/config.toml"), encoding="utf-8").read()
_m = re.search(r'base_url\s*=\s*"([^"]*volceapi[^"]*)"', _cfg)
_k = re.search(r'api_key\s*=\s*"([^"]+)"', _cfg[_m.start():_m.start()+800]) if _m else None
BASE_URL = _m.group(1).rstrip("/")
API_KEY = _k.group(1)
MODELS = {"fast": "deepseek-v4.1-flash", "strong": "qwen3.7-max"}

QUICK_WIN_SEC, QUICK_STRIDE, QUICK_FPS, QUICK_MAX_NEW = 5.0, 2.0, 10, 100   # 与 notebook 最终版完全一致
FRAME_W = 512
QUICK_PROMPT = """你是交通视频快速审核员。这是约 {W} 秒的交通片段按时间顺序的连续抽帧（左上角黄字为片段内秒数）。请先对比首帧与末帧、再浏览中间帧的变化过程，然后只输出两行：
第1行：一句话关键动态（不超过25个字）。特别注意：画面是否突然被遮挡/覆盖/花屏（行驶中镜头被异物或盖板突然遮住通常是碰撞后果）、车辆接触、姿态急变、部件飞脱、异常轨迹、碰撞痕迹。
第2行：判定：有事故 或 判定：无事故。
提醒：行驶中画面突然被覆盖或视野剧变应判有事故；静止车辆盖车衣、正常跟车、变道、停放、会车不算。"""

# 目检 GT（与 notebook cell3 一致）+ 负样本
VISUAL_GT = {
    "accident_truck_hood.mp4": [(20.5, 22.0)],   # 21s 撞击，21.3s 后镜头被货箱盖覆盖
    "accident_van_lane.mp4": [(20.0, 26.0)],
    "accident_motorcycle.mp4": [(24.0, 30.0)],   # 疑似，待密扫确认
    # accident_jilin：2026-10-19 修正为正样本（两次低速碰撞 4.6-5.8 / 12.2-14.8，详见 notebook cell3 审计）
    # accident_highway_pileup：全片重扫仍未见碰撞（仅 18s 导流区越线、20-24s 左道排队），作阴性观察
}

def parse_verdict(text):
    t = (text.replace(" ", "").replace("：", ":").replace("【", "")
             .replace("】", "").replace("*", "").replace("#", ""))
    if "判定:有事故" in t: return True
    if "判定:无事故" in t: return False
    pos = any(w in t for w in ("事故", "碰撞", "追尾", "相撞", "撞上", "撞到", "撞向", "撞了"))
    neg = any(w in t for w in ("无事故", "无碰撞", "未发生", "没有发生", "未出现", "没有碰撞",
                               "未碰撞", "未见碰撞", "未检测到", "未见明显", "无明显", "未造成"))
    return pos and not neg

def video_duration(v):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                        "-of", "csv=p=0", v], capture_output=True, text=True)
    return float(r.stdout.strip())

def window_starts(total):
    starts = [round(k * QUICK_STRIDE, 2) for k in range(int((total - QUICK_WIN_SEC) // QUICK_STRIDE) + 1)]
    if starts and starts[-1] + QUICK_WIN_SEC < total - 0.5:
        starts.append(round(total - QUICK_WIN_SEC, 2))
    return starts

def window_frames(video, start, dur):
    """与 notebook 语义一致：切窗 → QUICK_FPS 抽帧 → 帧上叠加片段内秒级时间戳（PIL 实现，等价 drawtext）→ base64。"""
    from PIL import Image, ImageDraw, ImageFont
    with tempfile.TemporaryDirectory() as td:
        subprocess.run(["ffmpeg", "-y", "-ss", f"{start:.3f}", "-t", f"{dur:.3f}", "-i", video,
                        "-vf", f"fps={QUICK_FPS},scale={FRAME_W}:-2",
                        "-q:v", "10", os.path.join(td, "f_%03d.jpg")],
                       check=True, capture_output=True)
        out = []
        try:
            font = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", 22)
        except Exception:
            font = ImageFont.load_default()
        for i, f in enumerate(sorted(f for f in os.listdir(td) if f.endswith(".jpg"))):
            fp = os.path.join(td, f)
            img = Image.open(fp).convert("RGB")
            d = ImageDraw.Draw(img)
            d.rectangle([6, 6, 96, 34], fill=(0, 0, 0))
            d.text((12, 10), f"t={i / QUICK_FPS:.0f}s", fill=(255, 255, 0), font=font)
            buf = io.BytesIO()
            img.save(buf, "JPEG", quality=80)
            out.append(base64.b64encode(buf.getvalue()).decode())
        return out

def ask(model, b64_frames, dur, timeout=180, disable_thinking=True):
    content = [{"type": "image_url",
                "image_url": {"url": f"data:image/jpeg;base64,{b}"}} for b in b64_frames]
    content.append({"type": "text", "text": QUICK_PROMPT.replace("{W}", f"{dur:.0f}")})
    body = {"model": model, "messages": [{"role": "user", "content": content}],
            "max_tokens": QUICK_MAX_NEW, "temperature": 0}
    if disable_thinking:
        body["thinking"] = {"type": "disabled"}   # 火山方舟思考模型开关；不支持的模型会忽略
    t0 = time.time()
    last_err = None
    for attempt in range(3):
        try:
            r = requests.post(f"{BASE_URL}/chat/completions", json=body, timeout=timeout,
                              headers={"Authorization": f"Bearer {API_KEY}"})
            r.raise_for_status()
            break
        except requests.exceptions.RequestException as e:
            last_err = e
            if attempt < 2:
                time.sleep(5 * (attempt + 1))
    else:
        raise last_err
    dt = time.time() - t0
    j = r.json()
    msg = j["choices"][0]["message"]
    text = (msg.get("content") or "")
    if not text and msg.get("reasoning_content"):
        text = "[仅思考无正文] " + msg["reasoning_content"][-120:]
    usage = j.get("usage", {})
    return text, dt, usage

def scan_video(video, model, max_workers=3):
    base = os.path.basename(video)
    total = video_duration(video)
    starts = window_starts(total)
    print(f"  📋 {base} {total:.1f}s → {len(starts)} 窗（{QUICK_FPS}fps×{QUICK_WIN_SEC:.0f}s，步长{QUICK_STRIDE}s）", flush=True)
    rows, hits = [], []
    t0 = time.time()
    def one(k):
        a = starts[k]
        dur = min(QUICK_WIN_SEC, total - a)
        try:
            frames = window_frames(video, a, dur)
            text, dt, usage = ask(model, frames, dur)
            return k, a, dur, text, dt, usage
        except Exception as e:
            return k, a, dur, f"[推理失败] {type(e).__name__}: {str(e)[:80]}", 0.0, {}
    with ThreadPoolExecutor(max_workers=max_workers) as ex:
        futs = {ex.submit(one, k): k for k in range(len(starts))}
        for fut in as_completed(futs):
            try:
                k, a, dur, text, dt, usage = fut.result()
            except Exception as e:
                k = futs[fut]; a = starts[k]
                text, dt, usage = f"[窗失败] {type(e).__name__}: {str(e)[:60]}", 0.0, {}
            hit = (not text.startswith("[推理失败]") and not text.startswith("[窗失败]")) and parse_verdict(text)
            if hit: hits.append((a, a + dur))
            rows.append({"窗起点": a, "判定": "有" if hit else ("失败" if text.startswith("[") else "无"),
                         "推理s": round(dt, 1),
                         "输出token": usage.get("completion_tokens"), "摘录": text.replace("\n", " ")[:60]})
            print(f"   窗{k:02d} [{a:5.1f}s] {'🚨有' if hit else ('‼️败' if text.startswith('[') else '·无')} ({dt:.1f}s) {text.replace(chr(10),' ')[:46]}", flush=True)
    rows.sort(key=lambda r: r["窗起点"])
    def merge(iv):
        out = []
        for a, b in sorted(iv):
            if out and a <= out[-1][1]: out[-1][1] = max(out[-1][1], b)
            else: out.append([a, b])
        return [(a, b) for a, b in out]
    intervals = merge(hits)
    summ = {"视频": base, "窗数": len(starts), "命中窗": len(hits),
            "检出区间": "; ".join(f"{a:.0f}-{b:.0f}" for a, b in intervals) or "-",
            "总耗时(min)": round((time.time() - t0) / 60, 1)}
    gt = VISUAL_GT.get(base)
    if gt:
        h = [any(not (de <= s or ds >= e) for ds, de in intervals) for s, e in gt]
        summ["GT召回"] = f"{sum(h)}/{len(gt)}"
        summ["GT全命中"] = all(h)
    return rows, summ

if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "smoke"
    tier = sys.argv[2] if len(sys.argv) > 2 else "fast"
    model = MODELS[tier]
    NAME_MAP = {  # 本地文件名 → Colab 上的 accident_* 名（cell 3 同款映射）
        "jilin_tonghua_rear_end.mp4": "accident_jilin.mp4",
        "van_lane_change_rear_end.mp4": "accident_van_lane.mp4",
        "highway_multicar_pileup.mp4": "accident_highway_pileup.mp4",
        "motorcycle_into_van.mp4": "accident_motorcycle.mp4",
        "car_into_truck_hood.mp4": "accident_truck_hood.mp4",
    }
    vmap = {acc: f"/Users/jameswang/Desktop/AIVIDEOTEST/videos/{raw}"
            for raw, acc in NAME_MAP.items()
            if os.path.exists(f"/Users/jameswang/Desktop/AIVIDEOTEST/videos/{raw}")}
    print(f"网关: {BASE_URL} | 模型: {model}")
    if mode == "smoke":   # 单窗冒烟：按目检 GT 自动取位（撞击前1s 至 撞击后1s）
        for name, note in [("accident_truck_hood.mp4", "阳性(撞击20.8-21.3s)"),
                           ("accident_jilin.mp4", "阴性(全片无事故)")]:
            v = vmap[name]
            g = VISUAL_GT.get(name, [(2.0, 4.0)])
            _s, _e = g[0]
            _a, _b = max(0.0, _s - 1.0), min(video_duration(v), _e + 1.0)
            fr = window_frames(v, _a, _b - _a)
            t, dt, u = ask(model, fr, _b - _a)
            verdict = parse_verdict(t)
            print(f"[{note} {name} {_a:.1f}-{_b:.1f}s] {dt:.1f}s | 判定: {'🚨有事故' if verdict else '无事故'}")
            print("  原文:", t.replace("\n", " ")[:200])
    elif mode == "video":  # 单视频全滑
        name = sys.argv[3]
        rows, summ = scan_video(vmap[name], model)
        print(json.dumps(summ, ensure_ascii=False))
    elif mode == "all":    # 全部 5 条（按视频落盘缓存，断点续跑）
        os.makedirs("val_cache", exist_ok=True)
        allsum = []
        for name, v in sorted(vmap.items()):
            cache = f"val_cache/{name}.{tier}.json"
            if os.path.exists(cache):
                summ = json.load(open(cache, encoding="utf-8"))
                print(f"\n⏭️ {name}（已有缓存，跳过）: 检出 {summ['检出区间']}")
                allsum.append(summ)
                continue
            print(f"\n🎬 {name}")
            _, summ = scan_video(v, model)
            json.dump(summ, open(cache, "w", encoding="utf-8"), ensure_ascii=False)
            allsum.append(summ)
        print("\n===== 汇总 =====")
        for s in allsum: print(json.dumps(s, ensure_ascii=False))
