import asyncio
import sqlite3
from typing import Any, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status

from app.auth import get_current_user
from app.config import get_settings
from app.database import get_db
from app.schemas import ItemSuggestion
from app.services import ai
from app.services.barcode import lookup_barcode_external
from app.services.items import find_by_barcode
from app.services.media import is_pdf, to_webp_bytes
from app.services.search import matching_item_ids, normalize

router = APIRouter(prefix="/api/ai", tags=["ai"])

MAX_FILES = 4
# Labels and serial plates need more pixels than the 1200 px stored photo.
CAPTURE_MAX_DIM = 1600

CAPTURE_PROMPT = """Eres el asistente de un inventario del hogar en Chile (herramientas, equipos y consumibles).
Las imágenes muestran UN producto: puede venir una foto general, su etiqueta o placa, y su boleta.
Rellena la ficha solo con lo que se ve o se deduce con seguridad; deja en null lo que no sepas.
- name: nombre genérico en español y sin la marca ("Taladro percutor", no "Bosch GSB 13 RE").
- brand y model: tal como aparecen impresos.
- serial_number y barcode: solo si los dígitos se leen completos.
- Fechas en formato YYYY-MM-DD; precios en pesos chilenos sin separadores.
- confidence: tu confianza global entre 0 y 1."""


def _match_tags(db: sqlite3.Connection, names: list[str]) -> list[int]:
    wanted = {normalize(n.strip()) for n in names if n.strip()}
    if not wanted:
        return []
    return [r["id"] for r in db.execute("SELECT id, name FROM tags") if normalize(r["name"]) in wanted]


async def _read_capture_files(files: list[UploadFile]) -> list[ai.Blob]:
    max_bytes = get_settings().max_attachment_bytes
    blobs = []
    for f in files:
        raw = await f.read()
        if not raw:
            continue
        if len(raw) > max_bytes:
            raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "Un archivo supera el límite de 15 MB")
        if is_pdf(raw, f.content_type or "", f.filename or ""):
            blobs.append(ai.Blob("application/pdf", raw))
        else:
            # Pillow off the event loop: large photos take seconds on the phone's CPU.
            webp = await asyncio.to_thread(to_webp_bytes, raw, CAPTURE_MAX_DIM)
            blobs.append(ai.Blob("image/webp", webp))
    return blobs


@router.post("/capture")
async def capture_item(
    files: list[UploadFile] = File(...),
    hint: Optional[str] = Form(default=None, max_length=500),
    _: dict[str, Any] = Depends(get_current_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    """Reads 1-4 photos (product, label, receipt) and returns a suggested item. Creates nothing."""
    if not 1 <= len(files) <= MAX_FILES:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Envía entre 1 y {MAX_FILES} archivos")
    blobs = await _read_capture_files(files)
    if not blobs:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Los archivos están vacíos")

    text = f"Pista del usuario: {hint.strip()}" if hint and hint.strip() else None
    suggestion, provider = await ai.extract(CAPTURE_PROMPT, ItemSuggestion, text=text, files=blobs)

    barcode_matches: list[dict[str, Any]] = []
    if suggestion.barcode:
        barcode_matches = find_by_barcode(db, suggestion.barcode)
        if not barcode_matches and not (suggestion.name and suggestion.brand):
            external = await lookup_barcode_external(suggestion.barcode)
            if external:
                suggestion.name = suggestion.name or external.get("name") or None
                suggestion.brand = suggestion.brand or external.get("brand")

    # Possible duplicates by name, so the user can add stock instead of a new item.
    similar_ids: list[int] = []
    if suggestion.name:
        query = " ".join(filter(None, (suggestion.name, suggestion.brand)))
        known = {i["id"] for i in barcode_matches}
        similar_ids = [i for i in matching_item_ids(db, query, limit=3) if i not in known]
    similar = []
    if similar_ids:
        ph = ",".join("?" for _ in similar_ids)
        similar = [dict(r) for r in db.execute(f"SELECT id, name, brand, model, quantity, unit FROM items WHERE id IN ({ph})", similar_ids)]

    return {
        "provider": provider,
        "suggestion": suggestion.model_dump(),
        "tag_ids": _match_tags(db, suggestion.suggested_tags),
        "barcode_matches": barcode_matches,
        "similar_items": similar,
    }
