import sqlite3
from datetime import date
from typing import Any, Optional

from app.errors import ConflictError, NotFoundError, ValidationError
from app.schemas import LoanCreate
from app.services.locations import get_location_helpers


def list_loans(db: sqlite3.Connection, active_only: bool = False) -> list[dict[str, Any]]:
    where = "WHERE l.returned_at IS NULL" if active_only else ""
    rows = db.execute(
        f"""
        SELECT l.*, i.name AS item_name, i.brand AS item_brand, i.photo_path AS item_photo_path,
               i.location_id AS item_location_id, u.display_name AS loaned_by_name
        FROM loans l
        JOIN items i ON i.id = l.item_id
        LEFT JOIN users u ON u.id = l.loaned_by
        {where}
        ORDER BY (l.returned_at IS NOT NULL) ASC, l.loaned_at DESC, l.id DESC
        """
    ).fetchall()
    _, _, path_cache = get_location_helpers(db)
    today = date.today().isoformat()
    result = []
    for r in rows:
        d = dict(r)
        lid = d.get("item_location_id")
        d["location_path"] = path_cache.get(lid) if lid else None
        d["is_overdue"] = bool(d["returned_at"] is None and d["due_date"] and d["due_date"] < today)
        result.append(d)
    return result


def create_loan(db: sqlite3.Connection, body: LoanCreate, user_id: Optional[int]) -> dict[str, Any]:
    item = db.execute(
        "SELECT id, name, quantity FROM items WHERE id = ?", (body.item_id,)
    ).fetchone()
    if not item:
        raise NotFoundError("Ítem no encontrado")

    active_sum = db.execute(
        "SELECT COALESCE(SUM(quantity), 0) FROM loans WHERE item_id = ? AND returned_at IS NULL",
        (body.item_id,),
    ).fetchone()[0]
    if active_sum + body.quantity > float(item["quantity"]):
        raise ConflictError("Este ítem ya está prestado o no hay suficiente cantidad disponible")

    cur = db.execute(
        """
        INSERT INTO loans (item_id, quantity, borrower_name, borrower_contact, loaned_by, loaned_at, due_date, notes)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            body.item_id,
            body.quantity,
            body.borrower_name.strip(),
            body.borrower_contact.strip() if body.borrower_contact else None,
            user_id,
            body.loaned_at or date.today().isoformat(),
            body.due_date or None,
            body.notes.strip() if body.notes else None,
        ),
    )
    db.commit()
    return dict(db.execute("SELECT * FROM loans WHERE id = ?", (cur.lastrowid,)).fetchone())


def return_loan(
    db: sqlite3.Connection,
    loan_id: int,
    returned_at: Optional[str] = None,
    notes: Optional[str] = None,
) -> dict[str, Any]:
    loan = db.execute("SELECT * FROM loans WHERE id = ?", (loan_id,)).fetchone()
    if not loan:
        raise NotFoundError("Préstamo no encontrado")
    if loan["returned_at"] is not None:
        raise ValidationError("Este préstamo ya fue devuelto")

    db.execute(
        "UPDATE loans SET returned_at = ?, notes = ? WHERE id = ?",
        (
            returned_at or date.today().isoformat(),
            notes.strip() if notes else loan["notes"],
            loan_id,
        ),
    )
    db.commit()
    return dict(db.execute("SELECT * FROM loans WHERE id = ?", (loan_id,)).fetchone())
