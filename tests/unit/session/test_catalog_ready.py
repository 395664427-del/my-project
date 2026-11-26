"""043 T088: real catalog preprocessing states; direct is never a generic fallback."""
from __future__ import annotations

from types import SimpleNamespace

import pytest

from panoptes.agent.loop import service
from panoptes.agent.session.build import SessionBuild
from panoptes.agent.session.catalog import SessionCatalog
from panoptes.catalog.artifacts import ArtifactStore
from panoptes.catalog.paths import catalog_root
from panoptes.catalog.ready import ready_for
from panoptes.catalog.store import CatalogStore

FP = {
    "source_id": "v_test",
    "content_hash": "a" * 64,
    "timebase_version": "decoded-pts@1",
    "index_version": "none",
    "criteria_version": "criteria@1",
    "model_profile_id": "local-deterministic@1",
    "tool_versions": {"timebase": "decode@1", "shots": "shots@1"},
    "prompt_version": "none@1",
}


def _catalog(root, *, with_builder: bool = True) -> SessionCatalog:
    store = CatalogStore(root, video_id="v_test")
    builder = SessionBuild(store) if with_builder else None
    return SessionCatalog(store=store, artifacts=ArtifactStore(root), builder=builder)


def _preprocess(catalog: SessionCatalog, **overrides):
    kwargs = {
        "artifacts": catalog.artifacts,
        "session_catalog": catalog,
        "auto_queue": True,
        "investigation_id": "inv_catalog_test",
        "fingerprint": FP,
        "auto_start": False,
    }
    kwargs.update(overrides)
    return ready_for("timeline", catalog.store, **kwargs)


def test_missing_catalog_auto_queues_and_reports_stage_artifacts_and_generation(tmp_path) -> None:
    catalog = _catalog(tmp_path / "catalog")

    result = _preprocess(catalog)

    assert result["ready"] is False
    assert result["status"] == "queued"
    assert result["mode"] == "preprocessing"
    assert result["direct"] is False
    assert result["reason_code"] != "catalog_build_out_of_scope"
    assert result["generation"] == "none"
    assert result["preprocessing"]["build_id"] == result["build"]["build_id"]
    assert result["build"]["status"] == "queued"
    assert [item["stage"] for item in result["stages"]] == ["timebase", "shots"]
    assert all(item["status"] == "missing" for item in result["stages"])
    assert all(item["artifact"]["checked"] is True for item in result["stages"])
    assert all(item["artifact"]["exists"] is False for item in result["stages"])
    assert result["next_actions"]
    assert any(item["action"] == "start_build" for item in result["next_actions"])
    assert result["alternative"]["selected"] is False
    assert result["alternative"]["executable"] is False


def test_building_stage_is_reported_as_building_not_interrupted_direct(tmp_path) -> None:
    catalog = _catalog(tmp_path / "catalog")
    catalog.store.mark("shots", status="building")

    result = _preprocess(catalog, auto_queue=False)

    assert result["status"] == "building"
    assert result["reason_code"] == "catalog_building"
    assert result["mode"] == "preprocessing"
    assert result["direct"] is False
    assert result["stages"][1]["record_status"] == "building"
    poll = next(item for item in result["next_actions"] if item["action"] == "poll_build")
    assert poll["interface"] == "SessionCatalog.status"
    assert poll["goal"] == "timeline"


def test_corrupt_catalog_is_blocked_with_repair_action_and_unknown_generation(tmp_path) -> None:
    root = tmp_path / "catalog"
    root.mkdir()
    (root / "catalog.json").write_text("not json", encoding="utf-8")
    catalog = _catalog(root)

    result = _preprocess(catalog)

    assert result["ready"] is False
    assert result["status"] == "blocked"
    assert result["reason_code"] == "catalog_corrupt"
    assert result["generation"] is None
    assert result["direct"] is False
    assert {item["status"] for item in result["stages"]} == {"unknown"}
    assert any(item["action"] == "repair_catalog_state" for item in result["next_actions"])


