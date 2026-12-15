import sqlite3
from typing import Any
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from app.auth import (
    clear_auth_cookie,
    create_access_token,
    decode_access_token,
    get_current_user,
    hash_password,
    require_admin,
    set_auth_cookie,
    verify_password,
)
from app.config import get_settings
from app.database import get_db
from app.schemas import (
    ChangePasswordRequest,
    LoginRequest,
    SetupRequest,
    UserCreate,
    UserUpdate,
)

router = APIRouter(tags=["auth"])


@router.get("/api/auth/status")
def auth_status(request: Request, db: sqlite3.Connection = Depends(get_db)) -> dict[str, Any]:
    count = db.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    needs_setup = count == 0
    user = None
    settings = get_settings()
    token = request.cookies.get(settings.cookie_name)
    if token:
        payload = decode_access_token(token)
        if payload and "sub" in payload:
            row = db.execute(
                "SELECT id, username, display_name, role, created_at FROM users WHERE id = ?",
                (int(payload["sub"]),),
            ).fetchone()
            if row:
                user = dict(row)
    return {"needs_setup": needs_setup, "user": user}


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
        "INSERT INTO users (username, display_name, password_hash, role) VALUES (?, ?, ?, 'admin')",
        (body.username.strip().lower(), body.display_name.strip(), pw_hash),
    )
    db.commit()
    user_id = cur.lastrowid
    row = db.execute(
        "SELECT id, username, display_name, role, created_at FROM users WHERE id = ?",
        (user_id,),
    ).fetchone()
    user = dict(row)
    token = create_access_token(user["id"], user["username"], user["role"])
    set_auth_cookie(response, token, request)
    return {"user": user}


@router.post("/api/auth/login")
def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    row = db.execute(
        "SELECT id, username, display_name, password_hash, role, created_at FROM users WHERE lower(username) = lower(?)",
        (body.username.strip(),),
    ).fetchone()
    if not row or not verify_password(body.password, row["password_hash"]):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Usuario o contraseña incorrectos",
        )
    user = {
        "id": row["id"],
        "username": row["username"],
        "display_name": row["display_name"],
        "role": row["role"],
        "created_at": row["created_at"],
    }
    token = create_access_token(user["id"], user["username"], user["role"])
    set_auth_cookie(response, token, request)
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
    user: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, str]:
    row = db.execute(
        "SELECT password_hash FROM users WHERE id = ?", (user["id"],)
    ).fetchone()
    if not row or not verify_password(body.current_password, row["password_hash"]):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="La contraseña actual es incorrecta",
        )
    new_hash = hash_password(body.new_password)
    db.execute(
        "UPDATE users SET password_hash = ? WHERE id = ?", (new_hash, user["id"])
    )
    db.commit()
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
        "INSERT INTO users (username, display_name, password_hash, role) VALUES (?, ?, ?, ?)",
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
    if body.password is not None:
        updates.append("password_hash = ?")
        params.append(hash_password(body.password))

    if updates:
        params.append(user_id)
        db.execute(f"UPDATE users SET {', '.join(updates)} WHERE id = ?", params)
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
