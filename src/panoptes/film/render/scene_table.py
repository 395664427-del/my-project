"""场景表产物（040 T025 / FR-036 / FR-039 / FR-040）。

**基础三件**（`render_scene_table`，路径与形状保持不变，旧消费方不受影响）：
- `scenes.csv`：逐场景一行，便于人工核对与 GT 标注（T060 要用）；
- `scenes.md`：给报告用的紧凑表格；
- `scenes.html`：带无音频横幅、指纹、覆盖声明的自包含双语页（无外链、无 CDN）。

**T025 增量四件**（`render_scene_table_full`，与上面三份同源）：
- 证据帧折叠：每场景最多 4 张，优先场景证据帧（`frames/scenes/<scene_id>_*.jpg`，
  与关系证据同源），**没有才回退**该场景首个镜头的 `film_shots.keyframe`；
  逐张落地校验，一张都没有时写「无证据帧 / no evidence frames」；
- `scenes.zh.html` / `scenes.en.html`：两份**独立单语页**（不是一页双语列）。
  英文页 `place_en` / `action_en` 为空时写 `not available`，**不复制中文**；
- 页脚脚注：`fingerprint` / `index_id` / `coverage_updated_at` / 场景段版本 +
  `conf` 口径（判读置信，不代表内容正确）；
- `scenes.json`：纯数据版，字段 `scene_id/t_start/t_end/act_id/place_zh/place_en/
  action_zh/action_en/card_status/characters[]/evidence_frames[]`。

**与 `platform/film_api.py` GET 载荷的差异**（避免两边互相猜）：
| 字段 | 本文件 `scenes.json` | API `GET /film-index` 的 `scenes[]` |
|---|---|---|
| `evidence_frames` | **路径列表**（相对 `var/`，已落地校验） | **数量**（int，控制载荷体积） |
| `characters` | `[{character_id,label_zh,label_en}]` | 同形状 |
| 分页 | 全量 | 默认 50、上限 200（clamp） |
| `act_id` | 有 | 有 |
两者数据源相同（`film_scenes` + `film_appearances` + 证据帧），差异仅在"给多少个字节"。

**体积策略**：全部缩略图 base64 的总长超过 `MAX_INLINE_BYTES`（8 MiB）时，zh/en 两页改为
相对路径引用并在页脚说明——同一份数据在不同片子上会走不同模式（实测：177 场景内联、
483 场景退回路径）。

**幂等**：页面不含时间戳；证据帧按文件名排序；缩略图固定宽/质量。同输入两次渲染逐字节相同
（同一 Pillow 版本内）。**双语是硬约束**（宪法 Principle IV）：两页各自语言完整，无缺翻；
场景内容为空时如实写"未出卡（unreviewed）"，不得留空让人误读成"没人在场面里"。
"""

from __future__ import annotations

import base64
import csv
import html
import io
import json
import os
from pathlib import Path

#: 无音频通道横幅——27 部公版片字幕轨实测 27/27 = 0，这是事实声明不是免责话术。
NO_AUDIO_ZH = "本索引只基于画面：无对白转写、无字幕轨，卡片不推断剧情因果。"
NO_AUDIO_EN = ("Visual-only index: no dialogue transcription and no subtitle track. "
               "Cards do not infer plot causality.")

_CARD_LABEL = {
    "ok": ("已出卡", "carded"),
    "parse_failed": ("解析失败", "parse failed"),
    "unreviewed": ("未出卡", "not carded"),
    "low_evidence": ("证据不足", "low evidence"),
    "degraded_skipped": ("降级跳过", "degraded/skipped"),
}

#: 每场景最多展示几张证据帧（再多折叠块会难读，且增大 HTML）。
EVIDENCE_LIMIT = 4
#: 缩略图宽度与 JPEG 质量（宽 ≤160，控制单文件体积）。
THUMB_WIDTH = 160
THUMB_QUALITY = 70
#: 内联 base64 的总预算；超出改为相对路径引用并在页脚说明。
MAX_INLINE_BYTES = 8 * 1024 * 1024

#: 缺失证据帧 / 缺失英文的**如实写法**（不得留空、不得机翻）。
NO_EVIDENCE_ZH = "无证据帧"
NO_EVIDENCE_EN = "no evidence frames"
NOT_AVAILABLE_EN = "not available"
NOT_AVAILABLE_ZH = "无"

