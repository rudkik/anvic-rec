import os
import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport

os.environ["DB_PATH"] = "data/test_web.db"
os.environ["ADMIN_USER"] = "admin"
os.environ["ADMIN_PASS"] = "testpass"
os.environ["ADMIN_KEY"] = "testkey"
os.environ["BASE_URL"] = "http://localhost:8000"
os.environ["ADMIN_CHAT_ID"] = "1001"

from app import database as db
from app.main import app, _sessions


@pytest_asyncio.fixture(autouse=True)
async def fresh_db(tmp_path):
    test_db = str(tmp_path / "web.db")
    db.DB_PATH = test_db
    await db.init_db()
    _sessions.clear()
    yield


@pytest_asyncio.fixture
async def client():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


@pytest_asyncio.fixture
async def auth_client(client):
    resp = await client.post("/login", data={"username": "admin", "password": "testpass"}, follow_redirects=False)
    cookie = resp.cookies.get("session")
    client.cookies.set("session", cookie)
    return client


# ── Public ──

@pytest.mark.asyncio
async def test_payment_page_404(client):
    resp = await client.get("/p/nonexistent")
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_payment_page_ok(client):
    await db.create_page({
        "slug": "pubtest", "bank": "Pichincha", "holder_name": "Juan",
        "account_number": "12345", "amount": 50.0, "geo": "EC",
    })
    resp = await client.get("/p/pubtest")
    assert resp.status_code == 200
    assert "Pichincha" in resp.text
    assert "Juan" in resp.text
    assert "50.00" in resp.text


@pytest.mark.asyncio
async def test_payment_page_inactive_hidden(client):
    page = await db.create_page({
        "slug": "inactive", "bank": "B", "holder_name": "H",
        "account_number": "1", "amount": 10.0,
    })
    await db.update_page(page["id"], {"is_active": 0})
    resp = await client.get("/p/inactive")
    assert resp.status_code == 404


# ── Auth ──

@pytest.mark.asyncio
async def test_login_page(client):
    resp = await client.get("/login")
    assert resp.status_code == 200


@pytest.mark.asyncio
async def test_login_success(client):
    resp = await client.post("/login", data={"username": "admin", "password": "testpass"}, follow_redirects=False)
    assert resp.status_code == 303
    assert resp.headers["location"] == "/admin"
    assert "session" in resp.cookies


@pytest.mark.asyncio
async def test_login_failure(client):
    resp = await client.post("/login", data={"username": "admin", "password": "wrong"}, follow_redirects=False)
    assert resp.status_code == 200
    assert "Неверный" in resp.text


@pytest.mark.asyncio
async def test_admin_requires_auth(client):
    resp = await client.get("/admin", follow_redirects=False)
    assert resp.status_code == 302


@pytest.mark.asyncio
async def test_logout(auth_client):
    resp = await auth_client.get("/logout", follow_redirects=False)
    assert resp.status_code == 303
    resp2 = await auth_client.get("/admin", follow_redirects=False)
    assert resp2.status_code == 302


# ── Admin panel ──

@pytest.mark.asyncio
async def test_admin_panel(auth_client):
    resp = await auth_client.get("/admin")
    assert resp.status_code == 200
    assert "Конструктор" in resp.text
    assert "ГЕО" in resp.text


@pytest.mark.asyncio
async def test_admin_create_page(auth_client):
    resp = await auth_client.post("/admin/create", data={
        "bank": "TestBank", "holder_name": "TestHolder",
        "account_number": "999", "amount": "123.45",
        "geo": "EC",
    }, follow_redirects=False)
    assert resp.status_code == 303
    pages = await db.list_pages()
    assert len(pages) == 1
    assert pages[0]["bank"] == "TestBank"
    assert pages[0]["geo"] == "EC"


@pytest.mark.asyncio
async def test_admin_create_page_missing_field(auth_client):
    resp = await auth_client.post("/admin/create", data={
        "bank": "TestBank", "holder_name": "TestHolder",
    }, follow_redirects=False)
    assert resp.status_code == 400


@pytest.mark.asyncio
async def test_admin_update_page(auth_client):
    page = await db.create_page({
        "slug": "upd", "bank": "Old", "holder_name": "H",
        "account_number": "1", "amount": 10.0,
    })
    resp = await auth_client.post(f"/admin/update/{page['id']}", data={
        "bank": "NewBank", "holder_name": "NewH",
        "account_number": "1", "amount": "20",
        "geo": "CO",
    }, follow_redirects=False)
    assert resp.status_code == 303
    updated = await db.get_page_by_id(page["id"])
    assert updated["bank"] == "NewBank"
    assert updated["geo"] == "CO"


