"""P6 报告措辞红线的回归测试。

2026-11-02 长视频任务（455.6s，15 起事件）在 P6 被判"措辞越界"而整体失败，
实际触发句是局限说明：「单方事故由**轨迹运动学**判定（…）；像素证据能证明
车辆发生剧烈失控，但不能精确指认撞到的是哪一段护栏/固定物，接触部位与责任
仍需人工复核。」——旧正则 `判定.*责任` 把这句话误判成"判责"。

红线本身的语义不变：真正的判责表述必须继续被拦。
"""

from __future__ import annotations

import pytest

from panoptes.pipeline import p6_report


LIMITATION_LINE = (
    "⚠️ 单方事故由**轨迹运动学**判定（航向突变/横向位移/姿态翻转/速度骤降）；"
    "像素证据能证明车辆发生剧烈失控，但不能精确指认撞到的是哪一段护栏/固定物，"
    "接触部位与责任仍需人工复核。"
)


def test_limitation_sentence_is_not_a_redline_violation() -> None:
    assert p6_report.check_redline(LIMITATION_LINE) == []


@pytest.mark.parametrize("text", [
    "经判定责任为司机一方。",
    "判定责任归属甲方，赔偿由乙方承担。",
    "判定，责任在驾驶员。",
])
def test_actual_fault_determination_still_blocked(text: str) -> None:
    assert p6_report.check_redline(text) != []


@pytest.mark.parametrize("text", [
    "司机负全部责任。",
    "该车全责。",
    "本报告不做责任认定，仅建议人工复核。",
    "不构成任何责任认定。",
])
def test_classic_redlines_still_blocked(text: str) -> None:
    violations = p6_report.check_redline(text)
    # 判责句式要拦；带否定词的声明（不做/不构成）必须放行
    if text.startswith(("本报告", "不构成")):
        assert violations == []
    else:
        assert violations != []
