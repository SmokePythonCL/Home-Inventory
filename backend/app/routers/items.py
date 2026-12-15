import re
import sqlite3
from typing import Any, Optional
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status

from app.auth import get_current_user
from app.database import get_db
from app.routers.locations import get_descendant_ids, get_location_helpers
from app.schemas import (
    BulkUpdateItemsRequest,
    ItemCreate,
    ItemUpdate,
    StockAdjustRequest,
)
from app.services.barcode import is_valid_ean_upc, lookup_barcode_external
from app.services.media import (
    analyze_photo_vlm,
    delete_attachment_file,
    delete_photo,
    save_attachment,
    save_photo_webp,
)

router = APIRouter(prefix="/api/items", tags=["items"])


def _build_fts_query(raw_q: str) -> str:
    tokens = [t for t in re.split(r"\s+", raw_q.strip()) if t]
    safe_tokens = []
    for tok in tokens:
        cleaned = re.sub(r'["\'()*^:]', "", tok)
        if cleaned:
            safe_tokens.append(f'"{cleaned}"*')
    return " ".join(safe_tokens)


def _enrich_items(
    db: sqlite3.Connection, rows: list[sqlite3.Row]
) -> list[dict[str, Any]]:
    if not rows:
        return []
    _, _, path_cache = get_location_helpers(db)
    item_ids = [r["id"] for r in rows]
    placeholders = ",".join("?" for _ in item_ids)

    tag_rows = db.execute(
        f"""
        SELECT it.item_id, t.id, t.name, t.color
        FROM item_tags it
        JOIN tags t ON t.id = it.tag_id
        WHERE it.item_id IN ({placeholders})
        ORDER BY t.name COLLATE NOCASE ASC
        """,
        item_ids,
    ).fetchall()
    tags_by_item: dict[int, list[dict[str, Any]]] = {}
    for tr in tag_rows:
        tags_by_item.setdefault(tr["item_id"], []).append(
            {"id": tr["id"], "name": tr["name"], "color": tr["color"]}
        )

    loan_rows = db.execute(
        f"""
        SELECT item_id, borrower_name, due_date
        FROM loans
        WHERE item_id IN ({placeholders}) AND returned_at IS NULL
        """,
        item_ids,
    ).fetchall()
    active_loan_by_item = {
        lr["item_id"]: {"borrower_name": lr["borrower_name"], "due_date": lr["due_date"]}
        for lr in loan_rows
    }

    result = []
    for r in rows:
        d = dict(r)
        lid = d.get("location_id")
        d["location_path"] = path_cache.get(lid) if lid else None
        d["tags"] = tags_by_item.get(d["id"], [])
        active_loan = active_loan_by_item.get(d["id"])
        d["is_loaned"] = active_loan is not None
        d["active_loan"] = active_loan
        d["is_low_stock"] = (
            d["min_quantity"] is not None and d["quantity"] <= d["min_quantity"]
        )
        result.append(d)
    return result


