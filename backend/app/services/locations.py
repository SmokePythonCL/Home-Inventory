import secrets
import sqlite3
from typing import Any

from app.errors import NotFoundError


def generate_short_code(db: sqlite3.Connection) -> str:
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


def location_detail(db: sqlite3.Connection, loc_id: int) -> dict[str, Any]:
    by_id, children_map, _ = get_location_helpers(db)
    if loc_id not in by_id:
        raise NotFoundError("Ubicación no encontrada")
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




def location_by_code(db: sqlite3.Connection, short_code: str) -> dict[str, Any]:
    row = db.execute(
        "SELECT id FROM locations WHERE lower(short_code) = lower(?)",
        (short_code.strip(),),
    ).fetchone()
    if not row:
        raise NotFoundError("Ubicación no encontrada")
    return location_detail(db, row["id"])


def list_locations(db: sqlite3.Connection) -> list[dict[str, Any]]:
    by_id, _, _ = get_location_helpers(db)
    return sorted(by_id.values(), key=lambda x: x["full_path"].lower())


def ensure_location_exists(db: sqlite3.Connection, location_id: int) -> None:
    if not db.execute("SELECT 1 FROM locations WHERE id = ?", (location_id,)).fetchone():
        raise NotFoundError("Ubicación no encontrada")
