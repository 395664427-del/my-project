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


def backup(settings: PlatformSettings, db: Database, box: SecretBox, *, note: str = "") -> dict:
    """把 `platform.db` 与 `secret.key` 一起快照到 `var/backups/<UTC 时间戳>/`。

    **不自动删除旧备份**：删备份是不可逆动作，交给运维决定（本函数只报告已用磁盘）。
    """
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    dest = settings.var_dir / "backups" / stamp
    suffix = 0
    while dest.exists():
        suffix += 1
        dest = settings.var_dir / "backups" / f"{stamp}-{suffix}"
    dest.mkdir(parents=True, exist_ok=False)

    # 数据库：用 SQLite 的在线备份 API（WAL 下文件拷贝可能拿到不一致的快照）
    dst = sqlite3.connect(str(dest / "platform.db"))
    try:
        db.connect().backup(dst)
    finally:
        dst.close()

    # 先确保加密密钥存在：备份里少了它，将来"只还原数据库"会让所有已存密钥解不开
    key_ok = box.ensure_key() and settings.secret_key_path.exists()
    if key_ok:
        out = dest / "secret.key"
        fd = os.open(out, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as f, open(settings.secret_key_path, "rb") as src:
            shutil.copyfileobj(src, f)
        key_ok = True

    manifest = {
        "created_at": now_iso(),
        "note": note,
        "files": ["platform.db"] + (["secret.key"] if key_ok else []),
        "key_fingerprint": fingerprint(settings.secret_key_path),
        "sizes": {p.name: p.stat().st_size for p in dest.iterdir()},
        "reminder": "恢复时 platform.db 与 secret.key 必须成对还原；只还原库会让已存密钥全部无法解密。",
        # **明确写出这个快照不含什么**：否则运维会以为"备份过了就万事大吉"，
        # 而实际上传的视频与任务产物并不在里面（它们体积大，应交给对象存储/文件级备份）。
        "excludes": ["uploads/（上传的原始视频）", "tasks/（任务产物：观影包/报告/标注视频/证据帧）",
                     "engine-cache/（引擎结果缓存，可重建）"],
        "scope_note": "本快照保全的是**账号、配置与任务记录**；媒体与产物请单独做文件级/对象存储备份。"
                      "只还原本快照时，任务列表仍完整，但原视频与产物会显示为不可用（平台会如实提示，不会假装还在）。",
    }
    (dest / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2),
                                       encoding="utf-8")
    return {"name": dest.name, "path": str(dest.relative_to(settings.var_dir)),
            "created_at": manifest["created_at"], "files": manifest["files"],
            "key_fingerprint": manifest["key_fingerprint"],
            "size_bytes": sum(manifest["sizes"].values()), "key_included": key_ok,
            "note": note}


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
            "key_included": "secret.key" in files,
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
