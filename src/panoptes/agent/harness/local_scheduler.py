"""059 US5 / T031: Bounded local CV pool with LPT scheduling, work-stealing & prefix batching.

Guarantees:
- No unbounded thread/process explosion when ``frame_step=1``, CSRT, ``reverse``, or L0 bursts run;
- Longest-Processing-Time-First (LPT) ordering by estimated decode/CV duration;
- Same-prefix sequential grouping so H.264 / decode ranges share file locality;
- Work-stealing shared deque across bounded workers under a process-wide semaphore.
"""
from __future__ import annotations

from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import os
import threading
import time
from typing import Any, Callable, Sequence


@dataclass(frozen=True)
class LocalCVJob:
    """One local CV / video-decode unit scheduled into bounded worker queues."""

    job_id: str
    prefix_key: str
    start_s: float
    end_s: float
    estimated_cost_s: float
    payload: Any = None


def schedule_lpt_same_prefix(jobs: Sequence[LocalCVJob]) -> list[LocalCVJob]:
    """Order jobs by LPT across same-prefix groups, and chronologically within a prefix."""
    groups: dict[str, list[LocalCVJob]] = {}
    for job in jobs:
        groups.setdefault(str(job.prefix_key or "default"), []).append(job)

    group_totals: list[tuple[float, str, list[LocalCVJob]]] = []
    for prefix, glist in groups.items():
        # Within the same prefix (video file), chronological order maximises sequential decode cache reuse
        ordered_group = sorted(glist, key=lambda j: (float(j.start_s), -float(j.estimated_cost_s)))
        total_cost = sum(max(0.01, float(j.estimated_cost_s)) for j in ordered_group)
        group_totals.append((total_cost, prefix, ordered_group))

    # Longest-Processing-Time-First across distinct prefix groups (LPT greedy makespan balancing)
    group_totals.sort(key=lambda item: (-item[0], item[1]))
    scheduled: list[LocalCVJob] = []
    for _, _, glist in group_totals:
        scheduled.extend(glist)
    return scheduled


_GLOBAL_SEMAPHORE_LOCK = threading.Lock()
_GLOBAL_SEMAPHORE: threading.BoundedSemaphore | None = None
_GLOBAL_MAX_CONCURRENCY = max(2, min(8, os.cpu_count() or 4))


def _acquire_global_slot() -> threading.BoundedSemaphore:
    global _GLOBAL_SEMAPHORE
    with _GLOBAL_SEMAPHORE_LOCK:
        if _GLOBAL_SEMAPHORE is None:
            _GLOBAL_SEMAPHORE = threading.BoundedSemaphore(_GLOBAL_MAX_CONCURRENCY)
        return _GLOBAL_SEMAPHORE


class LocalResourcePool:
    """Bounded local CV worker pool using LPT + prefix batching + deque work stealing."""

    def __init__(self, *, max_workers: int = 4) -> None:
        cpu = os.cpu_count() or 4
        self.max_workers = max(1, min(int(max_workers), min(8, cpu), _GLOBAL_MAX_CONCURRENCY))

    def run_batch(
        self,
        jobs: Sequence[LocalCVJob],
        worker_fn: Callable[[LocalCVJob], Any],
    ) -> tuple[list[tuple[LocalCVJob, Any]], dict[str, Any]]:
        """Execute ``jobs`` deterministically with work stealing across local worker queues."""
        ordered = schedule_lpt_same_prefix(jobs)
        if not ordered:
            return [], {
                "lpt_ordered": True,
                "workers": 0,
                "work_steals": 0,
                "same_prefix_groups": 0,
                "wall_s": 0.0,
            }

        t_wall0 = time.monotonic()
        n_workers = min(self.max_workers, len(ordered))
        per_worker_queues: list[deque[LocalCVJob]] = [deque() for _ in range(n_workers)]
        # Partition prefix-contiguous blocks to preserve H.264 sequential locality before stealing
        for idx, job in enumerate(ordered):
            bucket = (idx * n_workers) // len(ordered)
            per_worker_queues[bucket].append(job)

        locks = [threading.Lock() for _ in range(n_workers)]
        results: dict[str, Any] = {}
        res_lock = threading.Lock()
        steal_count = 0
        steal_lock = threading.Lock()
        sem = _acquire_global_slot()

        def _pop_own(w_idx: int) -> LocalCVJob | None:
            with locks[w_idx]:
                if per_worker_queues[w_idx]:
                    return per_worker_queues[w_idx].popleft()
            return None

        def _steal_tail(thief_idx: int) -> LocalCVJob | None:
            nonlocal steal_count
            for offset in range(1, n_workers):
                victim = (thief_idx + offset) % n_workers
                with locks[victim]:
                    if len(per_worker_queues[victim]) > 0:
                        job = per_worker_queues[victim].pop()  # Steal from victim's tail
                        with steal_lock:
                            steal_count += 1
                        return job
            return None

        def _worker(w_idx: int) -> None:
            while True:
                job = _pop_own(w_idx)
                if job is None:
                    job = _steal_tail(w_idx)
                if job is None:
                    break
                with sem:
                    val = worker_fn(job)
                with res_lock:
                    results[job.job_id] = val

        if n_workers == 1:
            _worker(0)
        else:
            with ThreadPoolExecutor(max_workers=n_workers, thread_name_prefix="panoptes-local-cv") as ex:
                futs = [ex.submit(_worker, w_idx) for w_idx in range(n_workers)]
                for fut in futs:
                    fut.result()

        ordered_out = [(job, results[job.job_id]) for job in ordered]
        return ordered_out, {
            "lpt_ordered": True,
            "workers": n_workers,
            "work_steals": steal_count,
            "same_prefix_groups": len({j.prefix_key for j in ordered}),
            "wall_s": round(time.monotonic() - t_wall0, 4),
        }


__all__ = [
    "LocalCVJob",
    "LocalResourcePool",
    "schedule_lpt_same_prefix",
]
