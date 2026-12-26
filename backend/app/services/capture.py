"""Reads photos into item suggestions: one photo can hold one object or many."""

import asyncio
import base64
import io
import math
import sqlite3
from dataclasses import dataclass
from typing import Any, Optional

from PIL import Image, ImageOps

from app.config import get_settings
from app.errors import PayloadTooLargeError, ValidationError
from app.schemas import CaptureResult, DetectedItem, ItemSuggestion
from app.services import ai
from app.services.barcode import lookup_barcode_external
from app.services.items import find_by_barcode
from app.services.media import MAX_DIMENSION, is_pdf, to_webp_bytes
from app.services.search import matching_item_ids, normalize

MAX_FILES = 4
MAX_ITEMS = 20
# Labels and serial plates need more pixels than the 1200 px stored photo.
MODEL_MAX_DIM = 2048
# Leaves time for a second model before the tunnel cuts the request at 100 s.
CAPTURE_TIMEOUT_SECONDS = 55

# Crops are cut from the photo reduced to about this size; it is never enlarged.
CROP_SOURCE_DIM = 4096
CROP_MARGIN = 0.06
# Below this share of the photo a box is more likely a mistake than an object.
MIN_CROP_SHARE = 0.03

FIELD_RULES = """Rellena cada ficha solo con lo que se ve o se deduce con seguridad; deja en null lo que no sepas.
- name: nombre genérico en español y sin la marca ("Taladro percutor", no "Bosch GSB 13 RE").
- brand y model: tal como aparecen impresos.
- serial_number y barcode: solo si los dígitos se leen completos.
- Fechas en formato YYYY-MM-DD; precios en pesos chilenos sin separadores.
- confidence: tu confianza global entre 0 y 1."""

ASSISTANT_ROLE = "Eres el asistente de un inventario del hogar en Chile (herramientas, equipos y consumibles)."

CAPTURE_PROMPT = f"""{ASSISTANT_ROLE}
Identifica los objetos que el usuario quiere inventariar y devuelve un elemento de items por cada uno.
- Varias imágenes pueden mostrar el MISMO producto (foto general, etiqueta o placa, boleta): eso es un solo elemento.
- Objetos distintos son elementos distintos, aunque estén en la misma foto. Ordénalos de izquierda a derecha y de arriba abajo.
- Objetos idénticos son un solo elemento con quantity igual a cuántos hay.
- Un maletín, set o caja con sus piezas es un solo elemento, y también un montón o frasco de piezas sueltas iguales.
- Ignora el fondo, los muebles, las manos y lo que solo aparezca cortado en el borde.
- photo_index: índice (desde 0) de la imagen donde mejor se ve el objeto.
- box_2d: su caja en esa imagen, [ymin, xmin, ymax, xmax] de 0 a 1000, que lo contenga completo.
- Si no hay nada que inventariar, items vacío.
{FIELD_RULES}"""

SINGLE_RULE = """
IMPORTANTE: el usuario confirmó que todas las imágenes muestran UN solo producto. Devuelve exactamente un elemento."""

REFINE_PROMPT = f"""{ASSISTANT_ROLE}
Las imágenes muestran UN producto: puede venir una foto general, su etiqueta o placa, y su boleta.
{FIELD_RULES}"""


@dataclass
class CaptureFile:
    data: bytes
    content_type: str
    filename: str

    @property
    def is_pdf(self) -> bool:
        return is_pdf(self.data, self.content_type, self.filename)


async def to_blobs(files: list[CaptureFile]) -> list[ai.Blob]:
    blobs = []
    for f in files:
        if len(f.data) > get_settings().max_attachment_bytes:
            raise PayloadTooLargeError("Un archivo supera el límite de 15 MB")
        if f.is_pdf:
            blobs.append(ai.Blob("application/pdf", f.data))
        else:
            # Pillow off the event loop: large photos take seconds on the phone's CPU.
            blobs.append(ai.Blob("image/webp", await asyncio.to_thread(to_webp_bytes, f.data, MODEL_MAX_DIM)))
    return blobs


def crop_area(box: Optional[list[float]], width: int, height: int) -> Optional[tuple[int, int, int, int]]:
    """Pixels (left, top, right, bottom) of a 0-1000 [ymin, xmin, ymax, xmax] box with margin, or None if unusable."""
    if not box or len(box) != 4 or not all(math.isfinite(v) for v in box):
        return None
    ymin, xmin, ymax, xmax = (min(max(v, 0), 1000) / 1000 for v in box)
    if ymax - ymin < MIN_CROP_SHARE or xmax - xmin < MIN_CROP_SHARE:
        return None
    dy, dx = (ymax - ymin) * CROP_MARGIN, (xmax - xmin) * CROP_MARGIN
    left, top = int(max(xmin - dx, 0) * width), int(max(ymin - dy, 0) * height)
    right, bottom = round(min(xmax + dx, 1) * width), round(min(ymax + dy, 1) * height)
    return (left, top, right, bottom) if right > left and bottom > top else None


