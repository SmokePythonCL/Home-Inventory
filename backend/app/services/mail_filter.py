"""Decides, before spending an AI call, whether a received email is worth analyzing.

Order of precedence:
1. Gmail's forwarding confirmation is not a purchase: its code is kept for Settings.
2. A manual rule for the sender's domain wins.
3. An automatic rule, learned from what was imported or ignored before. An automatic
   block still lets through mail that carries an order number, so a store that sent
   three newsletters before the first purchase does not lose that purchase.
4. A keyword score for domains with no rule, which drops obvious advertising.
The AI makes the final call on everything that passes.
"""

import re
import sqlite3
import unicodedata
from dataclasses import dataclass
from typing import Literal, Optional

from app.errors import NotFoundError, ValidationError
from app.services.mail_parse import ParsedMessage, address

GMAIL_VERIFICATION_SENDER = "forwarding-noreply@google.com"
AUTO_BLOCK_AFTER_IGNORED = 3
# Forwarders' own mailboxes: the domain says nothing about the merchant.
PERSONAL_DOMAINS = {
    "gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "live.com", "yahoo.com",
    "icloud.com", "me.com", "proton.me", "protonmail.com", "superx.cl",
}
_SECOND_LEVEL = {"com", "co", "net", "org", "gob", "gov", "edu"}

_PURCHASE_WORDS = (
    "pedido", "compra", "boleta", "factura", "orden", "comprobante", "recibo", "order",
    "receipt", "invoice", "total", "despacho", "envio", "subtotal", "cantidad",
)
_PROMO_WORDS = ("oferta", "descuento", "cyber", "newsletter", "promocion", "liquidacion", "black friday", "cupon")
_ORDER_NUMBER = re.compile(
    r"(?:\b(?:pedido|orden|order|compra|boleta|factura)(?:\s+electr[oó]nica)?\b|n[°º]|#)\s*(?:n[°º.o]*\s*)?[:#]?\s*[a-z]{0,4}-?\d{3,}",
    re.IGNORECASE,
)
_DOMAIN = re.compile(r"[a-z0-9-]+(?:\.[a-z0-9-]+)+")
_GMAIL_CODE = re.compile(r"\b(\d{6,12})\b")
_GMAIL_URL = re.compile(r"https://mail(?:-settings)?\.google\.com/mail/[^\s<>\"')\]]+")

Action = Literal["analyze", "ignore", "verification"]
RuleAction = Literal["allow", "block"]


@dataclass
class Decision:
    action: Action
    reason: Optional[str] = None


def _plain(text: str) -> str:
    """Lowercase without accents, so "envío" and "envio" score the same."""
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def sender_domain(value: Optional[str]) -> Optional[str]:
    """Registrable domain of an address: notificaciones.falabella.com → falabella.com."""
    addr = address(value or "")
    if not addr:
        return None
    labels = [label for label in addr.rsplit("@", 1)[1].split(".") if label]
    if len(labels) < 2:
        return None
    keep = 3 if len(labels) >= 3 and len(labels[-1]) == 2 and labels[-2] in _SECOND_LEVEL else 2
    return ".".join(labels[-keep:])


def learnable_domain(value: Optional[str]) -> Optional[str]:
    domain = sender_domain(value)
    return domain if domain and domain not in PERSONAL_DOMAINS else None


def has_order_number(subject: str, body: str) -> bool:
    return bool(_ORDER_NUMBER.search(subject) or _ORDER_NUMBER.search(body[:5000]))


def purchase_score(parsed: ParsedMessage) -> int:
    text = _plain(f"{parsed.subject}\n{parsed.body_text[:5000]}")
    order = has_order_number(parsed.subject, parsed.body_text)
    score = sum(1 for word in _PURCHASE_WORDS if word in text)
    score -= sum(1 for word in _PROMO_WORDS if word in text)
    if order:
        score += 3
    elif parsed.has_unsubscribe:
        score -= 2
    if any(mime == "application/pdf" for _, mime, _ in parsed.files):
        score += 2  # boletas and facturas come as PDF
    return score


