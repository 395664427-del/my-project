"""055 修复轮项1：截断子勘查的证据驱动综合兜底（独立 helper）。

镜像 ``session/runtime.py`` 的 ``_synthesize_partial_wrapup`` 成熟模式，但服务于
legacy ``PanoptesAgentRuntime.run`` 的失败分支：当 ReAct 因预算/迭代/墙钟触顶返回
``ok=False``、而 scope 内已采到真实视觉观察时，由调用方用本模块从已采观察合成
**结论先行**的双语终答，把已发生的取证升级为可交付答案。

诚实纪律（宪法 V）：
- 只取 ``semantic_status == succeeded`` 的真实观察，绝不把失败/未看区间写成结论；
- 综合调用失败或无观察一律返回 ``""``，由调用方维持 ``ok=False`` + 原因码降级，
  **绝不伪造结论**，也不输出任何内部 ID（obs_/clm_/cov_/run_）。

本模块自包含（不依赖 session 运行时），``_normalize_obs_markdown`` /
``_clip_obs_excerpt`` 与 session/runtime.py 的同名函数逐行同口径，避免跨模块循环
导入；digest 采样配额、四段提示词与有界 LLM 调用参数均与 051 T019/L4 一致。
"""

from __future__ import annotations

import logging
import re
from typing import Any, Callable, Mapping, Sequence

_LOG = logging.getLogger(__name__)

#: 跨行（≤3 行、不含空行）的 **粗体** 对折叠成单行（与 session/runtime.py 同口径）。
_MULTILINE_BOLD_RE = re.compile(r"\*\*((?:[^*\n]|\n(?!\n)){1,240}?)\*\*")
_SENTENCE_END_RE = re.compile(r"[。！？.!?]\s|\n")

#: 高价值取证工具：观察数 >48 时优先保留这些工具的窗口（与 session 采样集一致，
#: 另补 legacy 取证工具名 inspect_video_window/scan/read_frame_text）。
_HIGH_VALUE_TOOLS = frozenset({
    "zoom", "measure_gap_window", "segment_mask", "dense_frames", "detect_window",
    "inspect_video_window", "scan", "read_frame_text",
})

#: 只综合这些类型的真实成功观察（视觉/OCR/工具输出文本）；检测/跟踪测量无文本自然滤除。
_VISUAL_OBS_TYPES = frozenset({"visual", "ocr", "tool_output"})


def _normalize_obs_markdown(text: str) -> str:
    """折叠跨行粗体对、清除落单的 ** 标记（镜像 session/runtime.py:96）。"""
    collapsed = _MULTILINE_BOLD_RE.sub(
        lambda m: "**" + " ".join(m.group(1).split()) + "**", str(text or ""))
    parts = collapsed.split("**")
    rebuilt: list[str] = []
    for i, part in enumerate(parts):
        if i > 0 and i % 2 == 1 and i != len(parts) - 1:
            rebuilt.append("**" + part + "**")
        else:
            rebuilt.append(part)
    return "".join(rebuilt)


def _clip_obs_excerpt(text: str, cap: int) -> str:
    """按句/行边界截断摘录（不在词中间硬切），截断时显式加省略号（镜像 session:113）。"""
    cleaned = str(text or "").strip()
    if len(cleaned) <= cap:
        return cleaned
    cut = cleaned[:cap]
    ends = list(_SENTENCE_END_RE.finditer(cut))
    if ends and ends[-1].end() >= cap * 0.5:
        cut = cut[:ends[-1].end()]
    else:
        sp = cut.rfind(" ")
        if sp >= cap * 0.6:
            cut = cut[:sp]
    return cut.rstrip() + " …"


def _get(obj: Any, key: str, default: Any = None) -> Any:
    """统一读取 Observation 对象属性或其序列化 dict 键（两种形态都支持）。"""
    if isinstance(obj, Mapping):
        return obj.get(key, default)
    return getattr(obj, key, default)


