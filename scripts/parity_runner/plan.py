"""Load, cross-check and render the current 043 preflight/approval contract."""
from __future__ import annotations

import os
import shlex
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

from .acceptance import build_tool_execution_policy
from .common import (
    canonical_json_bytes,
    canonical_sha256,
    lexists,
    load_json,
    repo_relative,
    require,
    sha256_bytes,
    sha256_file,
    valid_hex,
    valid_id,
)
from .readiness import enforcement_blockers, offline_mechanisms

DEFAULT_PREFLIGHT = "specs/043-unified-investigation-session/eval/real-run-preflight-v2.json"
DEFAULT_APPROVAL = "specs/043-unified-investigation-session/eval/real-run-budget-approval-v1.json"
EXPECTED_UNITS = (
    "traffic",
    "flow_stats",
    "zone",
    "rail",
    "superpod_video",
    "superpod_image",
    "film_build",
    "unified_dialogue",
)
EXPECTED_FLOW_ATTEMPTS = (
    "flow-stats-current-a",
    "flow-stats-current-b-deterministic-rerun",
)
ADDITIVE_TOTAL_CAPS = (
    "logical_calls",
    "http_attempts",
    "input_tokens",
    "output_tokens",
    "model_input_frames_without_retry",
    "model_input_frames_with_retries",
    "local_decode_render_frames",
    "cpu_seconds",
    "decode_seconds",
    "wall_seconds",
    "storage_bytes",
)
MAX_TOTAL_CAPS = (
    "retry_whole_unit",
    "deterministic_rerun_count",
    "max_inflight_model_calls",
    "max_queued_work_items",
    "max_single_response_tokens",
    "max_single_response_bytes",
    "max_single_response_seconds",
)
SENSITIVE_PARAMETER_NAMES = frozenset({
    "user_prompt", "prompt", "authorization", "body", "api_key", "token", "secret", "password",
})


@dataclass(frozen=True)
class LinkedDocuments:
    root: Path
    preflight_path: Path
    approval_path: Path
    preflight: dict[str, Any]
    approval: dict[str, Any]
    preflight_sha256: str
    approval_sha256: str


def _decimal(value: Any) -> Decimal:
    require(
        not isinstance(value, bool) and isinstance(value, (int, float)),
        "CAP_NOT_NUMERIC",
        "所有 cap 必须是数值。",
        "Every cap must be numeric.",
    )
    result = Decimal(str(value))
    require(
        result.is_finite() and result >= 0,
        "CAP_NOT_FINITE_NONNEGATIVE",
        "所有 cap 必须是有限非负数。",
        "Every cap must be finite and non-negative.",
    )
    return result


def _same_number(left: Any, right: Any) -> bool:
    return _decimal(left) == _decimal(right)


def _require_unit_ids(units: Any, expected: tuple[str, ...], code: str) -> list[dict[str, Any]]:
    require(isinstance(units, list) and all(isinstance(item, dict) for item in units), code,
            "单元清单结构无效。", "The unit list is invalid.")
    require(tuple(item.get("unit_id") for item in units) == expected, code,
            "8 个单元或其串行顺序与当前契约不符。",
            "The eight units or their serial order differ from the current contract.")
    return units


def _validate_shared_opsis_acceptance(preflight_unit: dict[str, Any], approval_unit: dict[str, Any]) -> None:
    expected_keys = {"when_p2_candidates_nonempty", "when_p2_candidates_empty", "additional"}
    preflight_acceptance = preflight_unit.get("shared_opsis_acceptance")
    require(
        isinstance(preflight_acceptance, dict) and set(preflight_acceptance) == expected_keys
        and preflight_acceptance == approval_unit.get("shared_opsis_acceptance"),
        "SHARED_OPSIS_ACCEPTANCE_MISMATCH",
        "shared_opsis_acceptance 缺失或 preflight/approval 不一致。",
        "shared_opsis_acceptance is missing or differs between preflight and approval.",
    )
    parameters = preflight_unit["execution"]["parameters"]
    caps = preflight_unit["caps"]
    require(
        caps.get("legacy_orchestrator_call_budget") == 41
        and parameters.get("min_call_budget") == 41
        and parameters.get("max_calls_per_minute") == 40
        and caps.get("p2_shared_opsis_max_iterations") == 4
        and parameters.get("p2_shared_opsis_max_iterations") == 4
        and caps.get("p2_vqa_calls") == 0
        and parameters.get("p2_vqa_calls") == 0
        and caps.get("logical_calls") == 44
        and caps.get("http_attempts") == 133,
        "TRAFFIC_CALL_SHAPE_MISMATCH",
        "traffic 必须保持 40 direct + shared Opsis(1 run/1–4模型)，P2 VQA=0。",
        "Traffic must keep 40 direct calls plus shared Opsis (one run/1–4 model calls), with P2 VQA=0.",
    )


