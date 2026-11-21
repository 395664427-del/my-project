"""复核员角色（033 T061 / FR-062..065 / design §9）。

**复核不是再问一遍**。复核员拿到的上下文是刻意残缺的：

- 只有 **主张 + 证据指针 + 判据文本**；
- **没有**推理链、历史对话、视频、工具——`build_context()` 会把多余字段剥离并
  列进 `excluded`（写进产物，便于审计"复核员到底看到了什么"）；
- 提示版本独立于勘查员（`v-verifier@1.0.0`），随每条裁决落进 `review.prompt_version`。

输出三态（`supported / unsupported / undecidable`）经 `loop/verdict_map.py` 换成
结论三态（`confirmed / suspected / unreviewed`）与 031 裁决（`confirmed / rejected /
unreviewed`），不另写映射。

三条硬门：

1. **假 claim 不得 confirmed**：`supported` 必须同时满足"主张引用的证据确实在
   复核输入里"与"判据正例全中、无反例命中"。模型（`judge`）说 supported 也不能
   越过这两道门——模型看走眼时，门把它降级为 `unsupported`。
2. **默认不自信**：没有注入复核模型（`judge=None`）、模型异常、输出无法解析时一律
   `undecidable`（未复核），绝不写成"支持"。
3. **上限与两轮**：单次勘查最多复核 5 条（超出标"未复核-超出上限"且不进正文）；
   同一结论最多 2 轮，仍不过就是 `unsupported → suspected`。

本模块是纯函数库：不写 DB、不调用真实网关、不依赖平台层。集成到勘查循环
（`loop/service.py`）是后续任务；当前 `RealPorts.review` 仍如实返回未接线。
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable, Iterable, Mapping
from copy import deepcopy
from typing import Any

from ..loop import verdict_map
from .catalog import role_ops, role_payload

#: 角色与提示版本（FR-062：独立提示版本，必须记进产物）。
ROLE_ID = "verifier"
ROLE = role_payload(ROLE_ID)
ROLE_TOOLS: tuple[str, ...] = tuple(ROLE["tools"])
PROMPT_REF: dict[str, str] = dict(ROLE["prompt_ref"])
#: 1.1.0：加入证据三元组（帧区间 / 测量有效性 / 模型原话）与"无效测量不得判支持"规则。
PROMPT_VERSION = "v-verifier@1.1.0"

#: FR-064 / design §9.2：单次勘查进正文的复核上限；超出的不进正文。
MAX_CLAIMS = 5
#: FR-065：同一结论最多两轮；第 2 轮仍不过 → 疑似。
MAX_ROUNDS = 2
#: 单个复核请求只处理一条主张（`role_payload("verifier")` 的 claims_max）。
CLAIMS_PER_REVIEW = int(ROLE["output_contract"]["claims_max"])

#: 复核员允许看到的 claim 字段（其余一律剥离）。
#: 033 T116/T117：证据三元组属于"证据"，必须让复核员看到——否则它只能复核措辞，
#: 复核不到"这个数值是否有效、有没有模型原话"。
ALLOWED_CLAIM_FIELDS: tuple[str, ...] = (
    "claim_id", "kind", "statement_zh", "statement_en",
    "t_start", "t_end", "evidence", "confidence",
    "frames", "measurement", "model_quotes", "coverage",
)
#: 证据指针允许字段（与 `answer.schema.json#/pointer` 一致；`quote` 可选）。
ALLOWED_POINTER_FIELDS: tuple[str, ...] = (
    "t_start", "t_end", "observation_id", "evidence_id", "id",
    "source", "frame_range", "time_base_version", "quote",
)
#: 判据允许字段：只有判据文本/检查项，不含判据的推理或其它议题。
ALLOWED_CRITERIA_FIELDS: tuple[str, ...] = (
    "criteria_ref", "version", "text_zh", "text_en", "checks",
    "negative_hit", "counterfactual", "counterfactual_failed",
)

#: 证据不足/未复核的封闭原因（便于账本枚举；不暴露模型自由文本）。
REASON_CODES = (
    "no_evidence", "evidence_not_provided", "criteria_missing",
    "criteria_not_met", "negative_criteria_hit", "counterfactual_failed",
    "reviewer_unavailable", "unparsable_review", "unsupported_by_reviewer",
    "undecidable_by_reviewer", "supported_by_reviewer", "unreviewed_over_limit",
    "review_limit_reached",
)

_REASON_LABELS = {
    "no_evidence": (
        "主张没有任何证据指针；无证据的主张不得为真。",
        "The claim carries no evidence pointer; an unsupported claim cannot be true.",
    ),
    "evidence_not_provided": (
        "主张引用的证据不在本次复核输入里：无法核对，只能判证据不足。",
        "The claim cites evidence that is not in this review input; it cannot be checked.",
    ),
    "criteria_missing": (
        "没有提供判据文本：无法判断证据是否支持该主张。",
        "No criteria text was supplied, so support cannot be judged.",
    ),
    "criteria_not_met": (
        "判据的正例检查未全部通过：证据不支持该主张。",
        "Not every positive criterion passed; the evidence does not support the claim.",
    ),
    "negative_criteria_hit": (
        "命中了判据的反例：证据与主张矛盾。",
        "A negative criterion fired: the evidence contradicts the claim.",
    ),
    "counterfactual_failed": (
        "反事实检查未通过：主张不成立。",
        "The counterfactual check failed; the claim does not hold.",
    ),
    "reviewer_unavailable": (
        "复核模型未接入或调用失败：该结论未复核，不得视为已确认。",
        "The reviewer model is not wired or failed; the claim stays unreviewed.",
    ),
    "unparsable_review": (
        "复核输出无法解析为三态：该结论未复核，不得视为已确认。",
        "The reviewer output did not parse into a tri-state verdict; the claim stays unreviewed.",
    ),
    "unsupported_by_reviewer": (
        "复核员判定证据不支持该主张：降级为疑似，不进正文。",
        "The reviewer found the evidence unsupported: downgraded to suspected and kept out of the body.",
    ),
    "undecidable_by_reviewer": (
        "复核员判定证据不足（undecidable）：该结论未复核。",
        "The reviewer found the evidence insufficient (undecidable); the claim stays unreviewed.",
    ),
    "supported_by_reviewer": (
        "复核员确认证据指针与判据均支持该主张。",
        "The reviewer confirmed that both the evidence pointers and the criteria support the claim.",
    ),
    "unreviewed_over_limit": (
        "未复核-超出上限：单次勘查最多复核 5 条，该结论不进正文。",
        "Unreviewed — over the review limit: at most 5 claims are reviewed per investigation, "
        "so this claim stays out of the body.",
    ),
    "review_limit_reached": (
        "复核条数超过上限：本次只复核前 5 条。",
        "Review count exceeded the limit; only the first 5 claims were reviewed.",
    ),
}

#: 复核模型输出的别名归一（模型自由文本 → 三态）；未知一律不解析。
#: 052 D3：扩词 verified/confirmed/yes/支持；partially supported/部分支持 → undecidable
#: （三态无 partial 档，宁不确定）；中文 支持/不支持/无法判定/不能判定 同批。
_JUDGE_ALIASES = {
    "supported": "supported", "support": "supported",
    "verified": "supported", "confirmed": "supported", "yes": "supported",
    "支持": "supported",
    "unsupported": "unsupported", "unsupport": "unsupported",
    "rejected": "unsupported", "reject": "unsupported", "refuted": "unsupported",
    "不支持": "unsupported",
    "undecidable": "undecidable", "unreviewed": "undecidable",
    "insufficient": "undecidable", "uncertain": "undecidable", "unknown": "undecidable",
    "partially supported": "undecidable", "部分支持": "undecidable",
    "无法判定": "undecidable", "不能判定": "undecidable",
}


class VerifierError(ValueError):
    """复核输入/配置非法（不是模型失败；模型失败一律落 undecidable）。"""


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _reason(code: str) -> tuple[str, str]:
    zh, en = _REASON_LABELS.get(code, ("", ""))
    if not zh:
        raise VerifierError(f"未知复核原因码：{code!r}")
    return zh, en


def _validate_role() -> None:
    """复核员只能有 review/answer 两个原语；出现视频/工具原语即视为角色漂移。"""
    ops = tuple(role_ops(ROLE_ID))
    if set(ops) != {"review", "answer"} or set(ROLE_TOOLS) != set(ops):
        raise VerifierError(f"verifier 的原语集合非法：catalog={ops} payload={ROLE_TOOLS}")
    if CLAIMS_PER_REVIEW < 1:
        raise VerifierError("verifier 的 claims_max 非法")


_validate_role()


# ---------------------------------------------------------------------------
# 隔离上下文
# ---------------------------------------------------------------------------
def _sanitize_pointer(pointer: Any) -> tuple[dict[str, Any] | None, list[str]]:
    if not isinstance(pointer, Mapping):
        return None, ["<non-mapping-pointer>"]
    kept = {k: deepcopy(pointer[k]) for k in ALLOWED_POINTER_FIELDS if k in pointer}
    dropped = sorted(str(k) for k in pointer if k not in ALLOWED_POINTER_FIELDS)
    return kept, dropped


def _evidence_id(pointer: Mapping[str, Any]) -> str:
    for key in ("observation_id", "evidence_id", "id"):
        value = pointer.get(key)
        if value:
            return str(value)
    return ""


def _sanitize_criteria(criteria: Any) -> tuple[dict[str, Any] | None, list[str]]:
    if criteria is None:
        return None, []
    if not isinstance(criteria, Mapping):
        return None, ["<non-mapping-criteria>"]
    kept = {k: deepcopy(criteria[k]) for k in ALLOWED_CRITERIA_FIELDS if k in criteria}
    dropped = sorted(str(k) for k in criteria if k not in ALLOWED_CRITERIA_FIELDS)
    return kept, dropped


def build_context(claim: Mapping[str, Any], evidence: Iterable[Any],
                  criteria: Any = None) -> dict[str, Any]:
    """构造**隔离**复核上下文：只含允许字段，剥离项列进 `excluded`。

    Raises:
        VerifierError: claim 不是映射 / 缺少 `claim_id`。
    """
    if not isinstance(claim, Mapping):
        raise VerifierError("claim 必须是映射")
    claim_id = str(claim.get("claim_id") or "").strip()
    if not claim_id:
        raise VerifierError("claim 缺少 claim_id；复核对象必须可寻址")

    excluded: list[str] = []
    safe_claim = {
        key: deepcopy(claim[key]) for key in ALLOWED_CLAIM_FIELDS if key in claim
    }
    excluded.extend(sorted(str(k) for k in claim if k not in ALLOWED_CLAIM_FIELDS))
    # claim 内嵌的证据指针也要过同一层清洗：否则 reasoning 可以藏在指针里绕过隔离。
    if "evidence" in safe_claim:
        claim_pointers: list[dict[str, Any]] = []
        for item in safe_claim.get("evidence") or []:
            pointer, dropped = _sanitize_pointer(item)
            excluded.extend(dropped)
            if pointer is not None:
                claim_pointers.append(pointer)
        safe_claim["evidence"] = claim_pointers

    safe_evidence: list[dict[str, Any]] = []
    for item in evidence or []:
        pointer, dropped = _sanitize_pointer(item)
        excluded.extend(dropped)
        if pointer is not None:
            safe_evidence.append(pointer)

    safe_criteria, dropped = _sanitize_criteria(criteria)
    excluded.extend(dropped)

    return {
        "role": ROLE_ID,
        "prompt_version": PROMPT_VERSION,
        "claim": safe_claim,
        "evidence": safe_evidence,
        # 明确写出"没有"的能力，避免模型自行脑补。
        "constraints": {
            "tools": [],
            "history": False,
            "reasoning_chain": False,
            "video": False,
            "only_claim_evidence_criteria": True,
        },
        "criteria": safe_criteria,
        "excluded": sorted(set(excluded)),
    }


def render_prompt(context: Mapping[str, Any], *, lang: str = "zh") -> str:
    """把隔离上下文渲染成复核提示（不含任何工具/历史/推理链）。"""
    zh = str(lang).lower() != "en"
    sections = ROLE["sections"]
    claim = context.get("claim") or {}
    if "aspects" in context:
        # 043 T104–T107/T172：分面多模态独立内容复核包（只含 claim + reads + aspects）。
        statement = claim.get("statement") if isinstance(claim.get("statement"), Mapping) else {}
        stmt_text = str(
            (statement.get("zh" if zh else "en") or statement.get("zh") or statement.get("en"))
            if statement else (
                claim.get("statement_zh" if zh else "statement_en")
                or claim.get("statement_zh") or claim.get("statement_en") or ""
            )
        )
        lines: list[str] = [
            sections["role_zh" if zh else "role_en"],
            sections["rules_zh" if zh else "rules_en"],
            "",
            ("【主张】" if zh else "[CLAIM]") + " " + stmt_text,
            ("【分面复核项】" if zh else "[ASPECTS]"),
        ]
        for item in context.get("aspects") or []:
            if isinstance(item, Mapping):
                lines.append(
                    f"- {item.get('aspect')}: question_id={item.get('question_id')}, "
                    f"evidence={list(item.get('required_evidence_ids') or [])}"
                )
        lines.append(("【实际读取证据】" if zh else "[ACTUAL READS]"))
        for read in context.get("reads") or []:
            eid = getattr(read, "evidence_id", None) or (
                read.get("evidence_id") if isinstance(read, Mapping) else ""
            )
            stamps = getattr(read, "timestamps", None) or (
                read.get("timestamps") if isinstance(read, Mapping) else ()
            )
            content = getattr(read, "content", None) or (
                read.get("content") if isinstance(read, Mapping) else None
            )
            summary = ""
            obs_snippet = ""
            if isinstance(content, Mapping):
                summary = ",".join(sorted(str(k) for k in content.keys() if k != "frames"))
                obs_snippet = str(
                    content.get("observation")
                    or content.get("text")
                    or content.get("ocr")
                    or ""
                ).strip().replace("\n", " ")[:3800]
            line_str = f"- {eid} t={list(stamps or [])[:32]} keys=[{summary}]"
            if obs_snippet:
                line_str += f" observation={obs_snippet}"
            lines.append(line_str)
        aspect_names = [
            str(item.get("aspect"))
            for item in (context.get("aspects") or [])
            if isinstance(item, Mapping) and item.get("aspect")
        ] or ["occurrence"]
        aspect_template = ",".join(
            f'"{name}":{{"content":"supported|unsupported|undecidable","reasoning":"supported|unsupported|undecidable"}}'
            for name in aspect_names
        )
        lines.append(
            "复核准则：若上述画面帧或已读取观察内容能够印证主张中的核心事实/保守口径/统计汇总且无事实矛盾，应判 supported；仅在明显与画面矛盾或编造未见事实时判 unsupported。"
            if zh else
            "Review criterion: mark `supported` when the pixel frames or read observations confirm the claim's core facts/conservative counts without contradiction; mark `unsupported` only on clear contradiction or fabrication."
        )
        lines.append(
            f'请简短核对后严格只输出 JSON（不要逐帧穷举复述，禁止编造或附带推理链）：'
            f'{{"aspects":{{{aspect_template}}},"reason":{{"zh":"...","en":"..."}}}}'
            if zh else
            f'Keep internal reasoning brief and output JSON only (no fabricated evidence or CoT): '
            f'{{"aspects":{{{aspect_template}}},"reason":{{"zh":"...","en":"..."}}}}'
        )
        return "\n".join(line for line in lines if line.strip())
    criterion = context.get("criteria") or {}
    lines = [
        sections["role_zh" if zh else "role_en"],
        sections["environment_zh" if zh else "environment_en"],
        sections["state_zh" if zh else "state_en"],
        sections["flow_zh" if zh else "flow_en"],
        sections["rules_zh" if zh else "rules_en"],
        "",
        ("【主张】" if zh else "[CLAIM]") + " " + str(
            claim.get("statement_zh" if zh else "statement_en")
            or claim.get("statement_zh") or claim.get("statement_en") or ""),
        ("【证据指针】" if zh else "[EVIDENCE]"),
    ]
    for pointer in context.get("evidence") or []:
        lines.append(
            f"- {_evidence_id(pointer) or '(no id)'} "
            f"{pointer.get('t_start')}–{pointer.get('t_end')}s"
            f" source={(pointer.get('source') or {}).get('kind', '')}")
    lines.extend(_render_triplet(claim, zh))
    lines.append(("【判据】" if zh else "[CRITERIA]") + " " + str(
        criterion.get("text_zh" if zh else "text_en") or ""))
    lines.append(("只输出三态之一：supported / unsupported / undecidable。"
                  if zh else "Output exactly one of: supported / unsupported / undecidable."))
    return "\n".join(line for line in lines if line.strip())


def _render_triplet(claim: Mapping[str, Any], zh: bool) -> list[str]:
    """把证据三元组渲染进复核上下文（033 T116/T117）。

    只呈现**已有**字段：缺三元组的旧记录不会被补出假值，复核员看到的就是残缺本身。
    """
    frames = claim.get("frames") or {}
    measurement = claim.get("measurement") or {}
    quotes = claim.get("model_quotes") or []
    coverage = claim.get("coverage") or {}
    lines: list[str] = [("【证据三元组】" if zh else "[EVIDENCE TRIPLET]")]
    if isinstance(frames, Mapping) and frames:
        lines.append(f"- frames: {frames.get('start')}–{frames.get('end')}")
    if isinstance(measurement, Mapping) and measurement:
        lines.append(
            "- measurement: "
            f"value={measurement.get('value')} unit={measurement.get('unit')} "
            f"method={measurement.get('method')} validity={measurement.get('validity')}")
        if str(measurement.get("validity") or "") != "valid":
            reason = (measurement.get("reason_zh" if zh else "reason_en")
                      or measurement.get("reason_zh") or measurement.get("reason_en") or "")
            if reason:
                lines.append(f"  reason: {reason}")
    if isinstance(quotes, list):
        for quote in quotes[:5]:
            text = str(quote or "").strip()
            if text:
                lines.append(f"- quote: {text}")
    if isinstance(coverage, Mapping) and coverage:
        lines.append(
            f"- coverage: scope={coverage.get('scope')} fps={coverage.get('fps')} "
            f"frames={coverage.get('frames')} span_s={coverage.get('span_s')}")
    if isinstance(measurement, Mapping) and str(measurement.get("validity") or "") not in ("", "valid"):
        lines.append("该测量的有效性不是 valid：依赖该数值的结论不得判 supported，"
                     "只能判 undecidable 或 unsupported。"
                     if zh else
                     "The measurement is not valid: a claim relying on its number must not be "
                     "supported; answer undecidable or unsupported.")
    return lines


# ---------------------------------------------------------------------------
# 判据门（与模型无关的确定性检查）
# ---------------------------------------------------------------------------
def _claim_pointer_ids(claim: Mapping[str, Any]) -> list[str]:
    ids: list[str] = []
    for item in claim.get("evidence") or []:
        if isinstance(item, Mapping):
            value = _evidence_id(item)
            if value:
                ids.append(value)
    return ids


def _gate(claim: Mapping[str, Any], evidence: list[dict[str, Any]],
          criteria: Mapping[str, Any] | None) -> tuple[str, str, list[str]]:
    """返回 `(gate_state, reason_code, visible_evidence_ids)`。

    `gate_state` ∈ `supported_allowed` / `unsupported` / `undecidable`。
    """
    referenced = _claim_pointer_ids(claim)
    provided = {_evidence_id(p): p for p in evidence if _evidence_id(p)}
    visible = [item for item in referenced if item in provided]
    if not referenced:
        return "unsupported", "no_evidence", []
    if not visible:
        return "undecidable", "evidence_not_provided", []
    if not criteria:
        return "undecidable", "criteria_missing", visible
    checks = criteria.get("checks")
    if isinstance(checks, Mapping) and checks:
        if not all(bool(value) for value in checks.values()):
            return "unsupported", "criteria_not_met", visible
    if criteria.get("negative_hit"):
        return "unsupported", "negative_criteria_hit", visible
    if criteria.get("counterfactual_failed"):
        return "unsupported", "counterfactual_failed", visible
    return "supported_allowed", "", visible


# ---------------------------------------------------------------------------
# 复核模型输出解析
# ---------------------------------------------------------------------------
def parse_judgement(raw: Any) -> str | None:
    """把复核模型输出解析成三态；未知/无法解析返回 None（调用方落 undecidable）。"""
    candidate: Any = None
    if isinstance(raw, Mapping):
        for key in ("verdict", "state", "decision", "review"):
            if key in raw:
                candidate = raw[key]
                break
        if isinstance(candidate, Mapping):
            for key in ("verdict", "state", "decision"):
                if key in candidate:
                    candidate = candidate[key]
                    break
    elif isinstance(raw, str):
        text = raw.strip()
        block = re.search(r"\{.*\}", text, re.S)
        if block:
            try:
                data = json.loads(block.group(0))
            except ValueError:
                data = None
            if isinstance(data, Mapping):
                for key in ("verdict", "state", "decision"):
                    if key in data:
                        candidate = data[key]
                        break
        if candidate is None:
            candidate = text
    if not isinstance(candidate, str):
        return None
    return _JUDGE_ALIASES.get(candidate.strip().lower())


# ---------------------------------------------------------------------------
# 复核一条主张
# ---------------------------------------------------------------------------
def verify_claim(claim: Mapping[str, Any], evidence: Iterable[Any],
                 criteria: Any = None, *,
                 judge: Callable[[dict[str, Any]], Any] | None = None,
                 max_rounds: int = MAX_ROUNDS,
                 at: str = "") -> dict[str, Any]:
    """复核一条主张，返回带三态/理由/证据 id/复核者版本的裁决。

    Args:
        claim: 结论（只需 claim_id + statement + evidence 指针）。
        evidence: 证据指针集合；只有这里出现的 id 才算"复核员看得到"。
        criteria: 判据（checks / negative_hit / text_zh / text_en / ...）。
        judge: 复核模型适配器，接收**隔离上下文**并返回原始输出；`None` → 未复核。
        max_rounds: 1..2；超过 `MAX_ROUNDS` 抛 `VerifierError`。
        at: 时间戳（测试注入用；缺省 UTC now）。

    Returns:
        见模块文档；`review` 子对象可直接放进 032 answer 的 claim。
    """
    if isinstance(max_rounds, bool) or not isinstance(max_rounds, int):
        raise VerifierError("max_rounds 必须是整数")
    if not 1 <= max_rounds <= MAX_ROUNDS:
        raise VerifierError(f"max_rounds ∈ [1, {MAX_ROUNDS}]，得到 {max_rounds}")

    context = build_context(claim, evidence, criteria)
    safe_evidence = context["evidence"]
    gate_state, gate_code, visible = _gate(context["claim"], safe_evidence,
                                           context["criteria"])
    timestamp = at or _now()
    attempts: list[str] = []

    if gate_state == "unsupported":
        final_state, final_code = "unsupported", gate_code
        attempts = ["unsupported"]
    elif gate_state == "undecidable":
        final_state, final_code = "undecidable", gate_code
        attempts = ["undecidable"]
    elif judge is None:
        # 没有独立复核模型：证据/判据看着够也不能自称"已复核"。
        final_state, final_code = "undecidable", "reviewer_unavailable"
        attempts = ["undecidable"]
    else:
        final_state, final_code = "undecidable", "unparsable_review"
        for _attempt in range(1, max_rounds + 1):
            round_state, round_code = _run_judge(context, judge)
            attempts.append(round_state)
            final_state, final_code = round_state, round_code
            if round_state == "supported":
                break
        # 两轮都没通过时，只要出现过 unsupported 就以 unsupported 收口
        # （连续两次复核不通过 → 疑似），而不是被最后一轮的 undecidable 洗白。
        if final_state != "supported" and "unsupported" in attempts:
            final_state, final_code = "unsupported", "unsupported_by_reviewer"

    claim_state = verdict_map.to_claim_state(final_state)
    reason_zh, reason_en = _reason(final_code)
    review: dict[str, Any] = {
        "verdict": verdict_map.to_review_verdict(final_state),
        "attempts": max(1, len(attempts)),
        "reviewer_role_id": ROLE_ID,
        "prompt_version": PROMPT_VERSION,
        "at": timestamp,
    }
    if visible:
        review["evidence_ids"] = list(dict.fromkeys(visible))

    return {
        "claim_id": str(context["claim"].get("claim_id") or ""),
        "state": final_state,
        "claim_status": claim_state,
        "verdict_state": verdict_map.to_verdict_state(final_state),
        "in_body": final_state == "supported",
        "reason_code": final_code,
        "reason_zh": reason_zh,
        "reason_en": reason_en,
        "evidence_ids": list(dict.fromkeys(visible)),
        "attempts": max(1, len(attempts)),
        "attempt_states": attempts,
        "reviewer_role_id": ROLE_ID,
        "prompt_version": PROMPT_VERSION,
        "at": timestamp,
        "review": review,
        "excluded": context["excluded"],
    }


def _run_judge(context: Mapping[str, Any],
               judge: Callable[[dict[str, Any]], Any]) -> tuple[str, str]:
    """跑一轮复核模型；任何异常/无法解析都落 undecidable（绝不落 supported）。"""
    try:
        raw = judge(deepcopy(dict(context)))
    except Exception:  # noqa: BLE001 - 模型失败是常态，复核必须可归因
        return "undecidable", "reviewer_unavailable"
    state = parse_judgement(raw)
    if state is None:
        return "undecidable", "unparsable_review"
    if state == "supported":
        # 模型可能引用不存在的证据 id：这里只信任上下文里有的 id，但仍以判据门为准。
        return "supported", "supported_by_reviewer"
    if state == "unsupported":
        return "unsupported", "unsupported_by_reviewer"
    return "undecidable", "undecidable_by_reviewer"


def _resolve_criteria(criteria: Any, claim: Mapping[str, Any]) -> Any:
    """criteria 允许传映射，也允许传 `claim -> 映射`（不同 kind 的判据不同）。"""
    if callable(criteria):
        return criteria(deepcopy(dict(claim)))
    return criteria


def criteria_for_claim(claim: Mapping[str, Any]) -> dict[str, Any]:
    """把证据三元组转成**可判定**的复核判据（033 T117）。

    只检查证据形状，不代替领域判据：三元组缺失/测量无效时，复核模型也不能判支持；
    领域阈值仍由场景包的 criteria 提供（本函数是底线，不是上限）。
    """
    kind = str(claim.get("kind") or "conclusion")
    frames = claim.get("frames") or {}
    measurement = claim.get("measurement") or {}
    quotes = claim.get("model_quotes")
    validity = str((measurement or {}).get("validity") or "")
    coverage = claim.get("coverage") or {}
    checks: dict[str, bool] = {
        "frames_present": bool(frames),
        "measurement_declared": validity in ("valid", "invalid", "not_applicable"),
        "measurement_not_invalid": validity != "invalid",
    }
    if kind == "conclusion":
        checks["quotes_present"] = bool(quotes)
    if kind == "no_anomaly":
        checks["coverage_present"] = str((coverage or {}).get("scope") or "") in (
            "inspected", "measured", "sampled")
    return {
        "criteria_ref": f"evidence.triplet/{kind}",
        "version": PROMPT_VERSION,
        "text_zh": "证据三元组齐备：帧区间、测量有效性声明、模型原话（否定结论另需覆盖声明）；测量无效不得判支持。",
        "text_en": "Evidence triplet complete: frames, measurement validity declaration, model "
                   "quotes (negatives also need a coverage declaration); an invalid measurement "
                   "must not be supported.",
        "checks": checks,
    }


# ---------------------------------------------------------------------------
# 批量：≤5 条、超出不进正文
# ---------------------------------------------------------------------------
def review_claims(claims: Iterable[Mapping[str, Any]], evidence: Iterable[Any],
                  criteria: Any = None, *,
                  judge: Callable[[dict[str, Any]], Any] | None = None,
                  max_claims: int = MAX_CLAIMS,
                  at: str = "") -> dict[str, Any]:
    """复核一批将进正文的结论：前 `max_claims` 条复核，其余标未复核-超限。"""
    if isinstance(max_claims, bool) or not isinstance(max_claims, int):
        raise VerifierError("max_claims 必须是整数")
    if not 1 <= max_claims <= MAX_CLAIMS:
        raise VerifierError(f"max_claims ∈ [1, {MAX_CLAIMS}]，得到 {max_claims}")
    items = list(claims or [])
    evidence_list = list(evidence or [])
    timestamp = at or _now()

    reviewed: list[dict[str, Any]] = []
    for claim in items[:max_claims]:
        reviewed.append(verify_claim(
            claim, evidence_list, _resolve_criteria(criteria, claim),
            judge=judge, at=timestamp))

    over_limit: list[dict[str, Any]] = []
    for claim in items[max_claims:]:
        zh, en = _reason("unreviewed_over_limit")
        over_limit.append({
            "claim_id": str((claim or {}).get("claim_id") or ""),
            "state": None,  # 没有复核过：不能冒充 undecidable
            "claim_status": "unreviewed",
            "in_body": False,
            "reason_code": "unreviewed_over_limit",
            "reason_zh": zh,
            "reason_en": en,
            "attempts": 0,
            "reviewer_role_id": ROLE_ID,
            "prompt_version": PROMPT_VERSION,
            "at": timestamp,
        })

    confirmed = [item["claim_id"] for item in reviewed if item["claim_status"] == "confirmed"]
    suspected = [item["claim_id"] for item in reviewed if item["claim_status"] == "suspected"]
    unreviewed = [item["claim_id"] for item in reviewed if item["claim_status"] == "unreviewed"]
    unreviewed.extend(item["claim_id"] for item in over_limit)
    return {
        "reviewer_role_id": ROLE_ID,
        "prompt_version": PROMPT_VERSION,
        "reviewed": reviewed,
        "over_limit": over_limit,
        "confirmed_claim_ids": confirmed,
        "suspected_claim_ids": suspected,
        "unreviewed_claim_ids": unreviewed,
        "counts": {
            "claims": len(items),
            "reviewed": len(reviewed),
            "supported": sum(1 for item in reviewed if item["state"] == "supported"),
            "unsupported": sum(1 for item in reviewed if item["state"] == "unsupported"),
            "undecidable": sum(1 for item in reviewed if item["state"] == "undecidable"),
            "over_limit": len(over_limit),
        },
    }


def apply_review(claim: Mapping[str, Any], verdict: Mapping[str, Any]) -> dict[str, Any]:
    """把裁决并入 claim：只改 `status` 与新增 `review`，原字段一律保留。

    防呆：`supported` 但没有任何 evidence id → 降级为 `unreviewed`（不得 confirmed）。
    """
    if not isinstance(claim, Mapping) or not isinstance(verdict, Mapping):
        raise VerifierError("apply_review 需要 claim 与 verdict 两个映射")
    state = str(verdict.get("state") or "")
    claim_state = verdict_map.to_claim_state(state)
    review = dict(verdict.get("review") or {})
    if state == "supported" and not (review.get("evidence_ids") or verdict.get("evidence_ids")):
        claim_state = "unreviewed"
        review["verdict"] = "unreviewed"
    updated = deepcopy(dict(claim))
    updated["status"] = claim_state
    updated["review"] = review
    return updated


def claims_in_body(result: Mapping[str, Any]) -> list[str]:
    """哪些 claim 允许进正文（只有 supported 映射出的 confirmed）。"""
    return [str(item.get("claim_id") or "")
            for item in (result.get("reviewed") or [])
            if item.get("in_body") is True]


def apply_reviews(claims: Iterable[Mapping[str, Any]],
                  result: Mapping[str, Any], *,
                  keep_status: bool = True) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """把批量复核结果并回 claims（033 T117 / FR-064）。

    规则：

    - `supported` → `promotable=True` + `review`；`keep_status=True`（默认）时**不改**
      claim 的 `status`——本仓库 answer 契约里 `confirmed/suspected` 等价于"晋升为事件卡"，
      会强制要求 `convert_card`；复核结论先用 `review` + `promotable` 表达，晋升由报告/
      任务层决定（`keep_status=False` 保留"直接改状态"的语义给调用方）；
    - `unsupported` / `undecidable` → 原样返回状态映射与 `review`，`promotable=False`，
      blockers 记原因码（**不删除结论**，让报告能说"这条被否了/没复核成"）；
    - 超出上限 → 不编 `review`（没复核过不能冒充 undecidable），只标
      `promotable=False` + `unreviewed_over_limit`；
    - 既不在 reviewed 也不在 over_limit（不该发生）→ 保守标 `not_reviewed`，不放行。

    返回 `(updated_claims, unreviewed_rows)`，后者便于调用方写局限声明。
    """
    reviewed = {str(item.get("claim_id") or ""): item
                for item in (result.get("reviewed") or [])}
    over = {str(item.get("claim_id") or ""): item
            for item in (result.get("over_limit") or [])}
    updated: list[dict[str, Any]] = []
    unreviewed_rows: list[dict[str, Any]] = []
    for claim in claims or []:
        cid = str((claim or {}).get("claim_id") or "")
        row = reviewed.get(cid)
        if row is not None:
            merged = apply_review(claim, row)
            if keep_status:
                merged["status"] = str(claim.get("status") or "unreviewed")
            merged["promotable"] = bool(row.get("in_body"))
            if not merged["promotable"]:
                # 契约枚举只有四种（status_not_confirmed / review_unsupported /
                # evidence_incomplete / version_missing）；具体原因码留在 unreviewed_rows。
                merged["promotion_blockers"] = ["review_unsupported"]
                unreviewed_rows.append(dict(row))
            updated.append(merged)
            continue
        over_row = over.get(cid)
        if over_row is not None:
            merged = dict(claim)
            merged["promotable"] = False
            merged["promotion_blockers"] = ["status_not_confirmed"]
            unreviewed_rows.append(dict(over_row))
            updated.append(merged)
            continue
        # 防御：没走复核也没进超限清单的结论不得进正文。
        merged = dict(claim)
        merged["promotable"] = False
        merged["promotion_blockers"] = ["status_not_confirmed"]
        updated.append(merged)
    return updated, unreviewed_rows


def review_summary_lines(result: Mapping[str, Any]) -> tuple[str, str]:
    """复核结果的用户可见声明（双语）；没有结果时不编数字。"""
    counts = (result or {}).get("counts") or {}
    reviewed = int(counts.get("reviewed") or 0)
    supported = int(counts.get("supported") or 0)
    unsupported = int(counts.get("unsupported") or 0)
    undecidable = int(counts.get("undecidable") or 0)
    over = int(counts.get("over_limit") or 0)
    version = str((result or {}).get("prompt_version") or PROMPT_VERSION)
    zh = (f"已独立复核 {reviewed} 条（支持 {supported} / 不支持 {unsupported} / "
          f"无法判定 {undecidable}）；未复核超上限 {over} 条不进正文；复核提示版本 {version}。"
          "复核员只看结论与证据，看不到推理过程；同一模型复核不构成第三方独立验证。")
    en = (f"Independently reviewed {reviewed} claim(s): {supported} supported, "
          f"{unsupported} unsupported, {undecidable} undecidable; {over} over the limit "
          f"did not enter the body; reviewer prompt {version}. The reviewer sees only the "
          "claim and its evidence, never the reasoning chain; same-model review is not "
          "third-party validation.")
    return zh, en


def verify_claim_content(*args: Any, **kwargs: Any) -> Any:
    """043 T104–T107 typed multimodal verification compatibility entry point.

    The legacy ``verify_claim`` above remains the 032/033 pointer-only API.  New
    session callers use this lazy wrapper so the old role catalog and its tests do
    not acquire a session/import cycle or silently change semantics.
    """
    from ..session.verify import verify_claim

    return verify_claim(*args, **kwargs)


__all__ = [
    "ALLOWED_CLAIM_FIELDS",
    "ALLOWED_CRITERIA_FIELDS",
    "ALLOWED_POINTER_FIELDS",
    "CLAIMS_PER_REVIEW",
    "MAX_CLAIMS",
    "MAX_ROUNDS",
    "PROMPT_REF",
    "PROMPT_VERSION",
    "REASON_CODES",
    "ROLE_ID",
    "ROLE_TOOLS",
    "VerifierError",
    "apply_review",
    "apply_reviews",
    "build_context",
    "claims_in_body",
    "criteria_for_claim",
    "parse_judgement",
    "render_prompt",
    "review_claims",
    "review_summary_lines",
    "verify_claim",
    "verify_claim_content",
]
