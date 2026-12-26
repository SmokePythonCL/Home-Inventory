"""OAuth 2.1 authorization server for MCP clients.

RFC 8414 / RFC 9728 metadata, RFC 7591 dynamic registration, authorization
code with PKCE S256, refresh rotation and RFC 7009 revocation. The consent
page is plain server-rendered HTML with its own login, so it works on the
public hostname without exposing the PWA.
"""

import asyncio
import base64
import hmac
import json
import sqlite3
from html import escape
from typing import Any, Optional
from urllib.parse import unquote, urlencode, urlparse, urlunparse, parse_qsl

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from app.auth import (
    ChallengeExpiredError,
    LoginBlockedError,
    authenticate,
    complete_totp_login,
    create_access_token,
    create_totp_challenge,
    require_admin,
    session_user,
    set_auth_cookie,
)
from app.config import get_settings
from app.database import get_db
from app.errors import NotFoundError
from app.mcp import oauth
from app.ratelimit import client_ip, oauth_register_limiter, oauth_token_limiter
from app.security_headers import TURNSTILE_ORIGIN
from app.services import turnstile

router = APIRouter(tags=["oauth"])

CORS_HEADERS = oauth.CORS_HEADERS
PAGE_HEADERS = {
    "Cache-Control": "no-store",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": f"default-src 'none'; script-src {TURNSTILE_ORIGIN}; frame-src {TURNSTILE_ORIGIN}; style-src 'unsafe-inline'; form-action 'self' https: http://localhost:* http://127.0.0.1:* http://[::1]:*; frame-ancestors 'none'",
    "Referrer-Policy": "no-referrer",
}
AUTH_PARAMS = ("client_id", "redirect_uri", "code_challenge", "code_challenge_method", "state", "scope", "resource")
SCOPE_LABELS = {
    oauth.SCOPE_READ: "Ver ítems, ubicaciones, préstamos y compras",
    oauth.SCOPE_WRITE: "Crear y editar ítems, ajustar stock, mover, prestar e importar compras",
}


def _json(data: dict, status: int = 200, extra: Optional[dict] = None) -> JSONResponse:
    return JSONResponse(data, status_code=status, headers={**CORS_HEADERS, **(extra or {})})


def _oauth_error(error: str, description: str, status: int = 400) -> JSONResponse:
    return _json({"error": error, "error_description": description}, status)


@router.options("/.well-known/{rest:path}", include_in_schema=False)
@router.options("/api/oauth/{rest:path}", include_in_schema=False)
def oauth_preflight(rest: str) -> Response:
    return Response(status_code=204, headers=CORS_HEADERS)


@router.get("/.well-known/oauth-authorization-server")
@router.get("/.well-known/openid-configuration", include_in_schema=False)
def authorization_server_metadata(request: Request) -> JSONResponse:
    origin = oauth.public_origin(request)
    return _json(
        {
            "issuer": origin,
            "authorization_endpoint": f"{origin}/oauth/authorize",
            "token_endpoint": f"{origin}/api/oauth/token",
            "registration_endpoint": f"{origin}/api/oauth/register",
            "revocation_endpoint": f"{origin}/api/oauth/revoke",
            "response_types_supported": ["code"],
            "grant_types_supported": ["authorization_code", "refresh_token"],
            "code_challenge_methods_supported": ["S256"],
            "token_endpoint_auth_methods_supported": ["none", "client_secret_post", "client_secret_basic"],
            "scopes_supported": list(oauth.SUPPORTED_SCOPES),
        }
    )


@router.get("/.well-known/oauth-protected-resource")
@router.get("/.well-known/oauth-protected-resource/api/mcp")
def protected_resource_metadata(request: Request) -> JSONResponse:
    return _json(
        {
            "resource": oauth.resource_url(request),
            "authorization_servers": [oauth.public_origin(request)],
            "bearer_methods_supported": ["header"],
            "scopes_supported": list(oauth.SUPPORTED_SCOPES),
            "resource_name": get_settings().app_name,
        }
    )


