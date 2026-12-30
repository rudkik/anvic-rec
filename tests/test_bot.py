import os
import pytest

os.environ["DB_PATH"] = "data/test_bot.db"
os.environ["ADMIN_CHAT_ID"] = "1001,1002"
os.environ["BASE_URL"] = "https://test.example.com"
os.environ["BOT_TOKEN"] = ""

from app import database as db
from app import bot


@pytest.fixture(autouse=True)
def reset_env():
    bot.SUPERADMIN_IDS = {1001, 1002}
    bot.BASE_URL = "https://test.example.com"


# ── Role helpers ──

def test_is_superadmin():
    assert bot.is_superadmin(1001) is True
    assert bot.is_superadmin(1002) is True
    assert bot.is_superadmin(9999) is False


@pytest.mark.asyncio
async def test_get_effective_role_superadmin(tmp_path):
    db.DB_PATH = str(tmp_path / "r1.db")
    await db.init_db()
    role = await bot.get_effective_role(1001)
    assert role == "superadmin"


@pytest.mark.asyncio
async def test_get_effective_role_admin(tmp_path):
    db.DB_PATH = str(tmp_path / "r2.db")
    await db.init_db()
    await db.add_admin(500, "admin_user", role="admin")
    role = await bot.get_effective_role(500)
    assert role == "admin"


@pytest.mark.asyncio
async def test_get_effective_role_handler(tmp_path):
    db.DB_PATH = str(tmp_path / "r3.db")
    await db.init_db()
    await db.add_admin(600, "handler_user", role="handler")
    role = await bot.get_effective_role(600)
    assert role == "handler"


@pytest.mark.asyncio
async def test_get_effective_role_none(tmp_path):
    db.DB_PATH = str(tmp_path / "r4.db")
    await db.init_db()
    role = await bot.get_effective_role(9999)
    assert role is None


@pytest.mark.asyncio
async def test_is_allowed(tmp_path):
    db.DB_PATH = str(tmp_path / "al.db")
    await db.init_db()
    assert await bot.is_allowed(1001) is True
    assert await bot.is_allowed(9999) is False
    await db.add_admin(700, "u", role="handler")
    assert await bot.is_allowed(700) is True


@pytest.mark.asyncio
async def test_can_manage_users(tmp_path):
    db.DB_PATH = str(tmp_path / "mu.db")
    await db.init_db()
    assert await bot.can_manage_users(1001) is True
    await db.add_admin(800, "adm", role="admin")
    assert await bot.can_manage_users(800) is True
    await db.add_admin(900, "hnd", role="handler")
    assert await bot.can_manage_users(900) is False


# ── Keyboards ──

def test_main_menu_kb_superadmin():
    kb = bot.main_menu_kb("superadmin")
    rows = kb.inline_keyboard
    all_texts = [btn.text for row in rows for btn in row]
    assert any("Создать" in t for t in all_texts)
    assert any("Быстрая" in t for t in all_texts)
    assert any("страницы" in t.lower() for t in all_texts)
    assert any("Шаблоны" in t for t in all_texts)
    assert any("Пользователи" in t for t in all_texts)
    assert any("Код доступа" in t for t in all_texts)
    assert any("ГЕО" in t for t in all_texts)


def test_main_menu_kb_admin():
    kb = bot.main_menu_kb("admin")
    all_texts = [btn.text for row in kb.inline_keyboard for btn in row]
    assert any("Пользователи" in t for t in all_texts)
    assert any("Права ГЕО" in t for t in all_texts)


def test_main_menu_kb_handler():
    kb = bot.main_menu_kb("handler")
    all_texts = [btn.text for row in kb.inline_keyboard for btn in row]
    assert any("Создать" in t for t in all_texts)
    assert not any("Пользователи" in t for t in all_texts)
    assert not any("ГЕО" in t for t in all_texts)


def test_geo_kb_all():
    kb = bot.geo_kb("prefix")
    rows = kb.inline_keyboard
    assert len(rows) == 11  # 10 geo + 1 back
    assert rows[-1][0].callback_data == "menu"
    assert rows[0][0].callback_data == "prefix:EC"


def test_geo_kb_filtered():
    kb = bot.geo_kb("x", allowed_geos=["EC", "MX"])
    rows = kb.inline_keyboard
    assert len(rows) == 3  # 2 geo + 1 back
    cbs = [row[0].callback_data for row in rows[:-1]]
    assert "x:EC" in cbs
    assert "x:MX" in cbs


def test_geo_kb_empty_filter():
    kb = bot.geo_kb("x", allowed_geos=[])
    assert len(kb.inline_keyboard) == 1  # only back


def test_back_kb():
    kb = bot.back_kb()
    assert kb.inline_keyboard[0][0].callback_data == "menu"
    kb2 = bot.back_kb("users")
    assert kb2.inline_keyboard[0][0].callback_data == "users"


def test_cancel_kb():
    kb = bot.cancel_kb()
    assert kb.inline_keyboard[0][0].callback_data == "cancel"


def test_confirm_kb():
    kb = bot.confirm_kb("yes_action", "no_action")
    assert kb.inline_keyboard[0][0].callback_data == "yes_action"
    assert kb.inline_keyboard[0][1].callback_data == "no_action"


# ── Utility functions ──

def test_role_display():
    assert "Супер-админ" in bot._role_display("superadmin")
    assert "Админ" in bot._role_display("admin")
    assert "Обработчик" in bot._role_display("handler")
    assert bot._role_display("unknown") == "unknown"


def test_slug_length():
    s = bot._slug(8)
    assert len(s) == 8
    s2 = bot._slug()
    assert len(s2) == 6


def test_slug_uniqueness():
    slugs = {bot._slug() for _ in range(100)}
    assert len(slugs) == 100


def test_now_format():
    now = bot._now()
    assert "." in now
    assert ":" in now
    parts = now.split(" ")
    assert len(parts) == 2
    date_parts = parts[0].split(".")
    assert len(date_parts) == 3


def test_page_summary():
    summary = bot._page_summary({
        "bank": "Pichincha",
        "holder_name": "Juan",
        "amount": 50.0,
        "account_number": "12345",
    })
    assert "Банк: Pichincha" in summary
    assert "Получатель: Juan" in summary
    assert "Сумма: 50.0" in summary
    assert "Счёт: 12345" in summary


def test_page_summary_empty():
    summary = bot._page_summary({})
    assert summary == ""


def test_page_summary_skips_empty():
    summary = bot._page_summary({"bank": "X", "id_number": "", "holder_name": None})
    assert "Банк: X" in summary
    assert "Cédula" not in summary
    assert "Получатель" not in summary


# ── States ──

def test_states_exist():
    assert bot.NewPage.geo is not None
    assert bot.NewPage.bank is not None
    assert bot.NewPage.holder_name is not None
    assert bot.NewPage.account_type is not None
    assert bot.NewPage.account_number is not None
    assert bot.NewPage.id_number is not None
    assert bot.NewPage.amount is not None
    assert bot.NewPage.description is not None

    assert bot.QuickPage.geo is not None
    assert bot.QuickPage.preset is not None
    assert bot.QuickPage.amount is not None
    assert bot.QuickPage.description is not None

    assert bot.BulkPage.geo is not None
    assert bot.BulkPage.data is not None

    assert bot.AddUser.user_id is not None
    assert bot.AddUser.role is not None

    assert bot.GeoManage.select_user is not None
    assert bot.GeoManage.select_geo is not None