#: `confidence` 的口径说明（页脚固定文案）：它是判读置信，不是内容正确率。
CONFIDENCE_ZH = ("conf 口径：来自卡片阶段一次模型判读的置信度（0–1），只表示该次判读的"
                 "把握程度；`ok` 只表示解析成功，**不代表内容正确**。")
CONFIDENCE_EN = ("What `conf` means: the confidence of a single model reading of the card "
                 "(0-1); it is not the probability that the content is correct. `ok` only "
                 "means the JSON parsed.")

_HEADERS = (
    ("scene_id", "场景 ID", "scene id"),
    ("t_start", "开始(s)", "start(s)"),
    ("t_end", "结束(s)", "end(s)"),
    ("shots", "镜头数", "shots"),
    ("place", "地点(推断)", "place (inferred)"),
    ("characters", "在场角色", "present characters"),
    ("action", "在做什么", "action"),
    ("card_status", "卡片状态", "card status"),
)


def _fmt_time(value: float) -> str:
    total = int(round(float(value)))
    return f"{total // 3600}:{total % 3600 // 60:02d}:{total % 60:02d}"


def _relative_to_var(path: Path, var_dir: Path) -> str:
    """证据帧统一存"相对 var/"的路径（与 film_shots.keyframe / 关系证据一致）。"""
    try:
        return str(path.resolve().relative_to(var_dir.resolve()))
    except (ValueError, OSError):
        return str(path)


def _shot_keyframes(store, video_id: str, var_dir: Path) -> dict[str, str]:
    """场景 → 该场景**首个镜头**的关键帧（相对 var/）。

    只用于证据帧回退：优先用场景证据帧，没有才退到关键帧。
    顺序按 shot_id 排序（而不是数据库返回顺序），保证渲染可重复。
    """
    frames_dir = var_dir / "film" / str(video_id) / "frames"
    out: dict[str, str] = {}
    try:
        shots = sorted(store.list_shots(video_id), key=lambda row: str(row.get("shot_id") or ""))
    except Exception:  # noqa: BLE001 - 读不到镜头就按"没有关键帧"处理，不编路径
        return out
    for shot in shots:
        scene_id = str(shot.get("scene_id") or "").strip()
        if not scene_id or scene_id in out:
            continue
        stored = str(shot.get("keyframe") or "").strip()
        if stored:
            candidate = var_dir / stored
        else:
            suffix = str(shot.get("shot_id") or "")
            try:
                index = int(suffix.rsplit("_", 1)[-1])
            except (TypeError, ValueError):
                continue
            candidate = frames_dir / f"kf_{index:05d}.jpg"
        out[scene_id] = _relative_to_var(candidate, var_dir) if candidate.is_file() else ""
    return out


def _scene_evidence(
    scene_id: str, *, var_dir: Path, video_id: str, keyframe: str,
) -> list[str]:
    """该场景的证据帧（相对 var/），**每张都做过落地校验**。

    优先：场景证据帧 `frames/scenes/<scene_id>_*.jpg`（与关系证据同源）；
    回退：该场景首个镜头的关键帧。
    一张都没有时返回空列表——调用方必须写「无证据帧」，不能留空。
    """
    scene_dir = var_dir / "film" / str(video_id) / "frames" / "scenes"
    scene_frames: list[str] = []
    if scene_dir.is_dir():
        scene_frames.extend(_relative_to_var(path, var_dir)
                            for path in sorted(scene_dir.glob(f"{scene_id}_*.jpg")))
    existing: list[str] = []
    for relative in scene_frames:
        if relative in existing:
            continue
        if (var_dir / relative).is_file():
            existing.append(relative)
        if len(existing) >= EVIDENCE_LIMIT:
            break
    if existing:
        return existing
    # 回退只在"一张场景证据帧都没有"时发生：混进关键帧会让"同源证据"变得含糊
    if keyframe and (var_dir / keyframe).is_file():
        return [keyframe]
    return []


