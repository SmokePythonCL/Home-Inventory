import asyncio
import io
import json

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.config import get_settings
from app.errors import ValidationError
from app.routers import items as items_router
from app.services import product_images
from tests.helpers import setup_admin


def _jpeg(color=(10, 120, 200)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (80, 60), color).save(buf, format="JPEG")
    return buf.getvalue()


@pytest.mark.parametrize(
    "url",
    ["http://127.0.0.1/x.jpg", "http://localhost:8081/api/health", "http://192.168.1.10/a.png",
     "http://[::1]/a.png", "http://169.254.169.254/latest", "ftp://example.com/a.png",
     "https://user:pw@example.com/a.png"],
)
def test_private_and_odd_urls_are_refused(url):
    with pytest.raises(ValidationError):
        asyncio.run(product_images.fetch_image(url))


def test_redirect_to_private_host_is_refused(monkeypatch):
    async def public(url):  # first hop "public", second hop checked for real
        if "evil.example" in url:
            return None
        return await real_check(url)

    real_check = product_images._ensure_public
    monkeypatch.setattr(product_images, "_ensure_public", public)
    real_client = httpx.AsyncClient

    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"location": "http://127.0.0.1:8081/api/backup/download"})

    monkeypatch.setattr(
        product_images, "_client",
        lambda: real_client(transport=httpx.MockTransport(handler), follow_redirects=False),
    )
    with pytest.raises(ValidationError, match="privada o local"):
        asyncio.run(product_images.fetch_image("https://evil.example/a.jpg"))


def test_photo_from_url_keeps_own_photo_as_attachment(client: TestClient, monkeypatch):
    setup_admin(client)
    item = client.post("/api/items", json={"name": "Aceite 10W-40", "item_type": "consumable"}).json()
    client.post(f"/api/items/{item['id']}/photo", files={"file": ("mia.jpg", _jpeg(), "image/jpeg")})
    own = client.get(f"/api/items/{item['id']}").json()["photo_path"]

    async def fake_fetch(url):
        assert url == "https://tienda.example/aceite.jpg"
        return _jpeg((200, 30, 30))

    monkeypatch.setattr(items_router, "fetch_image", fake_fetch)
    res = client.post(f"/api/items/{item['id']}/photo-url", json={"url": "https://tienda.example/aceite.jpg"})
    assert res.status_code == 200, res.text
    detail = client.get(f"/api/items/{item['id']}").json()
    assert detail["photo_path"] != own
    assert [a["kind"] for a in detail["attachments"]] == ["photo"]
    assert not (get_settings().photos_dir / own).exists()

    # Without keep_current the replaced photo is just deleted
    res = client.post(
        f"/api/items/{item['id']}/photo-url",
        json={"url": "https://tienda.example/aceite.jpg", "keep_current": False},
    )
    assert len(client.get(f"/api/items/{item['id']}").json()["attachments"]) == 1


def test_photo_from_url_reports_bad_images(client: TestClient, monkeypatch):
    setup_admin(client)
    item = client.post("/api/items", json={"name": "Lija"}).json()

    async def not_an_image(url):
        return b"<html>no</html>"

    monkeypatch.setattr(items_router, "fetch_image", not_an_image)
    res = client.post(f"/api/items/{item['id']}/photo-url", json={"url": "https://x.example/a"})
    assert res.status_code == 400
    assert client.post("/api/items/9999/photo-url", json={"url": "https://x.example/a"}).status_code == 404


def test_search_combines_barcode_web_and_store_pages(client: TestClient, monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    get_settings.cache_clear()
    setup_admin(client)

    async def barcode(code):
        return {"source": "openfoodfacts", "image_url": "https://off.example/front.jpg"}

    async def always_public(url):
        return None

    monkeypatch.setattr(product_images, "lookup_barcode_external", barcode)
    monkeypatch.setattr(product_images, "_ensure_public", always_public)
    seen: dict = {}

    def handler(req: httpx.Request) -> httpx.Response:
        url = str(req.url)
        if "generativelanguage" in url:
            seen["body"] = json.loads(req.content)
            return httpx.Response(200, json={"candidates": [{
                "content": {"parts": [{"text": "https://img.example/a.png\nhttps://img.example/broken.png"}]},
                "groundingMetadata": {"groundingChunks": [{"web": {"uri": "https://redirect.example/r1"}}]},
            }]})
        if url == "https://redirect.example/r1":
            return httpx.Response(302, headers={"location": "https://tienda.example/p/aceite"})
        if url == "https://tienda.example/p/aceite":
            return httpx.Response(200, headers={"content-type": "text/html"},
                                  text='<html><head><meta property="og:image" content="/img/aceite.jpg"></head></html>')
        if url == "https://img.example/broken.png":
            return httpx.Response(404)
        return httpx.Response(200, headers={"content-type": "image/jpeg"}, content=_jpeg())

    real_client = httpx.AsyncClient

    def fake_client(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real_client(*args, **kwargs)

    monkeypatch.setattr(product_images.httpx, "AsyncClient", fake_client)
    res = client.get("/api/images/search", params={"q": "Aceite Mobil 10W-40", "barcode": "7801234567890"})
    assert res.status_code == 200, res.text
    found = res.json()["candidates"]
    assert [(c["url"], c["source"]) for c in found] == [
        ("https://off.example/front.jpg", "openfoodfacts"),
        ("https://img.example/a.png", "web"),
        ("https://tienda.example/img/aceite.jpg", "tienda"),
    ]
    assert all(c["thumbnail"].startswith("data:image/webp;base64,") for c in found)
    assert seen["body"]["tools"] == [{"google_search": {}}]