def observations_from_coverage_state(cube_state: Any) -> list[dict[str, Any]]:
    """从覆盖立方体投影提取**真实成功**的视觉观察，按时间排序。

    入参可是 ``loop_runtime.coverage_cube_state(cube)`` 的序列化 dict，或带
    ``source_observations`` 属性的立方体对象。只取 ``semantic_status == succeeded``
    且带非空观察文本的视觉/OCR/工具输出记录；失败、未看、纯测量（无文本）一律排除。
    返回 ``[{observation_id, tool, t_start, t_end, text, source_id}]``。
    """
    if cube_state is None:
        return []
    sources = _get(cube_state, "source_observations", {})
    if not isinstance(sources, Mapping):
        return []
    entries: dict[str, dict[str, Any]] = {}
    for cov_id, obs in sources.items():
        if obs is None:
            continue
        if str(_get(obs, "semantic_status", "") or "") != "succeeded":
            continue
        otype = str(_get(obs, "observation_type", "") or "")
        if otype and otype not in _VISUAL_OBS_TYPES:
            continue
        payload = _get(obs, "payload", {}) or {}
        fields = _get(payload, "fields", {}) or {}
        text = str(_get(fields, "observation", "") or "").strip()
        if not text:
            summary = _get(payload, "summary", None)
            stext = _get(summary, "text", {}) if summary is not None else {}
            text = str(_get(stext, "zh", "") or _get(stext, "en", "") or "").strip()
        if not text:
            quotes = _get(payload, "quotes", []) or []
            if isinstance(quotes, Sequence) and not isinstance(quotes, (str, bytes)):
                parts = []
                for q in quotes[:2]:
                    qt = q if isinstance(q, str) else (
                        _get(q, "text", "") or _get(q, "quote", ""))
                    if isinstance(qt, Mapping):
                        qt = _get(qt, "zh", "") or _get(qt, "en", "")
                    if str(qt or "").strip():
                        parts.append(str(qt).strip())
                text = " ".join(parts)
        if not text:
            continue
        win = _get(obs, "window", {}) or {}
        t0 = float(_get(win, "t_start", 0.0) or 0.0)
        t1 = float(_get(win, "t_end", 0.0) or 0.0)
        oid = str(_get(obs, "observation_id", "") or cov_id)
        entries[oid] = {
            "observation_id": oid,
            "tool": str(_get(fields, "tool", "") or otype or "visual"),
            "t_start": t0,
            "t_end": t1,
            "text": text,
            "source_id": str(_get(obs, "source_id", "") or ""),
        }
    return sorted(entries.values(),
                  key=lambda x: (x["t_start"], x["t_end"], x["observation_id"]))


