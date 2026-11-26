"""Bounded incremental SSE parsing for the isolated VLX benchmark client.

Only ``delta.content`` is retained. ``delta.reasoning_content`` is measured and
immediately discarded; it is never exposed through the parser result.
"""
from __future__ import annotations

import json
import math
import time
from dataclasses import dataclass
from typing import Any, Callable

from .contracts import SseStats


class SseProtocolError(ValueError):
    """A sanitized, machine-readable stream failure."""

    def __init__(self, code: str, detail_zh: str, detail_en: str) -> None:
        self.code = code
        self.detail_zh = detail_zh
        self.detail_en = detail_en
        super().__init__(f"{code}: {detail_en}")

    def as_reason(self) -> dict[str, str]:
        return {
            "reason_code": self.code,
            "detail_zh": self.detail_zh,
            "detail_en": self.detail_en,
        }


@dataclass(frozen=True)
class SseLimits:
    max_response_bytes: int = 8 * 1024 * 1024
    max_reasoning_bytes: int = 2 * 1024 * 1024
    max_events: int = 16_384
    max_line_bytes: int = 64 * 1024
    max_answer_chars: int = 256 * 1024
    idle_timeout_s: float = 60.0
    total_timeout_s: float = 300.0

    def __post_init__(self) -> None:
        for name in (
            "max_response_bytes", "max_reasoning_bytes", "max_events",
            "max_line_bytes", "max_answer_chars",
        ):
            if getattr(self, name) <= 0:
                raise ValueError(f"{name} must be positive")
        if self.idle_timeout_s <= 0 or self.total_timeout_s <= 0:
            raise ValueError("SSE timeouts must be positive")


@dataclass(frozen=True)
class SseEvent:
    data: str
    event: str = "message"
    event_id: str | None = None


