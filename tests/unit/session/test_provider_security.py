from __future__ import annotations

import base64
import json
import os
import threading
import time
from pathlib import Path

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from panoptes.providers import sandbox as sandbox_module
from panoptes.providers.sandbox import (
    PythonProviderSandbox,
    SandboxExecutionError,
    SandboxLimits,
    ensure_non_root,
)
from panoptes.providers.security import (
    PROVIDER_REVOCATIONS,
    ProviderSecurityPolicy,
    SecurityError,
    build_provider_environment,
    redact_sidecar_manifest,
    review_provider_manifest,
    revoke_provider,
)
from panoptes.providers.signature import (
    ProviderSignatureError,
    canonical_provider_payload,
    sign_provider_manifest,
)


@pytest.fixture
def signing_key() -> Ed25519PrivateKey:
    return Ed25519PrivateKey.generate()


@pytest.fixture
def trusted_keys(signing_key: Ed25519PrivateKey) -> dict[str, bytes]:
    return {
        "test-key": signing_key.public_key().public_bytes(
            Encoding.Raw,
            PublicFormat.Raw,
        )
    }


def _manifest(provider_id: str = "example.measurement", version: str = "1.0.0") -> dict:
    return {
        "provider_id": provider_id,
        "version": version,
        "license": {"spdx": "MIT", "redistributable": True},
        "resources": {"cpu_seconds": 2, "wall_seconds": 2, "memory_bytes": 64 * 1024 * 1024},
    }


def _signed(
    signing_key: Ed25519PrivateKey,
    provider_id: str = "example.measurement",
    version: str = "1.0.0",
) -> dict:
    return sign_provider_manifest(_manifest(provider_id, version), signing_key, key_id="test-key")


def _policy(trusted_keys: dict[str, bytes]) -> ProviderSecurityPolicy:
    return ProviderSecurityPolicy(trusted_keys=trusted_keys)


def _sandbox(trusted_keys: dict[str, bytes], **limits) -> PythonProviderSandbox:
    values = {
        "cpu_seconds": 2,
        "wall_seconds": 2,
        "memory_bytes": 96 * 1024 * 1024,
        "output_bytes": 64 * 1024,
    }
    values.update(limits)
    return PythonProviderSandbox(_policy(trusted_keys), limits=SandboxLimits(**values))


def _script(tmp_path: Path, source: str, name: str = "provider.py") -> Path:
    script = tmp_path / name
    script.write_text(source, encoding="utf-8")
    return script


def _run(
    sandbox: PythonProviderSandbox,
    manifest: dict,
    script: Path,
    request: dict | None = None,
    **kwargs,
):
    return sandbox.run(
        manifest,
        script,
        request or {},
        tenant_id="tenant-a",
        user_id="user-a",
        root=script.parent,
        **kwargs,
    )


def test_signature_failure_is_denied_by_default(signing_key, trusted_keys):
    with pytest.raises(SecurityError, match="signature_required"):
        review_provider_manifest(_manifest(), trusted_keys=trusted_keys)

    manifest = _signed(signing_key)
    manifest["resources"]["cpu_seconds"] = 999
    with pytest.raises(SecurityError, match="signature_invalid"):
        review_provider_manifest(manifest, trusted_keys=trusted_keys)


def test_valid_signature_canonicalizes_key_order(signing_key, trusted_keys):
    manifest = _signed(signing_key)
    review = review_provider_manifest(dict(reversed(list(manifest.items()))), trusted_keys=trusted_keys)
    assert review.allowed is True
    assert review.provider_id == "example.measurement"
    assert review.key_id == "test-key"
    assert len(review.digest) == 64


def test_manifest_canonicalization_rejects_non_string_keys():
    with pytest.raises(ProviderSignatureError, match="manifest_invalid"):
        canonical_provider_payload({1: "must-not-collide-with-a-string-key"})


@pytest.mark.parametrize(
    ("license_block", "code"),
    [
        ({"spdx": "AGPL-3.0-only", "redistributable": True}, "license_denied"),
        ({"spdx": "MIT", "redistributable": False}, "license_not_redistributable"),
        ({"spdx": "MIT"}, "license_not_redistributable"),
        ({"redistributable": True}, "license_denied"),
    ],
)
def test_license_policy_denies_unsafe_or_nonredistributable(
    signing_key,
    trusted_keys,
    license_block,
    code,
):
    manifest = _manifest()
    manifest["license"] = license_block
    signed = sign_provider_manifest(manifest, signing_key, key_id="test-key")
    with pytest.raises(SecurityError, match=code):
        review_provider_manifest(signed, trusted_keys=trusted_keys)


