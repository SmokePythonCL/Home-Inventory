"""Review inbox for purchases read from email: list, import into the inventory, ignore, retry."""

import sqlite3
from typing import Any, Optional

from app.config import get_settings
from app.errors import NotFoundError, ValidationError
from app.schemas import InboxImportRequest, ItemCreate
from app.services import items as item_service
from app.services.mail_ingest import extract_purchase, store_extraction
from app.services.media import delete_attachment_file, save_attachment

STATUSES = ("pending", "imported", "ignored", "error")


def _purchase_row(db: sqlite3.Connection, purchase_id: int) -> sqlite3.Row:
    row = db.execute("SELECT * FROM inbox_purchases WHERE id = ?", (purchase_id,)).fetchone()
    if not row:
        raise NotFoundError("Compra no encontrada")
    return row


def get_purchase(db: sqlite3.Connection, purchase_id: int) -> dict[str, Any]:
    purchase = dict(_purchase_row(db, purchase_id))
    purchase.pop("body_text", None)
    lines = [
        dict(r)
        for r in db.execute(
            """
            SELECT l.*, i.name AS matched_item_name, i.brand AS matched_item_brand,
                   i.quantity AS matched_item_quantity, i.unit AS matched_item_unit
            FROM inbox_purchase_lines l
            LEFT JOIN items i ON i.id = l.matched_item_id
            WHERE l.purchase_id = ?
            ORDER BY l.position, l.id
            """,
            (purchase_id,),
        )
    ]
    purchase["lines"] = lines
    purchase["files"] = [
        dict(r)
        for r in db.execute(
            "SELECT id, filename, file_path, mime_type FROM inbox_purchase_files WHERE purchase_id = ?",
            (purchase_id,),
        )
    ]
    return purchase


def list_purchases(db: sqlite3.Connection, status: Optional[str] = "pending", limit: int = 50) -> list[dict[str, Any]]:
    if status and status not in STATUSES:
        raise ValidationError("Estado inválido")
    where = "WHERE status = ?" if status else ""
    params: list[Any] = [status] if status else []
    rows = db.execute(
        f"SELECT id FROM inbox_purchases {where} ORDER BY COALESCE(received_at, created_at) DESC, id DESC LIMIT ?",
        [*params, limit],
    ).fetchall()
    return [get_purchase(db, r["id"]) for r in rows]


def _copy_receipts(db: sqlite3.Connection, purchase_id: int, item_id: int) -> None:
    """Each item gets its own copy: deleting an item deletes its attachment files."""
    attachments_dir = get_settings().attachments_dir
    for f in db.execute(
        "SELECT filename, file_path, mime_type FROM inbox_purchase_files WHERE purchase_id = ?",
        (purchase_id,),
    ).fetchall():
        source = attachments_dir / f["file_path"]
        if not source.is_file():
            continue
        saved, mime = save_attachment(source.read_bytes(), f["filename"], f["mime_type"])
        db.execute(
            "INSERT INTO attachments (item_id, kind, filename, file_path, mime_type) VALUES (?, 'receipt', ?, ?, ?)",
            (item_id, f["filename"], saved, mime),
        )


def import_purchase(
    db: sqlite3.Connection, purchase_id: int, body: InboxImportRequest, user_id: Optional[int]
) -> dict[str, Any]:
    purchase = _purchase_row(db, purchase_id)
    if purchase["status"] != "pending":
        raise ValidationError("Esta compra ya no está pendiente")
    lines = {
        r["id"]: r
        for r in db.execute("SELECT * FROM inbox_purchase_lines WHERE purchase_id = ?", (purchase_id,))
    }

    for decision in body.lines:
        line = lines.get(decision.line_id)
        if not line:
            raise NotFoundError(f"Línea {decision.line_id} no pertenece a esta compra")
        if line["status"] != "pending":
            continue
        quantity = decision.quantity or line["quantity"]

        if decision.action == "discard":
            db.execute("UPDATE inbox_purchase_lines SET status = 'discarded' WHERE id = ?", (line["id"],))
            continue

        if decision.action == "add":
            target_id = decision.item_id or line["matched_item_id"]
            if not target_id:
                raise ValidationError(f"Indica a qué ítem sumar «{line['name']}»")
            item_service.adjust_stock(db, target_id, quantity, "reposicion", user_id, commit=False)
            new_status = "added"
        else:
            created = item_service.create_item(
                db,
                ItemCreate(
                    item_type=decision.item_type or line["item_type"] or "asset",
                    name=decision.name or line["name"],
                    brand=line["brand"],
                    model=line["model"],
                    location_id=decision.location_id,
                    quantity=quantity,
                    unit=line["unit"] or "unid",
                    condition="nuevo",
                    purchase_date=purchase["purchase_date"],
                    purchase_price=line["unit_price"],
                    notes=f"Compra en {purchase['merchant']}" if purchase["merchant"] else None,
                ),
                user_id,
                commit=False,
            )
            target_id = created["id"]
            new_status = "created"

        if body.attach_receipt:
            _copy_receipts(db, purchase_id, target_id)
        db.execute(
            "UPDATE inbox_purchase_lines SET status = ?, result_item_id = ? WHERE id = ?",
            (new_status, target_id, line["id"]),
        )

    remaining = db.execute(
        "SELECT COUNT(*) FROM inbox_purchase_lines WHERE purchase_id = ? AND status = 'pending'",
        (purchase_id,),
    ).fetchone()[0]
    if remaining == 0:
        db.execute(
            "UPDATE inbox_purchases SET status = 'imported', updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (purchase_id,),
        )
    db.commit()
    return get_purchase(db, purchase_id)


def ignore_purchase(db: sqlite3.Connection, purchase_id: int) -> dict[str, Any]:
    _purchase_row(db, purchase_id)
    db.execute(
        "UPDATE inbox_purchases SET status = 'ignored', updated_at = CURRENT_TIMESTAMP WHERE id = ?",
        (purchase_id,),
    )
    db.commit()
    return get_purchase(db, purchase_id)


async def retry_purchase(db: sqlite3.Connection, purchase_id: int) -> dict[str, Any]:
    """Runs extraction again from the stored body and files (after an AI error or a wrong reading)."""
    from app.services.ai import Blob

    purchase = _purchase_row(db, purchase_id)
    if purchase["status"] == "imported":
        raise ValidationError("Esta compra ya fue importada")
    attachments_dir = get_settings().attachments_dir
    files = []
    for f in db.execute(
        "SELECT file_path, mime_type FROM inbox_purchase_files WHERE purchase_id = ?", (purchase_id,)
    ).fetchall():
        path = attachments_dir / f["file_path"]
        if path.is_file():
            files.append(Blob(f["mime_type"], path.read_bytes()))
    result = await extract_purchase(
        purchase["subject"] or "", purchase["sender"] or "", purchase["body_text"] or "", files
    )
    store_extraction(db, purchase_id, result)
    db.commit()
    return get_purchase(db, purchase_id)


def delete_purchase(db: sqlite3.Connection, purchase_id: int) -> None:
    _purchase_row(db, purchase_id)
    files = db.execute(
        "SELECT file_path FROM inbox_purchase_files WHERE purchase_id = ?", (purchase_id,)
    ).fetchall()
    db.execute("DELETE FROM inbox_purchases WHERE id = ?", (purchase_id,))
    db.commit()
    for f in files:
        delete_attachment_file(f["file_path"])
