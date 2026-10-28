#!/usr/bin/env python3
"""前端可访问性静态审计（011 FR-073 / T128）。

不是完整 WCAG 认证：只检查最容易回归的结构项（lang/viewport/图片 alt/按钮可读名/
表单标签）。`--strict` 时有发现即退出 1；默认只报告，便于先看基线。
"""

from __future__ import annotations

import argparse
import json
from html.parser import HTMLParser
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


class Audit(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.has_lang = False
        self.has_viewport = False
        self.images: list[dict] = []
        self.buttons: list[dict] = []
        self.inputs: list[dict] = []
        self._button_text = ""
        self._in_button = False

    def handle_starttag(self, tag: str, attrs) -> None:
        data = dict(attrs)
        if tag == "html" and data.get("lang"):
            self.has_lang = True
        if tag == "meta" and data.get("name") == "viewport":
            self.has_viewport = True
        if tag == "img":
            self.images.append({"src": data.get("src", ""), "alt": data.get("alt")})
        if tag == "button":
            self._in_button = True
            self._button_text = ""
            self.buttons.append({
                "text": "",
                "aria": data.get("aria-label", ""),
                "title": data.get("title", ""),
                "_el": self,
            })
        if tag == "input" and data.get("type") not in ("hidden", "submit", "button"):
            self.inputs.append({"name": data.get("name", ""),
                                "aria": data.get("aria-label", ""),
                                "placeholder": data.get("placeholder", "")})

    def handle_data(self, data: str) -> None:
        if self._in_button:
            self._button_text += data

    def handle_endtag(self, tag: str) -> None:
        if tag == "button" and self._in_button:
            if self.buttons:
                self.buttons[-1]["text"] = self._button_text.strip()
            self._in_button = False


def audit_file(path: Path) -> dict:
    parser = Audit()
    parser.feed(path.read_text(encoding="utf-8"))
    issues = []
    if not parser.has_lang:
        issues.append("missing html[lang]")
    if not parser.has_viewport:
        issues.append("missing viewport meta")
    for image in parser.images:
        if image["alt"] is None:
            issues.append(f"img without alt: {image['src'][:60]}")
    for button in parser.buttons:
        if not (button["text"] or button["aria"] or button["title"]):
            issues.append(f"button without accessible name: {button['text'][:30] or '(empty)'}")
    for item in parser.inputs:
        if not (item["aria"] or item["placeholder"]):
            issues.append(f"input without label/aria/placeholder: {item['name']}")
    return {"file": str(path.relative_to(REPO)), "issues": issues}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--strict", action="store_true")
    args = parser.parse_args(argv)
    results = [audit_file(path) for path in sorted((REPO / "web").glob("*.html"))]
    total = sum(len(item["issues"]) for item in results)
    print(json.dumps({"files": len(results), "issues": total, "results": results},
                     ensure_ascii=False, indent=2))
    return 1 if args.strict and total else 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
