import hmac
import sqlite3
from typing import Any
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from app.auth import (
    SQL_NOW,
    ChallengeExpiredError,
    LoginBlockedError,
    authenticate,
    check_password,
    check_second_factor,
    clear_auth_cookie,
    complete_totp_login,
    create_access_token,
    create_totp_challenge,
    end_sessions,
    get_current_user,
    hash_password,
    require_admin,
    session_user,
    set_auth_cookie,
    set_password,
)
from app.config import get_settings
from app.database import get_db
from app.schemas import (
    ChangePasswordRequest,
    LoginRequest,
    PasswordConfirmation,
    SetupRequest,
    TotpDisableRequest,
    TotpEnableRequest,
    TotpLoginRequest,
    UserCreate,
    UserUpdate,
)
from app.services import totp, turnstile

router = APIRouter(tags=["auth"])


@router.get("/api/auth/status")
def auth_status(request: Request, db: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
    count = db.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    return {
        "needs_setup": count == 0,
        "user": session_user(db, request.cookies.get(get_settings().cookie_name)),
        "captcha_site_key": turnstile.site_key_for(request),
    }


def _start_session(db: sqlite3.Connection, user_id: int, request: Request, response: Response) -> None:
    set_auth_cookie(response, create_access_token(db, user_id), request)


def _require_password(db: sqlite3.Connection, user_id: int, password: str) -> None:
    try:
        ok = check_password(db, user_id, password)
    except LoginBlockedError as exc:
        raise _blocked(exc) from exc
    if not ok:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "La contraseña actual es incorrecta")


def _blocked(exc: LoginBlockedError) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        detail="Demasiados intentos fallidos. Intenta de nuevo en unos minutos.",
        headers={"Retry-After": str(exc.retry_after)},
    )


@router.post("/api/auth/setup", status_code=status.HTTP_201_CREATED)
def setup_admin(
    body: SetupRequest,
    request: Request,
    response: Response,
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    count = db.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    if count > 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="El sistema ya fue configurado",
        )
    pw_hash = hash_password(body.password)
    cur = db.execute(
        f"INSERT INTO users (username, display_name, password_hash, role, token_version) VALUES (?, ?, ?, 'admin', {SQL_NOW})",
        (body.username.strip().lower(), body.display_name.strip(), pw_hash),
    )
    db.commit()
    user_id = cur.lastrowid
    row = db.execute(
        "SELECT id, username, display_name, role, created_at FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()
    _start_session(db, user_id, request, response)
    return {"user": dict(row)}


@router.post("/api/auth/login")
def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    if not turnstile.passes(request, body.captcha_token):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Completa la verificación anti-bots e intenta de nuevo")
    try:
        user = authenticate(db, body.username, body.password, request)
    except LoginBlockedError as exc:
        raise _blocked(exc) from exc
    if not user:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Usuario o contraseña incorrectos")
    if user["totp_enabled"]:
        return {"needs_totp": True, "challenge": create_totp_challenge(db, user["id"])}
    _start_session(db, user["id"], request, response)
    return {"user": user}


@router.post("/api/auth/login/totp")
def login_totp(
    body: TotpLoginRequest,
    request: Request,
    response: Response,
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    """Second step for accounts with a second factor: a TOTP code or a recovery code."""
    try:
        user = complete_totp_login(db, body.challenge, body.code)
    except LoginBlockedError as exc:
        raise _blocked(exc) from exc
    except ChallengeExpiredError as exc:
        raise HTTPException(status.HTTP_410_GONE, "El inicio de sesión venció; ingresa tu contraseña otra vez") from exc
    if not user:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Código incorrecto o ya usado")
    _start_session(db, user["id"], request, response)
    return {"user": user}


@router.post("/api/auth/logout")
def logout(response: Response) -> dict[str, str]:
    clear_auth_cookie(response)
    return {"status": "ok"}


@router.get("/api/auth/me")
def get_me(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return {"user": user}


@router.post("/api/auth/change-password")
def change_password(
    body: ChangePasswordRequest,
    request: Request,
    response: Response,
    user: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, str]:
    """Closes every other session and disconnects the user's MCP assistants."""
    _require_password(db, user["id"], body.current_password)
    set_password(db, user["id"], body.new_password)
    db.commit()
    _start_session(db, user["id"], request, response)
    return {"status": "ok"}


@router.post("/api/auth/logout-all")
def logout_all(
    request: Request,
    response: Response,
    user: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, str]:
    """Closes the user's sessions on every other device; this one stays."""
    end_sessions(db, user["id"])
    db.commit()
    _start_session(db, user["id"], request, response)
    return {"status": "ok"}


@router.post("/api/auth/totp/setup")
def totp_setup(
    body: PasswordConfirmation,
    user: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, str]:
    """Creates a secret that takes effect once a code generated from it is confirmed."""
    if user["totp_enabled"]:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "El segundo factor ya está activo")
    _require_password(db, user["id"], body.password)
    secret = totp.new_secret()
    db.execute("UPDATE users SET totp_secret = ?, totp_last_step = 0 WHERE id = ?", (secret, user["id"]))
    db.commit()
    return {"secret": secret, "uri": totp.provisioning_uri(secret, user["username"], get_settings().app_name)}


@router.post("/api/auth/totp/enable")
def totp_enable(
    body: TotpEnableRequest,
    request: Request,
    response: Response,
    user: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, list[str]]:
    if user["totp_enabled"]:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "El segundo factor ya está activo")
    stored = db.execute("SELECT totp_secret FROM users WHERE id = ?", (user["id"],)).fetchone()["totp_secret"]
    # Otherwise a stolen session could finish an activation its owner left halfway.
    if not stored or not hmac.compare_digest(stored, body.secret):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "La activación venció; empieza de nuevo")
    try:
        ok = check_second_factor(db, user["id"], body.code)
    except LoginBlockedError as exc:
        raise _blocked(exc) from exc
    if not ok:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "Código incorrecto. Revisa que la hora del teléfono sea automática"
        )
    db.execute("UPDATE users SET totp_enabled = 1 WHERE id = ?", (user["id"],))
    codes = totp.replace_recovery_codes(db, user["id"])
    end_sessions(db, user["id"])
    db.commit()
    _start_session(db, user["id"], request, response)
    return {"recovery_codes": codes}


