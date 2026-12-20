from typing import Any, Optional

from fastapi import APIRouter, Depends, Query

from app.auth import get_current_user
from app.services.product_images import search_images

router = APIRouter(prefix="/api/images", tags=["images"])


@router.get("/search")
async def search_product_images(
    q: str = Query(default="", max_length=200),
    barcode: Optional[str] = Query(default=None, max_length=32),
    _: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    """Candidate product pictures (barcode databases and web search), with inline thumbnails."""
    candidates = await search_images(q, barcode)
    return {"candidates": [c.__dict__ for c in candidates]}
