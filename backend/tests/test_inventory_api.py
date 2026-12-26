import io
import zipfile
from pathlib import Path
from PIL import Image
from fastapi.testclient import TestClient


def _setup_and_login_admin(client: TestClient) -> dict:
    res = client.get("/api/auth/status")
    assert res.status_code == 200
    assert res.json()["needs_setup"] is True

    setup = client.post(
        "/api/auth/setup",
        json={"username": "admin", "display_name": "Administrador", "password": "secret12345"},
    )
    assert setup.status_code == 201
    return setup.json()["user"]


def test_auth_setup_login_roles_and_password_change(client: TestClient):
    _setup_and_login_admin(client)

    # Second setup must fail
    dup = client.post(
        "/api/auth/setup",
        json={"username": "admin2", "display_name": "Otro", "password": "secret12345"},
    )
    assert dup.status_code == 400

    # Create a member user
    member_res = client.post(
        "/api/users",
        json={
            "username": "maria",
            "display_name": "María",
            "password": "pass123456",
            "role": "member",
        },
    )
    assert member_res.status_code == 201
    assert member_res.json()["role"] == "member"

    # Change admin password
    ch = client.post(
        "/api/auth/change-password",
        json={"current_password": "secret12345", "new_password": "newpass123"},
    )
    assert ch.status_code == 200

    # Logout and login as member
    client.post("/api/auth/logout")
    me_unauth = client.get("/api/auth/me")
    assert me_unauth.status_code == 401

    login_m = client.post("/api/auth/login", json={"username": "maria", "password": "pass123456"})
    assert login_m.status_code == 200

    # Member cannot list/create users
    assert client.get("/api/users").status_code == 403
    assert (
        client.post(
            "/api/users",
            json={"username": "x", "display_name": "X", "password": "pass123456", "role": "member"},
        ).status_code
        == 403
    )


def test_locations_tree_cycle_prevention_and_short_code(client: TestClient):
    _setup_and_login_admin(client)

    room = client.post("/api/locations", json={"name": "Bodega", "kind": "room"}).json()
    shelf = client.post(
        "/api/locations",
        json={"name": "Estante A", "kind": "shelf", "parent_id": room["id"]},
    ).json()
    box = client.post(
        "/api/locations",
        json={"name": "Caja Roja", "kind": "box", "parent_id": shelf["id"]},
    ).json()

    assert box["full_path"] == "Bodega → Estante A → Caja Roja"
    assert len(box["short_code"]) == 8

    # Prevent moving room into its own descendant box (cycle)
    cycle = client.patch(f"/api/locations/{room['id']}", json={"parent_id": box["id"]})
    assert cycle.status_code == 400

    # Resolve by short_code (NFC/QR)
    by_code = client.get(f"/api/locations/code/{box['short_code']}")
    assert by_code.status_code == 200
    assert by_code.json()["id"] == box["id"]
    assert by_code.json()["full_path"] == "Bodega → Estante A → Caja Roja"

    # Tree structure
    tree = client.get("/api/locations/tree").json()
    assert len(tree) == 1
    assert tree[0]["children"][0]["children"][0]["id"] == box["id"]


def test_items_fts_diacritics_stock_and_recursive_filter(client: TestClient):
    _setup_and_login_admin(client)

    room = client.post("/api/locations", json={"name": "Taller", "kind": "room"}).json()
    box = client.post(
        "/api/locations",
        json={"name": "Cajón 1", "kind": "drawer", "parent_id": room["id"]},
    ).json()

    # Create asset with diacritic
    asset = client.post(
        "/api/items",
        json={
            "item_type": "asset",
            "name": "Taladro Percutor Inalámbrico",
            "brand": "Makita",
            "model": "DHP482",
            "location_id": box["id"],
            "quantity": 1,
        },
    ).json()
    assert asset["location_path"] == "Taller → Cajón 1"

    # Create consumable with low stock threshold
    cons = client.post(
        "/api/items",
        json={
            "item_type": "consumable",
            "name": "Pilas AA Alcalinas",
            "brand": "Duracell",
            "location_id": room["id"],
            "quantity": 6,
            "unit": "unid",
            "min_quantity": 4,
        },
    ).json()
    assert cons["is_low_stock"] is False

    # FTS5 search without accent ("inalambrico")
    search = client.get("/api/items", params={"q": "inalambrico"}).json()
    assert search["total"] == 1
    assert search["items"][0]["id"] == asset["id"]

    # Recursive location filter (room includes child box)
    in_room_rec = client.get(
        "/api/items", params={"location_id": room["id"], "include_children": True}
    ).json()
    assert in_room_rec["total"] == 2

    in_room_direct = client.get(
        "/api/items", params={"location_id": room["id"], "include_children": False}
    ).json()
    assert in_room_direct["total"] == 1

    # Adjust stock down to trigger low_stock_only
    adj = client.post(
        f"/api/items/{cons['id']}/adjust-stock",
        json={"delta": -3, "reason": "uso"},
    ).json()
    assert adj["quantity"] == 3
    assert adj["is_low_stock"] is True

    low = client.get("/api/items", params={"low_stock_only": True}).json()
    assert low["total"] == 1
    assert low["items"][0]["id"] == cons["id"]


