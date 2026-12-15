import sqlite3
from typing import Any
from fastapi import APIRouter, Depends, HTTPException, status

from app.auth import get_current_user
from app.database import get_db
from app.schemas import TagCreate, TagUpdate

router = APIRouter(prefix="/api/tags", tags=["tags"])


@router.get("")
def list_tags(
    _: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> list[dict[str, Any]]:
    rows = db.execute(
        """
        SELECT t.*, COUNT(it.item_id) AS item_count
        FROM tags t
        LEFT JOIN item_tags it ON it.tag_id = t.id
        GROUP BY t.id
        ORDER BY t.name COLLATE NOCASE ASC
        """
    ).fetchall()
    return [dict(r) for r in rows]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_tag(
    body: TagCreate,
    _: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    name = body.name.strip()
    exists = db.execute(
        "SELECT 1 FROM tags WHERE lower(name) = lower(?)", (name,)
    ).fetchone()
    if exists:
        raise HTTPException(status_code=409, detail="La etiqueta ya existe")
    cur = db.execute(
        "INSERT INTO tags (name, color) VALUES (?, ?)",
        (name, body.color.strip() or "#D97706"),
    )
    db.commit()
    row = db.execute("SELECT * FROM tags WHERE id = ?", (cur.lastrowid,)).fetchone()
    d = dict(row)
    d["item_count"] = 0
    return d


@router.patch("/{tag_id}")
def update_tag(
    tag_id: int,
    body: TagUpdate,
    _: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    existing = db.execute("SELECT * FROM tags WHERE id = ?", (tag_id,)).fetchone()
    if not existing:
        raise HTTPException(status_code=404, detail="Etiqueta no encontrada")
    updates = []
    params: list[Any] = []
    if body.name is not None:
        updates.append("name = ?")
        params.append(body.name.strip())
    if body.color is not None:
        updates.append("color = ?")
        params.append(body.color.strip())
    if updates:
        params.append(tag_id)
        db.execute(f"UPDATE tags SET {', '.join(updates)} WHERE id = ?", params)
        db.commit()
    row = db.execute("SELECT * FROM tags WHERE id = ?", (tag_id,)).fetchone()
    return dict(row)


@router.delete("/{tag_id}")
def delete_tag(
    tag_id: int,
    _: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, str]:
    cur = db.execute("DELETE FROM tags WHERE id = ?", (tag_id,))
    db.commit()
    if cur.rowcount == 0:
        raise HTTPException(status_code=404, detail="Etiqueta no encontrada")
    return {"status": "deleted"}
