#!/usr/bin/env python3
"""Suite specification for the reusable probe harness.

A suite is a plain JSON document (no YAML dependency) that pins everything that
must stay fixed for two batches to be comparable: platform endpoint, protocol
(effort / mode / async / timeout), video identity, prompt text and the matrix of
cases x languages.  `probe init` can draft one from a directory of videos.

Schema `probe-suite/1`:

    {
      "schema": "probe-suite/1",
      "name": "hard-6x2",
      "requirements": "free text: what this batch is supposed to verify",
      "platform": {
        "base_url": "http://127.0.0.1:18898",
        "token_file": "/tmp/jamespang.token",       # optional
        "token_env": "PANOPTES_SESSION_TOKEN",      # optional
        "client_header": "web"
      },
      "protocol": {
        "effort": "high", "mode": "auto", "langs": ["zh", "en"],
        "respond_async": true, "timeout_s": 2400, "poll_s": 5
      },
      "dataset": {"dir": "clips/", "ingest": false},
      "prompts_dir": "suites/hard-6x2/prompts",
      "out_dir": "var/probe/hard-6x2",
      "cases": [
        {"id": "basketball", "scenario": "basketball",
         "video_id": "v_cb69d0425c9d8827", "video": "basketball_frontrow.mp4",
         "prompts": {"zh": "zh_basketball.txt", "en": "en_basketball.txt"},
         "expect": {"lead_conclusion": true, "min_chars": 600}}
      ]
    }

Prompt values are resolved relative to `prompts_dir` when the value names an
existing file, otherwise treated as inline prompt text.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SCHEMA = "probe-suite/1"


class SuiteError(Exception):
    """Invalid or unusable suite document."""


def _as_str(value: Any, default: str = "") -> str:
    return str(value) if value is not None else default


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


@dataclass
class Platform:
    base_url: str = "http://127.0.0.1:18898"
    token_file: str = ""
    token_env: str = "PANOPTES_SESSION_TOKEN"
    username: str = ""
    password_env: str = "PANOPTES_PASSWORD"
    client_header: str = "web"
    db_path: str = ""

    @classmethod
    def from_dict(cls, raw: dict | None) -> "Platform":
        raw = raw or {}
        return cls(
            base_url=_as_str(raw.get("base_url"), "http://127.0.0.1:18898").rstrip("/"),
            token_file=_as_str(raw.get("token_file")),
            token_env=_as_str(raw.get("token_env"), "PANOPTES_SESSION_TOKEN"),
            username=_as_str(raw.get("username")),
            password_env=_as_str(raw.get("password_env"), "PANOPTES_PASSWORD"),
            client_header=_as_str(raw.get("client_header"), "web") or "web",
            db_path=_as_str(raw.get("db_path")),
        )

    def to_dict(self) -> dict:
        return {
            "base_url": self.base_url,
            "token_file": self.token_file,
            "token_env": self.token_env,
            "username": self.username,
            "password_env": self.password_env,
            "client_header": self.client_header,
            "db_path": self.db_path,
        }


@dataclass
class Protocol:
    effort: str = "high"
    mode: str = "auto"
    langs: list[str] = field(default_factory=lambda: ["zh", "en"])
    respond_async: bool = True
    timeout_s: int = 2400
    poll_s: int = 5
    max_concurrency: int = 1

    @classmethod
    def from_dict(cls, raw: dict | None) -> "Protocol":
        raw = raw or {}
        langs = [str(x).strip().lower() for x in (raw.get("langs") or ["zh", "en"])]
        bad = [x for x in langs if x not in ("zh", "en")]
        if bad:
            raise SuiteError(f"protocol.langs 只支持 zh / en，收到 {bad}")
        return cls(
            effort=_as_str(raw.get("effort"), "high"),
            mode=_as_str(raw.get("mode"), "auto"),
            langs=langs or ["zh", "en"],
            respond_async=bool(raw.get("respond_async", True)),
            timeout_s=int(raw.get("timeout_s") or 2400),
            poll_s=max(1, int(raw.get("poll_s") or 5)),
            max_concurrency=max(1, int(raw.get("max_concurrency") or 1)),
        )

    def to_dict(self) -> dict:
        return {
            "effort": self.effort,
            "mode": self.mode,
            "langs": list(self.langs),
            "respond_async": self.respond_async,
            "timeout_s": self.timeout_s,
            "poll_s": self.poll_s,
            "max_concurrency": self.max_concurrency,
        }


@dataclass
class Case:
    id: str
    scenario: str = ""
    video: str = ""
    video_id: str = ""
    video_ids: dict[str, str] = field(default_factory=dict)
    prompts: dict[str, str] = field(default_factory=dict)
    expect: dict[str, Any] = field(default_factory=dict)
    prompt_texts: dict[str, str] = field(default_factory=dict)
    prompt_hashes: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, raw: dict) -> "Case":
        cid = _as_str(raw.get("id")).strip()
        if not cid:
            raise SuiteError("case 缺少 id")
        prompts = {str(k): str(v) for k, v in (raw.get("prompts") or {}).items() if v}
        return cls(
            id=cid,
            scenario=_as_str(raw.get("scenario")),
            video=_as_str(raw.get("video")),
            video_id=_as_str(raw.get("video_id")),
            video_ids={str(k): str(v) for k, v in (raw.get("video_ids") or {}).items() if v},
            prompts=prompts,
            expect=dict(raw.get("expect") or {}),
        )

    def to_dict(self) -> dict:
        out = {
            "id": self.id,
            "scenario": self.scenario,
            "video": self.video,
            "video_id": self.video_id,
            "video_ids": dict(self.video_ids),
            "prompts": dict(self.prompts),
            "expect": dict(self.expect),
        }
        return {k: v for k, v in out.items() if v not in ("", {}, None)}


@dataclass
class CaseRun:
    """One concrete execution: case x language (or the single declared language)."""

    key: str
    case: Case
    lang: str
    prompt: str
    video_id: str

    @property
    def prompt_sha(self) -> str:
        return _sha(self.prompt)


@dataclass
class Suite:
    path: Path
    name: str
    platform: Platform
    protocol: Protocol
    cases: list[Case]
    requirements: str = ""
    dataset_dir: str = ""
    prompts_dir: str = ""
    out_dir: str = ""
    ingest: bool = False
    root: Path = field(default_factory=Path.cwd)

    # -- loading -----------------------------------------------------------
    @classmethod
    def load(cls, path: str | Path) -> "Suite":
        p = Path(path).resolve()
        if not p.exists():
            raise SuiteError(f"suite 不存在: {p}")
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise SuiteError(f"suite 不是合法 JSON: {exc}") from exc
        schema = str(raw.get("schema") or SCHEMA)
        if schema != SCHEMA:
            raise SuiteError(f"不支持的 suite schema: {schema}（期望 {SCHEMA}）")
        dataset = raw.get("dataset") or {}
        suite = cls(
            path=p,
            name=_as_str(raw.get("name"), p.stem),
            platform=Platform.from_dict(raw.get("platform")),
            protocol=Protocol.from_dict(raw.get("protocol")),
            cases=[Case.from_dict(c) for c in (raw.get("cases") or [])],
            requirements=_as_str(raw.get("requirements")),
            dataset_dir=_as_str(dataset.get("dir")),
            prompts_dir=_as_str(raw.get("prompts_dir")),
            out_dir=_as_str(raw.get("out_dir")),
            ingest=bool(dataset.get("ingest", False)),
            root=p.parent,
        )
        if not suite.cases:
            raise SuiteError("suite 没有任何 case")
        suite._resolve_prompts()
        suite._check_ids()
        return suite

    def _resolve_prompts(self) -> None:
        missing: list[str] = []
        for case in self.cases:
            case.prompt_texts = {}
            case.prompt_hashes = {}
            for lang in self.protocol.langs:
                value = case.prompts.get(lang, "")
                if not value:
                    missing.append(f"{case.id}:{lang} 未声明 prompt")
                    continue
                text = self._prompt_text(value)
                if not text.strip():
                    missing.append(f"{case.id}:{lang} prompt 为空")
                    continue
                case.prompt_texts[lang] = text.strip()
                case.prompt_hashes[lang] = _sha(text.strip())
        if missing:
            raise SuiteError("prompt 缺失/为空：" + "; ".join(missing))

    def _prompt_text(self, value: str) -> str:
        if "\n" in value:
            return value
        bases = [self.path.parent]
        if self.prompts_dir:
            bases.append((self.path.parent / self.prompts_dir)
                         if not Path(self.prompts_dir).is_absolute() else Path(self.prompts_dir))
        for base in bases:
            candidate = (base / value)
            if candidate.is_file():
                return candidate.read_text(encoding="utf-8")
        # Single-line inline prompt (not a file anywhere we know).
        return value

    def _check_ids(self) -> None:
        seen: set[str] = set()
        for case in self.cases:
            if case.id in seen:
                raise SuiteError(f"case id 重复: {case.id}")
            seen.add(case.id)
            if not case.video_id and not case.video_ids and not case.video:
                raise SuiteError(f"case {case.id} 既没有 video_id 也没有 video 文件名")

    # -- expansion ---------------------------------------------------------
    def resolved_video_ids(self, sidecar: dict | None = None) -> dict[str, dict[str, str]]:
        """case_id -> {lang: video_id}; explicit ids win over the sidecar."""
        sidecar = sidecar or {}
        out: dict[str, dict[str, str]] = {}
        for case in self.cases:
            per_lang: dict[str, str] = {}
            for lang in self.protocol.langs:
                if case.video_ids.get(lang):
                    per_lang[lang] = case.video_ids[lang]
                elif case.video_id:
                    per_lang[lang] = case.video_id
            raw = sidecar.get(case.id)
            if isinstance(raw, dict):
                for lang, vid in raw.items():
                    per_lang.setdefault(str(lang), str(vid))
            elif raw:
                for lang in self.protocol.langs:
                    per_lang.setdefault(lang, str(raw))
            if per_lang:
                out[case.id] = per_lang
        return out

    def expand(self, case_ids: list[str] | None = None,
               langs: list[str] | None = None,
               video_ids: dict[str, dict[str, str]] | None = None) -> list[CaseRun]:
        picked_cases = set(case_ids or [])
        langs = [x for x in (langs or self.protocol.langs)]
        unknown = picked_cases - {c.id for c in self.cases}
        if unknown:
            raise SuiteError(f"未知 case: {', '.join(sorted(unknown))}")
        runs: list[CaseRun] = []
        for case in self.cases:
            if picked_cases and case.id not in picked_cases:
                continue
            per_lang = (video_ids or {}).get(case.id) or {}
            for lang in langs:
                text = case.prompt_texts.get(lang)
                if not text:
                    raise SuiteError(f"case {case.id} 缺少 {lang} prompt")
                vid = per_lang.get(lang) or case.video_ids.get(lang) or case.video_id
                if not vid:
                    raise SuiteError(
                        f"case {case.id}/{lang} 还没有平台 video_id；先跑 `probe resolve`")
                key = f"{case.id}_{lang}" if len(self.protocol.langs) > 1 else case.id
                runs.append(CaseRun(key=key, case=case, lang=lang, prompt=text, video_id=vid))
        if not runs:
            raise SuiteError("筛选后没有任何用例")
        return runs

    # -- serialisation -----------------------------------------------------
    def to_dict(self) -> dict:
        return {
            "schema": SCHEMA,
            "name": self.name,
            "requirements": self.requirements,
            "platform": self.platform.to_dict(),
            "protocol": self.protocol.to_dict(),
            "dataset": {"dir": self.dataset_dir, "ingest": self.ingest},
            "prompts_dir": self.prompts_dir,
            "out_dir": self.out_dir,
            "cases": [c.to_dict() for c in self.cases],
        }

    def save(self, path: str | Path) -> Path:
        p = Path(path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2) + "\n",
                     encoding="utf-8")
        return p

    def protocol_fingerprint(self, langs: list[str] | None = None) -> dict:
        """Everything that must match between two comparable batches."""
        return {
            "effort": self.protocol.effort,
            "mode": self.protocol.mode,
            "respond_async": self.protocol.respond_async,
            "langs": sorted(langs or self.protocol.langs),
            "cases": {c.id: {"video_id": c.video_id or c.video_ids,
                             "prompts": c.prompt_hashes}
                      for c in self.cases},
        }


def load_sidecar(suite: Suite) -> dict:
    """Resolved video ids live next to the suite, never inside it."""
    sidecar = suite.path.with_suffix(".resolved.json")
    if sidecar.is_file():
        try:
            return json.loads(sidecar.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {}
    return {}


def write_sidecar(suite: Suite, mapping: dict[str, Any]) -> Path:
    sidecar = suite.path.with_suffix(".resolved.json")
    sidecar.write_text(json.dumps(mapping, ensure_ascii=False, indent=2) + "\n",
                       encoding="utf-8")
    return sidecar
