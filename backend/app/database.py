import logging
import sqlite3
from typing import Callable, Generator
from app.config import get_settings

logger = logging.getLogger(__name__)


SCHEMA_SQL = """
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;
PRAGMA busy_timeout = 5000;

CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    display_name TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'member' CHECK (role IN ('admin', 'member')),
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS locations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    parent_id INTEGER REFERENCES locations(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    kind TEXT NOT NULL DEFAULT 'other' CHECK (kind IN ('room', 'furniture', 'box', 'drawer', 'shelf', 'other')),
    short_code TEXT NOT NULL UNIQUE,
    nfc_uid TEXT,
    description TEXT,
    photo_path TEXT,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_locations_parent_id ON locations(parent_id);
CREATE INDEX IF NOT EXISTS idx_locations_short_code ON locations(short_code);

CREATE TABLE IF NOT EXISTS items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_type TEXT NOT NULL DEFAULT 'asset' CHECK (item_type IN ('asset', 'consumable')),
    name TEXT NOT NULL,
    brand TEXT,
    model TEXT,
    serial_number TEXT,
    barcode TEXT,
    location_id INTEGER REFERENCES locations(id) ON DELETE SET NULL,
    quantity REAL NOT NULL DEFAULT 1,
    unit TEXT NOT NULL DEFAULT 'unid',
    min_quantity REAL,
    condition TEXT NOT NULL DEFAULT 'bueno' CHECK (condition IN ('nuevo', 'bueno', 'usado', 'reparar', 'danado')),
    purchase_date TEXT,
    purchase_price REAL,
    warranty_until TEXT,
    photo_path TEXT,
    notes TEXT,
    created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_items_location_id ON items(location_id);
CREATE INDEX IF NOT EXISTS idx_items_barcode ON items(barcode);
CREATE INDEX IF NOT EXISTS idx_items_type ON items(item_type);

CREATE TABLE IF NOT EXISTS attachments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    kind TEXT NOT NULL DEFAULT 'photo' CHECK (kind IN ('photo', 'receipt', 'warranty', 'manual')),
    filename TEXT NOT NULL,
    file_path TEXT NOT NULL,
    mime_type TEXT NOT NULL,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_attachments_item_id ON attachments(item_id);

CREATE TABLE IF NOT EXISTS tags (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    color TEXT NOT NULL DEFAULT '#D97706'
);

CREATE TABLE IF NOT EXISTS item_tags (
    item_id INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
    PRIMARY KEY (item_id, tag_id)
);

CREATE TABLE IF NOT EXISTS loans (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    quantity REAL NOT NULL DEFAULT 1,
    borrower_name TEXT NOT NULL,
    borrower_contact TEXT,
    loaned_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
    loaned_at TEXT NOT NULL,
    due_date TEXT,
    returned_at TEXT,
    notes TEXT,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_loans_item_id ON loans(item_id);
CREATE INDEX IF NOT EXISTS idx_loans_returned_at ON loans(returned_at);

CREATE TABLE IF NOT EXISTS stock_movements (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    delta REAL NOT NULL,
    reason TEXT NOT NULL DEFAULT 'ajuste' CHECK (reason IN ('uso', 'reposicion', 'ajuste')),
    user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_stock_movements_item_id ON stock_movements(item_id);

CREATE VIRTUAL TABLE IF NOT EXISTS items_fts USING fts5(
    name,
    brand,
    model,
    serial_number,
    barcode,
    notes,
    content='items',
    content_rowid='id',
    tokenize='unicode61 remove_diacritics 2'
);

CREATE TRIGGER IF NOT EXISTS items_ai AFTER INSERT ON items BEGIN
    INSERT INTO items_fts(rowid, name, brand, model, serial_number, barcode, notes)
    VALUES (new.id, coalesce(new.name, ''), coalesce(new.brand, ''), coalesce(new.model, ''),
            coalesce(new.serial_number, ''), coalesce(new.barcode, ''), coalesce(new.notes, ''));
END;

CREATE TRIGGER IF NOT EXISTS items_ad AFTER DELETE ON items BEGIN
    INSERT INTO items_fts(items_fts, rowid, name, brand, model, serial_number, barcode, notes)
    VALUES ('delete', old.id, coalesce(old.name, ''), coalesce(old.brand, ''), coalesce(old.model, ''),
            coalesce(old.serial_number, ''), coalesce(old.barcode, ''), coalesce(old.notes, ''));
END;

CREATE TRIGGER IF NOT EXISTS items_au AFTER UPDATE ON items BEGIN
    INSERT INTO items_fts(items_fts, rowid, name, brand, model, serial_number, barcode, notes)
    VALUES ('delete', old.id, coalesce(old.name, ''), coalesce(old.brand, ''), coalesce(old.model, ''),
            coalesce(old.serial_number, ''), coalesce(old.barcode, ''), coalesce(old.notes, ''));
    INSERT INTO items_fts(rowid, name, brand, model, serial_number, barcode, notes)
    VALUES (new.id, coalesce(new.name, ''), coalesce(new.brand, ''), coalesce(new.model, ''),
            coalesce(new.serial_number, ''), coalesce(new.barcode, ''), coalesce(new.notes, ''));
END;
"""


