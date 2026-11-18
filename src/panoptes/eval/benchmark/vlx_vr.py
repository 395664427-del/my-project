"""VLX-VR streaming client with explicit fake/real transports.

The client performs exactly one stream request per :meth:`VLXClient.run` call.
It never retries a paid request automatically and never exposes raw reasoning.
"""
from __future__ import annotations

import itertools
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable, Iterable, Protocol

import requests

from .external_config import ExternalConfig
from .sse import AnswerSseParser, SseLimits, SseProtocolError
from .contracts import SseStats


class ExternalTransportError(RuntimeError):
    pass


class TransportResponse(Protocol):
    status_code: int
    headers: Any

    def iter_bytes(self) -> Iterable[bytes]: ...
    def close(self) -> None: ...


class VLXTransport(Protocol):
    def stream(self, *, url: str, headers: dict[str, str], payload: dict[str, Any],
               timeout: tuple[float, float]) -> TransportResponse: ...

    def stop(self, *, url: str, headers: dict[str, str], public_request_id: str,
             timeout: tuple[float, float]) -> TransportResponse: ...


class _RequestsResponse:
    def __init__(self, response: requests.Response) -> None:
        self._response = response
        self.status_code = response.status_code
        self.headers = response.headers

    def iter_bytes(self) -> Iterable[bytes]:
        for chunk in self._response.iter_content(chunk_size=16 * 1024):
            if chunk:
                yield chunk

    def close(self) -> None:
        self._response.close()


class RequestsVLXTransport:
    """Real transport. Construct explicitly; tests use :class:`FakeVLXTransport`."""

    def __init__(self, session: requests.Session | None = None) -> None:
        self._session = session or requests.Session()
        self._session.max_redirects = 0
        if hasattr(self._session, "get_adapter"):
            for prefix in ("https://", "http://"):
                adapter = self._session.get_adapter(prefix)
                if hasattr(adapter, "max_retries"):
                    adapter.max_retries = 0

    def stream(self, *, url: str, headers: dict[str, str], payload: dict[str, Any],
               timeout: tuple[float, float]) -> TransportResponse:
        try:
            response = self._session.post(
                url, headers={**headers, "Accept-Encoding": "identity"}, json=payload,
                timeout=timeout, stream=True, allow_redirects=False,
            )
        except requests.Timeout as exc:
            raise TimeoutError("VLX stream request timed out") from exc
        except requests.RequestException as exc:
            raise ExternalTransportError(type(exc).__name__) from exc
        return _RequestsResponse(response)

    def stop(self, *, url: str, headers: dict[str, str], public_request_id: str,
             timeout: tuple[float, float]) -> TransportResponse:
        try:
            response = self._session.post(
                url, headers=headers, json={"request_id": public_request_id},
                timeout=timeout, stream=False, allow_redirects=False,
            )
        except requests.Timeout as exc:
            raise TimeoutError("VLX stop request timed out") from exc
        except requests.RequestException as exc:
            raise ExternalTransportError(type(exc).__name__) from exc
        return _RequestsResponse(response)


@dataclass
class FakeStream:
    chunks: list[bytes | BaseException]
    status_code: int = 200
    content_type: str = "text/event-stream"


class _FakeResponse:
    def __init__(self, spec: FakeStream) -> None:
        self.status_code = spec.status_code
        self.headers = {"Content-Type": spec.content_type}
        self._chunks = list(spec.chunks)
        self.closed = False

    def iter_bytes(self) -> Iterable[bytes]:
        for chunk in self._chunks:
            if self.closed:
                return
            if isinstance(chunk, BaseException):
                raise chunk
            yield chunk

    def close(self) -> None:
        self.closed = True


class FakeVLXTransport:
    """Deterministic offline transport with observable stream/stop call counts."""

    def __init__(self, streams: list[FakeStream], *, stop_outcomes: list[bool | BaseException] | None = None) -> None:
        self._streams = list(streams)
        self._stop_outcomes = list(stop_outcomes or [])
        self.stream_calls: list[dict[str, Any]] = []
        self.stop_calls: list[str] = []

    def stream(self, *, url: str, headers: dict[str, str], payload: dict[str, Any],
               timeout: tuple[float, float]) -> TransportResponse:
        # Headers are deliberately not retained: they contain runtime credentials.
        self.stream_calls.append({"url": url, "payload": payload, "timeout": timeout})
        if not self._streams:
            raise AssertionError("unexpected VLX stream request (possible automatic retry)")
        return _FakeResponse(self._streams.pop(0))

    def stop(self, *, url: str, headers: dict[str, str], public_request_id: str,
             timeout: tuple[float, float]) -> TransportResponse:
        self.stop_calls.append(public_request_id)
        outcome = self._stop_outcomes.pop(0) if self._stop_outcomes else True
        if isinstance(outcome, BaseException):
            raise outcome
        return _FakeResponse(FakeStream([], status_code=204 if outcome else 500, content_type="application/json"))


