import base64
import hashlib
import re
import secrets
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.ratelimit import mcp_request_limiter, oauth_register_limiter, oauth_token_limiter
from tests.helpers import setup_admin

REDIRECT = "https://claude.ai/api/mcp/auth_callback"
RESOURCE = "http://testserver/api/mcp"


@pytest.fixture(autouse=True)
def _reset_limiters():
    for limiter in (mcp_request_limiter, oauth_register_limiter, oauth_token_limiter):
        limiter.reset()


def _pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def _register(client: TestClient) -> str:
    res = client.post("/api/oauth/register", json={"client_name": "Claude", "redirect_uris": [REDIRECT]})
    assert res.status_code == 201, res.text
    return res.json()["client_id"]


def _auth_params(client_id: str, challenge: str, scope: str = "inventory:read inventory:write") -> dict:
    return {
        "response_type": "code", "client_id": client_id, "redirect_uri": REDIRECT,
        "code_challenge": challenge, "code_challenge_method": "S256", "state": "xyz",
        "scope": scope, "resource": RESOURCE,
    }


def _consent(client: TestClient, params: dict, allow_write: bool = True) -> str:
    """Logs in on the consent page if needed, approves, and returns the code."""
    page = client.get("/oauth/authorize", params=params)
    assert page.status_code == 200
    assert page.headers["x-frame-options"] == "DENY"
    form = {k: v for k, v in params.items() if k != "response_type"}
    if 'name="step" value="login"' in page.text:
        page = client.post("/oauth/authorize", data={**form, "step": "login", "username": "admin", "password": "secret12345"})
        assert page.status_code == 200
    csrf = re.search(r'name="csrf" value="([0-9a-f]+)"', page.text).group(1)
    granted = ["inventory:read"] + (["inventory:write"] if allow_write else [])
    res = client.post(
        "/oauth/authorize",
        data={**form, "step": "consent", "csrf": csrf, "decision": "allow", "granted_scope": granted},
        follow_redirects=False,
    )
    assert res.status_code == 303
    location = urlparse(res.headers["location"])
    assert f"{location.scheme}://{location.netloc}{location.path}" == REDIRECT
    query = parse_qs(location.query)
    assert query["state"] == ["xyz"]
    return query["code"][0]


def _tokens(client: TestClient, client_id: str, code: str, verifier: str) -> dict:
    res = client.post("/api/oauth/token", data={
        "grant_type": "authorization_code", "client_id": client_id, "code": code,
        "redirect_uri": REDIRECT, "code_verifier": verifier,
    })
    assert res.status_code == 200, res.text
    return res.json()


def _rpc(client: TestClient, token: str, method: str, params: dict | None = None, id_: int = 1):
    return client.post(
        "/api/mcp",
        json={"jsonrpc": "2.0", "id": id_, "method": method, "params": params or {}},
        headers={"Authorization": f"Bearer {token}"},
    )


def _connect(client: TestClient, allow_write: bool = True) -> tuple[str, dict]:
    setup_admin(client)
    client.post("/api/auth/logout")
    client_id = _register(client)
    verifier, challenge = _pkce()
    code = _consent(client, _auth_params(client_id, challenge), allow_write)
    return client_id, _tokens(client, client_id, code, verifier)


def test_metadata_and_unauthorized_challenge(client: TestClient):
    meta = client.get("/.well-known/oauth-authorization-server").json()
    assert meta["code_challenge_methods_supported"] == ["S256"]
    assert meta["registration_endpoint"].endswith("/api/oauth/register")
    prm = client.get("/.well-known/oauth-protected-resource/api/mcp").json()
    assert prm["resource"] == RESOURCE

    res = client.post("/api/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize"})
    assert res.status_code == 401
    assert 'resource_metadata="http://testserver/.well-known/oauth-protected-resource/api/mcp"' in res.headers["www-authenticate"]


