import sqlite3
from dataclasses import dataclass
from typing import Any, Optional

from app.errors import NotFoundError
from app.schemas import ItemCreate, ItemUpdate
from app.services.item_rows import enrich_items, items_by_ids
from app.services.media import delete_attachment_file, delete_photo, photo_to_attachment, save_photo_webp
from app.services.search import matching_item_ids
from app.services.locations import (
    ensure_location_exists,
    get_descendant_ids,
    get_location_helpers,
)

SORT_SQL = {
    "updated_desc": "i.updated_at DESC, i.id DESC",
    "created_desc": "i.created_at DESC, i.id DESC",
    "name_asc": "i.name COLLATE NOCASE ASC, i.id ASC",
    "quantity_asc": "i.quantity ASC, i.name COLLATE NOCASE ASC",
}
# Upper bound of search matches considered before the other filters (location, tag...) apply.
MAX_SEARCH_IDS = 2000


def get_item_row(db: sqlite3.Connection, item_id: int) -> sqlite3.Row:
    row = db.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
    if not row:
        raise NotFoundError("Ítem no encontrado")
    return row


def get_item(db: sqlite3.Connection, item_id: int) -> dict[str, Any]:
    return enrich_items(db, [get_item_row(db, item_id)])[0]


@dataclass
class ItemFilters:
    q: Optional[str] = None
    location_id: Optional[int] = None
    include_children: bool = True
    item_type: Optional[str] = None
    tag_id: Optional[int] = None
    low_stock_only: bool = False
    loaned_only: bool = False
    without_photo: bool = False


def list_items(
    db: sqlite3.Connection,
    filters: ItemFilters,
    sort: str = "updated_desc",
    page: int = 1,
    page_size: int = 30,
) -> dict[str, Any]:
    where: list[str] = []
    params: list[Any] = []
    joins: list[str] = []
    ranked_ids: Optional[list[int]] = None

    if filters.q and filters.q.strip():
        ranked_ids = matching_item_ids(db, filters.q, limit=MAX_SEARCH_IDS)
        if not ranked_ids:
            return {"items": [], "total": 0, "page": page, "page_size": page_size}
        where.append(f"i.id IN ({','.join('?' for _ in ranked_ids)})")
        params.extend(ranked_ids)

    if filters.location_id is not None:
        if filters.include_children:
            loc_ids = get_descendant_ids(db, filters.location_id)
            where.append(f"i.location_id IN ({','.join('?' for _ in loc_ids)})")
            params.extend(loc_ids)
        else:
            where.append("i.location_id = ?")
            params.append(filters.location_id)

    if filters.item_type in ("asset", "consumable"):
        where.append("i.item_type = ?")
        params.append(filters.item_type)

    if filters.tag_id is not None:
        joins.append("JOIN item_tags it_filter ON it_filter.item_id = i.id")
        where.append("it_filter.tag_id = ?")
        params.append(filters.tag_id)

    if filters.low_stock_only:
        where.append("i.min_quantity IS NOT NULL AND i.quantity <= i.min_quantity")

    if filters.loaned_only:
        where.append(
            "EXISTS (SELECT 1 FROM loans l WHERE l.item_id = i.id AND l.returned_at IS NULL)"
        )

    if filters.without_photo:
        where.append("(i.photo_path IS NULL OR i.photo_path = '')")

    join_sql = " ".join(joins)
    where_sql = f"WHERE {' AND '.join(where)}" if where else ""

    total = db.execute(
        f"SELECT COUNT(DISTINCT i.id) FROM items i {join_sql} {where_sql}", params
    ).fetchone()[0]

    offset = (page - 1) * page_size
    if ranked_ids is not None and sort == "relevance":
        # Keep the relevance order produced by the search ranking.
        kept = {r[0] for r in db.execute(f"SELECT DISTINCT i.id FROM items i {join_sql} {where_sql}", params)}
        page_ids = [iid for iid in ranked_ids if iid in kept][offset : offset + page_size]
        rows = items_by_ids(db, page_ids)
    else:
        order_sql = SORT_SQL.get(sort, SORT_SQL["updated_desc"])
        rows = db.execute(
            f"""
            SELECT DISTINCT i.* FROM items i {join_sql} {where_sql}
            ORDER BY {order_sql}
            LIMIT ? OFFSET ?
            """,
            [*params, page_size, offset],
        ).fetchall()

    return {
        "items": enrich_items(db, rows),
        "total": total,
        "page": page,
        "page_size": page_size,
    }


