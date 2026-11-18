"""Offline benchmark orchestration; real external execution is a separate gate."""
from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from panoptes.eval.investigation.run import authorize_cost, run_fingerprint
from panoptes.platform.storage import S3Storage

from .contracts import AnswerArtifact, BenchmarkRun, ExternalCallManifest, LocalizedReason
from .costs import external_cost
from .external_config import ExternalConfig, ExternalConfigError
from .harness_audit import audit_trace
from .l0_guard import L0BlockedError, require_l0
from .media_egress import MediaApproval, MediaEgressError, TemporaryMediaEgress
from .quality import evaluate_run, summarize_costs, summarize_quality
from .report import write_bilingual_report, write_json, write_jsonl, write_harness_outputs, write_quality_outputs, write_report_review_outputs
from .report_review import (
    add_review,
    append_adjudication,
    blind_views,
    create_review_set,
    prepare_blind_item,
    review_limitations,
    reveal_sources,
    validate_review_set,
)
from .vlx_vr import FakeStream, FakeVLXTransport, RequestsVLXTransport, VLXClient
from .similarity import compare_attempts


def load_run(path: str | Path) -> BenchmarkRun:
    return BenchmarkRun.model_validate(json.loads(Path(path).read_text(encoding="utf-8")))


def run_similarity(input_path: str | Path, output_dir: str | Path) -> dict[str, Any]:
    run = load_run(input_path)
    root = Path(output_dir)
    root.mkdir(parents=True, exist_ok=True)
    results = compare_attempts(run.attempts)
    write_json(root / "run.json", run.model_dump(mode="json"))
    write_jsonl(root / "similarity.jsonl", [result.model_dump(mode="json") for result in results])
    conflict_count = sum(len(result.differences) for result in results)
    unknown_count = sum(
        facet.verdict == "unknown"
        for result in results
        for _, facet in result.facets
    )
    write_bilingual_report(
        root,
        title_zh="双方结果相似度报告",
        title_en="Answer Similarity Report",
        sections_zh=[
            f"运行 `{run.run_id}`，协议 `{run.protocol_mode}`。本报告只描述相似与差异，**相似不代表正确**。",
            f"共 {len(results)} 个配对，{conflict_count} 个差异/不可比较项，{unknown_count} 个未知结构化维度。",
            "请使用独立 GT 或人工复核判断谁更正确；平台自产结果只能作为回归观察。",
        ],
        sections_en=[
            f"Run `{run.run_id}`, protocol `{run.protocol_mode}`. This report only describes similarity and differences; **similarity is not correctness**.",
            f"{len(results)} pairs, {conflict_count} differences or incomparable items, and {unknown_count} unknown structured dimensions.",
            "Use independent ground truth or human adjudication to judge correctness. Platform-produced results are regression observations only.",
        ],
    )
    return {
        "status": "completed",
        "run_id": run.run_id,
        "protocol_mode": run.protocol_mode,
        "pair_count": len(results),
        "difference_count": conflict_count,
        "independent_quality_claim": False,
        "output_dir": str(root),
    }


def run_quality(
    input_path: str | Path,
    output_dir: str | Path,
    *,
    source_groups: dict[str, str] | None = None,
    bootstrap_replicates: int = 10000,
) -> dict[str, Any]:
    run = load_run(input_path)
    root = Path(output_dir)
    root.mkdir(parents=True, exist_ok=True)
    outcomes = evaluate_run(run)
    write_quality_outputs(run, outcomes, root)
    write_json(root / "costs.json", summarize_costs(run.attempts))
    if source_groups is None:
        summary = {
            "status": "not_run",
            "provisional": True,
            "independent_quality_claim": False,
            "quality_conclusion": None,
            "limitations": [{
                "reason_code": "source_groups_missing",
                "detail_zh": "未提供 source_group_id 映射，不运行跨源统计",
                "detail_en": "No source_group_id mapping was provided, so clustered statistics were not run",
            }],
        }
    else:
        summary = summarize_quality(
            outcomes,
            source_groups=source_groups,
            bootstrap_replicates=bootstrap_replicates,
        )
    write_json(root / "quality-summary.json", summary)
    return {
        "status": "completed",
        "run_id": run.run_id,
        "protocol_mode": run.protocol_mode,
        "pair_count": len(outcomes),
        "comparison_counts": {
            name: sum(outcome.comparison == name for outcome in outcomes)
            for name in ("our_win", "external_win", "tie", "both_correct", "both_wrong", "undecidable")
        },
        "independent_quality_claim": bool(summary.get("independent_quality_claim")),
        "provisional": bool(summary.get("provisional", True)),
        "output_dir": str(root),
    }


