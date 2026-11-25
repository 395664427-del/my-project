"""运行配置。

所有阈值都可被 CLI 覆盖；此处只给默认值，且默认值来自宪法「性能与成本基线」与
设计文档 §8。业务代码不得内联这些数字，一律经本模块取用。
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

# ---- 载荷控制（宪法「性能与成本基线」）----
MAX_FRAMES_PER_CALL = 45
FRAME_WIDTH = 640
JPEG_QUALITY = 72

# ---- 预算断路器默认阈值（宪法「性能与成本基线」，按每分钟视频计）----
DEFAULT_MAX_CALLS_PER_MINUTE = 40
DEFAULT_MAX_INPUT_TOKENS_PER_MINUTE = 400_000

#: 短片的最低调用额度。
#:
#: 为什么需要它：设计文档同时给了两个口径——§4 说上限"≤40 次调用/分钟视频"，
#: 而 §8 的实测参考说 42.6s 视频**全流程**≈30 次调用。两者相乘会得出
#: "42.6s 视频额度 28.4 次 < 实际需要 30 次"，即**文档自身的参考运行在下限上跑不通**，
#: 每次运行都会触发降级链（而砍掉的正是消除时序伪影的 P3 连续校验）。
#: 这里按下限兜底（可配置），并把"是否触发下限"写进报告的参数章节——
#: 属于对文档内部矛盾的显式校准，不是悄悄放宽预算。
DEFAULT_MIN_CALL_BUDGET = 30
DEFAULT_MIN_TOKEN_BUDGET = 600_000

# ---- 并发与重试（设计文档 §8）----
DEFAULT_CONCURRENCY = 3
MAX_RETRIES = 3
RETRY_BACKOFF_SECONDS = 5.0
CALL_TIMEOUT_SECONDS = 240.0

# ---- 模型路由（设计文档 §8「两级模型路由」）----
# 模型名可被配置覆盖；不得硬编码进业务代码。
# 056 M4 收口：本模块是兜底模型名的**唯一事实源**（platform/config.py 再导出，
# platform_tools 等一律导入此处）。strong 对齐宪法 III 语义层示例 glm-5.3-flash，
# 消除原 platform(glm-5.3-flash)/engine(qwen3.7-max) 两套常量分歧。
DEFAULT_FAST_MODEL = "deepseek-v4.1-flash"
DEFAULT_STRONG_MODEL = "glm-5.3-flash"

# ---- 免费信号阈值（research.md 决策，非魔法数字：均可在场景包覆盖）----
FRAME_DIFF_TOP_N = 12
SSIM_KEEP_RATIO_TARGET = (8, 15)  # 去冗后目标保留帧数区间
SSIM_THRESHOLD_START = 0.92

# ---- 连续校验帧数封顶（FR-022）----
CONTINUITY_MAX_FRAMES = 90
CONTINUITY_FPS = 8

# ---- 感知链路默认值（spec 008；场景包可按路由覆盖）----
#: 检测采样率。10–15fps 足以覆盖 30–120ms 的接触瞬间；再高只增加 CPU。
PERCEPTION_DETECTION_FPS = 12.0
#: 检测输入有效宽度。960 让远场骑手保留更多像素；模型缺失时回退 640。
PERCEPTION_DETECTION_WIDTH = 960
#: 每个候选最多测几对轨迹（GrabCut 只对 top-K 执行）。
PERCEPTION_TOP_K_PAIRS = 3
#: 最长二遍回扫窗口数（防止长视频把预算吃穿）。
PERCEPTION_SECOND_PASS_MAX_WINDOWS = 6
#: ROI 裁决 top-K 候选。
PERCEPTION_ROI_TOP_K = 5


@dataclass
class RunConfig:
    """一次运行的完整配置。"""

    out_dir: Path = Path("runs")
    cache_dir: Path = Path(".eval-cache")
    lang: str = "zh"
    pack: str = "traffic"
    concern: str = ""
    strictness: str = "normal"  # normal | strict（strict = 阈值收紧一档）

    max_calls_per_minute: int = DEFAULT_MAX_CALLS_PER_MINUTE
    max_input_tokens_per_minute: int = DEFAULT_MAX_INPUT_TOKENS_PER_MINUTE
    min_call_budget: int = DEFAULT_MIN_CALL_BUDGET
    min_token_budget: int = DEFAULT_MIN_TOKEN_BUDGET

    concurrency: int = DEFAULT_CONCURRENCY
    max_frames_per_call: int = MAX_FRAMES_PER_CALL
    frame_width: int = FRAME_WIDTH
    jpeg_quality: int = JPEG_QUALITY
    timeout_s: float = CALL_TIMEOUT_SECONDS
    max_retries: int = MAX_RETRIES

    fast_model: str = DEFAULT_FAST_MODEL
    strong_model: str = DEFAULT_STRONG_MODEL

    # 关闭免费信号仅用于"对照组基线"实验（SC-004 需要对比有/无 L0 的调用数）。
    disable_l0: bool = False
    ssim_dedup: bool = True

    # 降级链的终态开关：预算断路器走到第三档时置 True，P3 连续校验被跳过（只保留 P2）。
    # 刻意做成显式字段而非可选参数——降级状态必须能被读到、被记录、被写进报告。
    drop_continuity: bool = False
    # 聚焦阶段的实际 fps/宽度（降级时会下调，故不直接读场景包阈值）。
    focus_fps: int = 0
    focus_width: int = 0
    window_s: float = 0.0

    scenario_pack_path: Path | None = None
    #: 租户级场景包收紧（事件类型启停 / 阈值覆盖）。平台写成 JSON 文件后经 CLI 注入；
    #: 引擎常量本身不变，`scenario.loader.apply_overrides` 返回新对象。
    pack_overrides: dict = field(default_factory=dict)
    #: 阶段进度落点（JSONL，逐行 `{"stage","state","ts"}`）。
    #:
    #: 为什么由引擎写而不是让平台猜：平台要显示"当前跑到哪个阶段"，而阶段边界只有引擎知道；
    #: 让平台去推断（例如数缓存文件）会把"推断"当成"事实"展示。文件为空 = 未提供进度。
    progress_path: Path | None = None
    #: 逐笔模型调用台账（JSONL，007）。平台据此展示"每一笔 token"，并在失败任务上保留用量。
    call_log_path: Path | None = None
    #: Opsis 阶段内裁决开关（002）：auto 在有凭证/SDK 时走 harness，失败回退规则；
    #: off 强制确定性规则（对照实验/离线环境）。
    agent_decisions: str = "auto"
    #: agent 运行记录（JSONL）；平台在任务结束时导入 agent_runs/steps/decisions。
    agent_log_path: Path | None = None

    # ---- 008 感知链路 ----
    #: auto = 有可用路用户模型时启用；on = 强制（不可用则如实降级）；off = 旧模板链路。
    perception: str = "auto"
    perception_device: str = "auto"
    model_manifest: Path | None = None
    calibration_path: Path | None = None
    #: CLI 强制相机模式；None = 自动路由。
    scene_route: str | None = None
    #: 长视频二遍回扫：auto 仅长档启用；off 关闭。
    second_pass: str = "auto"
    #: ROI 裁决：auto = 有凭证时启用；off 关闭（离线/对照实验）。
    roi_adjudication: str = "auto"
    roi_top_k: int = PERCEPTION_ROI_TOP_K

    extra: dict = field(default_factory=dict)

    @property
    def env_hint(self) -> str:
        return os.environ.get("PANOPTES_ENV", "local")
