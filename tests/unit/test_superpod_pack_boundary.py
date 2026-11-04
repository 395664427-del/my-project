"""场景包边界 lint：执行面不得出现领域词/阈值（宪法 VII / FR-063）。"""

from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SUPERPOD = REPO / "src" / "panoptes" / "agent" / "superpod"

#: 领域词只允许出现在 scenario/packs/；执行面出现即失败。
DOMAIN_WORDS = (
    "车辆", "行人", "碰撞", "追尾", "逆行", "抛洒物", "列车", "道口", "隔离墩",
    "vehicle", "pedestrian", "collision", "rear-end", "wrong-way", "train", "railway",
)


def test_execution_layer_has_no_domain_words():
    offenders = []
    for path in sorted(SUPERPOD.rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        for word in DOMAIN_WORDS:
            if word in text:
                offenders.append(f"{path.relative_to(REPO)}: {word}")
    assert not offenders, "领域词必须放 scenario/packs/：" + "; ".join(offenders)


def test_prompts_live_in_scenario_pack():
    from panoptes.scenario.packs import superpod_prompts

    prompts = superpod_prompts.prompts_for("generic")
    assert prompts["window_zh"] and prompts["window_en"]
    assert prompts["frame_zh"] and prompts["frame_en"]
    traffic = superpod_prompts.prompts_for("traffic")
    assert traffic["sub_question"] != prompts["sub_question"]


def test_generic_sub_question_is_counterfactual():
    """反事实式提问：先写“什么都没发生”的预期，再只报不符之处。

    这条锁住 VSS freeze-test 的通用形态，防止被改回“有没有值得确认的变化”这种
    开放式问句（模型会自由发挥，见 docs/general-video-agent/11）。
    """
    from panoptes.scenario.packs import superpod_prompts

    q = superpod_prompts.prompts_for("generic")["sub_question"]
    assert "什么都没发生" in q
    assert "三件事" in q
    assert "未见异常" in q