def run_harness_audit(input_path: str | Path, output_dir: str | Path) -> dict[str, Any]:
    document = json.loads(Path(input_path).read_text(encoding="utf-8"))
    root = Path(output_dir)
    root.mkdir(parents=True, exist_ok=True)
    audit = audit_trace(document)
    write_harness_outputs(audit, root)
    return {
        "status": "completed",
        "audit_id": audit.audit_id,
        "maturity_decision": audit.maturity_decision,
        "dimensions": {item.dimension: item.status for item in audit.items},
        "output_dir": str(root),
    }


def run_report_review(
    input_path: str | Path,
    output_dir: str | Path,
    *,
    review_decisions: str | Path | None = None,
) -> dict[str, Any]:
    document = json.loads(Path(input_path).read_text(encoding="utf-8"))
    root = Path(output_dir)
    root.mkdir(parents=True, exist_ok=True)
    prepared = []
    if document.get("schema_version") == "044-report-review@1":
        review = validate_review_set(document)
    else:
        run = BenchmarkRun.model_validate(document)
        artifacts = [
            answer
            for attempt in run.attempts
            for answer in (attempt.our_answer, attempt.external_answer)
            if answer is not None and answer.kind == "report"
        ]
        if not artifacts:
            raise ValueError("report-review requires a review set or at least one report artifact")
        prepared = [prepare_blind_item(artifact, review_set_id=run.run_id) for artifact in artifacts]
        review = create_review_set(prepared, review_set_id=run.run_id)
        if review_decisions is not None:
            decisions = json.loads(Path(review_decisions).read_text(encoding="utf-8"))
            for item in decisions.get("reviews", []):
                review = add_review(review, item)
            for item in decisions.get("adjudications", []):
                review = append_adjudication(review, item)
            if not review_limitations(review, include_source_reveal=False):
                review = reveal_sources(review, prepared)
    review = validate_review_set(review)
    write_report_review_outputs(review, root)
    if prepared:
        write_json(root / "blind-views.json", blind_views(prepared))
    return {
        "status": "completed",
        "review_set_id": review.review_set_id,
        "blind_item_count": len(review.blind_items),
        "review_count": len(review.reviews),
        "adjudication_count": len(review.adjudications),
        "formal_conclusion_allowed": review.formal_conclusion_allowed,
        "output_dir": str(root),
    }


class BenchmarkPreflightError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(f"{code}: {message}")


class ExternalExecutionError(RuntimeError):
    pass


class _MissingKey(Exception):
    response = {"ResponseMetadata": {"HTTPStatusCode": 404}, "Error": {"Code": "NoSuchKey"}}


class _MemoryS3(S3Storage):
    """Offline S3-compatible double used only by the fake CLI path."""

    def __init__(self) -> None:
        super().__init__(endpoint="https://s3.example.com", bucket="offline", access_key="", secret_key="", secure=True)
        self.objects: dict[str, bytes] = {}

    @property
    def client(self):
        return self

    def put(self, key, data, *, content_type="", scope=None):
        payload = data if isinstance(data, bytes) else Path(data).read_bytes()
        self.objects[key] = payload
        import hashlib
        return {"key": key, "size_bytes": len(payload), "sha256": hashlib.sha256(payload).hexdigest()}

    def delete(self, key, *, scope=None):
        self.objects.pop(key, None)
        return True

    def head_object(self, *, Bucket, Key):
        if Key not in self.objects:
            raise _MissingKey()
        return {"ContentLength": len(self.objects[Key])}

    def list_prefix(self, prefix, *, scope=None):
        return [{"key": key} for key in self.objects if key.startswith(prefix)]

    def generate_presigned_url(self, operation, *, Params, ExpiresIn):
        signature_name = "X-Amz" + "-Signature"  # synthetic value, never a real signed URL
        return f"https://s3.example.com/offline/{Params['Key']}?{signature_name}=FAKE&X-Amz-Expires={ExpiresIn}"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _answer_artifact(attempt_id: str, answer: str, config: ExternalConfig) -> AnswerArtifact:
    import hashlib
    return AnswerArtifact(
        artifact_id=f"answer_{attempt_id}", attempt_id=attempt_id, side="external", kind="answer",
        text=answer, content_sha256=hashlib.sha256(answer.encode("utf-8")).hexdigest(),
        structured_facets={
            "conclusion": "external_ungraded", "entities": [],
            "detection_count": None, "unique_tracklet_count": None, "candidate_entity_count": None,
            "state": "unknown", "action_outcome": "unknown",
        },
        source_refs=[f"public-request:{attempt_id}"],
        provenance={
            "producer": "vlx-vr", "version": "external-api",
            "config_sha256": config.endpoint_fingerprint, "created_at": _now_iso(),
        },
        sanitization={"credentials_removed": True, "signed_urls_removed": True, "reasoning_text_removed": True},
        supersedes=[],
    )


