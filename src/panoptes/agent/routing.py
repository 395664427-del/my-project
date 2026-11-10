"""快/深路由：把"这一轮要多快回答、为什么"变成可解释、可审计的单一判定点（011/012）。

为什么要独立成模块：路由以前散在三处——界面模式（analysis/deep）、
`select_ladder()` 的档位、`_deep_requested()` 的深推理开关。三处各说各话的结果是
用户看到"视频分析"却以为平台只会浅看，而平台其实一直在按题型自动判档。
现在只有一条判定链：

    提示词 → 意图/题型（intent） → 档位（select_ladder） → 深推理开关（deep_decision）

界面默认 `auto`：不预设快或深，交给上面这条链判定；用户显式选 `analysis`/`deep`
时仍然尊重（宪法 IX：显式选择直接执行，不拿内部档位当闸门）。
本模块**只做判定与解释**，不执行任何取证，也不引入 core 的依赖（避免循环导入）。
"""

from __future__ import annotations

#: 一道题的"证据顺序"题型：单帧答不了，需要跨时间取证。
SEQUENCE_QUESTION_TYPES = ("T2", "T3", "T4", "T5", "T6", "T7")

#: 理由码 → 双语解释。界面把这段文字当"协同链第一步"展示，
#: 用户不需要猜模式按钮背后的规则（宪法 IV：双语完备；宪法 V：不夸大）。
REASONS: dict[str, tuple[str, str]] = {
    "forced_fast": (
        "你选择了「视频分析」：本轮只做单轮抽帧/直接回答，不进入多轮取证。",
        "You chose “Video analysis”: this turn does a single observation pass, no multi-round evidence loop.",
    ),
    "forced_deep": (
        "你选择了「深度推理」：单视频问题进入多轮取证循环（仍是观察档，不做事件定性）。",
        "You chose “Deep reasoning”: single-video questions enter a multi-round evidence loop "
        "(still observation-level, not an event determination).",
    ),
    "explicit_deep": (
        "问题明确要求深入查看，自动进入多轮取证。",
        "The question explicitly asks for a closer look; running the multi-round evidence loop.",
    ),
    "agent_explore": (
        "开放问题：agent 自主先粗看全片，再对可疑段精看；回答只做观察，不直接定性。",
        "Open question: the agent scans the video, then looks closer at suspicious windows; "
        "the answer is observational, not a determination.",
    ),
    "agent_loop": (
        "有视频：默认进入同一条 Video Agent Loop（粗看→定位→精看），不按题型切换引擎。",
        "Video attached: the same Video Agent Loop runs (coarse → locate → fine) instead of "
        "switching engines by question type.",
    ),
    "look_requested": (
        "问题要求看画面细节：对相关窗口取证（不一定跑全片轮次）。",
        "The question asks to look at visual detail: inspect the relevant window(s) "
        "(not necessarily whole-video rounds).",
    ),
    "explicit_window": (
        "问题点名了具体秒数：直接对该窗口取证，不跑全片轮次。",
        "The question names explicit seconds: inspect that window directly instead of running "
        "whole-video rounds.",
    ),
    "prompt_requests_depth": (
        "提示词要求逐帧/细致核查，自动进入多轮取证。",
        "The prompt asks for frame-by-frame or detailed checking; running the multi-round evidence loop.",
    ),
    "question_type_needs_sequence": (
        "问题涉及时序/因果/过程，且该视频已有分段索引：自动走多轮取证。",
        "The question concerns sequence/causality/process and the video already has a segment index: "
        "running the multi-round evidence loop.",
    ),
    "index_missing": (
        "该视频还没有分段索引：本轮先单轮抽帧观察；建索引后可自动深推理。",
        "This video has no segment index yet: a single observation pass this turn; once indexed, "
        "deep reasoning can run automatically.",
    ),
    "single_pass_sufficient": (
        "问题用单帧/单次观察就能回答：走单轮观察，省时省钱。",
        "A single frame/observation answers this question: single pass, cheaper and faster.",
    ),
    "vision_unavailable": (
        "当前模型档案不支持图像或没有可用模型：本轮不观察画面（这不代表画面里没有）。",
        "The current model profile does not accept images, or no model is configured: no frames were "
        "observed this turn (that does not mean nothing was there).",
    ),
    "deep_disabled_by_setting": (
        "服务端关闭了自动深推理：本轮走单轮观察（显式“深度推理”仍可用）。",
        "Automatic deep reasoning is disabled on the server: single observation pass this turn "
        "(explicit “Deep reasoning” still works).",
    ),
    "event_level_task": (
        "事件级判断需要 L0 免费信号 + 测量 + 证据链：生成分析计划，确认后走管线。",
        "Event-level determination needs L0 free signals + measurement + an evidence chain: a plan is "
        "prepared and the pipeline runs after you confirm.",
    ),
    "need_clarification": (
        "信息不足（缺视频/检查项）：先澄清，不空跑管线。",
        "Not enough information (missing video or target): clarify first instead of running a pipeline blind.",
    ),
    "retrieve": (
        "检索类问题：在已有视频与产物里检索，不重新分析。",
        "A retrieval question: search existing videos/artifacts without re-analysis.",
    ),
    "read_report": (
        "读取已有报告与证据，不重新分析。",
        "Read the existing report and evidence without re-analysis.",
    ),
    "direct_answer": (
        "不需要看画面：按平台能力/视频元数据直接回答，本轮未查看视频。",
        "No frames needed: answered from platform capabilities/video metadata; no frames were viewed.",
    ),
    "multi_video": (
        "多视频/多摄像头调查需要统一时间线：走 A4。",
        "A multi-video/multi-camera investigation needs a unified timeline: running A4.",
    ),
    "multi_video_for_each": (
        "多视频：对每段视频调用同一条 Video Agent Loop，再按三态合并与统一时间线输出。",
        "Multiple videos: the same Video Agent Loop runs once per video, then results are "
        "merged as tri-state with a unified timeline.",
    ),
    "out_of_scope": (
        "超出平台能力范围：直接说明边界，不空跑管线。",
        "Outside the platform's capabilities: state the boundary instead of running a pipeline.",
    ),
    "write_action": (
        "写操作提案：生成计划，确认后才执行。",
        "A write action: a plan is prepared and only executed after you confirm.",
    ),
}

