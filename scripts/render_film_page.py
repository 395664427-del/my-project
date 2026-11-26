#!/usr/bin/env python3
"""把 film-workbench JSON 渲染成一页真实产物（场景表 + 角色 + 幕 + 覆盖/成本）。

为什么是独立页而不是改原型内部
------------------------------
原型有六个演示场景共用一套组件；直接用真数据替换其中一块，很容易让
"哪一段是真的"说不清。所以先出一页**只含真实产物**的页面：
每个数字都能追到索引行，页眉写明无 GT、无对白。原型里只放一个链接指过来。

用法
----
    python scripts/render_film_page.py --data docs/upgrade-v2/prototypes/data/film-qczg.json \
        --out docs/upgrade-v2/prototypes/film-index.html
"""

from __future__ import annotations

import argparse
import html
import json
from pathlib import Path

_CARD = {"ok": ("已出卡", "ok"), "parse_failed": ("解析失败", "parse failed"),
         "unreviewed": ("未出卡", "not carded"), "low_evidence": ("证据不足", "low evidence"),
         "degraded_skipped": ("降级跳过", "degraded")}


def _hms(seconds: float) -> str:
    total = int(round(float(seconds)))
    return f"{total // 3600}:{total % 3600 // 60:02d}:{total % 60:02d}"


def render(payload: dict) -> str:
    cov = payload.get("coverage") or {}
    cost = payload.get("cost") or {}
    token = cost.get("token") or {}
    honesty = payload.get("honesty") or {}
    chars = {c["character_id"]: c for c in payload.get("characters") or []}
    acts = payload.get("acts") or []
    act_of = {}
    for act in acts:
        for scene_id in act.get("scene_ids") or []:
            act_of[scene_id] = act["act_id"][-4:]

    rows = []
    for scene in payload.get("scenes") or []:
        status_zh, status_en = _CARD.get(scene.get("card_status", "unreviewed"),
                                         ("未知", "unknown"))
        names = "、".join(chars[cid]["label_zh"] for cid in scene.get("characters") or []
                         if cid in chars) or "—"
        rows.append(
            "<tr>"
            f"<td class='m'>{html.escape(act_of.get(scene['scene_id'], '—'))}</td>"
            f"<td class='m'>{_hms(scene['t_start'])}</td>"
            f"<td class='m'>{scene['t_end'] - scene['t_start']:.0f}s</td>"
            f"<td>{html.escape(scene.get('place_zh') or '—')}"
            f"{'<span class=inf>推断</span>' if scene.get('place_inferred') else ''}</td>"
            f"<td>{html.escape(names)}</td>"
            f"<td>{html.escape(scene.get('action_zh') or '—')}</td>"
            f"<td class='st'>{status_zh}<br><span class='en'>{status_en}</span></td>"
            "</tr>")

    act_rows = "".join(
        f"<li><b>第{i + 1}幕</b> {_hms(a['t_start'])}–{_hms(a['t_end'])}"
        f" · {len(a.get('scene_ids') or [])} 个场景</li>"
        for i, a in enumerate(acts))
    char_rows = "".join(
        f"<li><b>{html.escape(c['label_zh'])}</b>"
        f" <span class='en'>{html.escape(c['label_en'])}</span>"
        f" · 首现 {_hms(c.get('first_seen_t') or 0)} · {c.get('scene_count') or 0} 个场景</li>"
        for c in sorted(payload.get("characters") or [],
                        key=lambda x: x.get("first_seen_t") or 0))
    rel_rows = "".join(
        f"<li>{html.escape(chars.get(r['source_id'], {}).get('label_zh', r['source_id']))}"
        f" ↔ {html.escape(chars.get(r['target_id'], {}).get('label_zh', r['target_id']))}"
        f" · <span class='m'>{r['rel_type']} {r['weight']:g}</span></li>"
        for r in (payload.get("relations") or [])[:12])

    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>电影叙事索引 · {html.escape(payload.get('video_id', ''))}</title>