def _manifest(
    result: Any,
    grant: Any,
    config: ExternalConfig,
    *,
    answer_ref: str | None,
    started_at: str,
    ended_at: str,
) -> ExternalCallManifest:
    return ExternalCallManifest(
        schema_version="044-external-call-manifest@1",
        external_attempt_id=result.external_attempt_id,
        public_request_id=result.public_request_id,
        endpoint_fingerprint=config.endpoint_fingerprint,
        model="vlx-vr",
        parameters_hash=config.parameters_hash,
        egress_grant=grant,
        status=result.status,
        answer_artifact_ref=answer_ref,
        sse_stats=result.stats,
        stop_status=result.stop_status,
        stop_error=LocalizedReason.model_validate(result.stop_error) if result.stop_error else None,
        late_result_status=result.late_result_status,
        usage=result.usage,
        created_at=started_at,
        ended_at=ended_at,
    )


def _write_external_outputs(
    root: Path,
    manifest: ExternalCallManifest,
    answer: AnswerArtifact | None,
    result: Any,
    elapsed_s: float,
) -> None:
    write_json(root / "external-call.json", manifest.model_dump(mode="json"))
    if answer is not None:
        write_json(root / "answer.json", answer.model_dump(mode="json"))
    write_json(root / "costs.json", external_cost(result.usage, wall_s=elapsed_s))
    write_bilingual_report(
        root,
        title_zh="VLX-VR 外部对照运行",
        title_en="VLX-VR External Benchmark Run",
        sections_zh=[
            f"状态：`{result.status}`；公开请求 ID：`{result.public_request_id or '未获得'}`。",
            f"答案字符 {result.stats.answer_chars}，丢弃推理字符 {result.stats.reasoning_chars_discarded}；临时外发副本状态 `{manifest.egress_grant.status}`。",
            "本结果只记录一次外部调用，不证明答案质量、双方相似度或 Harness 成熟度。",
        ],
        sections_en=[
            f"Status: `{result.status}`; public request ID: `{result.public_request_id or 'not received'}`.",
            f"Answer characters: {result.stats.answer_chars}; discarded reasoning characters: {result.stats.reasoning_chars_discarded}; temporary egress status: `{manifest.egress_grant.status}`.",
            "This is one external call record, not a quality, similarity, or Harness maturity conclusion.",
        ],
    )


def _run_fake_vlx(input_path: Path, output_dir: Path, *, case: str) -> dict[str, Any]:
    document = json.loads(input_path.read_text(encoding="utf-8"))
    cases = document.get("cases") or {}
    if case not in cases:
        raise ValueError(f"unknown fake SSE case: {case}")
    import hashlib
    media = b"synthetic offline media"
    media_hash = hashlib.sha256(media).hexdigest()
    transport = FakeVLXTransport([FakeStream([chunk.encode("utf-8") for chunk in cases[case]["chunks"]])])
    config = ExternalConfig(endpoint="https://api.example.com", api_key="fake")
    client = VLXClient(config, transport=transport)
    storage = _MemoryS3()
    egress = TemporaryMediaEgress(storage, quarantine_dir=output_dir / "quarantine", endpoint_validator=lambda url, settings: "")
    l0_document = json.loads((input_path.parent / "l0_attestations.json").read_text(encoding="utf-8"))
    attestation = dict(l0_document["valid"])
    attestation["source_content_sha256"] = media_hash
    attestation["duration_s"] = 12.0
    require_l0(attestation, source_content_sha256=media_hash, duration_s=12.0)
    approval = MediaApproval(
        tenant_id="tenant", user_id="user", case_id=case,
        attempt_id=f"external_{case}", approval_ref="synthetic_approval_ref",
        source_content_sha256=media_hash,
    )
    started_at = _now_iso()
    started = time.monotonic()

    def operation(url: str):
        return client.run(
            external_attempt_id=f"external_{case}",
            question="Synthetic benchmark question?",
            video_url=url,
        )

    result, grant = egress.run_with_egress(approval, media, operation)
    ended_at = _now_iso()
    elapsed = time.monotonic() - started
    answer = _answer_artifact(result.external_attempt_id, result.answer, config) if result.answer else None
    manifest = _manifest(result, grant, config, answer_ref=answer.artifact_id if answer else None, started_at=started_at, ended_at=ended_at)
    _write_external_outputs(output_dir, manifest, answer, result, elapsed)
    return {
        "status": result.status,
        "external_attempt_id": result.external_attempt_id,
        "public_request_id": result.public_request_id,
        "answer_artifact_ref": manifest.answer_artifact_ref,
        "egress_status": grant.status,
        "real_model_run": False,
        "output_dir": str(output_dir),
        "exit_code": 0 if result.ok else 3,
    }


