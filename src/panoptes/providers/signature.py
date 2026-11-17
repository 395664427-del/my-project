"""Detached Ed25519 signatures for external capability-provider manifests.

The trusted public key is always supplied by the caller.  A key embedded in an
untrusted manifest is never used to authenticate that same manifest.
"""

from __future__ import annotations

import base64
import binascii
import copy
import hashlib
import json
from dataclasses import dataclass
from typing import Any, Mapping

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import (
    Ed25519PrivateKey,
    Ed25519PublicKey,
)
from cryptography.hazmat.primitives.serialization import (
    Encoding,
    PublicFormat,
    load_der_private_key,
    load_der_public_key,
    load_pem_private_key,
    load_pem_public_key,
)


class ProviderSignatureError(ValueError):
    """A stable, non-secret signature failure code."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(f"{code}: {message}")


@dataclass(frozen=True)
class SignatureProof:
    algorithm: str
    key_id: str
    digest: str


def _as_manifest_dict(manifest: Mapping[str, Any] | Any) -> dict[str, Any]:
    if not isinstance(manifest, Mapping) and hasattr(manifest, "model_dump"):
        manifest = manifest.model_dump(mode="python")
    if not isinstance(manifest, Mapping):
        raise ProviderSignatureError("manifest_invalid", "provider manifest must be a mapping")
    try:
        return copy.deepcopy(dict(manifest))
    except Exception as exc:
        raise ProviderSignatureError("manifest_invalid", "provider manifest is not copyable") from exc


def _require_json_keys(value: Any, seen: set[int] | None = None) -> None:
    seen = seen or set()
    if isinstance(value, Mapping):
        identity = id(value)
        if identity in seen:
            raise ProviderSignatureError("manifest_invalid", "manifest contains a reference cycle")
        seen.add(identity)
        for key, item in value.items():
            if not isinstance(key, str):
                raise ProviderSignatureError("manifest_invalid", "manifest object keys must be strings")
            _require_json_keys(item, seen)
        seen.remove(identity)
    elif isinstance(value, (list, tuple)):
        identity = id(value)
        if identity in seen:
            raise ProviderSignatureError("manifest_invalid", "manifest contains a reference cycle")
        seen.add(identity)
        for item in value:
            _require_json_keys(item, seen)
        seen.remove(identity)


def canonical_provider_payload(manifest: Mapping[str, Any] | Any) -> bytes:
    """Return deterministic UTF-8 JSON, excluding only the detached signature block."""

    payload = _as_manifest_dict(manifest)
    payload.pop("signature", None)
    _require_json_keys(payload)
    try:
        text = json.dumps(
            payload,
            ensure_ascii=False,
            allow_nan=False,
            sort_keys=True,
            separators=(",", ":"),
        )
    except (TypeError, ValueError) as exc:
        raise ProviderSignatureError("manifest_invalid", "manifest is not canonical JSON") from exc
    return text.encode("utf-8")


def provider_manifest_digest(manifest: Mapping[str, Any] | Any) -> str:
    return hashlib.sha256(canonical_provider_payload(manifest)).hexdigest()


def _decode_text_key(value: str, *, private: bool) -> bytes:
    text = value.strip()
    if not text:
        raise ProviderSignatureError("key_invalid", "empty signing key")
    raw = text.encode("ascii", errors="strict")
    if text.startswith("-----BEGIN"):
        return raw
    if not private:
        try:
            decoded = bytes.fromhex(text)
            if len(decoded) == 32:
                return decoded
        except ValueError:
            pass
    try:
        return base64.b64decode(text, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ProviderSignatureError("key_invalid", "key must be raw, PEM, DER, hex, or base64") from exc


def _load_public_key(value: Ed25519PublicKey | str | bytes) -> Ed25519PublicKey:
    if isinstance(value, Ed25519PublicKey):
        return value
    try:
        raw = _decode_text_key(value, private=False) if isinstance(value, str) else value
        if not isinstance(raw, bytes):
            raise TypeError("unsupported public key")
        if len(raw) == 32:
            return Ed25519PublicKey.from_public_bytes(raw)
        if raw.startswith(b"-----BEGIN"):
            key = load_pem_public_key(raw)
        else:
            key = load_der_public_key(raw)
    except (TypeError, ValueError, binascii.Error, UnicodeError) as exc:
        raise ProviderSignatureError("key_invalid", "invalid Ed25519 public key") from exc
    if not isinstance(key, Ed25519PublicKey):
        raise ProviderSignatureError("key_invalid", "public key is not Ed25519")
    return key


def _load_private_key(value: Ed25519PrivateKey | str | bytes) -> Ed25519PrivateKey:
    if isinstance(value, Ed25519PrivateKey):
        return value
    try:
        raw = _decode_text_key(value, private=True) if isinstance(value, str) else value
        if not isinstance(raw, bytes):
            raise TypeError("unsupported private key")
        if len(raw) == 32:
            return Ed25519PrivateKey.from_private_bytes(raw)
        if raw.startswith(b"-----BEGIN"):
            key = load_pem_private_key(raw, password=None)
        else:
            key = load_der_private_key(raw, password=None)
    except (TypeError, ValueError, binascii.Error, UnicodeError) as exc:
        raise ProviderSignatureError("key_invalid", "invalid Ed25519 private key") from exc
    if not isinstance(key, Ed25519PrivateKey):
        raise ProviderSignatureError("key_invalid", "private key is not Ed25519")
    return key


def sign_provider_manifest(
    manifest: Mapping[str, Any] | Any,
    private_key: Ed25519PrivateKey | str | bytes,
    *,
    key_id: str,
) -> dict[str, Any]:
    """Return a signed copy; the input manifest and private key are never logged."""

    if not isinstance(key_id, str) or not key_id.strip():
        raise ProviderSignatureError("key_id_required", "a trusted key id is required")
    payload = _as_manifest_dict(manifest)
    signature = _load_private_key(private_key).sign(canonical_provider_payload(payload))
    payload["signature"] = {
        "algorithm": "Ed25519",
        "key_id": key_id.strip(),
        "value": base64.b64encode(signature).decode("ascii"),
    }
    return payload


def _select_trusted_key(
    trusted_keys: Mapping[str, Ed25519PublicKey | str | bytes] | Ed25519PublicKey | str | bytes,
    key_id: str,
) -> Ed25519PublicKey | str | bytes:
    if isinstance(trusted_keys, Mapping):
        if key_id not in trusted_keys:
            raise ProviderSignatureError("key_untrusted", "manifest key id is not in the trust store")
        return trusted_keys[key_id]
    return trusted_keys


def verify_provider_manifest(
    manifest: Mapping[str, Any] | Any,
    trusted_keys: Mapping[str, Ed25519PublicKey | str | bytes] | Ed25519PublicKey | str | bytes,
) -> SignatureProof:
    """Verify the detached signature or raise :class:`ProviderSignatureError`."""

    payload = _as_manifest_dict(manifest)
    block = payload.get("signature")
    if not isinstance(block, Mapping):
        raise ProviderSignatureError("signature_required", "unsigned providers are disabled")
    algorithm = block.get("algorithm")
    key_id = block.get("key_id")
    encoded = block.get("value", block.get("signature"))
    if algorithm != "Ed25519" or not isinstance(key_id, str) or not key_id or not isinstance(encoded, str):
        raise ProviderSignatureError("signature_invalid", "malformed Ed25519 signature block")
    try:
        signature = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ProviderSignatureError("signature_invalid", "signature is not valid base64") from exc
    if len(signature) != 64:
        raise ProviderSignatureError("signature_invalid", "Ed25519 signature must be 64 bytes")
    public_key = _load_public_key(_select_trusted_key(trusted_keys, key_id))
    canonical = canonical_provider_payload(payload)
    try:
        public_key.verify(signature, canonical)
    except InvalidSignature as exc:
        raise ProviderSignatureError("signature_invalid", "signature verification failed") from exc
    return SignatureProof(
        algorithm="Ed25519",
        key_id=key_id,
        digest=hashlib.sha256(canonical).hexdigest(),
    )


def public_key_base64(public_key: Ed25519PublicKey) -> str:
    """Serialize a public (never private) key for a trust-store configuration."""

    return base64.b64encode(public_key.public_bytes(Encoding.Raw, PublicFormat.Raw)).decode("ascii")
