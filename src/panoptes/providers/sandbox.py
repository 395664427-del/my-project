"""Controlled Python sidecar ABI with resource limits and fail-closed isolation.

This is a restricted *Python* transport, not a general command runner.  It never
accepts a shell command, inherits no host environment, starts a new process
group, and kills that whole group on timeout, cancellation, or revocation.
"""

from __future__ import annotations

import json
import math
import os
import resource
import signal
import stat
import subprocess
import sys
import threading
import time
import weakref
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .security import (
    ProviderReview,
    ProviderSecurityPolicy,
    SecurityError,
    build_provider_environment,
)


_DENIED_ARTIFACTS = {
    ".pickle",
    ".pkl",
    ".pickled",
    ".so",
    ".dylib",
    ".dll",
    ".pyd",
    ".bundle",
}
_NATIVE_MAGIC = (b"\x7fELF", b"\xfe\xed\xfa\xce", b"\xfe\xed\xfa\xcf", b"\xcf\xfa\xed\xfe", b"MZ")
_PICKLE_MAGIC = tuple(bytes((0x80, protocol)) for protocol in range(2, 6))


def ensure_non_root() -> None:
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        raise SecurityError("root_denied")


@dataclass(frozen=True)
class SandboxLimits:
    cpu_seconds: float = 5.0
    wall_seconds: float = 30.0
    memory_bytes: int = 128 * 1024 * 1024
    output_bytes: int = 1024 * 1024
    input_bytes: int = 1024 * 1024

    def __post_init__(self) -> None:
        for name in ("cpu_seconds", "wall_seconds"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
                raise ValueError(f"{name} must be a positive finite number")
        for name in ("memory_bytes", "output_bytes", "input_bytes"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise ValueError(f"{name} must be a positive integer")

    def capped(self, manifest: Mapping[str, Any]) -> "SandboxLimits":
        requested = manifest.get("resources", {})
        if requested is None:
            requested = {}
        if not isinstance(requested, Mapping):
            raise SecurityError("manifest_invalid")

        def cap(name: str, current: int | float) -> int | float:
            value = requested.get(name, current)
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
                raise SecurityError("manifest_invalid", details={"field": f"resources.{name}"})
            return min(current, value)

        return SandboxLimits(
            cpu_seconds=cap("cpu_seconds", self.cpu_seconds),
            wall_seconds=cap("wall_seconds", self.wall_seconds),
            memory_bytes=int(cap("memory_bytes", self.memory_bytes)),
            output_bytes=int(cap("output_bytes", self.output_bytes)),
            input_bytes=self.input_bytes,
        )


class SandboxExecutionError(RuntimeError):
    def __init__(self, error: Mapping[str, Any]) -> None:
        self.error = dict(error)
        self.code = str(self.error.get("code", "provider_failed"))
        super().__init__(self.code)

    def as_dict(self) -> dict[str, Any]:
        return dict(self.error)


@dataclass(frozen=True)
class SandboxResult:
    status: str
    stdout: str = ""
    stderr: str = ""
    returncode: int | None = None
    duration_s: float = 0.0
    error: dict[str, Any] | None = None

    @property
    def ok(self) -> bool:
        return self.status == "succeeded"

    def json(self) -> dict[str, Any]:
        if not self.ok:
            raise SandboxExecutionError(self.error or SecurityError("provider_failed").as_dict())
        try:
            value = json.loads(self.stdout)
        except (TypeError, ValueError) as exc:
            raise SandboxExecutionError(SecurityError("invalid_provider_response").as_dict()) from exc
        if not isinstance(value, dict):
            raise SandboxExecutionError(SecurityError("invalid_provider_response").as_dict())
        return value

    def as_dict(self) -> dict[str, Any]:
        """Diagnostic projection without raw provider output or request data."""

        return {
            "status": self.status,
            "returncode": self.returncode,
            "duration_s": self.duration_s,
            "stdout_bytes": len(self.stdout.encode("utf-8")),
            "stderr_bytes": len(self.stderr.encode("utf-8")),
            "error": dict(self.error) if self.error else None,
        }


class _OutputCollector:
    def __init__(self, limit: int) -> None:
        self.limit = limit
        self.lock = threading.Lock()
        self.total = 0
        self.exceeded = False
        self.stdout = bytearray()
        self.stderr = bytearray()
        self.threads: list[threading.Thread] = []

    def start(self, process: subprocess.Popen[bytes]) -> None:
        for stream, target in ((process.stdout, self.stdout), (process.stderr, self.stderr)):
            if stream is None:
                continue
            thread = threading.Thread(target=self._read, args=(stream, target), daemon=True)
            thread.start()
            self.threads.append(thread)

    def _read(self, stream, target: bytearray) -> None:
        try:
            while True:
                chunk = stream.read(8192)
                if not chunk:
                    break
                with self.lock:
                    remaining = self.limit - self.total
                    if remaining > 0:
                        kept = chunk[:remaining]
                        target.extend(kept)
                        self.total += len(kept)
                    if len(chunk) > max(remaining, 0):
                        self.exceeded = True
        except (OSError, ValueError):
            return
        finally:
            try:
                stream.close()
            except OSError:
                pass

    def join(self, timeout: float = 1.0) -> None:
        deadline = time.monotonic() + timeout
        for thread in self.threads:
            thread.join(max(0.0, deadline - time.monotonic()))

    def text(self, target: bytearray) -> str:
        return bytes(target).decode("utf-8", errors="replace")


def _kill_group(process: subprocess.Popen[bytes]) -> None:
    if process.poll() is not None:
        return
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        try:
            process.kill()
        except ProcessLookupError:
            pass


def _cancelled(token: Any) -> bool:
    if token is None:
        return False
    try:
        is_set = getattr(token, "is_set", None)
        if callable(is_set):
            return bool(is_set())
        cancelled = getattr(token, "cancelled", False)
        return bool(cancelled() if callable(cancelled) else cancelled)
    except Exception:
        # A broken cancellation token cannot be used to bypass cancellation.
        return True


def _within(path: str, root: str) -> bool:
    try:
        return os.path.commonpath((path, root)) == root
    except ValueError:
        return False


# Installed before provider code.  Audit failures carry no user arguments.
_BOOTSTRAP = r"""
import json
import os
import runpy
import sys

SCRIPT = os.path.realpath(sys.argv[1])
ROOT = os.path.realpath(sys.argv[2])
WORK = os.path.realpath(sys.argv[3])
NATIVE = (".so", ".dylib", ".dll", ".pyd", ".bundle")
BLOCKED_IMPORTS = {"pickle", "_pickle", "ctypes", "_ctypes", "cffi"}
READ_ROOTS = tuple(
    os.path.realpath(path)
    for path in {
        ROOT,
        WORK,
        sys.base_prefix,
        sys.base_exec_prefix,
        "/usr/lib",
        "/usr/local/lib",
        "/System/Library",
        "/Library/Developer",
    }
    if path
)


def within(path, root):
    try:
        return os.path.commonpath((path, root)) == root
    except ValueError:
        return False


def absolute(path):
    if isinstance(path, bytes):
        path = os.fsdecode(path)
    if not isinstance(path, str):
        return None
    return os.path.realpath(os.path.join(WORK, path))


def allowed_read(path):
    return path in {"/dev/null", "/dev/urandom"} or any(within(path, root) for root in READ_ROOTS)


def hook(event, args):
    if event.startswith("socket."):
        raise PermissionError("sandbox_escape:network")
    if event == "import":
        module = args[0] or ""
        filename = os.path.realpath(args[1]) if args[1] else ""
        if module.split(".")[0] in BLOCKED_IMPORTS:
            raise PermissionError("sandbox_escape:import")
        if str(filename).endswith(NATIVE) and not any(
            within(filename, os.path.realpath(root))
            for root in {sys.base_prefix, sys.base_exec_prefix, "/usr/lib", "/usr/local/lib", "/System/Library"}
            if root
        ):
            raise PermissionError("sandbox_escape:native_or_pickle")
        return
    if event in {"pickle.find_class", "ctypes.dlopen", "ctypes.dlsym"}:
        raise PermissionError("sandbox_escape:native_or_pickle")
    if event in {"subprocess.Popen", "os.system", "os.fork", "os.forkpty", "os.posix_spawn", "os.setsid"}:
        raise PermissionError("sandbox_escape:process")
    if event.startswith(("os.exec", "os.spawn", "os.setuid", "os.setgid")):
        raise PermissionError("sandbox_escape:process")
    if event in {"os.chdir", "os.chroot", "os.kill", "os.killpg"}:
        raise PermissionError("sandbox_escape:process")
    if event in {
        "os.remove", "os.rmdir", "os.mkdir", "os.chmod", "os.chown",
        "os.truncate", "os.setxattr", "os.removexattr",
    } and args:
        path = absolute(args[0])
        if path is None or not within(path, WORK):
            raise PermissionError("sandbox_escape:write")
        return
    if event in {"os.rename", "os.link", "os.symlink"} and len(args) >= 2:
        source = absolute(args[0])
        destination = absolute(args[1])
        if (
            source is None or destination is None
            or not within(source, WORK) or not within(destination, WORK)
        ):
            raise PermissionError("sandbox_escape:write")
        return
    if event == "open":
        path = absolute(args[0])
        if path is None:
            return
        mode = args[1] or ""
        flags = args[2] if len(args) > 2 and isinstance(args[2], int) else 0
        write_flags = os.O_WRONLY | os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_TRUNC
        writing = any(char in mode for char in "wax+") or bool(flags & write_flags)
        if writing:
            if not within(path, WORK):
                raise PermissionError("sandbox_escape:write")
        elif not allowed_read(path):
            raise PermissionError("sandbox_escape:read")
        return
    if event in {"os.listdir", "os.scandir", "os.stat"} and args:
        path = absolute(args[0])
        if path is not None and not allowed_read(path):
            raise PermissionError("sandbox_escape:metadata")


def finish(code, reason):
    sys.stderr.write("PANOPTES_SANDBOX_ERROR " + json.dumps({"code": code, "reason": reason}) + "\n")
    sys.stderr.flush()
    raise SystemExit(code)


sys.addaudithook(hook)
sys.path.insert(0, ROOT)
try:
    runpy.run_path(SCRIPT, run_name="__main__")
except MemoryError:
    finish(86, "memory")
except PermissionError as exc:
    if str(exc).startswith("sandbox_escape"):
        reason = str(exc).split(":", 1)[1]
        if reason in {"network", "import", "native_or_pickle", "process", "write", "read", "metadata"}:
            finish(78, reason)
        finish(78, "boundary")
    sys.stderr.write("provider PermissionError\n")
    raise SystemExit(70)
except SystemExit:
    raise
except BaseException as exc:
    # Exception messages may contain request data or credentials; emit only type.
    sys.stderr.write("provider exception: " + type(exc).__name__ + "\n")
    raise SystemExit(70)
"""


def _validate_python_artifact(script: Path, root: Path) -> tuple[Path, Path]:
    ensure_non_root()
    try:
        resolved_root = root.resolve(strict=True)
        resolved_script = script.resolve(strict=True)
        resolved_script.relative_to(resolved_root)
    except (OSError, ValueError) as exc:
        raise SecurityError("artifact_denied") from exc
    if resolved_script.suffix.lower() != ".py" or resolved_script.suffix.lower() in _DENIED_ARTIFACTS:
        raise SecurityError("artifact_denied")
    try:
        mode = resolved_script.stat().st_mode
        if not stat.S_ISREG(mode) or mode & (stat.S_ISUID | stat.S_ISGID):
            raise SecurityError("artifact_denied")
        with resolved_script.open("rb") as handle:
            header = handle.read(16)
    except OSError as exc:
        raise SecurityError("artifact_denied") from exc
    if header.startswith(_NATIVE_MAGIC) or header.startswith(_PICKLE_MAGIC):
        raise SecurityError("artifact_denied")
    return resolved_script, resolved_root


def _apply_resource_limits(limits: SandboxLimits) -> None:
    ensure_non_root()
    cpu = max(1, math.ceil(limits.cpu_seconds))
    resource.setrlimit(resource.RLIMIT_CPU, (cpu, cpu + 1))
    if sys.platform != "darwin":
        # Darwin returns EINVAL for RLIMIT_AS; the parent-side RSS guard below
        # is the mandatory fallback there.  Linux gets both enforcement paths.
        resource.setrlimit(resource.RLIMIT_AS, (limits.memory_bytes, limits.memory_bytes))
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    resource.setrlimit(resource.RLIMIT_FSIZE, (max(limits.output_bytes, 1024 * 1024),) * 2)
    resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))


