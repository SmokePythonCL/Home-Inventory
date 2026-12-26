import base64
import io
import json

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.config import get_settings
from app.services import ai, ai_models
from app.services.capture import crop_area, crop_photo
from tests.helpers import create_member_and_login, setup_admin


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
    ai_models._cache["key"] = None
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
            {"items": [{"name": "Taladro percutor", "brand": "Bosch", "model": "GSB 13 RE", "item_type": "asset", "suggested_tags": ["electrica"]}]}
        ),
    )

    res = _capture(client)
    assert res.status_code == 200, res.text
    assert res.json()["provider"] == get_settings().gemini_model
    [body] = res.json()["items"]
    assert body["photo"] is None  # one object keeps the photo as taken
    assert "box_2d" not in body["suggestion"]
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
        return httpx.Response(200, json=_local_reply({"items": [{"name": "Llave inglesa", "item_type": "asset"}]}))

    mock_http["handler"] = handler
    res = _capture(client)
    assert res.status_code == 200, res.text
    assert res.json()["provider"] == "local"
    assert res.json()["items"][0]["suggestion"]["name"] == "Llave inglesa"


def test_capture_invalid_model_output_is_503(client: TestClient, monkeypatch, mock_http):
    _configure(monkeypatch, gemini=True, local=False)
    setup_admin(client)
    mock_http["handler"] = lambda req: httpx.Response(
        200, json={"candidates": [{"content": {"parts": [{"text": "no es json"}]}}]}
    )
    assert _capture(client).status_code == 503


def test_refine_sends_form_history_and_photos_and_returns_reply(client: TestClient, monkeypatch, mock_http):
    _configure(monkeypatch, gemini=True, local=False)
    setup_admin(client)
    tag = client.post("/api/tags", json={"name": "Jardín"}).json()
    seen: dict = {}

    def handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content)
        parts = body["contents"][0]["parts"]
        seen["prompt"] = parts[0]["text"]
        seen["text"] = parts[1]["text"]
        seen["images"] = [p for p in parts if "inline_data" in p]
        seen["schema"] = body["generationConfig"]["responseJsonSchema"]
        return httpx.Response(200, json=_gemini_reply({
            "reply": "Cambié la marca a Makita.",
            "suggestion": {"name": "Sopladora", "brand": "Makita", "suggested_tags": ["jardin"]},
        }))

    mock_http["handler"] = handler
    res = client.post(
        "/api/ai/refine",
        files=[("files", ("foto.jpg", _jpeg(), "image/jpeg"))],
        data={
            "suggestion": json.dumps({"name": "Sopladora", "brand": "Bosch"}),
            "message": "La marca es Makita",
            "history": json.dumps([
                {"role": "user", "content": "¿Qué modelo es?"},
                {"role": "assistant", "content": "No se lee en la foto."},
            ]),
        },
    )
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["reply"] == "Cambié la marca a Makita."
    assert data["suggestion"]["brand"] == "Makita"
    assert data["tag_ids"] == [tag["id"]]
    assert "Pedido del usuario" in seen["prompt"]
    assert '"brand":"Bosch"' in seen["text"]
    assert "Usuario: ¿Qué modelo es?" in seen["text"]
    assert seen["text"].endswith("Pedido del usuario:\nLa marca es Makita")
    assert len(seen["images"]) == 1
    assert "reply" in seen["schema"]["properties"]


def test_refine_rejects_malformed_state(client: TestClient, monkeypatch, mock_http):
    _configure(monkeypatch, gemini=True, local=False)
    setup_admin(client)
    bad_history = client.post(
        "/api/ai/refine",
        data={"suggestion": "{}", "message": "hola", "history": json.dumps([{"role": "system", "content": "x"}])},
    )
    assert bad_history.status_code == 400
    bad_form = client.post("/api/ai/refine", data={"suggestion": "no es json", "message": "hola"})
    assert bad_form.status_code == 400
    assert mock_http["calls"] == []


# --- Several objects in one photo ---


