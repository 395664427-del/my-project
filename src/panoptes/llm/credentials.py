"""模型网关凭证读取——**全平台唯一出口**（宪法 Principle VIII，NON-NEGOTIABLE）。

纪律：
1. 凭证**仅运行时读入内存**，永不打印、永不持久化、永不提交；
2. **只有本模块**可以读凭证；其他任何模块（含客户端、管线、CLI）都必须经
   `get_gateway()` 取用，不得自行读配置文件或环境变量；
3. 任何异常信息都不得包含凭证内容（`redact()` 给日志用）。

读取顺序：
1. 环境变量 `PANOPTES_GATEWAY_BASE_URL` / `PANOPTES_GATEWAY_API_KEY`（容器化部署用）；
2. 本机 Kimi Code 配置中 base_url 指向火山网关的 provider 段。

读取方式沿用 M1 重构来源（`legacy/aivideotest/validate_balanced.py` 头部范式）的语义，
但改为 **tomllib 结构化解析**并收拢为单点——原脚本的正则"取到第一个 api_key"在
多 provider 配置下可能取错段，这是重构时明确要修掉的缺陷。
"""

from __future__ import annotations

import os
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

# 火山网关 base_url 的特征片段（与原范式一致）
_GATEWAY_HINTS = ("volceapi", "ark.cn-", "volces.com")
_CONFIG_CANDIDATES = (
    "~/.kimi-code/config.toml",
    "~/.kimi/config.toml",
)


class CredentialError(RuntimeError):
    """凭证不可用——必须明确失败，不得以空 key 继续调用。"""


@dataclass(frozen=True)
class Gateway:
    """模型网关端点。`api_key` 只存在于内存中的本对象里。"""

    base_url: str
    api_key: str
    source: str = ""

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
        return Gateway(base_url=base.rstrip("/"), api_key=key, source="env")
    return None


def _from_config_file(path: Path) -> Gateway | None:
    if not path.exists():
        return None
    try:
        with path.open("rb") as f:
            data = tomllib.load(f)
    except Exception:
        return None

    for section, value in data.items():
        if not isinstance(value, dict):
            continue
        base = str(value.get("base_url") or "").strip()
        key = str(value.get("api_key") or "").strip()
        if not base or not key:
            continue
        if any(hint in base for hint in _GATEWAY_HINTS):
            return Gateway(
                base_url=base.rstrip("/"),
                api_key=key,
                source=f"{path}:{section}",
            )
    return None


def _from_config_regex(path: Path) -> Gateway | None:
    """退路：原范式的正则方式（配置结构异常时仍可工作）。"""
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return None
    m = re.search(r'base_url\s*=\s*"([^"]*(?:volceapi|volces\.com|ark\.cn-)[^"]*)"', raw)
    if not m:
        return None
    window = raw[m.start() : m.start() + 1200]
    k = re.search(r'api_key\s*=\s*"([^"]+)"', window)
    if not k:
        return None
    return Gateway(base_url=m.group(1).rstrip("/"), api_key=k.group(1), source=f"{path}:regex")


def get_gateway() -> Gateway:
    """取得模型网关（唯一的凭证访问入口）。"""
    gw = _from_env()
    if gw:
        return gw
    for cand in _CONFIG_CANDIDATES:
        path = Path(os.path.expanduser(cand))
        gw = _from_config_file(path) or _from_config_regex(path)
        if gw:
            return gw
    raise CredentialError(
        "未找到可用的模型网关凭证。请设置 PANOPTES_GATEWAY_BASE_URL 与 "
        "PANOPTES_GATEWAY_API_KEY，或确认本机配置中存在 base_url 指向网关的 provider。"
        "（本提示不包含任何凭证内容）"
    )


def has_gateway() -> bool:
    """凭证是否可用（用于测试跳过与 CLI 预检，不泄露内容）。"""
    try:
        get_gateway()
        return True
    except CredentialError:
        return False
