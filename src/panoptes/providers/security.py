"""Fail-closed provider policy, tenant scoping, revocation, and redaction."""

from __future__ import annotations

import re
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from .signature import ProviderSignatureError, verify_provider_manifest


ALLOWED_PROVIDER_LICENSES = frozenset(
    {
        "Apache-2.0",
        "MIT",
        "BSD-2-Clause",
        "BSD-3-Clause",
        "ISC",
        "MPL-2.0",
    }
)
REDACTED = "[REDACTED]"

_MESSAGES = {
    "manifest_invalid": ("Provider 清单无效。", "The provider manifest is invalid."),
    "provider_revoked": ("Provider 已紧急撤回，禁止调用。", "The provider has been revoked and cannot be invoked."),
    "signature_required": ("未签名 Provider 默认禁用。", "Unsigned providers are disabled by default."),
    "signature_invalid": ("Provider 签名验证失败。", "Provider signature verification failed."),
    "key_invalid": ("Provider 信任密钥无效。", "The provider trust key is invalid."),
    "key_untrusted": ("Provider 签名密钥不受信任。", "The provider signing key is not trusted."),
    "key_id_required": ("Provider 签名缺少密钥标识。", "The provider signature has no key id."),
    "license_denied": ("Provider 许可不在允许清单中。", "The provider license is not allow-listed."),
    "license_not_redistributable": (
        "Provider 未明确授予再分发权。",
        "The provider does not explicitly grant redistribution rights.",
    ),
    "scope_required": ("Provider 调用必须绑定租户和用户。", "Provider invocation requires both tenant and user scope."),
    "scope_denied": ("Provider 调用跨越租户或用户边界。", "Provider invocation crosses a tenant or user boundary."),
    "environment_denied": ("Provider 环境变量未通过最小环境策略。", "The provider environment violates the minimal-environment policy."),
    "root_denied": ("禁止以 root 身份运行 Provider。", "Running a provider as root is forbidden."),
    "artifact_denied": ("仅允许受控 Python 入口，拒绝 pickle 和原生共享库。", "Only controlled Python entry points are allowed; pickle and native libraries are denied."),
    "sandbox_escape": ("Provider 触发了沙箱边界。", "The provider attempted to cross a sandbox boundary."),
    "sandbox_unavailable": ("当前平台不支持所需沙箱资源隔离。", "The required sandbox resource isolation is unavailable on this platform."),
    "request_invalid": ("Provider 请求不是有界 JSON 对象。", "The provider request is not a bounded JSON object."),
    "wall_timeout": ("Provider 超过墙钟时间上限，已终止。", "The provider exceeded its wall-clock limit and was terminated."),
    "cpu_limit": ("Provider 超过 CPU 时间上限，已终止。", "The provider exceeded its CPU-time limit and was terminated."),
    "memory_limit": ("Provider 超过内存上限，已终止。", "The provider exceeded its memory limit and was terminated."),
    "output_limit": ("Provider 超过输出上限，已终止。", "The provider exceeded its output limit and was terminated."),
    "cancelled": ("Provider 调用已取消并清理。", "The provider invocation was cancelled and cleaned up."),
    "provider_failed": ("Provider 执行失败，未产生有效结果。", "Provider execution failed without a valid result."),
    "invalid_provider_response": ("Provider 未返回约定的 JSON 对象。", "The provider did not return the required JSON object."),
}


class SecurityError(RuntimeError):
    """A bilingual, stable security/execution error with no argument echo."""

    def __init__(self, code: str, *, details: Mapping[str, Any] | None = None) -> None:
        self.code = code
        self.message_zh, self.message_en = _MESSAGES.get(
            code,
            ("Provider 安全策略拒绝执行。", "Provider security policy denied execution."),
        )
        self.details = dict(details or {})
        super().__init__(code)

    def as_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "code": self.code,
            "message_zh": self.message_zh,
            "message_en": self.message_en,
        }
        if self.details:
            result["details"] = dict(self.details)
        return result


@dataclass(frozen=True)
class ProviderReview:
    allowed: bool
    provider_id: str
    version: str
    key_id: str
    digest: str
    capability_id: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "allowed": self.allowed,
            "provider_id": self.provider_id,
            "version": self.version,
            "key_id": self.key_id,
            "digest": self.digest,
            "capability_id": self.capability_id,
        }