def _bounded_digest(items: Sequence[Mapping[str, Any]]) -> tuple[str, int]:
    """有界观察摘要：≤48 条全量，否则均匀 + 高价值工具采样 ≤56；返回 (digest, 每条配额)。

    配额与采样逻辑与 session/runtime.py:3806-3831 同口径，保持全时间线覆盖且不泄漏 obs_ ID。
    """
    n = len(items)
    if n <= 48:
        sampled = list(items)
    else:
        hi_idxs = [i for i, it in enumerate(items)
                   if str(it.get("tool") or "").lower() in _HIGH_VALUE_TOOLS]
        step = max(1, (n - 1) // 47)
        uniform_idxs = list(range(0, n, step))
        if (n - 1) not in uniform_idxs:
            uniform_idxs.append(n - 1)
        chosen = sorted(dict.fromkeys([*uniform_idxs, *hi_idxs]))
        if len(chosen) > 56:
            stride = len(chosen) / 56.0
            sampled_idxs = [chosen[min(len(chosen) - 1, int(k * stride))] for k in range(56)]
            chosen = sorted(dict.fromkeys([chosen[0], *sampled_idxs, n - 1]))
        sampled = [items[i] for i in chosen]
    per_item_cap = max(320, min(3000, 60000 // max(1, len(sampled))))
    lines: list[str] = []
    for it in sampled:
        t0, t1 = float(it["t_start"]), float(it["t_end"])
        win_lbl = f"{t0:.1f}–{t1:.1f}s" if t1 > t0 else f"{t0:.1f}s"
        excerpt = _clip_obs_excerpt(
            _normalize_obs_markdown(str(it["text"]).replace("\r", " ")), per_item_cap)
        lines.append(f"- [{win_lbl} | {it['tool']}] {excerpt}")
    return "\n".join(lines), per_item_cap


def synthesize_from_observations(
    observations: Sequence[Mapping[str, Any]],
    *,
    query: str,
    lang: str,
    reason: str,
    base_url: str,
    api_key: str,
    model: str,
    profile_id: str | None = None,
    cost_cb: Callable[[Any], None] | None = None,
) -> str:
    """从已采真实观察合成结论先行双语终答；无观察/无网关/调用失败一律返回 ``""``。

    一次有界 text-only 调用（90s/8192token/重试一次/temperature=0.2/disabled thinking），
    镜像 051 T019/L4。``cost_cb`` 可选：成功时把 LLMResult 交给调用方记账（宪法 XII）。
    与 session 版本不同：本 helper **不做确定性兜底**——失败返回 ""，由调用方维持
    ``ok=False`` 诚实降级，绝不把观察清单冒充成综合结论。
    """
    items = [it for it in (observations or []) if str(it.get("text") or "").strip()]
    if not items:
        return ""
    base_url = str(base_url or "").strip()
    api_key = str(api_key or "").strip()
    model = str(model or "").strip()
    if not (base_url and api_key and model):
        return ""
    is_en = str(lang or "").lower().startswith("en")
    digest, _cap = _bounded_digest(items)

    from ..llm.client import Gateway, LLMClient, RunConfig

    sys_msg = (
        f"You are writing the structured final investigation report from {len(items)} real "
        f"collected observations (synthesis trigger: `{reason}`). "
        "Organize the answer cleanly using these Markdown `##` sections in exact order: "
        "1) `## Core Conclusion` — direct answer to the user's question first, with confidence and key timestamps; "
        "2) `## Timeline & Summary Table` — structured Markdown table (keep table cells plain text without **); "
        "3) `## Reasoning & Key Evidence` — step-by-step causal/counting/text reasoning; "
        "4) `## Coverage & Limitations` — honest unseen intervals and 'Not measurable' where unsupported. "
        "EVERY factual proposition MUST cite the concrete observation window(s) t=X.X–Y.Ys it rests on. "
        "Use ONLY collected observations; NEVER invent uninspected facts; NEVER output internal IDs (`obs_`/`clm_`/`cov_`/`run_`)."
        if is_en else
        f"你正在基于实际采集的 {len(items)} 条真实观测记录撰写结构化取证分析报告（综合触发原因：`{reason}`）。"
        "请严格使用清晰分层的 `##` 章节结构，按顺序输出："
        "1) `## 核心结论` —— 开门见山直接回答用户业务问题，给出关键判断、明确结果与关键时间戳；"
        "2) `## 分时段事件时间线与统计摘要` —— 用规整 Markdown 表格列出各重要时段/事件/计数（单元格保持纯文本，不用 **）；"
        "3) `## 证据推演与细节核实` —— 按时间线逐条说明因果链、画面与文字线索；"
        "4) `## 覆盖范围与局限` —— 如实说明未查看区间或无法核实项（无依据时标“无法确认/无法统计”）。"
        "每条事实命题必须标注其依据的具体观察窗口 t=X.X–Y.Ys。"
        "严禁编造未看区间的事实，** bold 必须成对闭合，严禁输出任何内部 ID（obs_/clm_/cov_/run_）。"
    )
    user_msg = (
        f"User request:\n{query}\n\nCollected real observations ({len(items)}):\n{digest}"
        if is_en else
        f"用户问题：\n{query}\n\n已采集的真实观测记录（共 {len(items)} 条）：\n{digest}"
    )
    client = LLMClient(
        Gateway(base_url=base_url, api_key=api_key),
        RunConfig(timeout_s=90.0, max_retries=0, fast_model=model, strong_model=model),
    )
    last_err = ""
    for attempt in (1, 2):
        try:
            res = client.call_text(
                [{"role": "system", "content": sys_msg}, {"role": "user", "content": user_msg}],
                model=model,
                max_tokens=8192,
                timeout=90.0,
                disable_thinking=True,
                temperature=0.2,
            )
            if res.ok and str(res.text or "").strip():
                if cost_cb is not None:
                    try:
                        cost_cb(res)
                    except Exception:  # noqa: BLE001 - 记账失败不得拖垮综合
                        _LOG.warning("wrapup synthesis cost_cb failed", exc_info=True)
                return str(res.text).strip()
            last_err = str(getattr(res, "error", "") or "empty_response")
        except Exception as exc:  # noqa: BLE001 - 收尾汇总失败必须留痕后降级
            last_err = f"{type(exc).__name__}: {exc}"
        _LOG.warning(
            "wrapup synthesis failed (attempt %s/2, reason=%s): %s",
            attempt, reason, last_err[:200],
        )
    return ""


__all__ = [
    "observations_from_coverage_state",
    "synthesize_from_observations",
]
