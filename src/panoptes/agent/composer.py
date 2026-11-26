"""答案/报告/调查简报合成（011 FR-028–032/078）。

合成层只做两件事：把已有证据组织成用户能核对的文本，以及**声明证据覆盖范围**。
它不产生新的判断；没有 Observation 的句子必须进局限或删除。

A0/A1/A2 的输出形态是 Answer；A3 是 Report；A4 是 Dossier。每条结论都用
Claim 的 `state` 与引用呈现，禁止把“未查看”写成“没有”。
"""

from __future__ import annotations

from pathlib import Path

from ..evidence.models import Claim, LocalizedText, Observation
from ..platform.security import gen_id


def coverage(*, level: str, scope: dict | None = None, watched_frames: int = 0,
             observed_frames: list[str] | None = None,
             observed_windows: list[dict] | None = None,
             searched_scope: dict | None = None,
             not_analyzed: list[str] | None = None,
             recipe: str = "", unseen: list[dict] | None = None,
             coverage_map: dict | None = None,
             sufficient: bool | None = None) -> dict:
    """证据覆盖声明；A0 必须 0 帧且明确“未查看视频”。

    `observed_windows`（025）：ReAct 取证环按"秒"看窗口，没有逐帧文件名；
    仍必须声明看的是哪几段，不能因为拿不到文件名就退回"看了 0 帧"。

    `unseen` / `coverage_map`（T-20261110-02）：Video Agent Loop 的六分区覆盖图
    与未看区间。未看区间必须随回答返回，且声明「不能当作没有」。
    """
    windows = list(observed_windows or [])
    missing = list(not_analyzed or [])
    unseen_rows = list(unseen or [])
    full_covered = bool(sufficient is True or (unseen is not None and len(unseen_rows) == 0 and bool(windows)))
    statement = _coverage_statement(level, watched_frames, observed_frames or [],
                                    missing, windows, full_covered=full_covered)
    if unseen_rows and level == "A2":
        spans = "、".join(
            f"{float(g.get('t_start') or 0):.1f}–{float(g.get('t_end') or 0):.1f}s"
            for g in unseen_rows[:8])
        spans_en = ", ".join(
            f"{float(g.get('t_start') or 0):.1f}-{float(g.get('t_end') or 0):.1f}s"
            for g in unseen_rows[:8])
        statement = {
            "zh": (statement["zh"].rstrip("。")
                   + f"；未看/取证失败区间：{spans}，这些区间不能当作“没有”。"),
            "en": (statement["en"].rstrip(".")
                   + f"; unseen/failed spans: {spans_en} (not evidence of absence)."),
        }
    out = {
        "level": level,
        "scope": scope or {},
        "watched_frames": 0 if level == "A0" else max(0, int(watched_frames or 0)),
        "observed_frames": list(observed_frames or []),
        "observed_windows": windows,
        "searched_scope": searched_scope if level in ("A1", "A4") else None,
        "recipe": recipe,
        "not_analyzed": missing,
        "unseen": unseen_rows,
        "coverage_map": coverage_map or {},
        "statement": statement,
    }
    if sufficient is not None:
        out["sufficient"] = bool(sufficient)
    return out


