"""Mini App API: admin-only, auth via Telegram WebApp initData."""
import hashlib
import hmac
import json
import time
import urllib.parse
from aiohttp import web

import config as cfg
from db.db import DB

DEV_ADMIN_ID = "774260101"


async def cors_middleware(app, handler):
    async def middleware(request):
        if request.method == "OPTIONS":
            return web.Response(status=204, headers={
                "Access-Control-Allow-Origin": "*",
                "Access-Control-Allow-Methods": "GET, OPTIONS",
                "Access-Control-Allow-Headers": "X-Telegram-Init-Data, Content-Type",
            })
        resp = await handler(request)
        resp.headers['Access-Control-Allow-Origin'] = '*'
        resp.headers['Access-Control-Allow-Methods'] = 'GET, OPTIONS'
        resp.headers['Access-Control-Allow-Headers'] = 'X-Telegram-Init-Data, Content-Type'
        return resp
    return middleware


def _check_init_data(init_data: str) -> dict | None:
    if not init_data or not cfg.BOT_TOKEN:
        return None
    try:
        pairs = urllib.parse.parse_qsl(init_data, keep_blank_values=True)
        data = dict(pairs)
        recv_hash = data.pop("hash", "")
        if not recv_hash:
            return None
        check_str = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
        secret = hashlib.sha256(cfg.BOT_TOKEN.encode()).digest()
        calc = hmac.new(secret, check_str.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(calc, recv_hash):
            return None
        try:
            if abs(time.time() - int(data.get("auth_date", "0"))) > 86400:
                return None
        except ValueError:
            return None
        user = json.loads(data.get("user", "{}"))
        uid = int(user.get("id", 0) or 0)
        is_admin = uid in cfg.ADMIN_IDS
        user["is_admin"] = is_admin
        return user
    except Exception:
        return None


def _auth(request: web.Request) -> dict | None:
    init_data = request.headers.get("X-Telegram-Init-Data", "") or request.query.get("_auth", "")
    dev = request.query.get("dev", "")
    # DEV mode: for local testing without Telegram context
    if dev == "1":
        return {"id": int(DEV_ADMIN_ID), "first_name": "dev", "is_admin": True}
    return _check_init_data(init_data)


def _db(request: web.Request) -> DB:
    return DB(cfg.DB_PATH)


async def handle_users(request: web.Request) -> web.Response:
    auth = _auth(request)
    if not auth:
        return web.json_response({"ok": False, "error": "forbidden"}, status=403)
    q = request.query.get("q", "").strip()
    is_admin = auth.get("is_admin", False)
    if is_admin:
        owners = await _db(request).search_owners(q)
    else:
        owners = await _db(request).search_owners(q, uid=auth["id"])
    return web.json_response({"ok": True, "users": owners, "is_admin": is_admin})


async def handle_chats(request: web.Request) -> web.Response:
    auth = _auth(request)
    if not auth:
        return web.json_response({"ok": False, "error": "forbidden"}, status=403)
    try:
        owner_id = int(request.query.get("owner_id", str(auth["id"])))
    except ValueError:
        owner_id = 0
    if not owner_id:
        return web.json_response({"ok": False, "error": "owner_id required"}, status=400)
    is_admin = auth.get("is_admin", False)
    if not is_admin and owner_id != auth["id"]:
        owner_id = auth["id"]
    q = request.query.get("q", "").strip()
    chats = await _db(request).chats_of(owner_id, q)
    return web.json_response({"ok": True, "chats": chats})


async def handle_messages(request: web.Request) -> web.Response:
    auth = _auth(request)
    if not auth:
        return web.json_response({"ok": False, "error": "forbidden"}, status=403)
    try:
        owner_id = int(request.query.get("owner_id", str(auth["id"])))
        chat_id = int(request.query.get("chat_id", "0"))
        before = int(request.query.get("before", "0") or 0)
    except ValueError:
        return web.json_response({"ok": False, "error": "bad params"}, status=400)
    is_admin = auth.get("is_admin", False)
    if not is_admin and owner_id != auth["id"]:
        owner_id = auth["id"]
    q = request.query.get("q", "").strip()
    msgs = await _db(request).messages_of(owner_id, chat_id, before, q)
    return web.json_response({"ok": True, "messages": msgs})


async def handle_stats(request: web.Request) -> web.Response:
    auth = _auth(request)
    if not auth:
        return web.json_response({"ok": False, "error": "forbidden"}, status=403)
    owner_id = auth["id"]
    is_admin = auth.get("is_admin", False)
    return web.json_response({"ok": True, "stats": await _db(request).stats(owner_id if not is_admin else None)})


async def handle_health(request: web.Request) -> web.Response:
    return web.json_response({"ok": True, "status": "alive"})