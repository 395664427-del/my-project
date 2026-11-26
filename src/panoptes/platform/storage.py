"""对象存储抽象（003 收口）：LocalStorage（开发/测试）与 S3Storage（MinIO/S3/OSS）。

**为什么媒体不走预签名 URL**：预签名 URL 一旦发出就无法在"任务被删/用户被停用"时立即失效，
也无法保证"这个链接只属于这个租户/这个用途"。契约要求短时、绑定租户/用户/任务/用途的授权，
所以统一走平台代理 + 媒体 token（见 `security.issue_media_token`）。

**对象键即租户边界**：`videos/{tenant}/{user}/…` 或 `tasks/{tenant}/{user}/…`。
所有读写都带 `scope=(tenant,user)`，不匹配一律拒绝（与不存在同形，不泄露键是否存在）。
"""

from __future__ import annotations

import hashlib
import io
import os
import re
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Iterator, Protocol

_CHUNK = 64 * 1024
_SAFE_NAME = re.compile(r"[^A-Za-z0-9._\-\u4e00-\u9fff]+")


class StorageError(Exception):
    """对象存储错误；`code` 可直接映射到 API 错误码。"""

    def __init__(self, code: str, *, detail: str = ""):
        super().__init__(code)
        self.code = code
        self.detail = detail


def safe_name(name: str) -> str:
    """对象键里的文件名单段化：去目录、拒绝空名/`..`、替换不安全字符。"""
    base = Path(str(name or "")).name
    if not base or base in (".", ".."):
        raise StorageError("invalid_name")
    base = _SAFE_NAME.sub("_", base)[:180]
    if base.startswith("."):
        base = "_" + base[1:]
    return base


def video_key(tenant_id: str, user_id: str, video_id: str, name: str) -> str:
    return f"videos/{tenant_id}/{user_id}/{video_id}/{safe_name(name)}"


def image_key(tenant_id: str, user_id: str, media_id: str, name: str) -> str:
    """栅格/卫星影像的对象键；与视频分开，避免媒体列表把图像当视频播放。"""
    return f"images/{tenant_id}/{user_id}/{media_id}/{safe_name(name)}"


def task_prefix(tenant_id: str, user_id: str, task_id: str) -> str:
    return f"tasks/{tenant_id}/{user_id}/{task_id}"


def task_key(tenant_id: str, user_id: str, task_id: str, name: str) -> str:
    return f"{task_prefix(tenant_id, user_id, task_id)}/{safe_name(name)}"


def key_scoped(key: str, tenant_id: str, user_id: str) -> bool:
    """对象键是否属于该租户+用户（只认三种前缀，不做模糊匹配）。"""
    if not key or key.startswith("/") or ".." in Path(key).parts:
        return False
    return key.startswith(f"videos/{tenant_id}/{user_id}/") or \
        key.startswith(f"images/{tenant_id}/{user_id}/") or \
        key.startswith(f"tasks/{tenant_id}/{user_id}/")


def _check_scope(key: str, scope: tuple[str, str] | None) -> None:
    if scope is None:
        return
    tenant_id, user_id = scope
    if not key_scoped(key, tenant_id, user_id):
        # 与"不存在"不可区分：不告诉调用方键属于谁、是否存在。
        raise StorageError("not_found")


class StorageBackend(Protocol):
    def ensure_bucket(self) -> None: ...
    def put(self, key: str, data: bytes | Path | io.BufferedIOBase, *,
            content_type: str = "", scope: tuple[str, str] | None = None) -> dict: ...
    def head(self, key: str, *, scope: tuple[str, str] | None = None) -> dict | None: ...
    def open_range(self, key: str, start: int | None = None, end: int | None = None, *,
                   scope: tuple[str, str] | None = None) -> Iterator[bytes]: ...
    def delete(self, key: str, *, scope: tuple[str, str] | None = None) -> bool: ...
    def list_prefix(self, prefix: str, *, scope: tuple[str, str] | None = None) -> list[dict]: ...


