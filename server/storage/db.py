"""The one shared store instance. The router (A) and the HTTP API (D) must use
the SAME object, so groups created over HTTP are seen by the router's fan-out.

DB file: $CHAT_DB, default chat.db in the repo root. CHAT_DB=:memory: for tests."""
import os

from .sqlite_store import SqliteStore

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DB_PATH = os.environ.get("CHAT_DB", os.path.join(ROOT, "chat.db"))

store = SqliteStore(DB_PATH)
