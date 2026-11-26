#!/usr/bin/env python3
"""给 var/demo_corpus 入库的演示视频补可读的中英场景标签（本地演示库）。

只改演示数据：`videos.name` 与对应索引记录的 `title_zh/title_en/text_norm`，
不动任务产物、其他用户数据或向量。中文标签让词法检索也能命中场景（例如「火车站」），
不必只依赖 SigLIP 的跨语言视觉相似度。
"""

from __future__ import annotations

import argparse
import re
import sqlite3
import sys
from pathlib import Path

LABELS: dict[str, tuple[str, str]] = {
    "3d-printer": ("3D 打印机", "3D printer"),
    "airport": ("机场航站楼", "airport terminal"),
    "ambulance": ("救护车", "ambulance"),
    "bakery": ("面包店", "bakery"),
    "beach": ("海滩", "beach"),
    "bridge": ("桥梁", "bridge"),
    "bus": ("公交车", "city bus"),
    "bus-stop": ("公交车站", "bus stop"),
    "cafe": ("咖啡馆", "cafe"),
    "cargo-ship": ("货轮", "cargo ship"),
    "cattle": ("奶牛农场", "cattle farm"),
    "chef": ("厨师烹饪", "chef cooking"),
    "church": ("教堂", "church"),
    "cinema": ("电影院", "cinema"),
    "classroom": ("教室", "classroom"),
    "clinic": ("诊所", "clinic"),
    "computer-lab": ("计算机实验室", "computer lab"),
    "concert": ("音乐会", "concert"),
    "construction": ("建筑工地", "construction site"),
    "construction-site": ("建筑工地", "construction site"),
    "data-center": ("数据中心", "data center"),
    "desert": ("沙漠", "desert"),
    "doctors": ("医生", "doctors"),
    "drone": ("无人机航拍", "drone aerial"),
    "exam": ("考试", "exam"),
    "exam-room": ("考场", "exam room"),
    "factory-floor": ("工厂车间", "factory floor"),
    "factory-line": ("工厂流水线", "factory assembly line"),
    "factory-workers": ("工厂工人", "factory workers"),
    "farm": ("农田", "farm"),
    "firefighters": ("消防车", "firefighters"),
    "fishing": ("渔船", "fishing boat"),
    "gym": ("体育馆", "gymnasium"),
    "highway": ("高速公路", "highway"),
    "hospital": ("医院", "hospital"),
    "hospital-room": ("医院病房", "hospital room"),
    "kitchen": ("厨房", "kitchen"),
    "laboratory": ("实验室", "laboratory"),
    "library": ("图书馆", "library"),
    "london": ("伦敦街景", "London street"),
    "london-street": ("伦敦街景", "London street"),
    "mall": ("购物中心", "shopping mall"),
    "manufacturing": ("制造车间", "manufacturing"),
    "market": ("市场", "market"),
    "mountain": ("山地", "mountain"),
    "movie-theater": ("电影院", "movie theater"),
    "museum": ("博物馆", "museum"),
    "newyork": ("纽约街景", "New York street"),
    "newyork-street": ("纽约街景", "New York street"),
    "night-city": ("夜晚城市", "city at night"),
    "nurses": ("护士", "nurses"),
    "office": ("办公室", "office"),
    "paris": ("巴黎街景", "Paris street"),
    "paris-street": ("巴黎街景", "Paris street"),
    "park": ("公园", "park"),
    "police": ("警车", "police cars"),
    "power-plant": ("发电厂", "power plant"),
    "production-line": ("生产线", "production line"),
    "refinery": ("炼油厂", "oil refinery"),
    "restaurant": ("餐厅", "restaurant"),
    "river": ("河流", "river"),
    "sailing": ("帆船", "sailing"),
    "school": ("学校", "school"),
    "school-class": ("学校课堂", "school class"),
    "school-playground": ("学校操场", "school playground"),
    "snow": ("雪景", "snow"),
    "solar": ("太阳能电站", "solar farm"),
    "stadium": ("体育场", "stadium"),
    "station": ("车站", "station"),
    "street-market": ("街头市场", "street market"),
    "subway": ("地铁站", "subway station"),
    "sunset": ("日落", "sunset"),
    "supermarket": ("超市", "supermarket"),
    "swimming": ("游泳池", "swimming pool"),
    "temple": ("寺庙", "temple"),
    "theater": ("剧院", "theater"),
    "tokyo": ("东京街头", "Tokyo street"),
    "train": ("火车", "train"),
    "train-platform": ("火车站台", "train platform"),
    "train-station": ("火车站", "train station"),
    "tunnel": ("隧道", "tunnel"),
    "university": ("大学校园", "university campus"),
    "waterfall": ("瀑布", "waterfall"),
}

