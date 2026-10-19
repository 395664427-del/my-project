"""L4 测量①：模板匹配质心跟踪（FR-025①，零 token、纯本地）。

产出的是**物理测量值**——逐帧质心、位移标量、速度曲线、冲击型转折标志。
本模块**不做事件定性**：不输出"碰撞/事故"这类领域事件名（宪法 Principle II 的
通道纪律），定性收口只发生在 `verdict.py` 的固定判据与 p4_measure 的装配层。

算法（research.md 决策 3）：
1. `cv2.matchTemplate` + `TM_CCOEFF_NORMED`，在**上一位置附近的局部搜索窗**内定位。
   局部窗把成本从 O(全图) 降到 O(目标邻域)，并天然约束帧间跳跃（防跨车误匹配）。
2. 峰值低于阈值即记 `lost_frames` 并**沿用上一位置**——不外推。外推会在遮挡/出画时
   凭空造出位移，而"凭空位移"会被下游的冲击检测读成一次假撞击。
3. 模板自适应 = 指数滑动（新 0.2 / 旧 0.8）；低分帧**冻结**模板。遮挡时若继续更新，
   模板会被背景污染，目标复现后再也找不回来。

**与下游的接口纪律**：丢失帧的位移被记为 0，与"真的停住"在数值上不可区分。
`detect_impact` 只看序列本身，因此 p4_measure 必须先用 `lost_frames` 掩掉与丢失帧
相邻的那一步位移，否则单帧遮挡会被判成一次急停冲击。
"""

from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np

# 稳健尺度换算：MAD → σ 的一致性系数（与 frame_diff 同一口径）
_MAD_TO_SIGMA = 1.4826
_EPS = 1e-6

# 匹配峰值阈值：低于此值视为匹配失败（遮挡/出画/剧烈姿态变化）
MATCH_MIN_SCORE = 0.45
# 丢失比例上限：超过即判跟踪无效（success=False）
MAX_LOST_RATIO = 0.5
# 模板指数滑动系数：新帧权重（越小漂移越慢、越大越能跟住外观变化）
TEMPLATE_BLEND_NEW = 0.2
# 转折前后"水平"的统计窗长（帧）：用于区分"停住"与"单帧锯齿"
_LEVEL_WINDOW = 3


@dataclass
class TrackResult:
    """模板匹配跟踪结果（纯数值，不含任何事件定性）。"""

    t_series: list[float]
    """每帧相对片段起点的秒数，长度 N。"""

    cx: list[float]
    """质心 x（像素）。"""

    cy: list[float]
    """质心 y（像素）。"""

    dx_series: list[float]
    """相邻帧质心位移标量（像素），长度 N-1。"""

    speed_series: list[float]
    """位移/帧间隔（像素每秒），长度 N-1。"""

    success: bool
    """跟踪是否有效；丢失帧占比超过上限即为 False。"""

    lost_frames: int
    """匹配失败帧数（这些帧沿用上一位置、未外推）。"""

    boxes: list[tuple[float, float, float, float]] = field(default_factory=list)
    """逐帧目标框 `[(x,y,w,h), ...]`，长度与 `cx` 一致。

    跟踪的副产物，供 P5 的 AR 标注渲染使用（宪法 Principle III：本平台不引入专用检测
    模型，标注框来自模板匹配跟踪，而不是检测器）。
    """


def _to_gray_frames(frames) -> np.ndarray:
    """帧序列统一成 (N,H,W) float32 灰度；BGR 输入按 luma 权重转换。"""
    arr = np.asarray(frames)
    if arr.ndim == 3:  # 已是灰度
        return arr.astype(np.float32, copy=False)
    if arr.ndim == 4:
        if arr.shape[3] != 3:
            raise ValueError(
                f"多通道帧只支持 BGR 三通道，得到通道数={arr.shape[3]}（shape={arr.shape}）"
            )
        out = np.empty(arr.shape[:3], dtype=np.float32)
        for i in range(arr.shape[0]):
            out[i] = cv2.cvtColor(arr[i], cv2.COLOR_BGR2GRAY)
        return out
    raise ValueError(f"期望 (N,H,W) 灰度或 (N,H,W,3) BGR 帧序列，得到 shape={arr.shape}")