@dataclass(frozen=True)
class StopResult:
    status: str
    error: dict[str, str] | None = None


@dataclass
class VLXResult:
    external_attempt_id: str
    revision: int
    status: str
    public_request_id: str | None
    answer: str | None
    stats: SseStats
    usage: dict[str, Any] | None
    stop_status: str = "not_requested"
    stop_error: dict[str, str] | None = None
    late_result_status: str = "none"
    error: dict[str, str] | None = None
    content_finished: bool = False

    @property
    def ok(self) -> bool:
        return self.status == "completed"


@dataclass
class _CallState:
    attempt_id: str
    revision: int
    sequence: int
    public_request_id: str | None = None
    response: TransportResponse | None = None
    cancelled: bool = False
    terminal: bool = False
    late_result_status: str = "none"
    stop_status: str = "not_requested"
    stop_error: dict[str, str] | None = None


_ZERO_STATS = SseStats(
    event_count=0, response_bytes=0, answer_chars=0,
    reasoning_chars_discarded=0, reasoning_bytes_discarded=0,
    empty_choices_seen=False, done_seen=False,
)


def _reason(code: str, zh: str, en: str) -> dict[str, str]:
    return {"reason_code": code, "detail_zh": zh, "detail_en": en}


class VLXClient:
    """Synchronous streaming client with thread-safe cancellation tombstones.

    ``is_current`` and ``late_request_status`` are persistence hooks for the
    caller's attempt ledger. They let a restarted process reject an old public
    request before accepting any answer; this module itself does not create a
    second run store.
    """

    def __init__(self, config: ExternalConfig, *, transport: VLXTransport,
                 limits: SseLimits | None = None,
                 clock: Callable[[], float] = time.monotonic,
                 connect_timeout_s: float = 10.0) -> None:
        self.config = config
        self.transport = transport
        self.limits = limits or SseLimits()
        self._clock = clock
        self._connect_timeout_s = connect_timeout_s
        self._lock = threading.RLock()
        self._states: dict[tuple[str, int], _CallState] = {}
        self._public_states: dict[str, _CallState] = {}
        self._sequence = itertools.count(1)

    def run(self, *, external_attempt_id: str, question: str, video_url: str,
            revision: int = 1, cancel_event: threading.Event | None = None,
            on_public_request_id: Callable[[str], None] | None = None,
            is_current: Callable[[str, int], bool] | None = None,
            late_request_status: Callable[[str], str | None] | None = None) -> VLXResult:
        if revision < 1:
            raise ValueError("revision must be >= 1")
        if not external_attempt_id.strip():
            raise ValueError("external_attempt_id is required")
        previous_to_stop: list[_CallState] = []
        with self._lock:
            key = (external_attempt_id, revision)
            if key in self._states:
                raise ValueError("duplicate external attempt revision; automatic retry is forbidden")
            for (old_attempt, _), old in self._states.items():
                if old_attempt == external_attempt_id and not old.terminal:
                    old.cancelled = True
                    old.late_result_status = "rejected_revision"
                    previous_to_stop.append(old)
            state = _CallState(external_attempt_id, revision, next(self._sequence))
            self._states[key] = state
        for old in previous_to_stop:
            self._stop_state(old)

        parser = AnswerSseParser(limits=self.limits, clock=self._clock)
        if cancel_event is not None and cancel_event.is_set():
            state.cancelled = True
            state.terminal = True
            return self._result(state, parser, status="cancelled",
                                error=_reason("cancelled_before_send", "发送前已取消。", "Cancelled before the request was sent."))
        if is_current is not None and not is_current(external_attempt_id, revision):
            state.cancelled = True
            state.terminal = True
            state.late_result_status = "rejected_superseded"
            return self._result(state, parser, status="cancelled",
                                error=_reason("stale_attempt", "该尝试已被取代，未发送请求。", "The attempt was stale; no request was sent."))

        response: TransportResponse | None = None
        try:
            payload = self.config.request_body(question=question, video_url=video_url)
            # Exactly one call. There is no exception-based retry loop anywhere.
            response = self.transport.stream(
                url=self.config.stream_url, headers=self.config.headers(sse=True), payload=payload,
                timeout=(min(self._connect_timeout_s, self.limits.total_timeout_s),
                         min(self.limits.idle_timeout_s, self.limits.total_timeout_s)),
            )
            with self._lock:
                state.response = response
            self._check_response(response, stream=True)
            for chunk in response.iter_bytes():
                if self._cancellation_needed(state, cancel_event, is_current):
                    self._stop_state(state)
                    return self._result(state, parser, status="cancelled",
                                        error=_reason("cancelled", "外部调用已取消，迟到内容已隔离。", "The external call was cancelled; late content was isolated."))

                def request_id_seen(public_id: str) -> None:
                    with self._lock:
                        state.public_request_id = public_id
                        self._public_states[public_id] = state
                    if on_public_request_id is not None:
                        on_public_request_id(public_id)
                    persisted_late = late_request_status(public_id) if late_request_status else None
                    if persisted_late:
                        with self._lock:
                            state.cancelled = True
                            state.late_result_status = self._normalize_late(persisted_late)

                parser.feed(chunk, on_public_request_id=request_id_seen)
                if self._cancellation_needed(state, cancel_event, is_current):
                    self._stop_state(state)
                    return self._result(state, parser, status="cancelled",
                                        error=_reason("cancelled", "外部调用已取消，迟到内容已隔离。", "The external call was cancelled; late content was isolated."))
                if parser.done_seen:
                    break
            parsed = parser.finish(on_public_request_id=request_id_seen)
            if self._cancellation_needed(state, cancel_event, is_current):
                self._stop_state(state)
                return self._result(state, parser, status="cancelled",
                                    error=_reason("cancelled", "外部调用已取消，答案不会生效。", "The external call was cancelled; its answer was not accepted."))
            return self._result(
                state, parser, status="completed", answer=parsed.answer,
                usage=parsed.usage, content_finished=parsed.content_finished,
            )
        except SseProtocolError as exc:
            if state.cancelled:
                self._stop_state(state)
                return self._result(state, parser, status="cancelled", error=exc.as_reason())
            status = "timed_out" if exc.code in {"idle_timeout", "total_timeout"} else "invalid_output"
            return self._result(state, parser, status=status, error=exc.as_reason())
        except (TimeoutError, requests.Timeout):
            return self._result(
                state, parser, status="timed_out",
                error=_reason("transport_timeout", "外部传输超时；未自动重试。", "The external transport timed out; no automatic retry was made."),
            )
        except Exception as exc:
            # Do not persist exception text: it may contain a signed URL or header.
            code = "redirect_blocked" if isinstance(exc, ExternalTransportError) and str(exc) == "redirect_blocked" else "transport_failed"
            if isinstance(exc, ExternalTransportError) and str(exc).startswith("http_"):
                code = str(exc)
            return self._result(
                state, parser, status="failed",
                error=_reason(code, "外部请求失败；未自动重试。", "The external request failed; no automatic retry was made."),
            )
        finally:
            if response is not None:
                response.close()
            with self._lock:
                state.terminal = True

    def cancel(self, external_attempt_id: str, *, revision: int | None = None) -> StopResult:
        """Cancel the latest (or selected) attempt and best-effort stop it remotely."""
        with self._lock:
            candidates = [
                state for (attempt, old_revision), state in self._states.items()
                if attempt == external_attempt_id and (revision is None or old_revision == revision)
            ]
            if not candidates:
                return StopResult("not_requested", _reason("attempt_not_found", "未找到外部尝试。", "The external attempt was not found."))
            state = max(candidates, key=lambda item: item.sequence)
            if state.terminal:
                return StopResult("not_requested", _reason("already_terminal", "外部尝试已结束。", "The external attempt was already terminal."))
            state.cancelled = True
            state.late_result_status = "rejected_cancelled"
        return self._stop_state(state)

    def cancel_public_request(self, public_request_id: str) -> StopResult:
        with self._lock:
            state = self._public_states.get(public_request_id)
            if state is not None and not state.terminal:
                state.cancelled = True
                state.late_result_status = "rejected_cancelled"
            else:
                state = None
        if state is not None:
            return self._stop_state(state)
        # Recovery path: a caller that persisted only the public ID can still
        # request one remote stop after a process restart.
        recovered = _CallState("recovered", 1, next(self._sequence), public_request_id=public_request_id)
        recovered.cancelled = True
        recovered.late_result_status = "rejected_cancelled"
        return self._stop_state(recovered)

    def supersede(self, external_attempt_id: str, *, revision: int | None = None,
                  reason: str = "rejected_superseded") -> StopResult:
        late = self._normalize_late(reason)
        with self._lock:
            candidates = [
                state for (attempt, old_revision), state in self._states.items()
                if attempt == external_attempt_id and (revision is None or old_revision == revision)
                and not state.terminal
            ]
            if not candidates:
                return StopResult("not_requested")
            state = max(candidates, key=lambda item: item.sequence)
            state.cancelled = True
            state.late_result_status = late
        return self._stop_state(state)

    @staticmethod
    def _normalize_late(reason: str) -> str:
        aliases = {
            "cancelled": "rejected_cancelled", "superseded": "rejected_superseded",
            "revision": "rejected_revision", "rejected_cancelled": "rejected_cancelled",
            "rejected_superseded": "rejected_superseded", "rejected_revision": "rejected_revision",
        }
        if reason not in aliases:
            raise ValueError("unsupported late-result reason")
        return aliases[reason]

    @staticmethod
    def _cancellation_needed(state: _CallState, cancel_event: threading.Event | None,
                             is_current: Callable[[str, int], bool] | None) -> bool:
        if cancel_event is not None and cancel_event.is_set() and not state.cancelled:
            state.cancelled = True
            state.late_result_status = "rejected_cancelled"
        if is_current is not None and not is_current(state.attempt_id, state.revision) and not state.cancelled:
            state.cancelled = True
            state.late_result_status = "rejected_superseded"
        return state.cancelled

    def _stop_state(self, state: _CallState) -> StopResult:
        with self._lock:
            if state.stop_status != "not_requested":
                return StopResult(state.stop_status, state.stop_error)
            if not state.public_request_id:
                return StopResult("not_requested", _reason(
                    "public_request_id_missing", "尚无公开请求标识，无法远程停止。",
                    "No public request identifier was available for remote stop.",
                ))
            state.stop_status = "requested"
            public_id = state.public_request_id
            response = state.response
        try:
            stop_response = self.transport.stop(
                url=self.config.stop_url, headers=self.config.headers(sse=False),
                public_request_id=public_id,
                timeout=(min(self._connect_timeout_s, self.limits.total_timeout_s),
                         min(self.limits.idle_timeout_s, self.limits.total_timeout_s)),
            )
            try:
                self._check_response(stop_response, stream=False)
            finally:
                stop_response.close()
        except Exception:
            result = StopResult("failed", _reason(
                "stop_failed", "远程停止失败；结果仍已隔离，远端可能继续计费。",
                "Remote stop failed; the result remains isolated and remote billing may continue.",
            ))
        else:
            result = StopResult("succeeded")
        finally:
            if response is not None:
                response.close()
        with self._lock:
            state.stop_status = result.status
            state.stop_error = result.error
        return result

    @staticmethod
    def _check_response(response: TransportResponse, *, stream: bool) -> None:
        if 300 <= response.status_code < 400:
            raise ExternalTransportError("redirect_blocked")
        if not 200 <= response.status_code < 300:
            raise ExternalTransportError(f"http_{response.status_code}")
        if stream:
            content_type = ""
            if hasattr(response.headers, "get"):
                content_type = str(response.headers.get("Content-Type", "")).lower()
            if "text/event-stream" not in content_type:
                raise ExternalTransportError("http_invalid_content_type")

    @staticmethod
    def _result(state: _CallState, parser: AnswerSseParser, *, status: str,
                answer: str | None = None, usage: dict[str, Any] | None = None,
                error: dict[str, str] | None = None, content_finished: bool = False) -> VLXResult:
        # A cancelled/superseded result can never expose its partially accumulated answer.
        safe_answer = answer if status == "completed" and not state.cancelled else None
        safe_usage = usage if status == "completed" and not state.cancelled else None
        return VLXResult(
            external_attempt_id=state.attempt_id, revision=state.revision, status=status,
            public_request_id=state.public_request_id or parser.public_request_id,
            answer=safe_answer, stats=parser.stats(), usage=safe_usage,
            stop_status=state.stop_status, stop_error=state.stop_error,
            late_result_status=state.late_result_status, error=error,
            content_finished=content_finished,
        )


__all__ = [
    "ExternalTransportError", "FakeStream", "FakeVLXTransport", "RequestsVLXTransport",
    "StopResult", "VLXClient", "VLXResult", "VLXTransport",
]
