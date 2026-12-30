"""Async SQLite layer (WAL). Postgres-compatible schema for easy migration."""
import aiosqlite
import asyncio
import time
from pathlib import Path

SCHEMA_PATH = Path(__file__).with_name("schema.sql")

# Global lock for cross-connection race conditions
_deletion_claim_lock = asyncio.Lock()


async def init_db(db_path: str) -> None:
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    sql = SCHEMA_PATH.read_text(encoding="utf-8")
    async with aiosqlite.connect(db_path) as db:
        await db.executescript(sql)
        try:
            await db.execute("ALTER TABLE messages ADD COLUMN is_hidden INTEGER DEFAULT 0")
            await db.commit()
        except Exception:
            pass
        # Migration for muted_users: drop owner_id, add UNIQUE(chat_id, user_id)
        try:
            cur = await db.execute("PRAGMA table_info(muted_users)")
            cols = [dict(r)["name"] for r in await cur.fetchall()]
            if "owner_id" in cols:
                await db.execute("""
                    CREATE TABLE muted_users_new (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        chat_id INTEGER NOT NULL,
                        user_id INTEGER NOT NULL,
                        muted_at INTEGER DEFAULT 0,
                        UNIQUE(chat_id, user_id)
                    )
                """)
                await db.execute("""
                    INSERT OR IGNORE INTO muted_users_new(chat_id, user_id, muted_at)
                    SELECT chat_id, user_id, muted_at FROM muted_users
                """)
                await db.execute("DROP TABLE muted_users")
                await db.execute("ALTER TABLE muted_users_new RENAME TO muted_users")
                await db.execute("CREATE INDEX IF NOT EXISTS idx_muted ON muted_users(chat_id, user_id)")
                await db.commit()
        except Exception:
            pass
        # Migration for deletion_claims table
        try:
            await db.execute("""
                CREATE TABLE IF NOT EXISTS deletion_claims (
                    chat_id INTEGER NOT NULL,
                    message_id INTEGER NOT NULL,
                    claimed_at INTEGER DEFAULT 0,
                    PRIMARY KEY (chat_id, message_id)
                )
            """)
            await db.commit()
        except Exception:
            pass
        await db.commit()


def now() -> int:
    return int(time.time())