def test_full_flow_tools_refresh_and_revoke(client: TestClient):
    client_id, tokens = _connect(client)
    access = tokens["access_token"]
    assert tokens["scope"] == "inventory:read inventory:write"

    init = _rpc(client, access, "initialize", {"protocolVersion": "2025-06-18"}).json()
    assert init["result"]["protocolVersion"] == "2025-06-18"
    assert client.post("/api/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"},
                       headers={"Authorization": f"Bearer {access}"}).status_code == 202

    names = {t["name"] for t in _rpc(client, access, "tools/list").json()["result"]["tools"]}
    assert {"search_items", "create_item", "adjust_stock", "import_inbox_purchase"} <= names

    created = _rpc(client, access, "tools/call", {"name": "create_item", "arguments": {"name": "Taladro percutor", "brand": "Bosch"}}).json()
    item = created["result"]["structuredContent"]
    assert item["name"] == "Taladro percutor" and created["result"]["isError"] is False

    found = _rpc(client, access, "tools/call", {"name": "search_items", "arguments": {"query": "taldro"}}).json()
    assert found["result"]["structuredContent"]["items"][0]["id"] == item["id"]

    adjusted = _rpc(client, access, "tools/call", {"name": "adjust_stock", "arguments": {"item_id": item["id"], "delta": 2, "reason": "reposicion"}}).json()
    assert adjusted["result"]["structuredContent"]["quantity"] == 3

    missing = _rpc(client, access, "tools/call", {"name": "get_item", "arguments": {"item_id": 9999}}).json()
    assert missing["result"]["isError"] is True and "no encontrado" in missing["result"]["content"][0]["text"]
    bad_args = _rpc(client, access, "tools/call", {"name": "adjust_stock", "arguments": {"item_id": "x"}}).json()
    assert bad_args["result"]["isError"] is True

    # Refresh rotates both tokens; the old ones stop working
    refreshed = client.post("/api/oauth/token", data={"grant_type": "refresh_token", "client_id": client_id, "refresh_token": tokens["refresh_token"]})
    assert refreshed.status_code == 200
    new = refreshed.json()
    assert _rpc(client, access, "ping").status_code == 401
    assert _rpc(client, new["access_token"], "ping").status_code == 200

    # Revocation
    assert client.post("/api/oauth/revoke", data={"token": new["access_token"], "client_id": client_id}).status_code == 200
    assert _rpc(client, new["access_token"], "ping").status_code == 401


def test_read_only_grant_hides_write_tools(client: TestClient):
    _, tokens = _connect(client, allow_write=False)
    assert tokens["scope"] == "inventory:read"
    names = {t["name"] for t in _rpc(client, tokens["access_token"], "tools/list").json()["result"]["tools"]}
    assert "search_items" in names and "create_item" not in names
    res = _rpc(client, tokens["access_token"], "tools/call", {"name": "create_item", "arguments": {"name": "X"}}).json()
    assert res["result"]["isError"] is True


def test_code_is_single_use_and_pkce_is_checked(client: TestClient):
    setup_admin(client)
    client_id = _register(client)
    verifier, challenge = _pkce()
    code = _consent(client, _auth_params(client_id, challenge))

    wrong = client.post("/api/oauth/token", data={"grant_type": "authorization_code", "client_id": client_id, "code": code, "redirect_uri": REDIRECT, "code_verifier": _pkce()[0]})
    assert wrong.status_code == 400 and wrong.json()["error"] == "invalid_grant"

    first = _tokens(client, client_id, code, verifier)
    replay = client.post("/api/oauth/token", data={"grant_type": "authorization_code", "client_id": client_id, "code": code, "redirect_uri": REDIRECT, "code_verifier": verifier})
    assert replay.status_code == 400
    # The replay revokes the tokens the code produced
    assert _rpc(client, first["access_token"], "ping").status_code == 401


def test_authorize_rejects_unknown_redirect_and_requires_pkce(client: TestClient):
    setup_admin(client)
    client_id = _register(client)
    _, challenge = _pkce()
    params = _auth_params(client_id, challenge)
    bad_redirect = client.get("/oauth/authorize", params={**params, "redirect_uri": "https://evil.example/cb"}, follow_redirects=False)
    assert bad_redirect.status_code == 400  # shown, never redirected
    # Malformed requests are shown, never redirected (open registration would make that an open redirect)
    no_pkce = client.get("/oauth/authorize", params={**params, "code_challenge": ""}, follow_redirects=False)
    assert no_pkce.status_code == 400 and "location" not in no_pkce.headers
    bad_type = client.get("/oauth/authorize", params={**params, "response_type": "token"}, follow_redirects=False)
    assert bad_type.status_code == 400 and "location" not in bad_type.headers
    wrong_resource = client.get("/oauth/authorize", params={**params, "resource": "https://other.example/api/mcp"})
    assert wrong_resource.status_code == 400

    assert client.post("/api/oauth/register", json={"redirect_uris": ["http://evil.example/cb"]}).status_code == 400
    userinfo = client.post("/api/oauth/register", json={"redirect_uris": ["https://claude.ai@evil.example/cb"]})
    assert userinfo.status_code == 400