def get_connection() -> sqlite3.Connection:
    settings = get_settings()
    settings.ensure_dirs()
    conn = sqlite3.connect(str(settings.db_path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn


def _migration_trigram_search(conn: sqlite3.Connection) -> None:
    """Substring/typo-tolerant index next to the word-prefix items_fts."""
    exists = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'items_search_tri'"
    ).fetchone()
    if not exists:
        create = """
            CREATE VIRTUAL TABLE items_search_tri USING fts5(
                name, brand, model, notes,
                content='items', content_rowid='id',
                tokenize='{tokenizer}'
            )
        """
        try:
            conn.execute(create.format(tokenizer="trigram remove_diacritics 1"))
        except sqlite3.OperationalError as exc:
            if "tokenize" not in str(exc) and "tokenizer" not in str(exc):
                raise
            # SQLite < 3.45 has trigram but not remove_diacritics for it.
            logger.warning("SQLite %s sin trigram remove_diacritics; se usa trigram simple", sqlite3.sqlite_version)
            conn.execute(create.format(tokenizer="trigram"))
    cols = "name, brand, model, notes"
    new_vals = "coalesce(new.name, ''), coalesce(new.brand, ''), coalesce(new.model, ''), coalesce(new.notes, '')"
    old_vals = new_vals.replace("new.", "old.")
    conn.executescript(
        f"""
        CREATE TRIGGER IF NOT EXISTS items_tri_ai AFTER INSERT ON items BEGIN
            INSERT INTO items_search_tri(rowid, {cols}) VALUES (new.id, {new_vals});
        END;
        CREATE TRIGGER IF NOT EXISTS items_tri_ad AFTER DELETE ON items BEGIN
            INSERT INTO items_search_tri(items_search_tri, rowid, {cols}) VALUES ('delete', old.id, {old_vals});
        END;
        CREATE TRIGGER IF NOT EXISTS items_tri_au AFTER UPDATE ON items BEGIN
            INSERT INTO items_search_tri(items_search_tri, rowid, {cols}) VALUES ('delete', old.id, {old_vals});
            INSERT INTO items_search_tri(rowid, {cols}) VALUES (new.id, {new_vals});
        END;
        INSERT INTO items_search_tri(items_search_tri) VALUES ('rebuild');
        """
    )


def _migration_mail_inbox(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS mail_state (
            folder TEXT PRIMARY KEY,
            uidvalidity INTEGER,
            last_uid INTEGER NOT NULL DEFAULT 0,
            last_sync_at TEXT,
            last_error TEXT
        );

        CREATE TABLE IF NOT EXISTS inbox_purchases (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            message_id TEXT NOT NULL UNIQUE,
            subject TEXT,
            sender TEXT,
            received_at TEXT,
            body_text TEXT,
            merchant TEXT,
            order_id TEXT,
            purchase_date TEXT,
            currency TEXT,
            total REAL,
            status TEXT NOT NULL DEFAULT 'pending'
                CHECK (status IN ('pending', 'imported', 'ignored', 'error')),
            error TEXT,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
            updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS idx_inbox_purchases_status ON inbox_purchases(status);

        CREATE TABLE IF NOT EXISTS inbox_purchase_lines (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            purchase_id INTEGER NOT NULL REFERENCES inbox_purchases(id) ON DELETE CASCADE,
            position INTEGER NOT NULL DEFAULT 0,
            name TEXT NOT NULL,
            brand TEXT,
            model TEXT,
            quantity REAL NOT NULL DEFAULT 1,
            unit TEXT,
            unit_price REAL,
            item_type TEXT CHECK (item_type IN ('asset', 'consumable')),
            matched_item_id INTEGER REFERENCES items(id) ON DELETE SET NULL,
            status TEXT NOT NULL DEFAULT 'pending'
                CHECK (status IN ('pending', 'created', 'added', 'discarded')),
            result_item_id INTEGER REFERENCES items(id) ON DELETE SET NULL
        );
        CREATE INDEX IF NOT EXISTS idx_inbox_lines_purchase ON inbox_purchase_lines(purchase_id);

        CREATE TABLE IF NOT EXISTS inbox_purchase_files (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            purchase_id INTEGER NOT NULL REFERENCES inbox_purchases(id) ON DELETE CASCADE,
            filename TEXT NOT NULL,
            file_path TEXT NOT NULL,
            mime_type TEXT NOT NULL
        );
        """
    )


def _migration_oauth(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS oauth_clients (
            client_id TEXT PRIMARY KEY,
            client_name TEXT NOT NULL,
            redirect_uris TEXT NOT NULL,
            client_secret_hash TEXT,
            token_endpoint_auth_method TEXT NOT NULL DEFAULT 'none',
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS oauth_codes (
            code_hash TEXT PRIMARY KEY,
            client_id TEXT NOT NULL REFERENCES oauth_clients(client_id) ON DELETE CASCADE,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            redirect_uri TEXT NOT NULL,
            code_challenge TEXT NOT NULL,
            scope TEXT NOT NULL,
            resource TEXT NOT NULL DEFAULT '',
            expires_at TEXT NOT NULL,
            used_at TEXT
        );

        CREATE TABLE IF NOT EXISTS oauth_tokens (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            client_id TEXT NOT NULL REFERENCES oauth_clients(client_id) ON DELETE CASCADE,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            code_hash TEXT,
            access_token_hash TEXT NOT NULL UNIQUE,
            refresh_token_hash TEXT NOT NULL UNIQUE,
            previous_refresh_hash TEXT,
            scope TEXT NOT NULL,
            resource TEXT NOT NULL DEFAULT '',
            expires_at TEXT NOT NULL,
            refresh_expires_at TEXT NOT NULL,
            last_used_at TEXT,
            revoked_at TEXT,
            created_at DATETIME DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS idx_oauth_tokens_user ON oauth_tokens(user_id);
        """
    )


def _migration_mail_webhook(conn: sqlite3.Connection) -> None:
    """Email arrives pushed by a Worker instead of read over IMAP; senders get learned rules."""
    columns = {r[1] for r in conn.execute("PRAGMA table_info(inbox_purchases)")}
    for column in ("original_sender", "filter_reason"):
        if column not in columns:
            conn.execute(f"ALTER TABLE inbox_purchases ADD COLUMN {column} TEXT")
    conn.executescript(
        """
        DROP TABLE IF EXISTS mail_state;

        CREATE TABLE IF NOT EXISTS mail_inbox_state (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            last_received_at TEXT,
            last_error TEXT,
            gmail_verification_code TEXT,
            gmail_verification_url TEXT,
            gmail_verification_at TEXT
        );
        INSERT OR IGNORE INTO mail_inbox_state (id) VALUES (1);

        CREATE TABLE IF NOT EXISTS mail_sender_rules (
            domain TEXT PRIMARY KEY,
            action TEXT CHECK (action IN ('allow', 'block')),  -- NULL: only counters, no rule yet
            source TEXT NOT NULL DEFAULT 'auto' CHECK (source IN ('auto', 'manual')),
            imported_count INTEGER NOT NULL DEFAULT 0,
            ignored_count INTEGER NOT NULL DEFAULT 0,
            updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
        );
        CREATE INDEX IF NOT EXISTS idx_inbox_purchases_order ON inbox_purchases(merchant, order_id);
        """
    )


def _migration_login_hardening(conn: sqlite3.Connection) -> None:
    """Revocable sessions (token_version travels in the JWT) and a TOTP second factor."""
    columns = {r[1] for r in conn.execute("PRAGMA table_info(users)")}
    for name, definition in (
        ("token_version", "INTEGER NOT NULL DEFAULT 0"),
        ("totp_secret", "TEXT"),
        ("totp_enabled", "INTEGER NOT NULL DEFAULT 0"),
        ("totp_last_step", "INTEGER NOT NULL DEFAULT 0"),
    ):
        if name not in columns:
            conn.execute(f"ALTER TABLE users ADD COLUMN {name} {definition}")
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS user_recovery_codes (
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            code_hash TEXT NOT NULL,
            PRIMARY KEY (user_id, code_hash)
        );
        """
    )


def _migration_app_settings(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS app_settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL,
            updated_at DATETIME DEFAULT CURRENT_TIMESTAMP
        );
        """
    )


# Ordered, append-only. Each entry runs once; PRAGMA user_version stores the last applied index.
# executescript() commits as it goes, so every migration must be safe to run again after a crash.
MIGRATIONS: list[Callable[[sqlite3.Connection], None]] = [
    _migration_trigram_search,
    _migration_mail_inbox,
    _migration_oauth,
    _migration_mail_webhook,
    _migration_login_hardening,
    _migration_app_settings,
]


def run_migrations(conn: sqlite3.Connection) -> None:
    current = conn.execute("PRAGMA user_version").fetchone()[0]
    for version, migration in enumerate(MIGRATIONS[current:], start=current + 1):
        logger.info("Aplicando migración de base de datos %s (%s)", version, migration.__name__)
        migration(conn)
        conn.execute(f"PRAGMA user_version = {version}")
        conn.commit()


def init_db() -> None:
    conn = get_connection()
    try:
        conn.executescript(SCHEMA_SQL)
        conn.commit()
        run_migrations(conn)
    finally:
        conn.close()


def get_db() -> Generator[sqlite3.Connection, None, None]:
    conn = get_connection()
    try:
        yield conn
    finally:
        conn.close()
