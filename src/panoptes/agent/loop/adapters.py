"""真实端口实现（032 · Phase C）。

把内核的五个端口接到既有能力上。**每个端口都只做适配，不复制实现**：

| 端口 | 接到哪 |
|---|---|
| catalog | `retrieval/segment_repo` 的分段索引（降级版目录） |
| skim | `reasoning/locate` 的打分器（候选窗口） |
| scan / focus | `agent/eyes` 的取样（真实解码） |
| measure / track / review | 暂未接入 → 如实返回 `unavailable` |

**measure 故意留空**：仓库里已经有两套测量实现（`agent_runtime` 的 bbox_gap 与
`perception.engine`），再写第三套是这次改造最该避免的事。接哪一套是 Phase C 的
独立决定，见 `docs/upgrade-v2/recon/04-pipeline-coupling.md` 第 3 条。
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from .ports import PortResult
from ..tools import catalog as catalog_tool
from ..tools import focus as focus_tool
from ..tools import scan as scan_tool
from ..tools import skim as skim_tool


class RealPorts:
    """能真的取证的端口集合。缺哪一项就如实降级，不假装。"""

    def __init__(self, *, path: str | Path | None = None, db: Any = None,
                 tenant_id: str = "", user_id: str = "", video_id: str = "",
                 index: Any = None, lang: str = "zh", describer: Any = None,
                 question: str = "") -> None:
        self.path = path
        self.db = db
        self.tenant_id = tenant_id
        self.user_id = user_id
        self.video_id = video_id
        self.index = index
        self.lang = lang
        self.describer = describer
        self.question = question

    # -- 目录 -------------------------------------------------------------
    def catalog(self, *, span: dict[str, float], lang: str = "zh") -> PortResult:
        return catalog_tool.build(self.db, tenant_id=self.tenant_id, user_id=self.user_id,
                                  video_id=self.video_id, span=span, lang=lang or self.lang)

    # -- 候选检索 ---------------------------------------------------------
    def skim(self, *, span: dict[str, float], cue: str, max_candidates: int = 5,
             lang: str = "zh") -> PortResult:
        duration = max(float(span.get("t_end") or 0.0), 0.0)
        return skim_tool.build(self.index, video_id=self.video_id, duration_s=duration,
                               span=span, cue=cue, max_candidates=max_candidates,
                               lang=lang or self.lang)

    # -- 像素取样 ---------------------------------------------------------
    def scan(self, *, span: dict[str, float], frames: int, fps: float,
             lang: str = "zh") -> PortResult:
        return scan_tool.build(self.path, span=span, frames=frames, fps=fps,
                               lang=lang or self.lang, describer=self.describer,
                               question=self.question)

    def focus(self, *, span: dict[str, float], frames: int, fps: float,
              roi: dict[str, float] | None, question: str, lang: str = "zh") -> PortResult:
        return focus_tool.build(self.path, span=span, frames=frames, fps=fps, roi=roi,
                                question=question or self.question,
                                lang=lang or self.lang, describer=self.describer)

    # -- 尚未接入 ---------------------------------------------------------
    def _todo(self, name: str, zh: str, en: str, *, source_kind: str = "measure") -> PortResult:
        return PortResult.unavailable("unavailable", zh=zh, en=en,
                                      lang=self.lang, source_kind=source_kind)

    def track(self, *, span: dict[str, float], entity_id: str = "",
              classes: list[str] | None = None, lang: str = "zh") -> PortResult:
        return self._todo("track",
                          "跨镜头实体跟踪尚未接入（Phase C 后续）；不得用单帧检测冒充",
                          "cross-shot entity tracking is not wired yet; single-frame detection "
                          "must not stand in")

    def measure(self, *, span: dict[str, float], metric: str = "gap",
                entities: list[str] | None = None, lang: str = "zh") -> PortResult:
        return self._todo("measure",
                          "测量端口尚未选定实现（仓库现有两套，需先收敛为一套）",
                          "the measurement port has no single implementation yet "
                          "(two exist in the repo and must be reconciled first)")

    def read_text(self, *, span: dict[str, float], frames: list[int] | None = None,
                  roi: dict[str, float] | None = None, lang: str = "zh") -> PortResult:
        return self._todo("read_text", "OCR 未接到勘查循环（既有 read_frame_text 需模型档案）",
                          "OCR is not wired into the loop yet (it needs a vision profile)",
                          source_kind="ocr")

    def search_speech(self, *, span: dict[str, float], query: str = "", max_hits: int = 5,
                      lang: str = "zh") -> PortResult:
        return self._todo("search_speech", "本版本未接入音频，无法检索语音",
                          "no audio pipeline in this version", source_kind="speech")

    def revisit(self, *, span: dict[str, float], note: str = "",
                previous_observation_id: str = "", lang: str = "zh") -> PortResult:
        return self.scan(span=span, frames=8, fps=0.0, lang=lang)

    def ascend(self, *, from_span: dict[str, float], parent_span: dict[str, float],
               reason_code: str = "", lang: str = "zh") -> PortResult:
        # 回粗本身不产生证据：它只是把可选空间放大，并把父窗口标成"已索引"。
        return PortResult(
            ok=True, lang=self.lang, source_kind="catalog", source_ref="ascend",
            summary=("回到父窗口重新选路（不新增证据，只扩大可选空间）"
                     if lang != "en" else "Ascended to the parent span (no new evidence)"),
            fields={"from": [float(from_span.get("t_start") or 0.0),
                             float(from_span.get("t_end") or 0.0)],
                    "parent": [float(parent_span.get("t_start") or 0.0),
                               float(parent_span.get("t_end") or 0.0)],
                    "reason_code": reason_code, "interpreted": False},
            coverage_delta={"indexed": [{"t_start": float(parent_span.get("t_start") or 0.0),
                                         "t_end": float(parent_span.get("t_end") or 0.0),
                                         "source": "ascend"}]},
        )

    def review(self, *, finding_id: str = "", evidence_ids: list[str] | None = None,
               question: str = "", lang: str = "zh") -> PortResult:
        return self._todo("review", "复核员角色尚未接入模型（Phase D）；当前只能自检",
                          "the verifier role is not wired to a model yet (Phase D)",
                          source_kind="vision")


__all__ = ["RealPorts"]