def _unpack_box(box, name: str) -> tuple[int, int, int, int]:
    """校验并取整 (x,y,w,h)；非正宽高直接报错（静默裁剪会产出无意义的模板）。"""
    try:
        x, y, w, h = (float(v) for v in box)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} 必须是 (x,y,w,h)，得到 {box!r}") from exc
    xi, yi, wi, hi = int(round(x)), int(round(y)), int(round(w)), int(round(h))
    if wi <= 0 or hi <= 0:
        raise ValueError(f"{name} 的宽高必须为正，得到 w={wi}, h={hi}")
    return xi, yi, wi, hi


def _match_once(region: np.ndarray, template: np.ndarray) -> tuple[int, int, float]:
    """在搜索窗内定位模板，返回（窗内左上角 x, y, 归一化得分）。

    零方差模板（纯色车身/白墙局部）在 `TM_CCOEFF_NORMED` 下数学上未定义，
    OpenCV 会退化成"处处 1.0"，因此这类模板改用 `TM_SQDIFF_NORMED` 并把
    得分翻成"越高越可信"，让下游的"低分即丢失"语义保持一致。
    """
    if float(template.std()) < 1e-3:
        res = cv2.matchTemplate(region, template, cv2.TM_SQDIFF_NORMED)
        min_val, _, min_loc, _ = cv2.minMaxLoc(res)
        return int(min_loc[0]), int(min_loc[1]), float(max(0.0, 1.0 - float(min_val)))
    res = cv2.matchTemplate(region, template, cv2.TM_CCOEFF_NORMED)
    _, max_val, _, max_loc = cv2.minMaxLoc(res)
    return int(max_loc[0]), int(max_loc[1]), float(max_val)


def track_template(
    frames,
    init_box,
    *,
    fps: float,
    search_scale: float = 1.6,
    update_template: bool = True,
    min_score: float = MATCH_MIN_SCORE,
    max_lost_ratio: float = MAX_LOST_RATIO,
) -> TrackResult:
    """模板匹配跟踪目标质心（FR-025①）。

    Args:
        frames: `(N,H,W,3)` BGR 或 `(N,H,W)` 灰度帧序列。
        init_box: 首帧目标框 `(x,y,w,h)`，超出画面时按画面边界裁剪。
        fps: 片段帧率，用于把像素位移换算成像素/秒。
        search_scale: 搜索窗边长相对目标尺寸的倍数（1.6 ≈ ±30% 目标尺寸的机动余量）。
        update_template: True 用指数滑动更新模板（缓慢跟随外观漂移）；
            False 固定首帧模板（长序列上更稳，但光照/尺度渐变下会漂）。
        min_score: 匹配峰值下限，低于即记丢失。
        max_lost_ratio: 丢失帧占比上限，超过则 `success=False`。

    Note:
        越界裁剪只发生在首帧初始化；此后位置始终被约束在画面内（搜索窗裁剪保证），
        因此不会出现"负坐标质心"这类不可解释的测量值。
    """
    if fps <= 0:
        raise ValueError(f"fps 必须为正数（用于换算像素/秒），得到 {fps}")
    if search_scale < 1.0:
        raise ValueError(f"search_scale 必须 >= 1.0（搜索窗不得小于模板），得到 {search_scale}")

    gray = _to_gray_frames(frames)
    n_frames, height, width = gray.shape

    x, y, w, h = _unpack_box(init_box, "init_box")
    # 首帧框裁剪到画面内；裁剪后为空说明框完全在画面外，属调用方错误
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(width, x + w), min(height, y + h)
    if x1 <= x0 or y1 <= y0:
        raise ValueError(f"init_box={init_box} 完全落在画面（{width}x{height}）之外")
    x, y, w, h = x0, y0, x1 - x0, y1 - y0

    empty = TrackResult([], [], [], [], [], False, 0)
    if n_frames == 0:
        return empty

    template = gray[0, y : y + h, x : x + w].copy()
    pos_x, pos_y = x, y
    cx: list[float] = [pos_x + w / 2.0]
    cy: list[float] = [pos_y + h / 2.0]
    boxes: list[tuple[float, float, float, float]] = [(float(pos_x), float(pos_y), float(w), float(h))]
    lost = 0

    for i in range(1, n_frames):
        frame = gray[i]
        # 搜索窗：以当前位置为中心；窗尺寸先被画面夹住，再被画面边界夹住位置
        sw = min(width, max(w, int(round(w * search_scale))))
        sh = min(height, max(h, int(round(h * search_scale))))
        sx = min(max(int(round(pos_x + w / 2.0 - sw / 2.0)), 0), width - sw)
        sy = min(max(int(round(pos_y + h / 2.0 - sh / 2.0)), 0), height - sh)
        region = frame[sy : sy + sh, sx : sx + sw]

        new_x, new_y, score = _match_once(region, template)
        # nan 得分（搜索窗内为常数图等退化情形）必须当作丢失，否则 nan 比较会静默通过
        if not np.isfinite(score) or score < min_score:
            lost += 1  # 沿用上一位置（不外推），并冻结模板
        else:
            pos_x, pos_y = sx + new_x, sy + new_y
            if update_template:
                patch = frame[pos_y : pos_y + h, pos_x : pos_x + w]
                template = (
                    TEMPLATE_BLEND_NEW * patch
                    + (1.0 - TEMPLATE_BLEND_NEW) * template
                ).astype(np.float32)

        cx.append(pos_x + w / 2.0)
        cy.append(pos_y + h / 2.0)
        boxes.append((float(pos_x), float(pos_y), float(w), float(h)))

    dx_series = [
        float(np.hypot(cx[i + 1] - cx[i], cy[i + 1] - cy[i])) for i in range(n_frames - 1)
    ]
    speed_series = [d * fps for d in dx_series]
    t_series = [i / fps for i in range(n_frames)]
    success = lost <= max_lost_ratio * max(1, n_frames - 1)
    return TrackResult(
        t_series=t_series,
        cx=cx,
        cy=cy,
        dx_series=dx_series,
        speed_series=speed_series,
        success=bool(success),
        lost_frames=lost,
        boxes=boxes,
    )