@router.post("/api/oauth/register")
async def register_client(request: Request, db: sqlite3.Connection = Depends(get_db)) -> JSONResponse:
    if oauth_register_limiter.hit(f"reg:{client_ip(request)}"):
        return _oauth_error("invalid_request", "Rate limit exceeded", 429)
    try:
        body = await request.json()
    except (json.JSONDecodeError, UnicodeDecodeError):
        return _oauth_error("invalid_client_metadata", "Invalid JSON")
    if not isinstance(body, dict):
        return _oauth_error("invalid_client_metadata", "Invalid JSON")

    redirect_uris = body.get("redirect_uris")
    if (
        not isinstance(redirect_uris, list)
        or not 1 <= len(redirect_uris) <= 10
        or not all(isinstance(u, str) and oauth.is_valid_redirect_uri(u.strip()) for u in redirect_uris)
    ):
        return _oauth_error("invalid_redirect_uri", "redirect_uris must be https URLs or http loopback")
    redirect_uris = [u.strip() for u in redirect_uris]
    auth_method = body.get("token_endpoint_auth_method") or "none"
    if auth_method not in ("none", "client_secret_post", "client_secret_basic"):
        return _oauth_error("invalid_client_metadata", "Unsupported token_endpoint_auth_method")
    client_name = str(body.get("client_name") or "Cliente MCP").strip()[:160] or "Cliente MCP"

    client_id = f"mcp_{oauth.new_token(18)}"
    secret = None if auth_method == "none" else oauth.new_token(32)
    db.execute(
        """
        INSERT INTO oauth_clients (client_id, client_name, redirect_uris, client_secret_hash, token_endpoint_auth_method)
        VALUES (?, ?, ?, ?, ?)
        """,
        (client_id, client_name, "\n".join(redirect_uris), oauth.hash_token(secret) if secret else None, auth_method),
    )
    db.commit()
    payload: dict[str, Any] = {
        "client_id": client_id,
        "client_id_issued_at": int(oauth.utcnow().timestamp()),
        "client_name": client_name,
        "redirect_uris": redirect_uris,
        "token_endpoint_auth_method": auth_method,
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
    }
    if secret:
        payload.update(client_secret=secret, client_secret_expires_at=0)
    return _json(payload, 201)


# --- Consent page ---


def _page(title: str, body: str, status: int = 200) -> HTMLResponse:
    html = f"""<!doctype html>
<html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(title)}</title>
<style>
  :root {{ color-scheme: light dark; font-family: system-ui, sans-serif; }}
  body {{ margin: 0; min-height: 100vh; display: grid; place-items: center; background: #F7F8FA; color: #14171A; }}
  .card {{ width: min(420px, 92vw); background: #fff; border: 1px solid #e2e8f0; border-radius: 16px; padding: 24px; box-sizing: border-box; }}
  h1 {{ font-size: 18px; margin: 0 0 4px; }}
  p, li, label {{ font-size: 14px; line-height: 1.45; }}
  .muted {{ color: #64748b; font-size: 13px; }}
  input[type=text], input[type=password] {{ width: 100%; box-sizing: border-box; padding: 10px 12px; margin: 4px 0 12px; border: 1px solid #cbd5e1; border-radius: 10px; font-size: 15px; }}
  .row {{ display: flex; gap: 8px; margin-top: 16px; }}
  button {{ flex: 1; padding: 11px; border-radius: 10px; border: 1px solid #cbd5e1; font-size: 14px; font-weight: 600; cursor: pointer; background: transparent; color: inherit; }}
  button.primary {{ background: #D97706; border-color: #D97706; color: #fff; }}
  .error {{ background: #fef2f2; color: #b91c1c; padding: 8px 12px; border-radius: 10px; font-size: 13px; }}
  a {{ color: inherit; }}
  code {{ word-break: break-all; font-size: 12px; }}
  .scope {{ display: flex; gap: 8px; align-items: flex-start; margin: 8px 0; }}
  /* Last, so it overrides the light rules above. */
  @media (prefers-color-scheme: dark) {{ body {{ background: #14171A; color: #F7F8FA; }} .card {{ background: #1C2024; border-color: #2d3339; }} .error {{ background: #450a0a; color: #fecaca; }} input {{ background: #14171A; color: inherit; }} }}
</style></head>
<body><main class="card">{body}</main></body></html>"""
    return HTMLResponse(html, status_code=status, headers=PAGE_HEADERS)


def _hidden(params: dict[str, str]) -> str:
    return "".join(
        f'<input type="hidden" name="{k}" value="{escape(params.get(k, ""))}">' for k in AUTH_PARAMS
    )


