"""Parent-authoritative, append-only HTTP authorization over a Unix socket.

The child can submit only run_id/nonce/seq_hint/source. Parent memory is the sole
ledger; no child-readable or child-writable JSON is authoritative.
"""
from __future__ import annotations

import hmac
import json
import os
import re
import secrets
import socket
import tempfile
import threading
from pathlib import Path
from typing import Any

from .acceptance import normalize_usage
from .common import RunnerError, canonical_json_bytes, require, valid_id

NETWORK_SOCKET_ENV = "PANOPTES_PARITY_NETWORK_SOCKET"
NETWORK_RUN_ID_ENV = "PANOPTES_PARITY_RUN_ID"
NETWORK_NONCE_ENV = "PANOPTES_PARITY_NONCE"
NETWORK_STATE_SCHEMA = "043-parity-network-authorizer@2"
CHILD_DIR = Path(__file__).resolve().parent / "_child"
_SOURCE = re.compile(r"^[A-Za-z0-9_.:-]{1,96}$")
_REQUEST_KEYS = frozenset({"run_id", "nonce", "seq_hint", "source"})

__all__ = [
    "NETWORK_NONCE_ENV",
    "NETWORK_RUN_ID_ENV",
    "NETWORK_SOCKET_ENV",
    "NETWORK_STATE_SCHEMA",
    "NetworkAuthorizer",
    "counter_environment",
    "normalize_usage",
]


def counter_environment(authorizer: "NetworkAuthorizer") -> dict[str, str]:
    """Expose only channel registration material; cap and ledger stay in parent memory."""
    return {
        NETWORK_SOCKET_ENV: os.fspath(authorizer.socket_path),
        NETWORK_RUN_ID_ENV: authorizer.run_id,
        NETWORK_NONCE_ENV: authorizer.master_nonce,
    }


