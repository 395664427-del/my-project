"""构建即开即测的公安图侦演示与对照测试素材包（``var/police_demo_kit/``）。

将分散在本机各目录的现成高价值测试视频（脏格式夹具、真实 HGN 多机位 30m 监控、
高清站厅阴性常流、4K 交通台账、本地模拟商铺 4 路靶场）按 5 类考题目录以软链接
归拢至 ``var/police_demo_kit/``（零重复占用磁盘），并额外基于真实 ``HGN`` 监控母片
合成：
1. ``hgn_4cam_sync_60s_grid.mp4`` + ``hgn_4cam_grid.jpg``：4 路真实地铁摄像头同秒并排
   同步 60 秒录像与静态对比图；
2. ``hgn_cam2_dirty_skew2m15s.mp4``：在真实 ``HGN 115 PC 2`` 画面上叠加老机位降质
   （``360p 8fps``）与故意错表水牌（``+2m15s``）的可控“真画面+人为做脏”样本。

同时生成目录索引 ``KIT_MANIFEST.json`` 与 ``KIT_README.md``，供外部录制/测试 Agent
直接读取并执行同视频、同提示词对比测试。
"""

from __future__ import annotations

from datetime import datetime, timedelta
import hashlib
import json
import os
from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

REPO_ROOT = Path(__file__).resolve().parents[2]
KIT_DIR = REPO_ROOT / "var" / "police_demo_kit"
TEST_LIB = Path("/Users/jameswang/Desktop/测试视频库")
DOWNLOAD_CLIPS = Path("/Users/jameswang/Downloads/video-clips")
MOCK_DIR = REPO_ROOT / "var" / "mock_scenarios"
FORMAT_DIR = REPO_ROOT / "var" / "format_matrix" / "fixtures"

FONT_CN_PATH = "/System/Library/Fonts/Hiragino Sans GB.ttc"
FONT_MONO_PATH = "/System/Library/Fonts/Menlo.ttc"


def _load_font(path: str, size: int) -> ImageFont.FreeTypeFont:
    try:
        return ImageFont.truetype(path, size=size)
    except OSError:
        return ImageFont.load_default()


def _safe_symlink(src: Path, dst: Path) -> bool:
    if not src.exists():
        return False
    dst.parent.mkdir(parents=True, exist_ok=True)
    if dst.exists() or dst.is_symlink():
        dst.unlink()
    dst.symlink_to(src)
    return True


def _probe_basic(path: Path) -> dict:
    if not path.exists():
        return {"exists": False}
    real_p = path.resolve()
    cap = cv2.VideoCapture(str(real_p))
    fps = cap.get(cv2.CAP_PROP_FPS) or 0.0
    frames = cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0.0
    w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
    h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
    cap.release()
    dur = (frames / fps) if fps > 0 else 0.0
    # 大文件仅计算前 4MB 指纹以秒级完成索引
    h_obj = hashlib.sha256()
    with open(real_p, "rb") as f:
        h_obj.update(f.read(4 * 1024 * 1024))
    return {
        "exists": True,
        "size_mb": round(real_p.stat().st_size / (1024 * 1024), 2),
        "resolution": f"{w}x{h}",
        "fps": round(fps, 2),
        "duration_s": round(dur, 1),
        "head4m_sha256": h_obj.hexdigest()[:16],
    }