def _rows(store, video_id: str, *, var_dir: Path | str | None = None) -> list[dict]:
    """场景行（表格/JSON 的共同数据源）。

    `var_dir` 给定时才解析并落地校验证据帧；不给时 `evidence` 为空
    （保留旧的 csv/md/html 行为，不改变它们的内容）。
    """
    scenes = store.list_scenes(video_id)
    appearances = store.list_appearances(video_id)
    characters = {c["character_id"]: c for c in store.list_characters(video_id)}
    by_scene: dict[str, list[str]] = {}
    for item in appearances:
        character_id = str(item.get("character_id") or "")
        if character_id:
            by_scene.setdefault(str(item.get("scene_id") or ""), []).append(character_id)

    var_path = Path(var_dir) if var_dir is not None else None
    keyframes = _shot_keyframes(store, video_id, var_path) if var_path else {}

    out: list[dict] = []
    for scene in scenes:
        present = sorted({characters[cid]["label_zh"]
                          for cid in by_scene.get(scene["scene_id"], [])
                          if cid in characters})
        present_en = sorted({str(characters[cid].get("label_en") or "")
                             for cid in by_scene.get(scene["scene_id"], [])
                             if cid in characters} - {""})
        detail = [
            {
                "character_id": cid,
                "label_zh": str(characters[cid].get("label_zh") or ""),
                "label_en": str(characters[cid].get("label_en") or ""),
            }
            for cid in sorted(set(by_scene.get(scene["scene_id"], [])))
            if cid in characters
        ]
        evidence = (_scene_evidence(scene["scene_id"], var_dir=var_path, video_id=video_id,
                                    keyframe=keyframes.get(scene["scene_id"], ""))
                    if var_path else [])
        shots = len([r for r in scene.get("merge_reasons") or []])
        out.append({
            "scene_id": scene["scene_id"],
            "t_start": float(scene["t_start"]),
            "t_end": float(scene["t_end"]),
            "act_id": str(scene.get("act_id") or ""),
            "shots": shots,
            "place": scene.get("place_text_zh") or "",
            "place_en": scene.get("place_text_en") or "",
            "place_inferred": int(scene.get("place_inferred") or 0),
            "characters": "、".join(present),
            "characters_en": ", ".join(present_en),
            "characters_detail": detail,
            "action": scene.get("action_zh") or "",
            "action_en": scene.get("action_en") or "",
            "card_status": str(scene.get("card_status") or "unreviewed"),
            "confidence": scene.get("confidence"),
            "evidence": evidence,
        })
    return out


def render_scene_table(store, video_id: str, out_dir: Path | str) -> list[Path]:
    """写出 csv/md/html，返回写出的路径。缺目录会创建。"""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    rows = _rows(store, video_id)
    index = store.get_index(video_id) or {}
    coverage = index.get("coverage_json") or {}

    csv_path = out / "scenes.csv"
    with csv_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["scene_id", "t_start", "t_end", "start_hms", "end_hms", "shots",
                         "place_zh", "place_inferred", "characters_zh", "action_zh",
                         "card_status"])
        for row in rows:
            writer.writerow([
                row["scene_id"], f"{row['t_start']:.3f}", f"{row['t_end']:.3f}",
                _fmt_time(row["t_start"]), _fmt_time(row["t_end"]), row["shots"],
                row["place"], row["place_inferred"], row["characters"], row["action"],
                row["card_status"],
            ])

    md_path = out / "scenes.md"
    lines = ["# 场景表 / Scene table", "", f"> {NO_AUDIO_ZH}", f"> {NO_AUDIO_EN}", "",
             "| 场景 ID | 时间 | 镜头 | 地点(推断) | 在场角色 | 在做什么 | 卡片 |",
             "|---|---|---:|---|---|---|---|"]
    for row in rows:
        lines.append(
            f"| `{row['scene_id']}` | {_fmt_time(row['t_start'])}–{_fmt_time(row['t_end'])} "
            f"| {row['shots']} | {row['place'] or '—'} | {row['characters'] or '—'} "
            f"| {row['action'] or '—'} | {_CARD_LABEL.get(row['card_status'], ('?', '?'))[0]} |")
    md_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    html_path = out / "scenes.html"
    html_path.write_text(_html(rows, video_id, coverage), encoding="utf-8")
    return [csv_path, md_path, html_path]


