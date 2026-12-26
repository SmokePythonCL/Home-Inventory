"""Which models the administrator can pick, and a real test before one is saved."""

import io
import re
import time
from typing import Any, Optional

import httpx
from PIL import Image, ImageDraw

from app.config import get_settings
from app.errors import UnavailableError, ValidationError
from app.schemas import CaptureResult
from app.services import ai
from app.services.app_settings import GEMINI_PREFIX, LOCAL_MODEL

MODELS_URL = "https://generativelanguage.googleapis.com/v1beta/models"
CACHE_SECONDS = 3600
TEST_TIMEOUT_SECONDS = 45

# They accept generateContent but do something else: speech, music, images, agents...
_OTHER_PURPOSE = re.compile(
    r"tts|image|banana|transcribe|lyria|robotics|computer-use|research|embedding|customtools|omni|audio|live", re.I
)

_cache: dict[str, Any] = {"at": 0.0, "key": None, "models": []}


async def _gemini_models() -> list[dict[str, str]]:
    key = get_settings().gemini_api_key
    if not key:
        return []
    if _cache["key"] == key and time.monotonic() - _cache["at"] < CACHE_SECONDS:
        return _cache["models"]
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            resp = await client.get(MODELS_URL, params={"pageSize": 1000}, headers={"x-goog-api-key": key})
        resp.raise_for_status()
        listed = resp.json().get("models", [])
    except (httpx.HTTPError, ValueError) as exc:
        raise UnavailableError("No se pudo obtener la lista de modelos de Google") from exc
    models = []
    for m in listed:
        name = m.get("name", "").removeprefix("models/")
        if (
            name.startswith(("gemini-", "gemma-"))
            and "generateContent" in m.get("supportedGenerationMethods", [])
            and not _OTHER_PURPOSE.search(name)
        ):
            models.append({"id": GEMINI_PREFIX + name, "label": m.get("displayName") or name})
    models.sort(key=lambda m: m["id"])
    _cache.update(at=time.monotonic(), key=key, models=models)
    return models


async def available_models() -> list[dict[str, str]]:
    settings = get_settings()
    local = []
    if settings.local_vlm_base_url:
        local = [{"id": LOCAL_MODEL, "label": f"Local ({settings.local_vlm_model or 'modelo por defecto'})"}]
    return [*await _gemini_models(), *local]


def _test_image() -> ai.Blob:
    img = Image.new("RGB", (320, 240), (235, 235, 235))
    draw = ImageDraw.Draw(img)
    draw.rectangle((70, 60, 250, 105), fill=(90, 90, 95))  # hammer head
    draw.rectangle((145, 105, 175, 220), fill=(160, 100, 50))  # handle
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return ai.Blob("image/png", buf.getvalue())


async def test_model(model_id: Optional[str]) -> dict[str, Any]:
    """Sends the model a real capture. Raises with the reason if it cannot do the job."""
    provider = ai.provider_for(model_id)
    if provider is None:
        raise ValidationError("Ese modelo no está disponible en este servidor")
    started = time.monotonic()
    try:
        await provider.extract(
            "Identifica las herramientas de la imagen.", None, [_test_image()], CaptureResult, TEST_TIMEOUT_SECONDS
        )
    except ai.ProviderError as exc:
        raise ValidationError(f"No se guardó: {provider.name} no pasó la prueba. Motivo: {exc}.") from exc
    ai.forget_outage(provider.name)
    return {"model": provider.name, "seconds": round(time.monotonic() - started, 1)}
