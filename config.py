"""Central config. Values come from .env (see .env.example)."""
import os
from dotenv import load_dotenv

load_dotenv()


def _parse_admin_ids(raw: str) -> set[int]:
    out: set[int] = set()
    for part in (raw or "").replace(",", " ").split():
        part = part.strip()
        if part.isdigit():
            out.add(int(part))
    return out


BOT_TOKEN: str = os.getenv("BOT_TOKEN", "")
ADMIN_IDS: set[int] = _parse_admin_ids(os.getenv("ADMIN_IDS", ""))
WEBAPP_URL: str = os.getenv("WEBAPP_URL", "").rstrip("/") + ("/" if os.getenv("WEBAPP_URL") else "")
DB_PATH: str = os.getenv("DB_PATH", "data/spy.db")
HOST: str = os.getenv("HOST", "127.0.0.1")
PORT: int = int(os.getenv("PORT", "8080") or 8080)

# Bot username
BOT_USERNAME: str = "@unhappyspybot"

# Dot commands
DOT_PREFIX: str = "."
SPAM_MAX_N: int = 20
SPAM_DELAY: float = 0.3
TYPE_DELAY: float = 0.15

# Premium emoji registry for unhappy spy project
# -------------------------------------------------
# Fill CUSTOM_IDS with your own custom_emoji_id values from Telegram Premium.
# While you have not provided them, bot falls back to plain unicode emoji.

# TODO(user): paste your real custom_emoji_id strings here.
CUSTOM_IDS: dict[str, str] = {
    "fire": "5872734321143450885",
    "eye": "6037397706505195857",
    "ghost": "5897962422169243693",
    "lock": "5778570255555105942",
    "crown": "5807868868886009920",
    "warn": "5877413297170419326",
    "ok": "5774022692642492953",
    "off": "5778527486270770928",
    "chat": "6034831751308644168",
    "user": "5879770735999717115",
    "panel": "6035162669948867129",
    "search": "5874960879434338403",
    "trash": "5870875489362513438",
    "pencil": "5870676941614354370",
    # Button icons (icon_custom_emoji_id) — вставь свои ID премиум-эмодзи
    "btn_list": "5870450390679425417",
    "btn_troll": "5872734321143450885",
    "btn_plus": "5775937998948404844",
    "btn_back": "6039539366177541657",
    "btn_cross": "5778527486270770928",
    # Player buttons
    "btn_prev": "",
    "btn_next": "",
    "btn_play": "",
    "btn_pause": "",
    "btn_vol": "",
    "btn_queue": "",
    "btn_close": "",
}

FALLBACK: dict[str, str] = {
    "fire": "\U0001f525",
    "eye": "\U0001f441\ufe0f",
    "ghost": "\U0001f47b",
    "lock": "\U0001f512",
    "crown": "\U0001f451",
    "warn": "⚠️",
    "ok": "✅",
    "off": "❌",
    "chat": "\U0001f4ac",
    "user": "\U0001f464",
    "panel": "🎛️",
    "search": "\U0001f50d",
    "trash": "\U0001f5d1\ufe0f",
    "pencil": "✏️",
    "btn_list": "\U0001f4cb",
    "btn_troll": "\U0001f92a",
    "btn_plus": "➕",
    "btn_back": "◀️",
    "btn_cross": "❌",
    # Player buttons
    "btn_prev": "◀️",
    "btn_next": "▶️",
    "btn_play": "▶️",
    "btn_pause": "⏸️",
    "btn_vol": "🔊",
    "btn_queue": "📋",
    "btn_close": "❌",
}


def em(name: str) -> str:
    """Return HTML premium-emoji tag if custom id known, else unicode fallback."""
    cid = CUSTOM_IDS.get(name)
    if cid and cid != "PUT_ID_HERE":
        return f'<tg-emoji emoji-id="{cid}">{FALLBACK.get(name, "•")}</tg-emoji>'
    return FALLBACK.get(name, "•")


def em_id(name: str) -> str | None:
    """Return custom emoji id for button icons, or None if not configured."""
    cid = CUSTOM_IDS.get(name)
    if cid and cid != "PUT_ID_HERE":
        return cid
    return None