def detect_impact(dx_series, *, k: float = 3.0, min_delta: float = 1.0) -> bool:
    """位移曲线的**冲击型转折**判据（设计文档 §4 P4 / research.md 决策 3）。

    物理语义：曲线由平稳/加速段**突变为急剧减速或停止**。只认"减速"方向——
    突然起步（正加速度）不是冲击，把它一起算会把"视频开头从静止起步"误判成撞击。

    判法（确定性）：
    1. 一阶差分得加速度序列，取最负的一点为转折候选；
    2. 稳健尺度（中位数 + MAD，退化为 0 时用标准差兜底）只统计**其余部分**——
       转折自身不能参与尺度估计，否则一次真冲击会把阈值抬到自己头上（短序列尤甚）；
    3. 转折幅度必须同时超过 `k × 稳健尺度` 与 `min_delta`；
    4. 转折后必须**维持**低速：比较转折前后的中位位移水平。单帧遮挡造成的锯齿
       `(6,6,6,0,6,6,6)` 与真急停 `(6,6,6,0,0,0,0)` 在加速度上不可区分，
       只能靠前后水平对比剔除——这是"遮挡不产出虚假冲击"的关键一步。

    Args:
        dx_series: 逐帧位移标量序列（像素）。调用方须先掩掉丢失帧邻接的伪零位移。
        k: 稳健尺度倍数。
        min_delta: 最小可判变化量（像素/帧），给噪声定一个绝对地板。

    Returns:
        是否检出冲击型转折。同一输入必得同一输出。
    """
    dx = np.asarray(dx_series, dtype=np.float64).ravel()
    if dx.size < 3 or not np.all(np.isfinite(dx)):
        return False  # 少于 3 个位移样本构不成"由平稳段突变"

    accel = np.diff(dx)
    idx = int(np.argmin(accel))
    drop = -float(accel[idx])
    if drop <= 0.0:
        return False  # 全程不减速

    mask = np.ones(accel.size, dtype=bool)
    mask[max(0, idx - 1) : min(accel.size, idx + 2)] = False
    rest = accel[mask]
    scale = 0.0
    if rest.size:
        med = float(np.median(rest))
        mad = float(np.median(np.abs(rest - med)))
        scale = _MAD_TO_SIGMA * mad
        if scale < _EPS:
            scale = float(rest.std())
    thresh = max(k * scale, min_delta)
    if drop <= thresh:
        return False

    pre = float(np.median(dx[max(0, idx + 1 - _LEVEL_WINDOW) : idx + 1]))
    post = float(np.median(dx[idx + 1 : min(dx.size, idx + 2 + _LEVEL_WINDOW)]))
    return (pre - post) > thresh
