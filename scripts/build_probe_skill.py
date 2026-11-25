#!/usr/bin/env python3
"""Build / verify the standalone `panoptes-probe` Agent Skill.

The probe harness has one source of truth in this repo:

    scripts/probe.py
    scripts/probe_suite/**.py
    docs/probe-suite/RUNBOOK.md
    docs/probe-suite/skill/{SKILL.md,CLOUD.md,example-6x2/**}

This script assembles those into a self-contained, agentskills.io-compatible
directory so it can be copied to a cloud runtime without the repo:

    integrations/agent-skills/panoptes-probe/
      SKILL.md
      MANIFEST.json
      references/RUNBOOK.md
      references/CLOUD.md
      scripts/probe.py
      scripts/probe_suite/*.py
      scripts/probe_suite/suites/example-6x2/**    # generic template, no historical ids

Usage:
    python3 scripts/build_probe_skill.py            # build/refresh
    python3 scripts/build_probe_skill.py --check    # CI: fail on drift
    python3 scripts/build_probe_skill.py --install ~/.dsh/skills/panoptes-probe
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "integrations" / "agent-skills" / "panoptes-probe"
SKILL_SRC = ROOT / "docs" / "probe-suite" / "skill"
RUNBOOK = ROOT / "docs" / "probe-suite" / "RUNBOOK.md"
PROBE_PY = ROOT / "scripts" / "probe.py"
SUITE_PKG = ROOT / "scripts" / "probe_suite"
NAME = "panoptes-probe"


class BuildError(Exception):
    pass


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def frontmatter(text: str) -> dict:
    if not text.startswith("---\n"):
        raise BuildError("SKILL.md 缺少 YAML frontmatter")
    end = text.find("\n---", 4)
    if end < 0:
        raise BuildError("SKILL.md frontmatter 未闭合")
    block = text[4:end]
    fields: dict[str, str] = {}
    key = ""
    for raw in block.splitlines():
        if not raw.strip():
            continue
        if raw[0].isspace() and key:
            fields[key] = (fields[key] + " " + raw.strip()).strip()
            continue
        m = re.match(r"^([A-Za-z_][\w-]*):\s*(.*)$", raw)
        if not m:
            continue
        key, value = m.group(1), m.group(2).strip()
        if value in (">-", ">", "|", "|-"):
            value = ""
        fields[key] = value
    return fields


def validate_skill(skill_md: Path) -> dict:
    text = skill_md.read_text(encoding="utf-8")
    meta = frontmatter(text)
    name = meta.get("name", "")
    if name != NAME:
        raise BuildError(f"SKILL.md name={name!r}，期望 {NAME!r}")
    if not re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", name):
        raise BuildError(f"name 不是合法 kebab-case: {name}")
    description = meta.get("description", "")
    if not description:
        raise BuildError("SKILL.md 缺少 description")
    if len(description) > 1024:
        raise BuildError(f"description 超长：{len(description)} > 1024")
    body = text[end_index(text):].strip()
    if len(body) < 200:
        raise BuildError("SKILL.md 正文过短")
    return {"name": name, "description_len": len(description),
            "version": _frontmatter_meta(block_text(text), "version") or "1.0.0"}


def block_text(text: str) -> str:
    end = text.find("\n---", 4)
    return text[4:end]


def end_index(text: str) -> int:
    return text.find("\n---", 4) + len("\n---")


def _frontmatter_meta(block: str, key: str) -> str:
    m = re.search(rf"^\s+{key}:\s*\"?([^\"\n]+)\"?\s*$", block, re.M)
    return m.group(1).strip() if m else ""


def validate_references(files: dict[str, Path]) -> None:
    text = (SKILL_SRC / "SKILL.md").read_text(encoding="utf-8")
    for ref in sorted(set(re.findall(r"`(references/[^`]+)`", text))):
        if ref not in files:
            raise BuildError(f"SKILL.md 引用了不存在的 {ref}")


def collect_files() -> dict[str, Path]:
    """relative target path -> source path."""
    files: dict[str, Path] = {
        "SKILL.md": SKILL_SRC / "SKILL.md",
        "references/CLOUD.md": SKILL_SRC / "CLOUD.md",
        "references/RUNBOOK.md": RUNBOOK,
        "scripts/probe.py": PROBE_PY,
    }
    for path in sorted((SUITE_PKG).glob("*.py")):
        files[f"scripts/probe_suite/{path.name}"] = path
    example = SKILL_SRC / "example-6x2"
    for path in sorted(example.rglob("*")):
        if path.is_file():
            files[f"scripts/probe_suite/suites/example-6x2/{path.relative_to(example).as_posix()}"] = path
    return files


def build_map(version: str = "1.0.0") -> dict[str, bytes]:
    files = collect_files()
    out: dict[str, bytes] = {}
    for rel, src in files.items():
        if not src.is_file():
            raise BuildError(f"缺少源文件: {src}")
        out[rel] = src.read_bytes()
    manifest = {
        "schema": "probe-skill/1",
        "name": NAME,
        "version": version,
        "files": {rel: hashlib.sha256(data).hexdigest() for rel, data in sorted(out.items())},
    }
    out["MANIFEST.json"] = (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode()
    return out


def check_skill_imports(files: dict[str, bytes]) -> None:
    """Compile the vendored payload without writing bytecode next to it."""
    for rel, data in files.items():
        if not rel.endswith(".py"):
            continue
        try:
            compile(data.decode("utf-8"), rel, "exec")
        except SyntaxError as exc:  # pragma: no cover - build-time guard
            raise BuildError(f"{rel} 语法错误: {exc}") from exc


def write_target(files: dict[str, bytes], target: Path) -> None:
    if target.exists():
        shutil.rmtree(target)
    for rel, data in sorted(files.items()):
        path = target / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    print(f"[build] 写出 {target}（{len(files)} 个文件）")


def existing_map(target: Path) -> dict[str, bytes]:
    out: dict[str, bytes] = {}
    if not target.is_dir():
        return out
    for path in sorted(target.rglob("*")):
        if path.is_file():
            out[path.relative_to(target).as_posix()] = path.read_bytes()
    return out


def check_target(files: dict[str, bytes], target: Path) -> int:
    actual = existing_map(target)
    expected = set(files)
    problems: list[str] = []
    for rel in sorted(expected - set(actual)):
        problems.append(f"missing: {rel}")
    for rel in sorted(set(actual) - expected):
        problems.append(f"unexpected: {rel}")
    for rel in sorted(expected & set(actual)):
        if actual[rel] != files[rel]:
            problems.append(f"drift: {rel}")
    if problems:
        print("[check] skill 与源码不一致：", file=sys.stderr)
        for problem in problems:
            print(f"  - {problem}", file=sys.stderr)
        print("重新生成：python3 scripts/build_probe_skill.py", file=sys.stderr)
        return 1
    print(f"[check] ok：{target}（{len(expected)} 个文件）")
    return 0


def write_archive(files: dict[str, bytes], path: Path, version: str) -> None:
    """Deterministic zip for uploading to a cloud runtime / artifact store."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as bundle:
        for rel, data in sorted(files.items()):
            info = zipfile.ZipInfo(rel, date_time=(1980, 1, 1, 0, 0, 0))
            info.external_attr = 0o644 << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            bundle.writestr(info, data)
    print(f"[archive] {path}（{len(files)} 个文件，version={version}）")