def test_cross_tenant_and_cross_user_payloads_are_denied(signing_key, trusted_keys):
    manifest = _signed(signing_key)
    for request in (
        {"tenant_id": "tenant-b", "user_id": "user-a"},
        {"tenant_id": "tenant-a", "user_id": "user-b"},
        {"scope": {"tenant_id": "tenant-b", "user_id": "user-b"}},
    ):
        with pytest.raises(SecurityError, match="scope_denied"):
            review_provider_manifest(
                manifest,
                trusted_keys=trusted_keys,
                tenant_id="tenant-a",
                user_id="user-a",
                request=request,
            )


def test_environment_denylist_and_no_host_credential_inheritance(monkeypatch):
    monkeypatch.setenv("PANOPTES_TEST_HOST_CREDENTIAL", "not-a-real-credential")
    with pytest.raises(SecurityError, match="environment_denied"):
        build_provider_environment({"LD_PRELOAD": "/tmp/injected.so"})
    with pytest.raises(SecurityError, match="environment_denied"):
        build_provider_environment({"PYTHONPATH": "/tmp/injected"})

    env = build_provider_environment(provider_id="p", tenant_id="t", user_id="u")
    assert "PANOPTES_TEST_HOST_CREDENTIAL" not in env
    assert env["PANOPTES_PROVIDER_ID"] == "p"
    assert env["PANOPTES_TENANT_ID"] == "t"
    assert env["PANOPTES_USER_ID"] == "u"
    assert not any(name.endswith(("_TOKEN", "_PASSWORD", "_SECRET")) for name in env)


def test_sidecar_manifest_redaction_is_recursive_and_nonmutating():
    manifest = {
        "public_key": "public-key-material",
        "authorization": "fake-authorization-value",
        "nested": {
            "api_key": "fake-api-key-for-redaction",
            "password": "fake-password-for-redaction",
            "endpoint": "https://user:fake-url-password@example.invalid/path?token=fake-url-token",
        },
        "env": [{"name": "AWS_SECRET_ACCESS_KEY", "value": "fake-aws-secret"}],
    }
    redacted = redact_sidecar_manifest(manifest)
    encoded = json.dumps(redacted)
    assert "fake-api-key-for-redaction" not in encoded
    assert "fake-password-for-redaction" not in encoded
    assert "fake-url-token" not in encoded
    assert "fake-aws-secret" not in encoded
    assert "fake-authorization-value" not in encoded
    assert redacted["public_key"] == "public-key-material"
    assert manifest["nested"]["api_key"] == "fake-api-key-for-redaction"


def test_emergency_revocation_is_immediate_and_version_scoped(signing_key, trusted_keys):
    provider_id = "example.revocation.unit"
    first = _signed(signing_key, provider_id, "1.0.0")
    second = _signed(signing_key, provider_id, "2.0.0")
    try:
        review_provider_manifest(first, trusted_keys=trusted_keys)
        revoke_provider(provider_id, version="1.0.0")
        with pytest.raises(SecurityError, match="provider_revoked"):
            review_provider_manifest(first, trusted_keys=trusted_keys)
        assert review_provider_manifest(second, trusted_keys=trusted_keys).allowed
        revoke_provider(provider_id)
        with pytest.raises(SecurityError, match="provider_revoked"):
            review_provider_manifest(second, trusted_keys=trusted_keys)
    finally:
        PROVIDER_REVOCATIONS.clear(provider_id)


def test_real_python_abi_round_trip_has_minimal_environment(signing_key, trusted_keys, tmp_path):
    script = _script(
        tmp_path,
        """
import json, os, sys
request = json.load(sys.stdin)
json.dump({
    "echo": request["value"],
    "provider": os.environ.get("PANOPTES_PROVIDER_ID"),
    "host_credential": os.environ.get("PANOPTES_TEST_HOST_CREDENTIAL"),
    "pythonpath": os.environ.get("PYTHONPATH"),
}, sys.stdout)
""",
    )
    result = _run(_sandbox(trusted_keys), _signed(signing_key), script, {"value": 42})
    assert result.status == "succeeded", result.stderr
    assert result.json() == {
        "echo": 42,
        "provider": "example.measurement",
        "host_credential": None,
        "pythonpath": None,
    }
    assert result.error is None


