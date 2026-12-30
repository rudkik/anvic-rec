import asyncio
import logging
import os
import secrets
import string
from datetime import datetime

from aiogram import Bot, Dispatcher, Router, F
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import (
    Message, CallbackQuery,
    InlineKeyboardMarkup, InlineKeyboardButton,
)

from . import database as db

BOT_TOKEN = os.getenv("BOT_TOKEN", "")
SUPERADMIN_IDS = {int(x) for x in os.getenv("ADMIN_CHAT_ID", "").split(",") if x.strip()}
BASE_URL = os.getenv("BASE_URL", "http://localhost:8000")

logging.basicConfig(level=logging.INFO)
router = Router()
_bot_ref: Bot | None = None
_web_bot: Bot | None = None


def _get_bot() -> Bot | None:
    global _web_bot
    if _bot_ref:
        return _bot_ref
    if BOT_TOKEN and _web_bot is None:
        _web_bot = Bot(token=BOT_TOKEN)
    return _web_bot


def _slug(n=6):
    return "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(n))


def _now() -> str:
    return datetime.now().strftime("%d.%m.%Y %H:%M:%S")


def _user_info(user) -> str:
    parts = []
    if user.username:
        parts.append(f"@{user.username}")
    parts.append(f"{user.full_name}")
    parts.append(f"ID: {user.id}")
    return ", ".join(parts)


# ── Roles ──

def is_superadmin(user_id: int) -> bool:
    return user_id in SUPERADMIN_IDS


async def get_effective_role(user_id: int) -> str | None:
    if is_superadmin(user_id):
        return "superadmin"
    return await db.get_role(user_id)


async def is_allowed(user_id: int) -> bool:
    return is_superadmin(user_id) or await db.is_admin(user_id)


async def can_manage_users(user_id: int) -> bool:
    role = await get_effective_role(user_id)
    return role in ("superadmin", "admin")


# ── Keyboards ──

def main_menu_kb(role: str) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(text="📝 Создать ссылку", callback_data="new"),
         InlineKeyboardButton(text="⚡ Быстрая (шаблон)", callback_data="quick")],
        [InlineKeyboardButton(text="📋 Мои страницы", callback_data="list"),
         InlineKeyboardButton(text="📂 Шаблоны", callback_data="presets")],
    ]
    if role in ("superadmin", "admin"):
        rows.append([
            InlineKeyboardButton(text="👥 Пользователи", callback_data="users"),
            InlineKeyboardButton(text="🔑 Код доступа", callback_data="gencode"),
        ])
    if role in ("superadmin", "admin"):
        rows.append([
            InlineKeyboardButton(text="🛡 Права ГЕО", callback_data="geo_manage"),
        ])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def geo_kb(prefix: str = "geo", allowed_geos: list[str] | None = None) -> InlineKeyboardMarkup:
    rows = []
    for code, flag, name in db.GEO_LIST:
        if allowed_geos is not None and code not in allowed_geos:
            continue
        rows.append([InlineKeyboardButton(text=f"{flag} {name}", callback_data=f"{prefix}:{code}")])
    rows.append([InlineKeyboardButton(text="🔙 Назад", callback_data="menu")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def back_kb(cb: str = "menu") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="🔙 Назад в меню", callback_data=cb)]
    ])


def cancel_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="❌ Отмена", callback_data="cancel")]
    ])


def confirm_kb(yes_cb: str, no_cb: str = "cancel") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Да", callback_data=yes_cb),
         InlineKeyboardButton(text="❌ Нет", callback_data=no_cb)]
    ])


# ── States ──

class NewPage(StatesGroup):
    geo = State()
    bank = State()
    holder_name = State()
    account_type = State()
    account_number = State()
    id_number = State()
    alias = State()
    cvu = State()
    amount = State()
    description = State()


class QuickPage(StatesGroup):
    geo = State()
    preset = State()
    amount = State()
    description = State()


class BulkPage(StatesGroup):
    geo = State()
    data = State()


class AddUser(StatesGroup):
    user_id = State()
    role = State()


class GeoManage(StatesGroup):
    select_user = State()
    select_geo = State()


# ── /start & menu ──

@router.message(CommandStart())
async def cmd_start(msg: Message, state: FSMContext):
    await state.clear()
    uid = msg.from_user.id if msg.from_user else 0
    role = await get_effective_role(uid)
    if not role:
        await msg.answer(
            "🔒 <b>Доступ ограничен</b>\n\n"
            "Введите код доступа командой:\n"
            "/code ВАШ_КОД\n\n"
            "или просто отправьте код сообщением.",
            parse_mode="HTML",
        )
        return
    await msg.answer(
        f"🏠 <b>Главное меню</b>\n\n"
        f"Роль: <b>{_role_display(role)}</b>\n"
        f"Выберите действие:",
        parse_mode="HTML",
        reply_markup=main_menu_kb(role),
    )


def _role_display(role: str) -> str:
    return {"superadmin": "🛡 Супер-админ", "admin": "👑 Админ", "handler": "🔧 Обработчик"}.get(role, role)


