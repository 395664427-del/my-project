"""电影帧库：按需抽帧（040 T008 的实现口径调整）。

与 spec 字面的差异（必须写清楚，不许默默改）
--------------------------------------------
T008 写的是"2 fps 抽样，按块落盘"。在一部 92 分钟的片上，2 fps = **11,130 张**
（约 550 MB），而 040 所有下游消费点只用到两类帧：

- **每镜头 1 张关键帧**（场景合并做外观比对、产物里做证据缩略）；
- **窗口内 N 张**（场景卡的 3–6 帧、角色的 1–3 帧）。

所以这里实现"按需抽帧"而不是"全片均匀抽样"：覆盖口径按**镜头数**统计
（每个镜头必有一张关键帧），不按帧数统计。这个偏离已记入
`specs/040-film-narrative-index/validation.md` §5，不得在别处说成"已按 2fps 落盘"。

落盘位置：`var/film/<video_id>/frames/`（`var/*` 已 gitignore，媒体与帧都不入仓）。
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from .probe import Shot

#: 帧根目录（相对仓库根）。测试可注入临时目录。
FRAME_ROOT = Path("var/film")
#: 关键帧宽度：够做外观直方图与产物缩略，不追求原分辨率。
KEYFRAME_WIDTH = 320
#: 证据帧宽度：卡片要看清"在做什么"，比关键帧大一档。
EVIDENCE_WIDTH = 640


class FrameError(RuntimeError):
    """抽帧失败必须显式失败——静默跳过会产生"这个镜头没有关键帧"的假象。"""


def frames_dir(video_id: str, *, root: Path | str | None = None) -> Path:
    base = Path(root) if root is not None else FRAME_ROOT
    return base / str(video_id) / "frames"


def _run(cmd: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, check=False, timeout=120)


def _fast_cmd(video_path, t: float, dest: Path, width: int) -> list[str]:
    return [
        "ffmpeg", "-hide_banner", "-nostats", "-v", "error",
        "-ss", f"{max(0.0, float(t)):.3f}", "-i", str(video_path),
        "-frames:v", "1", "-vf", f"scale={int(width)}:-2", "-q:v", "3",
        "-y", str(dest),
    ]


def _accurate_cmd(video_path, t: float, dest: Path, width: int) -> list[str]:
    """`-ss` 放在 `-i` 之后：慢（从片头解码），但对损坏的 GOP 更可能出帧。"""
    return [
        "ffmpeg", "-hide_banner", "-nostats", "-v", "error",
        "-i", str(video_path), "-ss", f"{max(0.0, float(t)):.3f}",
        "-frames:v", "1", "-vf", f"scale={int(width)}:-2", "-q:v", "3",
        "-y", str(dest),
    ]


def extract_frame(
    video_path: str | Path,
    t: float,
    dest: Path,
    *,
    width: int = KEYFRAME_WIDTH,
    fallbacks: list[dict] | None = None,
) -> Path:
    """在 `t` 秒抽一张帧。失败抛错，不返回 None。

    **损坏源回退**（2026-11-10 实测）：`刘三姐 1960` 在约 1280s 处有 H.264 数据损坏，
    快速定位（`-ss` 在前）在该点直接失败（ffmpeg 退出码 69）。回退顺序：

    1. 邻近时刻重试（±1s / ±2s，便宜）；
    2. 精确寻址（`-ss` 在 `-i` 之后，慢但能绕过坏 GOP）。

    每次回退都写进 `fallbacks`（谁、从哪一刻取到、用的哪种策略），**不静默**；
    全部失败才抛 `FrameError`。回退帧可能不是镜头中点那一帧，报告里必须能看到。
    """
    dest.parent.mkdir(parents=True, exist_ok=True)
    proc = _run(_fast_cmd(video_path, t, dest, width))
    if proc.returncode == 0 and dest.exists() and dest.stat().st_size > 0:
        return dest
    first_error = (proc.stderr or "").strip()[-200:]

    for offset in (1.0, -1.0, 2.0, -2.0):
        near = max(0.0, float(t) + offset)
        proc = _run(_fast_cmd(video_path, near, dest, width))
        if proc.returncode == 0 and dest.exists() and dest.stat().st_size > 0:
            if fallbacks is not None:
                fallbacks.append({"t": round(float(t), 3), "used_t": round(near, 3),
                                  "strategy": "offset_retry"})
            return dest

    proc = _run(_accurate_cmd(video_path, t, dest, width))
    if proc.returncode == 0 and dest.exists() and dest.stat().st_size > 0:
        if fallbacks is not None:
            fallbacks.append({"t": round(float(t), 3), "used_t": round(float(t), 3),
                              "strategy": "accurate_seek"})
        return dest

    raise FrameError(
        f"抽帧失败 t={t:.3f}s（邻近重试与精确寻址都失败）："
        f"{first_error or '产物为空'}")


def extract_keyframes(
    video_path: str | Path,
    shots: list[Shot],
    video_id: str,
    *,
    root: Path | str | None = None,
    width: int = KEYFRAME_WIDTH,
    fallbacks: list[dict] | None = None,
) -> dict[int, Path]:
    """每个镜头取中点一张关键帧，返回 `{shot_index: path}`。

    中点而非首帧：首帧常是转场残留（渐变的后半段），中点更能代表镜头内容。
    """
    out_dir = frames_dir(video_id, root=root)
    result: dict[int, Path] = {}
    for shot in shots:
        mid = shot.t_start + (shot.t_end - shot.t_start) / 2.0
        dest = out_dir / f"kf_{shot.index:05d}.jpg"
        if dest.exists() and dest.stat().st_size > 0:
            result[shot.index] = dest
            continue
        result[shot.index] = extract_frame(video_path, mid, dest, width=width,
                                           fallbacks=fallbacks)
    return result


def extract_window(
    video_path: str | Path,
    t_start: float,
    t_end: float,
    out_dir: Path,
    *,
    fps: float = 4.0,
    max_frames: int = 6,
    prefix: str = "ev",
    width: int = EVIDENCE_WIDTH,
) -> list[tuple[float, Path]]:
    """在 `[t_start, t_end]` 内均匀取 ≤`max_frames` 张证据帧。"""
    span = max(0.0, float(t_end) - float(t_start))
    if span <= 0:
        raise FrameError(f"窗口非法：{t_start}..{t_end}")
    count = max(1, min(int(max_frames), int(round(span * fps)) or 1))
    out_dir.mkdir(parents=True, exist_ok=True)
    frames: list[tuple[float, Path]] = []
    for i in range(count):
        t = float(t_start) + span * (i + 0.5) / count
        dest = out_dir / f"{prefix}_{i:03d}.jpg"
        frames.append((t, extract_frame(video_path, t, dest, width=width)))
    return frames


def scene_frame_paths(
    video_path: str | Path,
    video_id: str,
    *,
    scene_id: str,
    t_start: float,
    t_end: float,
    shot_indexes: list[int],
    keyframes: dict[int, Path],
    root: Path | str | None = None,
    count: int = 4,
    width: int = EVIDENCE_WIDTH,
) -> list[Path]:
    """一个场景的证据帧（FR-019 要求 3–6 帧）。

    **为什么要专门一个函数**：上一版按"场景内镜头之间均匀取 N 帧"，
    而多数场景只有 1 个镜头 → 退化成 1 帧，卡片只能反映一个瞬间
    （2026-11-10 实测 177 场景里大量单镜头场景）。这里改成：
    镜头够多（≥3）就用已有关键帧，不够就在**场景时间窗内**均匀抽帧。
    """
    target = max(3, min(6, int(count)))
    if len(shot_indexes) >= target:
        step = len(shot_indexes) / float(target)
        picked = [shot_indexes[min(len(shot_indexes) - 1, int(i * step))]
                  for i in range(target)]
        existing = [keyframes[i] for i in picked if i in keyframes]
        if len(existing) >= 3:
            return existing
    span = max(0.0, float(t_end) - float(t_start))
    if span <= 0:
        raise FrameError(f"场景 {scene_id} 时间窗非法：{t_start}..{t_end}")
    out_dir = frames_dir(video_id, root=root) / "scenes"
    paths: list[Path] = []
    for i in range(target):
        t = float(t_start) + span * (i + 0.5) / target
        dest = out_dir / f"{scene_id}_{i:02d}.jpg"
        paths.append(extract_frame(video_path, t, dest, width=width))
    return paths