def validate_contract(preflight: dict[str, Any], approval: dict[str, Any]) -> None:
    """Pure structural/arithmetic validation; performs no filesystem or model access."""
    require(
        preflight.get("schema_version") == "043-real-run-preflight@2"
        and approval.get("schema_version") == "043-real-run-budget-approval@1"
        and preflight.get("feature") == approval.get("feature") == "043-unified-investigation-session"
        and preflight.get("task_id") == approval.get("task_id") == "T005",
        "CONTRACT_IDENTITY_MISMATCH",
        "preflight/approval 的 schema、feature 或 task_id 不符。",
        "Preflight/approval schema, feature or task_id mismatch.",
    )
    contract = preflight.get("controlled_runner_contract") or {}
    units = _require_unit_ids(preflight.get("units"), EXPECTED_UNITS, "UNIT_ORDER_MISMATCH")
    approval_units_list = approval.get("units") or []
    require(
        isinstance(approval_units_list, list)
        and {item.get("unit_id") for item in approval_units_list if isinstance(item, dict)} == set(EXPECTED_UNITS),
        "APPROVAL_UNIT_SET_MISMATCH",
        "approval 单元集合不完整。",
        "The approval unit set is incomplete.",
    )
    approval_units = {item["unit_id"]: item for item in approval_units_list}
    require(
        tuple(contract.get("serial_unit_order") or []) == EXPECTED_UNITS
        and tuple(contract.get("flow_attempt_order") or []) == EXPECTED_FLOW_ATTEMPTS
        and contract.get("may_run_now") is False
        and preflight.get("real_run_performed") is False
        and (approval.get("approval_semantics") or {}).get("may_run_now") is False,
        "SERIAL_OR_CURRENT_STATUS_MISMATCH",
        "串行顺序或当前 may_run_now=false 状态不符。",
        "Serial order or the current may_run_now=false status differs.",
    )
    attempt_total = 0
    seen_attempts: set[str] = set()
    for unit in units:
        unit_id = unit["unit_id"]
        approval_unit = approval_units[unit_id]
        execution = unit.get("execution") or {}
        attempts = unit.get("attempt_ids")
        require(
            isinstance(attempts, list) and attempts
            and attempts == execution.get("attempt_ids")
            and all(valid_id(value) for value in attempts)
            and len(set(attempts)) == len(attempts),
            "ATTEMPT_IDS_MISMATCH",
            f"{unit_id} 的 attempt_ids 不一致或无效。",
            f"{unit_id} attempt_ids are inconsistent or invalid.",
        )
        require(not seen_attempts.intersection(attempts), "DUPLICATE_ATTEMPT_ID",
                "attempt_id 必须全局唯一。", "attempt_id values must be globally unique.")
        seen_attempts.update(attempts)
        attempt_total += len(attempts)
        if unit_id == "flow_stats":
            require(tuple(attempts) == EXPECTED_FLOW_ATTEMPTS, "FLOW_AB_ORDER_MISMATCH",
                    "flow_stats 必须严格 A→B。", "flow_stats must run strictly A then B.")
            require(unit.get("caps", {}).get("deterministic_rerun_count") == 1
                    and (execution.get("parameters") or {}).get("deterministic_rerun_count") == 1,
                    "FLOW_RERUN_COUNT_MISMATCH", "flow_stats 只允许一次确定性重跑。",
                    "flow_stats permits exactly one deterministic rerun.")
            require("report.html" not in (execution.get("required_outputs") or []),
                    "FLOW_OUTPUT_SCOPE_MISMATCH", "flow_stats 不得要求不存在的 report.html。",
                    "flow_stats must not require the nonexistent report.html.")
        else:
            require(len(attempts) == 1, "UNEXPECTED_UNIT_RERUN",
                    "除 flow_stats 外不得整单元重跑。",
                    "No whole-unit rerun is allowed outside flow_stats.")
        caps = unit.get("caps")
        require(isinstance(caps, dict) and caps == approval_unit.get("caps"),
                "UNIT_CAPS_MISMATCH", f"{unit_id} 的 preflight/approval caps 不一致。",
                f"{unit_id} preflight/approval caps differ.")
        for key, value in caps.items():
            if key == "budget_overshoot_allowed":
                require(value is False, "OVERSHOOT_ALLOWED", "不得允许预算超量。",
                        "Budget overshoot cannot be allowed.")
            else:
                _decimal(value)
        require(caps.get("retry_whole_unit") == 0, "WHOLE_UNIT_RETRY_NOT_ALLOWED",
                "retry_whole_unit 必须为 0。", "retry_whole_unit must be zero.")
        if unit_id == "traffic":
            _validate_shared_opsis_acceptance(unit, approval_unit)
        if unit_id == "superpod_video":
            require(caps.get("conditional_hedge_clones") == 0
                    and (execution.get("parameters") or {}).get("hedge_clones") == 0,
                    "SUPERPOD_HEDGE_NOT_ZERO", "superpod hedge clones 必须为 0。",
                    "Superpod hedge clones must be zero.")
        if unit_id == "film_build":
            parameters = execution.get("parameters") or {}
            require(caps.get("logical_calls") == 0 and caps.get("http_attempts") == 0
                    and parameters.get("semantic_calls") == 0
                    and parameters.get("cards") is False and parameters.get("act_titles") is False,
                    "FILM_ZERO_TOKEN_SCOPE_MISMATCH", "film 只能是当前零 token run_build。",
                    "Film is limited to the current zero-token run_build.")
            require(isinstance(unit.get("structural_acceptance"), dict),
                    "FILM_STRUCTURE_GATE_MISSING", "film 缺少结构验收。",
                    "Film structural acceptance is missing.")
        if unit_id == "unified_dialogue":
            policy = build_tool_execution_policy(unit)
            require(policy["allowed_tool_ids"] == list(approval_unit.get("allowed_tool_ids") or [])
                    and policy["required_tool_call_counts"] == dict(approval_unit.get("required_tool_call_counts") or {})
                    and "require_direct_visual=true" in str(approval_unit.get("tool_access_policy") or ""),
                    "UNIFIED_POLICY_DOCUMENT_MISMATCH",
                    "unified 工具策略在 preflight/approval 间不一致。",
                    "Unified tool policy differs between preflight and approval.")
            parameters = execution.get("parameters") or {}
            require(parameters.get("preplan_model_calls") == 0
                    and parameters.get("crop_model_calls") == 0
                    and parameters.get("agent_max_iterations") == 5
                    and parameters.get("agent_evidence_frames") == 12
                    and parameters.get("agent_evidence_frames_max") == 12
                    and parameters.get("inspect_fps") == 0,
                    "UNIFIED_PARAMETERS_MISMATCH", "unified preplan/帧数/crop 参数不符。",
                    "Unified preplan/frame/crop parameters differ.")
    require(len(units) == 8 and attempt_total == 9, "UNIT_ATTEMPT_COUNT_MISMATCH",
            "必须恰好 8 单元、9 attempts。", "Exactly eight units and nine attempts are required.")
    total = preflight.get("conditional_total_budget")
    require(total == approval.get("conditional_totals"), "TOTAL_DOCUMENT_MISMATCH",
            "总预算在 preflight/approval 间不一致。",
            "Total budget differs between preflight and approval.")
    require(total.get("physical_units") == 8 and total.get("planned_attempts") == 9
            and total.get("retry_whole_unit") == 0 and total.get("deterministic_rerun_count") == 1
            and total.get("budget_overshoot_allowed") is False,
            "TOTAL_SHAPE_MISMATCH", "总单元/attempt/重跑数字不符。",
            "Total unit/attempt/rerun counts differ.")
    for key in ADDITIVE_TOTAL_CAPS:
        expected = sum((_decimal(unit["caps"].get(key, 0)) for unit in units), Decimal(0))
        require(_decimal(total.get(key)) == expected, "TOTAL_CAP_ARITHMETIC_MISMATCH",
                f"总 cap 算术不符：{key}。", f"Total cap arithmetic mismatch: {key}.")
    for key in MAX_TOTAL_CAPS:
        values = [_decimal(unit["caps"].get(key, 0)) for unit in units]
        expected = sum(values, Decimal(0)) if key == "deterministic_rerun_count" else max(values)
        require(_decimal(total.get(key)) == expected, "TOTAL_CAP_ARITHMETIC_MISMATCH",
                f"总 cap 算术不符：{key}。", f"Total cap arithmetic mismatch: {key}.")
    injections = "\n".join(contract.get("required_offline_fault_injections") or [])
    require("第41次" in injections and "第5个模型" in injections
            and "P2 inspect_evidence_frame/VQA>0" in injections
            and "motion_map/posture" in injections,
            "FAULT_INJECTION_CONTRACT_MISMATCH", "当前故障注入契约不完整。",
            "The current fault-injection contract is incomplete.")