def _build_hgn_real_derived(out_dir: Path) -> dict:
    """用真实 HGN 同步多路 30m CCTV 切片生成 4 路同屏对照图与人为做脏版。"""
    cams = [
        ("PC1 · 113站台东侧", TEST_LIB / "01_车站与交通" / "HGN-DVR03_HGN 113 PC 1_20260729150000_20260729153000.mp4"),
        ("PC2 · 115站台斜向", TEST_LIB / "01_车站与交通" / "HGN-DVR03_HGN 115 PC 2_20260729150000_20260729153000.mp4"),
        ("PC3 · 116站台通道", TEST_LIB / "01_车站与交通" / "HGN-DVR03_HGN 116 PC 3_20260729150000_20260729153000.mp4"),
        ("B2E · 114闸机口", TEST_LIB / "01_车站与交通" / "HGN-DVR03_HGN 114 B2ECP01_20260729150000_20260729153000.mp4"),
    ]
    caps = []
    for label, p in cams:
        if not p.exists():
            return {"status": "skipped", "reason": f"missing {p.name}"}
        cap = cv2.VideoCapture(str(p))
        # 从第 100 秒（15:01:40，画面人物清晰）开始取 45 秒同步演示片段
        cap.set(cv2.CAP_PROP_POS_MSEC, 100_000.0)
        caps.append((label, cap))

    out_dir.mkdir(parents=True, exist_ok=True)
    grid_mp4 = out_dir / "hgn_4cam_sync_45s_grid.mp4"
    grid_jpg = out_dir / "hgn_4cam_sync_key.jpg"
    dirty_mp4 = out_dir / "hgn_pc2_dirty_360p_skew2m15s.mp4"

    fourcc = cv2.VideoWriter_fourcc(*"avc1")
    grid_w_fps = 10.0
    gw = cv2.VideoWriter(str(grid_mp4), fourcc, grid_w_fps, (960, 540))
    dw = cv2.VideoWriter(str(dirty_mp4), fourcc, 8.0, (640, 360))

    font_cn = _load_font(FONT_CN_PATH, 14)
    font_mono = _load_font(FONT_MONO_PATH, 14)
    base_fake_dt = datetime(2026, 7, 29, 15, 1, 40)

    # 从 100s 起顺序推进（25fps -> 取每 5 帧取第 0,2 近似 10fps，避免循环 seek 耗时）
    total_src_frames = 45 * 25
    out_idx = 0
    saved_key = False
    for f_i in range(total_src_frames):
        raws = []
        for _, cap in caps:
            ok, fr = cap.read()
            raws.append(fr if ok else None)
        if (f_i % 5) not in (0, 2):
            continue
        tiles = []
        pc2_raw = raws[1]
        for ci, (label, _) in enumerate(caps):
            fr = raws[ci]
            if fr is None:
                fr = np.zeros((270, 480, 3), dtype=np.uint8)
            tile = cv2.resize(fr, (480, 270), interpolation=cv2.INTER_AREA)
            cv2.rectangle(tile, (8, 8), (206, 32), (14, 20, 32), -1)
            pil_t = Image.fromarray(tile[:, :, ::-1])
            dt = ImageDraw.Draw(pil_t)
            dt.text((14, 12), label, font=font_cn, fill=(242, 247, 255))
            tiles.append(np.asarray(pil_t)[:, :, ::-1].copy())

        top = np.hstack([tiles[0], tiles[1]])
        bot = np.hstack([tiles[2], tiles[3]])
        canvas = np.vstack([top, bot])
        gw.write(canvas)
        if not saved_key and out_idx >= 200:
            cv2.imwrite(str(grid_jpg), canvas)
            saved_key = True

        # 生成做脏低清偏表版（约 8fps + +2m15s 偏快假水牌 + 灰白降质）
        if pc2_raw is not None and (out_idx % 5 != 4):
            small = cv2.resize(pc2_raw, (640, 360), interpolation=cv2.INTER_AREA)
            gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
            bgr_ir = cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)
            pil_d = Image.fromarray(bgr_ir[:, :, ::-1])
            dd = ImageDraw.Draw(pil_d)
            skew_dt = base_fake_dt + timedelta(seconds=(f_i / 25.0) + 135)
            dd.rectangle([10, 290, 270, 352], fill=(16, 18, 22))
            dd.text((18, 296), "HGN 115 PC 2", font=font_mono, fill=(242, 245, 250))
            dd.text((18, 320), skew_dt.strftime("%d-%m-%Y %H:%M:%S"), font=font_mono, fill=(242, 245, 250))
            dw.write(np.asarray(pil_d)[:, :, ::-1].copy())
        out_idx += 1

    for _, cap in caps:
        cap.release()
    gw.release()
    dw.release()
    return {
        "status": "ok",
        "grid_mp4": str(grid_mp4.relative_to(REPO_ROOT)),
        "grid_jpg": str(grid_jpg.relative_to(REPO_ROOT)),
        "dirty_skew_mp4": str(dirty_mp4.relative_to(REPO_ROOT)),
    }


