from panoptes.agent.reasoning.answer_gate import apply_answer_gate


def test_partial_coverage_cannot_publish_refutation() -> None:
    answer = {
        "text": {"zh": "没有发生", "en": "It did not happen"},
        "interpretation": {"premise_status": "refuted"},
    }
    gated = apply_answer_gate(answer, evidence_sufficient=False, negation_eligible=False)
    assert gated["interpretation"]["premise_status"] == "unknown"
    assert gated["evidence_status"] == "insufficient"
    assert "没有发生" not in gated["text"]["zh"]
    assert "无法确定" in gated["text"]["zh"]


def test_inference_is_not_promoted_to_observation() -> None:
    answer = {"text": {"zh": "推测是上下客", "en": "Possibly passenger pickup"},
              "statements": [{"mode": "inferred", "citation_ids": []}]}
    gated = apply_answer_gate(answer, evidence_sufficient=True, negation_eligible=True)
    assert gated["statements"][0]["mode"] == "inferred"
    assert gated["statements"][0]["review_status"] == "pending"