def _real_storage(environ: Mapping[str, str]) -> S3Storage:
    endpoint = str(environ.get("PANOPTES_S3_ENDPOINT") or "").strip()
    bucket = str(environ.get("PANOPTES_S3_BUCKET") or "").strip()
    access = str(environ.get("PANOPTES_S3_ACCESS_KEY") or "").strip()
    secret = str(environ.get("PANOPTES_S3_SECRET_KEY") or "").strip()
    if not all((endpoint, bucket, access, secret)):
        raise BenchmarkPreflightError("storage_config_missing", "PANOPTES_S3_ENDPOINT/BUCKET/ACCESS_KEY/SECRET_KEY are required")
    return S3Storage(
        endpoint=endpoint, bucket=bucket, access_key=access, secret_key=secret,
        region=str(environ.get("PANOPTES_S3_REGION") or "us-east-1"),
        secure=str(environ.get("PANOPTES_S3_SECURE") or "1") not in {"0", "false", "False"},
    )


def _load_approval(path: Path | None, config: ExternalConfig, case_ids: list[str]) -> str:
    if path is None or not path.is_file():
        raise BenchmarkPreflightError("cost_approval_missing", "a hash-bound cost approval file is required")
    document = json.loads(path.read_text(encoding="utf-8"))
    estimate = document.get("cost_estimate")
    approval = document.get("cost_approval")
    if not isinstance(estimate, dict) or not isinstance(approval, dict):
        raise BenchmarkPreflightError("cost_approval_invalid", "cost_estimate and cost_approval objects are required")
    config_hash = run_fingerprint({
        "schema_version": "044-real-benchmark@1",
        "endpoint_fingerprint": config.endpoint_fingerprint,
        "case_ids": case_ids,
    })
    authorization = authorize_cost(config_hash=config_hash, cost_estimate=estimate, cost_approval=approval)
    if not authorization.allowed:
        raise BenchmarkPreflightError("cost_approval_invalid", ", ".join(authorization.issues))
    return str(authorization.approval_ref)


def _real_cases(document: Mapping[str, Any], environ: Mapping[str, str]) -> list[dict[str, Any]]:
    raw_cases = document.get("cases")
    if not isinstance(raw_cases, list) or not 1 <= len(raw_cases) <= 20:
        raise BenchmarkPreflightError("media_approval_invalid", "real mode requires 1–20 approved cases")
    root_value = str(environ.get("PANOPTES_BENCHMARK_MEDIA_ROOT") or "").strip()
    if not root_value:
        raise BenchmarkPreflightError("media_root_missing", "PANOPTES_BENCHMARK_MEDIA_ROOT is required")
    media_root = Path(root_value).resolve()
    prepared: list[dict[str, Any]] = []
    import hashlib
    for raw in raw_cases:
        if not isinstance(raw, dict):
            raise BenchmarkPreflightError("media_approval_invalid", "each case must be an object")
        attempt_id = str(raw.get("external_attempt_id") or "")
        case_id = str(raw.get("case_id") or "")
        tenant_id = str(raw.get("tenant_id") or "")
        user_id = str(raw.get("user_id") or "")
        approval_ref = str(raw.get("media_approval_ref") or "")
        question = str(raw.get("question") or "")
        if not all((attempt_id, case_id, tenant_id, user_id, approval_ref, question)):
            raise BenchmarkPreflightError("media_approval_invalid", f"case {case_id or attempt_id} lacks scope, approval or question")
        source_path = Path(str(raw.get("source_path") or "")).resolve()
        if not source_path.is_relative_to(media_root) or not source_path.is_file():
            raise BenchmarkPreflightError("media_path_blocked", f"case {case_id} source_path is outside the approved media root")
        digest = hashlib.sha256()
        with source_path.open("rb") as handle:
            while chunk := handle.read(1024 * 1024):
                digest.update(chunk)
        source_hash = digest.hexdigest()
        if source_hash != raw.get("source_content_sha256"):
            raise BenchmarkPreflightError("media_hash_mismatch", f"case {case_id} content hash does not match approval")
        duration_s = raw.get("duration_s")
        if not isinstance(duration_s, (int, float)) or isinstance(duration_s, bool) or duration_s <= 0:
            raise BenchmarkPreflightError("media_duration_invalid", f"case {case_id} has invalid duration")
        try:
            require_l0(raw.get("l0_attestation"), source_content_sha256=source_hash, duration_s=float(duration_s))
        except L0BlockedError as error:
            raise BenchmarkPreflightError(error.code, f"case {case_id} failed L0 attestation") from error
        prepared.append({
            **raw,
            "approval": MediaApproval(
                tenant_id=tenant_id, user_id=user_id, case_id=case_id,
                attempt_id=attempt_id, approval_ref=approval_ref,
                source_content_sha256=source_hash, task_id=raw.get("task_id"),
            ),
            "source_path": source_path,
            "source_content_sha256": source_hash,
        })
    return prepared


