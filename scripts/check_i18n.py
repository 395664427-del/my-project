#!/usr/bin/env python3
"""双语文案门禁（033 T109 / FR-100 / SC-011）。

**为什么**：`i18n.strings` 是平台唯一可见字符串来源，宪法 Principle IV 要求每个
可见字符串中英成对。人眼 review 会漏；这里把"枚举表里两列都非空"做成可执行门禁。

当前真实结构（2026-11-10 核对，**不是** `{key: {zh, en}}`）：

- `STRINGS: dict[str, tuple[str, str]]` —— 主表，`key -> (中文, English)`。
  本脚本也接受 `{"zh": ..., "en": ...}` 形态，便于将来迁移；
- 若干 `*_ZH: dict[str, str]` / `*_EN: dict[str, str]` 成对表（事件类型、严重度、
  场景类型、判据指引等）。这些同样是可见字符串，一并检查；
- `GUIDANCE_ZH` / `GUIDANCE_EN` 属于成对表，按同一规则检查。

判定：中/英任一缺失、或为空白字符串（`"   "` 也算缺失）即失败；结构不是
2-tuple / {zh,en} 的条目也算失败（`reason=unparsable`）。

用法：

    .venv/bin/python scripts/check_i18n.py              # 只报告
    .venv/bin/python scripts/check_i18n.py --check      # 有缺失退出 1（CI）
    .venv/bin/python scripts/check_i18n.py --check --allowlist .i18n-allowlist
    .venv/bin/python scripts/check_i18n.py --check --json

allowlist 文件每行一条规则，`#` 起注释；支持三种写法：

    report.legacy.key           # 任何表里的这个 key
    EVENT_TYPE:legacy           # 指定表 + key
    STRINGS:brand.name:en       # 指定表 + key + 语言

退出码：0 = 齐全（或只报告）；1 = `--check` 且有缺失；2 = 输入/加载错误。
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import re
import sys
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
DEFAULT_STRINGS = REPO / "src" / "panoptes" / "i18n" / "strings.py"
_TABLE_RE = re.compile(r"^[A-Z][A-Z0-9_]*_(ZH|EN)$")
_UNPARSABLE = object()


class I18nCheckError(RuntimeError):
    """输入/加载错误（不是"有缺失"）。"""


# ---------------------------------------------------------------------------
# 纯函数：结构解析与缺失判定（测试可直接调用）
# ---------------------------------------------------------------------------
def _pair_from_value(value: Any) -> tuple[Any, Any]:
    """把一个 STRINGS 值拆成 `(zh, en)`；不认识的形态返回哨兵。"""
    if isinstance(value, dict):
        return value.get("zh"), value.get("en")
    if isinstance(value, (tuple, list)) and len(value) == 2:
        return value[0], value[1]
    return _UNPARSABLE, _UNPARSABLE


def _problem(value: Any) -> str:
    """返回缺失原因；`""` 表示合格。"""
    if value is _UNPARSABLE:
        return "unparsable"
    if value is None:
        return "missing"
    if not isinstance(value, str) or not value.strip():
        return "empty"
    return ""


def _allowed(rules: set[str], table: str, key: str, lang: str) -> bool:
    return (
        f"{table}:{key}:{lang}" in rules
        or f"{table}:{key}" in rules
        or key in rules
    )


def _iter_paired_tables(module: Any):
    """枚举 `X_ZH` / `X_EN` 成对表；单边存在也 yield（另一边为 None）。"""
    names = {
        name
        for name in dir(module)
        if _TABLE_RE.match(name) and isinstance(getattr(module, name, None), dict)
    }
    for base in sorted({name.rsplit("_", 1)[0] for name in names}):
        yield base, getattr(module, f"{base}_ZH", None), getattr(module, f"{base}_EN", None)


def collect_missing(module: Any, allowlist: set[str] | None = None) -> tuple[list[dict[str, str]], dict[str, int]]:
    """枚举一个已加载的 strings 模块，返回 `(缺失条目, 统计)`。

    缺失条目形如 `{"table": "STRINGS", "key": "...", "lang": "en", "reason": "empty"}`。
    """
    rules = allowlist or set()
    missing: list[dict[str, str]] = []
    stats = {"strings_keys": 0, "paired_tables": 0, "paired_keys": 0, "pairs_checked": 0}

    table = getattr(module, "STRINGS", None)
    if not isinstance(table, dict):
        raise I18nCheckError("模块没有 STRINGS 字典（当前门禁要求它是唯一主表）")
    for key in sorted(table):
        stats["strings_keys"] += 1
        stats["pairs_checked"] += 2
        zh, en = _pair_from_value(table[key])
        for lang, value in (("zh", zh), ("en", en)):
            reason = _problem(value)
            if reason and not _allowed(rules, "STRINGS", key, lang):
                missing.append({"table": "STRINGS", "key": key, "lang": lang, "reason": reason})

    for base, zh_table, en_table in _iter_paired_tables(module):
        stats["paired_tables"] += 1
        keys = set(zh_table or {}) | set(en_table or {})
        stats["paired_keys"] += len(keys)
        stats["pairs_checked"] += 2 * len(keys)
        for key in sorted(keys):
            for lang, side in (("zh", zh_table), ("en", en_table)):
                if side is None:
                    reason = "table_missing"
                else:
                    reason = _problem(side.get(key))
                if reason and not _allowed(rules, base, key, lang):
                    missing.append({"table": base, "key": key, "lang": lang, "reason": reason})
    return missing, stats


def load_strings_module(path: str | Path) -> Any:
    """按文件路径加载字符串模块（默认就是仓库里的 `i18n/strings.py`）。"""
    target = Path(path)
    if not target.is_file():
        raise I18nCheckError(f"字符串模块不存在: {target}")
    src = REPO / "src"
    if src.is_dir() and str(src) not in sys.path:
        sys.path.insert(0, str(src))
    digest = hashlib.sha256(str(target.resolve()).encode("utf-8")).hexdigest()[:12]
    spec = importlib.util.spec_from_file_location(f"_panoptes_i18n_check_{digest}", target)
    if spec is None or spec.loader is None:
        raise I18nCheckError(f"无法为 {target} 建立 import spec")
    module = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(module)
    except Exception as exc:  # noqa: BLE001 - 加载失败必须报清楚
        raise I18nCheckError(f"加载 {target} 失败: {type(exc).__name__}: {exc}") from exc
    return module


def load_allowlist(path: str | Path) -> set[str]:
    target = Path(path)
    if not target.is_file():
        raise I18nCheckError(f"allowlist 不存在: {target}")
    rules: set[str] = set()
    for line in target.read_text(encoding="utf-8").splitlines():
        rule = line.split("#", 1)[0].strip()
        if rule:
            rules.add(rule)
    return rules


def _report_text(missing: list[dict[str, str]], stats: dict[str, int], checked: str) -> str:
    head = (
        f"i18n check: module={checked}; STRINGS={stats['strings_keys']} keys; "
        f"paired tables={stats['paired_tables']} ({stats['paired_keys']} keys); "
        f"pairs_checked={stats['pairs_checked']}; missing={len(missing)}"
    )
    lines = [head]
    for item in missing:
        lines.append(
            f"MISSING table={item['table']} key={item['key']} "
            f"lang={item['lang']} reason={item['reason']}"
        )
    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="check_i18n.py",
        description=(
            "校验 i18n/strings.py 的 STRINGS（key -> (zh, en)）与 *_ZH/*_EN 成对表，"
            "每个 key 必须有非空中文与英文。"
        ),
    )
    parser.add_argument("--strings", default=str(DEFAULT_STRINGS), help="字符串模块路径")
    parser.add_argument("--allowlist", default="", help="豁免清单文件（每行 key / table:key / table:key:lang）")
    parser.add_argument("--check", action="store_true", help="有缺失时退出 1（CI 门禁用）")
    parser.add_argument("--json", action="store_true", help="输出机器可读 JSON")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        allowlist = load_allowlist(args.allowlist) if args.allowlist else set()
        module = load_strings_module(args.strings)
        missing, stats = collect_missing(module, allowlist)
    except I18nCheckError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(
            {
                "ok": not missing,
                "module": str(Path(args.strings)),
                "stats": stats,
                "allowlist": sorted(allowlist),
                "missing": missing,
            },
            ensure_ascii=False,
            indent=2,
        ))
    else:
        print(_report_text(missing, stats, str(Path(args.strings))))
        if missing and not args.check:
            print("（未加 --check：仅报告，退出码 0；CI 请用 --check）")

    if missing and args.check:
        return 1
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
