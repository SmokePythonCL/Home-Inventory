import sqlite3
from datetime import date, timedelta
from typing import Any

from app.services.ai import ai_enabled
from app.services.app_settings import ai_preferences
from app.services.backup import get_backup_info


def inbox_pending_count(db: sqlite3.Connection) -> int:
    return db.execute("SELECT COUNT(*) FROM inbox_purchases WHERE status = 'pending'").fetchone()[0]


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
        "ai_auto_capture": ai_preferences(db).auto_capture,
        "inbox_pending_count": inbox_pending_count(db),
    }
