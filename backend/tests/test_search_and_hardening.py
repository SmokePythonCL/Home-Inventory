from fastapi.testclient import TestClient

from tests.helpers import create_member_and_login, setup_admin


def _names(res) -> list[str]:
    return [i["name"] for i in res.json()["items"]]


def _seed(client: TestClient) -> dict:
    bodega = client.post("/api/locations", json={"name": "Bodega Patio", "kind": "room"}).json()
    for name, brand in [
        ("Taladro percutor", "Bosch"),
        ("Llave inglesa", "Stanley"),
        ("Destornillador eléctrico", "Makita"),
        ("Pilas AA", "Duracell"),
    ]:
        client.post("/api/items", json={"name": name, "brand": brand, "location_id": bodega["id"]})
    return bodega


def test_search_prefix_substring_typo_and_accents(client: TestClient):
    setup_admin(client)
    _seed(client)

    assert _names(client.get("/api/search", params={"q": "tala"})) == ["Taladro percutor"]
    # Substring inside a word (trigram pass)
    assert "Taladro percutor" in _names(client.get("/api/search", params={"q": "aladro"}))
    # Typo (fuzzy pass)
    assert "Taladro percutor" in _names(client.get("/api/search", params={"q": "taldro"}))
    assert "Destornillador eléctrico" in _names(client.get("/api/search", params={"q": "electrico"}))
    assert "Llave inglesa" in _names(client.get("/api/search", params={"q": "stanly"}))
    # Unrelated text finds nothing
    assert _names(client.get("/api/search", params={"q": "refrigerador"})) == []

    # The inventory list shares the same matching
    listed = client.get("/api/items", params={"q": "taldro", "sort": "relevance"}).json()
    assert [i["name"] for i in listed["items"]] == ["Taladro percutor"]


def test_search_returns_locations(client: TestClient):
    setup_admin(client)
    bodega = _seed(client)
    res = client.get("/api/search", params={"q": "bodega"}).json()
    assert [loc["id"] for loc in res["locations"]] == [bodega["id"]]
    by_code = client.get("/api/search", params={"q": bodega["short_code"]}).json()
    assert by_code["locations"][0]["id"] == bodega["id"]


def test_search_index_follows_updates_and_deletes(client: TestClient):
    setup_admin(client)
    item = client.post("/api/items", json={"name": "Esmeril angular"}).json()
    client.patch(f"/api/items/{item['id']}", json={"name": "Amoladora angular"})
    assert _names(client.get("/api/search", params={"q": "moladora"})) == ["Amoladora angular"]
    assert _names(client.get("/api/search", params={"q": "esmeril"})) == []
    client.delete(f"/api/items/{item['id']}")
    assert _names(client.get("/api/search", params={"q": "moladora"})) == []


def test_login_rate_limit(client: TestClient):
    setup_admin(client)
    client.post("/api/auth/logout")
    for _ in range(5):
        res = client.post("/api/auth/login", json={"username": "admin", "password": "bad"})
        assert res.status_code == 401
    blocked = client.post("/api/auth/login", json={"username": "admin", "password": "secret12345"})
    assert blocked.status_code == 429
    assert int(blocked.headers["Retry-After"]) > 0


def test_backups_require_admin(client: TestClient):
    setup_admin(client)
    create_member_and_login(client)
    assert client.get("/api/backup/download").status_code == 403
    assert client.post("/api/backup/run").status_code == 403


def test_migrations_can_run_again_after_a_crash(client: TestClient):
    from app.database import MIGRATIONS, get_connection, init_db

    conn = get_connection()
    try:
        # Simulate a crash after the DDL ran but before user_version was saved
        conn.execute("PRAGMA user_version = 0")
        conn.commit()
    finally:
        conn.close()
    init_db()
    conn = get_connection()
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == len(MIGRATIONS)
    finally:
        conn.close()