def find_by_barcode(db: sqlite3.Connection, barcode: str) -> list[dict[str, Any]]:
    rows = db.execute(
        "SELECT * FROM items WHERE barcode = ? ORDER BY updated_at DESC",
        (barcode.strip(),),
    ).fetchall()
    return enrich_items(db, rows)


def get_item_detail(db: sqlite3.Connection, item_id: int) -> dict[str, Any]:
    item = get_item(db, item_id)
    item["attachments"] = [
        dict(r)
        for r in db.execute(
            "SELECT * FROM attachments WHERE item_id = ? ORDER BY created_at DESC, id DESC",
            (item_id,),
        ).fetchall()
    ]
    item["loans"] = [
        dict(r)
        for r in db.execute(
            "SELECT * FROM loans WHERE item_id = ? ORDER BY loaned_at DESC, id DESC",
            (item_id,),
        ).fetchall()
    ]
    item["stock_movements"] = [
        dict(r)
        for r in db.execute(
            """
            SELECT sm.*, u.display_name AS user_name
            FROM stock_movements sm
            LEFT JOIN users u ON u.id = sm.user_id
            WHERE sm.item_id = ?
            ORDER BY sm.created_at DESC, sm.id DESC
            LIMIT 50
            """,
            (item_id,),
        ).fetchall()
    ]
    return item


def _strip_or_none(value: Optional[str]) -> Optional[str]:
    return value.strip() or None if value else None


