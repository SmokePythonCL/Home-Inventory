"""Item rows as the API returns them: location path, tags and loan state attached."""

import sqlite3
from typing import Any

from app.services.locations import get_location_helpers


def items_by_ids(db: sqlite3.Connection, ids: list[int]) -> list[sqlite3.Row]:
    """Rows for ids, in the order given."""
    if not ids:
        return []
    ph = ",".join("?" for _ in ids)
    by_id = {r["id"]: r for r in db.execute(f"SELECT * FROM items WHERE id IN ({ph})", ids)}
    return [by_id[i] for i in ids if i in by_id]


def enrich_items(db: sqlite3.Connection, rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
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
        d["is_low_stock"] = d["min_quantity"] is not None and d["quantity"] <= d["min_quantity"]
        result.append(d)
    return result