def _coverage_statement(level: str, watched: int, frames: list[str], missing: list[str],
                        windows: list[dict] | None = None, *,
                        full_covered: bool = False) -> dict:
    if level == "A0":
        return {"zh": "本次没有查看视频画面。", "en": "No video frames were viewed for this answer."}
    if level == "A1":
        return {"zh": "本次只检索已有视频/产物，没有重新分析视频。",
                "en": "This answer retrieved existing videos/artifacts; no new video analysis was run."}
    if level == "A2":
        if windows:
            spans = "、".join(
                f"{float(w.get('start_s') or 0):.1f}–{float(w.get('end_s') or 0):.1f}s"
                for w in windows[:6])
            spans_en = ", ".join(
                f"{float(w.get('start_s') or 0):.1f}-{float(w.get('end_s') or 0):.1f}s"
                for w in windows[:6])
            if full_covered:
                return {
                    "zh": f"已完成全片覆盖观察，共查看 {len(windows)} 个窗口（{spans}）。",
                    "en": f"Full video covered across {len(windows)} window(s) ({spans_en}).",
                }
            return {
                "zh": f"本次只观察了 {len(windows)} 个窗口（{spans}），未看完整视频。",
                "en": f"Only {len(windows)} window(s) were observed ({spans_en}); "
                      "the full video was not watched.",
            }
        # 只显示文件名，不把服务器绝对路径带进回答/审计界面。
        names = "、".join(Path(f).name for f in frames[:6] if f) or "—"
        names_en = ", ".join(Path(f).name for f in frames[:6] if f) or "—"
        return {"zh": f"本次只观察了 {len(frames)} 个指定帧：{names}。未看完整视频。",
                "en": f"Only {len(frames)} specified frames were observed: {names_en}. "
                      "The full video was not watched."}
    if level == "A4":
        return {"zh": "本次建立多视频时间线并做候选关联；不代表身份确认。",
                "en": "This run built a multi-video timeline and candidate links; it is not an identity determination."}
    return {
        "zh": f"本次按技能执行了分析，共 {watched} 帧进入证据；未覆盖时段见局限。",
        "en": f"The skill analysed {watched} evidence frames; uncovered periods are listed in limitations.",
    }


def _text(zh: str, en: str) -> dict:
    return LocalizedText(zh=zh, en=en).model_dump(mode="json")


def compose_answer(*, level: str, zh: str, en: str, evidence_coverage: dict,
                   claims: list[dict] | None = None, citations: list[dict] | None = None,
                   limitations: list[str] | None = None,
                   suggested_next: list[dict] | None = None,
                   engine: str = "deterministic", model: str = "",
                   citations_valid: bool = True) -> dict:
    answer_id = gen_id("ans_")
    return {
        "answer_id": answer_id,
        "level": level,
        "text": _text(zh, en),
        "claims": claims or [],
        "citations": citations or [],
        "evidence_coverage": evidence_coverage,
        "limitations": list(limitations or []),
        "suggested_next": list(suggested_next or []),
        "engine": engine,
        "model": model,
        "citations_valid": citations_valid,
    }


def answer_from_observations(observations: list[Observation], *, level: str,
                             scope: dict | None = None, notes_zh: str = "",
                             notes_en: str = "") -> dict:
    """A2：把帧观察组织成回答；不产出事件结论。"""
    frames = [
        str(o.evidence_ref.frame_path) for o in observations
        if o.evidence_ref and o.evidence_ref.frame_path
    ]
    # 一次视觉调用会为每个抽样帧落一条 Observation，但模型返回的是一段跨帧结论；
    # 去重后再拼，避免同一句话在回答里重复 N 遍。
    texts_zh = list(dict.fromkeys(
        o.content.summary.zh for o in observations if o.content.summary.zh))
    texts_en = list(dict.fromkeys(
        o.content.summary.en for o in observations if o.content.summary.en))
    # 模型现在按「结论 → 时间线 → 风险」自己成文，再加"观察到："前缀会变成"观察到：1) 结论…"这种病句。
    zh = notes_zh or ("\n".join(texts_zh) if texts_zh else "没有可引用的画面观察。")
    en = notes_en or ("\n".join(texts_en) if texts_en else "No citable frame observation.")
    return compose_answer(
        level=level, zh=zh, en=en,
        evidence_coverage=coverage(level=level, scope=scope, watched_frames=len(frames),
                                   observed_frames=frames),
        limitations=[
            "这是对抽样帧的观察，不是事件结论，也不代表全视频的唯一人数或总量。"
            if level == "A2" else "",
        ] if level == "A2" else [],
        engine="vision",
    )


