#!/usr/bin/env python3
"""检索质量对照：同一批查询在两个编码器 profile 上的 R@1 / R@5 与分数分布。

用途：
1. 换编码器时给出可复现的前后对比（宪法 Principle VI 的对照组要求）；
2. 为阈值标定提供每个 profile 的分数分布（正确对、无匹配各自的最高分）。

用法：
    .venv/bin/python scripts/eval_retrieval.py
    .venv/bin/python scripts/eval_retrieval.py --profiles siglip2,omni_v1
    .venv/bin/python scripts/eval_retrieval.py --json var/log/eval.json

口径：
- 每个视频取"该查询下分数最高的帧"作为该视频的分数，再对视频排序；命中 = 视频名包含期望关键词。
- 无匹配查询（语料里确实没有的画面）单独统计最高分，用来判断阈值是否落在噪声带里。
- 语料本身没有的画面，任何模型都搜不到；这类失败不计入模型能力，只用于标定假阳性。
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO / "src") not in sys.path:
    sys.path.insert(0, str(REPO / "src"))

# (查询, 期望视频名包含的关键词, 语言)；关键词为空 = 语料里没有该内容，只测假阳性。
QUERIES: list[tuple[str, str, str]] = [
    ("a woman wearing a red sweater", "红毛衣", "en"),
    ("红色毛衣的女人", "红毛衣", "zh"),
    ("a classroom with students", "教室", "en"),
    ("教室里的学生", "教室", "zh"),
    ("a hospital corridor", "医院", "en"),
    ("医院走廊", "医院", "zh"),
    ("a factory assembly line", "工厂", "en"),
    ("工厂流水线", "工厂", "zh"),
    ("a cinema audience", "电影院", "en"),
    ("电影院的观众", "电影院", "zh"),
    ("a library with bookshelves", "图书馆", "en"),
    ("图书馆", "图书馆", "zh"),
    ("a train station platform", "火车", "en"),
    ("火车站", "火车", "zh"),
    ("a fashion runway show", "时装", "en"),
    ("时装秀", "时装", "zh"),
    ("a computer laboratory", "计算机", "en"),
    ("计算机实验室", "计算机", "zh"),
    ("a supermarket aisle", "市场", "en"),
    ("超市货架", "市场", "zh"),
    # 语料里没有：只用于测无匹配时的最高分（假阳性底噪）
    ("a cowboy on horseback", "", "en"),
    ("an astronaut in a spacesuit", "", "en"),
    ("a mosque interior with worshippers", "", "en"),
    ("清真寺礼拜", "", "zh"),
]


def load_profile_rows(db_path: Path, profile_id: str) -> list[dict]:
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    rows = list(con.execute(
        "SELECT r.video_id, r.t_start, COALESCE(NULLIF(r.title_zh,''), NULLIF(r.title_en,''), '') title,"
        "       v.vector_json"
        " FROM index_records r JOIN index_vectors v ON v.record_id = r.id"
        " WHERE v.profile_id = ? AND r.content_type = 'frame'",
        (profile_id,),
    ))
    out = []
    for row in rows:
        try:
            vector = json.loads(row["vector_json"])
        except (TypeError, ValueError):
            continue
        if vector:
            out.append({
                "video_id": row["video_id"], "t_start": row["t_start"],
                "title": row["title"] or "", "vector": vector,
            })
    return out


def rank_videos(records: list[dict], query_vector: list[float]) -> list[tuple[float, str]]:
    best: dict[str, tuple[float, str]] = {}
    for record in records:
        vector = record["vector"]
        score = sum(a * b for a, b in zip(query_vector, vector, strict=False))
        video_id = str(record["video_id"] or "")
        current = best.get(video_id)
        if current is None or score > current[0]:
            best[video_id] = (score, record["title"])
    return sorted(best.values(), key=lambda item: -item[0])


def evaluate(profile_id: str, encode_query, records: list[dict]) -> dict:
    if not records:
        return {"profile": profile_id, "frames": 0, "error": "no_vectors"}
    matched: list[dict] = []
    unmatched: list[dict] = []
    for text, expect, lang in QUERIES:
        vector = encode_query(text)
        ranked = rank_videos(records, vector)
        if expect:
            hit1 = bool(ranked) and expect in ranked[0][1]
            hit5 = any(expect in title for _, title in ranked[:5])
            matched.append({
                "query": text, "lang": lang, "expect": expect,
                "r1": hit1, "r5": hit5,
                "best_title": ranked[0][1] if ranked else "",
                "best": round(ranked[0][0], 4) if ranked else 0.0,
                "p95": round(sorted(s for s, _ in ranked)[int(len(ranked) * 0.95) - 1], 4)
                if len(ranked) > 20 else None,
            })
        else:
            unmatched.append({
                "query": text, "lang": lang,
                "best": round(ranked[0][0], 4) if ranked else 0.0,
                "best_title": ranked[0][1] if ranked else "",
            })

    def rate(items, key):
        return round(sum(1 for item in items if item[key]) / len(items), 3) if items else None

    by_lang = {}
    for lang in ("zh", "en"):
        subset = [item for item in matched if item["lang"] == lang]
        by_lang[lang] = {"n": len(subset), "r1": rate(subset, "r1"), "r5": rate(subset, "r5")}

    positive_best = [item["best"] for item in matched]
    return {
        "profile": profile_id,
        "frames": len(records),
        "videos": len({record["video_id"] for record in records}),
        "r1": rate(matched, "r1"),
        "r5": rate(matched, "r5"),
        "by_lang": by_lang,
        "positive_best_min": round(min(positive_best), 4) if positive_best else None,
        "positive_best_mean": round(sum(positive_best) / len(positive_best), 4) if positive_best else None,
        "unmatched_max": round(max((item["best"] for item in unmatched), default=0.0), 4),
        "details": {"matched": matched, "unmatched": unmatched},
    }


def build_encoders(settings, profiles: list[str], siglip_dir: Path):
    from panoptes.retrieval.embeddings import EmbeddingGemma2Embedder, Siglip2OnnxEmbedder

    encoders = {}
    for profile in profiles:
        if profile == "omni_v1":
            model = EmbeddingGemma2Embedder(
                settings.retrieval_model_dir, device=settings.retrieval_model_device,
                dtype=settings.retrieval_model_dtype, truncate_dim=settings.retrieval_mrl_dim,
            )

            def encode(text, model=model):
                return model.embed_queries([text])[0]
            encoders[profile] = (encode, model.profile_id)
        elif profile == "siglip2":
            model = Siglip2OnnxEmbedder(siglip_dir)

            def encode(text, model=model):
                return model.embed_texts([text])[0]
            encoders[profile] = (encode, model.profile_id)
    return encoders


def main() -> int:
    parser = argparse.ArgumentParser(description="检索质量与分数分布对照")
    parser.add_argument("--profiles", default="siglip2,omni_v1")
    parser.add_argument("--db", default="")
    parser.add_argument("--siglip-dir", default="var/models/siglip2-base-patch16-224")
    parser.add_argument("--json", default="")
    args = parser.parse_args()

    from panoptes.platform.config import PlatformSettings

    settings = PlatformSettings()
    db_path = Path(args.db) if args.db else Path(settings.db_target)
    profiles = [item.strip() for item in args.profiles.split(",") if item.strip()]

    encoders = build_encoders(settings, profiles, REPO / args.siglip_dir)
    results = []
    for profile in profiles:
        encode, profile_id = encoders[profile]
        records = load_profile_rows(db_path, profile_id)
        results.append(evaluate(profile, encode, records))

    report = {"db": str(db_path), "queries": len(QUERIES), "profiles": results}
    print(json.dumps({k: v for k, v in report.items() if k != "profiles"}, ensure_ascii=False))
    for item in results:
        summary = {k: v for k, v in item.items() if k != "details"}
        print(json.dumps(summary, ensure_ascii=False))
        for row in item.get("details", {}).get("matched", []):
            flag = "OK " if row["r1"] else "MISS"
            print(f"  {flag} {row['query'][:34]:34s} best={row['best']:.3f} -> {row['best_title']}")
        for row in item.get("details", {}).get("unmatched", []):
            print(f"  --  {row['query'][:34]:34s} best={row['best']:.3f} -> {row['best_title']}")
    if args.json:
        Path(args.json).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