#: 档位 → 未进入深推理时的执行形态（界面用它在协同链上显示"实际走了什么"）。
_EXECUTED_BY_LEVEL = {"A0": "answer", "A1": "retrieval", "A3": "pipeline", "A4": "pipeline"}


def explain(code: str, lang: str = "zh") -> str:
    """理由码 → 用户语言的一句话；未知码如实回退到码本身（不编造解释）。"""
    zh, en = REASONS.get(code, (code, code))
    return en if lang == "en" else zh


def deep_decision(*, reasoning_mode: str, settings_enabled: bool, vision_ok: bool,
                  prompt_requests_depth: bool, has_index: bool,
                  question_type: str) -> tuple[bool, str]:
    """A2 档位内的快/深判定：返回 `(是否深推理, 理由码)`。

    顺序即优先级：显式模式 > 服务端开关 > 可用性 > 提示词 > 索引 > 题型。
    每一步都能落到一个理由码，界面因此永远能说清"为什么这么快/为什么进深推理"。
    """
    mode = (reasoning_mode or "auto").lower()
    if mode == "off":
        return False, "forced_fast"
    if mode == "deep":
        return True, "forced_deep"
    if not settings_enabled:
        return False, "deep_disabled_by_setting"
    if not vision_ok:
        return False, "vision_unavailable"
    if prompt_requests_depth:
        return True, "prompt_requests_depth"
    if not has_index:
        return False, "index_missing"
    if str(question_type or "") in SEQUENCE_QUESTION_TYPES:
        return True, "question_type_needs_sequence"
    return False, "single_pass_sufficient"


def record(*, requested: str, level: str, executed: str, reason_code: str,
           intent: str = "", question_type: str = "", video_count: int = 0,
           has_index: bool | None = None, prompt_requests_depth: bool = False,
           vision_ok: bool | None = None) -> dict:
    """本轮路由事实（写进聊天 payload / 运行记录，报告与工作台都能复核）。

    `signals` 只放**本轮真正用到**的判定输入；没用到的（例如 A0 不查索引）留 None，
    界面就不会把"没查"显示成"没有"（宪法 V）。
    """
    requested = (requested or "auto").lower()
    policy = ("forced_deep" if requested == "deep"
              else "forced_fast" if requested in ("analysis", "off") else "auto")
    return {
        "schema_version": "routing@1",
        "requested": requested,
        "policy": policy,
        "level": level,
        "executed": executed,
        "reason_code": reason_code,
        "reason": {"zh": explain(reason_code, "zh"), "en": explain(reason_code, "en")},
        "signals": {
            "intent": intent,
            "question_type": question_type,
            "video_count": int(video_count or 0),
            "has_index": has_index,
            "prompt_requests_depth": bool(prompt_requests_depth),
            "vision_available": vision_ok,
        },
    }


def executed_for_level(level: str, *, deep: bool = False, loop: bool = False) -> str:
    # T-20261110-02：有视频的主路径统一显示 agent_loop（粗看→定位→精看），
    # 不再用 observe/deep 两套标签暗示两套引擎。
    if loop:
        return "agent_loop"
    if deep:
        return "deep"
    return _EXECUTED_BY_LEVEL.get(level, "observe")


def reason_for_level(level: str, *, intent: str = "", has_task: bool = False,
                     unsupported: bool = False) -> str:
    """非 A2 档位的理由码（A2 由 `deep_decision` 给出）。"""
    if unsupported:
        return "direct_answer"
    if level == "A1":
        return "read_report" if has_task else "retrieve"
    if level in ("A3", "A4"):
        if intent == "act":
            return "write_action"
        if level == "A4":
            return "multi_video"
        return "event_level_task"
    if level == "A0":
        return "need_clarification" if intent == "clarify" else "direct_answer"
    return "single_pass_sufficient"


def mode_label(mode: str, lang: str = "zh") -> str:
    """对外口径（与界面模式按钮同名，便于对照）。"""
    labels = {
        "auto": ("自动（Agent 判档）", "Auto (agent decides)"),
        "analysis": ("视频分析", "Video analysis"),
        "deep": ("深度推理", "Deep reasoning"),
        "statistics": ("交通流统计", "Traffic flow stats"),
        "monitoring": ("区域监测", "Zone monitoring"),
    }
    zh, en = labels.get((mode or "").lower(), (mode, mode))
    return en if lang == "en" else zh
