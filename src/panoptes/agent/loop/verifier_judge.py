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


def build_judge(
    resolved,
    *,
    lang: str = "zh",
    model: str | None = None,
    timeout_s: float = 60.0,
    max_tokens: int = 2400,
):
    """Compatibility factory for the verifier role; unavailable means unreviewed.

    ``max_tokens`` defaults to 2400 because always-thinking vision models
    (such as ``glm-5.3-flash``, which rejects ``thinking={"type": "disabled"}``)
    consume ``reasoning_content`` tokens before emitting the JSON verdict in
    ``content``.
    """
    if resolved is None or not getattr(resolved, "configured", False):
        return None
    chosen_model = str(
        model
        or getattr(resolved, "fast_model", "")
        or getattr(resolved, "strong_model", "")
        or ""
    )
    if not chosen_model:
        return None
    from ...llm.client import LLMClient, RunConfig
    from ...llm.credentials import Gateway
    from ...agent.roles import verifier

    client = LLMClient(
        Gateway(base_url=resolved.base_url, api_key=resolved.api_key, source=getattr(resolved, "source", "")),
        RunConfig(
            lang=lang, timeout_s=float(timeout_s), max_retries=2,
            fast_model=chosen_model, strong_model=chosen_model,
        ),
    )

    def judge(context: dict) -> str:
        prompt = verifier.render_prompt(context, lang=lang)
        density_rule = (
            "\n\n[Evidence Resolution Precedence (049)]: L4 deterministic measurement / L3 native ROI zoom "
            "> L2 dense_frames (>=1fps) > L1 coarse scan/contact_sheet (<0.5fps). "
            "When high-density dense_frames or zoom contradicts a sparse coarse scan on an overlapping interval, "
            "trust the higher-density frames and do NOT reject the claim as self-contradictory."
            if str(lang).lower().startswith("en") else
            "\n\n【证据分辨率裁决阶梯（049）】：L4 确定性测量 / L3 原生像素 zoom > L2 高密连续帧 dense_frames（≥1fps） > L1 接触表/稀疏粗扫（<0.5fps）。"
            "同一时间段内若高密度连续细看或局部放大与 30–40 秒间隔的稀疏粗扫结论不一致，应以更高密度的连续帧/放大证据为准，不得因粗扫误报而将细看结论判为自相矛盾。"
        )
        prompt_with_rule = prompt + density_rule
        frames, texts = _readable_content(context.get("reads") or ())
        if frames:
            # T172：内容复核必须真的看到像素。若同轮还读取了检测/测量等非图像证据摘要，
            # 一并附入多模态提示，保证复核员同时核对像素与工具证据。
            vision_prompt = (
                prompt_with_rule + "\n\n【已读取的证据内容】\n" + "\n".join(texts)
                if texts else prompt_with_rule
            )
            result = client.call_vision(
                frames, vision_prompt, model=chosen_model, max_tokens=int(max_tokens),
                timeout=float(timeout_s), temperature=0.0)
        elif texts:
            result = client.call_text(
                [{"role": "user", "content": prompt_with_rule + "\n\n【已读取的证据内容】\n" + "\n".join(texts)}],
                model=chosen_model, max_tokens=int(max_tokens), timeout=float(timeout_s), temperature=0.0)
        else:
            # 没有可读内容就不能声称复核过：让上层把该层记为 not_performed，
            # 而不是把"没看像素"记成 performed。
            raise RuntimeError("reviewer_content_not_readable")
        judge.usage.append(result)
        judge.image_counts.append(len(frames))
        if not getattr(result, "ok", False):
            raise RuntimeError("reviewer_call_failed")
        return str(getattr(result, "text", "") or "")

    judge.usage = []
    judge.image_counts = []
    judge.model = chosen_model
    judge.prompt_version = verifier.PROMPT_VERSION
    return judge


#: 一次内容复核最多带多少帧（宪法性能基线：标准档 ≤45 帧，叙事档 ≤90 帧）。
MAX_REVIEW_FRAMES = 24


def _readable_content(reads) -> tuple[list[str], list[str]]:
    """Split the review reads into (frames, texts).

    A content review that cannot point at a single readable byte has not
    reviewed anything; the caller turns that into an explicit unreviewed
    result instead of a silent pass.
    """
    frame_groups: list[list[str]] = []
    texts: list[str] = []
    for read in reads or ():
        content = getattr(read, "content", None)
        if content is None and isinstance(read, dict):
            content = read.get("content")
        if content is None:
            continue
        if isinstance(content, str):
            if _looks_like_frame(content):
                frame_groups.append([content])
            else:
                texts.append(content)
            continue
        if isinstance(content, dict):
            for key in ("frames", "frames_b64", "images"):
                value = content.get(key)
                if isinstance(value, (list, tuple)):
                    group = [str(item) for item in value if isinstance(item, str)]
                    if group:
                        frame_groups.append(group)
                    break
            tool_tag = str(content.get("tool") or "")
            params = content.get("parameters") if isinstance(content.get("parameters"), dict) else {}
            win_tag = (
                f" {params.get('start_s')}–{params.get('end_s')}s"
                if params.get("start_s") is not None and params.get("end_s") is not None
                else ""
            )
            frames_tag = f" {params.get('frames')}f" if params.get("frames") else ""
            prefix = f"[{tool_tag}{win_tag}{frames_tag}] " if tool_tag else ""
            for key in ("observation", "text", "texts", "content", "value", "ocr", "detections"):
                value = content.get(key)
                if isinstance(value, str) and value.strip():
                    texts.append(prefix + value)
                    break
            continue
        if isinstance(content, (list, tuple)):
            group = []
            for item in content:
                if not isinstance(item, str):
                    continue
                if _looks_like_frame(item):
                    group.append(item)
                else:
                    texts.append(item)
            if group:
                frame_groups.append(group)
    frames: list[str] = []
    if len(frame_groups) == 1:
        frames = frame_groups[0][:MAX_REVIEW_FRAMES]
    elif frame_groups:
        quota = max(1, MAX_REVIEW_FRAMES // len(frame_groups))
        selected: list[str] = []
        for group in frame_groups:
            if len(group) <= quota:
                selected.extend(group)
            else:
                step = (len(group) - 1) / max(1, quota - 1) if quota > 1 else 0.0
                for idx in range(quota):
                    selected.append(group[min(len(group) - 1, round(idx * step))])
        frames = selected[:MAX_REVIEW_FRAMES]
    return frames, texts


def _looks_like_frame(value: str) -> bool:
    """Base64 JPEG payloads are long; short strings are text, not pixels."""
    stripped = value.strip()
    return len(stripped) > 256


def cost_entries(judge) -> list[dict]:
    """Project actual verifier calls; unknown usage remains null."""
    from . import cost as cost_mod

    entries = []
    counts = list(getattr(judge, "image_counts", None) or [])
    for index, usage in enumerate(getattr(judge, "usage", None) or []):
        latency = getattr(usage, "latency_s", None)
        image_count = counts[index] if index < len(counts) else 0
        entries.append(cost_mod.new_entry(
            role="verifier",
            status="ok" if getattr(usage, "ok", False) else "error",
            model=str(getattr(judge, "model", "") or ""),
            prompt_version=str(getattr(judge, "prompt_version", "") or ""),
            input_tokens=getattr(usage, "input_tokens", None),
            output_tokens=getattr(usage, "output_tokens", None),
            image_count=int(image_count or 0),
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
