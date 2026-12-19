import sqlite3
from typing import Any

from fastapi import APIRouter, Depends, Query

from app.auth import get_current_user
from app.database import get_db
from app.services.search import search_all

router = APIRouter(tags=["search"])


@router.get("/api/search")
def search(
    q: str = Query(min_length=1, max_length=200),
    limit: int = Query(default=8, ge=1, le=50),
    _: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    return search_all(db, q, limit)