def _session_user(request: Request, db: sqlite3.Connection) -> Optional[dict[str, Any]]:
    return session_user(db, request.cookies.get(get_settings().cookie_name))


def _validate_request(db: sqlite3.Connection, params: dict[str, str], request: Request) -> Optional[str]:
    """Error message for requests that must not be redirected back (unknown client or redirect_uri)."""
    client = oauth.get_client(db, params.get("client_id", ""))
    if not client:
        return "La aplicación que solicita acceso no está registrada."
    if params.get("redirect_uri", "") not in client["redirect_uris"]:
        return "La dirección de retorno no coincide con la registrada por la aplicación."
    resource = params.get("resource", "").rstrip("/")
    if resource and resource != oauth.resource_url(request):
        return "El recurso solicitado no corresponde a este servidor."
    return None


def _redirect_with(redirect_uri: str, **query: str) -> RedirectResponse:
    parts = urlparse(redirect_uri)
    merged = parse_qsl(parts.query, keep_blank_values=True) + [(k, v) for k, v in query.items() if v]
    return RedirectResponse(urlunparse(parts._replace(query=urlencode(merged))), status_code=303)


def _login_form(request: Request, params: dict[str, str], client_name: str, error: str = "") -> HTMLResponse:
    site_key = turnstile.site_key_for(request)
    captcha = (
        f'<div class="cf-turnstile" data-sitekey="{escape(site_key)}" data-action="{turnstile.ACTION}" data-language="es" data-size="flexible"></div>'
        f'<script src="{TURNSTILE_ORIGIN}/turnstile/v0/api.js" async defer></script>'
        if site_key
        else ""
    )
    err = f'<p class="error" role="alert">{escape(error)}</p>' if error else ""
    return _page(
        "Iniciar sesión",
        f"""<h1>Inventario del Hogar</h1>
<p class="muted">Inicia sesión para autorizar a <strong>{escape(client_name)}</strong>.</p>{err}
<form method="post" action="/oauth/authorize">{_hidden(params)}
<input type="hidden" name="step" value="login">
<label>Usuario<input type="text" name="username" autocomplete="username" required autofocus></label>
<label>Contraseña<input type="password" name="password" autocomplete="current-password" required></label>
{captcha}<div class="row"><button class="primary" type="submit">Continuar</button></div>
</form>""",
        401 if error else 200,
    )


def _totp_form(params: dict[str, str], challenge: str, error: str = "") -> HTMLResponse:
    err = f'<p class="error" role="alert">{escape(error)}</p>' if error else ""
    return _page(
        "Verificación en dos pasos",
        f"""<h1>Verificación en dos pasos</h1>
<p class="muted">Escribe el código de tu app de autenticación o uno de recuperación.</p>{err}
<form method="post" action="/oauth/authorize">{_hidden(params)}
<input type="hidden" name="step" value="totp"><input type="hidden" name="challenge" value="{escape(challenge)}">
<label>Código<input type="text" name="code" autocomplete="one-time-code" autocapitalize="off" autocorrect="off" spellcheck="false" maxlength="20" required autofocus></label>
<div class="row"><button class="primary" type="submit">Verificar</button></div>
</form>
<p class="muted"><a href="/oauth/authorize?{escape(urlencode({"response_type": "code", **params}))}">Usar otra cuenta</a></p>""",
        401 if error else 200,
    )


def _consent_form(params: dict[str, str], client: dict[str, Any], user: dict[str, Any]) -> HTMLResponse:
    scopes = oauth.normalize_scope(params.get("scope"))
    redirect_host = urlparse(params["redirect_uri"]).hostname or ""
    scope_rows = "".join(
        f'<label class="scope"><input type="checkbox" name="granted_scope" value="{s}" checked'
        f'{" disabled" if s == oauth.SCOPE_READ else ""}> <span>{escape(SCOPE_LABELS[s])}</span></label>'
        for s in scopes
    )
    csrf = oauth.csrf_token(user["id"], params["client_id"], params["redirect_uri"])
    return _page(
        "Autorizar acceso",
        f"""<h1>Autorizar a {escape(client["client_name"])}</h1>
<p class="muted">Sesión: {escape(user["display_name"])} ({escape(user["username"])})</p>
<form method="post" action="/oauth/authorize">{_hidden(params)}
<p>Esta aplicación podrá, en tu nombre:</p>{scope_rows}
<p class="muted">Volverá a <code>{escape(redirect_host)}</code>. Puedes revocar el acceso en Ajustes → Conexiones MCP.</p>
<input type="hidden" name="step" value="consent"><input type="hidden" name="csrf" value="{csrf}">
<input type="hidden" name="granted_scope" value="{oauth.SCOPE_READ}">
<div class="row"><button type="submit" name="decision" value="deny">Cancelar</button>
<button class="primary" type="submit" name="decision" value="allow">Autorizar</button></div>
</form>""",
    )