def test_consent_requires_valid_csrf(client: TestClient):
    setup_admin(client)
    client_id = _register(client)
    _, challenge = _pkce()
    form = {k: v for k, v in _auth_params(client_id, challenge).items() if k != "response_type"}
    res = client.post("/oauth/authorize", data={**form, "step": "consent", "csrf": "0" * 64, "decision": "allow"}, follow_redirects=False)
    assert res.status_code == 400


def test_connections_list_and_revoke(client: TestClient):
    _, tokens = _connect(client)
    client.post("/api/auth/login", json={"username": "admin", "password": "secret12345"})
    conns = client.get("/api/oauth/connections").json()
    assert len(conns) == 1 and conns[0]["client_name"] == "Claude"
    assert client.delete(f"/api/oauth/connections/{conns[0]['id']}").status_code == 200
    assert _rpc(client, tokens["access_token"], "ping").status_code == 401


def test_reused_refresh_token_revokes_the_grant(client: TestClient):
    client_id, tokens = _connect(client)
    refresh = lambda rt: client.post("/api/oauth/token", data={"grant_type": "refresh_token", "client_id": client_id, "refresh_token": rt})
    rotated = refresh(tokens["refresh_token"]).json()
    reuse = refresh(tokens["refresh_token"])
    assert reuse.status_code == 400 and "reuse" in reuse.json()["error_description"]
    # The legitimate holder loses access too: the grant is gone
    assert _rpc(client, rotated["access_token"], "ping").status_code == 401
    assert refresh(rotated["refresh_token"]).status_code == 400


def test_public_login_failures_do_not_lock_the_pwa_account(client: TestClient):
    setup_admin(client)
    client.post("/api/auth/logout")
    client_id = _register(client)
    _, challenge = _pkce()
    form = {k: v for k, v in _auth_params(client_id, challenge).items() if k != "response_type"}
    # cloudflared runs on the same host: requests arrive from loopback with CF-Connecting-IP
    tunnel = TestClient(client.app, client=("127.0.0.1", 50000))
    for i in range(6):
        tunnel.post("/oauth/authorize", data={**form, "step": "login", "username": "admin", "password": "bad"},
                    headers={"cf-connecting-ip": f"203.0.113.{i}"})
    # Different public IPs failing on the consent page must not block the owner in the PWA
    assert client.post("/api/auth/login", json={"username": "admin", "password": "secret12345"}).status_code == 200


def test_public_login_is_throttled_per_ip(client: TestClient):
    setup_admin(client)
    client.post("/api/auth/logout")
    client_id = _register(client)
    _, challenge = _pkce()
    form = {k: v for k, v in _auth_params(client_id, challenge).items() if k != "response_type"}
    for _ in range(5):
        client.post("/oauth/authorize", data={**form, "step": "login", "username": "admin", "password": "bad"})
    blocked = client.post("/oauth/authorize", data={**form, "step": "login", "username": "admin", "password": "secret12345"})
    assert "Demasiados intentos" in blocked.text


def test_batches_are_capped(client: TestClient):
    _, tokens = _connect(client)
    batch = [{"jsonrpc": "2.0", "id": i, "method": "ping"} for i in range(21)]
    res = client.post("/api/mcp", json=batch, headers={"Authorization": f"Bearer {tokens['access_token']}"})
    assert res.status_code == 429
    ok = client.post("/api/mcp", json=batch[:3], headers={"Authorization": f"Bearer {tokens['access_token']}"})
    assert ok.status_code == 200 and len(ok.json()) == 3


def test_restoring_a_backup_drops_oauth_grants(client: TestClient):
    _, tokens = _connect(client)
    client.post("/api/auth/login", json={"username": "admin", "password": "secret12345"})
    backup = client.get("/api/backup/download").content
    res = client.post("/api/backup/restore", files={"file": ("b.zip", backup, "application/zip")})
    assert res.status_code == 200, res.text
    assert _rpc(client, tokens["access_token"], "ping").status_code == 401


@pytest.mark.parametrize(
    ("value", "origin"),
    [
        ("https://inv.example.com", "https://inv.example.com"),
        ("https://inv.example.com/api/mcp/", "https://inv.example.com"),
        ("/api/mcp", "http://testserver"),  # not a URL: falls back to the request host
        ("inv.example.com", "http://testserver"),
    ],
)
def test_metadata_is_absolute_whatever_public_url_says(client: TestClient, monkeypatch, value, origin):
    monkeypatch.setenv("PUBLIC_URL", value)
    get_settings.cache_clear()
    meta = client.get("/.well-known/oauth-authorization-server").json()
    assert meta["issuer"] == origin
    assert meta["authorization_endpoint"] == f"{origin}/oauth/authorize"
