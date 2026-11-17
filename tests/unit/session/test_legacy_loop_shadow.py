"""043 T053: the legacy InvestigationLoop is an offline shadow adapter.

Production calls fail closed before touching a planner, port, model or legacy state
writer.  The old implementation remains available only through explicit offline
replay; a production caller may instead inject the one InvestigationSession facade.
"""
from __future__ import annotations

import ast
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from panoptes.agent.loop import cost as cost_mod
from panoptes.agent.loop import coverage as coverage_mod
from panoptes.agent.loop import planner as planner_mod
from panoptes.agent.loop import service
from panoptes.agent.loop.state import InvestigationState
from panoptes.agent.session.build import SessionBuild
from panoptes.agent.session.catalog import SessionCatalog
from panoptes.catalog.artifacts import ArtifactStore
from panoptes.catalog.paths import catalog_root
from panoptes.catalog.store import CatalogStore
from panoptes.llm.client import LLMResult

ROOT = Path(__file__).resolve().parents[3]


class _Forbidden:
    def __init__(self, calls: list[str], prefix: str = "") -> None:
        self.calls = calls
        self.prefix = prefix

    def __getattr__(self, name: str):
        def forbidden(*_args, **_kwargs):
            self.calls.append(f"{self.prefix}{name}")
            raise AssertionError(f"retired production path touched {self.prefix}{name}")

        return forbidden


def _request(**overrides) -> dict:
    request = {
        "db": None,
        "settings": SimpleNamespace(var_dir="var"),
        "tenant_id": "tenant_a",
        "user_id": "user_a",
        "video": {"id": "video_a", "rel_path": "missing.mp4", "duration_s": 600.0},
        "question": "跨时间发生了什么？",
        "investigation_id": "inv_shadow",
    }
    request.update(overrides)
    return request


def _forbidden(calls: list[str], label: str):
    def forbidden(*_args, **_kwargs):
        calls.append(label)
        raise AssertionError(f"retired production path called {label}")

    return forbidden


def test_production_run_once_fails_closed_before_any_legacy_side_effect(monkeypatch) -> None:
    calls: list[str] = []
    db = _Forbidden(calls, "db.")
    for name in ("_replay_once", "build_describer", "_drive", "_finish", "_synthesize"):
        monkeypatch.setattr(service, name, _forbidden(calls, name), raising=False)
    monkeypatch.setattr(service.store_mod, "save", _forbidden(calls, "store.save"))
    monkeypatch.setattr(planner_mod, "Planner", _forbidden(calls, "Planner"))
    on_state = _forbidden(calls, "on_state")
    should_cancel = _forbidden(calls, "should_cancel")

    with pytest.raises(service.LegacyLoopCapabilityGap) as caught:
        service.run_once(**_request(
            db=db,
            resolved=SimpleNamespace(configured=True),
            on_state=on_state,
            should_cancel=should_cancel,
        ))

    exc = caught.value
    gap = exc.to_dict()
    assert exc.code == "capability_gap"
    assert exc.reason_code == service.RETIREMENT_CODE
    assert gap["status"] == "capability_gap"
    assert gap["code"] == "legacy_investigation_loop_retired"
    assert gap["required_capability"] == "investigation_session"
    assert gap["execution_status"] == "not_executed"
    assert gap["planned_actions"] == []
    assert gap["executed_actions"] == []
    assert gap["reason_zh"] and gap["reason_en"]
    assert gap["detail_zh"] == gap["zh"]
    assert gap["detail_en"] == gap["en"]
    assert calls == []


def test_production_catalog_facade_is_not_touched_before_the_gap() -> None:
    calls: list[str] = []
    catalog = _Forbidden(calls, "catalog.")
    with pytest.raises(service.LegacyLoopCapabilityGap):
        service.run_once(**_request(session_catalog=catalog))
    assert calls == []


