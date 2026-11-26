#!/usr/bin/env python3
"""发布文案门禁：没有消融引用，不许写“更快/更准”（033 T089 / SC-017）。

**为什么**：SC-017 是发布门禁，不是效果证明。没有消融曲线时，"
更快/更准/faster/more accurate"这类话术必须零出现。人眼 review 会漏；
这里把"每个主张必须带消融 JSON + 数字"做成可执行检查。

判定规则（逐行）：

1. 命中主张词（`更快` / `更准` / `faster` / `more accurate`）→ 是候选；
2. 若同一行命中**禁止/否定语境**（不得、禁止、不要、没有基线/消融、
   `SC-017`、`must not`、`without ablation` 等）→ 不算主张（是门禁原文）；
3. `faster-whisper` 是 ASR 模型名，先剔除再判定；
4. 否则必须在**同一行**出现 `*ablation*.json` 路径 + 一个数字（数字不能来自
   文件名本身，比如 `ablation-2026-11.json` 里的日期不算）；
5. 都不满足 → 记一条 `VIOLATION`，`--check` 退出 1。

扫描面：默认 `docs/` + `web/`（`.md/.html/.js`），排除 `docs/research/`
（外部文献摘要不是本系统发布文案）。可用 `--paths` 指定目录/文件全量扫。

allowlist（`--allowlist <file>`）每行一条，`#` 起注释：

    docs/upgrade-v2/OLD.md          # 整个文件豁免
    docs/upgrade-v2/X.md:42         # 单行豁免
    docs/upgrade-v2/*.md::历史引用   # 含该子串的行豁免（同一文件/glob）

退出码：0 = 无违规；1 = `--check` 且有违规；2 = 输入错误。
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import re
import sys
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]

#: 默认扫描面：发布/架构/前端文案；`docs/research` 是外部文献摘要，不在范围内。
DEFAULT_PATHS: tuple[str, ...] = ("docs", "web")
EXCLUDED_PARTS: tuple[str, ...] = ("docs/research",)
EXTENSIONS: frozenset[str] = frozenset({".md", ".markdown", ".html", ".htm", ".js"})

#: 主张词（命中任一即成候选）。`更准` 已覆盖 `更准确`。
CLAIM_TERMS: tuple[tuple[str, str], ...] = (
    ("更快", r"更快"),
    ("更准", r"更准"),
    ("faster", r"(?i)\bfaster\b"),
    ("more accurate", r"(?i)\bmore\s+accurate\b"),
)

#: 禁止/否定语境：这些行是在**限制**说法，不是在主张收益。
PROHIBITION_RE = (
    r"不得|禁止|严禁|不要|不写|别写|勿写|不能|不应|避免|不宣称|未验证|没有.{0,16}(消融|基线|曲线)|"
    r"不在.{0,12}(发布|对外|文案|宣传)|还没证明|未证明|尚未证明|证明不了|没有证明|"
    r"次数为\s*0|SC-017|发布门禁|有数字的|更准确的?(抽象|表述|描述|说法|定义|刻画)|"
    r"zero\s+real|only\s+a\s+fake|"
    r"must\s+not|never|do\s+not|don't|"
    r"without\s+(an?\s+)?(ablation|baseline)"
)

#: URL 先剔除：外部新闻稿 slug 里的 `faster` 不是我们的主张。
URL_RE = r"https?://\S+"

#: 允许的消融引用：路径里带 ablation、以 .json 结尾。
REFERENCE_RE = r"(?i)[\w./\\-]*ablation[\w./\\-]*\.json"

#: 模型名/产品名里含主张词，先剔除。
NAME_EXEMPT_RE = r"(?i)faster[-_ ]?whisper"


class ClaimsCheckError(RuntimeError):
    """输入错误（退出 2）。"""


def _rel(path: Path) -> str:
    try:
        return path.resolve().relative_to(REPO).as_posix()
    except ValueError:
        return path.as_posix()


def _iter_files(paths: list[str]) -> list[Path]:
    files: list[Path] = []
    for raw in paths:
        target = Path(raw)
        if not target.is_absolute():
            target = REPO / target
        if not target.exists():
            raise ClaimsCheckError(f"扫描路径不存在: {raw}")
        candidates = [target] if target.is_file() else sorted(target.rglob("*"))
        for path in candidates:
            if not path.is_file() or path.suffix.lower() not in EXTENSIONS:
                continue
            rel = _rel(path)
            if any(rel == part or rel.startswith(part + "/") for part in EXCLUDED_PARTS):
                continue
            if any(part in path.parts for part in ("node_modules", "__pycache__", ".git", "vendor")):
                continue
            files.append(path)
    # 去重且保持稳定顺序
    seen: set[str] = set()
    unique: list[Path] = []
    for path in files:
        rel = _rel(path)
        if rel in seen:
            continue
        seen.add(rel)
        unique.append(path)
    return unique


def _strip_exempt_names(line: str) -> str:
    return re.sub(NAME_EXEMPT_RE, " ", line)


def _clean_line(line: str) -> str:
    return re.sub(URL_RE, " ", _strip_exempt_names(line))


def _matched_terms(line: str) -> list[str]:
    text = _clean_line(line)
    return [label for label, pattern in CLAIM_TERMS if re.search(pattern, text)]


def _is_prohibition(line: str) -> bool:
    return bool(re.search(PROHIBITION_RE, line, re.IGNORECASE))


def _has_reference_with_number(line: str) -> bool:
    line = _clean_line(line)
    match = re.search(REFERENCE_RE, line)
    if match is None:
        return False
    rest = line[: match.start()] + " " + line[match.end():]
    return bool(re.search(r"\d", rest))


def _parse_allowlist(path: str) -> list[dict[str, Any]]:
    target = Path(path)
    if not target.is_file():
        raise ClaimsCheckError(f"allowlist 不存在: {path}")
    rules: list[dict[str, Any]] = []
    for raw in target.read_text(encoding="utf-8").splitlines():
        rule = raw.split("#", 1)[0].strip()
        if not rule:
            continue
        if "::" in rule:
            pattern, needle = rule.split("::", 1)
            rules.append({"kind": "text", "path": pattern.strip(), "needle": needle.strip()})
            continue
        if ":" in rule and rule.rsplit(":", 1)[1].strip().isdigit():
            pattern, line_no = rule.rsplit(":", 1)
            rules.append({"kind": "line", "path": pattern.strip(), "line": int(line_no)})
            continue
        rules.append({"kind": "file", "path": rule})
    return rules


def _path_matches(pattern: str, rel: str) -> bool:
    pattern = pattern.strip()
    return (
        rel == pattern
        or fnmatch.fnmatch(rel, pattern)
        or fnmatch.fnmatch(rel, pattern.rstrip("/") + "/*")
    )


def _is_allowlisted(rel: str, line_no: int, text: str, rules: list[dict[str, Any]]) -> bool:
    for rule in rules:
        if not _path_matches(str(rule.get("path") or ""), rel):
            continue
        if rule["kind"] == "file":
            return True
        if rule["kind"] == "line" and int(rule["line"]) == line_no:
            return True
        if rule["kind"] == "text" and str(rule["needle"]) and rule["needle"] in text:
            return True
    return False


def _scan_file(path: Path) -> list[dict[str, Any]]:
    """扫描一个文件；返回候选/违规行（不含 allowlist 过滤）。"""
    rel = _rel(path)
    try:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as exc:
        raise ClaimsCheckError(f"读取失败: {rel}: {exc}") from exc
    findings: list[dict[str, Any]] = []
    in_fence = False
    for line_no, line in enumerate(lines, 1):
        stripped = line.lstrip()
        if path.suffix.lower() in (".md", ".markdown") and stripped.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        terms = _matched_terms(line)
        if not terms:
            continue
        if _is_prohibition(line):
            findings.append({"path": rel, "line": line_no, "terms": terms,
                             "status": "exempt_prohibition", "text": line.strip()[:400]})
            continue
        if _has_reference_with_number(line):
            findings.append({"path": rel, "line": line_no, "terms": terms,
                             "status": "ok_has_ablation_reference", "text": line.strip()[:400]})
            continue
        findings.append({"path": rel, "line": line_no, "terms": terms,
                         "status": "violation", "text": line.strip()[:400]})
    return findings


def check(paths: list[str], allowlist: list[dict[str, Any]]) -> dict[str, Any]:
    files = _iter_files(paths)
    findings: list[dict[str, Any]] = []
    scanned_lines = 0
    for path in files:
        try:
            scanned_lines += len(path.read_text(encoding="utf-8", errors="replace").splitlines())
        except OSError:
            continue
        for item in _scan_file(path):
            if item["status"] == "violation" and _is_allowlisted(
                    item["path"], item["line"], item["text"], allowlist):
                item["status"] = "exempt_allowlist"
            findings.append(item)
    violations = [item for item in findings if item["status"] == "violation"]
    return {
        "paths": paths,
        "files": len(files),
        "lines": scanned_lines,
        "candidates": len(findings),
        "violations": len(violations),
        "findings": findings,
        "ok": not violations,
    }


def _report_text(result: dict[str, Any]) -> str:
    lines = [
        f"claims check: paths={result['paths']} files={result['files']} "
        f"lines={result['lines']} candidates={result['candidates']} "
        f"violations={result['violations']}"
    ]
    for item in result["findings"]:
        if item["status"] != "violation":
            continue
        lines.append(
            f"VIOLATION {item['path']}:{item['line']} "
            f"[{'/'.join(item['terms'])}] :: {item['text']}"
        )
    if result["violations"]:
        lines.append(
            "需整改：在同一行引用 docs/upgrade-v2/benchmarks/ablation-*.json 并给出数字；"
            "属于禁语/历史引用的，写 allowlist（路径 / 路径:行 / 路径::子串）。"
        )
    else:
        lines.append("OK：没有缺消融引用的“更快/更准”主张。")
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="check_claims.py",
        description=(
            "扫描 docs/web 文案中的“更快/更准/faster/more accurate”主张；"
            "没有同行的 ablation JSON + 数字即失败。"
        ),
    )
    parser.add_argument(
        "--paths", nargs="+", default=list(DEFAULT_PATHS),
        help="扫描目录/文件（默认 docs web，排除 docs/research）",
    )
    parser.add_argument("--allowlist", default="", help="豁免清单文件")
    parser.add_argument("--check", action="store_true", help="有违规时退出 1（CI 门禁）")
    parser.add_argument("--json", action="store_true", help="输出机器可读 JSON")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        allowlist = _parse_allowlist(args.allowlist) if args.allowlist else []
        result = check(list(args.paths), allowlist)
    except ClaimsCheckError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(_report_text(result))
        if result["violations"] and not args.check:
            print("（未加 --check：仅报告，退出码 0；CI 请用 --check）")
    if result["violations"] and args.check:
        return 1
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
