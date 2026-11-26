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
import re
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


#: 常见弱口令小字典（大小写不敏感、去首尾空白后精确匹配）。**不是完整泄露库**：
#: 目标是挡住最常见的"看起来合规"组合（纯数字/纯字母会被字母+数字规则先拦下，
#: 这里主要拦混合形态），不承诺对抗专用字典爆破。
_WEAK_PASSWORDS = frozenset({
    "12345678", "123456789", "1234567890", "12341234", "11111111", "00000000",
    "88888888", "66666666", "12345678a", "123456789a", "a1234567", "a12345678",
    "a123456789", "abc12345", "abcd1234", "aa123456", "asdf1234", "zxcv1234",
    "password", "password1", "password123", "passw0rd", "p@ssw0rd", "p@ssword",
    "admin123", "admin1234", "root1234", "user1234", "test1234", "welcome1",
    "qwerty123", "1q2w3e4r", "1qaz2wsx", "1234qwer", "qwer1234",
    "iloveyou", "5201314520", "woaini1314", "monkey123", "dragon123",
})


def password_problem(password: str) -> str:
    """口令强度下限（返回空串 = 合格）——注册/自助改密/管理员建号/CLI 共用单点。

    与前端 auth.js 的规则对齐（此前后端仅≥8位，前后端不一致）：
    1. 至少 8 位；
    2. 同时含 ASCII 字母与数字（`[A-Za-z]` + `\\d`，与前端正则同口径）；
    3. 拒绝常见弱口令（小字典，大小写不敏感）。
    错误码经 `password_problem_message()` 取双语文案（app.py/CLI 接线）。
    """
    pw = password or ""
    if len(pw) < 8:
        return "password_too_short"
    if not (re.search(r"[A-Za-z]", pw) and re.search(r"\d", pw)):
        return "password_needs_letter_digit"
    if pw.strip().lower() in _WEAK_PASSWORDS:
        return "password_too_common"
    return ""


def password_problem_message(code: str, lang: str = "zh") -> str:
    """口令策略错误码的双语文案（zh/en 同批；未知码退化为码本身，不静默空串）。

    供 app.py 的 ApiError 文案与 CLI（__main__ 建号/重置口令）接线使用；
    messages.py 的 ERRORS 表由 lead 同批补键（文案以本表为准）。
    """
    table = {
        "password_too_short": {
            "zh": "口令至少 8 位。",
            "en": "The password must be at least 8 characters.",
        },
        "password_needs_letter_digit": {
            "zh": "口令需同时包含字母与数字（与注册页规则一致）。",
            "en": "The password must contain both letters and digits (same rule as the sign-up page).",
        },
        "password_too_common": {
            "zh": "该口令过于常见，请换一个不易被猜到的组合。",
            "en": "That password is too common; choose a combination that is not easily guessed.",
        },
    }
    entry = table.get(code)
    if not entry:
        return code
    return entry.get(lang) or entry["zh"]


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
