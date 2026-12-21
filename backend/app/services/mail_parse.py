"""Turns a raw RFC 822 message into the text and files the inbox stores.

Messages arrive forwarded to the service address, either by a Gmail filter
(the original From header is kept) or by hand ("Fwd:", the original sender
is only in the quoted block of the body). original_sender is the merchant's
address in both cases, when it can be told.
"""

import email
import email.policy
import re
from dataclasses import dataclass, field
from datetime import timezone
from email.message import EmailMessage
from email.utils import parseaddr, parsedate_to_datetime
from html.parser import HTMLParser
from typing import Optional

from app.config import get_settings
from app.services.media import ALLOWED_IMAGE_TYPES

MAX_BODY_CHARS = 30_000
MAX_FILES_PER_MESSAGE = 3
MIN_PLAIN_TEXT_CHARS = 200

_FORWARD_SUBJECT = re.compile(r"^\s*(fwd?|rv|reenviado|tr)\s*:", re.IGNORECASE)
_FORWARD_MARKER = re.compile(
    r"-{3,}\s*(forwarded message|mensaje reenviado|original message|mensaje original)\s*-{3,}", re.IGNORECASE
)
_QUOTED_FROM = re.compile(r"^\s*\**(?:from|de)\s*:\**\s*(.+)$", re.IGNORECASE | re.MULTILINE)


@dataclass
class ParsedMessage:
    message_id: str
    subject: str
    sender: str
    received_at: Optional[str]
    body_text: str
    original_sender: Optional[str] = None
    has_unsubscribe: bool = False
    files: list[tuple[str, str, bytes]] = field(default_factory=list)  # (filename, mime, data)


class _HtmlToText(HTMLParser):
    _BLOCK_TAGS = {"p", "div", "br", "tr", "li", "h1", "h2", "h3", "h4", "table"}

    def __init__(self) -> None:
        super().__init__()
        self.chunks: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "head"):
            self._skip += 1
        elif tag in self._BLOCK_TAGS:
            self.chunks.append("\n")
        elif tag == "td":
            self.chunks.append(" | ")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "head") and self._skip:
            self._skip -= 1

    def handle_data(self, data):
        if not self._skip:
            self.chunks.append(data)

    def text(self) -> str:
        lines = (" ".join(line.split()) for line in "".join(self.chunks).splitlines())
        return "\n".join(line for line in lines if line)


def html_to_text(html: str) -> str:
    parser = _HtmlToText()
    parser.feed(html)
    return parser.text()


def parse_message(raw: bytes) -> ParsedMessage:
    msg = email.message_from_bytes(raw, _class=EmailMessage, policy=email.policy.default)
    received_at = None
    if msg["Date"]:
        try:
            received_at = parsedate_to_datetime(str(msg["Date"])).astimezone(timezone.utc).isoformat()
        except (TypeError, ValueError):
            pass

    plain = msg.get_body(preferencelist=("plain",))
    html = msg.get_body(preferencelist=("html",))
    body = plain.get_content() if plain else ""
    if len(body.strip()) < MIN_PLAIN_TEXT_CHARS and html:
        body = html_to_text(html.get_content())

    files: list[tuple[str, str, bytes]] = []
    max_bytes = get_settings().max_attachment_bytes
    for part in msg.iter_attachments():
        mime = part.get_content_type()
        if mime != "application/pdf" and mime not in ALLOWED_IMAGE_TYPES:
            continue
        data = part.get_payload(decode=True) or b""
        if data and len(data) <= max_bytes:
            files.append((part.get_filename() or "adjunto", mime, data))
        if len(files) >= MAX_FILES_PER_MESSAGE:
            break

    sender = str(msg["From"] or "")
    message_id = str(msg["Message-ID"] or "").strip()
    if not message_id:
        # Without a Message-ID, sender + date + subject is stable enough to dedupe.
        message_id = f"<generated:{msg['From']}|{msg['Date']}|{msg['Subject']}>"
    return ParsedMessage(
        message_id=message_id,
        subject=str(msg["Subject"] or ""),
        sender=sender,
        received_at=received_at,
        body_text=body.strip()[:MAX_BODY_CHARS],
        original_sender=original_sender(sender, str(msg["Subject"] or ""), body),
        has_unsubscribe=bool(msg["List-Unsubscribe"]),
        files=files,
    )


def address(value: str) -> Optional[str]:
    """Bare lowercase address from "Name <a@b>", or None."""
    addr = parseaddr(value)[1].strip().lower()
    return addr if "@" in addr else None


def original_sender(sender: str, subject: str, body: str) -> Optional[str]:
    """The merchant's address: the quoted From of a manual forward, else the From header."""
    marker = _FORWARD_MARKER.search(body)
    if marker or _FORWARD_SUBJECT.match(subject):
        quoted = _QUOTED_FROM.search(body, marker.end() if marker else 0)
        if quoted:
            text = quoted.group(1).strip()
            # Gmail quotes "Tienda <a@b>"; some clients write "Tienda [mailto:a@b]".
            found = re.search(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+", text)
            if found:
                return found.group(0).lower()
    return address(sender)
