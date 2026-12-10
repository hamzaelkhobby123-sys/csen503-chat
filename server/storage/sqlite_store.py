"""SQLite-backed message store. Compatible with MemoryStore's public interface."""
import json
import sqlite3
import threading


class SQLiteStore:
    def __init__(self, db_path=":memory:"):
        self.db_path = db_path
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._conn:
            self._conn.execute("""
                CREATE TABLE IF NOT EXISTS messages (
                    seq INTEGER PRIMARY KEY AUTOINCREMENT,
                    id TEXT NOT NULL UNIQUE,
                    sender TEXT NOT NULL,
                    recipient TEXT NOT NULL,
                    body TEXT NOT NULL,
                    envelope_json TEXT NOT NULL
                )
            """)
            self._conn.execute("CREATE INDEX IF NOT EXISTS idx_sender_seq ON messages(sender, seq)")
            self._conn.execute("CREATE INDEX IF NOT EXISTS idx_recipient_seq ON messages(recipient, seq)")

    def save_message(self, env):
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                existing = self._conn.execute(
                    "SELECT envelope_json FROM messages WHERE id=?", (env["id"],)
                ).fetchone()
                if existing:
                    self._conn.commit()
                    return json.loads(existing["envelope_json"]), False
                seq = self.last_seq() + 1
                stored = {**env, "seq": seq}
                self._conn.execute(
                    "INSERT INTO messages(seq,id,sender,recipient,body,envelope_json) VALUES(?,?,?,?,?,?)",
                    (seq, stored["id"], stored["from"], stored["to"], stored["body"], json.dumps(stored)),
                )
                self._conn.commit()
                return stored, True
            except Exception:
                self._conn.rollback()
                raise

    def get_messages_since(self, user, seq):
        with self._lock:
            from ..core.groups import groups
            memberships = [f"group:{gid}" for gid, members in groups.items() if user in members]
            clauses = "sender = ? OR recipient = ?"
            params = [seq, user, user]
            if memberships:
                clauses += " OR recipient IN (" + ",".join("?" for _ in memberships) + ")"
                params.extend(memberships)
            rows = self._conn.execute(
                f"SELECT envelope_json FROM messages WHERE seq > ? AND ({clauses}) ORDER BY seq",
                tuple(params),
            ).fetchall()
            return [json.loads(row["envelope_json"]) for row in rows]

    def last_seq(self):
        with self._lock:
            row = self._conn.execute("SELECT COALESCE(MAX(seq), 0) AS seq FROM messages").fetchone()
            return int(row["seq"])

    def resolve_recipients(self, to):
        return [to]

    def close(self):
        with self._lock:
            self._conn.close()
