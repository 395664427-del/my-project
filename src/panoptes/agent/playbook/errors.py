"""Playbook 校验/发布的统一问题结构（030 FR-017）。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

Severity = Literal["error", "warning"]


@dataclass(frozen=True)
class Issue:
    code: str
    severity: Severity
    zh: str
    en: str
    node_id: str = ""
    port: str = ""
    fix_hint: str = ""

    def as_dict(self) -> dict[str, str]:
        return {
            "code": self.code,
            "severity": self.severity,
            "zh": self.zh,
            "en": self.en,
            "node_id": self.node_id,
            "port": self.port,
            "fix_hint": self.fix_hint,
        }


def has_errors(issues: list[Issue]) -> bool:
    return any(issue.severity == "error" for issue in issues)
