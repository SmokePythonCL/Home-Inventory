from fastapi.testclient import TestClient


def setup_admin(client: TestClient) -> dict:
    res = client.post(
        "/api/auth/setup",
        json={"username": "admin", "display_name": "Administrador", "password": "secret12345"},
    )
    assert res.status_code == 201
    return res.json()["user"]


def create_member_and_login(client: TestClient) -> None:
    res = client.post(
        "/api/users",
        json={"username": "maria", "display_name": "María", "password": "pass123456", "role": "member"},
    )
    assert res.status_code == 201
    client.post("/api/auth/logout")
    assert client.post("/api/auth/login", json={"username": "maria", "password": "pass123456"}).status_code == 200