def _html(rows: list[dict], video_id: str, coverage: dict) -> str:
    head = "".join(
        f"<th>{html.escape(zh)}<br><span class='en'>{html.escape(en)}</span></th>"
        for _key, zh, en in _HEADERS)
    body: list[str] = []
    for row in rows:
        status_zh, status_en = _CARD_LABEL.get(row["card_status"], ("未知", "unknown"))
        body.append(
            "<tr>"
            f"<td class='mono'>{html.escape(row['scene_id'])}</td>"
            f"<td class='mono'>{row['t_start']:.1f}</td>"
            f"<td class='mono'>{row['t_end']:.1f}</td>"
            f"<td class='mono'>{row['shots']}</td>"
            f"<td>{html.escape(row['place'] or '—')}"
            f"{' <span class=inf>推断</span>' if row['place_inferred'] else ''}</td>"
            f"<td>{html.escape(row['characters'] or '—')}</td>"
            f"<td>{html.escape(row['action'] or '—')}</td>"
            f"<td class='st'>{status_zh}<br><span class='en'>{status_en}</span></td>"
            "</tr>")
    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>电影场景表 · {html.escape(video_id)}</title>
<style>
:root{{--ink:#1D2433;--ink3:#667085;--line:rgba(16,24,40,.10);--bg:#FAFBFE;--warn:#ED6F21}}
body{{margin:0;padding:24px;background:var(--bg);color:var(--ink);
font:13px/1.6 -apple-system,'PingFang SC','Segoe UI',sans-serif}}
h1{{font-size:18px;margin:0 0 4px}}
.banner{{background:#FDF1E6;color:#A85517;border-radius:10px;padding:10px 14px;margin:12px 0}}
.banner .en{{display:block;color:#B4764A;font-size:11.5px}}
.meta{{color:var(--ink3);font-size:12px;margin-bottom:14px}}
table{{border-collapse:collapse;width:100%;background:#fff;border-radius:12px;overflow:hidden;
box-shadow:0 1px 2px rgba(16,24,40,.04),0 16px 40px rgba(16,24,40,.05)}}
th,td{{padding:8px 10px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}}
th{{background:#F4F6FA;font-weight:600;font-size:12px}}
.en{{color:#98A2B3;font-size:10.5px;font-weight:400}}
.mono{{font-variant-numeric:tabular-nums;font-family:ui-monospace,Menlo,monospace;font-size:11.5px}}
.inf{{background:#E9F0FE;color:#0A59F7;font-size:10px;padding:1px 5px;border-radius:999px}}
.st{{font-size:12px;color:var(--warn)}}
</style></head><body>
<h1>场景表 · Scene table</h1>
<div class="meta">{html.escape(video_id)} · 场景 {len(rows)} 个 ·
镜头 {coverage.get('shots_total', '?')} 个（已归属 {coverage.get('shots_attributed', '?')}）</div>
<div class="banner">{html.escape(NO_AUDIO_ZH)}<span class="en">{html.escape(NO_AUDIO_EN)}</span></div>
<table><thead><tr>{head}</tr></thead><tbody>{''.join(body)}</tbody></table>
</body></html>
"""

# ---------------------------------------------------------------------------
# T025 扩展（增量，不改上面三份的路径与形状）
# ---------------------------------------------------------------------------
def _thumb_b64(path: Path) -> str:
    """帧 → 宽 ≤160 的 JPEG base64；解码失败返回空串（调用方按"无缩略图"处理）。"""
    try:
        from PIL import Image  # noqa: PLC0415 - 只在真渲染缩略图时加载

        with Image.open(path) as image:
            image = image.convert("RGB")
            height = max(1, round(image.height * THUMB_WIDTH / image.width))
            image = image.resize((THUMB_WIDTH, height), Image.LANCZOS)
        buffer = io.BytesIO()
        image.save(buffer, format="JPEG", quality=THUMB_QUALITY)
        return base64.b64encode(buffer.getvalue()).decode("ascii")
    except Exception:  # noqa: BLE001 - 坏帧不能让整页失败，退回路径引用
        return ""


def _index_meta(index: dict, coverage: dict) -> dict[str, str]:
    return {
        "fingerprint": str(index.get("fingerprint") or ""),
        "index_id": str(index.get("index_id") or ""),
        "coverage_updated_at": str(coverage.get("coverage_updated_at") or ""),
        "segments_version": str(coverage.get("scene_segments_version") or ""),
    }


def _evidence_cell(row: dict, *, lang: str, thumbs: dict[str, str],
                   thumb_mode: str, var_dir: Path | None, out_dir: Path) -> str:
    """证据帧单元格：`details/summary` 折叠；无帧时如实写「无证据帧」。"""
    frames = row.get("evidence") or []
    if not frames:
        label = NO_EVIDENCE_ZH if lang == "zh" else NO_EVIDENCE_EN
        return f"<span class='none'>{html.escape(label)}</span>"
    count = len(frames)
    summary = f"{count} 帧" if lang == "zh" else f"{count} frame(s)"
    items: list[str] = []
    for relative in frames:
        name = Path(relative).name
        thumb = thumbs.get(relative) if thumb_mode == "inline" else ""
        if thumb:
            items.append(
                f"<figure><img src=\"data:image/jpeg;base64,{thumb}\" alt=\"{html.escape(name)}\">"
                f"<figcaption>{html.escape(name)}</figcaption></figure>")
        else:
            href = ""
            if var_dir is not None:
                try:
                    href = os.path.relpath(var_dir / relative, out_dir)
                except ValueError:
                    href = ""
            caption = html.escape(relative)
            link = f"<a href=\"{html.escape(href)}\">{caption}</a>" if href else caption
            items.append(f"<figure class='nothumb'>{link}</figure>")
    return (f"<details><summary>{html.escape(summary)}</summary>"
            f"<div class='thumbs'>{''.join(items)}</div></details>")


def _scene_page(
    rows: list[dict], *, video_id: str, meta: dict[str, str], coverage: dict,
    lang: str, thumbs: dict[str, str], thumb_mode: str, inline_bytes: int,
    max_inline_bytes: int, var_dir: Path | None, out_dir: Path,
) -> str:
    """单语页面（zh 或 en）。两页结构一致、内容只取该语言，不做逐行混排。"""
    zh = lang == "zh"
    headers = (["场景 ID", "时间", "镜头数", "地点（推断）", "在场角色", "在做什么",
                "卡片状态", "conf", "证据帧"]
               if zh else ["Scene ID", "Time", "Shots", "Place (inferred)",
                           "Present characters", "Action", "Card status", "conf",
                           "Evidence frames"])
    body: list[str] = []
    for row in rows:
        status = _CARD_LABEL.get(row["card_status"], ("未知", "unknown"))
        place = row["place"] if zh else (row["place_en"] or NOT_AVAILABLE_EN)
        action = row["action"] if zh else (row["action_en"] or NOT_AVAILABLE_EN)
        characters = row["characters"] if zh else (row["characters_en"] or NOT_AVAILABLE_EN)
        place_text = place or ("未知" if zh else NOT_AVAILABLE_EN)
        action_text = action or ("—" if zh else NOT_AVAILABLE_EN)
        inferred = (" <span class=inf>推断</span>" if zh else " <span class=inf>inferred</span>"
                    if row["place_inferred"] else "")
        if not row["place_inferred"]:
            inferred = ""
        confidence = row.get("confidence")
        conf_text = "—" if confidence is None else f"{float(confidence):.2f}"
        evidence = _evidence_cell(row, lang=lang, thumbs=thumbs, thumb_mode=thumb_mode,
                                  var_dir=var_dir, out_dir=out_dir)
        body.append(
            "<tr>"
            f"<td class='mono'>{html.escape(row['scene_id'])}</td>"
            f"<td class='mono'>{_fmt_time(row['t_start'])}–{_fmt_time(row['t_end'])}</td>"
            f"<td class='mono'>{row['shots']}</td>"
            f"<td>{html.escape(place_text)}{inferred}</td>"
            f"<td>{html.escape(characters) if characters else ('—' if zh else NOT_AVAILABLE_EN)}</td>"
            f"<td>{html.escape(action_text)}</td>"
            f"<td class='st'>{html.escape(status[0] if zh else status[1])}</td>"
            f"<td class='mono'>{conf_text}</td>"
            f"<td>{evidence}</td>"
            "</tr>")
    banner = NO_AUDIO_ZH if zh else NO_AUDIO_EN
    title = "场景表" if zh else "Scene table"
    meta_line = (f"{html.escape(video_id)} · 场景 {len(rows)} 个 · 镜头 "
                 f"{coverage.get('shots_total', '?')} 个（已归属 "
                 f"{coverage.get('shots_attributed', '?')}）"
                 if zh else
                 f"{html.escape(video_id)} · {len(rows)} scenes · "
                 f"{coverage.get('shots_total', '?')} shots "
                 f"({coverage.get('shots_attributed', '?')} attributed)")
    if zh:
        mode_note = ("缩略图内联（base64，JPEG ≤160px）"
                     if thumb_mode == "inline"
                     else (f"缩略图改为路径引用（内联需 {inline_bytes:,} 字节，"
                           f"超过 {max_inline_bytes:,} 字节上限）"))
        foot_lines = [
            f"指纹 fingerprint：{html.escape(meta['fingerprint']) or '—'}",
            f"索引 index_id：{html.escape(meta['index_id']) or '—'}",
            f"coverage 更新于：{html.escape(meta['coverage_updated_at']) or '—'}",
            f"场景段版本：{html.escape(meta['segments_version']) or '—'}",
            CONFIDENCE_ZH,
            mode_note + f"（内联 {inline_bytes:,} 字节）",
        ]
    else:
        mode_note = ("Thumbnails inlined (base64 JPEG, ≤160px)"
                     if thumb_mode == "inline"
                     else (f"Thumbnails referenced by path (inlining would need "
                           f"{inline_bytes:,} bytes > {max_inline_bytes:,} limit)"))
        foot_lines = [
            f"Fingerprint: {html.escape(meta['fingerprint']) or '—'}",
            f"Index id: {html.escape(meta['index_id']) or '—'}",
            f"Coverage updated at: {html.escape(meta['coverage_updated_at']) or '—'}",
            f"Scene segments version: {html.escape(meta['segments_version']) or '—'}",
            CONFIDENCE_EN,
            mode_note + f" ({inline_bytes:,} bytes inlined)",
        ]
    footer = "<br>".join(foot_lines)
    return f"""<!DOCTYPE html>
<html lang="{'zh-CN' if zh else 'en'}"><head><meta charset="utf-8">
<title>{title} · {html.escape(video_id)}</title>
<style>
:root{{--ink:#1D2433;--ink3:#667085;--line:rgba(16,24,40,.10);--bg:#FAFBFE;--warn:#ED6F21}}
body{{margin:0;padding:24px;background:var(--bg);color:var(--ink);
font:13px/1.6 -apple-system,'PingFang SC','Segoe UI',sans-serif}}
h1{{font-size:18px;margin:0 0 4px}}
.banner{{background:#FDF1E6;color:#A85517;border-radius:10px;padding:10px 14px;margin:12px 0}}
.meta{{color:var(--ink3);font-size:12px;margin-bottom:14px}}
table{{border-collapse:collapse;width:100%;background:#fff;border-radius:12px;overflow:hidden;
box-shadow:0 1px 2px rgba(16,24,40,.04),0 16px 40px rgba(16,24,40,.05)}}
th,td{{padding:8px 10px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}}
th{{background:#F4F6FA;font-weight:600;font-size:12px}}
.mono{{font-variant-numeric:tabular-nums;font-family:ui-monospace,Menlo,monospace;font-size:11.5px}}
.inf{{background:#E9F0FE;color:#0A59F7;font-size:10px;padding:1px 5px;border-radius:999px}}
.st{{font-size:12px;color:var(--warn)}}
.none{{color:#98A2B3;font-size:11.5px}}
details{{margin:0}} summary{{cursor:pointer;color:#0A59F7;font-size:11.5px}}
.thumbs{{display:flex;flex-wrap:wrap;gap:6px;margin-top:6px}}
figure{{margin:0;max-width:160px;font-size:10px;color:#98A2B3;word-break:break-all}}
figure img{{width:160px;border-radius:6px;display:block}}
figure.nothumb{{background:#F4F6FA;border-radius:6px;padding:6px 8px;max-width:260px}}
a{{color:#0A59F7;text-decoration:none}}
.foot{{margin-top:18px;padding-top:12px;border-top:1px solid var(--line);
color:var(--ink3);font-size:11.5px;line-height:1.8}}
</style></head><body>
<h1>{title}</h1>
<div class="meta">{meta_line}</div>
<div class="banner">{html.escape(banner)}</div>
<table><thead><tr>{''.join(f'<th>{html.escape(h)}</th>' for h in headers)}</tr></thead>
<tbody>{''.join(body)}</tbody></table>
<div class="foot">{footer}</div>
</body></html>
"""


def _json_rows(rows: list[dict]) -> list[dict]:
    """纯数据版（字段与 `film_api.py` 的 payload 对齐，差异见模块 docstring）。"""
    return [{
        "scene_id": row["scene_id"],
        "t_start": round(row["t_start"], 3),
        "t_end": round(row["t_end"], 3),
        "act_id": row["act_id"],
        "place_zh": row["place"],
        "place_en": row["place_en"],
        "action_zh": row["action"],
        "action_en": row["action_en"],
        "card_status": row["card_status"],
        "characters": row["characters_detail"],
        "evidence_frames": row["evidence"],
    } for row in rows]


def render_scene_table_full(
    store,
    video_id: str,
    out_dir: Path | str,
    *,
    var_dir: Path | str | None = None,
    inline_thumbnails: bool = True,
    max_inline_bytes: int = MAX_INLINE_BYTES,
) -> list[dict]:
    """T025 完整产物：csv / md / html（legacy）+ `scenes.zh.html` / `scenes.en.html`
    / `scenes.json`，返回 `[{path, bytes, kind, ...}]`。

    三条纪律
    --------
    - **不破坏旧签名**：`render_scene_table` 仍返回原来的三个路径、内容不变；
      本函数在它之后追加新文件，调用方仍可只认旧路径。
    - **幂等**：不含时间戳；证据帧按文件名排序；缩略图由固定宽/质量生成。
      同一输入两次渲染，除 base64 缩略图外逐字节相同（本机同 Pillow 版本下连缩略图也相同）。
    - **证据必须落地**：每张证据帧都经 `Path(var_dir/relative).is_file()` 校验；
      一张都没有就写「无证据帧」，**不留空**。

    体积策略
    --------
    全部缩略图 base64 的总长度超过 `max_inline_bytes`（默认 8MB）时，zh/en 两页
    改为**相对路径引用**（`<a href="…">`），并在页脚写明"缩略图改为路径引用"。
    两种模式都会把实际大小写进返回值，便于产物归档时核对。
    """
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    legacy = render_scene_table(store, video_id, out)

    var_path = Path(var_dir) if var_dir is not None else None
    rows = _rows(store, video_id, var_dir=var_path)
    index = store.get_index(video_id) or {}
    coverage = index.get("coverage_json") or {}
    meta = _index_meta(index, coverage)

    thumbs: dict[str, str] = {}
    inline_bytes = 0
    if var_path is not None and inline_thumbnails:
        for row in rows:
            for relative in row["evidence"]:
                if relative in thumbs:
                    continue
                encoded = _thumb_b64(var_path / relative)
                if encoded:
                    thumbs[relative] = encoded
                    inline_bytes += len(encoded)
    thumb_mode = "inline" if thumbs and inline_bytes <= max_inline_bytes else "path"

    files: list[dict] = [
        {"path": path, "bytes": path.stat().st_size,
         "kind": path.suffix.lstrip(".").lower() or path.stem}
        for path in legacy
    ]
    for lang, name in (("zh", "scenes.zh.html"), ("en", "scenes.en.html")):
        path = out / name
        path.write_text(
            _scene_page(rows, video_id=video_id, meta=meta, coverage=coverage, lang=lang,
                        thumbs=thumbs, thumb_mode=thumb_mode, inline_bytes=inline_bytes,
                        max_inline_bytes=max_inline_bytes, var_dir=var_path, out_dir=out),
            encoding="utf-8")
        files.append({"path": path, "bytes": path.stat().st_size, "kind": f"{lang}_html",
                      "thumb_mode": thumb_mode, "inline_bytes": inline_bytes,
                      "thumbs": len(thumbs)})

    json_path = out / "scenes.json"
    json_path.write_text(
        json.dumps(_json_rows(rows), ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    files.append({"path": json_path, "bytes": json_path.stat().st_size, "kind": "json"})
    return files
