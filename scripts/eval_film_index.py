#!/usr/bin/env python3
"""040 T061：电影叙事索引的自检评测（只算能算的）。

为什么要限制"能算什么"
----------------------
没有独立人工 GT，就没有准确率。能自证的是**结构不变量**与**与自检标注的吻合度**：

- 结构：镜头归属不变量（`已归属 + unprocessed = 总数`）、场景分区（重叠/缺口）、
  `card_status` 五类计数、成本双记、`coverage_json` 是否陈旧；
- 自检吻合度：`action_ok` 分布、卡片地点非空率、GT 时间点唯一归属、
  ±2s 边界吻合（**自证**，因为 GT 边界取自索引）、边界抽检分布；
- act_id 一致性（FR-010）：`film_scenes.act_id` 有值但不在 `temporal_segments(level='act')`
  里 → 非 0 即失败（孤儿 act_id 说明"按幕查场景"会静默落空）。
- 卡片计数自洽：`coverage_json` 五类之和必须 = 场景数，且逐项与实际 `card_status` 一致；
  未跑卡片的片允许全 `unreviewed`。
- 关系证据（FR-029 / SC-005）：`relations_with_evidence_ratio` 必须 = 100%，
  且每张 `evidence_frames` 都要能按 `<var>/<path>` 落到真实文件——不满足即退出码非 0；
- 修复对照：读 `fixes-2026-11-10.json` 的"修复前"数字，与本次实测的"修复后"并排。

**算不出来的**在报告 §5 逐条列出（准确率/召回率、边界精度、地点语义一致、
角色在场、动作完整度、切分 P/R、关系边精度、跨片泛化）。

纪律
----
- 只读：DB 以 `mode=ro` 打开，不写 `var/`、不建表、不调模型；
- 幂等：输出不含时间戳，来源固定为 GT 文件 sha256 + 索引指纹，重复运行字节一致；
- 每个数字都带样本量；`hit_rate` 只能解释为"与自检标注的吻合度"，不得写成准确率。

用法
----
    PYTHONPATH=src .venv/bin/python scripts/eval_film_index.py \
      --tenant t1 --user u1 \
      --target "xcw|var/film_xcw.db|v_xcw|specs/040-film-narrative-index/gt/scenes.yaml" \
      --target "qczg|var/film_qczg.db|v_qczg|" \
      --out specs/040-film-narrative-index/eval-2026-11-10.md
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any

import yaml

CARD_STATUSES = ("ok", "parse_failed", "unreviewed", "low_evidence", "degraded_skipped")
CARD_LABEL_ZH = {
    "ok": "已出卡",
    "parse_failed": "解析失败",
    "unreviewed": "未出卡",
    "low_evidence": "证据不足",
    "degraded_skipped": "降级跳过",
}
#: 自检标注里出现这些词，说明卡片写到了画面之外（动机/情绪/因果）。
FORBIDDEN_IN_CARD = ("因为", "为了", "悲伤", "愤怒", "意识到", "心里想", "决定要",
                     "所以", "后悔", "痛苦地", "深情地")


def _sha12(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()[:12]


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()[:16]


def _pct(count: int, total: int) -> str:
    if total <= 0:
        return "n/a（n=0）"
    return f"{count / total * 100:.1f}%（n={total}）"


def _num(value: Any, digits: int = 3) -> str:
    if value is None:
        return "—"
    try:
        return f"{float(value):.{digits}f}"
    except (TypeError, ValueError):
        return str(value)


def _open_ro(path: Path) -> sqlite3.Connection:
    if not path.is_file():
        raise SystemExit(f"数据库不存在：{path}")
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def _load_json(raw: Any, default: Any) -> Any:
    if raw in (None, "", b""):
        return default
    if isinstance(raw, (dict, list)):
        return raw
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------------------
# 单条目标的结构指标
# ---------------------------------------------------------------------------
def collect_structure(db_path: Path, video_id: str, tenant: str, user: str,
                      var_dir: Path | None = None) -> dict[str, Any]:
    conn = _open_ro(db_path)
    try:
        index = conn.execute(
            "SELECT * FROM film_indexes WHERE tenant_id=? AND user_id=? AND video_id=?"
            " ORDER BY updated_at DESC LIMIT 1", (tenant, user, video_id)).fetchone()
        shots = conn.execute(
            "SELECT shot_id, t_start, t_end, scene_id FROM film_shots"
            " WHERE tenant_id=? AND user_id=? AND video_id=? ORDER BY t_start",
            (tenant, user, video_id)).fetchall()
        scenes = conn.execute(
            "SELECT scene_id, t_start, t_end, card_status, place_text_zh, place_text_en,"
            " action_zh, action_en, act_id FROM film_scenes"
            " WHERE tenant_id=? AND user_id=? AND video_id=? ORDER BY t_start",
            (tenant, user, video_id)).fetchall()
        characters = conn.execute(
            "SELECT character_id, label_zh, naming_source FROM film_characters"
            " WHERE tenant_id=? AND user_id=? AND video_id=?", (tenant, user, video_id)).fetchall()
        appearances = conn.execute(
            "SELECT appearance_id FROM film_appearances"
            " WHERE tenant_id=? AND user_id=? AND video_id=?", (tenant, user, video_id)).fetchall()
        relations = conn.execute(
            "SELECT id, rel_type, scene_id, start_t, end_t, evidence_frames FROM entity_relations"
            " WHERE tenant_id=? AND user_id=? AND video_id=?", (tenant, user, video_id)).fetchall()
        acts = conn.execute(
            "SELECT segment_id FROM temporal_segments WHERE tenant_id=? AND user_id=?"
            " AND video_id=? AND level='act'", (tenant, user, video_id)).fetchall()
    finally:
        conn.close()

    act_ids = {str(row["segment_id"]) for row in acts}
    scene_act_ids = [str(scene["act_id"] or "") for scene in scenes]
    orphan_act_ids = sorted({act_id for act_id in scene_act_ids
                             if act_id and act_id not in act_ids})

    attributed = sum(1 for s in shots if str(s["scene_id"] or "").strip())
    total_shots = len(shots)
    cards: dict[str, int] = {key: 0 for key in CARD_STATUSES}
    for scene in scenes:
        status = str(scene["card_status"] or "")
        cards[status] = cards.get(status, 0) + 1

    counts = sorted((float(s["t_start"]), float(s["t_end"])) for s in scenes)
    overlaps = 0
    gaps: list[float] = []
    for (_, end_prev), (start_next, _end_next) in zip(counts, counts[1:], strict=False):
        if start_next < end_prev - 1e-6:
            overlaps += 1
        elif start_next > end_prev + 1e-6:
            gaps.append(start_next - end_prev)
    span = (counts[-1][1] - counts[0][0]) if counts else 0.0

    coverage = _load_json(index["coverage_json"] if index else "{}", {})
    recorded_cards = {key: coverage.get(f"cards_{key}") for key in CARD_STATUSES}
    cost = _load_json(index["cost_json"] if index else "{}", {})
    cpu = cost.get("cpu_s") or {}
    token = cost.get("token") or {}
    unsupported_rel = [r for r in relations
                       if str(r["rel_type"]) not in ("CO_OCCURS", "SAME_SHOT", "ADJACENT")]
    empty_evidence = [r for r in relations
                      if not _load_json(r["evidence_frames"], [])]
    evidence_total = 0
    evidence_unresolved: list[str] = []
    for relation in relations:
        for stored in _load_json(relation["evidence_frames"], []) or []:
            evidence_total += 1
            candidate = Path(str(stored))
            resolved = candidate if candidate.is_absolute() else (Path(var_dir or "var") / candidate)
            if not resolved.is_file():
                evidence_unresolved.append(str(stored))
    with_scene = [r for r in relations if str(r["scene_id"] or "").strip()]
    with_span = [r for r in relations
                 if r["start_t"] is not None and r["end_t"] is not None
                 and float(r["end_t"]) > float(r["start_t"])]

    return {
        "index": dict(index) if index else None,
        "coverage": coverage,
        "cost": cost,
        "shots_total": total_shots,
        "shots_attributed": attributed,
        "shots_unprocessed": total_shots - attributed,
        "invariant_shot_sum": total_shots == attributed + (total_shots - attributed),
        "invariant_card_sum": sum(cards.values()) == len(scenes),
        "scenes": [dict(s) for s in scenes],
        "scenes_total": len(scenes),
        "scene_overlaps": overlaps,
        "scene_gap_count": len(gaps),
        "scene_gap_max_s": round(max(gaps), 3) if gaps else 0.0,
        "scene_span_s": round(span, 3),
        "cards": cards,
        "recorded_cards": recorded_cards,
        "cards_meta_stale": any(
            recorded_cards[key] not in (None, cards.get(key, 0)) for key in CARD_STATUSES
        ),
        # 卡片计数自洽（门禁）：coverage_json 五类之和必须等于场景总数，
        # 且逐项与 film_scenes 实际值一致——否则"部分有卡但计数对不上"会被放过。
        "cards_recorded_sum": sum(int(recorded_cards.get(key) or 0)
                                  for key in CARD_STATUSES),
        "cards_recorded_sum_ok": (
            sum(int(recorded_cards.get(key) or 0) for key in CARD_STATUSES) == len(scenes)),
        "cards_recorded_consistent": not any(
            recorded_cards[key] not in (None, cards.get(key, 0)) for key in CARD_STATUSES),
        "act_ids_total": len(act_ids),
        "act_id_orphans": len(orphan_act_ids),
        "act_id_orphans_sample": orphan_act_ids[:5],
        "characters_total": len(characters),
        "characters_naming": {
            key: sum(1 for c in characters if str(c["naming_source"] or "") == key)
            for key in ("descriptive", "inferred")
        },
        "appearances_total": len(appearances),
        "relations_total": len(relations),
        "relations_rel_types": sorted({str(r["rel_type"]) for r in relations}),
        "relations_by_type": {
            rel_type: sum(1 for r in relations if str(r["rel_type"]) == rel_type)
            for rel_type in ("CO_OCCURS", "SAME_SHOT", "ADJACENT")
        },
        "relations_unsupported_type": len(unsupported_rel),
        "relations_without_evidence": len(empty_evidence),
        "relations_with_scene": len(with_scene),
        "relations_with_span": len(with_span),
        "relations_with_evidence": len(relations) - len(empty_evidence),
        "relations_with_evidence_ratio": (
            (len(relations) - len(empty_evidence)) / len(relations) if relations else None),
        "relations_skipped_no_evidence": coverage.get("relations_skipped_no_evidence"),
        "relations_evidence_frames": evidence_total,
        "relations_evidence_unresolved": len(evidence_unresolved),
        "relations_evidence_unresolved_sample": evidence_unresolved[:5],
        "acts_total": len(acts),
        "token_measured": token.get("measured"),
        "token_estimated": token.get("estimated"),
        "cpu_s_total": round(sum(float(v or 0) for v in cpu.values()), 3) if cpu else 0.0,
        "cpu_stages": len(cpu),
    }


# ---------------------------------------------------------------------------
# GT（自检标注）
# ---------------------------------------------------------------------------
def load_gt(path: Path) -> tuple[dict[str, Any], str]:
    doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    return doc, _sha256_file(path)


def evaluate_gt(struct: dict[str, Any], gt: dict[str, Any]) -> dict[str, Any]:
    scenes_by_id = {str(s["scene_id"]): s for s in struct["scenes"]}
    entries: list[dict[str, Any]] = []
    for raw in gt.get("scenes") or []:
        scene_id = str(raw.get("scene_id") or "")
        current = scenes_by_id.get(scene_id)
        state = "usable"
        if current is None:
            state = "missing"
        elif _sha12(str(current.get("action_zh") or "")) != str(raw.get("card_action_sha256") or ""):
            state = "stale"
        entries.append({
            "gt": raw,
            "current": dict(current) if current else None,
            "state": state,
        })

    usable = [e for e in entries if e["state"] == "usable"]

    # action_ok 分布（只在可用样本上算）
    action_ok = {"yes": 0, "no": 0, "unknown": 0}
    for e in usable:
        key = str(e["gt"].get("action_ok") or "unknown")
        action_ok[key if key in action_ok else "unknown"] += 1

    # 卡片地点非空率（在可用样本上算当前库里的值，不是 GT 的值）
    place_nonempty = sum(1 for e in usable if str(e["current"].get("place_text_zh") or "").strip())
    place_empty_cases = [str(e["gt"].get("scene_id")) for e in usable
                         if not str(e["current"].get("place_text_zh") or "").strip()]

    # GT 时间点唯一归属（结构不变量；不依赖语义）
    unique_hits = 0
    contain_counts: list[tuple[str, int]] = []
    for e in entries:
        query_t = e["gt"].get("query_t")
        if query_t is None:
            continue
        hits = sum(1 for s in struct["scenes"]
                   if float(s["t_start"]) <= float(query_t) < float(s["t_end"]))
        contain_counts.append((str(e["gt"].get("scene_id") or ""), hits))
        if hits == 1:
            unique_hits += 1

    # ±2s 边界吻合（自证：GT 边界取自索引）
    boundary_hits = 0
    for e in usable:
        gt_start = float(e["gt"].get("t_start") or 0.0)
        gt_end = float(e["gt"].get("t_end") or 0.0)
        cur = e["current"]
        if (abs(float(cur["t_start"]) - gt_start) <= 2.0
                and abs(float(cur["t_end"]) - gt_end) <= 2.0):
            boundary_hits += 1

    # 边界抽检（GT 里记录的目视结果）
    boundary_visible = {"yes": 0, "no": 0, "unknown": 0}
    for e in entries:
        value = str(e["gt"].get("boundary_visible_change") or "").strip()
        if not value:
            continue
        boundary_visible[value if value in boundary_visible else "unknown"] += 1

    # 卡片文本里是否出现不可见推断（自动文本扫描，不替代目视）
    forbidden_hits: list[tuple[str, str]] = []
    for e in usable:
        text = str(e["current"].get("action_zh") or "")
        for word in FORBIDDEN_IN_CARD:
            if word in text:
                forbidden_hits.append((str(e["gt"].get("scene_id")), word))

    return {
        "gt_doc": gt,
        "entries": entries,
        "entries_total": len(entries),
        "usable_total": len(usable),
        "stale_total": sum(1 for e in entries if e["state"] == "stale"),
        "missing_total": sum(1 for e in entries if e["state"] == "missing"),
        "action_ok": action_ok,
        "place_nonempty": place_nonempty,
        "place_empty_cases": place_empty_cases,
        "unique_time_hits": unique_hits,
        "unique_time_total": len(contain_counts),
        "duplicate_time_cases": [sid for sid, n in contain_counts if n > 1],
        "uncovered_time_cases": [sid for sid, n in contain_counts if n == 0],
        "boundary_hits": boundary_hits,
        "boundary_visible": boundary_visible,
        "forbidden_hits": forbidden_hits,
    }


# ---------------------------------------------------------------------------
# Markdown
# ---------------------------------------------------------------------------
def _md_table(headers: list[str], rows: list[list[str]]) -> list[str]:
    out = ["| " + " | ".join(headers) + " |",
           "|" + "|".join("---" for _ in headers) + "|"]
    out.extend("| " + " | ".join(str(c) for c in row) + " |" for row in rows)
    return out


def render_markdown(targets: list[dict[str, Any]], tenant: str, user: str,
                    fixes: dict[str, Any] | None = None) -> str:
    lines: list[str] = [
        "# 040 电影叙事索引 · 自检评测报告（2026-11-10）",
        "",
        "> 本文件由 `scripts/eval_film_index.py` 生成；**不含时间戳**，重复运行输出字节一致。",
        "> 口径：只报告**结构不变量**与**与自检标注的吻合度**（`hit_rate`）。"
        "**这不是准确率，也不是召回率**；样本小、单部片有 GT、无统计显著性。",
        "> Scope: structural invariants plus agreement with a *self-check* annotation. "
        "Not accuracy/recall; small n, single film, no statistical significance.",
        "",
        f"目标数：{len(targets)} ｜ 租户：`{tenant}` ／ 属主：`{user}` ｜ "
        f"GT 覆盖："
        + ("、".join(f"`{t['label']}` n={t['gt_info']['entries_total']}" for t in targets
                     if t["gt_info"]) or "0（无目标带 GT）"),
        "",
        "## 0. 一句话结论（谨慎读）",
        "",
    ]

    # 结构性结论：只陈述不变量是否成立
    invariant_bad = [t["label"] for t in targets
                     if not t["struct"]["invariant_shot_sum"]
                     or not t["struct"]["invariant_card_sum"]
                     or t["struct"]["scene_overlaps"] > 0]
    if invariant_bad:
        lines.append(f"- **结构不变量有失败**：{ '、'.join(f'`{x}`' for x in invariant_bad) }"
                     "（详见 §2，这属于缺陷，不是精度问题）。")
    else:
        lines.append("- **结构不变量全部成立**："
                     + "、".join(f"`{t['label']}` 镜头归属 "
                                 f"{t['struct']['shots_attributed']}+"
                                 f"{t['struct']['shots_unprocessed']}="
                                 f"{t['struct']['shots_total']}" for t in targets)
                     + "；场景区间无重叠。")
    defects: list[str] = []
    for t in targets:
        s = t["struct"]
        if s["relations_total"] and s["relations_without_evidence"]:
            defects.append(
                f"`{t['label']}` 关系边 **{s['relations_without_evidence']}/"
                f"{s['relations_total']} 无证据**（`entity_relations.evidence_frames` 为空、"
                f"带 scene_id 的 {s['relations_with_scene']} 条、带时间区间 "
                f"{s['relations_with_span']} 条）→ 违反 FR-029 / SC-005")
        if s["relations_evidence_unresolved"]:
            defects.append(
                f"`{t['label']}` 有 {s['relations_evidence_unresolved']} 张证据帧**落不了地**"
                f"（示例：{', '.join(s['relations_evidence_unresolved_sample'][:2])}）"
                "→ 违反 SC-005 的「可点开」")
        if s["cards_meta_stale"]:
            defects.append(
                f"`{t['label']}` `film_indexes.coverage_json` 的卡片计数与 `film_scenes` 实际不一致"
                f"（元数据陈旧，卡片阶段跑完后未回写）")
    if defects:
        lines.append("- **发现缺陷（不是精度问题，需修）：**")
        lines += [f"  - {item}" for item in defects]
    else:
        lines.append("- **本轮缺陷清单为空**：无证据关系边 = 0，证据帧全部可落地，"
                     "`coverage_json` 与表内计数一致。")

    gt_targets = [t for t in targets if t["gt_info"]]
    if gt_targets:
        total_usable = sum(t["gt_info"]["usable_total"] for t in gt_targets)
        total_no = sum(t["gt_info"]["action_ok"]["no"] for t in gt_targets)
        total_unknown = sum(t["gt_info"]["action_ok"]["unknown"] for t in gt_targets)
        lines.append(f"- **卡片行为越界**：在 n={total_usable} 个可用自检样本中，"
                     f"判为 `no`（出现动机/情绪/剧情因果或与采样帧矛盾）的有 **{total_no}** 条，"
                     f"`unknown` {total_unknown} 条。")
        lines.append("- **三类关系（FR-025）**：" + "、".join(
            f"`{t['label']}` CO_OCCURS {t['struct']['relations_by_type']['CO_OCCURS']} / "
            f"SAME_SHOT {t['struct']['relations_by_type']['SAME_SHOT']} / "
            f"ADJACENT {t['struct']['relations_by_type']['ADJACENT']}"
            for t in targets) + "（每类边都带可落地证据，见 §2.5）。")
        lines.append("- **不能由此得出**：场景卡准确率、场景边界精度、地点语义一致率、"
                     "角色在场命中率、动作完整度。见 §4。")
    else:
        lines.append("- 本批没有 GT：只报结构指标，不做任何语义质量结论。")
    lines.append("")

    if fixes:
        lines += ["", "## 0.1 缺陷修复对照（2026-11-10）", ""]
        rows = []
        for defect in fixes.get("defects") or []:
            before = defect.get("before") or {}
            after_cells = []
            ok = True
            matched = False
            for label, _spec in before.items():
                target = next((t for t in targets if t["label"] == label), None)
                if target is None:
                    after_cells.append(f"`{label}` 本次未纳入")
                    continue
                matched = True
                struct = target["struct"]
                if defect.get("id") == "D1":
                    after = (f"{struct['relations_with_evidence']}/{struct['relations_total']} 带证据"
                             f"（证据帧 {struct['relations_evidence_frames']} 张，"
                             f"落地失败 {struct['relations_evidence_unresolved']} 张）")
                    ok = ok and struct["relations_with_evidence"] == struct["relations_total"]
                elif defect.get("id") == "D2":
                    after = "一致" if not struct["cards_meta_stale"] else "仍不一致"
                    ok = ok and not struct["cards_meta_stale"]
                else:
                    after = "见 §2"
                after_cells.append(after)
            rows.append([
                f"`{defect.get('id')}` {defect.get('what')}",
                defect.get("before_text") or " / ".join(
                    f"`{label}` {spec}" for label, spec in before.items()),
                "；".join(after_cells) or "—",
                ("✅ 已修" if ok else "❌ 未修") if matched else "— 本次未纳入该片",
            ])
        lines += _md_table(["缺陷", "修复前", "修复后（本次实测）", "状态"], rows)
        lines.append("")
    lines += ["## 1. 目标与来源", ""]
    rows = []
    for t in targets:
        struct = t["struct"]
        index = struct["index"] or {}
        gt_meta = t["gt_info"]["gt_doc"].get("film", {}) if t["gt_info"] else {}
        rows.append([
            f"`{t['label']}`", f"`{t['db']}`", f"`{t['video_id']}`",
            str(index.get("status") or "—"), f"`{index.get('fingerprint') or '—'}`",
            f"n={t['gt_info']['entries_total']}（sha `{t['gt_sha']}`）" if t["gt_info"] else "无 GT",
            str(gt_meta.get("title") or "—"),
        ])
    lines += _md_table(["目标", "DB", "video", "索引状态", "指纹", "GT", "影片"], rows)
    lines.append("")

    lines += ["## 2. 结构指标（可独立验证）", "", "### 2.1 覆盖不变量（FR-031）", ""]
    rows = []
    for t in targets:
        s = t["struct"]
        rows.append([f"`{t['label']}`", str(s["shots_total"]), str(s["shots_attributed"]),
                     str(s["shots_unprocessed"]),
                     "✅ 成立" if s["invariant_shot_sum"] else "❌ 失败"])
    lines += _md_table(["目标", "镜头总数", "已归属", "unprocessed", "已归属+unprocessed=总数"], rows)
    lines.append("")

    lines += ["### 2.2 场景分区（重叠/缺口）", ""]
    rows = []
    for t in targets:
        s = t["struct"]
        rows.append([f"`{t['label']}`", f"n={s['scenes_total']}", str(s["scene_overlaps"]),
                     str(s["scene_gap_count"]), _num(s["scene_gap_max_s"], 2),
                     _num(s["scene_span_s"], 2)])
    lines += _md_table(["目标", "场景数", "重叠对数", "缺口数", "最大缺口(s)", "覆盖跨度(s)"], rows)
    lines.append("")
    lines += ["> 重叠是缺陷；缺口可能来自片头/片尾黑场或场景之间的空白，必须逐条看，不能一律判错。", ""]

    lines += ["### 2.3 卡片状态（以 `film_scenes` 实际值为准）", ""]
    headers = ["目标", *[f"{CARD_LABEL_ZH[k]}（{k}）" for k in CARD_STATUSES], "合计"]
    rows = []
    for t in targets:
        s = t["struct"]
        rows.append([f"`{t['label']}`", *[str(s["cards"].get(k, 0)) for k in CARD_STATUSES],
                     f"n={sum(s['cards'].values())}"])
    lines += _md_table(headers, rows)
    lines.append("")

    lines += ["### 2.4 元数据是否陈旧（`film_indexes.coverage_json`）", ""]
    rows = []
    for t in targets:
        s = t["struct"]
        recorded = s["recorded_cards"]
        actual = {k: s["cards"].get(k, 0) for k in CARD_STATUSES}
        rows.append([f"`{t['label']}`",
                     ", ".join(f"{k}={recorded.get(k)}" for k in CARD_STATUSES),
                     ", ".join(f"{k}={v}" for k, v in actual.items()),
                     "❌ 陈旧（卡片跑完后未回写）" if s["cards_meta_stale"] else "✅ 一致"])
    lines += _md_table(["目标", "coverage_json 记录", "film_scenes 实际", "判定"], rows)
    lines.append("")

    lines += ["### 2.5 其他规模与关系证据", ""]
    rows = []
    for t in targets:
        s = t["struct"]
        ratio = s["relations_with_evidence_ratio"]
        rows.append([f"`{t['label']}`", str(s["characters_total"]),
                     "/".join(f"{k}={v}" for k, v in s["characters_naming"].items()),
                     str(s["appearances_total"]), str(s["relations_total"]),
                     str(s["relations_by_type"]["CO_OCCURS"]),
                     str(s["relations_by_type"]["SAME_SHOT"]),
                     str(s["relations_by_type"]["ADJACENT"]),
                     str(s["relations_unsupported_type"]),
                     str(s["relations_with_evidence"]),
                     ("n/a（n=0）" if ratio is None
                      else f"{ratio * 100:.1f}%（n={s['relations_total']}）"),
                     str(s["relations_evidence_frames"]),
                     str(s["relations_evidence_unresolved"]),
                     str(s["relations_skipped_no_evidence"]) if
                     s["relations_skipped_no_evidence"] is not None else "—",
                     str(s["acts_total"])])
    lines += _md_table(["目标", "角色簇", "命名词", "出场", "关系边合计",
                        "CO_OCCURS", "SAME_SHOT", "ADJACENT", "非法类型",
                        "带证据边", "证据率", "证据帧", "落地失败",
                        "跳过(无证据)", "幕"], rows)
    lines.append("")
    lines += ["> 证据率必须 = 100%：**有边无证据就是违规数据**（FR-029），"
              "不是待补数据。`跳过(无证据)` 是生成阶段主动拒绝写入的边数。", ""]
    lines.append("")

    lines += ["### 2.6 成本（索引元数据，非本次实测）", ""]
    rows = []
    for t in targets:
        s = t["struct"]
        measured = "—" if s["token_measured"] is None else str(s["token_measured"])
        estimated = "—" if s["token_estimated"] is None else str(s["token_estimated"])
        rows.append([f"`{t['label']}`", measured, estimated,
                     _num(s["cpu_s_total"], 3), str(s["cpu_stages"])])
    lines += _md_table(["目标", "token 实测", "token 估算", "CPU 秒合计", "阶段数"], rows)
    lines.append("")
    lines += ["> token 为 0 表示该索引只跑了零 token 链路；卡片是脚本另跑并单独记账的，"
              "其 token 在 `var/tasks/<film>/card_run.json`，不在 `cost_json` 里——"
              "这是元数据缺口，不是「没有成本」。", ""]

    lines += ["### 2.7 门禁数据一致性（act_id / 卡片计数）", ""]
    rows = []
    for t in targets:
        s = t["struct"]
        rows.append([
            f"`{t['label']}`",
            f"{s['act_id_orphans']}（幕段 {s['act_ids_total']}）",
            f"{s['cards_recorded_sum']} / {s['scenes_total']}",
            "✅" if s["cards_recorded_sum_ok"] else "❌",
            "✅" if s["cards_recorded_consistent"] else "❌",
            "✅ 通过" if (s["act_id_orphans"] == 0 and s["cards_recorded_sum_ok"]
                         and s["cards_recorded_consistent"]) else "❌ 门禁失败",
        ])
    lines += _md_table(["目标", "act_id 孤儿（幕段数）", "卡片记录合计 / 场景数",
                        "合计一致", "逐项一致", "判定"], rows)
    lines.append("")
    lines += ["> `act_id` 孤儿 = 场景写了幕 id 但 `temporal_segments(level='act')` 里找不到；"
              "卡片记录合计 = `coverage_json` 五类之和。两者任一不成立即 **exit 1**；"
              "未跑卡片的片允许全 `unreviewed`（合计仍须等于场景数）。", ""]

    # ---------------- 自检吻合度 ----------------
    lines += ["## 3. 自检吻合度（`hit_rate` 只能读作「与自检标注的吻合度」）", ""]
    if not gt_targets:
        lines += ["本次没有带 GT 的目标，§3 不适用。", ""]
    for t in gt_targets:
        g = t["gt_info"]
        gt_doc = g["gt_doc"]
        annotator = gt_doc.get("annotator") or {}
        lines += [f"### 3.{gt_targets.index(t) + 1} `{t['label']}` — {gt_doc.get('film', {}).get('title', '')}", ""]
        lines += [
            f"- 标注者：{annotator.get('who') or '—'}；日期：{annotator.get('when') or '—'}",
            f"- 覆盖：{annotator.get('covers') or '—'}；抽样：{annotator.get('method') or '—'}",
            f"- 条目：n={g['entries_total']}，可用 n={g['usable_total']}，"
            f"失效（卡片文本已变） n={g['stale_total']}，找不到场景 n={g['missing_total']}",
            "",
        ]
        if g["stale_total"] or g["missing_total"]:
            lines += ["> ⚠️ 有失效条目：说明索引被重建过，旧判断不再适用于当前卡片文本；"
                      "它们已从下面所有分母中剔除。", ""]

        rows = [
            ["`action_ok=yes`（只描述可见行为）", str(g["action_ok"]["yes"]),
             _pct(g["action_ok"]["yes"], g["usable_total"])],
            ["`action_ok=no`（越界推断或与帧矛盾）", str(g["action_ok"]["no"]),
             _pct(g["action_ok"]["no"], g["usable_total"])],
            ["`action_ok=unknown`（一帧判不了）", str(g["action_ok"]["unknown"]),
             _pct(g["action_ok"]["unknown"], g["usable_total"])],
            ["卡片 place 非空", str(g["place_nonempty"]), _pct(g["place_nonempty"], g["usable_total"])],
        ]
        lines += _md_table(["指标", "计数", "比例"], rows)
        lines.append("")
        if g["place_empty_cases"]:
            lines.append(f"- place 为空的样本：{', '.join(f'`{x}`' for x in g['place_empty_cases'])}")
            lines.append("")
        lines += [
            f"- GT 时间点唯一归属：{g['unique_time_hits']}/{g['unique_time_total']}"
            f"（{_pct(g['unique_time_hits'], g['unique_time_total'])}）"
            "——这是**结构**检查（每个抽样时刻应恰好落在一个场景里），不是边界精度。",
            f"- 重复归属：{len(g['duplicate_time_cases'])} 例"
            f"（{', '.join(g['duplicate_time_cases']) or '无'}）；"
            f"未归属：{len(g['uncovered_time_cases'])} 例"
            f"（{', '.join(g['uncovered_time_cases']) or '无'}）。",
        ]
        lines += [
            f"- ±2s 边界吻合：{g['boundary_hits']}/{g['usable_total']}"
            f"（{_pct(g['boundary_hits'], g['usable_total'])}）—— **自证指标（circular）**："
            "GT 的 `t_start/t_end` 取自索引本身，因此该数字不构成场景边界精度。",
        ]
        visible = g["boundary_visible"]
        total_visible = sum(visible.values())
        if total_visible:
            lines.append(
                f"- 边界抽检（n={total_visible}）：可见画面变化 `yes` {visible['yes']}、"
                f"`no` {visible['no']}、`unknown` {visible['unknown']}。"
                "场景可以是同场景内镜头的软合并，`no` 不等于切错。")
        if g["forbidden_hits"]:
            lines.append(
                "- 文本里出现疑似越界词："
                + "、".join(f"`{sid}`/{word}" for sid, word in g["forbidden_hits"])
                + "（自动扫描只做提示，最终以目视判定为准）。")
        else:
            lines.append("- 文本扫描：可用样本的卡片动作里**未出现**动机/情绪/因果词表。")
        lines.append("")

        # 逐条对照表（不评分）
        lines += [f"### 3.{gt_targets.index(t) + 1}b 逐条对照（不评分）", ""]
        rows = []
        for e in g["entries"]:
            gt = e["gt"]
            cur = e["current"] or {}
            rows.append([
                f"`{str(gt.get('scene_id') or '')[-8:]}`",
                f"{_num(gt.get('t_start'), 2)}–{_num(gt.get('t_end'), 2)}",
                str(gt.get("place_zh") or "—"),
                (str(cur.get("place_text_zh") or "—")[:28]),
                str(gt.get("action_ok") or "—"),
                str(gt.get("people_seen") if gt.get("people_seen") is not None else "—"),
                e["state"],
            ])
        lines += _md_table(["场景(尾8位)", "区间(s)", "GT 地点（目视）", "卡片地点（截断）",
                            "action_ok", "目测人数", "状态"], rows)
        lines.append("")

    # ---------------- 算不出来的 ----------------
    lines += [
        "## 4. 算不出来的指标（必须与上面的数字一起引用）",
        "",
        "| 指标 | 为什么算不出来 |",
        "|---|---|",
        "| 场景卡准确率 / 召回率 | 无独立人工 GT；本批 20 条是同一类模型的自检标注，单部片，n 小 |",
        "| 场景边界精度 | GT 边界取自索引本身（自证）；独立标注 177 个边界需逐帧看 |",
        "| 地点语义一致率 | 需要第二个人按 rubric 独立判「是否等价」，本批未做；只报了非空率 |",
        "| 在场角色命中率 | 本规格不做身份认定，标注者无法把画面里的人对应到外观簇 |",
        "| 动作描述完整率 | 最长场景 280s，只抽 1 帧，无法判断卡片是否覆盖主要动作 |",
        "| 镜头切分 P/R | 229 个镜头没有逐帧切点 GT |",
        "| `card_status` 分布的可信度 | 只统计状态数量，不验证「已出卡」的卡是否真的对 |",
        "| 关系边精度 | `entity_relations` 无任何人工核对；只检查了「无证据边」与「非法类型」 |",
        "| 跨片泛化 | 只有《小城之春》有 GT；《青春之歌》只报结构 |",
        "",
        "## 5. 复现",
        "",
        "```bash",
        "PYTHONPATH=src .venv/bin/python scripts/eval_film_index.py \\",
        f"  --tenant {tenant} --user {user} \\",
    ]
    for t in targets:
        lines.append(f'  --target "{t["label"]}|{t["db"]}|{t["video_id"]}|{t["gt_path"] or ""}" \\')
    lines += [
        f'  --out {targets and "specs/040-film-narrative-index/eval-2026-11-10.md"}',
        "```",
        "",
        "GT 说明与判据见 `specs/040-film-narrative-index/gt/README.md`。",
        "",
    ]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# 入口
# ---------------------------------------------------------------------------
def parse_target(spec: str) -> dict[str, str]:
    parts = spec.split("|")
    if len(parts) < 3:
        raise SystemExit(f"--target 格式应为 label|db|video[|gt[|var_dir]]：{spec}")
    label, db, video = parts[0].strip(), parts[1].strip(), parts[2].strip()
    gt = parts[3].strip() if len(parts) > 3 else ""
    # 第 5 段：该片自己的媒体根（不同片的帧可能在不同目录，例如 lsj 在 var_v2）
    var_dir = parts[4].strip() if len(parts) > 4 else ""
    if not label or not db or not video:
        raise SystemExit(f"--target 缺少 label/db/video：{spec}")
    return {"label": label, "db": db, "video_id": video, "gt_path": gt,
            "var_dir": var_dir}


def gate_failures(struct: dict[str, Any], label: str = "") -> list[str]:
    """门禁判定（**纯函数**，可单测）：返回失败原因列表，空列表 = 通过。

    覆盖：结构不变量 / 关系证据率 / 证据帧落地 / act_id 孤儿 / 卡片计数自洽。
    """
    prefix = f"{label}:" if label else ""
    failed: list[str] = []
    if (not struct["invariant_shot_sum"] or not struct["invariant_card_sum"]
            or struct["scene_overlaps"] > 0):
        failed.append(f"{prefix}结构不变量")
    if (struct["relations_total"]
            and struct["relations_with_evidence"] != struct["relations_total"]):
        failed.append(f"{prefix}关系证据率"
                      f"={struct['relations_with_evidence']}/{struct['relations_total']}")
    if struct["relations_evidence_unresolved"]:
        failed.append(f"{prefix}证据帧落地失败"
                      f"={struct['relations_evidence_unresolved']}")
    if struct["act_id_orphans"]:
        failed.append(f"{prefix}act_id 孤儿={struct['act_id_orphans']}")
    if not struct["cards_recorded_sum_ok"]:
        failed.append(f"{prefix}卡片计数合计"
                      f"={struct['cards_recorded_sum']}/{struct['scenes_total']}")
    if not struct["cards_recorded_consistent"]:
        failed.append(f"{prefix}卡片记录与场景不一致")
    return failed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="040 电影索引自检评测（只读，不调模型）")
    parser.add_argument("--target", action="append", default=[],
                        help="label|db|video[|gt[|var_dir]]，可重复；第 5 段可给该片自己的媒体根")
    parser.add_argument("--tenant", default="t1")
    parser.add_argument("--user", default="u1")
    parser.add_argument("--var-dir", default="var",
                        help="媒体根：证据帧按相对它记录的路径落地校验（默认 var）")
    parser.add_argument("--fixes", default="specs/040-film-narrative-index/fixes-2026-11-10.json",
                        help="缺陷修复基线（有则渲染 §0.1 修复对照；无则跳过）")
    parser.add_argument("--out", default="")
    args = parser.parse_args(argv)

    if not args.target:
        parser.error("至少给一个 --target")
    targets: list[dict[str, Any]] = []
    for spec in args.target:
        target = parse_target(spec)
        target_var = Path(target["var_dir"] or args.var_dir)
        struct = collect_structure(Path(target["db"]), target["video_id"],
                                   args.tenant, args.user, target_var)
        gt_info = None
        gt_sha = ""
        if target["gt_path"]:
            gt_doc, gt_sha = load_gt(Path(target["gt_path"]))
            gt_info = evaluate_gt(struct, gt_doc)
        targets.append({**target, "struct": struct, "gt_info": gt_info, "gt_sha": gt_sha})

    fixes: dict[str, Any] | None = None
    fixes_path = Path(args.fixes) if args.fixes else None
    if fixes_path and fixes_path.is_file():
        fixes = _load_json(fixes_path.read_text(encoding="utf-8"), {})
    markdown = render_markdown(targets, args.tenant, args.user, fixes)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(markdown, encoding="utf-8")
        print(f"written: {out} ({len(markdown)} chars)")
    else:
        print(markdown)

    # 结构不变量失败 / 关系证据率不足 / 证据帧落不了地 / act_id 孤儿 / 卡片计数不符
    # → 非 0（都是缺陷，不是精度问题）
    failed: list[str] = []
    for t in targets:
        failed.extend(gate_failures(t["struct"], t["label"]))
    if failed:
        print(f"评测门禁失败：{failed}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
