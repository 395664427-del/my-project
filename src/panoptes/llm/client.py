"""OpenAI 兼容多模态调用客户端。

职责边界：并发、重试、退避、载荷封顶、用量计量。**不**负责提示词内容（在
`prompts/`）、**不**负责解析（在 `pipeline/parse.py`）、**不**读凭证（在
`llm/credentials.py`）。

两条硬约束：
- **载荷封顶**：帧数超过 `max_frames` 时抛 `PayloadLimitError`，由调用方**减帧**后重试
  ——绝不放大载荷（宪法「性能与成本基线」）；
- **绝不打印凭证**：异常信息经 `credentials.redact()` 脱敏。

SSRF 纪律（与 `platform/modelconfig.validate_endpoint`、`agent/general_tools.public_url_error`
同口径）：
- 端点合法性由 `modelconfig.resolve()` 的通用闸（`_ssrf_gate`）把关：https-only、
  私网/环回/链路本地/云元数据拒绝、DB 白名单覆盖——聊天/ReAct/worker 全路径生效；
- 本客户端**绝不跟随重定向**（会话层强制 `allow_redirects=False`）：已验证公网端点
  可 302 转到内网，跟随重定向会绕过端点校验。收到 3xx 一律诚实归因
  `redirect_blocked`（不静默成功、不盲重试），网关原话脱敏带回；
- **残余风险（如实声明，不假装已完全缓解）**：仍然存在 DNS rebinding 的 TOCTOU
  残余——`validate_endpoint` 的 DNS 解析与实际请求之间记录可能变化。请求时 IP 复核
  **未实现**：把解析结果钉进连接会破坏 TLS SNI/证书校验与连接复用，且与白名单的
  代理 fake-IP 口径（如 198.18.0.0/15）冲突。生产应叠加 **egress 防火墙**
  （拒绝私网/环回/链路本地/元数据网段出站）作为最后一道兜底。
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Iterable, Sequence

import requests

from ..config import RunConfig
from .credentials import Gateway, redact


class _NoRedirectSession(requests.Session):
    """永不跟随重定向的会话（SSRF：302 可把公网端点变成内网跳板）。

    在会话层统一强制 `allow_redirects=False`（覆盖所有 verb），而不是逐调用传参：
    既有契约测试的 FakeSession 替身签名不含该 kwarg，会话层收口对它们零侵入；
    真实请求则无论未来新增何种调用都不会意外恢复跟随。3xx 的诚实归因在 `_call`。
    """

    def request(self, method, url, **kwargs):  # noqa: D102 - requests.Session.request 同签名
        kwargs["allow_redirects"] = False
        return super().request(method, url, **kwargs)


class PayloadLimitError(ValueError):
    """载荷超出硬上限——调用方必须减帧。"""


def _mentions_thinking(text: str) -> bool:
    """响应是否在说"思考开关"这件事（网关用中文/英文两种措辞，都认）。"""
    low = text.lower()
    return any(h in text or h in low for h in ("思考", "thinking", "reasoning_effort"))


# 060：恒思考模型（拒绝关闭 thinking，如 glm-5.3-flash / MiniMax-M3.1-Flash）的输出
# 预算地板——推理与正文共享 max_tokens，预算过小会被推理吃光导致正文为空
# （2026-11-25 实测 MiniMax 视觉 1850 / 综合 8192 全被推理占满）。只对已学会
# 「拒绝关思考」的模型生效，普通模型预算不变。
_THINKING_MIN_OUTPUT_TOKENS = 4096


class LLMUnavailableError(RuntimeError):
    """重试用尽仍失败——调用方应记录"解析失败/调用失败"而不是"无事故"。"""


@dataclass
class LLMResult:
    """一次调用的结果与计量。"""

    text: str
    latency_s: float
    input_tokens: int
    output_tokens: int
    model: str
    attempts: int = 1
    truncated: bool = False
    """是否因 max_tokens 截断——**截断必须被识别为解析失败**（宪法 Principle V）。"""

    error: str = ""

    @property
    def ok(self) -> bool:
        return not self.error


class LLMClient:
    """OpenAI 兼容 `/chat/completions` 客户端。

    `capabilities`（056 T034，来自档案 `capabilities_json`，可选）是**发送策略先验**：
    - `supports_thinking="no"`  → 永不发 `thinking` 字段（不做探测）；
    - `supports_thinking="yes"` → 恒发 `thinking`（显式声明支持；若仍被 400 拒绝，
      不静默降级、不盲重试，诚实归因让运维看见声明与现实的冲突）；
    - `supports_thinking="auto"`（默认）→ 现状探测：首发带字段，被拒后去掉字段重发并记住。
    学习/声明降级时**只丢 thinking，不追加 `reasoning_effort`**——除非
    `supports_reasoning_effort=True` 显式声明支持（那是另一个厂商可选参数，
    双探测会在拒绝两者的网关上制造第二个 400 并被误归因）。
    能力映射**不入 profile_fingerprint**：能力学习不使视觉测试失效（R4）。
    """

    def __init__(self, gateway: Gateway, cfg: RunConfig, capabilities: dict | None = None):
        self._gw = gateway
        self._cfg = cfg
        self._session = _NoRedirectSession()
        # H4 能力闭环：生产调用方（含冻结的 agent/core.py）不传 capabilities——
        # 此时读 gateway.capabilities（resolve() 经 contextvar 发布、Gateway 构造时
        # 按 base_url 守卫取走；worker 子进程经环境变量注入）。显式传参仍最优先。
        caps = dict(capabilities if capabilities is not None
                    else (getattr(gateway, "capabilities", None) or {}))
        thinking = str(caps.get("supports_thinking") or "auto").strip().lower()
        self._supports_thinking = thinking if thinking in ("auto", "yes", "no") else "auto"
        self._supports_reasoning_effort = bool(caps.get("supports_reasoning_effort", False))
        #: 明确拒绝 `thinking` 字段的模型（实测：glm-5.3-flash 返回 1210「始终思考，不支持关闭思考」）。
        #: 记下来是为了让后续调用不再白试一次——探测一次、之后照常用，而不是每次调用都吃一个 400。
        #: 仅 auto 分支会写入；no/yes 是显式策略，不做实例级学习。
        self._thinking_unsupported: set[str] = set()

    @property
    def capabilities(self) -> dict:
        """归一化后的能力映射（只读投影，供审计/测试；不含任何凭证）。"""
        return {"supports_thinking": self._supports_thinking,
                "supports_reasoning_effort": self._supports_reasoning_effort}

    @property
    def gateway_id(self) -> str:
        """网关身份（base_url 的短哈希）——**绝不含密钥**，只用来避免跨网关复用缓存。"""
        import hashlib

        return hashlib.sha256(self._gw.base_url.encode("utf-8")).hexdigest()[:8]

    # -- 载荷构造 ---------------------------------------------------------
    @staticmethod
    def build_content(b64_frames: Sequence[str], prompt: str, *, detail: str | None = "auto") -> list[dict]:
        resolved_detail = ("high" if len(b64_frames) <= 12 else None) if detail == "auto" else detail

        def _img(b: str) -> dict:
            url_obj: dict = {"url": f"data:image/jpeg;base64,{b}"}
            if resolved_detail:
                url_obj["detail"] = resolved_detail
            return {"type": "image_url", "image_url": url_obj}

        content: list[dict] = [_img(b) for b in b64_frames]
        content.append({"type": "text", "text": prompt})
        return content

    def check_payload(self, n_frames: int) -> None:
        if n_frames > self._cfg.max_frames_per_call:
            raise PayloadLimitError(
                f"帧数 {n_frames} 超过单次调用上限 {self._cfg.max_frames_per_call}；"
                f"请减帧后重试（不得放大载荷）"
            )

    # -- 调用 -------------------------------------------------------------
    def call_vision(
        self,
        b64_frames: Sequence[str],
        prompt: str,
        *,
        model: str,
        max_tokens: int = 300,
        timeout: float | None = None,
        disable_thinking: bool = True,
        temperature: float = 0.0,
        detail: str | None = "auto",
    ) -> LLMResult:
        """一次多模态调用（含重试与退避）。"""
        self.check_payload(len(b64_frames))
        body: dict = {
            "model": model,
            "messages": [{
                "role": "user",
                "content": self.build_content(b64_frames, prompt, detail=detail),
            }],
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        return self._call(body, model, max_tokens, timeout, disable_thinking)

    def call_text(
        self,
        messages: Sequence[dict],
        *,
        model: str,
        max_tokens: int = 900,
        timeout: float | None = None,
        disable_thinking: bool = True,
        temperature: float = 0.4,
    ) -> LLMResult:
        """一次纯文本对话调用（闲聊 / 平台问答），与多模态调用共用同一套重试与脱敏。

        不做工具调用、不写缓存：对话是**多轮上下文相关**的，按窗口缓存会串话。
        """
        body: dict = {
            "model": model,
            "messages": [dict(m) for m in messages],
            "max_tokens": max_tokens,
            "temperature": temperature,
        }
        return self._call(body, model, max_tokens, timeout, disable_thinking)

    def _call(
        self,
        body: dict,
        model: str,
        max_tokens: int,
        timeout: float | None,
        disable_thinking: bool,
    ) -> LLMResult:
        """构造一次 `/chat/completions` 请求并处理重试。

        **关闭思考字段不是普遍可用的**（实测 glm-5.3-flash 会 400）。发送策略按
        capabilities 三分支（056 T034）：no→永不发；yes→恒发；auto→首发探测，
        被拒后去掉字段**不消耗重试次数**重发——因为这不是一次失败的调用，
        而是兼容性探测。学习降级只丢 thinking，不追加 reasoning_effort（除非声明支持）。
        """
        if disable_thinking:
            if self._supports_thinking == "no":
                # 显式声明不支持：永不发 thinking，也不探测。
                body.pop("thinking", None)
                if self._supports_reasoning_effort:
                    body["reasoning_effort"] = "low"
            elif self._supports_thinking == "yes":
                # 显式声明支持：恒发；若仍被拒，下面 400 分支诚实归因，不静默降级。
                body["thinking"] = {"type": "disabled"}
            elif model not in self._thinking_unsupported:
                body["thinking"] = {"type": "disabled"}
            else:
                # auto 且已学到该模型拒绝：只丢 thinking；
                # reasoning_effort 是另一个厂商可选参数，未声明支持就不追加。
                body.pop("thinking", None)
                if self._supports_reasoning_effort:
                    body["reasoning_effort"] = "low"

        url = f"{self._gw.base_url}/chat/completions"
        headers = {"Authorization": f"Bearer {self._gw.api_key}"}
        tmo = timeout or self._cfg.timeout_s

        last_err = ""
        t0 = time.time()
        attempt = 0
        # max_retries 是“重试次数”，不是“尝试次数”：0 也必须发一次请求。
        # 否则 executor/intent/A2 里显式配 max_retries=0 的路径会一次都不调用，
        # 直接把“未调用”伪装成模型失败。
        max_attempts = max(1, int(self._cfg.max_retries or 0))
        while attempt < max_attempts:
            attempt += 1
            # 060：已学会恒思考的模型给「推理+正文」预算地板（探测重试当次即生效）。
            if model in self._thinking_unsupported:
                body["max_tokens"] = max(
                    int(body.get("max_tokens") or 0), _THINKING_MIN_OUTPUT_TOKENS)
            try:
                # allow_redirects=False 由 _NoRedirectSession 在会话层强制（SSRF：
                # 公网端点可 302 转内网，跟随即绕过 validate_endpoint）。
                resp = self._session.post(url, json=body, headers=headers, timeout=tmo)
                if 300 <= resp.status_code < 400:
                    # 重定向不跟随、不静默成功、不盲重试（确定性安全拦截，同 4xx 口径）：
                    # 诚实归因 redirect_blocked，网关原话脱敏带回，供运维定位最终端点。
                    return LLMResult(
                        text="", latency_s=time.time() - t0, input_tokens=0, output_tokens=0,
                        model=model, attempts=attempt,
                        error=(f"redirect_blocked：HTTP {resp.status_code}，模型端点返回重定向，"
                               f"平台不跟随（SSRF 防护），请改用最终端点。"
                               f" / Model endpoint returned a redirect; the platform does not follow it "
                               f"(SSRF guard). Use the final endpoint directly. "
                               f"{redact(resp.text or '')[:160]}"),
                    )
                if (resp.status_code == 400 and "thinking" in body
                        and _mentions_thinking(resp.text or "")):
                    # 能力拒绝分类仅当「实际发送了 thinking 且错误文案匹配」才成立；
                    # 其余 4xx 走下面的不重试 + 脱敏归因（诚实，不盲重试）。
                    if self._supports_thinking == "yes":
                        # 声明支持却仍被拒：不静默降级、不盲重试，把网关原话脱敏带回，
                        # 让运维看见「档案声明」与「网关现实」的冲突（重新测试可修正声明）。
                        return LLMResult(
                            text="", latency_s=time.time() - t0, input_tokens=0, output_tokens=0,
                            model=model, attempts=attempt,
                            error=f"HTTP {resp.status_code}：{redact(resp.text or '')[:200]}",
                        )
                    # 该模型要求"始终思考"：去掉字段立即重试一次，并记住这个模型。
                    # 这是兼容性探测，不计入失败重试次数——否则 max_retries=1 的
                    # 对话调用会在这里直接放弃。降级只丢 thinking，不追加
                    # reasoning_effort（除非能力声明支持，056 T034）。
                    body.pop("thinking", None)
                    if self._supports_reasoning_effort:
                        body["reasoning_effort"] = "low"
                    self._thinking_unsupported.add(model)
                    attempt -= 1
                    continue
                if (resp.status_code == 400 and "temperature" in body
                        and "temperature" in (resp.text or "").lower()):
                    # 058：某些模型（如 kimi-k3）拒绝 temperature 参数（网关路由抖动时实测）。
                    # 兼容性探测：去掉 temperature 立即重发，不计失败重试次数（与 thinking 同口径，
                    # 056 T034）。pop 后 body 无 temperature，自然只触发一次，不会无限循环。
                    body.pop("temperature", None)
                    attempt -= 1
                    continue
                if resp.status_code >= 500 or resp.status_code == 429:
                    last_err = f"HTTP {resp.status_code}"
                    raise requests.exceptions.RequestException(last_err)
                if 400 <= resp.status_code < 500:
                    # **4xx 不重试**：参数/权限类错误是确定的，重试只会把同一个错再犯两遍
                    # （还白等 5s+10s）。如实把网关的原话带回去，让调用方能诊断。
                    return LLMResult(
                        text="", latency_s=time.time() - t0, input_tokens=0, output_tokens=0,
                        model=model, attempts=attempt,
                        error=f"HTTP {resp.status_code}：{redact(resp.text or '')[:200]}",
                    )
                resp.raise_for_status()
                payload = resp.json()
                return self._parse_response(payload, model, time.time() - t0, attempt, max_tokens)
            except requests.exceptions.RequestException as exc:
                last_err = redact(str(exc))[:200]
                if attempt < max_attempts:
                    time.sleep(5.0 * attempt)
            except (ValueError, KeyError) as exc:
                # 响应体不可解析：不重试无意义，直接记为失败
                return LLMResult(
                    text="", latency_s=time.time() - t0, input_tokens=0, output_tokens=0,
                    model=model, attempts=attempt, error=f"响应体异常：{redact(str(exc))[:160]}",
                )

        return LLMResult(
            text="", latency_s=time.time() - t0, input_tokens=0, output_tokens=0,
            model=model, attempts=max_attempts,
            error=f"尝试 {max_attempts} 次仍失败：{last_err}",
        )

    def _parse_response(
        self, payload: dict, model: str, latency: float, attempts: int, max_tokens: int
    ) -> LLMResult:
        choice = (payload.get("choices") or [{}])[0]
        msg = choice.get("message") or {}
        text = msg.get("content") or ""
        reasoning = msg.get("reasoning_content") or ""
        finish = str(choice.get("finish_reason") or "")

        # 只有思考无正文：把思考尾部带回来供人工诊断，但标记为截断语义
        truncated = finish == "length"
        thinking_only = False
        if not text and reasoning:
            text = f"[仅思考无正文] {reasoning[-200:]}"
            truncated = True
            thinking_only = True
        if finish == "length" and text:
            truncated = True

        usage = payload.get("usage") or {}
        n_out = int(usage.get("completion_tokens") or 0)
        if finish == "length" and n_out >= max_tokens:
            truncated = True

        return LLMResult(
            text=text,
            latency_s=latency,
            input_tokens=int(usage.get("prompt_tokens") or 0),
            output_tokens=n_out,
            model=model,
            attempts=attempts,
            truncated=truncated,
            # 060：推理残尾不是正文——判失败（宪法 V/XII），不得收为观察或终答。
            # 诊断文本保留 "[仅思考无正文]" 前缀（translate_api 按前缀拒绝，兼容）。
            error=(
                f"thinking_only_no_content: {model} 只返回推理、无正文"
                f"（输出预算可能被推理耗尽）；本次调用不可用作证据或答案。"
                if thinking_only else ""
            ),
        )


# ---------------------------------------------------------------------------
# 并发执行（FR-048：3-4 并发 + 重试 + 单窗失败不中断整体）
# ---------------------------------------------------------------------------
@dataclass
class BatchOutcome:
    results: list = field(default_factory=list)
    failures: int = 0


def map_concurrent(items: Iterable, worker, *, concurrency: int = 3) -> BatchOutcome:
    """并发执行 `worker(item)`，单条失败不影响其他条目。

    `worker` 内部应自行捕获可预期的异常；此处兜底捕获未预期异常并计为失败。
    """
    from concurrent.futures import ThreadPoolExecutor, as_completed

    items = list(items)
    outcome = BatchOutcome(results=[None] * len(items))
    if not items:
        return outcome

    with ThreadPoolExecutor(max_workers=max(1, concurrency)) as pool:
        futures = {pool.submit(worker, item): idx for idx, item in enumerate(items)}
        for fut in as_completed(futures):
            idx = futures[fut]
            try:
                outcome.results[idx] = fut.result()
            except Exception as exc:  # 兜底：不让单窗异常中断整条管线
                outcome.failures += 1
                outcome.results[idx] = exc
    return outcome
