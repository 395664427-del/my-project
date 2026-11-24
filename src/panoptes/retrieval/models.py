"""检索请求/响应的数据形状（004 contracts/search-api.md）。

响应刻意用 dict 组装，因为契约里很多字段是可选/多态（`no_hit_reason`、
`layers`、`query_truncation`），用 Pydantic 全量建模反而容易把可选字段写成
必填。这里只把**请求**与**枚举**模型化，响应由 `search.py` 按契约输出，
并用 `contracts/search-response.schema.json` 做契约测试。
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

Modality = Literal["text", "image", "video", "audio"]
ContentType = Literal[
    "frame", "clip", "event", "report_chunk", "summary",
    "track", "image", "video", "audio_chunk",
]
SourceType = Literal["ingest", "analysis", "upload", "memory", "corpus"]
Band = Literal["strong", "weak", "below_threshold"]


class SearchFilters(BaseModel):
    model_config = ConfigDict(extra="forbid")

    video_ids: list[str] = Field(default_factory=list)
    task_ids: list[str] = Field(default_factory=list)
    #: 055 FR-027（US6）：按相机/区域过滤。加法字段，默认空=不过滤；
    #: `index_records.camera_id/site_id` 列 V1 基线已存在，无需迁移。
    camera_ids: list[str] = Field(default_factory=list)
    site_ids: list[str] = Field(default_factory=list)
    scenario_packs: list[str] = Field(default_factory=list)
    content_types: list[str] = Field(default_factory=list)
    time_range: dict[str, Any] | None = None
    attributes: dict[str, list[str]] = Field(default_factory=dict)
    source_types: list[str] = Field(default_factory=list)
    languages: list[str] = Field(default_factory=list)


class SearchRequest(BaseModel):
    """`POST /api/search` 的请求体。

    `extra="ignore"` 是为了向前兼容（例如 `video_mode`/`asset_id` 在 P2/P3
    才使用）；但 `tenant_id/user_id` 在进入模型前就会被服务层拒绝。
    """

    model_config = ConfigDict(extra="ignore")

    modality: Modality = "text"
    text: str = ""
    asset_id: str = ""
    #: 以图搜视频：原始 base64 或 data URL；大小上限由平台配置（默认 10 MB）。
    image_base64: str = ""
    lang: str = "und"
    targets: list[str] | None = None
    video_mode: Literal["frames", "native"] = "frames"
    filters: SearchFilters = Field(default_factory=SearchFilters)
    top_k: int = 20
    cursor: str | None = None
    explain: bool = True
    diversity: Literal["on", "off"] = "on"
    truncate: bool = True

    @field_validator("top_k")
    @classmethod
    def _top_k(cls, value: int) -> int:
        if not isinstance(value, int) or isinstance(value, bool):
            raise ValueError("top_k must be an integer")
        if value < 1 or value > 100:
            raise ValueError("top_k must be between 1 and 100")
        return value

    @field_validator("text")
    @classmethod
    def _text(cls, value: str) -> str:
        return str(value or "").strip()


#: 时间范围在本仓库里出现过两种键名：意图槽位用 `start_s/end_s`（与 Observation
#: 契约一致），检索过滤用 `start/end`（004 契约）。两边直接互传时，**同名键缺失
#: 会被当成“没有过滤条件”静默放过**——查询看起来成功，实际扫了全库。
#: 这里做一次显式归一；两种都缺时抛错，让调用方返回 `invalid_input`。
TIME_RANGE_KEYS = ("start_s", "end_s", "start", "end")


def normalize_time_range(value: Any) -> dict | None:
    """把 `start_s/end_s` 或 `start/end` 归一成两者齐全的字典。

    Raises:
        ValueError: 不是字典，或四个键一个都没有（不能静默不过滤）。
    """
    if value is None or value == {}:
        return None
    if not isinstance(value, dict):
        raise ValueError("time_range must be an object")
    start = value.get("start_s", value.get("start"))
    end = value.get("end_s", value.get("end"))
    if start is None and end is None:
        if any(key in value for key in TIME_RANGE_KEYS):
            # 出现键但值为 null：理解为“不设边界”，而不是脏数据。
            return None
        raise ValueError("time_range requires start_s/end_s or start/end")
    try:
        start_f = float(start) if start is not None else None
        end_f = float(end) if end is not None else None
    except (TypeError, ValueError):
        raise ValueError("time_range expects numeric seconds") from None
    if start_f is not None and start_f < 0:
        raise ValueError("time_range start must be >= 0")
    if end_f is not None and start_f is not None and end_f < start_f:
        raise ValueError("time_range end must be >= start")
    return {"start_s": start_f, "end_s": end_f, "start": start_f, "end": end_f}
