"""证据三元组（033 T116 / FR-095）：投影、闸门与旧格式边界。

重点不是"字段存在"，而是**每一条该拦的都被拦住、每一条诚实降级的都不被误伤**：

- 进正文的结论缺帧区间 / 测量 / 原话 → 拒，且错误码点名缺哪项；
- `not_applicable` 必须带双语理由，否则"不涉及测量"就成了万能挡箭牌；
- 否定性结论要覆盖声明，披露类不强制原话（否则会逼出"假装看过"）；
- 旧格式 claim 一律不得进入新正文，`revise` 也不能把它洗白。
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from panoptes.agent.loop import claims as claims_mod
from panoptes.agent.loop import transitions as tr
from panoptes.agent.loop import triplet
from panoptes.agent.loop.state import InvestigationState

DURATION = 120.0
REPO = Path(__file__).resolve().parents[2]


def _running() -> InvestigationState:
    return InvestigationState.new(question="有没有值得看的事", lang="zh", video_id="v1",
                                  duration_s=DURATION, fps_measured=10.0
                                  ).start(first_op="catalog", coverage_ratio=1.0)


def _pointer(t0: float = 10.0, t1: float = 16.0, start: int = 100, end: int = 160) -> dict:
    return {"t_start": t0, "t_end": t1, "observation_id": "obs_1",
            "source": {"kind": "vision", "ref": "focus"},
            "frame_range": {"start": start, "end": end}}


def _measure_obs() -> dict:
    return {
        "observation_id": "obs_m",
        "op": "measure",
        "span": {"t_start": 10.0, "t_end": 16.0},
        "frames": {"start": 100, "end": 160, "count": 12, "fps": 2.0},
        "source": {"kind": "measure", "ref": "gap_scan.v1"},
        "payload": {"quotes": [],
                    "fields": {"value": 0.0, "unit": "px", "method": "gap_scan.v1",
                               "validity": "valid", "reason": "", "reason_en": ""}},
        "degraded": None,
    }


def _vision_obs(quotes: list[str]) -> dict:
    return {
        "observation_id": "obs_v",
        "op": "focus",
        "span": {"t_start": 10.0, "t_end": 16.0},
        "frames": {"start": 100, "end": 160, "count": 48, "fps": 8.0},
        "source": {"kind": "vision", "ref": "focus"},
        "payload": {"quotes": [{"text": q, "lang": "zh"} for q in quotes],
                    "fields": {"summary_zh": "一人倒地", "summary_en": "one person fell",
                               "interpreted": True}},
        "degraded": None,
    }


# ---------------------------------------------------------------------------
# 投影：从证据/观测取，不自己算
# ---------------------------------------------------------------------------

def test_frames_are_union_of_pointer_ranges() -> None:
    frames = triplet.frames_of([_pointer(10.0, 12.0, 100, 120),
                                _pointer(14.0, 16.0, 140, 160)])
    assert frames == {"start": 100, "end": 160}


def test_frames_are_empty_without_frame_range_not_zero() -> None:
    assert triplet.frames_of([{"observation_id": "obs_x"}]) == {}


def test_measurement_projected_from_measure_observation() -> None:
    measurement = triplet.measurement_of(_measure_obs())
    assert measurement is not None
    assert measurement["value"] == 0.0
    assert measurement["method"] == "gap_scan.v1"
    assert measurement["validity"] == "valid"


def test_measurement_for_picks_overlapping_measurement() -> None:
    picked = triplet.measurement_for([_vision_obs(["a"]), _measure_obs()], 10.0, 16.0)
    assert picked is not None and picked["validity"] == "valid"
    assert triplet.measurement_for([_vision_obs(["a"])], 10.0, 16.0) is None


def test_model_quotes_and_coverage_read_from_observation() -> None:
    quotes = triplet.model_quotes_of(_vision_obs(["画面左侧一人倒地"]))
    assert quotes == ["画面左侧一人倒地"]
    coverage = triplet.coverage_of(_vision_obs(["x"]))
    assert coverage["scope"] == "inspected" and coverage["fps"] == 8.0
    sampled = dict(_vision_obs(["x"]))
    sampled["op"] = "scan"
    assert triplet.coverage_of(sampled)["scope"] == "sampled"


# ---------------------------------------------------------------------------
# 闸门：答不出来就别答
# ---------------------------------------------------------------------------

def test_conclusion_with_full_triplet_passes_answer() -> None:
    claim = tr.build_claim(statement_zh="12:41 一人倒地", statement_en="one person fell at 12:41",
                           t_start=10.0, t_end=16.0, evidence=[_pointer()],
                           measurement=triplet.not_applicable("本条不涉及测量", "no measurement here"),
                           model_quotes=["画面左侧一人倒地"])
    payload = tr.answer(_running(), claims=[claim], decision="finish")
    assert payload["claims"][0]["frames"] == {"start": 100, "end": 160}


def test_answer_rejects_missing_model_quotes() -> None:
    claim = tr.build_claim(statement_zh="有人倒地", statement_en="someone fell",
                           t_start=10.0, t_end=16.0, evidence=[_pointer()],
                           measurement=triplet.not_applicable("不涉及测量", "no measurement"))
    with pytest.raises(ValueError, match="evidence_triplet_missing: model_quotes"):
        tr.answer(_running(), claims=[claim], decision="finish")


def test_answer_rejects_missing_measurement() -> None:
    claim = tr.build_claim(statement_zh="有人倒地", statement_en="someone fell",
                           t_start=10.0, t_end=16.0, evidence=[_pointer()],
                           model_quotes=["一人倒地"])
    with pytest.raises(ValueError, match="evidence_triplet_missing: measurement"):
        tr.answer(_running(), claims=[claim], decision="finish")


def test_not_applicable_requires_bilingual_reason() -> None:
    claim = tr.build_claim(statement_zh="有人倒地", statement_en="someone fell",
                           t_start=10.0, t_end=16.0, evidence=[_pointer()],
                           measurement={"value": None, "unit": "", "method": "not_applicable",
                                        "validity": "not_applicable", "reason_zh": "不涉及"},
                           model_quotes=["一人倒地"])
    with pytest.raises(ValueError, match="measurement.reason_en"):
        tr.answer(_running(), claims=[claim], decision="finish")


def test_negative_claim_requires_coverage_declaration() -> None:
    claim = tr.build_claim(statement_zh="未发现异常", statement_en="nothing found",
                           t_start=0.0, t_end=DURATION, evidence=[_pointer(0.0, DURATION, 0, 1200)],
                           kind="no_anomaly",
                           measurement=triplet.not_applicable("否定结论不涉及测量",
                                                              "a negative claim carries no measurement"))
    assert "coverage" in triplet.missing(claim)
    assert triplet.missing({**claim, "coverage": {"scope": "sampled", "frames": 12,
                                                  "span_s": DURATION, "fps": 0.1}}) == []


def test_disclosure_claim_does_not_need_model_quotes() -> None:
    claim = tr.build_claim(statement_zh="已取样 12 帧，未做语义解读",
                           statement_en="sampled 12 frames; nothing interpreted",
                           t_start=10.0, t_end=16.0, evidence=[_pointer()],
                           kind="unobserved_candidate")
    assert triplet.missing(claim) == []
    tr.answer(_running(), claims=[claim], decision="finish")


# ---------------------------------------------------------------------------
# 旧格式：不许回流，也不许被 revise 洗白
# ---------------------------------------------------------------------------

def test_legacy_claim_is_rejected_from_new_body() -> None:
    legacy = {"claim_id": "fnd_old", "kind": "conclusion",
              "statement_zh": "旧结论", "statement_en": "old claim",
              "t_start": 0.0, "t_end": 1.0, "status": "unreviewed",
              "evidence": [_pointer(0.0, 1.0, 0, 10)]}
    assert triplet.is_legacy(legacy)
    with pytest.raises(ValueError, match="legacy_claim_not_emittable"):
        tr.answer(_running(), claims=[legacy], decision="finish")
    # 回放/重渲染读取历史时显式放行，不伪造三元组。
    payload = tr.answer(_running(), claims=[legacy], decision="finish", allow_legacy=True)
    assert payload["claims"][0]["legacy"] is True


def test_revise_of_legacy_claim_stays_legacy_unless_triplet_given() -> None:
    legacy = {"claim_id": "fnd_old", "kind": "conclusion",
              "statement_zh": "旧结论", "statement_en": "old claim",
              "t_start": 0.0, "t_end": 1.0, "status": "unreviewed",
              "evidence": [_pointer(0.0, 1.0, 0, 10)]}
    revised = claims_mod.revise(legacy, statement_zh="改判", statement_en="revised",
                                t_start=0.0, t_end=1.0, evidence=[_pointer(0.0, 1.0, 0, 10)])
    assert revised["claim"]["legacy"] is True
    upgraded = claims_mod.revise(
        legacy, statement_zh="改判", statement_en="revised",
        t_start=0.0, t_end=1.0, evidence=[_pointer(0.0, 1.0, 0, 10)],
        measurement=triplet.not_applicable("复核后确认不涉及测量",
                                           "confirmed after review: no measurement"),
        model_quotes=["复核员原话"])
    assert upgraded["claim"].get("legacy") is not True
    assert triplet.missing(upgraded["claim"]) == []


def test_long_statement_is_clipped_and_original_quote_kept() -> None:
    """真实模型会写上千字（T122 实测 safety-01 / cross-02）：契约上限 1000，
    截断必须显式标注，完整原话留在 model_quotes 里。"""
    long_text = "画面里有很多人在走动，" * 200
    claim = tr.build_claim(statement_zh=long_text, statement_en=long_text,
                           t_start=0.0, t_end=7.0, evidence=[_pointer(0.0, 7.0, 0, 175)],
                           measurement=triplet.not_applicable("不涉及测量", "no measurement"),
                           model_quotes=[long_text])
    assert len(claim["statement_zh"]) <= 1000 and len(claim["statement_en"]) <= 1000
    assert "截断" in claim["statement_zh"]
    assert claim["model_quotes"][0] == long_text
    triplet.validate(claim)


# ---------------------------------------------------------------------------
# 契约：两份 schema 必须同形
# ---------------------------------------------------------------------------

def _schema() -> dict:
    runtime = REPO / "src/panoptes/agent/loop/schemas/answer.schema.json"
    design = REPO / "specs/032-analyst-agent-core/contracts/answer.schema.json"
    assert hashlib.sha256(runtime.read_bytes()).hexdigest() == \
        hashlib.sha256(design.read_bytes()).hexdigest()
    return json.loads(runtime.read_text(encoding="utf-8"))


def _validate_claim(claim: dict) -> None:
    import jsonschema

    schema = _schema()
    wrapper = {"$schema": "https://json-schema.org/draft/2020-12/schema",
               "$ref": "#/$defs/claim", "$defs": schema["$defs"]}
    jsonschema.Draft202012Validator(wrapper).validate(claim)


def _full_claim(**overrides) -> dict:
    claim = {
        "claim_id": "fnd_full", "kind": "conclusion",
        "statement_zh": "一人倒地", "statement_en": "one person fell",
        "t_start": 10.0, "t_end": 16.0, "status": "unreviewed",
        "evidence": [_pointer()],
        "frames": {"start": 100, "end": 160},
        "measurement": triplet.not_applicable("不涉及测量", "no measurement"),
        "model_quotes": ["画面左侧一人倒地"],
    }
    claim.update(overrides)
    return claim


def test_schema_copies_are_identical_and_declare_triplet() -> None:
    claim = _schema()["$defs"]["claim"]
    for key in ("frames", "measurement", "model_quotes", "coverage", "legacy"):
        assert key in claim["properties"], key
    assert claim["allOf"], "条件必填必须写进契约，不能只靠运行时闸门"


def test_schema_requires_triplet_for_body_claims() -> None:
    import jsonschema

    _validate_claim(_full_claim())
    without_frames = _full_claim()
    without_frames.pop("frames")
    with pytest.raises(jsonschema.ValidationError):
        _validate_claim(without_frames)
    without_quotes = _full_claim()
    without_quotes.pop("model_quotes")
    with pytest.raises(jsonschema.ValidationError):
        _validate_claim(without_quotes)


def test_schema_requires_coverage_only_for_negative_claims() -> None:
    import jsonschema

    negative = _full_claim(kind="no_anomaly", model_quotes=[])
    negative.pop("model_quotes")
    with pytest.raises(jsonschema.ValidationError):
        _validate_claim(negative)
    negative["coverage"] = {"scope": "sampled", "fps": 0.1, "frames": 12,
                            "span_s": DURATION}
    _validate_claim(negative)


def test_schema_exempts_legacy_claims() -> None:
    legacy = {"claim_id": "fnd_old", "kind": "conclusion",
              "statement_zh": "旧结论", "statement_en": "old claim",
              "t_start": 0.0, "t_end": 1.0, "status": "unreviewed",
              "evidence": [_pointer(0.0, 1.0, 0, 10)], "legacy": True}
    _validate_claim(legacy)
