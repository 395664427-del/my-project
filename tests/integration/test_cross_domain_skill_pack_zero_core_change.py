"""046 US6 (T040 / SC-010): Adding two new domains via ScenarioPack + SkillCard requires zero core edits."""

from __future__ import annotations

import base64
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from panoptes.agent import core, run_events, skills
from panoptes.agent.harness import HarnessResult, HarnessRuntime
from panoptes.agent.loop import runtime as loop_runtime
from panoptes.agent.session.budget import DIMENSIONS
from panoptes.agent.session.invocation import ExecutionOutcome, ToolDescriptor, observation_envelope
from panoptes.agent.session.runtime import SessionRuntimeAdapter
from panoptes.evidence.graph import (
    ArtifactRef,
    CodecTimeBase,
    ROI,
    SourceFrameLocator,
    Window,
)
from panoptes.knowledge.packs import (
    KnowledgePackRegistry,
    existing_capability_catalog,
    resolve_task,
    validate_manifest,
)
from panoptes.platform import repo
from panoptes.platform.config import PlatformSettings
from panoptes.platform.db import Database

pytestmark = pytest.mark.integration

REPO = Path(__file__).resolve().parents[2]


def _bilingual(zh: str, en: str) -> dict[str, str]:
    return {"zh": zh, "en": en}


def _write_domain_skill(
    root: Path,
    *,
    name: str,
    version: str,
    title_zh: str,
    title_en: str,
    when_zh: list[str],
    when_en: list[str],
    tools: list[str],
    body: str,
) -> None:
    d = root / name
    d.mkdir(parents=True, exist_ok=True)
    manifest = {
        "name": name,
        "version": version,
        "title": _bilingual(title_zh, title_en),
        "when_to_use": {"zh": when_zh, "en": when_en},
        "tools": tools,
        "steps": [
            {
                "id": "locate",
                "zh": "先用已注册定位工具找出目标时间窗口。",
                "en": "Locate relevant windows using registered tools.",
                "tool": tools[0],
            },
            {
                "id": "inspect",
                "zh": "细看候选帧并记录观察结论与局限。",
                "en": "Inspect candidate frames and report observations and limits.",
                "tool": tools[-1],
            },
        ],
        "deliverables": ["answer"],
    }
    (d / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    (d / "SKILL.md").write_text(body, encoding="utf-8")


def _make_pack_payload(
    *,
    pack_id: str,
    domain_id: str,
    criteria_id: str,
    name_zh: str,
    name_en: str,
    task_id: str,
    task_zh: str,
    task_en: str,
) -> dict:
    return {
        "manifest_version": "knowledge-pack@1",
        "pack_id": pack_id,
        "version": "1.0.0",
        "requires_platform": ">=0.1.0,<0.2.0",
        "name": _bilingual(name_zh, name_en),
        "description": _bilingual(
            "纯声明式扩展：仅组合现有已注册能力，不改写核心会话或调度逻辑。",
            "Pure declarative domain extension: composes registered capabilities only without core changes.",
        ),
        "production": {
            "enabled": True,
            "case_content_review": "passed",
            "contains_case_content": False,
        },
        "domain": {
            "domain_id": domain_id,
            "criteria": [
                {
                    "criteria_id": criteria_id,
                    "version": "1.0.0",
                    "kind": "completion",
                    "rule_ref": f"criteria/{criteria_id}@1.0.0",
                    "statement": _bilingual(
                        "必须列出实际观测窗口、受限可见性及证据引用。",
                        "Must report observed windows, visibility limits, and evidence citations.",
                    ),
                }
            ],
        },
        "capabilities": [
            {"capability_id": "scan", "schema_ref": "tool-card.inputs@1"},
            {"capability_id": "focus", "schema_ref": "tool-card.inputs@1"},
            {"capability_id": "track", "schema_ref": "tool-card.inputs@1"},
            {"capability_id": "measure", "schema_ref": "tool-card.inputs@1"},
        ],
        "tasks": [
            {
                "task_id": task_id,
                "description": _bilingual(task_zh, task_en),
                "required_capabilities": ["scan", "focus"],
                "optional_capabilities": ["track", "measure"],
            }
        ],
        "knowledge": [
            {
                "knowledge_id": f"{domain_id}-boundary",
                "title": _bilingual("观测口径声明", "Observation boundary"),
                "body": _bilingual(
                    "未覆盖或被遮挡时段不得外推为全局结论。",
                    "Uncovered or occluded spans must never be extrapolated as global claims.",
                ),
                "criteria_refs": [criteria_id],
            }
        ],
        "sop": [
            {
                "sop_id": f"{domain_id}-sop",
                "title": _bilingual("证据取证流程", "Evidence workflow"),
                "body": _bilingual(
                    "由统一 ReAct 会话自主选窗并核验前/中/后证据。",
                    "The unified ReAct session chooses windows autonomously and verifies before/during/after evidence.",
                ),
                "capability_ids": ["scan", "focus", "track", "measure"],
            }
        ],
        "templates": [
            {
                "template_id": f"{domain_id}-report",
                "version": "1.0.0",
                "kind": "report",
                "body": _bilingual(
                    "匿名对象：{anon_subject}；窗口：{window}。",
                    "Anonymous subject: {anon_subject}; window: {window}.",
                ),
            }
        ],
        "examples": [
            {
                "example_id": f"{domain_id}-ex1",
                "anonymous": True,
                "isolation": "evaluation_only",
                "contains_case_content": False,
                "entity_aliases": ["anon_subject"],
                "body": _bilingual(
                    "anon_subject 在候选窗口内的匿名示例。",
                    "Anonymous illustration of anon_subject inside candidate window.",
                ),
                "criteria_refs": [criteria_id],
            }
        ],
        "evaluation": {
            "isolation": "evaluation_only",
            "baseline_ref": f"baselines/{domain_id}@1",
            "gt": {
                "dataset_ref": f"datasets/{domain_id}-unannotated@1",
                "version": "1.0.0",
                "sha256": "b" * 64,
                "origin": "platform_regression",
                "independent": False,
                "maturity": "regression_only",
                "annotators": 0,
                "adjudication_ref": f"reviews/{domain_id}-draft@1",
                "case_content_review": "passed",
                "contains_case_content": False,
            },
        },
    }


def _make_sample_mp4(path: Path, color: tuple[int, int, int]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    w = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), 5.0, (160, 90))
    assert w.isOpened()
    for _ in range(10):
        frame = np.full((90, 160, 3), color, dtype=np.uint8)
        w.write(frame)
    w.release()
    return path


