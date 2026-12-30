""" /start — онбординг unhappy spy project. """
import html

from aiogram import Router, F
from aiogram.filters import CommandStart
from aiogram.types import (
    Message, CallbackQuery,
    InlineKeyboardMarkup, InlineKeyboardButton,
    BufferedInputFile,
)

import config as cfg
from config import em, em_id
from db.db import DB

from handlers import media_convert

router = Router()

_pending_troll_add: set[int] = set()


def _btn(text: str, icon_key: str, **kwargs) -> InlineKeyboardButton:
    """Button with premium icon (icon_custom_emoji_id) if configured in CUSTOM_IDS."""
    return InlineKeyboardButton(text=text, icon_custom_emoji_id=em_id(icon_key), **kwargs)


def _is_admin(user_id: int) -> bool:
    return user_id in cfg.ADMIN_IDS


def _main_kb(is_admin: bool) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = [
        [_btn("Команды", "btn_list", callback_data="m:cmds")],
        [_btn("Тролл-фразы", "btn_troll", callback_data="m:troll")],
    ]
    if is_admin and cfg.WEBAPP_URL:
        rows.append([_btn("Открыть панель", "panel", web_app={"url": cfg.WEBAPP_URL})])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _back_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [_btn("Назад", "btn_back", callback_data="m:home")],
    ])


def _troll_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [_btn("Добавить фразу", "btn_plus", callback_data="troll:add")],
        [_btn("Назад", "btn_back", callback_data="m:home")],
    ])


def _troll_cancel_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [_btn("Отмена", "btn_cross", callback_data="troll:cancel")],
    ])


START_TEXT_USER = (
    f"{em('eye')} <b>unhappy spy project</b>\n\n"
    f"Бот работает как бизнес-ассистент в Telegram.\n\n"
    f"{em('fire')} <b>Как подключить:</b>\n"
    f"1. Открой <b>Настройки → Telegram Business → Чат-боты</b>\n"
    f"2. Выбери бота {cfg.BOT_USERNAME} и разреши доступ к чатам\n"
    f"3. Напиши ему любое сообщение\n\n"
    f"{em('ok')} <b>Что бот делает:</b>\n"
    f"• Сохраняет текст <b>удаленных</b> сообщений\n"
    f"• Сохраняет содержимое <b>одноразовых</b> файлов после ответа на них\n"
    f"• Пометка, если сообщение <b>отредактировано</b>\n\n"
    f"{em('warn')} Бот сохраняет только новые сообщения после подключения."
)

START_TEXT_ADMIN = (
    f"{em('eye')} <b>unhappy spy project</b>\n\n"
    f"Бот работает как бизнес-ассистент в Telegram.\n\n"
    f"{em('fire')} <b>Как подключить:</b>\n"
    f"1. Открой <b>Настройки → Telegram Business → Чат-боты</b>\n"
    f"2. Выбери бота {cfg.BOT_USERNAME} и разреши доступ к чатам\n"
    f"3. Напиши ему любое сообщение\n\n"
    f"{em('ok')} <b>Что бот делает:</b>\n"
    f"• Сохраняет текст сообщений\n"
    f"• Пометка, если сообщение <b>отредактировано</b>\n"
    f"• Пометка, если сообщение <b>удалено</b>\n\n"
    f"{em('panel')} <b>Админ-панель:</b>\n"
    f"Ниже кнопка — веб-интерфейс для просмотра всех логов.\n\n"
    f"{em('warn')} Бот сохраняет только новые сообщения после подключения."
)

COMMANDS_TEXT = (
    f"{em('panel')} <b>Команды (префикс <code>{cfg.DOT_PREFIX}</code>):</b>\n\n"
    f"<b>База:</b>\n"
    f"  <code>.id</code> — ID чата/юзера (по реплаю)\n"
    f"  <code>.calc expr</code> — калькулятор\n"
    f"  <code>.echo text</code> — повторить текст\n"
    f"  <code>.type text</code> — анимация печатания\n"
    f"  <code>.tr lang</code> (реплай) — перевод; <code>.tr текст ru</code> — свой текст\n"
    f"  <code>.dice</code> — бросить кубик\n"
    f"  <code>.help</code> — эта справка\n\n"
    f"<b>Фан:</b>\n"
    f"  <code>.mock/.clap/.vapor/.str/.zal/.owo/.shg/.cp</code>\n"
    f"  <code>.dumb text</code> — коверканная речь\n"
    f"  <code>.alt</code> — альтушка\n\n"
    f"<b>Спам:</b>\n"
    f"  <code>.spam n text</code> — N сообщений\n"
    f"  <code>.lspam text</code> — по одному слову на сообщение\n"
    f"  <code>.troll N</code> — фразы из твоего тролллиста\n"
    f"  <code>.trolldel N</code> — удалить фразу\n"
    f"  <code>.haha</code> — смех-спам\n\n"
    f"<b>Медиа:</b>\n"
    f"  <code>.stic</code> (реплай на фото/видео) — стикер из медиа\n"
    f"  <code>.gif</code> (реплай на фото/видео) — гифку из медиа\n\n"
    f"<b>Модерация:</b>\n"
    f"  <code>.mute</code> / <code>.unmute</code> (реплай)\n"
    f"  <code>.clone on/off</code> — зеркало собеседника"
)


