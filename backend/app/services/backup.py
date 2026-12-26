import logging
import os
import shutil
import sqlite3
import tempfile
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from app.config import get_settings

logger = logging.getLogger(__name__)

BACKUP_FILENAME = "inventory-backup-latest.zip"
WEEK_SECONDS = 7 * 24 * 3600


def get_backup_path() -> Path:
    settings = get_settings()
    settings.ensure_dirs()
    return settings.backups_dir / BACKUP_FILENAME


def get_backup_info() -> dict[str, Any]:
    path = get_backup_path()
    if not path.exists():
        return {
            "exists": False,
            "filename": BACKUP_FILENAME,
            "size_bytes": 0,
            "updated_at": None,
            "age_days": None,
        }
    stat = path.stat()
    updated_dt = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc)
    age_days = round((time.time() - stat.st_mtime) / 86400, 2)
    return {
        "exists": True,
        "filename": BACKUP_FILENAME,
        "size_bytes": stat.st_size,
        "updated_at": updated_dt.isoformat(),
        "age_days": age_days,
    }


def create_backup_zip() -> Path:
    settings = get_settings()
    settings.ensure_dirs()
    dest = get_backup_path()

    with tempfile.TemporaryDirectory(dir=str(settings.backups_dir)) as tmp_dir:
        tmp_path = Path(tmp_dir)
        tmp_db = tmp_path / "inventory.db"

        src_conn = sqlite3.connect(str(settings.db_path))
        dst_conn = sqlite3.connect(str(tmp_db))
        try:
            src_conn.backup(dst_conn)
        finally:
            dst_conn.close()
            src_conn.close()

        tmp_zip = settings.backups_dir / f".tmp-{BACKUP_FILENAME}"
        with zipfile.ZipFile(tmp_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.write(tmp_db, arcname="inventory.db")

            for folder_name, folder_path in (
                ("photos", settings.photos_dir),
                ("attachments", settings.attachments_dir),
            ):
                if folder_path.exists():
                    for file_path in sorted(folder_path.iterdir()):
                        if file_path.is_file():
                            zf.write(file_path, arcname=f"{folder_name}/{file_path.name}")

        os.replace(tmp_zip, dest)
    return dest


def maybe_run_weekly_backup() -> Optional[Path]:
    dest = get_backup_path()
    settings = get_settings()
    if not settings.db_path.exists():
        return None
    if not dest.exists():
        return create_backup_zip()
    age = time.time() - dest.stat().st_mtime
    if age >= WEEK_SECONDS:
        return create_backup_zip()
    return None


def _safe_extract_zip(zip_path: Path, target_dir: Path) -> None:
    target_root = target_dir.resolve()
    with zipfile.ZipFile(zip_path, "r") as zf:
        for info in zf.infolist():
            member_path = (target_root / info.filename).resolve()
            if member_path != target_root and target_root not in member_path.parents:
                raise ValueError("El archivo ZIP contiene rutas inválidas")
        zf.extractall(target_root)


def _replace_dir_contents(src_dir: Path, dst_dir: Path) -> int:
    dst_dir.mkdir(parents=True, exist_ok=True)
    for existing in list(dst_dir.iterdir()):
        if existing.is_file() or existing.is_symlink():
            existing.unlink()
        elif existing.is_dir():
            shutil.rmtree(existing)
    count = 0
    if src_dir.exists() and src_dir.is_dir():
        for item in src_dir.iterdir():
            if item.is_file():
                shutil.copy2(item, dst_dir / item.name)
                count += 1
    return count


def restore_backup_zip(zip_bytes: bytes) -> dict[str, int]:
    settings = get_settings()
    settings.ensure_dirs()

    with tempfile.TemporaryDirectory(dir=str(settings.backups_dir)) as tmp_dir:
        tmp_path = Path(tmp_dir)
        uploaded_zip = tmp_path / "uploaded.zip"
        uploaded_zip.write_bytes(zip_bytes)

        extract_dir = tmp_path / "extracted"
        extract_dir.mkdir()
        try:
            _safe_extract_zip(uploaded_zip, extract_dir)
        except zipfile.BadZipFile as exc:
            raise ValueError("El archivo subido no es un ZIP válido") from exc

        candidate_db = extract_dir / "inventory.db"
        if not candidate_db.is_file():
            raise ValueError("El respaldo no contiene inventory.db")

        check_conn = sqlite3.connect(str(candidate_db))
        try:
            integrity = check_conn.execute("PRAGMA integrity_check").fetchone()
            if not integrity or integrity[0] != "ok":
                raise ValueError("La base de datos del respaldo está corrupta")
            tables = {
                r[0]
                for r in check_conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            if not {"users", "locations", "items"}.issubset(tables):
                raise ValueError("El respaldo no corresponde a un inventario válido")
            items_count = check_conn.execute("SELECT COUNT(*) FROM items").fetchone()[0]
        except sqlite3.DatabaseError as exc:
            raise ValueError("El archivo inventory.db no es una base SQLite válida") from exc
        finally:
            check_conn.close()

        # Guardar respaldo de seguridad antes de sobrescribir
        if settings.db_path.exists():
            try:
                create_backup_zip()
            except Exception:
                logger.exception("No se pudo crear el respaldo de seguridad previo a restaurar")

        src_conn = sqlite3.connect(str(candidate_db))
        dst_conn = sqlite3.connect(str(settings.db_path))
        try:
            src_conn.backup(dst_conn)
        finally:
            dst_conn.close()
            src_conn.close()

        # A backup from an older version lacks newer tables and indexes.
        from app.auth import end_sessions
        from app.database import init_db

        init_db()
        # A backup may hold OAuth grants revoked since it was taken: every assistant re-authorizes.
        conn = sqlite3.connect(str(settings.db_path))
        try:
            conn.execute("DELETE FROM oauth_tokens")
            conn.execute("DELETE FROM oauth_codes")
            # Same for browser sessions: one closed after the backup must not come back.
            end_sessions(conn)
            conn.commit()
        finally:
            conn.close()

        restored_photos = _replace_dir_contents(extract_dir / "photos", settings.photos_dir)
        restored_attachments = _replace_dir_contents(
            extract_dir / "attachments", settings.attachments_dir
        )

    return {
        "items_count": int(items_count),
        "restored_photos": restored_photos,
        "restored_attachments": restored_attachments,
    }
