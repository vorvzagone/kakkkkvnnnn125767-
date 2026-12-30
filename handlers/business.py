"""Business Mode: connection + message/edited/deleted -> SQLite.
Уведомления собеседникам при edit/delete их сообщений."""
import json
from aiogram import Router, Bot
from aiogram.types import BusinessConnection, Message, BusinessMessagesDeleted

import config as cfg
from config import em

from handlers.dot_commands import handle_dot_command

router = Router()

_db_instance = None
_bot_instance: Bot | None = None

def set_bot(bot: Bot) -> None:
    global _bot_instance
    _bot_instance = bot

def _get_bot() -> Bot:
    if _bot_instance is not None:
        return _bot_instance
    raise RuntimeError("Bot not initialized")

def get_db() -> "DB":
    global _db_instance
    if _db_instance is None:
        from db.db import DB as _DB
        _db_instance = _DB(cfg.DB_PATH)
    return _db_instance

async def _notify(user_id: int, text: str) -> None:
    try:
        await _get_bot().send_message(user_id, text)
    except Exception:
        pass

async def _notify_media(user_id: int, text: str, media_type: str, file_id: str, caption: str,
                        is_hidden: bool = False, fallback_id: int | None = None,
                        log_owner_id: int | None = None) -> None:
    """Send media notification. Never raises; falls back to fallback_id, then gives up silently."""
    try:
        bot = _get_bot()
        hidden_text = "Скрытый медиа-контент получен.\n" if is_hidden else ""
        full_text = hidden_text + text
        targets = [user_id] + ([fallback_id] if fallback_id and fallback_id != user_id else [])
        last_err = ""
        for target in targets:
            try:
                if media_type == "photo" and file_id:
                    await bot.send_photo(target, file_id, caption=full_text + "\n" + (caption or ""))
                elif media_type == "video" and file_id:
                    await bot.send_video(target, file_id, caption=full_text + "\n" + (caption or ""))
                elif media_type == "sticker" and file_id:
                    await bot.send_sticker(target, file_id)
                    await bot.send_message(target, full_text)
                elif media_type == "document" and file_id:
                    await bot.send_document(target, file_id, caption=full_text + "\n" + (caption or ""))
                elif media_type == "gif" and file_id:
                    await bot.send_video(target, file_id, caption=full_text + "\n" + (caption or ""))
                elif media_type == "voice" and file_id:
                    await bot.send_voice(target, file_id, caption=full_text)
                elif media_type == "video_note" and file_id:
                    await bot.send_video_note(target, file_id)
                    await bot.send_message(target, full_text)
                else:
                    await bot.send_message(target, full_text)
                return
            except Exception as e:
                last_err = str(e)
                err = last_err.lower()
                # Self-destructing file_id can't be re-sent — download & re-upload once
                if "selfdestructing" in err or "can't use file of type" in err:
                    try:
                        file_info = await bot.get_file(file_id)
                        file_bytes = await bot.download_file(file_info.file_path)
                        from aiogram.types import BufferedInputFile
                        bio = BufferedInputFile(file_bytes.read(), filename="photo.jpg")
                        if media_type == "photo":
                            await bot.send_photo(target, bio, caption=full_text + "\n" + (caption or ""))
                        elif media_type == "video":
                            await bot.send_video(target, bio, caption=full_text + "\n" + (caption or ""))
                        elif media_type == "document":
                            await bot.send_document(target, bio, caption=full_text + "\n" + (caption or ""))
                        else:
                            await bot.send_message(target, full_text)
                        return
                    except Exception as e2:
                        last_err = str(e2)
                # Unreachable user (never started bot / blocked) — try next target
                if any(m in last_err for m in ("can't initiate conversation", "bot was blocked", "deactivated")):
                    continue
                # Other error (e.g. bad file_id) — warn the same target, then next target
                try:
                    await bot.send_message(target, full_text + "\n\n⚠️ <i>Не удалось сохранить одноразовое медиа.</i>")
                    return
                except Exception:
                    continue
        # All targets failed — record why, so it's visible in admin panel
        if log_owner_id:
            try:
                await get_db().log(
                    log_owner_id, "notify_failed",
                    f"to={user_id} media={media_type} err={last_err[:200]}",
                )
            except Exception:
                pass
        return
    except Exception:
        return

