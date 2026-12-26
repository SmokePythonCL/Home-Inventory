import sqlite3
from typing import Any, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from pydantic import TypeAdapter
from pydantic import ValidationError as PydanticValidationError

from app.auth import ai_user, require_admin
from app.config import get_settings
from app.database import get_db
from app.errors import UnavailableError, ValidationError
from app.schemas import AiSettingsUpdate, ChatTurn, ItemRefinement, ItemSuggestion, RefineRequest
from app.services import ai, ai_models, app_settings
from app.services import capture as capture_service

router = APIRouter(prefix="/api/ai", tags=["ai"])


async def _read(files: list[UploadFile]) -> list[capture_service.CaptureFile]:
    if len(files) > capture_service.MAX_FILES:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"Envía como máximo {capture_service.MAX_FILES} archivos")
    # One byte over the limit is enough for the service to refuse the file.
    limit = get_settings().max_attachment_bytes + 1
    return [
        capture_service.CaptureFile(await f.read(limit), f.content_type or "", f.filename or "") for f in files
    ]


@router.post("/capture")
async def capture_items(
    files: list[UploadFile] = File(...),
    hint: Optional[str] = Form(default=None, max_length=500),
    single: bool = Form(default=False),
    _: dict[str, Any] = Depends(ai_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    """Reads 1-4 photos and returns a suggested item per object found. Creates nothing.

    single=true: the user says everything shown is one product.
    """
    return await capture_service.capture(db, await _read(files), hint, single)


@router.post("/refine")
async def refine_item(
    files: list[UploadFile] = File(default=[]),
    suggestion: str = Form(..., max_length=20_000),
    message: str = Form(..., max_length=1000),
    history: str = Form(default="[]", max_length=50_000),
    _: dict[str, Any] = Depends(ai_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    """Chat turn over a capture: the form as it is now, prior turns and a request. Creates nothing.

    The photos are sent again on every turn so the model can re-read a label when asked to.
    """
    captured = await _read(files)
    try:
        current = ItemSuggestion.model_validate_json(suggestion)
        request = RefineRequest(message=message, history=TypeAdapter(list[ChatTurn]).validate_json(history))
    except PydanticValidationError as exc:
        raise ValidationError("La ficha o la conversación enviadas no son válidas") from exc
    blobs = await capture_service.to_blobs([f for f in captured if f.data])

    text = ai.refine_text(current, [(t.role, t.content) for t in request.history], request.message.strip())
    result, provider = await ai.extract(
        capture_service.REFINE_PROMPT + ai.REFINE_INSTRUCTIONS, ItemRefinement, text=text, files=blobs
    )
    return {
        "provider": provider,
        "reply": result.reply,
        **await capture_service.with_matches(db, result.suggestion),
    }


@router.get("/settings")
async def get_ai_settings(
    _: dict[str, Any] = Depends(require_admin), db: sqlite3.Connection = Depends(get_db)
) -> dict[str, Any]:
    preferences = app_settings.ai_preferences(db)
    try:
        models, models_error = await ai_models.available_models(), None
    except UnavailableError as exc:
        # Google being down must not hide the rest of the settings.
        models, models_error = [], exc.detail
    return {
        "enabled": ai.ai_enabled(),
        "models": models,
        "models_error": models_error,
        "model": preferences.model,
        "default_model": default.name if (default := ai.provider_for(None)) else None,
        "auto_capture": preferences.auto_capture,
    }


@router.put("/settings")
async def update_ai_settings(
    body: AiSettingsUpdate,
    _: dict[str, Any] = Depends(require_admin),
    __: dict[str, Any] = Depends(ai_user),
    db: sqlite3.Connection = Depends(get_db),
) -> dict[str, Any]:
    """Only the fields sent change. A new model is tried first and saved only if it works."""
    test = None
    if "model" in body.model_fields_set:
        test = await ai_models.test_model(body.model)
        app_settings.save_ai_model(db, body.model)
    if body.auto_capture is not None:
        app_settings.save_ai_auto_capture(db, body.auto_capture)
    preferences = app_settings.ai_preferences(db)
    return {"model": preferences.model, "auto_capture": preferences.auto_capture, "test": test}
