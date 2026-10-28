#!/usr/bin/env python3
"""构建/校验离线升级包（011 FR-055）。

只打包显式传入的路径；默认拒绝 `.env`、`var/`、`credentials/`、`oauth/`、`*.key`
等敏感路径。签名使用外部 HMAC 密钥文件（不落仓库、不打印内容）；没有密钥时
生成 `signed=false` 的包，校验会明确拒绝把它当成已签名包。
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path

DENY_PARTS = {"var", "credentials", "oauth", ".git", "__pycache__", "node_modules"}
DENY_NAMES = {".env", "secret.key", "jwt.key", "media.key"}
DENY_SUFFIXES = {".key", ".pem"}


def _denied(path: Path, root: Path) -> bool:
    if path.name in DENY_NAMES or path.suffix.lower() in DENY_SUFFIXES:
        return True
    relative = path.relative_to(root) if path.is_relative_to(root) else path
    return bool(set(relative.parts) & DENY_PARTS)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build(paths: list[str], out: str, *, signing_key: bytes | None = None) -> dict:
    files: list[dict] = []
    roots = [Path(p).resolve() for p in paths]
    for root in roots:
        candidates = [root] if root.is_file() else sorted(root.rglob("*"))
        for candidate in candidates:
            if not candidate.is_file() or _denied(candidate, root):
                continue
            if candidate.is_relative_to(Path.cwd()):
                relative = candidate.relative_to(Path.cwd())
            elif root.is_dir() and candidate.is_relative_to(root.parent):
                relative = candidate.relative_to(root.parent)
            else:
                relative = Path(candidate.name)
            files.append({
                "path": str(relative), "source": str(candidate),
                "sha256": _sha256(candidate), "size": candidate.stat().st_size,
            })
    manifest = {
        "bundle_version": "1",
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "files": [{k: v for k, v in item.items() if k != "source"} for item in files],
    }
    manifest_bytes = json.dumps(manifest, ensure_ascii=False, sort_keys=True,
                                separators=(",", ":")).encode("utf-8")
    signature = hmac.new(signing_key, manifest_bytes, hashlib.sha256).hexdigest() if signing_key else ""
    out_path = Path(out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with tarfile.open(out_path, "w:gz") as archive:
        for item in files:
            archive.add(item["source"], arcname=item["path"])
        with tempfile.NamedTemporaryFile("wb", suffix=".json", delete=False) as handle:
            handle.write(manifest_bytes)
            manifest_path = handle.name
        try:
            archive.add(manifest_path, arcname="manifest.json")
        finally:
            Path(manifest_path).unlink(missing_ok=True)
        if signature:
            with tempfile.NamedTemporaryFile("w", suffix=".sig", delete=False) as handle:
                handle.write(signature)
                signature_path = handle.name
            try:
                archive.add(signature_path, arcname="manifest.sig")
            finally:
                Path(signature_path).unlink(missing_ok=True)
    return {"bundle": str(out_path), "files": len(files), "signed": bool(signature)}


def verify(bundle: str, *, signing_key: bytes | None = None) -> dict:
    errors: list[str] = []
    with tarfile.open(bundle, "r:gz") as archive:
        names = set(archive.getnames())
        if "manifest.json" not in names:
            return {"ok": False, "errors": ["manifest.json missing"]}
        manifest = json.loads(archive.extractfile("manifest.json").read().decode("utf-8"))
        if signing_key is None:
            errors.append("no signing key provided")
        elif "manifest.sig" not in names:
            errors.append("archive is unsigned")
        else:
            signature = archive.extractfile("manifest.sig").read().decode("ascii").strip()
            manifest_bytes = json.dumps(manifest, ensure_ascii=False, sort_keys=True,
                                        separators=(",", ":")).encode("utf-8")
            expected = hmac.new(signing_key, manifest_bytes, hashlib.sha256).hexdigest()
            if not hmac.compare_digest(signature, expected):
                errors.append("signature mismatch")
        for item in manifest.get("files") or []:
            if item["path"] not in names:
                errors.append(f"missing file: {item['path']}")
                continue
            member = archive.extractfile(item["path"])
            digest = hashlib.sha256(member.read()).hexdigest() if member else ""
            if digest != item["sha256"]:
                errors.append(f"hash mismatch: {item['path']}")
    return {"ok": not errors, "errors": errors,
            "files": len(manifest.get("files") or [])}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build/verify a signed offline bundle")
    sub = parser.add_subparsers(dest="cmd", required=True)
    build_parser = sub.add_parser("build")
    build_parser.add_argument("paths", nargs="+")
    build_parser.add_argument("--out", required=True)
    build_parser.add_argument("--signing-key-file", default="")
    verify_parser = sub.add_parser("verify")
    verify_parser.add_argument("bundle")
    verify_parser.add_argument("--signing-key-file", required=True)
    args = parser.parse_args(argv)
    key = (Path(args.signing_key_file).read_bytes()
           if getattr(args, "signing_key_file", "") else None)
    if args.cmd == "build":
        result = build(args.paths, args.out, signing_key=key)
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result["signed"] or key is None else 1
    result = verify(args.bundle, signing_key=key)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
