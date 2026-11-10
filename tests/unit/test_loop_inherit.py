"""T056/T057：继承投影与区间级失效（033 FR-053..058，作业/CLI 侧）。

只测**机制与口径**，不测"模型接续后更聪明"（那要真实网关与多轮评测）：

1. 投影清单齐全，且**不继承**推理链 / 预算用量 / 成本账 / 足迹；
2. 指纹不允许继承时**整份拒绝**，原因双语且可审计；
3. 指纹单项变化做**区间级**判定：内容作废、索引回未看、时基降疑似、
   模型/提示词只标旧档位（FR-055/056），并列出可复用区间；
4. `resume_projection` 组合"读账本 → 比指纹 → 投影/拒绝"，租户隔离与空会话都要挡住。
"""

from __future__ import annotations

import pytest

from panoptes.agent.loop import cost as cost_mod
from panoptes.agent.loop import coverage as coverage_mod
from panoptes.agent.loop import fingerprint as fp
from panoptes.agent.loop import inherit
from panoptes.agent.loop import store as investigation_store
from panoptes.agent.loop.state import InvestigationState
from panoptes.platform.config import PlatformSettings
from panoptes.platform.db import Database

DURATION = 10.0
VIDEO = {"id": "v1", "duration_s": DURATION, "fps": 25.0, "sha256": "abc123"}
_UNSET = object()  # 区分"用默认指纹"与"显式无指纹"


def _cur(**overrides) -> dict:
    base = fp.build(video=VIDEO, has_index=True, model="fast@1")
    base.update(overrides)
    return base


def _coverage() -> dict:
    """细看 0–3s、测量 3–4s、失败 5–6s；未看 4–5s 与 6–10s（共 5s）。"""
    cov = coverage_mod.empty(DURATION)
    return coverage_mod.merge(cov, {
        "inspected": [{"t_start": 0.0, "t_end": 3.0, "precision": "fine"}],
        "measured": [{"t_start": 3.0, "t_end": 4.0, "metric": "gap",
                      "method": "gap_scan.v1", "validity": "valid"}],
        "failed": [{"t_start": 5.0, "t_end": 6.0, "reason_code": "timeout"}],
    })


def _prev(*, fingerprint: dict | None | object = _UNSET,
          with_products: bool = True) -> InvestigationState:
    state = InvestigationState.new(question="上一轮问题", lang="zh", video_id="v1",
                                   duration_s=DURATION, fps_measured=25.0)
    patch = {"fingerprint": _cur() if fingerprint is _UNSET else fingerprint,
             "coverage": _coverage()}
    if with_products:
        patch.update({
            "observations": [{"observation_id": "obs_1", "op": "focus"}],
            "findings": [{"finding_id": "f1"}],
            "falsified": [{"hypothesis": "h1", "evidence": ["obs_1"]}],
            "open_questions": [InvestigationState.sub_question("车往哪走了")],
            "visited": [{"visited_id": "vis_1", "op": "focus",
                         "t_start": 0.0, "t_end": 3.0, "purpose": "explore"}],
        })
    state = state.evolve(**patch)
    if with_products:
        state = state.add_step(phase="decide", op="catalog", decision="accepted")
        state = state.add_step(phase="execute", op="focus", decision="accepted")
        state = state.record_cost(cost_mod.new_entry(
            role="vision", input_tokens=10, output_tokens=2, wall_ms=100.0))
    return state


def _spans() -> list:
    return [{"t_start": 0.0, "t_end": 3.0, "span_id": "s1"}, (5.0, 6.0)]


@pytest.fixture()
def db(tmp_path) -> Database:
    return Database(tmp_path / "inherit.db")


def _save(db: Database, state: InvestigationState, *, conversation_id: str = "c1",
          tenant_id: str = "t1", user_id: str = "u1") -> None:
    investigation_store.save(db, state, tenant_id=tenant_id, user_id=user_id,
                             conversation_id=conversation_id)


