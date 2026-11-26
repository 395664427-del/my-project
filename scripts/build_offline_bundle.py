#!/usr/bin/env python3
"""构建/校验离线升级包（011 FR-055）与跨平台一键离线安装包（056 US7 FR-034）。

只打包显式传入的路径；默认拒绝 `.env`、`var/`、`credentials/`、`oauth/`、`*.key`
等敏感路径。签名使用外部 HMAC 密钥文件（不落仓库、不打印内容）；没有密钥时
生成 `signed=false` 的包，校验会明确拒绝把它当成已签名包。

056 扩展（installer bundle，bundle_version="2"）：
  bundle.tar.gz = images.tar(docker save) + deploy/compose.yaml + deploy/.env.example
                + scripts/install.sh + scripts/up_stack.sh + weights/(许可门)
                + manifest.json + manifest.sig
  权重许可门：license_cleared=false 的权重**不内嵌**，manifest 如实声明，
  目标机 install.sh --offline 走运行时受控拉取（PANOPTES_SMALLMODEL_URL）。
  docker save 经可注入 runner 执行（单测 mock，无真机 docker）。
"""

from __future__ import annotations

import argparse
import hashlib
import hmac
import io
import json
import re
import shutil
import subprocess
import tarfile
import tempfile
from datetime import datetime, timezone
from pathlib import Path

DENY_PARTS = {"var", "credentials", "oauth", ".git", "__pycache__", "node_modules"}
DENY_NAMES = {".env", "secret.key", "jwt.key", "media.key"}
DENY_SUFFIXES = {".key", ".pem"}

INSTALLER_BUNDLE_VERSION = "2"
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_CHANNEL_KINDS = {"git", "registry", "object-store"}
_ARCHES = {"x86_64", "arm64"}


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
    manifest_bytes = _canonical_bytes(manifest)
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
            manifest_bytes = _canonical_bytes(manifest)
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
        if manifest.get("bundle_version") == INSTALLER_BUNDLE_VERSION:
            errors.extend(verify_installer_manifest(manifest))
            declared = {item["path"] for item in manifest.get("files") or []}
            for weight in manifest.get("weights") or []:
                if weight.get("embedded") and f"weights/{weight.get('file')}" not in declared:
                    errors.append(f"embedded weight missing from files: {weight.get('file')}")
    return {"ok": not errors, "errors": errors,
            "files": len(manifest.get("files") or [])}


def _canonical_bytes(manifest: dict) -> bytes:
    return json.dumps(manifest, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":")).encode("utf-8")


def verify_installer_manifest(manifest: dict) -> list[str]:
    """056 US7：installer manifest（bundle_version="2"）schema 校验（纯函数）。

    合 installer-contract.md §6 / data-model.md §7：version/arch/image_digests/
    weights(sha256+license_cleared)/channels/signed。许可门：embedded=true 的
    权重必须 license_cleared=true，否则拒绝（D-5/D-7）。
    """
    errors: list[str] = []
    if manifest.get("bundle_version") != INSTALLER_BUNDLE_VERSION:
        errors.append("bundle_version must be '2' for installer bundles")
    version = manifest.get("version")
    if not isinstance(version, str) or not version.strip():
        errors.append("version missing")
    arch = manifest.get("arch")
    if arch not in _ARCHES:
        errors.append("arch must be x86_64 or arm64")
    digests = manifest.get("image_digests")
    if not isinstance(digests, dict):
        errors.append("image_digests must be an object")
    else:
        for svc, digest in digests.items():
            if not isinstance(digest, str) or not digest.startswith("sha256:"):
                errors.append(f"image digest not sha256-pinned: {svc}")
    weights = manifest.get("weights")
    if not isinstance(weights, list):
        errors.append("weights must be a list")
    else:
        for weight in weights:
            if not isinstance(weight, dict):
                errors.append("weight entry must be an object")
                continue
            name = weight.get("file", "")
            if not isinstance(name, str) or not name:
                errors.append("weight file missing")
            digest = weight.get("sha256", "")
            if weight.get("embedded") and not _SHA256_RE.match(str(digest)):
                errors.append(f"embedded weight lacks sha256: {name}")
            if not isinstance(weight.get("license_cleared"), bool):
                errors.append(f"weight license_cleared must be bool: {name}")
            if weight.get("embedded") and not weight.get("license_cleared"):
                errors.append(f"weight embedded without license clearance: {name}")
    channels = manifest.get("channels", [])
    if not isinstance(channels, list):
        errors.append("channels must be a list")
    else:
        for channel in channels:
            if not isinstance(channel, dict) or channel.get("kind") not in _CHANNEL_KINDS:
                errors.append("channel kind must be git/registry/object-store")
                continue
            for field in ("host", "base_url", "auth", "region"):
                if not isinstance(channel.get(field), str) or not channel.get(field):
                    errors.append(f"channel {field} missing")
    if not isinstance(manifest.get("signed"), bool):
        errors.append("signed must be bool")
    if not isinstance(manifest.get("files"), list):
        errors.append("files must be a list")
    return errors


