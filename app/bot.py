import asyncio
import logging
import os
import secrets
import string

from aiogram import Bot, Dispatcher, Router
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import Message

from . import database as db

BOT_TOKEN = os.getenv("BOT_TOKEN", "")
SUPERADMIN_IDS = {int(x) for x in os.getenv("ADMIN_CHAT_ID", "").split(",") if x.strip()}
BASE_URL = os.getenv("BASE_URL", "http://localhost:8000")

logging.basicConfig(level=logging.INFO)
router = Router()


def _slug(n=6):
    return "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(n))


def is_superadmin(user_id: int) -> bool:
    return user_id in SUPERADMIN_IDS


async def is_allowed(user_id: int) -> bool:
    return user_id in SUPERADMIN_IDS or await db.is_admin(user_id)


SUPERADMIN_HELP = (
    "Команды:\n"
    "/new — создать страницу оплаты\n"
    "/quick <шаблон> — создать из шаблона (только сумма)\n"
    "/presets — список шаблонов\n"
    "/list — список страниц\n"
    "/delete <id> — удалить страницу\n"
    "/cancel — отменить\n"
    "\nУправление доступом (супер-админ):\n"
    "/gencode — создать код доступа\n"
    "/admins — список админов\n"
    "/addadmin <id> — добавить админа\n"
    "/deladmin <id> — удалить админа"
)

ADMIN_HELP = (
    "Команды:\n"
    "/new — создать страницу оплаты\n"
    "/quick <шаблон> — создать из шаблона (только сумма)\n"
    "/presets — список шаблонов\n"
    "/list — список страниц\n"
    "/delete <id> — удалить страницу\n"
    "/cancel — отменить"
)


class NewPage(StatesGroup):
    bank = State()
    holder_name = State()
    account_type = State()
    account_number = State()
    id_number = State()
    amount = State()
    description = State()


class QuickPage(StatesGroup):
    amount = State()
    description = State()


@router.message(CommandStart())
async def cmd_start(msg: Message):
    uid = msg.from_user.id if msg.from_user else 0
    if is_superadmin(uid):
        await msg.answer(SUPERADMIN_HELP)
    elif await db.is_admin(uid):
        await msg.answer(ADMIN_HELP)
    else:
        await msg.answer(
            "У вас нет доступа к боту.\n\n"
            "Введите код доступа командой:\n"
            "/code ВАШ_КОД\n\n"
            "или просто отправьте код сообщением."
        )


# --- Управление доступом (только супер-админ) ---

@router.message(Command("gencode"))
async def cmd_gencode(msg: Message):
    if not is_superadmin(msg.from_user.id):
        return
    code = _slug(8)
    await db.create_code(code)
    await msg.answer(
        f"Код доступа создан (одноразовый):\n<code>{code}</code>\n\n"
        f"Передайте его пользователю. Он вводит:\n/code {code}",
        parse_mode="HTML",
    )


@router.message(Command("admins"))
async def cmd_admins(msg: Message):
    if not is_superadmin(msg.from_user.id):
        return
    admins = await db.list_admins()
    lines = ["<b>Супер-админы</b> (из .env):"]
    for sid in sorted(SUPERADMIN_IDS):
        lines.append(f"  {sid}")
    lines.append("\n<b>Админы</b> (код / вручную):")
    if admins:
        for a in admins:
            uname = f" @{a['username']}" if a["username"] else ""
            lines.append(f"  {a['user_id']}{uname}")
    else:
        lines.append("  нет")
    await msg.answer("\n".join(lines), parse_mode="HTML")


@router.message(Command("addadmin"))
async def cmd_addadmin(msg: Message):
    if not is_superadmin(msg.from_user.id):
        return
    parts = msg.text.strip().split()
    if len(parts) < 2:
        await msg.answer("/addadmin <id>")
        return
    try:
        uid = int(parts[1])
    except ValueError:
        await msg.answer("ID — число.")
        return
    await db.add_admin(uid)
    await msg.answer(f"Админ {uid} добавлен.")