# ---------------------------------------------------------------------------
# 继承投影
# ---------------------------------------------------------------------------
def test_projection_carries_the_complete_inventory() -> None:
    prev = _prev()
    projection = inherit.project_inherited(
        prev, question="它往哪走了", lang="zh", video=VIDEO,
        settings=PlatformSettings(), conversation_id="c1")
    state, meta = projection  # 支持拆包

    assert state.investigation_id != prev.investigation_id
    assert state.raw["question"]["text"] == "它往哪走了"
    assert state.raw["scope"]["conversation_id"] == "c1"
    assert state.raw["inherited_from"] == prev.investigation_id
    assert state.raw["fingerprint"] == _cur()

    # 投影清单：覆盖 / 观察 / 结论 / 被否证假设 / 待回看 / 未看 / 指纹
    inherited = {item["field"]: item for item in meta["inherited"]}
    assert list(inherited) == list(inherit.INHERITED_FIELDS)
    assert inherited["observations"]["count"] == 1
    assert inherited["findings"]["count"] == 1
    assert inherited["falsified"]["count"] == 1
    assert inherited["open_questions"]["count"] == 1
    assert inherited["coverage"]["detail"]["ratio"] == pytest.approx(0.5)
    assert inherited["revisit"]["count"] == 2          # 1 个失败段 + 1 个未回答子问题
    assert inherited["unwatched"]["count"] == 2
    assert inherited["unwatched"]["detail"]["total_s"] == pytest.approx(5.0)
    assert inherited["fingerprint"]["present"] is True

    assert state.raw["coverage"] == prev.raw["coverage"]
    assert state.raw["observations"] == prev.raw["observations"]
    assert state.raw["findings"] == prev.raw["findings"]
    assert state.raw["falsified"] == prev.raw["falsified"]
    assert state.raw["open_questions"] == prev.raw["open_questions"]
    assert meta["status"] == "projected"
    assert meta["summary_zh"] and meta["summary_en"]
    assert "继承" in meta["summary_zh"] and "inherited" in meta["summary_en"]


def test_projection_does_not_inherit_budget_reasoning_or_cost() -> None:
    prev = _prev()
    assert prev.budget["dims"]["tokens"]["used"] == pytest.approx(12.0)
    assert len(prev.steps) == 2 and len(prev.cost_entries) == 1 and len(prev.visited) == 1

    projection = inherit.project_inherited(
        prev, question="新问题", lang="zh", video=VIDEO,
        settings=PlatformSettings(), conversation_id="c1")
    state, meta = projection

    assert state.steps == []
    assert state.cost_entries == []
    assert state.visited == []
    assert state.status == "created"
    for axis in ("tokens", "wall_s", "cpu_s", "frames"):
        assert state.budget["dims"][axis]["used"] == pytest.approx(0.0), axis
    assert state.budget["preset"] == prev.budget["preset"]

    dropped = {item["field"]: item for item in meta["dropped"]}
    for field in ("steps", "budget", "cost_entries", "visited", "status",
                  "entities", "free_signal_passed", "role"):
        assert field in dropped, field
        assert dropped[field]["reason_zh"] and dropped[field]["reason_en"]
    assert dropped["steps"]["count"] == 2
    assert dropped["budget"]["reason_code"] == "budget_usage_not_inherited"
    assert any(item["reason_code"] == "reasoning_chain" for item in meta["dropped"])


def test_projection_marks_revisit_and_unwatched_in_both_languages() -> None:
    project = inherit.project_inherited(
        _prev(), question="接着看", lang="en", video=VIDEO,
        settings=PlatformSettings(), conversation_id="c1")
    meta = project.meta

    assert meta["revisit"]["failed_spans"] == [
        {"t_start": 5.0, "t_end": 6.0, "reason_code": "timeout"}
    ]
    assert len(meta["revisit"]["open_questions"]) == 1
    assert "待回看" in meta["revisit"]["note_zh"]
    assert "revisit" in meta["revisit"]["note_en"]

    assert meta["unwatched"]["spans"] == [
        {"t_start": 4.0, "t_end": 5.0}, {"t_start": 6.0, "t_end": 10.0}
    ]
    assert meta["unwatched"]["total_s"] == pytest.approx(5.0)
    assert "没看" in meta["unwatched"]["note_zh"]
    assert "unwatched" in meta["unwatched"]["note_en"]
    assert meta["question"]["lang"] == "en"


def test_revisit_only_counts_open_questions() -> None:
    prev = _prev().evolve(open_questions=[
        InvestigationState.sub_question("还没看的事"),
        {"sub_question_id": "subq_done", "question_zh": "已回答",
         "question_en": "answered", "status": "answered", "answered_by_claim_ids": []},
    ])
    meta = inherit.project_inherited(
        prev, question="继续", lang="zh", video=VIDEO,
        settings=PlatformSettings(), conversation_id="c1").meta

    # 状态里保留整份子问题（含历史状态），待回看只算 open 的
    assert meta["inherited"][4]["field"] == "open_questions"
    assert meta["inherited"][4]["count"] == 2
    assert len(meta["revisit"]["open_questions"]) == 1
    assert meta["revisit"]["open_questions"][0]["status"] == "open"
    assert meta["inherited"][5]["count"] == 2   # 1 个失败段 + 1 个 open 子问题