def test_ready_stage_without_artifact_is_not_ready_and_is_rebuilt(tmp_path) -> None:
    catalog = _catalog(tmp_path / "catalog")
    catalog.store.mark("timebase", status="ready", key="timebase-v1", version="decode@1")
    catalog.store.mark("shots", status="ready", key="shots-v1", version="shots@1")
    generation_before = catalog.generation
    assert generation_before and generation_before.startswith("catalog:")

    result = _preprocess(catalog)

    assert result["status"] == "queued"
    assert result["ready"] is False
    assert result["generation"] == generation_before
    assert {item["status"] for item in result["stages"]} == {"artifact_missing"}
    assert {item["record_status"] for item in result["stages"]} == {"ready"}
    assert all(item["artifact"]["exists"] is False for item in result["stages"])
    assert result["build"]["status"] == "queued"

    catalog.artifacts.write("timebase", {"timebase_version": "decoded-pts@1"})
    catalog.artifacts.write("shots", {"shots": []})
    ready = ready_for("timeline", catalog.store, artifacts=catalog.artifacts)
    assert ready["ready"] is True
    assert ready["status"] == "ready"
    assert ready["generation"] == generation_before
    assert all(item["artifact"]["exists"] is True for item in ready["stages"])

    catalog.store.mark("shots", status="ready", key="shots-v2", version="shots@2")
    changed = ready_for("timeline", catalog.store, artifacts=catalog.artifacts)
    assert changed["generation"] != generation_before


def test_direct_pass_requires_explicit_user_selection_and_one_window(tmp_path) -> None:
    catalog = _catalog(tmp_path / "catalog")

    default = ready_for("timeline", catalog.store, artifacts=catalog.artifacts)
    alternative = default["alternative"]
    assert alternative["action"] == "direct_pass"
    assert alternative["selected"] is False
    assert alternative["executable"] is False
    assert alternative["requires_explicit_user_selection"] is True
    assert alternative["catalog_equivalent"] is False
    assert alternative["can_answer_cross_time"] is False

    with pytest.raises(ValueError, match="direct_window"):
        ready_for("timeline", catalog.store, user_selected_direct=True)
    with pytest.raises(ValueError, match="user_selected_direct"):
        ready_for("timeline", catalog.store, direct_window={"t_start": 1.0, "t_end": 2.0})
    with pytest.raises(ValueError, match="direct_window"):
        ready_for(
            "timeline",
            catalog.store,
            user_selected_direct=True,
            direct_window={"t_start": 2.0, "t_end": 2.0},
        )
    with pytest.raises(ValueError, match="mutually exclusive"):
        ready_for(
            "timeline",
            catalog.store,
            session_catalog=catalog,
            auto_queue=True,
            user_selected_direct=True,
            direct_window={"t_start": 1.0, "t_end": 2.0},
        )

    selected = ready_for(
        "timeline",
        catalog.store,
        user_selected_direct=True,
        direct_window={"t_start": 1.0, "t_end": 2.0},
    )
    assert selected["ready"] is False, "a direct window must not impersonate catalog readiness"
    assert selected["alternative"]["selected"] is True
    assert selected["alternative"]["executable"] is True
    assert selected["alternative"]["scope"] == "single_window"
    assert selected["alternative"]["window"] == {"t_start": 1.0, "t_end": 2.0}
    assert selected["alternative"]["catalog_equivalent"] is False


def _legacy_settings(tmp_path) -> SimpleNamespace:
    return SimpleNamespace(
        var_dir=str(tmp_path),
        investigation_index_threshold_s=300.0,
        investigation_budget_tokens="",
        investigation_budget_wall_s=600.0,
        investigation_budget_cpu_s=300.0,
        investigation_budget_frames=400,
        investigation_budget_warn_ratio=0.8,
        investigation_projection_max_tokens=6000,
    )


def _legacy_video() -> dict:
    return {
        "id": "v_test",
        "rel_path": "media.mp4",
        "duration_s": 600.0,
        "fps": 25.0,
        "sha256": "a" * 64,
    }


