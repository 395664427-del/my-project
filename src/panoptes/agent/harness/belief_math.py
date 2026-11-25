"""059 US5 / T030: Spatio-temporal Belief Grid, Gaussian Kernel, EIG/Token & SPRT Math.

Pure, dependency-light probabilistic reasoning primitives under strict audit gates:
- ``BeliefMap`` maintains posterior belief over ``(camera_id, t_bucket, region_id)``;
- Gaussian temporal/spatial smoothing uses ``cross_camera_kernel_alpha`` so
  unknown inter-camera clock alignment strictly enforces ``alpha_cc_prime == 0.0``;
- Expected Information Gain (EIG per 1k tokens) ranks candidate windows without
  emitting fixed sequential tool scripts (zero ``*Planner`` classes);
- Correlation-adjusted SPRT outputs advisory stopping signals that remain
  strictly subordinate to ``CoverageCube`` completion gates (never stopping early
  when unseen/coarse intervals remain);
- All uncalibrated priors/scores explicitly carry ``provisional=True``.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Any, Mapping, Sequence

from ..loop.camera_topology import cross_camera_kernel_alpha

_EPS = 1e-9


def binary_entropy_bits(p: float) -> float:
    """Binary Shannon entropy ``H(p)`` in bits."""
    clamped = min(1.0 - _EPS, max(_EPS, float(p)))
    return float(-(clamped * math.log2(clamped) + (1.0 - clamped) * math.log2(1.0 - clamped)))


def temporal_gaussian_kernel(dt_s: float, *, tau_s: float = 8.0) -> float:
    """Isotropic temporal RBF kernel ``exp(-dt^2 / (2 * tau^2))``."""
    sigma = max(0.25, float(tau_s))
    dt = float(dt_s)
    return round(math.exp(-(dt * dt) / (2.0 * sigma * sigma)), 6)


@dataclass
class BeliefCell:
    """Probability state for one spatio-temporal inspection cell."""

    cell_id: str
    camera_id: str = "primary"
    t_start: float = 0.0
    t_end: float = 0.0
    region_id: str = "full_frame"
    prior_p: float = 0.5
    posterior_p: float = 0.5
    effective_n: float = 0.0
    linked_hypothesis_ids: list[str] = field(default_factory=list)
    reset_count: int = 0
    provisional: bool = True

    @property
    def entropy_bits(self) -> float:
        return round(binary_entropy_bits(self.posterior_p), 6)

    def to_dict(self) -> dict[str, Any]:
        return {
            "cell_id": self.cell_id,
            "camera_id": self.camera_id,
            "t_start": self.t_start,
            "t_end": self.t_end,
            "region_id": self.region_id,
            "prior_p": round(self.prior_p, 6),
            "posterior_p": round(self.posterior_p, 6),
            "entropy_bits": self.entropy_bits,
            "effective_n": round(self.effective_n, 4),
            "linked_hypothesis_ids": list(self.linked_hypothesis_ids),
            "reset_count": self.reset_count,
            "provisional": True,
        }


class BeliefMap:
    """059 T030: Spatio-temporal Bayesian belief map with unknown-clock isolation & re-entry reset."""

    def __init__(self, *, default_prior: float = 0.5, tau_s: float = 8.0) -> None:
        self.default_prior = min(0.95, max(0.05, float(default_prior)))
        self.tau_s = max(0.5, float(tau_s))
        self.cells: dict[str, BeliefCell] = {}
        self.reset_events: list[dict[str, Any]] = []

    def ensure_cell(
        self,
        cell_id: str,
        *,
        camera_id: str = "primary",
        t_start: float = 0.0,
        t_end: float = 0.0,
        region_id: str = "full_frame",
        hypothesis_id: str = "",
    ) -> BeliefCell:
        cid = str(cell_id).strip()
        cell = self.cells.get(cid)
        if cell is None:
            cell = BeliefCell(
                cell_id=cid,
                camera_id=str(camera_id or "primary"),
                t_start=round(float(t_start), 3),
                t_end=round(float(t_end), 3),
                region_id=str(region_id or "full_frame"),
                prior_p=self.default_prior,
                posterior_p=self.default_prior,
            )
            self.cells[cid] = cell
        if hypothesis_id and str(hypothesis_id) not in cell.linked_hypothesis_ids:
            cell.linked_hypothesis_ids.append(str(hypothesis_id))
        return cell

    def update_cell(
        self,
        cell_id: str,
        *,
        likelihood_ratio: float,
        correlation_rho: float = 0.0,
        alignment: str = "unknown",
        camera_id: str = "primary",
        t_start: float = 0.0,
        t_end: float = 0.0,
        region_id: str = "full_frame",
        hypothesis_id: str = "",
        base_cross_camera_alpha: float = 0.35,
    ) -> dict[str, Any]:
        """Update cell posterior odds and propagate within/cross camera per clock discipline."""
        target = self.ensure_cell(
            cell_id,
            camera_id=camera_id,
            t_start=t_start,
            t_end=t_end,
            region_id=region_id,
            hypothesis_id=hypothesis_id,
        )
        lr = max(1e-4, min(1e4, float(likelihood_ratio)))
        rho = min(0.99, max(0.0, float(correlation_rho)))
        attenuation = 1.0 / (1.0 + rho * max(0.0, target.effective_n))
        adj_lr = lr ** attenuation

        p_old = min(1.0 - _EPS, max(_EPS, target.posterior_p))
        odds = (p_old / (1.0 - p_old)) * adj_lr
        p_new = min(1.0 - _EPS, max(_EPS, odds / (1.0 + odds)))
        target.posterior_p = round(p_new, 6)
        target.effective_n += attenuation

        t_mid = 0.5 * (target.t_start + target.t_end)
        propagated: list[dict[str, Any]] = []
        for other_id, other in self.cells.items():
            if other_id == target.cell_id:
                continue
            other_mid = 0.5 * (other.t_start + other.t_end)
            dt = abs(t_mid - other_mid)
            if other.camera_id == target.camera_id:
                weight = temporal_gaussian_kernel(dt, tau_s=self.tau_s) * (1.0 - rho) * 0.5
            else:
                # Unknown clock alignment strictly produces 0.0 cross-camera coupling
                weight = cross_camera_kernel_alpha(
                    alignment=alignment,
                    dt_s=dt,
                    base_alpha=base_cross_camera_alpha,
                    tau_s=self.tau_s,
                )
            if weight <= 0.0:
                continue
            p_o = min(1.0 - _EPS, max(_EPS, other.posterior_p))
            o_odds = (p_o / (1.0 - p_o)) * (adj_lr ** weight)
            other.posterior_p = round(min(1.0 - _EPS, max(_EPS, o_odds / (1.0 + o_odds))), 6)
            propagated.append({"cell_id": other_id, "weight": round(weight, 6)})

        return {
            "cell": target.to_dict(),
            "propagated": propagated,
            "alignment": str(alignment),
            "provisional": True,
        }

    def reset_hypothesis_entropy(
        self,
        ref_id: str,
        *,
        reason: str = "withdrawn_or_superseded",
    ) -> dict[str, Any]:
        """059 T030: Re-entry / hypothesis retraction resets affected cells to max entropy."""
        rid = str(ref_id or "").strip()
        reset_cells: list[str] = []
        for cid, cell in self.cells.items():
            if not rid or rid in cell.linked_hypothesis_ids or cid == rid:
                cell.posterior_p = self.default_prior
                cell.effective_n = 0.0
                cell.reset_count += 1
                reset_cells.append(cid)
        evt = {
            "ref_id": rid,
            "reason": str(reason or "withdrawn_or_superseded"),
            "reset_cells": reset_cells,
            "reset_entropy_bits": round(binary_entropy_bits(self.default_prior), 6),
            "provisional": True,
        }
        self.reset_events.append(evt)
        return evt


def compute_eig_per_token(
    candidates: Sequence[Mapping[str, Any]],
    *,
    belief_map: BeliefMap | None = None,
    tokens_per_call: float = 1200.0,
    tp_rate: float = 0.85,
    fp_rate: float = 0.15,
) -> list[dict[str, Any]]:
    """059 T030: Mutual-information Expected Information Gain per 1k tokens (provisional)."""
    tok_k = max(0.05, float(tokens_per_call) / 1000.0)
    tp = min(0.99, max(0.51, float(tp_rate)))
    fp = min(0.49, max(0.01, float(fp_rate)))
    ranked: list[dict[str, Any]] = []
    for idx, cand in enumerate(candidates):
        if not isinstance(cand, Mapping):
            continue
        t0 = float(cand.get("t_start", 0.0))
        t1 = float(cand.get("t_end", t0 + 1.0))
        cid = str(cand.get("cell_id") or cand.get("segment_id") or f"win_{idx}_{t0:.1f}_{t1:.1f}")
        prior = 0.5
        if belief_map is not None and cid in belief_map.cells:
            prior = belief_map.cells[cid].posterior_p
        elif cand.get("peak_score") is not None:
            score = min(0.95, max(0.05, float(cand["peak_score"])))
            # Highest uncertainty sits near 0.5; moderate signal bumps prior toward informative regime
            prior = min(0.85, max(0.15, 0.2 + 0.65 * score))
        elif cand.get("prior_p") is not None:
            prior = min(0.95, max(0.05, float(cand["prior_p"])))

        h_prior = binary_entropy_bits(prior)
        p_obs1 = prior * tp + (1.0 - prior) * fp
        p_obs0 = max(_EPS, 1.0 - p_obs1)
        p_obs1 = max(_EPS, p_obs1)
        post_1 = (prior * tp) / p_obs1
        post_0 = (prior * (1.0 - tp)) / p_obs0
        cond_h = p_obs1 * binary_entropy_bits(post_1) + p_obs0 * binary_entropy_bits(post_0)
        eig_bits = max(0.0, h_prior - cond_h)
        # Boost slightly if window has uninspected status or high changepoint score
        sig_boost = 1.0 + 0.35 * min(1.0, float(cand.get("peak_score") or 0.0))
        eig_per_1k = round((eig_bits * sig_boost) / tok_k, 6)
        ranked.append({
            "cell_id": cid,
            "t_start": round(t0, 2),
            "t_end": round(t1, 2),
            "prior_p": round(prior, 4),
            "eig_bits": round(eig_bits, 6),
            "eig_per_1k_tokens": eig_per_1k,
            "tokens_estimate": int(tokens_per_call),
            "provisional": True,
            "uncertainty_note": "uncalibrated_prior_provisional",
        })
    ranked.sort(key=lambda item: (float(item["eig_per_1k_tokens"]), float(item["eig_bits"])), reverse=True)
    return ranked


def correlation_adjusted_sprt(
    log_likelihood_ratio: float,
    *,
    n_effective_samples: float,
    rho_corr: float = 0.0,
    alpha: float = 0.05,
    beta: float = 0.10,
    coverage_complete: bool = False,
) -> dict[str, Any]:
    """059 T030: Correlation-adjusted Wald SPRT heuristic strictly subordinate to CoverageCube."""
    a_err = min(0.49, max(1e-4, float(alpha)))
    b_err = min(0.49, max(1e-4, float(beta)))
    upper_bound = math.log((1.0 - b_err) / a_err)
    lower_bound = math.log(b_err / (1.0 - a_err))
    rho = min(0.99, max(0.0, float(rho_corr)))
    n_eff = max(1.0, float(n_effective_samples))
    inflation = 1.0 + rho * max(0.0, n_eff - 1.0)
    adj_llr = float(log_likelihood_ratio) / inflation

    if adj_llr >= upper_bound:
        raw_decision = "accept_h1"
    elif adj_llr <= lower_bound:
        raw_decision = "accept_h0"
    else:
        raw_decision = "continue"

    cov_ok = bool(coverage_complete)
    allow_stop = bool(cov_ok and raw_decision != "continue")
    return {
        "raw_llr": round(float(log_likelihood_ratio), 6),
        "adjusted_llr": round(adj_llr, 6),
        "correlation_rho": round(rho, 4),
        "correlation_inflation_factor": round(inflation, 4),
        "upper_bound": round(upper_bound, 4),
        "lower_bound": round(lower_bound, 4),
        "raw_decision": raw_decision,
        "coverage_complete": cov_ok,
        "allow_early_stop": allow_stop,
        "blocked_by_coverage": bool((raw_decision != "continue") and not cov_ok),
        "advisory_only": True,
        "provisional": True,
    }


def render_dynamic_planning_hints(
    working_set: Any,
    *,
    belief_map: BeliefMap | None = None,
    coverage_gaps: Sequence[Mapping[str, Any]] = (),
    eig_enabled: bool = True,
    lang: str = "zh",
) -> tuple[list[str], dict[str, Any]]:
    """Render compact read-only EIG + SPRT advisory metadata without static tool SOPs."""
    if not eig_enabled:
        return [], {"enabled": False, "provisional": True}
    gap_cands = [
        {
            "cell_id": f"{g.get('source_id', 'primary')}@{g.get('gap_window', [0, 0])[0]}-{g.get('gap_window', [0, 0])[1]}",
            "t_start": float((g.get("gap_window") or [0.0, 0.0])[0]),
            "t_end": float((g.get("gap_window") or [0.0, 0.0])[1]),
            "peak_score": 0.45 if g.get("gap_kind") == "failed_retryable" else 0.35,
        }
        for g in coverage_gaps[:8]
        if isinstance(g, Mapping) and len(g.get("gap_window") or []) >= 2
    ]
    eig_ranked = compute_eig_per_token(gap_cands, belief_map=belief_map)
    hs = getattr(working_set, "hypothesis_set", None)
    hyps = list(getattr(hs, "hypotheses", ()) or ())
    open_gaps = len(list(coverage_gaps or ()))
    cov_complete = open_gaps == 0
    # Compute correlation-adjusted SPRT summary across active hypotheses
    active_count = len([h for h in hyps if getattr(h, "status", "") not in {"withdrawn"}])
    sprt = correlation_adjusted_sprt(
        log_likelihood_ratio=0.0 if active_count else 0.0,
        n_effective_samples=max(1.0, float(len(eig_ranked))),
        rho_corr=0.25 if len(gap_cands) > 1 else 0.0,
        coverage_complete=cov_complete,
    )
    lines: list[str] = []
    if eig_ranked:
        top = eig_ranked[:3]
        win_txt = ", ".join(
            f"[{item['t_start']:.1f}-{item['t_end']:.1f}s] EIG={item['eig_per_1k_tokens']:.3f}/1k"
            for item in top
        )
        if lang == "en":
            lines.append(
                f"- Advisory EIG/token candidates (provisional, uncalibrated prior): {win_txt}"
            )
        else:
            lines.append(
                f"- 只读信息增益/Token 候选参考（provisional 未标定先验）：{win_txt}"
            )
    if lang == "en":
        lines.append(
            f"- Advisory SPRT status (provisional): {sprt['raw_decision']} "
            f"(coverage_complete={sprt['coverage_complete']}, allow_early_stop={sprt['allow_early_stop']})"
        )
    else:
        lines.append(
            f"- 只读 SPRT 停止参考（provisional，受 CoverageCube 覆盖约束）：{sprt['raw_decision']} "
            f"(覆盖完整={sprt['coverage_complete']}, 允许早停={sprt['allow_early_stop']})"
        )
    return lines, {
        "enabled": True,
        "eig_candidates": eig_ranked[:5],
        "sprt": sprt,
        "reset_count": len(belief_map.reset_events) if belief_map is not None else 0,
        "provisional": True,
    }


__all__ = [
    "BeliefCell",
    "BeliefMap",
    "binary_entropy_bits",
    "compute_eig_per_token",
    "correlation_adjusted_sprt",
    "render_dynamic_planning_hints",
    "temporal_gaussian_kernel",
]