def test_production_planner_factory_cannot_construct_a_second_planner(monkeypatch) -> None:
    calls: list[str] = []
    monkeypatch.setattr(service, "_client_for", _forbidden(calls, "client"))
    monkeypatch.setattr(planner_mod, "Planner", _forbidden(calls, "Planner"))

    with pytest.raises(service.LegacyLoopCapabilityGap):
        service.build_planner(SimpleNamespace(configured=True), lang="en")

    assert calls == []
    tree = ast.parse((ROOT / "src/panoptes/agent/loop/planner.py").read_text(encoding="utf-8"))
    planner_classes = [
        node.name for node in tree.body
        if isinstance(node, ast.ClassDef) and node.name.endswith("Planner")
    ]
    assert planner_classes == ["Planner"], "do not add a shadow/secondary Planner class"


def test_explicit_offline_replay_is_the_only_legacy_executor_entry(monkeypatch) -> None:
    sentinel = object()
    calls: list[dict] = []

    def replay(**kwargs):
        calls.append(kwargs)
        return sentinel

    monkeypatch.setattr(service, "_replay_once", replay, raising=False)
    assert service.run_once(**_request(offline_replay=True)) is sentinel
    assert len(calls) == 1
    assert calls[0]["question"] == "跨时间发生了什么？"
    assert "offline_replay" not in calls[0]
    assert "session_delegate" not in calls[0]


def test_session_delegate_is_the_only_production_execution_alternative(monkeypatch) -> None:
    calls: list[str] = []
    delegated: list[dict] = []
    sentinel = object()
    monkeypatch.setattr(service, "_replay_once", _forbidden(calls, "replay"), raising=False)
    monkeypatch.setattr(service.store_mod, "save", _forbidden(calls, "store.save"))
    monkeypatch.setattr(planner_mod, "Planner", _forbidden(calls, "Planner"))

    def delegate(request: dict):
        delegated.append(request)
        return sentinel

    assert service.run_once(**_request(
        session_delegate=delegate,
        on_state=_forbidden(calls, "on_state"),
    )) is sentinel
    assert len(delegated) == 1
    assert delegated[0]["tenant_id"] == "tenant_a"
    assert delegated[0]["user_id"] == "user_a"
    assert delegated[0]["video"]["id"] == "video_a"
    assert "session_delegate" not in delegated[0]
    assert "offline_replay" not in delegated[0]
    assert calls == []


def test_delegate_and_offline_replay_are_mutually_exclusive() -> None:
    with pytest.raises(ValueError, match="mutually exclusive"):
        service.run_once(**_request(
            offline_replay=True,
            session_delegate=lambda _request: None,
        ))


def test_offline_planner_factory_reuses_the_single_legacy_library(monkeypatch) -> None:
    monkeypatch.setattr(service, "_client_for", lambda *args, **kwargs: (object(), "model-offline"))
    planner = service.build_planner(
        SimpleNamespace(configured=True),
        lang="en",
        offline_replay=True,
    )
    assert isinstance(planner, planner_mod.Planner)
    assert planner.model == "model-offline"


def test_legacy_planner_cost_recording_remains_offline_unit_testable() -> None:
    class Client:
        def call_text(self, *_args, **_kwargs):
            return LLMResult(
                text=json.dumps({
                    "op": "catalog",
                    "args": {"span": {"t_start": 0, "t_end": 60}},
                    "why": {"text": "read catalog", "lang": "en"},
                    "expect": {"text": "shots", "lang": "en"},
                }),
                latency_s=0.25,
                input_tokens=123,
                output_tokens=7,
                model="offline-model",
            )

    planner = planner_mod.Planner(Client(), "offline-model", lang="en")
    state = InvestigationState.new(
        question="q", lang="en", video_id="video_a", duration_s=60.0,
        fps_measured=25.0, preset="standard",
        budget_dims=service.budget_dims(None, "standard"), threshold=0.8,
    )
    action = planner.next_action(question="q", view_text="ledger", state=state)

    assert action and action["op"] == "catalog"
    assert len(planner.usage) == 1
    assert planner.usage[0]["input_tokens"] == 123
    assert planner.usage[0]["wall_ms"] == 250.0
    entry = cost_mod.new_entry(role="offline", status="unknown", input_tokens=None)
    assert cost_mod.totals([entry])["unknown_entries"] == 1