def install(files: dict[str, bytes], dest: Path) -> None:
    if dest.exists() and any(dest.iterdir()):
        manifest = dest / "MANIFEST.json"
        if not manifest.is_file():
            raise BuildError(f"{dest} 已存在且不是本 skill 的安装（缺 MANIFEST.json），拒绝覆盖")
        try:
            old = json.loads(manifest.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise BuildError(f"{dest}/MANIFEST.json 不可解析") from exc
        if old.get("name") != NAME:
            raise BuildError(f"{dest} 属于 {old.get('name')!r}，拒绝覆盖")
    write_target(files, dest)
    print(f"[install] 已安装到 {dest}")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="构建/校验 panoptes-probe skill")
    ap.add_argument("--check", action="store_true", help="只比对，不写文件")
    ap.add_argument("--install", default="", help="构建后复制到指定 skills 目录")
    ap.add_argument("--archive", nargs="?", const="", default=None,
                    help="额外打一个确定性 zip（省略路径则 dist/panoptes-probe-<version>.zip）")
    ap.add_argument("--target", default=str(TARGET), help="输出目录（默认 integrations/...）")
    args = ap.parse_args(argv)
    target = Path(args.target).expanduser()
    try:
        meta = validate_skill(SKILL_SRC / "SKILL.md")
        validate_references(collect_files())
        files = build_map(str(meta.get("version") or "1.0.0"))
        check_skill_imports(files)
    except BuildError as exc:
        print(f"[build] FAILED: {exc}", file=sys.stderr)
        return 2
    if args.check:
        return check_target(files, target)
    write_target(files, target)
    version = str(meta.get("version") or "1.0.0")
    print(f"[build] {meta['name']} v{version} · description {meta['description_len']} 字符")
    print(f"[build] manifest files={len(files)}")
    if args.archive is not None:
        archive_path = Path(args.archive) if args.archive else (
            ROOT / "dist" / f"{NAME}-{version}.zip")
        write_archive(files, archive_path, version)
    if args.install:
        try:
            install(files, Path(args.install).expanduser())
        except BuildError as exc:
            print(f"[install] FAILED: {exc}", file=sys.stderr)
            return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
