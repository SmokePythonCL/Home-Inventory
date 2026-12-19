import sqlite3
from typing import Any
from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile

from app.auth import get_current_user
from app.database import get_db
from app.services.locations import get_location_helpers
from app.services.excel import (
    export_items_csv,
    export_items_json,
    export_items_xlsx,
    get_or_create_location_path,
    normalize_row,
    parse_import_file,
)

router = APIRouter(tags=["import-export"])


@router.post("/api/import/preview")
async def preview_import(
    file: UploadFile = File(...),
    _: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    raw_bytes = await file.read()
    raw_rows = parse_import_file(raw_bytes, file.filename or "import.csv")
    normalized = []
    skipped = 0
    for r in raw_rows:
        norm = normalize_row(r)
        if norm:
            normalized.append(norm)
        else:
            skipped += 1
    return {
        "total": len(normalized),
        "skipped": skipped,
        "preview": normalized[:25],
    }


@router.post("/api/import/commit")
async def commit_import(
    file: UploadFile = File(...),
    user: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    raw_bytes = await file.read()
    raw_rows = parse_import_file(raw_bytes, file.filename or "import.csv")
    imported = 0
    skipped = 0

    for r in raw_rows:
        norm = normalize_row(r)
        if not norm:
            skipped += 1
            continue
        loc_id = get_or_create_location_path(db, norm.pop("location", None))
        cur = db.execute(
            """
            INSERT INTO items (
                item_type, name, brand, model, serial_number, barcode,
                location_id, quantity, unit, min_quantity, condition,
                purchase_date, purchase_price, warranty_until, notes, created_by
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                norm["item_type"],
                norm["name"],
                norm["brand"],
                norm["model"],
                norm["serial_number"],
                norm["barcode"],
                loc_id,
                norm["quantity"],
                norm["unit"],
                norm["min_quantity"],
                norm["condition"],
                norm["purchase_date"],
                norm["purchase_price"],
                norm["warranty_until"],
                norm["notes"],
                user["id"],
            ),
        )
        if norm["quantity"] > 0:
            db.execute(
                "INSERT INTO stock_movements (item_id, delta, reason, user_id) VALUES (?, ?, 'reposicion', ?)",
                (cur.lastrowid, norm["quantity"], user["id"]),
            )
        imported += 1

    db.commit()
    return {"imported": imported, "skipped": skipped}


@router.get("/api/export/{fmt}")
def export_inventory(
    fmt: str,
    _: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> Response:
    fmt = fmt.lower()
    if fmt not in ("xlsx", "csv", "json"):
        raise HTTPException(status_code=400, detail="Formato debe ser xlsx, csv o json")

    _, _, path_cache = get_location_helpers(db)
    rows = db.execute("SELECT * FROM items ORDER BY id ASC").fetchall()
    items = []
    for r in rows:
        d = dict(r)
        d["location_path"] = path_cache.get(d["location_id"]) if d["location_id"] else ""
        items.append(d)

    if fmt == "xlsx":
        content = export_items_xlsx(items)
        return Response(
            content=content,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": 'attachment; filename="inventario.xlsx"'},
        )
    if fmt == "csv":
        content = export_items_csv(items)
        return Response(
            content=content,
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="inventario.csv"'},
        )
    content = export_items_json(items)
    return Response(
        content=content,
        media_type="application/json; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="inventario.json"'},
    )
