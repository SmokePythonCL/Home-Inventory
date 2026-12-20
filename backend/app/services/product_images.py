"""Product pictures from the web: download from a URL and look up candidates.

Every download goes through fetch_image(), which only talks to public hosts:
the server runs on the home LAN with host networking, so a URL pointing at
192.168.x.x or localhost must never be fetched on the user's behalf.
"""

import asyncio
import base64
import ipaddress
import logging
import re
import socket
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Optional
from urllib.parse import urljoin, urlsplit

import httpx

from app.config import get_settings
from app.errors import ValidationError
from app.services.barcode import lookup_barcode_external
from app.services.media import to_webp_bytes

logger = logging.getLogger(__name__)

MAX_IMAGE_BYTES = 10 * 1024 * 1024
MAX_PAGE_BYTES = 1024 * 1024
MAX_REDIRECTS = 3
FETCH_TIMEOUT = 10.0
MAX_CANDIDATES = 6
THUMB_DIM = 320
USER_AGENT = "Mozilla/5.0 (compatible; Home-Inventory/1.0; self-hosted)"

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


@dataclass
class Candidate:
    url: str
    source: str
    thumbnail: str  # data: URL, so the browser never contacts the third-party host


async def _ensure_public(url: str) -> None:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValidationError("La URL debe empezar con http:// o https://")
    if parts.username or parts.password:
        raise ValidationError("La URL no puede incluir usuario o contraseña")
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(
            parts.hostname, parts.port or (443 if parts.scheme == "https" else 80), type=socket.SOCK_STREAM
        )
    except socket.gaierror as exc:
        raise ValidationError("No se pudo resolver el dominio de la URL") from exc
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global:
            raise ValidationError("La URL apunta a una dirección privada o local")


async def _fetch(client: httpx.AsyncClient, url: str, max_bytes: int) -> tuple[bytes, str, str]:
    """GET following redirects by hand, checking every hop. Returns (body, content type, final URL)."""
    for _ in range(MAX_REDIRECTS + 1):
        await _ensure_public(url)
        async with client.stream("GET", url) as resp:
            if resp.is_redirect:
                location = resp.headers.get("location")
                if not location:
                    raise ValidationError("Redirección sin destino")
                url = urljoin(url, location)
                continue
            if resp.status_code != 200:
                raise ValidationError(f"El sitio respondió {resp.status_code}")
            declared = int(resp.headers.get("content-length") or 0)
            if declared > max_bytes:
                raise ValidationError("El archivo es demasiado grande")
            chunks, size = [], 0
            async for chunk in resp.aiter_bytes():
                size += len(chunk)
                if size > max_bytes:
                    raise ValidationError("El archivo es demasiado grande")
                chunks.append(chunk)
            content_type = resp.headers.get("content-type", "").split(";")[0].strip().lower()
            return b"".join(chunks), content_type, url
    raise ValidationError("Demasiadas redirecciones")


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=FETCH_TIMEOUT, follow_redirects=False, headers={"User-Agent": USER_AGENT}
    )


async def fetch_image(url: str) -> bytes:
    """Downloads an image from a public URL. Raises ValidationError with a readable reason."""
    async with _client() as client:
        try:
            body, content_type, _ = await _fetch(client, url.strip(), MAX_IMAGE_BYTES)
        except httpx.HTTPError as exc:
            raise ValidationError(f"No se pudo descargar la imagen: {exc.__class__.__name__}") from exc
    if content_type and not content_type.startswith("image/") and content_type != "application/octet-stream":
        raise ValidationError("La URL no es una imagen")
    return body


class _OgImageParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.image: Optional[str] = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, Optional[str]]]) -> None:
        if tag != "meta" or self.image:
            return
        a = dict(attrs)
        if (a.get("property") or a.get("name") or "").lower() in ("og:image", "og:image:secure_url", "twitter:image"):
            self.image = a.get("content")


async def _page_image(client: httpx.AsyncClient, page_url: str) -> Optional[str]:
    """The og:image of a product page: on store pages it is the product photo."""
    try:
        body, content_type, final_url = await _fetch(client, page_url, MAX_PAGE_BYTES)
    except (ValidationError, httpx.HTTPError):
        return None
    if "html" not in content_type:
        return None
    parser = _OgImageParser()
    parser.feed(body.decode("utf-8", errors="ignore"))
    return urljoin(final_url, parser.image) if parser.image else None


async def _gemini_sources(query: str) -> tuple[list[str], list[str]]:
    """Asks Gemini with Google Search grounding. Returns (image URLs it named, pages it used)."""
    settings = get_settings()
    if not settings.gemini_api_key:
        return [], []
    prompt = (
        "Busca en la web fotos del siguiente producto, idealmente en tiendas chilenas o en el sitio del fabricante. "
        "Responde solo con URLs directas a imágenes (jpg, png o webp) del producto sobre fondo limpio, una por línea, "
        f"máximo 6. Producto: {query}"
    )
    body = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "tools": [{"google_search": {}}],
        "generationConfig": {"temperature": 0.2},
    }
    try:
        async with httpx.AsyncClient(timeout=settings.ai_timeout_seconds) as client:
            resp = await client.post(
                GEMINI_URL.format(model=settings.gemini_model),
                json=body,
                headers={"x-goog-api-key": settings.gemini_api_key},
            )
        resp.raise_for_status()
        candidate = resp.json()["candidates"][0]
    except (httpx.HTTPError, ValueError, KeyError, IndexError) as exc:
        logger.warning("Búsqueda de imágenes con Gemini falló: %s", exc)
        return [], []
    text = "".join(p.get("text", "") for p in candidate.get("content", {}).get("parts", []))
    images = re.findall(r"https?://[^\s<>\"')\]]+", text)
    chunks = candidate.get("groundingMetadata", {}).get("groundingChunks", [])
    pages = [c["web"]["uri"] for c in chunks if c.get("web", {}).get("uri")]
    return images[:MAX_CANDIDATES], pages[:MAX_CANDIDATES]


async def _thumbnail(client: httpx.AsyncClient, url: str, source: str) -> Optional[Candidate]:
    try:
        body, content_type, _ = await _fetch(client, url, MAX_IMAGE_BYTES)
        if content_type and not content_type.startswith("image/") and content_type != "application/octet-stream":
            return None
        webp = await asyncio.to_thread(to_webp_bytes, body, THUMB_DIM)
    except (ValidationError, httpx.HTTPError):
        return None
    return Candidate(url=url, source=source, thumbnail="data:image/webp;base64," + base64.b64encode(webp).decode())


async def search_images(query: str, barcode: Optional[str] = None) -> list[Candidate]:
    """Candidate pictures for a product, each already downloaded and verified to be an image."""
    urls: list[tuple[str, str]] = []
    if barcode:
        found = await lookup_barcode_external(barcode)
        if found and found.get("image_url"):
            urls.append((found["image_url"], found["source"]))

    images, pages = await _gemini_sources(query) if query.strip() else ([], [])
    urls += [(u, "web") for u in images]
    async with _client() as client:
        page_images = await asyncio.gather(*(_page_image(client, p) for p in pages))
        urls += [(u, "tienda") for u in page_images if u]

        seen: set[str] = set()
        unique = [(u, s) for u, s in urls if not (u in seen or seen.add(u))]
        results = await asyncio.gather(*(_thumbnail(client, u, s) for u, s in unique[: MAX_CANDIDATES * 2]))
    return [c for c in results if c][:MAX_CANDIDATES]
