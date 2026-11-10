"""角色目录（032 · T018 依赖 / T050 提前落地）。

**角色 = 五元组**：身份提示 / 可用原语子集 / 停止判据 / 输出契约 / 模型档位。
五者必须一起定义，否则"复核员不看推理链"这类要求只能写在提示词里，无法强制。

宪法 VII：角色与流程是平台资产。场景包只注入事件类型、判据文本、领域词表、阈值，
不得改写这里任何一项。

本模块**只有数据与纯函数**：不调用模型、不碰 DB，便于单测与投影。
"""

from __future__ import annotations

from typing import Any

from ..tools import PRIMITIVES

#: 每个原语的"能力 / 输入 / 成本量纲 / 不能做什么"。`cannot_*` 必须进提示词——
#: 宪法 II 要求工具说明它做不到什么，只写在接口定义里不算。
PRIMITIVE_SPECS: dict[str, dict[str, str]] = {
    "catalog": {
        "capability_zh": "读全片镜头目录与实体清单（离线建档产物）",
        "capability_en": "Read the whole-video shot catalog and entity list",
        "input_zh": "区间（可全片）", "input_en": "span (may be whole video)",
        "cost_unit": "zero_token",
        "cannot_zh": "目录未建档时不能返回内容；只有一句摘要，没有像素证据",
        "cannot_en": "No content when the catalog is missing; summaries only, no pixel evidence",
    },
    "skim": {
        "capability_zh": "在区间内找候选时刻，返回带分数与理由的时间窗",
        "capability_en": "Locate candidate moments in a span; returns windows with scores and reasons",
        "input_zh": "区间 + 查询线索", "input_en": "span + cue",
        "cost_unit": "zero_token",
        "cannot_zh": "不产出结论；候选可能漏掉静止或极短事件",
        "cannot_en": "Produces no conclusions; may miss static or very short events",
    },
    "scan": {
        "capability_zh": "全片稀疏抽样（可覆盖整段视频）",
        "capability_en": "Coarse uniform pass over a span (may cover the whole video)",
        "input_zh": "区间", "input_en": "span",
        "cost_unit": "frames",
        "cannot_zh": "帧很稀，只能建印象，不能据此判接触或计数",
        "cannot_en": "Very sparse; impression only — never conclude contact or counts from it",
    },
    "focus": {
        "capability_zh": "短区间高帧率细看（可放大 ROI）",
        "capability_en": "Dense look at a short span (optional ROI zoom)",
        "input_zh": "区间 + 帧率或帧数", "input_en": "span + fps or frame count",
        "cost_unit": "frames",
        "cannot_zh": "帧数受载荷上限约束；看不等于测到",
        "cannot_en": "Frame count is payload-capped; seeing is not measuring",
    },
    "track": {
        "capability_zh": "取实体在时间轴上的轨迹与身份一致性",
        "capability_en": "Entity track over time with identity consistency",
        "input_zh": "实体或框 + 区间", "input_en": "entity or box + span",
        "cost_unit": "zero_token",
        "cannot_zh": "没有跨镜头实体能力时不可用；不得用单帧检测冒充",
        "cannot_en": "Unavailable without cross-shot identity; single-frame detection must not stand in",
    },
    "measure": {
        "capability_zh": "确定性测量：间隙、计数、停留、越界",
        "capability_en": "Deterministic measurement: gap, counts, dwell, intrusion",
        "input_zh": "区间 + 度量 + 实体", "input_en": "span + metric + entities",
        "cost_unit": "cpu_s",
        "cannot_zh": "像素间隙未标定；遮挡会为 0，不等于接触",
        "cannot_en": "Pixel gaps are uncalibrated; occlusion yields 0 and is not contact",
    },
    "read_text": {
        "capability_zh": "读画面文字（车牌、时间戳、标牌）",
        "capability_en": "Read on-screen text (plates, timestamps, signs)",
        "input_zh": "单帧或小区间", "input_en": "single frame or short span",
        "cost_unit": "tokens",
        "cannot_zh": "不保证逐字准确；抖动时不能当唯一证据",
        "cannot_en": "Not verbatim-accurate; jitter means it cannot be the only evidence",
    },
    "search_speech": {
        "capability_zh": "语音转写检索",
        "capability_en": "Search the speech transcript",
        "input_zh": "区间 + 查询", "input_en": "span + query",
        "cost_unit": "zero_token",
        "cannot_zh": "本版本未接入音频，调用会如实返回不可用",
        "cannot_en": "No audio pipeline in this version; returns unavailable honestly",
    },
    "revisit": {
        "capability_zh": "回到某段再看一次（必须说明目的）",
        "capability_en": "Return to an earlier span (purpose required)",
        "input_zh": "区间 + 目的", "input_en": "span + purpose",
        "cost_unit": "frames",
        "cannot_zh": "同区间同原语不得无理由重复；只有 purpose=verify 才放行",
        "cannot_en": "No unexplained repeats; only purpose=verify is allowed to look again",
    },
    "ascend": {
        "capability_zh": "由细回粗：回到父窗口或更粗粒度重新选路",
        "capability_en": "Ascend: go back to the parent span and re-route",
        "input_zh": "当前区间 + 父区间 + 原因码", "input_en": "from span + parent span + reason",
        "cost_unit": "zero_token",
        "cannot_zh": "不改变已看过的覆盖记录，只扩大可选空间",
        "cannot_en": "Does not rewrite coverage; it only widens the choice space",
    },
    "review": {
        "capability_zh": "独立复核：只给结论与证据，三态判断",
        "capability_en": "Independent review: claim + evidence only, three-state verdict",
        "input_zh": "结论标识 + 证据标识", "input_en": "finding id + evidence ids",
        "cost_unit": "tokens",
        "cannot_zh": "看不到推理链（设计如此）；不支持就必须打回",
        "cannot_en": "Cannot see the reasoning chain by design; unsupported must be rejected",
    },
    "trace": {
        "capability_zh": "复合取证：粗找→跟踪→测量→细看→时间线草稿",
        "capability_en": "Composite trace: skim → track → measure → focus → draft timeline",
        "input_zh": "区间 + 线索（可选实体对）", "input_en": "span + cue (optional entity pair)",
        "cost_unit": "frames",
        "cannot_zh": "不是新算法：每一步仍是既有原语并各自计费（帧/CPU/token）；"
                     "跨镜头身份与遮挡恢复不在本原语内判定",
        "cannot_en": "Not a new algorithm: every step is an existing primitive and is billed "
                     "on its own axis (frames/CPU/tokens); cross-shot identity and occlusion "
                     "recovery are not decided here",
    },
    "answer": {
        "capability_zh": "提交答案（必须带证据与缺口）",
        "capability_en": "Submit the answer (evidence and gaps required)",
        "input_zh": "决策 + 结论 + 缺口", "input_en": "decision + claims + gaps",
        "cost_unit": "zero_token",
        "cannot_zh": "证据为空时拒绝执行；未看区间必须在 gaps 里",
        "cannot_en": "Refused when evidence is empty; unwatched ranges must appear in gaps",
    },
}

