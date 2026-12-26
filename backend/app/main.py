import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from app.auth import get_current_user
from app.config import get_settings
from app.database import get_connection, init_db
from app.errors import DomainError
from app.routers import ai, auth, images, import_export, inbox, mcp, oauth, items, loans, locations, search, stats, tags
from app.mcp.oauth import purge_expired
from app.security_headers import SecurityHeadersMiddleware
from app.services.backup import maybe_run_weekly_backup
from app.services.mail_ingest import retention_loop


logger = logging.getLogger("uvicorn.error")


def _purge_oauth() -> None:
    db = get_connection()
    try:
        purge_expired(db)
    finally:
        db.close()


def _run_maintenance() -> None:
    for name, job in (("el respaldo semanal", maybe_run_weekly_backup), ("la limpieza de accesos OAuth", _purge_oauth)):
        try:
            job()
        except Exception:
            logger.exception("Falló %s", name)


async def _daily_maintenance_loop() -> None:
    while True:
        await asyncio.sleep(24 * 3600)
        _run_maintenance()


@asynccontextmanager
async def lifespan(_: FastAPI):
    cfg = get_settings()
    if cfg.secret_key == "dev-insecure-secret-key-change-me" or len(cfg.secret_key) < 32:
        logger.warning(
            "SECRET_KEY insegura o corta (<32 bytes). Configura una clave aleatoria larga en .env."
        )
    if bool(cfg.turnstile_site_key) != bool(cfg.turnstile_secret):
        logger.warning("Captcha desactivado: define TURNSTILE_SITE_KEY y TURNSTILE_SECRET juntas.")
    if cfg.turnstile_enabled and not cfg.public_url:
        logger.warning("Captcha sin PUBLIC_URL: no se comprobará en qué dominio se resolvió.")
    init_db()
    _run_maintenance()
    tasks = [asyncio.create_task(_daily_maintenance_loop()), asyncio.create_task(retention_loop())]
    try:
        yield
    finally:
        for task in tasks:
            task.cancel()


settings = get_settings()
# No interactive docs: the app is on the internet and its API map is nobody else's business.
app = FastAPI(title=settings.app_name, lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(SecurityHeadersMiddleware)


@app.exception_handler(DomainError)
async def domain_error_handler(_: Request, exc: DomainError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})


app.include_router(auth.router)
app.include_router(locations.router)
app.include_router(items.router)
app.include_router(loans.router)
app.include_router(tags.router)
app.include_router(import_export.router)
app.include_router(stats.router)
app.include_router(search.router)
app.include_router(ai.router)
app.include_router(images.router)
app.include_router(inbox.router)
app.include_router(oauth.router)
app.include_router(mcp.router)


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/api/media/photos/{filename}")
def get_photo(
    filename: str,
    _: dict[str, Any] = Depends(get_current_user),
) -> FileResponse:
    cfg = get_settings()
    target = (cfg.photos_dir / Path(filename).name).resolve()
    if target.parent != cfg.photos_dir.resolve() or not target.exists():
        raise HTTPException(status_code=404, detail="Foto no encontrada")
    return FileResponse(str(target), media_type="image/webp")


@app.get("/api/media/attachments/{filename}")
def get_attachment(
    filename: str,
    _: dict[str, Any] = Depends(get_current_user),
) -> FileResponse:
    cfg = get_settings()
    target = (cfg.attachments_dir / Path(filename).name).resolve()
    if target.parent != cfg.attachments_dir.resolve() or not target.exists():
        raise HTTPException(status_code=404, detail="Adjunto no encontrado")
    media_type = "application/pdf" if target.suffix.lower() == ".pdf" else "image/webp"
    return FileResponse(str(target), media_type=media_type)


# Serve compiled PWA static files in production
STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
if STATIC_DIR.exists():
    assets_dir = STATIC_DIR / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    NO_CACHE_HEADERS = {
        "Cache-Control": "no-cache, no-store, must-revalidate",
        "Pragma": "no-cache",
        "Expires": "0",
    }

    @app.get("/{full_path:path}")
    def serve_spa(full_path: str):
        if full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="Not Found")
        candidate = (STATIC_DIR / full_path).resolve()
        if (
            full_path
            and candidate.is_file()
            and str(candidate).startswith(str(STATIC_DIR.resolve()))
        ):
            if candidate.name in {"sw.js", "registerSW.js", "index.html", "manifest.webmanifest"}:
                return FileResponse(str(candidate), headers=NO_CACHE_HEADERS)
            return FileResponse(str(candidate))
        index_file = STATIC_DIR / "index.html"
        if index_file.exists():
            return FileResponse(str(index_file), headers=NO_CACHE_HEADERS)
        raise HTTPException(status_code=404, detail="Frontend not built")
