"""Музыкальный плеер для бизнес-чатов (.pl <трек>).

Источник: SoundCloud через yt-dlp (scsearch).
Отправляет аудио с обложкой (thumb), названием, исполнителем, длительностью
и инлайн-клавиатурой-плеером (таблица кнопок). Есть очередь, prev/next,
пауза/плей, просмотр очереди и закрытие.

Bot API не позволяет серверно ставить аудио на паузу/перематывать, поэтому
кнопки — визуальная имитация плеера: меняют caption сообщения (▶️/⏸️,
прогресс-бар, длительность) и при переключении трека шлют новое аудио.
"""
from __future__ import annotations

import asyncio
import glob
import html
import os
import tempfile
import time
from dataclasses import dataclass, field
from typing import Optional

import aiohttp
import imageio_ffmpeg
import yt_dlp
from aiogram import Bot, Router
from aiogram.types import (
    BufferedInputFile,
    CallbackQuery,
    FSInputFile,
    InputMediaAudio,
    InputRichBlockAudio,
    InputRichBlockButtons,
    InputRichBlockDivider,
    InputRichBlockParagraph,
    InputRichBlockTable,
    InputRichMessage,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    RichBlockTableCell,
    RichMessageButton,
    Message,
)

import config as cfg
from config import em, em_id

router = Router()

PLAYERS: dict[int, "PlayerState"] = {}

SEARCH_ENGINE = "scsearch"
AUDIO_FORMAT = "bestaudio/best"
PROGRESS_WIDTH = 14
SC_SERVER = "http://localhost:3001"


@dataclass
class Track:
    title: str = "Неизвестно"
    performer: str = "Неизвестно"
    duration: int = 0
    thumb_url: Optional[str] = None
    audio_url: Optional[str] = None
    webpage_url: Optional[str] = None
    file_path: Optional[str] = None  # downloaded temp file
    sc_id: Optional[int] = None  # SoundCloud track id


@dataclass
class PlayerState:
    chat_id: int
    conn_id: Optional[str] = None
    queue: list[Track] = field(default_factory=list)
    index: int = 0
    paused: bool = False
    message_id: Optional[int] = None
    started_at: Optional[float] = None


# --------------------------------------------------------------------------- helpers

def format_duration(seconds: int | float | None) -> str:
    if not seconds:
        return "0:00"
    total = int(seconds)
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    if h:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def progress_bar(current: int, total: int, width: int = PROGRESS_WIDTH) -> str:
    if not total:
        return "▱" * width
    ratio = max(0.0, min(current / total, 1.0))
    filled = int(ratio * width)
    return "▰" * filled + "▱" * (width - filled)


