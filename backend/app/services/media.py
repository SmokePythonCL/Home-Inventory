import io
import shutil
import uuid
from pathlib import Path
from typing import Any, Optional

from PIL import Image, ImageOps

from app.config import get_settings
from app.errors import PayloadTooLargeError, ValidationError

MAX_DIMENSION = 1200
ALLOWED_IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp", "image/gif", "image/heic", "image/heif"}
ALLOWED_PDF_TYPES = {"application/pdf"}


def to_webp_bytes(raw_bytes: bytes, max_dim: int = MAX_DIMENSION) -> bytes:
    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            # Decodes large JPEGs at a reduced size: 48 MP would take 144 MB on the phone.
            img.draft("RGB", (max_dim, max_dim))
            img = ImageOps.exif_transpose(img)
            if img.mode not in ("RGB", "RGBA"):
                img = img.convert("RGB")
            img.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
            out = io.BytesIO()
            img.save(out, format="WEBP", quality=82, method=4)
            return out.getvalue()
    except Exception as exc:
        raise ValidationError(f"Imagen inválida o formato no soportado: {exc}") from exc


def save_photo_webp(raw_bytes: bytes, prefix: str = "item") -> str:
    settings = get_settings()
    settings.ensure_dirs()
    if len(raw_bytes) > settings.max_attachment_bytes:
        raise PayloadTooLargeError("La imagen supera el límite de 15 MB")
    webp_bytes = to_webp_bytes(raw_bytes)
    filename = f"{prefix}_{uuid.uuid4().hex[:12]}.webp"
    dest = settings.photos_dir / filename
    dest.write_bytes(webp_bytes)
    return filename


def delete_photo(filename: Optional[str]) -> None:
    if not filename:
        return
    settings = get_settings()
    target = (settings.photos_dir / Path(filename).name).resolve()
    if target.parent == settings.photos_dir.resolve() and target.exists():
        target.unlink()


def save_attachment(
    raw_bytes: bytes, original_filename: str, content_type: str
) -> tuple[str, str]:
    settings = get_settings()
    settings.ensure_dirs()
    if len(raw_bytes) > settings.max_attachment_bytes:
        raise PayloadTooLargeError("El archivo supera el límite de 15 MB")

    ext = Path(original_filename or "").suffix.lower()
    if is_pdf(raw_bytes, content_type, original_filename):
        filename = f"doc_{uuid.uuid4().hex[:12]}.pdf"
        dest = settings.attachments_dir / filename
        dest.write_bytes(raw_bytes)
        return filename, "application/pdf"

    if content_type in ALLOWED_IMAGE_TYPES or ext in {".jpg", ".jpeg", ".png", ".webp", ".gif"}:
        webp_bytes = to_webp_bytes(raw_bytes)
        filename = f"att_{uuid.uuid4().hex[:12]}.webp"
        dest = settings.attachments_dir / filename
        dest.write_bytes(webp_bytes)
        return filename, "image/webp"

    raise ValidationError("Solo se permiten imágenes (JPG/PNG/WebP) o documentos PDF")


def delete_attachment_file(filename: Optional[str]) -> None:
    if not filename:
        return
    settings = get_settings()
    target = (settings.attachments_dir / Path(filename).name).resolve()
    if target.parent == settings.attachments_dir.resolve() and target.exists():
        target.unlink()


def is_pdf(raw_bytes: bytes, content_type: str = "", filename: str = "") -> bool:
    return (
        content_type in ALLOWED_PDF_TYPES
        or Path(filename or "").suffix.lower() == ".pdf"
        or raw_bytes[:5] == b"%PDF-"
    )


def copy_attachment(file_path: str) -> str:
    """Copies a stored attachment under a new name, without re-encoding it."""
    settings = get_settings()
    source = (settings.attachments_dir / Path(file_path).name).resolve()
    if source.parent != settings.attachments_dir.resolve() or not source.is_file():
        raise ValidationError("Adjunto no encontrado")
    dest_name = f"{source.stem.split('_')[0]}_{uuid.uuid4().hex[:12]}{source.suffix}"
    shutil.copyfile(source, settings.attachments_dir / dest_name)
    return dest_name


def read_attachment(file_path: str) -> Optional[bytes]:
    settings = get_settings()
    source = (settings.attachments_dir / Path(file_path).name).resolve()
    if source.parent != settings.attachments_dir.resolve() or not source.is_file():
        return None
    return source.read_bytes()


def photo_to_attachment(filename: str) -> Optional[str]:
    """Copies a stored item photo into the attachments folder; None if it is missing."""
    settings = get_settings()
    settings.ensure_dirs()
    source = (settings.photos_dir / Path(filename).name).resolve()
    if source.parent != settings.photos_dir.resolve() or not source.is_file():
        return None
    dest_name = f"att_{uuid.uuid4().hex[:12]}.webp"
    shutil.copyfile(source, settings.attachments_dir / dest_name)
    return dest_name