@dataclass
class LocalStorage:
    """本地文件系统对象存储（`var/objects/`）。仅开发/测试使用。

    原子写：先写同目录临时文件再 `os.replace`，避免"读到半个对象"。
    """

    root: Path

    def __post_init__(self) -> None:
        self.root = Path(self.root)
        self._lock = threading.Lock()
        self.ensure_bucket()

    def ensure_bucket(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        if not key or key.startswith("/") or ".." in Path(key).parts:
            raise StorageError("invalid_key")
        path = (self.root / key).resolve()
        if not str(path).startswith(str(self.root.resolve()) + os.sep):
            raise StorageError("invalid_key")
        return path

    def put(self, key: str, data: bytes | Path | io.BufferedIOBase, *,
            content_type: str = "", scope: tuple[str, str] | None = None) -> dict:
        _check_scope(key, scope)
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256()
        size = 0
        tmp = path.with_name(path.name + f".tmp{os.getpid()}")
        try:
            with open(tmp, "wb") as out:
                if isinstance(data, (bytes, bytearray)):
                    out.write(data)
                    digest.update(data)
                    size = len(data)
                elif isinstance(data, Path):
                    with open(data, "rb") as src:
                        while chunk := src.read(_CHUNK):
                            out.write(chunk)
                            digest.update(chunk)
                            size += len(chunk)
                else:
                    while chunk := data.read(_CHUNK):
                        out.write(chunk)
                        digest.update(chunk)
                        size += len(chunk)
            os.replace(tmp, path)
        finally:
            if tmp.exists():
                tmp.unlink(missing_ok=True)
        return {"key": key, "size_bytes": size, "sha256": digest.hexdigest(),
                "content_type": content_type}

    def head(self, key: str, *, scope: tuple[str, str] | None = None) -> dict | None:
        _check_scope(key, scope)
        path = self._path(key)
        if not path.is_file():
            return None
        return {"key": key, "size_bytes": path.stat().st_size,
                "content_type": "", "sha256": ""}

    def open_range(self, key: str, start: int | None = None, end: int | None = None, *,
                   scope: tuple[str, str] | None = None) -> Iterator[bytes]:
        _check_scope(key, scope)
        path = self._path(key)
        if not path.is_file():
            raise StorageError("not_found")
        size = path.stat().st_size
        first = 0 if start is None else max(0, int(start))
        last = size - 1 if end is None else min(int(end), size - 1)
        if first > last or first >= size:
            raise StorageError("range_not_satisfiable")

        def iterator():
            with open(path, "rb") as f:
                f.seek(first)
                remaining = last - first + 1
                while remaining > 0:
                    chunk = f.read(min(_CHUNK, remaining))
                    if not chunk:
                        break
                    remaining -= len(chunk)
                    yield chunk

        return iterator()

    def delete(self, key: str, *, scope: tuple[str, str] | None = None) -> bool:
        _check_scope(key, scope)
        path = self._path(key)
        try:
            path.unlink()
            return True
        except FileNotFoundError:
            return False

    def list_prefix(self, prefix: str, *, scope: tuple[str, str] | None = None) -> list[dict]:
        if scope is not None:
            tenant_id, user_id = scope
            if not (prefix.startswith(f"videos/{tenant_id}/{user_id}/")
                    or prefix.startswith(f"tasks/{tenant_id}/{user_id}/")):
                raise StorageError("not_found")
        base = self._path(prefix.rstrip("/"))
        if not base.exists():
            return []
        out = []
        if base.is_file():
            return [{"key": prefix, "size_bytes": base.stat().st_size}]
        for path in sorted(base.rglob("*")):
            if path.is_file() and not path.name.startswith(".") and ".tmp" not in path.name:
                rel = path.relative_to(self.root).as_posix()
                out.append({"key": rel, "size_bytes": path.stat().st_size})
        return out


@dataclass
class S3Storage:
    """S3 兼容对象存储（MinIO/S3/OSS）。

    boto3 延迟导入：没有安装 `panoptes[storage]` 时，LocalStorage 模式仍可运行。
    """

    endpoint: str
    bucket: str
    access_key: str
    secret_key: str
    region: str = "us-east-1"
    secure: bool = False
    path_style: bool = True

    def __post_init__(self) -> None:
        self._lock = threading.Lock()
        self._client = None

    @property
    def client(self):
        if self._client is None:
            try:
                import boto3
                from botocore.config import Config
            except ImportError as exc:  # pragma: no cover
                raise StorageError("storage_unavailable", detail="boto3 not installed") from exc
            scheme = "https" if self.secure else "http"
            endpoint = self.endpoint or None
            if endpoint and not endpoint.startswith(("http://", "https://")):
                endpoint = f"{scheme}://{endpoint}"
            self._client = boto3.client(
                "s3", endpoint_url=endpoint,
                aws_access_key_id=self.access_key or None,
                aws_secret_access_key=self.secret_key or None,
                region_name=self.region or "us-east-1",
                config=Config(s3={"addressing_style": "path" if self.path_style else "auto"},
                              retries={"max_attempts": 3}),
            )
        return self._client

    def ensure_bucket(self) -> None:
        try:
            self.client.head_bucket(Bucket=self.bucket)
        except Exception:
            try:
                self.client.create_bucket(Bucket=self.bucket)
            except Exception as exc:  # pragma: no cover - 依赖真实服务
                raise StorageError("storage_unavailable", detail=type(exc).__name__) from exc

    def put(self, key: str, data: bytes | Path | io.BufferedIOBase, *,
            content_type: str = "", scope: tuple[str, str] | None = None) -> dict:
        _check_scope(key, scope)
        digest = hashlib.sha256()
        if isinstance(data, (bytes, bytearray)):
            body = bytes(data)
            digest.update(body)
            size = len(body)
            self.client.put_object(Bucket=self.bucket, Key=key, Body=body,
                                   ContentType=content_type or "application/octet-stream")
        elif isinstance(data, Path):
            size = data.stat().st_size
            with open(data, "rb") as f:
                for chunk in iter(lambda: f.read(_CHUNK), b""):
                    digest.update(chunk)
            self.client.upload_file(str(data), self.bucket, key,
                                    ExtraArgs={"ContentType": content_type} if content_type else None)
        else:
            buf = io.BytesIO()
            while chunk := data.read(_CHUNK):
                buf.write(chunk)
                digest.update(chunk)
            body = buf.getvalue()
            size = len(body)
            self.client.put_object(Bucket=self.bucket, Key=key, Body=body,
                                   ContentType=content_type or "application/octet-stream")
        return {"key": key, "size_bytes": size, "sha256": digest.hexdigest(),
                "content_type": content_type}

    def head(self, key: str, *, scope: tuple[str, str] | None = None) -> dict | None:
        _check_scope(key, scope)
        try:
            meta = self.client.head_object(Bucket=self.bucket, Key=key)
        except Exception:
            return None
        return {"key": key, "size_bytes": int(meta.get("ContentLength") or 0),
                "content_type": meta.get("ContentType") or "", "sha256": ""}

    def open_range(self, key: str, start: int | None = None, end: int | None = None, *,
                   scope: tuple[str, str] | None = None) -> Iterator[bytes]:
        _check_scope(key, scope)
        kwargs = {"Bucket": self.bucket, "Key": key}
        if start is not None or end is not None:
            first = 0 if start is None else int(start)
            kwargs["Range"] = f"bytes={first}-{'' if end is None else int(end)}"
        try:
            obj = self.client.get_object(**kwargs)
        except Exception as exc:
            raise StorageError("not_found", detail=type(exc).__name__) from exc
        body = obj["Body"]

        def iterator() -> Iterable[bytes]:
            try:
                while chunk := body.read(_CHUNK):
                    yield chunk
            finally:
                body.close()

        return iterator()

    def delete(self, key: str, *, scope: tuple[str, str] | None = None) -> bool:
        _check_scope(key, scope)
        self.client.delete_object(Bucket=self.bucket, Key=key)
        return True

    def list_prefix(self, prefix: str, *, scope: tuple[str, str] | None = None) -> list[dict]:
        if scope is not None:
            tenant_id, user_id = scope
            if not (prefix.startswith(f"videos/{tenant_id}/{user_id}/")
                    or prefix.startswith(f"tasks/{tenant_id}/{user_id}/")):
                raise StorageError("not_found")
        out = []
        paginator = self.client.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=self.bucket, Prefix=prefix):
            for obj in page.get("Contents") or []:
                out.append({"key": obj["Key"], "size_bytes": int(obj.get("Size") or 0)})
        return out


def make_storage(settings) -> StorageBackend:
    """按配置选后端。S3 缺少凭证时**明确失败**，不静默回落本地（否则部署会"看起来成功"）。"""
    if settings.storage_backend == "s3":
        if not settings.s3_access_key or not settings.s3_secret_key:
            raise StorageError("storage_unavailable", detail="S3 credentials missing")
        backend = S3Storage(
            endpoint=settings.s3_endpoint, bucket=settings.s3_bucket,
            access_key=settings.s3_access_key, secret_key=settings.s3_secret_key,
            region=settings.s3_region, secure=settings.s3_secure,
            path_style=settings.s3_path_style,
        )
        backend.ensure_bucket()
        return backend
    if settings.storage_backend not in ("local", ""):
        raise StorageError("storage_unavailable", detail=f"unknown backend {settings.storage_backend!r}")
    return LocalStorage(settings.objects_dir)