def crop_photo(raw: bytes, boxes: list[Optional[list[float]]]) -> list[Optional[str]]:
    """One data: URL per box, cut from the original photo. None where the whole photo should be used."""
    with Image.open(io.BytesIO(raw)) as opened:
        # A 48 MP JPEG would take 144 MB decoded; the server is a phone.
        opened.draft("RGB", (CROP_SOURCE_DIM, CROP_SOURCE_DIM))
        # The model saw the photo upright, so its boxes refer to the rotated image.
        img = ImageOps.exif_transpose(opened)
        if img.mode not in ("RGB", "RGBA"):
            img = img.convert("RGB")
    crops: list[Optional[str]] = []
    for box in boxes:
        area = crop_area(box, img.width, img.height)
        if area is None:
            crops.append(None)
            continue
        crop = img.crop(area)
        crop.thumbnail((MAX_DIMENSION, MAX_DIMENSION), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        crop.save(buf, format="WEBP", quality=82, method=4)
        crops.append("data:image/webp;base64," + base64.b64encode(buf.getvalue()).decode())
    return crops


async def _crops(files: list[CaptureFile], items: list[DetectedItem]) -> list[Optional[str]]:
    result: list[Optional[str]] = [None] * len(items)
    for index, f in enumerate(files):
        mine = [i for i, item in enumerate(items) if item.photo_index == index]
        if not mine:
            continue
        if all(items[i].box_2d is None for i in mine):
            continue
        crops = await asyncio.to_thread(crop_photo, f.data, [items[i].box_2d for i in mine])
        for i, crop in zip(mine, crops):
            result[i] = crop
    return result


async def capture(
    db: sqlite3.Connection, files: list[CaptureFile], hint: Optional[str] = None, single: bool = False
) -> dict[str, Any]:
    """Detects the objects in 1-4 files and suggests an item for each. Creates nothing."""
    # Refused rather than skipped: photo_index counts the files as they were sent.
    if not files or not all(f.data for f in files):
        raise ValidationError("Hay un archivo vacío")
    blobs = await to_blobs(files)
    text = f"Pista del usuario: {hint.strip()}" if hint and hint.strip() else None
    result, provider = await ai.extract(
        CAPTURE_PROMPT + (SINGLE_RULE if single else ""),
        CaptureResult, text=text, files=blobs, timeout=CAPTURE_TIMEOUT_SECONDS,
    )
    del blobs  # the crops need the memory more
    items = result.items[: 1 if single else MAX_ITEMS]
    pictures = [i for i, f in enumerate(files) if not f.is_pdf]
    for item in items:
        if item.photo_index not in pictures:
            # An item read from the receipt, or a wrong index: show the first photo, uncropped.
            item.photo_index, item.box_2d = (pictures[0] if pictures else 0), None
    # A single object keeps the photo as it was taken.
    photos = await _crops(files, items) if len(items) > 1 else [None] * len(items)
    matches = await asyncio.gather(*(with_matches(db, item) for item in items))
    return {
        "provider": provider,
        "items": [
            {**match, "photo_index": item.photo_index, "photo": photo}
            for item, match, photo in zip(items, matches, photos)
        ],
    }


def _match_tags(db: sqlite3.Connection, names: list[str]) -> list[int]:
    wanted = {normalize(n.strip()) for n in names if n.strip()}
    if not wanted:
        return []
    return [r["id"] for r in db.execute("SELECT id, name FROM tags") if normalize(r["name"]) in wanted]


async def with_matches(db: sqlite3.Connection, suggestion: ItemSuggestion) -> dict[str, Any]:
    """Adds known tags, items with the same barcode and similar names to a suggestion."""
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
        similar = [
            dict(r)
            for r in db.execute(f"SELECT id, name, brand, model, quantity, unit FROM items WHERE id IN ({ph})", similar_ids)
        ]

    return {
        "suggestion": suggestion.model_dump(include=set(ItemSuggestion.model_fields)),
        "tag_ids": _match_tags(db, suggestion.suggested_tags),
        "barcode_matches": barcode_matches,
        "similar_items": similar,
    }
