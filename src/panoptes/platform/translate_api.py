"""运行时翻译 API（对齐 DSH 的 translator Remote 方法）。

**这是兜底通道，不是双语的主路径。**

主路径是「产物层原生双语」：Agent 回答 `{zh,en}`、报告一次产出 `report.zh.md` /
`report.en.md`、事件字段成对出现。这些**不需要翻译**，界面按语言直接取。

这里处理的是主路径覆盖不到的三类文本：

1. 产物层暂时没双语的文本（模型原话、实体描述、裁决原话）；
2. 用户提问、粘贴的文本；
3. 旧版本产物正文（只有 `report.md`）。

**诚实边界**：译文是**机器翻译**，不是模型原话。证据类字段（帧区间 / 测量值 /
模型原话）**不得**只给译文——要保留原文并列，界面也必须能切回原文。
本接口因此只返回译文，**不替换**任何既有字段。

其它约束与 DSH 一致：单次 ≤ `max_text_chars`（调用方分片）、失败不重试、
不换提供方、结果按 (原文, 源语言, 目标语言, 提供方, 配方) 精确缓存复用。
"""

from __future__ import annotations

import json
from typing import Any, Callable

import requests
from fastapi import Request

from ..i18n import translator as translator_mod
from ..i18n.translator import (
    RECIPE_VERSION,
    TranslationError,
    TranslationSpec,
    Translator,
    build_gateway_prompt,
    guess_source_language,
    parse_anonymous_response,
    anonymous_request,
)

#: 提供方 → 稳定错误码 → HTTP 状态。
_ERROR_STATUS = {
    "translation_text_limit": 422,
    "translation_empty_text": 422,
    "translation_same_language": 422,
    "translation_unknown_provider": 422,
    "translation_disabled": 503,
    "translation_unavailable": 503,
    "translation_timeout": 504,
    "translation_request_failed": 502,
    "translation_http_error": 502,
    "translation_invalid_response": 502,
}


def _error_status(code: str) -> int:
    return _ERROR_STATUS.get(code, 502)


def self_extra(code: str, settings: Any) -> dict:
    """错误文案插值：`translation_text_limit` 需要把上限告诉调用方。"""
    if code == "translation_text_limit":
        return {"limit": int(getattr(settings, "translation_max_text_chars", 0))}
    return {}


async def _body(request: Request) -> dict:
    try:
        data = await request.json()
    except Exception:  # noqa: BLE001 —— 非 JSON 请求体按空体处理
        return {}
    return data if isinstance(data, dict) else {}


