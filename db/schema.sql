PRAGMA journal_mode=WAL;

CREATE TABLE IF NOT EXISTS owners (
    user_id         INTEGER PRIMARY KEY,
    username        TEXT DEFAULT '',
    first_name      TEXT DEFAULT '',
    connection_id   TEXT DEFAULT '',
    is_enabled      INTEGER DEFAULT 1,
    can_reply       INTEGER DEFAULT 0,
    connected_at    INTEGER DEFAULT 0,
    last_seen_at    INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS chats (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id      INTEGER NOT NULL,
    chat_id       INTEGER NOT NULL,
    chat_type     TEXT DEFAULT 'private',
    title         TEXT DEFAULT '',
    username      TEXT DEFAULT '',
    last_msg_at   INTEGER DEFAULT 0,
    msg_count     INTEGER DEFAULT 0,
    UNIQUE(owner_id, chat_id)
);

CREATE TABLE IF NOT EXISTS messages (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id           INTEGER NOT NULL,
    chat_id            INTEGER NOT NULL,
    message_id         INTEGER NOT NULL,
    business_conn_id   TEXT DEFAULT '',
    date               INTEGER DEFAULT 0,
    from_id            INTEGER DEFAULT 0,
    from_name          TEXT DEFAULT '',
    from_username      TEXT DEFAULT '',
    is_outgoing        INTEGER DEFAULT 0,
    is_hidden          INTEGER DEFAULT 0,
    text               TEXT DEFAULT '',
    caption            TEXT DEFAULT '',
    media_type         TEXT DEFAULT '',
    file_id            TEXT DEFAULT '',
    reply_to           INTEGER DEFAULT 0,
    is_edited          INTEGER DEFAULT 0,
    is_deleted         INTEGER DEFAULT 0,
    raw_json           TEXT DEFAULT '',
    created_at         INTEGER DEFAULT 0,
    UNIQUE(owner_id, chat_id, message_id)
);

CREATE INDEX IF NOT EXISTS idx_msg_chat ON messages(owner_id, chat_id, message_id);
CREATE INDEX IF NOT EXISTS idx_msg_text ON messages(owner_id, chat_id, text);

CREATE TABLE IF NOT EXISTS profile_history (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id    INTEGER NOT NULL,
    peer_id     INTEGER NOT NULL,
    field       TEXT NOT NULL,
    old_value   TEXT DEFAULT '',
    new_value   TEXT DEFAULT '',
    changed_at  INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_prof ON profile_history(owner_id, peer_id);

CREATE TABLE IF NOT EXISTS events_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    owner_id    INTEGER DEFAULT 0,
    kind        TEXT DEFAULT '',
    details     TEXT DEFAULT '',
    created_at  INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS muted_users (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    chat_id     INTEGER NOT NULL,
    user_id     INTEGER NOT NULL,
    muted_at    INTEGER DEFAULT 0,
    UNIQUE(chat_id, user_id)
);
CREATE INDEX IF NOT EXISTS idx_muted ON muted_users(chat_id, user_id);

CREATE TABLE IF NOT EXISTS deletion_claims (
    chat_id     INTEGER NOT NULL,
    message_id  INTEGER NOT NULL,
    claimed_at  INTEGER DEFAULT 0,
    PRIMARY KEY (chat_id, message_id)
);

CREATE TABLE IF NOT EXISTS cloned_chats (
    chat_id     INTEGER PRIMARY KEY,
    enabled_at  INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS troll_phrases (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    text        TEXT NOT NULL,
    created_at  INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS alt_stickers (
    file_id     TEXT PRIMARY KEY,
    emoji       TEXT DEFAULT '',
    added_at    INTEGER DEFAULT 0
);