def test_media_webp_and_pdf_attachments(client: TestClient):
    _setup_and_login_admin(client)
    item = client.post("/api/items", json={"name": "Sierra Circular"}).json()

    # Upload PNG -> converted to WebP
    img = Image.new("RGB", (1600, 1200), color=(217, 119, 6))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    buf.seek(0)

    up_photo = client.post(
        f"/api/items/{item['id']}/photo",
        files={"file": ("sierra.png", buf.getvalue(), "image/png")},
    )
    assert up_photo.status_code == 200
    photo_path = up_photo.json()["photo_path"]
    assert photo_path.endswith(".webp")

    # Fetch photo
    get_p = client.get(f"/api/media/photos/{photo_path}")
    assert get_p.status_code == 200
    assert get_p.headers["content-type"] == "image/webp"

    # Upload PDF receipt
    pdf_bytes = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF"
    up_att = client.post(
        f"/api/items/{item['id']}/attachments",
        data={"kind": "receipt"},
        files={"file": ("boleta.pdf", pdf_bytes, "application/pdf")},
    )
    assert up_att.status_code == 201
    att = up_att.json()
    assert att["mime_type"] == "application/pdf"

    get_a = client.get(f"/api/media/attachments/{att['file_path']}")
    assert get_a.status_code == 200
    assert get_a.headers["content-type"] == "application/pdf"


def test_loans_cycle_and_prevent_double_loan(client: TestClient):
    _setup_and_login_admin(client)
    tool = client.post("/api/items", json={"name": "Llave de Torque", "quantity": 1}).json()

    loan1 = client.post(
        "/api/loans",
        json={"item_id": tool["id"], "borrower_name": "Carlos", "due_date": "2026-12-30"},
    )
    assert loan1.status_code == 201
    loan_id = loan1.json()["id"]

    # Double loan must fail with 409
    loan2 = client.post(
        "/api/loans",
        json={"item_id": tool["id"], "borrower_name": "Pedro"},
    )
    assert loan2.status_code == 409

    # Return loan
    ret = client.post(f"/api/loans/{loan_id}/return", json={})
    assert ret.status_code == 200
    assert ret.json()["returned_at"] is not None

    # Now can loan again
    loan3 = client.post(
        "/api/loans",
        json={"item_id": tool["id"], "borrower_name": "Pedro"},
    )
    assert loan3.status_code == 201


def test_import_export_and_atomic_weekly_backup(client: TestClient, tmp_path: Path):
    _setup_and_login_admin(client)

    csv_data = (
        "nombre,tipo,marca,ubicacion,cantidad,unidad,stock_minimo\n"
        "Cinta Aisladora,consumable,3M,Bodega > Estante 1 > Caja Eléctrica,5,unid,2\n"
        "Multímetro Digital,asset,Fluke,Bodega > Estante 1 > Caja Eléctrica,1,unid,\n"
    ).encode("utf-8")

    prev = client.post(
        "/api/import/preview",
        files={"file": ("inv.csv", csv_data, "text/csv")},
    )
    assert prev.status_code == 200
    assert prev.json()["total"] == 2

    commit = client.post(
        "/api/import/commit",
        files={"file": ("inv.csv", csv_data, "text/csv")},
    )
    assert commit.status_code == 200
    assert commit.json()["imported"] == 2

    # Verify exports
    assert client.get("/api/export/xlsx").status_code == 200
    assert client.get("/api/export/csv").status_code == 200
    exp_json = client.get("/api/export/json")
    assert exp_json.status_code == 200
    assert len(exp_json.json()) == 2

    # Run backup twice and verify only 1 zip file exists (atomic replacement)
    b1 = client.post("/api/backup/run")
    assert b1.status_code == 200
    b2 = client.post("/api/backup/run")
    assert b2.status_code == 200

    backups_dir = tmp_path / "backups"
    zip_files = list(backups_dir.glob("*.zip"))
    assert len(zip_files) == 1
    assert zip_files[0].name == "inventory-backup-latest.zip"

    with zipfile.ZipFile(zip_files[0], "r") as zf:
        assert "inventory.db" in zf.namelist()


def test_backup_restore_and_https_cookie_security(client: TestClient, tmp_path: Path):
    _setup_and_login_admin(client)

    # Verify Secure cookie flag when X-Forwarded-Proto: https is present
    login_https = client.post(
        "/api/auth/login",
        json={"username": "admin", "password": "secret12345"},
        headers={"X-Forwarded-Proto": "https"},
    )
    assert login_https.status_code == 200
    assert "secure" in login_https.headers.get("set-cookie", "").lower()

    # Re-login over plain HTTP so TestClient sends the non-Secure cookie
    login_http = client.post(
        "/api/auth/login",
        json={"username": "admin", "password": "secret12345"},
    )
    assert login_http.status_code == 200

    # Create an item and generate backup
    item = client.post("/api/items", json={"name": "Taladro de Banco"}).json()
    client.post("/api/backup/run")
    zip_bytes = (tmp_path / "backups" / "inventory-backup-latest.zip").read_bytes()

    # Delete item, then restore backup
    client.delete(f"/api/items/{item['id']}")
    assert client.get("/api/items").json()["total"] == 0

    restore_res = client.post(
        "/api/backup/restore",
        files={"file": ("backup.zip", zip_bytes, "application/zip")},
    )
    assert restore_res.status_code == 200
    assert restore_res.json()["items_count"] == 1
    # Restoring closes every session
    assert client.get("/api/items").status_code == 401
    assert client.post("/api/auth/login", json={"username": "admin", "password": "secret12345"}).status_code == 200
    assert client.get("/api/items").json()["total"] == 1

    # Invalid ZIP must fail with 400
    bad_res = client.post(
        "/api/backup/restore",
        files={"file": ("bad.zip", b"not-a-zip", "application/zip")},
    )
    assert bad_res.status_code == 400

    # Member user must be rejected with 403
    client.post(
        "/api/users",
        json={
            "username": "miembro",
            "display_name": "Miembro",
            "password": "password123",
            "role": "member",
        },
    )
    client.post("/api/auth/login", json={"username": "miembro", "password": "password123"})
    member_restore = client.post(
        "/api/backup/restore",
        files={"file": ("backup.zip", zip_bytes, "application/zip")},
    )
    assert member_restore.status_code == 403