@router.message(Command("deladmin"))
async def cmd_deladmin(msg: Message):
    if not is_superadmin(msg.from_user.id):
        return
    parts = msg.text.strip().split()
    if len(parts) < 2:
        await msg.answer("/deladmin <id>")
        return
    try:
        uid = int(parts[1])
    except ValueError:
        await msg.answer("ID — число.")
        return
    if uid in SUPERADMIN_IDS:
        await msg.answer("Нельзя удалить супер-админа (он задан в .env).")
        return
    await db.remove_admin(uid)
    await msg.answer(f"Админ {uid} удалён.")


@router.message(Command("code"))
async def cmd_code(msg: Message):
    uid = msg.from_user.id
    if await is_allowed(uid):
        await msg.answer("У вас уже есть доступ. Напишите /start.")
        return
    parts = (msg.text or "").strip().split(maxsplit=1)
    if len(parts) < 2:
        await msg.answer("Использование: /code ВАШ_КОД")
        return
    await _try_code(msg, parts[1].strip())


async def _try_code(msg: Message, code: str):
    uid = msg.from_user.id
    if await db.redeem_code(code, uid):
        await db.add_admin(uid, msg.from_user.username or "")
        await msg.answer("Доступ выдан! Напишите /start.")
    else:
        await msg.answer("Неверный или уже использованный код.")


# --- Создание страниц ---

@router.message(Command("cancel"))
async def cmd_cancel(msg: Message, state: FSMContext):
    await state.clear()
    await msg.answer("Отменено.")


@router.message(Command("new"))
async def cmd_new(msg: Message, state: FSMContext):
    if not await is_allowed(msg.from_user.id):
        return
    await state.set_state(NewPage.bank)
    await msg.answer("Банк:")


@router.message(NewPage.bank)
async def s_bank(msg: Message, state: FSMContext):
    await state.update_data(bank=msg.text.strip())
    await state.set_state(NewPage.holder_name)
    await msg.answer("Имя получателя:")


@router.message(NewPage.holder_name)
async def s_holder(msg: Message, state: FSMContext):
    await state.update_data(holder_name=msg.text.strip())
    await state.set_state(NewPage.account_type)
    await msg.answer("Тип счёта (ahorros / corriente):")


@router.message(NewPage.account_type)
async def s_type(msg: Message, state: FSMContext):
    await state.update_data(account_type=msg.text.strip())
    await state.set_state(NewPage.account_number)
    await msg.answer("Номер счёта:")


@router.message(NewPage.account_number)
async def s_number(msg: Message, state: FSMContext):
    await state.update_data(account_number=msg.text.strip())
    await state.set_state(NewPage.id_number)
    await msg.answer("Cédula / номер документа:")


@router.message(NewPage.id_number)
async def s_id(msg: Message, state: FSMContext):
    await state.update_data(id_number=msg.text.strip())
    await state.set_state(NewPage.amount)
    await msg.answer("Сумма:")


@router.message(NewPage.amount)
async def s_amount(msg: Message, state: FSMContext):
    try:
        amount = float(msg.text.strip().replace(",", "."))
    except ValueError:
        await msg.answer("Введите число:")
        return
    await state.update_data(amount=amount)
    await state.set_state(NewPage.description)
    await msg.answer("Описание платежа:")


@router.message(NewPage.description)
async def s_desc(msg: Message, state: FSMContext):
    data = await state.get_data()
    data["description"] = msg.text.strip()
    data["slug"] = _slug()
    data.setdefault("currency", "USD")
    await db.create_page(data)
    await state.clear()
    await msg.answer(f"Страница создана:\n{BASE_URL}/p/{data['slug']}")


@router.message(Command("presets"))
async def cmd_presets(msg: Message):
    if not await is_allowed(msg.from_user.id):
        return
    presets = await db.list_presets()
    if not presets:
        await msg.answer("Нет шаблонов. Создайте через админку.")
        return
    lines = []
    for t in presets:
        lines.append(f"<b>{t['name']}</b> — {t['bank']} / {t['holder_name']}")
    await msg.answer("\n".join(lines), parse_mode="HTML")


