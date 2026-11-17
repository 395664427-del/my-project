"""Non-secret, expiring gateway/model-profile attestation validation."""
from __future__ import annotations

import hmac
from typing import Any

from .common import canonical_sha256, require, valid_hex, valid_id

PROFILE_KEYS = {
    "profile_id", "tenant_id", "user_id", "enabled", "vision", "fast_model",
    "strong_model", "source", "base_url_sha256", "verify_ssl",
}
GATEWAY_KEYS = {"base_url_sha256", "provider", "api_style", "tls_sha256", "endpoint_class"}
ATTESTATION_KEYS = {
    "schema_version", "profile", "gateway", "model_ids", "nonce", "issued_at",
    "expires_at", "attestation_sha256",
}
MODEL_ROLES = ("semantic_fast", "semantic_strong", "local_measurement")


def _public_fingerprint(value: dict[str, Any], allowed: set[str], label: str) -> str:
    require(isinstance(value, dict) and set(value) == allowed,
            f"{label}_PUBLIC_SHAPE_INVALID",
            f"{label} 非秘密字段不完整或含未许可字段。",
            f"{label} public fields are incomplete or contain unapproved fields.")
    for key in ("base_url_sha256", "tls_sha256"):
        if key in value:
            require(valid_hex(value[key]), f"{label}_FINGERPRINT_INVALID",
                    f"{label} fingerprint 无效。", f"{label} fingerprint is invalid.")
    return canonical_sha256(value)


def profile_fingerprint(profile: dict[str, Any]) -> str:
    return _public_fingerprint(profile, PROFILE_KEYS, "PROFILE")


def gateway_fingerprint(gateway: dict[str, Any]) -> str:
    return _public_fingerprint(gateway, GATEWAY_KEYS, "GATEWAY")


def build_gateway_attestation(profile: dict[str, Any], gateway: dict[str, Any], *,
                              model_ids: dict[str, list[str]], nonce: str,
                              issued_at: int, expires_at: int) -> dict[str, Any]:
    require(valid_id(nonce), "ATTESTATION_NONCE_INVALID",
            "attestation nonce 无效。", "The attestation nonce is invalid.")
    require(set(model_ids) == set(MODEL_ROLES)
            and all(isinstance(model_ids[role], list) for role in MODEL_ROLES),
            "ATTESTATION_MODELS_INVALID", "attestation 模型集合无效。",
            "The attestation model set is invalid.")
    payload = {
        "schema_version": "043-gateway-profile-attestation@1",
        "profile": {
            "id": profile["profile_id"],
            "tenant_id": profile["tenant_id"],
            "user_id": profile["user_id"],
            "fingerprint": profile_fingerprint(profile),
        },
        "gateway": {"fingerprint": gateway_fingerprint(gateway)},
        "model_ids": model_ids,
        "nonce": nonce,
        "issued_at": issued_at,
        "expires_at": expires_at,
    }
    return {**payload, "attestation_sha256": canonical_sha256(payload)}