def _weight_denied(path: Path) -> bool:
    """权重文件允许来自 var/models（受控资产），但密钥/口令文件永不入包。"""
    return path.name in DENY_NAMES or path.suffix.lower() in DENY_SUFFIXES


def build_installer_bundle(
    out: str,
    *,
    version: str,
    arch: str,
    compose_file: str,
    env_example: str,
    install_script: str,
    up_stack_script: str | None = None,
    images: list[str] | None = None,
    images_tar: str | None = None,
    image_digests: dict | None = None,
    weights: list[dict] | None = None,
    channels: list[dict] | None = None,
    signing_key: bytes | None = None,
    runner=None,
) -> dict:
    """056 US7 FR-034：构建一键离线安装包（镜像 tar+compose+.env 模板+install.sh
    +权重许可门+签名 manifest）。runner 可注入（单测 mock docker save）。

    拒绝清单沿用：.env/var 状态/credentials/*.key 不入包；.env.example 模板与
    var/models 下的受控权重是显式例外（权重仍过许可门与 sha256）。
    """
    if arch not in _ARCHES:
        raise ValueError(f"arch must be one of {sorted(_ARCHES)}")
    if not version.strip():
        raise ValueError("version is required")
    run = runner if runner is not None else subprocess.run
    staging = Path(tempfile.mkdtemp(prefix="panoptes-bundle-"))
    try:
        # ---- 镜像 tar：docker save（或显式传入已存 tar）----
        images_dest = staging / "images.tar"
        if images_tar:
            src = Path(images_tar)
            if not src.is_file():
                raise ValueError(f"images tar not found: {images_tar}")
            shutil.copyfile(src, images_dest)
        elif images:
            run(["docker", "save", "-o", str(images_dest), *images], check=True)
        else:
            raise ValueError("installer bundle requires images or images_tar")
        if not images_dest.is_file():
            raise ValueError("docker save produced no images tar")

        # ---- 显式资产（拒绝清单硬门）----
        assets: list[tuple[Path, str]] = [
            (images_dest, "images.tar"),
            (Path(compose_file), "deploy/compose.yaml"),
            (Path(env_example), "deploy/.env.example"),
            (Path(install_script), "scripts/install.sh"),
        ]
        if up_stack_script:
            assets.append((Path(up_stack_script), "scripts/up_stack.sh"))
        for src, _arcname in assets:
            if not src.is_file():
                raise ValueError(f"required asset missing: {src}")
            if _denied(src, Path.cwd()) and src != images_dest:
                raise ValueError(f"denied asset refused: {src}")

        # ---- 权重许可门 ----
        weight_entries: list[dict] = []
        for weight in weights or []:
            src = Path(weight["file"])
            cleared = bool(weight.get("license_cleared"))
            if _weight_denied(src):
                raise ValueError(f"denied weight refused: {src}")
            digest = _sha256(src) if src.is_file() else ""
            embedded = cleared and src.is_file()
            if cleared and not src.is_file():
                raise ValueError(f"license-cleared weight missing on disk: {src}")
            entry = {"file": src.name, "sha256": digest,
                     "license_cleared": cleared, "embedded": embedded}
            weight_entries.append(entry)
            if embedded:
                wdir = staging / "weights"
                wdir.mkdir(exist_ok=True)
                shutil.copyfile(src, wdir / src.name)

        # ---- files 清单（sha256+size）----
        files: list[dict] = []
        for src, arcname in assets:
            files.append({"path": arcname, "sha256": _sha256(src),
                          "size": src.stat().st_size})
        for entry in weight_entries:
            if entry["embedded"]:
                wpath = staging / "weights" / entry["file"]
                files.append({"path": f"weights/{entry['file']}",
                              "sha256": _sha256(wpath), "size": wpath.stat().st_size})

        manifest = {
            "bundle_version": INSTALLER_BUNDLE_VERSION,
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "version": version,
            "arch": arch,
            "image_digests": image_digests or {},
            "weights": weight_entries,
            "channels": channels or [],
            "files": files,
            "signed": bool(signing_key),
        }
        schema_errors = verify_installer_manifest(manifest)
        if schema_errors:
            raise ValueError(f"installer manifest invalid: {schema_errors}")
        manifest_bytes = _canonical_bytes(manifest)
        signature = (hmac.new(signing_key, manifest_bytes, hashlib.sha256).hexdigest()
                     if signing_key else "")
        out_path = Path(out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with tarfile.open(out_path, "w:gz") as archive:
            for src, arcname in assets:
                archive.add(src, arcname=arcname)
            for entry in weight_entries:
                if entry["embedded"]:
                    archive.add(staging / "weights" / entry["file"],
                                arcname=f"weights/{entry['file']}")
            _add_bytes_member(archive, "manifest.json", manifest_bytes)
            if signature:
                _add_bytes_member(archive, "manifest.sig", signature.encode("ascii"))
        return {"bundle": str(out_path), "files": len(files), "signed": bool(signature),
                "weights_embedded": sum(1 for w in weight_entries if w["embedded"]),
                "weights_declared": len(weight_entries)}
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def _add_bytes_member(archive: tarfile.TarFile, arcname: str, payload: bytes) -> None:
    info = tarfile.TarInfo(arcname)
    info.size = len(payload)
    archive.addfile(info, io.BytesIO(payload))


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
    installer_parser = sub.add_parser("build-installer", help="056 US7 一键离线安装包")
    installer_parser.add_argument("--out", required=True)
    installer_parser.add_argument("--version", required=True)
    installer_parser.add_argument("--arch", required=True, choices=sorted(_ARCHES))
    installer_parser.add_argument("--compose", default="deploy/compose.yaml")
    installer_parser.add_argument("--env-example", default="deploy/.env.example")
    installer_parser.add_argument("--install-script", default="scripts/install.sh")
    installer_parser.add_argument("--up-stack", default="scripts/up_stack.sh")
    installer_parser.add_argument("--images", nargs="*", default=None,
                                  help="docker save 的镜像引用列表")
    installer_parser.add_argument("--images-tar", default="",
                                  help="已 docker save 的 tar（与 --images 二选一）")
    installer_parser.add_argument("--image-digests-json", default="",
                                  help="JSON 文件：{\"api\":\"sha256:…\",…}")
    installer_parser.add_argument("--weights-json", default="",
                                  help="JSON 文件：[{\"file\":\"…\",\"license_cleared\":bool}]")
    installer_parser.add_argument("--channels-json", default="",
                                  help="JSON 文件：DistributionChannel 列表")
    installer_parser.add_argument("--signing-key-file", default="")
    args = parser.parse_args(argv)
    key = (Path(args.signing_key_file).read_bytes()
           if getattr(args, "signing_key_file", "") else None)
    if args.cmd == "build":
        result = build(args.paths, args.out, signing_key=key)
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result["signed"] or key is None else 1
    if args.cmd == "build-installer":
        digests = (json.loads(Path(args.image_digests_json).read_text(encoding="utf-8"))
                   if args.image_digests_json else {})
        weights = (json.loads(Path(args.weights_json).read_text(encoding="utf-8"))
                   if args.weights_json else [])
        channels = (json.loads(Path(args.channels_json).read_text(encoding="utf-8"))
                    if args.channels_json else [])
        result = build_installer_bundle(
            args.out, version=args.version, arch=args.arch,
            compose_file=args.compose, env_example=args.env_example,
            install_script=args.install_script,
            up_stack_script=args.up_stack or None,
            images=args.images or None, images_tar=args.images_tar or None,
            image_digests=digests, weights=weights, channels=channels,
            signing_key=key)
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result["signed"] or key is None else 1
    result = verify(args.bundle, signing_key=key)
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