def load_linked_documents(root: Path, preflight_path: Path | None = None,
                          approval_path: Path | None = None) -> LinkedDocuments:
    root = root.resolve()
    preflight_path = (preflight_path or repo_relative(root, DEFAULT_PREFLIGHT, "PREFLIGHT_PATH_INVALID")).resolve()
    approval_path = (approval_path or repo_relative(root, DEFAULT_APPROVAL, "APPROVAL_PATH_INVALID")).resolve()
    preflight = load_json(preflight_path)
    approval = load_json(approval_path)
    require(isinstance(preflight, dict) and isinstance(approval, dict), "CONTRACT_NOT_OBJECT",
            "preflight/approval 必须是 JSON object。",
            "Preflight and approval must be JSON objects.")
    preflight_sha = sha256_file(preflight_path)
    approval_sha = sha256_file(approval_path)
    source = approval.get("source_preflight") or {}
    require(
        repo_relative(root, str(source.get("path") or ""), "PREFLIGHT_LINK_INVALID").resolve() == preflight_path
        and source.get("required_unchanged_sha256") == preflight_sha
        and valid_hex(source.get("required_unchanged_sha256")),
        "PREFLIGHT_SHA_LINK_MISMATCH",
        "approval 链接的 preflight SHA 与当前文件不符。",
        "The approval-linked preflight SHA does not match the current file.",
    )
    require(
        repo_relative(root, str((preflight.get("budget_approval") or {}).get("path") or ""),
                      "APPROVAL_LINK_INVALID").resolve() == approval_path,
        "APPROVAL_LINK_MISMATCH",
        "preflight 的 approval 路径链接不符。",
        "The preflight approval-path link does not match.",
    )
    require(
        repo_relative(root, str((approval.get("approval_semantics") or {}).get("budget_file_path") or ""),
                      "APPROVAL_SELF_LINK_INVALID").resolve() == approval_path,
        "APPROVAL_SELF_LINK_MISMATCH",
        "approval 的自链接路径不符。",
        "The approval self-link path does not match.",
    )
    validate_contract(preflight, approval)
    return LinkedDocuments(root, preflight_path, approval_path, preflight, approval,
                           preflight_sha, approval_sha)


