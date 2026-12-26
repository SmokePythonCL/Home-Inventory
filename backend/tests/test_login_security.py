import re
import time

import httpx
import jwt
import pytest
from fastapi.testclient import TestClient

from app import cli
from app.config import get_settings
from app.database import get_connection
from app.services import totp, turnstile
from tests.helpers import setup_admin
from tests.test_mcp_oauth import _auth_params, _pkce, _register

PASSWORD = "secret12345"
CREDENTIALS = {"username": "admin", "password": PASSWORD}
TUNNEL = {"cf-connecting-ip": "203.0.113.7", "x-forwarded-proto": "https"}


@pytest.fixture()
def public(client: TestClient, monkeypatch):
    """The app as seen through the Cloudflare tunnel, with a captcha that accepts "good"."""
    monkeypatch.setenv("TURNSTILE_SITE_KEY", "site")
    monkeypatch.setenv("TURNSTILE_SECRET", "secret")
    monkeypatch.setenv("PUBLIC_URL", "https://inventario.example.com")
    get_settings.cache_clear()
    reply = {"success": True, "action": "login", "hostname": "inventario.example.com"}

    def verify(token, ip):
        assert ip in ("203.0.113.7", "198.51.100.9")
        return reply if token == "good" else {"success": False, "error-codes": ["invalid-input-response"]}

    monkeypatch.setattr(turnstile, "_siteverify", verify)
    setup_admin(client)
    browser = TestClient(client.app, client=("127.0.0.1", 50000), headers=TUNNEL, base_url="https://testserver")
    browser.captcha_reply = reply
    return browser