@router.post("/api/auth/totp/disable")
def totp_disable(
    body: TotpDisableRequest,
    request: Request,
    response: Response,
    user: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, str]:
    if not user["totp_enabled"]:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "El segundo factor no está activo")
    _require_password(db, user["id"], body.password)
    try:
        ok = check_second_factor(db, user["id"], body.code)
    except LoginBlockedError as exc:
        raise _blocked(exc) from exc
    if not ok:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Código incorrecto o ya usado")
    totp.disable(db, user["id"])
    end_sessions(db, user["id"])
    db.commit()
    _start_session(db, user["id"], request, response)
    return {"status": "ok"}


@router.get("/api/users")
def list_users(
    _: dict[str, Any] = Depends(require_admin),
    db: sqlite3.Connection = Depends(get_db),
) -> list[dict[str, Any]]:
    rows = db.execute(
        "SELECT id, username, display_name, role, created_at FROM users ORDER BY id ASC"
    ).fetchall()
    return [dict(r) for r in rows]


@router.post("/api/users", status_code=status.HTTP_201_CREATED)
def create_user(
    body: UserCreate,
    _: dict[str, Any] = Depends(require_admin),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    username = body.username.strip().lower()
    exists = db.execute(
        "SELECT 1 FROM users WHERE lower(username) = ?", (username,)
    ).fetchone()
    if exists:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="El nombre de usuario ya existe",
        )
    pw_hash = hash_password(body.password)
    cur = db.execute(
        f"INSERT INTO users (username, display_name, password_hash, role, token_version) VALUES (?, ?, ?, ?, {SQL_NOW})",
        (username, body.display_name.strip(), pw_hash, body.role),
    )
    db.commit()
    row = db.execute(
        "SELECT id, username, display_name, role, created_at FROM users WHERE id = ?",
        (cur.lastrowid,),
    ).fetchone()
    return dict(row)


@router.patch("/api/users/{user_id}")
def update_user(
    user_id: int,
    body: UserUpdate,
    admin: dict[str, Any] = Depends(require_admin),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    row = db.execute("SELECT id, role FROM users WHERE id = ?", (user_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Usuario no encontrado")

    if user_id == admin["id"] and body.role == "member":
        raise HTTPException(
            status_code=400, detail="No puedes quitarte el rol de administrador"
        )

    updates = []
    params: list[Any] = []
    if body.display_name is not None:
        updates.append("display_name = ?")
        params.append(body.display_name.strip())
    if body.role is not None:
        updates.append("role = ?")
        params.append(body.role)
    if updates:
        db.execute(f"UPDATE users SET {', '.join(updates)} WHERE id = ?", [*params, user_id])
    if body.password is not None:
        set_password(db, user_id, body.password)
    db.commit()

    updated = db.execute(
        "SELECT id, username, display_name, role, created_at FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()
    return dict(updated)


@router.delete("/api/users/{user_id}")
def delete_user(
    user_id: int,
    admin: dict[str, Any] = Depends(require_admin),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, str]:
    if user_id == admin["id"]:
        raise HTTPException(
            status_code=400, detail="No puedes eliminar tu propio usuario"
        )
    cur = db.execute("DELETE FROM users WHERE id = ?", (user_id,))
    db.commit()
    if cur.rowcount == 0:
        raise HTTPException(status_code=404, detail="Usuario no encontrado")
    return {"status": "deleted"}