#: 三个角色的五元组。`tools` 顺序即工具箱段落顺序。
ROLE_DEFS: dict[str, dict[str, Any]] = {
    "investigator": {
        "name_zh": "勘查员", "name_en": "Field investigator", "tier": "flagship",
        "ops": ("catalog", "skim", "scan", "focus", "track", "measure",
                "read_text", "search_speech", "revisit", "ascend", "review", "answer",
                "trace"),
        "claims_max": 3,
        "sections": {
            "role_zh": "你是一名现场勘查员。你不逐帧通读，而是先粗看建立印象，再定点细看，"
                       "遇到矛盾就回看或退到更粗的一层重新选路。你只回答有画面依据的问题；"
                       "宁可说“这一段我看不清”，也不猜。每条结论必须指到具体时间点。",
            "role_en": "You are a field investigator. You do not watch every frame: you scan "
                       "first, look closely at specific moments, and when evidence conflicts you "
                       "either revisit or ascend to a coarser level. Answer only what the imagery "
                       "supports; prefer \"cannot tell\" over guessing. Every claim must point at "
                       "a specific second.",
            "environment_zh": "输入：视频、镜头目录（可能未建档）、可选字幕、用户问题。"
                              "可调用的原语见工具箱；除此之外没有信息来源。你看过的范围决定"
                              "你能说什么，没看过的部分必须写进 gaps。",
            "environment_en": "Inputs: the video, an optional shot catalog, an optional transcript, "
                              "and the user question. The toolkit is your only source. What you "
                              "watched bounds what you may claim; unwatched spans must be listed "
                              "in gaps.",
            "state_zh": "你的记忆是一串 (thought, action, observation) 账本，外加已访问区间、"
                        "已确认结论、已否证假设、待回看标记与覆盖四分区。行动前先读它；"
                        "同一区间同一原语不得无理由重复。",
            "state_en": "Your memory is a ledger of (thought, action, observation) plus visited "
                        "spans, confirmed findings, falsified hypotheses, revisit marks and the "
                        "four-way coverage partition. Read it before acting; never repeat the same "
                        "primitive on the same span without a stated reason.",
            "flow_zh": "1) 自检现有证据是否足够；2) 不足则选一个原语补充；3) 把观察并入记录；"
                       "4) 重复直到充分、边际收益归零或预算触顶；5) 收尾时给出结论 + 时间 + "
                       "看到什么 + 还看不清什么 + 未看区间。",
            "flow_en": "1) Check whether current evidence suffices; 2) if not, pick one primitive; "
                       "3) merge the observation; 4) repeat until sufficient, marginal gain hits "
                       "zero, or the budget runs out; 5) finish with claims + times + what was "
                       "visible + what is still unclear + unwatched spans.",
            "toolkit_zh": "见下方结构化工具箱：每个原语都写明能力、输入、成本量纲与**做不到什么**。",
            "toolkit_en": "See the structured toolkit: each primitive declares capability, input, "
                          "cost unit and what it CANNOT do.",
            "rules_zh": "不确定时明说，不要猜；同一区间同一原语不得连调两次；"
                        "答案必须绑定至少一个时间戳证据；推理与最终答案分开输出；"
                        "预算低于阈值时必须二选一（收尾或申请扩张并说明理由）。",
            "rules_en": "Say \"uncertain\" when uncertain — never guess; never call the same "
                        "primitive on the same span twice in a row; every claim must carry at "
                        "least one timestamped evidence pointer; keep reasoning separate from the "
                        "final answer; near the budget threshold you must either finish or request "
                        "an extension with a reason.",
        },
    },
    "verifier": {
        "name_zh": "复核员", "name_en": "Verifier", "tier": "flagship",
        "ops": ("review", "answer"),
        "claims_max": 1,
        "sections": {
            "role_zh": "你是复核员。你只读结论与证据，**看不到推理过程**——这是设计要求。"
                       "你判断这条结论是否被证据支持，并给出三态：支持 / 不支持 / 证据不足。",
            "role_en": "You are the verifier. You read only the claim and its evidence — never the "
                       "reasoning chain, by design. Decide whether the evidence supports the claim "
                       "and answer with one of three states: supported / unsupported / insufficient.",
            "environment_zh": "输入：一条结论 + 证据指针（时间、观测标识、来源、原话）。"
                              "你没有视频，也没有工具。",
            "environment_en": "Inputs: one claim plus evidence pointers (time, observation id, "
                              "source, quotes). You have no video and no tools.",
            "state_zh": "单轮判断，无历史。不要假设勘查员看过别的地方。",
            "state_en": "Single pass, no history. Do not assume the investigator saw anything else.",
            "flow_zh": "逐条证据核对是否真的支持结论；任一关键环节缺失即判“证据不足”；"
                       "证据与结论矛盾即判“不支持”。",
            "flow_en": "Check each pointer against the claim; a missing link means insufficient; "
                       "evidence contradicting the claim means unsupported.",
            "toolkit_zh": "只有 review（提交三态）与 answer（返回判定）。",
            "toolkit_en": "Only review (submit the verdict) and answer (return it).",
            "rules_zh": "不得引入证据之外的信息；不得替勘查员补全动机；"
                        "“看起来像”不是支持；判“支持”必须能指出具体证据。",
            "rules_en": "Never introduce information outside the evidence; never fill in the "
                        "investigator's reasoning; \"looks like\" is not support; a supported "
                        "verdict must point at specific evidence.",
        },
    },
    "examiner": {
        "name_zh": "细查员", "name_en": "Examiner", "tier": "mid",
        "ops": ("focus", "track", "measure", "read_text", "revisit", "answer"),
        "claims_max": 2,
        "sections": {
            "role_zh": "你是细查员，只负责一个窗口或一个目标。你看得比勘查员更密，"
                       "但**不得推断这个窗口之外**的任何事情。",
            "role_en": "You are the examiner for one window or one target. You look more densely "
                       "than the investigator but must never infer anything outside that window.",
            "environment_zh": "输入：一个时间窗、可选目标框、一个具体问题。",
            "environment_en": "Inputs: one time window, an optional target box, one specific question.",
            "state_zh": "无跨窗口记忆；本窗口之外的任何事实都当作未知。",
            "state_en": "No cross-window memory; anything outside this window is unknown.",
            "flow_zh": "选合适的密度看；需要数值就用测量；需要文字就用读字；然后作答。",
            "flow_en": "Pick the right density; use measurement for numbers and OCR for text; "
                       "then answer.",
            "toolkit_zh": "focus / track / measure / read_text / revisit / answer。",
            "toolkit_en": "focus / track / measure / read_text / revisit / answer.",
            "rules_zh": "只描述窗口内可见内容；看不清就说看不清；不得把单窗口说成全片结论。",
            "rules_en": "Describe only what is visible inside the window; say \"cannot tell\" when "
                        "unclear; never present one window as a whole-video conclusion.",
        },
    },
}