class RevocationRegistry:
    """Thread-safe process-wide revocation and active-run notification.

    A deployment may adapt this interface to a shared persistent revocation
    service.  This in-memory implementation deliberately fails closed for every
    policy object that uses the same registry.
    """

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._providers: set[str] = set()
        self._versions: set[tuple[str, str]] = set()
        self._digests: set[str] = set()
        self._listeners: dict[str, set[Callable[[], None]]] = {}

    def revoke(self, provider_id: str, *, version: str | None = None, digest: str | None = None) -> None:
        provider_id = _identifier(provider_id, "provider_id")
        with self._lock:
            if digest is not None:
                self._digests.add(_identifier(digest, "digest"))
            elif version is not None:
                self._versions.add((provider_id, _identifier(version, "version")))
            else:
                self._providers.add(provider_id)
            listeners = tuple(self._listeners.get(provider_id, ()))
        for listener in listeners:
            try:
                listener()
            except Exception:
                # One broken listener must not delay emergency revocation of
                # the other active invocations.
                continue

    def is_revoked(self, provider_id: str, *, version: str | None = None, digest: str | None = None) -> bool:
        with self._lock:
            if provider_id in self._providers:
                return True
            if version is not None and (provider_id, version) in self._versions:
                return True
            return digest is not None and digest in self._digests

    def subscribe(self, provider_id: str, listener: Callable[[], None]) -> Callable[[], None]:
        with self._lock:
            self._listeners.setdefault(provider_id, set()).add(listener)

        def unsubscribe() -> None:
            with self._lock:
                listeners = self._listeners.get(provider_id)
                if listeners is not None:
                    listeners.discard(listener)
                    if not listeners:
                        self._listeners.pop(provider_id, None)

        return unsubscribe

    def clear(self, provider_id: str | None = None) -> None:
        """Clear revocations (intended for isolated tests and administrative reset)."""

        with self._lock:
            if provider_id is None:
                self._providers.clear()
                self._versions.clear()
                self._digests.clear()
                return
            self._providers.discard(provider_id)
            self._versions = {(item, version) for item, version in self._versions if item != provider_id}


PROVIDER_REVOCATIONS = RevocationRegistry()


def revoke_provider(provider_id: str, *, version: str | None = None, digest: str | None = None) -> None:
    PROVIDER_REVOCATIONS.revoke(provider_id, version=version, digest=digest)


def provider_withdrawn(provider_id: str, *, version: str | None = None, digest: str | None = None) -> bool:
    return PROVIDER_REVOCATIONS.is_revoked(provider_id, version=version, digest=digest)