def test_run_once_auto_queues_and_never_enters_generic_direct(tmp_path, monkeypatch) -> None:
    (tmp_path / "media.mp4").write_bytes(b"test media")
    root = catalog_root(tmp_path, "v_test")
    builder = SessionBuild(CatalogStore(root, video_id="v_test"))

    def forbidden_drive(*args, **kwargs):
        raise AssertionError("catalog preprocessing must happen before the direct investigation loop")

    monkeypatch.setattr(service, "_drive", forbidden_drive)
    result = service.run_once(
        db=None,
        settings=_legacy_settings(tmp_path),
        tenant_id="tenant_test",
        user_id="user_test",
        video=_legacy_video(),
        question="跨时间发生了什么？",
        investigation_id="inv_catalog_test",
        catalog_builder=builder,
        catalog_auto_start=False,
        offline_replay=True,
        resolved=SimpleNamespace(configured=True, fast_model="fake-vision"),
    )

    assert result.plan["status"] == "queued", result.plan.get("preprocessing")
    assert result.plan["mode"] == "preprocessing"
    assert result.plan["direct"] is False
    assert result.plan["reason_code"] != "catalog_build_out_of_scope"
    assert result.answer["status"] == "queued"
    assert result.answer["decision"] == "preprocess"
    assert result.answer["claims"] == []
    assert result.answer["next_actions"]
    assert result.state.status == "created"
    build_id = result.plan["preprocessing"]["build_id"]
    assert builder.status(build_id)["status"] == "queued"


def test_run_once_without_a_builder_is_blocked_with_an_executable_next_step(tmp_path, monkeypatch) -> None:
    (tmp_path / "media.mp4").write_bytes(b"test media")
    root = catalog_root(tmp_path, "v_test")
    catalog = _catalog(root, with_builder=False)
    monkeypatch.setattr(
        service,
        "_drive",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("must not direct")),
    )

    result = service.run_once(
        db=None,
        settings=_legacy_settings(tmp_path),
        tenant_id="tenant_test",
        user_id="user_test",
        video=_legacy_video(),
        question="跨时间发生了什么？",
        investigation_id="inv_catalog_test",
        session_catalog=catalog,
        catalog_auto_start=False,
        offline_replay=True,
    )

    assert result.plan["status"] == "blocked"
    assert result.plan["reason_code"] == "catalog_builder_unavailable"
    assert result.answer["status"] == "blocked"
    assert result.answer["next_actions"]
    assert result.plan["alternative"]["executable"] is False


def test_run_once_explicit_direct_is_bound_to_the_selected_window(tmp_path, monkeypatch) -> None:
    (tmp_path / "media.mp4").write_bytes(b"test media")
    captured = {}

    def fake_drive(state, ports, planner, **kwargs):
        captured["whole"] = kwargs["whole"]
        captured["planner"] = planner
        captured["first_action"] = service._heuristic_action(
            state, kwargs["whole"], state.duration_s, focus_window=kwargs["focus_window"])
        return state, ""

    monkeypatch.setattr(service, "_drive", fake_drive)
    monkeypatch.setattr(service, "_finish", lambda *args, **kwargs: {"claims": []})
    monkeypatch.setattr(
        service.verifier_judge, "build_judge", lambda *args, **kwargs: None, raising=False)
    result = service.run_once(
        db=None,
        settings=_legacy_settings(tmp_path),
        tenant_id="tenant_test",
        user_id="user_test",
        video=_legacy_video(),
        question="只看指定窗口",
        investigation_id="inv_catalog_test",
        user_selected_direct=True,
        direct_window={"t_start": 12.0, "t_end": 20.0},
        offline_replay=True,
    )

    assert result.plan["mode"] == "direct_pass"
    assert result.plan["catalog_equivalent"] is False
    assert result.plan["user_selected"] is True
    assert captured["whole"] == {"t_start": 12.0, "t_end": 20.0}
    assert captured["planner"] is None
    assert captured["first_action"]["why"]["text"] == "只读取显式选择的窗口，不建立也不宣称全片目录"


def test_run_once_production_entry_fails_closed_without_delegate(tmp_path) -> None:
    (tmp_path / "media.mp4").write_bytes(b"test media")
    with pytest.raises(service.LegacyLoopCapabilityGap) as blocked:
        service.run_once(
            db=None,
            settings=_legacy_settings(tmp_path),
            tenant_id="tenant_test",
            user_id="user_test",
            video=_legacy_video(),
            question="生产路径不得进入旧循环",
            investigation_id="inv_catalog_test",
            catalog_auto_start=False,
        )
    assert blocked.value.to_dict()["execution_status"] == "not_executed"
    assert blocked.value.to_dict()["planned_actions"] == []
    assert blocked.value.to_dict()["executed_actions"] == []