async def _mirror_message(bot: Bot, conn_id: str | None, chat_id: int,
                          text: str, caption: str, media_type: str, file_id: str) -> None:
    try:
        if media_type == "photo" and file_id:
            await bot.send_photo(chat_id, file_id, caption=text or caption or None,
                                 business_connection_id=conn_id)
        elif media_type == "video" and file_id:
            await bot.send_video(chat_id, file_id, caption=text or caption or None,
                                 business_connection_id=conn_id)
        elif media_type == "sticker" and file_id:
            await bot.send_sticker(chat_id, file_id, business_connection_id=conn_id)
        elif media_type == "document" and file_id:
            await bot.send_document(chat_id, file_id, caption=text or caption or None,
                                    business_connection_id=conn_id)
        elif media_type == "voice" and file_id:
            await bot.send_voice(chat_id, file_id, business_connection_id=conn_id)
        elif media_type == "video_note" and file_id:
            await bot.send_video_note(chat_id, file_id, business_connection_id=conn_id)
        elif text:
            await bot.send_message(chat_id, text, business_connection_id=conn_id)
        elif caption:
            await bot.send_message(chat_id, caption, business_connection_id=conn_id)
    except Exception:
        pass

def _rights_can_reply(conn: BusinessConnection) -> bool:
    rights = getattr(conn, "rights", None)
    if rights is not None:
        for attr in ("can_reply", "can_read_all_messages", "can_manage_chat"):
            v = getattr(rights, attr, None)
            if v is True:
                return True
        return bool(getattr(rights, "can_reply", False))
    return bool(getattr(conn, "can_reply", False))

async def _upsert_owner(owner_id: int, username: str, first_name: str,
                          connection_id: str, is_enabled: bool, can_reply: bool) -> None:
    db = get_db()
    await db.upsert_owner(owner_id, username, first_name, connection_id, is_enabled, can_reply)

async def _touch_owner(owner_id: int) -> None:
    db = get_db()
    await db.touch_owner(owner_id)

async def _save_message(owner_id: int, chat_id: int, message_id: int,
                           business_conn_id: str, date: int, from_id: int,
                           from_name: str, from_username: str, is_outgoing: bool,
                           is_hidden: bool = False,
                           text: str = "", caption: str = "", media_type: str = "", file_id: str = "",
                           reply_to: int = 0, raw_json: str = "") -> None:
    db = get_db()
    await db.save_message(owner_id, chat_id, message_id, business_conn_id, date,
                           from_id, from_name, from_username, is_outgoing, is_hidden,
                           text, caption, media_type, file_id, reply_to, raw_json)

async def _mark_edited(owner_id: int, chat_id: int, message_id: int, new_text: str, bot: Bot) -> None:
    db = get_db()
    original = await db.get_message(owner_id, chat_id, message_id)
    if not original:
        await db.mark_edited(owner_id, chat_id, message_id, new_text)
        return
    from_id = original["from_id"]
    from_username = original.get("from_username", "") or ""
    old_text = original.get("text", "") or ""
    if from_id and from_id != owner_id and not original.get("is_outgoing"):
        await db.mark_edited(owner_id, chat_id, message_id, new_text)
        media_type = original.get("media_type", "") or ""
        file_id = original.get("file_id", "") or ""
        caption = original.get("caption", "") or ""
        is_hidden = bool(original.get("is_hidden", 0))
        notification_text = (f"{em('warn')} Собеседник: @{from_username} ({from_id}) отредактировал сообщение.\n"
            f"— было: <i>{old_text[:400]}</i>\n"
            f"— стало: <i>{new_text[:400]}</i>")
        if media_type and file_id:
            await _notify_media(owner_id, notification_text, media_type, file_id, caption, is_hidden)
        else:
            await _notify(owner_id, notification_text)
        await _log(owner_id, "edited", f"chat={chat_id} msg={message_id} by=@{from_username} id={from_id}")
    else:
        await db.mark_edited(owner_id, chat_id, message_id, new_text)

async def _mark_deleted(owner_id: int, chat_ids: list[int], message_ids: list[int], bot: Bot) -> int:
    db = get_db()
    n = await db.mark_deleted(owner_id, chat_ids, message_ids)
    for cid in chat_ids or []:
        for mid in message_ids:
            original = await db.get_message(owner_id, cid, mid)
            if original and original["from_id"] and original["from_id"] != owner_id and not original.get("is_outgoing"):
                from_id = original["from_id"]
                from_username = original.get("from_username", "") or ""
                text = original.get("text", "") or ""
                media_type = original.get("media_type", "") or ""
                file_id = original.get("file_id", "") or ""
                caption = original.get("caption", "") or ""
                is_hidden = bool(original.get("is_hidden", 0))
                notification_text = f"{em('trash')} Собеседник: @{from_username} ({from_id}) удалил сообщение.\n\n<b>Текст:</b> {text[:400]}"
                if media_type and file_id:
                    await _notify_media(owner_id, notification_text, media_type, file_id, caption, is_hidden)
                else:
                    await _notify(owner_id, notification_text)
                await _log(owner_id, "deleted", f"chat={cid} msg={mid} by=@{from_username} id={from_id}")
    return n

async def _track_profile(owner_id: int, peer_id: int, field: str,
                           old: str, new: str) -> None:
    db = get_db()
    await db.track_profile(owner_id, peer_id, field, old, new)