def _enable_totp(client: TestClient) -> tuple[str, list[str]]:
    """Leaves the current step unused, so tests can log in right away."""
    secret = client.post("/api/auth/totp/setup", json={"password": PASSWORD}).json()["secret"]
    step = int(time.time() // 30)
    res = client.post("/api/auth/totp/enable", json={"code": totp.code_at(secret, step - 1)})
    assert res.status_code == 200, res.text
    return secret, res.json()["recovery_codes"]


def _code(secret: str) -> str:
    return totp.code_at(secret, int(time.time() // 30))


# --- Captcha ---


def test_captcha_is_required_only_from_the_internet(client: TestClient, public: TestClient):
    assert public.get("/api/auth/status").json()["captcha_site_key"] == "site"
    assert client.get("/api/auth/status").json()["captcha_site_key"] is None

    assert public.post("/api/auth/login", json=CREDENTIALS).status_code == 400
    assert public.post("/api/auth/login", json={**CREDENTIALS, "captcha_token": "bad"}).status_code == 400
    assert public.post("/api/auth/login", json={**CREDENTIALS, "captcha_token": "good"}).status_code == 200
    # LAN: no captcha, so the login still works without internet
    assert client.post("/api/auth/login", json=CREDENTIALS).status_code == 200


@pytest.mark.parametrize("wrong", [{"action": "contact"}, {"hostname": "evil.example"}, {"action": None}])
def test_captcha_solved_elsewhere_is_refused(public: TestClient, wrong):
    public.captcha_reply.update(wrong)
    assert public.post("/api/auth/login", json={**CREDENTIALS, "captcha_token": "good"}).status_code == 400


def test_captcha_outage_refuses_public_logins(public: TestClient, monkeypatch):
    def down(token, ip):
        raise httpx.ConnectError("sin red")

    monkeypatch.setattr(turnstile, "_siteverify", down)
    assert public.post("/api/auth/login", json={**CREDENTIALS, "captcha_token": "good"}).status_code == 400


def test_strangers_cannot_lock_the_account(client: TestClient, public: TestClient):
    for _ in range(5):
        res = public.post("/api/auth/login", json={"username": "admin", "password": "x", "captcha_token": "good"})
        assert res.status_code == 401
    assert public.post("/api/auth/login", json={**CREDENTIALS, "captcha_token": "good"}).status_code == 429
    elsewhere = TestClient(client.app, client=("127.0.0.1", 50001), headers={"cf-connecting-ip": "198.51.100.9"})
    assert elsewhere.post("/api/auth/login", json={**CREDENTIALS, "captcha_token": "good"}).status_code == 200
    assert client.post("/api/auth/login", json=CREDENTIALS).status_code == 200


# --- Second factor ---


@pytest.mark.parametrize(
    "seconds,expected",
    [(59, "94287082"), (1111111109, "07081804"), (1111111111, "14050471"), (1234567890, "89005924"), (20000000000, "65353130")],
)
def test_totp_matches_rfc6238_vectors(seconds, expected):
    secret = "GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ"  # base32 of the RFC's "12345678901234567890"
    assert totp.code_at(secret, seconds // 30, digits=8) == expected


def test_totp_login_codes_work_once(client: TestClient):
    setup_admin(client)
    secret, _ = _enable_totp(client)
    assert client.get("/api/auth/me").json()["user"]["totp_enabled"] is True
    client.cookies.clear()

    first = client.post("/api/auth/login", json=CREDENTIALS)
    assert first.json()["needs_totp"] is True and "user" not in first.json()
    assert not first.cookies
    challenge = first.json()["challenge"]

    # The challenge proves only the password: it is not a session
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {challenge}"}).status_code == 401
    # And a session is not a challenge
    code = _code(secret)
    assert client.post("/api/auth/login/totp", json={"challenge": challenge, "code": "000000"}).status_code == 401
    assert client.post("/api/auth/login/totp", json={"challenge": challenge, "code": f" {code[:3]} {code[3:]}"}).status_code == 200
    session = client.cookies["hi_session"]
    assert client.post("/api/auth/login/totp", json={"challenge": session, "code": code}).status_code == 410
    assert client.get("/api/auth/me").status_code == 200

    client.cookies.clear()
    challenge = client.post("/api/auth/login", json=CREDENTIALS).json()["challenge"]
    assert client.post("/api/auth/login/totp", json={"challenge": challenge, "code": code}).status_code == 401


def test_recovery_codes_are_single_use_and_stored_hashed(client: TestClient):
    setup_admin(client)
    _, codes = _enable_totp(client)
    assert len(set(codes)) == 8
    db = get_connection()
    stored = [r["code_hash"] for r in db.execute("SELECT code_hash FROM user_recovery_codes")]
    db.close()
    assert not set(stored) & {c.replace("-", "") for c in codes}

    for expected in (200, 401):
        client.cookies.clear()
        challenge = client.post("/api/auth/login", json=CREDENTIALS).json()["challenge"]
        res = client.post("/api/auth/login/totp", json={"challenge": challenge, "code": codes[0].lower()})
        assert res.status_code == expected


def test_totp_guessing_is_blocked(client: TestClient):
    setup_admin(client)
    secret, _ = _enable_totp(client)
    client.cookies.clear()
    challenge = client.post("/api/auth/login", json=CREDENTIALS).json()["challenge"]
    for _ in range(10):
        assert client.post("/api/auth/login/totp", json={"challenge": challenge, "code": "AAAAA-AAAAA"}).status_code == 401
    # A new password login does not reset the count
    challenge = client.post("/api/auth/login", json=CREDENTIALS).json()["challenge"]
    assert client.post("/api/auth/login/totp", json={"challenge": challenge, "code": _code(secret)}).status_code == 429


def test_totp_needs_password_and_can_be_disabled(client: TestClient):
    setup_admin(client)
    assert client.post("/api/auth/totp/setup", json={"password": "bad"}).status_code == 400
    # A secret that was never confirmed does not affect the login
    client.post("/api/auth/totp/setup", json={"password": PASSWORD})
    assert "user" in client.post("/api/auth/login", json=CREDENTIALS).json()

    secret, codes = _enable_totp(client)
    assert client.post("/api/auth/totp/setup", json={"password": PASSWORD}).status_code == 400
    assert client.post("/api/auth/totp/disable", json={"password": "bad", "code": _code(secret)}).status_code == 400
    assert client.post("/api/auth/totp/disable", json={"password": PASSWORD, "code": codes[1]}).status_code == 200
    assert "user" in client.post("/api/auth/login", json=CREDENTIALS).json()


def test_cli_disables_the_second_factor(client: TestClient):
    setup_admin(client)
    _enable_totp(client)
    assert cli.disable_2fa("nadie") == 1
    assert cli.disable_2fa("Admin") == 0
    assert client.get("/api/auth/me").status_code == 401
    assert "user" in client.post("/api/auth/login", json=CREDENTIALS).json()


def test_oauth_login_asks_for_captcha_and_second_factor(client: TestClient, public: TestClient):
    secret, _ = _enable_totp(client)
    form = {**_auth_params(_register(client), _pkce()[1]), "resource": ""}
    login = {**form, "step": "login", **CREDENTIALS}

    page = public.post("/oauth/authorize", data=login)
    assert page.status_code == 401 and 'data-sitekey="site"' in page.text
    assert "https://challenges.cloudflare.com" in page.headers["content-security-policy"]

    page = public.post("/oauth/authorize", data={**login, "cf-turnstile-response": "good"})
    assert 'value="totp"' in page.text and "granted_scope" not in page.text
    assert not public.cookies
    challenge = re.search(r'name="challenge" value="([^"]+)"', page.text)[1]
    second = {**form, "step": "totp", "challenge": challenge}
    assert public.post("/oauth/authorize", data={**second, "code": "000000"}).status_code == 401
    page = public.post("/oauth/authorize", data={**second, "code": _code(secret)})
    assert page.status_code == 200 and "granted_scope" in page.text


# --- Sessions ---


def test_password_change_closes_other_sessions_and_assistants(client: TestClient):
    setup_admin(client)
    other = TestClient(client.app)
    other.post("/api/auth/login", json=CREDENTIALS)
    db = get_connection()
    db.execute("INSERT INTO oauth_clients (client_id, client_name, redirect_uris) VALUES ('c', 'c', 'https://x')")
    db.execute(
        "INSERT INTO oauth_tokens (client_id, user_id, scope, access_token_hash, refresh_token_hash, expires_at, refresh_expires_at)"
        " VALUES ('c', 1, 'inventory:read', 'a', 'r', '2099', '2099')"
    )
    db.commit()

    res = client.post("/api/auth/change-password", json={"current_password": PASSWORD, "new_password": "otra-clave-larga"})
    assert res.status_code == 200
    assert client.get("/api/auth/me").status_code == 200  # this device stays
    assert other.get("/api/auth/me").status_code == 401
    assert db.execute("SELECT revoked_at FROM oauth_tokens").fetchone()[0]
    db.close()


def test_logout_all_and_tokens_without_version(client: TestClient):
    user = setup_admin(client)
    old = jwt.encode({"sub": str(user["id"]), "exp": time.time() + 600}, get_settings().secret_key, algorithm="HS256")
    bearer = {"Authorization": f"Bearer {old}"}
    fresh = TestClient(client.app)
    assert fresh.get("/api/auth/me", headers=bearer).status_code == 200  # issued before this feature
    assert client.post("/api/auth/logout-all").status_code == 200
    assert fresh.get("/api/auth/me", headers=bearer).status_code == 401
    assert client.get("/api/auth/me").status_code == 200


def test_new_passwords_need_ten_characters(client: TestClient):
    setup_admin(client)
    body = {"username": "maria", "display_name": "María", "password": "corta1234"}
    assert client.post("/api/users", json=body).status_code == 422


# --- Surface ---


def test_api_map_is_not_published(client: TestClient):
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert "openapi" not in client.get(path).text.lower()


def test_security_headers(client: TestClient, public: TestClient):
    local = client.get("/api/health").headers
    assert local["x-content-type-options"] == "nosniff" and local["x-frame-options"] == "DENY"
    assert "strict-transport-security" not in local
    assert "content-security-policy" not in local
    assert "strict-transport-security" in public.get("/api/health").headers


def test_ai_requests_are_limited_per_user(client: TestClient):
    setup_admin(client)
    codes = [client.get("/api/images/search", params={"q": ""}).status_code for _ in range(31)]
    assert codes[-1] == 429 and 429 not in codes[:-1]
