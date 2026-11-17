"""043 T107 verifier-judge facade for actual multimodal content review.

The implementation is owned by :mod:`panoptes.agent.session.verify`; this module
only exposes that judge contract and never adds a second reviewer or planner.
"""
from ..session.verify import (
    ProducerIdentity,
    ReviewerIdentity,
    SessionVerificationResult,
    VerificationReopen,
    apply_verification,
    apply_verification_to_citation,
    citation_content_support,
    verification_record_payload,
    verify_claim,
    verify_session_claim,
)


def build_judge(resolved, *, lang: str = "zh", timeout_s: float = 60.0, max_tokens: int = 400):
    """Compatibility factory for the legacy verifier role; unavailable means unreviewed."""
    if resolved is None or not getattr(resolved, "configured", False):
        return None
    model = str(getattr(resolved, "fast_model", "") or getattr(resolved, "strong_model", "") or "")
    if not model:
        return None
    from ...llm.client import LLMClient, RunConfig
    from ...llm.credentials import Gateway
    from ...agent.roles import verifier

    client = LLMClient(
        Gateway(base_url=resolved.base_url, api_key=resolved.api_key, source=getattr(resolved, "source", "")),
        RunConfig(lang=lang, timeout_s=float(timeout_s), max_retries=0, fast_model=model, strong_model=model),
    )

    def judge(context: dict) -> str:
        prompt = verifier.render_prompt(context, lang=lang)
        result = client.call_text(
            [{"role": "user", "content": prompt}], model=model,
            max_tokens=int(max_tokens), timeout=float(timeout_s), temperature=0.0,
        )
        judge.usage.append(result)
        if not getattr(result, "ok", False):
            raise RuntimeError("reviewer_call_failed")
        return str(getattr(result, "text", "") or "")

    judge.usage = []
    judge.model = model
    judge.prompt_version = verifier.PROMPT_VERSION
    return judge


def cost_entries(judge) -> list[dict]:
    """Project actual verifier calls; unknown usage remains null."""
    from . import cost as cost_mod

    entries = []
    for usage in getattr(judge, "usage", None) or []:
        latency = getattr(usage, "latency_s", None)
        entries.append(cost_mod.new_entry(
            role="verifier",
            status="ok" if getattr(usage, "ok", False) else "error",
            model=str(getattr(judge, "model", "") or ""),
            prompt_version=str(getattr(judge, "prompt_version", "") or ""),
            input_tokens=getattr(usage, "input_tokens", None),
            output_tokens=getattr(usage, "output_tokens", None),
            image_count=0,
            wall_ms=(float(latency) * 1000.0) if latency is not None else None,
            error_type=None if getattr(usage, "ok", False) else "reviewer_error",
        ))
    return entries

__all__ = [
    "ProducerIdentity",
    "ReviewerIdentity",
    "SessionVerificationResult",
    "VerificationReopen",
    "apply_verification",
    "apply_verification_to_citation",
    "build_judge",
    "cost_entries",
    "citation_content_support",
    "verification_record_payload",
    "verify_claim",
    "verify_session_claim",
]