def compose_report(*, claims: list[Claim | dict], observations: list[Observation | dict],
                   scope: dict, limitations: list[str], cost: dict,
                   pack_name: dict, recipe_version: str,
                   review_recommendation: dict | None = None) -> dict:
    """A3：完整报告（Markdown 双语）。每条结论带引用与状态。"""
    claim_dicts = [
        c.model_dump(mode="json", exclude_none=True) if isinstance(c, Claim) else c
        for c in claims
    ]
    obs_dicts = [
        o.model_dump(mode="json", exclude_none=True) if isinstance(o, Observation) else o
        for o in observations
    ]
    citations = []
    for claim in claim_dicts:
        citations.extend(claim.get("citations") or [])
    coverage_block = coverage(
        level="A3", scope=scope, watched_frames=len(obs_dicts),
        observed_frames=[str((o.get("evidence_ref") or {}).get("frame_path") or "") for o in obs_dicts],
        recipe=recipe_version,
        not_analyzed=limitations,
    )
    report_id = gen_id("rep_")
    zh = render_report_markdown(
        claim_dicts, obs_dicts, scope, limitations, cost, pack_name, "zh", coverage_block)
    en = render_report_markdown(
        claim_dicts, obs_dicts, scope, limitations, cost, pack_name, "en", coverage_block)
    return {
        "report_id": report_id,
        "level": "A3",
        "pack": pack_name,
        "recipe_version": recipe_version,
        "claims": claim_dicts,
        "observations": obs_dicts,
        "citations": citations,
        "evidence_coverage": coverage_block,
        "limitations": limitations,
        "cost": cost,
        "review_recommendation": review_recommendation or {
            "zh": "建议人工复核关键结论与证据帧。",
            "en": "Recommend human review of key conclusions and evidence frames.",
        },
        "report": {"zh": zh, "en": en},
    }


def compose_dossier(*, timeline: list[dict], candidate_links: list[dict],
                    coverage_gaps: list[dict], unexplained_periods: list[dict],
                    scope: dict, limitations: list[str]) -> dict:
    dossier_id = gen_id("dos_")
    zh = [
        "# 多视频调查简报",
        "> 只提供外观相似线索，不做身份确认或责任认定。",
        f"- 视频数：{len(scope.get('video_ids') or [])}",
        f"- 候选关联：{len(candidate_links)}",
        f"- 覆盖缺口：{len(coverage_gaps)}",
    ]
    en = [
        "# Multi-video investigation brief",
        "> Appearance-similarity leads only; no identity or fault determination.",
        f"- Videos: {len(scope.get('video_ids') or [])}",
        f"- Candidate links: {len(candidate_links)}",
        f"- Coverage gaps: {len(coverage_gaps)}",
    ]
    return {
        "dossier_id": dossier_id,
        "level": "A4",
        "timeline": timeline,
        "candidate_links": candidate_links,
        "coverage_gaps": coverage_gaps,
        "unexplained_periods": unexplained_periods,
        "evidence_coverage": coverage(
            level="A4", scope=scope, searched_scope=scope,
            not_analyzed=limitations),
        "limitations": limitations,
        "next_steps": [
            {"zh": "人工核对候选关联的原始片段。", "en": "Manually verify candidate links against source clips."},
            {"zh": "补齐覆盖缺口时段的视频或点位记录。", "en": "Fill coverage gaps with missing video or site records."},
        ],
        "report": {"zh": "\n".join(zh), "en": "\n".join(en)},
    }


