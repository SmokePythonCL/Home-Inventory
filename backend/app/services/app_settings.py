"""Settings an administrator changes from the app. Anything not saved falls back to the environment."""

import sqlite3
from contextlib import closing
from dataclasses import dataclass
from typing import Optional

from app.database import get_connection

LOCAL_MODEL = "local"
GEMINI_PREFIX = "gemini:"

_AI_MODEL = "ai_model"
_AI_AUTO_CAPTURE = "ai_auto_capture"


@dataclass(frozen=True)
class AiPreferences:
    # "gemini:<model>", "local", or None to use what the environment says.
    model: Optional[str]
    # Analyze a photo as soon as it is chosen in "Agregar ítem".
    auto_capture: bool


def ai_preferences(db: Optional[sqlite3.Connection] = None) -> AiPreferences:
    if db is None:
        with closing(get_connection()) as own:
            return ai_preferences(own)
    rows = db.execute("SELECT key, value FROM app_settings WHERE key IN (?, ?)", (_AI_MODEL, _AI_AUTO_CAPTURE))
    saved = {r["key"]: r["value"] for r in rows}
    return AiPreferences(model=saved.get(_AI_MODEL), auto_capture=saved.get(_AI_AUTO_CAPTURE, "1") == "1")


def _save(db: sqlite3.Connection, key: str, value: Optional[str]) -> None:
    if value is None:
        db.execute("DELETE FROM app_settings WHERE key = ?", (key,))
    else:
        db.execute(
            """
            INSERT INTO app_settings (key, value) VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = CURRENT_TIMESTAMP
            """,
            (key, value),
        )
    db.commit()


def save_ai_model(db: sqlite3.Connection, model: Optional[str]) -> None:
    _save(db, _AI_MODEL, model)


def save_ai_auto_capture(db: sqlite3.Connection, enabled: bool) -> None:
    _save(db, _AI_AUTO_CAPTURE, "1" if enabled else "0")
