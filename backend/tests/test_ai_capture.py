import io
import json

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.config import get_settings
from app.services import ai
from tests.helpers import setup_admin


def _jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (64, 48), (200, 30, 30)).save(buf, format="JPEG")
    return buf.getvalue()


def _gemini_reply(payload: dict) -> dict:
    return {"candidates": [{"content": {"parts": [{"text": json.dumps(payload)}]}}]}


def _local_reply(payload: dict) -> dict:
    return {"choices": [{"message": {"content": "```json\n" + json.dumps(payload) + "\n```"}}]}


@pytest.fixture()
def mock_http(monkeypatch: pytest.MonkeyPatch):
    """Routes the AI module's httpx calls to a handler set by each test."""
    state: dict = {"handler": None, "calls": []}

    def transport_handler(request: httpx.Request) -> httpx.Response:
        state["calls"].append(request)
        return state["handler"](request)

    real_client = httpx.AsyncClient

    def fake_client(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(transport_handler)
        return real_client(*args, **kwargs)

    monkeypatch.setattr(ai.httpx, "AsyncClient", fake_client)
    return state


def _configure(monkeypatch: pytest.MonkeyPatch, gemini: bool, local: bool) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-key" if gemini else "")
    monkeypatch.setenv("LOCAL_VLM_BASE_URL", "http://vlm.local/v1" if local else "")
    get_settings.cache_clear()


def _capture(client: TestClient):
    return client.post(
        "/api/ai/capture",
        files=[("files", ("foto.jpg", _jpeg(), "image/jpeg"))],
        data={"hint": "taladro del taller"},
    )


def test_capture_without_provider_is_503(client: TestClient, monkeypatch):
    _configure(monkeypatch, gemini=False, local=False)
    setup_admin(client)
    assert client.get("/api/stats").json()["ai_enabled"] is False
    assert _capture(client).status_code == 503


def test_capture_with_gemini_maps_tags_and_similar(client: TestClient, monkeypatch, mock_http):
    _configure(monkeypatch, gemini=True, local=False)
    setup_admin(client)
    tag = client.post("/api/tags", json={"name": "Eléctrica"}).json()
    existing = client.post("/api/items", json={"name": "Taladro percutor", "brand": "Bosch"}).json()
    mock_http["handler"] = lambda req: httpx.Response(
        200,
        json=_gemini_reply(
            {"name": "Taladro percutor", "brand": "Bosch", "model": "GSB 13 RE", "item_type": "asset", "suggested_tags": ["electrica"]}
        ),
    )

    res = _capture(client)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["provider"] == "gemini"
    assert body["suggestion"]["model"] == "GSB 13 RE"
    assert body["tag_ids"] == [tag["id"]]
    assert [i["id"] for i in body["similar_items"]] == [existing["id"]]

    sent = mock_http["calls"][0]
    assert sent.headers["x-goog-api-key"] == "test-key"
    assert "key=" not in str(sent.url)
    request_body = json.loads(sent.content)
    assert request_body["generationConfig"]["responseMimeType"] == "application/json"
    assert request_body["contents"][0]["parts"][-1]["inline_data"]["mime_type"] == "image/webp"


def test_capture_falls_back_to_local_vlm(client: TestClient, monkeypatch, mock_http):
    _configure(monkeypatch, gemini=True, local=True)
    setup_admin(client)

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.host == "generativelanguage.googleapis.com":
            return httpx.Response(500, text="boom")
        return httpx.Response(200, json=_local_reply({"name": "Llave inglesa", "item_type": "asset"}))

    mock_http["handler"] = handler
    res = _capture(client)
    assert res.status_code == 200, res.text
    assert res.json()["provider"] == "local"
    assert res.json()["suggestion"]["name"] == "Llave inglesa"


def test_capture_invalid_model_output_is_503(client: TestClient, monkeypatch, mock_http):
    _configure(monkeypatch, gemini=True, local=False)
    setup_admin(client)
    mock_http["handler"] = lambda req: httpx.Response(
        200, json={"candidates": [{"content": {"parts": [{"text": "no es json"}]}}]}
    )
    assert _capture(client).status_code == 503
