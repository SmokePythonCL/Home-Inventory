import sqlite3
from typing import Any, Optional
from fastapi import APIRouter, Depends, HTTPException, status

from app.auth import get_current_user
from app.database import get_db
from app.schemas import LocationCreate, LocationUpdate
from app.services.locations import (
    generate_short_code,
    get_descendant_ids,
    get_location_helpers,
    list_locations as list_locations_service,
    location_by_code,
    location_detail,
)

router = APIRouter(prefix="/api/locations", tags=["locations"])


@router.get("/tree")
def get_location_tree(
    _: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> list[dict[str, Any]]:
    by_id, children_map, _ = get_location_helpers(db)

    def build_node(lid: int) -> dict[str, Any]:
        node = dict(by_id[lid])
        node["children"] = [build_node(cid) for cid in children_map.get(lid, [])]
        return node

    return [build_node(lid) for lid, node in by_id.items() if node["parent_id"] is None]


@router.get("")
def list_locations(
    _: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> list[dict[str, Any]]:
    return list_locations_service(db)


@router.get("/code/{short_code}")
def get_location_by_code(
    short_code: str,
    _: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    return location_by_code(db, short_code)


@router.get("/{location_id}")
def get_location(
    location_id: int,
    _: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    return location_detail(db, location_id)


@router.post("", status_code=status.HTTP_201_CREATED)
def create_location(
    body: LocationCreate,
    _: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    if body.parent_id is not None:
        parent = db.execute(
            "SELECT id FROM locations WHERE id = ?", (body.parent_id,)
        ).fetchone()
        if not parent:
            raise HTTPException(status_code=404, detail="Ubicación padre no encontrada")

    short_code = generate_short_code(db)
    cur = db.execute(
        """
        INSERT INTO locations (parent_id, name, kind, short_code, nfc_uid, description)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            body.parent_id,
            body.name.strip(),
            body.kind,
            short_code,
            body.nfc_uid.strip() if body.nfc_uid else None,
            body.description.strip() if body.description else None,
        ),
    )
    db.commit()
    by_id, _, _ = get_location_helpers(db)
    return by_id[cur.lastrowid]


@router.patch("/{location_id}")
def update_location(
    location_id: int,
    body: LocationUpdate,
    _: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    existing = db.execute(
        "SELECT id, parent_id FROM locations WHERE id = ?", (location_id,)
    ).fetchone()
    if not existing:
        raise HTTPException(status_code=404, detail="Ubicación no encontrada")

    updates: list[str] = []
    params: list[Any] = []

    if body.clear_parent:
        updates.append("parent_id = NULL")
    elif body.parent_id is not None:
        if body.parent_id == location_id:
            raise HTTPException(
                status_code=400, detail="Una ubicación no puede ser su propio padre"
            )
        parent = db.execute(
            "SELECT id FROM locations WHERE id = ?", (body.parent_id,)
        ).fetchone()
        if not parent:
            raise HTTPException(status_code=404, detail="Ubicación padre no encontrada")
        descendants = set(get_descendant_ids(db, location_id))
        if body.parent_id in descendants:
            raise HTTPException(
                status_code=400,
                detail="No se puede mover una ubicación dentro de sus propias sub-ubicaciones (ciclo)",
            )
        updates.append("parent_id = ?")
        params.append(body.parent_id)

    if body.name is not None:
        updates.append("name = ?")
        params.append(body.name.strip())
    if body.kind is not None:
        updates.append("kind = ?")
        params.append(body.kind)
    if body.nfc_uid is not None:
        updates.append("nfc_uid = ?")
        params.append(body.nfc_uid.strip() or None)
    if body.description is not None:
        updates.append("description = ?")
        params.append(body.description.strip() or None)

    if updates:
        params.append(location_id)
        db.execute(f"UPDATE locations SET {', '.join(updates)} WHERE id = ?", params)
        db.commit()

    by_id, _, _ = get_location_helpers(db)
    return by_id[location_id]


@router.delete("/{location_id}")
def delete_location(
    location_id: int,
    _: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, str]:
    cur = db.execute("DELETE FROM locations WHERE id = ?", (location_id,))
    db.commit()
    if cur.rowcount == 0:
        raise HTTPException(status_code=404, detail="Ubicación no encontrada")
    return {"status": "deleted"}