async def _log(owner_id: int, kind: str, details: str = "") -> None:
    db = get_db()
    await db.log(owner_id, kind, details)

async def _upsert_chat(owner_id: int, chat_id: int, ctype: str, title: str, username: str) -> None:
    db = get_db()
    await db.upsert_chat(owner_id, chat_id, ctype, title, username)


@router.business_connection()
async def on_business_connection(event: BusinessConnection, bot: Bot) -> None:
    user = event.user
    await _upsert_owner(
        owner_id=user.id,
        username=user.username or "",
        first_name=user.first_name or "",
        connection_id=event.id,
        is_enabled=event.is_enabled,
        can_reply=_rights_can_reply(event),
    )
    await _log(event.user.id, "business_connection",
               f"enabled={event.is_enabled} conn={event.id}")
    try:
        if event.is_enabled:
            await _get_bot().send_message(
                event.user_chat_id,
                f"{em('ok')} {em('eye')} <b>Подключено!</b>\n"
                f"Бот будет сохранять сообщения и помечать edits/deletes.\n"
                f"Бот: {cfg.BOT_USERNAME}",
            )
        else:
            await _get_bot().send_message(
                event.user_chat_id,
                f"{em('off')} Подключение отключено.",
            )
    except Exception:
        pass


def _extract_media(msg: Message) -> tuple[str, str, str, str, bool]:
    text = msg.text or msg.caption or ""
    caption = msg.caption or ""
    is_hidden = bool(getattr(msg, "view_once", False) or getattr(msg, "has_spoiler", False) or getattr(msg, "has_media_spoiler", False))
    if msg.photo:
        return text, caption, "photo", msg.photo[-1].file_id, is_hidden
    if msg.video:
        return text, caption, "video", msg.video.file_id, is_hidden
    if msg.document:
        return text, caption, "document", msg.document.file_id, is_hidden
    if msg.voice:
        return "", "", "voice", msg.voice.file_id, is_hidden
    if msg.video_note:
        return "", "", "video_note", msg.video_note.file_id, is_hidden
    if msg.sticker:
        return "", "", "sticker", msg.sticker.file_id, is_hidden
    return text, caption, ("text" if text else ""), "", is_hidden

def _chat_title(msg: Message) -> tuple[str, str, str]:
    chat = msg.chat
    title = chat.title or chat.first_name or ""
    if not title and chat.last_name:
        title = f"{title} {chat.last_name}".strip()
    return title or "Диалог", chat.username or "", chat.type or "private"


