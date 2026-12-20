import sqlite3
from typing import Any, Optional

from fastapi import APIRouter, Depends

from app.auth import get_current_user
from app.database import get_db
from app.schemas import InboxImportRequest, InboxStatus, RefineRequest
from app.services import inbox as inbox_service
from app.services.mail_ingest import mail_status, sync_mailbox

router = APIRouter(prefix="/api/inbox", tags=["inbox"])


@router.get("")
def list_inbox(
    status: Optional[InboxStatus] = "pending",
    _: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> list[dict[str, Any]]:
    return inbox_service.list_purchases(db, status)


@router.get("/status")
def inbox_status(
    _: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    return mail_status(db)


@router.post("/sync")
async def sync_now(_: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return await sync_mailbox()


@router.get("/{purchase_id}")
def get_purchase(
    purchase_id: int,
    _: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    return inbox_service.get_purchase(db, purchase_id)


@router.post("/{purchase_id}/import")
def import_purchase(
    purchase_id: int,
    body: InboxImportRequest,
    user: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    return inbox_service.import_purchase(db, purchase_id, body, user["id"])


@router.post("/{purchase_id}/ignore")
def ignore_purchase(
    purchase_id: int,
    _: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    return inbox_service.ignore_purchase(db, purchase_id)


@router.post("/{purchase_id}/retry")
async def retry_purchase(
    purchase_id: int,
    _: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    return await inbox_service.retry_purchase(db, purchase_id)


@router.post("/{purchase_id}/refine")
async def refine_purchase(
    purchase_id: int,
    body: RefineRequest,
    _: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    return await inbox_service.refine_purchase(db, purchase_id, body)


@router.delete("/{purchase_id}")
def delete_purchase(
    purchase_id: int,
    _: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, str]:
    inbox_service.delete_purchase(db, purchase_id)
    return {"status": "deleted"}