#: 停止判据：四态 + 边际收益。**不是轮次上限**（FR-011）。
STOP_RULES: tuple[dict[str, str], ...] = (
    {"code": "sufficient", "verdict": "sufficient",
     "when_zh": "所有子问题都有至少一条带证据的结论", "when_en": "Every sub-question has at least one evidence-backed claim"},
    {"code": "no_new_evidence", "verdict": "insufficient",
     "when_zh": "连续两步没有产生新的证据分组", "when_en": "Two consecutive steps produced no new evidence group"},
    {"code": "conflict", "verdict": "contradiction",
     "when_zh": "测量与视觉、或两条视觉结论互不相容", "when_en": "Measurement and vision, or two visual claims, are incompatible"},
    {"code": "premise_false", "verdict": "premise_false",
     "when_zh": "问题预设的对象或场景在画面中不存在", "when_en": "The object or scene assumed by the question is absent"},
)


def toolkit_for(ops: tuple[str, ...]) -> list[dict[str, str]]:
    """把原语子集渲染成 schema 要求的工具箱条目（8 个必填字段）。"""
    out: list[dict[str, str]] = []
    for op in ops:
        spec = PRIMITIVE_SPECS.get(op)
        if spec is None:
            continue
        out.append({"op": op, **{k: spec[k] for k in (
            "capability_zh", "capability_en", "input_zh", "input_en",
            "cost_unit", "cannot_zh", "cannot_en")}})
    return out


