"""051 L2.1/T016: 会话内联交付的真实产物物化与持久注册（平台接线层）。

会话层 ``agent/session/fulfillment.py`` 只消费可信 ``ArtifactRecord``；本模块提供
平台侧实现，把答案正文物化出的清单/报告内容：

1. 经对象存储 ``storage.put`` **原子写**入 scoped 键
   ``tasks/{tenant}/{user}/{investigation_id}/deliveries/{delivery_id}_{sha12}{ext}``
   （chat 路径没有 task_id，用 investigation_id 作 scoped 键；该前缀同时满足
   ``storage.key_scoped`` 与 ``delivery._key_in_owner_scope`` 的属主收窄）；
2. 经 ``repo.upsert_storage_object`` **持久注册**（tenant+user+task_id=investigation_id），
   使后续下载授权可以 re-resolve；``artifact_id`` 即 storage_objects 行 id；
3. 生成授权 ``download_ref``（只读 GET 端点，见 investigations_api 的
   ``/api/investigation-sessions/{id}/deliveries/{delivery_id}/artifacts/{artifact_id}/content``）。

``StorageObjectResolver`` 按 ``id + tenant_id + user_id`` 三重收窄 re-resolve，
跨用户/不存在同形返回 None（调用方映射 404）。本模块不返回本地路径给模型/前端，
不接触凭证；S3 后端下本地文件校验不可用时由上层诚实 declare_missing。
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath

from ..agent.session.delivery import ArtifactRecord
from . import repo
from .db import Database

_EXTENSIONS = {
    "text/markdown": ".md",
    "application/json": ".json",
    "text/plain": ".txt",
}


def _delivery_id_from_key(object_key: str) -> str:
    """从 scoped 键文件名 ``{delivery_id}_{sha12}{ext}`` 还原 delivery_id。"""
    name = PurePosixPath(object_key).name
    stem = name.rsplit(".", 1)[0]
    return stem.rsplit("_", 1)[0]


def _download_ref(investigation_id: str, delivery_id: str, artifact_id: str) -> str:
    return (
        f"/api/investigation-sessions/{investigation_id}"
        f"/deliveries/{delivery_id}/artifacts/{artifact_id}/content"
    )


def _aware(value: str | datetime) -> datetime:
    if isinstance(value, datetime):
        parsed = value
    else:
        parsed = datetime.fromisoformat(str(value))
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


class SessionDeliveryMaterializer:
    """把一段内联交付内容写成真实 scoped 产物并持久注册。"""

    def __init__(
        self,
        db: Database,
        storage,
        *,
        root: str | Path,
        tenant_id: str,
        user_id: str,
    ) -> None:
        if not tenant_id or not user_id:
            raise ValueError("tenant_id and user_id are required")
        self.db = db
        self.storage = storage
        self.root = Path(root)
        self.tenant_id = tenant_id
        self.user_id = user_id

    def materialize(
        self,
        *,
        investigation_id: str,
        run_id: str = "",
        delivery_id: str,
        kind: str,
        content_type: str,
        data: bytes,
    ) -> ArtifactRecord:
        if not investigation_id or not delivery_id or not kind:
            raise ValueError("investigation_id, delivery_id and kind are required")
        if not isinstance(data, (bytes, bytearray)) or not data:
            raise ValueError("delivery content must be non-empty bytes")
        extension = _EXTENSIONS.get(content_type.split(";", 1)[0].strip().lower())
        if extension is None:
            raise ValueError(f"unsupported inline delivery content_type: {content_type}")
        digest = hashlib.sha256(bytes(data)).hexdigest()
        # 内容哈希入键：每次物化都是不可变新对象，旧 revision 的引用保持可审计。
        object_key = (
            f"tasks/{self.tenant_id}/{self.user_id}/{investigation_id}"
            f"/deliveries/{delivery_id}_{digest[:12]}{extension}"
        )
        info = self.storage.put(
            object_key, bytes(data),
            content_type=content_type,
            scope=(self.tenant_id, self.user_id),
        )
        row = repo.upsert_storage_object(
            self.db,
            tenant_id=self.tenant_id,
            user_id=self.user_id,
            kind=kind,
            object_key=object_key,
            size_bytes=int(info.get("size_bytes") or 0),
            sha256=str(info.get("sha256") or ""),
            content_type=content_type,
            task_id=investigation_id,
        )
        artifact_id = str(row["id"])
        moment = datetime.now(UTC)
        return ArtifactRecord(
            artifact_id=artifact_id,
            tenant_id=self.tenant_id,
            user_id=self.user_id,
            kind=kind,
            object_key=object_key,
            sha256=str(info.get("sha256") or digest),
            content_type=content_type,
            size_bytes=int(info.get("size_bytes") or len(data)),
            download_ref=_download_ref(investigation_id, delivery_id, artifact_id),
            created_at=moment,
            updated_at=moment,
        )


class StorageObjectResolver:
    """持久 ArtifactResolver：按 storage_objects 行 id + tenant + user re-resolve。

    下载授权与跨进程重新校验都经它取回可信元数据；跨用户/不存在/已软删同形 None。
    """

    def __init__(self, db: Database) -> None:
        self.db = db

    def resolve_artifact(
        self,
        *,
        tenant_id: str,
        user_id: str,
        artifact_id: str,
    ) -> ArtifactRecord | None:
        if not tenant_id or not user_id or not artifact_id:
            return None
        row = self.db.one(
            "SELECT * FROM storage_objects WHERE id = ? AND tenant_id = ? AND user_id = ?"
            " AND deleted_at IS NULL",
            (artifact_id, tenant_id, user_id),
        )
        if row is None:
            return None
        row = dict(row)
        object_key = str(row.get("object_key") or "")
        investigation_id = str(row.get("task_id") or "")
        delivery_id = _delivery_id_from_key(object_key)
        if not object_key or not investigation_id or not delivery_id:
            return None
        created = _aware(str(row.get("created_at") or ""))
        return ArtifactRecord(
            artifact_id=str(row["id"]),
            tenant_id=str(row["tenant_id"]),
            user_id=str(row["user_id"]),
            kind=str(row.get("kind") or ""),
            object_key=object_key,
            sha256=str(row.get("sha256") or ""),
            content_type=str(row.get("content_type") or ""),
            size_bytes=int(row.get("size_bytes") or 0),
            download_ref=_download_ref(investigation_id, delivery_id, str(row["id"])),
            created_at=created,
            updated_at=created,
        )


__all__ = ["SessionDeliveryMaterializer", "StorageObjectResolver"]
