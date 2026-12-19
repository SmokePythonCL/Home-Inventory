"""Minimal MCP server over Streamable HTTP: stateless JSON-RPC 2.0, JSON responses only.

The same approach as the personal website: no sessions or SSE stream, which
the spec allows (a server may answer each POST with application/json).
"""

import inspect
import json
import logging
import sqlite3
from typing import Any, Optional

from pydantic import ValidationError as PydanticValidationError

from app.config import get_settings
from app.errors import DomainError
from app.mcp.tools import TOOLS, TOOLS_BY_NAME

logger = logging.getLogger(__name__)

SUPPORTED_PROTOCOL_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
INSTRUCTIONS = (
    "Inventario de un hogar en Chile: herramientas (asset) y consumibles (consumable) en ubicaciones "
    "jerárquicas (habitación → mueble → caja). Usa search_items antes de crear para no duplicar, y "
    "list_locations para obtener ids de ubicación. Precios en CLP y fechas YYYY-MM-DD."
)


def _error(id_: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": id_, "error": {"code": code, "message": message}}


def _tool_result(payload: Any, is_error: bool = False) -> dict[str, Any]:
    text = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False, default=str)
    result: dict[str, Any] = {"content": [{"type": "text", "text": text}], "isError": is_error}
    if isinstance(payload, dict) and not is_error:
        result["structuredContent"] = payload
    return result


async def _call_tool(db: sqlite3.Connection, principal: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
    tool = TOOLS_BY_NAME.get(str(params.get("name", "")))
    if not tool or tool.scope not in principal["scopes"]:
        return _tool_result(f"Herramienta no disponible: {params.get('name')}", is_error=True)
    raw_args = params.get("arguments") or {}
    if not isinstance(raw_args, dict):
        return _tool_result("arguments debe ser un objeto", is_error=True)
    try:
        args = tool.args.model_validate(raw_args)
        result = tool.handler(db, args, principal)
        if inspect.isawaitable(result):
            result = await result
    except PydanticValidationError as exc:
        return _tool_result(f"Argumentos inválidos: {exc.errors(include_url=False)}", is_error=True)
    except (DomainError, ValueError) as exc:
        return _tool_result(getattr(exc, "detail", None) or str(exc), is_error=True)
    if isinstance(result, list):
        result = {"results": result}
    return _tool_result(result)


async def handle_message(
    db: sqlite3.Connection, principal: dict[str, Any], message: Any
) -> Optional[dict[str, Any]]:
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
        return _error(message.get("id") if isinstance(message, dict) else None, -32600, "Invalid Request")
    method = message["method"]
    if "id" not in message or method.startswith("notifications/"):
        return None
    id_ = message["id"]
    params = message.get("params") if isinstance(message.get("params"), dict) else {}

    if method == "initialize":
        requested = params.get("protocolVersion")
        version = requested if requested in SUPPORTED_PROTOCOL_VERSIONS else SUPPORTED_PROTOCOL_VERSIONS[0]
        return {
            "jsonrpc": "2.0",
            "id": id_,
            "result": {
                "protocolVersion": version,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "home-inventory", "title": get_settings().app_name, "version": "1.0.0"},
                "instructions": INSTRUCTIONS,
            },
        }
    if method == "ping":
        return {"jsonrpc": "2.0", "id": id_, "result": {}}
    if method == "tools/list":
        tools = [t.definition() for t in TOOLS if t.scope in principal["scopes"]]
        return {"jsonrpc": "2.0", "id": id_, "result": {"tools": tools}}
    if method == "tools/call":
        try:
            return {"jsonrpc": "2.0", "id": id_, "result": await _call_tool(db, principal, params)}
        except Exception:
            logger.exception("Falló la herramienta MCP %s", params.get("name"))
            return {"jsonrpc": "2.0", "id": id_, "result": _tool_result("Error interno del servidor", is_error=True)}
    return _error(id_, -32601, f"Method not found: {method}")