def test_projection_falls_back_to_previous_question_when_empty() -> None:
    meta = inherit.project_inherited(
        _prev(), question="   ", lang="", video=VIDEO,
        settings=PlatformSettings(), conversation_id="c1").meta
    assert meta["question"]["fallback_used"] is True
    assert meta["question"]["text"] == "上一轮问题"
    assert meta["question"]["lang"] == "zh"
    assert meta["preconditions_zh"] and meta["preconditions_en"]


def test_projection_accepts_dict_state() -> None:
    prev = _prev()
    projection = inherit.project_inherited(
        prev.to_dict(), question="再问", lang="zh", video=VIDEO,
        settings=PlatformSettings(), conversation_id="c1")
    assert isinstance(projection.state, InvestigationState)
    assert projection.state.raw["inherited_from"] == prev.investigation_id


def test_projection_rejects_duration_or_video_mismatch() -> None:
    prev = _prev()
    with pytest.raises(ValueError, match="duration_mismatch"):
        inherit.project_inherited(prev, question="q", lang="zh",
                                  video={**VIDEO, "duration_s": DURATION + 1},
                                  settings=PlatformSettings(), conversation_id="c1")
    with pytest.raises(ValueError, match="video_id_mismatch"):
        inherit.project_inherited(prev, question="q", lang="zh",
                                  video={**VIDEO, "id": "v2"},
                                  settings=PlatformSettings(), conversation_id="c1")


def test_projection_keeps_old_fingerprint_verbatim() -> None:
    prev = _prev()
    state = inherit.project_inherited(
        prev, question="q", lang="zh", video=VIDEO,
        settings=PlatformSettings(), conversation_id="c1").state
    assert state.raw["fingerprint"] == prev.raw["fingerprint"]
    assert state.raw["fingerprint"] is not prev.raw["fingerprint"]  # 深拷贝，不共享可变对象


# ---------------------------------------------------------------------------
# 区间级失效
# ---------------------------------------------------------------------------
def test_interval_match_lists_reusable_spans() -> None:
    report = inherit.interval_invalidation(_cur(), _cur(), spans=_spans())
    assert report["verdict"] == "match"
    assert report["reason_code"] == "match"
    assert report["spans"] == {"checked": 2, "invalid": 0, "degraded": 0,
                               "labelled": 0, "reusable": 2}
    assert [item["action"] for item in report["reusable"]] == ["reuse", "reuse"]
    assert report["reusable"][0]["span_id"] == "s1"      # 标注字段透传
    assert "指纹一致" in report["declarations_zh"][0]
    assert "reusable" in report["declarations_en"][0]


def test_content_change_invalidates_everything() -> None:
    report = inherit.interval_invalidation(
        _cur(), _cur(content_sha256="other"), spans=_spans())
    assert report["verdict"] == "rebuild_ledger"
    assert report["reason_code"] == "content_changed"
    assert len(report["invalid"]) == 2
    assert {item["action"] for item in report["invalid"]} == {"invalidate"}
    assert report["reusable"] == []
    assert "作废" in report["declarations_zh"][0]
    assert "void" in report["declarations_en"][0] or "rebuilt" in report["declarations_en"][0]


def test_index_change_resets_affected_spans_to_unwatched() -> None:
    report = inherit.interval_invalidation(_cur(), _cur(index="missing"), spans=_spans())
    assert report["verdict"] == "reset_to_unwatched"
    assert report["reason_code"] == "invalidated:index"
    assert [item["reason_codes"] for item in report["invalid"]] == [["index"], ["index"]]
    assert {item["action"] for item in report["invalid"]} == {"reset_to_unwatched"}
    assert "退回未看" in report["invalid"][0]["reason_zh"]
    assert "fall back to unwatched" in report["invalid"][0]["reason_en"]


@pytest.mark.parametrize("item", ["criteria", "tools"])
def test_criteria_and_tools_changes_invalidate_spans(item: str) -> None:
    report = inherit.interval_invalidation(_cur(), _cur(**{item: "changed@2"}), spans=_spans())
    assert report["verdict"] == "invalidate_spans"
    assert item in report["invalidated_items"]
    assert {span["action"] for span in report["invalid"]} == {"invalidate"}
    assert item in report["invalid"][0]["reason_codes"]