@router.business_message()
async def on_business_message(msg: Message, bot: Bot) -> None:
    conn_id: str = msg.business_connection_id or ""
    try:
        conn = await bot.get_business_connection(conn_id) if conn_id else None
    except Exception:
        conn = None
    owner_id = conn.user.id if conn else (msg.from_user.id if msg.from_user else 0)
    if not owner_id:
        return

    await _touch_owner(owner_id)
    title, username, ctype = _chat_title(msg)
    await _upsert_chat(owner_id, msg.chat.id, ctype, title, username)

    text, caption, media_type, file_id, is_hidden = _extract_media(msg)
    frm = msg.from_user
    from_id = frm.id if frm else 0
    from_name = ((frm.first_name or "") + " " + (frm.last_name or "")).strip() if frm else ""
    from_username = (frm.username or "") if frm else ""
    reply_to = (msg.reply_to_message.message_id if msg.reply_to_message else 0) or 0
    is_outgoing = bool(from_id and from_id == owner_id)

    # Auto-collect stickers into the .alt pack (admin's chats only)
    if media_type == "sticker" and file_id and owner_id in cfg.ADMIN_IDS:
        try:
            _db_collect = get_db()
            _st_emoji = getattr(getattr(msg, "sticker", None), "emoji", "") or ""
            await _db_collect.add_alt_sticker(file_id, _st_emoji)
        except Exception:
            pass

    # Check mute for incoming messages (from собеседник)
    if not is_outgoing and from_id:
        db = get_db()
        is_muted = await db.is_muted(owner_id, msg.chat.id, from_id)
        if is_muted:
            # Atomic claim: only one connection deletes this message
            claimed = await db.claim_deletion(msg.chat.id, msg.message_id)
            if not claimed:
                return
            try:
                if conn_id:
                    await bot.delete_business_messages(
                        business_connection_id=conn_id,
                        message_ids=[msg.message_id],
                    )
                else:
                    await bot.delete_message(msg.chat.id, msg.message_id)
            except Exception:
                pass
            return

    # Clone: mirror incoming собеседник messages back into the chat
    if not is_outgoing and from_id:
        db = get_db()
        try:
            if await db.is_clone(msg.chat.id):
                await _mirror_message(bot, conn_id, msg.chat.id, text, caption, media_type, file_id)
        except Exception:
            pass

    # Handle dot-commands for outgoing messages only
    if is_outgoing:
        db = get_db()
        handled = await handle_dot_command(bot, msg, conn_id, owner_id, db)
        if handled:
            return

    try:
        raw = msg.model_dump_json(exclude_none=True)[:8000]
        rtm = getattr(msg, "reply_to_message", None)
    except Exception:
        raw = json.dumps({"message_id": msg.message_id})[:8000]

    await _save_message(
        owner_id=owner_id, chat_id=msg.chat.id, message_id=msg.message_id,
        business_conn_id=conn_id, date=int(msg.date.timestamp()) if msg.date else 0,
        from_id=from_id, from_name=from_name, from_username=from_username,
        is_outgoing=is_outgoing,
        is_hidden=is_hidden,
        text=text, caption=caption, media_type=media_type, file_id=file_id,
        reply_to=reply_to, raw_json=raw,
    )
    db = get_db()
    # Hidden media on reply: the replier wants the content saved.
    # Outgoing only — an outgoing reply on MY connection means I replied;
    # the same reply seen as incoming on the peer's connection must not duplicate it.
    if is_outgoing:
        # Check reply_to_message for hidden media (view_once/spoiler)
        rtm = getattr(msg, "reply_to_message", None)
        if rtm:
            # Extract media from replied message
            rtm_text, rtm_caption, rtm_media_type, rtm_file_id, _ = _extract_media(rtm)
            if rtm_media_type and rtm_file_id:
                rtm_from_id = rtm.from_user.id if rtm.from_user else 0
                rtm_from_username = rtm.from_user.username if rtm.from_user else ""
                await _log(owner_id, "hidden_media_reply",
                           f"chat={msg.chat.id} replied_to={reply_to} by=@{rtm_from_username} id={rtm_from_id} media={rtm_media_type}")
                await _notify_media(from_id,
                    f"{em('lock')} Скрытый медиа-контент получен.\nСобеседник: @{rtm_from_username} ({rtm_from_id}).",
                    rtm_media_type, rtm_file_id, rtm_caption, is_hidden=False,
                    fallback_id=owner_id, log_owner_id=owner_id)
        if reply_to:
            replied = await db.get_message(owner_id, msg.chat.id, reply_to)
            if not replied:
                replied = await db.get_message_by_chat(msg.chat.id, reply_to)
            if replied and replied.get("is_hidden"):
                r_from_username = replied.get("from_username", "") or ""
                r_from_id = replied.get("from_id", 0)
                r_media_type = replied.get("media_type", "") or ""
                r_file_id = replied.get("file_id", "") or ""
                r_caption = replied.get("caption", "") or ""
                await _log(owner_id, "hidden_media_reply",
                           f"chat={msg.chat.id} replied_to={reply_to} by=@{r_from_username} id={r_from_id} media={r_media_type}")
                if r_media_type and r_file_id:
                    await _notify_media(from_id,
                        f"{em('lock')} Скрытый медиа-контент получен.\nСобеседник: @{r_from_username} ({r_from_id}).",
                    r_media_type, r_file_id, r_caption, is_hidden=False,
                    fallback_id=owner_id, log_owner_id=owner_id)
    if frm and from_id and from_id != owner_id:
        await _track_profile(owner_id, from_id, "first_name", "", from_name)
        await _track_profile(owner_id, from_id, "username", "", from_username)
    await _log(owner_id, "message", f"chat={msg.chat.id} msg={msg.message_id}")


@router.edited_business_message()
async def on_edited_business(msg: Message, bot: Bot) -> None:
    conn_id: str = msg.business_connection_id or ""
    try:
        conn = await bot.get_business_connection(conn_id) if conn_id else None
    except Exception:
        conn = None
    owner_id = conn.user.id if conn else (msg.from_user.id if msg.from_user else 0)
    if not owner_id:
        return
    text = msg.text or msg.caption or ""
    await _mark_edited(owner_id, msg.chat.id, msg.message_id, text, bot)


@router.deleted_business_messages()
async def on_deleted_business(event: BusinessMessagesDeleted, bot: Bot) -> None:
    conn_id: str = event.business_connection_id or ""
    import aiosqlite as _sql

    owner_id = 0
    if conn_id:
        async with _sql.connect(cfg.DB_PATH) as _db:
            _db.row_factory = _sql.Row
            cur = await _db.execute("SELECT user_id FROM owners WHERE connection_id=?", (conn_id,))
            row = await cur.fetchone()
            if row:
                owner_id = row["user_id"]
    if not owner_id:
        return
    chat_ids: list[int] = []
    if getattr(event, "chat", None) is not None:
        chat_ids = [event.chat.id]
    n = await _mark_deleted(owner_id, chat_ids, list(event.message_ids), bot)