<style>
:root{{--ink:#1D2433;--ink3:#667085;--line:rgba(16,24,40,.08);--bg:#F4F6FA;
--brand:#0A59F7;--warn:#ED6F21}}
*{{box-sizing:border-box}}
body{{margin:0;padding:20px 24px 60px;background:var(--bg);color:var(--ink);
font:13px/1.6 -apple-system,'PingFang SC','Segoe UI',sans-serif}}
h1{{font-size:19px;margin:0 0 2px}}
.sub{{color:var(--ink3);font-size:12px;margin-bottom:12px}}
.banner{{background:#FDF1E6;color:#A85517;border:1px solid #F5D5BC;border-radius:12px;
padding:10px 14px;margin:12px 0;font-size:12.5px}}
.banner .en{{display:block;color:#B4764A;font-size:11.5px}}
.kpis{{display:grid;grid-template-columns:repeat(auto-fit,minmax(132px,1fr));gap:10px;margin:14px 0}}
.kpi{{background:#fff;border-radius:12px;padding:10px 12px;box-shadow:0 1px 2px rgba(16,24,40,.04)}}
.kpi b{{display:block;font-size:18px;font-variant-numeric:tabular-nums}}
.kpi span{{color:var(--ink3);font-size:11.5px}}
.cols{{display:grid;grid-template-columns:1fr 1fr;gap:14px;margin:8px 0 18px}}
.card{{background:#fff;border-radius:12px;padding:12px 14px;box-shadow:0 1px 2px rgba(16,24,40,.04)}}
.card h2{{font-size:13px;margin:0 0 8px}}
.card ul{{margin:0;padding-left:16px}} .card li{{margin:3px 0;font-size:12.5px}}
table{{border-collapse:collapse;width:100%;background:#fff;border-radius:12px;overflow:hidden;
box-shadow:0 1px 2px rgba(16,24,40,.04),0 16px 40px rgba(16,24,40,.05)}}
th,td{{padding:7px 10px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}}
th{{background:#EEF1F6;font-size:12px;position:sticky;top:0}}
.en{{color:#98A2B3;font-size:10.5px;font-weight:400}}
.m{{font-family:ui-monospace,Menlo,monospace;font-variant-numeric:tabular-nums;font-size:11.5px}}
.inf{{background:#E9F0FE;color:var(--brand);font-size:10px;padding:1px 5px;border-radius:999px;margin-left:4px}}
.st{{font-size:11.5px;color:var(--warn);white-space:nowrap}}
.foot{{margin-top:14px;color:var(--ink3);font-size:11.5px}}
</style></head><body>
<h1>电影叙事索引 · {html.escape(payload.get('video_id',''))}</h1>
<div class="sub">指纹 <span class="m">{html.escape(payload.get('fingerprint',''))}</span>
 · 状态 {html.escape(payload.get('status',''))} · 数据契约 {html.escape(payload.get('schema',''))}</div>

<div class="banner">本页只含<b>真实产物</b>：镜头切分、场景合并、角色聚类、场景卡、幕聚类全部来自一次真实运行。
<div class="en">Real artifacts only — every number here comes from one actual run.</div>
{html.escape(honesty.get('note_zh',''))}
<span class="en">{html.escape(honesty.get('note_en',''))}</span></div>

<div class="kpis">
  <div class="kpi"><b>{cov.get('shots_total','?')}</b><span>镜头 / shots（归属 {cov.get('shots_attributed','?')}）</span></div>
  <div class="kpi"><b>{cov.get('scenes_total','?')}</b><span>场景 / scenes</span></div>
  <div class="kpi"><b>{len(payload.get('characters') or [])}</b><span>角色簇 / characters</span></div>
  <div class="kpi"><b>{len(acts)}</b><span>幕 / acts</span></div>
  <div class="kpi"><b>{cov.get('cards_ok',0)}</b><span>卡片 ok / cards（失败 {cov.get('cards_parse_failed',0)}）</span></div>
  <div class="kpi"><b>{token.get('measured_in',0):,}+{token.get('measured_out',0):,}</b><span>token 输入+输出（实测）</span></div>
</div>

<div class="cols">
  <div class="card"><h2>幕 · Acts</h2><ul>{act_rows}</ul></div>
  <div class="card"><h2>角色 · Characters（descriptive，非身份认定）</h2><ul>{char_rows}</ul></div>
</div>
<div class="cols">
  <div class="card"><h2>关系 · Relations（仅 CO_OCCURS，权重=共同场景数）</h2><ul>{rel_rows}</ul></div>
  <div class="card"><h2>这条链路花了多少</h2><ul>
    <li>镜头切分 / 关键帧 / 场景 / 角色：<b>0 token</b>（本地计算）</li>
    <li>场景卡：<b>{token.get('measured_in',0):,} in + {token.get('measured_out',0):,} out</b>（{cov.get('scenes_total','?')} 次调用）</li>
    <li>幕标题：1 次调用（见 act_titles.json）</li>
    <li>本地 CPU 秒：<span class="m">{html.escape(json.dumps(cost.get('cpu_s') or {{}}, ensure_ascii=False))}</span></li>
  </ul></div>
</div>

<table><thead><tr>
<th>幕</th><th>开始</th><th>时长</th><th>地点（推断）</th><th>在场角色</th><th>在做什么</th><th>卡片</th>
</tr></thead><tbody>{''.join(rows)}</tbody></table>

<div class="foot">无对白转写、无字幕轨；<b>无人工标注 GT</b>，本页不含准确率结论。
角色标签来自外观统计 + 聚类，不是身份认定。地点一列为模型推断，判断不了时写「未知」。</div>
</body></html>
"""


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="渲染电影索引真实产物页")
    ap.add_argument("--data", required=True)
    ap.add_argument("--out", required=True)
    args = ap.parse_args(argv)
    payload = json.loads(Path(args.data).read_text(encoding="utf-8"))
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(payload), encoding="utf-8")
    print(f"written: {out} ({out.stat().st_size} bytes, "
          f"scenes={len(payload.get('scenes') or [])})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
