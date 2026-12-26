"""OAuth 2.1 primitives for the MCP endpoint (same design as the personal website).

Tokens are opaque and stored only as SHA-256 hashes. Access tokens last one
hour, refresh tokens 30 days and rotate on every use.
"""

import base64
import hashlib
import hmac
import re
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any, Optional
from urllib.parse import urlparse

from fastapi import Request

from app.config import get_settings

CORS_HEADERS = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
    "Access-Control-Allow-Headers": "Authorization, Content-Type, Accept, MCP-Protocol-Version, Mcp-Session-Id",
    "Cache-Control": "no-store",
}

ACCESS_TOKEN_TTL = timedelta(hours=1)
REFRESH_TOKEN_TTL = timedelta(days=30)
CODE_TTL = timedelta(minutes=2)

SCOPE_READ = "inventory:read"
SCOPE_WRITE = "inventory:write"
SUPPORTED_SCOPES = (SCOPE_READ, SCOPE_WRITE)

_VERIFIER_RE = re.compile(r"^[A-Za-z0-9\-._~]{43,128}$")
_CHALLENGE_RE = re.compile(r"^[A-Za-z0-9\-_]{43,128}$")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat()


def public_origin(request: Request) -> str:
    configured = get_settings().public_url
    if configured:
        return configured
    proto = request.headers.get("x-forwarded-proto", request.url.scheme).split(",")[0].strip()
    host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc
    return f"{proto}://{host.split(',')[0].strip()}"


def resource_url(request: Request) -> str:
    return f"{public_origin(request)}/api/mcp"


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def new_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def verify_pkce_s256(verifier: str, challenge: str) -> bool:
    if not _VERIFIER_RE.match(verifier) or not _CHALLENGE_RE.match(challenge):
        return False
    digest = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return hmac.compare_digest(digest, challenge)


def is_valid_redirect_uri(uri: str) -> bool:
    try:
        parsed = urlparse(uri)
    except ValueError:
        return False
    if parsed.fragment or parsed.username or parsed.password:
        # userinfo would let "https://claude.ai@evil.example/cb" pass for claude.ai at consent.
        return False
    if parsed.scheme == "https":
        return bool(parsed.hostname)
    if parsed.scheme == "http":
        return parsed.hostname in ("localhost", "127.0.0.1", "::1")
    return False


def normalize_scope(raw: Optional[str]) -> list[str]:
    """Requested scopes we support; an empty request means full access, chosen again at consent."""
    requested = [s for s in (raw or "").split() if s in SUPPORTED_SCOPES]
    return requested or list(SUPPORTED_SCOPES)


def csrf_token(user_id: int, client_id: str, redirect_uri: str) -> str:
    key = get_settings().secret_key.encode()
    msg = f"oauth-consent:{user_id}:{client_id}:{redirect_uri}".encode()
    return hmac.new(key, msg, hashlib.sha256).hexdigest()


def get_client(db: sqlite3.Connection, client_id: str) -> Optional[dict[str, Any]]:
    row = db.execute("SELECT * FROM oauth_clients WHERE client_id = ?", (client_id,)).fetchone()
    if not row:
        return None
    client = dict(row)
    client["redirect_uris"] = client["redirect_uris"].split("\n")
    return client


def issue_tokens(
    db: sqlite3.Connection,
    client_id: str,
    user_id: int,
    scope: str,
    resource: str,
    token_row_id: Optional[int] = None,
    code_hash: Optional[str] = None,
) -> dict[str, Any]:
    """Creates a token pair (from code_hash), or rotates the pair of token_row_id."""
    access, refresh = new_token(), new_token()
    now = utcnow()
    values = (
        hash_token(access),
        hash_token(refresh),
        iso(now + ACCESS_TOKEN_TTL),
        iso(now + REFRESH_TOKEN_TTL),
    )
    if token_row_id is None:
        db.execute(
            """
            INSERT INTO oauth_tokens
                (client_id, user_id, scope, resource, code_hash, access_token_hash, refresh_token_hash, expires_at, refresh_expires_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (client_id, user_id, scope, resource, code_hash, *values),
        )
    else:
        db.execute(
            """
            UPDATE oauth_tokens
            SET previous_refresh_hash = refresh_token_hash,
                access_token_hash = ?, refresh_token_hash = ?, expires_at = ?, refresh_expires_at = ?
            WHERE id = ?
            """,
            (*values, token_row_id),
        )
    db.commit()
    return {
        "access_token": access,
        "token_type": "Bearer",
        "expires_in": int(ACCESS_TOKEN_TTL.total_seconds()),
        "refresh_token": refresh,
        "scope": scope,
    }


def verify_access_token(db: sqlite3.Connection, token: str) -> Optional[dict[str, Any]]:
    """The token's user and scopes if the token is live, else None."""
    if not token:
        return None
    row = db.execute(
        """
        SELECT t.id AS token_id, t.client_id, t.scope, u.id, u.username, u.display_name, u.role
        FROM oauth_tokens t JOIN users u ON u.id = t.user_id
        WHERE t.access_token_hash = ? AND t.revoked_at IS NULL AND t.expires_at > ?
        """,
        (hash_token(token), iso(utcnow())),
    ).fetchone()
    if not row:
        return None
    db.execute("UPDATE oauth_tokens SET last_used_at = ? WHERE id = ?", (iso(utcnow()), row["token_id"]))
    db.commit()
    principal = dict(row)
    principal["scopes"] = set(principal.pop("scope").split())
    return principal


def revoke_user_tokens(db: sqlite3.Connection, user_id: int) -> None:
    """Disconnects every assistant of a user. The caller commits."""
    db.execute("UPDATE oauth_tokens SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL", (iso(utcnow()), user_id))
    db.execute("DELETE FROM oauth_codes WHERE user_id = ?", (user_id,))


def purge_expired(db: sqlite3.Connection) -> int:
    """Deletes codes and grants that can no longer be used. Revoked grants stay 30 days to detect token reuse."""
    now = utcnow()
    removed = db.execute("DELETE FROM oauth_codes WHERE expires_at < ?", (iso(now - timedelta(days=1)),)).rowcount
    removed += db.execute(
        "DELETE FROM oauth_tokens WHERE refresh_expires_at < ? OR revoked_at < ?",
        (iso(now), iso(now - REFRESH_TOKEN_TTL)),
    ).rowcount
    db.commit()
    return removed
