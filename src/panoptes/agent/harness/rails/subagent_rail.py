"""045 T035: SubagentRail for tenant/budget-isolated visual sub-investigations.

Delegates isolated window/source checks through ``MultiSourceCoordinator`` and
``EvidenceGraph.merge_source_graph`` (FR-010):
- Strictly inherits parent ``tenant_id + user_id`` and restricts ``source_ids`` to a
  subset of parent ``authorized_source_ids`` (unauthorized sources raise ``scope_denied``
  with 404 semantics).
- Slices a bounded ``allocated_budget`` from the parent ``BudgetLedger`` remaining quota.
- Merges child ``EvidenceGraph`` back via ``merge_source_graph`` so child Claims remain
  ``suspected`` / ``body_eligible=False`` and conflicts are preserved.
"""
from __future__ import annotations

import uuid
from typing import Any, Callable, Mapping, Sequence

from . import RailTraceEmitter

try:
    from openjiuwen.core.single_agent.rail.base import AgentRail as _BaseAgentRail
except Exception:  # pragma: no cover - SDK-less fallback
    class _BaseAgentRail:  # type: ignore[no-redef]
        pass


class SubagentScopeError(PermissionError):
    """Raised when a subagent requests a tenant, user, or source outside parent scope."""

    def __init__(self, code: str = "scope_denied", status: int = 404) -> None:
        super().__init__(code)
        self.code = code
        self.status = status