def test_wall_timeout_kills_process(signing_key, trusted_keys, tmp_path):
    script = _script(tmp_path, "import time\ntime.sleep(10)\nprint('late')\n")
    started = time.monotonic()
    result = _run(_sandbox(trusted_keys, wall_seconds=0.15), _signed(signing_key), script)
    assert result.status == "timeout"
    assert result.error["code"] == "wall_timeout"
    assert time.monotonic() - started < 3
    assert result.returncode is not None


def test_output_limit_kills_chatty_process(signing_key, trusted_keys, tmp_path):
    script = _script(
        tmp_path,
        "import sys\nsys.stdout.write('x' * 20000)\nsys.stdout.flush()\nimport time\ntime.sleep(10)\n",
    )
    result = _run(_sandbox(trusted_keys, output_bytes=1024), _signed(signing_key), script)
    assert result.status == "output_limit"
    assert result.error["code"] == "output_limit"
    assert len(result.stdout.encode()) <= 1024


def test_memory_limit_reports_honest_failure(signing_key, trusted_keys, tmp_path):
    script = _script(
        tmp_path,
        "import json, sys, time\njson.load(sys.stdin)\nblock = bytearray(256 * 1024 * 1024)\ntime.sleep(10)\n",
    )
    result = _run(
        _sandbox(trusted_keys, wall_seconds=4, memory_bytes=48 * 1024 * 1024),
        _signed(signing_key),
        script,
    )
    assert result.status == "memory_limit", result.stderr
    assert result.error["code"] == "memory_limit"


def test_cpu_limit_stops_busy_loop(signing_key, trusted_keys, tmp_path):
    script = _script(tmp_path, "import json, sys\njson.load(sys.stdin)\nwhile True:\n    pass\n")
    result = _run(
        _sandbox(trusted_keys, cpu_seconds=1, wall_seconds=5),
        _signed(signing_key),
        script,
    )
    assert result.status == "cpu_limit"
    assert result.error["code"] == "cpu_limit"


def test_cancellation_cleans_up_process(signing_key, trusted_keys, tmp_path):
    pid_file = tmp_path / "provider.pid"
    script = _script(
        tmp_path,
        f"""
import json, os, pathlib, sys, time
json.load(sys.stdin)
pathlib.Path({str(pid_file)!r}).write_text(str(os.getpid()))
while True:
    time.sleep(0.1)
""",
    )
    cancel = threading.Event()
    outcome = []

    def invoke():
        outcome.append(_run(_sandbox(trusted_keys, wall_seconds=10), _signed(signing_key), script, cancel_event=cancel))

    thread = threading.Thread(target=invoke)
    thread.start()
    deadline = time.monotonic() + 3
    while not pid_file.exists() and time.monotonic() < deadline:
        time.sleep(0.02)
    assert pid_file.exists()
    pid = int(pid_file.read_text())
    cancel.set()
    thread.join(timeout=3)
    assert not thread.is_alive()
    assert outcome[0].status == "cancelled"
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


def test_revocation_cancels_running_process(signing_key, trusted_keys, tmp_path):
    provider_id = "example.revocation.running"
    manifest = _signed(signing_key, provider_id)
    pid_file = tmp_path / "provider.pid"
    script = _script(
        tmp_path,
        f"import json, os, pathlib, sys, time\njson.load(sys.stdin)\npathlib.Path({str(pid_file)!r}).write_text(str(os.getpid()))\ntime.sleep(10)\n",
    )
    outcome = []

    def invoke():
        outcome.append(_run(_sandbox(trusted_keys, wall_seconds=10), manifest, script))

    thread = threading.Thread(target=invoke)
    thread.start()
    deadline = time.monotonic() + 3
    while not pid_file.exists() and time.monotonic() < deadline:
        time.sleep(0.02)
    assert pid_file.exists()
    try:
        revoke_provider(provider_id)
        thread.join(timeout=3)
        assert not thread.is_alive()
        assert outcome[0].status == "revoked"
        assert outcome[0].error["code"] == "provider_revoked"
    finally:
        PROVIDER_REVOCATIONS.clear(provider_id)


