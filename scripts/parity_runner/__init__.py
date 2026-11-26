"""Offline-testable controlled runner foundation for 043 T005.

No real model, server, browser, database or credential access is performed by the
plan/test path. REAL_RUN remains blocked until every enforcement gate is closed.
"""

from .acceptance import normalize_usage, reserve, would_exceed
from .common import RunnerError
from .plan import build_plan, load_linked_documents

__all__ = [
    "RunnerError",
    "build_plan",
    "load_linked_documents",
    "normalize_usage",
    "reserve",
    "would_exceed",
]