def render_report_markdown(claims: list[dict], observations: list[dict], scope: dict,
                           limitations: list[str], cost: dict, pack_name: dict,
                           lang: str, coverage_block: dict) -> str:
    zh = lang != "en"
    lines: list[str] = []
    title = pack_name.get("zh" if zh else "en") or ("分析报告" if zh else "Analysis report")
    lines.append(f"# {title} {'报告' if zh else 'report'}")
    lines.append("")
    lines.append(("## 证据覆盖" if zh else "## Evidence coverage"))
    statement = coverage_block.get("statement") or {}
    lines.append(str(statement.get("zh" if zh else "en") or ""))
    lines.append("")
    lines.append(("## 结论" if zh else "## Conclusions"))
    if not claims:
        lines.append(("没有可发布的结论；证据不足或分析未完成。" if zh else
                      "No publishable conclusions; evidence was insufficient or the run did not finish."))
    for index, claim in enumerate(claims, 1):
        statement = claim.get("statement") or {}
        lines.append(f"{index}. **{statement.get('zh' if zh else 'en', '')}**")
        state = claim.get("state", "unverified")
        state_label = {
            "confirmed": "已确认" if zh else "confirmed",
            "suspected": "疑似" if zh else "suspected",
            "refuted": "已否定" if zh else "refuted",
            "unverified": "未验证" if zh else "unverified",
        }.get(state, state)
        lines.append(f"   - {'状态' if zh else 'State'}: {state_label}")
        cite = claim.get("citations") or []
        if cite:
            lines.append(f"   - {'引用' if zh else 'Citations'}: " + ", ".join(
                str(c.get("citation_id") or c.get("observation_id")) for c in cite[:8]))
        review = claim.get("review") or {}
        if review.get("required") and state == "confirmed":
            lines.append("   - " + ("需人工复核后方可作为最终结论。" if zh else
                                     "Requires human review before being treated as final."))
    lines.append("")
    lines.append(("## 已知局限" if zh else "## Known limitations"))
    for item in limitations or [("无" if zh else "None")]:
        lines.append(f"- {item}")
    lines.append("")
    lines.append(("## 成本与参数" if zh else "## Cost and parameters"))
    lines.append(f"- calls={cost.get('calls', 0)}, amount={cost.get('amount', 0.0)} "
                 f"{cost.get('currency', 'USD')}")
    lines.append("")
    lines.append(("## 复核建议" if zh else "## Review recommendation"))
    lines.append(("这只是初步线索，建议人工复核证据帧与测量值；平台不做责任认定。" if zh else
                  "This is a preliminary lead; review the evidence frames and measurements manually. "
                  "The platform does not determine fault."))
    return "\n".join(lines)


def summarize_retrieval(result: dict, *, lang: str = "zh", query: str = "") -> dict:
    """A1：检索结果 → 带覆盖声明的回答。"""
    hits = result.get("hits") or result.get("results") or []
    status = str(result.get("status") or "")
    if status in ("unavailable", "degraded") and not hits:
        reason = result.get("degraded_reason") or result.get("no_hit_reason") or "index_unavailable"
        return compose_answer(
            level="A1",
            zh=f"检索服务不可用（{reason}），这不是“没有结果”。",
            en=f"Retrieval is unavailable ({reason}); this is not 'no results'.",
            evidence_coverage=coverage(level="A1", searched_scope=result.get("filters") or {}),
            limitations=[f"retrieval_status={status}", f"reason={reason}"],
        )
    zh_lines = [f"检索到 {len(hits)} 条相关结果。"]
    en_lines = [f"Found {len(hits)} relevant results."]
    citations = []
    for index, hit in enumerate(hits[:8], 1):
        title = hit.get("title") or hit.get("source_id") or ""
        band = hit.get("band") or hit.get("score_band") or ""
        zh_lines.append(f"{index}. {title}（{band}）")
        en_lines.append(f"{index}. {title} ({band})")
        obs_id = hit.get("observation_id")
        if obs_id:
            citations.append({
                "citation_id": f"cit_{index}", "observation_id": obs_id,
                "accessible": bool(obs_id), "label": _text(title, title),
                "locator": {"time": hit.get("t_start")},
            })
    return compose_answer(
        level="A1", zh="\n".join(zh_lines), en="\n".join(en_lines),
        evidence_coverage=coverage(
            level="A1", searched_scope=result.get("filters") or {},
            watched_frames=0),
        citations=citations,
        limitations=[
            "相似度是排序分数，不是概率；相似不等于同一目标。" if lang != "en" else
            "Similarity is a ranking score, not a probability; similar is not the same target.",
        ],
    )


def answer_payload(answer: dict) -> dict:
    """对话消息 payload 的统一形状。"""
    return {
        "answer": answer,
        "level": answer.get("level"),
        "evidence_coverage": answer.get("evidence_coverage"),
        "citations": answer.get("citations") or [],
        "i18n": answer.get("text") or {},
    }