def test_timebase_change_degrades_conclusions_to_suspected() -> None:
    report = inherit.interval_invalidation(
        _cur(), _cur(timebase="11.000@25.000"), spans=_spans())
    assert report["verdict"] == "degrade_timebase"
    assert len(report["degraded"]) == 2
    assert {item["action"] for item in report["degraded"]} == {"degrade"}
    assert report["invalid"] == [] and report["reusable"] == []
    assert "疑似" in report["degraded"][0]["reason_zh"]
    assert "suspected" in report["degraded"][0]["reason_en"]


@pytest.mark.parametrize("item,phrase_zh,phrase_en", [
    ("model", "旧档位", "old tier"),
    ("prompt", "旧表述", "old tier"),
])
def test_model_and_prompt_changes_only_label(item: str, phrase_zh: str, phrase_en: str) -> None:
    report = inherit.interval_invalidation(
        _cur(), _cur(**{item: "changed@2"}), spans=_spans())
    assert report["verdict"] == "labelled"
    assert report["invalid"] == [] and report["degraded"] == []
    assert len(report["labelled"]) == 2
    entry = report["labelled"][0]
    assert entry["action"] == "label_only"
    assert entry["reusable"] is True, "只标注旧档位，不降级、仍可复用"
    assert phrase_zh in entry["label_zh"]
    assert phrase_en in entry["label_en"]
    assert phrase_zh in report["declarations_zh"][0]
    assert "不直接降级" in report["declarations_zh"][0]


def test_interval_mixed_index_and_model_keeps_label_note() -> None:
    report = inherit.interval_invalidation(
        _cur(), _cur(index="missing", model="fast@2"), spans=_spans())
    assert report["verdict"] == "reset_to_unwatched"
    assert any("旧档位" in item for item in report["declarations_zh"])
    assert any("old tier" in item for item in report["declarations_en"])


def test_missing_previous_fingerprint_invalidates_all() -> None:
    report = inherit.interval_invalidation(None, _cur(), spans=_spans())
    assert report["verdict"] == "no_fingerprint"
    assert len(report["invalid"]) == 2
    assert "没有指纹" in report["invalid"][0]["reason_zh"]
    assert "no fingerprint" in report["invalid"][0]["reason_en"]


def test_missing_content_hash_degrades_not_matches() -> None:
    report = inherit.interval_invalidation(_cur(), _cur(content_sha256=""), spans=_spans())
    assert report["verdict"] == "degraded_unverified"
    assert report["reason_code"] == "content_unknown"
    assert {item["action"] for item in report["degraded"]} == {"degrade"}
    assert "未能证明同一素材" in report["declarations_zh"][0]
    assert "unproven" in report["declarations_en"][0] or "missing" in report["declarations_en"][0]


def test_unlisted_spans_are_not_judged_and_empty_input_is_explicit() -> None:
    report = inherit.interval_invalidation(_cur(), _cur(index="missing"), spans=[])
    assert report["spans"]["checked"] == 0
    assert report["invalid"] == [] and report["reusable"] == []
    assert any("未传入" in note for note in report["notes_zh"])
    assert any("not passed in" in note for note in report["notes_en"])
    assert any("没有传入区间" in note for note in report["notes_zh"])


def test_span_normalization_and_validation() -> None:
    # t_end < t_start 属于调用错误，必须抛错而不是静默反转
    with pytest.raises(ValueError, match="t_end"):
        inherit.interval_invalidation(_cur(), _cur(), spans=[(3.0, 1.0)])
    with pytest.raises(ValueError, match="non-numeric|不是数字"):
        inherit.interval_invalidation(_cur(), _cur(), spans=[{"t_start": "a", "t_end": 1.0}])
    with pytest.raises(ValueError, match="列表"):
        inherit.interval_invalidation(_cur(), _cur(), spans={"t_start": 0.0, "t_end": 1.0})
    with pytest.raises(ValueError, match="区间|span"):
        inherit.interval_invalidation(_cur(), _cur(), spans=["nope"])

    normalized = inherit.interval_invalidation(
        _cur(), _cur(), spans=[{"t_start": 0.0, "t_end": 1.5, "lane": "inspected"},
                               (2.0, 3.0)])
    assert normalized["spans"]["checked"] == 2
    assert normalized["reusable"][0]["lane"] == "inspected"


# ---------------------------------------------------------------------------
# 作业 / CLI 接续入口
# ---------------------------------------------------------------------------
def test_resume_refuses_missing_conversation(db: Database) -> None:
    result = inherit.resume_projection(
        db, tenant_id="t1", user_id="u1", video_id="v1", conversation_id="")
    assert result.status == "refused"
    assert result.reason_code == "conversation_missing"
    assert result.projection is None and result.state is None
    assert result.reason_zh and result.reason_en and result.reason_zh != result.reason_en


