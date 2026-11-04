"""列车在场裁决判据（铁路场景包资产，宪法 VII）。

为什么在这里而不在 `agent/zone_adjudication.py`：判据天然带领域词（列车、股道、
轮对、雨棚），按宪法 VII 只能住在 `scenario/packs/`；平台侧只提供渲染器
（`prompts/criteria.py`）与三态解析（`agent/verdict.py`）。

判据来源：VSS alert verification 的三段式（正例清单 + 反例清单 + 反事实检验），
**不是**"画面里有没有火车"这种开放问句——开放问句下模型会自由发挥，
连"铁轨上只有行人和道砟"都能答成"能判断有车"。

现场教训（2026-11-04 真实网关）：反事实问句必须写成"涂黑后**还看得到车体吗**"，
不能写"你还能判断有车吗"——后者会被读成"能判断（没有车）"。
"""

from __future__ import annotations

from dataclasses import replace

from ...prompts.criteria import Criterion, VerdictCriteria, build_criteria_prompt

TRAIN_CRITERIA = VerdictCriteria(
    criteria_id="rail.train_presence",
    version="2.0",
    subject_zh="列车",
    subject_en="train",
    field="train_present",
    tier="verdict",
    intro="这是铁路站台/轨道监控的单帧画面。判断画面中是否有列车在场。",
    positive=(
        Criterion(
            "P1",
            "存在沿轨道方向延伸的长条车体，长度 ≥ 3 个成人身高",
            "a long body extends along the track, at least 3 adult-heights long",
        ),
        Criterion(
            "P2",
            "车体下缘与钢轨接触的位置可见轮对/转向架阴影",
            "wheelset/bogie shadows are visible where the body meets the rails",
        ),
        Criterion(
            "P3",
            "车体横向宽度 ≥ 画面宽度的 30%，且不垂直于轨道方向",
            "the body spans at least 30% of the frame width and is not perpendicular to the track",
        ),
    ),
    negative=(
        Criterion(
            "N1",
            "长条暗带是站台雨棚/立柱的投影，边缘走向与轨道不一致",
            "the dark band is a canopy/pillar shadow whose edge does not follow the track",
        ),
        Criterion(
            "N2",
            "只有车灯、反光点或玻璃反光，没有可辨认的车体",
            "only headlights, specular highlights or glass glare are visible, no recognisable body",
        ),
        Criterion(
            "N3",
            "是停在轨道外侧的公路车辆、工程车或设备",
            "the object is a road vehicle, works vehicle or equipment parked outside the track",
        ),
        Criterion(
            "N4",
            "站台立柱、行人或设备大面积遮挡轨道带，看不到接触区",
            "pillars, pedestrians or equipment largely occlude the track band, no contact area visible",
        ),
    ),
    counterfactual="把画面 y=60%–90% 的轨道带涂黑后，画面里还看得到“列车车体”吗？",
    counterfactual_en=(
        "If the track band (y=60%–90%) were blacked out, would a train body still be visible?"
    ),
    counterfactual_no="看不到（车体跟着消失）→ 证据确实在轨道带上，按 P1–P3 正常判。",
    counterfactual_no_en=(
        "Not visible (body disappears with the band) → evidence is on the track band; "
        "judge normally by P1–P3."
    ),
    counterfactual_yes=(
        "仍看得到 → 说明你指的不是轨道上的车体（多半是背景建筑/雨棚/车灯），"
        "按 N1 或 N3 处理，并说明你看到的到底是什么。"
    ),
    counterfactual_yes_en=(
        "Still visible → what you refer to is not a body on the track (likely a background "
        "building, canopy or headlight); treat as N1/N3 and state what you actually saw."
    ),
    quote_hint="你据以判断的一处可见特征（≤30 字）",
    quote_hint_en="one visible feature supporting your verdict (≤30 chars)",
)


def build_prompt() -> str:
    """渲染当前版本的列车在场裁决提示词。"""
    return build_criteria_prompt(TRAIN_CRITERIA).text


def build_gate_criteria() -> VerdictCriteria:
    """闸门档变体：同一组判据，但只要一个判定，不要 JSON（FR-008 / SC-005）。"""
    return replace(TRAIN_CRITERIA, tier="gate", with_confidence=False)