def create_item(
    db: sqlite3.Connection, body: ItemCreate, user_id: Optional[int], commit: bool = True
) -> dict[str, Any]:
    if body.location_id is not None:
        ensure_location_exists(db, body.location_id)

    cur = db.execute(
        """
        INSERT INTO items (
            item_type, name, brand, model, serial_number, barcode,
            location_id, quantity, unit, min_quantity, condition,
            purchase_date, purchase_price, warranty_until, notes, created_by
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            body.item_type,
            body.name.strip(),
            _strip_or_none(body.brand),
            _strip_or_none(body.model),
            _strip_or_none(body.serial_number),
            _strip_or_none(body.barcode),
            body.location_id,
            body.quantity,
            body.unit.strip() or "unid",
            body.min_quantity,
            body.condition,
            body.purchase_date or None,
            body.purchase_price,
            body.warranty_until or None,
            _strip_or_none(body.notes),
            user_id,
        ),
    )
    item_id = cur.lastrowid

    for tid in set(body.tag_ids):
        db.execute(
            "INSERT OR IGNORE INTO item_tags (item_id, tag_id) VALUES (?, ?)", (item_id, tid)
        )

    if body.quantity > 0:
        db.execute(
            "INSERT INTO stock_movements (item_id, delta, reason, user_id) VALUES (?, ?, 'reposicion', ?)",
            (item_id, body.quantity, user_id),
        )

    if commit:
        db.commit()
    return get_item(db, item_id)


def update_item(db: sqlite3.Connection, item_id: int, body: ItemUpdate) -> dict[str, Any]:
    get_item_row(db, item_id)

    updates: list[str] = []
    params: list[Any] = []
    required_text = ("name", "unit", "item_type", "condition")

    simple_fields = [
        ("item_type", body.item_type),
        ("name", body.name.strip() if body.name is not None else None),
        ("brand", body.brand.strip() if body.brand is not None else None),
        ("model", body.model.strip() if body.model is not None else None),
        ("serial_number", body.serial_number.strip() if body.serial_number is not None else None),
        ("barcode", body.barcode.strip() if body.barcode is not None else None),
        ("quantity", body.quantity),
        ("unit", body.unit.strip() if body.unit is not None else None),
        ("condition", body.condition),
        ("purchase_date", body.purchase_date),
        ("purchase_price", body.purchase_price),
        ("warranty_until", body.warranty_until),
        ("notes", body.notes.strip() if body.notes is not None else None),
    ]
    for col, val in simple_fields:
        if val is not None:
            updates.append(f"{col} = ?")
            params.append(val or None if isinstance(val, str) and col not in required_text else val)

    if body.clear_location:
        updates.append("location_id = NULL")
    elif body.location_id is not None:
        ensure_location_exists(db, body.location_id)
        updates.append("location_id = ?")
        params.append(body.location_id)

    if body.clear_min_quantity:
        updates.append("min_quantity = NULL")
    elif body.min_quantity is not None:
        updates.append("min_quantity = ?")
        params.append(body.min_quantity)

    if updates:
        updates.append("updated_at = CURRENT_TIMESTAMP")
        params.append(item_id)
        db.execute(f"UPDATE items SET {', '.join(updates)} WHERE id = ?", params)

    if body.tag_ids is not None:
        db.execute("DELETE FROM item_tags WHERE item_id = ?", (item_id,))
        for tid in set(body.tag_ids):
            db.execute(
                "INSERT OR IGNORE INTO item_tags (item_id, tag_id) VALUES (?, ?)", (item_id, tid)
            )

    db.commit()
    return get_item(db, item_id)


def adjust_stock(
    db: sqlite3.Connection,
    item_id: int,
    delta: float,
    reason: str,
    user_id: Optional[int],
    commit: bool = True,
) -> dict[str, Any]:
    row = get_item_row(db, item_id)
    new_qty = max(0.0, round(float(row["quantity"]) + delta, 4))
    actual_delta = round(new_qty - float(row["quantity"]), 4)
    db.execute(
        "UPDATE items SET quantity = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
        (new_qty, item_id),
    )
    if actual_delta != 0:
        db.execute(
            "INSERT INTO stock_movements (item_id, delta, reason, user_id) VALUES (?, ?, ?, ?)",
            (item_id, actual_delta, reason, user_id),
        )
    if commit:
        db.commit()
    return get_item(db, item_id)


def move_items(
    db: sqlite3.Connection, item_ids: list[int], location_id: Optional[int]
) -> int:
    if location_id is not None:
        ensure_location_exists(db, location_id)
    ph = ",".join("?" for _ in item_ids)
    cur = db.execute(
        f"UPDATE items SET location_id = ?, updated_at = CURRENT_TIMESTAMP WHERE id IN ({ph})",
        [location_id, *item_ids],
    )
    db.commit()
    return cur.rowcount


def shopping_list(db: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = db.execute(
        """
        SELECT * FROM items
        WHERE min_quantity IS NOT NULL AND quantity <= min_quantity
        ORDER BY name COLLATE NOCASE ASC
        """
    ).fetchall()
    return enrich_items(db, rows)


def replace_photo(
    db: sqlite3.Connection, item_id: int, raw_bytes: bytes, keep_previous: bool = False
) -> dict[str, Any]:
    """Sets the item's main photo. With keep_previous, the old one stays as a 'photo' attachment."""
    old_photo = get_item_row(db, item_id)["photo_path"]
    new_filename = save_photo_webp(raw_bytes, prefix=f"item_{item_id}")
    kept = photo_to_attachment(old_photo) if keep_previous and old_photo else None
    try:
        if kept:
            db.execute(
                "INSERT INTO attachments (item_id, kind, filename, file_path, mime_type) VALUES (?, 'photo', ?, ?, 'image/webp')",
                (item_id, "Foto propia.webp", kept),
            )
        db.execute(
            "UPDATE items SET photo_path = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (new_filename, item_id),
        )
        db.commit()
    except Exception:
        db.rollback()
        delete_photo(new_filename)
        if kept:
            delete_attachment_file(kept)
        raise
    if old_photo and old_photo != new_filename:
        delete_photo(old_photo)
    return get_item(db, item_id)
