"""能力对等矩阵（011 FR-053/SC-004）。

矩阵从**实际开关与路由**生成，不是愿望清单：MCP/A2A 默认关闭，就写 unavailable；
CLI 尚未实现的子命令也写 unavailable，并在 limitations 说明。
"""

from __future__ import annotations

OPERATIONS = [
    "submit_analysis",
    "get_status",
    "search",
    "get_evidence",
    "get_report",
    "list_capabilities",
    "list_packs",
    "confirm_plan",
]

_SURFACES = ("web", "cli", "rest", "mcp", "a2a")


def _row(surface: str, available: dict[str, bool], limitations: list[str],
         confirmation: str = "") -> dict:
    return {
        "interface": surface,
        "operations": [
            {"operation": op, "available": bool(available.get(op))}
            for op in OPERATIONS
        ],
        "limitations": limitations,
        "confirmation": confirmation,
        "version": "1",
    }


def parity_matrix(*, settings=None, surface: str = "rest") -> dict:
    mcp_on = bool(getattr(settings, "mcp_enabled", False))
    a2a_on = bool(getattr(settings, "a2a_enabled", False))
    rest_all = {op: True for op in OPERATIONS}
    web_ops = dict(rest_all)
    cli_ops = dict(rest_all)
    mcp_ops = {
        "submit_analysis": mcp_on, "get_status": mcp_on, "search": mcp_on,
        "get_evidence": mcp_on, "get_report": mcp_on, "list_capabilities": mcp_on,
        "list_packs": mcp_on,
        # MCP exposes action confirmation, not plan-token confirmation.
        "confirm_plan": False,
    }
    a2a_ops = {
        "submit_analysis": a2a_on, "get_status": a2a_on, "search": False,
        "get_evidence": False, "get_report": False, "list_capabilities": False,
        "list_packs": False, "confirm_plan": False,
    }
    rows = [
        _row("rest", rest_all,
             ["REST covers the same Agent Core; /api/v1 is an alias."],
             "write/expensive actions require a plan confirmation token"),
        _row("web", web_ops,
             ["Chat renders answer/plan/confirmation cards; reasoning workbench renders bookmarks, [REV] badges & RAW vs ENHANCED tags."],
             "plan confirmation card"),
        _row("cli", cli_ops,
             ["CLI agent commands call the same Agent Core; confirm records approval but does not submit a task."],
             "plan confirm command requires the printed token"),
        _row("mcp", mcp_ops,
             (["MCP is disabled (PANOPTES_MCP_ENABLED=0)."] if not mcp_on else
              ["Tools are allowlisted, version/hash-pinned and schema-validated; "
               "start_analysis returns confirmation_required and is not executed until confirm_analysis.",
               "059 neural darkroom stays GT-gated (unknown/not_evaluated) and MCP does not expose interactive bookmark/plan-token confirmation."]),
             "MCP write tools return confirmation_required"),
        _row("a2a", a2a_ops,
             (["A2A is disabled (PANOPTES_A2A_ENABLED=0)."] if not a2a_on else
              ["Agent Card and message/send + tasks/get/cancel are exposed; "
               "input-required is returned for confirmation.",
               "Search/evidence/report/capability listing are REST/CLI/MCP only in this version."]),
             "A2A input-required state"),
    ]
    return {
        "surfaces": list(_SURFACES),
        "operations": OPERATIONS,
        "matrix": rows,
        "requested_surface": surface,
        "note": {
            "zh": "未实现的能力在这里必须显示为不可用；不得用“部分支持”掩盖。",
            "en": "Unimplemented capabilities must be unavailable here; do not hide them behind 'partial'.",
        },
    }
