"""L4 测量③：像素边界扫描求间隙（FR-025③，零 token、纯本地）。

给出两目标之间的**物理间距**（像素）时间曲线。**不做事件定性**、不输出领域事件名
（宪法 Principle II 的通道纪律）；"贴上了没有"只是物理读数，领域含义由 verdict 收口。

**退化纪律（本模块最要紧的一条）**："扫不到内容"**不等于**间隙为 0。按契约这两者
都返回 `0.0`，但退化情形必须同时往 `notes` 写标记（`gap_scan:no_content` /
`gap_scan:low_contrast` / `gap_scan:band_empty`），下游据此把该帧判为"没有视野"
而不是"贴上"（宪法 V：检测不到 ≠ 没有；教训 11：画面重叠 ≠ 接触）。

实现（research.md 决策 5）：
1. 沿两目标中心连线方向取一维灰度剖面，扫描带**从 A 的外侧（含一小段框外背景）
   到 B 的外侧**——必须同时穿过"背景—目标—空隙—目标—背景"才能同时拿到
   两个目标的**最外侧内容边界**与一个可靠的背景参照。只扫两框之间的空隙会在
   空隙为背景色时一无所获；只扫两框内侧（贴靠时整带都是目标）会拿不到背景类，
   两种做法都会把"边界存在"误判成"边界不存在"。
2. 二值化：`thresh<=0` 用 Otsu 自适应阈值（夜间/低对比度下车道线对比度天然低，
   固定阈值会把一切判成"边界不存在"），否则用固定阈值。判决边界取两类均值的
   中点——直接用 Otsu 的返回值会落在某一类内部（如 40/210 两类返回 40），抗噪余量为零。
3. 取**最后两段内容**的边界作为 A、B 的对外边界：目标本体被反光/车窗切分成多段时，
   靠近间隙的那一段才是真正的对外边界；整段内容跨过扫描带中点相连则判为已贴上（间隙 0）。
4. 多行采样（目标较小边 ±10% 内的 5 条平行线）取**中位数**，抑制单行噪声与局部反光。

与 `gap_between_boxes` 的区别（research.md 决策 5 的被否决项）：框是模型给的粗框，
误差常达几十像素——恰好是"接触与否"的判定尺度；框间距只作为粗估/兜底，像素扫描
才是判"归零"的依据。
"""

from __future__ import annotations

import cv2
import numpy as np

#: 本模块的**口径标识**（033 T035 / FR-014/015）。agent 层的窗口测量适配
#: `agent/tools/measure.py` 直接引用这两个常量，不得另写字面量——否则改口径时
#: 两处会再次漂移。`METHOD_OWNER` 是"谁是主子"的显式声明：其余几何实现
#: （`perception/geometry.bbox_gap`、`p4_measure._box_gap`、`features`）只能作
#: cross_check 参考值，不得被当成接触判据。
#: # method-owner: gap_scan
METHOD = "gap_scan.v1"
METHOD_OWNER = "gap_scan"

# 采样线数量与垂直展布（相对目标较小边长）
_N_SAMPLE_ROWS = 5
_ROW_SPREAD = 0.10
# 沿扫描方向向框外取的背景边距（相对目标较小边长的比例），保证两类像素都存在
_BAND_MARGIN = 0.15
# 最低对比度（灰度级）与两类可分性倍数：低于此值无法可靠定界，按退化处理而不是硬判
_MIN_CONTRAST = 8.0
_MIN_SEPARATION_RATIO = 2.0

# notes 标记码：下游凭此区分"真的贴上"与"没看清"
NOTE_BAND_EMPTY = "gap_scan:band_empty"
NOTE_NO_CONTENT = "gap_scan:no_content"
NOTE_LOW_CONTRAST = "gap_scan:low_contrast"


def _unpack_box(box, name: str) -> tuple[float, float, float, float]:
    try:
        x, y, w, h = (float(v) for v in box)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} 必须是 (x,y,w,h)，得到 {box!r}") from exc
    if w <= 0 or h <= 0:
        raise ValueError(f"{name} 的宽高必须为正，得到 w={w}, h={h}")
    return x, y, w, h