def _photo(size=(1000, 500), orientation: int | None = None) -> bytes:
    """Left half red, right half blue (as stored; the EXIF orientation is applied when shown)."""
    img = Image.new("RGB", size, (220, 20, 20))
    img.paste((20, 20, 220), (size[0] // 2, 0, size[0], size[1]))
    exif = Image.Exif()
    if orientation:
        exif[0x0112] = orientation
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=95, exif=exif)
    return buf.getvalue()


def _decode(data_url: str) -> Image.Image:
    header, payload = data_url.split(",", 1)
    assert header == "data:image/webp;base64"
    return Image.open(io.BytesIO(base64.b64decode(payload))).convert("RGB")


def _is_red(img: Image.Image) -> bool:
    r, _, b = img.getpixel((img.width // 2, img.height // 2))
    return r > b


def _capture_items(client, mock_http, items: list[dict], photos=None, **data):
    mock_http["handler"] = lambda req: httpx.Response(200, json=_gemini_reply({"items": items}))
    files = [("files", (f"{i}.jpg", raw, "image/jpeg")) for i, raw in enumerate(photos or [_photo()])]
    res = client.post("/api/ai/capture", files=files, data=data)
    assert res.status_code == 200, res.text
    return res.json()["items"]


def test_each_object_gets_its_own_crop(client: TestClient, monkeypatch, mock_http):
    _configure(monkeypatch, gemini=True, local=False)
    setup_admin(client)
    existing = client.post("/api/items", json={"name": "Alicate"}).json()
    items = _capture_items(client, mock_http, [
        {"name": "Martillo", "box_2d": [100, 50, 900, 400]},
        {"name": "Alicate", "quantity": 2, "box_2d": [100, 600, 900, 950.5]},
        {"name": "Sin caja"},
        {"name": "Caja absurda", "box_2d": [500, 500, 505, 505]},
        {"name": "Caja infinita", "box_2d": [0, 0, float("inf"), float("nan")]},
        {"name": "Índice inexistente", "photo_index": 7, "box_2d": [0, 0, 900, 900]},
    ])
    left, right, *rest = items
    assert _is_red(_decode(left["photo"])) and not _is_red(_decode(right["photo"]))
    # 35 % of 1000 px plus 6 % margin on each side
    assert abs(_decode(left["photo"]).width - 392) <= 2
    assert [r["id"] for r in right["similar_items"]] == [existing["id"]]
    assert right["suggestion"]["quantity"] == 2
    assert [i["photo"] for i in rest] == [None] * 4  # these use the whole photo
    assert rest[-1]["photo_index"] == 0


def test_crops_follow_the_photo_orientation(client: TestClient, monkeypatch, mock_http):
    _configure(monkeypatch, gemini=True, local=False)
    setup_admin(client)
    # Orientation 6: shown rotated 90° clockwise, so the red half is on top
    items = _capture_items(
        client, mock_http,
        [{"name": "Arriba", "box_2d": [50, 100, 450, 900]}, {"name": "Abajo", "box_2d": [550, 100, 950, 900]}],
        photos=[_photo(orientation=6)],
    )
    assert [_is_red(_decode(i["photo"])) for i in items] == [True, False]


def test_objects_in_different_photos(client: TestClient, monkeypatch, mock_http):
    _configure(monkeypatch, gemini=True, local=False)
    setup_admin(client)
    blue_left = _photo(orientation=2)  # mirrored
    items = _capture_items(
        client, mock_http,
        [{"name": "A", "photo_index": 0, "box_2d": [0, 0, 1000, 450]}, {"name": "B", "photo_index": 1, "box_2d": [0, 0, 1000, 450]}],
        photos=[_photo(), blue_left],
    )
    assert [_is_red(_decode(i["photo"])) for i in items] == [True, False]
    assert [i["photo_index"] for i in items] == [0, 1]


def test_an_item_read_from_the_receipt_shows_the_photo(client: TestClient, monkeypatch, mock_http):
    _configure(monkeypatch, gemini=True, local=False)
    setup_admin(client)
    reply = {"items": [{"name": "Pala", "photo_index": 1, "box_2d": [0, 0, 500, 500]}, {"name": "Rastrillo"}]}
    mock_http["handler"] = lambda req: httpx.Response(200, json=_gemini_reply(reply))
    files = [("files", ("a.jpg", _photo(), "image/jpeg")), ("files", ("boleta.pdf", b"%PDF-1.4 x", "application/pdf"))]
    items = client.post("/api/ai/capture", files=files).json()["items"]
    assert [(i["photo_index"], i["photo"]) for i in items] == [(0, None), (0, None)]


def test_crops_of_tiny_and_transparent_photos(client: TestClient, monkeypatch, mock_http):
    assert crop_area([0, 0, 40, 40], 10, 10) is None
    buf = io.BytesIO()
    Image.new("RGBA", (400, 400), (0, 200, 0, 128)).save(buf, format="PNG")
    assert _decode(crop_photo(buf.getvalue(), [[0, 0, 500, 500]])[0]).size == (212, 212)


def test_no_objects_single_and_too_many(client: TestClient, monkeypatch, mock_http):
    _configure(monkeypatch, gemini=True, local=False)
    setup_admin(client)
    assert _capture_items(client, mock_http, []) == []
    assert len(_capture_items(client, mock_http, [{"name": f"Pieza {i}"} for i in range(30)])) == 20

    items = _capture_items(client, mock_http, [{"name": "Kit"}, {"name": "Broca"}], single="true")
    assert [i["suggestion"]["name"] for i in items] == ["Kit"]
    prompt = json.loads(mock_http["calls"][-1].content)["contents"][0]["parts"][0]["text"]
    assert "UN solo producto" in prompt


# --- Model chosen in the settings ---


GOOGLE_MODELS = {"models": [
    {"name": "models/gemini-9-flash", "displayName": "Gemini 9 Flash", "supportedGenerationMethods": ["generateContent"]},
    {"name": "models/gemini-9-flash-tts", "supportedGenerationMethods": ["generateContent"]},
    {"name": "models/gemini-9-flash-image", "supportedGenerationMethods": ["generateContent"]},
    {"name": "models/gemini-embedding-9", "supportedGenerationMethods": ["embedContent"]},
    {"name": "models/lyria-4", "supportedGenerationMethods": ["generateContent"]},
]}


def _google(replies: dict[str, httpx.Response]):
    """Answers the model list, and generateContent by model name."""
    def handler(req: httpx.Request) -> httpx.Response:
        if req.method == "GET":
            return httpx.Response(200, json=GOOGLE_MODELS)
        model = req.url.path.rsplit("/", 1)[1].split(":")[0]
        reply = replies[model]
        return reply(req) if callable(reply) else reply
    return handler


def _ok(name="Martillo"):
    return httpx.Response(200, json=_gemini_reply({"items": [{"name": name}]}))


def test_model_is_tested_before_it_is_saved(client: TestClient, monkeypatch, mock_http):
    _configure(monkeypatch, gemini=True, local=False)
    setup_admin(client)
    mock_http["handler"] = _google({"gemini-9-flash": _ok(), "gemini-roto": httpx.Response(404, text="not found")})

    settings = client.get("/api/ai/settings").json()
    assert settings["models"] == [{"id": "gemini:gemini-9-flash", "label": "Gemini 9 Flash"}]
    assert settings["model"] is None and settings["auto_capture"] is True

    res = client.put("/api/ai/settings", json={"model": "gemini:gemini-9-flash"})
    assert res.status_code == 200, res.text
    assert res.json()["test"]["model"] == "gemini-9-flash"
    broken = client.put("/api/ai/settings", json={"model": "gemini:gemini-roto"})
    assert broken.status_code == 400 and "404" in broken.json()["detail"]
    for invalid in ("local", "gemini:../x", "otro"):
        assert client.put("/api/ai/settings", json={"model": invalid}).status_code == 400
    assert client.get("/api/ai/settings").json()["model"] == "gemini:gemini-9-flash"

    # The switch changes alone, without testing or touching the model
    calls = len(mock_http["calls"])
    res = client.put("/api/ai/settings", json={"auto_capture": False}).json()
    assert res == {"model": "gemini:gemini-9-flash", "auto_capture": False, "test": None}
    assert len(mock_http["calls"]) == calls
    assert client.get("/api/stats").json()["ai_auto_capture"] is False

    default = get_settings().gemini_model
    mock_http["handler"] = _google({default: _ok()})
    assert client.put("/api/ai/settings", json={"model": None}).json()["model"] is None


def test_settings_open_without_the_model_list(client: TestClient, monkeypatch, mock_http):
    _configure(monkeypatch, gemini=True, local=False)
    setup_admin(client)
    mock_http["handler"] = lambda req: httpx.Response(500)
    settings = client.get("/api/ai/settings").json()
    assert settings["enabled"] is True and settings["models"] == [] and settings["models_error"]


def test_retired_model_falls_back_to_the_default(client: TestClient, monkeypatch, mock_http):
    _configure(monkeypatch, gemini=True, local=False)
    setup_admin(client)
    default = get_settings().gemini_model
    mock_http["handler"] = _google({"gemini-9-flash": _ok()})
    client.put("/api/ai/settings", json={"model": "gemini:gemini-9-flash"})
    assert _capture(client).json()["provider"] == "gemini-9-flash"
    mock_http["handler"] = _google({"gemini-9-flash": httpx.Response(404, text="retired"), default: _ok()})
    assert _capture(client).json()["provider"] == default


def test_saturated_model_uses_the_lighter_one(client: TestClient, monkeypatch, mock_http):
    _configure(monkeypatch, gemini=True, local=False)
    setup_admin(client)
    settings = get_settings()
    busy = httpx.Response(503, json={"error": {"message": "This model is currently experiencing high demand."}})
    mock_http["handler"] = _google({settings.gemini_model: busy, settings.gemini_fallback_model: _ok()})
    assert _capture(client).json()["provider"] == settings.gemini_fallback_model
    # The next photo does not wait for the saturated model again...
    mock_http["calls"].clear()
    assert _capture(client).json()["provider"] == settings.gemini_fallback_model
    assert len(mock_http["calls"]) == 1
    # ...until some minutes later
    ai._outages.clear()
    mock_http["handler"] = _google({settings.gemini_model: _ok()})
    assert _capture(client).json()["provider"] == settings.gemini_model

    mock_http["handler"] = _google({settings.gemini_model: busy, settings.gemini_fallback_model: busy})
    failed = _capture(client)
    assert failed.status_code == 503 and "saturado" in failed.json()["detail"] and "{" not in failed.json()["detail"]


def test_choosing_the_local_model_keeps_photos_home(client: TestClient, monkeypatch, mock_http):
    _configure(monkeypatch, gemini=True, local=True)
    setup_admin(client)
    mock_http["handler"] = lambda req: httpx.Response(200, json=_local_reply({"items": [{"name": "Sierra"}]}))
    assert client.put("/api/ai/settings", json={"model": "local"}).status_code == 200
    mock_http["calls"].clear()
    mock_http["handler"] = lambda req: httpx.Response(500)
    assert _capture(client).status_code == 503
    assert {c.url.host for c in mock_http["calls"]} == {"vlm.local"}


def test_models_without_thinking_level_are_retried(client: TestClient, monkeypatch, mock_http):
    _configure(monkeypatch, gemini=True, local=False)
    setup_admin(client)

    def picky(req):
        if "thinkingConfig" in json.loads(req.content)["generationConfig"]:
            return httpx.Response(400, text="Thinking level is not supported for this model.")
        return _ok()

    mock_http["handler"] = _google({get_settings().gemini_model: picky})
    assert _capture(client).status_code == 200


def test_only_admins_change_the_model(client: TestClient, monkeypatch):
    setup_admin(client)
    create_member_and_login(client)
    assert client.get("/api/ai/settings").status_code == 403
    assert client.put("/api/ai/settings", json={"auto_capture": False}).status_code == 403