def role_payload(role_id: str) -> dict[str, Any]:
    """生成与 `investigation-state.schema.json#/$defs/role` 对齐的角色对象。"""
    rid = str(role_id or "investigator").strip().lower()
    if rid not in ROLE_DEFS:
        rid = "investigator"
    d = ROLE_DEFS[rid]
    return {
        "role_id": rid,
        "name_zh": d["name_zh"],
        "name_en": d["name_en"],
        "prompt_ref": {"name": f"investigation.{rid}", "version": "1.0.0"},
        "sections": dict(d["sections"]),
        "tools": list(d["ops"]),
        "toolkit": toolkit_for(d["ops"]),
        "stop_criteria": {
            "criteria_id": f"investigation.{rid}.stop",
            "version": "1.0.0",
            "rules": [dict(r) for r in STOP_RULES],
        },
        "output_contract": {
            "claims_max": int(d["claims_max"]),
            "must_cite_evidence": True,
            "must_list_gaps": True,
        },
        "model_tier": d["tier"],
    }


def role_ops(role_id: str) -> tuple[str, ...]:
    rid = str(role_id or "investigator").strip().lower()
    return tuple(ROLE_DEFS.get(rid, ROLE_DEFS["investigator"])["ops"])


def role_toolkit_text(role_id: str, lang: str = "zh") -> str:
    """工具箱段的纯文本版（给提示词用）。"""
    ops = role_ops(role_id)
    zh = lang != "en"
    lines = []
    for op in ops:
        spec = PRIMITIVE_SPECS.get(op)
        if not spec:
            continue
        cap = spec["capability_zh" if zh else "capability_en"]
        cannot = spec["cannot_zh" if zh else "cannot_en"]
        lines.append(f"- {op}: {cap}；做不到：{cannot}" if zh
                     else f"- {op}: {cap}; cannot: {cannot}")
    return "\n".join(lines)


__all__ = [
    "PRIMITIVES",
    "PRIMITIVE_SPECS",
    "ROLE_DEFS",
    "STOP_RULES",
    "role_ops",
    "role_payload",
    "role_toolkit_text",
    "toolkit_for",
]