def _to_gray(image) -> np.ndarray:
    """转灰度 uint8（0-255 量纲，与抽帧链路一致）。"""
    arr = np.asarray(image)
    if arr.ndim == 3:
        if arr.shape[2] == 3:
            arr = cv2.cvtColor(arr, cv2.COLOR_BGR2GRAY)
        elif arr.shape[2] == 1:
            arr = arr[:, :, 0]
        else:
            raise ValueError(f"只支持单通道或 BGR 三通道，得到通道数={arr.shape[2]}")
    if arr.ndim != 2:
        raise ValueError(f"期望二维灰度或三维图像，得到 shape={arr.shape}")
    if arr.dtype == np.uint8:
        return arr
    if np.issubdtype(arr.dtype, np.floating) and float(np.nanmax(arr)) <= 1.0 + 1e-6:
        return np.clip(arr * 255.0, 0, 255).astype(np.uint8)  # 0-1 量纲的浮点图
    return np.clip(arr, 0, 255).astype(np.uint8)


def _split(patch: np.ndarray, thresh: int) -> tuple[float, float, float]:
    """返回（判决边界, 两类均值差, 类内最大标准差）。

    判决边界取两类均值的**中点**：直接用 Otsu 的返回值会落在某一类**内部**
    （例如 40/210 两类返回 40），抗噪余量为零。两类均值差相当于"边界可定义的
    对比度"——不能用整体分位数代替：目标在带内占比很小时（例如相邻两车只隔
    1px），全局 p95 仍落在背景/目标同一侧，会算出 0 对比度。
    类内标准差用于拒绝"平滑渐变"这种没有真实边界的剖面（任何阈值都能把它切成两半）。
    """
    if thresh > 0:
        t = float(thresh)
    else:
        t, _ = cv2.threshold(patch, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    lo = patch[patch <= t]
    hi = patch[patch > t]
    if lo.size == 0 or hi.size == 0:
        return (float(t), 0.0, 0.0)
    return (
        (float(lo.mean()) + float(hi.mean())) / 2.0,
        float(hi.mean() - lo.mean()),
        max(float(lo.std()), float(hi.std())),
    )


def _content_runs(mask: np.ndarray) -> list[tuple[int, int]]:
    """内容段列表 `[(start, stop_exclusive), ...]`。

    用小循环而不是向量化差分：剖面只有几十到几百像素，可读性优先，
    且逐元素语义与"连续段"的物理含义一一对应，便于故障复现。
    """
    runs: list[tuple[int, int]] = []
    start: int | None = None
    for i, val in enumerate(mask):
        if val and start is None:
            start = i
        elif not val and start is not None:
            runs.append((start, i))
            start = None
    if start is not None:
        runs.append((start, mask.size))
    return runs


def _line_gap(
    profile: np.ndarray, *, polarity: str, threshold: float, mid: float
) -> float | None:
    """单条扫描线的间隙；退化返回 None（调用方据此区分"没看清"与"贴上"）。"""
    if profile.size < 3:
        return None
    content = profile <= threshold if polarity == "dark" else profile >= threshold
    runs = _content_runs(content)
    if not runs:
        return None
    if len(runs) == 1:
        # 只有一段内容：跨过扫描带中点 = 两目标内容在剖面上连成一片（已贴上）；
        # 否则说明只看到一个目标（另一个被带走/不在带内），该行无法定界
        start, stop = runs[0]
        if start < mid and stop > mid:
            return 0.0
        return None
    # A 侧必须出现在前半段、B 侧必须延伸到后半段，否则说明框的中心不在目标本体上
    if runs[-2][0] >= mid or runs[-1][1] <= mid:
        return None
    a_end = runs[-2][1] - 1  # A 面向 B 的最外侧内容边界
    b_start = runs[-1][0]  # B 面向 A 的最外侧内容边界
    return float(b_start - a_end - 1)


def gap_between_boxes(box_a, box_b) -> float:
    """两框之间的**最近边间隙**（像素）；重叠或嵌套返回 0.0。

    水平/垂直分量分别取负值截断后取欧氏距离：分离只在一个轴上时退化为该轴间距，
    两个轴都分离时即"最近两角点"的距离。注意本函数用的是**框**，框是模型给的粗框，
    只宜作粗估——判"归零"要用 `scan_gap` 的像素边界扫描。
    """
    ax, ay, aw, ah = _unpack_box(box_a, "box_a")
    bx, by, bw, bh = _unpack_box(box_b, "box_b")
    dx = max(0.0, ax - (bx + bw), bx - (ax + aw))
    dy = max(0.0, ay - (by + bh), by - (ay + ah))
    return float(np.hypot(dx, dy))


def gap_series_from_boxes(boxes_a, boxes_b) -> list[float]:
    """逐帧框间隙序列；两条序列长度必须一致（逐帧配对，错位即报错）。"""
    la, lb = list(boxes_a), list(boxes_b)
    if len(la) != len(lb):
        raise ValueError(f"两条框序列长度必须一致，得到 {len(la)} vs {len(lb)}")
    return [gap_between_boxes(a, b) for a, b in zip(la, lb, strict=True)]


def scan_gap(
    image,
    box_a,
    box_b,
    *,
    axis: str = "x",
    polarity: str = "dark",
    thresh: int = 0,
    notes: list[str] | None = None,
) -> float:
    """像素边界扫描求两目标间隙（像素）。

    Args:
        image: 单帧 `(H,W)` 灰度或 `(H,W,3)` BGR。
        box_a, box_b: 两个目标框 `(x,y,w,h)`；**顺序无关**——沿 `axis` 的中心坐标
            决定谁是 A 侧（坐标小者）。
        axis: `"x"` 水平扫描（目标左右分开），`"y"` 垂直扫描（上下分开）。
        polarity: `"dark"` 目标暗于背景（白天车身），`"light"` 反之（夜间车灯/亮车）。
        thresh: 固定二值阈值（0-255）；`<=0` 表示用 Otsu 自适应。
        notes: 可选列表，退化时被追加 `NOTE_*` 标记码（契约外的可选扩展，
            下游 p4_measure 凭它区分"间隙真的归零"与"这一帧没看清"）。

    Returns:
        间隙像素数；`box_a` 与 `box_b` 重叠/贴上、或扫描带为空时返回 `0.0`。
        **退化（无内容/低对比度/框中心不在目标上）同样返回 `0.0`**，此时
        `notes` 会带上标记码——调用方不得把标记过的 0.0 当作"接触"。
    """
    if axis not in ("x", "y"):
        raise ValueError(f"axis 只能是 'x' 或 'y'，得到 {axis!r}")
    if polarity not in ("dark", "light"):
        raise ValueError(f"polarity 只能是 'dark' 或 'light'，得到 {polarity!r}")

    gray = _to_gray(image)
    height, width = gray.shape
    a = _unpack_box(box_a, "box_a")
    b = _unpack_box(box_b, "box_b")

    main_a = a[0] + a[2] / 2.0 if axis == "x" else a[1] + a[3] / 2.0
    main_b = b[0] + b[2] / 2.0 if axis == "x" else b[1] + b[3] / 2.0
    size_a = a[2] if axis == "x" else a[3]
    size_b = b[2] if axis == "x" else b[3]
    if main_b < main_a:  # 语义由几何决定，与入参顺序解耦
        a, b, main_a, main_b, size_a, size_b = b, a, main_b, main_a, size_b, size_a

    # 扫描带向框外各留一段背景边距：贴靠场景下带内全是目标像素，
    # 没有背景类就无法定二值阈值，会把"已贴上"误判成退化
    margin = max(2, int(round(_BAND_MARGIN * min(size_a, size_b))))
    if axis == "x":
        band_lo = int(round(a[0])) - margin
        band_hi = int(round(b[0] + b[2])) + margin
        band_limit = width
    else:
        band_lo = int(round(a[1])) - margin
        band_hi = int(round(b[1] + b[3])) + margin
        band_limit = height
    band_lo, band_hi = max(0, band_lo), min(band_limit, band_hi)
    if band_hi - band_lo < 3:
        if notes is not None:
            notes.append(NOTE_BAND_EMPTY)
        return 0.0

    # 交叉轴采样线：优先落在两框的重叠区间中心，无重叠时取两中心的中点
    if axis == "x":
        lo_a, hi_a, lo_b, hi_b = a[1], a[1] + a[3], b[1], b[1] + b[3]
        cross_size = min(a[3], b[3])
        cross_limit = height
    else:
        lo_a, hi_a, lo_b, hi_b = a[0], a[0] + a[2], b[0], b[0] + b[2]
        cross_size = min(a[2], b[2])
        cross_limit = width
    ov_lo, ov_hi = max(lo_a, lo_b), min(hi_a, hi_b)
    cross_center = (
        (ov_lo + ov_hi) / 2.0
        if ov_hi > ov_lo
        else ((lo_a + hi_a) / 2.0 + (lo_b + hi_b) / 2.0) / 2.0
    )
    spread = max(1.0, _ROW_SPREAD * cross_size)
    lines = [
        min(max(int(round(cross_center + off)), 0), cross_limit - 1)
        for off in np.linspace(-spread, spread, _N_SAMPLE_ROWS)
    ]

    if axis == "x":
        patch = gray[np.asarray(lines), band_lo:band_hi]
        profiles = [patch[i] for i in range(patch.shape[0])]
    else:
        patch = gray[band_lo:band_hi, np.asarray(lines)].T
        profiles = [patch[i] for i in range(patch.shape[0])]

    # 阈值用整块扫描带（多行合并）估计：单行剖面可能恰好压在反光条上，
    # 用单行估阈值会把反光读成"边界不存在"
    boundary, separation, spread = _split(patch, thresh)
    if separation < _MIN_CONTRAST or separation < _MIN_SEPARATION_RATIO * spread:
        if notes is not None:
            notes.append(NOTE_LOW_CONTRAST)
        return 0.0

    mid = (band_hi - band_lo) / 2.0
    gaps = [
        g
        for g in (
            _line_gap(p, polarity=polarity, threshold=boundary, mid=mid) for p in profiles
        )
        if g is not None
    ]
    if not gaps:
        if notes is not None:
            notes.append(NOTE_NO_CONTENT)
        return 0.0
    return float(np.median(gaps))


def mask_gap(mask_a, mask_b) -> float | None:
    """两张二值掩码之间的最近边界距离（像素）。

    与 `scan_gap` 的区别：掩码已经把目标从背景里分出来，不再需要扫描带/阈值；
    返回 `None` 表示掩码为空（退化），**不是**间隙 0。
    """
    a = np.asarray(mask_a)
    b = np.asarray(mask_b)
    if a.ndim != 2 or b.ndim != 2 or a.shape != b.shape:
        return None
    a = a > 0
    b = b > 0
    if not a.any() or not b.any():
        return None
    if np.logical_and(a, b).any():
        return 0.0
    # 到 A 的距离场；B 上取最小值即两掩码最近边界。
    # distanceTransform 对相邻像素（边界紧贴、无重叠）返回 1，物理间隙是 0，
    # 因此减 1；这避免把“贴上”误判成 1px 的缝隙。
    dist = cv2.distanceTransform((~a).astype(np.uint8), cv2.DIST_L2, 3)
    return max(0.0, float(np.min(dist[b])) - 1.0)


def gap_series_from_masks(masks_a, masks_b, *, notes: list[str] | None = None) -> list[float]:
    """逐帧掩码间隙；退化帧返回 0 并在 notes 标注（沿用 scan_gap 的退化纪律）。"""
    la, lb = list(masks_a), list(masks_b)
    if len(la) != len(lb):
        raise ValueError(f"两条掩码序列长度必须一致，得到 {len(la)} vs {len(lb)}")
    out: list[float] = []
    for i, (a, b) in enumerate(zip(la, lb, strict=True)):
        gap = mask_gap(a, b)
        if gap is None:
            if notes is not None:
                notes.append(f"frame{i}:{NOTE_NO_CONTENT}")
            out.append(0.0)
        else:
            out.append(gap)
    return out


def gap_series_from_frames(
    frames,
    boxes_a,
    boxes_b,
    *,
    axis: str = "x",
    polarity: str = "dark",
    notes: list[str] | None = None,
) -> list[float]:
    """逐帧间隙序列（间隙-时间曲线的像素形式）。

    `boxes_a` / `boxes_b` 是逐帧框序列（长度须等于帧数）；`notes` 给定时，退化帧
    以 `frame{i}:{标记码}` 形式追加，便于报告"已知局限"章节逐帧引用。
    """
    arr = np.asarray(frames)
    if arr.ndim not in (3, 4):
        raise ValueError(f"期望 (N,H,W) 或 (N,H,W,3) 帧序列，得到 shape={arr.shape}")
    la, lb = list(boxes_a), list(boxes_b)
    n = arr.shape[0]
    if len(la) != n or len(lb) != n:
        raise ValueError(
            f"框序列长度必须等于帧数 {n}，得到 boxes_a={len(la)}, boxes_b={len(lb)}"
        )

    out: list[float] = []
    for i in range(n):
        frame_notes: list[str] = []
        out.append(
            scan_gap(
                arr[i],
                la[i],
                lb[i],
                axis=axis,
                polarity=polarity,
                notes=frame_notes if notes is not None else None,
            )
        )
        if notes is not None:
            notes.extend(f"frame{i}:{m}" for m in frame_notes)
    return out
