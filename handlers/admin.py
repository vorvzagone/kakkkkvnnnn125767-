"""Admin: /admin (кнопка Mini App), /stats."""
from aiogram import Router
from aiogram.filters import Command
from aiogram.types import Message, InlineKeyboardMarkup, InlineKeyboardButton

import config as cfg
from config import em

router = Router()

_db_instance = None

def get_db():
    global _db_instance
    if _db_instance is None:
        from db.db import DB as _DB
        _db_instance = _DB(cfg.DB_PATH)
    return _db_instance

def _is_admin(user_id: int) -> bool:
    return user_id in cfg.ADMIN_IDS

@router.message(Command("admin"))
async def cmd_admin(msg: Message) -> None:
    if not _is_admin(msg.from_user.id):
        await msg.answer(f"{em('lock')} Нет доступа.")
        return
    kb = None
    if cfg.WEBAPP_URL:
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text=f"{em('search')} Открыть панель", web_app={"url": cfg.WEBAPP_URL})],
        ])
    await msg.answer(
        f"{em('panel')} <b>Админ-панель unhappy spy</b>\n"
        f"Выбери пользователя с поиском → чаты → переписка как в Telegram Web {em('eye')}\n"
        f"Бот: {cfg.BOT_USERNAME}",
        reply_markup=kb,
    )

@router.message(Command("stats"))
async def cmd_stats(msg: Message) -> None:
    if not _is_admin(msg.from_user.id):
        await msg.answer(f"{em('lock')} Нет доступа.")
        return
    db = get_db()
    s = await db.stats()
    await msg.answer(
        f"{em('fire')} <b>unhappy spy — статистика</b>\n\n"
        f"{em('user')} Владельцев: <b>{s['owners']}</b>\n"
        f"{em('chat')} Чатов: <b>{s['chats']}</b>\n"
        f"✉️ Сообщений: <b>{s['messages']}</b>\n"
        f"{em('trash')} Удалённых: <b>{s['deleted']}</b>\n"
        f"За 24ч: <b>{s['day']}</b>"
    )