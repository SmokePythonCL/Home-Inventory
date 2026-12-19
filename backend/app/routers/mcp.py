import json
import sqlite3

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, Response

from app.database import get_db
from app.mcp import oauth
from app.mcp.server import handle_message
from app.ratelimit import mcp_request_limiter
from app.routers.oauth import CORS_HEADERS

router = APIRouter(tags=["mcp"])


def _unauthorized(request: Request) -> JSONResponse:
    metadata = f"{oauth.public_origin(request)}/.well-known/oauth-protected-resource/api/mcp"
    return JSONResponse(
        {"error": "invalid_token", "error_description": "Missing, expired or revoked access token"},
        status_code=401,
        headers={**CORS_HEADERS, "WWW-Authenticate": f'Bearer resource_metadata="{metadata}"'},
    )


def _principal(request: Request, db: sqlite3.Connection):
    header = request.headers.get("authorization", "")
    token = header[7:].strip() if header.lower().startswith("bearer ") else ""
    return oauth.verify_access_token(db, token)


@router.options("/api/mcp", include_in_schema=False)
def mcp_preflight() -> Response:
    return Response(status_code=204, headers=CORS_HEADERS)


@router.get("/api/mcp", include_in_schema=False)
def mcp_get(request: Request, db: sqlite3.Connection = Depends(get_db)) -> Response:
    if not _principal(request, db):
        return _unauthorized(request)
    # No server-initiated stream: this server answers every POST with JSON.
    return Response(status_code=405, headers={**CORS_HEADERS, "Allow": "POST, OPTIONS"})


@router.delete("/api/mcp", include_in_schema=False)
def mcp_delete() -> Response:
    return Response(status_code=405, headers={**CORS_HEADERS, "Allow": "POST, OPTIONS"})


@router.post("/api/mcp")
async def mcp_post(request: Request, db: sqlite3.Connection = Depends(get_db)) -> Response:
    principal = _principal(request, db)
    if not principal:
        return _unauthorized(request)
    if wait := mcp_request_limiter.hit(f"mcp:{principal['token_id']}"):
        return JSONResponse(
            {"error": "rate_limited"}, status_code=429, headers={**CORS_HEADERS, "Retry-After": str(wait)}
        )
    try:
        payload = await request.json()
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JSONResponse(
            {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error"}},
            status_code=400,
            headers=CORS_HEADERS,
        )

    if isinstance(payload, list):
        if not payload:
            return JSONResponse({"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Empty batch"}},
                                status_code=400, headers=CORS_HEADERS)
        responses = [r for r in [await handle_message(db, principal, m) for m in payload] if r is not None]
        result = responses or None
    else:
        result = await handle_message(db, principal, payload)

    if result is None:
        return Response(status_code=202, headers=CORS_HEADERS)
    return JSONResponse(result, headers=CORS_HEADERS)
