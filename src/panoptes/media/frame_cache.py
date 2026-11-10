"""帧缓存 v0（P1-A）：同一视频的重复抽帧不再重复跑 ffmpeg。

**为什么要它**：当前 `scan`/`dense_frames`/检索抽帧每次都是完整 ffmpeg 子进程；
同一段视频在追问、复核、多轮勘查里会被反复解码。Claude Code 的 Read/Grep 廉价，
靠的正是文件系统缓存；视频侧对应物就是**内容指纹 + 参数指纹**的帧缓存。

**边界（v0）**：

- 只缓存**成功且非空**的抽帧结果；失败/空结果不缓存（避免把一次超时固化）；
- key 含文件指纹（size + mtime_ns + 路径）与全部影响像素的参数；
- 文件内容变化（重编码/替换）会让旧缓存自然失效；
- 存储为 JSON（base64 JPEG 原样），可整体清理；默认写在 `var/cache/frames/`；
- 不缓存模型判读结果（语义调用仍按 CostEntry 记账，不因缓存变成 0）。
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path
from typing import Any, Callable

CACHE_VERSION = "frame-cache@1"


def enabled() -> bool:
    return os.environ.get("PANOPTES_FRAME_CACHE", "1").strip() not in ("0", "false", "False")


def cache_root() -> Path:
    override = os.environ.get("PANOPTES_FRAME_CACHE_DIR", "").strip()
    if override:
        return Path(override)
    var_dir = os.environ.get("PANOPTES_VAR_DIR", "var")
    return Path(var_dir) / "cache" / "frames"


def file_fingerprint(path: str | Path) -> dict[str, Any]:
    """内容指纹：路径 + 大小 + mtime_ns。替换/重编码会改变它。"""
    p = Path(path)
    try:
        st = p.stat()
        return {"path": str(p.resolve()), "size": int(st.st_size),
                "mtime_ns": int(st.st_mtime_ns)}
    except OSError:
        return {"path": str(p), "size": -1, "mtime_ns": -1}


def make_key(video: str | Path, *, kind: str, params: dict[str, Any]) -> str:
    payload = {
        "v": CACHE_VERSION,
        "kind": kind,
        "file": file_fingerprint(video),
        "params": {k: params[k] for k in sorted(params)},
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def _path_for(key: str) -> Path:
    return cache_root() / key[:2] / f"{key}.json"


def load(key: str) -> dict[str, Any] | None:
    if not enabled():
        return None
    path = _path_for(key)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if str(data.get("v") or "") != CACHE_VERSION:
        return None
    payload = data.get("payload")
    return payload if isinstance(payload, dict) else None


def store(key: str, payload: dict[str, Any]) -> None:
    if not enabled():
        return
    path = _path_for(key)
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"v": CACHE_VERSION, "key": key, "payload": payload}
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, ensure_ascii=False)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def cached(key: str, producer: Callable[[], dict[str, Any] | None]) -> tuple[dict[str, Any] | None, bool]:
    """先查缓存，未命中再调用 producer；返回 `(payload, hit)`。"""
    if enabled():
        hit = load(key)
        if hit is not None:
            return hit, True
    payload = producer()
    if payload is not None and enabled():
        store(key, payload)
    return payload, False


def clear() -> int:
    """清空缓存，返回删除的文件数（测试/运维用）。"""
    root = cache_root()
    if not root.is_dir():
        return 0
    count = 0
    for path in root.glob("**/*.json"):
        try:
            path.unlink()
            count += 1
        except OSError:
            continue
    return count


def stats() -> dict[str, Any]:
    root = cache_root()
    files = list(root.glob("**/*.json")) if root.is_dir() else []
    total = 0
    for path in files:
        try:
            total += path.stat().st_size
        except OSError:
            continue
    return {"entries": len(files), "bytes": total, "root": str(root)}


__all__ = [
    "CACHE_VERSION",
    "cache_root",
    "cached",
    "clear",
    "enabled",
    "file_fingerprint",
    "load",
    "make_key",
    "stats",
    "store",
]