def test_two_new_domains_via_skill_card_and_pack_execute_on_unified_session_without_core_changes(
    tmp_path: Path, monkeypatch,
) -> None:
    skills_dir = tmp_path / "skills"
    _write_domain_skill(
        skills_dir,
        name="sports_teaching_form",
        version="1.0.0",
        title_zh="体育与教学动作规范分析",
        title_en="Sports and Teaching Posture Form Analysis",
        when_zh=["发球动作", "挥拍", "姿态示范", "教学动作"],
        when_en=["serve posture", "swing form", "teaching demonstration"],
        tools=["scan", "inspect_video_window", "detect_window", "crop_window"],
        body="逐步检查挥拍准备、击球瞬间与随挥示范；不得推断训练成绩。",
    )
    _write_domain_skill(
        skills_dir,
        name="venue_safety_corridor",
        version="1.0.0",
        title_zh="通用场所消防通道与作业规范监测",
        title_en="Public Venue Corridor & Safety Compliance Check",
        when_zh=["消防通道", "安全帽", "走廊占用", "实验台安全"],
        when_en=["fire exit corridor", "safety helmet", "lab corridor safety"],
        tools=["scan", "inspect_video_window", "detect_window", "count_instances"],
        body="先确认通道畅通或遮挡时段，严禁把单帧静止物外推为全天结论。",
    )
    monkeypatch.setenv("PANOPTES_SKILLS_DIR", str(skills_dir))

    # 1. Both SkillCards load cleanly and selectively inject without touching core modules.
    loaded, load_errs = skills.load_skills(skills_dir, known_tools=skills.known_tool_names())
    assert load_errs == []
    assert [s.ref for s in loaded] == ["sports_teaching_form@1.0.0", "venue_safety_corridor@1.0.0"]

    sports_prompt = skills.prompt_section("教学视频 0 到 2 秒里出现了什么发球动作？", lang="zh", root=skills_dir)
    safety_prompt = skills.prompt_section("实验室消防通道视频 0 到 2 秒里出现了什么通道画面？", lang="zh", root=skills_dir)
    assert sports_prompt["used"] == ["sports_teaching_form@1.0.0"]
    assert safety_prompt["used"] == ["venue_safety_corridor@1.0.0"]

    # 2. Both KnowledgePacks register declaratively using only the existing tool catalog.
    registry = KnowledgePackRegistry()
    catalog = existing_capability_catalog()
    sports_manifest = validate_manifest(
        _make_pack_payload(
            pack_id="sports_teaching_pack",
            domain_id="sports_instructional",
            criteria_id="posture.sequence",
            name_zh="体育教学包",
            name_en="Sports Teaching Pack",
            task_id="review_serve_form",
            task_zh="分析教学挥拍序列",
            task_en="Review instructional swing sequence",
        )
    )
    safety_manifest = validate_manifest(
        _make_pack_payload(
            pack_id="venue_safety_pack",
            domain_id="public_venue_safety",
            criteria_id="corridor.clearance",
            name_zh="场所通道安全包",
            name_en="Venue Corridor Safety Pack",
            task_id="check_corridor_clearance",
            task_zh="检查消防通道占用",
            task_en="Check corridor clearance",
        )
    )
    registry.register(sports_manifest, capabilities=catalog)
    registry.register(safety_manifest, capabilities=catalog)
    assert resolve_task(sports_manifest, "review_serve_form", capabilities=catalog)["declarative_only"] is True
    assert resolve_task(safety_manifest, "check_corridor_clearance", capabilities=catalog)["declarative_only"] is True

    # 3. Both domains run through the single unified InvestigationSession + core.handle_turn.
    settings = PlatformSettings(var_dir=tmp_path / "var", repo_root=tmp_path, embedded_worker=False, agent_runtime="off")
    db = Database(settings.db_path)
    principal = repo.bootstrap_admin(db, username="u_domain", password="pw-non-prod", tenant_name="TDomain")["user"]
    v_sports_path = _make_sample_mp4(settings.var_dir / "uploads" / "serve.mp4", (180, 120, 40))
    v_safety_path = _make_sample_mp4(settings.var_dir / "uploads" / "corridor.mp4", (40, 140, 160))
    v_sports = repo.create_video(
        db, tenant_id=principal["tenant_id"], user_id=principal["id"], name="serve.mp4",
        rel_path="uploads/serve.mp4", size_bytes=v_sports_path.stat().st_size,
        probe={"duration_s": 2.0, "fps": 5, "width": 160, "height": 90, "n_frames": 10}, sha256="c" * 64,
    )
    v_safety = repo.create_video(
        db, tenant_id=principal["tenant_id"], user_id=principal["id"], name="corridor.mp4",
        rel_path="uploads/corridor.mp4", size_bytes=v_safety_path.stat().st_size,
        probe={"duration_s": 2.0, "fps": 5, "width": 160, "height": 90, "n_frames": 10}, sha256="d" * 64,
    )
    resolved = SimpleNamespace(configured=True, vision=True, vision_ok=True, fast_model="model-fast", strong_model="model-strong", source="t", base_url="http://127.0.0.1:9/v1", api_key="k")
    monkeypatch.setattr(core, "_resolve_model", lambda *a, **kw: (resolved, ""))

    from panoptes.agent.loop import verifier_judge

    def _fake_judge_factory(*_a, **_kw):
        def _judge(_req):
            aspects = {}
            req_aspects = (
                list(_req.get("required_aspects") or ())
                if isinstance(_req, dict)
                else []
            )
            for name in req_aspects or ["occurrence", "negative"]:
                aspects[str(name)] = {"content": "supported", "reasoning": "supported"}
            return json.dumps(
                {
                    "aspects": aspects,
                    "reason": {"zh": "观测证据支撑本域结论", "en": "Observed evidence supports domain claim"},
                },
                ensure_ascii=False,
            )

        _judge.usage = []
        _judge.image_counts = []
        _judge.model = "model-strong"
        _judge.prompt_version = "v-test@1"
        return _judge

    monkeypatch.setattr(verifier_judge, "build_judge", _fake_judge_factory)

    traces: list[dict] = []

    def _usage() -> dict:
        return {**{d: 0 for d in DIMENSIONS}, "unknown_dimensions": []}

    class _DomainFakeHarness(HarnessRuntime):
        def __init__(self) -> None:
            super().__init__(settings)
            self._call_seq = 0

        def run(self, request):  # type: ignore[override]
            self._call_seq += 1
            domain_tag, vid, skill_ref, q_id = request.query.splitlines()[0].split("|", 3)
            tool_name = "inspect_video_window" if domain_tag == "sports_teaching" else "count_instances"
            obs_id = f"obs_{domain_tag}_{self._call_seq}"
            envelope = {
                "arguments": {"video_id": vid, "start_s": 0.0, "end_s": 2.0},
                "question_id": q_id,
                "why": {"zh": f"{domain_tag} 按 {skill_ref} 核查窗口 #{self._call_seq}", "en": f"{domain_tag} checks window #{self._call_seq} via {skill_ref}"},
                "expected_evidence_gain": {"zh": "取得结构化观察", "en": "Acquire structured observation"},
                "gap_kind": "time",
                "estimated_usage": _usage(),
                "coverage_intent": {
                    "question_id": q_id,
                    "partition": "sampled",
                    "window": {"t_start": 0.0, "t_end": 2.0, "timebase_id": "tb_dom", "timebase_version": "decoded-v1"},
                    "roi": {"kind": "full_frame", "coordinate_space": "not_applicable", "bbox": None, "polygon": None, "frame_width": 160, "frame_height": 90, "srid": None, "target_entity_ids": [], "target_tracklet_ids": []},
                    "modality": "visual",
                    "max_gap_target_s": 1.0,
                    "semantic_required": True,
                    "measurement_required": False,
                },
                "idempotency_key": f"dom.{domain_tag}.{tool_name}.{self._call_seq}",
            }
            raw_tool = request.tools[tool_name]._func(**envelope)
            parsed = json.loads(raw_tool)
            assert parsed.get("execution_status") == "succeeded", (parsed.get("error"), parsed.get("result"))
            return HarnessResult(
                ok=True,
                text=f"在 0.0-2.0 秒依据 {skill_ref} 完成 {domain_tag} 检查（{obs_id}）。",
                engine_path="openjiuwen.ReActAgent",
                tool_trace=[{"tool": tool_name, "ok": True, "summary": f"{domain_tag} 0.0-2.0s"}],
                run_id=request.run_id,
                usage={"input_tokens": 10, "output_tokens": 5},
            )

    def _make_domain_tools(domain_tag: str, vid: str) -> tuple[ToolDescriptor, ...]:
        tool_name = "inspect_video_window" if domain_tag == "sports_teaching" else "count_instances"
        schema = {
            "type": "object",
            "required": ["video_id", "start_s", "end_s"],
            "properties": {
                "video_id": {"type": "string", "minLength": 1},
                "start_s": {"type": "number", "minimum": 0},
                "end_s": {"type": "number", "exclusiveMinimum": 0},
            },
            "additionalProperties": False,
        }
        descriptor = ToolDescriptor(
            capability_id=tool_name,
            capability_version="1.0.0",
            provider_id="builtin.test",
            provider_version="1.0.0",
            input_schema=schema,
        )

        _obs_seq = [0]
        img_buf = cv2.imencode(".jpg", np.full((64, 64, 3), 128, dtype=np.uint8))[1].tobytes()
        frame_b64 = base64.b64encode(img_buf).decode("ascii")

        def _handler(args):
            _obs_seq[0] += 1
            obs_id = f"obs_{domain_tag}_{_obs_seq[0]}"
            review_payloads[obs_id] = {
                "frames": [frame_b64],
                "observation": f"{domain_tag} 0.0-2.0s observed clearly",
            }
            win_dict = {"t_start": 0.0, "t_end": 2.0, "timebase_id": "tb_dom", "timebase_version": "decoded-v1"}
            roi_dict = {
                "kind": "full_frame",
                "coordinate_space": "not_applicable",
                "bbox": None,
                "polygon": None,
                "frame_width": 160,
                "frame_height": 90,
                "srid": None,
                "target_entity_ids": [],
                "target_tracklet_ids": [],
            }
            window = Window.model_validate(win_dict)
            roi = ROI.model_validate(roi_dict)
            art_sha = ("c" if domain_tag == "sports_teaching" else "d") * 64
            art_ref = ArtifactRef(artifact_id=f"art_{domain_tag}_frame2", kind="frame", sha256=art_sha)
            art_ref_2 = ArtifactRef(artifact_id=f"art_{domain_tag}_frame7", kind="frame", sha256=art_sha)
            src_frame_1 = SourceFrameLocator(
                source_id=str(args["video_id"]),
                stream_index=0,
                timebase_id="tb_dom",
                timebase_version="decoded-v1",
                presentation_index=2,
                decode_index=2,
                pts_ticks=500,
                codec_time_base=CodecTimeBase(numerator=1, denominator=1000),
                source_start_pts_ticks=0,
                pts_time_s=0.5,
                normalized_t_s=0.5,
                frame_artifact_ref=art_ref,
                decode_status="decoded",
                clock_source="decoded_pts",
                calibration_ref=None,
                estimated=False,
                estimation_reason=None,
                boundary_eligible=True,
            )
            src_frame_2 = SourceFrameLocator(
                source_id=str(args["video_id"]),
                stream_index=0,
                timebase_id="tb_dom",
                timebase_version="decoded-v1",
                presentation_index=7,
                decode_index=7,
                pts_ticks=1500,
                codec_time_base=CodecTimeBase(numerator=1, denominator=1000),
                source_start_pts_ticks=0,
                pts_time_s=1.5,
                normalized_t_s=1.5,
                frame_artifact_ref=art_ref_2,
                decode_status="decoded",
                clock_source="decoded_pts",
                calibration_ref=None,
                estimated=False,
                estimation_reason=None,
                boundary_eligible=True,
            )
            result = {
                "summary": f"{domain_tag} observed 0.0-2.0s",
                "observation": f"{domain_tag} 0.0-2.0s observed clearly",
                "citations": [{"citation_id": f"cit_{domain_tag}", "observation_id": obs_id, "accessible": True, "locator": {"time": 0.5, "ref": "f-2"}}],
            }
            obs = loop_runtime.observation_from_frames(
                investigation_id=q_holder["inv_id"],
                tenant_id=principal["tenant_id"],
                user_id=principal["id"],
                observation_id=obs_id,
                tool_invocation_id=f"call_{obs_id}",
                source_id=str(args["video_id"]),
                timebase_id="tb_dom",
                timebase_version="decoded-v1",
                window=window,
                roi=roi,
                modality="visual",
                method=descriptor.method_ref,
                timestamps=[0.5, 1.5],
                decoded_frame_count=2,
                model_input_frame_count=2,
                semantic_success_frame_count=2,
                source_frames=[src_frame_1, src_frame_2],
                frame_artifact_refs=[art_ref, art_ref_2],
                actual_input_manifest_ref=art_ref,
                observation_type="visual",
                semantic_status="succeeded",
                validity="valid",
                payload_fields=dict(result),
                content_hash="sha256:" + ("c" if domain_tag == "sports_teaching" else "d") * 64,
            )
            cov = {
                "coverage_id": f"cov_{domain_tag}_{_obs_seq[0]}",
                "question_id": q_holder["q_id"],
                "partition": "sampled",
                "window": win_dict,
                "timestamps": [
                    {"t": 0.5, "frame_no": 2, "observation_id": obs_id},
                    {"t": 1.5, "frame_no": 7, "observation_id": obs_id},
                ],
                "max_gap_s": 1.0,
                "roi": roi.model_dump(mode="json"),
                "modality": "visual",
                "method": descriptor.method_ref.model_dump(mode="json") if hasattr(descriptor.method_ref, "model_dump") else dict(descriptor.method_ref),
                "semantic_status": "succeeded",
                "measurement_validity": "not_applicable",
                "evidence_refs": [{"kind": "observation", "id": obs_id}],
                "record_status": "committed",
                "supersedes": [],
                "derivation": "tool_result",
            }
            cost = {
                "entry_id": f"cost_{domain_tag}_{_obs_seq[0]}",
                "kind": "local_compute",
                "capability_id": tool_name,
                "model_profile_id": None,
                "prompt_version": None,
                "usage": _usage(),
            }
            return ExecutionOutcome(
                observations=(observation_envelope(obs),),
                coverage_delta=(cov,),
                cost_entries=(cost,),
                budget_left=_usage(),
                result=result,
            )

        return (
            ToolDescriptor(
                capability_id=tool_name,
                capability_version="1.0.0",
                provider_id="builtin.test",
                provider_version="1.0.0",
                input_schema=schema,
                handler=_handler,
            ),
        )

    fake_harness = _DomainFakeHarness()
    q_holder: dict[str, str] = {"q_id": "q_turn_1", "inv_id": "inv_dom"}
    review_payloads: dict[str, dict] = {}

    def _domain_runner(ctx):
        q_node = ctx.working_set.question_graph.questions[-1]
        q_holder["q_id"] = q_node.question_id
        q_holder["inv_id"] = ctx.investigation_id
        q_text = str(getattr(q_node.text, "zh", "") or "")
        skill_ctx = skills.prompt_section(q_text, lang="zh", root=skills_dir)
        used_refs = list(skill_ctx["used"])
        vid = str(ctx.working_set.fingerprints[0].source_id)
        domain_tag = "sports_teaching" if vid == v_sports["id"] else "venue_safety"
        traces.append({"domain": domain_tag, "skills": used_refs, "trace_id": ctx.working_set.trace_cursor.trace_id})
        adapter = SessionRuntimeAdapter(
            fake_harness,
            invocations=ctx.invocations,
            working_set=ctx.working_set,
            working_set_writer=ctx.working_set_writer,
            resolved=resolved,
            review_payloads=review_payloads,
        )
        return adapter.run(
            query=f"{domain_tag}|{vid}|{used_refs[0]}|{q_node.question_id}",
            system_prompt=skill_ctx["text"],
            model="model-fast",
            resolved=resolved,
            evidence_policy=getattr(getattr(ctx, "task_contract", None), "evidence_policy", None),
            reopen_feedback=getattr(ctx, "reopen_feedback", ()),
            prior_evidence_graph=getattr(ctx, "prior_evidence_graph", None),
        )

    r1 = core.handle_turn(
        db, settings, None,
        tenant_id=principal["tenant_id"], user_id=principal["id"],
        conversation_id="conv_sports_1",
        text="教学视频 0 到 2 秒里出现了什么发球动作？",
        video_ids=[v_sports["id"]],
        session_turn_runner=_domain_runner,
        session_tools=_make_domain_tools("sports_teaching", v_sports["id"]),
    )
    r2 = core.handle_turn(
        db, settings, None,
        tenant_id=principal["tenant_id"], user_id=principal["id"],
        conversation_id="conv_safety_1",
        text="实验室消防通道视频 0 到 2 秒里出现了什么通道画面？",
        video_ids=[v_safety["id"]],
        session_turn_runner=_domain_runner,
        session_tools=_make_domain_tools("venue_safety", v_safety["id"]),
    )
    assert r1["status"] == "answered", r1.get("degradations")
    assert r2["status"] == "answered", r2.get("degradations")
    assert [t["skills"] for t in traces] == [
        ["sports_teaching_form@1.0.0"],
        ["venue_safety_corridor@1.0.0"],
    ]
    events_1 = run_events.read_trace(db, principal["tenant_id"], principal["id"], traces[0]["trace_id"])
    events_2 = run_events.read_trace(db, principal["tenant_id"], principal["id"], traces[1]["trace_id"])
    assert events_1 and events_2

    # 4. Domain-purity & zero-dispatch-change checks pass without editing core.
    arch = subprocess.run(
        [sys.executable, str(REPO / "scripts" / "check_session_architecture.py"), "--check", "--tree", "WORKTREE", "--json"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
    )
    payload = json.loads(arch.stdout)
    assert payload.get("count_growth") == [], f"Unexpected legacy growth: {payload.get('count_growth')}"
    assert payload.get("domain_boundary_findings") == [], (
        f"Domain boundary violations: {payload.get('domain_boundary_findings')}"
    )
    assert payload.get("current_counts") == payload.get("baseline_counts")

    fp = subprocess.run(
        [sys.executable, str(REPO / "scripts" / "dispatch_fingerprint.py"), "--check"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=False,
    )
    assert fp.returncode == 0, fp.stdout + fp.stderr