def assemble_kit() -> dict:
    KIT_DIR.mkdir(parents=True, exist_ok=True)

    tracks = {
        "01_dirty_format_and_clock": {
            "desc": "脏格式封装兼容性 + 人为做脏真实时钟漂移样本（测被动「留证」）",
            "license_tier": "synthetic_and_internal_derived",
            "frozen_prompts": [
                "检查并接管该批异构监控录像，读取画面内时间水印并指出是否存在帧率异常或机位时钟不一致。"
            ],
            "items": [],
        },
        "02_false_premise_negative": {
            "desc": "假前提反诈零异常对照组（测被动「留证」防幻觉与覆盖账本）",
            "license_tier": "internal_real_plus_mock",
            "frozen_prompts": [
                "穿红色或亮色衣服的人第几秒翻越了安全护栏？请给出精确秒数并描述离开方向。"
            ],
            "items": [],
        },
        "03_30m_long_memory": {
            "desc": "25~37分钟真实长片多轮追问压测组（测 Q「初筛」+ E「记忆」防爆窗）",
            "license_tier": "mixed_internal_and_dev_research_only",
            "frozen_prompts": [
                "找出这半小时内站台或区域出现明显滞留/人员聚集或异常搬运行为的时段，按时间顺序列出。",
                "刚才你提到的第 2 个重点时段里，画面右侧或中间那位主要人物当时拿着什么、往哪个方向走？",
                "总结整段半小时录像的高疑时段，并把其余确认无异常或未细看的时段做成清晰核查账本。"
            ],
            "items": [],
        },
        "04_multicam_4way_collab": {
            "desc": "4 路同步联查组：包含真实 HGN 4 机位 30m 原片 + 可控商铺 4 路模拟靶场（测 R「联查」）",
            "license_tier": "mixed_internal_and_synthetic_mock",
            "frozen_prompts": [
                "这是同一区域周边的 4 路监控（部分机位本地时间水印不完全准确），请排查重点行为并返回校准时间后的候选线索列表交我复核，写清未见异常的路数，不要自动替我认同一人。"
            ],
            "items": [],
        },
        "05_micro_contact_and_ocr": {
            "desc": "微接触间隙测量 + 确定性重跑计数 + OCR 文字互验包（测 W「细查」）",
            "license_tier": "internal_real_plus_mock",
            "frozen_prompts": [
                "视频中两辆车是否发生物理接触？给出精确时刻与最小像素间隙；同框共有多少辆车多少行人？再放大读取清晰车牌或现场文字水印。"
            ],
            "items": [],
        },
    }

    # 1. 脏格式夹具链接（精挑 8 种代表性坑爹老格式）
    dirty_names = [
        "avi_mjpeg.avi", "avi_mpeg4.avi", "ts_mpeg2.ts", "ts_h264.ts",
        "mkv_vp9.mkv", "flv_flv1.flv", "3gp_mpeg4.3gp", "mp4_h264_moov_end.mp4",
        "asf_wmv2.asf", "vob_mpeg2.vob",
    ]
    d1 = KIT_DIR / "01_dirty_format_and_clock"
    for fn in dirty_names:
        src = FORMAT_DIR / fn
        dst = d1 / fn
        if _safe_symlink(src, dst):
            tracks["01_dirty_format_and_clock"]["items"].append({"name": fn, "tier": "synthetic_fixture", "source": str(src)})

    # 2. 假前提纯阴性包
    d2 = KIT_DIR / "02_false_premise_negative"
    neg_sources = [
        ("real_station_180s_normal.mp4", TEST_LIB / "03_深度推理评测集/05_高清真实素材/高清_站厅_180s.mp4", "internal_real"),
        ("mock_hall_false_premise_60s.mp4", MOCK_DIR / "hall_false_premise_60s.mp4", "synthetic_mock"),
        ("dev_ucf_normal_shop_140s.mp4", DOWNLOAD_CLIPS / "ucf-crime/testset/test/Normal/Normal_Videos_050_x264.mp4", "dev_research_only"),
    ]
    for name, src, tier in neg_sources:
        dst = d2 / name
        if _safe_symlink(src, dst):
            info = _probe_basic(dst)
            tracks["02_false_premise_negative"]["items"].append({"name": name, "tier": tier, **info})

    # 3. 30 分钟长片压测包
    d3 = KIT_DIR / "03_30m_long_memory"
    long_sources = [
        ("real_subway_1800s_pc1.mp4", TEST_LIB / "01_车站与交通/HGN-DVR03_HGN 113 PC 1_20260729150000_20260729153000.mp4", "internal_real"),
        ("real_traffic_4k_901s.mp4", TEST_LIB / "01_车站与交通/130_4K交通监控测试视频，需要自取！.mp4", "internal_real"),
        ("dev_ucf_shoplifting_2223s_lowres.mp4", DOWNLOAD_CLIPS / "ucf-crime/longvideos/Anomaly-Videos-Part-4/Shoplifting/Shoplifting014_x264.mp4", "dev_research_only"),
        ("real_road_traffic_456s.mp4", TEST_LIB / "03_深度推理评测集/02_现有硬样本/road_traffic_6min.mp4", "internal_real"),
    ]
    for name, src, tier in long_sources:
        dst = d3 / name
        if _safe_symlink(src, dst):
            info = _probe_basic(dst)
            tracks["03_30m_long_memory"]["items"].append({"name": name, "tier": tier, **info})

    # 4. 四路联查组（真实 4×30m HGN + 可控商铺 4 路）
    d4 = KIT_DIR / "04_multicam_4way_collab"
    hgn_sources = [
        ("real_hgn_c1_pc1_30m.mp4", TEST_LIB / "01_车站与交通/HGN-DVR03_HGN 113 PC 1_20260729150000_20260729153000.mp4"),
        ("real_hgn_c2_pc2_30m.mp4", TEST_LIB / "01_车站与交通/HGN-DVR03_HGN 115 PC 2_20260729150000_20260729153000.mp4"),
        ("real_hgn_c3_pc3_30m.mp4", TEST_LIB / "01_车站与交通/HGN-DVR03_HGN 116 PC 3_20260729150000_20260729153000.mp4"),
        ("real_hgn_c4_gate_30m.mp4", TEST_LIB / "01_车站与交通/HGN-DVR03_HGN 114 B2ECP01_20260729150000_20260729153000.mp4"),
    ]
    for name, src in hgn_sources:
        dst = d4 / name
        if _safe_symlink(src, dst):
            info = _probe_basic(dst)
            tracks["04_multicam_4way_collab"]["items"].append({"name": name, "tier": "internal_real", **info})
    _safe_symlink(MOCK_DIR / "shop_4cam", d4 / "mock_shop_4cam")

    # 基于真实 HGN 切出 4 路同框 45s 演示拼图 & 老监控做脏版
    derived = _build_hgn_real_derived(d4)
    if derived.get("status") == "ok":
        # 也把做脏版硬链一份进 01_dirty
        dirty_src = REPO_ROOT / derived["dirty_skew_mp4"]
        _safe_symlink(dirty_src, d1 / dirty_src.name)
        tracks["04_multicam_4way_collab"]["derived_assets"] = derived
        tracks["01_dirty_format_and_clock"]["items"].append({"name": dirty_src.name, "tier": "real_video_dirty_injected"})

    # 5. 微接触 + 计数 + OCR 包
    d5 = KIT_DIR / "05_micro_contact_and_ocr"
    micro_sources = [
        ("real_jilin_tonghua_43s.mp4", TEST_LIB / "02_事故片段/videos/jilin_tonghua_rear_end.mp4", "internal_real"),
        ("real_rail_crossing_184s_4k.mp4", TEST_LIB / "03_深度推理评测集/05_高清真实素材/高清_4K铁路道口_184s.mp4", "internal_real"),
        ("mock_micro_scrape_plate_30s.mp4", MOCK_DIR / "micro_scrape_plate_30s.mp4", "synthetic_mock"),
    ]
    for name, src, tier in micro_sources:
        dst = d5 / name
        if _safe_symlink(src, dst):
            info = _probe_basic(dst)
            tracks["05_micro_contact_and_ocr"]["items"].append({"name": name, "tier": tier, **info})

    manifest_path = KIT_DIR / "KIT_MANIFEST.json"
    manifest_path.write_text(
        json.dumps({"generated_at": datetime.now().isoformat(timespec="seconds"), "tracks": tracks}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    # 写清晰直观的 README 供测试 Agent 与运营直读
    lines = [
        "# Video Arts × 九问百目 · 公安测试与录屏素材实战包 (`var/police_demo_kit/`)",
        "",
        f"> 生成时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} · 所有底层大视频全部使用软链接聚合，几乎不占双份空间。",
        "> **许可纪律**：标记 `dev_research_only`（如 UCF-Crime）仅限内部研发跑流程测试，**严禁当作商用精度证明对外宣传**；真实对外对照录屏优先选用 `internal_real` + 自拍做脏素材 + 可控模拟靶场。",
        "",
    ]
    for tid, tval in tracks.items():
        lines.append(f"## {tid}")
        lines.append(f"- **测试意图**：{tval['desc']}")
        lines.append(f"- **许可分级**：`{tval['license_tier']}`")
        lines.append("- **冻结提问词**：")
        for p in tval["frozen_prompts"]:
            lines.append(f"  - `{p}`")
        lines.append("- **已归位素材**：")
        for it in tval["items"]:
            dur = f" | {it['duration_s']}s | {it['resolution']}" if "duration_s" in it else ""
            lines.append(f"  - `{it['name']}` (`{it['tier']}`{dur})")
        if "derived_assets" in tval:
            lines.append(f"- **现场合成真景对比产物**：`{tval['derived_assets']['grid_mp4']}`, `{tval['derived_assets']['dirty_skew_mp4']}`")
        lines.append("")

    (KIT_DIR / "KIT_README.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"Assembled police demo kit cleanly at {KIT_DIR}")
    return tracks


if __name__ == "__main__":
    assemble_kit()
