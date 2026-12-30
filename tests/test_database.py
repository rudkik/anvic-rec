import os
import asyncio
import pytest
import pytest_asyncio

os.environ["DB_PATH"] = "data/test.db"

from app import database as db


@pytest_asyncio.fixture(autouse=True)
async def fresh_db(tmp_path):
    test_db = str(tmp_path / "test.db")
    db.DB_PATH = test_db
    await db.init_db()
    yield
    if os.path.exists(test_db):
        os.remove(test_db)


# ── init_db ──

@pytest.mark.asyncio
async def test_init_db_creates_tables():
    import aiosqlite
    async with aiosqlite.connect(db.DB_PATH) as conn:
        cur = await conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
        )
        tables = {r[0] for r in await cur.fetchall()}
    expected = {"pages", "presets", "bot_admins", "access_codes", "geo_access", "requisite_log"}
    assert expected.issubset(tables), f"Missing tables: {expected - tables}"


@pytest.mark.asyncio
async def test_init_db_idempotent():
    await db.init_db()
    await db.init_db()


# ── GEO helpers ──

def test_geo_list_has_entries():
    assert len(db.GEO_LIST) >= 10


def test_geo_map_matches_list():
    for code, flag, name in db.GEO_LIST:
        assert code in db.GEO_MAP
        assert db.GEO_MAP[code] == (flag, name)


def test_geo_display_known():
    assert db.geo_display("EC") == "🇪🇨 Ecuador"
    assert db.geo_display("CO") == "🇨🇴 Colombia"


def test_geo_display_unknown():
    assert db.geo_display("ZZ") == "ZZ"
    assert db.geo_display("") == ""
    assert db.geo_display(None) == ""


# ── Admins ──

@pytest.mark.asyncio
async def test_add_and_check_admin():
    await db.add_admin(111, "alice", role="handler")
    assert await db.is_admin(111) is True
    assert await db.is_admin(999) is False


@pytest.mark.asyncio
async def test_get_role():
    await db.add_admin(222, "bob", role="admin")
    assert await db.get_role(222) == "admin"
    assert await db.get_role(999) is None


@pytest.mark.asyncio
async def test_set_role():
    await db.add_admin(333, "carol", role="handler")
    assert await db.get_role(333) == "handler"
    await db.set_role(333, "admin")
    assert await db.get_role(333) == "admin"


@pytest.mark.asyncio
async def test_add_admin_upserts():
    await db.add_admin(444, "dan", role="handler")
    await db.add_admin(444, "daniel", role="admin")
    admins = await db.list_admins()
    dan = [a for a in admins if a["user_id"] == 444]
    assert len(dan) == 1
    assert dan[0]["username"] == "daniel"
    assert dan[0]["role"] == "admin"


@pytest.mark.asyncio
async def test_remove_admin_cleans_geo():
    await db.add_admin(555, "eve", role="handler")
    await db.add_geo_access(555, "EC")
    await db.add_geo_access(555, "CO")
    assert len(await db.get_geo_access(555)) == 2
    await db.remove_admin(555)
    assert await db.is_admin(555) is False
    assert len(await db.get_geo_access(555)) == 0


@pytest.mark.asyncio
async def test_list_admins():
    await db.add_admin(10, "a", role="admin")
    await db.add_admin(20, "b", role="handler")
    await db.add_admin(30, "c", role="handler")
    admins = await db.list_admins()
    assert len(admins) == 3


@pytest.mark.asyncio
async def test_list_admins_by_role():
    await db.add_admin(10, "a", role="admin")
    await db.add_admin(20, "b", role="handler")
    await db.add_admin(30, "c", role="handler")
    handlers = await db.list_admins_by_role("handler")
    assert len(handlers) == 2
    admins = await db.list_admins_by_role("admin")
    assert len(admins) == 1


# ── GEO Access ──

@pytest.mark.asyncio
async def test_add_get_geo_access():
    await db.add_geo_access(100, "EC")
    await db.add_geo_access(100, "CO")
    geos = await db.get_geo_access(100)
    assert set(geos) == {"EC", "CO"}


@pytest.mark.asyncio
async def test_add_geo_access_idempotent():
    await db.add_geo_access(100, "EC")
    await db.add_geo_access(100, "EC")
    geos = await db.get_geo_access(100)
    assert geos.count("EC") == 1


