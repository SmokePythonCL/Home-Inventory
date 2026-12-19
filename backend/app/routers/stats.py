import sqlite3
from datetime import date, timedelta
from typing import Any
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from fastapi.responses import FileResponse

from app.auth import get_current_user, require_admin
from app.database import get_db
from app.services.ai import ai_enabled
from app.services.backup import (
    create_backup_zip,
    get_backup_info,
    get_backup_path,
    restore_backup_zip,
)

router = APIRouter(tags=["stats-backup"])


@router.get("/api/stats")
def get_stats(
    _: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    return compute_stats(db)


def compute_stats(db: sqlite3.Connection) -> dict[str, Any]:
    total_items = db.execute("SELECT COUNT(*) FROM items").fetchone()[0]
    assets_count = db.execute(
        "SELECT COUNT(*) FROM items WHERE item_type = 'asset'"
    ).fetchone()[0]
    consumables_count = db.execute(
        "SELECT COUNT(*) FROM items WHERE item_type = 'consumable'"
    ).fetchone()[0]
    locations_count = db.execute("SELECT COUNT(*) FROM locations").fetchone()[0]
    low_stock_count = db.execute(
        "SELECT COUNT(*) FROM items WHERE min_quantity IS NOT NULL AND quantity <= min_quantity"
    ).fetchone()[0]
    active_loans_count = db.execute(
        "SELECT COUNT(*) FROM loans WHERE returned_at IS NULL"
    ).fetchone()[0]

    today = date.today().isoformat()
    in_60_days = (date.today() + timedelta(days=60)).isoformat()
    expiring_warranties = [
        dict(r)
        for r in db.execute(
            """
            SELECT id, name, brand, warranty_until
            FROM items
            WHERE warranty_until IS NOT NULL
              AND warranty_until != ''
              AND warranty_until >= ?
              AND warranty_until <= ?
            ORDER BY warranty_until ASC
            LIMIT 10
            """,
            (today, in_60_days),
        ).fetchall()
    ]

    return {
        "total_items": total_items,
        "assets_count": assets_count,
        "consumables_count": consumables_count,
        "locations_count": locations_count,
        "low_stock_count": low_stock_count,
        "active_loans_count": active_loans_count,
        "expiring_warranties": expiring_warranties,
        "backup": get_backup_info(),
        "ai_enabled": ai_enabled(),
        "inbox_pending_count": db.execute(
            "SELECT COUNT(*) FROM inbox_purchases WHERE status = 'pending'"
        ).fetchone()[0],
    }


@router.post("/api/backup/run")
def run_backup(_: dict[str, Any] = Depends(require_admin)) -> dict[str, Any]:
    create_backup_zip()
    return get_backup_info()


@router.get("/api/backup/download")
def download_backup(_: dict[str, Any] = Depends(require_admin)) -> FileResponse:
    path = get_backup_path()
    if not path.exists():
        create_backup_zip()
    return FileResponse(
        path=str(path),
        media_type="application/zip",
        filename="inventory-backup-latest.zip",
    )


@router.post("/api/backup/restore")
async def restore_backup(
    file: UploadFile = File(...),
    _: dict[str, Any] = Depends(require_admin),
) -> dict[str, Any]:
    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="El archivo está vacío",
        )
    try:
        summary = restore_backup_zip(raw_bytes)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc
    return {"status": "restored", **summary}
