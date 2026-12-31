"""Dot-commands for Business Mode, including synchronized New Year countdowns."""
import ast
import asyncio
import html
import logging
import random
import re
import unicodedata
from datetime import datetime, timedelta, timezone
from math import ceil
from zoneinfo import ZoneInfo
from urllib.parse import quote_plus

import aiohttp
from aiogram import Bot
from aiogram.exceptions import TelegramRetryAfter
from aiogram.types import BufferedInputFile, InlineKeyboardButton, InlineKeyboardMarkup, Message

import config as cfg
from config import em

from handlers import media_convert
from handlers import player as player_h


ZALGO_UP = [
    "\u0300", "\u0301", "\u0302", "\u0308", "\u0303", "\u0304", "\u0305", "\u0306",
    "\u0307", "\u0309", "\u030a", "\u030b", "\u030c", "\u030d", "\u030e", "\u030f",
    "\u0310", "\u0311", "\u0312", "\u0313", "\u0314", "\u0315", "\u0316", "\u0317",
    "\u0318", "\u0319", "\u031a", "\u031b", "\u031c", "\u031d", "\u031e", "\u031f",
    "\u0320", "\u0321", "\u0322", "\u0323", "\u0324", "\u0325", "\u0326", "\u0327",
    "\u0328", "\u0329", "\u032a", "\u032b", "\u032c", "\u032d", "\u032e", "\u032f",
]

_COUNTDOWN_TASKS: set[asyncio.Task] = set()
_log = logging.getLogger(__name__)
ZALGO_DOWN = [
    "\u0330", "\u0331", "\u0332", "\u0333", "\u0334", "\u0335", "\u0336", "\u0337",
    "\u0338", "\u0339", "\u033a", "\u033b", "\u033c", "\u033d", "\u033e", "\u033f",
    "\u0340", "\u0341", "\u0342", "\u0343", "\u0344", "\u0345", "\u0346", "\u0347",
    "\u0348", "\u0349", "\u034a", "\u034b", "\u034c", "\u034d", "\u034e", "\u034f",
    "\u0350", "\u0351", "\u0352", "\u0353", "\u0354", "\u0355", "\u0356", "\u0356",
    "\u0357", "\u0358", "\u0359", "\u035a", "\u035b", "\u035c", "\u035d", "\u035e",
    "\u035f", "\u0360", "\u0361", "\u0362",
]
ZALGO_MID = [
    "\u0483", "\u0484", "\u0485", "\u0486", "\u0487",
]

VAPOR_MAP = {c: chr(ord(c) + 0xFEE0) for c in "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~ "}
VAPOR_MAP[" "] = "\u3000"


def _em(name: str) -> str:
    return em(name)


def _strip_prefix(text: str) -> tuple[str, str]:
    cmd, _, args = text[len(cfg.DOT_PREFIX):].partition(" ")
    return cmd.lower(), args.strip()


async def _delete_business(bot: Bot, conn_id: str | None, chat_id: int, message_id: int) -> bool:
    try:
        if conn_id:
            await bot.delete_business_messages(business_connection_id=conn_id, message_ids=[message_id])
        else:
            await bot.delete_message(chat_id, message_id)
        return True
    except Exception:
        return False


async def _try_delete(bot: Bot, chat_id: int, message_id: int, conn_id: str | None) -> None:
    await _delete_business(bot, conn_id, chat_id, message_id)


async def _send(bot: Bot, chat_id: int, text: str, conn_id: str | None, **kw) -> Message:
    return await bot.send_message(chat_id, text, business_connection_id=conn_id, **kw)


async def _edit(bot: Bot, chat_id: int, message_id: int, text: str, conn_id: str | None) -> bool:
    try:
        await bot.edit_message_text(
            text=text,
            chat_id=chat_id,
            message_id=message_id,
            business_connection_id=conn_id,
        )
        return True
    except Exception:
        return False


async def _delete_trigger(bot: Bot, msg: Message, conn_id: str | None) -> None:
    await _try_delete(bot, msg.chat.id, msg.message_id, conn_id)


async def cmd_id(bot: Bot, msg: Message, conn_id: str | None, args: str, db, owner_id: int) -> bool:
    await _delete_trigger(bot, msg, conn_id)
    chat_id = msg.chat.id
    if msg.reply_to_message:
        u = msg.reply_to_message.from_user
        if u:
            txt = (
                f"{_em('id')} <b>Chat ID:</b> <code>{chat_id}</code>\n"
                f"{_em('user')} <b>User ID:</b> <code>{u.id}</code>\n"
                f"{_em('chat')} <b>Username:</b> @{u.username or '—'}\n"
                f"{_em('user')} <b>Name:</b> {html.escape(u.full_name)}"
            )
            await _send(bot, chat_id, txt, conn_id)
            return True
    txt = f"{_em('id')} <b>Chat ID:</b> <code>{chat_id}</code>"
    await _send(bot, chat_id, txt, conn_id)
    return True