@router.message(Command("quick"))
async def cmd_quick(msg: Message, state: FSMContext):
    if not await is_allowed(msg.from_user.id):
        return
    parts = msg.text.strip().split(maxsplit=1)
    if len(parts) < 2:
        presets = await db.list_presets()
        if not presets:
            await msg.answer("Нет шаблонов. Создайте через админку.")
            return
        lines = ["Укажите имя шаблона: /quick <имя>\n\nДоступные:"]
        for t in presets:
            lines.append(f"  <b>{t['name']}</b> — {t['bank']}")
        await msg.answer("\n".join(lines), parse_mode="HTML")
        return
    name = parts[1].strip()
    presets = await db.list_presets()
    preset = next((t for t in presets if t["name"].lower() == name.lower()), None)
    if not preset:
        await msg.answer(f"Шаблон «{name}» не найден.")
        return
    await state.update_data(preset_id=preset["id"])
    await state.set_state(QuickPage.amount)
    await msg.answer(f"Шаблон: {preset['name']} ({preset['bank']})\nСумма:")


@router.message(QuickPage.amount)
async def q_amount(msg: Message, state: FSMContext):
    try:
        amount = float(msg.text.strip().replace(",", "."))
    except ValueError:
        await msg.answer("Введите число:")
        return
    await state.update_data(amount=amount)
    await state.set_state(QuickPage.description)
    data = await state.get_data()
    preset = await db.get_preset(data["preset_id"])
    default_desc = preset.get("description", "Pago") if preset else "Pago"
    await msg.answer(f"Описание (Enter = «{default_desc}»):")


@router.message(QuickPage.description)
async def q_desc(msg: Message, state: FSMContext):
    data = await state.get_data()
    preset = await db.get_preset(data["preset_id"])
    if not preset:
        await msg.answer("Шаблон не найден.")
        await state.clear()
        return
    desc = msg.text.strip()
    if not desc or desc == ".":
        desc = preset.get("description", "Pago")
    page_data = {k: v for k, v in preset.items() if k not in ("id", "name")}
    page_data["amount"] = data["amount"]
    page_data["description"] = desc
    page_data["slug"] = _slug()
    await db.create_page(page_data)
    await state.clear()
    await msg.answer(f"Страница создана:\n{BASE_URL}/p/{page_data['slug']}")


@router.message(Command("list"))
async def cmd_list(msg: Message):
    if not await is_allowed(msg.from_user.id):
        return
    pages = await db.list_pages()
    if not pages:
        await msg.answer("Нет страниц.")
        return
    lines = []
    for p in pages:
        status = "ON" if p["is_active"] else "OFF"
        lines.append(
            f"[{p['id']}] {status} | {p['holder_name']} — {p['amount']:.2f} {p['currency']}\n"
            f"{BASE_URL}/p/{p['slug']}"
        )
    await msg.answer("\n\n".join(lines))


@router.message(Command("delete"))
async def cmd_delete(msg: Message):
    if not await is_allowed(msg.from_user.id):
        return
    parts = msg.text.strip().split()
    if len(parts) < 2:
        await msg.answer("/delete <id>")
        return
    try:
        page_id = int(parts[1])
    except ValueError:
        await msg.answer("ID — число.")
        return
    page = await db.get_page_by_id(page_id)
    if not page:
        await msg.answer("Не найдено.")
        return
    await db.delete_page(page_id)
    await msg.answer(f"Удалено: {page['holder_name']}")


# --- Fallback: не-админ присылает код текстом ---

@router.message()
async def fallback(msg: Message):
    uid = msg.from_user.id if msg.from_user else 0
    if await is_allowed(uid):
        return
    code = (msg.text or "").strip()
    if not code:
        return
    await _try_code(msg, code)


async def main():
    if not BOT_TOKEN:
        logging.error("BOT_TOKEN не задан")
        return
    await db.init_db()
    bot = Bot(token=BOT_TOKEN)
    dp = Dispatcher()
    dp.include_router(router)
    logging.info("Бот запущен")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