class IncrementalSseParser:
    """Parse ``data:`` events across arbitrary byte chunk boundaries.

    The parser accepts LF, CRLF and CR delimiters, joins repeated data fields as
    required by SSE, and rejects oversized/invalid UTF-8 lines instead of
    repairing them. Network reads and retry policy intentionally live elsewhere.
    """

    def __init__(self, *, limits: SseLimits | None = None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.limits = limits or SseLimits()
        self._clock = clock
        self._started = clock()
        self._last_data_at = self._started
        self._buffer = bytearray()
        self._skip_lf = False
        self._data_lines: list[str] = []
        self._event_name = "message"
        self._event_id: str | None = None
        self.response_bytes = 0
        self.event_count = 0
        self._closed = False

    def _check_time(self) -> None:
        now = self._clock()
        if now - self._started > self.limits.total_timeout_s:
            raise SseProtocolError(
                "total_timeout", "外部流超过总时延上限。", "The external stream exceeded its total time limit.",
            )
        if now - self._last_data_at > self.limits.idle_timeout_s:
            raise SseProtocolError(
                "idle_timeout", "外部流超过空闲时延上限。", "The external stream exceeded its idle time limit.",
            )

    def feed(self, chunk: bytes | bytearray | memoryview) -> list[SseEvent]:
        if self._closed:
            raise SseProtocolError("parser_closed", "SSE 解析器已关闭。", "The SSE parser is already closed.")
        if not isinstance(chunk, (bytes, bytearray, memoryview)):
            raise TypeError("SSE chunks must be bytes")
        self._check_time()
        raw = bytes(chunk)
        if not raw:
            return []
        self.response_bytes += len(raw)
        if self.response_bytes > self.limits.max_response_bytes:
            raise SseProtocolError(
                "response_limit", "外部累计响应字节超过上限。", "The cumulative external response exceeded its byte limit.",
            )
        self._last_data_at = self._clock()
        self._buffer.extend(raw)
        events: list[SseEvent] = []
        while True:
            index, delimiter_size = self._next_delimiter()
            if index < 0:
                if len(self._buffer) > self.limits.max_line_bytes:
                    raise SseProtocolError(
                        "line_limit", "SSE 单行字节超过上限。", "An SSE line exceeded its byte limit.",
                    )
                break
            if index > self.limits.max_line_bytes:
                raise SseProtocolError(
                    "line_limit", "SSE 单行字节超过上限。", "An SSE line exceeded its byte limit.",
                )
            line_bytes = bytes(self._buffer[:index])
            del self._buffer[:index + delimiter_size]
            if self._skip_lf:
                # The preceding CR was already consumed as a delimiter.
                self._skip_lf = False
                if line_bytes == "" and delimiter_size == 1 and raw[:1] == b"\n":
                    continue
            try:
                line = line_bytes.decode("utf-8", "strict")
            except UnicodeDecodeError as exc:
                raise SseProtocolError(
                    "invalid_utf8", "SSE 行不是合法 UTF-8。", "An SSE line was not valid UTF-8.",
                ) from exc
            event = self._consume_line(line)
            if event is not None:
                events.append(event)
        return events

    def _next_delimiter(self) -> tuple[int, int]:
        lf = self._buffer.find(b"\n")
        cr = self._buffer.find(b"\r")
        candidates = [value for value in (lf, cr) if value >= 0]
        if not candidates:
            return -1, 0
        index = min(candidates)
        if self._buffer[index:index + 1] == b"\r":
            if index + 1 < len(self._buffer) and self._buffer[index + 1:index + 2] == b"\n":
                return index, 2
            self._skip_lf = True
            return index, 1
        return index, 1

    def _consume_line(self, line: str) -> SseEvent | None:
        if line == "":
            return self._dispatch()
        if line.startswith(":"):
            return None
        if ":" in line:
            field, value = line.split(":", 1)
            if value.startswith(" "):
                value = value[1:]
        else:
            field, value = line, ""
        if field == "data":
            self._data_lines.append(value)
        elif field == "event":
            self._event_name = value or "message"
        elif field == "id" and "\x00" not in value:
            self._event_id = value
        return None

    def _dispatch(self) -> SseEvent | None:
        if not self._data_lines:
            self._event_name = "message"
            return None
        data = "\n".join(self._data_lines)
        event = SseEvent(data=data, event=self._event_name, event_id=self._event_id)
        self._data_lines = []
        self._event_name = "message"
        self.event_count += 1
        if self.event_count > self.limits.max_events:
            raise SseProtocolError(
                "event_limit", "SSE 事件数超过上限。", "The SSE event count exceeded its limit.",
            )
        return event

    def finish(self) -> list[SseEvent]:
        """Flush a final unterminated line/event, then prohibit further input."""
        if self._closed:
            return []
        self._check_time()
        self._closed = True
        events: list[SseEvent] = []
        if self._buffer:
            if len(self._buffer) > self.limits.max_line_bytes:
                raise SseProtocolError(
                    "line_limit", "SSE 单行字节超过上限。", "An SSE line exceeded its byte limit.",
                )
            try:
                line = bytes(self._buffer).decode("utf-8", "strict")
            except UnicodeDecodeError as exc:
                raise SseProtocolError(
                    "invalid_utf8", "SSE 行不是合法 UTF-8。", "An SSE line was not valid UTF-8.",
                ) from exc
            self._buffer.clear()
            event = self._consume_line(line)
            if event is not None:
                events.append(event)
        event = self._dispatch()
        if event is not None:
            events.append(event)
        return events


@dataclass(frozen=True)
class AnswerStreamResult:
    public_request_id: str
    answer: str
    usage: dict[str, Any] | None
    stats: SseStats
    content_finished: bool


class AnswerSseParser:
    """VLX-specific SSE state machine with answer-only accumulation."""

    def __init__(self, *, limits: SseLimits | None = None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.limits = limits or SseLimits()
        self._parser = IncrementalSseParser(limits=self.limits, clock=clock)
        self._answer: list[str] = []
        self._answer_chars = 0
        self._reasoning_chars = 0
        self._reasoning_bytes = 0
        self._public_request_id: str | None = None
        self._usage: dict[str, Any] | None = None
        self._empty_choices = False
        self._done = False
        self._new_request_callback: Callable[[str], None] | None = None

    @property
    def public_request_id(self) -> str | None:
        return self._public_request_id

    @property
    def done_seen(self) -> bool:
        return self._done

    @property
    def answer_so_far(self) -> str:
        """Diagnostic partial answer; clients must not ship it after cancellation."""
        return "".join(self._answer)

    def stats(self) -> SseStats:
        return SseStats(
            event_count=self._parser.event_count,
            response_bytes=self._parser.response_bytes,
            answer_chars=self._answer_chars,
            reasoning_chars_discarded=self._reasoning_chars,
            reasoning_bytes_discarded=self._reasoning_bytes,
            empty_choices_seen=self._empty_choices,
            done_seen=self._done,
        )

    def feed(self, chunk: bytes, *, on_public_request_id: Callable[[str], None] | None = None) -> None:
        for event in self._parser.feed(chunk):
            self._consume_event(event, on_public_request_id=on_public_request_id)

    def finish(self, *, on_public_request_id: Callable[[str], None] | None = None) -> AnswerStreamResult:
        for event in self._parser.finish():
            self._consume_event(event, on_public_request_id=on_public_request_id)
        if not self._done:
            raise SseProtocolError(
                "stream_truncated", "外部流在收到 DONE 前结束。", "The external stream ended before DONE.",
            )
        if not self._public_request_id:
            raise SseProtocolError(
                "request_id_missing", "外部流缺少公开请求标识。", "The external stream had no public request identifier.",
            )
        answer = "".join(self._answer)
        if not answer.strip():
            raise SseProtocolError(
                "empty_answer", "外部流正常结束但答案为空。", "The external stream completed with an empty answer.",
            )
        return AnswerStreamResult(
            public_request_id=self._public_request_id,
            answer=answer,
            usage=self._usage,
            stats=self.stats(),
            content_finished=self._empty_choices,
        )

    def _consume_event(self, event: SseEvent,
                       *, on_public_request_id: Callable[[str], None] | None) -> None:
        if self._done:
            code = "duplicate_done" if event.data.strip() == "[DONE]" else "event_after_done"
            raise SseProtocolError(
                code, "DONE 之后收到了额外事件。", "An additional event arrived after DONE.",
            )
        if event.data.strip() == "[DONE]":
            self._done = True
            return
        try:
            payload = json.loads(event.data)
        except (json.JSONDecodeError, TypeError) as exc:
            raise SseProtocolError(
                "invalid_json", "SSE data 事件不是合法 JSON。", "An SSE data event was not valid JSON.",
            ) from exc
        if not isinstance(payload, dict):
            raise SseProtocolError(
                "invalid_frame", "SSE JSON 帧必须是对象。", "An SSE JSON frame must be an object.",
            )
        identifiers = [payload.get(key) for key in ("id", "request_id") if payload.get(key) is not None]
        if identifiers:
            if any(not isinstance(value, str) or not value.strip() for value in identifiers):
                raise SseProtocolError(
                    "invalid_request_id", "公开请求标识无效。", "The public request identifier was invalid.",
                )
            if len(set(identifiers)) != 1:
                raise SseProtocolError(
                    "request_id_mismatch", "同一外部流出现不同请求标识。", "The external stream contained conflicting request identifiers.",
                )
            request_id = identifiers[0]
            if self._public_request_id is not None and request_id != self._public_request_id:
                raise SseProtocolError(
                    "request_id_mismatch", "同一外部流出现不同请求标识。", "The external stream changed its public request identifier.",
                )
            if self._public_request_id is None:
                self._public_request_id = request_id
                if on_public_request_id is not None:
                    on_public_request_id(request_id)
        self._consume_usage(payload.get("usage"))
        choices = payload.get("choices", [])
        if not isinstance(choices, list):
            raise SseProtocolError(
                "invalid_frame", "choices 必须是数组。", "The choices field must be an array.",
            )
        if not choices:
            self._empty_choices = True
            return
        if len(choices) != 1 or not isinstance(choices[0], dict):
            raise SseProtocolError(
                "ambiguous_choices", "外部流必须只包含一个答案分支。", "The external stream must contain exactly one answer choice.",
            )
        delta = choices[0].get("delta", {})
        if not isinstance(delta, dict):
            raise SseProtocolError(
                "invalid_frame", "delta 必须是对象。", "The delta field must be an object.",
            )
        reasoning = delta.get("reasoning_content")
        if reasoning is not None:
            if not isinstance(reasoning, str):
                raise SseProtocolError(
                    "invalid_frame", "reasoning 增量必须是字符串。", "A reasoning delta must be a string.",
                )
            self._reasoning_chars += len(reasoning)
            self._reasoning_bytes += len(reasoning.encode("utf-8"))
            if self._reasoning_bytes > self.limits.max_reasoning_bytes:
                raise SseProtocolError(
                    "reasoning_limit", "累计丢弃推理字节超过上限。", "Discarded reasoning bytes exceeded their limit.",
                )
        content = delta.get("content")
        if content is not None:
            if not isinstance(content, str):
                raise SseProtocolError(
                    "invalid_frame", "答案增量必须是字符串。", "An answer delta must be a string.",
                )
            self._answer_chars += len(content)
            if self._answer_chars > self.limits.max_answer_chars:
                raise SseProtocolError(
                    "answer_limit", "累计答案字符超过上限。", "The accumulated answer exceeded its character limit.",
                )
            self._answer.append(content)

    def _consume_usage(self, usage: Any) -> None:
        if usage is None:
            return
        if not isinstance(usage, dict):
            raise SseProtocolError(
                "invalid_usage", "usage 必须是对象。", "The usage field must be an object.",
            )
        # Numeric public usage is sufficient for cost accounting. Ignore every
        # other field so untrusted text/URLs cannot enter an immutable manifest.
        allowed = {
            "model_calls", "input_tokens", "output_tokens", "prompt_tokens",
            "completion_tokens", "total_tokens", "reasoning_tokens", "credits",
        }
        projected: dict[str, int | float] = {}
        for key, value in usage.items():
            if key not in allowed or value is None:
                continue
            if (isinstance(value, bool) or not isinstance(value, (int, float))
                    or not math.isfinite(float(value)) or value < 0):
                raise SseProtocolError(
                    "invalid_usage", "usage 含有无效数值。", "The usage field contained an invalid number.",
                )
            projected[key] = value
        if projected:
            self._usage = {**(self._usage or {}), **projected}


__all__ = [
    "AnswerSseParser", "AnswerStreamResult", "IncrementalSseParser", "SseEvent",
    "SseLimits", "SseProtocolError",
]