def mount_translate_api(
    app: Any,
    *,
    settings: Any,
    db: Any,
    box: Any,
    principal_of: Callable[[Request], Any],
    lang_response: Callable[..., Any],
    lang_of: Callable[..., str],
    api_error: type[Exception],
    audit: Callable[..., Any] | None = None,
    run_in_threadpool: Callable[..., Any] | None = None,
) -> None:
    """挂载 `/api/translate` 与 `/api/translate/capabilities`。"""

    def _gateway_translate(spec: TranslationSpec, profile_id: str, lang: str,
                           user_id: str) -> str:
        """走平台**已配置**的模型档案做一次独立请求（不进主对话上下文）。"""
        from ..agent.core import _resolve_model
        from ..config import RunConfig
        from ..llm.client import LLMClient
        from ..llm.credentials import Gateway

        resolved, err = _resolve_model(
            db, settings, box, user_id=user_id, lang=lang, profile_id=profile_id)
        if not resolved or not getattr(resolved, "configured", False):
            raise TranslationError("translation_unavailable", err or "no model profile configured")
        model = str(getattr(resolved, "fast_model", "") or "")
        if not model:
            raise TranslationError("translation_unavailable", "model profile has no fast model")
        client = LLMClient(
            Gateway(base_url=resolved.base_url, api_key=resolved.api_key,
                    source=getattr(resolved, "source", "")),
            RunConfig(lang=lang, timeout_s=float(settings.translation_timeout_s),
                      max_retries=0, fast_model=model, strong_model=model),
        )
        max_tokens = min(8192, max(1024, int(len(spec.text) * 1.6) + 256))
        try:
            result = client.call_text(
                build_gateway_prompt(spec), model=model, max_tokens=max_tokens,
                timeout=float(settings.translation_timeout_s))
        except requests.exceptions.Timeout as exc:
            raise TranslationError("translation_timeout", type(exc).__name__) from exc
        if not getattr(result, "ok", False):
            err = str(getattr(result, "error", "") or "")
            # LLMClient 重试耗尽后把超时吞进 error 文案（"Read timed out" /
            # "ConnectTimeout" / "(read timeout=…)"）：按稳定码映射成 504，
            # 不冒充普通请求失败，让调用方能区分"再试一次"与"配置有问题"。
            low = err.lower()
            if "timed out" in low or "timeout" in low:
                raise TranslationError("translation_timeout", err[:120])
            raise TranslationError("translation_request_failed", err[:120])
        if getattr(result, "truncated", False):
            # 宪法 Principle V：max_tokens 触顶的半截译文**不是完整译文**。
            # 拒绝并且绝不上抛给缓存层——否则重复点击永远命中截断缓存。
            raise TranslationError("translation_invalid_response",
                                   "translation truncated by max_tokens")
        text = str(getattr(result, "text", "") or "")
        if text.startswith("[仅思考无正文]"):
            # client._parse_response 对"只有 reasoning_content 没有正文"的诊断占位
            # （正常伴随 truncated=True，这里再认一次占位串本身）：不是译文，拒绝。
            raise TranslationError("translation_invalid_response",
                                   "model returned reasoning only, no translation body")
        return text

    def _anonymous_translate(spec: TranslationSpec, allowed_hosts: str) -> str:
        """匿名端点（bing / google）：先过 SSRF 校验，再单次 POST。"""
        from ..agent.general_tools import public_url_error

        url, body, headers = anonymous_request(
            spec.provider, spec.text, spec.target_language,
            source_language=spec.source_language,
            timeout_s=float(settings.translation_timeout_s),
        )
        err = public_url_error(url, allowed_hosts=allowed_hosts)
        if err:
            raise TranslationError("translation_unavailable", err)
        try:
            resp = requests.post(
                url, data=body, headers=headers,
                timeout=float(settings.translation_timeout_s), allow_redirects=False)
        except requests.exceptions.Timeout as exc:
            raise TranslationError("translation_timeout", type(exc).__name__) from exc
        except requests.exceptions.RequestException as exc:
            raise TranslationError("translation_request_failed", type(exc).__name__) from exc
        if resp.status_code >= 400:
            raise TranslationError("translation_http_error", f"HTTP {resp.status_code}")
        return parse_anonymous_response(spec.provider, resp.text)

    @app.get("/api/translate/capabilities")
    async def translate_capabilities(request: Request):
        principal = principal_of(request)
        return lang_response(request, {
            "enabled": bool(settings.translation_enabled),
            "providers": list(translator_mod.PROVIDERS),
            "default_provider": str(settings.translation_provider or "gateway"),
            "max_text_chars": int(settings.translation_max_text_chars),
            "recipe": RECIPE_VERSION,
            "note_zh": "译文是机器翻译，仅用于兜底；证据原话以模型原始输出为准，可随时切回原文。",
            "note_en": ("Translations are machine-generated and only a fallback; evidence quotes stay "
                        "in the model's original wording and can always be switched back."),
        }, principal)

    @app.post("/api/translate")
    async def translate(request: Request):
        principal = principal_of(request)
        lang = lang_of(request, principal)
        body = await _body(request)
        text = str(body.get("text") or "")
        target = str(body.get("target_language") or body.get("target") or "en")
        source = str(body.get("source_language") or body.get("source") or "")
        provider = str(body.get("provider") or settings.translation_provider or "gateway")
        profile_id = str(body.get("model_profile_id") or "")
        if not settings.translation_enabled:
            raise api_error("translation_disabled", 503, lang,
                            detail="runtime translation is disabled on this deployment")
        if not text.strip():
            # 空/纯空白原文：422 拒绝，不发模型请求、不产生缓存键。
            raise api_error("translation_empty_text", _error_status("translation_empty_text"),
                            lang, detail="text is empty or whitespace-only")
        translator = Translator(
            default_provider=provider,
            max_text_chars=int(settings.translation_max_text_chars),
            timeout_s=float(settings.translation_timeout_s),
        )
        try:
            spec = translator.resolve(
                text, target_language=target,
                source_language=source or None, provider=provider or None)
        except TranslationError as exc:
            raise api_error(exc.code, _error_status(exc.code), lang, detail=exc.message,
                            **self_extra(exc.code, settings))

        # 源目标同语种：如实返回"无需翻译"，不发请求。
        detected = guess_source_language(spec.text)
        if detected != "auto" and detected == spec.target_language:
            return lang_response(request, {
                "text": spec.text, "provider": spec.provider, "cached": False,
                "skipped": True, "reason": "same_language",
                "source_language": detected, "target_language": spec.target_language,
            }, principal)

        key = spec.cache_key()
        cached = _cache_get(db, principal, key)
        if cached:
            return lang_response(request, {
                "text": str(cached.get("translated_text") or ""), "provider": spec.provider,
                "cached": True, "skipped": False,
                "source_language": spec.source_language,
                "target_language": spec.target_language,
            }, principal)

        def _run() -> str:
            if spec.provider == "gateway":
                return _gateway_translate(spec, profile_id, lang, principal.user_id)
            if spec.provider in ("bing", "google"):
                allowed = ",".join(filter(None, [
                    str(settings.translation_allowed_hosts or "").strip(),
                    "translate.googleapis.com",
                    "edge.microsoft.com",
                ]))
                return _anonymous_translate(spec, allowed)
            raise TranslationError("translation_unknown_provider", spec.provider)

        try:
            if run_in_threadpool is not None:
                translated = await run_in_threadpool(_run)
            else:
                translated = _run()
            if not str(translated or "").strip():
                # 空译文不是"翻译成功"（API 路径不走 Translator._dispatch，必须在这里
                # 自己校验）：拒绝且绝不入缓存，否则该片段会永久命中空串。
                raise TranslationError("translation_invalid_response",
                                       "translation returned empty text")
        except TranslationError as exc:
            raise api_error(exc.code, _error_status(exc.code), lang, detail=exc.message,
                            **self_extra(exc.code, settings))
        except Exception as exc:  # noqa: BLE001 —— 任何意外都收敛成稳定错误码
            raise api_error("translation_request_failed", 502, lang,
                            detail=type(exc).__name__)

        _cache_put(db, principal, key, spec, translated)
        if audit is not None:
            try:
                audit(request, "translate", p=principal, detail=json.dumps({
                    "provider": spec.provider,
                    "source_language": spec.source_language,
                    "target_language": spec.target_language,
                    "chars": len(spec.text),
                }, ensure_ascii=False))
            except Exception:  # noqa: BLE001 —— 审计失败不得影响翻译结果
                pass
        return lang_response(request, {
            "text": translated, "provider": spec.provider, "cached": False, "skipped": False,
            "source_language": spec.source_language, "target_language": spec.target_language,
        }, principal)


def _cache_get(db: Any, principal: Any, key: str) -> dict | None:
    from . import repo

    try:
        return repo.get_translation_cache(
            db, tenant_id=principal.tenant_id, user_id=principal.user_id, cache_key=key)
    except Exception:  # noqa: BLE001 —— 缓存故障不得让翻译失败（降级为不缓存）
        return None


def _cache_put(db: Any, principal: Any, key: str, spec: TranslationSpec, text: str) -> None:
    from . import repo

    try:
        repo.put_translation_cache(
            db, tenant_id=principal.tenant_id, user_id=principal.user_id, cache_key=key,
            provider=spec.provider, source_language=spec.source_language,
            target_language=spec.target_language, translated_text=text)
    except Exception:  # noqa: BLE001 —— 写缓存失败不影响本次翻译
        pass


__all__ = ["mount_translate_api"]