@pytest.mark.asyncio
async def test_admin_toggle(auth_client):
    page = await db.create_page({
        "slug": "tgl", "bank": "B", "holder_name": "H",
        "account_number": "1", "amount": 10.0,
    })
    assert page["is_active"] == 1
    resp = await auth_client.post(f"/admin/toggle/{page['id']}", follow_redirects=False)
    assert resp.status_code == 303
    updated = await db.get_page_by_id(page["id"])
    assert updated["is_active"] == 0


@pytest.mark.asyncio
async def test_admin_delete_page(auth_client):
    page = await db.create_page({
        "slug": "del", "bank": "B", "holder_name": "H",
        "account_number": "1", "amount": 10.0,
    })
    resp = await auth_client.post(f"/admin/delete/{page['id']}", follow_redirects=False)
    assert resp.status_code == 303
    assert await db.get_page_by_id(page["id"]) is None


# ── Presets admin ──

@pytest.mark.asyncio
async def test_admin_preset_create(auth_client):
    resp = await auth_client.post("/admin/preset/create", data={
        "name": "MyPreset", "bank": "PresetBank", "geo": "MX",
    }, follow_redirects=False)
    assert resp.status_code == 303
    presets = await db.list_presets()
    assert len(presets) == 1
    assert presets[0]["name"] == "MyPreset"
    assert presets[0]["geo"] == "MX"


@pytest.mark.asyncio
async def test_admin_preset_create_no_name(auth_client):
    resp = await auth_client.post("/admin/preset/create", data={
        "bank": "X",
    }, follow_redirects=False)
    assert resp.status_code == 400


@pytest.mark.asyncio
async def test_admin_preset_update(auth_client):
    p = await db.create_preset({"name": "Up", "bank": "Old"})
    resp = await auth_client.post(f"/admin/preset/update/{p['id']}", data={
        "name": "Up", "bank": "New", "geo": "EC",
    }, follow_redirects=False)
    assert resp.status_code == 303
    updated = await db.get_preset(p["id"])
    assert updated["bank"] == "New"


@pytest.mark.asyncio
async def test_admin_preset_delete(auth_client):
    p = await db.create_preset({"name": "Del", "bank": "Gone"})
    resp = await auth_client.post(f"/admin/preset/delete/{p['id']}", follow_redirects=False)
    assert resp.status_code == 303
    assert await db.get_preset(p["id"]) is None


# ── API ──

@pytest.mark.asyncio
async def test_api_create_page(client):
    resp = await client.post("/api/pages?key=testkey", json={
        "bank": "APIBank", "holder_name": "APIUser",
        "account_number": "111", "amount": 55.0,
    })
    assert resp.status_code == 200
    data = resp.json()
    assert "url" in data
    assert data["bank"] == "APIBank"


@pytest.mark.asyncio
async def test_api_create_page_bad_key(client):
    resp = await client.post("/api/pages?key=wrong", json={
        "bank": "B", "holder_name": "H",
        "account_number": "1", "amount": 1.0,
    })
    assert resp.status_code == 403


@pytest.mark.asyncio
async def test_api_list_pages(client):
    await db.create_page({
        "slug": "api1", "bank": "B", "holder_name": "H",
        "account_number": "1", "amount": 10.0,
    })
    resp = await client.get("/api/pages?key=testkey")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) >= 1


@pytest.mark.asyncio
async def test_api_delete_page(client):
    page = await db.create_page({
        "slug": "apidel", "bank": "B", "holder_name": "H",
        "account_number": "1", "amount": 10.0,
    })
    resp = await client.delete(f"/api/pages/{page['id']}?key=testkey")
    assert resp.status_code == 200
    assert resp.json() == {"ok": True}
    assert await db.get_page_by_id(page["id"]) is None


# ── Admin HTML geo field ──

@pytest.mark.asyncio
async def test_admin_html_has_geo_select(auth_client):
    resp = await auth_client.get("/admin")
    assert 'name="geo"' in resp.text
    assert "Ecuador" in resp.text
    assert "Colombia" in resp.text


@pytest.mark.asyncio
async def test_admin_html_shows_geo_flag(auth_client):
    await db.create_page({
        "slug": "flagtest", "bank": "B", "holder_name": "H",
        "account_number": "1", "amount": 10.0, "geo": "EC",
    })
    resp = await auth_client.get("/admin")
    assert "🇪🇨" in resp.text