class SubagentRail(_BaseAgentRail):
    """Spawn bounded, tenant-isolated sub-investigations and merge unconfirmed graphs."""

    def __init__(
        self,
        *,
        parent_investigation_id: str,
        parent_run_id: str,
        tenant_id: str,
        user_id: str,
        authorized_source_ids: Sequence[str],
        trace_emitter: RailTraceEmitter | None = None,
    ) -> None:
        super().__init__()
        if not str(tenant_id or "").strip() or not str(user_id or "").strip():
            raise ValueError("SubagentRail requires non-empty tenant_id and user_id")
        self.parent_investigation_id = str(parent_investigation_id)
        self.parent_run_id = str(parent_run_id)
        self.tenant_id = str(tenant_id)
        self.user_id = str(user_id)
        self.authorized_source_ids = tuple(dict.fromkeys(str(s) for s in authorized_source_ids if str(s)))
        if not self.authorized_source_ids:
            raise ValueError("SubagentRail requires at least one authorized_source_id")
        self.trace_emitter = trace_emitter
        self.leases: list[dict[str, Any]] = []

    def create_lease(
        self,
        *,
        requested_source_ids: Sequence[str],
        parent_remaining_budget: Mapping[str, Any],
        objective_zh: str,
        objective_en: str,
        requested_tenant_id: str | None = None,
        requested_user_id: str | None = None,
        budget_fraction: float | None = None,
        shard_count: int | None = None,
        shard_index: int | None = None,
        shard_weight: float | None = None,
        total_weight: float | None = None,
        working_set_revision: int = 1,
    ) -> dict[str, Any]:
        if requested_tenant_id is not None and str(requested_tenant_id) != self.tenant_id:
            raise SubagentScopeError("scope_denied", status=404)
        if requested_user_id is not None and str(requested_user_id) != self.user_id:
            raise SubagentScopeError("scope_denied", status=404)

        req_sources = tuple(dict.fromkeys(str(s) for s in requested_source_ids if str(s)))
        if not req_sources or not set(req_sources).issubset(set(self.authorized_source_ids)):
            raise SubagentScopeError("scope_denied", status=404)

        # 059 T024: Support non-geometric explicit shard / weight quotas without breaking legacy 055 single-call 0.5 default
        quota_mode = "default_half"
        if budget_fraction is not None:
            raw_frac = float(budget_fraction)
            quota_mode = "explicit_fraction"
        elif shard_weight is not None and total_weight is not None and float(total_weight) > 0.0:
            raw_frac = float(shard_weight) / float(total_weight)
            quota_mode = "weighted_shard"
        elif shard_count is not None and int(shard_count) >= 1:
            raw_frac = 1.0 / float(max(1, int(shard_count)))
            quota_mode = "equal_shards"
        else:
            raw_frac = 0.5
        frac = max(0.05, min(1.0, raw_frac))
        max_calls = int(parent_remaining_budget.get("max_model_calls") or parent_remaining_budget.get("model_calls") or 0)
        max_wall = float(parent_remaining_budget.get("max_wall_s") or parent_remaining_budget.get("wall_s") or 0.0)
        if max_calls <= 0 or max_wall <= 0.0:
            raise SubagentScopeError("subagent_budget_exhausted", status=429)

        # 055 T022/FR-007：token 上限按租约比缩放（此前三维透传不缩放，子可能
        # 超父剩余 token）。未知维度保持 None——绝不以 0 冒充已知。
        parent_input = parent_remaining_budget.get("max_input_tokens")
        parent_output = parent_remaining_budget.get("max_output_tokens")
        allocated = {
            "max_model_calls": max(1, int(round(max_calls * frac))),
            "max_wall_s": round(max(1.0, max_wall * frac), 3),
            "max_input_tokens": (
                max(1, int(round(int(parent_input) * frac)))
                if isinstance(parent_input, (int, float)) and not isinstance(parent_input, bool)
                else None
            ),
            "max_output_tokens": (
                max(1, int(round(int(parent_output) * frac)))
                if isinstance(parent_output, (int, float)) and not isinstance(parent_output, bool)
                else None
            ),
        }
        lease_id = f"subinv_{uuid.uuid4().hex[:16]}"
        lease = {
            "subagent_invocation_id": lease_id,
            "parent_investigation_id": self.parent_investigation_id,
            "parent_run_id": self.parent_run_id,
            "tenant_id": self.tenant_id,
            "user_id": self.user_id,
            "authorized_source_ids": list(req_sources),
            "allocated_budget": allocated,
            "objective_zh": str(objective_zh or "子调查支路"),
            "objective_en": str(objective_en or objective_zh or "Sub-investigation branch"),
            "merge_result": None,
        }
        quota_meta = {
            "budget_fraction": round(frac, 6),
            "quota_mode": quota_mode,
            "shard_index": int(shard_index) if shard_index is not None else None,
            "shard_count": int(shard_count) if shard_count is not None else None,
        }
        if not hasattr(self, "lease_quotas"):
            self.lease_quotas: dict[str, dict[str, Any]] = {}
        self.lease_quotas[lease_id] = quota_meta
        self.leases.append(lease)
        if self.trace_emitter is not None:
            self.trace_emitter.emit(
                rail_id="subagent_rail",
                hook_event="BEFORE_TOOL_CALL",
                working_set_revision=working_set_revision,
                action_taken="issue_subagent_lease",
                reason={
                    "code": "subagent_lease_issued",
                    "subagent_invocation_id": lease["subagent_invocation_id"],
                    "authorized_source_ids": list(req_sources),
                    "quota_mode": quota_mode,
                },
            )
        return lease

    def allocate_shard_leases(
        self,
        *,
        source_shards: Sequence[Sequence[str]],
        parent_remaining_budget: Mapping[str, Any],
        shard_weights: Sequence[float] | None = None,
        objective_zh: str = "并行分片勘查",
        objective_en: str = "Parallel sharded investigation",
        working_set_revision: int = 1,
    ) -> list[dict[str, Any]]:
        """Allocate non-decaying proportional/equal budget leases across N shards."""
        total = len(source_shards)
        if total <= 0:
            return []
        weights = list(shard_weights) if shard_weights is not None and len(shard_weights) == total else None
        total_w = sum(max(0.01, float(w)) for w in weights) if weights else float(total)
        leases: list[dict[str, Any]] = []
        for idx, srcs in enumerate(source_shards):
            w = max(0.01, float(weights[idx])) if weights else 1.0
            lease = self.create_lease(
                requested_source_ids=srcs,
                parent_remaining_budget=parent_remaining_budget,
                objective_zh=f"{objective_zh} [{idx + 1}/{total}]",
                objective_en=f"{objective_en} [{idx + 1}/{total}]",
                shard_count=total,
                shard_index=idx,
                shard_weight=w,
                total_weight=total_w,
                working_set_revision=working_set_revision,
            )
            quota = self.lease_quotas.get(lease["subagent_invocation_id"], {})
            leases.append({**lease, **quota})
        return leases

    def execute_and_merge(
        self,
        lease: dict[str, Any],
        *,
        parent_graph: Any,
        subagent_runner: Callable[[dict[str, Any]], Any],
        working_set_revision: int = 1,
    ) -> dict[str, Any]:
        if lease.get("tenant_id") != self.tenant_id or lease.get("user_id") != self.user_id:
            raise SubagentScopeError("scope_denied", status=404)
        child_out = subagent_runner(lease)
        child_graph = getattr(child_out, "evidence_graph", None) or (
            child_out.get("evidence_graph") if isinstance(child_out, Mapping) else child_out
        )
        failed_ranges = list(
            getattr(child_out, "failed_ranges", ())
            or (child_out.get("failed_ranges", ()) if isinstance(child_out, Mapping) else ())
        )
        cost_entries = list(
            getattr(child_out, "cost_entries", ())
            or (child_out.get("cost_entries", ()) if isinstance(child_out, Mapping) else ())
        )

        # Enforce FR-010: child claims must never enter parent as confirmed or body_eligible
        if child_graph is not None and hasattr(child_graph, "claims"):
            sanitized_claims = []
            for clm in child_graph.claims:
                updates: dict[str, Any] = {"body_eligible": False}
                if getattr(clm, "status", "") == "confirmed":
                    updates["status"] = "suspected"
                sanitized_claims.append(clm.model_copy(update=updates))
            child_graph.claims = sanitized_claims

        merge_summary: dict[str, Any] = {
            "child_investigation_id": getattr(child_graph, "investigation_id", "inv_child"),
            "merged_observation_ids": [],
            "merged_claim_ids": [],
            "conflict_ids": [],
            "failed_ranges": failed_ranges,
            "cost_entries": cost_entries,
            # 055 T019/FR-008：子结论出生恒 suspected/body_eligible=False；
            # 晋升只能经父侧四层复核，冲突双方保留不投票。
            "claims_status": "suspected",
            "body_eligible": False,
        }
        if parent_graph is not None and child_graph is not None and hasattr(parent_graph, "merge_source_graph"):
            merged = parent_graph.merge_source_graph(child_graph)
            merge_summary["merged_observation_ids"] = [
                obs.observation_id for obs in getattr(child_graph, "observations", ())
            ]
            merge_summary["merged_claim_ids"] = list(
                merged.get("claim_ids") or merged.get("merged_claim_ids") or ()
            )
            merge_summary["conflict_ids"] = list(
                merged.get("conflict_ids") or merged.get("conflict_claim_ids") or ()
            )
        elif child_graph is not None:
            merge_summary["merged_observation_ids"] = [
                getattr(obs, "observation_id", "") for obs in getattr(child_graph, "observations", ())
            ]
            merge_summary["merged_claim_ids"] = [
                getattr(clm, "claim_id", "") for clm in getattr(child_graph, "claims", ())
            ]

        lease["merge_result"] = merge_summary
        if self.trace_emitter is not None:
            self.trace_emitter.emit(
                rail_id="subagent_rail",
                hook_event="AFTER_TOOL_CALL",
                working_set_revision=working_set_revision,
                action_taken="merge_subagent_graph",
                reason={
                    "code": "subagent_graph_merged",
                    "subagent_invocation_id": lease["subagent_invocation_id"],
                    "merged_claims": len(merge_summary["merged_claim_ids"]),
                    "conflicts": len(merge_summary["conflict_ids"]),
                },
            )
        return merge_summary


__all__ = ["SubagentRail", "SubagentScopeError"]
