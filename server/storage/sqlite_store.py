"""SQLite store (Member D).

Implements the storage interface from docs/CONTRACT.md, so it is a drop-in
replacement for server/core/store_memory.MemoryStore:
    save_message(env)            -> (stored_env, is_new)
    get_messages_since(user, seq) -> list[env]     (direct + the user's groups)
    resolve_recipients(to)        -> list[user_id] ("group:12" -> its members)
    last_seq()                    -> int

It also holds accounts, login tokens and groups, used by server/storage/api.py.

Design notes
- seq is the messages table's INTEGER PRIMARY KEY AUTOINCREMENT, so the DB itself
  hands out the global, strictly increasing sequence number and never reuses one.
- messages.id is UNIQUE: a retried message (same client UUID) cannot be stored
  twice even if two copies race; the second INSERT fails and we return the original.
- One connection shared by the asyncio router and FastAPI's worker threads,
  guarded by a lock (sqlite3 objects are not safe to use concurrently).
"""
import hashlib
import hmac
import re
import secrets
import sqlite3
import threading
import time

PBKDF2_ROUNDS = 200_000              # password hashing cost (stdlib PBKDF2-HMAC-SHA256)
TOKEN_TTL = 7 * 24 * 3600            # login tokens expire after 7 days
USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{1,32}$")   # no ':' so it can't look like "group:12"
GROUP_PREFIX = "group:"

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    username   TEXT PRIMARY KEY,
    pw_hash    BLOB NOT NULL,
    salt       BLOB NOT NULL,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS tokens (
    token      TEXT PRIMARY KEY,
    username   TEXT NOT NULL REFERENCES users(username) ON DELETE CASCADE,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
    seq       INTEGER PRIMARY KEY AUTOINCREMENT,   -- global order, assigned here
    id        TEXT NOT NULL UNIQUE,                -- client UUID: dedup at DB level
    sender    TEXT NOT NULL,
    recipient TEXT NOT NULL,                       -- "bob" or "group:12"
    body      TEXT NOT NULL,
    ts        INTEGER,                             -- client send time (epoch s)
    v         INTEGER NOT NULL DEFAULT 1
);
CREATE INDEX IF NOT EXISTS idx_msg_sender    ON messages(sender, seq);
CREATE INDEX IF NOT EXISTS idx_msg_recipient ON messages(recipient, seq);
-- "groups" is an SQL keyword, hence chat_groups
CREATE TABLE IF NOT EXISTS chat_groups (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    name       TEXT NOT NULL,
    owner      TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS group_members (
    group_id INTEGER NOT NULL REFERENCES chat_groups(id) ON DELETE CASCADE,
    username TEXT NOT NULL,
    PRIMARY KEY (group_id, username)
);
CREATE INDEX IF NOT EXISTS idx_members_user ON group_members(username);
"""

MSG_COLS = "seq, id, sender, recipient, body, ts, v"


def _row_to_env(row):
    seq, id_, sender, recipient, body, ts, v = row
    return {"v": v, "type": "msg", "id": id_, "from": sender, "to": recipient,
            "seq": seq, "ts": ts, "body": body}


def _hash(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, PBKDF2_ROUNDS)


def group_id_of(to):
    """'group:12' -> 12, anything else -> None."""
    if isinstance(to, str) and to.startswith(GROUP_PREFIX):
        rest = to[len(GROUP_PREFIX):]
        if rest.isdigit():
            return int(rest)
    return None


class SqliteStore:
    def __init__(self, path=":memory:"):
        self.path = path
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.execute("PRAGMA foreign_keys = ON")
        if path != ":memory:":
            self.db.execute("PRAGMA journal_mode = WAL")    # fast commits, readers don't block
            self.db.execute("PRAGMA synchronous = NORMAL")  # survives a server crash
        self.db.executescript(SCHEMA)
        self.db.commit()

    def close(self):
        with self.lock:
            self.db.close()

    # ------------------------------------------------------------------ messages
    def save_message(self, env):
        """Store a message. Returns (stored_env, is_new).
        A repeated id returns the ORIGINAL stored message with is_new=False."""
        with self.lock:
            try:
                cur = self.db.execute(
                    "INSERT INTO messages (id, sender, recipient, body, ts, v) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (env["id"], env["from"], env["to"], env["body"],
                     env.get("ts"), env.get("v", 1)))
                self.db.commit()                       # stored (durably) BEFORE A acks
                seq = cur.lastrowid
                return {**env, "type": "msg", "seq": seq}, True
            except sqlite3.IntegrityError:             # UNIQUE(id): a retry
                self.db.rollback()
                row = self.db.execute(
                    f"SELECT {MSG_COLS} FROM messages WHERE id = ?", (env["id"],)).fetchone()
                return _row_to_env(row), False

    def get_messages_since(self, user, seq):
        """Everything `user` sent, received, or got through one of their groups,
        with seq greater than `seq`, ordered by seq."""
        with self.lock:
            rows = self.db.execute(
                f"SELECT {MSG_COLS} FROM messages WHERE seq > ? AND ("
                "  sender = ? OR recipient = ? OR recipient IN ("
                "    SELECT 'group:' || group_id FROM group_members WHERE username = ?)"
                ") ORDER BY seq", (seq, user, user, user)).fetchall()
        return [_row_to_env(r) for r in rows]

    def resolve_recipients(self, to):
        """'bob' -> ['bob']; 'group:12' -> its members; unknown group -> []."""
        gid = group_id_of(to)
        if gid is None:
            return [to]
        return self.group_members(gid)

    def last_seq(self):
        with self.lock:
            return self.db.execute("SELECT COALESCE(MAX(seq), 0) FROM messages").fetchone()[0]

    def can_send(self, user, to):
        """Router check: you may message any user, but only groups you belong to."""
        gid = group_id_of(to)
        if gid is None:
            return not to.startswith(GROUP_PREFIX)     # reject malformed "group:abc"
        return self.is_member(gid, user)

    def get_history(self, user, with_=None, since=0, limit=200):
        """History for one conversation (a user or 'group:N'), or all of the
        user's messages when with_ is None. Oldest first, seq > since."""
        limit = max(1, min(int(limit), 1000))
        if with_ is None:
            return self.get_messages_since(user, since)[:limit]
        with self.lock:
            if group_id_of(with_) is not None:
                rows = self.db.execute(
                    f"SELECT {MSG_COLS} FROM messages WHERE recipient = ? AND seq > ? "
                    "ORDER BY seq LIMIT ?", (with_, since, limit)).fetchall()
            else:
                rows = self.db.execute(
                    f"SELECT {MSG_COLS} FROM messages WHERE seq > ? AND ("
                    "  (sender = ? AND recipient = ?) OR (sender = ? AND recipient = ?)"
                    ") ORDER BY seq LIMIT ?",
                    (since, user, with_, with_, user, limit)).fetchall()
        return [_row_to_env(r) for r in rows]

    # ------------------------------------------------------------------ accounts
    def create_user(self, username, password):
        """Returns True if created, False if the name is taken.
        Raises ValueError for an invalid username or a too-short password."""
        if not isinstance(username, str) or not USERNAME_RE.match(username):
            raise ValueError("username: 1-32 chars, letters, digits, _ . -")
        if not isinstance(password, str) or len(password) < 4:
            raise ValueError("password: at least 4 characters")
        salt = secrets.token_bytes(16)
        pw_hash = _hash(password, salt)               # slow on purpose: outside the lock
        with self.lock:
            try:
                self.db.execute("INSERT INTO users VALUES (?, ?, ?, ?)",
                                (username, pw_hash, salt, time.time()))
                self.db.commit()
                return True
            except sqlite3.IntegrityError:
                self.db.rollback()
                return False

    def check_password(self, username, password):
        with self.lock:
            row = self.db.execute("SELECT pw_hash, salt FROM users WHERE username = ?",
                                  (username,)).fetchone()
        if row is None:
            _hash(password or "", b"0" * 16)          # same cost either way: no user-probing by timing
            return False
        return hmac.compare_digest(_hash(password, row[1]), row[0])

    def user_exists(self, username):
        with self.lock:
            return self.db.execute("SELECT 1 FROM users WHERE username = ?",
                                   (username,)).fetchone() is not None

    def list_users(self):
        with self.lock:
            return [r[0] for r in self.db.execute("SELECT username FROM users ORDER BY username")]

    def create_token(self, username):
        token = secrets.token_urlsafe(32)
        with self.lock:
            self.db.execute("INSERT INTO tokens VALUES (?, ?, ?)", (token, username, time.time()))
            self.db.commit()
        return token

    def user_for_token(self, token):
        """Username owning a valid token, else None. A uses this in on_hello."""
        if not isinstance(token, str) or not token:
            return None
        with self.lock:
            row = self.db.execute("SELECT username, created_at FROM tokens WHERE token = ?",
                                  (token,)).fetchone()
        if row is None or time.time() - row[1] > TOKEN_TTL:
            return None
        return row[0]

    def delete_token(self, token):
        with self.lock:
            self.db.execute("DELETE FROM tokens WHERE token = ?", (token,))
            self.db.commit()

    # ------------------------------------------------------------------ groups
    def create_group(self, name, owner, members=()):
        """Create a group; the owner is always a member. Returns the group dict."""
        with self.lock:
            cur = self.db.execute(
                "INSERT INTO chat_groups (name, owner, created_at) VALUES (?, ?, ?)",
                (name, owner, time.time()))
            gid = cur.lastrowid
            self.db.executemany("INSERT OR IGNORE INTO group_members VALUES (?, ?)",
                                [(gid, u) for u in {owner, *members}])
            self.db.commit()
        return self.get_group(gid)

    def get_group(self, gid):
        with self.lock:
            row = self.db.execute("SELECT id, name, owner, created_at FROM chat_groups WHERE id = ?",
                                  (gid,)).fetchone()
        if row is None:
            return None
        return {"id": row[0], "to": f"{GROUP_PREFIX}{row[0]}", "name": row[1],
                "owner": row[2], "created_at": row[3], "members": self.group_members(row[0])}

    def group_members(self, gid):
        with self.lock:
            return [r[0] for r in self.db.execute(
                "SELECT username FROM group_members WHERE group_id = ? ORDER BY username", (gid,))]

    def is_member(self, gid, username):
        with self.lock:
            return self.db.execute("SELECT 1 FROM group_members WHERE group_id = ? AND username = ?",
                                   (gid, username)).fetchone() is not None

    def add_member(self, gid, username):
        with self.lock:
            self.db.execute("INSERT OR IGNORE INTO group_members VALUES (?, ?)", (gid, username))
            self.db.commit()

    def remove_member(self, gid, username):
        with self.lock:
            self.db.execute("DELETE FROM group_members WHERE group_id = ? AND username = ?",
                            (gid, username))
            self.db.commit()

    def get_user_groups(self, username):
        with self.lock:
            ids = [r[0] for r in self.db.execute(
                "SELECT group_id FROM group_members WHERE username = ? ORDER BY group_id",
                (username,))]
        return [self.get_group(g) for g in ids]

    # ------------------------------------------------------------------ metrics
    def stats(self):
        with self.lock:
            q = lambda sql: self.db.execute(sql).fetchone()[0]
            return {"messages": q("SELECT COUNT(*) FROM messages"),
                    "users": q("SELECT COUNT(*) FROM users"),
                    "groups": q("SELECT COUNT(*) FROM chat_groups")}
