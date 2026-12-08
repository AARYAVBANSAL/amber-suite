"""MCP plumbing shared by every specialist server."""
from __future__ import annotations

import traceback
from typing import Any, Callable

from ..core.schemas import Envelope, Handoff

try:  # mcp >= 2
    from mcp.server.mcpserver import MCPServer as _Server
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as _Server


def safe(specialist: str, fn: Callable[[], Envelope]) -> dict[str, Any]:
    """Never raise to the calling agent: return a structured error that demands a human."""
    try:
        return fn().model_dump(mode="json")
    except Exception as e:  # noqa: BLE001 - boundary: convert to a structured failure
        return Envelope(specialist=specialist, status="error", confidence=0.0,
                        handoff=Handoff(required=True, reasons=[f"{type(e).__name__}: {e}"]),
                        warnings=[traceback.format_exc(limit=3)]).model_dump(mode="json")


def new_server(name: str, instructions: str):
    return _Server(name, instructions=instructions)