async def _troll_panel_text(db: DB) -> str:
    phrases = await db.list_troll_phrases()
    lines = [f"{em('ghost')} <b>Тролл-фразы ({len(phrases)} своих):</b>\n"]
    for p in phrases[:20]:
        t = (p["text"] or "")[:80]
        lines.append(f"<code>{p['id']}</code>. {html.escape(t)}")
    if len(phrases) > 20:
        lines.append(f"... и ещё {len(phrases) - 20}")
    lines.append(f"\nНажми «➕ Добавить фразу» и пришли текст следующим сообщением.")
    lines.append(f"Удалить: <code>.trolldel N</code> (N — номер из списка).")
    return "\n".join(lines)


@router.message(CommandStart())
async def cmd_start(msg: Message) -> None:
    is_admin = _is_admin(msg.from_user.id)
    text = START_TEXT_ADMIN if is_admin else START_TEXT_USER
    await msg.answer(text, reply_markup=_main_kb(is_admin))


@router.callback_query(F.data == "m:cmds")
async def cb_cmds(call: CallbackQuery) -> None:
    await call.message.edit_text(COMMANDS_TEXT, reply_markup=_back_kb())
    await call.answer()


@router.callback_query(F.data == "m:home")
async def cb_home(call: CallbackQuery) -> None:
    uid = call.from_user.id
    _pending_troll_add.discard(uid)
    is_admin = _is_admin(uid)
    text = START_TEXT_ADMIN if is_admin else START_TEXT_USER
    try:
        await call.message.edit_text(text, reply_markup=_main_kb(is_admin))
    except Exception:
        pass
    await call.answer()


@router.callback_query(F.data == "m:troll")
async def cb_troll(call: CallbackQuery, db: DB) -> None:
    uid = call.from_user.id
    _pending_troll_add.discard(uid)
    await call.message.edit_text(await _troll_panel_text(db), reply_markup=_troll_kb())
    await call.answer()


@router.callback_query(F.data == "troll:add")
async def cb_troll_add(call: CallbackQuery) -> None:
    _pending_troll_add.add(call.from_user.id)
    await call.message.edit_text(
        f"{em('pencil')} Пришли <b>следующим сообщением</b> текст фразы (до 300 символов).\n"
        f"Она добавится в список для <code>.troll</code>.",
        reply_markup=_troll_cancel_kb(),
    )
    await call.answer()


@router.callback_query(F.data == "troll:cancel")
async def cb_troll_cancel(call: CallbackQuery, db: DB) -> None:
    _pending_troll_add.discard(call.from_user.id)
    await call.message.edit_text(await _troll_panel_text(db), reply_markup=_troll_kb())
    await call.answer()


async def _pm_media(msg: Message, ref: tuple[str, str]) -> None:
    file_id, media_type = ref
    bot = msg.bot
    try:
        file_info = await bot.get_file(file_id)
        buf = await bot.download_file(file_info.file_path)
        data = buf.read()
    except Exception:
        await msg.answer(f"{em('warn')} Не удалось скачать медиа")
        return
    results = []
    if media_type == "photo":
        results.append(("sticker", media_convert.photo_to_sticker(data)))
        results.append(("gif", media_convert.photo_to_gif(data)))
    else:
        st = media_convert.video_to_sticker(data)
        gi = media_convert.video_to_gif(data)
        if st:
            results.append(("sticker", st))
        if gi:
            results.append(("gif", gi))
    if not results:
        await msg.answer(f"{em('warn')} Не удалось сделать медиа из присланного файла")
        return
    for kind, (payload, filename) in results:
        try:
            if kind == "sticker":
                await bot.send_sticker(msg.chat.id, BufferedInputFile(payload, filename=filename))
            else:
                await bot.send_animation(msg.chat.id, BufferedInputFile(payload, filename=filename))
        except Exception:
            pass


@router.message()
async def fallback(msg: Message, db: DB) -> None:
    if msg.business_connection_id:
        return
    uid = msg.from_user.id if msg.from_user else 0

    # Медиа в ЛС боту -> отдаём стикер и гифку, сделанные из присланного фото/видео
    ref = media_convert._media_file_id(msg)
    if ref:
        await _pm_media(msg, ref)
        return

    # Pending troll phrase input (private chat with bot)
    if uid in _pending_troll_add and (msg.text or "").strip() and not (msg.text or "").startswith("/"):
        _pending_troll_add.discard(uid)
        phrase = (msg.text or "").strip()[:300]
        pid = await db.add_troll_phrase(phrase)
        await msg.answer(
            f"{em('ok')} Фраза <b>#{pid}</b> добавлена:\n<i>{html.escape(phrase)}</i>",
            reply_markup=_troll_kb(),
        )
        return
    _pending_troll_add.discard(uid)
    is_admin = _is_admin(uid)
    text = START_TEXT_ADMIN if is_admin else START_TEXT_USER
    kb = _main_kb(is_admin)
    await msg.answer(
        f"{em('ghost')} Я работаю только как бизнес-бот.\n\n" + text,
        reply_markup=kb,
    )