@pytest.mark.parametrize("name", ["payload.pkl", "payload.pickled", "native.so", "native.dylib", "native.dll"])
def test_pickle_and_native_artifacts_are_rejected(signing_key, trusted_keys, tmp_path, name):
    script = _script(tmp_path, "not executable python", name=name)
    result = _run(_sandbox(trusted_keys), _signed(signing_key), script)
    assert result.status == "security_error"
    assert result.error["code"] == "artifact_denied"


def test_arbitrary_shell_network_and_sandbox_escape_are_blocked(signing_key, trusted_keys, tmp_path):
    root = tmp_path / "provider"
    root.mkdir()
    marker = tmp_path / "shell-marker"
    controlled_secret = tmp_path / "controlled-secret.txt"
    controlled_secret.write_text("controlled-test-value")
    cases = [
        (
            "shell.py",
            f"import subprocess\nsubprocess.run(['/bin/sh', '-c', 'touch {marker}'])\n",
            "shell",
        ),
        (
            "network.py",
            "import socket\nsocket.create_connection(('127.0.0.1', 9), timeout=0.1)\n",
            "network",
        ),
        (
            "escape.py",
            f"from pathlib import Path\nprint(Path({str(controlled_secret)!r}).read_text())\n",
            "path",
        ),
        (
            "native.py",
            "import ctypes\nctypes.CDLL(None)\n",
            "native",
        ),
        (
            "pickle.py",
            "import pickle\npickle.loads(b'\\x80\\x04N.')\n",
            "pickle",
        ),
    ]
    for name, source, operation in cases:
        script = _script(root, source, name=name)
        result = _run(_sandbox(trusted_keys), _signed(signing_key), script)
        assert result.status == "security_error", (operation, result.stderr)
        assert result.error["code"] == "sandbox_escape", (operation, result.stderr)
    assert not marker.exists()


def test_chdir_relative_read_and_unlink_cannot_escape(signing_key, trusted_keys, tmp_path):
    root = tmp_path / "provider"
    root.mkdir()
    controlled_secret = tmp_path / "controlled-secret.txt"
    controlled_secret.write_text("controlled-test-value")
    chdir_escape = _script(
        root,
        f"import os\nos.chdir({str(tmp_path)!r})\nprint(open('controlled-secret.txt').read())\n",
        name="chdir.py",
    )
    result = _run(_sandbox(trusted_keys), _signed(signing_key), chdir_escape)
    assert result.status == "security_error"
    assert result.error["code"] == "sandbox_escape"
    assert "controlled-test-value" not in result.stdout

    unlink_escape = _script(
        root,
        f"import os\nos.unlink({str(controlled_secret)!r})\n",
        name="unlink.py",
    )
    result = _run(_sandbox(trusted_keys), _signed(signing_key), unlink_escape)
    assert result.status == "security_error"
    assert result.error["code"] == "sandbox_escape"
    assert controlled_secret.read_text() == "controlled-test-value"


def test_root_execution_is_refused(monkeypatch):
    monkeypatch.setattr(sandbox_module.os, "geteuid", lambda: 0)
    with pytest.raises(SecurityError, match="root_denied"):
        ensure_non_root()


def test_handle_invoke_returns_mapping_and_rejects_invalid_abi(signing_key, trusted_keys, tmp_path):
    script = _script(
        tmp_path,
        "import json, sys\nrequest = json.load(sys.stdin)\njson.dump({'result': request['value'] + 1}, sys.stdout)\n",
    )
    handle = _sandbox(trusted_keys).load(
        _signed(signing_key),
        script,
        tenant_id="tenant-a",
        user_id="user-a",
        root=tmp_path,
    )
    assert handle.invoke({"value": 4}) == {"result": 5}
    handle.close()

    invalid = _script(tmp_path, "print('not-json')\n", name="invalid.py")
    result = _run(_sandbox(trusted_keys), _signed(signing_key), invalid)
    with pytest.raises(SandboxExecutionError) as caught:
        result.json()
    assert caught.value.error["code"] == "invalid_provider_response"