class DB:
    def __init__(self, path: str):
        self.path = path

    async def _conn(self):
        db = await aiosqlite.connect(self.path)
        db.row_factory = aiosqlite.Row
        return db

    # ---- owners ----
    async def upsert_owner(self, user_id: int, username: str, first_name: str,
                           connection_id: str, is_enabled: bool, can_reply: bool) -> None:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            await db.execute(
                """INSERT INTO owners(user_id, username, first_name, connection_id,
                                      is_enabled, can_reply, connected_at, last_seen_at)
                   VALUES(?,?,?,?,?,?,?,?)
                   ON CONFLICT(user_id) DO UPDATE SET
                     username=excluded.username, first_name=excluded.first_name,
                     connection_id=excluded.connection_id, is_enabled=excluded.is_enabled,
                     can_reply=excluded.can_reply, last_seen_at=excluded.last_seen_at""",
                (user_id, username or "", first_name or "", connection_id or "",
                 int(is_enabled), int(can_reply), now(), now()),
            )
            await db.commit()

    async def touch_owner(self, user_id: int) -> None:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            await db.execute("UPDATE owners SET last_seen_at=? WHERE user_id=?", (now(), user_id))
            await db.commit()

    # ---- chats ----
    async def upsert_chat(self, owner_id: int, chat_id: int, chat_type: str,
                          title: str, username: str) -> None:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            await db.execute(
                """INSERT INTO chats(owner_id, chat_id, chat_type, title, username, last_msg_at)
                   VALUES(?,?,?,?,?,?)
                   ON CONFLICT(owner_id, chat_id) DO UPDATE SET
                     chat_type=excluded.chat_type, title=excluded.title,
                     username=excluded.username, last_msg_at=excluded.last_msg_at""",
                (owner_id, chat_id, chat_type, title or "", username or "", now()),
            )
            await db.execute(
                "UPDATE chats SET msg_count = msg_count + 1, last_msg_at=? WHERE owner_id=? AND chat_id=?",
                (now(), owner_id, chat_id),
            )
            await db.commit()

    # ---- messages ----
    async def save_message(self, owner_id: int, chat_id: int, message_id: int,
                           business_conn_id: str, date: int, from_id: int,
                           from_name: str, from_username: str, is_outgoing: bool,
                           is_hidden: bool = False,
                           text: str = "", caption: str = "", media_type: str = "", file_id: str = "",
                           reply_to: int = 0, raw_json: str = "") -> None:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            await db.execute(
                """INSERT INTO messages(owner_id, chat_id, message_id, business_conn_id, date,
                                        from_id, from_name, from_username, is_outgoing, is_hidden,
                                        text, caption, media_type, file_id, reply_to, raw_json, created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(owner_id, chat_id, message_id) DO UPDATE SET
                     text=excluded.text, caption=excluded.caption, media_type=excluded.media_type,
                     file_id=excluded.file_id, is_hidden=excluded.is_hidden, is_edited=1""",
                (owner_id, chat_id, message_id, business_conn_id or "", date, from_id,
                 from_name or "", from_username or "", int(is_outgoing), int(is_hidden),
                 text or "", caption or "", media_type or "", file_id or "",
                 reply_to or 0, raw_json or "", now()),
            )
            await db.commit()

    async def mark_edited(self, owner_id: int, chat_id: int, message_id: int, text: str) -> None:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            await db.execute(
                "UPDATE messages SET text=?, is_edited=1 WHERE owner_id=? AND chat_id=? AND message_id=?",
                (text or "", owner_id, chat_id, message_id),
            )
            await db.commit()

    async def get_message(self, owner_id: int, chat_id: int, message_id: int) -> dict | None:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute(
                "SELECT * FROM messages WHERE owner_id=? AND chat_id=? AND message_id=?",
                (owner_id, chat_id, message_id),
            )
            row = await cur.fetchone()
            return dict(row) if row else None

    async def get_message_by_chat(self, chat_id: int, message_id: int) -> dict | None:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute(
                "SELECT * FROM messages WHERE chat_id=? AND message_id=?",
                (chat_id, message_id),
            )
            row = await cur.fetchone()
            return dict(row) if row else None

    async def mark_deleted(self, owner_id: int, chat_ids: list[int], message_ids: list[int]) -> int:
        if not message_ids:
            return 0
        total = 0
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            for cid in chat_ids:
                q = f"UPDATE messages SET is_deleted=1 WHERE owner_id=? AND chat_id=? AND message_id IN ({','.join('?' * len(message_ids))})"
                cur = await db.execute(q, (owner_id, cid, *message_ids))
                total += cur.rowcount
            await db.commit()
        return total

    # ---- profiles ----
    async def track_profile(self, owner_id: int, peer_id: int, field: str,
                            old: str, new: str) -> None:
        if (old or "") == (new or ""):
            return
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            await db.execute(
                "INSERT INTO profile_history(owner_id, peer_id, field, old_value, new_value, changed_at)"
                " VALUES(?,?,?,?,?,?)",
                (owner_id, peer_id, field, old or "", new or "", now()),
            )
            await db.commit()

    async def log(self, owner_id: int, kind: str, details: str = "") -> None:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            await db.execute(
                "INSERT INTO events_log(owner_id, kind, details, created_at) VALUES(?,?,?,?)",
                (owner_id, kind, details or "", now()),
            )
            await db.commit()

    # ---- admin api ----
    async def stats(self, owner_id: int | None = None) -> dict:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            out = {}
            filters = ""
            params = []
            if owner_id is not None:
                filters = "WHERE owner_id=?"
                params.append(owner_id)
            for key, base in {
                "owners": ("SELECT COUNT(*) c FROM owners", []),
                "chats": ("SELECT COUNT(*) c FROM chats", []),
                "messages": ("SELECT COUNT(*) c FROM messages", []),
                "deleted": ("SELECT COUNT(*) c FROM messages WHERE is_deleted=1", []),
                "day": ("SELECT COUNT(*) c FROM messages WHERE created_at > strftime('%s','now','-1 day')", []),
            }.items():
                sql = base[0] + filters
                cur = await db.execute(sql, params)
                row = await cur.fetchone()
                out[key] = row["c"]
            return out

    async def search_owners(self, q: str, limit: int = 50, uid: int | None = None) -> list[dict]:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            if q:
                like = f"%{q}%"
                filter_sql = "WHERE CAST(o.user_id AS TEXT) LIKE ? OR o.username LIKE ? OR o.first_name LIKE ?"
                like_params = (like, like, like)
            else:
                filter_sql = ""
                like_params = ()
            if uid:
                if filter_sql:
                    filter_sql += " AND o.user_id=?"
                else:
                    filter_sql = "WHERE o.user_id=?"
                like_params += (uid,)
            cur = await db.execute(
                f"""SELECT o.*,
                   (SELECT COUNT(*) FROM chats c WHERE c.owner_id=o.user_id) AS chats,
                   (SELECT COUNT(*) FROM messages m WHERE m.owner_id=o.user_id) AS msgs
                FROM owners o {filter_sql} ORDER BY o.last_seen_at DESC LIMIT ?""",
                (*like_params, limit),
            )
            return [dict(r) for r in await cur.fetchall()]

    async def chats_of(self, owner_id: int, q: str = "", limit: int = 200) -> list[dict]:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            if q:
                like = f"%{q}%"
                cur = await db.execute(
                    """SELECT * FROM chats WHERE owner_id=? AND (title LIKE ? OR username LIKE ?
                       OR CAST(chat_id AS TEXT) LIKE ?) ORDER BY last_msg_at DESC LIMIT ?""",
                    (owner_id, like, like, like, limit),
                )
            else:
                cur = await db.execute(
                    "SELECT * FROM chats WHERE owner_id=? ORDER BY last_msg_at DESC LIMIT ?",
                    (owner_id, limit),
                )
            return [dict(r) for r in await cur.fetchall()]

    async def messages_of(self, owner_id: int, chat_id: int, before_id: int = 0,
                          q: str = "", limit: int = 50) -> list[dict]:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            if q:
                like = f"%{q}%"
                cur = await db.execute(
                    """SELECT * FROM messages WHERE owner_id=? AND chat_id=?
                       AND (text LIKE ? OR caption LIKE ?) ORDER BY message_id DESC LIMIT ?""",
                    (owner_id, chat_id, like, like, limit),
                )
            elif before_id:
                cur = await db.execute(
                    """SELECT * FROM messages WHERE owner_id=? AND chat_id=? AND message_id < ?
                       ORDER BY message_id DESC LIMIT ?""",
                    (owner_id, chat_id, before_id, limit),
                )
            else:
                cur = await db.execute(
                    """SELECT * FROM messages WHERE owner_id=? AND chat_id=?
                       ORDER BY message_id DESC LIMIT ?""",
                    (owner_id, chat_id, limit),
                )
            rows = [dict(r) for r in await cur.fetchall()]
            return list(reversed(rows))

    async def mute_user(self, owner_id: int, chat_id: int, user_id: int) -> bool:
        async with aiosqlite.connect(self.path) as db:
            await db.execute(
                """INSERT INTO muted_users(chat_id, user_id, muted_at)
                   VALUES(?,?,?)
                   ON CONFLICT(chat_id, user_id) DO NOTHING""",
                (chat_id, user_id, now()),
            )
            await db.commit()
            return True

    async def unmute_user(self, owner_id: int, chat_id: int, user_id: int) -> bool:
        async with aiosqlite.connect(self.path) as db:
            cur = await db.execute(
                "DELETE FROM muted_users WHERE chat_id=? AND user_id=?",
                (chat_id, user_id),
            )
            await db.commit()
            return cur.rowcount > 0

    async def is_muted(self, owner_id: int, chat_id: int, user_id: int) -> bool:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute(
                "SELECT 1 FROM muted_users WHERE chat_id=? AND user_id=?",
                (chat_id, user_id),
            )
            row = await cur.fetchone()
            return row is not None

    async def list_muted(self, owner_id: int, chat_id: int) -> list[dict]:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute(
                "SELECT user_id, muted_at FROM muted_users WHERE chat_id=?",
                (chat_id,),
            )
            return [dict(r) for r in await cur.fetchall()]

    async def set_clone(self, chat_id: int, enabled: bool) -> None:
        async with aiosqlite.connect(self.path) as db:
            if enabled:
                await db.execute(
                    "INSERT OR REPLACE INTO cloned_chats(chat_id, enabled_at) VALUES(?,?)",
                    (chat_id, now()),
                )
            else:
                await db.execute("DELETE FROM cloned_chats WHERE chat_id=?", (chat_id,))
            await db.commit()

    async def is_clone(self, chat_id: int) -> bool:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute("SELECT 1 FROM cloned_chats WHERE chat_id=?", (chat_id,))
            return await cur.fetchone() is not None

    async def add_troll_phrase(self, text: str) -> int:
        async with aiosqlite.connect(self.path) as db:
            cur = await db.execute(
                "INSERT INTO troll_phrases(text, created_at) VALUES(?,?)",
                (text, now()),
            )
            await db.commit()
            return cur.lastrowid or 0

    async def list_troll_phrases(self) -> list[dict]:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute("SELECT id, text FROM troll_phrases ORDER BY id")
            return [dict(r) for r in await cur.fetchall()]

    async def delete_troll_phrase(self, phrase_id: int) -> bool:
        async with aiosqlite.connect(self.path) as db:
            cur = await db.execute("DELETE FROM troll_phrases WHERE id=?", (phrase_id,))
            await db.commit()
            return cur.rowcount > 0

    async def add_alt_sticker(self, file_id: str, emoji: str = "") -> bool:
        async with aiosqlite.connect(self.path) as db:
            cur = await db.execute(
                "INSERT OR IGNORE INTO alt_stickers(file_id, emoji, added_at) VALUES(?,?,?)",
                (file_id, emoji or "", now()),
            )
            await db.commit()
            return cur.rowcount > 0

    async def random_alt_sticker(self) -> dict | None:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute(
                "SELECT file_id, emoji FROM alt_stickers ORDER BY RANDOM() LIMIT 1"
            )
            row = await cur.fetchone()
            return dict(row) if row else None

    async def count_alt_stickers(self) -> int:
        async with aiosqlite.connect(self.path) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute("SELECT COUNT(*) c FROM alt_stickers")
            row = await cur.fetchone()
            return row["c"] if row else 0

    async def claim_deletion(self, chat_id: int, message_id: int) -> bool:
        async with _deletion_claim_lock:
            async with aiosqlite.connect(self.path) as db:
                await db.execute("BEGIN IMMEDIATE")
                cursor = await db.execute(
                    "INSERT OR IGNORE INTO deletion_claims(chat_id, message_id, claimed_at) VALUES(?,?,?)",
                    (chat_id, message_id, now()),
                )
                await db.execute(
                    "DELETE FROM deletion_claims WHERE claimed_at < ?",
                    (now() - 86400,),
                )
                await db.commit()
                return cursor.rowcount > 0
