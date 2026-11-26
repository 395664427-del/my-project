"""场景 skill（T157 / FR-090/091/115）：声明式的"怎么做"，不是新的执行分支。

形态对齐 Claude Code / DSH 的 skill：

```text
skills/<name>/
  manifest.json      # when_to_use / tools / steps / deliverables / 版本
  SKILL.md           # 步骤与判据（按需加载）
  report_template.md # 可选：报告骨架
```

四条纪律：

1. **声明式**：skill 只能引用已注册工具（`harness.specs.TOOL_SPECS` ∪ 原语 ∪ 平台生产工具），
   不能声明新工具、不能写 Python、不能改分发；
2. **按需加载**：系统提示里只放"名字 + 一句话适用场景"；命中 `when_to_use` 才加载
   `SKILL.md` 正文，且有长度上限与裁剪声明（FR-093）；
3. **版本可追溯**：每次注入都带 `name@version`，回答/轨迹可引用（FR-091）；
4. **坏文件不静默**：manifest 非法 → 该 skill 不加载，原因写进目录接口，不假装可用。
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping

#: `SKILL.md` 正文注入上限（字符）；超出即裁剪并声明（FR-093）。
MAX_BODY_CHARS = 1500
#: 系统提示里"可用 skill"清单的上限条数（防止技能膨胀挤掉规则）。
MAX_LISTED = 12
#: manifest 版本格式（semver 的宽松形式）。
VERSION_RE = re.compile(r"^\d+\.\d+(\.\d+)?([-.+][A-Za-z0-9.-]+)?$")
#: skill 名（目录名）格式：小写字母/数字/连字符，避免路径穿越。
NAME_RE = re.compile(r"^[a-z][a-z0-9_-]{1,40}$")

#: 未注册工具名（skill 声明了但平台没有）→ 拒绝加载。
_CACHE: dict[str, tuple[int, tuple[list["Skill"], list[dict[str, Any]]]]] = {}


def repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def default_root() -> Path:
    """`PANOPTES_SKILLS_DIR` > 仓库根 `skills/`。"""
    return Path(os.environ.get("PANOPTES_SKILLS_DIR") or (repo_root() / "skills"))


@dataclass
class Skill:
    name: str
    version: str
    title: dict[str, str]
    when_to_use: dict[str, list[str]]
    tools: list[str]
    steps: list[dict[str, Any]]
    deliverables: list[str]
    body: str
    report_template: str = ""
    eval_ref: str = ""
    path: str = ""

    @property
    def ref(self) -> str:
        return f"{self.name}@{self.version}"

    def matches(self, question: str) -> bool:
        text = str(question or "").lower()
        if not text:
            return False
        terms: list[str] = []
        for lang_terms in (self.when_to_use or {}).values():
            terms.extend(str(term) for term in (lang_terms or []))
        return any(term and term.lower() in text for term in terms)

    def summary(self, lang: str = "zh") -> dict[str, Any]:
        zh = str(lang).lower() != "en"
        return {"name": self.name, "version": self.version,
                "title": self.title.get("zh" if zh else "en", ""),
                "when_to_use": list(self.when_to_use.get("zh" if zh else "en") or []),
                "tools": list(self.tools), "deliverables": list(self.deliverables)}


def _fail(name: str, reason: str, detail: str) -> dict[str, Any]:
    return {"name": name, "ok": False, "reason": reason, "detail": detail[:300]}


def _text_map(raw: Any, *, field_name: str) -> dict[str, str]:
    if not isinstance(raw, Mapping):
        raise ValueError(f"{field_name} 必须是对象")
    out = {}
    for lang in ("zh", "en"):
        value = str(raw.get(lang) or "").strip()
        if not value:
            raise ValueError(f"{field_name}.{lang} 必填")
        out[lang] = value
    return out


def _term_list(raw: Any, *, field_name: str) -> dict[str, list[str]]:
    if not isinstance(raw, Mapping):
        raise ValueError(f"{field_name} 必须是对象")
    out: dict[str, list[str]] = {}
    for lang in ("zh", "en"):
        values = raw.get(lang)
        if not isinstance(values, list) or not values:
            raise ValueError(f"{field_name}.{lang} 必须是非空数组")
        terms = [str(item).strip() for item in values if str(item).strip()]
        if not terms:
            raise ValueError(f"{field_name}.{lang} 必须是非空数组")
        out[lang] = terms
    return out


def load_skill(directory: Path, *, known_tools: Iterable[str] | None = None
               ) -> tuple[Skill | None, dict[str, Any] | None]:
    """加载单个 skill 目录；返回 `(skill, error)`，二者恰有一个非空。"""
    name = directory.name
    manifest_path = directory / "manifest.json"
    body_path = directory / "SKILL.md"
    if not NAME_RE.match(name):
        return None, _fail(name, "name_invalid", "目录名必须是 [a-z0-9-]，且以字母开头")
    if not manifest_path.is_file():
        return None, _fail(name, "manifest_missing", "缺少 manifest.json")
    if not body_path.is_file():
        return None, _fail(name, "body_missing", "缺少 SKILL.md")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return None, _fail(name, "manifest_unreadable", f"{type(exc).__name__}: {exc}")
    if not isinstance(manifest, Mapping):
        return None, _fail(name, "manifest_invalid", "manifest 必须是对象")
    try:
        version = str(manifest.get("version") or "").strip()
        if not VERSION_RE.match(version):
            raise ValueError("version 必须是 semver（如 1.0.0）")
        if str(manifest.get("name") or name) != name:
            raise ValueError("manifest.name 必须与目录名一致")
        title = _text_map(manifest.get("title"), field_name="title")
        when = _term_list(manifest.get("when_to_use"), field_name="when_to_use")
        tools = [str(item).strip() for item in (manifest.get("tools") or []) if str(item).strip()]
        if not tools:
            raise ValueError("tools 必须至少列出一个已注册工具")
        if known_tools is not None:
            unknown = [tool for tool in tools if tool not in set(known_tools)]
            if unknown:
                raise ValueError(f"声明了未注册工具：{unknown}")
        steps = manifest.get("steps") or []
        if not isinstance(steps, list) or not steps:
            raise ValueError("steps 必须是非空数组")
        for index, step in enumerate(steps, start=1):
            if not isinstance(step, Mapping):
                raise ValueError(f"steps[{index}] 必须是对象")
            tool = str(step.get("tool") or "").strip()
            if tool and tool not in tools:
                raise ValueError(f"steps[{index}].tool={tool!r} 未在 tools 中声明")
            _text_map({"zh": step.get("zh"), "en": step.get("en")}, field_name=f"steps[{index}]")
        deliverables = [str(item) for item in (manifest.get("deliverables") or [])
                        if str(item).strip()]
        if not deliverables:
            raise ValueError("deliverables 必须至少列出一项")
        body = body_path.read_text(encoding="utf-8").strip()
        if not body:
            raise ValueError("SKILL.md 不能为空")
    except (OSError, ValueError) as exc:
        return None, _fail(name, "manifest_invalid", f"{type(exc).__name__}: {exc}")
    template = str(manifest.get("report_template") or "").strip()
    if template:
        candidate = directory / template
        if not candidate.is_file():
            return None, _fail(name, "template_missing", f"report_template 不存在：{template}")
    return Skill(
        name=name, version=version, title=title, when_to_use=when, tools=tools,
        steps=[dict(step) for step in steps], deliverables=deliverables, body=body,
        report_template=template, eval_ref=str(manifest.get("eval_ref") or ""),
        path=str(directory),
    ), None


def load_skills(root: str | Path | None = None, *,
                known_tools: Iterable[str] | None = None
                ) -> tuple[list[Skill], list[dict[str, Any]]]:
    """加载目录下全部 skill（按名字排序）；坏目录返回错误清单，不抛出。"""
    base = Path(root) if root is not None else default_root()
    if not base.is_dir():
        return [], []
    key = str(base.resolve())
    try:
        stamp = base.stat().st_mtime_ns
    except OSError:
        return [], []
    cached = _CACHE.get(key)
    if cached and cached[0] == stamp and known_tools is None:
        skills, errors = cached[1]
        return list(skills), [dict(item) for item in errors]
    skills: list[Skill] = []
    errors: list[dict[str, Any]] = []
    for directory in sorted(base.iterdir()):
        if not directory.is_dir() or directory.name.startswith("."):
            continue
        skill, error = load_skill(directory, known_tools=known_tools)
        if skill is not None:
            skills.append(skill)
        if error is not None:
            errors.append(error)
    if known_tools is None:
        _CACHE[key] = (stamp, (list(skills), [dict(item) for item in errors]))
    return skills, errors


def known_tool_names() -> set[str]:
    """平台已注册的工具名（skill 只能引用这些）。"""
    from .harness.specs import ROLE_TOOLS, TOOL_SPECS
    from .tools import PRIMITIVES

    names = set(TOOL_SPECS)
    for group in ROLE_TOOLS.values():
        names.update(group)
    names.update(PRIMITIVES)
    return names


def match(question: str, root: str | Path | None = None) -> list[Skill]:
    """按 `when_to_use` 词面匹配（确定性、不调模型）；返回按名字排序的命中。"""
    skills, _errors = load_skills(root, known_tools=known_tool_names())
    return [skill for skill in skills if skill.matches(question)]


def render_block(skill: Skill, lang: str = "zh", *, max_chars: int = MAX_BODY_CHARS
                 ) -> dict[str, Any]:
    """把命中的 skill 渲染成一段提示词（含版本、步骤、交付物）；超长裁剪并声明。"""
    zh = str(lang).lower() != "en"
    title = skill.title.get("zh" if zh else "en", "")
    lines = [f"[skill] {skill.ref} — {title}"]
    for index, step in enumerate(skill.steps, start=1):
        text = str(step.get("zh" if zh else "en") or "").strip()
        tool = str(step.get("tool") or "").strip()
        suffix = f"（tool: {tool}）" if tool else ""
        lines.append(f"{index}. {text}{suffix}")
    lines.append(("交付物：" if zh else "Deliverables: ") + ", ".join(skill.deliverables))
    if skill.report_template:
        lines.append(("报告骨架：" if zh else "Report template: ") + skill.report_template)
    body = skill.body.strip()
    text = "\n".join(lines) + "\n\n" + body
    truncated = len(text) > max_chars
    if truncated:
        text = text[:max_chars].rstrip() + ("\n…（skill 正文已裁剪）" if zh
                                            else "\n…(skill body truncated)")
    return {"text": text, "truncated": truncated, "ref": skill.ref,
            "tools": list(skill.tools)}


def prompt_section(question: str, lang: str = "zh", *, root: str | Path | None = None
                   ) -> dict[str, Any]:
    """系统提示片段：先是可用 skill 清单（短），命中时再附完整步骤。

    返回 `{text, used:[ref], available:[name], truncated}`；供运行时追加到 system prompt。
    """
    zh = str(lang).lower() != "en"
    skills, errors = load_skills(root, known_tools=known_tool_names())
    if not skills:
        return {"text": "", "used": [], "available": [],
                "errors": errors, "truncated": False}
    listed = skills[:MAX_LISTED]
    if zh:
        lines = [
            "可用场景 skill（仅作当前对话内部步骤与判据参考，不是独立场景包或后台流程，严禁向用户建议发起 skill 名称）："
        ]
    else:
        lines = [
            "Available scenario skills (internal step/criteria guidance only, NOT standalone packs or background pipelines; never ask the user to launch a skill by name):"
        ]
    for skill in listed:
        title = skill.title.get("zh" if zh else "en", "")
        when = "、".join(skill.when_to_use.get("zh" if zh else "en", [])[:4])
        lines.append(f"- {skill.name}@{skill.version}：{title}（适用：{when}）")
    used = [skill for skill in skills if skill.matches(question)]
    blocks = []
    truncated = False
    for skill in used[:2]:
        block = render_block(skill, lang)
        blocks.append(block["text"])
        truncated = truncated or bool(block["truncated"])
    if blocks:
        lines.append("")
        lines.append("本轮命中的 skill：" if zh else "Skills matched this turn:")
        lines.extend(blocks)
    return {"text": "\n".join(lines), "used": [skill.ref for skill in used],
            "available": [skill.name for skill in skills], "errors": errors,
            "truncated": truncated}


def catalog(root: str | Path | None = None, lang: str = "zh") -> dict[str, Any]:
    """`/api/agent/status` 用的技能目录（含坏文件原因，不静默）。"""
    skills, errors = load_skills(root, known_tools=known_tool_names())
    return {"skills": [skill.summary(lang) for skill in skills],
            "count": len(skills), "errors": errors}


__all__ = [
    "MAX_BODY_CHARS",
    "MAX_LISTED",
    "Skill",
    "catalog",
    "default_root",
    "known_tool_names",
    "load_skill",
    "load_skills",
    "match",
    "prompt_section",
    "render_block",
]
