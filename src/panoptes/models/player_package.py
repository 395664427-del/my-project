"""观影包（Player Package）：一次运行的全部**时间轴证据**，给前端播放器直接吃。

**为什么要有这一份产物**：播放器的三个镜头——播放（AR HUD）/ 逐帧审讯 / 扫描总览——
共享同一条时间轴。若让前端自己在 `run_log.json` / `events.json` / `report.md` 之间
对齐，等于把"时间基准正确"这件事交给三处独立实现；而 FR-058 明确禁止前端复制
判定逻辑。观影包把**已经算好、已经对齐到视频秒数**的东西压成一份 JSON：
逐帧曲线、扫描窗、候选、测量曲线与框轨迹、事件、对照、预算降级、运行统计。

**每一层都带诚实状态**（`layers`）：跑没跑、被跳过、还是示例数据，界面据此标注。
`LayerState.SAMPLE` 是给原型/演示用的**自报家门**——生产运行永远不产出它
（`tests/unit/test_player_package.py` 有断言守这条）。宁可显得空，也不能让人把
示例当实测（宪法 Principle V）。

**包内不放什么**（同样重要）：

- 不放判定逻辑。阙值、判据、合并规则都在引擎里跑完了，包里只有结果；
- 不放了无时刻的降级事件到视频时间轴上：降级只有阶段归属（`at_stage`）没有视频时刻，
  硬画到时间轴上就是编造。降级链在"参数与成本"位置展示；
- 不放逐帧原始像素。帧引用指向已落盘的文件（`frames/`），包只带引用。
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field

from .candidate import Candidate, ControlWindowResult, Window
from .event import Event
from .evidence import MeasurementVerdict
from .profile import AnalysisPlan, VideoProfile
from .report import RunStats
from .signal import SignalSeries, SpikeMoment

#: 观影包契约版本（字段增删改必须同步 bump，并更新 contracts/player-package.schema.json）
PACKAGE_VERSION = "1.1"

#: 层键的固定顺序（界面按此顺序显示状态徽章；缺键＝该层未参与本次运行）
LAYER_KEYS: list[str] = [
    "l0", "sweep", "focus", "measure", "perception", "events", "control", "budget",
]


class LayerState(str, Enum):
    """一层证据的诚实状态。"""

    MEASURED = "measured"
    """本视频实测产出。"""

    PENDING = "pending"
    """尚未执行（例如 scan 只跑 P0+L0，模型层还没跑）。界面必须显示"待执行"而不是空图。"""

    SKIPPED = "skipped"
    """被降级跳过（有降级记录可对照）。"""

    FAILED = "failed"
    """执行失败（不得显示为"无事件"，宪法 Principle V）。"""

    SAMPLE = "sample"
    """示例数据（原型/演示专用，非本视频实测）。生产运行不得产出此状态。"""


class LayerStatus(BaseModel):
    """单层状态 + 说明（说明里写清"为什么没有数据"）。"""

    model_config = ConfigDict(extra="forbid")

    state: LayerState
    note: str = ""

    @property
    def shows_data(self) -> bool:
        return self.state in (LayerState.MEASURED, LayerState.SAMPLE)


class PackageVideo(BaseModel):
    """播放器需要的视频客观事实（`duration_s` 一律等于 `n_frames / fps`）。"""

    model_config = ConfigDict(extra="forbid")

    video_id: str
    uri: str = ""
    """播放地址（相对路径或后端媒体地址）；空字符串表示未提供服务入口。"""

    n_frames: int = Field(ge=1)
    fps: float = Field(gt=0)
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    duration_s: float = Field(gt=0.0, description="= n_frames / fps，唯一时间基准")
    container_duration_s: float | None = None
    duration_mismatch_s: float | None = None
    capture_time: str | None = None
    location_text: str | None = None
    has_audio: bool = False
    black_frame_ratio: float = Field(default=0.0, ge=0.0, le=1.0)
    below_720p: bool = False
    notes: list[str] = Field(default_factory=list)

    @property
    def resolution(self) -> str:
        return f"{self.width}x{self.height}"

    @classmethod
    def from_profile(
        cls, profile: VideoProfile, *, uri: str = ""
    ) -> PackageVideo:
        return cls(
            video_id=profile.video_id,
            uri=uri,
            n_frames=profile.n_frames,
            fps=profile.fps,
            width=profile.width,
            height=profile.height,
            duration_s=round(profile.duration_s, 3),
            container_duration_s=profile.container_duration_s,
            duration_mismatch_s=(
                None
                if profile.container_mismatch_s is None
                else round(profile.container_mismatch_s, 3)
            ),
            capture_time=profile.capture_time,
            location_text=profile.location_text,
            has_audio=profile.has_audio,
            black_frame_ratio=profile.black_frame_ratio,
            below_720p=profile.is_below_720p,
            notes=list(profile.notes),
        )


class PackageBoxTrack(BaseModel):
    """一个目标的逐帧框轨迹——来自 L4 模板匹配跟踪，**不是检测器产物**
    （宪法 Principle III）。

    浏览器端 HUD 必须用与本模型相同的取框规则
    `idx = round((t - t0_s) * fps)`，才能与 P5 烧录进标注视频的框**逐帧一致**
    （FR-024：帧上叠加信息与播放器一致）。
    """

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    role: str
    t0_s: float = Field(ge=0.0, description="第 0 个框的绝对时刻")
    fps: float = Field(gt=0.0)
    boxes: list[list[float]] = Field(default_factory=list)
    """`[[x, y, w, h], ...]` 逐帧，单位为源视频像素。"""

    # ---- 008 感知轨迹字段（加法；旧测量框缺省为空）----
    track_id: int | None = Field(default=None, ge=1)
    class_name: str = Field(default="", alias="class")
    source: str = ""
    """detector | template | fallback；界面据此标注“检测框/旧版测量框”。"""
    quality: float | None = Field(default=None, ge=0.0, le=1.0)

    space: str = Field(
        default="measurement",
        description=(
            "坐标空间：source = 源视频像素（可直接绘制）；"
            "measurement/缺省 = 测量工作帧坐标，不得直接叠加到原视频"
        ),
    )

    @property
    def t_end_s(self) -> float:
        return self.t0_s + max(0, len(self.boxes) - 1) / self.fps

    def box_at(self, t_abs: float) -> list[float] | None:
        idx = int(round((t_abs - self.t0_s) * self.fps))
        if 0 <= idx < len(self.boxes):
            return self.boxes[idx]
        return None


class PackageMeasurement(BaseModel):
    """一个候选的定量测量（含**未定型候选**的测量——险情也要能给人看曲线）。

    与 `Event.evidence.measurement` 的关系：事件里的测量是"进报告的那一份"，
    这里的是"这次运行算出来的全部测量"，因此被 reject 的候选也可能有曲线。
    """

    model_config = ConfigDict(extra="forbid")

    t_start: float = Field(ge=0.0)
    t_end: float = Field(gt=0.0)
    method: str
    verdict: MeasurementVerdict | None = None
    """None 且 `available=False` = 测量未取得结论（事件因此保持"疑似"）。
    **不得**用 `NORMAL` 冒充"没测到"——那是两件不同的事（宪法 Principle V）。"""

    impact_detected: bool = False
    gap_px_end: float | None = None
    gap_px_min: float | None = None
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    available: bool = True
    """False = 本次测量失败/模块不可用（事件因此保持"疑似"），不是"测量结论为正常"。"""

    measurement_fps: float = Field(default=0.0, ge=0.0)
    event_id: str | None = None
    """该候选定型成的事件 id；None 表示未定型为事件（近险 / 被否候选）。"""

    gap_series: SignalSeries | None = None
    dx_series: SignalSeries | None = None
    box_tracks: list[PackageBoxTrack] = Field(default_factory=list)
    notes: str = ""


class PackageKeptFrames(BaseModel):
    """SSIM 去冗后的保留帧集（逐帧视图要标注"哪些帧没进模型视野"）。"""

    model_config = ConfigDict(extra="forbid")

    indices: list[int] = Field(default_factory=list)
    dropped_count: int = Field(default=0, ge=0)
    note: str = ""


class PackageBudget(BaseModel):
    """预算与降级链（**没有视频时刻**，因此只进参数/成本位置，不进时间轴）。"""

    model_config = ConfigDict(extra="forbid")

    calls: int = Field(default=0, ge=0)
    calls_budget: int = Field(default=0, ge=0)
    input_tokens: int = Field(default=0, ge=0)
    token_budget: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    cached_windows: int = Field(default=0, ge=0)
    degradations: list[dict] = Field(default_factory=list)
    """`DegradeEvent.model_dump()` 列表（`kind` 区分预算降级与载荷封顶）。"""

    skipped_stages: list[str] = Field(default_factory=list)
    exhausted: bool = False
    floor_applied: bool = False
    floor_note: str = ""

    @property
    def calls_left(self) -> int:
        return max(0, self.calls_budget - self.calls)


class PackagePerception(BaseModel):
    """感知层（v1.1 加法）：场景/标定/轨迹/测量/模型引用。

    字段形状与 `perception.json` 对齐；播放器只需要每轨的框与质量，完整序列仍在
    `perception.json`。用 dict 承载是为了让旧前端忽略未知字段、新前端按需读取，
    避免每加一个感知字段就触发一次观影包契约破坏性变更。
    """

    model_config = ConfigDict(extra="forbid")

    scene: dict = Field(default_factory=dict)
    calibration: dict = Field(default_factory=dict)
    tracks: list[dict] = Field(default_factory=list)
    measurements: list[dict] = Field(default_factory=list)
    model_refs: list[dict] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class PlayerPackage(BaseModel):
    """观影包根对象（契约见 specs/001-pipeline-engine/contracts/player-package.schema.json）。

    `layers` 覆盖 `LAYER_KEYS` 的七项：六层证据 + 成本（`budget`）。
    成本也算一层，因为"这行数字是实测还是示例"必须能被界面问到——
    演示包里的成本自然是示例，而示例成本被当成真实账单展示就是假账。
    """

    model_config = ConfigDict(extra="forbid")

    package_version: str = PACKAGE_VERSION
    generated_at: str = Field(
        default_factory=lambda: datetime.now().isoformat(timespec="seconds")
    )
    scenario_pack: str = ""
    lang: str = "zh"
    annotation_space: str = Field(
        default="measurement",
        description=(
            "事件实体框的坐标空间：source = 源视频像素；"
            "measurement/缺省 = 旧产物的 640px 小模型工作帧坐标（前端需换算）"
        ),
    )

    video: PackageVideo
    plan: AnalysisPlan
    layers: dict[str, LayerStatus] = Field(default_factory=dict)

    signals: list[SignalSeries] = Field(default_factory=list)
    spikes: list[SpikeMoment] = Field(default_factory=list)
    kept_frames: PackageKeptFrames = Field(default_factory=PackageKeptFrames)

    windows: list[Window] = Field(default_factory=list)
    candidates: list[Candidate] = Field(default_factory=list)
    measurements: list[PackageMeasurement] = Field(default_factory=list)
    perception: PackagePerception | None = None
    """008 感知层；旧包/未跑感知时为 None，界面显示“待执行/旧版测量”。"""
    events: list[Event] = Field(default_factory=list)

    reportable_event_ids: list[str] = Field(default_factory=list)
    """三元组证据齐备、可进报告正文的事件（宪法 Principle I / SC-007）。"""

    non_reportable_event_ids: list[str] = Field(default_factory=list)
    """证据不完整的事件——界面必须把它们放进独立分区，不得与完整证据混排。"""

    control: ControlWindowResult = Field(default_factory=ControlWindowResult)
    budget: PackageBudget = Field(default_factory=PackageBudget)
    stats: RunStats = Field(default_factory=RunStats)
    notes: list[str] = Field(default_factory=list)

    # -- 便利视图（只读；不参与序列化，前端各自实现） --
    def layer(self, key: str) -> LayerStatus:
        return self.layers.get(key, LayerStatus(state=LayerState.PENDING, note="未登记"))

    def signal(self, name: str) -> SignalSeries | None:
        for s in self.signals:
            if s.name == name:
                return s
        return None

    def event_by_id(self, event_id: str) -> Event | None:
        for e in self.events:
            if e.event_id == event_id:
                return e
        return None

    @property
    def sampled_layers(self) -> list[str]:
        """自报为示例数据的层（非空即界面必须显示"示例数据"横幅）。"""
        return [k for k, v in self.layers.items() if v.state is LayerState.SAMPLE]

    @property
    def event_count(self) -> int:
        return len(self.events)
