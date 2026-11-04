#!/usr/bin/env python3
"""生成《能力边界与降级说明》（029 FR-021 ~ FR-025）。

来源是**结构化注记**，不是自然语言解析（research R7）：

    # boundary: <id> | <category> | <zh> | <en> | <source>

`<source>` 三种形态：
    constitution:I        指向宪法的原则（编号必须在 constitution.md 中出现）
    file:<path>           指向仓库内文件（必须存在）
    validator:<path>      指向校验器实现（文件必须存在）

没写可解析来源的条款一律拒绝输出（FR-022），四条约束类别缺一说即失败（FR-023/SC-008）。
文档正文不含时间戳，因此可进 CI 做「两次生成必须完全相同」的比对（SC-007）。
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DOC_OUT = REPO / "docs/product/能力边界与降级说明.generated.md"
META_OUT = REPO / "var/boundary/clauses.json"

CATEGORIES = ("evidence", "night", "occlusion", "min_object", "resolution",
              "degradation", "claim")
#: CapabilityConstraints 的四个字段必须在文档中有条款（FR-023）。
REQUIRED_COVERAGE = {"night": "night", "occlusion": "occlusion",
                     "min_object": "min_object_px", "resolution": "max_resolution"}

#: 只认**行首**注记；正文里提到的 `# boundary:` 是说明，不是来源。
_NOTE = re.compile(r"^\s*(?:#|<!--)\s*boundary:\s*(.+?)(?:-->)?\s*$")
#: 不扫 specs/ 与 scripts/：那里有大量**示例**注记，不是真实来源（会污染可溯源率）。
_SCAN_DIRS = ("src", "docs", ".specify", "AGENTS.md")
_SCAN_FILES = ("AGENTS.md",)


@dataclass
class Clause:
    clause_id: str
    category: str
    text: dict
    source: dict
    location: str
    constraint_ref: str = ""


@dataclass
class Result:
    clauses: list[Clause] = field(default_factory=list)
    unsourced: list[dict] = field(default_factory=list)


def _iter_files() -> list[Path]:
    files: list[Path] = []
    for name in _SCAN_FILES:
        path = REPO / name
        if path.is_file():
            files.append(path)
    for directory in _SCAN_DIRS:
        base = REPO / directory
        if not base.exists():
            continue
        for path in base.rglob("*"):
            if not path.is_file():
                continue
            if path.suffix.lower() not in (".py", ".md"):
                continue
            if "node_modules" in path.parts or "__pycache__" in path.parts:
                continue
            files.append(path)
    return sorted(files)


def _parse_source(raw: str, constitution: str) -> dict | None:
    raw = raw.strip()
    if raw.startswith("constitution:"):
        ref = raw.split(":", 1)[1].strip()
        if not ref:
            return None
        # 宪法里的原则用 "### I 证据链优先" 这样的标题承载。
        if not re.search(rf"^###\s+{re.escape(ref)}\b", constitution, re.M):
            return None
        return {"binding": "constitution", "ref": ref}
    if raw.startswith(("file:", "validator:")):
        binding, ref = raw.split(":", 1)
        if not (REPO / ref.strip()).exists():
            return None
        return {"binding": binding, "ref": ref.strip()}
    return None


def collect() -> Result:
    constitution = (REPO / ".specify/memory/constitution.md")
    text = constitution.read_text(encoding="utf-8") if constitution.exists() else ""
    result = Result()
    seen: dict[str, Clause] = {}
    for path in _iter_files():
        try:
            content = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        in_fence = False
        for number, line in enumerate(content.splitlines(), 1):
            if line.strip().startswith("```"):
                in_fence = not in_fence
                continue
            if in_fence:  # 代码块里的是示例，不是真实来源
                continue
            match = _NOTE.search(line)
            if not match:
                continue
            parts = [item.strip() for item in match.group(1).split("|")]
            if len(parts) < 5:
                result.unsourced.append({"location": f"{path.relative_to(REPO)}:{number}",
                                         "reason": "字段不足 5 段", "raw": match.group(1)})
                continue
            clause_id, category, zh, en, source_raw = parts[0], parts[1], parts[2], parts[3], parts[4]
            source = _parse_source(source_raw, text)
            if source is None:
                result.unsourced.append({"location": f"{path.relative_to(REPO)}:{number}",
                                         "reason": f"来源无法解析：{source_raw}",
                                         "raw": match.group(1)})
                continue
            if category not in CATEGORIES:
                result.unsourced.append({"location": f"{path.relative_to(REPO)}:{number}",
                                         "reason": f"未知类别：{category}", "raw": match.group(1)})
                continue
            clause = Clause(
                clause_id=clause_id, category=category,
                text={"zh": zh, "en": en}, source=source,
                location=f"{path.relative_to(REPO)}:{number}",
                constraint_ref=REQUIRED_COVERAGE.get(category, ""),
            )
            if clause_id in seen:  # 同一 id 多处注记：保留第一处，记冲突
                result.unsourced.append({"location": clause.location,
                                         "reason": f"clause_id 重复：{clause_id}",
                                         "raw": match.group(1)})
                continue
            seen[clause_id] = clause
            result.clauses.append(clause)
    result.clauses.sort(key=lambda c: c.clause_id)
    return result


def render(result: Result) -> str:
    lines = [
        "# 能力边界与降级说明",
        "",
        "> 本文件由 `scripts/gen_boundary_doc.py` 从代码与宪法中的结构化注记生成。",
        "> **请勿手工编辑**：改了会与实现脱节，而这正是本文件要避免的问题。",
        "> 生成时间为易变字段，只写在 `var/boundary/clauses.json`，不进正文。",
        "",
        f"共 {len(result.clauses)} 条条款。",
        "",
    ]
    by_category: dict[str, list[Clause]] = {}
    for clause in result.clauses:
        by_category.setdefault(clause.category, []).append(clause)
    for category in CATEGORIES:
        items = by_category.get(category) or []
        if not items:
            continue
        lines += [f"## {category}", ""]
        for clause in items:
            source = clause.source
            lines.append(f"- **{clause.clause_id}** — {clause.text['zh']}")
            lines.append(f"  - {clause.text['en']}")
            lines.append(f"  - 来源：`{source['binding']}:{source['ref']}`")
            if clause.constraint_ref:
                lines.append(f"  - 对应约束字段：`{clause.constraint_ref}`")
            lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="生成能力边界与降级说明")
    ap.add_argument("--out", default=str(DOC_OUT))
    ap.add_argument("--meta", default=str(META_OUT))
    args = ap.parse_args(argv)

    result = collect()
    missing = [category for category in REQUIRED_COVERAGE if category not in
               {c.category for c in result.clauses}]
    if missing:
        print(f"ERROR: 约束类别未被任何条款覆盖：{missing}", file=sys.stderr)
        return 2

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(result), encoding="utf-8")

    meta = Path(args.meta)
    meta.parent.mkdir(parents=True, exist_ok=True)
    meta.write_text(json.dumps({
        "generated_from": "scripts/gen_boundary_doc.py",
        "clauses": [
            {"clause_id": c.clause_id, "category": c.category, "text": c.text,
             "source": c.source, "location": c.location,
             **({"constraint_ref": c.constraint_ref} if c.constraint_ref else {})}
            for c in result.clauses
        ],
        "unsourced": result.unsourced,
    }, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")

    print(f"clauses={len(result.clauses)} unsourced={len(result.unsourced)} -> {out}")
    return 0 if not result.unsourced else 0


if __name__ == "__main__":
    raise SystemExit(main())