def gmail_verification(parsed: ParsedMessage) -> Optional[tuple[Optional[str], Optional[str]]]:
    """(code, url) when this is Gmail's forwarding confirmation, else None."""
    if address(parsed.sender) != GMAIL_VERIFICATION_SENDER:
        return None
    code = _GMAIL_CODE.search(parsed.subject) or _GMAIL_CODE.search(parsed.body_text)
    url = _GMAIL_URL.search(parsed.body_text)
    return (code.group(1) if code else None, url.group(0) if url else None)


def _rule(db: sqlite3.Connection, domain: Optional[str]) -> Optional[sqlite3.Row]:
    if not domain:
        return None
    return db.execute("SELECT * FROM mail_sender_rules WHERE domain = ?", (domain,)).fetchone()


def decide(db: sqlite3.Connection, parsed: ParsedMessage) -> Decision:
    if gmail_verification(parsed) is not None:
        return Decision("verification")
    domain = learnable_domain(parsed.original_sender)
    rule = _rule(db, domain)
    if rule and rule["action"] == "allow":
        return Decision("analyze")
    if rule and rule["action"] == "block":
        if rule["source"] == "manual":
            return Decision("ignore", f"Remitente bloqueado ({domain})")
        if not has_order_number(parsed.subject, parsed.body_text):
            return Decision("ignore", f"Remitente que solo envía publicidad ({domain})")
        return Decision("analyze")
    if purchase_score(parsed) <= 0:
        return Decision("ignore", "Parece publicidad")
    return Decision("analyze")


def record_outcome(db: sqlite3.Connection, sender: Optional[str], outcome: Literal["imported", "ignored"]) -> None:
    """Learns from a purchase that was imported or ignored. Manual rules are never changed."""
    domain = learnable_domain(sender)
    if not domain:
        return
    column = "imported_count" if outcome == "imported" else "ignored_count"
    db.execute("INSERT OR IGNORE INTO mail_sender_rules (domain) VALUES (?)", (domain,))
    db.execute(
        f"UPDATE mail_sender_rules SET {column} = {column} + 1, updated_at = CURRENT_TIMESTAMP WHERE domain = ?",
        (domain,),
    )
    db.execute(
        """
        UPDATE mail_sender_rules
        SET action = CASE
                WHEN imported_count > 0 THEN 'allow'
                WHEN ignored_count >= ? THEN 'block'
                ELSE action
            END
        WHERE domain = ? AND source = 'auto'
        """,
        (AUTO_BLOCK_AFTER_IGNORED, domain),
    )


# --- Rules as the user sees them ---


def list_rules(db: sqlite3.Connection) -> list[dict]:
    rows = db.execute(
        "SELECT * FROM mail_sender_rules WHERE action IS NOT NULL ORDER BY source DESC, domain"
    ).fetchall()
    return [dict(r) for r in rows]


def set_rule(db: sqlite3.Connection, domain: str, action: RuleAction) -> dict:
    domain = domain.strip().lower()
    if not _DOMAIN.fullmatch(domain):
        raise ValidationError("Dominio inválido")
    db.execute("INSERT OR IGNORE INTO mail_sender_rules (domain) VALUES (?)", (domain,))
    db.execute(
        "UPDATE mail_sender_rules SET action = ?, source = 'manual', updated_at = CURRENT_TIMESTAMP WHERE domain = ?",
        (action, domain),
    )
    db.commit()
    return dict(_rule(db, domain))


def delete_rule(db: sqlite3.Connection, domain: str) -> None:
    """Forgets the rule and its counters: the domain starts over as unknown."""
    if not db.execute("DELETE FROM mail_sender_rules WHERE domain = ?", (domain.strip().lower(),)).rowcount:
        raise NotFoundError("No hay regla para ese remitente")
    db.commit()
