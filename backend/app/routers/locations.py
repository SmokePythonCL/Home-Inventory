import secrets
import sqlite3
from typing import Any, Optional
from fastapi import APIRouter, Depends, HTTPException, status

from app.auth import get_current_user
from app.database import get_db
from app.schemas import LocationCreate, LocationUpdate

router = APIRouter(prefix="/api/locations", tags=["locations"])


def _generate_short_code(db: sqlite3.Connection) -> str:
    alphabet = "abcdefghjkmnpqrstuvwxyz23456789"
    for _ in range(15):
        code = "".join(secrets.choice(alphabet) for _ in range(8))
        exists = db.execute(
            "SELECT 1 FROM locations WHERE short_code = ?", (code,)
        ).fetchone()
        if not exists:
            return code
    return secrets.token_hex(4)


def get_location_helpers(
    db: sqlite3.Connection,
) -> tuple[dict[int, dict[str, Any]], dict[int, list[int]], dict[int, str]]:
    rows = db.execute(
        "SELECT id, parent_id, name, kind, short_code, nfc_uid, description, photo_path, created_at FROM locations ORDER BY name COLLATE NOCASE ASC"
    ).fetchall()
    counts_rows = db.execute(
        "SELECT location_id, COUNT(*) AS cnt FROM items WHERE location_id IS NOT NULL GROUP BY location_id"
    ).fetchall()
    direct_counts = {r["location_id"]: r["cnt"] for r in counts_rows}

    by_id: dict[int, dict[str, Any]] = {}
    children_map: dict[int, list[int]] = {}
    for r in rows:
        d = dict(r)
        d["direct_item_count"] = direct_counts.get(d["id"], 0)
        d["total_item_count"] = d["direct_item_count"]
        by_id[d["id"]] = d
        pid = d["parent_id"]
        if pid is not None:
            children_map.setdefault(pid, []).append(d["id"])

    path_cache: dict[int, str] = {}

    def compute_path(loc_id: int, visited: set[int]) -> str:
        if loc_id in path_cache:
            return path_cache[loc_id]
        if loc_id in visited:
            return by_id[loc_id]["name"]
        visited.add(loc_id)
        node = by_id[loc_id]
        pid = node["parent_id"]
        if pid is not None and pid in by_id:
            full = f"{compute_path(pid, visited)} → {node['name']}"
        else:
            full = node["name"]
        path_cache[loc_id] = full
        return full

    for lid in by_id:
        by_id[lid]["full_path"] = compute_path(lid, set())

    def compute_total(loc_id: int, visited: set[int]) -> int:
        if loc_id in visited:
            return 0
        visited.add(loc_id)
        total = by_id[loc_id]["direct_item_count"]
        for cid in children_map.get(loc_id, []):
            total += compute_total(cid, visited)
        by_id[loc_id]["total_item_count"] = total
        return total

    for lid, node in by_id.items():
        if node["parent_id"] is None:
            compute_total(lid, set())

    return by_id, children_map, path_cache


def get_descendant_ids(db: sqlite3.Connection, root_id: int) -> list[int]:
    _, children_map, _ = get_location_helpers(db)
    result = [root_id]
    stack = [root_id]
    seen = {root_id}
    while stack:
        curr = stack.pop()
        for cid in children_map.get(curr, []):
            if cid not in seen:
                seen.add(cid)
                result.append(cid)
                stack.append(cid)
    return result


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
    by_id, _, _ = get_location_helpers(db)
    return sorted(by_id.values(), key=lambda x: x["full_path"].lower())


def _location_detail_payload(db: sqlite3.Connection, loc_id: int) -> dict[str, Any]:
    by_id, children_map, _ = get_location_helpers(db)
    if loc_id not in by_id:
        raise HTTPException(status_code=404, detail="Ubicación no encontrada")
    loc = dict(by_id[loc_id])
    loc["children"] = [dict(by_id[cid]) for cid in children_map.get(loc_id, [])]
    items_rows = db.execute(
        """
        SELECT i.*,
               EXISTS(SELECT 1 FROM loans l WHERE l.item_id = i.id AND l.returned_at IS NULL) AS is_loaned
        FROM items i
        WHERE i.location_id = ?
        ORDER BY i.name COLLATE NOCASE ASC
        """,
        (loc_id,),
    ).fetchall()
    items = []
    for r in items_rows:
        d = dict(r)
        d["is_loaned"] = bool(d["is_loaned"])
        d["location_path"] = loc["full_path"]
        items.append(d)
    loc["items"] = items
    return loc


@router.get("/code/{short_code}")
def get_location_by_code(
    short_code: str,
    _: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    row = db.execute(
        "SELECT id FROM locations WHERE lower(short_code) = lower(?)",
        (short_code.strip(),),
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Ubicación no encontrada")
    return _location_detail_payload(db, row["id"])


@router.get("/{location_id}")
def get_location(
    location_id: int,
    _: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    return _location_detail_payload(db, location_id)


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

    short_code = _generate_short_code(db)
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