@router.callback_query(F.data == "menu")
async def cb_menu(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    role = await get_effective_role(cb.from_user.id)
    if not role:
        await cb.answer("Нет доступа", show_alert=True)
        return
    await cb.message.edit_text(
        f"🏠 <b>Главное меню</b>\n\n"
        f"Роль: <b>{_role_display(role)}</b>\n"
        f"Выберите действие:",
        parse_mode="HTML",
        reply_markup=main_menu_kb(role),
    )
    await cb.answer()


@router.callback_query(F.data == "cancel")
async def cb_cancel(cb: CallbackQuery, state: FSMContext):
    await state.clear()
    await cb.message.edit_text("❌ Отменено.", reply_markup=back_kb())
    await cb.answer()


@router.message(Command("cancel"))
async def cmd_cancel(msg: Message, state: FSMContext):
    await state.clear()
    await msg.answer("❌ Отменено.", reply_markup=back_kb())


# ── Access codes ──

@router.message(Command("code"))
async def cmd_code(msg: Message):
    uid = msg.from_user.id
    if await is_allowed(uid):
        await msg.answer("✅ У вас уже есть доступ. Напишите /start.")
        return
    parts = (msg.text or "").strip().split(maxsplit=1)
    if len(parts) < 2:
        await msg.answer("Использование: /code ВАШ_КОД")
        return
    await _try_code(msg, parts[1].strip())


async def _try_code(msg: Message, code: str):
    uid = msg.from_user.id
    if await db.redeem_code(code, uid):
        await db.add_admin(uid, msg.from_user.username or "", role="handler")
        await msg.answer(
            "✅ <b>Доступ выдан!</b>\n\n"
            "Напишите /start для начала работы.",
            parse_mode="HTML",
        )
    else:
        await msg.answer("❌ Неверный или уже использованный код.")


@router.callback_query(F.data == "gencode")
async def cb_gencode(cb: CallbackQuery):
    if not await can_manage_users(cb.from_user.id):
        await cb.answer("Нет прав", show_alert=True)
        return
    code = _slug(8)
    await db.create_code(code)
    await cb.message.edit_text(
        f"🔑 <b>Код доступа создан</b>\n\n"
        f"Код: <code>{code}</code>\n\n"
        f"Передайте его пользователю.\n"
        f"Он вводит: /code {code}",
        parse_mode="HTML",
        reply_markup=back_kb(),
    )
    await cb.answer()


# ── Users management ──

@router.callback_query(F.data == "users")
async def cb_users(cb: CallbackQuery):
    if not await can_manage_users(cb.from_user.id):
        await cb.answer("Нет прав", show_alert=True)
        return
    admins = await db.list_admins()
    lines = ["👥 <b>Пользователи</b>\n"]

    lines.append("🛡 <b>Супер-админы</b> (из .env):")
    for sid in sorted(SUPERADMIN_IDS):
        lines.append(f"  • {sid}")

    for role_key, role_label in [("admin", "👑 Админы"), ("handler", "🔧 Обработчики")]:
        role_users = [a for a in admins if a.get("role") == role_key]
        lines.append(f"\n{role_label}:")
        if role_users:
            for a in role_users:
                uname = f" @{a['username']}" if a["username"] else ""
                geos = await db.get_geo_access(a["user_id"])
                geo_str = ", ".join(db.geo_display(g) for g in geos) if geos else "все"
                lines.append(f"  • {a['user_id']}{uname} — ГЕО: {geo_str}")
        else:
            lines.append("  нет")

    rows = [
        [InlineKeyboardButton(text="➕ Добавить пользователя", callback_data="user_add")],
        [InlineKeyboardButton(text="🗑 Удалить пользователя", callback_data="user_del")],
        [InlineKeyboardButton(text="🔄 Изменить роль", callback_data="user_role")],
        [InlineKeyboardButton(text="🔙 Назад", callback_data="menu")],
    ]
    await cb.message.edit_text(
        "\n".join(lines),
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )
    await cb.answer()


@router.callback_query(F.data == "user_add")
async def cb_user_add(cb: CallbackQuery, state: FSMContext):
    if not await can_manage_users(cb.from_user.id):
        await cb.answer("Нет прав", show_alert=True)
        return
    await state.set_state(AddUser.user_id)
    await cb.message.edit_text(
        "➕ <b>Добавить пользователя</b>\n\n"
        "Отправьте Telegram ID пользователя:",
        parse_mode="HTML",
        reply_markup=cancel_kb(),
    )
    await cb.answer()


@router.message(AddUser.user_id)
async def s_user_id(msg: Message, state: FSMContext):
    try:
        uid = int(msg.text.strip())
    except (ValueError, AttributeError):
        await msg.answer("❌ ID должен быть числом. Попробуйте снова:", reply_markup=cancel_kb())
        return
    await state.update_data(target_uid=uid)
    caller_role = await get_effective_role(msg.from_user.id)
    rows = [[InlineKeyboardButton(text="🔧 Обработчик", callback_data="setrole:handler")]]
    if caller_role == "superadmin":
        rows.insert(0, [InlineKeyboardButton(text="👑 Админ", callback_data="setrole:admin")])
    rows.append([InlineKeyboardButton(text="❌ Отмена", callback_data="cancel")])
    await msg.answer(
        f"Выберите роль для пользователя <b>{uid}</b>:",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )


@router.callback_query(F.data.startswith("setrole:"))
async def cb_setrole(cb: CallbackQuery, state: FSMContext):
    role = cb.data.split(":")[1]
    data = await state.get_data()
    uid = data.get("target_uid")
    if not uid:
        await cb.answer("Ошибка", show_alert=True)
        return
    caller_role = await get_effective_role(cb.from_user.id)
    if role == "admin" and caller_role != "superadmin":
        await cb.answer("Только супер-админ может назначать админов", show_alert=True)
        return
    await db.add_admin(uid, "", role=role)
    await state.clear()
    await cb.message.edit_text(
        f"✅ Пользователь <b>{uid}</b> добавлен с ролью <b>{_role_display(role)}</b>",
        parse_mode="HTML",
        reply_markup=back_kb("users"),
    )
    await cb.answer()


@router.callback_query(F.data == "user_del")
async def cb_user_del(cb: CallbackQuery):
    if not await can_manage_users(cb.from_user.id):
        await cb.answer("Нет прав", show_alert=True)
        return
    admins = await db.list_admins()
    caller_role = await get_effective_role(cb.from_user.id)
    rows = []
    for a in admins:
        if a["user_id"] in SUPERADMIN_IDS:
            continue
        if caller_role != "superadmin" and a.get("role") == "admin":
            continue
        uname = f" @{a['username']}" if a["username"] else ""
        label = f"{_role_display(a.get('role', 'handler'))} {a['user_id']}{uname}"
        rows.append([InlineKeyboardButton(text=label, callback_data=f"delu:{a['user_id']}")])
    rows.append([InlineKeyboardButton(text="🔙 Назад", callback_data="users")])
    await cb.message.edit_text(
        "🗑 <b>Удалить пользователя</b>\n\nВыберите:",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )
    await cb.answer()


@router.callback_query(F.data.startswith("delu:"))
async def cb_delu(cb: CallbackQuery):
    uid = int(cb.data.split(":")[1])
    if uid in SUPERADMIN_IDS:
        await cb.answer("Нельзя удалить супер-админа", show_alert=True)
        return
    await db.remove_admin(uid)
    await cb.message.edit_text(
        f"✅ Пользователь <b>{uid}</b> удалён.",
        parse_mode="HTML",
        reply_markup=back_kb("users"),
    )
    await cb.answer()


@router.callback_query(F.data == "user_role")
async def cb_user_role(cb: CallbackQuery):
    caller_role = await get_effective_role(cb.from_user.id)
    if caller_role != "superadmin":
        await cb.answer("Только супер-админ", show_alert=True)
        return
    admins = await db.list_admins()
    rows = []
    for a in admins:
        if a["user_id"] in SUPERADMIN_IDS:
            continue
        uname = f" @{a['username']}" if a["username"] else ""
        cur_role = a.get("role", "handler")
        new_role = "admin" if cur_role == "handler" else "handler"
        label = f"{a['user_id']}{uname}: {_role_display(cur_role)} → {_role_display(new_role)}"
        rows.append([InlineKeyboardButton(text=label, callback_data=f"chrole:{a['user_id']}:{new_role}")])
    rows.append([InlineKeyboardButton(text="🔙 Назад", callback_data="users")])
    await cb.message.edit_text(
        "🔄 <b>Изменить роль</b>\n\nНажмите для переключения:",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )
    await cb.answer()


@router.callback_query(F.data.startswith("chrole:"))
async def cb_chrole(cb: CallbackQuery):
    parts = cb.data.split(":")
    uid = int(parts[1])
    new_role = parts[2]
    await db.set_role(uid, new_role)
    await cb.message.edit_text(
        f"✅ Роль пользователя <b>{uid}</b> изменена на <b>{_role_display(new_role)}</b>",
        parse_mode="HTML",
        reply_markup=back_kb("users"),
    )
    await cb.answer()


# ── GEO access management ──

@router.callback_query(F.data == "geo_manage")
async def cb_geo_manage(cb: CallbackQuery):
    if not is_superadmin(cb.from_user.id):
        caller_role = await get_effective_role(cb.from_user.id)
        if caller_role != "admin":
            await cb.answer("Нет прав", show_alert=True)
            return
    admins = await db.list_admins()
    handlers = [a for a in admins if a.get("role") == "handler"]
    if not handlers:
        await cb.message.edit_text(
            "🛡 <b>Права ГЕО</b>\n\nНет обработчиков. Сначала добавьте пользователей.",
            parse_mode="HTML",
            reply_markup=back_kb(),
        )
        await cb.answer()
        return
    rows = []
    for h in handlers:
        uname = f" @{h['username']}" if h["username"] else ""
        geos = await db.get_geo_access(h["user_id"])
        geo_str = ", ".join(geos) if geos else "нет"
        rows.append([InlineKeyboardButton(
            text=f"🔧 {h['user_id']}{uname} [{geo_str}]",
            callback_data=f"geou:{h['user_id']}",
        )])
    rows.append([InlineKeyboardButton(text="🔙 Назад", callback_data="menu")])
    await cb.message.edit_text(
        "🛡 <b>Управление ГЕО-доступом</b>\n\n"
        "Выберите обработчика для настройки:",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )
    await cb.answer()


@router.callback_query(F.data.startswith("geou:"))
async def cb_geo_user(cb: CallbackQuery):
    uid = int(cb.data.split(":")[1])
    geos = await db.get_geo_access(uid)
    rows = []
    for code, flag, name in db.GEO_LIST:
        check = "✅" if code in geos else "⬜"
        rows.append([InlineKeyboardButton(
            text=f"{check} {flag} {name}",
            callback_data=f"geotgl:{uid}:{code}",
        )])
    rows.append([InlineKeyboardButton(text="🔙 Назад", callback_data="geo_manage")])
    await cb.message.edit_text(
        f"🛡 <b>ГЕО-доступ для {uid}</b>\n\n"
        "Нажмите для включения/выключения:",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )
    await cb.answer()


@router.callback_query(F.data.startswith("geotgl:"))
async def cb_geo_toggle(cb: CallbackQuery):
    parts = cb.data.split(":")
    uid = int(parts[1])
    geo = parts[2]
    geos = await db.get_geo_access(uid)
    if geo in geos:
        await db.remove_geo_access(uid, geo)
    else:
        await db.add_geo_access(uid, geo)
    geos = await db.get_geo_access(uid)
    rows = []
    for code, flag, name in db.GEO_LIST:
        check = "✅" if code in geos else "⬜"
        rows.append([InlineKeyboardButton(
            text=f"{check} {flag} {name}",
            callback_data=f"geotgl:{uid}:{code}",
        )])
    rows.append([InlineKeyboardButton(text="🔙 Назад", callback_data="geo_manage")])
    await cb.message.edit_text(
        f"🛡 <b>ГЕО-доступ для {uid}</b>\n\n"
        "Нажмите для включения/выключения:",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )
    await cb.answer()


# ── Create page (step by step) ──

@router.callback_query(F.data == "new")
async def cb_new(cb: CallbackQuery, state: FSMContext):
    role = await get_effective_role(cb.from_user.id)
    if not role:
        await cb.answer("Нет доступа", show_alert=True)
        return
    allowed_geos = None
    if role == "handler":
        allowed_geos = await db.get_geo_access(cb.from_user.id)
        if not allowed_geos:
            await cb.message.edit_text(
                "🚫 У вас нет доступа ни к одному ГЕО.\n"
                "Обратитесь к администратору.",
                reply_markup=back_kb(),
            )
            await cb.answer()
            return
    await state.set_state(NewPage.geo)
    await cb.message.edit_text(
        "📝 <b>Создание страницы</b>\n\n"
        "🌍 Выберите ГЕО:",
        parse_mode="HTML",
        reply_markup=geo_kb("ngeo", allowed_geos),
    )
    await cb.answer()


@router.callback_query(F.data.startswith("ngeo:"))
async def cb_new_geo(cb: CallbackQuery, state: FSMContext):
    geo = cb.data.split(":")[1]
    await state.update_data(geo=geo)
    await state.set_state(NewPage.bank)

    rows = [
        [InlineKeyboardButton(text="📋 Одним сообщением (шаблон)", callback_data="bulk_input")],
        [InlineKeyboardButton(text="✏️ По шагам", callback_data="step_input")],
        [InlineKeyboardButton(text="❌ Отмена", callback_data="cancel")],
    ]
    await cb.message.edit_text(
        f"📝 ГЕО: <b>{db.geo_display(geo)}</b>\n\n"
        "Как ввести данные?",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )
    await cb.answer()


@router.callback_query(F.data == "step_input")
async def cb_step_input(cb: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    geo = data.get("geo", "")
    if geo == "AR":
        await state.set_state(NewPage.holder_name)
        await cb.message.edit_text(
            "👤 Введите <b>имя получателя (Nombre)</b>:",
            parse_mode="HTML",
            reply_markup=cancel_kb(),
        )
    else:
        await state.set_state(NewPage.bank)
        await cb.message.edit_text(
            "🏦 Введите <b>банк</b>:",
            parse_mode="HTML",
            reply_markup=cancel_kb(),
        )
    await cb.answer()


@router.callback_query(F.data == "bulk_input")
async def cb_bulk_input(cb: CallbackQuery, state: FSMContext):
    data = await state.get_data()
    geo = data.get("geo", "")
    await state.set_state(BulkPage.data)
    if geo == "AR":
        example = (
            "<code>Имя: Juan Perez\n"
            "Alias: juan.perez.mp\n"
            "CVU: 0000003100012345678901\n"
            "Сумма: 50000\n"
            "Описание: Depósito inicial</code>\n\n"
            "💡 Обязательные: Имя, CVU, Сумма"
        )
    else:
        example = (
            "<code>Банк: Pichincha\n"
            "Имя: Juan Perez\n"
            "Тип: ahorros\n"
            "Счёт: 2213634596\n"
            "Cédula: 0958374076\n"
            "Сумма: 50.00\n"
            "Описание: Pago por servicio</code>\n\n"
            "💡 Обязательные: Банк, Имя, Счёт, Сумма"
        )
    await cb.message.edit_text(
        f"📋 <b>Шаблонный ввод</b> ({db.geo_display(geo)})\n\n"
        f"Отправьте данные одним сообщением в формате:\n\n{example}",
        parse_mode="HTML",
        reply_markup=cancel_kb(),
    )
    await cb.answer()


@router.message(BulkPage.data)
async def s_bulk_data(msg: Message, state: FSMContext):
    data = await state.get_data()
    geo = data.get("geo", "")
    text = msg.text.strip() if msg.text else ""

    parsed = {}
    field_map = {
        "банк": "bank", "bank": "bank",
        "имя": "holder_name", "получатель": "holder_name", "name": "holder_name", "nombre": "holder_name",
        "тип": "account_type", "type": "account_type",
        "счёт": "account_number", "счет": "account_number", "номер": "account_number", "account": "account_number",
        "cédula": "id_number", "cedula": "id_number", "документ": "id_number",
        "alias": "alias", "алиас": "alias",
        "cvu": "cvu", "cbu": "cvu",
        "сумма": "amount", "amount": "amount", "monto": "amount",
        "описание": "description", "description": "description", "desc": "description",
    }

    for line in text.split("\n"):
        line = line.strip()
        if ":" not in line:
            continue
        key, val = line.split(":", 1)
        key = key.strip().lower()
        val = val.strip()
        if key in field_map:
            parsed[field_map[key]] = val

    missing = []
    if geo == "AR":
        for req, label in [("holder_name", "Имя"), ("cvu", "CVU"), ("amount", "Сумма")]:
            if req not in parsed:
                missing.append(label)
    else:
        for req, label in [("bank", "Банк"), ("holder_name", "Имя"), ("account_number", "Счёт"), ("amount", "Сумма")]:
            if req not in parsed:
                missing.append(label)

    if missing:
        await msg.answer(
            f"❌ Не хватает полей: <b>{', '.join(missing)}</b>\n\n"
            "Попробуйте ещё раз или нажмите Отмена.",
            parse_mode="HTML",
            reply_markup=cancel_kb(),
        )
        return

    try:
        parsed["amount"] = float(parsed["amount"].replace(",", "."))
    except ValueError:
        await msg.answer("❌ Сумма должна быть числом. Попробуйте снова:", reply_markup=cancel_kb())
        return

    if geo == "AR":
        parsed.setdefault("currency", "ARS")
        parsed.setdefault("description", "Depósito inicial para comenzar nuestra colaboración")
    else:
        parsed.setdefault("account_type", "ahorros")
        parsed.setdefault("currency", "USD")
    parsed.setdefault("description", "Pago")
    parsed["geo"] = geo
    parsed["slug"] = _slug()
    parsed["created_by"] = msg.from_user.id

    page = await db.create_page(parsed)
    await state.clear()

    await db.log_requisite_change(
        page["id"], msg.from_user.id, msg.from_user.username or "",
        msg.from_user.full_name, "create", "", _page_summary(parsed),
    )

    geo_flag = db.geo_display(geo)
    link = f"{BASE_URL}/p/{parsed['slug']}"
    await msg.answer(
        f"✅ <b>Страница создана!</b>\n\n"
        f"🌍 ГЕО: {geo_flag}\n"
        f"🔗 Ссылка: {link}\n"
        f"👤 {_user_info(msg.from_user)}\n"
        f"📅 {_now()}",
        parse_mode="HTML",
        reply_markup=back_kb(),
    )
    await _notify_creation(msg.from_user, page, link, geo)


@router.message(NewPage.bank)
async def s_bank(msg: Message, state: FSMContext):
    await state.update_data(bank=msg.text.strip())
    await state.set_state(NewPage.holder_name)
    await msg.answer("👤 Введите <b>имя получателя</b>:", parse_mode="HTML", reply_markup=cancel_kb())


@router.message(NewPage.holder_name)
async def s_holder(msg: Message, state: FSMContext):
    await state.update_data(holder_name=msg.text.strip())
    data = await state.get_data()
    if data.get("geo") == "AR":
        await state.set_state(NewPage.alias)
        await msg.answer("🏷 Введите <b>Alias</b> (или «-» чтобы пропустить):", parse_mode="HTML", reply_markup=cancel_kb())
    else:
        await state.set_state(NewPage.account_type)
        rows = [
            [InlineKeyboardButton(text="💳 Ahorros (Сберегательный)", callback_data="atype:ahorros")],
            [InlineKeyboardButton(text="💳 Corriente (Текущий)", callback_data="atype:corriente")],
            [InlineKeyboardButton(text="❌ Отмена", callback_data="cancel")],
        ]
        await msg.answer(
            "💳 Выберите <b>тип счёта</b>:",
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
        )


@router.callback_query(F.data.startswith("atype:"))
async def cb_atype(cb: CallbackQuery, state: FSMContext):
    atype = cb.data.split(":")[1]
    await state.update_data(account_type=atype)
    await state.set_state(NewPage.account_number)
    await cb.message.edit_text(
        "🔢 Введите <b>номер счёта</b>:",
        parse_mode="HTML",
        reply_markup=cancel_kb(),
    )
    await cb.answer()


@router.message(NewPage.account_number)
async def s_number(msg: Message, state: FSMContext):
    await state.update_data(account_number=msg.text.strip())
    await state.set_state(NewPage.id_number)
    await msg.answer("🆔 Введите <b>Cédula / документ</b> (или «-» чтобы пропустить):", parse_mode="HTML", reply_markup=cancel_kb())


@router.message(NewPage.id_number)
async def s_id(msg: Message, state: FSMContext):
    val = msg.text.strip()
    if val == "-":
        val = ""
    await state.update_data(id_number=val)
    await state.set_state(NewPage.amount)
    await msg.answer("💰 Введите <b>сумму</b>:", parse_mode="HTML", reply_markup=cancel_kb())


@router.message(NewPage.alias)
async def s_alias(msg: Message, state: FSMContext):
    val = msg.text.strip()
    if val == "-":
        val = ""
    await state.update_data(alias=val)
    await state.set_state(NewPage.cvu)
    await msg.answer("🔢 Введите <b>CVU</b>:", parse_mode="HTML", reply_markup=cancel_kb())


@router.message(NewPage.cvu)
async def s_cvu(msg: Message, state: FSMContext):
    await state.update_data(cvu=msg.text.strip())
    await state.set_state(NewPage.amount)
    await msg.answer("💰 Введите <b>сумму</b>:", parse_mode="HTML", reply_markup=cancel_kb())


@router.message(NewPage.amount)
async def s_amount(msg: Message, state: FSMContext):
    try:
        amount = float(msg.text.strip().replace(",", "."))
    except ValueError:
        await msg.answer("❌ Введите число:", reply_markup=cancel_kb())
        return
    await state.update_data(amount=amount)
    await state.set_state(NewPage.description)
    await msg.answer("📝 Введите <b>описание платежа</b> (или «.» для «Pago»):", parse_mode="HTML", reply_markup=cancel_kb())


@router.message(NewPage.description)
async def s_desc(msg: Message, state: FSMContext):
    data = await state.get_data()
    desc = msg.text.strip()
    if not desc or desc == ".":
        desc = "Pago"
    data["description"] = desc
    data["slug"] = _slug()
    if data.get("geo") == "AR":
        data.setdefault("currency", "ARS")
    else:
        data.setdefault("currency", "USD")
    data["created_by"] = msg.from_user.id
    page = await db.create_page(data)
    await state.clear()

    await db.log_requisite_change(
        page["id"], msg.from_user.id, msg.from_user.username or "",
        msg.from_user.full_name, "create", "", _page_summary(data),
    )

    geo = data.get("geo", "")
    geo_flag = db.geo_display(geo)
    link = f"{BASE_URL}/p/{data['slug']}"
    await msg.answer(
        f"✅ <b>Страница создана!</b>\n\n"
        f"🌍 ГЕО: {geo_flag}\n"
        f"🔗 Ссылка: {link}\n"
        f"👤 {_user_info(msg.from_user)}\n"
        f"📅 {_now()}",
        parse_mode="HTML",
        reply_markup=back_kb(),
    )
    await _notify_creation(msg.from_user, page, link, geo)


# ── Quick create (from preset) ──

@router.callback_query(F.data == "quick")
async def cb_quick(cb: CallbackQuery, state: FSMContext):
    role = await get_effective_role(cb.from_user.id)
    if not role:
        await cb.answer("Нет доступа", show_alert=True)
        return
    allowed_geos = None
    if role == "handler":
        allowed_geos = await db.get_geo_access(cb.from_user.id)
        if not allowed_geos:
            await cb.message.edit_text(
                "🚫 У вас нет доступа ни к одному ГЕО.",
                reply_markup=back_kb(),
            )
            await cb.answer()
            return
    await state.set_state(QuickPage.geo)
    await cb.message.edit_text(
        "⚡ <b>Быстрое создание</b>\n\n"
        "🌍 Выберите ГЕО:",
        parse_mode="HTML",
        reply_markup=geo_kb("qgeo", allowed_geos),
    )
    await cb.answer()


@router.callback_query(F.data.startswith("qgeo:"))
async def cb_quick_geo(cb: CallbackQuery, state: FSMContext):
    geo = cb.data.split(":")[1]
    await state.update_data(geo=geo)
    presets = await db.list_presets_by_geo(geo)
    if not presets:
        all_presets = await db.list_presets()
        presets = [p for p in all_presets if not p.get("geo")]
    if not presets:
        await cb.message.edit_text(
            f"📂 Нет шаблонов для {db.geo_display(geo)}.\n"
            "Создайте через админку или используйте обычное создание.",
            reply_markup=back_kb(),
        )
        await cb.answer()
        return
    rows = []
    for t in presets:
        label = f"📋 {t['name']}"
        if t.get("bank"):
            label += f" ({t['bank']})"
        rows.append([InlineKeyboardButton(text=label, callback_data=f"qpreset:{t['id']}")])
    rows.append([InlineKeyboardButton(text="🔙 Назад", callback_data="menu")])
    await state.set_state(QuickPage.preset)
    await cb.message.edit_text(
        f"⚡ <b>Быстрое создание</b> ({db.geo_display(geo)})\n\n"
        "Выберите шаблон:",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )
    await cb.answer()


@router.callback_query(F.data.startswith("qpreset:"))
async def cb_quick_preset(cb: CallbackQuery, state: FSMContext):
    preset_id = int(cb.data.split(":")[1])
    preset = await db.get_preset(preset_id)
    if not preset:
        await cb.answer("Шаблон не найден", show_alert=True)
        return
    await state.update_data(preset_id=preset_id)
    await state.set_state(QuickPage.amount)
    await cb.message.edit_text(
        f"⚡ Шаблон: <b>{preset['name']}</b> ({preset['bank']})\n\n"
        "💰 Введите <b>сумму</b>:",
        parse_mode="HTML",
        reply_markup=cancel_kb(),
    )
    await cb.answer()


@router.message(QuickPage.amount)
async def q_amount(msg: Message, state: FSMContext):
    try:
        amount = float(msg.text.strip().replace(",", "."))
    except ValueError:
        await msg.answer("❌ Введите число:", reply_markup=cancel_kb())
        return
    await state.update_data(amount=amount)
    data = await state.get_data()
    preset = await db.get_preset(data["preset_id"])
    default_desc = preset.get("description", "Pago") if preset else "Pago"
    await state.set_state(QuickPage.description)
    await msg.answer(
        f"📝 Описание (отправьте «.» для «{default_desc}»):",
        reply_markup=cancel_kb(),
    )


@router.message(QuickPage.description)
async def q_desc(msg: Message, state: FSMContext):
    data = await state.get_data()
    preset = await db.get_preset(data["preset_id"])
    if not preset:
        await msg.answer("❌ Шаблон не найден.", reply_markup=back_kb())
        await state.clear()
        return
    desc = msg.text.strip()
    if not desc or desc == ".":
        desc = preset.get("description", "Pago")
    page_data = {k: v for k, v in preset.items() if k not in ("id", "name")}
    page_data["amount"] = data["amount"]
    page_data["description"] = desc
    page_data["geo"] = data.get("geo", preset.get("geo", ""))
    page_data["slug"] = _slug()
    page_data["created_by"] = msg.from_user.id
    page = await db.create_page(page_data)
    await state.clear()

    await db.log_requisite_change(
        page["id"], msg.from_user.id, msg.from_user.username or "",
        msg.from_user.full_name, "create", "", _page_summary(page_data),
    )

    geo = page_data.get("geo", "")
    link = f"{BASE_URL}/p/{page_data['slug']}"
    await msg.answer(
        f"✅ <b>Страница создана!</b>\n\n"
        f"🌍 ГЕО: {db.geo_display(geo)}\n"
        f"🔗 Ссылка: {link}\n"
        f"👤 {_user_info(msg.from_user)}\n"
        f"📅 {_now()}",
        parse_mode="HTML",
        reply_markup=back_kb(),
    )
    await _notify_creation(msg.from_user, page, link, geo)


# ── List pages ──

@router.callback_query(F.data == "list")
async def cb_list(cb: CallbackQuery):
    role = await get_effective_role(cb.from_user.id)
    if not role:
        await cb.answer("Нет доступа", show_alert=True)
        return
    pages = await db.list_pages()
    if not pages:
        await cb.message.edit_text("📋 Нет страниц.", reply_markup=back_kb())
        await cb.answer()
        return
    lines = ["📋 <b>Страницы</b>\n"]
    for p in pages[:20]:
        status = "🟢" if p["is_active"] else "🔴"
        geo = db.geo_display(p.get("geo", ""))
        geo_part = f" {geo}" if geo else ""
        lines.append(
            f"{status}{geo_part} <b>{p['holder_name']}</b> — {p['amount']:.2f} {p['currency']}\n"
            f"   🔗 {BASE_URL}/p/{p['slug']}"
        )
    rows = []
    for p in pages[:10]:
        status = "🟢" if p["is_active"] else "🔴"
        rows.append([
            InlineKeyboardButton(text=f"{status} {p['holder_name'][:20]} — {p['amount']:.2f}", callback_data=f"pgact:{p['id']}"),
        ])
    rows.append([InlineKeyboardButton(text="🔙 Назад", callback_data="menu")])
    await cb.message.edit_text(
        "\n".join(lines),
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )
    await cb.answer()


@router.callback_query(F.data.startswith("pgact:"))
async def cb_page_actions(cb: CallbackQuery):
    page_id = int(cb.data.split(":")[1])
    page = await db.get_page_by_id(page_id)
    if not page:
        await cb.answer("Страница не найдена", show_alert=True)
        return
    status = "🟢 Активна" if page["is_active"] else "🔴 Выключена"
    geo = db.geo_display(page.get("geo", ""))
    toggle_text = "🔴 Выключить" if page["is_active"] else "🟢 Включить"
    rows = [
        [InlineKeyboardButton(text=f"📋 Копировать ссылку", callback_data=f"pgcopy:{page_id}")],
        [InlineKeyboardButton(text=toggle_text, callback_data=f"pgtgl:{page_id}")],
        [InlineKeyboardButton(text="🗑 Удалить", callback_data=f"pgdel:{page_id}")],
        [InlineKeyboardButton(text="🔙 К списку", callback_data="list")],
    ]
    await cb.message.edit_text(
        f"📄 <b>Страница #{page_id}</b>\n\n"
        f"🌍 ГЕО: {geo}\n"
        f"🏦 Банк: {page['bank']}\n"
        f"👤 Получатель: {page['holder_name']}\n"
        f"💰 Сумма: {page['amount']:.2f} {page['currency']}\n"
        f"📌 Статус: {status}\n"
        f"🔗 {BASE_URL}/p/{page['slug']}",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )
    await cb.answer()


@router.callback_query(F.data.startswith("pgcopy:"))
async def cb_page_copy(cb: CallbackQuery):
    page_id = int(cb.data.split(":")[1])
    page = await db.get_page_by_id(page_id)
    if page:
        await cb.answer(f"{BASE_URL}/p/{page['slug']}", show_alert=True)
    else:
        await cb.answer("Не найдено", show_alert=True)


@router.callback_query(F.data.startswith("pgtgl:"))
async def cb_page_toggle(cb: CallbackQuery):
    page_id = int(cb.data.split(":")[1])
    page = await db.get_page_by_id(page_id)
    if not page:
        await cb.answer("Не найдено", show_alert=True)
        return

    old_status = "активна" if page["is_active"] else "выключена"
    new_active = 0 if page["is_active"] else 1
    new_status = "активна" if new_active else "выключена"
    await db.update_page(page_id, {"is_active": new_active})

    await db.log_requisite_change(
        page_id, cb.from_user.id, cb.from_user.username or "",
        cb.from_user.full_name, "toggle",
        f"Статус: {old_status}", f"Статус: {new_status}",
    )
    await _notify_change(
        cb.from_user, page,
        f"Статус: {old_status}", f"Статус: {new_status}",
    )

    await cb.answer(f"{'🟢 Включена' if new_active else '🔴 Выключена'}")
    # refresh
    page = await db.get_page_by_id(page_id)
    status = "🟢 Активна" if page["is_active"] else "🔴 Выключена"
    geo = db.geo_display(page.get("geo", ""))
    toggle_text = "🔴 Выключить" if page["is_active"] else "🟢 Включить"
    rows = [
        [InlineKeyboardButton(text="📋 Копировать ссылку", callback_data=f"pgcopy:{page_id}")],
        [InlineKeyboardButton(text=toggle_text, callback_data=f"pgtgl:{page_id}")],
        [InlineKeyboardButton(text="🗑 Удалить", callback_data=f"pgdel:{page_id}")],
        [InlineKeyboardButton(text="🔙 К списку", callback_data="list")],
    ]
    await cb.message.edit_text(
        f"📄 <b>Страница #{page_id}</b>\n\n"
        f"🌍 ГЕО: {geo}\n"
        f"🏦 Банк: {page['bank']}\n"
        f"👤 Получатель: {page['holder_name']}\n"
        f"💰 Сумма: {page['amount']:.2f} {page['currency']}\n"
        f"📌 Статус: {status}\n"
        f"🔗 {BASE_URL}/p/{page['slug']}",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )


@router.callback_query(F.data.startswith("pgdel:"))
async def cb_page_del(cb: CallbackQuery):
    page_id = int(cb.data.split(":")[1])
    page = await db.get_page_by_id(page_id)
    if not page:
        await cb.answer("Не найдено", show_alert=True)
        return
    rows = [
        [InlineKeyboardButton(text="✅ Да, удалить", callback_data=f"pgdelok:{page_id}"),
         InlineKeyboardButton(text="❌ Нет", callback_data=f"pgact:{page_id}")],
    ]
    await cb.message.edit_text(
        f"🗑 Удалить страницу <b>{page['holder_name']}</b> ({page['amount']:.2f} {page['currency']})?",
        parse_mode="HTML",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=rows),
    )
    await cb.answer()


@router.callback_query(F.data.startswith("pgdelok:"))
async def cb_page_del_ok(cb: CallbackQuery):
    page_id = int(cb.data.split(":")[1])
    page = await db.get_page_by_id(page_id)
    if page:
        await db.delete_page(page_id)
        await db.log_requisite_change(
            page_id, cb.from_user.id, cb.from_user.username or "",
            cb.from_user.full_name, "delete", _page_summary(page), "",
        )
    await cb.message.edit_text("✅ Страница удалена.", reply_markup=back_kb("list"))
    await cb.answer()


# ── Presets ──

@router.callback_query(F.data == "presets")
async def cb_presets(cb: CallbackQuery):
    if not await is_allowed(cb.from_user.id):
        await cb.answer("Нет доступа", show_alert=True)
        return
    presets = await db.list_presets()
    if not presets:
        await cb.message.edit_text("📂 Нет шаблонов. Создайте через админку.", reply_markup=back_kb())
        await cb.answer()
        return
    lines = ["📂 <b>Шаблоны</b>\n"]
    for t in presets:
        geo = db.geo_display(t.get("geo", ""))
        geo_part = f" {geo}" if geo else ""
        lines.append(f"📋 <b>{t['name']}</b>{geo_part} — {t['bank']} / {t['holder_name']}")
    await cb.message.edit_text(
        "\n".join(lines),
        parse_mode="HTML",
        reply_markup=back_kb(),
    )
    await cb.answer()


# ── Text commands (kept for backwards compat) ──

@router.message(Command("new"))
async def cmd_new(msg: Message, state: FSMContext):
    role = await get_effective_role(msg.from_user.id)
    if not role:
        return
    allowed_geos = None
    if role == "handler":
        allowed_geos = await db.get_geo_access(msg.from_user.id)
        if not allowed_geos:
            await msg.answer("🚫 У вас нет доступа ни к одному ГЕО.")
            return
    await state.set_state(NewPage.geo)
    await msg.answer(
        "📝 <b>Создание страницы</b>\n\n🌍 Выберите ГЕО:",
        parse_mode="HTML",
        reply_markup=geo_kb("ngeo", allowed_geos),
    )


@router.message(Command("list"))
async def cmd_list(msg: Message):
    if not await is_allowed(msg.from_user.id):
        return
    pages = await db.list_pages()
    if not pages:
        await msg.answer("📋 Нет страниц.")
        return
    lines = ["📋 <b>Страницы</b>\n"]
    for p in pages:
        status = "🟢" if p["is_active"] else "🔴"
        geo = db.geo_display(p.get("geo", ""))
        geo_part = f" {geo}" if geo else ""
        lines.append(
            f"{status}{geo_part} <b>{p['holder_name']}</b> — {p['amount']:.2f} {p['currency']}\n"
            f"   🔗 {BASE_URL}/p/{p['slug']}"
        )
    await msg.answer("\n".join(lines), parse_mode="HTML")


@router.message(Command("delete"))
async def cmd_delete(msg: Message):
    if not await is_allowed(msg.from_user.id):
        return
    parts = msg.text.strip().split()
    if len(parts) < 2:
        await msg.answer("Использование: /delete <id>")
        return
    try:
        page_id = int(parts[1])
    except ValueError:
        await msg.answer("❌ ID — число.")
        return
    page = await db.get_page_by_id(page_id)
    if not page:
        await msg.answer("❌ Не найдено.")
        return
    await db.delete_page(page_id)
    await db.log_requisite_change(
        page_id, msg.from_user.id, msg.from_user.username or "",
        msg.from_user.full_name, "delete", _page_summary(page), "",
    )
    await msg.answer(f"✅ Удалено: {page['holder_name']}")


# ── Notifications ──

def _page_summary(data: dict) -> str:
    parts = []
    for key, label in [
        ("bank", "Банк"), ("holder_name", "Получатель"),
        ("account_type", "Тип"), ("account_number", "Счёт"),
        ("id_number", "Cédula"), ("alias", "Alias"), ("cvu", "CVU"),
        ("amount", "Сумма"), ("currency", "Валюта"), ("description", "Описание"),
    ]:
        if data.get(key):
            parts.append(f"{label}: {data[key]}")
    return "\n".join(parts)


async def _notify_creation(user, page: dict, link: str, geo: str):
    if not _get_bot():
        return
    geo_flag = db.geo_display(geo)
    text = (
        f"📢 <b>НОВАЯ ССЫЛКА СОЗДАНА</b>\n\n"
        f"🌍 ГЕО: {geo_flag}\n"
        f"🔗 Ссылка: {link}\n"
        f"👤 {_user_info(user)}\n"
        f"📅 {_now()}"
    )
    await _send_to_admins(text, exclude_id=user.id)


async def _notify_change(user, page: dict, old_data: str, new_data: str):
    if not _get_bot():
        return
    geo = db.geo_display(page.get("geo", ""))
    text = (
        f"🔄 <b>СМЕНА РЕКВИЗИТОВ ОБРАБОТЧИКОМ</b>\n\n"
        f"📄 Страница: #{page['id']} — {page['holder_name']}\n"
        f"🌍 ГЕО: {geo}\n\n"
        f"📌 <b>Прошлые реквизиты:</b>\n{old_data}\n\n"
        f"📌 <b>Новые реквизиты:</b>\n{new_data}\n\n"
        f"📅 {_now()}\n"
        f"👤 {_user_info(user)}"
    )
    await _send_to_admins(text)


async def _send_to_admins(text: str, exclude_id: int = 0):
    bot = _get_bot()
    if not bot:
        return
    targets = set(SUPERADMIN_IDS)
    admins = await db.list_admins_by_role("admin")
    for a in admins:
        targets.add(a["user_id"])
    for tid in targets:
        if tid == exclude_id:
            continue
        try:
            await bot.send_message(tid, text, parse_mode="HTML")
        except Exception:
            pass


async def notify_web_creation(page: dict, link: str, geo: str):
    if not _get_bot():
        return
    geo_flag = db.geo_display(geo)
    text = (
        f"📢 <b>НОВАЯ ССЫЛКА СОЗДАНА (веб-админка)</b>\n\n"
        f"🌍 ГЕО: {geo_flag}\n"
        f"🔗 Ссылка: {link}\n"
        f"👤 Веб-админка\n"
        f"📅 {_now()}"
    )
    await _send_to_admins(text)


async def notify_web_change(page: dict, old_data: str, new_data: str):
    if not _get_bot():
        return
    geo = db.geo_display(page.get("geo", ""))
    text = (
        f"🔄 <b>СМЕНА РЕКВИЗИТОВ (веб-админка)</b>\n\n"
        f"📄 Страница: #{page['id']} — {page.get('holder_name', '—')}\n"
        f"🌍 ГЕО: {geo}\n\n"
        f"📌 <b>Прошлые реквизиты:</b>\n{old_data}\n\n"
        f"📌 <b>Новые реквизиты:</b>\n{new_data}\n\n"
        f"📅 {_now()}\n"
        f"👤 Веб-админка"
    )
    await _send_to_admins(text)


# ── Fallback: code redemption ──

@router.message()
async def fallback(msg: Message):
    uid = msg.from_user.id if msg.from_user else 0
    if await is_allowed(uid):
        return
    code = (msg.text or "").strip()
    if not code:
        return
    await _try_code(msg, code)


# ── Main ──

async def main():
    global _bot_ref
    if not BOT_TOKEN:
        logging.error("BOT_TOKEN не задан")
        return
    await db.init_db()
    bot = Bot(token=BOT_TOKEN)
    _bot_ref = bot
    dp = Dispatcher()
    dp.include_router(router)
    logging.info("Бот запущен")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