def test_legacy_stop_and_coverage_libraries_remain_pure() -> None:
    state = InvestigationState.new(
        question="q", video_id="video_a", duration_s=60.0,
    )
    assert service._should_stop(state) is False
    merged = coverage_mod.merge(
        coverage_mod.empty(60.0),
        {"sampled": [{"t_start": 0.0, "t_end": 60.0,
                      "density": {"count": 12, "fps": 0.2}}]},
    )
    assert merged["sampled"][0]["density"]["count"] == 12
    assert coverage_mod.describe(merged, "en")


def _settings(tmp_path) -> SimpleNamespace:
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


def _video() -> dict:
    return {
        "id": "video_a",
        "rel_path": "media.mp4",
        "duration_s": 600.0,
        "fps": 25.0,
        "sha256": "a" * 64,
    }


def test_offline_catalog_gap_queues_without_direct_or_second_planner(tmp_path, monkeypatch) -> None:
    (tmp_path / "media.mp4").write_bytes(b"offline replay fixture")
    root = catalog_root(tmp_path, "video_a")
    builder = SessionBuild(CatalogStore(root, video_id="video_a"))
    calls: list[str] = []
    monkeypatch.setattr(service, "_drive", _forbidden(calls, "drive"))
    monkeypatch.setattr(planner_mod, "Planner", _forbidden(calls, "Planner"))

    result = service.run_once(**_request(
        settings=_settings(tmp_path),
        video=_video(),
        catalog_builder=builder,
        catalog_auto_start=False,
        resolved=SimpleNamespace(configured=False, fast_model="offline-model"),
        offline_replay=True,
    ))

    assert result.plan["status"] == "queued", result.plan.get("preprocessing")
    assert result.plan["mode"] == "preprocessing"
    assert result.plan["direct"] is False
    assert result.answer["status"] == "queued"
    assert result.answer["decision"] == "preprocess"
    assert result.answer["claims"] == []
    assert result.plan["reason_code"] != "catalog_build_out_of_scope"
    assert calls == []


def test_catalog_building_and_blocked_states_never_become_direct(tmp_path) -> None:
    root = tmp_path / "catalog"
    store = CatalogStore(root, video_id="video_a")
    store.mark("shots", status="building")
    building = SessionCatalog(
        store=store,
        artifacts=ArtifactStore(root),
        builder=SessionBuild(store),
    ).status("timeline")
    assert building["status"] == "building"
    assert building["direct"] is False

    blocked_root = tmp_path / "blocked"
    blocked_store = CatalogStore(blocked_root, video_id="video_a")
    blocked = SessionCatalog(
        store=blocked_store,
        artifacts=ArtifactStore(blocked_root),
        builder=None,
    ).status("timeline")
    assert blocked["status"] == "blocked"
    assert blocked["reason_code"] == "catalog_builder_unavailable"
    assert blocked["direct"] is False


def test_core_has_no_legacy_loop_or_planner_call() -> None:
    source = (ROOT / "src/panoptes/agent/core.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    called = {
        node.func.attr if isinstance(node.func, ast.Attribute) else node.func.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Call)
        and isinstance(node.func, (ast.Attribute, ast.Name))
        and (isinstance(node.func, ast.Attribute) or isinstance(node.func, ast.Name))
    }
    assert called.isdisjoint({"run_once", "build_planner", "_drive", "_finish"})
    assert "from .loop import service" not in source
    assert "from .loop.service import" not in source


def test_estimate_remains_a_side_effect_free_library_function() -> None:
    estimate = service.estimate(
        settings=_settings(Path("var")),
        video=_video(),
        preset="standard",
    )
    assert estimate["duration_s"] == 600.0
    assert estimate["estimate"]["calls"] == 3
    assert estimate["budget"]["tokens"]["used"] == 0.0
