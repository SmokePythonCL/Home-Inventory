import base64
import io
import json
import uuid
from pathlib import Path
from typing import Any, Optional

import httpx
from fastapi import HTTPException, status
from PIL import Image, ImageOps

from app.config import get_settings

MAX_DIMENSION = 1200
ALLOWED_IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp", "image/gif", "image/heic", "image/heif"}
ALLOWED_PDF_TYPES = {"application/pdf"}


def _to_webp_bytes(raw_bytes: bytes, max_dim: int = MAX_DIMENSION) -> bytes:
    try:
        with Image.open(io.BytesIO(raw_bytes)) as img:
            img = ImageOps.exif_transpose(img)
            if img.mode not in ("RGB", "RGBA"):
                img = img.convert("RGB")
            img.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
            out = io.BytesIO()
            img.save(out, format="WEBP", quality=82, method=4)
            return out.getvalue()
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Imagen inválida o formato no soportado: {exc}",
        ) from exc


def save_photo_webp(raw_bytes: bytes, prefix: str = "item") -> str:
    settings = get_settings()
    settings.ensure_dirs()
    if len(raw_bytes) > settings.max_attachment_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail="La imagen supera el límite de 15 MB",
        )
    webp_bytes = _to_webp_bytes(raw_bytes)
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
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail="El archivo supera el límite de 15 MB",
        )

    ext = Path(original_filename or "").suffix.lower()
    is_pdf = content_type in ALLOWED_PDF_TYPES or ext == ".pdf" or raw_bytes[:4] == b"%PDF"
    if is_pdf:
        filename = f"doc_{uuid.uuid4().hex[:12]}.pdf"
        dest = settings.attachments_dir / filename
        dest.write_bytes(raw_bytes)
        return filename, "application/pdf"

    if content_type in ALLOWED_IMAGE_TYPES or ext in {".jpg", ".jpeg", ".png", ".webp", ".gif"}:
        webp_bytes = _to_webp_bytes(raw_bytes)
        filename = f"att_{uuid.uuid4().hex[:12]}.webp"
        dest = settings.attachments_dir / filename
        dest.write_bytes(webp_bytes)
        return filename, "image/webp"

    raise HTTPException(
        status_code=status.HTTP_400_BAD_REQUEST,
        detail="Solo se permiten imágenes (JPG/PNG/WebP) o documentos PDF",
    )


def delete_attachment_file(filename: Optional[str]) -> None:
    if not filename:
        return
    settings = get_settings()
    target = (settings.attachments_dir / Path(filename).name).resolve()
    if target.parent == settings.attachments_dir.resolve() and target.exists():
        target.unlink()


async def analyze_photo_vlm(raw_bytes: bytes) -> Optional[dict[str, Any]]:
    settings = get_settings()
    if not settings.local_vlm_base_url:
        return None

    b64 = base64.b64encode(_to_webp_bytes(raw_bytes, max_dim=800)).decode("ascii")
    url = settings.local_vlm_base_url.rstrip("/") + "/chat/completions"
    headers = {"Content-Type": "application/json"}
    if settings.local_vlm_api_key:
        headers["Authorization"] = f"Bearer {settings.local_vlm_api_key}"

    payload = {
        "model": settings.local_vlm_model or "default",
        "messages": [
            {
                "role": "user",
                "content": [
                    {
                        "type": "text",
                        "text": (
                            "Identifica este objeto del hogar o herramienta. "
                            "Responde SOLO JSON válido con las claves: "
                            "name, brand, model, item_type ('asset' o 'consumable'), notes."
                        ),
                    },
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:image/webp;base64,{b64}"},
                    },
                ],
            }
        ],
        "temperature": 0.2,
    }

    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.post(url, json=payload, headers=headers)
            resp.raise_for_status()
            data = resp.json()
            content = data["choices"][0]["message"]["content"]
            return json.loads(content)
    except Exception:
        return None
