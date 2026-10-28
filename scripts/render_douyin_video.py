#!/usr/bin/env python3
"""
Render 9:16 Vertical Douyin-style Viral Showcase Video (1080x1920) for Jiuwen Panoptes.
Uses Playwright Chromium to render ultra-crisp 9:16 vertical kinetic typography cards
and FFmpeg to composite LIVE dynamic AR-annotated video streams + Neural Sweet Female Master Audio!
"""

import os
import subprocess
from pathlib import Path
from playwright.sync_api import sync_playwright

FFMPEG = "/opt/homebrew/bin/ffmpeg" if os.path.exists("/opt/homebrew/bin/ffmpeg") else "ffmpeg"

VERTICAL_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<style>
  * { margin: 0; padding: 0; box-sizing: border-box; }
  body {
    width: 1080px; height: 1920px; overflow: hidden;
    background: radial-gradient(circle at 50% 20%, #102048 0%, #050914 65%, #020409 100%);
    font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif;
    color: #fff;
    position: relative;
  }
  .top-bar {
    position: absolute; top: 76px; left: 56px; right: 56px;
    display: flex; justify-content: space-between; align-items: center;
  }
  .topic-pill {
    background: #FFE600; color: #050811; font-size: 25px; font-weight: 900;
    padding: 10px 24px; border-radius: 30px;
    box-shadow: 0 0 28px rgba(255, 230, 0, 0.45);
  }
  .brand-pill {
    display: flex; align-items: center; gap: 12px;
    background: rgba(13, 22, 42, 0.85); border: 1.5px solid rgba(0, 240, 255, 0.45);
    padding: 8px 20px; border-radius: 30px; font-size: 22px; font-weight: 700; color: #00F0FF;
  }
  .headline-box {
    position: absolute; top: 170px; left: 56px; right: 56px;
  }
  .h-main {
    font-size: 66px; font-weight: 900; line-height: 1.14; letter-spacing: -1px;
    text-shadow: 0 8px 28px rgba(0,0,0,0.7);
  }
  .h-accent {
    font-size: 66px; font-weight: 900; line-height: 1.14; letter-spacing: -1px;
    color: #00F0FF; margin-top: 6px;
    text-shadow: 0 0 32px rgba(0, 240, 255, 0.45);
  }
  .h-accent.yellow { color: #FFE600; text-shadow: 0 0 32px rgba(255, 230, 0, 0.45); }
  .h-sub {
    font-size: 28px; color: #C2D0EC; margin-top: 18px; line-height: 1.45; font-weight: 600;
  }
  /* Video Stage Box: exact coordinates x=56, y=490, w=968, h=544 */
  .stage-box {
    position: absolute; top: 490px; left: 56px; width: 968px; height: 544px;
    border-radius: 26px; overflow: hidden;
    background: #060b18;
    border: 3px solid #00F0FF;
    box-shadow: 0 24px 60px rgba(0,0,0,0.8), 0 0 40px rgba(0, 240, 255, 0.28);
  }
  .stage-box img {
    width: 100%; height: 100%; object-fit: cover;
  }
  .stage-badge {
    position: absolute; top: 20px; left: 20px;
    background: rgba(255, 51, 102, 0.92); color: #fff;
    font-size: 24px; font-weight: 800; padding: 8px 20px; border-radius: 12px;
    box-shadow: 0 6px 20px rgba(0,0,0,0.5);
  }
  /* Lower Telemetry / Comparison Card: top=1070 */
  .telemetry-card {
    position: absolute; top: 1070px; left: 56px; width: 968px; height: 390px;
    background: rgba(12, 20, 38, 0.88);
    border: 2px solid rgba(255, 255, 255, 0.15);
    border-radius: 26px; padding: 32px 36px;
    display: flex; flex-direction: column; justify-content: space-between;
  }
  .t-header {
    display: flex; justify-content: space-between; align-items: center;
    font-size: 30px; font-weight: 900; color: #FFE600;
    border-bottom: 1.5px solid rgba(255,255,255,0.1); padding-bottom: 16px;
  }
  .t-tag {
    font-family: "SF Mono", Menlo, monospace; font-size: 20px;
    color: #00F0FF; background: rgba(0,240,255,0.14); padding: 4px 14px; border-radius: 8px;
  }
  .t-rows { display: flex; flex-direction: column; gap: 18px; }
  .t-row {
    display: flex; align-items: center; justify-content: space-between;
    font-size: 26px; font-weight: 700;
    background: rgba(255,255,255,0.04); padding: 14px 20px; border-radius: 14px;
    border-left: 6px solid #00F0FF;
  }
  .t-row.bad { border-left-color: #FF3366; color: #FFB3C6; }
  .t-row.good { border-left-color: #00FF88; color: #E2FFF0; }
  .t-val { font-family: "SF Mono", Menlo, monospace; font-weight: 900; color: #FFE600; }

  /* Douyin Kinetic Subtitle Area */
  .sub-box {
    position: absolute; top: 1500px; left: 40px; right: 40px; height: 260px;
    background: rgba(4, 8, 18, 0.92);
    border: 2px solid rgba(0, 240, 255, 0.38);
    border-radius: 24px; padding: 26px 34px;
    display: flex; flex-direction: column; justify-content: center; align-items: center;
    text-align: center; gap: 12px;
    box-shadow: 0 16px 40px rgba(0,0,0,0.75);
  }
  .sub-zh {
    font-size: 36px; font-weight: 900; line-height: 1.35; color: #FFFFFF;
  }
  .sub-zh span { color: #FFE600; }
  .sub-en {
    font-family: "SF Mono", Menlo, monospace; font-size: 20px; color: #00F0FF; line-height: 1.3;
  }
  .footer-bar {
    position: absolute; bottom: 52px; left: 56px; right: 56px;
    display: flex; justify-content: space-between; align-items: center;
    font-size: 24px; color: #8E9BB5; font-weight: 700;
  }
  .footer-bar .cta { color: #FFE600; }
</style>
</head>
<body>
  <div class="top-bar">
    <div class="topic-pill" id="el-topic">#AI大模型档位悖论</div>
    <div class="brand-pill">👁️ 九问百目 · Panoptes</div>
  </div>

  <div class="headline-box">
    <div class="h-main" id="el-h1">思考档位开最高</div>
    <div class="h-accent yellow" id="el-h2">AI 反而“想太多”？</div>
    <div class="h-sub" id="el-hsub">Opus 开 xhigh 比 high 只多 1.4 分，钱却贵 2.5 倍！</div>
  </div>

  <div class="stage-box">
    <img id="el-img" src="" alt="Stage">
    <div class="stage-badge" id="el-badge">❌ 传统大模型幻觉翻车</div>
  </div>

  <div class="telemetry-card">
    <div class="t-header">
      <span id="el-th">⚡ 思考档位悖论 vs 九问百目实测</span>
      <span class="t-tag" id="el-ttag">BENCHMARK 2026</span>
    </div>
    <div class="t-rows">
      <div class="t-row bad"><span id="el-r1-k">传统大模型全量硬扫 (xhigh)</span><span class="t-val" id="el-r1-v">成本 2.5x · 影子重叠误报</span></div>
      <div class="t-row"><span id="el-r2-k">九问百目 A0–A4 & P0–P6</span><span class="t-val" id="el-r2-v">L0 免费信号 0 Token 巡航</span></div>
      <div class="t-row good"><span id="el-r3-k">GrabCut 像素掩码接触确权</span><span class="t-val" id="el-r3-v">Gap = 0.0 px 零幻觉铁证</span></div>
    </div>
  </div>

  <div class="sub-box">
    <div class="sub-zh" id="el-sub-zh">给AI开最高思考档位，就能看懂监控里的突发事故吗？<span>恰恰相反！模型开得越贵，越容易想太多！</span></div>
    <div class="sub-en" id="el-sub-en">Cranking AI thinking to xhigh costs 2.5x more but hallucinates crashes from shadow overlaps!</div>
  </div>

  <div class="footer-bar">
    <span>@九问百目 · Jiuwen Panoptes 研发团队</span>
    <span class="cta">❤️ 点赞 · ⭐ 收藏 · ↗️ 转发硬核科技</span>
  </div>
</body>
</html>
"""

SLIDES_CONFIG = [
    {
        "topic": "#AI思考档位悖论 #硬核测评",
        "h1": "思考档位开最高",
        "h2": "AI 反而“想太多”？",
        "hsub": "xhigh 比 high 只多 1.4 分钱贵 2.5 倍！看监控更是满屏幻觉",
        "img": "assets/img/scene_jilin_rear_end.jpg",
        "badge": "❌ 传统大模型把影子重叠脑补成车祸",
        "th": "🧠 盲目堆砌思考档位 vs 实际工程收益",
        "ttag": "OVERTHINKING TRAP",
        "r1": ("纯大模型全量硬看 (xhigh)", "成本 2.5x · 收益仅 +1.4pt"),
        "r2": ("传统 2D 框 IoU 碰撞判定", "两车并排跟车频频误报"),
        "r3": ("九问百目 Panoptes 破局", "0 Token 巡航 + 0.0px 物理确权"),
        "zh": "给AI开最高思考档位，就能看懂突发事故吗？<span>恰恰相反！两车影子一叠就虚构惨烈车祸，多花两倍半的钱换来满屏幻觉！</span>",
        "en": "Cranking AI thinking to xhigh costs 2.5x more only to hallucinate crashes from shadow overlaps!"
    },
    {
        "topic": "#自适应路由 #零Token巡航",
        "h1": "终结盲目堆算力！",
        "h2": "A0–A4 × P0–P6 引擎",
        "hsub": "平时用免费运动信号全天候巡航，突变瞬间才唤醒高阶视觉",
        "img": "assets/real/ui_l0_radar.png",
        "badge": "⚡ L0 免费信号全片 100% 扫描 (0 Token)",
        "th": "⚙️ 九问百目六阶认知流水线实测",
        "ttag": "SPEC 011 & 001",
        "r1": ("P0 体检 & L0 免费运动信号", "全片 100% 覆盖 · 0 Token"),
        "r2": ("P1 滑窗初筛 & P2 Opsis 审问", "仅对 3% 突变窗口唤醒大模型"),
        "r3": ("012 有界深度推理控制器", "Locate/Observe/Link 3轮上限"),
        "zh": "九问百目彻底终结盲目堆算力！<span>独创A0到A4路由与P0到P6引擎，零Token全天候巡航，毫秒级突变精准唤醒！</span>",
        "en": "A0–A4 routing and P0–P6 pipeline scan 24/7 with zero-token motion signals, waking deep vision on demand."
    },
    {
        "topic": "#重叠不等于接触 #物理铁证",
        "h1": "框的重叠 ≠ 接触！",
        "h2": "像素掩码死磕 0.0px",
        "hsub": "D-FINE + ByteTrack 锁定轨迹，GrabCut 掩码测量真实物理间隙",
        "img": "assets/real/moto_contact_hud.jpg",
        "badge": "✅ 实测正样本：Gap=0.0px · 接触 1.75s",
        "th": "📐 008 确定性几何感知 vs 透视假碰撞",
        "ttag": "ZERO HALLUCINATION",
        "r1": ("摩托车—MPV 碰撞正样本", "Gap 0.0px · 接触 1.75s 确认"),
        "r2": ("白车超车硬负样本 (框重叠38%)", "实测 Gap 18.4px · 零误报排除"),
        "r3": ("P5 AR 标注 & P6 六章司法报告", "阴性对照 + 逐帧测量曲线可审计"),
        "zh": "框的重叠，绝不等于物理接触！<span>多目标时空轨迹追踪配合像素级掩码死磕间隙：Gap等于零像素、接触一秒七五，铁证如山！</span>",
        "en": "Bounding box overlap is NOT contact! GrabCut pixel-masks prove Gap=0.0px & 1.75s impact with zero hallucination."
    },
    {
        "topic": "#硬核实战Showcase #768维检索",
        "h1": "四大实战全开：",
        "h2": "巡检·台账·时空检索",
        "hsub": "抛洒物 7s · 逆行 20s · 371车流台账 · 768维星云秒级召回",
        "img": "assets/real/stats_hud.jpg",
        "badge": "📊 实测：371 车辆轨迹 / 132 驻车台账",
        "th": "🚀 全域产品矩阵真实吞吐与召回",
        "ttag": "FULL-STACK MATRIX",
        "r1": ("001 高速抛洒物 & 夜间逆行", "7s 极速锁定 / 20s 轨迹闭环"),
        "r2": ("013 交通流统计 (2fps × 3×3切片)", "371 轨迹 / 132 驻车零误差复现"),
        "r3": ("004/010 EmbeddingGemma-2", "768维文/图/视频 RRF 秒级检索"),
        "zh": "看硬核实战：<span>高速抛洒物七秒锁定；暗夜逆行二十秒闭环；三百七十一条车流轨迹毫秒入账；七百六十八维星云秒级召回！</span>",
        "en": "7s debris lock, 20s wrong-way, 371 trajectories & 132 stops ledgered, plus 768-D omnimodal search in seconds!"
    },
    {
        "topic": "#九问百目 #AI视频分析平台",
        "h1": "百目所视·纤毫毕现",
        "h2": "赋予镜头看懂世界的心智",
        "hsub": "不烧冤枉钱 · 不编假故事 · 全链路可寻、可审、可信",
        "img": "assets/real/ui_analysis.png",
        "badge": "🌟 九问百目 · Jiuwen Panoptes",
        "th": "🛡️ 工业级可信 AI 视频通用底座",
        "ttag": "PANOPTES V1.0",
        "r1": ("诚实降级原则 (Constitution)", "失败绝不冒充未检出 · 证据闭环"),
        "r2": ("多租户安全隔离 & 离线包交付", "SSRF防护 / 加密凭证 / 边缘协同"),
        "r3": ("全场景包即插即用 (Scenario Packs)", "高速 / 交管 / 园区 / 水位 / 统计"),
        "zh": "不烧冤枉钱，不编假故事。<span>全链路可寻、可审、可信。九问百目，赋予每一路摄像头看懂世界的心智！</span>",
        "en": "No wasted tokens. No fabricated stories. Jiuwen Panoptes: giving every lens the mind to understand our world!"
    }
]

def main():
    slides_dir = Path("web/showcase/assets/slides_douyin")
    slides_dir.mkdir(parents=True, exist_ok=True)
    out_video = Path("web/showcase/panoptes_douyin_vertical_60s.mp4")

    html_tmp = Path("web/showcase/_vertical_render_tmp.html")
    html_tmp.write_text(VERTICAL_HTML, encoding="utf-8")

    print("================================================================")
    print("📱 正在渲染 9:16 抖音爆款竖屏短视频 (1080x1920, 动态真视频画中画)...")
    print("================================================================")

    slide_paths = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 1080, "height": 1920}, device_scale_factor=1)
        page.goto(f"file://{html_tmp.resolve()}", wait_until="networkidle")

        for idx, cfg in enumerate(SLIDES_CONFIG, 1):
            page.evaluate("""(cfg) => {
                document.getElementById('el-topic').innerText = cfg.topic;
                document.getElementById('el-h1').innerText = cfg.h1;
                document.getElementById('el-h2').innerText = cfg.h2;
                document.getElementById('el-hsub').innerText = cfg.hsub;
                document.getElementById('el-img').src = cfg.img;
                document.getElementById('el-badge').innerText = cfg.badge;
                document.getElementById('el-th').innerText = cfg.th;
                document.getElementById('el-ttag').innerText = cfg.ttag;
                document.getElementById('el-r1-k').innerText = cfg.r1[0];
                document.getElementById('el-r1-v').innerText = cfg.r1[1];
                document.getElementById('el-r2-k').innerText = cfg.r2[0];
                document.getElementById('el-r2-v').innerText = cfg.r2[1];
                document.getElementById('el-r3-k').innerText = cfg.r3[0];
                document.getElementById('el-r3-v').innerText = cfg.r3[1];
                document.getElementById('el-sub-zh').innerHTML = cfg.zh;
                document.getElementById('el-sub-en').innerText = cfg.en;
            }""", cfg)
            page.wait_for_timeout(350)
            out_s = slides_dir / f"dy_s{idx}.png"
            page.screenshot(path=str(out_s))
            slide_paths.append(out_s)
            print(f"  ✓ Captured 9:16 Vertical Slide {idx}: {out_s.name}")
        browser.close()

    html_tmp.unlink(missing_ok=True)

    # Exact durations matching master_audio.mp3 (13.50, 13.30, 12.07, 14.45, 7.97)
    durations = [13.50, 13.30, 12.07, 14.45, 7.97]
    live_vids = [
        None,
        None,
        Path("web/showcase/assets/real/clip_moto.mp4"),
        Path("web/showcase/assets/real/clip_stats.mp4"),
        Path("web/showcase/assets/real/clip_debris.mp4"),
    ]
    clips = []

    for i, (slide, dur, lvid) in enumerate(zip(slide_paths, durations, live_vids, strict=False), 1):
        c_path = slides_dir / f"clip_dy{i}.mp4"
        if lvid and lvid.exists():
            # Overlay live video inside stage-box (x=59, y=493, w=962, h=538)
            subprocess.run([
                FFMPEG, "-y",
                "-loop", "1", "-t", str(dur), "-i", str(slide),
                "-stream_loop", "-1", "-t", str(dur), "-i", str(lvid),
                "-filter_complex",
                "[1:v]scale=962:538:force_original_aspect_ratio=increase,crop=962:538[vid];"
                "[0:v][vid]overlay=59:493:shortest=1,fps=30[out]",
                "-map", "[out]",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "fast", "-crf", "20",
                str(c_path)
            ], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        else:
            subprocess.run([
                FFMPEG, "-y", "-loop", "1", "-i", str(slide),
                "-t", str(dur),
                "-vf", "scale=1080:1920,fps=30",
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "fast", "-crf", "20",
                str(c_path)
            ], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        clips.append(c_path)

    concat_file = slides_dir / "concat.txt"
    with open(concat_file, "w", encoding="utf-8") as f:
        for c in clips:
            f.write(f"file '{c.name}'\n")

    temp_video = slides_dir / "temp_vertical_silent.mp4"
    subprocess.run([
        FFMPEG, "-y", "-f", "concat", "-safe", "0",
        "-i", str(concat_file), "-c", "copy", str(temp_video)
    ], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    master_audio = Path("web/showcase/assets/audio/master_audio.mp3")
    subprocess.run([
        FFMPEG, "-y",
        "-i", str(temp_video),
        "-i", str(master_audio),
        "-c:v", "copy",
        "-c:a", "aac", "-b:a", "192k",
        "-shortest",
        str(out_video)
    ], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    print(f"\n🎉 抖音爆款 9:16 竖屏短视频生成成功: {out_video.resolve()}")

if __name__ == "__main__":
    main()
