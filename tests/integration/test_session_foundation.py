"""043 T024 foundational architecture and behavior gates.

These are the integration-facing copies of the canonical tests; the fixtures remain
single-source in their owning modules and are not duplicated here.
"""
from integration.test_session_single_loop import (  # noqa: F401
    test_core_five_families_follow_up_and_delivery_share_one_session,
    test_zero_legacy_router_calls_counterexample,
)
from integration.test_session_service import (  # noqa: F401
    test_resume_rebuilds_after_seq_without_replaying_side_effects_and_is_idempotent,
    test_turns_keep_session_id_and_duplicate_submission_has_no_second_execution,
)
from integration.test_session_compound_tools import (  # noqa: F401
    test_all_families_write_actual_steps_artifacts_coverage_and_cost_to_session,
    test_planned_child_is_not_executed_or_counted_as_completed,
    test_registry_exposes_all_five_decomposable_production_descriptors,
)
from unit.session.test_cost_integration import (  # noqa: F401
    test_tool_internal_vlm_and_decode_enter_same_041_budget_ledger,
)
from unit.session.test_coverage_truth import (  # noqa: F401
    test_101_seconds_12_frames_never_supports_strong_negative,
)