def validate_gateway_attestation(attestation: dict[str, Any], *,
                                 tenant_id: str, user_id: str, profile_id: str,
                                 expected_nonce: str,
                                 allowed_model_ids: dict[str, list[str]],
                                 expected_gateway_fingerprint: str | None = None,
                                 current_profile: dict[str, Any] | None = None,
                                 current_gateway: dict[str, Any] | None = None,
                                 now: int) -> dict[str, Any]:
    require(isinstance(attestation, dict) and set(attestation) == ATTESTATION_KEYS,
            "ATTESTATION_SHAPE_INVALID",
            "attestation 字段不完整或含未许可/敏感字段。",
            "The attestation is incomplete or contains unapproved/sensitive fields.")
    payload = {key: value for key, value in attestation.items() if key != "attestation_sha256"}
    require(attestation["schema_version"] == "043-gateway-profile-attestation@1"
            and valid_hex(attestation["attestation_sha256"])
            and hmac.compare_digest(attestation["attestation_sha256"], canonical_sha256(payload)),
            "ATTESTATION_HASH_MISMATCH",
            "attestation 被篡改或哈希不符。",
            "The attestation was tampered with or its hash differs.")
    profile = attestation["profile"]
    require(profile.get("id") == profile_id
            and profile.get("tenant_id") == tenant_id
            and profile.get("user_id") == user_id,
            "ATTESTATION_OWNER_MISMATCH",
            "attestation 的 tenant/user/profile 不匹配。",
            "The attestation tenant/user/profile does not match.")
    require(valid_id(expected_nonce), "ATTESTATION_NONCE_INVALID",
            "期望 attestation nonce 无效。", "The expected attestation nonce is invalid.")
    require(hmac.compare_digest(str(attestation["nonce"]), expected_nonce),
            "ATTESTATION_NONCE_MISMATCH",
            "attestation nonce 不匹配。", "The attestation nonce does not match.")
    issued = attestation["issued_at"]
    expires = attestation["expires_at"]
    require(all(not isinstance(value, bool) and isinstance(value, int) for value in (issued, expires, now))
            and issued <= now < expires,
            "ATTESTATION_EXPIRED_OR_INVALID_TIME",
            "attestation 已过期、尚未生效或时间无效。",
            "The attestation is expired, not yet valid, or has invalid times.")
    models = attestation["model_ids"]
    require(set(models) == set(MODEL_ROLES), "ATTESTATION_MODELS_INVALID",
            "attestation 模型角色不完整。", "Attestation model roles are incomplete.")
    for role in MODEL_ROLES:
        declared = models[role]
        allowed = allowed_model_ids.get(role) or []
        require(isinstance(declared, list)
                and all(isinstance(model, str) and model in allowed for model in declared),
                "ATTESTATION_MODEL_NOT_ALLOWED",
                "attestation 含允许清单之外的模型。",
                "The attestation contains a model outside the allowed set.")
    if expected_gateway_fingerprint is not None:
        require(hmac.compare_digest(attestation["gateway"]["fingerprint"],
                                    expected_gateway_fingerprint),
                "GATEWAY_FINGERPRINT_MISMATCH",
                "当前 gateway fingerprint 不匹配。",
                "The current gateway fingerprint differs.")
    independent = current_profile is not None and current_gateway is not None
    if current_profile is not None:
        require(current_profile.get("fast_model") in models["semantic_fast"]
                and current_profile.get("strong_model") in models["semantic_strong"],
                "ATTESTATION_PROFILE_MODEL_MISMATCH",
                "声明模型集合与当前 profile 不一致。",
                "The declared model set differs from the current profile.")
        require(hmac.compare_digest(profile["fingerprint"], profile_fingerprint(current_profile)),
                "PROFILE_FINGERPRINT_MISMATCH",
                "当前公开 profile fingerprint 不匹配。",
                "The current public profile fingerprint differs.")
    if current_gateway is not None:
        actual_gateway = gateway_fingerprint(current_gateway)
        require(hmac.compare_digest(attestation["gateway"]["fingerprint"], actual_gateway),
                "GATEWAY_FINGERPRINT_MISMATCH",
                "当前公开 gateway fingerprint 不匹配。",
                "The current public gateway fingerprint differs.")
        if expected_gateway_fingerprint is not None:
            require(hmac.compare_digest(actual_gateway, expected_gateway_fingerprint),
                    "GATEWAY_FINGERPRINT_MISMATCH",
                    "当前 gateway fingerprint 与执行快照不匹配。",
                    "The current gateway fingerprint differs from the execution snapshot.")
    return {
        "attestation_valid": True,
        "owner_verified": True,
        "models_verified": True,
        "nonce_verified": True,
        "validity_window_verified": True,
        "current_gateway_independently_verified": independent,
        "external_gateway_execution_evidence_required": not independent,
    }
