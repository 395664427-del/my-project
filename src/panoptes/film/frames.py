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

import hashlib
import re
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from .probe import Shot

#: 帧根目录（相对仓库根）。测试可注入临时目录。
FRAME_ROOT = Path("var/film")
#: 关键帧宽度：够做外观直方图与产物缩略，不追求原分辨率。
KEYFRAME_WIDTH = 320
#: 证据帧宽度：卡片要看清"在做什么"，比关键帧大一档。
EVIDENCE_WIDTH = 640

#: 关键帧缓存格式版本。换命名规则必须换版本号——否则新旧文件会被混读。
KEYFRAME_CACHE_VERSION = "kf_v2_midms_sha8"

#: 读取缓存时允许的中点时间偏差（秒）。超过就重抽，绝不拿"另一刀"的帧。
KEYFRAME_TOLERANCE_S = 0.05

_CACHE_RE = re.compile(r"^kf_(\d{5})_(\d{9})_([0-9a-f]{8})\.jpg$")


@dataclass
class KeyframeResult:
    """一次抽帧的账本：哪些是缓存、哪些新抽、哪些是"别处借来的帧"。

    为什么要有 `stitched_from_other`
    --------------------------------
    中点偏差 ≤ `KEYFRAME_TOLERANCE_S` 时允许复用（同一镜头附近，画面几乎没有差别），
    但这**不是精确中点帧**，必须能在产物里看出来，不能与 `reused` 混为一谈。
    """

    frames: dict[int, Path] = field(default_factory=dict)
    reused: int = 0
    extracted: int = 0
    stitched_from_other: int = 0
    legacy_ignored: int = 0
    cache_version: str = KEYFRAME_CACHE_VERSION


def _sha8(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:8]


def _cache_name(index: int, t_ms: int, sha: str) -> str:
    return f"kf_{index:05d}_{t_ms:09d}_{sha}.jpg"


def _t_ms(seconds: float) -> int:
    return int(round(float(seconds) * 1000))


def _find_cached(out_dir: Path, index: int, mid_s: float) -> tuple[Path | None, bool, bool]:
    """在缓存目录里找这个镜头**内容对得上**的帧。

    返回 `(path, exact, stitched)`：`exact` = 中点毫秒完全一致；`stitched` = 偏差在
    容差内但非精确；都没找到返回 `(None, False, False)`。
    """
    target = _t_ms(mid_s)
    best: tuple[Path, int] | None = None
    for path in out_dir.glob(f"kf_{index:05d}_*.jpg"):
        match = _CACHE_RE.match(path.name)
        if not match or path.stat().st_size <= 0:
            continue
        shot_index, t_ms, sha = int(match.group(1)), int(match.group(2)), match.group(3)
        if shot_index != index or abs(t_ms - target) > KEYFRAME_TOLERANCE_S * 1000:
            continue
        if _sha8(path) != sha:  # 文件被改过/写坏 → 当缓存未命中
            continue
        if best is None or abs(t_ms - target) < abs(best[1] - target):
            best = (path, t_ms)
    if best is None:
        return None, False, False
    exact = best[1] == target
    return best[0], exact, (not exact)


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
) -> KeyframeResult:
    """每个镜头取中点一张关键帧。

    **缓存键绑定内容，不绑定序号**（2026-11-10 修）
    ------------------------------------------------
    旧实现用 `kf_<index:05d>.jpg`：同一 `video_id` 换了镜头数（刘三姐 2587 → 861）
    重建时，序号 0/1/2… 的旧帧会被**静默复用**——产物里的"证据帧"其实属于旧切分。
    现在文件名是 `kf_<index:05d>_<t_ms:09d>_<sha8>.jpg`：`t_ms` 是该镜头中点毫秒，
    `sha8` 是文件内容哈希；读取时校验"序号 + 中点（容差 50ms）+ 内容哈希"，
    任何一项不符就重抽。偏差在容差内但非精确的帧记为 `stitched_from_other`，
    不混进 `reused`。
    """
    out_dir = frames_dir(video_id, root=root)
    out_dir.mkdir(parents=True, exist_ok=True)
    result = KeyframeResult()
    for shot in shots:
        mid = shot.t_start + (shot.t_end - shot.t_start) / 2.0
        cached, exact, stitched = _find_cached(out_dir, shot.index, mid)
        if cached is not None:
            result.frames[shot.index] = cached
            if exact:
                result.reused += 1
            else:
                result.stitched_from_other += 1
            continue
        dest = out_dir / _cache_name(shot.index, _t_ms(mid), "00000000")
        # 先写到临时名，抽完再按内容哈希改成正式名（避免半截文件被当成缓存）
        temp = dest.with_name(dest.name.replace("00000000", "pending0"))
        if temp.exists():
            temp.unlink()
        path = extract_frame(video_path, mid, temp, width=width, fallbacks=fallbacks)
        final = out_dir / _cache_name(shot.index, _t_ms(mid), _sha8(path))
        path.replace(final)
        result.frames[shot.index] = final
        result.extracted += 1
    # 旧命名（kf_00000.jpg）既不匹配也不复用；数出来让重建者知道"有历史帧被忽略"
    for shot in shots:
        if (out_dir / f"kf_{shot.index:05d}.jpg").exists():
            result.legacy_ignored += 1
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
