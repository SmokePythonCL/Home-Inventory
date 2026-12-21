import sqlite3
from typing import Any, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, Request
from fastapi.responses import JSONResponse

from app.auth import get_current_user, require_admin
from app.config import get_settings
from app.database import get_db
from app.errors import NotFoundError, PayloadTooLargeError
from app.schemas import InboxImportRequest, InboxStatus, RefineRequest, SenderRuleUpdate
from app.services import inbox as inbox_service
from app.services import mail_filter, mail_ingest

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
    return mail_ingest.mail_status(db)


async def _read_limited(request: Request, limit: int) -> bytes:
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > limit:
        raise PayloadTooLargeError("Correo demasiado grande")
    chunks, size = [], 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            raise PayloadTooLargeError("Correo demasiado grande")
        chunks.append(chunk)
    return b"".join(chunks)


@router.post("/email", include_in_schema=False)
async def receive_email(
    request: Request,
    background: BackgroundTasks,
    db: sqlite3.Connection = Depends(get_db),
) -> JSONResponse:
    """Webhook for the Cloudflare Email Worker. Authenticated by HMAC, not by session."""
    secret = get_settings().mail_webhook_secret
    if not secret:
        raise NotFoundError("Not Found")
    raw = await _read_limited(request, mail_ingest.MAX_RAW_BYTES)
    mail_ingest.verify_signature(
        secret,
        request.headers.get("x-inventory-timestamp"),
        request.headers.get("x-inventory-signature"),
        raw,
    )
    result, purchase_id, parsed = mail_ingest.receive(db, raw)
    if purchase_id is not None:
        background.add_task(mail_ingest.process, purchase_id, parsed)
        return JSONResponse({"status": result, "id": purchase_id}, status_code=202)
    return JSONResponse({"status": result}, status_code=200)


@router.delete("/verification")
def dismiss_verification(
    _: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, str]:
    mail_ingest.dismiss_verification(db)
    return {"status": "ok"}


@router.get("/senders")
def list_senders(
    _: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> list[dict[str, Any]]:
    return mail_filter.list_rules(db)


@router.put("/senders/{domain}")
def set_sender_rule(
    domain: str,
    body: SenderRuleUpdate,
    _: dict[str, Any] = Depends(require_admin),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    return mail_filter.set_rule(db, domain, body.action)


@router.delete("/senders/{domain}")
def delete_sender_rule(
    domain: str,
    _: dict[str, Any] = Depends(require_admin),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, str]:
    mail_filter.delete_rule(db, domain)
    return {"status": "deleted"}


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
