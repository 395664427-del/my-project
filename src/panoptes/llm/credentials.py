"""模型网关凭证读取——**全平台唯一出口**（宪法 Principle VIII，NON-NEGOTIABLE）。

纪律：
1. 凭证**仅运行时读入内存**，永不打印、永不持久化、永不提交；
2. **只有本模块**可以读凭证；其他任何模块（含客户端、管线、CLI）都必须经
   `get_gateway()` 取用，不得自行读配置文件或环境变量；
3. 任何异常信息都不得包含凭证内容（`redact()` 给日志用）。

读取顺序：
1. 环境变量 `PANOPTES_GATEWAY_BASE_URL` / `PANOPTES_GATEWAY_API_KEY`（容器化部署用）；
2. 本机 CLI 配置中**任何**含 https base_url + api_key 的 provider 段（056 T033：
   网关无关，不再只认火山特征——华为 MaaS / 任意 OpenAI 兼容网关同样可识别）。

**多候选必须显式选择**（056 FR-018）：本机配置里出现多个可用 provider 时，
`get_gateway()` 不再静默取第一个（那会把任务打到错误的网关上），而是抛出
`CredentialError` 列出候选来源；调用方用 `list_gateways()` 展示候选、经
`get_gateway(source=...)` 显式取用。环境变量优先级与不回显纪律不变。

读取方式沿用 M1 重构来源（`legacy/aivideotest/validate_balanced.py` 头部范式）的语义，
但改为 **tomllib 结构化解析**并收拢为单点——原脚本的正则"取到第一个 api_key"在
多 provider 配置下可能取错段，这是重构时明确要修掉的缺陷。

**能力先验不是凭证**（H4）：`Gateway.capabilities`（supports_thinking 等）经两条
非凭证通道传递——进程内 `resolve()` 发布的 contextvar（base_url 守卫、用后即清），
以及 worker 子进程环境变量 `PANOPTES_GATEWAY_CAPABILITIES`（JSON，仅能力枚举）。
两条通道都不携带任何密钥；凭证纪律（仅运行时内存、永不打印/落库）不变。
"""

from __future__ import annotations

import contextvars
import json
import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

_CONFIG_CANDIDATES = (
    "~/.kimi-code/config.toml",
    "~/.kimi/config.toml",
)


class CredentialError(RuntimeError):
    """凭证不可用——必须明确失败，不得以空 key 继续调用。"""


# ---------------------------------------------------------------------------
# 能力协商的生产传递（H4）：resolve() → Gateway → LLMClient
# ---------------------------------------------------------------------------
# 为什么用 contextvar：生产调用方（含冻结的 agent/core.py）显式构造
# `Gateway(base_url=resolved.base_url, api_key=..., source=...)`，**不传 capabilities**，
# 且这些调用方不可编辑。modelconfig.resolve() 解析出档案能力后把 (base_url, caps)
# 发布到本 contextvar；紧随其后构造的 Gateway 在 base_url 匹配时自动取走——
# 调用方零改动即消费能力。纪律：
# - **这不是凭证通道**：caps 只含 supports_thinking / supports_reasoning_effort，无密钥；
# - contextvar 按线程/协程上下文天然隔离（线程池工作线程不继承发布方的值）；
# - **base_url 守卫**：不匹配不消费、也不清除（正确的 Gateway 可能尚未构造），防跨档案串能力；
# - **用后即清**：匹配消费后立即置空，陈旧能力不会漂到下一次无关构造；
#   resolve() 入口也会先清一次（上一轮解析的残留不得进入本轮）。
_GATEWAY_CAPABILITIES: contextvars.ContextVar = contextvars.ContextVar(
    "panoptes_gateway_capabilities", default=None)


def set_gateway_capabilities(base_url: str, capabilities: dict | None) -> None:
    """发布档案能力（仅 modelconfig.resolve() 调用；空值/空端点 = 清除）。"""
    caps = dict(capabilities or {})
    if base_url and caps:
        _GATEWAY_CAPABILITIES.set((str(base_url).rstrip("/"), caps))
    else:
        _GATEWAY_CAPABILITIES.set(None)