@pytest.mark.asyncio
async def test_remove_geo_access():
    await db.add_geo_access(100, "EC")
    await db.add_geo_access(100, "CO")
    await db.remove_geo_access(100, "EC")
    geos = await db.get_geo_access(100)
    assert geos == ["CO"]


@pytest.mark.asyncio
async def test_set_geo_access_replaces():
    await db.add_geo_access(100, "EC")
    await db.add_geo_access(100, "CO")
    await db.set_geo_access(100, ["MX", "BR"])
    geos = await db.get_geo_access(100)
    assert set(geos) == {"MX", "BR"}


@pytest.mark.asyncio
async def test_geo_access_empty_user():
    geos = await db.get_geo_access(999)
    assert geos == []


# ── Access Codes ──

@pytest.mark.asyncio
async def test_create_and_redeem_code():
    await db.create_code("TESTCODE")
    assert await db.redeem_code("TESTCODE", 100) is True


@pytest.mark.asyncio
async def test_code_single_use():
    await db.create_code("ONCE")
    assert await db.redeem_code("ONCE", 100) is True
    assert await db.redeem_code("ONCE", 200) is False


@pytest.mark.asyncio
async def test_invalid_code():
    assert await db.redeem_code("NONEXISTENT", 100) is False


# ── Requisite Log ──

@pytest.mark.asyncio
async def test_log_requisite_change():
    await db.log_requisite_change(
        page_id=1, user_id=100, username="testuser",
        full_name="Test User", action="create",
        old_data="", new_data="Bank: Pichincha",
    )
    import aiosqlite
    async with aiosqlite.connect(db.DB_PATH) as conn:
        cur = await conn.execute("SELECT COUNT(*) FROM requisite_log")
        count = (await cur.fetchone())[0]
    assert count == 1


@pytest.mark.asyncio
async def test_log_multiple_actions():
    await db.log_requisite_change(1, 100, "u", "N", "create", "", "new")
    await db.log_requisite_change(1, 100, "u", "N", "toggle", "on", "off")
    await db.log_requisite_change(1, 200, "v", "M", "delete", "data", "")
    import aiosqlite
    async with aiosqlite.connect(db.DB_PATH) as conn:
        cur = await conn.execute("SELECT COUNT(*) FROM requisite_log")
        count = (await cur.fetchone())[0]
    assert count == 3


# ── Presets ──

@pytest.mark.asyncio
async def test_create_preset():
    p = await db.create_preset({"name": "Test", "bank": "Pichincha", "geo": "EC"})
    assert p["name"] == "Test"
    assert p["bank"] == "Pichincha"
    assert p["geo"] == "EC"


@pytest.mark.asyncio
async def test_get_preset():
    p = await db.create_preset({"name": "Get", "bank": "BanEcuador"})
    fetched = await db.get_preset(p["id"])
    assert fetched is not None
    assert fetched["name"] == "Get"


@pytest.mark.asyncio
async def test_get_preset_nonexistent():
    assert await db.get_preset(9999) is None


@pytest.mark.asyncio
async def test_list_presets():
    await db.create_preset({"name": "A", "bank": "X"})
    await db.create_preset({"name": "B", "bank": "Y"})
    presets = await db.list_presets()
    assert len(presets) == 2


@pytest.mark.asyncio
async def test_list_presets_by_geo():
    await db.create_preset({"name": "EC1", "bank": "X", "geo": "EC"})
    await db.create_preset({"name": "CO1", "bank": "Y", "geo": "CO"})
    await db.create_preset({"name": "NoGeo", "bank": "Z"})
    ec = await db.list_presets_by_geo("EC")
    assert len(ec) == 1
    assert ec[0]["name"] == "EC1"


@pytest.mark.asyncio
async def test_update_preset():
    p = await db.create_preset({"name": "Up", "bank": "Old"})
    updated = await db.update_preset(p["id"], {"bank": "New"})
    assert updated["bank"] == "New"
    assert updated["name"] == "Up"


@pytest.mark.asyncio
async def test_update_preset_empty():
    p = await db.create_preset({"name": "NoOp", "bank": "Same"})
    result = await db.update_preset(p["id"], {})
    assert result["bank"] == "Same"


@pytest.mark.asyncio
async def test_delete_preset():
    p = await db.create_preset({"name": "Del", "bank": "Gone"})
    await db.delete_preset(p["id"])
    assert await db.get_preset(p["id"]) is None


