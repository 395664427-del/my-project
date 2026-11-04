#!/usr/bin/env python3
"""数据集抓取器（研发验证集 · dev tier）。

设计边界
--------
1. **许可证闸门**：`usage_tier=dev` 的数据集默认需要显式 `--accept-research-only`；
   `usage_tier=acceptance` 的数据集必须自带商业授权，本脚本不提供下载。
2. **落盘位置**：统一放 `var/datasets/<name>/`（`var/*` 已在 .gitignore，不入仓）。
3. **可复现**：每个数据集下载完成后写 `SOURCE.json`（URL/许可证/文件/大小/sha256/时间），
   并把结果追加到 `var/datasets/registry.local.jsonl`。
4. **断点续传**：用 `curl -C -`；先下 `.part` 再原子改名，失败不留半截文件。

用法
----
    python scripts/fetch_datasets.py --list
    python scripts/fetch_datasets.py --get ucf_crime_min --accept-research-only
    python scripts/fetch_datasets.py --verify ucf_crime_min
    python scripts/fetch_datasets.py --get rwf_2000 --accept-research-only --files RWF-2000.tar.gz

注意
----
镜像站（如 HuggingFace）标注的 license **不等于**原始数据集的许可。
UCF-Crime / RWF-2000 / XD-Violence 等的原始条款均为**研究用途**；商用前必须替换为自有数据。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DATA_ROOT = REPO / "var" / "datasets"

#: 数据集注册表。只登记**已知可直连**的来源；需要注册/申请的一律写清，不假装能下。
REGISTRY: dict[str, dict] = {
    "ucf_crime_min": {
        "title": "UCF-Crime 子集（Anomaly Part-1 + Normal + 时序标注）",
        "base": "https://huggingface.co/datasets/jinmang2/ucf_crime/resolve/main/",
        "files": [
            "UCF_Crimes-Train-Test-Split/Temporal_Anomaly_Annotation_for_Testing_Videos.txt",
            "UCF_Crimes-Train-Test-Split/Anomaly_Detection_splits/Anomaly_Test.txt",
            "UCF_Crimes-Train-Test-Split/Anomaly_Detection_splits/Anomaly_Train.txt",
            "UCF_Crimes-Train-Test-Split/Action_Recognition_splits/ClassIDs.txt",
            "Normal_Videos_for_Event_Recognition.zip",
            "Anomaly-Videos-Part-1.zip",
        ],
        "size_hint_gb": 7.4,
        "license_original": "research-only（UCF CRCV，视频源自 YouTube）",
        "license_mirror": "cc0-1.0（镜像标签，不等于原始许可）",
        "usage_tier": "dev",
        "scenarios": ["暴力/袭击", "抢劫/入室", "纵火", "交通事故", "打斗", "正常（硬负样本）"],
        "why": "真实监控长视频 + 13 类异常 + 时序标注，是当前最贴近我们「事件级定位」的公开数据",
        "notes": "完整集 30GB+；先取 Part-1 与 Normal 验证管线",
    },
    "ucf_crime_all": {
        "title": "UCF-Crime 全集（4 个 Anomaly 分卷 + 全部 Normal + 标注）",
        "base": "https://huggingface.co/datasets/jinmang2/ucf_crime/resolve/main/",
        "files": [
            "Anomaly-Videos-Part-1.zip",
            "Anomaly-Videos-Part-2.zip",
            "Anomaly-Videos-Part-3.zip",
            "Anomaly-Videos-Part-4.zip",
            "Normal_Videos_for_Event_Recognition.zip",
            "Testing_Normal_Videos.zip",
            "Training-Normal-Videos-Part-1.zip",
            "Training-Normal-Videos-Part-2.zip",
            "UCF_Crimes-Train-Test-Split/Temporal_Anomaly_Annotation_for_Testing_Videos.txt",
        ],
        "size_hint_gb": 32.0,
        "license_original": "research-only（UCF CRCV）",
        "license_mirror": "cc0-1.0（镜像标签）",
        "usage_tier": "dev",
        "scenarios": ["13 类异常（虐待/逮捕/纵火/袭击/事故/入室/爆炸/打斗/抢劫/射击/偷窃/入店行窃/破坏）"],
        "why": "全量用于事件定位与硬负样本",
        "notes": "≈30GB；确认磁盘后再跑",
    },
    "rwf_2000": {
        "title": "RWF-2000（真实打架视频）",
        "base": "https://huggingface.co/datasets/DanJoshua/RWF-2000/resolve/main/",
        "files": ["RWF-2000.tar.gz"],
        "size_hint_gb": 12.3,
        "license_original": "research-only（RWF-2000 论文，视频源自 YouTube）",
        "license_mirror": "mit（镜像标签）",
        "usage_tier": "dev",
        "scenarios": ["打架/暴力（视频级）"],
        "why": "暴力候选生成器的训练/验证；注意它是剪辑过的 5s 片段，不是监控原片",
        "notes": "大文件；建议先用 UCF-Crime 的 fight 子集起步",
    },
    "fire_smoke_hf": {
        "title": "FireSmokeDataset（YOLO 格式烟火图像）",
        "base": "https://huggingface.co/datasets/Vertex-Test/FireSmokeDataset/resolve/main/",
        "files": ["Data/data.yaml"],  # 目录型数据集：用 --hf-dir 批量拉取
        "size_hint_gb": 2.0,
        "license_original": "未核实（原始来源不明）",
        "license_mirror": "apache-2.0（镜像标签）",
        "usage_tier": "dev",
        "scenarios": ["火焰", "烟雾"],
        "why": "烟火专用小模型的预训练起点",
        "notes": "图像集（非视频）；用 HF 的 git-lfs 或 snapshot 下载更合适",
    },
    "shanghaitech_crowd": {
        "title": "ShanghaiTech 人群计数（parquet 版）",
        "base": "https://huggingface.co/datasets/KTAEHWA/shanghaitech-crowd-counting/resolve/main/",
        "files": [
            "data/part_A_train_data-00000-of-00001-8a80117b7b1f0859.parquet",
            "data/part_A_test_data-00000-of-00001-c5e0a32674388d67.parquet",
        ],
        "size_hint_gb": 1.0,
        "license_original": "research-only（ShanghaiTech）",
        "license_mirror": "unknown",
        "usage_tier": "dev",
        "scenarios": ["人群计数/密度"],
        "why": "密度估计与拥挤度分级的基线",
        "notes": "parquet 需要 pandas/pyarrow；只用于算法验证",
    },
    "mot17": {
        "title": "MOT17（单镜多目标跟踪）",
        "base": "https://motchallenge.net/data/",
        "files": ["MOT17.zip"],
        "size_hint_gb": 6.0,
        "license_original": "CC BY-NC-SA 3.0（**非商用**）",
        "license_mirror": "",
        "usage_tier": "dev",
        "scenarios": ["行人跟踪", "ID 稳定性"],
        "why": "跟踪器调参与 IDF1/HOTA 基线",
        "notes": "2026 年 MOTChallenge 官网已下线，档案仍可下载；许可明确非商用",
    },
    "virat": {
        "title": "VIRAT 视频数据集（园区/停车场/道路事件）",
        "base": "https://viratdata.org/",
        "files": [],
        "size_hint_gb": 40.0,
        "license_original": "research-only（需在官网同意条款后下载）",
        "license_mirror": "",
        "usage_tier": "dev",
        "scenarios": ["周界闯入", "异常停车", "人员活动", "车辆活动"],
        "why": "最接近「固定机位 + 园区/道路」的公开数据",
        "notes": "需注册/同意条款，脚本不自动下；下载后放 var/datasets/virat/",
    },
    "ur_fall": {
        "title": "UR Fall Detection Dataset",
        "base": "",
        "files": [],
        "size_hint_gb": 1.0,
        "license_original": "research-only（University of Rzeszow）",
        "license_mirror": "",
        "usage_tier": "dev",
        "scenarios": ["跌倒"],
        "why": "跌倒原语的候选验证",
        "notes": "官网直链已变更（本次 404）；需在 http://fenix.ur.edu.pl/~mkepski/ds/uf.html 申请/下载",
    },
}

CURL = ["curl", "-L", "--fail", "--retry", "3", "--retry-delay", "2", "-C", "-", "--progress-bar"]


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _human(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024:
            return f"{n:.1f}{unit}"
        n /= 1024
    return f"{n:.1f}PB"


def cmd_list() -> int:
    print(f"{'name':<22}{'tier':<6}{'size':>8}  title")
    for name, spec in REGISTRY.items():
        print(f"{name:<22}{spec['usage_tier']:<6}{spec['size_hint_gb']:>6.1f}GB  {spec['title']}")
    print("\n提示：`--get <name> --accept-research-only` 才会真正下载（dev tier）。")
    return 0


def cmd_get(name: str, only: list[str] | None, accept: bool) -> int:
    spec = REGISTRY.get(name)
    if not spec:
        print(f"✘ 未知数据集：{name}；用 --list 查看", file=sys.stderr)
        return 2
    if spec["usage_tier"] == "dev" and not accept:
        print("✘ 该数据集是 research-only（dev tier）。确认用途仅限内部研发验证后，"
              "加 --accept-research-only 再执行。", file=sys.stderr)
        return 3
    if not spec.get("base"):
        print(f"✘ {name} 不能自动下载：{spec.get('notes','')}", file=sys.stderr)
        return 4

    target = DATA_ROOT / name
    target.mkdir(parents=True, exist_ok=True)
    files = only or spec["files"]
    if not files:
        print(f"✘ {name} 没有登记可直连文件；{spec.get('notes','')}", file=sys.stderr)
        return 4

    records = []
    for rel in files:
        url = spec["base"] + rel
        dest = target / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        if dest.exists():
            print(f"✔ 已存在，跳过：{rel}（{_human(dest.stat().st_size)}）")
        else:
            part = dest.with_suffix(dest.suffix + ".part")
            print(f"↓ {url}")
            rc = subprocess.call(CURL + ["-o", str(part), url])
            if rc != 0:
                print(f"✘ 下载失败：{rel}（退出码 {rc}）", file=sys.stderr)
                return 5
            part.replace(dest)
        records.append({
            "path": rel,
            "bytes": dest.stat().st_size,
            "sha256": _sha256(dest),
        })

    source = {
        "dataset": name,
        "title": spec["title"],
        "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "base_url": spec["base"],
        "license_original": spec["license_original"],
        "license_mirror": spec["license_mirror"],
        "usage_tier": spec["usage_tier"],
        "usage_note": "仅限内部研发验证（dev set）；不得作为产品验收或对外精度宣称的依据",
        "scenarios": spec["scenarios"],
        "files": records,
        "total_bytes": sum(r["bytes"] for r in records),
    }
    (target / "SOURCE.json").write_text(json.dumps(source, ensure_ascii=False, indent=2),
                                        encoding="utf-8")
    with (DATA_ROOT / "registry.local.jsonl").open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({k: source[k] for k in ("dataset", "fetched_at", "total_bytes")},
                            ensure_ascii=False) + "\n")
    print(f"\n✔ 完成：{name}  共 {_human(source['total_bytes'])}  清单 → {target/'SOURCE.json'}")
    return 0


def cmd_verify(name: str) -> int:
    target = DATA_ROOT / name
    src = target / "SOURCE.json"
    if not src.exists():
        print(f"✘ 没有 {src}；先 --get", file=sys.stderr)
        return 2
    data = json.loads(src.read_text(encoding="utf-8"))
    bad = 0
    for rec in data["files"]:
        p = target / rec["path"]
        if not p.exists():
            print(f"✘ 缺失：{rec['path']}")
            bad += 1
            continue
        digest = _sha256(p)
        ok = digest == rec["sha256"]
        print(f"{'✔' if ok else '✘'} {rec['path']}  {_human(p.stat().st_size)}")
        bad += 0 if ok else 1
    print(f"\n{'全部一致' if bad == 0 else f'{bad} 项异常'}")
    return 0 if bad == 0 else 6


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="研发数据集抓取（dev tier）")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--get", metavar="NAME")
    ap.add_argument("--verify", metavar="NAME")
    ap.add_argument("--files", nargs="*", help="只取指定文件（相对路径）")
    ap.add_argument("--accept-research-only", action="store_true",
                    help="确认仅用于内部研发验证（research-only 数据集必需）")
    args = ap.parse_args(argv)
    if args.list:
        return cmd_list()
    if args.get:
        return cmd_get(args.get, args.files, args.accept_research_only)
    if args.verify:
        return cmd_verify(args.verify)
    ap.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