_SAFE_NAMES = {"abs", "round", "min", "max", "pow", "sum"}


def _safe_eval(node: ast.AST) -> float:
    if isinstance(node, ast.Expression):
        return _safe_eval(node.body)
    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float)):
            return node.value
        raise ValueError("Only numbers allowed")
    if isinstance(node, ast.BinOp):
        left = _safe_eval(node.left)
        right = _safe_eval(node.right)
        if isinstance(node.op, ast.Add):
            return left + right
        if isinstance(node.op, ast.Sub):
            return left - right
        if isinstance(node.op, ast.Mult):
            return left * right
        if isinstance(node.op, ast.Div):
            return left / right
        if isinstance(node.op, ast.FloorDiv):
            return left // right
        if isinstance(node.op, ast.Mod):
            return left % right
        if isinstance(node.op, ast.Pow):
            return left ** right
        raise ValueError("Unsupported operator")
    if isinstance(node, ast.UnaryOp):
        val = _safe_eval(node.operand)
        if isinstance(node.op, ast.UAdd):
            return +val
        if isinstance(node.op, ast.USub):
            return -val
        raise ValueError("Unsupported unary operator")
    if isinstance(node, ast.Call):
        if isinstance(node.func, ast.Name) and node.func.id in _SAFE_NAMES:
            args = [_safe_eval(a) for a in node.args]
            if node.func.id == "abs":
                return abs(args[0])
            if node.func.id == "round":
                return round(args[0], args[1] if len(args) > 1 else 0)
            if node.func.id == "min":
                return min(args)
            if node.func.id == "max":
                return max(args)
            if node.func.id == "pow":
                return pow(args[0], args[1])
            if node.func.id == "sum":
                return sum(args[0])
        raise ValueError("Unsupported function")
    raise ValueError("Unsupported expression")


async def cmd_calc(bot: Bot, msg: Message, conn_id: str | None, args: str, db, owner_id: int) -> bool:
    await _delete_trigger(bot, msg, conn_id)
    if not args:
        await _send(bot, msg.chat.id, f"{_em('warn')} Usage: <code>.calc 2+2*2</code>", conn_id)
        return True
    try:
        expr = args.strip()
        node = ast.parse(expr, mode="eval")
        result = _safe_eval(node)
        if isinstance(result, float) and result.is_integer():
            result = int(result)
        await _send(bot, msg.chat.id, f"{_em('pencil')} <code>{html.escape(expr)}</code> = <b>{result}</b>", conn_id)
    except Exception:
        await _send(bot, msg.chat.id, f"{_em('warn')} Bad expression", conn_id)
    return True


async def cmd_echo(bot: Bot, msg: Message, conn_id: str | None, args: str, db, owner_id: int) -> bool:
    await _delete_trigger(bot, msg, conn_id)
    if not args:
        await _send(bot, msg.chat.id, f"{_em('warn')} Usage: <code>.echo текст</code>", conn_id)
        return True
    await _send(bot, msg.chat.id, html.escape(args), conn_id)
    return True