class NetworkAuthorizer:
    """Single-parent-thread ledger with per-writer nonce rotation and sequence chains."""

    def __init__(self, attempt_dir: Path, cap: int, run_id: str) -> None:
        require(isinstance(cap, int) and not isinstance(cap, bool) and cap >= 0,
                "HTTP_CAP_INVALID", "HTTP cap 必须是非负整数。",
                "The HTTP cap must be a non-negative integer.")
        require(valid_id(run_id), "RUN_ID_INVALID", "网络授权 run_id 无效。",
                "The network-authorization run_id is invalid.")
        self.attempt_dir = attempt_dir
        self.cap = cap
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
        self._events: list[dict[str, Any]] = []
        self._used = 0
        self._denied = 0
        self._protocol_denied = 0
        self._by_source: dict[str, int] = {}
        self._denied_by_source: dict[str, int] = {}
        self._channel_intact = True
        self._socket_identity: tuple[int, int] | None = None

    def start(self) -> None:
        # macOS limits AF_UNIX paths to about 104 bytes; attempt paths can be longer.
        # The short parent-owned channel directory is outside attempt output storage.
        self._channel_dir = Path(tempfile.mkdtemp(prefix="p043-", dir="/tmp"))
        self.socket_path = self._channel_dir / "s.sock"
        require(not os.path.lexists(self.socket_path), "NETWORK_SOCKET_ALREADY_EXISTS",
                "授权 socket 不得复用。", "The authorization socket cannot be reused.")
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            sock.bind(os.fspath(self.socket_path))
            os.chmod(self.socket_path, 0o600)
            sock.listen(128)
            sock.settimeout(0.05)
        except Exception:
            sock.close()
            if self._channel_dir is not None:
                try:
                    self._channel_dir.rmdir()
                except OSError:
                    pass
            raise
        self._sock = sock
        stat = self.socket_path.stat()
        self._socket_identity = (stat.st_dev, stat.st_ino)
        self._thread = threading.Thread(
            target=self._serve,
            name=f"parity-network-authorizer-{self.run_id}",
            daemon=True,
        )
        self._thread.start()

    def _protocol_response(self, connection: socket.socket, error: str) -> None:
        with self._lock:
            self._protocol_denied += 1
        self._send(connection, {"allow": False, "error": error})

    @staticmethod
    def _send(connection: socket.socket, payload: dict[str, Any]) -> None:
        try:
            connection.sendall(canonical_json_bytes(payload))
        except OSError:
            # A disconnected writer cannot perform the guarded transport call.
            pass

    @staticmethod
    def _new_nonce() -> str:
        return secrets.token_urlsafe(32)

    def _register(self, connection: socket.socket, source: str) -> None:
        with self._lock:
            writer_id = f"w{len(self._writers) + 1}"
            nonce = self._new_nonce()
            self._writers[writer_id] = {
                "run_id": self.run_id,
                "writer_seq": 0,
                "current_nonce": nonce,
            }
            self._nonces[nonce] = writer_id
        self._send(connection, {
            "allow": True,
            "writer": writer_id,
            "writer_seq": 0,
            "nonce": nonce,
        })

    def _authorize(self, connection: socket.socket, writer: dict[str, Any], writer_id: str,
                   nonce: str, seq_hint: int, source: str) -> None:
        with self._lock:
            expected = int(writer["writer_seq"]) + 1
            if (self._nonces.get(nonce) != writer_id
                    or writer.get("current_nonce") != nonce
                    or seq_hint != expected):
                # Do not rotate nonce or append an event for an invalid chain.
                invalid = True
            else:
                invalid = False
            if invalid:
                response: dict[str, Any] = {"allow": False, "error": "WRITER_SEQUENCE_DENIED"}
                self._protocol_denied += 1
            else:
                writer["writer_seq"] = expected
                allow = self._used + 1 <= self.cap
                seq = len(self._events) + 1
                if allow:
                    self._used += 1
                    self._by_source[source] = self._by_source.get(source, 0) + 1
                    decision = "allow"
                else:
                    self._denied += 1
                    self._denied_by_source[source] = self._denied_by_source.get(source, 0) + 1
                    decision = "deny_cap"
                self._events.append({
                    "seq": seq,
                    "run_id": self.run_id,
                    "writer": writer_id,
                    "writer_seq": expected,
                    "source": source,
                    "decision": decision,
                    "nonce_verified": True,
                })
                next_nonce = self._new_nonce()
                self._nonces.pop(nonce, None)
                self._nonces[next_nonce] = writer_id
                writer["current_nonce"] = next_nonce
                response = {
                    "allow": allow,
                    "writer": writer_id,
                    "writer_seq": expected,
                    "seq": seq,
                    "nonce": next_nonce,
                }
                if not allow:
                    response["error"] = "CAP_RESERVATION_DENIED"
        self._send(connection, response)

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
                    self._protocol_response(connection, "REQUEST_TOO_LARGE")
                    return
            request = json.loads(bytes(data).decode("utf-8"))
            if not isinstance(request, dict) or set(request) != _REQUEST_KEYS:
                self._protocol_response(connection, "REQUEST_SHAPE_DENIED")
                return
            run_id = request["run_id"]
            nonce = request["nonce"]
            seq_hint = request["seq_hint"]
            source = request["source"]
            if (run_id != self.run_id or not isinstance(nonce, str)
                    or not isinstance(seq_hint, int) or isinstance(seq_hint, bool)
                    or not isinstance(source, str) or not _SOURCE.fullmatch(source)):
                self._protocol_response(connection, "REQUEST_IDENTITY_DENIED")
                return
            if seq_hint == 0:
                if not hmac.compare_digest(nonce, self.master_nonce):
                    self._protocol_response(connection, "REGISTRATION_NONCE_DENIED")
                    return
                self._register(connection, source)
                return
            with self._lock:
                writer_id = self._nonces.get(nonce)
                writer = self._writers.get(writer_id or "")
            if writer is None or writer.get("run_id") != self.run_id or seq_hint < 1:
                self._protocol_response(connection, "WRITER_NONCE_DENIED")
                return
            self._authorize(connection, writer, writer_id, nonce, seq_hint, source)
        except (OSError, UnicodeError, json.JSONDecodeError, ValueError, TypeError):
            self._protocol_response(connection, "REQUEST_PARSE_DENIED")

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

    def _check_channel(self) -> None:
        try:
            stat = self.socket_path.stat()
            identity = (stat.st_dev, stat.st_ino)
        except OSError:
            self._channel_intact = False
            return
        if identity != self._socket_identity:
            self._channel_intact = False

    def validate_invariants(self) -> None:
        """Validate writer/run_id/nonce attestations and all aggregate arithmetic."""
        with self._lock:
            require(self._used <= self.cap, "NETWORK_COUNTER_INVARIANT",
                    "授权 used 超过 cap。", "Authorized used exceeds cap.")
            require(self._used == sum(self._by_source.values())
                    and self._denied == sum(self._denied_by_source.values())
                    and len(self._events) == self._used + self._denied,
                    "NETWORK_COUNTER_INVARIANT",
                    "by_source/denied_by_source 与 used/denied/seq 不守恒。",
                    "Source aggregates do not conserve used/denied/seq.")
            expected_global = 0
            per_writer: dict[str, int] = {}
            for event in self._events:
                expected_global += 1
                writer_id = event["writer"]
                per_writer[writer_id] = per_writer.get(writer_id, 0) + 1
                require(event["seq"] == expected_global
                        and event["run_id"] == self.run_id
                        and event["writer_seq"] == per_writer[writer_id]
                        and event["nonce_verified"] is True
                        and writer_id in self._writers
                        and self._writers[writer_id]["run_id"] == self.run_id,
                        "NETWORK_EVENT_CHAIN_INVALID",
                        "writer/run_id/nonce/事件序号链无效。",
                        "The writer/run_id/nonce/event-sequence chain is invalid.")
            for writer_id, writer in self._writers.items():
                require(writer["writer_seq"] == per_writer.get(writer_id, 0),
                        "NETWORK_WRITER_SEQUENCE_INVALID",
                        "writer 序号与 append-only 事件不一致。",
                        "A writer sequence differs from the append-only events.")

    def snapshot(self) -> dict[str, Any]:
        self._check_channel()
        self.validate_invariants()
        with self._lock:
            return {
                "schema_version": NETWORK_STATE_SCHEMA,
                "authority": "parent_memory_append_only_unix_socket",
                "run_id": self.run_id,
                "cap": self.cap,
                "used": self._used,
                "denied": self._denied,
                "seq": len(self._events),
                "by_source": dict(self._by_source),
                "denied_by_source": dict(self._denied_by_source),
                "writer_count": len(self._writers),
                "protocol_denied": self._protocol_denied,
                "channel_intact": self._channel_intact,
                "invariants_valid": True,
                "events": [dict(event) for event in self._events],
            }

    def close(self) -> dict[str, Any]:
        self._check_channel()
        if self._thread is not None and not self._thread.is_alive():
            self._channel_intact = False
        self._stop.set()
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
        if self._thread is not None:
            self._thread.join(timeout=1.0)
        result = self.snapshot()
        try:
            self.socket_path.unlink()
        except FileNotFoundError:
            pass
        except OSError as exc:
            raise RunnerError("NETWORK_SOCKET_CLEANUP_FAILED",
                              "授权 socket 无法安全清理。",
                              "The authorization socket cannot be cleaned up safely.") from exc
        if self._channel_dir is not None:
            try:
                self._channel_dir.rmdir()
            except OSError as exc:
                raise RunnerError("NETWORK_CHANNEL_CLEANUP_FAILED",
                                  "授权目录含未预期对象或无法清理。",
                                  "The authorization directory is non-empty or cannot be cleaned up.") from exc
        return result
