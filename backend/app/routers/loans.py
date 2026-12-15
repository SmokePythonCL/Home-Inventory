import sqlite3
from datetime import date
from typing import Any
from fastapi import APIRouter, Depends, HTTPException, status

from app.auth import get_current_user
from app.database import get_db
from app.routers.locations import get_location_helpers
from app.schemas import LoanCreate, LoanReturnRequest

router = APIRouter(prefix="/api/loans", tags=["loans"])


@router.get("")
def list_loans(
    active_only: bool = False,
    _: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> list[dict[str, Any]]:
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
        d["is_overdue"] = bool(
            d["returned_at"] is None and d["due_date"] and d["due_date"] < today
        )
        result.append(d)
    return result


@router.post("", status_code=status.HTTP_201_CREATED)
def create_loan(
    body: LoanCreate,
    user: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    item = db.execute(
        "SELECT id, name, quantity FROM items WHERE id = ?", (body.item_id,)
    ).fetchone()
    if not item:
        raise HTTPException(status_code=404, detail="Ítem no encontrado")

    active_sum = db.execute(
        "SELECT COALESCE(SUM(quantity), 0) FROM loans WHERE item_id = ? AND returned_at IS NULL",
        (body.item_id,),
    ).fetchone()[0]

    if active_sum + body.quantity > float(item["quantity"]):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Este ítem ya está prestado o no hay suficiente cantidad disponible",
        )

    loaned_at = body.loaned_at or date.today().isoformat()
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
            user["id"],
            loaned_at,
            body.due_date or None,
            body.notes.strip() if body.notes else None,
        ),
    )
    db.commit()
    row = db.execute("SELECT * FROM loans WHERE id = ?", (cur.lastrowid,)).fetchone()
    return dict(row)


@router.post("/{loan_id}/return")
def return_loan(
    loan_id: int,
    body: LoanReturnRequest,
    _: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    loan = db.execute("SELECT * FROM loans WHERE id = ?", (loan_id,)).fetchone()
    if not loan:
        raise HTTPException(status_code=404, detail="Préstamo no encontrado")
    if loan["returned_at"] is not None:
        raise HTTPException(status_code=400, detail="Este préstamo ya fue devuelto")

    returned_at = body.returned_at or date.today().isoformat()
    notes = body.notes.strip() if body.notes else loan["notes"]
    db.execute(
        "UPDATE loans SET returned_at = ?, notes = ? WHERE id = ?",
        (returned_at, notes, loan_id),
    )
    db.commit()
    updated = db.execute("SELECT * FROM loans WHERE id = ?", (loan_id,)).fetchone()
    return dict(updated)


@router.delete("/{loan_id}")
def delete_loan(
    loan_id: int,
    _: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, str]:
    cur = db.execute("DELETE FROM loans WHERE id = ?", (loan_id,))
    db.commit()
    if cur.rowcount == 0:
        raise HTTPException(status_code=404, detail="Préstamo no encontrado")
    return {"status": "deleted"}
