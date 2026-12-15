import csv
import io
import json
import re
import secrets
import sqlite3
from typing import Any, Optional

import openpyxl

COLUMN_ALIASES: dict[str, str] = {
    "nombre": "name",
    "name": "name",
    "producto": "name",
    "herramienta": "name",
    "item": "name",
    "tipo": "item_type",
    "type": "item_type",
    "item_type": "item_type",
    "marca": "brand",
    "brand": "brand",
    "modelo": "model",
    "model": "model",
    "serie": "serial_number",
    "serial": "serial_number",
    "serial_number": "serial_number",
    "numero_serie": "serial_number",
    "codigo_barras": "barcode",
    "barcode": "barcode",
    "ean": "barcode",
    "ubicacion": "location",
    "ubicación": "location",
    "location": "location",
    "cantidad": "quantity",
    "quantity": "quantity",
    "stock": "quantity",
    "unidad": "unit",
    "unit": "unit",
    "stock_minimo": "min_quantity",
    "min_quantity": "min_quantity",
    "minimo": "min_quantity",
    "estado": "condition",
    "condition": "condition",
    "fecha_compra": "purchase_date",
    "purchase_date": "purchase_date",
    "precio": "purchase_price",
    "purchase_price": "purchase_price",
    "garantia": "warranty_until",
    "garantía": "warranty_until",
    "warranty_until": "warranty_until",
    "notas": "notes",
    "notes": "notes",
    "descripcion": "notes",
}

VALID_CONDITIONS = {"nuevo", "bueno", "usado", "reparar", "danado"}


def _normalize_header(raw: str) -> str:
    clean = raw.strip().lower().replace(" ", "_")
    return COLUMN_ALIASES.get(clean, clean)


def parse_import_file(file_bytes: bytes, filename: str) -> list[dict[str, Any]]:
    lower = filename.lower()
    if lower.endswith(".xlsx"):
        wb = openpyxl.load_workbook(io.BytesIO(file_bytes), read_only=True, data_only=True)
        ws = wb.active
        rows_iter = ws.iter_rows(values_only=True)
        headers_raw = next(rows_iter, None)
        if not headers_raw:
            return []
        headers = [_normalize_header(str(h or "")) for h in headers_raw]
        result = []
        for row in rows_iter:
            if all(v is None or str(v).strip() == "" for v in row):
                continue
            item: dict[str, Any] = {}
            for idx, val in enumerate(row):
                if idx < len(headers) and headers[idx]:
                    item[headers[idx]] = val
            result.append(item)
        return result

    # CSV fallback
    text = file_bytes.decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    result = []
    for row in reader:
        normalized = {_normalize_header(k): v for k, v in row.items() if k}
        if any(str(v or "").strip() for v in normalized.values()):
            result.append(normalized)
    return result


def normalize_row(raw: dict[str, Any]) -> Optional[dict[str, Any]]:
    name = str(raw.get("name") or "").strip()
    if not name:
        return None

    raw_type = str(raw.get("item_type") or "").strip().lower()
    if raw_type in {"consumable", "consumible", "producto"}:
        item_type = "consumable"
    else:
        item_type = "asset"

    def _to_float(val: Any, default: Optional[float] = None) -> Optional[float]:
        if val is None or str(val).strip() == "":
            return default
        try:
            return float(str(val).replace(",", ".").strip())
        except ValueError:
            return default

    qty = _to_float(raw.get("quantity"), 1.0)
    if qty is None or qty < 0:
        qty = 1.0

    min_qty = _to_float(raw.get("min_quantity"), None)
    price = _to_float(raw.get("purchase_price"), None)

    cond = str(raw.get("condition") or "bueno").strip().lower()
    if cond not in VALID_CONDITIONS:
        cond = "bueno"

    return {
        "item_type": item_type,
        "name": name,
        "brand": str(raw.get("brand")).strip() if raw.get("brand") else None,
        "model": str(raw.get("model")).strip() if raw.get("model") else None,
        "serial_number": str(raw.get("serial_number")).strip() if raw.get("serial_number") else None,
        "barcode": str(raw.get("barcode")).strip() if raw.get("barcode") else None,
        "location": str(raw.get("location")).strip() if raw.get("location") else None,
        "quantity": qty,
        "unit": str(raw.get("unit") or "unid").strip()[:20],
        "min_quantity": min_qty,
        "condition": cond,
        "purchase_date": str(raw.get("purchase_date")).strip() if raw.get("purchase_date") else None,
        "purchase_price": price,
        "warranty_until": str(raw.get("warranty_until")).strip() if raw.get("warranty_until") else None,
        "notes": str(raw.get("notes")).strip() if raw.get("notes") else None,
    }


def _gen_short_code(db: sqlite3.Connection) -> str:
    alphabet = "abcdefghjkmnpqrstuvwxyz23456789"
    for _ in range(10):
        code = "".join(secrets.choice(alphabet) for _ in range(8))
        exists = db.execute("SELECT 1 FROM locations WHERE short_code = ?", (code,)).fetchone()
        if not exists:
            return code
    return secrets.token_hex(4)


def get_or_create_location_path(db: sqlite3.Connection, path_str: Optional[str]) -> Optional[int]:
    if not path_str or not path_str.strip():
        return None
    parts = [p.strip() for p in re.split(r"\s*(?:>|/|→)\s*", path_str.strip()) if p.strip()]
    if not parts:
        return None

    parent_id: Optional[int] = None
    for idx, part in enumerate(parts):
        if parent_id is None:
            row = db.execute(
                "SELECT id FROM locations WHERE parent_id IS NULL AND lower(name) = lower(?)",
                (part,),
            ).fetchone()
        else:
            row = db.execute(
                "SELECT id FROM locations WHERE parent_id = ? AND lower(name) = lower(?)",
                (parent_id, part),
            ).fetchone()

        if row:
            parent_id = row["id"]
        else:
            kind = "room" if idx == 0 else ("box" if idx == len(parts) - 1 else "shelf")
            code = _gen_short_code(db)
            cur = db.execute(
                "INSERT INTO locations (parent_id, name, kind, short_code) VALUES (?, ?, ?, ?)",
                (parent_id, part, kind, code),
            )
            parent_id = cur.lastrowid
    return parent_id


EXPORT_FIELDS = [
    ("id", "ID"),
    ("item_type", "Tipo"),
    ("name", "Nombre"),
    ("brand", "Marca"),
    ("model", "Modelo"),
    ("serial_number", "Serie"),
    ("barcode", "Código de barras"),
    ("location_path", "Ubicación"),
    ("quantity", "Cantidad"),
    ("unit", "Unidad"),
    ("min_quantity", "Stock mínimo"),
    ("condition", "Estado"),
    ("purchase_date", "Fecha compra"),
    ("purchase_price", "Precio"),
    ("warranty_until", "Garantía hasta"),
    ("notes", "Notas"),
]


def export_items_xlsx(items: list[dict[str, Any]]) -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Inventario"
    ws.append([label for _, label in EXPORT_FIELDS])
    for item in items:
        ws.append([item.get(key) for key, _ in EXPORT_FIELDS])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def export_items_csv(items: list[dict[str, Any]]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow([label for _, label in EXPORT_FIELDS])
    for item in items:
        writer.writerow([item.get(key) if item.get(key) is not None else "" for key, _ in EXPORT_FIELDS])
    return buf.getvalue().encode("utf-8-sig")


def export_items_json(items: list[dict[str, Any]]) -> bytes:
    return json.dumps(items, ensure_ascii=False, indent=2).encode("utf-8")