def _signed_in_consent(
    db: sqlite3.Connection, params: dict[str, str], client: dict[str, Any], user: dict[str, Any], request: Request
) -> HTMLResponse:
    response = _consent_form(params, client, user)
    set_auth_cookie(response, create_access_token(db, user["id"]), request)
    return response


@router.get("/oauth/authorize", include_in_schema=False)
def authorize_page(request: Request, db: sqlite3.Connection = Depends(get_db)) -> Response:
    params = {k: request.query_params.get(k, "") for k in AUTH_PARAMS}
    if error := _validate_request(db, params, request):
        return _page("Solicitud inválida", f'<h1>Solicitud inválida</h1><p class="error">{escape(error)}</p>', 400)
    # Shown instead of redirected: with open client registration, redirecting malformed
    # requests would turn this endpoint into an open redirect to any registered URL.
    if request.query_params.get("response_type") != "code":
        return _page("Solicitud inválida", '<h1>Solicitud inválida</h1><p class="error">response_type debe ser "code".</p>', 400)
    if not params["code_challenge"] or params["code_challenge_method"] != "S256":
        return _page("Solicitud inválida", '<h1>Solicitud inválida</h1><p class="error">La aplicación debe usar PKCE S256.</p>', 400)

    client = oauth.get_client(db, params["client_id"])
    user = _session_user(request, db)
    if not user:
        return _login_form(request, params, client["client_name"])
    return _consent_form(params, client, user)


