"""Child-side decode telemetry client; only installed in controlled processes."""
from __future__ import annotations

import contextlib
import itertools
import json
import os
import socket
import threading
from types import SimpleNamespace
from typing import Any

_SOCKET = "PANOPTES_PARITY_TELEMETRY_SOCKET"
_RUN_ID = "PANOPTES_PARITY_TELEMETRY_RUN_ID"
_NONCE = "PANOPTES_PARITY_TELEMETRY_NONCE"
_lock = threading.Lock()
_writer: dict[str, Any] | None = None
_call_ids = itertools.count(1)


class ParityTelemetryError(RuntimeError):
    pass


def _request(payload: dict[str, Any]) -> dict[str, Any]:
    path = os.environ.get(_SOCKET)
    if not path or payload.get("run_id") != os.environ.get(_RUN_ID):
        raise ParityTelemetryError("decode telemetry is not configured")
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            connection.settimeout(2.0)
            connection.connect(path)
            connection.sendall((json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n").encode())
            data = bytearray()
            while not data.endswith(b"\n"):
                chunk = connection.recv(1024)
                if not chunk:
                    break
                data.extend(chunk)
                if len(data) > 4096:
                    raise ParityTelemetryError("decode telemetry response too large")
        response = json.loads(bytes(data).decode())
    except ParityTelemetryError:
        raise
    except Exception as exc:
        raise ParityTelemetryError("decode telemetry failed closed") from exc
    if not isinstance(response, dict) or not isinstance(response.get("allow"), bool):
        raise ParityTelemetryError("invalid decode telemetry response")
    return response


def _counter(value: Any, minimum: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= minimum


def _register(source: str) -> None:
    global _writer
    response = _request({
        "op": "decode_register", "run_id": os.environ.get(_RUN_ID),
        "nonce": os.environ.get(_NONCE), "seq_hint": 0, "source": source,
    })
    if (response["allow"] is not True or not isinstance(response.get("writer"), str)
            or response.get("writer_seq") != 0 or not isinstance(response.get("nonce"), str)):
        raise ParityTelemetryError("decode writer registration denied")
    _writer = {"writer": response["writer"], "nonce": response["nonce"], "writer_seq": 0}


def _event(op: str, *, source: str, call_id: str, engine: str,
           frames: int = 0, pts: list[float] | None = None,
           success: bool = False) -> None:
    global _writer
    if _writer is None:
        _register(source)
    assert _writer is not None
    expected = _writer["writer_seq"] + 1
    payload = {
        "op": op, "run_id": os.environ.get(_RUN_ID), "nonce": _writer["nonce"],
        "seq_hint": expected, "source": source, "call_id": call_id, "engine": engine,
    }
    if op == "decode_end":
        payload.update(frames=frames, pts=list(pts or []), success=bool(success))
    response = _request(payload)
    if (response.get("writer") != _writer["writer"]
            or response.get("writer_seq") != expected
            or not _counter(response.get("seq"), 1)
            or not isinstance(response.get("nonce"), str)):
        _writer = None
        raise ParityTelemetryError("decode writer sequence denied")
    _writer["writer_seq"] = expected
    _writer["nonce"] = response["nonce"]
    if response["allow"] is not True:
        raise ParityTelemetryError("decode telemetry event denied")


def start_decode(engine: str, call_id: str, source: str) -> dict[str, Any]:
    with _lock:
        _event("decode_start", source=source, call_id=call_id, engine=engine)
    return {"engine": engine, "call_id": call_id, "source": source, "done": False}


def finish_decode(token: dict[str, Any], *, success: bool,
                  frames: int = 0, pts: list[float] | None = None) -> None:
    if token.get("done"):
        return
    with _lock:
        _event("decode_end", source=token["source"], call_id=token["call_id"],
               engine=token["engine"], frames=frames, pts=pts, success=success)
        token["done"] = True


@contextlib.contextmanager
def decode_call(engine: str, source: str):
    call_id = f"call-{next(_call_ids)}"
    if not os.environ.get(_SOCKET):
        yield SimpleNamespace(frames=0, pts=[], success=True)
        return
    token = start_decode(engine, call_id, source)
    recorder = SimpleNamespace(frames=0, pts=[], success=False)
    try:
        yield recorder
    except BaseException:
        recorder.success = False
        raise
    finally:
        finish_decode(token, success=recorder.success,
                      frames=recorder.frames, pts=recorder.pts)
