"""Parent-timed OpenCV/ffmpeg decode telemetry over a short Unix socket."""
from __future__ import annotations

import hmac
import json
import os
import re
import secrets
import socket
import tempfile
import threading
import time
from pathlib import Path
from typing import Any

from .common import RunnerError, canonical_json_bytes, require, valid_id

TELEMETRY_SOCKET_ENV = "PANOPTES_PARITY_TELEMETRY_SOCKET"
TELEMETRY_RUN_ID_ENV = "PANOPTES_PARITY_TELEMETRY_RUN_ID"
TELEMETRY_NONCE_ENV = "PANOPTES_PARITY_TELEMETRY_NONCE"
_ID = re.compile(r"^[A-Za-z0-9_.:-]{1,96}$")


def telemetry_environment(hub: "TelemetryHub") -> dict[str, str]:
    return {
        TELEMETRY_SOCKET_ENV: os.fspath(hub.socket_path),
        TELEMETRY_RUN_ID_ENV: hub.run_id,
        TELEMETRY_NONCE_ENV: hub.master_nonce,
    }


class TelemetryHub:
    """Parent-owned decode intervals; child-supplied seconds are never trusted."""

    def __init__(self, attempt_dir: Path, run_id: str) -> None:
        require(valid_id(run_id), "RUN_ID_INVALID", "遥测 run_id 无效。", "Invalid telemetry run_id.")
        self.attempt_dir = attempt_dir
        self.run_id = run_id
        self.master_nonce = secrets.token_urlsafe(32)
        self._channel_dir: Path | None = None
        self.socket_path = Path()
        self._sock: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._writers: dict[str, dict[str, Any]] = {}
        self._nonces: dict[str, str] = {}
        self._active: dict[tuple[str, str], dict[str, Any]] = {}
        self._completed: list[dict[str, Any]] = []
        self._events = 0
        self._protocol_denied = 0
        self._channel_intact = True
        self._socket_identity: tuple[int, int] | None = None

    def start(self) -> None:
        self._channel_dir = Path(tempfile.mkdtemp(prefix="p043t-", dir="/tmp"))
        self.socket_path = self._channel_dir / "s.sock"
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            sock.bind(os.fspath(self.socket_path))
            os.chmod(self.socket_path, 0o600)
            sock.listen(128)
            sock.settimeout(0.05)
        except Exception:
            sock.close()
            self._channel_dir.rmdir()
            raise
        self._sock = sock
        stat = self.socket_path.stat()
        self._socket_identity = (stat.st_dev, stat.st_ino)
        self._thread = threading.Thread(target=self._serve, daemon=True,
                                        name=f"parity-decode-telemetry-{self.run_id}")
        self._thread.start()

    @staticmethod
    def _send(connection: socket.socket, payload: dict[str, Any]) -> None:
        try:
            connection.sendall(canonical_json_bytes(payload))
        except OSError:
            pass

    def _deny(self, connection: socket.socket, error: str) -> None:
        with self._lock:
            self._protocol_denied += 1
        self._send(connection, {"allow": False, "error": error})

    def _register(self, connection: socket.socket) -> None:
        with self._lock:
            writer_id = f"d{len(self._writers) + 1}"
            nonce = secrets.token_urlsafe(32)
            self._writers[writer_id] = {"writer_seq": 0, "current_nonce": nonce}
            self._nonces[nonce] = writer_id
        self._send(connection, {"allow": True, "writer": writer_id, "writer_seq": 0, "nonce": nonce})

    def _next_writer(self, nonce: str) -> tuple[str, dict[str, Any]] | None:
        writer_id = self._nonces.get(nonce)
        writer = self._writers.get(writer_id or "")
        return (writer_id, writer) if writer is not None else None

    def _rotate(self, writer_id: str, writer: dict[str, Any], nonce: str) -> str:
        next_nonce = secrets.token_urlsafe(32)
        self._nonces.pop(nonce, None)
        self._nonces[next_nonce] = writer_id
        writer["current_nonce"] = next_nonce
        return next_nonce

    def _handle_event(self, connection: socket.socket, request: dict[str, Any]) -> None:
        op = request.get("op")
        nonce = request["nonce"]
        with self._lock:
            if op == "decode_register":
                if request["seq_hint"] != 0 or not hmac.compare_digest(nonce, self.master_nonce):
                    invalid = True
                else:
                    invalid = False
                if invalid:
                    self._protocol_denied += 1
                    response = {"allow": False, "error": "TELEMETRY_REGISTRATION_DENIED"}
                else:
                    writer_id = f"d{len(self._writers) + 1}"
                    new_nonce = secrets.token_urlsafe(32)
                    self._writers[writer_id] = {"writer_seq": 0, "current_nonce": new_nonce}
                    self._nonces[new_nonce] = writer_id
                    response = {"allow": True, "writer": writer_id, "writer_seq": 0, "nonce": new_nonce}
            else:
                found = self._next_writer(nonce)
                if found is None:
                    self._protocol_denied += 1
                    response = {"allow": False, "error": "TELEMETRY_WRITER_DENIED"}
                else:
                    writer_id, writer = found
                    expected = writer["writer_seq"] + 1
                    if (request["seq_hint"] != expected
                            or writer.get("current_nonce") != nonce
                            or self._nonces.get(nonce) != writer_id):
                        self._protocol_denied += 1
                        response = {"allow": False, "error": "TELEMETRY_SEQUENCE_DENIED"}
                    else:
                        writer["writer_seq"] = expected
                        self._events += 1
                        response = self._apply_event(writer_id, request)
                        if response.get("allow") is not False:
                            response.update({
                                "writer": writer_id,
                                "writer_seq": expected,
                                "seq": self._events,
                                "nonce": self._rotate(writer_id, writer, nonce),
                            })
        self._send(connection, response)

    def _apply_event(self, writer_id: str, request: dict[str, Any]) -> dict[str, Any]:
        op = request["op"]
        call_id = request.get("call_id")
        engine = request.get("engine")
        if not isinstance(call_id, str) or not _ID.fullmatch(call_id) or not isinstance(engine, str):
            self._protocol_denied += 1
            return {"allow": False, "error": "TELEMETRY_CALL_INVALID"}
        key = (writer_id, call_id)
        now = time.monotonic()
        if op == "decode_start":
            if key in self._active:
                self._protocol_denied += 1
                return {"allow": False, "error": "TELEMETRY_DUPLICATE_START"}
            self._active[key] = {"writer": writer_id, "call_id": call_id,
                                 "engine": engine, "started": now}
            return {"allow": True}
        if op != "decode_end" or key not in self._active:
            self._protocol_denied += 1
            return {"allow": False, "error": "TELEMETRY_END_WITHOUT_START"}
        frames = request.get("frames")
        pts = request.get("pts")
        if (not isinstance(frames, int) or isinstance(frames, bool) or frames < 0
                or not isinstance(pts, list) or len(pts) != frames
                or any(not isinstance(value, (int, float)) or isinstance(value, bool) for value in pts)):
            self._protocol_denied += 1
            return {"allow": False, "error": "TELEMETRY_FRAME_FACTS_INVALID"}
        started = self._active.pop(key)
        self._completed.append({
            **started,
            "seconds": max(0.0, now - started["started"]),
            "frames": frames,
            "pts": list(pts),
            "success": request.get("success") is True,
            "complete": True,
            "late": False,
        })
        return {"allow": True}

    def _handle(self, connection: socket.socket) -> None:
        try:
            connection.settimeout(2.0)
            data = bytearray()
            while not data.endswith(b"\n"):
                chunk = connection.recv(1024)
                if not chunk:
                    break
                data.extend(chunk)
                if len(data) > 4096:
                    self._deny(connection, "TELEMETRY_REQUEST_TOO_LARGE")
                    return
            request = json.loads(bytes(data).decode("utf-8"))
            required = {"op", "run_id", "nonce", "seq_hint", "source", "call_id", "engine"}
            if (not isinstance(request, dict)
                    or request.get("op") == "decode_register" and set(request) != {
                        "op", "run_id", "nonce", "seq_hint", "source"}
                    or request.get("op") != "decode_register" and not required.issubset(request)
                    or request.get("run_id") != self.run_id
                    or not isinstance(request.get("nonce"), str)
                    or not isinstance(request.get("seq_hint"), int)
                    or isinstance(request.get("seq_hint"), bool)
                    or not isinstance(request.get("source"), str)
                    or not _ID.fullmatch(request["source"])
                    or request.get("op") not in {"decode_register", "decode_start", "decode_end"}):
                self._deny(connection, "TELEMETRY_REQUEST_INVALID")
                return
            self._handle_event(connection, request)
        except (OSError, UnicodeError, json.JSONDecodeError, ValueError, TypeError):
            self._deny(connection, "TELEMETRY_REQUEST_PARSE_DENIED")

    def _serve(self) -> None:
        while not self._stop.is_set():
            try:
                assert self._sock is not None
                connection, _ = self._sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                self._handle(connection)
            finally:
                connection.close()

    def current_decode_seconds(self) -> float:
        now = time.monotonic()
        with self._lock:
            return (sum(call["seconds"] for call in self._completed)
                    + sum(now - call["started"] for call in self._active.values()))

    def _check_channel(self) -> None:
        try:
            stat = self.socket_path.stat()
            identity = (stat.st_dev, stat.st_ino)
        except OSError:
            self._channel_intact = False
            return
        if identity != self._socket_identity:
            self._channel_intact = False

    def snapshot(self) -> dict[str, Any]:
        self._check_channel()
        with self._lock:
            calls = [dict(call) for call in self._completed]
            engines: dict[str, dict[str, Any]] = {}
            for call in calls:
                engine = engines.setdefault(call["engine"], {"seconds": 0.0, "calls": 0, "frames": 0})
                engine["seconds"] += call["seconds"]
                engine["calls"] += 1
                engine["frames"] += call["frames"]
            return {
                "schema_version": "043-decode-telemetry@1",
                "authority": "parent_monotonic_append_only_intervals",
                "decode_seconds": sum(call["seconds"] for call in calls),
                "decode_calls": len(calls),
                "active_decode_calls": len(self._active),
                "decode_complete": (not self._active and self._channel_intact
                                    and all(call["complete"] for call in calls)),
                "decoded_frames": sum(call["frames"] for call in calls),
                "by_engine": engines,
                "calls": calls,
                "events": self._events,
                "protocol_denied": self._protocol_denied,
                "channel_intact": self._channel_intact,
            }

    def close(self) -> dict[str, Any]:
        self._check_channel()
        if self._thread is not None and not self._thread.is_alive():
            self._channel_intact = False
        now = time.monotonic()
        with self._lock:
            for key, started in list(self._active.items()):
                self._completed.append({
                    **started,
                    "seconds": max(0.0, now - started["started"]),
                    "frames": 0,
                    "pts": [],
                    "success": False,
                    "complete": False,
                    "late": True,
                })
                self._active.pop(key, None)
        self._stop.set()
        if self._sock is not None:
            self._sock.close()
        if self._thread is not None:
            self._thread.join(timeout=1.0)
        result = self.snapshot()
        try:
            self.socket_path.unlink()
        except FileNotFoundError:
            pass
        except OSError as exc:
            raise RunnerError("TELEMETRY_CLEANUP_FAILED",
                              "遥测 socket 清理失败。", "Telemetry socket cleanup failed.") from exc
        try:
            if self._channel_dir is not None:
                self._channel_dir.rmdir()
        except OSError as exc:
            raise RunnerError("TELEMETRY_CLEANUP_FAILED",
                              "遥测目录清理失败。", "Telemetry directory cleanup failed.") from exc
        return result
