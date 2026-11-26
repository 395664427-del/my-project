"""凭证保全：加密密钥指纹、一致性备份、可解密性体检（003 §7.5 的运营面）。

**为什么需要这个模块**：多用户平台上，每个用户的模型密钥都是"只存一次、之后只回掩码"的——
一旦 `var/secret.key` 丢了或被换掉，库里那些密文就**永久无法解密**，用户看到的是"配置还在、
但用不了"，而平台侧没有任何工具能告诉他发生了什么。三类工具补上这个缺口：

1. `fingerprint()`：加密密钥的短指纹（8 位十六进制）。它不泄露密钥本身，但能让运维核对
   "现在用的还是备份里那一把吗"——这是"我的密钥没丢"唯一可验证的说法。
2. `backup()`：`platform.db` + `secret.key` 的**一致性**快照（SQLite 用官方 backup API 取，
   不信文件拷贝；密钥文件按 0600 写出、**权限与原文件一致**）。两者必须一起备份，
   分开备份等于没备份。
3. `audit_readability()`：逐个已存配置试解密（不解出明文、不记录任何明文），
   报出"哪条读不出来了"。这是"信息丢失"的探测器——丢失本身无法挽回，但必须**可见**。
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from . import repo
from .config import PlatformSettings
from .db import Database, now_iso
from .secrets import SecretBox, SecretBoxError


def _encrypt_key_file(src: Path, dest: Path, passphrase: str) -> None:
    """用口令派生密钥加密备份中的密钥文件（PBKDF2-SHA256 + Fernet）。

    备份目录里放明文 `secret.key` 等于把"所有用户模型密钥"的钥匙放在同一张纸上；
    生产环境必须给 `PANOPTES_BACKUP_PASSPHRASE`，否则 `backup()` 直接拒绝。
    """
    from cryptography.fernet import Fernet
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

    salt = os.urandom(16)
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=390000)
    key = base64.urlsafe_b64encode(kdf.derive(passphrase.encode("utf-8")))
    token = Fernet(key).encrypt(src.read_bytes())
    dest.write_text("PANOPTES-BACKUP-V1\n"
                    + base64.b64encode(salt).decode("ascii") + "\n"
                    + token.decode("ascii") + "\n", encoding="ascii")
    os.chmod(dest, 0o600)


def decrypt_key_file(path: Path, passphrase: str) -> bytes:
    """恢复用：解密 `*.key.enc`，返回原始密钥字节（调用方负责 0600 落盘）。"""
    from cryptography.fernet import Fernet
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

    lines = Path(path).read_text(encoding="ascii").splitlines()
    if len(lines) != 3 or lines[0] != "PANOPTES-BACKUP-V1":
        raise ValueError("not a Video Arts encrypted key backup")
    salt = base64.b64decode(lines[1])
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=390000)
    key = base64.urlsafe_b64encode(kdf.derive(passphrase.encode("utf-8")))
    return Fernet(key).decrypt(lines[2].encode("ascii"))


def fingerprint(key_path: Path) -> str:
    """加密密钥的短指纹（sha256 前 8 位十六进制）。

    为什么可以外露：它是哈希，反推不出密钥；但换了密钥文件它就变，
    于是"备份里的密钥和现在用的是不是同一把"变成一句可核对的话，而不是靠记忆。
    """
    try:
        raw = Path(key_path).read_bytes()
    except OSError:
        return ""
    return hashlib.sha256(raw).hexdigest()[:8]


def audit_readability(db: Database, box: SecretBox) -> list[dict]:
    """逐条检查已存配置能否解密。返回**读不出来的清单**（不含任何密钥内容）。"""
    bad: list[dict] = []
    for row in db.query("SELECT scope, owner_id, label, updated_at, api_key_enc FROM model_configs"):
        enc = row["api_key_enc"] or ""
        if not enc:
            continue
        try:
            box.decrypt(enc)
        except SecretBoxError:
            # **不在这里拼"（系统）"这种中文文案**：接口一旦带中文，英文界面要么露出中文、
            # 要么被迫在前端做字符串匹配。改成结构化事实，文案由前端按语言出。
            is_system = row["scope"] == "system"
            bad.append({
                "scope": row["scope"], "is_system": is_system,
                "owner": "" if is_system else (row["owner_id"] or ""),
                "label": row["label"] or "", "saved_at": row["updated_at"] or "",
            })
    return bad


def backup(settings: PlatformSettings, db: Database, box: SecretBox, *, note: str = "",
           storage=None, passphrase: str = "") -> dict:
    """把关系库 + 密钥 + 对象清单一起快照到 `var/backups/<UTC 时间戳>/`。

    **不自动删除旧备份**：删备份是不可逆动作，交给运维决定（本函数只报告已用磁盘）。
    SQLite 用官方在线备份 API；PostgreSQL 用 `pg_dump`（两者都不能靠直接拷贝文件）。
    密钥必须成对：`secret.key`（凭证）、`jwt.key`（会话）、`media.key`（媒体签名）。

    安全：生产环境要求提供 `PANOPTES_BACKUP_PASSPHRASE`，三把密钥写成
    `*.key.enc`（PBKDF2+Fernet），不再把明文钥匙放在备份目录。
    """
    passphrase = (passphrase or os.environ.get("PANOPTES_BACKUP_PASSPHRASE", "")).strip()
    if settings.environment in ("production", "prod") and not passphrase:
        raise OSError("production backup requires PANOPTES_BACKUP_PASSPHRASE "
                      "(plaintext key files are not allowed)")
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dest = settings.var_dir / "backups" / stamp
    suffix = 0
    while dest.exists():
        suffix += 1
        dest = settings.var_dir / "backups" / f"{stamp}-{suffix}"
    dest.mkdir(parents=True, exist_ok=False)

    files: list[str] = []
    if db.dialect == "postgresql":
        import subprocess

        dump = dest / "platform.sql"
        proc = subprocess.run(["pg_dump", "--no-owner", "--no-privileges", db.url],
                              capture_output=True, text=True, timeout=600)
        if proc.returncode != 0:
            raise OSError(f"pg_dump failed: {proc.stderr.strip()[:300]}")
        dump.write_text(proc.stdout, encoding="utf-8")
        files.append("platform.sql")
    else:
        # 数据库：用 SQLite 的在线备份 API（WAL 下文件拷贝可能拿到不一致的快照）
        dst = sqlite3.connect(str(dest / "platform.db"))
        try:
            db.connect().backup(dst)
        finally:
            dst.close()
        files.append("platform.db")

    # 先确保加密密钥存在：备份里少了它，将来"只还原数据库"会让所有已存密钥解不开
    key_ok = box.ensure_key() and settings.secret_key_path.exists()
    # 会话/媒体密钥也纳入备份：缺失时按需生成，保证恢复后令牌与媒体链接的密钥口径一致。
    settings.jwt_secret()
    settings.media_secret()
    for key_path, label in ((settings.secret_key_path, "secret.key"),
                            (settings.jwt_key_path, "jwt.key"),
                            (settings.media_key_path, "media.key")):
        if not Path(key_path).exists() and label == "secret.key" and not key_ok:
            continue
        if label != "secret.key" and not Path(key_path).exists():
            continue
        out = dest / (label + ".enc" if passphrase else label)
        if passphrase:
            _encrypt_key_file(Path(key_path), out, passphrase)
        else:
            fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "wb") as f, open(key_path, "rb") as src:
                shutil.copyfileobj(src, f)
        files.append(out.name)

    # 对象清单：恢复时据此校验"库说有的对象，存储里是不是还在"（不含对象内容）
    objects_path = dest / "objects.jsonl"
    rows = db.query(
        "SELECT object_key, size_bytes, sha256, kind, task_id, video_id, tenant_id, user_id"
        " FROM storage_objects WHERE deleted_at IS NULL ORDER BY created_at")
    with open(objects_path, "w", encoding="utf-8") as f:
        for row in rows:
            f.write(json.dumps(dict(row), ensure_ascii=False) + "\n")
    files.append("objects.jsonl")

    manifest = {
        "created_at": now_iso(),
        "note": note,
        "dialect": db.dialect,
        "files": files,
        "key_fingerprint": fingerprint(settings.secret_key_path),
        "media_key_fingerprint": fingerprint(settings.media_key_path),
        "object_count": len(rows),
        "keys_encrypted": bool(passphrase),
        "key_files": [f for f in files if f.endswith(".key") or f.endswith(".key.enc")],
        "sizes": {p.name: p.stat().st_size for p in dest.iterdir() if p.is_file()},
        "reminder": ("恢复时关系库与 secret.key 必须成对还原；只还原库会让已存密钥全部无法解密。"
                     + (" 密钥文件已加密，恢复用 PANOPTES_BACKUP_PASSPHRASE 解密。" if passphrase else "")),
        "excludes": ["uploads/（上传的原始视频）", "tasks/（任务产物：观影包/报告/标注视频/证据帧）",
                     "engine-cache/（引擎结果缓存，可重建）"],
        "scope_note": "本快照保全账号、配置、任务记录、对象清单与三把密钥；对象内容请按对象存储自身的备份策略保全。",
    }
    (dest / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2),
                                       encoding="utf-8")
    return {"name": dest.name, "path": str(dest.relative_to(settings.var_dir)),
            "created_at": manifest["created_at"], "files": manifest["files"],
            "key_fingerprint": manifest["key_fingerprint"],
            "size_bytes": sum(manifest["sizes"].values()), "key_included": key_ok,
            "keys_encrypted": bool(passphrase),
            "note": note}


def verify_objects(db: Database, storage) -> dict:
    """按 `storage_objects` 清单校验对象存在性；返回缺失/大小不符的清单。"""
    rows = db.query("SELECT object_key, size_bytes FROM storage_objects WHERE deleted_at IS NULL")
    missing, size_mismatch = [], []
    for raw in rows:
        row = dict(raw)
        meta = storage.head(row["object_key"])
        if not meta:
            missing.append(row["object_key"])
        elif int(row.get("size_bytes") or 0) and int(meta.get("size_bytes") or 0) != int(row["size_bytes"]):
            size_mismatch.append({"key": row["object_key"],
                                  "expected": int(row["size_bytes"]),
                                  "actual": int(meta.get("size_bytes") or 0)})
    return {"total": len(rows), "missing": missing, "size_mismatch": size_mismatch,
            "ok": not missing and not size_mismatch}


def list_backups(settings: PlatformSettings) -> list[dict]:
    root = settings.var_dir / "backups"
    if not root.is_dir():
        return []
    out = []
    for d in sorted(root.iterdir(), reverse=True):
        if not d.is_dir():
            continue
        manifest = {}
        try:
            manifest = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            manifest = {}
        files = manifest.get("files") or sorted(p.name for p in d.iterdir())
        out.append({
            "name": d.name,
            "created_at": manifest.get("created_at", ""),
            "files": files,
            "key_fingerprint": manifest.get("key_fingerprint", ""),
            "key_included": "secret.key" in files or "secret.key.enc" in files,
            "keys_encrypted": bool(manifest.get("keys_encrypted")
                                   or any(f.endswith(".key.enc") for f in files)),
            "size_bytes": sum(p.stat().st_size for p in d.iterdir() if p.is_file()),
            "note": manifest.get("note", ""),
        })
    return out


def vault_status(settings: PlatformSettings, db: Database, box: SecretBox) -> dict:
    """给接口/doctor 的保全事实（绝不含密钥内容）。"""
    backups = list_backups(settings)
    unreadable = audit_readability(db, box)
    try:
        key_file = str(settings.secret_key_path.relative_to(settings.var_dir.parent))
    except ValueError:
        key_file = str(settings.secret_key_path)
    return {
        "encrypted": True,
        "scheme": "Fernet(AES-128-CBC+HMAC)",
        "scope": "per-user",
        "key_file": key_file,
        "key_fingerprint": fingerprint(settings.secret_key_path),
        "backups": backups,
        "backup_count": len(backups),
        "unreadable": unreadable,
        "unreadable_users": [row["owner"] for row in unreadable if row["owner"]],
        #: 每个作用域保留的历史版本上限（页面写"最近 N 条"时可以直接引用，不用在前端写死数字）
        "history_keep": repo.CONFIG_HISTORY_KEEP,
        "history_count": int((db.one("SELECT COUNT(*) AS n FROM model_config_history") or {"n": 0})["n"]),
    }