@pytest.mark.asyncio
async def test_preset_filters_unknown_fields():
    p = await db.create_preset({"name": "Filter", "bank": "OK", "unknown_field": "bad"})
    assert p["name"] == "Filter"


# ── Pages ──

@pytest.mark.asyncio
async def test_create_page():
    p = await db.create_page({
        "slug": "abc123", "bank": "Pichincha", "holder_name": "Juan",
        "account_number": "12345", "amount": 50.0, "geo": "EC", "created_by": 111,
    })
    assert p["slug"] == "abc123"
    assert p["bank"] == "Pichincha"
    assert p["geo"] == "EC"
    assert p["created_by"] == 111
    assert p["is_active"] == 1


@pytest.mark.asyncio
async def test_get_page_by_slug():
    await db.create_page({
        "slug": "getme", "bank": "B", "holder_name": "H",
        "account_number": "1", "amount": 10.0,
    })
    p = await db.get_page("getme")
    assert p is not None
    assert p["slug"] == "getme"


@pytest.mark.asyncio
async def test_get_page_inactive_hidden():
    page = await db.create_page({
        "slug": "hidden", "bank": "B", "holder_name": "H",
        "account_number": "1", "amount": 10.0,
    })
    await db.update_page(page["id"], {"is_active": 0})
    assert await db.get_page("hidden") is None


@pytest.mark.asyncio
async def test_get_page_by_id():
    page = await db.create_page({
        "slug": "byid", "bank": "B", "holder_name": "H",
        "account_number": "1", "amount": 10.0,
    })
    fetched = await db.get_page_by_id(page["id"])
    assert fetched is not None
    assert fetched["slug"] == "byid"


@pytest.mark.asyncio
async def test_get_page_by_id_nonexistent():
    assert await db.get_page_by_id(9999) is None


@pytest.mark.asyncio
async def test_list_pages():
    await db.create_page({"slug": "p1", "bank": "B", "holder_name": "H", "account_number": "1", "amount": 1.0})
    await db.create_page({"slug": "p2", "bank": "B", "holder_name": "H", "account_number": "2", "amount": 2.0})
    pages = await db.list_pages()
    assert len(pages) == 2


@pytest.mark.asyncio
async def test_list_pages_by_geo():
    await db.create_page({"slug": "g1", "bank": "B", "holder_name": "H", "account_number": "1", "amount": 1.0, "geo": "EC"})
    await db.create_page({"slug": "g2", "bank": "B", "holder_name": "H", "account_number": "2", "amount": 2.0, "geo": "CO"})
    ec_pages = await db.list_pages_by_geo("EC")
    assert len(ec_pages) == 1
    assert ec_pages[0]["slug"] == "g1"


@pytest.mark.asyncio
async def test_update_page():
    page = await db.create_page({
        "slug": "upd", "bank": "Old", "holder_name": "H",
        "account_number": "1", "amount": 10.0,
    })
    updated = await db.update_page(page["id"], {"bank": "New", "amount": 99.0})
    assert updated["bank"] == "New"
    assert updated["amount"] == 99.0


@pytest.mark.asyncio
async def test_update_page_filters_bad_fields():
    page = await db.create_page({
        "slug": "filt", "bank": "B", "holder_name": "H",
        "account_number": "1", "amount": 10.0,
    })
    result = await db.update_page(page["id"], {"bank": "OK", "hacker_field": "bad"})
    assert result["bank"] == "OK"


@pytest.mark.asyncio
async def test_update_page_empty():
    page = await db.create_page({
        "slug": "noop", "bank": "B", "holder_name": "H",
        "account_number": "1", "amount": 10.0,
    })
    result = await db.update_page(page["id"], {})
    assert result["bank"] == "B"


@pytest.mark.asyncio
async def test_delete_page():
    page = await db.create_page({
        "slug": "del", "bank": "B", "holder_name": "H",
        "account_number": "1", "amount": 10.0,
    })
    await db.delete_page(page["id"])
    assert await db.get_page_by_id(page["id"]) is None


@pytest.mark.asyncio
async def test_page_defaults():
    page = await db.create_page({
        "slug": "defs", "bank": "B", "holder_name": "H",
        "account_number": "1", "amount": 10.0,
    })
    assert page["currency"] == "USD"
    assert page["account_type"] == "ahorros"
    assert page["description"] == "Pago"
    assert page["is_active"] == 1