def _memory_exceeded(pid: int, limit: int) -> bool:
    """Read only the controlled child's RSS; never inspect other host processes."""

    if sys.platform.startswith("linux"):
        try:
            fields = Path(f"/proc/{pid}/statm").read_text(encoding="ascii").split()
            return int(fields[1]) * os.sysconf("SC_PAGE_SIZE") > limit
        except (OSError, ValueError, IndexError):
            return False
    if sys.platform == "darwin":
        try:
            completed = subprocess.run(
                ["/bin/ps", "-o", "rss=", "-p", str(pid)],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=0.25,
                check=False,
                env={"PATH": "/usr/bin:/bin"},
            )
            return int(completed.stdout.strip() or "0") * 1024 > limit
        except (OSError, ValueError, subprocess.SubprocessError):
            return False
    return False


class ProviderHandle:
    """A reusable provider definition; each invocation is a fresh process."""

    def __init__(
        self,
        sandbox: PythonProviderSandbox,
        manifest: Mapping[str, Any],
        script: Path,
        root: Path,
        review: ProviderReview,
        tenant_id: str,
        user_id: str,
    ) -> None:
        self._sandbox = sandbox
        self._manifest = dict(manifest)
        self._script = script
        self._root = root
        self._review = review
        self._tenant_id = tenant_id
        self._user_id = user_id
        self._cancel_event = threading.Event()
        self._wake_event = threading.Event()
        self._closed = False
        self._lock = threading.Lock()
        self._active: set[subprocess.Popen[bytes]] = set()
        self._unsubscribe = sandbox.policy.revocations.subscribe(review.provider_id, self._wake_event.set)

    def run(self, request: Mapping[str, Any], *, cancellation: Any = None) -> SandboxResult:
        started = time.monotonic()
        if self._closed or _cancelled(self._cancel_event) or _cancelled(cancellation):
            return SandboxResult(
                status="cancelled",
                duration_s=time.monotonic() - started,
                error=SecurityError("cancelled").as_dict(),
            )
        try:
            review = self._sandbox.policy.review(
                self._manifest,
                capability_id=self._review.capability_id,
                tenant_id=self._tenant_id,
                user_id=self._user_id,
                request=request,
            )
            limits = self._sandbox.limits.capped(self._manifest)
            environment = self._sandbox._environment(
                self._manifest,
                provider_id=review.provider_id,
                tenant_id=self._tenant_id,
                user_id=self._user_id,
            )
            payload = json.dumps(
                dict(request),
                ensure_ascii=False,
                allow_nan=False,
                sort_keys=True,
                separators=(",", ":"),
            ).encode("utf-8")
            if len(payload) > limits.input_bytes:
                raise SecurityError("request_invalid")
        except SecurityError as exc:
            return SandboxResult(
                status="security_error",
                duration_s=time.monotonic() - started,
                error=exc.as_dict(),
            )
        except (TypeError, ValueError):
            return SandboxResult(
                status="security_error",
                duration_s=time.monotonic() - started,
                error=SecurityError("request_invalid").as_dict(),
            )
        return self._execute(
            review,
            payload,
            limits,
            environment,
            cancellation=cancellation,
            started=started,
        )

    def invoke(self, request: Mapping[str, Any], *, cancellation: Any = None) -> dict[str, Any]:
        return self.run(request, cancellation=cancellation).json()

    def _execute(
        self,
        review: ProviderReview,
        payload: bytes,
        limits: SandboxLimits,
        environment: dict[str, str],
        *,
        cancellation: Any,
        started: float,
    ) -> SandboxResult:
        work = self._root
        environment["HOME"] = str(work)
        environment["TMPDIR"] = str(work)
        command = [
            sys.executable,
            "-I",
            "-S",
            "-c",
            _BOOTSTRAP,
            str(self._script),
            str(self._root),
            str(work),
        ]
        try:
            process = subprocess.Popen(
                command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=work,
                env=environment,
                shell=False,
                start_new_session=True,
                preexec_fn=lambda: _apply_resource_limits(limits),
            )
        except (OSError, ValueError, subprocess.SubprocessError):
            return SandboxResult(
                status="security_error",
                duration_s=time.monotonic() - started,
                error=SecurityError("sandbox_unavailable").as_dict(),
            )
        with self._lock:
            if self._closed:
                _kill_group(process)
            else:
                self._active.add(process)
        collector = _OutputCollector(limits.output_bytes)
        collector.start(process)

        def write_request() -> None:
            try:
                if process.stdin is not None:
                    process.stdin.write(payload)
                    process.stdin.close()
            except (BrokenPipeError, OSError, ValueError):
                return

        writer = threading.Thread(target=write_request, daemon=True)
        writer.start()
        failure: SecurityError | None = None
        try:
            while True:
                if self._closed or _cancelled(self._cancel_event) or _cancelled(cancellation):
                    failure = SecurityError("cancelled")
                elif self._sandbox.policy.revocations.is_revoked(
                    review.provider_id,
                    version=review.version,
                    digest=review.digest,
                ):
                    failure = SecurityError("provider_revoked")
                elif collector.exceeded:
                    failure = SecurityError("output_limit")
                elif _memory_exceeded(process.pid, limits.memory_bytes):
                    failure = SecurityError("memory_limit")
                elif time.monotonic() - started >= limits.wall_seconds:
                    failure = SecurityError("wall_timeout")
                if failure is not None:
                    _kill_group(process)
                    break
                if process.poll() is not None:
                    break
                self._wake_event.wait(0.02)
                self._wake_event.clear()
            if process.poll() is None:
                _kill_group(process)
            process.wait(timeout=2)
        finally:
            if process.stdin is not None:
                try:
                    process.stdin.close()
                except OSError:
                    pass
            collector.join()
            writer.join(timeout=0.2)
            with self._lock:
                self._active.discard(process)

        stdout = collector.text(collector.stdout)
        stderr = collector.text(collector.stderr)
        returncode = process.returncode
        duration = time.monotonic() - started
        if failure is None and collector.exceeded:
            failure = SecurityError("output_limit")
        if failure is None and returncode not in (0, None):
            if returncode == 86 or "PANOPTES_SANDBOX_ERROR" in stderr and '"reason": "memory"' in stderr:
                failure = SecurityError("memory_limit")
            elif returncode == 78 or "PANOPTES_SANDBOX_ERROR" in stderr and '"reason": "boundary"' in stderr:
                failure = SecurityError("sandbox_escape")
            elif returncode == -getattr(signal, "SIGXCPU", signal.SIGKILL):
                failure = SecurityError("cpu_limit")
            elif "MemoryError" in stderr or "can't allocate memory" in stderr or "cannot allocate memory" in stderr:
                failure = SecurityError("memory_limit")
            else:
                failure = SecurityError("provider_failed")
        if failure is not None:
            status = {
                "wall_timeout": "timeout",
                "provider_revoked": "revoked",
            }.get(failure.code, failure.code)
            if failure.code in {"sandbox_escape", "root_denied", "artifact_denied"}:
                status = "security_error"
            return SandboxResult(
                status=status,
                stdout=stdout,
                stderr=stderr,
                returncode=returncode,
                duration_s=duration,
                error=failure.as_dict(),
            )
        if returncode != 0:
            failure = SecurityError("provider_failed")
            return SandboxResult(
                status="failed",
                stdout=stdout,
                stderr=stderr,
                returncode=returncode,
                duration_s=duration,
                error=failure.as_dict(),
            )
        return SandboxResult(
            status="succeeded",
            stdout=stdout,
            stderr=stderr,
            returncode=returncode,
            duration_s=duration,
        )

    def cancel(self) -> None:
        self._cancel_event.set()
        with self._lock:
            active = tuple(self._active)
        for process in active:
            _kill_group(process)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self.cancel()
        self._unsubscribe()
        self._sandbox._handles.discard(self)