async def cmd_type(bot: Bot, msg: Message, conn_id: str | None, args: str, db, owner_id: int) -> bool:
    await _delete_trigger(bot, msg, conn_id)
    if not args:
        await _send(bot, msg.chat.id, f"{_em('warn')} Usage: <code>.type текст</code>", conn_id)
        return True
    raw = args[:500]
    try:
        sent = await _send(bot, msg.chat.id, "▌", conn_id)
    except Exception:
        return True
    if not sent:
        return True
    step = max(1, len(raw) // 40)
    for i in range(step, len(raw) + 1, step):
        await asyncio.sleep(cfg.TYPE_DELAY)
        ok = await _edit(bot, msg.chat.id, sent.message_id, html.escape(raw[:i]) + "▌", conn_id)
        if not ok:
            return True
    await asyncio.sleep(cfg.TYPE_DELAY)
    await _edit(bot, msg.chat.id, sent.message_id, html.escape(raw), conn_id)
    return True


async def _translate(text: str, lang: str) -> str | None:
    try:
        async with aiohttp.ClientSession() as session:
            url = "https://translate.googleapis.com/translate_a/single"
            params = {"client": "gtx", "sl": "auto", "tl": lang, "dt": "t", "q": text}
            async with session.get(url, params=params, timeout=10) as resp:
                if resp.status == 200:
                    data = await resp.json()
                    if data and isinstance(data, list) and data[0]:
                        return "".join(seg[0] for seg in data[0] if seg and seg[0])
    except Exception:
        pass
    return None


async def cmd_tr(bot: Bot, msg: Message, conn_id: str | None, args: str, db, owner_id: int) -> bool:
    await _delete_trigger(bot, msg, conn_id)
    args = (args or "").strip()
    rtm_text = (msg.reply_to_message.text
                if msg.reply_to_message and msg.reply_to_message.text else "")
    # Mode 1: reply + lang -> translate replied message
    if rtm_text:
        lang = args.lower() or "en"
        src = rtm_text
    else:
        # Mode 2: `.tr <text> <lang>` — lang is last token if it looks like a code
        parts = args.rsplit(maxsplit=1)
        if len(parts) == 2 and re.fullmatch(r"[a-zA-Z]{2}(-[a-zA-Z]{2,4})?", parts[1]):
            src, lang = parts[0], parts[1].lower()
        elif not args:
            await _send(bot, msg.chat.id, f"{_em('warn')} Usage: <code>.tr текст ru</code> или реплай + <code>.tr en</code>", conn_id)
            return True
        else:
            src, lang = args, "en"
    if not src:
        await _send(bot, msg.chat.id, f"{_em('warn')} Нет текста для перевода", conn_id)
        return True
    translated = await _translate(src, lang)
    if translated:
        await _send(bot, msg.chat.id, f"{_em('pencil')} <b>→ {html.escape(lang)}:</b>\n<code>{html.escape(translated)}</code>", conn_id)
    else:
        await _send(bot, msg.chat.id, f"{_em('warn')} Translation failed (try: ru, en, de, fr, es)", conn_id)
    return True


def _mock(text: str) -> str:
    res = []
    upper = True
    for ch in text:
        if ch.isalpha():
            res.append(ch.upper() if upper else ch.lower())
            upper = not upper
        else:
            res.append(ch)
    return "".join(res)


def _clap(text: str) -> str:
    return " 👏 ".join(text.split()) + " 👏"


def _vapor(text: str) -> str:
    return "".join(VAPOR_MAP.get(c, c) for c in text)


def _str(text: str) -> str:
    vowels = "aeiouAEIOUаеёиоуыэюяАЕЁИОУЫЭЮЯ"
    res = []
    for ch in text:
        res.append(ch)
        if ch in vowels:
            res.append(ch * random.randint(1, 3))
    return "".join(res)


def _zalgo(text: str) -> str:
    res = []
    for ch in text:
        res.append(ch)
        if ch != " " and random.random() < 0.35:
            for _ in range(random.randint(1, 4)):
                res.append(random.choice(ZALGO_UP + ZALGO_DOWN + ZALGO_MID))
    return "".join(res)


def _owo(text: str) -> str:
    text = text.replace("r", "w").replace("R", "W").replace("l", "w").replace("L", "W")
    text = re.sub(r"n([aeiouAEIOUаеёиоуыэюяАЕЁИОУЫЭЮЯ])", r"ny\1", text)
    return text + " uwu"


def _shg(text: str) -> str:
    return text + " ¯\\_(ツ)_/¯"


def _cp(text: str) -> str:
    return f"📋 {text}"


FUN_CMDS = {
    "mock": _mock,
    "clap": _clap,
    "vapor": _vapor,
    "str": _str,
    "zal": _zalgo,
    "owo": _owo,
    "shg": _shg,
    "cp": _cp,
}


async def cmd_fun(bot: Bot, msg: Message, conn_id: str | None, cmd: str, args: str) -> bool:
    await _delete_trigger(bot, msg, conn_id)
    fn = FUN_CMDS.get(cmd)
    if not fn:
        return False
    text = args or (msg.reply_to_message.text if msg.reply_to_message and msg.reply_to_message.text else "")
    if not text:
        await _send(bot, msg.chat.id, f"{_em('warn')} Usage: <code>.{cmd} текст</code> или реплай", conn_id)
        return True
    out = fn(text)
    await _send(bot, msg.chat.id, html.escape(out[:4000]), conn_id)
    return True


DICE_EMOJIS = {"dice": "🎲", "dart": "🎯", "basket": "🏀", "bowl": "🎳", "slot": "🎰"}


async def cmd_dice(bot: Bot, msg: Message, conn_id: str | None, args: str, db, owner_id: int) -> bool:
    await _delete_trigger(bot, msg, conn_id)
    key = args.strip().lower()
    emoji = DICE_EMOJIS.get(key, "🎲")
    await bot.send_dice(msg.chat.id, emoji=emoji, business_connection_id=conn_id)
    return True


async def cmd_spam(bot: Bot, msg: Message, conn_id: str | None, args: str, db, owner_id: int) -> bool:
    await _delete_trigger(bot, msg, conn_id)
    parts = args.split(maxsplit=1)
    if len(parts) < 2 or not parts[0].isdigit():
        await _send(bot, msg.chat.id, f"{_em('warn')} Usage: <code>.spam 5 текст</code> (max {cfg.SPAM_MAX_N})", conn_id)
        return True
    n = min(int(parts[0]), cfg.SPAM_MAX_N)
    text = html.escape(parts[1])
    for i in range(n):
        try:
            await _send(bot, msg.chat.id, text, conn_id)
        except Exception as e:
            if "Flood" in str(e) or "flood" in str(e).lower():
                await _send(bot, msg.chat.id, f"{_em('warn')} FloodWait — остановлено на {i+1}/{n}", conn_id)
                break
            raise
        if i + 1 < n:
            await asyncio.sleep(cfg.SPAM_DELAY)
    return True


async def cmd_help(bot: Bot, msg: Message, conn_id: str | None, args: str, db, owner_id: int) -> bool:
    await _delete_trigger(bot, msg, conn_id)
    help_text = (
        f"{_em('panel')} <b>Команды (префикс <code>{cfg.DOT_PREFIX}</code>):</b>\n\n"
        f"<b>База:</b>\n"
        f"  <code>.id</code> — ID чата/юзера (по реплаю)\n"
        f"  <code>.calc expr</code> — калькулятор\n"
        f"  <code>.echo text</code> — повторить текст\n"
        f"  <code>.type text</code> — анимация печатания\n"
        f"  <code>.tr lang</code> (реплай) — перевод (en, ru, de, fr, es...)\n"
        f"  <code>.dice [dice|dart|basket|bowl|slot]</code> — бросить кубик\n\n"
        f"<b>Фан:</b>\n"
        f"  <code>.mock/.clap/.vapor/.str/.zal/.owo/.shg/.cp</code> — искажение текста\n"
        f"  <code>.alt</code> — альтушка\n\n"
        f"<b>Спам:</b>\n"
        f"  <code>.spam n text</code> — N сообщений (max {cfg.SPAM_MAX_N})\n"
        f"  <code>.lspam text</code> — по одному слову на сообщение\n\n"
        f"<b>Модерация:</b>\n"
        f"  <code>.mute</code> (реплай) — удалять все сообщения юзера\n"
        f"  <code>.unmute</code> (реплай) — снять мут\n"
        f"  <code>.clone [on/off]</code> — зеркалить сообщения собеседника\n\n"
        f"<b>Троллинг:</b>\n"
        f"  <code>.troll N</code> — подколы каждые 0.3 сек (max {TROLL_MAX})\n"
        f"  <code>.trolldel N</code> — удалить свою фразу\n"
        f"  <code>.haha</code> — смех-спам ({HAHA_COUNT} сообщений)\n"
        f"  <code>.dumb text</code> — коверканная речь\n\n"
        f"<b>Медиа:</b>\n"
        f"  <code>.stic</code> (реплай на фото/видео) — стикер из медиа\n"
        f"  <code>.gif</code> (реплай на фото/видео) — гифку из медиа\n\n"
        f"  <code>.help</code> — это сообщение"
    )
    await _send(bot, msg.chat.id, help_text, conn_id)
    return True


async def cmd_mute(bot: Bot, msg: Message, conn_id: str | None, args: str, db, owner_id: int) -> bool:
    await _delete_trigger(bot, msg, conn_id)
    if not msg.reply_to_message or not msg.reply_to_message.from_user:
        await _send(bot, msg.chat.id, f"{_em('warn')} Реплай на сообщение юзера", conn_id)
        return True
    target = msg.reply_to_message.from_user
    if target.id == owner_id:
        await _send(bot, msg.chat.id, f"{_em('warn')} Нельзя замутить себя", conn_id)
        return True
    await db.mute_user(owner_id, msg.chat.id, target.id)
    await _send(bot, msg.chat.id, f"{_em('lock')} <b>Мут включен</b> для @{target.username or target.id}", conn_id)
    return True


async def cmd_unmute(bot: Bot, msg: Message, conn_id: str | None, args: str, db, owner_id: int) -> bool:
    await _delete_trigger(bot, msg, conn_id)
    if not msg.reply_to_message or not msg.reply_to_message.from_user:
        await _send(bot, msg.chat.id, f"{_em('warn')} Реплай на сообщение юзера", conn_id)
        return True
    target = msg.reply_to_message.from_user
    await db.unmute_user(owner_id, msg.chat.id, target.id)
    await _send(bot, msg.chat.id, f"{_em('lock')} <b>Мут снят</b> для @{target.username or target.id}", conn_id)
    return True


async def cmd_rights(bot: Bot, msg: Message, conn_id: str | None, args: str, db, owner_id: int) -> bool:
    await _delete_trigger(bot, msg, conn_id)
    try:
        chat = await bot.get_chat(msg.chat.id)
        member = await bot.get_chat_member(msg.chat.id, bot.id)
        rights = []
        for attr in dir(member):
            if attr.startswith('can_') and getattr(member, attr, False):
                rights.append(attr)
        txt = (
            f"{_em('lock')} <b>Права бота в чате {msg.chat.id}:</b>\n"
            f"Тип: {chat.type}\n"
            f"Права: {', '.join(rights) if rights else 'нет'}\n"
            f"can_delete_messages: {getattr(member, 'can_delete_messages', 'N/A')}"
        )
        await _send(bot, msg.chat.id, txt, conn_id)
    except Exception as e:
        await _send(bot, msg.chat.id, f"{_em('warn')} Ошибка: {e}", conn_id)
    return True


async def cmd_lspam(bot: Bot, msg: Message, conn_id: str | None, args: str, db, owner_id: int) -> bool:
    await _delete_trigger(bot, msg, conn_id)
    words = (args or "").split()
    if not words:
        await _send(bot, msg.chat.id, f"{_em('warn')} Usage: <code>.lspam ты плохой человек</code>", conn_id)
        return True
    words = words[:cfg.SPAM_MAX_N]
    for i, w in enumerate(words):
        try:
            await _send(bot, msg.chat.id, html.escape(w), conn_id)
        except Exception as e:
            if "flood" in str(e).lower():
                await _send(bot, msg.chat.id, f"{_em('warn')} FloodWait — остановлено на {i + 1}/{len(words)}", conn_id)
                break
            raise
        if i + 1 < len(words):
            await asyncio.sleep(cfg.SPAM_DELAY)
    return True


async def cmd_alt(bot: Bot, msg: Message, conn_id: str | None, args: str, db, owner_id: int) -> bool:
    await _delete_trigger(bot, msg, conn_id)
    st = await db.random_alt_sticker()
    if not st or not st.get("file_id"):
        hint = " Кидай стикеры в чат — я их запомню." if owner_id in cfg.ADMIN_IDS else ""
        await _send(bot, msg.chat.id,
                    f"{_em('warn')} Пак пуст.{hint}",
                    conn_id)
        return True
    try:
        await bot.send_sticker(msg.chat.id, st["file_id"], business_connection_id=conn_id)
    except Exception:
        await _send(bot, msg.chat.id, f"{_em('warn')} Не удалось отправить стикер", conn_id)
    return True


async def cmd_altsave(bot: Bot, msg: Message, conn_id: str | None, args: str, db, owner_id: int) -> bool:
    await _delete_trigger(bot, msg, conn_id)
    if owner_id not in cfg.ADMIN_IDS:
        return True
    rtm = msg.reply_to_message
    if not rtm or not getattr(rtm, "sticker", None):
        await _send(bot, msg.chat.id, f"{_em('warn')} Реплай на стикер: <code>.altsave</code>", conn_id)
        return True
    emoji = getattr(rtm.sticker, "emoji", "") or ""
    added = await db.add_alt_sticker(rtm.sticker.file_id, emoji)
    total = await db.count_alt_stickers()
    await _send(bot, msg.chat.id,
                f"{_em('ok')} {'Стикер сохранён' if added else 'Такой стикер уже есть'} (в паке: {total})",
                conn_id)
    return True


async def cmd_trolldel(bot: Bot, msg: Message, conn_id: str | None, args: str, db, owner_id: int) -> bool:
    await _delete_trigger(bot, msg, conn_id)
    try:
        pid = int((args or "").strip().split()[0])
    except (ValueError, IndexError):
        await _send(bot, msg.chat.id, f"{_em('warn')} Usage: <code>.trolldel N</code> (номер из панели тролл-фраз)", conn_id)
        return True
    ok = await db.delete_troll_phrase(pid)
    await _send(bot, msg.chat.id,
                f"{_em('ok')} Фраза <b>#{pid}</b> удалена" if ok else f"{_em('warn')} Нет фразы <b>#{pid}</b>",
                conn_id)
    return True


async def cmd_testdel(bot: Bot, msg: Message, conn_id: str | None, args: str, db, owner_id: int) -> bool:
    await _delete_trigger(bot, msg, conn_id)
    if not msg.reply_to_message:
        await _send(bot, msg.chat.id, f"{_em('warn')} Реплай на сообщение для теста удаления", conn_id)
        return True
    try:
        ok = await _delete_business(bot, conn_id, msg.chat.id, msg.reply_to_message.message_id)
        if ok:
            await _send(bot, msg.chat.id, f"{_em('ok')} Удаление работает", conn_id)
        else:
            await _send(bot, msg.chat.id, f"{_em('warn')} Не удалось удалить (нет прав или сообщение уже удалено)", conn_id)
    except Exception as e:
        await _send(bot, msg.chat.id, f"{_em('warn')} Ошибка удаления: {e}", conn_id)
    return True


async def cmd_clone(bot: Bot, msg: Message, conn_id: str | None, args: str, db, owner_id: int) -> bool:
    await _delete_trigger(bot, msg, conn_id)
    arg = (args or "").strip().lower()
    if arg in {"on", "вкл", "1"}:
        enabled: bool | None = True
    elif arg in {"off", "выкл", "0"}:
        enabled = False
    else:
        enabled = not await db.is_clone(msg.chat.id)
    await db.set_clone(msg.chat.id, enabled)
    state = "включено" if enabled else "выключено"
    await _send(bot, msg.chat.id, f"{_em('ghost')} Зеркало собеседника: <b>{state}</b>", conn_id)
    return True


TROLL_MAX = 20
TROLL_DELAY = 0.3


async def cmd_troll(bot: Bot, msg: Message, conn_id: str | None, args: str, db, owner_id: int) -> bool:
    await _delete_trigger(bot, msg, conn_id)
    try:
        pool = [p["text"] for p in await db.list_troll_phrases() if p.get("text")]
    except Exception:
        pool = []
    if not pool:
        await _send(bot, msg.chat.id,
                    f"{_em('warn')} Тролллист пуст. Добавь фразы: /start → Тролл-фразы → Добавить фразу",
                    conn_id)
        return True
    try:
        n = int((args or "").strip().split()[0])
    except (ValueError, IndexError):
        n = 5
    n = max(1, min(n, TROLL_MAX))
    phrases = random.sample(pool, k=min(n, len(pool)))
    while len(phrases) < n:
        phrases.append(random.choice(pool))
    for i, p in enumerate(phrases):
        try:
            await _send(bot, msg.chat.id, html.escape(p), conn_id)
        except Exception as e:
            if "flood" in str(e).lower():
                break
            raise
        if i + 1 < n:
            await asyncio.sleep(TROLL_DELAY)
    return True


HAHA_VARIANTS = [
    "ЫХВЗАХЫЗАХЫЗВАХЫХАЗХЫАЗХЫВАЗХЫХЗАХЗЫАЗХЫВ", "ФЫЗВЗФЫВЗФЗВХЗФВЗХФЗХЫВХЗФВЗХФЫ", "ФЫВХФХЫВЛФЫВФЗВХФЫВХФХВФВ", "аФХЫВХФХЫВХФЫВХФХВФХВХФВЫХФХВЫФХЫВХФ", "АХАХАХАХАХАХХАХАХАХАХАХАХАХА", "ЗФЫВХФЗВЗХФХЗВХЗФВХЗФВЗХФЗХВзхфЫв",
    "АХАХАФХЫВФХВХФЫВхФХЫВХАХА", "ШФЫШЩУВОФШВЫШФВЩШЫФШВоФВФЫВ", "ФЛЫВФЫВЗФВФВХФХЫВХФВХФЫХВфЫХВ", "ФХЫВХФХВЫХФВЫХФЫХВхфыв", "ХАХАХАХАХХАХАХАХ", "ФЫВХФХВХФЫВХФВЫХФЫХВХФВЫХФЫВХФХЫВ",
    "ИХХЫВАХХЫВАХЫХВАХЫВАХЫВХАХЫВАХЫВА", "ФЗЫВХЗФЫХВЗФЗВХФХВХФЫВЗФЫХВХФЫВ", "ЫХЫХХФХФХХЫХФХФХХВХВХ", "ХАХХФЫВХЫВХХВЫХВЫХВЫХА", "ФЫВФЫВЗХДФЗВЫДФЗВЫЗХФХЗДВЫФЫВ",
    "ХЫВАХЫХВАХЫВАХЫВХАХЫАХЫВА", "АВЫХПХВАПХАВХПХАВП", "АХАХАХАХАХАХХАХАХ",
]
HAHA_COUNT = 20
HAHA_DELAY = 0.3


async def cmd_haha(bot: Bot, msg: Message, conn_id: str | None, args: str, db, owner_id: int) -> bool:
    await _delete_trigger(bot, msg, conn_id)
    for i in range(HAHA_COUNT):
        try:
            await _send(bot, msg.chat.id, html.escape(random.choice(HAHA_VARIANTS)), conn_id)
        except Exception as e:
            if "flood" in str(e).lower():
                break
            raise
        if i + 1 < HAHA_COUNT:
            await asyncio.sleep(HAHA_DELAY)
    return True


def _dumb(text: str) -> str:
    out: list[str] = []
    for ch in text.lower():
        r = random.random()
        if ch == "о":
            out.append(random.choice(["а", "о", "оо"]))
        elif ch == "е":
            out.append(random.choice(["и", "е", "ее"]))
        elif ch.isalpha() and r < 0.15:
            out.append(ch * 2)
        else:
            out.append(ch)
        if random.random() < 0.06:
            out.append(random.choice([" ээ", " хы", " ...", "!!"]))
    res = "".join(out)
    return res[:4000] or text


async def cmd_dumb(bot: Bot, msg: Message, conn_id: str | None, args: str, db, owner_id: int) -> bool:
    await _delete_trigger(bot, msg, conn_id)
    text = args or (msg.reply_to_message.text if msg.reply_to_message and msg.reply_to_message.text else "")
    if not text:
        await _send(bot, msg.chat.id, f"{_em('warn')} Usage: <code>.dumb текст</code> или реплай", conn_id)
        return True
    await _send(bot, msg.chat.id, html.escape(_dumb(text)), conn_id)
    return True


async def _send_sticker_from_media(bot: Bot, msg: Message, conn_id: str | None, data: bytes, media_type: str) -> bool:
    if media_type == "photo":
        result = media_convert.photo_to_sticker(data)
    else:
        result = media_convert.video_to_sticker(data)
        if result is None:
            await _send(bot, msg.chat.id, f"{_em('warn')} Не удалось сделать стикер из видео (нет ffmpeg/источника кадров).", conn_id)
            return True
    sticker_bytes, filename = result
    try:
        await bot.send_sticker(msg.chat.id, BufferedInputFile(sticker_bytes, filename=filename), business_connection_id=conn_id)
    except Exception:
        await _send(bot, msg.chat.id, f"{_em('warn')} Не удалось отправить стикер", conn_id)
    return True


async def _send_gif_from_media(bot: Bot, msg: Message, conn_id: str | None, data: bytes, media_type: str) -> bool:
    if media_type == "photo":
        result = media_convert.photo_to_gif(data)
    else:
        result = media_convert.video_to_gif(data)
        if result is None:
            await _send(bot, msg.chat.id, f"{_em('warn')} Не удалось сделать гиф из видео (нет ffmpeg/источника кадров).", conn_id)
            return True
    gif_bytes, filename = result
    try:
        await bot.send_animation(msg.chat.id, BufferedInputFile(gif_bytes, filename=filename), business_connection_id=conn_id)
    except Exception:
        try:
            await bot.send_document(msg.chat.id, BufferedInputFile(gif_bytes, filename=filename), business_connection_id=conn_id)
        except Exception:
            await _send(bot, msg.chat.id, f"{_em('warn')} Не удалось отправить гиф", conn_id)
    return True


async def cmd_stic(bot: Bot, msg: Message, conn_id: str | None, args: str, db, owner_id: int) -> bool:
    await _delete_trigger(bot, msg, conn_id)
    rtm = msg.reply_to_message
    ref = media_convert._media_file_id(rtm) if rtm else None
    if not ref:
        await _send(bot, msg.chat.id, f"{_em('warn')} Реплай на фото или видео: <code>.stic</code>", conn_id)
        return True
    file_id, media_type = ref
    try:
        file_info = await bot.get_file(file_id)
        data = await bot.download_file(file_info.file_path)
        data = data.read()
    except Exception:
        await _send(bot, msg.chat.id, f"{_em('warn')} Не удалось скачать медиа", conn_id)
        return True
    return await _send_sticker_from_media(bot, msg, conn_id, data, media_type)


async def cmd_gif(bot: Bot, msg: Message, conn_id: str | None, args: str, db, owner_id: int) -> bool:
    await _delete_trigger(bot, msg, conn_id)
    rtm = msg.reply_to_message
    ref = media_convert._media_file_id(rtm) if rtm else None
    if not ref:
        await _send(bot, msg.chat.id, f"{_em('warn')} Реплай на фото или видео: <code>.gif</code>", conn_id)
        return True
    file_id, media_type = ref
    try:
        file_info = await bot.get_file(file_id)
        data = await bot.download_file(file_info.file_path)
        data = data.read()
    except Exception:
        await _send(bot, msg.chat.id, f"{_em('warn')} Не удалось скачать медиа", conn_id)
        return True
    return await _send_gif_from_media(bot, msg, conn_id, data, media_type)


def _countdown_text(seconds: int, *, test: bool = False) -> str:
    seconds = max(0, seconds)
    days = 0
    if seconds < 3600:
        minutes, seconds = divmod(seconds, 60)
        clock = f"{minutes:02}:{seconds:02}"
    else:
        days, seconds = divmod(seconds, 86400)
        hours, seconds = divmod(seconds, 3600)
        minutes, _ = divmod(seconds, 60)
        clock = f"{hours:02}:{minutes:02}"
    if days:
        clock = f"{days} дн. {clock}"
    title = "Тестовый отсчёт" if test else "До Нового года"
    return f"<b>{title}:</b> <code>{clock}</code>"


def _newyear_url(target: datetime) -> str:
    bot_username = cfg.BOT_USERNAME.lstrip("@")
    if not bot_username:
        raise RuntimeError("BOT_USERNAME не задан в config.py")
    target_ms = int(target.timestamp() * 1000)
    return f"https://t.me/{bot_username}?startapp={target_ms}"


async def _start_newyear_countdown(
    bot: Bot, msg: Message, conn_id: str | None, target: datetime, *, test: bool = False
) -> bool:
    try:
        url = _newyear_url(target)
    except RuntimeError as exc:
        await _send(bot, msg.chat.id, f"⚠️ {html.escape(str(exc))}", conn_id)
        return True

    keyboard = InlineKeyboardMarkup(inline_keyboard=[[
        InlineKeyboardButton(text="Открой", url=url)
    ]])
    remaining = max(0, ceil((target - datetime.now(timezone.utc)).total_seconds()))
    sent = await _send(
        bot, msg.chat.id, _countdown_text(remaining, test=test), conn_id,
        reply_markup=keyboard,
    )

    async def update_countdown() -> None:
        last_text = _countdown_text(remaining, test=test)
        current_remaining = remaining
        delay = 1 if current_remaining < 3600 else 60
        while True:
            await asyncio.sleep(delay)
            remaining_now = max(0, ceil((target - datetime.now(timezone.utc)).total_seconds()))
            if remaining_now <= 0:
                final_text = "🎉 <b>С Новым годом!</b>" if not test else "✅ <b>Тестовый отсчёт завершён!</b>"
                while True:
                    try:
                        await bot.edit_message_text(
                            text=final_text, chat_id=sent.chat.id, message_id=sent.message_id,
                            business_connection_id=conn_id, reply_markup=keyboard,
                        )
                        return
                    except TelegramRetryAfter as exc:
                        _log.warning("FloodWait while finishing countdown; retrying in %s seconds", exc.retry_after)
                        await asyncio.sleep(exc.retry_after)
                    except Exception:
                        _log.exception("Failed to finish countdown message")
                        return
            current_text = _countdown_text(remaining_now, test=test)
            if current_text != last_text:
                try:
                    await bot.edit_message_text(
                        text=current_text,
                        chat_id=sent.chat.id,
                        message_id=sent.message_id,
                        business_connection_id=conn_id,
                        reply_markup=keyboard,
                    )
                    last_text = current_text
                except TelegramRetryAfter as exc:
                    _log.warning("FloodWait while updating countdown; retrying in %s seconds", exc.retry_after)
                    current_remaining = remaining_now
                    delay = exc.retry_after
                    continue
                except Exception:
                    _log.exception("Failed to update countdown message")
                    return
            current_remaining = remaining_now
            delay = 1 if current_remaining < 3600 else 60

    task = asyncio.create_task(update_countdown())
    _COUNTDOWN_TASKS.add(task)
    task.add_done_callback(_COUNTDOWN_TASKS.discard)
    return True


async def cmd_test(bot: Bot, msg: Message, conn_id: str | None, args: str, db, owner_id: int) -> bool:
    target = datetime.now(timezone.utc) + timedelta(seconds=30)
    return await _start_newyear_countdown(bot, msg, conn_id, target, test=True)


async def cmd_newyear(bot: Bot, msg: Message, conn_id: str | None, args: str, db, owner_id: int) -> bool:
    now = datetime.now(ZoneInfo("Asia/Tashkent"))
    target_local = now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
    return await _start_newyear_countdown(bot, msg, conn_id, target_local.astimezone(timezone.utc))


CMD_MAP = {
    "test": cmd_test,
    "newyear": cmd_newyear,
    "id": cmd_id,
    "calc": cmd_calc,
    "echo": cmd_echo,
    "type": cmd_type,
    "tr": cmd_tr,
    "dice": cmd_dice,
    "spam": cmd_spam,
    "help": cmd_help,
    "mute": cmd_mute,
    "unmute": cmd_unmute,
    "rights": cmd_rights,
    "testdel": cmd_testdel,
    "clone": cmd_clone,
    "troll": cmd_troll,
    "trolldel": cmd_trolldel,
    "lspam": cmd_lspam,
    "alt": cmd_alt,
    "altsave": cmd_altsave,
    "haha": cmd_haha,
    "dumb": cmd_dumb,
    "stic": cmd_stic,
    "gif": cmd_gif,
    "pl": player_h.cmd_pl,
}


async def handle_dot_command(bot: Bot, msg: Message, conn_id: str | None, owner_id: int, db) -> bool:
    text = msg.text or msg.caption or ""
    if not text.startswith(cfg.DOT_PREFIX):
        return False
    cmd, args = _strip_prefix(text)
    if cmd in {"mock", "clap", "vapor", "str", "zal", "owo", "shg", "cp"}:
        return await cmd_fun(bot, msg, conn_id, cmd, args)
    if cmd in CMD_MAP:
        return await CMD_MAP[cmd](bot, msg, conn_id, args, db, owner_id)
    return False