NAME_RE = re.compile(r"^demo_([a-z0-9-]+)_([0-9a-f]{8})\.mp4$", re.I)

# 早期手工准备的 8 个演示视频（文件名不含 demo_ 前缀）。
ORIGINAL_LABELS: dict[str, tuple[str, str]] = {
    "red_sweater.mp4": ("红毛衣", "red sweater"),
    "tokyo_street.mp4": ("东京街头", "Tokyo street"),
    "hospital_interior.mp4": ("医院走廊", "hospital corridor"),
    "hospital_entrance.mp4": ("医院入口", "hospital entrance"),
    "classroom.mp4": ("教室学生", "classroom students"),
    "factory_assembly.mp4": ("工厂流水线", "factory assembly line"),
    "cinema_screening.mp4": ("电影院", "cinema screening"),
    "computer_lab.mp4": ("计算机实验室", "computer lab"),
    "fashion_runway.mp4": ("时装秀", "fashion runway"),
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default="var/platform.db")
    ap.add_argument("--user", default="jamespang")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    db_path = Path(args.db)
    if not db_path.exists():
        print(f"db not found: {db_path}", file=sys.stderr)
        return 1

    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    user = con.execute(
        "SELECT id, tenant_id FROM users WHERE username = ?", (args.user,)
    ).fetchone()
    if not user:
        print(f"user not found: {args.user}", file=sys.stderr)
        return 1

    rows = con.execute(
        "SELECT id, name, created_at FROM videos"
        " WHERE tenant_id = ? AND user_id = ? AND deleted_at IS NULL"
        " AND name LIKE 'demo\\_%' ESCAPE '\\'"
        " ORDER BY created_at, id",
        (user["tenant_id"], user["id"]),
    ).fetchall()

    counters: dict[str, int] = {}
    updates: list[tuple[str, str, str, str, str]] = []
    skipped = 0
    for row in rows:
        match = NAME_RE.match(str(row["name"]))
        if not match:
            skipped += 1
            continue
        slug = match.group(1).lower()
        zh, en = LABELS.get(slug, (slug.replace("-", " ").title(), slug.replace("-", " ")))
        counters[slug] = counters.get(slug, 0) + 1
        seq = counters[slug]
        display = f"{zh} {seq:02d} · {en}"
        text_norm = f"{zh} {en} {slug.replace('-', ' ')} {seq}"
        updates.append((display, zh, en, text_norm, row["id"]))

    print(f"demo videos: {len(rows)}; labelable: {len(updates)}; skipped: {skipped}")
    for slug in sorted(counters):
        zh, en = LABELS.get(slug, ("", ""))
        print(f"  {slug:18s} {counters[slug]:2d}  {zh or en}")

    placeholders = ",".join("?" for _ in ORIGINAL_LABELS)
    originals = con.execute(
        "SELECT id, name FROM videos WHERE tenant_id = ? AND user_id = ?"
        " AND deleted_at IS NULL AND name IN (" + placeholders + ")",
        (user["tenant_id"], user["id"], *ORIGINAL_LABELS),
    ).fetchall()
    for row in originals:
        zh, en = ORIGINAL_LABELS[row["name"]]
        display = f"{zh} · {en}"
        updates.append((display, zh, en, f"{zh} {en}", row["id"]))
    print(f"original demo videos: {len(originals)}")
    if args.dry_run:
        print("dry-run: no changes written")
        return 0

    with con:
        for display, zh, en, text_norm, video_id in updates:
            con.execute("UPDATE videos SET name = ? WHERE id = ?", (display, video_id))
            con.execute(
                "UPDATE index_records SET title_zh = ?, title_en = ?, text_norm = ?"
                " WHERE video_id = ? AND source_type = 'ingest' AND status = 'active'",
                (zh, en, text_norm, video_id),
            )
    print(f"updated {len(updates)} videos and their index records")
    return 0


if __name__ == "__main__":
    sys.exit(main())
