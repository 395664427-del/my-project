"""Thread-safe pre-admission and response cap enforcement for model calls."""
from __future__ import annotations

import threading
from collections import deque
from typing import Any

from .acceptance import normalize_usage
from .common import RunnerError, require


def _nonnegative_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


class AdmissionController:
    def __init__(self, *, max_inflight: int, max_queued: int,
                 max_single_response_tokens: int, max_single_response_bytes: int,
                 max_single_response_seconds: float,
                 max_http_attempts: int | None = None,
                 retry_additional_per_call: int = 2,
                 compatibility_per_call: int = 1) -> None:
        for value in (max_inflight, max_queued, max_single_response_tokens,
                      max_single_response_bytes, max_http_attempts or 0,
                      retry_additional_per_call, compatibility_per_call):
            require(_nonnegative_int(value), "ADMISSION_CAP_INVALID",
                    "准入 cap 必须是非负整数。", "Admission caps must be non-negative integers.")
        require(max_inflight > 0 and max_single_response_seconds >= 0,
                "ADMISSION_CAP_INVALID", "准入 cap 无效。", "Admission caps are invalid.")
        self.max_inflight = max_inflight
        self.max_queued = max_queued
        self.max_tokens = max_single_response_tokens
        self.max_bytes = max_single_response_bytes
        self.max_seconds = float(max_single_response_seconds)
        self.max_http_attempts = max_http_attempts
        self.retry_additional = retry_additional_per_call
        self.compatibility_cap = compatibility_per_call
        self._lock = threading.RLock()
        self._queue: deque[str] = deque()
        self._queued: set[str] = set()
        self._inflight: dict[str, dict[str, Any]] = {}
        self._attempts: dict[str, dict[str, Any]] = {}
        self._responses: list[dict[str, Any]] = []
        self._timed_out: set[str] = set()
        self._http_total = 0
        self._max_observed_inflight = 0
        self._max_observed_queue = 0

    def submit(self, call_id: str) -> None:
        require(bool(call_id), "CALL_ID_REQUIRED", "call_id 必填。", "call_id is required.")
        with self._lock:
            require(call_id not in self._queued and call_id not in self._inflight,
                    "CALL_ID_DUPLICATE", "call_id 不得重复。", "call_id cannot be duplicated.")
            if len(self._queue) >= self.max_queued:
                raise RunnerError("QUEUE_CAP_DENIED",
                                  "新增工作项会使 queue>cap，已事前拒绝。",
                                  "The new work item would make queue>cap and was denied.")
            self._queue.append(call_id)
            self._queued.add(call_id)
            self._max_observed_queue = max(self._max_observed_queue, len(self._queue))

    def start_next(self) -> str | None:
        with self._lock:
            if not self._queue or len(self._inflight) >= self.max_inflight:
                return None
            call_id = self._queue.popleft()
            self._queued.remove(call_id)
            self._inflight[call_id] = {"attempts": [], "compatibility": 0, "ordinary": 0}
            self._max_observed_inflight = max(self._max_observed_inflight, len(self._inflight))
            return call_id

    def start(self, call_id: str) -> None:
        """Start without queueing; still subject to the hard in-flight cap."""
        require(bool(call_id), "CALL_ID_REQUIRED", "call_id 必填。", "call_id is required.")
        with self._lock:
            require(call_id not in self._queued and call_id not in self._inflight,
                    "CALL_ID_DUPLICATE", "call_id 不得重复。", "call_id cannot be duplicated.")
            if len(self._inflight) >= self.max_inflight:
                raise RunnerError("INFLIGHT_CAP_DENIED",
                                  "新增模型调用会使 inflight>cap，已事前拒绝。",
                                  "The new model call would make inflight>cap and was denied.")
            self._inflight[call_id] = {"attempts": [], "compatibility": 0, "ordinary": 0}
            self._max_observed_inflight = max(self._max_observed_inflight, len(self._inflight))

    def begin_http_attempt(self, call_id: str, attempt_id: str, *,
                           compatibility: bool = False) -> None:
        with self._lock:
            require(call_id in self._inflight, "CALL_NOT_INFLIGHT",
                    "只有已准入调用才能发起 HTTP attempt。",
                    "Only an admitted in-flight call can start an HTTP attempt.")
            require(attempt_id not in self._attempts, "HTTP_ATTEMPT_DUPLICATE",
                    "HTTP attempt_id 不得重复。", "HTTP attempt_id cannot be duplicated.")
            if self.max_http_attempts is not None and self._http_total + 1 > self.max_http_attempts:
                raise RunnerError("HTTP_CAP_DENIED",
                                  "新增 HTTP attempt 会使 used>cap。",
                                  "The new HTTP attempt would make used>cap.")
            call = self._inflight[call_id]
            if compatibility:
                if call["compatibility"] + 1 > self.compatibility_cap:
                    raise RunnerError("COMPATIBILITY_CAP_DENIED",
                                      "compatibility 重发超过专用额度。",
                                      "The compatibility resend exceeds its dedicated cap.")
                call["compatibility"] += 1
            elif call["ordinary"] >= self.retry_additional + 1:
                raise RunnerError("RETRY_CAP_DENIED",
                                  "普通 HTTP 重试超过额度。",
                                  "The ordinary HTTP retry cap was exceeded.")
            if not compatibility:
                call["ordinary"] += 1
            self._http_total += 1
            call["attempts"].append(attempt_id)
            self._attempts[attempt_id] = {"call_id": call_id, "compatibility": compatibility}

    def complete(self, attempt_id: str, *, usage: Any, response_bytes: int,
                 elapsed_s: float, late: bool = False, final: bool = True) -> list[str]:
        """Record actual response/cost and enforce post-response caps, including late replies."""
        with self._lock:
            attempt = self._attempts.get(attempt_id)
            require(attempt is not None, "UNKNOWN_HTTP_ATTEMPT",
                    "响应没有对应的已授权 attempt。", "The response has no authorized attempt.")
            call_id = attempt["call_id"]
            require(all(item["attempt_id"] != attempt_id for item in self._responses),
                    "RESPONSE_DUPLICATE", "同一 attempt 的响应不得重复计费。",
                    "A response for the same attempt cannot be counted twice.")
            require(call_id in self._inflight or (late and call_id in self._timed_out),
                    "RESPONSE_NOT_ACTIVE_OR_LATE",
                    "非在飞响应必须显式标记 late 且对应超时调用。",
                    "An inactive response must be explicitly late for a timed-out call.")
            require(_nonnegative_int(response_bytes), "RESPONSE_BYTES_INVALID",
                    "响应字节必须是非负整数。", "Response bytes must be a non-negative integer.")
            require(not isinstance(elapsed_s, bool) and isinstance(elapsed_s, (int, float))
                    and elapsed_s >= 0,
                    "RESPONSE_SECONDS_INVALID", "响应秒数必须是非负数。",
                    "Response seconds must be non-negative.")
            normalized = normalize_usage(usage)
            errors: list[str] = []
            if response_bytes > self.max_bytes:
                errors.append("RESPONSE_BYTES_OVERSHOOT")
            if elapsed_s > self.max_seconds:
                errors.append("RESPONSE_SECONDS_OVERSHOOT")
            if not normalized["usage_available"]:
                errors.append("RESPONSE_USAGE_UNKNOWN")
            elif normalized["output_tokens"] > self.max_tokens:
                errors.append("RESPONSE_TOKENS_OVERSHOOT")
            self._responses.append({
                "attempt_id": attempt_id,
                "call_id": call_id,
                "usage": normalized,
                "response_bytes": response_bytes,
                "elapsed_s": float(elapsed_s),
                "late": late,
                "final": final,
                "errors": list(errors),
            })
            if final or errors:
                self._inflight.pop(call_id, None)
            if late and (final or errors):
                self._timed_out.discard(call_id)
            return errors

    def timeout(self, call_id: str) -> None:
        with self._lock:
            require(call_id in self._inflight, "CALL_NOT_INFLIGHT",
                    "超时调用必须在在飞集合中。", "A timed-out call must be in flight.")
            self._inflight.pop(call_id, None)
            self._timed_out.add(call_id)

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "inflight": len(self._inflight),
                "queued": len(self._queue),
                "max_observed_inflight": self._max_observed_inflight,
                "max_observed_queued": self._max_observed_queue,
                "http_attempts": self._http_total,
                "timed_out_calls": len(self._timed_out),
                "responses": [dict(item) for item in self._responses],
                "errors": [error for item in self._responses for error in item["errors"]],
            }