def clear_gateway_capabilities() -> None:
    """清除当前上下文的能力发布（resolve() 入口调用，防上一轮残留）。"""
    _GATEWAY_CAPABILITIES.set(None)


def consume_gateway_capabilities(base_url: str) -> dict:
    """Gateway.__post_init__ 消费：base_url 匹配才生效，用后即清；返回副本。"""
    entry = _GATEWAY_CAPABILITIES.get()
    if not entry:
        return {}
    url, caps = entry
    if url != str(base_url or "").rstrip("/"):
        return {}
    _GATEWAY_CAPABILITIES.set(None)
    return dict(caps)


def _env_capabilities() -> dict:
    """worker 子进程的能力先验（`Resolved.child_env()` 注入，非凭证）。

    非法 JSON / 非法枚举一律回退空（运行时 auto 探测）——能力声明宁缺毋假。
    """
    raw = os.environ.get("PANOPTES_GATEWAY_CAPABILITIES", "").strip()
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except ValueError:
        return {}
    if not isinstance(data, dict):
        return {}
    thinking = str(data.get("supports_thinking") or "auto").strip().lower()
    return {
        "supports_thinking": thinking if thinking in ("auto", "yes", "no") else "auto",
        "supports_reasoning_effort": bool(data.get("supports_reasoning_effort", False)),
    }


@dataclass(frozen=True)
class Gateway:
    """模型网关端点。`api_key` 只存在于内存中的本对象里。

    `capabilities`（H4）是档案能力先验（supports_thinking / supports_reasoning_effort），
    **不是凭证**：未显式传入时，__post_init__ 从 resolve() 发布的 contextvar 取走
    （base_url 守卫 + 用后即清）；worker 子进程经环境变量注入（`_env_capabilities`）。
    compare/hash 不含 capabilities：网关身份仍由 base_url/api_key/source 决定。
    """

    base_url: str
    api_key: str
    source: str = ""
    capabilities: dict = field(default_factory=dict, compare=False, hash=False)

    def __post_init__(self) -> None:
        if not self.capabilities:
            caps = consume_gateway_capabilities(self.base_url)
            if caps:
                object.__setattr__(self, "capabilities", caps)

    def __repr__(self) -> str:  # pragma: no cover - 防止凭证进入日志/异常回溯
        return f"Gateway(base_url={self.base_url!r}, api_key=***, source={self.source!r})"


def redact(text: str) -> str:
    """脱敏：把形似密钥的长串替换掉，供日志与产物使用。"""
    text = re.sub(r"\b(sk|ak|gho|ghp)-[A-Za-z0-9_\-]{8,}", "***", text)
    text = re.sub(r"\b[A-Fa-f0-9]{32,}\b", "***", text)
    return text


def _from_env() -> Gateway | None:
    base = os.environ.get("PANOPTES_GATEWAY_BASE_URL", "").strip()
    key = os.environ.get("PANOPTES_GATEWAY_API_KEY", "").strip()
    if base and key:
        return Gateway(base_url=base.rstrip("/"), api_key=key, source="env",
                       capabilities=_env_capabilities())
    return None


def _acceptable_base_url(base: str) -> bool:
    """网关无关的受理判据：https + 有主机名 + 无内嵌口令（与 SSRF 纪律同口径）。

    不认厂商特征片段——任何 OpenAI 兼容网关（华为 MaaS、火山、自建代理…）
    只要给出 https 端点与 Key 就是合法候选；http 端点不受理（生产 https-only）。
    """
    try:
        parsed = urlparse(base)
    except ValueError:
        return False
    return bool(parsed.scheme == "https" and parsed.hostname
                and not parsed.username and not parsed.password)


def _from_config_file(path: Path) -> list[Gateway]:
    """结构化解析：返回**所有**含 https base_url + api_key 的 provider 段。"""
    if not path.exists():
        return []
    try:
        with path.open("rb") as f:
            data = tomllib.load(f)
    except Exception:
        return []

    out: list[Gateway] = []
    for section, value in data.items():
        if not isinstance(value, dict):
            continue
        base = str(value.get("base_url") or "").strip()
        key = str(value.get("api_key") or "").strip()
        if base and key and _acceptable_base_url(base):
            out.append(Gateway(
                base_url=base.rstrip("/"),
                api_key=key,
                source=f"{path}:{section}",
            ))
            continue
        # 兼容 [providers.xxx] 一层嵌套：子段同样是 provider 声明（网关无关）。
        for sub, subval in value.items():
            if not isinstance(subval, dict):
                continue
            base = str(subval.get("base_url") or "").strip()
            key = str(subval.get("api_key") or "").strip()
            if base and key and _acceptable_base_url(base):
                out.append(Gateway(
                    base_url=base.rstrip("/"),
                    api_key=key,
                    source=f"{path}:{section}.{sub}",
                ))
    return out