def _attempt_caps(unit: dict[str, Any]) -> list[dict[str, Any]]:
    caps = unit["caps"]
    attempts = unit["attempt_ids"]
    if len(attempts) == 1:
        return [dict(caps)]
    require(unit["unit_id"] == "flow_stats" and len(attempts) == 2,
        "INVALID_ATTEMPT_CAP_SPLIT", "只有 flow_stats 可以拆分 A/B cap。",
        "Only flow_stats may split caps across A/B attempts.")
    output: list[dict[str, Any]] = []
    for _ in attempts:
        allocated: dict[str, Any] = {}
        for key, value in caps.items():
            if key in ADDITIVE_TOTAL_CAPS:
                half = _decimal(value) / Decimal(2)
                allocated[key] = int(half) if half == half.to_integral_value() else float(half)
            else:
                allocated[key] = value
        output.append(allocated)
    for key in ADDITIVE_TOTAL_CAPS:
        require(sum((_decimal(item[key]) for item in output), Decimal(0)) == _decimal(caps[key]),
                "ATTEMPT_CAP_SPLIT_MISMATCH", "A/B cap 拆分后不守恒。",
                "A/B cap allocation is not conserved.")
    return output


def _media_overrides(path: Path | None) -> dict[str, str]:
    if path is None:
        return {}
    raw = load_json(path)
    require(isinstance(raw, dict), "MEDIA_MAP_NOT_OBJECT", "媒体映射必须是 object。",
            "The media map must be an object.")
    result: dict[str, str] = {}
    for unit_id, value in raw.items():
        if isinstance(value, dict):
            value = value.get("path")
        require(isinstance(value, str) and value, "MEDIA_MAP_PATH_INVALID",
                "媒体映射路径无效。", "A media-map path is invalid.")
        result[str(unit_id)] = value
    return result