@router.post("/oauth/authorize", include_in_schema=False)
async def authorize_submit(request: Request, db: sqlite3.Connection = Depends(get_db)) -> Response:
    form = await request.form()
    params = {k: str(form.get(k, "")) for k in AUTH_PARAMS}
    if error := _validate_request(db, params, request):
        return _page("Solicitud inválida", f'<h1>Solicitud inválida</h1><p class="error">{escape(error)}</p>', 400)
    client = oauth.get_client(db, params["client_id"])

    if form.get("step") == "login":
        if not await asyncio.to_thread(turnstile.passes, request, str(form.get(turnstile.FORM_FIELD, ""))):
            return _login_form(request, params, client["client_name"], "Completa la verificación anti-bots.")
        try:
            # bcrypt off the event loop
            user = await asyncio.to_thread(
                authenticate, db, str(form.get("username", "")), str(form.get("password", "")), request
            )
        except LoginBlockedError:
            return _login_form(request, params, client["client_name"], "Demasiados intentos fallidos. Espera unos minutos.")
        if not user:
            return _login_form(request, params, client["client_name"], "Usuario o contraseña incorrectos.")
        if user["totp_enabled"]:
            return _totp_form(params, create_totp_challenge(db, user["id"]))
        return _signed_in_consent(db, params, client, user, request)

    if form.get("step") == "totp":
        challenge = str(form.get("challenge", ""))
        try:
            user = complete_totp_login(db, challenge, str(form.get("code", ""))[:20])
        except LoginBlockedError:
            return _totp_form(params, challenge, "Demasiados intentos fallidos. Espera unos minutos.")
        except ChallengeExpiredError:
            return _login_form(request, params, client["client_name"], "El inicio de sesión venció; vuelve a empezar.")
        if not user:
            return _totp_form(params, challenge, "Código incorrecto o ya usado.")
        return _signed_in_consent(db, params, client, user, request)

    user = _session_user(request, db)
    if not user:
        return _login_form(request, params, client["client_name"], "Tu sesión expiró; vuelve a iniciar sesión.")
    expected = oauth.csrf_token(user["id"], params["client_id"], params["redirect_uri"])
    if not hmac.compare_digest(expected, str(form.get("csrf", ""))):
        return _page("Solicitud inválida", '<h1>Solicitud inválida</h1><p class="error">Formulario vencido o alterado.</p>', 400)

    if form.get("decision") != "allow":
        return _redirect_with(params["redirect_uri"], error="access_denied", state=params["state"])
    if not params["code_challenge"] or params["code_challenge_method"] != "S256":
        return _page("Solicitud inválida", '<h1>Solicitud inválida</h1><p class="error">La aplicación debe usar PKCE S256.</p>', 400)

    requested = set(oauth.normalize_scope(params.get("scope")))
    granted = {str(s) for s in form.getlist("granted_scope")} & requested
    granted.add(oauth.SCOPE_READ)
    scope = " ".join(s for s in oauth.SUPPORTED_SCOPES if s in granted)

    code = oauth.new_token(32)
    db.execute(
        """
        INSERT INTO oauth_codes (code_hash, client_id, user_id, redirect_uri, code_challenge, scope, resource, expires_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            oauth.hash_token(code), params["client_id"], user["id"], params["redirect_uri"],
            params["code_challenge"], scope, params["resource"].rstrip("/"),
            oauth.iso(oauth.utcnow() + oauth.CODE_TTL),
        ),
    )
    db.commit()
    return _redirect_with(params["redirect_uri"], code=code, state=params["state"])


# --- Token endpoint ---


async def _token_params(request: Request) -> dict[str, str]:
    if request.headers.get("content-type", "").startswith("application/json"):
        try:
            body = await request.json()
        except (json.JSONDecodeError, UnicodeDecodeError):
            return {}
        return {k: v for k, v in body.items() if isinstance(v, str)} if isinstance(body, dict) else {}
    form = await request.form()
    return {k: str(v) for k, v in form.items()}


def _client_credentials(request: Request, params: dict[str, str]) -> tuple[str, str]:
    header = request.headers.get("authorization", "")
    if header.lower().startswith("basic "):
        try:
            decoded = base64.b64decode(header[6:].strip()).decode()
            cid, _, secret = decoded.partition(":")
            return unquote(cid), unquote(secret)
        except (ValueError, UnicodeDecodeError):
            pass
    return params.get("client_id", "").strip(), params.get("client_secret", "")


@router.post("/api/oauth/token")
async def token(request: Request, db: sqlite3.Connection = Depends(get_db)) -> JSONResponse:
    if oauth_token_limiter.hit(f"token:{client_ip(request)}"):
        return _oauth_error("invalid_request", "Rate limit exceeded", 429)
    params = await _token_params(request)
    client_id, client_secret = _client_credentials(request, params)
    client = oauth.get_client(db, client_id) if client_id else None
    if not client:
        return _oauth_error("invalid_client", "Unknown client_id", 401)
    if client["client_secret_hash"] and not hmac.compare_digest(
        oauth.hash_token(client_secret), client["client_secret_hash"]
    ):
        return _oauth_error("invalid_client", "Invalid client_secret", 401)

    now = oauth.iso(oauth.utcnow())
    grant_type = params.get("grant_type", "")

    if grant_type == "authorization_code":
        code, redirect_uri, verifier = (params.get(k, "").strip() for k in ("code", "redirect_uri", "code_verifier"))
        if not (code and redirect_uri and verifier):
            return _oauth_error("invalid_request", "Missing code, redirect_uri or code_verifier")
        code_hash = oauth.hash_token(code)
        row = db.execute(
            "SELECT * FROM oauth_codes WHERE code_hash = ? AND client_id = ?", (code_hash, client_id)
        ).fetchone()
        if row and row["used_at"]:
            # A replayed code may be stolen: revoke what it produced (RFC 6749 §4.1.2).
            db.execute(
                "UPDATE oauth_tokens SET revoked_at = ? WHERE code_hash = ? AND revoked_at IS NULL",
                (now, code_hash),
            )
            db.commit()
            return _oauth_error("invalid_grant", "Invalid or expired authorization code")
        if not row or row["expires_at"] <= now or row["redirect_uri"] != redirect_uri:
            return _oauth_error("invalid_grant", "Invalid or expired authorization code")
        if not oauth.verify_pkce_s256(verifier, row["code_challenge"]):
            return _oauth_error("invalid_grant", "PKCE verification failed")
        claimed = db.execute(
            "UPDATE oauth_codes SET used_at = ? WHERE code_hash = ? AND used_at IS NULL", (now, code_hash)
        )
        if claimed.rowcount != 1:
            return _oauth_error("invalid_grant", "Invalid or expired authorization code")
        return _json(
            oauth.issue_tokens(db, client_id, row["user_id"], row["scope"], row["resource"], code_hash=code_hash)
        )

    if grant_type == "refresh_token":
        refresh = params.get("refresh_token", "").strip()
        if not refresh:
            return _oauth_error("invalid_request", "Missing refresh_token")
        refresh_hash = oauth.hash_token(refresh)
        reused = db.execute(
            "SELECT id FROM oauth_tokens WHERE previous_refresh_hash = ? AND client_id = ? AND revoked_at IS NULL",
            (refresh_hash, client_id),
        ).fetchone()
        if reused:
            # An already-rotated refresh token came back: one of the two holders is not the
            # client, so the whole grant is revoked (RFC 9700 §4.14.2).
            db.execute("UPDATE oauth_tokens SET revoked_at = ? WHERE id = ?", (now, reused["id"]))
            db.commit()
            return _oauth_error("invalid_grant", "Refresh token reuse detected; grant revoked")
        row = db.execute(
            """
            SELECT * FROM oauth_tokens
            WHERE refresh_token_hash = ? AND client_id = ? AND revoked_at IS NULL AND refresh_expires_at > ?
            """,
            (refresh_hash, client_id, now),
        ).fetchone()
        if not row:
            return _oauth_error("invalid_grant", "Invalid or expired refresh_token")
        scope = row["scope"]
        if params.get("scope"):
            narrowed = [s for s in params["scope"].split() if s in scope.split()]
            scope = " ".join(narrowed) or scope
        if scope != row["scope"]:
            db.execute("UPDATE oauth_tokens SET scope = ? WHERE id = ?", (scope, row["id"]))
        return _json(oauth.issue_tokens(db, client_id, row["user_id"], scope, row["resource"], token_row_id=row["id"]))

    return _oauth_error("unsupported_grant_type", "Unsupported grant_type")


@router.post("/api/oauth/revoke")
async def revoke(request: Request, db: sqlite3.Connection = Depends(get_db)) -> Response:
    params = await _token_params(request)
    client_id, _ = _client_credentials(request, params)
    token_hash = oauth.hash_token(params.get("token", "").strip())
    db.execute(
        """
        UPDATE oauth_tokens SET revoked_at = ?
        WHERE (access_token_hash = ? OR refresh_token_hash = ?) AND client_id = ? AND revoked_at IS NULL
        """,
        (oauth.iso(oauth.utcnow()), token_hash, token_hash, client_id),
    )
    db.commit()
    # RFC 7009: 200 whether or not the token existed.
    return Response(status_code=200, headers=CORS_HEADERS)


# --- Connections (admin) ---


@router.get("/api/oauth/connections")
def list_connections(
    _: dict[str, Any] = Depends(require_admin), db: sqlite3.Connection = Depends(get_db)
) -> list[dict[str, Any]]:
    rows = db.execute(
        """
        SELECT t.id, t.scope, t.created_at, t.last_used_at, t.refresh_expires_at,
               c.client_name, u.username, u.display_name
        FROM oauth_tokens t
        JOIN oauth_clients c ON c.client_id = t.client_id
        JOIN users u ON u.id = t.user_id
        WHERE t.revoked_at IS NULL AND t.refresh_expires_at > ?
        ORDER BY COALESCE(t.last_used_at, t.created_at) DESC
        """,
        (oauth.iso(oauth.utcnow()),),
    ).fetchall()
    return [dict(r) for r in rows]


@router.delete("/api/oauth/connections/{connection_id}")
def revoke_connection(
    connection_id: int,
    _: dict[str, Any] = Depends(require_admin),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, str]:
    cur = db.execute(
        "UPDATE oauth_tokens SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL",
        (oauth.iso(oauth.utcnow()), connection_id),
    )
    db.commit()
    if cur.rowcount == 0:
        raise NotFoundError("Conexión no encontrada")
    return {"status": "revoked"}
