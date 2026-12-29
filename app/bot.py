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
ADMIN_CHAT_ID = int(os.getenv("ADMIN_CHAT_ID", "0"))
BASE_URL = os.getenv("BASE_URL", "http://localhost:8000")

logging.basicConfig(level=logging.INFO)
router = Router()


def _slug(n=6):
    return "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(n))


def _admin(msg: Message) -> bool:
    return msg.from_user is not None and msg.from_user.id == ADMIN_CHAT_ID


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
    if not _admin(msg):
        await msg.answer("Нет доступа.")
        return
    await msg.answer(
        "Команды:\n"
        "/new — создать страницу оплаты\n"
        "/quick <шаблон> — создать из шаблона (только сумма)\n"
        "/presets — список шаблонов\n"
        "/list — список страниц\n"
        "/delete <id> — удалить страницу\n"
        "/cancel — отменить"
    )


@router.message(Command("cancel"))
async def cmd_cancel(msg: Message, state: FSMContext):
    await state.clear()
    await msg.answer("Отменено.")


@router.message(Command("new"))
async def cmd_new(msg: Message, state: FSMContext):
    if not _admin(msg):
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
    if not _admin(msg):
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
    if not _admin(msg):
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
    if not _admin(msg):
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
    if not _admin(msg):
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
