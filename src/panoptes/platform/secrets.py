"""用户/系统自配模型密钥的静态加密（Fernet）。

**为什么需要它，以及它为什么不是"绕过"凭证纪律**：
003 spec FR-045 要求**平台网关凭证**仅运行时注入内存——这条依然成立，平台自己的网关凭证
只从环境变量来，不落库。但"用户自行配置模型"（本次新增能力）要求密钥跨重启可用，
内存-only 无法满足；所以这里做的是**有界的、可审计的例外**：

1. 密钥用 Fernet（AES-128-CBC + HMAC）加密后入库；密钥文件 `var/secret.key` 权限 0600；
2. 任何读接口只回**掩码**（后 4 位），完整值永不出库；
3. 日志、异常、产物一律经 `panoptes.llm.credentials.redact()` 脱敏；
4. `var/` 已在 `.gitignore` 内，密钥不进仓库。

若部署方不接受加密落盘，把 `PANOPTES_ALLOW_USER_CONFIG=0` 且不配系统模型即可回到
"仅环境变量"的形态——两条路都保留。
"""

from __future__ import annotations

import os
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken


class SecretBoxError(RuntimeError):
    """密钥箱不可用——必须明确失败，禁止退化成"以明文存储"。"""


class SecretBox:
    """对称密钥箱。`key_path` 不存在时生成（0600）。"""

    def __init__(self, key_path: Path):
        self.key_path = Path(key_path)

    def _load_or_create_key(self) -> bytes:
        p = self.key_path
        p.parent.mkdir(parents=True, exist_ok=True)
        if p.exists():
            raw = p.read_bytes().strip()
            if raw:
                return raw
        key = Fernet.generate_key()
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(key)
        return key

    def ensure_key(self) -> bool:
        """确保密钥文件存在（不存在则生成）。返回是否可用。

        备份调用它：**没有密钥的备份等于半个备份**——将来用户存了新密钥，
        只还原数据库那份快照会全部解不开。缺失时于备份时生成，快照才是完整的。
        """
        try:
            self._load_or_create_key()
            return True
        except OSError:
            return False

    def available(self) -> bool:
        try:
            self._load_or_create_key()
            return True
        except OSError:
            return False

    def encrypt(self, plain: str) -> str:
        if not plain:
            return ""
        try:
            return Fernet(self._load_or_create_key()).encrypt(plain.encode("utf-8")).decode("ascii")
        except (OSError, ValueError) as exc:  # 含 key 文件不可写/内容非法
            raise SecretBoxError(f"密钥箱不可用：{type(exc).__name__}") from exc

    def decrypt(self, token: str) -> str:
        if not token:
            return ""
        try:
            return Fernet(self._load_or_create_key()).decrypt(token.encode("ascii")).decode("utf-8")
        except (InvalidToken, OSError, ValueError) as exc:
            # 常见原因：`var/secret.key` 被换掉或丢失（换了机器/清了 var/）。必须报错而不是返回空串，
            # 否则会以"空密钥"去调模型，得到一个看起来像模型故障的失败。
            raise SecretBoxError("已存密钥无法解密（secret.key 可能已更换或丢失），请在模型配置页重新填写") from exc


def mask(secret: str) -> str:
    """掩码：只保留后 4 位。空值返回空串（未配置），短值全部打码。"""
    if not secret:
        return ""
    return "••••" + secret[-4:] if len(secret) > 4 else "••••"
