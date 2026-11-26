"""sitecustomize injected only into controlled children.

Every guarded send first obtains authorization from the parent over a Unix socket.
Requests contain only {run_id,nonce,seq_hint,source}. No URL, header, Authorization,
request body, prompt or response body is inspected, printed or persisted.
"""
from __future__ import annotations

import json
import os
import socket
import threading
from typing import Any

_SOCKET_ENV = "PANOPTES_PARITY_NETWORK_SOCKET"
_RUN_ID_ENV = "PANOPTES_PARITY_RUN_ID"
_NONCE_ENV = "PANOPTES_PARITY_NONCE"
_MARKER = "__panoptes_parity_network_guard__"
_requests_local = threading.local()
_writer_lock = threading.Lock()
_writer: dict[str, Any] | None = None


class ParityNetworkCapExceeded(RuntimeError):
    """The parent denied authorization or the channel failed; no transport call occurs."""


def _request(payload: dict[str, Any]) -> dict[str, Any]:
    """One request/response per connection; payload keys are exactly the public four."""
    if set(payload) != {"run_id", "nonce", "seq_hint", "source"}:
        raise ParityNetworkCapExceeded("invalid controlled authorization request")
    socket_path = os.environ.get(_SOCKET_ENV)
    run_id = os.environ.get(_RUN_ID_ENV)
    if not socket_path or not run_id or payload.get("run_id") != run_id:
        raise ParityNetworkCapExceeded("controlled authorization is not configured")
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
            connection.settimeout(2.0)
            connection.connect(socket_path)
            connection.sendall((json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8"))
            data = bytearray()
            while not data.endswith(b"\n"):
                chunk = connection.recv(1024)
                if not chunk:
                    break
                data.extend(chunk)
                if len(data) > 4096:
                    raise ParityNetworkCapExceeded("controlled authorization response is too large")
        response = json.loads(bytes(data).decode("utf-8"))
    except ParityNetworkCapExceeded:
        raise
    except Exception as exc:
        raise ParityNetworkCapExceeded("controlled authorization channel failed closed") from exc
    if not isinstance(response, dict) or not isinstance(response.get("allow"), bool):
        raise ParityNetworkCapExceeded("controlled authorization response is invalid")
    return response


def _valid_counter(value: Any, minimum: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= minimum


def _register_locked(source: str) -> None:
    global _writer
    master = os.environ.get(_NONCE_ENV)
    if not master:
        raise ParityNetworkCapExceeded("controlled writer registration is not configured")
    response = _request({
        "run_id": os.environ.get(_RUN_ID_ENV),
        "nonce": master,
        "seq_hint": 0,
        "source": source,
    })
    if (response.get("allow") is not True
            or not isinstance(response.get("writer"), str)
            or not _valid_counter(response.get("writer_seq"), 0)
            or response["writer_seq"] != 0
            or not isinstance(response.get("nonce"), str) or not response["nonce"]):
        raise ParityNetworkCapExceeded("controlled writer registration was denied")
    _writer = {
        "writer": response["writer"],
        "writer_seq": 0,
        "nonce": response["nonce"],
    }


def _charge(source: str) -> None:
    """Register a writer, then rotate nonce for each parent-authorized event."""
    global _writer
    with _writer_lock:
        try:
            if _writer is None:
                _register_locked(source)
            assert _writer is not None
            expected = int(_writer["writer_seq"]) + 1
            response = _request({
                "run_id": os.environ.get(_RUN_ID_ENV),
                "nonce": _writer["nonce"],
                "seq_hint": expected,
                "source": source,
            })
            if (response.get("writer") != _writer["writer"]
                    or response.get("writer_seq") != expected
                    or not _valid_counter(response.get("writer_seq"), 1)
                    or not _valid_counter(response.get("seq"), 1)
                    or not isinstance(response.get("nonce"), str) or not response["nonce"]):
                _writer = None
                raise ParityNetworkCapExceeded("controlled writer sequence was denied")
            _writer["writer_seq"] = expected
            _writer["nonce"] = response["nonce"]
            if response["allow"] is not True:
                raise ParityNetworkCapExceeded("proposed HTTP send would make used>cap")
        except ParityNetworkCapExceeded:
            # A broken chain cannot be reused. Re-registration never resets parent used.
            if _writer is not None and _writer.get("writer_seq", 0) == 0:
                _writer = None
            raise
        except Exception as exc:
            _writer = None
            raise ParityNetworkCapExceeded("controlled authorization failed closed") from exc


def _wrap(module: Any, owner: Any, name: str, source: str, *, async_send: bool = False) -> None:
    original = getattr(owner, name, None)
    if original is None or getattr(original, _MARKER, False):
        return
    if async_send:
        async def guarded(self, *args, **kwargs):
            _charge(source)
            return await original(self, *args, **kwargs)
    else:
        def guarded(self, *args, **kwargs):
            _charge(source)
            return original(self, *args, **kwargs)
    setattr(guarded, _MARKER, True)
    setattr(owner, name, guarded)


def _patch_httpx_family(module_name: str) -> None:
    try:
        module = __import__(module_name)
    except ImportError:
        return
    _wrap(module, getattr(module, "Client", object), "send", f"{module_name}.Client.send")
    _wrap(module, getattr(module, "AsyncClient", object), "send",
          f"{module_name}.AsyncClient.send", async_send=True)


def _patch_requests() -> None:
    try:
        import requests
        import urllib3.connectionpool as connectionpool
    except ImportError:
        return
    session = requests.Session
    original_post = getattr(session, "post", None)
    original_send = getattr(session, "send", None)
    if original_post is not None and not getattr(original_post, _MARKER, False):
        def post(self, *args, **kwargs):
            _charge("requests.Session.post")
            _requests_local.post_pending = True
            try:
                return original_post(self, *args, **kwargs)
            finally:
                _requests_local.post_pending = False
        setattr(post, _MARKER, True)
        session.post = post
    if original_send is not None and not getattr(original_send, _MARKER, False):
        def send(self, *args, **kwargs):
            already_counted = bool(getattr(_requests_local, "post_pending", False))
            if already_counted:
                _requests_local.post_pending = False
            else:
                _charge("requests.Session.send")
            _requests_local.send_counted = True
            try:
                return original_send(self, *args, **kwargs)
            finally:
                _requests_local.send_counted = False
                _requests_local.post_pending = False
        setattr(send, _MARKER, True)
        session.send = send
    original_urlopen = getattr(connectionpool.HTTPConnectionPool, "urlopen", None)
    if original_urlopen is not None and not getattr(original_urlopen, _MARKER, False):
        def urlopen(self, *args, **kwargs):
            if getattr(_requests_local, "send_counted", False):
                _requests_local.send_counted = False
            else:
                _charge("requests.urllib3.urlopen.retry")
            return original_urlopen(self, *args, **kwargs)
        setattr(urlopen, _MARKER, True)
        connectionpool.HTTPConnectionPool.urlopen = urlopen


def _patch_cv2_module(cv2: Any) -> None:
    if getattr(cv2, "__panoptes_parity_decode__", False):
        return
    import parity_telemetry

    def _pts(capture: Any) -> list[float]:
        return [float(capture.get(cv2.CAP_PROP_POS_MSEC)) / 1000.0]

    original_read = cv2.VideoCapture.read
    original_grab = cv2.VideoCapture.grab
    original_retrieve = cv2.VideoCapture.retrieve

    def read(self, *args, **kwargs):
        with parity_telemetry.decode_call("opencv", "cv2.VideoCapture.read") as call:
            ok, frame = original_read(self, *args, **kwargs)
            call.frames = 1 if ok else 0
            call.pts = _pts(self) if ok else []
            call.success = bool(ok)
            return ok, frame

    def grab(self, *args, **kwargs):
        with parity_telemetry.decode_call("opencv", "cv2.VideoCapture.grab") as call:
            ok = original_grab(self, *args, **kwargs)
            call.frames = 1 if ok else 0
            call.pts = _pts(self) if ok else []
            call.success = bool(ok)
            return ok

    def retrieve(self, *args, **kwargs):
        with parity_telemetry.decode_call("opencv", "cv2.VideoCapture.retrieve") as call:
            ok, frame = original_retrieve(self, *args, **kwargs)
            call.frames = 1 if ok else 0
            call.pts = _pts(self) if ok else []
            call.success = bool(ok)
            return ok, frame

    cv2.VideoCapture.read = read
    cv2.VideoCapture.grab = grab
    cv2.VideoCapture.retrieve = retrieve
    cv2.__panoptes_parity_decode__ = True


def _install_cv2_hook() -> None:
    import importlib.abc
    import importlib.machinery
    import sys

    if "cv2" in sys.modules:
        _patch_cv2_module(sys.modules["cv2"])
        return

    class Cv2Finder(importlib.abc.MetaPathFinder):
        def find_spec(self, fullname, path=None, target=None):
            if fullname != "cv2":
                return None
            sys.meta_path.remove(self)
            try:
                spec = importlib.machinery.PathFinder.find_spec(fullname, path, target)
            finally:
                sys.meta_path.insert(0, self)
            if spec is None or spec.loader is None:
                return spec
            original = spec.loader

            class Loader:
                def __getattr__(self, name):
                    return getattr(original, name)

                def create_module(self, spec):
                    if hasattr(original, "create_module"):
                        return original.create_module(spec)
                    return None

                def exec_module(self, module):
                    original.exec_module(module)
                    _patch_cv2_module(module)

            spec.loader = Loader()
            return spec

    sys.meta_path.insert(0, Cv2Finder())


def _install_subprocess_decode() -> None:
    import subprocess
    import parity_telemetry

    original_popen = subprocess.Popen

    class GuardedPopen(original_popen):
        def __init__(self, args, *popen_args, **popen_kwargs):
            executable = args[0] if isinstance(args, (list, tuple)) else args
            name = os.path.basename(os.fspath(executable)).lower() if executable else ""
            self._parity_engine = name if name in {"ffmpeg", "ffprobe"} else None
            self._parity_token = None
            if self._parity_engine:
                self._parity_token = parity_telemetry.start_decode(
                    self._parity_engine, f"popen-{id(self)}", "subprocess.Popen")
            try:
                super().__init__(args, *popen_args, **popen_kwargs)
            except Exception:
                self._parity_finish(False)
                raise

        def _parity_finish(self, success: bool) -> None:
            if self._parity_token is not None and not self._parity_token.get("done"):
                parity_telemetry.finish_decode(self._parity_token, success=success)

        def wait(self, *args, **kwargs):
            try:
                result = super().wait(*args, **kwargs)
            except subprocess.TimeoutExpired:
                raise
            self._parity_finish(self.returncode == 0)
            return result

        def communicate(self, *args, **kwargs):
            try:
                result = super().communicate(*args, **kwargs)
            except subprocess.TimeoutExpired:
                raise
            self._parity_finish(self.returncode == 0)
            return result

        def __del__(self):
            try:
                self._parity_finish(False)
            except Exception:
                pass
            try:
                super().__del__()
            except Exception:
                pass

    subprocess.Popen = GuardedPopen


def _install() -> None:
    if not os.environ.get(_SOCKET_ENV):
        return
    _patch_requests()
    _patch_httpx_family("httpx2")
    _patch_httpx_family("httpx")
    if os.environ.get("PANOPTES_PARITY_TELEMETRY_SOCKET"):
        _install_cv2_hook()
        _install_subprocess_decode()


_install()
