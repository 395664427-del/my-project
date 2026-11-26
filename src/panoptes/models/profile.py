"""P0 素材体检与策略数据模型。"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

from .scene import SceneProfile


class VideoProfile(BaseModel):
    """素材档案：一段视频的客观技术事实。

    **时间换算的唯一基准是 `n_frames / fps`**（宪法「技术栈与部署」）：
    容器 duration 可能含音轨 padding 而虚高，一律不作为基准；两者不一致时
    差异记录在 `container_mismatch_s`，供运行记录与报告披露。
    """

    model_config = ConfigDict(extra="forbid")

    video_id: str
    path: str
    n_frames: int = Field(ge=1, description="解码实测帧数（ffprobe -count_frames）")
    fps: float = Field(gt=0)
    width: int = Field(gt=0)
    height: int = Field(gt=0)
    has_audio: bool = False
    black_frame_ratio: float = Field(default=0.0, ge=0.0, le=1.0)
    container_duration_s: float | None = None
    #: 真实容器（ffprobe format.format_name 原值，如 "mov,mp4,m4a,3gp,3g2,mj2"）。
    #: 056 T010 加法字段：空串 = 未探测（旧档案），不得按扩展名推断。
    container: str = ""
    #: 视频流编码（ffprobe stream.codec_name，如 h264）；空串 = 未探测。
    codec: str = ""
    #: 首条音轨编码（ffprobe audio codec_name，如 mp2/aac）；空串 = 无音轨或未探测。
    audio_codec: str = ""
    #: 视频流声明时长（ffprobe stream.duration）；仅作三源时基对照，不作换算基准。
    stream_duration_s: float | None = None
    #: 视频元数据里的拍摄时间（如 creation_time）；无则为 None，报告必须写“未提供”。
    capture_time: str | None = None
    #: 视频元数据里的地点字符串（如 GPS ISO6709）；无则为 None，报告必须写“具体位置未知”。
    location_text: str | None = None
    notes: list[str] = Field(default_factory=list)

    @property
    def duration_s(self) -> float:
        """以实测帧数换算的时长——一切时间换算的基准。"""
        return self.n_frames / self.fps

    @property
    def container_mismatch_s(self) -> float | None:
        """容器时长与帧数换算时长的差异；无容器时长时返回 None。"""
        if self.container_duration_s is None:
            return None
        return self.container_duration_s - self.duration_s

    @property
    def is_below_720p(self) -> bool:
        return min(self.width, self.height) < 720

    @property
    def name_zh(self) -> str:
        return self.video_id

    @property
    def name_en(self) -> str:
        return self.video_id


class AnalysisPlan(BaseModel):
    """分析策略：由素材档案推导出的执行参数（P0 决策点）。"""

    model_config = ConfigDict(extra="forbid")

    window_s: float = Field(gt=0)
    stride_s: float = Field(gt=0)
    fps: int = Field(gt=0)
    width: int = Field(gt=0)
    two_pass: bool = False
    upscale_factor: float = Field(default=1.0, ge=1.0)
    budget_calls_est: int = Field(default=0, ge=0)
    stages: list[str] = Field(
        default_factory=lambda: ["P0", "P1", "P2", "P3", "P4", "P5", "P6"]
    )
    rationale: str = ""

    #: 008 场景路由结果；旧 plan 没有该字段，读取方必须回退到 pack 默认值。
    scene_profile: SceneProfile | None = None

    @property
    def stage_count(self) -> int:
        return len(self.stages)
