"""口令、令牌与 API Key 的密码学原语（003 FR-001/009/010）。

三条纪律：
1. **口令不落明文**：scrypt（stdlib `hashlib`，内存硬）逐用户随机盐；校验用 `compare_digest`。
2. **API Key 不落明文**：库里只存 `sha256(key)` 与展示用前缀；完整值只在签发响应里出现一次
   （宪法 Principle VIII）。使用 `sha256` 而非 scrypt 是因为 Key 本身是 256 位随机串，
   不存在"弱口令被爆破"的问题，且每次请求都要查表，需要 O(1)。
3. **令牌可撤销性**：JWT 是自包含的，签发后无法单独作废；因此 JWT 只用于**用户会话**（短期），
   而对外集成一律走 API Key（可吊销）。用户停用/改密时，平台按 `users.token_epoch` 让旧令牌失效。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
from dataclasses import dataclass

import jwt

SCRYPT_N = 2 ** 14
SCRYPT_R = 8
SCRYPT_P = 1
_DK_LEN = 32


# ---------------------------------------------------------------------------
# 口令
# ---------------------------------------------------------------------------
def hash_password(password: str) -> str:
    if not password:
        raise ValueError("口令不得为空")
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=SCRYPT_N, r=SCRYPT_R, p=SCRYPT_P, dklen=_DK_LEN)
    return "scrypt${}${}${}${}${}".format(
        SCRYPT_N, SCRYPT_R, SCRYPT_P,
        base64.b64encode(salt).decode("ascii"),
        base64.b64encode(dk).decode("ascii"),
    )


def verify_password(password: str, encoded: str) -> bool:
    try:
        scheme, n, r, p, salt_b64, hash_b64 = encoded.split("$")
        if scheme != "scrypt":
            return False
        dk = hashlib.scrypt(
            password.encode("utf-8"),
            salt=base64.b64decode(salt_b64),
            n=int(n), r=int(r), p=int(p), dklen=len(base64.b64decode(hash_b64)),
        )
        return hmac.compare_digest(dk, base64.b64decode(hash_b64))
    except (ValueError, TypeError):
        return False


def password_problem(password: str) -> str:
    """口令强度下限（返回空串 = 合格）。刻意保持"就一条硬要求"，避免过度约束。"""
    if len(password or "") < 8:
        return "password_too_short"
    return ""


# ---------------------------------------------------------------------------
# 会话令牌（JWT HS256）
# ---------------------------------------------------------------------------
ISSUER = "panoptes-platform"


def issue_token(*, user_id: str, tenant_id: str, role: str, epoch: int, secret: bytes, ttl_hours: int) -> tuple[str, str]:
    """返回 `(token, expires_at_iso)`。`epoch` 用于让改密/停用后的旧令牌立即失效。"""
    now = int(time.time())
    exp = now + int(ttl_hours * 3600)
    payload = {
        "iss": ISSUER, "sub": user_id, "tid": tenant_id, "role": role,
        "epoch": epoch, "iat": now, "exp": exp, "jti": secrets.token_hex(8),
    }
    token = jwt.encode(payload, secret, algorithm="HS256")
    return token, time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(exp))


def decode_token(token: str, secret: bytes) -> dict | None:
    """解码并校验；任何异常都返回 None（调用方统一按"未认证"处理，不区分原因以免泄露）。"""
    try:
        return jwt.decode(token, secret, algorithms=["HS256"], issuer=ISSUER)
    except jwt.PyJWTError:
        return None


# ---------------------------------------------------------------------------
# API Key
# ---------------------------------------------------------------------------
KEY_PREFIX = "pk_"


@dataclass(frozen=True)
class IssuedKey:
    full: str        #: 完整密钥——只在签发响应里出现这一次
    prefix: str      #: 展示用前缀（`pk_` + 8 位）
    digest: str      #: 入库的 sha256


def new_api_key() -> IssuedKey:
    body = secrets.token_urlsafe(32)
    full = f"{KEY_PREFIX}{body}"
    return IssuedKey(full=full, prefix=full[:11], digest=hash_api_key(full))


def hash_api_key(full: str) -> str:
    return hashlib.sha256(full.encode("utf-8")).hexdigest()


def is_api_key(token: str) -> bool:
    return bool(token) and token.startswith(KEY_PREFIX)


def gen_id(prefix: str) -> str:
    """短 id；任务 id 会用作目录名，故只取 `[a-z0-9]`。"""
    return f"{prefix}{secrets.token_hex(8)}"


# ---------------------------------------------------------------------------
# 媒体签名 token（003 收口）
# ---------------------------------------------------------------------------
def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64d(text: str) -> bytes:
    pad = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + pad)


def issue_media_token(secret: bytes, *, tenant_id: str, user_id: str, task_id: str,
                      kind: str, name: str, exp: int) -> str:
    """签发单个对象、单个用途的短时 token。

    Token = `v1.<base64url(payload)>.<hmac>`；payload 只含授权事实，不含凭证。
    `exp` 是 Unix 秒——跨时区表示不会歧义。
    """
    payload = json.dumps({
        "t": tenant_id, "u": user_id, "k": task_id, "kind": kind,
        "n": name, "e": int(exp),
    }, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")
    body = _b64e(payload)
    sig = hmac.new(secret, body.encode("ascii"), hashlib.sha256).hexdigest()
    return f"v1.{body}.{sig}"


def verify_media_token(secret: bytes, token: str) -> dict | None:
    """验签 + 过期检查；任何失败返回 None（调用方统一 404，不区分原因）。"""
    try:
        version, body, sig = str(token or "").split(".", 2)
        if version != "v1":
            return None
        expected = hmac.new(secret, body.encode("ascii"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, sig):
            return None
        data = json.loads(_b64d(body).decode("utf-8"))
        if int(data.get("e") or 0) <= int(time.time()):
            return None
        for key in ("t", "u", "k", "kind"):
            if not str(data.get(key) or ""):
                return None
        # `name` 只对产物/帧必填；原始视频的用途是"整个任务的原片"，没有单文件名。
        if data.get("kind") != "original" and not str(data.get("n") or ""):
            return None
        return data
    except (ValueError, TypeError, KeyError, json.JSONDecodeError):
        return None
