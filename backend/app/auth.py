from datetime import datetime, timedelta, timezone
from typing import Any, Optional
import secrets
import sqlite3
import bcrypt
import jwt
from fastapi import Depends, HTTPException, Request, Response, status

from app.config import get_settings
from app.database import get_db


def hash_password(password: str) -> str:
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))


def create_access_token(user_id: int, username: str, role: str) -> str:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "username": username,
        "role": role,
        "iat": now,
        "exp": now + timedelta(days=settings.token_expire_days),
    }
    return jwt.encode(payload, settings.secret_key, algorithm="HS256")


def decode_access_token(token: str) -> Optional[dict[str, Any]]:
    settings = get_settings()
    try:
        return jwt.decode(token, settings.secret_key, algorithms=["HS256"])
    except jwt.PyJWTError:
        return None


def _is_https_request(request: Optional[Request]) -> bool:
    if request is None:
        return False
    proto = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    return proto == "https" or request.url.scheme == "https"


def set_auth_cookie(
    response: Response, token: str, request: Optional[Request] = None
) -> None:
    settings = get_settings()
    response.set_cookie(
        key=settings.cookie_name,
        value=token,
        httponly=True,
        samesite="lax",
        secure=_is_https_request(request),
        max_age=settings.token_expire_days * 24 * 3600,
        path="/",
    )


def clear_auth_cookie(response: Response) -> None:
    settings = get_settings()
    response.delete_cookie(key=settings.cookie_name, path="/")


def get_current_user(
    request: Request, db: sqlite3.Connection = Depends(get_db)
) -> dict[str, Any]:
    settings = get_settings()
    token = request.cookies.get(settings.cookie_name)
    if not token:
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            token = auth_header[7:].strip()
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="No autenticado",
        )

    payload = decode_access_token(token)
    if not payload or "sub" not in payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Sesión inválida o expirada",
        )

    row = db.execute(
        "SELECT id, username, display_name, role, created_at FROM users WHERE id = ?",
        (int(payload["sub"]),),
    ).fetchone()
    if not row:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Usuario no encontrado",
        )
    return dict(row)


def require_admin(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if user["role"] != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Se requieren permisos de administrador",
        )
    return user


class LoginBlockedError(Exception):
    def __init__(self, retry_after: int) -> None:
        super().__init__("Demasiados intentos fallidos")
        self.retry_after = retry_after


_DUMMY_HASH: Optional[str] = None


def _dummy_hash() -> str:
    global _DUMMY_HASH
    if _DUMMY_HASH is None:
        _DUMMY_HASH = hash_password(secrets.token_hex(16))
    return _DUMMY_HASH


def authenticate(
    db: sqlite3.Connection,
    username: str,
    password: str,
    request: Request,
    per_user_lockout: bool = True,
) -> Optional[dict[str, Any]]:
    """Checks credentials with brute-force protection. None on bad credentials.

    per_user_lockout=False for logins reachable from the internet: only the client IP is
    throttled there, so a stranger cannot lock the account out of the PWA.
    """
    from app.ratelimit import client_ip, login_limiter

    ip = client_ip(request)
    clean_username = username.strip()
    wait = login_limiter.retry_after(ip, clean_username, per_user=per_user_lockout)
    if wait:
        raise LoginBlockedError(wait)

    row = db.execute(
        "SELECT id, username, display_name, password_hash, role, created_at FROM users WHERE lower(username) = lower(?)",
        (clean_username,),
    ).fetchone()
    # bcrypt runs for unknown users too, so response time does not reveal which usernames exist.
    valid = verify_password(password, row["password_hash"] if row else _dummy_hash())
    if not row or not valid:
        login_limiter.record_failure(ip, clean_username, per_user=per_user_lockout)
        return None
    login_limiter.record_success(ip, clean_username)
    user = dict(row)
    user.pop("password_hash")
    return user