@router.get("")
def list_items(
    q: Optional[str] = None,
    location_id: Optional[int] = None,
    include_children: bool = True,
    item_type: Optional[str] = None,
    tag_id: Optional[int] = None,
    low_stock_only: bool = False,
    loaned_only: bool = False,
    without_photo: bool = False,
    sort: str = "updated_desc",
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=30, ge=1, le=200),
    _: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    where: list[str] = []
    params: list[Any] = []
    joins: list[str] = []

    fts_query = _build_fts_query(q) if q and q.strip() else ""
    if fts_query:
        joins.append("JOIN items_fts fts ON fts.rowid = i.id")
        where.append("items_fts MATCH ?")
        params.append(fts_query)

    if location_id is not None:
        if include_children:
            loc_ids = get_descendant_ids(db, location_id)
            ph = ",".join("?" for _ in loc_ids)
            where.append(f"i.location_id IN ({ph})")
            params.extend(loc_ids)
        else:
            where.append("i.location_id = ?")
            params.append(location_id)

    if item_type in ("asset", "consumable"):
        where.append("i.item_type = ?")
        params.append(item_type)

    if tag_id is not None:
        joins.append("JOIN item_tags it_filter ON it_filter.item_id = i.id")
        where.append("it_filter.tag_id = ?")
        params.append(tag_id)

    if low_stock_only:
        where.append("i.min_quantity IS NOT NULL AND i.quantity <= i.min_quantity")

    if loaned_only:
        where.append(
            "EXISTS (SELECT 1 FROM loans l WHERE l.item_id = i.id AND l.returned_at IS NULL)"
        )

    if without_photo:
        where.append("(i.photo_path IS NULL OR i.photo_path = '')")

    join_sql = " ".join(joins)
    where_sql = f"WHERE {' AND '.join(where)}" if where else ""

    sort_map = {
        "updated_desc": "i.updated_at DESC, i.id DESC",
        "created_desc": "i.created_at DESC, i.id DESC",
        "name_asc": "i.name COLLATE NOCASE ASC, i.id ASC",
        "quantity_asc": "i.quantity ASC, i.name COLLATE NOCASE ASC",
    }
    order_sql = sort_map.get(sort, sort_map["updated_desc"])

    total = db.execute(
        f"SELECT COUNT(DISTINCT i.id) FROM items i {join_sql} {where_sql}",
        params,
    ).fetchone()[0]

    offset = (page - 1) * page_size
    rows = db.execute(
        f"""
        SELECT DISTINCT i.*
        FROM items i
        {join_sql}
        {where_sql}
        ORDER BY {order_sql}
        LIMIT ? OFFSET ?
        """,
        [*params, page_size, offset],
    ).fetchall()

    return {
        "items": _enrich_items(db, rows),
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/lookup/{barcode}")
async def lookup_barcode(
    barcode: str,
    _: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    clean = barcode.strip()
    local_rows = db.execute(
        "SELECT * FROM items WHERE barcode = ? ORDER BY updated_at DESC",
        (clean,),
    ).fetchall()
    local_items = _enrich_items(db, local_rows)
    if local_items:
        return {
            "found": True,
            "source": "local",
            "valid_ean": is_valid_ean_upc(clean),
            "local_items": local_items,
            "external": None,
        }

    external = await lookup_barcode_external(clean)
    return {
        "found": external is not None,
        "source": external["source"] if external else None,
        "valid_ean": is_valid_ean_upc(clean),
        "local_items": [],
        "external": external,
    }


@router.get("/{item_id}")
def get_item(
    item_id: int,
    _: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    row = db.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Ítem no encontrado")
    item = _enrich_items(db, [row])[0]

    attachments = [
        dict(r)
        for r in db.execute(
            "SELECT * FROM attachments WHERE item_id = ? ORDER BY created_at DESC, id DESC",
            (item_id,),
        ).fetchall()
    ]
    loans = [
        dict(r)
        for r in db.execute(
            "SELECT * FROM loans WHERE item_id = ? ORDER BY loaned_at DESC, id DESC",
            (item_id,),
        ).fetchall()
    ]
    movements = [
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
    item["attachments"] = attachments
    item["loans"] = loans
    item["stock_movements"] = movements
    return item


@router.post("", status_code=status.HTTP_201_CREATED)
def create_item(
    body: ItemCreate,
    user: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    if body.location_id is not None:
        loc = db.execute(
            "SELECT id FROM locations WHERE id = ?", (body.location_id,)
        ).fetchone()
        if not loc:
            raise HTTPException(status_code=404, detail="Ubicación no encontrada")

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
            body.brand.strip() if body.brand else None,
            body.model.strip() if body.model else None,
            body.serial_number.strip() if body.serial_number else None,
            body.barcode.strip() if body.barcode else None,
            body.location_id,
            body.quantity,
            body.unit.strip() or "unid",
            body.min_quantity,
            body.condition,
            body.purchase_date or None,
            body.purchase_price,
            body.warranty_until or None,
            body.notes.strip() if body.notes else None,
            user["id"],
        ),
    )
    item_id = cur.lastrowid

    for tid in set(body.tag_ids):
        db.execute(
            "INSERT OR IGNORE INTO item_tags (item_id, tag_id) VALUES (?, ?)",
            (item_id, tid),
        )

    if body.quantity > 0:
        db.execute(
            "INSERT INTO stock_movements (item_id, delta, reason, user_id) VALUES (?, ?, 'reposicion', ?)",
            (item_id, body.quantity, user["id"]),
        )

    db.commit()
    row = db.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
    return _enrich_items(db, [row])[0]


@router.patch("/{item_id}")
def update_item(
    item_id: int,
    body: ItemUpdate,
    _: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    existing = db.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
    if not existing:
        raise HTTPException(status_code=404, detail="Ítem no encontrado")

    updates: list[str] = []
    params: list[Any] = []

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
            params.append(val or None if isinstance(val, str) and col not in ("name", "unit", "item_type", "condition") else val)

    if body.clear_location:
        updates.append("location_id = NULL")
    elif body.location_id is not None:
        loc = db.execute(
            "SELECT id FROM locations WHERE id = ?", (body.location_id,)
        ).fetchone()
        if not loc:
            raise HTTPException(status_code=404, detail="Ubicación no encontrada")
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
                "INSERT OR IGNORE INTO item_tags (item_id, tag_id) VALUES (?, ?)",
                (item_id, tid),
            )

    db.commit()
    row = db.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
    return _enrich_items(db, [row])[0]


@router.delete("/{item_id}")
def delete_item(
    item_id: int,
    _: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, str]:
    row = db.execute("SELECT photo_path FROM items WHERE id = ?", (item_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Ítem no encontrado")

    att_rows = db.execute(
        "SELECT file_path FROM attachments WHERE item_id = ?", (item_id,)
    ).fetchall()

    db.execute("DELETE FROM items WHERE id = ?", (item_id,))
    db.commit()

    delete_photo(row["photo_path"])
    for att in att_rows:
        delete_attachment_file(att["file_path"])
    return {"status": "deleted"}


@router.post("/{item_id}/adjust-stock")
def adjust_stock(
    item_id: int,
    body: StockAdjustRequest,
    user: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    row = db.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Ítem no encontrado")

    new_qty = max(0.0, round(float(row["quantity"]) + body.delta, 4))
    actual_delta = round(new_qty - float(row["quantity"]), 4)
    db.execute(
        "UPDATE items SET quantity = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
        (new_qty, item_id),
    )
    if actual_delta != 0:
        db.execute(
            "INSERT INTO stock_movements (item_id, delta, reason, user_id) VALUES (?, ?, ?, ?)",
            (item_id, actual_delta, body.reason, user["id"]),
        )
    db.commit()
    updated = db.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
    return _enrich_items(db, [updated])[0]


@router.post("/bulk-update")
def bulk_update_items(
    body: BulkUpdateItemsRequest,
    _: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, int]:
    if body.delete:
        ph = ",".join("?" for _ in body.item_ids)
        rows = db.execute(
            f"SELECT photo_path FROM items WHERE id IN ({ph})", body.item_ids
        ).fetchall()
        atts = db.execute(
            f"SELECT file_path FROM attachments WHERE item_id IN ({ph})", body.item_ids
        ).fetchall()
        cur = db.execute(f"DELETE FROM items WHERE id IN ({ph})", body.item_ids)
        db.commit()
        for r in rows:
            delete_photo(r["photo_path"])
        for a in atts:
            delete_attachment_file(a["file_path"])
        return {"affected": cur.rowcount}

    if body.location_id is not None:
        loc = db.execute(
            "SELECT id FROM locations WHERE id = ?", (body.location_id,)
        ).fetchone()
        if not loc:
            raise HTTPException(status_code=404, detail="Ubicación no encontrada")

    ph = ",".join("?" for _ in body.item_ids)
    updates: list[str] = []
    params: list[Any] = []
    if body.clear_location:
        updates.append("location_id = NULL")
    elif body.location_id is not None:
        updates.append("location_id = ?")
        params.append(body.location_id)
    if body.condition is not None:
        updates.append("condition = ?")
        params.append(body.condition)

    if updates:
        updates.append("updated_at = CURRENT_TIMESTAMP")
        db.execute(
            f"UPDATE items SET {', '.join(updates)} WHERE id IN ({ph})",
            [*params, *body.item_ids],
        )

    for iid in body.item_ids:
        for tid in body.add_tag_ids:
            db.execute(
                "INSERT OR IGNORE INTO item_tags (item_id, tag_id) VALUES (?, ?)",
                (iid, tid),
            )
        for tid in body.remove_tag_ids:
            db.execute(
                "DELETE FROM item_tags WHERE item_id = ? AND tag_id = ?",
                (iid, tid),
            )

    db.commit()
    return {"affected": len(body.item_ids)}


@router.post("/{item_id}/photo")
async def upload_item_photo(
    item_id: int,
    file: UploadFile = File(...),
    analyze_vlm: bool = Form(default=False),
    _: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    row = db.execute("SELECT photo_path FROM items WHERE id = ?", (item_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Ítem no encontrado")

    raw_bytes = await file.read()
    new_filename = save_photo_webp(raw_bytes, prefix=f"item_{item_id}")
    old_photo = row["photo_path"]

    db.execute(
        "UPDATE items SET photo_path = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
        (new_filename, item_id),
    )
    db.commit()
    if old_photo and old_photo != new_filename:
        delete_photo(old_photo)

    vlm_result = await analyze_photo_vlm(raw_bytes) if analyze_vlm else None
    updated = db.execute("SELECT * FROM items WHERE id = ?", (item_id,)).fetchone()
    payload = _enrich_items(db, [updated])[0]
    if vlm_result:
        payload["vlm_suggestion"] = vlm_result
    return payload


@router.post("/{item_id}/attachments", status_code=status.HTTP_201_CREATED)
async def upload_attachment(
    item_id: int,
    file: UploadFile = File(...),
    kind: str = Form(default="receipt"),
    _: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    if kind not in ("photo", "receipt", "warranty", "manual"):
        raise HTTPException(status_code=400, detail="Tipo de adjunto inválido")
    row = db.execute("SELECT id FROM items WHERE id = ?", (item_id,)).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Ítem no encontrado")

    raw_bytes = await file.read()
    saved_name, mime_type = save_attachment(
        raw_bytes, file.filename or "adjunto", file.content_type or ""
    )
    cur = db.execute(
        """
        INSERT INTO attachments (item_id, kind, filename, file_path, mime_type)
        VALUES (?, ?, ?, ?, ?)
        """,
        (item_id, kind, file.filename or saved_name, saved_name, mime_type),
    )
    db.commit()
    att = db.execute(
        "SELECT * FROM attachments WHERE id = ?", (cur.lastrowid,)
    ).fetchone()
    return dict(att)


@router.delete("/{item_id}/attachments/{attachment_id}")
def delete_attachment(
    item_id: int,
    attachment_id: int,
    _: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, str]:
    att = db.execute(
        "SELECT file_path FROM attachments WHERE id = ? AND item_id = ?",
        (attachment_id, item_id),
    ).fetchone()
    if not att:
        raise HTTPException(status_code=404, detail="Adjunto no encontrado")
    db.execute("DELETE FROM attachments WHERE id = ?", (attachment_id,))
    db.commit()
    delete_attachment_file(att["file_path"])
    return {"status": "deleted"}
