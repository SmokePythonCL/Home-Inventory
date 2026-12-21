"""Receives purchase emails pushed by the Cloudflare Email Worker (mail-worker/).

The Worker posts each raw message signed with MAIL_WEBHOOK_SECRET. The message is
stored at once and answered 202; filtering and the AI analysis run afterwards, so
a slow model never makes the Worker time out and queue a retry. A retry of the same
message is recognized by its Message-ID and answered 200 without storing it again.
"""

import asyncio
import hashlib
import hmac
import logging
import sqlite3
import time
from datetime import datetime, timezone
from typing import Any, Literal, Optional

from app.config import get_settings
from app.database import get_connection
from app.errors import DomainError
from app.services import ai, inbox, mail_filter
from app.services.mail_parse import ParsedMessage, parse_message
from app.services.stats import inbox_pending_count

logger = logging.getLogger(__name__)

MAX_RAW_BYTES = 15 * 1024 * 1024
SIGNATURE_MAX_SKEW_SECONDS = 300


class SignatureError(DomainError):
    status_code = 401


def verify_signature(secret: str, timestamp: Optional[str], signature: Optional[str], body: bytes) -> None:
    """HMAC-SHA256 over "<timestamp>.<body>", hex. Old timestamps are refused to limit replays."""
    if not timestamp or not signature:
        raise SignatureError("Falta la firma")
    try:
        sent_at = int(timestamp)
    except ValueError:
        raise SignatureError("Firma inválida") from None
    if abs(time.time() - sent_at) > SIGNATURE_MAX_SKEW_SECONDS:
        raise SignatureError("Firma vencida")
    expected = hmac.new(secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature.strip().lower()):
        raise SignatureError("Firma inválida")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _save_state(db: sqlite3.Connection, **values: Any) -> None:
    db.execute("INSERT OR IGNORE INTO mail_inbox_state (id) VALUES (1)")
    sets = ", ".join(f"{k} = ?" for k in values)
    db.execute(f"UPDATE mail_inbox_state SET {sets} WHERE id = 1", list(values.values()))
    db.commit()


Received = Literal["created", "duplicate", "verification"]


def receive(db: sqlite3.Connection, raw: bytes) -> tuple[Received, Optional[int], ParsedMessage]:
    """Stores one message. Returns what happened, the purchase id to process (if any) and the parse."""
    parsed = parse_message(raw)
    verification = mail_filter.gmail_verification(parsed)
    if verification is not None:
        code, url = verification
        _save_state(
            db, last_received_at=_now(), gmail_verification_code=code,
            gmail_verification_url=url, gmail_verification_at=_now(),
        )
        return "verification", None, parsed
    purchase_id = inbox.create_from_message(db, parsed)
    _save_state(db, last_received_at=_now(), last_error=None)
    return ("created" if purchase_id is not None else "duplicate"), purchase_id, parsed


async def process(purchase_id: int, parsed: ParsedMessage) -> None:
    """Filter, then AI. Runs after the webhook answered, on its own connection."""
    db = get_connection()
    try:
        decision = mail_filter.decide(db, parsed)
        if decision.action == "ignore":
            inbox.mark_ignored(db, purchase_id, decision.reason)
            return
        await inbox.analyze(db, purchase_id)
        status = db.execute("SELECT status FROM inbox_purchases WHERE id = ?", (purchase_id,)).fetchone()["status"]
        if status == "ignored":
            # What the AI rejected counts towards auto-blocking that sender; filtered mail does not.
            mail_filter.record_outcome(db, parsed.original_sender, "ignored")
            db.commit()
        else:
            inbox.ignore_if_same_order(db, purchase_id)
    except Exception:
        # The message stays stored as 'error' and can be retried from the inbox.
        logger.exception("Falló el procesamiento del correo %s", purchase_id)
        _save_state(db, last_error="Falló el procesamiento de un correo; revisa los logs")
    finally:
        db.close()


def mail_status(db: sqlite3.Connection) -> dict[str, Any]:
    settings = get_settings()
    state = db.execute("SELECT * FROM mail_inbox_state WHERE id = 1").fetchone()
    state = dict(state) if state else {}
    return {
        "enabled": settings.mail_enabled,
        "ai_enabled": ai.ai_enabled(),
        "address": settings.mail_address or None,
        "retention_days": settings.mail_retention_days,
        "last_received_at": state.get("last_received_at"),
        "last_error": state.get("last_error"),
        "gmail_verification": (
            {
                "code": state.get("gmail_verification_code"),
                "url": state.get("gmail_verification_url"),
                "received_at": state.get("gmail_verification_at"),
            }
            if state.get("gmail_verification_at")
            else None
        ),
        "pending_count": inbox_pending_count(db),
    }


def dismiss_verification(db: sqlite3.Connection) -> None:
    _save_state(db, gmail_verification_code=None, gmail_verification_url=None, gmail_verification_at=None)


async def retention_loop() -> None:
    """Daily purge of reviewed mail older than MAIL_RETENTION_DAYS."""
    while True:
        db = get_connection()
        try:
            removed = inbox.purge_reviewed(db, get_settings().mail_retention_days)
            if removed:
                logger.info("Correos procesados borrados por antigüedad: %s", removed)
        except Exception:
            logger.exception("Falló la limpieza de correos antiguos")
        finally:
            db.close()
        await asyncio.sleep(24 * 3600)
