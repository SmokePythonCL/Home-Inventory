"""Second factor: time-based codes (RFC 6238, SHA-1, 6 digits, 30 s) and recovery codes."""

import base64
import hashlib
import hmac
import re
import secrets
import sqlite3
import struct
import time
from typing import Optional
from urllib.parse import quote, urlencode

STEP_SECONDS = 30
DIGITS = 6
ALLOWED_DRIFT_STEPS = 1
RECOVERY_CODES = 8


def new_secret() -> str:
    return base64.b32encode(secrets.token_bytes(20)).decode()


def code_at(secret: str, step: int, digits: int = DIGITS) -> str:
    digest = hmac.new(base64.b32decode(secret), struct.pack(">Q", step), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    number = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return str(number % 10**digits).zfill(digits)


def matching_step(secret: str, code: str, now: Optional[float] = None) -> Optional[int]:
    current = int((time.time() if now is None else now) // STEP_SECONDS)
    for step in range(current - ALLOWED_DRIFT_STEPS, current + ALLOWED_DRIFT_STEPS + 1):
        if hmac.compare_digest(code_at(secret, step), code):
            return step
    return None


def provisioning_uri(secret: str, username: str, issuer: str) -> str:
    query = urlencode({"secret": secret, "issuer": issuer}, quote_via=quote)
    return f"otpauth://totp/{quote(issuer)}:{quote(username)}?{query}"


def _hash_recovery(code: str) -> str:
    # The codes carry 50 random bits, so a fast hash is enough.
    return hashlib.sha256(code.encode()).hexdigest()


def replace_recovery_codes(db: sqlite3.Connection, user_id: int) -> list[str]:
    """New set of single-use codes; only their hashes are stored. The caller commits."""
    raw = [base64.b32encode(secrets.token_bytes(7)).decode()[:10] for _ in range(RECOVERY_CODES)]
    db.execute("DELETE FROM user_recovery_codes WHERE user_id = ?", (user_id,))
    db.executemany(
        "INSERT INTO user_recovery_codes (user_id, code_hash) VALUES (?, ?)",
        [(user_id, _hash_recovery(code)) for code in raw],
    )
    return [f"{code[:5]}-{code[5:]}" for code in raw]


def consume_code(db: sqlite3.Connection, user_id: int, code: str) -> bool:
    """Accepts a TOTP code once, or spends a recovery code. Commits when it succeeds."""
    code = re.sub(r"[\s-]", "", code).upper()
    if re.fullmatch(rf"[0-9]{{{DIGITS}}}", code):
        row = db.execute("SELECT totp_secret FROM users WHERE id = ?", (user_id,)).fetchone()
        step = matching_step(row["totp_secret"], code) if row and row["totp_secret"] else None
        if step is None:
            return False
        # The WHERE makes the check and the mark one operation: a code works once.
        used = db.execute(
            "UPDATE users SET totp_last_step = ? WHERE id = ? AND totp_last_step < ?", (step, user_id, step)
        )
    else:
        used = db.execute(
            "DELETE FROM user_recovery_codes WHERE user_id = ? AND code_hash = ?", (user_id, _hash_recovery(code))
        )
    db.commit()
    return used.rowcount == 1


def disable(db: sqlite3.Connection, user_id: int) -> None:
    db.execute(
        "UPDATE users SET totp_enabled = 0, totp_secret = NULL, totp_last_step = 0 WHERE id = ?", (user_id,)
    )
    db.execute("DELETE FROM user_recovery_codes WHERE user_id = ?", (user_id,))