class PythonProviderSandbox:
    def __init__(
        self,
        policy: ProviderSecurityPolicy,
        *,
        limits: SandboxLimits | None = None,
        allowed_env: frozenset[str] | set[str] | tuple[str, ...] = (),
    ) -> None:
        self.policy = policy
        self.limits = limits or SandboxLimits()
        self.allowed_env = frozenset(allowed_env)
        self._handles: weakref.WeakSet[ProviderHandle] = weakref.WeakSet()

    def _environment(
        self,
        manifest: Mapping[str, Any],
        *,
        provider_id: str,
        tenant_id: str,
        user_id: str,
    ) -> dict[str, str]:
        requested = manifest.get("env", manifest.get("environment", {}))
        if requested is None:
            requested = {}
        return build_provider_environment(
            requested,
            allowed_vars=self.allowed_env,
            provider_id=provider_id,
            tenant_id=tenant_id,
            user_id=user_id,
        )

    def load(
        self,
        manifest: Mapping[str, Any],
        script: str | Path,
        *,
        tenant_id: str,
        user_id: str,
        root: str | Path | None = None,
        capability_id: str | None = None,
    ) -> ProviderHandle:
        ensure_non_root()
        review = self.policy.review(
            manifest,
            capability_id=capability_id,
            tenant_id=tenant_id,
            user_id=user_id,
        )
        script_path = Path(script)
        root_path = Path(root) if root is not None else script_path.parent
        resolved_script, resolved_root = _validate_python_artifact(script_path, root_path)
        handle = ProviderHandle(
            self,
            manifest,
            resolved_script,
            resolved_root,
            review,
            tenant_id,
            user_id,
        )
        self._handles.add(handle)
        return handle

    def run(
        self,
        manifest: Mapping[str, Any],
        script: str | Path,
        request: Mapping[str, Any],
        *,
        tenant_id: str,
        user_id: str,
        root: str | Path | None = None,
        cancel_event: Any = None,
        capability_id: str | None = None,
    ) -> SandboxResult:
        started = time.monotonic()
        try:
            handle = self.load(
                manifest,
                script,
                tenant_id=tenant_id,
                user_id=user_id,
                root=root,
                capability_id=capability_id,
            )
        except SecurityError as exc:
            return SandboxResult(
                status="security_error",
                duration_s=time.monotonic() - started,
                error=exc.as_dict(),
            )
        try:
            return handle.run(request, cancellation=cancel_event)
        finally:
            handle.close()

    def cancel(self) -> None:
        for handle in tuple(self._handles):
            handle.cancel()


def load_provider(
    manifest: Mapping[str, Any],
    *,
    policy: ProviderSecurityPolicy,
    script: str | Path,
    tenant_id: str,
    user_id: str,
    root: str | Path | None = None,
    limits: SandboxLimits | None = None,
    capability_id: str | None = None,
) -> ProviderHandle:
    return PythonProviderSandbox(policy, limits=limits).load(
        manifest,
        script,
        tenant_id=tenant_id,
        user_id=user_id,
        root=root,
        capability_id=capability_id,
    )
