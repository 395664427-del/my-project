"""免费信号（L0/L4）结果模型。

**架构约束（宪法 Principle II）**：本模块定义的任何类型在**结构上不得携带事件定性
字段**——没有 `verdict`、没有 `event_type`、没有 `is_accident`。免费信号只回答
"哪里变了、间隙多大、动了多久"，只产出**候选（去哪看）**与**佐证（硬数据）**；
事件定性永远由模型判读 + L4 测量收口完成。

因此：本文件的 `FreeSignalResult` 表示 L0 导航信号；
L4 的测量结论属于 `models.evidence.Measurement`（它是"佐证"，且其 verdict 只用于
"接触/险情/正常"的**物理判据**收口，不是事件类型定性）。
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, model_validator


class SeriesEnvelope(BaseModel):
    """降采样包络：每个时间桶的 min / max 对。

    为什么是 min/max 而不是平均值：事故型突变**就是尖峰**，取平均会把尖峰抹平——
    而尖峰恰恰是逐帧视图唯一要给人看的东西。包络保住尖峰，代价是丢掉桶内的分布细节，
    这个代价在界面上必须**写明**（`SignalSeries.downsampled`）。
    """

    model_config = ConfigDict(extra="forbid")

    bucket_s: float = Field(gt=0.0, description="每个桶覆盖的时长（秒）")
    min: list[float] = Field(default_factory=list)
    max: list[float] = Field(default_factory=list)

    @model_validator(mode="after")
    def _lengths_match(self) -> SeriesEnvelope:
        if len(self.min) != len(self.max):
            raise ValueError(
                f"包络 min/max 长度必须一致，得到 {len(self.min)} / {len(self.max)}"
            )
        return self

    @property
    def n_buckets(self) -> int:
        return len(self.max)


class SignalSeries(BaseModel):
    """一条**随时间**的信号曲线（逐点值，或降采样后的包络）。

    逐帧视图要画曲线、要读数，所以序列本身是产物的一部分；但一条 10 分钟 30fps 的
    视频有 18000 个点，直接进 JSON 既大又无用（屏幕上只有约 1000 像素宽）。因此约定：

    - `values` 是**原始逐点值**（点数不超过上限时给全量）；点数超限时 `values` 为空、
      由 `envelope` 承载，且 `downsampled=True`；
    - 第 `i` 个点的绝对时刻严格等于 `t_start_s + i * t_step_s`；
    - `n_points` **永远是原始点数**（不随降采样失真）；
    - `downsampled=True` 时界面必须标注「包络显示（min/max 分桶）」，
      不得让人误以为看到的是逐帧原值（宪法 Principle V：让步要声张）。
    """

    model_config = ConfigDict(extra="forbid")

    name: str
    unit: str = ""
    t_start_s: float = Field(default=0.0, ge=0.0, description="第 0 个点的绝对时刻")
    t_step_s: float = Field(gt=0.0, description="相邻点的时间步长（秒）")
    values: list[float] = Field(default_factory=list)
    envelope: SeriesEnvelope | None = None
    n_points: int = Field(default=0, ge=0, description="原始点数（降采样前）")
    downsampled: bool = False

    @model_validator(mode="after")
    def _no_silent_data_loss(self) -> SignalSeries:
        if self.n_points == 0:
            self.n_points = len(self.values)
        if self.values and len(self.values) != self.n_points:
            raise ValueError(
                f"逐点值与原始点数不一致：len(values)={len(self.values)} "
                f"vs n_points={self.n_points}（不一致会让时间轴下标错位）"
            )
        if not self.values and self.envelope is None and self.n_points > 0:
            raise ValueError(
                f"序列 {self.name!r} 有 {self.n_points} 个点却既无逐点值也无包络——"
                f"曲线不得静默丢失"
            )
        if self.downsampled and self.envelope is None:
            raise ValueError("标记为降采样却没有包络——缺失的部分必须可见")
        return self

    @property
    def t_end_s(self) -> float:
        """最后一个点的绝对时刻（无点时等于 t_start_s）。"""
        return self.t_start_s + self.t_step_s * max(0, self.n_points - 1)

    def value_at(self, t_s: float, tol_s: float = 0.0) -> float | None:
        """按绝对时刻取逐点值（仅全量序列可用；包络视图返回 None 而不是插值）。

        刻意**不做插值**：界面不该显示一个从未被测量过的数值（FR-058）。
        """
        if not self.values:
            return None
        idx = int(round((t_s - self.t_start_s) / self.t_step_s))
        if 0 <= idx < len(self.values):
            if tol_s and abs(self.t_start_s + idx * self.t_step_s - t_s) > tol_s:
                return None
            return self.values[idx]
        return None

    def envelope_at(self, t_s: float) -> tuple[float, float] | None:
        """包络视图中覆盖 `t_s` 的桶的 (min, max)。"""
        if self.envelope is None:
            return None
        idx = int((t_s - self.t_start_s) / self.envelope.bucket_s)
        if 0 <= idx < self.envelope.n_buckets:
            return self.envelope.min[idx], self.envelope.max[idx]
        return None


class SpikeMoment(BaseModel):
    """一个突变时刻（帧差类信号的输出单元）。"""

    model_config = ConfigDict(extra="forbid")

    t_s: float = Field(ge=0.0, description="相对视频起点的秒数")
    frame_index: int = Field(ge=0)
    strength: float = Field(ge=0.0, description="突变强度（越大越显著）")


class FreeSignalResult(BaseModel):
    """L0 免费信号结果：突变榜 + 保留帧集 + 运动统计。

    刻意不含任何事件定性字段——见模块 docstring 的架构约束说明。
    """

    model_config = ConfigDict(extra="forbid")

    spikes: list[SpikeMoment] = Field(default_factory=list)
    kept_frame_indices: list[int] = Field(default_factory=list)
    """SSIM 去冗后保留的帧序号（时间顺序）。"""

    dropped_frame_count: int = Field(default=0, ge=0)
    motion_energy: float = Field(default=0.0, ge=0.0)
    """全片平均帧间差异，用作"这段视频动不动"的粗指标。"""

    coverage_s: float = Field(default=0.0, ge=0.0)
    """信号覆盖的时长——必须等于整段视频时长（FR-007）。"""

    series: list[SignalSeries] = Field(default_factory=list)
    """逐帧曲线（原分辨率，未降采样）。

    突变榜只说「哪几个时刻值得看」，曲线才是「这个时刻前后发生了什么」——
    逐帧审讯视图与扫描热力带都靠它。**由消费方按显示宽度降采样**
    （`pipeline.player_package.downsample_series`），模型层保留原始点数，
    这样同一份产物既能喂窄屏也能喂宽屏，且证据不被一次性的降采样定型。
    """

    def series_by_name(self, name: str) -> SignalSeries | None:
        for s in self.series:
            if s.name == name:
                return s
        return None

    def top_n(self, n: int) -> list[SpikeMoment]:
        return sorted(self.spikes, key=lambda s: s.strength, reverse=True)[:n]

    def is_full_coverage(self, duration_s: float, tol: float = 0.5) -> bool:
        """L0 必须覆盖 100% 时长（FR-007 / SC-004）。"""
        return abs(self.coverage_s - duration_s) <= tol
