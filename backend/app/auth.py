from datetime import datetime, timedelta, timezone
from typing import Any, Optional
import secrets
import sqlite3
import bcrypt
import jwt
from fastapi import Depends, HTTPException, Request, Response, status

from app.config import get_settings
from app.database import get_db
from app.mcp.oauth import revoke_user_tokens
from app.ratelimit import ai_request_limiter, client_ip, confirm_limiter, is_public_request, login_limiter, totp_limiter
from app.services import totp


def hash_password(password: str) -> str:
    salt = bcrypt.gensalt()
    return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError:  # over 72 bytes: no stored hash can match it
        return False


CHALLENGE_TTL = timedelta(minutes=5)
TOTP_PURPOSE = "totp"
# Session versions are timestamps: they keep growing even after an older backup is restored,
# and a new user who gets the id of a deleted one does not inherit their sessions.
SQL_NOW = "CAST(strftime('%s', 'now') AS INTEGER)"


def _encode(payload: dict[str, Any], ttl: timedelta) -> str:
    now = datetime.now(timezone.utc)
    return jwt.encode({**payload, "iat": now, "exp": now + ttl}, get_settings().secret_key, algorithm="HS256")


def _decode(token: str) -> Optional[dict[str, Any]]:
    try:
        return jwt.decode(token, get_settings().secret_key, algorithms=["HS256"])
    except jwt.PyJWTError:
        return None


def create_access_token(db: sqlite3.Connection, user_id: int) -> str:
    row = db.execute("SELECT username, role, token_version FROM users WHERE id = ?", (user_id,)).fetchone()
    payload = {"sub": str(user_id), "username": row["username"], "role": row["role"], "tv": row["token_version"]}
    return _encode(payload, timedelta(days=get_settings().token_expire_days))


def _user_for_payload(db: sqlite3.Connection, payload: Optional[dict[str, Any]]) -> Optional[dict[str, Any]]:
    if not payload or "sub" not in payload:
        return None
    row = db.execute(
        "SELECT id, username, display_name, role, created_at, totp_enabled, token_version FROM users WHERE id = ?",
        (int(payload["sub"]),),
    ).fetchone()
    # Tokens issued before versions existed count as version 0.
    if not row or row["token_version"] != payload.get("tv", 0):
        return None
    user = dict(row)
    user.pop("token_version")
    user["totp_enabled"] = bool(user["totp_enabled"])
    return user


def session_user(db: sqlite3.Connection, token: Optional[str]) -> Optional[dict[str, Any]]:
    """The user of a live session token, else None. The only place that accepts one."""
    payload = _decode(token) if token else None
    # A login challenge is signed with the same key but proves only the password.
    if payload and "purpose" in payload:
        return None
    return _user_for_payload(db, payload)


def end_sessions(db: sqlite3.Connection, user_id: Optional[int] = None) -> None:
    """Invalidates every session of one user, or of everyone. The caller commits."""
    where, params = ("WHERE id = ?", [user_id]) if user_id is not None else ("", [])
    db.execute(
        f"UPDATE users SET token_version = max(token_version + 1, {SQL_NOW}) {where}", params
    )


def set_password(db: sqlite3.Connection, user_id: int, password: str) -> None:
    """Changes a password, closes the user's sessions and disconnects their assistants. The caller commits."""
    db.execute("UPDATE users SET password_hash = ? WHERE id = ?", (hash_password(password), user_id))
    end_sessions(db, user_id)
    revoke_user_tokens(db, user_id)


def create_totp_challenge(db: sqlite3.Connection, user_id: int) -> str:
    version = db.execute("SELECT token_version FROM users WHERE id = ?", (user_id,)).fetchone()[0]
    return _encode({"sub": str(user_id), "tv": version, "purpose": TOTP_PURPOSE}, CHALLENGE_TTL)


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

    user = session_user(db, token)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Sesión inválida o expirada",
        )
    return user


def require_admin(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if user["role"] != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Se requieren permisos de administrador",
        )
    return user


def ai_user(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    """Current user, limited in how fast they can spend the AI quota."""
    wait = ai_request_limiter.hit(f"user:{user['id']}")
    if wait:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Demasiadas consultas a la IA. Intenta de nuevo en {wait} s.",
            headers={"Retry-After": str(wait)},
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
) -> Optional[dict[str, Any]]:
    """Checks credentials with brute-force protection. None on bad credentials.

    Logins from the internet are throttled by client IP only, so a stranger cannot keep an
    account locked by failing on purpose.
    """
    per_user_lockout = not is_public_request(request)
    ip = client_ip(request)
    clean_username = username.strip()
    wait = login_limiter.retry_after(ip, clean_username, per_user=per_user_lockout)
    if wait:
        raise LoginBlockedError(wait)

    row = db.execute(
        "SELECT id, username, display_name, password_hash, role, created_at, totp_enabled FROM users WHERE lower(username) = lower(?)",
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
    user["totp_enabled"] = bool(user["totp_enabled"])
    return user


def check_password(db: sqlite3.Connection, user_id: int, password: str) -> bool:
    """The signed-in user's own password, before a sensitive change. Limited like a login."""
    key = f"confirm:{user_id}"
    wait = confirm_limiter.retry_after(key, "", per_user=False)
    if wait:
        raise LoginBlockedError(wait)
    row = db.execute("SELECT password_hash FROM users WHERE id = ?", (user_id,)).fetchone()
    if row and verify_password(password, row["password_hash"]):
        confirm_limiter.record_success(key, "")
        return True
    confirm_limiter.record_failure(key, "", per_user=False)
    return False


def check_second_factor(db: sqlite3.Connection, user_id: int, code: str) -> bool:
    """Spends a TOTP or recovery code, limited per account wherever it is asked."""
    key = f"totp:{user_id}"
    wait = totp_limiter.retry_after(key, "", per_user=False)
    if wait:
        raise LoginBlockedError(wait)
    if not totp.consume_code(db, user_id, code):
        totp_limiter.record_failure(key, "", per_user=False)
        return False
    db.commit()
    totp_limiter.record_success(key, "")
    return True


class ChallengeExpiredError(Exception):
    pass


def complete_totp_login(db: sqlite3.Connection, challenge: str, code: str) -> Optional[dict[str, Any]]:
    """Second login step. None on a wrong code."""
    payload = _decode(challenge)
    user = _user_for_payload(db, payload) if payload and payload.get("purpose") == TOTP_PURPOSE else None
    if not user or not user["totp_enabled"]:
        raise ChallengeExpiredError
    return user if check_second_factor(db, user["id"], code) else None
