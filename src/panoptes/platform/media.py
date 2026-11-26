"""受权媒体服务：单段 Range + 租户校验（003 FR-036…039）。

**为什么必须自己实现 Range**：逐帧步进与任意跳时刻是 005 观演台的硬前提，
而 `python3 -m http.server` 不支持 Range（`video.seekable = [0,0]` → 播放卡在 0s）。
契约要求 206 + `Content-Range`，界面上"跳时刻""逐帧"才真的能用。

访问控制在这里而不是在静态目录：媒体**没有公共路径**，一律 `/api/media/<task_id>`，
由接口层先验证"这个 task 属于我的租户"，再走本模块发字节。
"""

from __future__ import annotations

import mimetypes
import re
from pathlib import Path

from starlette.responses import Response, StreamingResponse

#: 单段 Range：`bytes=start-end` / `bytes=start-` / `bytes=-suffix`（多段不支持，按规范可忽略）
RANGE_RE = re.compile(r"bytes=(\d*)-(\d*)$")

_CHUNK = 64 * 1024


def guess_type(path: Path) -> str:
    ctype, _ = mimetypes.guess_type(str(path))
    return ctype or "application/octet-stream"


def range_response(path: Path, range_header: str = "", *, extra_headers: dict | None = None) -> Response:
    """发文件并支持单段 Range。返回 200（整文件）或 206（部分）/416（越界）。"""
    size = path.stat().st_size
    start, end = 0, size - 1
    status = 200
    match = RANGE_RE.match((range_header or "").strip()) if range_header else None
    if match:
        start_s, end_s = match.group(1), match.group(2)
        if start_s == "" and end_s:
            start = max(0, size - int(end_s))          # 后缀范围：最后 N 字节
        elif start_s:
            start = int(start_s)
            end = min(int(end_s), size - 1) if end_s else size - 1
        if start >= size or start > end:
            return Response(
                status_code=416,
                headers={"Content-Range": f"bytes */{size}", "Accept-Ranges": "bytes",
                         "Content-Length": "0"},
            )
        status = 206

    length = end - start + 1
    headers = {
        "Content-Type": guess_type(path),
        "Accept-Ranges": "bytes",
        "Content-Length": str(length),
        "Cache-Control": "private, max-age=0, no-store",
    }
    if status == 206:
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"
    headers.update(extra_headers or {})

    def iterator():
        with open(path, "rb") as f:
            f.seek(start)
            remaining = length
            while remaining > 0:
                chunk = f.read(min(_CHUNK, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
                yield chunk

    return StreamingResponse(iterator(), status_code=status, headers=headers)


def parse_range(range_header: str, size: int) -> tuple[int, int, int] | None:
    """解析单段 Range → `(start, end, status)`；越界返回 None（调用方回 416）。

    支持 `bytes=start-end` / `bytes=start-` / `bytes=-suffix`。多段按规范忽略（回整文件）。
    """
    match = RANGE_RE.match((range_header or "").strip()) if range_header else None
    if not match:
        return 0, size - 1, 200
    start_s, end_s = match.group(1), match.group(2)
    start, end = 0, size - 1
    if start_s == "" and end_s:
        start = max(0, size - int(end_s))
    elif start_s:
        start = int(start_s)
        end = min(int(end_s), size - 1) if end_s else size - 1
    if start >= size or start > end:
        return None
    return start, end, 206


def storage_range_response(backend, key: str, range_header: str = "", *, content_type: str = "",
                           scope: tuple[str, str] | None = None,
                           extra_headers: dict | None = None) -> Response:
    """对象存储的单段 Range（200 / 206 / 416）；与本地实现同一套语义。"""
    from .storage import StorageError

    meta = backend.head(key, scope=scope)
    if not meta:
        raise StorageError("not_found")
    size = int(meta.get("size_bytes") or 0)
    parsed = parse_range(range_header, size) if size > 0 else None
    if parsed is None:
        return Response(
            status_code=416,
            headers={"Content-Range": f"bytes */{size}", "Accept-Ranges": "bytes",
                     "Content-Length": "0"},
        )
    start, end, status = parsed
    length = end - start + 1
    ctype = content_type or meta.get("content_type") or "application/octet-stream"
    headers = {
        "Content-Type": ctype,
        "Accept-Ranges": "bytes",
        "Content-Length": str(length),
        "Cache-Control": "private, max-age=0, no-store",
    }
    if status == 206:
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"
    headers.update(extra_headers or {})
    return StreamingResponse(
        backend.open_range(key, start, end, scope=scope),
        status_code=status, headers=headers,
    )


# ---------------------------------------------------------------------------
# 056 M2：后台精确计数（上传受理后的异步作业体）
# ---------------------------------------------------------------------------
def recount_video(db, *, tenant_id: str, user_id: str, video_id: str,
                  path: str | Path) -> dict | None:
    """后台精确计数作业体：`ffprobe -count_frames` 全解码计数 → 更新 videos 行。

    口径（宪法时间基准）：`duration_s = n_frames / fps`（实测帧数换算，
    **不用容器时长**）；fps 取流声明 avg_frame_rate（时基 PTS 校准另走
    `probe.build_timebase` / timebase stage）。经 `repo.update_video_count`
    双方言 + tenant/user 双收窄写入；越权/不存在/已删返回 None（同形 404）。

    探测失败抛 `VideoProbeError`（`dependency_missing` 区分依赖缺失/文件不可读）——
    调用方如实记日志，**不得写假计数**；非正值守卫在 repo 层兜底。
    app.py 上传受理后经 `run_in_threadpool(recount_video, ...)` 或
    `spawn_video_recount(...)` 异步执行，不阻塞 201 响应。
    """
    from ..media.probe import probe as probe_video
    from . import repo

    prof = probe_video(path, count_frames=True)
    return repo.update_video_count(
        db, tenant_id, user_id, video_id,
        n_frames=prof.n_frames, duration_s=prof.duration_s, fps=prof.fps)


def spawn_video_recount(db, *, tenant_id: str, user_id: str, video_id: str,
                        path: str | Path):
    """fire-and-forget 后台计数线程（daemon）：失败只记日志，不影响上传受理。

    返回已启动的 `threading.Thread`（调用方可 join 做测试同步）。异步接口内
    更推荐 `run_in_threadpool(recount_video, ...)`——同一作业体、同一口径。
    """
    import logging
    import threading

    def _job() -> None:
        try:
            recount_video(db, tenant_id=tenant_id, user_id=user_id,
                          video_id=video_id, path=path)
        except Exception as exc:  # noqa: BLE001 - 后台计数失败不得逃逸成裸异常
            logging.getLogger(__name__).warning(
                "background video recount failed video=%s: %s: %s",
                video_id, type(exc).__name__, exc)

    thread = threading.Thread(target=_job, name=f"recount-{video_id}", daemon=True)
    thread.start()
    return thread
