import sqlite3
from typing import Any, Optional
from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status

from app.auth import get_current_user
from app.database import get_db
from app.schemas import (
    BulkUpdateItemsRequest,
    ItemCreate,
    ItemUpdate,
    PhotoFromUrlRequest,
    StockAdjustRequest,
)
from app.services import items as item_service
from app.services.barcode import is_valid_ean_upc, lookup_barcode_external
from app.services.items import ItemFilters
from app.services.locations import ensure_location_exists
from app.services.media import (
    delete_attachment_file,
    delete_photo,
    save_attachment,
)
from app.services.product_images import fetch_image

router = APIRouter(prefix="/api/items", tags=["items"])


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
    filters = ItemFilters(
        q=q,
        location_id=location_id,
        include_children=include_children,
        item_type=item_type,
        tag_id=tag_id,
        low_stock_only=low_stock_only,
        loaned_only=loaned_only,
        without_photo=without_photo,
    )
    return item_service.list_items(db, filters, sort=sort, page=page, page_size=page_size)


@router.get("/lookup/{barcode}")
async def lookup_barcode(
    barcode: str,
    _: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    clean = barcode.strip()
    local_items = item_service.find_by_barcode(db, clean)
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
    return item_service.get_item_detail(db, item_id)


@router.post("", status_code=status.HTTP_201_CREATED)
def create_item(
    body: ItemCreate,
    user: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    return item_service.create_item(db, body, user["id"])


@router.patch("/{item_id}")
def update_item(
    item_id: int,
    body: ItemUpdate,
    _: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    return item_service.update_item(db, item_id, body)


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
    return item_service.adjust_stock(db, item_id, body.delta, body.reason, user["id"])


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
        ensure_location_exists(db, body.location_id)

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
    _: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    return item_service.replace_photo(db, item_id, await file.read())


@router.post("/{item_id}/photo-url")
async def set_item_photo_from_url(
    item_id: int,
    body: PhotoFromUrlRequest,
    _: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    """Downloads a picture (pasted URL or a search result) and makes it the main photo."""
    item_service.get_item_row(db, item_id)
    raw = await fetch_image(str(body.url))
    return item_service.replace_photo(db, item_id, raw, keep_previous=body.keep_current)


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