def _run_real_vlx(
    input_path: Path,
    output_dir: Path,
    *,
    cost_approval: Path | None,
    environ: Mapping[str, str] | None = None,
    settings: Any = None,
) -> dict[str, Any]:
    env = os.environ if environ is None else environ
    document = json.loads(input_path.read_text(encoding="utf-8"))
    try:
        config = ExternalConfig.from_env(env, settings=settings)
    except ExternalConfigError as error:
        raise BenchmarkPreflightError(error.code, str(error)) from error
    cases = _real_cases(document, env)
    approval_ref = _load_approval(cost_approval, config, [case["case_id"] for case in cases])
    try:
        storage = _real_storage(env)
        egress = TemporaryMediaEgress(storage, quarantine_dir=output_dir / "quarantine", settings=settings)
        egress.preflight()
    except MediaEgressError as error:
        raise BenchmarkPreflightError(error.code, error.reason.detail_en) from error
    client = VLXClient(config, transport=RequestsVLXTransport())
    results: list[dict[str, Any]] = []
    for case in cases:
        started_at = _now_iso()
        started = time.monotonic()
        try:
            result, grant = egress.run_with_egress(
                case["approval"], case["source_path"],
                lambda url, case=case: client.run(
                    external_attempt_id=case["external_attempt_id"], question=case["question"], video_url=url,
                ),
                content_type="video/mp4",
            )
        except Exception as error:
            raise ExternalExecutionError(f"external execution or cleanup failed for {case['case_id']}: {type(error).__name__}") from error
        ended_at = _now_iso()
        elapsed = time.monotonic() - started
        answer = _answer_artifact(result.external_attempt_id, result.answer, config) if result.answer else None
        manifest = _manifest(result, grant, config, answer_ref=answer.artifact_id if answer else None, started_at=started_at, ended_at=ended_at)
        case_dir = output_dir / case["case_id"]
        case_dir.mkdir(parents=True, exist_ok=True)
        _write_external_outputs(case_dir, manifest, answer, result, elapsed)
        results.append({"case_id": case["case_id"], "status": result.status, "answer_artifact_ref": manifest.answer_artifact_ref})
    return {
        "status": "completed" if all(result["status"] == "completed" for result in results) else "partial",
        "case_count": len(results),
        "results": results,
        "cost_approval_ref": approval_ref,
        "real_model_run": True,
        "output_dir": str(output_dir),
        "exit_code": 0 if all(result["status"] == "completed" for result in results) else 3,
    }


def run_vlx(
    input_path: str | Path,
    output_dir: str | Path,
    *,
    real: bool = False,
    case: str = "normal",
    cost_approval: str | Path | None = None,
    environ: Mapping[str, str] | None = None,
    settings: Any = None,
) -> dict[str, Any]:
    root = Path(output_dir)
    root.mkdir(parents=True, exist_ok=True)
    source = Path(input_path)
    if real:
        return _run_real_vlx(
            source, root,
            cost_approval=Path(cost_approval) if cost_approval else None,
            environ=environ,
            settings=settings,
        )
    return _run_fake_vlx(source, root, case=case)


__all__ = [
    "BenchmarkPreflightError", "ExternalExecutionError", "load_run", "run_harness_audit",
    "run_quality", "run_report_review", "run_similarity", "run_vlx",
]