def _resolve_media(root: Path, unit: dict[str, Any], media_root: Path | None,
                   overrides: dict[str, str]) -> Path:
    unit_id = unit["unit_id"]
    original = str((unit.get("media") or {}).get("path") or "")
    if unit_id in overrides:
        candidate = Path(overrides[unit_id])
        return (root / candidate).resolve() if not candidate.is_absolute() else candidate.resolve()
    relative = repo_relative(root, original, "MEDIA_PATH_INVALID")
    return (media_root.resolve() / relative.relative_to(root.resolve())).resolve() if media_root else relative


def _entrypoint(entrypoint: str, media: Path, attempt_dir: Path, attempt_id: str,
                unit_id: str) -> tuple[list[str], dict[str, str]]:
    if unit_id == "unified_dialogue":
        return [], {}
    rendered = (entrypoint.replace("{media}", os.fspath(media))
                .replace("{attempt_dir}", os.fspath(attempt_dir))
                .replace("{attempt_id}", attempt_id))
    require("{" not in rendered and "}" not in rendered, "UNRESOLVED_ENTRYPOINT_PLACEHOLDER",
            "entrypoint 仍有未解析占位符。", "The entrypoint has an unresolved placeholder.")
    argv = shlex.split(rendered)
    env: dict[str, str] = {}
    while argv and "=" in argv[0] and not argv[0].startswith("="):
        key, value = argv.pop(0).split("=", 1)
        require(key == "PYTHONPATH", "ENTRYPOINT_ENV_NOT_ALLOWED",
                "entrypoint 只允许 PYTHONPATH 环境覆盖。",
                "Only PYTHONPATH overrides are allowed in an entrypoint.")
        env[key] = value
    require(bool(argv), "EMPTY_ENTRYPOINT", "entrypoint 不能为空。", "The entrypoint is empty.")
    return argv, env


def materialize_zones(attempt_dir: Path, zones: Any, expected_sha256: str) -> Path:
    """Write zones.json from the original parameter value and verify its exact SHA."""
    require(valid_hex(expected_sha256), "ZONES_SHA_INVALID",
            "zones.json 期望 SHA 无效。", "The expected zones.json SHA is invalid.")
    require(attempt_dir.is_dir() and not attempt_dir.is_symlink(), "ATTEMPT_DIR_INVALID",
            "zones 只能写入新建的真实 attempt_dir。",
            "Zones can only be written into a fresh, real attempt_dir.")
    path = attempt_dir / "zones.json"
    require(not lexists(path), "ZONES_FILE_ALREADY_EXISTS",
            "zones.json 不得复用或覆盖。", "zones.json cannot be reused or overwritten.")
    payload = canonical_json_bytes(zones)
    require(sha256_bytes(payload) == expected_sha256, "ZONES_SHA_MISMATCH",
            "zones 原值生成的 SHA 不符，拒绝启动。",
            "The SHA generated from the original zones value differs; execution is denied.")
    with path.open("xb") as handle:
        handle.write(payload)
    require(sha256_file(path) == expected_sha256, "ZONES_SHA_MISMATCH",
            "zones.json 落盘 SHA 不符。", "The persisted zones.json SHA differs.")
    return path


