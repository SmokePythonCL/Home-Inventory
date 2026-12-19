import sqlite3
from typing import Any
from fastapi import APIRouter, Depends, HTTPException, status

from app.auth import get_current_user
from app.database import get_db
from app.schemas import LoanCreate, LoanReturnRequest
from app.services import loans as loan_service

router = APIRouter(prefix="/api/loans", tags=["loans"])


@router.get("")
def list_loans(
    active_only: bool = False,
    _: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> list[dict[str, Any]]:
    return loan_service.list_loans(db, active_only)


@router.post("", status_code=status.HTTP_201_CREATED)
def create_loan(
    body: LoanCreate,
    user: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    return loan_service.create_loan(db, body, user["id"])


@router.post("/{loan_id}/return")
def return_loan(
    loan_id: int,
    body: LoanReturnRequest,
    _: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    return loan_service.return_loan(db, loan_id, body.returned_at, body.notes)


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