def test_resume_refuses_missing_ledger(db: Database) -> None:
    result = inherit.resume_projection(
        db, tenant_id="t1", user_id="u1", video_id="v1", conversation_id="c1",
        current_fingerprint=_cur())
    assert result.status == "refused"
    assert result.reason_code == "no_previous_ledger"
    assert result.declarations_zh and result.declarations_en


def test_resume_refuses_without_current_fingerprint(db: Database) -> None:
    _save(db, _prev())
    result = inherit.resume_projection(
        db, tenant_id="t1", user_id="u1", video_id="v1", conversation_id="c1")
    assert result.status == "refused"
    assert result.reason_code == "current_fingerprint_missing"
    assert result.previous["investigation_id"]
    assert result.projection is None


def test_resume_refuses_fingerprint_mismatch_with_audit(db: Database) -> None:
    _save(db, _prev())
    result = inherit.resume_projection(
        db, tenant_id="t1", user_id="u1", video_id="v1", conversation_id="c1",
        current_fingerprint=_cur(content_sha256="other"))
    assert result.status == "refused"
    assert result.reason_code == "content_changed"
    assert result.projection is None
    assert result.comparison["invalidated"] == ["content"]
    assert result.previous["investigation_id"]
    assert result.previous["has_fingerprint"] is True
    assert "作废" in result.reason_zh
    assert result.reason_en


def test_resume_refuses_when_previous_ledger_has_no_fingerprint(db: Database) -> None:
    _save(db, _prev(fingerprint=None))
    result = inherit.resume_projection(
        db, tenant_id="t1", user_id="u1", video_id="v1", conversation_id="c1",
        current_fingerprint=_cur())
    assert result.status == "refused"
    assert result.reason_code == "no_fingerprint"
    assert result.previous["has_fingerprint"] is False


def test_resume_inherits_on_match(db: Database) -> None:
    prev = _prev()
    _save(db, prev)
    result = inherit.resume_projection(
        db, tenant_id="t1", user_id="u1", video_id="v1", conversation_id="c1",
        current_fingerprint=_cur(), question="它往哪走了", settings=PlatformSettings())

    assert result.status == "inherited"
    assert result.reason_code == "match"
    assert result.projection is not None and result.state is not None
    assert result.state.investigation_id != prev.investigation_id
    assert result.meta["question"]["text"] == "它往哪走了"
    assert result.meta["inherited"][0]["field"] == "coverage"
    assert result.meta["dropped"][0]["field"] == "steps"
    assert result.fingerprint == _cur()
    assert result.declarations_zh and result.declarations_en
    # 上一轮 fixture 状态是 created（未收尾），接续声明必须如实写出来
    assert any("未收尾" in item for item in result.declarations_zh)
    assert any("unfinished" in item for item in result.declarations_en)
    # 接续结果是一份新账：预算与推理链都不带
    assert result.state.steps == []
    assert result.state.budget["dims"]["tokens"]["used"] == pytest.approx(0.0)


def test_resume_degraded_model_is_inherited_with_labels(db: Database) -> None:
    _save(db, _prev())
    result = inherit.resume_projection(
        db, tenant_id="t1", user_id="u1", video_id="v1", conversation_id="c1",
        current_fingerprint=_cur(model="fast@2"), settings=PlatformSettings())
    assert result.status == "inherited_with_labels"
    assert result.reason_code == "degraded:model"
    assert result.projection is not None
    assert any("旧档位" in item for item in result.declarations_zh)
    assert any("old tier" in item for item in result.declarations_en)
    assert result.comparison["degraded"] == ["model"]


def test_resume_is_tenant_and_user_scoped(db: Database) -> None:
    _save(db, _prev(), tenant_id="t1", user_id="u1")
    for tenant, user in (("t2", "u1"), ("t1", "u2")):
        result = inherit.resume_projection(
            db, tenant_id=tenant, user_id=user, video_id="v1", conversation_id="c1",
            current_fingerprint=_cur())
        assert result.status == "refused"
        assert result.reason_code == "no_previous_ledger", (tenant, user)


def test_resume_rejects_projection_errors_as_refused(db: Database) -> None:
    _save(db, _prev())
    result = inherit.resume_projection(
        db, tenant_id="t1", user_id="u1", video_id="v1", conversation_id="c1",
        current_fingerprint=_cur(), video={**VIDEO, "duration_s": DURATION + 1},
        settings=PlatformSettings())
    assert result.status == "refused"
    assert result.reason_code == "projection_failed"
    assert "接续投影失败" in result.reason_zh