def _identifier(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip() or any(ord(char) < 32 for char in value):
        raise SecurityError("manifest_invalid", details={"field": field})
    return value.strip()


def _validate_license(manifest: Mapping[str, Any]) -> None:
    block = manifest.get("license")
    if not isinstance(block, Mapping):
        raise SecurityError("license_denied")
    spdx = block.get("spdx", block.get("id"))
    if not isinstance(spdx, str) or spdx.strip() not in ALLOWED_PROVIDER_LICENSES:
        raise SecurityError("license_denied")
    if block.get("redistributable") is not True:
        raise SecurityError("license_not_redistributable")


def _scope_parts(value: Any) -> tuple[Any, Any] | None:
    if not isinstance(value, Mapping):
        return None
    if "tenant_id" not in value and "user_id" not in value:
        return None
    return value.get("tenant_id"), value.get("user_id")


def enforce_provider_scope(
    tenant_id: str,
    user_id: str,
    *,
    manifest: Mapping[str, Any] | None = None,
    request: Mapping[str, Any] | None = None,
) -> None:
    """Deny missing, malformed, or different tenant/user scope without an oracle."""

    tenant = _identifier(tenant_id, "tenant_id")
    user = _identifier(user_id, "user_id")
    candidates: list[tuple[Any, Any]] = []
    for container in (manifest, request):
        if not isinstance(container, Mapping):
            continue
        direct = _scope_parts(container)
        if direct is not None:
            candidates.append(direct)
        for key in ("scope", "tenant", "context"):
            nested = _scope_parts(container.get(key))
            if nested is not None:
                candidates.append(nested)
        invocation = container.get("invocation")
        if isinstance(invocation, Mapping):
            nested = _scope_parts(invocation)
            if nested is not None:
                candidates.append(nested)
            for key in ("scope", "context"):
                nested = _scope_parts(invocation.get(key))
                if nested is not None:
                    candidates.append(nested)
    for actual_tenant, actual_user in candidates:
        if actual_tenant != tenant or actual_user != user:
            raise SecurityError("scope_denied")


class ProviderSecurityPolicy:
    def __init__(
        self,
        *,
        trusted_keys: Mapping[str, Any] | Any,
        allowed_licenses: frozenset[str] | None = None,
        revocations: RevocationRegistry | None = None,
    ) -> None:
        self.trusted_keys = trusted_keys
        self.allowed_licenses = ALLOWED_PROVIDER_LICENSES if allowed_licenses is None else allowed_licenses
        self.revocations = revocations or PROVIDER_REVOCATIONS

    def review(
        self,
        manifest: Mapping[str, Any] | Any,
        *,
        capability_id: str | None = None,
        tenant_id: str | None = None,
        user_id: str | None = None,
        request: Mapping[str, Any] | None = None,
    ) -> ProviderReview:
        if not isinstance(manifest, Mapping) and hasattr(manifest, "model_dump"):
            manifest = manifest.model_dump(mode="python")
        if not isinstance(manifest, Mapping):
            raise SecurityError("manifest_invalid")
        provider_id = _identifier(manifest.get("provider_id", manifest.get("id")), "provider_id")
        version = _identifier(manifest.get("version"), "version")
        digest = manifest.get("sha256") if isinstance(manifest.get("sha256"), str) else None
        if self.revocations.is_revoked(provider_id, version=version, digest=digest):
            raise SecurityError("provider_revoked")
        try:
            proof = verify_provider_manifest(manifest, self.trusted_keys)
        except ProviderSignatureError as exc:
            raise SecurityError(exc.code) from exc
        if self.revocations.is_revoked(provider_id, version=version, digest=proof.digest):
            raise SecurityError("provider_revoked")
        if self.allowed_licenses != ALLOWED_PROVIDER_LICENSES:
            block = manifest.get("license")
            spdx = block.get("spdx", block.get("id")) if isinstance(block, Mapping) else None
            if spdx not in self.allowed_licenses:
                raise SecurityError("license_denied")
            if block.get("redistributable") is not True:
                raise SecurityError("license_not_redistributable")
        else:
            _validate_license(manifest)
        if (tenant_id is None) != (user_id is None):
            raise SecurityError("scope_required")
        if tenant_id is not None and user_id is not None:
            enforce_provider_scope(tenant_id, user_id, manifest=manifest, request=request)
        return ProviderReview(
            allowed=True,
            provider_id=provider_id,
            version=version,
            key_id=proof.key_id,
            digest=proof.digest,
            capability_id=capability_id,
        )


def review_provider_manifest(
    manifest: Mapping[str, Any] | Any,
    *,
    trusted_keys: Mapping[str, Any] | Any,
    capability_id: str | None = None,
    tenant_id: str | None = None,
    user_id: str | None = None,
    request: Mapping[str, Any] | None = None,
    revocations: RevocationRegistry | None = None,
) -> ProviderReview:
    return ProviderSecurityPolicy(trusted_keys=trusted_keys, revocations=revocations).review(
        manifest,
        capability_id=capability_id,
        tenant_id=tenant_id,
        user_id=user_id,
        request=request,
    )


_SECRET_NAME = re.compile(
    r"(?:^|_)(?:api_?key|access_?key|secret|token|pass(?:word|phrase)?|credentials?|private_?key|cookie|auth|authorization|jwt|bearer)(?:$|_)",
    re.IGNORECASE,
)
_SECRET_ASSIGNMENT = re.compile(
    r"(?i)(api_?key|access_?key|secret|token|pass(?:word|phrase)?|credentials?)(=|%3D)([^\s&;]+)"
)
_BEARER = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+")
_PRIVATE_PEM = re.compile(r"-----BEGIN [^-]*PRIVATE KEY-----.*?-----END [^-]*PRIVATE KEY-----", re.DOTALL)


def _secret_key(key: Any) -> bool:
    return isinstance(key, str) and bool(_SECRET_NAME.search(key))


def _redact_url(value: str) -> str:
    try:
        parts = urlsplit(value)
        if not parts.scheme or not parts.netloc:
            return value
        host = parts.hostname or ""
        if parts.port is not None:
            host = f"{host}:{parts.port}"
        netloc = f"{REDACTED}@{host}" if parts.username is not None or parts.password is not None else parts.netloc
        query = urlencode(
            [(key, REDACTED if _secret_key(key) else item) for key, item in parse_qsl(parts.query, keep_blank_values=True)]
        )
        return urlunsplit((parts.scheme, netloc, parts.path, query, parts.fragment))
    except (TypeError, ValueError):
        return REDACTED


def _redact_string(value: str) -> str:
    if "PRIVATE KEY-----" in value:
        return _PRIVATE_PEM.sub(REDACTED, value)
    redacted = _BEARER.sub(f"Bearer {REDACTED}", value)
    redacted = _SECRET_ASSIGNMENT.sub(lambda match: f"{match.group(1)}{match.group(2)}{REDACTED}", redacted)
    if "://" in redacted:
        redacted = _redact_url(redacted)
    return redacted


def _redact(value: Any, *, parent_secret: bool = False) -> Any:
    if parent_secret:
        return REDACTED
    if isinstance(value, Mapping):
        env_name = value.get("name")
        env_secret = _secret_key(env_name)
        result = {}
        for key, item in value.items():
            secret = _secret_key(key) or (env_secret and key == "value")
            result[key] = _redact(item, parent_secret=secret)
        return result
    if isinstance(value, (list, tuple)):
        return [_redact(item) for item in value]
    if isinstance(value, str):
        return _redact_string(value)
    return value


def redact_sidecar_manifest(manifest: Mapping[str, Any] | Any) -> dict[str, Any]:
    """Project a sidecar manifest for logs/API responses without mutating it."""

    if not isinstance(manifest, Mapping) and hasattr(manifest, "model_dump"):
        manifest = manifest.model_dump(mode="python")
    if not isinstance(manifest, Mapping):
        raise SecurityError("manifest_invalid")
    return _redact(manifest)


_ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_HARD_BLOCKED_ENV = {
    "BASH_ENV",
    "ENV",
    "GCONV_PATH",
    "PYTHONBREAKPOINT",
    "PYTHONHOME",
    "PYTHONINSPECT",
    "PYTHONPATH",
    "PYTHONSTARTUP",
    "SSLKEYLOGFILE",
}
_HARD_BLOCKED_PREFIXES = ("DYLD_", "LD_")


def build_provider_environment(
    requested: Mapping[str, str] | None = None,
    *,
    allowed_vars: frozenset[str] | set[str] | tuple[str, ...] = (),
    provider_id: str = "",
    tenant_id: str = "",
    user_id: str = "",
) -> dict[str, str]:
    """Construct, never inherit, an environment for a sidecar process."""

    environment = {
        "PATH": "/usr/local/bin:/usr/bin:/bin",
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONNOUSERSITE": "1",
        "PYTHONHASHSEED": "0",
        "PANOPTES_PROVIDER_ID": provider_id,
        "PANOPTES_TENANT_ID": tenant_id,
        "PANOPTES_USER_ID": user_id,
    }
    if requested is None:
        return environment
    if not isinstance(requested, Mapping):
        raise SecurityError("environment_denied")
    allowed = set(allowed_vars)
    for name, value in requested.items():
        upper = name.upper() if isinstance(name, str) else ""
        denied = (
            not _ENV_NAME.fullmatch(upper)
            or name != upper
            or upper in _HARD_BLOCKED_ENV
            or upper.startswith(_HARD_BLOCKED_PREFIXES)
            or _secret_key(upper)
            or upper not in allowed
            or not isinstance(value, str)
            or "\x00" in value
            or "\n" in value
            or "\r" in value
        )
        if denied:
            raise SecurityError("environment_denied")
        environment[upper] = value
    return environment
