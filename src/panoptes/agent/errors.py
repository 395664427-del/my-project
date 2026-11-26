"""稳定错误分类与诚实降级（011 FR-075；contracts/error-taxonomy.md）。

**为什么不直接抛 ValueError**：HTTP 层、CLI、MCP/A2A 与运行记录必须对同一个失败
使用同一个 code；“不可用”“无结果”“未检出”“被跳过”混用会把失败写成成功。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class ErrorSpec:
    code: str
    status: int
    retryable: bool
    zh: str
    en: str
    category: str = "error"


ERRORS: dict[str, ErrorSpec] = {
    "unsupported": ErrorSpec(
        "unsupported", 422, False, "超出平台当前能力范围。", "Outside the platform's current capabilities.",
        "refusal"),
    "clarification_required": ErrorSpec(
        "clarification_required", 200, False, "还需要补充关键信息才能继续。",
        "More information is required before continuing.", "clarification"),
    "invalid_input": ErrorSpec(
        "invalid_input", 422, False, "参数或格式不合法。", "The input is invalid.", "error"),
    "not_found": ErrorSpec(
        "not_found", 404, False, "资源不存在或当前账号无权访问。",
        "The resource does not exist or is not accessible.", "error"),
    "permission_denied": ErrorSpec(
        "permission_denied", 403, False, "当前角色或确认状态不足以执行该操作。",
        "The role or confirmation state is insufficient.", "error"),
    "confirmation_required": ErrorSpec(
        "confirmation_required", 409, False, "该操作需要用户确认后才能执行。",
        "This action requires user confirmation.", "confirmation"),
    "confirmation_expired": ErrorSpec(
        "confirmation_expired", 409, True, "确认已过期或计划已变更，请重新确认。",
        "The confirmation expired or the plan changed; confirm again.", "confirmation"),
    "capability_unavailable": ErrorSpec(
        "capability_unavailable", 503, True, "所需能力当前不可用。",
        "The required capability is unavailable.", "degradation"),
    "model_not_configured": ErrorSpec(
        "model_not_configured", 422, False, "没有可用的模型档案，或档案未通过多模态测试。",
        "No model profile is configured, or it has not passed the multimodal test.", "degradation"),
    "vision_unavailable": ErrorSpec(
        "vision_unavailable", 503, True, "当前模型档案不支持图像输入，无法观察画面。",
        "The selected model profile does not accept images, so the frame cannot be observed.",
        "degradation"),
    "index_unavailable": ErrorSpec(
        "index_unavailable", 503, True, "检索/索引服务不可用；这不等于“没有结果”。",
        "Retrieval/indexing is unavailable; this is not the same as no results.", "degradation"),
    "timeout": ErrorSpec(
        "timeout", 504, True, "操作超时。", "The operation timed out.", "degradation"),
    "budget_exceeded": ErrorSpec(
        "budget_exceeded", 429, False, "调用/token/成本/并发预算已用尽。",
        "The call/token/cost/concurrency budget is exhausted.", "degradation"),
    "rate_limited": ErrorSpec(
        "rate_limited", 429, True, "请求过于频繁，请稍后重试。",
        "Too many requests; retry after a short delay.", "error"),
    "degraded": ErrorSpec(
        "degraded", 200, False, "结果已降级完成，影响范围见降级记录。",
        "The result was produced in degraded mode; see the degradation record.", "degradation"),
    "model_error": ErrorSpec(
        "model_error", 502, True, "模型网关错误或返回无效响应。",
        "The model gateway failed or returned an invalid response.", "degradation"),
    "parse_error": ErrorSpec(
        "parse_error", 502, True, "结构化输出解析失败；已按声明重试/降级。",
        "Structured output could not be parsed; retry/degradation was applied.", "degradation"),
    "output_truncated": ErrorSpec(
        "output_truncated", 200, True, "模型输出在 token 上限处被截断；结论不完整。",
        "Model output was truncated at the token limit; the result is incomplete.",
        "degradation"),
    "evidence_insufficient": ErrorSpec(
        "evidence_insufficient", 200, False, "证据不足，只能标记为疑似/未验证。",
        "Evidence is insufficient; the claim remains suspected/unverified.", "evidence"),
    "citation_unresolved": ErrorSpec(
        "citation_unresolved", 422, False, "引用断链或超出当前账号权限，已阻止发布。",
        "A citation is broken or unauthorized; publication was blocked.", "evidence"),
    "action_failed": ErrorSpec(
        "action_failed", 502, True, "外部动作失败；已记录副作用状态。",
        "The external action failed; side-effect state was recorded.", "action"),
    "internal": ErrorSpec(
        "internal", 500, True, "内部错误。", "Internal error.", "error"),
}

#: 失败绝不能被写成“未检出/无异常”的路径；测试据此枚举。
NEVER_AS_NO_FINDING = {
    "capability_unavailable", "model_not_configured", "vision_unavailable",
    "index_unavailable", "timeout", "budget_exceeded", "model_error", "parse_error",
    "output_truncated",
}


class AgentError(RuntimeError):
    def __init__(self, code: str, *, detail: str = "", status: int | None = None,
                 retryable: bool | None = None, **details: Any) -> None:
        spec = ERRORS.get(code) or ERRORS["internal"]
        self.code = code if code in ERRORS else "internal"
        self.spec = spec
        self.status = int(status if status is not None else spec.status)
        self.retryable = bool(spec.retryable if retryable is None else retryable)
        self.detail = detail
        self.details = details
        super().__init__(detail or code)

    def messages(self, lang: str = "zh") -> tuple[str, str]:
        return self.spec.zh, self.spec.en

    def payload(self, *, request_id: str = "", lang: str = "zh") -> dict:
        zh, en = self.messages(lang)
        return {
            "error": {
                "code": self.code,
                "message": zh if lang != "en" else en,
                "message_en": en,
                "request_id": request_id,
                "lang": lang,
                "retryable": self.retryable,
                "details": self.details,
            }
        }


@dataclass
class Degradation:
    code: str
    reason: str
    step: str = ""
    capability: str = ""
    impact: str = ""
    attempted: list[str] = field(default_factory=list)
    retryable: bool = False

    def as_record(self) -> dict:
        return {
            "code": self.code, "reason": self.reason, "step": self.step,
            "capability": self.capability, "impact": self.impact,
            "attempted": self.attempted, "retryable": self.retryable,
        }


def degradation(code: str, reason: str, *, step: str = "", capability: str = "",
                impact: str = "", attempted: list[str] | None = None) -> dict:
    spec = ERRORS.get(code)
    return Degradation(
        code=code if spec else "degraded",
        reason=reason, step=step, capability=capability, impact=impact,
        attempted=attempted or [], retryable=bool(spec.retryable if spec else False),
    ).as_record()


def is_never_no_finding(code: str) -> bool:
    return code in NEVER_AS_NO_FINDING


def all_codes() -> list[str]:
    return sorted(ERRORS)