def build_plan(documents: LinkedDocuments, *, run_id: str = "dry-run",
               output_root: Path | None = None, media_root: Path | None = None,
               media_map_path: Path | None = None, verify_media: bool = True,
               verify_attempt_dirs: bool = True) -> dict[str, Any]:
    require(valid_id(run_id), "RUN_ID_INVALID", "run_id 无效。", "Invalid run_id.")
    root = documents.root
    contract = documents.preflight["controlled_runner_contract"]
    template = str(contract["output_root"])
    overrides = _media_overrides(media_map_path)
    require(set(overrides).issubset(EXPECTED_UNITS), "MEDIA_MAP_UNKNOWN_UNIT",
            "媒体映射含未知单元。", "The media map contains an unknown unit.")
    attempts_out: list[dict[str, Any]] = []
    media_cache: dict[Path, str] = {}
    ordinal = 0
    for unit in documents.preflight["units"]:
        unit_id = unit["unit_id"]
        media = _resolve_media(root, unit, media_root, overrides)
        expected_sha = str((unit.get("media") or {}).get("sha256") or "")
        require(valid_hex(expected_sha), "MEDIA_SHA_INVALID", "媒体期望 SHA 无效。",
                "The expected media SHA is invalid.")
        if verify_media:
            if media not in media_cache:
                require(media.is_file() and not media.is_symlink(), "MEDIA_MISSING_OR_SYMLINK",
                        "媒体不存在、不是普通文件或为符号链接。",
                        "Media is missing, not a regular file, or is a symlink.")
                media_cache[media] = sha256_file(media)
            require(media_cache[media] == expected_sha, "MEDIA_SHA_MISMATCH",
                    f"{unit_id} 媒体 SHA 不符。", f"{unit_id} media SHA mismatch.")
        for attempt_id, caps in zip(unit["attempt_ids"], _attempt_caps(unit), strict=True):
            ordinal += 1
            if output_root is None:
                attempt_dir = Path((root / template).as_posix().format(
                    run_id=run_id, unit_id=unit_id, attempt_id=attempt_id)).resolve()
            else:
                attempt_dir = (output_root.resolve() / run_id / unit_id / attempt_id).resolve()
            if verify_attempt_dirs:
                require(not lexists(attempt_dir), "ATTEMPT_DIR_ALREADY_EXISTS",
                        "每个 attempt_dir 必须事先不存在。",
                        "Every attempt_dir must not already exist.")
            argv, env = _entrypoint(str((unit.get("execution") or {}).get("entrypoint") or ""),
                                    media, attempt_dir, attempt_id, unit_id)
            parameters = dict((unit.get("execution") or {}).get("parameters") or {})
            zones = parameters.get("zones")
            zones_sha = canonical_sha256(zones) if zones is not None else None
            safe_parameters = {key: value for key, value in parameters.items()
                               if key not in SENSITIVE_PARAMETER_NAMES}
            item: dict[str, Any] = {
                "ordinal": ordinal,
                "unit_id": unit_id,
                "attempt_id": attempt_id,
                "attempt_dir": os.fspath(attempt_dir),
                "attempt_dir_must_not_exist": True,
                "entrypoint_argv": argv,
                "entrypoint_env": env,
                "helper": "scripts/run_unified_parity_attempt.py" if unit_id == "unified_dialogue" else None,
                "media": {
                    "path": os.fspath(media),
                    "expected_sha256": expected_sha,
                    "verified": verify_media,
                },
                "caps": caps,
                "parameters_sha256_without_prompt": canonical_sha256(safe_parameters),
                "required_outputs": list((unit.get("execution") or {}).get("required_outputs") or []),
                "zones_sha256": zones_sha,
                "retry_whole_unit": 0,
                "best_of_n": False,
            }
            if unit_id == "flow_stats":
                item["deterministic_pair"] = list(EXPECTED_FLOW_ATTEMPTS)
                item["normalized_ledger_diff_required"] = True
            if unit_id == "traffic":
                item["shared_opsis_acceptance_required"] = True
                item["direct_window_call_cap"] = 40
                item["shared_opsis_model_call_cap"] = 4
                item["p2_vqa_call_cap"] = 0
            if unit_id == "unified_dialogue":
                item["tool_execution_policy"] = build_tool_execution_policy(unit)
                item["answer_with_fallback_allowed"] = False
                item["second_turn_allowed"] = False
            attempts_out.append(item)
    return {
        "schema_version": "043-controlled-parity-plan@1",
        "mode": "PLAN_DRY_RUN",
        "status": "PLAN_VALID_NO_MODEL_CALLS",
        "real_run_status": "REAL_RUN_BLOCKED_NOT_FULLY_ENFORCED",
        "may_run_now": False,
        "feature": "043-unified-investigation-session",
        "task_id": "T005",
        "run_id": run_id,
        "preflight": {
            "path": os.fspath(documents.preflight_path),
            "sha256": documents.preflight_sha256,
        },
        "approval": {
            "path": os.fspath(documents.approval_path),
            "sha256": documents.approval_sha256,
        },
        "physical_units": 8,
        "planned_attempts": 9,
        "serial_unit_order": list(EXPECTED_UNITS),
        "serial_attempt_order": [f"{item['unit_id']}/{item['attempt_id']}" for item in attempts_out],
        "flow_attempt_order": list(EXPECTED_FLOW_ATTEMPTS),
        "total_caps": documents.preflight["conditional_total_budget"],
        "attempts": attempts_out,
        "model_calls_created": 0,
        "subprocesses_created": 0,
        "attempt_dirs_created": False,
        "prompt_persisted": False,
        "authorization_persisted": False,
        "request_body_persisted": False,
        "enforcement_blockers": enforcement_blockers(),
        "offline_mechanisms": offline_mechanisms(),
    }