def _from_config_regex(path: Path) -> list[Gateway]:
    """退路：原范式的正则方式（配置结构异常时仍可工作），同样网关无关。"""
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return []
    out: list[Gateway] = []
    seen: set[str] = set()
    for m in re.finditer(r'base_url\s*=\s*"(https://[^"]+)"', raw):
        base = m.group(1).rstrip("/")
        if base in seen or not _acceptable_base_url(base):
            continue
        window = raw[m.start(): m.start() + 1200]
        k = re.search(r'api_key\s*=\s*"([^"]+)"', window)
        if not k:
            continue
        seen.add(base)
        out.append(Gateway(base_url=base, api_key=k.group(1), source=f"{path}:regex"))
    return out


def _file_gateways() -> list[Gateway]:
    out: list[Gateway] = []
    seen: set[tuple[str, str]] = set()
    for cand in _CONFIG_CANDIDATES:
        path = Path(os.path.expanduser(cand))
        for gw in _from_config_file(path) or _from_config_regex(path):
            ident = (gw.base_url, gw.api_key)
            if ident in seen:
                continue
            seen.add(ident)
            out.append(gw)
    return out


def list_gateways() -> list[Gateway]:
    """列出全部可用网关候选（env 优先排首），供导入界面**显式选择**。

    返回对象里的 `api_key` 只在内存；`repr` 已掩码。候选按
    「env → 配置文件顺序 → provider 段顺序」稳定排列，同端点同 Key 去重。
    """
    out: list[Gateway] = []
    env = _from_env()
    if env:
        out.append(env)
    out.extend(_file_gateways())
    return out


def get_gateway(source: str = "") -> Gateway:
    """取得模型网关（唯一的凭证访问入口）。

    - 环境变量始终优先（容器/子进程注入口径不变），即使给了 `source`；
    - `source` 非空：按 `list_gateways()` 候选的 `source` 精确匹配（显式选择）；
    - 无 `source` 且只有一个文件候选：直接返回；
    - 多个候选：**不再首匹配**，抛错列出候选来源（不含任何密钥字符），
      要求调用方显式选择——静默取第一个可能把任务打到错误网关。
    """
    gw = _from_env()
    if gw:
        return gw
    candidates = _file_gateways()
    if source:
        for cand in candidates:
            if cand.source == source:
                return cand
        listed = "; ".join(c.source for c in candidates) or "（无）"
        raise CredentialError(
            f"指定的网关来源不存在：{source}。可用候选 / Requested gateway source not found: {source}. "
            f"Available candidates: {listed}（本提示不包含任何凭证内容 / no credential content）"
        )
    if len(candidates) == 1:
        return candidates[0]
    if not candidates:
        raise CredentialError(
            "未找到可用的模型网关凭证。请设置 PANOPTES_GATEWAY_BASE_URL 与 "
            "PANOPTES_GATEWAY_API_KEY，或确认本机配置中存在含 https base_url 与 api_key 的 provider。"
            "（本提示不包含任何凭证内容）"
        )
    listed = "; ".join(f"{c.source} ({c.base_url})" for c in candidates)
    raise CredentialError(
        f"发现 {len(candidates)} 个本机网关候选，请显式选择（get_gateway(source=…)）：{listed}。"
        f" / Found {len(candidates)} local gateway candidates; select one explicitly "
        f"(get_gateway(source=…)): {listed}.（本提示不包含任何凭证内容 / no credential content）"
    )


def has_gateway() -> bool:
    """凭证是否可用（用于测试跳过与 CLI 预检，不泄露内容）。"""
    try:
        get_gateway()
        return True
    except CredentialError:
        return False
