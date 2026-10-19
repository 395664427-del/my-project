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

from pydantic import BaseModel, ConfigDict, Field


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

    def top_n(self, n: int) -> list[SpikeMoment]:
        return sorted(self.spikes, key=lambda s: s.strength, reverse=True)[:n]

    def is_full_coverage(self, duration_s: float, tol: float = 0.5) -> bool:
        """L0 必须覆盖 100% 时长（FR-007 / SC-004）。"""
        return abs(self.coverage_s - duration_s) <= tol