def _btn(text: str, icon_key: str, callback_data: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(
        text=text, icon_custom_emoji_id=em_id(icon_key), callback_data=callback_data
    )


def player_keyboard(state: PlayerState) -> InlineKeyboardMarkup:
    toggle_text = "⏸️ Пауза" if not state.paused else "▶️ Играть"
    icon_key = "btn_pause" if not state.paused else "btn_play"
    rows = [
        [
            _btn("◀️ Назад", "btn_prev", "pl:prev"),
            _btn(toggle_text, icon_key, "pl:toggle"),
            _btn("Вперёд ▶️", "btn_next", "pl:next"),
        ],
        [
            _btn("🔊 Звук", "btn_vol", "pl:vol"),
            _btn("📋 Очередь", "btn_queue", "pl:queue"),
            _btn("❌ Закрыть", "btn_close", "pl:close"),
        ],
    ]
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _clip(text: str, length: int) -> str:
    text = " ".join((text or "").split())
    if len(text) <= length:
        return text
    return text[: length - 1].rstrip() + "…"


def build_player_text(state: PlayerState) -> str:
    if not state.queue:
        return f"{em('warn')} Очередь пуста."
    t = state.queue[state.index]
    pos = 0
    if state.started_at and not state.paused:
        pos = int(time.time() - state.started_at)
    bar = progress_bar(pos, t.duration)
    status = "▶️ Играет" if not state.paused else "⏸️ На паузе"
    table = [
        "┌────┬──────────────────────────────┬────────┐",
        "│ №  │ Трек                         │ Время  │",
        "├────┼──────────────────────────────┼────────┤",
    ]
    for index, item in enumerate(state.queue[:12]):
        marker = "▶" if index == state.index else str(index + 1)
        track_name = _clip(f"{item.title} — {item.performer}", 28)
        table.append(
            f"│ {marker:<2} │ {track_name:<28} │ {format_duration(item.duration):>6} │"
        )
    if len(state.queue) > 12:
        table.append("│ …  │ ещё треки в очереди            │        │")
    table.append("└────┴──────────────────────────────┴────────┘")
    lines = [
        f"{em('panel')} <b>Музыкальный плеер</b> {em('fire')}",
        "",
        f"🎵 <b>{html.escape(t.title)}</b>",
        f"{em('user')} {html.escape(t.performer)}",
        "",
        "<pre>" + "\n".join(table) + "</pre>",
        "",
        f"{status}  •  {state.index + 1} из {len(state.queue)}",
        f"{bar}",
        f"{format_duration(pos)} / {format_duration(t.duration)}",
    ]
    return "\n".join(lines)


def _rich_table(state: PlayerState) -> InputRichBlockTable:
    rows = [
        [
            RichBlockTableCell(align="center", valign="middle", text="№", is_header=True),
            RichBlockTableCell(align="left", valign="middle", text="Трек", is_header=True),
            RichBlockTableCell(align="right", valign="middle", text="Время", is_header=True),
        ]
    ]
    for index, item in enumerate(state.queue[:12]):
        marker = "▶" if index == state.index else str(index + 1)
        rows.append(
            [
                RichBlockTableCell(align="center", valign="middle", text=marker),
                RichBlockTableCell(
                    align="left",
                    valign="middle",
                    text=_clip(f"{item.title} — {item.performer}", 42),
                ),
                RichBlockTableCell(
                    align="right",
                    valign="middle",
                    text=format_duration(item.duration),
                ),
            ]
        )
    return InputRichBlockTable(
        cells=rows,
        is_bordered=True,
        is_striped=True,
        is_compact=True,
        caption="Очередь",
    )


def build_player_rich_message(state: PlayerState, audio: InputMediaAudio | None = None) -> InputRichMessage:
    current = state.queue[state.index]
    pos = 0
    if state.started_at and not state.paused:
        pos = int(time.time() - state.started_at)
    status = "▶️ Играет" if not state.paused else "⏸️ На паузе"
    blocks = [
        InputRichBlockParagraph(text="🎵 Музыкальный плеер"),
        InputRichBlockParagraph(text=f"{current.title} — {current.performer}"),
        _rich_table(state),
        InputRichBlockDivider(),
        InputRichBlockParagraph(
            text=f"{status} • {state.index + 1} из {len(state.queue)}\n"
            f"{format_duration(pos)} / {format_duration(current.duration)}"
        ),
        InputRichBlockButtons(
            buttons=[
                RichMessageButton(text="◀️ Назад", style="primary", callback_data="pl:prev"),
                RichMessageButton(
                    text="▶️ Играть" if state.paused else "⏸️ Пауза",
                    style="success",
                    callback_data="pl:toggle",
                ),
                RichMessageButton(text="Вперёд ▶️", style="primary", callback_data="pl:next"),
            ],
            align="center",
        ),
        InputRichBlockButtons(
            buttons=[
                RichMessageButton(text="🔊 Звук", callback_data="pl:vol"),
                RichMessageButton(text="📋 Очередь", callback_data="pl:queue"),
                RichMessageButton(text="❌ Закрыть", style="danger", callback_data="pl:close"),
            ],
            align="center",
        ),
    ]
    if audio is not None:
        blocks.insert(0, InputRichBlockAudio(audio=audio))
    return InputRichMessage(blocks=blocks)


async def _send(bot: Bot, chat_id: int, text: str, conn_id: Optional[str], **kw) -> Message:
    return await bot.send_message(chat_id, text, business_connection_id=conn_id, **kw)


async def _delete_trigger(bot: Bot, msg: Message, conn_id: Optional[str]) -> None:
    try:
        if conn_id:
            await bot.delete_business_messages(
                business_connection_id=conn_id, message_ids=[msg.message_id]
            )
        else:
            await bot.delete_message(msg.chat.id, msg.message_id)
    except Exception:
        pass


# --------------------------------------------------------------------------- soundcloud

async def _search_soundcloud(query: str) -> Optional[Track]:
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(
                f"{SC_SERVER}/api/search", params={"q": query}, timeout=20
            ) as resp:
                if resp.status != 200:
                    return None
                data = await resp.json()
    except Exception:
        return None

    collection = data.get("collection") or []
    if not collection:
        return None
    entry = collection[0]
    artwork = entry.get("artwork_url") or ""
    if artwork:
        artwork = artwork.replace("-large", "-t500x500")
    return Track(
        title=entry.get("title") or "Неизвестно",
        performer=entry.get("user", {}).get("username")
        or entry.get("uploader")
        or entry.get("artist")
        or "Неизвестно",
        duration=int(entry.get("duration") or 0),
        thumb_url=artwork or None,
        audio_url=None,
        webpage_url=entry.get("permalink_url") or entry.get("uri"),
        sc_id=entry.get("id"),
    )


async def _download_audio(track: Track) -> Optional[str]:
    if not track.sc_id:
        return None
    tmpdir = tempfile.mkdtemp(prefix="pl_")
    out_path = os.path.join(tmpdir, f"{track.sc_id}.mp3")
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(
                f"{SC_SERVER}/api/tracks/{track.sc_id}/stream", timeout=30
            ) as resp:
                if resp.status != 200:
                    return None
                stream = await resp.json()

        playback_url = stream.get("playbackUrl")
        if not playback_url:
            return None

        def download(source_url: str) -> None:
            options = {
                "format": "bestaudio/best",
                "outtmpl": out_path,
                "quiet": True,
                "no_warnings": True,
                "noplaylist": True,
                "hls_prefer_native": True,
                "http_headers": {"User-Agent": "Mozilla/5.0"},
                "ffmpeg_location": imageio_ffmpeg.get_ffmpeg_exe(),
                "postprocessors": [
                    {
                        "key": "FFmpegExtractAudio",
                        "preferredcodec": "mp3",
                        "preferredquality": "192",
                    }
                ],
            }
            with yt_dlp.YoutubeDL(options) as ydl:
                ydl.download([source_url])

        try:
            await asyncio.to_thread(download, playback_url)
        except Exception:
            if not track.webpage_url:
                return None
            await asyncio.to_thread(download, track.webpage_url)
        candidates = [
            path
            for path in glob.glob(os.path.join(tmpdir, f"{track.sc_id}.*"))
            if os.path.isfile(path) and os.path.getsize(path) > 0
        ]
        if candidates:
            preferred = next(
                (path for path in candidates if path.lower().endswith(".mp3")),
                candidates[0],
            )
            return preferred
        return None
    except Exception:
        return None


async def _download_bytes(url: str) -> Optional[bytes]:
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(url, timeout=20) as resp:
                if resp.status == 200:
                    return await resp.read()
    except Exception:
        pass
    return None


# --------------------------------------------------------------------------- player send / refresh

async def _send_player(
    bot: Bot, chat_id: int, conn_id: Optional[str], state: PlayerState
) -> Optional[Message]:
    if not state.queue:
        return None
    t = state.queue[state.index]

    thumb_file = None
    if t.thumb_url:
        data = await _download_bytes(t.thumb_url)
        if data:
            thumb_file = BufferedInputFile(data, filename="thumb.jpg")

    audio_file: Optional[object] = None
    if t.file_path and os.path.exists(t.file_path):
        audio_file = FSInputFile(t.file_path)
    elif t.audio_url:
        audio_file = t.audio_url  # direct url fallback

    if audio_file is None:
        await _send(
            bot,
            chat_id,
            f"{em('warn')} Аудиофайл для этого трека недоступен.",
            conn_id,
        )
        return None

    state.started_at = time.time() if not state.paused else None
    try:
        sent = await bot.send_audio(
            chat_id=chat_id,
            audio=audio_file,
            thumbnail=thumb_file,
            duration=t.duration or None,
            performer=t.performer or None,
            title=t.title or None,
            business_connection_id=conn_id,
        )
        state.message_id = sent.message_id
        return sent
    except Exception as e:
        await _send(
            bot,
            chat_id,
            f"{em('warn')} Не удалось отправить аудио: {html.escape(str(e))[:200]}",
            conn_id,
        )
        return None


async def _refresh_caption(
    bot: Bot,
    chat_id: int,
    conn_id: Optional[str],
    message_id: int,
    state: PlayerState,
) -> None:
    text = build_player_text(state)
    try:
        await bot.edit_message_text(
            chat_id=chat_id,
            message_id=message_id,
            business_connection_id=conn_id,
            rich_message=build_player_rich_message(state),
        )
    except Exception:
        try:
            await bot.edit_message_caption(
                caption=text,
                chat_id=chat_id,
                message_id=message_id,
                business_connection_id=conn_id,
                parse_mode="HTML",
                reply_markup=player_keyboard(state),
            )
        except Exception:
            pass


# --------------------------------------------------------------------------- command

async def cmd_pl(
    bot: Bot,
    msg: Message,
    conn_id: Optional[str],
    args: str,
    db,
    owner_id: int,
) -> bool:
    await _delete_trigger(bot, msg, conn_id)
    query = (args or "").strip()
    if not query:
        await _send(bot, msg.chat.id, f"{em('warn')} Usage: <code>.pl название трека</code>", conn_id)
        return True

    chat_id = msg.chat.id
    state = PLAYERS.get(chat_id)
    if state is None:
        state = PlayerState(chat_id=chat_id, conn_id=conn_id)
        PLAYERS[chat_id] = state
    state.conn_id = conn_id

    status = await _send(bot, chat_id, f"{em('search')} Ищу трек на SoundCloud…", conn_id)

    track = await _search_soundcloud(query)
    if track is None:
        try:
            await bot.edit_message_text(
                f"{em('warn')} Не найдено на SoundCloud: <i>{html.escape(query)}</i>",
                chat_id=chat_id,
                message_id=status.message_id,
                business_connection_id=conn_id,
            )
        except Exception:
            pass
        return True

    try:
        await bot.edit_message_text(
            f"{em('search')} Скачиваю аудио…",
            chat_id=chat_id,
            message_id=status.message_id,
            business_connection_id=conn_id,
        )
    except Exception:
        pass

    file_path = await _download_audio(track)
    track.file_path = file_path
    if not file_path:
        try:
            await bot.edit_message_text(
                f"{em('warn')} Не удалось скачать аудио с SoundCloud.",
                chat_id=chat_id,
                message_id=status.message_id,
                business_connection_id=conn_id,
            )
        except Exception:
            pass
        return True

    await _delete_trigger(bot, status, conn_id)

    # Remove previous player message
    if state.message_id:
        try:
            await bot.delete_message(chat_id, state.message_id, business_connection_id=conn_id)
        except Exception:
            pass

    state.queue.append(track)
    state.index = len(state.queue) - 1
    state.paused = False

    await _send_player(bot, chat_id, conn_id, state)
    return True


# --------------------------------------------------------------------------- callbacks

@router.callback_query(lambda c: c.data and c.data.startswith("pl:"))
async def cb_player(call: CallbackQuery) -> None:
    if not call.message:
        await call.answer()
        return
    chat_id = call.message.chat.id
    conn_id = getattr(call.message, "business_connection_id", None)
    state = PLAYERS.get(chat_id)
    if not state or not state.queue:
        await call.answer("Плеер не активен", show_alert=True)
        return

    action = call.data.split(":", 1)[1]

    if action == "toggle":
        state.paused = not state.paused
        if not state.paused:
            state.started_at = time.time()
        else:
            state.started_at = None
        await _refresh_caption(call.bot, chat_id, conn_id, call.message.message_id, state)
        await call.answer()
        return

    if action == "prev":
        state.index = (state.index - 1) % len(state.queue)
        state.paused = False
        state.started_at = time.time()
        if state.message_id:
            try:
                await call.bot.delete_message(chat_id, state.message_id, business_connection_id=conn_id)
            except Exception:
                pass
        await _send_player(call.bot, chat_id, conn_id, state)
        await call.answer()
        return

    if action == "next":
        state.index = (state.index + 1) % len(state.queue)
        state.paused = False
        state.started_at = time.time()
        if state.message_id:
            try:
                await call.bot.delete_message(chat_id, state.message_id, business_connection_id=conn_id)
            except Exception:
                pass
        await _send_player(call.bot, chat_id, conn_id, state)
        await call.answer()
        return

    if action == "vol":
        await call.answer("Громкость регулируется в клиенте Telegram 🔊", show_alert=False)
        return

    if action == "queue":
        lines = [f"{em('panel')} <b>Очередь ({len(state.queue)}):</b>"]
        for i, t in enumerate(state.queue[:15]):
            mark = "▶️" if i == state.index else "•"
            lines.append(
                f"{mark} {html.escape(t.title)} — {html.escape(t.performer)} [{format_duration(t.duration)}]"
            )
        if len(state.queue) > 15:
            lines.append(f"... и ещё {len(state.queue) - 15}")
        await call.answer("\n".join(lines), show_alert=True)
        return

    if action == "close":
        try:
            await call.message.delete()
        except Exception:
            pass
        PLAYERS.pop(chat_id, None)
        await call.answer()
        return

    await call.answer()
