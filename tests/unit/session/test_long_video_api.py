"""043 T116-T118 offline API/CLI recovery tests for long-video catalogs.

These tests use FastAPI's test client and injected chunk providers.  They are API
mechanism evidence only, not a live-server or real 30-minute media Gate.
"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from panoptes.agent.session.store import InvestigationSessionStore
from panoptes.catalog.long_video import LongVideoCatalog
from panoptes.catalog.store import CatalogStore
from panoptes.cli import _build_parser, _cmd_long_video
from panoptes.media.long_video import LongVideoSource
from panoptes.platform import repo
from panoptes.platform.db import Database
from panoptes.platform.investigations_api import mount_investigations_api
from tests.unit.session.test_long_video_catalog import (
    STAGES,
    FakeStages,
    fingerprint,
    long_source,
    request,
)

OWNER = {"tenant_id": "tenant_test", "user_id": "user_test"}
INV = "inv_long"


class ApiError(Exception):
    def __init__(self, code, status=400, lang="zh", **details):
        super().__init__(code)
        self.code = code
        self.status = status
        self.lang = lang
        self.details = details


class Harness:
    def __init__(self, root: Path):
        self.db = Database(root / "api.db")
        self.fake = FakeStages()
        self.root = root
        self.catalog = None
        with self.db.tx() as cur:
            cur.execute(
                "INSERT INTO tenants (id, name, created_at) VALUES (?,?,?)",
                (OWNER["tenant_id"], "Offline tenant", "2026-11-17T00:00:00Z"),
            )
            cur.execute(
                "INSERT INTO users (id, tenant_id, username, display_name, password_hash,"
                " role, lang, enabled, created_at, token_epoch) VALUES (?,?,?,?,?,?,?,1,?,0)",
                (
                    OWNER["user_id"], OWNER["tenant_id"], "offline", "Offline",
                    "not-a-real-password", "member", "zh", "2026-11-17T00:00:00Z",
                ),
            )
        repo.create_video(
            self.db,
            tenant_id=OWNER["tenant_id"],
            user_id=OWNER["user_id"],
            name="simulated-long-source",
            rel_path="",
            size_bytes=0,
            probe={"duration_s": 1800.0},
            video_id="v_long",
            sha256="a" * 64,
        )
        InvestigationSessionStore(self.db, **OWNER).create_session(
            investigation_id=INV,
            trace_id="trc_long",
            run_id="run_long",
            video_id="v_long",
        )
        app = FastAPI()
        self.app = app
        self.principal = SimpleNamespace(**OWNER)
        app.state.test_principal = self.principal

        def lang_of(request, principal):
            del principal
            return "en" if request.headers.get("Accept-Language", "").startswith("en") else "zh"

        def lang_response(request, payload, principal, status=200, headers=None):
            return JSONResponse(
                {**payload, "lang": lang_of(request, principal)},
                status_code=status,
                headers=headers or {},
            )

        mount_investigations_api(
            app,
            settings=SimpleNamespace(investigation_enabled=True),
            db=self.db,
            principal_of=lambda request: request.app.state.test_principal,
            lang_response=lang_response,
            lang_of=lang_of,
            audit=lambda *args, **kwargs: None,
            api_error=ApiError,
            long_video_catalog_factory=self.factory,
        )
        self.client = TestClient(app)

    def factory(self, *, tenant_id, user_id, investigation_id, source=None, **_kwargs):
        assert (tenant_id, user_id, investigation_id) == (*OWNER.values(), INV)
        self.catalog = LongVideoCatalog(
            CatalogStore(self.root / "catalog", video_id="v_long"),
            investigation_id=investigation_id,
            source=source,
            handlers=self.fake.handlers,
            tenant_id=tenant_id,
            user_id=user_id,
        )
        return self.catalog

    def build_body(self, *, execute: bool) -> dict:
        return {
            "source": long_source().to_dict(),
            "fingerprint": fingerprint(),
            "stages": list(STAGES),
            "chunk_s": 600.0,
            "question_id": "q_root",
            "build_id": "build_api",
            "execute": execute,
        }


def build(harness: Harness, *, execute: bool, key: str = "long-build-0001"):
    return harness.client.post(
        f"/api/investigation-sessions/{INV}/long-video/build",
        json=harness.build_body(execute=execute),
        headers={"Idempotency-Key": key},
    )


def test_api_build_resume_replay_and_scoped_query(tmp_path: Path) -> None:
    harness = Harness(tmp_path)
    accepted = build(harness, execute=False)
    assert accepted.status_code == 202, accepted.text
    assert accepted.json()["status"] == "queued"
    assert accepted.json()["real_long_video_gate"]["status"] == "not_run"
    replay = build(harness, execute=False)
    assert replay.status_code == 202
    assert replay.json()["build_id"] == accepted.json()["build_id"]
    assert harness.fake.calls == []

    started = build(harness, execute=True, key="long-build-exec-0001")
    assert started.status_code == 202, started.text
    final = harness.catalog.join("build_api", timeout=5)
    assert final["status"] == "ready"
    calls = list(harness.fake.calls)
    repeated = build(harness, execute=True, key="long-build-0002")
    assert repeated.status_code == 202
    assert repeated.json()["status"] == "ready"
    assert harness.fake.calls == calls

    first = harness.client.post(
        f"/api/investigation-sessions/{INV}/long-video/query",
        json={"request": request(0.0, 600.0).model_dump(mode="json")},
        headers={"Idempotency-Key": "long-query-0001"},
    )
    assert first.status_code == 200, first.text
    assert first.json()["status"] == "ready"
    before_gap = list(harness.fake.calls)
    expanded = harness.client.post(
        f"/api/investigation-sessions/{INV}/long-video/query",
        json={"request": request(300.0, 900.0).model_dump(mode="json"), "resume": True},
        headers={"Idempotency-Key": "long-query-0002"},
    )
    assert expanded.status_code == 200, expanded.text
    new_calls = harness.fake.calls[len(before_gap):]
    assert {start for _stage, start, _question in new_calls} == {600.0}

    hit = harness.client.post(
        f"/api/investigation-sessions/{INV}/long-video/query",
        json={"request": request(300.0, 900.0).model_dump(mode="json"), "resume": True},
        headers={"Idempotency-Key": "long-query-0003"},
    )
    assert hit.status_code == 200
    assert hit.json()["status"] == "reused"
    assert hit.json()["reused_partitions"] == ["inspected"]
    assert hit.json()["reused_evidence_levels"] == ["visual_inspected"]
    assert hit.json()["reused"][0]["partition"] == "inspected"
    assert hit.json()["reused"][0]["evidence_level"] == "visual_inspected"
    assert hit.json()["evidence_policy_ref"] == "043.claim-policy.scene_attribute@1"
    assert hit.json()["build"] is None
    assert harness.fake.calls == list(before_gap) + new_calls

    # Same window under BUILD's q_root (indexed only) MUST NOT satisfy semantic reuse.
    indexed_only = harness.client.post(
        f"/api/investigation-sessions/{INV}/long-video/query",
        json={"request": request(0.0, 600.0, question_id="q_root").model_dump(mode="json")},
        headers={"Idempotency-Key": "long-query-0004"},
    )
    assert indexed_only.status_code == 200
    assert indexed_only.json()["status"] != "reused"
    assert indexed_only.json()["reused"] == []
    assert indexed_only.json()["initial_incremental"]["gaps"][0]["reason_code"] == "indexed_insufficient_for_semantic_reuse"


def test_api_cancel_resume_is_revision_fenced_and_tenant_safe(tmp_path: Path) -> None:
    harness = Harness(tmp_path)
    accepted = build(harness, execute=False)
    build_id = accepted.json()["build_id"]
    cancelled = harness.client.post(
        f"/api/investigation-sessions/{INV}/long-video/builds/{build_id}/cancel",
        json={},
        headers={
            "Idempotency-Key": "long-cancel-0001",
            "If-Match": str(accepted.json()["revision"]),
        },
    )
    assert cancelled.status_code == 202, cancelled.text
    assert cancelled.json()["status"] == "cancelled"
    assert harness.fake.calls == []

    stale = harness.client.post(
        f"/api/investigation-sessions/{INV}/long-video/builds/{build_id}/resume",
        json={},
        headers={
            "Idempotency-Key": "long-resume-stale",
            "If-Match": str(accepted.json()["revision"]),
        },
    )
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "revision_conflict"
    assert harness.fake.calls == []

    resumed = harness.client.post(
        f"/api/investigation-sessions/{INV}/long-video/builds/{build_id}/resume",
        json={"execute": True},
        headers={
            "Idempotency-Key": "long-resume-0001",
            "If-Match": str(cancelled.json()["revision"]),
        },
    )
    assert resumed.status_code == 202, resumed.text
    assert harness.catalog.join(build_id, timeout=5)["status"] == "ready"
    calls = list(harness.fake.calls)
    current = harness.client.get(
        f"/api/investigation-sessions/{INV}/long-video/builds/{build_id}",
    )
    repeated = harness.client.post(
        f"/api/investigation-sessions/{INV}/long-video/builds/{build_id}/resume",
        json={"execute": True},
        headers={
            "Idempotency-Key": "long-resume-0002",
            "If-Match": str(current.json()["revision"]),
        },
    )
    assert repeated.status_code == 202
    assert repeated.json()["status"] == "ready"
    assert harness.fake.calls == calls

    # An exact retry of the original resume must replay its accepted response even
    # though the BUILD has since advanced to READY; it must not re-execute a chunk.
    original_resume_replay = harness.client.post(
        f"/api/investigation-sessions/{INV}/long-video/builds/{build_id}/resume",
        json={"execute": True},
        headers={
            "Idempotency-Key": "long-resume-0001",
            "If-Match": str(cancelled.json()["revision"]),
        },
    )
    assert original_resume_replay.status_code == 202
    assert original_resume_replay.json() == resumed.json()
    assert harness.fake.calls == calls

    changed = harness.build_body(execute=False)
    changed["chunk_s"] = 300.0
    conflict = harness.client.post(
        f"/api/investigation-sessions/{INV}/long-video/build",
        json=changed,
        headers={"Idempotency-Key": "long-build-0001"},
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "idempotency_conflict"
    assert harness.fake.calls == calls

    harness.app.state.test_principal = SimpleNamespace(tenant_id="tenant_other", user_id="user_other")
    missing = harness.client.get(
        f"/api/investigation-sessions/{INV}/long-video/builds/{build_id}",
    )
    foreign = harness.client.get(
        "/api/investigation-sessions/inv_missing/long-video/builds/build_missing",
    )
    assert missing.status_code == foreign.status_code == 404
    assert missing.json()["error"] == foreign.json()["error"]


def test_cli_recovers_same_catalog_without_recomputing(tmp_path: Path, capsys) -> None:
    fake = FakeStages()

    def factory(args, investigation_id):
        return LongVideoCatalog(
            CatalogStore(tmp_path / "cli-catalog", video_id="v_long"),
            investigation_id=investigation_id,
            handlers=fake.handlers,
            tenant_id="tenant_test",
            user_id="user_test",
        )

    build_args = _build_parser().parse_args([
        "long-video", "build",
        "--root", str(tmp_path / "cli-catalog"),
        "--source-id", "v_long",
        "--content-hash", "a" * 64,
        "--duration-s", "1800",
        "--timebase-id", "tb_long",
        "--timebase-version", "decoded-pts@1",
        "--chunk-s", "600",
        "--stages", ",".join(STAGES),
        "--build-id", "build_cli",
        "--json",
    ])
    assert _cmd_long_video(build_args, catalog_factory=factory) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["status"] == "ready"
    calls = list(fake.calls)

    resumed_args = _build_parser().parse_args([
        "long-video", "resume",
        "--root", str(tmp_path / "cli-catalog"),
        "--build-id", "build_cli",
        "--json",
    ])
    assert _cmd_long_video(resumed_args, catalog_factory=factory) == 0
    resumed = json.loads(capsys.readouterr().out)
    assert resumed["status"] == "ready"
    assert resumed["real_long_video_gate"]["status"] == "not_run"
    assert fake.calls == calls


def test_api_without_injected_long_video_provider_is_honest_503(tmp_path: Path) -> None:
    db = Database(tmp_path / "no-provider.db")
    app = FastAPI()
    principal = SimpleNamespace(**OWNER)
    app.state.test_principal = principal

    def lang_response(request, payload, _principal, status=200, headers=None):
        return JSONResponse(payload, status_code=status, headers=headers or {})

    mount_investigations_api(
        app,
        settings=SimpleNamespace(investigation_enabled=True),
        db=db,
        principal_of=lambda request: principal,
        lang_response=lang_response,
        lang_of=lambda _request, _principal: "zh",
        audit=lambda *args, **kwargs: None,
        api_error=ApiError,
    )
    client = TestClient(app)
    response = client.post(
        f"/api/investigation-sessions/{INV}/long-video/build",
        json=Harness(tmp_path).build_body(execute=False),
        headers={"Idempotency-Key": "long-no-provider"},
    )
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "provider_unavailable"
    assert set(response.json()["error"]["message"]) == {"zh", "en"}
