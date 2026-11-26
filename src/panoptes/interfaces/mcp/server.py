"""MCP（Model Context Protocol）最小服务端（011 FR-052/087）。

传输：HTTP POST JSON-RPC 2.0（由 `platform.agent_api` 挂载）。工具清单固定版本与
哈希；调用前做 allowlist + inputSchema 校验；写工具只返回提案与一次性确认令牌，
**不在 tools/call 里直接产生副作用**。缺少 interop 依赖不影响本实现——它只用标准库。
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Callable

import jsonschema

from ...capabilities.registry import build_registry
from ...evidence import store as evidence_store
from ...packs import loader as pack_loader
from ...platform import actions, repo

PROTOCOL_VERSION = "2024-11-05"
SERVER_NAME = "panoptes-mcp"
SERVER_VERSION = "1.0.0"


def _schema(properties: dict, required: list[str] | None = None) -> dict:
    return {
        "type": "object",
        "properties": properties,
        "required": required or [],
        "additionalProperties": False,
    }


def _tool(name: str, description: str, input_schema: dict, *, write: bool = False,
          version: str = "1.0.0") -> dict:
    material = json.dumps({"name": name, "description": description,
                           "inputSchema": input_schema, "version": version},
                          sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return {
        "name": name,
        "description": description,
        "inputSchema": input_schema,
        "version": version,
        "hash": "sha256:" + hashlib.sha256(material.encode("utf-8")).hexdigest(),
        "write": write,
    }


def tool_specs() -> dict[str, dict]:
    specs = [
        _tool("search_videos", "Search the caller's indexed videos/events/reports.",
              _schema({
                  "query": {"type": "string"},
                  "video_ids": {"type": "array", "items": {"type": "string"}},
                  "task_ids": {"type": "array", "items": {"type": "string"}},
                  "modality": {"type": "string", "enum": ["text", "image", "video"]},
                  "image_base64": {"type": "string"},
                  "top_k": {"type": "integer", "minimum": 1, "maximum": 100},
              }, ["query"])),
        _tool("get_video", "Return metadata for one video owned by the caller.",
              _schema({"video_id": {"type": "string"}}, ["video_id"])),
        _tool("get_task", "Return task lifecycle facts (status/mode/cost).",
              _schema({"task_id": {"type": "string"}}, ["task_id"])),
        _tool("get_report", "Return an existing report's Markdown text and limitations.",
              _schema({"task_id": {"type": "string"}, "lang": {"type": "string", "enum": ["zh", "en"]}},
                      ["task_id"])),
        _tool("get_evidence", "Return one Observation or list Observations for a run/task/video.",
              _schema({"observation_id": {"type": "string"}, "run_id": {"type": "string"},
                       "task_id": {"type": "string"}, "video_id": {"type": "string"}})),
        _tool("get_claims", "Return Claim records with state and citations.",
              _schema({"run_id": {"type": "string"}, "task_id": {"type": "string"},
                       "state": {"type": "string"}})),
        _tool("get_capabilities", "Return the live capability registry (quality may be unknown).",
              _schema({})),
        _tool("list_packs", "List domain packs with versions and maturity.", _schema({})),
        _tool("start_analysis", "Propose a scan/analyze task. Returns confirmation_required; "
              "the caller must confirm with the one-time token.",
              _schema({"video_id": {"type": "string"}, "mode": {"type": "string", "enum": ["scan", "analyze"]},
                       "concern": {"type": "string"}, "pack": {"type": "string"}},
                      ["video_id"]), write=True),
        _tool("confirm_analysis", "Confirm a previously proposed analysis with its one-time token.",
              _schema({"request_id": {"type": "string"}, "token": {"type": "string"}},
                      ["request_id", "token"]), write=True),
    ]
    return {spec["name"]: spec for spec in specs}


TOOLS = tool_specs()


def _allowlist(settings) -> set[str]:
    raw = str(getattr(settings, "mcp_tool_allowlist", "") or "")
    names = {item.strip() for item in raw.split(",") if item.strip()}
    return names or set(TOOLS)


def _error(request_id: Any, code: int, message: str, data: dict | None = None) -> dict:
    error: dict[str, Any] = {"code": code, "message": message}
    if data:
        error["data"] = data
    return {"jsonrpc": "2.0", "id": request_id, "error": error}


def _result(request_id: Any, payload: dict) -> dict:
    return {"jsonrpc": "2.0", "id": request_id, "result": payload}


def _content(payload: dict) -> dict:
    return {"content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, default=str)}],
            "isError": False}


def _task_public(task: dict) -> dict:
    return {key: task.get(key) for key in (
        "id", "video_id", "mode", "pack", "status", "error", "calls",
        "input_tokens", "output_tokens", "created_at", "started_at", "ended_at")}


def _call_tool(name: str, args: dict, *, db, settings, principal, submit_task=None) -> dict:
    tenant_id, user_id = principal.tenant_id, principal.user_id
    if name == "search_videos":
        from ...agent import search_tools

        result = search_tools.search(
            db, settings, tenant_id=tenant_id, user_id=user_id, lang="zh",
            query=str(args.get("query") or ""),
            modality=str(args.get("modality") or "text"),
            image_base64=str(args.get("image_base64") or ""),
            video_ids=[str(v) for v in args.get("video_ids") or []],
            task_ids=[str(v) for v in args.get("task_ids") or []],
            top_k=int(args.get("top_k") or 10))
        return search_tools.search_payload(result)
    if name == "get_video":
        video = repo.get_video(db, tenant_id, str(args.get("video_id") or ""), user_id)
        if not video:
            raise LookupError("video not found")
        return {key: video.get(key) for key in (
            "id", "name", "duration_s", "fps", "width", "height", "created_at",
            "camera_id", "site_id", "capture_time", "timezone")}
    if name == "get_task":
        task = repo.get_task(db, tenant_id, str(args.get("task_id") or ""), user_id)
        if not task:
            raise LookupError("task not found")
        return _task_public(task)
    if name == "get_report":
        task = repo.get_task(db, tenant_id, str(args.get("task_id") or ""), user_id)
        if not task:
            raise LookupError("task not found")
        run_dir = Path(str(task.get("run_dir") or ""))
        lang = str(args.get("lang") or "zh")
        for candidate in (run_dir / f"report.{lang}.md", run_dir / "report.md"):
            if candidate.is_file():
                return {"task_id": task["id"], "report": candidate.read_text(
                    encoding="utf-8", errors="replace")[:20000]}
        raise LookupError("report not found")
    if name == "get_evidence":
        if args.get("observation_id"):
            obs = evidence_store.get_observation(
                db, tenant_id, user_id, str(args["observation_id"]))
            if not obs:
                raise LookupError("observation not found")
            return {"observation": obs}
        return {"observations": evidence_store.list_observations(
            db, tenant_id, user_id, run_id=str(args.get("run_id") or ""),
            task_id=str(args.get("task_id") or ""), video_id=str(args.get("video_id") or ""))}
    if name == "get_claims":
        return {"claims": evidence_store.list_claims(
            db, tenant_id, user_id, run_id=str(args.get("run_id") or ""),
            task_id=str(args.get("task_id") or ""), state=str(args.get("state") or ""))}
    if name == "get_capabilities":
        from ...agent.core import _resolve_model, _snapshot

        resolved, _err = _resolve_model(db, settings, None, user_id=user_id, lang="zh")
        registry = build_registry(settings, model=_snapshot(resolved), db=db, tenant_id=tenant_id)
        return registry.capabilities_payload(
            deployment=str(getattr(settings, "deployment_profile", "on_prem")))
    if name == "list_packs":
        return {"packs": pack_loader.pack_catalog(db, tenant_id=tenant_id)}
    if name == "start_analysis":
        video_id = str(args.get("video_id") or "")
        if not repo.get_video(db, tenant_id, video_id, user_id):
            raise LookupError("video not found")
        proposal = actions.propose(
            db, tenant_id=tenant_id, user_id=user_id, action="start_analysis",
            payload={"video_id": video_id, "mode": str(args.get("mode") or "scan"),
                     "concern": str(args.get("concern") or "")[:2000],
                     "pack": str(args.get("pack") or "traffic")})
        return {**proposal, "status": "confirmation_required",
                "message": "Confirm with confirm_analysis using the one-time token."}
    if name == "confirm_analysis":
        data, payload = actions.verify(
            db, tenant_id=tenant_id, user_id=user_id,
            request_id=str(args.get("request_id") or ""),
            token=str(args.get("token") or ""))
        if submit_task is None:
            return {"status": "verified", "request_id": data["request_id"], "payload": payload,
                    "note": "The REST/Web adapter executes the verified action."}
        task, _video, meta = submit_task(principal, payload)
        result = {"task": _task_public(task), "meta": meta}
        actions.mark_executed(db, data["request_id"], result)
        return {"status": "executed", "request_id": data["request_id"], **result}
    raise LookupError(f"unknown tool {name}")


def dispatch(*, request: dict, db, settings, principal,
             submit_task: Callable | None = None) -> dict | None:
    request_id = request.get("id")
    if request.get("jsonrpc") != "2.0":
        return _error(request_id, -32600, "invalid request")
    method = str(request.get("method") or "")
    params = request.get("params") if isinstance(request.get("params"), dict) else {}
    if method == "initialize":
        return _result(request_id, {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {"listChanged": False},
                             "resources": {"subscribe": False, "listChanged": False},
                             "prompts": {"listChanged": False}},
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
        })
    if method == "notifications/initialized":
        return None
    if method == "tools/list":
        allowed = _allowlist(settings)
        return _result(request_id, {"tools": [
            {**spec, "write": spec["write"]}
            for name, spec in sorted(TOOLS.items()) if name in allowed
        ]})
    if method == "tools/call":
        name = str(params.get("name") or "")
        if name not in TOOLS:
            return _error(request_id, -32601, f"unknown tool: {name}")
        if name not in _allowlist(settings):
            return _error(request_id, -32003, f"tool not allowed: {name}")
        expected_hash = str(params.get("expected_hash") or "")
        if expected_hash and expected_hash != TOOLS[name]["hash"]:
            return _error(request_id, -32004, "tool hash mismatch (possible rug pull)")
        args = params.get("arguments") if isinstance(params.get("arguments"), dict) else {}
        try:
            jsonschema.validate(args, TOOLS[name]["inputSchema"])
        except jsonschema.ValidationError as exc:
            return _error(request_id, -32602, "invalid arguments",
                          {"path": list(exc.absolute_path)})
        try:
            payload = _call_tool(name, args, db=db, settings=settings, principal=principal,
                                 submit_task=submit_task)
        except LookupError as exc:
            return _result(request_id, {"content": [{"type": "text", "text": str(exc)}],
                                        "isError": True})
        except Exception as exc:  # noqa: BLE001 - 工具失败要如实返回，不伪造结果
            return _result(request_id, {"content": [{"type": "text", "text": type(exc).__name__}],
                                        "isError": True})
        return _result(request_id, _content(payload))
    if method == "resources/list":
        packs = pack_loader.pack_catalog(db, tenant_id=principal.tenant_id)
        resources = [{
            "uri": f"panoptes://packs/{pack['pack_id']}",
            "name": f"{pack['pack_id']}@{pack['version']}",
            "mimeType": "application/json",
        } for pack in packs]
        return _result(request_id, {"resources": resources})
    if method == "prompts/list":
        prompts = []
        for pack_id in pack_loader.available():
            manifest = pack_loader.load(pack_id)
            for key, version in manifest.prompts.items():
                prompts.append({
                    "name": f"{pack_id}.{key}",
                    "title": f"{pack_id} {key}",
                    "description": f"Prompt reference {version} (content is not exposed over MCP).",
                })
        return _result(request_id, {"prompts": prompts})
    return _error(request_id, -32601, f"method not found: {method}")
