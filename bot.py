"""unhappy spy project — entrypoint: aiogram 3 + aiohttp (Mini App static + API)."""
import asyncio
import logging
from pathlib import Path

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiohttp import web
from webapp.api import cors_middleware

import config as cfg
from db import DB, init_db
from handlers import start as start_h
from handlers import business as business_h
from handlers import admin as admin_h
from handlers import player as player_h
from webapp import api as webapi

# Logging: only errors (remove noisy INFO about updates)
logging.basicConfig(level=logging.ERROR)
# Suppress aiogram update INFO logs
logging.getLogger("aiogram.event").setLevel(logging.ERROR)
log = logging.getLogger("unhappy-spy")


async def main() -> None:
    if not cfg.BOT_TOKEN or "PUT-YOUR" in cfg.BOT_TOKEN:
        raise SystemExit("Заполни BOT_TOKEN в .env (скопируй из .env.example)")

    await init_db(cfg.DB_PATH)
    db = DB(cfg.DB_PATH)

    bot = Bot(cfg.BOT_TOKEN, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    business_h.set_bot(bot)
    dp = Dispatcher()
    dp["db"] = db
    dp.include_routers(business_h.router, admin_h.router, start_h.router, player_h.router)

    app = web.Application(middlewares=[cors_middleware])
    webapp_dir = Path(__file__).parent / "webapp"
    app.router.add_get("/api/users", webapi.handle_users)
    app.router.add_get("/api/chats", webapi.handle_chats)
    app.router.add_get("/api/messages", webapi.handle_messages)
    app.router.add_get("/api/stats", webapi.handle_stats)
    app.router.add_get("/api/health", webapi.handle_health)
    newyear_html = (webapp_dir / "newyear" / "index.html").read_text(encoding="utf-8")

    async def handle_newyear(request: web.Request) -> web.Response:
        return web.Response(text=newyear_html, content_type="text/html", charset="utf-8")

    app.router.add_get("/newyear", handle_newyear)
    app.router.add_get("/newyear/", handle_newyear)
    # WEBAPP_URL in the sample config points at /webapp/, so keep a matching
    # route there too. Register it before the static catch-all below.
    app.router.add_get("/webapp/newyear", handle_newyear)
    app.router.add_get("/webapp/newyear/", handle_newyear)
    # Serve static assets from /webapp (CSS, JS)
    app.router.add_static("/webapp", webapp_dir, show_index=False)
    # Serve index.html at root
    index_html = (webapp_dir / "index.html").read_text(encoding="utf-8")

    async def handle_index(request: web.Request) -> web.Response:
        return web.Response(text=index_html, content_type="text/html", charset="utf-8")

    app.router.add_get("/", handle_index)

    runner = web.AppRunner(app)
    await runner.setup()
    await web.TCPSite(runner, cfg.HOST, cfg.PORT).start()
    log.info("Mini App: http://%s:%s/  (WEBAPP_URL для Telegram: %s)", cfg.HOST, cfg.PORT, cfg.WEBAPP_URL or "не задан — задай в .env")

    await bot.delete_webhook(drop_pending_updates=False)
    await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())


if __name__ == "__main__":
    asyncio.run(main())
